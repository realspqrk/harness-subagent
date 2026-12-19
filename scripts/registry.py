#!/usr/bin/env python3
"""Resolve model aliases, decide a usage-limit wait, and run health checks."""

import argparse
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# Renamed from harness-subagent (v0.9.0): an old HARNESS_SUBAGENT_X still works as DELEGATOR_X.
for _old in [k for k in os.environ if k.startswith("HARNESS_SUBAGENT_")]:
    os.environ.setdefault("DELEGATOR_" + _old[len("HARNESS_SUBAGENT_"):], os.environ[_old])
REGISTRY = json.loads((ROOT / "registry.json").read_text(encoding="utf-8"))
HARNESSES = REGISTRY["harnesses"]
# CLIs that are gone, by every name a user may pass: a clear message beats "unknown backend".
REMOVED = {name: "cursor was removed in 0.10: Cursor is now Grok Build, use --backend grok"
           for name in ("cursor", "cursor-agent")}
WAIT_LIMIT = int(REGISTRY["wait_limit_seconds"])
WAIT_BUFFER = int(os.environ.get("DELEGATOR_WAIT_BUFFER") or REGISTRY["wait_buffer_seconds"])
DOW = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


def die(msg):
    print(msg, file=sys.stderr)
    raise SystemExit(2)


def unknown_backend(name):
    die(REMOVED.get(name) or "unknown backend %r" % name)


def norm(text):
    return re.sub(r"\s+", " ", text.strip().casefold())


def model_record(backend, model_id):
    for rec in HARNESSES[backend]["models"]:
        if rec["id"] == model_id:
            return rec
    return None


def resolve(model, backend):
    key = norm(model)
    hits = []
    for name, spec in HARNESSES.items():
        if backend and name != backend:
            continue
        for rec in spec["models"]:
            names = [rec["id"], *rec.get("say", [])]
            if any(norm(item) == key for item in names):
                hits.append((name, rec["id"]))
    if len(hits) == 1:
        return hits[0]
    if len(hits) > 1:
        die("model %r matches more than one CLI" % model)
    # agy serves a plan-dependent catalog: listed ids get names and
    # effort checks, any other id passes through to the CLI.
    if backend and HARNESSES[backend].get("open_ids"):
        if re.fullmatch(r"[A-Za-z0-9._+-]+", model):
            return backend, model
        die("model %r is not a known id" % model)
    if backend:
        die("%s is not a %s model" % (model, backend))
    die("unknown model %r" % model)


def allowed_efforts(backend, model_id):
    spec = HARNESSES[backend]
    rec = model_record(backend, model_id)
    if rec is not None and "efforts" in rec:
        return rec["efforts"]
    if "efforts" in spec:
        return spec["efforts"]
    return None


def check_effort(backend, model_id, effort):
    if not re.fullmatch(r"[A-Za-z0-9._+-]+", effort):
        die("invalid effort")
    allowed = allowed_efforts(backend, model_id)
    if allowed is None:
        return
    if effort not in allowed:
        if not allowed:
            die("%s does not take --effort" % model_id)
        die("%s effort must be one of %s" % (model_id, ", ".join(allowed)))


def parse_stamp(text):
    """Naive local datetime from an ISO-like stamp, or None. A stamp with Z or an offset names an
    instant: it is converted to this host's local time, so a UTC container and a local desktop agree.
    A stamp without a zone is local wall time."""
    raw = text.strip().rstrip(".")
    zone = None
    if raw.endswith("Z"):
        raw, zone = raw[:-1], timezone.utc
    else:
        m = re.search(r"([+-])(\d{2}):?(\d{2})$", raw)
        if m:
            raw = raw[:m.start()]
            sign = 1 if m.group(1) == "+" else -1
            zone = timezone(sign * timedelta(hours=int(m.group(2)), minutes=int(m.group(3))))
    raw = re.sub(r"\.\d+$", "", raw).replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            stamp = datetime.strptime(raw, fmt)
        except ValueError:
            continue
        return stamp.replace(tzinfo=zone).astimezone().replace(tzinfo=None) if zone else stamp
    return None


def parse_now(text):
    if text is None:
        return datetime.now().astimezone().replace(tzinfo=None)
    now = parse_stamp(text)
    if now is None:
        die("invalid --now")
    return now


