""".github/workflows/data-pull-payments.yml and the written rules of the payments snapshot (docs/CONTRACTS.md
sections 14, 21.1 and 28, runbooks/payments.md, COMPAT.md item 243 and rows D83 to D85; build package 2.3): two
jobs, no job with both the payments key and the App token, the key only as the one secret of data-payments, off by
default, values only through env, every action pinned to the eng pack's SHA."""

import json
import os
import re
import unittest

from tests.checks.test_checks_workflows import load, walk
from tests.data_pull import support as s
from tests.data_pull import test_data_pull_payments as pay
from tests.integration.test_integration_workflows import started_jobs
from control import data_pull_payments as dpp  # noqa: E402
from control import payments  # noqa: E402
from lib import intake, snapshot  # noqa: E402
import read_snapshot  # noqa: E402

WF = os.path.join(s.ROOT, ".github", "workflows", "data-pull-payments.yml")
GOOGLE = os.path.join(s.ROOT, ".github", "workflows", "data-pull-google.yml")
PINS_DOC = os.path.join(s.ROOT, "packs", "eng", "WORKFLOWS.md")
USES_LINE = re.compile(r"^\s*(?:-\s+)?uses:\s*(\S+)(?:\s+#\s*(.*))?$")


def read(path):
    with open(path if os.path.isabs(path) else os.path.join(s.ROOT, path), encoding="utf-8") as f:
        return f.read()


def steps(job):
    return job.get("steps") or []


def section(text, start, end):
    i = text.index(start)
    return text[i:text.index(end, i)]


class WorkflowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = read(WF)
        cls.wf = load(cls.text)
        cls.jobs = cls.wf["jobs"]

    def test_triggers_and_jobs(self):
        self.assertEqual(self.wf["name"], "data-pull-payments")
        self.assertEqual(sorted(self.wf["on"]), ["schedule", "workflow_dispatch"])
        self.assertEqual(self.wf["on"]["schedule"], [{"cron": "53 2 * * *"}])
        self.assertIn("`schedule: 53 2 * * *`", read("docs/CONTRACTS.md"))
        self.assertIsNone(self.wf["on"]["workflow_dispatch"], "no inputs")
        self.assertEqual(self.wf["permissions"], {"contents": "read"})
        self.assertEqual(self.wf["concurrency"], {"group": "data-pull-payments", "cancel-in-progress": "false"})
        self.assertEqual(list(self.jobs), ["fetch", "commit"])
        self.assertEqual(self.jobs["commit"]["needs"], "fetch")

    def test_off_by_default(self):
        self.assertEqual(self.jobs["fetch"]["if"], "vars.MKT_DATA_PAYMENTS_ENABLED == 'true'")
        for variables in ({}, {"MKT_DATA_PAYMENTS_ENABLED": ""}, {"MKT_DATA_PAYMENTS_ENABLED": "false"},
                          {"MKT_DATA_PAYMENTS_ENABLED": "yes"}, {"MKT_CONTROL_ENABLED": "true"},
                          {"MKT_DATA_GOOGLE_ENABLED": "true"}):
            for event in ("schedule", "workflow_dispatch"):
                with self.subTest(variables=variables, event=event):
                    self.assertEqual(started_jobs(self.wf, variables, event), [])
        self.assertEqual(started_jobs(self.wf, {"MKT_DATA_PAYMENTS_ENABLED": "true"}, "schedule"), ["commit", "fetch"])
        # The other snapshot's switch does not start this one, and this one's does not start the other.
        self.assertEqual(started_jobs(load(read(GOOGLE)), {"MKT_DATA_PAYMENTS_ENABLED": "true"}, "schedule"), [])
        first = [st for st in steps(self.jobs["fetch"]) if "run" in st][0]
        self.assertEqual(first["run"], "python3 scripts/control/data_pull_payments.py require")
        self.assertEqual(first["env"], {"MKT_DATA_PAYMENTS_ENABLED": "${{ vars.MKT_DATA_PAYMENTS_ENABLED }}",
                                        "RUN_REF": "${{ github.ref }}"})
        self.assertEqual(dpp.SWITCH, "MKT_DATA_PAYMENTS_ENABLED")

    def test_fetch_holds_the_key_in_one_step_and_no_app_token(self):
        job = self.jobs["fetch"]
        self.assertEqual(job["environment"], "data-payments")
        self.assertEqual(job["environment"], dpp.ENVIRONMENT)
        self.assertEqual(job["permissions"], {"contents": "read"})
        text = repr(job)
        for needle in ("create-github-app-token", "GH_TOKEN", "MKT_CONTROL_APP", "id-token"):
            self.assertNotIn(needle, text)
        self.assertEqual(re.findall(r"secrets\.([A-Z0-9_]+)", text), ["PAYMENTS_API_KEY"])
        with_key = [st.get("name") for st in steps(job) if "secrets." in repr(st)]
        self.assertEqual(with_key, ["Read the payment tool"])
        read_step = [st for st in steps(job) if st.get("name") == "Read the payment tool"][0]
        self.assertEqual(read_step["run"], "python3 scripts/control/data_pull_payments.py fetch --out .mkt/data-pull/pay")
        self.assertEqual(read_step["env"], {"PAYMENTS_TOOL": "${{ vars.PAYMENTS_TOOL }}",
                                            "PAYMENTS_API_KEY": "${{ secrets.PAYMENTS_API_KEY }}"})
        self.assertEqual((dpp.TOOL_VARIABLE, dpp.KEY_SECRET), ("PAYMENTS_TOOL", "PAYMENTS_API_KEY"))
        upload = [st for st in steps(job) if str(st.get("uses", "")).startswith("actions/upload-artifact@")][0]
        self.assertEqual(upload["with"], {"name": "data-pull-pay", "path": ".mkt/data-pull/pay",
                                          "include-hidden-files": "true", "if-no-files-found": "error",
                                          "retention-days": "1"})
        # The upload comes after the read and carries no secret.
        self.assertGreater(steps(job).index(upload), steps(job).index(read_step))

    def test_commit_holds_the_app_token_and_no_payments_key(self):
        job = self.jobs["commit"]
        self.assertEqual(job["environment"], "control")
        self.assertEqual(job["permissions"], {"contents": "read"})
        text = repr(job)
        for needle in ("PAYMENTS_", "data-payments", "id-token"):
            self.assertNotIn(needle, text)
        names = [st.get("name") for st in steps(job)]
        self.assertEqual(names, ["Check out main", "Download the snapshot", "Check the snapshot",
                                 "Mint the mkt-control token", "Commit to the data branch"])
        check, token, commit = steps(job)[2:]
        self.assertEqual(check["run"], "python3 scripts/control/data_pull_payments.py check --dir .mkt/data-pull/pay")
        self.assertNotIn("env", check, "the check runs before any token exists")
        self.assertEqual(token["id"], "app")
        self.assertEqual(token["with"], {"client-id": "${{ secrets.MKT_CONTROL_APP_CLIENT_ID }}",
                                         "private-key": "${{ secrets.MKT_CONTROL_APP_PRIVATE_KEY }}",
                                         "permission-contents": "write"})
        self.assertEqual(commit["env"], {"GH_TOKEN": "${{ steps.app.outputs.token }}"})
        self.assertEqual(commit["run"], "python3 scripts/control/data_pull_payments.py commit --dir .mkt/data-pull/pay")
        self.assertEqual(steps(job)[1]["with"], {"name": "data-pull-pay", "path": ".mkt/data-pull/pay"})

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

    def test_every_action_is_pinned_like_the_search_console_workflow(self):
        table = re.findall(r"^\| `(actions/[a-z-]+)` \| (v\d+\.\d+\.\d+) \| `([0-9a-f]{40})` \|$", read(PINS_DOC), re.M)
        pins = dict((a, sha) for a, _v, sha in table)
        versions = dict((a, v) for a, v, _sha in table)
        seen = []
        for line in self.text.splitlines():
            m = USES_LINE.match(line)
            if not m:
                continue
            action, _, sha = m.group(1).partition("@")
            seen.append(m.group(1))
            with self.subTest(uses=m.group(1)):
                self.assertRegex(sha, r"^[0-9a-f]{40}$")
                self.assertEqual(pins.get(action), sha, "the pin of packs/eng/WORKFLOWS.md")
                self.assertEqual(m.group(2), versions.get(action), "the version comment of the pin")
        google = [m.group(1) for m in (USES_LINE.match(l) for l in read(GOOGLE).splitlines()) if m]
        self.assertEqual(seen, google, "the same five pinned actions, in the same order")

    def test_only_this_workflow_names_data_payments_or_the_key(self):
        wf_dir = os.path.dirname(WF)
        for name in sorted(os.listdir(wf_dir)):
            text = read(os.path.join(wf_dir, name))
            with self.subTest(workflow=name):
                if name == "data-pull-payments.yml":
                    self.assertEqual(len(re.findall(r"(?m)^\s+environment: data-payments$", text)), 1)
                    self.assertEqual(len(re.findall(r"secrets\.PAYMENTS_API_KEY", text)), 1)
                else:
                    self.assertNotIn("data-payments", text)
                    self.assertNotIn("PAYMENTS_", text)

    def test_the_scripts_and_subcommands_exist(self):
        for name in ("data_pull_payments.py", "data_branch.py"):
            self.assertTrue(os.access(os.path.join(s.ROOT, "scripts", "control", name), os.X_OK), name)
        source = read("scripts/control/data_pull_payments.py")
        for sub in ("require", "fetch", "check", "commit"):
            self.assertIn('"%s"' % sub, source)
        self.assertEqual(dpp.WORKFLOW, ".github/workflows/data-pull-payments.yml")


class ContractsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = read("docs/CONTRACTS.md")
        cls.s28 = section(cls.text, "## 28. Payments snapshot\n", "## 29. ")
        cls.flat = re.sub(r"\s+", " ", cls.s28)

    def test_section_28_is_built_with_a_fake_adapter(self):
        first = self.s28.split("\n\n")[1]
        self.assertTrue(first.startswith("Release R2 (`docs/roadmap.md`"), first)
        self.assertIn("build package 2.3", first)
        self.assertIn("Not built: an adapter for a real payment tool.", first)
        self.assertNotIn("Reserved for release", self.s28)
        for needle in ("`.github/workflows/data-pull-payments.yml`", "`MKT_DATA_PAYMENTS_ENABLED`", "`data-payments`",
                       "`PAYMENTS_API_KEY`", "`PAYMENTS_TOOL`", "`scripts/control/payments/`",
                       "`scripts/control/data_branch.py`", "`data/pay/<YYYY-MM-DD>.json`", "`(other)`",
                       "`permission-contents: write`", "`scripts/read_snapshot.sh pay <YYYY-MM-DD or latest>`",
                       "`data-pull-payments: pay <date>`", "[runbooks/payments.md](../runbooks/payments.md)",
                       "refuses any other key", "never cut to fit", "The body of an error answer is never read",
                       "refuses it on GitHub Actions"):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.s28)

    def test_the_keys_are_the_contract_keys(self):
        obj = json.loads(pay.rendered())
        m = re.search(r"Schema 1, keys in this order: (.*?)\. One text form", self.s28)
        self.assertEqual(re.findall(r"`([a-z_]+)`", m.group(1)), list(obj))
        m = re.search(r"One object per day, plan, country and currency, keys in this order: (.*?)\. Sorted", self.s28)
        self.assertEqual(tuple(re.findall(r"`([a-z_]+)`", m.group(1))), snapshot.PAY_ROW)
        m = re.search(r"one object per day and currency, keys (.*?): the total", self.s28)
        self.assertEqual(tuple(re.findall(r"`([a-z_]+)`", m.group(1))), snapshot.PAY_DAILY)
        m = re.search(r"\| Record \| `\{(.*?)\}`", self.s28)
        self.assertEqual(tuple(re.findall(r'"([a-z_]+)"', m.group(1))), payments.RECORD_KEYS)
        self.assertIn("(`amounts` is `%s`)" % snapshot.PAY_AMOUNTS, self.s28)

    def test_the_numbers_are_the_code_numbers(self):
        self.assertIn("The %d days that end the day before the run date in UTC" % snapshot.PAY_WINDOW_DAYS, self.s28)
        self.assertIn("fewer than %d payments in the window (`snapshot.PAY_MIN_PAYMENTS`" % snapshot.PAY_MIN_PAYMENTS,
                      self.s28)
        self.assertIn("At most %d MB and %s rows" % (snapshot.MAX_BYTES // (1024 * 1024),
                                                      "{:,}".format(snapshot.MAX_ROWS)), self.s28)
        self.assertIn("at most %d KB" % (read_snapshot.MAX_COPY_BYTES // 1024), self.s28)
        self.assertIn("at most 64 characters", self.s28)
        self.assertIsNotNone(snapshot._PAY_PLAN.match("a" * 64))
        self.assertIsNone(snapshot._PAY_PLAN.match("a" * 65))
        self.assertIn("today `%s` alone" % "`, `".join(payments.ADAPTERS), self.s28)

    def test_the_names_table_lists_what_the_workflows_read(self):
        names = section(self.text, "### 21.1 ", "## 22. ")
        listed = set(re.findall(r"`([A-Z][A-Z0-9_]+)`", names))
        read_names = set()
        for wf in (WF, GOOGLE):
            read_names |= set(re.findall(r"\$\{\{\s*(?:vars|secrets)\.([A-Z0-9_]+)", read(wf)))
        self.assertEqual(read_names, listed)
        for name in ("MKT_DATA_PAYMENTS_ENABLED", "PAYMENTS_TOOL", "PAYMENTS_API_KEY"):
            self.assertIn("| `%s` |" % name, names)

    def test_the_registry_row(self):
        self.assertIn("| finance_lead | `.github/workflows/data-pull-payments.yml` (payments snapshot, read with "
                      "`scripts/read_snapshot.sh`) | R | Actions environment data-payments: secret PAYMENTS_API_KEY, "
                      "read-only | #<pr> | <date> |", self.s28)

    def test_section_14_names_the_two_fields(self):
        s14 = section(self.text, "## 14. Intake file\n", "## 15. ")
        self.assertIn("holds the 14 intake fields", s14)
        listed = re.findall(r"`([a-z_]+)`", s14.split("in the design's order: ", 1)[1].split(". `product_type` is", 1)[0])
        self.assertEqual(listed, intake.FIELDS)
        self.assertEqual(listed, intake.fields(s.ROOT))
        self.assertEqual(tuple(listed[-2:]), intake.OPTIONAL_FIELDS)
        self.assertIn("are optional (`intake.OPTIONAL_FIELDS`)", s14)
        self.assertIn("a missing one reads as `none` and `no`", s14)

    def test_the_vendor_list(self):
        self.assertEqual(snapshot.VENDORS, ("gsc", "pay"))
        self.assertEqual(sorted(snapshot.LISTS), sorted(snapshot.VENDORS))
        self.assertEqual(sorted(read_snapshot.PART_NOUNS), sorted(snapshot.VENDORS))


class OtherDocsTest(unittest.TestCase):
    def test_the_runbook(self):
        text = read("runbooks/payments.md")
        found = re.findall(r"^(\d+)\. \*\*", text, re.M)
        self.assertEqual(found, [str(n) for n in range(1, 10)])
        for needle in ("`data-payments`", "`MKT_DATA_PAYMENTS_ENABLED`", "`PAYMENTS_API_KEY`", "`PAYMENTS_TOOL`",
                       "Selected branches and tags", "row D83", "row D84", "row D85", "**Pass.**",
                       "`payments_tool`", "`payments_pull`", "holds no adapter for a real payment tool yet",
                       "`scripts/read_snapshot.sh pay latest`", "02:53 UTC", "## Rotate the key", "## To turn it off",
                       "## When the job is red", "section 28", "build package 0.5"):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)
        self.assertIn("](payments.md)", read("runbooks/README.md"))
        self.assertIn("](payments.md)", read("runbooks/secret-rotation.md"))
        self.assertIn("[payments.md](payments.md)", read("runbooks/day0.md"))

    def test_every_refusal_the_runbook_names_is_one_the_job_prints(self):
        text = read("runbooks/payments.md")
        source = read("scripts/control/data_pull_payments.py")
        table = section(text, "## When the job is red\n", "## Rotate the key\n")
        for phrase in ("is not exactly true", "run data-pull-payments from main", "no adapter for the payment tool that",
                       "adapter reads no payment tool", "the snapshot would hold the key"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, table)
                self.assertIn(phrase, source)
        for name in ("set the variable %s", "set the secret %s"):
            self.assertIn(name, source)
        self.assertIn("`set the variable PAYMENTS_TOOL` or `set the secret PAYMENTS_API_KEY`", table)
        self.assertIn("`more than 100000 rows`", table)
        self.assertIn("more than %d rows", source)

    def test_compat(self):
        text = read("COMPAT.md")
        for needle in ("| D83 | Payments snapshot, the key", "| D84 | Payments snapshot, the first run from `main`",
                       "| D85 | Payments snapshot, the branch rule", "rows D83 to D85 in release R2",
                       "243. **The payments snapshot, with a fake adapter**"):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)
        item = [l for l in text.split("\n") if l.startswith("243. ")][0]
        for needle in ("owner branch `owner/aw-2-3-payments`", "build package 2.3", "Fifteen readings.",
                       "**The adapter interface.**", "**Money is never cut to fit.**",
                       "**The intake fields are optional.**", "**Known gaps.**", "No real adapter."):
            with self.subTest(needle=needle):
                self.assertIn(needle, item)
        self.assertEqual(len(re.findall(r"\(([a-o])\) \*\*", item)), 15)

    def test_claude_md_and_the_script_readme(self):
        self.assertIn("| `data` branch | Daily vendor snapshots (Search Console, payment totals)", read("CLAUDE.md"))
        readme = read("scripts/control/README.md")
        self.assertIn("### data_pull_payments.py: data-pull-payments, jobs fetch and commit", readme)
        self.assertIn("### data_branch.py: the one writer of the branch data", readme)

    def test_the_template_intake_and_the_skill_ask_the_two_questions(self):
        # The template's form keeps its 12 lines: intake-check fails every pull request that changes
        # that file while its values are empty, so the skill adds the two lines on Day 0.
        from tests.repo_state import IN_PRODUCT
        if not IN_PRODUCT:
            template = read("memory/00-intake.md")
            self.assertNotIn("payments_tool", template)
            self.assertNotIn("payments_pull", template)
        skill = read(".claude/skills/intake/SKILL.md")
        self.assertIn("payments_tool and payments_pull have no line in the file. Add each as a new line below the "
                      "`legal_constraints` line and above the closing `---`, payments_tool first", skill)
        self.assertIn("## The 14 questions", skill)
        self.assertIn("| 13 | payments_tool |", skill)
        self.assertIn("| 14 | payments_pull |", skill)
        self.assertIn("Never a key, an account id or a link.", skill)


if __name__ == "__main__":
    unittest.main()
