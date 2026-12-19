#!/usr/bin/env python3
"""Run state for spawn.sh, and a local view of past runs.

spawn.sh calls `start` before it launches a CLI and `finish` after. Both stay on this
machine: status.json in the run dir, a cool-off file per CLI and model, and one ledger
line per run in the state dir. Nothing is sent anywhere.

  runs.py stats [--by backend|model|tag] [--days N]   failure classes, durations, tokens
  runs.py loops [--days N]                            rounds per --loop id
  runs.py active                                      spawns started but not finished (stale: process gone)
  runs.py gc                                          close stale rows as cancelled (reason orphaned)
"""

import argparse
import json
import math
import os
import platform
import re
import socket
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
    " spawn fresh; an agy brief over the OS argument limit: shorten it or name a file).",
    "timeout": "spawn.sh stopped the CLI's process tree at the --timeout wall clock. Narrow the task or raise"
    " --timeout; a resume continues the same session.",
    "policy_refusal": "The vendor's safety filter refused the task; this is not a quality failure. Read report.md"
    " for any partial result. Rephrase the brief (say what the work is for and keep it to that), or run route.py"
    " pick again with --skip <this CLI>. Never raise effort or retry unchanged.",
}
# When this machine cannot tell whether a run's spawn.sh lives (another host, no native pid), a row is
# stale once it is older than its budget: --timeout (or DEFAULT_BUDGET without one), plus the longest
# slot wait it was allowed, plus STALE_GRACE. A process known to be alive is never stale.
DEFAULT_BUDGET = 86400
STALE_GRACE = 3600


def state_parent():
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")


def state_dir():
    if os.environ.get("DELEGATOR_STATE"):
        base = Path(os.environ["DELEGATOR_STATE"])
    else:
        parent = state_parent()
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


def legacy_ledger():
    """The old harness-subagent ledger when one still exists beside this one, else None."""
    if os.environ.get("DELEGATOR_STATE") or not ledger_on():
        return None
    legacy = state_parent() / "harness-subagent" / "runs.jsonl"
    if not legacy.is_file() or state_dir() == legacy.parent:
        return None
    return legacy


def attempt_key(row):
    """One spawn attempt: its run dir and start stamp (an end row carries both)."""
    return (row.get("run"), row.get("started"))


def closed_attempts(lines):
    closed = set()
    for raw in lines:
        try:
            row = json.loads(raw)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("event") == "end":
            closed.add(attempt_key(row))
    return closed


def _merge_legacy_locked(base):
    """merge_legacy's work; the caller holds base/runs.lock."""
    legacy = legacy_ledger()
    if legacy is None:
        return
    old = [line for line in read_text(legacy).splitlines() if line.strip()]
    if not old:
        return
    current = read_text(base / "runs.jsonl").splitlines()
    have, closed = set(current), closed_attempts(current)
    new = []
    for line in old:
        if line in have:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            row = None
        if isinstance(row, dict) and row.get("event") == "end":
            if attempt_key(row) in closed:
                continue  # gc closed this attempt before its late end arrived: one end per attempt
            closed.add(attempt_key(row))
        new.append(line)
        have.add(line)
    if new:
        with open(base / "runs.jsonl", "a", encoding="utf-8", newline="\n") as out:
            out.write("\n".join(new) + "\n")


def merge_legacy():
    """Copy ledger lines that an old harness-subagent install wrote after the move. Idempotent."""
    if legacy_ledger() is None:
        return
    base = state_dir()
    with locked(base / "runs.lock"):
        _merge_legacy_locked(base)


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


def _append_locked(state, record):
    with open(state / "runs.jsonl", "a", encoding="utf-8", newline="\n") as out:
        out.write(json.dumps(record, ensure_ascii=False) + "\n")


def append_ledger(record):
    if not ledger_on():
        return
    state = state_dir()
    with locked(state / "runs.lock"):
        _append_locked(state, record)


