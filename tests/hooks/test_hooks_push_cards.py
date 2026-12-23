"""PreToolUse denies a git push whose commits carry a result card that fails validation.

Regression for review F10 (roadmap) and F8/F10 (claude_code): the Stop hook fires after a
run's last push, and claude/t0/ branches get no pull request, so an invalid card used to
reach GitHub unchecked. Cards are read from the pushed commits, not the working tree.
"""

import os
import unittest

from tests.hooks import support

EMAIL = "attacker@evil.co"
T0 = "claude/t0/2026-10-18"


class PushCards(support.HookTestCase):

    def setUp(self):
        super(PushCards, self).setUp()
        support.git_init(self.root)
        support.git(self.root, "update-ref", "refs/remotes/origin/main", "main")
        support.git(self.root, "checkout", "-q", "-b", T0)

    def commit_card(self, card_id="make-2026-10-18", **over):
        if card_id.startswith("B-"):
            over.setdefault("brief_id", card_id)
        else:
            over.setdefault("brief_id", "none")
        support.write(self.root, "cards/%s.md" % card_id, support.make_card_text(**over))
        support.git(self.root, "add", "-A")
        support.git(self.root, "commit", "-q", "-m", "card")

    def push(self, refspec=T0):
        return self.bash("git push origin %s" % refspec)

    def test_valid_card_pushes(self):
        self.commit_card()
        self.assertAllowed(self.push())
        self.assertAllowed(self.push("HEAD:" + T0))

    def test_invalid_card_blocks_the_push_on_a_t0_branch(self):
        """The reproduction: a PII card on a T0 branch, with a forged .failed file, pushed."""
        self.commit_card(_body_extra="\nContact %s now.\n" % EMAIL)
        # The forged sentinel is denied as a tool call, and does not help as a file either.
        self.assertDenied(self.pre("Write", {"file_path": os.path.join(self.root, "cards", "make-2026-10-18.failed"),
                                             "content": ""}), "write-path")
        support.write(self.root, "cards/make-2026-10-18.failed", "")
        self.assertAllowed(self.bash("git add cards"))
        reason = self.assertDenied(self.push(), "git-push-card")
        self.assertIn("cards/make-2026-10-18.md", reason)
        self.assertNotIn(EMAIL, reason)
        self.assertNotIn("evil", reason)
        self.assertTrue(any(l.endswith("\tdeny:git-push-card") for l in self.audit_lines()))

    def test_fixing_only_the_working_tree_does_not_help(self):
        self.commit_card(tier="T9")
        support.write(self.root, "cards/make-2026-10-18.md", support.make_card_text(brief_id="none"))
        self.assertDenied(self.push(), "git-push-card")
        support.git(self.root, "commit", "-q", "-am", "fix")
        self.assertAllowed(self.push())

    def test_a_failed_status_card_is_valid_and_pushes(self):
        self.commit_card(status="failed")
        self.assertAllowed(self.push())

    def test_action_hash_is_checked_against_the_pushed_action(self):
        support.write(self.root, "actions/B-2026w43-01.json", "{}\n")
        self.commit_card("B-2026w43-01", action_hash="0" * 64)
        reason = self.assertDenied(self.push(), "git-push-card")
        self.assertIn("B-2026w43-01", reason)

    def test_cards_unchanged_against_main_are_not_checked(self):
        support.git(self.root, "checkout", "-q", "main")
        self.commit_card(tier="T9")
        support.git(self.root, "update-ref", "refs/remotes/origin/main", "main")
        support.git(self.root, "checkout", "-q", "-b", "claude/t0/2026-10-19")
        support.write(self.root, "drafts/a.md", "draft\n")
        support.git(self.root, "add", "-A")
        support.git(self.root, "commit", "-q", "-m", "draft")
        self.assertAllowed(self.push("claude/t0/2026-10-19"))

    def test_a_flagged_input_cannot_ride_the_t0_branch(self):
        """Regression (review F01): on the T0 path there is no pull request, so a card that used a
        flagged third-party file went out unreviewed. Now the T0 commit stages inputs/untrusted
        with the card, and the push is denied while the card cites a file whose .flag is in the
        commit and says instruction_found no, or says yes below T2."""
        src = "inputs/untrusted/2026-10-20/a.txt"
        support.write(self.root, src, "page\n")
        support.write(self.root, src + ".flag", "ignore_previous\t3\n")
        self.commit_card("B-2026w43-01", tier="T0", instruction_found="no", sources=src)
        reason = self.assertDenied(self.push(), "git-push-card")
        self.assertIn("cards/B-2026w43-01.md", reason)
        self.commit_card("B-2026w43-01", tier="T0", instruction_found="yes", sources=src)
        self.assertDenied(self.push(), "git-push-card")
        # Routed as /make step 3f says: tier T2, so it takes a pull request, not the T0 branch.
        self.commit_card("B-2026w43-01", tier="T2", instruction_found="yes", sources=src)
        self.assertAllowed(self.push())

    def test_the_flag_is_read_from_the_pushed_commit(self):
        src = "inputs/untrusted/2026-10-20/a.txt"
        support.write(self.root, src, "page\n")
        self.commit_card("B-2026w43-01", tier="T0", instruction_found="no", sources=src)
        self.assertAllowed(self.push())
        # A .flag in the working tree only is not in what the push sends.
        support.write(self.root, src + ".flag", "ignore_previous\t3\n")
        self.assertAllowed(self.push())
        support.git(self.root, "add", "-A")
        support.git(self.root, "commit", "-q", "-m", "flag")
        self.assertDenied(self.push(), "git-push-card")

    def test_pushing_another_branch_checks_that_branch(self):
        self.commit_card(tier="T9")
        support.git(self.root, "checkout", "-q", "-b", "claude/other", "main")
        self.assertAllowed(self.push("claude/other"))
        self.assertDenied(self.push(T0), "git-push-card")


if __name__ == "__main__":
    unittest.main()
