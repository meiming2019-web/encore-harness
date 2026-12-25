"""Private events are metadata only. Public sandbox excerpts require an explicit opt-in."""

from __future__ import annotations

import re
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from itertools import zip_longest
from pathlib import PurePosixPath

from encore_harness.engine.core import balance
from encore_harness.engine.sandbox import SUBMIT

from . import demo_output

_listener = ContextVar("activity", default=None)
_NAMES = {"memory": "Memory", "sop": "Procedure", "tool": "Tool result", "all": "Combined guidance"}


@contextmanager
def listen(callback, *, demo=False):
    """Enable excerpts for public examples or explicitly opted-in local activity."""
    token = _listener.set(dict(callback=callback, totals={}, seen=set(), demo=demo is True))
    try:
        yield
    finally:
        _listener.reset(token)


def optional(function):
    @wraps(function)
    def safe(*args, **kwargs):
        if _listener.get() is not None:
            try:
                return function(*args, **kwargs)
            except Exception:
                # Display failures must never interrupt the model or alter a decision.
                return None

    return safe


@optional
def emit(
    kind,
    title,
    detail,
    *,
    phase="execute",
    impact="observe",
    actor="harness",
    worker=None,
    path=None,
    output=None,
):
    state = _listener.get()
    row = dict(
        actor=actor,
        kind=kind,
        title=title,
        detail=detail,
        phase=phase,
        impact=impact,
        **state["totals"],
    )
    if worker:
        row["worker"] = worker
    if worker == "shadow":
        row.update(phase="verify", impact="compare")
    if path:
        name = PurePosixPath(path).name
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,62}", name) and not re.search(
            r"secret|token|password|credential|api_?key|sk-|[0-9a-f]{16}", name, re.I
        ):
            row["file"] = name
    if state["demo"] and output:
        row["output"] = demo_output.public(output)
    state["callback"](row)


@optional
def requesting(scope):
    """Announce the attempt. Return a safe label for a later, metered response."""
    if scope.endswith("/review"):
        emit(
            "review",
            "Requesting a draft review",
            "The reviewer can inspect this draft but cannot change it.",
            phase="verify",
        )
        return "Draft review"
    elif scope.endswith("/probe"):
        emit(
            "checking",
            "Requesting a focused test",
            "The current tests did not reproduce the problem. A new check might.",
            phase="verify",
        )
        return "Focused test"
    elif scope.endswith("/propose"):
        emit(
            "authoring",
            "Drafting a strategy",
            "Looking for ways to reduce repeated work. Any change still needs testing.",
            phase="learn",
        )
        return "Strategy proposal"
    elif "/create/" in scope:
        emit(
            "authoring",
            "Drafting a lesson",
            "Looking for a useful pattern across earlier tasks. The model may decline.",
            phase="learn",
        )
        return "Lesson"
    elif "/router/" in scope or scope.endswith(("/critique", "/correction")):
        emit(
            "authoring",
            "Drafting a decision rule",
            "Working out when to offer a lesson and when to skip it.",
            phase="learn",
        )
        if scope.endswith("/critique"):
            return "Rule critique"
        if scope.endswith("/correction"):
            return "Rule correction"
        return "Decision rule"


@optional
def receipt(meter, bill, *, purpose=None):
    state = _listener.get()
    key = bill.get("key")
    if key and key in state["seen"]:
        return
    if key:
        state["seen"].add(key)
    totals = state["totals"]
    if "input" in bill and "output" in bill:
        totals["tokens"] = totals.get("tokens", 0) + bill["input"] + bill["output"]
    totals["paid_cny"] = balance(meter)[0] / 1e8
    # Meter.ask verifies the provider response and usage. Runner callbacks can
    # report the same receipt again, or provide only partial accounting data.
    if (
        purpose
        and key
        and bill.get("reply")
        and bill.get("units", 0) > 0
        and bill.get("input", 0) > 0
        and bill.get("output", -1) >= 0
    ):
        emit(
            "model_reply",
            purpose + " response received",
            "The model returned a response. The harness still needs to check it.",
            phase="verify",
        )


