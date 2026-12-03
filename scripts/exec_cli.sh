#!/usr/bin/env bash
# Started by supervise.py; not for direct use. Waits for "go" on stdin (by then the
# supervisor has put this process in its Job Object on Windows), then replaces itself
# with the CLI. bash runs the CLI, as spawn.sh would, so npm sh-shims and .cmd-less
# launchers resolve the same way. The argv arrives NUL-delimited: no quoting layer.
# $1: NUL-delimited argv file. $2: file for the CLI's stdin, empty for /dev/null
# (MSYS rewrites a literal /dev/null to "nul" on its way through native Python).
# EOF instead of "go" means the supervisor died before the hand-over: do not start the CLI.
IFS= read -r go || exit 143
[[ "$go" == go ]] || exit 143
CMD=()
while IFS= read -r -d '' arg; do CMD+=("$arg"); done <"$1"
[[ ${#CMD[@]} -gt 0 ]] || exit 2
exec "${CMD[@]}" <"${2:-/dev/null}"
