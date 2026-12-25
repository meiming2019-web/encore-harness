"""Reprice the XML repair's archived context projections without raw model messages.

The numeric fixture was checked against each request in the historical run. Its
raw_bytes are the serialized chat messages after normal tool output limits, but
before history folding and line references. They describe the same observed
trajectory, not a second agent run. Byte differences do not predict model fees.
"""

from __future__ import annotations

import json
from importlib.resources import files

from encore_harness.engine.core import digest

from .context import Context

MEASUREMENTS = "817db49abbca8c71804bf3e896f3cda09dbd062ce9d7d73e384520aa4f6a5f01"
DECISIONS = "605d26ab0112736d08411bc5b5181bd13cebece2bcb877b155787d2329e40f53"
# Frozen limits used by the original worker, regardless of the current UI budget.
CALLS, CEILING = 26, 400_000


def recompute():
    """Recompute each economic choice before observing that request's token receipt."""
    records = json.loads(files("encore_harness").joinpath("ui", "xml-context.json").read_bytes())
    if digest(records) != MEASUREMENTS:
        raise ValueError("Context measurements changed")
    ctx = Context()
    decisions, rows = [], []
    for call, record in enumerate(records, 1):
        quote = ctx.quote(
            record["before_bytes"],
            record["candidate_bytes"],
            record["prefix_bytes"],
            "economic",
            CALLS - call + 1,
            CEILING,
        )
        decisions.append(
            dict(adapt="context", **quote, pinned=record["pinned"], folded=record["folded"])
        )
        rows.append(dict(call=call, **quote, **record))
        ctx.preserved = quote["decision"] == "append"
        # StreamProvider measures the actual JSON size after applying references.
        # Their unescaped text lengths cannot be subtracted from JSON byte counts.
        ctx.last_size = record["sent_bytes"]
        ctx.observe(record)
    if digest(decisions) != DECISIONS:
        raise ValueError("Recomputed context decisions differ from the archived run")
    return rows
