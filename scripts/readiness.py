#!/usr/bin/env python3
"""Can each CLI work as a delegation target in this project, right now?

  health.sh --project DIR [--live] [--trust-project] [--task ID]... [--self VENDOR] [--json]

Static checks (the default) run no model turn, write nothing to the project and save no
trust, login or scan cache: binary, version, login, agy catalog and quota, cool-offs,
config, active runs, trust, rule files, repo state, and the pick route.py would make.
--live adds one small read-only canary per usable CLI, through spawn.sh itself (one model
turn: no limit wait). It deletes only the hand-off files its own canaries recorded.

The picks checked are the ones route.py would make now and, while its 24 h scan cache is
fresh, the ones it makes from that cache (what actually runs until detect --refresh).
Exit 0: every such pick is ready (static: nothing blocks it). 1: one is blocked or absent,
a task has no pick, or a review has no independent pick. 2: bad arguments. 3: the evidence
for one is inconclusive, including a --live pick that no canary could test.
"""

import json
import os
import re
import shutil
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import registry as reg  # noqa: E402
import route  # noqa: E402
import runs  # noqa: E402

T_VERSION, T_LOGIN, T_INSPECT, T_GIT, T_USAGE = 20, 30, 20, 20, 30  # seconds per probe
CANARY_TIMEOUT = 180   # spawn.sh --timeout for one canary
CANARY_GRACE = 120     # on top, for spawn.sh's own start and finish
CANARY_SLOT_WAIT = 60  # a canary queued behind a DELEGATOR_MAX_<CLI> cap gives up (75) well inside the deadline
DEFAULT_TASKS = ("implement", "review", "research", "social")
HANDOFF = (".delegate-brief-*", ".delegate-report-*", ".harness-subagent-*")
RULE_NAMES = ("AGENTS.md", "CLAUDE.md", "CLAUDE.local.md", ".claude/CLAUDE.md")
RANK = {"ok": 0, "info": 1, "warn": 2, "inconclusive": 3, "block": 4}
LOGIN_FIX = {
    "claude": "log in yourself: claude auth login",
    "codex": "log in yourself: codex login",
    "grok": "log in yourself: grok login",
    "agy": "start agy once yourself and sign in",
    "cursor": "log in yourself: cursor-agent login",
    "muse": "start muse once yourself and sign in",
}
LOGGED_OUT = re.compile(route.LOGGED_OUT.pattern + r"|logged out|not authenticated|no active session", re.I)
# Rules a headless child cannot satisfy: it cannot ask.
ASK_RULE = re.compile(
    r"(?i)\b(?:ask|check with (?:me|the user)|confirm with (?:me|the user))\b[^.\n]{0,40}?\b(?:before|first)\b"
    r"|\b(?:needs?|requires?|get)\s+(?:an?\s+)?(?:explicit\s+)?(?:ok|okay|approval|confirmation)\b")
CATALOG_REFUSAL = re.compile(
    r"(?i)not recognized as a known model|does not exist or you lack access|unknown model"
    r"|model\b[^\n]{0,60}\bnot (?:found|available|supported)")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


# --- small helpers ---

def finding(check, severity, reason, remedy="", cli=None):
    return {"check": check, "cli": cli, "severity": severity, "reason": reason, "remedy": remedy}


def worst(findings):
    return max((f["severity"] for f in findings), key=RANK.__getitem__, default="ok")


def clean(text, limit=120):
    """One line for output: no e-mail addresses, bounded length."""
    line = " ".join(EMAIL.sub("<email>", text or "").split())
    return line if len(line) <= limit else line[:limit - 3] + "..."


def same_path(a, b):
    if not a or not b:
        return False
    norm = lambda p: os.path.normcase(os.path.normpath(os.path.abspath(str(p).rstrip("/\\") or "/")))  # noqa: E731
    return norm(a) == norm(b)


def rel(path, base):
    try:
        return Path(os.path.relpath(path, base)).as_posix()
    except ValueError:  # another drive on Windows
        return Path(path).name


def first_json(text):
    try:
        return json.loads(text[text.index("{"):text.rindex("}") + 1])
    except ValueError:
        return None


# One bounded runner for every probe (registry.py): output to temp files, the tree killed at the deadline.
run_bounded = reg.run_bounded


# --- the project ---

def git_root(project):
    r = run_bounded(["git", "-C", str(project), "rev-parse", "--show-toplevel"], T_GIT)
    if r["status"] == "ok" and r["code"] == 0 and r["out"].strip():
        return Path(r["out"].strip().splitlines()[0]).resolve()
    return None


