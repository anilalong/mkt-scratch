"""ship-dryrun-noop.yml end to end: the rendered workflow file run by the local Actions runner
(tests/integration/actions_runner.py, with the lane environment of tests/lanes/support.py) against a
local origin whose main is this working tree, the fake gh and the fake control-state. No network.

Covers every refusal of scripts/control/ship.py (wrong lane, not merged, not on main, no owner
approval, an approval 73 hours old, hash mismatch, kill rows by agent, lane, pod, channel and all,
freezes, pause_72h, the lane switch off), files added versus changed versus removed, a revert push,
an idempotent re-run, vendor failure and in-doubt attempts, and the tokens every write carries.
"""

import datetime
import json
import re
import shutil
import tempfile
import unittest

from tests.lanes import support as s
from tests.lanes.support import (AGENT, APP_TOKEN, BOT, ENABLED, KEY, LANE, LEDGER, ON, OWNER, POD, T1, FakeGh,
                                 LaneRunner, Origin, action_bytes, call, control_state, control_state_writes,
                                 kill_yaml, ledger_rows, ledger_text, pages, pr_files, result_of, review,
                                 sha256, ship_routes, utc_now)
from tests.repo_state import seed_read

from lanes import base, registry  # noqa: E402  (scripts/ is on sys.path through support)


class Outcome(object):
    def __init__(self, run, fake):
        self.run = run
        self.result = run.jobs["ship"]["result"] if "ship" in run.jobs else None
        self.rows = ledger_rows(fake.file(LEDGER))
        self.pages = pages(fake)
        self.writes = control_state_writes(fake)
        self.calls = fake.calls()
        self.out = result_of(run, "ship", "ship") if self.result != "skipped" else None
        self.ledger = fake.file(LEDGER)

    def decisions(self):
        return [(f["path"].split("/")[-1][:-5], f["decision"], f["rule"]) for f in (self.out or {}).get("files", [])]


def two_lanes():
    """policy/lanes.yaml as shipped with a second registered lane, dryrun:other, for the other-lane case."""
    lanes = [lane.as_dict() for lane in registry.parse(seed_read("policy/lanes.yaml"))]
    other = dict(lanes[0])
    n = registry.names("dryrun:other")
    other.update({"id": "dryrun:other", "slug": n["slug"], "environment": n["environment"],
                  "key_variable": n["key_variable"], "enabled_variable": n["enabled_variable"],
                  "t1_variable": n["t1_variable"]})
    return registry.render(lanes + [other])


class ShipFlowCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="mkt-lane-ship-")
        cls.origin = Origin(cls.tmp, {"policy/lanes.yaml": two_lanes()})

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.case = tempfile.mkdtemp(prefix="case-", dir=self.tmp)

    def merge(self, **kw):
        bid = self.origin.next_brief()
        files = kw.pop("files", None)
        merge, head, base_sha = self.origin.merge(files if files is not None else pr_files(bid, **kw))
        return bid, merge, head, base_sha

    def ship(self, merge, head, base_sha="", routes=None, cs=None, variables=None, ref="refs/heads/main", **rkw):
        with FakeGh(routes if routes is not None else ship_routes(merge, head, **rkw), cs or control_state()) as fake:
            run = LaneRunner(self.case, self.origin.bare, fake, variables if variables is not None else ON) \
                .ship(merge, base_sha, ref=ref)
            return Outcome(run, fake)

    def assertRefused(self, o, rule, line=True, page=True, before=0):
        """before: rows the ledger held before the run."""
        self.assertEqual(o.result, "failure", o.run.text())
        self.assertEqual([d[1:] for d in o.decisions()], [("refused", rule)], o.run.text())
        events = [r[7] for r in o.rows][before:]
        self.assertEqual(events, ["refused: " + rule] if line else [], o.run.text())
        self.assertNotIn("started", events)
        self.assertEqual(len(o.pages), 1 if page else 0)
        if page:
            body = o.pages[0]["body"]
            self.assertIn("refused (%s)" % rule, body["title"])
            self.assertTrue(body["title"].startswith("page: ship "))
            self.assertEqual(body["labels"], ["page"])
            self.assertIn("@%s" % OWNER, body["body"])
            self.assertEqual(o.pages[0]["token"], APP_TOKEN)
        # Nothing reached the adapter.
        self.assertIsNone(o.out["files"][0]["record"])
        for w in o.writes:
            self.assertEqual(w["token"], APP_TOKEN)

    def assertShipped(self, o, bid):
        self.assertEqual(o.result, "success", o.run.text())
        self.assertEqual(o.decisions(), [(bid, "shipped", "")], o.run.text())
        self.assertEqual([r[7] for r in o.rows], ["started", "shipped"])
        self.assertEqual(o.pages, [])


