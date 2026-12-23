"""lower.py run in the heartbeat's check step, which holds no lane key: on a lane whose adapter
needs the spend-scope key it performs nothing and defers to the lower job while
MKT_GUARDRAILS_LOWER and the lane switch are on, refuses (pause it by hand) while either is off;
and the guardrail page says which. The drill lane keeps its record-only path."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from tests.lower_job import support as s

from control import guardrails_eval as ge  # noqa: E402
from control import ladder, lower  # noqa: E402

AT = "2026-10-19T10:15:00Z"
ON = {"MKT_GUARDRAILS_LOWER": "true", "LANE_VARS": s.lane_vars(meta_ads_api_spend="true")}


class DeferTest(unittest.TestCase):
    def setUp(self):
        self.vendor = s.Vendor({"camp-1": 100})
        p = mock.patch.dict(lower.ADAPTERS, {s.SPEND: s.adapter_class(self.vendor)})
        p.start()
        self.addCleanup(p.stop)
        self.trust = ladder.parse_trust(s.layout("trust.yaml"))

    def act(self, env, op="pause", to=None):
        return lower.lower_action(s.SPEND, "camp-1", op, to, reason="guardrail g03: meta-ads-api:spend",
                                  trust=self.trust, at=AT, defer_without_key=True, env=env)

    def test_deferred_to_the_lower_job_while_both_switches_are_on(self):
        rec = self.act(ON)
        self.assertEqual((rec["deferred"], rec["performed"], rec["would"]), ("lower-job", False, "pause camp-1"))
        self.assertEqual(self.vendor.log, [], "the check step calls no vendor")
        rec = self.act(ON, op="lower", to="40")
        self.assertEqual(rec["would"], "lower camp-1 to 40")
        self.assertEqual(self.vendor.log, [])

    def test_refused_while_a_switch_is_off(self):
        for env, needle in (({}, "MKT_GUARDRAILS_LOWER"),
                            ({"MKT_GUARDRAILS_LOWER": "TRUE", "LANE_VARS": ON["LANE_VARS"]}, "MKT_GUARDRAILS_LOWER"),
                            ({"MKT_GUARDRAILS_LOWER": "true"}, "MKT_LANE_META_ADS_API_SPEND_ENABLED"),
                            ({"MKT_GUARDRAILS_LOWER": "true", "LANE_VARS": s.lane_vars(meta_ads_api_spend="yes")},
                             "MKT_LANE_META_ADS_API_SPEND_ENABLED")):
            with self.subTest(env=env), self.assertRaises(lower.LowerRefused) as cm:
                self.act(env)
            self.assertIn(needle, str(cm.exception))
            self.assertIn("pause it by hand", str(cm.exception))
        self.assertEqual(self.vendor.log, [])

    def test_the_lower_job_path_never_defers(self):
        with self.assertRaises(lower.LowerRefused) as cm:
            lower.lower_action(s.SPEND, "camp-1", "pause", reason="r", trust=self.trust, at=AT, env=ON)
        self.assertIn("spend-scope key", str(cm.exception))
        rec = lower.lower_action(s.SPEND, "camp-1", "pause", reason="r", trust=self.trust, at=AT, key=s.KEY)
        self.assertTrue(rec["performed"])
        self.assertEqual(self.vendor.paused, {"camp-1"})

    def test_the_drill_lane_still_records_in_the_check_step(self):
        rec = lower.lower_action(s.DRYRUN, "camp-1", "pause", reason="r", trust=self.trust, at=AT,
                                 defer_without_key=True, env={})
        self.assertNotIn("deferred", rec)
        self.assertEqual((rec["would"], rec["performed"]), ("pause camp-1", False))


class RunCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lower-run-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.trust = os.path.join(self.tmp, "trust.yaml")
        with open(self.trust, "w") as f:
            f.write(s.layout("trust.yaml"))

    def test_the_check_step_call_on_the_drill_lane_is_unchanged(self):
        p = subprocess.run(["python3", s.LOWER, "run", "--lane", s.DRYRUN, "--target", "dryrun-test-1", "--pause",
                            "--reason", "guardrail g03: dryrun:noop", "--trust", self.trust, "--dry-run"],
                           env=s.clean_env(LOWER_LANE_KEY=s.KEY), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        rec = json.loads(p.stdout)
        self.assertEqual((rec["op"], rec["performed"], rec["would"], rec["dry_run"]),
                         ("pause", False, "pause dryrun-test-1", True))
        self.assertNotIn(s.KEY, p.stdout + p.stderr)

    def test_a_vendor_lane_without_an_adapter_still_refuses(self):
        p = subprocess.run(["python3", s.LOWER, "run", "--lane", s.SPEND, "--target", "camp-1", "--pause",
                            "--reason", "guardrail g03: x", "--trust", self.trust],
                           env=s.clean_env(**ON), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True)
        self.assertEqual(p.returncode, 1)
        self.assertIn("no adapter yet", json.loads(p.stdout)["refused"])


class PageLineTest(unittest.TestCase):
    def trip(self, output, exit=0):
        return {"id": "g03", "scope": s.SPEND, "signal": "daily ad spend", "unit": "USD per day", "value": 6.0,
                "threshold": 3.95, "trigger": "> 120% of daily cap", "fired_at": AT, "crossed_at": AT,
                "latency_seconds": 600.0, "sla": "15 minutes", "does": "lower", "executor": "budget_controller",
                "action": "", "notes": [],
                "lower": [{"lane": s.SPEND, "target": "camp-1", "dry_run": False, "exit": exit, "output": output}]}

    def test_a_deferred_pause_names_the_lower_job(self):
        _item, lines = ge.page_item(self.trip({"deferred": "lower-job", "op": "pause"}), "live")
        text = "\n".join(lines)
        self.assertIn("the heartbeat's `lower` job pauses `camp-1` on `meta-ads-api:spend` with the lane's "
                      "spend-scope key", text)
        self.assertNotIn("`lower.py` paused", text)

    def test_a_refused_check_step_call_still_says_pause_by_hand(self):
        trip = self.trip({"refused": "x"}, exit=1)
        trip["lower"][0]["error"] = "refused: no spend-scope key in this job and ...; pause it by hand"
        _item, lines = ge.page_item(trip, "live")
        self.assertIn("pause it by hand", "\n".join(lines))

    def test_the_records_carry_what_the_lower_job_reads(self):
        now = ge.parse_time("2026-10-12T10:15:00Z")
        crossed = ge.parse_time("2026-10-12T10:05:00Z")
        self.assertEqual(ge.lower_job_fields("g03", "g03/dryrun:noop", "guardrail g03: dryrun:noop", now, now, crossed,
                                             "15 minutes"),
                         {"row": "g03", "key": "g03/dryrun:noop", "reason": "guardrail g03: dryrun:noop",
                          "fired_at": "2026-10-12T10:15:00Z", "crossing_age_seconds": 600.0, "sla_seconds": 900})
        self.assertIsNone(ge.lower_job_fields("g04", "k", "r", now, now, None, "")["crossing_age_seconds"])


if __name__ == "__main__":
    unittest.main()
