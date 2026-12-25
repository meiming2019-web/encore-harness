"""Select a trusted local Git checkout and expose only its committed-source metadata."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from encore_harness.engine.sandbox import archive, safe

from .submission import contains_secret
from .workspace import eligible

_PICKER = """try
    return POSIX path of (choose folder with prompt "Choose a local Git repository")
on error number -128
    return ""
end try"""
_INVALID = "Choose the root of a local Git repository with at least one commit."


def choose_repo() -> Path | None:
    """Let macOS choose the path locally. No browser-supplied path enters the script."""
    if sys.platform != "darwin":
        raise ValueError("Folder selection requires macOS. Start the monitor with --repo instead.")
    try:
        result = subprocess.run(
            ["/usr/bin/osascript", "-e", _PICKER],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            check=True,
            timeout=120,
        )
        selected = result.stdout.removesuffix("\n")
        if not selected:
            return None
        path = Path(selected)
        if path.is_absolute() and selected.isprintable() and path.is_dir():
            return path.resolve(strict=True)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        pass
    raise ValueError("Could not select a local folder. Try again or start with --repo.")


def _git(repo, *args):
    # Do not inherit a different checkout, global config, prompt helper or provider key.
    return subprocess.run(
        ["git", "-c", "core.fsmonitor=false", "-C", str(repo), *args],
        env={
            "PATH": os.defpath,
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_NO_LAZY_FETCH": "1",
            "GIT_ALLOW_PROTOCOL": "",
        },
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=15,
        check=True,
    ).stdout


def _included(name):
    return safe(name) and name.split("/", 1)[0].lower() not in {"dist", "build", "benchmarks"}


def source_counts(paths):
    """Keep the legacy Python count for old clients and show a broader count when needed."""
    sources = python = 0
    for name in paths:
        if eligible(name):
            sources += 1
            python += name.endswith(".py")
    if not sources:
        raise ValueError("No supported source or documentation files in this revision.")
    return {"python_files": python, **({"source_files": sources} if sources != python else {})}


def _tree_paths(tree):
    # Match sandbox.archive's regular files, path exclusions and byte limits.
    total = 0
    for entry in tree.split(b"\0"):
        if not entry:
            continue
        metadata, raw_path = entry.split(b"\t", 1)
        mode, kind, _, size = metadata.split()
        if kind != b"blob" or mode not in (b"100644", b"100755"):
            continue
        name = os.fsdecode(raw_path)
        if not _included(name) or int(size) > 2_000_000:
            continue
        total += int(size)
        if total > 100_000_000:
            raise ValueError("The committed files exceed the 100 MB sandbox limit.")
        yield name


def source_archive(raw, *, strip=0):
    """Apply identical text, credential and build-directory filters to both transports."""
    result = {}
    for name, data in archive(raw, strip=strip, include_docs=True).items():
        if not _included(name) or not eligible(name) or b"\0" in data:
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            continue
        if not contains_secret(text):
            result[name] = data
    if not result:
        raise ValueError("No eligible UTF-8 source or documentation files in this revision.")
    return result


def inspect_repo(path: Path) -> dict:
    """Inspect a pinned Git tree without copying file contents or returning local paths."""
    try:
        repo = Path(path).resolve(strict=True)
        if not repo.name.isprintable() or not (repo / ".git").exists():
            raise ValueError
        root = _git(repo, "rev-parse", "--show-toplevel").removesuffix(b"\n")
        if Path(os.fsdecode(root)).resolve(strict=True) != repo:
            raise ValueError
        commit = _git(repo, "rev-parse", "--verify", "HEAD^{commit}").decode("ascii").strip()
        branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD").decode().strip()
        if not branch or not branch.isprintable():
            raise ValueError
        tree = _git(repo, "ls-tree", "-r", "-z", "-l", "--full-tree", commit)
    except (OSError, RuntimeError, TypeError, ValueError, subprocess.SubprocessError):
        raise ValueError(_INVALID) from None
    return dict(
        name=repo.name,
        commit=commit,
        branch="Detached HEAD" if branch == "HEAD" else branch,
        **source_counts(_tree_paths(tree)),
    )


def snapshot(repo: Path):
    """Read the precise commit with network, user Git configuration and hooks disabled."""
    try:
        head = _git(repo, "rev-parse", "--verify", "HEAD^{commit}").decode("ascii").strip()
        files = source_archive(_git(repo, "archive", "--format=tar", head))
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("Could not read the selected Git revision.") from exc
    return head, files
