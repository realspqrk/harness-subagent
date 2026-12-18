# Vendor terms

What each vendor's own pages say about running its CLI from a script or another harness. Quotes were read on 2026-12-03 and checked verbatim against the live page. This is a reading aid, not legal advice. Terms change: open the link before you rely on a line.

## Contents

- [What this skill does and does not do](#what-this-skill-does-and-does-not-do)
- [Anthropic: Claude Code](#anthropic-claude-code)
- [OpenAI: Codex](#openai-codex)
- [xAI: Grok Build](#xai-grok-build)
- [Google: Antigravity](#google-antigravity)
- [Meta: Muse Code](#meta-muse-code)
- [Cursor CLI](#cursor-cli)

## What this skill does and does not do

It runs the stock, unmodified CLI under your own login, one bounded task per spawn, through the CLI's documented headless flags. From each CLI it reads only what that CLI prints or writes: its stdout, stderr, documented JSON events and the report file. Locally it also reads git status, its own config file and its run ledger. It never reads, copies or moves credentials or OAuth tokens. It never automates a login. It never drives a CLI turn by turn as a model backend for another agent loop. When a vendor states a reset time, it leaves that CLI alone until then. It never retries hard, rotates accounts, or tries another model on the same limited plan. Routing new work to another vendor's CLI that you have your own login for is ordinary use, not a way around a limit. The cool-off file, the run ledger and the optional concurrency cap stay on your machine and only reduce load.

What crosses from one vendor to another is the brief, the files it names, `AGENTS.md`, and skills. Chat transcripts, memories and session files stay inside the CLI that made them. The [Interoperable Context letter](https://interoperable-context.org/letter) (2026-12-07, no spec yet) also leaves chat history and memories out of what it calls portable; this skill does not claim to implement it. So this skill does not drive the warm turn protocols (`codex app-server`, `grok agent stdio`, `muse serve`, `agy server`, ACP), does not speak A2A to a CLI, and does not import or translate another CLI's transcript.

Do not share an account or its credentials: each user needs their own login. Antigravity's terms say so outright; the other sections below quote limits on taking credentials out of the CLI, on automated access, and on working around a limit.

## Anthropic: Claude Code

- [Headless docs](https://code.claude.com/docs/en/headless): "Add the `-p` (or `--print`) flag to any `claude` command to run it non-interactively." `--output-format json` and `--resume` are documented there.
- [Legal and compliance](https://code.claude.com/docs/en/legal-and-compliance): "Advertised usage limits for Pro, Max, and Ultra plans assume ordinary, individual usage of Claude Code and the Agent SDK." Also: "developers may not collect, store, or intermediate Claude.ai credentials or session tokens".
- Heavy parallel fan-out on a subscription login is the part to watch. If you run many spawns at once, consider an API key or the concurrency cap.

## OpenAI: Codex

- [Non-interactive mode](https://learn.chatgpt.com/docs/non-interactive-mode): "`codex exec` reuses saved CLI authentication by default." For ChatGPT-managed auth in CI/CD: "Do not use this workflow for public or open-source repositories."
- [Authentication](https://learn.chatgpt.com/docs/auth) recommends API keys for programmatic workflows such as CI/CD jobs.
- Locally, on your own machine and login, `codex exec` is the documented path. Do not run this skill with ChatGPT auth on a public CI runner.

## xAI: Grok Build

- [Headless scripting](https://docs.grok.com/build/cli/headless-scripting): "Use headless mode for scripts, bots, or other machine-friendly tasks."
- The [acceptable use policy](https://spacexsi.com/legal/acceptable-use-policy) bans *unauthorized* automated access and "circumventing any rate limits or restrictions". Headless use is documented, so it is authorized. Waiting for a stated reset does not circumvent a limit.

## Google: Antigravity

- [Terms](https://antigravity.google/terms), clause 6, permit "running the unmodified Antigravity harness through its supported interfaces", including "calling it as a tool or subagent from another harness" and headless CLI use.
- The same clause forbids three things:
  - using its OAuth tokens or entitlements in third-party software;
  - "repurposing the Antigravity harness to act as a raw model proxy for an external agent loop or inference backend";
  - sharing one plan across users.
- [Headless docs](https://antigravity.google/docs/cli/headless): "Headless mode uses your cached credentials."
- A violation can suspend Antigravity access. If you reach Antigravity through an organization service named in the terms' opening paragraph, such as Gemini Enterprise, your administrator's terms apply instead.

## Meta: Muse Code

- [Muse Code docs](https://dev.meta.ai/docs/muse-code): `muse exec` runs one prompt to completion for scripts and CI.
- [Meta Model API terms](https://dev.meta.ai/legal/terms-of-service), last updated 2026-12-02, §3.2: the subscription credential "may not be used to access the Services outside the coding harness or to circumvent your subscription's usage limits or billing."
- §10.1 also bans evading rate limits or quotas, and consuming resources "excessive relative to your authorized use". The plan docs say: wait for the allowance to refresh, or upgrade.

## Cursor CLI

- Cursor's CLI pages now redirect to Grok Build docs, and cursor.com/cli says "Cursor is now Grok Build". The same page says "Use Cursor CLI in scripts and automation workflows."
- Cursor's [acceptable use policy](https://cursor.com/acceptable-use-policy), last updated 2026-08-11, lists "Accessing the Service through automated or non-human means, whether through a bot, script, or otherwise". Unlike xAI's policy, it has no "unauthorized" qualifier. That conflicts with Cursor's own CLI page. Check your plan's terms before you delegate to `cursor-agent`.
