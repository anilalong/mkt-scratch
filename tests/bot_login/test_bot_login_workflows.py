"""The wiring of MKT_BOT_LOGIN under .github/ and scripts/ (CONTRACTS.md 16.2: required, no
default):

- no file under .github/ gives it a default (`vars.MKT_BOT_LOGIN || ...`), and every reference is
  exactly `${{ vars.MKT_BOT_LOGIN }}`;
- no script under scripts/ keeps the old default login or a DEFAULT_BOT constant;
- every job that passes it to a script runs `switch.py require-var MKT_BOT_LOGIN` before that
  script, with the variable in the step's environment; the exceptions are heartbeat's check job,
  which must keep paging (heartbeat.py records the error and ends the run red itself), and
  merge-audit's audit job, whose script pages that the audit cannot run and ends the run red;
- in control-sweep's scan and trust's apply the step comes right after the switch step, before
  the App token and before any script that reads the variable.
"""

import glob
import os
import re
import unittest

from tests.bot_login import support as s
from tests.checks.test_checks_workflows import load

GITHUB = os.path.join(s.ROOT, ".github")
WORKFLOWS = os.path.join(GITHUB, "workflows")
REF = "${{ vars.MKT_BOT_LOGIN }}"
REQUIRE = "python3 scripts/control/switch.py require-var MKT_BOT_LOGIN"
APP_TOKEN = "actions/create-github-app-token@v3"
# The old default login as a word of its own (a longer login such as anilalong-mkt-bot is fine).
OLD_DEFAULT = re.compile(r"(?<![A-Za-z0-9-])mkt-bot(?![A-Za-z0-9-])")
# Jobs that read the variable without the require-var step, and why.
EXEMPT = {("heartbeat.yml", "check"): "the heartbeat keeps paging; heartbeat.py records the error and exits red",
          ("merge-audit.yml", "audit"): "merge_audit.py pages that the audit cannot run and exits red"}


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def github_files():
    out = []
    for path in sorted(glob.glob(os.path.join(GITHUB, "**", "*"), recursive=True)):
        if os.path.isfile(path):
            out.append(path)
    return out


def workflow(name):
    return load(read(os.path.join(WORKFLOWS, name)))


def steps(job):
    return job.get("steps") or []


def reads_login(job, step):
    """True when the step runs a script with MKT_BOT_LOGIN in its environment (job or step env)."""
    env = dict(job.get("env") or {})
    env.update(step.get("env") or {})
    return "run" in step and "MKT_BOT_LOGIN" in env and "scripts/" in step["run"]


class NoDefaultTest(unittest.TestCase):
    def test_no_default_anywhere_under_github(self):
        files = github_files()
        self.assertTrue(any(p.endswith("control-sweep.yml") for p in files))
        for path in files:
            text = read(path)
            rel = os.path.relpath(path, s.ROOT)
            with self.subTest(file=rel):
                self.assertEqual(re.findall(r"vars\.MKT_BOT_LOGIN\s*\|\|[^}]*", text), [],
                                 "a default for MKT_BOT_LOGIN")
                for expr in re.findall(r"\$\{\{[^}]*\bMKT_BOT_LOGIN\b[^}]*\}\}", text):
                    self.assertEqual(expr, REF)
                self.assertEqual(OLD_DEFAULT.findall(text), [], "the old default login")

    def test_no_default_in_the_scripts(self):
        paths = [p for p in glob.glob(os.path.join(s.SCRIPTS, "**", "*"), recursive=True)
                 if p.endswith((".py", ".sh")) and "__pycache__" not in p]
        self.assertGreater(len(paths), 20)
        for path in paths:
            text = read(path)
            with self.subTest(file=os.path.relpath(path, s.ROOT)):
                self.assertEqual(OLD_DEFAULT.findall(text), [], "the old default login")
                self.assertEqual(re.findall(r"\bDEFAULT_BOT(?:_LOGIN)?\b", text), [])
                self.assertEqual(re.findall(r"MKT_BOT_LOGIN[\"']\)\s*or\s*[\"'][^\"']*", text), [])


class RequireVarStepTest(unittest.TestCase):
    def test_every_job_that_passes_the_login_requires_it_first(self):
        seen = []
        for path in sorted(glob.glob(os.path.join(WORKFLOWS, "*.yml"))):
            name = os.path.basename(path)
            for job_id, job in workflow(name)["jobs"].items():
                readers = [i for i, st in enumerate(steps(job)) if reads_login(job, st) and st["run"] != REQUIRE]
                if not readers:
                    continue
                seen.append((name, job_id))
                requires = [i for i, st in enumerate(steps(job)) if st.get("run") == REQUIRE]
                with self.subTest(workflow=name, job=job_id):
                    if (name, job_id) in EXEMPT:
                        self.assertEqual(requires, [], EXEMPT[(name, job_id)])
                        continue
                    self.assertEqual(len(requires), 1, "one require-var step")
                    req = steps(job)[requires[0]]
                    env = dict(job.get("env") or {})
                    env.update(req.get("env") or {})
                    self.assertEqual(env.get("MKT_BOT_LOGIN"), REF)
                    self.assertNotIn("if", req, "the step always runs")
                    self.assertNotIn("continue-on-error", req)
                    self.assertLess(requires[0], readers[0], "required before the first script that reads it")
                    mint = [i for i, st in enumerate(steps(job)) if st.get("uses") == APP_TOKEN]
                    if mint:
                        self.assertLess(requires[0], mint[0], "required before the App token")
        # The jobs that read it today: the sweep scan, the promotion job, the control-check ledger,
        # the heartbeat and the merge audit.
        self.assertEqual(sorted(seen), [("control-check.yml", "ledger"), ("control-sweep.yml", "scan"),
                                        ("heartbeat.yml", "check"), ("merge-audit.yml", "audit"),
                                        ("trust.yml", "apply")])

    def test_sweep_and_trust_run_it_right_after_the_switch(self):
        switch = "python3 scripts/control/switch.py require"
        for name, job_id, switch_run in (("control-sweep.yml", "scan", switch + " --owner"),
                                         ("trust.yml", "apply", switch)):
            job = workflow(name)["jobs"][job_id]
            runs = [st.get("run") for st in steps(job)]
            with self.subTest(workflow=name):
                self.assertEqual(runs.index(REQUIRE), runs.index(switch_run) + 1)
                step = steps(job)[runs.index(REQUIRE)]
                self.assertEqual(step["name"], "Require the machine account login")
                self.assertEqual(step["env"], {"MKT_BOT_LOGIN": REF})
                users = [st for st in steps(job) if "MKT_BOT_LOGIN" in (st.get("env") or {}) and st is not step]
                self.assertEqual(len(users), 1)
                self.assertEqual(users[0]["env"]["MKT_BOT_LOGIN"], REF)
                self.assertIn("scripts/control/%s" % ("sweep_scan.py" if job_id == "scan" else "trust_apply.py"),
                              users[0]["run"])


if __name__ == "__main__":
    unittest.main()
