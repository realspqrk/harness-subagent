#!/usr/bin/env python3
"""Run state for spawn.sh, and a local view of past runs.

spawn.sh calls `start` before it launches a CLI and `finish` after. Both stay on this
machine: status.json in the run dir, a cool-off file per CLI and model, and one ledger
line per run in the state dir. Nothing is sent anywhere.

  runs.py stats [--by backend|model|tag] [--days N]   failure classes, durations, tokens
  runs.py loops [--days N]                            rounds per --loop id
  runs.py active                                      spawns started but not finished
"""

import argparse
import json
import math
import os
import platform
import re
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import registry as reg  # noqa: E402

COOLOFF_EXIT = 3
HINTS = {
    "permission_error": "A step needed approval, which a headless run cannot give. Write a brief that names"
    " the blocked step and an allowed alternative. %s Keep CLI, model, effort and project.",
    "auth_error": "The CLI is not logged in. Ask the user to log in to it themselves; never automate a login."
    " If the user named this CLI or model, wait for that; otherwise run route.py pick again with --skip <this CLI>.",
    "provider_error": "The vendor's service failed. Retry the same spawn later; do not change model or effort.",
    "transport_error": "The connection failed. Retry the same spawn; do not change model or effort.",
    "setup_error": "spawn.sh could not start the CLI; last.md and stderr say why (slot files that cannot be"
    " locked: point DELEGATOR_STATE at a local disk or unset the cap; a refused resume checkpoint:"
    " spawn fresh).",
    "timeout": "spawn.sh stopped the CLI's process tree at the --timeout wall clock. Narrow the task or raise"
    " --timeout; a resume continues the same session.",
}


def state_dir():
    if os.environ.get("DELEGATOR_STATE"):
        base = Path(os.environ["DELEGATOR_STATE"])
    else:
        if os.name == "nt":
            parent = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        else:
            parent = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
        base = parent / "delegator"
        legacy = parent / "harness-subagent"
        if not base.exists() and legacy.is_dir():
            # Renamed in v0.9.0: move the ledger and cool-offs once. A run of the old
            # version still holding a lock there keeps the old folder in use.
            try:
                legacy.rename(base)
            except OSError:
                # Another process may have moved it a moment ago: use its result.
                if not base.is_dir():
                    base = legacy
    base.mkdir(parents=True, exist_ok=True)
    return base


def ledger_on():
    return os.environ.get("DELEGATOR_LEDGER", "1") != "0"


def lock_fd(fd, blocking=True):
    """Exclusive whole-file lock: flock on POSIX, LockFileEx on byte 0 on Windows.

    Returns False only when non-blocking and another process holds it. The OS drops the
    lock when the fd closes or the process dies. A filesystem that cannot lock raises.
    """
    if os.name == "nt":
        import ctypes
        import msvcrt
        from ctypes import wintypes

        class Overlapped(ctypes.Structure):
            _fields_ = [("Internal", ctypes.c_size_t), ("InternalHigh", ctypes.c_size_t),
                        ("Offset", wintypes.DWORD), ("OffsetHigh", wintypes.DWORD), ("hEvent", wintypes.HANDLE)]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.LockFileEx.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                                   wintypes.DWORD, ctypes.POINTER(Overlapped))
        flags = 0x2 | (0 if blocking else 0x1)  # LOCKFILE_EXCLUSIVE_LOCK | LOCKFILE_FAIL_IMMEDIATELY
        if k32.LockFileEx(msvcrt.get_osfhandle(fd), flags, 0, 1, 0, ctypes.byref(Overlapped())):
            return True
        error = ctypes.get_last_error()
        if error == 33:  # ERROR_LOCK_VIOLATION: held elsewhere
            return False
        raise OSError(error, "LockFileEx failed")
    import fcntl
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
    except BlockingIOError:
        return False
    return True


