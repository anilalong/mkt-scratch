"""The heartbeat's `lower` job in .github/workflows/heartbeat.yml: its gating by every switch, one
matrix job per planned lane in that lane's own environment, the check job's planner step and
outputs, the secrets it holds, and the whole workflow under a local runner with lane environments:
a forced reading on the 15-minute schedule pauses the drill campaign through the lower job past a
kill row, freezes, a takedown row and the 72-hour pause."""

import datetime
import json
import os
import re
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

APP = "${{ steps.app.outputs.token }}"
IF = ("${{ !cancelled() && vars.MKT_CONTROL_ENABLED == 'true' && vars.MKT_GUARDRAILS_LOWER == 'true' && "
      "needs.check.outputs.lower_lanes != '' && needs.check.outputs.lower_lanes != '[]' }}")
LANES = json.dumps([lower.lane_entry(s.DRYRUN)])


def text():
    with open(s.WORKFLOW, encoding="utf-8") as f:
        return f.read()


def steps_with(job, needle):
    return [st for st in job["steps"] if needle in (st.get("run") or "")]


class StructureTest(unittest.TestCase):
    def setUp(self):
        self.doc = load(text())
        self.check = self.doc["jobs"]["check"]
        self.job = self.doc["jobs"]["lower"]

    def test_three_jobs_and_no_model(self):
        # lower-failed pages a lower job that did not end in success (review finding L2; tests/lower_failed).
        self.assertEqual(list(self.doc["jobs"]), ["check", "lower", "lower-failed"])
        self.assertNotIn("ANTHROPIC_API_KEY", text())
        self.assertNotIn("control-model", text())

    def test_the_lower_job(self):
        job = self.job
        self.assertEqual(job["name"], "lower")
        self.assertEqual(job["needs"], "check")
        self.assertEqual(job["if"], IF)
        self.assertEqual(job["strategy"], {"fail-fast": "false",
                                           "matrix": {"lane": "${{ fromJSON(needs.check.outputs.lower_lanes) }}"}})
        self.assertEqual(job["environment"], "${{ matrix.lane.environment }}")
        self.assertEqual(job["permissions"], {"contents": "read"})
        self.assertLessEqual(int(job["timeout-minutes"]), 15)
        st = job["steps"]
        self.assertEqual(st[0]["uses"], "actions/checkout@v4")
        self.assertEqual(st[0]["with"], {"ref": "main", "persist-credentials": "false"})
        self.assertEqual(st[1]["run"], "python3 scripts/control/switch.py require")
        self.assertEqual(st[1]["env"], {"MKT_CONTROL_ENABLED": "${{ vars.MKT_CONTROL_ENABLED }}"})
        self.assertEqual(st[2]["uses"], "actions/create-github-app-token@v3")
        self.assertEqual(st[2]["with"], {"client-id": "${{ secrets.MKT_CONTROL_APP_CLIENT_ID }}",
                                         "private-key": "${{ secrets.MKT_CONTROL_APP_PRIVATE_KEY }}"})
        self.assertEqual(st[3]["run"], "python3 scripts/control/lower.py job --workflow heartbeat")
        self.assertEqual(st[3]["env"], {
            "GH_TOKEN": APP, "LOWER_LANE": "${{ matrix.lane.id }}",
            "LOWER_PAUSES": "${{ needs.check.outputs.lower_pauses }}",
            "LOWER_LANE_KEY": "${{ secrets[matrix.lane.key] }}", "LANE_VARS": "${{ toJSON(vars) }}",
            "MKT_GUARDRAILS_LOWER": "${{ vars.MKT_GUARDRAILS_LOWER }}"})
        self.assertEqual(len(st), 4)
        for x in st:
            self.assertNotIn("${{", x.get("run") or "")

    def test_the_check_job_plans_and_holds_no_lane_key(self):
        self.assertEqual(self.check["environment"], "control")
        self.assertEqual(self.check["outputs"], {"lower_lanes": "${{ steps.lower.outputs.lanes }}",
                                                 "lower_pauses": "${{ steps.lower.outputs.pauses }}"})
        plan = [st for st in self.check["steps"] if st.get("id") == "lower"]
        self.assertEqual(len(plan), 1)
        plan = plan[0]
        self.assertEqual(plan["run"], "python3 scripts/control/lower.py plan --plan .mkt/heartbeat/plan.json")
        self.assertEqual(plan["if"], "${{ !cancelled() && steps.check.outcome == 'success' }}")
        self.assertEqual(plan["env"], {"MKT_GUARDRAILS_LOWER": "${{ vars.MKT_GUARDRAILS_LOWER }}",
                                       "LANE_VARS": "${{ toJSON(vars) }}"})
        runs = [st.get("run") or "" for st in self.check["steps"]]
        order = [i for i, r in enumerate(runs) for n in ("heartbeat.py apply", "lower.py plan", "heartbeat.py takedowns")
                 if n in r]
        self.assertEqual(order, sorted(order))
        self.assertEqual(len(order), 3, "after apply (a pause never waits for its write), before the takedowns")
        check = steps_with(self.check, "heartbeat.py check")[0]
        self.assertEqual(check["env"]["MKT_GUARDRAILS_LOWER"], "${{ vars.MKT_GUARDRAILS_LOWER }}")
        self.assertEqual(check["env"]["LANE_VARS"], "${{ toJSON(vars) }}")
        self.assertNotIn("secrets[", repr(self.check))
        self.assertNotIn("LOWER_LANE_KEY", repr(self.check))

    def test_secrets_only_where_they_belong(self):
        found = []
        for path, node in walk(self.doc):
            if isinstance(node, str) and "secrets" in node:
                found.append((path[1], path[-1], node))
        self.assertEqual(sorted(found), sorted([
            ("check", "client-id", "${{ secrets.MKT_CONTROL_APP_CLIENT_ID }}"),
            ("check", "private-key", "${{ secrets.MKT_CONTROL_APP_PRIVATE_KEY }}"),
            ("lower", "client-id", "${{ secrets.MKT_CONTROL_APP_CLIENT_ID }}"),
            ("lower", "private-key", "${{ secrets.MKT_CONTROL_APP_PRIVATE_KEY }}"),
            ("lower", "LOWER_LANE_KEY", "${{ secrets[matrix.lane.key] }}")]))

    def test_the_machine_account_login_has_its_required_form(self):
        # MKT_BOT_LOGIN has no default (CONTRACTS.md 16.2, as in control-check); heartbeat.py reports it.
        self.assertEqual(self.check["env"]["MKT_BOT_LOGIN"], "${{ vars.MKT_BOT_LOGIN }}")
        self.assertNotIn("'mkt-bot'", text())

    def test_the_file_explains_the_job(self):
        head = text().split("name: heartbeat", 1)[0]
        for needle in ("G4b", "MKT_GUARDRAILS_LOWER", "lane-<slug>", "matrix", "an environment is per job",
                       "dryrun:noop", "never reads kill rows, freezes or pause_72h", "template-owned"):
            self.assertIn(needle, head)


