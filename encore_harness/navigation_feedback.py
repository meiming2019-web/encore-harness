"""Feedback for the optional navigation mode, without a separate model call."""

from __future__ import annotations

import subprocess

from encore_harness.engine.core import digest

from . import joint, navigation
from .applicability import fingerprint


def verified(navigator, trace, repro_file):
    if trace["status"] != "Submitted" or not trace["changes"]:
        return "unfinished"
    report = trace.get("budget_check")
    if "budget_check" in trace:
        final = (report or {}).get("final") or {}
        if (
            final.get("patch") != digest(trace["changes"])
            or final.get("restored") is not False
            or final.get("status") != "Submitted"
        ):
            return "unverified"
        return final.get("signal", "unverified")
    try:
        check = (
            joint.Reproduction(navigator.task, navigator.files, *repro_file)
            if repro_file
            else joint.RepositoryCheck(navigator.task, navigator.files)
        )
        if not check.ready:
            return "no_stable_failure"
        return check.evaluate(trace["changes"])["signal"]
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        return "unavailable"


def feedback(updated, event, trace, navigator, bucket, repro_file, *, checked_signal=None):
    """Persist only votes. An interrupted attempt earns neither a vote nor a seen key."""
    memory = updated.get("navigation", {}).get(bucket, {})
    key = fingerprint(navigator.task)
    signal = (
        "duplicate" if key in memory else checked_signal or verified(navigator, trace, repro_file)
    )
    result = navigation.learn(
        memory, navigator.task, navigator.files, navigator.rows, trace, signal
    )
    event["navigation"] = dict(
        verification=signal,
        outcome=result,
        memory=digest(memory),
        actions=navigator.log,
        bucket=bucket,
    )
    if result == "recorded":
        updated.setdefault("navigation", {})[bucket] = memory
    if trace["status"] != "PaymentRequired" and (
        result == "recorded" or event["decision"] != "duplicate"
    ):
        if key not in updated["seen"]:
            updated["seen"].append(key)
        updated["chain"] = digest(event)
    return dict(
        navigation_feedback=result,
        navigation_signal=signal,
        next_navigation_examples=len(memory),
        next_navigation_weights=navigation.weights(memory),
    )
