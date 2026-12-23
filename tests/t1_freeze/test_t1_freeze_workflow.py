"""The structure of .github/workflows/gate-t1.yml: triggers, the switch pattern, minimal
permissions, secrets only in jobs of the Actions environment `control`, a read-only model job
that holds no App secret, the App token in the no-model jobs check, post and merge (every gate/t1
status is the App's: review finding F4), thin run lines with no event field, and artifacts that
flow from the job a downloader needs. The general rules are the ones
tests/integration/test_integration_workflows.py applies to every workflow."""

import os
import re
import subprocess
import unittest

from tests.checks.test_checks_workflows import walk
from tests.integration.test_integration_workflows import (
    APP_TOKEN_ACTION, ancestors, downloads, load_workflow, needs, script_calls, started_jobs, steps, uploads)
from tests.t1_freeze import support as s

NAME = "gate-t1.yml"
JOBS = ["check", "merge", "post", "review"]
ALLOWED_SCOPES = ("contents", "pull-requests", "statuses", "issues")
UNTRUSTED = ("github.event.pull_request.title", "github.event.pull_request.body", "github.event.pull_request.head.ref",
             "github.head_ref", "github.event.pull_request.labels", "github.event.workflow_run.head_branch",
             "github.event.workflow_run.display_title", "github.event.workflow_run.head_commit", "inputs.pr")


