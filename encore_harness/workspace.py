"""Text patches for connected repositories. The benchmark exporter stays separate."""

from __future__ import annotations

import difflib
import hashlib
import json
import re
from pathlib import PurePosixPath

from encore_harness.engine.core import digest
from encore_harness.engine.sandbox import Box, patch, production, safe

_OMIT = {"dist", "build", "benchmarks", "target", "coverage", "vendor", "node_modules", "venv"}
_BINARY = set(
    """7z a avi bin bmp bz2 class crt dat db der dll doc docx dylib ear egg eot exe flac gif
    gz ico jar jpeg jpg key log mov mp3 mp4 o obj otf p12 pdf pem pfx png ppt pptx pyc pyo rar
    so sqlite sqlite3 tar tiff ttf wav wasm webm webp whl woff woff2 xls xlsx xz zip zst""".split()
)
_PRIVATE = re.compile(
    r"(?:^|[/._-])(?:credentials?|secrets?|passwd|password|private[_-]?key|api[_-]?key|"
    r"access[_-]?token|id_(?:rsa|ed25519)|kubeconfig|netrc|env)(?:[/._-]|$)",
    re.I,
)


def eligible(path):
    """Allow text in any language, without admitting hidden files, secrets or build trees."""
    if not isinstance(path, str) or len(path) > 1024 or not path.isprintable() or not safe(path):
        return False
    item = PurePosixPath(path.lower())
    return (
        not _PRIVATE.search(path)
        and not _OMIT.intersection(item.parts)
        and item.suffix[1:] not in _BINARY
    )


def prompt(task, policy, advice=""):
    guide = (
        "Work in the filtered copy at /job. Each bash command starts there. No network or git. "
        "Inspect the repository to identify its language, conventions and available tools. "
        "Python, grep, find and sed are available. Check other tools before relying on them. "
        "Make the requested changes to UTF-8 source, tests or documentation. Do not weaken tests. "
        "Exclude credentials, binaries, generated output and hidden files. "
        "Verify the change with available checks. Never claim that an unavailable test passed. "
        "Use JSON to submit explicitly."
    )
    if policy.get("recipe"):
        guide += "\n" + policy["skill"]
    return guide + advice + "\nTask:\n" + task


# Read files only inside the isolated container. Send just changed UTF-8 text to the host.
_SCAN = r"""
import hashlib,json,os,pathlib,stat,sys
base=json.load(sys.stdin)
changes={}
def unreadable(exc):
    raise exc
for root,dirs,files in os.walk(".",onerror=unreadable):
    dirs[:]=[d for d in dirs if not d.startswith(".") and d not in
             {"__pycache__","node_modules","venv","vendor","dist","build","target","coverage"}]
    for name in files:
        if name.startswith(".") or name.endswith((".pyc",".pyo")):
            continue
        path=pathlib.Path(root)/name
        key=str(path)
        old=base.pop(key,None)
        info=path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size>2000000:
            if old is not None:
                raise ValueError("Unsupported replacement")
            continue
        raw=path.read_bytes()
        if hashlib.sha256(raw).hexdigest()==old:
            continue
        if b"\0" in raw:
            if old is not None:
                raise ValueError("Unsupported replacement")
            continue
        try:
            changes[key]=raw.decode("utf-8")
        except UnicodeDecodeError:
            if old is not None:
                raise
changes.update({path:None for path in base})
print(json.dumps(changes,ensure_ascii=False))
"""


class RepositoryBox(Box):
    def export(self, files):
        from .submission import contains_secret

        if not hasattr(self, "_baseline"):
            self._baseline = json.dumps(
                {n: hashlib.sha256(v).hexdigest() for n, v in files.items() if eligible(n)}
            ).encode()
        result = self.py(_SCAN, self._baseline)
        if result.returncode or len(result.stdout) > 3_000_000:
            raise RuntimeError("Could not export a bounded UTF-8 patch.")
        raw = json.loads(result.stdout)
        changes = {}
        for path, text in raw.items():
            if not eligible(path):
                continue
            if text is None:
                if path not in files:
                    raise ValueError("Missing file in the original snapshot.")
            elif not isinstance(text, str) or "\0" in text or len(text.encode()) > 2_000_000:
                raise ValueError("Invalid text in the change.")
            elif contains_secret(text):
                raise ValueError("Possible credentials in the change.")
            changes[path] = text
        return changes


def render_patch(files, changes):
    """Extend the normal patch representation to deletions and empty new files."""
    parts = []
    for name, text in sorted(changes.items()):
        parts.append(f"diff --git a/{name} b/{name}\n")
        if name not in files:
            parts.append("new file mode 100644\n")
        elif text is None:
            parts.append("deleted file mode 100644\n")
        if text is not None and (text or name in files):
            parts.append(patch(files, {name: text}))
        elif text is None and files[name]:
            lines = difflib.unified_diff(
                files[name].decode().splitlines(True), [], fromfile="a/" + name, tofile="/dev/null"
            )
            parts.extend(
                line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
                for line in lines
            )
    return "".join(parts)


def independent_scope(trace):
    """Keep the existing Python verifier isolated from tests or files written by Mini."""
    return all(
        production(name) and isinstance(body, str) for name, body in trace["changes"].items()
    )


def review(trace):
    """Review observed actions, never model prose. No commands are executed here."""
    events = trace["events"]
    edit = trace.get("last_edit")
    after = events[edit:] if trace["changes"] and edit and edit <= len(events) else []
    identities = {digest([e["cmd"], e["rc"], e["text"]]) for e in events}
    missing = any(e["rc"] == 127 for e in after)
    if not trace["changes"]:
        finding = "No exportable text changes were found."
    elif missing:
        finding = "A command after the last edit was unavailable. Check the sandbox tools."
    elif not after:
        finding = "No separate command was recorded after the final edit."
    elif after[-1]["rc"]:
        finding = "The last command after editing returned a nonzero exit code."
    else:
        finding = (
            "The last command after editing exited cleanly. This alone cannot prove correctness."
        )
    return dict(
        files=len(trace["changes"]),
        commands=len(events),
        repeated=len(events) - len(identities),
        post_edit_commands=len(after),
        failure_exits=sum(e["rc"] != 0 for e in events),
        finding=finding,
    )


def summary(report):
    labels = [
        ("files", "changed file"),
        ("commands", "command"),
        ("repeated", "repeated result"),
        ("failure_exits", "nonzero exit"),
    ]
    counts = [f"{report[k]} {label}{'' if report[k] == 1 else 's'}" for k, label in labels]
    return " · ".join(counts) + ". " + report["finding"]
