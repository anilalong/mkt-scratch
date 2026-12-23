"""scripts/card.sh rerun: when a brief may be rerun, which card id and branch it gets, and the
bookkeeping around rerun branches (card.sh prs, close-briefs, --write)."""

import os

from tests.skills import helpers
from tests.skills.fake_gh import FakeGh

from . import support
from .support import BID, DAY, ORIGINAL, OWNER, PLANTED, R, card_text, lines, pr, rerun_brief, statuses_route

BRANCH = "claude/rerun/%s/%s" % (DAY, BID)
OK_SHA = "b" * 40


def pulls(*items):
    return {"method": "GET", "path": R + "/pulls", "body": list(items)}


class EligibilityTest(support.RerunRepoCase):
    def facts(self, routes, *args):
        with FakeGh(routes) as gh:
            p = self.rerun(gh, *args)
        self.assertNotIn(PLANTED, p.stdout + p.stderr)
        return p

    def test_no_failed_result_is_not_eligible(self):
        self.plant_original(status="done")
        p = self.facts([pulls(pr(12, ORIGINAL, state="open", sha=OK_SHA)), statuses_route(OK_SHA, state="success")])
        self.assertEqual(p.returncode, 1, p.stdout)
        self.assertIn("original pr=#12 state=open merged=no branch=%s head=bbbbbbb check=success" % ORIGINAL, p.stdout)
        self.assertEqual(lines(p.stdout, "reason="), [])
        self.assertIn("why=no failed result: no failed card, no PR closed unmerged and no control/check failure",
                      p.stdout)
        self.assertIn("eligible=no", p.stdout)

    def test_each_failure_alone_makes_it_eligible(self):
        cases = {
            "card-failed": ("failed", pr(12, ORIGINAL, state="open", sha=OK_SHA), "success"),
            "pr-closed-unmerged": ("done", pr(12, ORIGINAL, state="closed", sha=OK_SHA), "success"),
            "check-block": ("done", pr(12, ORIGINAL, state="open", sha=OK_SHA), "failure"),
        }
        for n, (reason, (status, item, check)) in enumerate(sorted(cases.items())):
            with self.subTest(reason=reason):
                branch = "claude/make/2026-10-2%d/%s" % (n, BID)
                item = dict(item, head={"ref": branch, "sha": OK_SHA})
                self.plant_original(status=status, branch=branch)
                p = self.facts([pulls(item), statuses_route(OK_SHA, state=check)])
                self.assertEqual(p.returncode, 0, p.stdout)
                self.assertIn("reason=" + reason, p.stdout)
                self.assertIn("eligible=yes", p.stdout)
                self.git("push", "-q", "origin", "--delete", branch)
                self.git("fetch", "-q", "--prune", "origin")

    def test_a_merged_result_is_not_eligible(self):
        self.plant_original()
        p = self.facts([pulls(pr(12, ORIGINAL, merged=True)), statuses_route()])
        self.assertEqual(p.returncode, 1)
        self.assertIn("why=PR #12 merged: the brief's result was approved", p.stdout)

    def test_returned_then_merged_is_not_eligible(self):
        self.plant_original()
        later = "claude/make/2026-10-21/" + BID
        p = self.facts([pulls(pr(13, later, merged=True, sha=OK_SHA), pr(12, ORIGINAL)), statuses_route()])
        self.assertEqual(p.returncode, 1)
        self.assertIn("why=PR #13 merged", p.stdout)
        self.assertIn("reason=pr-closed-unmerged", p.stdout)  # the evidence is still listed

    def test_brief_must_be_on_origin_main(self):
        helpers.write(self.root, "briefs/B-2026w43-02.md", rerun_brief("B-2026w43-02"))  # local only
        with FakeGh([pulls()]) as gh:
            p = self.script(gh, "card.sh", "rerun", "B-2026w43-02", DAY)
        self.assertEqual(p.returncode, 1)
        self.assertIn("why=briefs/B-2026w43-02.md is not on origin/main", p.stdout)
        self.assertEqual(lines(p.stdout, "card="), [])

    def test_owner_must_be_an_awake_doer(self):
        for owner, why in (("positioning_messaging_specialist", "is not awake on origin/main"),
                           ("claims_fact_checker", "is a control agent")):
            with self.subTest(owner=owner):
                helpers.write(self.root, "briefs/%s.md" % BID, rerun_brief(owner=owner))
                self.commit_push(owner)
                self.plant_original(branch="claude/make/2026-10-2%d/%s" % (len(owner) % 10, BID))
                p = self.facts([pulls(), statuses_route()])
                self.assertEqual(p.returncode, 1)
                self.assertIn("why=owner %s %s" % (owner, why), p.stdout)

    def test_an_open_rerun_pr_blocks_another(self):
        self.plant_original()
        other = "claude/rerun/2026-10-26/" + BID
        p = self.facts([pulls(pr(20, other, state="open", sha=OK_SHA), pr(12, ORIGINAL)), statuses_route()])
        self.assertEqual(p.returncode, 1)
        self.assertIn("rerun pr=#20 state=open merged=no branch=%s" % other, p.stdout)
        self.assertIn("why=rerun PR #20 of this brief is still open; merge or close it first", p.stdout)
        self.assertNotIn("original pr=#20", p.stdout)

    def test_t0_brief_with_a_failed_card_on_its_t0_branch(self):
        helpers.write(self.root, "briefs/%s.md" % BID, rerun_brief(tier="T0"))
        self.commit_push("t0 brief")
        self.push_branch("claude/t0/2026-10-20", {"cards/%s.md" % BID: card_text(), "drafts/t0.md": PLANTED + "\n"})
        p = self.facts([pulls()])
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn("brief=%s owner=%s brief_tier=T0 tier=T2" % (BID, OWNER), p.stdout)
        self.assertIn("original card=cards/%s.md branch=claude/t0/2026-10-20 status=failed" % BID, p.stdout)
        self.assertEqual(lines(p.stdout, "original pr="), [])
        self.assertEqual(lines(p.stdout, "reason="), ["card-failed"])

    def test_stop_hook_sentinel_counts_as_a_failed_card(self):
        self.plant_original(status="done", extra={"cards/%s.failed" % BID: "card check failed\n"})
        p = self.facts([pulls(pr(12, ORIGINAL, state="open", sha=OK_SHA)), statuses_route(OK_SHA, state="pending")])
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn("original card=cards/%s.failed branch=%s status=stop-hook-failed" % (BID, ORIGINAL), p.stdout)
        self.assertEqual(lines(p.stdout, "reason="), ["card-stop-failed"])

    def test_a_failed_card_on_main_counts(self):
        """The memory PR carries a copy of the brief's card; when it merged, the card is on main."""
        helpers.write(self.root, "cards/%s.md" % BID, card_text())
        self.commit_push("memory pr merged")
        p = self.facts([pulls()])
        self.assertIn("original card=cards/%s.md branch=main status=failed" % BID, p.stdout)
        self.assertEqual(p.returncode, 0, p.stdout)

    def test_t3_brief_keeps_t3(self):
        helpers.write(self.root, "briefs/%s.md" % BID, rerun_brief(tier="T3"))
        self.commit_push("t3")
        self.plant_original()
        p = self.facts([pulls(pr(12, ORIGINAL)), statuses_route()])
        self.assertIn("brief_tier=T3 tier=T3", p.stdout)

    def test_pull_requests_unreadable_is_not_eligible(self):
        self.plant_original()
        p = self.facts([{"method": "GET", "path": R + "/pulls", "status": 500, "body": {"message": "boom"}}])
        self.assertEqual(p.returncode, 1)
        self.assertIn("why=pull requests could not be read", p.stdout)

    def test_only_the_newest_control_check_by_the_workflow_counts(self):
        self.plant_original(status="done")
        item = pr(12, ORIGINAL, state="open", sha=OK_SHA)
        spoofed = {"method": "GET", "path": "%s/commits/%s/statuses" % (R, OK_SHA), "body": [
            {"context": "control/check", "state": "failure", "creator": {"login": "mkt-bot"}},
            {"context": "other", "state": "failure", "creator": {"login": "github-actions[bot]"}},
            {"context": "control/check", "state": "success", "creator": {"login": "github-actions[bot]"}},
            {"context": "control/check", "state": "failure", "creator": {"login": "github-actions[bot]"}}]}
        p = self.facts([pulls(item), spoofed])
        self.assertIn("check=success", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_unreadable_statuses_are_a_warning(self):
        self.plant_original()
        p = self.facts([pulls(pr(12, ORIGINAL))])  # the statuses route answers 404
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn("check=unknown", p.stdout)
        self.assertIn("warning: control/check of PR #12 could not be read", p.stdout)

    def test_unrecognised_memory_inputs_warn(self):
        helpers.write(self.root, "briefs/%s.md" % BID, rerun_brief(memory_inputs="the weather report"))
        self.commit_push("odd memory inputs")
        self.plant_original()
        p = self.facts([pulls(pr(12, ORIGINAL)), statuses_route()])
        self.assertEqual(lines(p.stdout, "input="), ["briefs/%s.md" % BID])
        self.assertIn("warning: memory_inputs names no section", p.stdout)

    def test_bad_arguments(self):
        with FakeGh([pulls()]) as gh:
            for args in (("B-2026w43-1",), ("../x",), (BID, "2026-13-45"), (BID, "monday")):
                with self.subTest(args=args):
                    self.assertEqual(self.script(gh, "card.sh", "rerun", *args).returncode, 2)


class NumberingTest(support.RerunRepoCase):
    def test_next_number_is_one_above_every_rerun_seen(self):
        helpers.write(self.root, "cards/%s-r1.md" % BID, "x\n")
        helpers.write(self.root, "drafts/rerun/%s/r1/canvas.md" % BID, PLANTED + "\n")
        self.commit_push("rerun 1 merged")
        self.push_branch("claude/rerun/2026-10-25/" + BID, {"cards/%s-r2.md" % BID: "x\n"})  # closed unmerged
        self.plant_original()
        routes = [pulls(pr(21, "claude/rerun/2026-10-25/" + BID, sha=OK_SHA),
                        pr(20, "claude/rerun/2026-10-22/" + BID, merged=True, sha=OK_SHA), pr(12, ORIGINAL)),
                  statuses_route()]
        with FakeGh(routes) as gh:
            p = self.rerun(gh)
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn("card=%s-r3 outputs=drafts/rerun/%s/r3/ manifest=drafts/rerun/%s/manifest.md" % (BID, BID, BID),
                      p.stdout)
        self.assertIn("rerun pr=#20 state=closed merged=yes", p.stdout)
        self.assertIn("rerun pr=#21 state=closed merged=no", p.stdout)
        self.assertEqual(len(lines(p.stdout, "original pr=")), 1)

    def test_closed_reruns_with_deleted_branches_still_count(self):
        """A fresh clone sees no branch of a closed rerun; the rerun PR count keeps n from repeating."""
        self.plant_original()
        routes = [pulls(pr(21, "claude/rerun/2026-10-25/" + BID, sha=OK_SHA),
                        pr(20, "claude/rerun/2026-10-22/" + BID, sha=OK_SHA), pr(12, ORIGINAL)),
                  statuses_route()]
        with FakeGh(routes) as gh:
            p = self.rerun(gh)
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn("card=%s-r3 " % BID, p.stdout)

    def test_a_pushed_branch_keeps_its_card_id(self):
        helpers.write(self.root, "cards/%s-r1.md" % BID, "x\n")
        self.commit_push("rerun 1 merged")
        self.push_branch(BRANCH, {"cards/%s-r2.md" % BID: "x\n"})
        self.plant_original()
        with FakeGh([pulls(pr(12, ORIGINAL)), statuses_route()]) as gh:
            p = self.rerun(gh)
            self.assertIn("card=%s-r2 " % BID, p.stdout)
            self.assertIn("branch=%s state=pushed base=main" % BRANCH, p.stdout)
            # On the branch, with the card in the working tree, the id stays the same.
            self.git("switch", "-q", "-c", BRANCH, "origin/" + BRANCH)
            p = self.rerun(gh)
            self.assertIn("card=%s-r2 " % BID, p.stdout)

    def test_the_working_tree_card_counts_only_on_the_rerun_branch(self):
        self.plant_original()
        with FakeGh([pulls(pr(12, ORIGINAL)), statuses_route()]) as gh:
            self.git("switch", "-q", "-c", BRANCH, "origin/main")
            self.script(gh, "card.sh", "new", BID + "-r1", "--agent", OWNER)
            self.assertIn("card=%s-r1 " % BID, self.rerun(gh).stdout)
            self.git("switch", "-q", "main")
            # From main, the untracked card is not this rerun's; the key is still new.
            self.assertIn("card=%s-r1 " % BID, self.rerun(gh).stdout)

    def test_ninety_nine_reruns_is_the_cap(self):
        for n in range(1, 100):
            helpers.write(self.root, "cards/%s-r%d.md" % (BID, n), "x\n")
        self.commit_push("99 reruns")
        self.plant_original()
        with FakeGh([pulls(pr(12, ORIGINAL)), statuses_route()]) as gh:
            p = self.rerun(gh)
        self.assertEqual(p.returncode, 1)
        self.assertIn("why=this brief already has 99 reruns", p.stdout)
        self.assertEqual(lines(p.stdout, "card="), [])


class BookkeepingTest(support.RerunRepoCase):
    def test_write_needs_the_rerun_branch_and_its_card(self):
        self.plant_original()
        with FakeGh([pulls(pr(12, ORIGINAL)), statuses_route()]) as gh:
            p = self.rerun(gh, "--write")
            self.assertEqual(p.returncode, 2)
            self.assertIn("switch to %s before --write" % BRANCH, p.stderr)
            self.git("switch", "-q", "-c", BRANCH, "origin/main")
            p = self.rerun(gh, "--write")
            self.assertEqual(p.returncode, 1)
            self.assertIn("run scripts/card.sh new first", p.stderr)
            self.assertFalse(os.path.exists(self.path("drafts/rerun/%s/manifest.md" % BID)))

    def test_prs_lists_a_rerun_branch_with_its_card(self):
        card = card_text(status="done", sources="briefs/%s.md" % BID).replace("confidence: 0.4", "confidence: 0.9")
        self.push_branch(BRANCH, {"cards/%s-r1.md" % BID: card})
        with FakeGh([pulls(pr(31, BRANCH, state="open"), pr(12, ORIGINAL))]) as gh:
            p = self.script(gh, "card.sh", "prs")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("#31 state=open merged=no branch=%s labels=T2 created=2026-10-20 card=cards/%s-r1.md "
                      "agent=head_pmm tier=T2 status=done confidence=0.9" % (BRANCH, BID), p.stdout)
        self.assertIn("#12 state=closed merged=no branch=%s labels=T2 created=2026-10-20 card=cards/%s.md "
                      "card_missing=yes" % (ORIGINAL, BID), p.stdout)

    def test_close_briefs_ignores_rerun_prs(self):
        """A rerun never changes the brief's status: a merged rerun PR does not mark it done."""
        with FakeGh([pulls(pr(31, BRANCH, merged=True), pr(12, ORIGINAL, state="open"))]) as gh:
            p = self.script(gh, "card.sh", "close-briefs")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("count=0", p.stdout)
        with open(self.path("briefs/%s.md" % BID)) as f:
            self.assertRegex(f.read(), r"(?m)^status: open$")

    def test_due_does_not_pick_up_a_rerun_brief(self):
        with FakeGh([pulls(pr(31, BRANCH, state="open"))]) as gh:
            p = self.script(gh, "card.sh", "due", "2026-10-27")
        self.assertIn("skip %s: PR #31 exists" % BID, p.stdout)


if __name__ == "__main__":
    import unittest
    unittest.main()