def parse_clock(hour, minute, ampm, dow, now):
    hour = int(hour)
    minute = int(minute)
    if ampm:
        mark = ampm.casefold()
        if mark == "pm" and hour != 12:
            hour += 12
        if mark == "am" and hour == 12:
            hour = 0
    if hour > 23 or minute > 59:
        return None
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if dow is not None:
        want = DOW[dow.casefold()[:3]]
        delta = (want - target.weekday()) % 7
        target = target + timedelta(days=delta)
        if target <= now:
            target = target + timedelta(days=7)
        return target
    if target <= now:
        target = target + timedelta(days=1)
    return target


CREDIT_SRC = (
    r"((insufficient|exhausted)[\s_:=-]+credits)"
    r"|(credits[\s_:=-]+((are|have been)\s+)?(insufficient|exhausted))"
    r"|(spend(ing)?[\s_-]+(limit|cap)[\s:=-]+((has been|is)\s+)?(reached|exceeded|exhausted))"
    r"|((exhausted|exceeded)[\s_:=-]+paid\s+quota)|(paid\s+quota[\s_:=-]+((has been|is)\s+)?(exhausted|exceeded))"
    r"|((^|[^\w])(http(/[\d.]+)?|http status|status([\s_-]+code)?|error)[\s:=]+402(?!\w))"
    r"|\(billing_error\)|billing\s+verification\s+failed"
    r"|((usage|credit|account)\s+balance[\s_:=-]+((is|has been)\s+)?(exhausted|depleted|insufficient))"
)
CREDIT_BLOCK = re.compile("(?i)" + CREDIT_SRC)
# Text that means "the vendor refused for quota or billing", never a report.
STATUS_429 = r"(?:^|[^\w])(?:http(?:/[\d.]+)?|http status|status(?:[\s_-]+code)?|error)[\s:=]+429(?!\d)"
LIMIT = re.compile(
    r"(?im)session limit|rate[\s_-]?limit|usage[\s_-]?limit|hit your (?:\w+[\s-])?limit|you.ve hit your"
    r"|(?:weekly|daily|monthly|hourly|\d+[\s-]?hour)\s+limit\s+(?:reached|exceeded|hit)"
    r"|" + STATUS_429 + r"|too many requests|resource_exhausted|\"error_code\"\s*:\s*429(?!\d)"
    r"|quota[\s_:=-]+(?:(?:has been|is)\s+)?(?:exhausted|exceeded|reached)"
    r"|(?:exhausted|exceeded)[\s_:=-]+(?:paid\s+)?quota"
    "|" + CREDIT_SRC
)
# Checked in this order, only when a run left no VERDICT. Classes from status.json.
FAILURE_PATTERNS = (
    # A vendor safety filter (codex 2026-12: "flagged for possible cybersecurity risk"). Matched on the
    # CLI's error streams only, never on the child's prose: a security review discusses such words.
    ("policy_refusal", re.compile(
        r"(?i)flagged for possible [\w -]{0,40}risk|content[_ ]policy[_ ]violation"
        r"|violat(?:es|ed|ion of) (?:our |the )?(?:usage|acceptable use) polic")),
    ("auth_error", re.compile(
        r"(?i)\bunauthenticated\b|\"error_code\"\s*:\s*401(?!\d)|\b401\b[^\n]{0,20}unauthori[sz]ed"
        r"|not (?:logged|signed) in|not authenticated|please (?:log|sign) ?in|(?:login|authentication) (?:required|expired|failed)"
        r"|(?:oauth|access) token (?:expired|revoked|invalid)")),
    ("permission_error", re.compile(
        r"(?i)cannot ask for approval|permission required: |approval required|not permitted in headless")),
    ("provider_error", re.compile(
        r"(?i)AGY_ERROR|\"error_code\"\s*:\s*5\d\d|(?:http(?:/[\d.]+)?|http status|status(?:[\s_-]+code)?|error)[\s:=]+5\d\d(?!\d)|overloaded"
        r"|internal server error|service unavailable|bad gateway")),
    ("transport_error", re.compile(
        r"(?i)ECONNRESET|ECONNREFUSED|ETIMEDOUT|ENOTFOUND|EAI_AGAIN|socket hang up|fetch failed"
        r"|network error|stream disconnected|connection (?:reset|refused|closed)")),
)
RETRYABLE = {"none": False, "usage_limit": True, "auth_error": False, "permission_error": False,
             "provider_error": True, "transport_error": True, "timeout": False, "slot_timeout": True, "cancelled": False, "setup_error": False,
             "policy_refusal": False, "no_verdict": False}


