"""Turn a worker-authored assertion into a disposable check of later patches.

The executable is created during this Mini run. Only the worker writes its test logic.
Replay uses a fresh, offline snapshot, never the checkout or the worker container.
Its results are observations, never evidence for promotion or independent acceptance.
"""

from __future__ import annotations

import ast
import re
import shlex
import subprocess
import time
import uuid
from dataclasses import dataclass

from encore_harness.engine.core import digest, load
from encore_harness.engine.sandbox import pack

from . import activity, signature_guard, workspace
from .submission import contains_secret

GUIDE = (
    "If useful, before editing write a short standalone failing assertion for this task "
    "(python -c or a Python heredoc, optional PYTHONPATH=src:., or node -e with assert). "
    "A reproducible check can rerun automatically after edits. Still check regressions."
)
# Bound local work, not the number of attempts the agent may make on the task.
MAX_RUNS = 4
MAX_SOURCE = 4096
MAX_TREE = 24_000_000
MAX_SECONDS = 24
_FAILURE = re.compile(
    r"(?m)^(AssertionError|TypeError|ValueError|KeyError|AttributeError|IndexError|"
    r"RuntimeError|RangeError|AssertionError \[ERR_ASSERTION\])(?::|$)"
)
_HERE = re.compile(
    r"(?:^|[;\n]|&&)[ \t]*((?:PYTHONPATH=[./:\w]+[ \t]+)?python3?(?:[ \t]+-B)?(?:[ \t]+-)?)"
    r"[ \t]*<<[ \t]*(['\"]?)([A-Za-z_]\w*)\2[ \t]*\n(.+)\n\3\Z",
    re.S,
)
_TEMP = re.compile(
    r"cat[ \t]*>[ \t]*(/tmp/[\w-]+\.py)[ \t]*<<[ \t]*(['\"])([A-Za-z_]\w*)\2[ \t]*\n"
    r"(.+)\n\3\n(?:cd /job && )?((?:PYTHONPATH=[./:\w]+[ \t]+)?python3?) +\1",
    re.S,
)


@dataclass(frozen=True)
class Probe:
    runtime: str
    args: tuple[str, ...]
    body: str

    def command(self, marker=""):
        script = self.body
        if marker:
            script += "\n" + ("print" if self.runtime == "Python" else ";console.log")
            script += f"('{marker}')\n"
        return shlex.join([*self.args, script])


