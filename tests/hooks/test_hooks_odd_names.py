"""The hooks and file names that no check may decide on (review finding M1, its dependency), in the marketing layout.

drafts/ is open to every claude/ branch, so a name below it was "always" whatever it held: a line feed, a carriage
return, U+2028, a bidi character or a trailing dot. The classes now make such a name owner (lib/pack.py bad_path_name):
the Write tool, git add, git commit, git push and git switch all stop at it.
"""

import os

from tests.hooks import support
from tests.packs import gitnames

BRANCH = "claude/make/2026-10-21/B-2026w43-01"

ON_DISK = [
    ("line feed", "drafts/a\nb.md"),
    ("carriage return", "drafts/a\rb.md"),
    ("tab", "drafts/a\tb.md"),
    ("U+2028", "drafts/a b.md"),
    ("right-to-left override", "drafts/a‮.md"),
    ("zero-width space", "drafts/a​.md"),
    ("trailing dot", "drafts/a.md."),
    ("trailing space", "drafts/a.md "),
    ("backslash", "drafts/a\\b.md"),
    ("division slash", "drafts∕a.md"),
    ("final line feed on a card", "cards/B-2026w43-01.md\n"),
]


class OddNames(support.HookTestCase):
    def setUp(self):
        super(OddNames, self).setUp()
        support.write(self.root, ".gitignore", "__pycache__/\n")
        support.git_init(self.root)
        support.git(self.root, "update-ref", "refs/remotes/origin/main", "main")
        support.git(self.root, "checkout", "-q", "-b", BRANCH)

    def env_git(self):
        e = dict(os.environ)
        e.update({"GIT_CONFIG_NOSYSTEM": "1", "HOME": os.path.dirname(self.root), "GIT_AUTHOR_NAME": "t",
                  "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"})
        return e

    def plumb(self, files, branch="odd"):
        return gitnames.commit_files(self.root, self.env_git(), "main", files, branch=branch)

    def test_a_plain_draft_still_works(self):
        support.write(self.root, "drafts/a.md", "draft\n")
        self.assertAllowed(self.pre("Write", {"file_path": os.path.join(self.root, "drafts", "b.md"), "content": "x"}))
        self.assertAllowed(self.bash("git add drafts"))

    def test_the_write_tool_refuses_every_odd_name(self):
        for label, rel in ON_DISK:
            with self.subTest(label):
                reason = self.assertDenied(self.pre("Write", {"file_path": os.path.join(self.root, rel), "content": "x"}),
                                           "write-path")
                for ch in "\n\r\t ‮​":
                    self.assertNotIn(ch, reason)

    def test_git_add_and_commit_refuse_every_odd_name(self):
        for label, rel in ON_DISK:
            with self.subTest(label):
                support.write(self.root, rel, "x\n")
                try:
                    self.assertDenied(self.bash("git add -A"), "git-stage-path")
                    self.assertDenied(self.bash("git add ."), "git-stage-path")
                    support.git(self.root, "add", "-A")
                    self.assertDenied(self.bash("git commit -m x"), "git-stage-path")
                finally:
                    support.git(self.root, "reset", "-q")
                    support.git(self.root, "clean", "-fdq")

    def test_git_push_and_switch_refuse_every_odd_name(self):
        for label, rel in ON_DISK + [("byte that is not UTF-8", "drafts/\udcff.md"), ("a .. part", "drafts/../scripts/x.sh")]:
            with self.subTest(label):
                other = "claude/make/2026-10-21/B-2026w43-09"
                self.plumb({rel: "x\n"}, branch=other)
                reason = self.assertDenied(self.bash("git push origin %s:%s" % (other, BRANCH)), "git-push-path")
                self.assertNotRegex(reason, r"[\x00-\x1f ‮​]")
                self.assertDenied(self.bash("git switch %s" % other), "git-tree-guard")
