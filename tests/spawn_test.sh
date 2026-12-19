#!/usr/bin/env bash
# Behavior checks for spawn.sh and the model registry. No live CLIs.
set -euo pipefail
source "$(dirname "$0")/lib.sh"
# The nested-spawn guard would refuse every dry-run inside a spawned child (old name too:
# spawn.sh maps it back to DELEGATOR_RUN).
unset DELEGATOR_RUN HARNESS_SUBAGENT_RUN

# --- registry ---

# Spoken name -> backend and id. Bare family names select the newest model.
while IFS='|' read -r say want; do
  got="$("$PYTHON" "$REG" resolve --model "$say" 2>&1 | tr -d '\r' | paste -sd' ' -)" || true
  if [[ "$got" == "$want" ]]; then ok "'$say' -> $want"; else fail_msg "'$say' -> '$got', want '$want'"; fi
done <<'EOF'
Astra|codex gpt-6.3-astra
GPT-6.2 Astra|codex gpt-6.2-astra
GPT-6 Astra|codex gpt-6-astra
Sol|codex gpt-6.2-sol
GPT-6.1 Sol|codex gpt-6.1-sol
GPT-6 Sol|codex gpt-6-sol
GPT-5.6 Sol|codex gpt-5.6-sol
Luna|codex gpt-6-luna
Terra|codex gpt-6.1-terra
GPT-5.6 Terra|codex gpt-5.6-terra
Opus|claude claude-opus-5-5
Opus 5|claude claude-opus-5
Fable|claude claude-fable-5-2
Fable 5.1|claude claude-fable-5-1
Fable 5|claude claude-fable-5
Sonnet|claude claude-sonnet-5-5
Sonnet 5|claude claude-sonnet-5
Haiku|claude claude-haiku-5-5
Grok 4.7|grok grok-4.7
Muse|muse muse-wonder-1.0
Wonder|muse muse-wonder-1.0
Wonder Full|muse muse-wonder-full-1.0
Spark|muse muse-spark-1.3
Spark 1.2|muse muse-spark-1.2
Ember|muse muse-ember-1.1
Muse Ember|muse muse-ember-1.1
Ember 1.0|muse muse-ember-1.0
Muse Ember 1.0|muse muse-ember-1.0
Neon|agy gemini-4-neon
Helium|agy gemini-helium
Gemini Helium|agy gemini-helium
Gemini 4 Hydrogen|agy gemini-4-hydrogen
Argon|agy gemini-4-argon
Carbon|agy gemini-4-carbon
EOF

# Listed agy models get their own effort set (unlisted pass-through: agy dry-run below).
if ! "$PYTHON" "$REG" check-effort --backend agy --model gemini-4-argon --effort xhigh >/dev/null 2>&1 \
  && ! "$PYTHON" "$REG" check-effort --backend agy --model gemini-4-carbon --effort xhigh >/dev/null 2>&1 \
  && "$PYTHON" "$REG" check-effort --backend agy --model gemini-4-carbon --effort high >/dev/null 2>&1 \
  && "$PYTHON" "$REG" check-effort --backend agy --model gemini-4-hydrogen --effort xhigh >/dev/null 2>&1 \
  && "$PYTHON" "$REG" check-effort --backend agy --model gemini-helium --effort xhigh >/dev/null 2>&1 \
  && ! "$PYTHON" "$REG" check-effort --backend agy --model gemini-helium --effort max >/dev/null 2>&1; then
  ok "agy: Argon and Carbon refuse xhigh, Hydrogen and Helium take it, Helium refuses max"
else
  fail_msg "agy per-model efforts"
fi

# Codex lists `persistent` for GPT-6.3 Astra, but only the Codex app documents it (24 h, unbounded).
if ! "$PYTHON" "$REG" check-effort --backend codex --model gpt-6.3-astra --effort persistent >/dev/null 2>&1 \
  && "$PYTHON" "$REG" check-effort --backend codex --model gpt-6.3-astra --effort ultra >/dev/null 2>&1; then
  ok "codex: Astra refuses persistent, takes ultra"
else
  fail_msg "codex Astra persistent"
fi

# No spoken name or id may point at two models.
dupes="$("$PYTHON" - "$ROOT/scripts/registry.json" <<'PY'
import json, re, sys
seen, dupes = {}, []
for backend, spec in json.load(open(sys.argv[1], encoding="utf-8"))["harnesses"].items():
    for rec in spec["models"]:
        for name in {re.sub(r"\s+", " ", n.strip().casefold()) for n in [rec["id"], *rec.get("say", [])]}:
            if name in seen:
                dupes.append(name)
            seen[name] = rec["id"]
print(" ".join(dupes))
PY
)"
if [[ -z "$dupes" ]]; then ok "registry names are unique"; else fail_msg "duplicate registry names: $dupes"; fi

# --- command shape per CLI (dry-run) ---

new_run
run_cmd "$BASH_BIN" "$SPAWN" --model "Opus 5.5" --effort high --project "$ROOT" --run "$run" --dry-run
if [[ "$ec" -eq 0 && "$out" == *"--model claude-opus-5-5"* && "$out" == *"--effort high"* && "$out" == *"--session-id"* && "$out" == *"Edit"* && "$out" == *"Write"* ]]; then
  ok "claude: id, effort, session id, write tools"
else
  fail_msg "claude dry-run (exit=$ec out=$out err=$err)"
fi

new_run
run_cmd "$BASH_BIN" "$SPAWN" --model Astra --project "$ROOT" --run "$run" --dry-run
if [[ "$ec" -eq 0 && "$out" == *"codex exec"* && "$out" == *"-m gpt-6.3-astra"* && "$out" != *"model_reasoning_effort"* ]]; then
  ok "codex: no effort flag unless asked"
else
  fail_msg "codex dry-run (exit=$ec out=$out err=$err)"
fi

new_run
run_cmd "$BASH_BIN" "$SPAWN" --model "Grok 4.7" --effort high --project "$ROOT" --run "$run" --dry-run
if [[ "$ec" -eq 0 && "$out" == *"-m grok-4.7"* && "$out" == *"--prompt-file"* && "$out" == *"--effort high"* && "$out" == *"--session-id"* ]]; then
  ok "grok: prompt file, effort, session id"
else
  fail_msg "grok dry-run (exit=$ec out=$out err=$err)"
fi

new_run
run_cmd "$BASH_BIN" "$SPAWN" --backend agy --model gemini-test --project "$ROOT" --run "$run" --dry-run
if [[ "$ec" -eq 0 && "$out" == *"--model gemini-test "* && "$out" == *"--dangerously-skip-permissions"* && "$out" != *"--add-dir"* ]]; then
  ok "agy: writes in the project, not the run dir"
else
  fail_msg "agy dry-run (exit=$ec out=$out err=$err)"
fi

new_run
run_cmd "$BASH_BIN" "$SPAWN" --model Hydrogen --effort xhigh --project "$ROOT" --run "$run" --dry-run
if [[ "$ec" -eq 0 && "$out" == *"agy "* && "$out" == *"--model gemini-4-hydrogen --effort xhigh"* ]]; then
  ok "agy: spoken name -> base id plus --effort"
else
  fail_msg "agy Hydrogen dry-run (exit=$ec out=$out err=$err)"
fi

# Python 3.8+ is required: a too-old first candidate is skipped; when every candidate is too old,
# spawn.sh stops before launch with a clear reason.
old_py="$(mktemp -d "${TMPDIR:-/tmp}/hs-oldpy.XXXXXX")"
WORK+=("$old_py")
printf '#!/bin/sh\necho "Python 3.7.9"\nexit 1\n' >"$old_py/python"
chmod +x "$old_py/python"
real_py="$(command -v "$PYTHON")"
new_run
run_cmd env PATH="$old_py:$PATH" "$BASH_BIN" "$SPAWN" --model Sonnet --project "$ROOT" --run "$run" --dry-run
if [[ "$ec" -eq 0 && "$out" == *"claude -p"* ]]; then
  ok "python probe: a too-old first candidate is skipped"
else
  fail_msg "python probe skip (exit=$ec out=$out err=$err)"
fi
cp "$old_py/python" "$old_py/python3"
cp "$old_py/python" "$old_py/py"
new_run
run_cmd env PATH="$old_py:$PATH" "$BASH_BIN" "$SPAWN" --model Sonnet --project "$ROOT" --run "$run" --dry-run
if [[ "$ec" -eq 2 && "$err" == *"Python 3.8+"* ]]; then
  ok "python probe: no 3.8+ candidate stops before launch"
else
  fail_msg "python probe none (exit=$ec out=$out err=$err real=$real_py)"
fi

new_run
run_cmd "$BASH_BIN" "$SPAWN" --backend cursor --model composer-2 --project "$ROOT" --run "$run" --dry-run
if [[ "$ec" -ne 0 && "$err" == *"Cursor is now Grok Build, use --backend grok"* ]]; then
  ok "cursor: removed, points to grok"
else
  fail_msg "cursor not refused with the removal message (exit=$ec out=$out err=$err)"
fi

new_run
run_cmd "$BASH_BIN" "$SPAWN" --model Spark --effort max --project "$ROOT" --run "$run" --dry-run
if [[ "$ec" -eq 0 && "$out" == *"exec --disable-approval"* && "$out" == *"--model muse-spark-1.3"* && "$out" == *"--effort max"* && "$out" == *"--session-id"* && "$out" == *"--prompt-file"* && "$out" != *"--yolo"* && "$out" != *"--trust-workspace"* ]]; then
  ok "muse: headless exec, sandbox kept, effort, session id"
else
  fail_msg "muse dry-run (exit=$ec out=$out err=$err)"
fi

# A PATH with only muse.cmd: Git Bash runs it (no launcher here), POSIX bash never picks a batch file.
# The PATH keeps python and the base tools only, so a real muse elsewhere does not hide the case.
cmd_dir="$(mktemp -d "${TMPDIR:-/tmp}/hs-musecmd.XXXXXX")"
WORK+=("$cmd_dir")
cmd_path="$cmd_dir:$(dirname "$(command -v "$PYTHON")"):/usr/bin:/bin"
if PATH="$cmd_path" command -v muse >/dev/null 2>&1; then
  skip "muse.cmd fallback (a real muse sits next to python or in /usr/bin)"
else
  printf '@echo off\r\n' >"$cmd_dir/muse.cmd"
  chmod +x "$cmd_dir/muse.cmd"
  new_run
  run_cmd env PATH="$cmd_path" "$BASH_BIN" "$SPAWN" --model Spark --project "$ROOT" --run "$run" --dry-run
  if has_bin cygpath; then
    if [[ "$ec" -eq 0 && "$out" == *"muse.cmd exec"* ]]; then ok "muse.cmd fallback under Git Bash"; else fail_msg "muse.cmd under Git Bash (exit=$ec out=$out err=$err)"; fi
  elif [[ "$ec" -eq 0 && "$out" == *" muse exec"* && "$out" != *"muse.cmd"* ]]; then
    ok "muse.cmd is never picked on POSIX"
  else
    fail_msg "muse.cmd on POSIX (exit=$ec out=$out err=$err)"
  fi
fi

# Trust also runs project hooks, so it is opt-in; grok's --trust persists.
new_run
run_cmd "$BASH_BIN" "$SPAWN" --model "Grok 4.7" --project "$ROOT" --run "$run" --dry-run
grok_plain="$out"
new_run
run_cmd "$BASH_BIN" "$SPAWN" --model "Grok 4.7" --trust-project --project "$ROOT" --run "$run" --dry-run
grok_trust="$out"
new_run
run_cmd "$BASH_BIN" "$SPAWN" --model Spark --trust-project --project "$ROOT" --run "$run" --dry-run
muse_trust="$out"
new_run
run_cmd "$BASH_BIN" "$SPAWN" --model Sol --project "$ROOT" --run "$run" --dry-run
codex_plain="$out"
new_run
run_cmd "$BASH_BIN" "$SPAWN" --model Sol --trust-project --project "$ROOT" --run "$run" --dry-run
if [[ "$grok_plain" != *" --trust "* && "$grok_trust" == *" --trust "* && "$muse_trust" == *" --trust-workspace "* \
  && "$codex_plain" != *" --trust "* && "$out" == *" --trust "* ]]; then
  ok "--trust-project: grok and codex --trust, muse --trust-workspace, off by default"
else
  fail_msg "trust flags (grok=$grok_plain grok_trust=$grok_trust muse=$muse_trust codex=$codex_plain codex_trust=$out)"
fi

new_run
run_cmd "$BASH_BIN" "$SPAWN" --model "Spark 1.2" --effort max --project "$ROOT" --run "$run" --dry-run
if [[ "$ec" -eq 2 && "$err" == *"effort must be one of"* ]]; then ok "muse: Spark 1.2 refuses max"; else fail_msg "Spark 1.2 max (exit=$ec err=$err)"; fi

# --- refusals ---

new_run
run_cmd "$BASH_BIN" "$SPAWN" --backend claude --model Astra --project "$ROOT" --run "$run" --dry-run
if [[ "$ec" -eq 2 && "$err" == *"not a claude model"* ]]; then ok "a model from another CLI is rejected"; else fail_msg "Astra on claude (exit=$ec err=$err)"; fi

new_run
run_cmd "$BASH_BIN" "$SPAWN" --model "Grok 4.5" --effort xhigh --project "$ROOT" --run "$run" --dry-run
if [[ "$ec" -eq 2 && "$err" == *"effort must be one of"* ]]; then ok "an effort the model lacks is rejected"; else fail_msg "Grok 4.5 xhigh (exit=$ec err=$err)"; fi

# Haiku 4.5 has no auto mode: claude -p starts in Manual and denies every edit.
new_run
run_cmd "$BASH_BIN" "$SPAWN" --model "Haiku 4.5" --project "$ROOT" --run "$run" --dry-run
if [[ "$ec" -eq 2 && "$err" == *"unknown model"* ]]; then ok "Haiku 4.5 is refused"; else fail_msg "Haiku 4.5 (exit=$ec err=$err)"; fi

new_run
run_cmd "$BASH_BIN" "$SPAWN" --model Sonnet --image "$ROOT/LICENSE" --project "$ROOT" --run "$run" --dry-run
if [[ "$ec" -eq 2 && "$err" == *"only supported for codex"* ]]; then ok "--image is refused outside codex"; else fail_msg "--image on claude (exit=$ec err=$err)"; fi

new_run
run_cmd env DELEGATOR_RUN="$run" "$BASH_BIN" "$SPAWN" --model Astra --project "$ROOT" --run "$run" --dry-run
if [[ "$ec" -eq 2 && "$err" == *"nested spawn refused"* ]]; then ok "nested spawn is refused"; else fail_msg "nested (exit=$ec err=$err)"; fi
run_cmd env HARNESS_SUBAGENT_RUN="$run" "$BASH_BIN" "$SPAWN" --model Astra --project "$ROOT" --run "$run" --dry-run
if [[ "$ec" -eq 2 && "$err" == *"nested spawn refused"* ]]; then ok "nested spawn is refused under the old variable name"; else fail_msg "nested old name (exit=$ec err=$err)"; fi

# --- capture (stub CLIs on PATH) ---

# Poll instead of fixed sleeps: slow CI runners start processes late.
wait_for() {  # FILE [PATTERN]: until FILE exists (and holds PATTERN), at most 30 s
  local i
  for ((i = 0; i < 150; i++)); do
    if [[ -e "$1" ]] && { [[ -z "${2-}" ]] || grep -q "$2" "$1"; }; then return 0; fi
    sleep 0.2
  done
  return 1
}