class GatingTest(unittest.TestCase):
    """The job's if, as GitHub decides it before any runner starts (case-blind ==)."""

    def decide(self, variables, lanes=LANES, check="success"):
        job = load(text())["jobs"]["lower"]
        ctx = {"github": {"event_name": "schedule", "ref": "refs/heads/main", "event": {}}, "inputs": {},
               "vars": ar._Defaulting(variables), "secrets": {}, "steps": {},
               "needs": {"check": {"result": check, "outputs": {"lower_lanes": lanes, "lower_pauses": "[]"}}}}
        return ar.condition(job["if"], ctx, lambda kind: (check == "success") if kind == "success" else
                            check == "failure")

    def test_every_switch(self):
        on = {"MKT_CONTROL_ENABLED": "true", "MKT_GUARDRAILS_LOWER": "true"}
        self.assertTrue(self.decide(on))
        for k in on:
            for value in ("", "false", "yes", " true"):
                with self.subTest(var=k, value=value):
                    self.assertFalse(self.decide(dict(on, **{k: value})))
        self.assertFalse(self.decide({}))
        # GitHub's == ignores case: TRUE starts the job; its first steps decide exactly.
        self.assertTrue(self.decide({"MKT_CONTROL_ENABLED": "TRUE", "MKT_GUARDRAILS_LOWER": "True"}))

    def test_nothing_planned_starts_nothing(self):
        on = {"MKT_CONTROL_ENABLED": "true", "MKT_GUARDRAILS_LOWER": "true"}
        for lanes in ("", "[]"):
            self.assertFalse(self.decide(on, lanes=lanes))

    def test_a_failed_check_job_does_not_hold_a_planned_pause(self):
        on = {"MKT_CONTROL_ENABLED": "true", "MKT_GUARDRAILS_LOWER": "true"}
        self.assertTrue(self.decide(on, check="failure"), "apply may fail after the planner ran")
        self.assertFalse(self.decide(on, lanes="", check="failure"), "a check that never planned plans nothing")


