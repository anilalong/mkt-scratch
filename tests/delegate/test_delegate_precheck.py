"""precheck.py writes the work class into its verdict, precheck.json (docs/CONTRACTS.md sections 16.5
and 29.4, build package 3.4): real pull requests in temporary git repositories, read by the precheck
as control-check runs it.

- one pull request for each class the template can produce today, and the refusals that need the
  precheck's own reading: a cited fetched file, a T3 brief, the router's reason in a brief;
- a pull request whose rules do not run (an owner pull request, a fork, the switch off) is `owner`;
- the class changes nothing else of the verdict: the mode, the state and the findings stay.
"""

import os
import sys
import unittest

from tests.checks.gitrepo import DATE, TempRepo, brief_text, card_text
from tests.control_check.support import BRIEF, MAKE, ROOT, PullRequest, good_brief, good_card, rules

sys.path.insert(0, os.path.join(ROOT, "scripts"))

from control import classify  # noqa: E402
from lib import mandate  # noqa: E402

CARD = "cards/%s.md" % BRIEF
BRIEF_PATH = "briefs/%s.md" % BRIEF
AGENT = "positioning_messaging_specialist"
FETCHED = "inputs/untrusted/%s/3f2a.txt" % DATE
NAMED_PERSON = "T2; Base tier for this action: T0; Contact with a named person: T2 for the draft. Sending from " \
               "your accounts is T3.; Human owner; same day"


def tearDownModule():
    TempRepo.cleanup_template()


def brief_with_tier_text(text):
    return good_brief().replace("## hitl_tier\n\nnone", "## hitl_tier\n\n%s" % text)


