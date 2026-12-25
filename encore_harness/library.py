"""Opt-in online memory, model-authored procedures and read-only Python analyzers."""

from __future__ import annotations

import argparse
import copy
import fcntl
import json
import os
import uuid
from contextlib import contextmanager
from pathlib import Path

from encore_harness.engine.cli import committed
from encore_harness.engine.core import MODEL, ROOT, Meter, balance, digest, load, save
from encore_harness.engine.sandbox import pack, unpack

from .control import discover, identify, verdict, visible_result
from .craft import empty, matches, observe, propose
from .evidence import Evidence
from .policy import identity, seed
from .recall import solve
from .toolbox import screen


def check_state(state):
    if state["schema"] != 2 or len(set(state["seen"])) != len(state["seen"]):
        raise ValueError("invalid library")
    for key, e in state["entries"].items():
        if digest(e["asset"]) != key or e["status"] not in ("candidate", "active", "retired"):
            raise ValueError("invalid library entry")
        screen(e["asset"]["tool"]["source"])
        votes = e["votes"]
        if not set(e["origins"]) <= set(state["seen"]) or (
            len({v["task"] for v in votes}) != len(votes)
            or any(v["task"] not in state["seen"] or v["task"] in e["origins"] for v in votes)
        ):
            raise ValueError("invalid evidence provenance")
        if e["status"] == "active" and verdict(votes, e["cost"]) != "promote":
            raise ValueError("active entry lacks supporting votes")
    return state


@contextmanager
def locked(root):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (root / "lock").open("a+") as fp:
        fcntl.flock(fp, fcntl.LOCK_EX)
        path = root / "state.json"
        yield check_state(load(path)) if path.exists() else empty()


def relevant(state, main):
    """Only compare a candidate on an observed opportunity. Never displace an active hit."""
    key = identify(main["task"])
    for version, e in sorted(state["entries"].items(), key=lambda kv: (kv[1]["uses"], kv[0])):
        if e["status"] != "candidate" or key in e["origins"]:
            continue
        asset = e["asset"]
        if asset["when"] == "issue":
            contexts = [main["task"]["task"]]
        else:
            contexts = [r["cmd"] + "\n" + r["text"] for r in main["events"]]
        if any(matches(asset, text) for text in contexts):
            return version
    return None


def delivered(trace, meter):
    """Check what the worker really saw. Tool execution alone is not proof of delivery."""
    hits = trace["experience"]["hits"]
    if not hits or "note" not in hits[0]:
        return False
    note = hits[0]["note"]
    for b in trace["receipts"][hits[0]["step"] :]:
        key = b["key"]
        request = load(meter.root / "receipts" / key[:2] / (key + ".json"))["body"]
        if any(note in (m.get("content") or "") for m in request["messages"]):
            return True
    return False


def cost(tr):
    return sum(b["units"] for b in tr["receipts"])


def record(state, version, task, old, new, delta):
    entry = state["entries"][version]
    if (
        task not in state["seen"]
        or task in entry["origins"]
        or any(v["task"] == task for v in entry["votes"])
    ):
        raise ValueError("ineligible vote")
    if entry["status"] == "retired":
        raise ValueError("retired entry")
    if old is None or new is None:
        entry["abstentions"] += 1
        return "abstain"
    entry["votes"].append(dict(task=task, old=old, new=new, saved=delta))
    decision = verdict(entry["votes"], entry["cost"])
    if decision == "promote":
        entry["status"] = "active"
    if decision in ("regression", "more_expensive"):
        if entry["status"] == "active":
            decision = "rollback"
        entry["status"] = "retired"
    state["outcomes"].append(
        dict(name=entry["asset"]["name"], decision=decision, old=old, new=new, saved=delta)
    )
    return decision


def advance(prior, meta, packed, run, meter, scope, *, proof_factory=Evidence, received=delivered):
    """Only main is delivered. Run a matched shadow in a different disposable container."""
    state = copy.deepcopy(check_state(prior))
    key = identify(meta)
    active = {k: e for k, e in state["entries"].items() if e["status"] == "active"}
    main = run("main", active)
    log = dict(task=key, main_fee=cost(main), decision="observe")
    if key in state["seen"]:
        return state, dict(log, decision="duplicate"), main
    hits = main["experience"]["hits"]
    used = hits[0]["version"] if hits and received(main, meter) else None
    candidate = None if used else relevant(state, main)
    version = used or candidate
    if used:
        state["entries"][used]["uses"] += 1
    files = unpack(packed)
    targets = discover(meta["task"], files, main["changes"])
    proof = proof_factory(meta["task"], meter, scope, generate=bool(version))
    before = proof(files, targets) if targets else None
    visible = visible_result(main, files, targets, before, proof)
    log.update(visible=visible, evidence=proof.log, version=version, used=used)
    observe(state, main, visible)
    if version:
        entry = state["entries"][version]
        # Guard only triggered comparisons. A clean visible suite without a demonstrated
        # failure cannot justify buying a second worker or casting a vote.
        supported = proof.log["basis"] in ("existing_failure", "reproduced_failure")
        if used and visible is True:
            log["decision"] = "reuse"
        elif not supported or visible is None:
            log["decision"] = record(state, version, key, None, None, 0)
        else:
            try:
                shadow = run("shadow", {candidate: entry} if candidate else {})
                other = visible_result(shadow, files, targets, before, proof)
                log.update(shadow_fee=cost(shadow), shadow_visible=other)
                if candidate:
                    if not received(shadow, meter):
                        other = None
                    else:
                        entry["uses"] += 1
                    old, new, saved = visible, other, cost(main) - cost(shadow)
                else:
                    old, new, saved = other, visible, cost(shadow) - cost(main)
                log["decision"] = record(state, version, key, old, new, saved)
            except (RuntimeError, OSError, ValueError) as exc:
                log.update(decision="abstain", shadow_error=type(exc).__name__)
                entry["abstentions"] += 1
    else:
        try:
            log["creation"] = propose(state, meter, scope)
        except (RuntimeError, OSError, ValueError) as exc:
            log["creation"] = dict(status="unavailable", error=type(exc).__name__)
    return check_state(state), log, main


