"""No credentials or containers needed. Test abstention, accounting, fitting and selection."""

import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from encore_harness import recover_cli as cli
from encore_harness.admission import compare, select
from encore_harness.continuation import facts, inspect_draft, review_messages
from encore_harness.engine.core import Meter, digest, load
from encore_harness.engine.sandbox import pack
from encore_harness.recovery import choose, fit, route

RECOVERY = Path(__file__).with_name("fixtures") / "recovery.json"


def trace(*, draft=True, tests=0, status="LimitsExceeded"):
    return dict(
        task=dict(id="example", task="Repair output"),
        status=status,
        changes={"pkg/a.py": "a=2\n"} if draft else {},
        events=[dict(cmd="python -m pytest", rc=0, text="1 passed") for _ in range(tests)],
        receipts=[dict(input=100, cached=60, output=2, units=4920)],
    )


def outcome(ok, cost, submitted=True):
    return dict(accepted=ok, cost=cost, submitted=submitted)


class Fitting(unittest.TestCase):
    def setUp(self):
        self.rows = load(RECOVERY)

    def test_frozen_refit(self):
        for k in ("simple", "strict", "auto"):
            self.assertEqual(cli.program(k, RECOVERY), cli.program(k))
        self.assertEqual(select(self.rows)["admission"]["winner"], "review")

    def test_incomplete_or_inconsistent_pairs(self):
        rows = copy.deepcopy(self.rows)
        rows[0]["outcomes"].pop("repeat")
        with self.assertRaises(ValueError):
            fit(rows)
        with self.assertRaises(ValueError):
            fit(self.rows + [self.rows[0]])
        rows = copy.deepcopy(self.rows)
        rows[0]["outcomes"]["switch"] = outcome(True, 1, False)
        with self.assertRaises(ValueError):
            fit(rows)
        with self.assertRaises(ValueError):
            select(self.rows[:2])

    def test_features_ignore_hidden_labels(self):
        t = trace(tests=2)
        before = facts(t)
        t["task"].update(id="other", repo="unrelated", gold="secret")
        t["ok"] = True
        self.assertEqual(facts(t), before)
        self.assertEqual(before["repeats"], 1)
        self.assertEqual(before["uncached"], 40)
        self.assertEqual(before["tests"], 2)
        rows = copy.deepcopy(self.rows)
        rows[0]["observed"]["id"] = 5
        with self.assertRaises(ValueError):
            fit(rows)

    def test_new_data_can_change_winner(self):
        rows = copy.deepcopy(self.rows)
        for r in rows:
            for a in r["outcomes"]:
                r["outcomes"][a] = outcome(a == "switch", 1 if a == "switch" else 20)
        self.assertEqual(select(rows)["admission"]["winner"], "switch")
        for r in rows:
            for a in r["outcomes"]:
                r["outcomes"][a] = outcome(False, 10, False)
        self.assertEqual(select(rows)["admission"]["winner"], "stop")

    def test_never_exchange_a_known_success_or_increase_failed_deliveries(self):
        b = {"x": outcome(True, 30), "y": outcome(False, 30, False)}
        c = {"x": outcome(False, 5), "y": outcome(True, 5)}
        x = compare(b, c)
        self.assertFalse(x["eligible"])
        self.assertIn("lost_success", x["reasons"])
        self.assertIn("more_wrong_deliveries", x["reasons"])
        with self.assertRaises(ValueError):
            compare(b, {"x": c["x"]})

    def test_one_big_win_or_unpaid_setup_is_not_enough(self):
        b = {"x": outcome(True, 30), "y": outcome(True, 5)}
        c = {"x": outcome(True, 1), "y": outcome(True, 6)}
        self.assertGreater(compare(b, c)["net"], 0)
        self.assertFalse(compare(b, c)["eligible"])
        c["y"]["cost"] = 1
        self.assertTrue(compare(b, c)["eligible"])
        self.assertFalse(compare(b, c, setup=8)["eligible"])

    def test_choice_validates_policy_and_features(self):
        p = cli.program("simple")
        self.assertEqual(route(p, trace(tests=5)), "switch")
        self.assertEqual(route(p, trace(tests=4)), "review")
        p["medians"]["tests"] = 20
        with self.assertRaises(ValueError):
            choose(p, facts(trace()))

    def test_extra_recoveries_do_not_justify_higher_cost_than_review(self):
        rows = []
        for i in range(10):
            draft = i % 2 == 0
            r = dict(
                job=str(i),
                observed=facts(trace(draft=draft)),
                outcomes={"repeat": outcome(False, 100), "switch": outcome(not draft, 5)},
            )
            if draft:
                r["outcomes"]["review"] = outcome(True, 1)
            rows.append(r)
        chosen = select(rows)
        self.assertEqual(chosen["strategy"], "review")
        self.assertIn(
            "insufficient_savings", chosen["admission"]["against_fixed"]["simple"]["reasons"]
        )

    def test_learned_tree_can_win_the_out_of_fold_comparison(self):
        rows = []
        for i in range(10):
            signal = i % 2
            rows.append(
                dict(
                    job=str(i),
                    observed=facts(trace(tests=signal)),
                    outcomes={
                        "repeat": outcome(False, 100),
                        "switch": outcome(bool(signal), 5),
                        "review": outcome(not signal, 10 if signal else 1),
                    },
                )
            )
        chosen = select(rows)
        self.assertIn(chosen["strategy"], ("simple", "strict"))
        self.assertEqual(choose(chosen, rows[0]["observed"]), "review")
        self.assertEqual(choose(chosen, rows[1]["observed"]), "switch")


