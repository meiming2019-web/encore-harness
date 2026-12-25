"""A constrained policy language. Only numeric telemetry goes into reflection."""

from __future__ import annotations

import json
from collections import Counter

from encore_harness.engine.cli import release
from encore_harness.engine.core import digest, encode

from .context import HIT, MISS
from .telemetry import execution_stats

OPTIONS = {
    "context": ["economic", "append", "compact"],
    "guide": ["off", "loop", "phase"],
    "prefetch": ["symbol", "stack", "off"],
    "errors": ["tail", "balanced"],
    "dedup": [True, False],
    "widen": [True, False],
}
RANGES = {"window": (512, 6000), "radius": (4, 40), "retain": (1, 8)}
# Only these human-reviewed operations can be composed into a new runtime skill.
OPS = {
    "repro": "Reproduce the reported behavior using a small targeted example.",
    "symbol": "Search for the precise definition and inspect its callers.",
    "frame": "Use the deepest relevant source frame and inspect only its local block.",
    "batch": "Group independent focused reads into one command.",
    "contrast": "Check a working case beside the failing one before editing.",
    "progress": "When evidence repeats without a source change, switch probes.",
    "edit": "Make the smallest complete production change consistent with the task.",
    "verify": "Test the affected behavior and check for regressions.",
    "submit": "After verification submit promptly, without unrelated exploration.",
}


def seed():
    return {**release()["policy"], "context": "economic", "dedup": True, "recipe": []}


def identity(p):
    return digest({k: v for k, v in p.items() if k != "name"})


def mutate(parent, edits):
    if type(edits) is not dict or not edits:
        raise ValueError("empty mutation")
    candidate = parent.copy()
    for key, value in edits.items():
        if key in OPTIONS:
            if type(value) is not type(OPTIONS[key][0]) or value not in OPTIONS[key]:
                raise ValueError("invalid choice")
        elif key in RANGES:
            lo, hi = RANGES[key]
            if type(value) is not int or not lo <= value <= hi:
                raise ValueError("invalid range")
        elif key == "recipe":
            if (
                type(value) is not list
                or not all(type(v) is str and v in OPS for v in value)
                or len(value) != len(set(value))
                or value[-3:] != ["edit", "verify", "submit"]
            ):
                raise ValueError("invalid recipe")
            candidate["skill"] = " ".join(OPS[x] for x in value)
        else:
            raise ValueError("unapproved field")
        candidate[key] = value
    if identity(candidate) == identity(parent):
        raise ValueError("no change")
    candidate["name"] = "online-" + identity(candidate)[:12]
    return candidate


def compact(trace, signal):
    bills = trace["receipts"]
    notes = Counter(n["adapt"] for n in trace["notes"])
    repeated = {x["call"] for x in trace["notes"] if x["adapt"] == "repeat"}
    controls = Counter(n["decision"] for n in trace["notes"] if n["adapt"] == "context")
    fee = sum(b["units"] for b in bills)
    potential = prior = 0
    for i, b in enumerate(bills, 1):
        overlap = min(prior, b["input"])
        broken = max(0, overlap - b["cached"]) * (MISS - HIT)
        potential += b["units"] if i in repeated else min(b["units"], broken)
        prior = b["input"]
    return dict(
        visible=signal,
        submitted=trace["status"] == "Submitted",
        files=len(trace["changes"]),
        calls=len(bills),
        error_calls=sum(e["rc"] != 0 for e in trace["events"]),
        repeated=len(repeated),
        dedup=notes["dedup"],
        appends=controls["append"],
        compact=controls["compact"],
        pressure=controls["pressure"],
        input=sum(b["input"] for b in bills),
        cached=sum(b["cached"] for b in bills),
        output=sum(b["output"] for b in bills),
        fee=fee,
        opportunity=fee if signal is False else potential,
        **execution_stats(trace),
    )


SYSTEM = """Propose a reusable execution policy for a fixed coding agent using only this telemetry.
Infer the hypothesis yourself. Preserve verified task completion, reduce total fees including
uncached input and output. Prefer a simple change tied to observed waste. Opening an old
prefix loses cheap cache hits. Avoid previous rejected mutations. No code, names, task data
or instructions outside the schema. Reply with JSON {"reason":"short explanation","edits":{...}}.
Only supply changed fields, using exact keys. An optional recipe is an ordered list of distinct
operation names ending in edit, verify, submit. The empty incumbent recipe denotes the original
fixed skill. "economic" compares savings to prefix refill cost, "append" keeps old results
except under pressure, "compact" shortens every eligible old result. Unverified is not success.
Compare submitted, visibly verified changes with failed or unfinished work. A null visible
signal means unknown. Check first and last edit calls and repeated_passes (adjacent identical
successful pytest checks ignoring only elapsed time). repeated_pass_fee covers those requests,
not guaranteed savings. Progress and command sizes are characters, not tokens. A shorter reply
can lead to extra calls. Keep explicit submission and regression checks. Never infer correctness
from a repeated test, or force an edit by a fixed step. Missing measurements are unknown.
All price fields are in hundredths of a micro-yuan. The opportunity estimate is only a proxy."""


def request(state):
    current = state["current"]
    locked = set(state.get("locked_fields", ()))
    fields = sorted((OPTIONS.keys() | RANGES.keys() | {"recipe"}) - locked)
    body = dict(
        policy={k: current[k] for k in fields},
        skill=current["skill"],
        options={k: v for k, v in OPTIONS.items() if k not in locked},
        ranges={k: v for k, v in RANGES.items() if k not in locked},
        operations=OPS,
        price=dict(hit=HIT, miss=MISS, output=400),
        observations=state["recent"],
        outcomes=state["outcomes"][-5:],
    )
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": encode(body)}]


def propose(state, meter, scope):
    messages = request(state)
    # Conservative byte estimate before the first observed reflection receipt.
    estimate = state["proposal_cost"] or (len(encode(messages).encode()) * MISS + 400 * 384)
    if state["credit"] < estimate:
        return dict(event="defer", credit=state["credit"], forecast=estimate)
    response, bill = meter.ask(scope, messages, limit=384)
    state["proposal_cost"] = bill["units"]
    state["credit"] = 0
    record = dict(
        event="propose", receipt=bill, source=digest(messages), parent=identity(state["current"])
    )
    try:
        item = json.loads(response["content"])
        if (
            type(item) is not dict
            or set(item) != {"edits", "reason"}
            or not isinstance(item["reason"], str)
        ):
            raise ValueError("invalid proposal")
        if set(state.get("locked_fields", ())).intersection(item["edits"]):
            raise ValueError("field controlled by navigation")
        child = mutate(state["current"], item["edits"])
        version = identity(child)
        if version in state["retired"] or version in state["seen_versions"]:
            raise ValueError("previous version")
    except (KeyError, TypeError, ValueError) as exc:
        return dict(record, event="invalid", error=type(exc).__name__)
    state["seen_versions"].append(version)
    state["pending"] = dict(
        child=child, edits=item["edits"], origin=scope, cost=bill["units"], votes=[]
    )
    # Never splice model commentary into a worker prompt, history or later proposals.
    return dict(record, version=version, edits=item["edits"], reason=item["reason"][:500])
