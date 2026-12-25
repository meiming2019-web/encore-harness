"""One row per attempted problem. Never discard timeouts, failures or changed answers."""

from __future__ import annotations

import math
import random
from collections import defaultdict


def aggregate(rows):
    n = len(rows)
    if not n:
        raise ValueError("Empty cohort")
    totals = {
        k: sum(r[k] for r in rows)
        for k in (
            "ok",
            "units",
            "flat",
            "input",
            "cached",
            "output",
            "calls",
            "tools",
            "seconds",
            "repeats",
        )
    }
    solved = totals.pop("ok")
    cost = totals.pop("units") / 1e8
    flat = totals.pop("flat") / 1e6
    return dict(
        n=n,
        solved=solved,
        rate=solved / n,
        cny=cost,
        flat_cny=flat,
        per_solved=cost / solved if solved else None,
        **totals,
    )


def compare(control, policy):
    if not control or [r["id"] for r in control] != [r["id"] for r in policy]:
        raise ValueError("Pair the same ordered problems")
    pairs = list(zip(control, policy, strict=True))
    win = [x["id"] for x, y in pairs if y["ok"] and not x["ok"]]
    loss = [x["id"] for x, y in pairs if x["ok"] and not y["ok"]]
    both = [x["id"] for x, y in pairs if x["ok"] and y["ok"]]
    a, b = aggregate(control), aggregate(policy)
    disc = len(win) + len(loss)
    exact = min(
        1.0, 2 * sum(math.comb(disc, k) for k in range(min(len(win), len(loss)) + 1)) / 2**disc
    )
    return dict(
        gained=win,
        lost=loss,
        both=both,
        neither=len(control) - len(both) - disc,
        mcnemar_two_sided=exact,
        delta_rate=b["rate"] - a["rate"],
        cheaper=sum(y["units"] < x["units"] for x, y in pairs),
        savings=1 - b["cny"] / a["cny"],
        flat_savings=1 - b["flat_cny"] / a["flat_cny"],
        input_savings=1 - b["input"] / a["input"],
        calls_saved=1 - b["calls"] / a["calls"],
        both_savings=1
        - sum(y["units"] for x, y in pairs if x["ok"] and y["ok"])
        / sum(x["units"] for x, y in pairs if x["ok"] and y["ok"])
        if both
        else None,
    )


def clustered(control, policy, n=10000):
    """Descriptive paired resampling; not a non-inferiority test or repeated-model measurements."""
    if [r["id"] for r in control] != [r["id"] for r in policy]:
        raise ValueError("Unpaired data")
    repos = defaultdict(list)
    for a, b in zip(control, policy, strict=True):
        repos[a["repo"]].append((a, b))
    if len(repos) < 2:
        return None
    groups = list(repos.values())
    rng = random.Random(20261220)
    delta = []
    savings = []
    for _ in range(n):
        pairs = [e for g in rng.choices(groups, k=len(groups)) for e in g]
        delta.append(sum(b["ok"] - a["ok"] for a, b in pairs) / len(pairs))
        savings.append(1 - sum(b["units"] for _, b in pairs) / sum(a["units"] for a, _ in pairs))

    def bounds(xs):
        s = sorted(xs)
        return [s[int(0.025 * n)], s[int(0.975 * n)]]

    return dict(repositories=len(repos), draws=n, delta_rate=bounds(delta), savings=bounds(savings))
