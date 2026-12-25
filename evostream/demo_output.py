"""Bounded, filtered output for examples and opt-in local run previews."""

from __future__ import annotations

import difflib
import re

_PRIVATE = re.compile(
    r"(?i)(?:api[_-]?key|authorization|bearer\s+|password|access[_-]?token|"
    r"secret|credential|private[_ -]?key|(?:sk-|gh[pousr]_|github_pat_)[\w-]{6,}|"
    r"\b[a-f0-9]{32,}\b|https?://\S+@|/(?:Users|private|home|tmp|var)/|"
    r"\.ssh/|\.env\b|<\s*/?think\b|reasoning_content)"
)
_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_HIDDEN = "[Private content omitted]"


def excerpt(value, limit):
    text = _ANSI.sub("", value)
    text = "".join(c for c in text if c.isprintable() or c in "\n\t")
    if _PRIVATE.search(text):
        return _HIDDEN
    if len(text) <= limit:
        return text
    marker = "\n[Excerpt shortened]\n"
    n = (limit - len(marker)) // 2
    return text[:n] + marker + text[-n:]


def public(output):
    """Copy only supported output fields. Never serialize a provider response or receipt."""
    row = {}
    for key, limit in (("command", 1500), ("console", 2400), ("hint", 1600), ("patch", 4800)):
        value = output.get(key)
        if isinstance(value, str) and value.strip():
            row[key] = excerpt(value, limit)
    rc = output.get("exit")
    if type(rc) is int and -255 <= rc <= 255:
        row["exit"] = rc
    if output.get("facts"):
        row["facts"] = [
            [excerpt(str(name), 80), excerpt(str(value), 240)]
            for name, value in output["facts"][:8]
        ]
    return row


def _text(value):
    if value is None:
        return ""
    return value.decode("utf-8", "replace") if isinstance(value, bytes) else value


def changes(files, paths, previous, current):
    """Compare consecutive observations. The sandbox exports only deltas from HEAD."""
    if not paths:
        return {}
    path = paths[0]
    baseline = files.get(path, b"")
    old = _text(previous.get(path, baseline))
    new = _text(current.get(path, baseline))
    facts = []
    if len(paths) > 1:
        facts.append(["Files changed", str(len(paths)) + " · previewing the first file"])
    # Bound the cost of comparing adversarially large or repetitive generated source.
    if max(len(old), len(new)) > 24000 or max(old.count("\n"), new.count("\n")) > 800:
        return {"facts": [*facts, ["Patch", "Too large for inline preview"]]}
    lines = difflib.unified_diff(
        old.splitlines(),
        new.splitlines(),
        fromfile="a/" + path if path in previous or path in files else "/dev/null",
        tofile="/dev/null" if path in current and current[path] is None else "b/" + path,
        lineterm="",
    )
    diff = "\n".join(lines)
    if len(diff) > 4800:
        facts.append(["Patch", "Too large for inline preview"])
    elif diff and not _PRIVATE.search(diff):
        return {"patch": diff, "facts": facts}
    else:
        facts.append(["Patch", "Preview unavailable"])
    return {"facts": facts}
