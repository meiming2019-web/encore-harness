"""Read a pinned, public GitHub archive without extracting or executing repository files."""

from __future__ import annotations

import hashlib
import http.client
import io
import json
import os
import re
import socket
import ssl
import stat
import tarfile
import threading
import time
import zlib
from contextlib import closing, contextmanager
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from .github_network import local_proxy
from .github_source import canonical_url
from .repository import source_archive, source_counts

_API = "api.github.com"
_CODELOAD = "codeload.github.com"
_SHA = re.compile("[0-9a-f]{40}")
_MAX_DOWNLOAD = 128_000_000
_MAX_TAR = 155_000_000
_MAX_FILES = 50_000
_MAX_BYTES = 100_000_000
_TOO_LARGE = "The GitHub archive exceeds the import limits. Choose a smaller repository."
_INVALID = "The GitHub archive could not be verified. Refresh the repository."
_FAILED = "Could not download the public GitHub archive. Check the URL and connection."
_UNAVAILABLE = "The repository or revision was not found or is not public. Check the URL."


class _Rejected(ValueError):
    """Only fixed, safe-to-display messages cross the HTTP boundary."""


def _remaining(deadline, cancel):
    if cancel is not None and cancel.is_set():
        raise _Rejected("GitHub import cancelled.")
    left = deadline - time.monotonic()
    if left <= 0:
        raise _Rejected("GitHub archive download timed out. Try again.")
    return left


def _check_status(response):
    code = response.status
    if code == 200:
        return
    if code in (401, 404):
        raise _Rejected(_UNAVAILABLE)
    if code == 429 or (
        code == 403
        and (
            response.getheader("X-RateLimit-Remaining") == "0" or response.getheader("Retry-After")
        )
    ):
        raise _Rejected("GitHub's request rate limit was reached. Try again later.")
    if code == 403:
        raise _Rejected(
            "GitHub denied anonymous access. Use a public repository or a local folder."
        )
    if 300 <= code < 400:
        raise _Rejected("GitHub redirected the request. Use the current repository URL.")
    if 500 <= code < 600:
        raise _Rejected("GitHub returned a server error. Try again later.")
    raise _Rejected(_FAILED)


@contextmanager
def _diagnostics(host, path):
    """Use fixed stage names only. URLs, headers and exception details stay out of the UI."""
    if host == _CODELOAD:
        stage = "GitHub archive download"
    elif "/git/ref/heads/" in path:
        stage = "GitHub branch lookup"
    else:
        stage = "GitHub repository lookup"
    try:
        yield
        return
    except _Rejected as exc:
        reason = str(exc)
    except socket.gaierror:
        reason = "DNS lookup failed. Check your network connection."
    except TimeoutError:
        reason = "The connection timed out. Try again or use a local folder."
    except ssl.SSLError:
        reason = "The secure TLS connection failed. Check your network and trusted certificates."
    except (OSError, http.client.HTTPException):
        reason = "The connection is unavailable. Check your network or use a local folder."
    raise _Rejected(f"{stage} failed. {reason}") from None


def _get(host, path, limit, deadline, cancel):
    # CONNECT retains certificate verification for the target GitHub host.
    timeout = min(8, _remaining(deadline, cancel))
    proxy = local_proxy(host)
    with (
        _diagnostics(host, path),
        closing(http.client.HTTPSConnection(*(proxy or (host,)), timeout=timeout)) as conn,
    ):
        if proxy:
            conn.set_tunnel(host, port=443)
        conn.request(
            "GET", path, headers={"User-Agent": "encore-harness", "Accept-Encoding": "identity"}
        )
        with conn.getresponse() as response:
            _check_status(response)
            if response.getheader("Content-Encoding", "identity") != "identity":
                raise _Rejected(_FAILED)
            length = response.getheader("Content-Length")
            if length is not None and int(length) > limit:
                raise _Rejected(_TOO_LARGE)
            buf = io.BytesIO()
            while True:
                left = _remaining(deadline, cancel)
                if conn.sock:
                    conn.sock.settimeout(min(8, left))
                part = response.read1(64 * 1024)
                if not part:
                    break
                buf.write(part)
                if buf.tell() > limit:
                    raise _Rejected(_TOO_LARGE)
            if length is not None and buf.tell() != int(length):
                raise _Rejected(_FAILED)
            return buf.getvalue()


def _revision(slug, deadline, cancel):
    path = "/repos/" + slug
    info = json.loads(_get(_API, path, 512_000, deadline, cancel))
    if info["private"] is not False:
        raise _Rejected("GitHub repository lookup failed. " + _UNAVAILABLE)
    if info["full_name"].lower() != slug.lower():
        raise _Rejected(_FAILED)
    branch = info["default_branch"]
    if (
        not isinstance(branch, str)
        or not 0 < len(branch) <= 255
        or not branch.isprintable()
        or "\\" in branch
        or any(s in {"", ".", ".."} for s in branch.split("/"))
    ):
        raise _Rejected(_INVALID)
    ref = json.loads(
        _get(_API, path + "/git/ref/heads/" + quote(branch, safe="/"), 128_000, deadline, cancel)
    )
    obj = ref["object"]
    if (
        ref["ref"] != "refs/heads/" + branch
        or obj["type"] != "commit"
        or not _SHA.fullmatch(obj["sha"])
    ):
        raise _Rejected(_INVALID)
    return branch, obj["sha"]


