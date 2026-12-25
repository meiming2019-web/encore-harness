"""Use an independently supplied failing pytest module. It is never in a model request."""

from __future__ import annotations

from pathlib import PurePosixPath

from encore_harness.engine.core import digest, sha
from encore_harness.engine.grading import exercise, success
from encore_harness.engine.online import public_tests
from encore_harness.engine.sandbox import production, safe

from .witness import regression, targets


def resolve(task, files, name):
    if (
        not safe(name)
        or PurePosixPath(name).name != name
        or not ((name.startswith("test_") and name.endswith(".py")) or name.endswith("_test.py"))
    ):
        raise ValueError("expected a pytest module named test_*.py or *_test.py")
    choices = [p for p in public_tests(task, files) if PurePosixPath(p).name == name]
    if not choices:
        choices = [p for p in files if PurePosixPath(p).name == name]
    if len(choices) > 1:
        raise ValueError("ambiguous test path, include the exact repository test path in the task")
    return choices[0] if choices else name


def signature(result):
    return dict(rc=result["rc"], cases=result["cases"], errors=bool(result["errors"]))


def reproducible(before):
    return (
        before["rc"] == 1
        and not before["errors"]
        and set(before["cases"].values()) <= {"failed", "pass", "skip"}
        and "failed" in before["cases"].values()
        and not any(
            any(
                e in item
                for e in (
                    "ImportError:",
                    "ModuleNotFoundError:",
                    "SyntaxError:",
                    "NameError:",
                    "FixtureLookupError",
                )
            )
            for item in before.get("details", [])
        )
    )


def repaired(before, after):
    return bool(
        reproducible(before)
        and success(after)
        and set(before["cases"]) == set(after["cases"])
        and all(
            after["cases"][name] == "pass"
            for name, status in before["cases"].items()
            if status != "skip"
        )
    )


class Reproduction:
    """Require stable red-to-green on identical cases AND green original regressions."""

    def __init__(self, task, files, name, source, *, check=exercise):
        self.files, self.task, self.check = files, task, check
        self.path = resolve(task, files, name)
        if not source or len(source) > 2_000_000 or production(self.path):
            raise ValueError("invalid reproduction module")
        self.extra = {self.path: source}
        self.old, self.results = {}, {}
        self.before = check({**files, **self.extra}, [self.path])
        self.ready = reproducible(self.before) and signature(self.before) == signature(
            check({**files, **self.extra}, [self.path])
        )
        self.log = dict(
            path=self.path,
            source=sha(source),
            before=digest(signature(self.before)),
            failures=sum(x == "failed" for x in self.before["cases"].values()),
            ready=self.ready,
            results=self.results,
        )

    def fresh(self):
        return Reproduction(
            self.task,
            self.files,
            PurePosixPath(self.path).name,
            self.extra[self.path],
            check=self.check,
        )

    def controls(self, changes):
        if self.path in self.files:
            return [self.path]
        return targets(self.task, self.files, changes)

    def preserves_controls(self, changes, paths):
        """Recheck the backup against controls selected by a different final edit."""
        original = self.old.get(tuple(paths))
        if not original:
            return False
        updated = {**self.files, **{k: v.encode() for k, v in changes.items()}}
        return regression(original, self.check(updated, paths)) == "preserved"

    def evaluate(self, changes):
        if not changes or any(not production(f) or type(v) is not str for f, v in changes.items()):
            raise ValueError("expected production changes")
        key = digest(changes)
        if key in self.results:
            return self.results[key]
        row = dict(signal="unknown")
        self.results[key] = row
        if not self.ready:
            return row
        files = {**self.files, **{k: v.encode() for k, v in changes.items()}}
        updated = {**files, **self.extra}
        after = self.check(updated, [self.path])
        row["after"] = digest(signature(after))
        if not repaired(self.before, after):
            if reproducible(after) and set(after["cases"]) == set(self.before["cases"]):
                row["signal"] = "still_failing"
            return row
        paths = self.controls(changes)
        if not paths:
            row["signal"] = "missing_regression"
            return row
        group = tuple(paths)
        if group not in self.old:
            self.old[group] = self.check(self.files, paths)
        old = self.old[group]
        new = self.check(files, paths)
        row.update(
            legacy=regression(old, new),
            original=digest(signature(old)),
            current=digest(signature(new)),
            original_tests=len(old["cases"]),
        )
        if row["legacy"] != "preserved":
            row["signal"] = row["legacy"]
            return row
        again = self.check(updated, [self.path])
        row["repeat"] = digest(signature(again))
        row["signal"] = "reproduced_and_fixed" if row["repeat"] == row["after"] else "unstable"
        return row
