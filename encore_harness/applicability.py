"""Decide before execution. Retrieve by observable cues, authorize by paired evidence."""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import combinations

from encore_harness.engine.core import digest

from .control import targets_for_task, verdict
from .policy import identity, mutate

# Stream keys include the cue vocabulary so that old votes stay separate.
PROTOCOL = "paired-cues-v4-en"

# These are input features, not rules mapping a benchmark or repository to an action.
# Each policy must earn its own scope. A generic "fix this" provides no evidence.
CUES = {
    "stack": r"traceback \(most recent call last\)|file [\"'][^\n]+?\.py[\"'], line \d+",
    "exception": r"\b\w+(?:error|exception)\b",
    "test": r"\b(?:test_\w+|\w+_test)\.py\b|\b(?:pytest|unittest)\b",
    "source": r"\b(?!test_)(?!\w+_test\.py\b)\w+\.py\b",
    "repl": r"^\s*>>>\s|^\s*In \[\d+\]:",
    "reproduction": r"\brepro(?:duce|duction)?\b|\bminimal example\b",
    "assertion": r"\bassert\s+|\bassert(?:equal|raises|true|false)\b",
    "wrong_result": r"\b(?:incorrect(?:ly)?|wrong|unexpected(?:ly)?)\b",
    "contract": r"\b(?:should|must|shall|expected|needs? to)\b",
    "condition": r"\b(?:when|whenever|unless|if|otherwise|while)\b",
    "constraint": r"\b(?:preserv\w*|retain\w*|without|unchanged|still|continue to)\b",
    "boundary": r"\b(?:none|empty|zero|null|missing|blank|optional|default)\b",
    "symbol": r"\b[a-z]\w*_\w+\b|\w+\(\)|\w+\.\w+\(",
    "text": r"\b(?:strings?|text|bytes|unicode|encoding|characters?|whitespace|quotes?)\b",
    "collection": r"\b(?:dict\w*|lists?|sets?|tuple\w*|sequences?|mapping\w*|iter\w*)\b",
    "alternative": r"\b(?:instead|rather|versus|either|both|but)\b",
    "extension": r"\b(?:add support|implement|new feature|extend support)\b",
}


def cues(task):
    return sorted(k for k, pattern in CUES.items() if re.search(pattern, task, re.I | re.M))


def fingerprint(task):
    # Re-submitting the same request on another commit must not manufacture more votes.
    return digest(" ".join(task.casefold().split()))


def _evaluate(trial, rows, matches, required, mode):
    """Evaluate one hypothesis. Failed tasks can incur costs, never earn savings."""
    useful = [v for v in rows if v["new"]]
    losses = sum(max(0, -v["saved"]) for v in rows if not v["new"])
    savings = [v["saved"] for v in useful]
    cold = sum(v["cold_saved"] if v["new"] else min(0, v["cold_saved"]) for v in rows)
    status = verdict(rows, trial["cost"] + losses) if matches else "unmatched"
    if status == "promote":
        if cold <= 0:
            status = "cache_sensitive"
        else:
            confirmed = any(v["confirms"] and v["rule"] == [mode, required] for v in useful)
            status = "confirmed" if confirmed else "probation"
    return dict(
        status=status,
        rule=[mode, required],
        matched=matches,
        pairs=len(rows),
        useful=len(useful),
        robust_saving=sum(savings) - max(savings, default=0) - trial["cost"] - losses,
        cold_saving=cold,
        trial_overhead=sum(v["extra"] for v in rows) + trial["cost"],
    )


