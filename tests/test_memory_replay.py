"""Verify the public replay against the existing development and ranking examples."""

import json
import unittest
from importlib.resources import files
from pathlib import Path
from unittest.mock import patch

from encore_harness import memory_replay, navigation
from encore_harness.engine.core import digest


class MemoryReplay(unittest.TestCase):
    def test_votes_and_candidates_match_the_audited_navigation_example(self):
        original = json.loads(
            (Path(__file__).resolve().parents[1] / "examples/navigation.json").read_bytes()
        )
        data = json.loads(files("encore_harness").joinpath("ui", "xml-memory.json").read_bytes())
        self.assertEqual(set(data), {"development", "candidates"})
        self.assertEqual(set(data["candidates"]), {"xml", "click", "django"})
        self.assertEqual(len({r["key"] for r in original["development"]}), 22)
        memory = {}
        steps = memory_replay.recompute()
        self.assertEqual(len(steps), 23)
        for n, (source, event) in enumerate(
            zip(original["development"], data["development"], strict=True), 1
        ):
            if source["event"] == "recorded":
                self.assertEqual(source["verified"], "reproduced_and_fixed")
                self.assertEqual(source["vote"], event)
                memory[source["key"]] = event
            else:
                self.assertEqual(event, source["event"])
            step = steps[n]
            self.assertEqual(step["tasks"], n)
            self.assertEqual(step["votes"] + step["unverified"] + step["uninformative"], n)
            self.assertEqual(step["weights"], navigation.weights(memory))
        self.assertEqual(digest(steps[-1]["weights"]), original["policy"])
        for case in original["cases"]:
            name = case["repo"].split("/")[1]
            self.assertEqual(data["candidates"][name], case["candidates"])
            self.assertEqual(steps[-1][name], f"{case['chosen'][0]}:{case['chosen'][1]}")
        for rows in data["candidates"].values():
            self.assertEqual(len(rows), 12)
            for row in rows:
                self.assertEqual(set(row), {"path", "line", "features", "reason"})

    def test_replay_is_local_and_preserves_ranking_reversals(self):
        steps = memory_replay.recompute()
        self.assertEqual(steps[0]["weights"], {})
        self.assertEqual(steps[1]["weights"]["test_peer"]["weight"], 0)
        self.assertEqual(
            [steps[i]["xml"] for i in (0, 5, 6, 11, 22)],
            [f"xmltodict.py:{line}" for line in (209, 222, 209, 385, 385)],
        )
        self.assertEqual(steps[0]["click"], "src/click/core.py:690")
        self.assertEqual(steps[4]["click"], "src/click/types.py:230")
        self.assertEqual(steps[0]["django"], "django/core/servers/basehttp.py:67")
        self.assertEqual(steps[3]["django"], "django/utils/http.py:99")
        self.assertEqual(steps[11]["django"], steps[0]["django"])
        self.assertEqual(steps[-1]["django"], steps[3]["django"])
        end = steps[-1]
        self.assertEqual((end["votes"], end["unverified"], end["uninformative"]), (8, 9, 5))
        self.assertEqual(end["xml_features"], ["lexical", "test_peer"])
        self.assertEqual(end["weights"]["test_peer"], dict(wins=5, losses=0, weight=0.8))
        end["weights"].clear()
        self.assertEqual(memory_replay.recompute()[-1]["weights"]["test_peer"]["wins"], 5)

    def test_a_changed_recording_must_not_be_presented_as_verified(self):
        with patch.object(memory_replay, "CHECKSUM", "0" * 64), self.assertRaises(ValueError):
            memory_replay.recompute()
