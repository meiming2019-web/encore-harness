"""CLI support for evaluation-aware stops. Only a candidate is ever exported."""

from __future__ import annotations

import json
from importlib.resources import files

from encore_harness.engine.core import balance, digest, load, restrict, save
from encore_harness.engine.sandbox import unpack

from .checked import run
from .stopping import EMPTY, fit, options
from .witness import Witness


def learned(examples=None):
    if examples:
        return fit(load(examples))
    data = json.loads(files("encore_harness").joinpath("stopping.json").read_text(encoding="utf8"))
    if data["version"] != digest(data["policy"]) or data["policy"] not in options():
        raise ValueError("invalid stopping policy")
    return data


def disposition(trace, probe=None):
    """Keep answer quality separate from time spent. A successful legacy suite is weak evidence."""
    key = trace["selection"]["patch"]
    control = trace["controls"].get(key, {})
    legacy = control.get("status", "unavailable")
    signal = next(
        (r["signal"] for r in (probe or {}).get("samples", []) if r["patch"] == key), None
    )
    if key == EMPTY:
        return "no_patch"
    if legacy == "regression" or signal == "regression":
        return "regression_detected"
    if signal in ("still_red", "unstable"):
        return "conflicting_evidence"
    if legacy == "repaired_visible":
        return "existing_failure_repaired"
    if signal in ("confirmed", "behavior_only"):
        return "generated_example_passed"
    if legacy == "preserved":
        return "existing_tests_preserved"
    return "insufficient_evidence"


def reproduction_result(t, trained, meter, out):
    key = t["selection"]["patch"]
    proof = t["evidence"]
    signal = proof["results"].get(key, {}).get("signal", "unknown")
    if key == EMPTY:
        signal = "no_patch"
    elif not proof["ready"]:
        signal = "reproduction_unavailable"
    verified = (
        signal == "reproduced_and_fixed"
        and t["selection"]["why"] == "reproduction"
        and proof["ready"]
        and proof["source"] == t["selection"]["fixture"]
        and digest(t["selected"]) == key
    )
    paid, reserved = balance(meter)
    return dict(
        action=t["selection"]["why"],
        status=t["status"],
        version=trained["audit_hash"],
        calls=len(t["receipts"]),
        candidate=key,
        evidence=signal,
        selected="first" if verified else None,
        review_required=True,
        verified_independently=None,
        patch=str((out / "first/result.diff").resolve()) if verified else None,
        reproduction_module=proof["path"],
        reproduction_passed=bool(verified),
        total_cny=paid / 1e8,
        reserved_cny=reserved / 1e8,
        directory=str(out.resolve()),
    )


def execute(meta, raw, trained, meter, scope, out, extra, *, probe_after=False, fixture=None):
    if fixture is not None:
        if not trained.get("reproduction") or probe_after:
            raise ValueError("Unapproved reproduction mode")
        from .repro_runner import run as run_reproduction

        t = run_reproduction(meta, raw, fixture, meter, scope, out / "first")
        return reproduction_result(t, trained, meter, out)
    policy = trained["policy"]
    if policy["buy"] and not extra:
        raise ValueError("A paid probe needs an additional allowance")

    # A newly fitted policy with an in-loop probe must respect both limits. Use a scoped
    # meter view for that call only. Main coding calls keep the original total ceiling.
    class Limited:
        def ask(self, request_scope, *args, **kwargs):
            if not request_scope.endswith("/probe"):
                return meter.ask(request_scope, *args, **kwargs)
            total = meter.cap
            try:
                if not restrict(meter, extra):
                    raise RuntimeError("no verification headroom")
                return meter.ask(request_scope, *args, **kwargs)
            finally:
                meter.cap = total

    t = run(meta, raw, policy, Limited(), scope, out / "first")
    selected = t["selection"]["patch"]
    probe = t["witness"]
    paid_main = balance(meter)[0]
    warning = None
    if probe_after and not probe and selected != EMPTY:
        w = Witness(meta["task"], unpack(raw), meter, scope)
        if restrict(meter, extra):
            try:
                w.evaluate(t["patches"][selected], t["selection"]["step"])
            except (OSError, RuntimeError, ValueError, TypeError, KeyError) as exc:
                warning = type(exc).__name__
            probe = w.log
            save(out / "assessment.json", probe)
        else:
            warning = "no verification headroom"
    paid, reserved = balance(meter)
    status = disposition(t, probe)
    hold = status in ("regression_detected", "conflicting_evidence", "no_patch")
    return dict(
        status=t["status"],
        action=t["selection"]["why"],
        calls=len(t["receipts"]),
        version=trained["version"],
        evidence=status,
        check_seconds=t["check_seconds"],
        tests=t["controls"].get(selected, {}),
        probe_status=(probe or {}).get("status"),
        probe_error=warning,
        selected=None if hold else "first",
        candidate=selected,
        patch=None if hold else str((out / "first/result.diff").resolve()),
        review_required=True,
        verified_independently=None,
        total_cny=paid / 1e8,
        postcheck_cny=(paid - paid_main) / 1e8,
        reserved_cny=reserved / 1e8,
        directory=str(out.resolve()),
    )
