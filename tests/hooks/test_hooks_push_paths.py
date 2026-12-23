"""PreToolUse checks the paths that git add, git commit and git push carry (review finding on the eng pack: a file
can change on disk without the Write tool). The marketing pack gets the same rules: an owner path never reaches a
claude/ branch, and a wake or pause (a pure rename between agents-dormant/ and .claude/agents/) still pushes."""

import os
import unittest

from tests.hooks import support

BRANCH = "claude/make/2026-10-21/B-2026w43-01"


class PushPaths(support.HookTestCase):

    def setUp(self):
        super(PushPaths, self).setUp()
        support.write(self.root, "agents-dormant/seo_specialist.md", "# seo\n")
        support.write(self.root, ".gitignore", "__pycache__/\n")  # as the template's own .gitignore
        support.git_init(self.root)
        support.git(self.root, "update-ref", "refs/remotes/origin/main", "main")
        support.git(self.root, "checkout", "-q", "-b", BRANCH)

    def commit(self, msg="change"):
        support.git(self.root, "add", "-A")
        support.git(self.root, "commit", "-q", "-m", msg)

    def test_a_draft_pushes(self):
        support.write(self.root, "drafts/a.md", "draft\n")
        self.assertAllowed(self.bash("git add drafts"))
        self.commit()
        self.assertAllowed(self.bash("git push origin HEAD:%s" % BRANCH))

    def test_an_owner_path_is_denied_at_add_commit_and_push(self):
        support.write(self.root, "scripts/card.sh", "#!/bin/bash\necho changed\n")
        support.write(self.root, "guardrails.yaml", "rows: []\n")
        self.assertDenied(self.bash("git add -A"), "git-stage-path")
        self.assertDenied(self.bash("git add guardrails.yaml"), "git-stage-path")
        self.assertDenied(self.bash("git commit -am x"), "git-stage-path")
        self.commit()
        reason = self.assertDenied(self.bash("git push origin HEAD:%s" % BRANCH), "git-push-path")
        self.assertIn("guardrails.yaml", reason)

    def test_a_pure_wake_pushes_and_an_edited_one_does_not(self):
        support.git(self.root, "mv", "agents-dormant/seo_specialist.md", ".claude/agents/seo_specialist.md")
        self.assertAllowed(self.bash("git commit -m wake"))
        support.git(self.root, "commit", "-q", "-m", "wake")
        self.assertAllowed(self.bash("git push origin HEAD:%s" % BRANCH))
        with open(os.path.join(self.root, ".claude", "agents", "seo_specialist.md"), "a", encoding="utf-8") as f:
            f.write("extra rule\n")
        self.commit("edit")
        self.assertDenied(self.bash("git push origin HEAD:%s" % BRANCH), "git-push-path")


if __name__ == "__main__":
    unittest.main()
