"""Tests for the checkpoint control plane. No network, generated execution or model calls."""

import copy
import unittest
from unittest.mock import Mock

from encore_harness.checked import Controls, Monitor
from encore_harness.checked_cli import disposition, learned
from encore_harness.engine.core import digest
from encore_harness.stopping import EMPTY, decide, event, event_kind, fit, options, replay
from encore_harness.witness import TEST, Witness, outcome, regression, request, valid_probe

FILES = {
    "src/demo.py": b"def size(n):\n    return n\n",
    "tests/test_demo.py": b"def test_small(): pass\n",
}
EDIT = {"src/demo.py": "def size(n):\n    return max(0,n)\n"}
P = {"buy": False, "stop": ["edit"]}
CMD = dict(cmd="apply", rc=0, text="")


def cases(state, name="a"):
    return dict(rc=int(state != "pass"), errors=[], cases={name: state}, details=[])


def old_and_new(task="first", before=True, after=True, bill=1):
    first = digest({"a.py": task})
    final = digest({"b.py": task})
    return dict(
        task=task,
        events=[event(1, first, EMPTY, "other", "preserved", False)],
        steps=[10, 20, 30],
        final=final,
        verdicts={first: {"ok": before}, final: {"ok": after}},
        witness=dict(samples=[dict(step=1, patch=first, signal="confirmed")], bill={"units": bill}),
    )


class StoppingTests(unittest.TestCase):
    def test_16_options_and_zero_overhead_on_disabled_branch(self):
        self.assertEqual(len(options()), 16)
        r = old_and_new()
        result = replay(r, P)
        self.assertEqual((result["units"], result["step"], result["probe"]), (10, 1, 0))
        probe = replay(r, dict(buy=True, stop=[]))
        self.assertEqual((probe["units"], probe["step"], probe["probe"]), (11, 1, 1))

    def test_on_conflicting_signal_no_shortcut(self):
        r = old_and_new()
        r["witness"]["samples"][0]["signal"] = "still_red"
        self.assertEqual(replay(r, dict(buy=True, stop=["edit"]))["units"], 61)
        self.assertEqual(replay(r, P)["units"], 10)

    def test_failure_text_dominates_green_shell_status(self):
        for text in (
            "Traceback (most recent call last)",
            "AssertionError: expected",
            "1 failed, 4 passed",
            "no tests ran",
        ):
            self.assertEqual(event_kind("python -m pytest", 0, text), "failure")
        self.assertEqual(event_kind("pytest", 0, "1 passed, 3 skipped"), "suite")
        self.assertEqual(event_kind("pytest", 0, "1 skipped"), "other")
        self.assertEqual(event_kind("echo OK", 0, "OK"), "other")

    def test_stop_is_not_a_positive_grade(self):
        c = Controls("fix size", FILES, check=lambda *_: cases("pass"))
        m = Monitor(P, c)
        m.observe(1, EDIT, CMD)
        original = copy.deepcopy(m.selection)
        m.observe(2, {"src/demo.py": "oops\n"}, CMD)
        self.assertEqual(m.finish(2, {}), original)
        self.assertEqual(m.patches[original["patch"]], EDIT)
        self.assertEqual(
            disposition(dict(selection=original, controls=c.observed)), "existing_tests_preserved"
        )

    def test_new_revision_resets_block(self):
        m = Monitor(P, Controls("x", FILES, check=lambda *_: cases("pass")))
        m.observe(1, EDIT, dict(CMD, rc=1))
        m.observe(2, EDIT, CMD)
        self.assertIsNone(m.selection)
        m.observe(3, {"src/demo.py": "def size(n): return abs(n)\n"}, CMD)
        self.assertEqual(m.selection["step"], 3)

    def test_missing_and_broken_suites_cannot_approve(self):
        for legacy in ("regression", "unavailable", "unknown"):
            e = event(1, digest(EDIT), EMPTY, "other", legacy, False)
            self.assertEqual(decide(P, e), "continue")
        self.assertEqual(decide(P, event(1, EMPTY, "x", "other", "preserved", False)), "continue")

    def test_fit_does_not_trade_away_known_success(self):
        rows = [old_and_new("a"), old_and_new("b"), old_and_new("c")]
        self.assertEqual(fit(rows)["policy"], P)
        rows[1]["verdicts"][rows[1]["events"][0]["patch"]]["ok"] = False
        self.assertEqual(fit(rows)["policy"], dict(buy=False, stop=[]))

    def test_new_data_can_enable_a_useful_check(self):
        rows = [old_and_new("a"), old_and_new("b"), old_and_new("c", False, True)]
        rows[2]["witness"]["samples"][0]["signal"] = "still_red"
        self.assertEqual(fit(rows)["policy"], dict(buy=True, stop=[]))
        for r in rows:
            r["witness"]["bill"]["units"] = 2000
        self.assertEqual(fit(rows)["policy"], dict(buy=False, stop=[]))

    def test_invalid_and_duplicate_pairs_fail(self):
        with self.assertRaises(ValueError):
            fit([old_and_new(), old_and_new()])
        r = old_and_new("a")
        r["events"][0]["step"] = 8
        with self.assertRaises(ValueError):
            fit([r, old_and_new("b")])

    def test_unchanged_suites_are_rechecked_per_unique_delta(self):
        check = Mock(return_value=cases("pass"))
        control = Controls("fix", FILES, check)
        for delta in [EDIT, EDIT, {"src/demo.py": "a=1"}]:
            control.evaluate(delta)
        self.assertEqual(check.call_count, 3)
        self.assertEqual(check.call_args_list[0].args[0], FILES)
        self.assertEqual(
            check.call_args_list[1].args[0]["tests/test_demo.py"], FILES["tests/test_demo.py"]
        )

    def test_existing_reproduction_requires_same_tests(self):
        ctrl = Controls("fix", FILES, Mock(side_effect=[cases("failed"), cases("pass")]))
        self.assertEqual(ctrl.evaluate(EDIT)["status"], "repaired_visible")
        ctrl = Controls("fix", FILES, Mock(side_effect=[cases("failed"), cases("pass", "other")]))
        self.assertEqual(ctrl.evaluate(EDIT)["status"], "unknown")
        self.assertEqual(regression(cases("pass"), cases("skip")), "regression")

    def test_compiled_program(self):
        p = learned()
        self.assertEqual(p["version"], digest(p["policy"]))
        self.assertIn(p["policy"], options())


