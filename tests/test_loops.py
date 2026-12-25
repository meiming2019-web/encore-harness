"""No API, network, or real shell commands. Includes the pinned Mini agent loop."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from encore_harness import cli, loops, runner
from encore_harness.engine.core import load
from encore_harness.engine.sandbox import pack
from encore_harness.policy import seed


def job(n, status, *, observe=False):
    return dict(
        status=status,
        changes={},
        notes=[],
        events=[dict(cmd="cat a.py", rc=0, text="body")] * n,
        receipts=[dict(input=2, output=1, cached=0, units=600)] * (n + int(status == "Submitted")),
        loop_guard=dict(observe=observe, hit=dict(call=n, observed_only=observe)),
    )


class TestRepeats(unittest.TestCase):
    def test_learn_raise_and_withdraw(self):
        history = {}
        for index, (n, status, cut) in enumerate(
            [
                (2, "Submitted", None),
                (17, "LimitsExceeded", None),
                (5, "LimitsExceeded", 10),
                (8, "Budget", 5),
                (4, "Submitted", 6),
                (5, "Submitted", None),
            ]
        ):
            history[str(index)] = loops.example(job(n, status))
            self.assertEqual(loops.fit(history)["cut"], cut)
        with self.assertRaises(ValueError):
            loops.fit({"bad": dict(recovered=0, exhausted=-2)})

    def test_incomplete_and_duplicate_jobs_never_supply_extra_support(self):
        snapshot = loops.policy({})
        state = {}
        for status in [loops.EXIT, "APIError", "Interrupted"]:
            self.assertEqual(loops.learn(state, "retry", job(6, status)), snapshot)
        invalid = job(9, "Submitted")
        invalid["receipts"].pop()
        self.assertIsNone(loops.example(invalid))
        self.assertTrue(loops.observing(state, evolving=True, requested=False))
        self.assertFalse(loops.observing(state, evolving=False, requested=False))
        self.assertTrue(loops.observing(state, evolving=False, requested=True))
        self.assertIsNone(loops.learn(state, "retry", job(6, "Submitted", observe=True))["cut"])
        self.assertNotIn("loop_audit_due", state)
        loops.learn(state, "retry", job(8, "Budget"))
        self.assertEqual(state["loop_examples"], {"retry": dict(recovered=6, exhausted=0)})

    def test_no_intervention_on_ambiguous_or_writing_commands(self):
        for cmd in [
            "sed -i s/a/b/g a",
            "sed -n '1w logs' a",
            "cat a & python b",
            "ls && true",
            "catx a",
            "ls >a",
            "grep foo | sort -o f",
            "python x",
            "cat $(edit)",
            "cd /job && echo x",
            "tail a; ls",
        ]:
            self.assertFalse(loops.probe(cmd), cmd)
        for cmd in ["cat a.py", "cd /job && sed -n '3,9p' a.py | cat -n", "grep foo a.py"]:
            self.assertTrue(loops.probe(cmd), cmd)
        for changed, rc in [(False, 1), (True, 0), (None, 0)]:
            w = loops.Watch(loops.policy({}))
            self.assertFalse(any(w.see(i, "cat a", rc, "x", changed=changed) for i in range(1, 12)))
            self.assertIsNone(w.hit)

    def test_intervening_call_command_or_output_breaks_streak(self):
        for perturb in ["call", "cmd", "text", "rc"]:
            w = loops.Watch(loops.policy({}))
            cut = w.policy["cut"]
            for i in range(1, cut + 1):
                values = dict(call=i, cmd="cat a", rc=0, text="old")
                if i == cut:
                    values[perturb] = dict(call=i + 1, cmd="cat b", rc=2, text="new")[perturb]
                self.assertFalse(w.see(**values, changed=False))
            self.assertEqual(w.streak, 1)

    def test_real_mini_stops_before_next_request_and_can_observe_instead(self):
        class ReadOnly:
            def __init__(self, packed):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def run(self, cmd):
                assert cmd == "cat a.py"
                return dict(returncode=0, output="x=1")

            def export(self, files):
                return {}

        guard = loops.policy({})
        n = guard["cut"]
        for observe in (True, False):
            meter = Mock()
            receipt = dict(input=5, cached=0, output=1, flat=9, units=900)
            meter.ask.side_effect = [
                (dict(content=json.dumps(body)), receipt)
                for body in [dict(command="cat a.py")] * n + [dict(submit=True)]
            ]
            with tempfile.TemporaryDirectory() as folder:
                trace = runner.execute(
                    dict(task="read a.py"),
                    pack({"a.py": b"x=1"}),
                    seed(),
                    meter,
                    "mini",
                    Path(folder),
                    box=ReadOnly,
                    watch=loops.Watch(guard, observe=observe),
                )
                self.assertEqual(trace["status"], "Submitted" if observe else loops.EXIT)
                self.assertEqual(meter.ask.call_count, n + int(observe))
                self.assertEqual(trace["loop_guard"]["hit"]["call"], n)
                self.assertEqual((Path(folder) / "result.diff").read_text(), "")
                if not observe:
                    self.assertIsNone(loops.example(trace))

    def test_cli_censored_task_is_audited_once_without_vote_or_frozen_writes(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(cli, "ROOT", Path(folder)),
            patch.object(cli.legacy, "committed", return_value=("head", {"a.py": b"x=1"})),
            patch.dict(cli.os.environ, {"DEEPSEEK_API_KEY": "dummy"}),
        ):

            def request(policy="evolving", *opts):
                with contextlib.redirect_stdout(io.StringIO()) as stream:
                    try:
                        cli.main(["--policy", policy, "--stream", "test", *opts])
                    except SystemExit as err:
                        self.assertEqual(err.code, 2)
                return json.loads(stream.getvalue())

            original = request("evolving", "--inspect")
            cap = original["loop_policy"]["cut"]
            root = Path(folder) / "online/streams" / original["stream"] / "state.json"

            def execute(*args, watch):
                if watch.observe:
                    return job(cap + 1, "Submitted", observe=True)
                return job(cap, loops.EXIT)

            with patch.object(runner, "execute", side_effect=execute):
                args = ["--task", "fix ValueError", "--live"]
                first = request("evolving", *args)
                self.assertEqual(first["decision"], "stalled")
                self.assertTrue(first["next_loop_audit_due"])
                self.assertNotIn("loop_examples", load(root))
                raw = root.read_bytes()
                request("frozen", *args, "--observe-loops")
                self.assertEqual(raw, root.read_bytes())
                retry = request("evolving", *args)
                self.assertEqual(retry["decision"], "audit_retry")
                self.assertTrue(retry["observe_loops"])
                self.assertFalse(retry["next_loop_audit_due"])
                self.assertIsNone(retry["next_loop_policy"]["cut"])
                after = load(root)
                self.assertEqual(len(after["seen"]), 1)
                self.assertEqual(len(after["loop_examples"]), 1)
                self.assertNotIn("trials", after)
                self.assertEqual(
                    request("evolving", *args, "--observe-loops")["decision"], "duplicate"
                )
                self.assertEqual(load(root), after)
