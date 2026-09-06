#!/bin/sh
# Claude Code PostToolUse hook: report AI/C2PA provenance marks in files the
# agent writes into this repository.
#
# Runs in "check" mode -- it reports to the model and leaves the file alone.
#
# It also rewrites one line of upstream's report. hook_written_file.py ends its
# stderr with "Strip them with `... clean_file.py <path> --in-place`, or set
# WATERMARKS_HOOK_MODE=clean ...". Both of those normalize exotic spaces and
# would rewrite the journal's deliberate NO-BREAK SPACEs to plain spaces --
# an initial or an abbreviation glued to what follows ("A.<NBSP>Solzhenitsyna",
# "d.<NBSP>25"), which the converter also inserts on its own. We replace that
# sentence with the safe equivalent so the model is not steered into it. If
# upstream ever rewords the line, nothing matches and the report passes through
# unchanged.
#
# Exits 0 silently when the watermarks-remover submodule is not initialized:
# this fires after every Write/Edit, so a fresh clone must not raise an error on
# each one.
set -eu

repo_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
wmr_dir=${WMR_DIR:-$repo_root/lib/watermarks-remover}
case $wmr_dir in /*) ;; *) wmr_dir="$repo_root/$wmr_dir" ;; esac
script="$wmr_dir/service/scripts/hook_written_file.py"

[ -f "$script" ] || exit 0

stderr_file=$(mktemp)
trap 'rm -f "$stderr_file"' EXIT

status=0
stdout_text=$("${PYTHON:-python3}" "$script" --mode check 2>"$stderr_file") || status=$?

# stdout is the PostToolUse JSON contract; pass it through untouched.
[ -n "$stdout_text" ] && printf '%s\n' "$stdout_text"

if [ -s "$stderr_file" ]; then
	# `make clean-marks` only ever cleans paper.md, so only point at it when
	# that is the file that tripped; otherwise name the safe command directly.
	if head -n 1 "$stderr_file" | grep -q "[ :]$repo_root/paper\.md "; then
		fix='Strip them with `make clean-marks`. Do not use `clean_file.py --in-place` or WATERMARKS_HOOK_MODE=clean: both rewrite the NO-BREAK SPACEs the journal typography needs.'
	else
		fix="Strip them with \`python3 $wmr_dir/service/scripts/clean_text.py <path> -o <path>.tmp --no-normalize-spaces && mv <path>.tmp <path>\`. Do not use \`clean_file.py --in-place\` or WATERMARKS_HOOK_MODE=clean: both rewrite the NO-BREAK SPACEs the journal typography needs."
	fi
	awk -v repl="$fix" '/^Strip them with /{print repl; next} {print}' "$stderr_file" >&2
fi

exit $status
