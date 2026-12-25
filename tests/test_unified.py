"""Check the public entry, shared budget, recovery and cross-task policy decisions."""

import contextlib
import io
import json
import os
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

from encore_harness import applicability, control, loops, navigation_feedback, policy, unified
from encore_harness.engine.core import Meter, PaymentRequired, balance, digest, load
from encore_harness.evidence import Evidence

FILES = {"lib.py": b"x = 0\n", "tests/test_lib.py": b"original"}
TASK = "Repair ValueError in lib.py. Check tests/test_lib.py."
META = dict(base="head", task=TASK)
CHANGE = {"lib.py": "x = 1\n"}


def trace(meta=META, *, status="Submitted", changes=None, size=80):
    return dict(
        status=status,
        task=meta,
        changes=CHANGE if changes is None else changes,
        notes=[],
        events=[dict(cmd="edit", rc=0, text="edited")],
        receipts=[dict(units=size * 100, input=size, output=0, cached=0)] * 2,
        budget=list(unified.WORKER_LIMITS),
        experience=dict(hits=[]),
    )


def proof(task, meter, scope, *, generate):
    def check(files, targets):
        assert targets == ["tests/test_lib.py"]
        red = files["lib.py"] != CHANGE["lib.py"].encode()
        return dict(rc=int(red), cases={"test": "failed" if red else "pass"}, errors=[])

    return Evidence(task, meter, scope, generate=generate, check=check)


