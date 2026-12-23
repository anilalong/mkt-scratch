"""scripts/control/ship.py and undo.py below the workflow: the ledger state machine, kill and freeze
matching, the approval and card rules at their limits, the diff of a pushed commit, the control-state
writer with a lane commit message, the T1 seam and the key handling."""

import datetime
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tests.lanes.support import (APP_BOT, AGENT, LANE, OWNER, ROOT, FakeGh, action_bytes, brief_for, ledger_text,
                                 review, sha256)
from tests.repo_state import IN_PRODUCT

from control import ship, state_commit as sc, undo  # noqa: E402
from lanes import registry  # noqa: E402
from lib import killswitch  # noqa: E402

BID = "B-2026w43-01"
LEDGER_KEY = "control-state:control/ledger/actions.md"
T0 = datetime.datetime(2026, 10, 20, 12, 0, 0, tzinfo=datetime.timezone.utc)


def row(event, aid=BID, lane=LANE, undo_ref=""):
    return ["2026-10-20T08:00:00Z", aid, lane, AGENT, "12", "a" * 40, "b" * 64, event, undo_ref]


def rows(*events):
    return ship.parse_ledger(ledger_text([row(e) for e in events]))


class LedgerStateTest(unittest.TestCase):
    def test_parse_skips_the_header_and_other_text(self):
        parsed = rows("started", "shipped")
        self.assertEqual([r["event"] for r in parsed], ["started", "shipped"])
        self.assertEqual(parsed[0]["action id"], BID)
        self.assertEqual(ship.parse_ledger("| time (UTC) | a |\n| --- | --- |\nprose\n"), [])

    def test_the_state_machine(self):
        cases = [
            ((), dict(shipped=False, ship_open=False, undone=False, undo_open=False)),
            (("started",), dict(shipped=False, ship_open=True)),
            (("started", "shipped"), dict(shipped=True, ship_open=False)),
            (("started", "failed: x"), dict(shipped=False, ship_open=False)),
            (("started", "in-doubt: x"), dict(shipped=False, ship_open=True)),
            (("started", "in-doubt: x", "refused: in-doubt"), dict(ship_open=True)),
            (("started", "in-doubt: x", "shipped"), dict(shipped=True, ship_open=False)),
            (("refused: kill-row",), dict(shipped=False, ship_open=False)),
            (("started", "shipped", "undo-started: owner"), dict(undo_open=True, undone=False)),
            (("started", "shipped", "undo-started: owner", "undone: owner"), dict(undo_open=False, undone=True)),
            (("started", "shipped", "undo-started: owner", "undo-failed: x"), dict(undo_open=False, undone=False)),
            (("started", "shipped", "undo-started: owner", "undo-in-doubt: x"), dict(undo_open=True)),
        ]
        for events, want in cases:
            with self.subTest(events=events):
                st = ship.action_state(rows(*events), BID)
                got = dict(st, shipped=st["shipped"] is not None)
                for k, v in want.items():
                    self.assertEqual(got[k], v, k)
        self.assertIsNone(ship.action_state(rows("started", "shipped"), "B-2026w43-02")["shipped"])

    def test_the_lane_commit_message(self):
        self.assertTrue(ship.lane_message_ok("ship-dryrun-noop: ledger actions, started B-2026w43-01"))
        self.assertTrue(ship.lane_message_ok("undo-meta-ads-api-spend: ledger actions, undone B-2026w43-01"))
        for bad in ("kill: x", "ship: x", "ship-dryrun-noop:x", "owner: x", "ship-dryrun-noop: write to jane@acme-corp.com"):
            self.assertFalse(ship.lane_message_ok(bad), bad)


