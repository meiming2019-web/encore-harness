"""Fit a bounded local decision tree from measured, independent recovery attempts."""

from __future__ import annotations

from functools import lru_cache
from statistics import median

from encore_harness.engine.core import digest, encode

from .continuation import complete, facts

ACTIONS = ("stop", "review", "repeat", "switch")


def validate(tree, names):
    if isinstance(tree, str):
        if tree not in ACTIONS:
            raise ValueError("unknown action")
        return 0
    if (
        type(tree) is not dict
        or set(tree) != {"feature", "test", "yes", "no"}
        or tree["feature"] not in names
        or tree["test"] not in ("positive", "above_median")
    ):
        raise ValueError("unknown feature or predicate")
    nodes = 1 + validate(tree["yes"], names) + validate(tree["no"], names)
    if nodes > 3:
        raise ValueError("too many branches")
    return nodes


def choose(policy, observed):
    tree = policy["tree"]
    medians = policy["medians"]
    if set(medians) != set(observed) or policy["version"] != digest([tree, medians]):
        raise ValueError("policy version or features mismatch")
    validate(tree, medians)
    while not isinstance(tree, str):
        name = tree["feature"]
        threshold = medians[name] if tree["test"] == "above_median" else 0
        tree = tree["yes" if observed[name] > threshold else "no"]
    if tree == "review" and not observed["changes"]:
        return "stop"
    return tree


def route(policy, trace):
    if complete(trace):
        return "keep"
    if trace["status"] not in ("LimitsExceeded", "TimeExceeded", "Budget", "Submitted"):
        return "stop"
    return choose(policy, facts(trace))


def fit(rows, *, strict=False):
    """Exact depth-two search over pre-declared empirical predicates and observed rewards.

    Retain the most verified recoveries. Prefer fewer decisions for sparse data, then
    fewer wrong deliveries and lower spend. The strict comparator prioritizes avoiding
    wrong deliveries and spend before simplicity. Both cost all attempts, even failures.
    """
    if len(rows) < 2 or len({x["job"] for x in rows}) != len(rows):
        raise ValueError("need distinct tasks")
    names = set(facts(dict(events=[], receipts=[], changes={})))
    for r in rows:
        if set(r["observed"]) != names or any(
            type(n) is not int or n < 0 for n in r["observed"].values()
        ):
            raise ValueError("wrong inputs")
        options = r["outcomes"]
        if set(options) != (
            {"repeat", "switch", "review"} if r["observed"]["changes"] else {"repeat", "switch"}
        ):
            raise ValueError("incomplete comparison")
        for o in options.values():
            if (
                type(o["cost"]) is not int
                or o["cost"] < 0
                or type(o["accepted"]) is not bool
                or type(o["submitted"]) is not bool
                or (o["accepted"] and not o["submitted"])
            ):
                raise ValueError("invalid outcome")
    medians = {f: median(x["observed"][f] for x in rows) for f in sorted(names)}

    def order(candidate):
        (neg, nodes, bad, fee), tree = candidate
        key = (neg, bad, fee, nodes) if strict else (neg, nodes, bad, fee)
        return key, encode(tree)

    @lru_cache(None)
    def search(ids, depth):
        candidates = [((0, 0, 0, 0), "stop")]
        for a in ACTIONS[1:]:
            results = [rows[i]["outcomes"].get(a) for i in ids]
            if any(v is None for v in results):
                continue
            gains = sum(v["accepted"] for v in results)
            wrong = sum(v["submitted"] and not v["accepted"] for v in results)
            candidates.append(((-gains, 0, wrong, sum(v["cost"] for v in results)), a))
        if depth:
            for name, mid in medians.items():
                for test, threshold in [("positive", 0), ("above_median", mid)]:
                    if test == "above_median" and not mid:
                        continue
                    yes = tuple(i for i in ids if rows[i]["observed"][name] > threshold)
                    no = tuple(i for i in ids if i not in yes)
                    if not yes or not no:
                        continue
                    va, ta = search(yes, depth - 1)
                    vb, tb = search(no, depth - 1)
                    scores = tuple(i + j + k for i, j, k in zip(va, vb, (0, 1, 0, 0), strict=True))
                    candidates.append((scores, dict(feature=name, test=test, yes=ta, no=tb)))
        return min(candidates, key=order)

    (neg, nodes, wrong, fees), tree = search(tuple(range(len(rows))), 2)
    validate(tree, names)
    return dict(
        tree=tree,
        medians=medians,
        version=digest([tree, medians]),
        strategy="strict" if strict else "simple",
        training=digest(rows),
        development=dict(examples=len(rows), accepted=-neg, wrong=wrong, units=fees, nodes=nodes),
    )
