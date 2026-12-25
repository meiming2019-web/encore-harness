"""Drive the Mini loop with local replies and check the truth of every visible transition."""

import io
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from encore_harness import activity, navigation, runner, unified
from encore_harness.engine.core import Meter, digest, save
from encore_harness.engine.sandbox import pack
from encore_harness.policy import seed

FILES = {"src/unit.py": b"target = 1\n", "tests/test_unit.py": b"assert target == 2\n"}
META = dict(base="head", task="PRIVATE_ISSUE Fix target in src/unit.py")
NOTE = "PRIVATE_HINT to check the caller"
READ = "cat src/unit.py"
TEST = "python -m pytest -q tests/test_unit.py"
EDIT = "sed -i 's/target = 1/target = 2/' src/unit.py"


class Shell:
    def __init__(self, packed):
        self.edited = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def export(self, files):
        return {"src/unit.py": "target = 2\n"} if self.edited else {}

    def run(self, cmd):
        if cmd == READ:
            return dict(output="PRIVATE_OUTPUT" * 80, returncode=0)
        if cmd == EDIT:
            self.edited = True
            return dict(output="", returncode=0)
        assert cmd == TEST
        return dict(
            output="2 passed" if self.edited else "1 failed", returncode=int(not self.edited)
        )


class Offline(Meter):
    def __init__(self, path, messages, omit=False):
        super().__init__(0.5, root=path)
        self.actions = iter([dict(command=c) for c in messages] + [dict(submit=True)])
        self.omit = omit

    def ask(self, scope, messages, tools=None, limit=1300):
        response = next(self.actions)
        key = digest([scope, messages])
        self.account(key, reserve=300)
        self.account(key, paid=250)
        save(
            self.root / "receipts" / key[:2] / (key + ".json"),
            dict(body=dict(messages=[] if self.omit else messages)),
        )
        bill = dict(key=key, units=250, input=10, output=5, cached=3, flat=30)
        return dict(content=json.dumps(response)), bill


class Hint:
    def __init__(self):
        self.log = []

    def fetch(self, when, text, step):
        if when != "issue":
            return ""
        self.log.append(dict(note=NOTE, choice="memory", step=0))
        return NOTE