def assess(trial, signals):
    """Infer shared conditions from different successful task profiles.

    A rule is the intersection of two different positive profiles, never an
    arbitrary subset of a lone profile. Check *all* matched pairs, including
    counterexamples. Confirmation belongs only to the rule tried prospectively.
    """
    query = frozenset(signals)
    matches = sorted(query.intersection(trial["origin_cues"]))
    votes = trial["votes"]
    exact = _evaluate(
        trial, [v for v in votes if v["cues"] == sorted(query)], matches, sorted(query), "exact"
    )
    if not matches or exact["status"] in {
        "confirmed",
        "regression",
        "more_expensive",
        "cache_sensitive",
    }:
        return exact
    positive = {
        frozenset(v["cues"]) for v in votes if v["new"] and v["saved"] > 0 and v["cold_saved"] > 0
    }
    rules = {a & b for a, b in combinations(positive, 2) if a & b and a & b <= query}
    options = [exact]
    for core in sorted(rules, key=lambda rule: (-len(rule), sorted(rule))):
        local = [v for v in votes if core.issubset(v["cues"])]
        # An unseen extra cue is not automatically safe. Require support from
        # distinct winning contexts for each generalized decision.
        covered = set().union(*(p for p in positive if core <= p))
        if not query.issubset(covered):
            continue
        result = _evaluate(trial, local, matches, sorted(core), "shared")
        if result["status"] in {"confirmed", "probation"}:
            # Transfer only the hypothesis. The new profile must earn its own
            # successful pair *after* the common rule is identified. Do not
            # retroactively relabel the observations that created the rule.
            result["local_support"] = sum(
                v["cues"] == sorted(query)
                and v["rule"] == result["rule"]
                and v["old"]
                and v["new"]
                and v["saved"] > 0
                and v["cold_saved"] > 0
                for v in local
            )
            if not result["local_support"]:
                result["status"] = "validate"
            options.append(result)
    # An exact observed harm cannot be outvoted. Among safe rules prefer the
    # most specific confirmed one, with no task labels or input text in state.
    return max(
        options,
        key=lambda r: (
            r["status"] == "confirmed",
            r["status"] == "probation",
            r["status"] == "validate",
            len(r["rule"][1]),
            r["robust_saving"],
        ),
    )


def profiles(trial):
    scopes = {tuple(trial["origin_cues"]), *(tuple(v["cues"]) for v in trial["votes"])}
    return [dict(cues=scope, **assess(trial, scope)) for scope in sorted(scopes)]


def record(trial, task, signals, old, new, *, confirming=False, extra=0):
    """The same parent/child orientation is used even when the child ran first."""
    if old["visible"] is None or new["visible"] is None:
        return "abstain"
    if task == trial["source_task"] or any(v["task"] == task for v in trial["votes"]):
        raise ValueError("duplicate comparison")
    prior = assess(trial, signals)
    if not prior["matched"]:
        raise ValueError("unrelated comparison")

    def cold(row):
        return row["input"] * 100 + row["output"] * 400

    trial["votes"].append(
        dict(
            task=task,
            cues=sorted(set(signals)),
            old=old["visible"],
            new=new["visible"],
            saved=old["fee"] - new["fee"],
            cold_saved=cold(old) - cold(new),
            extra=extra,
            rule=prior["rule"],
            confirms=bool(confirming and prior["status"] == "probation" and new["visible"]),
        )
    )
    return assess(trial, signals)["status"]


@dataclass(frozen=True)
class Plan:
    main: dict
    test: dict | None
    fallback: dict | None
    audit: dict


def validate(state):
    """Rebuild the version graph from bounded edits. Never execute stored free text."""
    policies = {identity(state["current"]): state["current"]}
    tasks = set()
    seen = set(state["seen"])
    for trial in state.get("trials", []):
        parent = policies.get(trial["parent"])
        if parent is None or mutate(parent, trial["edits"]) != trial["child"]:
            raise ValueError("invalid policy lineage")
        child = identity(trial["child"])
        if child in policies or child in state["retired"]:
            raise ValueError("invalid child version")
        policies[child] = trial["child"]
        origin = trial["origin_cues"]
        if (
            trial["source_task"] not in seen
            or trial["source_task"] in tasks
            or not origin
            or not set(origin) <= CUES.keys()
            or type(trial["cost"]) is not int
            or trial["cost"] < 0
        ):
            raise ValueError("invalid trial")
        tasks.add(trial["source_task"])
        for v in trial["votes"]:
            if (
                v["task"] in tasks
                or v["task"] not in seen
                or not v["cues"]
                or not set(v["cues"]) <= CUES.keys()
                or not set(v["cues"]).intersection(origin)
                or not isinstance(v.get("rule"), list)
                or len(v["rule"]) != 2
                or v["rule"][0] not in {"exact", "shared"}
                or not v["rule"][1]
                or not set(v["rule"][1]).issubset(v["cues"])
                or type(v["confirms"]) is not bool
                or type(v["cold_saved"]) is not int
                or type(v["extra"]) is not int
                or v["extra"] < 0
                or type(v["old"]) is not bool
                or type(v["new"]) is not bool
                or type(v["saved"]) is not int
            ):
                raise ValueError("invalid comparison")
            tasks.add(v["task"])


def plan(state, task, *, frozen=False, files=None):
    validate(state)
    proposed = for_cues(
        state, cues(task), frozen=frozen, duplicate=fingerprint(task) in state["seen"]
    )
    # A generic description can look identical to a previously approved job.
    # Require a real check target in this checkout before changing the main worker.
    if files is not None and proposed.audit["path"] and not targets_for_task(task, files):
        audit = dict(proposed.audit, reason="no_target", withheld=proposed.audit["path"], path=[])
        return Plan(state["current"], None, None, audit)
    return proposed


