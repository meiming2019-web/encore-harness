"""Offline, paired acceptance and cost review. This module cannot promote a policy.

Use Python's standard library on pre-graded attempts. A row represents one worker
run, including a failed run. The independent grader supplies result and replicated.
Neither the candidate nor the score calculator gets to award its own passes.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from importlib.resources import files
from pathlib import Path

UNIT = 100_000_000
COUNTERS = ("calls", "input", "cached", "output")
# Only these previously reviewed public change titles may enter the shipped catalog.
ARCHIVES = (
    ("first", "", "f81664d5b7af323f4608dd52cbba6400f937e35c4b6a6d07ca7207988c0a2412", 3),
    (
        "followup",
        "followup-",
        "a530be02466fb398986d228133305c07092a16cf8457d057521cc11f17809831",
        1,
    ),
)


def _units(value):
    try:
        amount = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError("Invalid CNY amount") from exc
    if not amount.is_finite() or amount < 0 or amount.adjusted() > 15:
        raise ValueError("Invalid CNY amount")
    units = amount * UNIT
    if units != units.to_integral_value() or Decimal(int(units)) / UNIT != amount:
        raise ValueError("CNY amounts must be exact to eight decimal places")
    return int(units)


def _count(value, minimum=0):
    if not str(value).isascii() or not str(value).isdecimal() or int(value) < minimum:
        raise ValueError("Invalid count")
    return int(value)


def _attempt(row):
    """The grader's pass must agree with submission, recheck and any supplied flags."""
    result = row["result"]
    if result not in {"pass", "failed", "regression", "no_submission"}:
        raise ValueError("Missing or inconclusive independent verdict")
    ok = result == "pass"
    if row["status"] not in {"Submitted", "LimitsExceeded", "Budget", "Timeout"}:
        raise ValueError("Missing or unsupported worker exit")
    if row["status"] != "Submitted" and result != "no_submission":
        raise ValueError("An unsubmitted patch cannot be graded")
    if ok and str(row["replicated"]) not in {"1", "True", "true"}:
        raise ValueError("Independent pass lacks a successful recheck")
    if not ok and str(row.get("replicated", "")) not in {"", "0", "False", "false", "None"}:
        raise ValueError("Recheck disagrees with the verdict")
    for field in ("old_tests", "red"):
        if field in row:
            _count(row[field], 1)
    if "ok" in row and str(row["ok"]) not in {str(int(ok)), str(ok), str(ok).lower()}:
        raise ValueError("Acceptance flag disagrees with the verdict")
    counts = {field: _count(row[field]) for field in COUNTERS}
    if counts["cached"] > counts["input"]:
        raise ValueError("Cache hits exceed input tokens")
    if "uncached" in row and _count(row["uncached"]) != counts["input"] - counts["cached"]:
        raise ValueError("Inconsistent cached and uncached input")
    return dict(ok=ok, units=_units(row["worker_cny"]), **counts)


def _aggregate(attempts, setup):
    accepted = sum(row["ok"] for row in attempts)
    totals = {key: sum(row[key] for row in attempts) for key in COUNTERS}
    units = setup + sum(row["units"] for row in attempts)
    return units, dict(
        **totals,
        ok=accepted,
        cny=units / UNIT,
        setup_cny=setup / UNIT,
        per_ok=units / UNIT / accepted if accepted else None,
        hit_rate=totals["cached"] / totals["input"] if totals["input"] else None,
    )


def _change(after, before):
    return round(100 * (after - before) / before, 8) if before else None


