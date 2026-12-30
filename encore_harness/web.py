"""Analyze or change a committed snapshot of a local or public GitHub project."""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
import threading
import time
import uuid
from contextlib import nullcontext, redirect_stdout
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs

from . import (
    activity,
    analysis,
    demo,
    demo_output,
    github_archive,
    github_source,
    memory_index,
    memory_replay,
    repair_case,
    repository,
    run_insights,
    series,
    submission,
    unified,
    xml_example,
)

ASSETS = {
    "/": ("index.html", "text/html"),
    "/encore.svg": ("encore.svg", "image/svg+xml"),
    "/app.js": ("app.js", "text/javascript"),
    "/styles.css": ("styles.css", "text/css"),
    "/insights.js": ("insights.js", "text/javascript"),
    "/insights.css": ("insights.css", "text/css"),
    "/memory.js": ("memory.js", "text/javascript"),
    "/memory.css": ("memory.css", "text/css"),
    "/repair-case.js": ("repair-case.js", "text/javascript"),
    "/repair-case.css": ("repair-case.css", "text/css"),
    "/evaluation.json": ("evaluation.json", "application/json"),
    "/replay.json": ("replay.json", "application/json"),
    "/check-example.json": ("check-example.json", "application/json"),
}
EVENT_FIELDS = {
    "actor",
    "kind",
    "title",
    "detail",
    "phase",
    "impact",
    "worker",
    "file",
    "tokens",
    "paid_cny",
}
RESULT_FIELDS = {
    "status",
    "branch",
    "decision",
    "history",
    "next_history",
    "navigation_feedback",
    "navigation_signal",
    "review_recommended",
    "review_required",
    "accepted_by_independent_tests",
    "verification",
    "output",
    "audit",
    "main_cny",
    "followup_cny",
    "paid_cny",
    "reserved_cny",
}
MAX_BODY = 6 * submission.MAX_BYTES + 128 * 1024  # Allow JSON escaping and the task.
EXAMPLE_CAP = 0.20
SERIES_CAP = round(series.CAP_PER_TASK * len(series.CASES), 2)
SAMPLE_ROOT = files("encore_harness").joinpath("samples", "cachetools")
SAMPLE_COMMIT = "eadb91cc9d54a57d6738386bc5c575ff3c7d22ec"
XML_ROOT = files("encore_harness").joinpath("samples", "xmltodict")
XML_COMMIT = xml_example.BASE


def _samples():
    """Only known package resources may be selected, never a client-supplied path."""
    return {
        "cachetools": (SAMPLE_ROOT, "tkem/cachetools", "master", SAMPLE_COMMIT),
        "xmltodict": (XML_ROOT, "martinblech/xmltodict", "Detached HEAD", XML_COMMIT),
    }


def sample_selection(path, sample="cachetools"):
    """Copy only the packaged, pinned archive and verify it like any GitHub snapshot."""
    root, name, branch, commit = _samples()[sample]
    try:
        (path / "snapshot.tar.gz").write_bytes(root.joinpath("snapshot.tgz").read_bytes())
        (path / "manifest.json").write_bytes(root.joinpath("manifest.json").read_bytes())
        counts = repository.source_counts(github_archive.read(path, commit))
    except (OSError, ValueError):
        raise ValueError("The bundled example is unavailable. Reinstall the monitor.") from None
    return dict(
        name=name,
        url="https://github.com/" + name,
        branch=branch,
        commit=commit,
        transport="archive",
        sample=sample,
        id=uuid.uuid4().hex,
        **counts,
    )


def public(data, fields):
    """Only the monitor schema may cross the HTTP boundary."""
    return {
        k: v
        for k, v in data.items()
        if k in fields and (v is None or type(v) in (str, int, float, bool))
    }


@dataclass
class Job:
    task: str
    cap: float
    example: bool = False
    series: bool = False
    repo: Path | None = field(default=None, repr=False)
    snapshot: dict | None = None
    show_output: bool = False
    intent: str = "code"
    source: dict[str, bytes] = field(default_factory=dict, repr=False)
    filenames: tuple[str, ...] = ()
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    started: float = field(default_factory=time.monotonic)
    events: list = field(default_factory=list)
    result: dict | None = None
    error: str | None = None
    finished: float | None = None

    def elapsed(self):
        return int(((self.finished or time.monotonic()) - self.started) * 1000)