UNCLASSIFIED = "unclassified"  # terminal_class: the run ended on an error that no pattern names


def terminal_class(terminal):
    """The CLI's final error (turn.failed, thread.failed, an error result; terminal-error.log), three ways:
    None when the run did not end on an error; a failure class; or UNCLASSIFIED when it ended on an
    error that no pattern names (codex: "maximum context length exceeded"). A CLI retries a 429 and
    then ends on another failure: the error that ended the run decides, never an earlier retried one."""
    if not terminal or not terminal.strip():
        return None
    cls = classify("no-verdict", terminal)
    return UNCLASSIFIED if cls == "no_verdict" else cls


def terminal_message(terminal):
    """The final error as one line for a warning: its "message" when the CLI logged a JSON object."""
    line = (terminal or "").strip().splitlines()[-1:] or [""]
    try:
        data = json.loads(line[0])
    except ValueError:
        return line[0][:300]
    if isinstance(data, dict) and isinstance(data.get("message"), str):
        return data["message"][:300]
    return line[0][:300]


def terminal_text(terminal):
    """The final error's diagnostic text, one value per line: every string value of a JSON error, nested
    objects and lists included (message, details, error.message), never a key; a plain line as is.
    A pattern then matches within one value, never from one field into the next
    ({"model": "x", "message": "Conversation not found"} is no model refusal)."""
    out = []

    def walk(value):
        if isinstance(value, str):
            out.extend(part for part in value.splitlines() if part.strip())
        elif isinstance(value, dict):
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    for line in (terminal or "").splitlines():
        try:
            data = json.loads(line)
        except ValueError:
            data = None
        if isinstance(data, (dict, list)):
            walk(data)
        elif line.strip():
            out.append(line)
    return "\n".join(out)


def limit_lines(text):
    """The lines of one error that state the limit or its reset, joined: the evidence a cool-off quotes."""
    keep = [line.strip() for line in text.splitlines() if LIMIT.search(line) or RESET_HINT.search(line)]
    return " / ".join(keep)[:300]


def classify(capture_status, text, errors=True, terminal=""):
    """Map a finished run to one failure class. capture-status.txt stays the coarse token.

    errors=False: text includes the child's own prose, so a policy refusal is not read from it.
    terminal: the CLI's final error event. It wins over everything else, a VERDICT included (a report
    written before the run failed is partial); an unclassified one is no_verdict, never a limit."""
    final = terminal_class(terminal)
    if final == UNCLASSIFIED:
        return "no_verdict"
    if final:
        return final
    if capture_status in ("ok", "ok-report"):
        return "none"
    if capture_status == "usage-limit" or LIMIT.search(text):
        return "usage_limit"
    for name, pattern in FAILURE_PATTERNS:
        if name == "policy_refusal" and not errors:
            continue
        if pattern.search(text):
            return name
    return "no_verdict"


def evidence_line(cls, text):
    """First line that matched the class, for the parent's one-line hint."""
    pattern = LIMIT if cls == "usage_limit" else dict(FAILURE_PATTERNS).get(cls)
    if pattern is None:
        return ""
    for line in text.splitlines():
        if pattern.search(line):
            return line.strip()[:300]
    return ""


