"""Validate a small Python submission and grade its patch against the original files."""

from __future__ import annotations

import json
import os
import re
import subprocess
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

from encore_harness.engine import grading, sandbox

from .craft import SECRET
from .demo import _read

MAX_FILES = 30
MAX_BYTES = 256 * 1024
_MODULE = re.compile(r"(?:[A-Za-z_]\w*/)*[A-Za-z_]\w*\.py", re.ASCII)
_LITERAL = re.compile(
    r"""(?i)\b(?:[\w-]*_)?(?:secret|token|passwd|private_key|password)["']?\s*[:=]\s*["']\S"""
    r"|github_pat_[\w-]{10,}|\bAKIA[A-Z0-9]{16}\b"
)


def contains_secret(text):
    """Best-effort rejection of common credentials, not a guarantee of public content."""
    return bool(SECRET.search(text) or _LITERAL.search(text))


def _path(name):
    if (
        not isinstance(name, str)
        or len(name) > 240
        or not _MODULE.fullmatch(name)
        or not sandbox.safe(name.lower())
        or name.split("/", 1)[0].lower() in {"doc", "docs", "dist", "build", "benchmarks"}
        or PurePosixPath(name).name.lower() in {"setup.py", "sitecustomize.py", "usercustomize.py"}
    ):
        raise ValueError("Use relative .py paths with valid Python module names.")


def _source(text):
    if not isinstance(text, str) or any(not c.isprintable() and c not in "\t\n\r" for c in text):
        raise ValueError("Use UTF-8 source without control characters.")
    if contains_secret(text):
        raise ValueError("Remove credentials and private paths before submitting code.")
    return text.encode("utf-8")


def validate(items):
    """Accept only explicit file contents. A path is never a request to read the host."""
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_FILES:
        raise ValueError(f"Submit between 1 and {MAX_FILES} Python files.")
    files = {}
    names = {}
    total = 0
    for item in items:
        if not isinstance(item, dict) or item.keys() != {"path", "content"}:
            raise ValueError("Each file needs a path and content.")
        name = item["path"]
        _path(name)
        # Avoid merging two distinct package trees on case-insensitive filesystems.
        for path in [*PurePosixPath(name).parents, PurePosixPath(name)]:
            key = str(path).lower()
            if names.setdefault(key, path) != path or str(path) in files:
                raise ValueError("Use distinct file and directory names, including letter case.")
        body = _source(item["content"])
        total += len(body)
        if total > MAX_BYTES:
            raise ValueError("The combined UTF-8 source must fit within 256 KiB.")
        files[name] = body
    if not any(sandbox.production(n.lower()) and body.strip() for n, body in files.items()):
        raise ValueError("Include at least one non-empty Python source file outside the tests.")
    return files


def _snapshot(files):
    if not isinstance(files, dict) or not all(isinstance(v, bytes) for v in files.values()):
        raise ValueError("Invalid source snapshot.")
    try:
        return validate([dict(path=n, content=b.decode("utf-8")) for n, b in files.items()])
    except UnicodeDecodeError:
        raise ValueError("Use UTF-8 source.") from None


@contextmanager
def repository(files):
    """Write only validated files in a private Git root. Never import the uploaded code."""
    files = _snapshot(files)
    with TemporaryDirectory(prefix="encore-harness-input-") as tmp:
        repo = Path(tmp).resolve()
        for name, body in files.items():
            target = repo / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
        env = {"PATH": os.environ["PATH"], "HOME": str(repo), "GIT_CONFIG_NOSYSTEM": "1"}
        for args in (
            ["init", "-q", "--template="],
            ["add", "--", *files],
            [
                "-c",
                "user.name=Encore Harness",
                "-c",
                "user.email=local@example.invalid",
                "commit",
                "-qm",
                "Snapshot submitted source",
            ],
        ):
            subprocess.run(
                ["git", *args], cwd=repo, env=env, capture_output=True, check=True, timeout=10
            )
        yield repo


def test_paths(files):
    return sorted(
        n for n in files if PurePosixPath(n).name.startswith("test_") or n.endswith("_test.py")
    )


def verify(files, patch_path, task):
    """Reconstruct the exported delta without executing or applying it on the host."""
    invalid = dict(passed=False, summary="No valid submitted source patch to check.", patch="")
    if not patch_path:
        return invalid
    try:
        files = _snapshot(files)
        path = Path(patch_path)
        if path.name != "result.diff":
            return invalid
        diff = _read(path, 2 * MAX_BYTES).decode("utf-8")
        trace = json.loads(_read(path.with_name("trace.json"), 4_000_000))
        changes = trace["changes"]
        if (
            not diff
            or trace["status"] != "Submitted"
            or trace["task"]["task"] != task
            or not isinstance(changes, dict)
            or not 1 <= len(changes) <= MAX_FILES
        ):
            return invalid
        overlay = dict(files)
        for name, text in changes.items():
            _path(name)
            if not sandbox.production(name.lower()) or (name not in files and "/" not in name):
                return invalid
            overlay[name] = _source(text)
        if (
            len({n.lower() for n in overlay}) != len(overlay)
            or sum(map(len, overlay.values())) > 2 * MAX_BYTES
            or sandbox.patch(files, changes) != diff
        ):
            return invalid
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return invalid

    tests = test_paths(files)
    if not tests:
        return dict(
            passed=None, summary="No original pytest files supplied. Review the patch.", patch=diff
        )
    try:
        result = grading.exercise(overlay, tests)
        cases = result["cases"]
        if result["rc"] in (0, 1) and not result["errors"] and isinstance(cases, dict) and cases:
            count = sum(v == "pass" for v in cases.values())
            return dict(
                passed=result["rc"] == 0 and count == len(cases),
                summary=f"{count} of {len(cases)} original tests passed in a fresh container.",
                patch=diff,
            )
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        pass
    return dict(passed=None, summary="Could not verify the original tests.", patch=diff)