class ShipTest(ShipFlowCase):
    def test_an_approved_merge_ships_once_and_a_rerun_skips(self):
        bid, merge, head, base_sha = self.merge()
        o = self.ship(merge, head, base_sha)
        self.assertShipped(o, bid)
        started, shipped = o.rows
        raw = action_bytes(bid)
        ref = "noop-" + sha256(base.canonical(call()))[:16]
        self.assertEqual(shipped[1:], [bid, LANE, AGENT, "12", merge, sha256(raw), "shipped", ref])
        self.assertEqual(started[1:8], [bid, LANE, AGENT, "12", merge, sha256(raw), "started"])
        self.assertEqual(len(o.writes), 2)
        self.assertEqual({w["token"] for w in o.writes}, {APP_TOKEN})
        self.assertTrue(all(w["body"]["message"].startswith("ship-dryrun-noop: ledger actions, ") for w in o.writes))
        record = o.out["files"][0]["record"]
        self.assertEqual(record, {"would": "create", "target": "hero-banner", "fields": ["headline"],
                                  "key_present": True, "network": False})
        # The REST reads carried the App token too.
        self.assertEqual({c["token"] for c in o.calls}, {APP_TOKEN})
        # The re-run of the same push: already shipped, nothing written, nothing paged.
        again = self.ship(merge, head, base_sha, cs=control_state(ledger=o.ledger))
        self.assertEqual(again.result, "success", again.run.text())
        self.assertEqual(again.decisions(), [(bid, "skipped", "already-shipped")])
        self.assertEqual(again.writes, [])
        self.assertEqual(again.pages, [])
        self.assertEqual(again.out["files"][0]["ref"], ref)

    def test_a_squash_merge_ships(self):
        bid = self.origin.next_brief()
        merge, head, base_sha = self.origin.merge(pr_files(bid), squash=True)
        self.assertShipped(self.ship(merge, head, base_sha), bid)

    def test_added_versus_changed_versus_removed(self):
        bid1, merge1, head1, base1 = self.merge()
        self.assertShipped(self.ship(merge1, head1, base1), bid1)
        # A merge that changes the first action file and adds a second one ships only the second.
        bid2 = self.origin.next_brief()
        files = pr_files(bid2)
        files["actions/%s.json" % bid1] = action_bytes(bid1, call_obj=call(target="changed"))
        merge2, head2, base2 = self.origin.merge(files)
        o = self.ship(merge2, head2, base2)
        self.assertShipped(o, bid2)
        self.assertEqual(len(o.out["files"]), 1)
        # A merge that removes the second file ships nothing and calls nothing.
        merge3, head3, base3 = self.origin.merge({"actions/%s.json" % bid2: None})
        o = self.ship(merge3, head3, base3)
        self.assertEqual(o.result, "success", o.run.text())
        self.assertEqual(o.out["files"], [])
        self.assertEqual([c for c in o.calls if "/pulls" in c["path"] or "/contents/" in c["path"]], [])
        self.assertEqual(o.writes, [])

    def test_a_revert_push_ships_nothing(self):
        bid, merge, head, base_sha = self.merge()
        revert = self.origin.revert(merge)
        o = self.ship(revert, head, merge)
        self.assertEqual(o.result, "success", o.run.text())
        self.assertEqual(o.out["files"], [])
        self.assertEqual(o.writes, [])
        self.assertEqual(o.pages, [])
        # Reverting the revert adds the file again: it needs its own approved merge, and an id
        # that already shipped never ships twice.
        shipped = self.ship(merge, head, base_sha)
        self.assertShipped(shipped, bid)
        again = self.origin.revert(revert)
        o = self.ship(again, head, revert, cs=control_state(ledger=shipped.ledger),
                      routes=ship_routes(again, head, pulls=[]))
        self.assertEqual(o.decisions(), [(bid, "skipped", "already-shipped")])
        self.assertEqual(o.writes, [])


