"""Exercise web workspace changes without provider calls or running project code on the host."""

import json
import os
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from encore_harness import activity, control, demo_output, unified, workspace
from encore_harness.engine.sandbox import production


class Workspace(unittest.TestCase):
    def test_only_consistent_node_test_summaries_can_report_a_pass(self):
        rows = []
        counts = "# tests 2\n# pass 2\n# fail 0\n# cancelled 0\n# skipped 0\n# todo 0\n"
        with activity.listen(rows.append):
            for rc, log in ((0, counts), (1, counts), (0, counts.replace("pass 2", "pass 1"))):
                activity.action("main", "node --test", {}, result=dict(returncode=rc, output=log))
        self.assertEqual(
            [e["kind"] for e in rows], ["tests_passed", "command_failed", "command_done"]
        )

    def test_paths_accept_non_python_and_tests_without_widening_benchmark(self):
        for name in ("README.md", "lib/a.go", "lib/a.ts", "tests/test_amount.py", "src/a.rs"):
            self.assertTrue(workspace.eligible(name))
            self.assertFalse(production(name))
        for name in (
            "",
            "../dir.ts",
            "/absolute",
            "a\nb",
            ".git/config",
            ".env",
            "foo/.github/workflows/run.yml",
            "dist/bundle.js",
            "private_key.txt",
            "credentials.json",
            "keys/foo.PEM",
            "src/library.dll",
            "node_modules/dep.ts",
            "env/local",
            "data.db",
            "id_rsa",
        ):
            self.assertFalse(workspace.eligible(name), name)

    def test_filtered_text_add_edit_delete_and_newline_roundtrip(self):
        before = {"src/app.js": b"let x = 1", "gone.md": b"a\nb", "empty.txt": b""}
        after = {"src/app.js": "let x = 3", "docs/test.md": "New.\n", "empty.new": ""}
        delta = {**after, "empty.txt": None, "gone.md": None}
        with TemporaryDirectory() as folder:
            repo = Path(folder)
            for name, data in before.items():
                (repo / name).parent.mkdir(exist_ok=True)
                (repo / name).write_bytes(data)
            env = dict(PATH=os.defpath, HOME=folder, GIT_CONFIG_NOSYSTEM="1")
            diff = workspace.render_patch(before, delta).encode()
            subprocess.run(
                ["git", "apply", "-"],
                cwd=folder,
                env=env,
                input=diff,
                check=True,
                capture_output=True,
            )
            self.assertEqual(
                {
                    p.relative_to(repo).as_posix(): p.read_text()
                    for p in repo.rglob("*")
                    if p.is_file()
                },
                after,
            )
        self.assertIn("+++ /dev/null", demo_output.changes(before, ["gone.md"], {}, delta)["patch"])

    def test_export_guards_against_unsafe_text_and_unsupported_files(self):
        box = workspace.RepositoryBox(b"")
        files = {"src/a.ts": b"before\n"}
        with patch.object(box, "py") as call:
            call.return_value.returncode = 0
            call.return_value.stdout = json.dumps(
                {"src/a.ts": None, "../file": "bad", ".env": "hidden", "tests/a.js": "ok"}
            ).encode()
            self.assertEqual(box.export(files), {"src/a.ts": None, "tests/a.js": "ok"})
            for invalid in (None, "some\0content", "password = 'not-a-real-key'", 42):
                call.return_value.stdout = json.dumps({"new.js": invalid}).encode()
                with self.assertRaises(ValueError):
                    box.export(files)

    def test_no_reuse_of_the_benchmark_prompt_or_leakage_of_answer(self):
        text = workspace.prompt("Write tests for the existing CLI.", {}, "\nVerified advice.")
        self.assertIn("Verified advice.", text)
        self.assertIn("Write tests", text)
        self.assertNotIn("Keep tests and configuration unchanged", text)
        self.assertNotIn("pytest", text)

    def test_review_uses_the_final_edit_and_real_exit_codes(self):
        row = dict(cmd="cat a.js", rc=0, text="an observation")
        trace = dict(events=[row, row], changes={"a.js": "hello"}, last_edit=2)
        report = workspace.review(trace)
        self.assertEqual((report["repeated"], report["post_edit_commands"]), (1, 0))
        self.assertIn("No separate command", report["finding"])
        trace["events"].append(dict(cmd="unknown", rc=127, text="unavailable"))
        self.assertIn("unavailable", workspace.review(trace)["finding"])
        self.assertEqual(workspace.review(trace)["failure_exits"], 1)
        self.assertNotIn("an observation", str(workspace.review(trace)))

    def test_self_authored_tests_cannot_authorize_a_patch_or_feed_a_policy_vote(self):
        with TemporaryDirectory() as tmp:
            meta = dict(workspace=True, task="Add a feature and tests", base="base")
            main = dict(
                status="Submitted",
                task=meta,
                changes={"a.py": "value = 2", "tests/test_a.py": "assert True"},
                events=[],
                receipts=[],
                experience={"hits": []},
            )
            rows = []
            with (
                patch.object(unified, "work", return_value=main),
                patch.object(unified, "schedule", side_effect=AssertionError("No comparison")),
                patch.object(
                    unified.navigation_feedback, "feedback", side_effect=AssertionError("No vote")
                ),
                activity.listen(rows.append),
            ):
                start = control.initial()
                state, event, trace = unified.run_job(
                    start,
                    meta,
                    {"a.py": b"value = 1"},
                    unified.JobMeter(0.1, root=Path(tmp)),
                    "workspace",
                    Path(tmp),
                )
            self.assertIs(trace, main)
            self.assertEqual(len(state["seen"]), 1)
            self.assertEqual(state["current"], start["current"])
            self.assertEqual(event["decision"], "manual_review")
            self.assertIn("trace_review", [row["kind"] for row in rows])
            self.assertNotIn("navigation", event)
            self.assertFalse(workspace.independent_scope(dict(changes={"gone.py": None})))