UNIT_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400}
UNIT = r"(\d+)[ \t]*(seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|s|m|h|d)(?![a-z])"
RELATIVE = re.compile(r"(?i)(?:resets|try again|retry)\s+in\s+")
# Separators stay on one line, so a following log line such as "429 Too Many Requests" is not read as a unit.
PART = re.compile(r"(?i)[ \t,]*(?:and[ \t]+)?" + UNIT)
UNKNOWN_PART = re.compile(r"(?i)[ \t,]*(?:and[ \t]+)?\d+[ \t]*[a-z]")
CLOCK = re.compile(
    r"(?i)(?:resets|try again at)\s+"
    r"(?:(mon(?:day)?|tue(?:sday)?|wed(?:nesday)?|thu(?:rsday)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?)\s+)?"
    r"(\d{1,2}):(\d{2})\s*(am|pm)?"
)
# Every form reset_seconds reads, for the evidence a cool-off quotes: "try again in 2h", "resets 3:45pm",
# "Try again at 18:40", "Try again at 2026-12-18T18:40", "Retry-After: 30".
RESET_HINT = re.compile(r"(?i)(?:resets|try again|retry)\s+in\s+|retry-after|\bresets?\b|\btry again at\b")


def relative_seconds(text, pos):
    # Sum "1h30m", "2 hours 5 minutes", "20 minutes and 10 seconds". A trailing unit we do not know makes the whole hint unusable.
    total, found = 0, False
    while True:
        part = PART.match(text, pos)
        if not part:
            break
        total += int(part.group(1)) * UNIT_SECONDS[part.group(2).casefold()[0]]
        found, pos = True, part.end()
    if not found:
        return 0
    if UNKNOWN_PART.match(text, pos):
        return None
    return total


def reset_seconds(text, now):
    """Seconds until the vendor's stated reset, or None when there is none to honour."""
    # A credit, spend, billing, or paid-quota block never resets on its own; a reset hint in it is not a reason to wait.
    if CREDIT_BLOCK.search(text):
        return None
    deltas = []
    for match in RELATIVE.finditer(text):
        seconds = relative_seconds(text, match.end())
        if seconds is None:
            return None
        if seconds:
            deltas.append(float(seconds))
    for match in re.finditer(r"Retry-After:\s*(\d+)", text, re.I):
        deltas.append(float(match.group(1)))
    for match in re.finditer(
        r"(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)",
        text,
    ):
        stamp = parse_stamp(match.group(1))
        if stamp is not None:
            deltas.append((stamp - now).total_seconds())
    for match in CLOCK.finditer(text):
        start = match.start()
        window = text[max(0, start - 12): match.end()]
        if re.search(r"\d{4}-\d{2}-\d{2}[T ]\d{1,2}:\d{2}", window):
            continue
        target = parse_clock(match.group(2), match.group(3), match.group(4), match.group(1), now)
        if target is not None:
            deltas.append((target - now).total_seconds())
    future = [item for item in deltas if item > 0]
    return min(future) if future else None


def limit_text(text, terminal, now=None):
    """The text whose reset counts. When the run ended on a limit error (terminal-error.log), that error
    alone: the CLI already spent the delays of the 429s it retried before it ("try again in 1s"), so
    they say nothing about the final limit's reset. A final limit that states no reset means no wait
    and no cool-off, never an earlier retry's delay. Without a final limit event: all of the text."""
    if terminal_class(terminal) == "usage_limit":
        return terminal
    return text


def limit_decision(text, now):
    seconds = reset_seconds(text, now)
    if seconds is None:
        return "stop"
    seconds = math.ceil(seconds) + WAIT_BUFFER
    if seconds > WAIT_LIMIT:
        return "stop"
    return "wait %d" % seconds


REASON_CLASS = {"timeout": "timeout", "slot-timeout": "slot_timeout", "cancelled": "cancelled",
                "resume-refused": "setup_error", "slot-error": "setup_error", "arg-too-long": "setup_error", "cooloff": "usage_limit"}
# stdout.md of these CLIs is the model's last message (codex -o, agy's response), never a CLI message.
PROSE_STDOUT = ("codex", "agy")
# A line in which the CLI says it goes on by itself: the error on it (and before it) was retried.
RETRY_NOTE = re.compile(r"(?i)\bretrying\b|\bwill retry\b|\breconnecting\b|\b(?:retry|attempt)\s+#?\d+\s*(?:/|of)\s*\d+")
ERROR_LINE = re.compile(r"(?i)^\W*(?:error|fatal|panic(?:ked)?|exception|traceback)\b")


