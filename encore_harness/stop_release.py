"""Promote or veto a *frozen* stop rule. This module never optimizes on validation data."""

from __future__ import annotations

import json
from importlib.resources import files

from encore_harness.engine.core import digest

from .admission import compare
from .stopping import fit, outcome

FULL = {"buy": False, "stop": []}
SUITE = {"buy": False, "stop": ["suite"]}


def paired(rows, policy):
    base = {r["task"]: outcome(r, FULL) for r in rows}
    proposed = {r["task"]: outcome(r, policy) for r in rows}
    if len(base) != len(rows):
        raise ValueError("duplicate validation tasks")
    return compare(base, proposed)


def audit(training, validation):
    """Fit once. The second set can only reject a policy. Never replace individual answers."""
    for field in ("task", "base", "trace", "repo"):
        left = {r[field] for r in training}
        right = {r[field] for r in validation}
        if not all(isinstance(k, str) and k for k in left | right) or left & right:
            raise ValueError("overlap or missing split identifier: " + field)
        if field != "repo" and (len(right) != len(validation) or len(left) != len(training)):
            raise ValueError("duplicate " + field)
    candidate = fit(training)
    return dict(
        training=candidate["training"],
        count=len(training),
        validation=digest(validation),
        validated=len(validation),
        candidate=candidate["policy"],
        candidate_gate=paired(validation, candidate["policy"]),
        control_gate=paired(validation, SUITE),
    )


def release_decision(summary):
    # A fallback that passes a test is still a fixed control. It must also survive
    # the separate archival stress test before it is offered as an opt-in shortcut.
    if summary["candidate_gate"]["eligible"]:
        return summary["candidate"], "learned"
    if summary["control_gate"]["eligible"] and summary.get("archive_gate", {}).get("eligible"):
        return SUITE, "fixed_control"
    return FULL, "continue"


def package(summary):
    policy, source = release_decision(summary)
    allow_repro = all(
        summary.get(k, {}).get("eligible") is True
        for k in ("repro_training", "repro_transfer", "repro_live")
    )
    return dict(
        reproduction=allow_repro,
        policy=policy,
        version=digest(policy),
        source=source,
        audit=summary,
        audit_hash=digest(summary),
    )


def released():
    result = json.loads(files("encore_harness").joinpath("guarded.json").read_text(encoding="utf8"))
    from .stopping import options

    if result != package(result["audit"]) or result["policy"] not in options():
        raise ValueError("invalid stop release")
    return result