class LaneUpdateTest(unittest.TestCase):
    def test_a_conflict_is_retried_and_a_row_is_written_once(self):
        files = {LEDGER_KEY: {"content": ledger_text(), "sha": "a0"}}
        routes = [{"method": "PUT", "path": "repos/acme/mkt/contents/control/ledger/actions.md", "responses": [
            {"status": 409, "body": {"message": "does not match"},
             "mutate": {LEDGER_KEY: ledger_text([row("refused: kill-row", aid="B-2026w43-09")])}},
            {"passthrough": True}]}]
        with FakeGh(routes, files) as fake, fake.patched():
            res = ship.append_line(row("started"), "ship-dryrun-noop", "started", BID)
            self.assertTrue(res["changed"])
            self.assertEqual(res["attempts"], 2)
            text = fake.file(LEDGER_KEY)
            again = ship.append_line(row("started"), "ship-dryrun-noop", "started", BID)
            self.assertFalse(again["changed"])
        self.assertEqual([r["event"] for r in ship.parse_ledger(text)], ["refused", "started"])

    def test_a_repeated_event_in_the_same_second_is_added(self):
        # Integration finding: the identical-row rule dropped the second `failed` line of a re-run
        # that fell in the same second as the first, so the ledger showed the attempt open (the
        # next run would refuse in-doubt). A retry of the newest line is still not added twice.
        text = ledger_text()
        for event in ("started", "failed: simulated-failure", "started", "failed: simulated-failure"):
            text = ship.append_event(text, row(event))
        self.assertEqual([r["event"] for r in ship.parse_ledger(text)], ["started", "failed", "started", "failed"])
        self.assertFalse(ship.action_state(ship.parse_ledger(text), BID)["ship_open"])
        self.assertEqual(ship.append_event(text, row("failed: simulated-failure")), text)
        other = ship.append_event(text, row("refused: kill-row", aid="B-2026w43-09"))
        self.assertEqual(ship.append_event(other, row("refused: kill-row", aid="B-2026w43-09")), other)
        self.assertEqual(ship.append_event(other, row("failed: simulated-failure")), other)

    def test_only_the_actions_ledger_and_lane_messages(self):
        with self.assertRaises(sc.Refused):
            ship.lane_update(sc.KILL_PATH, lambda t: t, "ship-dryrun-noop: kill")
        with self.assertRaises(sc.Refused):
            ship.lane_update(ship.LEDGER, lambda t: t, "control-check: ledger")

    def test_a_missing_ledger_is_not_created(self):
        with FakeGh([], {}) as fake, fake.patched():
            with self.assertRaises(sc.Missing):
                ship.append_line(row("started"), "ship-dryrun-noop", "started", BID)


class MatchingTest(unittest.TestCase):
    def setUp(self):
        self.lane = registry.get(LANE)

    def kill(self, **r):
        return killswitch.parse(
            "rows:\n  - scope: %s\n    target: \"%s\"\n    agents: \"%s\"\n    reason: r\n    by: owner\n"
            "    at: 2026-10-20T08:00:00Z\n" % (r.get("scope"), r.get("target", ""), r.get("agents", "")))[0]

    def test_kill_rows(self):
        hits = [dict(scope="all"), dict(scope="agent", target=AGENT), dict(scope="pod", target="strategy"),
                dict(scope="lane", target=LANE), dict(scope="lane", target="dryrun-noop"), dict(scope="lane"),
                dict(scope="lane", target=LANE, agents="head_pmm,%s" % AGENT), dict(scope="channel", target="dryrun"),
                dict(scope="channel")]
        misses = [dict(scope="agent", target="head_pmm"), dict(scope="pod", target="paid"),
                  dict(scope="lane", target="reddit:wl"), dict(scope="lane", target=LANE, agents="head_pmm"),
                  dict(scope="channel", target="email"), dict(scope="channel", target="dryrun", agents="head_pmm")]
        for r in hits:
            with self.subTest(hit=r):
                self.assertTrue(ship.kill_matches(self.kill(**r), self.lane, AGENT, "strategy"))
        for r in misses:
            with self.subTest(miss=r):
                self.assertFalse(ship.kill_matches(self.kill(**r), self.lane, AGENT, "strategy"))
        self.assertTrue(ship.kill_matches({"scope": "new-scope"}, self.lane, AGENT, "strategy"))

    def test_a_lane_without_a_channel_matches_every_channel_row(self):
        entry = dict(self.lane.as_dict(), channel="")
        lane = registry.parse(registry.render([entry]))[0]
        self.assertTrue(ship.kill_matches(self.kill(scope="channel", target="email"), lane, AGENT, "strategy"))
        self.assertTrue(ship.freeze_matches({"scope": "channel", "target": "email"}, lane, AGENT, "strategy"))

    def test_freeze_rows(self):
        for r in ({"scope": "lane", "target": LANE}, {"scope": "lane", "target": "dryrun-noop"}, {"scope": "lane"},
                  {"scope": "agent", "target": AGENT}, {"scope": "pod", "target": "strategy"},
                  {"scope": "channel", "target": "dryrun"}, {"scope": "all"}, "not a map", {"scope": "lane", "target": 3}):
            with self.subTest(hit=r):
                self.assertTrue(ship.freeze_matches(r, self.lane, AGENT, "strategy"))
        for r in ({"scope": "lane", "target": "reddit:wl"}, {"scope": "agent", "target": "head_pmm"},
                  {"scope": "pod", "target": "paid"}, {"scope": "channel", "target": "email"}):
            with self.subTest(miss=r):
                self.assertFalse(ship.freeze_matches(r, self.lane, AGENT, "strategy"))


