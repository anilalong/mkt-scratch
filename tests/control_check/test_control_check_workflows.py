"""Structure of .github/workflows/control-check.yml and control-premortem.yml (docs/CONTRACTS.md
sections 16.1 to 16.5), read with the block-YAML reader of tests/checks."""

import os
import re
import subprocess
import sys
import unittest

from tests.checks.test_checks_workflows import load, walk

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORKFLOWS = os.path.join(ROOT, ".github", "workflows")
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from control import limits, post_check, post_premortem, precheck  # noqa: E402

CHECK_TYPES = ["opened", "synchronize", "reopened", "ready_for_review", "labeled", "unlabeled", "closed"]
# Event fields a pull request author controls. They may reach a step only as an env value.
UNTRUSTED = ("github.event.pull_request.title", "github.event.pull_request.body",
             "github.event.pull_request.head.ref", "github.head_ref", "github.event.label.name",
             "github.event.pull_request.labels", "github.event.pull_request.head.label",
             "github.event.comment.body", "github.event.review.body")
READ_ONLY = {"contents": "read", "pull-requests": "read"}
APP_TOKEN_ACTION = "actions/create-github-app-token@v3"


def read(name):
    with open(os.path.join(WORKFLOWS, name), encoding="utf-8") as f:
        return f.read()


def steps_of(wf):
    for job_id, job in wf["jobs"].items():
        for st in job.get("steps") or []:
            yield job_id, st


