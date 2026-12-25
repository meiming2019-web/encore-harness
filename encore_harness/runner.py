"""Mini execution with a policy that is immutable for the lifetime of a request."""

from __future__ import annotations

import json
import re
import time

from encore_harness.engine import agent
from encore_harness.engine.core import digest, encode, load, save
from encore_harness.engine.sandbox import Box, patch, unpack
from encore_harness.engine.workflow import as_json_chat

from . import activity, loops, overlap, task_checks, workspace
from .context import Context


def _received_initial(provider, initial):
    """A planned excerpt is not evidence until it appears in the first metered request."""
    if not initial or not provider.calls:
        return False
    try:
        bill = provider.calls[0]
        key = bill["key"]
        if not re.fullmatch("[a-f0-9]{64}", key):
            return False
        record = load(provider.meter.root / "receipts" / key[:2] / (key + ".json"))
        return (
            record["scope"] == provider.scope
            and digest([record["scope"], record["body"]]) == key
            and digest(record["reply"]) == bill["reply"]
            and any(
                msg["role"] == "user" and initial in msg["content"]
                for msg in record["body"]["messages"]
            )
        )
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return False


class StreamProvider(agent.Provider):
    def __init__(self, meter, scope, policy, ceiling, limit):
        # Projection is done once here. Disable legacy sliding masking in Mini's adapter.
        super().__init__(meter, scope, {**policy, "retain": 0}, ceiling, limit)
        self.strategy = policy
        self.worker_label = "shadow" if scope.rsplit("/", 1)[-1] == "shadow" else "main"
        self.reported_hint = False
        self.context = Context()
        self.observed = {}
        self.navigator = None
        self.recall = None
        self.event_count = 0
        self.last_edit = None
        self.readable = set()
        self.hint_bytes = 0
        self.shorter_bytes = 0
        self.task_check = None
        self.telemetry = dict(
            progress_chars=0, progress_calls=0, first_edit_call=None, last_edit_call=None
        )

    def query(self, history):
        count = len(self.calls)
        view, note = self.context.project(history, self.strategy, self.steps - count, self.ceiling)
        if self.navigator:
            saved, refs = overlap.project(view, self.readable, self.context.folded)
            if refs:
                note.update(overlap_bytes=saved, references=refs)
                # Observe the size actually sent to the JSON adapter.
                self.context.last_size = len(encode(as_json_chat(view)).encode())
        note = dict(note, call=count + 1)
        self.notes.append(note)
        if note["decision"] in {"pressure", "compact"}:
            activity.emit(
                "context",
                "Shortened older results",
                "The next request keeps recent work and errors while shortening older output.",
                impact="intervene",
                worker=self.worker_label,
                output=dict(
                    facts=[
                        ["Older outputs shortened", note["folded"]],
                        ["Outputs kept in full", note["pinned"]],
                    ]
                ),
            )
        if note.get("references"):
            activity.emit(
                "dedup",
                "Replaced repeated lines",
                "The model can refer to matching lines already in its context.",
                impact="intervene",
                worker=self.worker_label,
                output=dict(facts=[["Repeated bytes removed", note["overlap_bytes"]]]),
            )
        activity.emit(
            "model",
            "Choosing the next step",
            "The model is reviewing the available information.",
            actor="agent",
            impact="ordinary",
            worker=self.worker_label,
            output=dict(facts=[["Model request", count + 1], ["Response", "Pending"]]),
        )
        try:
            reply = super().query(view)
        except RuntimeError as exc:
            if not self.navigator or str(exc) != "Spend ceiling reached":
                raise
            raise agent.LimitsExceeded(
                dict(
                    role="exit", content="Budget", extra={"exit_status": "Budget", "submission": ""}
                )
            ) from exc
        finally:
            if len(self.calls) > count:
                if self.strategy.get("mode") == "json":
                    # Compare the same chat after normal tool limits, with and without
                    # history folding and line references. Count only responses.
                    note["sent_bytes"] = self.context.last_size
                    note["raw_bytes"] = (
                        len(encode(as_json_chat(history)).encode())
                        if self.context.folded or note.get("references")
                        else self.context.last_size
                    )
                self.context.observe(self.calls[-1])
                activity.receipt(self.meter, self.calls[-1])
                activity.delivered(self)
                if self.task_check:
                    self.task_check.delivered(self.meter, self.calls[-1], len(self.calls))
                if self.recall is not None and hasattr(self.recall, "calls"):
                    # Routers price advice by remaining calls, including format errors.
                    self.recall.calls = len(self.calls)
        # Count only observed JSON progress strings, including the submit response.
        # The raw reply never enters policy memory. Character counts are not a bill.
        if self.strategy.get("mode") == "json":
            try:
                progress = json.loads(reply["content"]).get("progress")
            except (AttributeError, KeyError, TypeError, ValueError):
                progress = None
            if isinstance(progress, str):
                self.telemetry["progress_chars"] += len(progress)
                self.telemetry["progress_calls"] += 1
        for act in reply["extra"]["actions"]:
            activity.action(
                self.worker_label, act["command"], self.navigator.files if self.navigator else {}
            )
        return reply

    def format_observation_messages(self, message, outputs, template_vars):
        previous = getattr(self, "latest", {})
        old_notes = len(self.notes)
        if (
            self.navigator
            and self.policy.get("cadence") != "progress"
            and self.policy.get("guide", "off") == "off"
        ):
            self.state()
        rows = super().format_observation_messages(message, outputs, template_vars)
        current = getattr(self, "latest", {})
        if current != previous:
            self.last_edit = self.event_count + len(outputs)
            self.telemetry["first_edit_call"] = self.telemetry["first_edit_call"] or len(self.calls)
            self.telemetry["last_edit_call"] = len(self.calls)
        changed = [p for p, text in current.items() if p not in previous or previous[p] != text]
        for act, out in zip(message["extra"]["actions"], outputs, strict=True):
            activity.action(
                self.worker_label,
                act["command"],
                self.navigator.files if self.navigator else {},
                result=out,
                changed=changed if len(outputs) == 1 else (),
                previous=previous if len(outputs) == 1 else None,
                current=current if len(outputs) == 1 else None,
            )
        if any(n["adapt"] == "guide" for n in self.notes[old_notes:]):
            activity.emit(
                "guidance",
                "Suggested a next step",
                "A focused reminder was added to the next observation.",
                impact="intervene",
                worker=self.worker_label,
            )
        for act, out, row in zip(message["extra"]["actions"], outputs, rows, strict=True):
            sig = digest([act["command"], out["returncode"], out["output"]])
            # A wider reread can be intentional. Keep errors, new output and
            # widened excerpts. Shorten identical successful probes only.
            count = self.observed.get(sig, 0)
            self.observed[sig] = count + 1
            if not self.strategy["dedup"] or not count or out["returncode"] != 0:
                continue
            if (
                count == 1
                and self.strategy["widen"]
                and len(out["output"]) > self.strategy["window"]
            ):
                continue
            body, sep, hints = row["content"].partition("\n[Harness]")
            short = (
                body[:160]
                + "\n[unchanged successful result; narrow the next query]\n"
                + body[-130:]
            )
            if len(short) < len(body):
                row["content"] = short + sep + hints
                activity.emit(
                    "dedup",
                    "Shortened a repeated result",
                    "An identical successful result was shortened before the next request.",
                    impact="intervene",
                    worker=self.worker_label,
                    output=dict(facts=[["Characters removed", len(body) - len(short)]]),
                )
                self.notes.append(
                    dict(adapt="dedup", call=len(self.calls), saved_chars=len(body) - len(short))
                )
        if self.navigator:
            for act, out, row in zip(message["extra"]["actions"], outputs, rows, strict=True):
                cmd, rc, text = act["command"], out["returncode"], out["output"]
                if not rc and loops.probe(cmd):
                    self.readable.add(row["tool_call_id"])
                hint = self.navigator.observe(len(self.calls), cmd, rc, text, self.latest)
                self.hint_bytes += len(hint.encode())
                if hint:
                    item = self.navigator.log[-1]
                    verify = item["action"] == "verify"
                    activity.emit(
                        "guidance",
                        "Suggested a test" if verify else "Suggested another file",
                        "A repeated read followed a change. The agent can now check its work."
                        if verify
                        else "Reading the same code again produced no new information.",
                        impact="intervene",
                        worker=self.worker_label,
                        path=item.get("path"),
                        output=dict(facts=[["Added to the next observation", hint.strip()]]),
                    )
                if row is rows[-1] and self.policy.get("cadence") == "progress":
                    # Replace only our own exact suffix. Shell output may itself
                    # contain genuine lines that look like progress messages.
                    left = self.steps - len(self.calls)
                    paths = ", ".join(self.latest)[:250]
                    label = f"\n[Harness] Calls left: {left}. Changed source: {paths or 'none yet'}"
                    if row["content"].endswith(label):
                        short = f"\n[Harness] {left} calls left. Edits: {paths or 'none'}"
                        row["content"] = row["content"][: -len(label)] + short
                        self.shorter_bytes += len(label.encode()) - len(short.encode())
                row["content"] += hint
        if self.recall is not None:
            # Only the model sees retrieved advice. The shell, loop guard and
            # navigator all compare real evidence, including identical reads.
            for act, out, row in zip(message["extra"]["actions"], outputs, rows, strict=True):
                self.event_count += 1
                evidence = act["command"].strip() + "\n" + out["output"]
                row["content"] += self.recall.fetch("event", evidence, self.event_count)
                if self.recall.log and self.recall.log[0].get("step") == self.event_count:
                    activity.matched(self.worker_label, self.recall)
        if self.task_check and len(outputs) == len(rows) == 1:
            rows[0]["content"] += self.task_check.observe(
                len(self.calls),
                message["extra"]["actions"][0]["command"],
                outputs[0],
                previous,
                current,
                self.steps - len(self.calls),
            )
        return rows


