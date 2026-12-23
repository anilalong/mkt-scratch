"""The plan routine (docs/CONTRACTS.md section 29.5, build package 3.2).

The done-when of the package is a run in a clone that ends with a plan, its briefs, a card and one pull
request. No test runs a model session, so RunInACloneTest runs every command of the routine form of
.claude/skills/plan/SKILL.md in a clone with a bare origin and a fake gh, with the files a session
would write, and then reads what reached origin. The run with a model is COMPAT.md row D91.
"""

import os
import re
import sys
import tempfile
import unittest

from . import helpers
from .fake_gh import FakeGh
from .helpers import brief_text, git, make_repo, run_script

sys.path.insert(0, os.path.join(helpers.ROOT, "scripts"))
from control import classify  # noqa: E402
from lib import cards, miniyaml, pack, paths  # noqa: E402

SLUG = "acme/mkt"
R = "repos/" + SLUG


def skill():
    with open(os.path.join(helpers.ROOT, ".claude", "skills", "plan", "SKILL.md"), encoding="utf-8") as f:
        return f.read()


def plan_text(week, brief_id):
    return ("# Plan %s\n\n## Bottleneck\n\nActivation: 21%% of signups, `drafts/sense/x.md`, target 25%%.\n\n"
            "## Bets\n\n### Bet 1.\n\nShorter first run.\n\n### Bet 2.\n\nNone.\n\n### Bet 3.\n\nNone.\n\n"
            "## Budget split\n\nNo paid spend.\n\n## Kill dates\n\n- Bet 1: next Friday\n\n## Phase\n\nFoundation.\n\n"
            "## Canvas gate\n\nno\n\n## Wake\n\nnone\n\n## Pause\n\nnone\n\n"
            "## Tasks\n\n- Bet 1, head_pmm, first-run copy, this week, no (%s)\n\n"
            "## Directives\n\nNone.\n\n## Risks\n\nNone.\n" % (week, brief_id))