class LaneAndFileRefusalTest(ShipFlowCase):
    def test_a_file_for_an_unregistered_lane_is_refused_and_paged_without_a_line(self):
        _bid, merge, head, base_sha = self.merge(lane="reddit:wl")
        self.assertRefused(self.ship(merge, head, base_sha), "unknown-lane", line=False)

    def test_a_file_for_another_registered_lane_is_left_to_that_lane(self):
        bid, merge, head, base_sha = self.merge(lane="dryrun:other")
        o = self.ship(merge, head, base_sha)
        self.assertEqual(o.result, "success", o.run.text())
        self.assertEqual(o.decisions(), [(bid, "skipped", "other-lane")])
        self.assertEqual((o.writes, o.pages), ([], []))
        self.assertEqual([c for c in o.calls if "/pulls" in c["path"]], [])

    def test_an_unreadable_action_file_is_refused(self):
        bid = self.origin.next_brief()
        files = pr_files(bid, raw=b"{not json")
        merge, head, base_sha = self.origin.merge(files)
        self.assertRefused(self.ship(merge, head, base_sha), "invalid-action", line=False)

    def test_a_file_named_for_another_brief_is_refused(self):
        bid = self.origin.next_brief()
        other = self.origin.next_brief()
        files = pr_files(bid, raw=action_bytes(other))
        merge, head, base_sha = self.origin.merge(files)
        self.assertRefused(self.ship(merge, head, base_sha), "invalid-action", line=False)

    def test_an_agent_off_the_lane_is_refused(self):
        _bid, merge, head, base_sha = self.merge(agent="content_writer")
        self.assertRefused(self.ship(merge, head, base_sha), "agent-not-on-lane")

    def test_the_adapter_refuses_a_bad_call_and_a_bad_undo(self):
        _bid, merge, head, base_sha = self.merge(call_obj=call(op="explode"))
        self.assertRefused(self.ship(merge, head, base_sha), "invalid-call")
        _bid, merge, head, base_sha = self.merge(undo={"simulate": "sometimes"})
        self.assertRefused(self.ship(merge, head, base_sha), "invalid-undo")

    def test_personal_data_in_the_file_is_refused(self):
        _bid, merge, head, base_sha = self.merge(call_obj=call(payload={"to": "jane.doe@acme-corp.com"}))
        o = self.ship(merge, head, base_sha)
        self.assertRefused(o, "pii")
        self.assertNotIn("jane", json.dumps(o.pages) + (o.ledger or ""))