def same_path(a, b):
    """One folder, however it is spelled: case on case-insensitive volumes (APFS, WSL /mnt), symlinks
    (/tmp and /private/tmp), C:/ and C:\\. A folder that no longer exists falls back to the resolved text."""
    if not a or not b:
        return False
    try:
        return os.path.samefile(str(a), str(b))
    except (OSError, ValueError):
        pass
    norm = lambda p: os.path.normcase(os.path.realpath(str(p).rstrip("/\\") or "/"))  # noqa: E731
    return norm(a) == norm(b)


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
    result = reg.run_bounded(["git", "-C", str(project), "ls-files"], 30)
    return result["out"].splitlines() if result["status"] == "ok" and result["code"] == 0 else None


LINK_TO_URL = re.compile(r"[^\[\]\n]*\]\(\s*<?[A-Za-z][\w+.-]*://")


def bad_citations(report, project):
    """file:line references in the report that do not resolve in the project."""
    found, bad, tracked = set(), [], None
    for match in CITE.finditer(report):
        name, first, last = match.group(1), int(match.group(2)), int(match.group(3) or match.group(2))
        name = name.rsplit("](", 1)[-1]
        # Drop leading text up to an unclosed bracket: "(a.py", "see(a.py", "[a.py".
        for opener, closer in (("(", ")"), ("[", "]")):
            while name.count(opener) > name.count(closer):
                name = name.split(opener, 1)[1]
        if URL_BEFORE.search(report[max(0, match.start() - 200):match.start() + 1]):
            continue  # host:port inside a URL, not a file
        token_start = max(report.rfind(ws, 0, match.start()) for ws in (" ", "\t", "\n")) + 1
        token_end = min([i for i in (report.find(ws, match.end()) for ws in (" ", "\t", "\n")) if i >= 0]
                        or [len(report)])
        if "://" in report[token_start:token_end] or LINK_TO_URL.match(report, match.end()):
            continue  # part of a URL, or the text of a link to one: another repo's file
        if (name, first, last) in found:
            continue
        found.add((name, first, last))
        path = Path(name) if Path(name).is_absolute() else project / name
        if not path.is_file() and re.match(r"[ab]/", name) and (project / name[2:]).is_file():
            path = project / name[2:]  # git diff prefix
        explicit = re.match(r"\.{1,2}[/\\]", name) is not None  # ./x.py names one path, not any x.py
        if not path.is_file() and not explicit:
            # Resolve by suffix against tracked files: a bare spawn.sh:12, or a path relative to a subfolder.
            if tracked is None:
                tracked = tracked_files(project)
            if tracked is None:
                if "/" in name or "\\" in name:
                    bad.append("%s:%s (no such file)" % (name, match.group(2)))
                continue  # A bare name outside a git repo may live anywhere.
            suffix = name.replace("\\", "/")
            hits = [item for item in tracked if item == suffix or item.endswith("/" + suffix)]
            if len(hits) == 1:
                path = project / hits[0]  # the index may still list a file deleted from the tree: opened below
            else:
                if not hits and "/" in suffix:
                    bad.append("%s:%s (no such file)" % (name, match.group(2)))
                continue  # ambiguous, or a bare name that may live anywhere
        try:
            with open(path, "rb") as handle:
                lines = sum(1 for _ in handle)
        except OSError:
            bad.append("%s:%s (no such file)" % (name, match.group(2)))
            continue
        if first < 1 or first > last or last > lines:
            bad.append("%s:%s (file has %d lines)" % (name, match.group(2) if last == first else
                                                       "%d-%d" % (first, last), lines))
    return bad


# spawn.sh's own per-run hand-off files (grok prompt copy, muse report), this name or the old one:
# always untracked, always in the project folder itself, always a full uuid.
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
HANDOFF_NAME = re.compile(r"\.(?:delegate|harness-subagent)-(?:brief|report)-%s\.md" % UUID)


def handoff_line(line, prefix=""):
    """True for a `git status --porcelain` line that is only spawn.sh's own untracked hand-off file at the
    project root. prefix: the project's path inside the repo (git rev-parse --show-prefix), "" at the top."""
    if not line.startswith("?? "):
        return False
    path = line[3:]
    if not path.startswith(prefix):
        return False
    return bool(HANDOFF_NAME.fullmatch(path[len(prefix):]))