class WitnessTests(unittest.TestCase):
    def test_never_send_candidate_or_future_information(self):
        calls = request(
            "handle negative input", FILES, {"src/demo.py": "SECRET_ANSWER"}, ["tests/test_demo.py"]
        )
        self.assertNotIn("SECRET_ANSWER", str(calls))
        self.assertIn("return n", str(calls))

    def test_reject_trivial_tests(self):
        for text in ("assert True", "import os; assert os.name", "assert 1 == 1"):
            with self.assertRaises(ValueError):
                valid_probe('{"test":"def test_requested_behavior(): ' + text + '"}')

    def test_inconclusive_is_not_a_failure(self):
        name = "test_check.py"
        self.assertEqual(
            outcome(dict(cases("failed", name + "::" + TEST), details=["ImportError: typo"]), name),
            "unknown",
        )
        self.assertEqual(outcome(cases("failed", "other"), name), "unknown")

    def evaluator(self, states):
        meter = Mock()
        meter.ask.return_value = (
            {
                "content": '{"test":"def test_requested_behavior(): import demo; assert demo.size(-1)==0"}'
            },
            {"units": 1},
        )
        values = iter(states)

        def check(files, paths):
            if paths == ["tests/test_demo.py"]:
                return cases("pass")
            return cases(next(values), paths[0] + "::" + TEST)

        return Witness("handle negative input", FILES, meter, "unit", check=check)

    def test_repeated_red_green_and_no_double_charge(self):
        w = self.evaluator(["failed", "pass", "failed", "pass"])
        self.assertEqual(w.evaluate(EDIT, 1)["signal"], "confirmed")
        self.assertEqual(w.evaluate(EDIT, 2)["step"], 1)
        self.assertEqual(len(w.log["checks"]), 6)
        w.meter.ask.assert_called_once()

    def test_flaky_or_always_passing_probes_abstain(self):
        w = self.evaluator(["failed", "pass", "pass", "pass"])
        self.assertEqual(w.evaluate(EDIT, 1)["signal"], "unstable")
        w = self.evaluator(["pass"])
        self.assertEqual(w.evaluate(EDIT, 1)["signal"], "unknown")

    def test_wrong_patch_cannot_borrow_another_result(self):
        row = dict(selection={"patch": digest(EDIT)}, controls={})
        w = {"samples": [dict(patch="other", signal="confirmed")]}
        self.assertEqual(disposition(row, w), "insufficient_evidence")
        row["controls"][digest(EDIT)] = {"status": "regression"}
        self.assertEqual(disposition(row, w), "regression_detected")
