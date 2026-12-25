"""Exercise the real online state transitions with deterministic pair outcomes."""

import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from encore_harness import applicability as app
from encore_harness import cli, control
from encore_harness.engine.core import digest, load
from encore_harness.engine.sandbox import pack
from encore_harness.evidence import Evidence
from encore_harness.policy import identity, seed

FILES = {"lib.py": b"old", "test_lib.py": b"original"}
TEST = " test_lib.py"
ISSUE = "ValueError in lib.py" + TEST


def observation(fee=400, ok=True, size=200):
    return dict(visible=ok, fee=fee, input=size, output=0, opportunity=0)


def propose(edits=None):
    state = control.initial()
    meter = Mock()
    meter.ask.return_value = (
        dict(content=json.dumps(dict(reason="cost", edits=edits or {"window": 2048}))),
        dict(units=10),
    )
    prompt = "1 " + ISSUE
    actual = dict(observation(), opportunity=10**7)
    event = app.feedback(
        state, app.plan(state, prompt), app.fingerprint(prompt), actual, None, meter, "learn"
    )
    assert event["proposal"]["event"] == "propose"
    return state


def advance(
    state,
    i,
    task=ISSUE,
    *,
    fail=False,
    missing=False,
    shadow_error=False,
    shadow_status="Submitted",
):
    meta = dict(task=f"{i} {task}", base=str(i))
    calls = []

    def run(label, p):
        calls.append((label, p["window"]))
        if label == "shadow" and shadow_error:
            raise RuntimeError("cap")
        child = p != seed()
        body = "wrong" if fail and child else "fixed"
        return dict(
            status=shadow_status if label == "shadow" else "Submitted",
            changes={"lib.py": body},
            events=[],
            notes=[],
            receipts=[
                dict(input=50 if child else 80, output=1, cached=0, units=5400 if child else 8400)
            ],
        )

    def check(files, targets):
        assert files["test_lib.py"] == b"original"
        red = files["lib.py"] != b"fixed" and not missing
        return dict(rc=int(red), cases={"case": "failed" if red else "pass"}, errors=[])

    proof = Evidence(meta["task"], None, "trial", generate=False, check=check)
    out, event, trace = control.step(
        state, meta, pack(FILES), run, None, "trial", check=proof, contextual=True
    )
    assert event["version"] == identity(app.plan(state, meta["task"]).main)
    assert event["routing"] == app.plan(state, meta["task"]).audit
    return out, event, trace, calls


def learned(edits=None):
    s = propose(edits)
    for i in (2, 3, 4):
        s = advance(s, i)[0]
    return s


