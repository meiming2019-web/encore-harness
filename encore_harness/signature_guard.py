"""Best-effort call compatibility hints for edits. Never import or run workspace code."""

import ast
from collections import Counter
from pathlib import PurePosixPath

from encore_harness.engine.sandbox import production

_DEFINITIONS = (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)


def _definitions(body, owner=""):
    """Only compare unique, direct definitions with known binding conventions."""
    nodes = [n for n in body if isinstance(n, _DEFINITIONS)]
    counts = Counter(n.name for n in nodes)
    for node in nodes:
        if node.name.startswith("_") or counts[node.name] != 1:
            continue
        if isinstance(node, ast.ClassDef):
            if not owner and not node.decorator_list:
                yield from _definitions(node.body, node.name)
            continue
        binding = "instance" if owner else "function"
        if node.decorator_list:
            if not owner or len(node.decorator_list) != 1:
                continue
            binding = getattr(node.decorator_list[0], "id", None)
            if binding not in {"classmethod", "staticmethod"}:
                continue
        yield (owner, node.name, binding), node


def _shape(args, bound):
    positional = [p.arg for p in args.posonlyargs + args.args]
    if bound and len(positional) <= len(args.defaults):
        return None
    only = max(0, len(args.posonlyargs) - bound)
    positional = positional[bound:]
    required = len(positional) - len(args.defaults)
    keywords = set(positional[only:]) | {p.arg for p in args.kwonlyargs}
    mandatory = {p.arg for p, d in zip(args.kwonlyargs, args.kw_defaults, strict=True) if d is None}
    return positional, required, keywords, mandatory


def _risk(old, new, binding):
    bound = int(binding in {"instance", "classmethod"})
    previous, current = _shape(old, bound), _shape(new, bound)
    if not previous or not current:
        return None
    before, old_count, old_keys, old_required = previous
    after, new_count, new_keys, new_required = current
    positions = set(after)
    for index, name in enumerate(before):
        if index >= len(after):
            if not new.vararg:
                return f"positional argument {index + 1} is no longer accepted"
            break
        if name != after[index] and name in positions:
            return f"positional argument {index + 1} now binds to another parameter"
    if new_count > old_count or new_required - old_required:
        return "an argument is newly required"
    if not new.kwarg and old_keys - new_keys:
        return "a previously accepted keyword may be rejected"
    return None


def warnings(files: dict[str, bytes], changes: dict[str, str | None]) -> list[str]:
    """Bound parsing work and return only locations and risks, never source text."""
    result = []
    remaining = 512_000
    for path, text in changes.items():
        raw = files.get(path)
        if not isinstance(raw, bytes) or not isinstance(text, str) or not production(path):
            continue
        if any(p.startswith("_") and p != "__init__.py" for p in PurePosixPath(path).parts):
            continue
        if max(len(raw), len(text)) > 128_000:
            continue
        remaining -= len(raw) + len(text)
        if remaining < 0:
            break
        try:
            original = raw.decode("utf-8")
            if original == text:
                continue
            before = dict(_definitions(ast.parse(original).body))
            after = dict(_definitions(ast.parse(text).body))
        except (ValueError, SyntaxError, RecursionError, OverflowError):
            continue
        for key, node in after.items():
            if key not in before:
                continue
            risk = _risk(before[key].args, node.args, key[2])
            if risk:
                result.append(f"Public API at line {node.lineno}: {risk}. Check existing calls.")
                if len(result) == 3:
                    return result
    return result