def evaluate(records, *, setup_cny=0, candidate="learned"):
    """Pair by (key, draw), reject incomplete panels and count synthesis once.

    The input is an iterable of mappings in paired CSV format. Required fields are
    key, repo, title, draw, arm, status, result, replicated (for passes), worker_cny,
    calls, input, cached, output. The incumbent and candidate must cover each
    task in every draw, numbered from 1. All amounts are CNY. An eligible result
    warrants independent confirmation, never automatic deployment.
    """
    if not isinstance(candidate, str) or not candidate.strip() or candidate == "incumbent":
        raise ValueError("Choose a distinct candidate")
    names = {"incumbent": "before", candidate: "after"}
    tasks, attempts, traces = {}, defaultdict(dict), set()
    try:
        for r in records:
            key, draw = r["key"], _count(r["draw"], 1)
            meta = dict(key=key, repo=r["repo"], title=r["title"], kind=r.get("kind", ""))
            if any(not isinstance(v, str) or not v.strip() for v in (key, r["repo"], r["title"])):
                raise ValueError("Missing task identity")
            if "commit" in r:
                meta["commit"] = r["commit"]
            if tasks.setdefault(key, meta) != meta:
                raise ValueError("The task changed between arms or draws")
            if r["arm"] not in names:
                raise ValueError("Unexpected comparison arm")
            pair = attempts[key, draw]
            side = names[r["arm"]]
            if side in pair or (r.get("trace") and r["trace"] in traces):
                raise ValueError("Duplicate attempt")
            if r.get("trace"):
                traces.add(r["trace"])
            pair[side] = _attempt(r)
    except KeyError as exc:
        raise ValueError(f"Missing required field {exc.args[0]}") from exc
    draws = max((draw for _, draw in attempts), default=0)
    if (
        not tasks
        or len(attempts) != len(tasks) * draws
        or any(len(a) != 2 for a in attempts.values())
    ):
        raise ValueError("Incomplete task pairs or draws")
    a, before = _aggregate([p["before"] for p in attempts.values()], 0)
    b, after = _aggregate([p["after"] for p in attempts.values()], _units(setup_cny))
    x, y = before["ok"], after["ok"]
    reasons = []
    if y < x:
        reasons.append("quality")
    if not x or not y or not a:
        reasons.append("insufficient")
    elif b * x >= a * y:
        reasons.append("cost")
    decision = "eligible"
    if reasons:
        decision = "inconclusive" if reasons == ["insufficient"] else "rejected"
    rows = []
    for (key, draw), pair in sorted(
        attempts.items(), key=lambda item: (tasks[item[0][0]]["repo"], item[0][0], item[0][1])
    ):
        meta = tasks[key]
        item = {k: meta[k] for k in ("key", "repo", "title", "kind")}
        item["draw"] = draw
        for side, attempt in pair.items():
            item[side] = {
                "cny": attempt["units"] / UNIT,
                **{k: attempt[k] for k in ("ok", *COUNTERS)},
            }
        rows.append(item)
    n = len(rows)
    both = sum(r["before"]["ok"] and r["after"]["ok"] for r in rows)
    return dict(
        id=candidate,
        tasks=len(tasks),
        repositories=len({r["repo"] for r in rows}),
        draws=draws,
        pairs=n,
        before=before,
        after=after,
        wins=y - both,
        losses=x - both,
        both_ok=both,
        both_fail=n - x - y + both,
        delta_pp=100 * (y - x) / n,
        change_pct=_change(b * x, a * y) if x and y else None,
        bill_change_pct=_change(b, a),
        decision=decision,
        reasons=reasons,
        rows=rows,
    )


def _from_csv(raw):
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    fields = reader.fieldnames or []
    if len(fields) != len(set(fields)):
        raise ValueError("Duplicate CSV column names")
    records = list(reader)
    if any(None in row or None in row.values() for row in records):
        raise ValueError("Malformed CSV row")
    return records


def _reconcile(comparison, reference):
    for side in ("before", "after"):
        arm = comparison[side]
        expected = reference[side]
        if (
            arm["ok"] != expected["ok"]
            or _units(arm["cny"]) != _units(expected["cny"])
            or any(arm[k] != expected["worker_totals"][k] for k in COUNTERS)
        ):
            raise ValueError("Aggregate disagrees with the sealed study")
    for key in ("wins", "losses", "both_ok", "both_fail"):
        if comparison[key] != reference[key]:
            raise ValueError("Matched outcomes disagree with the sealed study")


