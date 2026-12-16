#!/usr/bin/env bash
# Usage: bash run_checks.sh <checks file> <out file>
#
# Runs each command in the checks file (one per line, blank lines skipped)
# from the current directory. Writes "### <command>", the last 200 lines of
# its output, and "exit=<code>" to the out file, prints one status line per
# command, and exits 1 if any command failed.
set -u
checks=$1
out=$2
: > "$out"
fail=0
while IFS= read -r cmd || [ -n "$cmd" ]; do
  [ -n "$cmd" ] || continue
  log=$(mktemp)
  # stdin from /dev/null so a command cannot eat the rest of the list.
  bash -c "$cmd" > "$log" 2>&1 < /dev/null
  rc=$?
  { printf '### %s\n' "$cmd"; tail -n 200 "$log"; printf 'exit=%s\n\n' "$rc"; } >> "$out"
  rm -f "$log"
  [ "$rc" = 0 ] || fail=1
  printf '%s: exit %s\n' "$cmd" "$rc"
done < "$checks"
exit "$fail"
