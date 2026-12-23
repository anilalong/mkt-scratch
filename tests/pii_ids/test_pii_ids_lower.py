"""lower.py with a Luhn-valid 18-digit campaign id (review finding L1): the check step's call, the
planner, the lower job for g02 (the reason names the campaign) and g03 (the reason names the lane),
its ledger line and its pages all go through; the reason never refuses a pause."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from tests.control_lib.fakes import FakeGh
from tests.lower_job import support as ls
from tests.pii_ids import support as s

from control import ladder, lower  # noqa: E402
from control import state_commit as sc  # noqa: E402
from lib import pii  # noqa: E402

R = "repos/%s" % FakeGh.SLUG
ROUTES = [{"method": "GET", "path": R + "/issues", "pages": [[]]},
          {"method": "POST", "path": R + "/issues", "responses": [{"status": 201, "body": {"number": 900 + i}}
                                                                 for i in range(20)]}]
ON = {"MKT_GUARDRAILS_LOWER": "true", "LANE_VARS": ls.lane_vars(dryrun_noop="true", meta_ads_api_spend="true"),
      "MKT_OWNER_LOGIN": "owner-login"}
AT = "2026-10-19T10:16:00Z"


def g02_pause(lane=ls.DRYRUN, mode="live", target=s.CAMPAIGN):
    """The pause the planner writes for g02 (spend with no result, per campaign): the reason names the
    campaign, as guardrails_eval.py builds it ("guardrail <id>: <scope>")."""
    p = ls.pause_entry(lane=lane, target=target, mode=mode, rows=("g02",))
    p["reason"] = "guardrail g02: %s" % target
    return p


class ReasonTest(unittest.TestCase):
    def setUp(self):
        self.trust = ladder.parse_trust(ls.layout("trust.yaml"))

    def test_the_reason_never_refuses(self):
        cases = [("guardrail g02: %s" % s.CAMPAIGN, "guardrail g02: %s" % s.CAMPAIGN),
                 ("guardrail g03: dryrun:noop", "guardrail g03: dryrun:noop"),
                 ("", lower.NO_REASON), ("   ", lower.NO_REASON),
                 ("guardrail g02: %s card %s" % (s.CAMPAIGN, s.CARD), lower.REASON_WITHHELD),
                 ("x" * 300, "x" * lower.MAX_REASON)]
        for reason, kept in cases:
            with self.subTest(reason=reason[:30]):
                rec = lower.lower_action(ls.DRYRUN, s.CAMPAIGN, "pause", reason=reason, trust=self.trust, at=AT)
                self.assertEqual(rec["reason"], kept)
                self.assertEqual(rec["would"], "pause %s" % s.CAMPAIGN)
        self.assertEqual(lower.clean_reason("guardrail g02: %s" % s.CAMPAIGN), lower.REASON_WITHHELD,
                         "only the validated target is skipped")

    def test_the_target_rule_still_holds(self):
        for target in ("a b", "", "x" * 65, s.CARD):
            with self.subTest(target=target), self.assertRaises(lower.LowerRefused):
                lower.lower_action(ls.DRYRUN, target, "pause", reason="guardrail g02: x", trust=self.trust, at=AT)


class LedgerAndPageTest(unittest.TestCase):
    def test_the_ledger_line_names_the_campaign(self):
        rec = lower.lower_action(ls.DRYRUN, s.CAMPAIGN, "pause", reason="r", trust=ladder.parse_trust(
            ls.layout("trust.yaml")), at=AT)
        cols = lower.ledger_columns(rec)
        self.assertEqual(cols[7], "recorded (dryrun:noop): would pause %s" % s.CAMPAIGN)
        self.assertTrue(pii.scan(cols[7]), "the outcome looks like a card number to the scan")
        text = ls.layout("ledger/actions.md")
        with self.assertRaises(sc.Refused):
            sc.ledger_append(text, cols)
        self.assertIn("would pause %s |" % s.CAMPAIGN, sc.ledger_append(text, cols, ids=[s.CAMPAIGN]))

    def test_the_lower_job_page_opens(self):
        with FakeGh(ROUTES, {}) as fake, fake.patched():
            res = lower._page(ls.SPEND, s.CAMPAIGN, "refused", "the spend-scope key is not set", "owner-login")
            posts = [c for c in fake.calls() if c["method"] == "POST"]
        self.assertFalse(res["reused"])
        self.assertEqual(posts[0]["body"]["title"], "page: lower %s on meta-ads-api:spend not paused" % s.CAMPAIGN)
        self.assertIn("did not pause `%s`" % s.CAMPAIGN, posts[0]["body"]["body"])


class JobTest(unittest.TestCase):
    """lower.run_job for one lane, the fake gh for the ledger and the pages."""

    def setUp(self):
        self.trust = ladder.parse_trust(ls.layout("trust.yaml"))

    def job(self, pauses, lane=ls.DRYRUN, key=None):
        with FakeGh(ROUTES, ls.control_state(blocking=False)) as fake, fake.patched():
            res, code = lower.run_job(lane, json.dumps(pauses), key, ON, trust=self.trust)
            posts, lines = ls.pages_and_ledger(fake)
        return res, code, posts, lines

    def test_g02_pauses_and_writes_its_line(self):
        res, code, posts, lines = self.job([g02_pause()])
        self.assertEqual((code, res["refused"], res["errors"]), (0, [], []))
        self.assertEqual([r["target"] for r in res["records"]], [s.CAMPAIGN])
        self.assertEqual(res["records"][0]["reason"], "guardrail g02: %s" % s.CAMPAIGN)
        self.assertEqual(len(lines), 1)
        self.assertIn("recorded (dryrun:noop): would pause %s |" % s.CAMPAIGN, lines[0])
        self.assertEqual(posts, [])

    def test_g03_pauses_and_writes_its_line(self):
        res, code, posts, lines = self.job([ls.pause_entry(target=s.CAMPAIGN19, mode="live", rows=("g03",))])
        self.assertEqual((code, res["errors"]), (0, []))
        self.assertEqual(len(lines), 1)
        self.assertIn("would pause %s |" % s.CAMPAIGN19, lines[0])

    def test_a_vendor_lane_pause_done_and_in_doubt(self):
        vendor = ls.Vendor({})
        cls = ls.adapter_class(vendor)
        with mock.patch.dict(lower.ADAPTERS, {ls.SPEND: cls}):
            res, code, posts, lines = self.job([g02_pause(lane=ls.SPEND)], lane=ls.SPEND, key=ls.KEY)
        self.assertEqual(code, 0, res)
        self.assertEqual(vendor.paused, {s.CAMPAIGN})
        self.assertIn("done: pause %s |" % s.CAMPAIGN, lines[0])

        class Down(cls):
            def pause(self, target):
                raise RuntimeError("vendor down")

        with mock.patch.dict(lower.ADAPTERS, {ls.SPEND: Down}):
            res, code, posts, lines = self.job([g02_pause(lane=ls.SPEND)], lane=ls.SPEND, key=ls.KEY)
        self.assertEqual(code, 2)
        self.assertIn("in-doubt: pause %s |" % s.CAMPAIGN, lines[0])
        self.assertEqual([p["body"]["title"] for p in posts],
                         ["page: lower %s on meta-ads-api:spend not paused" % s.CAMPAIGN])
        self.assertNotIn("page not opened", " ".join(res["errors"]))

    def test_a_refused_pause_still_pages_the_campaign(self):
        with mock.patch.dict(lower.ADAPTERS, {ls.SPEND: ls.adapter_class(ls.Vendor({}))}):
            res, code, posts, lines = self.job([g02_pause(lane=ls.SPEND)], lane=ls.SPEND, key=None)
        self.assertEqual(code, 1)
        self.assertEqual(lines, [])
        self.assertEqual([p["body"]["title"] for p in posts],
                         ["page: lower %s on meta-ads-api:spend not paused" % s.CAMPAIGN])
        self.assertEqual(res["errors"], [])


class PlanTest(unittest.TestCase):
    def test_the_planner_plans_the_campaign(self):
        rec = {"lane": ls.DRYRUN, "target": s.CAMPAIGN, "dry_run": False, "exit": 0, "row": "g02",
               "key": "g02/id-0123456789abcdef", "reason": "guardrail g02: %s" % s.CAMPAIGN,
               "fired_at": "2026-10-19T10:15:00Z", "crossing_age_seconds": 600.0, "sla_seconds": 900,
               "output": {"lane": ls.DRYRUN, "target": s.CAMPAIGN, "performed": False}}
        trip = {"id": "g02", "key": rec["key"], "scope": s.CAMPAIGN, "does": "lower", "lanes": [ls.DRYRUN],
                "lower": [rec]}
        res = lower.plan_lower_job({"guardrails": {"mode": "live", "trips": [trip]}}, ON)
        self.assertEqual(res["errors"], [])
        self.assertEqual([lane["id"] for lane in res["lanes"]], [ls.DRYRUN])
        self.assertEqual([(p["target"], p["rows"], p["reason"]) for p in res["pauses"]],
                         [(s.CAMPAIGN, ["g02"], "guardrail g02: %s" % s.CAMPAIGN)])
        # The job takes the planner's output as it is.
        pauses, errors = lower.parse_pauses(json.dumps(res["pauses"]), ls.DRYRUN)
        self.assertEqual((len(pauses), errors), (1, []))


class CliTest(unittest.TestCase):
    """The check step's call, as guardrails_eval.py makes it for g02, and run --ledger."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pii-ids-lower-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.trust = os.path.join(self.tmp, "trust.yaml")
        with open(self.trust, "w") as f:
            f.write(ls.layout("trust.yaml"))

    def test_the_check_step_call_for_g02_exits_0(self):
        p = subprocess.run(["python3", ls.LOWER, "run", "--lane", ls.DRYRUN, "--target", s.CAMPAIGN, "--pause",
                            "--reason", "guardrail g02: %s" % s.CAMPAIGN, "--trust", self.trust, "--dry-run"],
                           env=ls.clean_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        rec = json.loads(p.stdout)
        self.assertEqual((rec["target"], rec["would"]), (s.CAMPAIGN, "pause %s" % s.CAMPAIGN))

    def test_run_ledger_writes_the_line(self):
        with FakeGh(ROUTES, ls.control_state(blocking=False)) as fake:
            p = subprocess.run(["python3", ls.LOWER, "run", "--lane", ls.DRYRUN, "--target", s.CAMPAIGN, "--pause",
                                "--reason", "guardrail g02: %s" % s.CAMPAIGN, "--trust", self.trust, "--ledger"],
                               env=ls.clean_env(**fake.vars()), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               universal_newlines=True)
            _posts, lines = ls.pages_and_ledger(fake)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(len(lines), 1)
        self.assertIn("would pause %s |" % s.CAMPAIGN, lines[0])


if __name__ == "__main__":
    unittest.main()
