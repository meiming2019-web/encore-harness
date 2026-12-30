"""Read-only counters for a finished job. Never ship state, model text or raw receipts."""

from __future__ import annotations

import re

from . import choice, global_memory, loops
from .telemetry import execution_stats

COUNTS = ("history", "navigation", "experiences", "approved", "policies")
USAGE = ("calls", "input", "output", "cached", "uncached")
ACTIVITY = ("changed_files", "folds", "cache_kept", "duplicate_reads")
FLAGS = ("compared", "committed")
SIGNALS = ("pytest_commands", "repeated_passes", "command_chars", "progress_chars")
CONTEXT = (
    "calls",
    "raw_bytes",
    "sent_bytes",
    "folds",
    "folded_outputs",
    "cache_kept",
    "reference_calls",
)
REASONS = {
    "confirmed",
    "probation",
    "duplicate",
    "no_cues",
    "no_target",
    "no_support",
    "regression",
    "more_expensive",
    "cache_sensitive",
    "validate",
    "wait",
}


class Usage:
    """Count metered responses exactly once, including follow-up work."""

    def __init__(self):
        self._seen = set()
        self._input = self._output = self._cached = 0
        self._valid = True

    def record(self, bill):
        key = bill.get("key")
        if not isinstance(key, str) or not key or not bill.get("reply"):
            self._valid = False
            return
        if key in self._seen:
            return
        fields = _numbers(bill, ("input", "output", "cached"))
        if not fields or not fields["input"] or fields["cached"] > fields["input"]:
            self._valid = False
            return
        self._seen.add(key)
        self._input += fields["input"]
        self._output += fields["output"]
        self._cached += fields["cached"]

    def totals(self):
        if not self._valid or not self._seen:
            return None
        return dict(
            calls=len(self._seen),
            input=self._input,
            output=self._output,
            cached=self._cached,
            uncached=self._input - self._cached,
        )


def _numbers(row, fields):
    if isinstance(row, dict) and all(type(row.get(k)) is int and row[k] >= 0 for k in fields):
        return {k: row[k] for k in fields}
    return None


def _counts(state):
    entries = state.get("library", {}).get("entries", {})
    return dict(
        history=len(state["seen"]),
        navigation=sum(len(v) for v in state.get("navigation", {}).values()),
        experiences=len(entries),
        approved=sum(bool(choice.allowed(v)) for v in entries.values()),
        policies=len(state.get("trials", [])),
    )


def _version(value, size):
    if isinstance(value, str) and len(value) == size and re.fullmatch("[a-f0-9]+", value):
        return value[:12]
    return None


def _reason(value):
    return value if isinstance(value, str) and value in REASONS else None


def _edit_calls(row, limit):
    fields = _numbers(row, ("first_edit_call", "last_edit_call"))
    if fields and 0 < fields["first_edit_call"] <= fields["last_edit_call"] <= limit:
        return fields
    return dict(first_edit_call=None, last_edit_call=None)


def _signals(row):
    """Publish counts only. Never infer progress size from missing or malformed telemetry."""
    counts = _numbers(row, SIGNALS[:3])
    if not counts or counts["repeated_passes"] > max(0, counts["pytest_commands"] - 1):
        return None
    progress = _numbers(row, ("progress_chars",))
    return dict(**counts, progress_chars=progress["progress_chars"] if progress else None)


def _memory(row):
    """Keep line numbers only for a confirmed first suggestion, never file names."""
    counts = _numbers(row, ("eligible_votes", "candidates"))
    if not counts:
        return None
    if "global_rule" in row:
        if row["global_rule"] not in global_memory.FEATURES or counts["eligible_votes"]:
            return None
        counts["global_rule"] = row["global_rule"]
    flags = ("first_changed", "same_file")
    lines = ("static_line", "first_line")
    if all(row.get(k) is None for k in (*flags, *lines)):
        return dict(**counts, **dict.fromkeys((*flags, *lines)))
    positions = _numbers(row, lines)
    if not counts["candidates"] or not positions or not all(positions.values()):
        return None
    if not all(type(row.get(k)) is bool for k in flags):
        return None
    changed = not row["same_file"] or positions["first_line"] != positions["static_line"]
    if changed != row["first_changed"] or (
        changed
        and (
            not (counts["eligible_votes"] or counts.get("global_rule")) or counts["candidates"] < 2
        )
    ):
        return None
    return dict(**counts, **positions, first_changed=changed, same_file=row["same_file"])


def public_utility(row):
    """Publish only the decision and aggregate counters. Old reports stay unchanged."""
    counts = _numbers(row, ("pairs", "both_passed", "regressions", "learning_units"))
    if not counts or counts["both_passed"] + counts["regressions"] > counts["pairs"]:
        return {}
    decisions = ("withhold", "use", "suspend")
    reasons = (
        "collecting",
        "regression",
        "cost",
        "cache",
        "verified_savings",
        "unverified",
        "no_check",
        "duplicate",
        "unchanged",
        "unavailable",
        "other_trial",
        "layout_changed",
        "forwarded",
    )
    enums = dict(
        decision=decisions,
        reason=reasons,
        change=("file", "line", "none"),
        trial=("none", "paired", "skipped", "inconclusive"),
        next_decision=(*decisions, None),
    )
    horizon = row.get("break_even")
    if (
        any(row.get(k) not in allowed for k, allowed in enums.items())
        or type(row.get("saving_units")) is not int
        or (horizon is not None and (type(horizon) is not int or horizon <= 0))
    ):
        return {}
    return dict(
        navigation_utility=dict(
            **counts,
            **{k: row.get(k) for k in enums},
            saving_units=row["saving_units"],
            break_even=horizon,
        )
    )


