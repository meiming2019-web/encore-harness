"""Start a private local workbench from a source archive or checkout."""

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


def sandbox():
    if not os.environ.get("DOCKER_HOST"):
        for socket in (
            Path("/var/run/docker.sock"),
            Path.home() / ".docker/run/docker.sock",
            Path.home() / ".colima/default/docker.sock",
        ):
            if socket.is_socket():
                os.environ["DOCKER_HOST"] = "unix://" + str(socket)
                break
    if not os.environ.get("DOCKER_HOST", "").startswith("unix:///"):
        sys.exit("Start local Docker or specify a local unix:/// Docker socket. Try --replay.")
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
    image = os.environ.get("EVO_IMAGE") or f"evoharness-lab:source-{arch}-{revision}"
    if not docker("image", "ls", "-q", image).stdout.strip():
        if os.environ.get("EVO_IMAGE"):
            # Image IDs are valid with inspect even if they have no local tag.
            docker("image", "inspect", image)
        else:
            print(f"Preparing the local {arch} Python sandbox for the first time.", flush=True)
            with tempfile.TemporaryDirectory(prefix="evo-build-") as context:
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
    os.environ["EVO_IMAGE"] = image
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
    support = (
        Path.home() / "Library/Application Support/EvoHarness"
        if sys.platform == "darwin"
        else Path.home() / ".local/share/evoharness"
    )
    os.environ.setdefault("EVO_RUN_DIR", str(support / "runs"))
    os.environ["MSWEA_GLOBAL_CONFIG_DIR"] = str(support / "mini-config")
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    os.environ["MSWEA_SILENT_STARTUP"] = "1"
    from evostream.web import Handler, Monitor, ThreadingHTTPServer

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
        print(f"Open {url}\nKeep this window open. Press Ctrl+C after the run to stop.", flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
