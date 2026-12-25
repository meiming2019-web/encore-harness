"""Fresh grading of the XML sample must depend on this submission alone."""

import ast
import subprocess
import unittest
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from encore_harness import repository, workspace
from encore_harness import xml_example as xml
from encore_harness.engine.core import save


class XmlExample(unittest.TestCase):
    def setUp(self):
        raw = files("encore_harness").joinpath("samples", "xmltodict", "snapshot.tgz").read_bytes()
        self.source = repository.source_archive(raw, strip=1)
        self.path = Path(self.enterContext(TemporaryDirectory())).resolve() / "result.diff"
        self.grade = self.enterContext(patch.object(xml.grading, "exercise"))
        self.cases = {
            path + "::" + node.name: "pass"
            for path, body in ((xml.ORIGINAL, self.source[xml.ORIGINAL]), (xml.CHECK, xml.BEHAVIOR))
            for node in ast.parse(body).body
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
        }
        self.grade.return_value = dict(rc=0, errors=[], cases=self.cases)
        self.change = {xml.MODULE: self.source[xml.MODULE].decode() + "\n"}
        self.export()

    def export(self, *, changes=None, status="Submitted", task=xml.TASK, base=xml.BASE):
        if changes is None:
            changes = self.change
        trace = dict(status=status, task=dict(base=base, task=task), changes=changes)
        save(self.path.with_name("trace.json"), trace)
        self.path.write_text(workspace.render_patch(self.source, changes))

    def test_only_submitted_source_enters_a_fresh_grader_with_separate_checks(self):
        self.assertEqual(len(self.cases), 57)
        self.assertNotIn(xml.CHECK, self.source)
        original = dict(self.source)
        for task in xml.TASKS.values():
            self.export(task=task)
            self.assertIs(xml.verify(self.source, self.path)["passed"], True)
            snapshot, tests = self.grade.call_args.args
            self.assertEqual(tests, [xml.ORIGINAL, xml.CHECK])
            self.assertEqual(snapshot[xml.MODULE], self.change[xml.MODULE].encode())
            self.assertEqual(snapshot[xml.ORIGINAL], original[xml.ORIGINAL])
            self.assertEqual(snapshot[xml.CHECK], xml.BEHAVIOR)
        self.assertEqual(self.source, original)

    def test_failure_in_either_suite_is_a_rejection(self):
        for path in (xml.CHECK, xml.ORIGINAL):
            case = next(name for name in self.cases if name.startswith(path + "::"))
            self.grade.return_value = dict(rc=1, errors=[], cases={**self.cases, case: "failed"})
            self.assertIs(xml.verify(self.source, self.path)["passed"], False)

    def test_missing_evidence_is_never_a_pass_or_a_measured_failure(self):
        case = next(iter(self.cases))
        for verdict in (
            dict(rc=0, errors=[], cases={**self.cases, case: "skip"}),
            dict(rc=0, errors=[], cases={}),
            dict(rc=0, errors=[], cases={**self.cases, "extra": "pass"}),
            dict(rc=-1, errors=["timeout"], cases={}),
            dict(rc=2, errors=["collection"], cases=self.cases),
        ):
            self.grade.return_value = verdict
            self.assertIsNone(xml.verify(self.source, self.path)["passed"])
        self.grade.side_effect = subprocess.TimeoutExpired("private", 10)
        verdict = xml.verify(self.source, self.path)
        self.assertIsNone(verdict["passed"])
        self.assertNotIn("private", verdict["summary"])

    def test_unrelated_or_tampered_artifacts_do_not_reach_the_grader(self):
        for update in (
            dict(status="Budget"),
            dict(base="wrong"),
            dict(task="A different user request"),
            dict(changes={xml.MODULE: self.source[xml.MODULE].decode()}),
            dict(changes={xml.MODULE: None}),
            dict(changes={**self.change, xml.ORIGINAL: "pass"}),
            dict(changes={**self.change, xml.CHECK: "pass"}),
        ):
            self.export(**update)
            self.assertIsNone(xml.verify(self.source, self.path)["passed"])
        self.export()
        self.assertIsNone(xml.verify({**self.source, xml.ORIGINAL: b""}, self.path)["passed"])
        self.path.write_text("unrelated patch")
        self.assertIsNone(xml.verify(self.source, self.path)["passed"])
        self.export()
        self.path.symlink_to(self.path.rename(self.path.with_suffix(".other")))
        self.assertIsNone(xml.verify(self.source, self.path)["passed"])
        self.grade.assert_not_called()
