<div align="center">

<img src="assets/logo.svg" width="104" alt="harness-subagent logo: a parent node hands work to a child node, and the result comes back">

# harness-subagent

### Hand a bounded task to another coding-agent CLI, then judge what comes back.

An [Agent Skill][agentskills] for [Claude Code][claude] · [Codex][codex] · [Grok Build][grok] · [Antigravity][agy] · [Cursor CLI][cursor] · [Muse Code][muse]

[![License: MIT][mit-badge]][mit]
[![Release][release-badge]][release]
[![Agent Skills][skills-badge]][agentskills]

**[Install](#installation)** · [Use it](#use-it) · [Protocol](SKILL.md) · [Models](references/models.md)

</div>

Ever wanted to call **Codex** from **Claude Code**?  
Ever wanted **Grok Build** to invoke **Claude Code**?  
Ever wanted **Claude Code** to send a diff to **Gemini** or **GPT** for a second opinion?

That is this skill. You stay in the agent you already use. It becomes the parent. Across the session it delegates as often as the work needs: a single spawn, review rounds that resume the same child, or parallel lanes. For each spawn it writes a brief, starts another CLI in the background, reads that CLI's report, and tells you what it agrees with, what it does not, and what it will do next.

The child is not an oracle. A model that reviews its own work repeats its own blind spots. A model trained by a different vendor may not. That value is lost if the parent forwards the answer without judging it.

Supported child CLIs: Claude Code (`claude`), Codex (`codex`), Grok Build (`grok`), Antigravity (`agy`), the Cursor CLI (`cursor-agent`), and Meta's Muse Code (`muse`). Name the CLI, model, or effort and that wins. Leave any of them out and the parent fills the gap from a short task table that prefers a different vendor than itself. No personas.

This is a [Claude skill](https://code.claude.com/docs/en/skills) in the [Agent Skills](https://agentskills.io) format. Any agent that can run a shell command in the background can use it.

**Do not use it** to install those CLIs, for questions the parent can answer from its own context, or inside a child it launched. A child never delegates again.

## Installation

```bash
npx skills add realspqrk/harness-subagent -g
```

That is the [skills.sh](https://skills.sh) installer. `-g` installs at user level, for example `~/.claude/skills/harness-subagent` for Claude Code or `~/.cursor/skills/harness-subagent` for Cursor ([paths](https://github.com/vercel-labs/skills#supported-agents)). Update later with `npx skills update -g`.

Without npx, clone it into your agent's skills folder:

```bash
git clone https://github.com/realspqrk/harness-subagent.git ~/.claude/skills/harness-subagent
```

**Requirements**

- At least one of `claude`, `codex`, `grok`, `agy`, `cursor-agent`, or `muse` on `PATH` and logged in.
- Python 3 (`python` or `python3`).
- Windows: Git Bash. The parent runs `scripts/spawn.sh` through Git Bash. [SKILL.md](SKILL.md) has the exact invocation.

CI runs the spawn tests on Linux, macOS, and Windows with stub CLIs. No vendor login is used.

### Health check

From the installed skill folder:

```bash
scripts/health.sh            # one row per CLI: name, version, login, update
scripts/health.sh --update   # same, and runs each CLI's own update command
```

Example output (tab-separated):

```text
claude   2.1.280 (Claude Code)   logged-in       -
codex    codex-cli 0.155.1       logged-in       -
grok     missing                 -               -
agy      1.5.15                  login-unknown   -
cursor   2026.09.08-6caf4ff      logged-in       -
muse     Muse Code 1.4.6 (1.4.6-R6000.1)  login-unknown   -
```

The exit code is 0 only when every CLI is present, every CLI with a login check is logged in, and (with `--update`) every update succeeded. A CLI you never use shows up as `missing` and makes the exit code 1. Read the rows. `agy` and `muse` have no login status command, so they always report `login-unknown`. The per-CLI login and update commands are in the Health section of [SKILL.md](SKILL.md#health).

## Use it

The protocol is [SKILL.md](SKILL.md). This is the short version.

1. **You name the CLI and the model, or let the parent pick.** Spoken names such as Opus 5.5, Fable, Sonnet 5.5, Astra, Sol, Terra, Luna, Grok 4.7, Muse Wonder, Wonder Full, Spark, Ember, Gemini 4 Neon, Gemini 4 Carbon, Gemini 4 Hydrogen, and Gemini 4 Argon resolve to exact ids in [references/models.md](references/models.md), which also lists prices and effort levels. For any other Antigravity or Cursor model, pass the id that CLI accepts. If you leave the CLI, model, or effort out, the parent fills each blank from the task table in [SKILL.md](SKILL.md#when-none-is-named), says what it picked, and spawns. Cursor has no column. If you name Cursor without a model, the parent lists its models and asks once. Without a named effort, Cursor and agy ids outside the registry keep the CLI default. It never picks `max`, `ultra`, Fable, Wonder Full, or Grok 4.7 Fast on its own.
2. **The parent writes a brief.** It creates `brief.md` in a new temp run directory: one task sentence, where to look, what was already tried, and when it is done. It names paths. It does not paste the repo. For grok, `spawn.sh` copies that prompt into the project for the run and tells grok to use its file tools. The copy is deleted on exit.
3. **The parent runs `scripts/spawn.sh` in the background** and waits for it to exit.
4. **The parent judges the report.** It reads `last.md`, `capture-status.txt`, `status.json`, and the exit code, then says what it agrees with, what it does not, and what it will do. A pasted report is not an answer.

```text
you ──> parent ──brief.md──> spawn.sh ──> child CLI
             ^                               │
             └──────── report.md ────────────┘
parent judges ──> you
```

That drawing is one spawn. The parent repeats it for the next task, resumes the same child for another round, or starts independent tasks side by side.

Things you can say:

- *Ask Codex with Astra, effort high, to review the diff on this branch. Resume that same child to check the fixes.*
- *Have Claude Code with Opus 5.5 build the settings page layout in `src/ui/settings/`.*
- *Ask Grok 4.7 to try to refute the plan in `docs/plan.md`.*
- *Use harness-subagent: Sol, medium effort. Find out why `tests/api` flakes on CI. Report only, no edits.*
- *Get Fable 5.2 to review this migration before I merge it.*
- *Get a second opinion on this plan from another vendor.* (The parent picks the model and effort.)

Each spawn is one whole, bounded task. A parent delegates many of them over a session. "Implement and then review it" is two spawns, or one spawn plus the parent's own review.

Every CLI here documents a headless mode. Run the stock CLI under your own login. A spawn is a whole task, never one turn of another agent's loop. The rules are in [SKILL.md](SKILL.md#vendor-terms). [references/terms.md](references/terms.md) quotes each vendor. Cursor's acceptable use policy bans automated access in plain words. Read it before you delegate to `cursor-agent`.

## Loops, lanes and limits

Detail is in [Loops and lanes](SKILL.md#loops-and-lanes), [When the child hits a limit](SKILL.md#when-the-child-hits-a-limit), and [When the result falls short](SKILL.md#when-the-result-falls-short).

- **Rounds.** A follow-up on the same work, such as checking fixes after a review, resumes that child with `--resume-id` and the same model and effort. Each round is a new bounded task with its own brief. Pass `--loop` and `--round` on every round, and `--tag` on every spawn. After a fully done result, new scope gets a new session and a new "Done when".
- **Lanes.** Independent tasks run as parallel spawns. Spawns of one CLI share one plan quota. Set `HARNESS_SUBAGENT_MAX_<CLI>=N` when you want a ceiling, such as `HARNESS_SUBAGENT_MAX_AGY=3`. Extra spawns wait for a slot, then exit 75. Writers that share one working tree run one at a time.
- **Limits.** If a usage limit is not a billing block, names a reset within 24 hours, and the run saved its session, `spawn.sh` waits and resumes that same session once. agy quota 429s count as usage limits. A stated reset also starts a local cool-off: until that time, a new spawn of that CLI and model exits 75 at once, instead of probing the quota. Any other limit stops the run. The parent reports it and waits. It does not switch CLI or model.
- **Failure class.** Each run writes `status.json` with a failure class, so a quota or permission stop is distinct from a weak answer. The classes and what to do next are in [When the result falls short](SKILL.md#when-the-result-falls-short).
- **Ledger.** One line per run goes to `runs.jsonl` in the local state directory. Nothing is sent anywhere. Set `HARNESS_SUBAGENT_LEDGER=0` to turn it off. `scripts/runs.py stats` shows failures, durations, and tokens. `scripts/runs.py loops` shows rounds per loop. `scripts/runs.py active` shows spawns that have started and not finished. Tokens are read from the CLI output where that CLI documents them (codex, agy, claude).
- **Supervision and checks.** `--timeout SECONDS` stops the child's whole process tree at that wall clock (exit 124). With a cap or `--timeout`, cancelling `spawn.sh` also stops that tree; `HARNESS_SUBAGENT_SUPERVISE=1` turns this on for every spawn. Without supervision, a cancelled `spawn.sh` can leave the CLI running and spending quota. `--read-only` warns when the run changed the project's git status. A warning also appears when cited `file:line` references do not resolve.

## With Superpowers

[Superpowers](https://github.com/obra/superpowers) is a development methodology built from skills. Several of its skills dispatch subagents through the host's own subagent tool:

- `requesting-code-review` sends a reviewer subagent the base and head commits.
- `subagent-driven-development` runs an implementer and a task reviewer per plan task, then a whole-branch review at the end.
- `dispatching-parallel-agents` runs one agent per independent problem.

Superpowers says user instructions (`CLAUDE.md`, `AGENTS.md`, `GEMINI.md`) take precedence over its skills. So the routing goes in your host instructions. This skill does not load Superpowers, and Superpowers does not need to know about this skill.

**Best practice:** route the review steps, not every subagent. Superpowers already runs a review after each task. The whole-branch review at the end of `subagent-driven-development`, and `requesting-code-review` before a merge, are the points where a different vendor's model adds the most. Keep implementer subagents native. A CLI spawn per task costs a fresh process and a fresh context.

Example `CLAUDE.md` lines:

```markdown
## Reviews
- When a Superpowers skill asks for a whole-branch review or a pre-merge code
  review, run that review with harness-subagent: Codex, model Sol, effort high.
- Keep implementer and per-task reviewer subagents native.
- Treat the report like any reviewer's: fix what holds up, push back with reasons.
```

The brief the parent writes then looks like this:

```markdown
# YOU ARE THE WORKER. DO NOT SPAWN.
Do not load harness-subagent. Do not run scripts/spawn.sh.

## Task
Review the branch diff a7981ec..3df7661 against the plan. Report issues by severity.

## Where to look
docs/superpowers/plans/deployment-plan.md, then `git diff a7981ec..3df7661`.

## Already tried
Per-task reviews passed for tasks 1–4.

## Done when
Every Critical and Important issue names a file and line, or the report says there are none.
```

If the child CLI also has Superpowers installed, its `using-superpowers` bootstrap tells a dispatched subagent to skip it. The brief's first line already says the child is a worker.

## With pstack `poteto-mode`

[pstack](https://github.com/cursor/plugins/tree/main/pstack) is poteto's skill set for Cursor, installed with `/add-plugin pstack`. [`/poteto-mode`](https://github.com/cursor/plugins/blob/main/pstack/skills/poteto-mode/SKILL.md) is its entry point. It matches a task to one of twenty-three playbooks and runs the other skills as the steps need them. You start it by name, and it stays on across turns.

Its subagent rules already fit this skill's protocol. It runs subagents in the background, passes file pointers instead of pasted context, sets an explicit model per role, and says: "You own every subagent's work. Review the diff and write your own summary, don't pass through what it said." So harness-subagent only changes where a delegate runs: in another vendor's CLI instead of a Cursor `Task`.

**Best practice:** put the routing in its own always-applied Cursor rule. `/setup-pstack` writes per-role models to `~/.cursor/rules/pstack-models.mdc` and overwrites the whole file each time it runs, so lines you add there get lost. Leave pstack's multi-model skills (`interrogate`, `arena`, `architect`, `swarm`) on their configured panels unless you want to replace them.

Example `~/.cursor/rules/harness-subagent.mdc`:

```markdown
---
description: Route larger poteto-mode delegates through harness-subagent
alwaysApply: true
---
When poteto-mode would spawn a subagent for a medium-to-demanding task,
use the harness-subagent skill instead.
Use Opus for UI work.
Use a named Codex model, such as Sol or Astra, for visual testing.
Leave interrogate, arena, architect, and swarm panels as configured.
```

### This is how I use it.

This is my setup, not the protocol. The skill does not enforce these model choices.

I run pstack `poteto-mode` in the Cursor GUI, locally. I tell the parent: whenever you would spawn a subagent for a medium-to-demanding task, use harness-subagent instead. Use Opus for UI work. Use Codex for visual testing.

Opus is the spoken name for Opus 5.5. The visual-testing line names only the Codex CLI, so the parent fills the model and effort from the task table. Name a model from [references/models.md](references/models.md), such as Sol or Astra, to pin it. Those picks are mine. A rule like this overrides the skill's default table. Put your own in your rule.

## License

[MIT](LICENSE). Gerhard Petermeir / [realspqrk](https://github.com/realspqrk). Issues welcome; PRs are not the default.

[mit-badge]: https://img.shields.io/github/license/realspqrk/harness-subagent
[mit]: LICENSE
[release-badge]: https://img.shields.io/github/v/release/realspqrk/harness-subagent
[release]: https://github.com/realspqrk/harness-subagent/releases/latest
[skills-badge]: https://img.shields.io/badge/Agent%20Skills-compatible-111111
[agentskills]: https://agentskills.io
[claude]: https://code.claude.com/docs/en/headless
[codex]: https://github.com/openai/codex
[grok]: https://docs.x.ai
[agy]: https://antigravity.google/docs/cli
[cursor]: https://cursor.com/docs/cli/overview
[muse]: https://dev.meta.ai/docs/muse-code
