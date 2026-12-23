"""The hooks with a rerun: a doer session may write the rerun's paths and run its git commands,
the Stop hook and the git-push card rule validate cards/<brief_id>-r<n>.md with the rerun rules.
No hook changed for this; lib.cards carries the rerun card id."""

import os

from tests.hooks import support

BID = "B-2026w43-01"
CARD = BID + "-r1"
BRANCH = "claude/rerun/2026-10-27/" + BID
OWN = "drafts/rerun/%s/r1/canvas-v1.md" % BID


class RerunHooks(support.HookTestCase):
    def setUp(self):
        super(RerunHooks, self).setUp()
        support.git_init(self.root)
        support.git(self.root, "update-ref", "refs/remotes/origin/main", "main")
        support.git(self.root, "checkout", "-q", "-b", BRANCH)

    def card(self, **over):
        over.setdefault("brief_id", BID)
        over.setdefault("agent", "head_pmm")
        over.setdefault("sources", "briefs/%s.md, memory/01-product-facts.md, %s" % (BID, OWN))
        return support.write(self.root, "cards/%s.md" % CARD, support.make_card_text(**over))

    def commit(self):
        support.git(self.root, "add", "-A")
        support.git(self.root, "commit", "-q", "-m", "rerun")

    def test_a_doer_may_write_the_rerun_paths(self):
        for rel in (OWN, "drafts/rerun/%s/manifest.md" % BID, "cards/%s.md" % CARD):
            with self.subTest(path=rel):
                self.assertAllowed(self.pre("Write", {"file_path": os.path.join(self.root, rel), "content": "x\n"},
                                            agent_type=None))
        self.assertAllowed(self.pre("Write", {"file_path": os.path.join(self.root, OWN), "content": "x\n"},
                                    agent_type="head_pmm"))

    def test_the_rerun_git_commands_pass_the_hook(self):
        for cmd in ("git switch -c %s origin/main" % BRANCH, "git switch %s" % BRANCH, "git status --short",
                    "git restore memory", "git restore drafts",
                    "git add drafts/rerun/%s cards/%s.md" % (BID, CARD), 'git commit -m "Rerun %s blind"' % BID):
            with self.subTest(command=cmd):
                self.assertAllowed(self.bash(cmd))
        self.card()
        self.commit()
        self.assertAllowed(self.bash("git push origin %s" % BRANCH))

    def test_stop_accepts_a_valid_rerun_card(self):
        self.card()
        r = self.stop()
        self.assertEqual((r.code, r.stdout), (0, ""), r)

    def test_stop_blocks_a_done_rerun_card_that_read_the_earlier_card(self):
        self.card(sources="briefs/%s.md, cards/%s.md" % (BID, BID))
        out = self.stop().json()
        self.assertEqual(out["decision"], "block")
        self.assertIn("a blind rerun reads none of them", out["reason"])
        self.card(sources="briefs/%s.md, cards/%s.md" % (BID, BID), status="failed")
        self.assertEqual(self.stop(session="other").stdout, "")

    def test_push_is_denied_for_a_rerun_card_with_an_action_hash(self):
        support.write(self.root, "actions/%s.json" % BID, "{}\n")
        self.card(action_hash="0" * 64)
        self.commit()
        reason = self.assertDenied(self.bash("git push origin %s" % BRANCH), "git-push-card")
        self.assertIn("cards/%s.md" % CARD, reason)
        self.card()
        self.commit()
        self.assertAllowed(self.bash("git push origin %s" % BRANCH))

    def test_push_is_denied_for_a_rerun_card_of_another_brief(self):
        self.card(brief_id="B-2026w43-02")
        self.commit()
        self.assertDenied(self.bash("git push origin %s" % BRANCH), "git-push-card")


if __name__ == "__main__":
    import unittest
    unittest.main()
