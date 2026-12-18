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
