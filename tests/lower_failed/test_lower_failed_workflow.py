"""The heartbeat's lower-failed job in .github/workflows/heartbeat.yml: its shape (no model, no
environment, no secret, GITHUB_TOKEN with issues write), its if as GitHub decides it, and the whole
workflow under the local runner with lane environments: a lower job that fails before lower.py
runs (no lane environment, or no App secrets in it) pages; one that succeeds does not."""

import datetime
import json
import os
import shutil
import tempfile
import time
import unittest

from tests.checks.test_checks_workflows import load, walk
from tests.control_heartbeat import support as hs
from tests.control_lib.fakes import FakeGh
from tests.integration import actions_runner as ar
from tests.integration.test_integration_control_flow import Origin
from tests.lower_job import support as s

from control import lower  # noqa: E402

IF = ("${{ !cancelled() && vars.MKT_CONTROL_ENABLED == 'true' && needs.check.outputs.lower_lanes != '' && "
      "needs.check.outputs.lower_lanes != '[]' && needs.lower.result != 'success' }}")
LANES = json.dumps([lower.lane_entry(s.DRYRUN)])


def doc():
    with open(s.WORKFLOW, encoding="utf-8") as f:
        return load(f.read())


class StructureTest(unittest.TestCase):
    def setUp(self):
        self.job = doc()["jobs"]["lower-failed"]

    def test_the_job(self):
        job = self.job
        self.assertEqual(job["name"], "lower-failed")
        self.assertEqual(job["needs"], ["check", "lower"])
        self.assertEqual(job["if"], IF)
        self.assertNotIn("environment", job)
        self.assertNotIn("strategy", job)
        self.assertEqual(job["permissions"], {"contents": "read", "issues": "write"})
        self.assertLessEqual(int(job["timeout-minutes"]), 15)
        self.assertEqual(job["env"], {"MKT_TZ": "${{ vars.MKT_TZ }}", "MKT_OWNER_LOGIN": "${{ vars.MKT_OWNER_LOGIN }}"})
        st = job["steps"]
        self.assertEqual(len(st), 3)
        self.assertEqual(st[0]["uses"], "actions/checkout@v4")
        self.assertEqual(st[0]["with"], {"ref": "main", "persist-credentials": "false"})
        self.assertEqual(st[1]["run"], "python3 scripts/control/switch.py require")
        self.assertEqual(st[1]["env"], {"MKT_CONTROL_ENABLED": "${{ vars.MKT_CONTROL_ENABLED }}"})
        self.assertEqual(st[2]["run"], "python3 scripts/control/lower.py failed")
        self.assertEqual(st[2]["env"], {"GH_TOKEN": "${{ github.token }}",
                                        "LOWER_LANES": "${{ needs.check.outputs.lower_lanes }}",
                                        "LOWER_PAUSES": "${{ needs.check.outputs.lower_pauses }}",
                                        "LOWER_RESULT": "${{ needs.lower.result }}"})

    def test_no_secret_no_model_no_app_token(self):
        for _path, node in walk(self.job):
            if isinstance(node, str):
                self.assertNotIn("secrets", node)
                self.assertNotIn("create-github-app-token", node)
                self.assertNotIn("control-model", node)
                self.assertNotIn("steps.app.outputs.token", node)


class GatingTest(unittest.TestCase):
    """The job's if, as GitHub decides it before any runner starts (case-blind ==)."""

    ON = {"MKT_CONTROL_ENABLED": "true"}

    def decide(self, variables, lower_result, lanes=LANES, check="success"):
        job = doc()["jobs"]["lower-failed"]
        ctx = {"github": {"event_name": "schedule", "ref": "refs/heads/main", "event": {}}, "inputs": {},
               "vars": ar._Defaulting(variables), "secrets": {}, "steps": {},
               "needs": {"check": {"result": check, "outputs": {"lower_lanes": lanes, "lower_pauses": "[]"}},
                         "lower": {"result": lower_result, "outputs": {}}}}
        results = (check, lower_result)
        return ar.condition(job["if"], ctx, lambda kind: all(r == "success" for r in results) if kind == "success"
                            else "failure" in results)

    def test_a_lower_job_that_did_not_succeed_pages(self):
        for result in ("failure", "cancelled", "skipped"):
            with self.subTest(result=result):
                self.assertTrue(self.decide(self.ON, result))
                self.assertTrue(self.decide(self.ON, result, check="failure"), "apply failed after the planner ran")
        self.assertFalse(self.decide(self.ON, "success"))

    def test_nothing_planned_or_the_switch_off_starts_nothing(self):
        for lanes in ("", "[]"):
            self.assertFalse(self.decide(self.ON, "skipped", lanes=lanes))
        for value in ("", "false", " true"):
            self.assertFalse(self.decide({"MKT_CONTROL_ENABLED": value}, "failure"))

    def test_a_skipped_check_job_starts_nothing(self):
        # A 15-minute run while MKT_GUARDRAILS_15MIN is off skips check: its outputs do not exist, and
        # a nonexistent property is an empty string on GitHub (docs.github.com, "Contexts").
        job = doc()["jobs"]["lower-failed"]
        ctx = {"github": {"event_name": "schedule", "ref": "refs/heads/main", "event": {}}, "inputs": {},
               "vars": ar._Defaulting(self.ON), "secrets": {}, "steps": {},
               "needs": {"check": {"result": "skipped", "outputs": {}}, "lower": {"result": "skipped", "outputs": {}}}}
        self.assertFalse(ar.condition(job["if"], ctx, lambda kind: False))
        self.assertEqual(ar.evaluate("needs.check.outputs.lower_lanes", ctx, lambda kind: False), "")


