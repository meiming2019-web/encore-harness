"""Offline contract tests. No model, network, or Docker is used here."""

import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from encore_harness import cli
from encore_harness.context import Context
from encore_harness.control import (
    checked,
    commit,
    discover,
    initial,
    locked,
    step,
    update,
    verdict,
    visible_result,
)
from encore_harness.engine.core import digest, load
from encore_harness.engine.sandbox import pack
from encore_harness.evidence import TEST, Evidence, parse
from encore_harness.policy import identity, mutate, propose, request, seed
from encore_harness.runner import StreamProvider


def messages():
    return [
        dict(role="system", content="Keep the contract"),
        dict(role="user", content="Original user request" * 30),
        dict(role="assistant", content="action"),
        dict(role="tool", content="exit 0\n" + "A" * 1000),
        dict(role="tool", content="exit 1\n" + "B" * 1000),
        dict(role="tool", content="exit 0\n" + "C" * 1500),
        dict(role="tool", content="exit 0\n" + "D" * 2000),
    ]


class Cache(unittest.TestCase):
    def warmed(self, hit):
        ctx = Context()
        for i in (0, hit):
            ctx.project(messages(), dict(seed(), context="append"), 4, 400000)
            ctx.observe(dict(input=1700, cached=i, flat=2000))
        return ctx

    def test_hot_prefix_is_kept_cold_prefix_is_folded(self):
        raw = messages()
        old = copy.deepcopy(raw)
        for hot, expected in [(1700, "append"), (0, "compact")]:
            ctx = self.warmed(hot)
            view, note = ctx.project(raw, seed(), 3, 400000)
            self.assertEqual(note["decision"], expected)
            self.assertEqual(note["saving_units"] > note["refill_units"], not hot)
            self.assertEqual(raw, old)
            self.assertEqual(view[:3], raw[:3])
            self.assertEqual(view[4:], raw[4:])
            self.assertEqual(view[3] == raw[3], bool(hot))

    def test_prefix_stays_folded_and_raw_mutation_is_rejected(self):
        ctx = self.warmed(0)
        raw = messages()
        compacted, _ = ctx.project(raw, seed(), 3, 400000)
        repeat, event = ctx.project(raw, seed(), 2, 400000)
        self.assertEqual(repeat, compacted)
        self.assertEqual(event["decision"], "append")
        raw[3]["content"] += "changed"
        with self.assertRaises(ValueError):
            ctx.project(raw, seed(), 2, 400000)

    def test_pressure_overrides_append_without_erasing_last_error(self):
        raw = messages()
        view, row = self.warmed(1700).project(raw, dict(seed(), context="append"), 1, 5000)
        self.assertEqual(row["decision"], "pressure")
        self.assertNotEqual(view[3], raw[3])
        self.assertEqual(view[4:], raw[4:])

    def test_dedup_never_hides_a_new_result_or_failure(self):
        worker = StreamProvider(None, "test", seed(), 400000, 1900)
        worker.steps = 26
        worker.state = lambda: {}

        def observe(text, rc=0):
            return worker.format_observation_messages(
                {"extra": {"actions": [{"command": "read", "tool_call_id": "x"}]}},
                [{"returncode": rc, "output": text}],
                {},
            )[0]["content"]

        self.assertNotIn("unchanged successful", observe("a" * 900))
        self.assertIn("unchanged successful", observe("a" * 900))
        self.assertNotIn("unchanged successful", observe("b" * 900))
        for _ in range(2):
            self.assertNotIn("unchanged successful", observe("b" * 900, 1))


