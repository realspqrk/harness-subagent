#!/usr/bin/env bash
# Delegate one task to a coding-agent CLI. Parents must invoke this file, not copy it.
# Usage: see usage() below.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: spawn.sh [--backend claude|codex|grok|agy|muse] --model NAME \
                --project DIR --run DIR [--effort TOKEN] [--image PATH]...
                [--resume-id UUID] [--trust-project] [--read-only]
                [--tag TOKEN] [--loop TOKEN] [--round N] [--timeout SECONDS]
                [--no-limit-wait] [--limit-retry] [--dry-run] [--help]

--model accepts a spoken name from references/models.md or a CLI model id.
--backend is optional when that name belongs to one CLI.
--image attaches a file for codex only; other CLIs refuse it.
--trust-project trusts the project folder. Off by default; the parent passes it for
its own session workspace. grok: --trust, loads AGENTS.md, skills and hooks, and is
saved to ~/.grok/trusted_folders.toml. codex: --trust, loads the project's .codex/
config and MCP servers (MCP commands run outside the sandbox), and Codex saves it
for the folder. muse: --trust-workspace, this run only (also runs .muse hooks).
grok and codex trust persists for later runs, including runs without this flag.
No effect on claude, agy.
--read-only warns in last.md when the run changed the project's git status.
--no-limit-wait never waits for a usage-limit reset and never resumes: the first
limit is the result (health canaries use it).
--timeout stops the CLI's whole process tree after SECONDS (exit 124).
DELEGATOR_MAX_<CLI>=N (e.g. DELEGATOR_MAX_AGY=3) lets at most N
runs of that CLI work at once; others wait for a slot, up to
DELEGATOR_SLOT_WAIT seconds (default 3600), then exit 75.
--tag, --loop and --round label the run in the local ledger (scripts/runs.py).
Requires a non-empty $RUN/brief.md written by the parent.
Writes $RUN/stdout.md, prefers $RUN/report.md when it contains VERDICT,
normalizes into $RUN/last.md, and records $RUN/capture-status.txt
(ok|ok-report|usage-limit|no-verdict) and $RUN/status.json (failure_class,
retryable, reset_at, timing, tokens).
Exit 75: refused before launch, because this CLI and model are cooling off
after a usage limit with a stated reset, or no concurrency slot freed up.
Exit 143, 130, 129: cancelled by TERM, INT, HUP; status.json says cancelled.
A spawn.sh started with & from a non-interactive shell ignores INT (bash cannot
trap a signal ignored on entry): cancel it with TERM or HUP.
Python 3.8+ is required. Resume uses --resume-id and a new run directory; a run
directory that already holds a finished run is refused (exit 2).
A usage limit that is not a credit, spend, or billing block and resets within
24 hours waits once, then resumes that session, if the run saved session-id and
session.json, unless --no-limit-wait. A run that ended on another failure (a
safety refusal after a retried 429) never waits.
Do not pass --continue or --last.
EOF
}

die() { echo "spawn.sh: $*" >&2; exit 2; }

# Renamed from harness-subagent (v0.9.0): an old HARNESS_SUBAGENT_X still works as DELEGATOR_X.
# compgen -e lists exported names only, so a multi-line value elsewhere cannot fake one.
for old_name in $(compgen -e | grep -E '^HARNESS_SUBAGENT_[A-Z0-9_]+$' || true); do
  new_name="DELEGATOR_${old_name#HARNESS_SUBAGENT_}"
  eval "is_set=\${$new_name+x}"   # names match [A-Z0-9_] only; bash 3.2 has no ${!x+x}
  if [[ -z "$is_set" ]]; then export "$new_name=${!old_name}"; fi
done

need_val() {
  if [[ -z "${2-}" || "${2-}" == --* ]]; then
    die "missing value for $1"
  fi
}

ok_token() {
  [[ "$1" =~ ^[A-Za-z0-9._+-]+$ ]]
}

BACKEND=""
PROJECT=""
RUN=""
MODEL=""
EFFORT=""
RESUME_ID=""
DRY=0
TRUST=0
LIMIT_RETRY=0
NO_LIMIT_WAIT=0
READ_ONLY=0
TAG=""
LOOP=""
ROUND=""
TIMEOUT=""
IMAGES=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --backend) need_val "$1" "${2-}"; BACKEND="$2"; shift 2 ;;
    --project) need_val "$1" "${2-}"; PROJECT="$2"; shift 2 ;;
    --run) need_val "$1" "${2-}"; RUN="$2"; shift 2 ;;
    --model) need_val "$1" "${2-}"; MODEL="$2"; shift 2 ;;
    --effort) need_val "$1" "${2-}"; EFFORT="$2"; shift 2 ;;
    --resume-id) need_val "$1" "${2-}"; RESUME_ID="$2"; shift 2 ;;
    --image) need_val "$1" "${2-}"; IMAGES+=("$2"); shift 2 ;;
    --trust-project) TRUST=1; shift ;;
    --read-only) READ_ONLY=1; shift ;;
    --tag) need_val "$1" "${2-}"; TAG="$2"; shift 2 ;;
    --loop) need_val "$1" "${2-}"; LOOP="$2"; shift 2 ;;
    --round) need_val "$1" "${2-}"; ROUND="$2"; shift 2 ;;
    --timeout) need_val "$1" "${2-}"; TIMEOUT="$2"; shift 2 ;;
    --limit-retry) LIMIT_RETRY=1; shift ;;
    --no-limit-wait) NO_LIMIT_WAIT=1; shift ;;
    --dry-run) DRY=1; shift ;;
    --help|-h) usage; exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
done

[[ -n "$MODEL" ]] || die "missing --model"
[[ -n "$PROJECT" ]] || die "missing --project"
[[ -n "$RUN" ]] || die "missing --run"

[[ -d "$PROJECT" ]] || die "project dir not found: $PROJECT"
[[ -d "$RUN" ]] || die "run dir not found: $RUN"
PROJECT="$(cd "$PROJECT" && pwd -P)"
RUN="$(cd "$RUN" && pwd -P)"
# Git Bash prints %TEMP% as /tmp and drives as /c. MSYS rewrites such paths only
# when they are a whole argv entry, never inside prompt text, and a native Windows
# CLI reads /tmp/... as <current drive>:\tmp\... (2026-10-05: codex wrote D:\tmp
# while capture read %TEMP%). Use the mixed form C:/... everywhere: Git Bash,
# Windows CLIs, and the prompt resolve it to the same directory. No cygpath (Linux,
# macOS, WSL) keeps the POSIX path, which is what those CLIs read.
if command -v cygpath >/dev/null 2>&1; then
  PROJECT="$(cygpath -m "$PROJECT")"
  RUN="$(cygpath -m "$RUN")"