STUBS="$(mktemp -d "${TMPDIR:-/tmp}/hs-stubs.XXXXXX")"
WORK+=("$STUBS")
# claude stub: prints $STUB_OUT; writes $STUB_REPORT to report.md in the --add-dir run dir.
cat >"$STUBS/claude" <<'SH'
#!/usr/bin/env bash
run=""
while [[ $# -gt 0 ]]; do [[ "$1" == --add-dir ]] && run="$2"; shift; done
cat >/dev/null
[[ -n "${STUB_REPORT-}" ]] && printf '%s\n' "$STUB_REPORT" >"$run/report.md"
[[ -n "${STUB_TOUCH-}" ]] && : >"$STUB_TOUCH"
# A native grandchild (Python, not bash), as a real CLI's node or helper process would be.
if [[ -n "${STUB_MARK-}" ]]; then "$STUB_PYTHON" -c 'import sys, time; time.sleep(3); open(sys.argv[1], "w").close()' "$STUB_MARK" & fi
[[ -n "${STUB_READY-}" ]] && : >"$STUB_READY"
sleep "${STUB_SLEEP:-0}"
[[ -n "${STUB_SIGNAL-}" ]] && kill -s "$STUB_SIGNAL" $$
printf '%s\n' "$STUB_OUT"
SH
# codex stub: emits JSONL with a thread id; writes the answer to the -o file.
# STUB_NATIVE_REPORT=1 acts like a native Windows CLI instead: it reads the
# report path from the prompt text (stdin, so MSYS never translates it), resolves
# it with $STUB_PYTHON, writes report.md only into an existing directory, and
# answers with no VERDICT. Codex in PowerShell resolved /tmp/... to D:\tmp\...
cat >"$STUBS/codex" <<'SH'
#!/usr/bin/env bash
o=""
while [[ $# -gt 0 ]]; do [[ "$1" == -o ]] && o="$2"; shift; done
prompt="$(cat)"
# STUB_FIXTURE replays a recorded run: events on stdout, stderr.log, exit code.
# STUB_FIXTURE_ONCE=FILE: only on the first launch; later launches answer like a healthy codex.
if [[ -n "${STUB_FIXTURE_ONCE-}" && -e "$STUB_FIXTURE_ONCE" ]]; then STUB_FIXTURE=""; fi
if [[ -n "${STUB_FIXTURE-}" ]]; then
  if [[ -n "${STUB_FIXTURE_ONCE-}" ]]; then : >"$STUB_FIXTURE_ONCE"; fi
  # last.txt: the final message codex writes to -o (a VERDICT before a failed turn).
  if [[ -f "$STUB_FIXTURE/last.txt" ]]; then cp "$STUB_FIXTURE/last.txt" "$o"; fi
  cat "$STUB_FIXTURE/events.jsonl"; cat "$STUB_FIXTURE/stderr.log" >&2; exit "$(cat "$STUB_FIXTURE/exit")"
fi
printf '%s\n' '{"type":"thread.started","thread_id":"0b7e7c6e-1f2a-4c3d-9e8f-123456789abc"}' \
  '{"type":"turn.completed","usage":{"input_tokens":100,"cached_input_tokens":40,"output_tokens":7}}'
if [[ -n "${STUB_NATIVE_REPORT-}" ]]; then
  sed -n 's/^Write report\.md to \(.*\) before you exit\..*/\1/p' <<<"$prompt" | tail -n 1 |
    "$STUB_PYTHON" -c 'import os, sys
p = os.path.abspath(sys.stdin.read().strip())
if os.path.isdir(os.path.dirname(p)):
    open(p, "w").write("VERDICT NATIVE_REPORT\n")'
  printf 'Report written.\n' >"$o"
else
  printf 'VERDICT — CODEX_OK\n' >"$o"
fi
SH
# muse stub: its sandbox only lets it write inside the project (cwd). It writes
# report.md where the prompt file names it and refuses any path outside cwd.
cat >"$STUBS/muse" <<'SH'
#!/usr/bin/env bash
# STUB_FAIL: print it on stderr, nothing on stdout, no report, exit 1 (muse 1.4.23 billing block).
if [[ -n "${STUB_FAIL-}" ]]; then printf '%s
' "$STUB_FAIL" >&2; exit 1; fi
pf=""
while [[ $# -gt 0 ]]; do [[ "$1" == --prompt-file ]] && pf="$2"; shift; done
dest="$(sed -n 's/^Write report\.md to \(.*\) before you exit\..*/\1/p' "$pf" | tail -n 1)"
case "$dest" in
  "$(pwd -P)"/*|"$(cygpath -m "$(pwd -P)" 2>/dev/null)"/*) printf '%s\n' "${STUB_MUSE_REPORT:-VERDICT — MUSE_OK}" >"$dest" ;;
  *) echo "sandbox: write outside workspace denied: $dest" >&2 ;;
esac
[[ -n "${STUB_UNTRUSTED-}" ]] && echo "muse: warning: rules file at AGENTS.md exists, but the workspace is untrusted, so it is skipped for this session; restart with --trust-workspace to load project rules" >&2
[[ -n "${STUB_READY-}" ]] && : >"$STUB_READY"
# STUB_SLEEP: keep writing the report after the first line (a cancel must stop this writer first).
# STUB_MUSE_CHILD: a launcher that leaves the writing to a child process.
writer() { for ((i = 0; i < STUB_SLEEP * 5; i++)); do sleep 0.2; printf 'still writing\n' >>"$dest"; done; }
if [[ -n "${STUB_SLEEP-}" && -n "${STUB_MUSE_CHILD-}" ]]; then
  writer & wait
elif [[ -n "${STUB_SLEEP-}" ]]; then
  writer
fi
echo "Done."
SH
# grok stub: `inspect --json` reports $STUB_TRUSTED (default false). A run waits
# $STUB_SLEEP, then needs its --prompt-file (the copy parallel runs once raced on),
# and replays $STUB_FIXTURE or answers on stdout.
cat >"$STUBS/grok" <<'SH'
#!/usr/bin/env bash
if [[ "$1" == inspect ]]; then
  [[ -n "${STUB_READY-}" ]] && : >"$STUB_READY.inspect"
  if [[ -n "${STUB_INSPECT_IGNORE_TERM-}" ]]; then trap '' TERM; fi
  if [[ -n "${STUB_INSPECT_SLEEP-}" ]]; then sleep "$STUB_INSPECT_SLEEP"; fi
  printf '{"projectTrusted": %s}
' "${STUB_TRUSTED:-false}"; exit 0
fi
# The login check (registry.json auth): $STUB_AUTH, logged in by default. STUB_AUTH_FLAP=FILE:
# not authenticated once (a token refresh), logged in after that.
if [[ "$1" == models ]]; then
  if [[ -n "${STUB_AUTH_FLAP-}" && ! -e "$STUB_AUTH_FLAP" ]]; then : >"$STUB_AUTH_FLAP"; echo "You are not authenticated."; exit 0; fi
  printf '%s
' "${STUB_AUTH:-You are logged in with grok.com.}"
  sleep "${STUB_AUTH_SLEEP:-0}"; exit 0
fi
pf=""
while [[ $# -gt 0 ]]; do [[ "$1" == --prompt-file ]] && pf="$2"; shift; done
sleep "${STUB_SLEEP:-0}"
[[ -s "$pf" ]] || { echo "Failed to read '$pf'" >&2; exit 1; }
if [[ -n "${STUB_FIXTURE-}" ]]; then
  cat "$STUB_FIXTURE/stdout.md"; cat "$STUB_FIXTURE/stderr.log" >&2; exit "$(cat "$STUB_FIXTURE/exit")"
fi
echo "VERDICT — GROK_OK"
SH
# agy stub: replays $STUB_FIXTURE with the reset time swapped for $STUB_RESET.
# With --conversation it acts as the resumed session: same id, a result, exit 0.
cat >"$STUBS/agy" <<'SH'
#!/usr/bin/env bash
conv=""
prompt=""
while [[ $# -gt 0 ]]; do
  [[ "$1" == --conversation ]] && conv="$2"
  [[ "$1" == -p ]] && prompt="$2"
  shift
done
[[ -n "${STUB_ARGV_OUT-}" ]] && printf '%s' "$prompt" >"$STUB_ARGV_OUT"
if [[ -n "$conv" ]]; then
  printf '{"event":"init","conversation_id":"%s"}\n' "$conv"
  printf '%s\n' '{"event":"result","result":{"response":"VERDICT — RESUMED","num_turns":2,"usage":{"input_tokens":10,"output_tokens":5}}}'
  exit 0
fi
# STUB_REPORT_FIRST: write the report the prompt names before the failure (a late quota error).
if [[ -n "${STUB_REPORT_FIRST-}" ]]; then
  printf 'VERDICT: OK agy\n' >"$(sed -n 's/^Write report\.md to \(.*\) before you exit\..*/\1/p' <<<"$prompt" | tail -n 1)"
fi
cat "$STUB_FIXTURE/events.jsonl"
sed "s/10m46s/${STUB_RESET:-10m46s}/g" "$STUB_FIXTURE/stderr.log" >&2
[[ -n "${STUB_READY-}" ]] && : >"$STUB_READY"
sleep "${STUB_SLEEP:-0}"
exit "$(cat "$STUB_FIXTURE/exit")"
SH
chmod +x "$STUBS/claude" "$STUBS/codex" "$STUBS/muse" "$STUBS/grok" "$STUBS/agy"
FIX="$ROOT/tests/fixtures"

capture() {  # capture <stdout> <report or empty> <model>; sets $run
  new_run
  run_cmd env PATH="$STUBS:$PATH" STUB_OUT="$1" STUB_REPORT="$2" "$BASH_BIN" "$SPAWN" --model "$3" --project "$ROOT" --run "$run"
}

capture $'Preamble line\n**VERDICT — STUB_OK**\nbody' '' Sonnet
if [[ "$ec" -eq 0 && "$(cat "$run/capture-status.txt")" == ok && "$(head -n 1 "$run/last.md")" == "VERDICT — STUB_OK" ]]; then
  ok "capture: preamble dropped, bold VERDICT unwrapped"
else
  fail_msg "capture stdout (exit=$ec status=$(cat "$run/capture-status.txt" 2>/dev/null) last=$(head -c 200 "$run/last.md" 2>/dev/null) err=$err)"
fi

# mawk 1.3.4 (Debian 12, Ubuntu 22.04) has no {m,n} intervals: the verdict regex must not need them.
if command -v mawk >/dev/null 2>&1; then
  mawk_dir="$(mktemp -d "${TMPDIR:-/tmp}/hs-mawk.XXXXXX")"
  WORK+=("$mawk_dir")
  printf '#!/bin/sh\nexec %s "$@"\n' "$(command -v mawk)" >"$mawk_dir/awk"
  chmod +x "$mawk_dir/awk"
  mawk_ok=1
  for body in $'Preamble line\n**VERDICT — STUB_OK**\nbody' $'Preamble line\nVERDICT STUB_OK\nbody'; do
    PATH="$mawk_dir:$PATH" capture "$body" '' Sonnet
    if [[ "$(cat "$run/capture-status.txt")" != ok || "$(head -n 1 "$run/last.md")" != "VERDICT"*"STUB_OK" ]]; then
      mawk_ok=0
      fail_msg "capture under mawk (status=$(cat "$run/capture-status.txt" 2>/dev/null) last=$(head -c 200 "$run/last.md" 2>/dev/null))"
    fi
  done
  if [[ "$mawk_ok" -eq 1 ]]; then ok "capture: mawk keeps the verdict and drops the preamble"; fi
else
  skip "capture under mawk (mawk not installed)"
fi

# An awk that extracts nothing (disagreeing with grep) must not empty a report that has a verdict.
null_awk="$(mktemp -d "${TMPDIR:-/tmp}/hs-nullawk.XXXXXX")"
WORK+=("$null_awk")
printf '#!/bin/sh\nexit 0\n' >"$null_awk/awk"
chmod +x "$null_awk/awk"
PATH="$null_awk:$PATH" capture $'Preamble line\nVERDICT — KEPT\nbody' '' Sonnet
if [[ "$(cat "$run/capture-status.txt")" == ok ]] && grep -q 'VERDICT — KEPT' "$run/last.md"; then
  ok "capture: an empty extraction never replaces the report"
else
  fail_msg "empty extraction (status=$(cat "$run/capture-status.txt" 2>/dev/null) last=$(head -c 200 "$run/last.md" 2>/dev/null))"
fi

# A Windows-authored report whose first line is only VERDICT plus CR still wins over the last turn.
capture 'Cleanup done.' $'VERDICT\r\npass\r\n' Sonnet
if [[ "$(cat "$run/capture-status.txt")" == ok-report ]]; then
  ok "capture: a CRLF line that is only VERDICT counts"
else
  fail_msg "CRLF VERDICT (status=$(cat "$run/capture-status.txt" 2>/dev/null) last=$(head -c 200 "$run/last.md" 2>/dev/null))"
fi

capture 'Cleanup done.' $'VERDICT — FROM_REPORT\ndetails' Sonnet
if [[ "$(cat "$run/capture-status.txt")" == ok-report && "$(head -n 1 "$run/last.md")" == "VERDICT — FROM_REPORT" ]]; then
  ok "capture: report.md beats the last turn"
else
  fail_msg "capture report (status=$(cat "$run/capture-status.txt" 2>/dev/null) last=$(head -c 200 "$run/last.md" 2>/dev/null))"
fi

# Windows CLIs (codex via PowerShell, 2026-11-03) may write report.md with a UTF-8 BOM.
capture 'Saved report.md.' $'\xef\xbb\xbfVERDICT — BOM_REPORT
details' Sonnet
if [[ "$(cat "$run/capture-status.txt")" == ok-report && "$(head -n 1 "$run/last.md")" == "VERDICT — BOM_REPORT" ]]; then
  ok "capture: a BOM before VERDICT is stripped"
else
  fail_msg "capture BOM (status=$(cat "$run/capture-status.txt" 2>/dev/null) last=$(head -c 200 "$run/last.md" | od -c | head -2))"
fi

capture "You've hit your usage limit. Try again later." '' Sonnet
if [[ "$(cat "$run/capture-status.txt")" == usage-limit && "$(head -n 1 "$run/last.md")" == *"BLOCKED: usage/rate limit"* ]]; then
  ok "capture: limit text becomes a BLOCKED verdict and stops"
else
  fail_msg "capture limit (status=$(cat "$run/capture-status.txt" 2>/dev/null) last=$(head -c 200 "$run/last.md" 2>/dev/null))"
fi

# A billing block (muse 1.4.23: HTTP 402 on stderr, empty stdout, exit 1) stops like a credit block (2026-11-18).
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_FAIL='agent loop failed: model failed: API error 402 [request_id=x]: Billing verification failed. (billing_error)' "$BASH_BIN" "$SPAWN" --model Ember --project "$ROOT" --run "$run"
if [[ "$(cat "$run/capture-status.txt")" == usage-limit ]] && grep -q 'Billing verification failed' "$run/last.md" && [[ "$err" != *resum* ]]; then
  ok "capture: a billing error on stderr is a stopping limit, not no-verdict"
else
  fail_msg "capture billing (exit=$ec status=$(cat "$run/capture-status.txt" 2>/dev/null) last=$(head -c 200 "$run/last.md" 2>/dev/null) err=$err)"
fi

capture $'VERDICT — DONE
Found a billing issue in src/pay.ts.' '' Sonnet
if [[ "$(cat "$run/capture-status.txt")" == ok ]]; then ok "capture: a report that mentions billing is not a limit"; else fail_msg "capture billing wording (status=$(cat "$run/capture-status.txt" 2>/dev/null))"; fi

capture '' '' Astra
if [[ "$ec" -eq 0 && "$(cat "$run/capture-status.txt")" == ok && "$(tr -d '\r\n' <"$run/session-id")" == 0b7e7c6e-1f2a-4c3d-9e8f-123456789abc ]] \
   && grep -q '"thread_id": "0b7e7c6e' "$run/session.json"; then
  ok "capture: codex thread id persisted from JSONL"
else
  fail_msg "capture codex (exit=$ec status=$(cat "$run/capture-status.txt" 2>/dev/null) err=$err diag=$(cat "$run/capture-errors.log" 2>/dev/null))"
fi

# A stale report from an earlier or concurrent muse run must not be collected,
# and a dry run must not delete it.
proj="$(mktemp -d "${TMPDIR:-/tmp}/hs-proj.XXXXXX")"
WORK+=("$proj")
printf 'VERDICT — STALE\n' >"$proj/.delegate-report-0b7e7c6e-1f2a-4c3d-9e8f-123456789abc.md"
new_run
run_cmd "$BASH_BIN" "$SPAWN" --model Wonder --project "$proj" --run "$run" --dry-run
new_run
run_cmd env PATH="$STUBS:$PATH" "$BASH_BIN" "$SPAWN" --model Wonder --project "$proj" --run "$run"
left="$(ls -A "$proj" | tr '\n' ' ')"
if [[ "$ec" -eq 0 && "$(cat "$run/capture-status.txt")" == ok-report && "$(head -n 1 "$run/last.md")" == "VERDICT — MUSE_OK" && "$left" == ".delegate-report-0b7e7c6e-1f2a-4c3d-9e8f-123456789abc.md " && -s "$run/session-id" ]]; then
  ok "capture: muse collects only its own in-project report"
else
  fail_msg "capture muse (exit=$ec status=$(cat "$run/capture-status.txt" 2>/dev/null) last=$(head -c 200 "$run/last.md" 2>/dev/null) err=$err stderr=$(cat "$run/stderr.log" 2>/dev/null) left=$left)"
fi

# An untrusted child skips the project's AGENTS.md and skills yet still reports;
# the parent must see that in last.md. The status token stays unchanged.
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_UNTRUSTED=1 "$BASH_BIN" "$SPAWN" --model Wonder --project "$proj" --run "$run"
muse_ec=$ec; muse_last="$(cat "$run/last.md")"; muse_status="$(cat "$run/capture-status.txt")"
new_run
run_cmd env PATH="$STUBS:$PATH" "$BASH_BIN" "$SPAWN" --model "Grok 4.7" --project "$proj" --run "$run"
grok_ec=$ec; grok_last="$(cat "$run/last.md")"; grok_status="$(cat "$run/capture-status.txt")"
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_TRUSTED=true "$BASH_BIN" "$SPAWN" --model "Grok 4.7" --project "$proj" --run "$run"
trusted_last="$(cat "$run/last.md")"
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_TRUSTED='not-json' "$BASH_BIN" "$SPAWN" --model "Grok 4.7" --project "$proj" --run "$run"
unknown_last="$(cat "$run/last.md")"
if [[ "$muse_ec" -eq 0 && "$grok_ec" -eq 0 && "$ec" -eq 0 && "$grok_status" == ok && "$muse_status" == ok-report && "$muse_last" == "VERDICT — MUSE_OK"*"WARNING"*"untrusted"*"--trust-project"*    && "$grok_last" == "VERDICT — GROK_OK"*"WARNING"*"untrusted"* && "$trusted_last" != *WARNING* && "$unknown_last" == *"WARNING"*"could not confirm trust"* ]]; then
  ok "capture: an untrusted grok/muse run is flagged in last.md"
else
  fail_msg "untrusted warning (muse=$muse_last status=$muse_status grok=$grok_last trusted=$trusted_last unknown=$unknown_last)"
fi

# The worker and capture must agree on one run dir. Git Bash shows %TEMP% as
# /tmp; a native Windows CLI reads /tmp/... in the prompt as <drive>:\tmp\...
# The run dir has a space: the dry-run line is shell-quoted (%q), prompt.md is not.
new_run
mkdir "$run/a b"
printf 'Task\n' >"$run/a b/brief.md"
run="$run/a b"
run_cmd "$BASH_BIN" "$SPAWN" --model Sonnet --project "$ROOT" --run "$run" --dry-run
named="$(sed -n 's/^Write report\.md to \(.*\)\/report\.md before you exit\..*/\1/p' "$run/prompt.md" | tail -n 1)"
want="$(cd "$run" && pwd -P)"
if has_bin cygpath; then want="$(cygpath -m "$want")"; fi
quoted="$(printf '%q' "$named")"
if [[ "$ec" -eq 0 && -n "$named" && "$named" == "$want" && "$out" == *"--add-dir $quoted "* && "$out" == *"$quoted"'\ before'* ]]; then
  ok "prompt, claude hint and --add-dir name one native run dir"
else
  fail_msg "run dir in prompt (named=$named want=$want out=$out err=$err)"
fi

new_run
run_cmd env PATH="$STUBS:$PATH" STUB_NATIVE_REPORT=1 STUB_PYTHON="$PYTHON" "$BASH_BIN" "$SPAWN" --model Astra --project "$ROOT" --run "$run"
if [[ "$ec" -eq 0 && "$(cat "$run/capture-status.txt")" == ok-report && "$(head -n 1 "$run/last.md" | tr -d '\r')" == "VERDICT NATIVE_REPORT" ]]; then
  ok "capture: a native CLI writes report.md where capture reads it"
else
  fail_msg "native report path (exit=$ec status=$(cat "$run/capture-status.txt" 2>/dev/null) last=$(head -c 200 "$run/last.md" 2>/dev/null) prompt=$(tail -n 1 "$run/prompt.md" 2>/dev/null))"
fi

# --- failure classes, cool-off, ledger (status.json, scripts/runs.py) ---

# field <run> <dotted.key>: one value from status.json, "" when missing.
field() {
  "$PYTHON" - "$1/status.json" "$2" <<'PY'
import json, sys
try:
    value = json.load(open(sys.argv[1], encoding="utf-8"))
    for key in sys.argv[2].split("."):
        value = value[key]
except Exception:
    value = ""
print("" if value is None else str(value).lower() if isinstance(value, bool) else value)
PY
}
cooloff_files() { ls "$DELEGATOR_STATE/cooloff" 2>/dev/null | grep -c '\.json$' || true; }

# Limit evidence names files back to spawn.sh: a run path with a character the legacy pipe encoding
# cannot hold (東 in cp1252) or holds differently (é) must still finish as usage-limit.
uni_ok=1
for name in "café run" "東 run"; do
  new_run
  mkdir "$run/$name"
  printf 'Task\n' >"$run/$name/brief.md"
  run_cmd env PATH="$STUBS:$PATH" PYTHONIOENCODING=cp1252 STUB_FAIL='API error 402 [request_id=x]: Billing verification failed. (billing_error)' "$BASH_BIN" "$SPAWN" --model Ember --project "$ROOT" --run "$run/$name"
  if [[ "$(cat "$run/$name/capture-status.txt" 2>/dev/null)" != usage-limit || "$(field "$run/$name" state)" != finished ]]; then
    uni_ok=0
    fail_msg "non-ASCII run path '$name' (exit=$ec status=$(cat "$run/$name/capture-status.txt" 2>/dev/null) json=$(cat "$run/$name/status.json" 2>/dev/null) err=$err)"
  fi
done
if [[ "$uni_ok" -eq 1 ]]; then ok "capture: non-ASCII run paths finish as usage-limit under a cp1252 pipe"; fi


# agy takes the prompt as one argument: a brief over the OS limit is refused before launch, never cut.
new_run
"$PYTHON" -c 'import sys; open(sys.argv[1], "w").write("x" * 140000 + "\n")' "$run/brief.md"
argv_big="$run/argv-seen"
run_cmd env PATH="$STUBS:$PATH" STUB_ARGV_OUT="$argv_big" "$BASH_BIN" "$SPAWN" --backend agy --model gemini-4-neon --project "$ROOT" --run "$run"
if [[ "$ec" -eq 2 && ! -e "$argv_big" && "$(field "$run" failure_class)" == setup_error && "$(field "$run" state)" == finished ]] \
   && grep -q 'brief too long for agy' "$run/last.md"; then
  ok "agy: an over-long brief is a setup_error before launch, not a truncated prompt"
else
  fail_msg "agy long brief (exit=$ec json=$(cat "$run/status.json" 2>/dev/null) last=$(head -c 300 "$run/last.md" 2>/dev/null) err=$err)"
fi

# agy plan quota (2026-12-01): 429 on stderr was misread as no-verdict. --limit-retry
# suppresses the wait here; the wait itself is tested below.
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/agy-429" "$BASH_BIN" "$SPAWN" --backend agy --model quota-a --project "$ROOT" --run "$run" --limit-retry
quota_run="$run"
if [[ "$(cat "$run/capture-status.txt")" == usage-limit && "$(field "$run" failure_class)" == usage_limit \
   && "$(field "$run" retryable)" == true && -n "$(field "$run" reset_at)" && "$(cooloff_files)" == 1 ]]; then
  ok "agy 429 fixture: usage_limit with reset_at, and a cool-off file"
else
  fail_msg "agy 429 (exit=$ec status=$(cat "$run/capture-status.txt" 2>/dev/null) json=$(cat "$run/status.json" 2>/dev/null) err=$err)"
fi

# The same CLI and model then fails fast without launching (exit 75), not probing the quota.
new_run
start_s=$SECONDS
run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/agy-429" "$BASH_BIN" "$SPAWN" --backend agy --model quota-a --project "$ROOT" --run "$run"
if [[ "$ec" -eq 75 && $((SECONDS - start_s)) -le 5 && ! -e "$run/events.jsonl" && "$(field "$run" cooloff)" == true \
   && "$(head -n 1 "$run/last.md")" == *"BLOCKED: usage/rate limit"* && "$err" == *"cooling off until"* ]]; then
  ok "cool-off: a second spawn of that CLI and model exits 75 before launch"
else
  fail_msg "cool-off (exit=$ec last=$(head -c 300 "$run/last.md" 2>/dev/null) err=$err)"
fi

# A cool-off past its reset is ignored.
"$PYTHON" - "$DELEGATOR_STATE/cooloff" <<'PY'
import json, pathlib, sys
for path in pathlib.Path(sys.argv[1]).glob("*.json"):
    data = json.loads(path.read_text(encoding="utf-8"))
    data["reset_epoch"] = 1
    path.write_text(json.dumps(data), encoding="utf-8")
PY
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/agy-429" "$BASH_BIN" "$SPAWN" --backend agy --model quota-a --project "$ROOT" --run "$run" --limit-retry
if [[ "$ec" -ne 75 && -s "$run/events.jsonl" ]]; then ok "cool-off: an expired cool-off is ignored"; else fail_msg "expired cool-off (exit=$ec err=$err)"; fi

# With a saved session, a short reset waits once and resumes that same conversation.
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/agy-429" STUB_RESET=1s DELEGATOR_WAIT_BUFFER=0 "$BASH_BIN" "$SPAWN" --backend agy --model quota-b --project "$ROOT" --run "$run" --loop L1 --round 3
if [[ "$ec" -eq 0 && "$(cat "$run/capture-status.txt")" == ok && "$(head -n 1 "$run/last.md")" == "VERDICT — RESUMED" \
   && "$err" == *"waiting 1s then resuming 11111111-2222-4333-8444-555555555555"* && "$(field "$run" resumed)" == true \
   && "$(field "$run" tokens.input)" == 10 ]]; then
  ok "agy 429 with a saved session: waits once, resumes the same conversation"
else
  fail_msg "agy wait (exit=$ec status=$(cat "$run/capture-status.txt" 2>/dev/null) last=$(head -c 200 "$run/last.md" 2>/dev/null) err=$err)"
fi

# --no-limit-wait (health canaries): the same short reset is reported, never waited for.
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/agy-429" STUB_RESET=1s DELEGATOR_WAIT_BUFFER=0 "$BASH_BIN" "$SPAWN" --backend agy --model quota-n --project "$ROOT" --run "$run" --no-limit-wait
if [[ "$ec" -ne 0 && "$(cat "$run/capture-status.txt")" == usage-limit && "$(field "$run" failure_class)" == usage_limit \
   && "$err" != *"waiting"* && ! -e "$run/wait-run.txt" && "$(field "$run" resumed)" == false ]]; then
  ok "--no-limit-wait: a limit with a short reset ends the run, no wait, no resume"
else
  fail_msg "--no-limit-wait (exit=$ec status=$(cat "$run/capture-status.txt" 2>/dev/null) err=$err)"
fi
rm -f "$DELEGATOR_STATE"/cooloff/agy--quota-n*

# Grok headless denial (19 of 49 runs): steer with a prompt footer, classify, and tell the parent to resume.
proj="$(mktemp -d "${TMPDIR:-/tmp}/hs-proj.XXXXXX")"
WORK+=("$proj")
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_TRUSTED=true STUB_FIXTURE="$FIX/grok-denial" "$BASH_BIN" "$SPAWN" --model "Grok 4.7" --project "$proj" --run "$run"
if [[ "$(cat "$run/capture-status.txt")" == no-verdict && "$(field "$run" failure_class)" == permission_error \
   && "$(cat "$run/last.md")" == *"WARNING (spawn.sh): failure class permission_error"*"--resume-id"* \
   && "$(cat "$run/prompt.md")" == *"headless"*"file tools"* ]]; then
  ok "grok denial fixture: permission_error, resume hint, file-tool footer"
else
  fail_msg "grok denial (status=$(cat "$run/capture-status.txt" 2>/dev/null) json=$(cat "$run/status.json" 2>/dev/null) last=$(cat "$run/last.md" 2>/dev/null))"
fi
# Web fetches of PDFs and some sites also need approval headless (2026-12).
if [[ "$(cat "$run/prompt.md")" == *"Do not download PDFs or other files."*"skip it and say so in the report"* ]]; then
  ok "grok footer: no downloads; skip a page or command that needs approval"
else
  fail_msg "grok footer ($(tail -c 400 "$run/prompt.md"))"
fi

# A grok 402 "balance exhausted" was a stale login (2026-12): the login check decides.
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_TRUSTED=true STUB_FIXTURE="$FIX/grok-402-login" STUB_AUTH='You are not authenticated.' \
  "$BASH_BIN" "$SPAWN" --model "Grok 4.7" --project "$proj" --run "$run"
stale_class="$(field "$run" failure_class)"; stale_retry="$(field "$run" retryable)"; stale_last="$(cat "$run/last.md")"
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_TRUSTED=true STUB_FIXTURE="$FIX/grok-402-login" \
  "$BASH_BIN" "$SPAWN" --model "Grok 4.7" --project "$proj" --run "$run"
if [[ "$stale_class" == auth_error && "$stale_retry" == false && "$stale_last" == *"not a billing block"*"re-login"*"--resume-id"* \
   && "$(field "$run" failure_class)" == usage_limit && "$(field "$run" retryable)" == false && -z "$(ls "$DELEGATOR_STATE/cooloff" 2>/dev/null | grep "^grok--.*\.json$" || true)" ]]; then
  ok "grok 402: not authenticated -> auth_error with a re-login hint; logged in -> billing block"
else
  fail_msg "grok 402 (stale=$stale_class/$stale_retry last=$stale_last billing=$(field "$run" failure_class))"
fi

# One "not authenticated" answer while grok refreshes its token is not a login problem: two in a row are.
flap="$(mktemp -u "${TMPDIR:-/tmp}/hs-flap.XXXXXX")"; WORK+=("$flap")
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_TRUSTED=true STUB_FIXTURE="$FIX/grok-402-login" STUB_AUTH_FLAP="$flap" \
  "$BASH_BIN" "$SPAWN" --model "Grok 4.7" --project "$proj" --run "$run"
if [[ -e "$flap" && "$(field "$run" failure_class)" == usage_limit && "$(cat "$run/last.md")" != *"not a billing block"* \
   && "$(cat "$run/login-check.txt")" == *"logged in"* ]]; then
  ok "grok 402: a single not-authenticated answer (token refresh) stays a billing block"
else
  fail_msg "grok login flap (class=$(field "$run" failure_class) check=$(cat "$run/login-check.txt" 2>/dev/null))"
fi
# Review r2 F10: a login answer that also names a limit, or checks that time out after printing
# "not authenticated", confirm nothing: only two completed auth_error answers make it auth_error.
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_TRUSTED=true STUB_FIXTURE="$FIX/grok-402-login" STUB_AUTH=$'You are not authenticated.\nHTTP 429 Too Many Requests' \
  "$BASH_BIN" "$SPAWN" --model "Grok 4.7" --project "$proj" --run "$run"
mixed_class="$(field "$run" failure_class)"; mixed_confirmed="$( [[ -e "$run/login-confirmed.txt" ]] && echo yes || echo no )"
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_TRUSTED=true STUB_FIXTURE="$FIX/grok-402-login" STUB_AUTH='You are not authenticated.' STUB_AUTH_SLEEP=20 \
  DELEGATOR_PROBE_TIMEOUT=1 "$BASH_BIN" "$SPAWN" --model "Grok 4.7" --project "$proj" --run "$run"
if [[ "$mixed_class" == usage_limit && "$mixed_confirmed" == no && "$(field "$run" failure_class)" == usage_limit \
   && ! -e "$run/login-confirmed.txt" && "$(cat "$run/last.md")" != *"not a billing block"* ]]; then
  ok "grok 402: a mixed or timed-out login answer does not confirm auth_error"
else
  fail_msg "grok ambiguous login (mixed=$mixed_class/$mixed_confirmed timed-out=$(field "$run" failure_class))"
fi

# grok inspect has a hard wall clock (a hung or TERM-ignoring inspect cannot stall the run) ...
new_run
probe_start=$SECONDS
run_cmd env PATH="$STUBS:$PATH" STUB_INSPECT_SLEEP=30 STUB_INSPECT_IGNORE_TERM=1 DELEGATOR_PROBE_TIMEOUT=1 \
  "$BASH_BIN" "$SPAWN" --model "Grok 4.7" --project "$proj" --run "$run"
probe_secs=$((SECONDS - probe_start))
if [[ "$ec" -eq 0 && "$probe_secs" -le 12 && "$(cat "$run/last.md")" == "VERDICT — GROK_OK"*"could not confirm trust"* ]]; then
  ok "grok inspect: killed at its deadline, trust unknown, the run goes on"
else
  fail_msg "grok inspect deadline (exit=$ec secs=$probe_secs last=$(cat "$run/last.md" 2>/dev/null))"
fi
# ... and a cancel during it ends the spawn at once.
new_run
env PATH="$STUBS:$PATH" STUB_INSPECT_SLEEP=20 STUB_READY="$run/ready" "$BASH_BIN" "$SPAWN" --model "Grok 4.7" --project "$proj" --run "$run" >/dev/null 2>&1 & spawn_pid=$!
started=0; wait_for "$run/ready.inspect" && started=1
cancel_start=$SECONDS
kill -TERM "$spawn_pid" 2>/dev/null || true
wait "$spawn_pid" && probe_ec=0 || probe_ec=$?
cancel_secs=$((SECONDS - cancel_start))
if [[ "$started" -eq 1 && "$probe_ec" -eq 143 && "$cancel_secs" -le 4 && "$(field "$run" failure_class)" == cancelled \
   && -z "$(ls -A "$proj" | grep delegate-brief || true)" ]]; then
  ok "grok inspect: SIGTERM during the trust check exits 143 at once"
else
  fail_msg "cancel during grok inspect (started=$started exit=$probe_ec secs=$cancel_secs json=$(cat "$run/status.json" 2>/dev/null))"
fi

# Two grok runs in one project at once each keep their own prompt copy (2026-12-01 race).
new_run; run_a="$run"; new_run; run_b="$run"
env PATH="$STUBS:$PATH" STUB_TRUSTED=true STUB_SLEEP=1 "$BASH_BIN" "$SPAWN" --model "Grok 4.7" --project "$proj" --run "$run_a" >/dev/null 2>&1 & pid_a=$!
sleep 0.3
env PATH="$STUBS:$PATH" STUB_TRUSTED=true STUB_SLEEP=0 "$BASH_BIN" "$SPAWN" --model "Grok 4.7" --project "$proj" --run "$run_b" >/dev/null 2>&1 && ec_b=0 || ec_b=$?
wait "$pid_a" && ec_a=0 || ec_a=$?
if [[ "$ec_a" -eq 0 && "$ec_b" -eq 0 && "$(cat "$run_a/capture-status.txt")" == ok && "$(cat "$run_b/capture-status.txt")" == ok \
   && -z "$(ls -A "$proj" | grep delegate-brief || true)" ]]; then
  ok "grok: parallel runs in one project use separate prompt copies"
else
  fail_msg "grok race (a=$ec_a b=$ec_b a_err=$(cat "$run_a/stderr.log" 2>/dev/null) b_err=$(cat "$run_b/stderr.log" 2>/dev/null))"
fi

# Claude prints JSON (--output-format json): .result is the answer, usage goes to status.json.
capture '{"type":"result","is_error":false,"result":"VERDICT — JSON_OK\nbody","usage":{"input_tokens":12,"cache_read_input_tokens":3,"output_tokens":4},"total_cost_usd":0.0123}' '' Sonnet
if [[ "$(cat "$run/capture-status.txt")" == ok && "$(head -n 1 "$run/last.md")" == "VERDICT — JSON_OK" \
   && "$(field "$run" tokens.input)" == 12 && "$(field "$run" tokens.cached_input)" == 3 && "$(field "$run" tokens.cost_usd)" == 0.0123 ]]; then
  ok "claude: JSON result captured, tokens and cost recorded"
else
  fail_msg "claude json (status=$(cat "$run/capture-status.txt" 2>/dev/null) last=$(head -c 200 "$run/last.md") json=$(cat "$run/status.json"))"
fi

capture '' '' Astra
if [[ "$(field "$run" tokens.input)" == 100 && "$(field "$run" tokens.cached_input)" == 40 && "$(field "$run" tokens.output)" == 7 ]]; then
  ok "codex: tokens from turn.completed usage"
else
  fail_msg "codex tokens (json=$(cat "$run/status.json"))"
fi

# A provider safety refusal is its own class, also on a resume, never "exact resume failed" (2026-12).
codex_seed="$run"
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/codex-policy-refusal" "$BASH_BIN" "$SPAWN" --model Astra --project "$ROOT" --run "$run"
fresh_class="$(field "$run" failure_class)"; fresh_last="$(cat "$run/last.md")"
new_run
cp "$codex_seed/session-id" "$codex_seed/session.json" "$run/"
printf 'VERDICT — PARTIAL\nreview so far\n' >"$run/report.md"
run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/codex-policy-refusal" "$BASH_BIN" "$SPAWN" --model Astra --project "$ROOT" --run "$run" \
  --resume-id 0b7e7c6e-1f2a-4c3d-9e8f-123456789abc
if [[ "$fresh_class" == policy_refusal && "$fresh_last" == *"failure class policy_refusal"*"Never raise effort"* \
   && "$(field "$run" failure_class)" == policy_refusal && "$(field "$run" retryable)" == false \
   && "$(cat "$run/last.md")" == "VERDICT — PARTIAL"* && "$(cat "$run/last.md")" != *"exact resume failed"* ]]; then
  ok "codex safety refusal: policy_refusal, not retryable, the resume keeps its report"
else
  fail_msg "policy refusal (fresh=$fresh_class resume=$(field "$run" failure_class) last=$(head -c 300 "$run/last.md") err=$err)"
fi

# Review r5 R5-1: on a resume, the exact-resume diagnostic and finish make one decision. A saved
# VERDICT with a 429 on stderr only (no final error event) keeps the diagnostic, usage_limit and the
# 2 h cool-off; so does a retried 429 followed by a fatal persistence error.
for fixture in codex-resume-verdict-stderr-429 codex-resume-429-then-persist-error; do
  new_run
  cp "$codex_seed/session-id" "$codex_seed/session.json" "$run/"
  run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/$fixture" "$BASH_BIN" "$SPAWN" --model Astra --project "$ROOT" --run "$run" \
    --resume-id 0b7e7c6e-1f2a-4c3d-9e8f-123456789abc --no-limit-wait
  cool_reset="$("$PYTHON" - "$DELEGATOR_STATE/cooloff" <<'PY'
import json, sys
from datetime import datetime
from pathlib import Path
found = [json.loads(p.read_text(encoding="utf-8")) for p in Path(sys.argv[1]).glob("codex--*.json")]
print(int(datetime.fromisoformat(found[0]["reset_at"]).timestamp() - datetime.now().timestamp()) if found else -1)
PY
)"
  want_cool=1; [[ "$fixture" == codex-resume-verdict-stderr-429 && "$cool_reset" -lt 7000 ]] && want_cool=0
  # Review r6 R6-1: the 429 the CLI retried before the disk error leaves no cool-off.
  [[ "$fixture" == codex-resume-429-then-persist-error && "$cool_reset" -ne -1 ]] && want_cool=0
  if [[ "$ec" -ne 0 && "$(cat "$run/last.md")" == *"exact resume failed"* && "$(field "$run" failure_class)" == usage_limit && "$want_cool" == 1 ]]; then
    ok "codex resume ($fixture): the exact-resume diagnostic stays; usage_limit and its cool-off are kept"
  else
    fail_msg "resume $fixture (exit=$ec class=$(field "$run" failure_class) cool=$cool_reset last=$(head -c 300 "$run/last.md"))"
  fi
  rm -f "$DELEGATOR_STATE"/cooloff/codex--*
done

# --- one limit decision (review r6): runs.py decide -> decision.json ---

# dfield <run> <key>: one value from decision.json, "" when missing.
dfield() {
  "$PYTHON" - "$1/decision.json" "$2" <<'PY'
import json, sys
try:
    value = json.load(open(sys.argv[1], encoding="utf-8"))[sys.argv[2]]
except Exception:
    value = ""
print("" if value is None else str(value).lower() if isinstance(value, bool) else value)
PY
}
# Seconds until the codex cool-off ends, -1 when there is none.
codex_cool_left() {
  "$PYTHON" - "$DELEGATOR_STATE/cooloff" <<'PY'
import json, sys
from datetime import datetime
from pathlib import Path
found = [json.loads(p.read_text(encoding="utf-8")) for p in Path(sys.argv[1]).glob("codex--*.json")]
print(int(datetime.fromisoformat(found[0]["reset_at"]).timestamp() - datetime.now().timestamp()) if found else -1)
PY
}

# Review r6 R6-1: a failed resume with a saved VERDICT and no final error event. The cool-off's reset
# comes from the unresolved limit on stderr alone: never from the report's prose ("retry in 10s", a
# release date), never from a 429 the CLI got past (a completed turn, then a fatal disk error).
while IFS='|' read -r fixture low high; do
  new_run
  cp "$codex_seed/session-id" "$codex_seed/session.json" "$run/"
  run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/$fixture" "$BASH_BIN" "$SPAWN" --model Astra --project "$ROOT" --run "$run" \
    --resume-id 0b7e7c6e-1f2a-4c3d-9e8f-123456789abc --no-limit-wait
  left="$(codex_cool_left)"
  want_reset=1; [[ "$low" -lt 0 && ( -n "$(field "$run" reset_at)" || "$(field "$run" retryable)" != false ) ]] && want_reset=0
  if [[ "$ec" -ne 0 && "$left" -ge "$low" && "$left" -le "$high" && "$want_reset" == 1 && "$(cat "$run/last.md")" == *"exact resume failed"* \
     && "$(field "$run" failure_class)" == "$(dfield "$run" class)" && "$(dfield "$run" wait_eligible)" == false ]]; then
    ok "codex resume ($fixture): the reset is read from the unresolved limit only (cool-off left: ${left/#-1/none})"
  else
    fail_msg "resume $fixture (exit=$ec cool=$left want=$low..$high class=$(field "$run" failure_class) reset_at=$(field "$run" reset_at) decision=$(cat "$run/decision.json" 2>/dev/null))"
  fi
  rm -f "$DELEGATOR_STATE"/cooloff/codex--*
done <<'EOF_ROWS'
codex-resume-verdict-prose-reset|7000|7300
codex-resume-completed-persist-error-date|-1|-1
codex-resume-completed-retry-after|-1|-1
EOF_ROWS

# Review r6 R6-2: an explicit resume, a saved VERDICT, a 429 with a 1 s reset on stderr only, exit 1,
# waiting enabled: the wrapper waits once and resumes the same thread, which then finishes.
new_run
cp "$codex_seed/session-id" "$codex_seed/session.json" "$run/"
once="$(mktemp -u "${TMPDIR:-/tmp}/hs-once.XXXXXX")"; WORK+=("$once")
run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/codex-resume-verdict-stderr-429-1s" STUB_FIXTURE_ONCE="$once" DELEGATOR_WAIT_BUFFER=0 \
  "$BASH_BIN" "$SPAWN" --model Astra --project "$ROOT" --run "$run" --resume-id 0b7e7c6e-1f2a-4c3d-9e8f-123456789abc
if [[ "$ec" -eq 0 && "$err" == *"usage limit, waiting 1s then resuming 0b7e7c6e-1f2a-4c3d-9e8f-123456789abc"* && -s "$run/wait-run.txt" \
   && "$(head -n 1 "$run/last.md")" == "VERDICT — CODEX_OK" && "$(field "$run" failure_class)" == none \
   && "$(dfield "$run" class)" == usage_limit && "$(dfield "$run" wait_eligible)" == true && "$(dfield "$run" rewrite)" == resume-failed ]]; then
  ok "codex resume: a stderr-only limit with a short reset waits once and resumes the same thread"
else
  fail_msg "stderr-only limit on a resume (exit=$ec err=$err class=$(field "$run" failure_class) last=$(head -c 200 "$run/last.md" 2>/dev/null) decision=$(cat "$run/decision.json" 2>/dev/null))"
fi
rm -f "$DELEGATOR_STATE"/cooloff/codex--*
# The same limit again on the resumed launch: a second limit stops, after exactly one resume.
new_run
cp "$codex_seed/session-id" "$codex_seed/session.json" "$run/"
run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/codex-resume-verdict-stderr-429-1s" DELEGATOR_WAIT_BUFFER=0 \
  "$BASH_BIN" "$SPAWN" --model Astra --project "$ROOT" --run "$run" --resume-id 0b7e7c6e-1f2a-4c3d-9e8f-123456789abc
second="$(cat "$run/wait-run.txt" 2>/dev/null | tr -d '\r\n' || true)"
if [[ "$ec" -ne 0 && "$err" == *"usage limit, waiting 1s then resuming"* && "$(field "$run" failure_class)" == usage_limit \
   && -n "$second" && "$(dfield "$second" no_wait)" == "second limit" && ! -e "$second/wait-run.txt" ]]; then
  ok "codex resume: the stderr-only limit again after the wait is a second limit and stops"
else
  fail_msg "second stderr-only limit (exit=$ec err=$err class=$(field "$run" failure_class) second=$second decision=$(cat "$second/decision.json" 2>/dev/null))"
fi
rm -f "$DELEGATOR_STATE"/cooloff/codex--*

# Review r6 R6-3: a clock-time reset on its own line ("Try again at 18:40") stays in the evidence.
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/codex-final-429-clock-line" "$BASH_BIN" "$SPAWN" --model Astra --project "$ROOT" --run "$run" --no-limit-wait
clock_evidence="$(cat "$DELEGATOR_STATE"/cooloff/codex--*.json 2>/dev/null | "$PYTHON" -c 'import json, sys; print(json.load(sys.stdin).get("evidence", ""))' 2>/dev/null || true)"
if [[ "$clock_evidence" == *"too many requests"*"Try again at 18:40"* && -n "$(field "$run" reset_at)" ]]; then
  ok "codex: a clock-time reset on its own line: the cool-off evidence keeps both lines"
else
  fail_msg "clock-line limit evidence ($clock_evidence reset_at=$(field "$run" reset_at))"
fi
rm -f "$DELEGATOR_STATE"/cooloff/codex--*

# The decision itself (registry.run_decision), and the split of an error stream into limits the CLI
# got past and the limit it ended on (registry.unresolved_limit).
decisions="$(DELEGATOR_WAIT_BUFFER=0 "$PYTHON" - "$ROOT/scripts" <<'PY'
import sys
from datetime import datetime
sys.path.insert(0, sys.argv[1])
import registry as reg
now = datetime(2026, 9, 22, 12, 0, 0)
def decide(**inp):
    base = {"exit": 1, "capture": "no-verdict", "backend": "codex", "has_session": True}
    return reg.run_decision(dict(base, **inp), now, 1000.0)
def left(d):
    return None if d["reset_epoch"] is None else int(d["reset_epoch"] - 1000)
retried = "stream error: 429 Too Many Requests; retrying in 1s\n"
checks = {
    "retry note closes the limit": reg.unresolved_limit(retried + "Error: failed to persist session rollout") == "",
    "a later error closes the limit": reg.unresolved_limit("HTTP 429 Too Many Requests\nRetry-After: 30\nError: disk full") == "",
    "a named failure closes the limit": reg.unresolved_limit("HTTP 429, try again in 5s\nstream disconnected before completion") == "",
    "final limit keeps its reset line": reg.unresolved_limit("starting\nHTTP 429: too many requests\nTry again at 18:40")
    == "HTTP 429: too many requests\nTry again at 18:40",
    "an error line with the reset continues the limit": reg.unresolved_limit("429 Too Many Requests\nerror: try again in 2h")
    == "429 Too Many Requests\nerror: try again in 2h",
    "only the limit after the retry": reg.unresolved_limit(retried + "HTTP 429: too many requests, try again in 2h")
    == "HTTP 429: too many requests, try again in 2h",
}
d = decide(stderr=retried + "HTTP 429: too many requests, try again in 2h")
checks["stderr: retried 1s, final 2h"] = (d["class"], left(d), d["wait_eligible"], d["wait_seconds"]) == ("usage_limit", 7200, True, 7200)
d = decide(stderr=retried + "Error: failed to persist session rollout: No space left on device")
checks["stderr: only a retried limit has no reset"] = (left(d), d["retryable"], d["wait_eligible"]) == (None, False, False)
d = decide(stderr="HTTP 429: too many requests, try again in 30s", turn_completed=True)
checks["a completed turn got past its 429"] = (left(d), d["wait_eligible"]) == (None, False)
prose = "You have hit your session limit - resets in 20 minutes"
d = decide(backend="claude", capture="usage-limit", stdout=prose)
checks["claude: the limit message on stdout counts"] = (d["class"], left(d), d["source"], d["wait_eligible"]) == ("usage_limit", 1200, "stdout.md", True)
d = decide(backend="codex", capture="usage-limit", stdout=prose)
checks["codex: the last message is prose, no reset"] = (d["class"], left(d), d["wait_eligible"]) == ("usage_limit", None, False)
d = decide(backend="claude", capture="ok", stdout="VERDICT - OK\nretry in 10s", stderr="HTTP 429, try again in 2h", resume=True)
checks["a report is never a reset source"] = (d["class"], left(d), d["rewrite"], d["source"]) == ("usage_limit", 7200, "resume-failed", "stderr.log")
d = decide(backend="claude", capture="ok", stdout="VERDICT - OK", stderr="HTTP 429, try again in 2h", exit=0)
checks["a VERDICT with exit 0 is no limit"] = (d["class"], left(d), d["rewrite"]) == ("none", None, "")
d = decide(stderr="HTTP 402 payment required\nRetry-After: 30")
checks["billing block: no reset"] = (d["class"], left(d), d["retryable"]) == ("usage_limit", None, False)
term = '{"message": "exceeded retry limit, last status: 429 Too Many Requests; try again in 60s"}'
flags = {"limit_retry": "second limit", "no_limit_wait": "--no-limit-wait", "capture_exit": "session capture failed"}
for flag, why in flags.items():
    d = decide(terminal=term, **{flag: 2 if flag == "capture_exit" else True})
    checks["no wait: " + why] = (d["class"], left(d), d["wait_eligible"], d["no_wait"]) == ("usage_limit", 60, False, why)
d = decide(terminal=term, has_session=False)
checks["no wait: no saved session"] = (left(d), d["no_wait"]) == (60, "no saved session")
d = decide(terminal=term, capture="ok", capture_exit=2)
checks["failed capture replaces a report, keeps the reset"] = (d["rewrite"], left(d)) == ("capture-failed", 60)
d = decide(terminal=term, capture="usage-limit", capture_exit=2)
checks["failed capture is added to a limit report"] = d["rewrite"] == "capture-warning"
d = decide(terminal='{"message": "flagged for possible cybersecurity risk"}', stderr="HTTP 429, try again in 1s")
checks["final refusal after a 429"] = (d["class"], left(d), d["wait_eligible"]) == ("policy_refusal", None, False)
d = decide(terminal='{"message": "maximum context length exceeded"}', stderr="HTTP 429, try again in 1s")
checks["unclassified final error after a 429"] = (d["class"], left(d)) == ("no_verdict", None)
d = decide(terminal='{"message": "last status: 429 Too Many Requests"}', stderr="HTTP 429, try again in 1s")
checks["final limit without a reset borrows none"] = (d["class"], left(d), d["retryable"]) == ("usage_limit", None, False)
d = decide(terminal=term, reason="timeout")
checks["a timeout is no limit"] = (d["class"], left(d), d["wait_eligible"]) == ("timeout", None, False)
d = decide(stderr="HTTP 429, resets in 3 days")
checks["reset beyond 24h: cool-off, no wait"] = (left(d), d["wait_eligible"]) == (259200, False)
print(" ".join(name.replace(" ", "_") for name, good in checks.items() if not good) or "all-ok")
PY
)"
if [[ "$decisions" == all-ok ]]; then ok "decision: one result for class, reset, evidence and wait"; else fail_msg "decision cases failed: $decisions"; fi

# A retried 429, then a safety refusal that ends the turn: the final error wins (review 2026-12-18).
# Before, the 429 made it a usage limit and the wrapper waited and resumed the refused task.
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/codex-429-then-refusal" DELEGATOR_WAIT_BUFFER=0 "$BASH_BIN" "$SPAWN" --model Astra --project "$ROOT" --run "$run"
if [[ "$ec" -ne 0 && "$(field "$run" failure_class)" == policy_refusal && "$(field "$run" retryable)" == false \
   && "$(cat "$run/capture-status.txt")" != usage-limit && "$err" != *"waiting"* && ! -e "$run/wait-run.txt" \
   && "$(cat "$run/last.md")" == *"failure class policy_refusal"* && -z "$(ls "$DELEGATOR_STATE/cooloff" 2>/dev/null | grep '^codex--.*\.json$' || true)" ]]; then
  ok "codex: a retried 429, then a final refusal: policy_refusal, no cool-off, never a limit wait"
else
  fail_msg "429 then refusal (exit=$ec class=$(field "$run" failure_class) status=$(cat "$run/capture-status.txt" 2>/dev/null) err=$err last=$(head -c 300 "$run/last.md"))"
fi
terminal="$("$PYTHON" - "$ROOT/scripts" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
import registry as reg
errs = "exceeded retry limit, last status: 429 Too Many Requests; try again in 1s\nflagged for possible cybersecurity risk\n"
print(reg.classify("no-verdict", errs, terminal="This request was flagged for possible cybersecurity risk.\n"),
      reg.classify("no-verdict", errs, terminal="last status: 429 Too Many Requests"), reg.classify("no-verdict", errs))
PY
)"
if [[ "$terminal" == "policy_refusal usage_limit usage_limit" ]]; then ok "classify: a terminal refusal outranks an earlier 429"; else fail_msg "terminal class ($terminal)"; fi

# Review r2 F1: a retried 429, then a final error that no pattern names: not a limit, no wait.
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/codex-429-then-context" DELEGATOR_WAIT_BUFFER=0 "$BASH_BIN" "$SPAWN" --model Astra --project "$ROOT" --run "$run"
if [[ "$ec" -ne 0 && "$(field "$run" failure_class)" == no_verdict && "$(cat "$run/capture-status.txt")" != usage-limit \
   && "$err" != *"waiting"* && ! -e "$run/wait-run.txt" && "$(cat "$run/last.md")" == *"ended on an error: Invalid request: maximum context length"* \
   && -z "$(ls "$DELEGATOR_STATE/cooloff" 2>/dev/null | grep '^codex--.*\.json$' || true)" ]]; then
  ok "codex: a retried 429, then an unclassified final error: no_verdict, no wait, no cool-off"
else
  fail_msg "429 then context error (exit=$ec class=$(field "$run" failure_class) status=$(cat "$run/capture-status.txt" 2>/dev/null) err=$err)"
fi

# Review r2 F2: the final 429's reset (2 h) counts, not the retried one's (1 s): cool-off and wait.
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/codex-429-then-final-429" DELEGATOR_WAIT_BUFFER=0 "$BASH_BIN" "$SPAWN" --model Astra --project "$ROOT" --run "$run" --no-limit-wait
reset_in="$("$PYTHON" - "$run/status.json" <<'PY'
import json, sys
from datetime import datetime
at = json.load(open(sys.argv[1], encoding="utf-8")).get("reset_at")
print(int(datetime.fromisoformat(at).timestamp() - datetime.now().timestamp()) if at else -1)
PY
)"
decision="$(DELEGATOR_WAIT_BUFFER=0 "$PYTHON" "$ROOT/scripts/registry.py" limit --terminal "$run/terminal-error.log" "$run/last.md" "$run/provider-errors.log")"
cool_evidence="$(cat "$DELEGATOR_STATE"/cooloff/codex--*.json 2>/dev/null | "$PYTHON" -c 'import json, sys; print(json.load(sys.stdin).get("evidence", ""))' 2>/dev/null || true)"
if [[ "$(field "$run" failure_class)" == usage_limit && "$reset_in" -ge 7000 && "$decision" == "wait 72"* ]]; then
  ok "codex: a retried 429 (1s), then a final 429 (2h): cool-off and wait use the final reset"
else
  fail_msg "final 429 reset (class=$(field "$run" failure_class) reset_in=$reset_in decision=$decision)"
fi
# Review r3 L1: the cool-off quotes the diagnostic its reset came from.
if [[ "$cool_evidence" == *"try again in 2h"* && "$cool_evidence" != *"1s"* ]]; then
  ok "codex: the cool-off evidence is the final limit error"
else
  fail_msg "cool-off evidence ($cool_evidence)"
fi
rm -f "$DELEGATOR_STATE"/cooloff/codex--*

# Review r2 F8: a VERDICT, then the turn fails with a 503 and exit 0: provider_error, not none.
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/codex-verdict-then-503" "$BASH_BIN" "$SPAWN" --model Astra --project "$ROOT" --run "$run"
if [[ "$(field "$run" failure_class)" == provider_error && "$(head -n 1 "$run/last.md")" == "VERDICT — CODEX_OK" \
   && "$(cat "$run/last.md")" == *"ended on an error after the report above was written: unexpected status 503"* ]]; then
  ok "codex: a VERDICT never masks the final error (503 after the report: provider_error, report partial)"
else
  fail_msg "verdict then 503 (exit=$ec class=$(field "$run" failure_class) last=$(cat "$run/last.md" 2>/dev/null))"
fi

# Review r3 B1: a VERDICT saved before a final 429 with a known reset keeps the wait and resume.
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/codex-report-then-429" DELEGATOR_WAIT_BUFFER=0 "$BASH_BIN" "$SPAWN" --model Astra --project "$ROOT" --run "$run"
# Review r4 R4-3: the resumed attempt hits the limit again: last.md reports that limit and the
# partial VERDICT, never "exact resume failed".
if [[ "$err" == *"usage limit, waiting 1s then resuming 0b7e7c6e-1f2a-4c3d-9e8f-123456789abc"* && -s "$run/wait-run.txt" \
   && "$(field "$run" failure_class)" == usage_limit && "$(head -n 1 "$run/last.md")" == "VERDICT — CODEX_PARTIAL" \
   && "$(cat "$run/last.md")" == *"after the report above was written: exceeded retry limit, last status: 429"* \
   && "$(cat "$run/last.md")" != *"exact resume failed"* ]]; then
  ok "codex: a report saved before a final 429 keeps the wait and resume; a second limit is reported as one"
else
  fail_msg "report then 429 (exit=$ec err=$err class=$(field "$run" failure_class) last=$(cat "$run/last.md" 2>/dev/null))"
fi
rm -f "$DELEGATOR_STATE"/cooloff/codex--*

# Review r4 R4-1: a failed session capture (two thread ids) never resumes automatically; the
# failure stays visible and the limit's cool-off stays.
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/codex-conflict-then-429" DELEGATOR_WAIT_BUFFER=0 "$BASH_BIN" "$SPAWN" --model Astra --project "$ROOT" --run "$run"
if [[ "$ec" -ne 0 && "$err" != *"waiting"* && ! -e "$run/wait-run.txt" && "$(cat "$run/last.md")" == *"session capture failed"*"conflicting identities"* \
   && "$(field "$run" failure_class)" == usage_limit && -n "$(ls "$DELEGATOR_STATE/cooloff" 2>/dev/null | grep '^codex--.*\.json$' || true)" ]]; then
  ok "codex: a failed session capture blocks the automatic resume; the failure and the cool-off stay"
else
  fail_msg "conflicting ids then 429 (exit=$ec err=$err class=$(field "$run" failure_class) last=$(cat "$run/last.md" 2>/dev/null))"
fi
rm -f "$DELEGATOR_STATE"/cooloff/codex--*

# Review r5 R5-3: with no report saved, the limit report also names the failed session capture.
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/codex-conflict-then-429-noreport" DELEGATOR_WAIT_BUFFER=0 "$BASH_BIN" "$SPAWN" --model Astra --project "$ROOT" --run "$run"
if [[ "$err" != *"waiting"* && ! -e "$run/wait-run.txt" && "$(field "$run" failure_class)" == usage_limit \
   && "$(cat "$run/last.md")" == *"session capture failed"*"conflicting identities"*"No automatic resume"* \
   && "$err" == *"session capture failed"* && -n "$(ls "$DELEGATOR_STATE/cooloff" 2>/dev/null | grep '^codex--.*\.json$' || true)" ]]; then
  ok "codex: a limit run with a failed session capture says so in last.md; no resume, cool-off kept"
else
  fail_msg "conflict without report (class=$(field "$run" failure_class) err=$err last=$(cat "$run/last.md" 2>/dev/null))"
fi
rm -f "$DELEGATOR_STATE"/cooloff/codex--*

# Review r5 R5-4: the limit and its reset on two lines of one final error: the evidence keeps both.
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/codex-final-429-two-lines" "$BASH_BIN" "$SPAWN" --model Astra --project "$ROOT" --run "$run" --no-limit-wait
two_evidence="$(cat "$DELEGATOR_STATE"/cooloff/codex--*.json 2>/dev/null | "$PYTHON" -c 'import json, sys; print(json.load(sys.stdin).get("evidence", ""))' 2>/dev/null || true)"
if [[ "$two_evidence" == *"too many requests"*"Try again in 2h"* ]]; then
  ok "codex: limit and reset on separate lines: the cool-off evidence keeps both"
else
  fail_msg "two-line limit evidence ($two_evidence)"
fi
rm -f "$DELEGATOR_STATE"/cooloff/codex--*

# Review r4 R4-5: a multi-line final error: the cool-off quotes the line with the limit and reset.
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/codex-final-429-multiline" "$BASH_BIN" "$SPAWN" --model Astra --project "$ROOT" --run "$run" --no-limit-wait
multi_evidence="$(cat "$DELEGATOR_STATE"/cooloff/codex--*.json 2>/dev/null | "$PYTHON" -c 'import json, sys; print(json.load(sys.stdin).get("evidence", ""))' 2>/dev/null || true)"
if [[ "$(field "$run" failure_class)" == usage_limit && "$multi_evidence" == *"try again in 2h"* ]]; then
  ok "codex: a multi-line final limit error: the cool-off evidence is its limit line"
else
  fail_msg "multi-line limit evidence (class=$(field "$run" failure_class) evidence=$multi_evidence)"
fi
rm -f "$DELEGATOR_STATE"/cooloff/codex--*

# Review r3 B2: a final 429 with no reset never borrows the delay of a 429 the CLI already retried.
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/codex-429-then-final-429-noreset" DELEGATOR_WAIT_BUFFER=0 "$BASH_BIN" "$SPAWN" --model Astra --project "$ROOT" --run "$run"
if [[ "$(field "$run" failure_class)" == usage_limit && "$(field "$run" retryable)" == false && "$err" != *"waiting"* \
   && ! -e "$run/wait-run.txt" && -z "$(ls "$DELEGATOR_STATE/cooloff" 2>/dev/null | grep '^codex--.*\.json$' || true)" ]]; then
  ok "codex: a final 429 without a reset stops: no wait, no cool-off from an earlier retried delay"
else
  fail_msg "final 429 without reset (class=$(field "$run" failure_class) retry=$(field "$run" retryable) err=$err)"
fi
rm -f "$DELEGATOR_STATE"/cooloff/codex--*

# --help names every persistent trust change and how to cancel a background spawn.
run_cmd "$BASH_BIN" "$SPAWN" --help
if [[ "$ec" -eq 0 && "$out" == *"codex: --trust"*"Codex saves it"* && "$out" == *"grok and codex trust persists"* \
   && "$out" == *"ignores INT"*"TERM or HUP"* && "$out" == *"--no-limit-wait never waits"* ]]; then
  ok "--help: codex --trust persists; a background spawn ignores INT; --no-limit-wait"
else
  fail_msg "help ($out)"
fi
new_run
run_cmd env PATH="$STUBS:$PATH" "$BASH_BIN" "$SPAWN" --model Astra --trust-project --project "$ROOT" --run "$run"
if [[ "$ec" -eq 0 && "$err" == *"codex --trust saves trust for"* ]]; then ok "codex --trust-project says the trust is saved"; else fail_msg "codex trust notice (exit=$ec err=$err)"; fi

# Cited file:line that do not resolve are flagged; real ones, bare domains and URLs are not.
capture $'VERDICT — CITES\nSee scripts/spawn.sh:3, scripts/spawn.sh:99999, nope/missing.py:4, example.com:443 and https://example.com/a.py:7.' '' Sonnet
cites="$(cat "$run/last.md")"
if [[ "$cites" == *"WARNING (spawn.sh): 2 cited file:line"*"scripts/spawn.sh:99999 (file has"*"nope/missing.py:4 (no such file)"* \
   && "$cites" != *"spawn.sh:3 ("* && "$cites" != *"example.com:443 ("* && "$cites" != *"a.py:7 ("* ]]; then
  ok "post-run: unresolvable file:line citations are flagged"
else
  fail_msg "citations (last=$cites)"
fi

# --read-only warns when the project's git status changed during the run.
if has_bin git; then
  gproj="$(mktemp -d "${TMPDIR:-/tmp}/hs-git.XXXXXX")"
  WORK+=("$gproj")
  git -C "$gproj" init -q
  new_run
  run_cmd env PATH="$STUBS:$PATH" STUB_OUT='VERDICT — CLEAN' "$BASH_BIN" "$SPAWN" --model Sonnet --project "$gproj" --run "$run" --read-only
  clean_last="$(cat "$run/last.md")"
  new_run
  run_cmd env PATH="$STUBS:$PATH" STUB_OUT='VERDICT — TOUCHED' STUB_TOUCH=edited.txt "$BASH_BIN" "$SPAWN" --model Sonnet --project "$gproj" --run "$run" --read-only
  if [[ "$clean_last" != *WARNING* && "$(cat "$run/last.md")" == *"--read-only run changed git status"*"edited.txt"* ]]; then
    ok "--read-only: a changed git status is flagged"
  else
    fail_msg "read-only (clean=$clean_last touched=$(cat "$run/last.md"))"
  fi
  # spawn.sh's own hand-off files are not a change (28% of read-only runs warned, 2026-12) ...
  git -C "$gproj" add -A >/dev/null 2>&1; git -C "$gproj" -c user.name=t -c user.email=t@t commit -qm base >/dev/null 2>&1 || true
  new_run
  run_cmd env PATH="$STUBS:$PATH" STUB_OUT='VERDICT — HANDOFF' STUB_TOUCH=.delegate-brief-0b7e7c6e-1f2a-4c3d-9e8f-123456789abc.md \
    "$BASH_BIN" "$SPAWN" --model Sonnet --project "$gproj" --run "$run" --read-only
  handoff_last="$(cat "$run/last.md")"
  rm -f "$gproj"/.delegate-brief-*
  # ... and a warning names the other spawns active on the same project.
  SCRIPTS="$ROOT/scripts" "$PYTHON" - "$(field "$run" project)" "$$" <<'PY'
import json, os, socket, sys
sys.path.insert(0, os.environ["SCRIPTS"])
import runs
row = {"event": "start", "state": "running", "backend": "codex", "model": "gpt-other", "project": sys.argv[1],
       "run": "/elsewhere/other-run", "started": runs.now_iso(), "host": socket.gethostname(), "os": "none", "pid": int(sys.argv[2])}
runs.append_ledger(row)
PY
  new_run
  run_cmd env PATH="$STUBS:$PATH" STUB_OUT='VERDICT — SHARED' STUB_TOUCH=edited2.txt "$BASH_BIN" "$SPAWN" --model Sonnet --project "$gproj" --run "$run" --read-only
  shared_last="$(cat "$run/last.md")"
  SCRIPTS="$ROOT/scripts" "$PYTHON" -c 'import os, sys; sys.path.insert(0, os.environ["SCRIPTS"]); import runs; runs.append_ledger({"event": "end", "run": "/elsewhere/other-run", "ended": runs.now_iso()})'
  if [[ "$handoff_last" != *WARNING* && "$shared_last" == *"edited2.txt"*"Other spawns active on this project: codex gpt-other /elsewhere/other-run"* ]]; then
    ok "--read-only: hand-off files ignored; other active spawns on the project are named"
  else
    fail_msg "read-only noise (handoff=$handoff_last shared=$shared_last)"
  fi
  # Only an untracked hand-off at the project root is spawn.sh's own: a tracked file of that name, or one
  # in a subfolder, is a real change (review 2026-12-18).
  mkdir -p "$gproj/docs"; printf 'x\n' >"$gproj/docs/.delegate-report-abc.md"
  git -C "$gproj" add -A >/dev/null 2>&1; git -C "$gproj" -c user.name=t -c user.email=t@t commit -qm docs >/dev/null 2>&1 || true
  new_run
  run_cmd env PATH="$STUBS:$PATH" STUB_OUT='VERDICT — TRACKED' STUB_TOUCH=docs/.delegate-report-abc.md "$BASH_BIN" "$SPAWN" --model Sonnet --project "$gproj" --run "$run" --read-only
  tracked_last="$(cat "$run/last.md")"
  git -C "$gproj" checkout -q -- docs
  new_run
  run_cmd env PATH="$STUBS:$PATH" STUB_OUT='VERDICT — SUBDIR' STUB_TOUCH=docs/.delegate-brief-0b7e7c6e-1f2a-4c3d-9e8f-123456789abc.md "$BASH_BIN" "$SPAWN" --model Sonnet --project "$gproj" --run "$run" --read-only
  subdir_last="$(cat "$run/last.md")"
  rm -f "$gproj"/docs/.delegate-brief-*
  lines="$("$PYTHON" - "$ROOT/scripts" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
import runs
u = "0b7e7c6e-1f2a-4c3d-9e8f-123456789abc"
print([runs.handoff_line(line, prefix) for line, prefix in (
    ("?? .delegate-report-%s.md" % u, ""), ("?? sub/.harness-subagent-brief-%s.md" % u, "sub/"),
    (" M .delegate-report-%s.md" % u, ""), ("?? docs/.delegate-report-%s.md" % u, ""),
    ("?? .delegate-report-abc.md", ""), ("?? .harness-subagent-notes.md", ""))])
PY
)"
  if [[ "$tracked_last" == *"--read-only run changed git status"*"docs/.delegate-report-abc.md"* \
     && "$subdir_last" == *"--read-only run changed git status"*"docs/.delegate-brief-"* \
     && "$lines" == "[True, True, False, False, False, False]" ]]; then
    ok "--read-only: only untracked root hand-offs with a full uuid are ignored"
  else
    fail_msg "read-only hand-off filter (tracked=$tracked_last subdir=$subdir_last lines=$lines)"
  fi
else
  skip "git not on PATH (--read-only)"
fi

new_run
run_cmd "$BASH_BIN" "$SPAWN" --model Sonnet --tag 'two words' --project "$ROOT" --run "$run" --dry-run
if [[ "$ec" -eq 2 && "$err" == *"invalid --tag"* ]]; then ok "--tag is a token"; else fail_msg "--tag (exit=$ec err=$err)"; fi

# The local ledger feeds stats, loops and active.
run_cmd "$PYTHON" "$ROOT/scripts/runs.py" stats --by backend
stats="$out"
run_cmd "$PYTHON" "$ROOT/scripts/runs.py" loops
loops="$out"
run_cmd "$PYTHON" "$ROOT/scripts/runs.py" active
if [[ "$stats" == *$'\nagy\t'* && "$stats" == *"usage_limit="* && "$loops" == *$'L1\t3\t'* && "$ec" -eq 0 && "$(printf '%s\n' "$out" | wc -l | tr -d ' ')" == 1 ]]; then
  ok "ledger: stats by backend, rounds per loop, nothing left active"
else
  fail_msg "ledger (stats=$stats loops=$loops active=$out)"
fi
new_run
run_cmd env DELEGATOR_LEDGER=0 PATH="$STUBS:$PATH" STUB_OUT='VERDICT — X' "$BASH_BIN" "$SPAWN" --model Sonnet --tag nolog --project "$ROOT" --run "$run"
if ! grep -q '"nolog"' "$DELEGATOR_STATE/runs.jsonl" && [[ "$(field "$run" failure_class)" == none ]]; then
  ok "ledger: DELEGATOR_LEDGER=0 keeps status.json but writes no ledger line"
else
  fail_msg "ledger opt-out"
fi
new_run
run_cmd env HARNESS_SUBAGENT_LEDGER=0 PATH="$STUBS:$PATH" STUB_OUT='VERDICT — X' "$BASH_BIN" "$SPAWN" --model Sonnet --tag oldname --project "$ROOT" --run "$run"
if [[ "$ec" -eq 0 ]] && ! grep -q '"oldname"' "$DELEGATOR_STATE/runs.jsonl"; then
  ok "rename: the old HARNESS_SUBAGENT_LEDGER name still works"
else
  fail_msg "old env name (exit=$ec)"
fi
new_run
# A value that spans lines must not be read as a variable name.
run_cmd env MULTILINE=$'hello\nHARNESS_SUBAGENT_RUN=fake\nend' PATH="$STUBS:$PATH" STUB_OUT='VERDICT — X' "$BASH_BIN" "$SPAWN" --model Sonnet --tag multiline --project "$ROOT" --run "$run"
if [[ "$ec" -eq 0 ]]; then
  ok "rename: a multi-line env value is not taken for an old variable name"
else
  fail_msg "multi-line env value (exit=$ec)"
fi

# A finished run dir is not reused: the rerun overwrote the first run's evidence (32 dirs, 2026-12).
before_json="$(cat "$run/status.json")"
run_cmd env PATH="$STUBS:$PATH" STUB_OUT='VERDICT — AGAIN' "$BASH_BIN" "$SPAWN" --model Sonnet --project "$ROOT" --run "$run"
if [[ "$ec" -eq 2 && "$err" == *"already holds a finished run"* && "$(cat "$run/status.json")" == "$before_json" ]]; then
  ok "a run dir with a finished status.json is refused, evidence kept"
else
  fail_msg "run dir reuse (exit=$ec err=$err)"
fi

# Rows whose spawn.sh is gone, or far past their budget, are stale; gc closes them once.
# Liveness on Windows needs the native pid (status.json winpid), which Git Bash provides.
if [[ -r "/proc/$$/winpid" && "$(field "$run" winpid)" =~ ^[0-9]+$ ]] || [[ ! -r "/proc/$$/winpid" ]]; then
  ok "status.json records the Windows pid under Git Bash"
else
  fail_msg "winpid ($(cat "$run/status.json"))"
fi
gc_state="$(mktemp -d "${TMPDIR:-/tmp}/hs-gc.XXXXXX")"; WORK+=("$gc_state")
new_run; dead_run="$run"
live_winpid=""; if [[ -r "/proc/$$/winpid" ]]; then live_winpid="$(cat "/proc/$$/winpid")"; fi
DELEGATOR_STATE="$gc_state" "$PYTHON" - "$ROOT/scripts" "$dead_run" "$$" "$live_winpid" <<'PY'
import json, socket, subprocess, sys, time
sys.path.insert(0, sys.argv[1])
import runs
gone = subprocess.Popen([sys.executable, "-c", "pass"])
gone.wait()
base = {"event": "start", "state": "running", "backend": "claude", "model": "m", "host": socket.gethostname(),
        "os": runs.os_name(), "started": runs.now_iso()}
live = dict(base, run="/r/live", pid=int(sys.argv[3]))
if sys.argv[4]:
    live["winpid"] = int(sys.argv[4])
dead = dict(base, run=sys.argv[2], pid=gone.pid, winpid=gone.pid)
old = dict(base, run="/r/old", host="elsewhere", timeout_s=60, started=runs.now_iso(time.time() - 90000))
for row in (old, live, dead):
    runs.append_ledger(row)
runs.write_json(runs.Path(sys.argv[2]) / "status.json", dict(dead, event=None))
PY
run_cmd env DELEGATOR_STATE="$gc_state" "$PYTHON" "$ROOT/scripts/runs.py" active
active_before="$out"
run_cmd env DELEGATOR_STATE="$gc_state" "$PYTHON" "$ROOT/scripts/runs.py" gc
gc_out="$out"
run_cmd env DELEGATOR_STATE="$gc_state" "$PYTHON" "$ROOT/scripts/runs.py" gc
gc_again="$out"
run_cmd env DELEGATOR_STATE="$gc_state" "$PYTHON" "$ROOT/scripts/runs.py" active
if [[ "$active_before" == *$'\tstale\t'*"/r/old"* && "$active_before" == *$'\trunning\t'*"/r/live"* \
   && "$(printf '%s\n' "$active_before" | grep -c $'\tstale\t')" == 2 && "$gc_out" == *"2 stale run(s) closed"* \
   && "$gc_again" == *"0 stale run(s) closed"* && "$out" == *"/r/live"* && "$out" != *stale* \
   && "$(field "$dead_run" failure_class)" == cancelled && "$(field "$dead_run" reason)" == orphaned ]]; then
  ok "runs.py active marks gone or overdue spawns stale; gc closes them once"
else
  fail_msg "stale/gc (before=$active_before gc=$gc_out again=$gc_again after=$out status=$(cat "$dead_run/status.json"))"
fi

# Liveness wins over age: a 25-hour run whose spawn.sh lives is running. Age decides only when liveness
# is unknown, against --timeout (24 h without one) plus the allowed slot wait plus an hour.
gc7="$(mktemp -d "${TMPDIR:-/tmp}/hs-gc7.XXXXXX")"; WORK+=("$gc7")
DELEGATOR_STATE="$gc7" "$PYTHON" - "$ROOT/scripts" "$$" "$live_winpid" <<'PY'
import socket, sys, time
sys.path.insert(0, sys.argv[1])
import runs
base = {"event": "start", "state": "running", "backend": "claude", "model": "m", "host": socket.gethostname(), "os": runs.os_name()}
ago = lambda hours: runs.now_iso(time.time() - hours * 3600)  # noqa: E731
live = dict(base, run="/r/live-25h", pid=int(sys.argv[2]), started=ago(25))
if sys.argv[3]:
    live["winpid"] = int(sys.argv[3])
other = dict(base, host="elsewhere")
rows = (live, dict(other, run="/r/queued-ok", timeout_s=60, slot_wait_max_s=3600, started=ago(1.9)),
        dict(other, run="/r/queued-over", timeout_s=60, slot_wait_max_s=3600, started=ago(2.2)),
        dict(other, run="/r/no-timeout-ok", started=ago(24.5)), dict(other, run="/r/no-timeout-over", started=ago(25.5)))
for row in rows:
    runs.append_ledger(row)
PY
run_cmd env DELEGATOR_STATE="$gc7" "$PYTHON" "$ROOT/scripts/runs.py" active
active7="$out"
run_cmd env DELEGATOR_STATE="$gc7" "$PYTHON" "$ROOT/scripts/runs.py" gc
if [[ "$active7" == *$'\trunning\t'*"/r/live-25h"* && "$active7" == *$'\trunning\t'*"/r/queued-ok"* \
   && "$active7" == *$'\trunning\t'*"/r/no-timeout-ok"* && "$(printf '%s\n' "$active7" | grep -c $'\tstale\t')" == 2 \
   && "$out" == *"2 stale run(s) closed"* && "$out" != *"/r/live-25h"* ]]; then
  ok "runs.py: a live process is never stale; unknown liveness gets timeout or 24 h, plus the slot wait"
else
  fail_msg "stale budget (active=$active7 gc=$out)"
fi

# Two collectors at once close a stale run once: the second waits for the first, then sees the end.
gc8="$(mktemp -d "${TMPDIR:-/tmp}/hs-gc8.XXXXXX")"; WORK+=("$gc8")
gc_ends="$(DELEGATOR_STATE="$gc8" "$PYTHON" - "$ROOT/scripts" <<'PY' | tail -n 1
import os, socket, subprocess, sys, time, types
sys.path.insert(0, sys.argv[1])
import runs
gone = subprocess.Popen([sys.executable, "-c", "pass"])
gone.wait()
runs.append_ledger({"event": "start", "state": "running", "backend": "claude", "model": "m", "host": socket.gethostname(),
                    "os": runs.os_name(), "run": "/r/dead", "pid": gone.pid, "winpid": gone.pid, "started": runs.now_iso()})
real, second = runs.pid_alive, []
def slow_alive(row):  # the second collector starts after this one has seen the stale row
    if not second:
        second.append(subprocess.Popen([sys.executable, os.path.join(sys.argv[1], "runs.py"), "gc"], stdout=subprocess.DEVNULL))
        time.sleep(2)
    return real(row)
runs.pid_alive = slow_alive
runs.cmd_gc(types.SimpleNamespace(days=0))
second[0].wait(60)
print(sum(1 for line in open(runs.state_dir() / "runs.jsonl", encoding="utf-8") if '"event": "end"' in line))
PY
)"
if [[ "$gc_ends" == 1 ]]; then ok "runs.py gc: concurrent collectors write one end"; else fail_msg "concurrent gc ends=$gc_ends"; fi

