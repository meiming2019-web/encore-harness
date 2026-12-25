"""Use past provider receipts to price an edit to the cached conversation prefix."""

from __future__ import annotations

from encore_harness.engine.core import digest, encode

# Same units as encore_harness.engine.core.usage, hundredths of a micro-yuan per token.
MISS = 100
HIT = 2


class Context:
    """Keep a permanent projection per task. Never overwrite Mini's raw history."""

    def __init__(self):
        self.folded = {}
        self.last_size = 0
        self.last_input = 0
        self.reused = self.possible = 0
        self.consumed = 0
        self.preserved = True

    def observe(self, bill):
        # A growing prompt will always have new tokens. Use the overlap with the
        # preceding request as the denominator, not total length of the new one.
        overlap = min(bill["input"], self.last_input)
        if self.preserved:
            self.possible += overlap
            self.reused += min(bill["cached"], overlap)
        self.last_input = bill["input"]
        self.consumed += bill["flat"]

    def quote(self, size, candidate_size, prefix, mode, calls_left, ceiling):
        """Price one projection using only byte lengths and earlier metered requests.

        A zero prefix denotes no eligible edit. An actual encoded prefix always
        includes at least the system message. This calculation has no side effects.
        """
        price = self.reused / self.possible if self.possible else 1.0
        removed = charge = benefit = 0
        action = "append"
        if prefix:
            density = self.last_input / self.last_size if self.last_size else 1
            predicted = round(size * density)
            # The account meter rejects HTTP bodies larger than 220,000 bytes.
            pressure = size + 2048 >= 220000 or self.consumed + predicted >= ceiling
            removed = max(0, round((size - candidate_size) * density))
            # Rewriting a prefix makes even unchanged suffixes miss once.
            lost = max(0, self.last_input - round(prefix * density) - removed)
            charge = round(lost * price * (MISS - HIT))
            horizon = max(1, min(calls_left, (ceiling - self.consumed) // max(1, predicted)))
            benefit = round(removed * horizon * (MISS - price * (MISS - HIT)))
            if pressure or mode == "compact" or (mode == "economic" and benefit > charge):
                action = "pressure" if pressure else "compact"
        return dict(
            decision=action,
            overlap_hit=round(price, 5),
            candidate_tokens=removed,
            refill_units=charge,
            saving_units=benefit,
        )

    def project(self, messages, policy, calls_left, ceiling):
        from encore_harness.engine.workflow import as_json_chat

        view = [dict(m) for m in messages]
        tools = [i for i, m in enumerate(view) if m["role"] == "tool"]
        for i, (stamp, short) in self.folded.items():
            if i >= len(view) or digest(view[i]) != stamp:
                raise ValueError("History changed inside a run")
            view[i]["content"] = short
        # Preserve the original request, last error, current working set and
        # all action identities. Only older tool observations can be compacted.
        pinned = set(tools[-policy["retain"] :])
        error = next(
            (i for i in reversed(tools) if not view[i]["content"].startswith("exit 0\n")), None
        )
        if error is not None:
            pinned.add(error)
        size = len(encode(as_json_chat(view)).encode())
        changes = {}
        for i in tools:
            if i in pinned or i in self.folded:
                continue
            full = view[i]["content"]
            short = (
                full[:100]
                + "\n[older output elided; re-read a narrow range if needed]\n"
                + full[-130:]
            )
            if len(short.encode()) < len(full.encode()):
                changes[i] = short
        compact_size, prefix = size, 0
        if changes:
            candidate = [
                dict(m, content=changes[i]) if i in changes else m for i, m in enumerate(view)
            ]
            compact_size = len(encode(as_json_chat(candidate)).encode())
            prefix = len(encode(as_json_chat(view[: min(changes)])).encode())
        quote = self.quote(size, compact_size, prefix, policy["context"], calls_left, ceiling)
        self.preserved = quote["decision"] == "append"
        if changes and not self.preserved:
            for i, short in changes.items():
                self.folded[i] = (digest(view[i]), short)
            view = candidate
            size = compact_size
        self.last_size = size
        return view, dict(
            adapt="context",
            **quote,
            folded=len(self.folded),
            pinned=len(pinned),
        )