class CommonRulesMixin(object):
    NAME = None
    BRANCHES = ["main"]   # pull_request_target base branches
    MODEL_JOBS = ["review"]   # the jobs that run the composite model action
    UPSTREAM = None      # the no-model job that resolves the model limits
    LIMITS_JOB = None    # scripts/control/limits.py job name

    def setUp(self):
        self.text = read(self.NAME)
        self.wf = load(self.text)

    def test_parses_and_names_itself(self):
        self.assertEqual(self.wf["name"], self.NAME[:-4])

    def test_pull_request_target_on_main_only(self):
        self.assertEqual(list(self.wf["on"].keys()), ["pull_request_target"])
        self.assertEqual(self.wf["on"]["pull_request_target"]["branches"], self.BRANCHES)
        for k in ("paths", "paths-ignore", "branches-ignore"):
            self.assertNotIn(k, self.wf["on"]["pull_request_target"])

    def test_permissions_per_job(self):
        self.assertEqual(self.wf["permissions"], {})
        for job_id, job in self.wf["jobs"].items():
            with self.subTest(job=job_id):
                perms = job.get("permissions")
                self.assertIsInstance(perms, dict, "every job declares its own permissions")
                for scope, level in perms.items():
                    self.assertIn(level, ("read", "write"))
                    self.assertIn(scope, ("contents", "pull-requests", "statuses", "issues"))
                    if level == "write":
                        self.assertIn(scope, ("pull-requests", "statuses"), "%s may only read %s" % (job_id, scope))
                self.assertTrue(job["runs-on"].startswith("ubuntu-"))
                self.assertTrue(str(job.get("timeout-minutes", "")).isdigit(), "timeout-minutes")
                # The model job's backstop is the 45-minute model ceiling plus setup and upload.
                limit = limits.JOB_TIMEOUT_MINUTES if job_id in self.MODEL_JOBS else 30
                self.assertLessEqual(int(job["timeout-minutes"]), limit)

    def test_model_job_is_read_only_and_alone_with_the_key(self):
        model_jobs = [j for j, job in self.wf["jobs"].items()
                      if any(st.get("uses") == "./.github/actions/control-model" for st in job.get("steps") or [])]
        # review decides control/check; report judges the numbers of a business review (section 27.3).
        self.assertEqual(model_jobs, self.MODEL_JOBS)
        for job_id in model_jobs:
            job = self.wf["jobs"][job_id]
            self.assertEqual(job["permissions"], READ_ONLY)
            self.assertEqual(job["env"]["ANTHROPIC_API_KEY"], "${{ secrets.ANTHROPIC_API_KEY }}")
            self.assertEqual(job["env"]["GH_TOKEN"], "${{ github.token }}")
            for st in job["steps"]:
                if st.get("uses") == "actions/checkout@v4":
                    self.assertEqual(st["with"]["persist-credentials"], "false")
                self.assertNotIn("run", st, "a model job runs only the composite action and setup steps")
        for job_id, job in self.wf["jobs"].items():
            if job_id not in model_jobs:
                for path, node in walk(job):
                    if isinstance(node, str):
                        self.assertNotIn("ANTHROPIC_API_KEY", node, job_id)

    def test_every_checkout_is_main(self):
        checkouts = [st for _j, st in steps_of(self.wf) if st.get("uses") == "actions/checkout@v4"]
        self.assertTrue(checkouts)
        for st in checkouts:
            self.assertEqual(st["with"]["ref"], "main")

    def test_no_expression_in_run_scripts(self):
        for job_id, st in steps_of(self.wf):
            run = st.get("run")
            if run:
                with self.subTest(job=job_id, step=st.get("name")):
                    self.assertNotIn("${{", run)
                    for field in UNTRUSTED:
                        self.assertNotIn(field, run)

    def test_untrusted_fields_only_as_env_values(self):
        for path, node in walk(self.wf):
            if not isinstance(node, str):
                continue
            for field in UNTRUSTED:
                if field in node:
                    # A label name may be compared in an `if` or in a concurrency group (the result
                    # is a fixed word, never the label text).
                    compared = field == "github.event.label.name" and (
                        (path and path[-1] == "if")
                        or (tuple(path[-2:]) == ("concurrency", "group")
                            and "github.event.label.name == 'plan' && 'plan' ||" in node))
                    allowed = "env" in path or compared
                    self.assertTrue(allowed, "%s at %s" % (field, "/".join(str(p) for p in path)))
        for field in ("github.event.pull_request.title", "github.event.pull_request.body"):
            self.assertNotIn(field, self.text)

    def test_actions_pinned_to_major_versions(self):
        for _j, st in steps_of(self.wf):
            uses = st.get("uses")
            if uses:
                with self.subTest(uses=uses):
                    self.assertTrue(re.match(r"^[a-z0-9-]+/[a-z0-9-]+@v\d+$", uses)
                                    or uses == "./.github/actions/control-model", uses)

    def test_run_blocks_are_valid_bash(self):
        for job_id, st in steps_of(self.wf):
            run = st.get("run")
            if run:
                proc = subprocess.run(["bash", "-n"], input=run.encode(), stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE)
                self.assertEqual(proc.returncode, 0, "%s: %s" % (job_id, proc.stderr.decode()))

    def test_scripts_named_in_run_lines_exist(self):
        for _j, st in steps_of(self.wf):
            for m in re.finditer(r"scripts/[A-Za-z0-9_/.-]+\.(?:py|sh)", st.get("run") or ""):
                self.assertTrue(os.path.isfile(os.path.join(ROOT, m.group(0))), m.group(0))

    def test_model_step_inputs(self):
        self.model_step_inputs()

    def model_step_inputs(self):
        review = self.wf["jobs"]["review"]
        step = [st for st in review["steps"] if st.get("uses") == "./.github/actions/control-model"][0]
        w = step["with"]
        self.assertTrue(os.path.isfile(os.path.join(ROOT, ".github", "control", "prompts", w["prompt"] + ".md")))
        self.assertEqual(w["vars-file"], ".mkt/control/vars.json")
        # The limits come from the no-model job before, which ran scripts/control/limits.py.
        up = self.UPSTREAM
        self.assertEqual(review["needs"], up)
        for key, out in (("max-turns", "max_turns"), ("max-budget-usd", "max_budget_usd"),
                         ("timeout-seconds", "timeout_seconds")):
            self.assertEqual(w[key], "${{ needs.%s.outputs.%s }}" % (up, out))
            self.assertEqual(self.wf["jobs"][up]["outputs"][out], "${{ steps.limits.outputs.%s }}" % out)
        step = [st for st in self.wf["jobs"][up]["steps"] if st.get("id") == "limits"][0]
        self.assertEqual(step["run"], "python3 scripts/control/limits.py %s" % self.LIMITS_JOB)
        names = limits.variable_names(self.LIMITS_JOB)
        d = limits.DEFAULTS[self.LIMITS_JOB]
        self.assertEqual(step["env"], {names[k]: "${{ vars.%s || '%s' }}" % (names[k], d[k]) for k in names})
        # The ceiling still stops the model in time for the artifact upload.
        self.assertEqual(int(review["timeout-minutes"]), limits.JOB_TIMEOUT_MINUTES)
        self.assertLess(limits.CEILINGS["timeout_minutes"] * 60 + 120, int(review["timeout-minutes"]) * 60)
        self.assertEqual(review["environment"], "control")
        return w


