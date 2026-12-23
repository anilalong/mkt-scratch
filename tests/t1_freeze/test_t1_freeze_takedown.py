"""takedown_dispatch.py: each takedown row in control/state.json dispatches undo-<slug>.yml
(workflow_dispatch from main, input action_id) while its action is live and its lane is open,
then is marked dispatched through state_commit. A row closes on its outcome: an `undone` line in
control/ledger/actions.md, never its dispatch."""

import datetime
import json
import os
import subprocess
import unittest

from tests.control_lib.fakes import FakeGh
from tests.t1_freeze import support as s

from control import takedown_dispatch as td  # noqa: E402

R = s.R
STATE = "control-state:control/state.json"
LEDGER = "control-state:control/ledger/actions.md"
DISPATCH = R + "/actions/workflows/undo-dryrun-noop.yml/dispatches"
NOW = datetime.datetime(2026, 10, 20, 9, 0, 0, tzinfo=datetime.timezone.utc)
SCRIPT = os.path.join(s.ROOT, "scripts", "control", "takedown_dispatch.py")
OPEN = {"MKT_LANE_DRYRUN_NOOP_ENABLED": "true", "MKT_LANE_REDDIT_WL_ENABLED": "true"}
IDS = ("B-2026w43-02", "B-2026w43-03", "B-2026w43-04")


def row(action_id="B-2026w43-02", lane=s.LANE, at="2026-10-20T08:30:00Z", **over):
    r = {"action_id": action_id, "lane": lane, "reason": "unapproved claim C-9 is live", "at": at, "by": "owner"}
    r.update(over)
    return r


def line(action_id, event, when="2026-10-20T07:00:00Z", lane=s.LANE, undo=""):
    return "| %s | %s | %s | %s | 12 | %s | %s | %s | %s |\n" % (when, action_id, lane, s.AGENT, "a" * 40, "b" * 64,
                                                               event, undo)


def shipped(*ids, lane=s.LANE):
    """The actions ledger with a started and a shipped line for each id."""
    text = s.layout("ledger/actions.md")
    for aid in ids:
        text += line(aid, "started", lane=lane) + line(aid, "shipped", "2026-10-20T07:00:01Z", lane, "noop-1")
    return text


def files(rows, ledger=None):
    out = {STATE: {"content": s.state_text(takedowns=rows), "sha": "s0"}}
    if ledger is not False:
        text = ledger if ledger is not None else (shipped(*IDS) + "".join(
            line(a, "started", lane="reddit:wl") + line(a, "shipped", "2026-10-20T07:00:01Z", "reddit:wl", "r-1")
            for a in IDS))
        out[LEDGER] = {"content": text, "sha": "a0"}
    return out


def ok_routes():
    return [{"method": "POST", "path": DISPATCH, "status": 204, "body": None},
            {"method": "POST", "path": R + "/actions/workflows/undo-reddit-wl.yml/dispatches", "status": 204,
             "body": None}]


