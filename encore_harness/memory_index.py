"""Read-only, bounded history of the local unified coding worker.

The decision chain links events, not entire snapshots. Check the transition data we
publish and compare the final snapshot with the active state. No worker, Git, model,
or verifier is invoked. Missing observations stay unknown.
"""

from __future__ import annotations

import json
import os
import re
from importlib.resources import files
from pathlib import Path

from encore_harness.engine.core import MODEL, digest, sha

from . import (
    applicability,
    choice,
    control,
    demo,
    evidence,
    global_memory,
    memory_replay,
    navigation,
    navigation_layout,
    navigation_utility,
    run_insights,
    series,
    unified,
    xml_example,
)
from .github_source import canonical_url
from .policy import identity, seed

MAX_STREAMS = 64
MAX_JOBS = 256
MAX_BYTES = 64 * 1024 * 1024
INVALID = (
    OSError,
    ValueError,
    RuntimeError,
    KeyError,
    TypeError,
    AttributeError,
    IndexError,
    OverflowError,
)
CASES = {applicability.fingerprint(c.task): i for i, c in enumerate(series.CASES, 1)}
DECISIONS = frozenset(
    "observe duplicate manual_review propose interrupted abstain wait confirmed probation "
    "validate rollback regression more_expensive cache_sensitive keep stop review accumulate "
    "defer candidate invalid reuse promote suspended no_target no_red_test undelivered "
    "different_action no_eligible_action duplicate_program".split()
)


class _Scan:
    def __init__(self):
        self.remaining = MAX_BYTES
        self.jobs = MAX_JOBS
        self.skipped = 0
        self.truncated = False
        self.observations = []
        self.broken = False

    def folders(self, path, width, limit):
        if path.absolute() != path.resolve(strict=True):
            raise ValueError("Linked directory")
        with os.scandir(path) as entries:
            for i, entry in enumerate(entries):
                if i >= limit:
                    self.truncated = True
                    break
                if re.fullmatch(rf"[0-9a-f]{{{width}}}", entry.name):
                    if entry.is_dir(follow_symlinks=False):
                        yield Path(entry.path)
                    else:
                        self.skipped += 1
                        self.broken = True

    def read(self, path, limit=4_000_000):
        # The demo reader also rejects linked parents, devices, and named pipes.
        if self.remaining < limit and path.lstat().st_size > self.remaining:
            self.truncated = True
            raise ValueError("Scan budget exceeded")
        raw = demo._read(path, min(limit, self.remaining))
        self.remaining -= len(raw)
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ValueError("Invalid record")
        return result


def _source(stream, meta):
    """Match the actual stream key. Typing an example URL never grants seed votes."""
    if meta["source"] == "local":
        return "local", None, {}
    url = canonical_url(meta["source"])
    repo = url.removeprefix("https://github.com/").lower()
    origin = ["github", url.lower()]
    bundled = ["bundled", origin, meta["base"]]
    prefix = [
        "repository-text-v1" if meta.get("workspace") else unified.PROTOCOL_ID,
        MODEL,
        identity(seed()),
        evidence.PROTOCOL,
        applicability.PROTOCOL,
        navigation.PROTOCOL,
    ]
    if stream == digest([*prefix, origin]):
        return "connected", repo, {}
    if stream == digest([*prefix, bundled]):
        return "demo", repo, {}
    if (
        repo == "martinblech/xmltodict"
        and meta["base"] == xml_example.BASE
        and meta["task"] in xml_example.TASKS.values()
    ):
        votes = memory_replay.development_votes()
        key = [*bundled, digest(votes), applicability.fingerprint(meta["task"])]
        if stream == digest([*prefix, key]):
            return "xml", repo, votes
    raise ValueError("Unrecognized source")


def _enum(value, choices):
    return value if isinstance(value, str) and value in choices else None


def _amount(value):
    return value if type(value) is int and 0 <= value < 2**53 else None


