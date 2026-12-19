#!/usr/bin/env python3
"""Pick a CLI, model and effort for a task, from what this machine can actually run.

  route.py pick TASK [--difficulty easy|normal|hard] [--self VENDOR] [--cli CLI] [--model NAME] [--skip CLI|VENDOR] [--json]
  route.py tasks                 task ids with their ranked picks
  route.py detect [--json]       scan CLIs, logins and plans (cached 24 h; --refresh forces)
  route.py init                  write a starter config.json from the scan
  route.py table [--write FILE]  the matrix as markdown; --write updates it between the README markers

The ranked picks live in routing.json (notation: `codex sol[high-xhigh]`). A pick is skipped when
its CLI is missing, broken or logged out, switched off in config.json, cooling off after a usage
limit, not in the plan's catalog (agy), or marked opt-in (credits, plan, price) and not allowed.
"""

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import registry as reg  # noqa: E402
import runs  # noqa: E402

ROUTING = ROOT / "routing.json"
DETECT_TTL = 24 * 3600
T_CATALOG, T_USAGE = 60, 30  # seconds for agy models / agy usage --json (reg.run_checked kills the tree)
DIFFICULTY = ("easy", "normal", "hard")
CAPPED = ("max", "ultra")  # never chosen unless config.json allows them
EFFORT_ORDER = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra")
VENDORS = {"anthropic": "claude", "openai": "codex", "xai": "grok", "google": "agy", "meta": "muse"}
NOTATION = re.compile(r"^\s*(?P<cli>[a-z]+)\s+(?P<model>[^\[\]]+?)\s*"
                      r"(?:\[(?P<lo>[a-z]+)(?:\s*[-–]\s*(?P<hi>[a-z]+))?\])?\s*$")


def fail(msg):
    print("route.py: " + msg, file=sys.stderr)
    raise SystemExit(2)


# --- notation, routing.json, config.json ---

def parse_pick(text):
    """`codex sol[high-xhigh]` -> dict(cli, model, lo, hi). Model is resolved against the registry."""
    m = NOTATION.match(text)
    if m and m.group("cli") in reg.REMOVED:
        fail("pick %r: %s" % (text, reg.REMOVED[m.group("cli")]))
    if not m or m.group("cli") not in reg.HARNESSES:
        fail("bad pick %r (want: <cli> <model>[<effort>-<effort>])" % text)
    cli = m.group("cli")
    try:
        _, model_id = reg.resolve(m.group("model"), cli)
    except SystemExit:
        fail("pick %r: %s is not a %s model in registry.json" % (text, m.group("model"), cli))
    lo = m.group("lo")
    hi = m.group("hi") or lo
    suffixes = reg.HARNESSES[cli].get("efforts") or []
    if lo and reg.model_record(cli, model_id) is None and any(model_id.endswith("-" + e) for e in suffixes):
        fail("pick %r: the id already names an effort; drop the [..] or use the base id" % text)
    efforts = reg.allowed_efforts(cli, model_id)
    for effort in (lo, hi):
        if effort and efforts is not None and effort not in efforts:
            fail("pick %r: %s does not take effort %s" % (text, model_id, effort))
    return {"cli": cli, "model": model_id, "lo": lo, "hi": hi, "text": text.strip()}


def load_routing(path=None):
    data = json.loads(Path(path or ROUTING).read_text(encoding="utf-8"))
    data["cli_defaults_parsed"] = {cli: parse_pick(text) for cli, text in (data.get("cli_defaults") or {}).items()}
    tasks = {}
    for task in data["tasks"]:
        task["parsed"] = [dict(parse_pick(p["pick"]), why=p.get("why", "")) for p in task["picks"]]
        tasks[task["id"]] = task
    return data, tasks


def config_path():
    if os.environ.get("DELEGATOR_CONFIG"):
        return Path(os.environ["DELEGATOR_CONFIG"])
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "delegator" / "config.json"


def load_config():
    path = config_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        fail("%s is not valid JSON: %s" % (path, exc))
    return data if isinstance(data, dict) else {}


def allowed(config):
    """Opt-in names the user allowed: model ids, spoken names, or efforts such as max."""
    out = set()
    for item in config.get("allow") or []:
        out.add(reg.norm(str(item)))
    return out


# --- detection: which CLIs, logins and plans this machine has ---