# Review r2 F4: a clock set back a minute between start and end sorts the end first; the attempt is
# still closed, so gc (twice) adds nothing.
gc4="$(mktemp -d "${TMPDIR:-/tmp}/hs-gc4.XXXXXX")"; WORK+=("$gc4")
DELEGATOR_STATE="$gc4" "$PYTHON" - "$ROOT/scripts" <<'PY'
import socket, subprocess, sys, time
sys.path.insert(0, sys.argv[1])
import runs
gone = subprocess.Popen([sys.executable, "-c", "pass"])
gone.wait()
start = {"event": "start", "state": "running", "backend": "claude", "model": "m", "host": socket.gethostname(),
         "os": runs.os_name(), "run": "/r/rollback", "pid": gone.pid, "winpid": gone.pid, "started": runs.now_iso(time.time() - 30)}
runs.append_ledger(start)
runs.append_ledger(dict(start, event="end", state="finished", failure_class="none", ended=runs.now_iso(time.time() - 90)))
PY
DELEGATOR_STATE="$gc4" "$PYTHON" "$ROOT/scripts/runs.py" gc >/dev/null
run_cmd env DELEGATOR_STATE="$gc4" "$PYTHON" "$ROOT/scripts/runs.py" gc
rollback_ends="$(grep -c '"event": "end"' "$gc4/runs.jsonl")"
if [[ "$rollback_ends" == 1 && "$out" == *"0 stale run(s) closed"* ]]; then
  ok "runs.py gc: an end that sorts before its start (clock set back) still closes the attempt"