def _job(scan, path):
    event = scan.read(path / "decision.json", 1_000_000)
    trace = scan.read(path / "main" / "trace.json")
    meta = trace["task"]
    started = trace["started"]
    if (
        type(started) not in (int, float)
        or not 0 < started < 2**32
        or digest(trace) != event["primary"]
        or trace["status"] != event["status"]
        or digest(trace["changes"]) != event["main_patch"]
        or identity(trace["policy"]) != event["version"]
        or applicability.fingerprint(meta["task"]) != event["task"]
        or meta["id"] != digest([meta["base"], meta["task"]])
        or type(event.get("learning_committed", False)) is not bool
    ):
        raise ValueError("Mismatched worker trace")
    if "shadow" in event:
        shadow = scan.read(path / "shadow" / "trace.json")
        if (
            digest(shadow) != event["shadow"]["trace"]
            or shadow["task"] != meta
            or shadow["status"] != event["shadow"]["status"]
        ):
            raise ValueError("Mismatched comparison")
    origin = _source(path.parents[1].name, meta)
    if "global_ranking" in event:
        global_memory.check(event["global_ranking"], event, *origin[:2], trace)
    memory = run_insights._memory(trace.get("navigation", {}).get("initial")) or {}
    return started, path, origin, event, memory, control.identify(meta), meta["base"]


def _summary(path, event, started, memory, before, after):
    nav = event.get("navigation", {})
    learning = event.get("learning", {})
    proposal = learning.get("proposal", {})
    accepted = event.get("acceptance", {}).get("passed")
    committed = event.get("learning_committed") is True
    used = learning.get("used")
    return dict(
        **run_insights.public_utility(event.get("navigation_utility")),
        id=path.name[:12],
        task=event["task"][:12],
        case=CASES.get(event["task"]),
        time=started,
        status=_enum(
            event["status"],
            {
                "Submitted",
                "Budget",
                "PaymentRequired",
                "LimitsExceeded",
                "StalledBeforeEdit",
                "Error",
            },
        ),
        branch=_enum(
            event["branch"],
            {"observe", "policy", "experience", "recovery", "workspace", "stop", "navigation"},
        ),
        schedule=_enum(
            event.get("schedule", {}).get("reason"),
            {
                "no_test_target",
                "no_cues",
                "no_headroom",
                "trigger_observed",
                "funded_history",
                "review_existing_policy",
                "check_policy",
                "check_ranking",
                "qualified_ranking",
            },
        ),
        decision=_enum(event["decision"], DECISIONS),
        committed=committed,
        accepted=accepted if type(accepted) is bool else None,
        used=used if type(used) is bool else None,
        feedback=_enum(
            nav.get("outcome"), {"recorded", "unverified", "uninformative", "duplicate"}
        ),
        signal=_enum(
            nav.get("verification"),
            {
                "no_stable_failure",
                "reproduced_and_fixed",
                "still_failing",
                "unstable",
                "unknown",
                "unavailable",
                "unfinished",
                "unverified",
                "duplicate",
            },
        ),
        first_changed=memory.get("first_changed"),
        same_file=memory.get("same_file"),
        static_line=_amount(memory.get("static_line")),
        first_line=_amount(memory.get("first_line")),
        eligible_votes=memory.get("eligible_votes"),
        policy=event["version"][:12],
        next_policy=run_insights._version(learning.get("next_version"), 64) if committed else None,
        policy_reason=run_insights._reason(event.get("routing", {}).get("reason")),
        trial=run_insights._reason(learning.get("comparison_after", {}).get("status")),
        compared=bool(run_insights._version(event.get("shadow", {}).get("trace"), 64)),
        proposal=_enum(proposal.get("event"), {"propose", "invalid", "unavailable", "defer"}),
        candidate=None,
        credit=_amount(proposal.get("credit")),
        forecast=_amount(proposal.get("forecast")),
        before=before,
        after=after,
    )


def _counts(state, preloaded):
    counts = run_insights._counts(state)
    episodes = state.get("library", {}).get("episodes", [])
    return dict(**counts, episodes=len(episodes), learned=counts["navigation"] - preloaded)


