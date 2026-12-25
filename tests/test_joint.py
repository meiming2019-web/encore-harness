"""Budget gates use public evidence and complete trajectories only. No API or Docker."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from encore_harness import cli, control, joint, runner
from encore_harness.engine.core import Meter, digest, load
from encore_harness.engine.sandbox import pack
from encore_harness.policy import seed

FILES = {"lib.py": b"x=1\n", "tests/test_lib.py": b"public test"}
PATCH = {"lib.py": "x=2\n"}
TASK = "Fix lib.py and check tests/test_lib.py"
RED = dict(rc=1, errors=[], cases={"old": "pass", "target": "failed"})
GREEN = dict(rc=0, errors=[], cases={"old": "pass", "target": "pass"})
BILL = dict(input=5, cached=0, output=1, flat=9, units=900)


def approved(scope="test"):
    memory = {}
    for key in ("first", "second"):
        joint.record(memory, scope, key, True, 25)
    return memory


class Box:
    def __init__(self, raw):
        self.body = "x=1\n"

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def run(self, cmd):
        self.body = cmd + "\n"
        return dict(returncode=0, output="")

    def export(self, files):
        return {"lib.py": self.body}


def replies(*commands):
    return [
        (dict(content=json.dumps(body)), BILL)
        for body in [*(dict(command=cmd) for cmd in commands), dict(submit=True)]
    ]


def verifier():
    return joint.RepositoryCheck(
        TASK, FILES, check=lambda f, _: GREEN if f["lib.py"] != b"x=1\n" else RED
    )


class TestCheckpoints(unittest.TestCase):
    def test_scope_dedup_cost_and_counterexample(self):
        data = {}
        self.assertTrue(joint.record(data, "a", "1", True, 10))
        self.assertFalse(joint.record(data, "a", "1", True, 11))
        joint.record(data, "a", "2", True, 0)
        self.assertFalse(joint.assess(data, "a")["enabled"])
        joint.record(data, "a", "3", True, 20)
        self.assertEqual(joint.assess(data, "a")["robust_saved"], 10)
        self.assertTrue(joint.assess(data, "a")["enabled"])
        self.assertFalse(joint.assess(data, "b")["enabled"])
        joint.record(data, "a", "4", False, 1)
        self.assertEqual(joint.assess(data, "a")["reason"], "later_edit")
        for value in (False, 2.5, -10):
            with self.assertRaises(ValueError):
                joint.record({}, "a", "1", True, value)

    def test_no_old_green_missing_control_dropped_case_or_flake(self):
        missing = Mock()
        self.assertFalse(joint.RepositoryCheck("opaque", FILES, check=missing).ready)
        missing.assert_not_called()
        for first in (GREEN, dict(RED, cases={"target": "failed"}), dict(RED, errors=["oops"])):
            self.assertFalse(
                joint.RepositoryCheck(TASK, FILES, check=Mock(return_value=first)).ready
            )
        self.assertFalse(
            joint.RepositoryCheck(TASK, FILES, check=Mock(side_effect=[RED, GREEN])).ready
        )
        for after, repeat in [
            (dict(GREEN, cases={"target": "pass"}), GREEN),
            (GREEN, RED),
            (dict(GREEN, cases={"target": "pass", "old": "skip"}), GREEN),
            (RED, RED),
        ]:
            check = Mock(side_effect=[RED, RED, after, repeat])
            v = joint.RepositoryCheck(TASK, FILES, check=check)
            cp = joint.Checkpoint(approved(), "test", v)
            self.assertTrue(v.ready)
            self.assertFalse(cp.see(1, PATCH))
            self.assertFalse(cp.see(2, PATCH))
            self.assertLessEqual(check.call_count, 4)
            self.assertIsNone(cp.hit)

    def test_no_signal_from_shell_text_or_invalid_changes(self):
        check = Mock(side_effect=[RED, RED, RuntimeError("no docker")])
        v = joint.RepositoryCheck(TASK, FILES, check=check)
        cp = joint.Checkpoint(approved(), "test", v)
        for delta in ({}, {"tests/test_lib.py": "green"}, PATCH, PATCH):
            self.assertFalse(cp.see(1, delta))
        self.assertEqual(check.call_count, 3)
        self.assertIsNone(cp.hit)

    def test_mini_checkpoint_cannot_see_future_or_turn_budget_into_success(self):
        for observe in (False, True):
            m = Mock()
            m.ask.side_effect = replies("x=2", "x=3")
            cp = joint.Checkpoint(approved(), "test", verifier(), observe=observe)
            with tempfile.TemporaryDirectory() as d:
                result = runner.execute(
                    dict(task=TASK), pack(FILES), seed(), m, "run", Path(d), box=Box, checkpoint=cp
                )
                self.assertEqual(result["status"], "Submitted" if observe else joint.EXIT)
                self.assertEqual(m.ask.call_count, 3 if observe else 1)
                self.assertEqual(cp.hit["call"], 1)
                self.assertEqual(cp.hit["patch"], digest(PATCH))
                self.assertEqual(result["changes"], {"lib.py": "x=3\n"} if observe else PATCH)
                self.assertIn("+x=3" if observe else "+x=2", (Path(d) / "result.diff").read_text())
                policy = joint.learn({}, "foo", result)
                self.assertEqual(policy["changed"], int(observe))
                self.assertEqual(policy["same"], 0)
        m = Mock()
        m.ask.side_effect = [replies("x=2")[0], RuntimeError("Spend ceiling reached")]
        cp = joint.Checkpoint({}, "test", verifier())
        with tempfile.TemporaryDirectory() as d:
            result = runner.execute(
                dict(task=TASK), pack(FILES), seed(), m, "run", Path(d), box=Box, checkpoint=cp
            )
        self.assertEqual(result["status"], "Budget")
        self.assertFalse(joint.learn({}, "foo", result)["same"])

    def test_cli_learns_once_freezes_audits_and_withdraws(self):
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(cli, "ROOT", Path(d)),
            patch.object(cli.legacy, "committed", return_value=("base", FILES)),
            patch.dict(cli.os.environ, {"DEEPSEEK_API_KEY": "dummy"}),
        ):
            original = runner.execute

            def execute(*args, **kw):
                return original(*args, box=Box, **kw)

            def prepare(task, files, memory, bucket, source, *, observe):
                return joint.Checkpoint(memory, bucket, verifier(), observe=observe)

            def job(i, *args, policy="evolving", change=False):
                stream = io.StringIO()
                payload = replies("x=2", "x=3") if change else replies("x=2")
                with (
                    patch.object(runner, "execute", side_effect=execute),
                    patch.object(joint, "prepare", side_effect=prepare),
                    patch.object(Meter, "ask", side_effect=payload) as meter,
                    contextlib.redirect_stdout(stream),
                ):
                    code = 0
                    try:
                        cli.main(
                            [
                                "--joint",
                                "--policy",
                                policy,
                                "--task",
                                f"{i} " + TASK,
                                "--live",
                                *args,
                            ]
                        )
                    except SystemExit as exc:
                        code = exc.code
                    value = json.loads(stream.getvalue())
                    self.assertEqual(meter.call_count, value["main"]["calls"])
                    self.assertIsNone(value["accepted_by_independent_tests"])
                    self.assertIsNone(value["proposal"])
                    self.assertEqual(value["learning_paid_cny"], 0)
                    self.assertEqual(code, 3 if value["status"] == joint.EXIT else 0)
                    return value

            one = job(1)
            self.assertFalse(one["next_budget_rule"]["enabled"])
            duplicate = job(1)
            self.assertEqual(duplicate["decision"], "duplicate")
            self.assertEqual(duplicate["next_budget_rule"]["same"], 1)
            two = job(2)
            self.assertTrue(two["next_budget_rule"]["enabled"])
            self.assertEqual(two["next_budget_rule"]["robust_saved"], 900)
            root = Path(d) / "online/streams" / two["stream"] / "state.json"
            before = root.read_bytes()
            self.assertEqual(job(3, policy="frozen")["status"], joint.EXIT)
            self.assertEqual(job(3, "--observe-budget", policy="frozen")["status"], "Submitted")
            self.assertEqual(root.read_bytes(), before)
            third = job(3)
            self.assertEqual(third["main"]["calls"], 1)
            self.assertTrue(third["next_budget_audit_due"])
            self.assertEqual(third["next_budget_rule"]["same"], 2)
            fourth = job(4, change=True)
            self.assertTrue(fourth["observe_budget"])
            self.assertTrue(fourth["observe_loops"])
            self.assertEqual(fourth["next_budget_rule"]["reason"], "later_edit")
            self.assertFalse(fourth["next_budget_audit_due"])
            self.assertEqual(job(5)["status"], "Submitted")
            self.assertEqual(len(load(root)["seen"]), 5)
            self.assertNotIn("x=2", root.read_text())
            self.assertNotIn(TASK, root.read_text())

    def test_allowance_reserved_after_main_and_charged_separately(self):
        with tempfile.TemporaryDirectory() as d:
            m = Meter(0.5, root=Path(d))
            cp = joint.Checkpoint({}, "test", verifier())

            def run(label, policy):
                self.assertEqual(label, "main")
                m.account("main", 100)
                m.account("main", paid=80)
                return dict(
                    budget_check=cp.report(),
                    status="Submitted",
                    changes=PATCH,
                    receipts=[BILL],
                    notes=[],
                    events=[],
                )

            def propose(*args):
                self.assertEqual(m.cap, 110)
                with self.assertRaises(RuntimeError):
                    m.account("overflow", 31)
                m.account("proposal", 30)
                m.account("proposal", paid=23)
                return dict(event="invalid")

            with patch("encore_harness.policy.propose", side_effect=propose):
                state, ev, _ = control.step(
                    control.initial(),
                    dict(task=TASK),
                    pack(FILES),
                    run,
                    m,
                    "cap",
                    check=lambda f, t: GREEN,
                    contextual=True,
                    learning_cap=30,
                )
            self.assertEqual(ev["main_paid"], 80)
            self.assertEqual(ev["learning_paid"], 23)
            self.assertEqual(state["chain"], digest(ev))

    def test_preview_no_check_or_model_and_untrusted_fixture_rejected(self):
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(cli, "ROOT", Path(d)),
            patch.object(cli.legacy, "committed", return_value=("base", FILES)),
            patch.object(joint, "prepare") as prep,
            patch.object(Meter, "ask") as ask,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            argv = ["--policy", "evolving", "--task", TASK]

            def view(*args):
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    cli.main([*argv, *args])
                    return json.loads(out.getvalue())

            orig, new = view(), view("--joint")
            self.assertNotEqual(orig["stream"], new["stream"])
            self.assertEqual(new["paid_requests"], 0)
            path = Path(d) / "test_new.py"
            path.write_bytes(FILES["tests/test_lib.py"])
            for args in [
                ("--joint", "--repro-file", str(path)),
                ("--observe-budget",),
                ("--joint", "--learn-cap", "0.51"),
                ("--joint", "--learn-cap", "nan"),
            ]:
                with self.assertRaises(SystemExit):
                    view(*args)
            ask.assert_not_called()
            prep.assert_not_called()


class TestContinuation(unittest.TestCase):
    def run_worker(self, dest, answers, cp, watch=None):
        meter = Mock()
        meter.ask.side_effect = answers
        return runner.execute(
            dict(task=TASK),
            pack(FILES),
            seed(),
            meter,
            "local",
            dest,
            box=Box,
            checkpoint=cp,
            watch=watch,
        )

    def test_phase_learning_audits_and_counterexample(self):
        from encore_harness import loops, value

        def gate():
            return joint.RepositoryCheck(
                TASK,
                FILES,
                check=lambda f, _: GREEN if f["lib.py"] in (b"x=2\n", b"x=3\n") else RED,
            )

        state = {}

        def job(key, *cmds):
            cp = joint.Checkpoint(state.get("budget_memory", {}), "test", gate())
            cp.audit_phases = set(joint.pending(state, "test"))
            watch = loops.Watch(loops.policy({}))
            with tempfile.TemporaryDirectory() as d:
                trace = self.run_worker(Path(d), replies(*cmds), cp, watch)
            return trace, joint.learn(state, key, trace)

        direct, rule = job("direct", "x=2", "x=3")
        self.assertEqual(rule["reason"], "later_edit")
        self.assertEqual(direct["status"], "Submitted")
        self.assertFalse(job("one", "x=0", "x=2")[1]["enabled"])
        _, rule = job("two", "x=0", "x=2")
        self.assertTrue(rule["enabled"])
        self.assertEqual(rule["phase"], value.REPAIRED)
        self.assertEqual(rule["following_failure"]["fixed"], 2)
        self.assertEqual(rule["following_failure"]["fee"], 1800)
        intercepted, rule = job("three", "x=0", "x=2", "x=3")
        self.assertEqual(intercepted["status"], joint.EXIT)
        self.assertEqual(len(intercepted["receipts"]), 2)
        self.assertEqual(rule["same"], 2)
        self.assertEqual(joint.pending(state, "test"), [value.REPAIRED])
        for key, commands in [("other", ("x=2",)), ("red", ("x=0",))]:
            t, _ = job(key, *commands)
            self.assertFalse(t["loop_guard"]["observe"])
            self.assertEqual(joint.pending(state, "test"), [value.REPAIRED])
        audit, rule = job("four", "x=0", "x=2", "x=3")
        self.assertEqual(audit["status"], "Submitted")
        self.assertTrue(audit["loop_guard"]["observe"])
        self.assertEqual(rule["reason"], "later_edit")
        self.assertEqual(rule["following_failure"]["unresolved"], 1)
        self.assertEqual(joint.pending(state, "test"), [])
        self.assertEqual(job("five", "x=0", "x=2")[0]["status"], "Submitted")

    def test_restored_output_has_distinct_draft_and_learning_uses_original(self):
        for status in ("Submitted", "Budget"):
            for recover in (True, False):
                with (
                    self.subTest(status=status, recover=recover),
                    tempfile.TemporaryDirectory() as d,
                ):
                    folder = Path(d)
                    answers = replies("x=2", "x=1")
                    if status == "Budget":
                        answers[-1] = RuntimeError("Spend ceiling reached")
                    cp = joint.Checkpoint({}, "test", verifier(), observe=True, recover=recover)
                    t = self.run_worker(folder, answers, cp)
                    self.assertEqual(t["status"], joint.RECOVERED if recover else status)
                    self.assertEqual(t["changes"], PATCH if recover else {"lib.py": "x=1\n"})
                    self.assertEqual((folder / "worker.diff").exists(), recover)
                    if recover:
                        self.assertIn("+x=2", (folder / "result.diff").read_text())
                        self.assertNotIn("+x=2", (folder / "worker.diff").read_text())
                    self.assertTrue(cp.final["confirmed_loss"])
                    self.assertEqual(cp.final["status"], status)
                    rule = joint.learn({}, "example", t)
                    self.assertEqual(rule["same"], 0)
                    self.assertEqual(rule["regressed"], int(status == "Submitted"))

    def test_fresh_verification_or_baseline_drift_prevents_restore(self):
        for fresh in (
            [RED, GREEN],
            [RED, RED, GREEN, GREEN],
            [RED, RED, RED, RED],
            [RED, RED, RED, GREEN, RED],
            [RuntimeError("no docker")],
        ):
            with self.subTest(fresh=fresh):
                check = Mock(side_effect=[RED, RED, GREEN, GREEN, RED, *fresh])
                cp = joint.Checkpoint({}, "test", joint.RepositoryCheck(TASK, FILES, check=check))
                self.assertFalse(cp.see(1, PATCH))
                self.assertFalse(cp.see(2, {"lib.py": "x=0\n"}))
                self.assertEqual(cp.finish(3, {"lib.py": "x=0\n"}, "Submitted"), "Submitted")
                self.assertFalse(cp.final["confirmed_loss"])
                self.assertIsNone(cp.chosen)

    def test_non_payment_outage_is_not_swallowed(self):
        with tempfile.TemporaryDirectory() as d, self.assertRaisesRegex(RuntimeError, "mismatch"):
            self.run_worker(
                Path(d),
                [RuntimeError("receipt mismatch")],
                joint.Checkpoint({}, "test", verifier()),
            )

    def test_402_retains_trace_with_no_new_evidence_or_retry(self):
        from encore_harness.engine.core import PaymentRequired, balance

        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            m = Meter(0.50, True, root=folder)
            with (
                patch.dict(cli.os.environ, {"DEEPSEEK_API_KEY": "dummy"}),
                patch("encore_harness.engine.core.http.client.HTTPSConnection") as connect,
            ):
                connect.return_value.getresponse.return_value.status = 402
                for name in ("first", "different"):
                    with self.assertRaises(PaymentRequired):
                        m.ask(name, [{"role": "user", "content": "x"}])
                self.assertEqual(connect.call_count, 1)
                paid, reserved = balance(m)
                self.assertEqual(paid, 0)
                self.assertGreater(reserved, 0)
            cp = joint.Checkpoint({}, "test", verifier())
            answers = [replies("x=2")[0], PaymentRequired("Provider rejected request (402)")]
            state = control.initial()

            def run(label, selected):
                return self.run_worker(folder, answers, cp)

            after, event, trace = control.step(
                state,
                dict(task=TASK),
                pack(FILES),
                run,
                m,
                "outage",
                contextual=True,
                learning_cap=0,
            )
            self.assertEqual(after, state)
            self.assertEqual(event["decision"], "interrupted")
            self.assertEqual(trace["status"], "PaymentRequired")
            self.assertEqual(load(folder / "trace.json"), trace)
            self.assertEqual(len(trace["receipts"]), 1)
            self.assertEqual(trace["changes"], PATCH)
            self.assertIn("+x=2", (folder / "result.diff").read_text())
            self.assertFalse(joint.learn({}, "interrupted", trace)["enabled"])

    def test_support_grows_only_on_complete_continuations(self):
        from encore_harness import value

        memory = {}
        for i in range(10):
            value.record(memory, "s", str(i), True, i + 1)
        self.assertEqual(value.assess(memory, "s")["audit_after"], 3)
        self.assertFalse(value.assess(memory, "s", value.REPAIRED)["enabled"])
        d = value.Decision(memory, "s")
        self.assertTrue(d.see(1, "a", value.GREEN))
        with self.assertRaises(ValueError):
            d.see(2, "b", "still_failing")
        self.assertFalse(
            value.episode(memory, "extra", dict(hit=d.hit, rule=d.rule), "Submitted", [1, 2])
        )
        self.assertEqual(len(memory["s"]), 10)


class RecordedDecisionTest(unittest.TestCase):
    def test_development_sequence_withdraws_the_first_rule_and_freezes_for_examples(self):
        from encore_harness import value
        from scripts import replay_decision as demo

        data = load(demo.DATA)
        changes = []
        mem = demo.develop(
            data["development"],
            lambda n, r: changes.append((n, r["phase"], r["enabled"])),
        )
        self.assertEqual(
            changes,
            [(2, value.DIRECT, True), (15, value.REPAIRED, True), (17, value.DIRECT, False)],
        )
        self.assertEqual(len(mem["repo"]), 19)
        before = digest(mem)
        with contextlib.redirect_stdout(io.StringIO()):
            for name, call, stop in (
                ("tinydb", 7, False),
                ("wcwidth", 15, True),
                ("arrow", 7, False),
            ):
                hit = demo.choose(mem, data["cases"][name]["points"])
                self.assertEqual((hit["call"], hit["stop"]), (call, stop))
            demo.replay()
        self.assertEqual(digest(mem), before)
