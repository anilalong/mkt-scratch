"""Milestone M1 rules of scripts/control/merge_audit.py (build plan 6.4 item 5): rule 1 also audits a
pull request that holds a commit by the machine account; rule 2 pages a merge by anyone but you;
rule 4 pages your own merged pull request that changed owner-only paths."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.control_lib.fakes import FakeGh
from tests.merge_audit import support as s
from tests.packs import support as packs

from control import merge_audit  # noqa: E402

UNAPPROVED_TITLE = "page: machine-account PR #2 merged without your approval"
OTHER_TITLE = "page: PR #2 was merged by someone other than you"
PATHS_TITLE = "page: your PR #2 changed owner-only paths"
BOT_SHA = "e" * 40
OWNER_SHA = "d" * 40


class Case(unittest.TestCase):
    def audit(self, fake, **extra):
        with fake.patched():
            return merge_audit.run(s.N, env=s.env(**extra))

    def only_page(self, fake):
        made = s.posts(fake, pages_only=True)
        self.assertEqual(len(made), 1, [m["body"]["title"] for m in made])
        return made[0]["body"]


class CommitRuleTest(Case):
    """Rule 1 audits a pull request with a commit by the machine account, whoever authored it."""

    def test_a_machine_commit_on_another_authors_branch_needs_your_approval(self):
        pull = s.pr(author="someone-else", branch="feature/x")
        commits = [s.commit(OWNER_SHA, login="someone-else"), s.commit(BOT_SHA, login=s.BOT)]
        with FakeGh(s.routes(pull=pull, commits=commits, reviews=[]), {}) as fake:
            res, code = self.audit(fake)
            body = self.only_page(fake)
            self.assertEqual(len(s.reads(fake, "/pulls/2/files")), 1, "the files rule reads every pull request")
        self.assertEqual((code, res["result"], res["reason"], res["findings"]), (0, "paged", "no-review",
                                                                                 ["unapproved"]))
        self.assertEqual(body["title"], UNAPPROVED_TITLE)
        text = body["body"]
        self.assertIn("- Author: `someone-else`\n", text)
        self.assertIn("- Commit by the machine account: `%s`" % BOT_SHA, text)
        self.assertNotIn(OWNER_SHA, text)
        self.assertIn("it holds commits by the machine account", text)
        self.assertNotIn("You authored it", text)
        with FakeGh(s.routes(pull=pull, commits=commits, reviews=[s.review()]), {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual(s.posts(fake), [])
        self.assertEqual((code, res["result"], res["reason"]), (0, "approved", "approved"))

    def test_which_commits_are_the_machine_accounts(self):
        machine = [
            ("author login", s.commit(BOT_SHA, login=s.BOT.upper(), committer="web-flow")),
            ("committer login", s.commit(BOT_SHA, login="someone-else", committer=s.BOT)),
            ("cloud session author address", s.commit(BOT_SHA, login=None, email="noreply@anthropic.com")),
            ("cloud session committer address", s.commit(BOT_SHA, login="someone-else",
                                                         committer_email=" NoReply@Anthropic.com ")),
        ]
        pull = s.pr(author="someone-else", branch="feature/x")
        for name, c in machine:
            with self.subTest(case=name), FakeGh(s.routes(pull=pull, commits=[c]), {}) as fake:
                res, code = self.audit(fake)
                self.assertEqual(s.titles(fake), [UNAPPROVED_TITLE])
                self.assertEqual(merge_audit.machine_commits([c], s.BOT), [BOT_SHA])
        for name, c in (("another login", s.commit(OWNER_SHA, login="someone-else")),
                        ("web-flow committer", s.commit(OWNER_SHA, login="someone-else", committer="web-flow")),
                        ("no login, another address", s.commit(OWNER_SHA, login=None, email="x@example.com"))):
            with self.subTest(case=name), FakeGh(s.routes(pull=pull, commits=[c]), {}) as fake:
                res, code = self.audit(fake)
                self.assertEqual(s.posts(fake), [])
                self.assertEqual((code, res["result"]), (0, "not-machine"))

    def test_your_own_pull_request_with_a_machine_commit_pages(self):
        pull = s.pr(author=s.OWNER, branch="owner/x")
        commits = [s.commit(OWNER_SHA), s.commit(BOT_SHA, login=s.BOT)]
        with FakeGh(s.routes(pull=pull, commits=commits, reviews=[s.review(state="COMMENTED")]), {}) as fake:
            res, code = self.audit(fake)
            body = self.only_page(fake)
        self.assertEqual((code, res["result"], res["reason"]), (0, "paged", "no-review"))
        text = body["body"]
        self.assertIn("- Author: `%s` (you)" % s.OWNER, text)
        self.assertIn("You authored it, so you could not approve it", text)
        self.assertIn("`scripts/owner_merge.sh` refuses such a pull request", text)
        for planted in (s.PLANTED_BODY, "jane.doe", "someone-else"):
            self.assertNotIn(planted, body["title"] + text)
        self.assertEqual(text.count("@"), 1)

    def test_at_most_ten_machine_commits_are_listed(self):
        commits = [s.commit("%040x" % (i + 1), login=s.BOT) for i in range(13)]
        with FakeGh(s.routes(pull=s.pr(author="someone-else", branch="feature/x"), commits=commits), {}) as fake:
            self.audit(fake)
            text = self.only_page(fake)["body"]
        self.assertEqual(text.count("- Commit by the machine account:"), 10)
        self.assertIn("- 3 more commits by the machine account", text)

    def test_commits_are_read_only_when_author_and_branch_do_not_decide(self):
        for pull in (s.pr(), s.pr(author="someone-else", branch="claude/make/x")):
            with self.subTest(author=pull["user"]["login"]), \
                    FakeGh(s.routes(pull=pull, reviews=[s.review()]), {}) as fake:
                res, code = self.audit(fake)
                self.assertEqual(s.reads(fake, "/pulls/2/commits"), [])
                self.assertEqual((code, res["result"]), (0, "approved"))

    def test_on_the_fallback_commits_are_not_read(self):
        pull = s.pr(author=s.OWNER, branch="owner/x")
        with FakeGh(s.routes(pull=pull, commits=[s.commit(BOT_SHA, login=s.OWNER)]), {}) as fake:
            res, code = self.audit(fake, MKT_BOT_LOGIN=s.OWNER)
            self.assertEqual(s.reads(fake, "/pulls/2/commits"), [])
            self.assertEqual(s.reads(fake, "/pulls/2/reviews"), [])
            self.assertEqual(s.posts(fake), [])
        self.assertEqual((code, res["result"]), (0, "owner"))

    def test_a_cut_or_unreadable_commit_list_ends_red(self):
        pull = s.pr(author="someone-else", branch="feature/x", commits=300)
        with FakeGh(s.routes(pull=pull, commits=[s.commit(OWNER_SHA, login="someone-else")]), {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual(s.posts(fake), [])
        self.assertEqual((code, res["result"]), (2, None))
        self.assertIn("GitHub listed 1 of the 300 commits", res["errors"][0])
        routes = s.routes(pull=s.pr(author=s.OWNER, branch="owner/x"))
        routes[4] = {"method": "GET", "path": s.R + "/pulls/2/commits", "status": 500, "body": {"message": "boom"}}
        with FakeGh(routes, {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual(s.posts(fake), [])
        self.assertEqual((code, res["result"]), (2, None))
        self.assertIn("cannot read the commits of pull request #2", res["errors"][0])
        # A cut list still pages a machine commit it can see.
        pull = s.pr(author="someone-else", branch="feature/x", commits=300)
        with FakeGh(s.routes(pull=pull, commits=[s.commit(BOT_SHA, login=s.BOT)]), {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual(s.titles(fake), [UNAPPROVED_TITLE])
        self.assertEqual((code, res["result"]), (2, "paged"))


class OtherMergerTest(Case):
    """Rule 2: only you merge into main."""

    def test_a_merge_by_another_login_pages(self):
        for name, pull, reviews in (
                ("a bot PR you approved", s.pr(merged_by="someone-else"), [s.review()]),
                ("your own PR", s.pr(author=s.OWNER, branch="owner/x", merged_by="someone-else"), []),
                ("the control App", s.pr(author=s.OWNER, branch="owner/x", merged_by="mkt-control-acme[bot]"), [])):
            with self.subTest(case=name), FakeGh(s.routes(pull=pull, reviews=reviews), {}) as fake:
                res, code = self.audit(fake)
                body = self.only_page(fake)
            self.assertEqual((code, res["result"], res["findings"]), (0, "paged", ["other-merged"]))
            self.assertEqual(body["title"], OTHER_TITLE)
            self.assertEqual((body["labels"], body["assignees"]), (["page"], [s.OWNER]))
            text = body["body"]
            merger = pull["merged_by"]["login"]
            self.assertTrue(text.startswith("@%s Pull request #2 was merged into `main` by `%s`, not by you." % (
                s.OWNER, merger)))
            for needle in ("- Merged by: `%s`" % merger, "only you merge into `main`",
                           "only into `live/<slug>` branches", "remove its access",
                           "What to do with the merged change:", "`scripts/owner_merge.sh <n>`",
                           "Run: https://github.com/%s/actions/runs/4242" % s.SLUG, merge_audit.MARKER):
                self.assertIn(needle, text)
            self.assertEqual(text.count("@"), 1)

    def test_an_unreadable_merger_pages(self):
        pull = s.pr(merged_by="someone-else")
        pull["merged_by"] = None
        with FakeGh(s.routes(pull=pull, reviews=[s.review()]), {}) as fake:
            res, code = self.audit(fake)
            text = self.only_page(fake)["body"]
        self.assertEqual(res["findings"], ["other-merged"])
        self.assertIn("by a login GitHub did not name, not by you", text)
        self.assertIn("- Merged by: unknown", text)

    def test_the_machine_account_merging_pages_as_before_not_twice(self):
        with FakeGh(s.routes(pull=s.pr(merged_by=s.BOT), reviews=[s.review()]), {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual(s.titles(fake), [s.MERGED_TITLE])
        self.assertEqual(res["findings"], ["machine-merged"])

    def test_on_the_fallback_your_merge_is_yours_and_another_merge_pages(self):
        pull = s.pr(author=s.OWNER, branch="claude/x", merged_by=s.OWNER)
        with FakeGh(s.routes(pull=pull), {}) as fake:
            res, code = self.audit(fake, MKT_BOT_LOGIN=s.OWNER)
            self.assertEqual(s.posts(fake), [])
        pull = s.pr(author=s.OWNER, branch="claude/x", merged_by="someone-else")
        with FakeGh(s.routes(pull=pull), {}) as fake:
            res, code = self.audit(fake, MKT_BOT_LOGIN=s.OWNER)
            self.assertEqual(s.titles(fake), [OTHER_TITLE])

    def test_a_merge_into_live_is_not_audited(self):
        pull = s.pr(base="live/dryrun-noop", merged_by="mkt-control-acme[bot]")
        with FakeGh(s.routes(pull=pull), {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual(s.posts(fake), [])
        self.assertEqual((code, res["result"]), (0, "not-main"))

    def test_both_rules_on_one_merge(self):
        with FakeGh(s.routes(pull=s.pr(merged_by="someone-else"), reviews=[]), {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual(s.titles(fake), [UNAPPROVED_TITLE, OTHER_TITLE])
        self.assertEqual(res["findings"], ["unapproved", "other-merged"])


class OwnerPathsTest(Case):
    """Rule 4: your own merged pull request that changed owner-only paths pages, so a merge with
    your sign-in by someone else is seen (build plan 5.5)."""

    def mine(self, **kw):
        return s.pr(author=s.OWNER, branch="owner/x", **kw)

    def test_owner_only_paths_page_and_doer_paths_do_not(self):
        files = [s.changed("drafts/x.md"), s.changed("scripts/lib/paths.py"), s.changed(".claude/settings.json"),
                 s.changed("memory/01-product-facts.md"), s.changed("plan/2026-w45.md"),
                 s.changed("drafts/moved.md", "renamed", previous="runbooks/kill.md")]
        with FakeGh(s.routes(pull=self.mine(), files=files), {}) as fake:
            res, code = self.audit(fake)
            body = self.only_page(fake)
            digest = [c for c in fake.calls() if c["method"] == "POST" and c["path"].endswith("/comments")]
        self.assertEqual((code, res["result"], res["findings"]), (0, "paged", ["owner-paths"]))
        self.assertEqual(body["title"], PATHS_TITLE)
        text = body["body"]
        self.assertTrue(text.startswith("@%s Your pull request #2 was merged into `main` and changed 2 owner-only "
                                        "paths." % s.OWNER))
        listed = [l for l in text.splitlines() if l.startswith("- Owner-only path: ")]
        self.assertEqual(listed, ["- Owner-only path: `scripts/lib/paths.py`", "- Owner-only path: `.claude/settings.json`"])
        # runbooks/ is owner-only but not sensitive: the day's digest, not a page.
        self.assertEqual(len(digest), 1)
        self.assertIn("`runbooks/kill.md`", digest[0]["body"]["body"])
        for needle in ("write `mine` in a comment", "revoke the sessions and tokens of your account",
                       "What to do with the merged change:", merge_audit.MARKER):
            self.assertIn(needle, text)
        files = [s.changed("drafts/x.md"), s.changed("cards/B-2026w43-01.md"), s.changed("memory/proposals/p.md")]
        with FakeGh(s.routes(pull=self.mine(), files=files), {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual(s.posts(fake), [])
        self.assertEqual((code, res["result"]), (0, "owner"))
        self.assertIn("pull request #2 changed no owner-only path", res["notes"])

    def test_names_with_other_characters_and_over_the_limit_are_counted(self):
        files = [s.changed("scripts/@someone-else.md"), s.changed("scripts/`x`.md")]
        files += [s.changed("scripts/f%02d.py" % i) for i in range(22)]
        with FakeGh(s.routes(pull=self.mine(), files=files), {}) as fake:
            self.audit(fake)
            text = self.only_page(fake)["body"]
        self.assertEqual(text.count("- Owner-only path: "), 20)
        self.assertIn("- 4 more owner-only paths (not named here", text)
        self.assertNotIn("someone-else", text)
        self.assertEqual(text.count("@"), 1)

    def test_a_cut_file_list_pages(self):
        with FakeGh(s.routes(pull=self.mine(changed_files=3001), files=[s.changed("drafts/x.md")]), {}) as fake:
            res, code = self.audit(fake)
            text = self.only_page(fake)["body"]
        self.assertEqual((code, res["findings"]), (0, ["owner-paths"]))
        self.assertIn("- GitHub listed 1 of the 3001 changed files", text)

    def test_a_path_the_pii_scan_matches_pages_without_paths(self):
        files = [s.changed("scripts/4111111111111111.md"), s.changed("scripts/x.py")]
        with FakeGh(s.routes(pull=self.mine(), files=files), {}) as fake:
            res, code = self.audit(fake)
            made = s.posts(fake)
        self.assertEqual(code, 0, res)
        self.assertEqual(len(made), 1)
        self.assertNotIn("Owner-only path:", made[0]["body"]["body"])
        self.assertIn("- 2 more owner-only paths", made[0]["body"]["body"])
        self.assertIn("%s: opened without the paths (the PII scan matched one)" % PATHS_TITLE, res["notes"])

    def test_unreadable_files_end_red(self):
        routes = s.routes(pull=self.mine())
        routes[5] = {"method": "GET", "path": s.R + "/pulls/2/files", "status": 500, "body": {"message": "boom"}}
        with FakeGh(routes, {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual(s.posts(fake), [])
        self.assertEqual((code, res["result"]), (2, None))
        self.assertIn("cannot read the files of pull request #2", res["errors"][-1])

    def test_owner_paths_in_a_pull_request_not_yours_are_an_incident(self):
        """Review finding: rule 4 read only your own pull requests, so an approved agent pull request that changed an
        owner path merged with no page (GitHub Free, or the admin bypass)."""
        for pull in (s.pr(), s.pr(author="someone-else", branch="feature/x")):
            with self.subTest(author=pull["user"]["login"]), \
                    FakeGh(s.routes(pull=pull, reviews=[s.review()], files=[s.changed("docs/x.md")]), {}) as fake:
                res, code = self.audit(fake)
                body = self.only_page(fake)
            self.assertEqual(res["findings"], ["agent-owner-paths"])
            self.assertEqual(body["title"], "page: PR #2 merged owner-only paths that only you change")
            self.assertIn("- Owner-only path: `docs/x.md`", body["body"])
            self.assertIn("Treat it as an incident", body["body"])
        with FakeGh(s.routes(pull=s.pr(), reviews=[s.review()], files=[s.changed("drafts/x.md")]), {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual(s.posts(fake), [])
        self.assertEqual((code, res["result"]), (0, "approved"))

    def test_your_other_owner_paths_go_to_one_digest_a_day(self):
        """Review finding: rule 4 paged on most owner merges (34 of the last 40 on unplugpdf). Only the sensitive
        paths page; the rest is one digest issue a day, with no page label and no @mention."""
        files = [s.changed("docs/x.md"), s.changed("runbooks/y.md")]
        with FakeGh(s.routes(pull=self.mine(), files=files), {}) as fake:
            res, code = self.audit(fake)
            made = s.posts(fake)
            comments = [c for c in fake.calls() if c["method"] == "POST" and c["path"].endswith("/comments")]
        self.assertEqual((code, res["result"], res["findings"]), (0, "owner", []))
        self.assertEqual(len(made), 1)
        issue = made[0]["body"]
        self.assertEqual(issue["title"], "digest: owner-only paths your merges changed 2026-10-19")
        self.assertNotIn("labels", issue)
        self.assertNotIn("assignees", issue)
        self.assertNotIn("@", issue["body"].split("<!--")[0])
        self.assertEqual(res["digest"], {"title": issue["title"], "number": 900})
        text = comments[0]["body"]["body"]
        self.assertTrue(text.startswith("<!-- merge-audit-digest-2 -->"))
        self.assertIn("- `docs/x.md`", text)
        self.assertIn("- `runbooks/y.md`", text)
        # A second merge that day reuses the digest issue.
        digest = s.issue("digest: owner-only paths your merges changed 2026-10-19", 77)
        with FakeGh(s.routes(pull=self.mine(), files=files, issues=[digest]), {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual(s.posts(fake), [])
        self.assertEqual(res["digest"]["number"], 77)

    def test_a_rerun_reuses_the_pages(self):
        issues = [s.issue(OTHER_TITLE, 70, "closed"), s.issue(PATHS_TITLE, 71)]
        pull = self.mine(merged_by="someone-else")
        with FakeGh(s.routes(pull=pull, files=[s.changed("scripts/x.py")], issues=issues), {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual(s.posts(fake), [])
        self.assertEqual(res["pages"], [{"title": OTHER_TITLE, "number": 70, "reused": True},
                                        {"title": PATHS_TITLE, "number": 71, "reused": True}])


class RequiredChecksTest(Case):
    """Rule 5 (review finding): an approved pull request that merged with a red required check paged nothing. On
    GitHub Free nothing enforces the checks, and the admin bypass skips them."""

    RED_TITLE = "page: PR #2 merged without green required checks"

    def rules(self, *contexts, app=15368):
        return [{"type": "pull_request", "parameters": {}},
                {"type": "required_status_checks", "parameters": {"required_status_checks": [
                    {"context": c, "integration_id": app} for c in contexts]}}]

    def routes(self, rules, runs=(), statuses=(), pull=None, rules_status=200):
        r = s.routes(pull=pull or s.pr(), reviews=[s.review()])
        r = [x for x in r if not x["path"].endswith("/rules/branches/main")]
        r.append({"method": "GET", "path": s.R + "/rules/branches/main", "pages": [list(rules)]} if rules_status == 200
                 else {"method": "GET", "path": s.R + "/rules/branches/main", "status": rules_status,
                       "body": {"message": "Upgrade to GitHub Pro or make this repository public"}})
        r.append({"method": "GET", "path": s.R + "/commits/%s/check-runs" % s.HEAD,
                  "pages": [{"total_count": len(runs), "check_runs": list(runs)}]})
        r.append({"method": "GET", "path": s.R + "/commits/%s/statuses" % s.HEAD, "pages": [list(statuses)]})
        return r

    def run_(self, name, conclusion="success", at=s.BEFORE, app=15368):
        return {"name": name, "status": "completed", "conclusion": conclusion, "completed_at": at, "app": {"id": app}}

    def status(self, context, state="success", at=s.BEFORE, creator="github-actions[bot]", description=None):
        st = {"context": context, "state": state, "created_at": at, "creator": {"login": creator}}
        if description is not None:
            st["description"] = description
        return st

    def test_a_red_required_check_at_the_merge_pages(self):
        runs = [self.run_("protected-paths"), self.run_("enable-list", "failure")]
        with FakeGh(self.routes(self.rules("protected-paths", "enable-list"), runs), {}) as fake:
            res, code = self.audit(fake)
            body = self.only_page(fake)
        self.assertEqual((code, res["findings"]), (0, ["red-checks"]))
        self.assertEqual(body["title"], self.RED_TITLE)
        self.assertIn("- Not green at the merge: `enable-list`", body["body"])
        self.assertNotIn("`protected-paths`", body["body"])

    def test_green_checks_page_nothing(self):
        runs = [self.run_("protected-paths")]
        statuses = [self.status("control/check")]
        with FakeGh(self.routes(self.rules("protected-paths", "control/check"), runs, statuses), {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual(s.posts(fake), [])
        self.assertEqual((code, res["result"]), (0, "approved"))
        self.assertIn("every required check was green on the merged head at the merge", res["notes"])

    def test_what_does_not_count_as_green(self):
        cases = {
            "completed after the merge": ([self.run_("protected-paths", at=s.AFTER)], []),
            "from another app": ([self.run_("protected-paths", app=99)], []),
            "a status the machine account posted": ([], [self.status("protected-paths", creator=s.BOT)]),
            "a newer failure": ([self.run_("protected-paths", at="2026-10-19T19:00:00Z"),
                                 self.run_("protected-paths", "failure", at="2026-10-19T19:30:00Z")], []),
            "nothing at all": ([], []),
        }
        for name, (runs, statuses) in cases.items():
            with self.subTest(case=name), FakeGh(self.routes(self.rules("protected-paths"), runs, statuses), {}) as fake:
                res, code = self.audit(fake)
                self.assertEqual(s.titles(fake), [self.RED_TITLE])

    def test_a_status_pinned_to_the_control_app_counts_only_from_its_bot(self):
        # control/check pinned to the mkt-control App (control-check's app-copy job posts its copy
        # last): the newest control/check by the merge, whoever created it, must be a success by a
        # <slug>[bot] login whose app (GET apps/<slug>) has the pinned id.
        app = {"method": "GET", "path": "apps/mkt-control-acme", "body": {"id": 5384414}}
        by_app = self.status("control/check", at="2026-10-19T19:30:00Z", creator="mkt-control-acme[bot]",
                             description="pass: the control review passed (by mkt-control) #2")
        by_actions = self.status("control/check", at="2026-10-19T19:00:00Z")
        rules = self.rules("control/check", app=5384414)
        with FakeGh(self.routes(rules, [], [by_app, by_actions]) + [app], {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual(s.posts(fake), [])
        self.assertEqual((code, res["result"]), (0, "approved"))
        forged = self.status("control/check", at="2026-10-19T19:45:00Z")
        cases = {
            "a github-actions success newer than the App's": ([forged, by_app], [app]),
            "the App's copy is a failure": ([dict(by_app, state="failure")], [app]),
            "only github-actions": ([by_actions], [app]),
            "the app cannot be read": ([by_app, by_actions], []),
            "the slug answers another id": ([by_app], [dict(app, body={"id": 7})]),
            "the App's copy came after the merge": ([dict(by_app, created_at=s.AFTER), by_actions], [app]),
        }
        for name, (statuses, extra) in cases.items():
            with self.subTest(case=name), FakeGh(self.routes(rules, [], statuses) + extra, {}) as fake:
                res, code = self.audit(fake)
                self.assertEqual(s.titles(fake), [self.RED_TITLE])

    def test_the_control_apps_copy_counts_only_for_the_merged_pull_request(self):
        # Review round 2: a commit can be the head of two pull requests. An owner-branch pull request #11 on the same
        # head gets the App's success "precheck not-applicable ... #11"; it must not make the merge of #2 green.
        app = {"method": "GET", "path": "apps/mkt-control-acme", "body": {"id": 5384414}}
        rules = self.rules("control/check", app=5384414)
        block = self.status("control/check", "failure", at="2026-10-19T19:00:00Z", creator="mkt-control-acme[bot]",
                            description="block: see the control-check comment (by mkt-control) #2")
        cases = {
            "the App's success for another pull request": "precheck not-applicable: success (by mkt-control) #11",
            "an App success with no number (posted before the sync)": "pass: the control review passed (by mkt-control)",
            "a number that only starts like this one": "pass: the control review passed (by mkt-control) #21",
        }
        for name, desc in cases.items():
            other = self.status("control/check", at="2026-10-19T19:30:00Z", creator="mkt-control-acme[bot]",
                                description=desc)
            with self.subTest(case=name), FakeGh(self.routes(rules, [], [other, block]) + [app], {}) as fake:
                res, code = self.audit(fake)
                body = self.only_page(fake)
            self.assertEqual(body["title"], self.RED_TITLE)
            self.assertIn("- Not green at the merge: `control/check`", body["body"])
            self.assertTrue(any("not for pull request #2" in n for n in res["notes"]), res["notes"])
        # The App's copy for #2 itself is green, and a newer copy for another pull request still overrides it.
        mine = self.status("control/check", at="2026-10-19T19:30:00Z", creator="mkt-control-acme[bot]",
                           description="overturned by owner #2")
        with FakeGh(self.routes(rules, [], [mine, block]) + [app], {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual(s.posts(fake), [])
        later = dict(mine, created_at="2026-10-19T19:45:00Z",
                     description="precheck not-applicable: success (by mkt-control) #11")
        with FakeGh(self.routes(rules, [], [later, mine, block]) + [app], {}) as fake:
            self.audit(fake)
            self.assertEqual(s.titles(fake), [self.RED_TITLE])

    def test_red_contexts_binds_the_control_app_copy_to_its_pull_request(self):
        req = [("control/check", 987654)]
        bots = {987654: "mkt-control[bot]"}
        sts = [
            {"context": "control/check", "state": "success", "creator": {"login": "mkt-control[bot]"},
             "description": "precheck not-applicable: success (by mkt-control) #11", "created_at": "2026-11-12T10:05:00Z"},
            {"context": "control/check", "state": "failure", "creator": {"login": "mkt-control[bot]"},
             "description": "block: see the control-check comment (by mkt-control) #10",
             "created_at": "2026-11-12T10:00:00Z"},
        ]
        at = "2026-11-12T11:00:00Z"
        self.assertEqual(merge_audit.red_contexts(req, [], sts, at, bots, pr=10), ["control/check"])
        self.assertEqual(merge_audit.red_contexts(req, [], sts, at, bots), ["control/check"])
        self.assertEqual(merge_audit.red_contexts(req, [], sts, at, bots, pr=11), [])
        # Another context pinned to an app reads no number.
        other = [dict(sts[0], context="other/check")]
        self.assertEqual(merge_audit.red_contexts([("other/check", 987654)], [], other, at, bots, pr=10), [])

    def test_an_unreadable_control_app_counts_from_mkt_control_bot_login(self):
        # Review finding: merge-audit reads GET apps/<slug> with GITHUB_TOKEN, which may not see a private App.
        # On 403 or 404, and only then, the creator still counts when it is MKT_CONTROL_BOT_LOGIN.
        by_app = self.status("control/check", at="2026-10-19T19:30:00Z", creator="mkt-control-acme[bot]",
                             description="pass: the control review passed (by mkt-control) #2")
        rules = self.rules("control/check", app=5384414)
        hidden = [{"method": "GET", "path": "apps/mkt-control-acme", "status": 404, "body": {}}]
        with FakeGh(self.routes(rules, [], [by_app]) + hidden, {}) as fake:
            res, code = self.audit(fake, MKT_CONTROL_BOT_LOGIN="mkt-control-acme[bot]")
            self.assertEqual(s.posts(fake), [])
        self.assertEqual((code, res["result"]), (0, "approved"))
        self.assertTrue(any("count as the control App's" in n for n in res["notes"]), res["notes"])
        cases = {
            "the variable is unset": (dict(), hidden),
            "the variable names another app": (dict(MKT_CONTROL_BOT_LOGIN="other-app[bot]"), hidden),
            "GitHub fails with 500": (dict(MKT_CONTROL_BOT_LOGIN="mkt-control-acme[bot]"),
                                      [dict(hidden[0], status=500)]),
        }
        for name, (extra, route) in cases.items():
            with self.subTest(case=name), FakeGh(self.routes(rules, [], [by_app]) + route, {}) as fake:
                self.audit(fake, **extra)
                self.assertEqual(s.titles(fake), [self.RED_TITLE])

    def test_unreadable_rules_or_results_page_and_end_red(self):
        with FakeGh(self.routes([], rules_status=403), {}) as fake:
            res, code = self.audit(fake)
            body = self.only_page(fake)
        self.assertEqual((code, res["findings"]), (2, ["red-checks"]))
        self.assertIn("could not be read", body["body"])
        routes = self.routes(self.rules("protected-paths"))
        routes[-2] = {"method": "GET", "path": s.R + "/commits/%s/check-runs" % s.HEAD, "status": 502,
                      "body": {"message": "x"}}
        with FakeGh(routes, {}) as fake:
            res, code = self.audit(fake)
            self.assertEqual(s.titles(fake), [self.RED_TITLE])
        self.assertEqual(code, 2)


class EngLayoutTest(unittest.TestCase):
    """The eng pack: rule 4 reads the pack's path classes file (eng/policy/paths.json)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mkt-m1-audit-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        packs.install_pack(self.tmp, "eng")
        self.script = os.path.join(self.tmp, "eng", "core", "control", "merge_audit.py")

    def audit(self, fake):
        e = fake.env(ENG_BOT_LOGIN=s.BOT, ENG_OWNER_LOGIN=s.OWNER, GITHUB_RUN_ID="4242")
        p = subprocess.run([sys.executable, self.script, "--pr", str(s.N)], env=e, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True, timeout=60)
        return p.returncode, json.loads(p.stdout.splitlines()[0])

    def test_owner_class_of_the_pack(self):
        pull = s.pr(author=s.OWNER, branch="claude/biz-plan")
        files = [s.changed("apps/web/src/pages/index.astro"), s.changed("eng/policy/paths.json"),
                 s.changed("apps/web/src/lib/events.ts")]
        with FakeGh(s.routes(pull=pull, files=files), {}) as fake:
            code, res = self.audit(fake)
            made = s.posts(fake)
        self.assertEqual((code, res["findings"]), (0, ["owner-paths"]))
        text = made[0]["body"]["body"]
        self.assertIn("- Owner-only path: `eng/policy/paths.json`", text)
        self.assertNotIn("index.astro", text)
        self.assertNotIn("events.ts", text, "a gated path is not owner-only")

    def test_on_github_free_the_packs_checks_stand_in(self):
        """GitHub Free answers 403 for the rules: the eng pack's list (ci, privacy-guard, eng-paths, eng/review, all
        from GitHub Actions) is checked instead."""
        pull = s.pr(author=s.OWNER, branch="claude/biz-plan")
        good = [{"name": c, "status": "completed", "conclusion": "success", "completed_at": s.BEFORE, "app": {"id": 15368}}
                for c in ("ci", "privacy-guard", "eng-paths")]
        review = {"context": "eng/review", "state": "success", "created_at": s.BEFORE,
                  "creator": {"login": "github-actions[bot]"}}
        for statuses, want in (([review], []), ([], ["red-checks"])):
            routes = [x for x in s.routes(pull=pull) if not x["path"].endswith("/rules/branches/main")]
            routes += [{"method": "GET", "path": s.R + "/rules/branches/main", "status": 403, "body": {"message": "x"}},
                       {"method": "GET", "path": s.R + "/commits/%s/check-runs" % s.HEAD,
                        "pages": [{"total_count": 3, "check_runs": good}]},
                       {"method": "GET", "path": s.R + "/commits/%s/statuses" % s.HEAD, "pages": [statuses]}]
            with self.subTest(statuses=len(statuses)), FakeGh(routes, {}) as fake:
                code, res = self.audit(fake)
                self.assertEqual((code, res["findings"]), (0, want))

    def test_an_eng_commit_by_the_machine_account_on_your_branch_pages(self):
        pull = s.pr(author=s.OWNER, branch="claude/biz-plan")
        with FakeGh(s.routes(pull=pull, commits=[s.commit(BOT_SHA, login=s.BOT)]), {}) as fake:
            code, res = self.audit(fake)
            self.assertEqual(s.titles(fake), [UNAPPROVED_TITLE])
        self.assertEqual(code, 0, res)


if __name__ == "__main__":
    unittest.main()