def plan_of(cli, text):
    """Billing as the CLI's own login command states it; None when it does not say."""
    low = text.casefold()
    if cli == "claude":
        try:
            data = json.loads(text[text.index("{"):text.rindex("}") + 1])
        except ValueError:
            return None
        if data.get("subscriptionType"):
            return "subscription:%s" % (data.get("planTier") or data["subscriptionType"])
        if data.get("authMethod") and data.get("authMethod") != "claude.ai":
            return "api"
        return None
    if cli == "codex":
        if "chatgpt" in low:
            return "subscription"
        if "api key" in low:
            return "api"
    if cli == "grok":
        if "grok.com" in low:
            return "account"
        if "api key" in low:
            return "api"
    return None


LOGGED_OUT = dict(reg.FAILURE_PATTERNS)["auth_error"]  # the wording spawn.sh classes as auth_error


def agy_catalog():
    """agy model ids; "not-logged-in" when agy says so (it has no separate auth command); None when unknown."""
    binary = reg.shutil.which("agy")
    if not binary:
        return None
    code, out, err = reg.run_checked([binary, "models"], T_CATALOG)
    if code is None:
        return None  # timed out or did not start: partial output proves nothing
    if code != 0 and LOGGED_OUT.search(out + "\n" + err):
        return "not-logged-in"
    ids = sorted(set(re.findall(r"^\s*([a-z0-9][a-z0-9.-]+)\s", out, re.M)))
    return ids if code == 0 and ids else None


def normalize_scan(data):
    """A scan cached before login-unknown was a state stored state ok with login login-unknown for a
    login check that timed out: read that row as login-unknown (CLIs without a login check stay ok)."""
    for name, row in (data.get("clis") or {}).items():
        if (isinstance(row, dict) and row.get("state") == "ok" and row.get("login") == "login-unknown"
                and (reg.HARNESSES.get(name) or {}).get("auth")):
            row["state"] = "login-unknown"
    return data


def detect(refresh=False, probe=None, catalog=None):
    """Scan every CLI. Cached in the state dir for 24 hours."""
    cache = runs.state_dir() / "detect.json"
    if refresh:
        try:
            (runs.state_dir() / "agy-usage.json").unlink()  # a rescan rereads quota too
        except OSError:
            pass
    if not refresh and cache.is_file():
        try:
            data = json.loads(cache.read_text(encoding="utf-8"))
            if time.time() - float(data.get("epoch", 0)) < DETECT_TTL:
                return normalize_scan(data)
        except (ValueError, TypeError):
            pass
    probe = probe or reg.probe
    catalog = catalog or agy_catalog
    clis = {}
    for name, spec in reg.HARNESSES.items():
        info = probe(name, spec)
        row = {"state": info["state"], "version": info["version"], "login": info["login"],
               "plan": plan_of(name, info.get("login_text") or "") if info["state"] == "ok" else None}
        if name == "agy" and info["state"] == "ok":
            found = catalog()
            if found == "not-logged-in":
                row.update(state="not-logged-in", login="not-logged-in", catalog=None)
            else:
                row["catalog"] = found
        clis[name] = row
    data = {"epoch": time.time(), "scanned": runs.now_iso(), "clis": clis}
    runs.write_json(cache, data)
    return data


# --- picking ---