def git_prefix(project):
    """The project's folder relative to its repo root, with a trailing slash ("" at the root), or None."""
    result = reg.run_bounded(["git", "-C", str(project), "rev-parse", "--show-prefix"], 30)
    if result["status"] != "ok" or result["code"] != 0:
        return None
    return result["out"].strip()


def git_status(project):
    """`git status` as one "XY path" line per entry, paths as they are (repo-relative). Read NUL-delimited:
    the line format quotes and escapes a path with non-ASCII or special characters ("caf\\303\\251/"),
    which then never matches git_prefix or a hand-off name. A rename adds " <- source"."""
    result = reg.run_bounded(["git", "-C", str(project), "status", "--porcelain=v1", "-z", "-uall"], 60)
    if result["status"] != "ok" or result["code"] != 0:
        return None
    fields, lines, i = result["out"].split("\0"), [], 0
    while i < len(fields):
        entry, i = fields[i], i + 1
        if len(entry) < 4:
            continue
        if "R" in entry[:2] or "C" in entry[:2]:
            if i < len(fields):
                entry += " <- " + fields[i]  # -z puts a rename's source in the next field
            i += 1
        lines.append(entry.replace("\n", "\\n"))
    return "".join(line + "\n" for line in lines)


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
        "read_only": args.read_only, "timeout_s": args.timeout,
    }
    if args.slot_wait is not None:
        identity["slot_wait_max_s"] = args.slot_wait  # queue time that is not run time (stale check)
    started = time.time()
    try:
        merge_legacy()
    except OSError as exc:
        print("runs.py: could not merge the old harness-subagent ledger (%s)" % exc, file=sys.stderr)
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
    if args.winpid:
        status["winpid"] = args.winpid  # Git Bash: pid is an MSYS pid, which native tools cannot see
    write_json(run / "status.json", status)
    append_ledger(dict(status, event="start"))
    return 0


def queued_seconds(run, ended):
    """Seconds this run queued for a concurrency slot. supervise.json has it once the supervisor
    finished; a run cancelled before that has slot.json, which the supervisor writes as it queues."""
    for name in ("supervise.json", "slot.json"):
        try:
            data = json.loads(read_text(run / name))
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        try:
            if data.get("slot_wait_s") is not None:
                return float(data["slot_wait_s"])
            if name == "slot.json" and data.get("queued_epoch") is not None:
                return max(0.0, ended - float(data["queued_epoch"]))  # still queued when it ended
        except (TypeError, ValueError):
            continue
    return 0.0


def decide(run, exit_code, capture_exit=0, reason="", backend="", resume=False, limit_retry=False, no_limit_wait=False):
    """registry.run_decision on what the CLI left in the run dir right now: the snapshot of its inputs.
    spawn.sh calls it once (`runs.py decide`), after the CLI exited and before it rewrites last.md or
    capture-status.txt; cmd_decide saves the result as decision.json."""
    if not backend:
        try:
            backend = json.loads(read_text(run / "status.json")).get("backend", "")
        except (ValueError, AttributeError):
            backend = ""
    return reg.run_decision({
        "exit": exit_code, "capture_exit": capture_exit, "reason": reason, "backend": backend,
        "resume": resume, "limit_retry": limit_retry, "no_limit_wait": no_limit_wait,
        "capture": read_text(run / "capture-status.txt").strip(),
        # The CLI's final error event and how its last turn ended (session_capture.py).
        "terminal": read_text(run / "terminal-error.log"),
        "turn_completed": read_text(run / "turn-outcome.txt").strip() == "completed",
        "stderr": read_text(run / "stderr.log"),
        "provider_errors": read_text(run / "provider-errors.log"),
        "stdout": read_text(run / "stdout.md"),
        "has_session": resumable(run),  # a session spawn.sh's own resume check would refuse is none
        "login_confirmed": bool(read_text(run / "login-confirmed.txt").strip()),
        "login_check": read_text(run / "login-check.txt"),
    })