class Unified(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.meter = unified.JobMeter(0.5, root=self.root)
        self.prior = control.initial()
        self.run = self.enterContext(patch.object(unified, "work", return_value=trace()))
        self.enterContext(patch.object(unified, "Evidence", side_effect=proof))
        self.enterContext(patch.object(navigation_feedback, "verified", return_value="unverified"))
        self.enterContext(
            patch("http.client.HTTPSConnection", side_effect=AssertionError("offline"))
        )

    def job(self, meta=META):
        return unified.run_job(self.prior, meta, FILES, self.meter, "job", self.root)

    def test_only_one_installed_command_preview_and_inspection_are_free(self):
        manifest = Path(__file__).resolve().parents[1] / "pyproject.toml"
        self.assertEqual(
            tomllib.loads(manifest.read_text())["project"]["scripts"],
            {"encore-harness": "encore_harness.unified:main"},
        )
        with (
            patch.object(unified, "ROOT", self.root),
            patch.object(unified, "committed", return_value=("base", FILES)) as snapshot,
            patch.dict(os.environ, {}, clear=True),
        ):
            for args in (["--task", TASK], ["--inspect"]):
                with contextlib.redirect_stdout(io.StringIO()) as stdout:
                    unified.main(args)
                self.assertEqual(json.loads(stdout.getvalue())["paid_requests"], 0)
            self.assertEqual(snapshot.call_count, 1)
            for args in (
                ["--task", TASK, "--live"],
                ["--inspect", "--live"],
                ["--task", TASK, "--cap", "nan"],
                ["--task", TASK, "--policy", "fixed"],
            ):
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    unified.main(args)
            self.run.assert_not_called()
            self.assertFalse(list(self.root.rglob("state.json")))

    def test_history_is_per_repo_and_a_retry_cannot_add_a_vote_across_commits(self):
        def call(*args):
            with contextlib.redirect_stdout(io.StringIO()) as stdout:
                unified.main(list(args))
            return json.loads(stdout.getvalue())

        with (
            patch.object(unified, "ROOT", self.root),
            patch.object(unified, "committed", side_effect=[("old", FILES), ("new", FILES)]),
            patch.dict(os.environ, {"DEEPSEEK_API_KEY": "offline"}),
        ):
            first = call("--task", TASK, "--live")
            self.assertEqual(first["next_history"], 1)
            self.assertEqual(load(first["audit"])["primary"], digest(trace()))
            self.assertIsNone(first["accepted_by_independent_tests"])
            before = call("--inspect")
            retry = call("--task", "  " + TASK.upper(), "--live")
            self.assertEqual(retry["decision"], "duplicate")
            self.assertEqual(before, call("--inspect"))
            self.assertEqual(call("--repo", "/another/repo", "--inspect")["history"], 0)
            self.assertEqual(self.run.call_count, 2)

    def test_changed_authorized_checkout_stops_before_billing_or_inference(self):
        with (
            patch.object(unified, "ROOT", self.root),
            patch.object(unified.repository, "snapshot", return_value=("new", FILES)),
            patch.dict(os.environ, {"DEEPSEEK_API_KEY": "offline"}),
            patch.object(unified, "JobMeter") as meter,
            patch.object(unified, "run_job") as job,
            self.assertRaises(unified.RepositoryChanged),
        ):
            unified.main(["--task", TASK, "--live"], expected_commit="approved")
        meter.assert_not_called()
        job.assert_not_called()
        self.run.assert_not_called()
        self.assertFalse(list(self.root.rglob("state.json")))

    def test_no_training_on_interruption_and_no_new_request_after_uncertain_charge(self):
        for status in ("PaymentRequired", "Submitted"):
            self.run.return_value = trace(status=status)
            if status == "Submitted":
                self.meter.account("unresolved", reserve=100)
            new, event, _ = self.job()
            self.assertEqual(event["decision"], "interrupted")
            self.assertEqual(new, self.prior)
        with patch.object(Meter, "ask") as ask, self.assertRaises(PaymentRequired):
            self.meter.ask("retry", [])
        ask.assert_not_called()

    def test_one_meter_and_no_paid_followups_without_headroom(self):
        self.meter.account("main", reserve=self.meter.cap)
        self.meter.account("main", paid=self.meter.cap)
        with patch.object(self.meter, "ask", side_effect=AssertionError("no headroom")):
            _, event, _ = self.job()
            self.assertEqual(event["schedule"]["reason"], "no_headroom")
            self.run.return_value = trace(status="Budget")
            _, event, _ = self.job()
            self.assertEqual(event["recovery"]["recommended"], "review")
            self.assertEqual(event["decision"], "stop")

    def test_review_cannot_submit_or_teach_from_an_unfinished_draft(self):
        draft = trace(status="LimitsExceeded")
        self.run.return_value = draft

        def review(scope, messages, limit):
            self.assertEqual(scope, "job/review")
            self.meter.account("review", reserve=500)
            self.meter.account("review", paid=200)
            return {"content": '{"decision":"submit","reason":"already edited"}'}, {"units": 200}

        with patch.object(self.meter, "ask", side_effect=review):
            new, event, output = self.job()
        self.assertEqual(new, self.prior)
        self.assertIs(output, draft)
        self.assertEqual(output["status"], "LimitsExceeded")
        self.assertEqual(event["recovery"]["selected"], "first")
        self.assertEqual(balance(self.meter), (200, 0))
        self.assertEqual(self.run.call_count, 1)
        self.assertIs(self.run.call_args.kwargs["meter"], self.meter)
        self.run.return_value = trace(status="LimitsExceeded", changes={})
        self.assertEqual(self.job()[1]["decision"], "stop")

    def test_loop_stop_forces_an_observation_without_granting_learning_credit(self):
        self.run.return_value = trace(status=loops.EXIT, changes={})
        self.prior, event, _ = self.job()
        self.assertTrue(event["loop_audit_due"])
        self.assertFalse(self.prior["seen"])
        self.assertFalse(self.prior["library"]["episodes"])
        self.job()
        self.assertTrue(self.run.call_args.kwargs["observe"])

    def test_costly_trace_proposes_then_only_later_tasks_compare_and_confirm(self):
        def worker(label, selected, actions, *, meta, meter, **kwargs):
            self.assertIs(meter, self.meter)
            self.assertFalse(actions)
            first = meta["task"] == TASK
            size = 30000 if first else (80 if selected == policy.seed() else 40)
            return trace(meta, size=size)

        self.run.side_effect = worker
        answer = dict(content=json.dumps(dict(reason="Less output", edits={"window": 2048})))
        with patch.object(self.meter, "ask", return_value=(answer, dict(units=10))) as ask:
            self.prior, event, primary = self.job()
            self.assertEqual(event["decision"], "propose")
            self.assertEqual(self.run.call_count, 1)
            self.assertNotIn("prefetch", json.loads(ask.call_args.args[1][1]["content"])["options"])
            self.assertFalse(self.prior["trials"][0]["votes"])
            for i, expected in enumerate(("wait", "probation", "confirmed"), 1):
                self.run.reset_mock()
                meta = dict(base="head", task=f"{i} " + TASK)
                self.prior, event, primary = self.job(meta)
                self.assertEqual(event["decision"], expected)
                self.assertEqual(event["primary"], digest(primary))
                self.assertEqual([c.args[0] for c in self.run.call_args_list], ["main", "shadow"])
                self.assertEqual(len(self.prior["trials"][0]["votes"]), i)
            self.assertEqual(ask.call_count, 1)
        confirmed = applicability.plan(self.prior, "later " + TASK, files=FILES)
        self.assertEqual(confirmed.audit["reason"], "confirmed")
        self.assertEqual(confirmed.main["window"], 2048)
        self.assertEqual(len(self.prior["library"]["episodes"]), 4)

    def test_failed_verifier_preserves_primary_without_minting_a_policy(self):
        with patch.object(unified, "Evidence", side_effect=OSError("verifier unavailable")):
            new, event, result = self.job()
        self.assertEqual(event["decision"], "abstain")
        self.assertEqual(result["changes"], CHANGE)
        self.assertNotIn("trials", new)
        self.assertEqual(self.run.call_count, 1)