def choose_effort(cli, model, lo, hi, difficulty, allow, available=None):
    """The effort for this difficulty inside [lo, hi]. max and ultra spend far more for little gain:
    only when allowed. `available` limits the choice (agy catalogs list ids per effort).
    Returns None for no effort flag, False when no effort in the range is usable."""
    if not lo:
        return None
    usable = lambda e: (e not in CAPPED or e in allow) and (available is None or e in available)  # noqa: E731
    efforts = reg.allowed_efforts(cli, model)
    if not efforts:
        # No ordered list for this model: use the endpoints.
        order = [hi, lo] if difficulty == "hard" else [lo, hi]
        return next((e for e in order if usable(e)), False)
    a, b = sorted((efforts.index(lo), efforts.index(hi)))
    target = {"easy": a, "normal": (a + b) // 2, "hard": b}[difficulty]
    # Nearest usable effort in the range, preferring the lower one on a tie.
    ranked = sorted(range(a, b + 1), key=lambda i: (abs(i - target), i))
    return next((efforts[i] for i in ranked if usable(efforts[i])), False)


def vendor_name(text):
    """A vendor (anthropic) or a CLI name (claude) -> the vendor; None stays None."""
    if not text:
        return None
    text = text.strip().casefold()
    if text in reg.HARNESSES:
        return reg.HARNESSES[text].get("vendor")
    if text not in VENDORS:
        fail("unknown vendor %r (one of %s, or a CLI name)" % (text, ", ".join(VENDORS)))
    return text


MODEL_VENDORS = (("claude", "anthropic"), ("gpt", "openai"), ("gemini", "google"), ("grok", "xai"), ("muse", "meta"))


def vendor_of(cli, model):
    """The maker of the model. A CLI that serves other vendors' models (agy) goes by the id;
    an id that names no known maker is None."""
    spec = reg.HARNESSES[cli]
    if spec.get("open_ids") or not spec.get("vendor"):
        return next((v for prefix, v in MODEL_VENDORS if model.startswith(prefix)), None)
    return spec["vendor"]


def catalog_efforts(cli, model, catalog):
    """None: any effort (no catalog, or the base id is listed). A set: the efforts the catalog lists
    as `<model>-<effort>` ids; empty when the model is not there at all."""
    if catalog is None or model in catalog:
        return None
    suffixes = reg.HARNESSES[cli].get("efforts") or []
    return {e for e in suffixes if model + "-" + e in catalog}


# Scan states a pick may use. login-unknown: the login check timed out, which proves nothing either
# way (never a logout); the pick stands, with a WARN line that says to check the login.
USABLE = ("ok", "login-unknown")


def skip_reason(pick, effort, scan, config, allow, usage=None):
    cli, model = pick["cli"], pick["model"]
    row = scan["clis"].get(cli) or {"state": "missing"}
    if row["state"] not in USABLE:
        return "%s %s" % (cli, row["state"])
    cli_conf = (config.get("clis") or {}).get(cli) or {}
    if cli_conf.get("use") is False:
        return "%s switched off in config.json" % cli
    record = reg.model_record(cli, model) or {}
    if record.get("opt_in") and reg.norm(model) not in allow and not any(
            reg.norm(s) in allow for s in record.get("say", [])):
        return "%s is opt-in (%s); add it to \"allow\" in config.json" % (model, record["opt_in"])
    cool = cli_cooloff(cli)
    if cool:
        return "%s is cooling off until %s after a usage limit on %s" % (cli, cool.get("reset_at", "?"), cool.get("model", "?"))
    low = near_limit(cli, model, config, usage or quota)
    if low:
        return low
    return None


# --- remaining quota, only where the CLI documents a non-interactive query ---

USAGE_TTL = 600


def quota(cli):
    """Buckets [{group, window, remaining, reset}] or None. Only agy documents one (`agy usage --json`,
    agy 1.5.22+; not with a Gemini API key). Other CLIs: the cool-off after a real limit is the signal."""
    if cli != "agy":
        return None
    cache = runs.state_dir() / "agy-usage.json"
    try:
        data = json.loads(cache.read_text(encoding="utf-8"))
        if time.time() - float(data["epoch"]) < USAGE_TTL:
            return data["buckets"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    binary = reg.shutil.which("agy")
    if not binary:
        return None
    code, out, _ = reg.run_checked([binary, "usage", "--json"], T_USAGE)
    buckets = parse_agy_usage(out) if code == 0 else None
    if buckets is not None:
        runs.write_json(cache, {"epoch": time.time(), "buckets": buckets})
    return buckets


def parse_agy_usage(text):
    try:
        groups = json.loads(text)["command"]["data"]["groups"]
    except (ValueError, KeyError, TypeError):
        return None
    out = []
    for group in groups if isinstance(groups, list) else []:
        for bucket in group.get("buckets") or []:
            if isinstance(bucket.get("remaining_fraction"), (int, float)):
                out.append({"group": group.get("name", ""), "models": group.get("description", ""),
                            "window": bucket.get("window", "?"), "remaining": float(bucket["remaining_fraction"]),
                            "reset": bucket.get("reset_time") or ""})
    return out


def near_limit(cli, model, config, source):
    buckets = source(cli)
    if not buckets:
        return None
    threshold = float(config.get("near_limit", 0.10))
    gemini = model.startswith("gemini")
    mine = [b for b in buckets if b["group"].casefold().startswith("gemini") == gemini and not reset_passed(b["reset"])]
    worst = min(mine, key=lambda b: b["remaining"], default=None)
    if worst and worst["remaining"] < threshold:
        return "%s %s quota at %d%% (%s window, resets %s)" % (
            cli, worst["group"], round(worst["remaining"] * 100), worst["window"], worst["reset"] or "?")
    return None


def reset_passed(text):
    """True when an ISO reset time lies in the past: that reading no longer holds."""
    try:
        when = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return False
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when.timestamp() <= time.time()


def cli_cooloff(cli):
    """The latest active cool-off on any model of this CLI. A limit sidelines the whole CLI until its
    reset: moving new work to another vendor's CLI is fine, trying the same plan's other models is not."""
    folder = runs.state_dir() / "cooloff"
    latest = None
    for path in folder.glob("%s--*.json" % cli) if folder.is_dir() else []:
        with runs.locked(path.with_suffix(".lock")):
            _, data = runs._read_cooloff(path)
        if data and (latest is None or data["reset_epoch"] > latest["reset_epoch"]):
            latest = data
    return latest


def picks_for(task, config, cli_filter, defaults):
    override = (config.get("routes") or {}).get(task["id"])
    if override is not None and not override:
        fail("routes.%s in config.json is empty; list picks or remove the key" % task["id"])
    picks = [dict(parse_pick(p), why="config.json") for p in override] if override else task["parsed"]
    if cli_filter:
        picks = [p for p in picks if p["cli"] == cli_filter]
        if not picks and cli_filter in defaults:
            # The user named the CLI; the row ranks none of its models: its everyday model.
            picks = [dict(defaults[cli_filter], why="%s's everyday model; this row ranks none of its models" % cli_filter)]
        if not picks:
            fail("no %s pick for %s; name a model, or add one under \"routes\" in config.json" % (cli_filter, task["id"]))
    return picks


def clamp(effort, efforts):
    """The nearest effort the model takes, preferring the lower one."""
    if not effort or not efforts or effort in efforts:
        return effort
    rank = lambda e: EFFORT_ORDER.index(e) if e in EFFORT_ORDER else 0  # noqa: E731
    return min(efforts, key=lambda e: (abs(rank(e) - rank(effort)), rank(e)))


def named_pick(rows, name, cli_filter, difficulty, defaults, allow):
    """The user named a model: it wins, unchecked against the scan. The effective row (config.json
    routes, else routing.json) only supplies the effort: that model's range, else the row's range for
    the same CLI, else the CLI's everyday range. An id the registry does not list (agy Orchestrator
    and effort-suffixed ids) gets no effort flag: its effort is in the id or the CLI's."""
    try:
        cli, model = reg.resolve(name, cli_filter)
    except SystemExit:
        fail("--model %r is not a model in registry.json%s" % (name, " for " + cli_filter if cli_filter else ""))
    effort = None
    if reg.model_record(cli, model) is not None:
        source = (next((p for p in rows if p["cli"] == cli and p["model"] == model), None)
                  or next((p for p in rows if p["cli"] == cli), None) or defaults.get(cli) or {})
        efforts = reg.allowed_efforts(cli, model)
        lo, hi = clamp(source.get("lo"), efforts), clamp(source.get("hi"), efforts)
        effort = choose_effort(cli, model, lo, hi, difficulty, allow) or None
    return {"rank": 0, "cli": cli, "model": model, "effort": effort, "vendor": vendor_of(cli, model),
            "pick": "%s %s" % (cli, model), "why": "named by the user", "native": False, "named": True}


def pick(task_id, difficulty="normal", self_vendor=None, cli_filter=None, scan=None, config=None, routing=None,
         skip=(), usage=None, model=None):
    data, tasks = routing or load_routing()
    if task_id not in tasks:
        fail("unknown task %r. Tasks: %s" % (task_id, ", ".join(tasks)))
    task = tasks[task_id]
    config = load_config() if config is None else config
    allow = allowed(config)
    self_vendor = vendor_name(self_vendor)
    skip_clis, skip_vendors = set(), set()
    for item in skip:
        item = item.strip().casefold()
        if item in VENDORS:
            skip_vendors.add(item)
        elif item in reg.HARNESSES:
            skip_clis.add(item)
        else:
            fail("--skip %r: not a CLI (%s) or vendor (%s)" % (item, ", ".join(reg.HARNESSES), ", ".join(VENDORS)))
    defaults = data.get("cli_defaults_parsed") or {}
    if model:
        head = named_pick(picks_for(task, config, None, defaults), model, cli_filter, difficulty, defaults, allow)
        return {"task": task_id, "label": task["label"], "difficulty": difficulty, "pick": head, "next": [], "skipped": []}
    scan = scan or detect()
    chosen, skipped = [], []
    for rank, p in enumerate(picks_for(task, config, cli_filter, defaults), 1):
        row = scan["clis"].get(p["cli"]) or {}
        available = catalog_efforts(p["cli"], p["model"], row.get("catalog")) if row.get("state") in USABLE else None
        effort = choose_effort(p["cli"], p["model"], p["lo"], p["hi"], difficulty, allow, available)
        vendor = vendor_of(p["cli"], p["model"])
        option = {"rank": rank, "cli": p["cli"], "model": p["model"], "effort": effort or None, "vendor": vendor,
                  "pick": p["text"], "why": p["why"], "native": bool(self_vendor and vendor == self_vendor),
                  "login_unknown": row.get("state") == "login-unknown"}
        if task.get("review") and option["native"]:
            reason = "same vendor as you; a review needs another vendor"
        elif task.get("review") and vendor is None and (self_vendor or skip_vendors):
            reason = "model maker unknown; a review needs a vendor known to differ"
        elif p["cli"] in skip_clis or vendor in skip_vendors:
            reason = "skipped for this session (--skip)"
        elif available is not None and not available:
            reason = "%s not in this account's %s catalog" % (p["model"], p["cli"])
        elif effort is False:
            reason = "no allowed effort in %s%s" % (
                p["text"][p["text"].index("["):] if "[" in p["text"] else "the range",
                " on this plan's catalog" if available else "; add max or ultra to \"allow\"")
        else:
            reason = skip_reason(p, option["effort"], scan, config, allow, usage)
        if reason:
            skipped.append(dict(option, reason=reason))
        else:
            chosen.append(option)
    return {"task": task_id, "label": task["label"], "difficulty": difficulty,
            "pick": chosen[0] if chosen else None, "next": chosen[1:], "skipped": skipped}


def say_name(cli, model):
    rec = reg.model_record(cli, model) or {}
    names = sorted((s for s in rec.get("say", []) if s != cli), key=len)  # "wonder", not "muse"
    return names[0].title() if names else model


def print_pick(result):
    head = result["pick"]
    if not head:
        print("NONE  no available pick for %s (%s)" % (result["task"], result["difficulty"]))
    else:
        where = "native subagent (your own vendor)" if head["native"] else "spawn"
        rank = "named by you" if head.get("named") else "rank %d" % head["rank"]
        print("PICK  %s %s %s  [%s, %s, %s, %s]" % (head["cli"], head["model"], head["effort"] or "-",
                                                  result["task"], result["difficulty"], rank, where))
        print("SAY   Spawning %s for <task>." % " ".join(filter(None, (say_name(head["cli"], head["model"]), head["effort"]))))
        args = "--backend %s --model %s" % (head["cli"], head["model"])
        if head["effort"]:
            args += " --effort %s" % head["effort"]
        print("ARGS  %s --tag %s" % (args, result["task"]))
        if head.get("login_unknown"):
            print("WARN  the %s login check timed out at the last scan: unproven, not logged out;"
                  " run scripts/health.sh --project <dir> before relying on it" % head["cli"])
    for o in result["next"]:
        print("NEXT  %s %s %s%s" % (o["cli"], o["model"], o["effort"] or "-", "  (native)" if o["native"] else ""))
    for o in result["skipped"]:
        print("SKIP  %s %s: %s" % (o["cli"], o["model"], o["reason"]))


# --- the matrix for humans ---

EFFORT_SHORT = {"minimal": "min", "medium": "med"}


def label(p):
    name = say_name(p["cli"], p["model"])
    if (reg.model_record(p["cli"], p["model"]) or {}).get("opt_in"):
        name += "\\*"  # opt-in: skipped unless allowed (README note)
    lo, hi = p["lo"], p["hi"]
    if not lo:
        return name
    lo, hi = EFFORT_SHORT.get(lo, lo), EFFORT_SHORT.get(hi, hi)
    return "%s %s" % (name, lo if lo == hi else "%s–%s" % (lo, hi))


def table(routing=None):
    data, tasks = routing or load_routing()
    lines = ["| Task | 1st | 2nd | 3rd | Also good |", "|---|---|---|---|---|"]
    for task in data["tasks"]:
        cells = ["%s `%s`" % (label(p), p["cli"]) for p in tasks[task["id"]]["parsed"]]
        cells += [""] * (4 - min(len(cells), 4))
        rest = cells[3:]
        lines.append("| **%s** <br><sub>`%s`</sub> | %s | %s | %s | %s |" % (
            task["label"], task["id"], cells[0], cells[1], cells[2], " · ".join(c for c in rest if c)))
    return "\n".join(lines)


def init_config(scan):
    path = config_path()
    if path.exists():
        fail("%s exists; edit it instead" % path)
    clis = {}
    for name, row in scan["clis"].items():
        entry = {"use": row["state"] in USABLE}
        if row.get("plan"):
            entry["plan"] = row["plan"]
        clis[name] = entry
    data = {"clis": clis, "allow": [], "routes": {}}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # en dashes in the table; Windows consoles default to cp1252
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pick", help="the best available CLI, model and effort for a task")
    p.add_argument("task")
    p.add_argument("--difficulty", choices=DIFFICULTY, default="normal")
    p.add_argument("--self", dest="self_vendor", help="your own vendor or CLI (anthropic, openai, google, xai, meta)")
    p.add_argument("--cli", help="only picks on this CLI (the user named it)")
    p.add_argument("--model", help="the user named this model: it wins; the row gives its effort")
    p.add_argument("--skip", action="append", default=[], metavar="CLI",
                   help="leave this CLI or vendor out: the author of work under review, or a CLI that hit a limit with no reset time (repeatable)")
    p.add_argument("--refresh", action="store_true", help="rescan CLIs first")
    p.add_argument("--json", action="store_true")
    sub.add_parser("tasks", help="task ids and their ranked picks")
    d = sub.add_parser("detect", help="scan CLIs, logins and plans")
    d.add_argument("--refresh", action="store_true")
    d.add_argument("--json", action="store_true")
    sub.add_parser("init", help="write a starter config.json")
    tb = sub.add_parser("table", help="the matrix as markdown")
    tb.add_argument("--write", metavar="README", help="replace the block between the matrix markers in this file")
    args = parser.parse_args()

    if args.cmd == "pick":
        if args.cli and args.cli not in reg.HARNESSES:
            fail(reg.REMOVED.get(args.cli) or "unknown CLI %r" % args.cli)
        scan = None if args.model else detect(args.refresh)
        result = pick(args.task, args.difficulty, args.self_vendor, args.cli, scan=scan, skip=args.skip, model=args.model)
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print_pick(result)
        raise SystemExit(0 if result["pick"] else 1)
    if args.cmd == "tasks":
        data, tasks = load_routing()
        for task in data["tasks"]:
            print("%-14s %s" % (task["id"], task["label"]))
            print("%-14s %s" % ("", " > ".join(p["text"] for p in tasks[task["id"]]["parsed"])))
        return
    if args.cmd == "detect":
        scan = detect(refresh=args.refresh)
        if args.json:
            print(json.dumps(scan, indent=2))
            return
        for name, row in scan["clis"].items():
            extra = ""
            if row.get("catalog"):
                extra = "  catalog: %d ids" % len(row["catalog"])
            print("%-7s %-14s %-14s %s%s" % (name, row["state"], row["login"], row.get("plan") or "-", extra))
        print("config: %s%s" % (config_path(), "" if config_path().is_file() else " (none; route.py init writes one)"))
        return
    if args.cmd == "init":
        print("wrote %s" % init_config(detect(refresh=True)))
        return
    if args.cmd == "table":
        if not args.write:
            print(table())
            return
        path = Path(args.write)
        with open(path, encoding="utf-8", newline="") as fh:
            text = fh.read()
        start, end = "<!-- matrix:start -->", "<!-- matrix:end -->"
        if text.count(start) != 1 or text.count(end) != 1:
            fail("%s needs exactly one %s and one %s" % (path, start, end))
        head, rest = text.split(start)
        _, tail = rest.split(end)
        nl = "\r\n" if "\r\n" in text else "\n"
        block = nl + table().replace("\n", nl) + nl
        path.write_bytes((head + start + block + end + tail).encode("utf-8"))
        print("updated %s" % path)


if __name__ == "__main__":
    main()