fi
BRIEF="$RUN/brief.md"
[[ -s "$BRIEF" ]] || die "brief.md missing or empty: $BRIEF"
# A rerun into a finished run dir overwrote the evidence of the first run (32 of 1,476 runs, 2026-12).
# Resume never needs it: session_capture.py refuses to resume inside the original run dir.
if [[ -f "$RUN/status.json" ]] && grep -Eq '"state": *"finished"' "$RUN/status.json"; then
  die "run dir already holds a finished run: $RUN. Use a new run dir for every spawn (copy session-id and session.json there to resume)."
fi

# L2 children must not re-enter this script (parent relaunch arrives with the var unset).
if [[ -n "${DELEGATOR_RUN-}" ]]; then
  die "nested spawn refused (already inside DELEGATOR_RUN=$DELEGATOR_RUN)"
fi
export DELEGATOR_RUN="$RUN"
# A child may still have the old harness-subagent install; it checks this name.
export HARNESS_SUBAGENT_RUN="$RUN"
# Official Claude knob: "1" disables nested Agent spawns in the child.
export CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1

if [[ -n "$EFFORT" ]] && ! ok_token "$EFFORT"; then
  die "invalid --effort (allowlisted charset A-Za-z0-9._+-)"
fi
for label in "$TAG" "$LOOP"; do
  if [[ -n "$label" ]] && ! ok_token "$label"; then die "invalid --tag or --loop (allowlisted charset A-Za-z0-9._+-)"; fi