class Contextual(unittest.TestCase):
    def test_propose_compare_confirm_restore_then_rollback(self):
        s = propose()
        child = s["trials"][0]["child"]
        self.assertEqual(app.plan(s, "2 " + ISSUE).main, seed())
        s, ev, _, calls = advance(s, 2)
        self.assertEqual(calls, [("main", 3000), ("shadow", 2048)])
        self.assertEqual(ev["decision"], "wait")
        s, ev, trace, _ = advance(s, 3)
        self.assertEqual(ev["decision"], "probation")
        self.assertEqual(trace["receipts"][0]["units"], 8400)
        self.assertEqual(app.plan(s, "4 " + ISSUE, frozen=True).main, seed())
        s, ev, _, calls = advance(s, 4)
        self.assertEqual(calls, [("main", 2048), ("shadow", 3000)])
        self.assertEqual(ev["decision"], "confirmed")
        self.assertEqual(s["chain"], digest(ev))
        self.assertEqual(app.plan(s, "5 " + ISSUE, frozen=True).main, child)
        self.assertEqual(ev["comparison_after"]["robust_saving"], 5990)
        self.assertEqual(ev["comparison_after"]["trial_overhead"], 19210)
        self.assertEqual(ev["comparison_after"]["cold_saving"], 9000)
        s, ev, answer, calls = advance(s, 5, fail=True)
        self.assertEqual(answer["changes"]["lib.py"], "wrong")
        self.assertEqual(ev["decision"], "rollback")
        self.assertEqual(app.plan(s, "6 " + ISSUE).main, seed())
        self.assertIsNone(app.plan(s, "6 " + ISSUE).test)

    def test_joint_profile_no_global_veto_and_no_cross_context_pooling(self):
        s = learned()
        unrelated = app.plan(s, "Add support for exports")
        self.assertEqual(unrelated.audit["cues"], ["extension"])
        self.assertEqual(unrelated.main, seed())
        self.assertIsNone(unrelated.test)
        self.assertEqual(app.plan(s, "extend support in lib.py").main, seed())
        s, ev, _, calls = advance(s, 5, "TypeError" + TEST, fail=True)
        self.assertEqual(calls, [("main", 3000), ("shadow", 2048)])
        self.assertEqual(ev["decision"], "regression")
        self.assertEqual(app.plan(s, "6 " + ISSUE).main["window"], 2048)
        self.assertEqual(app.plan(s, "6 TypeError" + TEST).audit["reason"], "regression")
        self.assertEqual(app.plan(s, "opaque").audit["reason"], "no_cues")
        self.assertIsNone(app.plan(s, "opaque").test)

    def test_no_training_from_duplicate_or_without_red_test(self):
        s = propose()
        before = copy.deepcopy(s)
        s, ev, _, calls = advance(s, 1, "  " + ISSUE.upper())
        self.assertEqual(ev["decision"], "duplicate")
        self.assertEqual(s, before)
        self.assertEqual(len(calls), 1)
        s, ev, _, calls = advance(s, 2, missing=True)
        self.assertEqual(len(calls), 1)
        self.assertEqual(ev["abstention"], "no_reproduced_failure")
        s, ev, _, calls = advance(s, 3, "ValueError")
        self.assertEqual(ev["abstention"], "no_target")
        self.assertEqual(len(calls), 1)
        s, ev, _, _ = advance(s, 4, shadow_error=True)
        self.assertEqual(ev["abstention"], "shadow_unavailable")
        self.assertEqual(s["trials"][0]["votes"], [])

    def test_interrupted_comparison_never_votes_or_confirms(self):
        for status in ("PaymentRequired", "Budget"):
            for on_probation in (False, True):
                with self.subTest(status=status, on_probation=on_probation):
                    state = propose()
                    if on_probation:
                        for n in (2, 3):
                            state = advance(state, n)[0]
                    votes = state["trials"][0]["votes"]
                    updated, event, main, calls = advance(state, 4, shadow_status=status)
                    self.assertEqual(len(calls), 2)
                    self.assertEqual(main["status"], "Submitted")
                    self.assertEqual(event["decision"], "abstain")
                    self.assertEqual(event["shadow_error"], status)
                    self.assertIsNone(event["other"]["visible"])
                    self.assertGreater(event["other"]["fee"], 0)
                    self.assertEqual(updated["trials"][0]["votes"], votes)
                    self.assertEqual(app.plan(state, "5 " + ISSUE), app.plan(updated, "5 " + ISSUE))

    def test_missing_both_failed_and_cache_only_shortcuts(self):
        t = propose()["trials"][0]
        sig = app.cues(ISSUE)

        def add(i, a, b):
            return app.record(t, str(i), sig, a, b)

        self.assertEqual(add(1, observation(ok=None), observation()), "abstain")
        add(2, observation(10000, False), observation(1, False))
        self.assertEqual(app.assess(t, sig)["useful"], 0)
        for i in [3, 4]:
            status = add(i, observation(100), observation(80, True, 300))
        self.assertEqual(status, "cache_sensitive")
        add(5, observation(50, False), observation(300, False))
        self.assertLess(app.assess(t, sig)["robust_saving"], 0)
        self.assertEqual(app.assess(t, sig)["status"], "wait")
        with self.assertRaises(ValueError):
            add(5, observation(), observation())

    def test_restore_rejects_injected_or_misattributed_versions(self):
        for field in ("lineage", "retired", "duplicate", "origin", "unknown"):
            s = learned()
            t = s["trials"][0]
            if field == "lineage":
                t["child"]["skill"] = "unexpected free text"
            elif field == "retired":
                s["retired"].append(identity(t["child"]))
            elif field == "duplicate":
                t["votes"].append(t["votes"][0])
            elif field == "origin":
                t["votes"][0]["task"] = t["source_task"]
            else:
                t["votes"][0]["cues"] = ["untrusted"]
            with self.subTest(field=field), self.assertRaises(ValueError):
                app.plan(s, "6 " + ISSUE)

    def test_cli_frozen_preview_dispatch_and_persistence(self):
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(cli, "ROOT", Path(d)),
            patch.object(cli.legacy, "committed", return_value=("base", FILES)),
            patch.dict(cli.os.environ, {"DEEPSEEK_API_KEY": "offline"}),
        ):

            def call(*args):
                with contextlib.redirect_stdout(io.StringIO()) as stream:
                    cli.main(["--policy", "frozen", "--stream", "sample", *args])
                return json.loads(stream.getvalue())

            root = Path(d) / "online/streams" / call("--inspect")["stream"]
            s = learned()
            control.commit(s, {}, Path(d) / "job", root)
            original = (root / "state.json").read_bytes()
            self.assertEqual(call("--inspect")["branches"][0]["profiles"][0]["status"], "confirmed")
            task = "another " + ISSUE
            self.assertEqual(call("--task", "implement export")["version"], identity(seed()))
            preview = call("--task", task)
            with patch(
                "encore_harness.runner.execute",
                return_value=dict(
                    status="Submitted",
                    changes={"lib.py": "fixed"},
                    events=[],
                    notes=[],
                    receipts=[],
                ),
            ) as run:
                live = call("--task", task, "--live")
                run.assert_called_once()
                self.assertEqual(run.call_args.args[2]["window"], 2048)
            self.assertEqual(preview["version"], live["version"])
            self.assertEqual(load(live["audit"])["routing"], preview["routing"])
            self.assertEqual((root / "state.json").read_bytes(), original)

    def test_confirmed_child_can_generate_its_own_bounded_descendant(self):
        state = learned()
        task = "5 " + ISSUE
        route = app.plan(state, task)
        meter = Mock()
        meter.ask.return_value = (
            dict(content=json.dumps(dict(reason="telemetry", edits={"guide": "phase"}))),
            dict(units=10),
        )
        app.feedback(
            state,
            route,
            app.fingerprint(task),
            dict(observation(), opportunity=10**7),
            None,
            meter,
            "gen2",
        )
        selected = app.plan(state, "6 " + ISSUE)
        self.assertEqual(selected.main["window"], 2048)
        self.assertEqual(selected.test["guide"], "phase")
        self.assertEqual(selected.test["window"], 2048)
        self.assertEqual(app.comparison(selected, False), seed())
        self.assertEqual(app.comparison(selected, True), selected.test)
        self.assertIsNone(app.plan(state, "6 " + ISSUE, frozen=True).test)

    def test_mini_loop_receives_the_selected_recipe_and_returns_its_patch(self):
        from encore_harness import runner

        state = learned({"recipe": ["contrast", "edit", "verify", "submit"]})
        chosen = app.plan(state, "fresh " + ISSUE, frozen=True)

        class MemoryBox:
            def __init__(self, raw):
                self.edited = False

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def run(self, command):
                assert command == "edit"
                self.edited = True
                return dict(output="ok", returncode=0)

            def export(self, files):
                return {"lib.py": "fixed"} if self.edited else {}

        meter = Mock()
        receipt = dict(input=10, cached=0, output=2, flat=18, units=1800)
        meter.ask.side_effect = [
            (dict(content=json.dumps(item)), receipt)
            for item in (dict(command="edit"), dict(submit=True))
        ]
        with tempfile.TemporaryDirectory() as folder:
            trace = runner.execute(
                dict(task="fresh " + ISSUE, base="new"),
                pack(FILES),
                chosen.main,
                meter,
                "mini",
                Path(folder),
                box=MemoryBox,
            )
            self.assertEqual(trace["changes"], {"lib.py": "fixed"})
            self.assertEqual(trace["status"], "Submitted")
            self.assertIn(chosen.main["skill"], str(meter.ask.call_args_list[0].args[1]))
            self.assertNotEqual(chosen.main["skill"], seed()["skill"])

    def test_actual_cli_persists_comparison_and_avoids_side_effects_on_preview(self):
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(cli, "ROOT", Path(d)),
            patch.object(cli.legacy, "committed", return_value=("rev", FILES)),
            patch.dict(cli.os.environ, {"DEEPSEEK_API_KEY": "offline"}),
        ):

            def call(*args):
                with contextlib.redirect_stdout(io.StringIO()) as stream:
                    cli.main(["--policy", "evolving", "--stream", "live", *args])
                return json.loads(stream.getvalue())

            root = Path(d) / "online/streams" / call("--inspect")["stream"]
            control.commit(propose(), {}, Path(d) / "job", root)

            def worker(meta, packed, policy, meter, scope, output, *, watch=None):
                size = 100 if policy == seed() else 50
                return dict(
                    status="Submitted",
                    changes={"lib.py": "fixed"},
                    events=[],
                    notes=[],
                    receipts=[dict(input=size, cached=0, output=1, units=size * 100 + 400)],
                )

            def judge(files, targets):
                red = files["lib.py"] == b"old"
                return dict(rc=int(red), cases={"test": "failed" if red else "pass"}, errors=[])

            def proof(*args, **kwargs):
                return Evidence(*args, **kwargs, check=judge)

            with (
                patch.object(cli, "Evidence", side_effect=proof),
                patch("encore_harness.runner.execute", side_effect=worker) as execute,
            ):
                for i in range(2, 5):
                    task = str(i) + ISSUE
                    old = (root / "state.json").read_bytes()
                    preview = call("--task", task)
                    self.assertEqual(old, (root / "state.json").read_bytes())
                    live = call("--task", task, "--live")
                    self.assertEqual(live["version"], preview["version"])
                    self.assertEqual(live["routing"], preview["routing"])
                    self.assertEqual(load(live["audit"])["version"], preview["version"])
                self.assertEqual(execute.call_count, 6)
                self.assertEqual(live["decision"], "confirmed")
                self.assertEqual(call("--inspect")["comparison_count"], 3)
                self.assertEqual(call("--task", "new " + ISSUE)["routing"]["reason"], "confirmed")


