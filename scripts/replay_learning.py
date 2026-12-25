"""Read-only replay of anonymized development summaries. No API or sandbox."""

from pathlib import Path

from encore_harness import loops
from encore_harness.engine.core import load, sha

DATA = Path(__file__).resolve().parents[1] / "examples/learning.json"
CHECKSUM = "89119348b77b4c67a223fecac56cf2cbac3963da8cbc99b5e149303c6096178a"


def replay():
    if sha(DATA.read_bytes()) != CHECKSUM:
        raise ValueError("The recorded demo changed")
    data = load(DATA)
    records = loops.prior()
    keys = sorted(records)
    history = {}
    print(
        "Replay development tasks in order. Count consecutive matches of the command, "
        "exit code and output."
    )
    previous = None
    for i, position in enumerate(data["order"], 1):
        if position is None:
            continue
        key = keys[position]
        history[key] = records[key]
        current = loops.fit(history)
        if i == 1 or current["cut"] != previous:
            previous = current["cut"]
            print(f"After task {i}   Stop threshold   {previous or 'Need more evidence.'}")
    if history != records or loops.fit(history)["version"] != data["version"]:
        raise ValueError("Training summaries do not match the installed prior")
    print(
        f"{len(history)} of {len(data['order'])} traces had aligned calls and events. "
        "The rule applies only to repeated reads when there is no patch to export."
    )
    print(
        "\nCheck development traces from other versions for counterexamples. "
        "This replay leaves live history unchanged."
    )
    for i, row in enumerate(data["validation"], 1):
        if row is None:
            continue
        history[f"other:{i}"] = row
        observed = loops.fit(history)
        if observed["cut"] != previous:
            previous = observed["cut"]
            print(
                f"Trace {i} shows a new action after {row['recovered']} repeated observations. "
                "Withdraw the rule."
            )
    repair = data["repair"]
    before, after = (repair["arms"][k] for k in ("main", "shadow"))
    print("\nSeparate development comparison   Make sqlparse recognize MATERIALIZED as a keyword.")
    print("Recorded model proposal  ", " -> ".join(repair["proposal"]["recipe"]))
    for label, arm in [("Baseline", before), ("Candidate", after)]:
        print(
            f"{label}   {arm['requests']} calls   {arm['passed']}/{arm['tests']} tests passed   "
            f"CNY {arm['units'] / 1e8:.8f}"
        )
    saving = (before["units"] - after["units"]) / 1e8
    print(
        f"This run saved CNY {saving:.8f}. Generating the proposal cost "
        f"CNY {repair['proposal_units'] / 1e8:.8f}, excluding the cost of the comparison."
    )
    print(
        "Recorded decision  ", repair["decisions"], "  Keep the baseline after only one comparison."
    )
    print("This replay made no model calls and ran no recorded commands.")


if __name__ == "__main__":
    replay()
