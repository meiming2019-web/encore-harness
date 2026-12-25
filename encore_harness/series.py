"""Three distinct public fixes on one immutable checkout with shared harness history."""

from dataclasses import dataclass
from pathlib import Path

from encore_harness.engine.core import digest, load

from . import navigation, policy

CAP_PER_TASK = 0.06


@dataclass(frozen=True)
class Case:
    title: str
    test: str
    issue: str

    @property
    def task(self):
        return f"{self.issue} Run {self.test} before and after the fix. Keep the tests unchanged."


CASES = (
    Case(
        "Fix free delivery",
        "tests/test_delivery.py",
        "The store charges shipping on a $50 order. Free delivery should start at $50, "
        "with a $5 charge below it. Preserve the shared shipping_fee() API for other stores.",
    ),
    Case(
        "Fix loyalty points",
        "tests/test_rewards.py",
        "Our loyalty plan should award one point per $10 spent, rounding down. "
        "Preserve the shared earn_points() API for other plans.",
    ),
    Case(
        "Fix cancellation refunds",
        "tests/test_refunds.py",
        "The shop should deduct a $3 cancellation fee without returning a negative amount. "
        "Preserve the shared refund_amount() API for other shops.",
    ),
)

FILES = {
    "pricing.py": b"""def shipping_fee(total, threshold):
    return 0 if total >= threshold else 5


def earn_points(total, dollars_per_point):
    return total // dollars_per_point


def refund_amount(total, fee):
    return max(0, total - fee)
""",
    "delivery.py": b"""from pricing import shipping_fee


def delivery(total):
    return shipping_fee(total, threshold=51)
""",
    "rewards.py": b"""from pricing import earn_points


def rewards(total):
    return earn_points(total, dollars_per_point=5)
""",
    "refunds.py": b"""from pricing import refund_amount


def refund(total):
    return refund_amount(total, fee=4)
""",
    CASES[0].test: b"""from delivery import delivery
from pricing import shipping_fee


def test_bug():
    assert [delivery(x) for x in (49, 50, 51)] == [5, 0, 0]


def test_control():
    assert shipping_fee(50, threshold=75) == 5
    assert shipping_fee(75, threshold=75) == 0
""",
    CASES[1].test: b"""from rewards import rewards
from pricing import earn_points


def test_bug():
    assert [rewards(x) for x in (0, 9, 10, 29)] == [0, 0, 1, 2]


def test_control():
    assert earn_points(30, dollars_per_point=5) == 6
    assert earn_points(7, dollars_per_point=3) == 2
""",
    CASES[2].test: b"""from refunds import refund
from pricing import refund_amount


def test_bug():
    assert [refund(x) for x in (0, 2, 3, 20)] == [0, 0, 0, 17]


def test_control():
    assert refund_amount(20, fee=4) == 16
    assert refund_amount(1, fee=2) == 0
""",
}


def _weights(memory):
    return {k: r["weight"] for k, r in navigation.weights(memory).items() if r["weight"]}


def evidence(case, result):
    """Report only observable changes linked to the committed state and first receipt."""
    folder = Path(result["audit"]).parent
    audit = load(folder / "decision.json")
    trace = load(folder / "main" / "trace.json")
    if trace["task"]["task"] != case.task or audit["primary"] != digest(trace):
        raise ValueError("Mismatched trace")
    rules = trace["navigation"]["weights"]
    before = {k: v["weight"] for k, v in rules.items() if v["weight"]}
    rows = navigation.candidates(FILES, case.task)
    first = navigation.order(rows, rules)[0]
    action = trace["navigation"]["actions"][0]
    if action["path"] != first["path"] or action["line"] != first["line"]:
        raise ValueError("Unexpected initial candidate")
    delivered = False
    if trace["receipts"]:
        bill = trace["receipts"][0]
        key = bill["key"]
        receipt = load(folder / "private" / "receipts" / key[:2] / (key + ".json"))
        marker = f"[Harness] Candidate {first['path']}:{first['line']} ("
        delivered = (
            receipt["scope"] == trace["scope"]
            and digest([receipt["scope"], receipt["body"]]) == key
            and digest(receipt["reply"]) == bill["reply"]
            and any(
                marker in str(m.get("content", "")) and first["text"] in str(m.get("content", ""))
                for m in receipt["body"]["messages"]
                if m["role"] == "user"
            )
        )
    after = before
    if audit.get("learning_committed"):
        snapshot = load(folder / "state-after.json")
        if snapshot["chain"] != digest(audit):
            raise ValueError("Inconsistent history")
        bucket = "repository/" + policy.identity(trace["policy"])
        memory = snapshot.get("navigation", {}).get(bucket, {})
        after = _weights(memory)
    return dict(
        base=rows[0]["path"],
        selected=first["path"],
        delivered=delivered,
        before=before,
        after=after,
        prior=result["history"],
        version=policy.identity(trace["policy"])[:10],
        decision=audit["decision"],
        proposal=audit.get("learning", {}).get("proposal", {}).get("event", ""),
        feedback=audit.get("navigation", {}).get("outcome", "none"),
    )