class ControlCheckWorkflowTest(CommonRulesMixin, unittest.TestCase):
    NAME = "control-check.yml"
    # T1 pull requests target live/<slug>, whose ruleset requires control/check (CONTRACTS.md 23.8).
    BRANCHES = ["main", "live/**"]
    MODEL_JOBS = ["review", "report"]
    UPSTREAM = "precheck"
    LIMITS_JOB = "check"

    def test_trigger_types(self):
        self.assertEqual(self.wf["on"]["pull_request_target"]["types"], CHECK_TYPES)

    def test_concurrency_per_pull_request(self):
        c = self.wf["concurrency"]
        self.assertIn("github.event.pull_request.number", c["group"])
        # synchronize cancels the run in progress; closed (the merged line) never does.
        self.assertEqual(c["cancel-in-progress"], "${{ github.event.action != 'closed' }}")
        self.assertIn("'closed'", c["group"])

    def test_job_ids_and_order(self):
        jobs = self.wf["jobs"]
        self.assertEqual(list(jobs), ["precheck", "review", "post", "ledger", "report", "report-note", "app-copy"])
        self.assertEqual(jobs["review"]["needs"], "precheck")
        self.assertEqual(jobs["review"]["if"], "needs.precheck.outputs.needs_model == 'true' && "
                                               "needs.precheck.outputs.enabled == 'true'")
        self.assertEqual(jobs["post"]["needs"], ["precheck", "review"])
        self.assertIn("!cancelled()", jobs["post"]["if"])
        self.assertIn("needs.precheck.outputs.needs_model == 'true'", jobs["post"]["if"])
        self.assertEqual(jobs["ledger"]["needs"], ["precheck", "post"])
        for cond in ("'overturned'", "'block'", "github.event.pull_request.merged == true"):
            self.assertIn(cond, jobs["ledger"]["if"])
        # The switch: no ledger line, so no App token, while the control plane is off.
        self.assertIn("!cancelled() && needs.precheck.outputs.enabled == 'true' && (", jobs["ledger"]["if"])

    def test_switch_reaches_the_precheck(self):
        job = self.wf["jobs"]["precheck"]
        self.assertEqual(job["env"]["MKT_CONTROL_ENABLED"], "${{ vars.MKT_CONTROL_ENABLED }}")
        self.assertEqual(job["outputs"]["enabled"], "${{ steps.precheck.outputs.enabled }}")
        self.assertNotIn("MKT_CONTROL_ENABLED", job["if"], "precheck runs while off: it posts the off status")

    def test_only_the_secret_jobs_use_the_environment(self):
        envs = {j: job.get("environment") for j, job in self.wf["jobs"].items()}
        self.assertEqual(envs, {"precheck": None, "review": "control", "post": None, "ledger": "control",
                                "report": "control", "report-note": "control", "app-copy": "control"})

    def test_precheck_job(self):
        job = self.wf["jobs"]["precheck"]
        self.assertEqual(job["permissions"], {"contents": "read", "pull-requests": "read", "statuses": "write"})
        self.assertEqual(job["outputs"]["needs_model"], "${{ steps.precheck.outputs.needs_model }}")
        self.assertEqual(job["outputs"]["mode"], "${{ steps.precheck.outputs.mode }}")
        env = job["env"]
        self.assertEqual(env["HEAD_REF"], "${{ github.event.pull_request.head.ref }}")
        self.assertEqual(env["PR_LABELS"], "${{ toJSON(github.event.pull_request.labels.*.name) }}")
        self.assertEqual(env["HEAD_SHA"], "${{ github.event.pull_request.head.sha }}")
        runs = [st.get("run") or "" for st in job["steps"]]
        self.assertTrue(any("refs/pull/${PR_NUMBER}/head" in r for r in runs))
        self.assertTrue(any("scripts/fetch_control_memory.sh" in r for r in runs))
        pre = [st for st in job["steps"] if "scripts/control/precheck.py" in (st.get("run") or "")]
        self.assertEqual(len(pre), 1)
        self.assertEqual(pre[0]["id"], "precheck")
        for flag in ("--live", "--post"):
            self.assertIn(flag, pre[0]["run"])
        checkout = job["steps"][0]
        self.assertEqual(checkout["with"]["fetch-depth"], "0")
        for r in runs:
            self.assertNotIn("git checkout", r)
            self.assertNotIn("git switch", r)
        err = [st for st in job["steps"] if "post-status" in (st.get("run") or "")]
        self.assertEqual(len(err), 1)
        self.assertTrue(err[0]["if"].startswith("failure()"))
        self.assertIn(" error control/check ", err[0]["run"])

    def test_review_job(self):
        w = self.model_step_inputs()
        self.assertEqual((w["name"], w["prompt"]), ("control-check", "control-check"))
        dl = [st for st in self.wf["jobs"]["review"]["steps"] if st.get("uses") == "actions/download-artifact@v4"]
        self.assertEqual(dl[0]["with"], {"name": "control-check-precheck", "path": ".mkt/control"})

    def test_post_job(self):
        job = self.wf["jobs"]["post"]
        self.assertEqual(job["permissions"], {"contents": "read", "pull-requests": "write", "statuses": "write"})
        dls = {st["with"]["name"]: st for st in job["steps"] if st.get("uses") == "actions/download-artifact@v4"}
        self.assertEqual(dls["control-check-precheck"]["with"]["path"], ".mkt/precheck")
        # The model artifact is control-<name>; it may be missing (fail closed later).
        self.assertEqual(dls["control-control-check"]["with"]["path"], ".mkt/control")
        self.assertEqual(dls["control-control-check"]["continue-on-error"], "true")
        run = [st for st in job["steps"] if "post_check.py" in (st.get("run") or "")][0]
        self.assertEqual(run["id"], "post")
        for part in ("--precheck .mkt/precheck/precheck.json", "--verdict .mkt/control/control-check.json",
                     "--bundle .mkt/precheck/bundle", "--post"):
            self.assertIn(part, run["run"])
        self.assertEqual(job["outputs"]["verdict"], "${{ steps.post.outputs.verdict }}")

    def test_ledger_job_uses_the_app_token_only_to_write(self):
        job = self.wf["jobs"]["ledger"]
        self.assertEqual(job["permissions"], READ_ONLY)
        app = [st for st in job["steps"] if st.get("uses") == APP_TOKEN_ACTION]
        self.assertEqual(len(app), 1)
        self.assertEqual(app[0]["with"], {"client-id": "${{ secrets.MKT_CONTROL_APP_CLIENT_ID }}",
                                          "private-key": "${{ secrets.MKT_CONTROL_APP_PRIVATE_KEY }}"})
        collect = [st for st in job["steps"] if "ledger_check.py collect" in (st.get("run") or "")][0]
        write = [st for st in job["steps"] if "ledger_check.py write" in (st.get("run") or "")][0]
        self.assertEqual(collect["env"]["GH_TOKEN"], "${{ github.token }}")
        self.assertEqual(write["env"]["GH_TOKEN"], "${{ steps.app.outputs.token }}")
        # MKT_BOT_LOGIN has no default (CONTRACTS.md 16.2); tests/bot_login checks the require-var step.
        self.assertEqual(job["env"]["MKT_BOT_LOGIN"], "${{ vars.MKT_BOT_LOGIN }}")
        self.assertNotIn("MKT_CONTROL_APP", read("control-premortem.yml"))
        for job_id, other in self.wf["jobs"].items():
            if job_id not in ("ledger", "report-note", "app-copy"):
                for _p, node in walk(other):
                    self.assertNotIn("MKT_CONTROL_APP", str(node))

    def test_report_jobs(self):
        # CONTRACTS.md section 27.3: the model job holds no App token, the note job no model and no API
        # key, and only the note job's write step carries the App token.
        jobs = self.wf["jobs"]
        report, note = jobs["report"], jobs["report-note"]
        self.assertEqual(report["needs"], "precheck")
        self.assertEqual(report["if"], "needs.precheck.outputs.needs_model == 'true' && "
                                       "needs.precheck.outputs.enabled == 'true' && "
                                       "needs.precheck.outputs.report == 'true'")
        model = [st for st in report["steps"] if st.get("uses") == "./.github/actions/control-model"]
        self.assertEqual(len(model), 1)
        self.assertEqual((model[0]["with"]["name"], model[0]["with"]["prompt"], model[0]["with"]["vars-file"]),
                         ("report", "report-check", ".mkt/control/report-vars.json"))
        self.assertEqual(jobs["precheck"]["outputs"]["report"], "${{ steps.precheck.outputs.report }}")
        self.assertEqual(note["needs"], ["precheck", "report"])
        self.assertEqual(note["if"], "${{ !cancelled() && needs.precheck.outputs.enabled == 'true' && "
                                     "needs.precheck.outputs.report == 'true' }}")
        self.assertEqual(note["permissions"], {"contents": "read"})
        self.assertFalse([st for st in note["steps"] if st.get("uses") == "./.github/actions/control-model"])
        app = [st for st in note["steps"] if st.get("uses") == APP_TOKEN_ACTION]
        self.assertEqual(len(app), 1)
        self.assertEqual(app[0]["if"], "steps.build.outputs.notes == 'true'")
        with_token = [st["name"] for st in note["steps"] if "steps.app.outputs.token" in str(st.get("env"))]
        self.assertEqual(with_token, ["Write the control note on control-state"])
        build = [st for st in note["steps"] if st.get("id") == "build"][0]
        self.assertNotIn("env", build)
        self.assertIn("--precheck .mkt/precheck/precheck.json", build["run"])
        self.assertIn("--bundle .mkt/precheck/report", build["run"])
        downloads = [(st["with"]["name"], st["with"]["path"]) for st in note["steps"]
                     if st.get("uses") == "actions/download-artifact@v4"]
        self.assertEqual(downloads, [("control-check-precheck", ".mkt/precheck"), ("control-report", ".mkt/control")])
        # app-copy does not wait for the note: the note never changes control/check.
        self.assertNotIn("report", str(jobs["app-copy"]["needs"]))
        self.assertNotIn("report", str(jobs["post"]["needs"]))

    def test_app_copy_posts_the_apps_copy_on_every_pull_request(self):
        # Review finding F4 and challenge H1: any workflow's GITHUB_TOKEN can post control/check
        # as github-actions[bot], so the readers (the main ruleset pinned to the App, the overturn
        # history, owner_merge, merge-audit, the T1 gate) trust only the App's copy. It is posted
        # last, on every open event into main and live/**, while the switch is on.
        job = self.wf["jobs"]["app-copy"]
        self.assertEqual(job["name"], "app-copy")
        self.assertEqual(job["needs"], ["precheck", "post"])
        self.assertEqual(job["if"], "${{ !cancelled() && github.event.action != 'closed' && "
                                    "needs.precheck.outputs.enabled == 'true' }}")
        self.assertNotIn("live/", job["if"])
        self.assertEqual(job["permissions"], {"contents": "read"})
        self.assertEqual(self.wf["jobs"]["precheck"]["outputs"]["state"], "${{ steps.precheck.outputs.state }}")
        app = [st for st in job["steps"] if st.get("uses") == APP_TOKEN_ACTION]
        self.assertEqual(len(app), 1)
        # Review finding: the token can post a status and nothing more (the App bypasses control-state).
        self.assertEqual(app[0]["with"], {"client-id": "${{ secrets.MKT_CONTROL_APP_CLIENT_ID }}",
                                          "private-key": "${{ secrets.MKT_CONTROL_APP_PRIVATE_KEY }}",
                                          "permission-statuses": "write"})
        # Review findings: the copy names its pull request, and a re-run of app-copy alone (old
        # precheck outputs) posts error, because precheck's attempt is not this job's.
        self.assertEqual(job["env"]["PR_NUMBER"], "${{ github.event.pull_request.number }}")
        self.assertEqual(job["env"]["PRECHECK_ATTEMPT"], "${{ needs.precheck.outputs.attempt }}")
        self.assertEqual(job["env"]["RUN_ATTEMPT"], "${{ github.run_attempt }}")
        self.assertEqual(self.wf["jobs"]["precheck"]["outputs"]["attempt"], "${{ github.run_attempt }}")
        post = [st for st in job["steps"] if "run" in st]
        self.assertEqual([st["run"] for st in post], ["python3 scripts/control/check_copy.py post"])
        self.assertEqual(post[0]["env"], {"GH_TOKEN": "${{ steps.app.outputs.token }}"})
        # The result comes from this run's own jobs, never from a status read back from GitHub.
        self.assertEqual(job["env"]["PRECHECK_RESULT"], "${{ needs.precheck.result }}")
        self.assertEqual(job["env"]["POST_VERDICT"], "${{ needs.post.outputs.verdict }}")
        self.assertEqual(job["env"]["POST_RESULT"], "${{ needs.post.result }}")
        self.assertEqual(job["env"]["DEFAULT_BRANCH"], "${{ github.event.repository.default_branch }}")
        self.assertEqual(job["env"]["BASE_REF"], "${{ github.event.pull_request.base.ref }}")

    def test_the_overturn_history_knows_the_apps_login(self):
        env = self.wf["jobs"]["precheck"]["env"]
        self.assertEqual(env["MKT_CONTROL_BOT_LOGIN"], "${{ vars.MKT_CONTROL_BOT_LOGIN }}")

    def test_status_context_and_markers(self):
        self.assertEqual(precheck.CONTEXT, "control/check")
        self.assertEqual(post_check.CONTEXT, "control/check")
        self.assertEqual(post_check.MARKER, "<!-- control-check -->")
        self.assertEqual(post_premortem.MARKER, "<!-- control-premortem -->")
        for line in self.text.splitlines():
            if "post-status" in line:
                self.assertIn(" control/check ", line)


