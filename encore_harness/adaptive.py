"""Learn when to reuse saved experience and when to run a comparison."""

from __future__ import annotations

import json
import sys
import uuid

from encore_harness.engine.cli import committed
from encore_harness.engine.core import ROOT, Meter, balance, digest, save
from encore_harness.engine.sandbox import pack

from . import library
from .choice import advance, allowed, validate
from .routing import solve_routed


def describe(state):
    return dict(
        seen=len(state["seen"]),
        policies=[
            dict(
                asset=v,
                name=e["asset"]["name"],
                opportunities=e.get("opportunities", 0),
                program=e.get("route", {}).get("program", {}).get("version"),
                approved=sorted(allowed(e)),
                pairs=len(e.get("pairs", [])),
                learning_cost=e["cost"] / 1e8,
                suspended=e.get("suspended", []),
            )
            for v, e in state["entries"].items()
        ],
    )


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--adaptive" not in argv:
        if argv in (["--help"], ["-h"]):
            print(
                "Use python -m encore_harness.adaptive --adaptive --help for the experimental usage policy."
            )
        return library.main(argv)
    a = library.arguments(argv, adaptive=True)
    root = ROOT / "adaptive" / library.stream_id(a, "adaptive-v1")
    with library.locked(root) as state:
        validate(state)
        if a.inspect:
            print(
                json.dumps(
                    dict(
                        describe(state), path=str((root / "state.json").resolve()), paid_requests=0
                    ),
                    indent=2,
                )
            )
            return
        base, files = committed(a.repo)
        if not a.live:
            print(
                json.dumps(
                    dict(
                        describe(state),
                        files=len(files),
                        cap=a.cap,
                        learn_cap=min(a.cap, a.learn_cap) if not a.frozen else 0,
                        paid_requests=0,
                    )
                )
            )
            return
        job = uuid.uuid4().hex
        out = root / "jobs" / job
        scope = "adaptive/" + job
        meta = dict(base=base, task=a.task, id=digest([base, a.task]), source="local")
        packed = pack(files)
        meter = Meter(a.cap, True, root=out)

        def worker(label, actions):
            entries = {k: state["entries"][k] for k in actions}
            routes = {k: e["route"] for k, e in entries.items()}
            return solve_routed(
                meta, packed, entries, routes, actions, meter, scope + "/" + label, out / label
            )

        new, log, tr = advance(
            state, meta, packed, worker, meter, scope, round(a.learn_cap * 1e8), frozen=a.frozen
        )
        if not a.frozen:
            save(out / "state.json", new)
            save(root / "state.json", new)
        save(out / "decision.json", log)
        paid, reserved = balance(meter)
        print(
            json.dumps(
                dict(
                    describe(new),
                    status=tr["status"],
                    decision=log["decision"],
                    recommended=log.get("review"),
                    used=library.delivered(tr, meter),
                    main_cny=log["main_paid"] / 1e8,
                    learning_cny=log["learning_paid"] / 1e8,
                    paid_cny=paid / 1e8,
                    reserved_cny=reserved / 1e8,
                    verified_independently=None,
                    review_required=True,
                    patch=str((out / "main/result.diff").resolve()),
                    audit=str((out / "decision.json").resolve()),
                )
            )
        )
        if tr["status"] != "Submitted" or not tr["changes"]:
            raise SystemExit(2)


if __name__ == "__main__":
    main()
