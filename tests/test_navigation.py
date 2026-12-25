"""Exercise real Mini and CLI with deterministic local observations, no provider or Docker."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from encore_harness import (
    activity,
    cli,
    control,
    joint,
    navigation,
    navigation_feedback,
    overlap,
    run_insights,
    runner,
)
from encore_harness.applicability import fingerprint
from encore_harness.engine.core import Meter, PaymentRequired, digest, encode, load, save
from encore_harness.engine.sandbox import pack
from encore_harness.policy import seed

TASK = "Fix parse_unit() in tests/test_lib.py"
FILES = {
    "foo.py": b"def parse_unit(value):\n    return value\n",
    "lib.py": b"from foo import parse_unit\nresult = parse_unit(1)\n",
    "tests/test_lib.py": b"example",
}
CHANGE = {"lib.py": "from foo import parse_unit\nresult = parse_unit(2)\n"}
TEXT = "".join(f"record_{i} = read_one({i})\n" for i in range(10))
BILL = dict(input=20, cached=5, output=1, flat=24, units=1900)
GOOD = "reproduced_and_fixed"


class Box:
    def __init__(self, packed):
        self.changes = {}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def export(self, files):
        return self.changes.copy()

    def run(self, cmd):
        if cmd == "edit":
            self.changes = CHANGE
        return dict(output=TEXT if cmd != "edit" else "", returncode=0)


def script(*commands):
    actions = [dict(command=cmd) for cmd in commands] + [dict(submit=True)]
    return [(dict(content=json.dumps(action)), BILL) for action in actions]


class NavigationTests(unittest.TestCase):
    def test_live_summary_uses_first_receipt_and_serialized_worker_messages(self):
        task = "Fix parse_unit()"
        files = {"PRIVATE.py": b"def parse_unit(x): return x\n" + b"\n" * 10 + b"y=parse_unit(1)\n"}
        vote = dict(helped=["reference"], missed=["definition"])
        memory = {fingerprint(task): vote, "previous": vote, "another": vote}
        nav = navigation.Navigator(files, task, memory)
        rows = []
        plan = SimpleNamespace(main=seed(), audit={"reason": "no_support"})
        with activity.listen(rows.append, demo=True):
            activity.preparing(plan, nav)
        self.assertEqual(rows[-1]["title"], "Changed the starting excerpt")
        self.assertEqual(dict(rows[-1]["output"]["facts"])["Without history"], "PRIVATE.py:1")
        messages_seen = []
        actions = iter(script("cat PRIVATE.py", "head PRIVATE.py", "tail PRIVATE.py"))
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))

        def answer(scope, messages, tools, limit):
            reply, bill = next(actions)
            messages_seen.append(messages)
            body = dict(messages=messages)
            key = digest([scope, body])
            save(
                root / "receipts" / key[:2] / (key + ".json"),
                dict(body=body, scope=scope, reply=reply),
            )
            return reply, dict(bill, key=key, reply=digest(reply))

        meter = SimpleNamespace(root=root, ask=answer)
        with patch(f"{__name__}.TEXT", TEXT * 3):
            trace = runner.execute(
                dict(task=task),
                pack(files),
                dict(seed(), context="compact", retain=2),
                meter,
                "job/main",
                root / "main",
                box=Box,
                navigator=nav,
            )
        report = run_insights.report(control.initial(), {}, {}, trace, run_insights.Usage())
        self.assertEqual(report, run_insights.public(report))
        self.assertNotIn("PRIVATE", json.dumps(report))
        self.assertEqual(
            report["memory"],
            dict(
                eligible_votes=2,
                candidates=2,
                first_changed=True,
                same_file=True,
                static_line=1,
                first_line=12,
            ),
        )
        sizes = report["context"]
        self.assertEqual(sizes["calls"], 4)
        self.assertEqual(sizes["sent_bytes"], sum(len(encode(m).encode()) for m in messages_seen))
        self.assertGreater(sizes["raw_bytes"], sizes["sent_bytes"])
        self.assertEqual(sizes["folds"], 1)
        self.assertEqual(sizes["folded_outputs"], 1)
        self.assertEqual(sizes["reference_calls"], 2)
        self.assertEqual(sizes["cache_kept"], 0)

        # A prepared candidate and a successful response alone do not prove delivery.
        first = trace["receipts"][0]
        provider = SimpleNamespace(meter=meter, scope=trace["scope"], calls=[first])
        initial = navigation.Navigator(files, task, memory).start()
        self.assertTrue(runner._received_initial(provider, initial))
        self.assertFalse(runner._received_initial(provider, "unexpected input"))
        first["reply"] = digest("changed reply")
        self.assertFalse(runner._received_initial(provider, initial))
        self.assertIsNone(nav.initial_ranking(False)["first_changed"])

    def test_requires_complete_verified_production_edit_and_discriminating_signal(self):
        memory = {}
        rows = navigation.candidates(FILES, TASK)
        for status, changes, signal in [
            ("Budget", CHANGE, GOOD),
            ("Submitted", CHANGE, "still_failing"),
            ("Submitted", CHANGE, "unknown"),
            ("Submitted", {"tests/test_lib.py": "pass"}, GOOD),
            ("Submitted", {}, GOOD),
            ("Submitted", {"new.py": "pass"}, GOOD),
            ("Submitted", {"lib.py": FILES["lib.py"].decode()}, GOOD),
        ]:
            t = dict(status=status, changes=changes)
            result = navigation.learn(memory, TASK, FILES, rows, t, signal)
            self.assertIn(result, {"unverified", "uninformative"})
        self.assertFalse(memory)

    def test_counterexamples_and_same_task_cannot_raise_rank(self):
        memory = {}
        trace = dict(status="Submitted", changes=CHANGE)
        for task in (TASK, "another " + TASK):
            rows = navigation.candidates(FILES, task)
            before = navigation.Navigator(FILES, task, memory)
            self.assertEqual(before.queue[0]["path"], "foo.py")
            self.assertEqual(navigation.learn(memory, task, FILES, rows, trace, GOOD), "recorded")
        self.assertEqual(
            navigation.Navigator(FILES, "third " + TASK, memory).queue[0]["path"], "lib.py"
        )
        self.assertEqual(
            navigation.Navigator(FILES, TASK.upper(), memory).rules["test_peer"]["weight"], 0
        )
        self.assertEqual(
            navigation.learn(memory, " " + TASK, FILES, rows, trace, GOOD), "duplicate"
        )
        changed = dict(trace, changes={"foo.py": "def parse_unit(arg): return 2"})
        navigation.learn(memory, "fourth " + TASK, FILES, rows, changed, GOOD)
        self.assertEqual(navigation.weights(memory)["test_peer"]["weight"], 0)
        self.assertEqual(
            navigation.Navigator(FILES, "fifth " + TASK, memory).queue[0]["path"], "foo.py"
        )
        self.assertNotIn("lib.py", json.dumps(memory))
        self.assertNotIn("parse_unit", json.dumps(memory))

    def test_traceback_is_never_displaced_and_errors_may_supply_new_frame(self):
        nav = navigation.Navigator(FILES, TASK, {})
        nav.start()
        nav.observe(1, "python -m pytest", 1, "lib.py:2: failure", {})
        self.assertFalse(nav.observe(2, "cat foo.py", 0, "old", {}))
        self.assertFalse(nav.observe(3, "cat foo.py", 0, "new", {}))
        self.assertIn("lib.py:2 (traceback)", nav.observe(4, "cat foo.py", 0, "new", {}))
        self.assertFalse(nav.observe(5, "cat foo.py", 0, "new", {}))
        self.assertFalse(nav.observe(6, "cat foo.py", 0, "new", CHANGE))
        self.assertIn("regression", nav.observe(7, "cat foo.py", 0, "new", CHANGE))
        self.assertFalse(nav.observe(8, "cat foo.py", 0, "new", CHANGE))
        self.assertEqual(nav.log[-1]["action"], "verify")
        self.assertFalse(nav.observe(9, "python -m pytest", 0, "ok", {"lib.py": "new"}))
        for _ in range(2):
            self.assertFalse(nav.observe(10, "cat foo.py", 0, "new", {"lib.py": "new"}))

    def test_missing_mismatched_or_restored_joint_report_cannot_vote(self):
        nav = navigation.Navigator(FILES, TASK, {})
        final = dict(patch=digest(CHANGE), status="Submitted", restored=False, signal=GOOD)
        for report in [
            None,
            {},
            {"final": None},
            {"final": dict(final, restored=True)},
            {"final": dict(final, status="Budget")},
            {"final": dict(final, patch="other")},
        ]:
            trace = dict(status="Submitted", changes=CHANGE, budget_check=report)
            self.assertNotEqual(navigation_feedback.verified(nav, trace, None), GOOD)
        trace["budget_check"] = dict(final=final)
        self.assertEqual(navigation_feedback.verified(nav, trace, None), GOOD)

    def test_mini_sees_new_window_verification_and_reversible_reuse(self):
        nav = navigation.Navigator(FILES, TASK, {})
        m = Mock()
        m.ask.side_effect = script("cat foo.py", "cat foo.py", "edit", "head lib.py", "head lib.py")
        with tempfile.TemporaryDirectory() as tmp:
            result = runner.execute(
                dict(task=TASK),
                pack(FILES),
                {**seed(), "context": "append"},
                m,
                "demo",
                Path(tmp),
                box=Box,
                navigator=nav,
            )
        requests = [c.args[1] for c in m.ask.call_args_list]
        self.assertEqual(len(requests), 6)
        self.assertIn("Candidate foo.py:1", requests[0][-1]["content"])
        self.assertIn("Candidate lib.py:1", requests[2][-1]["content"])
        self.assertIn(overlap.PREFIX, requests[2][-1]["content"])
        self.assertIn("regression case", requests[5][-1]["content"])
        self.assertIn("Edits: lib.py", requests[5][-1]["content"])
        self.assertEqual(result["events"][1]["text"], TEXT)
        self.assertGreater(result["navigation"]["context"]["overlap_bytes_across_requests"], 0)
        self.assertEqual(result["status"], "Submitted")
        self.assertEqual(result["changes"], CHANGE)

    def test_projection_abandons_folded_dependencies_and_ignores_writes(self):
        view = [dict(role="tool", tool_call_id=i, content="exit 0\n" + TEXT) for i in range(3)]
        raw = [m.copy() for m in view]
        saved, notes = overlap.project(view, {0, 1}, {})
        self.assertGreater(saved, 0)
        self.assertEqual(notes[0]["sources"], [1])
        self.assertEqual(view[2], raw[2])
        raw[0]["content"] = "exit 0\n[older output elided]"
        self.assertEqual(overlap.project(raw, {0, 1}, {0: True}), (0, []))
        self.assertIn(TEXT, raw[1]["content"])

    def test_disabled_default_and_snapshot_guard(self):
        meter = Mock()
        meter.ask.side_effect = script("cat foo.py", "cat foo.py")
        with tempfile.TemporaryDirectory() as d:
            args = (dict(task=TASK), pack(FILES), seed(), meter, "plain", Path(d))
            with self.assertRaises(ValueError):
                runner.execute(*args, box=Box, navigator=navigation.Navigator(FILES, "other", {}))
            result = runner.execute(*args, box=Box)
        self.assertNotIn("navigation", result)
        messages = str(meter.ask.call_args_list[-1])
        self.assertIn("Changed source: none yet", messages)
        self.assertNotIn(overlap.PREFIX, messages)
        self.assertNotIn("Candidate foo.py", messages)

    def test_cli_cold_start_real_verification_dedup_freeze_and_interruptions(self):
        original = runner.execute
        repo_check = joint.RepositoryCheck
        checks = []

        def check(files, targets):
            self.assertEqual(targets, ["tests/test_lib.py"])
            ok = files["lib.py"] == CHANGE["lib.py"].encode()
            checks.append(ok)
            return dict(
                rc=int(not ok), errors=[], cases={"old": "pass", "new": "pass" if ok else "failed"}
            )

        def verifier(task, files):
            return repo_check(task, files, check=check)

        def job(task=TASK, mode="evolving", extra=(), error=None, preview=False):
            value = io.StringIO()
            args = ["--policy", mode, "--navigate", "--task", task, *extra]
            if not preview:
                args.append("--live")
            with (
                patch.object(Meter, "ask", side_effect=[error] if error else script("edit")) as ask,
                contextlib.redirect_stdout(value),
            ):
                if error:
                    with self.assertRaises(SystemExit) as exc:
                        cli.main(args)
                    self.assertEqual(exc.exception.code, 2)
                else:
                    cli.main(args)
                self.assertEqual(ask.call_count, 0 if preview else 1 if error else 2)
            return json.loads(value.getvalue())

        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(cli, "ROOT", Path(d)),
            patch.dict(cli.os.environ, {"DEEPSEEK_API_KEY": "fake"}),
            patch.object(cli.legacy, "committed", return_value=("base", FILES)),
            patch.object(
                runner, "execute", side_effect=lambda *a, **kw: original(*a, box=Box, **kw)
            ),
            patch.object(joint, "RepositoryCheck", side_effect=verifier),
        ):
            one = job()
            self.assertEqual(checks, [False, False, True, True])
            self.assertTrue(one["observe_loops"])
            self.assertEqual(one["navigation_feedback"], "recorded")
            self.assertEqual(one["next_navigation_weights"]["test_peer"]["weight"], 0)
            path = Path(d) / "online/streams" / one["stream"] / "state.json"
            first = path.read_bytes()
            self.assertEqual(job()["navigation_feedback"], "duplicate")
            self.assertEqual(path.read_bytes(), first)
            self.assertEqual(len(checks), 4)
            self.assertEqual(
                job("retry " + TASK, error=PaymentRequired("402"))["status"], "PaymentRequired"
            )
            self.assertEqual(path.read_bytes(), first)
            two = job("retry " + TASK)
            self.assertEqual(two["next_navigation_examples"], 2)
            snapshot = path.read_bytes()
            self.assertNotIn(b"parse_unit", snapshot)
            self.assertNotIn(b"lib.py", snapshot)
            third = job("another " + TASK, mode="frozen")
            self.assertEqual(third["navigation_preview"][0]["path"], "lib.py")
            self.assertNotIn("navigation_feedback", third)
            self.assertEqual(job("another " + TASK, preview=True)["paid_requests"], 0)
            self.assertEqual(path.read_bytes(), snapshot)
            self.assertEqual(len(checks), 8)
            self.assertEqual(
                job("limit " + TASK, error=RuntimeError("Spend ceiling reached"))["status"],
                "Budget",
            )
            self.assertEqual(job("limit " + TASK, preview=True)["navigation_examples"], 2)
            double = job(extra=("--joint", "--observe-budget"))
            self.assertNotEqual(one["stream"], double["stream"])
            self.assertEqual(double["next_navigation_examples"], 1)
            self.assertEqual(double["navigation_signal"], GOOD)
            self.assertEqual(len(checks), 12)
            self.assertEqual(
                load(path)["seen"][:2], [fingerprint(TASK), fingerprint("retry " + TASK)]
            )
