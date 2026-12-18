#!/usr/bin/env python3
"""health.sh --project (readiness.py): static checks against stub CLIs on PATH, and --live
classification from fake spawn results. No vendor CLI, login or model turn is used."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ["DELEGATOR_STATE"] = tempfile.mkdtemp(prefix="dlg-hstate-")  # never the user's real state
import readiness  # noqa: E402
import route  # noqa: E402
import runs  # noqa: E402

STUB = r'''
import json, os, sys, time
cli, args = sys.argv[1], sys.argv[2:]
def env(key, default=""):
    return os.environ.get("STUB_%s_%s" % (cli.upper().replace("-", "_"), key)) or default
if args[:1] == ["--version"]:
    print(cli + " 9.9.9")
    sys.exit(0)
login = env("LOGIN", "in")
def answer(logged_in, logged_out, out_code=1):
    if login == "sleep":
        time.sleep(30)
    if login == "garbage":
        print("@@@ ???")
        sys.exit(3)
    if login == "out":
        print(logged_out)
        sys.exit(out_code)
    print(logged_in)
    sys.exit(0)
if cli == "claude" and args == ["auth", "status"]:
    answer(json.dumps({"loggedIn": True, "authMethod": "claude.ai", "subscriptionType": "max"}), json.dumps({"loggedIn": False}))
if cli == "codex" and args == ["login", "status"]:
    answer("Logged in using ChatGPT", "Not logged in")
if cli == "cursor-agent" and args == ["status"]:
    answer("Logged in as someone", "Not logged in")
if cli == "grok" and args == ["models"]:
    answer("You are logged in with grok.com.\n  * grok-4.7 (default)", "You are not logged in. Run grok login.", 0)
if cli == "grok" and args == ["inspect", "--json"]:
    print(json.dumps({"cwd": os.getcwd(), "projectTrusted": json.loads(env("TRUSTED", "true")), "projectInstructions": []}))
    sys.exit(0)
if cli == "agy" and args == ["models"]:
    print(env("MODELS", "gemini-4-neon  Gemini 4 Neon\ngemini-helium  Gemini Helium\ngemini-4-carbon  Gemini 4 Carbon"))
    sys.exit(0)
if cli == "agy" and args == ["usage", "--json"]:
    text = env("USAGE")
    print(text)
    sys.exit(0 if text else 1)
if cli == "muse" and args == ["usage", "--json"]:
    print(env("USAGE", json.dumps({"allowance": {"plan": "x"}, "reason": None, "schemaVersion": 1})))
    sys.exit(0)
sys.exit(0)
'''
CLIS = ("claude", "codex", "grok", "agy", "cursor-agent", "muse")


def make_stubs(names=CLIS, cmd_only=()):
    """One stub per CLI: an extensionless shell shim (what Git Bash and POSIX run) and, on Windows,
    NAME.cmd (what Python's which() finds), like an npm install. cmd_only: no shell shim."""
    folder = Path(tempfile.mkdtemp(prefix="dlg-stubs-"))
    (folder / "stub_cli.py").write_bytes(STUB.encode("utf-8"))
    py, stub = Path(sys.executable).as_posix(), (folder / "stub_cli.py").as_posix()
    for name in names:
        if name not in cmd_only:
            shim = folder / name
            shim.write_bytes(('#!/bin/sh\nexec "%s" "%s" %s "$@"\n' % (py, stub, name)).encode("utf-8"))
            shim.chmod(0o755)
        if os.name == "nt":
            (folder / (name + ".cmd")).write_bytes(('@"%s" "%s" %s %%*\r\n' % (sys.executable, stub, name)).encode("utf-8"))
    return folder


def usage_json(gemini_fraction, reset_in=3600):
    reset = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + reset_in))
    return json.dumps({"command": {"data": {"groups": [
        {"name": "Gemini Models", "buckets": [{"window": "5h", "remaining_fraction": gemini_fraction, "reset_time": reset}]},
        {"name": "Claude and GPT models", "buckets": [{"window": "5h", "remaining_fraction": 1.0, "reset_time": reset}]}]}}})