done
if [[ -n "$ROUND" && ! "$ROUND" =~ ^[0-9]+$ ]]; then die "invalid --round (a whole number)"; fi
if [[ -n "$TIMEOUT" && ! "$TIMEOUT" =~ ^[1-9][0-9]*$ ]]; then die "invalid --timeout (whole seconds, at least 1)"; fi
if ((${#IMAGES[@]})); then
  for img in "${IMAGES[@]}"; do
    [[ -f "$img" ]] || die "image not found: $img"
  done
fi

LAST="$RUN/last.md"
STDOUT="$RUN/stdout.md"
REPORT="$RUN/report.md"
STATUS="$RUN/capture-status.txt"
ERR="$RUN/stderr.log"
EVENTS="$RUN/events.jsonl"
PROVIDER_ERRORS="$RUN/provider-errors.log"
DIAG="$RUN/capture-errors.log"
CMD=()

# Python 3.8+ is the checked JSON consumer (session_capture.py); no jq dependency. The first
# candidate that is 3.8 or later wins (an older python before a newer python3 is skipped).
PYTHON=""
for candidate in python python3 py; do
  if command -v "$candidate" >/dev/null && "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; then
    PYTHON="$candidate"; break
  fi
done

blocked_capture() {
  printf 'VERDICT — BLOCKED: %s\n\nEvidence: %s\n' "$1" "$2" >"$LAST"
  printf 'no-verdict\n' >"$STATUS"
  printf 'spawn.sh: %s: %s\n' "$1" "$2" >&2
}
if [[ -z "$PYTHON" ]]; then
  blocked_capture 'capture dependency unavailable' 'Python 3.8+ (python, python3 or py) is required for session.json and JSONL decoding; no provider launched.'
  exit 2
fi

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REG="$SCRIPT_DIR/registry.py"
RUNS="$SCRIPT_DIR/runs.py"
resolve_err="$RUN/resolve.err"
resolve_args=(resolve --model "$MODEL")
if [[ -n "$BACKEND" ]]; then
  resolve_args+=(--backend "$BACKEND")
fi
if ! resolved="$("$PYTHON" "$REG" "${resolve_args[@]}" 2>"$resolve_err")"; then
  die "$(tr -d '\r' < "$resolve_err")"
fi
BACKEND="$(printf '%s\n' "$resolved" | head -n 1 | tr -d '\r')"
MODEL="$(printf '%s\n' "$resolved" | tail -n 1 | tr -d '\r')"
if [[ -n "$EFFORT" ]]; then
  if ! "$PYTHON" "$REG" check-effort --backend "$BACKEND" --model "$MODEL" --effort "$EFFORT" 2>"$resolve_err"; then
    die "$(tr -d '\r' < "$resolve_err")"
  fi
fi
case "$BACKEND" in
  claude|codex|grok|agy|muse) ;;
  *) die "unknown backend: $BACKEND" ;;
esac
if ((${#IMAGES[@]})) && [[ "$BACKEND" != codex ]]; then
  die "--image is only supported for codex; name the image path in brief.md instead"
fi
MAX_VAR="DELEGATOR_MAX_$(printf '%s' "$BACKEND" | tr '[:lower:]' '[:upper:]')"
MAX_SLOTS="${!MAX_VAR-}"
SLOT_WAIT="${DELEGATOR_SLOT_WAIT-3600}"
if [[ -n "$MAX_SLOTS" && ! "$MAX_SLOTS" =~ ^[1-9][0-9]*$ ]]; then die "invalid $MAX_VAR (a whole number, at least 1)"; fi
if [[ ! "$SLOT_WAIT" =~ ^[0-9]+$ ]]; then die "invalid DELEGATOR_SLOT_WAIT (whole seconds)"; fi
# The supervisor (scripts/supervise.py) holds the slot, runs the wall clock, and ends
# the CLI's whole process tree with the run.
SUPERVISE=0
# Muse writes its report into the project: a cancel must end every writer (a launcher may hand
# the writing to a child) before spawn.sh collects that file, so Muse always runs supervised.
if [[ -n "$TIMEOUT" || -n "$MAX_SLOTS" || "${DELEGATOR_SUPERVISE-}" == 1 || "$BACKEND" == muse ]]; then SUPERVISE=1; fi

new_uuid() {
  local id
  id="$("$PYTHON" -c 'import uuid; print(uuid.uuid4())')" || return
  id="${id//$'\r'/}"
  [[ "$id" =~ ^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$ ]] || {
    echo 'spawn.sh: UUID source returned invalid identity' >&2; return 2;
  }
  printf '%s\n' "$id"
}

SESSION_PY="$SCRIPT_DIR/session_capture.py"
GROK_PROMPT_COPY=""
MUSE_REPORT=""
cleanup() {
  rm -f ${GROK_PROMPT_COPY:+"$GROK_PROMPT_COPY"}
  # A non-empty muse report that was not collected stays for the parent.
  if [[ -n "$MUSE_REPORT" && ! -s "$MUSE_REPORT" ]]; then rm -f "$MUSE_REPORT"; fi
}
trap cleanup EXIT
# Every hand-off file this run creates in the project, one path per line, so a caller
# (health --live) deletes exactly these and never another run's.
record_handoff() { printf '%s\n' "$1" >>"$RUN/handoff.txt"; }
session_data() {
  "$PYTHON" -u "$SESSION_PY" "$1" "$RUN" "$PROJECT" "$BACKEND" "$MODEL" "$EFFORT" "${SID-}" "${CLAUDE_CODE_SKIP_PROMPT_HISTORY+x}" "$RESUME_ID"
}

SID=""
if [[ -n "$RESUME_ID" ]]; then
  validation_error=''
  if validation_error="$(session_data validate 2>&1)"; then :; else
    printf '%s\n' "$validation_error" >>"$ERR"
    blocked_capture 'resume unavailable' "$validation_error; no provider launched."
    exit 2
  fi
elif [[ "$BACKEND" == claude || "$BACKEND" == grok || "$BACKEND" == muse ]]; then
  SID="$(new_uuid)"
fi

# Claude's final stdout is the last turn only. report.md is the durable result.
CLAUDE_REPORT_HINT="Write the complete report to report.md in the run directory ${RUN} before any cleanup. The first line is VERDICT followed by the result, in plain text."

# Muse's sandbox writes only inside the project; a write to the run dir stalled
# the run (1.4.6, 2026-10-12). It writes the report there and we collect it.
# One name per invocation, so stale or concurrent runs never swap reports.
REPORT_TARGET="$RUN/report.md"
if [[ "$BACKEND" == muse ]]; then
  REPORT_TARGET="$PROJECT/.delegate-report-$(new_uuid).md"
  # Only a real launch owns (and may delete) its hand-off file.
  if [[ "$DRY" -eq 0 ]]; then MUSE_REPORT="$REPORT_TARGET"; record_handoff "$MUSE_REPORT"; fi
fi
PROMPT_FILE="$RUN/prompt.md"
{
  cat "$BRIEF"
  # Headless grok ends the run at the first command that needs approval, often
  # after many minutes of work. Steer it to the file tools.
  if [[ "$BACKEND" == grok ]]; then
    printf '\n\nThis run is headless: a command that needs approval is refused and ends the run. Read and write files with your file tools, including report.md. Run only the commands the task needs. Do not download PDFs or other files. If a web page or a command needs approval, skip it and say so in the report.'
  fi
  printf '\n\nWrite report.md to %s before you exit. The first line is VERDICT followed by the result, in plain text.\n' "$REPORT_TARGET"
} >"$PROMPT_FILE"
if [[ "$BACKEND" == grok && "$DRY" -eq 0 ]]; then
  # One copy per run: parallel grok runs in one project must not share it.
  GROK_PROMPT_COPY="$PROJECT/.delegate-brief-$(new_uuid).md"
  record_handoff "$GROK_PROMPT_COPY"
  cp "$PROMPT_FILE" "$GROK_PROMPT_COPY"
  PROMPT_FILE="$GROK_PROMPT_COPY"
fi

case "$BACKEND" in
  claude)
    CMD=(claude -p --permission-mode auto --tools "Bash,Read,Edit,Write,Glob,Grep"
      --output-format json --model "$MODEL"
      --add-dir "$RUN"
      --append-system-prompt "$CLAUDE_REPORT_HINT")
    if [[ -n "$EFFORT" ]]; then CMD+=(--effort "$EFFORT"); fi
    if [[ -n "$RESUME_ID" ]]; then CMD+=(--resume "$RESUME_ID"); else CMD+=(--session-id "$SID"); fi
    ;;
  codex)
    # --approve-for-me is the unattended path. Do not also pass --sandbox.
    # This CLI rejects the pair (0.147).
    CMD=(codex exec --approve-for-me -C "$PROJECT")
    if [[ -n "$RESUME_ID" ]]; then CMD+=(resume); fi
    CMD+=(-m "$MODEL")
    if [[ -n "$EFFORT" ]]; then CMD+=(-c "model_reasoning_effort=$EFFORT"); fi
    CMD+=(--skip-git-repo-check --json)
    # Since 0.169 Codex skips a project's .codex/ config and MCP servers until it is
    # trusted (AGENTS.md still loads). --trust persists, like Grok's.
    if [[ "$TRUST" -eq 1 ]]; then CMD+=(--trust); fi
    if ((${#IMAGES[@]})); then
      for img in "${IMAGES[@]}"; do
        CMD+=(-i "$img")
      done
    fi
    CMD+=(-o "$STDOUT")
    if [[ -n "$RESUME_ID" ]]; then CMD+=("$RESUME_ID"); fi
    CMD+=(-)
    ;;
  grok)
    CMD=(grok --permission-mode auto -m "$MODEL"
      --cwd "$PROJECT" --prompt-file "$PROMPT_FILE" --output-format plain)
    if [[ -n "$EFFORT" ]]; then CMD+=(--effort "$EFFORT"); fi
    # Grok saves --trust to ~/.grok/trusted_folders.toml; it is not per run.
    if [[ "$TRUST" -eq 1 ]]; then CMD+=(--trust); fi
    if [[ -n "$RESUME_ID" ]]; then CMD+=(--resume "$RESUME_ID"); else CMD+=(--session-id "$SID"); fi
    ;;
  agy)
    # Do not pass --add-dir. On 2026-08-31 that made the run dir the workspace
    # and the app was written there instead of --project.
    # agy stops itself after --print-timeout; a longer --timeout must lift it.
    agy_print_timeout=15m
    if [[ -n "$TIMEOUT" && "$TIMEOUT" -gt 900 ]]; then agy_print_timeout="$(( (TIMEOUT + 59) / 60 + 1 ))m"; fi
    CMD=(agy --output-format stream-json
      --print-timeout "$agy_print_timeout" --disable-slash-commands --mode accept-edits
      --dangerously-skip-permissions --model "$MODEL")
    if [[ -n "$EFFORT" ]]; then CMD+=(--effort "$EFFORT"); fi
    if [[ -n "$RESUME_ID" ]]; then CMD+=(--conversation "$RESUME_ID"); fi
    ;;
  muse)
    # Windows ships only muse.cmd, a wrapper around a PowerShell launcher.
    # cmd.exe splits arguments on & and ^, so call the launcher directly.
    CMD=(muse)
    # Only under Git Bash (cygpath): POSIX bash cannot run a batch file, so there muse stays missing.
    if ! command -v muse >/dev/null 2>&1 && command -v muse.cmd >/dev/null 2>&1 && command -v cygpath >/dev/null 2>&1; then
      launcher="$(dirname "$(command -v muse.cmd)")/.muse-launcher.ps1"
      if [[ -f "$launcher" ]]; then
        CMD=(powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$(cygpath -w "$launcher")")
      else
        CMD=(muse.cmd)
      fi
    fi
    # --disable-approval keeps the sandbox; Meta reserves --yolo for disposable
    # containers. --trust-workspace only on request: it also runs the repo's
    # .muse hooks, outside the sandbox. --session-id preassigns and resumes.
    CMD+=(exec --disable-approval --model "$MODEL"
      --prompt-file "$PROMPT_FILE" --session-id "${RESUME_ID:-$SID}")
    if [[ -n "$EFFORT" ]]; then CMD+=(--effort "$EFFORT"); fi
    if [[ "$TRUST" -eq 1 ]]; then CMD+=(--trust-workspace); fi
    ;;
esac

# A VERDICT line: plain, bold, or VERDICT:. POSIX ERE without intervals (mawk 1.3.4 has none);
# the bracket holds a literal CR, so a CRLF line that is only VERDICT still counts.
VERDICT_RE="^[*]?[*]?VERDICT([: —–"$'\r'"-]|\$)"
has_verdict() {
  [[ -s "$1" ]] && grep -qE "$VERDICT_RE" "$1"
}

# Drop preamble so last.md starts at VERDICT when present. Accept **VERDICT / VERDICT:.
normalize_verdict() {
  local f="$1" tmp first
  [[ -s "$f" ]] || return 0
  # Unwrap a leading markdown-bold VERDICT line.
  tmp="${f}.unwrap.$$"
  sed -E '1,/[^[:space:]]/ { s/^\*\*[[:space:]]*(VERDICT)/\1/; s/(VERDICT[^*:]*)\*\*/\1/; }' "$f" >"$tmp" || cp "$f" "$tmp"
  mv "$tmp" "$f"

  first="$(awk 'NF { print; exit }' "$f" || true)"
  case "$first" in
    VERDICT|"VERDICT —"*|VERDICT—*|VERDICT\ -*|VERDICT:*) return 0 ;;
  esac
  has_verdict "$f" || return 0
  tmp="${f}.norm.$$"
  VERDICT_RE="$VERDICT_RE" awk 'BEGIN{p=0; re=ENVIRON["VERDICT_RE"]} $0 ~ re {p=1} p{print}' "$f" >"$tmp" || :
  # Unwrap bold on the first kept line if still present.
  sed -E '1s/^\*\*[[:space:]]*(VERDICT)/\1/;1s/(VERDICT[^*:]*)\*\*/\1/' "$tmp" >"${tmp}.2" || :
  # An awk or sed that disagrees with grep must not turn a report into nothing.
  if [[ -s "${tmp}.2" ]]; then mv "${tmp}.2" "$f"; fi
  rm -f "$tmp" "${tmp}.2"
}

# Usage/rate-limit text is not a report — synthesize a blocked VERDICT.
detect_usage_limit() {
  local f="$1" source evidence='' sources=() hits
  has_verdict "$f" && return 0
  for source in "$STDOUT" "$ERR" "$PROVIDER_ERRORS" "$f"; do
    [[ -s "$source" ]] || continue
    if [[ "$source" == "$f" && -s "$STDOUT" ]]; then continue; fi
    sources+=("$source")
  done
  ((${#sources[@]})) || return 0
  # One pattern set for spawn.sh and the wait decision: registry.py LIMIT.
  hits="$("$PYTHON" "$REG" limit-evidence --prose "$STDOUT" --terminal "$RUN/terminal-error.log" "${sources[@]}")" || {
    # Never leave the run unfinished over the quote: the decision below still reads the files.
    printf '\n\nWARNING (spawn.sh): the limit-evidence check failed (exit %s), so no limit evidence is quoted here. Read stderr.log.\n' "$?" >>"$f"
    echo "spawn.sh: warning: limit-evidence check failed" >&2
    return 0
  }
  while IFS= read -r source; do
    source="${source%$'\r'}"
    [[ -n "$source" ]] || continue
    evidence+=$'\n--- '"${source##*/}"$' ---\n'"$(cat "$source")"$'\n'
  done <<<"$hits"
  [[ -n "$evidence" ]] || return 0
  printf '%s\n' \
    'VERDICT — BLOCKED: usage/rate limit' \
    '' \
    'UNVERIFIED — Child returned limit evidence, not a completed report. While spawn.sh is still running, it may be waiting to resume this session once (known reset within 24 hours, no credit, spend, or billing block, saved session). Once spawn.sh has exited: Never try other models on this CLI. If the user named this CLI or model, stop and ask the user; otherwise run route.py pick again with --skip <this CLI> and spawn its pick fresh. Do not invent a reset time.' \
    "$evidence" >"$f"
  printf 'usage-limit\n' >"$STATUS"
}

# Prefer durable report.md (survives Claude cleanup turns) over final stdout.
# Windows CLIs may write a UTF-8 BOM, which hides a first-line VERDICT (codex, 2026-11-03).
strip_bom() {
  [[ -s "$1" ]] || return 0
  LC_ALL=C sed $'1s/^\xef\xbb\xbf//' "$1" >"$1.bom.$$" && mv -f "$1.bom.$$" "$1"
}

finalize_capture() {
  strip_bom "$REPORT"
  strip_bom "$STDOUT"
  if has_verdict "$REPORT"; then
    cp "$REPORT" "$LAST"
  elif [[ -s "$STDOUT" ]]; then
    cp "$STDOUT" "$LAST"
  elif [[ ! -s "$LAST" ]]; then
    : >"$LAST"
  fi
  : >"$STATUS"
  normalize_verdict "$LAST"
  detect_usage_limit "$LAST"
  if grep -qx 'usage-limit' "$STATUS"; then return 0; fi
  if has_verdict "$LAST"; then
    if has_verdict "$REPORT"; then
      printf 'ok-report\n' >"$STATUS"
    else
      printf 'ok\n' >"$STATUS"
    fi
  else
    printf 'no-verdict\n' >"$STATUS"
  fi
}

# An untrusted grok/muse child skips the project's AGENTS.md, skills and hooks,
# yet still reports (2026-11-02). Flag it below the report; the status stays.
TRUST_STATE=""   # "", untrusted, or unknown
warn_untrusted() {
  if [[ "$BACKEND" == muse ]] && grep -q 'workspace is untrusted' "$ERR" 2>/dev/null; then TRUST_STATE=untrusted; fi
  local what
  case "$TRUST_STATE" in
    untrusted) what="ran with $PROJECT untrusted, so it skipped" ;;
    unknown) what="could not confirm trust for $PROJECT (grok inspect failed), so it may have skipped" ;;
    *) return 0 ;;
  esac
  printf '\n\nWARNING (spawn.sh): %s %s the project AGENTS.md, skills and hooks. Rerun with --trust-project only if the SKILL.md trust rule covers this project (grok saves the trust).\n' \
    "$BACKEND" "$what" >>"$LAST"
  echo "spawn.sh: warning: $BACKEND $what project rules" >&2
}

if [[ "$DRY" -eq 1 ]]; then
  printf 'cd %q &&' "$PROJECT"
  printf ' %q' "${CMD[@]}"
  case "$BACKEND" in
    claude) printf ' < %q > %q 2> %q' "$PROMPT_FILE" "$RUN/claude.json" "$ERR" ;;
    codex) printf ' < %q > %q 2> %q' "$PROMPT_FILE" "$EVENTS" "$ERR" ;;
    grok|muse) printf ' < /dev/null > %q 2> %q' "$STDOUT" "$ERR" ;;
    agy) printf ' -p "$(cat %q)" < /dev/null > %q 2> %q' "$PROMPT_FILE" "$EVENTS" "$ERR" ;;
  esac
  printf '\n'
  exit 0