def _validate(before, after, event, library_key):
    control.checked(after)
    applicability.validate(after)
    library = choice.validate(after["library"])
    key = event["task"]
    if after["chain"] != digest(event) or key in before["seen"]:
        raise ValueError("Invalid commit")
    recovery = event["branch"] == "recovery"
    if after["seen"] != before["seen"] + ([] if recovery else [key]):
        raise ValueError("Unexpected task history")
    seen = before.get("library", {}).get("seen", [])
    if event["branch"] not in {"workspace", "recovery"} and library_key not in seen:
        seen = [*seen, library_key]
    episodes = [row["key"] for row in library["episodes"]]
    if library["seen"] != seen or (episodes and episodes != seen[-len(episodes) :]):
        raise ValueError("Unexpected episode history")

    # A proposal is only durable when the new child appears in this exact commit.
    versions = [identity(t["child"]) for t in before.get("trials", [])]
    proposal = event.get("learning", {}).get("proposal", {})
    if proposal.get("event") == "propose":
        trial = after["trials"][-1]
        if (
            trial["source_task"] != key
            or trial["parent"] != event["version"]
            or trial["edits"] != proposal["edits"]
        ):
            raise ValueError("Unexpected policy origin")
        versions.append(proposal["version"])
    if versions != [identity(t["child"]) for t in after.get("trials", [])]:
        raise ValueError("Unexpected policy changes")

    utility = before.get("navigation_utility", {})
    if receipt := event.get("navigation_observation"):
        scope = receipt["key"]
        history = utility.get(scope, {})
        if key in history:
            raise ValueError("Duplicate ranking comparison")
        entries = {**history, key: receipt["entry"]}
        if not navigation_utility.valid_history(entries, set(after["seen"])):
            raise ValueError("Invalid ranking evidence")
        utility = {**utility, scope: entries}
    if utility != after.get("navigation_utility", {}):
        raise ValueError("Unexpected ranking comparison")
    old = before.get("navigation", {})
    new = after.get("navigation", {})
    nav = event.get("navigation")
    bucket = "repository/" + event["version"]
    layout = before.get("navigation_layout", {})
    if edits := event.get("layout_update"):
        if not nav or nav["outcome"] != "recorded" or not navigation_layout.valid_update(edits):
            raise ValueError("Unverified layout change")
        layout = {**layout, bucket: {**layout.get(bucket, {}), **edits}}
    if layout != after.get("navigation_layout", {}):
        raise ValueError("Unexpected layout change")
    if nav and (nav["bucket"] != bucket or nav["memory"] != digest(new.get(bucket, {}))):
        raise ValueError("Invalid navigation snapshot")
    if nav and nav["outcome"] == "recorded":
        if nav["verification"] != "reproduced_and_fixed" or key in old.get(bucket, {}):
            raise ValueError("Unverified vote")
        old = {**old, bucket: {**old.get(bucket, {}), key: new[bucket][key]}}
    if old != new:
        raise ValueError("Unexpected vote change")


