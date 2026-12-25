"""Decide about paid learning after the main patch is fixed. No benchmark feedback."""

from __future__ import annotations

import copy
from statistics import median

from encore_harness.engine.core import balance, encode, restrict
from encore_harness.engine.sandbox import unpack

from .control import discover, identify, verdict, visible_result
from .craft import MAX_HISTORY, excerpt, matches, observe, propose
from .dispatch import AUTHOR, PARTS, decide, fields, learn, program_id
from .evidence import Evidence
from .library import check_state, cost, delivered
from .recall import Recall
from .route_guard import critique
from .routing import Routed, bind
from .toolbox import invoke, screen

ACTIONS = set(PARTS) - {"skip"}


def outcome_value(pair):
    # Never reward giving up early on an unsolved case. Retain every measured overrun.
    return pair["saved"] if pair["new"] else min(0, pair["saved"])


def assess(entry, action):
    pairs = [v for v in entry["pairs"] if v["action"] == action]
    failed_overruns = -sum(outcome_value(v) for v in pairs if not v["new"])
    return verdict(pairs, entry["cost"] + failed_overruns)


def allowed(entry, *, candidates=False):
    if not entry.get("route"):
        return set()
    result = set()
    for action in ACTIONS:
        quality = assess(entry, action)
        if quality in ("regression", "more_expensive"):
            continue
        if candidates or (quality == "promote" and action not in entry["suspended"]):
            result.add(action)
    return result


def validate(state):
    check_state(state)
    for key, e in state["entries"].items():
        if e["cost"] < 0 or e["status"] != "candidate" or e["votes"]:
            raise ValueError("invalid adaptive library")
        if not e.get("route"):
            continue
        p = e["route"]["program"]
        screen(p["source"])
        if (
            p["asset"] != key
            or p["version"] != program_id(key, p["source"])
            or p["status"] != "candidate"
            or p["audit"]["problems"]
            or not set(p["origins"]) <= set(state["seen"])
            or not set(e["suspended"]) <= ACTIONS
        ):
            raise ValueError("invalid adaptive program")
        tasks = set(e["origins"] + p["origins"])
        for v in e["pairs"]:
            if (
                v["task"] not in state["seen"]
                or v["task"] in tasks
                or v["action"] not in ACTIONS
                or v["router"] != p["version"]
                or type(v["old"]) is not bool
                or type(v["new"]) is not bool
                or type(v["saved"]) is not int
            ):
                raise ValueError("invalid paired evidence")
            tasks.add(v["task"])
    return state


def opportunity(state, main):
    """Find the first actual event. Look at approved delivery first."""
    key = identify(main["task"])
    hits = main["experience"]["hits"]
    versions = (
        [hits[0]["version"]]
        if hits
        else sorted(state["entries"], key=lambda v: (state["entries"][v]["uses"], v))
    )
    for version in versions:
        e = state["entries"][version]
        if key in e["origins"]:
            continue
        a = e["asset"]
        contexts = (
            [(0, main["task"]["task"])]
            if a["when"] == "issue"
            else ((i, r["cmd"] + "\n" + r["text"]) for i, r in enumerate(main["events"], 1))
        )
        for step, text in contexts:
            if matches(a, text):
                return version, step, text
    return None


def remember(e, main, step, text, output):
    """Keep only bounded, redacted observations, without scores, patches or injected notes."""
    events = main["events"]
    row = dict(
        key=identify(main["task"]),
        issue=excerpt(main["task"]["task"], 360),
        event=excerpt(text, 600),
        output=excerpt(output, 450),
        followup=excerpt(events[step]["cmd"].split("\n")[0], 135) if step < len(events) else "",
        cost=main["receipts"][max(0, step - 1)]["units"],
        fee=cost(main),
    )
    rows = e.setdefault("samples", [])
    if row["key"] in {r["key"] for r in rows}:
        raise ValueError("duplicate opportunity")
    e["opportunities"] = e.get("opportunities", len(rows)) + 1
    e["opportunity_fees"] = e.get("opportunity_fees", sum(r["cost"] for r in rows)) + row["cost"]
    rows.append(row)
    while len(rows) > 2 and len(encode(rows).encode()) > MAX_HISTORY:
        rows.pop(0)


