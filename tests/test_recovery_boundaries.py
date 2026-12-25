"""Keep control suites comparable, and audit only the phase that caused an exit."""

import unittest

from encore_harness import joint
from encore_harness.repro import Reproduction

FILES = {
    "foo.py": b"x=1\n",
    "bar.py": b"x=1\n",
    "tests/test_foo.py": b"",
    "tests/test_bar.py": b"",
}
FIRST = {"foo.py": "x=2\n"}
SECOND = {**FIRST, "bar.py": "x=2\n"}


def simple(cases):
    return dict(rc=int("failed" in cases.values()), cases=cases, errors=[])


def check(files, paths):
    seen = {}
    for path in paths:
        if path == "test_behavior.py":
            ok = files["foo.py"] == b"x=2\n"
        elif path == "tests/test_bar.py":
            # A pre-existing consumer of foo is broken by both modifications.
            ok = files["foo.py"] != b"x=2\n"
        else:
            ok = True
        seen[path + "::test_normal"] = "pass" if ok else "failed"
    return simple(seen)


def before_after(files, paths):
    return simple(dict(original="pass", target="pass" if files["foo.py"] == b"x=2\n" else "failed"))


class Recovery(unittest.TestCase):
    def test_backup_must_pass_the_test_that_condemned_final(self):
        verifier = Reproduction("Repair a helper", FILES, "test_behavior.py", b"repro", check=check)
        cp = joint.Checkpoint({}, "s", verifier)
        self.assertFalse(cp.see(1, FIRST))
        self.assertIsNotNone(cp.hit)
        self.assertFalse(cp.see(2, SECOND))
        status = cp.finish(3, SECOND, "Submitted")
        self.assertEqual(
            check({**FILES, "foo.py": FIRST["foo.py"].encode()}, ["tests/test_bar.py"])["rc"],
            1,
        )
        self.assertFalse(cp.final["confirmed_loss"], (status, cp.final, cp.checks))
        self.assertNotEqual(status, joint.RECOVERED)

    def test_reverted_to_known_failing_original(self):
        for status in ("Submitted", "Budget", "LimitsExceeded"):
            with self.subTest(status=status):
                verifier = joint.RepositoryCheck(
                    "test tests/test_foo.py", FILES, check=before_after
                )
                cp = joint.Checkpoint({}, "s", verifier)
                self.assertFalse(cp.see(1, FIRST))
                self.assertIsNotNone(cp.hit)
                self.assertFalse(cp.see(2, {}))
                returned = cp.finish(3, {}, status)
                self.assertEqual(returned, joint.RECOVERED, cp.final)
                self.assertEqual(cp.chosen, FIRST)

    def test_control_real_reversion_with_nonempty_patch(self):
        v = joint.RepositoryCheck("test tests/test_foo.py", FILES, check=before_after)
        cp = joint.Checkpoint({}, "s", v)
        self.assertFalse(cp.see(1, FIRST))
        broken = {"foo.py": "x=3\n"}
        self.assertFalse(cp.see(2, broken))
        self.assertEqual(cp.finish(3, broken, "Submitted"), joint.RECOVERED)
        self.assertEqual(cp.chosen, FIRST)


class Scheduling(unittest.TestCase):
    def test_after_failure_audit_does_not_disable_unrelated_no_target_loop_guard(self):
        import json
        from contextlib import nullcontext, redirect_stdout
        from io import StringIO
        from unittest.mock import patch

        from encore_harness import cli, control, value
        from encore_harness.policy import identity

        state = control.initial()
        scope = "repository/" + identity(state["current"])
        for k in ("supported-1", "supported-2"):
            value.record(
                state.setdefault("budget_memory", {}),
                scope,
                k,
                True,
                10,
                phase=value.REPAIRED,
            )
        state["budget_audits"] = {value.REPAIRED + "/" + scope: "previous-stop"}

        def preview(task):
            stream = StringIO()
            with (
                patch.object(cli, "locked", return_value=nullcontext(state)),
                patch.object(cli.legacy, "committed", return_value=("base", {"foo.py": b"x=1"})),
                redirect_stdout(stream),
            ):
                cli.main(["--policy", "evolving", "--joint", "--task", task])
            return json.loads(stream.getvalue())

        for i in range(2):
            data = preview("Please document foo " + str(i))
            self.assertTrue(data["budget_audit_due"])
            self.assertIsNotNone(data["loop_policy"]["cut"])
            self.assertFalse(data["observe_loops"], data)