class ControlPremortemWorkflowTest(CommonRulesMixin, unittest.TestCase):
    NAME = "control-premortem.yml"
    UPSTREAM = "prepare"
    LIMITS_JOB = "premortem"

    def test_trigger(self):
        self.assertEqual(self.wf["on"]["pull_request_target"]["types"], ["labeled"])
        self.assertIn("github.event.label.name == 'plan'", self.wf["jobs"]["prepare"]["if"])
        self.assertIn("github.event.pull_request.number", self.wf["concurrency"]["group"])

    def test_does_nothing_while_the_switch_is_off(self):
        prepare = self.wf["jobs"]["prepare"]
        self.assertTrue(prepare["if"].startswith("vars.MKT_CONTROL_ENABLED == 'true' && "))
        # GitHub's == ignores case, so the first step decides exactly, before anything else.
        first = prepare["steps"][1]
        self.assertEqual(first["run"], "python3 scripts/control/switch.py require")
        self.assertEqual(first["env"], {"MKT_CONTROL_ENABLED": "${{ vars.MKT_CONTROL_ENABLED }}"})
        self.assertEqual({j: job.get("environment") for j, job in self.wf["jobs"].items()},
                         {"prepare": None, "review": "control", "post": None})

    def test_other_labels_cannot_cancel_the_premortem(self):
        # Regression (security F7): any second label added during the review joined the same
        # group and cancelled the pre-mortem. Only a plan label run shares the group now.
        group = self.wf["concurrency"]["group"]
        self.assertEqual(group, "control-premortem-${{ github.event.pull_request.number }}-"
                                "${{ github.event.label.name == 'plan' && 'plan' || github.run_id }}")
        self.assertEqual(self.wf["concurrency"]["cancel-in-progress"], "true")

    def test_jobs(self):
        jobs = self.wf["jobs"]
        self.assertEqual(list(jobs), ["prepare", "review", "post"])
        self.assertEqual(jobs["prepare"]["permissions"], READ_ONLY)
        self.assertEqual(jobs["post"]["permissions"], {"contents": "read", "pull-requests": "write"})
        self.assertEqual(jobs["review"]["needs"], "prepare")
        self.assertEqual(jobs["post"]["needs"], ["prepare", "review"])
        self.assertIn("!cancelled()", jobs["post"]["if"])
        w = self.model_step_inputs()
        self.assertEqual((w["name"], w["prompt"]), ("premortem", "premortem"))
        runs = "\n".join(st.get("run") or "" for st in jobs["post"]["steps"])
        self.assertIn("post_premortem.py post", runs)
        self.assertIn("--post", runs)
        dls = {st["with"]["name"] for st in jobs["post"]["steps"] if st.get("uses") == "actions/download-artifact@v4"}
        self.assertEqual(dls, {"control-premortem-prepare", "control-premortem"})
        prep = "\n".join(st.get("run") or "" for st in jobs["prepare"]["steps"])
        self.assertIn("refs/pull/${PR_NUMBER}/head", prep)
        self.assertIn("post_premortem.py prepare", prep)


if __name__ == "__main__":
    unittest.main()
