"""The protected-paths required check on a rerun pull request: drafts/ and cards/ are on the
always-writable list, so claude/rerun/<date>/<brief_id> needs no branch rule of its own, and
the check validates cards/<brief_id>-r<n>.md with the rerun rules."""

import unittest

from tests.checks.gitrepo import DATE, TempRepo, card_text

CHECK = "protected-paths"
BID = "B-2026w43-01"
BRANCH = "claude/rerun/%s/%s" % (DATE, BID)
SOURCES = "briefs/%s.md, memory/01-product-facts.md" % BID


def tearDownModule():
    TempRepo.cleanup_template()


class RerunProtectedPathsTest(unittest.TestCase):
    def setUp(self):
        self.repo = TempRepo.from_template()
        self.repo.branch(BRANCH)

    def tearDown(self):
        self.repo.close()

    def run_check(self):
        return self.repo.run_check(CHECK, BRANCH, labels=["T2"], now=DATE)

    def test_a_rerun_pr_passes(self):
        self.repo.write("drafts/rerun/%s/r1/canvas-v1.md" % BID, "# Canvas v1\n")
        self.repo.write("drafts/rerun/%s/manifest.md" % BID, "# Blind rerun of %s\n" % BID)
        self.repo.write("cards/%s-r1.md" % BID, card_text(BID, agent="head_pmm", sources=SOURCES))
        self.repo.commit()
        code, out, _summary = self.run_check()
        self.assertEqual(code, 0, out)
        self.assertIn("1 card or brief file(s) validated", out)

    def test_a_rerun_card_that_was_not_blind_fails(self):
        self.repo.write("cards/%s-r1.md" % BID,
                        card_text(BID, agent="head_pmm", sources=SOURCES + ", cards/%s.md" % BID))
        self.repo.commit()
        code, out, _summary = self.run_check()
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL card-invalid cards/%s-r1.md" % BID, out)
        self.assertIn("a blind rerun reads none of them", out)

    def test_a_rerun_branch_gets_no_plan_paths(self):
        self.repo.write("plan/2026-w43.md", "# plan\n")
        self.repo.commit()
        code, out, _summary = self.run_check()
        self.assertEqual(code, 1, out)
        self.assertIn("plan/2026-w43.md", out)


class RerunScopeTest(unittest.TestCase):
    """Regression (review F05): the scorecard exempted a pull request from the ladder on its
    branch name alone, and any doer session could push an ordinary output to claude/rerun/. The
    check now holds a rerun branch to drafts/rerun/<brief_id>/, cards/<brief_id>-r<n>.md and the
    audit lines."""

    def setUp(self):
        self.repo = TempRepo.from_template()

    def tearDown(self):
        self.repo.close()

    def check(self, branch, files):
        self.repo.branch(branch)
        for rel, text in files.items():
            self.repo.write(rel, text)
        self.repo.commit()
        return self.repo.run_check(CHECK, branch, labels=["T2"], now=DATE)

    def test_an_ordinary_output_on_a_rerun_branch_fails(self):
        code, out, _summary = self.check(BRANCH, {"drafts/hero.md": "# Hero\n",
                                                  "cards/%s.md" % BID: card_text(BID, agent="head_pmm")})
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL rerun-scope drafts/hero.md", out)
        self.assertIn("FAIL rerun-scope cards/%s.md" % BID, out)

    def test_another_briefs_rerun_on_this_branch_fails(self):
        other = "B-2026w43-02"
        code, out, _summary = self.check(BRANCH, {"drafts/rerun/%s/r1/a.md" % other: "# A\n"})
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL rerun-scope drafts/rerun/%s/r1/a.md" % other, out)

    def test_a_malformed_rerun_branch_fails(self):
        branch = "claude/rerun/%s/%s-x" % (DATE, BID)
        code, out, _summary = self.check(branch, {"drafts/rerun/%s/r1/a.md" % BID: "# A\n"})
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL rerun-scope %s" % branch, out)

    def test_audit_lines_ride_with_the_rerun(self):
        code, out, _summary = self.check(BRANCH, {
            "drafts/rerun/%s/r1/canvas.md" % BID: "# Canvas\n",
            "cards/%s-r1.md" % BID: card_text(BID, agent="head_pmm", sources=SOURCES),
            "ledger/audit/%s/s1.tsv" % DATE: "line\n"})
        self.assertEqual(code, 0, out)


class CardOwnerTest(unittest.TestCase):
    """Regression (review F04): the card's agent must be the owner of the brief it names, on
    protected-paths as on control-check."""

    def setUp(self):
        self.repo = TempRepo.from_template()
        from tests.checks.gitrepo import brief_text
        self.repo.write("briefs/%s.md" % BID, brief_text(BID))   # owner positioning_messaging_specialist
        self.repo.commit("brief on main")

    def tearDown(self):
        self.repo.close()

    def run_on(self, branch, files):
        self.repo.branch(branch)
        for rel, text in files.items():
            self.repo.write(rel, text)
        self.repo.commit()
        return self.repo.run_check(CHECK, branch, labels=["T2"], now=DATE)

    def test_another_agents_card_fails(self):
        code, out, _s = self.run_on("claude/make/%s/%s" % (DATE, BID),
                                    {"cards/%s.md" % BID: card_text(BID, agent="head_analytics")})
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL card-owner cards/%s.md" % BID, out)
        self.assertIn("positioning_messaging_specialist", out)

    def test_a_rerun_card_by_another_agent_fails(self):
        code, out, _s = self.run_on(BRANCH, {"cards/%s-r1.md" % BID: card_text(BID, agent="head_pmm", sources=SOURCES)})
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL card-owner cards/%s-r1.md" % BID, out)

    def test_the_owners_card_passes(self):
        code, out, _s = self.run_on("claude/make/%s/%s" % (DATE, BID), {"cards/%s.md" % BID: card_text(BID)})
        self.assertEqual(code, 0, out)


class FlaggedSourceTest(unittest.TestCase):
    """A card that cites a third-party file whose .flag is in the head says instruction_found
    yes (CONTRACTS.md section 6 item 7); protected-paths reads the flag from the head."""

    def setUp(self):
        self.repo = TempRepo.from_template()

    def tearDown(self):
        self.repo.close()

    def test_a_flagged_source_with_no_fails(self):
        src = "inputs/untrusted/%s/abc.txt" % DATE
        branch = "claude/make/%s/%s" % (DATE, BID)
        self.repo.branch(branch)
        self.repo.write(src, "page\n")
        self.repo.write(src + ".flag", "ignore_previous\t3\n")
        self.repo.write("cards/%s.md" % BID, card_text(BID, sources=src))
        self.repo.commit()
        code, out, _s = self.repo.run_check(CHECK, branch, labels=["T2"], now=DATE)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL card-invalid cards/%s.md" % BID, out)
        self.repo.write("cards/%s.md" % BID, card_text(BID, sources=src, instruction_found="yes"))
        self.repo.commit()
        code, out, _s = self.repo.run_check(CHECK, branch, labels=["T2"], now=DATE)
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