@optional
def preparing(plan, navigator):
    from .policy import identity

    reason = plan.audit["reason"]
    info = dict(
        facts=[
            ["Execution policy", identity(plan.main)[:10]],
            ["Selection", reason.replace("_", " ")],
        ]
    )
    if reason == "confirmed":
        emit(
            "policy",
            "Using a tested strategy",
            "Earlier comparisons support this approach for similar tasks.",
            output=info,
            phase="prepare",
            impact="intervene",
        )
    elif reason == "probation":
        emit(
            "policy",
            "Trying a provisional strategy",
            "This approach still needs confirmation on another task.",
            output=info,
            phase="prepare",
            impact="compare",
        )
    else:
        emit(
            "policy",
            "Using the standard strategy",
            "Using the base execution settings. File ranking is evaluated separately.",
            output=info,
            phase="prepare",
        )
    output = None
    same_file = bool(navigator.rows and navigator.rows[0]["path"] == navigator.queue[0]["path"])
    changed = bool(navigator.rows and navigator.rows[0] != navigator.queue[0])
    if _listener.get()["demo"] and navigator.queue:
        first = navigator.queue[0]
        original = navigator.rows[0]["path"]
        if changed and same_file:
            original += f":{navigator.rows[0]['line']}"
        output = dict(
            facts=[
                ["Without history", original],
                ["Selected excerpt", f"{first['path']}:{first['line']}"],
                ["Candidate locations", len(navigator.queue)],
                ["Selection signal", first["reason"]],
                *[
                    [k.replace("_", " ").capitalize() + " weight", v["weight"]]
                    for k, v in navigator.rules.items()
                    if v["weight"]
                ],
            ]
        )
    if changed:
        title = "Changed the starting excerpt" if same_file else "Changed the starting file"
        detail = (
            "Past verified edits moved another location in the same file to the top of the list."
            if same_file
            else "Past verified edits moved another file to the top of the list."
        )
        if getattr(navigator, "global_rule", None):
            title = "Using a cross-project file preference"
            detail = (
                "A verified global rule changed the first suggestion. Delivery is still pending."
            )
        emit(
            "navigation",
            title,
            detail,
            path=navigator.queue[0]["path"],
            phase="prepare",
            impact="intervene",
            output=output,
        )
    else:
        emit(
            "monitoring",
            "Watching the run",
            "The agent starts with the usual file order. Help is optional.",
            phase="prepare",
            output=output,
        )


def _action(command):
    # Mini often prefixes an inspection or test with a change to the sandbox root.
    cmd = re.sub(r"^cd[ \t]+/job/?[ \t]*&&[ \t]*", "", command.strip())
    if cmd == SUBMIT:
        return "submit"
    if re.match(r"^(?:python(?:3(?:\.\d+)?)?\s+-m\s+)?(?:pytest|unittest)(?:\s|$)", cmd):
        return "test"
    if re.match(
        r"^(?:(?:npm|yarn|pnpm|go|cargo|bun|deno)\s+(?:run\s+)?test|node\s+--test|mvn\s+test|dotnet\s+test)(?:\s|$)",
        cmd,
    ):
        return "test"
    if re.match(r"^(?:sed\s+-i|apply_patch\b|patch\b|edit\b)", cmd):
        return "edit"
    if re.match(r"^(?:cat|head|tail|grep|find|ls|sed|nl|wc|rg)\b", cmd):
        return "read"
    return "command"


def _test_counts(output, failed):
    """Read counts only from a final, recognized test summary. Never quote log lines."""
    lines = output.rstrip().splitlines()
    if not lines:
        return ""
    last = lines[-1].strip("= ")
    count = r"[0-9]{1,7}"
    if re.fullmatch(r"(?:OK|FAILED)(?: \([^)]+\))?", last):
        if last.startswith("FAILED") != failed:
            return ""
        ran = re.fullmatch(
            rf"Ran ({count}) tests? in [0-9.]+s",
            next((line for line in reversed(lines[:-1]) if line.strip()), ""),
        )
        if not ran:
            return ""
        total = int(ran[1])
        parts = [f"Ran {total} test{'s' if total != 1 else ''}"]
        for key, n in re.findall(rf"[(,] *(failures|errors|skipped)=({count})(?=[,)])", last):
            label = {
                "failures": "failed",
                "errors": "error" if int(n) == 1 else "errors",
                "skipped": "skipped",
            }[key]
            parts.append(f"{int(n)} {label}")
        return ", ".join(parts)
    summary = re.sub(r" in [0-9.]+s(?: \([0-9:]+\))?$", "", last)
    counts = {}
    for part in summary.split(", "):
        match = re.fullmatch(
            rf"({count}) (failed|passed|skipped|xfailed|xpassed|deselected|errors?|warnings?)", part
        )
        if not match or match[2] in counts:
            return ""
        counts[match[2]] = int(match[1])
    if not counts.get("failed" if failed else "passed") or (not failed and counts.get("failed")):
        return ""
    return ", ".join(f"{n} {key}" for key, n in counts.items() if not key.startswith("warning"))


