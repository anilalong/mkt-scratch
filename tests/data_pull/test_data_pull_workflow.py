""".github/workflows/data-pull-google.yml against docs/CONTRACTS.md section 21: two jobs, no job with both
tokens, the Google token only by OIDC in data-google, the App token only in commit, off by default, values only
through env, every action pinned to the eng pack's SHA."""

import os
import re
import unittest

from tests.checks.test_checks_workflows import load, walk
from tests.data_pull import support as s
from tests.integration.test_integration_workflows import started_jobs

WF = os.path.join(s.ROOT, ".github", "workflows", "data-pull-google.yml")
PINS_DOC = os.path.join(s.ROOT, "packs", "eng", "WORKFLOWS.md")
USES_LINE = re.compile(r"^\s*(?:-\s+)?uses:\s*(\S+)(?:\s+#\s*(.*))?$")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def steps(job):
    return job.get("steps") or []


class WorkflowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = read(WF)
        cls.wf = load(cls.text)
        cls.jobs = cls.wf["jobs"]

    def test_triggers_and_jobs(self):
        self.assertEqual(self.wf["name"], "data-pull-google")
        self.assertEqual(sorted(self.wf["on"]), ["schedule", "workflow_dispatch"])
        self.assertEqual(self.wf["on"]["schedule"], [{"cron": "41 2 * * *"}])
        self.assertIn("`schedule: 41 2 * * *`", read(os.path.join(s.ROOT, "docs", "CONTRACTS.md")))
        self.assertIsNone(self.wf["on"]["workflow_dispatch"], "no inputs")
        self.assertEqual(self.wf["permissions"], {"contents": "read"})
        self.assertEqual(self.wf["concurrency"], {"group": "data-pull-google", "cancel-in-progress": "false"})
        self.assertEqual(list(self.jobs), ["fetch", "commit"])
        self.assertEqual(self.jobs["commit"]["needs"], "fetch")

    def test_off_by_default(self):
        self.assertEqual(self.jobs["fetch"]["if"], "vars.MKT_DATA_GOOGLE_ENABLED == 'true'")
        for variables in ({}, {"MKT_DATA_GOOGLE_ENABLED": ""}, {"MKT_DATA_GOOGLE_ENABLED": "false"},
                          {"MKT_DATA_GOOGLE_ENABLED": "yes"}, {"MKT_CONTROL_ENABLED": "true"}):
            for event in ("schedule", "workflow_dispatch"):
                with self.subTest(variables=variables, event=event):
                    self.assertEqual(started_jobs(self.wf, variables, event), [])
        self.assertEqual(started_jobs(self.wf, {"MKT_DATA_GOOGLE_ENABLED": "true"}, "schedule"), ["commit", "fetch"])
        # TRUE passes GitHub's case-blind ==, so the first run step decides exactly (and needs main).
        first = [st for st in steps(self.jobs["fetch"]) if "run" in st][0]
        self.assertEqual(first["run"], "python3 scripts/control/data_pull_google.py require")
        self.assertEqual(first["env"], {"MKT_DATA_GOOGLE_ENABLED": "${{ vars.MKT_DATA_GOOGLE_ENABLED }}",
                                        "RUN_REF": "${{ github.ref }}"})

    def test_fetch_holds_the_oidc_right_and_no_secret(self):
        job = self.jobs["fetch"]
        self.assertEqual(job["environment"], "data-google")
        self.assertEqual(job["permissions"], {"contents": "read", "id-token": "write"})
        text = repr(job)
        self.assertNotIn("secrets.", text)
        self.assertNotIn("create-github-app-token", text)
        self.assertNotIn("GH_TOKEN", text)
        read_step = [st for st in steps(job) if st.get("name") == "Read Search Console"][0]
        self.assertEqual(read_step["run"], "python3 scripts/control/data_pull_google.py fetch --out .mkt/data-pull/gsc")
        # The names the Owner Desk catalog sets (plans/mcp-reads-plan.md B1 "Names match": vars.<NAME> in the file).
        self.assertEqual(read_step["env"], {"GOOGLE_WIF_PROVIDER": "${{ vars.GOOGLE_WIF_PROVIDER }}",
                                            "GOOGLE_SERVICE_ACCOUNT": "${{ vars.GOOGLE_SERVICE_ACCOUNT }}",
                                            "GSC_SITE_URL": "${{ vars.GSC_SITE_URL }}"})
        for name in ("GOOGLE_WIF_PROVIDER", "GOOGLE_SERVICE_ACCOUNT", "GSC_SITE_URL"):
            self.assertIn("vars.%s" % name, self.text)
        upload = [st for st in steps(job) if str(st.get("uses", "")).startswith("actions/upload-artifact@")][0]
        self.assertEqual(upload["with"], {"name": "data-pull-gsc", "path": ".mkt/data-pull/gsc",
                                          "include-hidden-files": "true", "if-no-files-found": "error",
                                          "retention-days": "1"})

    def test_commit_holds_the_app_token_and_no_google_right(self):
        job = self.jobs["commit"]
        self.assertEqual(job["environment"], "control")
        self.assertEqual(job["permissions"], {"contents": "read"})
        text = repr(job)
        for needle in ("id-token", "GOOGLE_", "GSC_", "data-google"):
            self.assertNotIn(needle, text)
        names = [st.get("name") for st in steps(job)]
        self.assertEqual(names, ["Check out main", "Download the snapshot", "Check the snapshot",
                                 "Mint the mkt-control token", "Commit to the data branch"])
        check, token, commit = steps(job)[2:]
        self.assertEqual(check["run"], "python3 scripts/control/data_pull_google.py check --dir .mkt/data-pull/gsc")
        self.assertNotIn("env", check, "the check runs before any token exists")
        self.assertEqual(token["id"], "app")
        self.assertEqual(token["with"], {"client-id": "${{ secrets.MKT_CONTROL_APP_CLIENT_ID }}",
                                         "private-key": "${{ secrets.MKT_CONTROL_APP_PRIVATE_KEY }}",
                                         "permission-contents": "write"})
        self.assertEqual(commit["env"], {"GH_TOKEN": "${{ steps.app.outputs.token }}"})
        self.assertEqual(commit["run"], "python3 scripts/control/data_pull_google.py commit --dir .mkt/data-pull/gsc")
        download = steps(job)[1]
        self.assertEqual(download["with"], {"name": "data-pull-gsc", "path": ".mkt/data-pull/gsc"})

    def test_both_check_out_main_without_credentials(self):
        for job_id, job in self.jobs.items():
            co = [st for st in steps(job) if str(st.get("uses", "")).startswith("actions/checkout@")]
            with self.subTest(job=job_id):
                self.assertEqual(len(co), 1)
                self.assertEqual(co[0]["with"], {"ref": "main", "persist-credentials": "false"})
                self.assertEqual(steps(job)[0], co[0], "the checkout comes first")

    def test_no_expression_in_a_run_line(self):
        for job_id, job in self.jobs.items():
            for st in steps(job):
                if "run" in st:
                    with self.subTest(job=job_id, step=st.get("name")):
                        self.assertNotIn("${{", st["run"])
        for path, node in walk(self.wf):
            if isinstance(node, str) and "${{" in node:
                where = [str(p) for p in path]
                self.assertTrue("env" in where or "with" in where or where[-1] == "if", where)

    def test_every_action_is_pinned_to_the_eng_pack_sha(self):
        table = re.findall(r"^\| `(actions/[a-z-]+)` \| (v\d+\.\d+\.\d+) \| `([0-9a-f]{40})` \|$", read(PINS_DOC), re.M)
        pins = dict((a, sha) for a, _v, sha in table)
        versions = dict((a, v) for a, v, _sha in table)
        self.assertGreaterEqual(len(pins), 4)
        seen = 0
        for line in self.text.splitlines():
            m = USES_LINE.match(line)
            if not m:
                continue
            seen += 1
            action, _, sha = m.group(1).partition("@")
            with self.subTest(uses=m.group(1)):
                self.assertRegex(sha, r"^[0-9a-f]{40}$")
                self.assertEqual(pins.get(action), sha, "the pin of packs/eng/WORKFLOWS.md")
                self.assertEqual(m.group(2), versions.get(action), "the version comment of the pin")
        self.assertEqual(seen, 5)

    def test_only_this_workflow_names_data_google_or_asks_for_an_oidc_token(self):
        wf_dir = os.path.dirname(WF)
        for name in sorted(os.listdir(wf_dir)):
            text = read(os.path.join(wf_dir, name))
            with self.subTest(workflow=name):
                if name == "data-pull-google.yml":
                    self.assertEqual(len(re.findall(r"(?m)^\s+environment: data-google$", text)), 1)
                    self.assertEqual(len(re.findall(r"(?m)^\s+id-token: write$", text)), 1)
                else:
                    self.assertNotIn("data-google", text)
                    self.assertNotIn("id-token", text)
                    self.assertNotIn("GOOGLE_", text)

    def test_the_scripts_and_subcommands_exist(self):
        script = os.path.join(s.ROOT, "scripts", "control", "data_pull_google.py")
        self.assertTrue(os.access(script, os.X_OK))
        source = read(script)
        for sub in ("require", "fetch", "check", "commit", "cloud-shell"):
            self.assertIn('"%s"' % sub, source)


if __name__ == "__main__":
    unittest.main()
