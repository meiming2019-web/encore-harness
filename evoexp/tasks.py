"""Materialize pre-change snapshots separately from sealed test overlays."""

import subprocess
from pathlib import Path

from .core import ROOT, load, save, sha
from .sandbox import archive, pack

DATA = ROOT / "data"


def write_task(meta, files, tests, new_tests, control=(), expected=None):
    name = meta["id"]
    dest = DATA / "tasks" / name
    dest.mkdir(parents=True, exist_ok=True)
    raw = pack(files)
    (dest / "repo.zip").write_bytes(raw)
    save(dest / "task.json", dict(meta, tree=sha(raw)))
    save(
        dest / "judge.json",
        dict(tests=tests, overlay=new_tests, control=control, expected=expected),
    )


def problem(name):
    dest = DATA / "tasks" / name
    info = load(dest / "task.json")
    packed = (dest / "repo.zip").read_bytes()
    if sha(packed) != info["tree"]:
        raise ValueError("Input changed")
    return info, packed


def from_git(repo, base):
    return archive(
        subprocess.check_output(["git", "-C", str(repo), "archive", "--format=tar", base])
    )


def materialize_git(row, git_cache):
    """Restore a public case from repository coordinates and the pre-registered symptom."""
    source = Path(git_cache) / row["repo"].replace("/", "__")
    files = from_git(source, row["base"])

    def future(name):
        return subprocess.check_output(
            ["git", "-C", str(source), "show", row["commit"] + ":" + name]
        ).decode()

    test = row["test"]
    meta = {k: v for k, v in row.items() if k not in {"test", "production", "tree"}}
    write_task(meta, files, [test], {test: future(test)}, [test])
    dest = DATA / "tasks" / row["id"]
    save(dest / "reference.json", {n: future(n) for n in row["production"]})
