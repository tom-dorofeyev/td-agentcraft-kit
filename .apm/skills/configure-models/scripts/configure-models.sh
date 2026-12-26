#!/usr/bin/env bash
set -eu

if ! command -v python3 >/dev/null 2>&1; then
    printf '%s\n' 'configure-models requires Python 3.11 or later.' >&2
    exit 1
fi

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" >/dev/null && pwd)
exec python3 -B "$script_dir/configure_models.py"