def _node_counts(output, failed):
    """Recognize the TAP footer from a standalone node --test invocation."""
    rows = re.findall(r"(?m)^# (tests|pass|fail|skipped|cancelled|todo) (\d{1,7})\s*$", output)
    counts = {name: int(value) for name, value in rows}
    if len(rows) != len(counts) or not {"tests", "pass", "fail"} <= counts.keys():
        return ""
    if not counts["tests"] or sum(counts.values()) != 2 * counts["tests"]:
        return ""
    if failed != bool(counts["fail"]) or (not failed and not counts["pass"]):
        return ""
    return f"{counts['pass']} passed, {counts['fail']} failed out of {counts['tests']} tests"


def _edit_detail(changed, files, previous, current):
    count = len(changed)
    text = f"{count} file{'s' if count != 1 else ''} changed"
    if count == 1 and current is not None:
        path = next(iter(changed))
        before = (previous or {}).get(path, files.get(path))
        if isinstance(before, bytes):
            before = before.decode("utf-8", "replace")
        after = current.get(path, files.get(path))
        if isinstance(after, bytes):
            after = after.decode("utf-8", "replace")
        if isinstance(before, str) and isinstance(after, str):
            lines = zip_longest(before.splitlines(), after.splitlines())
            first = next((i for i, (old, new) in enumerate(lines, 1) if old != new), None)
            if first:
                text += f" starting at line {first}"
    return text + " in the working copy. The original checkout is untouched."


@optional
def action(worker, cmd, files, *, result=None, changed=(), previous=None, current=None):
    kind = _action(cmd)
    if kind == "submit":
        return
    demo = _listener.get()["demo"]
    filename = next((p for p in cmd.split() if p in files), None)
    data = dict(actor="agent", impact="ordinary", worker=worker, path=filename)
    if demo:
        data["output"] = dict(command=cmd)
    if result is None:
        title, detail = {
            "test": ("Running tests", "Checking the current code in the isolated workspace."),
            "edit": ("Editing code", "Attempting a change in the working copy."),
            "read": ("Inspecting the repository", "Looking for code related to the task."),
            "command": ("Running a command", "Working inside the isolated copy."),
        }[kind]
        emit(kind, title, detail, **data)
        return
    rc = result["returncode"]
    plain_test = kind == "test" and not re.search(r"[;&|\n]", cmd)
    if demo:
        data["output"].update(console=result["output"], exit=rc)
        if previous and current is not None:
            # A reverted file disappears from the sandbox's delta against the initial tree.
            changed = [*changed, *(p for p in previous if p not in current)]
        # A Python edit or read can be followed by a test in the same shell.
        # Only attribute the final status to an unpiped test with a matching summary.
        if not plain_test and re.search(
            r"(?:&&|;|\n)[ \t]*(?:python[\d.]*\s+-m\s+)?(?:pytest|unittest)\b[^;&|\n]*\s*$",
            cmd,
        ):
            plain_test = bool(_test_counts(result["output"], bool(rc)))
    exit_detail = (
        f"Exit code {rc}." if type(rc) is int and -255 <= rc <= 255 else "Nonzero exit code."
    )
    if changed:
        preview = None
        if demo:
            preview = demo_output.changes(files, list(changed), previous or {}, current or {})
            preview["exit"] = rc
        data["path"] = next(iter(changed))
        emit(
            "edited",
            "Source changed",
            _edit_detail(changed, files, previous, current),
            **dict(data, output=preview),
        )
        data["path"] = filename
        if not rc and kind != "test" and not (demo and result["output"].strip()):
            return
    if plain_test:
        output = result["output"]
        if re.match(r"^(?:cd /job/?\s*&&\s*)?node\s+--test\b", cmd.strip()):
            counts = _node_counts(output, bool(rc))
            if counts:
                emit(
                    "tests_failed" if rc else "tests_passed",
                    "Tests failed" if rc else "Tests passed",
                    counts + ". " + exit_detail + " The patch still needs review.",
                    **data,
                )
                return
        summary = _test_counts(output, bool(rc))
        if rc and re.search(r"\b[1-9]\d* failed\b|^FAILED \(", output, re.M):
            emit(
                "tests_failed",
                "Tests failed",
                (summary or "The selected tests failed") + ". " + exit_detail,
                **data,
            )
            return
        if not rc and re.search(r"\b[1-9]\d* passed\b|^OK$", output, re.M):
            emit(
                "tests_passed",
                "Tests passed",
                (summary or "The selected tests passed") + ". The patch still needs review.",
                **data,
            )
            return
    if rc:
        emit(
            "command_failed",
            "Command did not succeed",
            exit_detail,
            **data,
        )
    elif kind == "test" and not plain_test:
        emit(
            "command_done",
            "Test command finished",
            "A compound shell command completed. Its exit code alone cannot confirm the test result.",
            **data,
        )
    elif kind == "read":
        emit("read_done", "Inspection finished", "The result is available to the agent.", **data)
    else:
        emit(
            "command_done",
            "Command finished",
            "The command completed without an error code.",
            **data,
        )


