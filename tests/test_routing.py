"""No external services. Live model responses and frozen cases are checked by route_report."""

import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from encore_harness import adaptive, choice, craft, dispatch, route_guard
from encore_harness.control import identify
from encore_harness.engine.core import Meter, digest
from encore_harness.engine.sandbox import pack
from encore_harness.routing import Routed, bind


def trace(label="new", fee=1000000):
    return dict(
        task=dict(task="Fix " + label + " in tests/test_lib.py", base=label),
        status="Submitted",
        budget=[26, 400000, 1900],
        changes={"lib.py": "x=1"},
        events=[dict(cmd="test", rc=1, text="failure: wrong alias")],
        receipts=[dict(units=fee)],
        experience=dict(hits=[]),
    )


def fixture():
    a = dict(
        name="hint",
        when="event",
        match=["wrong alias"],
        memory="Alias once moved.",
        avoid="New modules",
        steps=["Read imports", "Check symbol"],
        tool=dict(source="def analyze(task, files):\n    return 'hint'"),
    )
    v = digest(a)
    rows = [
        dict(
            key=identify(trace(n)["task"]),
            cost=2000000,
            fee=3000000,
            issue="x",
            event="wrong alias",
            output="hint",
        )
        for n in ("a", "b")
    ]
    src = "def analyze(task, files):\n    return 'skip'"
    p = dict(
        source=src,
        version=dispatch.program_id(v, src),
        asset=v,
        status="candidate",
        audit=dict(problems=[]),
        origins=sorted(r["key"] for r in rows),
    )
    e = dict(
        asset=a,
        route=bind(p, rows),
        cost=100,
        pairs=[],
        votes=[],
        status="candidate",
        uses=0,
        samples=rows,
        origins=["origin"],
        suspended=[],
        versions=[p["version"]],
    )
    s = dict(craft.empty(), seen=["origin"] + p["origins"], entries={v: e}, credit=8000000)
    return s, v, e


class LocalDecision(unittest.TestCase):
    def create(self, answers, actions=choice.ACTIONS, benefit=1000000, label="new"):
        state, v, e = fixture()
        e["route"]["benefit"] = benefit
        run = Mock(side_effect=answers)
        return Routed(
            trace(label)["task"],
            pack({"a.py": b"x"}),
            state["entries"],
            {v: e["route"]},
            {v: actions},
            12,
            run=run,
        )

    def test_no_match_no_cost_no_self(self):
        for label, word in (("new", "ok"), ("a", "wrong alias")):
            r = self.create([], label=label)
            self.assertFalse(r.fetch("event", word, 1))
            r.run.assert_not_called()

    def test_optional_once_and_minimal_payload(self):
        r = self.create([["inspect"], ["class A"], ["tool"]])
        note = r.fetch("event", "wrong alias", 1)
        self.assertIn("class A", note)
        self.assertNotIn("Procedure:", note)
        self.assertNotIn("Observation:", note)
        self.assertFalse(r.fetch("event", "wrong alias", 2))
        self.assertEqual(r.run.call_count, 3)
        self.assertEqual(r.log[0]["choice"], "tool")
        self.assertEqual(r.log[0]["parts"], ["tool"])

    def test_inspect_then_decline_without_injection(self):
        r = self.create([["inspect"], [""], ["skip"]])
        self.assertEqual(r.fetch("event", "wrong alias", 1), "")
        self.assertEqual(r.log[0]["reason"], "declined")
        self.assertNotIn("note", r.log[0])

    def test_invalid_code_unapproved_missing_or_overpriced(self):
        for answers, actions, benefit in [
            ([["sop"]], {"memory"}, 1000000),
            ([["memory"]], {"memory"}, 1),
            ([["send"]], choice.ACTIONS, 1000000),
            ([RuntimeError()], choice.ACTIONS, 1000000),
            ([["inspect"], [""], ["all"]], choice.ACTIONS, 1000000),
            ([["inspect"], ["password=secret"]], choice.ACTIONS, 1000000),
        ]:
            r = self.create(answers, actions, benefit)
            self.assertFalse(r.fetch("event", "wrong alias", 1))
            self.assertFalse(r.log[0]["parts"])

    def test_no_remaining_calls_or_no_benefit(self):
        for calls, benefit in [(12, 999999), (0, 0)]:
            r = self.create([], benefit=benefit)
            r.calls = calls
            self.assertFalse(r.fetch("event", "wrong alias", 1))
            r.run.assert_not_called()

    def test_decision_rejects_invalid_or_unsafe(self):
        self.assertEqual(
            dispatch.decide("s", "review", {}, run=Mock(return_value=["unsafe"]))[0], "wait"
        )
        with self.assertRaises(ValueError):
            dispatch.verify("def analyze(task, files):\n    return open(task)", [], run=Mock())
        _, _, e = fixture()
        bad = route_guard.audit(
            e["route"]["program"]["source"],
            e["samples"],
            run=Mock(return_value=["memory"] * 4 + ["compare"] * 4),
        )
        self.assertGreaterEqual(len(bad["problems"]), 5)

    def test_training_excludes_outcomes_and_hidden_data(self):
        _, _, e = fixture()
        rows = [dict(r, hidden="sealed answer", changes="patch") for r in e["samples"]]
        m = Mock()
        m.ask.return_value = ({"content": '{"defer":true}'}, {"units": 1})
        self.assertEqual(dispatch.learn(e["asset"], rows[:1], m, "s")["status"], "accumulate")
        m.ask.assert_not_called()
        self.assertEqual(dispatch.learn(e["asset"], rows, m, "s")["status"], "defer")
        self.assertNotIn("sealed answer", str(m.ask.call_args))
        self.assertNotIn('"changes"', str(m.ask.call_args))