class MergeRefusalTest(ShipFlowCase):
    def test_not_the_merge_commit_of_a_merged_pull_request(self):
        _bid, merge, head, base_sha = self.merge()
        self.assertRefused(self.ship(merge, head, base_sha, pulls=[]), "not-merged")
        self.assertRefused(self.ship(merge, head, base_sha, merged=False), "not-merged")
        self.assertRefused(self.ship(merge, head, base_sha, base_ref="release"), "not-merged")

    def test_two_pull_requests_for_one_merge_commit(self):
        _bid, merge, head, base_sha = self.merge()
        routes = ship_routes(merge, head)
        pr = routes[1]["body"]
        routes[0]["pages"] = [[pr, dict(pr, number=13)]]
        self.assertRefused(self.ship(merge, head, base_sha, routes=routes), "ambiguous-pr")

    def test_a_merge_commit_no_longer_on_main(self):
        _bid, merge, head, base_sha = self.merge()
        self.assertRefused(self.ship(merge, head, base_sha, compare="diverged", behind_by=2), "not-on-main")

    def test_no_owner_approval(self):
        _bid, merge, head, base_sha = self.merge()
        when = utc_now() - datetime.timedelta(hours=2)
        for name, reviews in (
                ("none", []),
                ("the bot approved", [review("APPROVED", when, head, login=BOT)]),
                ("the owner only commented", [review("COMMENTED", when, head)]),
                ("pending", [{"id": 1, "user": {"login": OWNER}, "state": "PENDING", "commit_id": head}])):
            with self.subTest(case=name):
                self.assertRefused(self.ship(merge, head, base_sha, reviews=reviews), "no-owner-approval")

    def test_an_approval_after_the_merge_does_not_count(self):
        _bid, merge, head, base_sha = self.merge()
        merged_at = utc_now() - datetime.timedelta(hours=1)
        reviews = [review("APPROVED", merged_at + datetime.timedelta(minutes=5), head)]
        self.assertRefused(self.ship(merge, head, base_sha, merged_at=merged_at, reviews=reviews), "no-owner-approval")

    def test_an_approval_73_hours_before_the_merge_is_refused_and_72_ships(self):
        bid, merge, head, base_sha = self.merge()
        self.assertRefused(self.ship(merge, head, base_sha, approved_hours=73), "approval-too-old")
        self.assertShipped(self.ship(merge, head, base_sha, approved_hours=72), bid)
        self.assertShipped(self.ship(merge, head, base_sha, approved_hours=71.9), bid)

    def test_the_owner_withdrew_the_approval(self):
        _bid, merge, head, base_sha = self.merge()
        merged_at = utc_now() - datetime.timedelta(minutes=10)
        for state in ("CHANGES_REQUESTED", "DISMISSED"):
            with self.subTest(state=state):
                reviews = [review("APPROVED", merged_at - datetime.timedelta(hours=3), head, rid=1),
                           review(state, merged_at - datetime.timedelta(hours=1), head, rid=2)]
                self.assertRefused(self.ship(merge, head, base_sha, merged_at=merged_at, reviews=reviews),
                                   "approval-withdrawn")

    def test_an_approval_on_an_earlier_head_is_refused(self):
        _bid, merge, head, base_sha = self.merge()
        merged_at = utc_now() - datetime.timedelta(minutes=10)
        reviews = [review("APPROVED", merged_at - datetime.timedelta(hours=1), "f" * 40)]
        self.assertRefused(self.ship(merge, head, base_sha, merged_at=merged_at, reviews=reviews),
                           "approval-not-on-head")

    def test_a_merge_by_anyone_but_you_ships_nothing(self):
        # Regression (F5): your merge is the approval; mkt-bot can merge a pull request you approved.
        bid, merge, head, base_sha = self.merge()
        for who in ("mkt-bot", "mkt-control[bot]"):
            with self.subTest(merged_by=who):
                self.assertRefused(self.ship(merge, head, base_sha, merged_by=who), "not-owner-merge")
        self.assertShipped(self.ship(merge, head, base_sha, merged_by=OWNER.upper()), bid)

    def test_a_re_run_more_than_72_hours_after_the_merge_ships_nothing(self):
        # Regression (F1): GitHub lets a refused run be re-run for 30 days with the same commit.
        bid, merge, head, base_sha = self.merge()
        old = utc_now() - datetime.timedelta(hours=73)
        self.assertRefused(self.ship(merge, head, base_sha, merged_at=old), "approval-expired")
        o = self.ship(merge, head, base_sha, merged_at=utc_now() - datetime.timedelta(days=25))
        self.assertRefused(o, "approval-expired")
        self.assertIn("prepare the action again in a new brief", o.pages[0]["body"]["body"])
        self.assertShipped(self.ship(merge, head, base_sha, merged_at=utc_now() - datetime.timedelta(hours=71)), bid)

    def test_a_t3_brief_or_label_never_ships(self):
        # Regression (F6): the card is the doer's; the brief on main says T3.
        bid = self.origin.next_brief()
        self.origin.write({"briefs/%s.md" % bid: s.brief_for(bid, tier="T3")})
        self.origin.git(["add", "-A"])
        self.origin.git(["commit", "-q", "-m", "plan: a T3 brief"])
        self.origin.git(["push", "-q", "origin", "main:refs/heads/main"])
        merge, head, base_sha = self.origin.merge(pr_files(bid))
        self.assertRefused(self.ship(merge, head, base_sha), "brief-tier")
        _bid, merge, head, base_sha = self.merge()
        self.assertRefused(self.ship(merge, head, base_sha, labels=("T3",)), "t3-label")
        bid = self.origin.next_brief()
        merge, head, base_sha = self.origin.merge(pr_files(bid), brief=False)
        self.assertRefused(self.ship(merge, head, base_sha), "brief-missing")
        bid = self.origin.next_brief()
        self.origin.write({"briefs/%s.md" % bid: s.brief_for(bid, agent="head_pmm")})
        self.origin.git(["add", "-A"])
        self.origin.git(["commit", "-q", "-m", "plan: another owner"])
        self.origin.git(["push", "-q", "origin", "main:refs/heads/main"])
        merge, head, base_sha = self.origin.merge(pr_files(bid))
        self.assertRefused(self.ship(merge, head, base_sha), "brief-owner")

    def test_the_login_compare_ignores_case(self):
        bid, merge, head, base_sha = self.merge()
        merged_at = utc_now() - datetime.timedelta(minutes=10)
        reviews = [review("APPROVED", merged_at - datetime.timedelta(hours=1), head, login=OWNER.upper())]
        self.assertShipped(self.ship(merge, head, base_sha, merged_at=merged_at, reviews=reviews), bid)

    def test_no_owner_login_refuses_and_pages_without_a_mention(self):
        _bid, merge, head, base_sha = self.merge()
        variables = dict(ON)
        del variables["MKT_OWNER_LOGIN"]
        o = self.ship(merge, head, base_sha, variables=variables)
        self.assertEqual(o.decisions()[0][1:], ("refused", "no-owner-login"))
        self.assertEqual(len(o.pages), 1)
        self.assertNotIn("assignees", o.pages[0]["body"])
        self.assertIn("nobody was mentioned", o.pages[0]["body"]["body"])


