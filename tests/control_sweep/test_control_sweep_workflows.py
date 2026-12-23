"""Structure of control-sweep.yml, scorecard.yml and trust.yml (docs/CONTRACTS.md sections 16.1
to 16.3), read with the block-YAML reader of tests/checks: triggers and crons, minimal
permissions and timeouts per job, the App token only where control-state is written or the
scorecard pull request is opened, model jobs read-only, actions pinned, no expression inside a
run script, and the prompt templates matching the values the scripts write."""

import os
import re
import subprocess
import sys
import unittest

from tests.checks.test_checks_workflows import load, walk

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORKFLOWS = os.path.join(ROOT, ".github", "workflows")
PROMPTS = os.path.join(ROOT, ".github", "control", "prompts")
if os.path.join(ROOT, "scripts") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "scripts"))

from control import limits  # noqa: E402

ALLOWED_USES = {"actions/checkout@v4", "actions/setup-python@v5", "actions/upload-artifact@v4",
                "actions/download-artifact@v4", "actions/create-github-app-token@v3", "./.github/actions/control-model"}
APP_TOKEN = "actions/create-github-app-token@v3"
MODEL_ACTION = "./.github/actions/control-model"
APP_WITH = {"client-id": "${{ secrets.MKT_CONTROL_APP_CLIENT_ID }}",
            "private-key": "${{ secrets.MKT_CONTROL_APP_PRIVATE_KEY }}"}

PERMISSIONS = {
    "control-sweep": {
        "scan": {"contents": "read", "pull-requests": "read", "issues": "read"},
        "review": {"contents": "read", "pull-requests": "read"},
        "apply": {"contents": "read", "pull-requests": "write", "issues": "write"},
    },
    "scorecard": {
        "collect": {"contents": "read", "pull-requests": "read", "statuses": "read"},
        "score": {"contents": "read", "pull-requests": "read"},
        "publish": {"contents": "read"},
    },
    "trust": {"apply": {"contents": "read"}},
}
APP_JOBS = {"control-sweep": ["apply"], "scorecard": ["publish"], "trust": ["apply"]}
MODEL_JOBS = {"control-sweep": {"review": "sweep"}, "scorecard": {"score": "scorecard"}, "trust": {}}
# The no-model job that resolves each model job's limits, and its scripts/control/limits.py name.
LIMITS = {"control-sweep": ("scan", "sweep"), "scorecard": ("collect", "scorecard")}
# Jobs that read a secret declare the Actions environment `control`; no other job does.
ENVIRONMENT_JOBS = {"control-sweep": ["apply", "review"], "scorecard": ["publish", "score"], "trust": ["apply"]}
PROMPT_KEYS = {"sweep": ["run", "injection_hits", "t0_sample", "integrity_prs", "open_prs"],
               "scorecard": ["run", "sample"]}


def read(name):
    with open(os.path.join(WORKFLOWS, name + ".yml"), encoding="utf-8") as f:
        return f.read()


def wf(name):
    return load(read(name))


def steps(job):
    return job.get("steps") or []


