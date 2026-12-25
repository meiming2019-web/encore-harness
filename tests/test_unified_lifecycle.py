"""Replay independent jobs through real arbitration, authoring, evidence and approval gates."""

import inspect
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from encore_harness import choice, control, craft, dispatch, evidence, routing, toolbox, unified
from encore_harness.engine import grading
from encore_harness.engine.core import Meter, digest, save
from encore_harness.engine.sandbox import unpack

ASSET = dict(
    name="inspect_alias",
    when="issue",
    match=["undefined symbol"],
    memory="An import alias may hide the original definition.",
    avoid="Skip this if there are no imports.",
    steps=["Find imports.", "Follow each alias."],
    tool=dict(
        source="def analyze(task, files):\n    return 'imports' if any('import ' in s for s in files.values()) else ''",
        examples=[
            dict(task="check", files={"a.py": "import math"}, expect="imports"),
            dict(task="empty", files={"b.py": "n = 1"}, expect=""),
        ],
    ),
)
VERSION = digest(ASSET)


def analyze(task, files):
    if task == "review":
        price = files["compare_cost"]
        return "compare" if price <= files["credit"] and price < files["forecast"] else "wait"
    if task == "offer" and files["remaining"] and files["price"]["memory"] < files["benefit"]:
        return "memory"
    return "skip"


ROUTER = inspect.getsource(analyze)


def sandbox(*args, data, timeout):
    """Answer only the two known fixture programs. Never execute generated source."""
    spec = json.loads(data)
    if spec["source"] == ROUTER:
        rows = [analyze(case["task"], case["files"]) for case in spec["cases"]]
    elif spec["source"] == ASSET["tool"]["source"]:
        rows = [
            "imports" if any("import " in s for s in case["files"].values()) else ""
            for case in spec["cases"]
        ]
    else:
        raise AssertionError("Unexpected generated program")
    return SimpleNamespace(returncode=0, stdout="\n".join(map(json.dumps, rows)).encode())


class CheckBox:
    def __init__(self, packed):
        self.files = unpack(packed)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def py(self, script, config, timeout):
        passed = self.files["lib.py"] == b"x = 1\n"
        cases = {"requested": "pass" if passed else "failed", "regression": "pass"}
        result = dict(rc=int(not passed), errors=[], cases=cases)
        return SimpleNamespace(returncode=0, stdout=b"VERDICT " + json.dumps(result).encode())


class OfflineMeter(Meter):
    def receipt(self, scope, contents, units):
        key = digest([scope, contents])
        self.account(key, reserve=units)
        self.account(key, paid=units)
        save(
            self.root / "receipts" / key[:2] / (key + ".json"),
            dict(body=dict(messages=[dict(role="user", content=contents)])),
        )
        return dict(
            key=key, units=units, flat=units // 100, input=units // 100 - 80, cached=0, output=20
        )

    def ask(self, scope, messages, tools=None, limit=1300):
        system = messages[0]["content"]
        if system == craft.PROMPT:
            answer = ASSET
        elif system == dispatch.AUTHOR:
            answer = dict(rationale="Offer the least expensive useful hint.", source=ROUTER)
        elif system == evidence.SYSTEM:
            answer = dict(test="")
        else:
            raise AssertionError("Unexpected model request: " + scope)
        return dict(content=json.dumps(answer)), self.receipt(scope, messages[-1]["content"], 20000)


