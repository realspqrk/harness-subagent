# Routing evidence

Why each row of the [decision matrix](../scripts/routing.json) ranks its picks the way it does. Read on 2026-12-18.

Three kinds of evidence, gathered in parallel by three models of three vendors and reconciled by the parent. The users lane runs on Grok, the only CLI that reads X directly:

- **Benchmarks.** Independent leaderboards, newest version. A score counts only with the effort it ran at. Scores are never averaged across boards.
- **Vendors.** Each vendor's own statement of which model and effort to use for which work.
- **Users.** What practitioners who run these CLIs daily report, from X, Reddit and Hacker News, mid-October to 18 December 2026.

Where the three disagree, a row ranks a model higher when two kinds agree. Effort ranges start at the vendor's recommended level for easy work and stop at `xhigh`: `max` and `ultra` cost far more for small gains, so the router uses them only when allowed. Fable ranks near the top of several rows and leads design, but it can bill usage credits under `claude -p`, so it keeps its rank and is skipped unless allowed. Benchmarks often report `max`; a pick that says `xhigh` is the highest default the router will use.

Confidence says how much the order would survive a new data point: **high** when all three kinds agree, **low** when one thin source decides it.

## Contents

- [Lookup, extraction, summary](#lookup)
- [Web research, current facts](#research)
- [X pulse: posts, trends, breaking news, sentiment](#social)
- [Implementation from a clear brief](#implement)
- [Large feature, long autonomous run](#feature)
- [Debugging, root cause](#debug)
- [Code review, second opinion](#review)
- [Architecture, heavy decisions, plans](#architecture)
- [Refactor or migration across files](#refactor)
- [Writing tests](#tests)
- [Frontend UI build](#frontend)
- [UI/UX design and polish](#design)
- [3D in code: WebGL, three.js, games](#3d)
- [Images: icons, sprites, banners, UI art](#image)
- [Image edits: cutouts, restyles, variants](#image-edit)
- [3D asset files: GLB meshes, Blender](#asset-3d)
- [Visual review from screenshots](#visual-review)
- [Computer use, workflow simulation](#computer-use)
- [Shell, infra, CI](#devops)
- [Security audit](#security)
- [Data analysis, SQL, math](#data)
- [Docs, READMEs](#docs)
- [Marketing copy, prose](#copy)
- [SEO](#seo)
- [Translation, localization](#translate)
- [Not in the matrix: video and audio](#not-in-the-matrix)
- [Usage signals](#usage-signals)

<a id="lookup"></a>

## Lookup, extraction, summary

`lookup` · confidence: **high**

1. `codex luna[low-medium]` — OpenAI: Luna for extraction and triage
2. `claude haiku[low-medium]` — Anthropic: Haiku for extraction; users: the read-only scout
3. `agy helium[low-medium]` — Google: Helium replaces Hydrogen for high-volume extraction; AA 25-40 at low-medium, above Hydrogen
4. `muse ember[low-medium]` — Meta: Ember for repeated lookups and extraction

- Vendors: [OpenAI model selection (Luna for extraction, triage)](https://learn.chatgpt.com/docs/model-selection)
- Vendors: [Anthropic Haiku 5.5 overview](https://platform.claude.com/docs/en/models/haiku-5-5/overview)
- Vendors: [Meta Muse Ember](https://dev.meta.ai/docs/muse-ember)
- Vendors: [Google: introducing Gemini Helium (2026-12-18)](https://blog.google/innovation-and-ai/models-and-research/gemini-models/introducing-gemini-helium/)
- Benchmarks: [Artificial Analysis: Gemini Helium by effort](https://artificialanalysis.ai/models/gemini-helium)
- Users: [Haiku as read-only scout (@shirahareads, 2026-12-13)](https://x.com/shirahareads/status/2132142841820324276)

<a id="research"></a>

## Web research, current facts

`research` · confidence: **medium**

1. `agy neon[high-xhigh]` — LiveBench Research 94.5% at xhigh; users' research model
2. `codex astra[medium-high]` — OpenAI: Astra for research decisions; users
3. `claude fable[high-xhigh]` — LiveBench Research 94.5% at xhigh *(opt-in)*
4. `claude opus[medium-high]` — Anthropic: source gathering and citation checks
5. `grok grok 4.7[medium-high]` — web search plus the only native X search; for X itself use the social row

- Benchmarks: [LiveBench 2.0 Research](https://www.benchleader.com/benchmarks/livebench_research)
- Vendors: [OpenAI model selection (research decisions)](https://learn.chatgpt.com/docs/model-selection)
- Users: [Neon for research (@sdmat123, 2026-11-30)](https://x.com/sdmat123/status/2127351390561583519)

<a id="social"></a>

## X pulse: posts, trends, breaking news, sentiment

`social` · confidence: **medium**

1. `grok grok 4.7[medium-high]` — the only CLI with native X search: posts, threads, accounts, trends; users: other models fail to open X links
2. `agy neon[medium-high]` — fallback without X access: Google Search coverage of indexed posts; LiveBench Research #1
3. `codex astra[medium-high]` — fallback without X access: web search only
4. `claude opus[medium-high]` — fallback without X access: web search only

> Only Grok reads X directly (x_keyword_search, x_semantic_search, x_user_search, x_thread_fetch; live-tested under grok -p 1.0.106 on 2026-12-18). xAI documents X search for its API, not for grok -p, and some accounts report web search only: ask the child to name the tools it called. The fallbacks see X only through web search indexes, without replies or trends.

- Vendors: [xAI: X search tool (API)](https://docs.grok.com/developers/tools/x-search)
- Vendors: [Grok Build headless scripting (documents web search, not X search)](https://docs.grok.com/build/cli/headless-scripting)
- Users: [Grok reads posts, replies and accounts on X (@yike699, 2026-12-18)](https://x.com/yike699/status/2133937355979665693)
- Users: [Claude and ChatGPT fail to open X links (@willdepue, 2026-11-28)](https://x.com/willdepue/status/2126478248272158993)
- Users: [Headless X search missing on some accounts (GitHub issue, 2026-12-11 to 16)](https://github.com/kgmkm/muse-grok-x-search/issues/1)

<a id="implement"></a>

## Implementation from a clear brief

`implement` · confidence: **medium**

1. `codex astra[medium-high]` — FrontierCode-AA 2.0 44.8% at medium; users: 6.3 medium matches 6.2 Sol high
2. `claude sonnet[medium-high]` — Anthropic: Sonnet for well-scoped coding
3. `agy neon[medium-high]` — FrontierCode-AA 2.0 43.3% at high; users
4. `codex sol[medium-high]` — OpenAI: Sol for application features

- Benchmarks: [FrontierCode-AA 2.0](https://www.benchleader.com/benchmarks/aa_frontiercode_20)
- Vendors: [Anthropic Sonnet 5.5 overview](https://platform.claude.com/docs/en/models/sonnet-5-5/overview)
- Users: [6.3 Astra as the new default (@theo, 2026-12-14)](https://x.com/theo/status/2132289660064067836)
- Users: [r/OpenAI: 6.3 medium vs 6.2 Sol high (2026-12-12)](https://www.reddit.com/r/OpenAI/comments/1yiqbua/i_will_never_use_62_sol_on_plus_again/)

<a id="feature"></a>

## Large feature, long autonomous run

`feature` · confidence: **medium**

1. `codex astra[high-xhigh]` — CursorBench 4.1 64.4% at xhigh; users
2. `agy neon[high-xhigh]` — CursorBench 4.1 65.4% at xhigh; xhigh drains quota fast
3. `claude opus[high-xhigh]` — users: stays on one project longest
4. `claude fable[high-xhigh]` — Anthropic: hardest long runs *(opt-in)*

- Benchmarks: [CursorBench 4.1](https://cursor.com/cursorbench)
- Vendors: [OpenAI GPT-6.3 Astra release](https://learn.chatgpt.com/docs/whats-new/gpt-63-astra)
- Users: [Neon long runs and quota (@quxiaoyin, 2026-12-01)](https://x.com/quxiaoyin/status/2127826059622064534)

<a id="debug"></a>

## Debugging, root cause

`debug` · confidence: **medium**

1. `agy neon[high-xhigh]` — Google: repository-wide debugging; users' diagnosis model
2. `claude opus[high-xhigh]` — SWE-bench Multimodal v2 70.2%, best repair rate
3. `codex astra[medium-high]` — OpenAI: trace a bug across services; users: the fix
4. `claude fable[high-xhigh]` — SWE-bench Multimodal v2 62.3% at high *(opt-in)*
5. `muse wonder[high-xhigh]` — Meta: debugging across large repos

- Benchmarks: [SWE-bench Multimodal v2 (Vals)](https://www.vals.ai/benchmarks/swebench-multimodal)
- Vendors: [Google: choosing a model (Neon for repository-wide debugging)](https://aistudio.google.com/docs/choosing-a-model)
- Users: [Neon for diagnosis (@yuhasbeentaken, 2026-12-01)](https://x.com/yuhasbeentaken/status/2127818317998051811)

<a id="review"></a>

## Code review, second opinion

`review` · confidence: **high** · review task: skips the parent's own vendor

1. `claude opus[high-xhigh]` — MacroscopeBench F1 78.9 at xhigh, best recall
2. `codex astra[medium-high]` — OpenAI: challenges assumptions; users: catches what others skip
3. `agy neon[high-xhigh]` — MacroscopeBench F1 80.2 at high; Google: Orchestrator reviewer
4. `claude fable[medium-high]` — users' final-diff reviewer *(opt-in)*
5. `codex sol[high]` — MacroscopeBench F1 81.7, 91.6% precision

- Benchmarks: [MacroscopeBench, December board](https://macroscope.com/benchmark)
- Vendors: [OpenAI: using GPT-6.3](https://developers.openai.com/api/docs/guides/latest-model)
- Users: [review stack Fable/Opus + Astra + Neon (@davis7, 2026-12-04)](https://x.com/davis7/status/2128779976304664928)

<a id="architecture"></a>

## Architecture, heavy decisions, plans

`architecture` · confidence: **medium** · review task: skips the parent's own vendor

1. `codex astra[high-xhigh]` — AI Decathlon architecture 91.7 at xhigh; OpenAI: complex decisions
2. `agy neon[high-xhigh]` — users' plan model; Google: Orchestrator planner
3. `claude opus[high-xhigh]` — Anthropic: architecture decisions, opusplan
4. `claude fable[high-xhigh]` — users: planning and killing bad approaches *(opt-in)*
5. `agy carbon[high]` — Google: deep architectural judgment

- Benchmarks: [AI Decathlon system architecture (Codex cohort only)](https://www.benchmarkalmanac.com/benchmarks/ai-all-round-bench/)
- Vendors: [Anthropic model config (opusplan)](https://code.claude.com/docs/en/model-config)
- Users: [Neon for plans (@rimomaguiar, 2026-12-08)](https://x.com/rimomaguiar/status/2130110781890973733)

<a id="refactor"></a>

## Refactor or migration across files

`refactor` · confidence: **high**

1. `codex astra[medium-xhigh]` — Code Migration v1.1 91.8% at max; OpenAI migration row
2. `claude sonnet[high-xhigh]` — Code Migration v1.1 86.9% at max
3. `agy neon[high-xhigh]` — Google: multi-file refactoring; users: cutting layers
4. `claude fable[high]` — Code Migration v1.1 83.3% at high *(opt-in)*

- Benchmarks: [Code Migration v1.1 (Vals)](https://www.vals.ai/benchmarks/code-migration-v1-1)
- Vendors: [OpenAI model selection (migrate an app)](https://learn.chatgpt.com/docs/model-selection)
- Users: [Neon cuts, Claude audits (@0x3b33, 2026-12-08)](https://x.com/0x3b33/status/2130267323529666733)

<a id="tests"></a>

## Writing tests

`tests` · confidence: **medium**

1. `claude sonnet[medium-high]` — SWE Atlas test writing; users: prunes low-value tests
2. `codex sol[medium-high]` — OpenAI: write and test code
3. `agy helium[medium-high]` — Google: Helium for unit tests of well-defined functions, Hydrogen's successor
4. `claude opus[medium-high]` — SWE Atlas test writing 77.8 at max; over-writes tests at high

- Benchmarks: [SWE Atlas test writing (Claude Code cohort only)](https://labs.scale.com/leaderboard/swe-atlas?tab=testwriting)
- Vendors: [Antigravity models: Helium for unit tests](https://antigravity.google/docs/models)
- Users: [r/ClaudeCode: Opus at high over-writes tests (2026-11-15)](https://www.reddit.com/r/ClaudeCode/comments/1xwmeln/psa_superpowers_skill_with_opus_ruined_my_codebase/)

<a id="frontend"></a>

## Frontend UI build

`frontend` · confidence: **medium**

1. `codex astra[medium-xhigh]` — WebDev Arena frontend 1993, #1; OpenAI: web design
2. `claude opus[medium-high]` — WebDev Arena frontend 1863; users: still best for UI
3. `agy neon[medium-high]` — users: polish pass
4. `claude sonnet[medium-high]` — WebDev Arena frontend 1812

- Benchmarks: [WebDev Arena frontend](https://arena.ai/leaderboard/code/webdev/frontend)
- Vendors: [OpenAI GPT-6.3 Astra release (web design)](https://learn.chatgpt.com/docs/whats-new/gpt-63-astra)
- Users: [Opus still better for UI (@zugzwangg_, 2026-12-01)](https://x.com/zugzwangg_/status/2127835531325415843)

<a id="design"></a>

## UI/UX design and polish

`design` · confidence: **medium**

1. `codex astra[medium-xhigh]` — Design Arena Website #1, WebDev reference design #1; OpenAI: flagship for visual design
2. `claude fable[high-xhigh]` — LiveBench Design 85.1% at xhigh; users: taste *(opt-in)*
3. `claude opus[high-xhigh]` — LiveBench Design 83.3%; Anthropic: graphics and polish
4. `agy neon[high-xhigh]` — LiveBench Design 81.5% at xhigh

- Benchmarks: [LiveBench 2.0 Design](https://www.benchleader.com/benchmarks/livebench_design)
- Benchmarks: [Design Arena, website](https://www.benchleader.com/benchmarks/designarena_website)
- Vendors: [OpenAI: using GPT-6.3 (visual design)](https://developers.openai.com/api/docs/guides/latest-model)
- Vendors: [Anthropic Opus 5.5 announcement (graphics and polish)](https://www.anthropic.com/claude-opus-5-5)
- Users: [Fable credited with taste (@sdmat123, 2026-11-30)](https://x.com/sdmat123/status/2127351390561583519)

<a id="3d"></a>

## 3D in code: WebGL, three.js, games

`3d` · confidence: **high**

1. `codex astra[high-xhigh]` — WebDev Arena 3D 2066, 152 points ahead; OpenAI 3D matrix; users
2. `claude fable[xhigh]` — WebDev Arena 3D 1914 *(opt-in)*
3. `claude opus[high-xhigh]` — WebDev Arena 3D 1893
4. `agy carbon[high]` — Google: full-stack web and 3D apps
5. `muse wonder[high-xhigh]` — Muse Code builds three.js scenes; for mesh files see asset-3d

- Benchmarks: [WebDev Arena 3D](https://arena.ai/leaderboard/code/webdev/3d)
- Vendors: [OpenAI model selection (3D and design)](https://learn.chatgpt.com/docs/model-selection)
- Users: [Astra for three.js and shaders (@chetanankola, 2026-12-13)](https://x.com/chetanankola/status/2132185175371260248)

<a id="image"></a>

## Images: icons, sprites, banners, UI art

`image` · confidence: **medium**

1. `agy neon[low-medium]` — built-in image-generator subagent on Nano Banana 3: transparent PNG, hex colours, fonts; AA text-to-image #5, above GPT Image 2; users ship game art with it
2. `codex terra[low-medium]` — built-in $imagegen skill on gpt-image-2 (AA #7), Plus and up; image turns use limits 3-5x faster
3. `muse spark[low-medium]` — built-in Muse Image 2 (Muse Code 1.5.0) on every Muse Code plan

> Subscription tools only. Grok Build documents /imagine for its TUI, not for grok -p.

- Vendors: [Nano Banana 3 in Antigravity (2026-12-08)](https://antigravity.google/blog/nano-banana-3)
- Vendors: [Antigravity subagents (image-generator)](https://antigravity.google/docs/subagents)
- Vendors: [Codex image generation ($imagegen)](https://learn.chatgpt.com/docs/image-generation)
- Vendors: [Codex pricing (image turns use limits 3-5x faster)](https://learn.chatgpt.com/docs/pricing)
- Vendors: [Muse Code subscriptions (Muse Image included)](https://dev.meta.ai/docs/muse-code/subscriptions)
- Vendors: [Muse Image 2 (2026-12-15)](https://dev.meta.ai/resources/blog/build-with-muse-image-2-and-muse-video-2)
- Benchmarks: [Artificial Analysis text-to-image](https://artificialanalysis.ai/image/leaderboard/text-to-image)
- Benchmarks: [Arena text-to-image](https://arena.ai/leaderboard/image/text-to-image)
- Users: [Antigravity game art from Nano Banana 3 (r/ZCODER, 2026-12-09)](https://www.reddit.com/r/ZCODER/comments/1ygkpo1/nano_banana_3_review_tested_in_gemini_and/)
- Users: [Codex image batches for game art (@ArioGamesStudio, 2026-12-14)](https://x.com/ArioGamesStudio/status/2132383380092440882)

<a id="image-edit"></a>

## Image edits: cutouts, restyles, variants

`image-edit` · confidence: **medium**

1. `agy neon[low-medium]` — Nano Banana 3 edits from a brief, cutouts onto transparent PNG; AA editing #5, Arena #4
2. `codex terra[low-medium]` — $imagegen with the source attached (codex exec -i); gpt-image-2
3. `muse spark[low-medium]` — Muse Image 2 scoped edits that leave the rest intact (Muse Code 1.5.0)

- Vendors: [Nano Banana 3 in Antigravity (edits, cutouts)](https://antigravity.google/blog/nano-banana-3)
- Vendors: [Codex image generation (attach with -i)](https://learn.chatgpt.com/docs/image-generation)
- Vendors: [Muse Code changelog (image editing)](https://dev.meta.ai/docs/muse-code/changelog)
- Benchmarks: [Artificial Analysis image editing](https://artificialanalysis.ai/image/leaderboard/editing)
- Benchmarks: [Arena single-image edit](https://arena.ai/leaderboard/image/image-edit/single-image)

<a id="asset-3d"></a>

## 3D asset files: GLB meshes, Blender

`asset-3d` · confidence: **medium**

1. `muse spark[medium-high]` — the only CLI with a built-in 3D asset tool: textured GLB, FBX or USDZ into generated_models/, every Muse Code plan
2. `codex astra[high-xhigh]` — users build editable Blender scenes from Codex; needs Blender installed; expect unfinished parts
3. `agy neon[high-xhigh]` — users model in Blender by render-and-fix and from one photo; needs Blender installed

> No benchmark tests whether the file is usable. Scenes in code are the 3d row.

- Vendors: [Muse Code: create 3D assets](https://dev.meta.ai/docs/muse-code/asset-generation)
- Users: [Astra in Blender, and where it falls short (Simon Willison, 2026-12-13)](https://simonwillison.net/2026/Dec/13/astra-is-a-beast/)
- Users: [Neon with Blender MCP (r/BlenderArt, 2026-11-21)](https://www.reddit.com/r/BlenderArt/comments/1y19ile/gemini_4_neon_blender_mcp_nailed_this_stylized/)
- Users: [Neon 3D benchmarks (r/GeminiAI, 2026-11-20)](https://www.reddit.com/r/GeminiAI/comments/1y18c7t/gemini_4_neon_nailed_all_my_3d_benchmarks_tiny/)

<a id="visual-review"></a>

## Visual review from screenshots

`visual-review` · confidence: **low** · review task: skips the parent's own vendor

1. `codex terra[medium-high]` — OpenAI: Terra for screenshot review
2. `claude opus[medium-high]` — Anthropic: vision-heavy work; ScreenProof: high recall, many false alarms
3. `agy carbon[medium-high]` — Google: visual verification of web and 3D apps
4. `codex sol[high]` — OpenAI: Sol for the highest-quality visual checks

- Benchmarks: [ScreenProof v1 (all judges over the false-alarm limit)](https://arxiv.org/html/2611.10234v1)
- Vendors: [OpenAI models (Terra for screenshots)](https://learn.chatgpt.com/docs/models)

<a id="computer-use"></a>

## Computer use, workflow simulation

`computer-use` · confidence: **medium**

1. `codex astra[medium-high]` — LiveBench Browser 96.6% at max; users' best computer use
2. `codex terra[medium-high]` — OpenAI computer-use row; LiveBench Browser 93.1%
3. `agy neon[high-xhigh]` — LiveBench Browser 95.6% at xhigh; fewer permission stalls
4. `claude opus[medium-high]` — Anthropic: computer use; stops for permission more

- Benchmarks: [LiveBench 2.0 Browser](https://www.benchleader.com/benchmarks/livebench_browser)
- Vendors: [OpenAI model selection (computer use)](https://learn.chatgpt.com/docs/model-selection)
- Users: [Astra for computer use (@theo, 2026-12-14)](https://x.com/theo/status/2132327693681324344)

<a id="devops"></a>

## Shell, infra, CI

`devops` · confidence: **medium**

1. `codex astra[medium-high]` — Terminal-Bench 4.1 68.7% at high
2. `claude sonnet[medium-high]` — Terminal-Bench 4.0 70.6%; half the shell runs
3. `agy neon[high-xhigh]` — Terminal-Bench 4.1 63.6% at xhigh
4. `muse ember[medium-high]` — Meta: terminal commands and automation

- Benchmarks: [Terminal-Bench 4.1 (Vals)](https://www.vals.ai/benchmarks/terminal-bench-4-1)
- Vendors: [Anthropic Sonnet 5.5 announcement (Terminal-Bench 4.0)](https://www.anthropic.com/claude-sonnet-5-5)
- Users: [r/ClaudeAI: eight DevOps tasks, Haiku ties at 1/66 the cost (2026-12-10)](https://www.reddit.com/r/ClaudeAI/comments/1yhd0r5/i_gave_fable_52_opus_55_sonnet_55_and_haiku_55/)

<a id="security"></a>

## Security audit

`security` · confidence: **medium** · review task: skips the parent's own vendor

1. `codex astra[high-xhigh]` — users: won long vulnerability hunts; Sol 64.2% CWE-Bench-AA
2. `agy carbon[high]` — Google: Carbon for security audits
3. `grok grok 4.7[high-xhigh]` — CWE-Bench-AA 68.3% at xhigh, #1 on that board
4. `claude opus[high-xhigh]` — users: the audit pass after Neon

- Benchmarks: [CWE-Bench-AA](https://www.benchleader.com/benchmarks/aa_cwe_bench)
- Vendors: [Google: Carbon for security audits](https://aistudio.google.com/docs/whats-new-gemini-4-carbon)
- Users: [r/ClaudeCode: Astra won long vulnerability hunts (2026-11-05)](https://www.reddit.com/r/ClaudeCode/comments/1xowfxu/if_you_had_unlimited_tokens_which_model_would_you/)

<a id="data"></a>

## Data analysis, SQL, math

`data` · confidence: **medium**

1. `codex astra[high-xhigh]` — Argo-Bench 66.8 at xhigh; OpenAI: data analysis #1
2. `claude fable[high-xhigh]` — Argo-Bench 70.0 at xhigh *(opt-in)*
3. `agy neon[high-xhigh]` — Argo-Bench 64.4 at high
4. `claude opus[high]` — users: finance analysis with Astra
5. `grok grok 4.7[high-xhigh]` — xAI: data science and finance

- Benchmarks: [Argo-Bench v1.4.3](https://argo-bench.com/)
- Vendors: [OpenAI GPT-6.3 Astra release (financial modeling)](https://learn.chatgpt.com/docs/whats-new/gpt-63-astra)

<a id="docs"></a>

## Docs, READMEs

`docs` · confidence: **low**

1. `claude sonnet[medium-high]` — AI Writing Benchmark explanation 97.1; Anthropic: writes clearly
2. `codex terra[medium-high]` — AI Writing Benchmark 92.0; OpenAI: clear writing
3. `grok grok 4.7[medium-high]` — AI Writing Benchmark explanation 90.7
4. `codex luna[high]` — AI Writing Benchmark explanation 95.3, cheapest

- Benchmarks: [AI Writing Benchmark, English explanation](https://aiwritingbenchmark.com/leaderboard/?category=explanation_popularization)
- Vendors: [Anthropic Sonnet 5.5 announcement (writes more clearly)](https://www.anthropic.com/claude-sonnet-5-5)

<a id="copy"></a>

## Marketing copy, prose

`copy` · confidence: **medium**

1. `claude sonnet[medium-high]` — AI Writing Benchmark sales 98.0
2. `codex terra[medium-high]` — AI Writing Benchmark sales 97.6; OpenAI: natural writing
3. `claude fable[high]` — AI Writing Benchmark sales 96.9; Arena creative #1 *(opt-in)*
4. `grok grok 4.7[medium-high]` — AI Writing Benchmark sales 95.6

- Benchmarks: [AI Writing Benchmark, English marketing and sales](https://aiwritingbenchmark.com/leaderboard/?category=marketing_sales)
- Benchmarks: [Arena creative writing](https://arena.ai/leaderboard/chat/text/creative-writing)
- Vendors: [OpenAI GPT-6.1 Terra (clear, natural writing)](https://developers.openai.com/api/docs/models/gpt-6.1-terra)

<a id="seo"></a>

## SEO

`seo` · confidence: **low**

1. `codex astra[medium-high]` — users: multi-site keyword work
2. `agy neon[medium-high]` — research strength plus web search
3. `claude opus[medium-high]` — users: SEO seat next to Astra
4. `grok grok 4.7[medium-high]` — native web and X search

- Users: [Astra for multi-site keyword work (@kagayakimann, 2026-12-14)](https://x.com/kagayakimann/status/2132299937660760530)
- Users: [Astra and Opus in an SEO agent team (@KranoAi, 2026-12-14)](https://x.com/KranoAi/status/2132377447614267874)

<a id="translate"></a>

## Translation, localization

`translate` · confidence: **low**

1. `claude opus[medium-high]` — OpenMark Translation 99% at high
2. `agy neon[medium-high]` — Gemini family leads OpenMark (Argon high 100%; Argon now routes to Carbon)
3. `claude sonnet[medium]` — multilingual, cheaper than Opus
4. `codex sol[medium]` — multilingual fallback

- Benchmarks: [OpenMark Translation, 8 tests (nearly saturated)](https://openmark.ai/best-ai-for-translation)

<a id="not-in-the-matrix"></a>

## Not in the matrix: video and audio

The matrix routes only to what a subscription CLI does on its own, headless. On 2026-12-18 none of them generates video or audio that way:

- **Video.** Grok Build lists `/imagine-video` as a TUI command; its headless docs do not cover it. OpenAI shut down Sora and its API in 2026 ([deprecations](https://developers.openai.com/api/docs/deprecations)). Antigravity and Claude Code have no video tool. Muse Code 1.5.0 added Muse Video 2 on 2026-12-16; whether `muse exec` uses it headless on a plan is not yet tested. Users make clips by writing code that renders them (Remotion, a game engine, ffmpeg): route that as `frontend` or `3d`.
- **Audio.** No CLI writes speech, music or sound effects with a built-in tool. Users call paid APIs (ElevenLabs, fal) or local synthesizers from code.

Paid media APIs rank well on the boards (GPT Image 2.6 on fal, MAI-Image-2.7, Wan 3.0, Qwen TTS, Hi3D), but they need their own key and bill per call. That is a different trade from a subscription, so the router leaves them out.

## Usage signals

Which CLI documents a way to read remaining quota without starting a model turn (checked 2026-12-18):

| CLI | Documented signal | Router use |
|---|---|---|
| agy | `agy usage --json` (1.5.22+), per model group, 5-hour and weekly windows ([docs](https://antigravity.google/docs/cli/commands/usage/)) | skips agy when a window is under `near_limit` (10%) |
| claude | status line `rate_limits` and stream-json `rate_limit_event`, interactive or SDK only ([docs](https://code.claude.com/docs/en/statusline)) | cool-off after a real limit |
| codex | `account/rateLimits/read` in `codex app-server` only; nothing in `codex exec --json` ([docs](https://learn.chatgpt.com/docs/app-server)) | cool-off after a real limit; app-server is out of scope |
| muse | `muse usage` (1.4.13+, no model turn); `--json` exists but its fields are undocumented ([docs](https://dev.meta.ai/docs/muse-code/subscriptions)) | cool-off after a real limit |
| grok | none documented | cool-off after a real limit |

Plan detection reads the login command each CLI already has: `claude auth status` (JSON, `subscriptionType`), `codex login status` (ChatGPT or API key), `grok models` (grok.com login).
