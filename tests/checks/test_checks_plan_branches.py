"""The plan branches of docs/CONTRACTS.md section 29.5 (build package 3.2) under the required check
`protected-paths`: claude/plan/<date>/plan (the Plan routine) and claude/plan/<date>/owner (the owner's
own session) carry the plan, the briefs, a wake and the card of the run, as claude/plan/<date> did."""

import unittest

from tests.checks.gitrepo import DATE, TempRepo, brief_text, card_text

CHECK = "protected-paths"
WEEK_PLAN = "plan/2026-w43.md"
CARD = "cards/plan-%s.md" % DATE
BRANCHES = ("claude/plan/%s/plan" % DATE, "claude/plan/%s/owner" % DATE, "claude/plan/%s" % DATE)
MAKE = "claude/make/%s/B-2026w43-01" % DATE


def tearDownModule():
    TempRepo.cleanup_template()


class PlanBranchesTest(unittest.TestCase):
    def setUp(self):
        self.repo = TempRepo.from_template()
        self.addCleanup(self.repo.close)

    def plan_pr(self, branch, wake=True):
        self.repo.branch(branch)
        self.repo.write(WEEK_PLAN, "# Plan 2026-w43\n\n## Bottleneck\n\nActivation.\n")
        self.repo.write("briefs/B-2026w43-01.md", brief_text("B-2026w43-01"))
        self.repo.write(CARD, card_text("none", agent="cmo", sources=WEEK_PLAN))
        if wake:
            self.repo.wake("head_pmm")
        self.repo.commit()
        return branch

    def run_check(self, ref, labels=("plan",)):
        return self.repo.run_check(CHECK, ref, labels=list(labels), now=DATE)

    def assertPlanPasses(self, branch):
        code, out, _summary = self.run_check(self.plan_pr(branch))
        self.assertEqual(code, 0, out)
        self.assertIn("pass", out)

    # One repository holds one of the three names: git cannot hold claude/plan/<date> beside a branch
    # under it, which is why the names changed.

    def test_a_plan_rides_on_the_branch_of_the_routine(self):
        self.assertPlanPasses(BRANCHES[0])

    def test_a_plan_rides_on_the_branch_of_the_owners_session(self):
        self.assertPlanPasses(BRANCHES[1])

    def test_a_plan_rides_on_the_branch_of_a_session_before_package_3_2(self):
        self.assertPlanPasses(BRANCHES[2])

    def test_the_plan_and_a_wake_ride_on_no_other_branch(self):
        code, out, _summary = self.run_check(self.plan_pr(MAKE), labels=("T2",))
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL plan-branch %s" % WEEK_PLAN, out)
        self.assertIn("FAIL agent-branch", out)

    def test_the_card_of_a_duplicate_run(self):
        branch = "claude/plan/%s/duplicate-071902" % DATE
        self.repo.branch(branch)
        self.repo.write(CARD, card_text("none", agent="cmo", status="duplicate", tier="T0", sources="none"))
        self.repo.commit()
        code, out, _summary = self.run_check(branch, labels=())
        self.assertEqual(code, 0, out)

    def test_a_card_that_is_not_a_run_card_fails(self):
        branch = BRANCHES[0]
        self.repo.branch(branch)
        self.repo.write(WEEK_PLAN, "# Plan\n")
        self.repo.write("cards/plans-%s.md" % DATE, card_text("none", agent="cmo"))
        self.repo.commit()
        code, out, _summary = self.run_check(branch)
        self.assertEqual(code, 1, out)
        self.assertIn("cards/plans-%s.md" % DATE, out)


if __name__ == "__main__":
    unittest.main()