def first_line(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh.read(65536).splitlines():
                if line.strip():
                    return line.strip()
    except OSError:
        pass
    return ""


def repo_facts(project):
    """Rule files from the project up to its git root, hand-off files, git state, active runs."""
    root = git_root(project)
    chain, d = [], project
    while True:
        chain.append(d)
        if root is None or same_path(d, root) or d.parent == d:
            break
        d = d.parent
    rules = []
    for folder in chain:
        for name in RULE_NAMES:
            path = folder / name
            if path.is_file():
                try:
                    text = path.read_text(encoding="utf-8", errors="replace")[:200000]
                except OSError:
                    text = ""
                rules.append({"name": Path(name).name, "rel": rel(path, project), "first": first_line(path), "text": text})
    handoff = sorted({p.name for pattern in HANDOFF for p in project.glob(pattern) if p.is_file()})
    status = runs.git_status(project) if root else None
    return {"root": root, "rules": rules, "handoff": handoff,
            "dirty": None if status is None else len([ln for ln in status.splitlines() if ln.strip()]),
            "codex_dir": (project / ".codex").is_dir(), "open_runs": open_runs(project)}


def open_runs(project):
    """Spawns on this project with a start and no end in the local ledger (runs.py active)."""
    pending = runs.pending_starts(runs.load_ledger(0))
    return [row for row in pending.values() if same_path(row.get("project"), project)]


def repo_findings(facts, project):
    out = []
    if facts["root"] is None:
        out.append(finding("git", "warn", "not a git repo: --read-only and the file:line citation checks see nothing",
                           "run reviews here knowing spawn.sh cannot tell what a child changed"))
    else:
        out.append(finding("git", "ok", "git repo at %s" % rel(facts["root"], project)))
        if facts["dirty"]:
            out.append(finding("git-status", "info", "%d uncommitted change(s)" % facts["dirty"],
                               "name the uncommitted files a child should see in the brief; --read-only compares against this state"))
    if facts["handoff"]:
        live = [r for r in facts["open_runs"] if time.time() - r["_epoch"] < 6 * 3600]
        if live:
            out.append(finding("handoff", "info", "hand-off files present while %d spawn(s) run here: %s"
                               % (len(live), ", ".join(facts["handoff"][:5])), "leave them; the running spawn deletes its own"))
        else:
            out.append(finding("handoff", "warn", "stale hand-off file(s) from a spawn that did not clean up: %s"
                               % ", ".join(facts["handoff"][:5]), "delete them; no spawn is running on this project"))
    for row in facts["open_runs"]:
        age_h = (time.time() - row["_epoch"]) / 3600
        if age_h > 6:
            out.append(finding("active-run", "info", "%s run from %s has no end in the ledger (%.0f h): probably killed"
                               % (row.get("backend"), row.get("started"), age_h)))
        else:
            out.append(finding("active-run", "warn", "%s %s is running on this project now (tag %s)"
                               % (row.get("backend"), row.get("model"), row.get("tag") or "-"),
                               "writers share one working tree: run one at a time, or give each its own git worktree"))
    if not facts["rules"]:
        out.append(finding("rules", "info", "no AGENTS.md or CLAUDE.md between the project and its git root"))
    else:
        out.append(finding("rules", "ok", "rule files: %s" % ", ".join(r["rel"] for r in facts["rules"])))
    hits = []
    for r in facts["rules"]:
        for n, line in enumerate(r["text"].splitlines(), 1):
            if ASK_RULE.search(line):
                hits.append("%s:%d %s" % (r["rel"], n, clean(line, 80)))
    if hits:
        out.append(finding("ask-rules", "warn", "rules a headless child cannot satisfy (it cannot ask): %s%s"
                           % ("; ".join(hits[:3]), " (+%d more)" % (len(hits) - 3) if len(hits) > 3 else ""),
                           "name the installs, downloads or network steps the child may take in the brief, or do them before you spawn"))
    return out


def shadowed_agents(facts):
    """Claude Code reads AGENTS.md only when no CLAUDE.md sits in or above the folder."""
    agents = [r for r in facts["rules"] if r["name"] == "AGENTS.md"]
    claude = [r for r in facts["rules"] if r["name"] == "CLAUDE.md"]
    imported = any(re.search(r"@(?:\.{1,2}/)*AGENTS\.md", r["text"]) for r in claude)
    return (agents, claude) if agents and claude and not imported else None


# --- one CLI ---

def bash_sees(name):
    """On Windows, whether Git Bash (which runs spawn.sh) resolves the name: it cannot run a bare
    NAME.cmd that Python's which() finds. None when there is no bash to ask, or off Windows."""
    bash = bash_path() if os.name == "nt" else None
    if not bash:
        return None
    result = run_bounded([bash, "-c", 'command -v -- "$1"', "_", name], 15)
    if result["status"] != "ok":
        return None
    return result["code"] == 0 and bool(result["out"].strip())


def resolve_binary(cli, spec):
    """(path, note) for the executable spawn.sh runs. Windows ships muse only as muse.cmd; spawn.sh
    calls the PowerShell launcher beside it, because cmd.exe splits arguments on & and ^."""
    path = shutil.which(spec["bin"])
    if not path or not path.lower().endswith((".cmd", ".bat")):
        return path, ""
    seen = bash_sees(spec["bin"])
    if seen is not False:
        return path, ""
    if cli == "muse" and bash_sees("muse.cmd"):
        return path, "launcher" if (Path(path).parent / ".muse-launcher.ps1").is_file() else "no launcher"
    return path, "not in Git Bash"


def read_login(spec, result):
    """(state, why). state: logged-in, logged-out or inconclusive. A timeout or output that
    names no login state is inconclusive, never logged out."""
    if result["status"] == "timeout":
        return "inconclusive", "login check timed out"
    if result["status"] == "error":
        return "inconclusive", "login check did not start: %s" % clean(result["err"], 80)
    text = result["out"] + "\n" + result["err"]
    data = first_json(text)
    if isinstance(data, dict) and isinstance(data.get("loggedIn"), bool):
        return ("logged-in" if data["loggedIn"] else "logged-out"), "loggedIn: %s" % str(data["loggedIn"]).lower()
    expect = (spec.get("auth_expect") or "").casefold()
    low = text.casefold()
    hit = LOGGED_OUT.search(text)
    if hit or (expect and ("not " + expect) in low):
        line = next((ln for ln in text.splitlines() if LOGGED_OUT.search(ln) or ("not " + expect) in ln.casefold()), "")
        return "logged-out", clean(line, 80)
    if result["code"] == 0 and (not expect or expect in low):
        return "logged-in", ""
    return "inconclusive", "exit %s and no login state in the output: %s" % (result["code"], clean(text, 60) or "(empty)")


def check_login(binary, spec):
    state, why, text = "inconclusive", "", ""
    for _ in range(2):  # grok reports logged out once while it refreshes an expired token
        result = run_bounded([binary, *spec["auth"]], T_LOGIN)
        state, why = read_login(spec, result)
        text = result["out"] + "\n" + result["err"]
        if state != "logged-out":
            break
    return state, why, text


def muse_usage(binary):
    """muse has no login command. `muse usage --json` (fields undocumented) names a billing block
    as reason no_allowance: the 402 that read as a quality failure for a month."""
    result = run_bounded([binary, "usage", "--json"], T_USAGE)
    if result["status"] != "ok":
        return "inconclusive", "muse usage --json %s" % ("timed out" if result["status"] == "timeout" else "did not start")
    text = result["out"] + "\n" + result["err"]
    data = first_json(result["out"])
    if isinstance(data, dict):
        if data.get("reason") == "no_allowance":
            return "no-allowance", "muse usage --json: reason no_allowance%s" % (
                " (%s)" % clean(str(data["hint"]), 80) if data.get("hint") else "")
        if data.get("allowance") is not None:
            return "logged-in", ""
    if LOGGED_OUT.search(text):
        return "logged-out", clean(next((ln for ln in text.splitlines() if LOGGED_OUT.search(ln)), ""), 80)
    return "unchecked", "muse has no login command; --live proves it"


def grok_trust(binary, project):
    """grok inspect --json, run in the project: projectTrusted and the instructions it loads."""
    result = run_bounded([binary, "inspect", "--json"], T_INSPECT, cwd=str(project))
    data = first_json(result["out"]) if result["status"] == "ok" and result["code"] == 0 else None
    if not isinstance(data, dict):
        return "unknown", "grok inspect --json failed or printed no JSON", []
    if data.get("cwd") and not same_path(data["cwd"], project):
        return "unknown", "grok inspected another folder", []
    trusted = data.get("projectTrusted")
    loaded = [rel(i["path"], project) for i in data.get("projectInstructions") or []
              if isinstance(i, dict) and i.get("path") and i.get("scope") != "global"]
    state = "trusted" if trusted is True else "untrusted" if trusted is False else "unknown"
    return state, "projectTrusted: %s" % json.dumps(trusted), loaded


def agy_models_needed(routing, config):
    data, tasks = routing
    need = {}
    rows = [(t["id"], t["parsed"]) for t in tasks.values()]
    for task_id, override in (config.get("routes") or {}).items():
        rows.append((task_id, [route.parse_pick(p) for p in override]))
    for task_id, picks in rows:
        for p in picks:
            if p["cli"] == "agy":
                need.setdefault(p["model"], set()).add(task_id)
    if "agy" in data.get("cli_defaults_parsed", {}):
        need.setdefault(data["cli_defaults_parsed"]["agy"]["model"], set()).add("default")
    return need


def probe_cli(cli, spec, project, config, routing):
    """Static checks for one CLI: {row, findings, scan}. No model turn, nothing saved."""
    row = {"cli": cli, "binary": "-", "version": "-", "login": "-", "quota": "-", "trust": "-", "rules": "-",
           "live": "-", "plan": None, "catalog": None, "route_state": "ok"}
    found = []
    add = lambda check, sev, reason, remedy="": found.append(finding(check, sev, reason, remedy, cli))  # noqa: E731
    path, note = resolve_binary(cli, spec)
    if (config.get("clis") or {}).get(cli, {}).get("use") is False:
        row.update(binary=Path(path).name if path else "missing", route_state="ok")
        add("config", "info", "switched off in config.json (use: false)", "set use: true to route to it")
        return {"row": row, "findings": found, "off": True}
    if not path:
        row.update(binary="missing", route_state="missing")
        add("binary", "info", "%s is not on PATH" % spec["bin"], "optional: install it to route to it")
        return {"row": row, "findings": found, "absent": True}
    row["binary"] = Path(path).name + (" (%s)" % note if note else "")
    if note == "no launcher":
        add("binary", "warn", "muse.cmd without .muse-launcher.ps1: cmd.exe splits prompts on & and ^",
            "reinstall Muse Code so its launcher is present")
    if note == "not in Git Bash":
        row["route_state"] = "broken"
        add("binary", "block", "Python finds %s, but Git Bash, which runs spawn.sh, cannot resolve `%s`"
            % (Path(path).name, spec["bin"]), "reinstall it so an extensionless shim or .exe is on PATH")
        return {"row": row, "findings": found}
    if spec.get("version"):
        result = run_bounded([path, *spec["version"]], T_VERSION)
        if result["status"] == "timeout":
            row.update(version="timeout")
            add("version", "inconclusive", "%s %s timed out" % (spec["bin"], " ".join(spec["version"])), "run it by hand")
        elif result["status"] == "error" or result["code"] != 0:
            row.update(version="broken", route_state="broken")
            add("version", "block", "on PATH but `%s %s` fails (exit %s)" % (spec["bin"], " ".join(spec["version"]), result["code"]),
                "reinstall it; from WSL, a Windows npm shim on PATH cannot start")
            return {"row": row, "findings": found}
        else:
            text = (result["out"] or result["err"]).strip()
            row["version"] = clean(text.splitlines()[0] if text else "ok", 40)
            add("version", "ok", row["version"])
    # Login, three ways: a login command, agy's catalog, muse's usage query.
    if spec.get("auth"):
        state, why, text = check_login(path, spec)
        row["login"] = state
        if state == "logged-in":
            row["plan"] = route.plan_of(cli, text)
            add("login", "ok", "logged in" + (" (%s)" % row["plan"] if row["plan"] else ""))
        elif state == "logged-out":
            row["route_state"] = "not-logged-in"
            add("login", "block", "logged out: %s" % why, LOGIN_FIX[cli])
        else:
            add("login", "inconclusive", why, "rerun; if it repeats, run `%s %s` by hand" % (spec["bin"], " ".join(spec["auth"])))
    elif cli == "agy":
        catalog = route.agy_catalog()
        if catalog == "not-logged-in":
            row.update(login="logged-out", route_state="not-logged-in")
            add("login", "block", "agy models says it is not logged in", LOGIN_FIX[cli])
        elif catalog is None:
            row["login"] = "inconclusive"
            add("catalog", "inconclusive", "agy models gave no catalog (timeout, error, or a plan flap)",
                "rerun in a few minutes; `agy models` by hand shows what it can run")
        else:
            row.update(login="logged-in", catalog=catalog)
            add("catalog", "ok", "agy catalog: %d ids" % len(catalog))
            for model, tasks in sorted(agy_models_needed(routing, config).items()):
                if route.catalog_efforts("agy", model, catalog) == set():
                    add("catalog", "warn", "agy catalog lacks %s (used by %s): route.py skips those picks"
                        % (model, ", ".join(sorted(tasks)[:4])), "check the plan; Google moves models between plans")
    elif cli == "muse":
        state, why = muse_usage(path)
        row["login"] = {"no-allowance": "no allowance"}.get(state, state)
        if state == "no-allowance":
            add("billing", "block", why + ": a billing or plan block, every Muse run fails with 402",
                "fix billing at https://dev.meta.ai/billing (or the plan), then rerun health")
        elif state == "logged-out":
            row["route_state"] = "not-logged-in"
            add("login", "block", "logged out: %s" % why, LOGIN_FIX[cli])
        elif state == "inconclusive":
            add("login", "inconclusive", why, "rerun; `muse usage` by hand")
        elif state == "logged-in":
            add("login", "ok", "muse usage reports an allowance")
        else:
            add("login", "info", why)
    # Quota and cool-off.
    quota_bits = []
    if cli == "agy" and row["route_state"] == "ok":
        buckets = route.quota("agy")
        row["buckets"] = buckets
        if buckets is None:
            add("quota", "info", "agy usage --json gave no quota")
        else:
            threshold = float(config.get("near_limit", 0.10))
            for group in sorted({b["group"] for b in buckets}):
                live = [b for b in buckets if b["group"] == group and not route.reset_passed(b["reset"])]
                low = min(live, key=lambda b: b["remaining"], default=None)
                if low is None:
                    continue
                short = group.split()[0]
                quota_bits.append("%s %d%%" % (short, round(low["remaining"] * 100)))
                when = clock(low["reset"])
                if low["remaining"] < threshold:
                    # route.py skips only the picks that draw on this group (route.near_limit): a Gemini
                    # block leaves agy's Claude and GPT models routable, so it does not block the CLI.
                    # A routed pick is gated in the routing view, which only ever holds usable picks.
                    add("quota", "warn",
                        "agy %s quota %d%% left (%s window), resets %s: route.py skips the models in this group"
                        % (group, round(low["remaining"] * 100), low["window"], when),
                        "agy %s quota %d%% left, resets %s" % (short, round(low["remaining"] * 100), when))
                elif low["remaining"] < max(0.25, 2 * threshold):
                    add("quota", "warn", "agy %s quota %d%% left (%s window, resets %s): enough for a few runs, not a fan-out"
                        % (group, round(low["remaining"] * 100), low["window"], when),
                        "keep fan-outs off agy until %s" % when)
    cool = route.cli_cooloff(cli)
    if cool:
        when = clock(cool.get("reset_at", ""))
        quota_bits.append("cool-off to %s" % when)
        add("cool-off", "block", "cooling off until %s after a usage limit on %s" % (when, cool.get("model", "?")),
            "route.py skips it until then; delete the cool-off file only if the plan changed")
    row["quota"] = ", ".join(quota_bits) or "-"
    # Trust for this exact folder.
    if cli == "grok":
        state, why, loaded = grok_trust(path, project)
        row["trust"], row["grok_loaded"] = state, loaded
        add("trust", "ok" if state == "trusted" else "info", why)
    elif cli in ("codex", "muse"):
        row["trust"] = "unknown (static)"
    elif cli == "cursor":
        row["trust"] = "always (--trust)"
    elif cli == "claude":
        row["trust"] = "n/a"
    return {"row": row, "findings": found}


def clock(stamp):
    """18:40 today, else 12-21 07:57, local time; the input as-is when unparsable."""
    try:
        when = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return str(stamp) or "?"
    if when.tzinfo is not None:
        when = when.astimezone().replace(tzinfo=None)
    return when.strftime("%H:%M" if when.date() == datetime.now().date() else "%m-%d %H:%M")


def rules_findings(cli, row, facts):
    """What each CLI will read of the project's rule files, from the static facts."""
    out = []
    agents = [r for r in facts["rules"] if r["name"] == "AGENTS.md"]
    names = sorted({r["name"] for r in facts["rules"]})
    add = lambda sev, reason, remedy="": out.append(finding("rules", sev, reason, remedy, cli))  # noqa: E731
    if cli == "claude":
        shadow = shadowed_agents(facts)
        if shadow:
            row["rules"] = "AGENTS.md not read"
            add("warn", "Claude Code will not read %s: %s sits in or above the folder"
                % (shadow[0][0]["rel"], shadow[1][0]["rel"]),
                "name AGENTS.md in the brief, or add @AGENTS.md to the CLAUDE.md")
        else:
            row["rules"] = ", ".join(names) or "-"
    elif cli == "grok":
        if row.get("trust") in ("untrusted", "unknown") and facts["rules"]:
            sure = row["trust"] == "untrusted"
            row["rules"] = "skipped (untrusted)" if sure else "unknown"
            add("warn", "grok %s %s here: %s" % ("skips" if sure else "may skip", ", ".join(r["rel"] for r in facts["rules"]),
                "this exact folder is not trusted" if sure else "grok inspect could not confirm trust"),
                "trust: pass --trust-project (saved for grok), or name the rule files in the brief")
        else:
            row["rules"] = ", ".join(row.get("grok_loaded") or []) or ("-" if not facts["rules"] else "unknown")
    elif cli == "muse":
        if agents:
            row["rules"] = "AGENTS.md only if trusted"
            add("warn", "muse skips %s unless the run is trusted (per run)" % agents[0]["rel"],
                "trust: pass --trust-project, or name AGENTS.md in the brief")
        else:
            row["rules"] = "-"
    elif cli == "codex":
        row["rules"] = "AGENTS.md" if agents else "-"
        if facts["codex_dir"]:
            add("warn", "codex skips the project's .codex/ config and MCP servers until the folder is trusted",
                "trust: pass --trust-project (saved for codex)")
    elif cli in ("agy", "cursor"):
        row["rules"] = ", ".join(names) or "-"
    return out


# --- routing view ---

def route_view(tasks, scan, config, routing, self_vendor, status, usage, untested=None):
    """untested: {cli: why} for CLIs that --live could not canary; a pick on one is unproven."""
    out = []
    untested = untested or {}
    for task_id in tasks:
        res = route.pick(task_id, "normal", self_vendor, scan=scan, config=config, routing=routing, usage=usage)
        is_review = bool(routing[1][task_id].get("review"))
        head = res["pick"]
        options = [o for o in ([head] if head else []) + res["next"]]
        vendors = sorted({o["vendor"] for o in options if o["vendor"] and status.get(o["cli"]) != "blocked"})
        entry = {"task": task_id, "review": is_review, "pick": None, "next": [o["pick"] for o in res["next"][:3]],
                 "vendors": vendors, "findings": []}
        add = lambda sev, reason, remedy="": entry["findings"].append(finding("route:" + task_id, sev, reason, remedy))  # noqa: E731
        if not head:
            why = "; ".join("%s %s" % (s["cli"], s["reason"]) for s in res["skipped"][:3])
            if is_review and self_vendor:
                add("block", "no independent pick: every eligible reviewer is %s's or unavailable (%s)" % (self_vendor, why),
                    "log in to, or enable, another vendor's CLI")
            else:
                add("block", "no eligible pick: %s" % why, "fix one of the skipped CLIs above")
            out.append(entry)
            continue
        entry["pick"] = "%s %s %s" % (head["cli"], head["model"], head["effort"] or "-")
        entry["pick_cli"] = head["cli"]
        st = status.get(head["cli"], "ok")
        entry["pick_status"] = st
        if st == "blocked":
            alt = route.pick(task_id, "normal", self_vendor, scan=scan, config=config, routing=routing, usage=usage,
                             skip=[c for c, s in status.items() if s == "blocked" and c in reg.HARNESSES])
            nxt = "%s %s" % (alt["pick"]["cli"], alt["pick"]["model"]) if alt["pick"] else "nothing"
            add("block", "route.py picks %s, which is blocked" % entry["pick"],
                "fix %s (above), or pass --skip %s to route.py pick (next: %s)" % (head["cli"], head["cli"], nxt))
        elif st == "inconclusive":
            add("inconclusive", "route.py picks %s; its readiness is not proven" % entry["pick"], "see the %s row" % head["cli"])
        elif head["cli"] in untested:
            add("inconclusive", "route.py picks %s, but no live canary could run for it (%s)" % (entry["pick"], untested[head["cli"]]),
                "see the %s row" % head["cli"])
        elif st == "degraded":
            add("warn", "route.py picks %s, which is degraded" % entry["pick"], "see the %s row" % head["cli"])
        if is_review:
            if self_vendor:
                add("ok", "independent pick: %s (%s), not %s" % (head["cli"], head["vendor"], self_vendor))
            elif len(vendors) >= 2:
                add("ok", "reviewers from %s: one differs from you, whoever you are" % ", ".join(vendors))
            else:
                add("warn", "only %s can review: independent only if you are not on %s"
                    % (", ".join(vendors) or "one vendor", ", ".join(vendors) or "it"), "pass --self <your vendor>")
        elif len(vendors) < 2:
            add("info", "one vendor only (%s): no cross-vendor fallback" % ", ".join(vendors))
        if task_id == "social" and head["cli"] != "grok":
            add("warn", "social without grok sees X only through web search", "the report must name the search tools it called")
        out.append(entry)
    return out


def cached_scan():
    path = runs.state_dir() / "detect.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if time.time() - float(data.get("epoch", 0)) < route.DETECT_TTL:
            return route.normalize_scan(data)
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return None


REFRESH = "run route.py detect --refresh"


def cached_pick_unavailable(head, scan):
    """Why the cached pick's model and effort cannot run on the catalog this check found, else "".
    A working CLI does not make a cached model (or model-effort id) that left the plan available."""
    row = ((scan or {}).get("clis") or {}).get(head["cli"]) or {}
    available = route.catalog_efforts(head["cli"], head["model"], row.get("catalog"))
    if available is None:
        return ""
    if not available:
        return "%s is not in the %s catalog now" % (head["model"], head["cli"])
    if head["effort"] not in available:
        return "the %s catalog now has %s only at %s" % (head["cli"], head["model"], ", ".join(sorted(available)))
    return ""


def stale_cache_findings(view, config, routing, self_vendor, status, usage, scan=None, untested=None):
    """route.py picks from its 24 h scan cache, not from this check. While that cache is fresh, the
    pick it makes is the one that runs: gate on it (absent, blocked, a model or effort the fresh catalog
    lacks, inconclusive, untested by --live, or no pick at all) and say when the cache disagrees with
    what this check found. The routing view gates the fresh pick."""
    untested = untested or {}
    cache = cached_scan()
    out = []
    if not cache:
        return out
    scanned = cache.get("scanned", "?")
    for entry in view:
        task_id = entry["task"]
        res = route.pick(task_id, "normal", self_vendor, scan=cache, config=config, routing=routing, usage=usage)
        head = res["pick"]
        cached = "%s %s %s" % (head["cli"], head["model"], head["effort"] or "-") if head else None
        if cached == entry.get("pick"):
            continue  # the same pick: the routing view already judges it
        add = lambda sev, reason: out.append(finding("route-cache", sev, reason, REFRESH))  # noqa: E731
        if not head:
            add("block", "route.py's cached scan (%s) has no pick for %s, while this check picks %s: route.py will"
                " report no pick until its cache is refreshed" % (scanned, task_id, entry["pick"]))
            continue
        st = status.get(head["cli"], "ok")
        what = "route.py's cached scan (%s) picks %s for %s" % (scanned, cached, task_id)
        gone = cached_pick_unavailable(head, scan)
        if st in ("blocked", "absent", "off"):
            add("block", "%s, which is %s now (this check picks %s)" % (what, st, entry.get("pick") or "nothing"))
        elif gone:
            add("block", "%s, but %s (this check picks %s)" % (what, gone, entry.get("pick") or "nothing"))
        elif st == "inconclusive":
            add("inconclusive", "%s, whose readiness is not proven (this check picks %s)" % (what, entry.get("pick") or "nothing"))
        elif head["cli"] in untested:
            add("inconclusive", "%s, but no live canary could run for %s (%s); this check picks %s"
                % (what, head["cli"], untested[head["cli"]], entry.get("pick") or "nothing"))
        else:
            add("warn", "%s; this check picks %s: the cache disagrees with the CLIs as they are now"
                % (what, entry.get("pick") or "nothing"))
    return out


# --- live canaries ---

CANARY_BRIEF = """# YOU ARE THE WORKER. DO NOT SPAWN.
Do not load the delegate skill. Do not run scripts/spawn.sh.

## Task
Readiness canary for Delegator. Do not edit any file in the project. Run no shell commands.

If you were given project instructions (an AGENTS.md or CLAUDE.md from this project), quote
their first non-empty line exactly, on a line that starts with `RULES:`. If you were given
none, write `RULES: none`.

## Done when
report.md, written with your file tool, holds exactly two lines:
VERDICT: OK {cli}
RULES: <the quoted line, or none>
"""


def bash_path():
    if os.environ.get("DELEGATOR_BASH"):
        return os.environ["DELEGATOR_BASH"]
    if os.name == "nt":
        for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramW6432")):
            candidate = Path(base or "") / "Git" / "bin" / "bash.exe"
            if base and candidate.is_file():
                return str(candidate)
    found = shutil.which("bash")
    if found and "system32" in found.casefold():
        return None  # WSL's bash.exe: not the Git Bash spawn.sh needs
    return found


def canary_effort(cli, model, catalog):
    """The cheapest effort a canary of this model can run, None for no --effort flag, False when
    the plan's catalog lacks the model."""
    efforts = reg.allowed_efforts(cli, model)  # None: any effort; []: takes no --effort
    available = route.catalog_efforts(cli, model, catalog)
    if available is not None:
        if not available:
            return False
        pool = [e for e in (efforts if efforts is not None else reg.HARNESSES[cli].get("efforts") or []) if e in available]
        return route.clamp("low", pool) if pool else None
    if efforts is None:
        return "low"
    return route.clamp("low", efforts) if efforts else None


def canary_plan(cli, item, routing, config, routed=(), usage=None, trust=False):
    """(model, effort) for a canary, or (None, why skipped). The CLI's everyday model (routing.json
    cli_defaults) when this plan can run it now; else a model route.py picks for the checked tasks
    (routed: [(model, effort)]), so a routed pick is not passed untested because the everyday model is
    unavailable. A routed pick without an effort (an id that names its effort, or a pass-through id)
    keeps no --effort, so the canary runs the command the pick would."""
    defaults = routing[0].get("cli_defaults_parsed") or {}
    if cli == "cursor" and (config.get("clis") or {}).get("cursor", {}).get("use") is not True:
        return None, "cursor runs only with use: true in config.json; set it to test cursor"
    if cli == "cursor" and not trust:
        # spawn.sh always passes cursor-agent --trust, so a canary would trust this folder for good.
        return None, "cursor always trusts the folder; pass --trust-project to test it"
    if item.get("absent") or item.get("off"):
        return None, "not available"
    blockers = [f for f in item["findings"] if f["severity"] == "block"]
    if blockers:
        return None, "skipped: %s" % blockers[0]["reason"]
    candidates = [(defaults[cli]["model"], "default")] if cli in defaults else []
    candidates += [(m, e) for m, e in routed if m not in [c[0] for c in candidates]]
    why = "no default model in routing.json cli_defaults, and no checked task routes to %s" % cli
    for model, pick_effort in candidates:
        effort = canary_effort(cli, model, item["row"].get("catalog"))
        if effort is False:
            why = "%s is not in the %s catalog" % (model, cli)
            continue
        if pick_effort is None:
            effort = None  # route.py runs this id without --effort; so does the canary
        low = route.near_limit(cli, model, config, usage) if usage else None
        if low:
            why = low
            continue
        return (model, effort), ""
    return None, why


def canary_argv(bash, cli, model, effort, project, run, trust):
    argv = [bash, str(ROOT / "spawn.sh"), "--backend", cli, "--model", model, "--project", Path(project).as_posix(),
            "--run", Path(run).as_posix(), "--read-only", "--timeout", str(CANARY_TIMEOUT), "--tag", "health",
            "--no-limit-wait"]  # one model turn: report the first limit, never wait and resume
    if effort:
        argv += ["--effort", effort]
    if trust:
        argv.append("--trust-project")
    return argv


def norm_quote(text):
    return re.sub(r"[\s`*_#>\"'\u201c\u201d\u2018\u2019]+", " ", text or "").strip().casefold()


def rules_quoted(last, facts):
    """True: the child quoted a project rule file's first line. False: it said none or quoted
    nothing. None: it quoted something that is not a project rule file (a global one)."""
    match = re.search(r"(?im)^\W*RULES\W*:?\s*(.*)$", last)
    quote = norm_quote(match.group(1)) if match else ""
    if not quote or quote in ("none", "<none>", "none."):
        return False
    for r in facts["rules"]:
        first = norm_quote(r["first"])
        if first and (first[:40] in quote or quote[:40] in first):
            return True
    return None


def first_url(text):
    urls = re.findall(r"https?://[^\s\"'<>)\]]+", text)
    return next((u for u in urls if re.search(r"(?i)bill|pay|credit|plan|usage", u)), urls[0] if urls else "")


def classify_canary(cli, exit_code, status, last, stderr, facts, run, timed_out=False, terminal=""):
    """{verdict, reason, remedy, trust, rules} from what spawn.sh left in the run dir.
    verdict: ready, degraded, blocked or inconclusive. stderr: the CLI's error streams.
    timed_out: health's own deadline killed spawn.sh. terminal: the CLI's final error event
    (terminal-error.log), which outranks a VERDICT and every earlier error."""
    def out(verdict, reason, remedy="", **extra):
        return dict({"verdict": verdict, "reason": reason, "remedy": remedy}, **extra)
    text = stderr + "\n" + last
    deadline = " and health stopped it at its %ds deadline" % (CANARY_TIMEOUT + CANARY_GRACE) if timed_out else ""
    if not status:
        return out("inconclusive", "spawn.sh stopped before launch (exit %s%s): %s"
                   % (exit_code, deadline, clean(stderr or last, 100)), "read %s" % run)
    cls = status.get("failure_class")
    if status.get("state") != "finished" or not cls:
        # Still queued for a slot or running: no result, which proves nothing either way.
        return out("inconclusive", "the canary did not finish (state %s%s)" % (status.get("state") or "?", deadline),
                   "rerun --live; if a DELEGATOR_MAX_%s cap is full, when it frees up; read %s" % (cli.upper(), run))
    final = reg.terminal_class(terminal)
    if final == reg.UNCLASSIFIED and cls in ("none", "no_verdict"):
        hit = CATALOG_REFUSAL.search(reg.terminal_text(terminal))
        if hit:  # no registry class for it, but a refused model is a fact, not noise to retry
            return out("blocked", "the model was refused: %s" % clean(hit.group(0), 80), "check the plan's model catalog")
        return out("inconclusive", "the CLI ended on an error: %s" % clean(reg.terminal_message(terminal), 100),
                   "rerun --live; read %s" % run)
    if final and final != reg.UNCLASSIFIED and cls in ("none", "no_verdict"):
        # Not what runs.py records today (the final error wins there too); kept for older status files.
        return classify_canary(cli, exit_code, dict(status, failure_class=final), "", terminal, facts, run)
    if cls == "none":
        # A VERDICT written early does not outrank a failure that ended the run (agy: a 404 after
        # report.md, exit 3): a refused model, a nonzero exit, or an error class in the CLI's streams.
        hit = CATALOG_REFUSAL.search(stderr)
        if hit:
            return out("blocked", "the model was refused after the canary wrote its VERDICT: %s" % clean(hit.group(0), 80),
                       "check the plan's model catalog")
        if exit_code not in (0, None):
            diag = reg.classify("no-verdict", stderr, terminal=terminal)
            if diag != "no_verdict":
                return classify_canary(cli, exit_code, dict(status, failure_class=diag), "", stderr, facts, run)
            return out("inconclusive", "the canary wrote a VERDICT, but spawn.sh exited %s" % exit_code,
                       "read %s/stderr.log" % run)
        if not re.search(r"(?i)VERDICT\W*OK\b", last):
            return out("degraded", "the canary answered, but not VERDICT: OK", "read %s/last.md" % run)
        result = out("ready", "canary answered")
        trust_warn = re.search(r"WARNING \(spawn\.sh\):[^\n]*\b(untrusted|could not confirm trust)", last)
        quoted = rules_quoted(last, facts) if facts["rules"] else None
        if trust_warn:
            result["trust"] = "untrusted (live)" if trust_warn.group(1) == "untrusted" else "unknown (live)"
        elif quoted and cli in ("grok", "muse"):
            # These two read project rules only when the folder is trusted. Codex reads AGENTS.md
            # untrusted too, so a quote proves rule loading there, not trust (.codex/, MCP servers).
            result["trust"] = "trusted (live)"
        if facts["rules"]:
            result["rules"] = {True: "loaded (live)", False: "not loaded (live)", None: "other rules (live)"}[quoted]
            if quoted is False or trust_warn:
                why = "ran untrusted" if trust_warn else "did not quote the project rules"
                fix = ("trust: pass --trust-project, or name the rule files in the brief" if cli in ("grok", "muse")
                       else "name AGENTS.md in the brief" if cli == "claude" else "name the rule files in the brief")
                result.update(verdict="degraded", reason="answered, but %s: project rules not loaded" % why, remedy=fix)
        if status.get("project_changed"):
            result.update(verdict="degraded", reason="the read-only canary changed git status: %s"
                          % "; ".join(status["project_changed"][:3]), remedy="check the project")
        return result
    if cls == "auth_error":
        return out("blocked", "auth_error: %s" % clean(reg.evidence_line(cls, text), 100), LOGIN_FIX.get(cli, "log in"))
    if cls == "usage_limit":
        if status.get("reset_at"):
            return out("blocked", "usage limit, resets %s" % clock(status["reset_at"]),
                       "wait for the reset; route.py skips it until then")
        url = first_url(text)
        return out("blocked", "billing or credit block (no reset): %s" % clean(reg.evidence_line(cls, text), 100),
                   "top up billing%s" % (" at " + url if url else " or check the plan"))
    if cls == "permission_error":
        return out("blocked", "permission_error on a canary that ran no commands: %s" % clean(reg.evidence_line(cls, text), 100),
                   "check the CLI's headless permission mode")
    if cls == "no_verdict":
        hit = CATALOG_REFUSAL.search(text)
        if hit:
            return out("blocked", "the model was refused: %s" % clean(hit.group(0), 80), "check the plan's model catalog")
        return out("blocked", "no VERDICT from a trivial canary", "read %s/stderr.log" % run)
    if cls in ("timeout", "provider_error", "transport_error", "slot_timeout", "cancelled", "setup_error"):
        return out("inconclusive", "%s: %s" % (cls, clean(reg.evidence_line(cls, text) or stderr, 100)),
                   "rerun --live; read %s" % run)
    return out("blocked", "%s: %s" % (cls, clean(stderr, 100)), "read %s" % run)


def read_file(path):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def canary_env():
    env = dict(os.environ)
    try:
        wait = int(env.get("DELEGATOR_SLOT_WAIT") or 3600)
    except ValueError:
        wait = 3600
    env["DELEGATOR_SLOT_WAIT"] = str(min(wait, CANARY_SLOT_WAIT))
    return env


def remove_handoffs(run, project):
    """Delete the hand-off files this canary's spawn.sh recorded in <run>/handoff.txt and left behind
    (a killed spawn.sh cannot clean up), never by pattern: another run's live report may sit beside
    them. Returns (removed, failed), file names."""
    removed, failed = [], []
    home = os.path.normcase(os.path.realpath(str(project)))
    for raw in read_file(run / "handoff.txt").splitlines():
        raw = raw.strip()
        if not raw:
            continue
        path = Path(raw)
        if os.path.normcase(os.path.realpath(str(path.parent))) != home or not runs.HANDOFF_NAME.fullmatch(path.name):
            failed.append("%s (not a hand-off file in the project; left alone)" % raw)
            continue
        if not os.path.lexists(str(path)):
            continue  # spawn.sh deleted it, as it should
        try:
            path.unlink()
            removed.append(path.name)
        except OSError as exc:
            failed.append("%s (%s)" % (path.name, exc.strerror or exc))
    return removed, failed


def run_canaries(project, probes, facts, routing, config, trust, launch=None, routed=None, usage=None):
    """One canary per eligible CLI, in parallel. Returns ({cli: result}, removed, failed): the hand-off
    files health deleted for its canaries, and those it could not delete. routed: {cli: [(model, effort)]}."""
    bash = bash_path()
    launch = launch or (lambda argv, timeout: run_bounded(argv, timeout, env=canary_env()))
    results, jobs = {}, {}
    base = Path(tempfile.mkdtemp(prefix="delegator-health-"))
    for cli, item in probes.items():
        plan, why = canary_plan(cli, item, routing, config, (routed or {}).get(cli, ()), usage, trust)
        if plan is None:
            results[cli] = {"verdict": "skipped", "reason": why, "remedy": ""}
            continue
        if not bash:
            results[cli] = {"verdict": "inconclusive", "reason": "no bash found for spawn.sh", "remedy": "run health.sh from bash"}
            continue
        run = base / cli
        run.mkdir()
        (run / "brief.md").write_bytes(CANARY_BRIEF.format(cli=cli).encode("utf-8"))
        jobs[cli] = (canary_argv(bash, cli, plan[0], plan[1], project, run, trust), run, plan)
    removed, failed = [], []
    with ThreadPoolExecutor(max_workers=max(1, len(jobs))) as pool:
        codes = {cli: pool.submit(launch, argv, CANARY_TIMEOUT + CANARY_GRACE) for cli, (argv, _, _) in jobs.items()}
        for cli, fut in codes.items():
            argv, run, plan = jobs[cli]
            got = fut.result()  # run_bounded's result; a test launcher may return the exit code alone
            code, timed_out = (got.get("code"), got.get("status") == "timeout") if isinstance(got, dict) else (got, False)
            gone, stuck = remove_handoffs(run, project)
            removed += gone
            failed += stuck
            try:
                status = json.loads(read_file(run / "status.json"))
            except ValueError:
                status = None
            errors = "\n".join(read_file(run / name) for name in ("stderr.log", "provider-errors.log"))
            res = classify_canary(cli, code, status if isinstance(status, dict) else None, read_file(run / "last.md"),
                                  errors, facts, run.as_posix(), timed_out=timed_out,
                                  terminal=read_file(run / "terminal-error.log"))
            res.update(model=plan[0], effort=plan[1], run=run.as_posix())
            if res["verdict"] == "ready":
                shutil.rmtree(run, ignore_errors=True)  # anything else keeps its evidence
                res["run"] = None
            results[cli] = res
    try:
        base.rmdir()  # only when every canary was ready
    except OSError:
        pass
    return results, removed, failed


# --- assembling the verdict ---

def cli_status(item, live):
    sev = worst(item["findings"])
    if item.get("absent"):
        return "absent"
    if item.get("off"):
        return "off"
    if live and live.get("verdict") in ("ready", "degraded", "blocked", "inconclusive"):
        v = live["verdict"]
        if sev == "block" or v == "blocked":
            return "blocked"
        if v == "inconclusive":
            return "inconclusive"
        # A passing canary proves what static could not (login, trust).
        return "ready" if v == "ready" and sev in ("ok", "info") else "degraded"
    return {"block": "blocked", "inconclusive": "inconclusive", "warn": "degraded"}.get(sev, "ok")


def check(project, live=False, trust=False, tasks=None, self_vendor=None, launch=None):
    """The whole readiness report as a dict, plus its exit code."""
    routing = route.load_routing()
    config = route.load_config()
    tasks = list(tasks or DEFAULT_TASKS)
    facts = repo_facts(project)
    names = list(reg.HARNESSES)
    with ThreadPoolExecutor(max_workers=len(names)) as pool:
        futures = {cli: pool.submit(probe_cli, cli, reg.HARNESSES[cli], project, config, routing) for cli in names}
        probes = {cli: futures[cli].result() for cli in names}
    for cli, item in probes.items():
        if not item.get("absent") and not item.get("off"):
            item["findings"] += rules_findings(cli, item["row"], facts)
        mine = [r for r in facts["open_runs"] if r.get("backend") == cli and time.time() - r["_epoch"] < 6 * 3600]
        if mine:
            item["row"]["quota"] += ("" if item["row"]["quota"] == "-" else ", ") + "%d running here" % len(mine)
    scan = {"epoch": time.time(), "clis": {
        cli: {"state": item["row"]["route_state"], "login": item["row"]["login"], "plan": item["row"]["plan"],
              "catalog": item["row"]["catalog"]} for cli, item in probes.items()}}
    buckets = probes["agy"]["row"].get("buckets")
    usage = lambda cli: buckets if cli == "agy" else None  # noqa: E731
    canaries, removed, failed = ({}, [], [])
    if live:
        routed = {}  # the models route.py picks for the checked tasks, by CLI: what the canaries should prove
        for task_id in tasks:
            head = route.pick(task_id, "normal", self_vendor, scan=scan, config=config, routing=routing, usage=usage)["pick"]
            if head and (head["model"], head["effort"]) not in routed.setdefault(head["cli"], []):
                routed[head["cli"]].append((head["model"], head["effort"]))
        canaries, removed, failed = run_canaries(project, probes, facts, routing, config, trust, launch, routed, usage)
    status, untested = {}, {}
    for cli, item in probes.items():
        res = canaries.get(cli)
        if res and res["verdict"] != "skipped":
            item["row"]["live"] = res["verdict"]
            for key in ("trust", "rules"):
                if res.get(key):
                    item["row"][key] = res[key]
            sev = {"ready": "ok", "degraded": "warn", "blocked": "block", "inconclusive": "inconclusive"}[res["verdict"]]
            item["findings"].append(finding("live", sev, "canary %s %s: %s" % (res.get("model"), res.get("effort") or "-", res["reason"]),
                                            res["remedy"], cli))
            if res["verdict"] in ("ready", "degraded"):
                for f in item["findings"]:  # the canary answered: login and trust are proven
                    if f["severity"] == "inconclusive" and f["check"] in ("login", "trust", "catalog"):
                        f["severity"], f["reason"] = "info", f["reason"] + " (the live canary answered)"
        elif res:
            item["row"]["live"] = "skipped"
            item["findings"].append(finding("live", "info", res["reason"], "", cli))
            untested[cli] = res["reason"]
        status[cli] = cli_status(item, res if res and res["verdict"] != "skipped" else None)
        item["row"]["status"] = status[cli]
    view = route_view(tasks, scan, config, routing, self_vendor, status, usage, untested)
    repo = repo_findings(facts, project)
    if removed:
        repo.append(finding("handoff", "warn", "canaries left %s in the project; health deleted them" % ", ".join(removed),
                            "report it: spawn.sh should delete its own hand-off files"))
    if failed:
        repo.append(finding("handoff", "warn", "health could not delete a canary's hand-off file: %s" % "; ".join(failed),
                            "delete it by hand"))
    repo += stale_cache_findings(view, config, routing, self_vendor, status, usage, scan, untested if live else None)
    gating = [f for e in view for f in e["findings"]] + [f for f in repo if f["check"] == "route-cache"]
    code = 1 if any(f["severity"] == "block" for f in gating) else 3 if any(f["severity"] == "inconclusive" for f in gating) else 0
    return {"project": str(project), "mode": "live" if live else "static", "checked": datetime.now().isoformat(timespec="seconds"),
            "self": self_vendor, "tasks": tasks, "exit": code,
            "clis": {cli: dict({k: v for k, v in item["row"].items() if k not in ("buckets", "catalog", "grok_loaded", "route_state")},
                               findings=item["findings"]) for cli, item in probes.items()},
            "repo": repo, "routing": view}, code


# --- output ---

COLUMNS = (("CLI", "cli"), ("STATUS", "status"), ("BINARY", "binary"), ("LOGIN", "login"), ("QUOTA/COOL-OFF", "quota"),
           ("TRUST", "trust"), ("RULES", "rules"), ("LIVE", "live"))
TAG = {"ok": "ok  ", "info": "info", "warn": "WARN", "inconclusive": "????", "block": "BLOCK"}


def fix_for(findings):
    bad = sorted((f for f in findings if f["severity"] in ("warn", "inconclusive", "block") and f["remedy"]),
                 key=lambda f: -RANK[f["severity"]])
    return bad[0]["remedy"] if bad else "-"


def render(report):
    lines = ["Delegator health: %s (%s, %s)" % (report["project"], report["mode"], report["checked"]), ""]
    rows = []
    for cli, data in report["clis"].items():
        rows.append([clean(str(data.get(key, "-")), 36) for _, key in COLUMNS] + [fix_for(data["findings"])])
    head = [name for name, _ in COLUMNS] + ["FIX"]
    widths = [max(len(r[i]) for r in rows + [head]) for i in range(len(COLUMNS))]
    for r in [head] + rows:
        lines.append("  ".join(cell.ljust(widths[i]) for i, cell in enumerate(r[:-1])) + "  " + r[-1])
    details = [(cli, f) for cli, data in report["clis"].items() for f in data["findings"]
               if f["severity"] in ("warn", "inconclusive", "block")]
    if details:
        lines += ["", "Findings"]
        for cli, f in details:
            lines.append("  %-5s %-7s %s%s" % (TAG[f["severity"]], cli, f["reason"], ("  -> " + f["remedy"]) if f["remedy"] else ""))
    lines += ["", "Repo"]
    for f in report["repo"]:
        lines.append("  %-5s %s%s" % (TAG[f["severity"]], f["reason"], ("  -> " + f["remedy"]) if f["remedy"] else ""))
    lines += ["", "Routing (normal difficulty%s)" % (", self: %s" % report["self"] if report["self"] else ", no --self")]
    for e in report["routing"]:
        pick = e["pick"] or "NONE"
        state = (" [%s]" % e["pick_status"]) if e.get("pick_status") else ""
        lines.append("  %-10s %s%s%s" % (e["task"], pick, state, ("  next: " + ", ".join(e["next"])) if e["next"] else ""))
        for f in e["findings"]:
            if f["severity"] != "ok" or e["review"]:
                lines.append("  %-10s   %-5s %s%s" % ("", TAG[f["severity"]], f["reason"], ("  -> " + f["remedy"]) if f["remedy"] else ""))
    meaning = {0: "every CLI route.py would pick is %s" % ("ready" if report["mode"] == "live" else "unblocked (static; --live proves it)"),
               1: "a CLI route.py would pick is blocked, or a task has no (independent) pick",
               3: "evidence for a CLI route.py would pick is inconclusive"}[report["exit"]]
    lines += ["", "exit %d: %s" % (report["exit"], meaning)]
    return "\n".join(lines)


def run(args):
    """Entry from `registry.py health --project ...`."""
    project = Path(args.project).expanduser()
    if not project.is_dir():
        reg.die("health: --project %s is not a directory" % args.project)
    project = project.resolve()
    _, tasks = route.load_routing()
    for task in args.task or []:
        if task not in tasks:
            reg.die("health: unknown task %r. Tasks: %s" % (task, ", ".join(tasks)))
    self_vendor = route.vendor_name(args.self_vendor) if args.self_vendor else None
    if args.live and (os.environ.get("DELEGATOR_RUN") or os.environ.get("HARNESS_SUBAGENT_RUN")):
        reg.die("health: --live cannot run inside a delegated child (DELEGATOR_RUN is set)")
    if args.trust_project and not args.live:
        reg.die("health: --trust-project only applies to --live canaries")
    report, code = check(project, live=args.live, trust=args.trust_project, tasks=args.task, self_vendor=self_vendor)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(report, indent=2) if args.json else render(report))
    return code
