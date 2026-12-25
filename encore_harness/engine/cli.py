"""Solve one public repository request. Never modify a user's working tree."""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import subprocess
import uuid
from contextlib import contextmanager
from importlib.resources import files
from pathlib import Path

from .core import ROOT, Meter, digest, load, save, sha
from .online import decide, public_tests, visible
from .sandbox import pack
from .tasks import from_git


def release():
    return json.loads(
        files("encore_harness.engine").joinpath("release.json").read_text(encoding="utf8")
    )


def committed(repo):
    head = subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", "--verify", "HEAD^{commit}"], text=True
    ).strip()
    tree = from_git(repo, head)
    if not any(n.endswith(".py") for n in tree):
        raise ValueError("The checked-in tree must contain Python files.")
    return head, tree


@contextmanager
def memory(root):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = root / "history.json"
    with (root / "history.lock").open("a") as fp:
        fcntl.flock(fp, fcntl.LOCK_EX)
        records = load(target) if target.exists() else []
        yield records
        save(target, records)


def choose(setting, release_info, history, bucket):
    if setting == "adaptive":
        return decide(["C", "B"], history, bucket, release_info["prior_fee"])
    return dict(arm={"learned": "C", "fixed": "B", "native": "A"}[setting], bucket=bucket)


def main(argv=None):
    p = argparse.ArgumentParser(
        description="Work on a committed public Python repository in an isolated copy. Dry run unless --live."
    )
    p.add_argument("--repo", type=Path, default=Path.cwd())
    p.add_argument("--task", required=True)
    p.add_argument(
        "--policy", choices=["learned", "adaptive", "fixed", "native"], default="learned"
    )
    p.add_argument(
        "--live",
        action="store_true",
        help="I authorize sending this task and repository excerpts to DeepSeek.",
    )
    p.add_argument(
        "--cap", type=float, default=0.5, help="Hard reservation in CNY for this invocation."
    )
    opts = p.parse_args(argv)
    if not opts.task.strip() or not 0 < opts.cap <= 100:
        p.error("Supply a task and a positive, bounded cap.")
    head, tree = committed(opts.repo)
    info = release()
    packed = pack(tree)
    key = digest([head, sha(packed), opts.task])
    bucket = "visible" if public_tests(opts.task, tree) else "unspecified"
    if not opts.live:
        print(
            json.dumps(
                dict(
                    status="preview",
                    commit=head,
                    task_id=key,
                    files=len(tree),
                    policy=opts.policy,
                    paid_requests=0,
                )
            )
        )
        return
    if not os.environ.get("DEEPSEEK_API_KEY"):
        p.error("Set DEEPSEEK_API_KEY locally to use --live.")
    from .agent import NATIVE, run_task
    from .workflow import BASE

    run_id = uuid.uuid4().hex
    root = ROOT / "cli"
    out = root / "jobs" / run_id
    out.mkdir(parents=True, mode=0o700)
    state = root / "state" / info["seal"]
    with memory(state) as prior:
        decision = choose(opts.policy, info, prior, bucket)
    save(out / "decision.json", decision)
    policy = {"A": NATIVE, "B": BASE, "C": info["policy"]}[decision["arm"]]
    meta = dict(id=key, base=head, tree=sha(packed), task=opts.task, source="local")
    t = run_task(meta, packed, policy, Meter(opts.cap, True, root=out), "cli/" + run_id, out)
    if opts.policy == "adaptive":
        feedback = visible(t, packed)
        # No issues, filenames, code or secrets in memory.
        record = {k: feedback[k] for k in ("signal", "fee", "bucket", "reason")}
        with memory(state) as history:
            history.append(dict(arm=decision["arm"], **record))
    print(
        json.dumps(
            dict(
                status=t["status"],
                review_required=True,
                accepted_by_independent_tests=None,
                policy=policy["name"],
                calls=len(t["receipts"]),
                cny_common=sum(b["units"] for b in t["receipts"]) / 1e8,
                output=str((out / "result.diff").resolve()),
                files=sorted(t["changes"]),
            ),
            ensure_ascii=False,
            indent=2,
        )
    )
    if not t["changes"] or t["status"] != "Submitted":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
