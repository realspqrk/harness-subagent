#!/usr/bin/env python3
"""Run one CLI for spawn.sh so that its whole process tree ends with the run.

- Optional concurrency slot: an OS lock on one of N files, held only while the CLI runs.
  The OS drops the lock if this process dies, so a crash never leaks a slot.
- Optional wall clock (--timeout).
- Cancellation: when spawn.sh dies or this process gets SIGTERM/SIGINT/SIGHUP, the CLI tree
  is stopped. POSIX: the CLI leads a new session and gets killpg. Windows: the CLI sits in a
  Job Object with KILL_ON_JOB_CLOSE, so even a hard kill of this process ends the tree.

The CLI starts through exec_cli.sh under the same bash spawn.sh uses, with its argv in a
NUL-delimited file. Writes <run>/supervise.json. Exit: the CLI's code, 124 on timeout,
75 when no slot freed up in time, 143 when cancelled.
"""

import argparse
import json
import os
import random
import signal
import subprocess
import sys
import time
from pathlib import Path

SLOT_TIMEOUT_EXIT = 75
TIMEOUT_EXIT = 124
CANCEL_EXIT = 143
GRACE_SECONDS = 5
POLL = 0.2
WINDOWS = os.name == "nt"
sys.path.insert(0, str(Path(__file__).resolve().parent))

cancelled = []


def on_signal(signum, _frame):
    cancelled.append(signum)


# --- slots ---