else
  fail_msg "gc after a clock rollback (ends=$rollback_ends gc=$out)"
fi

# Lines an old harness-subagent install wrote after the move are merged on every start, once.
legacy_home="$(mktemp -d "${TMPDIR:-/tmp}/hs-legacy.XXXXXX")"; WORK+=("$legacy_home")
mkdir -p "$legacy_home/delegator" "$legacy_home/harness-subagent"
printf '%s\n' '{"event":"end","run":"/r/a","tag":"legacy-a","ended":"2026-12-01T10:00:00+01:00"}' >"$legacy_home/delegator/runs.jsonl"
printf '%s\n' '{"event":"end","run":"/r/a","tag":"legacy-a","ended":"2026-12-01T10:00:00+01:00"}' \
  '{"event":"end","run":"/r/b","tag":"legacy-b","ended":"2026-12-02T10:00:00+01:00"}' >"$legacy_home/harness-subagent/runs.jsonl"
legacy_native="$legacy_home"; if has_bin cygpath; then legacy_native="$(cygpath -m "$legacy_home")"; fi
for i in 1 2; do
  new_run
  run_cmd env -u DELEGATOR_STATE -u HARNESS_SUBAGENT_STATE LOCALAPPDATA="$legacy_native" XDG_STATE_HOME="$legacy_native" \
    "$PYTHON" "$ROOT/scripts/runs.py" start --run "$run" --backend claude --model m --project "$ROOT"
