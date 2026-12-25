#!/bin/zsh
# Unpacked macOS release only. Never submit work on startup.
set -eu
umask 077
export PATH="/opt/homebrew/bin:/usr/local/bin:/Library/Frameworks/Python.framework/Versions/3.12/bin:/Applications/Docker.app/Contents/Resources/bin:$PATH"
if ! command -v python3.12 >/dev/null; then
  echo "Install Python 3.12 for macOS from https://www.python.org/downloads/macos/ and reopen this file." >&2
  exit 1
fi
exec python3.12 -IB "${0:A:h}/runtime/launch.py" "$@"