@contextmanager
def locked(path):
    """Hold an exclusive lock on path for the with-block."""
    fd = os.open(str(path), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        lock_fd(fd)
        yield
    finally:
        os.close(fd)


def now_iso(epoch=None):
    return datetime.fromtimestamp(epoch if epoch is not None else time.time()).astimezone().isoformat(timespec="seconds")


def os_name():
    name = platform.system().lower()
    if name == "linux" and "microsoft" in platform.release().lower():
        return "wsl"
    return name


def write_json(path, data):
    tmp = path.with_name(path.name + ".tmp.%d" % os.getpid())
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    # Windows refuses to replace a file another process has open (a reader polling it, an
    # antivirus scan): retry briefly instead of losing the update.
    for attempt in range(50):
        try:
            os.replace(str(tmp), str(path))
            return
        except PermissionError:
            if attempt == 49:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(0.02)


def append_ledger(record):
    if not ledger_on():
        return
    state = state_dir()
    line = json.dumps(record, ensure_ascii=False) + "\n"
    with locked(state / "runs.lock"):
        with open(state / "runs.jsonl", "a", encoding="utf-8", newline="\n") as out:
            out.write(line)


def read_text(path):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def cooloff_path(backend, model):
    if backend == "agy":
        # gemini-4-neon-high and gemini-4-neon with --effort high draw on one quota.
        model = re.sub(r"-(minimal|low|medium|high|xhigh|max)$", "", model)
    safe = re.sub(r"[^A-Za-z0-9._+-]", "_", "%s--%s" % (backend, model))
    folder = state_dir() / "cooloff"
    folder.mkdir(exist_ok=True)
    return folder / (safe + ".json")


def active_cooloff(backend, model):
    path = cooloff_path(backend, model)
    with locked(path.with_suffix(".lock")):
        return _read_cooloff(path)


def _read_cooloff(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if float(data["reset_epoch"]) > time.time():
            return path, data
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None, None


def set_cooloff(backend, model, reset_epoch, evidence, run):
    path = cooloff_path(backend, model)
    with locked(path.with_suffix(".lock")):
        _, current = _read_cooloff(path)
        if current and float(current["reset_epoch"]) >= reset_epoch:
            return
        write_json(path, {"backend": backend, "model": model, "reset_epoch": reset_epoch,
                          "reset_at": now_iso(reset_epoch), "evidence": evidence, "run": run})


# --- tokens, only from each CLI's documented output ---

def add_usage(total, usage):
    if not isinstance(usage, dict):
        return
    pairs = (("input", ("input_tokens", "prompt_tokens")),
             ("output", ("output_tokens", "completion_tokens")),
             ("cached_input", ("cached_input_tokens", "cache_read_input_tokens", "cache_read_tokens")))
    for field, keys in pairs:
        for key in keys:
            if isinstance(usage.get(key), (int, float)):
                total[field] = total.get(field, 0) + int(usage[key])
                break


def tokens_for(run, backend):
    total = {}
    if backend in ("codex", "agy"):
        for raw in read_text(run / "events.jsonl").splitlines():
            try:
                event = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            kind = event.get("type") or event.get("event")
            if backend == "codex" and kind == "turn.completed":
                add_usage(total, event.get("usage"))
            elif backend == "agy" and kind == "result":
                result = event.get("result") if isinstance(event.get("result"), dict) else event
                add_usage(total, result.get("usage"))
    elif backend == "claude":
        try:
            data = json.loads(read_text(run / "claude.json"))
        except ValueError:
            data = None
        if isinstance(data, dict):
            add_usage(total, data.get("usage"))
            if isinstance(data.get("total_cost_usd"), (int, float)):
                total["cost_usd"] = round(float(data["total_cost_usd"]), 6)
    return total or None


# --- post-run checks ---

CITE = re.compile(r"(?<![\w/.\\:@\])-])((?:[A-Za-z]:)?[\w./\\@()\[\]-]*\.[A-Za-z][A-Za-z0-9]{0,7}):(\d+)(?:-(\d+))?(?![\d])")
URL_BEFORE = re.compile(r"[A-Za-z][\w+.-]*://\S*$")


def tracked_files(project):
    try:
        out = subprocess.run(["git", "-C", str(project), "ls-files"], capture_output=True, text=True,
                             timeout=30, encoding="utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.splitlines() if out.returncode == 0 else None


def bad_citations(report, project):
    """file:line references in the report that do not resolve in the project."""
    found, bad, tracked = set(), [], None
    for match in CITE.finditer(report):
        name, first, last = match.group(1), int(match.group(2)), int(match.group(3) or match.group(2))
        name = name.rsplit("](", 1)[-1]
        while name[:1] in ("(", "[") and name.count(name[0]) > name.count({"(": ")", "[": "]"}[name[0]]):
            name = name[1:]
        if URL_BEFORE.search(report[max(0, match.start() - 200):match.start() + 1]):
            continue  # host:port inside a URL, not a file
        if (name, first, last) in found:
            continue
        found.add((name, first, last))
        path = Path(name) if Path(name).is_absolute() else project / name
        if not path.is_file() and re.match(r"[ab]/", name) and (project / name[2:]).is_file():
            path = project / name[2:]  # git diff prefix
        if not path.is_file():
            if "/" not in name and "\\" not in name:
                # A bare name such as spawn.sh:12 may live anywhere; only check it in a git repo.
                if tracked is None:
                    tracked = tracked_files(project) or []
                hits = [item for item in tracked if item.rsplit("/", 1)[-1] == name]
                if len(hits) != 1:
                    continue
                path = project / hits[0]
            else:
                bad.append("%s:%s (no such file)" % (name, match.group(2)))
                continue
        try:
            with open(path, "rb") as handle:
                lines = sum(1 for _ in handle)
        except OSError:
            continue
        if first < 1 or first > last or last > lines:
            bad.append("%s:%s (file has %d lines)" % (name, match.group(2) if last == first else
                                                       "%d-%d" % (first, last), lines))
    return bad


def git_status(project):
    try:
        out = subprocess.run(["git", "-C", str(project), "status", "--porcelain", "-uall"], capture_output=True,
                             text=True, timeout=60, encoding="utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout if out.returncode == 0 else None


def append_warning(last, text):
    with open(last, "a", encoding="utf-8", newline="\n") as out:
        out.write("\n\nWARNING (spawn.sh): %s\n" % text)


# --- spawn.sh hooks ---

def cooloff_evidence(path, cool):
    return "%s %s is cooling off until %s (from %s). Delete %s only if the plan changed." % (
        cool.get("backend"), cool.get("model"), cool.get("reset_at"), cool.get("run", "an earlier run"), path)


def write_cooloff_block(run, path, cool):
    """last.md and capture-status.txt for a spawn refused by a cool-off; returns the evidence line."""
    evidence = cooloff_evidence(path, cool)
    (run / "last.md").write_text(
        "VERDICT — BLOCKED: usage/rate limit\n\n%s\nNever try other models on this CLI. If the user named this CLI or model, stop and ask the user; otherwise run route.py pick again with --skip <this CLI> and spawn its pick fresh.\n\nEvidence: %s\n" % (evidence, cool.get("evidence", "")),
        encoding="utf-8")
    (run / "capture-status.txt").write_text("usage-limit\n", encoding="utf-8")
    return evidence


def resumable(run):
    """session-id plus a session.json that allows an exact resume."""
    try:
        identity = json.loads((run / "session.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return (isinstance(identity, dict) and bool(read_text(run / "session-id").strip())
            and identity.get("persistence_available") is True)


def cooloff_left(backend, model):
    _, cool = active_cooloff(backend, model)
    return max(0, math.ceil(float(cool["reset_epoch"]) - time.time())) if cool else 0


def cmd_start(args):
    run = Path(args.run)
    identity = {
        "backend": args.backend, "model": args.model, "effort": args.effort or None,
        "resumed": bool(args.resume_id), "limit_retry": args.limit_retry,
        "tag": args.tag or None, "loop": args.loop or None, "round": args.round,
        "run": str(run), "project": args.project, "os": os_name(),
        "read_only": args.read_only,
    }
    started = time.time()
    path, cool = active_cooloff(args.backend, args.model)
    if cool:
        # Honour the vendor's own reset: do not spend quota to learn the limit again.
        # The decision is made; no write below may undo it.
        print(cooloff_evidence(path, cool), file=sys.stderr)
        status = dict(identity, state="finished", failure_class="usage_limit", retryable=True,
                      reset_at=cool.get("reset_at"), exit=None, cooloff=True, started=now_iso(started),
                      ended=now_iso(started), duration_s=0.0, capture_status="usage-limit")
        try:
            write_cooloff_block(run, path, cool)
            write_json(run / "status.json", status)
            append_ledger(dict(status, event="end"))
        except OSError as exc:
            # The refusal stands even when its bookkeeping cannot be written.
            print("runs.py: could not record the refusal (%s)" % exc, file=sys.stderr)
        return COOLOFF_EXIT
    if args.read_only and not (run / "git-status-before.txt").exists():
        before = git_status(args.project)
        if before is not None:
            (run / "git-status-before.txt").write_text(before, encoding="utf-8")
    status = dict(identity, state="running", started=now_iso(started), started_epoch=started,
                  host=socket.gethostname(), pid=args.pid)
    write_json(run / "status.json", status)
    append_ledger(dict(status, event="start"))
    return 0


def cmd_finish(args):
    run = Path(args.run)
    try:
        status = json.loads(read_text(run / "status.json"))
    except ValueError:
        status = {}
    backend = status.get("backend", "")
    if args.reason == "cooloff":
        path, cool = active_cooloff(backend, status.get("model", ""))
        if cool:
            print(write_cooloff_block(run, path, cool), file=sys.stderr)
            status["reset_at"] = cool["reset_at"]
        else:
            # The cool-off ran out during the hand-off: nothing blocks a new spawn now.
            note = "The %s cool-off ended while this spawn queued for a slot; the CLI was not launched. Spawn again." % backend
            (run / "last.md").write_text("VERDICT — BLOCKED: no concurrency slot\n\n%s\n" % note, encoding="utf-8")
            (run / "capture-status.txt").write_text("no-verdict\n", encoding="utf-8")
            print(note, file=sys.stderr)
            args.reason = "slot-timeout"
        status["cooloff"] = True
    capture = read_text(run / "capture-status.txt").strip()
    errors = "\n".join(read_text(run / name) for name in ("stderr.log", "provider-errors.log"))
    text = read_text(run / "stdout.md") + "\n" + errors
    if capture == "usage-limit":
        text += "\n" + read_text(run / "last.md")
    cls = {"timeout": "timeout", "slot-timeout": "slot_timeout", "cancelled": "cancelled", "resume-refused": "setup_error",
           "slot-error": "setup_error", "cooloff": "usage_limit"}.get(args.reason)
    if not cls:
        # The CLI's own error streams first: a report that discusses rate limits is not one.
        cls = reg.classify(capture, errors)
        if cls == "no_verdict":
            cls = reg.classify(capture, text)
    ended = time.time()
    reset_at, retryable = status.get("reset_at"), reg.RETRYABLE[cls]
    if cls == "usage_limit" and args.reason != "cooloff":
        seconds = reg.reset_seconds(text, datetime.now().astimezone().replace(tzinfo=None))
        if seconds is None:
            retryable = False  # Billing block or no stated reset: only the user can unblock it.
        else:
            reset_epoch = ended + seconds
            reset_at = now_iso(reset_epoch)
            set_cooloff(backend, status.get("model", ""), reset_epoch, reg.evidence_line(cls, text), str(run))
    # agy states retryability itself in AGY_ERROR {"retryable": ...}.
    agy = re.search(r'AGY_ERROR:?\s*(\{.*\})', text)
    if agy and cls in ("provider_error", "transport_error"):
        try:
            retryable = bool(json.loads(agy.group(1)).get("retryable", retryable))
        except ValueError:
            pass
    started = status.get("started_epoch", ended)
    status.update(state="finished", failure_class=cls, retryable=retryable, reset_at=reset_at,
                  exit=args.exit, capture_status=capture, ended=now_iso(ended),
                  duration_s=round(ended - started, 1), tokens=tokens_for(run, backend))
    session = read_text(run / "session-id").strip()
    if session:
        status["session_id"] = session
    last = run / "last.md"
    if args.reason:
        status["supervise_reason"] = args.reason
    if cls in HINTS and capture != "usage-limit" and (retryable or cls not in ("provider_error", "transport_error")):
        evidence = reg.evidence_line(cls, text)
        hint = HINTS[cls]
        if cls == "permission_error":
            hint %= ("Resume this session with --resume-id." if resumable(run)
                     else "This run saved no resumable session: spawn fresh.")
        append_warning(last, "failure class %s. %s%s" % (cls, hint, (" Evidence: " + evidence) if evidence else ""))
    project = Path(status.get("project") or ".")
    if cls == "none":
        bad = bad_citations(read_text(last), project)
        if bad:
            status["bad_citations"] = bad
            append_warning(last, "%d cited file:line reference(s) do not resolve in %s: %s. Check them before you rely"
                           " on the report." % (len(bad), project, "; ".join(bad[:10])))
    before = run / "git-status-before.txt"
    if status.get("read_only") and before.is_file():
        after = git_status(project)
        if after is not None and after != read_text(before):
            changed = sorted(set(after.splitlines()) ^ set(read_text(before).splitlines()))
            status["project_changed"] = changed
            append_warning(last, "this --read-only run changed git status in %s: %s. Another writer in the same tree"
                           " can cause this too." % (project, "; ".join(changed[:10])))
    status.pop("started_epoch", None)
    write_json(run / "status.json", status)
    append_ledger(dict(status, event="end"))
    print(cls)
    return 0


# --- views ---

def load_ledger(days):
    path = state_dir() / "runs.jsonl"
    cutoff = time.time() - days * 86400 if days else 0
    rows = []
    for raw in read_text(path).splitlines():
        try:
            row = json.loads(raw)
        except ValueError:
            continue
        stamp = row.get("ended") or row.get("started")
        try:
            epoch = datetime.fromisoformat(stamp).timestamp()
        except (TypeError, ValueError):
            continue
        if epoch >= cutoff:
            row["_epoch"] = epoch
            rows.append(row)
    return rows


def quantile(values, q):
    if not values:
        return "-"
    values = sorted(values)
    return "%.0f" % values[min(len(values) - 1, int(q * len(values)))]


def cmd_stats(args):
    groups = {}
    for row in load_ledger(args.days):
        if row.get("event") != "end":
            continue
        key = row.get(args.by) or "-"
        groups.setdefault(key, []).append(row)
    print("\t".join((args.by, "runs", "failed", "classes", "p50_s", "p90_s", "tokens_in", "tokens_out", "cached_in")))
    for key in sorted(groups):
        rows = groups[key]
        classes = {}
        for row in rows:
            classes[row.get("failure_class", "?")] = classes.get(row.get("failure_class", "?"), 0) + 1
        failed = sum(count for name, count in classes.items() if name != "none")
        durations = [row["duration_s"] for row in rows if isinstance(row.get("duration_s"), (int, float))]
        tok = {"input": 0, "output": 0, "cached_input": 0}
        for row in rows:
            for field in tok:
                tok[field] += (row.get("tokens") or {}).get(field, 0)
        print("\t".join((str(key), str(len(rows)), str(failed),
                         ",".join("%s=%d" % item for item in sorted(classes.items())),
                         quantile(durations, 0.5), quantile(durations, 0.9),
                         str(tok["input"]), str(tok["output"]), str(tok["cached_input"]))))
    return 0


def cmd_loops(args):
    loops = {}
    for row in load_ledger(args.days):
        if row.get("event") == "end" and row.get("loop"):
            loops.setdefault(row["loop"], []).append(row)
    print("\t".join(("loop", "rounds", "spawns", "backend", "model", "minutes", "last_class", "last_tag")))
    for name, rows in sorted(loops.items(), key=lambda item: item[1][-1]["_epoch"]):
        rounds = max([row.get("round") or 0 for row in rows] or [0])
        minutes = sum(row.get("duration_s") or 0 for row in rows) / 60
        last = rows[-1]
        print("\t".join((name, str(rounds), str(len(rows)), str(last.get("backend")), str(last.get("model")),
                         "%.0f" % minutes, str(last.get("failure_class")), str(last.get("tag") or "-"))))
    return 0


def cmd_active(args):
    open_runs = {}
    for row in load_ledger(args.days):
        if row.get("event") == "start":
            open_runs[row.get("run")] = row
        elif row.get("event") == "end":
            open_runs.pop(row.get("run"), None)
    print("\t".join(("started", "age_min", "backend", "model", "host", "tag", "run")))
    for row in sorted(open_runs.values(), key=lambda item: item["_epoch"]):
        print("\t".join((row.get("started", ""), "%.0f" % ((time.time() - row["_epoch"]) / 60),
                         str(row.get("backend")), str(row.get("model")), str(row.get("host")),
                         str(row.get("tag") or "-"), str(row.get("run")))))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    start = sub.add_parser("start", help="spawn.sh only")
    for name in ("--run", "--backend", "--model", "--project"):
        start.add_argument(name, required=True)
    for name in ("--effort", "--resume-id", "--tag", "--loop"):
        start.add_argument(name, default="")
    start.add_argument("--round", type=int)
    start.add_argument("--pid", type=int)
    start.add_argument("--limit-retry", action="store_true")
    start.add_argument("--read-only", action="store_true")
    finish = sub.add_parser("finish", help="spawn.sh only")
    finish.add_argument("--run", required=True)
    finish.add_argument("--exit", type=int, required=True)
    finish.add_argument("--reason", default="", help="supervise.json reason: timeout, slot-timeout, cancelled")
    left = sub.add_parser("cooloff-left", help="spawn.sh only: seconds until a cool-off ends, 0 if none")
    left.add_argument("--backend", required=True)
    left.add_argument("--model", required=True)
    for name, helptext in (("stats", "failure classes, durations and tokens"), ("loops", "rounds per --loop id"),
                           ("active", "spawns started but not finished")):
        view = sub.add_parser(name, help=helptext)
        view.add_argument("--days", type=float, default=0 if name == "active" else 30)
        if name == "stats":
            view.add_argument("--by", choices=("backend", "model", "tag"), default="model")
    args = parser.parse_args()
    handler = {"start": cmd_start, "finish": cmd_finish, "stats": cmd_stats, "loops": cmd_loops,
               "active": cmd_active,
               "cooloff-left": lambda a: print(cooloff_left(a.backend, a.model)) or 0}[args.cmd]
    sys.exit(handler(args))


if __name__ == "__main__":
    main()