@optional
def matched(worker, recall):
    hit = recall.log[0]
    if hit.get("note"):
        emit(
            "recall_pending",
            "Found relevant experience",
            "A suggestion is ready. Delivery to the model is still unconfirmed.",
            worker=worker,
        )
    else:
        reason = {
            "unapproved": "This suggestion has not earned approval.",
            "tool_error": "The read-only check failed.",
            "no_margin_or_incomplete": "The suggestion was incomplete or too costly to include.",
            "no_opportunity": "There is no expected benefit for the remaining work.",
        }.get(hit.get("reason"), "The suggestion was not selected for this step.")
        emit("recall_skipped", "Skipped a suggestion", reason, worker=worker)


@optional
def delivered(provider):
    from .library import delivered as confirmed

    hits = provider.recall.log if provider.recall is not None else []
    if not hits or provider.reported_hint or not hits[0].get("note"):
        return
    if not confirmed(dict(experience=dict(hits=hits), receipts=provider.calls), provider.meter):
        return
    provider.reported_hint = True
    name = _NAMES.get(hits[0].get("choice"), "Guidance")
    detail = "The model request included this suggestion from an earlier task."
    if provider.worker_label == "main":
        item = hits[0]
        entry = next(
            (
                e
                for version, e in getattr(provider.recall, "pool", [])
                if version == item.get("version")
            ),
            {},
        )
        count = sum(pair["action"] == item.get("choice") for pair in entry.get("pairs", []))
        if count:
            trigger = "The task" if item.get("when") == "issue" else "A command result"
            detail = f"{trigger} matched a lesson checked in {count} earlier comparisons. The model received it."
    emit(
        "recall",
        name + " delivered",
        detail,
        worker=provider.worker_label,
        impact="intervene",
        output=dict(hint=hits[0]["note"]),
    )


@optional
def final_patch(worker, files, changes):
    """Save the main patch separately so a later comparison cannot replace its preview."""
    state = _listener.get()
    if not state["demo"] or not changes:
        return None
    preview = demo_output.changes(files, sorted(changes), {}, changes)
    if worker == "main":
        state["main_patch"] = preview
    return preview


@optional
def checking(reason):
    text = {
        "trigger_observed": (
            "Checking a past lesson",
            "A familiar situation appeared. Checking whether the lesson is useful here.",
        ),
        "funded_history": (
            "Looking for a reusable lesson",
            "Repeated costs across tasks justify asking for a candidate.",
        ),
        "review_existing_policy": (
            "Checking a proposed strategy",
            "A previous proposal matches this task. A fair comparison needs a failing test.",
        ),
        "check_policy": (
            "Checking the submitted change",
            "Looking for a reproducible failure and opportunities to reduce wasted work.",
        ),
        "no_headroom": ("No budget for follow-up", "Only local checks can run now."),
        "no_test_target": (
            "No separate check selected",
            "The harness could not select a test for its own comparison. Agent-run tests are shown separately.",
        ),
    }
    title, detail = text.get(
        reason, ("Reviewing the run", "Checking whether this task offers useful evidence.")
    )
    emit("checking", title, detail, phase="verify")


@optional
def ranking_delta(event, before, after):
    from .navigation import weights

    bucket = event.get("navigation", {}).get("bucket")
    if not bucket:
        return []
    previous, current = (weights(s.get("navigation", {}).get(bucket, {})) for s in (before, after))
    result = []
    for key in sorted(previous.keys() | current.keys()):
        old, new = (w.get(key, {}).get("weight", 0) for w in (previous, current))
        if old != new:
            result.append([key.replace("_", " ").capitalize() + " weight", f"{old:g} → {new:g}"])
    return result