def unresolved_limit(stream):
    """The limit one error stream (stderr.log, provider-errors.log) ended on, as text: its limit lines
    and what follows them. "" when the stream holds no limit, or only limits the CLI got past: a line
    that announces a retry closes every limit up to it, and so does a later line that reports another
    error (a named failure class, or a line that starts with error, fatal, panic, exception) and
    states no reset of its own."""
    lines = [line for line in stream.splitlines() if line.strip()]
    start = None
    for index, line in enumerate(lines):
        if RETRY_NOTE.search(line):
            start = None
        elif LIMIT.search(line):
            if start is None:
                start = index
        elif (start is not None and not RESET_HINT.search(line)
              and (ERROR_LINE.search(line) or any(rx.search(line) for _, rx in FAILURE_PATTERNS))):
            start = None
    return "\n".join(lines[start:]) if start is not None else ""


def run_decision(inp, now=None, now_epoch=None):
    """The one decision about a finished launch: its failure class, whether a usage limit has a reset,
    and whether spawn.sh waits and resumes. runs.py decide calls it once, after the CLI exited and
    before spawn.sh rewrites last.md or capture-status.txt, and saves the result as decision.json.
    spawn.sh's diagnostic rewrite, its wait guard and runs.py finish read that file. None of them
    classifies again.

    Invariants:
     1. One snapshot. inp is read once: exit code, capture token, final error event, error streams,
        turn outcome, session files, flags. A later rewrite of last.md or capture-status.txt changes
        nothing here.
     2. The final error event (terminal-error.log) decides alone: class, reset and evidence. A safety
        refusal or an error no pattern names is never a limit, whatever the CLI retried before it.
     3. Without a final error event, a reset comes only from the unresolved limit of an error stream
        (unresolved_limit): never from a limit the CLI retried, never from one that another error
        followed, never from any error of a turn that then completed.
     4. Report prose is never a source of a reset. report.md and last.md are never read. stdout.md
        counts only when no VERDICT was saved, the CLI prints its own messages there (not codex or
        agy, whose stdout.md is the model's last message) and the error streams name no limit.
     5. A limit without a reset: no wait, no cool-off, not retryable. A credit, spend or billing block
        has no reset. A grok limit without a reset that two login checks called a login problem is
        auth_error.
     6. A stated reset is the cool-off, also when no wait follows (10 below).
     7. A saved VERDICT masks no final error event, and on a nonzero exit neither a safety refusal
        nor an unresolved limit in the error streams (3): the report stays and is partial. With
        exit 0, or after a completed turn, the VERDICT stands.
     8. A nonzero exit on --resume-id with no limit report: the "exact resume failed" diagnostic
        replaces the report (rewrite resume-failed) unless the run ended on a safety refusal or a
        final limit event. The class is then read from the error streams, the VERDICT set aside.
     9. A failed session capture replaces a report (rewrite capture-failed) or is added to a limit
        report (capture-warning). It never removes a limit's cool-off.
    10. wait_eligible needs all of: class usage_limit, a reset within the 24 h budget, a session capture
        that worked, session-id and session.json, a CLI that ended by itself, no --limit-retry (a
        second limit stops) and no --no-limit-wait. It needs neither the capture token usage-limit
        nor a final error event: a limit on stderr alone, on an explicit resume, waits too.
    11. A run spawn.sh or the supervisor ended (timeout, cancel, slot, cool-off, refused resume) has the
        class of that reason: no reset, no wait.
    """
    if now is None:
        now = datetime.now().astimezone().replace(tzinfo=None)
    if now_epoch is None:
        now_epoch = datetime.now().timestamp()
    exit_code = inp.get("exit") or 0
    capture = inp.get("capture") or ""
    reason = inp.get("reason") or ""
    backend = inp.get("backend") or ""
    terminal = inp.get("terminal") or ""
    stderr, provider = inp.get("stderr") or "", inp.get("provider_errors") or ""
    errors = stderr + "\n" + provider
    verdict = capture in ("ok", "ok-report")
    # The CLI's own words on stdout, never a report (4).
    cli_stdout = "" if verdict or backend in PROSE_STDOUT else (inp.get("stdout") or "")
    final = terminal_class(terminal)
    capture_failed = bool(inp.get("capture_exit"))
    by_reason = REASON_CLASS.get(reason)

    def class_for(token):
        cls = classify(token, errors, terminal=terminal)
        if cls == "no_verdict" and final is None and cli_stdout:
            cls = classify(token, cli_stdout + "\n" + errors, errors=False)
        if cls == "none" and exit_code != 0 and dict(FAILURE_PATTERNS)["policy_refusal"].search(errors):
            cls = "policy_refusal"  # the CLI refused mid-run; a report it left is partial (7)
        return cls

    rewrite = ""
    if not by_reason:
        if capture_failed:
            rewrite = "capture-warning" if capture == "usage-limit" else "capture-failed"
        elif (inp.get("resume") and exit_code != 0 and capture != "usage-limit"
              and class_for(capture) not in ("policy_refusal", "usage_limit")):
            rewrite = "resume-failed"
    cls = by_reason or class_for("no-verdict" if rewrite in ("capture-failed", "resume-failed") else capture)
    if (cls == "none" and exit_code != 0 and not inp.get("turn_completed")
            and (unresolved_limit(stderr) or unresolved_limit(provider))):
        cls = "usage_limit"  # the report was written, then the CLI ran out of quota (7)

    retryable = RETRYABLE[cls]
    seconds, evidence, source, login_note = None, "", "", ""
    if cls == "usage_limit" and not by_reason:
        diagnostic = ""
        if final == "usage_limit":
            diagnostic, source = terminal, "terminal-error.log"
            evidence = limit_lines(terminal_text(terminal)) or terminal_message(terminal)
        else:
            found = [] if inp.get("turn_completed") else [
                (name, unresolved_limit(text)) for name, text in (("stderr.log", stderr), ("provider-errors.log", provider))]
            found = [(name, text) for name, text in found if text]
            if found:
                diagnostic = "\n".join(text for _, text in found)
                source = "+".join(name for name, _ in found)
            elif not LIMIT.search(errors) and LIMIT.search(cli_stdout):
                diagnostic, source = cli_stdout, "stdout.md"
            evidence = ((limit_lines(diagnostic) if found else "") or evidence_line(cls, diagnostic)
                        or evidence_line(cls, errors) or evidence_line(cls, cli_stdout))
        seconds = reset_seconds(diagnostic, now) if diagnostic else None
        if seconds is None and inp.get("login_confirmed"):
            # Grok answered a stale login with "402 ... balance exhausted" (2026-12). spawn.sh writes
            # login-confirmed.txt only after two completed login checks both said not authenticated.
            cls, retryable = "auth_error", False
            login_note = (evidence_line("auth_error", inp.get("login_check") or "") or "not authenticated")[:200]
        elif seconds is None:
            retryable = False  # a billing block or no stated reset: only the user can unblock it (5)
    # agy states retryability itself in AGY_ERROR {"retryable": ...}.
    agy = re.search(r'AGY_ERROR:?\s*(\{.*\})', errors)
    if agy and cls in ("provider_error", "transport_error"):
        try:
            retryable = bool(json.loads(agy.group(1)).get("retryable", retryable))
        except (ValueError, AttributeError):
            pass

    wait_seconds, no_wait = None, ""
    if cls != "usage_limit" or by_reason:
        no_wait = "not a usage limit"
    elif seconds is None:
        no_wait = "no stated reset"
    else:
        wait_seconds = math.ceil(seconds) + WAIT_BUFFER
        if wait_seconds > WAIT_LIMIT:
            no_wait = "reset beyond the wait budget"
        elif inp.get("limit_retry"):
            no_wait = "second limit"
        elif inp.get("no_limit_wait"):
            no_wait = "--no-limit-wait"
        elif capture_failed:
            no_wait = "session capture failed"
        elif reason not in ("", "exit"):
            no_wait = "stopped: " + reason
        elif not inp.get("has_session"):
            no_wait = "no saved session"
    return {
        "class": cls, "retryable": retryable,
        "reset_epoch": None if seconds is None or cls != "usage_limit" else now_epoch + seconds,
        "evidence": evidence if cls == "usage_limit" else "", "source": source,
        "wait_eligible": not no_wait, "wait_seconds": wait_seconds if not no_wait else None, "no_wait": no_wait,
        "rewrite": rewrite, "login_note": login_note,
        "inputs": {key: inp.get(key) for key in (
            "exit", "capture_exit", "reason", "capture", "backend", "resume", "limit_retry", "no_limit_wait",
            "turn_completed", "has_session", "login_confirmed")},
    }