done
if [[ "$(grep -c legacy-a "$legacy_home/delegator/runs.jsonl")" == 1 && "$(grep -c legacy-b "$legacy_home/delegator/runs.jsonl")" == 1 \
   && "$(grep -c '"event": "start"' "$legacy_home/delegator/runs.jsonl")" == 2 ]]; then
  ok "rename: leftover harness-subagent ledger lines merge on start, once"
else
  fail_msg "legacy merge ($(cat "$legacy_home/delegator/runs.jsonl"))"
fi

# A legacy run that ended after its start was merged: gc merges first and closes nothing; an end for an
# attempt gc already closed is not imported as a second end.
leg9="$(mktemp -d "${TMPDIR:-/tmp}/hs-leg9.XXXXXX")"; WORK+=("$leg9")
mkdir -p "$leg9/delegator" "$leg9/harness-subagent"
"$PYTHON" - "$leg9" "$ROOT/scripts" <<'PY'
import json, socket, subprocess, sys
from pathlib import Path
sys.path.insert(0, sys.argv[2])
import runs
home = Path(sys.argv[1])
gone = subprocess.Popen([sys.executable, "-c", "pass"])
gone.wait()
base = {"state": "running", "backend": "claude", "model": "m", "host": socket.gethostname(), "os": runs.os_name(),
        "pid": gone.pid, "winpid": gone.pid}