fi

cd "$PROJECT"
# status.json, the cool-off check and the local ledger (scripts/runs.py).
start_args=(start --run "$RUN" --backend "$BACKEND" --model "$MODEL" --project "$PROJECT" --pid "$$")
# Git Bash: $$ is an MSYS pid; runs.py active checks liveness with the Windows one.
if [[ -r "/proc/$$/winpid" ]]; then start_args+=(--winpid "$(tr -d '\r\n' <"/proc/$$/winpid")"); fi
if [[ -n "$TIMEOUT" ]]; then start_args+=(--timeout "$TIMEOUT"); fi
if [[ -n "$EFFORT" ]]; then start_args+=(--effort "$EFFORT"); fi
if [[ -n "$RESUME_ID" ]]; then start_args+=(--resume-id "$RESUME_ID"); fi
if [[ -n "$TAG" ]]; then start_args+=(--tag "$TAG"); fi
if [[ -n "$LOOP" ]]; then start_args+=(--loop "$LOOP"); fi
if [[ -n "$ROUND" ]]; then start_args+=(--round "$ROUND"); fi
if [[ "$LIMIT_RETRY" -eq 1 ]]; then start_args+=(--limit-retry); fi
if [[ "$READ_ONLY" -eq 1 ]]; then start_args+=(--read-only); fi
if [[ -n "$MAX_SLOTS" ]]; then start_args+=(--slot-wait "$SLOT_WAIT"); fi
start_ec=0
"$PYTHON" "$RUNS" "${start_args[@]}" || start_ec=$?
if [[ "$start_ec" -eq 3 ]]; then
  exit 75
