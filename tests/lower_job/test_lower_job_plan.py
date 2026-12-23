"""lower.py plan: the check job's planner step. Which pauses of the heartbeat plan the lower job
performs, and the matrix of lanes with their own environments, under every switch."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from tests.lower_job import support as s

from control import gate_t1, lower  # noqa: E402
from lanes import registry  # noqa: E402

ON = {"MKT_GUARDRAILS_LOWER": "true", "LANE_VARS": s.lane_vars(dryrun_noop="true", meta_ads_api_spend="true")}


def record(lane=s.DRYRUN, target="camp-1", exit=0, row="g03", deferred=False):
    """A lower record as guardrails_eval.py writes it into trip["lower"]."""
    out = {"lane": lane, "target": target, "op": "pause", "performed": False, "would": "pause %s" % target}
    if deferred:
        out["deferred"] = lower.DEFERRED
    return {"lane": lane, "target": target, "dry_run": False, "script": "scripts/control/lower.py", "exit": exit,
            "seconds": 0.2, "output": out, "row": row, "key": "%s/%s" % (row, lane),
            "reason": "guardrail %s: %s" % (row, lane), "fired_at": "2026-10-19T10:15:00Z",
            "crossing_age_seconds": 600.0, "sla_seconds": 900}


def plan(mode="dry-run", trips=None):
    if trips is None:
        trips = [{"id": "g03", "key": "g03/" + s.DRYRUN, "scope": s.DRYRUN, "does": "lower", "lanes": [s.DRYRUN],
                  "lower": [record()]}]
    return {"version": 1, "guardrails": {"mode": mode, "trips": trips}}


class Vendor(s.SpendAdapter):
    pass


class PlanTest(unittest.TestCase):
    def test_the_drill_lane_in_a_dry_run(self):
        res = lower.plan_lower_job(plan(), ON)
        self.assertEqual(res["errors"], [])
        self.assertEqual(res["lanes"], [{"id": s.DRYRUN, "slug": "dryrun-noop", "environment": "lane-dryrun-noop",
                                         "key": "MKT_LANE_DRYRUN_NOOP_KEY",
                                         "switch": "MKT_LANE_DRYRUN_NOOP_ENABLED"}])
        self.assertEqual(res["pauses"], [{"lane": s.DRYRUN, "target": "camp-1", "reason": "guardrail g03: dryrun:noop",
                                          "rows": ["g03"], "mode": "dry-run", "fired_at": "2026-10-19T10:15:00Z",
                                          "crossing_age_seconds": 600.0, "sla_seconds": 900}])

    def test_every_switch_gates_the_plan(self):
        for env, note in (({}, "MKT_GUARDRAILS_LOWER is not exactly `true`"),
                          ({"MKT_GUARDRAILS_LOWER": "false", "LANE_VARS": ON["LANE_VARS"]}, "MKT_GUARDRAILS_LOWER"),
                          ({"MKT_GUARDRAILS_LOWER": "true"}, "MKT_LANE_DRYRUN_NOOP_ENABLED is not exactly"),
                          ({"MKT_GUARDRAILS_LOWER": "true", "LANE_VARS": s.lane_vars(dryrun_noop="TRUE")},
                           "MKT_LANE_DRYRUN_NOOP_ENABLED is not exactly"),
                          ({"MKT_GUARDRAILS_LOWER": "true", "LANE_VARS": "not json"}, "is not exactly")):
            with self.subTest(env=env):
                res = lower.plan_lower_job(plan(), env)
                self.assertEqual((res["lanes"], res["pauses"]), ([], []))
                self.assertTrue(any(note in n for n in res["notes"]), res["notes"])

    def test_a_case_variant_of_the_lower_switch_is_an_error(self):
        # GitHub's == ignores case: TRUE would start the job, so the planner stops the step red.
        for value in ("TRUE", "True", " true", "true "):
            with self.subTest(value=value):
                res = lower.plan_lower_job(plan(), dict(ON, MKT_GUARDRAILS_LOWER=value))
                self.assertEqual(res["lanes"], [])
                self.assertTrue(res["errors"], "a case variant is not silently off")

    def test_a_dry_run_never_plans_a_vendor_lane(self):
        trips = [{"id": "g03", "scope": s.SPEND, "does": "lower", "lower": [record(lane=s.SPEND)]}]
        with mock.patch.dict(lower.ADAPTERS, {s.SPEND: Vendor}):
            res = lower.plan_lower_job(plan("dry-run", trips), ON)
            self.assertEqual(res["lanes"], [])
            self.assertTrue(any("plans only the drill lane" in n for n in res["notes"]))
            res = lower.plan_lower_job(plan("live", trips), ON)
        self.assertEqual([x["id"] for x in res["lanes"]], [s.SPEND])
        self.assertEqual(res["lanes"][0]["environment"], "lane-meta-ads-api-spend")
        self.assertEqual(res["lanes"][0]["key"], "MKT_LANE_META_ADS_API_SPEND_KEY")
        self.assertEqual(res["pauses"][0]["mode"], "live")

    def test_a_lane_without_an_adapter_or_outside_the_spend_lanes_is_not_planned(self):
        trips = [{"id": "g03", "scope": "x", "does": "lower",
                  "lower": [record(lane=s.SPEND), record(lane="reddit:wl"), record(lane="nope:spend")]}]
        res = lower.plan_lower_job(plan("live", trips), ON)
        self.assertEqual(res["lanes"], [])
        notes = " ".join(res["notes"])
        self.assertIn("no adapter yet", notes)
        self.assertIn("reddit:wl is not a lower-only spend lane", notes)

    def test_page_only_trips_and_bad_records(self):
        trips = [{"id": "g12", "does": "page", "lower": [record()]},
                 {"id": "g03", "does": "lower", "lower": [{"lane": "Bad Lane", "target": "x"}, "junk",
                                                           record(target="../etc")]}]
        res = lower.plan_lower_job(plan("dry-run", trips), ON)
        self.assertEqual(res["pauses"], [])
        self.assertEqual(len(res["errors"]), 2)

    def test_one_pause_per_campaign_with_the_strictest_sla(self):
        a, b = record(row="g03"), record(row="g04")
        b["sla_seconds"], b["crossing_age_seconds"] = 3600, 700.0
        a["sla_seconds"] = 900
        trips = [{"id": "g03", "does": "lower", "lower": [a]}, {"id": "g04", "does": "lower", "lower": [b]}]
        res = lower.plan_lower_job(plan("dry-run", trips), ON)
        self.assertEqual(len(res["pauses"]), 1)
        p = res["pauses"][0]
        self.assertEqual((p["rows"], p["sla_seconds"], p["crossing_age_seconds"]), (["g03", "g04"], 900, 700.0))

    def test_the_caps(self):
        recs = [record(target="camp-%d" % i) for i in range(lower.MAX_PAUSES + 5)]
        res = lower.plan_lower_job(plan("dry-run", [{"id": "g04", "does": "lower", "lower": recs}]), ON)
        self.assertEqual(len(res["pauses"]), lower.MAX_PAUSES)
        self.assertTrue(res["errors"])

    def test_no_guardrails_or_a_bad_mode(self):
        self.assertEqual(lower.plan_lower_job({"version": 1, "guardrails": None}, ON)["lanes"], [])
        res = lower.plan_lower_job({"guardrails": {"mode": "maybe", "trips": []}}, ON)
        self.assertTrue(res["errors"])


class PerLaneEnvironmentTest(unittest.TestCase):
    def test_every_lower_lane_has_its_own_environment_and_key(self):
        lanes = lower.spend_lanes(gate_t1.load_grants())
        self.assertIn(s.DRYRUN, lanes)
        self.assertGreaterEqual(len(lanes), 7)
        seen = set()
        for lane in lanes:
            with self.subTest(lane=lane):
                e = lower.lane_entry(lane)
                n = registry.names(lane)
                slug = lane.replace(":", "-")
                self.assertEqual(e, {"id": lane, "slug": slug, "environment": "lane-" + slug,
                                     "key": "MKT_LANE_%s_KEY" % slug.upper().replace("-", "_"),
                                     "switch": gate_t1.switch_name(lane, "ENABLED")})
                self.assertEqual((e["environment"], e["key"]), (n["environment"], n["key_variable"]))
                self.assertNotIn(e["environment"], seen)
                seen.add(e["environment"])
                self.assertNotEqual(e["environment"], "control", "the lane key never lives in `control`")
        # The drill lane's names are the registry's (policy/lanes.yaml).
        noop = registry.get(s.DRYRUN)
        self.assertEqual((lower.lane_entry(s.DRYRUN)["environment"], lower.lane_entry(s.DRYRUN)["key"]),
                         (noop.environment, noop.key_variable))


class PlanCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lower-plan-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.plan = os.path.join(self.tmp, "plan.json")
        self.output = os.path.join(self.tmp, "output")
        open(self.output, "w").close()

    def cli(self, doc, **env):
        if doc is not None:
            with open(self.plan, "w") as f:
                json.dump(doc, f)
        p = subprocess.run(["python3", s.LOWER, "plan", "--plan", self.plan],
                           env=s.clean_env(GITHUB_OUTPUT=self.output, **env), stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True)
        with open(self.output) as f:
            out = dict(line.split("=", 1) for line in f.read().splitlines() if "=" in line)
        return p, out

    def test_writes_the_step_outputs(self):
        p, out = self.cli(plan(), **ON)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual([x["environment"] for x in json.loads(out["lanes"])], ["lane-dryrun-noop"])
        self.assertEqual([x["target"] for x in json.loads(out["pauses"])], ["camp-1"])
        self.assertEqual(out["count"], "1")
        self.assertNotIn("\n", out["lanes"])
        self.assertIn("pause camp-1 on dryrun:noop (g03) in the lower job", p.stdout)

    def test_off_writes_empty_outputs(self):
        p, out = self.cli(plan())
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual((out["lanes"], out["pauses"], out["count"]), ("[]", "[]", "0"))

    def test_a_case_variant_stops_the_step_red(self):
        p, out = self.cli(plan(), **dict(ON, MKT_GUARDRAILS_LOWER="TRUE"))
        self.assertEqual(p.returncode, 2)
        self.assertEqual(out["lanes"], "[]")
        self.assertIn("MKT_GUARDRAILS_LOWER", p.stderr)

    def test_an_unreadable_plan(self):
        with open(self.plan, "w") as f:
            f.write("{nope")
        p, out = self.cli(None, **ON)
        self.assertEqual(p.returncode, 2)
        self.assertEqual(out["lanes"], "[]")

    def test_refuses_in_a_session(self):
        p, out = self.cli(plan(), ROLE="control", **ON)
        self.assertEqual(p.returncode, 1)
        self.assertEqual(out, {})


if __name__ == "__main__":
    unittest.main()