line = lambda row: json.dumps(row, ensure_ascii=False)  # noqa: E731
late_start = line(dict(base, event="start", run="/r/L", started="2026-12-18T10:00:00+01:00"))
late_end = line(dict(base, event="end", run="/r/L", started="2026-12-18T10:00:00+01:00", state="finished",
                     failure_class="none", ended="2026-12-18T10:05:00+01:00"))
gc_start = line(dict(base, event="start", run="/r/M", started="2026-12-18T11:00:00+01:00"))
gc_end = line(dict(base, event="end", run="/r/M", started="2026-12-18T11:00:00+01:00", state="finished",
                   failure_class="cancelled", reason="orphaned", ended="2026-12-18T12:00:00+01:00"))
gc_late = line(dict(base, event="end", run="/r/M", started="2026-12-18T11:00:00+01:00", state="finished",
                    failure_class="none", ended="2026-12-18T11:30:00+01:00"))
(home / "delegator" / "runs.jsonl").write_text("\n".join((late_start, gc_start, gc_end)) + "\n", encoding="utf-8")
(home / "harness-subagent" / "runs.jsonl").write_text("\n".join((late_start, late_end, gc_start, gc_late)) + "\n", encoding="utf-8")
PY
leg9_native="$leg9"; if has_bin cygpath; then leg9_native="$(cygpath -m "$leg9")"; fi
run_cmd env -u DELEGATOR_STATE -u HARNESS_SUBAGENT_STATE LOCALAPPDATA="$leg9_native" XDG_STATE_HOME="$leg9_native" \
  "$PYTHON" "$ROOT/scripts/runs.py" gc
leg9_gc="$out"
new_run
run_cmd env -u DELEGATOR_STATE -u HARNESS_SUBAGENT_STATE LOCALAPPDATA="$leg9_native" XDG_STATE_HOME="$leg9_native" \
  "$PYTHON" "$ROOT/scripts/runs.py" start --run "$run" --backend claude --model m --project "$ROOT"
leg9_ends="$("$PYTHON" - "$leg9/delegator/runs.jsonl" <<'PY'
import json, sys
rows = [json.loads(line) for line in open(sys.argv[1], encoding="utf-8") if line.strip()]
ends = lambda run: [r.get("failure_class") for r in rows if r.get("event") == "end" and r.get("run") == run]  # noqa: E731
print(ends("/r/L"), ends("/r/M"))
PY
)"
if [[ "$leg9_gc" == *"0 stale run(s) closed"* && "$leg9_ends" == "['none'] ['cancelled']" ]]; then
  ok "legacy merge: gc imports a late end first; one end per attempt"
else
  fail_msg "legacy late end (gc=$leg9_gc ends=$leg9_ends)"
fi

# --- supervisor: wall clock, cancellation, concurrency slots (scripts/supervise.py) ---

# The claude stub can start a grandchild that writes $STUB_MARK after 3 s and then
# sleep $STUB_SLEEP itself. A tree that was stopped never writes the mark.
new_run
mark="$run/grandchild-ran"
run_cmd env PATH="$STUBS:$PATH" STUB_OUT='VERDICT — LATE' STUB_SLEEP=20 STUB_MARK="$mark" STUB_PYTHON="$PYTHON" "$BASH_BIN" "$SPAWN" --model Sonnet --project "$ROOT" --run "$run" --timeout 1
sleep 4
if [[ "$ec" -eq 124 && ! -e "$mark" && "$(field "$run" failure_class)" == timeout \
   && "$(cat "$run/last.md")" == *"WARNING (spawn.sh): failure class timeout"* ]]; then
  ok "--timeout: exit 124, class timeout, the whole process tree is gone"
else
  fail_msg "timeout (exit=$ec mark=$([[ -e "$mark" ]] && echo present) json=$(cat "$run/status.json" 2>/dev/null) err=$err)"
fi

# The parent cancels the spawn by killing spawn.sh outright, so no trap can run. The
# CLI tree must not live on (before v0.8 the native grandchild kept running on Git Bash).
new_run
mark="$run/grandchild-ran"
env PATH="$STUBS:$PATH" STUB_OUT='VERDICT — ORPHAN' STUB_SLEEP=20 STUB_MARK="$mark" STUB_PYTHON="$PYTHON" STUB_READY="$run/ready" DELEGATOR_SUPERVISE=1 \
  "$BASH_BIN" "$SPAWN" --model Sonnet --project "$ROOT" --run "$run" >/dev/null 2>&1 & spawn_pid=$!
started=0; wait_for "$run/ready" && started=1
kill -KILL "$spawn_pid" 2>/dev/null || true
wait "$spawn_pid" 2>/dev/null || true
sleep 4
if [[ "$started" -eq 1 && ! -e "$mark" ]]; then ok "cancel: killing spawn.sh ends the CLI's process tree"; else fail_msg "cancel (stub started=$started, grandchild outlived spawn.sh=$([[ -e "$mark" ]] && echo yes || echo no))"; fi

# TERM, INT or HUP records the end at once (18 runs stayed "running" for good, 2026-12), exactly once.
ends_for() {  # ledger end rows for one run dir
  "$PYTHON" - "$DELEGATOR_STATE/runs.jsonl" "$1/status.json" <<'PY'
import json, sys
want = json.load(open(sys.argv[2], encoding="utf-8"))["run"]
rows = [json.loads(line) for line in open(sys.argv[1], encoding="utf-8") if line.strip()]
print(sum(1 for row in rows if row.get("event") == "end" and row.get("run") == want))
PY
}
new_run
mark="$run/grandchild-ran"
env PATH="$STUBS:$PATH" STUB_OUT='VERDICT — TERM' STUB_SLEEP=20 STUB_MARK="$mark" STUB_PYTHON="$PYTHON" STUB_READY="$run/ready" DELEGATOR_SUPERVISE=1 \
  "$BASH_BIN" "$SPAWN" --model Sonnet --project "$ROOT" --run "$run" >/dev/null 2>&1 & spawn_pid=$!
started=0; wait_for "$run/ready" && started=1
term_start=$SECONDS
kill -TERM "$spawn_pid" 2>/dev/null || true
wait "$spawn_pid" && term_ec=0 || term_ec=$?
term_secs=$((SECONDS - term_start))
sleep 4
if [[ "$started" -eq 1 && "$term_ec" -eq 143 && "$term_secs" -le 10 && "$(field "$run" failure_class)" == cancelled \
   && "$(field "$run" state)" == finished && "$(ends_for "$run")" == 1 && ! -e "$mark" \
   && "$(cat "$run/last.md")" == *"cancelled by SIGTERM"* ]]; then
  ok "SIGTERM: exit 143, class cancelled, one ledger end, the supervised tree is gone"
else
  fail_msg "SIGTERM (started=$started exit=$term_ec secs=$term_secs ends=$(ends_for "$run") mark=$([[ -e "$mark" ]] && echo present) json=$(cat "$run/status.json" 2>/dev/null))"
fi
new_run
env PATH="$STUBS:$PATH" STUB_OUT='VERDICT — HUP' STUB_SLEEP=6 STUB_READY="$run/ready" \
  "$BASH_BIN" "$SPAWN" --model Sonnet --project "$ROOT" --run "$run" >/dev/null 2>&1 & spawn_pid=$!
started=0; wait_for "$run/ready" && started=1
kill -HUP "$spawn_pid" 2>/dev/null || true
wait "$spawn_pid" && int_ec=0 || int_ec=$?
if [[ "$started" -eq 1 && "$int_ec" -eq 129 && "$(field "$run" failure_class)" == cancelled && "$(ends_for "$run")" == 1 ]]; then
  ok "SIGHUP on an unsupervised run: exit 129, class cancelled, one ledger end"
else
  fail_msg "SIGHUP (started=$started exit=$int_ec ends=$(ends_for "$run") json=$(cat "$run/status.json" 2>/dev/null))"
fi
# A CLI killed by a signal reports 128+N, supervised or not (Python's Popen says -N).
if has_bin cygpath; then
  skip "signal exit codes (POSIX signals only)"
