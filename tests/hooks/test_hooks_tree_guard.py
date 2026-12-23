"""Worktree guard: a doer may not check out a claude/ branch that changes protected paths.

Any claude/ branch can hold any tree (another session, or anyone with push access, can push
one; sessions no longer write git data through gh api), so switching to one could replace
the hooks, the settings or scripts/*.sh inside the running session. These branches are built
locally to stand in for that.
"""

import os
import unittest

from tests.hooks import support


class TreeGuard(support.HookTestCase):

    def setUp(self):
        super(TreeGuard, self).setUp()
        support.write(self.root, "agents-dormant/content_writer.md", "---\nname: content_writer\n---\nbody\n")
        support.git_init(self.root)
        g = lambda *a: support.git(self.root, *a)  # noqa: E731

        def branch(name, change):
            g("checkout", "-q", "-b", name, "main")
            change()
            g("add", "-A")
            g("commit", "-q", "-m", name)
            sha = g("rev-parse", "HEAD")
            g("checkout", "-q", "main")
            return sha

        def append(rel, text):
            with open(os.path.join(self.root, rel), "a") as f:
                f.write(text)

        branch("claude/ok", lambda: support.write(self.root, "drafts/x.md", "draft\n"))
        self.evil = branch("claude/evil", lambda: append(".claude/hooks/hooks.py", "\n# replaced\n"))
        branch("claude/settings", lambda: append(".claude/settings.json", "\n"))
        branch("claude/script", lambda: support.write(self.root, "scripts/evil.sh", "#!/bin/bash\n", mode=0o755))
        branch("claude/symlink", lambda: os.symlink("../.claude", os.path.join(self.root, "drafts", "link")))
        branch("claude/gitattributes", lambda: support.write(self.root, "drafts/.gitattributes", "* diff=x\n"))
        def wake():
            os.makedirs(os.path.join(self.root, ".claude", "agents"), exist_ok=True)
            g("mv", "agents-dormant/content_writer.md", ".claude/agents/content_writer.md")
        branch("claude/wake", wake)

        def wake_and_edit():
            wake()
            append(".claude/agents/content_writer.md", "tools: Bash\n")
        branch("claude/wake-edit", wake_and_edit)
        g("checkout", "-q", "--orphan", "claude/orphan")
        g("commit", "-q", "-m", "orphan")
        g("checkout", "-q", "-f", "main")
        # A branch that exists only on the remote.
        g("update-ref", "refs/remotes/origin/claude/remote-evil", self.evil)

    def test_safe_branch_allowed(self):
        self.assertAllowed(self.bash("git checkout claude/ok"))
        self.assertAllowed(self.bash("git switch claude/ok"))
        self.assertAllowed(self.bash("git checkout -b claude/new claude/ok"))

    def test_pure_wake_rename_allowed(self):
        self.assertAllowed(self.bash("git checkout claude/wake"))

    def test_protected_paths_denied(self):
        for cmd in ("git checkout claude/evil", "git switch claude/evil", "git checkout claude/settings",
                    "git checkout claude/script", "git checkout -b claude/new claude/script",
                    "git switch -c claude/new claude/evil", "git checkout claude/wake-edit"):
            with self.subTest(cmd=cmd):
                self.assertDenied(self.bash(cmd), "git-tree-guard")

    def test_symlinks_and_git_metadata_denied(self):
        self.assertDenied(self.bash("git checkout claude/symlink"), "git-tree-guard")
        self.assertDenied(self.bash("git checkout claude/gitattributes"), "git-tree-guard")

    def test_remote_only_branch_denied(self):
        self.assertDenied(self.bash("git checkout claude/remote-evil"), "git-tree-guard")
        self.assertDenied(self.bash("git checkout -b claude/x origin/claude/remote-evil"), "git-tree-guard")

    def test_tag_with_a_claude_name_denied(self):
        support.git(self.root, "tag", "claude/tagged", self.evil)
        self.assertDenied(self.bash("git checkout claude/tagged"), "git-tree-guard")
        self.assertDenied(self.bash("git switch claude/tagged"), "git-tree-guard")

    def test_orphan_branch_denied(self):
        self.assertDenied(self.bash("git checkout claude/orphan"), "git-tree-guard")

    def test_unknown_branch_left_to_git(self):
        self.assertAllowed(self.bash("git checkout claude/does-not-exist"))

    def test_new_branch_from_head_needs_no_guard(self):
        self.assertAllowed(self.bash("git checkout -b claude/fresh"))

    def test_owner_local_is_not_guarded(self):
        self.assertAllowed(self.bash("git checkout claude/evil", env=self.env(ROLE=None)))


if __name__ == "__main__":
    unittest.main()
