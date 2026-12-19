#!/usr/bin/env bash
# Report whether each CLI is on PATH and logged in.
# --update runs that CLI's own update command.
# --project DIR checks whether each CLI works as a delegation target in DIR
# (readiness.py): [--live] [--trust-project] [--task ID]... [--self VENDOR] [--json].
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
PYTHON=""
for candidate in python python3 py; do
  if command -v "$candidate" >/dev/null && "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; then
    PYTHON="$candidate"
    break
  fi
done
[[ -n "$PYTHON" ]] || { echo "health.sh: Python 3.8+ is required" >&2; exit 2; }
# --live canaries run spawn.sh with this bash (Git Bash on Windows, not WSL's bash.exe).
DELEGATOR_BASH="${BASH:-bash}"
if command -v cygpath >/dev/null 2>&1; then DELEGATOR_BASH="$(cygpath -m "$DELEGATOR_BASH")"; fi
export DELEGATOR_BASH
exec "$PYTHON" "$ROOT/registry.py" health "$@"
