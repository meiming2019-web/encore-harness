"""The web input is data until it reaches the isolated runner."""

import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from encore_harness import submission
from encore_harness.engine.cli import committed
from encore_harness.engine.core import save
from encore_harness.engine.sandbox import patch as diff

TASK = "Fix the returned amount."
CODE = "src/pkg/amount.py"
TEST = "tests/unit/test_amount.py"
FILES = {
    CODE: b"def amount():\n    return 0\n",
    "src/pkg/__init__.py": b"",
    TEST: b"from pkg.amount import amount\ndef test_amount(): assert amount() == 1\n",
    "other_test.py": b"def test_other(): assert True\n",
}
FIXED = "def amount():\n    return 1\n"


def item(path="main.py", content="value = 1\n"):
    return dict(path=path, content=content)


class Submission(unittest.TestCase):
    def test_pasted_files_without_final_newline_generate_an_applicable_diff(self):
        for before, after in (
            ("value = 1", "value = 2\n"),
            ("value = 1\n", "value = 2"),
            ("value = 1", "value = 2"),
        ):
            files = {"main.py": before.encode()}
            with submission.repository(files) as repo:
                patch_text = diff(files, {"main.py": after})
                subprocess.run(
                    ["git", "apply", "-"],
                    input=patch_text.encode(),
                    cwd=repo,
                    capture_output=True,
                    check=True,
                )
                self.assertEqual((repo / "main.py").read_bytes(), after.encode())

    def test_snapshot_is_exact_and_temporary(self):
        records = [item(n, body.decode()) for n, body in FILES.items()]
        self.assertEqual(submission.validate(records), FILES)
        with submission.repository(FILES) as repo:
            self.assertEqual(committed(repo)[1], FILES)
        self.assertFalse(repo.exists())
        with self.assertRaises(ValueError), submission.repository({"../file.py": b"x"}):
            self.fail("Unsafe file reached Git")

    def test_reject_unsafe_inputs(self):
        bad = [
            None,
            [],
            [None],
            [{}],
            [dict(item(), extra=False)],
            [item(None)],
            [item(content=1)],
            [item("test_amount.py")],
            [item("tests/x.py")],
            [item(content="  ")],
            [item(), item()],
            [item(), item("Main.py")],
            [item("Pkg/a.py"), item("pkg/b.py")],
            [item("main.py/sub.py"), item()],
            [item(content="\ud800")],
            [item(content="a\0b")],
            [item(content="\x1b[31m")],
            [item(content="\u202e")],
            [item(f"a{i}.py") for i in range(submission.MAX_FILES + 1)],
            [item(content="\u00e9" * (submission.MAX_BYTES // 2)), item("another.py")],
        ]
        for name in (
            "../bad.py",
            ".git/hooks/post-commit",
            ".hidden.py",
            "/etc/a.py",
            "x\\bad.py",
            "C:/a.py",
            "a//b.py",
            "bad.py\n",
            "pkg/../b.py",
            "pkg/.env",
            "app.js",
            "-a.py",
            "vendor/a.py",
            "build/a.py",
            "node_modules/a.py",
            "setup.py",
            "sitecustomize.py",
        ):
            bad.append([item(name), item("app.py")])
        for i, rows in enumerate(bad):
            with self.subTest(i=i), self.assertRaises(ValueError):
                submission.validate(rows)

    def test_no_secrets_or_input_echo(self):
        for token in ("api_key", "access_token", "secret", "password"):
            with self.assertRaises(ValueError) as caught:
                submission.validate([item(content=f"{token} = 'private-value'")])
            self.assertNotIn("private-value", str(caught.exception))

    def test_size_limit_counts_utf8_bytes(self):
        body = "\u00e9" * (submission.MAX_BYTES // 2)
        self.assertEqual(submission.validate([item(content=body)]), {"main.py": body.encode()})


class Verification(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())).resolve() / "result.diff"
        self.grader = self.enterContext(patch.object(submission.grading, "exercise"))
        self.export({CODE: FIXED})

    def export(self, changes, status="Submitted"):
        save(
            self.path.with_name("trace.json"),
            dict(status=status, task=dict(task=TASK), changes=changes),
        )
        self.path.write_text(diff(FILES, changes))

    def test_verify_uses_original_tests_and_actual_patch(self):
        self.grader.return_value = dict(
            rc=0,
            cases={TEST + "::test_amount": "pass", "other_test.py::test_other": "pass"},
            errors=[],
        )
        result = submission.verify(FILES, self.path, TASK)
        self.assertTrue(result["passed"])
        self.assertEqual(result["patch"], self.path.read_text())
        self.grader.assert_called_once_with(
            {**FILES, CODE: FIXED.encode()}, sorted([TEST, "other_test.py"])
        )

    def test_no_tests_means_unknown_not_a_pass(self):
        result = submission.verify({CODE: FILES[CODE]}, self.path, TASK)
        self.assertIsNone(result["passed"])
        self.assertEqual(result["patch"], self.path.read_text())
        self.grader.assert_not_called()

    def test_failures_skips_and_unavailable_grader_cannot_pass(self):
        for rc, cases, errors in (
            (1, {"case": "failed"}, []),
            (0, {"case": "skip"}, []),
            (0, {}, []),
            (2, {}, ["private"]),
            (-1, {}, ["timeout"]),
        ):
            self.grader.return_value = dict(rc=rc, cases=cases, errors=errors)
            result = submission.verify(FILES, self.path, TASK)
            self.assertFalse(result["passed"])
            self.assertNotIn("private", result["summary"])
        self.grader.side_effect = RuntimeError("private")
        result = submission.verify(FILES, self.path, TASK)
        self.assertIsNone(result["passed"])
        self.assertNotIn("private", result["summary"])

    def test_reject_tampered_or_unsafe_artifacts(self):
        def rejected():
            result = submission.verify(FILES, self.path, TASK)
            self.assertFalse(result["passed"])
            self.assertEqual(result["patch"], "")
            self.grader.assert_not_called()

        for name in (TEST, "../evil.py", "src/test_fake.py", "src/conftest.py", "extra.py"):
            self.export({name: FIXED})
            rejected()
        self.export({CODE: FIXED + "# api_key=private\n"})
        rejected()
        self.export({CODE: FIXED}, "Budget")
        rejected()
        self.export({CODE: FIXED})
        self.assertFalse(submission.verify(FILES, self.path, "other task")["passed"])
        self.path.write_text("tampered")
        rejected()
        self.path.write_bytes(b"x" * (2 * submission.MAX_BYTES + 1))
        rejected()
        self.export({CODE: FIXED})
        self.path.symlink_to(self.path.rename(self.path.with_suffix(".other")))
        rejected()
