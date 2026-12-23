"""heartbeat.py check and apply against a fake gh, with a fixed clock.

Each test builds what GitHub holds (tests/control_heartbeat/support.Scenario), runs check(),
then apply_plan() where the test is about control-state, and reads the calls the fake gh got.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

from tests.control_heartbeat import support as s
from tests.control_lib.fakes import FakeGh

from control import heartbeat as hb  # noqa: E402
from lib import killswitch  # noqa: E402

SCRIPT = os.path.join(s.ROOT, "scripts", "control", "heartbeat.py")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.guardrails = os.path.join(self.tmp.name, "guardrails.yaml")
        with open(self.guardrails, "w") as f:
            f.write(s.EXPECTED)
        self.sc = s.Scenario()
        # By default the owner merged a PR an hour ago and today's Make PR exists.
        self.sc.activity = [{"id": 1, "timestamp": "2026-10-20T14:47:00Z", "activity_type": "pr_merge",
                             "actor": {"login": s.OWNER}, "ref": "refs/heads/main", "before": "a", "after": "b"}]
        self.sc.add_open(s.pr(20, "claude/make/2026-10-20/B-2026w43-01", created="2026-10-20T14:00:00Z"))
        self.sc.lock("make")

    def run_check(self, now=s.NOW, **env):
        with FakeGh(self.sc.routes(), self.sc.files()) as fg, fg.patched():
            cfg = hb.Config(now=hb.parse_ts(now), env=s.env(**env))
            plan = hb.check(cfg, guardrails=self.guardrails)
            self.calls = fg.calls()
        return plan

    def run_both(self, now=s.NOW, **env):
        """check, then apply; returns (plan, state dict, kill text, calls)."""
        with FakeGh(self.sc.routes(), self.sc.files()) as fg, fg.patched():
            cfg = hb.Config(now=hb.parse_ts(now), env=s.env(**env))
            plan = hb.check(cfg, guardrails=self.guardrails)
            hb.apply_plan(json.loads(json.dumps(plan)))
            state = json.loads(fg.file("control-state:control/state.json"))
            kill = fg.file("control-state:control/kill.yaml")
            self.calls = fg.calls()
            self.commits = fg.state()["commits"]
        return plan, state, kill

    def created(self):
        return [c["body"] for c in self.calls if c["method"] == "POST" and c["path"] == s.R + "/issues"]


class MissingRunTest(Base):
    def test_missing_pr_opens_one_page(self):
        self.sc.open, self.sc.recent = [], []
        plan = self.run_check()
        pages = self.created()
        self.assertEqual([p["title"] for p in pages], ["page: missing run make 2026-10-20"])
        page = pages[0]
        self.assertEqual(page["labels"], ["page"])
        self.assertEqual(page["assignees"], [s.OWNER])
        self.assertTrue(page["body"].startswith("@%s " % s.OWNER))
        self.assertIn("runbooks/no-pr-today.md", page["body"])
        self.assertEqual(plan["errors"], [])

    def test_no_page_before_expected_by(self):
        self.sc.open, self.sc.recent = [], []
        self.run_check(now="2026-10-20T14:10:00Z")
        self.assertEqual(self.created(), [])

    def test_dedupe_by_title_among_todays_pages(self):
        self.sc.open, self.sc.recent = [], []
        self.sc.issues = [{"number": 77, "title": "page: missing run make 2026-10-20", "state": "open",
                           "created_at": "2026-10-20T14:47:00Z", "labels": [{"name": "page"}]}]
        plan = self.run_check()
        self.assertEqual(self.created(), [])
        self.assertEqual(plan["pages"]["duplicates"], ["page: missing run make 2026-10-20"])
        # The page lookup asks for page issues in any state, updated since local midnight (07:00 UTC).
        lookups = [c for c in self.calls if c["method"] == "GET" and c["path"].startswith(s.R + "/issues?")]
        self.assertEqual(len(lookups), 1)
        self.assertIn("state=all", lookups[0]["path"])
        self.assertIn("labels=page", lookups[0]["path"])
        self.assertIn("since=2026-10-20T07%3A00%3A00Z", lookups[0]["path"])

    def test_yesterdays_page_does_not_stop_todays(self):
        self.sc.open, self.sc.recent = [], []
        self.sc.issues = [{"number": 77, "title": "page: missing run make 2026-10-19", "state": "closed",
                           "created_at": "2026-10-19T15:00:00Z"}]
        self.run_check()
        self.assertEqual([p["title"] for p in self.created()], ["page: missing run make 2026-10-20"])


class SlaTest(Base):
    def test_sla_page_and_its_reads(self):
        old = self.sc.add_open(s.pr(31, "claude/make/2026-10-20/B-2026w43-02", created="2026-10-20T09:00:00Z"))
        self.sc.statuses[old["head"]["sha"]] = [{"context": "control/check", "state": "pending",
                                                 "created_at": "2026-10-20T09:02:00Z"}]
        self.sc.commit_dates[old["head"]["sha"]] = "2026-10-20T08:58:00Z"
        self.run_check()
        self.assertEqual([p["title"] for p in self.created()], ["page: control/check SLA PR 31 2026-10-20"])
        paths = [c["path"] for c in self.calls]
        self.assertIn(s.R + "/commits/%s/statuses?per_page=100" % old["head"]["sha"], paths)
        # The young PR 20 needs no status read.
        self.assertNotIn(s.R + "/commits/%s/statuses?per_page=100" % s.sha("4"), paths)


class CeilingTest(Base):
    def setUp(self):
        Base.setUp(self)
        self.sc.lock("make", "duplicate-0712")
        self.sc.lock("make", "duplicate-0745")
        self.sc.lock("sense")

    def test_ceiling_page_and_one_kill_row_per_day(self):
        plan, state, kill = self.run_both(MKT_DAILY_RUN_CEILING="3")
        self.assertEqual(plan["runs"]["runs"], 4)
        self.assertEqual([p["title"] for p in self.created()], ["page: daily run ceiling 2026-10-20"])
        rows = killswitch.parse(kill)
        self.assertEqual([(r["scope"], r["target"], r["reason"]) for r in rows], [("all", "", "daily run ceiling")])
        self.assertIn("by: heartbeat", kill)
        self.assertTrue(kill.startswith("# control/kill.yaml"), "header comments kept")
        self.assertEqual(state["runs"][s.DATE], {"runs": 4, "locks": 2, "duplicates": 2, "prs": 1, "ceiling": 3,
                                                 "over": True, "ceiling_kill": True})
        messages = [c["message"] for c in self.commits]
        self.assertEqual(messages, ["heartbeat: state.json ceiling_kill 2026-10-20", "heartbeat: kill add all",
                                    "heartbeat: state.json runs 2026-10-20"])

        # The owner clears the row; the next hour is still over the ceiling: no second row, no second page.
        self.sc.state = state
        self.sc.kill = s.layout("kill.yaml")
        self.sc.issues = [{"number": 900, "title": "page: daily run ceiling 2026-10-20", "state": "open",
                           "created_at": "2026-10-20T15:47:10Z"}]
        plan, state2, kill2 = self.run_both(now="2026-10-20T16:47:00Z", MKT_DAILY_RUN_CEILING="3")
        self.assertIsNone(plan["kill"])
        self.assertEqual(killswitch.parse(kill2), [])
        self.assertEqual(self.created(), [])

    def test_a_failed_flag_write_adds_no_row(self):
        # Regression (security F9): the row was added before the once-per-day flag; when the
        # flag write failed, the next hour added the row again after the owner had cleared it.
        plan = self.run_check(MKT_DAILY_RUN_CEILING="3")
        routes = self.sc.routes() + [{"method": "PUT", "path": s.R + "/contents/control/state.json", "status": 502,
                                      "body": {"message": "Bad Gateway"}}]
        with FakeGh(routes, self.sc.files()) as fg, fg.patched(MKT_GH_BACKOFF_SECONDS="0"):
            for hour in (15, 16):
                with self.assertRaises(Exception):
                    hb.apply_plan(dict(plan, now="2026-10-20T%d:47:00Z" % hour))
                self.assertEqual(killswitch.parse(fg.file("control-state:control/kill.yaml")), [], hour)

    def test_a_failed_row_write_resets_the_flag(self):
        plan = self.run_check(MKT_DAILY_RUN_CEILING="3")
        routes = self.sc.routes() + [{"method": "PUT", "path": s.R + "/contents/control/kill.yaml", "status": 502,
                                      "body": {"message": "Bad Gateway"}}]
        with FakeGh(routes, self.sc.files()) as fg, fg.patched(MKT_GH_BACKOFF_SECONDS="0"):
            with self.assertRaises(Exception):
                hb.apply_plan(plan)
            state = json.loads(fg.file("control-state:control/state.json"))
        self.assertFalse(state["runs"][s.DATE]["ceiling_kill"])   # the next hour tries again

    def test_apply_rechecks_the_once_per_day_rule(self):
        plan = self.run_check(MKT_DAILY_RUN_CEILING="3")
        self.assertIsNotNone(plan["kill"])
        self.sc.state["runs"] = {s.DATE: {"ceiling_kill": True}}
        with FakeGh(self.sc.routes(), self.sc.files()) as fg, fg.patched():
            out = hb.apply_plan(plan)
            self.assertEqual(killswitch.parse(fg.file("control-state:control/kill.yaml")), [])
        self.assertIn("skipped", out["kill"])

    def test_page_mode(self):
        plan, _state, kill = self.run_both(MKT_DAILY_RUN_CEILING="3", MKT_CEILING_ENFORCE="page")
        self.assertIsNone(plan["kill"])
        self.assertEqual(killswitch.parse(kill), [])
        self.assertEqual(len(self.created()), 1)


class PauseTest(Base):
    def test_flip_to_true_pages_once_then_recovers(self):
        self.sc.activity = []
        self.sc.state["last_owner_action"] = "2026-10-17T10:00:00Z"
        plan, state, _kill = self.run_both()
        self.assertEqual(plan["owner"], {"last_owner_action": "2026-10-17T10:00:00Z", "pause_72h": True})
        self.assertTrue(state["pause_72h"])
        self.assertEqual([p["title"] for p in self.created()], ["page: 72-hour pause 2026-10-20"])

        # Next hour: still paused, already true in state: no page.
        self.sc.state = state
        plan, state, _ = self.run_both(now="2026-10-20T16:47:00Z")
        self.assertEqual(self.created(), [])
        self.assertTrue(state["pause_72h"])

        # The owner comments on a PR: the pause lifts, with no page.
        self.sc.issue_comments = [{"id": 5, "user": {"login": s.OWNER}, "created_at": "2026-10-20T17:05:00Z",
                                   "body": "looks good"},
                                  {"id": 6, "user": {"login": "github-actions[bot]"},
                                   "created_at": "2026-10-20T17:30:00Z", "body": "x"}]
        self.sc.state = state
        plan, state, _ = self.run_both(now="2026-10-20T17:47:00Z")
        self.assertFalse(state["pause_72h"])
        self.assertEqual(state["last_owner_action"], "2026-10-20T17:05:00Z")
        self.assertEqual(self.created(), [])

    def test_every_source_counts(self):
        self.sc.activity = []
        self.sc.state["last_owner_action"] = "2026-10-10T10:00:00Z"
        self.sc.state["pause_72h"] = True
        sources = {
            "review": lambda: self.sc.reviews.__setitem__(20, [{"user": {"login": s.OWNER},
                                                               "submitted_at": "2026-10-19T09:00:00Z",
                                                               "state": "APPROVED"}]),
            "review comment": lambda: setattr(self.sc, "review_comments", [
                {"user": {"login": s.OWNER}, "created_at": "2026-10-19T09:00:00Z"}]),
            "merge": lambda: (self.sc.closed.append(s.pr(8, "claude/make/2026-10-19/x", state="closed",
                                                         merged_at="2026-10-19T09:00:00Z",
                                                         updated="2026-10-19T09:00:00Z")),
                              self.sc.details.__setitem__(8, {"number": 8, "merged_by": {"login": s.OWNER}})),
            "push": lambda: setattr(self.sc, "activity", [
                {"timestamp": "2026-10-19T09:00:00Z", "activity_type": "push", "actor": {"login": s.OWNER},
                 "ref": "refs/heads/main"}]),
        }
        for name, setup in sources.items():
            with self.subTest(source=name):
                self.setUp()
                self.sc.activity = []
                self.sc.state["last_owner_action"] = "2026-10-10T10:00:00Z"
                self.sc.state["pause_72h"] = True
                setup()
                plan, state, _ = self.run_both()
                self.assertEqual(state["last_owner_action"], "2026-10-19T09:00:00Z")
                self.assertFalse(state["pause_72h"])
                self.assertEqual(plan["errors"], [])

    def test_bot_actions_do_not_count(self):
        self.sc.activity = [{"timestamp": "2026-10-20T09:00:00Z", "activity_type": "push",
                             "actor": {"login": s.BOT}, "ref": "refs/heads/main"}]
        self.sc.closed.append(s.pr(8, "claude/x", state="closed", merged_at="2026-10-20T09:00:00Z",
                                   updated="2026-10-20T09:00:00Z"))
        self.sc.details[8] = {"number": 8, "merged_by": {"login": s.BOT}}
        self.sc.state["last_owner_action"] = "2026-10-10T10:00:00Z"
        plan, state, _ = self.run_both()
        self.assertTrue(state["pause_72h"])
        self.assertEqual(state["last_owner_action"], "2026-10-10T10:00:00Z")

    def test_owner_unset_turns_the_rule_off_and_reports_it(self):
        self.sc.activity = []
        plan = self.run_check(MKT_OWNER_LOGIN="")
        self.assertIsNone(plan["owner"])
        self.assertTrue(any("MKT_OWNER_LOGIN" in e for e in plan["errors"]))


class CapTest(Base):
    def test_never_more_than_five_issues(self):
        for n in range(40, 48):
            p = self.sc.add_open(s.pr(n, "claude/make/2026-10-20/B-2026w43-%02d" % n,
                                      created="2026-10-20T08:00:00Z", head_sha=s.sha("%x" % (n % 16))))
            self.sc.commit_dates[p["head"]["sha"]] = "2026-10-20T08:00:00Z"
        plan = self.run_check()
        pages = self.created()
        self.assertEqual(len(pages), 5)
        self.assertEqual(pages[-1]["title"], "page: heartbeat summary 2026-10-20")
        self.assertEqual(len(plan["pages"]["deferred"]), 4)


class FailClosedTest(Base):
    def test_an_unreadable_source_is_an_error(self):
        self.sc.open, self.sc.recent = [], []
        routes = [r for r in self.sc.routes() if r["path"] != s.R + "/activity"]
        with FakeGh(routes, self.sc.files()) as fg, fg.patched():
            plan = hb.check(hb.Config(now=hb.parse_ts(s.NOW), env=s.env()), guardrails=self.guardrails)
        self.assertTrue(any("owner activity" in e for e in plan["errors"]))
        # The other checks still ran.
        self.assertIn("page: missing run make 2026-10-20", [p["title"] for p in plan["pages"]["created"]])


class CliTest(Base):
    def test_check_then_apply_through_the_cli(self):
        self.sc.open, self.sc.recent = [], []
        out = os.path.join(self.tmp.name, "plan.json")
        summary = os.path.join(self.tmp.name, "summary.md")
        with FakeGh(self.sc.routes(), self.sc.files()) as fg:
            e = fg.env(**s.env(GITHUB_STEP_SUMMARY=summary))
            p = subprocess.run([sys.executable, SCRIPT, "check", "--out", out, "--now", s.NOW,
                                "--guardrails", self.guardrails], env=e, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, universal_newlines=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("page opened: page: missing run make 2026-10-20", p.stdout)
            p = subprocess.run([sys.executable, SCRIPT, "apply", out], env=e, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, universal_newlines=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            state = json.loads(fg.file("control-state:control/state.json"))
        self.assertEqual(state["runs"][s.DATE]["runs"], 1)
        with open(summary) as f:
            self.assertIn("### heartbeat 2026-10-20", f.read())

    def test_apply_exits_2_when_check_reported_errors(self):
        out = os.path.join(self.tmp.name, "plan.json")
        with FakeGh(self.sc.routes(), self.sc.files()) as fg:
            e = fg.env(**s.env(MKT_OWNER_LOGIN=""))
            p = subprocess.run([sys.executable, SCRIPT, "check", "--out", out, "--now", s.NOW,
                                "--guardrails", self.guardrails], env=e, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, universal_newlines=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            p = subprocess.run([sys.executable, SCRIPT, "apply", out], env=e, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(p.returncode, 2)
        self.assertIn("error", p.stderr)

    def test_unknown_zone_is_exit_2(self):
        with FakeGh(self.sc.routes(), self.sc.files()) as fg:
            p = subprocess.run([sys.executable, SCRIPT, "check", "--out", os.path.join(self.tmp.name, "p.json")],
                               env=fg.env(**s.env(MKT_TZ="Mars/Olympus")), stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(p.returncode, 2)


if __name__ == "__main__":
    unittest.main()
