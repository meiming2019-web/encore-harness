"""Submit one repository task. The harness selects and audits any follow-up work."""

from __future__ import annotations

import argparse
import copy
import json
import os
import subprocess
import sys
import uuid
from contextlib import redirect_stdout
from pathlib import Path

from encore_harness.engine.cli import committed
from encore_harness.engine.core import MODEL, ROOT, Meter, PaymentRequired, balance, digest, save
from encore_harness.engine.sandbox import Box, pack

from . import (
    activity,
    adaptive,
    applicability,
    choice,
    control,
    craft,
    github_archive,
    global_memory,
    loops,
    navigation,
    navigation_feedback,
    navigation_layout,
    navigation_utility,
    recover_cli,
    repository,
    run_insights,
    workspace,
)
from .continuation import complete
from .evidence import PROTOCOL, Evidence
from .policy import identity, seed
from .recall import run_with_recall
from .routing import Routed

PROTOCOL_ID = "unified-v1"
WORKER_LIMITS = (26, 400000, 1900)
FOLLOWUP_ERRORS = (RuntimeError, OSError, ValueError, subprocess.SubprocessError)


class JobMeter(Meter):
    """All calls are sequential. An ambiguous charge blocks the rest of this job."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.usage = run_insights.Usage()

    def ask(self, *args, **kwargs):
        if self.payment_blocked.is_set() or balance(self)[1]:
            raise PaymentRequired("Unsettled charge. No further requests allowed.")
        purpose = activity.requesting(args[0] if args else kwargs.get("scope", ""))
        try:
            answer = super().ask(*args, **kwargs)
            self.usage.record(answer[1])
            activity.receipt(self, answer[1], purpose=purpose)
            return answer
        except (OSError, ValueError, RuntimeError) as exc:
            if balance(self)[1]:
                raise PaymentRequired("Unsettled charge. Check the job ledger.") from exc
            raise


def approved(library):
    return {v: parts for v, e in library["entries"].items() if (parts := choice.allowed(e))}


def work(
    label, policy, actions, *, meta, packed, library, meter, scope, out, navigator, guard, observe
):
    entries = {v: library["entries"][v] for v in actions}
    routes = {v: e["route"] for v, e in entries.items()}
    recall = Routed(meta, packed, entries, routes, actions, WORKER_LIMITS[0])
    return run_with_recall(
        meta,
        packed,
        entries,
        meter,
        scope + "/" + label,
        out / label,
        recall,
        ["adaptive"],
        box=workspace.RepositoryBox if meta.get("workspace") else Box,
        budget=WORKER_LIMITS,
        policy=policy,
        navigator=navigator,
        watch=loops.Watch(guard, observe=observe, evolving=True),
    )


def schedule(state, plan, trace, files, remaining):
    """Existing interventions get reviewed before spending on a new hypothesis."""
    library = state["library"]
    if choice.opportunity(library, trace):
        return "experience", dict(reason="trigger_observed")
    # Quote the new episode without adding it twice or using any future result.
    preview = dict(library, seen=list(library["seen"]), episodes=list(library["episodes"]))
    craft.observe(preview, trace, None)
    ready, estimate = craft.readiness(preview)
    quote = dict(episodes=len(preview["episodes"]), credit=preview["credit"], estimate=estimate)
    targets = control.targets_for_task(trace["task"]["task"], files)
    if targets and plan.test:
        return "policy", dict(reason="review_existing_policy", **quote)
    if ready and remaining >= estimate:
        return "experience", dict(reason="funded_history", **quote)
    if targets and plan.audit["cues"]:
        return "policy", dict(reason="check_policy", **quote)
    return "observe", dict(reason="no_test_target" if not targets else "no_cues", **quote)


def run_job(
    state, meta, files, meter, scope, out, *, verify=None, sharing=None, ranking_demo=False
):
    """Fix the primary output once, then schedule at most one follow-up family."""
    prior = copy.deepcopy(control.checked(state))
    library = choice.validate(prior.setdefault("library", craft.empty()))
    # Navigator owns the source excerpt. Do not learn ineffective prefetch edits.
    prior["locked_fields"] = ["prefetch", "radius"]
    key = applicability.fingerprint(meta["task"])
    duplicate = key in prior["seen"]
    plan = applicability.plan(prior, meta["task"], files=files)
    bucket = "repository/" + identity(plan.main)
    memory = prior.get("navigation", {}).get(bucket, {})
    packed = pack(files)
    guard = loops.policy(prior)
    observe = loops.observing(prior, evolving=True, requested=False)
    actions = {} if duplicate else approved(library)
    navigator = navigation.Navigator(
        files, meta["task"], memory, general=bool(meta.get("workspace"))
    )
    selection = None
    if memory and verify is None and not ranking_demo:
        selection = navigation_utility.select(
            prior,
            navigator,
            bucket,
            WORKER_LIMITS,
            targets=control.targets_for_task(meta["task"], files),
            blocked=bool(actions or plan.fallback),
            pending=bool(plan.test),
        )
    transfer = None
    if sharing and not duplicate:
        book, project = sharing
        transfer = book.prepare(project, meta["base"], navigator)
        if transfer["status"] == "shadow":
            activity.emit(
                "checking",
                "Testing a global candidate in the background",
                "The candidate is hidden from the agent. Only a verified edit can score it.",
                phase="prepare",
                impact="observe",
            )
    common = dict(
        meta=meta,
        packed=packed,
        library=library,
        meter=meter,
        scope=scope,
        out=out,
        guard=guard,
        observe=observe,
    )
    activity.preparing(plan, navigator)
    main = work("main", plan.main, actions, navigator=navigator, **common)
    paid, reserved = balance(meter)
    remaining = max(0, meter.cap - paid)
    event = dict(
        task=key,
        prior=prior["chain"],
        version=identity(plan.main),
        routing=plan.audit,
        status=main["status"],
        main_paid=paid,
        primary=digest(main),
        main_patch=digest(main["changes"]),
        experience=[
            {k: h[k] for k in ("version", "step", "choice", "reason", "parts") if k in h}
            for h in main["experience"]["hits"]
        ],
    )
    if selection:
        event["navigation_utility"] = selection.report
    if meta.get("workspace"):
        report = event["trace_review"] = workspace.review(main)
        activity.emit(
            "trace_review",
            "Reviewed the execution trace",
            workspace.summary(report),
            phase="verify",
        )
    if main["status"] == "PaymentRequired" or reserved or meter.payment_blocked.is_set():
        return state, dict(event, branch="stop", decision="interrupted"), main
    if verify is not None and complete(main):
        # Only the submitted worker diff enters the independent check. The grader
        # cannot provide hints, replace the solution or award navigation votes.
        activity.emit(
            "checking",
            "Checking the exported patch",
            "Running independent behavior checks and original tests in a clean container.",
            phase="verify",
        )
        check = verify(files, out / "main" / "result.diff")
        event["acceptance"] = check
        passed = check["passed"] is True
        activity.emit(
            "checking",
            "Patch verified" if passed else "Patch not verified",
            check["summary"],
            phase="verify",
        )
        if not passed:
            return state, dict(event, branch="stop", decision="abstain"), main
    if duplicate:
        return state, dict(event, branch="stop", decision="duplicate"), main

    if meta.get("workspace") and not workspace.independent_scope(main):
        # Keep the full user patch separate from the Python grader. A green check written
        # by this worker cannot authorize its own strategy, even in a mixed patch.
        activity.emit(
            "checking",
            "Checking independent evidence",
            "This patch includes changes outside the original Python verification scope. "
            "Agent-run checks are shown separately.",
            phase="verify",
        )
        event.update(branch="workspace", decision="manual_review")
        if selection and selection.active:
            selection.record(prior, event)
            if not complete(main):
                event.update(branch="recovery", learning_committed=True)
                prior["chain"] = digest(event)
                return prior, event, main
        if not complete(main):
            return state, event, main
        prior["seen"].append(key)
        loops.learn(prior, key, main)
        event.update(learning_committed=True)
        prior["chain"] = digest(event)
        return prior, event, main

    shadow_started = False

    def shadow(policy, offers, *, test_ranking=False):
        nonlocal shadow_started
        if shadow_started or balance(meter)[1] or meter.payment_blocked.is_set():
            raise RuntimeError("Comparison unavailable")
        shadow_started = True
        activity.emit(
            "comparison",
            "Starting a comparison",
            "A separate worker will try the same task. Its patch cannot replace the original.",
            phase="verify",
            impact="compare",
            worker="shadow",
        )
        # Keep navigation fixed for every other comparison family.
        peer = navigation.Navigator(
            files, meta["task"], memory, general=bool(meta.get("workspace"))
        )
        if selection and not selection.active and not test_ranking:
            navigation_utility.withhold(peer)
        global_memory.apply(peer, transfer)
        other = work(
            "shadow",
            policy,
            offers,
            navigator=peer,
            **common,
        )
        event["shadow"] = dict(status=other["status"], trace=digest(other))
        if other["status"] == "PaymentRequired" or balance(meter)[1]:
            raise RuntimeError("Unsettled comparison")
        if test_ranking:
            # The ranking controller checks scope and accounts for unfinished peers.
            return other
        if meta.get("workspace") and not workspace.independent_scope(other):
            raise ValueError("Comparison changed files outside the verified scope.")
        if other["status"] in ("Budget", loops.EXIT):
            raise RuntimeError("Incomplete comparison")
        return other

    if not complete(main):
        # The shipped recovery policy can only stop or request one read-only review.
        def no_restart(_):
            raise ValueError("A second primary run is disabled")

        activity.emit(
            "checking",
            "Checking for a draft",
            "An unfinished change may qualify for a read-only review.",
            phase="verify",
        )
        recovery = recover_cli.recover(
            main, packed, recover_cli.program("auto"), meter, remaining, no_restart, scope
        )
        event.update(branch="recovery", decision=recovery["action"], recovery=recovery)
        if balance(meter)[1] or meter.payment_blocked.is_set():
            return state, dict(event, decision="interrupted"), main
        if selection and selection.active:
            # A failed deployment cannot disappear from the evidence just
            # because there is no patch. No positive vote or seen key is added.
            selection.record(prior, event)
            if main["status"] != loops.EXIT:
                event.update(learning_committed=True)
                prior["chain"] = digest(event)
                return prior, event, main
        if main["status"] == loops.EXIT:
            # Allow the next comparable run to continue past the intervention.
            # No experience, policy or navigation credit for this incomplete task.
            loops.learn(prior, key, main)
            event.update(loop_audit_due=True, learning_committed=True)
            prior["chain"] = digest(event)
            return prior, event, main
        return state, event, main

    if selection and selection.active:
        # Deploy the qualified ranking alone. A pending child can still
        # be tested on tasks without a proven ranking intervention.
        branch, reason = "observe", dict(reason="qualified_ranking")
    elif remaining:
        branch, reason = schedule(prior, plan, main, files, remaining)
    else:
        branch, reason = "observe", dict(reason="no_headroom")
    if selection and (selection.active or (branch != "experience" and paid > 0)):
        selection.inspect(main, navigator)
        if branch != "experience" and selection.should_compare(main, paid, remaining):
            branch, reason = "navigation", dict(reason="check_ranking")
    event.update(branch=branch, schedule=reason, decision="observe")
    activity.checking(reason["reason"])
    updated = prior
    pair = None
    try:
        if branch == "navigation":
            peer = shadow(plan.main, actions, test_ranking=True)
            pair = selection.compare(main, peer, paid, balance(meter)[0] - paid)
            if not pair:
                event["decision"] = "abstain"
        elif branch == "experience":

            def compare_asset(label, offers):
                if label == "main":
                    if offers != actions:
                        raise ValueError("Primary experience changed")
                    return main
                return shadow(plan.main, offers)

            learned, report, _ = choice.advance(
                library, meta, packed, compare_asset, meter, scope, remaining
            )
            updated["library"] = learned
            event.update(learning=report, decision=report["decision"])
        elif branch == "policy":

            def compare_policy(label, policy):
                if label == "main":
                    if policy != plan.main:
                        raise ValueError("Primary policy changed")
                    return main
                # No experience matched the primary. Isolate the policy edit.
                return shadow(policy, {})

            proof = Evidence(meta["task"], meter, scope, generate=bool(plan.test or plan.fallback))
            updated, report, _ = control.step(
                prior, meta, packed, compare_policy, meter, scope, check=proof, contextual=True
            )
            event.update(learning=report, evidence=proof.log, decision=report["decision"])
            if report.get("proposal", {}).get("event") == "propose":
                event["decision"] = "propose"
    except FOLLOWUP_ERRORS as exc:
        updated = prior
        event.update(decision="abstain", followup_error=type(exc).__name__)

    if balance(meter)[1] or meter.payment_blocked.is_set():
        return state, dict(event, decision="interrupted", learning_committed=False), main
    if selection:
        attempted = branch == "navigation"
        selection.record(
            updated,
            event,
            attempted=attempted,
            extra=balance(meter)[0] - paid if attempted else 0,
            pair=pair,
        )
    if key not in updated["seen"]:
        loops.learn(updated, key, main)
        updated["seen"].append(key)
    if control.identify(meta) not in updated["library"]["seen"]:
        craft.observe(updated["library"], main, None)
    activity.emit(
        "checking",
        "Checking file-selection clues",
        "Only a verified edit can teach the harness where to look next time.",
        phase="verify",
    )
    navigation_feedback.feedback(
        updated,
        event,
        main,
        navigator,
        bucket,
        None,
        checked_signal=selection.signal if selection else None,
    )
    navigation_layout.remember(updated, event, files, main, bucket)
    global_memory.finish(transfer, event, main, navigator)
    event["learning_committed"] = True
    updated["chain"] = digest(event)
    return updated, event, main


def arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="Committed Python repository")
    parser.add_argument("--task", default="", help="Describe the change in plain language")
    parser.add_argument(
        "--cap", type=float, default=0.50, help="Total job cap in CNY (default 0.50)"
    )
    parser.add_argument(
        "--inspect", action="store_true", help="Read local history without inference"
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help=(
            "Authorize DeepSeek requests for the task, code excerpts, command outputs and learning "
            "history, and run Docker. Without this flag only preview the task."
        ),
    )
    opts = parser.parse_args(argv)
    if not 0 < opts.cap <= 100 or round(opts.cap * 1e8) == 0:
        parser.error("Provide a positive cap up to 100 CNY")
    if opts.inspect and (opts.task or opts.live) or not opts.inspect and not opts.task.strip():
        parser.error("Provide --task or use --inspect alone")
    if opts.live and not os.environ.get("DEEPSEEK_API_KEY"):
        parser.error("Set DEEPSEEK_API_KEY for --live")
    return opts


class RepositoryChanged(ValueError):
    """A local run no longer matches the revision the caller approved."""


def main(
    argv=None,
    *,
    expected_commit=None,
    github_url=None,
    from_archive=False,
    bundled=False,
    initial_votes=None,
    verify=None,
):
    opts = arguments(argv)
    origin = ["github", github_url.lower()] if github_url else str(opts.repo.resolve())
    if bundled:
        # Example history must never affect a manually connected repository.
        origin = ["bundled", origin, expected_commit]
    if initial_votes is not None or verify is not None:
        if not (bundled and from_archive and initial_votes and verify):
            raise ValueError("Incomplete bundled exercise")
        # Different task texts (including translations) must never vote for each other.
        origin.extend([digest(initial_votes), applicability.fingerprint(opts.task)])
    stream = digest(
        [
            "repository-text-v1" if expected_commit is not None else PROTOCOL_ID,
            MODEL,
            identity(seed()),
            PROTOCOL,
            applicability.PROTOCOL,
            navigation.PROTOCOL,
            origin,
        ]
    )
    root = ROOT / "unified" / "streams" / stream
    with control.locked(root) as state:
        if initial_votes:
            bucket = "repository/" + identity(seed())
            state.setdefault("navigation", {}).setdefault(bucket, initial_votes)
        library = choice.validate(state.get("library", craft.empty()))
        summary = dict(stream=stream, history=len(state["seen"]), cap=opts.cap)
        if opts.inspect:
            print(
                json.dumps(
                    dict(
                        summary,
                        status="inspection",
                        paid_requests=0,
                        navigation_examples=sum(
                            len(v) for v in state.get("navigation", {}).values()
                        ),
                        policy_trials=len(state.get("trials", [])),
                        navigation_trials=navigation_utility.summaries(state),
                        episodes=len(library["episodes"]),
                        experience=adaptive.describe(library),
                        chain=state["chain"],
                    )
                )
            )
            return
        if opts.live:
            activity.emit(
                "monitoring",
                "Preparing the repository",
                "Reading committed files into a separate working copy.",
                phase="prepare",
            )
        if from_archive:
            if not github_url or not expected_commit:
                raise RepositoryChanged("An archive requires a pinned GitHub commit.")
            base, files = expected_commit, github_archive.read(opts.repo, expected_commit)
        else:
            base, files = (
                repository.snapshot(opts.repo)
                if expected_commit is not None or github_url
                else committed(opts.repo)
            )
        if expected_commit is not None and base != expected_commit:
            raise RepositoryChanged("The repository changed before the run started.")
        if not opts.live:
            plan = applicability.plan(state, opts.task, files=files)
            bucket = "repository/" + identity(plan.main)
            memory = state.get("navigation", {}).get(bucket)
            if memory and verify is None:
                preview = navigation_utility.select(
                    state,
                    navigation.Navigator(
                        files, opts.task, memory, general=expected_commit is not None
                    ),
                    bucket,
                    WORKER_LIMITS,
                    targets=control.targets_for_task(opts.task, files),
                    blocked=bool(approved(library) or plan.fallback),
                    pending=bool(plan.test),
                    preview=True,
                )
                summary["navigation_preview"] = preview.report
            print(
                json.dumps(
                    dict(
                        summary,
                        status="preview",
                        files=len(files),
                        commit=base,
                        paid_requests=0,
                        version=identity(plan.main),
                        routing=plan.audit,
                        approved_actions={k: sorted(v) for k, v in approved(library).items()},
                    )
                )
            )
            return
        # Read completed evidence before creating this job. The worker and any
        # comparison use one frozen selection even if another project finishes.
        sharing = None
        if expected_commit is not None and not bundled:
            from . import memory_index

            project = (
                global_memory.project(github_url)
                if github_url
                else global_memory.checkout_project(opts.repo)
            )
            if project:
                sharing = (memory_index.catalog(ROOT), project)
        job = uuid.uuid4().hex
        out = root / "jobs" / job
        meter = JobMeter(opts.cap, True, root=out)
        meta = dict(
            base=base, task=opts.task, id=digest([base, opts.task]), source=github_url or "local"
        )
        if expected_commit is not None:
            meta["workspace"] = True
        try:
            # Mini prints a startup banner on its first import. Reserve stdout for JSON.
            with redirect_stdout(sys.stderr):
                checks = {"verify": verify} if verify is not None else {}
                if bundled and expected_commit is None:
                    # The isolated three-part teaching exercise demonstrates
                    # localization votes only. Never buy a trial for this demo.
                    checks["ranking_demo"] = True
                if sharing is not None:
                    checks["sharing"] = sharing
                updated, event, trace = run_job(
                    state, meta, files, meter, "unified/" + job, out, **checks
                )
        except FOLLOWUP_ERRORS as exc:
            paid, reserved = balance(meter)
            event = dict(
                status="error",
                error=type(exc).__name__,
                decision="stop",
                paid_cny=paid / 1e8,
                reserved_cny=reserved / 1e8,
                review_required=True,
            )
            save(out / "decision.json", event)
            activity.emit(
                "interrupted",
                "Run interrupted",
                "Execution stopped. Check the local audit before trying again.",
                phase="finish",
            )
            print(json.dumps(dict(event, directory=str(out.resolve()))))
            raise SystemExit(2) from exc
        if event.get("learning_committed"):
            control.commit(updated, event, out, root)
        else:
            save(out / "decision.json", event)
        paid, reserved = balance(meter)
        activity.finish(
            event,
            paid,
            bool(trace["changes"]),
            ranking=activity.ranking_delta(event, state, updated),
        )
        nav = event.get("navigation", {})
        review = event.get("recovery", {}).get("selected") == "first"
        print(
            json.dumps(
                dict(
                    summary,
                    status=trace["status"],
                    branch=event["branch"],
                    decision=event["decision"],
                    next_history=len(updated["seen"]),
                    navigation_feedback=nav.get("outcome"),
                    navigation_signal=nav.get("verification"),
                    insights=run_insights.report(state, updated, event, trace, meter.usage),
                    review_recommended=review,
                    review_required=True,
                    accepted_by_independent_tests=event.get("acceptance", {}).get("passed"),
                    verification=event.get("acceptance", {}).get("summary"),
                    output=str((out / "main" / "result.diff").resolve())
                    if trace["changes"]
                    else None,
                    audit=str((out / "decision.json").resolve()),
                    main_cny=event["main_paid"] / 1e8,
                    followup_cny=(paid - event["main_paid"]) / 1e8,
                    paid_cny=paid / 1e8,
                    reserved_cny=reserved / 1e8,
                )
            )
        )
        if event["decision"] == "interrupted" or not complete(trace):
            raise SystemExit(3 if review else 2)


if __name__ == "__main__":
    main()
