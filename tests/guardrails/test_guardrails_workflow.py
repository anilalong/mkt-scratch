"""The guardrail wiring of .github/workflows/heartbeat.yml: the mode variable and the schedule reach
the scripts through env, the 15-minute schedule is always declared and switched by the variable
MKT_GUARDRAILS_15MIN (so a template sync never reverts it), the takedown dispatch has its own
App-token step that needs no plan, and the T1 digest its own GITHUB_TOKEN step; then the whole
workflow on the 15-minute schedule under the local Actions runner, with a forced reading in the
replayed ledger."""

import datetime
import json
import os
import re
import shutil
import tempfile
import time
import unittest

from tests.checks.test_checks_workflows import load
from tests.control_heartbeat import support as hs
from tests.control_lib.fakes import FakeGh
from tests.guardrails import support as s
from tests.integration.actions_runner import APP_TOKEN, GITHUB_TOKEN, Runner
from tests.integration.test_integration_control_flow import Origin

from control import state_commit as sc  # noqa: E402

WORKFLOW = os.path.join(s.ROOT, ".github", "workflows", "heartbeat.yml")
APP = "${{ steps.app.outputs.token }}"


def text():
    with open(WORKFLOW, encoding="utf-8") as f:
        return f.read()


class StructureTest(unittest.TestCase):
    def setUp(self):
        self.text = text()
        self.job = load(self.text)["jobs"]["check"]
        self.steps = self.job["steps"]

    def step(self, needle):
        found = [st for st in self.steps if needle in (st.get("run") or "")]
        self.assertEqual(len(found), 1, needle)
        return found[0]

    def test_mode_and_schedule_reach_the_scripts_through_env(self):
        self.assertEqual(self.job["env"]["MKT_GUARDRAILS_MODE"], "${{ vars.MKT_GUARDRAILS_MODE || 'dry-run' }}")
        self.assertEqual(self.job["env"]["HEARTBEAT_SCHEDULE"], "${{ github.event.schedule }}")
        for st in self.steps:
            self.assertNotIn("${{", st.get("run") or "")

    def test_the_15_minute_schedule_is_declared_and_switched_by_a_variable(self):
        # Regression (F7): a product switched the schedule on by uncommenting it in this
        # template-owned file, and the monthly template sync commented it out again. The schedule
        # is now always declared; the variable MKT_GUARDRAILS_15MIN switches its runs.
        doc = load(self.text)
        self.assertEqual(doc["on"]["schedule"], [{"cron": "47 * * * *"}, {"cron": "*/15 * * * *"}])
        self.assertEqual(self.job["if"], "vars.MKT_CONTROL_ENABLED == 'true' && (github.event.schedule != "
                                         "'*/15 * * * *' || vars.MKT_GUARDRAILS_15MIN == 'true')")
        self.assertEqual(self.job["env"]["MKT_GUARDRAILS_15MIN"], "${{ vars.MKT_GUARDRAILS_15MIN }}")
        block = self.text.split('- cron: "47 * * * *"', 1)[1].split("workflow_dispatch", 1)[0]
        for needle in ("only while a paid campaign runs", "about 96", "15-minute SLA", "G4b",
                       "MKT_GUARDRAILS_15MIN", "Never edit this line in a product"):
            with self.subTest(needle=needle):
                self.assertIn(needle, block)

    def test_steps_tokens_and_order(self):
        check = self.step("heartbeat.py check")
        apply = self.step("heartbeat.py apply")
        takedowns = self.step("heartbeat.py takedowns")
        lanes = self.step("heartbeat.py lanes")
        switch = self.step("switch.py require")
        mint = [st for st in self.steps if st.get("id") == "app"][0]
        self.assertEqual(check["id"], "check")
        self.assertEqual(switch["id"], "switch")
        self.assertEqual(check["env"]["GH_TOKEN"], "${{ github.token }}")
        self.assertEqual(apply["env"]["GH_TOKEN"], APP)
        self.assertNotIn("if", apply, "apply needs the plan: it runs only after a green check")
        # Regression (F11): the takedown dispatch needs no plan, so a failed check never stops it.
        self.assertEqual(mint["if"], "${{ !cancelled() && steps.switch.outcome == 'success' }}")
        self.assertEqual(takedowns["if"], "${{ !cancelled() && steps.app.outcome == 'success' }}")
        self.assertEqual(takedowns["env"], {"GH_TOKEN": APP, "LANE_VARS": "${{ toJSON(vars) }}"})
        self.assertEqual(lanes["env"]["GH_TOKEN"], "${{ github.token }}")
        self.assertEqual(lanes["if"], "${{ !cancelled() && steps.check.outcome == 'success' }}")
        order = [self.steps.index(x) for x in (switch, check, mint, apply, takedowns, lanes)]
        self.assertEqual(order, sorted(order))
        self.assertEqual(self.job["permissions"], {"contents": "read", "issues": "write", "pull-requests": "read",
                                                   "statuses": "read"})
        self.assertEqual(self.job["timeout-minutes"], "10")

    def test_no_lane_key_and_no_lane_environment(self):
        self.assertEqual(self.job["environment"], "control")
        self.assertNotRegex(self.text, r"MKT_LANE_|lane-[a-z]")
        self.assertNotIn("ANTHROPIC_API_KEY", self.text)

    def test_the_scripts_exist_and_take_these_subcommands(self):
        for rel in ("scripts/control/heartbeat.py", "scripts/control/guardrails_eval.py"):
            path = os.path.join(s.ROOT, rel)
            self.assertTrue(os.access(path, os.X_OK), rel)
            with open(path, encoding="utf-8") as f:
                self.assertTrue(f.readline().startswith("#!"), rel)
        with open(os.path.join(s.ROOT, "scripts", "control", "heartbeat.py"), encoding="utf-8") as f:
            src = f.read()
        for needle in ('"lanes"', '"takedowns"', '"--replay"', '"--lower"', "guardrails_eval.evaluate",
                       "takedown_dispatch.py", "t1_digest.py", 'FIFTEEN_MINUTE_CRON = "*/15 * * * *"',
                       'FIFTEEN_MINUTE_SWITCH = "MKT_GUARDRAILS_15MIN"'):
            self.assertIn(needle, src)


