"""Invalidate a local file preference when its Python implementation moves.

Only hashes of paths and qualified declaration names survive. Never import
repository modules, use the answer to the current task or expire unrelated files.
"""

from __future__ import annotations

import ast
import re
import warnings
from pathlib import PurePosixPath

from .engine.core import digest
from .engine.sandbox import production


def _hash(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def valid(mark):
    if not isinstance(mark, dict) or set(mark) != {"symbols", "edited"}:
        return False
    for items in mark.values():
        if not isinstance(items, list) or not all(map(_hash, items)) or items != sorted(set(items)):
            return False
    return bool(mark["symbols"]) and set(mark["edited"]).issubset(mark["symbols"])


def valid_update(edits):
    return isinstance(edits, dict) and all(_hash(k) and valid(v) for k, v in edits.items())


def declarations(raw, *, bodies=False):
    """Ignore line numbers and comments. A method edit also touches its class."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(raw.decode("utf-8-sig"))
        result = {}

        def visit(nodes, prefix=""):
            for node in nodes:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    name = prefix + node.name
                    result[digest(name)] = digest(ast.dump(node)) if bodies else None
                    if isinstance(node, ast.ClassDef):
                        visit(node.body, name + ".")

        visit(tree.body)
        return result
    except (ValueError, RecursionError, SyntaxError):
        return None


def anchor(old, new):
    before = declarations(old, bodies=True)
    after = declarations(new, bodies=True)
    if before is None or not after:
        return None
    # Anchor only declarations present before the fix as well. A future
    # checkout may still be at the original commit, without the proposed patch.
    common = before.keys() & after.keys()
    if not common:
        return None
    return dict(symbols=sorted(common), edited=sorted(k for k in common if before[k] != after[k]))


def _found_elsewhere(files, path, missing):
    if missing:
        for name, raw in files.items():
            if name != path and production(name):
                symbols = declarations(raw)
                if symbols and missing.intersection(symbols):
                    return True
    return False


def check(files, path, prior):
    if path not in files:
        return "missing_file"
    current = declarations(files[path])
    if current is None:
        return "unreadable"
    if current.keys().isdisjoint(prior["symbols"]):
        return "replaced_file"
    missing = set(prior["edited"]) - current.keys()
    if _found_elsewhere(files, path, missing):
        return "moved_declaration"
    return "retained"


def reason(state, bucket, nav):
    if not nav.queue:
        return None
    path = nav.queue[0]["path"]
    layout = state.get("navigation_layout", {})
    records = layout.get(bucket, {}) if isinstance(layout, dict) else None
    if not isinstance(records, dict):
        return "unavailable"
    key = digest(path)
    if key not in records:
        return None
    prior = records[key]
    if not valid(prior):
        return "unavailable"
    status = check(nav.files, path, prior)
    if status == "retained":
        return None
    return "unavailable" if status == "unreadable" else "layout_changed"


def _forwarder(raw, path):
    """Recognize one explicit local re-export, never execute import statements."""
    try:
        nodes = ast.parse(raw.decode("utf-8-sig")).body
    except (ValueError, RecursionError, SyntaxError):
        return None
    exports = set()
    dest = None
    for node in nodes:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            continue
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == "__all__"
            and isinstance(node.value, (ast.List, ast.Tuple))
            and all(isinstance(item, ast.Constant) for item in node.value.elts)
        ):
            continue
        if not isinstance(node, ast.ImportFrom) or node.level != 1 or not node.module:
            return None
        module = node.module.replace(".", "/")
        target = str(PurePosixPath(path).parent / (module + ".py"))
        if dest and target != dest:
            return None
        dest = target
        for alias in node.names:
            if alias.name == "*" or alias.asname not in (None, alias.name):
                return None
            exports.add(digest(alias.name))
    return (dest, exports) if dest else None


def redirect(state, bucket, nav):
    """Follow a verified module's move only to a current search candidate."""
    old = nav.queue[0]["path"]
    if old not in nav.files or not (link := _forwarder(nav.files[old], old)):
        return False
    target, exports = link
    records = state["navigation_layout"][bucket]
    prior = records[digest(old)]
    if target == old or not production(target) or target not in nav.files:
        return False
    if target.removesuffix(".py") + "/__init__.py" in nav.files:
        return False
    # A re-export of an unrelated helper does not identify the moved repair.
    known = exports.intersection(prior["symbols"])
    if known.isdisjoint(prior["edited"]):
        return False
    symbols = declarations(nav.files[target])
    if not symbols or not known.issubset(symbols):
        return False
    # A split module may still re-export unrelated helpers. Refuse to
    # redirect if the edited declarations are now in a different module.
    if _found_elsewhere(nav.files, target, set(prior["edited"]) - symbols.keys()):
        return False
    key = digest(target)
    if key in records and (
        not valid(records[key]) or check(nav.files, target, records[key]) != "retained"
    ):
        return False
    row = next((r for r in nav.rows if r["path"] == target), None)
    if row is None or row == nav.rows[0]:
        return False
    nav.queue = [row, *(r for r in nav.queue if r != row and r["path"] != old)]
    nav.redirected_from = old
    return True


def remember(state, event, files, trace, bucket):
    """A new verified edit can refresh its own path. Keep the old journal immutable."""
    nav = event.get("navigation", {})
    if nav.get("verification") != "reproduced_and_fixed" or nav.get("outcome") != "recorded":
        return
    layout = state.get("navigation_layout", {})
    records = layout.get(bucket, {}) if isinstance(layout, dict) else None
    if not isinstance(records, dict):
        return
    changes = {}
    for path, body in trace["changes"].items():
        if not production(path) or path not in files or not isinstance(body, str):
            continue
        raw = body.encode()
        if raw != files[path] and (mark := anchor(files[path], raw)):
            key = digest(path)
            prior = records.get(key)
            if valid(prior):
                # A second repair in the same file should not erase evidence
                # for a different declaration that still exists there.
                edited = set(prior["edited"]) | set(mark["edited"])
                mark["edited"] = sorted(edited.intersection(mark["symbols"]))
            changes[key] = mark
    if changes:
        state.setdefault("navigation_layout", {}).setdefault(bucket, {}).update(changes)
        event["layout_update"] = changes