elif [[ "$start_ec" -ne 0 ]]; then
  echo "spawn.sh: warning: run state unavailable (runs.py start exit $start_ec); the run is not in the ledger" >&2
fi
FINISHED=0
runs_finish() {
  FINISHED=1
  "$PYTHON" "$RUNS" finish --run "$RUN" --exit "$1" --reason "${2-}" >/dev/null ||
    echo "spawn.sh: warning: runs.py finish failed; status.json may be incomplete" >&2
}
# Muse writes its report in the project (see REPORT_TARGET). Publish only a complete copy;
# delete the source only after that.
handoff_failed=0
collect_muse_report() {
  if [[ -n "$MUSE_REPORT" && -s "$MUSE_REPORT" ]]; then
    if cp -f "$MUSE_REPORT" "$REPORT.part" 2>/dev/null && mv -f "$REPORT.part" "$REPORT" 2>/dev/null; then
      rm -f "$MUSE_REPORT"
    else
      rm -f "$REPORT.part" 2>/dev/null || true
      handoff_failed=1
    fi
  fi
}
# Short checks around the run (grok inspect, grok's login check) get a hard wall clock:
# TERM at the deadline, KILL 2 s later. PROBE_PID lets the signal trap stop one at once.
PROBE_PID=""
PROBE_TIMEOUT="${DELEGATOR_PROBE_TIMEOUT-30}"
if [[ ! "$PROBE_TIMEOUT" =~ ^[1-9][0-9]*$ ]]; then PROBE_TIMEOUT=30; fi
bounded_probe() {  # OUT SECONDS CMD...: CMD's exit code, 124 when it ran past SECONDS
  local out="$1" secs="$2" i ec=0 wec=0
  shift 2
  "$@" >"$out" 2>&1 </dev/null & PROBE_PID=$!
  for ((i = 0; i < secs * 5; i++)); do kill -0 "$PROBE_PID" 2>/dev/null || break; sleep 0.2; done
  if kill -0 "$PROBE_PID" 2>/dev/null; then
    ec=124
    kill -TERM "$PROBE_PID" 2>/dev/null || true
    for ((i = 0; i < 10; i++)); do kill -0 "$PROBE_PID" 2>/dev/null || break; sleep 0.2; done
    kill -KILL "$PROBE_PID" 2>/dev/null || true
  fi
  wait "$PROBE_PID" 2>/dev/null || wec=$?
  PROBE_PID=""
  if [[ "$ec" -eq 0 ]]; then ec="$wec"; fi
  return "$ec"
}
# A parent that cancels the spawn with TERM, INT or HUP gets a finished ledger row (18 runs
# stayed "running" for good, 2026-12). The CLI runs in the background (STEP_PID) so the
# signal is handled at once. The trap stops the CLI before it reads anything the CLI wrote:
# a supervised tree ends when supervise.py sees cancel.flag (it then writes supervise.json
# with the slot wait); an unsupervised step is the CLI itself (exec in run_cli) and gets
# TERM. Its own children may live on. SIGKILL cannot be trapped: runs.py active marks such
# rows stale and runs.py gc closes them.
STEP_PID=""
stop_step() {
  local i
  : >"$RUN/cancel.flag" 2>/dev/null || true
  if [[ "$SUPERVISE" -eq 0 ]]; then kill -TERM "$STEP_PID" 2>/dev/null || true; fi
  for ((i = 0; i < 75; i++)); do kill -0 "$STEP_PID" 2>/dev/null || break; sleep 0.2; done
  if kill -0 "$STEP_PID" 2>/dev/null; then kill -KILL "$STEP_PID" 2>/dev/null || true; fi
  wait "$STEP_PID" 2>/dev/null || true
  STEP_PID=""
}
on_signal() {
  trap '' TERM INT HUP
  if [[ -n "$PROBE_PID" ]]; then kill -KILL "$PROBE_PID" 2>/dev/null || true; fi
  if [[ -n "$STEP_PID" ]]; then stop_step; fi
  if [[ "$FINISHED" -eq 0 ]]; then
    collect_muse_report || true
    finalize_capture || true
    if [[ "$handoff_failed" -eq 1 ]]; then
      printf '\n\nWARNING (spawn.sh): the report hand-off failed; the report of the child stays at %s.\n' "$MUSE_REPORT" >>"$LAST"
    fi
    printf '\n\nWARNING (spawn.sh): cancelled by %s before the CLI finished. Any report above is partial.\n' "$2" >>"$LAST"
    runs_finish "$1" cancelled
  fi
  exit "$1"
}
trap 'on_signal 143 SIGTERM' TERM
trap 'on_signal 130 SIGINT' INT
trap 'on_signal 129 SIGHUP' HUP
# claude -p --output-format json: the answer is .result; usage feeds the ledger.
claude_text() {
  "$PYTHON" - "$RUN/claude.json" "$STDOUT" <<'PY' || cp -f "$RUN/claude.json" "$STDOUT"
import json, sys
raw = open(sys.argv[1], "rb").read()
try:
    data = json.loads(raw.decode("utf-8"))
    text = data.get("result") if isinstance(data, dict) else None
except ValueError:
    text = None
# Not JSON (a crash or limit text): keep the raw bytes for capture.
open(sys.argv[2], "wb").write(text.encode("utf-8") if isinstance(text, str) and text.strip() else raw)
PY
}
# Both save the trust for later runs, which then load the project's config without --trust-project.
if [[ "$TRUST" -eq 1 && "$BACKEND" == grok ]]; then
  echo "spawn.sh: grok --trust saves $PROJECT to ~/.grok/trusted_folders.toml" >&2