class ApprovalTest(unittest.TestCase):
    HEAD = "c" * 40

    def pr(self, merged_at=T0):
        return {"number": 12, "merged_at": ship.iso(merged_at), "head": {"sha": self.HEAD}}

    def check(self, reviews, owner=OWNER):
        return ship.check_approval(self.pr(), reviews, owner)

    def rule(self, reviews, owner=OWNER):
        try:
            self.check(reviews, owner)
        except ship.Refusal as r:
            return r.rule
        return None

    def test_the_72_hour_limit(self):
        h = datetime.timedelta(hours=1)
        s = datetime.timedelta(seconds=1)
        self.assertIsNone(self.rule([review("APPROVED", T0 - 72 * h, self.HEAD)]))
        self.assertEqual(self.rule([review("APPROVED", T0 - 72 * h - s, self.HEAD)]), "approval-too-old")
        self.assertEqual(self.rule([review("APPROVED", T0 - 73 * h, self.HEAD)]), "approval-too-old")
        self.assertIsNone(self.rule([review("APPROVED", T0, self.HEAD)]))

    def test_the_newest_decisive_review_counts(self):
        h = datetime.timedelta(hours=1)
        old_then_new = [review("APPROVED", T0 - 80 * h, self.HEAD, rid=1), review("APPROVED", T0 - 2 * h, self.HEAD, rid=2)]
        self.assertIsNone(self.rule(old_then_new))
        self.assertEqual(self.check(old_then_new)["id"], 2)
        commented_after = [review("APPROVED", T0 - 2 * h, self.HEAD), review("COMMENTED", T0 - h, self.HEAD)]
        self.assertIsNone(self.rule(commented_after))
        requested = [review("APPROVED", T0 - 2 * h, self.HEAD), review("CHANGES_REQUESTED", T0 - h, self.HEAD)]
        self.assertEqual(self.rule(requested), "approval-withdrawn")
        reapproved = requested + [review("APPROVED", T0 - datetime.timedelta(minutes=5), self.HEAD, rid=3)]
        self.assertIsNone(self.rule(reapproved))

    def test_who_and_what_was_approved(self):
        h = datetime.timedelta(hours=1)
        self.assertEqual(self.rule([review("APPROVED", T0 - h, self.HEAD, login="mkt-bot")]), "no-owner-approval")
        self.assertEqual(self.rule([review("APPROVED", T0 - h, "d" * 40)]), "approval-not-on-head")
        self.assertEqual(self.rule([{"user": None, "state": "APPROVED", "submitted_at": ship.iso(T0)}]),
                         "no-owner-approval")
        self.assertEqual(self.rule([review("APPROVED", T0 + h, self.HEAD)]), "no-owner-approval")


