"""Mini run with a separate, immutable reproduction. Optional paired shadow for research."""

from __future__ import annotations

import time

from encore_harness.engine.cli import release
from encore_harness.engine.core import digest, lockfile, save
from encore_harness.engine.sandbox import Box, patch, unpack

from .repro import Reproduction


def run(meta, packed, fixture, meter, scope, folder, *, steps=26, shadow=False, box_factory=Box):
    from encore_harness.engine.agent import (
        DefaultAgent,
        LimitsExceeded,
        Provider,
        run_in_box,
        task_prompt,
    )

    config = release()["policy"]
    files = unpack(packed)
    task = meta["task"]
    gate = Reproduction(task, files, fixture["name"], fixture["source"].encode())
    start = time.monotonic()
    chosen = None
    saved = {}
    checks = []
    question = task_prompt(task, files, config)

    class BudgetedProvider(Provider):
        def query(self, history):
            try:
                return super().query(history)
            except RuntimeError as err:
                if str(err) != "Spend ceiling reached":
                    raise
                raise LimitsExceeded(
                    dict(
                        role="exit",
                        content="Budget",
                        extra=dict(exit_status="Budget", submission=""),
                    )
                ) from err

    model = BudgetedProvider(meter, scope, config, 400000, 1900)

    def select(changes, reason):
        nonlocal chosen
        chosen = dict(
            step=len(model.calls),
            patch=digest(changes),
            why=reason,
            prefix=digest(model.calls),
            fixture=gate.log["source"],
        )
        lockfile(folder / "choice.json", chosen)
        saved.update(changes)

    class ReproAgent(DefaultAgent):
        def step(self):
            response = super().step()
            if chosen is not None or not gate.ready:
                return response
            delta = self.model.latest
            if delta:
                result = gate.evaluate(delta)
                checks.append(
                    dict(step=len(model.calls), patch=digest(delta), signal=result["signal"])
                )
                if result["signal"] == "reproduced_and_fixed":
                    select(delta, "reproduction")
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
        model, packed, files, question, steps, box_factory=box_factory, worker=ReproAgent
    )
    if chosen is None:
        select(final, "finish")
    record = dict(
        scope=scope,
        task=meta,
        worker=digest(config),
        selection=chosen,
        checks=checks,
        evidence=gate.log,
        receipts=model.calls,
        actions=actions,
        shadow=shadow,
        selected=saved,
        final=final,
        status=status,
        steps=steps,
        seconds=round(time.monotonic() - start, 3),
    )
    save(folder / "trace.json", record)
    (folder / "result.diff").write_text(patch(files, saved))
    return record
