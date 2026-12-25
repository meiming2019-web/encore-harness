"""Losslessly reference visible lines of earlier successful tool observations.

Callers supply only read-only observations still present in the model's view.
A reference uses one-based physical lines of that tool result, including its exit
line. Never derive the list of dependencies from untrusted text.
"""

from __future__ import annotations

import re
from collections import Counter
from hashlib import sha256

PREFIX = "[[EVO-REF"
REFERENCE = re.compile(
    r"\[\[EVO-REF tool ([1-9]\d{0,17}) lines ([1-9]\d{0,17})-([1-9]\d{0,17}) ([0-9a-f]{16})\]\]\n?"
)
ELISION = re.compile(
    r"^\[(?:\.\.\. omitted|older (?:output|observation)|unchanged successful result|omitted |Selected )"
)


def _lines(text):
    # Preserve all whitespace, including CRLF, tabs and a missing last newline.
    return re.findall(r"[^\n]*\n|[^\n]+\Z", text)


def _plain(text):
    return PREFIX not in text and (not text.startswith("exit ") or text.startswith("exit 0\n"))


def _sources(previous):
    counts = Counter(k for k, _ in previous)
    return {
        k: _lines(text)
        for k, text in reversed(previous)
        if type(k) is int and 0 < k < 10**18 and counts[k] == 1 and _plain(text)
    }


def _protected(lines):
    # A clipped edge line may only be a prefix/suffix of a real source line.
    pinned = set()
    for i, line in enumerate(lines):
        if line.startswith("[Harness]"):
            pinned.update(range(i, len(lines)))
            break
        if line.startswith("exit "):
            pinned.add(i)
        if ELISION.match(line):
            pinned.update((i - 1, i, i + 1))
    return pinned


def _checksum(body):
    return sha256(body.encode()).hexdigest()[:16]


def compact_overlap(current: str, previous: list[tuple[int, str]]) -> tuple[str, list[int]]:
    """Replace exact adjacent lines only when a self-describing reference saves bytes."""
    if not previous or not _plain(current):
        return current, []
    lines = _lines(current)
    blocks = _protected(lines)
    # Each adjacent pair has one source, preferring the most recent plain result.
    # This bounds work even on thousands of identical lines. A missed longer
    # match costs compression opportunities only, never changed content.
    sources = _sources(previous)
    pairs = {}
    pinned = {}
    for k, rows in sources.items():
        pinned[k] = skip = _protected(rows)
        for j in range(len(rows) - 1):
            if j not in skip and j + 1 not in skip:
                pairs.setdefault((rows[j], rows[j + 1]), (k, j))
    out, deps = [], {}
    i = 0
    while i < len(lines):
        candidate = None
        if i + 1 < len(lines) and i not in blocks and i + 1 not in blocks:
            candidate = pairs.get((lines[i], lines[i + 1]))
        if candidate is not None:
            k, j = candidate
            rows = sources[k]
            n = 2
            while (
                i + n < len(lines)
                and j + n < len(rows)
                and i + n not in blocks
                and j + n not in pinned[k]
                and lines[i + n] == rows[j + n]
            ):
                n += 1
            body = "".join(lines[i : i + n])
            marker = f"[[EVO-REF tool {k} lines {j + 1}-{j + n} {_checksum(body)}]]"
            if body.endswith("\n"):
                marker += "\n"
            if len(marker.encode()) < len(body.encode()):
                out.append(marker)
                deps[k] = None
                i += n
                continue
        out.append(lines[i])
        i += 1
    return "".join(out), list(deps)


def expand(projected: str, previous: list[tuple[int, str]], dependencies: list[int]) -> str:
    """Expand one level using trusted dependencies and unchanged, visible source text."""
    if not dependencies:
        return projected
    sources = _sources(previous)
    out, used = [], {}
    for line in _lines(projected):
        if PREFIX not in line:
            out.append(line)
            continue
        match = REFERENCE.fullmatch(line)
        if not match:
            raise ValueError("Malformed tool reference")
        key, start, end = map(int, match.groups()[:3])
        rows = sources.get(key)
        if key not in dependencies or not rows or not start < end <= len(rows):
            raise ValueError("Unavailable tool reference")
        body = "".join(rows[start - 1 : end])
        if _checksum(body) != match[4] or body.endswith("\n") != line.endswith("\n"):
            raise ValueError("Changed tool reference")
        used[key] = None
        out.append(body)
    if list(used) != dependencies:
        raise ValueError("Mismatched reference dependencies")
    return "".join(out)


def project(view, readable, folded):
    """Render after normal context management, from unmodified Mini observations.

    Folded sources disappear from the index. Their dependents are automatically
    rendered again from the original message. No reference can span a rewrite.
    """
    history = []
    saved = 0
    uses = []
    number = 0
    for i, msg in enumerate(view):
        if msg["role"] != "tool":
            continue
        number += 1
        if i in folded or msg.get("tool_call_id") not in readable:
            continue
        raw = msg["content"]
        compact, refs = compact_overlap(raw, history)
        if refs and expand(compact, history, refs) == raw:
            saving = len(raw.encode()) - len(compact.encode())
            msg["content"] = compact
            saved += saving
            uses.append(dict(tool=number, sources=refs, saved_bytes=saving))
        else:
            history.append((number, raw))
    return saved, uses