class CardRefusalTest(ShipFlowCase):
    def test_a_hash_mismatch_is_refused(self):
        bid = self.origin.next_brief()
        files = pr_files(bid, card_hash=sha256(b"another file"))
        merge, head, base_sha = self.origin.merge(files)
        self.assertRefused(self.ship(merge, head, base_sha), "hash-mismatch")

    def test_a_file_changed_after_the_card_is_refused(self):
        bid = self.origin.next_brief()
        files = pr_files(bid)
        files["actions/%s.json" % bid] = action_bytes(bid, call_obj=call(target="edited-after-the-card"))
        merge, head, base_sha = self.origin.merge(files)
        self.assertRefused(self.ship(merge, head, base_sha), "hash-mismatch")

    def test_the_card_must_bind_the_action(self):
        for rule, over in (("card-tier", {"tier": "T3"}), ("card-status", {"status": "failed"}),
                           ("card-agent", {"agent": "head_pmm"})):
            with self.subTest(rule=rule):
                _bid, merge, head, base_sha = self.merge(card_over=over)
                self.assertRefused(self.ship(merge, head, base_sha), rule)

    def test_a_missing_card_is_refused(self):
        bid = self.origin.next_brief()
        files = pr_files(bid)
        del files["cards/%s.md" % bid]
        merge, head, base_sha = self.origin.merge(files)
        self.assertRefused(self.ship(merge, head, base_sha), "card-missing")