def extract(command):
    """Recognize only self-contained assertion programs. Never replay a shell pipeline."""
    cmd = command.strip()
    if not cmd or len(cmd.encode()) > MAX_SOURCE or "\0" in cmd or contains_secret(cmd):
        return None
    # Extract only the final inline program, never the prefix, a file from /tmp,
    # or the original shell redirections. Drop ambiguous shell expansions.
    temp = _TEMP.fullmatch(cmd)
    here = temp or _HERE.search(cmd)
    if here:
        if here[3] in here[4].splitlines() or (not here[2] and re.search(r"[$\\\x60]", here[4])):
            return None
        head = temp[5] if temp else here[1]
    else:
        head = cmd
        if "$" in head or "\x60" in head:
            return None
    try:
        lexer = shlex.shlex(head, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        lexer.commenters = ""
        parts = list(lexer)
        if not parts:
            return None
        args = []
        if re.fullmatch(r"PYTHONPATH=(?:src|\.|src:\.|\.:src|/job/src|/job/src:/job)", parts[0]):
            args = ["env", parts.pop(0)]
        if not parts:
            return None
        executable = parts.pop(0)
        if executable in ("python", "python3"):
            if parts and parts[0] == "-B":
                parts.pop(0)
            if here and parts in (["-"], []):
                body = here[4]
            elif not here and len(parts) == 2 and parts[0] == "-c":
                body = parts[1]
            else:
                return None
            tree = ast.parse(body)
            if not any(
                isinstance(n, ast.Assert)
                or (
                    isinstance(n, ast.Raise)
                    and isinstance(n.exc, ast.Call)
                    and getattr(n.exc.func, "id", None) == "AssertionError"
                )
                for n in ast.walk(tree)
            ):
                return None
            return Probe("Python", (*args, executable, "-B", "-c"), body)
        if executable == "node" and not args and not here:
            if parts and parts[0] == "--input-type=module":
                args = [parts.pop(0)]
            if (
                len(parts) == 2
                and parts[0] in ("-e", "--eval")
                and re.search(r"\bassert(?:\.|\s*\()", parts[1])
            ):
                return Probe("Node", ("node", *args, "-e"), parts[1])
    except (ValueError, SyntaxError, RecursionError, OverflowError):
        pass
    return None


def failure(out):
    if out["returncode"] != 1:
        return None
    hits = _FAILURE.findall(out["output"])
    return hits[-1] if hits else None


def fingerprint(out):
    """Anchor the failure to the probe line and diagnostic, independent of Python's launch mode."""
    text = out.get("output", "")
    errors = [line.strip() for line in text.splitlines() if _FAILURE.match(line)]
    lines = re.findall(
        r'File "(?:<stdin>|<string>|/tmp/[\w-]+\.py)", line (\d+)|\[eval\]:(\d+)', text
    )
    if not errors or not lines:
        return None
    return digest([lines[-1], errors[-1]])


def execute_probe(files, changes, probe):
    """Only run the generated script in a resource-limited, throwaway Docker copy."""
    tree = dict(files)
    for path, body in changes.items():
        if body is None:
            tree.pop(path, None)
        else:
            tree[path] = body.encode()
    if sum(map(len, tree.values())) > MAX_TREE:
        return "unavailable", {}
    marker = "check_" + uuid.uuid4().hex[:16]
    with workspace.RepositoryBox(pack(tree)) as box:
        out = box.run("timeout -k 1 6 " + probe.command(marker))
        if box.export(tree):
            return "unavailable", {}
    if out["returncode"] == 0 and out["output"].rstrip().endswith(marker):
        return "passed", dict(out, output=out["output"].rstrip()[: -len(marker)].rstrip())
    return failure(out) or "unavailable", out


class TaskChecks:
    """One task-local registration. No cross-task read or write access."""

    def __init__(self, files, *, run=execute_probe, worker="main"):
        self.worker = worker
        self.files, self.run = files, run
        self.probe = self.baseline = self.pending = None
        self.patch = None
        self.consumer = None
        self.signature = None
        self.guard_only = False
        self.attempted = set()
        self.risks = set()
        self.log = []
        self.runs = 0
        self.seconds = 0.0
        self.closed = False

    def record(self, kind, title, detail, *, output=None, **facts):
        self.log.append(dict(kind=kind, call=self.call, **facts))
        activity.emit(
            "skill_" + kind,
            title,
            detail,
            worker=self.worker,
            impact="intervene" if kind in ("delivered", "guard") else "observe",
            output=output,
        )

    def _run(self, changes, probe):
        start = time.monotonic()
        self.runs += 1
        try:
            return self.run(self.files, changes, probe)
        except (RuntimeError, OSError, ValueError, subprocess.SubprocessError):
            return "unavailable", {}
        finally:
            self.seconds += time.monotonic() - start

    def _learn(self, cmd, out):
        symptom = failure(out)
        if not symptom or self.runs >= MAX_RUNS - 1:
            return
        probe = extract(cmd)
        if not probe or probe in self.attempted:
            return
        self.attempted.add(probe)
        version = digest(probe.command())
        self.record(
            "candidate",
            "Captured an agent-written check",
            f"The agent's {probe.runtime} assertion program failed. Checking it on a fresh original copy.",
            output=dict(
                command=probe.body, facts=[["Agent request", self.call], ["Symptom", symptom]]
            ),
            version=version,
            symptom=symptom,
        )
        signal, result = self._run({}, probe)
        original = fingerprint(out)
        if signal != symptom or not original or fingerprint(result) != original:
            self.record(
                "skipped",
                "Check not registered",
                "The original failure did not repeat reliably in isolation. No check was installed.",
                version=version,
                signal=signal,
            )
            return
        self.probe = probe
        self.baseline = signal
        self.signature = original
        self.record(
            "ready",
            "Registered a task-local check",
            f"{signal} occurred again on the original code. The harness will run this program on edits.",
            output=dict(
                command=probe.body,
                console=result.get("output", ""),
                facts=[
                    ["Scope", "This run only"],
                    ["Check ID", version[:10]],
                    ["Model calls for replay", 0],
                ],
            ),
            version=version,
            symptom=signal,
        )

    def _apply(self, current):
        patch_id = digest(current)
        if self.patch == patch_id or self.closed:
            return ""
        self.patch = patch_id
        if self.runs >= MAX_RUNS or self.seconds >= MAX_SECONDS or not current:
            self.closed = True
            self.record(
                "unavailable",
                "Latest edit not checked",
                "The patch was reverted or the local replay budget ended. Check the final change separately.",
                patch=patch_id,
            )
            return ""
        signal, out = self._run(current, self.probe)
        kind = (
            "passed"
            if signal == "passed"
            else "failed"
            if signal == self.baseline and fingerprint(out) == self.signature
            else "unavailable"
        )
        title, detail, hint = {
            "passed": (
                "Reused check passed",
                "The original symptom cleared on this edit. This covers only the agent's example.",
                "Your pre-edit assertion passed on this patch. Check regressions.",
            ),
            "failed": (
                "Reused check still fails",
                "The same failure returned on this edit.",
                f"Your pre-edit check still fails ({self.baseline}). Inspect the fix.",
            ),
            "unavailable": (
                "Check inconclusive",
                "The result changed or the isolated check could not finish. Verify manually.",
                "Your original check was inconclusive. Verify the fix manually.",
            ),
        }[kind]
        self.record(
            kind,
            title,
            detail,
            patch=patch_id,
            signal=signal,
            output=dict(
                command=self.probe.body,
                console=out.get("output", ""),
                exit=out.get("returncode"),
                facts=[
                    ["Before", self.baseline],
                    ["After", signal],
                    ["Check ID", digest(self.probe.command())[:10]],
                    ["Verified by", "Agent's example only"],
                    ["Additional model requests", 0],
                ],
            ),
        )
        return hint

    def observe(self, call, cmd, out, previous, current, left):
        self.call = call
        hints = []
        self.guard_only = True
        if previous != current:
            warnings = [
                w for w in signature_guard.warnings(self.files, current) if w not in self.risks
            ]
            if warnings:
                self.risks.update(warnings)
                hints.append(warnings[0])
                self.record(
                    "guard",
                    "Possible API regression",
                    warnings[0],
                    output=dict(facts=[["Compatibility", w] for w in warnings]),
                    risks=warnings,
                )
            if self.probe:
                result = self._apply(current)
                if result:
                    self.guard_only = False
                    hints.append(result)
        elif not current and not self.probe and left >= 2 and self.seconds < MAX_SECONDS:
            self._learn(cmd, out)
        hint = " ".join(h for h in hints if h)
        if not hint:
            return ""
        self.pending = f"\n[Harness] Task check {call}: " + hint
        self.consumer = call
        return self.pending

    def delivered(self, meter, bill, call):
        """Confirm a post-edit observation only from the next metered request body."""
        hint, self.pending = self.pending, None
        key = bill.get("key", "")
        if not hint or not re.fullmatch("[0-9a-f]{64}", key):
            return
        try:
            record = load(meter.root / "receipts" / key[:2] / (key + ".json"))
            messages = record["body"]["messages"]
            if digest(record["reply"]) != bill.get("reply") or not messages:
                return
            last = messages[-1]
            if last["role"] not in {"user", "tool"} or not last["content"].endswith(hint):
                return
        except (OSError, TypeError, KeyError, ValueError, AttributeError):
            return
        self.call = call
        self.record(
            "guard_sent" if self.guard_only else "delivered",
            "Compatibility warning sent" if self.guard_only else "Feedback reached the agent",
            f"Request {call} included the observation from model call {self.consumer}. No separate model request was made.",
            output=dict(
                hint=hint.strip(), facts=[["Model request", call], ["Additional model requests", 0]]
            ),
            receipt=key,
            source_call=self.consumer,
        )

    def report(self):
        return dict(
            events=self.log,
            runs=self.runs,
            seconds=round(self.seconds, 3),
            version=digest(self.probe.command()) if self.probe else None,
            command=self.probe.command() if self.probe else None,
        )
