"""Use only a credential-free local HTTP tunnel for public GitHub HTTPS requests."""

from __future__ import annotations

import os
import re
import subprocess
from urllib.request import proxy_bypass_environment

_LOCAL = re.compile(r"http://(127\.0\.0\.1|localhost|\[::1\]):([1-9][0-9]{0,4})/?", re.I | re.ASCII)


def _git_setting(url):
    # Finder launches may have no shell environment. Query only the matched proxy value.
    # Never load user config into the process which actually contacts the repository.
    home = os.environ.get("HOME")
    if not home or not os.path.isabs(home):
        return ""
    try:
        result = subprocess.run(
            ["git", "config", "--global", "--no-includes", "--get-urlmatch", "http.proxy", url],
            env={
                "PATH": os.defpath,
                "HOME": home,
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_TERMINAL_PROMPT": "0",
            },
            cwd=os.path.sep,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=2,
            check=False,
        )
        if result.returncode == 0:
            return result.stdout.decode("ascii").removesuffix("\n")
    except (OSError, subprocess.SubprocessError, UnicodeError):
        pass
    return ""


def local_proxy(host: str, *, git_url: str | None = None) -> tuple[str, int] | None:
    """Honor NO_PROXY before either lookup. No arbitrary proxy hosts, secrets or URL paths."""
    exception = os.environ.get("no_proxy", os.environ.get("NO_PROXY", ""))
    if proxy_bypass_environment(host, {"no": exception}) or proxy_bypass_environment(
        host + ":443", {"no": exception}
    ):
        return None
    raw = os.environ.get("https_proxy", os.environ.get("HTTPS_PROXY"))
    if raw is None and git_url:
        raw = _git_setting(git_url)
    match = _LOCAL.fullmatch(raw or "")
    if not match or int(match[2]) > 65535:
        return None
    address = match[1].lower().strip("[]")
    return ("127.0.0.1" if address == "localhost" else address, int(match[2]))
