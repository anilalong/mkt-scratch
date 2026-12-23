"""The lane workflows (ship-<slug>.yml, undo-<slug>.yml) against the lane rules, and the lane's place
in the session policy:

- triggers: ship on push to main and live/<slug> touching actions/; undo on workflow_dispatch only;
- no model, one job each, minimal permissions, a timeout, actions pinned to a major version;
- secrets only in a job of the Actions environment lane-<slug>: the lane key and the App secrets,
  the App secrets only in the create-github-app-token step;
- the switches: nothing starts until MKT_CONTROL_ENABLED and the lane switch are true; a live/
  push starts only with the T1 switch; the first run step checks the control switch exactly;
- one concurrency group ship-<slug> for both, never cancelled, queue: max;
- no expression in a run line; the scripts and flags a run line names exist;
- sessions: no new script on DOER_SCRIPTS, the owner tool and the ship and undo scripts are denied,
  and every lane file but actions/ is owner-only.
"""

import os
import re
import subprocess
import unittest

from tests.checks.test_checks_workflows import load, walk
from tests.integration.actions_runner import condition
from tests.integration.test_integration_workflows import script_calls
from tests.lanes.support import ENABLED, ENVIRONMENT, KEY, ROOT, SLUG, T1

from lanes import registry  # noqa: E402
from lib import bash_policy, paths  # noqa: E402

WORKFLOWS = os.path.join(ROOT, ".github", "workflows")
APP = {"client-id": "${{ secrets.MKT_CONTROL_APP_CLIENT_ID }}",
       "private-key": "${{ secrets.MKT_CONTROL_APP_PRIVATE_KEY }}"}
# The lanes add no session script. read_snapshot.sh came with the Search Console snapshot (CONTRACTS.md section 21):
# a read of the branch data into inputs/untrusted/, no write-live capability.
DOER_SCRIPTS = ("analytics.sh", "card.sh", "day0.sh", "fetch_control_memory.sh", "fetch_untrusted.sh", "lock.sh",
                "open_pr.sh", "read_snapshot.sh", "route.sh", "wake.sh")


def read(name):
    with open(os.path.join(WORKFLOWS, name), encoding="utf-8") as f:
        return f.read()


def lane_workflows():
    out = []
    for lane in registry.load():
        out.append(lane.names["ship_workflow"])
        if lane.undo:
            out.append(lane.names["undo_workflow"])
    return out


def starts(wf, variables, ref="refs/heads/main", event="push"):
    """The jobs GitHub would start a runner for, from each job's if (case-blind ==)."""
    ctx = {"github": {"event_name": event, "ref": ref, "event": {}}, "inputs": {}, "vars": dict(variables),
           "secrets": {}, "steps": {}, "needs": {}}
    out = []
    for job_id, job in wf["jobs"].items():
        if job.get("if") is None or condition(job["if"], ctx, lambda k: k == "success"):
            out.append(job_id)
    return out


class LaneWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.ship = load(read("ship-%s.yml" % SLUG))
        self.undo = load(read("undo-%s.yml" % SLUG))

    def test_every_lane_workflow_is_registered(self):
        found = sorted(n for n in os.listdir(WORKFLOWS) if re.match(r"^(ship|undo)-.*\.yml$", n))
        self.assertEqual(found, sorted(lane_workflows()))

    def test_triggers(self):
        self.assertEqual(self.ship["name"], "ship-" + SLUG)
        self.assertEqual(list(self.ship["on"]), ["push"])
        self.assertEqual(self.ship["on"]["push"], {"branches": ["main", "live/" + SLUG], "paths": ["actions/**"]})
        self.assertEqual(self.undo["name"], "undo-" + SLUG)
        self.assertEqual(list(self.undo["on"]), ["workflow_dispatch"])
        inputs = self.undo["on"]["workflow_dispatch"]["inputs"]
        self.assertEqual(sorted(inputs), ["action_id", "reason"])
        self.assertEqual(inputs["reason"]["options"], ["owner", "takedown"])
        self.assertEqual(inputs["reason"]["default"], "owner")

    def test_one_no_model_job_with_minimal_permissions(self):
        for wf, job_id in ((self.ship, "ship"), (self.undo, "undo")):
            with self.subTest(workflow=wf["name"]):
                self.assertEqual(wf["permissions"], {})
                self.assertEqual(list(wf["jobs"]), [job_id])
                job = wf["jobs"][job_id]
                self.assertEqual(job["name"], job_id)
                self.assertEqual(job["permissions"], {"contents": "read"})
                self.assertEqual(job["timeout-minutes"], "10")
                self.assertEqual(job["environment"], ENVIRONMENT)
                self.assertNotIn("needs", job)
                text = repr(wf)
                for word in ("claude", "ANTHROPIC", "control-model", "pull_request_target"):
                    self.assertNotIn(word, text)
                checkout = [st for st in job["steps"] if st.get("uses") == "actions/checkout@v4"]
                self.assertEqual(len(checkout), 1)
                self.assertEqual(checkout[0]["with"], {"ref": "main", "fetch-depth": "0", "persist-credentials": "false"})
                for _p, node in walk(wf):
                    if isinstance(node, dict) and isinstance(node.get("uses"), str):
                        self.assertRegex(node["uses"], r"^actions/[a-z-]+@v\d+$")

    def test_concurrency_serializes_every_lane_write(self):
        for wf in (self.ship, self.undo):
            with self.subTest(workflow=wf["name"]):
                self.assertEqual(wf["concurrency"], {"group": "ship-" + SLUG, "cancel-in-progress": "false",
                                                     "queue": "max"})

    def test_secrets_only_in_the_lane_environment(self):
        for wf, job_id in ((self.ship, "ship"), (self.undo, "undo")):
            job = wf["jobs"][job_id]
            with self.subTest(workflow=wf["name"]):
                refs = set(re.findall(r"secrets\.([A-Za-z0-9_]+)", repr(wf)))
                self.assertEqual(refs, {"MKT_CONTROL_APP_CLIENT_ID", "MKT_CONTROL_APP_PRIVATE_KEY", KEY})
                token = [st for st in job["steps"] if st.get("uses") == "actions/create-github-app-token@v3"]
                self.assertEqual(len(token), 1)
                self.assertEqual(token[0]["with"], APP)
                self.assertEqual(token[0]["id"], "app")
                for st in job["steps"]:
                    if st is not token[0]:
                        self.assertNotIn("MKT_CONTROL_APP", repr(st))
                    env = st.get("env") or {}
                    if any("secrets." in str(v) for v in env.values()):
                        self.assertEqual([k for k, v in env.items() if "secrets." in str(v)], [KEY])
                        self.assertEqual(env[KEY], "${{ secrets.%s }}" % KEY)
                        self.assertEqual(env["GH_TOKEN"], "${{ steps.app.outputs.token }}")

    def test_the_switches(self):
        on = {"MKT_CONTROL_ENABLED": "true", ENABLED: "true"}
        for wf, event in ((self.ship, "push"), (self.undo, "workflow_dispatch")):
            with self.subTest(workflow=wf["name"]):
                for variables in ({}, {"MKT_CONTROL_ENABLED": "true"}, {ENABLED: "true"},
                                  {"MKT_CONTROL_ENABLED": "true", ENABLED: "false"},
                                  {"MKT_CONTROL_ENABLED": "false", ENABLED: "true"}):
                    self.assertEqual(starts(wf, variables, event=event), [], variables)
                self.assertEqual(len(starts(wf, on, event=event)), 1)
                job = list(wf["jobs"].values())[0]
                first_run = [st for st in job["steps"] if "run" in st][0]
                self.assertEqual(first_run["run"], "python3 scripts/control/switch.py require")
                self.assertEqual(first_run["env"], {"MKT_CONTROL_ENABLED": "${{ vars.MKT_CONTROL_ENABLED }}"})
        live = "refs/heads/live/" + SLUG
        self.assertEqual(starts(self.ship, on, ref=live), [])
        self.assertEqual(starts(self.ship, dict(on, **{T1: "false"}), ref=live), [])
        self.assertEqual(starts(self.ship, dict(on, **{T1: "true"}), ref=live), ["ship"])
        self.assertNotIn(T1, read("undo-%s.yml" % SLUG))

    def test_run_lines_hold_no_expression_and_call_existing_scripts(self):
        calls = 0
        for wf in (self.ship, self.undo):
            for job in wf["jobs"].values():
                for st in job["steps"]:
                    script = st.get("run")
                    if not script:
                        continue
                    self.assertNotIn("${{", script)
                    self.assertNotRegex(script, r"github\.|inputs\.")
                    p = subprocess.run(["bash", "-n"], input=script, universal_newlines=True,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                    self.assertEqual(p.returncode, 0, p.stderr)
                    for path, args in script_calls(script):
                        calls += 1
                        full = os.path.join(ROOT, path)
                        self.assertTrue(os.access(full, os.X_OK), path)
                        with open(full, encoding="utf-8") as f:
                            source = f.read()
                        for a in args:
                            if a.startswith("--"):
                                self.assertIn('"%s"' % a.split("=", 1)[0], source)
        self.assertEqual(calls, 4)

    def test_event_fields_reach_the_scripts_through_env_only(self):
        for wf in (self.ship, self.undo):
            for path, node in walk(wf):
                if isinstance(node, str) and re.search(r"github\.event|inputs\.|triggering_actor", node):
                    self.assertIn("env", [str(p) for p in path], "/".join(str(p) for p in path))
        ship_env = [st for st in self.ship["jobs"]["ship"]["steps"] if st.get("name") == "Ship the added actions"][0]["env"]
        self.assertEqual(ship_env["PUSH_SHA"], "${{ github.event.after }}")
        self.assertEqual(ship_env["PUSH_REF"], "${{ github.ref }}")
        undo_env = [st for st in self.undo["jobs"]["undo"]["steps"] if st.get("name") == "Undo the action"][0]["env"]
        self.assertEqual(undo_env["ACTION_ID"], "${{ inputs.action_id }}")
        self.assertEqual(undo_env["DISPATCH_ACTOR"], "${{ github.triggering_actor }}")

    def test_the_result_is_kept(self):
        for wf, name in ((self.ship, "ship"), (self.undo, "undo")):
            up = [st for st in list(wf["jobs"].values())[0]["steps"] if st.get("uses") == "actions/upload-artifact@v4"]
            self.assertEqual(len(up), 1)
            self.assertEqual(up[0]["if"], "always()")
            self.assertEqual(up[0]["with"], {"name": "%s-result" % name, "path": ".mkt/%s" % name,
                                             "include-hidden-files": "true", "if-no-files-found": "ignore"})


class SessionPolicyTest(unittest.TestCase):
    """Nothing gives a doer session or a model job a write-live capability."""

    def test_no_new_session_script(self):
        self.assertEqual(tuple(bash_policy.DOER_SCRIPTS), DOER_SCRIPTS)

    def test_sessions_cannot_run_the_lane_tools(self):
        for command in ("scripts/new_lane.sh --check", "bash scripts/new_lane.sh --lane a:b", "./scripts/new_lane.sh",
                        "python3 scripts/control/ship.py --lane dryrun:noop",
                        "python3 scripts/control/undo.py --lane dryrun:noop --action-id B-2026w43-01",
                        "scripts/control/ship.py", "python3 scripts/new_lane.py --check"):
            with self.subTest(command=command):
                allowed, rule, _reason = bash_policy.check(command, "acme/mkt", ROOT)
                self.assertFalse(allowed)
                self.assertTrue(rule)

    def test_lane_files_are_owner_only_except_the_action_files(self):
        for rel in ("policy/lanes.yaml", ".github/lane-templates/ship.yml.tmpl", ".github/workflows/ship-dryrun-noop.yml",
                    "scripts/lanes/dryrun_noop.py", "scripts/control/ship.py", "scripts/new_lane.py"):
            with self.subTest(path=rel):
                self.assertFalse(paths.is_doer_writable(rel))
        self.assertTrue(paths.is_doer_writable("actions/B-2026w43-01.json"))


if __name__ == "__main__":
    unittest.main()
