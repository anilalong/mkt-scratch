"""A new department is a group of pods in the one pack (build package 0.3, a spike; COMPAT.md item 237).

The choice rests on two facts of the core: it accepts one pack file for each repository, and it fails
closed on two. If one of them changes, the choice needs a new look.
"""

import os
import re
import shutil
import tempfile
import unittest

from tests.docs import docs_util as du

from lib import pack  # noqa: E402  (docs_util puts scripts/ on the path)


class OnePackPerRepositoryTest(unittest.TestCase):
    def test_the_two_places_a_pack_file_may_sit(self):
        self.assertEqual(pack.PACK_FILES, ("pack.json", "eng/pack.json"))
        hooks = du.read(".claude/hooks/hooks.py")
        self.assertIn('\nPACK_FILES = ("pack.json", "eng/pack.json")\n', hooks)

    def test_the_loader_fails_closed_on_two_pack_files(self):
        repo = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, repo, True)
        os.makedirs(os.path.join(repo, "eng"))
        for rel in pack.PACK_FILES:
            with open(os.path.join(repo, *rel.split("/")), "w", encoding="utf-8") as f:
                f.write("{}\n")
        with self.assertRaises(pack.PackError) as caught:
            pack.locate(repo)
        self.assertIn("more than one pack file", str(caught.exception))
        self.assertIn('raise RuntimeError("more than one pack file', du.read(".claude/hooks/hooks.py"))

    def test_a_pack_file_elsewhere_is_not_a_pack(self):
        repo = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, repo, True)
        os.makedirs(os.path.join(repo, "fin"))
        for rel in ("pack.json", "fin/pack.json"):
            with open(os.path.join(repo, *rel.split("/")), "w", encoding="utf-8") as f:
                f.write("{}\n")
        self.assertEqual(pack.locate(repo), "pack.json")


class CompatItemTest(unittest.TestCase):
    def test_compat_item(self):
        secs, _ = du.sections(du.read("COMPAT.md"))
        items = [l for l in secs["3. Interpretations and deviations"].split("\n") if l.startswith("237. ")]
        self.assertEqual(len(items), 1)
        item = items[0]
        for needle in ("owner branch `owner/aw-0-3-departments`", "build package 0.3", "**Choice: pods.**",
                       "one pack for each repository", "Engineering stays a pack",
                       "**Cost of pods, which is package 2.1:**", "`FIRST_PHASE_CAP`, `CAP_BEFORE` and `CAP_AFTER`",
                       "`wake-phase`", "`control/trust.yaml must list each agent`", "`MEMORY_SECTIONS`",
                       "**Why packs lose:**", "were not run again", "`tests/docs/test_docs_departments.py`"):
            with self.subTest(needle=needle):
                self.assertIn(needle, item)
        # Every script the item names exists.
        for rel in sorted(set(re.findall(r"`((?:scripts|\.claude)/[A-Za-z0-9_./-]+\.py)`", item))):
            with self.subTest(file=rel):
                self.assertTrue(os.path.isfile(du.path(rel)))


if __name__ == "__main__":
    unittest.main()
