"""Sessions and the branch data (docs/CONTRACTS.md section 21): read_snapshot.sh is the one path; git and gh api
reads that name the branch are denied (rule bash-git-data, lib/ghapi_policy.py); the job's script is never a
session script."""

import unittest

from tests.data_pull import support as s
from tests.hooks import support as hs
from lib import bash_policy, ghapi_policy  # noqa: E402

SLUG = "acme/mkt-demo"
API = "repos/acme/mkt-demo/"

GIT_DENIED = [
    "git fetch origin data",
    "git fetch origin refs/heads/data",
    "git fetch origin data:refs/remotes/origin/claude/x",
    "git fetch origin Data",
    "git show origin/data",
    "git show origin/data:data/gsc/2026-11-05.json",
    # git takes a value of --pretty or --format only after "=": the next word is the revision.
    "git show --pretty origin/data:data/gsc/2026-11-05.json",
    "git show --pretty=oneline origin/data:data/gsc/2026-11-05.json",
    "git show --format origin/data",
    "git log --pretty origin/data -p",
    "git log --format origin/data",
    "git show refs/remotes/origin/data~2",
    "git show ':/data-pull-google: gsc'",
    "git log origin/data",
    "git log -p -n 3 origin/data",
    "git log ^origin/main origin/data",
    "git log origin/main..origin/data",
    "git log --all",
    "git log --oneline --all",
    "git log --remotes",
    "git log --remotes=origin",
    "git log '--glob=refs/remotes/*'",
    "git log --reflog",
    "git log -g",
    "git log --walk-reflogs",
    "git log --stdin",
    "git diff origin/main origin/data",
    "git diff origin/main...origin/data -- data",
    "git cat-file -p origin/data:data/gsc/2026-11-05.json",
    "git cat-file -p 'origin/data^{tree}'",
    "git grep pdf origin/data",
    "git grep -e pdf origin/data",
    "git grep -le pdf origin/data",
    "git rev-parse origin/data",
    "git rev-parse 'origin/data@{0}'",
    "git rev-parse --all",
    "git cat-file --batch-all-objects --batch",
    "git cat-file --batch-all --batch-check",
    "git merge-base origin/main origin/data",
    "git ls-files --with-tree=origin/data",
    "git switch -c claude/x origin/data",
    "git checkout -b claude/x origin/data",
    "git branch claude/x origin/data",
    "git branch claude/x refs/remotes/origin/data",
    "git push origin origin/data:claude/x",
    "git push -u origin refs/remotes/origin/data:refs/heads/claude/x",
]

GIT_ALLOWED = [
    "git fetch origin",
    "git fetch origin main",
    "git status --short",
    "git log --oneline -n 5",
    "git log --author data",
    "git log -S data",
    "git log --grep=data",
    "git log --author=data",
    "git log --pretty=oneline -n 3",
    "git log --pretty --since data",
    "git show --pretty HEAD",
    "git log -- data",
    "git show",
    "git show HEAD~1",
    "git diff origin/main",
    "git grep data",
    "git grep -l data",
    "git grep -e data",
    "git grep -le data",
    "git grep -n data -- drafts",
    "git rev-parse HEAD",
    "git commit -m data",
    "git add drafts/data.md",
    "git switch -c claude/sense/2026-11-09/report origin/main",
    "git checkout -b claude/data/x origin/main",
    "git branch -r",
    "git branch -a",
    "git branch --all",
    "git branch --remotes",
    "git ls-files",
    "git push origin claude/data/x",
    "git push -u origin HEAD:claude/sense/2026-11-09/report",
]

API_DENIED = [
    "contents/data/gsc/2026-11-05.json?ref=data",
    "contents/data/gsc?ref=refs%2Fheads%2Fdata",
    "contents/data/gsc?ref=heads/data",
    "readme?ref=DATA",
    "branches/data",
    "branches/data/protection",
    "commits/data",
    "commits?sha=data",
    "commits/data/status",
    "compare/main...data",
    "compare/data...main",
    "tarball/data",
    "zipball/data",
    "git/trees/data?recursive=1",
    "git/ref/heads/data",
    "git/refs/heads/data",
    "git/matching-refs/heads/d",
    "git/matching-refs/heads",
    "pulls?head=acme:data",
    "contents/data/gsc/x.json?ref=data~0",
    "contents/data/gsc/x.json?ref=data%5E0",
    "contents/data/gsc/x.json?ref=data%40%7B0%7D",
    "contents/data/gsc/x.json?ref=data%3Adata",
]

API_ALLOWED = [
    "contents/memory/07-metrics-dictionary.md?ref=main",
    "contents/control/memory/05-approved-claims.md?ref=control-state",
    "contents/data/x.json",
    "contents/drafts/x.md?ref=claude/data/x",
    "branches/main",
    "commits/main",
    "compare/main...claude/make/2026-11-09/B-2026w45-01",
    "git/matching-refs/heads/claude",
    "pulls?state=open",
    "issues/3/comments",
    "contents/x?ref=database",
    "commits?sha=main~1",
]