def economics(entry, credit, remaining):
    rows = entry["samples"]
    votes = entry.get("pairs", [])
    # Another window of this size. This is potential demand, not realized savings.
    forecast = entry.get("opportunity_fees", sum(r["cost"] for r in rows))
    revision = entry.get("last_price") or (
        len((AUTHOR + encode(rows)).encode()) * 100 // 3 + 1000 * 400
    )
    probe = entry.get("probe_price", 650 * 400)
    return fields(
        credit=credit,
        forecast=forecast,
        remaining=remaining,
        opportunities=entry.get("opportunities", len(rows)),
        compare_cost=int(median(r["fee"] for r in rows)) + probe,
        revision_cost=revision,
        wins=sum(not v["old"] and v["new"] for v in votes),
        losses=sum(v["old"] and not v["new"] for v in votes),
        saved=sum(outcome_value(v) for v in votes),
    )


def review(e, ctx, *, run=invoke):
    if not e.get("route"):
        return (
            "author"
            if len(e["samples"]) >= 2
            and ctx["credit"] >= ctx["revision_cost"]
            and ctx["forecast"] > ctx["revision_cost"]
            else "wait"
        ), None
    action, error = decide(e["route"]["program"]["source"], "review", ctx, run=run)
    if action != "wait":
        price = ctx["compare_cost" if action == "compare" else "revision_cost"]
        if price > ctx["credit"] or price >= ctx["forecast"]:
            return "wait", "unfunded"
    return action, error


def write_program(e, meter, scope, *, run=invoke):
    old = e.get("route", {}).get("program", {})
    rows = e["samples"]
    candidate = learn(
        e["asset"],
        rows,
        meter,
        scope,
        prior=old.get("source"),
        outcomes=e.get("pairs", []),
        run=run,
    )
    result = critique(candidate, rows, meter, scope, run=run)
    if result["status"] == "candidate":
        if result["version"] in e.get("versions", []):
            return "duplicate_program"
        e.setdefault("versions", []).append(result["version"])
        e.update(route=bind(result, rows), pairs=[], suspended=[])
    return result["status"]


def vote(e, key, action, old, new, saved):
    if action not in allowed(e, candidates=True):
        raise ValueError("ineligible action")
    p = e["route"]["program"]
    if key in e["origins"] + p["origins"] or any(v["task"] == key for v in e["pairs"]):
        raise ValueError("ineligible task")
    if old is None or new is None:
        return "abstain"
    prior = action in allowed(e)
    e["pairs"].append(
        dict(task=key, action=action, router=p["version"], old=old, new=new, saved=saved)
    )
    result = assess(e, action)
    if result != "promote" and prior:
        return "rollback"
    if new and result == "promote" and action in e["suspended"]:
        e["suspended"].remove(action)
    return result


def compare(
    e, version, hit, used, main, packed, worker, meter, scope, log, *, proof_factory, received
):
    files = unpack(packed)
    targets = discover(main["task"]["task"], files, main["changes"])
    if not targets:
        return "no_target"
    proof = proof_factory(main["task"]["task"], meter, scope, generate=True)
    before = proof(files, targets)
    log["proof"] = proof.log
    if "receipt" in proof.log:
        e["probe_price"] = proof.log["receipt"]["units"]
    if proof.log["basis"] not in ("existing_failure", "reproduced_failure"):
        return "no_red_test"
    visible = visible_result(main, files, targets, before, proof)
    log["main_visible"] = visible
    if visible is None or (used and visible):
        return "abstain" if visible is None else "reuse"
    other = worker("shadow", {} if used else {version: {hit["choice"]}})
    log["shadow_fee"] = cost(other)
    if not used and not received(other, meter):
        return "undelivered"
    if not used:
        actual = other["experience"]["hits"][0]
        if (actual["choice"], actual["router"]) != (hit["choice"], hit["router"]):
            return "different_action"
    other_result = visible_result(other, files, targets, before, proof)
    log["shadow_visible"] = other_result
    baseline, candidate, delta = visible, other_result, cost(main) - cost(other)
    if used:
        baseline, candidate, delta = other_result, visible, -delta
    if not used:
        e["uses"] += 1
    return vote(e, log["task"], hit["choice"], baseline, candidate, delta)


