"""The Phase 4 pieces wired together, end to end through tests/integration/actions_runner.py with
the fake gh and a fake control-state (CONTRACTS.md sections 22 to 24). No network, no vendor.

1. ship-dryrun-noop.yml ships an owner-approved action on the drill lane (started, shipped).
2. A takedown row for that action, 10 minutes old. The hourly heartbeat.yml runs the real
   scripts/control/takedown_dispatch.py in its apply step: one dispatch of undo-dryrun-noop.yml
   from main with the action id only, carried by the mkt-control App token; the row is marked.
   The same run's T1 digest step runs the real scripts/control/t1_digest.py, which opens the issue
   "T1 digest <yesterday>" for a T1 pull request merged into live/dryrun-noop yesterday.
3. undo-dryrun-noop.yml runs with exactly the dispatched inputs, triggered by the App: the
   takedown row is its authority, and the ledger gets undo-started: takedown and undone: takedown.
4. The next heartbeat dispatches nothing more.
"""

import datetime
import json
import os
import shutil
import tempfile
import unittest

from tests.control_heartbeat import support as hs
from tests.lanes.support import (APP_TOKEN, GITHUB_TOKEN, LANE, LEDGER, ON, ROOT, STATE, FakeGh, LaneRunner, Origin,
                                 control_state, control_state_writes, layout, ledger_rows, ledger_text, page_routes,
                                 pr_files, ship_routes)
from tests.repo_state import seed_read

R = "repos/acme/mkt"
DISPATCH = R + "/actions/workflows/undo-dryrun-noop.yml/dispatches"
APP_BOT = "mkt-control[bot]"
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
T1_PR = 31
T1_HEAD = "e" * 40
T1_ACTION = "B-2026w42-07"


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


