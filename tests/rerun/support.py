"""Shared fixtures for the /rerun tests: a template copy with a local bare origin, an awake
owner, one brief on origin/main, and helpers to plant the earlier result of that brief.

Scripts always run from the copy, never from the real repository.
"""

import os
import re
import shutil
import sys
import tempfile
import unittest

from tests.skills import helpers
from tests.skills.helpers import brief_text, make_repo, run_script

ROOT = helpers.ROOT
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from lib import cards  # noqa: E402
SLUG = "acme/mkt"
R = "repos/" + SLUG
BID = "B-2026w43-01"
OWNER = "head_pmm"
DAY = "2026-10-27"
ORIGINAL = "claude/make/2026-10-20/" + BID
SHA = "a1b2c3d" + "0" * 33
# Text planted in the earlier draft and card. Nothing the rerun prints, writes or sends may hold it.
PLANTED = "PLANTED-EARLIER-ATTEMPT-TEXT"

CARD_FM = ("---\nbrief_id: {bid}\nagent: {agent}\ntier: T2\nconfidence: 0.4\ninstruction_found: no\n"
           "first_run: yes\nsources: {sources}\npii_scan: clean\nstatus: {status}\naction_hash: none\n---\n")


def card_text(bid=BID, agent=OWNER, status="failed", sources="none", body=None):
    text = CARD_FM.format(bid=bid, agent=agent, status=status, sources=sources)
    if body is None:
        body = "".join("## %s\n\n%s\n\n" % (s, PLANTED if s == "what_shipped" else "none")
                       for s in cards.CARD_SECTIONS)
    return text + "\n" + body



def rerun_brief(bid=BID, owner=OWNER, tier="T2", memory_inputs="Product facts, claims sheet.", **kw):
    text = brief_text(bid, owner=owner, tier=tier, **kw)
    return text.replace("## memory_inputs\n\nnone\n", "## memory_inputs\n\n%s\n" % memory_inputs, 1)


def fill(path, **fm):
    """Fill every empty section with 'none' and override front matter values (as a subagent would)."""
    with open(path) as f:
        text = f.read()
    for k, v in fm.items():
        text = re.sub(r"(?m)^%s: .*$" % k, "%s: %s" % (k, v), text, count=1)
    text = re.sub(r"(?m)^(## [a-z_]+)\n(?=\n## |\n?$)", r"\1\n\nnone\n", text)
    text = re.sub(r"(?m)^(## [a-z_]+)\n$", r"\1\n\nnone\n", text)
    with open(path, "w") as f:
        f.write(text)


def pr(number, ref, state="closed", merged=False, sha=SHA):
    return {"number": number, "state": state, "merged_at": "2026-10-21T09:00:00Z" if merged else None,
            "created_at": "2026-10-20T06:30:00Z", "title": "%s Canvas v1" % BID, "labels": [{"name": "T2"}],
            "head": {"ref": ref, "sha": sha}}


def statuses_route(sha=SHA, state="failure", login="github-actions[bot]"):
    return {"method": "GET", "path": "%s/commits/%s/statuses" % (R, sha),
            "body": [{"context": "control/check", "state": state, "creator": {"login": login}}]}


class RerunRepoCase(unittest.TestCase):
    """A template copy with origin, head_pmm awake, and briefs/B-2026w43-01.md on origin/main."""

    brief = None

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_repo(self.tmp.name, origin=True)
        shutil.copy(os.path.join(ROOT, "guardrails.yaml"), os.path.join(self.root, "guardrails.yaml"))
        helpers.git(self.root, "mv", "agents-dormant/%s.md" % OWNER, ".claude/agents/%s.md" % OWNER)
        helpers.write(self.root, "briefs/%s.md" % BID, self.brief if self.brief is not None else rerun_brief())
        self.commit_push("brief")

    def tearDown(self):
        self.tmp.cleanup()

    def path(self, rel):
        return os.path.join(self.root, rel)

    def git(self, *args):
        return helpers.git(self.root, *args)

    def commit_push(self, msg="change"):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", msg)
        self.git("push", "-q", "origin", "main")

    def push_branch(self, branch, files, start="main"):
        """Push a branch holding files, then come back to main and drop the local branch."""
        self.git("switch", "-q", "-c", branch, start)
        for rel, text in files.items():
            helpers.write(self.root, rel, text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", branch)
        self.git("push", "-q", "origin", branch)
        self.git("switch", "-q", "main")
        self.git("branch", "-q", "-D", branch)

    def plant_original(self, status="failed", branch=ORIGINAL, extra=None):
        files = {"drafts/canvas-v1.md": "# Canvas v1\n\n%s\n" % PLANTED,
                 "cards/%s.md" % BID: card_text(status=status, sources="drafts/canvas-v1.md")}
        files.update(extra or {})
        self.push_branch(branch, files)

    def script(self, gh, name, *args):
        return run_script(self.root, name, *args, env=gh.env(**helpers.GIT_ENV))

    def rerun(self, gh, *args):
        return self.script(gh, "card.sh", "rerun", BID, DAY, *args)


def lines(stdout, prefix):
    return [line[len(prefix):] for line in stdout.splitlines() if line.startswith(prefix)]