def try_lock(path):
    """fd holding the slot, or None when another run holds it. Slot files are never deleted."""
    from runs import lock_fd
    fd = os.open(str(path), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        if lock_fd(fd, blocking=False):
            return fd
    except OSError:
        os.close(fd)
        raise  # The filesystem cannot lock: fail closed rather than run uncapped.
    os.close(fd)
    return None


def wait_previous_holder(owner, run, parent_alive, limit=120.0):
    """Hand-off order for a slot. The holder before us released the slot when its CLI exited,
    but spawn.sh records a cool-off only later, in runs.py finish (seconds later). Wait, at most
    two minutes so a crashed holder cannot block the slot for good, until that
    run's status.json says finished, so a limit it hit is on disk before we check."""
    previous = owner.read_text(encoding="utf-8").strip() if owner.exists() else ""
    if previous and previous != str(run):
        status = Path(previous) / "status.json"
        deadline = time.monotonic() + limit
        while time.monotonic() < deadline and not cancelled and parent_alive():
            if not status.parent.is_dir():
                break
            try:
                state = json.loads(status.read_text(encoding="utf-8"))
                if not isinstance(state, dict) or state.get("state") != "running":
                    break
            except (OSError, ValueError):
                pass
            time.sleep(POLL)
    # Claim the slot only after the hand-off: a waiter cancelled before this point must
    # leave the previous holder as the next waiter's dependency.
    if not cancelled and parent_alive():
        owner.write_text(str(run) + "\n", encoding="utf-8")


def acquire_slot(folder, count, wait_seconds, parent_alive, cooled=None):
    """Index and fd of a free slot, (None, None) after wait_seconds, or ("cooloff", None) as soon as
    cooled() says a cool-off began: a queued spawn learns of a limit without waiting out the queue."""
    folder.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + wait_seconds
    every = float(os.environ.get("DELEGATOR_COOLOFF_RECHECK") or 30)
    next_check = time.monotonic() + every
    while True:
        if cancelled or not parent_alive():
            return None, None
        if cooled is not None and time.monotonic() >= next_check:
            next_check = time.monotonic() + every
            if cooled():
                return "cooloff", None
        start = random.randrange(count)
        for step in range(count):
            index = (start + step) % count
            fd = try_lock(folder / ("slot-%d.lock" % index))
            if fd is not None:
                return index, fd
        if time.monotonic() >= deadline or cancelled or not parent_alive():
            return None, None
        time.sleep(random.uniform(0.2, 0.6))


def win_process_alive(pid):
    """True while a Windows process exists (a handle pins the process, so pid reuse cannot fool it)."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    process = k32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if not process:
        return False
    try:
        return k32.WaitForSingleObject(process, 0) != 0  # WAIT_OBJECT_0 means it has exited
    finally:
        k32.CloseHandle(process)


# --- Windows Job Object (ctypes, stdlib only) ---

class Job:
    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.ctypes = ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
        k32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        k32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
        k32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
        k32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        self.k32 = k32

        class Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class Io(ctypes.Structure):
            _fields_ = [(name, ctypes.c_uint64) for name in (
                "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

        class Extended(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", Io), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        self.Extended = Extended
        # Non-inheritable handle: no child can keep the job alive after we die.
        self.handle = k32.CreateJobObjectW(None, None)
        if not self.handle:
            raise OSError(ctypes.get_last_error(), "CreateJobObjectW")
        info = Extended()
        info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE, no breakaway
        if not k32.SetInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
            raise OSError(ctypes.get_last_error(), "SetInformationJobObject")

    def assign(self, pid):
        process = self.k32.OpenProcess(0x0100 | 0x0001, False, pid)  # PROCESS_SET_QUOTA | PROCESS_TERMINATE
        if not process:
            raise OSError(self.ctypes.get_last_error(), "OpenProcess")
        try:
            if not self.k32.AssignProcessToJobObject(self.handle, process):
                raise OSError(self.ctypes.get_last_error(), "AssignProcessToJobObject")
        finally:
            self.k32.CloseHandle(process)

    def terminate(self, code):
        self.k32.TerminateJobObject(self.handle, code)

    def release(self):
        """After a clean exit: let processes the CLI left behind (a vendor's shared background
        service, for one) outlive the job handle instead of dying with it."""
        info = self.Extended()
        self.k32.SetInformationJobObject(self.handle, 9, self.ctypes.byref(info), self.ctypes.sizeof(info))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run", required=True)
    parser.add_argument("--bash", required=True, help="the bash that runs exec_cli.sh (native path)")
    parser.add_argument("--shim", required=True)
    parser.add_argument("--argv", required=True, help="NUL-delimited argv of the CLI")
    parser.add_argument("--stdin", required=True, help="file for the CLI's stdin, empty for /dev/null")
    parser.add_argument("--stdout", required=True, help="file, or - to pass ours through")
    parser.add_argument("--stderr", required=True)
    parser.add_argument("--timeout", type=float, default=0)
    parser.add_argument("--slot-key", help="CLI name; slots live in <state>/slots/<key>/")
    parser.add_argument("--max", type=int, default=0)
    parser.add_argument("--slot-wait", type=float, default=3600)
    parser.add_argument("--cooloff-model", help="model id: re-check its cool-off once the slot is held")
    parser.add_argument("--parent-pid", type=int, action="append", default=[],
                        help="POSIX pid to watch: spawn.sh, and the outer spawn.sh of a limit-wait resume")
    parser.add_argument("--parent-winpid", type=int, action="append", default=[],
                        help="Windows pid to watch under Git Bash")
    args = parser.parse_args()

    run = Path(args.run)
    result = {"reason": "exit", "exit": None, "slot": None, "slot_wait_s": None, "tree": None}

    def finish(code):
        result["exit"] = code
        (run / "supervise.json").write_text(json.dumps(result) + "\n", encoding="utf-8")
        sys.exit(code)

    for name in ("SIGTERM", "SIGINT", "SIGHUP", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), on_signal)

    job = None
    if WINDOWS:
        try:
            job = Job()
        except OSError as exc:
            print("supervise.py: no Job Object (%s); stopping the tree falls back to taskkill /T" % exc,
                  file=sys.stderr)

    first_ppid = os.getppid()
    # spawn.sh's signal trap drops this file, then waits for us to stop the tree and write
    # supervise.json. On Windows a Git Bash signal cannot reach this native process.
    cancel_flag = run / "cancel.flag"

    def parent_alive():
        if cancel_flag.exists():
            return False
        if WINDOWS:
            return all(win_process_alive(pid) for pid in args.parent_winpid)
        if os.getppid() != first_ppid:
            return False
        for pid in args.parent_pid:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return False
            except OSError:
                pass
        return True

    slot_fd = None
    if args.slot_key and args.max > 0:
        from runs import state_dir, write_json
        began = time.monotonic()
        # Queue start on disk at once: a run cancelled while it queues still records its wait.
        slot_file = run / "slot.json"
        try:
            write_json(slot_file, {"queued_epoch": time.time(), "slot_wait_s": None})
        except OSError:
            pass
        folder = state_dir() / "slots" / args.slot_key
        cooled = None
        if args.cooloff_model:
            from runs import active_cooloff
            cooled = lambda: bool(active_cooloff(args.slot_key, args.cooloff_model)[1])  # noqa: E731
        try:
            result["slot"], slot_fd = acquire_slot(folder, args.max, args.slot_wait, parent_alive, cooled)
        except OSError as exc:
            print("supervise.py: cannot lock slot files in %s (%s); the cap cannot be enforced there."
                  " Point DELEGATOR_STATE at a local disk." % (folder, exc), file=sys.stderr)
            result["reason"] = "slot-error"
            finish(2)
        result["slot_wait_s"] = round(time.monotonic() - began, 1)
        try:
            write_json(slot_file, {"queued_epoch": time.time() - result["slot_wait_s"], "slot_wait_s": result["slot_wait_s"]})
        except OSError:
            pass
        if result["slot"] == "cooloff":
            result["slot"] = None
            result["reason"] = "cooloff"
            finish(SLOT_TIMEOUT_EXIT)
        if slot_fd is None:
            result["reason"] = "cancelled" if (cancelled or not parent_alive()) else "slot-timeout"
            finish(CANCEL_EXIT if result["reason"] == "cancelled" else SLOT_TIMEOUT_EXIT)
        # A run that held the slot before us may have hit a limit while we queued. Our
        # cool-off check in spawn.sh is older than that, so look again before launching.
        if args.cooloff_model:
            try:
                wait_previous_holder(folder / ("slot-%d.owner" % result["slot"]), run.resolve(), parent_alive)
            except OSError as exc:
                os.close(slot_fd)
                print("supervise.py: cannot use the slot owner file in %s (%s)" % (folder, exc), file=sys.stderr)
                result["reason"] = "slot-error"
                finish(2)
            from runs import active_cooloff
            if active_cooloff(args.slot_key, args.cooloff_model)[1]:
                os.close(slot_fd)
                result["reason"] = "cooloff"
                finish(SLOT_TIMEOUT_EXIT)

    if cancelled or not parent_alive():
        if slot_fd is not None:
            os.close(slot_fd)
        result["reason"] = "cancelled"
        finish(CANCEL_EXIT)
    stdout = None if args.stdout == "-" else open(args.stdout, "wb")
    stderr = open(args.stderr, "wb")
    popen = dict(stdin=subprocess.PIPE, stdout=stdout, stderr=stderr, close_fds=True)
    if not WINDOWS:
        popen["start_new_session"] = True  # own session and process group, no controlling tty
    proc = subprocess.Popen([args.bash, args.shim, args.argv, args.stdin], **popen)
    if job is not None:
        try:
            job.assign(proc.pid)
            result["tree"] = "job"
        except OSError as exc:
            job = None
            print("supervise.py: Job Object assignment failed (%s); falling back to taskkill /T" % exc,
                  file=sys.stderr)
    elif not WINDOWS:
        result["tree"] = "session"
    # The shim waits for this line, so no CLI process starts outside the job.
    if cancelled or not parent_alive():
        stop_early = True
    else:
        stop_early = False
        proc.stdin.write(b"go\n")
    proc.stdin.close()

    def stop_tree():
        if job is not None:
            job.terminate(1)
        elif WINDOWS:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
        else:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except OSError:
                return
            try:
                proc.wait(GRACE_SECONDS)
            except subprocess.TimeoutExpired:
                pass
            # The leader may be gone while a member ignores SIGTERM: kill the group regardless.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                pass

    deadline = time.monotonic() + args.timeout if args.timeout > 0 else None
    if stop_early:
        result["reason"] = "cancelled"  # the shim exits 143 on EOF; no CLI started
    while proc.poll() is None:
        if cancelled or not parent_alive():
            result["reason"] = "cancelled"
        elif deadline is not None and time.monotonic() >= deadline:
            result["reason"] = "timeout"
        if result["reason"] != "exit":
            stop_tree()
            proc.wait()
            break
        try:
            proc.wait(POLL)
        except subprocess.TimeoutExpired:
            pass
    if job is not None and result["reason"] == "exit":
        job.release()
    if slot_fd is not None:
        os.close(slot_fd)  # Released before spawn.sh can sleep for a usage-limit reset.
    code = proc.returncode
    if code is not None and code < 0:
        code = 128 - code  # killed by signal N: the shell's 128+N, as an unsupervised run reports it
    code = {"timeout": TIMEOUT_EXIT, "cancelled": CANCEL_EXIT}.get(result["reason"], code)
    finish(code)


if __name__ == "__main__":
    main()
