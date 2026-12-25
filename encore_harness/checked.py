"""Execute Mini with a decision point after each real shell operation."""

from __future__ import annotations

import time

from encore_harness.engine.cli import release
from encore_harness.engine.core import digest, lockfile, save
from encore_harness.engine.grading import exercise, success
from encore_harness.engine.sandbox import Box, patch, unpack

from .stopping import EMPTY, decide, event, event_kind
from .witness import Witness, regression, targets


class Controls:
    """Test only pristine repository files with the proposed production delta overlaid."""

    def __init__(self, task, files, check=exercise):
        self.task, self.files, self.check = task, files, check
        self.cache = {}
        self.observed = {}
        self.seconds = 0.0

    def evaluate(self, changes):
        key = digest(changes)
        if key in self.observed:
            return self.observed[key]
        start = time.monotonic()
        paths = targets(self.task, self.files, changes)
        info = dict(status="unavailable", paths=paths)
        if paths:
            group = tuple(paths)
            if group not in self.cache:
                self.cache[group] = self.check(self.files, paths)
            before = self.cache[group]
            after = self.check({**self.files, **{k: v.encode() for k, v in changes.items()}}, paths)
            status = regression(before, after)
            if (
                before["rc"] == 1
                and not before["errors"]
                and success(after)
                and "failed" in before["cases"].values()
                and set(before["cases"]) == set(after["cases"])
                and all(
                    after["cases"][k] == "pass"
                    for k, v in before["cases"].items()
                    if v in ("failed", "pass")
                )
            ):
                status = "repaired_visible"
            info.update(
                status=status,
                before=digest(before),
                after=digest(after),
                tests=len(before["cases"]),
                original_passes=sum(s == "pass" for s in before["cases"].values()),
            )
        self.seconds += time.monotonic() - start
        self.observed[key] = info
        return info


class Monitor:
    def __init__(self, policy, controls, witness=None):
        self.policy, self.controls, self.witness = policy, controls, witness
        self.previous = EMPTY
        self.blocked = False
        self.events = []
        self.patches = {}
        self.selection = None

    def observe(self, step, changes, raw):
        key = digest(changes)
        if not changes:
            self.previous = EMPTY
            self.blocked = False
            return
        self.patches[key] = changes
        state = self.controls.evaluate(changes)
        note = event(step, key, self.previous, event_kind(**raw), state["status"], self.blocked)
        self.events.append(note)
        self.previous = key
        self.blocked = note["blocked"]
        if self.selection:
            return
        signal = None
        if self.policy["buy"]:
            signal = self.witness.evaluate(changes, step)["signal"]
        if decide(self.policy, note, signal) == "stop":
            self.selection = dict(
                step=step, patch=key, why="confirmed" if signal == "confirmed" else note["stage"]
            )

    def finish(self, step, changes):
        key = digest(changes)
        if changes:
            self.patches[key] = changes
        if self.selection is None:
            self.selection = dict(step=step, patch=key, why="finish")
        return self.selection


def run(meta, packed, policy, meter, scope, folder, *, shadow=False, box_factory=Box):
    from encore_harness.engine.agent import DefaultAgent, Provider, run_in_box, task_prompt

    config = release()["policy"]
    if config["mode"] != "json" or config["prefetch"] != "stack" or config["cadence"] != "progress":
        raise ValueError("unsupported worker version")
    files = unpack(packed)
    task = meta["task"]
    question = task_prompt(task, files, config)

    controls = Controls(task, files)
    witness = Witness(task, files, meter, scope) if policy["buy"] else None
    monitor = Monitor(policy, controls, witness)
    provider = Provider(meter, scope, config, 400000, 1900)
    start = time.monotonic()
    chosen = folder / "choice.json"

    class CheckedAgent(DefaultAgent):
        def step(self):
            response = super().step()
            changes = self.model.latest
            monitor.observe(len(provider.calls), changes, self.env.events[-1])
            if monitor.selection and monitor.selection["step"] == len(provider.calls):
                lockfile(
                    chosen,
                    dict(monitor.selection, version=digest(policy), prefix=digest(provider.calls)),
                )
                # The research-only shadow continues unchanged. It cannot alter the selection.
                if not shadow:
                    self.add_messages(
                        dict(
                            role="exit",
                            content="Candidate ready for review",
                            extra=dict(exit_status="StoppedForReview", submission=""),
                        )
                    )
            return response

    status, actions, final = run_in_box(
        provider, packed, files, question, 26, box_factory=box_factory, worker=CheckedAgent
    )
    selection = monitor.finish(len(provider.calls), final)
    lockfile(
        chosen,
        dict(selection, version=digest(policy), prefix=digest(provider.calls[: selection["step"]])),
    )
    selected = monitor.patches.get(selection["patch"], {})
    if selected and selection["patch"] not in controls.observed:
        controls.evaluate(selected)
    record = dict(
        task=meta,
        worker=digest(config),
        scope=scope,
        policy=policy,
        shadow=shadow,
        status=status,
        events=monitor.events,
        actions=actions,
        receipts=provider.calls,
        selection=selection,
        final=digest(final),
        patches=monitor.patches,
        controls=controls.observed,
        witness=witness.log if witness else None,
        check_seconds=round(controls.seconds, 3),
        seconds=round(time.monotonic() - start, 3),
    )
    save(folder / "trace.json", record)
    (folder / "result.diff").write_text(patch(files, selected))
    return record