def summary(state):
    return dict(
        seen=len(state["seen"]),
        episodes=len(state["episodes"]),
        entries=[
            dict(
                version=k,
                name=e["asset"]["name"],
                status=e["status"],
                when=e["asset"]["when"],
                match=e["asset"]["match"],
                seen_by_worker=e["uses"],
                votes=len(e["votes"]),
                abstentions=e["abstentions"],
            )
            for k, e in state["entries"].items()
        ],
    )


def arguments(argv, *, adaptive=False):
    """Share preview, billing and frozen-mode checks across both library modes."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    if adaptive:
        parser.add_argument("--adaptive", action="store_true", help="Use the learned router.")
        parser.add_argument(
            "--learn-cap",
            type=float,
            default=0.10,
            help="Within --cap, CNY for follow-up calls after delivery. 0 disables them.",
        )
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--task", default="")
    parser.add_argument("--stream", help="Optional shared history for trusted public repositories")
    parser.add_argument(
        "--cap", type=float, default=0.50, help="Maximum CNY for all calls in this job"
    )
    parser.add_argument(
        "--frozen", action="store_true", help="Use only approved entries. Do not learn."
    )
    parser.add_argument(
        "--inspect", action="store_true", help="Show learning history without inference"
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Send public task, source and execution "
        "excerpts to DeepSeek, store history locally and run in Docker",
    )
    args = parser.parse_args(argv)
    if not 0 < args.cap <= 100 or (args.stream is not None and not args.stream.strip()):
        parser.error("Provide a nonempty stream name and a valid CNY cap.")
    if args.inspect and (args.task or args.live) or not args.inspect and not args.task.strip():
        parser.error("Choose --inspect alone or specify a task")
    if adaptive and not 0 <= args.learn_cap <= 100:
        parser.error("Invalid learning allowance")
    if args.live and not os.environ.get("DEEPSEEK_API_KEY"):
        parser.error("Set DEEPSEEK_API_KEY before --live")
    return args


def stream_id(args, schema):
    topic = ["shared", args.stream] if args.stream else ["repo", str(args.repo.resolve())]
    return digest([schema, MODEL, identity(seed()), topic])


def main(argv=None):
    args = arguments(argv)
    stream = stream_id(args, "library-v2")
    root = ROOT / "library" / stream
    with locked(root) as state:
        if args.inspect:
            print(
                json.dumps(
                    dict(
                        summary(state),
                        outcomes=state["outcomes"],
                        path=str((root / "state.json").resolve()),
                        paid_requests=0,
                    ),
                    indent=2,
                )
            )
            return
        base, files = committed(args.repo)
        if not args.live:
            print(
                json.dumps(dict(summary(state), files=len(files), paid_requests=0, stream=stream))
            )
            return
        run_id = uuid.uuid4().hex
        out = root / "jobs" / run_id
        meter = Meter(args.cap, True, root=out)
        scope = "library/" + run_id
        meta = dict(base=base, task=args.task, id=digest([base, args.task]), source="local")
        packed = pack(files)

        def run(label, entries):
            return solve(meta, packed, entries, meter, scope + "/" + label, out / label)

        if args.frozen:
            log = dict(decision="frozen")
            trace = run(
                "main", {k: e for k, e in state["entries"].items() if e["status"] == "active"}
            )
        else:
            state, log, trace = advance(state, meta, packed, run, meter, scope)
            save(out / "state.json", state)
            save(root / "state.json", state)
        save(out / "decision.json", log)
        paid, reserved = balance(meter)
        print(
            json.dumps(
                dict(
                    summary(state),
                    status=trace["status"],
                    decision=log["decision"],
                    creation=log.get("creation", {}).get("status"),
                    main_delivery=delivered(trace, meter),
                    visible=log.get("visible"),
                    verified_independently=None,
                    review_required=True,
                    paid_cny=paid / 1e8,
                    reserved_cny=reserved / 1e8,
                    patch=str((out / "main/result.diff").resolve()),
                    audit=str((out / "decision.json").resolve()),
                )
            )
        )
        if trace["status"] != "Submitted" or not trace["changes"]:
            raise SystemExit(2)


if __name__ == "__main__":
    main()