class Decisions(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.meter = Meter(0.5, False, self.root)
        self.packed = pack({"tests/test_lib.py": b"pass", "lib.py": b"x=0"})

    def test_optional_cap_is_inside_total(self):
        self.meter.account("x", reserve=2000)
        self.meter.account("x", paid=1000)
        self.assertEqual(choice.restrict(self.meter, 350), 350)
        self.assertEqual(self.meter.cap, 1350)
        with self.assertRaises(RuntimeError):
            self.meter.account("expensive", reserve=351)
        self.meter.account("unresolved", reserve=300)
        self.assertEqual(choice.restrict(self.meter, 10000), 0)
        self.assertEqual(choice.balance(self.meter), (1000, 300))

    def test_independent_authorization_and_regression(self):
        state, _, e = fixture()
        state["seen"] += ["one", "two", "three"]
        with self.assertRaises(ValueError):
            choice.vote(e, e["samples"][0]["key"], "tool", True, True, 9999)
        self.assertEqual(choice.vote(e, "one", "tool", True, None, 9999), "abstain")
        self.assertEqual(choice.vote(e, "one", "tool", True, True, 500), "wait")
        with self.assertRaises(ValueError):
            choice.vote(e, "one", "sop", True, True, 600)
        self.assertEqual(choice.vote(e, "two", "tool", True, True, 400), "promote")
        self.assertEqual(choice.allowed(e), {"tool"})
        self.assertEqual(choice.vote(e, "three", "tool", True, False, 9900), "rollback")
        self.assertNotIn("tool", choice.allowed(e, candidates=True))
        choice.validate(state)
        e["route"]["program"]["source"] += " "
        with self.assertRaises(ValueError):
            choice.validate(state)

    def test_no_credit_for_failing_cheaply_and_no_ignoring_failed_overruns(self):
        _, _, e = fixture()
        choice.vote(e, "one", "memory", True, True, 400)
        choice.vote(e, "two", "memory", True, True, 450)
        self.assertEqual(choice.allowed(e), {"memory"})
        choice.vote(e, "cheap failure", "memory", False, False, 100000)
        self.assertEqual(choice.economics(e, 200, 5)["saved"], 850)
        self.assertEqual(
            choice.vote(e, "expensive failure", "memory", False, False, -1000), "rollback"
        )
        self.assertEqual(choice.economics(e, 200, 5)["saved"], -150)
        self.assertEqual(choice.allowed(e), set())

    def test_review_cannot_allocate_money(self):
        _, _, e = fixture()
        for credit, forecast in ((0, 2000000), (2000000, 1)):
            ctx = dispatch.fields(
                credit=credit, forecast=forecast, compare_cost=50, revision_cost=5
            )
            for action in ("compare", "revise"):
                self.assertEqual(choice.review(e, ctx, run=Mock(return_value=[action]))[0], "wait")

    def test_after_main_real_receipt_required_before_voting(self):
        for known, received in [(False, False), (True, False), (True, True)]:
            state, v, e = fixture()
            old = copy.deepcopy(state)
            t = trace()
            shadow = trace(fee=300000)
            shadow["experience"]["hits"] = [
                dict(choice="memory", router=e["route"]["program"]["version"])
            ]
            worker = Mock(side_effect=[t, shadow])
            proof = Mock()
            proof.log = {"basis": "existing_failure" if known else "regression_only"}
            proof.side_effect = [
                dict(rc=1, cases={"x": "failed"}, errors=[]),
                dict(rc=0, cases={"x": "pass"}, errors=[]),
                dict(rc=0, cases={"x": "pass"}, errors=[]),
            ]
            new, log, answer = choice.advance(
                state,
                t["task"],
                self.packed,
                worker,
                self.meter,
                "s",
                8000000,
                proof_factory=Mock(return_value=proof),
                received=Mock(return_value=received),
                run=Mock(side_effect=[["memory"], ["compare"]]),
            )
            self.assertIs(answer, t)
            self.assertEqual(worker.call_args_list[0].args, ("main", {}))
            self.assertEqual(worker.call_count, 1 + int(known))
            self.assertEqual(len(new["entries"][v]["pairs"]), int(known and received))
            self.assertEqual(log["review"], "compare")
            self.assertEqual(old, state)

    def test_frozen_and_duplicate_do_not_learn(self):
        for label, frozen in (("a", False), ("new", True)):
            state, _, _ = fixture()
            t = trace(label)
            run = Mock()
            new, log, _ = choice.advance(
                state,
                t["task"],
                self.packed,
                Mock(return_value=t),
                self.meter,
                "s",
                1000000,
                frozen=frozen,
                run=run,
            )
            self.assertEqual(state, new)
            self.assertEqual(log["decision"], "frozen" if frozen else "duplicate")
            run.assert_not_called()

    def test_rewrite_invalidates_old_approvals(self):
        _, _, e = fixture()
        for key in ("one", "two"):
            choice.vote(e, key, "sop", True, True, 500)
        p = e["route"]["program"]
        src = p["source"] + "\n"
        candidate = dict(p, source=src, version=dispatch.program_id(p["asset"], src))
        with (
            patch.object(choice, "learn", return_value=candidate) as learn,
            patch.object(choice, "critique", return_value=candidate),
        ):
            self.assertEqual(choice.write_program(e, self.meter, "s"), "candidate")
            self.assertEqual(len(learn.call_args.kwargs["outcomes"]), 2)
        self.assertFalse(choice.allowed(e))
        self.assertFalse(e["pairs"])

    def test_no_paid_shadow_on_wait_and_zero_allowance(self):
        state, _, _ = fixture()
        t = trace()
        worker = Mock(return_value=t)
        new, log, _ = choice.advance(
            state,
            t["task"],
            self.packed,
            worker,
            self.meter,
            "s",
            0,
            run=Mock(side_effect=[["memory"], ["compare"]]),
        )
        self.assertEqual(log["decision"], "wait")
        self.assertEqual(log["learning_paid"], 0)
        self.assertEqual(worker.call_count, 1)
        self.assertEqual(len(new["seen"]), len(state["seen"]) + 1)

    def test_cli_compatibility_and_no_spend(self):
        with patch.object(adaptive.library, "main") as old:
            adaptive.main(["--inspect"])
            old.assert_called_once_with(["--inspect"])
        with (
            patch.object(adaptive, "ROOT", self.root),
            patch.object(adaptive, "Meter") as paid,
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            adaptive.main(["--adaptive", "--inspect"])
            self.assertEqual(json.loads(out.getvalue())["paid_requests"], 0)
            paid.assert_not_called()
            self.assertFalse(list(self.root.rglob("state.json")))
