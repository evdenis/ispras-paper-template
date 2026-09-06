#!/bin/sh
# pre-commit entry point for the watermarks-remover check.
#
# Upstream's .pre-commit-hooks.yaml cannot be consumed as a remote repo: its
# hooks are `language: system` with a relative entry
# ("python3 service/scripts/check_staged.py"), and pre-commit resolves a
# relative entry against the hook repository only for `language: script`. A
# remote `system` hook therefore runs from *this* repository's root and cannot
# find its own script. We call the pinned submodule directly instead; the
# gitlink is the version pin.
set -eu

repo_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
wmr_dir=${WMR_DIR:-$repo_root/lib/watermarks-remover}
case $wmr_dir in /*) ;; *) wmr_dir="$repo_root/$wmr_dir" ;; esac
script="$wmr_dir/service/scripts/check_staged.py"

if [ ! -f "$script" ]; then
	echo "Error: watermarks-remover submodule not initialized. Run 'make setup'." >&2
	exit 1
fi

exec "${PYTHON:-python3}" "$script" "$@"
