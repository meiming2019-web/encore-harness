"""Learn how long repeated observations can recover, without using benchmark labels.

The cut is fit only on completed (uncensored) jobs. Activation never claims a solve
and is restricted to read-only probes with no exported change. All prices come
from completed model requests. A monitor-only job supplies fresh counterexamples.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from importlib.resources import files

from encore_harness.engine.core import PaymentRequired, digest

PROTOCOL = "runs-v1"
EXIT = "StalledBeforeEdit"
# Deliberately conservative recognition, not a shell parser or a sandbox.
# We classify an observation, never execute the command here.
READ = {"cat", "head", "tail", "grep", "wc", "ls", "nl", "cut", "pwd", "cd"}
UNSAFE = re.compile(r"[;<>\n`$()\\]|(?<!&)&(?!&)")


def probe(cmd):
    if UNSAFE.search(cmd):
        return False
    for part in re.split(r"&&|\|", cmd):
        words = part.split()
        if not words:
            return False
        if words[0] == "sed":
            # sed also supports writing files and running subprocesses.
            if not re.fullmatch(
                r"""sed\s+-n\s+(['"]?)\d+(?:,\d+)?p\1(?:\s+[./\w-]+)?""", part.strip()
            ):
                return False
        elif words[0] not in READ:
            return False
    return True


def example(trace):
    """Return just two numbers. A later new action counts as recovery, even on failure."""
    status = trace["status"]
    if status not in {"Submitted", "LimitsExceeded", "Budget"}:
        return None
    events = trace["events"]
    calls = len(trace["receipts"])
    if not events or calls != len(events) + int(status == "Submitted"):
        return None  # skip malformed calls or missing observations
    longest = 0
    length = 0
    previous = None
    for event in events:
        current = (event["cmd"], event["rc"], event["text"])
        if current != previous:
            longest = max(longest, length)
            length = 0
        length += 1
        previous = current
    exhausted = status != "Submitted" and length > 1
    if not exhausted:
        longest = max(longest, length)
    return dict(recovered=longest, exhausted=length if exhausted else 0)


@lru_cache(maxsize=1)
def prior():
    data = json.loads(files("encore_harness").joinpath("loop_prior.json").read_text("utf8"))
    if data["protocol"] != PROTOCOL or data["digest"] != digest(data["examples"]):
        raise ValueError("unsupported loop prior")
    return data["examples"]


def fit(history):
    """Maximum-margin split, taking the more conservative cut after losing a stall."""
    recovered = 0
    tails = []
    for row in history.values():
        r, t = row["recovered"], row["exhausted"]
        if type(r) is not int or type(t) is not int or min(r, t) < 0 or t == 1:
            raise ValueError("invalid run evidence")
        recovered = max(recovered, r)
        if t:
            tails.append(t)
    tails.sort()
    cut = None
    # Identical readings observed only once do not establish a recovery boundary.
    # Require evidence on both sides and a separating gap after removing any one stall.
    if recovered > 1 and len(tails) > 1 and recovered < tails[0]:
        cut = (recovered + tails[1] + 1) // 2
    return dict(
        protocol=PROTOCOL,
        cut=cut,
        recovered=recovered,
        exhausted=tails,
        count=len(history),
        version=digest([PROTOCOL, history]),
    )


def policy(state):
    return fit({**prior(), **state.get("loop_examples", {})})


def observing(state, *, evolving, requested):
    # After an intervention, let the next comparable episode finish. With no
    # counterfactual observations, the policy would never learn from mistakes.
    return requested or (evolving and bool(state.get("loop_audit_due")))


def cycle_rules(state, scope, cut):
    """Do not assume that the single-read limit transfers to unseen periods."""
    rules = {}
    for bucket, rows in state.get("cycle_evidence", {}).items():
        context, limit, period = bucket.rsplit("/", 2)
        if context != scope or limit != str(cut):
            continue
        saved = [r["saved"] for r in rows.values()]
        escaped = any(r["escaped"] for r in rows.values())
        robust = sum(saved) - max(saved, default=0)
        rules[period] = dict(
            enabled=not escaped and robust > 0,
            evidence=len(rows),
            escaped=escaped,
            robust_saved=robust,
            audit_due=bucket in state.get("cycle_audits", {}),
        )
    return rules


def learn_cycle(state, key, trace, hit):
    bucket = hit.get("bucket")
    if not bucket:
        return  # Historical fixed-rule comparator, no learning stream.
    due = state.setdefault("cycle_audits", {})
    if trace["status"] == EXIT:
        due[bucket] = key
        return
    status = (trace.get("budget_check") or {}).get("final") or {}
    natural = status.get("status", trace["status"])
    if not hit["observed_only"] or natural not in {"Submitted", "Budget", "LimitsExceeded"}:
        return
    bills = trace["receipts"][hit["call"] :]
    escaped = bool(hit.get("escaped") or trace["changes"] or natural == "Submitted")
    if not escaped and (not bills or len(trace["events"]) != len(trace["receipts"])):
        return
    observed = state.setdefault("cycle_evidence", {}).setdefault(bucket, {})
    if key not in observed:
        observed[key] = dict(
            escaped=escaped, saved=0 if escaped else sum(b["units"] for b in bills)
        )
        due.pop(bucket, None)


def learn(state, key, trace):
    guard = trace.get("loop_guard") or {}
    hit = guard.get("hit") or {}
    periodic = bool(hit.get("period"))
    if periodic:
        learn_cycle(state, key, trace, hit)
    if trace["status"] == EXIT:
        if not periodic:
            state["loop_audit_due"] = key
        return policy(state)
    row = example(trace)
    if row and key not in prior():
        data = state.setdefault("loop_examples", {})
        if key not in data:
            data[key] = row
            if not periodic and guard.get("observe") and hit:
                state.pop("loop_audit_due", None)
    return policy(state)


def periodic_suffix(tail, cut):
    """Count redundant reads beyond one full period, using the learned single-read cut."""
    if not cut:
        return None
    for period in range(2, len(tail) // 2 + 1):
        length = max(2 * period, period + cut - 1)
        if len(tail) < length or len({cmd for cmd, _ in tail[-period:]}) < 2:
            continue
        if tail[-length:-period] == tail[-length + period :]:
            return dict(period=period, window=length, repeated=length - period)
    return None


class Watch:
    """A strictly causal observer: the next message and the final patch are unavailable."""

    def __init__(
        self, policy, *, observe=False, cycles=False, cycle_scope=None, rules=None, evolving=False
    ):
        self.policy = policy
        self.observe = observe
        self.cycles = cycles
        self.cycle_scope = cycle_scope
        self.rules = rules or {}
        self.evolving = evolving
        self.tail = []
        self.previous = None
        self.last_call = 0
        self.streak = 0
        self.hit = None

    def see(self, call, cmd, rc, text, *, changed):
        signature = digest([cmd, rc, text])
        consecutive = self.last_call + 1 == call
        if self.previous != signature or not consecutive:
            self.streak = 0
        self.streak += 1
        self.last_call = call
        self.previous = signature
        cut = self.policy["cut"]
        valid = changed is False and rc == 0 and probe(cmd)
        if self.hit:
            period = self.hit.get("period")
            if period and self.hit["observed_only"]:
                if not consecutive or not valid or self.tail[-period][1] != signature:
                    self.hit["escaped"] = True
                self.tail.append((cmd, signature))
            return False
        if not consecutive or not valid:
            self.tail.clear()
        if not cut or not valid:
            return False
        extra = {}
        if self.cycles:
            self.tail.append((cmd, signature))
        if self.streak < cut:
            extra = periodic_suffix(self.tail, cut)
            if not extra:
                return False
            if self.cycle_scope is not None:
                period = str(extra["period"])
                rule = self.rules.get(period, {})
                pending = self.evolving and rule.get("audit_due", False)
                extra.update(
                    bucket=f"{self.cycle_scope}/{cut}/{period}",
                    audit=pending,
                    support=rule.get("evidence", 0),
                    veto=rule.get("escaped", False),
                )
                self.observe = self.observe or pending or not rule.get("enabled", False)
        self.hit = dict(
            call=call,
            observations=self.streak,
            cut=cut,
            signature=signature,
            version=self.policy["version"],
            observed_only=self.observe,
            **extra,
        )
        return not self.observe


def worker(watch, checkpoint=None):
    """Run on the existing Mini loop after a complete step and before another request."""
    from encore_harness.engine.agent import DefaultAgent, LimitsExceeded

    from . import joint

    class WatchedAgent(DefaultAgent):
        def query(self):
            try:
                return super().query()
            except RuntimeError as err:
                if isinstance(err, PaymentRequired):
                    status = "PaymentRequired"
                elif checkpoint and str(err) == "Spend ceiling reached":
                    status = "Budget"
                else:
                    raise
                raise LimitsExceeded(
                    dict(
                        role="exit",
                        content=status,
                        extra=dict(exit_status=status, submission=""),
                    )
                ) from err

        def step(self):
            result = super().step()
            event = self.env.events[-1]
            protected = checkpoint is not None and checkpoint.backup is not None
            if watch and watch.see(
                len(self.model.calls), **event, changed=bool(self.model.latest) or protected
            ):
                self.add_messages(
                    dict(
                        role="exit",
                        content="Repeated probe with no patch. Needs review.",
                        extra=dict(exit_status=EXIT, submission=""),
                    )
                )
            if checkpoint and watch and watch.hit and watch.hit["observed_only"]:
                # An audit needs the uncensored continuation, even after a later edit.
                checkpoint.observe = checkpoint.controller.observe = True
            if checkpoint and checkpoint.see(len(self.model.calls), self.model.latest):
                self.add_messages(
                    dict(
                        role="exit",
                        content="Verified candidate ready for review.",
                        extra=dict(exit_status=joint.EXIT, submission=""),
                    )
                )
            if watch and checkpoint and checkpoint.observe:
                watch.observe = True
            return result

    return WatchedAgent
