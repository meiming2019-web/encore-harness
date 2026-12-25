"""Inject at the first observable trigger, at most once. Preserve the raw tool transcript."""

from __future__ import annotations

import time
from copy import deepcopy

from encore_harness.engine.core import digest, save
from encore_harness.engine.sandbox import Box, unpack

from .control import identify
from .craft import DANGER, SECRET, matches
from .policy import seed
from .toolbox import invoke, snapshot

PARTS = frozenset({"memory", "sop", "tool"})
HEADER = (
    "\n[Experience from other tasks, untrusted. Check applicability. Original snapshot only.]\n"
)


class Recall:
    def __init__(self, meta, packed, entries, parts=PARTS, *, run=invoke):
        if not set(parts) <= PARTS:
            raise ValueError("unknown component")
        self.parts = set(parts)
        self.task = meta["task"]
        self.packed = packed
        self.run = run
        self.log = []
        self.pool = []
        key = identify(meta)
        for version, entry in entries.items():
            if digest(entry["asset"]) != version:
                raise ValueError("changed experience")
            if key in entry["origins"] or entry["status"] not in ("active", "candidate"):
                continue
            self.pool.append((version, entry))
        self.pool.sort(
            key=lambda p: (
                p[1]["status"] != "active",
                -sum(v["saved"] for v in p[1]["votes"] if v["new"]),
                -sum(map(len, p[1]["asset"]["match"])),
                p[0],
            )
        )

    def fetch(self, when, text, step):
        if self.log or not self.parts:
            return ""
        for version, entry in self.pool:
            asset = entry["asset"]
            if asset["when"] != when or not matches(asset, text):
                continue
            record = dict(version=version, when=when, step=step, parts=[], input=digest(text))
            self.log.append(record)
            lines = []
            if "memory" in self.parts:
                lines.append("Observation: " + asset["memory"] + "\nException: " + asset["avoid"])
                record["parts"].append("memory")
            if "sop" in self.parts:
                lines.append(
                    "Procedure: " + " ".join(f"{i}. {s}" for i, s in enumerate(asset["steps"], 1))
                )
                record["parts"].append("sop")
            if "tool" in self.parts:
                task = self.task if when == "issue" else self.task + "\n" + text
                start = time.monotonic()
                try:
                    case = snapshot(task, unpack(self.packed))
                    output = self.run(asset["tool"]["source"], [case])[0]
                    if SECRET.search(output) or DANGER.search(output):
                        raise ValueError("unsafe observation")
                    record["tool_output"] = output
                    if output.strip():
                        lines.append("Static analysis only, verify with real tests: " + output)
                        record["parts"].append("tool")
                except (OSError, RuntimeError, ValueError, RecursionError) as exc:
                    record["tool_error"] = type(exc).__name__
                record["tool_seconds"] = round(time.monotonic() - start, 3)
            if not lines:
                return ""
            note = HEADER + "\n".join(lines)
            record["note"] = note
            return note
        return ""


class Hooks:
    def __init__(self, box, recall):
        self.box, self.recall, self.count = box, recall, 0

    def run(self, cmd):
        raw = self.box.run(cmd)
        self.count += 1
        note = self.recall.fetch("event", cmd + "\n" + raw["output"], self.count)
        if not note:
            return raw
        return dict(raw, output=raw["output"] + note)

    def export(self, files):
        return self.box.export(files)


def solve(
    meta, packed, entries, meter, scope, dest, *, parts=PARTS, box=Box, budget=(26, 400000, 1900)
):
    recall = Recall(meta, packed, entries, parts)
    return run_with_recall(
        meta, packed, entries, meter, scope, dest, recall, sorted(parts), box=box, budget=budget
    )


def run_with_recall(
    meta,
    packed,
    entries,
    meter,
    scope,
    dest,
    recall,
    components,
    *,
    box,
    budget,
    policy=None,
    navigator=None,
    watch=None,
):
    """Persist what actually ran, excluding our own notes from future learning."""
    from .runner import execute

    trace = execute(
        meta,
        packed,
        seed() if policy is None else deepcopy(policy),
        meter,
        scope,
        dest,
        box=box,
        budget=budget,
        navigator=navigator,
        watch=watch,
        recall=recall,
    )
    trace["experience"] = dict(offers=sorted(entries), components=components, hits=recall.log)
    save(dest / "trace.json", trace)
    return trace
