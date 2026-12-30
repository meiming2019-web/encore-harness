"""Exercise the linked store demo with local state, scripted repairs and no provider."""

import json
import os
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from encore_harness import activity, series, unified, web
from encore_harness.engine.core import digest, load, save

REQUEST = dict(example="series", cap=0.18, live=True)


class StoreSeries(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"DEEPSEEK_API_KEY": "offline"}))
        self.enterContext(patch("http.client.HTTPSConnection", side_effect=AssertionError))
        with patch.object(
            web.repository,
            "inspect_repo",
            return_value=dict(name="checkout", branch="main", commit="a" * 40, python_files=1),
        ):
            self.monitor = web.Monitor(Path("/private/checkout"))
        self.enterContext(patch.object(unified, "ROOT", self.root))
        self.enterContext(patch.object(unified, "committed", return_value=("head", series.FILES)))
        self.workspace = self.enterContext(
            patch.object(web.demo, "repository", side_effect=self.repository)
        )
        self.worker = self.enterContext(patch.object(unified, "work", side_effect=self.work))
        self.enterContext(
            patch.object(unified, "schedule", return_value=("observe", {"reason": "no_cues"}))
        )
        self.enterContext(
            patch.object(
                unified.navigation_feedback, "verified", return_value="reproduced_and_fixed"
            )
        )
        self.verify = self.enterContext(
            patch.object(
                web.demo, "verify", return_value=dict(passed=True, summary="2 of 2", patch="diff")
            )
        )
        self.receipt_mode = "valid"

    def repository(self, files):
        self.assertEqual(files, series.FILES)
        return nullcontext(self.root / f"store-{self.workspace.call_count}")

    def work(self, label, policy, actions, *, meta, navigator, meter, scope, out, **kwargs):
        """Keep the real routing, ranking, per-repository history and audit writer."""
        part = [case.task for case in series.CASES].index(meta["task"])
        name, old, new = [
            ("delivery.py", "threshold=51", "threshold=50"),
            ("rewards.py", "dollars_per_point=5", "dollars_per_point=10"),
            ("refunds.py", "fee=4", "fee=3"),
        ][part]
        prompt = navigator.start()
        if self.receipt_mode == "not_sent":
            prompt = meta["task"]
        scope += "/" + label
        body = {"messages": [dict(role="user", content=prompt)]}
        key = digest([scope, body])
        reply = {"id": "offline"}
        fee = (part + 1) * 10000
        bill = dict(key=key, reply=digest(reply), units=fee, input=10, output=part + 1)
        meter.account(key, reserve=fee)
        meter.account(key, paid=fee)
        activity.receipt(meter, bill)
        if self.receipt_mode != "missing":
            save(
                meter.root / "receipts" / key[:2] / (key + ".json"),
                dict(scope=scope, body=body, reply=reply),
            )
        trace = dict(
            scope=scope,
            task=meta,
            policy=policy,
            status="Submitted",
            changes={name: series.FILES[name].decode().replace(old, new)},
            experience={"hits": []},
            events=[],
            receipts=[bill],
            navigation=dict(actions=navigator.log, weights=navigator.rules),
        )
        save(out / label / "trace.json", trace)
        return trace

    def submit(self):
        code, job = self.monitor.submit(REQUEST)
        self.assertEqual(code, 202)
        with self.monitor.lock:
            self.assertTrue(
                self.monitor.lock.wait_for(lambda: self.monitor.job.finished is not None, timeout=5)
            )
        code, page = self.monitor.events(job["job"], 0)
        self.assertEqual(code, 200)
        self.assertFalse(page["running"])
        return page

    def test_fixed_price_and_explicit_consent(self):
        info = self.monitor.status()["series"]
        self.assertEqual(info["cap"], 0.18)
        self.assertEqual(info["titles"], [case.title for case in series.CASES])
        for data in (
            {"example": "series", "cap": 0.18},
            dict(REQUEST, live=False),
            dict(REQUEST, live=1),
            dict(REQUEST, cap=web.EXAMPLE_CAP),
            dict(REQUEST, cap=0.06),
            dict(REQUEST, task="Other request"),
            dict(REQUEST, repo="/somewhere"),
        ):
            self.assertEqual(self.monitor.submit(data)[0], 400)
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(self.monitor.submit(REQUEST)[0], 409)
        self.workspace.assert_not_called()
        self.worker.assert_not_called()

    def test_shared_history_reorders_the_third_request_and_resets_between_series(self):
        streams = set()
        for _ in range(2):
            page = self.submit()
            self.assertIsNone(page["error"])
            self.assertTrue(page["series"])
            self.assertIsNone(page["repository"])
            self.assertEqual(page["parts"], 3)
            self.assertEqual(page["cap"], 0.18)
            reports = page["result"]["reports"]
            self.assertTrue(page["result"]["accepted_by_independent_tests"])
            self.assertEqual([r["history"] for r in reports], [0, 1, 2])
            roots = {Path(r["audit"]).parents[2] for r in reports}
            self.assertEqual(len(roots), 1)
            self.assertTrue(roots.isdisjoint(streams))
            streams.update(roots)
            self.assertEqual(page["result"]["paid_cny"], 0.0006)
            first = [e["task_text"] for e in page["events"] if "task_text" in e]
            self.assertEqual(first, [case.task for case in series.CASES])
            final = [e for e in page["events"] if e["kind"] == "finished"]
            self.assertEqual([e["part"] for e in final], [1, 2, 3])
            self.assertEqual([e["tokens"] for e in final], [11, 23, 36])
            self.assertEqual([e["paid_cny"] for e in final], [0.0001, 0.0003, 0.0006])
            one, two, three = [e["ranking"] for e in final]
            self.assertEqual(one["after"], {})
            self.assertEqual(two["after"], {"test_peer": 0.5})
            self.assertEqual(three["before"], two["after"])
            self.assertEqual(three["base"], "pricing.py")
            self.assertEqual(three["selected"], "refunds.py")
            self.assertTrue(three["delivered"])
            self.assertEqual(one["version"], three["version"])
            for call, case in zip(self.verify.call_args_list[-3:], series.CASES, strict=True):
                self.assertEqual(call.kwargs["test"], case.test)
                self.assertEqual(call.kwargs["task"], case.task)
                self.assertNotEqual(call.args[0], self.monitor.repo)
        self.assertEqual(self.workspace.call_count, 2)
        self.assertEqual(self.worker.call_count, 6)
        for call in self.worker.call_args_list:
            self.assertEqual(call.kwargs["meter"].cap, 6_000_000)

    def test_committed_ranking_is_not_proof_the_model_received_the_excerpt(self):
        self.receipt_mode = "not_sent"
        page = self.submit()
        self.assertIsNone(page["error"])
        rank = page["events"][-1]["ranking"]
        self.assertNotEqual(rank["base"], rank["selected"])
        self.assertFalse(rank["delivered"])
        report = page["result"]["reports"][-1]
        folder = Path(report["audit"]).parent
        snapshot = load(folder / "state-after.json")
        save(folder / "state-after.json", dict(snapshot, chain="different audit"))
        with self.assertRaises(ValueError):
            series.evidence(series.CASES[-1], report)
        with self.assertRaises(ValueError):
            series.evidence(series.CASES[0], report)

    def test_missing_receipts_show_uncertainty_without_resubmitting(self):
        self.receipt_mode = "missing"
        page = self.submit()
        self.assertIsNone(page["error"])
        self.assertEqual(self.worker.call_count, 3)
        self.assertTrue(page["result"]["accepted_by_independent_tests"])
        for event in page["events"]:
            self.assertNotIn("ranking", event)
            if event["kind"] == "finished":
                self.assertIn(["File ranking", "Evidence unavailable"], event["output"]["facts"])

    def test_interruption_or_unsettled_charge_stops_before_the_next_request(self):
        for stop in ({"decision": "interrupted"}, {"reserved_cny": 0.005}, {"status": "error"}):
            replies = [dict(paid_cny=0.01), dict(paid_cny=0.02, **stop)]

            def run(args, replies=replies, *, bundled):
                self.assertTrue(bundled)
                print(json.dumps(replies.pop(0)))

            with self.subTest(stop=stop), patch.object(unified, "main", side_effect=run) as cli:
                page = self.submit()
                self.assertTrue(page["error"])
                self.assertEqual(cli.call_count, 2)
                self.assertEqual(page["result"]["paid_cny"], 0.03)
                self.assertEqual(page["result"]["reserved_cny"], stop.get("reserved_cny", 0))
                self.assertFalse(page["result"]["accepted_by_independent_tests"])