class GateT1WorkflowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wf = load_workflow(NAME)
        cls.jobs = cls.wf["jobs"]
        with open(os.path.join(s.ROOT, ".github", "workflows", NAME), encoding="utf-8") as f:
            cls.text = f.read()

    def test_triggers(self):
        on = self.wf["on"]
        self.assertEqual(sorted(on), ["pull_request_target", "workflow_dispatch", "workflow_run"])
        self.assertEqual(on["pull_request_target"]["branches"], ["live/**"])
        self.assertEqual(on["pull_request_target"]["types"], ["opened", "synchronize", "reopened", "ready_for_review"])
        self.assertEqual(on["workflow_run"], {"workflows": ["control-check"], "types": ["completed"]})
        self.assertEqual(list(on["workflow_dispatch"]["inputs"]), ["pr"])
        self.assertEqual(on["workflow_dispatch"]["inputs"]["pr"]["default"], "")
        self.assertNotIn("schedule", on, "no schedule: the gate bills a runner only on an event")

    def test_jobs_and_order(self):
        self.assertEqual(sorted(self.jobs), JOBS)
        for job_id, job in self.jobs.items():
            self.assertEqual(job.get("name"), job_id)
        self.assertEqual(needs(self.jobs["review"]), ["check"])
        self.assertEqual(needs(self.jobs["post"]), ["check", "review"])
        self.assertEqual(needs(self.jobs["merge"]), ["check", "post"])

    def test_concurrency_keeps_every_pending_run(self):
        self.assertEqual(self.wf["concurrency"], {"group": "gate-t1", "cancel-in-progress": "false", "queue": "max"})

    def test_permissions_and_timeouts(self):
        self.assertEqual(self.wf["permissions"], {})
        # check and post act with the App token; their GITHUB_TOKEN only checks out main.
        expected = {
            "check": {"contents": "read"},
            "review": {"contents": "read", "pull-requests": "read"},
            "post": {"contents": "read"},
            "merge": {"contents": "read"},
        }
        for job_id, job in self.jobs.items():
            with self.subTest(job=job_id):
                self.assertEqual(job["permissions"], expected[job_id])
                for scope in job["permissions"]:
                    self.assertIn(scope, ALLOWED_SCOPES)
                self.assertLessEqual(int(job["timeout-minutes"]), 60)

    def test_secrets_only_in_the_control_environment(self):
        for job_id, job in self.jobs.items():
            refs = sorted(set(re.findall(r"secrets\.([A-Za-z0-9_]+)", repr(job))))
            with self.subTest(job=job_id):
                if job_id == "review":
                    self.assertEqual(refs, ["ANTHROPIC_API_KEY"])
                else:
                    self.assertEqual(refs, ["MKT_CONTROL_APP_CLIENT_ID", "MKT_CONTROL_APP_PRIVATE_KEY"])
                self.assertEqual(job.get("environment"), "control")
        self.assertNotIn("lane-", self.text.split("name: gate-t1", 1)[1].replace("live/", ""),
                         "no lane environment: the gate never holds a lane key")

    def test_the_model_job_is_read_only(self):
        job = self.jobs["review"]
        self.assertEqual(job["env"]["ANTHROPIC_API_KEY"], "${{ secrets.ANTHROPIC_API_KEY }}")
        self.assertEqual(job["env"]["GH_TOKEN"], "${{ github.token }}")
        self.assertNotIn("MKT_CONTROL_APP", repr(job))
        self.assertNotIn(APP_TOKEN_ACTION, repr(job))
        checkouts = [st for st in steps(job) if (st.get("uses") or "").startswith("actions/checkout@")]
        self.assertEqual(len(checkouts), 1)
        self.assertEqual(checkouts[0]["with"], {"ref": "main", "persist-credentials": "false"})
        runs = [st["run"] for st in steps(job) if "run" in st]
        self.assertEqual(runs, ["bash scripts/fetch_control_memory.sh",
                                "python3 scripts/control/gate_t1.py model --check-dir .mkt/gate-t1/check "
                                "--out-dir .mkt/gate-t1/out"])
        self.assertNotIn("ROLE", repr(job), "the runner sets ROLE=doer for the session itself")
        self.assertNotIn("LANE_VARS", repr(job))

    def test_the_app_token_in_every_no_model_job(self):
        # Regression (F4): a GITHUB_TOKEN status of any workflow posts as github-actions[bot], so
        # every gate/t1 status, the gate ledger line and the merge carry the App token.
        scripts = {"check": "gate_t1.py check", "post": "gate_t1.py post", "merge": "t1_merge.py"}
        for job_id, job in self.jobs.items():
            token_steps = [st for st in steps(job) if st.get("uses") == APP_TOKEN_ACTION]
            with self.subTest(job=job_id):
                if job_id == "review":
                    self.assertEqual(token_steps, [])
                    continue
                self.assertEqual(len(token_steps), 1)
                self.assertEqual(token_steps[0]["with"], {"client-id": "${{ secrets.MKT_CONTROL_APP_CLIENT_ID }}",
                                                          "private-key": "${{ secrets.MKT_CONTROL_APP_PRIVATE_KEY }}"})
                acting = [st for st in steps(job) if scripts[job_id] in st.get("run", "")]
                self.assertEqual(len(acting), 1)
                self.assertEqual(acting[0]["env"]["GH_TOKEN"], "${{ steps.app.outputs.token }}")
                self.assertNotIn("github.token", repr(job.get("env") or {}), "no GITHUB_TOKEN call posts a status")
                for st in steps(job):
                    if "post-status" in st.get("run", ""):
                        self.assertEqual(st["env"]["GH_TOKEN"], "${{ steps.app.outputs.token }}")
                bot = (job.get("env") or {}).get("MKT_CONTROL_BOT_LOGIN") or (acting[0].get("env") or {}).get(
                    "MKT_CONTROL_BOT_LOGIN")
                self.assertEqual(bot, "${{ vars.MKT_CONTROL_BOT_LOGIN }}")
        merge = [st for st in steps(self.jobs["merge"]) if "t1_merge.py" in st.get("run", "")]
        self.assertEqual(merge[0]["env"]["LANE_VARS"], "${{ toJSON(vars) }}")

    def test_merge_runs_only_after_a_pass_or_an_earlier_pass(self):
        cond = self.jobs["merge"]["if"]
        self.assertIn("needs.post.outputs.passed == 'true'", cond)
        self.assertIn("needs.check.outputs.mode == 'merge'", cond)
        self.assertIn("needs.check.result == 'success'", cond)
        self.assertEqual(self.jobs["post"]["if"], "${{ !cancelled() && needs.check.outputs.mode == 'review' }}")
        self.assertEqual(self.jobs["review"]["if"], "needs.check.outputs.mode == 'review'")

    def test_switch_pattern(self):
        check = self.jobs["check"]
        self.assertEqual(check["if"], "vars.MKT_CONTROL_ENABLED == 'true'")
        runs = [st for st in steps(check) if "run" in st]
        self.assertEqual(runs[0]["run"], "python3 scripts/control/switch.py require")
        self.assertIn('if [ "$RUN_REF" != "refs/heads/main" ]', runs[1]["run"])
        offs = ({}, {"MKT_CONTROL_ENABLED": "false"}, {"MKT_CONTROL_ENABLED": " true"},
                {"MKT_CONTROL_ENABLED": "", "MKT_LANE_DRYRUN_NOOP_T1": "true"})
        for event in ("pull_request_target", "workflow_run", "workflow_dispatch"):
            for variables in offs:
                with self.subTest(event=event, variables=variables):
                    self.assertEqual(started_jobs(self.wf, variables, event), [])
            self.assertIn("check", started_jobs(self.wf, {"MKT_CONTROL_ENABLED": "true"}, event))

    def test_variables_and_secrets_are_known_names(self):
        known = {"MKT_CONTROL_ENABLED", "MKT_CLAUDE_VERSION", "ANTHROPIC_API_KEY", "MKT_CONTROL_APP_CLIENT_ID",
                 "MKT_CONTROL_APP_PRIVATE_KEY", "MKT_CONTROL_BOT_LOGIN"}
        found = set(re.findall(r"\$\{\{\s*(?:secrets|vars)\.([A-Za-z0-9_]+)", self.text))
        self.assertEqual(found, known)
        self.assertIn("${{ vars.MKT_CLAUDE_VERSION || '2.1.296' }}", self.text)
        # The lane switches arrive as one JSON object; only the scripts pick the two names out.
        lane_vars = [(job_id, st.get("name")) for job_id, job in self.jobs.items() for st in steps(job)
                     if "LANE_VARS" in (st.get("env") or {})]
        self.assertEqual(lane_vars, [("check", "Decide"), ("merge", "Merge when control/check and gate/t1 are both success")])
        self.assertNotRegex(self.text, r"vars\[")

    def test_run_blocks_are_thin_and_take_no_event_field(self):
        for job_id, job in self.jobs.items():
            for st in steps(job):
                if "run" not in st:
                    continue
                with self.subTest(job=job_id, step=st.get("name")):
                    self.assertNotIn("${{", st["run"])
                    self.assertNotRegex(st["run"], r"github\.event\.|github\.head_ref|inputs\.")
                    p = subprocess.run(["bash", "-n"], input=st["run"], universal_newlines=True,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                    self.assertEqual(p.returncode, 0, p.stderr)
        for path, node in walk(self.wf):
            if isinstance(node, str) and "${{" in node:
                where = [str(p) for p in path]
                for field in UNTRUSTED:
                    if field in node:
                        with self.subTest(path="/".join(where), field=field):
                            self.assertIn("env", where, "%s reaches a step only through env" % field)

    def test_scripts_exist_with_their_flags(self):
        calls = 0
        for job in self.jobs.values():
            for st in steps(job):
                for script, args in script_calls(st.get("run", "")):
                    calls += 1
                    path = os.path.join(s.ROOT, script)
                    self.assertTrue(os.path.isfile(path), script)
                    if script.startswith("scripts/control/"):
                        self.assertTrue(os.access(path, os.X_OK), script)
                    with open(path, encoding="utf-8") as f:
                        source = f.read()
                    for a in args:
                        if a.startswith("--"):
                            self.assertIn('"%s"' % a if script.endswith(".py") else "%s)" % a, source, (script, a))
                    first = next((a for a in args if not a.startswith("-")), None)
                    if first and re.match(r"^[a-z][a-z-]*$", first) and script.endswith(".py"):
                        self.assertIn('"%s"' % first, source)
        self.assertGreaterEqual(calls, 6)

    def test_artifacts_flow_between_jobs(self):
        made = {}
        for job_id, job in self.jobs.items():
            for a in uploads(job):
                self.assertNotIn(a, made)
                made[a] = job_id
        self.assertEqual(made, {"gate-t1-check": "check", "gate-t1-verdict": "review"})
        for job_id, job in self.jobs.items():
            for a, path in downloads(job):
                with self.subTest(job=job_id, artifact=a):
                    self.assertIn(made[a], ancestors(self.wf, job_id))
                    self.assertTrue(path.startswith(".mkt/gate-t1/"))
        for job in self.jobs.values():
            for st in steps(job):
                if (st.get("uses") or "").startswith("actions/upload-artifact@"):
                    self.assertEqual(st["with"]["include-hidden-files"], "true")
        verdict = [st for st in steps(self.jobs["post"]) if (st.get("with") or {}).get("name") == "gate-t1-verdict"]
        self.assertEqual(verdict[0].get("continue-on-error"), "true", "a missing verdict fails closed, not crashed")
        # post reads the check job's own copy of the bundle, never the model job's.
        self.assertEqual(downloads(self.jobs["post"])[0], ("gate-t1-check", ".mkt/gate-t1/check"))

    def test_every_checkout_is_main(self):
        for job_id, job in self.jobs.items():
            for st in steps(job):
                if (st.get("uses") or "").startswith("actions/checkout@"):
                    with self.subTest(job=job_id):
                        self.assertEqual(st["with"]["ref"], "main")
                        if job_id != "check":
                            self.assertEqual(st["with"]["persist-credentials"], "false")

    def test_actions_are_pinned_to_a_major_version(self):
        for _p, node in walk(self.wf):
            if isinstance(node, dict) and isinstance(node.get("uses"), str):
                self.assertRegex(node["uses"], r"^actions/[a-z-]+@v\d+$")


if __name__ == "__main__":
    unittest.main()