class Transfer(unittest.TestCase):
    def test_shared_rule_requires_new_local_evidence_and_then_can_be_revoked(self):
        state, *_ = advance(propose(), 2)
        state, event, *_ = advance(state, 3, "ValueError repro" + TEST)
        self.assertEqual(event["decision"], "validate")
        fresh = "TypeError" + TEST
        plan = app.plan(state, fresh)
        assessment = plan.audit["assessments"][0]
        self.assertEqual(assessment["rule"], ["shared", app.cues(fresh)])
        self.assertEqual(assessment["local_support"], 0)
        self.assertEqual(plan.main, seed())
        self.assertIsNotNone(plan.test)
        self.assertIsNone(app.plan(state, fresh, frozen=True).test)
        self.assertEqual(app.plan(state, "new feature " + fresh).audit["reason"], "wait")
        state, event, _, calls = advance(state, 4, fresh)
        self.assertEqual(calls, [("main", 3000), ("shadow", 2048)])
        self.assertEqual(event["decision"], "probation")
        self.assertEqual(event["comparison_after"]["local_support"], 1)
        self.assertEqual(app.plan(state, fresh, frozen=True).main, seed())
        state, event, _, calls = advance(state, 5, fresh)
        self.assertEqual(calls, [("main", 2048), ("shadow", 3000)])
        self.assertEqual(event["decision"], "confirmed")
        self.assertEqual(event["comparison_after"]["rule"], assessment["rule"])
        self.assertEqual(app.plan(state, fresh, frozen=True).main["window"], 2048)
        # Another supported combination has not yet tested this rule locally.
        unseen = "repro TypeError in lib.py" + TEST
        self.assertEqual(app.plan(state, unseen).audit["reason"], "validate")
        self.assertEqual(app.plan(state, unseen, frozen=True).main, seed())
        state, event, *_ = advance(state, 6, fresh, fail=True)
        self.assertEqual(event["decision"], "rollback")
        self.assertEqual(app.plan(state, fresh).audit["reason"], "regression")
        self.assertEqual(app.plan(state, unseen).main, seed())

    def test_missing_target_withholds_confirmed_change_even_on_identical_cues(self):
        state = learned()
        for frozen in [True, False]:
            live = app.plan(state, ISSUE, files=FILES, frozen=frozen)
            self.assertEqual(live.main["window"], 2048)
            no_test = app.plan(state, ISSUE, files={"lib.py": b"old"}, frozen=frozen)
            self.assertEqual(no_test.main, seed())
            self.assertEqual(no_test.audit["reason"], "no_target")
            self.assertEqual(no_test.audit["withheld"], live.audit["path"])
            self.assertFalse(no_test.audit["path"])

    def test_inconclusive_or_regressing_probe_does_not_authorize_transfer(self):
        state, *_ = advance(propose(), 2)
        state, *_ = advance(state, 3, "ValueError repro" + TEST)
        fresh = "TypeError" + TEST
        state, event, *_ = advance(state, 4, fresh, missing=True)
        self.assertEqual(event["decision"], "abstain")
        self.assertEqual(app.plan(state, fresh).audit["reason"], "validate")
        state, event, *_ = advance(state, 5, fresh, fail=True)
        self.assertEqual(event["decision"], "regression")
        self.assertEqual(app.plan(state, fresh).main, seed())
        self.assertIsNone(app.plan(state, fresh).test)
