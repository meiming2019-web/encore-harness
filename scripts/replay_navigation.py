"""Recompute two rankings from real development votes. No repository or model needed."""

from collections import Counter
from pathlib import Path

from encore_harness.engine.core import digest, load, sha
from encore_harness.navigation import order, weights

DATA = Path(__file__).resolve().parents[1] / "examples/navigation.json"
CHECKSUM = "3f532d53fe544641acab525a0bd05bc2b85161f4e3aa280eb412b21a719df560"


def replay():
    if sha(DATA.read_bytes()) != CHECKSUM:
        raise ValueError("Navigation recording changed")
    data = load(DATA)
    memory = {}
    outcomes = Counter()
    last = None
    print(
        f"Replay {len(data['development'])} development tasks in order from empty memory. "
        "This recomputes weights without rerunning tests."
    )
    for number, event in enumerate(data["development"], 1):
        outcomes[event["event"]] += 1
        if event["event"] != "recorded":
            continue
        if event["verified"] != "reproduced_and_fixed" or event["key"] in memory:
            raise ValueError("Invalid vote")
        memory[event["key"]] = event["vote"]
        score = weights(memory)["test_peer"]
        if score != last:
            print(
                f"  After task {number:2}   Matching test names   Helpful {score['wins']}, "
                f"misleading {score['losses']}, weight {score['weight']:.2f}."
            )
            last = score
    rules = weights(memory)
    if digest(rules) != data["policy"]:
        raise ValueError("Different learned weights")
    print(
        f"{len(memory)} tasks provided votes, "
        f"{outcomes['unverified']} did not meet submission or verification criteria, "
        f"and {outcomes['uninformative']} could not distinguish the signals. Freeze memory."
    )
    print(
        "A single vote has zero weight. Subtract losses from wins, move the margin "
        "one vote toward zero and divide by the total votes. Ties have zero weight."
    )
    for case in data["cases"]:
        rows = case["candidates"]
        first = rows[0]
        chosen = order(rows, rules)[0]
        if [chosen["path"], chosen["line"], chosen["reason"]] != case["chosen"]:
            raise ValueError("Rank mismatch")
        print(f"\n{case['repo']}  {case['task']}\n{case['description']}")
        for name, row in [("Static ranking", first), ("Learned ranking", chosen)]:
            parts = " ".join(
                f"{feature}({rules.get(feature, {}).get('weight', 0):+.2f})"
                for feature in row["features"]
            )
            suffix = f"  {parts}" if row is chosen else ""
            print(f"  {name}   {row['path']}  line {row['line']}{suffix}")
        # Reveal the maintainer change only after computing both suggestions.
        changed = case["upstream"]
        print("  Maintainer edits   " + ", ".join(changed))
        print("  " + case["explain"])
        print(
            "  The top file matches the maintainer edit."
            if chosen["path"] in changed
            else "  The top file misses the maintainer edit."
        )
    print("\nThese examples measure file selection. Independent tests must check the repair.")


if __name__ == "__main__":
    replay()