def cmd_decide(args):
    """One line for spawn.sh: class, rewrite (or -), seconds to wait before the resume (or -)."""
    run = Path(args.run)
    decision = decide(run, args.exit, args.capture_exit, args.reason, args.backend, args.resume,
                      args.limit_retry, args.no_limit_wait)
    write_json(run / "decision.json", decision)
    print("%s\t%s\t%s" % (decision["class"], decision["rewrite"] or "-",
                          decision["wait_seconds"] if decision["wait_eligible"] else "-"))
    return 0


def saved_decision(run, exit_code, reason):
    """The decision spawn.sh saved for this launch. Without one (a spawn that ended before the CLI
    did: no slot, a cool-off, a cancel), or when the run ended for another reason since (a cancel
    after the decision), decide now: such a reason names the class by itself."""
    try:
        decision = json.loads(read_text(run / "decision.json"))
        inputs = decision["inputs"]
        if decision["class"] in reg.RETRYABLE and inputs["exit"] == exit_code and (inputs["reason"] or "") == reason:
            return decision
    except (ValueError, KeyError, TypeError):
        pass
    return decide(run, exit_code, reason=reason)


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
    # Class, retryability, reset and its evidence are decided once (registry.run_decision); here they
    # are recorded. What follows reads the run dir only for the wording of warnings.
    decision = saved_decision(run, args.exit, args.reason)
    cls, retryable, login_note = decision["class"], decision["retryable"], decision["login_note"]
    capture = read_text(run / "capture-status.txt").strip()  # after spawn.sh's rewrite, as the parent reads it
    terminal = read_text(run / "terminal-error.log")
    final = reg.terminal_class(terminal)
    errors = "\n".join(read_text(run / name) for name in ("stderr.log", "provider-errors.log"))
    text = read_text(run / "stdout.md") + "\n" + errors
    ended = time.time()
    reset_at = status.get("reset_at")
    if decision["reset_epoch"] is not None:
        # A stated reset is the cool-off, whether or not spawn.sh waits for it.
        reset_at = now_iso(decision["reset_epoch"])
        set_cooloff(backend, status.get("model", ""), decision["reset_epoch"], decision["evidence"], str(run))
    started = status.get("started_epoch", ended)
    slot_wait = queued_seconds(run, ended)
    # duration_s is the run itself; time queued for a concurrency slot is slot_wait_s.
    status.update(state="finished", failure_class=cls, retryable=retryable, reset_at=reset_at,
                  exit=args.exit, capture_status=capture, ended=now_iso(ended),
                  duration_s=round(max(0.0, ended - started - slot_wait), 1), slot_wait_s=round(slot_wait, 1),
                  tokens=tokens_for(run, backend))
    session = read_text(run / "session-id").strip()
    if session:
        status["session_id"] = session
    last = run / "last.md"
    if args.reason:
        status["supervise_reason"] = args.reason
    if cls in HINTS and capture != "usage-limit" and (retryable or cls not in ("provider_error", "transport_error")):
        evidence = reg.evidence_line(cls, errors if cls == "policy_refusal" else text)
        hint = HINTS[cls]
        if cls == "permission_error":
            hint %= ("Resume this session with --resume-id." if resumable(run)
                     else "This run saved no resumable session: spawn fresh.")
        append_warning(last, "failure class %s. %s%s" % (cls, hint, (" Evidence: " + evidence) if evidence else ""))
    by_reason = args.reason in ("timeout", "slot-timeout", "cancelled", "resume-refused", "slot-error", "cooloff", "arg-too-long")
    if final and not by_reason and capture in ("ok", "ok-report"):
        append_warning(last, "the CLI ended on an error after the report above was written: %s. Treat the report as"
                       " partial." % reg.terminal_message(terminal))
    elif cls == "usage_limit" and not by_reason and capture in ("ok", "ok-report"):
        append_warning(last, "the CLI ended on a usage limit after the report above was written: %s. Treat the"
                       " report as partial." % decision["evidence"])
    elif final == reg.UNCLASSIFIED and not by_reason:
        append_warning(last, "the CLI ended on an error: %s. Any report above is partial." % reg.terminal_message(terminal))
    if login_note:
        append_warning(last, "failure class auth_error, not a billing block: the %s login check says \"%s\". Ask the"
                       " user to re-login to %s themselves, then resume this session with --resume-id."
                       % (backend, login_note, backend))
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
        prefix = git_prefix(project) or ""
        changed = sorted(line for line in set((after or "").splitlines()) ^ set(read_text(before).splitlines())
                         if not handoff_line(line, prefix))
        if after is not None and changed:
            status["project_changed"] = changed
            others = [row for row in open_runs(0) if same_path(row.get("project"), status.get("project"))
                      and row.get("run") != str(run) and not row["_stale"]]
            who = ("Other spawns active on this project: %s." % "; ".join(
                "%s %s %s" % (row.get("backend"), row.get("model"), row.get("run")) for row in others[:5])
                if others else "Another writer in the same tree can cause this too.")
            append_warning(last, "this --read-only run changed git status in %s: %s. %s"
                           % (project, "; ".join(changed[:10]), who))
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


