"""Exercise real stream writes with an offline scripted worker, then read only sanitized facts."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from encore_harness import memory_index, memory_replay, series, unified, xml_example
from encore_harness.engine.core import digest, load, save

XML_URL = "https://github.com/martinblech/xmltodict"


class History(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {"DEEPSEEK_API_KEY": "offline"}))
        self.enterContext(patch("http.client.HTTPSConnection", side_effect=AssertionError))
        self.enterContext(patch.object(unified, "ROOT", self.root))
        self.enterContext(patch.object(unified, "committed", return_value=("head", series.FILES)))
        self.enterContext(patch.object(unified, "work", side_effect=self.work))
        self.schedule = self.enterContext(
            patch.object(unified, "schedule", return_value=("observe", dict(reason="no_cues")))
        )
        self.signal = self.enterContext(
            patch.object(
                unified.navigation_feedback, "verified", return_value="reproduced_and_fixed"
            )
        )
        self.enterContext(
            patch.object(unified, "Evidence", return_value=Mock(return_value=None, log={}))
        )
        self.clock = 100
        self.historical = False
        self.billing = False

    def work(self, label, policy, actions, *, meta, navigator, out, **kwargs):
        self.clock += 1
        navigator.start()
        navigation = dict(actions=navigator.log, weights=navigator.rules)
        if not self.historical:
            navigation["initial"] = navigator.initial_ranking(True)
        changes = {"xmltodict.py": "private source"}
        for case, module in zip(
            series.CASES, ["delivery.py", "rewards.py", "refunds.py"], strict=True
        ):
            if meta["task"] == case.task:
                changes = {module: "private source"}
        receipts = []
        if self.billing:
            size = 30000 if self.clock == 101 else 40 if policy["window"] == 2048 else 80
            receipts = [dict(units=size * 100, input=size, output=0, cached=0)] * 2
        trace = dict(
            started=self.clock,
            policy=policy,
            task=meta,
            status="Submitted",
            changes=changes,
            experience=dict(hits=[]),
            receipts=receipts,
            events=[dict(cmd="private command", text="private text", rc=0)],
            notes=[],
            navigation=navigation,
        )
        save(out / label / "trace.json", trace)
        return trace

    def submit(self, task, *, url=None, xml=False):
        options = {}
        if url:
            options.update(github_url=url, expected_commit=xml_example.BASE, from_archive=True)
        if xml:
            options.update(
                bundled=True,
                initial_votes=memory_replay.development_votes(),
                verify=lambda *_: dict(passed=True, summary="private test data"),
            )
        files = {xml_example.MODULE: b"# original", xml_example.ORIGINAL: b"pass"}
        with (
            patch.object(unified.github_archive, "read", return_value=files),
            redirect_stdout(io.StringIO()) as output,
        ):
            unified.main(["--repo", str(self.root), "--task", task, "--live"], **options)
        return Path(json.loads(output.getvalue())["audit"]).parent

    def read(self):
        return memory_index.index(self.root)

    def test_empty_and_repeated_reads_do_not_create_or_modify_any_files(self):
        self.assertEqual(self.read(), dict(schema=1, streams=[], skipped=0, truncated=False))
        self.assertEqual(list(self.root.iterdir()), [])
        self.submit("private task")
        files = {p: p.stat().st_mtime_ns for p in self.root.rglob("*")}
        result = self.read()
        self.assertEqual(result, self.read())
        self.assertEqual(files, {p: p.stat().st_mtime_ns for p in self.root.rglob("*")})
        public = json.dumps(result)
        for secret in ("private", "xmltodict.py", str(self.root), "deepseek", "head"):
            self.assertNotIn(secret, public)
        self.assertNotRegex(public, r"[a-f0-9]{32}")
        self.assertIsNone(result["streams"][0]["repo"])

    def test_series_tracks_real_votes_distinct_from_episodes_and_duplicate_retries(self):
        for case in series.CASES:
            self.submit(case.task)
        self.submit(series.CASES[0].task)
        result = self.read()
        self.assertEqual(result["skipped"], 0)
        (stream,) = result["streams"]
        first, second, third, retry = stream["runs"]
        self.assertEqual([r["case"] for r in stream["runs"]], [1, 2, 3, 1])
        self.assertEqual([r["time"] for r in stream["runs"]], [101, 102, 103, 104])
        self.assertEqual([r["eligible_votes"] for r in stream["runs"]], [0, 1, 2, 2])
        self.assertFalse(second["first_changed"])
        # An ordinary checkout has the votes but no paired cost evidence.
        self.assertFalse(third["first_changed"])
        self.assertEqual(third["navigation_utility"]["decision"], "withhold")
        self.assertEqual(third["navigation_utility"]["reason"], "collecting")
        self.assertEqual(first["after"]["learned"], 1)
        self.assertEqual(third["before"]["learned"], 2)
        self.assertEqual(third["feedback"], "recorded")
        self.assertEqual(third["schedule"], "no_cues")
        self.assertEqual(stream["counts"]["episodes"], 3)
        self.assertEqual(stream["counts"]["experiences"], 0)
        self.assertEqual(stream["counts"]["policies"], 0)
        self.assertEqual(retry["decision"], "duplicate")
        self.assertEqual(retry["task"], first["task"])
        self.assertFalse(retry["committed"])
        self.assertEqual(retry["before"], retry["after"])
        self.assertEqual(retry["after"], third["after"])

    def test_xml_preloads_are_not_credited_to_manual_connections_or_new_learning(self):
        self.signal.return_value = "no_stable_failure"
        self.schedule.return_value = "policy", dict(reason="check_policy")
        self.submit(xml_example.TASK, url=XML_URL, xml=True)
        self.submit(xml_example.TASK, url=XML_URL)
        self.submit("private task", url=XML_URL.replace("xmltodict", "XmlToDict"))
        result = self.read()
        self.assertEqual(result["skipped"], 0)
        connected, xml = result["streams"]
        self.assertEqual(connected["source"], "connected")
        self.assertEqual(len(connected["runs"]), 2)
        self.assertEqual(connected["repo"], "martinblech/xmltodict")
        self.assertEqual(connected["preloaded"], 0)
        self.assertEqual(xml["source"], "xml")
        self.assertEqual(xml["preloaded"], len(memory_replay.development_votes()))
        self.assertEqual(xml["counts"]["learned"], 0)
        (run,) = xml["runs"]
        self.assertEqual(run["before"]["navigation"], xml["preloaded"])
        self.assertEqual(run["after"]["navigation"], xml["preloaded"])
        self.assertTrue(run["accepted"])
        self.assertEqual(run["feedback"], "unverified")
        self.assertEqual(run["signal"], "no_stable_failure")
        self.assertEqual(run["proposal"], "defer")
        self.assertEqual(run["credit"], 0)
        self.assertGreater(run["forecast"], 0)
        self.assertEqual(run["policy"], run["next_policy"])
        self.assertNotIn("private", json.dumps(result))

    def test_absent_telemetry_is_not_a_negative_and_foreign_fields_never_escape(self):
        self.historical = True
        folder = self.submit("private task")
        event = load(folder / "decision.json")
        event.update(decision="private decision", schedule=dict(reason="private schedule"))
        event["learning"] = dict(
            proposal=dict(event="private proposal", credit=True, forecast=1e120),
            used="private usage",
            next_version="private version",
        )
        state = load(folder / "state-after.json")
        state.update(chain=digest(event))
        unified.control.commit(state, event, folder, folder.parents[1])
        result = self.read()
        run = result["streams"][0]["runs"][0]
        for key in (
            "eligible_votes",
            "first_changed",
            "decision",
            "schedule",
            "proposal",
            "credit",
            "forecast",
            "used",
            "next_policy",
        ):
            self.assertIsNone(run[key])
        self.assertNotIn("private", json.dumps(result))

    def test_new_candidate_then_paired_evidence_and_confirmation(self):
        def check(files, targets):
            red = files[xml_example.MODULE] == b"# original"
            return dict(rc=int(red), cases={"test": "failed" if red else "pass"}, errors=[])

        self.billing = True
        self.schedule.return_value = "policy", dict(reason="check_policy")
        self.signal.return_value = "no_stable_failure"
        proof = Mock(side_effect=check, log=dict(basis="existing_failure"))
        answer = dict(content=json.dumps(dict(reason="private rationale", edits={"window": 2048})))
        with (
            patch.object(unified, "Evidence", return_value=proof),
            patch.object(unified.JobMeter, "ask", return_value=(answer, dict(units=10))) as ask,
        ):
            paths = [self.submit(str(i) + " " + xml_example.TASK, url=XML_URL) for i in range(4)]
        self.assertEqual(ask.call_count, 1)
        result = self.read()
        self.assertEqual(result["skipped"], 0)
        first, second, third, fourth = result["streams"][0]["runs"]
        self.assertEqual(first["proposal"], "propose")
        self.assertEqual(first["candidate"]["edits"], {"window": 2048})
        self.assertEqual(first["candidate"]["version"], fourth["policy"])
        self.assertIsNone(second["candidate"])
        self.assertEqual(first["after"]["policies"], 1)
        self.assertFalse(first["compared"])
        self.assertEqual(second["trial"], "wait")
        self.assertTrue(second["compared"])
        self.assertEqual(third["trial"], "probation")
        self.assertNotEqual(third["policy"], third["next_policy"])
        self.assertEqual(fourth["policy"], third["next_policy"])
        self.assertEqual(fourth["trial"], "confirmed")
        self.assertNotIn("private", json.dumps(result))
        snapshot = paths[0] / "state-after.json"
        save(snapshot, dict(load(snapshot), trials=[]))
        self.assertEqual(self.read()["streams"], [])

    def test_tampered_trace_chain_or_snapshot_never_supplies_counts(self):
        first = self.submit(series.CASES[0].task)
        second = self.submit(series.CASES[1].task)
        for path in [
            first / "main" / "trace.json",
            first / "decision.json",
            first / "state-after.json",
            second / "state-after.json",
            second.parents[1] / "state.json",
        ]:
            with self.subTest(artifact=path.name):
                original = load(path)
                save(path, dict(original, chain="bad"))
                result = self.read()
                self.assertFalse(result["streams"])
                self.assertGreater(result["skipped"], 0)
                save(path, original)
        self.assertEqual(self.read()["skipped"], 0)

    def test_skip_unavailable_and_linked_artifacts_and_bound_scans(self):
        job = self.submit("private task")
        retry = self.submit("private task")
        file = retry / "main" / "trace.json"
        original = file.read_bytes()
        file.unlink()
        file.symlink_to(job / "main" / "trace.json")
        result = self.read()
        self.assertEqual(len(result["streams"][0]["runs"]), 1)
        self.assertEqual(result["skipped"], 1)
        file.unlink()
        file.write_bytes(original)
        with patch.object(memory_index, "MAX_BYTES", 64):
            self.assertTrue(self.read()["truncated"])
        with patch.object(memory_index, "MAX_JOBS", 1):
            self.assertTrue(self.read()["truncated"])
        with patch.object(memory_index, "MAX_STREAMS", 0):
            self.assertTrue(self.read()["truncated"])
        folder = job.parents[1]
        (folder.parent / ("a" * 64)).symlink_to(folder, target_is_directory=True)
        self.assertEqual(self.read()["skipped"], 1)
