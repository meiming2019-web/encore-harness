"""Launch the bundled monitor from an isolated, offline Python installation."""

import argparse
import fcntl
import getpass
import hashlib
import json
import os
import platform
import subprocess
import sys
import venv
import webbrowser
from importlib.metadata import version
from pathlib import Path

HERE = Path(__file__).resolve().parent
PARENT = Path.home() / "Library/Application Support"
SUPPORT = PARENT / "Encore Harness"
if not SUPPORT.exists() and (PARENT / "EvoHarness" / "runs").is_dir():
    SUPPORT = PARENT / "EvoHarness"


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def install(info, target):
    python = target / "bin/python"
    stamp = target / ".complete"
    target.parent.mkdir(parents=True, exist_ok=True)
    with (target.parent / ".install.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if python.is_file() and stamp.is_file():
            return
        print("Preparing the offline runtime. This only happens on first launch.", flush=True)
        wheels = [HERE / rel for rel in info["files"] if rel.endswith(".whl")]
        # Install to the final path so entry point shebangs remain valid.
        venv.EnvBuilder(with_pip=True).create(target)
        pip = [
            python,
            "-IB",
            "-m",
            "pip",
            "--isolated",
            "--disable-pip-version-check",
            "--no-cache-dir",
        ]
        env = {"PATH": os.environ["PATH"], "HOME": str(Path.home()), "PIP_CONFIG_FILE": os.devnull}
        subprocess.run(
            [
                *pip,
                "install",
                "--quiet",
                "--no-index",
                "--no-compile",
                "--no-deps",
                "--no-warn-script-location",
                *wheels,
            ],
            check=True,
            env=env,
        )
        subprocess.run([*pip, "check"], check=True, env=env)
        stamp.touch()


def docker(*args, timeout=20):
    env = {k: os.environ[k] for k in ("HOME", "PATH", "DOCKER_HOST") if k in os.environ}
    return subprocess.run(
        ["docker", *args],
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=timeout,
        text=True,
        check=False,
    )


def sandbox(info):
    if not os.environ.get("DOCKER_HOST"):
        for path in (
            Path("/var/run/docker.sock"),
            Path.home() / ".docker/run/docker.sock",
            Path.home() / ".colima/default/docker.sock",
        ):
            if path.is_socket():
                os.environ["DOCKER_HOST"] = "unix://" + str(path)
                break
    if not os.environ.get("DOCKER_HOST", "").startswith("unix:///"):
        raise RuntimeError("Start local Docker Desktop or Colima and reopen the launcher.")
    if docker("info", "--format", "{{.ServerVersion}}").returncode:
        raise RuntimeError("Local Docker is unavailable. Start it and reopen the launcher.")

    def installed():
        # Containerd and classic Docker expose different IDs for the same archive.
        for image in info["image_ids"]:
            if docker("image", "inspect", image).returncode == 0:
                return image
        return None

    image = installed()
    if not image:
        print("Importing the bundled Linux ARM64 sandbox into local Docker.", flush=True)
        result = docker("image", "load", "--input", HERE / "sandbox.tar", timeout=180)
        image = installed()
        if result.returncode or not image:
            raise RuntimeError("Docker could not import the sandbox. Check disk space and Docker.")
    result = docker(
        "run",
        "--rm",
        "--pull=never",
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        image,
        "sh",
        "-c",
        'python -c "import pytest" && node --version',
        timeout=45,
    )
    if result.returncode:
        raise RuntimeError("Docker could not run the offline sandbox. Check Linux ARM64 support.")
    os.environ["ENCORE_HARNESS_IMAGE"] = image


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true", help="Test local prerequisites and exit")
    group.add_argument("--replay", action="store_true", help="Ignore keys and skip Docker")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    if (
        sys.platform != "darwin"
        or platform.machine() != "arm64"
        or sys.version_info[:2] != (3, 12)
        or int(platform.mac_ver()[0].split(".")[0]) < 14
    ):
        sys.exit("Use macOS 14 or later on Apple Silicon with native Python 3.12.")
    manifest = HERE / "release.json"
    info = json.loads(manifest.read_text())
    target = SUPPORT / "runtime" / (info["version"] + "-" + checksum(manifest)[:16])
    if Path(sys.prefix).resolve() != target.resolve():
        for rel, digest in info["files"].items():
            path = HERE / rel
            if (
                not path.is_file()
                or not path.resolve().is_relative_to(HERE)
                or checksum(path) != digest
            ):
                sys.exit(f"Package check failed for {rel}. Extract a fresh copy of the ZIP.")
        install(info, target)
        python = str(target / "bin/python")
        os.execv(python, [python, "-IB", str(Path(__file__).resolve()), *sys.argv[1:]])

    if version("encore-harness") != info["version"] or version("mini-swe-agent") != info["mini"]:
        sys.exit("Unexpected runtime. See the repair instructions in README.md.")
    print(f"Encore Harness {info['version']} / mini-swe-agent {info['mini']}", flush=True)
    os.environ["MSWEA_GLOBAL_CONFIG_DIR"] = str(SUPPORT / "mini-config")
    os.environ["MSWEA_SILENT_STARTUP"] = "1"
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    run_dir = (
        os.getenv("ENCORE_HARNESS_RUN_DIR") or os.getenv("EVO_RUN_DIR") or str(SUPPORT / "runs")
    )
    os.environ["ENCORE_HARNESS_RUN_DIR"] = run_dir
    os.environ["EVO_RUN_DIR"] = run_dir  # Keep older local integrations on the same history.
    os.environ.pop("ENCORE_HARNESS_IMAGE", None)
    os.environ.pop("EVO_IMAGE", None)
    key = os.environ.pop("DEEPSEEK_API_KEY", "").strip()
    if not args.replay:
        try:
            subprocess.run(
                ["/usr/bin/git", "--version"], capture_output=True, timeout=15, check=True
            )
            sandbox(info)
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            if args.check:
                sys.exit(f"Check failed. Verify Git and Docker. {exc}")
            print(f"Live coding unavailable. Verify Git and Docker. {exc}", file=sys.stderr)
            args.replay = True

    # These modules capture the sandbox image and storage directory at import time.
    from encore_harness.web import Handler, Monitor, ThreadingHTTPServer

    if args.check:
        assert set(Monitor().status()["sample_repos"]) == {"cachetools", "xmltodict"}
        print("OK: bundled UI, examples, Git, Docker, Python, pytest and Node. No model calls.")
        return
    if not args.replay and not key and sys.stdin.isatty():
        key = getpass.getpass(
            "DeepSeek key for this session (hidden, Enter for replay only): "
        ).strip()
    if key and not args.replay:
        os.environ["DEEPSEEK_API_KEY"] = key
        print("Live mode available. Review each request and its spending cap in the browser.")
    else:
        print("Replay only. Reopen with Docker and a DeepSeek key for live tasks.")
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.monitor = Monitor()
        url = f"http://127.0.0.1:{server.server_port}/?new=1"
        print(f"Open {url}\nKeep this window open. Press Ctrl+C after the run to stop.", flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    os.umask(0o077)
    main()
