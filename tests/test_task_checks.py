"""Check local feedback isolation without an external request or a Docker daemon."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from encore_harness import activity, task_checks
from encore_harness.engine.core import digest, save
from encore_harness.submission import contains_secret

CMD = """PYTHONPATH=src:. python - <<'PY'
from calc import double
assert double(4) == 8
PY"""
BAD = dict(returncode=1, output='  File "<stdin>", line 2, in <module>\nAssertionError\n')
CLEAN = dict(returncode=0, output="")
FILES = {"calc.py": b"def double(x): return x + x + 1\n"}
PATCH = {"calc.py": "def double(x): return x * 2\n"}


def learn(run=None):
    worker = task_checks.TaskChecks(FILES, run=run or Mock(return_value=("AssertionError", BAD)))
    assert not worker.observe(1, CMD, BAD, {}, {}, 10)
    return worker


class Checks(unittest.TestCase):
    def test_only_extract_the_standalone_program(self):
        probe = task_checks.extract(CMD)
        self.assertEqual(probe.runtime, "Python")
        self.assertEqual(probe, task_checks.extract("ls; " + CMD))
        self.assertEqual(
            probe,
            task_checks.extract(
                "cat > /tmp/c.py <<'PY'\n"
                + probe.body
                + "\nPY\ncd /job && PYTHONPATH=src:. python /tmp/c.py"
            ),
        )
        self.assertEqual(
            probe, task_checks.extract("PYTHONPATH=src:. python -c '" + probe.body + "'")
        )
        self.assertNotIn("not-run", task_checks.extract("echo not-run && " + CMD).command())
        self.assertEqual(task_checks.extract("node -e 'assert.strictEqual(1,0)'").runtime, "Node")
        for invalid in (
            "python -O -c 'assert 1'",
            "python -c 'print(1)'",
            "python -c 'assert 1' | tail",
            "python -c 'assert 1'; echo hi",
            "python -c 'assert 1' && cat x",
            "cat bad.py",
            "PYTHONPATH=../bad python -c 'assert 1'",
            CMD + "\nuname",
            CMD.replace("'PY'", "PY").replace("4", "$value"),
            "python -c 'assert True # sk-aabbccddeeff'",
            CMD + "x" * 5000,
        ):
            self.assertIsNone(task_checks.extract(invalid), invalid[:32])

    def test_stop_credential_substrings_from_dropping_ordinary_css_names(self):
        self.assertFalse(contains_secret('class="task-list-item-checkbox"'))
        for value in ("sk-abcdefghijk", "token=sk-abcdef123456", "prefixsk-" + "x" * 28):
            self.assertTrue(contains_secret(value))

    def test_only_failures_on_original_are_eligible(self):
        run = Mock()
        state = task_checks.TaskChecks(FILES, run=run)
        for result, changes, left in [
            (CLEAN, {}, 8),
            (BAD, PATCH, 8),
            (BAD, {}, 1),
            (dict(BAD, returncode=124), {}, 9),
        ]:
            self.assertFalse(state.observe(2, CMD, result, changes, changes, left))
        run.assert_not_called()
        self.assertIsNone(state.probe)

    def test_same_exception_class_with_different_message_or_line_is_not_stable(self):
        for problem in (
            BAD["output"].replace("2", "3"),
            BAD["output"].replace("Error", "Error: other"),
        ):
            state = learn(Mock(return_value=("AssertionError", dict(BAD, output=problem))))
            self.assertIsNone(state.probe)
            self.assertEqual(state.log[-1]["kind"], "skipped")
        state = learn(Mock(side_effect=RuntimeError("sandbox unavailable")))
        self.assertIsNone(state.probe)
        self.assertFalse(state.observe(2, CMD, BAD, {}, {}, 8))
        self.assertEqual(state.runs, 1)

    def test_failed_edit_then_corrected_edit_and_receipt(self):
        run = Mock(
            side_effect=[("AssertionError", BAD), ("AssertionError", BAD), ("passed", CLEAN)]
        )
        rows = []
        broken = {"calc.py": "def double(x): return x\n"}
        with activity.listen(rows.append):
            state = learn(run)
            self.assertIn("still fails", state.observe(2, "edit", CLEAN, {}, broken, 8))
            self.assertFalse(state.observe(3, "read", CLEAN, broken, broken, 7))
            hint = state.observe(4, "edit", CLEAN, broken, PATCH, 6)
            self.assertIn("passed", hint)
            self.confirm_delivery(state, hint)
        self.assertEqual(run.call_count, 3)
        self.assertTrue(all("output" not in row for row in rows))
        self.assertEqual(
            [row["kind"] for row in rows],
            ["skill_candidate", "skill_ready", "skill_failed", "skill_passed", "skill_delivered"],
        )
        self.assertFalse(any(row["phase"] == "learn" for row in rows))
        self.assertIsNone(task_checks.TaskChecks(FILES).probe)
        self.assertFalse(state.report()["events"][-1].get("promoted"))

    def confirm_delivery(self, state, hint):
        with tempfile.TemporaryDirectory() as tmp:
            key = "a" * 64
            meter = SimpleNamespace(root=Path(tmp))
            reply = {"content": "ok"}
            bill = dict(key=key, reply=digest(reply))
            state.delivered(meter, bill, 5)
            self.assertNotIn(state.log[-1]["kind"], ("delivered", "guard_sent"))
            for value in ("other", hint):
                state.pending = hint
                save(
                    meter.root / "receipts" / key[:2] / (key + ".json"),
                    dict(
                        reply=reply,
                        body=dict(
                            messages=[dict(role="user", content="Shell result\nexit 0" + value)]
                        ),
                    ),
                )
                state.delivered(meter, bill, 5)
                if value == "other":
                    self.assertNotIn(state.log[-1]["kind"], ("delivered", "guard_sent"))

    def test_guard_delivery_does_not_claim_reuse(self):
        state = task_checks.TaskChecks(FILES)
        hint = state.observe(1, "edit", CLEAN, {}, {"calc.py": "def double(y, x): return x+x"}, 4)
        self.assertIn("positional", hint)
        self.confirm_delivery(state, hint)
        self.assertEqual([e["kind"] for e in state.log], ["guard", "guard_sent"])
        self.assertEqual(state.runs, 0)

    def test_controlled_work_and_unknown_result(self):
        state = learn()
        state.run = Mock(return_value=("passed", CLEAN))
        prev = {}
        for i in range(10):
            edit = {"calc.py": str(i)}
            state.observe(i + 2, "edit", CLEAN, prev, edit, 12 - i)
            prev = edit
        self.assertEqual(state.runs, task_checks.MAX_RUNS)
        self.assertEqual(state.log[-1]["kind"], "unavailable")
        state = learn()
        state.run = Mock(return_value=("TypeError", BAD))
        self.assertIn("inconclusive", state.observe(2, "edit", CLEAN, {}, PATCH, 5))

    def test_replay_declines_write_side_effects_or_early_exit(self):
        with patch.object(task_checks.workspace, "RepositoryBox") as make:
            box = make.return_value.__enter__.return_value
            box.run.return_value = CLEAN
            for changed in ({}, PATCH):
                box.export.return_value = changed
                self.assertEqual(
                    task_checks.execute_probe(FILES, {}, task_checks.extract(CMD))[0], "unavailable"
                )

    def test_example_is_a_complete_record_without_a_model_or_workspace(self):
        record = json.loads(
            (Path(task_checks.__file__).parent / "ui" / "check-example.json").read_text()
        )
        self.assertTrue(record["archived"])
        self.assertFalse(record["running"])
        events = record["events"]
        self.assertEqual(
            [e["kind"] for e in events if e["kind"].startswith("skill_")],
            [
                "skill_candidate",
                "skill_ready",
                "skill_passed",
                "skill_delivered",
                "skill_passed",
                "skill_delivered",
            ],
        )
        self.assertGreater(record["result"]["paid_cny"], 0)
        self.assertNotIn("private/", str(record))