elif [[ "$TRUST" -eq 1 && "$BACKEND" == codex ]]; then
  echo "spawn.sh: codex --trust saves trust for $PROJECT in Codex's config: later codex runs load its .codex/ config and MCP servers too" >&2
fi
# Grok prints nothing when it skips rules; ask it before the run, within PROBE_TIMEOUT.
if [[ "$BACKEND" == grok && "$TRUST" -eq 0 ]]; then
  TRUST_STATE=unknown
  if bounded_probe "$RUN/trust-check.json" "$PROBE_TIMEOUT" grok inspect --json; then
    TRUST_STATE="$("$PYTHON" -c 'import json, sys
text = open(sys.argv[1], encoding="utf-8", errors="replace").read()
try:
    t = json.loads(text[text.index("{"):text.rindex("}") + 1]).get("projectTrusted")
except Exception:
    t = None
print("" if t is True else "untrusted" if t is False else "unknown")' "$RUN/trust-check.json" 2>/dev/null)" || TRUST_STATE=unknown
    TRUST_STATE="${TRUST_STATE%$'\r'}"
  fi
fi
if [[ -n "$SID" ]]; then session_data preassign; fi
if [[ -n "$RESUME_ID" ]]; then session_data attempt; fi
if [[ "$BACKEND" == agy ]]; then
  # agy takes the prompt only as one argument. Linux caps one argument at 128 KiB (execve
  # MAX_ARG_STRLEN), Windows a whole command line at 32767 characters. Refuse, never truncate.
  arg_max=131000
  if command -v cygpath >/dev/null 2>&1; then arg_max=30000; fi
  prompt_bytes="$(LC_ALL=C wc -c <"$PROMPT_FILE")"
  prompt_bytes=$((prompt_bytes + 0))
  if [[ "$prompt_bytes" -gt "$arg_max" ]]; then
    blocked_capture 'brief too long for agy' "agy takes the prompt as one command-line argument; this one is $prompt_bytes bytes, over the $arg_max this OS allows. Shorten brief.md, or put the long part in a file and name its path in the brief."
    runs_finish 2 arg-too-long
    exit 2
  fi
  CMD+=(-p "$(cat "$PROMPT_FILE")")
