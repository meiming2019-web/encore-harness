"""Relearn two stopping decisions from local observations. No model, commands or writes."""

from pathlib import Path

from encore_harness import value
from encore_harness.engine.core import digest, load, sha

DATA = Path(__file__).resolve().parents[1] / "examples/decisions.json"
CHECKSUM = "219f23c2d0006eaf3dbe8208291d27ee0b270b2c01b4000c482a159f25f69df8"


LABELS = {
    value.DIRECT: "Passed on the first check",
    value.REPAIRED: "Passed after an earlier failure",
}


def develop(rows, on_change=None):
    memory = {}
    previous = {phase: False for phase in value.PHASES}
    for n, r in enumerate(rows, 1):
        d = value.Decision(memory, "repo", observe=True)
        last = "unknown"
        for p in r["points"]:
            d.see(**p)
            if p["patch"] == r["end"]:
                last = p["signal"]
        report = dict(
            rule=d.rule, hit=d.hit, first_red=d.first_red, final=dict(patch=r["end"], signal=last)
        )
        value.episode(memory, r["key"], report, r["status"], r["fees"])
        if on_change:
            for phase in value.PHASES:
                rule = value.assess(memory, "repo", phase)
                if rule["enabled"] != previous[phase]:
                    on_change(n, rule)
                    previous[phase] = rule["enabled"]
    return memory


def choose(memory, points):
    d = value.Decision(memory, "repo")
    for p in points:
        stop = d.see(**p)
        outcome = {
            value.GREEN: "Reproduction and regression checks passed",
            "still_failing": "Reproduction still fails",
            "regression": "Regression detected",
        }.get(p["signal"], "No reliable check result")
        action = (
            "Send for early review"
            if stop
            else "Keep the candidate and continue"
            if d.hit
            else "Continue editing"
        )
        print(f"  Call {p['call']:>2}   {outcome}. {action}.")
        if stop:
            break
    return d.hit


def replay():
    if sha(DATA.read_bytes()) != CHECKSUM:
        raise ValueError("Unexpected recording")
    data = load(DATA)

    def transition(n, rule):
        reason = (
            "Savings remain after excluding the largest saving. Allow early review"
            if rule["enabled"]
            else "A later edit made the benefit uncertain. Withdraw early review"
        )
        print(f"  After task {n:>2}   {LABELS[rule['phase']]}. {reason}.")

    print(
        "Start with empty memory and replay tasks in order. "
        "The baseline ran to completion during development so later edits were observable."
    )
    memory = develop(data["development"], transition)
    rules = [value.assess(memory, "repo", p) for p in value.PHASES]
    if [r["version"] for r in rules] != data["rules"]:
        raise ValueError("Different learned decisions")
    print(
        f"Of {len(data['development'])} development traces, "
        f"{len(memory['repo'])} had a complete follow-up record."
    )
    for rule in rules:
        label = LABELS[rule["phase"]]
        action = "Allow early review" if rule["enabled"] else "Keep observing"
        print(
            f"  {label}   Unchanged final patches {rule['same']}, "
            f"later edits with uncertain impact {rule['ambiguous']}. {action}."
        )
    fixed = digest(memory)
    print("Replay three tasks with frozen memory. Show checks only when the patch changes.")
    for name, description in [
        ("tinydb", "TinyDB must support both copying and serializing query objects."),
        (
            "wcwidth",
            "wcwidth should adjust a watch character's width only once for repeated VS15s.",
        ),
        ("arrow", "Arrow must format quarter units correctly in Russian."),
    ]:
        r = data["cases"][name]
        print("\n" + description)
        hit = choose(memory, r["points"])
        # The confirmation here is a recorded outcome of rerunning the public checks.
        # Independent grading is displayed only after selecting the export.
        restore = not hit["stop"] and r.get("confirmed", False)
        chosen = hit["patch"] if hit["stop"] or restore else r["end"]
        if chosen != r["choice"] or digest(memory) != fixed:
            raise ValueError("Unexpected choice or memory update")
        n = hit["call"] if hit["stop"] else len(r["fees"])
        if restore:
            print(
                f"  After the baseline run, the final patch failed again and the backup passed. "
                f"Restore the patch from call {hit['call']}."
            )
        if name == "tinydb":
            print(
                "  Independent grading found that call 7 only fixed copying. "
                "Call 11 also fixed serialization."
            )

        def ok(b):
            return "passed" if b else "failed"

        print(
            f"  Baseline   {len(r['fees'])} calls, CNY {sum(r['fees']) / 1e8:.6f}, "
            f"{ok(r['last_ok'])}."
            f"\n  Replay     {n} calls, CNY {sum(r['fees'][:n]) / 1e8:.6f}, "
            f"{ok(r['first_ok'] if chosen == hit['patch'] else r['last_ok'])}."
        )
    print(
        "\nThis replay recomputes stops from recorded checks, then shows independent grades. "
        "Early review and recovery both leave the patch for human review."
    )


if __name__ == "__main__":
    replay()
