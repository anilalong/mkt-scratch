"""A dry run of the /rerun skill: its own commands, checked by the Bash policy, then run in a
template copy with a local bare origin and a fake gh. The Agent call is simulated by writing
the outputs and filling the card as the owner subagent would.

Checks: the PR is opened by scripts/open_pr.sh from claude/rerun/<date>/<brief_id> into main,
labelled T2, with a body that lists the earlier PR and card; the branch changes only
drafts/rerun/<brief_id>/ and cards/<brief_id>-r1.md; nothing from the earlier draft or card
reaches any output.
"""

import os
import re
import shlex
import subprocess
import sys

from tests.skills import helpers
from tests.skills.fake_gh import FakeGh

from . import support
from .support import BID, DAY, ORIGINAL, OWNER, PLANTED, R, fill, lines, pr, statuses_route

sys.path.insert(0, os.path.join(helpers.ROOT, "scripts"))
from lib import bash_policy, paths  # noqa: E402

SKILL = os.path.join(helpers.ROOT, ".claude", "skills", "rerun", "SKILL.md")
CARD = BID + "-r1"
BRANCH = "claude/rerun/%s/%s" % (DAY, BID)

# The skill's commands in the order a session runs them (step 7, the Agent call, is simulated).
FLOW = [
    "scripts/card.sh today",
    "git fetch origin",
    "scripts/card.sh rerun BRIEF_ID DATE",
    "git switch -c claude/rerun/DATE/BRIEF_ID origin/main",
    "scripts/fetch_control_memory.sh",
    "scripts/card.sh new CARD_ID --agent OWNER --tier TIER",
    "AGENT",
    "scripts/card.sh validate cards/CARD_ID.md",
    "scripts/route.sh --tier-floor TIER --card cards/CARD_ID.md",
    "git status --short",
    "scripts/card.sh rerun BRIEF_ID DATE --write",
    "git add drafts/rerun/BRIEF_ID cards/CARD_ID.md",
    'git commit -m "Rerun BRIEF_ID blind"',
    "git push origin claude/rerun/DATE/BRIEF_ID",
    'scripts/open_pr.sh --branch claude/rerun/DATE/BRIEF_ID --title "Rerun BRIEF_ID blind" '
    "--body-file drafts/rerun/BRIEF_ID/manifest.md --label T2",
    "scripts/card.sh validate --changed",
]


def skill_spans():
    with open(SKILL, encoding="utf-8") as f:
        return set(re.findall(r"`([^`\n]+)`", f.read()))


def fill_in(template, values):
    for word in ("BRIEF_ID", "CARD_ID", "DATE", "OWNER", "TIER"):
        template = re.sub(r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])" % word, values[word], template)
    return template