class WorkflowRunTest(unittest.TestCase):
    """heartbeat.yml under LaneRunner on the */15 schedule with a forced reading, as
    tests/lower_job/test_lower_job_workflow.py runs it."""

    def setUp(self):
        left = 86400 - (time.time() % 86400)
        if left < 120:
            time.sleep(left + 1)
        self.tmp = tempfile.mkdtemp(prefix="mkt-lower-failed-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        now = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
        self.today = now.date().isoformat()
        midnight = now.replace(hour=0, minute=0, second=0)
        when = max(now - datetime.timedelta(minutes=5), midnight + datetime.timedelta(seconds=1))
        fixture = os.path.join(s.ROOT, "tests", "fixtures", "guardrails", "replayed-ledger")
        extra = {}
        for dirpath, _dirs, names in os.walk(fixture):
            for n in names:
                full = os.path.join(dirpath, n)
                rel = "tests/fixtures/guardrails/replayed-ledger/" + os.path.relpath(full, fixture).replace(os.sep, "/")
                with open(full, encoding="utf-8") as f:
                    extra[rel] = f.read()
        extra["tests/fixtures/guardrails/replayed-ledger/readings.md"] += \
            "| %s | dryrun:noop | test | dryrun-test-1 | 5.00 | 0 | 0 | 0 | 0 |\n" % when.strftime("%Y-%m-%dT%H:%M:%SZ")
        self.origin = Origin(self.tmp, "2026-10-19T08:00:00+00:00", extra)

    def run_heartbeat(self, environments):
        sc_ = hs.Scenario()
        sc_.date = self.today
        files = sc_.files()
        files.update(s.control_state(blocking=False))
        variables = {"MKT_CONTROL_ENABLED": "true", "MKT_OWNER_LOGIN": hs.OWNER, "MKT_TZ": "UTC",
                     "MKT_GUARDRAILS_15MIN": "true", "MKT_BOT_LOGIN": hs.BOT, "MKT_GUARDRAILS_LOWER": "true",
                     "MKT_LANE_DRYRUN_NOOP_ENABLED": "true"}
        with FakeGh(sc_.routes(), files) as fake:
            run = s.LaneRunner(self.tmp, self.origin.bare, fake, variables, environments=environments).run(
                "heartbeat.yml", "schedule", event={"schedule": "*/15 * * * *"})
            posts, lines = s.pages_and_ledger(fake)
        return run, posts, lines

    def test_a_token_that_cannot_be_minted_pages_the_planned_pause(self):
        # The lane environment exists but holds no App secrets (CONTRACTS.md 16.2: a missing
        # environment is created with none): the token step fails before lower.py runs.
        run, posts, lines = self.run_heartbeat({"lane-dryrun-noop": {}})
        log = run.text()
        self.assertEqual(run.jobs["lower (dryrun:noop)"]["result"], "failure", log)
        self.assertIn("app token: refused (secrets missing)", log)
        self.assertIn("step Pause through the lane: skipped", log, "lower.py never ran, so it paged nothing")
        self.assertEqual(lines, [], "nothing paused, no ledger line")
        self.assertEqual(run.result("lower-failed"), "success", log)
        titles = [p["body"]["title"] for p in posts]
        self.assertIn("page: lower job did not finish for dryrun:noop %s" % self.today, titles)
        page = [p for p in posts if p["body"]["title"].startswith("page: lower job did not finish")][0]
        self.assertEqual(page["token"], ar.GITHUB_TOKEN, "GITHUB_TOKEN, not the App token")
        self.assertIn("- `dryrun-test-1` on `dryrun:noop`", page["body"]["body"])
        self.assertIn("ended `failure`", page["body"]["body"])

    def test_a_lower_job_that_succeeds_pages_nothing_more(self):
        run, posts, lines = self.run_heartbeat({"lane-dryrun-noop": s.lane_secrets()})
        self.assertEqual(run.result("lower"), "success", run.text())
        self.assertEqual(run.result("lower-failed"), "skipped")
        self.assertEqual(len(lines), 1)
        self.assertFalse([p for p in posts if p["body"]["title"].startswith("page: lower job did not finish")])


if __name__ == "__main__":
    unittest.main()
