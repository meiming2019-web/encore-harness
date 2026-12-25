"""Find fresh local evidence for the worker without importing or running repository code."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict

from encore_harness.engine.sandbox import production

# Paths in shell output can be absolute inside the worker only.
_FILE = re.compile(r"""(?<![\w./-])([\w./-]+\.py)\b(?:(?::|["'],\s*line\s+)(\d{1,7})\b)?""")
_TEXT_FILE = re.compile(
    r"""(?<![\w./-])([\w./-]+\.[\w+-]{1,16})\b(?:(?::|["'],\s*line\s+)(\d{1,7})\b)?"""
)
_WORD = re.compile(r"(?<![a-zA-Z_0-9])[a-zA-Z_][a-zA-Z_0-9]{2,80}\b")
_DEF = re.compile(r"\s*(?:async\s+)?(?:def|class)\s+(\w+)")
_GENERIC = set(
    """the and are with for when then that this not but from import self def class return
    now after before against should does will must have has was can into file line python
    test tests pytest fix bug error traceback most recent call last false true none expected
    using with out code please make support add change new function method value object""".split()
)
_RADIUS = 3


def _query(text):
    """Bound full-tree scans. Code-like identifiers outrank incidental prose."""
    explicit = set()
    words = set()
    for m in _WORD.finditer(text):
        token = m[0]
        if token.lower() in _GENERIC or token.startswith("test_"):
            continue
        if "_" in token or token[1:] != token[1:].lower() or text.startswith("(", m.end()):
            explicit.add(token)
        words.add(token)
    keys = sorted(words, key=lambda s: (s not in explicit, -len(s), s))[:24]
    return {k: k.encode() for k in keys}, explicit


def _excerpt(lines, line):
    # Always include the anchor, even when an adjacent line is very long.
    selected = {}
    for n in sorted(
        range(max(1, line - _RADIUS), min(len(lines), line + _RADIUS) + 1),
        key=lambda n: abs(n - line),
    ):
        body = lines[n - 1]
        row = f"{n}: " + (body if len(body) <= 280 else body[:279] + "\N{HORIZONTAL ELLIPSIS}")
        if sum(len(s) + 1 for s in selected.values()) + len(row) <= 700:
            selected[n] = row
        else:
            break
    return "\n".join(selected[i] for i in sorted(selected))


def locate(
    files: dict[str, bytes], task: str, *, evidence: str = "", exclude=(), limit=3, general=False
) -> list[dict]:
    """Rank snapshot locations. exclude contains previously shown (path, 1-based line) pairs."""
    if limit <= 0:
        return []
    text = task[:6000] + "\n" + evidence[-3000:]
    pattern = _TEXT_FILE if general else _FILE
    paths = list(pattern.finditer(text))
    words, explicit = _query(text if general else pattern.sub(" ", text))
    if not (words or paths):
        return []
    names = defaultdict(list)
    source = {}
    freq = Counter()
    matches = {}
    for path, data in files.items():
        if (
            (not general and not production(path))
            or not re.fullmatch(r"[\w][\w./-]*", path)
            or b"\0" in data
        ):
            continue
        source[path] = data
        names[path.rsplit("/", 1)[-1]].append(path)
        hits = [w for w, key in words.items() if key in data or w in path]
        if hits:
            freq.update(hits)
            matches[path] = hits
    options = []
    named = set()
    sizes = {}
    for order, m in enumerate(paths):
        path = m[1].removeprefix("/job/").removeprefix("./")
        if path not in source and len(names.get(path, ())) == 1:
            path = names[path][0]
        if path not in source:
            continue
        if m[2]:
            n = int(m[2])
            if path not in sizes:
                sizes[path] = len(source[path].splitlines())
            if 0 < n <= sizes[path]:
                options.append((0, -order, path, n, "traceback"))
        else:
            named.add(path)
            matches.setdefault(path, [])

    # Cheap byte search above selects candidate files before tokenizing their lines.
    weights = {
        w: (1 + math.log(len(source) / f)) * (2 if w in explicit else 1) for w, f in freq.items()
    }

    def rank(path):
        return (path not in named, -sum(weights[w] for w in matches[path]), path)

    for path in sorted(matches, key=rank)[:24]:
        lines = source[path].decode("utf-8", "replace").splitlines()
        if not lines:
            continue
        hits = set(matches[path])
        stem = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        if path in named or stem in hits:
            first = next((i for i, row in enumerate(lines, 1) if _DEF.match(row)), 1)
            options.append((2 if path in named else 4, 0, path, first, "path"))
        for i, line in enumerate(lines, 1):
            if not hits or line.lstrip().startswith("#"):
                continue
            found = hits.intersection(_WORD.findall(line))
            if not found:
                continue
            decl = _DEF.match(line)
            score = sum(weights[w] for w in sorted(found))
            if decl and decl[1] in found:
                priority, reason = 1, "definition"
                score += weights[decl[1]]
            elif found & explicit or any(w + "(" in line for w in found):
                priority, reason = 3, "reference"
            elif len(found) > 1 or any(freq[w] == 1 and len(w) >= 5 for w in found):
                priority, reason = 5, "lexical"
            else:
                continue
            options.append((priority, -score, path, i, reason))
    blocked = defaultdict(list)
    for path, line in exclude:
        blocked[path].append(line)
    result = []
    for _, _, path, n, reason in sorted(options):
        if any(abs(n - i) <= 2 * _RADIUS for i in blocked[path]):
            continue
        lines = source[path].decode("utf-8", "replace").splitlines()
        result.append(dict(path=path, line=n, reason=reason, text=_excerpt(lines, n)))
        blocked[path].append(n)
        if len(result) == limit:
            break
    return result