class RerunFlowTest(support.RerunRepoCase):
    def routes(self):
        return [
            {"method": "GET", "path": R + "/pulls", "body": [pr(12, ORIGINAL)]},
            statuses_route(),
            {"method": "POST", "path": R + "/pulls", "status": 201,
             "body": {"number": 31, "html_url": "https://github.com/acme/mkt/pull/31"}},
            {"method": "POST", "path": R + "/issues/31/labels", "body": [{"name": "T2"}]},
        ]

    def run_cmd(self, gh, cmd):
        ok, rule, reason = bash_policy.check(cmd, support.SLUG, self.root, cwd=self.root)
        self.assertTrue(ok, "%r denied by %s: %s" % (cmd, rule, reason))
        p = subprocess.run(shlex.split(cmd), cwd=self.root, capture_output=True, text=True, timeout=120,
                           env=gh.env(**helpers.GIT_ENV))
        return p

    def subagent(self, values):
        """What the owner subagent does in step 7: outputs under outputs=, the card filled."""
        outputs = values["OUTPUTS"]
        helpers.write(self.root, outputs + "canvas-v1.md", "# Canvas v1, blind rerun\n\nPromise: one line.\n")
        fill(self.path("cards/%s.md" % values["CARD_ID"]), confidence="0.8",
             sources=", ".join(values["INPUTS"]))

    def test_the_skill_runs_end_to_end_with_a_fake_gh(self):
        self.plant_original()
        spans = skill_spans()
        for template in FLOW:
            if template != "AGENT":
                self.assertIn(template, spans, "the skill does not give %r" % template)
        values = {"BRIEF_ID": BID, "DATE": DAY, "OWNER": "?", "TIER": "?", "CARD_ID": "?"}
        outputs = {}
        with FakeGh(self.routes()) as gh:
            for template in FLOW:
                if template == "AGENT":
                    self.subagent(values)
                    continue
                cmd = fill_in(template, values)
                p = self.run_cmd(gh, cmd)
                self.assertEqual(p.returncode, 0, "%s\n%s\n%s" % (cmd, p.stdout, p.stderr))
                outputs[template] = p.stdout + p.stderr
                self.assertNotIn(PLANTED, p.stdout + p.stderr, cmd)
                if template == "scripts/card.sh rerun BRIEF_ID DATE":
                    out = p.stdout
                    brief = lines(out, "brief=")[0]
                    values["OWNER"] = re.search(r"owner=(\S+)", brief).group(1)
                    values["TIER"] = re.search(r" tier=(\S+)", brief).group(1)
                    card = lines(out, "card=")[0]
                    values["CARD_ID"] = card.split()[0]
                    values["OUTPUTS"] = re.search(r"outputs=(\S+)", card).group(1)
                    values["INPUTS"] = lines(out, "input=")
            calls = gh.calls()

        # card.sh rerun: the facts the skill acts on.
        facts = outputs["scripts/card.sh rerun BRIEF_ID DATE"]
        self.assertEqual((values["OWNER"], values["TIER"], values["CARD_ID"]), (OWNER, "T2", CARD))
        self.assertEqual(values["OUTPUTS"], "drafts/rerun/%s/r1/" % BID)
        self.assertEqual(values["INPUTS"], ["briefs/%s.md" % BID, "memory/01-product-facts.md",
                                            ".mkt/control-memory/05-approved-claims.md"])
        self.assertEqual(lines(facts, "context="), ["CLAUDE.md", "memory/INDEX.md", ".claude/agents/head_pmm.md"])
        self.assertEqual(lines(facts, "reason="), ["card-failed", "pr-closed-unmerged", "check-block"])
        self.assertIn("original pr=#12 state=closed merged=no branch=%s head=a1b2c3d check=failure" % ORIGINAL, facts)
        self.assertIn("original card=cards/%s.md branch=%s status=failed" % (BID, ORIGINAL), facts)
        self.assertIn("branch=%s state=new base=main" % BRANCH, facts)
        self.assertIn("eligible=yes", facts)
        self.assertIn('"tier": "T2"', outputs["scripts/route.sh --tier-floor TIER --card cards/CARD_ID.md"])
        status = outputs["git status --short"]
        self.assertEqual(sorted(l.split()[-1] for l in status.splitlines() if l.strip()),
                         ["cards/%s.md" % CARD, "drafts/rerun/"])
        self.assertIn("ok cards/%s.md" % CARD, outputs["scripts/card.sh validate --changed"])

        # The PR: opened through open_pr.sh, from the rerun branch into main, labelled T2.
        self.assertFalse([c for c in calls if c["argv"][0] != "api"], "only gh api is used")
        posts = [c for c in calls if c["method"] == "POST" and c["path"] == R + "/pulls"]
        self.assertEqual(len(posts), 1)
        fields = posts[0]["fields"]
        self.assertEqual((fields["head"], fields["base"], fields["title"]), (BRANCH, "main", "Rerun %s blind" % BID))
        body = fields["body"]
        for part in ("# Blind rerun of %s" % BID,
                     "| #12 | closed, not merged | `%s` | `a1b2c3d` | failure |" % ORIGINAL,
                     "| `cards/%s.md` | `%s` | failed |" % (BID, ORIGINAL),
                     "`cards/%s.md`, status done, tier T2" % CARD,
                     "`drafts/rerun/%s/r1/`" % BID, "card-failed, pr-closed-unmerged, check-block",
                     "- `briefs/%s.md`" % BID, "- `memory/01-product-facts.md`",
                     "- `.mkt/control-memory/05-approved-claims.md`", "`.claude/agents/head_pmm.md`",
                     "Earlier reruns of this brief: none."):
            self.assertIn(part, body)
        self.assertNotIn(PLANTED, body)
        labels = [c for c in calls if c["method"] == "POST" and c["path"] == R + "/issues/31/labels"]
        self.assertEqual(labels[0]["fields"], {"labels[]": ["T2"]})
        self.assertEqual([c for c in calls if c["method"] in ("PATCH", "PUT", "DELETE")], [])

        # The pushed branch changes only the rerun's own paths, all on the always-writable list.
        self.git("fetch", "-q", "origin")
        changed = self.git("diff", "--name-only", "origin/main...origin/" + BRANCH).stdout.split()
        self.assertEqual(sorted(changed), ["cards/%s.md" % CARD, "drafts/rerun/%s/manifest.md" % BID,
                                           "drafts/rerun/%s/r1/canvas-v1.md" % BID])
        for p in changed:
            self.assertEqual(paths.classify(p), "always", p)
            self.assertTrue(paths.is_doer_writable(p), p)
        with open(self.path("drafts/rerun/%s/manifest.md" % BID)) as f:
            self.assertEqual(f.read(), body)

    def test_a_second_open_pr_call_is_idempotent(self):
        """Resume: the PR for the key exists, so open_pr.sh prints it and opens nothing."""
        self.plant_original()
        routes = self.routes()
        routes[0] = {"method": "GET", "path": R + "/pulls", "body": [pr(12, ORIGINAL), pr(31, BRANCH, state="open")]}
        with FakeGh(routes) as gh:
            p = self.rerun(gh)
            self.assertEqual(p.returncode, 1)
            self.assertIn("branch=%s state=pr-exists base=main" % BRANCH, p.stdout)
            self.assertIn("why=rerun PR #31 already exists for %s" % BRANCH, p.stdout)
            self.assertIn("eligible=no", p.stdout)
            helpers.write(self.root, "body.md", "x\n")
            p = self.script(gh, "open_pr.sh", "--branch", BRANCH, "--title", "Rerun", "--body-file", "body.md",
                            "--label", "T2")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual([c for c in gh.calls() if c["method"] == "POST" and c["path"] == R + "/pulls"], [])


if __name__ == "__main__":
    import unittest
    unittest.main()