fi
# run_cli STDIN STDOUT: STDOUT "-" passes the CLI's stdout to the pipe after it.
run_cli() {
  local in="$1" out="$2"
  if [[ "$SUPERVISE" -eq 1 ]]; then
    if [[ "$in" == /dev/null ]]; then in=""; fi
    local sup=(--run "$RUN" --argv "$RUN/cli-argv.nul" --stdin "$in" --stdout "$out" --stderr "$ERR"
      --parent-pid "$$")
    # A limit-wait resume also stops when the spawn.sh the parent started is cancelled.
    if [[ -n "${DELEGATOR_OUTER_PID-}" ]]; then sup+=(--parent-pid "$DELEGATOR_OUTER_PID"); fi
    if command -v cygpath >/dev/null 2>&1; then
      sup+=(--bash "$(cygpath -w "$BASH")" --shim "$(cygpath -m "$SCRIPT_DIR/exec_cli.sh")")
      if [[ -r "/proc/$$/winpid" ]]; then sup+=(--parent-winpid "$(cat "/proc/$$/winpid")"); fi
      if [[ -n "${DELEGATOR_OUTER_WINPID-}" ]]; then sup+=(--parent-winpid "$DELEGATOR_OUTER_WINPID"); fi
    else
      sup+=(--bash "$BASH" --shim "$SCRIPT_DIR/exec_cli.sh")
    fi
    if [[ -n "$TIMEOUT" ]]; then sup+=(--timeout "$TIMEOUT"); fi
    if [[ -n "$MAX_SLOTS" ]]; then sup+=(--slot-key "$BACKEND" --max "$MAX_SLOTS" --slot-wait "$SLOT_WAIT")
      sup+=(--cooloff-model "$MODEL")
    fi
    printf '%s\0' "${CMD[@]}" >"$RUN/cli-argv.nul"
    "$PYTHON" "$SCRIPT_DIR/supervise.py" "${sup[@]}"
  elif [[ "$out" == - ]]; then
    "${CMD[@]}" < "$in" 2> "$ERR"
  elif [[ "${IN_STEP-}" == 1 ]]; then
    # Only in the step's background subshell: it becomes the CLI, so the trap's TERM reaches it.
    exec "${CMD[@]}" < "$in" > "$out" 2> "$ERR"
  else
    "${CMD[@]}" < "$in" > "$out" 2> "$ERR"
  fi
}
cli_ec=0
capture_ec=0
CAPTURE_EC_FILE="$RUN/capture-exit.txt"
rm -f "$CAPTURE_EC_FILE" "$RUN/decision.json"
step() {  # exit code: the CLI's; codex/agy also write the event capture's to CAPTURE_EC_FILE
  case "$BACKEND" in
    claude) run_cli "$PROMPT_FILE" "$RUN/claude.json" ;;
    grok|muse) run_cli /dev/null "$STDOUT" ;;
    codex|agy)
      local in=/dev/null ps
      if [[ "$BACKEND" == codex ]]; then in="$PROMPT_FILE"; fi
      run_cli "$in" - | session_data events 2>"$DIAG" && ps=("${PIPESTATUS[@]}") || ps=("${PIPESTATUS[@]}")
      printf '%s\n' "${ps[1]}" >"$CAPTURE_EC_FILE"
      return "${ps[0]}"
      ;;
  esac
}
{ IN_STEP=1; step; } </dev/null & STEP_PID=$!
wait "$STEP_PID" || cli_ec=$?
STEP_PID=""
if [[ -s "$CAPTURE_EC_FILE" ]]; then capture_ec="$(tr -d '\r\n' <"$CAPTURE_EC_FILE")"; rm -f "$CAPTURE_EC_FILE"; fi
if [[ "$BACKEND" == claude && -e "$RUN/claude.json" ]]; then claude_text; fi
SUPERVISE_REASON=""
if [[ -s "$RUN/supervise.json" ]]; then
  SUPERVISE_REASON="$("$PYTHON" -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8")).get("reason", ""))' "$RUN/supervise.json" 2>/dev/null || true)"
  SUPERVISE_REASON="${SUPERVISE_REASON%$'\r'}"
fi
if [[ "$SUPERVISE_REASON" == slot-error ]]; then
  blocked_capture 'concurrency cap unavailable' "$MAX_VAR is set, but the slot files could not be locked; the CLI was not launched. See stderr."
  runs_finish "$cli_ec" "$SUPERVISE_REASON"
  exit 2
fi
if [[ "$SUPERVISE_REASON" == cooloff ]]; then
  # Another run hit a limit while this one queued for a slot; runs.py writes the BLOCKED result.
  runs_finish "$cli_ec" "$SUPERVISE_REASON"
  exit 75
fi
if [[ "$SUPERVISE_REASON" == slot-timeout ]]; then
  blocked_capture 'no concurrency slot' "All $MAX_SLOTS $MAX_VAR slots stayed busy for ${SLOT_WAIT}s; the CLI was not launched. Wait for running $BACKEND spawns, then spawn again."
  runs_finish "$cli_ec" "$SUPERVISE_REASON"
  exit 75
fi
collect_muse_report
finalize_capture
if [[ "$handoff_failed" -eq 1 ]]; then
  blocked_capture 'report hand-off failed' "The child's report stays at $MUSE_REPORT." || true
  if [[ "$cli_ec" -eq 0 ]]; then cli_ec=2; fi
fi
if [[ "$capture_ec" -ne 0 && "$cli_ec" -eq 0 ]]; then cli_ec="$capture_ec"; fi
# Grok answered a stale login with "402 ... balance exhausted" (2026-12). Its documented
# login check (registry.json "auth": grok models) tells the decision whether it was a login.
# The first check after token expiry can say "not authenticated" while grok refreshes the
# token, so it takes two completed checks in a row that both class as auth_error (not a
# limit, not a timeout) to confirm a login problem: then login-confirmed.txt says so.
if [[ "$BACKEND" == grok ]] && grep -qx 'usage-limit' "$STATUS"; then
  login_auth=0
  for login_try in 1 2; do
    login_ec=0
    bounded_probe "$RUN/login-check.txt" "$((PROBE_TIMEOUT * 2))" grok models || login_ec=$?
    [[ "$login_ec" -ne 124 ]] || break  # timed out: incomplete evidence
    login_class="$("$PYTHON" "$REG" failure-class "$RUN/login-check.txt" 2>/dev/null || true)"
    [[ "${login_class%$'\r'}" == auth_error ]] || break
    login_auth=$((login_auth + 1))
  done
  if [[ "$login_auth" -eq 2 ]]; then printf 'not authenticated in 2 of 2 completed login checks\n' >"$RUN/login-confirmed.txt"; fi
fi
# ONE decision about this launch (registry.py run_decision, its invariants are listed there):
# the failure class, the limit's reset and evidence, which diagnostic replaces or extends
# last.md, and whether to wait and resume. It is taken here, from what the CLI left, before
# anything below rewrites last.md or capture-status.txt, and saved as decision.json. The
# rewrite, runs.py finish and the wait guard below all read that one result; nothing
# classifies the run again.
decide_args=(decide --run "$RUN" --exit "$cli_ec" --capture-exit "$capture_ec" --reason "$SUPERVISE_REASON" --backend "$BACKEND")
if [[ -n "$RESUME_ID" ]]; then decide_args+=(--resume); fi
if [[ "$LIMIT_RETRY" -eq 1 ]]; then decide_args+=(--limit-retry); fi
if [[ "$NO_LIMIT_WAIT" -eq 1 ]]; then decide_args+=(--no-limit-wait); fi
D_CLASS="" D_REWRITE="-" D_WAIT="-"
if decision="$("$PYTHON" "$RUNS" "${decide_args[@]}")"; then
  IFS=$'\t' read -r D_CLASS D_REWRITE D_WAIT <<<"${decision//$'\r'/}" || true
