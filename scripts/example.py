"""Display checked, recorded examples without executing any command."""

import argparse
from pathlib import Path

from encore_harness.engine.core import load, sha

TRACES = Path(__file__).resolve().parents[1] / "examples/traces.json"
CHECKSUM = "4f37ea6fcae4a57fe6a7ac5aea7080732125189086e4069639fec1b6bdd83ad8"
CASES = ("fix", "feature", "miss")


def show(tag):
    if sha(TRACES.read_bytes()) != CHECKSUM:
        raise ValueError("Trace file changed")
    row = load(TRACES)[tag]
    print(row["repo"], row["id"], row["title"])
    for arm, label in [("B", "Fixed policy"), ("C", "Learned policy")]:
        record = row["attempts"][arm]
        print(
            f"\n{arm} {label}   {record['calls']} model calls   "
            f"{record['input']:,} input tokens   CNY {record['units'] / 1e8:.5f}"
        )
        for e in record["events"]:
            print(
                f"{e['index']:2d}  exit={e['exit']:3d}   "
                f"{e['command']}{'...' if e['truncated'] else ''}"
            )
        print("Changed files", record["changes"])
        for line in record["delta"]:
            print("   " + line)
        print(
            "Stop reason",
            record["stop"],
            "Independent grade",
            record["grade"],
            record["target"],
            "Regression tests",
            record["regression"],
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser(
        description=(
            "View recorded traces offline without executing commands. "
            "Long commands are truncated and diffs show up to 12 lines."
        )
    )
    p.add_argument("case", choices=CASES, default="fix", nargs="?")
    a = p.parse_args()
    show(a.case)
