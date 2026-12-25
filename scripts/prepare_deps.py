"""Make the small offline Docker context using pinned dependencies."""

import argparse
import shutil
import subprocess
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arch", choices=("arm64", "amd64"), default="arm64")
    parser.add_argument("--output", type=Path, default=root / ".runs" / "image")
    args = parser.parse_args()
    build = args.output
    platform = "aarch64" if args.arch == "arm64" else "x86_64"
    build.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(root / "scripts/Dockerfile", build / "Dockerfile")
    packages = [
        "pytest==8.4.2",
        "pytest-mock==3.15.1",
        "pytest-asyncio==1.1.0",
        "hypothesis==6.122.3",
        "click==8.1.8",
        "mock==5.2.0",
        "python-dateutil==2.9.0.post0",
        "six==1.17.0",
        "pytz==2025.2",
        "typing-extensions==4.15.0",
        "decorator==5.2.1",
        "colorama==0.4.6",
        "tzdata==2025.2",
        "bracex==2.6",
        "toml==0.10.2",
        "mpmath==1.3.0",
        "jinja2==3.1.6",
        "markupsafe==3.0.2",
        "pluggy==1.6.0",
        "pytest-timeout==2.4.0",
        "execnet==2.1.1",
        "pytest-xdist==3.8.0",
        "pytest-doctestplus==1.5.0",
        "pytest-split==0.10.0",
        "pyyaml==6.0.2",
        "packaging==25.0",
        "pyparsing==3.2.3",
        "pretend==1.0.9",
        "wcwidth==0.2.13",
    ]
    subprocess.run(
        [
            "uv",
            "pip",
            "install",
            "--target",
            str(build / "deps"),
            "--python-version",
            "3.11",
            "--python-platform",
            f"{platform}-manylinux_2_28",
            "--link-mode=copy",
            "--only-binary=:all:",
            "--no-progress",
            *packages,
        ],
        check=True,
    )


if __name__ == "__main__":
    main()
