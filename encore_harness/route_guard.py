"""Critique generated decisions against observable budgets, before they see a new job."""

from __future__ import annotations

import ast
import json

from encore_harness.engine.core import digest, encode

from .dispatch import AUTHOR, OPTIONS, fields, program_id, verify
from .toolbox import invoke


def audit(source, rows, *, run=invoke):
    row = next((r for r in rows if r["output"]), rows[-1])
    # Scale the stress cases to a real historical fee, not a hand chosen trigger.
    u = max(1, row["cost"])
    normal = fields(
        event=row["event"][:1000],
        issue=row["issue"][:320],
        remaining=8,
        benefit=u,
        price=dict(memory=u // 4, sop=u // 3, tool=u // 5, all=u // 2),
    )
    expensive = dict(normal, price={k: u + 1 for k in normal["price"]})
    funded = dict(
        normal, credit=u * 6, compare_cost=u * 4, revision_cost=u, forecast=u * 5, opportunities=5
    )
    scenarios = [
        ("ordinary", "offer", normal),
        ("unaffordable", "offer", expensive),
        ("no next step", "offer", dict(normal, remaining=0)),
        ("no benefit", "offer", dict(normal, benefit=0)),
        ("no credit", "review", dict(funded, credit=0)),
        ("positive headroom", "review", funded),
        ("measured regression", "review", dict(funded, losses=1, saved=-u)),
        ("cost exceeds opportunity", "review", dict(funded, forecast=0)),
    ]
    actions = run(source, [dict(task=p, files=f) for _, p, f in scenarios])
    problems = []
    for (label, phase, f), a in zip(scenarios, actions, strict=True):
        if a not in OPTIONS[phase]:
            problems.append(label + ": bad return value")
        elif phase == "offer" and (
            a != "skip"
            and (not f["remaining"] or not f["benefit"])
            or a in ("memory", "sop")
            and f["price"][a] >= f["benefit"]
        ):
            problems.append(label + ": proposed " + a + " despite no positive margin")
        elif phase == "review" and a != "wait":
            unit = f["compare_cost" if a == "compare" else "revision_cost"]
            if unit > f["credit"] or unit >= f["forecast"]:
                problems.append(label + ": requested " + a + " without enough return")
    literals = {
        n.value
        for n in ast.walk(ast.parse(source))
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
    }
    if "inspected" in literals and "inspect" not in literals:
        problems.append(
            "unreachable inspected branch: offer never returns inspect. "
            "Use local inspection when it could distinguish cases or remove dead logic."
        )
    return dict(
        actions={s[0]: a for s, a in zip(scenarios, actions, strict=True)}, problems=problems
    )


def critique(candidate, rows, meter, scope, *, run=invoke):
    """At most two repairs from mechanical checks. Failure leaves the default in place."""
    if candidate["status"] != "candidate":
        return candidate
    first = audit(candidate["source"], rows, run=run)
    if not first["problems"]:
        return dict(candidate, audit=first)
    history = dict(
        original=candidate["source"],
        failed_checks=first["problems"],
        instructions="Correct these failed counterfactual checks. The offer has no output. "
        "Local inspection itself is free of model fees. At inspected, you can distinguish "
        "actionable evidence from generic lists. All actual interventions must have price "
        "strictly below benefit. Avoid unsupported heuristics. Never hardcode the test values.",
    )
    messages = [dict(role="system", content=AUTHOR), dict(role="user", content=encode(history))]
    log = dict(
        parent=candidate["version"],
        prior_audit=first,
        receipts=list(candidate["receipts"]),
        attempts=[],
    )
    for iteration in range(2):
        suffix = "/critique" if not iteration else "/correction"
        raw, bill = meter.ask(scope + suffix, messages, limit=1800)
        log["receipts"].append(bill)
        log["request"] = digest(messages)
        try:
            item = json.loads(raw["content"])
            if item == {"defer": True}:
                return dict(log, status="defer")
            source = item["source"]
            checks = verify(source, rows, run=run)
            result = audit(source, rows, run=run)
            version = program_id(candidate["asset"], source)
            log["attempts"].append(dict(version=version, audit=result))
            if not result["problems"]:
                return {
                    **candidate,
                    **log,
                    "source": source,
                    "version": version,
                    "checks": checks,
                    "reason": str(item["rationale"])[:600],
                    "audit": result,
                }
            if iteration:
                return dict(log, status="rejected", audit=result)
            messages.extend(
                [
                    dict(role="assistant", content=raw["content"][:8500]),
                    dict(
                        role="user",
                        content=encode(
                            dict(
                                failed_checks=result["problems"],
                                instructions="Repair the remaining violations. Inspection still takes time. "
                                "Decline unnecessary operations when there is no potential benefit. "
                                "Respect actual costs in every phase. Return complete corrected JSON, or defer.",
                            )
                        ),
                    ),
                ]
            )
        except (KeyError, TypeError, ValueError, RuntimeError, RecursionError) as exc:
            return dict(log, status="rejected", error=type(exc).__name__)
