"""The freeze path end to end (docs/CONTRACTS.md 23.9), through tests/integration/actions_runner.py with
the fake gh and a fake claude. No network, no real gh or claude.

1. control-check.yml on a claude/ pull request that prepares an action on the drill lane
   dryrun:noop: the fake review blocks it, and compliance_policy_reviewer proposes a freeze of the
   lane. The ledger job (no model, the mkt-control App token) writes the block line, one freeze row
   in control/state.json and one freeze line.
2. The same event again writes nothing more.
3. ship-dryrun-noop.yml then refuses another owner-approved action on that lane (rule freeze, a
   refused line and a page); once the owner removes the row, the same merge ships.
4. A verdict whose freeze comes from a control that may not propose one writes the block line and
   no freeze.
"""

import json
import os
import shutil
import tempfile
import unittest

from tests.control_check.support import SHEET
from tests.freeze_path.support import COMPLIANCE, CONTROLS, KILL, LANE, SLUG, STATE, TRUST, layout, ledger_rows
from tests.integration.actions_runner import APP_TOKEN, GITHUB_TOKEN, Runner
from tests.lanes import support as lanes

R = "repos/acme/mkt"
OWNER = lanes.OWNER
BOT = "mkt-bot"
VARIABLES = {"MKT_CONTROL_ENABLED": "true", "MKT_OWNER_LOGIN": OWNER, "MKT_BOT_LOGIN": BOT}
MEMORY = ("05-approved-claims.md", "11-compliance-rules.md", "12-budget-guardrail-state.md",
          "13-integrity-status.md", "14-scorecards-trust-golden.md")
PR = 31
BID = "B-2026w43-21"
REASON = "the prepared action breaks a platform rule of section 11 that the lane's other actions share"


def pull_request(origin, number, branch, files):
    """Commit files on branch from main and push it as refs/pull/<number>/head (the head GitHub
    keeps for a pull request); the briefs of its action files go to main first."""
    origin.plan_briefs(files)
    base = origin.sha("main")
    origin.git(["checkout", "-q", "-B", branch, "main"])
    origin.write(files)
    origin.git(["add", "-A"])
    origin.git(["commit", "-q", "-m", "pull request %d" % number])
    head = origin.sha()
    origin.git(["push", "-q", "-f", "origin", "HEAD:refs/pull/%d/head" % number])
    origin.git(["checkout", "-q", "main"])
    return base, head


def pr_event(number, branch, head, base):
    return {"action": "synchronize", "number": number,
            "pull_request": {"number": number, "state": "open", "merged": False, "title": "Make", "body": "",
                             "head": {"sha": head, "ref": branch, "repo": {"full_name": "acme/mkt"}},
                             "base": {"sha": base, "ref": "main"}, "labels": [{"name": "T2"}],
                             "user": {"login": BOT}}}


def routes(number, head):
    out = [
        {"method": "POST", "path": R + "/statuses/" + head, "status": 201, "body": {"id": 1}},
        {"method": "GET", "path": R + "/commits/%s/statuses" % head, "pages": [[]]},
        {"method": "GET", "path": R + "/pulls/%d" % number, "body": {"number": number, "labels": [{"name": "T2"}]}},
        {"method": "GET", "path": R + "/issues/%d/events" % number, "pages": [[]]},
        {"method": "GET", "path": R + "/issues/%d/comments" % number, "pages": [[]]},
        {"method": "POST", "path": R + "/issues/%d/comments" % number, "status": 201, "body": {"id": 501}},
        {"method": "GET", "path": R + "/pulls/%d/commits" % number, "pages": [[]]},
    ]
    for name in MEMORY:
        text = SHEET if name.startswith("05-") else layout("memory/" + name)
        out.append({"method": "GET", "path": R + "/contents/control/memory/%s?ref=control-state" % name,
                    "body": text, "raw": True})
    return out


def control_state():
    st = json.loads(layout("state.json"))
    return {
        KILL: {"content": layout("kill.yaml"), "sha": "k0"},
        TRUST: {"content": layout("trust.yaml"), "sha": "t0"},
        STATE: {"content": json.dumps(st, indent=2) + "\n", "sha": "s0"},
        CONTROLS: {"content": layout("ledger/controls.md"), "sha": "l0"},
    }


