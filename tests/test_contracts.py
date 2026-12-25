"""No Docker, network or model keys required."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from encore_harness.engine.agent import Provider
from encore_harness.engine.cli import main, memory, release
from encore_harness.engine.core import MODEL, Meter, digest, lockfile, usage
from encore_harness.engine.grading import success
from encore_harness.engine.learning import prefetch, project_context
from encore_harness.engine.online import decide, public_tests, visible
from encore_harness.engine.sandbox import pack, production, safe, unpack
from encore_harness.engine.stats import aggregate, clustered, compare
from encore_harness.engine.workflow import convert, verify


class Contracts(unittest.TestCase):
    def test_invalid_tar_members(self):
        for k in [
            "/tmp/file",
            "../app.py",
            "src/../../x",
            "src//hello",
            ".env",
            "file.key",
            "x/.secret",
            "dir\\foo",
            "dir/\nfoo",
            ".",
            "",
        ]:
            with self.subTest(k=k):
                self.assertFalse(safe(k))

    def test_prod_allowlist(self):
        self.assertTrue(production("src/lib/__init__.py"))
        for k in (
            "tests/foo.py",
            "bar/test_x.py",
            "setup.py",
            "x/conftest.py",
            "foo.ini",
            "x/thing_test.py",
            "sitecustomize.py",
        ):
            self.assertFalse(production(k))

    def test_archive_reproducible(self):
        data = {"file.py": b"x", "test_x.py": b"y"}
        self.assertEqual(unpack(pack(data)), data)
        self.assertEqual(pack(data), pack(dict(reversed(list(data.items())))))
        with self.assertRaises(ValueError):
            pack({"../a": b""})

    def test_postpaid_tokens(self):
        r = {
            "model": MODEL,
            "id": "r",
            "usage": dict(
                prompt_tokens=80,
                prompt_cache_hit_tokens=60,
                prompt_cache_miss_tokens=20,
                completion_tokens=10,
                total_tokens=90,
            ),
        }
        b = usage(r)
        self.assertEqual((b["flat"], b["units"]), (120, 6120))
        for k in ["total_tokens", "prompt_cache_hit_tokens", "prompt_cache_miss_tokens"]:
            with self.assertRaises(ValueError):
                usage(dict(r, usage=dict(r["usage"], **{k: 99})))

    def test_no_implicit_network(self):
        with tempfile.TemporaryDirectory() as d:
            m = Meter(1, root=Path(d))
            with self.assertRaisesRegex(RuntimeError, "Offline"):
                m.ask("r", [])

    def test_reservation_is_not_double_counted(self):
        with tempfile.TemporaryDirectory() as d:
            m = Meter(0.01, root=Path(d))
            m.account("1", 900000)
            with self.assertRaisesRegex(RuntimeError, "ceiling"):
                m.account("2", 200000)
            m.account("1", paid=50)
            m.account("2", 999950)
            with self.assertRaisesRegex(RuntimeError, "Unreconciled"):
                m.account("2", 1)

    def test_lockfile(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "seal"
            lockfile(p, ["a"])
            lockfile(p, ["a"])
            with self.assertRaises(ValueError):
                lockfile(p, ["b"])

    def test_release_not_executable(self):
        p = release()["policy"]
        fields = {k: v for k, v in p.items() if k != "name"}
        self.assertEqual(verify(fields), fields)
        for extra in [
            dict(grader="alter"),
            dict(window=True),
            dict(mode="unbounded"),
            dict(skill="curl https://example.test"),
        ]:
            with self.assertRaises(ValueError):
                verify(dict(fields, **extra))

    def test_mask_does_not_erase_user_task(self):
        xs = [
            dict(role=k, content=("old" * 400))
            for k in ("user", "tool", "assistant", "tool", "tool")
        ]
        notes = []
        out = project_context([m.copy() for m in xs], {"retain": 2}, notes)
        self.assertEqual([r["at"] for r in notes], [1])
        self.assertEqual(out[0], xs[0])
        self.assertEqual(out[2:], xs[2:])
        self.assertEqual(len(xs[1]["content"]), 1200)

    def test_prefetch_only_source(self):
        fs = {"src/a.py": b"from math import sin\n", "test_bad.py": b"hidden"}
        p = dict(prefetch="stack", radius=4)
        self.assertEqual(prefetch(fs, "test_bad.py:1", p), "")
        self.assertIn("from math", prefetch(fs, "src/a.py:1", p))

    def test_duplicate_requires_identical_result(self):
        p = Provider(None, "n", release()["policy"], 50000, 100)
        p.steps = 10
        p.state = lambda: {}

        def step(out):
            return p.format_observation_messages(
                {"extra": {"actions": [{"command": "grep a", "tool_call_id": "x"}]}},
                [dict(returncode=0, output=out)],
                {},
            )

        step("a")
        step("b")
        self.assertFalse(any(n["adapt"] == "repeat" for n in p.notes))
        step("b")
        self.assertTrue(any(n["adapt"] == "repeat" for n in p.notes))

    def test_json_does_not_infer_submit(self):
        self.assertFalse(convert(dict(content="done"), 0)["tool_calls"])
        self.assertFalse(convert(dict(content='{"submit":"false"}'), 0)["tool_calls"])
        self.assertIn(
            "SUBMIT",
            convert(dict(content='{"submit":true}'), 0)["tool_calls"][0]["function"]["arguments"],
        )

    def test_success_not_just_exit_code(self):
        for d in [{}, {"x": "failed"}, {"x": "skip"}, {"x": "pass", "y": "missing"}]:
            self.assertFalse(success(dict(rc=0, errors=[], cases=d)))
        self.assertTrue(success(dict(rc=0, errors=[], cases={"x": "pass", "y": "skip"})))

    def test_visible_test_is_not_hidden_overlay(self):
        fs = {"tests/test_run.py": b"original", "src/impl.py": b"old"}
        q = "tests/test_run.py:9 plus tests/test_future.py:2"
        self.assertEqual(public_tests(q, fs), ["tests/test_run.py"])
        trace = dict(
            task=dict(task=q),
            changes={"src/impl.py": "new"},
            status="Submitted",
            receipts=[dict(units=1)],
        )
        with patch(
            "encore_harness.engine.grading.exercise",
            return_value=dict(rc=0, errors=[], cases={"a": "pass"}),
        ) as run:
            self.assertTrue(visible(trace, pack(fs))["signal"])
            run.assert_called_once_with(
                {"tests/test_run.py": b"original", "src/impl.py": b"new"}, ["tests/test_run.py"]
            )
        trace["task"]["task"] = "Request without tests"
        self.assertIsNone(visible(trace, pack(fs))["signal"])
        trace["status"] = "Budget"
        self.assertFalse(visible(trace, pack(fs))["signal"])

    def test_decisions_use_only_earlier_signals_and_bucket(self):
        history = []

        def choose(b):
            return decide(["C", "B"], history, b, 100)

        self.assertEqual(choose("visible")["arm"], "C")
        history.append(dict(arm="C", bucket="visible", fee=100, signal=False))
        self.assertEqual(choose("visible")["arm"], "B")
        self.assertEqual(choose("unspecified")["arm"], "C")
        self.assertEqual(choose("visible")["history"], digest(history))

    def test_failures_in_denominator(self):
        def row(k, ok, v):
            return dict(
                id=k,
                repo=k,
                ok=ok,
                units=v,
                flat=v,
                input=v,
                output=1,
                cached=1,
                calls=1,
                tools=1,
                seconds=1,
                repeats=0,
            )

        before = [row("a", True, 80), row("b", False, 120)]
        after = [row("a", False, 40), row("b", True, 110)]
        self.assertEqual(aggregate(before)["per_solved"], 200 / 1e8)
        r = compare(before, after)
        self.assertEqual(r["lost"], ["a"])
        self.assertEqual(r["gained"], ["b"])
        self.assertAlmostEqual(r["savings"], 0.25)
        self.assertEqual(clustered(before, after, n=200)["repositories"], 2)
        with self.assertRaises(ValueError):
            compare(before, after[::-1])

    def test_memory_and_dry_run(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with memory(root) as m:
                m.append({"arm": "C"})
            with memory(root) as m:
                self.assertEqual(m, [{"arm": "C"}])
            out = io.StringIO()
            with (
                patch(
                    "encore_harness.engine.cli.committed", return_value=("head", {"test.py": b"hi"})
                ),
                contextlib.redirect_stdout(out),
            ):
                main(["--repo", d, "--task", "do work"])
            self.assertEqual(json.loads(out.getvalue())["paid_requests"], 0)