def advance(
    prior,
    meta,
    packed,
    worker,
    meter,
    scope,
    extra,
    *,
    frozen=False,
    run=invoke,
    proof_factory=Evidence,
    received=delivered,
):
    """Return only the main result. A new program cannot help grade or solve its own sources."""
    state = copy.deepcopy(validate(prior))
    key = identify(meta)
    live = {v: allowed(e) for v, e in state["entries"].items() if allowed(e)}
    main = worker("main", live)
    paid, _ = balance(meter)
    log = dict(task=key, main_fee=cost(main), main_paid=paid, decision="observe", learning_paid=0)
    if frozen or key in state["seen"]:
        return state, dict(log, decision="frozen" if frozen else "duplicate"), main
    headroom = restrict(meter, extra)
    observe(state, main, None)
    match = opportunity(state, main)
    e = None
    try:
        if not match:
            if headroom:
                result = propose(state, meter, scope)
                log.update(decision=result["status"], created=result.get("version"))
        else:
            v, step, text = match
            e = state["entries"][v]
            log.update(asset=v, step=step)
            hits = main["experience"]["hits"]
            used = bool(hits and received(main, meter))
            if hits and hits[0].get("reason") != "unapproved":
                hit = hits[0]
            elif e.get("route"):
                local = Routed(
                    meta, packed, {v: e}, {v: e["route"]}, {v: ACTIONS}, main["budget"][0], run=run
                )
                local.calls = step
                local.fetch(e["asset"]["when"], text, step)
                hit = local.log[0] if local.log else {}
            else:
                helper = Recall(meta, packed, {v: e}, {"tool"}, run=run)
                helper.fetch(e["asset"]["when"], text, step)
                hit = helper.log[0]
            if used:
                e["uses"] += 1
            remember(e, main, step, text, hit.get("tool_output", ""))
            ctx = economics(e, min(headroom, state["credit"]), main["budget"][0])
            action, error = review(e, ctx, run=run)
            log.update(
                context=ctx,
                review=action,
                review_error=error,
                choice=hit.get("choice"),
                used=used,
                decision="reuse" if used else "wait",
            )
            if action in ("revise", "author"):
                log["decision"] = write_program(e, meter, scope, run=run)
            elif (
                action == "compare"
                and hit.get("choice") in allowed(e, candidates=True)
                and (not hits or used or hits[0].get("reason") == "unapproved")
            ):
                log["decision"] = compare(
                    e,
                    v,
                    hit,
                    used,
                    main,
                    packed,
                    worker,
                    meter,
                    scope,
                    log,
                    proof_factory=proof_factory,
                    received=received,
                )
            elif action == "compare":
                log["decision"] = "no_eligible_action"
            if used and "main_visible" not in log and hit["choice"] in allowed(e):
                # A model's wait decision cannot suppress an observable regression.
                files = unpack(packed)
                targets = discover(meta["task"], files, main["changes"])
                proof = proof_factory(meta["task"], meter, scope, generate=False)
                before = proof(files, targets) if targets else None
                log["main_visible"] = visible_result(main, files, targets, before, proof)
    except (
        OSError,
        ValueError,
        RuntimeError,
        RecursionError,
        KeyError,
        IndexError,
        TypeError,
    ) as exc:
        log.update(decision="abstain", error=type(exc).__name__)
    finally:
        final, unsettled = balance(meter)
        spent = final - paid
        log.update(learning_paid=spent, reserved=unsettled)
        state["credit"] = max(0, state["credit"] - spent - unsettled)
        if e is not None:
            e["cost"] += spent + unsettled
            if log["decision"] == "promote" and log["choice"] not in allowed(e):
                log["decision"] = "wait"
            if log.get("review") in ("revise", "author") and spent:
                e["last_price"] = spent
            if log.get("main_visible") is False and log.get("used") and log["choice"] in allowed(e):
                e["suspended"].append(log["choice"])
                log["decision"] = "suspended"
        elif "created" not in log:
            state["unassigned_cost"] += spent + unsettled
    return validate(state), log, main
