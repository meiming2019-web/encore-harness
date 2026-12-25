"""The editable XML example runs the actual job pipeline, never a recorded solution."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from encore_harness import memory_replay, navigation_feedback, unified, web, xml_example
from encore_harness.engine.core import load


class LiveXml(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(unified, "ROOT", self.root))
        self.enterContext(patch.dict(os.environ, DEEPSEEK_API_KEY="offline-test"))
        self.enterContext(
            patch("http.client.HTTPSConnection", side_effect=AssertionError("offline"))
        )
        self.run = self.enterContext(patch.object(unified, "work", side_effect=self.worker))
        self.check = self.enterContext(patch.object(xml_example, "verify"))
        self.check.return_value = dict(passed=True, summary="Verified in test")
        self.schedule = self.enterContext(
            patch.object(unified, "schedule", return_value=("observe", {"reason": "no_cues"}))
        )
        self.enterContext(
            patch.object(navigation_feedback, "verified", return_value="no_stable_failure")
        )
        self.monitor = web.Monitor()
        self.assertEqual(self.monitor.connect({"sample": "xmltodict"})[0], 200)
        self.addCleanup(self.monitor._download.cleanup)

    def worker(self, label, policy, actions, *, meta, navigator, **kwargs):
        self.assertEqual(label, "main")
        self.assertNotIn(xml_example.CHECK, navigator.files)
        self.assertNotIn("acceptance", meta)
        navigator.start()
        return dict(
            task=meta,
            status="Submitted",
            changes={"xmltodict.py": "test body"},
            navigation=dict(initial=navigator.initial_ranking(False)),
            notes=[],
            experience={"hits": []},
            events=[],
            receipts=[],
            budget=[26, 400000, 1900],
        )

    def submit(self, task, *, bundled=True):
        repo = self.monitor.repo
        snapshot = dict(self.monitor.selection)
        if not bundled:
            snapshot.pop("sample")
        job = web.Job(task, 0.2, repo=repo, snapshot=snapshot)
        self.monitor._execute(job)
        self.assertIsNone(job.error)
        return job.result

    def test_fresh_runs_grade_their_own_patch_without_giving_retries_an_extra_vote(self):
        status = self.monitor.status()
        self.assertEqual(set(status["xml_tasks"]), {"en", "zh-CN"})
        for task in status["xml_tasks"].values():
            result = self.submit(task)
            self.assertIs(result["accepted_by_independent_tests"], True)
            self.assertEqual(self.check.call_args.args[1], Path(result["output"]))
            self.assertEqual(result["history"], 0)
            self.assertEqual(result["next_history"], 1)
            self.assertEqual(result["navigation_signal"], "no_stable_failure")
            self.assertEqual(result["insights"]["memory"]["eligible_votes"], 8)
            self.assertIsNone(result["insights"]["memory"]["first_changed"])
            self.assertEqual(result["insights"]["after"]["navigation"], 8)
            self.assertEqual(load(result["audit"])["acceptance"]["passed"], True)
            retry = self.submit(task)
            self.assertNotEqual(result["output"], retry["output"])
            self.assertEqual(retry["decision"], "duplicate")
            self.assertFalse(retry["insights"]["committed"])
        self.assertEqual(self.run.call_count, 4)
        self.assertEqual(self.check.call_count, 4)

    def test_failed_or_unavailable_acceptance_cannot_update_history(self):
        for passed in (False, None):
            self.check.return_value = dict(passed=passed, summary="No acceptance")
            result = self.submit(xml_example.TASK)
            self.assertIs(result["accepted_by_independent_tests"], passed)
            self.assertFalse(result["insights"]["committed"])
            self.assertEqual(result["next_history"], 0)
        self.schedule.assert_not_called()
        self.assertFalse(list(self.root.rglob("state.json")))

    def test_custom_task_and_manual_copy_never_receive_template_votes_or_grading(self):
        with patch.object(memory_replay, "development_votes", side_effect=AssertionError("leak")):
            for result in (
                self.submit("An edited request"),
                self.submit(xml_example.TASK, bundled=False),
            ):
                self.assertIsNone(result["accepted_by_independent_tests"])
                self.assertEqual(result["insights"]["memory"]["eligible_votes"], 0)
        self.check.assert_not_called()