class CardTest(unittest.TestCase):
    def card(self, **over):
        from tests.checks.gitrepo import card_text
        raw = action_bytes(BID)
        over.setdefault("action_hash", sha256(raw))
        return card_text(over.pop("brief_id", BID), AGENT, **over), raw

    def rule(self, text, raw, tier="T2"):
        action = {"brief_id": BID, "agent": AGENT}
        try:
            ship.check_card(text, action, sha256(raw), tier)
        except ship.Refusal as r:
            return r.rule
        return None

    def test_rules(self):
        text, raw = self.card()
        self.assertIsNone(self.rule(text, raw))
        self.assertEqual(self.rule(text, raw, tier="T1"), "card-tier")
        self.assertEqual(self.rule(None, raw), "card-missing")
        self.assertEqual(self.rule("no front matter", raw), "card-invalid")
        self.assertEqual(self.rule(self.card(brief_id="B-2026w43-02")[0], raw), "card-invalid")
        self.assertEqual(self.rule(self.card(action_hash="none")[0], raw), "hash-mismatch")
        self.assertEqual(self.rule(text, raw + b" "), "hash-mismatch")


class MergerFreshnessBriefTest(unittest.TestCase):
    """The rules of the review findings F1, F2, F5 and F6 at their limits."""

    def pr(self, merged_by=OWNER):
        return {"number": 12, "merged_at": ship.iso(T0), "merged_by": {"login": merged_by} if merged_by else None}

    def rule(self, fn, *args):
        try:
            fn(*args)
        except ship.Refusal as r:
            return r.rule
        return None

    def test_only_your_merge_is_the_approval(self):
        self.assertIsNone(self.rule(ship.check_merger, self.pr(), OWNER, "not-owner-merge"))
        self.assertIsNone(self.rule(ship.check_merger, self.pr(OWNER.upper()), OWNER, "not-owner-merge"))
        for who in ("mkt-bot", "mkt-control[bot]", None):
            with self.subTest(who=who):
                self.assertEqual(self.rule(ship.check_merger, self.pr(who), OWNER, "not-owner-merge"),
                                 "not-owner-merge")
        self.assertEqual(self.rule(ship.check_merger, self.pr(OWNER), "", "not-owner-merge"), "not-owner-merge")

    def test_an_approval_expires_72_hours_after_the_merge(self):
        h = datetime.timedelta(hours=1)
        self.assertIsNone(self.rule(ship.check_fresh, T0, T0 + 72 * h, "merged"))
        self.assertEqual(self.rule(ship.check_fresh, T0, T0 + 72 * h + datetime.timedelta(seconds=1), "merged"),
                         "approval-expired")
        self.assertEqual(self.rule(ship.check_fresh, T0, T0 + 25 * 24 * h, "merged"), "approval-expired")
        self.assertEqual(self.rule(ship.check_fresh, None, T0, "merged"), "approval-expired")

    def test_the_brief_binds_the_tier_and_the_owner(self):
        action = {"brief_id": BID, "agent": AGENT}
        t2, t3, t1 = brief_for(BID), brief_for(BID, tier="T3"), brief_for(BID, tier="T1")
        self.assertIsNone(self.rule(ship.check_brief, [t2, None, t2], action, "T2"))
        self.assertIsNone(self.rule(ship.check_brief, [t1, t1, t1], action, "T2"), "a T1 brief routed to T2 ships")
        self.assertIsNone(self.rule(ship.check_brief, [None, None, t1], action, "T1"))
        self.assertEqual(self.rule(ship.check_brief, [t3, None, None], action, "T2"), "brief-tier")
        self.assertEqual(self.rule(ship.check_brief, [t2, t3, t2], action, "T2"), "brief-tier",
                         "any copy above the path's tier refuses")
        self.assertEqual(self.rule(ship.check_brief, [t2, t2, t2], action, "T1"), "brief-tier")
        self.assertEqual(self.rule(ship.check_brief, [None, None, None], action, "T2"), "brief-missing")
        self.assertEqual(self.rule(ship.check_brief, [brief_for(BID, agent="head_pmm")], action, "T2"),
                         "brief-owner")
        self.assertEqual(self.rule(ship.check_brief, [t2.replace("hitl_tier: T2\n", "")], action, "T2"),
                         "brief-tier")

    def test_a_takedown_row_names_the_action_whatever_its_dispatch(self):
        self.assertFalse(ship.takedown_named({"takedowns": []}, BID))
        self.assertFalse(ship.takedown_named({"takedowns": [{"action_id": "B-2026w43-09"}]}, BID))
        for row in ({"action_id": BID, "lane": LANE}, {"action_id": BID, "lane": LANE,
                                                       "dispatched_at": "2026-10-20T09:00:00Z"},
                    {"action_id": BID, "lane": "reddit:wl"}, "not an object"):
            with self.subTest(row=row):
                self.assertTrue(ship.takedown_named({"takedowns": [row]}, BID))