class PolicyTest(unittest.TestCase):
    def check(self, command):
        return bash_policy.check(command, SLUG, s.ROOT, s.ROOT)

    def test_git_forms_that_name_the_branch_are_denied(self):
        for command in GIT_DENIED:
            with self.subTest(command=command):
                ok, rule, reason = self.check(command)
                self.assertFalse(ok)
                self.assertEqual(rule, "bash-git-data")
                self.assertIn("scripts/read_snapshot.sh", reason)

    def test_other_git_commands_still_pass(self):
        for command in GIT_ALLOWED:
            with self.subTest(command=command):
                self.assertEqual(self.check(command), (True, "", ""))

    def test_gh_api_reads_of_the_branch_are_denied(self):
        for endpoint in API_DENIED:
            with self.subTest(endpoint=endpoint):
                ok, rule, reason = self.check("gh api '%s%s'" % (API, endpoint))
                self.assertFalse(ok)
                self.assertEqual(rule, "bash-gh")
                self.assertIn("read_snapshot.sh", reason)
        for command in ("gh api '%scompare/acme:main...acme:data'" % API,
                        "gh api -X GET %scontents/data/gsc/x.json -f ref=data" % API,
                        "gh api -X GET %scommits -F sha=heads/data" % API,
                        "gh api -X GET %scommits -f 'sha=refs/heads/data'" % API):
            with self.subTest(command=command):
                self.assertFalse(self.check(command)[0])

    def test_other_gh_api_reads_still_pass(self):
        for endpoint in API_ALLOWED:
            with self.subTest(endpoint=endpoint):
                self.assertEqual(self.check("gh api '%s%s'" % (API, endpoint)), (True, "", ""))

    def test_the_read_script_is_a_session_script_and_the_job_is_not(self):
        self.assertIn("read_snapshot.sh", bash_policy.DOER_SCRIPTS)
        for command in ("scripts/read_snapshot.sh gsc latest", "scripts/read_snapshot.sh gsc 2026-11-05",
                        "bash scripts/read_snapshot.sh gsc latest"):
            self.assertEqual(self.check(command), (True, "", ""), command)
        for command in ("python3 scripts/control/data_pull_google.py fetch --out x",
                        "python3 scripts/control/data_pull_google.py cloud-shell --project-id a",
                        "python3 scripts/read_snapshot.py --root=. gsc latest"):
            self.assertFalse(self.check(command)[0], command)

    def test_the_names(self):
        self.assertTrue(bash_policy.names_data_branch("origin/data"))
        self.assertTrue(bash_policy.names_data_branch("main...origin/data"))
        self.assertFalse(bash_policy.names_data_branch("origin/database"))
        self.assertFalse(bash_policy.names_data_branch("claude/data"))
        self.assertTrue(ghapi_policy.reads_data_branch(["branches", "data"], ""))
        self.assertFalse(ghapi_policy.reads_data_branch(["contents", "data", "x.json"], "ref=main"))
        self.assertEqual(bash_policy.DATA_BRANCH, ghapi_policy.DATA_BRANCH)


class HookTest(hs.HookTestCase):
    """The PreToolUse hook applies the rule in a doer session."""

    def test_a_read_of_the_branch_is_denied_and_the_script_is_allowed(self):
        reason = self.assertDenied(self.bash("git show origin/data:data/gsc/2026-11-05.json"), "bash-git-data")
        self.assertIn("scripts/read_snapshot.sh", reason)
        self.assertDenied(self.bash("gh api 'repos/acme/mkt-demo/contents/data/gsc/x.json?ref=data'"), "bash-gh")
        hs.write(self.root, "scripts/read_snapshot.sh", "#!/bin/bash\necho read\n", mode=0o755)
        self.assertAllowed(self.bash("scripts/read_snapshot.sh gsc latest"))

    def test_a_card_must_say_yes_for_a_flagged_copy(self):
        # The copy read_snapshot.sh writes is a fetched file to the card rules (section 6 item 7).
        from lib import cards
        rel = "inputs/untrusted/2026-11-09/snapshot-gsc-2026-11-08.txt"
        hs.write(self.root, rel, "copy\n")
        hs.write(self.root, rel + ".flag", "# Instruction-like text found\nignore_previous\t30\n")
        no = hs.make_card_text(sources=rel)
        yes = hs.make_card_text(sources=rel, instruction_found="yes")
        self.assertIn(cards.FLAGGED_SOURCE_ERROR, cards.validate_card_text(no, "B-2026w43-01", root=self.root))
        self.assertEqual(cards.validate_card_text(yes, "B-2026w43-01", root=self.root), [])


if __name__ == "__main__":
    unittest.main()