def _files(raw, root, commit, deadline, cancel):
    # Bound expansion before tarfile can process a compressed PAX or sparse-file header.
    _remaining(deadline, cancel)
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    tar = decoder.decompress(raw, _MAX_TAR + 1)
    if len(tar) > _MAX_TAR:
        raise _Rejected(_TOO_LARGE)
    if not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
        raise _Rejected(_INVALID)
    total = entries = 0
    archive_root = None
    seen = set()
    with tarfile.open(fileobj=io.BytesIO(tar), mode="r:") as source:
        if source.pax_headers.get("comment", commit) != commit:
            raise _Rejected(_INVALID)
        for member in source:
            _remaining(deadline, cancel)
            name = member.name
            path = PurePosixPath(name)
            if archive_root is None:
                archive_root = name.split("/", 1)[0]
                if archive_root.lower() != root.lower():
                    raise _Rejected(_INVALID)
            if (
                not name.isprintable()
                or len(name) > 4096
                or "\\" in name
                or path.is_absolute()
                or str(path) != name
                or ".." in path.parts
                or not path.parts
                or path.parts[0] != archive_root
                or (len(path.parts) == 1 and not member.isdir())
                or name in seen
                or member.size < 0
                or member.sparse is not None
                or member.type
                not in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE, tarfile.SYMTYPE)
                or (not member.isfile() and member.size)
                or (
                    member.issym()
                    and (
                        member.linkname.startswith("/")
                        or ".." in PurePosixPath(member.linkname).parts
                    )
                )
            ):
                raise _Rejected(_INVALID)
            seen.add(name)
            total += member.size
            entries += not member.isdir()
            if total > _MAX_BYTES or entries > _MAX_FILES or len(seen) > 2 * _MAX_FILES + 1:
                raise _Rejected(_TOO_LARGE)
    try:
        files = source_archive(tar, strip=1)
    except ValueError:
        raise _Rejected(
            "The GitHub archive contains no eligible source or documentation."
        ) from None
    _remaining(deadline, cancel)
    return files


def fetch(url: str, target: Path, *, cancel: threading.Event | None = None) -> dict:
    """Pin the public default branch, validate every member and store only the sealed archive."""
    slug = canonical_url(url).removeprefix("https://github.com/")
    deadline = time.monotonic() + 25
    try:
        if os.path.lexists(target) or not target.parent.is_dir():
            raise _Rejected("Use a new temporary folder for this import.")
        branch, commit = _revision(slug, deadline, cancel)
        root = slug.split("/")[1] + "-" + commit
        raw = _get(_CODELOAD, f"/{slug}/tar.gz/{commit}", _MAX_DOWNLOAD, deadline, cancel)
        files = _files(raw, root, commit, deadline, cancel)
        counts = source_counts(files)
        target.mkdir(mode=0o700)
        with (target / "snapshot.tar.gz").open("xb") as out:
            out.write(raw)
        with (target / "manifest.json").open("x", encoding="utf-8") as out:
            json.dump(dict(commit=commit, root=root, digest=hashlib.sha256(raw).hexdigest()), out)
        return dict(branch=branch, commit=commit, **counts)
    except _Rejected:
        raise
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        RecursionError,
        OverflowError,
        http.client.HTTPException,
        tarfile.TarError,
        zlib.error,
    ):
        raise ValueError(_FAILED) from None


def _stored(path, limit):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as fp:
        info = os.fstat(fp.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit or info.st_nlink != 1:
            raise _Rejected(_INVALID)
        data = fp.read(limit + 1)
        if len(data) != info.st_size:
            raise _Rejected(_INVALID)
        return data


def read(target: Path, commit: str) -> dict[str, bytes]:
    """Revalidate this exact revision and its original compressed bytes before each use."""
    try:
        if target.is_symlink() or not _SHA.fullmatch(commit):
            raise _Rejected(_INVALID)
        meta = json.loads(_stored(target / "manifest.json", 1024))
        raw = _stored(target / "snapshot.tar.gz", _MAX_DOWNLOAD)
        if (
            meta["commit"] != commit
            or not meta["root"].endswith("-" + commit)
            or meta["digest"] != hashlib.sha256(raw).hexdigest()
        ):
            raise _Rejected(_INVALID)
        return _files(raw, meta["root"], commit, time.monotonic() + 25, None)
    except _Rejected:
        raise
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        RecursionError,
        OverflowError,
        tarfile.TarError,
        zlib.error,
    ):
        raise ValueError(_INVALID) from None