class ControlStateRefusalTest(ShipFlowCase):
    @classmethod
    def setUpClass(cls):
        ShipFlowCase.setUpClass()
        cls.bid = cls.origin.next_brief()
        cls.merge_sha, cls.head, cls.base_sha = cls.origin.merge(pr_files(cls.bid))

    def ship_with(self, kill=None, state=None):
        return self.ship(self.merge_sha, self.head, self.base_sha, cs=control_state(kill=kill, state=state))

    def test_kill_rows_that_cover_the_action(self):
        for name, row in (
                ("all", {"scope": "all"}),
                ("agent", {"scope": "agent", "target": AGENT}),
                ("pod", {"scope": "pod", "target": POD}),
                ("lane id", {"scope": "lane", "target": LANE}),
                ("lane slug (what the kill dispatch can write)", {"scope": "lane", "target": "dryrun-noop"}),
                ("channel", {"scope": "channel", "target": "dryrun"})):
            # Every other matching case: test_lanes_ship_unit.MatchingTest.
            with self.subTest(row=name):
                self.assertRefused(self.ship_with(kill=kill_yaml(row)), "kill-row")

    def test_kill_rows_that_do_not_cover_the_action(self):
        rows = [{"scope": "agent", "target": "content_writer"}, {"scope": "pod", "target": "paid"},
                {"scope": "lane", "target": "reddit:wl"}, {"scope": "lane", "target": LANE, "agents": "content_writer"},
                {"scope": "channel", "target": "email"}]
        self.assertShipped(self.ship_with(kill=kill_yaml(*rows)), self.bid)

    def test_an_unreadable_kill_file_fails_closed(self):
        self.assertRefused(self.ship_with(kill="rows:\n  - scope: everything\n"), "kill-unreadable")
        cs = control_state()
        del cs[s.KILL]
        self.assertRefused(self.ship(self.merge_sha, self.head, self.base_sha, cs=cs), "kill-unreadable")

    def test_freezes(self):
        for name, row in (("lane", {"scope": "lane", "target": LANE}), ("agent", {"scope": "agent", "target": AGENT})):
            with self.subTest(freeze=name):
                row = dict(row, control="compliance_policy_reviewer", reason="drill", by="control-sweep",
                           at="2026-10-20T07:17:00Z")
                self.assertRefused(self.ship_with(state={"freezes": [row]}), "freeze")
        other = {"scope": "lane", "target": "reddit:wl", "control": "compliance_policy_reviewer", "reason": "x"}
        self.assertShipped(self.ship_with(state={"freezes": [other]}), self.bid)

    def test_pause_72h(self):
        self.assertRefused(self.ship_with(state={"pause_72h": True}), "pause-72h")

    def test_a_takedown_row_stops_the_ship_whatever_its_dispatch(self):
        # Regression (F2): a ship refused earlier (kill row, pause, lane off) and then re-run after
        # a takedown row was added for the id must not go live.
        for extra in ({}, {"dispatched_at": "2026-10-20T08:47:00Z", "workflow": "undo-dryrun-noop.yml"}):
            row = dict({"action_id": self.bid, "lane": LANE, "reason": "unapproved claim",
                        "at": "2026-10-20T08:30:00Z", "by": "owner"}, **extra)
            with self.subTest(dispatched=bool(extra)):
                self.assertRefused(self.ship_with(state={"takedowns": [row]}), "takedown")
        other = {"action_id": "B-2026w43-77", "lane": LANE, "reason": "x", "at": "2026-10-20T08:30:00Z", "by": "owner"}
        self.assertShipped(self.ship_with(state={"takedowns": [other]}), self.bid)

    def test_an_unreadable_state_file_fails_closed(self):
        cs = control_state()
        cs[s.STATE] = {"content": "{not json", "sha": "s1"}
        self.assertRefused(self.ship(self.merge_sha, self.head, self.base_sha, cs=cs), "state-unreadable")

    def test_an_open_attempt_is_never_retried(self):
        row = ["2026-10-20T08:00:00Z", self.bid, LANE, AGENT, "12", self.merge_sha, "x" * 64, "started", ""]
        o = self.ship(self.merge_sha, self.head, self.base_sha, cs=control_state(ledger=ledger_text([row])))
        self.assertRefused(o, "in-doubt", before=1)
        self.assertEqual(o.rows[0][7], "started")

    def test_a_started_line_that_cannot_be_written_sends_nothing(self):
        routes = ship_routes(self.merge_sha, self.head) + [
            {"method": "PUT", "path": "repos/acme/mkt/contents/control/ledger/actions.md", "status": 403,
             "body": {"message": "Resource not accessible by integration"}}]
        o = self.ship(self.merge_sha, self.head, self.base_sha, routes=routes)
        self.assertEqual(o.result, "failure")
        self.assertEqual([d[1:] for d in o.decisions()], [("refused", "ledger-unwritable")])
        self.assertIsNone(o.out["files"][0]["record"])
        self.assertEqual(len(o.pages), 1)


