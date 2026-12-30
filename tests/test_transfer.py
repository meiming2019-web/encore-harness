"""Offline tests for restricted cross-repository procedure trials."""

import json
import unittest
from unittest.mock import Mock

from encore_harness import transfer, workspace
from encore_harness.engine.core import digest, encode
from encore_harness.policy import seed

TASK = "Fix tests/test_sample.py::Encoder::test_empty"
FILES = {
    "lib.py": b"def encode_values(xs):\n    return xs[0]\n",
    "tests/test_sample.py": (
        b"class Encoder:\n    def test_empty(self):\n        assert encode_values([]) == b''\n"
        b"class Decoder:\n    def test_empty(self):\n        assert decode_values([]) == []\n"
    ),
}
TARGET = "sample/target"


def observed(project, *, verified=True):
    trace = {
        "events": [
            {"cmd": "python -m pytest tests/test_private.py"},
            {"cmd": "cat tests/test_private.py && grep private_var private.py"},
            {"cmd": "p.write_text('private_patch')"},
            {"cmd": "python -m pytest"},
        ],
        "task": {"task": "private_task", "base": project},
        "receipts": [{"units": 25}],
        "status": "Submitted" if verified else "Timeout",
    }
    return transfer.summarize(project, trace, "reproduced_and_fixed")


def suggest(obj, rows=None):
    meter = Mock()
    meter.ask.return_value = ({"content": json.dumps(obj)}, {"key": "test"})
    if rows is None:
        rows = [observed("source/a"), observed("source/b")]
    return transfer.propose(rows, meter, "example"), meter


class Proposals(unittest.TestCase):
    def test_observation_discloses_no_commands_or_paths(self):
        row = observed("source/a")
        self.assertTrue(row["verified"])
        self.assertEqual(
            row["operations"], ["reproduce", "test", "search", "source", "batch", "verify"]
        )
        self.assertEqual((row["units"], row["calls"]), (25, 1))
        self.assertNotIn("private", encode(row))
        self.assertFalse(observed("source/a", verified=False)["verified"])
        proposed, meter = suggest({"steps": ["test", "source"]})
        self.assertEqual(proposed["status"], "candidate")
        messages = encode(meter.ask.call_args.args[1])
        for word in ["private_task", "source/a", "private.py", row["project"], row["task"]]:
            self.assertNotIn(word, messages)

    def test_no_model_call_without_independent_verified_evidence(self):
        first = observed("source/a")
        second = observed("source/b", verified=False)
        same = dict(first, task=digest("other"))
        for rows in [[first, second], [first, same]]:
            result, meter = suggest({}, rows)
            self.assertEqual(result, {"status": "defer", "receipts": []})
            meter.ask.assert_not_called()
        with self.assertRaises(ValueError):
            suggest({}, [first, first])

    def test_reject_free_form_or_unsupported_proposals_and_keep_the_bill(self):
        for obj in [
            {"steps": ["test", "verify"], "execute": "cmd"},
            {"steps": ["verify", "batch"]},
            {"steps": ["test", "test"]},
            {"steps": ["test", "read file"]},
            {"steps": ["test", {}]},
            {"steps": ["tree", "test"]},
            {"steps": ["test"]},
            ["test", "source"],
        ]:
            with self.subTest(obj=obj):
                proposal, _ = suggest(obj)
                self.assertEqual(proposal, {"status": "invalid", "receipts": [{"key": "test"}]})
        proposal, _ = suggest({"defer": True})
        self.assertEqual(proposal["status"], "defer")


class Transfer(unittest.TestCase):
    def setUp(self):
        self.rule = suggest({"steps": ["reproduce", "test", "search", "source", "verify"]})[0]

    def test_evidence_comes_only_from_current_checkout_and_is_read_once(self):
        obj = transfer.TrialRecall(self.rule, TARGET, TASK, FILES)
        self.assertEqual(obj.fetch("issue", "different", 0), "")
        self.assertEqual(obj.fetch("event", TASK, 1), "")
        note = obj.fetch("issue", TASK, 0)
        self.assertIn("tests/test_sample.py:2", note)
        self.assertIn("lib.py:1", note)
        self.assertIn("return xs[0]", note)
        self.assertLessEqual(len(note), 2000)
        self.assertNotIn("private", note)
        self.assertIn(note, workspace.prompt(TASK, seed(), note))
        self.assertEqual(obj.fetch("issue", TASK, 0), "")
        self.assertEqual(len(obj.log), 1)
        self.assertEqual(obj.log[0]["version"], self.rule["version"])

    def test_no_self_transfer_or_tampering(self):
        for project in ["source/A", "SOURCE/b", "source/a.git", "", None, "/path/to/checkout"]:
            self.assertEqual(transfer.inspect(self.rule, project, TASK, FILES), "")
        for bad in [
            None,
            {},
            dict(self.rule, steps=["test", "search"]),
            dict(self.rule, sources=[]),
        ]:
            self.assertEqual(transfer.inspect(bad, TARGET, TASK, FILES), "")

    def test_skip_uncertain_inspection_without_relevant_facts(self):
        self.assertEqual(transfer.inspect(self.rule, TARGET, "No matching symbols", FILES), "")
        self.assertEqual(
            transfer.inspect(self.rule, TARGET, TASK, {"tests/test_sample.py": b"broken("}), ""
        )
        ambiguous = {"a.py": b"def sample(): pass", "b.py": b"def sample(): pass"}
        self.assertEqual(transfer.inspect(self.rule, TARGET, "fix sample", ambiguous), "")
        dangerous = {"lib.py": b"def sample(): password = 'redacted'"}
        self.assertEqual(transfer.inspect(self.rule, TARGET, "fix sample", dangerous), "")

    def test_order_matters_and_no_test_code_is_executed(self):
        files = {
            **FILES,
            "tests/test_sample.py": b"raise RuntimeError()\n" + FILES["tests/test_sample.py"],
        }
        before = suggest({"steps": ["source", "test"]})[0]
        after = suggest({"steps": ["test", "source"]})[0]
        self.assertNotIn("lib.py", transfer.inspect(before, TARGET, TASK, files))
        self.assertIn("lib.py", transfer.inspect(after, TARGET, TASK, files))
