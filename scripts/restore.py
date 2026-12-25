"""Reconstruct the public Git cases from pinned commits, including independent test files."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from encore_harness.engine.core import ROOT, load, save
from encore_harness.engine.grading import check, qualify, success
from encore_harness.engine.tasks import DATA, materialize_git


def qualify_control(d):
    proof = qualify(d.name)
    target = d / "eligibility.json"
    if target.exists():
        return load(target)
    if not proof["ok"]:
        result = {"ok": False, "reason": "not reproducible"}
    elif proof["control"]:
        old = check(d.name, load(d / "reference.json"), True)
        compatible = success(old) and old["cases"] == proof["control"]["cases"]
        result = dict(
            ok=compatible,
            reason="ok" if compatible else "reference fails legacy control",
            legacy=old,
        )
    else:
        result = dict(ok=True, reason="upstream overlay")
    save(target, result)
    print(d.name, result["ok"], flush=True)
    return result


def restore(row, cache, fetch=False):
    repo = row["repo"]
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise ValueError("Invalid public repository")
    path = cache / repo.replace("/", "__")
    if fetch and not path.exists():
        subprocess.run(
            [
                "git",
                "clone",
                "--bare",
                "--filter=blob:none",
                "https://github.com/" + repo + ".git",
                str(path),
            ],
            check=True,
        )
    if not path.is_dir():
        raise FileNotFoundError(f"Missing {path}. Supply --fetch for public GitHub access.")
    for k in ("base", "commit"):
        rev = row[k]
        if not re.fullmatch("[0-9a-f]{40}", rev):
            raise ValueError("Invalid revision")
        if (
            fetch
            and subprocess.run(
                ["git", "-C", str(path), "cat-file", "-e", rev], check=False
            ).returncode
        ):
            subprocess.run(
                ["git", "-C", str(path), "fetch", "--no-tags", "origin", rev], check=True
            )
    dest = DATA / "tasks" / row["id"]
    if not (dest / "task.json").exists():
        materialize_git(row, cache)
    if load(dest / "task.json")["tree"] != row["tree"]:
        raise ValueError("Snapshot hash mismatch")
    return dest


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--fetch", action="store_true")
    p.add_argument("--qualify", action="store_true")
    p.add_argument("--id")
    p.add_argument(
        "--cache", type=Path, default=Path(os.environ.get("PUBLIC_REPOS", ROOT / "repos"))
    )
    args = p.parse_args()
    rows = load(Path(__file__).with_name("development.json"))
    if args.id:
        rows = [r for r in rows if r["id"] == args.id]
    if not rows:
        raise ValueError("Not a Git-history case")
    args.cache.mkdir(parents=True, exist_ok=True)
    folders = [restore(r, args.cache, args.fetch) for r in rows]
    print(f"Restored {len(rows)} public tasks.")
    if args.qualify:
        with ThreadPoolExecutor(2) as pool:
            print(
                "Compatible with references",
                sum(x["ok"] for x in pool.map(qualify_control, folders)),
            )


if __name__ == "__main__":
    main()
