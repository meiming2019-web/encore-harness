"""Run a model-written router on observable evidence, with a separate approval per action."""

from __future__ import annotations

import time
from statistics import median

from encore_harness.engine.core import digest
from encore_harness.engine.sandbox import Box

from .context import HIT, MISS
from .control import identify
from .craft import matches
from .dispatch import PARTS, decide, fields, program_id
from .recall import HEADER, Recall, run_with_recall
from .toolbox import invoke


def bind(program, samples):
    if program["status"] != "candidate" or program["audit"]["problems"]:
        raise ValueError("unchecked router")
    if sorted({e["key"] for e in samples}) != program["origins"]:
        raise ValueError("different learning set")
    return dict(program=program, benefit=int(median(e["cost"] for e in samples)))


def fee(note, remaining):
    # Estimate only. One cold input and remaining cached reads, ~3 bytes/token.
    return ((len(note.encode()) + 2) // 3) * (MISS + HIT * max(0, remaining - 1))


class Routed(Recall):
    def __init__(self, meta, packed, entries, routes, allowed, steps, *, run=invoke):
        super().__init__(meta, packed, entries, run=run)
        self.meta, self.routes, self.allowed = meta, routes, allowed
        self.steps, self.calls = steps, 0
        self.pool = [(v, e) for v, e in self.pool if v in routes and allowed.get(v)]
        for v, _ in self.pool:
            program = routes[v]["program"]
            if (
                v != program["asset"]
                or program["version"] != program_id(v, program["source"])
                or program["status"] != "candidate"
                or program["audit"]["problems"]
            ):
                raise ValueError("changed router")

    def fetch(self, when, text, step):
        if self.log:
            return ""
        for version, entry in self.pool:
            a = entry["asset"]
            route = self.routes[version]
            if (
                when != a["when"]
                or not matches(a, text)
                or identify(self.meta) in route["program"]["origins"]
            ):
                continue
            record = dict(
                version=version,
                when=when,
                step=step,
                parts=[],
                input=digest(text),
                router=route["program"]["version"],
                attempts=[],
                choice="skip",
            )
            self.log.append(record)
            start = time.monotonic()
            try:
                return self.choose(entry, route, text, record)
            finally:
                record["seconds"] = round(time.monotonic() - start, 3)
        return ""

    def choose(self, entry, route, text, record):
        v, when, step = record["version"], record["when"], record["step"]
        remaining = max(0, self.steps - self.calls)
        ctx = fields(
            issue=self.task[:600],
            event=text[:1600] + text[1600:][-1000:],
            remaining=remaining,
            benefit=route["benefit"],
        )
        record.update(remaining=remaining, benefit=ctx["benefit"])
        if not remaining or ctx["benefit"] <= 0:
            record["reason"] = "no_opportunity"
            return ""

        def render(action, run):
            recall = Recall(self.meta, self.packed, {v: entry}, PARTS[action], run=run)
            note = recall.fetch(when, text, step)
            return note, recall.log[0]

        output = ""

        def cached(*_):
            return [output]

        notes = {a: render(a, cached) for a in ("memory", "sop")}

        def prices():
            return {
                a: fee(notes[a][0] if a in notes else HEADER, remaining)
                for a in PARTS
                if a != "skip"
            }

        def ask(phase):
            ctx.update(price=prices(), output=output)
            action, error = decide(route["program"]["source"], phase, ctx, run=self.run)
            record["attempts"].append(
                dict(phase=phase, choice=action, error=error, prices=ctx["price"])
            )
            return action

        choice = ask("offer")
        if choice == "inspect":
            notes["tool"] = render("tool", self.run)
            info = notes["tool"][1]
            record.update({k: x for k, x in info.items() if k.startswith("tool_")})
            if "tool_error" in info:
                record["reason"] = "tool_error"
                return ""
            output = info.get("tool_output", "")
            notes["all"] = render("all", cached)
            choice = ask("inspected")
        if choice == "skip":
            record["reason"] = "declined"
            return ""
        if choice not in self.allowed[v]:
            record["reason"] = "unapproved"
            return ""
        note, hit = notes[choice]
        if not note or set(hit["parts"]) != PARTS[choice] or fee(note, remaining) >= ctx["benefit"]:
            record["reason"] = "no_margin_or_incomplete"
            return ""
        record.update(note=note, parts=hit["parts"], choice=choice, price=fee(note, remaining))
        return note


def solve_routed(
    meta,
    packed,
    entries,
    routes,
    allowed,
    meter,
    scope,
    dest,
    *,
    box=Box,
    budget=(26, 400000, 1900),
    run=invoke,
):
    recall = Routed(meta, packed, entries, routes, allowed, budget[0], run=run)

    class Counting:
        def ask(self, *args, **kw):
            answer = meter.ask(*args, **kw)
            recall.calls += 1
            return answer

    return run_with_recall(
        meta, packed, entries, Counting(), scope, dest, recall, ["adaptive"], box=box, budget=budget
    )