def kill_tree(proc):
    if os.name == "nt":
        taskkill = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "taskkill.exe")
        try:
            subprocess.run([taskkill, "/F", "/T", "/PID", str(proc.pid)], capture_output=True, timeout=15)
        except (OSError, subprocess.TimeoutExpired):
            pass
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        proc.kill()
        proc.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        pass


def run_bounded(argv, timeout, cwd=None, env=None):
    """Run argv with a hard wall clock. Output goes to temp files, not pipes: on Windows,
    subprocess.run(capture_output=True, timeout=...) still waits for a grandchild that holds the
    pipes after a killed npm or .cmd shim. The whole tree is killed at the deadline.
    status: ok, timeout, error."""
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        extra = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
        try:
            proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=out, stderr=err, cwd=cwd, env=env, **extra)
        except OSError as exc:
            return {"status": "error", "code": None, "out": "", "err": str(exc)}
        try:
            code, status = proc.wait(timeout=timeout), "ok"
        except subprocess.TimeoutExpired:
            kill_tree(proc)
            code, status = None, "timeout"
        out.seek(0)
        err.seek(0)
        return {"status": status, "code": code, "out": out.read().decode("utf-8", "replace"),
                "err": err.read().decode("utf-8", "replace")}


def run_checked(argv, timeout):
    """(code, stdout, stderr) through run_bounded. code None when it did not start or timed out: its
    partial output is incomplete evidence (a hung `agy models` that printed "Not authenticated" first)."""
    result = run_bounded(argv, timeout)
    if result["status"] != "ok":
        return None, result["out"], result["err"] or ("timed out after %ss" % timeout)
    return result["code"], result["out"], result["err"]