else
  sig_ok=1
  for sig in TERM:143 KILL:137; do
    for sup in 0 1; do
      new_run
      run_cmd env PATH="$STUBS:$PATH" STUB_OUT='VERDICT — SIG' STUB_SIGNAL="${sig%%:*}" DELEGATOR_SUPERVISE="$sup" \
        "$BASH_BIN" "$SPAWN" --model Sonnet --project "$ROOT" --run "$run"
      if [[ "$ec" -ne "${sig##*:}" ]]; then sig_ok=0; fail_msg "SIG${sig%%:*} supervise=$sup: exit $ec, want ${sig##*:} (json=$(cat "$run/status.json" 2>/dev/null))"; fi
    done
  done
  if [[ "$sig_ok" -eq 1 ]]; then ok "a CLI killed by SIGTERM or SIGKILL exits 143 or 137, supervised or not"; fi
fi
# A cancelled Muse run stops the writer, then collects its in-project report: nothing stays in the project.
# Muse always runs supervised (review r2 F3): a launcher that hands the writing to a child cannot
# recreate the file after the collection, even with DELEGATOR_SUPERVISE=0.
for sup in 1 0; do
  mproj="$(mktemp -d "${TMPDIR:-/tmp}/hs-mproj.XXXXXX")"; WORK+=("$mproj")
  new_run
  env PATH="$STUBS:$PATH" DELEGATOR_SUPERVISE="$sup" STUB_MUSE_CHILD="$([[ "$sup" == 0 ]] && echo 1)" STUB_MUSE_REPORT='VERDICT — MUSE_PARTIAL' STUB_SLEEP=20 STUB_READY="$run/ready" \
    "$BASH_BIN" "$SPAWN" --model Wonder --project "$mproj" --run "$run" >/dev/null 2>&1 & spawn_pid=$!
  started=0; wait_for "$run/ready" && started=1
  sleep 0.5
  kill -TERM "$spawn_pid" 2>/dev/null || true
  wait "$spawn_pid" && muse_cancel_ec=0 || muse_cancel_ec=$?
  sleep 2.5  # a writer still running would recreate the hand-off file
  left="$(ls -A "$mproj" | tr '\n' ' ')"
  if [[ "$started" -eq 1 && "$muse_cancel_ec" -eq 143 && -z "$left" && "$(head -n 1 "$run/last.md")" == "VERDICT — MUSE_PARTIAL" \
     && "$(cat "$run/last.md")" == *"cancelled by SIGTERM"* && "$(field "$run" failure_class)" == cancelled \
     && "$(head -n 1 "$run/report.md")" == "VERDICT — MUSE_PARTIAL" && "$(grep -c '/.delegate-report-' "$run/handoff.txt")" == 1 ]]; then
    ok "cancel (supervise=$sup): Muse report collected into report.md, no hand-off left"
  else
    fail_msg "muse cancel supervise=$sup (started=$started exit=$muse_cancel_ec left=$left last=$(head -c 300 "$run/last.md" 2>/dev/null))"
  fi
done
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_OUT='VERDICT — ONCE' "$BASH_BIN" "$SPAWN" --model Sonnet --project "$ROOT" --run "$run"
if [[ "$ec" -eq 0 && "$(ends_for "$run")" == 1 ]]; then ok "a normal finish writes one ledger end"; else fail_msg "normal end count ($(ends_for "$run"))"; fi

# Review r7 R7-1: a fresh launch writes its report, then runs out of quota (agy, known.md): the
# unresolved limit on stderr wins over the saved VERDICT on a nonzero exit. The report stays, marked
# partial; cool-off and wait follow the same rules as without a report.
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/agy-429" STUB_REPORT_FIRST=1 "$BASH_BIN" "$SPAWN" --backend agy --model quota-r7 --project "$ROOT" --run "$run" --no-limit-wait
if [[ "$ec" -ne 0 && "$(field "$run" failure_class)" == usage_limit && -n "$(field "$run" reset_at)" && "$(head -n 1 "$run/last.md")" == "VERDICT: OK agy" \
   && "$(cat "$run/last.md")" == *"usage limit after the report above was written"* && -n "$(ls "$DELEGATOR_STATE/cooloff" | grep '^agy--quota-r7' || true)" ]]; then
  ok "agy: a report saved before a stderr-only 429 on a fresh launch: usage_limit, cool-off, report kept as partial"
else
  fail_msg "report then stderr 429 (exit=$ec class=$(field "$run" failure_class) last=$(cat "$run/last.md" 2>/dev/null) decision=$(cat "$run/decision.json" 2>/dev/null))"
fi
rm -f "$DELEGATOR_STATE"/cooloff/agy--quota-r7*
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/agy-429" STUB_REPORT_FIRST=1 STUB_RESET=1s DELEGATOR_WAIT_BUFFER=0 "$BASH_BIN" "$SPAWN" --backend agy --model quota-r7 --project "$ROOT" --run "$run"
if [[ "$ec" -eq 0 && "$err" == *"waiting 1s then resuming 11111111-2222-4333-8444-555555555555"* && "$(dfield "$run" class)" == usage_limit \
   && "$(field "$run" resumed)" == true && "$(field "$run" failure_class)" == none ]]; then
  ok "agy: a report saved before a stderr-only 429 with a short reset: waits once and resumes"
else
  fail_msg "report then stderr 429, wait (exit=$ec err=$err class=$(field "$run" failure_class) decision=$(cat "$run/decision.json" 2>/dev/null))"
fi
rm -f "$DELEGATOR_STATE"/cooloff/agy--quota-r7*

# Review r7 R7-2: CLAUDE_CODE_SKIP_PROMPT_HISTORY leaves a session that cannot resume
# (persistence_available false): no wait; the limit end and its cool-off stay, one ledger end.
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_OUT='You have hit your session limit · resets in 1s' CLAUDE_CODE_SKIP_PROMPT_HISTORY=1 DELEGATOR_WAIT_BUFFER=0 \
  "$BASH_BIN" "$SPAWN" --model Haiku --project "$ROOT" --run "$run"
if [[ "$err" != *"waiting"* && ! -e "$run/wait-run.txt" && "$(field "$run" failure_class)" == usage_limit && -n "$(field "$run" reset_at)" \
   && "$(dfield "$run" no_wait)" == "no saved session" && "$(ends_for "$run")" == 1 && -n "$(ls "$DELEGATOR_STATE/cooloff" | grep '^claude--' || true)" ]]; then
  ok "claude without session persistence: a limit with a short reset does not wait; cool-off and limit end stay"
else
  fail_msg "unresumable session wait (exit=$ec err=$err class=$(field "$run" failure_class) ends=$(ends_for "$run") decision=$(cat "$run/decision.json" 2>/dev/null))"
fi
rm -f "$DELEGATOR_STATE"/cooloff/claude--*

# The supervisor hands argv over NUL-delimited, so agy's one-argument prompt arrives byte for byte.
new_run 'Quote " glob *.md path /tmp/x C:\back\slash $HOME `tick` & | ; <>
second line'
argv_out="$run/argv-seen"
run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/agy-429" STUB_ARGV_OUT="$argv_out" DELEGATOR_SUPERVISE=1 \
  "$BASH_BIN" "$SPAWN" --backend agy --model argv-a --project "$ROOT" --run "$run" --limit-retry
same="$("$PYTHON" - "$run/prompt.md" "$argv_out" <<'PY'
import sys
want = open(sys.argv[1], "rb").read().rstrip(b"\n")
print(want == open(sys.argv[2], "rb").read())
PY
)"
if [[ "$same" == True ]]; then ok "supervised agy: the prompt argument arrives byte for byte"; else fail_msg "argv identity (prompt=$(cat "$run/prompt.md") seen=$(cat "$argv_out" 2>/dev/null))"; fi

# DELEGATOR_MAX_CLAUDE=1: a second run waits for the slot or gives up with exit 75.
new_run; slot_a="$run"
env PATH="$STUBS:$PATH" STUB_OUT='VERDICT — A' STUB_SLEEP=6 STUB_READY="$slot_a/ready" DELEGATOR_MAX_CLAUDE=1 \
  "$BASH_BIN" "$SPAWN" --model Sonnet --project "$ROOT" --run "$slot_a" >/dev/null 2>&1 & pid_a=$!
wait_for "$slot_a/ready" || true
new_run; slot_b="$run"
run_cmd env PATH="$STUBS:$PATH" STUB_OUT='VERDICT — B' DELEGATOR_MAX_CLAUDE=1 DELEGATOR_SLOT_WAIT=0 \
  "$BASH_BIN" "$SPAWN" --model Sonnet --project "$ROOT" --run "$slot_b"
ec_b=$ec; err_b=$err
new_run; slot_c="$run"
run_cmd env PATH="$STUBS:$PATH" STUB_OUT='VERDICT — C' DELEGATOR_MAX_CLAUDE=1 DELEGATOR_SLOT_WAIT=30 \
  "$BASH_BIN" "$SPAWN" --model Sonnet --project "$ROOT" --run "$slot_c"
wait "$pid_a" && ec_a=0 || ec_a=$?
waited="$("$PYTHON" -c 'import json, sys; print(json.load(open(sys.argv[1]))["slot_wait_s"])' "$slot_c/supervise.json" 2>/dev/null || echo 0)"
if [[ "$ec_a" -eq 0 && "$ec_b" -eq 75 && "$(field "$slot_b" failure_class)" == slot_timeout \
   && "$(head -n 1 "$slot_b/last.md")" == *"no concurrency slot"* && "$ec" -eq 0 \
   && "$(head -n 1 "$slot_c/last.md")" == "VERDICT — C" && "${waited%%.*}" -ge 1 && "$(field "$slot_c" slot_wait_s | cut -d. -f1)" -ge 1 ]]; then
  ok "MAX_CLAUDE=1: the second run gives up (75), the third waits for the slot (slot_wait_s recorded)"
else
  fail_msg "slots (a=$ec_a b=$ec_b b_err=$err_b c=$ec waited=$waited c_last=$(head -c 200 "$slot_c/last.md"))"
fi

# Cancelled while queued for the slot: the time queued is slot_wait_s, not run time.
new_run; slot_a="$run"
env PATH="$STUBS:$PATH" STUB_OUT='VERDICT — A' STUB_SLEEP=10 STUB_READY="$slot_a/ready" DELEGATOR_MAX_CLAUDE=1 \
  "$BASH_BIN" "$SPAWN" --model Sonnet --project "$ROOT" --run "$slot_a" >/dev/null 2>&1 & pid_a=$!
wait_for "$slot_a/ready" || true
new_run; queued="$run"
env PATH="$STUBS:$PATH" STUB_OUT='VERDICT — Q' DELEGATOR_MAX_CLAUDE=1 DELEGATOR_SLOT_WAIT=60 \
  "$BASH_BIN" "$SPAWN" --model Sonnet --project "$ROOT" --run "$queued" >/dev/null 2>&1 & pid_q=$!
wait_for "$queued/slot.json" || true
sleep 2
kill -TERM "$pid_q" 2>/dev/null || true
wait "$pid_q" && queued_ec=0 || queued_ec=$?
kill -TERM "$pid_a" 2>/dev/null || true
wait "$pid_a" || true
queued_wait="$(field "$queued" slot_wait_s)"; queued_run="$(field "$queued" duration_s)"
if [[ "$queued_ec" -eq 143 && "$(field "$queued" failure_class)" == cancelled && "${queued_wait%%.*}" -ge 2 \
   && "${queued_run%%.*}" -le 2 && ! -e "$queued/claude.json" ]]; then
  ok "cancel while queued: slot_wait_s kept, duration_s is not the queue"
else
  fail_msg "cancel while queued (exit=$queued_ec wait=$queued_wait duration=$queued_run json=$(cat "$queued/status.json" 2>/dev/null))"
fi

# A run queued for a slot re-checks the cool-off once it holds the slot: the run ahead of it
# may have hit the limit while it waited.
new_run; slot_a="$run"
env PATH="$STUBS:$PATH" STUB_OUT='VERDICT — A' STUB_SLEEP=4 STUB_READY="$slot_a/ready" DELEGATOR_MAX_CLAUDE=1 \
  "$BASH_BIN" "$SPAWN" --model Sonnet --project "$ROOT" --run "$slot_a" >/dev/null 2>&1 & pid_a=$!
wait_for "$slot_a/ready" || true
new_run
(wait_for "$run/status.json" running && "$PYTHON" -c 'import sys, time; sys.path.insert(0, sys.argv[1]); import runs; runs.set_cooloff("claude", "claude-sonnet-5-5", time.time() + 600, "test", "slot-a")' "$ROOT/scripts") &
run_cmd env PATH="$STUBS:$PATH" STUB_OUT='VERDICT — Q' DELEGATOR_MAX_CLAUDE=1 DELEGATOR_SLOT_WAIT=30 \
  "$BASH_BIN" "$SPAWN" --model Sonnet --project "$ROOT" --run "$run"
wait "$pid_a" || true
if [[ "$ec" -eq 75 && "$(field "$run" failure_class)" == usage_limit && "$(field "$run" supervise_reason)" == cooloff \
   && "$(head -n 1 "$run/last.md")" == *"BLOCKED: usage/rate limit"* && ! -e "$run/claude.json" ]]; then
  ok "MAX_CLAUDE=1: a queued run re-checks the cool-off before launch"
else
  fail_msg "queued cool-off (exit=$ec json=$(cat "$run/status.json" 2>/dev/null) last=$(head -c 200 "$run/last.md" 2>/dev/null))"
fi
rm -f "$DELEGATOR_STATE"/cooloff/claude--*

# ... and keeps checking while it waits, so it stops long before the slot frees (17 runs queued up to 84 min, 2026-12).
new_run; slot_a="$run"
env PATH="$STUBS:$PATH" STUB_OUT='VERDICT — A' STUB_SLEEP=20 STUB_READY="$slot_a/ready" DELEGATOR_MAX_CLAUDE=1 \
  "$BASH_BIN" "$SPAWN" --model Sonnet --project "$ROOT" --run "$slot_a" >/dev/null 2>&1 & pid_a=$!
wait_for "$slot_a/ready" || true
new_run
(wait_for "$run/status.json" running && sleep 1 && "$PYTHON" -c 'import sys, time; sys.path.insert(0, sys.argv[1]); import runs; runs.set_cooloff("claude", "claude-sonnet-5-5", time.time() + 600, "test", "peer")' "$ROOT/scripts") &
queue_start=$SECONDS
run_cmd env PATH="$STUBS:$PATH" STUB_OUT='VERDICT — W' DELEGATOR_MAX_CLAUDE=1 DELEGATOR_SLOT_WAIT=120 DELEGATOR_COOLOFF_RECHECK=1 \
  "$BASH_BIN" "$SPAWN" --model Sonnet --project "$ROOT" --run "$run"
queue_secs=$((SECONDS - queue_start))
kill -TERM "$pid_a" 2>/dev/null || true
wait "$pid_a" || true
if [[ "$ec" -eq 75 && "$queue_secs" -lt 15 && "$(field "$run" supervise_reason)" == cooloff && "$(field "$run" failure_class)" == usage_limit \
   && ! -e "$run/claude.json" ]]; then
  ok "MAX_CLAUDE=1: a cool-off that starts during the slot wait stops the queued run at once"
else
  fail_msg "cool-off during slot wait (exit=$ec secs=$queue_secs json=$(cat "$run/status.json" 2>/dev/null))"
fi
rm -f "$DELEGATOR_STATE"/cooloff/claude--*

# The real order: A hits a 429 and frees its slot before runs.py records the cool-off.
# B, queued behind it, must wait for A to finish and then not launch.
new_run; slot_a="$run"
env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/agy-429" STUB_SLEEP=3 STUB_READY="$slot_a/ready" DELEGATOR_MAX_AGY=1 \
  "$BASH_BIN" "$SPAWN" --backend agy --model handoff-a --project "$ROOT" --run "$slot_a" --limit-retry >/dev/null 2>&1 & pid_a=$!
wait_for "$slot_a/ready" || true
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/agy-429" DELEGATOR_MAX_AGY=1 DELEGATOR_SLOT_WAIT=30 \
  "$BASH_BIN" "$SPAWN" --backend agy --model handoff-a --project "$ROOT" --run "$run" --limit-retry
wait "$pid_a" || true
if [[ "$ec" -eq 75 && "$(field "$run" supervise_reason)" == cooloff && ! -s "$run/events.jsonl" ]]; then
  ok "MAX_AGY=1: a queued run waits for the previous holder's cool-off, then does not launch"
else
  fail_msg "slot hand-off (exit=$ec reason=$(field "$run" supervise_reason) events=$(wc -c <"$run/events.jsonl" 2>/dev/null))"
fi
rm -f "$DELEGATOR_STATE"/cooloff/agy--handoff*

# agy effort-suffixed ids share one cool-off with the base id: one quota.
same_key="$("$PYTHON" -c 'import sys; sys.path.insert(0, sys.argv[1]); import runs; print(runs.cooloff_path("agy", "gemini-4-neon-high") == runs.cooloff_path("agy", "gemini-4-neon"))' "$ROOT/scripts")"
if [[ "$same_key" == True ]]; then ok "agy cool-off key ignores the effort suffix"; else fail_msg "agy cool-off key ($same_key)"; fi

# agy stops itself at --print-timeout; a longer --timeout lifts it.
new_run
run_cmd "$BASH_BIN" "$SPAWN" --backend agy --model gemini-4-neon --project "$ROOT" --run "$run" --timeout 1800 --dry-run
if [[ "$out" == *"--print-timeout 31m"* ]]; then ok "agy: --timeout 1800 lifts --print-timeout to 31m"; else fail_msg "agy print-timeout (out=$out)"; fi

# A run waiting out a usage limit holds no slot, so a cap of 1 cannot deadlock its resume.
new_run; wait_run="$run"
env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/agy-429" STUB_RESET=3s DELEGATOR_WAIT_BUFFER=0 DELEGATOR_MAX_AGY=1 \
  "$BASH_BIN" "$SPAWN" --backend agy --model quota-c --project "$ROOT" --run "$wait_run" --timeout 2 >/dev/null 2>"$wait_run/bg.err" & pid_w=$!
wait_for "$wait_run/bg.err" "usage limit, waiting" || true
new_run
run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/agy-429" DELEGATOR_MAX_AGY=1 DELEGATOR_SLOT_WAIT=0 \
  "$BASH_BIN" "$SPAWN" --backend agy --model quota-d --project "$ROOT" --run "$run" --limit-retry