class Phase4ChainTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="mkt-p4-chain-")
        # No routine run is expected today, so the heartbeat's own checks stay quiet (the expected
        # runs have their own tests); everything else is this working tree.
        other = DAYS[(datetime.datetime.now(datetime.timezone.utc).weekday() + 1) % 7]
        with open(os.path.join(ROOT, "guardrails.yaml"), encoding="utf-8") as f:
            head = f.read().partition("\nexpected:\n")[0]
        expected = "\nexpected:\n" + "".join(
            "  - name: %s\n    branch_prefix: claude/%s/\n    days: %s\n    expected_by_utc: \"00:00\"\n" % (n, n, other)
            for n in ("sense", "make", "retro"))
        cls.origin = Origin(cls.tmp, {"guardrails.yaml": head + expected})

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def heartbeat_github(self, now, files):
        """What GitHub holds for the heartbeat: the heartbeat scenario, one T1 pull request merged
        into live/dryrun-noop yesterday (its files, its gate/t1 pass, its card at the head), and
        the dispatch endpoint."""
        sc = hs.Scenario()
        sc.date = now.date().isoformat()
        yesterday = now - datetime.timedelta(days=1)
        sc.closed = [{"number": T1_PR, "state": "closed", "merged_at": iso(yesterday.replace(hour=10, minute=0, second=0)),
                      "base": {"ref": "live/dryrun-noop"}, "head": {"sha": T1_HEAD, "ref": "claude/make/x/" + T1_ACTION},
                      "user": {"login": "mkt-bot"}, "updated_at": iso(yesterday.replace(hour=10, minute=1, second=0))}]
        # The 72-hour rule looks the merge up: mkt-control merged it, not you.
        sc.details[T1_PR] = dict(sc.closed[0], merged_by={"login": APP_BOT})
        routes = [
            {"method": "POST", "path": DISPATCH, "status": 204, "body": {}},
            {"method": "GET", "path": R + "/pulls/%d/files" % T1_PR, "pages": [[
                {"filename": "actions/%s.json" % T1_ACTION, "status": "added"},
                {"filename": "cards/%s.md" % T1_ACTION, "status": "added"}]]},
            {"method": "GET", "path": R + "/commits/%s/statuses" % T1_HEAD, "pages": [[
                {"context": "gate/t1", "state": "success", "description": "pass 9/10 by head_pmm #%d" % T1_PR,
                 "creator": {"login": APP_BOT}, "created_at": iso(yesterday)}]]},
        ] + sc.routes()
        out = sc.files()
        out.update(files)
        out["%s:cards/%s.md" % (T1_HEAD, T1_ACTION)] = {
            "content": "---\nbrief_id: %s\nagent: positioning_messaging_specialist\ntier: T1\n---\n" % T1_ACTION,
            "sha": "c1"}
        return routes, out

    def test_ship_takedown_dispatch_undo_and_digest(self):
        case = tempfile.mkdtemp(prefix="case-", dir=self.tmp)
        variables = dict(ON, MKT_TZ="UTC", MKT_BOT_LOGIN=hs.BOT)   # the heartbeat needs the machine account

        # 1. Ship.
        bid = self.origin.next_brief()
        merge, head, base_sha = self.origin.merge(pr_files(bid))
        with FakeGh(ship_routes(merge, head), control_state()) as fake:
            run = LaneRunner(case, self.origin.bare, fake, ON).ship(merge, base_sha)
            self.assertEqual(run.jobs["ship"]["result"], "success", run.text())
            shipped = ledger_rows(fake.file(LEDGER))
        self.assertEqual([r[7] for r in shipped], ["started", "shipped"])

        # 2. The hourly heartbeat dispatches the takedown and opens the T1 digest.
        now = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
        if now.hour == 23 and now.minute >= 58:
            self.skipTest("too close to midnight UTC for a one-day digest window")
        t1_row = ["%sT10:05:00Z" % (now - datetime.timedelta(days=1)).date().isoformat(), T1_ACTION, LANE,
                  "positioning_messaging_specialist", "%d" % T1_PR, "f" * 40, "a" * 64, "shipped", "noop-" + "1" * 16]
        takedown = {"action_id": bid, "lane": LANE, "reason": "unapproved claim C-9",
                    "at": iso(now - datetime.timedelta(minutes=10)), "by": "compliance_policy_reviewer"}
        cs = control_state(state={"takedowns": [takedown]}, ledger=ledger_text([t1_row] + shipped),
                           trust=layout("trust.yaml"))
        routes, files = self.heartbeat_github(now, cs)
        with FakeGh(routes, files) as fake:
            hb = LaneRunner(case, self.origin.bare, fake, variables).run(
                "heartbeat.yml", "schedule", event={"schedule": "47 * * * *"})
            log = hb.text()
            self.assertEqual(hb.result("check"), "success", log)
            calls = fake.calls()
            state = json.loads(fake.file(STATE))
            ledger_after_hb = fake.file(LEDGER)
        dispatches = [c for c in calls if c["method"] == "POST" and c["path"] == DISPATCH]
        self.assertEqual(len(dispatches), 1, log)
        self.assertEqual(dispatches[0]["body"], {"ref": "main", "inputs": {"action_id": bid}})
        self.assertEqual(dispatches[0]["token"], APP_TOKEN)
        row = state["takedowns"][0]
        self.assertEqual(row["workflow"], "undo-dryrun-noop.yml")
        self.assertTrue(row["dispatched_at"].endswith("Z"))
        issues = [c for c in calls if c["method"] == "POST" and c["path"] == R + "/issues"]
        titles = [c["body"]["title"] for c in issues]
        yesterday = (now - datetime.timedelta(days=1)).date().isoformat()
        self.assertIn("T1 digest %s" % yesterday, titles, log)
        self.assertFalse([t for t in titles if "takedown late" in t])
        digest = [c for c in issues if c["body"]["title"] == "T1 digest %s" % yesterday][0]
        self.assertEqual(digest["token"], GITHUB_TOKEN)
        for needle in (T1_ACTION, "9/10", "shipped", "undo-dryrun-noop.yml", "#%d" % T1_PR):
            self.assertIn(needle, digest["body"]["body"])

        # 3. The dispatched undo, started by the App with exactly the dispatched inputs.
        cs = control_state(state=state, ledger=ledger_after_hb)
        with FakeGh(page_routes(), cs) as fake:
            undo = LaneRunner(case, self.origin.bare, fake, ON, actor=APP_BOT).run(
                "undo-dryrun-noop.yml", "workflow_dispatch", {"sender": {"login": APP_BOT}},
                inputs=dispatches[0]["body"]["inputs"], ref="refs/heads/" + dispatches[0]["body"]["ref"])
            self.assertEqual(undo.jobs["undo"]["result"], "success", undo.text())
            rows = ledger_rows(fake.file(LEDGER))
            writes = control_state_writes(fake)
            undo_pages = [c for c in fake.calls() if c["method"] == "POST" and c["path"] == R + "/issues"]
        self.assertEqual([r[7] for r in rows if r[1] == bid],
                         ["started", "shipped", "undo-started: takedown", "undone: takedown"])
        self.assertEqual({w["token"] for w in writes}, {APP_TOKEN})
        self.assertEqual(undo_pages, [])

        # 4. The next heartbeat finds the row dispatched: no second dispatch.
        cs = control_state(state=state, ledger=ledger_text(rows), trust=layout("trust.yaml"))
        routes, files = self.heartbeat_github(now, cs)
        with FakeGh(routes, files) as fake:
            again = LaneRunner(case, self.origin.bare, fake, variables).run(
                "heartbeat.yml", "schedule", event={"schedule": "47 * * * *"})
            self.assertEqual(again.result("check"), "success", again.text())
            self.assertEqual([c for c in fake.calls() if c["method"] == "POST" and c["path"] == DISPATCH], [])