class SwitchTest(ShipFlowCase):
    @classmethod
    def setUpClass(cls):
        ShipFlowCase.setUpClass()
        cls.bid = cls.origin.next_brief()
        cls.merge_sha, cls.head, cls.base_sha = cls.origin.merge(pr_files(cls.bid))

    def test_a_shut_lane_starts_nothing(self):
        for name, variables in (("lane unset", {"MKT_CONTROL_ENABLED": "true", "MKT_OWNER_LOGIN": OWNER}),
                                ("lane false", dict(ON, **{ENABLED: "false"})),
                                ("lane with a space", dict(ON, **{ENABLED: " true"})),
                                ("control plane off", dict(ON, MKT_CONTROL_ENABLED=""))):
            with self.subTest(case=name):
                o = self.ship(self.merge_sha, self.head, self.base_sha, variables=variables)
                self.assertEqual(o.result, "skipped")
                self.assertEqual(o.calls, [])

    def test_a_case_variant_of_the_lane_switch_is_refused_and_paged(self):
        o = self.ship(self.merge_sha, self.head, self.base_sha, variables=dict(ON, **{ENABLED: "TRUE"}))
        self.assertRefused(o, "lane-off")
        self.assertEqual([c for c in o.calls if "/pulls" in c["path"]], [])

    def test_a_case_variant_of_the_control_switch_stops_before_the_token(self):
        o = self.ship(self.merge_sha, self.head, self.base_sha, variables=dict(ON, MKT_CONTROL_ENABLED="TRUE"))
        self.assertEqual(o.result, "failure")
        self.assertIn("step Mint the mkt-control token: skipped", o.run.text())
        self.assertEqual(o.calls, [])

    def test_the_t1_branch_starts_only_with_the_t1_switch_and_gets_no_secret_off_main(self):
        self.origin.branch("live/dryrun-noop", self.merge_sha)
        o = self.ship(self.merge_sha, self.head, self.base_sha, ref="refs/heads/live/dryrun-noop")
        self.assertEqual(o.result, "skipped")
        # With the T1 switch on, the job starts, but the lane environment's branch rule (main)
        # gives a live/ run no secret until you add live/<slug> to it with T1.
        o = self.ship(self.merge_sha, self.head, self.base_sha, ref="refs/heads/live/dryrun-noop",
                      variables=dict(ON, **{T1: "true"}))
        self.assertEqual(o.result, "failure")
        self.assertIn("environment lane-dryrun-noop does not allow refs/heads/live/dryrun-noop", o.run.text())
        self.assertEqual(o.calls, [])

    def test_the_key_reaches_the_adapter_only_from_the_lane_environment(self):
        o = self.ship(self.merge_sha, self.head, self.base_sha)
        self.assertTrue(o.out["files"][0]["record"]["key_present"])
        with FakeGh(ship_routes(self.merge_sha, self.head), control_state()) as fake:
            secrets = {k: v for k, v in s.LANE_SECRETS.items() if k != KEY}
            run = LaneRunner(self.case, self.origin.bare, fake, ON,
                             environments={s.ENVIRONMENT: secrets}).ship(self.merge_sha, self.base_sha)
            out = result_of(run, "ship", "ship")
        self.assertFalse(out["files"][0]["record"]["key_present"])


class T1Test(ShipFlowCase):
    """A push to live/dryrun-noop after t1_merge.py merged a gated pull request: no owner review,
    the gate/t1 pass and the agent's L2 instead (once the lane environment allows live/)."""

    LIVE = "live/dryrun-noop"
    REF = "refs/heads/live/dryrun-noop"

    def trust(self, level="L2", lanes="dryrun:noop=L2"):
        """control/trust.yaml with the agent's row at level and lanes."""
        text = layout_trust()
        block = re.search(r"  - id: %s\n(    .*\n)+?    paused: no\n" % AGENT, text).group(0)
        row = block.replace("level: L0", "level: %s" % level).replace('lanes: ""', 'lanes: "%s"' % lanes)
        return text.replace(block, row)

    def t1(self, card_over=None, trust=None, hours=1.0, variables=None, statuses=None, merged_by=None,
           merged_minutes=5):
        self.origin.branch(self.LIVE)
        bid = self.origin.next_brief()
        over = {"tier": "T1"}
        over.update(card_over or {})
        merge, head, base_sha = self.origin.merge(pr_files(bid, card_over=over), target=self.LIVE)
        merged_at = utc_now() - datetime.timedelta(minutes=merged_minutes)
        gate_at = s.iso(merged_at - datetime.timedelta(hours=hours))
        if statuses is None:
            statuses = [
                {"context": "gate/t1", "state": "success", "description": "pass 9/10 by head_pmm #12",
                 "created_at": gate_at, "creator": {"login": s.APP_BOT}},
                {"context": "control/check", "state": "success", "description": "pass: 2 controls, tier T2 #12",
                 "created_at": gate_at, "creator": {"login": s.APP_BOT}}]
        routes = ship_routes(merge, head, merged_at=merged_at, reviews=[], base_ref=self.LIVE,
                             merged_by=merged_by) + [
            {"method": "GET", "path": "repos/acme/mkt/commits/%s/statuses" % head, "pages": [statuses]}]
        cs = control_state(trust=trust if trust is not None else self.trust())
        with FakeGh(routes, cs) as fake:
            run = LaneRunner(self.case, self.origin.bare, fake,
                             variables if variables is not None else dict(ON, **{T1: "true"}),
                             branches={s.ENVIRONMENT: (self.REF,)}).ship(merge, base_sha, ref=self.REF)
            return bid, Outcome(run, fake)

    def test_a_gated_t1_merge_ships_without_an_owner_review(self):
        bid, o = self.t1()
        self.assertShipped(o, bid)
        self.assertEqual(o.out["mode"], "t1")
        self.assertEqual([c for c in o.calls if c["path"].endswith("/reviews")], [])

    def test_t1_refusals(self):
        _bid, o = self.t1(trust=self.trust(level="L1"))
        self.assertRefused(o, "t1-not-l2")
        _bid, o = self.t1(hours=73)
        self.assertRefused(o, "t1-gate-too-old")
        _bid, o = self.t1(card_over={"tier": "T2"})
        self.assertRefused(o, "card-tier")

    def test_a_forged_gate_pass_from_any_workflow_token_ships_nothing(self):
        # Regression (F4): a workflow a writer pushed on a claude/ branch can post statuses on any
        # commit with its GITHUB_TOKEN (creator github-actions[bot]); only the App's count.
        forged = [{"context": "gate/t1", "state": "success", "description": "pass 10/10 by head_pmm #12",
                   "created_at": s.iso(utc_now() - datetime.timedelta(hours=1)),
                   "creator": {"login": "github-actions[bot]"}},
                  {"context": "control/check", "state": "success", "description": "pass #12",
                   "created_at": s.iso(utc_now() - datetime.timedelta(hours=1)),
                   "creator": {"login": "github-actions[bot]"}}]
        _bid, o = self.t1(statuses=forged)
        self.assertRefused(o, "t1-control-check")
        _bid, o = self.t1(statuses=forged[:1] + [dict(forged[1], creator={"login": s.APP_BOT})])
        self.assertRefused(o, "t1-gate")
        _bid, o = self.t1(variables=dict(ON, **{T1: "true", "MKT_CONTROL_BOT_LOGIN": ""}))
        self.assertRefused(o, "t1-gate")

    def test_only_the_app_merge_and_a_fresh_pass_ship(self):
        _bid, o = self.t1(merged_by=OWNER)
        self.assertRefused(o, "t1-merged-by")
        # A re-run 4 days after the gate/t1 pass (a merge 3 days ago, the pass 1 day before it).
        _bid, o = self.t1(hours=24, merged_minutes=72 * 60)
        self.assertRefused(o, "approval-expired")


