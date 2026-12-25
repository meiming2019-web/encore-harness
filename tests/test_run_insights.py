"""Exercise the completed-run summary without an API key, paid calls or a checkout."""

import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from encore_harness import control, run_insights, unified, web
from encore_harness.engine.core import Meter, digest


def bill(key):
    return dict(key=digest(key), reply=digest("private response"), input=90, cached=70, output=10)


def trace():
    notes = [
        dict(adapt="context", decision="compact", call=1),
        dict(
            adapt="context",
            decision="append",
            call=2,
            candidate_tokens=44,
            refill_units=900,
            saving_units=800,
        ),
        dict(adapt="context", decision="pressure", call=3),
    ]
    return dict(
        status="Submitted",
        changes={"src/module.py": "PRIVATE code"},
        receipts=[bill("A"), bill("B")],
        notes=notes,
        telemetry=dict(first_edit_call=1, last_edit_call=2),
        events=[
            dict(cmd="cat PRIVATE", rc=0, text="PRIVATE"),
            dict(cmd="cat PRIVATE", rc=0, text="PRIVATE"),
            dict(cmd="cat PRIVATE", rc=1, text="PRIVATE"),
            dict(cmd="python -m pytest", rc=0, text="PRIVATE"),
            dict(cmd="python -m pytest", rc=0, text="PRIVATE"),
        ],
    )


