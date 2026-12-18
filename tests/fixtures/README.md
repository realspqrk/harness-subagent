# Replay fixtures

Real CLI output, sanitised (ids, paths and prose replaced). Stub CLIs in `tests/spawn_test.sh` replay them: `events.jsonl` or `stdout.md` on stdout, `stderr.log` on stderr, `exit` as the exit code.

| Fixture | Recorded from | Expected class |
|---|---|---|
| `agy-429` | agy 1.5.x, plan quota hit by a parallel fan-out (2026-12-01) | `usage_limit`, reset in 10m46s |
| `grok-denial` | grok 1.0.x headless, `--permission-mode auto`, blocked shell command (2026-12-01) | `permission_error` |
| `grok-402-login` | grok headless, a stale login answered with HTTP 402 "usage balance exhausted" (2026-12; wording reconstructed from the run log) | `auth_error` when `grok models` says not authenticated, else `usage_limit` (billing, no wait) |
| `codex-policy-refusal` | codex exec JSONL, a benign security review stopped by the safety filter (2026-12; event shape reconstructed) | `policy_refusal` |
| `external-citations` | a report citing another repo's files through GitHub links (2026-12-18, paths sanitised) | only the local `nope/missing.py:4` is flagged |
| `codex-429-then-refusal` | codex exec JSONL: a retried 429 with a 1 s reset, then the safety filter ends the turn (review finding, 2026-12-18; event shape reconstructed) | `policy_refusal`: the final error wins, no limit wait |
| `codex-429-then-context` | codex exec JSONL: a retried 429 (1 s), then the turn fails on an error no pattern names (review r2, 2026-12-18; reconstructed) | `no_verdict`: an unclassified final error, never a limit wait |
| `codex-429-then-final-429` | codex exec JSONL: a retried 429 (1 s), then the final 429 with a 2 h reset (review r2; reconstructed) | `usage_limit`, reset from the final error (2 h), not 1 s |
| `codex-verdict-then-503` | codex exec JSONL: the last message holds a VERDICT, then the turn fails with HTTP 503, exit 0 (review r2; reconstructed; `last.txt` is what the stub writes to `-o`) | `provider_error`: a VERDICT never masks the final error |
| `codex-report-then-429` | codex exec JSONL: the last message holds a VERDICT, then the turn fails on a 429 with a 1 s reset (review r3; reconstructed) | `usage_limit`: the saved report does not stop the wait and resume |
| `codex-429-then-final-429-noreset` | codex exec JSONL: a retried 429 (1 s), then a final 429 that states no reset (review r3; reconstructed) | `usage_limit`, no reset: no wait, no cool-off from the retried delay |
| `codex-conflict-then-429` | codex exec JSONL: two different thread ids, a VERDICT, then a final 429 with a 1 s reset (review r4; reconstructed) | `usage_limit` with a failed session capture: no automatic resume, cool-off kept |
| `codex-final-429-multiline` | codex exec JSONL: the final error is a plain two-line string, the reset on the first line (review r4; reconstructed) | `usage_limit`, 2 h; the cool-off evidence is the line with the limit |
| `codex-resume-verdict-stderr-429` | a codex resume: same thread, a VERDICT, a 429 with a 2 h reset on stderr only, exit 1 (review r5; reconstructed) | on a resume: `exact resume failed` stays, `usage_limit`, 2 h cool-off |
| `codex-resume-429-then-persist-error` | a codex resume: a VERDICT, a retried 429 and a fatal persistence error on stderr, exit 1 (review r5; reconstructed) | on a resume: `exact resume failed` stays |
| `codex-conflict-then-429-noreport` | codex exec JSONL: two thread ids, no report, a final 429 (review r5; reconstructed) | `usage_limit`; `last.md` also names the failed session capture |
| `codex-final-429-two-lines` | codex exec JSONL: the final error is `HTTP 429: too many requests` and `Try again in 2h` on two lines (review r5; reconstructed) | `usage_limit`, 2 h; the cool-off evidence keeps both lines |
| `codex-resume-verdict-prose-reset` | a codex resume: a VERDICT whose text says `retry in 10s`, a 429 with a 2 h reset on stderr only, exit 1 (review r6 R6-1; reconstructed) | `usage_limit`, 2 h cool-off: the reset is never read from the report |
| `codex-resume-completed-persist-error-date` | a codex resume: a VERDICT that names a release date, a retried 429 and a fatal persistence error on stderr, `turn.completed`, exit 1 (review r6 R6-1; reconstructed) | no reset, no cool-off: neither the date in the report nor the retried 429 |
| `codex-resume-completed-retry-after` | a codex resume: a VERDICT, a retried 429 with `Retry-After: 30` and a fatal persistence error on stderr, `turn.completed`, exit 1 (review r6 R6-1; reconstructed) | no reset, no cool-off: the completed turn got past the 429 |
| `codex-resume-verdict-stderr-429-1s` | a codex resume: same thread, a VERDICT, a 429 with a 1 s reset on stderr only, exit 1 (review r6 R6-2; reconstructed) | `usage_limit`; waits once and resumes the same thread; the same limit again stops |
| `codex-final-429-clock-line` | codex exec JSONL: the final error is `HTTP 429: too many requests` and `Try again at 18:40` on two lines (review r6 R6-3; reconstructed) | `usage_limit`; the cool-off evidence keeps both lines |
