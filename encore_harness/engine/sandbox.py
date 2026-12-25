"""A disposable shell with no network, mounted host paths, provider keys or evaluator files."""

import difflib
import io
import json
import os
import subprocess
import tarfile
import uuid
import zipfile
from pathlib import PurePosixPath

IMAGE = os.getenv("ENCORE_HARNESS_IMAGE") or os.getenv("EVO_IMAGE", "encore-harness:py311")
SUBMIT = "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"
LOAD = """import sys,io,zipfile
with zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read())) as z:z.extractall('/job')
"""
DIFF = """import os,sys,json,hashlib,stat,pathlib
base=json.load(sys.stdin)
diff={}
for root,dirs,files in os.walk('.'):
 for name in files:
  if not name.endswith('.py'):continue
  f=pathlib.Path(root)/name
  st=f.lstat()
  if not stat.S_ISREG(st.st_mode) or st.st_size>2000000:continue
  data=f.read_bytes()
  if hashlib.sha256(data).hexdigest()!=base.get(str(f)):
   diff[str(f)]=data.decode('utf-8',errors='replace')
print(json.dumps(diff))
"""


def safe(name):
    p = PurePosixPath(name)
    return bool(
        name
        and name != "."
        and not p.is_absolute()
        and str(p) == name
        and ".." not in p.parts
        and not any(
            x.startswith(".") or x in {"node_modules", "__pycache__", "venv", "vendor"}
            for x in p.parts
        )
        and not any(c in name for c in "\n\r\t\\\0")
        and not name.lower().endswith((".key", ".pem", ".p12", ".env", ".sqlite"))
    )


def production(name):
    path = PurePosixPath(name)
    return (
        safe(name)
        and name.endswith(".py")
        and not any(x in {"test", "tests", "examples", "docs"} for x in path.parts)
        and not name.startswith("testing/")
        and not path.name.startswith("test_")
        and not path.name.endswith("_test.py")
        and path.name not in {"conftest.py", "setup.py", "sitecustomize.py", "usercustomize.py"}
    )


def archive(raw, strip=0, include_docs=False):
    files = {}
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:*") as ar:
        for obj in ar:
            name = "/".join(obj.name.split("/")[strip:])
            if (
                not obj.isfile()
                or not safe(name)
                or obj.size > 2_000_000
                or (
                    not include_docs
                    and name.split("/")[0] in ("doc", "docs", "dist", "build", "benchmarks")
                )
            ):
                continue
            files[name] = ar.extractfile(obj).read()
    if sum(map(len, files.values())) > 100_000_000:
        raise ValueError("Repository exceeds the evaluation sandbox limit")
    return files


def pack(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as z:
        for n, b in sorted(files.items()):
            if not safe(n):
                raise ValueError("Unsafe file in source tree")
            meta = zipfile.ZipInfo(n)
            meta.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(meta, b)
    return buf.getvalue()


def unpack(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if (
            any(not safe(n) for n in z.namelist())
            or sum(x.file_size for x in z.infolist()) > 120_000_000
        ):
            raise ValueError("Bad task snapshot")
        return {n: z.read(n) for n in z.namelist()}


def patch(files, changes):
    # Pasted buffers often end without a newline. Keep each diff line separate
    # and let Git reconstruct the exact ending on both sides of the change.
    return "".join(
        line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
        for n, t in sorted(changes.items())
        for line in difflib.unified_diff(
            files.get(n, b"").decode().splitlines(True),
            t.splitlines(True),
            fromfile="a/" + n if n in files else "/dev/null",
            tofile="b/" + n,
        )
    )


def docker(*args, data=None, timeout=30):
    env = {k: os.environ[k] for k in ("PATH", "HOME", "DOCKER_HOST") if k in os.environ}
    return subprocess.run(
        ["docker", *args], input=data, env=env, capture_output=True, timeout=timeout, check=False
    )


class Box:
    def __init__(self, packed):
        self.name = "encore-harness-box-" + uuid.uuid4().hex
        self.packed = packed

    def __enter__(self):
        result = docker(
            "run",
            "--detach",
            "--rm",
            "--name",
            self.name,
            "--pull=never",
            "--network=none",
            "--cap-drop=ALL",
            "--read-only",
            "--security-opt=no-new-privileges",
            "--memory=420m",
            "--cpus=0.65",
            "--pids-limit=44",
            "--log-driver=none",
            "--user=65534:65534",
            "--tmpfs",
            "/job:rw,noexec,nosuid,nodev,size=130m,mode=1777",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,nodev,size=32m,mode=1777",
            "-w",
            "/job",
            IMAGE,
            "sleep",
            "1200",
        )
        if result.returncode:
            raise RuntimeError(result.stderr[:300])
        try:
            reply = self.py(LOAD, self.packed)
            if reply.returncode:
                raise RuntimeError(reply.stderr[:300])
        except BaseException:
            self.close()
            raise
        return self

    def py(self, code, payload, timeout=40):
        return docker(
            "exec", "-i", self.name, "python", "-ISB", "-c", code, data=payload, timeout=timeout
        )

    def run(self, cmd):
        if len(cmd) > 65000 or "\0" in cmd:
            return {"returncode": 2, "output": "Invalid command"}
        try:
            r = docker(
                "exec",
                self.name,
                "bash",
                "-c",
                'set -o pipefail; timeout -k 1 22 bash -c "$1" 2>&1 | head -c 80000',
                "bash",
                cmd,
                timeout=28,
            )
        except subprocess.TimeoutExpired:
            return {"returncode": 124, "output": "Shell timeout"}
        if r.returncode in (125, 126, 127) and r.stderr:
            raise RuntimeError(r.stderr[:200])
        return {"returncode": r.returncode, "output": r.stdout.decode("utf8", "replace")}

    def export(self, files):
        import hashlib

        base = {n: hashlib.sha256(v).hexdigest() for n, v in files.items() if n.endswith(".py")}
        result = self.py(DIFF, json.dumps(base).encode())
        if result.returncode or len(result.stdout) > 3_000_000:
            raise RuntimeError("Could not export the isolated change")
        raw = json.loads(result.stdout)
        return {
            n: t
            for n, t in raw.items()
            if production(n) and (n in files or "/" in n) and isinstance(t, str)
        }

    def close(self):
        docker("rm", "-f", self.name, timeout=15)

    def __exit__(self, *exc):
        self.close()
