"""Run paired development batches and rank candidates without consulting evaluation tasks."""

from concurrent.futures import ThreadPoolExecutor, as_completed

from encore_harness.engine.agent import MANUAL, solve
from encore_harness.engine.core import ROOT, digest, load, lockfile
from encore_harness.engine.grading import grade_run
from encore_harness.engine.tasks import DATA
from encore_harness.engine.workflow import BASE


def choose(baseline, reports):
    """Only consider cheaper candidates that preserve the success count."""
    eligible = (
        r for r in reports if r["solved"] >= baseline["solved"] and r["cost"] < baseline["cost"]
    )
    return min(eligible, key=lambda r: (-r["solved"], r["cost"]), default=baseline)


def run(ids, policy, meter, stage="study", jobs=6, draw="main", params=None):
    def one(i):
        path = ROOT / stage / policy["name"] / i
        trace = solve(i, policy, meter, path, draw=draw, **(params or {}))
        verdict = grade_run(path)["ok"]
        bills = trace["receipts"]
        print(
            policy["name"],
            i,
            trace["status"],
            len(trace["changes"]),
            len(bills),
            round(sum(b["units"] for b in bills) / 1e8, 5),
            verdict,
            flush=True,
        )

    failed = []
    with ThreadPoolExecutor(jobs) as pool:
        active = {pool.submit(one, i): i for i in ids}
        for job in as_completed(active):
            try:
                job.result()
            except Exception as e:  # noqa: BLE001 - collect failures, then fail the batch
                import traceback

                print(active[job], str(e)[:250], flush=True)
                if not failed:
                    traceback.print_exc()
                failed.append(active[job])
    if failed:
        raise RuntimeError("Unfinished tasks " + str(failed))


def score(p, stage, ids):
    base = ROOT / stage / p["name"]
    reports = [load(base / i / "grade.json") for i in ids]
    traces = [load(base / i / "trace.json") for i in ids]
    assert all(
        t["policy"] == p and digest(t) == g["trace"] for g, t in zip(reports, traces, strict=True)
    )
    return dict(
        arm=p["name"],
        passed=[r["id"] for r in reports if r["ok"]],
        solved=sum(r["ok"] for r in reports),
        total=len(ids),
        cost=sum(c["units"] for t in traces for c in t["receipts"]) / 1e8,
        flat=sum(c["flat"] for t in traces for c in t["receipts"]) / 1e6,
        calls=sum(len(t["receipts"]) for t in traces),
    )


def validate(keys, meter, stage="validation", jobs=6):
    ids = sorted(
        p.parent.name for p in (DATA / "tasks").glob("*/task.json") if load(p)["split"] == "select"
    )
    assert len(ids) == 8
    policies = [MANUAL] + [load(ROOT / "policies" / (k + ".json")) for k in keys]
    reports = []
    lockfile(
        ROOT / stage / "design.json",
        dict(
            rule="Prefer >= control successes AND lower cache-aware execution fee. Among these maximize solved then minimize total execution cost, else retain control.",
            ids=ids,
            policies=policies,
        ),
    )
    for p in policies:
        run(ids, p, meter, stage=stage, jobs=jobs, draw="development")
        rpt = score(p, stage, ids)
        print(rpt, flush=True)
        reports.append(rpt)
    best = choose(reports[0], reports[1:])
    winner = next(p for p in policies if p["name"] == best["arm"])
    lockfile(ROOT / stage / "selection.json", dict(winner=winner, reports=reports))
    print("selected", winner["name"], flush=True)


def validate_structured(meter):
    root = ROOT / "validation2"
    policies = [load(ROOT / "policies" / ("train2-" + str(i) + ".json")) for i in range(2)]
    first = load(ROOT / "validation/selection.json")
    baseline = first["reports"][0]
    ids = load(ROOT / "validation/design.json")["ids"]
    lockfile(
        root / "design.json",
        dict(
            ids=ids,
            policies=policies,
            structured_control=BASE,
            manual=baseline,
            rule="Reuse the original development-only score and strict compatibility criterion. Accept generated candidates matching or improving manual passes and cheaper than manual. Maximize solved then minimize fee. Log structured control independently.",
        ),
    )
    reports = []
    for p in policies + [BASE]:
        run(ids, p, meter, stage="validation2", jobs=7, draw="development")
        reports.append(score(p, "validation2", ids))
        print(reports[-1], flush=True)
    best = choose(baseline, reports[:-1])
    chosen = next((p for p in policies if p["name"] == best["arm"]), first["winner"])
    lockfile(root / "selection.json", dict(winner=chosen, reports=[baseline] + reports))
    print("selected", chosen["name"])