class GitTest(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp(prefix="mkt-lane-git-")
        self.env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": self.repo, "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
        self.git("init", "-q", "-b", "main")

    def tearDown(self):
        shutil.rmtree(self.repo, ignore_errors=True)

    def git(self, *args):
        p = subprocess.run(["git", "-c", "commit.gpgsign=false"] + list(args), cwd=self.repo, env=self.env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.strip()

    def commit(self, files, message="c"):
        for rel, data in files.items():
            path = os.path.join(self.repo, *rel.split("/"))
            if data is None:
                os.remove(path)
                continue
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write(data)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def test_added_files_against_the_first_parent(self):
        root = self.commit({"actions/old.json": "{}", "README.md": "x"})
        self.assertEqual(ship.added_action_files(self.repo, root), [], "a root commit adds nothing to ship")
        c1 = self.commit({"actions/a.json": "{}", "actions/old.json": "{\"x\": 1}", "actions/sub/b.json": "{}",
                          "actions/README.md": "x", "drafts/c.json": "{}"})
        self.assertEqual(ship.added_action_files(self.repo, c1), ["actions/a.json"])
        c2 = self.commit({"actions/a.json": None})
        self.assertEqual(ship.added_action_files(self.repo, c2), [])
        # A rename is a removal and an addition: the new name counts as added.
        self.git("mv", "actions/old.json", "actions/new.json")
        self.git("commit", "-q", "-m", "rename")
        self.assertEqual(ship.added_action_files(self.repo, self.git("rev-parse", "HEAD")), ["actions/new.json"])
        # A merge commit: the files the branch adds against main before the merge.
        self.git("checkout", "-q", "-b", "pr")
        self.commit({"actions/m.json": "{}"})
        self.git("checkout", "-q", "main")
        self.commit({"actions/on-main.json": "{}"})
        self.git("merge", "-q", "--no-ff", "-m", "merge", "pr")
        self.assertEqual(ship.added_action_files(self.repo, self.git("rev-parse", "HEAD")), ["actions/m.json"])
        self.assertIsNone(ship.blob(self.repo, "f" * 40, "actions/m.json"))
        self.assertFalse(ship.commit_exists(self.repo, "f" * 40))


class SeamTest(unittest.TestCase):
    def setUp(self):
        self.lane = registry.get(LANE)

    def t1_job(self):
        job = ship.Ship(self.lane, [self.lane], "a" * 40, "refs/heads/live/dryrun-noop", ROOT, OWNER, "true", "true",
                        None)
        self.assertEqual((job.mode, job.branch, job.tier), ("t1", "live/dryrun-noop", "T1"))
        return job

    def t1_rule(self, job, statuses=(), trust_text=None, pr=None, bot=APP_BOT, now=None):
        pr = pr or {"number": 1, "merged_at": ship.iso(T0), "head": {"sha": "c" * 40},
                    "merged_by": {"login": APP_BOT}}
        trust_text = trust_text if trust_text is not None else (
            "agents:\n  - id: %s\n    level: L2\n    first_wake: \"\"\n    lanes: \"dryrun:noop=L2\"\n"
            "    paused: no\n" % AGENT)
        job.now = now or T0
        with mock.patch.object(ship.github, "list_statuses", return_value=list(statuses)), \
                mock.patch.object(ship.sc, "read", return_value=(trust_text, "t1")), \
                mock.patch.dict(os.environ, {"MKT_CONTROL_BOT_LOGIN": bot}):
            try:
                job.t1_approval(pr, {"brief_id": BID, "agent": AGENT})
            except ship.Refusal as r:
                return r.rule
        return None

    @staticmethod
    def gate_status(state="success", description="pass 9/10: clear #1", hours=1.0, login=APP_BOT):
        when = T0 - datetime.timedelta(hours=hours)
        return {"context": "gate/t1", "state": state, "description": description, "created_at": ship.iso(when),
                "creator": {"login": login}}

    @staticmethod
    def check_status(state="success", login=APP_BOT, pr=1):
        return {"context": "control/check", "state": state, "description": "pass #%d" % pr, "creator": {"login": login},
                "created_at": ship.iso(T0 - datetime.timedelta(hours=2))}

    def test_t1_reads_the_gate_t1_pass_and_the_l2_hold(self):
        job = self.t1_job()
        cc = self.check_status()
        self.assertIsNone(self.t1_rule(job, [self.gate_status(), cc]))
        self.assertIsNone(self.t1_rule(job, [self.gate_status(hours=72), cc]))
        self.assertEqual(self.t1_rule(job, [self.gate_status(hours=73), cc]), "t1-gate-too-old")
        self.assertEqual(self.t1_rule(job, [self.gate_status(hours=-1), cc]), "t1-gate-too-old")
        self.assertEqual(self.t1_rule(job, [cc]), "t1-gate")
        self.assertEqual(self.t1_rule(job, [self.gate_status(description="pass 7/10: weak #1"), cc]), "t1-gate")
        self.assertEqual(self.t1_rule(job, [self.gate_status(state="failure", description="below 8: 5/10 #1"), cc]),
                         "t1-gate")
        self.assertEqual(self.t1_rule(job, [self.gate_status(login="mkt-bot"), cc]), "t1-gate")
        at_l1 = "agents:\n  - id: %s\n    level: L1\n    lanes: \"dryrun:noop=L2\"\n" % AGENT
        self.assertEqual(self.t1_rule(job, [self.gate_status(), cc], trust_text=at_l1), "t1-not-l2")
        no_entry = "agents:\n  - id: %s\n    level: L2\n    lanes: \"\"\n" % AGENT
        self.assertEqual(self.t1_rule(job, [self.gate_status(), cc], trust_text=no_entry), "t1-not-l2")
        self.assertEqual(self.t1_rule(job, [self.gate_status(), cc], trust_text="agents: [broken"),
                         "t1-trust-unreadable")

    def test_t1_trusts_only_the_app_and_this_pull_request(self):
        # Regression (F4): any workflow's GITHUB_TOKEN posts as github-actions[bot], so a "pass
        # 10/10" or a control/check success from that login proves nothing.
        job = self.t1_job()
        cc = self.check_status()
        forged_gate = self.gate_status(description="pass 10/10 by head_pmm #1", login="github-actions[bot]")
        self.assertEqual(self.t1_rule(job, [forged_gate, cc]), "t1-gate")
        self.assertEqual(self.t1_rule(job, [self.gate_status(), self.check_status(login="github-actions[bot]")]),
                         "t1-control-check")
        self.assertEqual(self.t1_rule(job, [self.gate_status(), self.check_status(state="failure")]),
                         "t1-control-check")
        # The App's control/check for another pull request with the same head (an owner-branch
        # pull request into main gets "precheck not-applicable") does not count here.
        self.assertEqual(self.t1_rule(job, [self.gate_status(), self.check_status(pr=2)]), "t1-control-check")
        # A pass posted for another pull request with the same head (F8) does not count here.
        self.assertEqual(self.t1_rule(job, [self.gate_status(description="pass 9/10 by head_pmm #2"), cc]), "t1-gate")
        # No App login configured: nothing on live/ ships.
        self.assertEqual(self.t1_rule(job, [self.gate_status(), cc], bot=""), "t1-gate")
        self.assertEqual(self.t1_rule(job, [self.gate_status(), cc], bot="github-actions[bot]"), "t1-gate")
        # Merged by anyone but the App (t1_merge.py): refused (F5).
        pr = {"number": 1, "merged_at": ship.iso(T0), "head": {"sha": "c" * 40}, "merged_by": {"login": OWNER}}
        self.assertEqual(self.t1_rule(job, [self.gate_status(), cc], pr=pr), "t1-merged-by")
        # A re-run more than 72 hours after the gate/t1 pass never ships (F1).
        self.assertEqual(self.t1_rule(job, [self.gate_status(hours=1), cc],
                                      now=T0 + datetime.timedelta(hours=71, seconds=1)), "approval-expired")
        self.assertIsNone(self.t1_rule(job, [self.gate_status(hours=1), cc], now=T0 + datetime.timedelta(hours=71)))

    def test_t1_uses_the_gate_t1_functions_and_no_hook(self):
        # One set of T1 rules: ship.py calls control.gate_t1 itself. No optional module can
        # replace the gate/t1 and L2 checks (the build-time hook control.t1_gate is gone).
        from control import gate_t1
        self.assertIs(ship.gate_t1, gate_t1)
        self.assertFalse(hasattr(ship, "T1_HOOK"))
        for rule in ("t1-not-built", "t1-gate-error", "t1-refused"):
            self.assertNotIn(rule, ship.RULES)
        job = self.t1_job()
        with mock.patch.dict(sys.modules, {"control.t1_gate": mock.Mock(ship_approval=mock.Mock(return_value=None))}):
            self.assertEqual(self.t1_rule(job, [self.check_status()]), "t1-gate")

    def test_any_other_ref_is_a_setup_error(self):
        for ref in ("refs/heads/claude/make/x", "refs/heads/live/other", "refs/tags/v1", ""):
            with self.subTest(ref=ref):
                with self.assertRaises(ship.SetupError):
                    ship.Ship(self.lane, [self.lane], "a" * 40, ref, ROOT, OWNER, "true", "", None)

    def test_the_key_leaves_the_environment(self):
        env = {"MKT_LANE_DRYRUN_NOOP_KEY": "k", "OTHER": "x"}
        self.assertEqual(ship.take_key(self.lane, env), "k")
        self.assertEqual(env, {"OTHER": "x"})
        self.assertIsNone(ship.take_key(self.lane, {"MKT_LANE_DRYRUN_NOOP_KEY": ""}))

    def test_the_cli_refuses_an_unknown_lane_and_a_bad_sha(self):
        # reddit:wl is a WL lane of the design that the template's policy/lanes.yaml does not hold; a
        # product may register it with scripts/new_lane.sh, so there the lane is one no registry holds.
        unknown = "nolane:wl" if IN_PRODUCT else "reddit:wl"
        with mock.patch("sys.stderr"):
            self.assertEqual(ship.main(["--lane", unknown, "--sha", "a" * 40, "--ref", "refs/heads/main"]), 2)
            self.assertEqual(ship.main(["--lane", LANE, "--sha", "not-a-sha", "--ref", "refs/heads/main"]), 2)
            self.assertEqual(ship.main(["--lane", LANE, "--sha", "a" * 40, "--ref", "refs/heads/main", "--now", "x"]), 2)
            self.assertEqual(undo.main(["--lane", unknown, "--action-id", BID]), 2)

    def test_parse_time(self):
        self.assertEqual(ship.parse_time("2026-10-20T12:00:00Z"), T0)
        self.assertEqual(ship.parse_time("2026-10-20T14:00:00+02:00"), T0)
        self.assertEqual(ship.parse_time("2026-10-20T12:00:00.123Z"), T0)
        for bad in (None, "", "2026-10-20", "yesterday", "2026-13-40T00:00:00Z"):
            self.assertIsNone(ship.parse_time(bad), bad)

    def test_takedown_ids(self):
        state = {"takedowns": [{"action_id": BID, "lane": LANE}, {"id": "B-2026w43-02"}, {"action_id": "../x"}, "junk",
                               {"action_id": "B-2026w43-03", "lane": "reddit:wl"}]}
        self.assertEqual(undo.takedown_ids(state), {BID, "B-2026w43-02", "B-2026w43-03"})
        self.assertEqual(undo.takedown_ids(state, LANE), {BID, "B-2026w43-02"})
        self.assertEqual(undo.takedown_ids({}), set())


if __name__ == "__main__":
    unittest.main()
