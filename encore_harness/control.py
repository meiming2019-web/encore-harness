"""Causal, per-stream champion/challenger updates. No access to a benchmark grader."""

from __future__ import annotations

import copy
import fcntl
import re
from contextlib import contextmanager
from pathlib import PurePosixPath

from encore_harness.engine.core import MODEL, balance, digest, load, restrict, save
from encore_harness.engine.grading import exercise
from encore_harness.engine.online import public_tests
from encore_harness.engine.sandbox import production, unpack

from .policy import compact, identity, mutate, propose, seed

SCHEMA = 1


def initial():
    policy = seed()
    return dict(
        schema=SCHEMA,
        model=MODEL,
        current=policy,
        parent=None,
        pending=None,
        probation=False,
        credit=0,
        proposal_cost=0,
        recent=[],
        outcomes=[],
        seen=[],
        seen_versions=[identity(policy)],
        retired=[],
        chain=digest([MODEL, policy]),
    )


def checked(snapshot):
    if snapshot["schema"] != SCHEMA or snapshot["model"] != MODEL:
        raise ValueError("different model or schema")
    valid = [snapshot["current"], snapshot["parent"]]
    if snapshot["pending"]:
        valid.append(snapshot["pending"]["child"])
    for p in filter(None, valid):
        if p == seed():
            continue
        changes = {k: v for k, v in p.items() if seed().get(k) != v and k not in ("name", "skill")}
        if mutate(seed(), changes) != p:
            raise ValueError("unexpected policy field")
    if identity(snapshot["current"]) in snapshot["retired"]:
        raise ValueError("quarantined policy")
    return snapshot


