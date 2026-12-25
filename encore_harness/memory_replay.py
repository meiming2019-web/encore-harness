"""Re-rank recorded source candidates with each prefix of the development votes.

The evidence contains no code, conversations or test answers. Training gates and
candidate extraction happened at recording time. This recomputes only the live
weight and ordering functions, in a new in-memory dictionary for every replay.
"""

import json
from collections import Counter
from importlib.resources import files

from encore_harness.engine.core import digest, sha

from . import navigation

CHECKSUM = "edefc762d11ad36e3620d280131058fe9597050d6dfd8c49a336fff4b91bbf4f"


def _recording():
    raw = files("encore_harness").joinpath("ui", "xml-memory.json").read_bytes()
    if sha(raw) != CHECKSUM:
        raise ValueError("The navigation recording changed")
    return json.loads(raw)


def development_votes():
    """Expose only development votes. The live navigator must find its own candidates."""
    return {
        digest(["development-v1", i]): vote
        for i, vote in enumerate(_recording()["development"], 1)
        if isinstance(vote, dict)
    }


def recompute():
    """Return the no-memory baseline and 22 successive states, without writing history."""
    data = _recording()
    memory, counts, steps = {}, Counter(), []
    # Task ordinals replace the original identifiers. Each task can vote only once.
    for tasks, event in enumerate([None, *data["development"]]):
        if isinstance(event, dict):
            memory[tasks] = event
        elif event is not None:
            counts[event] += 1
        rules = navigation.weights(memory)
        first = {
            name: navigation.order(candidates, rules)[0]
            for name, candidates in data["candidates"].items()
        }
        steps.append(
            dict(
                tasks=tasks,
                votes=len(memory),
                unverified=counts["unverified"],
                uninformative=counts["uninformative"],
                weights=rules,
                xml_features=first["xml"]["features"],
                **{k: f"{v['path']}:{v['line']}" for k, v in first.items()},
            )
        )
    return steps
