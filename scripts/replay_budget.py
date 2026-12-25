"""Recompute budget decisions from development summaries. No API, Docker or live state."""

from pathlib import Path

from encore_harness import joint
from encore_harness.engine.core import load, sha

DATA = Path(__file__).resolve().parents[1] / "examples/budget.json"
CHECKSUM = "16b55d3c47e1577931e9d69a588e776bde81373874b3830063082e32fbd82abf"


def replay():
    if sha(DATA.read_bytes()) != CHECKSUM:
        raise ValueError("Unexpected recording")
    data = load(DATA)
    print(
        "This replay uses the older comparison policy. For the phase-based policy, "
        "run python3 -B -S -m scripts.replay_decision"
    )
    memory = {}
    print(
        "Start with empty memory and replay six development tasks in order. "
        "Only two have a qualifying independent reproduction."
    )
    for n, r in enumerate(data["dev"], 1):
        if not r["first"]:
            continue
        suffix = sum(r["fees"][r["first"] :])
        joint.record(memory, "reproduction", r["id"], r["same"], suffix)
        decision = joint.assess(memory, "reproduction")
        outcome = (
            "Allow early review on future tasks"
            if decision["enabled"]
            else "Keep observing until more evidence arrives"
        )
        print(
            f"Task {n}   The reproduction passed at call {r['first']}. "
            f"The final patch at call {len(r['fees'])} was identical. {outcome}."
        )

    print(
        "\nNow use only existing tests after an edit. "
        f"{len(data['weak'])} of 22 development tasks qualified for this comparison."
    )
    for r in data["weak"]:
        joint.record(memory, "old_suite", r["id"], r["same"], r["saved"])
        if not r["same"]:
            print(
                f"sqlparse passed existing tests at call {r['first']}, "
                f"but submitted a different patch at call {r['end']}."
            )
    rule = joint.assess(memory, "old_suite")
    print(
        f"Final patches   Unchanged {rule['same']}, changed {rule['changed']}. Disable this rule."
        if not rule["enabled"]
        else "Allow early review."
    )
    if not joint.assess(memory, "reproduction")["enabled"]:
        raise ValueError("Unexpected replay decision")
    x = data["tinydb"]
    print("\nFreeze memory. TinyDB should treat a string as one query value.")
    print(
        f"After call {x['call']}, the independent reproduction passed twice in a row "
        f"and all {x['original_tests']} existing tests still passed."
    )
    print(
        f"Send the patch for review at CNY {x['cost'] / 1e8:.8f}. "
        "The held-out results are still hidden."
    )
    print(
        f"The full run used {x['full']} calls and cost CNY {x['full_cost'] / 1e8:.8f}. "
        "Both patches were identical and passed the held-out test_any test."
    )
    print(
        "A fixed stopping rule with the same checks saved just as much on this task. "
        "This replay made no model calls and wrote no run history."
    )


if __name__ == "__main__":
    replay()