@contextmanager
def locked(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (path / "stream.lock").open("a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield checked(load(path / "state.json")) if (path / "state.json").is_file() else initial()


def identify(meta):
    return digest([meta.get("base"), " ".join(meta["task"].casefold().split())])


def discover(task, files, changes):
    paths = sorted(set(public_tests(task, files)))
    if paths:
        return paths
    modules = {PurePosixPath(name).stem for name in changes if production(name)}
    candidates = [
        f
        for f in files
        if any(
            PurePosixPath(f).name in {f"test_{mod}.py", f"{mod}_test.py"}
            for mod in modules
            if mod != "__init__"
        )
    ]
    # Ambiguous inference abstains. Explicit user-provided tests take precedence.
    return candidates if len(candidates) == 1 else []


def targets_for_task(task, files):
    # Test selection is fixed before the first edit and shared by both workers.
    mentioned = {
        n.removeprefix("/job/").removeprefix("./") for n in re.findall(r"[\w./-]+\.py\b", task)
    }
    return discover(task, files, mentioned.intersection(files))


def visible_result(trace, files, targets, before, check=exercise):
    if not trace["changes"] or trace["status"] != "Submitted":
        return False
    if not targets or before is None or before["rc"] not in (0, 1) or before["errors"]:
        return None
    baseline = before["cases"]
    if not baseline or not any(v in ("pass", "failed") for v in baseline.values()):
        return None
    if not all(production(n) and isinstance(body, str) for n, body in trace["changes"].items()):
        raise ValueError("invalid production patch")
    after = check({**files, **{n: v.encode() for n, v in trace["changes"].items()}}, targets)
    if after["rc"] not in (0, 1) or after["errors"]:
        return None
    return bool(
        after["rc"] == 0
        and set(after["cases"]) == set(baseline)
        and all(after["cases"][k] == "pass" for k, v in baseline.items() if v in ("pass", "failed"))
    )


def verdict(votes, cost):
    """Require the conclusion to survive removal of any one independent pair."""
    if any(v["old"] is True and v["new"] is False for v in votes):
        return "regression"
    useful = [v for v in votes if v["new"] is True and v["old"] is not None]
    if len({v["task"] for v in useful}) != len(useful):
        raise ValueError("duplicate vote")
    if not useful:
        return "wait"
    differences = [v["saved"] for v in useful]
    if sum(differences) - max(differences) > cost:
        return "promote"
    if sum(differences) - min(differences) < 0:
        return "more_expensive"
    return "wait"


def retire(state, policy):
    state["retired"].append(identity(policy))


def update(state, key, actual, other):
    """Apply feedback after the answer is fixed. Never swap the current answer."""
    cur = state["current"]
    state["credit"] += actual["opportunity"]
    state["recent"] = (state["recent"] + [actual])[-8:]
    state["seen"].append(key)
    pending = state["pending"]
    if state["parent"] and actual["visible"] is False:
        # Fail closed on an observed regression. If the parent also fails,
        # evidence is inconclusive and no version wins that comparison.
        if other and other["visible"] is True and not pending:
            retire(state, cur)
            state["current"] = state["parent"]
            state.update(parent=None, probation=False, credit=0, recent=[])
            state["outcomes"].append(dict(event="rollback", version=identity(cur)))
            return "rollback"
    if state["probation"]:
        if other and actual["visible"] is True and other["visible"] is not None:
            state["probation"] = False
            return "confirmed"
        return "probation"
    if pending is None:
        return "observe"
    if other is None or actual["visible"] is None or other["visible"] is None:
        return "abstain"
    vote = dict(
        task=key, old=actual["visible"], new=other["visible"], saved=actual["fee"] - other["fee"]
    )
    pending["votes"].append(vote)
    decision = verdict(pending["votes"], pending["cost"])
    if decision == "wait":
        return "wait"
    child = pending["child"]
    state["outcomes"].append(
        dict(
            event=decision,
            edits=pending["edits"],
            version=identity(child),
            pairs=len(pending["votes"]),
        )
    )
    if decision == "promote":
        state.update(parent=cur, current=child, probation=True, recent=[], credit=0)
    else:
        retire(state, child)
    state["pending"] = None
    return decision


def step(
    prior, meta, packed, run, meter, scope, *, check=exercise, contextual=False, learning_cap=None
):
    """One main answer, at most one comparison. Legacy mode replays v1 studies."""
    from . import applicability as routing
    from . import joint, loops

    state = copy.deepcopy(checked(prior))
    files = unpack(packed)
    selected = (
        routing.plan(state, meta["task"], files=files, frozen=learning_cap == 0)
        if contextual
        else None
    )
    key = routing.fingerprint(meta["task"]) if selected else identify(meta)
    current = selected.main if selected else state["current"]
    event = dict(task=key, scope=scope, version=identity(current), prior=state["chain"])
    if selected:
        event.update(routing=selected.audit, input_digest=identify(meta))
    if learning_cap is not None and (not selected or learning_cap < 0):
        raise ValueError("joint mode requires contextual routing and a nonnegative allowance")
    main = run("main", current)
    if main["status"] == "PaymentRequired":
        # Persist the partial work, but don't consume this task's learning opportunity.
        event.update(
            decision="interrupted",
            actual=compact(main, None),
            next_version=identity(current),
            main_paid=balance(meter)[0],
            budget_check=main.get("budget_check"),
        )
        return state, event, main
    if learning_cap is not None:
        main_paid, _ = balance(meter)
        event.update(
            main_paid=main_paid,
            budget_check=main["budget_check"],
            learning_allowance=restrict(meter, learning_cap),
        )
        # A retry can supply the first complete audit of a stopped job, never
        # a second positive vote or a new proposal.
        report = main["budget_check"]
        bucket = joint.audit_key(report["rule"])
        retry = key in state["seen"]
        due = state.get("budget_audits", {}).get(bucket)
        if not retry or (
            due == key
            and report["observe"]
            and report["hit"]
            and (report.get("final") or {}).get("status") == "Submitted"
        ):
            event["next_budget_rule"] = joint.learn(state, key, main)
            event["next_budget_audit_due"] = bucket in state["budget_audits"]
            if retry:
                event.update(
                    decision="budget_audit_retry",
                    next_version=identity(current),
                    actual=compact(main, None),
                )
                state["chain"] = digest(event)
                return state, event, main
    if key in state["seen"]:
        # A retry of an intercepted job can supply its first complete observation.
        # It never generates a new proposal or an extra policy vote.
        if (
            selected
            and (main.get("loop_guard") or {}).get("observe")
            and (
                (state.get("loop_audit_due") == key and loops.example(main) is not None)
                or (
                    state.get("cycle_audits", {}).get(
                        (main["loop_guard"].get("hit") or {}).get("bucket")
                    )
                    == key
                    and main["status"] in {"Submitted", "LimitsExceeded", "Budget"}
                )
            )
        ):
            event.update(
                decision="audit_retry",
                loop_guard=main["loop_guard"],
                next_loop_policy=loops.learn(state, key, main),
                next_version=identity(current),
                actual=compact(main, None),
            )
            state["chain"] = digest(event)
            return state, event, main
        return state, dict(event, decision="duplicate", next_version=identity(current)), main
    if selected:
        event["loop_guard"] = main.get("loop_guard")
        event["next_loop_policy"] = loops.learn(state, key, main)
        if main["status"] in (loops.EXIT, joint.EXIT, joint.RECOVERED):
            # No comparison or proposal credit for an outcome caused by our own intervention.
            state["seen"].append(key)
            event.update(
                decision={loops.EXIT: "stalled", joint.EXIT: "review", joint.RECOVERED: "restore"}[
                    main["status"]
                ],
                actual=compact(main, None),
                next_version=identity(current),
            )
            state["chain"] = digest(event)
            return state, event, main
    targets = (
        targets_for_task(meta["task"], files)
        if selected
        else discover(meta["task"], files, main["changes"])
    )
    if learning_cap is not None and (
        not event["learning_allowance"] or not targets or main["status"] != "Submitted"
    ):
        state["seen"].append(key)
        event.update(
            decision="observe",
            actual=compact(main, None),
            next_version=identity(current),
            abstention="no_target"
            if not targets
            else "no_learning_budget"
            if not event["learning_allowance"]
            else "unfinished",
        )
        state["chain"] = digest(event)
        return state, event, main
    before = check(files, targets) if targets else None
    val = visible_result(main, files, targets, before, check)
    actual = compact(main, val)
    event.update(actual=actual, tests=digest(targets), test_count=len(targets))
    if selected:
        challenger = routing.comparison(selected, val)
        basis = getattr(check, "log", {}).get("basis")
        event["evidence"] = basis
        if basis not in ("existing_failure", "reproduced_failure"):
            challenger = None
    elif state["pending"]:
        challenger = state["pending"]["child"]
    else:
        challenger = state["parent"] if state["probation"] or val is False else None
    other = None
    if targets and val is not None and challenger:
        try:
            shadow = run("shadow", challenger)
            # A curtailed comparison cannot reject a candidate or confirm a trial.
            interrupted = shadow["status"] in {"PaymentRequired", "Budget"}
            if interrupted:
                event["shadow_error"] = shadow["status"]
            other = compact(
                shadow,
                None
                if interrupted or shadow["status"] == loops.EXIT
                else visible_result(shadow, files, targets, before, check),
            )
            if selected and shadow.get("loop_guard"):
                event["shadow_guard"] = shadow["loop_guard"]
            event.update(other=other, challenger=identity(challenger))
        except (RuntimeError, OSError, ValueError) as exc:
            event["shadow_error"] = type(exc).__name__
    if selected:
        probe_fee = getattr(check, "log", {}).get("receipt", {}).get("units", 0)
        event.update(
            routing.feedback(state, selected, key, actual, other, meter, scope, probe_fee=probe_fee)
        )
        if event["decision"] == "abstain":
            event["abstention"] = (
                "no_target"
                if not targets
                else "no_reproduced_failure"
                if challenger is None
                else "shadow_unavailable"
                if "shadow_error" in event
                else "inconclusive"
            )
        # A forecast for another request with the same cues, never a global default.
        future = routing.for_cues(state, selected.audit["cues"], frozen=False)
        event.update(
            next_version=identity(future.main),
            next_pending=future.test is not None,
            next_probation=future.audit["reason"] == "probation",
        )
    else:
        decision = update(state, key, actual, other)
        event["decision"] = decision
        if decision == "observe" and state["pending"] is None:
            try:
                event["proposal"] = propose(state, meter, scope + "/propose")
            except (RuntimeError, OSError, ValueError) as exc:
                event["proposal"] = dict(event="unavailable", error=type(exc).__name__)
        event["next_version"] = identity(state["current"])
    if learning_cap is not None:
        event["learning_paid"] = balance(meter)[0] - event["main_paid"]
    state["chain"] = digest(event)
    return state, event, main


def commit(state, event, folder, root):
    save(folder / "decision.json", event)
    save(folder / "state-after.json", state)
    save(root / "state.json", state)
