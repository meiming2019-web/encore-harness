"""Offline checks of execution telemetry, including the observed six-check sequence."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from encore_harness import applicability, control, policy, runner
from encore_harness.engine.sandbox import pack
from encore_harness.telemetry import execution_stats

CHECK = "python -m pytest secret_tests.py -q"


def event(seconds, count=34, rc=0):
    return dict(cmd=CHECK, rc=rc, text=f"secret_output\n{count} passed in {seconds}s\n")


def trace(events):
    return dict(
        policy=policy.seed(),
        status="LimitsExceeded",
        notes=[],
        changes={"secret_file.py": "secret_patch"},
        events=events,
        receipts=[dict(units=100 + i, cached=0, input=1, output=0) for i in range(len(events))],
    )


class PolicyFeedback(unittest.TestCase):
    def test_elapsed_time_only_repetition_is_evidence_not_credit(self):
        # Anonymized timings from the historical parser repair, calls 20 through 25.
        times = [0.06, 0.03, 0.11, 0.18, 0.05, 0.10]
        t = trace([event(s) for s in times])
        t.update(started=10.0, ended=11.125)
        row = policy.compact(t, False)
        self.assertEqual(row["pytest_commands"], 6)
        self.assertEqual(row["repeated_passes"], 5)
        self.assertEqual(row["repeated_pass_fee"], sum(range(101, 106)))
        self.assertEqual(row["opportunity"], row["fee"])
        self.assertEqual(row["elapsed_ms"], 1125)
        self.assertFalse(row["submitted"])
        self.assertIs(row["visible"], False)
        self.assertNotIn("first_edit_call", row)
        self.assertNotIn("progress_chars", row)
        self.assertNotIn("secret_", json.dumps(row))
        self.assertEqual(t["events"][0], event(times[0]))

    def test_a_new_check_failure_or_intervening_action_breaks_the_sequence(self):
        for middle in (
            event(0.2, count=33),
            event(0.2, rc=1),
            dict(event(0.2), cmd="echo changed"),
            dict(event(0.2), cmd=CHECK + " -x"),
            dict(event(0.2), text="other\n34 passed in 0.2s\n"),
            dict(event(0.2), text="secret_output\n1 failed, 34 passed in 0.2s\n"),
        ):
            with self.subTest(middle=middle):
                data = trace([event(0.1), middle, event(0.3)])
                self.assertEqual(execution_stats(data)["repeated_passes"], 0)

    def test_unaligned_billing_and_private_metadata(self):
        data = trace([event(0.1), event(0.2)])
        data["receipts"].insert(0, data["receipts"][0])
        data["telemetry"] = dict(
            grade=3, secret="private", progress_calls="private", first_edit_call=1
        )
        row = policy.compact(data, None)
        self.assertEqual(row["repeated_passes"], 1)
        self.assertIsNone(row["repeated_pass_fee"])
        self.assertIsNone(row["visible"])
        self.assertEqual(row["first_edit_call"], 1)
        self.assertFalse({"secret", "grade", "progress_calls"} & row.keys())

    def test_mini_loop_to_constrained_proposal(self):
        class Box:
            def __init__(self, packed):
                self.files = {}

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                pass

            def run(self, command):
                if command == "edit":
                    self.files = {"secret_file.py": "secret_patch"}
                return dict(output="secret_output", returncode=0)

            def export(self, files):
                return self.files.copy()

        worker = Mock()
        actions = [{"command": cmd} for cmd in ("inspect", "edit", CHECK)] + [{"submit": True}]
        worker.ask.side_effect = [
            (
                dict(content=json.dumps(dict(action, progress="secret_note"))),
                dict(input=25, output=2, cached=0, flat=33, units=3300),
            )
            for action in actions
        ]
        task = "Repair secret_file.py and run secret_tests.py"
        with tempfile.TemporaryDirectory() as tmp:
            t = runner.execute(
                {"task": task},
                pack({"secret_file.py": b"original"}),
                policy.seed(),
                worker,
                "main",
                Path(tmp),
                box=Box,
            )
        self.assertEqual(worker.ask.call_count, 4)
        self.assertEqual(t["status"], "Submitted")
        row = policy.compact(t, True)
        self.assertEqual(row["first_edit_call"], 2)
        self.assertEqual(row["last_edit_call"], 2)
        self.assertEqual(row["progress_calls"], 4)
        self.assertEqual(row["progress_chars"], 4 * len("secret_note"))
        self.assertEqual(row["pytest_commands"], 1)

        state = control.initial()
        plan = applicability.plan(state, task)
        meter = Mock()
        meter.ask.return_value = (
            dict(content=json.dumps(dict(reason="Inspect first", edits={"window": 2048}))),
            dict(units=200),
        )
        report = applicability.feedback(
            state,
            plan,
            applicability.fingerprint(task),
            dict(row, opportunity=10**7),
            None,
            meter,
            "review",
        )
        self.assertEqual(report["proposal"]["event"], "propose")
        meter.ask.assert_called_once()
        prompts = meter.ask.call_args.args[1]
        self.assertNotIn("secret_", json.dumps(prompts))
        sent = json.loads(prompts[1]["content"])["observations"][-1]
        self.assertEqual(sent["first_edit_call"], 2)
        self.assertEqual(sent["command_chars"], len(CHECK + "inspectedit"))
        self.assertIs(sent["visible"], True)
        self.assertEqual(state["current"], policy.seed())
        self.assertEqual(len(state["trials"]), 1)
        self.assertEqual(state["trials"][0]["votes"], [])