class WorkflowRunTest(unittest.TestCase):
    """heartbeat.yml under LaneRunner on the */15 schedule, a forced reading 5 minutes before the
    wall clock in the replayed ledger, as tests/guardrails/test_guardrails_workflow.py runs it."""

    def setUp(self):
        left = 86400 - (time.time() % 86400)
        if left < 120:
            time.sleep(left + 1)
        self.tmp = tempfile.mkdtemp(prefix="mkt-lower-flow-")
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

    def run_heartbeat(self, extra_vars, environments=None, blocking=True):
        sc_ = hs.Scenario()
        sc_.date = self.today
        files = sc_.files()
        files.update(s.control_state(blocking=blocking))
        variables = {"MKT_CONTROL_ENABLED": "true", "MKT_OWNER_LOGIN": hs.OWNER, "MKT_TZ": "UTC",
                     "MKT_GUARDRAILS_15MIN": "true", "MKT_BOT_LOGIN": hs.BOT}
        variables.update(extra_vars)
        envs = {"lane-dryrun-noop": s.lane_secrets(key="drill-lane-key-not-real")} if environments is None \
            else environments
        with FakeGh(sc_.routes(), files) as fake:
            run = s.LaneRunner(self.tmp, self.origin.bare, fake, variables, environments=envs).run(
                "heartbeat.yml", "schedule", event={"schedule": "*/15 * * * *"})
            posts, lines = s.pages_and_ledger(fake)
            writes = [c for c in fake.calls() if c["method"] == "PUT" and "/contents/control/ledger/actions.md" in c["path"]]
            return run, posts, lines, writes

    def test_the_lower_job_pauses_the_drill_campaign_past_every_stop_row(self):
        on = {"MKT_GUARDRAILS_LOWER": "true", "MKT_LANE_DRYRUN_NOOP_ENABLED": "true"}
        run, posts, lines, writes = self.run_heartbeat(on)
        log = run.text()
        out = run.outputs("check")
        self.assertEqual(json.loads(out["lower_lanes"]), [lower.lane_entry(s.DRYRUN)], log)
        self.assertEqual([p["target"] for p in json.loads(out["lower_pauses"])], ["dryrun-test-1"])
        self.assertEqual(run.jobs["lower"]["matrix"], ["lower (dryrun:noop)"], log)
        job = run.jobs["lower (dryrun:noop)"]
        self.assertEqual((job["result"], job["environment"]), ("success", "lane-dryrun-noop"), log)
        self.assertEqual(len(lines), 1, log)
        self.assertIn("recorded (dryrun:noop): would pause dryrun-test-1", lines[0])
        self.assertEqual([w["token"] for w in writes], [ar.APP_TOKEN] * len(writes))
        self.assertEqual([p["body"]["title"] for p in posts],
                         ["page: guardrail g03 dryrun:noop (dry run) %s" % self.today], "the trip page only")
        self.assertEqual(run.result("lower-failed"), "skipped", "the lower job succeeded: nothing more to page")
        self.assertNotIn("drill-lane-key-not-real", log)

    def test_off_by_any_switch_no_lower_job_and_no_line(self):
        cases = [
            ({}, "skipped"),
            ({"MKT_GUARDRAILS_LOWER": "true"}, "skipped"),                          # lane switch unset
            ({"MKT_GUARDRAILS_LOWER": "false", "MKT_LANE_DRYRUN_NOOP_ENABLED": "true"}, "skipped"),
            ({"MKT_GUARDRAILS_LOWER": "TRUE", "MKT_LANE_DRYRUN_NOOP_ENABLED": "true"}, "skipped"),
            ({"MKT_GUARDRAILS_LOWER": "true", "MKT_LANE_DRYRUN_NOOP_ENABLED": "TRUE"}, "skipped"),
        ]
        for variables, result in cases:
            with self.subTest(variables=variables):
                run, _posts, lines, _w = self.run_heartbeat(variables, blocking=False)
                self.assertEqual(run.result("lower"), result, run.text())
                self.assertEqual(lines, [])
        # A case variant of the lower switch stops the planner step red, so the run shows it.
        run, _p, _l, _w = self.run_heartbeat({"MKT_GUARDRAILS_LOWER": "TRUE", "MKT_LANE_DRYRUN_NOOP_ENABLED": "true"},
                                             blocking=False)
        self.assertIn("step Plan the lower job: failure", run.text())
        self.assertEqual(run.result("check"), "failure")

    def test_the_control_switch_variant_stops_everything(self):
        run, posts, lines, _w = self.run_heartbeat({"MKT_CONTROL_ENABLED": "TRUE", "MKT_GUARDRAILS_LOWER": "true",
                                                    "MKT_LANE_DRYRUN_NOOP_ENABLED": "true"}, blocking=False)
        self.assertEqual(run.result("check"), "failure")
        self.assertEqual(run.result("lower"), "skipped")
        self.assertEqual((posts, lines), ([], []))

    def test_a_lane_environment_that_is_missing_fails_the_job_not_the_heartbeat(self):
        on = {"MKT_GUARDRAILS_LOWER": "true", "MKT_LANE_DRYRUN_NOOP_ENABLED": "true"}
        run, posts, lines, _w = self.run_heartbeat(on, environments={}, blocking=False)
        self.assertEqual(run.jobs["lower (dryrun:noop)"]["result"], "failure", run.text())
        self.assertIn("environment lane-dryrun-noop does not allow", run.text())
        self.assertEqual(lines, [])
        self.assertTrue(re.search(r"job check: (success|failure)", run.text()))
        # Review finding L2: the job failed before lower.py ran, so lower-failed pages the pause.
        self.assertEqual(run.result("lower-failed"), "success", run.text())
        self.assertIn("page: lower job did not finish for dryrun:noop %s" % self.today,
                      [p["body"]["title"] for p in posts])


if __name__ == "__main__":
    unittest.main()