class Trust(unittest.TestCase):
    def test_changes_are_bounded_and_validated_on_restore(self):
        for edits in [
            {"cap": 300},
            {"skill": "new instructions"},
            {"grader": "pass"},
            {"guide": "unknown"},
            {"retain": True},
            {"window": -1},
            {"dedup": 1},
            {"recipe": ["verify", "edit", "submit"]},
            {"recipe": ["execute", "edit", "verify", "submit"]},
            {"recipe": ["edit", "edit", "verify", "submit"]},
            {"retain": seed()["retain"]},
        ]:
            with self.subTest(edits=edits), self.assertRaises(ValueError):
                mutate(seed(), edits)
        s = initial()
        s["current"] = mutate(seed(), {"recipe": ["batch", "edit", "verify", "submit"]})
        checked(s)
        s["current"]["skill"] = "arbitrary text"
        with self.assertRaises(ValueError):
            checked(s)

    def test_duplicate_votes_outliers_and_regressions(self):
        def vote(k, saved, old=True, new=True):
            return dict(task=k, old=old, new=new, saved=saved)

        win = vote("a", 100000)
        self.assertEqual(verdict([win], 1), "wait")
        self.assertEqual(verdict([win, vote("b", 1)], 1), "wait")
        self.assertEqual(verdict([win, vote("b", 2)], 1), "promote")
        self.assertEqual(verdict([win, vote("c", 50, new=False)], 0), "regression")
        self.assertEqual(verdict([vote("a", -2), vote("b", -3)], 1), "more_expensive")
        with self.assertRaises(ValueError):
            verdict([win, win], 10)

    def test_test_selection_abstains_on_ambiguity(self):
        fs = {"mod.py": b"", "tests/test_mod.py": b""}
        self.assertEqual(discover("repair", fs, fs), ["tests/test_mod.py"])
        fs["other/test_mod.py"] = b""
        self.assertEqual(discover("repair", fs, fs), [])
        self.assertEqual(discover("check tests/test_mod.py", fs, {}), ["tests/test_mod.py"])

    def test_unavailable_checks_and_missing_tests_are_not_a_pass(self):
        t = dict(status="Submitted", changes={"mod.py": "a"})
        good = dict(rc=0, errors=[], cases={"a": "pass"})
        for result in [None, dict(good, rc=-1), dict(good, cases={}), dict(good, errors=["x"])]:
            self.assertIsNone(visible_result(t, {}, ["test.py"], result, Mock()))
        self.assertIsNone(visible_result(t, {}, [], good, Mock()))
        self.assertFalse(visible_result(t, {}, ["test.py"], good, lambda *a: dict(good, cases={})))
        self.assertFalse(visible_result(dict(t, status="Budget"), {}, [], good, Mock()))
        self.assertIsNone(visible_result(t, {}, ["test.py"], good, lambda *a: dict(good, rc=2)))
        t["changes"] = {"tests/test_mod.py": "pass"}
        with self.assertRaises(ValueError):
            visible_result(t, {}, ["test.py"], good, Mock())

    def test_proposal_cost_defer_invalid_and_quarantine(self):
        s = initial()
        meter = Mock()
        self.assertEqual(propose(s, meter, "trial")["event"], "defer")
        meter.ask.assert_not_called()
        changes = dict(window=2048)
        s["retired"].append(identity(mutate(seed(), changes)))
        for edits in [changes, {"cap": 1}]:
            s["credit"] = 10**7
            meter.ask.return_value = (
                dict(content=json.dumps(dict(reason="x", edits=edits))),
                dict(units=50),
            )
            self.assertEqual(propose(s, meter, "trial")["event"], "invalid")
            self.assertIsNone(s["pending"])
            self.assertEqual(s["credit"], 0)

    def test_sequential_admission_frozen_answer_and_rollback(self):
        s = initial()
        s["credit"] = 10**7
        meter = Mock()
        meter.ask.return_value = (
            dict(content=json.dumps(dict(reason="private reason", edits=dict(window=2048)))),
            dict(units=50),
        )
        seen = []
        packed = pack({"mod.py": b"pass", "tests/test_mod.py": b"pristine"})

        def worker(label, policy):
            seen.append((label, policy["window"]))
            return dict(
                status="Submitted",
                changes={"mod.py": "pass"},
                events=[],
                notes=[],
                receipts=[
                    dict(input=300, output=1, cached=0, units=1000 if label == "main" else 600)
                ],
            )

        def check(files, targets):
            self.assertEqual(files["tests/test_mod.py"], b"pristine")
            return dict(rc=0, errors=[], cases={"a": "pass"})

        def advance(state, number):
            task = dict(task="private request", base=str(number))
            return step(state, task, packed, worker, meter, "develop", check=check)

        old = copy.deepcopy(s)
        t, p, _ = advance(s, 1)
        self.assertEqual(s, old)
        self.assertEqual(seen, [("main", 3000)])
        self.assertEqual(p["proposal"]["event"], "propose")
        self.assertNotIn("private", json.dumps(request(t)))
        self.assertEqual(t["chain"], digest(p))
        same, duplicate, _ = advance(t, 1)
        self.assertEqual(same, t)
        self.assertEqual(duplicate["decision"], "duplicate")
        t, e, _ = advance(t, 2)
        self.assertEqual(e["decision"], "wait")
        t, e, actual = advance(t, 3)
        self.assertEqual(e["decision"], "promote")
        self.assertEqual(actual["receipts"][0]["units"], 1000)
        self.assertTrue(t["probation"])
        self.assertEqual(t["current"]["window"], 2048)
        self.assertEqual(t["parent"], seed())
        version = identity(t["current"])
        provisional = copy.deepcopy(t)
        t, e, _ = advance(t, 4)
        self.assertEqual(seen[-2:], [("main", 2048), ("shadow", 3000)])
        self.assertFalse(t["probation"])
        self.assertEqual(e["decision"], "confirmed")
        for item in (t, provisional):
            signal = dict(visible=False, opportunity=20)
            self.assertEqual(update(item, "n", signal, {"visible": True}), "rollback")
            self.assertIn(version, item["retired"])
            self.assertEqual(item["current"], seed())
        meter.ask.assert_called_once()

    def test_state_persistence_and_dry_run(self):
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(cli, "ROOT", Path(d)),
            patch.object(cli.legacy, "committed", return_value=("base", {"mod.py": b"pass"})),
        ):

            def preview(mode, stream):
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    cli.main(["--task", "fix", "--policy", mode, "--stream", stream])
                return json.loads(out.getvalue())

            key = preview("evolving", "a")["stream"]
            root = Path(d) / "online" / "streams" / key
            with locked(root) as s:
                s["parent"] = s["current"]
                s["current"] = mutate(seed(), {"window": 2500})
                s["probation"] = True
                commit(s, {"decision": "promote"}, Path(d) / "job", root)
            self.assertEqual(preview("frozen", "a")["version"], identity(seed()))
            live = preview("evolving", "a")
            self.assertEqual(live["version"], identity(load(root / "state.json")["current"]))
            self.assertEqual(live["paid_requests"], 0)
            self.assertNotEqual(preview("frozen", "b")["stream"], key)
            self.assertFalse((Path(d) / "private").exists())

    def test_inspect_is_local_and_cannot_be_combined_with_live(self):
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(cli, "ROOT", Path(d)),
            patch.object(cli.legacy, "committed") as read_repo,
        ):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                cli.main(["--policy", "evolving", "--inspect"])
            info = json.loads(out.getvalue())
            self.assertEqual(info["paid_requests"], 0)
            self.assertEqual(info["confirmed"], identity(seed()))
            self.assertEqual(info["recent"], [])
            read_repo.assert_not_called()
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                cli.main(["--policy", "evolving", "--live", "--inspect"])

    def test_cli_live_contract_updates_only_in_evolving_mode(self):
        # Record a local, deterministic billing event to exercise the CLI boundary.
        from encore_harness.engine.core import save

        def run(meta, packed, policy, meter, scope, path, *, watch=None):
            meter.account(scope, 1000)
            meter.account(scope, paid=750)
            t = dict(
                status="Submitted",
                changes={"mod.py": "pass"},
                receipts=[dict(input=100, output=1, cached=0, units=375)],
                notes=[],
                events=[],
            )
            save(path / "trace.json", t)
            (path / "result.diff").write_text("a diff")
            return t

        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(cli, "ROOT", Path(d)),
            patch.object(cli.legacy, "committed", return_value=("base", {"mod.py": b"pass"})),
            patch.dict(cli.os.environ, {"DEEPSEEK_API_KEY": "offline-test"}),
            patch("encore_harness.runner.execute", side_effect=run),
        ):

            def call(mode):
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    cli.main(["--policy", mode, "--live", "--task", "fix"])
                return json.loads(out.getvalue())

            a = call("evolving")
            self.assertIsNone(a["visible"])
            self.assertEqual(a["paid_cny"], 750 / 1e8)
            self.assertEqual(a["reserved_cny"], 0)
            self.assertEqual(a["next_history"], 1)
            self.assertTrue(Path(a["output"]).is_file())
            self.assertEqual(load(a["audit"])["decision"], "observe")
            same = call("evolving")
            self.assertEqual(same["decision"], "duplicate")
            self.assertEqual(same["next_history"], 1)
            f = call("frozen")
            self.assertEqual(f["decision"], "frozen")
            self.assertEqual(f["next_history"], 1)

    def test_meter_cap_and_legacy_dispatch(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.main(["--task", "repair", "--policy", "evolving", "--cap", "nan"])
        with patch.object(cli.legacy, "main") as prior:
            cli.main(["--task", "repair"])
            prior.assert_called_once_with(["--task", "repair"])


class BehavioralEvidence(unittest.TestCase):
    files = {"mod.py": b"old", "test_mod.py": b"pristine"}
    targets = ["test_mod.py"]
    task = "repair existing behavior"
    ok = {"errors": [], "rc": 0, "cases": {"test_mod.py::a": "pass"}}
    red = {"errors": [], "rc": 1, "cases": {"test_mod.py::a": "failed"}}

    def signal(self, gate):
        before = gate(self.files, self.targets)
        t = dict(changes={"mod.py": "fixed"}, status="Submitted")
        return visible_result(t, self.files, self.targets, before, gate)

    def test_green_to_green_cannot_promote(self):
        meter = Mock()
        gate = Evidence(self.task, meter, "t", generate=False, check=Mock(return_value=self.ok))
        self.assertIsNone(self.signal(gate))
        self.assertEqual(gate.log["basis"], "regression_only")
        meter.ask.assert_not_called()

    def test_existing_failure_no_extra_request(self):
        meter = Mock()
        gate = Evidence(self.task, meter, "t", check=Mock(side_effect=[self.red, self.ok]))
        self.assertTrue(self.signal(gate))
        self.assertEqual(gate.log["basis"], "existing_failure")
        meter.ask.assert_not_called()

    def test_model_probe_is_shared_but_old_tests_stay_pristine(self):
        meter = Mock()
        meter.ask.return_value = (
            dict(content=json.dumps(dict(test="def test_requested_behavior():\n    assert True"))),
            dict(units=20),
        )
        sources = []

        def judge(files, targets):
            if targets == self.targets:
                self.assertEqual(files["test_mod.py"], b"pristine")
                return self.ok
            sources.append(files[targets[0]])
            passed = files["mod.py"] == b"fixed"
            return dict(
                rc=0 if passed else 1,
                errors=[],
                cases={targets[0] + "::" + TEST: "pass" if passed else "failed"},
            )

        gate = Evidence(self.task, meter, "t", check=judge)
        self.assertTrue(self.signal(gate))
        t = dict(changes={"mod.py": "other"}, status="Submitted")
        self.assertIsNone(visible_result(t, self.files, self.targets, self.ok, gate))
        self.assertEqual(len(sources), 3)
        self.assertEqual(len(set(sources)), 1)
        meter.ask.assert_called_once()
        self.assertNotIn("fixed", str(meter.ask.call_args))
        self.assertEqual(gate.log["basis"], "reproduced_failure")

    def test_probe_error_or_passing_original_abstains(self):
        for result in [self.ok, dict(rc=2, cases={}, errors=["collection"])]:
            meter = Mock()
            meter.ask.return_value = (
                dict(
                    content=json.dumps(dict(test="def test_requested_behavior():\n    assert True"))
                ),
                dict(units=20),
            )
            gate = Evidence(
                self.task, meter, "t", check=Mock(side_effect=[self.ok, result, self.ok])
            )
            self.assertIsNone(self.signal(gate))
        meter.ask.side_effect = RuntimeError("cap")
        gate = Evidence(self.task, meter, "t", check=Mock(return_value=self.ok))
        self.assertIsNone(self.signal(gate))
        self.assertEqual(gate.log["probe_error"], "RuntimeError")

    def test_probe_cannot_hide_a_regression(self):
        gate = Evidence(
            self.task, None, "t", generate=False, check=Mock(side_effect=[self.ok, self.red])
        )
        self.assertFalse(self.signal(gate))

    def test_probe_format_checks(self):
        for src in [
            "",
            "raise SystemExit()",
            "def test_requested_behavior():\n    pass",
            "def test_requested_behavior():\n    import subprocess\n    assert True",
            "def test_requested_behavior():\n    assert open('a')",
        ]:
            with self.assertRaises(ValueError):
                parse(json.dumps(dict(test=src)))