class WorkflowShapeTest(unittest.TestCase):
    def test_names_and_triggers(self):
        sweep = wf("control-sweep")
        self.assertEqual(sweep["name"], "control-sweep")
        self.assertEqual(sweep["on"]["schedule"], [{"cron": "17 7 * * *"}])
        inp = sweep["on"]["workflow_dispatch"]["inputs"]["t0_sample"]
        self.assertEqual((inp["type"], inp["default"]), ("boolean", "false"))
        score = wf("scorecard")
        self.assertEqual(score["name"], "scorecard")
        self.assertEqual(score["on"]["schedule"], [{"cron": "17 5 * * 5"}])
        self.assertIn("workflow_dispatch", score["on"])
        trust = wf("trust")
        self.assertEqual(trust["name"], "trust")
        self.assertEqual(list(trust["on"]), ["pull_request_target"])
        self.assertEqual(trust["on"]["pull_request_target"], {"branches": ["main"], "types": ["closed"]})
        job = trust["jobs"]["apply"]
        self.assertIn("github.event.pull_request.merged == true", job["if"])
        self.assertIn("contains(github.event.pull_request.labels.*.name, 'promotion')", job["if"])
        self.assertEqual(job["timeout-minutes"], "10")   # trust.yaml within 10 minutes of the merge

    def test_permissions_and_timeouts(self):
        for name, jobs in PERMISSIONS.items():
            doc = wf(name)
            with self.subTest(workflow=name):
                self.assertEqual(doc["permissions"], {})
                if name == "trust":
                    self.assertNotIn("concurrency", doc)   # job level, see test_trust_concurrency
                else:
                    self.assertEqual(doc["concurrency"]["cancel-in-progress"], "false")
                self.assertEqual(sorted(doc["jobs"]), sorted(jobs))
                for job_id, perms in jobs.items():
                    job = doc["jobs"][job_id]
                    self.assertEqual(job["permissions"], perms, job_id)
                    self.assertTrue(job["runs-on"].startswith("ubuntu-"))
                    self.assertTrue(re.match(r"^\d+$", job["timeout-minutes"]), job_id)
                    limit = limits.JOB_TIMEOUT_MINUTES if job_id in MODEL_JOBS[name] else 35
                    self.assertLessEqual(int(job["timeout-minutes"]), limit)
                    self.assertEqual(job.get("name"), job_id)

    def test_trust_concurrency(self):
        # Regression (security F7): a workflow-level group let any closed pull request cancel a
        # promotion run that was pending. Only the apply job joins, and pending runs queue.
        job = wf("trust")["jobs"]["apply"]
        self.assertEqual(job["concurrency"], {"group": "trust", "cancel-in-progress": "false", "queue": "max"})

    def test_app_token_only_in_the_writing_jobs(self):
        for name in PERMISSIONS:
            doc = wf(name)
            for job_id, job in doc["jobs"].items():
                uses = [s.get("uses") for s in steps(job)]
                with self.subTest(workflow=name, job=job_id):
                    if job_id in APP_JOBS[name]:
                        self.assertEqual(uses.count(APP_TOKEN), 1)
                        mint = [s for s in steps(job) if s.get("uses") == APP_TOKEN][0]
                        self.assertEqual(mint["with"], APP_WITH)
                        users = [s for s in steps(job) if "app-token" in str((s.get("env") or {}).get("GH_TOKEN", ""))]
                        self.assertTrue(users)
                        for s in users:
                            self.assertTrue(any(x in s["run"] for x in ("sweep_apply.py state", "scorecard_publish.py",
                                                                         "trust_apply.py")), s.get("name"))
                    else:
                        self.assertNotIn(APP_TOKEN, uses)
                    text = str(job)
                    self.assertEqual("ANTHROPIC_API_KEY" in text, job_id in MODEL_JOBS[name])

    def test_model_jobs(self):
        for name, jobs in MODEL_JOBS.items():
            doc = wf(name)
            for job_id, verdict in jobs.items():
                job = doc["jobs"][job_id]
                with self.subTest(workflow=name, job=job_id):
                    self.assertEqual(job["permissions"], {"contents": "read", "pull-requests": "read"})
                    self.assertEqual(job["env"]["ANTHROPIC_API_KEY"], "${{ secrets.ANTHROPIC_API_KEY }}")
                    self.assertEqual(job["env"]["GH_TOKEN"], "${{ github.token }}")
                    checkout = [s for s in steps(job) if s.get("uses") == "actions/checkout@v4"][0]
                    self.assertEqual(checkout["with"], {"ref": "main", "persist-credentials": "false"})
                    model = [s for s in steps(job) if s.get("uses") == MODEL_ACTION]
                    self.assertEqual(len(model), 1)
                    self.assertEqual((model[0]["with"]["name"], model[0]["with"]["prompt"]), (verdict, verdict))
                    self.assertTrue(os.path.isfile(os.path.join(PROMPTS, verdict + ".md")))
                    # Limits come from the no-model job before (scripts/control/limits.py), never raw.
                    up, ljob = LIMITS[name]
                    self.assertEqual(job["needs"], up)
                    for key, out in (("max-turns", "max_turns"), ("max-budget-usd", "max_budget_usd"),
                                     ("timeout-seconds", "timeout_seconds")):
                        self.assertEqual(model[0]["with"][key], "${{ needs.%s.outputs.%s }}" % (up, out))
                        self.assertEqual(doc["jobs"][up]["outputs"][out], "${{ steps.limits.outputs.%s }}" % out)
                    lim = [s for s in steps(doc["jobs"][up]) if s.get("id") == "limits"][0]
                    self.assertEqual(lim["run"], "python3 scripts/control/limits.py %s" % ljob)
                    names = limits.variable_names(ljob)
                    self.assertEqual(lim["env"], {names[k]: "${{ vars.%s || '%s' }}" % (names[k], limits.DEFAULTS[ljob][k])
                                                  for k in names})
                    self.assertEqual(int(job["timeout-minutes"]), limits.JOB_TIMEOUT_MINUTES)
                    self.assertLess(limits.CEILINGS["timeout_minutes"] * 60, int(job["timeout-minutes"]) * 60)
                    # The next job downloads the model artifact by the composite action's name.
                    downloads = [s for j in doc["jobs"].values() for s in steps(j)
                                 if s.get("uses") == "actions/download-artifact@v4"
                                 and s["with"]["name"] == "control-" + verdict]
                    self.assertEqual(len(downloads), 1)
                    self.assertEqual(downloads[0]["continue-on-error"], "true")
                    self.assertEqual(downloads[0]["with"]["path"], ".mkt/control")

    def test_secrets_only_in_environment_jobs(self):
        for name in PERMISSIONS:
            doc = wf(name)
            got = sorted(j for j, job in doc["jobs"].items() if job.get("environment"))
            with self.subTest(workflow=name):
                self.assertEqual(got, sorted(ENVIRONMENT_JOBS[name]))
                for job_id, job in doc["jobs"].items():
                    self.assertEqual("secrets." in str(job), job_id in ENVIRONMENT_JOBS[name], job_id)
                    if job.get("environment"):
                        self.assertEqual(job["environment"], "control")

    def test_switch_off_skips_every_job_without_a_runner(self):
        for name, first in (("control-sweep", "scan"), ("scorecard", "collect")):
            doc = wf(name)
            with self.subTest(workflow=name):
                # No notice job: the only root job is gated by its own if, so a switched-off run
                # shows as skipped and bills nothing.
                roots = [j for j, job in doc["jobs"].items() if "needs" not in job]
                self.assertEqual(roots, [first])
                self.assertNotIn("MKT_CONTROL_ENABLED != ", read(name))
                self.assertNotIn("::notice", read(name))
                job = doc["jobs"][first]
                self.assertEqual(job["if"], "vars.MKT_CONTROL_ENABLED == 'true'")
                switch = steps(job)[1]
                self.assertEqual(switch["run"], "python3 scripts/control/switch.py require --owner")
                self.assertEqual(switch["env"], {"MKT_CONTROL_ENABLED": "${{ vars.MKT_CONTROL_ENABLED }}",
                                                 "MKT_OWNER_LOGIN": "${{ vars.MKT_OWNER_LOGIN }}"})
                # Every other job needs the first one, so it is skipped with it.
                for job_id, other in doc["jobs"].items():
                    if job_id != first:
                        self.assertIn(first, [other["needs"]] if isinstance(other["needs"], str) else other["needs"])
        trust = wf("trust")["jobs"]["apply"]
        self.assertTrue(trust["if"].startswith("vars.MKT_CONTROL_ENABLED == 'true' && "))
        names = [s.get("run") or s.get("uses") for s in steps(trust)]
        self.assertLess(names.index("python3 scripts/control/switch.py require"), names.index(APP_TOKEN))

    def test_downstream_jobs_read_their_own_artifacts(self):
        sweep = wf("control-sweep")
        scan_up = [s for s in steps(sweep["jobs"]["scan"]) if s.get("uses") == "actions/upload-artifact@v4"][0]
        self.assertEqual((scan_up["with"]["name"], scan_up["with"]["path"]), ("sweep-scan", ".mkt/sweep/"))
        self.assertEqual(sweep["jobs"]["scan"]["outputs"]["needs_model"], "${{ steps.scan.outputs.needs_model }}")
        self.assertEqual(sweep["jobs"]["review"]["if"], "needs.scan.outputs.needs_model == 'true'")
        self.assertIn("!cancelled()", sweep["jobs"]["apply"]["if"])
        self.assertIn("needs.scan.result == 'success'", sweep["jobs"]["apply"]["if"])
        names = [s["with"]["name"] for s in steps(sweep["jobs"]["apply"]) if s.get("uses") == "actions/download-artifact@v4"]
        self.assertEqual(names, ["sweep-scan", "control-sweep"])
        model = [s for s in steps(sweep["jobs"]["review"]) if s.get("uses") == MODEL_ACTION][0]
        self.assertEqual(model["with"]["vars-file"], ".mkt/sweep/vars.json")
        score = wf("scorecard")
        names = [s["with"]["name"] for s in steps(score["jobs"]["publish"]) if s.get("uses") == "actions/download-artifact@v4"]
        self.assertEqual(names, ["scorecard-collect", "control-scorecard"])
        model = [s for s in steps(score["jobs"]["score"]) if s.get("uses") == MODEL_ACTION][0]
        self.assertEqual(model["with"]["vars-file"], ".mkt/scorecard-prompt/vars.json")
        prs_step = [s for s in steps(sweep["jobs"]["apply"]) if "sweep_apply.py prs" in s.get("run", "")][0]
        self.assertEqual(prs_step["env"]["GH_TOKEN"], "${{ github.token }}")
        self.assertEqual(prs_step["if"], "${{ !cancelled() }}")

    def test_scorecard_model_job_sees_no_computed_value(self):
        """Regression (review F06, Phase 3): the score job downloaded the whole scorecard-collect
        artifact, so agent_evaluator could Read scores.json (sample[].computed, outputs[].values)
        before it judged, and vars.json carried the per-agent scores. The model job now downloads
        scorecard-prompt alone, which holds vars.json and nothing else."""
        score = wf("scorecard")
        downloads = [s["with"] for s in steps(score["jobs"]["score"]) if s.get("uses") == "actions/download-artifact@v4"]
        self.assertEqual(downloads, [{"name": "scorecard-prompt", "path": ".mkt/scorecard-prompt"}])
        uploads = dict((s["with"]["name"], s["with"]["path"]) for s in steps(score["jobs"]["collect"])
                       if s.get("uses") == "actions/upload-artifact@v4")
        self.assertEqual(uploads, {"scorecard-collect": ".mkt/scorecard/", "scorecard-prompt": ".mkt/scorecard-prompt/"})
        compute = [s for s in steps(score["jobs"]["collect"]) if "scorecard.py compute" in s.get("run", "")][0]
        self.assertIn("--out .mkt/scorecard --prompt-out .mkt/scorecard-prompt", compute["run"])
        with open(os.path.join(PROMPTS, "scorecard.md"), encoding="utf-8") as f:
            self.assertNotIn("{{scores}}", f.read())

    def test_actions_pinned_and_runs_clean(self):
        for name in PERMISSIONS:
            text = read(name)
            doc = load(text)
            for path, node in walk(doc):
                if path and path[-1] == "uses":
                    with self.subTest(workflow=name, uses=node):
                        self.assertIn(node, ALLOWED_USES)
            for job_id, job in doc["jobs"].items():
                for s in steps(job):
                    script = s.get("run")
                    if not script:
                        continue
                    with self.subTest(workflow=name, step=s.get("name")):
                        self.assertNotIn("${{", script)
                        p = subprocess.run(["bash", "-n"], input=script.encode(), stdout=subprocess.PIPE,
                                           stderr=subprocess.PIPE)
                        self.assertEqual(p.returncode, 0, p.stderr.decode())
                        for rel in re.findall(r"scripts/control/[a-z_]+\.py", script):
                            self.assertTrue(os.access(os.path.join(ROOT, rel), os.X_OK), rel)
            for field in ("pull_request.title", "pull_request.body", "head.ref", "head_ref", "label.name",
                          "comment.body", "github.event.inputs"):
                self.assertNotIn(field, text, "%s: %s" % (name, field))


