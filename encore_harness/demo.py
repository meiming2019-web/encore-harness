"""A disposable public task and a separate check of its exported production patch."""

from __future__ import annotations

import json
import os
import stat
import subprocess
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from encore_harness.engine import grading, sandbox

from .craft import SECRET

TASK = (
    "Fix the undefined name in renderer.py so amount(6) returns 7 and amount(None) still returns 6. "
    "Run tests/test_renderer.py before the fix and again afterward, leaving the tests unchanged."
)
TEST = "tests/test_renderer.py"
ORIGINAL = {
    "arithmetic.py": b"def increment(x):\n    return x + 1\n",
    "renderer.py": (
        b"from arithmetic import increment as increase_renderer\n\n"
        b"def amount(x):\n    return increment(x) if x is not None else 6\n"
    ),
    TEST: (
        b"from renderer import amount\n\n"
        b"def test_increment():\n    assert amount(6) == 7\n\n"
        b"def test_empty():\n    assert amount(None) == 6\n"
    ),
}


@contextmanager
def repository(files=None):
    """Create a new Git root without inheriting user identity, hooks or signing settings."""
    files = ORIGINAL if files is None else files
    with TemporaryDirectory(prefix="encore-harness-renderer-") as tmp:
        repo = Path(tmp).resolve()
        (repo / "tests").mkdir()
        for name, source in files.items():
            (repo / name).write_bytes(source)
        env = {"PATH": os.environ["PATH"], "HOME": str(repo), "GIT_CONFIG_NOSYSTEM": "1"}
        for args in (
            ["init", "-q", "--template="],
            ["add", "--", *files],
            [
                "-c",
                "user.name=Encore Harness",
                "-c",
                "user.email=demo@example.invalid",
                "commit",
                "-qm",
                "Reproduce public development examples",
            ],
        ):
            subprocess.run(
                ["git", *args], cwd=repo, env=env, capture_output=True, check=True, timeout=10
            )
        yield repo


def _read(path, limit):
    if path.absolute() != path.resolve(strict=True):
        raise ValueError("Unexpected link in demo artifacts")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as fp:
        info = os.fstat(fp.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError("Invalid demo artifact")
        return fp.read(limit + 1)


def verify(repo, patch_path, *, files=ORIGINAL, task=TASK, test=TEST):
    """Check the exact exported change in a fresh container, keeping both tests immutable."""
    invalid = dict(passed=False, summary="No valid submitted demo patch to check.", patch="")
    if not patch_path:
        return invalid
    try:
        path = Path(patch_path)
        if path.name != "result.diff" or any(
            _read(Path(repo) / name, len(body)) != body for name, body in files.items()
        ):
            return invalid
        # The runner exports both files. Match them byte for byte so we never need
        # to interpret or apply an untrusted patch on the host.
        diff = _read(path, 8192).decode()
        trace = json.loads(_read(path.with_name("trace.json"), 4_000_000))
        changes = trace["changes"]
        if (
            trace["status"] != "Submitted"
            or trace["task"]["task"] != task
            or not diff
            or SECRET.search(diff)
            or any(not c.isprintable() and c not in "\n\t" for c in diff)
            or not isinstance(changes, dict)
            or not changes.keys() <= {name for name in files if "/" not in name}
            or not all(isinstance(body, str) for body in changes.values())
            or sandbox.patch(files, changes) != diff
        ):
            return invalid
        files = {**files, **{name: body.encode() for name, body in changes.items()}}
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return invalid
    try:
        result = grading.exercise(files, [test])
        cases = result["cases"]
        cases_expected = (
            ("test_increment", "test_empty") if test == TEST else ("test_bug", "test_control")
        )
        expected = {test + "::" + name for name in cases_expected}
        if result["rc"] in (0, 1) and not result["errors"] and set(cases) == expected:
            count = sum(value == "pass" for value in cases.values())
            return dict(
                passed=result["rc"] == 0 and count == 2,
                summary=f"{count} of 2 original tests passed in a fresh container.",
                patch=diff,
            )
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        pass
    return dict(passed=False, summary="Could not verify both original tests.", patch=diff)