wait "$pid_w" && ec_w=0 || ec_w=$?
if [[ "$ec" -ne 75 && "$ec_w" -eq 0 && "$(head -n 1 "$wait_run/last.md")" == "VERDICT — RESUMED" ]]; then
  ok "MAX_AGY=1: the slot is free during a limit wait; the resume runs; --timeout is per launch"
else
  fail_msg "slot during limit wait (other=$ec waiter=$ec_w last=$(head -c 200 "$wait_run/last.md" 2>/dev/null))"
fi

# --- health (stub CLIs; POSIX Python only, Windows Python cannot exec bash stubs) ---

if [[ "$("$PYTHON" -c 'import os; print(os.name)')" == nt ]]; then
  skip "health stubs need POSIX Python"
else
  HSTUBS="$(mktemp -d "${TMPDIR:-/tmp}/hs-health.XXXXXX")"
  WORK+=("$HSTUBS")
  # grok stub: the first `models` after token expiry reports logged out, then refreshes (seen with grok 1.0.4x).
  cat >"$HSTUBS/grok" <<'SH'
#!/usr/bin/env bash
case "$1" in
  --version) echo "grok stub" ;;
  models) if [[ -f "$STUB_STATE" ]]; then echo "You are logged in with grok.com."; else : >"$STUB_STATE"; echo "You are not authenticated."; fi ;;
esac
SH
  # codex stub: a binary that cannot start (e.g. the Windows npm shim reached from WSL).
  printf '#!/usr/bin/env bash\necho "Error: Missing optional dependency" >&2\nexit 1\n' >"$HSTUBS/codex"
  chmod +x "$HSTUBS/grok" "$HSTUBS/codex"
  run_cmd env PATH="$HSTUBS:/usr/bin:/bin" STUB_STATE="$HSTUBS/refreshed" "$(command -v "$PYTHON")" "$REG" health
  if [[ "$out" == *$'grok\tgrok stub\tlogged-in'* ]]; then ok "health: login check retried after a silent token refresh"; else fail_msg "health grok (out=$out)"; fi
  if [[ "$out" == *$'codex\tbroken\t-'* ]]; then ok "health: a CLI that cannot start is broken, not logged out"; else fail_msg "health codex (out=$out)"; fi
fi

# --- usage-limit wait decision ---

while IFS='|' read -r text now want name; do
  got="$(printf '%s' "$text" | "$PYTHON" "$REG" limit --now "$now")"
  if [[ "$got" == "$want" ]]; then ok "limit: $name"; else fail_msg "limit: $name got '$got', want '$want'"; fi
done <<'EOF'
You have hit your session limit · resets 3:45pm|2026-09-22T15:00:00|wait 2715|clock reset within 24h waits
You have hit your weekly limit · resets Mon 12:00am|2026-09-22T12:00:00|stop|weekday reset beyond 24h stops
Try again at 2026-09-22T14:00:00|2026-09-22T12:00:00|wait 7215|absolute reset within 24h waits
Try again at 2026-09-25T12:00:00|2026-09-22T12:00:00|stop|absolute reset beyond 24h stops
You've hit your usage limit. Try again later.|2026-09-22T12:00:00|stop|no reset time stops
Retry-After: 30|2026-09-22T12:00:00|wait 45|Retry-After waits with the buffer
You have hit your session limit · resets in 20 minutes|2026-09-22T12:00:00|wait 1215|relative reset within 24h waits
Rate limited. Try again in 1h 30m.|2026-09-22T12:00:00|wait 5415|relative compound reset waits
Weekly limit reached, resets in 3 days|2026-09-22T12:00:00|stop|relative reset beyond 24h stops
Insufficient credits. Try again at 2026-09-22T12:20:00.|2026-09-22T12:00:00|stop|credit block stops despite a reset time
Spending limit reached. Retry-After: 30|2026-09-22T12:00:00|stop|spend cap stops despite Retry-After
Exhausted paid quota. Retry-After: 30|2026-09-22T12:00:00|stop|paid quota stops despite Retry-After
API error 402: Billing verification failed. Retry-After: 30|2026-09-22T12:00:00|stop|billing block stops despite Retry-After
HTTP 402 Payment Required. Retry-After: 30|2026-09-22T12:00:00|stop|bare 402 stops despite Retry-After
Rate limited. Try again in 20 minutes. Found a billing issue in src/pay.ts.|2026-09-22T12:00:00|wait 1215|incidental billing wording still waits
Rate limited. Try again in 20 minutes. error 402abc|2026-09-22T12:00:00|wait 1215|402 must be a whole status token
The checkout handler sets billing_error when a card is declined. Show a payment required banner. HTTP 429 Too Many Requests. Retry-After: 30|2026-09-22T12:00:00|wait 45|billing terms in child prose do not block a 429 retry
Rate limited. Try again in 1h30m.|2026-09-22T12:00:00|wait 5415|relative compact reset waits
Rate limited. Try again in 20 minutes and 1 week.|2026-09-22T12:00:00|stop|relative reset with an unknown unit stops
Limit hit, resets in a moment. Retry-After: 30|2026-09-22T12:00:00|wait 45|vague relative hint defers to Retry-After
EOF
got="$(printf 'Rate limited. Try again in 20 minutes
429 Too Many Requests
' | "$PYTHON" "$REG" limit --now 2026-09-22T12:00:00)"
if [[ "$got" == "wait 1215" ]]; then ok "limit: next log line is not a duration unit"; else fail_msg "limit: multiline got '$got', want 'wait 1215'"; fi


# --- classification and post-run checks (unit level) ---

classes="$("$PYTHON" - "$ROOT/scripts" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
import registry as reg
cases = [
    ('{"type":"error","error":{"type":"rate_limit_error","message":"Too fast"}}', "usage_limit"),
    ('{"error":{"code":"usage_limit_reached"}}', "usage_limit"),
    ("Weekly limit reached, resets in 3 days", "usage_limit"),
    ("You have hit your weekly limit", "usage_limit"),
    ("HTTP/2 502 Bad Gateway from upstream", "provider_error"),
    ("status_code=503", "provider_error"),
    ("The report was written to report.md", "no_verdict"),
    ('{"type":"error","message":"This request was flagged for possible cybersecurity risk."}', "policy_refusal"),
    ("You are not authenticated.", "auth_error"),
]
print(" ".join("%s" % (reg.classify("no-verdict", text) == want) for text, want in cases),
      # A review that discusses refusals is prose, not the CLI's error stream.
      reg.classify("no-verdict", "Finding: requests get flagged for possible cybersecurity risk.", errors=False) == "no_verdict")
PY
)"
if [[ "$classes" != *False* ]]; then ok "classify: API rate-limit JSON, weekly limits, HTTP/2 5xx, policy refusal only from error streams"; else fail_msg "classify cases ($classes)"; fi

cites="$("$PYTHON" - "$ROOT/scripts" "$ROOT" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import runs
report = ("See ssh://git@github.com/org/repo.git:22 and https://registry.example.com/app.v2:8080, "
          "diff hunk a/scripts/spawn.sh:3, (scripts/spawn.sh:3), [scripts/spawn.sh:4], [link](scripts/spawn.sh:5), "
          "and scripts/spawn.sh:10-5.")
print(runs.bad_citations(report, Path(sys.argv[2])))
PY
)"
if [[ "$cites" == "['scripts/spawn.sh:10 (lines 10-5 not in file)']" || ( "$cites" == *"spawn.sh:10"* && "$cites" != *"repo.git"* && "$cites" != *"app.v2"* && "$cites" != *"a/scripts"* && "$cites" != *"(scripts"* && "$cites" != *"[scripts"* && "$cites" != *"](scripts"* ) ]]; then
  ok "citations: URLs and diff prefixes pass, an inverted range is flagged"
else
  fail_msg "citations ($cites)"
fi

# Another repo's files cited through GitHub links or URLs are not checked (55 false warnings, 2026-12-18);
# local ones still are, after brackets are stripped and a suffix is matched against git ls-files.
if ! has_bin git || ! git -C "$ROOT" rev-parse --git-dir >/dev/null 2>&1; then
  skip "not a git checkout (suffix-matched citations)"
else
cites="$("$PYTHON" - "$ROOT/scripts" "$ROOT" "$FIX/external-citations/report.md" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import runs
print(runs.bad_citations(Path(sys.argv[3]).read_text(encoding="utf-8"), Path(sys.argv[2])))
PY
)"
if [[ "$cites" == "['nope/missing.py:4 (no such file)']" ]]; then
  ok "citations: URL and link targets skipped, suffix match resolves fixtures/README.md"
else
  fail_msg "external citations ($cites)"
fi
fi

# An explicit ./path is not matched as a bare name anywhere, and an index entry deleted from the tree is missing.
if ! has_bin git; then
  skip "git not on PATH (explicit citations)"
else
cites="$("$PYTHON" - "$ROOT/scripts" <<'PY'
import subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import runs
d = Path(tempfile.mkdtemp())
subprocess.run(["git", "init", "-q", str(d)], check=True)
(d / "lib").mkdir()
(d / "lib" / "foo.py").write_text("a\n" * 10, encoding="utf-8")
(d / "lib" / "here.py").write_text("x\n" * 3, encoding="utf-8")
(d / "top.py").write_text("x\n" * 3, encoding="utf-8")
subprocess.run(["git", "-C", str(d), "add", "-A"], check=True)
(d / "lib" / "foo.py").unlink()
print(runs.bad_citations("See ./missing.py:2, lib/foo.py:7, ./here.py:2, here.py:2 and ./top.py:2.", d))
PY
)"
if [[ "$cites" == "['./missing.py:2 (no such file)', 'lib/foo.py:7 (no such file)', './here.py:2 (no such file)']" ]]; then
  ok "citations: ./path keeps its meaning; a file deleted from the tree is missing"
else
  fail_msg "explicit citations ($cites)"
fi
fi

# Review r2 F11: a project folder git would quote (non-ASCII) still matches its hand-off files.
quoted="$("$PYTHON" - "$ROOT/scripts" <<'PY'
import subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import runs
d = Path(tempfile.mkdtemp())
subprocess.run(["git", "init", "-q", str(d)], check=True)
proj = d / "caf\u00e9"
proj.mkdir()
(proj / ".delegate-brief-0b7e7c6e-1f2a-4c3d-9e8f-123456789abc.md").write_text("x", encoding="utf-8")
(proj / "real change.txt").write_text("x", encoding="utf-8")
status, prefix = runs.git_status(proj), runs.git_prefix(proj)
print(sorted(runs.handoff_line(line, prefix) for line in status.splitlines()))
PY
)"
if ! has_bin git; then
  skip "git not on PATH (quoted paths)"
elif [[ "$quoted" == "[False, True]" ]]; then
  ok "--read-only: a hand-off in a non-ASCII project folder is still spawn.sh's own"
else
  fail_msg "quoted git paths ($quoted)"
fi

# The CLI's stderr outranks the report's prose: a denial is not a rate limit.
new_run
mkdir -p "$run/fx"
printf 'Review: the rate limit handler in api.ts looks fine.\n' >"$run/fx/stdout.md"
printf 'permission required: Execute New-Item (headless run cannot ask for approval)\n' >"$run/fx/stderr.log"
printf '0' >"$run/fx/exit"
run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$run/fx" "$BASH_BIN" "$SPAWN" --model "Grok 4.7" --effort high --project "$ROOT" --run "$run"
if [[ "$(field "$run" failure_class)" == permission_error ]]; then ok "classify: stderr denial wins over rate-limit prose in the report"; else fail_msg "stderr first (class=$(field "$run" failure_class) err=$err)"; fi

# The handshake shim never starts the CLI without "go" (supervisor died first).
shim_mark="$(mktemp -u "${TMPDIR:-/tmp}/hs-shim.XXXXXX")"
WORK+=("$shim_mark")
printf '%s\0' touch "$shim_mark" >"$run/argv.nul"
set +e
"$BASH_BIN" "$ROOT/scripts/exec_cli.sh" "$run/argv.nul" "" </dev/null
shim_ec=$?
set -e
if [[ "$shim_ec" -eq 143 && ! -e "$shim_mark" ]]; then ok "exec_cli.sh: EOF instead of go does not start the CLI"; else fail_msg "shim EOF (ec=$shim_ec)"; fi

# A timeout on a resumed run stays a timeout, not "exact resume failed".
new_run; seed="$run"
run_cmd env PATH="$STUBS:$PATH" STUB_OUT='VERDICT — seed' "$BASH_BIN" "$SPAWN" --model Sonnet --project "$ROOT" --run "$seed"
claude_sid="$(cat "$seed/session-id")"
new_run
cp "$seed/session-id" "$seed/session.json" "$run/"
run_cmd env PATH="$STUBS:$PATH" STUB_OUT='VERDICT — late' STUB_SLEEP=20 "$BASH_BIN" "$SPAWN" --model Sonnet --project "$ROOT" --run "$run" \
  --resume-id "$claude_sid" --timeout 2
if [[ "$ec" -eq 124 && "$(field "$run" failure_class)" == timeout && "$(cat "$run/last.md" 2>/dev/null)" != *"exact resume failed"* ]]; then
  ok "--timeout on a resumed run is reported as timeout"
else
  fail_msg "resume timeout (exit=$ec class=$(field "$run" failure_class) last=$(head -c 200 "$run/last.md" 2>/dev/null))"
fi

# A limit wait honours a cool-off that another run pushed later while it slept.
new_run; ext_run="$run"
(wait_for "$ext_run/bg.err" "usage limit, waiting" && "$PYTHON" -c 'import sys, time; sys.path.insert(0, sys.argv[1]); import runs; runs.set_cooloff("agy", "quota-r", time.time() + 4, "test", "peer")' "$ROOT/scripts") &
ext_start=$SECONDS
env PATH="$STUBS:$PATH" STUB_FIXTURE="$FIX/agy-429" STUB_RESET=1s DELEGATOR_WAIT_BUFFER=0 \
  "$BASH_BIN" "$SPAWN" --backend agy --model quota-r --project "$ROOT" --run "$ext_run" >/dev/null 2>"$ext_run/bg.err" && ec=0 || ec=$?
if [[ "$ec" -eq 0 && "$(head -n 1 "$ext_run/last.md")" == "VERDICT — RESUMED" && "$(cat "$ext_run/bg.err")" == *"cool-off extended"* \
   && $((SECONDS - ext_start)) -ge 3 ]]; then
  ok "limit wait: an extended cool-off is waited out before the resume"
else
  fail_msg "extended cool-off (exit=$ec err=$(cat "$ext_run/bg.err") last=$(head -c 200 "$ext_run/last.md" 2>/dev/null))"
fi
if [[ "$(cat "$ext_run/wait-run.txt")" != /tmp/* || -z "$(command -v cygpath)" ]]; then ok "wait-run.txt holds a native path"; else fail_msg "wait-run.txt ($(cat "$ext_run/wait-run.txt"))"; fi

# A permission failure without a resumable session says to spawn fresh.
new_run
mkdir -p "$run/fx"
printf 'partial\n' >"$run/fx/stdout.md"
printf 'permission required: Execute rm (headless run cannot ask for approval)\n' >"$run/fx/stderr.log"
printf '0' >"$run/fx/exit"
run_cmd env PATH="$STUBS:$PATH" STUB_FIXTURE="$run/fx" "$BASH_BIN" "$SPAWN" --model "Grok 4.7" --effort high --project "$ROOT" --run "$run"
can_resume="$("$PYTHON" -c 'import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import runs; print(runs.resumable(Path(sys.argv[2])))' "$ROOT/scripts" "$run")"
want_hint="spawn fresh"; [[ "$can_resume" == True ]] && want_hint="Resume this session with --resume-id"
rm -f "$run/session-id"
if [[ "$(field "$run" failure_class)" == permission_error && "$(cat "$run/last.md")" == *"$want_hint"*    && "$("$PYTHON" -c 'import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import runs; print(runs.resumable(Path(sys.argv[2])))' "$ROOT/scripts" "$run")" == False ]]; then
  ok "permission hint follows the checkpoint"
else
  fail_msg "permission hint (last=$(tail -c 300 "$run/last.md"))"
fi
rm -f "$DELEGATOR_STATE"/cooloff/agy--quota-r*

got="$(DELEGATOR_WAIT_BUFFER=0 "$PYTHON" -c 'import sys; sys.path.insert(0, sys.argv[1]); import registry as reg; from datetime import datetime; print(reg.limit_decision("Rate limited. Try again at 2026-09-22T12:00:03", datetime(2026, 9, 22, 12, 0, 0, 200000)))' "$ROOT/scripts")"
if [[ "$got" == "wait 3" ]]; then ok "limit: a fractional wait rounds up, never waking before the reset"; else fail_msg "limit ceil (got '$got')"; fi


# A waiter cancelled during the slot hand-off leaves the previous holder as the dependency.
chain="$("$PYTHON" - "$ROOT/scripts" <<'PY'
import json, sys, tempfile
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import supervise
d = Path(tempfile.mkdtemp())
a, b = d / "a", d / "b"
a.mkdir(); b.mkdir()
(a / "status.json").write_text(json.dumps({"state": "running"}), encoding="utf-8")
owner = d / "slot-0.owner"
owner.write_text(str(a) + "\n", encoding="utf-8")
supervise.cancelled = True
supervise.wait_previous_holder(owner, b, lambda: True, limit=1)
kept = owner.read_text(encoding="utf-8").strip() == str(a)
supervise.cancelled = False
(a / "status.json").write_text(json.dumps({"state": "finished"}), encoding="utf-8")
supervise.wait_previous_holder(owner, b, lambda: True, limit=1)
print(kept, owner.read_text(encoding="utf-8").strip() == str(b))
PY
)"
if [[ "$chain" == "True True" ]]; then ok "slot owner: claimed only after the hand-off, never by a cancelled waiter"; else fail_msg "slot owner chain ($chain)"; fi

# A checkpoint that is valid JSON but not an object is simply not resumable.
nullck="$("$PYTHON" - "$ROOT/scripts" <<'PY'
import sys, tempfile
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import runs
d = Path(tempfile.mkdtemp())
(d / "session.json").write_text("null", encoding="utf-8")
(d / "session-id").write_text("x\n", encoding="utf-8")
print(runs.resumable(d))
PY
)"
if [[ "$nullck" == False ]]; then ok "resumable: a non-object session.json is not resumable"; else fail_msg "resumable null ($nullck)"; fi

finish
