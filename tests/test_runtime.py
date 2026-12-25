"""Run the real Mini loop against a local two-response provider and an in-memory shell."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from encore_harness import adaptive, checked, library, recall, repro_runner, routing, runner
from encore_harness.engine import agent
from encore_harness.engine.cli import release
from encore_harness.engine.core import Meter, balance, digest, load
from encore_harness.engine.sandbox import pack
from encore_harness.policy import seed
from encore_harness.stop_release import FULL
from scripts import train
from scripts.selection import choose

TASK = dict(task="Fix the return value", base="v1")
TREE = pack({"app.py": b"answer = 1\n"})
CHANGE = {"app.py": "answer = 2\n"}


class ReplayShell:
    def __init__(self, packed):
        assert packed == TREE
        self.changed = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def run(self, command):
        if command != "edit":
            raise AssertionError(command)
        self.changed = True
        return dict(output="edited", returncode=0)

    def export(self, files):
        return CHANGE.copy() if self.changed else {}


class Replies:
    def __init__(self):
        self.requests = []

    def ask(self, scope, messages, tools, limit):
        self.requests.append(messages)
        response = [{"command": "edit"}, {"submit": True}][len(self.requests) - 1]
        return {"content": json.dumps(response)}, dict(
            units=100, input=12, cached=4, flat=28, output=4
        )


class Execution(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)

    def test_default_and_stream_keep_the_same_prompt_and_patch(self):
        default, online = Replies(), Replies()
        with patch.object(agent, "Box", ReplayShell):
            a = agent.run_task(TASK, TREE, release()["policy"], default, "a", self.out / "a")
        b = runner.execute(TASK, TREE, seed(), online, "b", self.out / "b", box=ReplayShell)
        self.assertEqual(default.requests[0], online.requests[0])
        self.assertEqual(a["status"], "Submitted")
        self.assertEqual(a["changes"], CHANGE)
        for field in ("status", "changes", "events", "receipts"):
            self.assertEqual(a[field], b[field])
        self.assertEqual(
            (self.out / "a/result.diff").read_bytes(), (self.out / "b/result.diff").read_bytes()
        )

    def test_ordinary_and_routed_recall_allow_empty_history(self):
        a = recall.solve(TASK, TREE, {}, Replies(), "a", self.out / "a", box=ReplayShell)
        b = routing.solve_routed(
            TASK, TREE, {}, {}, {}, Replies(), "b", self.out / "b", box=ReplayShell
        )
        self.assertEqual(a["changes"], b["changes"])
        self.assertEqual(b["changes"], CHANGE)
        self.assertEqual(a["experience"]["hits"], [])
        self.assertEqual(b["experience"]["components"], ["adaptive"])

    def test_notes_reach_model_but_do_not_pollute_raw_events(self):
        model = Replies()
        note = "\nRead the matching test first."
        source = Mock(log=[])

        def fetch(when, text, step):
            if when == "issue":
                return ""
            source.log.append({"step": step, "note": note})
            return note

        source.fetch.side_effect = fetch
        trace = recall.run_with_recall(
            TASK,
            TREE,
            {},
            model,
            "a",
            self.out,
            source,
            ["memory"],
            box=ReplayShell,
            budget=(26, 400000, 1900),
        )
        self.assertIn(note, model.requests[1][-1]["content"])
        self.assertEqual(trace["events"][0]["text"], "edited")
        self.assertEqual(load(self.out / "trace.json")["events"], trace["events"])

    def test_checked_worker_saves_the_selected_patch(self):
        t = checked.run(TASK, TREE, FULL, Replies(), "checked", self.out, box_factory=ReplayShell)
        self.assertEqual(t["status"], "Submitted")
        self.assertEqual(t["selection"]["patch"], digest(CHANGE))
        self.assertEqual(load(self.out / "choice.json")["prefix"], digest(t["receipts"]))

    def test_reproducer_stops_before_the_second_request(self):
        gate = Mock(ready=True, log={"source": "fixture"})
        gate.evaluate.return_value = {"signal": "reproduced_and_fixed"}
        with patch.object(repro_runner, "Reproduction", return_value=gate):
            t = repro_runner.run(
                TASK,
                TREE,
                {"name": "test_app.py", "source": "example"},
                Replies(),
                "repro",
                self.out,
                box_factory=ReplayShell,
            )
        self.assertEqual(t["status"], "StoppedForReview")
        self.assertEqual(t["selected"], CHANGE)
        self.assertEqual(t["selection"]["step"], 1)
        self.assertEqual(len(t["receipts"]), 1)


class Boundaries(unittest.TestCase):
    def test_shared_ledger_counts_only_latest_record_per_key(self):
        with tempfile.TemporaryDirectory() as folder:
            meter = Meter(0.01, root=Path(folder))
            self.assertEqual(balance(meter), (0, 0))
            meter.account("first", reserve=900)
            meter.account("other", reserve=400)
            meter.account("first", paid=700)
            self.assertEqual(balance(meter), (700, 400))

    def test_library_flags_cannot_bypass_preview_or_cap(self):
        cases = [
            ["--task", "try", "--live"],
            ["--adaptive", "--task", "try", "--live"],
            ["--inspect", "--live"],
            ["--adaptive", "--inspect", "--learn-cap", "nan"],
            ["--adaptive", "--task", "try", "--stream", " "],
        ]
        with patch.dict(os.environ, {}, clear=True), contextlib.redirect_stderr(io.StringIO()):
            for argv in cases:
                with self.subTest(argv=argv), self.assertRaises(SystemExit) as stopped:
                    adaptive.main(argv)
                self.assertEqual(stopped.exception.code, 2)
        for mode in (False, True):
            args = library.arguments(["--stream", "project", "--inspect"], adaptive=mode)
            self.assertEqual(args.stream, "project")

    def test_selection_preserves_correctness_then_minimizes_cost(self):
        baseline = dict(solved=5, cost=20)
        rejected = [dict(solved=4, cost=1), dict(solved=6, cost=21)]
        self.assertEqual(choose(baseline, rejected), baseline)
        candidates = [dict(solved=5, cost=3), dict(solved=6, cost=17), dict(solved=6, cost=10)]
        self.assertEqual(choose(baseline, candidates), candidates[-1])

    def test_training_refuses_unregistered_tasks_before_model_setup(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(train, "DATA", Path(tmp)):
            task = Path(tmp) / "tasks/extra/task.json"
            task.parent.mkdir(parents=True)
            task.write_text('{"split":"test"}')
            with self.assertRaisesRegex(RuntimeError, "development-only"):
                train.development_ids()