class SkillTextTest(unittest.TestCase):
    def setUp(self):
        self.text = skill()
        self.steps = self.text.split("## Steps", 1)[1].split("## Rules", 1)[0]

    def test_the_prompt_of_the_routine_starts_the_routine_form(self):
        routine = pack.active().routine("plan")
        self.assertEqual(routine, {"name": "plan", "prompt": "Run /plan routine", "schedule": "17 7 * * 1",
                                   "main_role": "cmo", "lock": True, "environment": "doer"})
        self.assertIn("The Plan routine started this session with the prompt `%s`." % routine["prompt"], self.text)
        self.assertIn("- **Routine form.** The text above is the one word `routine`.", self.text)
        self.assertIn("- **Owner form.** Any other text, or no text at all.", self.text)
        self.assertIn("Never start this skill on your own in any other session, such as a Make run or a talk.",
                      self.text)
        self.assertIn("Read `.claude/agents/%s.md` first" % routine["main_role"], self.text)
        fm = miniyaml.loads(self.text.split("---", 2)[1])
        self.assertNotIn("disable-model-invocation", fm, "a routine prompt reaches a skill through the model")
        self.assertIn("Run /plan routine", fm["description"])

    def test_the_routine_form_asks_nothing(self):
        self.assertIn("No owner is in the session: you ask nothing and you wait for no answer.", self.text)
        for needle in ("Routine form: change no held brief. Name each one under `## Risks` of the plan and under "
                       "risks in the card, so the owner decides.",
                       "Routine form: fix what the check finds with Edit, and go on. The owner edits by returning "
                       "the PR.",
                       "in the routine form Edit PLAN so that it no longer asks for what the script refused, and "
                       "give the script's reason under `## Risks`",
                       "the owner notes (routine form: there are none)"):
            with self.subTest(needle=needle[:50]):
                self.assertIn(needle, self.steps)
        self.assertIn("The routine form decides nothing that is the owner's.", self.text)
        # Every place where the skill asks or shows the owner something names the owner form.
        for line in self.steps.splitlines():
            if re.search(r"\b(ask|show|tell) the owner\b", line, re.I):
                with self.subTest(line=line[:70]):
                    self.assertRegex(line, r"[Oo]wner form")

    def test_the_branches(self):
        self.assertIn("one PR labelled `plan` from BRANCH: `claude/plan/DATE/plan` in the routine form, "
                      "`claude/plan/DATE/owner` in the owner form", self.text)
        self.assertEqual(paths.PLAN_BRANCH_LEAVES, ("plan", "owner"))
        self.assertNotIn("claude/plan/DATE`", self.text, "no command names the bare branch of before 3.2")
        for cmd in ("git switch -c BRANCH origin/main", "git push origin BRANCH",
                    "scripts/open_pr.sh --branch BRANCH --title \"Plan WEEK\" --body-file PLAN --label plan"):
            self.assertIn("`%s`" % cmd, self.steps)

    def test_the_order_of_the_routine_form(self):
        order = ["scripts/card.sh today", "scripts/lock.sh plan DATE",
                 "scripts/card.sh prs --since MONDAY --label plan", "git switch -c BRANCH origin/main",
                 "scripts/card.sh new plan-DATE --agent cmo --tier T2", "scripts/card.sh close-briefs",
                 "scripts/fetch_control_memory.sh", "scripts/card.sh directives", "subagent_type `cmo`",
                 "scripts/wake.sh wake ID ID", "subagent_type `chief_of_staff`", "scripts/route.sh --action KEY FLAGS",
                 "scripts/card.sh brief-check briefs/BRIEF_ID.md", "scripts/card.sh validate cards/plan-DATE.md",
                 "scripts/route.sh --action research_draft --card cards/plan-DATE.md",
                 "git add PLAN briefs cards memory/enable-list.yaml .claude/agents agents-dormant ledger/audit",
                 "git commit -m \"Plan WEEK\"", "git push origin BRANCH", "scripts/open_pr.sh --branch BRANCH"]
        at = [self.steps.find(x) for x in order]
        self.assertTrue(all(i >= 0 for i in at), [o for o, i in zip(order, at) if i < 0])
        self.assertEqual(at, sorted(at))
        self.assertIn("2. Routine form only. Run `scripts/lock.sh plan DATE`.", self.steps)

    def test_a_week_has_one_plan(self):
        for needle in ("A line with `state=open` or `merged=yes` is a plan pull request of this week",
                       "A plan pull request the owner closed unmerged does not count.",
                       "`git switch -c claude/plan/DATE/duplicate-TIME origin/main`",
                       "`scripts/card.sh new plan-DATE --agent cmo --tier T0 --status duplicate`",
                       "`git push origin claude/plan/DATE/duplicate-TIME`",
                       "Say that this week's plan has its owner already and no PR was opened.",
                       "a returned plan is planned again in the owner's own session with `/plan` and notes, not by "
                       "a second run of the routine on the same day"):
            with self.subTest(needle=needle[:50]):
                self.assertIn(needle, self.steps)

    def test_a_failed_run_still_opens_a_pull_request(self):
        self.assertIn("In the routine form, write it under risks in the card, Edit the card's status to failed, and "
                      "go on with step 14 with what the branch holds: a run of the routine always ends with a PR, "
                      "even on failure (with no plan file, use `--body-file cards/plan-DATE.md`).", self.text)
        self.assertIn("in the routine form finish with a failed card that says so under risks", self.text)
        self.assertIn("\n14. Run `git add PLAN briefs cards", self.steps)

    def test_the_card(self):
        self.assertIn("Never lower it under T2: a plan is approved by its merge.", self.steps)
        self.assertIn("The plan, the briefs and the card hold pseudonymized ids only.", self.text)
        self.assertTrue(pack.active().card_id_re.match("plan-2026-12-28"))
        self.assertIn("If it prints `role=owner-local`", self.steps)
        self.assertIn("no lock, no branch, no card and no pull request", self.steps)