class Recovery(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.meter = Meter(0.5, root=Path(d.name))
        self.raw = pack({"pkg/a.py": b"a=1\n"})
        self.worker = Mock()
        self.reviewer = Mock()

    def apply(self, t, extra=300000, variant="auto"):
        return cli.recover(
            t,
            self.raw,
            cli.program(variant),
            self.meter,
            extra,
            self.worker,
            "run",
            review=self.reviewer,
        )

    def test_existing_delivery_empty_patch_and_technical_error(self):
        self.assertEqual(self.apply(trace(status="Submitted"))["selected"], "first")
        self.assertIsNone(self.apply(trace(draft=False))["selected"])
        self.assertIsNone(self.apply(trace(status="InfrastructureError"))["selected"])
        self.worker.assert_not_called()
        self.reviewer.assert_not_called()

    def test_no_headroom_or_unsettled_spend(self):
        self.assertEqual(self.apply(trace(), 0)["action"], "stop")
        self.meter = Meter(0.50, root=self.meter.root.parent)
        self.meter.account("pending", reserve=20)
        self.assertEqual(self.apply(trace())["action"], "stop")
        self.reviewer.assert_not_called()

    def test_extra_spending_is_part_of_total(self):
        self.meter.account("previous", reserve=49999990)
        self.meter.account("previous", paid=49999990)
        self.reviewer.side_effect = RuntimeError("Spend ceiling reached")
        self.assertIsNone(self.apply(trace())["selected"])
        self.assertEqual(self.meter.cap, 50000000)
        self.reviewer.assert_called_once()
        self.worker.assert_not_called()

    def test_review_is_bound_to_the_same_draft(self):
        t = trace()
        self.reviewer.return_value = dict(
            decision="submit", patch="other", trace=digest(t), bill={"units": 7}
        )
        self.assertEqual(self.apply(t)["error"], "ValueError")
        self.reviewer.return_value["patch"] = digest(t["changes"])
        self.assertEqual(self.apply(t)["selected"], "first")
        self.reviewer.return_value["decision"] = "decline"
        self.assertIsNone(self.apply(t)["selected"])
        self.worker.assert_not_called()

    def test_one_followup_exact_task(self):
        t = trace(tests=7)
        other = trace(status="Submitted")
        self.worker.return_value = other
        self.assertEqual(self.apply(t, variant="simple")["selected"], "second")
        self.worker.assert_called_once_with("switch")
        other["task"]["id"] = "wrong"
        self.assertIsNone(self.apply(t, variant="simple")["selected"])

    def test_invalid_model_reply_declines_and_keeps_charge(self):
        meter = Mock()
        meter.ask.return_value = ({"content": "not JSON"}, {"units": 900})
        r = inspect_draft(trace(), self.raw, meter, "abc")
        self.assertEqual(r["decision"], "decline")
        self.assertEqual(r["bill"]["units"], 900)
        self.assertEqual(r["reason"], "invalid_review")
        meter.ask.assert_called_once()

    def test_review_sends_no_id_hidden_test_or_gold_result(self):
        t = trace(tests=4)
        t.update(gold="SECRET_GOLD", accepted=True)
        t["task"].update(id="SECRET_ID", reference="SECRET_PATCH")
        text = review_messages(t, self.raw)[1]["content"]
        self.assertNotIn("SECRET", text)
        self.assertEqual(len(json.loads(text)["partial_checks"]), 2)
        t["task"]["task"] = "X" * 13000
        self.assertIsNone(review_messages(t, self.raw))

    def test_inspection_and_preview_are_offline(self):
        with (
            patch.object(cli, "committed", return_value=("head", {"a.py": b"1"})),
            patch.object(cli, "Meter") as meter,
        ):
            for args in (["--inspect"], ["--task", "fix an issue"]):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    cli.main(args)
                self.assertEqual(json.loads(buf.getvalue())["paid_requests"], 0)
            meter.assert_not_called()
