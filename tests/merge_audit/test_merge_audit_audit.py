"""scripts/control/merge_audit.py against the fake gh (tests/control_lib/fakes.py): which merges page,
what the page says, the dedupe, the cannot-run page, and the CLI as the workflow step runs it."""

import json
import os
import subprocess
import tempfile
import unittest

from tests.control_lib.fakes import FakeGh
from tests.merge_audit import support as s

from control import merge_audit  # noqa: E402


class AuditTest(unittest.TestCase):
    def audit(self, fake, **extra):
        with fake.patched():
            return merge_audit.run(s.N, env=s.env(**extra))

    def page_of(self, fake):
        made = s.posts(fake)
        self.assertEqual(len(made), 1, "exactly one page")
        return made[0]["body"]

    # -- the cases of the incident

    def test_a_bot_pr_with_your_submitted_approval_on_the_head_pages_nothing(self):
        with FakeGh(s.routes(reviews=[s.review()]), {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual(s.posts(fake), [])
            self.assertEqual(s.reads(fake, "/issues"), [], "no page lookup when nothing pages")
        self.assertEqual((code, res["result"], res["reason"]), (0, "approved", "approved"))

    def test_a_bot_pr_merged_with_no_review_pages_once(self):
        with FakeGh(s.routes(reviews=[]), {}) as fake:
            res, code = self.audit(fake)
            body = self.page_of(fake)
        self.assertEqual((code, res["result"], res["reason"]), (0, "paged", "no-review"))
        self.assertEqual(body["title"], "page: machine-account PR #2 merged without your approval")
        self.assertEqual(body["labels"], ["page"])
        self.assertEqual(body["assignees"], [s.OWNER])
        text = body["body"]
        self.assertTrue(text.startswith("@%s " % s.OWNER))
        for needle in ("- Author: `%s`, the machine account (`MKT_BOT_LOGIN`)" % s.BOT,
                       "- Merged by: `%s`" % s.OWNER,
                       "- Merged at: %s" % s.MERGED_AT,
                       "- Merge commit: `%s`" % s.MERGE,
                       "- Head commit: `%s`" % s.HEAD,
                       "there is no submitted review by you",
                       "the review rule of the `main` ruleset was bypassed",
                       "1. Read the diff: https://github.com/%s/pull/2/files" % s.SLUG,
                       "open an owner PR from a branch of your own that reverts it",
                       "Never tick the bypass box on a machine-account PR",
                       "Run: https://github.com/%s/actions/runs/4242" % s.SLUG,
                       merge_audit.MARKER):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)
        self.assertEqual(res["pages"], [{"title": body["title"], "number": 900, "reused": False}])
        self.assertEqual((res["findings"], body["body"].count("@")), (["unapproved"], 1))

    def test_an_approval_on_an_older_commit_pages(self):
        with FakeGh(s.routes(reviews=[s.review(commit=s.OLDER)]), {}) as fake:
            res, code = self.audit(fake)
            text = self.page_of(fake)["body"]
        self.assertEqual((code, res["result"], res["reason"]), (0, "paged", "older-commit"))
        self.assertIn("your approval was on commit `bbbbbbb`, not on the merged head `aaaaaaa`", text)

    def test_a_pending_review_only_pages(self):
        pending = s.review(state="PENDING", submitted=None)
        with FakeGh(s.routes(reviews=[pending]), {}) as fake:
            res, code = self.audit(fake)
            text = self.page_of(fake)["body"]
        self.assertEqual((code, res["result"], res["reason"]), (0, "paged", "pending-only"))
        self.assertIn("a draft that was never submitted counts for nothing", text)

    def test_your_own_pr_is_never_audited_for_your_approval(self):
        for author in (s.OWNER, s.OWNER.upper()):
            for branch in ("owner/ruleset-test-b", "claude/ruleset-test"):
                with self.subTest(author=author, branch=branch), \
                        FakeGh(s.routes(pull=s.pr(author=author, branch=branch)), {}) as fake:
                    res, code = self.audit(fake)
                    self.assertEqual((code, res["result"], res["reason"], res["findings"]), (0, "owner", None, []))
                    self.assertEqual(len(s.reads(fake, "/pulls/2/reviews")), 1, "read for rule 3 only")
                    self.assertEqual(s.posts(fake), [])
                    self.assertEqual(s.reads(fake, "/issues"), [])

    def test_a_rerun_reuses_the_page_open_or_closed(self):
        title = merge_audit.page_title(s.N)
        for state in ("open", "closed"):
            with self.subTest(state=state), \
                    FakeGh(s.routes(reviews=[], issues=[s.issue("another page", 39), s.issue(title, 77, state)]),
                           {}) as fake:
                res, code = self.audit(fake)
                self.assertEqual(s.posts(fake), [])
                lookups = s.reads(fake, "/issues")
                self.assertEqual(len(lookups), 1)
                self.assertIn("state=all", lookups[0]["path"])
                self.assertIn("since=2026-10-19T20%3A03%3A30Z", lookups[0]["path"])
            self.assertEqual((code, res["result"], res["pages"]), (0, "paged", [{"title": title, "number": 77,
                                                                                 "reused": True}]))

    def test_a_second_run_against_the_same_github_opens_nothing_more(self):
        title = merge_audit.page_title(s.N)
        with FakeGh(s.routes(reviews=[]), {}) as fake:
            self.audit(fake)
            self.assertEqual(len(s.posts(fake)), 1)
            # GitHub now lists the page the first run opened.
            fake.set(s.routes(reviews=[], issues=[s.issue(title, 900)]))
            res, code = self.audit(fake)
            self.assertEqual(s.posts(fake), [])
        self.assertTrue(res["pages"][0]["reused"])

    def test_without_mkt_bot_login_the_audit_cannot_run_and_pages_once(self):
        for value, title in ((None, "page: merge audit cannot run: MKT_BOT_LOGIN is not set"),
                             ("", "page: merge audit cannot run: MKT_BOT_LOGIN is not set"),
                             ("   ", "page: merge audit cannot run: MKT_BOT_LOGIN is not set"),
                             ("mkt-control[bot]", "page: merge audit cannot run: MKT_BOT_LOGIN is not a GitHub login"),
                             ("::warning::x", "page: merge audit cannot run: MKT_BOT_LOGIN is not a GitHub login")):
            with self.subTest(value=value), FakeGh(s.routes(reviews=[]), {}) as fake:
                res, code = self.audit(fake, MKT_BOT_LOGIN=value)
                body = self.page_of(fake)
                self.assertEqual(s.reads(fake, "/pulls/2"), [], "fail closed: no pull request read")
                lookups = s.reads(fake, "/issues")
                self.assertEqual(len(lookups), 1)
                self.assertIn("state=open", lookups[0]["path"])
                self.assertIn("labels=page", lookups[0]["path"])
            self.assertEqual((code, res["result"]), (1, "cannot-run"))
            self.assertEqual(body["title"], title)
            self.assertEqual((body["labels"], body["assignees"]), (["page"], [s.OWNER]))
            text = body["body"]
            self.assertTrue(text.startswith("@%s " % s.OWNER))
            self.assertIn("could not audit the merge of pull request #2", text)
            self.assertIn("re-run the red merge-audit runs", text)
            self.assertIn("COMPAT.md row D2", text)
            if value and value.strip():
                self.assertNotIn(value.strip(), text, "the value is never written")
        # Once: while the page is open, a second unaudited merge opens nothing more.
        title = merge_audit.cannot_run_title("MKT_BOT_LOGIN", "missing")
        with FakeGh(s.routes(reviews=[], issues=[s.issue(title, 55)]), {}) as fake:
            res, code = self.audit(fake, MKT_BOT_LOGIN=None)
            self.assertEqual(s.posts(fake), [])
        self.assertEqual((code, res["pages"]), (1, [{"title": title, "number": 55, "reused": True}]))

    # -- the rules around them

    def test_a_claude_branch_by_another_author_is_audited_and_other_branches_are_not(self):
        with FakeGh(s.routes(pull=s.pr(author="someone-else", branch="claude/make/2026-10-20/x"), reviews=[]),
                    {}) as fake:
            res, code = self.audit(fake)
            text = self.page_of(fake)["body"]
        self.assertEqual((code, res["result"]), (0, "paged"))
        self.assertIn("- Author: `someone-else`, from a `claude/` branch", text)
        with FakeGh(s.routes(pull=s.pr(author="someone-else", branch="feature/x")), {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual((code, res["result"], res["reason"]), (0, "not-machine", None))
            self.assertEqual(len(s.reads(fake, "/pulls/2/reviews")), 1, "read for rule 3 only")
            self.assertEqual(s.posts(fake), [])

    def test_the_bot_is_matched_on_any_branch_and_any_case(self):
        with FakeGh(s.routes(pull=s.pr(author=s.BOT.upper(), branch="feature/x"), reviews=[]), {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual(len(s.posts(fake)), 1)
        self.assertEqual(res["result"], "paged")
        with FakeGh(s.routes(reviews=[s.review(user=s.OWNER.upper())]), {}) as fake:
            res, code = self.audit(fake)
        self.assertEqual(res["result"], "approved", "the reviewer's login compares without case")

    def test_only_your_newest_decisive_review_before_the_merge_counts(self):
        cases = [
            ([s.review(submitted=s.AFTER)], "after-merge"),
            ([s.review(submitted=s.MERGED_AT)], "after-merge"),
            ([s.review(user="someone-else")], "no-review"),
            ([s.review(state="COMMENTED")], "no-review"),
            ([s.review(state="DISMISSED")], "not-approved"),
            ([s.review(rid=1), s.review(state="CHANGES_REQUESTED", submitted="2026-10-19T20:00:00Z", rid=2)],
             "not-approved"),
            ([s.review(commit=s.OLDER, submitted="2026-10-19T19:00:00Z", rid=1),
              s.review(state="DISMISSED", commit=s.OLDER, submitted="2026-10-19T19:30:00Z", rid=2)], "not-approved"),
        ]
        for reviews, reason in cases:
            with self.subTest(reason=reason, reviews=[r["state"] for r in reviews]), \
                    FakeGh(s.routes(reviews=reviews), {}) as fake:
                res, code = self.audit(fake)
                self.assertEqual((code, res["result"], res["reason"]), (0, "paged", reason))
                self.assertEqual(len(s.posts(fake)), 1)
        passing = [
            [s.review(state="CHANGES_REQUESTED", submitted="2026-10-19T19:00:00Z", rid=1), s.review(rid=2)],
            [s.review(commit=s.OLDER, state="DISMISSED", submitted="2026-10-19T19:00:00Z", rid=1), s.review(rid=2),
             s.review(state="COMMENTED", submitted="2026-10-19T20:01:00Z", rid=3)],
            [s.review(rid=1), s.review(state="CHANGES_REQUESTED", submitted=s.AFTER, rid=2)],
        ]
        for reviews in passing:
            with self.subTest(reviews=[r["state"] for r in reviews]), FakeGh(s.routes(reviews=reviews), {}) as fake:
                res, code = self.audit(fake)
                self.assertEqual((code, res["result"]), (0, "approved"))
                self.assertEqual(s.posts(fake), [])

    def test_without_mkt_owner_login_the_approver_is_the_repository_owner(self):
        # Milestone M1: a merge by anyone but you pages (rule 2), so here the repository owner merges.
        pull = s.pr(merged_by=s.REPO_OWNER)
        with FakeGh(s.routes(pull=pull, reviews=[s.review(user=s.REPO_OWNER)]), {}) as fake:
            res, code = self.audit(fake, MKT_OWNER_LOGIN=None)
        self.assertEqual((code, res["result"]), (0, "approved"))
        with FakeGh(s.routes(pull=pull, reviews=[s.review()]), {}) as fake:
            res, code = self.audit(fake, MKT_OWNER_LOGIN="")
            body = self.page_of(fake)
        self.assertEqual((code, res["result"]), (0, "paged"), "an approval by another login is not yours")
        self.assertEqual(body["assignees"], [s.REPO_OWNER])
        self.assertTrue(body["body"].startswith("@%s " % s.REPO_OWNER))

    def test_a_malformed_mkt_owner_login_cannot_run(self):
        with FakeGh(s.routes(reviews=[s.review()]), {}) as fake:
            res, code = self.audit(fake, MKT_OWNER_LOGIN="owner login")
            body = self.page_of(fake)
            self.assertEqual(s.reads(fake, "/pulls/2"), [])
        self.assertEqual((code, res["result"]), (1, "cannot-run"))
        self.assertEqual(body["title"], "page: merge audit cannot run: MKT_OWNER_LOGIN is not a GitHub login")
        self.assertEqual(body["assignees"], [s.REPO_OWNER])
        self.assertIn("to your GitHub login", body["body"])

    def test_the_page_holds_no_text_the_author_wrote(self):
        pull = s.pr(branch=s.PLANTED_BRANCH)
        with FakeGh(s.routes(pull=pull, reviews=[s.review(commit=s.OLDER)]), {}) as fake:
            res, code = self.audit(fake)
            body = self.page_of(fake)
        self.assertEqual(code, 0, res)
        for planted in (s.PLANTED_TITLE, s.PLANTED_BODY, "jane.doe", "someone-else", s.PLANTED_BRANCH, "ignore"):
            with self.subTest(planted=planted):
                self.assertNotIn(planted, body["title"] + body["body"])
        self.assertEqual(body["body"].count("@"), 1, "one mention: you")

    def test_nothing_to_audit_when_not_merged_or_not_into_main(self):
        for pull, result in ((s.pr(merged=False), "not-merged"), (s.pr(base="live/dryrun-noop"), "not-main")):
            with self.subTest(result=result), FakeGh(s.routes(pull=pull), {}) as fake:
                res, code = self.audit(fake)
                self.assertEqual((code, res["result"]), (0, result))
                self.assertEqual(s.posts(fake), [])

    def test_an_assignee_github_refuses_still_pages(self):
        with FakeGh(s.routes(reviews=[], create_status=422), {}) as fake:
            res, code = self.audit(fake)
            made = s.posts(fake)
        self.assertEqual(code, 0, res)
        self.assertEqual([("assignees" in m["body"]) for m in made], [True, False])
        self.assertEqual(res["pages"][0]["number"], 901)
        self.assertTrue(made[1]["body"]["body"].startswith("@%s " % s.OWNER), "the mention still notifies")

    def test_github_errors_are_exit_2(self):
        broken = [{"method": "GET", "path": s.R + "/pulls/2", "status": 500, "body": {"message": "boom"}}]
        with FakeGh(broken, {}) as fake:
            res, code = self.audit(fake)
        self.assertEqual((code, res["result"]), (2, None))
        self.assertIn("cannot read pull request #2", res["errors"][0])
        no_head = s.pr(head=None)
        with FakeGh(s.routes(pull=no_head), {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual(s.posts(fake), [])
        self.assertEqual(code, 2)
        routes = s.routes(reviews=[])
        routes[3] = {"method": "POST", "path": s.R + "/issues", "status": 500, "body": {"message": "down"}}
        with FakeGh(routes, {}) as fake:
            res, code = self.audit(fake)
        self.assertEqual((code, res["result"]), (2, "paged"))
        self.assertIn("page not opened", res["errors"][-1])


class MachineAccountTest(unittest.TestCase):
    """Rules 2 and 3 (COMPAT.md row D71): the machine account never merges and never reviews. They apply
    to every pull request into main, yours included, whoever merged it."""

    def audit(self, fake, **extra):
        with fake.patched():
            return merge_audit.run(s.N, env=s.env(**extra))

    def bot_review(self, state="APPROVED", submitted=s.BOT_REVIEWED, commit=s.HEAD, rid=7, user=s.BOT):
        return s.review(state=state, user=user, commit=commit, submitted=submitted, rid=rid)

    def assert_machine_page(self, body, title):
        self.assertEqual(body["title"], title)
        self.assertEqual((body["labels"], body["assignees"]), (["page"], [s.OWNER]))
        text = body["body"]
        self.assertTrue(text.startswith("@%s " % s.OWNER))
        self.assertEqual(text.count("@"), 1, "one mention: you")
        for needle in ("- Merged at: ", "- Merge commit: `%s`" % s.MERGE, "- Head commit: `%s`" % s.HEAD,
                       "Agents propose; only you approve and merge.",
                       "If you did it yourself from a browser window signed in as the machine account: sign out "
                       "of the machine account in that window",
                       "Sign in as the machine account only for the Day 0 tests.",
                       "If you did not: rotate the machine account's password, revoke its sessions and tokens, and "
                       "examine its security log.",
                       "What to do with the merged change:",
                       "1. Read the diff: https://github.com/%s/pull/2/files" % s.SLUG,
                       "2. If anything in it is wrong, open an owner PR from a branch of your own that reverts it",
                       "`scripts/owner_merge.sh <n>`",
                       "Run: https://github.com/%s/actions/runs/4242" % s.SLUG,
                       merge_audit.MARKER):
            with self.subTest(title=title, needle=needle):
                self.assertIn(needle, text)
        return text

    # -- incident 2 and the two rules on their own

    def test_incident_2_your_pr_approved_and_merged_by_the_machine_account_pages_twice(self):
        with FakeGh(s.routes(pull=s.incident(), reviews=[self.bot_review()]), {}) as fake:
            res, code = self.audit(fake)
            made = s.posts(fake)
            self.assertEqual(len(s.reads(fake, "/issues")), 1, "one page lookup for both rules")
        self.assertEqual((code, res["result"], res["reason"]), (0, "paged", None))
        self.assertEqual(res["findings"], ["machine-merged", "machine-reviewed"])
        self.assertEqual([m["body"]["title"] for m in made], [s.MERGED_TITLE, s.REVIEWED_TITLE])
        self.assertEqual(res["pages"], [{"title": s.MERGED_TITLE, "number": 900, "reused": False},
                                        {"title": s.REVIEWED_TITLE, "number": 901, "reused": False}])
        merged = self.assert_machine_page(made[0]["body"], s.MERGED_TITLE)
        self.assertIn("@%s Pull request #2 was merged into `main` by the machine account." % s.OWNER, merged)
        self.assertIn("- Author: `%s` (you)" % s.OWNER, merged)
        self.assertIn("- Merged by: `%s`, the machine account (`MKT_BOT_LOGIN`)" % s.BOT, merged)
        self.assertIn("- Merged at: %s" % s.BOT_MERGED, merged)
        self.assertIn("the machine account merged a pull request", merged)
        self.assertNotIn("Review by the machine account", merged)
        reviewed = self.assert_machine_page(made[1]["body"], s.REVIEWED_TITLE)
        self.assertIn("- Review by the machine account: `APPROVED` at %s on commit `%s`" % (s.BOT_REVIEWED, s.HEAD),
                      reviewed)
        self.assertIn("the machine account approved or requested changes on a pull request", reviewed)
        self.assertIn("you are its only code owner, and GitHub counts the machine account's approval as the "
                      "required review (COMPAT.md row D71)", reviewed)

    def test_the_machine_account_merging_your_pr_pages(self):
        with FakeGh(s.routes(pull=s.pr(author=s.OWNER, branch="owner/x", merged_by=s.BOT), reviews=[]), {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual(s.titles(fake), [s.MERGED_TITLE])
        self.assertEqual((code, res["result"], res["findings"]), (0, "paged", ["machine-merged"]))

    def test_the_machine_account_approving_your_pr_that_you_merged_pages(self):
        with FakeGh(s.routes(pull=s.pr(author=s.OWNER, branch="owner/x"), reviews=[self.bot_review()]),
                    {}) as fake:
            res, code = self.audit(fake)
            made = s.posts(fake)
        self.assertEqual((code, res["result"], res["findings"]), (0, "paged", ["machine-reviewed"]))
        self.assertEqual(len(made), 1)
        text = self.assert_machine_page(made[0]["body"], s.REVIEWED_TITLE)
        self.assertIn("- Merged by: `%s` (you)" % s.OWNER, text)
        self.assertIn("@%s The machine account reviewed pull request #2, which was merged into `main`." % s.OWNER,
                      text)

    def test_the_machine_account_merging_its_own_pr_you_approved_pages(self):
        with FakeGh(s.routes(pull=s.pr(merged_by=s.BOT), reviews=[s.review()]), {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual(s.titles(fake), [s.MERGED_TITLE])
        self.assertEqual((code, res["result"], res["reason"], res["findings"]),
                         (0, "paged", "approved", ["machine-merged"]))

    def test_a_machine_approval_of_its_own_pr_pages_though_github_forbids_it(self):
        with FakeGh(s.routes(reviews=[self.bot_review()]), {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual(s.titles(fake), [merge_audit.page_title(s.N), s.REVIEWED_TITLE])
        self.assertEqual((code, res["reason"], res["findings"]), (0, "no-review", ["unapproved", "machine-reviewed"]))
        with FakeGh(s.routes(reviews=[self.bot_review(submitted="2026-10-19T19:00:00Z", rid=1), s.review(rid=2)]),
                    {}) as fake:
            res, code = self.audit(fake)
            made = s.posts(fake)
        self.assertEqual((code, res["result"], res["reason"], res["findings"]),
                         (0, "paged", "approved", ["machine-reviewed"]))
        text = made[0]["body"]["body"]
        self.assertIn("- Author: `%s`, the machine account (`MKT_BOT_LOGIN`)" % s.BOT, text)
        self.assertNotIn("only code owner", text, "that note is for your own pull requests")

    def test_which_machine_reviews_page(self):
        cases = [("CHANGES_REQUESTED", s.BOT_REVIEWED), ("DISMISSED", s.BOT_REVIEWED), ("APPROVED", s.AFTER),
                 ("APPROVED", s.MERGED_AT)]
        for state, submitted in cases:
            with self.subTest(state=state, submitted=submitted), \
                    FakeGh(s.routes(pull=s.pr(author=s.OWNER), reviews=[self.bot_review(state, submitted)]),
                           {}) as fake:
                res, code = self.audit(fake)
                made = s.posts(fake)
                self.assertEqual((code, res["findings"]), (0, ["machine-reviewed"]))
                self.assertIn("- Review by the machine account: `%s` at %s" % (state, submitted),
                              made[0]["body"]["body"])
                self.assertNotIn("only code owner", made[0]["body"]["body"],
                                 "only an approval submitted before the merge can have counted")
        for state, submitted in (("COMMENTED", s.BOT_REVIEWED), ("PENDING", None)):
            with self.subTest(state=state), \
                    FakeGh(s.routes(pull=s.pr(author=s.OWNER), reviews=[self.bot_review(state, submitted)]),
                           {}) as fake:
                res, code = self.audit(fake)
                self.assertEqual((code, res["result"], res["findings"]), (0, "owner", []))
                self.assertEqual(s.posts(fake), [])

    def test_logins_compare_without_case(self):
        pull = s.pr(author=s.OWNER, merged_by=s.BOT.upper())
        with FakeGh(s.routes(pull=pull, reviews=[self.bot_review(user=s.BOT.upper())]), {}) as fake:
            res, code = self.audit(fake, MKT_BOT_LOGIN=s.BOT.capitalize())
            self.assertEqual(s.titles(fake), [s.MERGED_TITLE, s.REVIEWED_TITLE])

    def test_at_most_ten_machine_reviews_are_listed(self):
        reviews = [self.bot_review(rid=i) for i in range(12)]
        with FakeGh(s.routes(pull=s.pr(author=s.OWNER), reviews=reviews), {}) as fake:
            self.audit(fake)
            text = s.posts(fake)[0]["body"]["body"]
        self.assertEqual(text.count("- Review by the machine account:"), 10)
        self.assertIn("- 2 more reviews by the machine account", text)

    # -- what pages nothing

    def test_normal_owner_merges_and_owner_approved_bot_merges_page_nothing(self):
        cases = [
            ("your own PR, merged by you", s.pr(author=s.OWNER, branch="owner/x"), [], "owner"),
            ("your own PR with your comment and another login's approval", s.pr(author=s.OWNER, branch="owner/x"),
             [s.review(state="COMMENTED", rid=1), s.review(user="someone-else", rid=2)], "owner"),
            ("a bot PR you approved and merged", s.pr(), [s.review()], "approved"),
            ("a claude/ PR by another author you approved and merged",
             s.pr(author="someone-else", branch="claude/make/x"), [s.review()], "approved"),
            ("another author's PR merged by you", s.pr(author="someone-else", branch="feature/x"), [],
             "not-machine"),
        ]
        for name, pull, reviews, result in cases:
            with self.subTest(case=name), FakeGh(s.routes(pull=pull, reviews=reviews), {}) as fake:
                res, code = self.audit(fake)
                self.assertEqual((code, res["result"], res["findings"], res["pages"]), (0, result, [], []))
                self.assertEqual(s.posts(fake), [])
                self.assertEqual(s.reads(fake, "/issues"), [], "no page lookup when nothing pages")
                self.assertEqual(len(s.reads(fake, "/pulls/2/reviews")), 1)

    def test_on_the_fallback_your_merges_and_reviews_page_nothing(self):
        """COMPAT.md F10: MKT_BOT_LOGIN is your login; rules 2 and 3 are off and, for your own pull
        request, nothing is read beyond it (as before)."""
        for bot in (s.OWNER, s.OWNER.upper()):
            with self.subTest(bot=bot), FakeGh(s.routes(pull=s.pr(author=s.OWNER, branch="claude/x"),
                                                        reviews=[s.review()]), {}) as fake:
                res, code = self.audit(fake, MKT_BOT_LOGIN=bot)
                self.assertEqual((code, res["result"], res["findings"]), (0, "owner", []))
                self.assertEqual(s.reads(fake, "/pulls/2/reviews"), [])
                self.assertEqual(s.posts(fake), [])
        with FakeGh(s.routes(pull=s.pr(author=s.REPO_OWNER, branch="owner/x", merged_by=s.REPO_OWNER),
                             reviews=[s.review(user=s.REPO_OWNER)]), {}) as fake:
            res, code = self.audit(fake, MKT_BOT_LOGIN=s.REPO_OWNER, MKT_OWNER_LOGIN=None)
            self.assertEqual(s.posts(fake), [])
        self.assertEqual((code, res["result"]), (0, "owner"))
        with FakeGh(s.routes(pull=s.pr(author="someone-else", branch="claude/x", merged_by=s.OWNER),
                             reviews=[]), {}) as fake:
            res, code = self.audit(fake, MKT_BOT_LOGIN=s.OWNER)
            self.assertEqual(s.titles(fake), [merge_audit.page_title(s.N)], "rule 1 still holds")

    # -- dedupe, errors and the text on the page

    def test_a_rerun_reuses_both_pages_open_or_closed(self):
        for state in ("open", "closed"):
            issues = [s.issue("another page", 39), s.issue(s.MERGED_TITLE, 77, state),
                      s.issue(s.REVIEWED_TITLE, 78, "closed")]
            with self.subTest(state=state), \
                    FakeGh(s.routes(pull=s.incident(), reviews=[self.bot_review()], issues=issues), {}) as fake:
                res, code = self.audit(fake)
                self.assertEqual(s.posts(fake), [])
                lookups = s.reads(fake, "/issues")
                self.assertEqual(len(lookups), 1)
                self.assertIn("state=all", lookups[0]["path"])
                self.assertIn("since=2026-10-19T20%3A29%3A08Z", lookups[0]["path"])
            self.assertEqual((code, res["pages"]), (0, [{"title": s.MERGED_TITLE, "number": 77, "reused": True},
                                                        {"title": s.REVIEWED_TITLE, "number": 78, "reused": True}]))

    def test_one_page_per_rule_a_missing_one_still_opens(self):
        with FakeGh(s.routes(pull=s.incident(), reviews=[self.bot_review()], issues=[s.issue(s.MERGED_TITLE, 77)]),
                    {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual(s.titles(fake), [s.REVIEWED_TITLE])
        self.assertEqual((code, [p["reused"] for p in res["pages"]]), (0, [True, False]))

    def test_a_second_run_against_the_same_github_opens_nothing_more(self):
        with FakeGh(s.routes(pull=s.incident(), reviews=[self.bot_review()]), {}) as fake:
            self.audit(fake)
            self.assertEqual(len(s.posts(fake)), 2)
            # GitHub now lists the two pages the first run opened.
            fake.set(s.routes(pull=s.incident(), reviews=[self.bot_review()],
                              issues=[s.issue(s.MERGED_TITLE, 900), s.issue(s.REVIEWED_TITLE, 901)]))
            res, code = self.audit(fake)
            self.assertEqual(s.posts(fake), [])
        self.assertEqual((code, [p["reused"] for p in res["pages"]]), (0, [True, True]))

    def test_unreadable_reviews_still_page_the_merge_and_end_red(self):
        def broken(pull):
            routes = s.routes(pull=pull)
            routes[1] = {"method": "GET", "path": s.R + "/pulls/2/reviews", "status": 500, "body": {"message": "boom"}}
            return routes
        with FakeGh(broken(s.incident()), {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual(s.titles(fake), [s.MERGED_TITLE])
        self.assertEqual((code, res["result"], res["findings"]), (2, "paged", ["machine-merged"]))
        self.assertIn("cannot read the reviews of pull request #2", res["errors"][0])
        with FakeGh(broken(s.pr(author=s.OWNER)), {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual(s.posts(fake), [])
        self.assertEqual((code, res["result"]), (2, None))

    def test_a_page_that_cannot_open_does_not_stop_the_next(self):
        routes = s.routes(pull=s.incident(), reviews=[self.bot_review()])
        # gh retries a 5xx three times: the first page fails on all four attempts, the second opens.
        routes[3] = {"method": "POST", "path": s.R + "/issues",
                     "responses": [{"status": 500, "body": {"message": "down"}}] * 4 +
                                  [{"status": 201, "body": {"number": 902}}]}
        with FakeGh(routes, {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual(s.titles(fake), [s.MERGED_TITLE] * 4 + [s.REVIEWED_TITLE])
        self.assertEqual((code, res["result"]), (2, "paged"))
        self.assertEqual(res["pages"], [{"title": s.REVIEWED_TITLE, "number": 902, "reused": False}])
        self.assertIn("page not opened: %s" % s.MERGED_TITLE, res["errors"][0])

    def test_the_pages_hold_no_text_the_author_or_a_reviewer_wrote(self):
        pull = s.incident()
        pull["head"]["ref"] = s.PLANTED_BRANCH
        with FakeGh(s.routes(pull=pull, reviews=[self.bot_review(), s.review(user="someone-else", rid=9)]),
                    {}) as fake:
            res, code = self.audit(fake)
            made = s.posts(fake)
        self.assertEqual((code, len(made)), (0, 2), res)
        for m in made:
            for planted in (s.PLANTED_TITLE, s.PLANTED_BODY, "jane.doe", "someone-else", s.PLANTED_BRANCH, "ignore"):
                with self.subTest(title=m["body"]["title"], planted=planted):
                    self.assertNotIn(planted, m["body"]["title"] + m["body"]["body"])


class CliTest(unittest.TestCase):
    """The workflow step: `python3 scripts/control/merge_audit.py --pr "$PR_NUMBER"` with the job's env."""

    def cli(self, fake, args=None, **extra):
        e = fake.env(**s.env(**extra))
        for k in ("MKT_BOT_LOGIN", "MKT_OWNER_LOGIN"):
            if extra.get(k, "") is None:
                e.pop(k, None)
        return subprocess.run(["python3", s.SCRIPT] + (["--pr", str(s.N)] if args is None else args), env=e,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)

    def test_a_page_is_exit_0_with_the_result_on_stdout(self):
        with FakeGh(s.routes(reviews=[]), {}) as fake:
            p = self.cli(fake)
            self.assertEqual(len(s.posts(fake)), 1)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        out = json.loads(p.stdout)
        self.assertEqual((out["pr"], out["result"], out["reason"]), (2, "paged", "no-review"))

    def test_both_machine_pages_reach_stdout_and_the_step_summary(self):
        with tempfile.TemporaryDirectory() as d:
            summary = os.path.join(d, "summary.md")
            with FakeGh(s.routes(pull=s.incident(), reviews=[s.review(user=s.BOT, submitted=s.BOT_REVIEWED)]),
                        {}) as fake:
                p = self.cli(fake, GITHUB_STEP_SUMMARY=summary)
                self.assertEqual(s.titles(fake), [s.MERGED_TITLE, s.REVIEWED_TITLE])
            with open(summary, encoding="utf-8") as fh:
                lines = fh.read().splitlines()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        out = json.loads(p.stdout)
        self.assertEqual((out["result"], out["findings"]), ("paged", ["machine-merged", "machine-reviewed"]))
        self.assertEqual(lines, ["merge-audit: pull request #2: paged",
                                 "merge-audit: page #900 %s" % s.MERGED_TITLE,
                                 "merge-audit: page #901 %s" % s.REVIEWED_TITLE])

    def test_cannot_run_is_exit_1_with_one_error_line_naming_the_variable(self):
        with FakeGh(s.routes(reviews=[]), {}) as fake:
            p = self.cli(fake, MKT_BOT_LOGIN=None)
            self.assertEqual(len(s.posts(fake)), 1)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        errors = [l for l in p.stdout.splitlines() if l.startswith("::error")]
        self.assertEqual(len(errors), 1)
        self.assertIn("MKT_BOT_LOGIN is not set", errors[0])

    def test_usage_errors(self):
        with FakeGh(s.routes(), {}) as fake:
            p = self.cli(fake, args=["--pr", "two"])
            self.assertEqual(fake.calls(), [])
        self.assertEqual(p.returncode, 2)
        with FakeGh(s.routes(), {}) as fake:
            p = self.cli(fake, args=["--repo", s.SLUG])
            self.assertEqual(fake.calls(), [])
        self.assertEqual(p.returncode, 2, "--pr is required")

    def test_no_token_or_planted_text_in_the_output(self):
        with FakeGh(s.routes(pull=s.pr(branch=s.PLANTED_BRANCH), reviews=[]), {}) as fake:
            p = self.cli(fake)
        for leaked in ("test-token-not-real", s.PLANTED_TITLE, "jane.doe", s.PLANTED_BRANCH):
            self.assertNotIn(leaked, p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main()
