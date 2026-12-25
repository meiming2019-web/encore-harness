"""Fit a finite stopping policy to paired development trajectories. Prices are in 1e-8 CNY."""

from __future__ import annotations

import itertools
import re

from encore_harness.engine.core import digest

from .admission import compare

EMPTY = digest({})
STATES = ("edit", "suite", "example")
FAIL = re.compile(
    r"Traceback \(most recent call last\)|\b\w*(?:Error|Exception):|\b[1-9]\d* (?:failed|errors?)\b|no tests ran|^FAILED\b|^ERROR\b",
    re.M,
)
PASS = re.compile(r"\b[1-9]\d* passed\b|Ran [1-9]\d* tests?.*?\n\s*OK\b", re.S)


def event_kind(cmd, rc, text):
    """Classify only the observed command. Exit 0 alone is never enough."""
    if rc or FAIL.search(text):
        return "failure"
    if re.search(r"\b(pytest|unittest|runtests)\b", cmd) and PASS.search(text):
        return "suite"
    if (
        re.search(r"\bpython3?\b", cmd)
        and re.search(r"\bassert\s+", cmd)
        and not re.search(
            r"\b(?:open|write_text|write_bytes|exec|eval)\s*\(|\b(?:pytest|unittest)\b", cmd
        )
    ):
        return "example"
    return "other"


def event(step, patch, previous, kind, legacy, failed):
    updated = patch != previous
    blocked = kind == "failure" or (failed and not updated)
    stage = "edit" if updated else kind
    return dict(step=step, patch=patch, stage=stage, blocked=blocked, legacy=legacy)


def decide(policy, point, signal=None):
    """Return a candidate patch only. Confidence and usefulness of further work are distinct."""
    if point["patch"] == EMPTY or point["blocked"] or point["legacy"] == "regression":
        return "continue"
    if signal in ("regression", "still_red", "unstable"):
        return "continue"
    if policy["buy"] and signal == "confirmed":
        return "stop"
    if point["legacy"] == "preserved" and point["stage"] in policy["stop"]:
        return "stop"
    return "continue"


def replay(record, policy):
    charge = 0
    tests = record["witness"]
    signals = {x["patch"]: x["signal"] for x in tests["samples"]}
    steps = record["steps"]
    for point in record["events"]:
        if policy["buy"]:
            charge = tests.get("bill", {}).get("units", 0)
        signal = signals.get(point["patch"]) if policy["buy"] else None
        if decide(policy, point, signal) == "stop":
            return dict(
                step=point["step"],
                patch=point["patch"],
                why="confirmed" if signal == "confirmed" else point["stage"],
                units=sum(steps[: point["step"]]) + charge,
                probe=charge,
            )
    return dict(
        step=len(steps),
        patch=record["final"],
        why="finish",
        units=sum(steps) + charge,
        probe=charge,
    )


def outcome(row, policy):
    decision = replay(row, policy)
    key = decision["patch"]
    return dict(
        accepted=row["verdicts"][key]["ok"] if key != EMPTY else False,
        submitted=key != EMPTY,
        cost=decision["units"],
    )


def options():
    return [
        dict(buy=buy, stop=list(stages))
        for buy in (False, True)
        for n in range(len(STATES) + 1)
        for stages in itertools.combinations(STATES, n)
    ]


def fit(samples):
    if len({r["task"] for r in samples}) != len(samples) or len(samples) < 2:
        raise ValueError("Distinct, paired development cases required")
    for r in samples:
        if not r["steps"] or any(type(x) is not int or x < 0 for x in r["steps"]):
            raise ValueError("invalid spend")
        prior = 0
        for e in r["events"]:
            if not prior < e["step"] <= len(r["steps"]) or e["patch"] not in r["verdicts"]:
                raise ValueError("incomplete development path")
            prior = e["step"]
        if r["events"] and not r["witness"].get("bill"):
            raise ValueError("missing probe price")
    policies = options()
    reference = {r["task"]: outcome(r, policies[0]) for r in samples}
    rows = []
    for p in policies:
        got = {r["task"]: outcome(r, p) for r in samples}
        results = compare(reference, got)
        rows.append(dict(policy=p, **results))
    valid = [r for i, r in enumerate(rows) if not i or r["eligible"]]
    winner = min(
        valid,
        key=lambda r: (
            -r["accepted"],
            r["wrong"],
            r["units"],
            len(r["policy"]["stop"]),
            r["policy"]["buy"],
        ),
    )
    p = winner["policy"]
    return dict(
        policy=p, version=digest(p), training=digest(samples), count=len(samples), search=rows
    )