def pid_alive(row):
    """True or False when this machine can tell whether the run's spawn.sh lives, else None."""
    if row.get("host") != socket.gethostname() or row.get("os") != os_name():
        return None
    if os.name == "nt":
        if not isinstance(row.get("winpid"), int):
            return None  # an MSYS pid alone means nothing to native Python
        from supervise import win_process_alive
        return win_process_alive(row["winpid"])
    if not isinstance(row.get("pid"), int):
        return None
    try:
        os.kill(row["pid"], 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass
    return True


def pending_starts(rows):
    """Start rows with no end, by run dir. An attempt (run, started) with an end row anywhere in the
    ledger is closed, whatever the clocks did: after a backward clock correction the end sorts
    before its start, and a later start of the same run dir still replaces an earlier one."""
    closed = {attempt_key(row) for row in rows if row.get("event") == "end"}
    pending = {}
    for row in sorted(rows, key=lambda item: item["_epoch"]):
        if row.get("event") == "start":
            pending[row.get("run")] = row
        elif row.get("event") == "end":
            pending.pop(row.get("run"), None)
    return {run: row for run, row in pending.items() if attempt_key(row) not in closed}


def open_runs(days):
    """Ledger start rows with no end, oldest first; _stale when the process is gone or far past its budget."""
    rows = pending_starts(load_ledger(days))
    now = time.time()
    for row in rows.values():
        row["_stale"] = is_stale(row, now)
    return sorted(rows.values(), key=lambda item: item["_epoch"])


def run_budget(row):
    """Seconds a run may take before an unknown-liveness row counts as stale. Time queued for a slot
    is not run time: the row's slot_wait_max_s (DELEGATOR_SLOT_WAIT under a cap) is added."""
    def seconds(key):
        try:
            return max(0.0, float(row.get(key) or 0))
        except (TypeError, ValueError):
            return 0.0
    return (seconds("timeout_s") or DEFAULT_BUDGET) + seconds("slot_wait_max_s") + STALE_GRACE


def is_stale(row, now=None):
    """Liveness wins: a live process is running, a gone one stale. Age decides only when unknown."""
    alive = pid_alive(row)
    if alive is not None:
        return not alive
    return (now or time.time()) - row["_epoch"] > run_budget(row)


def cmd_active(args):
    print("\t".join(("started", "age_min", "state", "backend", "model", "host", "tag", "run")))
    for row in open_runs(args.days):
        print("\t".join((row.get("started", ""), "%.0f" % ((time.time() - row["_epoch"]) / 60),
                         "stale" if row["_stale"] else "running",
                         str(row.get("backend")), str(row.get("model")), str(row.get("host")),
                         str(row.get("tag") or "-"), str(row.get("run")))))
    return 0


def cmd_gc(args):
    """Close stale runs: an end row (cancelled, reason orphaned), and status.json if it still says running."""
    closed = 0
    if not ledger_on():
        print("0 stale run(s) closed")
        return 0
    state = state_dir()
    # One lock for the whole pass: merge an old install's late ends first, then decide from the
    # ledger as it is now, so a second collector (or a late legacy end) cannot close a run twice.
    with locked(state / "runs.lock"):
        _merge_legacy_locked(state)
        closed_now = closed_attempts(read_text(state / "runs.jsonl").splitlines())
        for row in open_runs(args.days):
            if not row["_stale"] or attempt_key(row) in closed_now:
                continue  # a live run, or an attempt that already has its end
            closed_now.add(attempt_key(row))
            record = {key: value for key, value in row.items() if not key.startswith("_")}
            record.update(event="end", state="finished", failure_class="cancelled", retryable=False,
                          reason="orphaned", supervise_reason="orphaned", ended=now_iso(), exit=None)
            record.pop("started_epoch", None)
            status_path = Path(str(row.get("run"))) / "status.json"
            try:
                status = json.loads(read_text(status_path))
                if isinstance(status, dict) and status.get("state") == "running" and status.get("started") == row.get("started"):
                    status.update({key: record[key] for key in ("state", "failure_class", "retryable", "reason",
                                                                "supervise_reason", "ended", "exit")})
                    status.pop("started_epoch", None)
                    write_json(status_path, status)
            except (ValueError, OSError):
                pass
            _append_locked(state, record)
            closed += 1
            print("closed\t%s\t%s\t%s" % (row.get("started", ""), row.get("backend"), row.get("run")))
    print("%d stale run(s) closed" % closed)
    return 0


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # run paths can hold any character; Windows pipes default to cp1252
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    start = sub.add_parser("start", help="spawn.sh only")
    for name in ("--run", "--backend", "--model", "--project"):
        start.add_argument(name, required=True)
    for name in ("--effort", "--resume-id", "--tag", "--loop"):
        start.add_argument(name, default="")
    start.add_argument("--round", type=int)
    start.add_argument("--pid", type=int)
    start.add_argument("--winpid", type=int, help="Windows pid of spawn.sh under Git Bash")
    start.add_argument("--timeout", type=int)
    start.add_argument("--slot-wait", type=int, help="the longest this run may queue for a concurrency slot")
    start.add_argument("--limit-retry", action="store_true")
    start.add_argument("--read-only", action="store_true")
    finish = sub.add_parser("finish", help="spawn.sh only")
    finish.add_argument("--run", required=True)
    finish.add_argument("--exit", type=int, required=True)
    finish.add_argument("--reason", default="", help="supervise.json reason: timeout, slot-timeout, cancelled")
    dec = sub.add_parser("decide", help="spawn.sh only: decide class, reset and wait once; writes decision.json")
    dec.add_argument("--run", required=True)
    dec.add_argument("--exit", type=int, required=True)
    dec.add_argument("--capture-exit", type=int, default=0, help="exit code of the session capture")
    dec.add_argument("--reason", default="")
    dec.add_argument("--backend", default="")
    for name in ("--resume", "--limit-retry", "--no-limit-wait"):
        dec.add_argument(name, action="store_true")
    left = sub.add_parser("cooloff-left", help="spawn.sh only: seconds until a cool-off ends, 0 if none")
    left.add_argument("--backend", required=True)
    left.add_argument("--model", required=True)
    for name, helptext in (("stats", "failure classes, durations and tokens"), ("loops", "rounds per --loop id"),
                           ("active", "spawns started but not finished"), ("gc", "close stale runs as cancelled")):
        view = sub.add_parser(name, help=helptext)
        view.add_argument("--days", type=float, default=0 if name in ("active", "gc") else 30)
        if name == "stats":
            view.add_argument("--by", choices=("backend", "model", "tag"), default="model")
    args = parser.parse_args()
    handler = {"start": cmd_start, "finish": cmd_finish, "stats": cmd_stats, "loops": cmd_loops,
               "active": cmd_active, "gc": cmd_gc,
               "decide": cmd_decide,
               "cooloff-left": lambda a: print(cooloff_left(a.backend, a.model)) or 0}[args.cmd]
    sys.exit(handler(args))


if __name__ == "__main__":
    main()
