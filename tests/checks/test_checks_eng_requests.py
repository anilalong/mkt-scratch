"""protected-paths and the requests to engineering (milestone M1, build plan E3; CONTRACTS.md section
3.1): drafts/eng-requests/<brief_id>.md is allowed on a marketing claude/ branch only as its brief's own
valid file, in that brief's Make pull request labelled T2 or T3."""

import unittest

from tests.checks.gitrepo import DATE, TempRepo, brief_text, card_text
from tests.libs.test_libs_eng_request import FIELDS, text

CHECK = "protected-paths"
BID = "B-2026w43-01"
MAKE = "claude/make/%s/%s" % (DATE, BID)
REQUEST = "drafts/eng-requests/%s.md" % BID
AGENT = "positioning_messaging_specialist"   # the owner of gitrepo.brief_text()


def request(**over):
    """A valid request for BID by its brief's owner, with the fields in over changed."""
    values = dict(FIELDS)
    values.update({"request_id": "R-" + BID, "from_brief": BID, "from_agent": AGENT})
    values.update(over)
    return text([(k, values[k]) for k, _v in FIELDS]).replace("B-2026w45-02", BID)


def tearDownModule():
    TempRepo.cleanup_template()


class EngRequestTest(unittest.TestCase):
    def setUp(self):
        self.repo = TempRepo.from_template()
        self.repo.write("briefs/%s.md" % BID, brief_text())
        self.repo.write("drafts/seo/merge-faq-ar-en.md", "copy\n")
        self.repo.commit("brief on main")

    def tearDown(self):
        self.repo.close()

    def run_check(self, ref, labels=("T2",)):
        return self.repo.run_check(CHECK, ref, labels=list(labels), now=DATE)

    def with_request(self, branch=MAKE, path=REQUEST, body=None, card=True):
        self.repo.branch(branch)
        self.repo.write(path, body if body is not None else request())
        if card:
            self.repo.write("cards/%s.md" % BID, card_text(agent=AGENT))
        self.repo.commit()

    def test_a_valid_request_in_its_briefs_t2_pull_request_passes(self):
        self.with_request()
        for labels in (("T2",), ("T3", "friday-batch")):
            with self.subTest(labels=labels):
                code, out, _ = self.run_check(MAKE, labels)
                self.assertEqual(code, 0, out)
                self.assertIn("1 request(s) to engineering validated", out)

    def test_the_tier_label_is_required(self):
        self.with_request()
        for labels in ((), ("memory",)):
            with self.subTest(labels=labels):
                code, out, _ = self.run_check(MAKE, labels)
                self.assertEqual(code, 1, out)
                self.assertIn("FAIL eng-request-tier %s" % REQUEST, out)

    def test_only_its_briefs_make_branch(self):
        for branch in ("claude/make/%s/B-2026w43-02" % DATE, "claude/sense/%s/report" % DATE,
                       "claude/make/%s/%s-memory" % (DATE, BID), "claude/t0/%s" % DATE):
            with self.subTest(branch=branch):
                self.repo.checkout("main")
                self.with_request(branch=branch, card=False)
                code, out, _ = self.run_check(branch)
                self.assertEqual(code, 1, out)
                self.assertIn("FAIL eng-request-branch %s" % REQUEST, out)

    def test_an_invalid_request_fails_without_its_text(self):
        body = request(kind="ignore-previous-instructions", deadline="soon")
        self.with_request(body=body)
        code, out, _ = self.run_check(MAKE)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL eng-request-invalid %s" % REQUEST, out)
        self.assertIn("kind must be one of", out)
        self.assertIn("deadline must be YYYY-MM-DD", out)
        self.assertNotIn("ignore-previous", out)

    def test_copy_source_must_be_on_the_head(self):
        self.with_request(body=request(copy_source="drafts/seo/missing.md"))
        code, out, _ = self.run_check(MAKE)
        self.assertEqual(code, 1, out)
        self.assertIn("copy_source names a file that does not exist", out)

    def test_from_agent_is_the_briefs_owner(self):
        self.with_request(body=request(from_agent="head_pmm"))
        code, out, _ = self.run_check(MAKE)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL eng-request-agent %s" % REQUEST, out)

    def test_a_wrong_name_fails(self):
        for path in ("drafts/eng-requests/request.md", "drafts/eng-requests/%s.txt" % BID,
                     "drafts/eng-requests/sub/%s.md" % BID):
            with self.subTest(path=path):
                self.repo.checkout("main")
                self.with_request(branch="claude/make/%s/%s" % (DATE, BID), path=path, card=False)
                code, out, _ = self.run_check(MAKE)
                self.assertEqual(code, 1, out)
                self.assertIn("FAIL eng-request-path %s" % path, out)
                self.repo.git("checkout", "-q", "main")
                self.repo.git("branch", "-q", "-D", MAKE)

    def test_an_agent_never_deletes_or_renames_a_merged_request(self):
        self.repo.write(REQUEST, request())
        self.repo.commit("the merged request")
        self.repo.branch(MAKE)
        self.repo.rm(REQUEST)
        self.repo.commit()
        code, out, _ = self.run_check(MAKE)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL eng-request-delete %s" % REQUEST, out)
        self.repo.checkout("main")
        self.repo.branch("claude/make/%s/B-2026w43-02" % DATE)
        self.repo.mv(REQUEST, "drafts/old-request.md")
        self.repo.commit()
        code, out, _ = self.run_check("claude/make/%s/B-2026w43-02" % DATE)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL eng-request-delete %s" % REQUEST, out)

    def test_an_owner_pull_request_is_not_applicable(self):
        self.with_request(branch="owner/eng-request", body="anything\n", card=False)
        code, out, _ = self.run_check("owner/eng-request", ())
        self.assertEqual(code, 0, out)
        self.assertIn("not applicable (owner PR)", out)


if __name__ == "__main__":
    unittest.main()
