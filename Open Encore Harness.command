#!/bin/sh
# Portable entry point for the source tree. Keep provider keys out of the installer.
set -eu
umask 077
cd "$(dirname "$0")"
PATH="$PATH:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/Applications/Docker.app/Contents/Resources/bin"
export PATH PYTHON_DOTENV_DISABLED=1 MSWEA_SILENT_STARTUP=1
unset PYTHONHOME PYTHONPATH VIRTUAL_ENV
if [ ! -x .venv/bin/python ] || ! .venv/bin/python -IB -c '
import tomllib
from importlib.metadata import version
from pathlib import Path
import encore_harness
assert Path(encore_harness.__file__).resolve().parent == Path("encore_harness").resolve()
with open("pyproject.toml", "rb") as metadata:
    assert version("encore-harness") == tomllib.load(metadata)["project"]["version"]
assert version("mini-swe-agent") == "2.4.6"
' >/dev/null 2>&1; then
    if ! command -v uv >/dev/null 2>&1; then
        echo "Install uv from https://docs.astral.sh/uv/ and run this launcher again." >&2
        exit 1
    fi
    (
        unset DEEPSEEK_API_KEY OPENAI_API_KEY
        if [ ! -x .venv/bin/python ]; then
            uv venv --python 3.12 .venv
        fi
        uv pip install --python .venv/bin/python -e .
    )
fi
exec .venv/bin/python -IB scripts/workbench.py "$@"