class UnifiedLifecycle(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state = control.initial()
        self.enterContext(patch.object(grading, "Box", CheckBox))
        self.enterContext(patch.object(toolbox, "docker", sandbox))
        self.worker = self.enterContext(patch.object(unified, "work", side_effect=self.work))

    def work(self, label, policy, actions, *, meta, packed, library, meter, scope, **kwargs):
        entries = {k: library["entries"][k] for k in actions}
        routes = {k: e["route"] for k, e in entries.items()}
        recall = routing.Routed(meta, packed, entries, routes, actions, 26)
        note = recall.fetch("issue", meta["task"], 0)
        if self.omit_hint:
            note = ""
        fee = 100000 if note else 2000000
        bad = note and "regression" in meta["task"]
        bills = [
            meter.receipt(scope + "/" + label + "/check", meta["task"] + note, fee),
            meter.receipt(scope + "/" + label + "/edit", "edit", 100000),
            meter.receipt(scope + "/" + label + "/submit", "submit", 100000),
        ]
        return dict(
            policy=policy,
            task=meta,
            scope=scope + "/" + label,
            status="Submitted",
            notes=[],
            changes={"lib.py": "x = 2\n" if bad else "x = 1\n"},
            events=[
                dict(cmd="python -m pytest", rc=1, text="failed: undefined symbol"),
                dict(cmd="edit", rc=0, text="edited"),
            ],
            receipts=bills,
            experience=dict(hits=recall.log, offers=sorted(entries), components=["adaptive"]),
            budget=[26, 400000, 1900],
        )

    def job(self, label, *, tests=True, green=False, omit_hint=False):
        self.omit_hint = omit_hint
        files = {"lib.py": b"import math\nx = 0\n"}
        if green:
            files["lib.py"] = b"x = 1\n"
        task = "Fix undefined symbol in " + label
        if tests:
            files["tests/test_lib.py"] = (
                b"from lib import x\ndef test_value(): assert x == 1\n"
                b"def test_control(): assert isinstance(x, int)\n"
            )
            task += " in tests/test_lib.py"
        meta = dict(task=task, base="rev-" + label, source="local", id=digest(task))
        out = self.root / label
        meter = OfflineMeter(0.50, root=out)
        self.worker.reset_mock()
        self.state, event, trace = unified.run_job(self.state, meta, files, meter, label, out)
        choice.validate(self.state["library"])
        self.assertEqual(self.worker.call_args_list[0].args[0], "main")
        return event, trace

    def entry(self):
        return self.state["library"]["entries"][VERSION]

    def train_router(self):
        first, _ = self.job("parser", tests=False)
        self.assertEqual(first["branch"], "observe")
        self.assertFalse(self.state["library"]["entries"])
        second, _ = self.job("formatter", tests=False)
        self.assertEqual(second["branch"], "experience")
        self.assertEqual(second["schedule"]["reason"], "funded_history")
        self.assertEqual(len(set(self.entry()["origins"])), 2)
        self.assertFalse(choice.allowed(self.entry()))

        for label in ("encoder", "decoder"):
            event, trace = self.job(label)
            self.assertEqual(event["branch"], "experience")
            self.assertFalse(trace["experience"]["hits"])
        program = self.entry()["route"]["program"]
        self.assertEqual(program["source"], ROUTER)
        self.assertFalse(set(program["origins"]) & set(self.entry()["origins"]))
        self.assertFalse(choice.allowed(self.entry()))

    def test_no_approval_without_a_failing_baseline_and_actual_hint_delivery(self):
        self.train_router()
        green, _ = self.job("green", green=True)
        self.assertEqual(green["decision"], "no_red_test")
        self.assertEqual(self.worker.call_count, 1)
        missing, _ = self.job("missing", omit_hint=True)
        self.assertEqual(missing["decision"], "undelivered")
        self.assertEqual(self.worker.call_count, 2)
        self.assertFalse(self.entry()["pairs"])
        self.assertFalse(choice.allowed(self.entry()))

    def test_generation_independent_comparisons_reuse_and_withdrawal(self):
        self.train_router()
        for index, label in enumerate(("reader", "writer"), 1):
            event, trace = self.job(label)
            self.assertEqual(event["branch"], "experience")
            self.assertEqual(event["decision"], "promote" if index == 2 else "wait")
            self.assertFalse(trace["experience"]["hits"])
            self.assertEqual(self.worker.call_count, 2)
            self.assertEqual(len(self.entry()["pairs"]), index)
            self.assertEqual(choice.allowed(self.entry()), {"memory"} if index == 2 else set())
        for pair in self.entry()["pairs"]:
            self.assertTrue(pair["old"] and pair["new"])
            self.assertEqual(pair["saved"], 1900000)

        event, reused = self.job("renderer")
        self.assertEqual(event["decision"], "reuse")
        self.assertEqual(reused["experience"]["hits"][0]["choice"], "memory")
        self.assertEqual(self.worker.call_count, 1)
        event, failed = self.job("regression")
        self.assertEqual(event["decision"], "rollback")
        self.assertEqual(failed["changes"], {"lib.py": "x = 2\n"})
        self.assertFalse(choice.allowed(self.entry()))
        self.assertNotIn("memory", choice.allowed(self.entry(), candidates=True))
        _, withdrawn = self.job("validator")
        self.assertFalse(withdrawn["experience"]["hits"])
