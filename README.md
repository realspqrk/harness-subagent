<div align="center">

<img src="assets/logo.svg" width="104" alt="Delegator logo: a grinning gator, as in dele-gator">

# Delegator

### Send each task to the coding agent that is best at it. Judge what comes back.

An [Agent Skill][agentskills] for [Claude Code][claude] · [Codex][codex] · [Grok Build][grok] · [Antigravity][agy] · [Cursor CLI][cursor] · [Muse Code][muse]

[![License: MIT][mit-badge]][mit]
[![Release][release-badge]][release]
[![Agent Skills][skills-badge]][agentskills]

**[Install](#install)** · [The matrix](#the-decision-matrix) · [The loop](#the-delegation-loop) · [Protocol](SKILL.md) · [Models](references/models.md)

</div>

```text
you    /delegate find out why the payment tests flake on CI
agent  Spawning Neon high for the debugging.
       … 6 min later …
agent  Neon traced it to a shared fixture clock. I agree with the fix, not with
       the retry it added. Applying the fix, dropping the retry.
```

Every coding agent is best at something. One vendor's model writes the cleanest UI, another finds the bug, a third catches what the first two missed in review. **Delegator** lets the agent you already work in hand each task to the one that fits: another CLI, the right model, the right effort. It checks first which CLIs you have installed and logged in, which models your account offers, and which one is at or near its usage limit.

You stay in your agent. It becomes the parent. For each task it picks a CLI, writes a brief, runs that CLI in the background, reads the report, and tells you what it agrees with, what it does not, and what it will do next. The child is not an oracle: a model that reviews its own work repeats its own blind spots, and the parent's judgment is the point.

**Built for long autonomous runs.** Once the skill is loaded, the agent routes every step on its own, round after round, without asking: the build to one model, the review to another vendor, the screenshots to a third, the icons to an image model. `/delegate` is the same thing started by hand. If you miss Cursor's original idea of the best model for every step, this is probably the closest thing to it for terminal agents: [across vendors, on your own subscriptions](#the-cursor-idea-on-your-own-subscriptions).

## What's new in 0.10

- **Gemini Helium.** Google's new fast model (18 Dec 2026) succeeds Hydrogen at the same price and is now the `agy` pick for lookups and tests.
- **X gets its own row.** `social` sends posts, threads, trends and breaking news to Grok, the only CLI with X search tools. A headless run on 18 Dec 2026 called them; xAI documents them for its API, not for `grok -p`, and some accounts get web search only, so the brief asks the child to name the tools it used. Research keeps Grok for the same reason.
- **"Can every agent work in this repo?"** `health.sh --project . --live` checks each CLI for login (a timeout is inconclusive, not logged out), billing blocks, quota and cool-offs, trust for that exact folder, and which rule files it should read. It then runs one short read-only canary through each usable CLI, which also shows whether Muse trusts the folder and whether each CLI loaded the project rules. It exits non-zero when a CLI the router would pick is blocked or unproven.
- **Backtested on 1,476 real runs.** Fixes for what actually went wrong:
  - A cancelled spawn records its end, and `runs.py gc` closes stale runs.
  - A Grok "402" that is really an expired login now says to log in again.
  - Provider safety refusals get their own class.
  - A finished run directory is never reused.
  - Queued spawns notice a new cool-off within 30 seconds while they wait.
  - The read-only warning ignores the skill's own hand-off files, and the citation warning ignores paths inside links to other repos.
- **Loop discipline.** Fan-outs run in waves with a quota check between them. Review loops get a severity floor and stop at round 5 with the trend. Numbered "Done when" checks are answered one by one.
- **Matrix refresh.** Five research lanes: benchmarks, vendor docs, users on X, architecture trends, and popular repos. Astra now leads design. Grok leaves long features: headless Grok stops at the first command that needs approval, so it cannot run the tests that prove a feature. Evidence is in [references/routing.md](references/routing.md).
- **Context sharing between agents.** The brief is the portable unit: the task, the files, `AGENTS.md` and skills, never another agent's transcript. The [Interoperable Context](https://interoperable-context.org/letter) letter (7 Dec 2026, no spec yet) also leaves chat history and memories out of what it calls portable.

## How a task gets routed

```text
           ┌──────────────── the decision matrix ────────────────┐
 task ───▶ │ ranked CLI · model · effort range per kind of task  │
           └──────────────────────────┬──────────────────────────┘
                                      ▼
           ┌──────────── what this machine can run ──────────────┐
           │ installed? logged in? in your catalog? cooling off  │
           │ after a usage limit? switched off in your config?   │
           └──────────────────────────┬──────────────────────────┘
                                      ▼
                     first pick that survives, effort set
                     by difficulty: easy ◀──── range ────▶ hard
```

1. **You named it?** A CLI, model, or effort you name always wins. *"Ask Astra, xhigh"* is final.
2. **You did not?** The parent picks the task's row in the matrix, says the difficulty, and runs `scripts/route.py`. The first pick your machine can run wins.
3. **Its own vendor on top?** For ordinary work the parent uses its own native subagent instead: cheaper, same quality. For reviews it skips its own vendor entirely, because the same vendor through another CLI is not a second opinion.
4. **A CLI at its limit?** Its next spawn would fail, so the route skips it until the stated reset and takes the next pick, and the parent says so: *"Codex resets at 18:40; spawning Neon high for the review instead."*

## The decision matrix

<!-- matrix:start -->
| Task | 1st | 2nd | 3rd | Also good |
|---|---|---|---|---|
| **Lookup, extraction, summary** <br><sub>`lookup`</sub> | Luna low–med `codex` | Haiku low–med `claude` | Helium low–med `agy` | Ember low–med `muse` |
| **Web research, current facts** <br><sub>`research`</sub> | Neon high–xhigh `agy` | Astra med–high `codex` | Fable\* high–xhigh `claude` | Opus med–high `claude` · Grok 4.7 med–high `grok` |
| **X pulse: posts, trends, breaking news, sentiment** <br><sub>`social`</sub> | Grok 4.7 med–high `grok` | Neon med–high `agy` | Astra med–high `codex` | Opus med–high `claude` |
| **Implementation from a clear brief** <br><sub>`implement`</sub> | Astra med–high `codex` | Sonnet med–high `claude` | Neon med–high `agy` | Sol med–high `codex` |
| **Large feature, long autonomous run** <br><sub>`feature`</sub> | Astra high–xhigh `codex` | Neon high–xhigh `agy` | Opus high–xhigh `claude` | Fable\* high–xhigh `claude` |
| **Debugging, root cause** <br><sub>`debug`</sub> | Neon high–xhigh `agy` | Opus high–xhigh `claude` | Astra med–high `codex` | Fable\* high–xhigh `claude` · Wonder high–xhigh `muse` |
| **Code review, second opinion** <br><sub>`review`</sub> | Opus high–xhigh `claude` | Astra med–high `codex` | Neon high–xhigh `agy` | Fable\* med–high `claude` · Sol high `codex` |
| **Architecture, heavy decisions, plans** <br><sub>`architecture`</sub> | Astra high–xhigh `codex` | Neon high–xhigh `agy` | Opus high–xhigh `claude` | Fable\* high–xhigh `claude` · Carbon high `agy` |
| **Refactor or migration across files** <br><sub>`refactor`</sub> | Astra med–xhigh `codex` | Sonnet high–xhigh `claude` | Neon high–xhigh `agy` | Fable\* high `claude` |
| **Writing tests** <br><sub>`tests`</sub> | Sonnet med–high `claude` | Sol med–high `codex` | Helium med–high `agy` | Opus med–high `claude` |
| **Frontend UI build** <br><sub>`frontend`</sub> | Astra med–xhigh `codex` | Opus med–high `claude` | Neon med–high `agy` | Sonnet med–high `claude` |
| **UI/UX design and polish** <br><sub>`design`</sub> | Astra med–xhigh `codex` | Fable\* high–xhigh `claude` | Opus high–xhigh `claude` | Neon high–xhigh `agy` |
| **3D in code: WebGL, three.js, games** <br><sub>`3d`</sub> | Astra high–xhigh `codex` | Fable\* xhigh `claude` | Opus high–xhigh `claude` | Carbon high `agy` · Wonder high–xhigh `muse` |
| **Images: icons, sprites, banners, UI art** <br><sub>`image`</sub> | Neon low–med `agy` | Terra low–med `codex` | Spark low–med `muse` |  |
| **Image edits: cutouts, restyles, variants** <br><sub>`image-edit`</sub> | Neon low–med `agy` | Terra low–med `codex` | Spark low–med `muse` |  |
| **3D asset files: GLB meshes, Blender** <br><sub>`asset-3d`</sub> | Spark med–high `muse` | Astra high–xhigh `codex` | Neon high–xhigh `agy` |  |
| **Visual review from screenshots** <br><sub>`visual-review`</sub> | Terra med–high `codex` | Opus med–high `claude` | Carbon med–high `agy` | Sol high `codex` |
| **Computer use, workflow simulation** <br><sub>`computer-use`</sub> | Astra med–high `codex` | Terra med–high `codex` | Neon high–xhigh `agy` | Opus med–high `claude` |
| **Shell, infra, CI** <br><sub>`devops`</sub> | Astra med–high `codex` | Sonnet med–high `claude` | Neon high–xhigh `agy` | Ember med–high `muse` |
| **Security audit** <br><sub>`security`</sub> | Astra high–xhigh `codex` | Carbon high `agy` | Grok 4.7 high–xhigh `grok` | Opus high–xhigh `claude` |
| **Data analysis, SQL, math** <br><sub>`data`</sub> | Astra high–xhigh `codex` | Fable\* high–xhigh `claude` | Neon high–xhigh `agy` | Opus high `claude` · Grok 4.7 high–xhigh `grok` |
| **Docs, READMEs** <br><sub>`docs`</sub> | Sonnet med–high `claude` | Terra med–high `codex` | Grok 4.7 med–high `grok` | Luna high `codex` |
| **Marketing copy, prose** <br><sub>`copy`</sub> | Sonnet med–high `claude` | Terra med–high `codex` | Fable\* high `claude` | Grok 4.7 med–high `grok` |
| **SEO** <br><sub>`seo`</sub> | Astra med–high `codex` | Neon med–high `agy` | Opus med–high `claude` | Grok 4.7 med–high `grok` |
| **Translation, localization** <br><sub>`translate`</sub> | Opus med–high `claude` | Neon med–high `agy` | Sonnet med `claude` | Sol med `codex` |
<!-- matrix:end -->

**How to read it.** `Astra med–xhigh` means GPT-6.3 Astra at `medium` for an easy instance of the task, `high` for a normal one, and `xhigh` for a hard one. A `*` marks an opt-in pick, skipped unless you allow it. Each row prefers a different vendor for its fallbacks, so a missing CLI never leaves a task without a pick.

The ranks come from three kinds of evidence, read in December 2026: independent benchmarks (Terminal-Bench, SWE-style suites, LiveBench, Artificial Analysis and Arena leaderboards), each vendor's own guidance on which model and effort to use for what, and what experienced users report from daily work. Sources per row are in [references/routing.md](references/routing.md). Media rows list only what a CLI makes on your plan; no CLI has a verified headless video or audio route on a plan yet, so they are [left out](references/routing.md#not-in-the-matrix). Model ids, prices, and efforts are in [references/models.md](references/models.md).

> [!NOTE]
> The matrix never picks `max` or `ultra` effort, Fable, Wonder Full, or Grok 4.7 Fast on its own. Those cost extra credits, need a higher plan, or cost double. Name them when you delegate, or add Fable to `allow` in your config to give it its ranked spots back. The shipped rows stop at `xhigh`, so allowing `max` matters only in a row of your own (`routes`).

## The Cursor idea, on your own subscriptions

Cursor's original promise was simple: the best model from every lab in one place, and something that picks the right one for each step. Delegator is probably the closest thing to that idea for terminal agents, with two differences. Each model runs inside its own vendor's agent, the harness it was tuned for. And the usage comes from subscriptions you own, which buy far more than the same money in API tokens.

### How much usage $300 buys

One plan from each of the three big vendors:

| | Claude Max · $100 | ChatGPT Pro 100 · $100 | Google AI Ultra 5x · $99.99 |
|---|---|---|---|
| **Agent** | Claude Code | Codex | Antigravity (`agy`) |
| **Usage a month, at API prices** | **≈ $4,640** of Opus 5.5 (46×) | **≈ $1,025** of GPT-6.1 Sol (10×), measured before OpenAI doubled the Pro 100 allowance | **≈ $2,580** of Gemini 4 Neon (26×) |
| **Models** | Opus 5.5, Sonnet 5.5, Haiku 5.5; Fable up to half the weekly limit | GPT-6.3 Astra, 6.2 Sol, 6.1 Terra, 6 Luna | Gemini Helium, Gemini 4 Neon, Carbon, Hydrogen; also Claude Opus and Sonnet |
| **Limits** | 5× Pro, per 5 hours and per week | no 5-hour limit; a weekly allowance | 5× AI Pro; refills every 5 hours up to a weekly cap |
| **Images in the agent** | none | `$imagegen` (gpt-image-2); image turns use limits 3–5× faster | Nano Banana 3, transparent PNGs |
| **First pick in** | 5 rows: review, tests, docs, copy, translation | 14 rows, among them implementation, long features, architecture, design, frontend, computer use, security | 4 rows: research, debugging, images, image edits |

That is **over $8,000 of API usage a month for $300**, before the plans' own API credits, and every first pick in the matrix except X and 3D asset files. Delegator works with fewer plans too, even one; the matrix routes to whatever you have.

### Why three vendors make the loop better

- **Every review is a second opinion.** Code one vendor wrote is reviewed by another, so the reviewer does not share the writer's blind spots. This release is an example: Claude wrote it, Codex Astra reviewed the code over three rounds and found 18 bugs, one of them a crash that a first-round fix had introduced, and Neon reviewed the docs over three rounds until both said "fully done".
- **Three meters, not one.** Lanes run side by side on separate quotas, and when one plan hits its window the next round goes to the next pick instead of stopping. A loop that would stall overnight on one plan keeps going.
- **The right model per step.** The build, the review, the screenshots and the icons each go to the model that is best at it, at an effort set by difficulty.

Heavy users describe the same shape: one careful session rarely runs out, while parallel agents make $100 feel small on any vendor; Pro 100 is their pick for sessions past five hours ([1](https://www.reddit.com/r/digialps/comments/1yaokdt/chatgpt_vs_claude_vs_gemini_usage_limits_straight/), [2](https://x.com/wellavelino/status/2132249617681244268), [3](https://news.ycombinator.com/item?id=50807558)). Grok Build ([X Subscription](https://docs.grok.com/x-subscription/pricing), Super at $100) and Muse Code ([every plan](https://dev.meta.ai/docs/muse-code/subscriptions) includes the 3D asset tool, from $5) route too. Grok is the only one that reads X directly (posts, threads, trends, breaking news), so it leads the `social` row and stays in research.

<sub>Usage figures: [Paweł Huryn's measurement](https://x.com/PawelHuryn/status/2123650574373605874), 19–20 Nov 2026 (ChatGPT Pro: 1 Oct), each plan's monthly allowance priced at public API list rates, assuming the whole week is usable. List-price value is not finished work. Plans and prices as of 2026-12-14 from [claude.com/pricing](https://claude.com/pricing), [OpenAI's Pro plans](https://help.openai.com/en/articles/9793128-about-chatgpt-pro-plans), [Codex pricing](https://learn.chatgpt.com/docs/pricing), [Google AI plans](https://gemini.google/subscriptions/) and [Antigravity plans](https://antigravity.google/docs/plans). They change often; check before you buy.</sub>

## It knows what you have

```console
$ python scripts/route.py detect
claude  ok    logged-in      subscription:max_20x
codex   ok    logged-in      subscription
grok    ok    logged-in      account
agy     ok    login-unknown  -  catalog: 14 ids
cursor  ok    logged-in      -
muse    ok    login-unknown  -
config: ~/.config/delegator/config.json (none; route.py init writes one)

$ python scripts/route.py pick review --difficulty hard --self anthropic
PICK  codex gpt-6.3-astra high  [review, hard, rank 2, spawn]
SAY   Spawning Astra high for <task>.
ARGS  --backend codex --model gpt-6.3-astra --effort high --tag review
NEXT  agy gemini-4-neon xhigh
NEXT  codex gpt-6.2-sol high
SKIP  claude claude-opus-5-5: same vendor as you; a review needs another vendor
SKIP  claude claude-fable-5-2: same vendor as you; a review needs another vendor
```

The scan reads only what each CLI's own login and model-list commands print, caches it for 24 hours, and never touches credentials. Only agy offers a quota query (`agy usage --json`); the others are skipped after a real limit, until its reset. Subscriptions are the default assumption, so picks that bill credits stay off unless you opt in. To switch a CLI off, opt in, or set your own order, write a config once (`~/.config/delegator/config.json`, `%APPDATA%\delegator\config.json` on Windows):

```console
$ python scripts/route.py init        # writes config.json from the scan
```

```json
{
  "clis":   { "grok": { "use": false } },
  "allow":  ["fable"],
  "routes": { "copy": ["claude opus[medium-high]", "agy neon[medium]"] }
}
```

`use: false` takes a CLI out. `allow` opts in the expensive picks: models such as Fable, or efforts such as `max` in your own rows. `routes` replaces a row with your own ranking, in the same notation the matrix uses.

## The delegation loop

One spawn is rarely the whole job. Delegator is built for sessions that delegate again and again.

```text
 parent ──brief──▶ child CLI ──report──▶ parent judges
    ▲                                         │
    └──── round 2: resume the same child ◀────┘   fixes to verify, new findings
```

- **Rounds.** A follow-up on the same work resumes the same child, with the same model and effort, and a brief that lists what was fixed and which findings were rejected and why. Review loops run until the verdict is "fully done". From round 3 only findings at or above the severity floor block, and at round 5 the parent stops and reports the trend.
- **Lanes.** Independent tasks run side by side, each on the CLI the matrix picks. Spawns of one CLI share one plan; `DELEGATOR_MAX_AGY=3` caps how many run at once.
- **Limits.** When a child hits a usage limit with a reset within 24 hours (not a billing block) and has a saved session, the run waits and resumes that session once. The CLI then cools off locally until its reset, so nothing burns quota hitting the same wall, and new work routes to the next pick.
- **Failure classes.** Every run writes `status.json`: a permission stop, a login problem, a limit, or a timeout is not a weak answer, and the parent fixes the cause instead of raising effort.
- **Ledger.** One line per run in a local `runs.jsonl`. `scripts/runs.py stats` shows failures, durations and tokens per model; `scripts/runs.py loops` shows rounds per loop; `scripts/runs.py gc` closes stale runs: the `spawn.sh` process is gone, or this machine cannot check it and the row is past its time budget. Nothing is sent anywhere.

The full protocol the parent follows is [SKILL.md](SKILL.md).

## Things you can say

- *`/delegate` find out why `tests/api` flakes on CI. Report only, no edits.*
- *`/delegate` a second opinion on `docs/plan.md`.*
- *Have Opus build the settings page in `src/ui/settings/`.*
- *Ask Codex with Astra, effort high, to review this branch. Then resume it to check my fixes.*
- *Delegate the three bugs in `followup.md` in parallel.*
- *Use Grok for the launch post copy.*
- *`/delegate` what are people on X saying about yesterday's release? Links, please.*
- *`/delegate` app icons and a transparent logo for the landing page.*
- *Work through `followup.md` overnight. Delegate whatever fits.*

Each spawn is one whole, bounded task. "Implement and then review it" is two spawns, ideally on two vendors.

## Install

```bash
npx skills add realspqrk/delegator -g
```

That is the [skills.sh](https://skills.sh) installer; `-g` installs for your user, for example to `~/.claude/skills/delegate` for Claude Code. Update later with `npx skills update -g`. Without npx:

```bash
git clone https://github.com/realspqrk/delegator.git ~/.claude/skills/delegate
```

The skill's name is `delegate`, so hosts that turn skills into slash commands, such as Claude Code, offer `/delegate`. Everywhere else, say "delegate" or "use Delegator".

**Requirements**

- At least one of `claude`, `codex`, `grok`, `agy`, `cursor-agent`, or `muse` on `PATH` and logged in. The more you have, the better the matrix can route.
- Python 3.
- Windows: Git Bash. The parent runs `scripts/spawn.sh` through it; [SKILL.md](SKILL.md) has the invocation.

`scripts/health.sh` prints one row per CLI (name, version, login, update), and `scripts/health.sh --update` runs each CLI's own updater (Muse's launcher updates itself). `scripts/health.sh --project <repo>` checks whether each CLI can take delegated work in that repo right now: login (a timeout counts as unknown, not logged out), billing, quota and cool-offs, trust for that exact folder (Grok through `grok inspect`, Muse through `--live`; Codex trust stays unknown), which rule files each CLI should read, leftover hand-off files, and the pick the route would make. It exits 1 when a CLI the route would pick is blocked, a task has no pick, or a review has no pick from another vendor, and 3 when that evidence is inconclusive. Add `--live` for one short read-only canary per usable CLI (Cursor only with `use: true` in the config and `--trust-project`, because Cursor always trusts the folder). CI runs the tests on Linux, macOS, and Windows with stub CLIs; no vendor login is used.

> [!TIP]
> GitHub Copilot CLI has its own built-in `/delegate`, which sends work to a cloud agent. In Copilot, say "use Delegator" instead.

## Ground rules

Delegator runs each stock CLI under your own login, through its documented headless mode, one bounded task per spawn. It never reads credentials, never automates a login, never drives another agent turn by turn, and never retries a limited CLI or rotates accounts. [references/terms.md](references/terms.md) quotes each vendor's terms. Cursor's acceptable use policy bans automated access in plain words, so the matrix never picks Cursor; it runs only when you name it.

> [!WARNING]
> ⚠️ **Read the terms yourself.** Each vendor decides what counts as acceptable automated use of its plan, and terms change without notice. Check the terms of every CLI you let Delegator run, before you run it unattended. Delegator is provided as is, without warranty or liability ([MIT](LICENSE)); how you use your accounts is your responsibility.

<details>
<summary>Coming from harness-subagent?</summary>

Delegator was called harness-subagent until v0.9.0. GitHub redirects the old repository URL. Every `HARNESS_SUBAGENT_*` environment variable still works as its `DELEGATOR_*` name, and the local ledger and cool-offs move to the new state folder on first use. Reinstall with the command above, then remove the old `harness-subagent` skill folder.

</details>

## License

[MIT](LICENSE). Gerhard Petermeir / [SPQRK](https://github.com/realspqrk). Issues welcome; PRs are not the default.

[mit-badge]: https://img.shields.io/github/license/realspqrk/delegator
[mit]: LICENSE
[release-badge]: https://img.shields.io/github/v/release/realspqrk/delegator
[release]: https://github.com/realspqrk/delegator/releases/latest
[skills-badge]: https://img.shields.io/badge/Agent%20Skills-compatible-111111
[agentskills]: https://agentskills.io
[claude]: https://code.claude.com/docs/en/headless
[codex]: https://github.com/openai/codex
[grok]: https://docs.x.ai
[agy]: https://antigravity.google/docs/cli
[cursor]: https://cursor.com/docs/cli/overview
[muse]: https://dev.meta.ai/docs/muse-code