def blocking_review(proposer=COMPLIANCE, target=SLUG):
    """A fake review: compliance_policy_reviewer blocks the prepared action, and proposer proposes a
    freeze of target."""
    def model(name, ws):
        if name != "control-check":
            return None
        with open(os.path.join(ws, ".mkt", "control", "vars.json"), encoding="utf-8") as f:
            v = json.load(f)
        block = {"rule": "policy", "severity": "block", "file": "actions/%s.json" % BID, "line": 2,
                 "note": "the prepared action breaks a platform rule of section 11"}
        controls = []
        for c in v["controls"]:
            fs = [block] if c == COMPLIANCE else []
            controls.append({"control": c, "verdict": "block" if fs else "pass", "findings": fs})
        return {"pr": v["pr"], "head_sha": v["head_sha"], "verdict": "block",
                "recomputed_tier": v["context"]["recomputed_tier"], "instruction_found": False,
                "controls": controls, "findings": [dict(block, control=COMPLIANCE)],
                "freezes": [{"scope": "lane", "target": target, "control": proposer, "reason": REASON}]}
    return model


def writes(fake):
    return [c for c in fake.calls() if c["method"] == "PUT" and "/contents/control/" in c["path"]]


class FreezeFlowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="mkt-freeze-flow-")
        cls.origin = lanes.Origin(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.case = tempfile.mkdtemp(prefix="case-", dir=self.tmp)

    def check(self, fake, model, number, branch, head, base):
        runner = Runner(self.case, self.origin.bare, fake, VARIABLES, model=model, extra_env={"NOW_DATE": "2026-10-20"})
        return runner.run("control-check.yml", "pull_request_target", pr_event(number, branch, head, base))

    def assertBlocked(self, run, fake):
        got = {j: run.result(j) for j in run.jobs}
        # report and report-note run only for a pull request with a business review (CONTRACTS.md 27.3).
        self.assertEqual(got, {"precheck": "success", "review": "success", "post": "success", "ledger": "success",
                               "report": "skipped", "report-note": "skipped", "app-copy": "success"}, run.text())
        self.assertEqual(run.outputs("post"), {"verdict": "block"})
        posted = [c for c in fake.calls() if c["method"] == "POST" and "/statuses/" in c["path"]]
        # post's failure with GITHUB_TOKEN, then the App's copy (app-copy) last.
        self.assertEqual([(c["body"]["state"], c["token"]) for c in posted[-2:]],
                         [("failure", GITHUB_TOKEN), ("failure", APP_TOKEN)])
        self.assertLessEqual({w["token"] for w in writes(fake)}, {APP_TOKEN}, "control-state takes the App token only")

    def test_a_block_with_a_freeze_commits_one_row_and_ship_refuses_the_lane(self):
        branch = "claude/make/2026-10-20/%s" % BID
        files = dict(lanes.pr_files(BID), **{"drafts/%s.md" % BID: "Hero banner draft.\n"})
        base, head = pull_request(self.origin, PR, branch, files)

        # 1. The review blocks and proposes the freeze; the ledger job commits it.
        with FakeGhFlow(routes(PR, head), control_state()) as fake:
            run = self.check(fake, blocking_review(), PR, branch, head, base)
            self.assertBlocked(run, fake)
            state = json.loads(fake.file(STATE))
            controls = fake.file(CONTROLS)
            first_writes = len(writes(fake))
            messages = [c["message"] for c in fake.state()["commits"]]
            log = run.text()
        self.assertIn("app token: minted", log)
        self.assertEqual(len(state["freezes"]), 1, log)
        row = state["freezes"][0]
        self.assertEqual({k: row[k] for k in ("scope", "target", "control", "by")},
                         {"scope": "lane", "target": SLUG, "control": COMPLIANCE, "by": "control-check"})
        self.assertEqual(row["reason"], "#%d: %s" % (PR, REASON))
        self.assertTrue(row["at"].endswith("Z"))
        rows = ledger_rows(controls)
        self.assertEqual([(r[1], r[2], r[3]) for r in rows],
                         [(str(PR), COMPLIANCE, "block"), (str(PR), COMPLIANCE, "freeze")])
        self.assertEqual(rows[1][5], "lane %s: %s" % (SLUG, REASON[:140]))
        self.assertIn("control-check: state.json freeze lane %s" % SLUG, messages)
        self.assertNotIn(REASON, log.replace("#%d: %s" % (PR, REASON), ""), "the reason stays out of the logs")

        # 2. The same event again: nothing more.
        cs = {k: {"content": v, "sha": "x%d" % i} for i, (k, v) in enumerate(
            ((KILL, layout("kill.yaml")), (TRUST, layout("trust.yaml")), (STATE, json.dumps(state, indent=2) + "\n"),
             (CONTROLS, controls)))}
        with FakeGhFlow(routes(PR, head), cs) as fake:
            run = self.check(fake, blocking_review(), PR, branch, head, base)
            self.assertBlocked(run, fake)
            self.assertEqual(writes(fake), [], run.text())
            self.assertEqual(json.loads(fake.file(STATE)), state)
        self.assertGreaterEqual(first_writes, 3)

        # 3. ship-dryrun-noop.yml on another owner-approved action of the lane: refused.
        bid2 = "B-2026w43-22"
        merge, mhead, mbase = self.origin.merge(lanes.pr_files(bid2))
        with lanes.FakeGh(lanes.ship_routes(merge, mhead), lanes.control_state(state={"freezes": state["freezes"]})) \
                as fake:
            ship = lanes.LaneRunner(self.case, self.origin.bare, fake, lanes.ON).ship(merge, mbase)
            self.assertEqual(ship.jobs["ship"]["result"], "failure", ship.text())
            out = lanes.result_of(ship, "ship", "ship")
            self.assertEqual([(f["decision"], f["rule"]) for f in out["files"]], [("refused", "freeze")])
            actions = lanes.ledger_rows(fake.file(lanes.LEDGER))
            self.assertEqual([r[7] for r in actions], ["refused: freeze"])
            pages = lanes.pages(fake)
            self.assertEqual(len(pages), 1)
            self.assertIn("refused (freeze)", pages[0]["body"]["title"])
            self.assertIsNone(out["files"][0]["record"], "nothing reached the adapter")
            refused_ledger = fake.file(lanes.LEDGER)
        # The owner lifts the freeze by removing the row: the same merge ships.
        cs = lanes.control_state(state={"freezes": []}, ledger=refused_ledger)
        with lanes.FakeGh(lanes.ship_routes(merge, mhead), cs) as fake:
            ship = lanes.LaneRunner(self.case, self.origin.bare, fake, lanes.ON).ship(merge, mbase)
            self.assertEqual(ship.jobs["ship"]["result"], "success", ship.text())
            self.assertEqual([r[7] for r in lanes.ledger_rows(fake.file(lanes.LEDGER))],
                             ["refused: freeze", "started", "shipped"])

    def test_a_freeze_from_a_control_that_may_not_propose_one_is_not_committed(self):
        number = PR + 1
        bid = "B-2026w43-23"
        branch = "claude/make/2026-10-21/%s" % bid
        base, head = pull_request(self.origin, number, branch, lanes.pr_files(bid))

        def model(name, ws):
            v = blocking_review(proposer="claims_fact_checker")(name, ws)
            if v:
                for c in v["controls"]:
                    c["findings"] = [dict(f, file="actions/%s.json" % bid) for f in c["findings"]]
                v["findings"] = [dict(f, file="actions/%s.json" % bid) for f in v["findings"]]
            return v

        with FakeGhFlow(routes(number, head), control_state()) as fake:
            run = self.check(fake, model, number, branch, head, base)
            self.assertBlocked(run, fake)
            self.assertEqual(json.loads(fake.file(STATE))["freezes"], [])
            rows = ledger_rows(fake.file(CONTROLS))
            self.assertEqual([r[3] for r in rows], ["block"])
            self.assertIn("control-not-allowed", run.text())


class FakeGhFlow(lanes.FakeGh):
    """The fake gh of tests/control_lib/fakes.py (the name keeps the two flows apart in a traceback)."""


if __name__ == "__main__":
    unittest.main()
