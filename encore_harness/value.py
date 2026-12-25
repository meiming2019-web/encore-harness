"""Marginal value of an uninterrupted continuation, using visible evidence only.

We can observe a change to a passing patch. We cannot equate that with an
improvement. Only a repeated, aligned failure can establish visible regression.
"""

from __future__ import annotations

from math import isqrt

from encore_harness.engine.core import digest

PROTOCOL = "continuation-v2"
GREEN = "reproduced_and_fixed"
RED = {"still_failing", "regression"}
DIRECT = "direct"
REPAIRED = "after_failure"
PHASES = (DIRECT, REPAIRED)


def record(memory, scope, key, same, saved, *, phase=DIRECT, outcome=None, recovery=None):
    """Save at most one observation per job, including ones without a green patch."""
    outcome = outcome or ("same" if same else "ambiguous")
    if (
        not key
        or not scope
        or phase not in PHASES
        or type(same) is not bool
        or type(saved) is not int
        or saved < 0
        or outcome not in ("same", "ambiguous", "regressed", "no_green")
        or (outcome == "same") != same
        or (outcome == "no_green" and saved)
    ):
        raise ValueError("invalid continuation evidence")
    if recovery is not None and (
        recovery.get("result") not in ("fixed", "unresolved", "unknown")
        or any(type(recovery.get(f)) is not int or recovery[f] < 0 for f in ("calls", "fee"))
    ):
        raise ValueError("invalid failure history")
    rows = memory.setdefault(scope, {})
    if key in rows:
        return False
    rows[key] = dict(phase=phase, outcome=outcome, saved=saved, recovery=recovery)
    return True


def assess(memory, scope, phase=DIRECT):
    """Separate initial success from success after a real failed edit."""
    if phase not in PHASES:
        raise ValueError("unknown phase")
    rows = memory.get(scope, {})
    evidence = []
    failures = []
    for key, item in rows.items():
        if (
            not key
            or item["phase"] not in PHASES
            or type(item["saved"]) is not int
            or item["saved"] < 0
            or item["outcome"] not in ("same", "ambiguous", "regressed", "no_green")
        ):
            raise ValueError("invalid checkpoint memory")
        if item["phase"] == phase and item["outcome"] != "no_green":
            evidence.append(item)
        if item["recovery"] is not None:
            failures.append(item["recovery"])
    savings = [r["saved"] for r in evidence if r["outcome"] != "ambiguous" and r["saved"] > 0]
    ambiguous = sum(r["outcome"] == "ambiguous" for r in evidence)
    regressions = sum(r["outcome"] == "regressed" for r in evidence)
    robust = sum(savings) - max(savings, default=0)
    reason = "later_edit" if ambiguous else "supported" if robust > 0 else "insufficient"
    # Scale the audit interval with the square root of independent support
    # remaining after dropping the largest saving. Interventions add no support.
    interval = max(1, isqrt(max(0, len(savings) - 1)))
    return dict(
        scope=scope,
        phase=phase,
        enabled=reason == "supported",
        reason=reason,
        same=len(evidence) - ambiguous - regressions,
        changed=ambiguous + regressions,
        ambiguous=ambiguous,
        regressed=regressions,
        robust_saved=robust,
        audit_after=interval,
        following_failure=dict(
            observed=len(failures),
            fixed=sum(r["result"] == "fixed" for r in failures),
            unresolved=sum(r["result"] == "unresolved" for r in failures),
            unknown=sum(r["result"] == "unknown" for r in failures),
            calls=sum(r["calls"] for r in failures),
            fee=sum(r["fee"] for r in failures),
        ),
        version=digest([PROTOCOL, scope, phase, rows]),
    )


class Decision:
    """Consume only the patch and check visible at this call. No future input."""

    def __init__(self, memory, scope, *, observe=False):
        self.rules = {p: assess(memory, scope, p) for p in PHASES}
        self.observe = observe
        self.first_red = None
        self.hit = None
        self.last = None
        self.history = []

    @property
    def rule(self):
        if self.hit:
            return self.rules[self.hit["phase"]]
        return self.rules[REPAIRED if self.first_red else DIRECT]

    def see(self, call, patch, signal):
        if self.hit and self.hit["stop"]:
            raise ValueError("cannot observe after a stop")
        if self.history and self.history[-1]["call"] >= call:
            raise ValueError("out of order evidence")
        decision = "continue"
        reason = "unverified"
        if signal in RED:
            if self.first_red is None:
                self.first_red = call
            # No verified backup => stopping would discard a potentially repairable job.
            reason = (
                "protect_candidate"
                if self.hit
                else "observed_repair"
                if self.rule["following_failure"]["fixed"]
                else "unresolved"
            )
        elif signal == GREEN and not self.hit:
            rule = self.rule
            stop = rule["enabled"] and not self.observe
            self.hit = dict(call=call, patch=patch, phase=rule["phase"], stop=stop)
            reason = "audit" if self.observe else rule["reason"]
            if stop:
                decision = "review"
        elif signal == GREEN:
            reason = "already_observing"
        self.last = patch
        self.history.append(
            dict(call=call, patch=patch, signal=signal, decision=decision, reason=reason)
        )
        return decision == "review"


def episode(memory, key, report, status, fees):
    """Only the original worker's uncensored response may teach the controller."""
    if status != "Submitted" or not fees or any(type(x) is not int or x < 0 for x in fees):
        return False
    hit = report["hit"]
    scope = report["rule"]["scope"]
    if hit and hit["stop"]:
        return False
    red = report.get("first_red")
    final = report.get("final", {})
    outcome = "no_green"
    saved = 0
    phase = DIRECT
    recovery = None
    if hit:
        n = hit["call"]
        if not 0 < n < len(fees) or not final.get("patch"):
            return False
        phase = hit["phase"]
        if final["patch"] == hit["patch"]:
            outcome = "same"
        elif final.get("confirmed_loss") and final.get("signal") in RED:
            outcome = "regressed"
        else:
            outcome = "ambiguous"
        saved = sum(fees[n:])
    if red and 0 < red < len(fees) and (not hit or red < hit["call"]):
        end = hit["call"] if hit else len(fees)
        result = "fixed" if hit else "unresolved" if final.get("signal") in RED else "unknown"
        recovery = dict(result=result, calls=end - red, fee=sum(fees[red:end]))
    if not hit and not recovery:
        return False
    return record(
        memory,
        scope,
        key,
        outcome == "same",
        saved,
        phase=phase,
        outcome=outcome,
        recovery=recovery,
    )