class Monitor:
    """Keep one in-memory run. Polling or reconnecting can never launch a worker."""

    def __init__(self, repo=None):
        self.repo = repo.resolve() if repo else None
        self.fixed = bool(repo)
        self._download = None
        self.selection = self._selection(self.repo) if self.repo else None
        self.selecting = False
        self.connection = None
        self._cancel = None
        self.job = None
        self.lock = threading.Condition()

    @staticmethod
    def _metadata(path, url=None):
        info = dict(repository.inspect_repo(path))
        if url:
            info.update(name=url.removeprefix("https://github.com/"), url=url)
        return info

    @classmethod
    def _selection(cls, path, url=None):
        return dict(cls._metadata(path, url), id=uuid.uuid4().hex)

    def _github(self, url, parent, cancel):
        git_path = parent / "snapshot"
        try:
            github_source.fetch(url, git_path, cancel=cancel)
        except github_source.DownloadError as failure:
            if cancel.is_set():
                raise ValueError("Connection cancelled.") from None
            with self.lock:
                self.connection = dict(self.connection, stage="archive", reason=str(failure))
            # An incomplete Git tree must never be used by the archive reader.
            path = parent / "archive"
            try:
                metadata = github_archive.fetch(url, path, cancel=cancel)
            except ValueError as exc:
                raise ValueError(f"{failure} {exc}") from None
            selected = dict(
                metadata,
                name=url.removeprefix("https://github.com/"),
                url=url,
                transport="archive",
                id=uuid.uuid4().hex,
            )
            return path.resolve(strict=True), selected
        path = git_path.resolve(strict=True)
        return path, self._selection(path, url)

    def _reconnect(self, url):
        """Reuse the active snapshot only. An explicit refresh always fetches again."""
        current = self.selection
        if not self._download or not current or current.get("sample"):
            return None
        if current.get("url", "").lower() != url.lower():
            return None
        try:
            if not self.repo.is_relative_to(Path(self._download.name).resolve()):
                return None
            if current.get("transport") == "archive":
                github_archive.read(self.repo, current["commit"])
            elif self._metadata(self.repo, current["url"]) != {
                k: v for k, v in current.items() if k != "id"
            }:
                return None
        except (OSError, ValueError):
            return None
        return dict(current, id=uuid.uuid4().hex)

    def connect(self, data):
        """Connect without submitting a task. Replace an old snapshot only after success."""
        if not isinstance(data, dict):
            return 400, dict(error="Choose one repository.")
        if set(data) == {"cancel"}:
            with self.lock:
                if not self.connection or self.connection["id"] != data["cancel"]:
                    return 409, dict(error="This connection is no longer active.")
                self._cancel.set()
                return 200, dict(cancelled=True)
        request_id = data.get("request_id", uuid.uuid4().hex)
        if (
            not isinstance(request_id, str)
            or len(request_id) != 32
            or not all(c in "0123456789abcdef" for c in request_id)
        ):
            return 400, dict(error="Invalid connection ID.")
        if len(data.keys() - {"request_id"}) != 1:
            return 400, dict(error="Choose one repository.")
        cancel = threading.Event()
        with self.lock:
            if self.selecting or self.job and self.job.finished is None:
                return 409, dict(error="Wait for the current operation to finish.")
            if "refresh" in data:
                if not self.selection or data["refresh"] != self.selection["id"]:
                    return 409, dict(
                        error="The selection changed. Reload to review the repository."
                    )
            elif self.fixed:
                return 409, dict(error="This monitor is bound to one repository.")
            sample = self.selection.get("sample") if "refresh" in data else data.get("sample")
            if "sample" in data and (not isinstance(sample, str) or sample not in _samples()):
                return 400, dict(error="Unknown repository example.")
            self.selecting = True
            remote = not sample and (
                "github" in data or ("refresh" in data and self.selection.get("url"))
            )
            if remote:
                self.connection = dict(id=request_id, stage="git")
                self._cancel = cancel
        pending = None
        try:
            if sample:
                pending = TemporaryDirectory(
                    prefix="encore-harness-sample-", ignore_cleanup_errors=True
                )
                path = Path(pending.name).resolve()
                selected = sample_selection(path, sample)
            elif remote:
                url = github_source.canonical_url(
                    data["github"] if "github" in data else self.selection["url"]
                )
                if "github" in data and (existing := self._reconnect(url)):
                    with self.lock:
                        if cancel.is_set():
                            return 200, dict(cancelled=True)
                        self.selection = existing
                        self.connection = None
                    return 200, dict(repository=existing, reused=True)
                pending = TemporaryDirectory(
                    prefix="encore-harness-github-", ignore_cleanup_errors=True
                )
                path, selected = self._github(url, Path(pending.name), cancel)
            elif "refresh" in data:
                path = self.repo
            elif data.get("pick") is True:
                path = repository.choose_repo()
                if path is None:
                    return 200, dict(cancelled=True)
            elif isinstance(data.get("path"), str):
                raw = data["path"]
                if not raw.startswith(("/", "~/")) or len(raw) > 4096 or not raw.isprintable():
                    return 400, dict(error="Use an absolute local folder path or a path under ~/.")
                path = Path(raw).expanduser()
            else:
                return 400, dict(error="Choose a GitHub URL or local repository folder.")
            if not remote and not sample:
                path = path.resolve(strict=True)
                if self._download and path.is_relative_to(Path(self._download.name).resolve()):
                    return 400, dict(
                        error="Use the GitHub URL to reconnect to this temporary copy."
                    )
                selected = self._selection(path)
            with self.lock:
                if cancel.is_set():
                    return 200, dict(cancelled=True)
                self.connection = None
                self.repo, self.selection = path, selected
                previous, self._download, pending = self._download, pending, None
            if previous:
                previous.cleanup()
            return 200, dict(repository=selected)
        except (OSError, RuntimeError, UnicodeError):
            if remote:
                return 400, dict(
                    error="Could not open this GitHub snapshot. Retry or use a local folder."
                )
            return 400, dict(error="Cannot open this folder. Check the local path and permissions.")
        except ValueError as exc:
            if cancel.is_set():
                return 200, dict(cancelled=True)
            return 400, dict(error=str(exc))
        finally:
            if pending:
                pending.cleanup()
            with self.lock:
                self.selecting = False
                self.connection = self._cancel = None

    def status(self):
        has_key = bool(os.environ.get("DEEPSEEK_API_KEY", "").strip())
        with self.lock:
            available = [
                key
                for key, (root, *_) in _samples().items()
                if not self.fixed
                and all(root.joinpath(f).is_file() for f in ("snapshot.tgz", "manifest.json"))
            ]
            return dict(
                repo=self.selection["name"] if self.repo and self.selection else None,
                repository=self.selection,
                github=not self.fixed,
                sample_repo="cachetools" if "cachetools" in available else None,
                sample_repos=available,
                xml_tasks=xml_example.TASKS if "xmltodict" in available else {},
                connection=self.connection,
                can_analyze=True,
                text_workspace=True,
                task_checks=True,
                task_example=files("encore_harness").joinpath("ui", "check-example.json").is_file(),
                fixed_repo=self.fixed,
                native_picker=sys.platform == "darwin" and not self.fixed,
                ready=bool(self.repo and has_key),
                has_key=has_key,
                can_submit_files=True,
                series=dict(cap=SERIES_CAP, titles=[c.title for c in series.CASES]),
                example=dict(
                    task=demo.TASK,
                    cap=EXAMPLE_CAP,
                    source=demo.ORIGINAL["renderer.py"].decode(),
                ),
                job=self.job.id if self.job else None,
                running=bool(self.job and self.job.finished is None),
            )

    def events(self, key, after, *, wait=False):
        with self.lock:
            job = self.job
            if job is None or job.id != key:
                return 404, dict(error="This run is no longer available.")
            if after > len(job.events):
                return 400, dict(error="Invalid event position.")
            if wait:
                # Wake the browser on a new event. An idle heartbeat updates its clock.
                self.lock.wait_for(
                    lambda: len(job.events) > after or job.finished is not None, timeout=1.0
                )
            return 200, dict(
                job=job.id,
                example=job.example,
                repository=job.snapshot,
                same_repository=bool(job.repo and job.repo == self.repo),
                intent=job.intent,
                show_output=job.show_output,
                upload=bool(job.filenames),
                filenames=job.filenames,
                series=job.series,
                parts=len(series.CASES) if job.series else 1,
                task=job.task,
                cap=job.cap,
                elapsed_ms=job.elapsed(),
                events=job.events[after:],
                next=len(job.events),
                running=job.finished is None,
                result=job.result,
                error=job.error,
            )

    def submit(self, data):
        if not isinstance(data, dict) or data.get("live") is not True:
            return 400, dict(error="Provide a task and cap and explicitly authorize a paid run.")
        example = set(data) == {"example", "cap", "live"}
        linked = example and data["example"] == "series"
        source = {}
        if example:
            if data["example"] not in ("renderer", "series") or data["cap"] != (
                SERIES_CAP if linked else EXAMPLE_CAP
            ):
                return 400, dict(error="Choose the built-in task and its displayed cost limit.")
            task = "Three store repairs with shared history" if linked else demo.TASK
        elif set(data) == {"task", "cap", "live", "files"}:
            task = data["task"]
            try:
                source = submission.validate(data["files"])
            except ValueError as exc:
                return 400, dict(error=str(exc))
        elif set(data) - {"intent"} == {"task", "cap", "live", "selection", "show_output"}:
            if data.get("intent", "code") not in ("analyze", "code"):
                return 400, dict(error="Choose Analyze or Code.")
            if not isinstance(data["selection"], str) or type(data["show_output"]) is not bool:
                return 400, dict(error="Confirm a repository and local output preference.")
            task = data["task"]
        elif set(data) == {"task", "cap", "live"} and self.fixed:
            task = data["task"]
        else:
            return 400, dict(error="Choose files, a connected repository or one example.")
        cap = data["cap"]
        if not isinstance(task, str) or not task.strip() or "\x00" in task or len(task) > 8000:
            return 400, dict(error="Describe a task in 1 to 8,000 characters.")
        if not example and submission.contains_secret(task):
            return 400, dict(error="Remove credentials and private paths from the request.")
        if type(cap) not in (int, float) or not 0 < cap <= 100 or not round(cap * 1e8):
            return 400, dict(error="Use a positive spending cap of at most 100 CNY.")
        if not self.status()["has_key" if example or source else "ready"]:
            return 409, dict(error="Check the server's DeepSeek key and selected workspace.")
        with self.lock:
            if self.selecting or self.job and self.job.finished is None:
                return 409, dict(error="A task or repository selection is in progress.")
            snapshot = None
            if not example and not source:
                if (
                    not self.selection
                    or data.get("selection", self.selection["id"]) != self.selection["id"]
                ):
                    return 409, dict(
                        error="The repository selection changed. Reload and review it before running."
                    )
                snapshot = {k: v for k, v in self.selection.items() if k != "id"}
                try:
                    # Archive bytes are validated against the pinned SHA in the worker before billing.
                    current = (
                        snapshot
                        if snapshot.get("transport") == "archive"
                        else self._metadata(self.repo, self.selection.get("url"))
                    )
                except ValueError as exc:
                    return 409, dict(error=str(exc))
                if current != snapshot:
                    return 409, dict(
                        error="The repository changed. Refresh the revision and confirm the new commit."
                    )
            job = Job(
                task,
                cap,
                example=example,
                series=linked,
                source=source,
                filenames=tuple(source),
                repo=self.repo if snapshot else None,
                snapshot=snapshot,
                intent=data.get("intent", "code"),
                show_output=data.get("intent") != "analyze" and data.get("show_output", False),
            )
            self.job = job
            threading.Thread(target=self._execute, args=(job,), daemon=False).start()
            return 202, dict(job=job.id)

    def _run_part(self, job, repo, case, part, paid, tokens):
        final = None
        first = True
        excerpts = job.example or bool(job.source) or job.show_output

        def publish(event, ranking=None):
            nonlocal first
            row = public(event, EVENT_FIELDS)
            if excerpts and isinstance(event.get("output"), dict):
                row["output"] = demo_output.public(event["output"])
            if case:
                row.update(part=part, task_title=case.title)
                if first:
                    row["task_text"] = case.task
                    first = False
                row["paid_cny"] = round(paid + row.get("paid_cny", 0), 8)
                row["tokens"] = tokens + row.get("tokens", 0)
                if ranking:
                    row["ranking"] = ranking
            with self.lock:
                job.events.append(dict(row, elapsed_ms=job.elapsed()))
                self.lock.notify_all()

        def receive(event):
            nonlocal final
            if (job.example or job.source) and event["kind"] == "finished":
                final = event
            else:
                publish(event)

        output = io.StringIO()
        task = case.task if case else job.task
        if job.source:
            task += "\nAvailable files: " + ", ".join(job.filenames)
            if submission.test_paths(job.source):
                task += (
                    "\nRun the original tests before and after the change. Leave them unchanged."
                )
        cap = series.CAP_PER_TASK if case else job.cap
        args = [f"--repo={repo}", f"--task={task}", f"--cap={cap}", "--live"]
        # The CLI is the only writer to stdout. The server admits just one worker.
        with activity.listen(receive, demo=excerpts), redirect_stdout(output):
            try:
                if job.intent == "analyze":
                    return self._analyze(job, repo)
                if job.snapshot and job.snapshot.get("url"):
                    options = {}
                    if job.snapshot.get("transport") == "archive":
                        options["from_archive"] = True
                    if job.snapshot.get("sample"):
                        options["bundled"] = True
                    if (
                        job.snapshot.get("sample") == "xmltodict"
                        and job.snapshot["commit"] == xml_example.BASE
                        and task in xml_example.TASKS.values()
                    ):
                        options.update(
                            initial_votes=memory_replay.development_votes(),
                            verify=xml_example.verify,
                        )
                    unified.main(
                        args,
                        expected_commit=job.snapshot["commit"],
                        github_url=job.snapshot["url"],
                        **options,
                    )
                elif job.snapshot:
                    unified.main(args, expected_commit=job.snapshot["commit"])
                elif case:
                    unified.main(args, bundled=True)
                else:
                    unified.main(args)
            except SystemExit as exc:
                if exc.code not in (0, 2, 3):
                    raise RuntimeError("Worker stopped") from exc
        raw = json.loads(output.getvalue())
        result = public(raw, RESULT_FIELDS)
        stream = run_insights._version(raw.get("stream"), 64)
        if stream and not self.fixed:
            result["memory_stream"] = stream
        summary = run_insights.public(raw.get("insights"))
        if summary:
            result["insights"] = summary
        if job.show_output and result.get("output") and result.get("status") == "Submitted":
            path = Path(result["output"])
            if path.name == "result.diff":
                try:
                    patch = demo._read(path, 512 * 1024).decode("utf8")
                    if patch and not submission.contains_secret(patch):
                        result["patch"] = patch
                except (OSError, ValueError):
                    pass  # The local artifact remains available even without a browser preview.
        if final is None:
            return result
        if result.get("output") and result.get("status") == "Submitted":
            publish(
                dict(
                    final,
                    kind="checking",
                    phase="verify",
                    title="Checking the exported patch",
                    detail="Checking the exported changes against the submitted files."
                    if job.source and not submission.test_paths(job.source)
                    else "Running the original tests in a clean container.",
                    output={},
                )
            )
            if job.source:
                check = submission.verify(job.source, Path(result["output"]), task)
                if check["patch"]:
                    result["patch"] = check["patch"]
            else:
                fixture = dict(files=series.FILES, task=task, test=case.test) if case else {}
                check = demo.verify(repo, Path(result["output"]), **fixture)
            ok = check["passed"]
            result.update(accepted_by_independent_tests=ok, verification=check["summary"])
            final.update(
                title="Original tests passed"
                if ok
                else "Patch not verified"
                if ok is False
                else "Patch ready for review",
                detail=check["summary"],
            )
            final["output"] = dict(
                patch=check["patch"],
                facts=[
                    ["Original tests", check["summary"]],
                    ["Harness decision", result.get("decision", "Unknown")],
                ],
            )
        ranking = None
        if case:
            try:
                ranking = series.evidence(case, raw)
            except (OSError, ValueError, KeyError, IndexError, TypeError):
                # Missing evidence must never imply a change or cause a second submission.
                final.setdefault("output", {}).setdefault("facts", []).append(
                    ["File ranking", "Evidence unavailable"]
                )
        publish(final, ranking)
        return result

    @staticmethod
    def _analyze(job, repo):
        """Read a pinned snapshot. Never run project commands or add coding-history votes."""
        activity.emit(
            "monitoring",
            "Reading the selected commit",
            "Read-only analysis. No commands or tests will run.",
            phase="prepare",
        )
        if job.snapshot.get("transport") == "archive":
            base = job.snapshot["commit"]
            files = github_archive.read(repo, base)
        else:
            base, files = repository.snapshot(repo)
        if base != job.snapshot["commit"]:
            raise unified.RepositoryChanged
        out = unified.ROOT / "analysis" / job.id
        meter = unified.JobMeter(job.cap, True, root=out)
        try:
            report = analysis.analyze(files, job.task, meter, "analysis/" + job.id)
        except (OSError, ValueError, RuntimeError, KeyError, TypeError, IndexError) as exc:
            paid, reserved = unified.balance(meter)
            reason = (
                str(exc)
                if isinstance(exc, analysis.AnalysisError)
                else ("Check the spending limit, provider settings and receipt before retrying.")
            )
            activity.emit(
                "interrupted",
                "Analysis stopped",
                reason,
                phase="finish",
            )
            return dict(
                status="error",
                decision="stop",
                paid_cny=paid / 1e8,
                reserved_cny=reserved / 1e8,
                reason=reason,
            )
        paid, reserved = unified.balance(meter)
        activity.emit(
            "finished",
            "Analysis ready",
            "The answer comes from selected source excerpts. No files were changed.",
            phase="finish",
        )
        return dict(
            status="Analyzed",
            decision="read_only",
            paid_cny=paid / 1e8,
            reserved_cny=reserved / 1e8,
            **report,
        )

    def _execute(self, job):
        result = error = None
        completed = []
        paid = 0
        tokens = 0
        try:
            if job.source:
                workspace = submission.repository(job.source)
            elif job.series:
                workspace = demo.repository(series.FILES)
            else:
                workspace = demo.repository() if job.example else nullcontext(job.repo)
            with workspace as repo:
                for part, case in enumerate(series.CASES if job.series else (None,), 1):
                    report = self._run_part(job, repo, case, part, paid, tokens)
                    completed.append(report)
                    paid = round(paid + report.get("paid_cny", 0), 8)
                    if job.events:
                        tokens = job.events[-1].get("tokens", tokens)
                    if report.get("decision") == "interrupted" or report.get("reserved_cny"):
                        error = "Billing interrupted this run. Check your provider account before retrying."
                        break
                    if report.get("status") == "error":
                        error = (
                            report["reason"]
                            if job.intent == "analyze"
                            else "Execution failed. Check your local setup and billing records before retrying."
                        )
                        break
        except unified.RepositoryChanged:
            error = (
                "The commit changed before execution. Refresh the revision and authorize a new run."
            )
        except Exception:
            error = (
                "Analysis stopped. Check the selected Git revision and local settings."
                if job.intent == "analyze"
                else "Run stopped. Check the Git repository, Docker and local settings."
            )
        finally:
            if completed:
                result = completed[-1]
                if job.series:
                    passed = sum(r.get("accepted_by_independent_tests") is True for r in completed)
                    result = dict(
                        paid_cny=paid,
                        reserved_cny=result.get("reserved_cny", 0),
                        accepted_by_independent_tests=passed == len(series.CASES),
                        verification=f"{passed} of {len(series.CASES)} patches passed fresh checks.",
                        reports=completed,
                    )
                    summary = run_insights.series(completed)
                    if summary:
                        result["insights"] = summary
            with self.lock:
                job.source.clear()
                job.result, job.error, job.finished = result, error, time.monotonic()
                self.lock.notify_all()


