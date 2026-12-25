"""Structural checks only. Do not import the sample functions."""

import unittest

from encore_harness.signature_guard import warnings


def compare(before, after, path="src/package/__init__.py"):
    return warnings({path: before.encode()}, {path: after})


class SignatureGuard(unittest.TestCase):
    def test_adding_optional_argument_in_the_middle_breaks_existing_calls(self):
        before = "def markdown(text, escape=True, renderer='html', plugins=None): ..."
        after = before.replace("renderer=", "hard_wrap=False, renderer=")
        self.assertIn("positional argument 3", compare(before, after)[0])
        self.assertEqual(compare(before, before.replace("):", ", hard_wrap=False):")), [])

    def test_required_and_keyword_only_parameters(self):
        for before, after, expected in (
            ("a=1", "a", "required"),
            ("a", "a, *, b", "required"),
            ("a, *, b=1", "a, *, b", "required"),
            ("a, *, b=1", "a", "keyword"),
            ("a", "a, /", "keyword"),
            ("a, b", "a, *, b", "positional argument 2"),
            ("a, /, b", "b, /, a", "positional argument 1"),
        ):
            with self.subTest(before=before, after=after):
                self.assertIn(expected, compare(f"def f({before}): ...", f"def f({after}): ...")[0])

    def test_methods_count_the_callers_arguments(self):
        for decorator, prefix in (("", "self, "), ("@classmethod", "cls, "), ("@staticmethod", "")):
            old = f"class Client:\n    {decorator}\n    async def get({prefix}a, b=1): ..."
            new = old.replace("b=1", "c=2, b=1")
            self.assertIn("positional argument 2", compare(old, new)[0])

    def test_safe_or_uncertain_changes_are_not_flagged(self):
        for original, changed in (
            ("a, /", "x, /"),
            ("a, /, b", "a, b"),
            ("a", "a, *, c=None"),
            ("a, *, x", "a, *, x=None"),
            ("a, *, x=1", "a, **kwargs"),
            ("a: str", "a: int"),
        ):
            self.assertEqual(compare(f"def f({original}): ...", f"def f({changed}): ..."), [])
        for header in (
            "def _internal(a): ...",
            "class _Base:\n    def fn(self, a): ...",
            "def f(x): ...\ndef f(a): ...",
            "@overload\ndef f(a): ...",
            "if available:\n    def f(a): ...",
            "def top():\n    def inside(a): ...",
        ):
            self.assertEqual(compare(header, header.replace("a):", "a, b):")), [])

    def test_ignores_non_source_deleted_large_and_invalid_files(self):
        before, after = "def f(a): ...", "def f(a, b): ..."
        for path in ("tests/mock.py", "src/test_x.py", "ui.js", "src/_impl.py"):
            self.assertEqual(compare(before, after, path), [])
        for invalid in (None, "def f(", after + " " * 130000):
            self.assertEqual(compare(before, invalid), [])
        self.assertEqual(warnings({}, {"new.py": after}), [])
        self.assertEqual(warnings({"bad.py": b"\xff"}, {"bad.py": after}), [])

    def test_advisories_are_bounded_and_contain_no_workspace_data(self):
        old = "\n".join(
            f"def custom{i}(sensitive=None): raise Exception('value')" for i in range(7)
        )
        rows = compare(old, old.replace("=None", ""), "private_location.py")
        self.assertEqual(len(rows), 3)
        for text in ("private_location", "custom", "sensitive", "value"):
            self.assertNotIn(text, str(rows))