def layout_trust():
    return s.layout("trust.yaml")


class OutcomeTest(ShipFlowCase):
    def test_a_vendor_failure_writes_failed_pages_and_may_be_re_run(self):
        bid, merge, head, base_sha = self.merge(call_obj=call(simulate="fail"))
        o = self.ship(merge, head, base_sha)
        self.assertEqual(o.result, "failure")
        self.assertEqual(o.decisions(), [(bid, "failed", "simulated-failure")])
        self.assertEqual([r[7] for r in o.rows], ["started", "failed: simulated-failure"])
        self.assertEqual(len(o.pages), 1)
        self.assertIn("failed", o.pages[0]["body"]["title"])
        again = self.ship(merge, head, base_sha, cs=control_state(ledger=o.ledger))
        self.assertEqual([r[7] for r in again.rows][-2:], ["started", "failed: simulated-failure"])

    def test_an_unknown_result_stays_open_and_a_re_run_refuses(self):
        bid, merge, head, base_sha = self.merge(call_obj=call(simulate="unknown"))
        o = self.ship(merge, head, base_sha)
        self.assertEqual(o.result, "failure")
        self.assertEqual(o.decisions(), [(bid, "in-doubt", "simulated-unknown")])
        self.assertEqual([r[7] for r in o.rows], ["started", "in-doubt: simulated-unknown"])
        self.assertIn("in doubt", o.pages[0]["body"]["title"])
        again = self.ship(merge, head, base_sha, cs=control_state(ledger=o.ledger))
        self.assertEqual(again.decisions(), [(bid, "refused", "in-doubt")])
        self.assertNotIn("started", [r[7] for r in again.rows][2:])

    def test_an_open_page_with_the_same_title_is_reused(self):
        _bid, merge, head, base_sha = self.merge(agent="content_writer")
        first = self.ship(merge, head, base_sha)
        title = first.pages[0]["body"]["title"]
        o = self.ship(merge, head, base_sha, issues=[{"number": 5, "title": title}])
        self.assertEqual(o.pages, [])
        self.assertEqual(o.out["files"][0]["page"], {"title": title, "number": 5, "reused": True})


if __name__ == "__main__":
    unittest.main()
