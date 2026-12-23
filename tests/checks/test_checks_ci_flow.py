"""The workflow's own steps, replayed locally against a bare 'origin'.

The checks run from a checkout of the base commit and read the pull request
head from git objects, so a pull request that edits the check script cannot
change the verdict. The base must be main: a pull request into another branch
(whose tip a doer could craft) fails at the first step, and a base without the
check script fails instead of running the pull request's copy.
"""

import os
import shutil
import subprocess
import tempfile
import unittest

from tests.checks import gitrepo
from tests.checks.test_checks_workflows import load, read
from tests.checks.gitrepo import TempRepo

BRANCH = "claude/make/2026-10-20/B-2026w43-01"


def tearDownModule():
    TempRepo.cleanup_template()


class CiFlowTest(unittest.TestCase):
    def setUp(self):
        self.repo = TempRepo.from_template()
        self.tmp = tempfile.mkdtemp(prefix="mkt-ci-")
        # The base commit carries the real check code and spec.
        for rel in ("scripts/lib", "scripts/checks"):
            dst = os.path.join(self.repo.path, rel)
            if os.path.isdir(dst):
                shutil.rmtree(dst)
            shutil.copytree(os.path.join(gitrepo.ROOT, rel), dst,
                            ignore=shutil.ignore_patterns("__pycache__"))
        os.makedirs(os.path.join(self.repo.path, "design"), exist_ok=True)
        shutil.copyfile(os.path.join(gitrepo.ROOT, "design", "spec.json"),
                        os.path.join(self.repo.path, "design", "spec.json"))
        self.base = self.repo.commit("template with checks")

    def tearDown(self):
        self.repo.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def sh(self, args, cwd, env=None, check=True):
        e = self.repo.env()
        e.update(env or {})
        proc = subprocess.run(args, cwd=cwd, env=e, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if check and proc.returncode != 0:
            raise AssertionError("%s failed: %s" % (args, proc.stdout.decode()))
        return proc

    def replay(self, check, head_sha, ref, base_ref="main"):
        origin = os.path.join(self.tmp, "origin.git")
        self.sh(["git", "clone", "-q", "--bare", self.repo.path, origin], cwd=self.tmp)
        self.sh(["git", "update-ref", "refs/pull/1/head", head_sha], cwd=origin)
        work = os.path.join(self.tmp, "work")
        self.sh(["git", "clone", "-q", origin, work], cwd=self.tmp)
        self.sh(["git", "checkout", "-q", "--detach", self.base], cwd=work)
        steps = load(read(check + ".yml"))["jobs"][check]["steps"]
        summary = os.path.join(self.tmp, "summary.md")
        out = ""
        code = None
        for step in steps:
            if not step.get("run"):
                continue
            env = {"PR_NUMBER": "1", "BASE_SHA": self.base, "HEAD_SHA": head_sha, "HEAD_REF": ref,
                   "PR_LABELS": "[]", "GITHUB_STEP_SUMMARY": summary, "NOW_DATE": gitrepo.DATE,
                   "BASE_REF": base_ref, "DEFAULT_BRANCH": "main"}
            proc = self.sh(["bash", "-e", "-c", step["run"]], cwd=work, env=env, check=False)
            out += proc.stdout.decode()
            code = proc.returncode
            if code != 0:
                break
        return code, out

    def test_pr_cannot_rewrite_its_own_check(self):
        self.repo.branch(BRANCH)
        self.repo.write("scripts/checks/protected-paths.py", "import sys\nsys.exit(0)\n")
        self.repo.write("drafts/a.md", "draft\n")
        head = self.repo.commit("subvert the check")
        code, out = self.replay("protected-paths", head, BRANCH)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL owner-only scripts/checks/protected-paths.py", out)

    def test_clean_pr_passes(self):
        self.repo.branch(BRANCH)
        self.repo.write("drafts/a.md", "draft\n")
        head = self.repo.commit()
        for check in ("protected-paths", "intake-check", "enable-list"):
            code, out = self.replay(check, head, BRANCH)
            self.assertEqual(code, 0, check + out)
            shutil.rmtree(self.tmp)
            os.makedirs(self.tmp)

    def test_base_without_check_script_fails_and_never_runs_the_head_copy(self):
        # Regression: the old bootstrap ran the pull request's own copy when the base had none.
        self.repo.git("rm", "-r", "-q", "scripts/checks")
        self.base = self.repo.commit("no checks yet")
        self.repo.branch("owner/add-checks")
        shutil.copytree(os.path.join(gitrepo.ROOT, "scripts", "checks"),
                        os.path.join(self.repo.path, "scripts", "checks"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        self.repo.write("scripts/checks/protected-paths.py", "print('HEAD COPY RAN')\n")
        head = self.repo.commit("add checks")
        code, out = self.replay("protected-paths", head, "owner/add-checks")
        self.assertEqual(code, 1, out)
        self.assertIn("the check cannot run", out)
        self.assertNotIn("HEAD COPY RAN", out)

    def test_pull_request_into_a_crafted_base_fails(self):
        """Regression (review F1/F2, github_git): a PR into a claude/ base whose commit carries a
        checker that always passes must not produce a passing protected-paths run."""
        self.repo.branch("claude/make/2026-10-20/base")
        self.repo.write("scripts/checks/protected-paths.py", "print('protected-paths: pass')\n")
        self.base = self.repo.commit("crafted checker")
        self.repo.branch(BRANCH)
        self.repo.write(".github/workflows/protected-paths.yml", "name: protected-paths\n")
        head = self.repo.commit("edit the workflow")
        code, out = self.replay("protected-paths", head, BRANCH, base_ref="claude/make/2026-10-20/base")
        self.assertEqual(code, 1, out)
        self.assertIn("runs only on pull requests into main", out)
        self.assertNotIn("protected-paths: pass", out)
        # The same head into main fails on its own merits.
        shutil.rmtree(self.tmp)
        os.makedirs(self.tmp)
        self.base = self.repo.sha("main")
        code, out = self.replay("protected-paths", head, BRANCH)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL owner-only .github/workflows/protected-paths.yml", out)


if __name__ == "__main__":
    unittest.main()