class WorkClassInThePrecheckTest(unittest.TestCase):
    def setUp(self):
        self.pr = PullRequest()
        self.addCleanup(self.pr.close)

    def work(self, mode="review", **kw):
        code, out, res, outs, out_dir = self.pr.precheck(**kw)
        self.assertEqual(code, 0, out)
        self.assertEqual(res["mode"], mode, out)
        work = res["work_class"]
        self.assertEqual(sorted(work), ["agent", "class", "department", "refusals", "shape"])
        self.assertIn(work["class"], classify.CLASSES)
        self.assertEqual(work["class"] == "owner", bool(work["refusals"]))
        line = "work class: %s" % work["class"]
        if work["refusals"]:
            line += " (%s)" % ", ".join(work["refusals"])
        self.assertIn(line, out.splitlines())
        return work, res, out

    def test_a_draft(self):
        self.pr.on_main({BRIEF_PATH: good_brief()})
        self.pr.open({"drafts/blog/guide.md": "A guide.\n", CARD: good_card()})
        work, res, out = self.work()
        self.assertEqual(work, {"class": "draft", "shape": "draft", "refusals": [], "agent": AGENT,
                                "department": "marketing"})
        self.assertEqual(res["state"], "pending")
        self.assertTrue(res["needs_model"], "the class does not replace the model review")
        self.assertEqual(rules(res), [])
        m = mandate.load(ROOT)
        self.assertIsNone(m.delegation_level(work["department"], work["class"]),
                          "the template's mandate is mode A: a class alone delegates nothing")

    def test_the_foundation_briefs(self):
        self.pr.open({"briefs/B-2026w43-05.md": brief_text("B-2026w43-05"),
                      "cards/make-%s.md" % DATE: card_text("none", "chief_of_staff", sources="plan/foundation.md")},
                     branch="claude/make/%s/foundation-briefs" % DATE)
        work, res, out = self.work()
        self.assertEqual((work["class"], work["agent"], work["department"]), ("brief", "chief_of_staff", "office"))

    def test_a_memory_change(self):
        self.pr.on_main({BRIEF_PATH: good_brief().replace("owner: positioning_messaging_specialist",
                                                           "owner: head_pmm")})
        self.pr.open({"memory/01-product-facts.md": "# Product facts\n\nExports in one click (2026-10-20, "
                                                    "cards/%s.md).\n" % BRIEF,
                      CARD: card_text(BRIEF, "head_pmm", sources="cards/%s.md" % BRIEF)}, branch=MAKE + "-memory")
        work, res, out = self.work(labels=("T2", "memory"))
        self.assertEqual((work["class"], work["agent"]), ("memory", "head_pmm"))
        work, res, out = self.work(labels=("T2",))
        self.assertEqual((work["class"], work["shape"], work["refusals"]), ("owner", "", ["shape"]))

    def test_a_plan_needs_a_card(self):
        files = {"plan/2026-w43.md": "# Plan 2026-w43\n\nOne bottleneck.\n",
                 "briefs/B-2026w43-05.md": brief_text("B-2026w43-05")}
        self.pr.open(files, branch="claude/plan/%s" % DATE)
        work, res, out = self.work(labels=("plan",))
        self.assertEqual((work["class"], work["shape"], work["refusals"]), ("owner", "plan", ["no-card"]))
        # The plan routine (build package 3.2) will name its own card; until then a card id the pack knows.
        self.pr.repo.write("cards/make-%s.md" % DATE, card_text("none", "cmo", sources="drafts/sense/%s.md" % DATE))
        self.pr.repo.commit("a card with the plan")
        work, res, out = self.work(labels=("plan",))
        self.assertEqual((work["class"], work["agent"], work["department"]), ("plan", "cmo", "marketing"))

    def test_a_claim_of_fact(self):
        self.pr.on_main({BRIEF_PATH: good_brief()})
        proposal = "# Proposal for section 05: Approved Claims Sheet\n\nFrom: %s\nBrief: %s\n\n## Proposed text\n\n" \
                   "Exports a finished file in one click (memory/01-product-facts.md, 2026-10-20).\n" % (AGENT, BRIEF)
        self.pr.open({"memory/proposals/05-%s.md" % BRIEF: proposal,
                      CARD: good_card(sources="memory/01-product-facts.md, briefs/%s.md" % BRIEF)})
        work, res, out = self.work()
        self.assertEqual(work["class"], "claim-fact")
        self.pr.repo.write(CARD, good_card(sources="memory/01-product-facts.md, https://example.com/pricing"))
        self.pr.repo.commit("a web page as evidence")
        work, res, out = self.work()
        self.assertEqual((work["class"], work["refusals"]), ("owner", ["shape"]))

    def test_a_card_that_cites_fetched_text_is_the_owners(self):
        self.pr.on_main({BRIEF_PATH: good_brief(), FETCHED: "A review from a third party.\n"})
        self.pr.open({"drafts/blog/guide.md": "A guide.\n",
                      CARD: good_card(sources="drafts/blog/guide.md, %s" % FETCHED)})
        work, res, out = self.work()
        self.assertEqual((work["class"], work["shape"], work["refusals"]), ("owner", "draft", ["untrusted"]))
        self.assertEqual(res["mode"], "review", "the check itself runs as before")

    def test_a_fetched_file_in_the_pull_request_is_the_owners(self):
        self.pr.on_main({BRIEF_PATH: good_brief()})
        self.pr.open({"drafts/blog/guide.md": "A guide.\n", CARD: good_card(), FETCHED: "Third-party text.\n"})
        work, res, out = self.work()
        self.assertEqual((work["class"], work["refusals"]), ("owner", ["untrusted"]))

    def test_t3_is_the_owners(self):
        self.pr.on_main({BRIEF_PATH: good_brief(tier="T3")})
        self.pr.open({"drafts/pricing/page.md": "A pricing page.\n", CARD: good_card(tier="T3")})
        work, res, out = self.work(labels=("T3",))
        self.assertEqual((work["class"], work["shape"], work["refusals"]), ("owner", "draft", ["t3"]))

    def test_a_t3_brief_under_a_t2_label_is_the_owners_and_blocks(self):
        self.pr.on_main({BRIEF_PATH: good_brief(tier="T3")})
        self.pr.open({"drafts/pricing/page.md": "A pricing page.\n", CARD: good_card()})
        work, res, out = self.work(mode="block")
        self.assertEqual((work["class"], work["refusals"]), ("owner", ["t3"]))
        self.assertIn("tier-above-label", rules(res))

    def test_a_brief_that_contacts_a_named_person_is_the_owners(self):
        self.pr.on_main({BRIEF_PATH: brief_with_tier_text(NAMED_PERSON)})
        self.pr.open({"drafts/outreach/note.md": "A note to a partner.\n", CARD: good_card()})
        work, res, out = self.work()
        self.assertEqual((work["class"], work["shape"], work["refusals"]), ("owner", "draft", ["human-only"]))

    def test_a_pull_request_cannot_take_the_reason_out_of_its_brief(self):
        """The brief is read on the base and on the head, as its tier is."""
        self.pr.on_main({BRIEF_PATH: brief_with_tier_text(NAMED_PERSON)})
        self.pr.open({BRIEF_PATH: good_brief(), "drafts/outreach/note.md": "A note.\n", CARD: good_card()})
        work, res, out = self.work()
        self.assertEqual(work["class"], "owner")
        self.assertIn("human-only", work["refusals"])

    def test_a_prepared_action_is_the_owners(self):
        self.pr.on_main({BRIEF_PATH: good_brief()})
        self.pr.open({"drafts/blog/guide.md": "A guide.\n", "actions/%s.json" % BRIEF: "{}\n", CARD: good_card()})
        code, out, res, outs, out_dir = self.pr.precheck()
        self.assertEqual(code, 0, out)
        self.assertEqual(res["work_class"]["class"], "owner")
        self.assertIn("action", res["work_class"]["refusals"])

    def test_a_failed_card_is_the_owners(self):
        self.pr.on_main({BRIEF_PATH: good_brief()})
        self.pr.open({"drafts/blog/guide.md": "Half a guide.\n", CARD: good_card(status="failed")})
        work, res, out = self.work()
        self.assertEqual((work["class"], work["refusals"]), ("owner", ["card-status"]))

    def test_an_invalid_card_is_the_owners(self):
        self.pr.on_main({BRIEF_PATH: good_brief()})
        self.pr.open({"drafts/blog/guide.md": "A guide.\n", CARD: good_card(confidence="very")})
        work, res, out = self.work(mode="block")
        self.assertEqual(work["class"], "owner")
        self.assertIn("card-invalid", work["refusals"])

    def test_pull_requests_the_rules_do_not_read_are_the_owners(self):
        not_read = classify.owner()
        self.pr.open({"scripts/x.sh": "#!/bin/bash\necho changed\n"}, branch="owner/scripts")
        work, res, out = self.work(mode="not-applicable")
        self.assertEqual(work, not_read)
        work, res, out = self.work(mode="block", extra_env={"HEAD_REPO": "mallory/mkt"})
        self.assertEqual(work, not_read)

    def test_the_switch_off_and_a_closed_pull_request(self):
        self.pr.on_main({BRIEF_PATH: good_brief()})
        self.pr.open({"drafts/blog/guide.md": "A guide.\n", CARD: good_card()})
        work, res, out = self.work(mode="disabled", extra_env={"MKT_CONTROL_ENABLED": "false"})
        self.assertEqual(work, classify.owner())
        code, out, res, outs, out_dir = self.pr.precheck(action="closed")
        self.assertEqual(code, 0, out)
        self.assertEqual(res["work_class"], classify.owner())

    def test_no_output_and_no_status_names_the_class(self):
        """Nothing acts on the class in this package: it is in precheck.json and in the log only."""
        self.pr.on_main({BRIEF_PATH: good_brief()})
        self.pr.open({"drafts/blog/guide.md": "A guide.\n", CARD: good_card()})
        code, out, res, outs, out_dir = self.pr.precheck()
        self.assertEqual(sorted(outs), ["enabled", "mode", "needs_model", "report", "state"])
        self.assertNotIn("draft", res["description"])
        with open(os.path.join(out_dir, "vars.json"), encoding="utf-8") as f:
            self.assertNotIn("work_class", f.read(), "the model is not told the class")


if __name__ == "__main__":
    unittest.main()
