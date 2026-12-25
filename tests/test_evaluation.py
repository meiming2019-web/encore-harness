"""Offline contract checks for the paired evaluator and bundled study."""

import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr
from decimal import Decimal
from pathlib import Path

from encore_harness.evaluation import evaluate, historical, main


def attempt(key, arm, passed, cny, **extra):
    return (
        dict(
            key=key,
            repo="sample/project",
            title="Fix a parser",
            arm=arm,
            draw=1,
            worker_cny=cny,
            calls=2,
            input=200,
            cached=100,
            output=14,
            status="Submitted",
            result="pass" if passed else "failed",
            replicated=passed,
        )
        | extra
    )


def pair(key="A", *, draw=1, before=True, after=True):
    return [
        attempt(key, "incumbent", before, "0.01000001", draw=draw),
        attempt(key, "learned", after, "0.01", draw=draw),
    ]


class PairedEvaluation(unittest.TestCase):
    def test_failed_attempts_and_setup_count(self):
        runs = pair() + pair("B", before=False, after=False)
        runs[-1].update(status="LimitsExceeded", result="no_submission", worker_cny="0.08")
        report = evaluate(reversed(runs), setup_cny="0.005")
        self.assertEqual(report["before"]["ok"], 1)
        self.assertEqual(report["after"]["per_ok"], 0.095)
        self.assertEqual(report["after"]["input"], 400)
        self.assertEqual(report["after"]["hit_rate"], 0.5)
        self.assertEqual(report["reasons"], ["cost"])
        self.assertEqual(report["decision"], "rejected")

    def test_exact_price_and_synthesis_counted_once(self):
        records = pair() + pair(draw=2)
        candidate = evaluate(records, setup_cny="0.00000001")
        self.assertEqual((candidate["tasks"], candidate["pairs"], candidate["draws"]), (1, 2, 2))
        self.assertEqual(candidate["decision"], "eligible")
        self.assertEqual(evaluate(records, setup_cny="0.00000002")["decision"], "rejected")

    def test_cost_cannot_compensate_for_fewer_solutions(self):
        records = pair() + pair("B", after=False)
        for record in records:
            if record["arm"] == "learned":
                record["worker_cny"] = "0.001"
        result = evaluate(records)
        self.assertEqual(result["reasons"], ["quality"])
        self.assertEqual(result["decision"], "rejected")
        self.assertEqual(result["losses"], 1)
        self.assertEqual(result["delta_pp"], -50)

    def test_opposing_outcomes_are_not_hidden(self):
        result = evaluate(pair(before=False) + pair("B", after=False))
        self.assertEqual((result["wins"], result["losses"], result["delta_pp"]), (1, 1, 0))

    def test_absent_baseline_is_inconclusive(self):
        for after in (False, True):
            result = evaluate(pair(before=False, after=after))
            self.assertIsNone(result["before"]["per_ok"])
            self.assertIsNone(result["change_pct"])
            self.assertEqual(result["decision"], "inconclusive")
        self.assertEqual(evaluate(pair(after=False))["decision"], "rejected")

    def test_incomplete_or_duplicate_panel(self):
        for records in (
            [],
            pair()[:1],
            pair() * 2,
            pair(draw=2),
            pair() + pair("B") + pair(draw=2),
            [dict(r, trace="reused") for r in pair()],
        ):
            with self.subTest(records=records), self.assertRaises(ValueError):
                evaluate(records)

    def test_grade_and_accounting_consistency(self):
        for bad in (
            dict(ok=0),
            dict(replicated=False),
            dict(cached=250),
            dict(uncached=10),
            dict(result="infrastructure"),
            dict(status="LimitsExceeded"),
            dict(status="PaymentRequired"),
            dict(worker_cny="-1"),
            dict(worker_cny="NaN"),
            dict(worker_cny="0.000000001"),
            dict(calls="1.5"),
            dict(repo="new/repo"),
            dict(title="a different title"),
            dict(arm="unknown"),
            dict(red=0),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                a, b = pair()
                evaluate([a, b | bad])

    def test_cli_reads_graded_rows_and_does_not_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "pairs.csv"
            target = Path(tmp) / "result.json"
            data = pair()
            with source.open("w", newline="", encoding="utf8") as fp:
                writer = csv.DictWriter(fp, fieldnames=list(data[0]))
                writer.writeheader()
                writer.writerows(data)
            args = ["--csv", str(source), "--output", str(target)]
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main(args)
            args += ["--setup-cny", "0.01"]
            main(args)
            self.assertEqual(json.loads(target.read_bytes()), evaluate(data, setup_cny="0.01"))
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main(args)


class ArchiveChecks(unittest.TestCase):
    def test_public_records_recompute_and_reconcile_without_double_counting(self):
        report = historical()
        self.assertEqual((report["tasks"], report["repositories"], report["runs"]), (52, 14, 188))
        self.assertEqual((report["requests"], report["rechecked"]), (3794, 46))
        unique = {}
        for data in report["comparisons"]:
            rows = []
            for pairing in data["rows"]:
                self.assertEqual(
                    set(pairing), {"key", "title", "repo", "kind", "draw", "before", "after"}
                )
                for side in ("before", "after"):
                    row = pairing[side]
                    self.assertEqual(set(row), {"calls", "ok", "cached", "input", "output", "cny"})
                    arm = "incumbent" if side == "before" else data["id"]
                    key = (pairing["key"], pairing["draw"], arm)
                    self.assertEqual(unique.setdefault(key, row), row)
                    rows.append(
                        dict(
                            key=key[0],
                            draw=key[1],
                            repo=pairing["repo"],
                            title=pairing["title"],
                            kind=pairing["kind"],
                            arm=arm,
                            worker_cny=row["cny"],
                            status="Submitted",
                            result="pass" if row["ok"] else "failed",
                            replicated=row["ok"],
                            **row,
                        )
                    )
            self.assertEqual(
                data, evaluate(rows, setup_cny=data["after"]["setup_cny"], candidate=data["id"])
            )
        self.assertEqual(len(unique), report["runs"])
        self.assertEqual(sum(r["calls"] for r in unique.values()) + 4, report["requests"])
        self.assertEqual(sum(r["ok"] for r in unique.values()), report["rechecked"])
        fee = sum(Decimal(str(r["cny"])) for r in unique.values())
        setup = sum(Decimal(str(c["after"]["setup_cny"])) for c in report["comparisons"])
        self.assertEqual(fee + setup, Decimal("3.52601884"))
        self.assertEqual(fee + setup, Decimal(str(report["cny"])))

    def test_archived_comparisons_are_not_promoted(self):
        first, followup, control = historical()["comparisons"]
        for row, expected in zip(
            (first, followup, control),
            (("first", 56, 19, 12), ("followup", 24, 4, 4), ("compact", 28, 9, 7)),
            strict=True,
        ):
            self.assertEqual(
                (row["id"], row["pairs"], row["before"]["ok"], row["after"]["ok"]), expected
            )
            self.assertEqual(row["decision"], "rejected")
        self.assertEqual((first["wins"], first["losses"]), (1, 8))
        self.assertEqual((followup["wins"], followup["losses"]), (0, 0))