def export_study(path):
    """Rebuild the bundled catalog from two reviewed CSVs, metrics and decision manifests."""
    path = Path(path)
    manifest = json.loads((path / "decision.json").read_bytes())
    comparisons = []
    tasks, repos = set(), set()
    runs = requests = paid = confirmed = 0
    for label, prefix, checksum, setup_calls in ARCHIVES:
        raw = (path / f"{prefix}paired.csv").read_bytes()
        decision = manifest[label]
        if sha256(raw).hexdigest() != checksum or decision["paired_file_sha256"] != checksum:
            raise ValueError("Unverified study CSV")
        records = _from_csv(raw)
        metrics = json.loads((path / f"{prefix}metrics.json").read_bytes())
        if metrics["unstable"] or metrics["infrastructure"] or decision["plan"] != metrics["plan"]:
            raise ValueError("Unverified study grades or plan")
        setup = _count(metrics["setup"]["paid"])
        arm = evaluate(
            (r for r in records if r["arm"] != "compact"), setup_cny=Decimal(setup) / UNIT
        )
        arm["id"] = label
        _reconcile(arm, metrics["contrasts"]["pooled" if label == "first" else "first"])
        if label == "first":
            subset = (r for r in records if r["arm"] != "learned" and r["draw"] == "1")
            control = evaluate(subset, candidate="compact")
            _reconcile(control, metrics["contrasts"]["compact"])
        compare_fee = setup + sum(_units(r["worker_cny"]) for r in records)
        calls = setup_calls + sum(_count(r["calls"]) for r in records)
        ids = {r["key"] for r in records}
        if (
            ids & tasks
            or compare_fee != decision["all_units"]
            or calls != metrics["requests"]
            or calls != decision["requests"]
            or len(records) != metrics["runs"]
            or arm["decision"] != "rejected"
            or decision["decision"] != "retain_incumbent"
        ):
            raise ValueError("Inconsistent cohort or charges")
        tasks.update(ids)
        repos.update(r["repo"] for r in records)
        runs += len(records)
        requests += calls
        paid += compare_fee
        confirmed += sum(int(r["ok"]) for r in records)
        comparisons.append(arm)
    if (len(tasks), len(repos), requests, paid, confirmed) != (
        manifest["distinct_tasks"],
        manifest["repositories"],
        manifest["requests"],
        _units(manifest["model_fees_cny"]),
        manifest["rechecked_passes"],
    ):
        raise ValueError("Inconsistent overall totals")
    return dict(
        schema=1,
        source="historical",
        tasks=len(tasks),
        repositories=len(repos),
        runs=runs,
        requests=requests,
        cny=paid / UNIT,
        rechecked=confirmed,
        comparisons=[*comparisons, control],
    )


def historical():
    """Read the archived measurements, without accessing a provider or user history."""
    return json.loads(files("encore_harness").joinpath("ui", "evaluation.json").read_bytes())


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Review independently graded paired attempts offline."
    )
    source = parser.add_mutually_exclusive_group()
    source.add_argument(
        "--study", type=Path, help="Rebuild the historical catalog from audited files"
    )
    source.add_argument("--csv", type=Path, help="Compare paired graded rows from a local CSV")
    parser.add_argument("--candidate", default="learned", help="Candidate arm in a paired CSV")
    parser.add_argument(
        "--setup-cny", help="Full synthesis cost for the candidate, including repairs"
    )
    parser.add_argument(
        "--output", type=Path, help="Write the JSON to a new file instead of stdout"
    )
    args = parser.parse_args(argv)
    if args.csv and args.setup_cny is None:
        parser.error("Specify --setup-cny for CSV input, or use 0 for a fixed control")
    if not args.csv and (args.setup_cny is not None or args.candidate != "learned"):
        parser.error("Candidate and setup options require --csv")
    try:
        if args.csv:
            result = evaluate(
                _from_csv(args.csv.read_bytes()), candidate=args.candidate, setup_cny=args.setup_cny
            )
        elif args.study:
            result = export_study(args.study)
        else:
            result = historical()
        text = json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False)
        if args.output:
            with args.output.open("x", encoding="utf8") as output:
                output.write(text + "\n")
        else:
            print(text)
    except (OSError, ValueError, csv.Error, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
