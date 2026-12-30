"""Decide when verified local file-selection clues deserve their running cost.

A localization vote proposes a ranking. Only paired repairs earn deployment.
State is scoped by the repository stream, worker settings and observable change.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass

from . import joint, navigation, navigation_layout
from .applicability import fingerprint
from .engine.core import MODEL, digest
from .engine.sandbox import production

PROTOCOL = "local-ranking-utility-v1"
GREEN = "reproduced_and_fixed"
RED = "still_failing"
ERRORS = (OSError, RuntimeError, ValueError, subprocess.SubprocessError)


def profile(nav):
    """Classify a change before either worker runs, without names, lines or answers."""
    if not nav.rows:
        return None
    old, new = navigation.order(nav.rows, {})[0], nav.queue[0]
    if (old["path"], old["line"]) == (new["path"], new["line"]):
        return None
    return dict(
        change="line" if old["path"] == new["path"] else "file",
        production=[production(old["path"]), production(new["path"])],
        added=sorted(set(new["features"]) - set(old["features"])),
        removed=sorted(set(old["features"]) - set(new["features"])),
    )


def _without_best(values):
    return sum(values) - max(values, default=0)


def assess(history):
    """Use only past results. Never credit a cheaper failure or a cache-only gain."""
    rows = list(history.values())
    pairs = [v for v in rows if v["trial"] == "paired"]
    wins = [v for v in pairs if v["old"] and v["new"]]
    regressions = sum(v["old"] and not v["new"] for v in pairs)
    learning = sum(v["extra"] for v in rows)
    result = dict(
        pairs=len(pairs),
        both_passed=len(wins),
        regressions=regressions,
        saving_units=sum(v["saved"] for v in wins),
        learning_units=learning,
        break_even=None,
    )

    def choice(reason, decision="withhold"):
        return dict(**result, decision=decision, reason=reason)

    if regressions:
        return choice("regression", "suspend")
    if any(v.get("paused") or v.get("incomplete") for v in rows):
        return choice("unverified", "suspend")
    if len(wins) < 2:
        if any(v["trial"] == "inconclusive" for v in rows):
            return choice("unverified")
        if any(min(v["saved"], v["normalized"]) <= 0 for v in wins):
            return choice("cost")
        if any(v["cold"] <= 0 for v in wins):
            return choice("cache")
        return choice("collecting")

    def robust(field):
        return _without_best(
            [v[field] if v["old"] and v["new"] else min(0, v[field]) for v in pairs]
        )

    gain = min(robust("saved"), robust("normalized"))
    if gain <= 0:
        return choice("cost")
    gain = min(gain, robust("cold"))
    if gain <= 0:
        return choice("cache")
    # Price one future use at the leave-best-out average. Use past verified
    # recurrence as a planning horizon, never claim those future savings as paid.
    result["break_even"] = max(1, (learning * (len(pairs) - 1) + gain - 1) // gain)
    if result["break_even"] > sum(v["verified"] for v in rows):
        return choice("cost")
    return choice("verified_savings", "use")


def _delivered(trace, changed):
    return trace.get("navigation", {}).get("initial", {}).get("first_changed") is changed


def _fees(trace, paid):
    receipts = trace["receipts"]
    fee = sum(b["units"] for b in receipts)
    cold = sum(b["input"] * 100 + b["output"] * 400 for b in receipts)
    if not 0 < fee <= paid <= 2 * fee or cold < fee:
        raise ValueError("Missing or inconsistent worker receipts")
    return fee, cold


@dataclass
class Selection:
    key: str
    task: str
    history: dict
    change: dict | None
    report: dict
    check: object = None
    signal: str | None = None
    evidence: str | None = None
    opportunity: int = 0
    incomplete: bool = False

    def identify(self):
        """Different wording of the same failing cases is not independent evidence."""
        if self.check.ready:
            self.evidence = digest(
                sorted(
                    case
                    for case, status in self.check.before["cases"].items()
                    if status == "failed"
                )
            )
            if any(row.get("evidence") == self.evidence for row in self.history.values()):
                self.report.update(decision="withhold", reason="duplicate")

    @property
    def active(self):
        return self.report["decision"] == "use"

    def inspect(self, main, nav):
        """Reuse the exact verifier for the pair and the subsequent localization vote."""
        if self.report["reason"] in {
            "unchanged",
            "no_check",
            "duplicate",
            "unavailable",
            "other_trial",
            "layout_changed",
        }:
            return
        if self.active and not _delivered(main, True):
            self.signal = "unverified"
            return
        try:
            if self.check is None:
                self.check = joint.RepositoryCheck(nav.task, nav.files)
                self.identify()
            self.signal = (
                self.check.evaluate(main["changes"])["signal"]
                if self.check.ready
                else "no_stable_failure"
            )
        except ERRORS:
            self.signal = "unavailable"

    def should_compare(self, main, paid, remaining):
        if (
            self.report["decision"] != "withhold"
            or self.report["reason"] not in {"collecting", "cost", "cache", "unverified"}
            or self.signal != GREEN
            or not _delivered(main, False)
            or not 0 < paid <= remaining
        ):
            return False
        if self.report["reason"] == "collecting":
            return True
        if self.report["break_even"]:
            # Only recurrence is missing. More paid comparisons raise the hurdle.
            return False
        # A costly or inconclusive trial is not a lifetime veto. Reconsider
        # only when previously verified, unpaired searches justify another try.
        first = (main.get("telemetry") or {}).get("first_edit_call")
        if type(first) is int and 1 < first <= len(main["receipts"]):
            self.opportunity = sum(b["units"] for b in main["receipts"][: first - 1])
        credit = sum(v.get("opportunity", 0) for v in self.history.values())
        return credit >= self.report["learning_units"] + paid

    def compare(self, main, peer, paid, extra):
        """A paired trial always has the static primary and a learned shadow."""
        if (
            self.signal != GREEN
            or not _delivered(main, False)
            or not _delivered(peer, True)
            or any(main[k] != peer[k] for k in ("task", "budget", "policy"))
        ):
            return None
        # A delivered ranking that produced no eligible patch must not vanish
        # from future decisions. Keep it distinct from an evaluator outage.
        if (
            peer["status"] != "Submitted"
            or not peer["changes"]
            or not all(production(p) and isinstance(v, str) for p, v in peer["changes"].items())
        ):
            self.incomplete = True
            return None
        fee, cold = _fees(main, paid)
        other, other_cold = _fees(peer, extra)
        signal = self.check.evaluate(peer["changes"])["signal"]
        if signal not in {GREEN, RED}:
            return None
        return dict(
            old=True,
            new=signal == GREEN,
            saved=paid - extra,
            normalized=fee - other,
            cold=cold - other_cold,
        )

    def record(self, state, event, *, attempted=False, extra=0, pair=None):
        """Account for failed audits too. A primary result is never replaced."""
        if not self.change or self.report["reason"] in {
            "no_check",
            "duplicate",
            "unavailable",
            "other_trial",
            "layout_changed",
        }:
            return
        if self.report["decision"] == "suspend":
            return
        if not attempted and not self.active and self.signal != GREEN:
            return
        trial = "paired" if pair else "inconclusive" if attempted else "skipped"
        self.report["trial"] = trial if not self.active else "none"
        entry = dict(
            trial=self.report["trial"],
            verified=self.signal == GREEN,
            paused=self.active and self.signal != GREEN,
            incomplete=self.incomplete,
            extra=extra,
            evidence=self.evidence,
            opportunity=0 if attempted else self.opportunity,
            **(pair or {}),
        )
        state.setdefault("navigation_utility", {}).setdefault(self.key, {})[self.task] = entry
        event["navigation_observation"] = dict(key=self.key, profile=self.change, entry=entry)
        later = assess({**self.history, self.task: entry})
        self.report["next_decision"] = later["decision"]


def valid_history(history, seen):
    """Do not authorize deployment from incomplete rows or duplicate failure signatures."""
    if not isinstance(history, dict):
        return False
    evidence = set()
    for key, row in history.items():
        if (
            not isinstance(row, dict)
            or not isinstance(key, str)
            or not re.fullmatch("[a-f0-9]{64}", key)
        ):
            return False
        paired = row.get("trial") == "paired"
        labels = ("verified", "paused", "old", "new") if paired else ("verified", "paused")
        if any(type(row.get(k)) is not bool for k in labels):
            return False
        if (
            (key not in seen and not row["paused"])
            or row["verified"] == row["paused"]
            or type(row.get("incomplete", False)) is not bool
            or (row.get("incomplete") and row.get("trial") != "inconclusive")
            or row.get("trial") not in ("none", "skipped", "paired", "inconclusive")
            or type(row.get("extra")) is not int
            or row["extra"] < 0
            or type(row.get("opportunity", 0)) is not int
            or row.get("opportunity", 0) < 0
        ):
            return False
        if paired and (
            not row["verified"]
            or not row["old"]
            or not row["extra"]
            or any(type(row.get(k)) is not int for k in ("saved", "normalized", "cold"))
            or row["saved"] + row["extra"] <= 0
        ):
            return False
        case = row.get("evidence")
        if case is not None:
            if (
                not isinstance(case, str)
                or not re.fullmatch("[a-f0-9]{64}", case)
                or case in evidence
            ):
                return False
            evidence.add(case)
        elif row["verified"]:
            return False
    return True


def summaries(state):
    """Apply the same evidence checks during inspection as during selection."""
    profiles = state.get("navigation_utility", {})
    if not isinstance(profiles, dict):
        return []
    seen = set(state["seen"])
    return [assess(history) for history in profiles.values() if valid_history(history, seen)]


def select(state, nav, bucket, limits, *, targets, blocked=False, pending=False, preview=False):
    """Freeze the choice before execution. Preview never executes a test."""
    task = fingerprint(nav.task)
    change = profile(nav)
    key = digest([PROTOCOL, MODEL, bucket, limits, nav.general, change])
    records = state.get("navigation_utility", {})
    history = records.get(key, {}) if isinstance(records, dict) else None
    valid = valid_history(history, set(state["seen"]))
    if not valid:
        history = {}
    report = dict(
        **assess({k: v for k, v in history.items() if k != task}),
        change=change["change"] if change else "none",
        trial="none",
        next_decision=None,
    )
    selected = Selection(key, task, history, change, report)
    if task in state["seen"] or task in history:
        report.update(decision="withhold", reason="duplicate")
    elif not change:
        report.update(decision="withhold", reason="unchanged")
    elif not valid:
        report.update(decision="withhold", reason="unavailable")
    elif reason := navigation_layout.reason(state, bucket, nav):
        if (
            reason == "layout_changed"
            and selected.active
            and not blocked
            and targets
            and navigation_layout.redirect(state, bucket, nav)
        ):
            report.update(reason="forwarded")
        else:
            report.update(decision="suspend", reason=reason)
    elif blocked or (pending and not selected.active and report["decision"] != "suspend"):
        report.update(decision="withhold", reason="other_trial")
    elif not targets:
        report.update(decision="withhold", reason="no_check")
    if selected.active and not preview:
        try:
            selected.check = joint.RepositoryCheck(nav.task, nav.files)
            selected.identify()
            if not selected.check.ready:
                report.update(decision="withhold", reason="no_check")
        except ERRORS:
            report.update(decision="withhold", reason="unavailable")
    if not selected.active:
        withhold(nav)
    return selected


def withhold(nav):
    """Keep the vote count for auditing, disable both initial and follow-up reranking."""
    nav.rules = {}
    nav.redirected_from = None
    nav.queue = navigation.order(nav.rows, {})
