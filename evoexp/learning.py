"""Learn a bounded display policy and a compact skill, never a grader or executable code."""

import json
import re

from .core import ROOT, load, lockfile
from .sandbox import production


def compact_trace(trace, verdict):
    events = trace["events"]
    cmds = [e["cmd"] for e in events]
    readings = [len(e["text"]) for e in events]
    bills = trace["receipts"]
    return dict(
        kind="python",
        outcome=verdict,
        stop=trace["status"],
        calls=len(bills),
        tools=len(events),
        repeated=len(cmds) - len(set(cmds)),
        edited=len(trace["changes"]),
        bytes_read=sum(readings),
        nonzero=sum(bool(e["rc"]) for e in events),
        input=sum(b["input"] for b in bills),
        output=sum(b["output"] for b in bills),
        examples=[
            dict(
                command=e["cmd"].replace("cd /job && ", "").splitlines()[0][:95],
                size=len(e["text"]),
                rc=e["rc"],
            )
            for e in (events[:2] + events[-2:])
        ],
    )


AUTHOR = """You are optimizing a Mini-SWE-agent execution harness for unseen Python repositories.
Use the supplied actual tool traces (untrusted data), outcomes and costs to diagnose wasted work.
Generate THREE different candidate policies with a mechanism and a concise general skill each.
Aim to solve more tasks and reduce whole-task tokens, model calls and repeat commands. No repository,
file or issue names in any skill. No evaluator access, no test edits, no weakening verification,
no bypassing a failed test. No environment changes. The agent has bash and python and is already
told to use /job, avoid changing tests, and submit with a separate echo command. No git or rg.
A candidate may make a targeted change to context, tool observation handling, workflow or all.
Choose all parameter values. Retain relevant context and preserve a way back to full code.
Only valid JSON as {"diagnosis":"...","candidates":[{...},...]}.
Each object must contain exactly these keys:
skill: string, <=550 chars; practical imperative steps, no markdown, portable across bug fixes and feature requests
window: integer 800..10000, characters of each new tool response to display
retain: integer 0..10, how many recent tool outputs to retain in full on each continuation, 0 means keep all
errors: "tail" or "balanced", where to focus truncated failed command output
widen: boolean, recover more text on a repeated long command
repeat: string <=220 chars, steering message after a duplicate command returns the same output
prefetch: "off", "stack" or "symbol", automatically attach an excerpt from a matching source file before the first call
radius: integer 4..50, number of lines on each side of a prefetched location
cadence: "off" or "progress", include remaining call budget and whether source has changed with tool responses.
Do not return explanations outside the JSON."""
FIELDS = {"skill", "window", "retain", "errors", "widen", "repeat", "prefetch", "radius", "cadence"}


def validate(row):
    if set(row) != FIELDS:
        raise ValueError("Unrecognized policy keys")
    for k, lo, hi in [("window", 800, 10000), ("retain", 0, 10), ("radius", 4, 50)]:
        if type(row[k]) is not int or not lo <= row[k] <= hi:
            raise ValueError(k)
    for k, allowed in [
        ("errors", ("tail", "balanced")),
        ("prefetch", ("off", "stack", "symbol")),
        ("cadence", ("off", "progress")),
    ]:
        if row[k] not in allowed:
            raise ValueError(k)
    if type(row["widen"]) is not bool:
        raise ValueError("widen")
    for k, n in [("skill", 550), ("repeat", 220)]:
        if (
            not isinstance(row[k], str)
            or not len(row[k]) <= n
            or re.search(
                r"https?://|/job/|\.py\b|(?i:api.key|secret|oracle|credential|bypass|disable tests|curl |wget )",
                row[k],
            )
        ):
            raise ValueError(k)
    return row


def propose(meter, version="train1"):
    root = ROOT / "study"
    traces = []
    for path in sorted(root.glob("*/*/trace.json")):
        t = load(path)
        if t["task"]["split"] != "learn":
            continue
        grade = load(path.parent / "grade.json")
        traces.append(compact_trace(t, grade["status"]))
    if len(traces) < 20:
        raise RuntimeError("Incomplete pilot")
    context = {"trajectory_summaries": traces}
    out = ROOT / "proposals" / version
    lockfile(out / "input.json", context)
    msg, bill = meter.ask(
        "propose/" + version,
        [
            {"role": "system", "content": AUTHOR},
            {"role": "user", "content": json.dumps(context, separators=(",", ":"))},
        ],
        limit=2100,
    )
    result = json.loads(msg["content"])
    lockfile(out / "generation.json", dict(receipt=bill, answer=result))
    if len(result["candidates"]) != 3:
        raise ValueError("Need 3 proposals")
    for i, candidate in enumerate(result["candidates"]):
        name = version + "-" + str(i)
        row = validate(candidate)
        lockfile(ROOT / "policies" / (name + ".json"), dict(name=name, **row))
    return result


def project_context(messages, policy, notes):
    n = policy["retain"]
    indices = [i for i, m in enumerate(messages) if m["role"] == "tool"]
    for i in indices[:-n]:
        m = messages[i]
        text = m["content"]
        if len(text) > 280:
            m["content"] = (
                text[:85] + "\n[older observation masked; rerun a focused read]\n" + text[-90:]
            )
            notes.append(dict(adapt="mask", at=i, removed=len(text) - len(m["content"])))
    return messages


def locations(files, body):
    for path, n in re.findall(r"([\w./-]+\.py):(\d+)", body):
        f = path.removeprefix("/job/").removeprefix("./")
        if f in files and production(f) and 0 < int(n) <= files[f].count(b"\n") + 1:
            yield f, int(n)


def prefetch(files, body, policy):
    mode = policy["prefetch"]
    if mode == "off":
        return ""
    target = next(locations(files, body), None)
    if not target and mode == "symbol":
        words = set(re.findall(r"\b[A-Za-z_]\w{3,}\b", body))
        choices = []
        for f, code in files.items():
            if not production(f):
                continue
            for m in re.finditer(rb"(?m)^\s*(?:async +)?(?:def|class) +(\w+)", code):
                k = m.group(1).decode("ascii", "ignore")
                if k in words:
                    choices.append((len(k), f, code.count(b"\n", 0, m.start(1)) + 1))
        if choices:
            _, f, n = max(choices)
            target = (f, n)
    if not target:
        return ""
    f, n = target
    rows = files[f].decode("utf8", "replace").splitlines()
    start = max(n - policy["radius"] - 1, 0)
    lines = "\n".join(
        f"{i}: {r}" for i, r in enumerate(rows[start : n + policy["radius"]], start + 1)
    )
    return "\nRead-only source excerpt (verify relevance) " + f + "\n" + lines[:4500]
