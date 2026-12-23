"""scripts/owner_merge.sh, flow C of the build plan (milestone M1): it refuses an agent branch of the
target repository and any commit whose author or committer is not you (GitHub's web-flow committer
passes), and a pull request from a fork."""

import json
import os
import sys
import unittest

from tests.owner_merge import test_owner_merge_cli as t

SCRIPTS = os.path.join(t.ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import owner_merge  # noqa: E402

ENG_PACK = json.dumps({"schema": 1, "id": "eng", "branch_prefix": "eng/"})
MKT_PACK = json.dumps({"schema": 1, "id": "marketing", "branch_prefix": "claude/"})


class FlowCCase(t.OwnerMergeCase):
    def run_with(self, *args, files=None, **kw):
        self.fake.files = files or {}
        return self.merge(*args, **kw)

    def branch(self, ref):
        return [t.pr(head={"sha": t.HEAD, "ref": ref}), t.pr(head={"sha": t.HEAD, "ref": ref})]


class AgentBranchTest(FlowCCase):
    def test_a_marketing_repository_refuses_claude_branches(self):
        spec = {"main:design/spec.json": {"content": "{}", "sha": "s1"}}
        for files in (spec, {"main:pack.json": {"content": MKT_PACK, "sha": "p1"}}):
            with self.subTest(pack_file=bool(files)):
                result = self.run_with(t.N, files=files, routes=t.routes(prs=self.branch("claude/make/2026-10-20/x")))
                self.assertRefused(result, "its head branch claude/make/2026-10-20/x is an agent branch "
                                           "(agent prefix claude/ on this repository)")
                self.assertEqual(self.fake.calls_to("GET", t.R + "/rules/"), [], "refused before any check read")
                self.assertEqual(self.fake.calls_to("GET", t.R + "/compare/"), [])

    def test_the_code_repository_refuses_eng_and_lets_your_claude_branches_through(self):
        files = {"main:eng/pack.json": {"content": ENG_PACK, "sha": "p2"}}
        self.assertRefused(self.run_with(t.N, files=files, routes=t.routes(prs=self.branch("eng/make/2026-11-03/x"))),
                           "agent prefix eng/ on this repository")
        result = self.run_with(t.N, files=files, routes=t.routes(prs=self.branch("claude/biz-plan")))
        self.assertMerged(result)
        self.assertIn("head branch claude/biz-plan is outside the agent prefix eng/; 1 commit(s), each by you", result[1])
        reads = [c["path"] for c in self.fake.calls_to("GET", t.R + "/contents/")]
        self.assertEqual(reads, [t.R + "/contents/pack.json?ref=main", t.R + "/contents/eng/pack.json?ref=main"])

    def test_a_repository_with_no_pack_and_no_spec_names_the_cause(self):
        """Review finding: before the eng install, the fallback claude/ refused your own unplugpdf branches
        (claude/new-logo) as agent branches, with a message that hid the cause."""
        result = self.run_with(t.N, files={}, routes=t.routes(prs=self.branch("claude/new-logo")))
        self.assertRefused(result, "no pack file", "no design/spec.json", "--agent-prefix eng/")
        self.assertEqual(self.fake.calls_to("GET", t.R + "/rules/"), [])
        reads = [c["path"] for c in self.fake.calls_to("GET", t.R + "/contents/")]
        self.assertIn(t.R + "/contents/design/spec.json?ref=main", reads)
        # Named: your claude/ branch passes, and an eng/ branch is refused.
        self.assertMerged(self.run_with(t.N, "--agent-prefix", "eng/", files={},
                                        routes=t.routes(prs=self.branch("claude/new-logo"))))
        self.assertRefused(self.run_with(t.N, "--agent-prefix", "eng/", files={},
                                         routes=t.routes(prs=self.branch("eng/make/2026-11-03/x"))),
                           "agent prefix eng/ on this repository")
        # A branch outside claude/ needs no prefix.
        self.assertMerged(self.run_with(t.N, files={}, routes=t.routes(prs=self.branch("owner/x"))))

    def test_a_pack_file_wins_over_the_option(self):
        files = {"main:eng/pack.json": {"content": ENG_PACK, "sha": "p2"}}
        self.assertRefused(self.run_with(t.N, "--agent-prefix", "x/", files=files,
                                         routes=t.routes(prs=self.branch("eng/make/2026-11-03/x"))),
                           "agent prefix eng/ on this repository")

    def test_a_bad_agent_prefix_is_a_usage_error(self):
        code, out, err = self.run_with(t.N, "--agent-prefix", "../")
        self.assertEqual(code, 2, out + err)

    def test_two_pack_files_refuse_both_prefixes(self):
        files = {"main:eng/pack.json": {"content": ENG_PACK, "sha": "p2"},
                 "main:pack.json": {"content": MKT_PACK, "sha": "p1"}}
        for ref in ("claude/x", "eng/x"):
            with self.subTest(ref=ref):
                self.assertRefused(self.run_with(t.N, files=files, routes=t.routes(prs=self.branch(ref))),
                                   "agent prefix claude/, eng/ on this repository")

    def test_a_pack_file_without_a_valid_prefix_refuses(self):
        for text, needle in (("{not json", "is not JSON"), (json.dumps({"id": "eng"}), "holds no valid branch_prefix"),
                             (json.dumps({"branch_prefix": "eng"}), "holds no valid branch_prefix")):
            with self.subTest(text=text):
                result = self.run_with(t.N, files={"main:eng/pack.json": {"content": text, "sha": "p3"}})
                self.assertRefused(result, "eng/pack.json on the default branch " + needle)

    def test_an_unreadable_pack_file_is_an_error(self):
        r = t.routes()
        r.insert(0, {"method": "GET", "path": t.R + "/contents/eng/pack.json", "status": 500, "body": {"message": "x"}})
        code, out, err = self.run_with(t.N, routes=r)
        self.assertEqual(code, 2, out + err)
        self.assertEqual(self.puts(), [])


class CommitRuleTest(FlowCCase):
    def test_every_commit_must_be_yours(self):
        cases = [
            ("a commit by the machine account", [t.commit(), t.commit("e" * 40, author=t.BOT)],
             "commit eeeeeee has the author %s, not you (%s)" % (t.BOT, t.OWNER)),
            ("a committer that is the machine account", [t.commit(committer=t.BOT)],
             "commit aaaaaaa has the committer %s" % t.BOT),
            ("an address not on your account", [t.commit(author=None)],
             "with no GitHub login (an address that is not on your account)"),
            ("no commit", [], "adds no commit that GitHub listed"),
        ]
        for name, commits, needle in cases:
            with self.subTest(case=name):
                self.assertRefused(self.run_with(t.N, routes=t.routes(commits=commits)), needle,
                                   "this tool merges only pull requests whose every commit is yours")
                self.assertEqual(self.fake.calls_to("GET", t.R + "/rules/"), [])

    def test_web_flow_committer_and_case_pass(self):
        commits = [t.commit(committer="web-flow"), t.commit("f" * 40, author=t.OWNER.upper(), committer="Web-Flow")]
        self.assertMerged(self.run_with(t.N, routes=t.routes(commits=commits)))

    def test_a_cut_commit_list_refuses(self):
        r = t.routes()
        r[-1] = {"method": "GET", "path": t.R + "/compare/main...%s" % t.HEAD,
                 "pages": [{"total_commits": 300, "commits": [t.commit()]}]}
        self.assertRefused(self.run_with(t.N, routes=r), "GitHub listed 1 of the 300 commits")

    def test_compare_pages_are_joined(self):
        r = t.routes()
        r[-1] = {"method": "GET", "path": t.R + "/compare/main...%s" % t.HEAD,
                 "pages": [{"total_commits": 2, "commits": [t.commit()]},
                           {"total_commits": 2, "commits": [t.commit("e" * 40, author=t.BOT)]}]}
        self.assertRefused(self.run_with(t.N, routes=r), "commit eeeeeee has the author %s" % t.BOT)


class ForkTest(FlowCCase):
    def test_a_fork_refuses_and_this_repository_passes(self):
        def head(repo):
            return {"sha": t.HEAD, "ref": "owner/x", "repo": repo}
        for repo, needle in (({"full_name": "someone-else/mkt"}, "its head is in someone-else/mkt"),
                             (None, "its head is in a repository GitHub no longer names")):
            with self.subTest(repo=repo):
                self.assertRefused(self.run_with(t.N, routes=t.routes(prs=[t.pr(head=head(repo))])), needle,
                                   "a pull request from a fork is refused")
        prs = [t.pr(head=head({"full_name": t.SLUG.upper()}))] * 2
        self.assertMerged(self.run_with(t.N, routes=t.routes(prs=prs)))


class PureTest(unittest.TestCase):
    def test_agent_prefixes(self):
        self.assertEqual(owner_merge.agent_prefixes({"pack.json": None, "eng/pack.json": None}), ["claude/"])
        self.assertEqual(owner_merge.agent_prefixes({"pack.json": None, "eng/pack.json": None}, "eng/"), ["eng/"])
        self.assertEqual(owner_merge.agent_prefixes({"pack.json": None, "eng/pack.json": ENG_PACK}), ["eng/"])
        self.assertEqual(owner_merge.agent_prefixes({"pack.json": MKT_PACK, "eng/pack.json": ENG_PACK}),
                         ["claude/", "eng/"])
        with self.assertRaises(owner_merge.Refused):
            owner_merge.agent_prefixes({"eng/pack.json": json.dumps({"branch_prefix": "../"})})

    def test_commit_problems(self):
        me = t.OWNER
        self.assertEqual(owner_merge.commit_problems([t.commit(committer="web-flow")], me, 1), [])
        self.assertTrue(owner_merge.commit_problems([t.commit(author=t.BOT)], me, 1))
        self.assertTrue(owner_merge.commit_problems([t.commit()], me, 2))


if __name__ == "__main__":
    unittest.main()
