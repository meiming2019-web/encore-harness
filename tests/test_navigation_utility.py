"""A fixed primary, counterfactual delivery, real accounting and future-only adoption."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from encore_harness import (
    applicability,
    control,
    joint,
    memory_index,
    navigation,
    policy,
    run_insights,
    series,
    unified,
)
from encore_harness import navigation_utility as utility
from encore_harness.engine.core import balance, digest


def observation(saved=100, **more):
    return dict(
        dict(
            trial="paired",
            old=True,
            new=True,
            verified=True,
            paused=False,
            extra=30,
            saved=saved,
            normalized=saved,
            cold=saved,
        ),
        **more,
    )


def assess(*records):
    return utility.assess(dict(enumerate(records)))


class Utility(unittest.TestCase):
    def test_single_large_saving_never_suffices(self):
        win = observation(500)
        self.assertEqual(assess(win)["decision"], "withhold")
        self.assertEqual(assess(win, observation(-1))["reason"], "cost")
        self.assertEqual(assess(win, observation(cold=-1))["reason"], "cache")
        self.assertEqual(assess(win, observation(normalized=-1))["reason"], "cost")
        self.assertEqual(assess(win, observation())["decision"], "use")
        incomplete = dict(trial="inconclusive", incomplete=True, verified=True, extra=1)
        self.assertEqual(assess(win, observation(), incomplete)["decision"], "suspend")

    def test_failure_never_earns_savings_and_a_regression_vetoes_reuse(self):
        row = assess(observation(), observation(), observation(9000, new=False))
        self.assertEqual((row["saving_units"], row["regressions"]), (200, 1))
        self.assertEqual(row["decision"], "suspend")
        for new in (True, False):
            worse = observation(-2000, old=False, new=new)
            self.assertEqual(assess(observation(), observation(), worse)["reason"], "cost")
            better = observation(500, old=False, new=new)
            self.assertEqual(assess(better, observation())["decision"], "withhold")

    def test_inspection_skips_malformed_or_unverified_histories(self):
        for value in (None, [], {"key": None}, {"key": {"unknown": observation()}}):
            with self.subTest(value=value):
                self.assertEqual(utility.summaries(dict(seen=[], navigation_utility=value)), [])

    def test_recurring_demand_must_cover_learning_cost(self):
        first = observation(saved=20)
        second = observation(saved=400)
        decision = assess(first, second)
        self.assertEqual((decision["break_even"], decision["learning_units"]), (3, 60))
        self.assertEqual(decision["decision"], "withhold")
        seen = dict(trial="skipped", verified=True, extra=0)
        row = assess(first, second, seen)
        self.assertEqual((row["decision"], row["pairs"]), ("use", 2))
        self.assertEqual(assess(first, second, dict(seen, verified=False))["decision"], "withhold")

    def test_tariff_boundary_cannot_artificially_shorten_payback(self):
        peak = observation(1010000, normalized=10000, cold=10000, extra=990000)
        row = assess(peak, peak)
        self.assertEqual(row["break_even"], 198)
        self.assertEqual(row["decision"], "withhold")

    def test_browser_projection_rejects_untrusted_fields(self):
        row = dict(assess(observation()), change="line", trial="none", next_decision=None)
        clean = run_insights.public_utility(dict(row, private="do not show", path="private.py"))
        self.assertEqual(clean, dict(navigation_utility=row))
        for field, bad in (
            ("next_decision", "custom"),
            ("reason", "unsafe"),
            ("pairs", False),
            ("break_even", 0),
            ("both_passed", 2),
            ("saving_units", 1.5),
        ):
            self.assertEqual(run_insights.public_utility({**row, field: bad}), {})


class Deployment(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state = control.initial()
        self.bucket = "repository/" + policy.identity(policy.seed())
        self.files = series.FILES
        self.task = series.CASES[2].task
        self.votes = {digest(i): dict(helped=["test_peer"], missed=[]) for i in range(2)}
        self.state["navigation"] = {self.bucket: self.votes}
        self.calls = []
        self.peer_ok = True
        self.main_ok = True
        self.delivered = True
        self.ready = True
        self.stop = False
        self.unsettled = False
        self.mixed = False
        self.main_delivered = True
        self.repeated_failure = None
        self.mock = self.enterContext(patch.object(unified, "work", side_effect=self.work))
        self.enterContext(
            patch.object(unified, "schedule", return_value=("observe", dict(reason="no_cues")))
        )
        self.enterContext(patch.object(joint, "RepositoryCheck", side_effect=self.checker))
        self.enterContext(
            patch("http.client.HTTPSConnection", side_effect=AssertionError("offline"))
        )

    def checker(self, *args, **kwargs):
        def evaluate(files):
            return dict(signal=utility.GREEN if "passed" in files["refunds.py"] else utility.RED)

        return Mock(
            ready=self.ready,
            evaluate=evaluate,
            before={"cases": {self.repeated_failure or digest(args[0]): "failed"}},
        )

    def work(self, label, selected, actions, *, meta, navigator, meter, **kwargs):
        self.assertEqual(actions, {})
        navigator.start()
        learned = navigator.log[0]["path"] == "refunds.py"
        self.calls.append((label, learned))
        fee = 3000 if learned else 10000
        meter.account(label, reserve=fee)
        if not self.unsettled or label == "main":
            meter.account(label, paid=fee)
        passed = self.peer_ok if label == "shadow" else self.main_ok
        body = self.files["refunds.py"].decode() + ("# passed " if passed else "# failed ") + label
        return dict(
            task=meta,
            status="Budget" if self.stop else "Submitted",
            policy=selected,
            budget=list(unified.WORKER_LIMITS),
            experience=dict(hits=[]),
            changes={"tests/test_x.py": body}
            if self.mixed
            else {}
            if self.stop
            else {"refunds.py": body},
            notes=[],
            events=[],
            receipts=[dict(input=fee // 100, output=0, cached=0, units=fee)],
            navigation=dict(
                actions=navigator.log,
                initial=navigator.initial_ranking(
                    self.main_delivered if label == "main" else self.delivered
                ),
            ),
        )

    def job(self, tag, cap=0.5):
        path = Path(self.enterContext(tempfile.TemporaryDirectory(dir=self.root)))
        meta = dict(task=self.task + " " + tag, base="head", workspace=True)
        self.calls.clear()
        meter = unified.JobMeter(cap, root=path)
        prior = self.state
        self.state, event, main = unified.run_job(prior, meta, self.files, meter, tag, path)
        if event.get("learning_committed"):
            memory_index._validate(prior, self.state, event, control.identify(meta))
        self.assertEqual(event["primary"], digest(main))
        self.assertEqual(event["main_patch"], digest(main["changes"]))
        info = run_insights.report(prior, self.state, event, main, meter.usage)
        self.assertEqual(run_insights.public(info), info)
        self.assertNotIn("refunds.py", json.dumps(info))
        self.spent = balance(meter)
        self.event = event
        return info["navigation_utility"]

    def test_primary_never_swapped_approval_only_changes_future_requests(self):
        one = self.job("alpha")
        self.assertEqual(self.calls, [("main", False), ("shadow", True)])
        self.assertEqual(self.event["branch"], "navigation")
        self.assertEqual(
            (one["pairs"], one["trial"], one["next_decision"]), (0, "paired", "withhold")
        )
        self.assertEqual(self.spent, (13000, 0))
        two = self.job("beta")
        self.assertEqual(self.calls, [("main", False), ("shadow", True)])
        self.assertEqual((two["decision"], two["next_decision"]), ("withhold", "use"))
        three = self.job("gamma")
        self.assertEqual(self.calls, [("main", True)])
        self.assertEqual((three["decision"], three["pairs"], three["break_even"]), ("use", 2, 1))
        self.assertEqual((three["saving_units"], three["learning_units"]), (14000, 6000))
        self.assertEqual(self.spent, (3000, 0))
        before = digest(self.state)
        retry = self.job("gamma")
        self.assertEqual(retry["reason"], "duplicate")
        self.assertEqual(self.calls, [("main", False)])
        self.assertEqual(digest(self.state), before)

    def test_incomplete_peer_blocks_adoption_without_marking_a_test_failure(self):
        work = self.work

        def stop_peer(label, *args, **kwargs):
            result = work(label, *args, **kwargs)
            if label == "shadow":
                result.update(status="Budget", changes={})
            return result

        self.mock.side_effect = stop_peer
        report = self.job("budget")
        self.assertEqual((report["trial"], report["next_decision"]), ("inconclusive", "suspend"))
        later = self.job("later")
        self.assertEqual(self.calls, [("main", False)])
        self.assertEqual((later["decision"], later["regressions"]), ("suspend", 0))
        self.assertEqual(utility.summaries(self.state)[0]["learning_units"], 3000)

    def test_candidate_that_edits_tests_cannot_be_approved(self):
        work = self.work

        def edit_tests(label, *args, **kwargs):
            result = work(label, *args, **kwargs)
            if label == "shadow":
                result["changes"]["tests/test_x.py"] = "pass"
            return result

        self.mock.side_effect = edit_tests
        self.assertEqual(self.job("mixed")["next_decision"], "suspend")
        self.assertEqual(self.job("later")["decision"], "suspend")

    def test_bad_peer_suspends_only_this_profile_and_cannot_change_patch(self):
        self.peer_ok = False
        self.assertEqual(self.job("alpha")["next_decision"], "suspend")
        self.assertEqual(self.job("beta")["regressions"], 1)
        self.assertEqual(self.calls, [("main", False)])
        nav = navigation.Navigator(self.files, self.task, self.votes, general=True)
        other = utility.select(self.state, nav, "other", unified.WORKER_LIMITS, targets=True)
        self.assertEqual(other.report["pairs"], 0)

    def test_stale_or_undelivered_evidence_never_authorizes(self):
        self.delivered = False
        self.assertEqual(self.job("alpha")["trial"], "inconclusive")
        row = self.job("beta")
        self.assertEqual((row["pairs"], row["learning_units"]), (0, 3000))
        self.assertEqual(self.calls, [("main", False)])

    def test_budget_or_failing_primary_prevents_a_paid_peer(self):
        self.job("alpha", cap=0.00015)
        self.assertEqual(self.calls, [("main", False)])
        self.main_ok = False
        self.job("beta")
        self.assertEqual(self.calls, [("main", False)])
        self.assertEqual(self.spent, (10000, 0))

    def test_interrupted_audit_never_commits(self):
        before = digest(self.state)
        self.unsettled = True
        self.job("alpha")
        self.assertEqual(digest(self.state), before)
        self.assertEqual(self.event["decision"], "interrupted")
        self.assertEqual(self.spent, (10000, 3000))

    def test_active_requires_a_fresh_check_and_pauses_on_failure(self):
        self.job("alpha")
        self.job("beta")
        self.ready = False
        self.assertEqual(self.job("gamma")["reason"], "no_check")
        self.assertEqual(self.calls, [("main", False)])
        self.ready = True
        self.main_ok = False
        self.assertEqual(self.job("delta")["next_decision"], "suspend")
        self.assertEqual(self.calls, [("main", True)])
        self.assertEqual(self.job("epsilon")["decision"], "suspend")
        self.assertEqual(self.calls, [("main", False)])

    def test_moved_implementation_is_withheld_before_the_first_request(self):
        self.job("alpha")
        self.job("beta")
        markers = self.state["navigation_layout"][self.bucket]
        self.assertIn(digest("refunds.py"), markers)
        before = digest(self.state["navigation_utility"])
        old = self.files
        self.files = {
            **old,
            "refunds.py": b"from pricing import refund_amount\nfrom impl import refund\n",
            "impl.py": old["refunds.py"],
        }
        report = self.job("moved")
        self.assertEqual((report["decision"], report["reason"]), ("suspend", "layout_changed"))
        self.assertEqual(self.calls, [("main", False)])
        self.assertEqual(digest(self.state["navigation_utility"]), before)
        self.assertNotIn("navigation_observation", self.event)
        self.files = old
        self.assertEqual(self.job("restored")["decision"], "use")
        self.assertEqual(self.calls, [("main", True)])

    def test_corrupt_layout_is_withheld_and_legacy_state_still_loads(self):
        self.job("alpha")
        self.job("beta")
        markers = self.state["navigation_layout"][self.bucket]
        markers[digest("refunds.py")] = {"symbols": None}
        nav = navigation.Navigator(self.files, self.task, self.votes, general=True)
        result = utility.select(self.state, nav, self.bucket, unified.WORKER_LIMITS, targets=True)
        self.assertEqual(result.report["reason"], "unavailable")
        self.assertFalse(nav.rules)
        del self.state["navigation_layout"]
        self.assertEqual(self.job("legacy")["decision"], "use")

    def test_redirect_still_requires_approval_reproduction_and_delivery(self):
        self.job("alpha")
        self.job("beta")
        old = self.files
        self.files = {
            **old,
            "refunds.py": b"from .impl import refund, refund_amount\n",
            "impl.py": old["refunds.py"],
        }
        from encore_harness import navigation_layout

        # The synthetic worker appends a comment. Simulate a real body edit.
        mark = navigation_layout.anchor(old["refunds.py"], old["refunds.py"].replace(b"4", b"3"))
        self.state["navigation_layout"][self.bucket][digest("refunds.py")] = mark

        def choose(state, **kwargs):
            nav = navigation.Navigator(self.files, self.task, self.votes, general=True)
            choice = utility.select(state, nav, self.bucket, unified.WORKER_LIMITS, **kwargs)
            return choice, nav

        for state, options in (
            ({**self.state, "navigation_utility": {}}, dict(targets=True)),
            ({**self.state, "navigation_utility": None}, dict(targets=True)),
            (self.state, dict(targets=False)),
            (self.state, dict(targets=True, blocked=True)),
        ):
            result, nav = choose(state, **options)
            self.assertFalse(result.active)
            self.assertEqual(nav.queue, nav.rows)
            self.assertIsNone(nav.redirected_from)
        self.ready = False
        result, nav = choose(self.state, targets=True)
        self.assertEqual(result.report["reason"], "no_check")
        self.assertEqual(nav.queue, nav.rows)
        self.assertIsNone(nav.redirected_from)
        self.ready = True
        result, nav = choose(self.state, targets=True)
        self.assertTrue(result.active)
        self.assertEqual(result.report["reason"], "forwarded")
        self.assertIn("impl.py", nav.start())
        self.assertEqual(nav.redirected_from, "refunds.py")
        nav.queue = [next(r for r in nav.rows if r["path"] == "refunds.py")]
        self.assertEqual(nav._next(1, "alternate"), "")
        result.inspect(dict(changes={}), nav)
        self.assertEqual(result.signal, "unverified")
        result.record(self.state, {})
        self.assertEqual(result.report["next_decision"], "suspend")

    def test_abandoned_deployment_is_not_forgotten(self):
        self.job("alpha")
        self.job("beta")
        self.stop = True
        self.assertEqual(self.job("gamma")["next_decision"], "suspend")
        self.assertNotIn(applicability.fingerprint(self.task + " gamma"), self.state["seen"])
        self.stop = False
        self.assertEqual(self.job("delta")["decision"], "suspend")

    def test_changed_wording_of_the_same_failure_cannot_confirm_itself(self):
        self.repeated_failure = "tests/test_refunds.py::test_bug"
        self.job("alpha")
        row = self.job("beta")
        self.assertEqual(row["reason"], "duplicate")
        self.assertEqual(self.calls, [("main", False)])
        self.assertEqual(len(next(iter(self.state["navigation_utility"].values()))), 1)

    def test_an_untried_policy_cannot_block_qualified_navigation(self):
        self.job("alpha")
        self.job("beta")
        pending = applicability.Plan(policy.seed(), {"other": True}, None, {"reason": "wait"})
        with patch.object(applicability, "plan", return_value=pending):
            self.assertEqual(self.job("gamma")["decision"], "use")
            self.assertEqual(self.calls, [("main", True)])
            self.assertEqual(self.event["schedule"]["reason"], "qualified_ranking")

    def test_unfinished_changes_to_tests_also_pause_deployment(self):
        self.job("alpha")
        self.job("beta")
        self.stop = self.mixed = True
        self.assertEqual(self.job("gamma")["next_decision"], "suspend")
        self.stop = self.mixed = False
        self.assertEqual(self.job("delta")["decision"], "suspend")

    def test_missing_primary_delivery_pauses_deployment(self):
        self.job("alpha")
        self.job("beta")
        self.main_delivered = False
        self.assertEqual(self.job("gamma")["next_decision"], "suspend")
        self.assertEqual(self.event["navigation"]["outcome"], "unverified")

    def test_corrupt_or_copied_evidence_cannot_deploy(self):
        self.job("alpha")
        ledger = next(iter(self.state["navigation_utility"].values()))
        copy = next(iter(ledger.values())).copy()
        for fake in [copy, {}, dict(copy, extra=-1), dict(copy, verified=1)]:
            corrupt = {**ledger, digest("spoof"): fake}
            self.assertFalse(utility.valid_history(corrupt, set(corrupt)))
        ledger[digest("spoof")] = dict(copy, evidence=digest("fake"))
        nav = navigation.Navigator(self.files, self.task, self.votes, general=True)
        outcome = utility.select(self.state, nav, self.bucket, unified.WORKER_LIMITS, targets=True)
        self.assertEqual(outcome.report["reason"], "unavailable")
        self.assertFalse(nav.rules)

    def test_no_targets_or_changed_worker_limits_get_no_approval(self):
        self.job("alpha")
        self.job("beta")
        for limits, targets, reason in [
            (unified.WORKER_LIMITS, False, "no_check"),
            ((5, 2000, 500), True, "collecting"),
        ]:
            nav = navigation.Navigator(self.files, self.task, self.votes, general=True)
            result = utility.select(self.state, nav, self.bucket, limits, targets=targets)
            self.assertEqual(result.report["reason"], reason)
            self.assertFalse(nav.rules)
            self.assertEqual(nav.queue[0]["path"], "pricing.py")

    def test_uninformative_audit_needs_fresh_search_credit(self):
        self.delivered = False
        self.job("alpha")
        nav = navigation.Navigator(self.files, self.task, self.votes, general=True)
        result = utility.select(self.state, nav, self.bucket, unified.WORKER_LIMITS, targets=True)
        result.signal = utility.GREEN
        main = dict(
            navigation=dict(initial=dict(first_changed=False)),
            telemetry=dict(first_edit_call=2),
            receipts=[dict(units=9000), dict(units=1000)],
        )
        self.assertFalse(result.should_compare(main, 10000, 50000))
        self.assertEqual(result.opportunity, 9000)
        result.history[digest("another")] = dict(opportunity=13000)
        self.assertTrue(result.should_compare(main, 10000, 50000))