class FifteenMinuteRunFlowTest(unittest.TestCase):
    """heartbeat.yml under tests/integration/actions_runner.py, started by the */15 schedule, with
    a forced reading 5 minutes before the wall clock: one page, one dry-run lower.py call, the edge
    stored when control-state accepts guardrail_state."""

    def setUp(self):
        # The run reads the wall clock: keep the test inside one UTC date.
        left = 86400 - (time.time() % 86400)
        if left < 120:
            time.sleep(left + 1)
        if time.time() % 86400 < 2:
            time.sleep(2)
        self.tmp = tempfile.mkdtemp(prefix="mkt-guardrails-flow-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        now = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
        self.today = now.date().isoformat()
        midnight = now.replace(hour=0, minute=0, second=0)
        # A forced reading 5 minutes back, never before 00:00:01 today (a 00:00:00 reading ends yesterday).
        when = max(now - datetime.timedelta(minutes=5), midnight + datetime.timedelta(seconds=1))
        forced = s.reading(when, spend=5.0, campaign="dryrun-test-1")
        extra = {}
        for dirpath, _dirs, names in os.walk(s.FIXTURE):
            for n in names:
                full = os.path.join(dirpath, n)
                rel = "tests/fixtures/guardrails/replayed-ledger/" + os.path.relpath(full, s.FIXTURE).replace(os.sep, "/")
                with open(full, encoding="utf-8") as f:
                    extra[rel] = f.read()
        extra["tests/fixtures/guardrails/replayed-ledger/readings.md"] += forced + "\n"
        self.origin = Origin(self.tmp, "2026-10-19T08:00:00+00:00", extra)

    def test_a_forced_trip_on_the_15_minute_schedule(self):
        sc_ = hs.Scenario()
        sc_.date = self.today
        files = sc_.files()
        files["control-state:control/trust.yaml"] = {"content": s.layout("trust.yaml"), "sha": "t0"}
        variables = {"MKT_CONTROL_ENABLED": "true", "MKT_OWNER_LOGIN": hs.OWNER, "MKT_TZ": "UTC",
                     "MKT_GUARDRAILS_15MIN": "true", "MKT_BOT_LOGIN": hs.BOT}
        with FakeGh(sc_.routes(), files) as fake:
            run = Runner(self.tmp, self.origin.bare, fake, variables).run(
                "heartbeat.yml", "schedule", event={"schedule": "*/15 * * * *"})
            log = run.text()
            pages = [c for c in fake.calls() if c["method"] == "POST" and c["path"] == hs.R + "/issues"]
            self.assertEqual([p["body"]["title"] for p in pages],
                             ["page: guardrail g03 dryrun:noop (dry run) %s" % self.today], log)
            self.assertEqual(pages[0]["token"], GITHUB_TOKEN)
            self.assertFalse([c for c in fake.calls() if "/pulls" in c["path"]], "a 15-minute run reads no pull request")
            with open(os.path.join(run.jobs["check"]["workspace"], ".mkt", "heartbeat", "plan.json")) as f:
                plan = json.load(f)
            g = plan["guardrails"]
            self.assertEqual((g["mode"], g["schedule"]), ("dry-run", "15min"))
            trip = g["trips"][0]
            if os.path.isfile(os.path.join(s.ROOT, "scripts", "control", "lower.py")):
                rec = trip["lower"][0]
                self.assertEqual((rec["lane"], rec["target"], rec["dry_run"], rec["exit"]),
                                 ("dryrun:noop", "dryrun-test-1", True, 0), log)
            self.assertTrue(trip["within_sla"])
            self.assertIn("step T1 digest: success", log)
            writes = [c for c in fake.calls() if c["method"] == "PUT" and "/contents/control/" in c["path"]]
            self.assertTrue(all(c["token"] == APP_TOKEN for c in writes))
            state = json.loads(fake.file("control-state:control/state.json"))
            if "guardrail_state" in dict(sc.OPTIONAL_STATE_KEYS):
                self.assertEqual(run.result("check"), "success", log)
                self.assertEqual(list(state["guardrail_state"]["dry-run"]), ["g03/dryrun:noop"])
            else:
                # Before the integration: apply refuses the edge, the job shows red, nothing else broke.
                self.assertEqual(run.result("check"), "failure", log)
                self.assertIn("guardrail_state not written", log)
                self.assertNotIn("guardrail_state", state)
            self.assertTrue(re.search(r"takedowns: takedown_dispatch\.py run --workflow heartbeat: exit 0|"
                                      r"takedowns: takedown_dispatch\.py absent", log), log)


class FifteenMinuteSwitchTest(FifteenMinuteRunFlowTest):
    """The 15-minute schedule while MKT_GUARDRAILS_15MIN is not exactly true."""

    def test_a_forced_trip_on_the_15_minute_schedule(self):
        pass

    def run_with(self, value):
        sc_ = hs.Scenario()
        sc_.date = self.today
        variables = {"MKT_CONTROL_ENABLED": "true", "MKT_OWNER_LOGIN": hs.OWNER, "MKT_TZ": "UTC",
                     "MKT_BOT_LOGIN": hs.BOT}
        if value is not None:
            variables["MKT_GUARDRAILS_15MIN"] = value
        with FakeGh(sc_.routes(), sc_.files()) as fake:
            run = Runner(self.tmp, self.origin.bare, fake, variables).run(
                "heartbeat.yml", "schedule", event={"schedule": "*/15 * * * *"})
            return run, fake.calls()

    def test_off_skips_the_run_without_a_runner(self):
        for value in (None, "", "false"):
            with self.subTest(value=value):
                run, calls = self.run_with(value)
                self.assertEqual(run.result("check"), "skipped", run.text())
                self.assertEqual(calls, [])

    def test_a_case_variant_stops_the_check_red(self):
        run, calls = self.run_with("TRUE")
        log = run.text()
        self.assertEqual(run.result("check"), "failure", log)
        self.assertIn("MKT_GUARDRAILS_15MIN is not exactly `true`; nothing ran", log)
        self.assertFalse([c for c in calls if c["method"] == "POST" and c["path"] == hs.R + "/issues"])
        self.assertIn("step Write control-state: skipped", log)


if __name__ == "__main__":
    unittest.main()
