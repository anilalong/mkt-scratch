"""Helpers for the control-check and control-premortem tests: temporary pull requests in a git
repository (tests/checks/gitrepo.py) and runners for the scripts as subprocesses."""

import json
import os
import shutil
import subprocess
import sys
import tempfile

from tests.checks.gitrepo import DATE, TempRepo, brief_text, card_text  # noqa: F401

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CONTROL = os.path.join(ROOT, "scripts", "control")
if os.path.join(ROOT, "scripts") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "scripts"))

BRIEF = "B-2026w43-01"
MAKE = "claude/make/%s/%s" % (DATE, BRIEF)
SHA = "0123456789abcdef0123456789abcdef01234567"
REPO = "acme/mkt"

# Env names the scripts read; cleared so the developer's shell cannot leak into a test.
_CLEAR = ("GITHUB_ACTIONS", "GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY", "GITHUB_REPOSITORY", "HEAD_REPO",
          "MKT_OWNER_LOGIN", "MKT_BOT_LOGIN", "RUN_URL", "EVENT_ACTION", "PR_NUMBER", "PR_MERGED", "MODE",
          "BASE_SHA", "HEAD_SHA", "HEAD_REF", "BASE_REF", "PR_LABELS", "NOW_DATE", "GH_BIN", "GH_TOKEN",
          "GITHUB_TOKEN", "MKT_COMMENT_AUTHOR", "CLAUDE_PROJECT_DIR", "EVENT_LABEL", "MKT_REPO_SLUG",
          "MKT_CONTROL_ENABLED")

SHEET = """# 05 Approved Claims Sheet

Owner: claims_fact_checker.

## Claims

| claim id | claim text | evidence link | verified by | approved by PR | date | expiry | consent record |
| --- | --- | --- | --- | --- | --- | --- | --- |
| C-1 | Exports a finished file in one click | memory/01-product-facts.md | claims_fact_checker | #4 | 2026-10-01 | 2027-10-01 | n/a |
| C-2 | Used by 400 teams | ledger | claims_fact_checker | #5 | 2026-01-01 | 2026-06-01 | n/a |
| C-3 | Free tier forever | pricing page | claims_fact_checker | #6 | 2026-10-01 | none | n/a |
| C-4 | Faster than a spreadsheet | test | claims_fact_checker | #7 | 2026-10-01 |  | n/a |

## Expired and withdrawn

| claim id | date | reason |
| --- | --- | --- |
| C-3 | 2026-10-10 | pricing changed |
"""


def clean_env(base=None):
    env = dict(base if base is not None else os.environ)
    for k in _CLEAR:
        env.pop(k, None)
    return env


class PullRequest(object):
    """A claude/ branch in a temporary repository, and precheck runs against it."""

    def __init__(self, branch=MAKE):
        self.repo = TempRepo.from_template()
        self.branch = branch
        self.tmp = tempfile.mkdtemp(prefix="mkt-cc-")
        self.claims = os.path.join(self.tmp, "05-approved-claims.md")
        with open(self.claims, "w", encoding="utf-8") as f:
            f.write(SHEET)

    def close(self):
        self.repo.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def on_main(self, files):
        for p, t in files.items():
            self.repo.write(p, t)
        self.repo.commit("main change")

    def open(self, files, branch=None):
        self.branch = branch or self.branch
        self.repo.branch(self.branch)
        for p, t in files.items():
            self.repo.write(p, t)
        self.repo.commit("pull request")

    def precheck(self, labels=("T2",), action="synchronize", extra_env=None, args=(), claims=True):
        out_dir = os.path.join(self.tmp, "out")
        shutil.rmtree(out_dir, ignore_errors=True)
        outputs = os.path.join(self.tmp, "github_output")
        if os.path.exists(outputs):
            os.remove(outputs)
        env = clean_env(self.repo.env())
        env.update({
            "BASE_SHA": self.repo.sha("main"),
            "HEAD_SHA": self.repo.sha("HEAD"),
            "HEAD_REF": self.branch,
            "BASE_REF": "main",
            "PR_LABELS": json.dumps(list(labels)),
            "PR_NUMBER": "12",
            "EVENT_ACTION": action,
            "NOW_DATE": DATE,
            "GITHUB_OUTPUT": outputs,
            # The head lives in this repository unless a test says otherwise (the fork rule).
            "HEAD_REPO": REPO,
            "GITHUB_REPOSITORY": REPO,
            # The control plane is on unless a test switches it off.
            "MKT_CONTROL_ENABLED": "true",
        })
        env.update(extra_env or {})
        for k in [k for k, v in env.items() if v is None]:   # None removes a name
            del env[k]
        cmd = [sys.executable, os.path.join(CONTROL, "precheck.py"), "--repo", self.repo.path,
               "--out-dir", out_dir]
        if claims:
            cmd += ["--claims", self.claims]
        else:
            cmd += ["--claims", os.path.join(self.tmp, "missing.md")]
        proc = subprocess.run(cmd + list(args), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        result = None
        p = os.path.join(out_dir, "precheck.json")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                result = json.load(f)
        outs = {}
        if os.path.exists(outputs):
            with open(outputs, encoding="utf-8") as f:
                for line in f:
                    if "=" in line:
                        k, v = line.rstrip("\n").split("=", 1)
                        outs[k] = v
        return proc.returncode, proc.stdout.decode("utf-8", "replace"), result, outs, out_dir


def good_card(**over):
    return card_text(BRIEF, "positioning_messaging_specialist", **over)


def good_brief(budget=None, tier="T2"):
    text = brief_text(BRIEF).replace("hitl_tier: T2", "hitl_tier: %s" % tier)
    if budget is not None:
        text = text.replace("## budget_cap\n\nnone", "## budget_cap\n\n%s" % budget)
    return text


def rules(result, severity=None):
    return [f["rule"] for f in result["findings"] if severity is None or f["severity"] == severity]