def _context(row):
    counts = _numbers(row, CONTEXT)
    if not counts or not all(counts[k] for k in ("calls", "raw_bytes", "sent_bytes")):
        return None
    if (
        counts["folds"] + counts["cache_kept"] > counts["calls"]
        or counts["reference_calls"] > counts["calls"]
        or counts["folded_outputs"] < counts["folds"]
        or bool(counts["folded_outputs"]) != bool(counts["folds"])
    ):
        return None
    return counts


def _projection(notes, calls, folds, kept):
    """Count only the primary worker's complete, ordered sequence of measured projections."""
    if not calls or [r["call"] for r in notes] != list(range(1, calls + 1)):
        return None
    for note in notes:
        if not _numbers(note, ("raw_bytes", "sent_bytes", "folded")):
            return None
        if not note["raw_bytes"] or not note["sent_bytes"]:
            return None
    return _context(
        dict(
            calls=calls,
            raw_bytes=sum(r["raw_bytes"] for r in notes),
            sent_bytes=sum(r["sent_bytes"] for r in notes),
            folds=folds,
            folded_outputs=notes[-1]["folded"],
            cache_kept=kept,
            reference_calls=sum(bool(r.get("references")) for r in notes),
        )
    )


def report(before, after, event, trace, usage):
    """Snapshot the actual stream before and after commit. Never rerun a policy or verifier."""
    n = len(trace.get("receipts", []))
    notes = [
        note
        for note in trace.get("notes", [])
        if note.get("adapt") == "context" and 0 < note.get("call", 0) <= n
    ]
    reads = [
        (e["cmd"], e["text"])
        for e in trace.get("events", [])
        if e["rc"] == 0 and loops.probe(e["cmd"])
    ]
    committed = event.get("learning_committed") is True
    folds = sum(r["decision"] in ("compact", "pressure") for r in notes)
    kept = (
        sum(
            r["decision"] == "append"
            and r.get("candidate_tokens", 0) > 0
            and r.get("refill_units", 0) >= r.get("saving_units", 0) > 0
            for r in notes
        )
        if trace.get("policy", {}).get("context", "economic") == "economic"
        else 0
    )
    return dict(
        **public_utility(event.get("navigation_utility")),
        before=_counts(before),
        after=_counts(after if committed else before),
        usage=usage.totals(),
        signals=_signals(execution_stats(trace))
        if "events" in trace and "receipts" in trace
        else None,
        policy=_version(event.get("version"), 64),
        next_policy=_version(event.get("learning", {}).get("next_version"), 64)
        if committed
        else None,
        policy_reason=_reason(event.get("routing", {}).get("reason")),
        compared=bool(event.get("shadow", {}).get("trace")),
        committed=committed,
        changed_files=len(trace["changes"]),
        folds=folds,
        cache_kept=kept,
        context=_projection(notes, n, folds, kept),
        memory=_memory(trace.get("navigation", {}).get("initial")),
        duplicate_reads=len(reads) - len(set(reads)),
        **_edit_calls(trace.get("telemetry"), n),
    )


def public(row):
    """Whitelist the nested CLI result at the browser boundary."""
    counts = _numbers(row, ACTIVITY)
    if not counts or not all(type(row.get(k)) is bool for k in FLAGS):
        return None
    before, after = (_numbers(row.get(k), COUNTS) for k in ("before", "after"))
    if not before or not after:
        return None
    usage = _numbers(row.get("usage"), USAGE)
    if usage and (not usage["calls"] or usage["cached"] + usage["uncached"] != usage["input"]):
        usage = None
    return dict(
        **counts,
        **public_utility(row.get("navigation_utility")),
        before=before,
        after=after,
        usage=usage,
        signals=_signals(row.get("signals")),
        context=_context(row.get("context")),
        memory=_memory(row.get("memory")),
        compared=row["compared"],
        committed=row["committed"],
        policy=_version(row.get("policy"), 12),
        next_policy=_version(row.get("next_policy"), 12),
        policy_reason=_reason(row.get("policy_reason")),
        **_edit_calls(row, usage["calls"] if usage else 0),
    )


def series(reports):
    """Summarize completed parts in a shared stream. Never claim a partial usage total."""
    parts = [r.get("insights") for r in reports]
    if not parts or not all(parts):
        return None
    usage = None
    if all(p["usage"] for p in parts):
        usage = {k: sum(p["usage"][k] for p in parts) for k in USAGE}
    signals = None
    if all(p.get("signals") for p in parts):
        signals = {
            k: sum(p["signals"][k] for p in parts)
            if all(p["signals"][k] is not None for p in parts)
            else None
            for k in SIGNALS
        }
    return dict(
        before=parts[0]["before"],
        after=parts[-1]["after"],
        usage=usage,
        signals=signals,
        policy=parts[-1]["policy"],
        next_policy=parts[-1]["next_policy"],
        policy_reason=parts[-1]["policy_reason"],
        first_edit_call=None,
        last_edit_call=None,
        **{k: sum(p[k] for p in parts) for k in ACTIVITY},
        **{k: any(p[k] for p in parts) for k in FLAGS},
    )
