"""The hooks on the plan branches of docs/CONTRACTS.md section 29.5 (build package 3.2): the commands
of the plan skill pass on claude/plan/<date>/plan and claude/plan/<date>/owner, and a talk session
plans nothing. That a plan rides on no other branch is the rule `plan-branch` of the required check
`protected-paths` (tests/checks/test_checks_plan_branches.py), not of the hooks."""

import unittest

from tests.hooks import support

DATE = "2026-12-28"
PLAN_FILE = "plan/2026-w53.md"
CARD = "cards/plan-%s.md" % DATE
BRIEF = "briefs/B-2026w53-01.md"
ADD = "git add %s briefs cards memory/enable-list.yaml .claude/agents agents-dormant ledger/audit" % PLAN_FILE


class PlanBranches(support.HookTestCase):

    def setUp(self):
        super(PlanBranches, self).setUp()
        support.write(self.root, "agents-dormant/seo_specialist.md", "# seo\n")
        support.write(self.root, ".gitignore", "__pycache__/\n")
        support.git_init(self.root)
        support.git(self.root, "update-ref", "refs/remotes/origin/main", "main")

    def write_plan(self):
        support.write(self.root, PLAN_FILE, "# Plan 2026-w53\n\n## Bottleneck\n\nActivation.\n")
        support.write(self.root, BRIEF, "---\nbrief_id: B-2026w53-01\n---\n\n## brief_id\n\nB-2026w53-01\n")
        support.write(self.root, CARD, support.make_card_text(brief_id="none", agent="cmo", sources=PLAN_FILE))
        support.git(self.root, "mv", "agents-dormant/seo_specialist.md", ".claude/agents/seo_specialist.md")

    def plan_run(self, leaf):
        branch = "claude/plan/%s/%s" % (DATE, leaf)
        self.assertAllowed(self.bash("git switch -c %s origin/main" % branch))
        support.git(self.root, "checkout", "-q", "-b", branch)
        self.write_plan()
        self.assertAllowed(self.bash(ADD))
        support.git(self.root, "add", "-A")
        self.assertAllowed(self.bash("git commit -m \"Plan 2026-w53\""))
        support.git(self.root, "commit", "-q", "-m", "Plan 2026-w53")
        self.assertAllowed(self.bash("git push origin %s" % branch))

    def test_the_commands_of_the_skill_pass_on_the_branch_of_the_routine(self):
        self.plan_run("plan")

    def test_the_commands_of_the_skill_pass_on_the_branch_of_the_owners_session(self):
        self.plan_run("owner")

    def test_the_scripts_of_the_routine_form_are_allowed(self):
        for name in ("lock.sh", "card.sh", "route.sh", "open_pr.sh"):
            support.write(self.root, "scripts/" + name, "#!/bin/bash\n", mode=0o755)
        support.write(self.root, PLAN_FILE, "# Plan\n")
        for cmd in ("scripts/lock.sh plan %s" % DATE,
                    "scripts/card.sh prs --since 2026-12-28 --label plan",
                    "scripts/card.sh new plan-%s --agent cmo --tier T2" % DATE,
                    "scripts/card.sh new plan-%s --agent cmo --tier T0 --status duplicate" % DATE,
                    "scripts/card.sh close-briefs", "scripts/card.sh directives",
                    "scripts/card.sh validate %s" % CARD,
                    "scripts/route.sh --action research_draft --card %s" % CARD,
                    "git switch -c claude/plan/%s/duplicate-071902 origin/main" % DATE,
                    "git push origin claude/plan/%s/duplicate-071902" % DATE,
                    "scripts/open_pr.sh --branch claude/plan/%s/plan --title \"Plan 2026-w53\" --body-file %s "
                    "--label plan" % (DATE, PLAN_FILE)):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash(cmd))

    def test_a_talk_session_does_not_plan(self):
        support.git(self.root, "checkout", "-q", "-b", "claude/plan/%s/plan" % DATE)
        self.write_plan()
        self.assertDenied(self.bash(ADD, env=self.env(MKT_MODE="talk")), "git-stage-path")


if __name__ == "__main__":
    unittest.main()
