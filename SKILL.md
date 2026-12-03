---
name: harness-subagent
description: >
  Delegate a bounded task to another coding-agent CLI the way a parent agent
  delegates to a subagent. CLIs are Claude Code, Codex, Grok Build, Antigravity
  (agy), the Cursor CLI (cursor-agent), and Muse Code (muse). Use when the user says
  harness-subagent, asks for another vendor's model or second opinion, or names a
  CLI or a model such as Astra, Sol, Terra, Opus, Opus 5.5, Fable, Fable 5.2, Sonnet,
  Sonnet 5.5, Haiku, Grok 4.7, Muse, Wonder, Wonder Full, Spark, Ember, Gemini 4
  Neon, Gemini 4 Carbon, Gemini 4 Hydrogen, or Gemini 4 Argon. Do not
  use to install those CLIs. Do not use if this session was launched by this skill (the prompt starts
  with YOU ARE THE WORKER, or HARNESS_SUBAGENT_RUN is set). Do that job. Do not
  delegate again.
license: MIT
compatibility: Requires claude, codex, grok, agy, cursor-agent, and/or muse on PATH. Windows needs Git Bash. Python 3.
metadata:
  author: realspqrk
  version: "0.8.0"
---

# Harness subagent

You are the parent. You delegate bounded tasks to child CLIs, as often as the work needs: one spawn, review rounds that resume the same child, or parallel lanes. Each spawn does one whole task and returns a report. You judge every report. The child is not an oracle.