class RunInACloneTest(unittest.TestCase):
    """Every command of the routine form, in the order of the skill."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = make_repo(self.tmp.name, origin=True)
        self.bare = os.path.join(self.tmp.name, "origin.git")
        self.created = {"number": 31, "html_url": "https://github.com/acme/mkt/pull/31"}

    def run_cmd(self, gh, name, *args):
        p = run_script(self.root, name, *args, env=gh.env(ROLE="doer", **helpers.GIT_ENV))
        self.assertIn(p.returncode, (0, 1), "%s %s: %s" % (name, args, p.stderr))
        return p

    def ok(self, gh, name, *args):
        p = self.run_cmd(gh, name, *args)
        self.assertEqual(p.returncode, 0, "%s %s: %s%s" % (name, args, p.stdout, p.stderr))
        return p.stdout

    def git_ok(self, *args):
        p = git(self.root, *args)
        self.assertEqual(p.returncode, 0, "git %s: %s" % (" ".join(args), p.stderr))
        return p.stdout

    def origin_branches(self):
        out = git(self.root, "ls-remote", "--heads", "origin").stdout
        return sorted(line.split("refs/heads/", 1)[1] for line in out.splitlines())

    def fill_card(self, rel, **fm):
        path = os.path.join(self.root, rel)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        for k, v in fm.items():
            text = re.sub(r"(?m)^%s: .*$" % k, "%s: %s" % (k, v), text, count=1)
        text = re.sub(r"(?m)^(## [a-z_]+)\n(?=\n## |\n?$)", r"\1\n\nnone\n", text)
        text = re.sub(r"(?m)^(## [a-z_]+)\n$", r"\1\n\nnone\n", text)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def first_run(self):
        """Steps 1 to 16. Returns (today's values, the fake gh's calls)."""
        routes = [
            {"method": "GET", "path": R + "/pulls", "body": []},
            {"method": "POST", "path": R + "/pulls", "status": 201, "body": self.created},
            {"method": "POST", "path": R + "/issues/31/labels", "body": []},
        ]
        with FakeGh(routes) as gh:
            today = dict(kv.split("=", 1) for kv in self.ok(gh, "card.sh", "today").split())
            self.assertEqual(today["role"], "doer")
            date, week, plan, bid = today["date"], today["iso_week"], today["plan"], today["next_brief"]
            branch = "claude/plan/%s/plan" % date
            self.assertEqual(self.ok(gh, "lock.sh", "plan", date).strip(), "acquired")                # step 2
            self.git_ok("fetch", "origin")
            self.assertEqual(self.ok(gh, "card.sh", "prs", "--since", today["monday"], "--label", "plan").strip(),
                             "count=0")
            self.git_ok("switch", "-c", branch, "origin/main")                                        # step 3
            card = "cards/plan-%s.md" % date
            self.ok(gh, "card.sh", "new", "plan-%s" % date, "--agent", "cmo", "--tier", "T2")
            self.assertIn("count=0", self.ok(gh, "card.sh", "close-briefs"))                          # step 4
            self.assertEqual(self.ok(gh, "card.sh", "directives").strip(), "count=0")                 # step 6
            helpers.write(self.root, plan, plan_text(week, bid))                                      # step 7, the cmo
            helpers.write(self.root, "briefs/%s.md" % bid,                                            # step 10
                          brief_text(bid, deadline=date, week=week))
            self.assertEqual(self.ok(gh, "card.sh", "brief-check", "briefs/%s.md" % bid).strip(),     # step 12
                             "ok briefs/%s.md" % bid)
            self.fill_card(card, confidence="0.8", sources="memory/00-intake.md, memory/enable-list.yaml")   # step 13
            self.assertEqual(self.ok(gh, "card.sh", "validate", card).strip(), "ok " + card)
            routed = self.ok(gh, "route.sh", "--action", "research_draft", "--card", card)
            self.assertRegex(routed, r"\bT[0-3]\b")
            self.git_ok("add", plan, "briefs", "cards", "memory/enable-list.yaml", ".claude/agents",  # step 14
                        "agents-dormant", "ledger/audit")
            self.git_ok("commit", "-q", "-m", "Plan %s" % week)                                       # step 15
            self.git_ok("push", "-q", "origin", branch)
            out = self.ok(gh, "open_pr.sh", "--branch", branch, "--title", "Plan %s" % week,          # step 16
                          "--body-file", plan, "--label", "plan")
            self.assertIn(self.created["html_url"], out)
            return dict(today, branch=branch, card=card, brief="briefs/%s.md" % bid), gh.calls()

    def test_a_run_ends_with_a_plan_its_briefs_a_card_and_one_pull_request(self):
        """The done-when of the package."""
        today, calls = self.first_run()
        date, branch = today["date"], today["branch"]
        # One pull request, from the routine's branch into main, with the plan as its body and the label plan.
        posts = [c for c in calls if c.get("method") == "POST" and c.get("path") == R + "/pulls"]
        self.assertEqual(len(posts), 1)
        self.assertEqual((posts[0]["fields"]["head"], posts[0]["fields"]["base"]), (branch, "main"))
        self.assertEqual(posts[0]["fields"]["title"], "Plan %s" % today["iso_week"])
        self.assertIn("## Bottleneck", posts[0]["fields"]["body"])
        labels = [c for c in calls if c.get("method") == "POST" and c.get("path") == R + "/issues/31/labels"]
        self.assertEqual([c["fields"]["labels[]"] for c in labels], [["plan"]])
        # Origin holds the lock and the plan branch, side by side.
        self.assertEqual(self.origin_branches(), ["claude/plan/%s/lock" % date, branch, "main"])
        # The branch holds the plan, the brief and the card, and nothing else.
        self.git_ok("fetch", "-q", "origin")
        names = self.git_ok("diff", "--name-status", "origin/main...origin/" + branch).split("\n")
        changes = sorted(tuple(line.split("\t")) for line in names if line)
        self.assertEqual(changes, sorted([("A", today["plan"]), ("A", today["brief"]), ("A", today["card"])]))
        # The card of the run is valid and names the cmo; the listing finds it on the branch.
        text = self.git_ok("show", "origin/%s:%s" % (branch, today["card"]))
        fm = miniyaml.loads(cards.split_front_matter(text)[0])
        # A run card names no brief: its id is its file name.
        self.assertEqual((fm["brief_id"], fm["agent"], fm["tier"], fm["status"]), ("none", "cmo", "T2", "done"))
        self.assertEqual(today["card"], "cards/plan-%s.md" % date)
        # The work class of the pull request is `plan`, of the cmo, in the marketing department.
        card = {"path": today["card"], "agent": fm["agent"], "status": fm["status"], "valid": True,
                "tier": fm["tier"], "brief_tier": "T2", "instruction_found": False, "untrusted": [],
                "sources": ["memory/00-intake.md", "memory/enable-list.yaml"]}
        got = classify.classify(changes, ["plan"], branch, [card], [], "T2")
        self.assertEqual(got, {"class": "plan", "shape": "plan", "refusals": [], "agent": "cmo",
                               "department": "marketing"})

    def test_the_listing_reads_the_card_of_a_plan_branch(self):
        today, _calls = self.first_run()
        pulls = [{"number": 31, "state": "open", "merged_at": None, "created_at": today["date"] + "T07:40:00Z",
                  "title": "Plan " + today["iso_week"], "labels": [{"name": "plan"}],
                  "head": {"ref": today["branch"]}}]
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": pulls}]) as gh:
            out = self.ok(gh, "card.sh", "prs", "--since", today["monday"], "--label", "plan")
        self.assertIn("#31 state=open merged=no branch=%s labels=plan" % today["branch"], out)
        self.assertIn("card=%s agent=cmo tier=T2 status=done" % today["card"], out)
        self.assertIn("count=1", out)

    def test_a_second_run_on_the_same_day_is_a_duplicate_with_no_pull_request(self):
        today, _calls = self.first_run()
        date = today["date"]
        pulls = [{"number": 31, "state": "open", "merged_at": None, "created_at": date + "T07:40:00Z",
                  "title": "Plan", "labels": [{"name": "plan"}], "head": {"ref": today["branch"]}}]
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": pulls}]) as gh:
            self.assertEqual(self.ok(gh, "lock.sh", "plan", date).strip(), "duplicate")
            dup = "claude/plan/%s/duplicate-071902" % date
            self.git_ok("switch", "-c", dup, "origin/main")
            self.ok(gh, "card.sh", "new", "plan-%s" % date, "--agent", "cmo", "--tier", "T0", "--status", "duplicate")
            self.fill_card(today["card"])
            self.assertEqual(self.ok(gh, "card.sh", "validate", today["card"]).strip(), "ok " + today["card"])
            self.git_ok("add", "cards")
            self.git_ok("commit", "-q", "-m", "Duplicate plan %s" % date)
            self.git_ok("push", "-q", "origin", dup)
            self.assertEqual([c for c in gh.calls() if c.get("method") == "POST"], [], "no pull request")
        self.assertIn(dup, self.origin_branches())
        self.assertEqual(classify.branch_kind(dup), (None, None))

    def test_the_week_has_its_plan_when_the_owners_session_opened_one(self):
        """Step 2 after the lock: the routine reads the week's plan pull requests. An open or a merged one
        ends the run; a closed one does not."""
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": []}]) as gh:
            today = dict(kv.split("=", 1) for kv in self.ok(gh, "card.sh", "today").split())
        date = today["date"]

        def listing(state, merged_at, labels=("plan",), ref=None):
            pulls = [{"number": 30, "state": state, "merged_at": merged_at, "created_at": date + "T06:40:00Z",
                      "title": "Plan", "labels": [{"name": n} for n in labels],
                      "head": {"ref": ref or "claude/plan/%s/owner" % date}}]
            with FakeGh([{"method": "GET", "path": R + "/pulls", "body": pulls}]) as gh:
                return self.ok(gh, "card.sh", "prs", "--since", today["monday"], "--label", "plan")

        self.assertIn("#30 state=open merged=no branch=claude/plan/%s/owner" % date, listing("open", None))
        self.assertIn("#30 state=closed merged=yes", listing("closed", date + "T07:00:00Z"))
        closed = listing("closed", None)
        self.assertIn("#30 state=closed merged=no", closed)
        self.assertNotIn("state=open", closed)
        self.assertNotIn("merged=yes", closed)
        self.assertEqual(listing("open", None, labels=("T2",), ref="claude/make/%s/x" % date).strip(), "count=0")

    def test_git_cannot_hold_the_old_plan_branch_beside_the_lock(self):
        """Why a plan branch has a last part (docs/CONTRACTS.md sections 4 and 29.5)."""
        date = "2026-12-28"
        self.git_ok("push", "-q", "origin", "main:refs/heads/claude/plan/%s/lock" % date)
        p = git(self.root, "push", "origin", "main:refs/heads/claude/plan/%s" % date)
        self.assertNotEqual(p.returncode, 0, "git took a branch and a folder of the same name")
        for leaf in paths.PLAN_BRANCH_LEAVES:
            self.git_ok("push", "-q", "origin", "main:refs/heads/claude/plan/%s/%s" % (date, leaf))
        self.assertEqual(self.origin_branches(), ["claude/plan/%s/%s" % (date, n) for n in ("lock", "owner", "plan")]
                         + ["main"])


if __name__ == "__main__":
    unittest.main()