class TakedownTest(unittest.TestCase):
    def run_td(self, fake, dry_run=False, now=NOW, lanes=None, lane_vars=None):
        with s.no_session(), fake.patched():
            return td.run(dry_run=dry_run, now=now, lanes=lanes,
                          lane_vars=json.dumps(OPEN if lane_vars is None else lane_vars))

    def dispatches(self, fake):
        return [c for c in fake.calls() if c["method"] == "POST" and c["path"].endswith("/dispatches")]

    def state(self, fake):
        return json.loads(fake.file(STATE))

    def test_dispatches_once_then_marks(self):
        two = [s.LANE, "reddit:wl"]   # as if policy/lanes.yaml held reddit:wl with undo: yes
        with FakeGh(ok_routes(), files([row(), row("B-2026w43-03", lane="reddit:wl")])) as fake:
            res, code = self.run_td(fake, lanes=two)
            self.assertEqual(code, 0, res)
            self.assertEqual(res["dispatched"], ["B-2026w43-02", "B-2026w43-03"])
            self.assertTrue(res["marked"])
            calls = self.dispatches(fake)
            self.assertEqual([c["path"] for c in calls],
                             [DISPATCH, R + "/actions/workflows/undo-reddit-wl.yml/dispatches"])
            self.assertEqual(calls[0]["body"], {"ref": "main", "inputs": {"action_id": "B-2026w43-02"}})
            rows = self.state(fake)["takedowns"]
            self.assertEqual([(r["dispatched_at"], r["workflow"]) for r in rows],
                             [("2026-10-20T09:00:00Z", "undo-dryrun-noop.yml"), ("2026-10-20T09:00:00Z", "undo-reddit-wl.yml")])
            commits = fake.state()["commits"]
            self.assertEqual(len(commits), 1, "one control-state write marks every dispatched row")
            self.assertTrue(commits[0]["message"].startswith("heartbeat: "))

            # The undo run is under way: the next run (15 minutes later) sends nothing, writes nothing.
            res, code = self.run_td(fake, lanes=two, now=NOW + datetime.timedelta(minutes=15))
            self.assertEqual((res["dispatched"], res["waiting"], code), ([], ["B-2026w43-02", "B-2026w43-03"], 0))
            self.assertEqual(len(self.dispatches(fake)), 2)
            self.assertEqual(len(fake.state()["commits"]), 1)

    def test_an_undone_line_closes_the_row(self):
        ledger = shipped(*IDS) + line("B-2026w43-02", "undo-started: takedown", "2026-10-20T09:01:00Z") + \
            line("B-2026w43-02", "undone: takedown", "2026-10-20T09:01:01Z", undo="noop-1")
        rows = [row(dispatched_at="2026-10-20T09:00:00Z", workflow="undo-dryrun-noop.yml")]
        with FakeGh(ok_routes(), files(rows, ledger)) as fake:
            res, code = self.run_td(fake, now=NOW + datetime.timedelta(hours=3))
            self.assertEqual((res["done"], res["late"], res["dispatched"], code), (["B-2026w43-02"], [], [], 0))
            self.assertEqual(self.dispatches(fake), [])

    def test_a_dispatch_that_left_no_undo_line_is_sent_again(self):
        # The undo run never started or was lost: 45 minutes later the row is dispatched again,
        # and 90 minutes after `at` without an undone line it is late whatever dispatched_at says.
        rows = [row(at="2026-10-20T07:00:00Z", dispatched_at="2026-10-20T07:47:00Z", workflow="undo-dryrun-noop.yml")]
        with FakeGh(ok_routes(), files(rows)) as fake:
            res, code = self.run_td(fake, now=NOW)
            self.assertEqual(res["dispatched"], ["B-2026w43-02"])
            self.assertEqual([x["action_id"] for x in res["late"]], ["B-2026w43-02"])
            self.assertEqual(res["late"][0]["minutes"], 120)
            self.assertEqual(self.state(fake)["takedowns"][0]["dispatched_at"], "2026-10-20T09:00:00Z")

    def test_an_undo_that_ran_and_failed_is_not_sent_again_but_turns_late(self):
        ledger = shipped(*IDS) + line("B-2026w43-02", "undo-started: takedown", "2026-10-20T07:50:00Z") + \
            line("B-2026w43-02", "undo-failed: vendor-500", "2026-10-20T07:50:02Z")
        rows = [row(at="2026-10-20T07:00:00Z", dispatched_at="2026-10-20T07:47:00Z", workflow="undo-dryrun-noop.yml")]
        with FakeGh(ok_routes(), files(rows, ledger)) as fake:
            res, code = self.run_td(fake)
            self.assertEqual((res["dispatched"], res["waiting"]), ([], ["B-2026w43-02"]))
            self.assertEqual([(x["action_id"], x["state"]) for x in res["late"]], [("B-2026w43-02", "waiting")])
            self.assertEqual(self.dispatches(fake), [])

    def test_a_shut_lane_is_never_dispatched_and_the_row_stays_open(self):
        # Regression (F3): undo-<slug> starts nothing while its lane switch is shut. The dispatch
        # used to answer 204, mark the row and drop the takedown without a page.
        with FakeGh(ok_routes(), files([row(at="2026-10-20T07:00:00Z")])) as fake:
            res, code = self.run_td(fake, lane_vars={})
            self.assertEqual(code, 2)
            self.assertEqual(self.dispatches(fake), [])
            self.assertEqual(res["shut"], [{"action_id": "B-2026w43-02", "lane": s.LANE, "at": "2026-10-20T07:00:00Z",
                                            "switch": "MKT_LANE_DRYRUN_NOOP_ENABLED"}])
            self.assertEqual([x["action_id"] for x in res["late"]], ["B-2026w43-02"])
            self.assertNotIn("dispatched_at", self.state(fake)["takedowns"][0])
            for variant in ("TRUE", "True", " true", "1"):
                with self.subTest(variant=variant):
                    res, _code = self.run_td(fake, lane_vars={"MKT_LANE_DRYRUN_NOOP_ENABLED": variant})
                    self.assertEqual(len(res["shut"]), 1)
            self.assertEqual(self.dispatches(fake), [])
            # Three hours later the lane is open again: the row is still a takedown and goes out.
            res, code = self.run_td(fake, now=NOW + datetime.timedelta(hours=3))
            self.assertEqual((res["dispatched"], code), (["B-2026w43-02"], 0))
            self.assertEqual(len(self.dispatches(fake)), 1)

    def test_a_row_marked_by_the_old_dispatcher_on_a_shut_lane_is_late(self):
        # The row of the review's repro: marked dispatched while the lane was shut, no undone line.
        rows = [row(at="2026-10-20T08:30:00Z", dispatched_at="2026-10-20T08:47:00Z", workflow="undo-dryrun-noop.yml")]
        with FakeGh(ok_routes(), files(rows)) as fake:
            res, _code = self.run_td(fake, now=datetime.datetime(2026, 10, 20, 11, 47, tzinfo=datetime.timezone.utc))
            self.assertEqual([x["action_id"] for x in res["late"]], ["B-2026w43-02"])
            self.assertEqual(res["dispatched"], ["B-2026w43-02"], "no undo line since the dispatch: sent again")

    def test_an_unshipped_action_is_held_not_dispatched(self):
        # Regression (F2): nothing is live, and ship.py refuses an action a takedown row names.
        with FakeGh(ok_routes(), files([row(at="2026-10-20T06:00:00Z")], ledger=s.layout("ledger/actions.md"))) as fake:
            res, code = self.run_td(fake)
            self.assertEqual((res["held"], res["dispatched"], res["late"], code), (["B-2026w43-02"], [], [], 0))
            self.assertEqual(self.dispatches(fake), [])

    def test_an_open_attempt_is_not_dispatched_and_turns_late(self):
        ledger = s.layout("ledger/actions.md") + line("B-2026w43-02", "started")
        with FakeGh(ok_routes(), files([row(at="2026-10-20T07:00:00Z")], ledger)) as fake:
            res, code = self.run_td(fake)
            self.assertEqual((res["in_doubt"], res["dispatched"]), (["B-2026w43-02"], []))
            self.assertEqual([(x["action_id"], x["state"]) for x in res["late"]], [("B-2026w43-02", "in-doubt")])

    def test_an_unreadable_ledger_dispatches_and_reports(self):
        with FakeGh(ok_routes(), files([row()], ledger=False)) as fake:
            res, code = self.run_td(fake)
            self.assertEqual((res["ledger"], res["dispatched"], code), (False, ["B-2026w43-02"], 2))

    def test_the_same_action_twice_is_one_dispatch(self):
        with FakeGh(ok_routes(), files([row(), row()])) as fake:
            res, _code = self.run_td(fake)
            self.assertEqual(res["dispatched"], ["B-2026w43-02"])
            self.assertEqual(len(self.dispatches(fake)), 1)
            rows = self.state(fake)["takedowns"]
            self.assertTrue(all("dispatched_at" in r for r in rows))
            res, _code = self.run_td(fake, now=NOW + datetime.timedelta(minutes=10))
            self.assertEqual(len(self.dispatches(fake)), 1, "the second row of the same id never dispatches")

    def test_dry_run_sends_and_writes_nothing(self):
        with FakeGh(ok_routes(), files([row()])) as fake:
            res, code = self.run_td(fake, dry_run=True)
            self.assertEqual((res["dispatched"], res["dry_run"], code), (["B-2026w43-02"], True, 0))
            self.assertEqual(self.dispatches(fake), [])
            self.assertEqual(fake.state()["commits"], [])

    def test_a_failed_dispatch_stays_pending_and_turns_late(self):
        routes = [{"method": "POST", "path": DISPATCH, "status": 404, "body": {"message": "Not Found"}}]
        with FakeGh(routes, files([row(at="2026-10-20T07:00:00Z")])) as fake:
            res, code = self.run_td(fake)
            self.assertEqual(code, 2)
            self.assertEqual(res["failed"], [{"action_id": "B-2026w43-02", "workflow": "undo-dryrun-noop.yml",
                                              "status": 404}])
            self.assertEqual([x["action_id"] for x in res["late"]], ["B-2026w43-02"],
                             "120 minutes old and not undone: the 2-hour target is missed")
            self.assertNotIn("dispatched_at", self.state(fake)["takedowns"][0])
            self.assertEqual(fake.state()["commits"], [])

    def test_a_row_under_90_minutes_is_not_late(self):
        routes = [{"method": "POST", "path": DISPATCH, "status": 500, "body": {"message": "boom"}}]
        with FakeGh(routes, files([row(at="2026-10-20T07:30:00Z")])) as fake:
            res, code = self.run_td(fake)
            self.assertEqual((res["late"], code), ([], 2))

    def test_invalid_rows_are_reported_and_never_dispatched(self):
        # A WL lane of policy/scopes.yaml (reddit:wl in the template) with no undo workflow in policy/lanes.yaml.
        bad = [row(lane=s.unregistered_wl_lane()), row(lane="reddit:r"), row(lane="nope"), row(action_id="../x"), row(reason="mail jane.doe@acme-corp.com"),
               row(at="yesterday"), row(by="content_writer"), row(reason=""), "not an object"]
        with FakeGh(ok_routes(), files(bad + [row("B-2026w43-04")])) as fake:
            res, code = self.run_td(fake)
            self.assertEqual(code, 2)
            self.assertEqual([i["index"] for i in res["invalid"]], list(range(len(bad))))
            self.assertEqual(res["dispatched"], ["B-2026w43-04"])
            self.assertEqual(len(self.dispatches(fake)), 1)

    def test_a_mark_that_fails_is_reported(self):
        routes = ok_routes() + [{"method": "PUT", "path": R + "/contents/control/state.json", "status": 403,
                                 "body": {"message": "Resource not accessible by integration"}}]
        with FakeGh(routes, files([row()])) as fake:
            res, code = self.run_td(fake)
            self.assertEqual(code, 2)
            self.assertFalse(res["marked"])
            self.assertEqual(res["dispatched"], ["B-2026w43-02"])

    def test_add_writes_one_row_per_action(self):
        with FakeGh([], files([])) as fake:
            with s.no_session(), fake.patched():
                td.add_row("B-2026w43-02", s.LANE, "unapproved claim", "compliance_policy_reviewer", "owner",
                           at="2026-10-20T08:00:00Z")
                td.add_row("B-2026w43-02", s.LANE, "again", "owner", "owner", at="2026-10-20T08:05:00Z")
                with self.assertRaises(td.sc.Refused):
                    td.add_row("B-2026w43-05", "webflow:r", "x", "owner", "owner")
            rows = self.state(fake)["takedowns"]
            self.assertEqual(rows, [{"action_id": "B-2026w43-02", "lane": s.LANE, "reason": "unapproved claim",
                                     "at": "2026-10-20T08:00:00Z", "by": "compliance_policy_reviewer"}])
            self.assertTrue(fake.state()["commits"][0]["message"].startswith("owner: "))

    def test_cli_prints_the_dispatched_ids(self):
        with FakeGh(ok_routes(), files([row()])) as fake:
            env = s.clean_env(LANE_VARS=json.dumps(OPEN), **fake.vars())
            p = subprocess.run(["python3", SCRIPT, "run", "--now", "2026-10-20T09:00:00Z"], env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(json.loads(p.stdout)["dispatched"], ["B-2026w43-02"])
            p = subprocess.run(["python3", SCRIPT, "run", "--dry-run", "--now", "2026-10-20T09:10:00Z"], env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
            self.assertEqual(json.loads(p.stdout)["waiting"], ["B-2026w43-02"])
            p = subprocess.run(["python3", SCRIPT, "run", "--now", "2026-10-20T09:00:00Z"],
                               env=dict(env, LANE_VARS="{}"), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               universal_newlines=True)
            self.assertEqual((p.returncode, len(json.loads(p.stdout)["shut"])), (2, 1))
            for var in ("ROLE", "CLAUDE_CODE_REMOTE", "CLAUDECODE"):
                p = subprocess.run(["python3", SCRIPT, "run"], env=dict(env, **{var: "1"}), stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, universal_newlines=True)
                self.assertEqual(p.returncode, 1, var)
            self.assertEqual(len(self.dispatches(fake)), 1)


if __name__ == "__main__":
    unittest.main()