class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def log_message(self, *args):
        # Request URLs contain private run IDs. Do not write them to access logs.
        pass

    def send(self, code, body, mime="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body, allow_nan=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; base-uri 'none'; form-action 'none'; "
            "object-src 'none'; frame-ancestors 'none'",
        )
        try:
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            # A refresh may cancel a waiting connection. The worker continues independently.
            self.close_connection = True

    def trusted(self, *, write=False):
        port = self.server.server_port
        host = "127.0.0.1" + (f":{port}" if port != 80 else "")
        origin = self.headers.get_all("Origin", [])
        return (
            self.headers.get_all("Host") == [host]
            and self.headers.get("Sec-Fetch-Site") in (None, "same-origin", "none")
            and ((not origin and not write) or origin == ["http://" + host])
            and (not write or self.headers.get_all("X-Encore-UI") == ["1"])
        )

    def do_GET(self):
        if not self.trusted():
            return self.send(403, dict(error="Use the local monitor address."))
        path, _, query = self.path.partition("?")
        if path in ASSETS:
            name, mime = ASSETS[path]
            try:
                content = files("encore_harness").joinpath("ui", name).read_bytes()
            except OSError:
                return self.send(404, dict(error="UI asset unavailable."))
            return self.send(200, content, mime)
        if path == "/api/status":
            return self.send(200, self.server.monitor.status())
        if path == "/api/memory":
            if query:
                return self.send(400, dict(error="Memory does not accept parameters."))
            if self.server.monitor.fixed:
                return self.send(403, dict(error="History is private to the full monitor."))
            try:
                return self.send(200, memory_index.index(unified.ROOT, include_global=True))
            except (OSError, ValueError):
                return self.send(409, dict(error="Local history could not be read."))
        if path == "/api/repair-case":
            if query:
                return self.send(400, dict(error="Only the bundled repair is available."))
            try:
                return self.send(200, repair_case.recompute())
            except (OSError, ValueError, KeyError, TypeError, IndexError):
                return self.send(409, dict(error="The recorded repair could not be verified."))
        if path == "/api/events":
            try:
                args = parse_qs(query, strict_parsing=True, max_num_fields=3)
                (key,) = args["job"]
                after = int(args.get("after", ["0"])[0])
                (wait,) = args.get("wait", ["0"])
                if after < 0 or wait not in {"0", "1"} or set(args) - {"job", "after", "wait"}:
                    raise ValueError
            except (KeyError, ValueError):
                return self.send(400, dict(error="Specify a job and a valid event position."))
            return self.send(*self.server.monitor.events(key, after, wait=wait == "1"))
        self.send(404, dict(error="Not found."))

    def do_POST(self):
        if not self.trusted(write=True):
            return self.send(403, dict(error="Use the local monitor to submit a task."))
        if self.path not in {"/api/run", "/api/repository"}:
            return self.send(404, dict(error="Not found."))
        if self.headers.get_content_type() != "application/json":
            return self.send(415, dict(error="JSON required."))
        try:
            (size,) = self.headers.get_all("Content-Length", [])
            size = int(size)
            if "Transfer-Encoding" in self.headers or not 0 < size <= MAX_BODY:
                raise ValueError
            body = self.rfile.read(size)
            if len(body) != size:
                raise ValueError
            data = json.loads(body.decode("utf8"))
            if isinstance(data, dict) and isinstance(data.get("task"), str):
                data["task"].encode("utf8")
        except (OSError, ValueError, RecursionError):
            return self.send(400, dict(error="Invalid request body."))
        if self.path == "/api/repository":
            return self.send(*self.server.monitor.connect(data))
        self.send(*self.server.monitor.submit(data))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--repo", type=Path, help="Trusted Git root for live requests")
    parser.add_argument("--port", type=int, default=8765)
    opts = parser.parse_args(argv)
    if not 0 <= opts.port <= 65535:
        parser.error("Use a valid local port.")
    try:
        monitor = Monitor(opts.repo)
    except (ValueError, OSError, RuntimeError):
        parser.error("Choose a local Git root with committed source or documentation.")
    with ThreadingHTTPServer(("127.0.0.1", opts.port), Handler) as server:
        server.monitor = monitor
        print(f"Open http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
