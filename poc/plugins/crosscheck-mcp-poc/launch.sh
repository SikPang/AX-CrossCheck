#!/bin/sh
set -eu

# GUI-launched plugin processes may not inherit a login shell's PATH.
PATH="${PATH:-/usr/bin:/bin}:/opt/homebrew/bin:/usr/local/bin:${HOME}/.local/bin"
export PATH

if ! command -v uv >/dev/null 2>&1; then
    echo "CrossCheck MCP: uv was not found in PATH or the standard installation locations." >&2
    exit 127
fi

exec uv run --offline --no-python-downloads --script "$1"
