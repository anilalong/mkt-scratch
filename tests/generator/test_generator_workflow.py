""".github/workflows/agents-drift.yml: the structure of the three no-model required checks
(tests/checks/test_checks_workflows.py) plus the rules tests/integration/test_integration_workflows.py
applies to every workflow, and the two additions this check needs: the switch variable and
GITHUB_TOKEN with contents read for control/trust.yaml."""

import os
import re
import subprocess
import unittest

from tests.checks.test_checks_workflows import TYPES, load, walk
from tests.integration.test_integration_workflows import contract_names, script_calls

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORKFLOW = os.path.join(ROOT, ".github", "workflows", "agents-drift.yml")
CHECK = "agents-drift"
READ = {"contents": "read", "pull-requests": "read"}


def text():
    with open(WORKFLOW, encoding="utf-8") as f:
        return f.read()


class AgentsDriftWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wf = load(text())
        cls.job = cls.wf["jobs"][CHECK]
        cls.steps = cls.job["steps"]

    def test_trigger_and_permissions(self):
        self.assertEqual(self.wf["name"], CHECK)
        self.assertEqual(sorted(self.wf["on"].keys()), ["pull_request"])
        pr = self.wf["on"]["pull_request"]
        self.assertEqual(pr["types"], TYPES)
        self.assertEqual(pr["branches"], ["main"])
        for f in ("paths", "paths-ignore", "branches-ignore"):
            self.assertNotIn(f, pr)
        self.assertEqual(self.wf["permissions"], READ)
        self.assertEqual(self.job["permissions"], READ)
        self.assertNotIn("environment", self.job)

    def test_one_job_never_skipped(self):
        self.assertEqual(list(self.wf["jobs"]), [CHECK])
        self.assertEqual(self.job["name"], CHECK)
        self.assertTrue(self.job["runs-on"].startswith("ubuntu-"))
        self.assertTrue(str(self.job["timeout-minutes"]).isdigit())
        self.assertLessEqual(int(self.job["timeout-minutes"]), 60)
        for path, _node in walk(self.wf):
            self.assertNotIn("if", path, "a required check must never be skipped")
        self.assertNotIn("continue-on-error", self.job)

    def test_base_guard_checkout_and_head_fetch(self):
        guard = self.steps[0]
        self.assertEqual(guard["env"]["BASE_REF"], "${{ github.event.pull_request.base.ref }}")
        self.assertEqual(guard["env"]["DEFAULT_BRANCH"], "${{ github.event.repository.default_branch }}")
        self.assertIn("exit 1", guard["run"])
        uses = [s.get("uses") for s in self.steps if s.get("uses")]
        self.assertEqual(uses, ["actions/checkout@v4", "actions/setup-python@v5"])
        checkout = [s for s in self.steps if s.get("uses") == "actions/checkout@v4"][0]
        self.assertEqual(checkout["with"]["ref"], "${{ github.event.pull_request.base.sha }}")
        self.assertEqual(checkout["with"]["fetch-depth"], "0")
        self.assertTrue(any("refs/pull/${PR_NUMBER}/head" in (s.get("run") or "") for s in self.steps))
        py = [s for s in self.steps if s.get("uses") == "actions/setup-python@v5"][0]
        self.assertEqual(py["with"]["python-version"], "3.12")
        for st in self.steps:
            self.assertNotIn("HEAD_SHA\"", st.get("run") or "")
            self.assertNotIn("git checkout", st.get("run") or "")

    def test_run_step(self):
        runs = [s for s in self.steps if "python3 scripts/checks/%s.py" % CHECK in (s.get("run") or "")]
        self.assertEqual(len(runs), 1)
        env = runs[0]["env"]
        self.assertEqual(env, {
            "BASE_SHA": "${{ github.event.pull_request.base.sha }}",
            "HEAD_SHA": "${{ github.event.pull_request.head.sha }}",
            "HEAD_REF": "${{ github.head_ref }}",
            "PR_LABELS": "${{ toJSON(github.event.pull_request.labels.*.name) }}",
            "MKT_CONTROL_ENABLED": "${{ vars.MKT_CONTROL_ENABLED }}",
            "GH_TOKEN": "${{ github.token }}",
        })
        self.assertIn("scripts/checks/agents-drift.py", runs[0]["run"])
        self.assertIn("exit 1", runs[0]["run"], "a base without the check script fails")

    def test_no_expression_in_run_blocks_and_untrusted_fields_only_in_env(self):
        for st in self.steps:
            self.assertNotIn("${{", st.get("run") or "")
            if st.get("run"):
                self.assertNotRegex(st["run"], r"github\.event\.|github\.head_ref|inputs\.")
        for path, node in walk(self.wf):
            if isinstance(node, str) and "${{" in node:
                for field in ("github.head_ref", "github.event.pull_request.labels", "github.event.pull_request.title",
                              "github.event.pull_request.body", "github.event.pull_request.head.ref"):
                    if field in node:
                        self.assertIn("env", [str(p) for p in path])

    def test_no_secret_and_known_variables(self):
        self.assertNotRegex(text(), r"secrets\.")
        names = contract_names()
        for kind, var, rest in re.findall(r"\$\{\{\s*(secrets|vars)\.([A-Za-z0-9_]+)\s*([^}]*)\}\}", text()):
            self.assertEqual((kind, var), ("vars", "MKT_CONTROL_ENABLED"))
            self.assertIn(var, names)
            self.assertIsNone(names[var][1])
            self.assertNotIn("||", rest, "the switch has no default")

    def test_run_blocks_are_valid_bash_and_scripts_exist(self):
        calls = []
        for st in self.steps:
            script = st.get("run")
            if not script:
                continue
            for sh in ["bash"] + (["/bin/bash"] if os.path.exists("/bin/bash") else []):
                p = subprocess.run([sh, "-n"], input=script.encode(), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                self.assertEqual(p.returncode, 0, p.stderr.decode())
            calls += script_calls(script)
        self.assertIn("scripts/checks/agents-drift.py", [c for c, _a in calls])
        for script, _args in calls:
            path = os.path.join(ROOT, script)
            self.assertTrue(os.path.isfile(path), script)
        self.assertTrue(os.access(os.path.join(ROOT, "scripts", "checks", CHECK + ".py"), os.X_OK))

    def test_header_comment_names_the_rules(self):
        head = text().split("\nname:", 1)[0]
        self.assertIn("Required status check `agents-drift`, no model.", head)
        self.assertIn("scripts/gen_agents.py", head)
        self.assertIn("MKT_CONTROL_ENABLED", head)


class MergedContracts(unittest.TestCase):
    """docs/CONTRACTS.md section 19 and COMPAT.md name what the code does."""

    def read(self, name):
        with open(os.path.join(ROOT, name), encoding="utf-8") as f:
            return f.read()

    def test_contract_text_matches_the_code(self):
        import importlib.util
        from tests.generator.support import gen_agents
        loader = importlib.util.spec_from_file_location(
            "agents_drift", os.path.join(ROOT, "scripts", "checks", "agents-drift.py"))
        drift = importlib.util.module_from_spec(loader)
        loader.loader.exec_module(drift)
        contract = self.read(os.path.join("docs", "CONTRACTS.md"))
        self.assertIn("## 19. Agent generator and tool scopes", contract)
        for path in drift.GENERATOR_CODE + drift.INPUT_FILES:
            self.assertIn("`%s`" % path, contract)
        for value in ("not granted (release 1)", "lower-only", "freeze-only", "stop-all-only", "`trust_lanes`",
                      "`at_level`", "`allowed`", "agents-drift.yml", "`agents-drift` (Phase 3"):
            self.assertIn(value, contract)
        self.assertEqual(gen_agents.NOT_GRANTED, "not granted (release 1)")
        compat = self.read("COMPAT.md")
        for needle in ("**Generator inputs**", "**WL internal below L2**", "**A promotion does not turn pull requests red**"):
            self.assertIn(needle, compat)


if __name__ == "__main__":
    unittest.main()