class RunInsights(unittest.TestCase):
    def setUp(self):
        self.before = control.initial()
        self.after = dict(
            self.before,
            seen=["PRIVATE task"],
            navigation={"PRIVATE scope": {"PRIVATE fingerprint": {}}},
            trials=[{"source_task": "PRIVATE"}],
            library={"entries": {"PRIVATE version": {"asset": {"memory": "PRIVATE"}}}},
        )
        self.event = dict(
            branch="policy",
            decision="propose",
            main_paid=0,
            learning_committed=True,
            version=digest("current"),
            learning={"next_version": digest("next")},
            routing={"reason": "wait", "cues": ["PRIVATE"]},
            shadow={"trace": "PRIVATE"},
        )
        self.usage = run_insights.Usage()
        for key in ("A", "B", "B", "C"):
            self.usage.record(bill(key))

    def report(self):
        return run_insights.report(self.before, self.after, self.event, trace(), self.usage)

    def test_counters_are_restricted_to_reached_calls_and_committed_state(self):
        report = self.report()
        self.assertEqual(run_insights.public(report), report)
        self.assertEqual(report["before"]["history"], 0)
        self.assertEqual(
            report["after"], dict(history=1, navigation=1, approved=0, experiences=1, policies=1)
        )
        self.assertTrue(report["compared"])
        self.assertEqual(report["policy"], digest("current")[:12])
        self.assertEqual(report["next_policy"], digest("next")[:12])
        self.assertEqual(report["policy_reason"], "wait")
        self.assertEqual(report["first_edit_call"], 1)
        self.assertEqual(report["last_edit_call"], 2)
        for field in run_insights.ACTIVITY:
            self.assertEqual(report[field], 1)
        self.assertNotIn("PRIVATE", json.dumps(report))
        self.event["learning_committed"] = False
        interrupted = self.report()
        self.assertEqual(interrupted["before"], interrupted["after"])
        self.assertIsNone(interrupted["next_policy"])

    def test_unavailable_usage_is_not_reported_as_zero(self):
        self.assertIsNone(run_insights.Usage().totals())
        self.assertEqual(
            self.report()["usage"], dict(calls=3, input=270, output=30, cached=210, uncached=60)
        )
        self.usage.record(dict(bill("D"), cached=999))
        self.assertIsNone(self.report()["usage"])

    def test_live_metrics_exclude_unanswered_calls_and_reject_incomplete_measurements(self):
        run = trace()
        run["policy"] = {"context": "economic"}
        self.assertIsNone(self.report()["context"])
        self.assertIsNone(self.report()["memory"])
        for note in run["notes"]:
            note.update(raw_bytes=1100, sent_bytes=900, folded=2)
        run["notes"][1]["references"] = [{"tool": 2, "sources": [1]}]
        run["navigation"] = {"initial": dict(eligible_votes=0, candidates=0)}

        def summary():
            return run_insights.report(self.before, self.after, self.event, run, self.usage)

        row = summary()
        self.assertEqual(
            row["context"],
            dict(
                calls=2,
                raw_bytes=2200,
                sent_bytes=1800,
                folds=1,
                cache_kept=1,
                folded_outputs=2,
                reference_calls=1,
            ),
        )
        self.assertEqual(row["memory"]["eligible_votes"], 0)
        self.assertIsNone(row["memory"]["first_changed"])
        row["context"]["raw_body"] = "PRIVATE"
        row["memory"]["path"] = "PRIVATE"
        self.assertNotIn("PRIVATE", json.dumps(run_insights.public(row)))
        row["context"]["sent_bytes"] = True
        row["memory"]["first_changed"] = True
        self.assertIsNone(run_insights.public(row)["context"])
        self.assertIsNone(run_insights.public(row)["memory"])
        run["policy"]["context"] = "append"
        self.assertEqual(summary()["cache_kept"], 0)
        del run["notes"][0]["sent_bytes"]
        self.assertIsNone(summary()["context"])
        run["notes"].pop(0)
        self.assertIsNone(summary()["context"])

    def test_execution_signals_keep_only_measured_counts_across_runs(self):
        row = self.report()
        counts = row["signals"]
        self.assertEqual(counts["pytest_commands"], 2)
        self.assertIsNone(counts["progress_chars"])
        counts.update(secret="PRIVATE", progress_chars=11)
        clean = run_insights.public(row)
        self.assertNotIn("PRIVATE", json.dumps(clean))
        combined = run_insights.series([dict(insights=clean)] * 2)
        self.assertEqual(combined["signals"]["progress_chars"], 22)
        self.assertEqual(combined["signals"]["pytest_commands"], 4)
        counts["repeated_passes"] = 2
        self.assertIsNone(run_insights.public(row)["signals"])
        counts["repeated_passes"] = 1
        counts["progress_chars"] = "PRIVATE"
        self.assertIsNone(run_insights.public(row)["signals"]["progress_chars"])
        partial = run_insights.series(
            [dict(insights=clean), dict(insights=run_insights.public(row))]
        )
        self.assertIsNone(partial["signals"]["progress_chars"])

    def test_http_boundary_drops_injected_fields_and_invalid_metadata(self):
        record = self.report()
        record.update(
            policy="PRIVATE", policy_reason=["PRIVATE"], first_edit_call=0, secret="PRIVATE"
        )
        for key in ("usage", "before", "after"):
            record[key]["PRIVATE"] = "PRIVATE"
        result = run_insights.public(record)
        self.assertNotIn("PRIVATE", json.dumps(result))
        self.assertIsNone(result["first_edit_call"])
        self.assertIsNone(result["last_edit_call"])
        self.assertIsNone(run_insights.public(dict(record, changed_files=True)))
        self.assertIsNone(run_insights.public(dict(record, before={})))
        self.assertIsNone(run_insights.public(None))
        record["usage"]["uncached"] += 1
        self.assertIsNone(run_insights.public(record)["usage"])

    def test_series_uses_endpoints_and_does_not_sum_history_or_partial_usage(self):
        a = self.report()
        b = dict(a, before=a["after"], after=dict(a["after"], history=2))
        parts = [dict(insights=a), dict(insights=b)]
        merged = run_insights.series(parts)
        self.assertEqual(merged["before"]["history"], 0)
        self.assertEqual(merged["after"]["history"], 2)
        self.assertEqual(merged["usage"]["calls"], 6)
        self.assertEqual(merged["folds"], 2)
        self.assertIsNone(merged["first_edit_call"])
        b["usage"] = None
        self.assertIsNone(run_insights.series(parts)["usage"])
        self.assertIsNone(run_insights.series([{}]))

    def test_monitor_reads_verified_job_usage_through_the_unified_entry(self):
        def execute(state, meta, files, meter, scope, out):
            for action in ("A", "B", "B", "C"):
                with patch.object(Meter, "ask", return_value=({}, bill(action))):
                    meter.ask(scope + ("/review" if action == "C" else "/main"), [])
            return self.after, self.event, trace()

        with (
            TemporaryDirectory() as tmp,
            patch.dict(os.environ, {"DEEPSEEK_API_KEY": "offline-test"}),
            patch.object(unified, "ROOT", Path(tmp)),
            patch.object(unified, "committed", return_value=("revision", {})),
            patch.object(unified, "run_job", side_effect=execute),
            patch("http.client.HTTPSConnection", side_effect=AssertionError("offline")),
        ):
            monitor = web.Monitor()
            job = web.Job("Fix the parser", 0.5)
            result = monitor._run_part(job, Path(tmp), None, 1, 0, 0)
            self.assertEqual(result["insights"], self.report())
            self.assertIsNone(result["accepted_by_independent_tests"])
            self.assertEqual(result["decision"], "propose")
            self.assertNotIn("PRIVATE", json.dumps(result["insights"]))

    def test_new_assets_are_explicitly_allowed(self):
        for name in ("insights.css", "insights.js", "evaluation.json"):
            self.assertEqual(web.ASSETS["/" + name][0], name)
