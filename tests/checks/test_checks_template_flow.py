"""The checks against the real template files and scripts.

Copies the template tree into a temporary git repository (in a product,
turned back into the template's seed first), runs scripts/day0.sh on a
claude/intake/ branch and scripts/wake.sh on a claude/plan/ branch, and
runs the three checks on each pull request.
"""

import os
import re
import shutil
import subprocess
import tempfile
import unittest

from tests.checks import gitrepo
from tests.checks.gitrepo import DATE, GOOD_INTAKE, TempRepo
from tests.integration.test_integration_day0_flow import seed_tree

NEEDED = ("scripts/day0.sh", "scripts/day0.py", "scripts/wake.sh", "scripts/wake.py",
          "memory/00-intake.md", "memory/enable-list.yaml")


def tearDownModule():
    TempRepo.cleanup_template()


class TemplateFlowTest(unittest.TestCase):
    def setUp(self):
        for rel in NEEDED:
            if not os.path.isfile(os.path.join(gitrepo.ROOT, rel)):
                self.skipTest("%s is not in the template yet" % rel)
        d = tempfile.mkdtemp(prefix="mkt-flow-")
        shutil.rmtree(d)
        shutil.copytree(gitrepo.ROOT, d, ignore=shutil.ignore_patterns(".git", "__pycache__", ".mkt", "*.pyc"))
        seed_tree(d)
        self.repo = TempRepo(d, init=True)
        self.repo.commit("template")

    def tearDown(self):
        if hasattr(self, "repo"):
            self.repo.close()

    def script(self, *args):
        proc = subprocess.run(list(args), cwd=self.repo.path, env=self.repo.env(),
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(proc.returncode, 0, "%s: %s" % (args, proc.stdout.decode()))

    def fill_intake(self):
        text = self.repo.read("memory/00-intake.md")
        for k, v in GOOD_INTAKE.items():
            if k in gitrepo.OPTIONAL_INTAKE_FIELDS:
                # The form has no line for the two optional fields: the intake skill adds each one below
                # legal_constraints, above the closing --- of the front matter.
                text, n = re.subn(r'(?m)^(legal_constraints: [^\n]*\n(?:payments_tool: [^\n]*\n)?)(?=---\n)',
                                  lambda m: m.group(1) + '%s: "%s"\n' % (k, v), text)
            else:
                text, n = re.subn(r'(?m)^%s: ""$' % re.escape(k), '%s: "%s"' % (k, v), text)
            self.assertEqual(n, 1, k)
        self.repo.write("memory/00-intake.md", text)

    def checks(self, ref, now=DATE):
        out = {}
        for check in ("intake-check", "protected-paths", "enable-list"):
            code, text, _ = self.repo.run_check(check, ref, now=now)
            out[check] = (code, text)
        return out

    def test_day0_then_plan_wake(self):
        intake = "claude/intake/" + DATE
        self.repo.branch(intake)
        self.fill_intake()
        self.script("bash", "scripts/day0.sh", "--date", DATE)
        self.repo.commit("day 0")
        res = self.checks(intake)
        for check, (code, text) in res.items():
            self.assertEqual(code, 0, "%s: %s" % (check, text))
        self.assertIn("pass", res["intake-check"][1])
        self.assertIn("pass", res["enable-list"][1])

        # Merge, then a plan PR wakes one agent from the next phase.
        self.repo.checkout("main")
        self.repo.git("merge", "-q", "--ff-only", intake)
        plan = "claude/plan/2026-11-02"
        self.repo.branch(plan)
        self.script("bash", "scripts/wake.sh", "wake", "attribution_specialist")
        second = gitrepo.phase("Free online tool", 1)["name"]
        text = self.repo.read("memory/enable-list.yaml")
        text, n = re.subn(r"(?m)^phase: .*$", "phase: %s" % second, text)
        self.assertEqual(n, 1)
        self.repo.write("memory/enable-list.yaml", text)
        self.repo.commit("plan")
        res = self.checks(plan, now="2026-11-02")
        self.assertEqual(res["intake-check"][0], 0)
        self.assertIn("not applicable", res["intake-check"][1])
        self.assertEqual(res["protected-paths"][0], 0, res["protected-paths"][1])
        self.assertEqual(res["enable-list"][0], 0, res["enable-list"][1])

        # A channel agent before the canvas gate fails.
        self.script("bash", "scripts/wake.sh", "wake", "head_organic")
        self.repo.commit("wake a channel head")
        code, text, _ = self.repo.run_check("enable-list", plan, now="2026-11-02")
        self.assertEqual(code, 1, text)
        self.assertIn("FAIL wake-channel .claude/agents/head_organic.md", text)


if __name__ == "__main__":
    unittest.main()