class PromptTemplateTest(unittest.TestCase):
    def test_placeholders_match_the_values_the_scripts_write(self):
        import sys
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        from control import render_prompt
        for name, keys in PROMPT_KEYS.items():
            with self.subTest(prompt=name):
                with open(os.path.join(PROMPTS, name + ".md"), encoding="utf-8") as f:
                    text = f.read()
                self.assertEqual(sorted(k for _n, k in render_prompt.placeholders(text)), sorted(keys))
                self.assertIn("data key=", text)
                self.assertIn(".mkt/control/%s.json" % name, text)
                for control in (("compliance_policy_reviewer", "agent_evaluator", "measurement_integrity_auditor")
                                if name == "sweep" else ("agent_evaluator",)):
                    self.assertIn("`%s`" % control, text)

    def test_scan_and_collect_write_those_keys(self):
        import sys
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        from control import sweep_scan
        import scorecard
        scan = {"date": "d", "now": "n", "since": "s", "friday": False, "main_sha": "m", "injection": [],
                "t0": {"population": 0, "drawn": False, "sample": []}, "integrity_prs": [], "open_prs": []}
        self.assertEqual(sorted(sweep_scan.prompt_vars(scan)), sorted(PROMPT_KEYS["sweep"]))
        # The scorecard's values come from scripts/scorecard.py, which computes the scores.
        scores = {"week": "w", "date": "d", "main_sha": "m", "scores": [], "outputs": [], "sample": []}
        self.assertEqual(sorted(scorecard.prompt_vars(scores)), sorted(PROMPT_KEYS["scorecard"]))


if __name__ == "__main__":
    unittest.main()
