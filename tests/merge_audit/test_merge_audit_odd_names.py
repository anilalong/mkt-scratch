"""merge_audit.py rule 4 (owner-only paths on every merged pull request) and file names that hold a line break (review
finding M1, its dependency: "the new owner-path rule on merged PRs").

The rule classifies each changed file with lib.paths.classify and pages for the sensitive ones. Two things went wrong with
a name that holds a line feed or a carriage return: ** did not match it (so .github/workflows/pwn<LF>.yml was not
sensitive and went to the daily digest, not to a page), and a name in an open folder (drafts/a<CR>b.md) stayed "always".
The classes make an odd name owner and the glob matches a line break. The page never names such a path (it counts it).
"""

from tests.control_lib.fakes import FakeGh
from tests.merge_audit import support as s
from tests.merge_audit.test_merge_audit_m1 import PATHS_TITLE, Case

OWNER_PATHS_FINDING = ["owner-paths"]


class OddNamesTest(Case):
    def mine(self, **kw):
        return s.pr(author=s.OWNER, branch="owner/x", **kw)

    def test_a_workflow_with_a_line_feed_pages_on_your_own_merge(self):
        files = [s.changed(".github/workflows/pwn\n.yml", "added")]
        with FakeGh(s.routes(pull=self.mine(), files=files), {}) as fake:
            res, code = self.audit(fake)
            body = self.only_page(fake)
        self.assertEqual((code, res["findings"]), (0, OWNER_PATHS_FINDING))
        self.assertEqual(body["title"], PATHS_TITLE)
        self.assertIn("changed 1 owner-only path.", body["body"])
        self.assertIn("1 more owner-only path (not named here", body["body"])
        self.assertNotIn("pwn", body["body"])

    def test_open_folder_names_that_are_odd_count_as_owner_paths(self):
        # Only the sensitive paths page; the others go to the day's digest. Both count the odd names and name none.
        files = [s.changed("drafts/a\rb.md"), s.changed("drafts/a\u2028b.md"), s.changed("cards/B-2026w43-01.md\n"),
                 s.changed("drafts/ok.md"), s.changed("scripts/lib/x\u2029.py")]
        with FakeGh(s.routes(pull=self.mine(), files=files), {}) as fake:
            res, code = self.audit(fake)
            body = self.only_page(fake)
            digest = [c for c in fake.calls() if c["method"] == "POST" and c["path"].endswith("/comments")]
        self.assertEqual((code, res["findings"]), (0, OWNER_PATHS_FINDING))
        self.assertIn("changed 1 owner-only path.", body["body"])
        self.assertEqual(len(digest), 1)
        self.assertIn("changed 3 owner-only paths outside the paths that page", digest[0]["body"]["body"])
        self.assertIn("3 more, not named here", digest[0]["body"]["body"])
        for text in (body["body"], digest[0]["body"]["body"]):
            self.assertNotIn("ok.md", text)
            for ch in "\r\u2028\u2029":
                self.assertNotIn(ch, text)

    def test_an_agent_merge_of_an_odd_name_is_an_incident(self):
        # An approved machine-account pull request that adds drafts/a<LF>b.md: before the fix a plain draft, no page.
        files = [s.changed("drafts/a\nb.md", "added")]
        with FakeGh(s.routes(pull=s.pr(), reviews=[s.review()], files=files), {}) as fake:
            res, code = self.audit(fake)
            body = self.only_page(fake)
        self.assertEqual(res["findings"], ["agent-owner-paths"])
        self.assertEqual(body["title"], "page: PR #2 merged owner-only paths that only you change")
        self.assertIn("Treat it as an incident", body["body"])

    def test_a_renamed_file_whose_old_name_is_odd_counts(self):
        files = [s.changed("drafts/moved.md", "renamed", previous="drafts/old\r.md")]
        with FakeGh(s.routes(pull=s.pr(), reviews=[s.review()], files=files), {}) as fake:
            res, _ = self.audit(fake)
        self.assertEqual(res["findings"], ["agent-owner-paths"])

    def test_plain_drafts_still_do_not_page(self):
        files = [s.changed("drafts/Zaż\xf3łć.md"), s.changed("drafts/ok.md")]
        with FakeGh(s.routes(pull=s.pr(), reviews=[s.review()], files=files), {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual(s.posts(fake), [])
        self.assertEqual((code, res["result"]), (0, "approved"))
