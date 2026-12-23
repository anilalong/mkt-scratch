"""Structure of .github/workflows/heartbeat.yml and kill.yml, read with the block-YAML reader of
tests/checks/test_checks_workflows.py: triggers and cron strings, minimal permissions and
timeouts per job, inputs only through env, the App token only where control-state is written,
pinned actions, and run blocks that are valid bash and call existing scripts."""

import os
import re
import subprocess
import unittest

from tests.checks.test_checks_workflows import load, walk

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORKFLOWS = os.path.join(ROOT, ".github", "workflows")
FILES = ("heartbeat.yml", "kill.yml")
ALLOWED_USES = {"actions/checkout@v4", "actions/create-github-app-token@v3"}
APP_TOKEN = "${{ steps.app.outputs.token }}"
# The heartbeat's lower job (G4b, CONTRACTS.md 24.5): one matrix job per planned lane, in that
# lane's environment, with that lane's spend-scope key.
LOWER_ENVIRONMENT = "${{ matrix.lane.environment }}"
LOWER_KEY = "${{ secrets[matrix.lane.key] }}"


def text(name):
    with open(os.path.join(WORKFLOWS, name), encoding="utf-8") as f:
        return f.read()


def wf(name):
    return load(text(name))


def steps(job):
    return job.get("steps") or []


class CommonTest(unittest.TestCase):
    def test_every_job_has_permissions_and_a_timeout(self):
        for name in FILES:
            doc = wf(name)
            self.assertEqual(doc["permissions"], {"contents": "read"}, name)
            for jid, job in doc["jobs"].items():
                with self.subTest(workflow=name, job=jid):
                    self.assertIsInstance(job.get("permissions"), dict)
                    self.assertNotIn("write-all", str(job["permissions"]))
                    self.assertTrue(str(job.get("timeout-minutes", "")).isdigit())
                    self.assertLessEqual(int(job["timeout-minutes"]), 15)
                    self.assertTrue(job["runs-on"].startswith("ubuntu-"))

    def test_no_expression_inside_run_lines(self):
        for name in FILES:
            for jid, job in wf(name)["jobs"].items():
                for st in steps(job):
                    with self.subTest(workflow=name, job=jid, step=st.get("name")):
                        self.assertNotIn("${{", st.get("run") or "")

    def test_inputs_reach_scripts_only_through_env(self):
        for name in FILES:
            for path, node in walk(wf(name)):
                if not isinstance(node, str) or "${{" not in node:
                    continue
                with self.subTest(workflow=name, path=path):
                    if re.search(r"\binputs\.|github\.event\.inputs", node):
                        self.assertTrue("env" in path or path[-1] in ("if",), path)
                    # Untrusted event fields never appear at all in these two workflows.
                    self.assertNotRegex(node, r"github\.event\.(pull_request|issue|comment|head_commit)|github\.head_ref")

    def test_secrets_only_feed_the_app_token_step(self):
        for name in FILES:
            for path, node in walk(wf(name)):
                if isinstance(node, str) and "secrets." in node:
                    with self.subTest(workflow=name, path=path):
                        self.assertEqual(path[-2], "with", path)
                        self.assertIn(path[-1], ("client-id", "private-key"))
                        self.assertIn(node, ("${{ secrets.MKT_CONTROL_APP_CLIENT_ID }}",
                                             "${{ secrets.MKT_CONTROL_APP_PRIVATE_KEY }}"))
                        # Environment secrets: the job declares `control` (deployment branch main), or,
                        # in the heartbeat's lower job (G4b, CONTRACTS.md 24.5), the planned lane's
                        # own environment lane-<slug>, which holds copies of the App secrets.
                        env = wf(name)["jobs"][path[1]]["environment"]
                        if (name, path[1]) == ("heartbeat.yml", "lower"):
                            self.assertEqual(env, LOWER_ENVIRONMENT)
                        else:
                            self.assertEqual(env, "control")
        # The one other secret reference: the lower job's spend-scope key, by the planned lane's
        # name (`secrets[...]` holds no `secrets.`, so the walk above does not see it).
        refs = [(path, node) for path, node in walk(wf("heartbeat.yml"))
                if isinstance(node, str) and re.search(r"\bsecrets\[", node)]
        self.assertEqual(refs, [(("jobs", "lower", "steps", 3, "env", "LOWER_LANE_KEY"), LOWER_KEY)])
        self.assertNotRegex(text("kill.yml"), r"\bsecrets\[")

    def test_only_the_secret_jobs_use_the_environment(self):
        # lower-failed (review finding L2) pages with GITHUB_TOKEN: no environment, no secret.
        expected = {"heartbeat.yml": {"check": "control", "lower": LOWER_ENVIRONMENT, "lower-failed": None},
                    "kill.yml": {"commit": "control", "stop": "control"}}
        for name in FILES:
            with self.subTest(workflow=name):
                self.assertEqual({j: job.get("environment") for j, job in wf(name)["jobs"].items()}, expected[name])

    def test_actions_are_pinned_and_checkout_is_main(self):
        for name in FILES:
            for jid, job in wf(name)["jobs"].items():
                for st in steps(job):
                    uses = st.get("uses")
                    if not uses:
                        continue
                    with self.subTest(workflow=name, job=jid, uses=uses):
                        self.assertIn(uses, ALLOWED_USES)
                        if uses == "actions/checkout@v4":
                            self.assertEqual(st["with"]["ref"], "main")
                            self.assertEqual(st["with"]["persist-credentials"], "false")

    def test_run_blocks_are_valid_bash_and_scripts_exist(self):
        for name in FILES:
            for job in wf(name)["jobs"].values():
                for st in steps(job):
                    script = st.get("run")
                    if not script:
                        continue
                    proc = subprocess.run(["bash", "-n"], input=script.encode(), stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE)
                    self.assertEqual(proc.returncode, 0, "%s: %s" % (name, proc.stderr.decode()))
                    for rel in re.findall(r"scripts/[A-Za-z0-9_/]+\.py", script):
                        p = os.path.join(ROOT, rel)
                        self.assertTrue(os.path.isfile(p), rel)
                        self.assertTrue(os.access(p, os.X_OK), rel)

    def test_app_token_is_used_only_for_control_state_writes(self):
        # heartbeat.py takedowns: the takedown dispatch marks control/state.json (and dispatches undo).
        # lower.py job: one control/ledger/actions.md line per pause, and its pages (G4b).
        writers = ("heartbeat.py apply", "heartbeat.py takedowns", "lower.py job", "kill_apply.py",
                   "stop_all.py ledger")
        for name in FILES:
            for jid, job in wf(name)["jobs"].items():
                for st in steps(job):
                    env = st.get("env") or {}
                    if APP_TOKEN in env.values():
                        with self.subTest(workflow=name, step=st.get("name")):
                            self.assertEqual(env.get("GH_TOKEN"), APP_TOKEN)
                            self.assertTrue(any(w in (st.get("run") or "") for w in writers), st.get("run"))
                    elif "GH_TOKEN" in env:
                        self.assertEqual(env["GH_TOKEN"], "${{ github.token }}")


class HeartbeatWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.text = text("heartbeat.yml")
        self.doc = load(self.text)

    def test_triggers_and_cron(self):
        self.assertEqual(self.doc["name"], "heartbeat")
        # The 15-minute paid schedule is always declared; MKT_GUARDRAILS_15MIN switches its runs, so
        # a template sync never comments it out in a product (review finding F7).
        self.assertEqual(self.doc["on"]["schedule"], [{"cron": "47 * * * *"}, {"cron": "*/15 * * * *"}])
        self.assertIn("workflow_dispatch", self.doc["on"])
        self.assertNotRegex(self.text, r'(?m)^\s*#\s*- cron:')
        self.assertEqual(self.doc["concurrency"], {"group": "heartbeat", "cancel-in-progress": "false"})

    def test_switch_off_starts_no_runner(self):
        # The hourly run while the switch is off: no notice job; the root job check is gated by
        # its own if, and the lower job (G4b) and lower-failed (review finding L2) need check and
        # carry the switch in their if too, so the run shows as skipped and bills nothing.
        self.assertEqual(list(self.doc["jobs"]), ["check", "lower", "lower-failed"])
        for jid, job in self.doc["jobs"].items():
            with self.subTest(job=jid):
                if jid == "check":
                    self.assertNotIn("needs", job)
                elif jid == "lower":
                    self.assertEqual(job["needs"], "check")
                else:
                    self.assertEqual(job["needs"], ["check", "lower"])
                self.assertIn("vars.MKT_CONTROL_ENABLED == 'true'", job["if"])
        self.assertNotIn("MKT_CONTROL_ENABLED != ", self.text)
        self.assertNotIn("::notice", self.text)

    def test_job_permissions_and_steps(self):
        job = self.doc["jobs"]["check"]
        # Skipped without a runner while the switch is off (the template repository, a product
        # before week 2); the first step decides exactly (GitHub's == ignores case).
        self.assertEqual(job["if"], "vars.MKT_CONTROL_ENABLED == 'true' && (github.event.schedule != '*/15 * * * *' "
                                    "|| vars.MKT_GUARDRAILS_15MIN == 'true')")
        self.assertEqual(steps(job)[1]["run"], "python3 scripts/control/switch.py require --owner")
        self.assertEqual(steps(job)[1]["env"], {"MKT_CONTROL_ENABLED": "${{ vars.MKT_CONTROL_ENABLED }}"})
        self.assertEqual(job["permissions"], {"contents": "read", "issues": "write", "pull-requests": "read",
                                              "statuses": "read"})
        runs = [st.get("run") or "" for st in steps(job)]
        check = [i for i, r in enumerate(runs) if "heartbeat.py check" in r]
        apply = [i for i, r in enumerate(runs) if "heartbeat.py apply" in r]
        mint = [i for i, st in enumerate(steps(job)) if st.get("uses") == "actions/create-github-app-token@v3"]
        self.assertEqual((len(check), len(apply), len(mint)), (1, 1, 1))
        self.assertLess(check[0], mint[0])
        self.assertLess(mint[0], apply[0])
        for var in ("MKT_TZ", "MKT_OWNER_LOGIN", "MKT_BOT_LOGIN", "MKT_DAILY_RUN_CEILING", "MKT_CEILING_ENFORCE"):
            self.assertIn("vars.%s" % var, job["env"][var])


class KillWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.doc = wf("kill.yml")

    def test_dispatch_inputs(self):
        self.assertEqual(self.doc["name"], "kill")
        self.assertEqual(list(self.doc["on"].keys()), ["workflow_dispatch"])
        inputs = self.doc["on"]["workflow_dispatch"]["inputs"]
        self.assertEqual(list(inputs.keys()), ["action", "scope", "target", "agents", "reason"])
        self.assertEqual(inputs["action"]["type"], "choice")
        self.assertEqual(inputs["action"]["options"], ["add", "clear"])
        self.assertEqual(inputs["scope"]["type"], "choice")
        self.assertEqual(inputs["scope"]["options"], ["all", "pod", "lane", "channel", "agent"])
        self.assertEqual(inputs["scope"]["default"], "all")
        self.assertEqual(inputs["reason"]["required"], "true")
        for k in ("target", "agents"):
            self.assertEqual(inputs[k]["type"], "string")
            self.assertEqual(inputs[k]["required"], "false")

    def test_pending_dispatches_queue(self):
        # Regression (security F8): with the default queue a third dispatch cancelled the second
        # while it waited; queue: max keeps every pending dispatch in order.
        self.assertEqual(self.doc["concurrency"], {"group": "kill", "cancel-in-progress": "false", "queue": "max"})

    def test_kill_is_not_behind_the_switch(self):
        # The emergency path: MKT_CONTROL_ENABLED never gates it (it needs only the App secrets).
        self.assertNotIn("vars.MKT_CONTROL_ENABLED", text("kill.yml"))
        self.assertNotIn("switch.py", text("kill.yml"))
        self.assertNotIn("if", self.doc["jobs"]["commit"])

    def test_commit_job(self):
        job = self.doc["jobs"]["commit"]
        self.assertEqual(job["permissions"], {"contents": "read"})
        first = steps(job)[0]
        self.assertEqual(first["env"]["RUN_REF"], "${{ github.ref }}")
        self.assertIn("refs/heads/main", first["run"])
        self.assertIn("exit 1", first["run"])
        row = [st for st in steps(job) if "kill_apply.py" in (st.get("run") or "")][0]
        self.assertEqual(row["id"], "row")
        self.assertEqual(row["env"]["GH_TOKEN"], APP_TOKEN)
        for k in ("action", "scope", "target", "agents", "reason"):
            self.assertEqual(row["env"]["KILL_" + k.upper()], "${{ inputs.%s }}" % k)
        self.assertEqual(job["outputs"]["committed_at"], "${{ steps.row.outputs.committed_at }}")

    def test_stop_job(self):
        job = self.doc["jobs"]["stop"]
        self.assertEqual(job["needs"], "commit")
        self.assertEqual(job["if"], "inputs.action == 'add'")
        self.assertEqual(job["permissions"], {"contents": "read", "pull-requests": "write"})
        close = [st for st in steps(job) if "stop_all.py close" in (st.get("run") or "")][0]
        self.assertEqual(close["env"]["GH_TOKEN"], "${{ github.token }}")
        self.assertEqual(close["env"]["KILL_AT"], "${{ needs.commit.outputs.committed_at }}")
        ledger = [st for st in steps(job) if "stop_all.py ledger" in (st.get("run") or "")][0]
        self.assertEqual(ledger["if"], "always()")


if __name__ == "__main__":
    unittest.main()
