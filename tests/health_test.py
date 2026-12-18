#!/usr/bin/env python3
"""health.sh --project (readiness.py): static checks against stub CLIs on PATH, and --live
classification from fake spawn results. No vendor CLI, login or model turn is used."""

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
        self.assertEqual(agy["status"], "blocked")
        self.assertIn("4% left", readiness.fix_for(agy["findings"]))
        self.assertIn("Gemini 4%", agy["quota"])
        self.assertNotEqual(self.routed(report, "research")["pick_cli"], "agy")
        (self.state / "agy-usage.json").unlink()  # route.quota() keeps a reading for 10 minutes
        report, _ = self.check(env={"STUB_AGY_USAGE": usage_json(0.15)})
        self.assertEqual(report["clis"]["agy"]["status"], "degraded")  # enough for a few runs, not a fan-out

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

    def fake_spawn(self, outcomes, seen):
        """A launcher that plays spawn.sh: writes status.json and last.md, leaves a hand-off file."""
        def launch(argv, timeout):
            cli = argv[argv.index("--backend") + 1]
            run = Path(argv[argv.index("--run") + 1])
            seen[cli] = argv
            (Path(argv[argv.index("--project") + 1]) / (".delegate-brief-%s.md" % cli)).write_text("x", encoding="utf-8")
            cls, last, stderr = outcomes[cli]
            status = {"failure_class": cls, "reset_at": None}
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
        report, _ = self.check(live=True, trust=True, launch=self.fake_spawn(outcomes, seen))
        self.assertIn("--trust-project", seen["grok"])

    def test_canary_classification(self):
        facts = {"rules": [{"name": "AGENTS.md", "rel": "AGENTS.md", "first": "# Rule one", "text": ""}]}
        c = lambda cls, last="", err="", **st: readiness.classify_canary("grok", 0, dict({"failure_class": cls}, **st), last, err, facts, "R")  # noqa: E731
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

    # --- the command line ---

    def health(self, *args):
        env = dict(os.environ, **self.env)
        return subprocess.run([sys.executable, str(ROOT / "scripts" / "registry.py"), "health", *args],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=300)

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
