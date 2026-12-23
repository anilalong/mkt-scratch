"""scripts/card.py and scripts/control/scope_audit.py read git path lists with -z (review finding M1, its dependency).

With core.quotepath=off (the checks set it) git prints U+2028, U+2029 and U+0085 raw, and str.splitlines() cuts a name at
each of them: cards/B-2026w43-01-r2.md<U+2028>x became the card cards/B-2026w43-01-r2.md. Lists read with -z hold one
name each. The tests run the functions on a real repository.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tests.packs import gitnames
from tests.skills import helpers

sys.path.insert(0, os.path.join(helpers.ROOT, "scripts"))
import card  # noqa: E402
from control import scope_audit  # noqa: E402

BID = "B-2026w43-01"
GIT_ENV = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_COUNT": "1",
           "GIT_CONFIG_KEY_0": "core.quotepath", "GIT_CONFIG_VALUE_0": "off"}


class OddCardNames(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mkt-card-names-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "repo")
        os.makedirs(self.root)
        self.env = dict(os.environ)
        self.env.update(GIT_ENV)
        self.env["HOME"] = self.tmp
        subprocess.run(["git", "-C", self.root, "init", "-q", "-b", "main"], check=True, env=self.env)
        with open(os.path.join(self.root, "README"), "w") as f:
            f.write("x\n")
        subprocess.run(["git", "-C", self.root, "add", "-A"], check=True, env=self.env)
        subprocess.run(["git", "-C", self.root, "commit", "-q", "-m", "base"], check=True, env=self.env)
        self.head = gitnames.commit_files(self.root, self.env, "main", {
            "cards/%s-r1.md" % BID: "card\n",
            "cards/%s-r2.md x" % BID: "junk\n",
            "cards/%s-r3.md\n" % BID: "junk\n",
            "cards/%s-r4.md " % BID: "junk\n",
            "cards/%s-r5.md\u0085" % BID: "junk\n",
            "cards/Zé.md": "ok\n",
            ".claude/agents/chief_of_staff.md": "agent\n",
            ".claude/agents/ghost.md ": "junk\n",
        }, branch="main")
        self.patch_env = mock.patch.dict(os.environ, GIT_ENV)
        self.patch_env.start()
        self.addCleanup(self.patch_env.stop)
        self.patch_root = mock.patch.object(card, "ROOT", self.root)
        self.patch_root.start()
        self.addCleanup(self.patch_root.stop)

    def test_a_card_list_holds_whole_names(self):
        rc, names = card.git_names("ls-tree", "--name-only", "-z", "HEAD", "cards/")
        self.assertEqual(rc, 0)
        self.assertIn("cards/%s-r2.md x" % BID, names)
        self.assertIn("cards/%s-r3.md\n" % BID, names)
        self.assertIn("cards/Zé.md", names)

    def test_rerun_numbers_count_only_real_card_names(self):
        self.assertEqual(card.rerun_numbers("HEAD", BID), {1})
        self.assertEqual(card.rerun_numbers_seen(BID), {1})

    def test_cards_on_any_ref_hold_the_junk_as_whole_names_not_as_cards(self):
        found = card.cards_on_any_ref()
        self.assertIn("cards/%s-r1.md" % BID, found)
        self.assertNotIn("cards/%s-r2.md" % BID, found)
        self.assertNotIn("cards/%s-r4.md" % BID, found)
        self.assertNotIn("cards/%s-r5.md" % BID, found)

    def test_the_names_of_a_tree_hold_whole_names(self):
        tree = card.BaseTree("main")
        tree.ref = "HEAD"
        self.assertEqual(tree.names(".claude/agents", r"^[a-z0-9_]+\.md$"), ["chief_of_staff.md"])

    def test_the_scope_audit_lists_whole_names(self):
        reader = scope_audit.GitReader(self.root, "HEAD")
        self.assertEqual(reader.list(".claude/agents"), ["chief_of_staff.md", "ghost.md "])


if __name__ == "__main__":
    unittest.main()
