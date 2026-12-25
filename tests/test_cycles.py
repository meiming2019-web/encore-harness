"""Regression tests for applying a learned single-read limit to periodic probes."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from encore_harness import joint, loops, runner
from encore_harness.engine.sandbox import pack
from encore_harness.policy import seed

A = ("cat a.py", 0, "a")
B = ("head b.py", 0, "b")
C = ("ls src", 0, "c")
D = ("pwd", 0, "d")


def observe(events, **kwargs):
    watch = loops.Watch(loops.policy({}), cycles=True, **kwargs)
    for i, e in enumerate(events, 1):
        if watch.see(i, *e, changed=False):
            break
    return watch


class TestCycles(unittest.TestCase):
    def test_earliest_trigger_and_cut_follow_learned_history(self):
        for events, period, call in [
            ([A, B] * 4, 2, 6),
            ([A, B, C] * 3, 3, 7),
            ([A, B, C, D] * 3, 4, 8),
        ]:
            watch = observe(events)
            self.assertEqual(watch.hit["call"], call)
            self.assertEqual(watch.hit["period"], period)
            self.assertEqual(watch.hit["window"], call)
            self.assertFalse(watch.hit["observed_only"])
            self.assertIsNone(observe(events[: call - 1]).hit)
        self.assertIsNone(loops.periodic_suffix([A, B] * 10, None))
        self.assertIsNone(loops.periodic_suffix([A, B] * 3, 6))
        self.assertNotIn("period", observe([A] * 10).hit)

    def test_require_exact_evidence_without_gaps(self):
        for bad in [(A[0], 1, A[2]), (A[0], 0, "new"), ("python x", 0, "a")]:
            self.assertIsNone(observe([A, B, A, B, bad, B]).hit)
        for flag in (True, None, "gap"):
            w = loops.Watch(loops.policy({}), cycles=True)
            for n, event in enumerate([A, B] * 3, 1):
                call = n + int(flag == "gap" and n >= 3)
                changed = flag if flag != "gap" and n == 3 else False
                self.assertFalse(w.see(call, *event, changed=changed))
            self.assertIsNone(w.hit)
        w = loops.Watch(loops.policy({}))
        self.assertFalse(any(w.see(n, *e, changed=False) for n, e in enumerate([A, B] * 4, 1)))

    def test_repeated_reads_need_independent_evidence_and_audit_after_stopping(self):
        state = {}
        cut = loops.policy(state)["cut"]

        def rules():
            return loops.cycle_rules(state, "scope", cut)

        def job(key, end=(), status="LimitsExceeded", done=True):
            events = [A, B] * 4 + list(end)
            w = observe(events, cycle_scope="scope", rules=rules(), evolving=True)
            if not w.observe:
                events = events[: w.hit["call"]]
                status = loops.EXIT
            trace = dict(
                status=status if done else "PaymentRequired",
                receipts=[dict(units=50)] * len(events),
                changes={},
                events=[dict(cmd=c, rc=r, text=t) for c, r, t in events],
                loop_guard=dict(observe=w.observe, hit=w.hit),
            )
            loops.learn(state, key, trace)
            return w

        self.assertTrue(job("one").observe)
        self.assertTrue(job("one").observe)
        self.assertFalse(rules()["2"]["enabled"])
        self.assertTrue(job("two").observe)
        self.assertTrue(rules()["2"]["enabled"])
        self.assertEqual(loops.cycle_rules(state, "other", cut), {})
        self.assertEqual(loops.cycle_rules(state, "scope", cut + 1), {})
        self.assertNotIn("3", rules())
        self.assertFalse(job("three").observe)
        self.assertTrue(rules()["2"]["audit_due"])
        self.assertEqual(rules()["2"]["evidence"], 2)
        self.assertTrue(job("unpaid", done=False).observe)
        self.assertTrue(rules()["2"]["audit_due"])
        self.assertTrue(job("four", [D]).hit["escaped"])
        self.assertTrue(rules()["2"]["escaped"])
        self.assertFalse(rules()["2"]["enabled"])
        self.assertFalse(rules()["2"]["audit_due"])
        self.assertTrue(job("five").observe)

    def test_mini_actually_skips_next_model_request(self):
        class ReadOnly:
            def __init__(self, raw):
                self.info = {cmd: text for cmd, _, text in [A, B, C]}

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def run(self, cmd):
                return dict(output=self.info[cmd], returncode=0)

            def export(self, files):
                return {}

        for audit in (False, True):
            with tempfile.TemporaryDirectory() as d:
                w = loops.Watch(loops.policy({}), cycles=True, observe=audit)
                cp = joint.Checkpoint({}, "repo", Mock(ready=False, log={"ready": False}))
                m = Mock()
                actions = [dict(command=cmd) for cmd, _, _ in [A, B, C] * 3] + [dict(submit=True)]
                m.ask.side_effect = [
                    (
                        dict(content=json.dumps(x)),
                        dict(input=5, cached=0, output=1, flat=9, units=900),
                    )
                    for x in actions
                ]
                trace = runner.execute(
                    dict(task="read a.py"),
                    pack({"a.py": b"a"}),
                    seed(),
                    m,
                    "cycle",
                    Path(d),
                    box=ReadOnly,
                    watch=w,
                    checkpoint=cp,
                )
                self.assertEqual(trace["status"], "Submitted" if audit else loops.EXIT)
                self.assertEqual(m.ask.call_count, 10 if audit else 7)
                self.assertEqual(trace["loop_guard"]["hit"]["period"], 3)
                self.assertEqual(trace["budget_check"]["observe"], audit)
