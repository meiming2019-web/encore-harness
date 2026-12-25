"""Online choice from receipts and *visible* checks. No task id, judge or reference input."""

from __future__ import annotations

import re
from pathlib import PurePosixPath

from .core import digest
from .sandbox import unpack


def public_tests(task, files):
    paths = []
    for s in re.findall(r"[\w./-]+\.py\b", task):
        s = s.removeprefix("/job/").removeprefix("./")
        if (
            s in files
            and (PurePosixPath(s).name.startswith("test_") or s.endswith("_test.py"))
            and s not in paths
        ):
            paths.append(s)
    return paths


def visible(trace, packed):
    """Re-run mentioned tests from pristine inputs plus production delta, never agent-modified tests."""
    files = unpack(packed)
    targets = public_tests(trace["task"]["task"], files)
    state = "visible" if targets else "unspecified"
    changed = trace["changes"]
    result = {"bucket": state, "fee": sum(b["units"] for b in trace["receipts"]), "tests": targets}
    if trace["status"] != "Submitted" or not changed:
        return dict(result, signal=False, reason="no patch")
    if not targets:
        return dict(result, signal=None, reason="no identified public check")
    from .grading import exercise, success

    files.update({k: v.encode() for k, v in changed.items()})
    outcome = exercise(files, targets)
    if outcome["rc"] not in (0, 1):
        return dict(result, signal=None, reason="unavailable", proof=digest(outcome))
    return dict(
        result,
        signal=success(outcome),
        reason="pre-change tests",
        proof=digest(outcome),
        passed=sum(s == "pass" for s in outcome["cases"].values()),
    )


def decide(actions, history, bucket, prior_fee):
    """Posterior expected visible success per yuan with one average fee as cold-start prior."""
    estimates = {}
    for key in actions:
        past = [r for r in history if r["arm"] == key and r["bucket"] == bucket]
        available = [r for r in past if r["signal"] is not None]
        probability = (1 + sum(r["signal"] for r in available)) / (2 + len(available))
        cost = (prior_fee + sum(r["fee"] for r in past)) / (1 + len(past))
        estimates[key] = dict(
            samples=len(past),
            known=len(available),
            probability=probability,
            fee=cost,
            score=probability / cost,
        )
    best = max(actions, key=lambda k: estimates[k]["score"])
    return dict(
        arm=best, estimates=estimates, bucket=bucket, history=digest(history), n=len(history)
    )
