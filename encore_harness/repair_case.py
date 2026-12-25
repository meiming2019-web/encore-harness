"""Recalculate an archived repair's navigation and context choices without model access."""

from __future__ import annotations

import json
from importlib.resources import files

from encore_harness.engine.core import sha

from . import context_replay, memory_replay

RESULTS = "6dc475593ddd378c35adf8615b63b9173ea36e2d4fbe6896310844c5ab2e86a6"


def recompute():
    """Fresh local decisions and historical outcomes have distinct response fields."""
    raw = files("encore_harness").joinpath("ui", "xml-results.json").read_bytes()
    if sha(raw) != RESULTS:
        raise ValueError("Changed repair results")
    recorded = json.loads(raw)
    history = memory_replay.recompute()
    requests = context_replay.recompute()
    _, static, learned = recorded["runs"]
    if (
        history[0]["xml"] != f"xmltodict.py:{static['first_line']}"
        or history[-1]["xml"] != f"xmltodict.py:{learned['first_line']}"
        or len(requests) != learned["calls"]
        or any(sum(r[k] for r in requests) != learned[k] for k in ("input", "cached"))
        or sum(r["flat"] - r["input"] for r in requests) != 4 * learned["output"]
    ):
        raise ValueError("Decisions and recorded results belong to different runs")
    before = sum(r["raw_bytes"] for r in requests)
    sent = sum(r["sent_bytes"] for r in requests)
    references = sum(
        (r["before_bytes"] if r["decision"] == "append" else r["candidate_bytes"]) - r["sent_bytes"]
        for r in requests
    )
    return dict(
        schema=1,
        history=history,
        requests=requests,
        sizes=dict(
            raw=before, sent=sent, references=references, folding=before - sent - references
        ),
        recorded=recorded,
    )