else
  echo "spawn.sh: warning: runs.py decide failed; no diagnostic rewrite and no limit wait" >&2
fi
case "$D_REWRITE" in
  capture-failed)
    blocked_capture 'session capture failed' "$(cat "$DIAG")"
    ;;
  capture-warning)
    # Keep the limit report, and say why no automatic resume follows.
    printf '\n\nWARNING (spawn.sh): session capture failed: %s No automatic resume: the saved session id may not be the thread that ran.\n' "$(tr -d '\r' <"$DIAG")" >>"$LAST"
    printf 'spawn.sh: session capture failed: %s\n' "$(tr -d '\r' <"$DIAG")" >&2
    ;;
  resume-failed)
    # A safety refusal or a final limit event on a resume is not a broken resume: there the
    # report stays (no rewrite). A limit on stderr alone keeps this diagnostic and its class.
    blocked_capture 'exact resume failed' "CLI exit $cli_ec. $(cat "$ERR") Read preserved stdout.md/events.jsonl and the prior checkpoint; no fresh-thread fallback was launched."
    ;;
esac
# After every blocked_capture, which rewrites last.md.
warn_untrusted
runs_finish "$cli_ec" "$SUPERVISE_REASON"
# Default signal handling again: a cancel during a limit-wait sleep must not wait for the sleep.
trap - TERM INT HUP
# The wait is the decision's (wait_eligible, invariant 10): a usage limit with a reset within
# 24 hours, a session capture that worked, both session files, a CLI that ended by itself,
# no --limit-retry (a second limit stops) and no --no-limit-wait.
if [[ "$D_CLASS" == usage_limit && "$D_WAIT" =~ ^[0-9]+$ ]]; then
  decision="wait $D_WAIT"
  case "$decision" in
    wait\ *)
      secs="${decision#wait }"
      sid="$(tr -d '\r\n' < "$RUN/session-id")"
      attempt="$(mktemp -d "${TMPDIR:-/tmp}/delegate-wait.XXXXXX")"
      if [[ -f "$RUN/git-status-before.txt" ]]; then cp -f "$RUN/git-status-before.txt" "$attempt/"; fi
      cp "$RUN/session-id" "$RUN/session.json" "$attempt/"
      cat >"$attempt/brief.md" <<EOF
# YOU ARE THE WORKER. DO NOT SPAWN.
Do not load the delegate skill. Do not run scripts/spawn.sh.

## Task
Continue the same session. A usage limit paused the work and the reset time has passed.

## Where to look
Prior report, if any: $RUN/report.md
Original brief: $RUN/brief.md

## Done when
Finish the original task. Write the report where the line below says, before you exit.
EOF
      echo "spawn.sh: usage limit, waiting ${secs}s then resuming ${sid}" >&2
      sleep "$secs"
      # Another run may have pushed this model's cool-off later while we slept: honour it.
      left="$("$PYTHON" "$RUNS" cooloff-left --backend "$BACKEND" --model "$MODEL" 2>/dev/null || echo 0)"
      left="${left%$'\r'}"
      # One 24-hour budget for the whole wait; beyond it the resume meets the cool-off and stops.
      if [[ "$left" =~ ^[0-9]+$ && "$left" -gt 0 && $((secs + left)) -le 86400 ]]; then
        echo "spawn.sh: cool-off extended, waiting ${left}s more" >&2
        sleep "$left"
      fi
      set +e
      retry_args=(--backend "$BACKEND" --model "$MODEL" --project "$PROJECT" --run "$attempt"
        --resume-id "$sid" --limit-retry)
      if [[ -n "$EFFORT" ]]; then retry_args+=(--effort "$EFFORT"); fi
      if [[ "$TRUST" -eq 1 ]]; then retry_args+=(--trust-project); fi
      if [[ "$READ_ONLY" -eq 1 ]]; then retry_args+=(--read-only); fi
      if [[ -n "$TAG" ]]; then retry_args+=(--tag "$TAG"); fi
      if [[ -n "$LOOP" ]]; then retry_args+=(--loop "$LOOP"); fi
      if [[ -n "$ROUND" ]]; then retry_args+=(--round "$ROUND"); fi
      if [[ -n "$TIMEOUT" ]]; then retry_args+=(--timeout "$TIMEOUT"); fi
      outer_winpid=""
      if [[ -r "/proc/$$/winpid" ]]; then outer_winpid="$(cat "/proc/$$/winpid")"; fi
      env -u DELEGATOR_RUN -u HARNESS_SUBAGENT_RUN DELEGATOR_OUTER_PID="$$" DELEGATOR_OUTER_WINPID="$outer_winpid" "$BASH" "$SCRIPT_DIR/spawn.sh" "${retry_args[@]}"
      child_ec=$?
      set -e
      cp -f "$attempt/last.md" "$RUN/last.md" 2>/dev/null || true
      cp -f "$attempt/capture-status.txt" "$RUN/capture-status.txt" 2>/dev/null || true
      if [[ -s "$attempt/report.md" ]]; then cp -f "$attempt/report.md" "$RUN/report.md"; fi
      if [[ -s "$attempt/session-id" ]]; then cp -f "$attempt/session-id" "$RUN/session-id"; fi
      if [[ -s "$attempt/session.json" ]]; then cp -f "$attempt/session.json" "$RUN/session.json"; fi
      if [[ -s "$attempt/status.json" ]]; then
        cp -f "$attempt/status.json" "$RUN/status.json"
      else
        # The resume was refused before it had run state: record that, not the first limit.
        "$PYTHON" "$RUNS" finish --run "$RUN" --exit "$child_ec" --reason resume-refused >/dev/null 2>&1 || true
      fi
      if command -v cygpath >/dev/null 2>&1; then attempt="$(cygpath -m "$attempt")"; fi
      printf '%s\n' "$attempt" >"$RUN/wait-run.txt"
      exit "$child_ec"
      ;;
  esac
fi
exit "$cli_ec"
