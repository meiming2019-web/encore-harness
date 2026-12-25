"""The public sample starts clean and only the main production patch is checked."""

import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from encore_harness import demo
from encore_harness.engine.cli import committed
from encore_harness.engine.core import save
from encore_harness.engine.sandbox import patch as diff


class Demo(unittest.TestCase):
    def setUp(self):
        self.repo = self.enterContext(demo.repository())
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.path = root / "result.diff"
        self.grader = self.enterContext(patch.object(demo.grading, "exercise"))
        self.passing = {
            "tests/test_renderer.py::test_empty": "pass",
            "tests/test_renderer.py::test_increment": "pass",
        }
        self.grader.return_value = dict(rc=0, errors=[], cases=self.passing)
        source = demo.ORIGINAL["renderer.py"].decode()
        self.fixed = source.replace("return increment(x)", "return increase_renderer(x)")
        self.export({"renderer.py": self.fixed})

    def export(self, changes, status="Submitted"):
        trace = dict(status=status, task=dict(task=demo.TASK), changes=changes)
        save(self.path.with_name("trace.json"), trace)
        self.path.write_text(diff(demo.ORIGINAL, changes))

    def test_fresh_disposable_committed_fixture(self):
        self.assertEqual(committed(self.repo)[1], demo.ORIGINAL)
        with demo.repository() as second:
            self.assertNotEqual(self.repo, second)
            self.assertEqual(committed(second)[1], demo.ORIGINAL)
        self.assertFalse(second.exists())

    def test_grade_the_actual_export_without_mutating_the_checkout(self):
        result = demo.verify(self.repo, self.path)
        self.assertTrue(result["passed"])
        self.assertEqual(result["patch"], self.path.read_text())
        self.grader.assert_called_once_with(
            {**demo.ORIGINAL, "renderer.py": self.fixed.encode()}, [demo.TEST]
        )
        self.assertEqual(
            subprocess.check_output(["git", "status", "--porcelain"], cwd=self.repo), b""
        )

    def test_no_success_on_missing_failed_or_skipped_test_or_unavailable_grader(self):
        for cases in (
            {},
            {"unexpected": "pass"},
            {**self.passing, demo.TEST + "::test_empty": "skip"},
            {**self.passing, demo.TEST + "::test_increment": "failed"},
        ):
            self.grader.return_value = dict(rc=0, errors=[], cases=cases)
            self.assertFalse(demo.verify(self.repo, self.path)["passed"])
        self.grader.side_effect = RuntimeError("private Docker diagnostic")
        report = demo.verify(self.repo, self.path)
        self.assertFalse(report["passed"])
        self.assertNotIn("private", report["summary"])

    def test_invalid_artifacts_do_not_reach_the_grader_or_browser(self):
        def rejected():
            result = demo.verify(self.repo, self.path)
            self.assertFalse(result["passed"])
            self.assertEqual(result["patch"], "")
            self.grader.assert_not_called()

        for key in (demo.TEST, "../renderer.py", "/tmp/renderer.py", "extra.py"):
            self.export({key: self.fixed})
            rejected()
        self.export({"renderer.py": self.fixed}, status="Budget")
        rejected()
        self.export({"renderer.py": self.fixed + "# api_key=private\n"})
        rejected()
        self.export({"renderer.py": self.fixed})
        self.path.write_text("unrelated patch")
        rejected()
        self.path.write_bytes(b"x" * 8193)
        rejected()
        self.export({"renderer.py": self.fixed})
        target = self.path.rename(self.path.with_suffix(".other"))
        self.path.symlink_to(target)
        rejected()
