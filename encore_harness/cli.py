"""Preview a coding task, learn from verified edits or reuse a frozen policy."""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import uuid
from pathlib import Path

from encore_harness.engine import cli as legacy
from encore_harness.engine.core import MODEL, ROOT, Meter, balance, digest, save
from encore_harness.engine.sandbox import pack

from . import applicability, joint, loops, navigation, navigation_feedback, value
from .control import commit, locked, step
from .evidence import PROTOCOL, Evidence
from .policy import compact, identity, seed


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    pre = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    pre.add_argument("--policy")
    route, _ = pre.parse_known_args(args)
    if route.policy not in ("evolving", "frozen"):
        if "-h" in args or "--help" in args:
            print(
                "Online learning: python -m encore_harness.cli --policy evolving --help\n"
                "Use --policy frozen to reuse a matching confirmed version without updating it."
            )
        return legacy.main(args)
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("--policy", choices=["evolving", "frozen"], required=True)
    p.add_argument("--repo", type=Path, default=Path.cwd())
    p.add_argument("--task", default="")
    p.add_argument(
        "--inspect",
        action="store_true",
        help="Show policy changes and recent costs without sending a request or reading source files.",
    )
    p.add_argument(
        "--stream", help="Optional shared learning history name. Defaults to this repository."
    )
    p.add_argument(
        "--live",
        action="store_true",
        help="Send task and code excerpts to DeepSeek. May include a comparison, a behavioral check and a proposal.",
    )
    p.add_argument(
        "--cap", type=float, default=0.50, help="CNY cap shared by main, trial and reflection."
    )
    p.add_argument(
        "--observe-loops",
        action="store_true",
        help="Log the learned repeat limit and keep running to observe recoveries.",
    )
    p.add_argument(
        "--navigate",
        action="store_true",
        help="Rank source excerpts and suggest alternate locations after repeated reads. Uses separate history.",
    )
    p.add_argument(
        "--joint",
        action="store_true",
        help="Learn when a verified patch is ready for review. Extra paid learning is off by default.",
    )
    p.add_argument(
        "--observe-budget",
        action="store_true",
        help="Log the checkpoint and let the main worker finish, even if early review is enabled.",
    )
    p.add_argument(
        "--repro-file",
        type=Path,
        help="Trusted pytest reproduction outside the worker, for --joint or --navigate.",
    )
    p.add_argument(
        "--learn-cap",
        type=float,
        help="Within --cap, CNY allowed for extra learning requests in --joint (default 0).",
    )
    opts = p.parse_args(args)
    if not opts.joint and (opts.observe_budget or opts.learn_cap is not None):
        p.error("--observe-budget and --learn-cap require --joint")
    if opts.repro_file and not (opts.joint or opts.navigate):
        p.error("--repro-file requires --joint or --navigate")
    if opts.learn_cap is not None and (
        opts.policy == "frozen"
        or not math.isfinite(opts.learn_cap)
        or not 0 <= opts.learn_cap <= opts.cap
    ):
        p.error("Use --learn-cap only with evolving, between zero and --cap.")
    if opts.repro_file and (opts.inspect or not opts.repro_file.is_file()):
        p.error("--repro-file requires a task and a local pytest module.")
    allowance = round((opts.learn_cap or 0) * 1e8) if opts.joint else None
    if opts.inspect and (opts.live or opts.task):
        p.error("Use --inspect on its own, without --live or --task.")
    if (
        (not opts.inspect and not opts.task.strip())
        or not math.isfinite(opts.cap)
        or not 0 < opts.cap <= 100
    ):
        p.error("Provide a task and a valid positive cap up to 100 CNY.")
    if opts.stream is not None and not opts.stream.strip():
        p.error("Stream names cannot be empty.")
    topic = ["shared", opts.stream] if opts.stream else ["repo", str(opts.repo.resolve())]
    key = digest([MODEL, identity(seed()), topic, PROTOCOL, applicability.PROTOCOL])
    if opts.joint:
        key = digest([key, joint.PROTOCOL])
    if opts.navigate:
        key = digest([key, navigation.PROTOCOL])
    root = ROOT / "online" / "streams" / key
    mode = opts.policy == "evolving"
    with locked(root) as state:
        base, files = (None, None) if opts.inspect else legacy.committed(opts.repo)
        if opts.repro_file:
            if opts.repro_file.stat().st_size > 2_000_000:
                p.error("Reproduction exceeds 2 MB.")
            source_bytes = opts.repro_file.read_bytes()
            if source_bytes in files.values():
                p.error(
                    "Reproduction already present in the worker snapshot. Use a separate failing case or omit --repro-file."
                )
        plan = applicability.plan(state, opts.task, frozen=not mode or allowance == 0, files=files)
        selected = plan.main
        guard = loops.policy(state)
        observe = loops.observing(state, evolving=mode, requested=opts.observe_loops)
        if opts.navigate and not opts.joint:
            # A navigation-only stream supplies advice, never a learned stop.
            observe = True
        summary = dict(
            loop_policy=guard,
            observe_loops=observe,
            loop_audit_due=bool(state.get("loop_audit_due")),
            mode=opts.policy,
            evidence_protocol=PROTOCOL,
            stream=key,
            version=identity(selected),
            name=selected["name"],
            context=selected["context"],
            pending=plan.test is not None,
            probation=plan.audit["reason"] == "probation" and mode,
            routing=plan.audit,
            history=len(state["seen"]),
            cap=opts.cap,
        )
        if opts.navigate:
            source = "reproduction" if opts.repro_file else "repository"
            nav_bucket = source + "/" + identity(selected)
            nav_memory = state.get("navigation", {}).get(nav_bucket, {})
            summary.update(
                navigation_protocol=navigation.PROTOCOL,
                navigation_examples=len(nav_memory),
                navigation_weights=navigation.weights(nav_memory),
                navigation_scopes={
                    k: dict(examples=len(v), weights=navigation.weights(v))
                    for k, v in state.get("navigation", {}).items()
                },
            )
        if opts.joint:
            memory = state.get("budget_memory", {})
            source = "reproduction" if opts.repro_file else "repository"
            bucket = source + "/" + identity(selected)
            pending = joint.pending(state, bucket)
            observe_budget = opts.observe_budget or plan.audit["reason"] in (
                "duplicate",
                "probation",
            )
            if observe_budget:
                observe = summary["observe_loops"] = True
            summary.update(
                budget_protocol=joint.PROTOCOL,
                cycle_rules=loops.cycle_rules(state, bucket, guard["cut"]),
                budget_rule=joint.assess(memory, bucket),
                budget_audit_due=bool(pending),
                budget_audit_phases=pending,
                budget_rules=[joint.assess(memory, bucket, phase) for phase in value.PHASES],
                observe_budget=observe_budget,
                learn_cap_cny=allowance / 1e8,
            )
            if opts.inspect:
                summary["budget_rules"] = [
                    dict(joint.assess(memory, k, phase), audit_due=phase in joint.pending(state, k))
                    for k in sorted(memory)
                    for phase in value.PHASES
                ]
        if opts.inspect:
            trials = state.get("trials", [])
            branches = [
                dict(
                    parent=t["parent"],
                    child=identity(t["child"]),
                    edits=t["edits"],
                    profiles=applicability.profiles(t),
                )
                for t in trials
            ]
            confirmed = state["parent"] if state["probation"] else state["current"]
            print(
                json.dumps(
                    dict(
                        summary,
                        status="inspection",
                        paid_requests=0,
                        confirmed=identity(confirmed),
                        current=identity(state["current"]),
                        branches=branches,
                        comparison_count=sum(len(t["votes"]) for t in trials),
                        retired=state["retired"],
                        outcomes=state["outcomes"],
                        recent=state["recent"],
                        chain=state["chain"],
                    ),
                    indent=2,
                )
            )
            return
        navigator = navigation.Navigator(files, opts.task, nav_memory) if opts.navigate else None
        if navigator:
            summary["navigation_preview"] = [
                {k: v for k, v in r.items() if k != "text"}
                for r in navigator.queue[: navigation.WINDOWS]
            ]
            summary["navigation_weights"] = navigator.rules
        if not opts.live:
            print(json.dumps(dict(summary, status="preview", files=len(files), paid_requests=0)))
            return
        if not os.environ.get("DEEPSEEK_API_KEY"):
            p.error("Set DEEPSEEK_API_KEY for --live")
        from .runner import execute

        run_id = uuid.uuid4().hex
        scope = "online/" + run_id
        out = ROOT / "online" / "runs" / run_id
        packed = pack(files)
        meta = dict(base=base, id=digest([base, opts.task]), task=opts.task, source="local")
        meter = Meter(opts.cap, True, root=out)

        repro_file = (opts.repro_file.name, source_bytes) if opts.repro_file else None
        checkpoint = (
            joint.prepare(
                opts.task,
                files,
                memory,
                bucket,
                repro_file,
                observe=observe_budget,
            )
            if opts.joint
            else None
        )

        if checkpoint:
            # Until the first green is observed we do not know which audit is due.
            checkpoint.audit_phases = set(pending) if mode else set()
            checkpoint.recover = not opts.observe_budget

        def run(label, policy):
            return execute(
                meta,
                packed,
                policy,
                meter,
                scope + "/" + label,
                out / label,
                watch=loops.Watch(
                    guard,
                    observe=observe,
                    cycles=opts.joint and label == "main",
                    cycle_scope=bucket if opts.joint else None,
                    rules=summary.get("cycle_rules"),
                    evolving=mode,
                ),
                **({"checkpoint": checkpoint} if checkpoint and label == "main" else {}),
                **(
                    {
                        "navigator": navigator
                        if label == "main"
                        else navigation.Navigator(
                            files,
                            opts.task,
                            state.get("navigation", {}).get(source + "/" + identity(policy), {}),
                        )
                    }
                    if navigator
                    else {}
                ),
            )

        proof = None
        if mode and navigator and not opts.joint:
            trace = run("main", selected)
            event = dict(
                decision="interrupted"
                if trace["status"] == "PaymentRequired"
                else "duplicate"
                if applicability.fingerprint(opts.task) in state["seen"]
                else "navigate",
                version=identity(selected),
                next_version=identity(selected),
                prior=state["chain"],
                actual=compact(trace, None),
                task=applicability.fingerprint(opts.task),
            )
            updated = state
        elif mode:
            proof = Evidence(meta["task"], meter, scope, generate=bool(plan.test or plan.fallback))
            updated, event, trace = step(
                state,
                meta,
                packed,
                run,
                meter,
                scope,
                check=proof,
                contextual=True,
                learning_cap=allowance,
            )
            save(out / "evidence.json", proof.log)
        else:
            updated = state
            trace = run("main", selected)
            event = dict(
                decision="frozen",
                loop_guard=trace.get("loop_guard"),
                version=identity(selected),
                routing=plan.audit,
                prior=state["chain"],
                next_version=identity(selected),
            )
            if opts.joint:
                event.update(budget_check=trace["budget_check"], main_paid=balance(meter)[0])
            save(out / "decision.json", event)
        if navigator:
            summary["navigation_actions"] = navigator.log
            summary["navigation_context"] = trace["navigation"]["context"]
            if mode:
                summary.update(
                    navigation_feedback.feedback(
                        updated, event, trace, navigator, nav_bucket, repro_file
                    )
                )
        if mode:
            commit(updated, event, out, root)
        paid, reserved = balance(meter)
        if opts.joint:
            report = trace["budget_check"]
            summary.update(
                budget_hit=report["hit"],
                next_cycle_rules=loops.cycle_rules(updated, bucket, loops.policy(updated)["cut"]),
                budget_rule=report["rule"],
                observe_budget=report["observe"],
                observe_loops=trace["loop_guard"]["observe"],
                budget_final=report["final"],
                worker_output=str((out / "main" / "worker.diff").resolve())
                if report["final"]["restored"]
                else None,
                check_seconds=report["seconds"],
                budget_ready=report["verifier"]["ready"],
                next_budget_rule=event.get("next_budget_rule", report["rule"]),
                next_budget_audit_due=bool(joint.pending(updated, bucket)),
                next_budget_audit_phases=joint.pending(updated, bucket),
                main_paid_cny=event["main_paid"] / 1e8,
                learning_paid_cny=(paid - event["main_paid"]) / 1e8,
            )
        print(
            json.dumps(
                dict(
                    summary,
                    status=trace["status"],
                    loop_hit=(trace.get("loop_guard") or {}).get("hit"),
                    next_loop_policy=event.get("next_loop_policy", guard),
                    next_loop_audit_due=bool(updated.get("loop_audit_due")),
                    next_pending=event.get("next_pending", False),
                    next_probation=event.get("next_probation", False),
                    next_history=len(updated["seen"]),
                    main=event.get("actual") or compact(trace, None),
                    comparison=event.get("other"),
                    proposed_edits=event.get("proposal", {}).get("edits"),
                    shadow_error=event.get("shadow_error"),
                    decision=event["decision"],
                    proposal=event.get("proposal", {}).get("event"),
                    next_version=event["next_version"],
                    visible=event.get("actual", {}).get("visible"),
                    evidence=proof.log["basis"] if proof else None,
                    accepted_by_independent_tests=None,
                    review_required=True,
                    output=str((out / "main" / "result.diff").resolve()),
                    audit=str((out / "decision.json").resolve()),
                    paid_cny=paid / 1e8,
                    reserved_cny=reserved / 1e8,
                )
            )
        )
        if opts.joint and trace["status"] in (joint.EXIT, joint.RECOVERED) and trace["changes"]:
            # Distinguish a review artifact from explicit submission, also for scripts.
            raise SystemExit(3)
        if trace["status"] != "Submitted" or not trace["changes"]:
            raise SystemExit(2)


if __name__ == "__main__":
    main()