T_LOGIN = 120  # seconds for one login check


def check_login(binary, spec):
    """Return (state, text): text is the login command's output, for plan detection."""
    code, out, err = run_checked([binary, *spec["auth"]], T_LOGIN)
    text = out + "\n" + err
    if code is None:
        return "login-unknown", text  # a timeout never counts as logged out
    expect = (spec.get("auth_expect") or "").casefold()
    if expect:
        low = text.casefold()
        found = expect in low and ("not " + expect) not in low
        return ("logged-in" if code == 0 and found else "not-logged-in"), text
    return ("logged-in" if code == 0 else "not-logged-in"), text


def probe(name, spec):
    """One CLI: {state, version, login, login_text, binary}. state: ok, missing, broken, not-logged-in,
    or login-unknown (a configured login check that timed out or did not start, twice: route.py still
    routes to it, plain health fails on it)."""
    binary = shutil.which(spec["bin"])
    if not binary:
        return {"state": "missing", "version": "missing", "login": "-", "login_text": "", "binary": None}
    version = "present"
    if spec.get("version"):
        code, out, err = run_checked([binary, *spec["version"]], 30)
        if code != 0:
            # Binary cannot start (e.g. a Windows npm shim reached from WSL); a login check would mislead.
            return {"state": "broken", "version": "broken", "login": "-", "login_text": "", "binary": binary}
        version = (out or err).strip().splitlines()[0] if (out or err).strip() else "ok"
    login, text = "login-unknown", ""
    if spec.get("auth"):
        login, text = check_login(binary, spec)
        if login != "logged-in":
            # The first call after token expiry can report logged out while it silently refreshes (grok).
            login, text = check_login(binary, spec)
    state = {"not-logged-in": "not-logged-in", "login-unknown": "login-unknown"}.get(login, "ok") if spec.get("auth") else "ok"
    return {"state": state, "version": version, "login": login, "login_text": text, "binary": binary}


def health(do_update):
    failed = False
    for name, spec in HARNESSES.items():
        info = probe(name, spec)
        if info["state"] in ("missing", "broken"):
            print("%s\t%s\t-\t-" % (name, info["state"]))
            failed = True
            continue
        if info["state"] != "ok":
            failed = True
        updated = "-"
        if do_update and spec.get("update"):
            code, out, err = run_checked([info["binary"], *spec["update"]], 300)
            updated = "updated" if code == 0 else "update-failed"
            if code != 0:
                failed = True
        print("%s\t%s\t%s\t%s" % (name, info["version"], info["login"], updated))
    raise SystemExit(1 if failed else 0)


