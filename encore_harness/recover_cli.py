"""Optional one-shot recovery. Never overwrite the first patch or edit a user's checkout."""

from __future__ import annotations

import argparse
import json
import os
import uuid
from importlib.resources import files
from pathlib import Path

from encore_harness.engine.cli import committed, release
from encore_harness.engine.core import ROOT, Meter, balance, digest, load, restrict, save
from encore_harness.engine.sandbox import pack

from .admission import select
from .continuation import complete, facts, inspect_draft
from .recovery import choose, fit, route


def program(variant, examples=None):
    if variant == "checked":
        from .checked_cli import learned
        from .stop_release import released

        if examples:
            return dict(learned(examples), source="candidate_only")
        return released()
    if variant == "auto":
        result = (
            select(load(examples))
            if examples is not None
            else json.loads(
                files("encore_harness").joinpath("recovery_auto.json").read_text(encoding="utf8")
            )
        )
    elif examples is None:
        result = json.loads(
            files("encore_harness").joinpath("recovery_programs.json").read_text(encoding="utf8")
        )[variant]
    else:
        result = fit(load(examples), strict=variant == "strict")
    choose(result, facts(dict(events=[], receipts=[], changes={})))
    return result


def recover(t, raw, policy, meter, extra, worker, scope, *, review=inspect_draft):
    """Take at most one action. The result is a patch for review, never an acceptance label."""
    action = route(policy, t)
    audit = dict(
        version=policy["version"],
        observed=facts(t),
        first=digest(t),
        recommended=action,
        action=action,
        selected="first" if action == "keep" else None,
    )
    if action in ("keep", "stop"):
        return audit
    if not restrict(meter, extra):
        return dict(audit, action="stop", reason="insufficient headroom")
    try:
        if action == "review":
            r = review(t, raw, meter, scope + "/review")
            if r["patch"] != digest(t["changes"]) or r["trace"] != audit["first"]:
                raise ValueError("review of a different patch")
            audit["review"] = r
            if r["decision"] == "submit" and r.get("bill"):
                audit["selected"] = "first"
        else:
            other = worker(action)
            if other["task"] != t["task"]:
                raise ValueError("task changed")
            audit.update(second=digest(other), selected="second" if complete(other) else None)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
        audit.update(selected=None, error=type(exc).__name__)
    return audit


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("--repo", type=Path, default=Path.cwd())
    p.add_argument("--task", default="")
    p.add_argument("--variant", choices=["auto", "simple", "strict", "checked"], default="auto")
    p.add_argument(
        "--check-behavior",
        action="store_true",
        help="With --variant checked, ask for one independent behavioral example within the extra allowance",
    )
    p.add_argument(
        "--repro-file",
        type=Path,
        help="With --variant checked, use a separate failing pytest module in isolated checks only",
    )
    p.add_argument(
        "--examples",
        type=Path,
        help="Learn from a local JSON array of paired development outcomes. Never include evaluation labels.",
    )
    p.add_argument("--cap", type=float, default=0.50, help="CNY ceiling for the entire job")
    p.add_argument(
        "--extra-cap", type=float, default=0.12, help="Within the total, ceiling for recovery"
    )
    p.add_argument(
        "--inspect", action="store_true", help="Inspect the rule and evidence without a model call"
    )
    p.add_argument(
        "--live",
        action="store_true",
        help="Send public task, code and shell excerpts to DeepSeek and run Docker",
    )
    a = p.parse_args(argv)
    if a.variant == "checked" and a.examples and not a.inspect:
        p.error("Refitted stopping candidates are inspection-only pending independent evaluation")
    if a.repro_file and (a.variant != "checked" or a.check_behavior or a.inspect):
        p.error(
            "--repro-file requires --variant checked and excludes --check-behavior and --inspect"
        )
    if a.check_behavior and (a.variant != "checked" or not a.extra_cap):
        p.error("--check-behavior requires --variant checked and extra allowance")
    if not 0 < a.cap <= 100 or not 0 <= a.extra_cap <= 100 or a.inspect and (a.live or a.task):
        p.error("invalid cap or incompatible inspection request")
    try:
        policy = program(a.variant, a.examples)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        p.error(f"Cannot read development examples or policy ({type(exc).__name__})")
    if a.inspect:
        print(json.dumps(dict(program=policy, paid_requests=0), indent=2))
        return
    if not a.task.strip():
        p.error("provide --task or --inspect")
    base, tree = committed(a.repo)
    meta = dict(base=base, task=a.task, id=digest([base, a.task]), source="local")
    fixture = None
    if a.repro_file:
        from .repro import resolve

        if not policy["reproduction"]:
            p.error("The reproduction shortcut was not approved for this release")
        try:
            path = a.repro_file
            if not path.is_file() or not 0 < path.stat().st_size <= 2_000_000:
                p.error("Expected a nonempty pytest file of at most 2 MB")
            source = path.read_bytes().decode("utf8")
            fixture = dict(name=path.name, source=source)
            fixture["module"] = resolve(a.task, tree, path.name)
        except (ValueError, OSError) as exc:
            p.error(f"Invalid reproduction file ({exc})")
    if not a.live:
        print(
            json.dumps(
                dict(
                    files=len(tree),
                    version=policy["version"],
                    paid_requests=0,
                    cap=a.cap,
                    extra_cap=min(a.extra_cap, a.cap),
                    **({"reproduction_module": fixture["module"]} if fixture else {}),
                )
            )
        )
        return
    if not os.environ.get("DEEPSEEK_API_KEY"):
        p.error("Set DEEPSEEK_API_KEY for live use")
    from encore_harness.engine.agent import run_task
    from encore_harness.engine.workflow import BASE

    job = uuid.uuid4().hex
    out = ROOT / "recovery" / job
    out.mkdir(parents=True, mode=0o700)
    meter = Meter(a.cap, True, root=out)
    save(out / "policy.json", policy)
    raw = pack(tree)
    scope = "recovery/" + job
    try:
        if a.variant == "checked":
            from .checked_cli import execute

            log = execute(
                meta,
                raw,
                policy,
                meter,
                scope,
                out,
                round(a.extra_cap * 1e8),
                probe_after=a.check_behavior,
                fixture=fixture,
            )
            save(out / "decision.json", log)
            print(json.dumps(log, ensure_ascii=False))
            if not log["selected"]:
                raise SystemExit(2)
            return
        first = run_task(meta, raw, release()["policy"], meter, scope + "/first", out / "first")
    except (OSError, RuntimeError, ValueError) as exc:
        paid, reserved = balance(meter)
        log = dict(
            action="stop",
            selected=None,
            error=type(exc).__name__,
            stage="first",
            total_cny=paid / 1e8,
            reserved_cny=reserved / 1e8,
            verified_independently=None,
        )
        save(out / "decision.json", log)
        print(json.dumps(dict(log, directory=str(out.resolve()))))
        raise SystemExit(2) from exc

    def worker(action):
        config = BASE if action == "switch" else release()["policy"]
        return run_task(meta, raw, config, meter, scope + "/second", out / "second")

    before = balance(meter)[0]
    log = recover(first, raw, policy, meter, round(a.extra_cap * 1e8), worker, scope)
    paid, reserved = balance(meter)
    log.update(
        main_cny=before / 1e8,
        extra_cny=(paid - before) / 1e8,
        total_cny=paid / 1e8,
        reserved_cny=reserved / 1e8,
        review_required=True,
        verified_independently=None,
    )
    save(out / "decision.json", log)
    selected = log["selected"]
    print(
        json.dumps(
            dict(
                log,
                patch=str((out / selected / "result.diff").resolve()) if selected else None,
                directory=str(out.resolve()),
            ),
            ensure_ascii=False,
        )
    )
    if not selected:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
