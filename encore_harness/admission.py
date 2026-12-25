"""Offline policy admission. Only paired development outcomes may drive deployment."""

from __future__ import annotations

from encore_harness.engine.core import digest

from .recovery import choose, fit


def compare(reference, candidate, *, setup=0):
    """Account for every case, including failures. Never trade away a known success."""
    if set(reference) != set(candidate) or not reference or type(setup) is not int or setup < 0:
        raise ValueError("paired samples and a nonnegative fee required")
    saved = []
    wins = losses = wrong = old_wrong = 0
    for k, before in reference.items():
        after = candidate[k]
        for v in (before, after):
            if (
                type(v["cost"]) is not int
                or v["cost"] < 0
                or type(v["submitted"]) is not bool
                or type(v["accepted"]) is not bool
                or v["accepted"]
                and not v["submitted"]
            ):
                raise ValueError("invalid paired outcome")
        saved.append(before["cost"] - after["cost"])
        wins += after["accepted"] and not before["accepted"]
        losses += before["accepted"] and not after["accepted"]
        wrong += after["submitted"] and not after["accepted"]
        old_wrong += before["submitted"] and not before["accepted"]
    net = sum(saved) - setup
    robust = net - max(0, max(saved))
    reasons = []
    if losses:
        reasons.append("lost_success")
    if wrong > old_wrong:
        reasons.append("more_wrong_deliveries")
    if robust < 0 or not wins and robust == 0:
        reasons.append("insufficient_savings")
    return dict(
        accepted=sum(v["accepted"] for v in candidate.values()),
        wrong=wrong,
        old_wrong=old_wrong,
        wins=wins,
        losses=losses,
        units=sum(v["cost"] for v in candidate.values()),
        setup=setup,
        net=net,
        without_best_saving=robust,
        eligible=not reasons,
        reasons=reasons,
    )


def select(rows):
    """Compare cheap fixed actions to out-of-fold trees. No task identity feature."""
    if len(rows) < 3:
        raise ValueError("leave-one-out needs at least three distinct development tasks")
    programs = {k: fit(rows, strict=(k == "strict")) for k in ("simple", "strict")}
    empty = dict(accepted=False, submitted=False, cost=0)
    options = {
        a: {r["job"]: r["outcomes"].get(a, empty) for r in rows}
        for a in ("stop", "review", "repeat", "switch")
    }
    for name in programs:
        fold = {}
        for i, r in enumerate(rows):
            train = rows[:i] + rows[i + 1 :]
            action = choose(fit(train, strict=name == "strict"), r["observed"])
            fold[r["job"]] = r["outcomes"].get(action, empty)
        options[name] = fold
    compared = {
        name: compare(options["repeat"], x) for name, x in options.items() if name != "repeat"
    }

    def rank(name):
        results = options[name].values()
        return (
            -sum(x["accepted"] for x in results),
            sum(x["submitted"] and not x["accepted"] for x in results),
            sum(x["cost"] for x in results),
            name in programs,
            name,
        )

    fixed = min(
        [name for name in ("stop", "review", "switch") if compared[name]["eligible"]] + ["repeat"],
        key=rank,
    )
    contest = {name: compare(options[fixed], options[name]) for name in programs}
    winner = min(
        [fixed]
        + [name for name in programs if contest[name]["eligible"] and compared[name]["eligible"]],
        key=rank,
    )
    policy = programs.get(winner)
    if not policy:
        mid = programs["simple"]["medians"]
        policy = dict(
            tree=winner,
            medians=mid,
            version=digest([winner, mid]),
            training=digest(rows),
            strategy=winner,
        )
    return dict(
        policy,
        admission=dict(
            count=len(rows),
            fixed=fixed,
            winner=winner,
            against_repeat=compared,
            against_fixed=contest,
        ),
    )
