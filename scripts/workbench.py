"""Start the local Encore Harness workbench from source."""

import argparse
import getpass
import hashlib
import os
import subprocess
import sys
import tempfile
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def local_docker_host():
    """Prefer an explicit local endpoint, then Docker's selected context."""
    host = os.environ.get("DOCKER_HOST")
    if not host:
        # A stopped desktop engine may leave a socket alongside the active one.
        # Context inspection reads local Docker metadata and needs no provider keys.
        keys = ("HOME", "PATH", "DOCKER_CONFIG", "DOCKER_CONTEXT")
        context = subprocess.run(
            ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
            env={k: os.environ[k] for k in keys if k in os.environ},
            capture_output=True,
            text=True,
            timeout=10,
        )
        if context.returncode == 0:
            host = context.stdout.strip()
        elif not os.environ.get("DOCKER_CONTEXT"):
            # Older clients may not support context inspection.
            for socket in (
                Path("/var/run/docker.sock"),
                Path.home() / ".docker/run/docker.sock",
                Path.home() / ".colima/default/docker.sock",
            ):
                if socket.is_socket():
                    return "unix://" + str(socket)
    if not host or not host.startswith("unix:///"):
        sys.exit(
            "Select a local Docker context or set DOCKER_HOST to a unix:/// socket. Try --replay."
        )
    return host


def sandbox():
    os.environ["DOCKER_HOST"] = local_docker_host()
    env = {key: os.environ[key] for key in ("HOME", "PATH", "DOCKER_HOST")}

    def docker(*command, check=True, timeout=30):
        return subprocess.run(
            ["docker", *command],
            env=env,
            check=check,
            text=True,
            stdout=subprocess.PIPE,
            timeout=timeout,
        )

    machine = docker("info", "--format", "{{.OSType}}/{{.Architecture}}").stdout.strip()
    arch = {
        "linux/x86_64": "amd64",
        "linux/amd64": "amd64",
        "linux/aarch64": "arm64",
        "linux/arm64": "arm64",
    }.get(machine)
    if not arch:
        sys.exit("Use a local Linux Docker engine on amd64 or arm64.")
    files = [ROOT / "scripts" / name for name in ("Dockerfile", "prepare_deps.py")]
    revision = hashlib.sha256(b"".join(f.read_bytes() for f in files)).hexdigest()[:12]
    configured = os.environ.get("ENCORE_HARNESS_IMAGE") or os.environ.get("EVO_IMAGE")
    image = configured or f"encore-harness:source-{arch}-{revision}"
    if not docker("image", "ls", "-q", image).stdout.strip():
        if configured:
            # Image IDs are valid with inspect even if they have no local tag.
            docker("image", "inspect", image)
        else:
            print(f"Preparing the local {arch} Python sandbox for the first time.", flush=True)
            with tempfile.TemporaryDirectory(prefix="encore-harness-build-") as context:
                subprocess.run(
                    [sys.executable, "-IB", str(files[1]), "--arch", arch, "--output", context],
                    check=True,
                )
                docker(
                    "build",
                    "--platform",
                    "linux/" + arch,
                    "--network=none",
                    "-t",
                    image,
                    context,
                    timeout=600,
                )
    docker(
        "run",
        "--rm",
        "--pull=never",
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--user=65534:65534",
        image,
        "bash",
        "-c",
        'python -c "import pytest, yaml, markupsafe"',
    )
    os.environ["ENCORE_HARNESS_IMAGE"] = image
    print(f"Sandbox ready: {image}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true", help="Prepare and check Docker, then exit")
    modes.add_argument("--replay", action="store_true", help="Ignore API keys and skip Docker")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--example", action="store_true")
    args = parser.parse_args()
    key = os.environ.pop("DEEPSEEK_API_KEY", "").strip()
    if args.replay or args.check:
        key = ""
    elif not key and sys.stdin.isatty():
        key = getpass.getpass("DeepSeek key (hidden, Enter for free replay): ").strip()
    if args.check or key:
        try:
            subprocess.run(["git", "--version"], env={"PATH": os.defpath}, check=True, timeout=15)
            sandbox()
        except (OSError, subprocess.SubprocessError) as error:
            sys.exit(f"Check Git, uv and local Docker. {error}\nUse --replay for free playback.")
    if sys.platform == "darwin":
        parent = Path.home() / "Library/Application Support"
        support, previous = parent / "Encore Harness", parent / "EvoHarness"
    else:
        parent = Path.home() / ".local/share"
        support, previous = parent / "encore-harness", parent / "evoharness"
    if not support.exists() and (previous / "runs").is_dir():
        support = previous
    run_dir = (
        os.getenv("ENCORE_HARNESS_RUN_DIR") or os.getenv("EVO_RUN_DIR") or str(support / "runs")
    )
    os.environ["ENCORE_HARNESS_RUN_DIR"] = run_dir
    os.environ["EVO_RUN_DIR"] = run_dir  # Keep older local integrations on the same history.
    os.environ["MSWEA_GLOBAL_CONFIG_DIR"] = str(support / "mini-config")
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    os.environ["MSWEA_SILENT_STARTUP"] = "1"
    from encore_harness.web import Handler, Monitor, ThreadingHTTPServer

    if args.check:
        if set(Monitor().status()["sample_repos"]) != {"cachetools", "xmltodict"}:
            sys.exit("Missing samples. Extract the complete source archive.")
        print("Ready: monitor, Mini, examples, Git and offline sandbox. No model calls.")
        return
    if key:
        os.environ["DEEPSEEK_API_KEY"] = key
    else:
        print("Replay mode. No API key enabled.")
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.monitor = Monitor()
        query = "example=1" if args.example else "new=1"
        url = f"http://127.0.0.1:{server.server_port}/?{query}"
        print(
            f"Encore Harness\nOpen {url}\nKeep this window open. Press Ctrl+C after the run to stop.",
            flush=True,
        )
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
