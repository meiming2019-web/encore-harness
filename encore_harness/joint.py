"""Budget decisions and recovery using only task-local executable checks."""

from __future__ import annotations

import subprocess
import time

from encore_harness.engine.core import digest
from encore_harness.engine.grading import exercise
from encore_harness.engine.sandbox import production

from . import value
from .control import targets_for_task
from .repro import Reproduction, repaired, reproducible, signature

PROTOCOL = value.PROTOCOL
EXIT = "StoppedForReview"
RECOVERED = "RecoveredForReview"
assess = value.assess
record = value.record


class RepositoryCheck:
    """Pin test selection and require a regression control alongside a real failure."""

    def __init__(self, task, files, *, check=exercise):
        self.files, self.check, self.task = files, check, task
        self.paths = targets_for_task(task, files)
        self.ready = False
        self.log = dict(targets=digest(self.paths), count=len(self.paths), ready=False)
        if not self.paths:
            return
        self.before = check(files, self.paths)
        self.ready = (
            reproducible(self.before)
            and "pass" in self.before["cases"].values()
            and signature(self.before) == signature(check(files, self.paths))
        )
        self.log.update(ready=self.ready, before=digest(signature(self.before)))

    def evaluate(self, changes):
        if (
            not self.ready
            or not changes
            or not all(production(name) and type(body) is str for name, body in changes.items())
        ):
            return dict(signal="unknown")
        updated = {**self.files, **{k: v.encode() for k, v in changes.items()}}
        after = self.check(updated, self.paths)
        if not repaired(self.before, after):
            if reproducible(after) and set(after["cases"]) == set(self.before["cases"]):
                return dict(signal="still_failing", after=digest(signature(after)))
            return dict(signal="unknown")
        if signature(after) != signature(self.check(updated, self.paths)):
            return dict(signal="unstable")
        return dict(signal="reproduced_and_fixed", after=digest(signature(after)))

    def fresh(self):
        return RepositoryCheck(self.task, self.files, check=self.check)


class Checkpoint:
    """Keep the first verified candidate separate from the worker's mutable files."""

    def __init__(self, memory, scope, verifier, *, observe=False, recover=True):
        self.controller = value.Decision(memory, scope, observe=observe)
        self.verifier = verifier
        self.observe = observe
        self.audit_phases = set()
        self.recover = recover
        self.checks = {}
        self.chosen = None
        self.backup = None
        self.final = None
        self.seconds = 0.0

    @property
    def rule(self):
        return self.controller.rule

    @property
    def hit(self):
        return self.controller.hit

    def _check(self, call, changes):
        key = digest(changes)
        if key not in self.checks:
            start = time.monotonic()
            try:
                result = self.verifier.evaluate(changes)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as err:
                result = dict(signal="unavailable", error=type(err).__name__)
            self.seconds += time.monotonic() - start
            self.checks[key] = dict(call=call, **result)
        return self.checks[key]

    def see(self, call, changes):
        if not self.verifier.ready:
            return False
        if not changes:
            self.controller.last = None
            return False
        if not all(production(name) and type(body) is str for name, body in changes.items()):
            return False
        patch = digest(changes)
        if self.controller.last == patch:
            return False
        result = self._check(call, changes)
        if not self.hit and result["signal"] == value.GREEN:
            if self.rule["phase"] in self.audit_phases:
                self.controller.observe = self.observe = True
        stop = self.controller.see(call, patch, result["signal"])
        if result["signal"] == value.GREEN and self.backup is None:
            self.backup = changes.copy()
        if stop:
            self.chosen = self.backup
        return stop

    def _confirm(self, changes, result):
        """Rerun the failing final and the retained candidate against a fresh baseline."""
        start = time.monotonic()
        try:
            repeat = self.verifier.fresh()
            if not repeat.ready or repeat.log["before"] != self.verifier.log["before"]:
                return False
            second = (
                repeat.evaluate(changes)
                if changes
                else dict(signal="still_failing", after=repeat.log["before"])
            )
            keys = ("signal", "after", "current", "original")
            if not result.get("after") or any(result.get(k) != second.get(k) for k in keys):
                return False
            good = repeat.evaluate(self.backup)
            first = self.checks[self.hit["patch"]]
            if good["signal"] != value.GREEN or any(first.get(k) != good.get(k) for k in keys):
                return False
            if result["signal"] == "regression":
                # A different set of touched files can imply a different test suite.
                paths = repeat.controls(changes)
                if paths != repeat.controls(self.backup):
                    return repeat.preserves_controls(self.backup, paths)
                return bool(good.get("original") and good["original"] == second.get("original"))
            return True
        except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError):
            return False
        finally:
            self.seconds += time.monotonic() - start

    def finish(self, call, changes, status):
        # A command can submit without a normal post-step callback. Never invent
        # a prior checkpoint from that final export.
        final_hash = digest(changes)
        result = self.checks.get(final_hash, dict(signal="unknown"))
        eligible = self.backup is not None and status in {"Submitted", "Budget", "LimitsExceeded"}
        if eligible and final_hash != self.hit["patch"]:
            # A complete revert is the exact baseline. Confirm it again before recovery.
            result = (
                self._check(call, changes)
                if changes
                else dict(signal="still_failing", after=self.verifier.log["before"])
            )
        confirmed = bool(
            eligible and result["signal"] in value.RED and self._confirm(changes, result)
        )
        self.final = dict(
            status=status,
            patch=final_hash,
            signal=result["signal"],
            confirmed_loss=confirmed,
            restored=bool(confirmed and self.recover),
        )
        if self.final["restored"]:
            self.chosen = self.backup
            return RECOVERED
        return status

    def report(self):
        return dict(
            rule=self.rule,
            observe=self.observe,
            hit=self.hit,
            checks=self.checks,
            first_red=self.controller.first_red,
            history=self.controller.history,
            final=self.final,
            verifier=self.verifier.log,
            seconds=round(self.seconds, 6),
        )


def audit_key(rule):
    return rule["phase"] + "/" + rule["scope"]


def pending(state, scope):
    due = state.get("budget_audits", {})
    return [p for p in value.PHASES if p + "/" + scope in due]


def learn(state, key, trace):
    report = trace["budget_check"]
    scope = report["rule"]["scope"]
    memory = state.setdefault("budget_memory", {})
    due = state.setdefault("budget_audits", {})
    counts = state.setdefault("budget_stops", {})
    bucket = audit_key(report["rule"])
    hit = report["hit"]
    if hit and hit["stop"] and trace["status"] == EXIT:
        counts[bucket] = counts.get(bucket, 0) + 1
        if counts[bucket] >= report["rule"]["audit_after"]:
            due[bucket] = key
    elif report.get("final"):
        added = value.episode(
            memory, key, report, report["final"]["status"], [r["units"] for r in trace["receipts"]]
        )
        if added and hit and report["observe"]:
            due.pop(bucket, None)
            counts[bucket] = 0
    return assess(memory, scope, report["rule"]["phase"])


def prepare(task, files, memory, scope, repro_file, *, observe):
    start = time.monotonic()
    verifier = (
        Reproduction(task, files, *repro_file) if repro_file else RepositoryCheck(task, files)
    )
    cp = Checkpoint(memory, scope, verifier, observe=observe)
    cp.seconds = time.monotonic() - start
    return cp
