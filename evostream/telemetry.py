"""Summarize observable work for the proposer without executing or forwarding tool text."""

from __future__ import annotations

import math
import re

# Ignore only the duration field in a successful pytest summary. Preserve all other output,
# including counts, warnings, assertion messages and numbers printed by application code.
_SUMMARY = re.compile(
    r"^([ =]*[1-9][0-9]* passed(?:, [0-9]+ (?:warnings?|skipped|deselected))* in )"
    r"[0-9]+(?:\.[0-9]+)?s(?=[ =]*\r?$)",
    re.MULTILINE,
)
_PYTEST = re.compile(r"(?:^|[\s;&|/])pytest(?=\s|$)")
_FIELDS = {"first_edit_call", "last_edit_call", "progress_calls", "progress_chars"}


def execution_stats(trace):
    """Only adjacent successful checks can count. Statistics never authorize stopping."""
    events, bills = trace["events"], trace["receipts"]
    # The JSON protocol allows one action per reply. A malformed reply breaks alignment,
    # so omit per-check fees if we cannot map every shell event back to one request.
    aligned = (trace.get("policy") or {}).get("mode") == "json" and len(bills) == len(events) + int(
        trace["status"] == "Submitted"
    )
    previous = None
    checks = repeated = spent = command_chars = 0
    for i, event in enumerate(events):
        command = event.get("cmd", "")
        command_chars += len(command)
        current = None
        if _PYTEST.search(command):
            checks += 1
            if event["rc"] == 0:
                text, matches = _SUMMARY.subn(r"\1<time>", event.get("text", ""))
                if matches:
                    current = command, text
                    if current == previous:
                        repeated += 1
                        if aligned:
                            spent += bills[i]["units"]
        previous = current
    result = dict(
        command_chars=command_chars,
        pytest_commands=checks,
        repeated_passes=repeated,
        repeated_pass_fee=spent if aligned else None,
    )
    # Omit unavailable fields on historical traces. Do not infer a write from command text.
    for key, value in (trace.get("telemetry") or {}).items():
        if key in _FIELDS and type(value) is int and value >= 0:
            result[key] = value
    start, end = trace.get("started"), trace.get("ended")
    if isinstance(start, (int, float)) and isinstance(end, (int, float)):
        elapsed = (end - start) * 1000
        if math.isfinite(elapsed) and elapsed >= 0:
            result["elapsed_ms"] = round(elapsed)
    return result