def for_cues(state, signals, *, frozen, duplicate=False):
    main = state["parent"] if frozen and state["probation"] else state["current"]
    audit = dict(protocol=PROTOCOL, cues=signals, path=[], assessments=[], reason="no_support")
    if duplicate or not signals:
        audit["reason"] = "duplicate" if duplicate else "no_cues"
        return Plan(main, None, None, audit)
    fallback = None
    while True:
        choices = {}
        for trial in state.get("trials", []):
            if trial["parent"] != identity(main):
                continue
            result = assess(trial, signals)
            child = identity(trial["child"])
            audit["assessments"].append(dict(parent=trial["parent"], child=child, **result))
            # Stable precedence for an incumbent over a new, equally qualified variant.
            choices.setdefault(result["status"], trial["child"])
        if "confirmed" in choices:
            fallback, main = main, choices["confirmed"]
            audit["path"].append(identity(main))
            audit["reason"] = "confirmed"
            continue
        if "probation" in choices and not frozen:
            audit["reason"] = "probation"
            audit["path"].append(identity(choices["probation"]))
            return Plan(choices["probation"], main, main, audit)
        if not fallback:
            audit["reason"] = next(
                (
                    s
                    for s in (
                        "regression",
                        "more_expensive",
                        "cache_sensitive",
                        "probation",
                        "validate",
                        "wait",
                    )
                    if s in choices
                ),
                "no_support",
            )
        candidate = choices.get("validate") or choices.get("wait")
        return Plan(main, None if frozen else candidate, fallback, audit)


def feedback(state, selected, key, actual, other, meter, scope, *, probe_fee=0):
    """Update exactly the edge that was measured. Only future requests can benefit."""
    from .policy import propose

    version = identity(selected.main)
    signals = selected.audit["cues"]
    state["seen"].append(key)
    # Keep observations and reflection credit bound to the actual main version.
    node = state.setdefault("nodes", {}).setdefault(
        version, dict(credit=0, recent=[], outcomes=[], proposal_cost=0)
    )
    node["recent"] = (node["recent"] + [actual])[-8:]
    node["credit"] += actual["opportunity"]
    state["recent"] = (state["recent"] + [actual])[-8:]
    trial_policy = comparison(selected, actual["visible"])
    if trial_policy:
        if other is None:
            return dict(decision="abstain")
        testing_parent = trial_policy == selected.fallback
        child, parent = (
            (selected.main, trial_policy) if testing_parent else (trial_policy, selected.main)
        )
        trial = next(t for t in state["trials"] if t["child"] == child)
        if trial["parent"] != identity(parent):
            raise ValueError("comparison does not match selected versions")
        old, new = (other, actual) if testing_parent else (actual, other)
        decision = record(
            trial, key, signals, old, new, confirming=testing_parent, extra=other["fee"] + probe_fee
        )
        if decision == "regression" and testing_parent:
            decision = "rollback"
        detail = dict(
            event=decision,
            version=identity(child),
            parent=trial["parent"],
            edits=trial["edits"],
            cues=signals,
            pairs=len(trial["votes"]),
        )
        state["outcomes"].append(detail)
        state["nodes"][trial["parent"]]["outcomes"].append(detail)
        return dict(decision=decision, comparison_after=assess(trial, signals))

    if selected.audit["reason"] == "no_target":
        return dict(decision="abstain")
    if not signals:
        return dict(decision="observe")
    # Reuse the constrained proposer and the same metered budget as the main run.
    local = dict(
        node,
        current=selected.main,
        locked_fields=state.get("locked_fields", ()),
        pending=None,
        retired=state["retired"],
        seen_versions=state["seen_versions"],
    )
    try:
        proposal = propose(local, meter, scope + "/propose")
    except (RuntimeError, OSError, ValueError) as exc:
        proposal = dict(event="unavailable", error=type(exc).__name__)
    node.update(credit=local["credit"], proposal_cost=local["proposal_cost"])
    if local["pending"]:
        trial = dict(local["pending"], parent=version, origin_cues=signals, source_task=key)
        state.setdefault("trials", []).append(trial)
    return dict(decision="observe", proposal=proposal)


def comparison(selected, visible):
    # Prioritize diagnosing a failing deployed policy over testing a new child.
    if visible is False and selected.fallback:
        return selected.fallback
    return selected.test