def _stream(scan, path):
    jobs = []
    if not (path / "jobs").exists() and not (path / "state.json").exists():
        return None
    for folder in scan.folders(path / "jobs", 32, scan.jobs):
        scan.jobs -= 1
        try:
            jobs.append(_job(scan, folder))
        except INVALID:
            scan.skipped += 1
            if (folder / "state-after.json").exists():
                scan.broken = True
    if not jobs:
        if (path / "state.json").exists():
            scan.broken = True
        return None
    jobs.sort(key=lambda item: (item[0], item[1].name))
    source, repo, votes = jobs[0][2]
    state = control.initial()
    if votes:
        state["navigation"] = {"repository/" + identity(seed()): votes}
    counts = _counts(state, len(votes))
    runs = []
    observations = []
    for started, folder, origin, event, memory, library_key, base in jobs:
        if origin != (source, repo, votes) or event["prior"] != state["chain"]:
            raise ValueError("Broken stream lineage")
        bucket = state.get("navigation", {}).get("repository/" + event["version"], {})
        if memory and memory["eligible_votes"] != len(bucket) - int(event["task"] in bucket):
            raise ValueError("Inconsistent eligible votes")
        before = counts
        if event.get("learning_committed"):
            after = scan.read(folder / "state-after.json")
            _validate(state, after, event, library_key)
            state = after
            counts = _counts(state, len(votes))
        elif event["decision"] == "duplicate" and event["task"] not in state["seen"]:
            raise ValueError("Unknown duplicate")
        row = _summary(folder, event, started, memory, before, counts)
        vote = None
        if row["committed"] and row["feedback"] == "recorded":
            bucket = event["navigation"]["bucket"]
            saved = state["navigation"][bucket][event["task"]]
            if not all(isinstance(saved[k], list) for k in ("helped", "missed")):
                raise ValueError("Invalid navigation vote")
            # Share only names from the feature vocabulary, never model or repository text.
            vote = {
                side: [k for k in global_memory.FEATURES if k in saved[side]]
                for side in ("helped", "missed")
            }
            if set(vote["helped"]) & set(vote["missed"]):
                raise ValueError("Inconsistent navigation vote")
            row["clues"] = vote
        if row["committed"] and "global_ranking" in event:
            row["transfer"] = global_memory.public(event["global_ranking"])
            observations.append((started, folder.name, event, vote, repo, base))
        if row["committed"] and row["proposal"] == "propose":
            # Only publish the constrained edits rebuilt by applicability.validate.
            # The proposer response and its free-text rationale stay private.
            trial = state["trials"][-1]
            row["candidate"] = dict(version=identity(trial["child"])[:12], edits=trial["edits"])
        runs.append(row)
    try:
        active = scan.read(path / "state.json")
    except FileNotFoundError:
        if any(r["committed"] for r in runs):
            raise
    else:
        if digest(active) != digest(state):
            raise ValueError("Snapshot does not match the active stream")
    scan.observations.extend(observations)
    return dict(
        id=path.name[:12],
        source=source,
        repo=repo,
        preloaded=len(votes),
        counts=counts,
        runs=runs,
    )


def _read(root):
    """Return only allowlisted, integrity-checked observations. Do not create a run directory."""
    scan = _Scan()
    streams = []
    try:
        for path in scan.folders(Path(root) / "unified" / "streams", 64, MAX_STREAMS):
            try:
                if stream := _stream(scan, path):
                    streams.append(stream)
            except INVALID:
                scan.skipped += 1
                scan.broken = True
    except FileNotFoundError:
        pass
    except INVALID:
        scan.skipped += 1
        scan.broken = True
    streams.sort(key=lambda stream: stream["runs"][-1]["time"], reverse=True)
    return scan, dict(schema=1, streams=streams, skipped=scan.skipped, truncated=scan.truncated)


def _catalog(scan):
    book = global_memory.Book(available=not (scan.broken or scan.truncated))
    if book.available:
        try:
            for _, _, event, vote, repo, base in sorted(scan.observations, key=lambda row: row[:2]):
                book.add(event, vote, repo, base)
        except INVALID:
            return global_memory.Book(available=False)
    return book


def catalog(root):
    """Execution never reads the bundled audit or trusts a UI-provided candidate."""
    return _catalog(_read(root)[0])


def _audits():
    raw = files("encore_harness").joinpath("ui", "transfer-eval.json").read_bytes()
    if sha(raw) != "2e1a71af9ab30737779ba83b5e04de66f29c0e65ee0941a30a6436e0b67260c6":
        raise ValueError("Global navigation audit changed")
    data = json.loads(raw)
    reports = [
        dict(
            report,
            stage="audit",
            rule="file_ranking",
            origin="historical",
            panel="primary" if report["panel"] == "localization" else "replication",
            reason="audit_only",
        )
        for report in data["reports"]
    ]
    return reports, data["gate"]


def index(root, *, include_global=False):
    scan, result = _read(root)
    if include_global:
        book = _catalog(scan)
        shared = book.summary()
        for item in shared["rules"]:
            rule = book.rules[item["rule"]]
            item["source_votes"] = [
                dict(repo=book.labels[key], net=rule.support[key])
                for key in rule.sources or rule.support
            ]
        try:
            shared["reports"], shared["study"] = _audits()
        except INVALID:
            shared["audit_unavailable"] = True
        result["global_memory"] = shared
    return result
