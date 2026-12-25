"""Grade only the live XML example's exported patch, outside the worker sandbox."""

from __future__ import annotations

import json
import re
import subprocess
from importlib.resources import files
from pathlib import Path

from encore_harness.engine import grading
from encore_harness.engine.core import digest, sha

from . import demo, submission, workspace

BASE = "57bc91d66cf99202744a4dd270a97b39418b4bea"
TASK = (
    "Fix xmltodict.parse when dict_constructor returns a dictionary that supplies a default "
    "for missing keys. For <a><b>1</b><b>2</b></a>, the result should be {'a': {'b': ['1', '2']}} "
    "with no extra default values. Preserve nested elements, repeated tags and force_list behavior."
    "\n\nReproduce the bug, change only xmltodict.py and run tests/test_xmltodict.py "
    "before and after the fix."
)


def _localized_tasks():
    """Keep accepted template text in sync with the monitor's translation catalog."""
    page = files("encore_harness").joinpath("ui", "index.html").read_text(encoding="utf8")
    marker = '<script id="locale-zh-CN" type="application/json">'
    catalog = json.loads(page.partition(marker)[2].partition("</script>")[0])
    return {"en": TASK, "zh-CN": catalog[TASK]}


TASKS = _localized_tasks()
MODULE = "xmltodict.py"
ORIGINAL = "tests/test_xmltodict.py"
CHECK = "tests/test_xml_behavior.py"
# Fingerprint the pinned parser and its unmodified tests. Neither is read from the worker.
SOURCE = "d73f8d7a0d0412ecff503a44fd61a8c828dc20162ef118f7736c6f6807fcc4bc"
BEHAVIOR = b"""from collections import defaultdict
from xmltodict import parse


def test_missing_value_is_not_an_element():
    class Fallback(dict):
        def __missing__(self, key):
            return "DEFAULT"

    doc = parse("<a><b>1</b><b>2</b></a>", dict_constructor=Fallback)
    assert doc == {"a": {"b": ["1", "2"]}}
    assert isinstance(doc, Fallback) and isinstance(doc["a"], Fallback)


def test_nested_defaultdict_with_forced_list():
    def factory(*items):
        return defaultdict(str, *items)

    xml = "<order><line><sku>A</sku></line><line><sku>B</sku></line></order>"
    doc = parse(xml, dict_constructor=factory, force_list=("sku",))
    assert doc == {"order": {"line": [{"sku": ["A"]}, {"sku": ["B"]}]}}
    assert isinstance(doc["order"], defaultdict)
"""


def verify(source: dict[str, bytes], patch: Path) -> dict:
    """Verify a submitted workspace delta without applying a patch on the host."""
    unavailable = dict(passed=None, summary="The XML patch could not be verified.")
    try:
        if (
            patch.name != "result.diff"
            or digest({name: sha(source[name]) for name in (MODULE, ORIGINAL)}) != SOURCE
        ):
            return unavailable
        exported = demo._read(patch, 512 * 1024).decode()
        trace = json.loads(demo._read(patch.with_name("trace.json"), 4_000_000))
        changes = trace["changes"]
        if (
            trace["status"] != "Submitted"
            or trace["task"]["base"] != BASE
            or trace["task"]["task"] not in TASKS.values()
            or not isinstance(changes, dict)
            or changes.keys() != {MODULE}
            or not isinstance(changes[MODULE], str)
            or changes[MODULE].encode() == source[MODULE]
            or submission.contains_secret(changes[MODULE])
            or workspace.render_patch(source, changes) != exported
        ):
            return unavailable

        # All 55 parser tests at this revision and both additional checks are plain functions.
        tests = {ORIGINAL: source[ORIGINAL], CHECK: BEHAVIOR}
        expected = {
            path + "::" + name
            for path, body in tests.items()
            for name in re.findall(r"^def (test_\w+)\(", body.decode(), re.MULTILINE)
        }
        checked = {MODULE: changes[MODULE].encode(), "tests/__init__.py": b"", **tests}
        result = grading.exercise(checked, list(tests))
        cases = result["cases"]
        if (
            result["rc"] not in (0, 1)
            or result["errors"]
            or not isinstance(cases, dict)
            or set(cases) != expected
            or not set(cases.values()) <= {"pass", "failed"}
        ):
            return unavailable
        if result["rc"] == 0 and set(cases.values()) == {"pass"}:
            return dict(
                passed=True, summary="The XML behavior checks and original parser tests passed."
            )
        return dict(
            passed=False, summary="The XML behavior checks or original parser tests failed."
        )
    except (
        OSError,
        RuntimeError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        subprocess.SubprocessError,
    ):
        return unavailable
