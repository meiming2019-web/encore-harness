"""Exercise the numeric XML replay against the frozen request and decision evidence."""

import json
import unittest
from importlib.resources import files
from unittest.mock import patch

from encore_harness import context_replay
from encore_harness.context import Context


class ContextReplayTests(unittest.TestCase):
    def test_request_sizes_and_prices(self):
        with patch("http.client.HTTPSConnection", side_effect=AssertionError("Offline only")):
            rows = context_replay.recompute()
        self.assertEqual([r["call"] for r in rows], list(range(1, 15)))
        self.assertEqual(sum(r["input"] for r in rows), 31424)
        self.assertEqual(sum(r["cached"] for r in rows), 24192)
        self.assertEqual(sum(r["raw_bytes"] for r in rows), 205391)
        self.assertEqual(sum(r["sent_bytes"] for r in rows), 134883)
        folded = [(r["call"], r["folded"]) for r in rows if r["decision"] == "compact"]
        self.assertEqual(folded, [(7, 4), (9, 6)])
        self.assertEqual(rows[5]["decision"], "append")
        self.assertGreater(rows[5]["refill_units"], rows[5]["saving_units"])
        self.assertEqual(rows[6]["saving_units"], 105941)
        self.assertEqual(rows[6]["refill_units"], 104115)
        self.assertEqual(rows[6]["candidate_tokens"], 1182)
        self.assertEqual(rows[6]["pinned"], 2)
        self.assertEqual(rows[7]["before_bytes"], rows[7]["raw_bytes"] - 5132)
        self.assertEqual(rows[-1]["sent_bytes"], 14990)

    def test_serialized_sizes_and_unescaped_text_have_distinct_units(self):
        rows = context_replay.recompute()
        self.assertEqual([r["call"] for r in rows if r["references"]], [6, 7, 8])
        self.assertEqual(sum(r["overlap_bytes"] for r in rows), 874)
        encoded_savings = 0
        for row in rows:
            kept = row["decision"] == "append"
            projected = row["before_bytes"] if kept else row["candidate_bytes"]
            self.assertEqual(projected > row["sent_bytes"], bool(row["references"]))
            encoded_savings += projected - row["sent_bytes"]
        self.assertEqual(encoded_savings, 892)

    def test_numeric_fixture_and_drift_detection(self):
        path = files("encore_harness").joinpath("ui", "xml-context.json")
        raw = json.loads(path.read_bytes())
        self.assertTrue(all(type(v) is int and v >= 0 for rec in raw for v in rec.values()))
        raw[-1]["cached"] += 1
        with patch.object(context_replay, "files") as source:
            source.return_value.joinpath.return_value.read_bytes.return_value = json.dumps(raw)
            with self.assertRaisesRegex(ValueError, "measurements changed"):
                context_replay.recompute()
        original = Context.quote

        def drift(*args):
            return dict(original(*args), decision="append")

        with (
            patch.object(Context, "quote", drift),
            self.assertRaisesRegex(ValueError, "decisions differ"),
        ):
            context_replay.recompute()