def execute(
    meta,
    packed,
    policy,
    meter,
    scope,
    output,
    *,
    box=Box,
    budget=(26, 400000, 1900),
    watch=None,
    checkpoint=None,
    navigator=None,
    recall=None,
):
    steps, ceiling, limit = budget
    files = unpack(packed)
    if navigator and (
        navigator.task != meta["task"] or navigator.files != files or "context" not in policy
    ):
        raise ValueError("Navigation requires a matching stream snapshot")
    prompt_policy = policy.copy()
    advice = ""
    if recall is not None:
        if "context" not in policy:
            raise ValueError("Recall requires a stream policy")
        advice = recall.fetch("issue", meta["task"], 0)
        prompt_policy["skill"] += advice
    if navigator:
        prompt_policy["prefetch"] = "off"
    prompt = (
        workspace.prompt(meta["task"], policy, advice)
        if meta.get("workspace")
        else agent.task_prompt(meta["task"], files, prompt_policy)
    )
    checks_enabled = meta.get("workspace") and meta.get("task_checks", True)
    if checks_enabled:
        prompt = task_checks.GUIDE + "\n" + prompt
    if navigator:
        initial = navigator.start()
        prompt += initial
    cls = StreamProvider if "context" in policy else agent.Provider
    provider = cls(meter, scope, policy, ceiling, limit)
    if checks_enabled and isinstance(provider, StreamProvider):
        provider.task_check = task_checks.TaskChecks(files, worker=provider.worker_label)
    if recall is not None:
        provider.recall = recall
        if recall.log:
            activity.matched(provider.worker_label, recall)
    if navigator:
        provider.navigator = navigator
        provider.hint_bytes = len(initial.encode())
        # Keep the existing repeat and phase events. The next candidate already
        # supplies a specific action when the identical read was unproductive.
        if provider.policy.get("repeat"):
            provider.policy["repeat"] = "Same result. Switch probes or verify your edit."
    start = time.time()
    status, events, changes = agent.run_in_box(
        provider,
        packed,
        files,
        prompt,
        steps,
        box_factory=box,
        worker=loops.worker(watch, checkpoint) if watch or checkpoint else agent.DefaultAgent,
    )
    if isinstance(provider, StreamProvider):
        submitted = status == "Submitted" and bool(changes)
        activity.emit(
            "submitted" if submitted else "unfinished",
            "Patch submitted" if submitted else "No submitted patch",
            "The agent returned changes for review. Correctness still needs checking."
            if submitted
            else "The agent ended without submitting exportable changes.",
            actor="agent",
            impact="ordinary",
            worker=provider.worker_label,
            output=activity.final_patch(provider.worker_label, files, changes),
        )
    trace = dict(
        scope=scope,
        task=meta,
        policy=policy,
        events=events,
        receipts=provider.calls,
        notes=provider.notes,
        status=status,
        changes=changes,
        started=start,
        budget=list(budget),
        prompt=digest(prompt),
    )
    if isinstance(provider, StreamProvider):
        trace["telemetry"] = dict(provider.telemetry)
    if navigator:
        trace["navigation"] = dict(
            actions=navigator.log,
            weights=navigator.rules,
            initial=navigator.initial_ranking(_received_initial(provider, initial)),
            context=dict(
                suggestion_bytes_once=provider.hint_bytes,
                progress_bytes_removed_once=provider.shorter_bytes,
                overlap_bytes_across_requests=sum(
                    n.get("overlap_bytes", 0)
                    for n in provider.notes
                    if n.get("call", 0) <= len(provider.calls)
                ),
            ),
        )
    if getattr(provider, "task_check", None):
        trace["task_check"] = provider.task_check.report()
    if meta.get("workspace") and getattr(provider, "latest", None) == changes:
        trace["last_edit"] = provider.last_edit
    if watch:
        trace["loop_guard"] = dict(
            version=watch.policy["version"],
            cut=watch.policy["cut"],
            observe=watch.observe,
            hit=watch.hit,
        )
    if checkpoint:
        trace["status"] = checkpoint.finish(len(provider.calls), changes, status)
        trace["budget_check"] = checkpoint.report()
        if checkpoint.final["restored"]:
            output.mkdir(parents=True, exist_ok=True)
            (output / "worker.diff").write_text(patch(files, changes), encoding="utf-8")
        if checkpoint.chosen is not None:
            trace["changes"] = changes = checkpoint.chosen
    trace["ended"] = time.time()
    save(output / "trace.json", trace)
    render = workspace.render_patch if meta.get("workspace") else patch
    (output / "result.diff").write_text(render(files, changes), encoding="utf-8")
    return trace