@optional
def finish(event, paid, has_patch, *, ranking=None):
    """Publish durable decisions only after the CLI has saved the audit and any state."""
    _listener.get()["totals"]["paid_cny"] = paid / 1e8
    report = event.get("learning", {})
    action = (
        _NAMES.get(report.get("choice"), "Guidance")
        if event.get("branch") == "experience"
        else "Strategy"
    )
    decision = event["decision"]
    nav = event.get("navigation", {})
    facts = [["Decision", decision.replace("_", " ").capitalize()]]
    if nav.get("verification"):
        facts.append(["Verification", nav["verification"].replace("_", " ").capitalize()])
    if nav.get("outcome"):
        facts.append(["File-selection feedback", nav["outcome"].replace("_", " ").capitalize()])
    if event.get("navigation", {}).get("outcome") == "recorded":
        emit(
            "navigation",
            "Updated file ranking" if ranking else "Saved a file-selection clue",
            "Verified edits changed the weights used to choose the first source excerpt on later tasks."
            if ranking
            else "The repair added evidence. File ranking weights have not changed.",
            phase="learn",
            impact="learn",
            output=dict(facts=[*facts[1:], *(ranking or [])]),
        )
    if event.get("recovery", {}).get("selected") == "first":
        emit(
            "review",
            "Draft flagged for review",
            "The read-only check recommended this draft. It remains unsubmitted.",
            phase="verify",
        )
    elif event.get("branch") == "recovery" and decision != "interrupted":
        emit(
            "review",
            "No draft recommended",
            "The run ended without a submitted change. No repair was approved.",
            phase="verify",
        )
    else:
        outcomes = {
            "candidate": (
                "learn",
                "Saved a candidate lesson" if report.get("created") else "Saved a candidate rule",
                "Other tasks must test it before it can guide the main agent.",
            ),
            "propose": (
                "learn",
                "Proposed a strategy",
                "Future tasks must verify this change before routine use.",
            ),
            "promote": (
                "learn",
                action + " approved",
                "Separate comparisons supported this choice. It can now help later matching tasks.",
            ),
            "confirmed": (
                "learn",
                "Strategy confirmed",
                "A later comparison supported using this strategy for similar tasks.",
            ),
            "probation": (
                "compare",
                "Strategy still on trial",
                "The next matching task can try this approach before final approval.",
            ),
            "reuse": (
                "observe",
                action + " reused",
                "The suggestion reached the model. This alone cannot establish a benefit.",
            ),
            "rollback": (
                "withdraw",
                action + " withdrawn",
                "Comparison results no longer support this choice. The current patch is unchanged.",
            ),
            "suspended": (
                "withdraw",
                action + " suspended",
                "The submitted change failed a check. This choice is paused for future tasks.",
            ),
            "duplicate": (
                "observe",
                "Repeated request detected",
                "This run adds no second vote to learning history.",
            ),
            "interrupted": (
                "observe",
                "Follow-up work stopped",
                "A payment or reservation needs attention. No learning update was saved.",
            ),
            "observe": ("observe", "Run recorded", "No new strategy was approved on this task."),
            "manual_review": (
                "observe",
                "Independent verification unavailable",
                "Review the patch locally. This task gives no approval to a strategy or file ranking.",
            ),
            "wait": (
                "observe",
                "More evidence needed",
                "The current evidence does not justify a new approval.",
            ),
            "no_red_test": (
                "observe",
                "No failure reproduced",
                "Passing tests alone cannot prove that a suggestion helped.",
            ),
            "undelivered": (
                "observe",
                "Delivery unconfirmed",
                "No evidence showed the model received the suggestion, so it earned no vote.",
            ),
            "no_eligible_action": (
                "observe",
                "No eligible suggestion",
                "The proposed action is not eligible for another comparison.",
            ),
        }
        if decision not in outcomes:
            decision = "deferred"
        impact, title, detail = outcomes.get(
            decision,
            ("observe", "No new approval", "The checks did not justify adopting a change."),
        )
        proposal = report.get("proposal", {})
        if proposal.get("event") == "defer":
            detail = "The estimated savings do not cover a policy proposal yet. Execution settings stay unchanged."
            facts.extend(
                [
                    ["Execution policy", event["version"][:10]],
                    ["Proposal", "Deferred"],
                    ["Estimated opportunity", f"CNY {proposal['credit'] / 1e8:.6f}"],
                    ["Estimated proposal cost", f"CNY {proposal['forecast'] / 1e8:.6f}"],
                ]
            )
        elif proposal.get("event") == "propose":
            facts.extend(
                [
                    ["Parent", proposal["parent"][:10]],
                    ["Candidate", proposal["version"][:10]],
                    ["Proposed edits", str(proposal["edits"])],
                    ["Deployment", "Awaiting evidence"],
                ]
            )
        emit(decision, title, detail, phase="learn", impact=impact, output=dict(facts=facts))
    detail = (
        "A patch is available for human review."
        if has_patch
        else "No exportable patch was produced."
    )
    preview = _listener.get().get("main_patch", {}) if has_patch else {}
    emit(
        "finished",
        "Run complete",
        detail,
        phase="finish",
        output=dict(preview, facts=[*preview.get("facts", []), *facts]),
    )
