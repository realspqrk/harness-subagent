#!/usr/bin/env python3
"""route.py: ranked picks filtered by what this machine can run. No CLI is launched."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = tempfile.mkdtemp(prefix="dlg-state-")
os.environ["DELEGATOR_STATE"] = STATE  # never the user's real ledger or cool-offs
os.environ["DELEGATOR_CONFIG"] = str(Path(STATE) / "config.json")
sys.path.insert(0, str(ROOT / "scripts"))
import route  # noqa: E402
import runs  # noqa: E402

ROUTING = {
    "updated": "2026-12-14",
    "cli_defaults": {"muse": "muse spark[medium-high]"},
    "tasks": [
        {"id": "debug", "label": "Debugging", "picks": [
            {"pick": "codex sol[high-xhigh]", "why": "a"},
            {"pick": "agy neon[medium-high]", "why": "b"},
            {"pick": "claude opus[high]", "why": "c"},
            {"pick": "claude fable[high]", "why": "d"}]},
        {"id": "review", "label": "Code review", "review": True, "picks": [
            {"pick": "claude opus[high]", "why": "a"},
            {"pick": "codex sol[high]", "why": "b"}]},
    ],
}


def scan(**states):
    clis = {name: {"state": "ok", "login": "logged-in", "plan": None} for name in route.reg.HARNESSES}
    clis["agy"]["catalog"] = ["gemini-4-neon-high", "gemini-4-neon-medium", "gemini-4-hydrogen-low"]
    for name, state in states.items():
        clis[name]["state"] = state
    return {"epoch": time.time(), "clis": clis}


class Route(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        Path(self.path).write_text(json.dumps(ROUTING), encoding="utf-8")
        self.routing = route.load_routing(self.path)
        for f in (Path(STATE) / "cooloff").glob("*.json") if (Path(STATE) / "cooloff").is_dir() else []:
            f.unlink()

    def run_pick(self, task="debug", **kw):
        kw.setdefault("scan", scan())
        kw.setdefault("config", {})
        kw.setdefault("usage", lambda cli: None)  # never query the real agy
        return route.pick(task, routing=self.routing, **kw)

    def test_rank_one_and_difficulty_moves_effort(self):
        self.assertEqual(self.run_pick()["pick"]["model"], "gpt-6.2-sol")
        efforts = [self.run_pick(difficulty=d)["pick"]["effort"] for d in ("easy", "normal", "hard")]
        self.assertEqual(efforts, ["high", "high", "xhigh"])

    def test_missing_cli_and_config_switch_fall_through(self):
        self.assertEqual(self.run_pick(scan=scan(codex="missing"))["pick"]["cli"], "agy")
        result = self.run_pick(config={"clis": {"codex": {"use": False}, "agy": {"use": False}}})
        self.assertEqual(result["pick"]["model"], "claude-opus-5-5")
        self.assertIn("switched off", result["skipped"][0]["reason"])
        self.assertEqual(self.run_pick(skip=("codex",))["pick"]["cli"], "agy")

    def test_cooloff_moves_to_next_pick(self):
        runs.set_cooloff("codex", "gpt-6.2-sol", time.time() + 600, "429", "r")
        result = self.run_pick()
        self.assertEqual(result["pick"]["cli"], "agy")
        self.assertIn("cooling off", result["skipped"][0]["reason"])
        # The whole CLI waits for the reset, not just the limited model.
        other = self.run_pick(config={"routes": {"debug": ["codex luna[high]", "claude opus[high]"]}})
        self.assertEqual(other["pick"]["cli"], "claude")

    def test_agy_catalog_and_opt_in(self):
        no_neon = scan()
        no_neon["clis"]["agy"]["catalog"] = ["gemini-4-hydrogen-low"]
        result = self.run_pick(scan=no_neon, config={"clis": {"codex": {"use": False}}})
        self.assertEqual(result["pick"]["model"], "claude-opus-5-5")
        fable = [s for s in result["skipped"] if s["model"] == "claude-fable-5-2"]
        self.assertTrue(fable == [] or "opt-in" in fable[0]["reason"])
        only_fable = self.run_pick(scan=scan(codex="missing", agy="missing"),
                                   config={"routes": {"debug": ["claude fable[high]"]}})
        self.assertIsNone(only_fable["pick"])
        allowed = self.run_pick(config={"routes": {"debug": ["claude fable[high]"]}, "allow": ["fable"]})
        self.assertEqual(allowed["pick"]["model"], "claude-fable-5-2")

    def test_agy_quota_near_limit_moves_on(self):
        SOON = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 3600))
        sample = json.dumps({"command": {"data": {"groups": [
            {"name": "Gemini Models", "buckets": [
                {"window": "weekly", "remaining_fraction": 0.6, "reset_time": "2026-12-21T07:57:13Z"},
                {"window": "5h", "remaining_fraction": 0.04, "reset_time": SOON}]},
            {"name": "Claude and GPT models", "buckets": [{"window": "5h", "remaining_fraction": 1}]}]}}})
        buckets = route.parse_agy_usage(sample)
        cfg = {"clis": {"codex": {"use": False}}}
        result = self.run_pick(config=cfg, usage=lambda cli: buckets if cli == "agy" else None)
        self.assertEqual(result["pick"]["cli"], "claude")
        self.assertIn("quota at 4% (5h window", result["skipped"][1]["reason"])
        cfg["near_limit"] = 0.02
        self.assertEqual(self.run_pick(config=cfg, usage=lambda cli: buckets)["pick"]["cli"], "agy")

    def test_self_vendor_native_and_review_skip(self):
        self.assertTrue(self.run_pick(self_vendor="openai")["pick"]["native"])
        review = self.run_pick("review", self_vendor="claude")
        self.assertEqual(review["pick"]["cli"], "codex")
        self.assertIn("another vendor", review["skipped"][0]["reason"])

    def test_named_cli_and_author_vendor(self):
        muse = self.run_pick(cli_filter="muse")["pick"]
        self.assertEqual((muse["model"], muse["effort"]), ("muse-spark-1.3", "medium"))
        # Reviewing OpenAI's work from Claude: skip both vendors.
        self.assertIsNone(self.run_pick("review", self_vendor="anthropic", skip=("openai",))["pick"])

    def test_skip_matches_the_model_maker_not_the_cli(self):
        agy_opus = scan()
        agy_opus["clis"]["agy"]["catalog"].append("claude-opus-5-5")
        config = {"routes": {"review": ["agy claude-opus-5-5", "grok grok 4.7[high]"]}}
        got = lambda **kw: self.run_pick("review", scan=agy_opus, config=config, self_vendor="openai", **kw)["pick"]["cli"]  # noqa: E731
        self.assertEqual(got(skip=("Anthropic",)), "grok")   # Opus via agy is still Anthropic's
        self.assertEqual(got(skip=("google",)), "agy")       # Google serving it does not make it Google's
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            got(skip=("antropic",))

    def test_review_needs_a_known_other_vendor(self):
        odd = scan()
        odd["clis"]["agy"]["catalog"].append("mystery-1")
        config = {"routes": {"review": ["agy mystery-1", "codex sol[high]"]}}
        result = self.run_pick("review", scan=odd, config=config, self_vendor="anthropic")
        self.assertEqual(result["pick"]["cli"], "codex")
        self.assertIn("maker unknown", result["skipped"][0]["reason"])

    def test_agy_catalog_limits_effort_and_matches_exact_ids(self):
        # Catalog has Neon at medium and high only: hard on [medium-xhigh] gets high, not xhigh.
        config = {"routes": {"debug": ["agy neon[medium-xhigh]"]}}
        self.assertEqual(self.run_pick(difficulty="hard", config=config)["pick"]["effort"], "high")
        self.assertEqual(route.catalog_efforts("agy", "gemini-4-neon", ["gemini-4-neon-foo"]), set())
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            route.parse_pick("agy gemini-4-neon-high[medium]")

    def test_agy_logged_out_is_not_available(self):
        probe = lambda name, spec: {"state": "ok", "version": "1", "login": "login-unknown", "login_text": ""}  # noqa: E731
        data = route.detect(refresh=True, probe=probe, catalog=lambda: "not-logged-in")
        self.assertEqual(data["clis"]["agy"]["state"], "not-logged-in")

    def test_quota_reading_past_its_reset_is_ignored(self):
        past = [{"group": "Gemini", "window": "5h", "remaining": 0.01, "reset": "2020-01-01T00:00:00Z"}]
        self.assertIsNone(route.near_limit("agy", "gemini-4-neon", {}, lambda cli: past))

    def test_effort_without_an_ordered_list_and_empty_routes(self):
        with unittest.mock.patch.object(route.reg, "allowed_efforts", return_value=None):
            self.assertEqual(route.choose_effort("agy", "x", "medium", "high", "hard", set()), "high")
            self.assertEqual(route.choose_effort("agy", "x", "medium", "high", "normal", set()), "medium")
            self.assertIs(route.choose_effort("agy", "x", "max", "max", "hard", set()), False)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.run_pick(config={"routes": {"debug": []}})

    def test_state_migration_race_uses_the_winner(self):
        parent = Path(tempfile.mkdtemp())
        (parent / "harness-subagent").mkdir()
        env = {k: v for k, v in os.environ.items() if k != "DELEGATOR_STATE"}
        env.update(LOCALAPPDATA=str(parent), XDG_STATE_HOME=str(parent))
        real = Path.rename

        def lose_race(self, target):  # another process moves it first
            real(self, target)
            raise FileNotFoundError(str(self))
        with unittest.mock.patch.dict(os.environ, env, clear=True), unittest.mock.patch.object(Path, "rename", lose_race):
            self.assertEqual(runs.state_dir(), parent / "delegator")
        self.assertFalse((parent / "harness-subagent").exists())

    def test_named_model_wins_and_gets_a_valid_effort(self):
        # Carbon is not in the debug row and takes low..high: agy's row range high-xhigh... clamps to high.
        head = self.run_pick(model="carbon", difficulty="hard", scan=scan(agy="missing"))["pick"]
        self.assertEqual((head["cli"], head["model"], head["effort"], head["named"]), ("agy", "gemini-4-carbon", "high", True))
        # Named on a review task while you are that vendor: the user wins.
        self.assertEqual(self.run_pick("review", model="opus", self_vendor="anthropic")["pick"]["model"], "claude-opus-5-5")

    def test_unusable_effort_skips_instead_of_crashing(self):
        only_low = scan()  # hydrogen is listed at low only
        result = self.run_pick(scan=only_low, config={"routes": {"debug": ["agy hydrogen[medium-high]", "claude sonnet[high]"]}})
        self.assertEqual(result["pick"]["model"], "claude-sonnet-5-5")
        self.assertIn("no allowed effort", result["skipped"][0]["reason"])
        capped = self.run_pick(config={"routes": {"debug": ["claude opus[max]", "claude sonnet[high]"]}})
        self.assertEqual(capped["pick"]["model"], "claude-sonnet-5-5")

    def test_named_model_details(self):
        # Unregistered agy ids carry their effort in the id: no flag.
        self.assertIsNone(self.run_pick(model="gemini-4-neon-high", cli_filter="agy", difficulty="hard")["pick"]["effort"])
        # The effective row (config routes) supplies the effort.
        cfg = {"routes": {"debug": ["codex astra[low]"]}}
        self.assertEqual(self.run_pick(model="astra", difficulty="hard", config=cfg)["pick"]["effort"], "low")
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.run_pick(model="astra", skip=("antropic",))

    def test_max_needs_allow(self):
        cfg = {"routes": {"debug": ["claude opus[high-max]"]}}
        self.assertEqual(self.run_pick(difficulty="hard", config=cfg)["pick"]["effort"], "xhigh")
        cfg["allow"] = ["max"]
        self.assertEqual(self.run_pick(difficulty="hard", config=cfg)["pick"]["effort"], "max")

    def test_plan_parsing(self):
        claude = '{"loggedIn": true, "authMethod": "claude.ai", "subscriptionType": "max", "planTier": "max_20x"}'
        self.assertEqual(route.plan_of("claude", claude), "subscription:max_20x")
        self.assertEqual(route.plan_of("codex", "Logged in using ChatGPT"), "subscription")
        self.assertEqual(route.plan_of("codex", "Logged in using an API key - sk-***"), "api")
        self.assertIsNone(route.plan_of("muse", ""))

    def test_bad_notation_is_refused(self):
        for bad in ("codex", "nope sol[high]", "codex sol[turbo]", "codex nosuch[high]"):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                route.parse_pick(bad)


class ShippedMatrix(unittest.TestCase):
    def test_every_pick_resolves_and_readme_table_is_current(self):
        data, tasks = route.load_routing()  # parse_pick validates every model and effort
        self.assertGreaterEqual(len(tasks), 15)
        for task in data["tasks"]:
            self.assertGreaterEqual(len(task["picks"]), 3, task["id"])
            vendors = {route.vendor_of(p["cli"], p["model"]) for p in tasks[task["id"]]["parsed"]}
            self.assertGreaterEqual(len(vendors), 2, "%s needs a second vendor for fallback" % task["id"])
        readme = (ROOT / "README.md").read_text(encoding="utf-8").replace("\r\n", "\n")
        self.assertTrue(route.table() in readme, "README matrix is stale: paste the output of scripts/route.py table")

    def test_reset_stamps_with_a_zone_name_one_instant(self):
        from datetime import datetime, timedelta, timezone
        epoch = 1790000000
        now = datetime.fromtimestamp(epoch)  # this host's local wall time, as spawn.sh passes it
        at = datetime.fromtimestamp(epoch + 3600, timezone.utc)
        for stamp in (at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                      at.astimezone(timezone(timedelta(hours=2))).strftime("%Y-%m-%dT%H:%M:%S+02:00"),
                      at.astimezone(timezone(timedelta(hours=-5, minutes=-30))).strftime("%Y-%m-%d %H:%M:%S-0530"),
                      at.strftime("%Y-%m-%dT%H:%M:%S.000Z")):
            self.assertAlmostEqual(route.reg.reset_seconds("rate limited, resets at %s" % stamp, now), 3600, delta=1, msg=stamp)
        # Without a zone the stamp is local wall time.
        local = datetime.fromtimestamp(epoch + 1800).strftime("%Y-%m-%d %H:%M:%S")
        self.assertAlmostEqual(route.reg.reset_seconds("resets at %s" % local, now), 1800, delta=1)

    def test_same_path_spellings(self):
        base = Path(tempfile.mkdtemp(prefix="dlg-same-")).resolve()
        proj = base / "Proj"
        proj.mkdir()
        self.assertTrue(runs.same_path(proj, str(proj) + os.sep))
        self.assertFalse(runs.same_path(proj, base))
        # A case alias is the same folder only where the volume ignores case (APFS default, WSL /mnt, NTFS).
        if (base / "proj").exists():
            self.assertTrue(runs.same_path(base / "proj", proj))
        try:
            os.symlink(str(proj), str(base / "link"), target_is_directory=True)
        except (OSError, NotImplementedError):
            pass  # no symlink privilege (Windows without developer mode)
        else:
            self.assertTrue(runs.same_path(base / "link", proj))
        # A folder that is gone compares by its resolved text.
        self.assertTrue(runs.same_path(base / "gone" / "..", base))
        self.assertFalse(runs.same_path(base / "gone", base / "other"))

    def test_cli_smoke(self):
        out = subprocess.run([sys.executable, str(ROOT / "scripts" / "route.py"), "tasks"],
                             capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("review", out.stdout)
        # cursor was removed in 0.10: say so, not "unknown CLI".
        out = subprocess.run([sys.executable, str(ROOT / "scripts" / "route.py"), "pick", "debug", "--cli", "cursor"],
                             capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(out.returncode, 2)
        self.assertIn("use --backend grok", out.stderr)
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
            route.parse_pick("cursor composer-2")
        self.assertIn("Grok Build", err.getvalue())


if __name__ == "__main__":
    unittest.main(verbosity=1)