class Health(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dlg-health-")).resolve()  # macOS /var -> /private/var
        self.state = self.tmp / "state"
        self.stubs = make_stubs()
        self.project = self.tmp / "proj"
        self.project.mkdir()
        self.git(self.project, "init", "-q")
        git_dir = os.path.dirname(shutil.which("git"))
        self.env = {"PATH": os.pathsep.join([str(self.stubs), git_dir]), "DELEGATOR_STATE": str(self.state),
                    "DELEGATOR_CONFIG": str(self.tmp / "config.json")}
        for key in [k for k in os.environ if k.startswith("STUB_") or k in ("DELEGATOR_RUN", "HARNESS_SUBAGENT_RUN")]:
            self.env[key] = ""

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        shutil.rmtree(self.stubs, ignore_errors=True)

    @staticmethod
    def git(where, *args):
        subprocess.run(["git", "-C", str(where), *args], check=True, capture_output=True)

    def config(self, data):
        (self.tmp / "config.json").write_text(json.dumps(data), encoding="utf-8")

    def check(self, live=False, **kw):
        env = dict(self.env, **kw.pop("env", {}))
        with unittest.mock.patch.dict(os.environ, env):
            return readiness.check(self.project, live=live, **kw)

    def findings(self, report, cli=None, check=None):
        found = report["clis"][cli]["findings"] if cli else report["repo"] + [f for e in report["routing"] for f in e["findings"]]
        return [f for f in found if check is None or f["check"] == check]

    def routed(self, report, task):
        return next(e for e in report["routing"] if e["task"] == task)

    # --- static ---

    def test_all_good_is_exit_0_and_writes_nothing(self):
        before = sorted(p.name for p in self.project.iterdir())
        report, code = self.check()
        self.assertEqual(code, 0, readiness.render(report))
        for cli in ("claude", "codex", "grok", "agy", "muse"):
            self.assertEqual(report["clis"][cli]["status"], "ok", (cli, report["clis"][cli]["findings"]))
        self.assertEqual(report["clis"]["claude"]["plan"], "subscription:max")
        self.assertEqual(sorted(p.name for p in self.project.iterdir()), before)
        self.assertFalse((self.state / "detect.json").exists(), "a static check must not write route.py's scan cache")
        self.assertIn("exit 0", readiness.render(report))

    def test_logged_out_vs_inconclusive(self):
        report, code = self.check(env={"STUB_CODEX_LOGIN": "out"})
        row = report["clis"]["codex"]
        self.assertEqual((row["status"], row["login"]), ("blocked", "logged-out"))
        self.assertIn("codex login", readiness.fix_for(row["findings"]))
        self.assertNotEqual(self.routed(report, "implement")["pick_cli"], "codex")  # route.py skips it
        self.assertEqual(code, 0)
        # Unparsable output is not "logged out": the pick stands, but readiness is unproven.
        report, code = self.check(env={"STUB_CODEX_LOGIN": "garbage"})
        self.assertEqual((report["clis"]["codex"]["status"], report["clis"]["codex"]["login"]), ("inconclusive", "inconclusive"))
        self.assertEqual(self.routed(report, "implement")["pick_cli"], "codex")
        self.assertEqual(code, 3)

    def test_login_timeout_is_inconclusive_and_bounded(self):
        started = time.time()
        with unittest.mock.patch.object(readiness, "T_LOGIN", 2):
            report, code = self.check(env={"STUB_CODEX_LOGIN": "sleep"})
        self.assertLess(time.time() - started, 25, "a hung login check must be killed at its timeout")
        self.assertEqual(report["clis"]["codex"]["login"], "inconclusive")
        self.assertIn("timed out", self.findings(report, "codex", "login")[0]["reason"])
        self.assertEqual(code, 3)

    def test_grok_logged_out_wording(self):
        report, _ = self.check(env={"STUB_GROK_LOGIN": "out"})
        self.assertEqual(report["clis"]["grok"]["login"], "logged-out")
        self.assertIn("grok login", readiness.fix_for(report["clis"]["grok"]["findings"]))

    def test_untrusted_grok_skips_agents_md(self):
        (self.project / "AGENTS.md").write_text("# Project rules\nUse tabs.\n", encoding="utf-8")
        report, _ = self.check(env={"STUB_GROK_TRUSTED": "false"})
        grok = report["clis"]["grok"]
        self.assertEqual((grok["trust"], grok["status"], grok["rules"]), ("untrusted", "degraded", "skipped (untrusted)"))
        warn = self.findings(report, "grok", "rules")[0]
        self.assertIn("AGENTS.md", warn["reason"])
        self.assertIn("--trust-project", warn["remedy"])
        self.assertIn("--trust-project", self.findings(report, "muse", "rules")[0]["remedy"])
        report, _ = self.check(env={"STUB_GROK_TRUSTED": "true"})
        self.assertEqual(self.findings(report, "grok", "rules"), [])
        self.assertEqual(report["clis"]["grok"]["trust"], "trusted")

    def test_claude_md_above_shadows_agents_md_and_ask_rules(self):
        (self.project / "CLAUDE.md").write_text("# Top\n**Ask before installing new software.**\n", encoding="utf-8")
        sub = self.project / "app"
        sub.mkdir()
        (sub / "AGENTS.md").write_text("Agent rules\n", encoding="utf-8")
        with unittest.mock.patch.dict(os.environ, self.env):
            report, _ = readiness.check(sub)
        warn = self.findings(report, "claude", "rules")
        self.assertEqual(len(warn), 1)
        self.assertIn("../CLAUDE.md", warn[0]["reason"])
        self.assertEqual(report["clis"]["claude"]["rules"], "AGENTS.md not read")
        ask = [f for f in report["repo"] if f["check"] == "ask-rules"]
        self.assertTrue(ask and "../CLAUDE.md:2" in ask[0]["reason"], report["repo"])
        listed = next(f for f in report["repo"] if f["check"] == "rules")["reason"]
        self.assertIn("AGENTS.md", listed)
        self.assertNotIn(str(self.project), listed, "rule files are listed by relative path")
        # An @AGENTS.md import in CLAUDE.md makes Claude read it.
        (self.project / "CLAUDE.md").write_text("# Top\nSee @AGENTS.md\n", encoding="utf-8")
        with unittest.mock.patch.dict(os.environ, self.env):
            report, _ = readiness.check(sub)
        self.assertEqual(self.findings(report, "claude", "rules"), [])

    def test_stale_handoff_and_no_git(self):
        (self.project / ".delegate-brief-0f3a.md").write_text("x", encoding="utf-8")
        report, _ = self.check()
        stale = [f for f in report["repo"] if f["check"] == "handoff"]
        self.assertEqual(stale[0]["severity"], "warn")
        self.assertIn(".delegate-brief-0f3a.md", stale[0]["reason"])
        plain = self.tmp / "plain"
        plain.mkdir()
        with unittest.mock.patch.dict(os.environ, self.env):
            report, _ = readiness.check(plain)
        git = next(f for f in report["repo"] if f["check"] == "git")
        self.assertEqual(git["severity"], "warn")
        self.assertIn("--read-only", git["reason"])

    def test_agy_quota_below_near_limit(self):
        report, _ = self.check(env={"STUB_AGY_USAGE": usage_json(0.04)})
        agy = report["clis"]["agy"]
        # route.py skips only the Gemini picks; agy's Claude and GPT models still route (review finding 17).
        self.assertEqual(agy["status"], "degraded")
        quota = self.findings(report, "agy", "quota")
        self.assertTrue(quota and "4% left" in quota[0]["remedy"] and quota[0]["severity"] == "warn", quota)
        self.assertIn("Gemini 4%", agy["quota"])
        self.assertNotEqual(self.routed(report, "research")["pick_cli"], "agy")
        (self.state / "agy-usage.json").unlink()  # route.quota() keeps a reading for 10 minutes
        report, _ = self.check(env={"STUB_AGY_USAGE": usage_json(0.15)})
        self.assertEqual(report["clis"]["agy"]["status"], "degraded")  # enough for a few runs, not a fan-out

    def test_gemini_quota_block_spares_agy_claude_pick(self):
        # Review finding 17: a 1% Gemini quota must not block a configured agy Claude pick.
        self.config({"routes": {"review": ["agy claude-opus-5-5[high]"]}})
        report, code = self.check(tasks=["review"], env={
            "STUB_AGY_USAGE": usage_json(0.01),
            "STUB_AGY_MODELS": "gemini-4-neon  Neon\ngemini-helium  Helium\nclaude-opus-5-5  Claude Opus 5.5"})
        review = self.routed(report, "review")
        self.assertEqual(review["pick_cli"], "agy", review)
        self.assertIn("claude-opus-5-5", review["pick"])
        self.assertNotEqual(report["clis"]["agy"]["status"], "blocked")
        self.assertFalse([f for f in review["findings"] if f["severity"] == "block"], review["findings"])
        self.assertEqual(code, 0, readiness.render(report))

    def test_agy_catalog_missing_a_routed_model(self):
        report, _ = self.check(env={"STUB_AGY_MODELS": "gemini-4-neon  Neon\ngemini-helium  Helium"})
        missing = [f for f in self.findings(report, "agy", "catalog") if f["severity"] == "warn"]
        self.assertTrue(any("gemini-4-carbon" in f["reason"] for f in missing), missing)

    def test_active_cooloff(self):
        with unittest.mock.patch.dict(os.environ, self.env):
            runs.set_cooloff("codex", "gpt-6.3-astra", time.time() + 900, "429 Too Many Requests", "r")
        report, code = self.check()
        codex = report["clis"]["codex"]
        self.assertEqual(codex["status"], "blocked")
        self.assertIn("cool-off to", codex["quota"])
        self.assertIn("cooling off until", self.findings(report, "codex", "cool-off")[0]["reason"])
        self.assertNotEqual(self.routed(report, "implement")["pick_cli"], "codex")
        self.assertEqual(code, 0)

    def test_review_with_only_one_vendor(self):
        self.config({"clis": {c: {"use": False} for c in ("claude", "agy", "grok", "muse", "cursor")}})
        report, code = self.check(tasks=["review"])
        review = self.routed(report, "review")
        self.assertEqual(review["vendors"], ["openai"])
        self.assertTrue(any(f["severity"] == "warn" and "only openai" in f["reason"] for f in review["findings"]))
        self.assertEqual(code, 0)
        report, code = self.check(tasks=["review"], self_vendor="openai")
        self.assertIn("no independent pick", self.routed(report, "review")["findings"][0]["reason"])
        self.assertEqual(code, 1)

    def test_muse_billing_block_routed_is_exit_1(self):
        self.config({"routes": {"implement": ["muse spark[medium]", "codex astra[high]"]}})
        report, code = self.check(tasks=["implement"],
                                  env={"STUB_MUSE_USAGE": json.dumps({"allowance": None, "reason": "no_allowance"})})
        self.assertEqual((report["clis"]["muse"]["status"], report["clis"]["muse"]["login"]), ("blocked", "no allowance"))
        block = self.routed(report, "implement")["findings"][0]
        self.assertEqual(block["severity"], "block")
        self.assertIn("--skip muse", block["remedy"])
        self.assertIn("codex", block["remedy"])  # the next ready pick
        self.assertEqual(code, 1)

    def test_stale_route_cache_still_picks_a_blocked_cli(self):
        self.state.mkdir(parents=True, exist_ok=True)
        clis = {c: {"state": "ok", "login": "logged-in", "plan": None} for c in route.reg.HARNESSES}
        (self.state / "detect.json").write_text(json.dumps({"epoch": time.time(), "scanned": "earlier", "clis": clis}), encoding="utf-8")
        report, code = self.check(tasks=["implement"], env={"STUB_CODEX_LOGIN": "out"})
        cache = [f for f in report["repo"] if f["check"] == "route-cache"]
        self.assertTrue(cache and "detect --refresh" in cache[0]["remedy"], report["repo"])
        self.assertEqual(code, 1)

    def write_cache(self, clis):
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "detect.json").write_text(json.dumps({"epoch": time.time(), "scanned": "earlier", "clis": clis}),
                                                encoding="utf-8")

    def test_route_cache_gates_on_its_own_pick(self):
        # Review finding 10: route.py picks from its cache. A cached pick that is absent now, a cache
        # with no pick, or an inconclusive cached pick gates the exit; a disagreeing cache says refresh.
        ok = {c: {"state": "ok", "login": "logged-in", "plan": None} for c in route.reg.HARNESSES}
        self.write_cache(ok)
        shutil.rmtree(self.stubs)
        self.stubs = make_stubs(names=[c for c in CLIS if c != "codex"])
        self.env["PATH"] = os.pathsep.join([str(self.stubs), os.path.dirname(shutil.which("git"))])
        report, code = self.check(tasks=["implement"])
        self.assertEqual(report["clis"]["codex"]["status"], "absent")
        self.assertEqual(self.routed(report, "implement")["pick_cli"], "claude")
        cache = [f for f in report["repo"] if f["check"] == "route-cache"]
        self.assertTrue(cache and cache[0]["severity"] == "block" and "absent" in cache[0]["reason"]
                        and "run route.py detect --refresh" in cache[0]["remedy"], cache)
        self.assertEqual(code, 1)
        # A cache that picks nothing (every CLI missing then) while this check has a pick.
        self.write_cache({c: {"state": "missing", "login": "-", "plan": None} for c in route.reg.HARNESSES})
        report, code = self.check(tasks=["implement"])
        cache = [f for f in report["repo"] if f["check"] == "route-cache"]
        self.assertTrue(cache and cache[0]["severity"] == "block" and "no pick" in cache[0]["reason"], cache)
        self.assertEqual(code, 1)

    def test_route_cache_disagreeing_or_inconclusive(self):
        # The cache skipped codex (logged out then); codex works now: route.py still picks claude.
        clis = {c: {"state": "ok", "login": "logged-in", "plan": None} for c in route.reg.HARNESSES}
        clis["codex"] = {"state": "not-logged-in", "login": "not-logged-in", "plan": None}
        self.write_cache(clis)
        report, code = self.check(tasks=["implement"])
        cache = [f for f in report["repo"] if f["check"] == "route-cache"]
        self.assertTrue(cache and cache[0]["severity"] == "warn" and "run route.py detect --refresh" in cache[0]["remedy"], cache)
        self.assertEqual(code, 0)
        # The cache picks claude, whose login check is inconclusive now; this check picks codex.
        report, code = self.check(tasks=["implement"], env={"STUB_CLAUDE_LOGIN": "garbage"})
        cache = [f for f in report["repo"] if f["check"] == "route-cache"]
        self.assertTrue(cache and cache[0]["severity"] == "inconclusive", cache)
        self.assertEqual(code, 3)

    def test_route_cache_model_or_effort_left_the_catalog(self):
        # Review r2 F5: the cache picks agy Helium low (codex and claude were missing then); the agy
        # catalog has no Helium now, or Helium at high only. agy itself works: still a block.
        clis = {c: {"state": "ok", "login": "logged-in", "plan": None} for c in route.reg.HARNESSES}
        for gone in ("codex", "claude"):
            clis[gone] = {"state": "missing", "login": "-", "plan": None}
        clis["agy"]["catalog"] = ["gemini-4-neon", "gemini-helium"]
        self.write_cache(clis)
        for models, why in (("gemini-4-neon  Gemini 4 Neon", "not in the agy catalog"),
                            ("gemini-4-neon  Gemini 4 Neon\ngemini-helium-high  Gemini Helium High", "only at high")):
            report, code = self.check(tasks=["lookup"], env={"STUB_AGY_MODELS": models})
            self.assertEqual(self.routed(report, "lookup")["pick_cli"], "codex")
            cache = [f for f in report["repo"] if f["check"] == "route-cache"]
            self.assertTrue(cache and cache[0]["severity"] == "block" and why in cache[0]["reason"], cache)
            self.assertEqual(code, 1)

    def test_live_cache_only_pick_without_a_canary_is_inconclusive(self):
        # Review r2 F6: the cache marked codex missing, so route.py picks cursor, which --live did not test.
        self.config({"routes": {"implement": ["codex astra[medium-high]", "cursor composer-2"]}})
        clis = {c: {"state": "ok", "login": "logged-in", "plan": None} for c in route.reg.HARNESSES}
        clis["codex"] = {"state": "missing", "login": "-", "plan": None}
        self.write_cache(clis)
        outcomes = {c: ("none", "VERDICT: OK %s\nRULES: none\n" % c, "") for c in ("claude", "codex", "grok", "agy", "muse")}
        seen = {}
        report, code = self.check(live=True, tasks=["implement"], launch=self.fake_spawn(outcomes, seen))
        self.assertEqual(self.routed(report, "implement")["pick_cli"], "codex")
        self.assertNotIn("cursor", seen)
        cache = [f for f in report["repo"] if f["check"] == "route-cache"]
        self.assertTrue(cache and cache[0]["severity"] == "inconclusive" and "no live canary" in cache[0]["reason"], cache)
        self.assertEqual(code, 3)

    @unittest.skipUnless(os.name == "nt", "Windows only: a bare NAME.cmd that Git Bash cannot run")
    def test_cmd_only_binary_is_not_runnable_by_spawn(self):
        shutil.rmtree(self.stubs)
        self.stubs = make_stubs(cmd_only=("cursor-agent",))
        self.env["PATH"] = os.pathsep.join([str(self.stubs), os.path.dirname(shutil.which("git"))])
        report, _ = self.check()
        self.assertEqual(report["clis"]["cursor"]["status"], "blocked")
        self.assertIn("Git Bash", self.findings(report, "cursor", "binary")[0]["reason"])
        self.assertEqual(report["clis"]["codex"]["status"], "ok")
        # Muse ships only muse.cmd on Windows: spawn.sh runs the PowerShell launcher beside it.
        shutil.rmtree(self.stubs)
        self.stubs = make_stubs(cmd_only=("muse",))
        (self.stubs / ".muse-launcher.ps1").write_text("", encoding="utf-8")
        self.env["PATH"] = os.pathsep.join([str(self.stubs), os.path.dirname(shutil.which("git"))])
        report, _ = self.check()
        self.assertEqual((report["clis"]["muse"]["status"], report["clis"]["muse"]["binary"].lower()), ("ok", "muse.cmd (launcher)"))

    # --- live ---

    UUIDS = {"claude": "00000000-0000-4000-8000-00000000000c", "codex": "00000000-0000-4000-8000-00000000000d",
             "grok": "00000000-0000-4000-8000-00000000000e", "agy": "00000000-0000-4000-8000-00000000000a",
             "muse": "00000000-0000-4000-8000-00000000000f", "cursor": "00000000-0000-4000-8000-00000000000b"}

    def fake_spawn(self, outcomes, seen):
        """A launcher that plays spawn.sh: writes status.json and last.md, leaves a hand-off file it
        recorded in handoff.txt (as a killed spawn.sh would)."""
        def launch(argv, timeout):
            cli = argv[argv.index("--backend") + 1]
            run = Path(argv[argv.index("--run") + 1])
            seen[cli] = argv
            handoff = Path(argv[argv.index("--project") + 1]) / (".delegate-brief-%s.md" % self.UUIDS[cli])
            handoff.write_text("x", encoding="utf-8")
            (run / "handoff.txt").write_text(handoff.as_posix() + "\n", encoding="utf-8")
            cls, last, stderr = outcomes[cli]
            status = {"state": "finished", "failure_class": cls, "reset_at": None}
            if cls == "usage_limit" and "resets" in stderr:
                status["reset_at"] = "2099-01-01T18:40:00"
            (run / "status.json").write_text(json.dumps(status), encoding="utf-8")
            (run / "last.md").write_text(last, encoding="utf-8")
            (run / "stderr.log").write_text(stderr, encoding="utf-8")
            return 0 if cls == "none" else 1
        return launch

    def test_live_canaries_classify_and_leave_nothing(self):
        (self.project / "AGENTS.md").write_text("Rule one: tabs only.\n", encoding="utf-8")
        with unittest.mock.patch.dict(os.environ, self.env):
            runs.set_cooloff("agy", "gemini-4-neon", time.time() + 900, "429", "r")
        outcomes = {
            "claude": ("none", "VERDICT: OK claude\nRULES: Rule one: tabs only.\n", ""),
            "codex": ("auth_error", "", "Error: not logged in, please log in"),
            "grok": ("none", "VERDICT: OK grok\nRULES: none\n\n\nWARNING (spawn.sh): grok ran with /p untrusted, so it skipped the project AGENTS.md", ""),
            "muse": ("usage_limit", "", "API error 402 Billing verification failed (billing_error). See https://example.invalid/billing"),
        }
        seen = {}
        before = sorted(p.name for p in self.project.iterdir())
        report, code = self.check(live=True, launch=self.fake_spawn(outcomes, seen))
        self.assertEqual(sorted(seen), ["claude", "codex", "grok", "muse"], "agy cools off, cursor is never routed")
        argv = seen["claude"]
        for flag in ("--read-only", "--tag", "health", "--timeout", "180"):
            self.assertIn(flag, argv)
        self.assertNotIn("--trust-project", argv)
        self.assertEqual(argv[argv.index("--effort") + 1], "low")
        self.assertTrue(argv[argv.index("--run") + 1].startswith(Path(tempfile.gettempdir()).as_posix()))
        clis = report["clis"]
        self.assertEqual((clis["claude"]["status"], clis["claude"]["rules"]), ("ready", "loaded (live)"))
        self.assertEqual(clis["codex"]["status"], "blocked")
        self.assertIn("codex login", readiness.fix_for(clis["codex"]["findings"]))
        self.assertEqual((clis["grok"]["status"], clis["grok"]["trust"]), ("degraded", "untrusted (live)"))
        self.assertIn("example.invalid/billing", readiness.fix_for(clis["muse"]["findings"]))
        self.assertEqual(clis["agy"]["live"], "skipped")
        self.assertEqual(clis["cursor"]["live"], "skipped")
        self.assertEqual(code, 1, "implement picks codex, which the canary found logged out")
        self.assertEqual(sorted(p.name for p in self.project.iterdir()), before, "canaries must leave no file in the project")
        self.assertIn("--no-limit-wait", seen["claude"], "a canary is one model turn: no limit wait and resume (finding 13)")
        report, _ = self.check(live=True, trust=True, launch=self.fake_spawn(outcomes, seen))
        self.assertIn("--trust-project", seen["grok"])

    def test_live_cleanup_deletes_only_recorded_handoffs(self):
        # Review finding 1: another run's report that appears during the canaries survives; a recorded
        # hand-off health cannot delete is reported, not counted as deleted.
        other = self.project / ".delegate-report-11111111-2222-4333-8444-555555555555.md"
        legacy = self.project / ".harness-subagent-notes.md"
        stuck = self.project / (".delegate-report-%s.md" % self.UUIDS["muse"])
        outcomes = {c: ("none", "VERDICT: OK %s\nRULES: none\n" % c, "") for c in ("claude", "codex", "grok", "agy", "muse")}
        inner = self.fake_spawn(outcomes, {})

        def launch(argv, timeout):
            code = inner(argv, timeout)
            other.write_text("VERDICT: another run's report", encoding="utf-8")
            legacy.write_text("unrelated", encoding="utf-8")
            if argv[argv.index("--backend") + 1] == "muse":
                stuck.mkdir(exist_ok=True)  # a recorded path that cannot be unlinked
                run = Path(argv[argv.index("--run") + 1])
                with open(run / "handoff.txt", "a", encoding="utf-8") as fh:
                    fh.write(stuck.as_posix() + "\n")
            return code
        report, _ = self.check(live=True, launch=launch)
        self.assertTrue(other.is_file(), "another run's hand-off file must survive health --live")
        self.assertTrue(legacy.is_file())
        handoff = [f for f in report["repo"] if f["check"] == "handoff"]
        deleted = [f for f in handoff if "health deleted them" in f["reason"]]
        failed = [f for f in handoff if "could not delete" in f["reason"]]
        self.assertTrue(deleted and stuck.name not in deleted[0]["reason"], handoff)
        self.assertTrue(failed and stuck.name in failed[0]["reason"], handoff)
        self.assertFalse(any(p.name.startswith(".delegate-brief-") for p in self.project.iterdir()))

    def test_live_canary_probes_the_routed_model(self):
        # Review finding 11: only agy, only Helium in the catalog: the canary runs Helium, not the
        # missing everyday model, and the pick is proven by it.
        self.config({"clis": {c: {"use": False} for c in ("claude", "codex", "grok", "muse", "cursor")}})
        seen = {}
        outcomes = {"agy": ("none", "VERDICT: OK agy\nRULES: none\n", "")}
        report, code = self.check(live=True, tasks=["lookup"], launch=self.fake_spawn(outcomes, seen),
                                  env={"STUB_AGY_MODELS": "gemini-helium  Gemini Helium"})
        self.assertIn("agy", seen, report["clis"]["agy"]["findings"])
        self.assertEqual(seen["agy"][seen["agy"].index("--model") + 1], "gemini-helium")
        self.assertEqual(code, 0, readiness.render(report))

    def test_live_pick_without_a_canary_is_inconclusive(self):
        # A pick no canary can prove (cursor routed by config.json without use: true) is exit 3, not ready.
        self.config({"routes": {"implement": ["cursor composer-2"]}})
        seen = {}
        outcomes = {c: ("none", "VERDICT: OK %s\nRULES: none\n" % c, "") for c in ("claude", "codex", "grok", "agy", "muse")}
        report, code = self.check(live=True, tasks=["implement"], launch=self.fake_spawn(outcomes, seen))
        self.assertEqual(self.routed(report, "implement")["pick_cli"], "cursor")
        self.assertNotIn("cursor", seen)
        self.assertTrue(any(f["severity"] == "inconclusive" and "no live canary" in f["reason"]
                            for f in self.routed(report, "implement")["findings"]))
        self.assertEqual(code, 3)

    def test_live_fallback_canary_keeps_no_effort(self):
        # Review r2 F7: a routed id that route.py runs without --effort (it names its effort, or passes
        # through) is canaried without --effort too.
        self.config({"clis": {c: {"use": False} for c in ("claude", "codex", "grok", "muse", "cursor")},
                     "routes": {"lookup": ["agy gemini-helium-high"]}})
        seen = {}
        outcomes = {"agy": ("none", "VERDICT: OK agy\nRULES: none\n", "")}
        report, code = self.check(live=True, tasks=["lookup"], launch=self.fake_spawn(outcomes, seen),
                                  env={"STUB_AGY_MODELS": "gemini-helium-high  Gemini Helium High"})
        self.assertEqual(self.routed(report, "lookup")["pick"], "agy gemini-helium-high -")
        argv = seen["agy"]
        self.assertEqual(argv[argv.index("--model") + 1], "gemini-helium-high")
        self.assertNotIn("--effort", argv)
        self.assertEqual(code, 0, readiness.render(report))

    def test_cursor_canary_needs_trust_project(self):
        # Cursor always runs with --trust: without --trust-project its canary would trust the folder.
        self.config({"clis": {"cursor": {"use": True}}, "routes": {"implement": ["cursor composer-2"]}})
        outcomes = {c: ("none", "VERDICT: OK %s\nRULES: none\n" % c, "") for c in ("claude", "codex", "grok", "agy", "muse", "cursor")}
        seen = {}
        report, code = self.check(live=True, tasks=["implement"], launch=self.fake_spawn(outcomes, seen))
        self.assertNotIn("cursor", seen)
        live = self.findings(report, "cursor", "live")
        self.assertTrue(live and live[0]["severity"] == "info" and "pass --trust-project" in live[0]["reason"], live)
        self.assertEqual(code, 3, "the cursor pick is untested")
        report, code = self.check(live=True, trust=True, tasks=["implement"], launch=self.fake_spawn(outcomes, seen))
        self.assertIn("--trust-project", seen["cursor"])
        self.assertEqual(code, 0, readiness.render(report))

    def test_canary_past_the_deadline_is_inconclusive(self):
        # Review finding 12: health killed a canary that was still queued for a slot.
        def launch(argv, timeout):
            run = Path(argv[argv.index("--run") + 1])
            (run / "status.json").write_text(json.dumps({"state": "running", "started": "now"}), encoding="utf-8")
            return {"status": "timeout", "code": None, "out": "", "err": ""}
        report, code = self.check(live=True, tasks=["implement"], launch=launch)
        live = [f for f in self.findings(report, "codex", "live")]
        self.assertTrue(live and live[0]["severity"] == "inconclusive" and "deadline" in live[0]["reason"]
                        and "None" not in live[0]["reason"], live)
        self.assertEqual(code, 3)

    def test_canary_classification(self):
        facts = {"rules": [{"name": "AGENTS.md", "rel": "AGENTS.md", "first": "# Rule one", "text": ""}]}
        c = lambda cls, last="", err="", **st: readiness.classify_canary("grok", 0, dict({"state": "finished", "failure_class": cls}, **st), last, err, facts, "R")  # noqa: E731
        self.assertEqual(c("none", "VERDICT: OK grok\nRULES: `Rule one`")["verdict"], "ready")
        self.assertEqual(c("none", "VERDICT: OK grok\nRULES: none")["verdict"], "degraded")
        self.assertEqual(c("none", "VERDICT: OK grok\nRULES: # Rule one", project_changed=["?? x"])["verdict"], "degraded")
        limit = c("usage_limit", err="429 rate limit", reset_at="2099-01-01T18:40:00")
        self.assertEqual(limit["verdict"], "blocked")
        self.assertIn("resets", limit["reason"])
        self.assertEqual(c("no_verdict", err="model gemini-x is not recognized as a known model")["reason"][:22], "the model was refused:")
        self.assertEqual(c("permission_error", err="permission required: Execute")["verdict"], "blocked")
        self.assertEqual(c("timeout")["verdict"], "inconclusive")
        self.assertEqual(c("provider_error", err="503 overloaded")["verdict"], "inconclusive")
        self.assertEqual(readiness.classify_canary("grok", 2, None, "", "spawn.sh: unknown model", facts, "R")["verdict"], "inconclusive")
        done = {"state": "finished", "failure_class": "none"}
        # Review finding 14: a late failure beats an earlier VERDICT (agy: exit 3 after report.md).
        late = readiness.classify_canary("agy", 3, done, "VERDICT: OK agy\nRULES: # Rule one",
                                         "model gemini-x is not recognized as a known model", facts, "R")
        self.assertEqual(late["verdict"], "blocked")
        self.assertEqual(readiness.classify_canary("agy", 3, done, "VERDICT: OK agy\nRULES: # Rule one", "", facts, "R")["verdict"],
                         "inconclusive")
        self.assertEqual(readiness.classify_canary("codex", 1, done, "VERDICT: OK codex\nRULES: # Rule one",
                                                   "This request was flagged for possible cybersecurity risk.", facts, "R")["verdict"],
                         "blocked")
        # Review finding 15: codex reads AGENTS.md untrusted too; quoting it proves rules, not trust.
        codex = readiness.classify_canary("codex", 0, done, "VERDICT: OK codex\nRULES: # Rule one", "", facts, "R")
        self.assertEqual((codex["verdict"], codex["rules"], codex.get("trust")), ("ready", "loaded (live)", None))
        self.assertEqual(c("none", "VERDICT: OK grok\nRULES: `Rule one`").get("trust"), "trusted (live)")
        # Review r2 F8: the final error outranks a VERDICT: a terminal 503 is inconclusive, never ready,
        # and beats an earlier 429 (no billing advice); an unclassified one is inconclusive too.
        for code in (0, 1):
            late503 = readiness.classify_canary("codex", code, done, "VERDICT: OK codex\nRULES: # Rule one",
                                                "429 Too Many Requests\nunexpected status 503 Service Unavailable", facts, "R",
                                                terminal="unexpected status 503 Service Unavailable\n")
            self.assertEqual(late503["verdict"], "inconclusive", late503)
            self.assertNotIn("billing", late503["remedy"])
        odd = readiness.classify_canary("codex", 1, dict(done, failure_class="no_verdict"), "", "", facts, "R",
                                        terminal="Invalid request: maximum context length exceeded\n")
        self.assertEqual(odd["verdict"], "inconclusive")
        # Review r3 B4: a model refusal recorded as the final error is still a refusal (blocked).
        refused = readiness.classify_canary("agy", 3, dict(done, failure_class="no_verdict"), "", "", facts, "R",
                                            terminal="model gemini-4-neon is not recognized as a known model\n")
        self.assertEqual(refused["verdict"], "blocked", refused)
        self.assertIn("refused", refused["reason"])
        # Review r4 R4-2: a structured error is matched field by field: "model" plus "not found" in
        # another field is a conversation error, inconclusive, not a model refusal.
        lost = readiness.classify_canary("agy", 3, dict(done, failure_class="no_verdict"), "", "", facts, "R",
                                         terminal='{"model": "gemini-4-neon", "message": "Conversation not found"}\n')
        self.assertEqual(lost["verdict"], "inconclusive", lost)
        refused = readiness.classify_canary("agy", 3, dict(done, failure_class="no_verdict"), "", "", facts, "R",
                                            terminal='{"message": "model gemini-4-neon is not recognized as a known model"}\n')
        self.assertEqual(refused["verdict"], "blocked", refused)
        # Review r5 R5-2: a refusal in a sibling field or a nested error object is still a refusal.
        for terminal in ('{"message": "Invalid argument", "details": "model gemini-4-neon is not recognized as a known model"}\n',
                         '{"message": "Invalid argument", "error": {"message": "model gemini-4-neon is not recognized as a known model"}}\n'):
            refused = readiness.classify_canary("agy", 3, dict(done, failure_class="no_verdict"), "", "", facts, "R", terminal=terminal)
            self.assertEqual(refused["verdict"], "blocked", (terminal, refused))
        # Review finding 12: an unfinished run is inconclusive with a reason, never "blocked: None".
        running = readiness.classify_canary("codex", None, {"state": "running"}, "", "", facts, "R", timed_out=True)
        self.assertEqual(running["verdict"], "inconclusive")
        self.assertIn("deadline", running["reason"])

    # --- bounded probes (review finding 16) ---

    GRANDCHILD = ("import subprocess, sys, time; "
                  "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(4)']); time.sleep(30)")

    def test_run_checked_is_bounded_by_a_grandchild(self):
        started = time.time()
        code, _, err = route.reg.run_checked([sys.executable, "-c", self.GRANDCHILD], 0.5)
        self.assertIsNone(code, "a timeout is no exit code: its partial output is incomplete evidence")
        self.assertIn("timed out", err)
        self.assertLess(time.time() - started, 3, "a grandchild holding the output must not outlive the deadline")

    def test_agy_probes_are_bounded(self):
        folder = Path(tempfile.mkdtemp(prefix="dlg-hang-"))
        try:
            (folder / "hang.py").write_text(self.GRANDCHILD, encoding="utf-8")
            hang = Path(sys.executable).as_posix(), (folder / "hang.py").as_posix()
            (folder / "agy").write_bytes(('#!/bin/sh\nexec "%s" "%s"\n' % hang).encode("utf-8"))
            (folder / "agy").chmod(0o755)
            if os.name == "nt":
                (folder / "agy.cmd").write_bytes(('@"%s" "%s"\r\n' % (sys.executable, (folder / "hang.py"))).encode("utf-8"))
            env = dict(self.env, PATH=str(folder))
            with unittest.mock.patch.dict(os.environ, env), \
                    unittest.mock.patch.object(route, "T_CATALOG", 1), unittest.mock.patch.object(route, "T_USAGE", 1):
                started = time.time()
                self.assertIsNone(route.agy_catalog())
                self.assertIsNone(route.quota("agy"))
                self.assertLess(time.time() - started, 8)
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def test_agy_catalog_timeout_is_not_a_logout(self):
        # Review r2 F9: `agy models` printed "Not authenticated", then hung. Incomplete evidence: unknown.
        folder = Path(tempfile.mkdtemp(prefix="dlg-hang-"))
        try:
            (folder / "hang.py").write_text("import sys, time\nprint('Not authenticated', flush=True)\ntime.sleep(30)\n",
                                            encoding="utf-8")
            hang = Path(sys.executable).as_posix(), (folder / "hang.py").as_posix()
            (folder / "agy").write_bytes(('#!/bin/sh\nexec "%s" "%s"\n' % hang).encode("utf-8"))
            (folder / "agy").chmod(0o755)
            if os.name == "nt":
                (folder / "agy.cmd").write_bytes(('@"%s" "%s"\r\n' % (sys.executable, (folder / "hang.py"))).encode("utf-8"))
            with unittest.mock.patch.dict(os.environ, dict(self.env, PATH=str(folder))), \
                    unittest.mock.patch.object(route, "T_CATALOG", 1):
                self.assertIsNone(route.agy_catalog())
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def test_git_status_probe_is_bounded(self):
        with unittest.mock.patch.object(runs.reg, "run_bounded", wraps=runs.reg.run_bounded) as bounded:
            runs.git_status(self.project)
            readiness.repo_facts(self.project)
        self.assertTrue(any(call.args[0][-4:] == ["status", "--porcelain=v1", "-z", "-uall"] for call in bounded.call_args_list))

    # --- the command line ---

    def health(self, *args):
        env = dict(os.environ, **self.env)
        return subprocess.run([sys.executable, str(ROOT / "scripts" / "registry.py"), "health", *args],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=300)

    def test_plain_health_fails_on_an_unknown_login(self):
        # Review r3 B3: a configured login check that times out twice is login-unknown: plain health
        # fails, and route.py detect stores login-unknown (routable with a warning), never ok or logged out.
        env = dict(self.env, STUB_CODEX_LOGIN="sleep")
        out = io.StringIO()
        with unittest.mock.patch.dict(os.environ, env), unittest.mock.patch.object(route.reg, "T_LOGIN", 0.5):
            with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as done:
                route.reg.health(False)
            scan = route.detect(refresh=True)
            res = route.pick("implement", scan=scan, config={})
            with contextlib.redirect_stdout(io.StringIO()) as said:
                route.print_pick(res)
        rows = {line.split("\t")[0]: line.split("\t") for line in out.getvalue().splitlines()}
        self.assertEqual(rows["codex"][2], "login-unknown")
        self.assertEqual(rows["claude"][2], "logged-in")
        self.assertEqual(done.exception.code, 1)
        self.assertEqual((scan["clis"]["codex"]["state"], scan["clis"]["claude"]["state"]), ("login-unknown", "ok"))
        self.assertEqual(res["pick"]["cli"], "codex")
        self.assertIn("WARN  the codex login check timed out", said.getvalue())

    def test_old_cached_unknown_login_is_read_as_login_unknown(self):
        # Review r4 R4-4: a scan cached before the login-unknown state has state ok + login login-unknown.
        clis = {c: {"state": "ok", "login": "logged-in", "plan": None} for c in route.reg.HARNESSES}
        clis["codex"]["login"] = "login-unknown"
        clis["agy"]["login"] = "login-unknown"  # no login command: stays ok
        self.write_cache(clis)
        with unittest.mock.patch.dict(os.environ, self.env):
            scan = route.detect()
            res = route.pick("implement", scan=scan, config={})
            with contextlib.redirect_stdout(io.StringIO()) as said:
                route.print_pick(res)
        self.assertEqual((scan["clis"]["codex"]["state"], scan["clis"]["agy"]["state"], scan["clis"]["claude"]["state"]),
                         ("login-unknown", "ok", "ok"))
        self.assertIn("WARN  the codex login check timed out", said.getvalue())

    def test_bad_arguments_exit_2(self):
        for args in (["--project", str(self.tmp / "nope")], ["--project", str(self.project), "--task", "nope"],
                     ["--live"], ["--project", str(self.project), "--update"],
                     ["--project", str(self.project), "--self", "nobody"],
                     ["--project", str(self.project), "--trust-project"]):
            self.assertEqual(self.health(*args).returncode, 2, args)

    def test_json_and_plain_health_unchanged(self):
        out = self.health("--project", str(self.project), "--task", "review", "--json")
        self.assertEqual(out.returncode, 0, out.stderr + out.stdout)
        data = json.loads(out.stdout)
        self.assertEqual(data["tasks"], ["review"])
        every = [f for cli in data["clis"].values() for f in cli["findings"]] + data["repo"]
        self.assertTrue(every and all({"check", "severity", "reason", "remedy"} <= set(f) for f in every))
        plain = self.health()
        self.assertEqual(plain.returncode, 0, plain.stderr)
        rows = [ln.split("\t") for ln in plain.stdout.splitlines()]
        self.assertEqual([r[0] for r in rows], list(route.reg.HARNESSES))
        self.assertTrue(all(len(r) == 4 for r in rows))


if __name__ == "__main__":
    unittest.main(verbosity=1)
