"""Exercise the real Mini loop with a scripted model, local shell and approved recall."""

import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock

from encore_harness import dispatch, loops, navigation, recall, routing, runner
from encore_harness.engine.core import digest, load
from encore_harness.engine.sandbox import pack
from encore_harness.policy import mutate, seed

META = {"task": "Fix parse_unit() in tests/test_lib.py", "base": "v1"}
FILES = {
    "foo.py": b"def parse_unit(value):\n    return value\n",
    "lib.py": b"from foo import parse_unit\nresult = parse_unit(1)\n",
    "tests/test_lib.py": b"example",
}
TREE = pack(FILES)
CHANGE = {"lib.py": "from foo import parse_unit\nresult = parse_unit(2)\n"}
BUDGET = (8, 400000, 1900)
READ = "cat foo.py"
TEXT = FILES["foo.py"].decode()
LESSON = "Check the caller before changing the implementation."


class Shell:
    def __init__(self, packed):
        self.changes = {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def run(self, command):
        if command == READ:
            return dict(output=TEXT, returncode=0)
        if command != "edit":
            raise AssertionError(command)
        self.changes = CHANGE
        return dict(output="edited", returncode=0)

    def export(self, files):
        return self.changes.copy()


def scripted():
    model = Mock()
    actions = [{"command": cmd} for cmd in (READ, READ, "edit")] + [{"submit": True}]
    model.ask.side_effect = [
        (dict(content=json.dumps(action)), dict(input=20, cached=5, output=1, flat=24, units=1900))
        for action in actions
    ]
    return model


def routed(when, allowed):
    asset = dict(
        when=when,
        match=["parse_unit"],
        memory=LESSON,
        avoid="No caller exists.",
        steps=["Inspect callers.", "Check expected behavior."],
    )
    version = digest(asset)
    entries = {version: dict(asset=asset, status="active", origins=["other"], votes=[])}
    source = "def analyze(task, files):\n    return 'memory'"
    program = dict(
        source=source,
        asset=version,
        version=dispatch.program_id(version, source),
        status="candidate",
        audit=dict(problems=[]),
        origins=["other"],
    )
    routes = {version: dict(program=program, benefit=1000000)}
    return entries, routing.Routed(
        META,
        TREE,
        entries,
        routes,
        {version: allowed},
        BUDGET[0],
        run=Mock(return_value=["memory"]),
    )


class IntegratedWorker(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name)
        self.policy = mutate(seed(), {"context": "append", "recipe": ["edit", "verify", "submit"]})
        self.model = scripted()

    def solve(self, entries, source):
        return recall.run_with_recall(
            META,
            TREE,
            entries,
            self.model,
            "main",
            self.out,
            source,
            ["adaptive"],
            box=Shell,
            budget=BUDGET,
            policy=self.policy,
            navigator=navigation.Navigator(FILES, META["task"], {}),
            watch=loops.Watch(dict(cut=2, version="test"), observe=True),
        )

    def test_approved_event_reaches_model_without_changing_raw_repeat_evidence(self):
        entries, source = routed("event", {"memory"})
        trace = self.solve(entries, source)
        requests = [c.args[1] for c in self.model.ask.call_args_list]
        self.assertNotIn(LESSON, str(requests[0]))
        self.assertIn(LESSON, requests[1][-1]["content"])
        self.assertEqual(str(requests[-1]).count(LESSON), 1)
        self.assertIn("Candidate lib.py", requests[2][-1]["content"])
        self.assertEqual(source.run.call_args.args[1][0]["files"]["remaining"], BUDGET[0] - 1)
        self.assertEqual(trace["experience"]["hits"][0]["step"], 1)
        self.assertEqual(trace["experience"]["hits"][0]["choice"], "memory")
        self.assertEqual(trace["loop_guard"]["hit"]["signature"], digest([READ, 0, TEXT]))
        self.assertEqual(trace["events"][:2], [dict(cmd=READ, rc=0, text=TEXT)] * 2)
        self.assertEqual(load(self.out / "trace.json"), trace)
        self.assertEqual(trace["status"], "Submitted")
        self.assertEqual(trace["changes"], CHANGE)

    def test_issue_hint_is_ephemeral_and_preserves_the_selected_policy(self):
        original = deepcopy(self.policy)
        trace = self.solve(*routed("issue", {"memory"}))
        prompt = self.model.ask.call_args_list[0].args[1][-1]["content"]
        self.assertIn(original["skill"], prompt)
        self.assertIn(LESSON, prompt)
        self.assertEqual(self.policy, original)
        self.assertEqual(trace["policy"], original)
        self.assertIsNot(trace["policy"]["recipe"], self.policy["recipe"])
        self.assertEqual(trace["experience"]["hits"][0]["step"], 0)

    def test_unapproved_action_leaves_model_unaided(self):
        trace = self.solve(*routed("event", {"sop"}))
        self.assertNotIn(LESSON, str(self.model.ask.call_args_list))
        self.assertEqual(trace["experience"]["hits"][0]["reason"], "unapproved")

    def test_empty_library_matches_direct_execution(self):
        baseline = scripted()
        expected = runner.execute(
            META,
            TREE,
            self.policy,
            baseline,
            "main",
            self.out / "plain",
            box=Shell,
            budget=BUDGET,
            navigator=navigation.Navigator(FILES, META["task"], {}),
            watch=loops.Watch(dict(cut=2, version="test"), observe=True),
        )
        trace = self.solve({}, recall.Recall(META, TREE, {}))
        self.assertEqual(self.model.ask.call_args_list, baseline.ask.call_args_list)
        self.assertEqual(trace["experience"]["hits"], [])
        for key in expected.keys() - {"started", "ended"}:
            self.assertEqual(trace[key], expected[key], key)