def read_optional(name):
    """A file's text, "" when no name was given or it does not exist."""
    if not name or not Path(name).is_file():
        return ""
    return Path(name).read_text(encoding="utf-8", errors="replace")


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # file names go back to spawn.sh, which reads UTF-8
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)

    res = sub.add_parser("resolve")
    res.add_argument("--model", required=True)
    res.add_argument("--backend")

    eff = sub.add_parser("check-effort")
    eff.add_argument("--backend", required=True)
    eff.add_argument("--model", required=True)
    eff.add_argument("--effort", required=True)

    lim = sub.add_parser("limit")
    lim.add_argument("--now")
    lim.add_argument("--terminal", help="the CLI's final error: its reset wins over earlier retried ones")
    lim.add_argument("files", nargs="*")

    evi = sub.add_parser("limit-evidence")
    evi.add_argument("--prose", help="the child's own output: evidence only if the error streams show no other failure")
    evi.add_argument("--terminal", help="the CLI's final error: a non-limit failure there means no limit evidence")
    evi.add_argument("files", nargs="*")

    fcl = sub.add_parser("failure-class", help="class of the CLI's own error streams (stderr, error events)")
    fcl.add_argument("--terminal", help="the CLI's final error, which outranks earlier errors")
    fcl.add_argument("files", nargs="*")

    hea = sub.add_parser("health")
    hea.add_argument("--update", action="store_true")
    # Per-project readiness (readiness.py): do the CLIs work as delegation targets here?
    hea.add_argument("--project")
    hea.add_argument("--live", action="store_true")
    hea.add_argument("--trust-project", action="store_true")
    hea.add_argument("--task", action="append", default=[])
    hea.add_argument("--self", dest="self_vendor")
    hea.add_argument("--json", action="store_true")

    args = parser.parse_args()
    if args.cmd == "resolve":
        if args.backend and args.backend not in HARNESSES:
            unknown_backend(args.backend)
        backend, model_id = resolve(args.model, args.backend)
        print(backend)
        print(model_id)
        return
    if args.cmd == "check-effort":
        if args.backend not in HARNESSES:
            unknown_backend(args.backend)
        check_effort(args.backend, args.model, args.effort)
        return
    if args.cmd == "limit":
        chunks = []
        for name in args.files:
            path = Path(name)
            if path.is_file():
                chunks.append(path.read_text(encoding="utf-8", errors="replace"))
        if not chunks and not sys.stdin.isatty():
            chunks.append(sys.stdin.read())
        now = parse_now(args.now)
        print(limit_decision(limit_text("\n".join(chunks), read_optional(args.terminal), now), now))
        return
    if args.cmd == "limit-evidence":
        # Print each file that holds limit or billing text; spawn.sh quotes them as evidence.
        final = terminal_class(read_optional(args.terminal))
        if final and final != "usage_limit":
            return  # the run ended on another failure; an earlier retried limit is not its result
        texts = {}
        for name in args.files:
            texts[name] = read_optional(name)
        # A report that discusses rate limits is not a limit when stderr names another failure.
        other_failure = any(not LIMIT.search(text) and any(rx.search(text) for _, rx in FAILURE_PATTERNS)
                            for name, text in texts.items() if name != args.prose)
        for name, text in texts.items():
            if name == args.prose and other_failure:
                continue
            if LIMIT.search(text):
                print(name)
        return
    if args.cmd == "failure-class":
        print(classify("no-verdict", "\n".join(read_optional(name) for name in args.files),
                       terminal=read_optional(args.terminal)))
        return
    if args.cmd == "health":
        if args.project is None and (args.live or args.trust_project or args.task or args.self_vendor or args.json):
            die("health: --live, --trust-project, --task, --self and --json need --project")
        if args.project is not None:
            if args.update:
                die("health: run --update on its own, without --project")
            import readiness
            raise SystemExit(readiness.run(args))
        health(args.update)


if __name__ == "__main__":
    main()
