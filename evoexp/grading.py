"""Grade only the exported production delta in a new container with independent tests."""

import json
import subprocess
import threading

from .core import digest, load, save
from .sandbox import Box, pack, production, unpack
from .tasks import DATA, problem

DRIVER = r"""
import sys,os,json,contextlib,hashlib
sys.path.insert(0,"/opt/libs")
import pytest
sys.path[:0]=["/job/src","/job"]
os.environ.update(HOME="/tmp",PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
config=json.load(sys.stdin)
class Capture:
    def __init__(self):
        self.cases={}
        self.errors=[]
        self.details=[]
    def pytest_collection_modifyitems(self,items):
        for i in items:self.cases[i.nodeid]="missing"
    def pytest_collectreport(self,report):
        if report.failed:self.errors.append(str(report.longrepr)[-900:])
    def pytest_runtest_logreport(self,report):
        if report.failed:
            self.cases[report.nodeid]="failed"
            if len(self.details)<2:self.details.append(str(report.longrepr)[-850:])
        elif report.skipped:self.cases[report.nodeid]="skip"
        elif report.when=="call":self.cases[report.nodeid]="pass"
c=Capture()
args=["-c","/dev/null","--rootdir=/job","--disable-warnings","-q","--tb=short","-p","no:cacheprovider","-p","pytest_mock.plugin"]
if config.get("ext"):args+=["-p","xdist.plugin","-p","pytest_timeout"]
with open(os.devnull,"w") as null,contextlib.redirect_stdout(null),contextlib.redirect_stderr(null):
 rc=pytest.main(args+config["tests"],plugins=[c])
print("VERDICT "+json.dumps(dict(rc=int(rc),cases=c.cases,errors=c.errors[:2],details=c.details)))
"""
SLOTS = threading.Semaphore(2)


def exercise(files, tests, ext=False):
    with SLOTS, Box(pack(files)) as box:
        try:
            result = box.py(
                DRIVER, json.dumps(dict(tests=tests, ext=ext)).encode(), timeout=110 if ext else 35
            )
        except subprocess.TimeoutExpired:
            return dict(rc=-1, cases={}, errors=["timeout"])
    if result.returncode or not result.stdout.startswith(b"VERDICT "):
        return dict(rc=-1, cases={}, errors=[result.stderr.decode(errors="replace")[-500:]])
    return json.loads(result.stdout[8:])


def success(row):
    return (
        row["rc"] == 0
        and not row["errors"]
        and "pass" in row["cases"].values()
        and set(row["cases"].values()) <= {"pass", "skip"}
    )


def check(task, changes, control=False):
    dest = DATA / "tasks" / task
    spec = load(dest / "judge.json")
    meta, packed = problem(task)
    assert all(production(n) and isinstance(s, str) for n, s in changes.items())
    files = unpack(packed)
    files.update({n: s.encode() for n, s in changes.items()})
    if not control:
        files.update({n: s.encode() for n, s in spec["overlay"].items()})
    return exercise(
        files, spec["control" if control else "tests"], meta["source"] == "featurebench"
    )


def qualify(name):
    folder = DATA / "tasks" / name
    if (folder / "proof.json").exists():
        return load(folder / "proof.json")
    before = check(name, {})
    spec = load(folder / "judge.json")
    reference = load(folder / "reference.json")
    after = check(name, reference)
    unchanged = check(name, {}, True) if spec["control"] else None
    f2p = sorted(k for k, v in before["cases"].items() if v == "failed")
    ok = bool(
        success(after)
        and (not unchanged or success(unchanged))
        and (
            before["rc"] == 1
            and f2p
            or before["rc"] == 2
            and before["errors"]
            and spec.get("collection_failure", False)
        )
    )
    if spec.get("expected"):
        expected = spec["expected"]
        required = set(expected["FAIL_TO_PASS"])
        passed = set(expected["PASS_TO_PASS"])

        def simple(cases, val):
            return {k.split("::")[-1] for k, s in cases.items() if s == val}

        ok = bool(
            ok
            and required <= simple(before["cases"], "failed")
            and required | passed <= simple(after["cases"], "pass")
            and passed <= simple(before["cases"], "pass")
        )
    if before["rc"] == 1:
        ok = bool(
            ok
            and set(before["cases"]) == set(after["cases"])
            and all(after["cases"][n] == "pass" for n in f2p)
        )
    res = dict(ok=ok, baseline=before, reference=after, control=unchanged, fail_to_pass=f2p)
    save(folder / "proof.json", res)
    return res


def grade_run(folder, *, fresh=False):
    path = folder / "grade.json"
    trace = load(folder / "trace.json")
    name = trace["task"]["id"]
    proof = load(DATA / "tasks" / name / "proof.json")
    assert proof["ok"]
    if path.is_file() and not fresh:
        saved = load(path)
        assert saved["trace"] == digest(trace)
        return saved
    changes = trace["changes"]
    run = {"trace": digest(trace), "id": name, "ok": False, "status": "no_submission"}
    if changes and trace["status"] == "Submitted":
        r = check(name, changes)
        run.update(new=r, status="failed")
        passed = success(r) and r["cases"] == proof["reference"]["cases"]
        if passed and proof["control"]:
            old = check(name, changes, True)
            run["old"] = old
            passed = success(old) and old["cases"] == proof["control"]["cases"]
            if not passed:
                run["status"] = "regression"
        if passed:
            run.update(ok=True, status="pass")
        if any(run.get(k, {}).get("rc") == -1 for k in ("new", "old")):
            run["status"] = "infrastructure"
    if fresh:
        return run
    save(path, run)
    return run