class Activity(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(
            patch("http.client.HTTPSConnection", side_effect=AssertionError("offline"))
        )

    def run_worker(self, scope, *, omit=False, commands=(TEST, EDIT, TEST), hint=True, demo=False):
        root = self.tmp / scope
        meter = Offline(root, commands, omit)
        rows = []
        with activity.listen(rows.append, demo=demo):
            trace = runner.execute(
                META,
                pack(FILES),
                dict(seed(), context="compact", retain=1),
                meter,
                scope,
                root,
                box=Shell,
                budget=(10, 400000, 1900),
                navigator=navigation.Navigator(FILES, META["task"], {}),
                recall=Hint() if hint else None,
            )
        self.assertEqual(trace["status"], "Submitted")
        return rows, trace

    def test_actions_precede_results_and_only_verified_receipts_count_as_delivery(self):
        rows, trace = self.run_worker("job/main")
        kinds = [r["kind"] for r in rows]
        self.assertEqual(
            [k for k in kinds if k != "model"],
            [
                "recall_pending",
                "recall",
                "test",
                "tests_failed",
                "edit",
                "edited",
                "test",
                "tests_passed",
                "submitted",
            ],
        )
        self.assertEqual(rows[-1]["tokens"], 60)
        self.assertEqual(rows[-1]["paid_cny"], 1000 / 1e8)
        self.assertEqual(trace["policy"], dict(seed(), context="compact", retain=1))
        self.assertIn("unit.py", {r.get("file") for r in rows})
        details = {r["kind"]: r["detail"] for r in rows}
        self.assertIn("1 failed. Exit code 1.", details["tests_failed"])
        self.assertIn("1 file changed starting at line 1", details["edited"])
        self.assertIn("2 passed", details["tests_passed"])
        self.assertFalse(
            any(k in json.dumps(rows) for k in ("PRIVATE", "src/", "target = ", "sed -i", "pytest"))
        )
        for row in rows:
            if row["actor"] == "agent":
                self.assertEqual(row["impact"], "ordinary")
        missing, _ = self.run_worker("missing/main", omit=True)
        self.assertIn("recall_pending", [r["kind"] for r in missing])
        self.assertNotIn("recall", [r["kind"] for r in missing])

    def test_actual_interventions_follow_repeat_and_differ_from_shadow(self):
        rows, _ = self.run_worker("repeat/main", commands=(READ, READ, EDIT), hint=False)
        kinds = [r["kind"] for r in rows if r["impact"] == "intervene"]
        self.assertIn("dedup", kinds)
        self.assertIn("context", kinds)
        self.assertIn("guidance", kinds)
        shadow, _ = self.run_worker("job/shadow")
        self.assertTrue(
            all(
                r["worker"] == "shadow" and r["impact"] == "compare" and r["phase"] == "verify"
                for r in shadow
            )
        )

    def test_public_demo_tracks_observations_and_only_shows_a_delivered_hint(self):
        rows, _ = self.run_worker("demo/main", demo=True, commands=(READ, TEST, EDIT, TEST))
        evidence = {row["kind"]: row.get("output", {}) for row in rows}
        self.assertEqual(evidence["read"], {"command": READ})
        self.assertIn("PRIVATE_OUTPUT", evidence["read_done"]["console"])
        self.assertNotIn("hint", evidence["recall_pending"])
        self.assertEqual(evidence["recall"], {"hint": NOTE})
        self.assertEqual(evidence["test"], {"command": TEST})
        self.assertEqual(evidence["tests_failed"], dict(command=TEST, console="1 failed", exit=1))
        self.assertEqual(evidence["edit"], dict(command=EDIT))
        self.assertIn("-target = 1\n+target = 2", evidence["edited"]["patch"])
        self.assertEqual(evidence["edited"]["patch"], evidence["submitted"]["patch"])
        self.assertEqual(evidence["tests_passed"]["exit"], 0)
        self.assertIn("2 passed", evidence["tests_passed"]["console"])
        self.assertNotIn("PRIVATE_ISSUE", json.dumps(rows))
        absent, _ = self.run_worker("absent/main", omit=True, demo=True)
        self.assertNotIn(NOTE, json.dumps(absent))
        private, _ = self.run_worker("private/main")
        self.assertTrue(all("output" not in row for row in private))

    def test_demo_python_edit_with_tests_and_reversion_use_consecutive_states(self):
        before = {"src/unit.py": "target = 2\n"}
        after = {"src/unit.py": "target = 3\n"}
        cmd = "python - <<'PY'\nprint('sample')\nPY\n" + TEST
        rows = []
        with activity.listen(rows.append, demo=True):
            activity.action("main", cmd, FILES)
            activity.action(
                "main",
                cmd,
                FILES,
                result=dict(output="sample\n2 passed in 0.02s\n", returncode=0),
                changed=list(after),
                previous=before,
                current=after,
            )
            activity.action(
                "main",
                "python restore.py",
                FILES,
                result=dict(output="", returncode=0),
                previous=after,
                current={},
            )
            activity.action(
                "main", TEST + " | tail", FILES, result=dict(output="2 passed", returncode=0)
            )
        self.assertEqual(
            [r["kind"] for r in rows],
            ["command", "edited", "tests_passed", "edited", "command_done"],
        )
        self.assertEqual(rows[0]["output"], {"command": cmd})
        self.assertIn("-target = 2\n+target = 3", rows[1]["output"]["patch"])
        self.assertIn("2 passed", rows[2]["output"]["console"])
        self.assertIn("-target = 3\n+target = 1", rows[3]["output"]["patch"])

    def test_demo_excerpts_are_bounded_and_cannot_leak_into_another_listener(self):
        rows, hidden = [], []
        with activity.listen(rows.append, demo=True):
            activity.action("main", "echo sk-123456789", FILES)
            activity.action(
                "main",
                "cat file.py",
                FILES,
                result=dict(output="X" * 5000 + "\nlast line", returncode=0),
            )
            activity.emit(
                "test",
                "Test",
                "Test",
                output=dict(
                    command="cat /Users/private/a",
                    console="Authorization: Bearer unknown_value",
                    hint="api_key=hide-me",
                    facts=[["Sample", "password=hidden"]],
                    raw_reply="model-text",
                ),
            )
            with activity.listen(hidden.append):
                activity.action("main", READ, FILES)
            activity.final_patch("main", FILES, {"src/unit.py": "target = 2\n"})
            activity.final_patch("shadow", FILES, {"src/unit.py": "target = 3\n"})
            activity.finish(
                dict(
                    decision="observe",
                    navigation=dict(outcome="recorded", verification="reproduced_and_fixed"),
                ),
                0,
                True,
            )
        self.assertNotIn("output", hidden[0])
        self.assertLessEqual(len(rows[1]["output"]["console"]), 2400)
        self.assertTrue(rows[1]["output"]["console"].endswith("last line"))
        self.assertNotRegex(
            json.dumps(rows), r"sk-123|/Users/|unknown_value|hide-me|model-text|password="
        )
        self.assertIn("Reproduced and fixed", json.dumps(rows[-1]["output"]["facts"]))
        self.assertIn("+target = 2", rows[-1]["output"]["patch"])
        self.assertNotIn("+target = 3", rows[-1]["output"]["patch"])

    def test_isolated_listeners_and_failures_do_not_break_work(self):
        def fail(_):
            raise OSError("viewer closed")

        rows = []
        with activity.listen(rows.append):
            with activity.listen(fail):
                activity.emit("monitoring", "Watching", "Nothing changed.")
            with ThreadPoolExecutor(1) as pool:
                pool.submit(activity.emit, "other", "Unrelated", "Other task").result()
            activity.action("main", "cat secret.py", {"secret.py": b"private"})
        activity.emit("other", "Later", "Outside run")
        self.assertEqual(len(rows), 1)
        self.assertNotIn("file", rows[0])

    def test_candidate_proposal_promotion_and_rollback_are_distinct(self):
        for decision, impact in [
            ("candidate", "learn"),
            ("promote", "learn"),
            ("rollback", "withdraw"),
            ("reuse", "observe"),
            ("duplicate", "observe"),
            ("wait", "observe"),
        ]:
            with self.subTest(decision=decision):
                rows = []
                with activity.listen(rows.append):
                    activity.finish(
                        dict(
                            decision=decision,
                            branch="experience",
                            learning=dict(choice="memory", created="id"),
                        ),
                        0,
                        True,
                    )
                self.assertEqual([r["kind"] for r in rows], [decision, "finished"])
                self.assertEqual(rows[0]["impact"], impact)
                if decision == "candidate":
                    self.assertIn("candidate", rows[0]["title"])
                if decision == "rollback":
                    self.assertIn("withdrawn", rows[0]["title"])

    def test_repository_shell_prefix_and_piped_test_output(self):
        rows = []
        with activity.listen(rows.append, demo=True):
            activity.action("main", "cd /job && grep -n amount lib.py", FILES)
            cmd = "cd /job && python -m pytest tests -q 2>&1 | tail -15"
            activity.action("main", cmd, FILES)
            activity.action("main", cmd, FILES, result=dict(output="1 error", returncode=0))
        self.assertEqual([r["kind"] for r in rows], ["read", "test", "command_done"])
        self.assertIn("cannot confirm", rows[-1]["detail"])
        self.assertEqual(rows[-1]["output"]["command"], cmd)

    def test_no_success_for_piped_tests_and_no_unapproved_claim(self):
        rows = []
        with activity.listen(rows.append):
            activity.action(
                "main", TEST + " | tail", FILES, result=dict(output="2 passed", returncode=0)
            )
            activity.matched("main", SimpleNamespace(log=[dict(reason="unapproved")]))
        self.assertEqual([r["kind"] for r in rows], ["command_done", "recall_skipped"])

    def test_only_safe_counts_from_the_last_test_summary_are_visible(self):
        rows = []
        with activity.listen(rows.append):
            for text, rc in [
                ("PRIVATE 42 failed\n=== 1 failed, 3 passed, 1 warning in 0.02s ===\n", 1),
                ("PRIVATE\nRan 5 tests in 0.015s\n\nFAILED (failures=1, errors=1, skipped=1)\n", 1),
                ("Ran 2 tests in 0.12s\n\nOK\n", 0),
                ("PRIVATE 42 failed but truncated", 1),
                ("PRIVATE", 124),
            ]:
                activity.action("main", TEST, FILES, result=dict(output=text, returncode=rc))
        self.assertEqual(rows[0]["detail"], "1 failed, 3 passed. Exit code 1.")
        self.assertEqual(
            rows[1]["detail"], "Ran 5 tests, 1 failed, 1 error, 1 skipped. Exit code 1."
        )
        self.assertIn("Ran 2 tests", rows[2]["detail"])
        self.assertEqual(rows[4]["kind"], "command_failed")
        self.assertIn("Exit code 124", rows[4]["detail"])
        self.assertNotIn("42", json.dumps(rows))
        self.assertNotIn("PRIVATE", json.dumps(rows))

    def test_change_location_uses_the_last_working_copy_and_preserves_privacy(self):
        rows = []
        previous = {"src/unit.py": "PRIVATE\nold\n"}
        current = {"src/unit.py": "PRIVATE\nnew\n"}
        with activity.listen(rows.append):
            for changed in [["src/unit.py"], ["src/unit.py", "src/other.py"]]:
                activity.action(
                    "main",
                    EDIT,
                    FILES,
                    result=dict(output="", returncode=0),
                    changed=changed,
                    previous=previous,
                    current=current,
                )
        self.assertIn("starting at line 2", rows[0]["detail"])
        self.assertIn("2 files changed", rows[1]["detail"])
        self.assertNotIn("line", rows[1]["detail"])
        self.assertNotIn("PRIVATE", json.dumps(rows))
        self.assertNotIn("src/", json.dumps(rows))

    def test_preparing_a_paid_request_cannot_announce_an_approval(self):
        rows = []
        meter = unified.JobMeter(0.01, root=self.tmp)
        with (
            activity.listen(rows.append),
            patch.object(Meter, "ask", side_effect=RuntimeError("limit")),
        ):
            for suffix in ("create/0", "router/0", "propose", "review", "probe"):
                with self.assertRaises(RuntimeError):
                    meter.ask("job/" + suffix, [])
        self.assertEqual([r["kind"] for r in rows], ["authoring"] * 3 + ["review", "checking"])
        self.assertFalse(any("approved" in r["title"] for r in rows))

    def test_only_metered_harness_replies_get_a_response_event(self):
        meter = unified.JobMeter(0.01, root=self.tmp)
        purposes = {
            "review": "Draft review",
            "probe": "Focused test",
            "propose": "Strategy proposal",
            "create/0": "Lesson",
            "router/0": "Decision rule",
            "critique": "Rule critique",
            "correction": "Rule correction",
        }
        rows = []
        with activity.listen(rows.append, demo=True), patch.object(Meter, "ask") as ask:
            for suffix in [*purposes, "main", "shadow", "analysis/job"]:
                bill = dict(
                    key=digest(suffix), reply=digest("PRIVATE"), units=600, input=2, output=1
                )
                ask.return_value = (dict(content="PRIVATE_RESPONSE"), bill)
                meter.ask(scope="PRIVATE/" + suffix, messages=[])
                activity.receipt(meter, bill)
        replies = [row for row in rows if row["kind"] == "model_reply"]
        self.assertEqual(
            [r["title"] for r in replies], [p + " response received" for p in purposes.values()]
        )
        self.assertEqual([r["tokens"] for r in replies], [3 * i for i in range(1, 8)])
        for row in replies:
            self.assertEqual(
                (row["actor"], row["phase"], row["impact"]), ("harness", "verify", "observe")
            )
            self.assertNotIn("output", row)
        self.assertNotIn("PRIVATE", json.dumps(rows))
        self.assertNotIn(bill["reply"], json.dumps(rows))

    def test_missing_or_repeated_bills_cannot_confirm_a_second_review(self):
        meter = unified.JobMeter(0.01, root=self.tmp)
        rows = []
        bill = dict(key=digest("one"), reply=digest("reply"), units=600, input=2, output=1)
        bills = [{}, dict(bill, key=None), dict(bill, key=digest("two"), reply=None), bill, bill]
        with activity.listen(rows.append), patch.object(Meter, "ask") as ask:
            for item in bills:
                ask.return_value = (dict(content="{}"), item)
                meter.ask("job/review", [])
        self.assertEqual([r["kind"] for r in rows], ["review"] * 4 + ["model_reply", "review"])

    def test_cli_emits_a_saved_decision_only_after_commit(self):
        rows = []

        def capture(row):
            rows.append((row["kind"], bool(list(self.tmp.rglob("state.json")))))

        from encore_harness import control

        state = control.initial()
        event = dict(
            decision="promote",
            branch="experience",
            learning=dict(choice="memory"),
            learning_committed=True,
            main_paid=0,
        )
        trace = dict(status="Submitted", changes={"src/unit.py": "target = 2\n"})
        with (
            patch.object(unified, "ROOT", self.tmp),
            patch.object(unified, "committed", return_value=("rev", FILES)),
            patch.object(unified, "run_job", return_value=(state, event, trace)),
            patch.dict(os.environ, {"DEEPSEEK_API_KEY": "offline"}),
            activity.listen(capture),
            redirect_stdout(io.StringIO()) as output,
        ):
            unified.main(["--task", META["task"], "--live"])
        self.assertEqual(rows, [("monitoring", False), ("promote", True), ("finished", True)])
        self.assertTrue(json.loads(output.getvalue())["review_required"])