class RegistryAgreementTest(unittest.TestCase):
    """The gate, t1_merge.py, the digest and the takedown dispatch read policy/lanes.yaml with the
    lane core's parser, so they accept exactly the registry ship.py and undo.py accept (integration
    finding: gate_t1 had its own lenient reader)."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="mkt-p4-registry-")
        self.addCleanup(shutil.rmtree, self.root, True)
        os.makedirs(os.path.join(self.root, "design"))
        os.makedirs(os.path.join(self.root, "policy"))
        shutil.copy(os.path.join(ROOT, "design", "spec.json"), os.path.join(self.root, "design", "spec.json"))
        self.text = seed_read("policy/lanes.yaml")   # the shipped registry: the drill lane only

    def write(self, text):
        with open(os.path.join(self.root, "policy", "lanes.yaml"), "w", encoding="utf-8") as f:
            f.write(text)

    def test_the_gate_refuses_what_ship_refuses(self):
        from control import gate_t1
        from lanes import registry
        self.write(self.text)
        self.assertEqual(gate_t1.lane_registry(self.root),
                         {LANE: {"agents": ["positioning_messaging_specialist"], "channel": "dryrun", "undo": True}})
        bad = {
            "a hand-edited switch name": self.text.replace("enabled_variable: MKT_LANE_DRYRUN_NOOP_ENABLED",
                                                           "enabled_variable: MKT_LANE_OTHER_ENABLED"),
            "an agent that is no doer": self.text.replace("agents: positioning_messaging_specialist",
                                                          "agents: budget_controller"),
            "a missing key": self.text.replace("    adapter: lanes.dryrun_noop\n", ""),
        }
        for why, text in bad.items():
            with self.subTest(why=why):
                self.assertNotEqual(text, self.text)
                self.write(text)
                with self.assertRaises(registry.RegistryError):
                    registry.load(self.root)
                with self.assertRaises(gate_t1.GateError):
                    gate_t1.lane_registry(self.root)
        os.remove(os.path.join(self.root, "policy", "lanes.yaml"))
        self.assertEqual(gate_t1.lane_registry(self.root), {})


if __name__ == "__main__":
    unittest.main()
