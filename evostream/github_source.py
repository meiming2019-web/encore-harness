"""Import the default revision of a public GitHub repository without a working tree."""

from __future__ import annotations

import os
import re
import signal
import subprocess
import time
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryFile
from threading import Event

from .github_network import local_proxy

_URL = re.compile(
    r"(?i:https://github\.com)/([a-zA-Z0-9](?:[a-zA-Z0-9-]{0,37}[a-zA-Z0-9])?)/"
    r"([a-zA-Z0-9_.-]{1,104})/?",
    re.ASCII,
)
_INVALID = "Enter a public repository URL like https://github.com/owner/repository."
_FAILED = "Could not import this repository. Check the public URL and network connection."
_LARGE = "This repository is too large. Choose a smaller project or use a local checkout."
_GIT = [
    "git",
    "-c",
    "credential.helper=",
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "http.followRedirects=false",
    "-c",
    "http.lowSpeedLimit=1",
    "-c",
    "http.lowSpeedTime=10",
    "-c",
    "fetch.fsckObjects=true",
    "-c",
    "fetch.unpackLimit=1",
]


class DownloadError(ValueError):
    """The Git transport failed. An independent GitHub archive may still work."""


def canonical_url(value) -> str:
    """Accept repository roots only, without URL decoding, credentials or additional routes."""
    match = _URL.fullmatch(value) if isinstance(value, str) else None
    if not match:
        raise ValueError(_INVALID)
    owner, name = match.groups()
    if name.lower().endswith(".git"):
        name = name[:-4]
    if (
        "--" in owner
        or not name
        or len(name) > 100
        or name.lower().endswith((".", ".git"))
        or ".." in name
    ):
        raise ValueError(_INVALID)
    return f"https://github.com/{owner}/{name}"


def _pack_size(pack):
    size = 0
    for entry in pack.glob("*"):
        # index-pack can atomically rename a temporary file during the scan.
        with suppress(FileNotFoundError):
            size += entry.lstat().st_size
    return size


def _failure(diagnostic):
    """Discard raw Git diagnostics. They can contain repository or local network details."""
    diagnostic.seek(0)
    text = diagnostic.read(8192).lower()
    for marker, reason in (
        (b"could not resolve host", "Git could not resolve github.com."),
        (b"could not resolve proxy", "Git could not resolve the network proxy."),
        (b"failed to connect", "Git could not establish a connection."),
        (b"ssl", "Git could not establish a secure TLS connection."),
        (b"certificate", "Git could not verify the TLS certificate."),
        (b"timed out", "The Git connection timed out."),
        (b"too slow", "The Git download stalled."),
        (b"early eof", "The Git transfer ended before all files arrived."),
        (b"rpc failed", "Git lost its connection while downloading the repository."),
    ):
        if marker in text:
            return reason
    return _FAILED


def _run(target, args, timeout, cancel=None):
    # A fresh HOME also prevents libcurl from reading the user's .netrc.
    env = {
        "HOME": str(target.parent),
        "PATH": os.defpath,
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_ALLOW_PROTOCOL": "https",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_NO_LAZY_FETCH": "1",
        "LC_ALL": "C",
    }
    cloning = args[0] == "clone"
    if cloning and (proxy := local_proxy("github.com", git_url=args[-2])):
        host, port = proxy
        env["https_proxy"] = f"http://[{host}]:{port}" if ":" in host else f"http://{host}:{port}"
    started = last_progress = time.monotonic()
    previous_bytes = 0
    pack = target / ".git/objects/pack"
    with (
        TemporaryFile(dir=target.parent) as output,
        TemporaryFile(dir=target.parent) as diagnostic,
        subprocess.Popen(
            [*_GIT, *args],
            cwd=target.parent,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=diagnostic,
            start_new_session=True,
        ) as process,
    ):
        try:
            while True:
                if cancel is not None and cancel.is_set():
                    raise ValueError("Connection cancelled.")
                try:
                    code = process.wait(timeout=0.25)
                except subprocess.TimeoutExpired:
                    code = None
                now = time.monotonic()
                size = _pack_size(pack)
                if size > previous_bytes:
                    last_progress, previous_bytes = now, size
                if not cloning and now - started >= timeout:
                    raise ValueError(
                        "Local Git snapshot verification timed out. Try a smaller project."
                    )
                if now - started >= timeout or (
                    cloning and code is None and now - last_progress >= 10
                ):
                    raise DownloadError(
                        "GitHub download timed out."
                        if previous_bytes
                        else "GitHub import timed out before Git received the source files."
                    )
                # Count temporary packfiles as well as the finished pack and metadata.
                if output.tell() > 1_000_000 or diagnostic.tell() > 1_000_000 or size > 128_000_000:
                    raise ValueError(_LARGE)
                if code is not None:
                    if code:
                        if cloning:
                            raise DownloadError(_failure(diagnostic))
                        raise ValueError(_FAILED)
                    output.seek(0)
                    return output.read()
        finally:
            if process.poll() is None:
                # Stop Git's transport and index-pack helpers as well as the parent.
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)


def fetch(url: str, target: Path, *, cancel: Event | None = None) -> None:
    """Clone into an absent child of a caller-owned private temporary directory."""
    url = canonical_url(url)
    try:
        target = Path(target).absolute()
        if os.path.lexists(target) or not target.parent.is_dir():
            raise ValueError("Choose a new temporary destination for the import.")
        _run(
            target,
            [
                "clone",
                "--quiet",
                "--depth=1",
                "--single-branch",
                "--no-tags",
                "--no-checkout",
                "--no-recurse-submodules",
                "--template=",
                "--",
                url + ".git",
                str(target),
            ],
            40,
            cancel,
        )
        # Archive extraction happens before sandbox path filtering. Include every blob,
        # including ignored directories and repeated objects. Gitlinks have size "-".
        sizes = _run(
            target,
            ["-C", str(target), "ls-tree", "-r", "--format=%(objectsize)", "HEAD"],
            15,
            cancel,
        ).splitlines()
        if any(size != b"-" and not size.isdigit() for size in sizes):
            raise ValueError(_FAILED)
        if len(sizes) > 50_000 or sum(int(size) for size in sizes if size != b"-") > 100_000_000:
            raise ValueError(_LARGE)
    except (OSError, subprocess.SubprocessError):
        raise ValueError(_FAILED) from None
