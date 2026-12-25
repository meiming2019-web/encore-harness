"""Generated analyzers are DATA on the host. Execute in a fresh, read-only Docker process."""

from __future__ import annotations

import ast
import json
import subprocess
import uuid

from encore_harness.engine.core import encode
from encore_harness.engine.sandbox import IMAGE, docker, safe

# No shell, filesystem, live workspace, evaluator, network, inherited secrets or host mounts.
# The AST filter catches authoring mistakes. The container is the isolation boundary.
DRIVER = """import json, sys, resource
resource.setrlimit(resource.RLIMIT_CPU, (3,4))
spec=json.load(sys.stdin)
ns={}
exec(compile(spec['source'], '<analyzer>', 'exec'), ns)
for case in spec['cases']:
    result=ns['analyze'](case['task'],case['files'])
    if not isinstance(result,str) or len(result)>1400:
        raise ValueError('Expected a short observation')
    print(json.dumps(result))
"""
MODULES = {"ast", "re", "collections", "math", "itertools", "difflib", "string"}
BLOCK = set(
    "open print input eval exec compile globals locals vars dir getattr setattr delattr hasattr "
    "breakpoint help exit quit type memoryview super copyright credits license".split()
)


def screen(source):
    if type(source) is not str or not 1 <= len(source.encode()) <= 9000:
        raise ValueError("invalid analyzer length")
    try:
        tree = ast.parse(source)
    except (RecursionError, SyntaxError) as exc:
        raise ValueError("invalid analyzer syntax") from exc
    functions = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "analyze"]
    if len(functions) != 1 or [n.arg for n in functions[0].args.args] != ["task", "files"]:
        raise ValueError("expected analyze(task, files)")
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.level or node.module not in MODULES):
            raise ValueError("unsupported import")
        if isinstance(node, ast.Import) and any(n.name not in MODULES for n in node.names):
            raise ValueError("unsupported import")
        if isinstance(node, ast.alias) and (node.name.startswith("_") or node.name == "*"):
            raise ValueError("unsupported import name")
        if isinstance(node, ast.Name) and (node.id.startswith("__") or node.id in BLOCK):
            raise ValueError("unsupported name")
        if isinstance(node, ast.Attribute) and node.attr.startswith("_"):
            raise ValueError("private attribute")
        if isinstance(node, (ast.ClassDef, ast.With, ast.AsyncFunctionDef, ast.Global)):
            raise ValueError("unsupported analyzer statement")


def invoke(source, cases):
    screen(source)
    if not 1 <= len(cases) <= 8:
        raise ValueError("bad batch size")
    payload = encode(dict(source=source, cases=cases)).encode()
    if len(payload) > 12_000_000:
        raise ValueError("input too large")
    name = "encore-harness-read-" + uuid.uuid4().hex
    try:
        proc = docker(
            "run",
            "--rm",
            "-i",
            "--name",
            name,
            "--pull=never",
            "--network=none",
            "--cap-drop=ALL",
            "--read-only",
            "--security-opt=no-new-privileges",
            "--memory=192m",
            "--cpus=0.75",
            "--pids-limit=12",
            "--user=65534:65534",
            "--log-driver=none",
            IMAGE,
            "python",
            "-ISB",
            "-c",
            DRIVER,
            data=payload,
            timeout=14,
        )
    except subprocess.TimeoutExpired as exc:
        docker("rm", "-f", name)
        raise RuntimeError("analyzer timed out") from exc
    if proc.returncode or len(proc.stdout) > 75000:
        raise RuntimeError("analyzer failed in sandbox")
    lines = [json.loads(row) for row in proc.stdout.splitlines()]
    if len(lines) != len(cases) or any(type(s) is not str or len(s) > 1400 for s in lines):
        raise ValueError("invalid analyzer output")
    return lines


def snapshot(task, files):
    """A deterministic view of original Python files, with task-mentioned files first."""
    view = {}
    remaining = 6_000_000
    for path in sorted(files, key=lambda p: (p not in task, p)):
        if not path.endswith(".py") or not safe(path):
            continue
        if len(files[path]) <= remaining:
            view[path] = files[path].decode("utf8", "replace")
            remaining -= len(files[path])
    return dict(task=task, files=view)


def verify(tool, *, run=invoke):
    if not isinstance(tool, dict) or set(tool) != {"source", "examples"}:
        raise ValueError("invalid tool")
    screen(tool["source"])
    examples = tool["examples"]
    if not isinstance(examples, list) or not 2 <= len(examples) <= 6:
        raise ValueError("provide positive and negative cases")
    cases, wants = [], []
    for e in examples:
        if (
            not isinstance(e, dict)
            or set(e) != {"task", "files", "expect"}
            or not isinstance(e["task"], str)
            or not isinstance(e["files"], dict)
            or not all(safe(k) and isinstance(v, str) for k, v in e["files"].items())
            or not isinstance(e["expect"], str)
        ):
            raise ValueError("invalid tool example")
        cases.append({"task": e["task"], "files": e["files"]})
        wants.append(e["expect"])
    if "" not in wants or not any(w.strip() for w in wants):
        raise ValueError("both positive and no-op cases required")
    outputs = run(tool["source"], cases)
    for i, (wanted, out) in enumerate(zip(wants, outputs, strict=True)):
        if (wanted and wanted not in out) or (not wanted and out != ""):
            raise ValueError(f"example {i} failed")
    return outputs
