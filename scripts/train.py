"""Replay the research workflow on development repositories only. New draws can select a different policy."""

import argparse
import json
from pathlib import Path

from encore_harness.engine.agent import NATIVE
from encore_harness.engine.core import ROOT, Meter, encode, load, lockfile
from encore_harness.engine.learning import compact_trace
from encore_harness.engine.learning import propose as first
from encore_harness.engine.tasks import DATA
from encore_harness.engine.workflow import AUTHOR, BASE, verify
from encore_harness.engine.workflow import propose as second
from scripts.selection import run, score, validate, validate_structured

PILOT = dict(
    name="manual",
    window=4000,
    skill="Search narrowly, inspect the relevant code, implement a general solution and verify it. Combine independent shell operations. Use concise output and avoid rereading unchanged files.",
)


def evolve(meter):
    stage = "validation3"
    out = ROOT / "proposals/train3"
    prev = load(ROOT / "validation2/selection.json")["winner"]
    ids = [
        k
        for k in load(ROOT / "validation2/design.json")["ids"]
        if load(DATA / "tasks" / k / "eligibility.json")["ok"]
    ]
    assert len(ids) == 5
    observed = [score(p, "validation2", ids) for p in [prev, BASE]]
    examples = []
    for p in [prev, BASE]:
        for k in ids:
            d = ROOT / "validation2" / p["name"] / k
            trace = load(d / "trace.json")
            row = compact_trace(trace, load(d / "grade.json")["status"])
            row.update(
                arm=p["name"], guidance=[x for x in trace["notes"] if x["adapt"] == "guide"][-1:]
            )
            examples.append(row)
    ctx = dict(policies=[prev, BASE], observed=observed, examples=examples)
    lockfile(out / "input.json", ctx)
    q = (
        AUTHOR
        + """
This is the final evolution round. The two incumbents have both used a JSON action protocol.
Search for a cheaper, more reliable workflow than either. Consider using natural language to prevent
getting stuck in a loop, and how to recover from one. Choose the prefetch strategy, observation sizes
and memory behavior based on these new traces. Give only two candidates. Keep skills general."""
    )
    raw, bill = meter.ask(
        "propose/train3",
        [{"role": "system", "content": q}, {"role": "user", "content": encode(ctx)}],
        limit=1700,
    )
    answer = json.loads(raw["content"])
    lockfile(out / "generation.json", dict(receipt=bill, answer=answer))
    candidates = [dict(name=f"train3-{i}", **verify(p)) for i, p in enumerate(answer["candidates"])]
    assert len(candidates) == 2
    lockfile(
        ROOT / stage / "design.json",
        dict(
            ids=ids,
            incumbents=observed,
            policies=candidates,
            rule="Use the reference-compatible subset of development only. Require generated policy at least as many passes as both incumbents and no more cost than the better generated incumbent; prefer more passes then lower fee. Else keep previous generated winner.",
        ),
    )
    choices = [prev]
    for p in candidates:
        lockfile(ROOT / "policies" / (p["name"] + ".json"), p)
        run(ids, p, meter, stage=stage, jobs=5, draw="development")
        r = score(p, stage, ids)
        print(r, flush=True)
        if (
            r["solved"] >= max(x["solved"] for x in observed[:2])
            and r["cost"] <= observed[0]["cost"]
        ):
            choices.append(p)
        observed.append(r)
    rank = {x["arm"]: (-x["solved"], x["cost"]) for x in observed}
    best = min(choices, key=lambda p: rank[p["name"]])
    lockfile(ROOT / stage / "selection.json", dict(winner=best, reports=observed))
    print("selected", best["name"], flush=True)


def development_ids():
    """Check the development split before any provider request."""
    declared = load(Path(__file__).with_name("development.json"))
    expected = {r["id"]: r["split"] for r in declared}
    restored = {p.parent.name: load(p) for p in (DATA / "tasks").glob("*/task.json")}
    if {k: v["split"] for k, v in restored.items()} != expected:
        raise RuntimeError("Restore the development-only manifest in a fresh directory first")
    learn = sorted(k for k, split in expected.items() if split == "learn")
    selected = [k for k, split in expected.items() if split == "select"]
    if (len(learn), len(selected), len(expected)) != (22, 8, 30):
        raise RuntimeError("Unexpected development split")
    for row in declared:
        folder = DATA / "tasks" / row["id"]
        task = restored[row["id"]]
        if any(task[k] != row[k] for k in ("id", "base", "repo", "tree", "task")):
            raise RuntimeError("Development task changed")
        if not load(folder / "proof.json")["ok"]:
            raise RuntimeError("Qualify the restored task snapshots before training")
    if sum(load(DATA / "tasks" / k / "eligibility.json")["ok"] for k in selected) != 5:
        raise RuntimeError("Unexpected reference compatibility in the selection cohort")
    return learn


def main():
    p = argparse.ArgumentParser()
    p.add_argument(
        "--live",
        action="store_true",
        required=True,
        help="Allow paid DeepSeek calls on the configured development tasks.",
    )
    p.parse_args()
    if not __debug__:
        p.error("Do not disable the integrity checks with -O")
    if (ROOT / "final").exists():
        raise RuntimeError("Use a separate directory for new development runs")
    ids = development_ids()
    m = Meter(5, True)
    run(ids, NATIVE, m, params=dict(steps=14, ceiling=95000, limit=1450))
    run(ids[:8], PILOT, m)
    first(m)
    validate(["train1-0", "train1-1", "train1-2"], m)
    second(m)
    validate_structured(m)
    evolve(m)
    print("Development winner", load(ROOT / "validation3/selection.json")["winner"]["name"])


if __name__ == "__main__":
    main()