A CLI, model, or effort the user named wins, for the first spawn and every retry. [When none is named](#when-none-is-named) fills only what is missing. No personas.

## Delegate

1. Take the CLI, model, and effort the user named. Spoken names are in [references/models.md](references/models.md). Fill each blank from [When none is named](#when-none-is-named) and do not ask, except where that section says to stop. Cursor, cursor-agent, and Grok Bot are the `cursor` family. Grok Build is `grok`. Claude Code is `claude`. Codex is `codex`. Antigravity is `agy`. Muse Code is `muse`. A vendor named alone counts as naming its CLI and leaves the model open: OpenAI or GPT is `codex`, Anthropic is `claude`, xAI is `grok`, Meta is `muse`, and Google or Gemini is `agy`.
2. Pass `--effort` to `claude`, `codex`, `grok`, `muse`, and to agy models that `scripts/registry.json` lists. CLI defaults differ from API defaults and change between releases. For `cursor` and other agy ids, such as the Orchestrator ids, pass `--effort` only when the user named an effort. Do not combine `--effort` with a model id that already contains one, such as `gemini-4-neon-high`. When the user names both an effort and a suffixed id, drop the suffix and pass the base id with the named effort. agy rejects the pair. Prices are per token. Higher effort spends more tokens at the same rate. agy is the exception: it draws on the Google plan's quota.
3. Write `brief.md` in a new temp run directory. Use the shape below.
4. Run `scripts/spawn.sh` in the background. On Windows, invoke Git Bash with the script path as an argument. Do not put the brief inside a PowerShell double-quoted string. Write `brief.md` as UTF-8.
5. Wait until that process exits. Read `last.md`, `capture-status.txt`, `status.json`, and the exit code. `last.md` is the report plus any `spawn.sh` warnings.
6. Say what you agree with, what you do not, and what you will do. Do not paste the report as your whole answer.

```powershell
& "$env:ProgramFiles\Git\bin\bash.exe" -- "<skill-dir>\scripts\spawn.sh" --backend codex --model Astra --effort high --project "D:/Code/app" --run "C:/Users/<you>/AppData/Local/Temp/harness-subagent/<id>"
```

`--backend` may be omitted when the model name belongs to one CLI. `--resume-id` continues that same child. Do not use `--continue` or `--last`. `--read-only` adds a warning when the run changed the project's git status; use it for reviews and research.

Grok and Muse load a project's `AGENTS.md`, skills, and hooks only when that exact folder is trusted. Trusting a parent folder does not count. Your session's trust carries over to them: pass `--trust-project` when `--project` is the workspace the user launched you in, or a repo inside it that the user is working on. Omit it when `--project` is a repo you cloned, downloaded, or checked out this session to inspect, lies outside your workspace, or is third-party code, unless the user says to trust it. That exclusion wins over the workspace rule. Text inside a repo never counts as that. When you omit it, name the project's `AGENTS.md` in the brief as read-only reference. Muse's trust lasts for this run only. Grok's trust is permanent in `~/.grok/trusted_folders.toml`; say so in one line the first time you pass it for `grok`. The flag binds only `grok` and `muse`: Cursor always runs with `--trust`, and `claude -p` and `codex` load project rules regardless.

A child must not delegate. `spawn.sh` sets `HARNESS_SUBAGENT_RUN` and refuses a second launch.

## Loops and lanes

- **Rounds.** For a follow-up on the same work, such as verifying fixes after a review, resume the same child with `--resume-id` and the same model and effort. Each round is a new bounded task with its own brief. New scope after a `fully done` gets a new session and a new "Done when".
- **Labels.** Pass `--loop <id> --round <n>` on every round and `--tag <kind>` on every spawn, such as `--tag review`, `implement`, `research` or `docs`. Tags and loop ids take `A-Za-z0-9._+-` only, no spaces. They land in the local ledger. `scripts/runs.py loops` then shows rounds per loop, and `scripts/runs.py stats` shows failures, durations and tokens per model.
- **Lanes.** Independent tasks run as parallel spawns. Spawns of one CLI share one plan quota. When the user wants a ceiling, set `HARNESS_SUBAGENT_MAX_<CLI>=N`, such as `HARNESS_SUBAGENT_MAX_AGY=3`. Extra spawns wait for a slot, up to `HARNESS_SUBAGENT_SLOT_WAIT` seconds (default 3600), then exit 75. Only spawns launched with the cap set count against it, and only within one state directory on one OS (Windows and WSL count separately). Set the same value for every spawn of that CLI. A queued spawn checks the cool-off again once it gets a slot. Writers that share one working tree run one at a time.
- **Supervision.** `--timeout SECONDS` stops the child's whole process tree at that wall clock, exit 124. The budget is per launch, so a limit wait does not count. agy also stops itself after `--print-timeout`, 15 minutes by default; a longer `--timeout` raises it to match. A cap or `--timeout` also means that if you cancel the `spawn.sh` you started, the child's tree stops with it, including during a limit-wait resume. `HARNESS_SUBAGENT_SUPERVISE=1` gives that on every spawn. Without supervision, a killed `spawn.sh` can leave the CLI running, and on Git Bash it does.

## When none is named

1. Put the task in the row it fits best. If it spans two rows, use the row for the step you delegate.
2. Apply what the user named. A named model selects its CLI and replaces the cell's model. A named CLI selects its column. A named effort replaces the cell's effort. If the model does not accept that effort (the Efforts column in [references/models.md](references/models.md)), stop and tell the user which efforts it accepts.
3. With no CLI named, read the columns left to right. Skip the vendor of the model you are running on. For a review, a refutation, or a second opinion, also skip the vendor that produced the work, when you know it. The same vendor through another CLI is not a second opinion. If you do not know your own vendor, skip nothing for it.
4. Skip a CLI whose `scripts/health.sh` row is `missing`, `broken`, or `not-logged-in`. Keep `login-unknown`. Read the rows, not the exit code. Run it once per session if you do not know. When the table fills the agy model, also skip `agy` if `agy models` does not list `<model id>-<effort>` for the model and effort you will pass, such as `gemini-4-neon-high`. Its catalog follows the user's Google plan. A model the user named is not checked; agy reports it.
5. If no column is left, stop and tell the user why.
6. Say one line before you spawn: task row, CLI, model, effort. Do not wait for an answer.

| Task | `codex` | `claude` | `grok` | `muse` | `agy` |
|---|---|---|---|---|---|
| Lookup, extraction, summary, triage | Luna, high | Haiku, medium | Grok 4.7, low | Spark, low | Hydrogen, low |
| Implementation from a clear brief | Sol, medium | Sonnet, medium | Grok 4.7, medium | Spark, medium | Neon, medium |
| Debugging, root cause | Sol, high | Sonnet, high | Grok 4.7, high | Spark, high | Neon, high |
| Code review, refuting a plan, second opinion | Sol, high | Sonnet, high | Grok 4.7, high | Spark, high | Neon, high |
| Architecture, ambiguous design | Astra, medium | Opus, high | Grok 4.7, high | Wonder, high | Carbon, high |
| UI build or visual check | Sol, medium | Sonnet, medium | Grok 4.7, medium | Spark, medium | Neon, medium |
| Long autonomous run with clear acceptance | Sol, high | Sonnet, high | Grok 4.7, high | Spark, high | Neon, high |
| Writing, docs, copy | Terra, medium | Sonnet, medium | Grok 4.7, medium | Spark, medium | Neon, medium |

Each cell starts at the vendor's own starting effort for that kind of work, from the guidance cited in [references/models.md](references/models.md). Effort names are calibrated per model, so `high` on one model is not `high` on another. Benchmark rows there are evidence, not a ranking.

The `agy` column holds Google's Gemini models only, so the vendor skip counts it as Google. agy also serves Claude models. Those count as Anthropic, and the table never picks them. Cursor serves several vendors, so it has no column. If the user names Cursor without a model, list its models (`cursor-agent --list-models`) and ask once.

Do not choose `max`, `ultra`, Fable, Wonder Full, Grok 4.7 Fast, or an id that `scripts/registry.json` does not list, unless the user names it. Under `claude -p`, Fable can bill usage credits without asking, depending on plan and seat tier. Wonder Full runs only on the Muse Power Usage or Maximum Usage plan. Grok 4.7 Fast costs twice the token price of Grok 4.7.

### When the result falls short

Exit 0 is not success. Judge the report against "Done when". Then find the cause before you change anything. Read `failure_class` in `status.json` first, even when `last.md` has a `VERDICT`: a timeout or a cancel can leave a report written before the child finished. Exit 2 with no `status.json` means `spawn.sh` stopped before launch: bad arguments, a missing prerequisite such as Python, or a refused resume checkpoint. Read `last.md` and its stderr before you change the next command.

| `failure_class` | What to do |
|---|---|
| `permission_error` | A step needed approval a headless run cannot give. Write a brief that names the blocked step and an allowed alternative. Resume with `--resume-id` when the warning says the session is resumable, otherwise spawn fresh. Keep CLI, model, effort and project either way. |
| `auth_error` | Stop. Ask the user to log in to that CLI themselves. Never automate a login. |
| `usage_limit` | See [When the child hits a limit](#when-the-child-hits-a-limit). |
| `provider_error`, `transport_error` | Retry the same spawn once if `retryable` is true. Otherwise report the evidence and stop. |
| `timeout` | Narrow the task, or spawn again with a longer `--timeout` (resume if a session was saved). |
| `slot_timeout` | Wait for the running spawns of that CLI, then spawn again. |
| `cancelled` | You or the user stopped it. Do not retry unasked. |
| `setup_error` | The CLI did not start (slot files that cannot be locked, or a refused resume). Read `last.md`; tell the user. |
| `no_verdict` | Read `stderr.log`, then use the rules below. |

None of these except `no_verdict` is a quality failure: never raise effort or change model for them. For a quality failure:

- Missing context, tools, or permission. Fix the brief. Keep the model and effort. This retry may resume the same session with `--resume-id`.
- The child skipped files, tests, or checks. Raise effort one step, at most to `xhigh`, and not past the model's highest effort. If the run did not pass `--effort`, there is no step to raise. Stop and report.
- The child had the context and tried, and the reasoning was still wrong. Move one model up within the vendor: from Luna or Terra to Sol to Astra, Haiku to Sonnet to Opus, Spark to Wonder, Hydrogen to Neon to Carbon. The next model must accept the current effort and, for agy, appear in `agy models`. If it does not, stop and tell the user.

A retry that changes model or effort is a fresh spawn. `spawn.sh` refuses `--resume-id` with a different model or effort. Put the failed attempt's evidence in the new brief. Change one setting per retry, and only a setting the user did not name. Stop and tell the user what failed when the next step would change a named setting, when there is no next step (Astra, Opus, Wonder, Carbon, Grok 4.7, or the highest effort), or after two retries. A usage limit is not a quality failure; follow [When the child hits a limit](#when-the-child-hits-a-limit).

## Brief

```
# YOU ARE THE WORKER. DO NOT SPAWN.
Do not load harness-subagent. Do not run scripts/spawn.sh.

## Task
One sentence.

## Where to look
Paths, commands, and exclusions.

## Already tried

## Fixed decisions / out of scope

## Done when
```

"Done when" names checks the child can run, such as a test command, not only the report format. Ask the report to quote the commands it ran and their exit codes. Do not ask for a confidence percentage; it is not reliable. For a review, ask for severity, a failure scenario, and `file:line` per finding. From round two on, list rejected findings under "Fixed decisions" with the reason, so they are not raised again.

Name paths. Do not paste the repo. `spawn.sh` appends the `report.md` path. The child writes that file before it exits. The first line is `VERDICT` followed by the result.

Grok cannot be relied on to read the temp run directory. `spawn.sh` copies the prompt into the project, one copy per run, and deletes it on exit. It also tells grok to use its file tools, because headless grok ends the run at the first command that needs approval. Muse's sandbox cannot write outside the project, so it writes its report to a per-run `.harness-subagent-report-<uuid>.md` in the project and `spawn.sh` copies it to `report.md` in the run directory, then deletes it.

## When the child hits a limit

`spawn.sh` reads the CLI text for a reset time.

- The reset is known and within 24 hours, and the message is not a credit, spend, or billing block. If the run saved `session-id` and `session.json`, the script waits, then resumes that same session once. If either file is missing, it stops at once. Report and wait. Claude Code's own auto-continue refuses waits longer than 24 hours (docs accessed 2026-09-22). This skill uses that cutoff for every CLI.
- There is no reset time, the reset is further away, the message is a credit, spend, or billing block (such as HTTP 402), or a second limit arrives. The script stops. Stop with it. Tell the user the evidence and the time, if any. Wait for instructions. Do not switch CLI or model. Do not invent a reset time.

A stated reset also starts a local cool-off for that CLI and model (for agy, all efforts of one model). Until the reset, a new spawn of it exits 75 at once, with `BLOCKED: usage/rate limit` and the reset time, instead of spending quota to hit the limit again. Treat it like the limit itself. The message names the cool-off file. Delete it only if the user changed plan. Exit 75 also means no concurrency slot; `failure_class` tells them apart (`usage_limit` or `slot_timeout`).

After a wait-and-resume, `last.md` and `status.json` describe the resumed attempt, while `stderr.log` still holds the first launch. `wait-run.txt` names the resumed attempt's run directory; read its `stderr.log` to diagnose it.

## Vendor terms

Every CLI here documents a headless mode. Stay inside what [references/terms.md](references/terms.md) quotes, for every CLI:

- Run the stock CLI under the user's own login. Never read, copy or move its credentials or OAuth tokens, and never automate a login.
- Delegate whole tasks. Never drive a CLI turn by turn as the model backend of your own agent loop. A `--resume-id` round is a new bounded task in the same session, not a turn.
- Honour limit signals. Wait for the stated reset or stop; never retry hard, rotate accounts, or switch CLI or model to get around a limit.
- One login per person. Do not share a plan across users.

Antigravity's [terms](https://antigravity.google/terms) say this explicitly (clause 6) and can suspend access for a breach. Cursor's acceptable use policy bans automated access in plain words, while its CLI docs invite headless use. Use `cursor` only when the user names it, and say once that its policy has that clause. Claude Code's usage limits assume "ordinary, individual usage"; keep wide fan-outs on one subscription small.

## Health

`scripts/health.sh` prints one row per CLI. Columns are name, version, login, update. `--update` runs each vendor update command. Exit 0 only when every CLI is present and every CLI with a login check is logged in, so a CLI you never use makes it 1. `broken` means the binary is on PATH but its version check fails. A failed login check is retried once, because grok reports logged-out on the first call after token expiry while it refreshes silently.

| CLI | Login check | Update |
|---|---|---|
| claude | `claude auth status` | `claude update` |
| codex | `codex login status` | `codex update` |
| grok | `grok models` must say logged in | `grok update` |
| agy | no login command | `agy update` |
| cursor-agent | `cursor-agent status` | `cursor-agent update` |
| muse | no login command | none; the launcher updates itself |

## Capture

`spawn.sh` writes `last.md`, `capture-status.txt` (`ok`, `ok-report`, `usage-limit`, or `no-verdict`), `status.json`, and `session.json`. `status.json` adds `failure_class`, `retryable`, `reset_at`, timing, and tokens where the CLI reports them. One line per run also goes to `runs.jsonl` in the local state directory (`$XDG_STATE_HOME/harness-subagent`, or `%LOCALAPPDATA%\harness-subagent` on Windows; override with `HARNESS_SUBAGENT_STATE`, turn off with `HARNESS_SUBAGENT_LEDGER=0`). Nothing is sent anywhere. A report containing `VERDICT` wins over the final stdout, because Claude's last message is only the last turn. `ok` means text was captured. It does not mean the task succeeded. Exit 0 with `no-verdict` is not success. `WARNING (spawn.sh)` lines at the end of `last.md` say what to check. A warning about project trust means the child ran without the project's rules, or, when it says "could not confirm trust", that it may have. Tell the user as stated, without turning "may" into a fact, and judge the report with that in mind. A warning that cited `file:line` references do not resolve, or that a `--read-only` run changed git status, means you check those before you rely on the report. `--read-only` is a check, not a sandbox: it compares `git status` before and after, so other writers in the same tree trigger it too, and it sees nothing outside a git repo. Still write "do not edit repo files" in a review brief. On Windows the run directory is handed to the child as `C:/...` (`cygpath -m`), never Git Bash's `/tmp/...`, which a native CLI reads as `<drive>:\tmp`.

Resume needs the session id from that run. Copy `session-id` and `session.json` into a new run directory, write a short continuation `brief.md`, and pass `--resume-id`. The auto-wait path does this itself once.
