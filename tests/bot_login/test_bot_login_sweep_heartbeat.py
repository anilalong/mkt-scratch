"""MKT_BOT_LOGIN in sweep_scan.py (the 24-hour owner rule without MKT_OWNER_LOGIN) and heartbeat.py
(pull requests by the machine account, for the record). The scan stops before any read; the
heartbeat records an error naming the variable, counts nothing for an unknown login and still
pages, so a forgotten variable never silences the paging system."""

import datetime
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tests.bot_login import support as s
from tests.control_heartbeat import support as hs
from tests.control_lib.fakes import FakeGh
from tests.control_sweep.support import GitRepos, closed_prs_path, open_prs_path

from control import github, heartbeat as hb, ladder, sweep_scan, switch  # noqa: E402

SWEEP_SCRIPT = os.path.join(s.CONTROL, "sweep_scan.py")
HEARTBEAT_SCRIPT = os.path.join(s.CONTROL, "heartbeat.py")
NOW = "2026-10-23T07:17:00Z"


def sweep_pr(n, created, labels=("T2",)):
    return {"number": n, "state": "open", "created_at": created, "labels": [{"name": l} for l in labels],
            "head": {"ref": "claude/make/2026-10-21/B-2026w43-%02d" % n, "sha": "%040x" % n},
            "base": {"ref": "main"}, "user": {"login": s.BOT}}


class SweepRulesTest(unittest.TestCase):
    def test_is_owner_without_the_owner_login(self):
        person = "someone-else"
        # Fail closed: no owner and no bot login, so nobody's action counts as the owner's.
        for bot in (None, ""):
            self.assertFalse(sweep_scan._is_owner(person, None, bot))
        self.assertTrue(sweep_scan._is_owner(person, None, s.BOT))
        self.assertFalse(sweep_scan._is_owner(s.BOT, None, s.BOT))
        self.assertFalse(sweep_scan._is_owner(s.BOT.upper(), None, s.BOT))
        self.assertFalse(sweep_scan._is_owner("renovate[bot]", None, s.BOT))
        # With the owner login only the owner counts, bot login or not.
        self.assertTrue(sweep_scan._is_owner(s.OWNER, s.OWNER, None))
        self.assertFalse(sweep_scan._is_owner(person, s.OWNER, s.BOT))
        self.assertFalse(hasattr(sweep_scan, "DEFAULT_BOT_LOGIN"))

    def test_sla_without_owner_and_bot_is_a_miss(self):
        now = ladder.parse_time(NOW)
        p = sweep_pr(7, "2026-10-22T01:00:00Z")   # 30 hours old
        review = [{"user": {"login": "someone-else"}, "submitted_at": "2026-10-22T05:00:00Z"}]
        with mock.patch.object(github, "list_pr_reviews", return_value=review), \
                mock.patch.object(github, "list_issue_comments", return_value=[]):
            _stale, miss = sweep_scan.stale_and_sla([p], now, owner=None, bot_login=None)
            self.assertEqual([m["pr"] for m in miss], [7])
            _stale, miss = sweep_scan.stale_and_sla([p], now, owner=None, bot_login=s.BOT)
            self.assertEqual(miss, [])
        by_bot = [{"user": {"login": s.BOT}, "submitted_at": "2026-10-22T05:00:00Z"}]
        with mock.patch.object(github, "list_pr_reviews", return_value=by_bot), \
                mock.patch.object(github, "list_issue_comments", return_value=[]):
            _stale, miss = sweep_scan.stale_and_sla([p], now, owner=None, bot_login=s.BOT)
            self.assertEqual([m["pr"] for m in miss], [7], "the machine account's review is not the owner's")


class SweepScanTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.g = GitRepos()
        cls.g.commit({"README.md": "main\n"}, "2026-10-22T08:00:00+00:00")
        cls.g.push("main")

    @classmethod
    def tearDownClass(cls):
        cls.g.cleanup()

    def routes(self):
        return [{"method": "GET", "path": open_prs_path(), "pages": [[]]},
                {"method": "GET", "path": closed_prs_path(1), "body": []}]

    def test_scan_requires_the_login(self):
        repo = self.g.clone("lib-%d" % len(os.listdir(self.g.tmp)))
        out = tempfile.mkdtemp(dir=self.g.tmp)
        for value in (None, "") + s.MALFORMED + (" %s " % s.BOT,):
            with self.subTest(value=value), FakeGh(self.routes()) as fake, fake.patched(MKT_TZ="UTC"):
                with self.assertRaises(sweep_scan.ScanError) as cm:
                    sweep_scan.scan(repo, out, now=ladder.parse_time(NOW), t0="no", owner=s.OWNER, bot_login=value,
                                    slug="acme/mkt")
                self.assertIn(s.VAR, str(cm.exception))
                self.assertNotIn(s.MARKER, str(cm.exception))
                self.assertEqual(fake.calls(), [])
        with FakeGh(self.routes()) as fake, fake.patched(MKT_TZ="UTC", GITHUB_OUTPUT=os.path.join(out, "o")):
            data = sweep_scan.scan(repo, out, now=ladder.parse_time(NOW), t0="no", owner=s.OWNER, bot_login=s.BOT,
                                   slug="acme/mkt")
        self.assertEqual((data["stale"], data["sla_miss"]), ([], []))

    def test_cli_every_case(self):
        for n, (label, value, ok) in enumerate(s.cases()):
            repo = self.g.clone("cli-%d-%d" % (n, len(os.listdir(self.g.tmp))))
            out = os.path.join(self.g.tmp, "out-%d-%d" % (n, len(os.listdir(self.g.tmp))))
            with self.subTest(case=label), FakeGh(self.routes()) as fake:
                env = s.with_bot(s.clean_env(MKT_TZ="UTC", MKT_OWNER_LOGIN=s.OWNER, **fake.vars()), value)
                p = subprocess.run([sys.executable, SWEEP_SCRIPT, "--out", out, "--repo-dir", repo, "--now", NOW,
                                    "--t0", "no", "--scope-audit", "no"], env=env, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, universal_newlines=True)
                if ok:
                    self.assertEqual(p.returncode, 0, p.stderr)
                    self.assertTrue(os.path.isfile(os.path.join(out, "scan.json")))
                    continue
                self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                self.assertTrue(p.stderr.startswith("sweep_scan.py: error: %s is not " % s.VAR), p.stderr)
                self.assertNotIn(s.MARKER, p.stdout + p.stderr)
                self.assertEqual(fake.calls(), [], "stopped before any read")
                self.assertFalse(os.path.exists(os.path.join(out, "scan.json")))


class HeartbeatConfigTest(unittest.TestCase):
    def config(self, value):
        env = s.with_bot(hs.env(), value)
        return hb.Config(now=hb.parse_ts(hs.NOW), env=env)

    def test_every_case(self):
        self.assertFalse(hasattr(hb, "DEFAULT_BOT"))
        for label, value, ok in s.cases():
            with self.subTest(case=label):
                cfg = self.config(value)
                if ok:
                    self.assertEqual((cfg.bot, cfg.errors), (value.strip(), []))
                    continue
                self.assertEqual(cfg.bot, "")
                self.assertEqual(len(cfg.errors), 1, cfg.errors)
                self.assertTrue(cfg.errors[0].startswith(s.VAR + " is not "), cfg.errors[0])
                self.assertTrue(cfg.errors[0].endswith("pull requests by the machine account are not counted"))
                self.assertNotIn(s.MARKER, cfg.errors[0])

    def test_run_counts_without_a_login_count_nothing(self):
        prs = [hs.pr(20, "claude/make/2026-10-20/B-2026w43-01", login=s.BOT),
               hs.pr(21, "claude/make/2026-10-20/B-2026w43-02", login=s.BOT.upper()),
               hs.pr(22, "claude/make/2026-10-20/B-2026w43-03", login="someone-else")]
        refs = {"make": ["refs/heads/claude/make/2026-10-20/lock"]}
        counts = hb.run_counts(self.config(s.BOT), refs, prs)
        self.assertEqual((counts["runs"], counts["prs"]), (1, 2))
        for value in (None, "", "not a login"):
            counts = hb.run_counts(self.config(value), refs, prs)
            self.assertEqual(counts["runs"], 1)
            self.assertNotIn("prs", counts)


class HeartbeatCheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.guardrails = os.path.join(self.tmp.name, "guardrails.yaml")
        with open(self.guardrails, "w") as f:
            f.write(hs.EXPECTED)
        self.sc = hs.Scenario()
        self.sc.activity = [{"id": 1, "timestamp": "2026-10-20T14:47:00Z", "activity_type": "pr_merge",
                             "actor": {"login": hs.OWNER}, "ref": "refs/heads/main", "before": "a", "after": "b"}]
        # Today's Sense pull request by the machine account; no Make pull request, so a page is due.
        self.sc.add_open(hs.pr(20, "claude/sense/2026-10-20/report", created="2026-10-20T13:30:00Z", login=s.BOT))
        self.sc.lock("make")

    def run_both(self, value):
        """check, apply and the CLI apply on the same plan; returns (plan, state, apply exit, pages)."""
        with FakeGh(self.sc.routes(), self.sc.files()) as fg, fg.patched(), \
                mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": ""}):
            cfg = hb.Config(now=hb.parse_ts(hs.NOW), env=s.with_bot(hs.env(), value))
            plan = hb.check(cfg, guardrails=self.guardrails)
            plan_file = os.path.join(self.tmp.name, "plan.json")
            with open(plan_file, "w") as f:
                json.dump(plan, f)
            with mock.patch("sys.stdout"), mock.patch("sys.stderr"):
                code = hb.main(["apply", plan_file])
            state = json.loads(fg.file("control-state:control/state.json"))
            pages = [c["body"]["title"] for c in fg.calls() if c["method"] == "POST" and c["path"] == hs.R + "/issues"]
        return plan, state, code, pages

    def test_missing_login_still_pages_and_ends_red(self):
        for label, value in s.bad_cases():
            with self.subTest(case=label):
                plan, state, code, pages = self.run_both(value)
                self.assertEqual(pages, ["page: missing run make 2026-10-20"], "paging goes on")
                self.assertEqual(len(plan["errors"]), 1, plan["errors"])
                self.assertTrue(plan["errors"][0].startswith(s.VAR + " is not "))
                self.assertNotIn(s.MARKER, json.dumps(plan))
                self.assertNotIn("prs", plan["runs"])
                self.assertIn("runs today: 1 (ceiling 12), PRs by the machine account today: not counted "
                              "(MKT_BOT_LOGIN)", plan["notes"])
                self.assertNotIn("prs", state["runs"][hs.DATE])
                self.assertEqual(state["runs"][hs.DATE]["runs"], 1)
                self.assertEqual(code, 2, "apply ends the run red")

    def test_valid_login_counts_its_pull_requests(self):
        plan, state, code, pages = self.run_both(s.BOT)
        self.assertEqual(pages, ["page: missing run make 2026-10-20"])
        self.assertEqual(plan["errors"], [])
        self.assertEqual(plan["runs"]["prs"], 1)
        self.assertIn("runs today: 1 (ceiling 12), PRs by %s today: 1" % s.BOT, plan["notes"])
        self.assertEqual(state["runs"][hs.DATE]["prs"], 1)
        self.assertEqual(code, 0)

    def test_cli_check_never_prints_the_value(self):
        with FakeGh(self.sc.routes(), self.sc.files()) as fg:
            env = s.clean_env(MKT_TZ=hs.ZONE, MKT_OWNER_LOGIN=hs.OWNER, MKT_BOT_LOGIN=s.PLANTED,
                              GITHUB_RUN_ID="1", **fg.vars())
            out = os.path.join(self.tmp.name, "cli-plan.json")
            p = subprocess.run([sys.executable, HEARTBEAT_SCRIPT, "check", "--out", out, "--now", hs.NOW,
                                "--guardrails", self.guardrails], env=env, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("ERROR: %s is not a GitHub login" % s.VAR, p.stdout)
        self.assertNotIn(s.MARKER, p.stdout + p.stderr)
        with open(out) as f:
            self.assertNotIn(s.MARKER, f.read())


if __name__ == "__main__":
    unittest.main()
