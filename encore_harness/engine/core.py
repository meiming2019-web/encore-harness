"""Canonical artifacts and a receipt-checked, resumable provider adapter."""

import fcntl
import hashlib
import http.client
import json
import os
import tempfile
import threading
import time
import uuid
from pathlib import Path

ROOT = Path(os.getenv("ENCORE_HARNESS_RUN_DIR") or os.getenv("EVO_RUN_DIR", ".runs"))
MODEL = "deepseek-flash"


def encode(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def sha(x):
    return hashlib.sha256(x if isinstance(x, bytes) else x.encode()).hexdigest()


def digest(x):
    return sha(encode(x))


def read(path):
    return Path(path).read_text(encoding="utf8")


def load(path):
    return json.loads(read(path))


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", dir=path.parent, delete=False, encoding="utf8"
    ) as fp:
        fp.write(encode(value) + "\n")
    Path(fp.name).replace(path)


def lockfile(path, data):
    path = Path(path)
    if path.exists():
        if load(path) != data:
            raise ValueError(f"Immutable record changed: {path}")
        return
    save(path, data)


def usage(raw):
    u = raw["usage"]
    i, o = int(u["prompt_tokens"]), int(u["completion_tokens"])
    h = int(u["prompt_cache_hit_tokens"])
    if (
        i <= 0
        or o < 0
        or i + o != u["total_tokens"]
        or not 0 <= h <= i
        or h + u["prompt_cache_miss_tokens"] != i
    ):
        raise ValueError("Invalid token receipt")
    if raw["model"] != MODEL or not raw.get("id"):
        raise ValueError("Unexpected provider response")
    # Common tariff: 1 / 0.02 / 4 CNY per million, off-peak. Store in hundredths of a micro-yuan.
    return dict(input=i, output=o, cached=h, units=(i - h) * 100 + h * 2 + o * 400, flat=i + 4 * o)


def _latest_entries(fp):
    """A settlement replaces its reservation. Independent transactions remain separate."""
    rows = {}
    for line in fp:
        row = json.loads(line)
        rows[row["key"]] = row
    return rows.values()


def balance(meter):
    """Read one consistent snapshot in the same units as Meter.cap."""
    if not meter.ledger.exists():
        return 0, 0
    with meter.ledger.open() as fp:
        fcntl.flock(fp, fcntl.LOCK_SH)
        latest = _latest_entries(fp)
    return tuple(sum(row.get(k, 0) for row in latest) for k in ("paid", "reserved"))


def restrict(meter, extra):
    """Bound follow-up work within the original ceiling after the main worker exits."""
    paid, reserved = balance(meter)
    meter.cap = 0 if reserved else min(meter.cap, paid + max(0, extra))
    return max(0, meter.cap - paid)


class PaymentRequired(RuntimeError):
    """Provider rejected a request. Do not retry it or continue other jobs on this meter."""


class Meter:
    """Per-experiment append-only reservations. Never automatically retry an ambiguous charge."""

    def __init__(self, cap, live=False, root=ROOT):
        self.cap = int(round(cap * 100_000_000))
        self.live = live
        self.payment_blocked = threading.Event()
        self.root = root / "private"
        self.root.mkdir(exist_ok=True, parents=True, mode=0o700)
        self.ledger = self.root / "ledger.jsonl"

    def account(self, key, reserve=0, paid=None):
        with self.ledger.open("a+") as fp:
            fcntl.flock(fp, fcntl.LOCK_EX)
            fp.seek(0)
            charges = {
                e["key"]: e["reserved"] if "reserved" in e else e["paid"]
                for e in _latest_entries(fp)
            }
            if paid is None:
                if key in charges:
                    raise RuntimeError("Unreconciled receipt; check ledger before retrying")
                if sum(charges.values()) + reserve > self.cap:
                    raise RuntimeError("Spend ceiling reached")
                entry = dict(reserved=reserve)
            else:
                if paid > charges[key]:
                    raise RuntimeError("Provider exceeded reservation")
                entry = dict(paid=paid)
            fp.write(encode(dict(key=key, time=time.time(), **entry)) + "\n")
            fp.flush()
            os.fsync(fp.fileno())

    def ask(self, scope, messages, tools=None, limit=1300):
        body = dict(
            model=MODEL,
            temperature=0.2,
            thinking={"type": "disabled"},
            messages=messages,
            max_tokens=limit,
        )
        if tools:
            body["tools"] = tools
        else:
            body["response_format"] = {"type": "json_object"}
        key = digest([scope, body])
        path = self.root / "receipts" / key[:2] / (key + ".json")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.with_suffix(".lock").open("a") as guard:
            fcntl.flock(guard, fcntl.LOCK_EX)
            if not path.exists():
                if not self.live:
                    raise RuntimeError("Offline, missing receipt " + key)
                if self.payment_blocked.is_set():
                    raise PaymentRequired("Provider rejected request (402)")
                wire = encode(body).encode()
                if len(wire) > 220000:
                    raise ValueError("Request too large")
                headers = {
                    "Content-Type": "application/json",
                    "Authorization": "Bearer " + os.environ["DEEPSEEK_API_KEY"],
                }
                reserve = 2 * (len(wire) + 2048 + 4 * limit) * 100
                for attempt in range(4):
                    conn = http.client.HTTPSConnection("api.deepseek.com", timeout=120)
                    try:
                        conn.connect()
                        break
                    except (TimeoutError, OSError):
                        conn.close()
                        if attempt == 3:
                            raise
                        time.sleep(1 + attempt)
                tx = key + "-" + uuid.uuid4().hex[:10]
                self.account(tx, reserve=reserve)
                t = time.time()
                try:
                    conn.request("POST", "/chat/completions", wire, headers)
                    reply = conn.getresponse()
                    if reply.status == 402:
                        self.payment_blocked.set()
                        # Keep the outstanding reservation distinct from paid receipts.
                        raise PaymentRequired("Provider rejected request (402)")
                    if reply.status != 200:
                        raise RuntimeError(f"Provider rejected request ({reply.status})")
                    data = json.load(reply)
                    date = reply.headers["Date"]
                finally:
                    conn.close()
                save(
                    path,
                    dict(
                        body=body,
                        reply=data,
                        scope=scope,
                        elapsed=round(time.time() - t, 3),
                        date=date,
                    ),
                )
                bill = usage(data)
                # Weekday peak rate is twice the common off-peak rate.
                import datetime

                dt = datetime.datetime.fromtimestamp(t + 28800, datetime.UTC)
                peak = dt.weekday() < 5 and (9 <= dt.hour < 12 or 14 <= dt.hour < 18)
                self.account(tx, paid=bill["units"] * (2 if peak else 1))
            rec = load(path)
            if rec["body"] != body or rec["scope"] != scope:
                raise ValueError("Receipt mismatch")
            data = rec["reply"]
            bill = usage(data)
            return data["choices"][0]["message"], dict(
                key=key, reply=digest(data), seconds=rec["elapsed"], **bill
            )
