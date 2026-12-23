"""Links in the Day 0 documents resolve.

Checks the four owner documents (runbooks/day0.md, docs/before-day0.md,
COMPAT.md, docs/build-status.md):

- every relative link points to a file inside the repository that exists, and
  every #anchor names a heading of the target document;
- a target that another builder writes and that does not exist yet is skipped
  with a message; any other missing target fails (it is a typo);
- every scripts/<name>.sh named in a code span is a known script.

No network: http(s) links are not fetched.
"""

import os
import re
import unittest

from tests.docs import docs_util as du


def _classify_missing(rel):
    if rel in du.EXPECTED_FROM_OTHER_BUILDERS:
        return "other-builder"
    return "missing"


class OwnedDocsExistTest(unittest.TestCase):
    def test_owned_docs_exist(self):
        for rel in du.OWNED_DOCS:
            with self.subTest(doc=rel):
                self.assertTrue(os.path.isfile(du.path(rel)), "%s is missing" % rel)

    def test_base_files_exist(self):
        for rel in du.BASE_FILES:
            with self.subTest(file=rel):
                self.assertTrue(os.path.isfile(du.path(rel)), "%s is missing" % rel)


class LinksResolveTest(unittest.TestCase):
    def _check_doc(self, doc, problems, deferred, outside):
        text = du.read(doc)
        doc_dir = os.path.dirname(du.path(doc))
        own_anchors = du.anchors(text)
        for lineno, target in du.links(text):
            where = "%s:%d -> %s" % (doc, lineno, target)
            if re.match(r"^(https?|mailto):", target):
                continue
            if target.startswith("#"):
                if target[1:] not in own_anchors:
                    problems.append("%s: no heading with this anchor" % where)
                continue
            file_part, _, anchor = target.partition("#")
            if file_part.startswith("/"):
                abs_target = os.path.normpath(file_part)
            else:
                abs_target = os.path.normpath(os.path.join(doc_dir, file_part))
            root = os.path.normpath(du.ROOT)
            if not (abs_target == root or abs_target.startswith(root + os.sep)):
                # Outside the repository, for example the hook-spike kit on the
                # owner's machine. Check it only where it exists.
                if not os.path.exists(abs_target):
                    outside.append(where)
                continue
            rel = os.path.relpath(abs_target, root).replace(os.sep, "/")
            if not os.path.exists(abs_target):
                if _classify_missing(rel) == "other-builder":
                    deferred.append("%s (written by another builder, not there yet)" % where)
                else:
                    problems.append("%s: file does not exist" % where)
                continue
            if anchor and rel.endswith(".md"):
                if anchor not in du.anchors(du.read(rel)):
                    problems.append("%s: no heading with this anchor in %s" % (where, rel))

    def test_links_resolve(self):
        problems, deferred, outside = [], [], []
        for doc in du.OWNED_DOCS:
            if os.path.isfile(du.path(doc)):
                self._check_doc(doc, problems, deferred, outside)
        self.assertEqual(problems, [], "broken links:\n" + "\n".join(problems))
        notes = deferred + ["%s (outside the repository, not on this machine)" % o for o in outside]
        if notes:
            self.skipTest("links not checked yet:\n" + "\n".join(notes))

    def test_docs_link_each_other(self):
        day0 = du.read("runbooks/day0.md")
        before = du.read("docs/before-day0.md")
        compat = du.read("COMPAT.md")
        self.assertIn("(../COMPAT.md)", day0)
        self.assertIn("(../docs/before-day0.md)", day0)
        self.assertIn("(../runbooks/day0.md)", before)
        self.assertIn("(runbooks/day0.md)", compat)

    def test_hook_spike_readme_linked(self):
        day0 = du.read("runbooks/day0.md")
        self.assertIn("(/Users/anil/Dev/Marketing/hook-spike/README.md)", day0)


class ScriptNamesTest(unittest.TestCase):
    """Every scripts/<name>.sh or .py named in the owner docs is a known script."""

    def test_script_names_known(self):
        known = set(p for p in du.EXPECTED_FROM_OTHER_BUILDERS if p.startswith("scripts/"))
        # Scripts the roadmap plans for later phases (for example scripts/gen_agents.py in P3)
        # may be named before they exist.
        planned = set(re.findall(r"scripts/[A-Za-z0-9_]+\.(?:sh|py)", du.read("docs/roadmap.md")))
        unknown, deferred = [], []
        for doc in du.OWNED_DOCS:
            if not os.path.isfile(du.path(doc)):
                continue
            for name in sorted(set(re.findall(r"scripts/[A-Za-z0-9_]+\.(?:sh|py)", du.read(doc)))):
                if os.path.isfile(du.path(name)):
                    continue
                if name in planned and name not in known:
                    continue
                if name in known:
                    deferred.append("%s names %s (another builder's file, not there yet)" % (doc, name))
                else:
                    unknown.append("%s names %s, which is neither present nor expected" % (doc, name))
        self.assertEqual(unknown, [], "\n".join(unknown))
        if deferred:
            self.skipTest("\n".join(deferred))


class AnchorHelperTest(unittest.TestCase):
    def test_slug(self):
        self.assertEqual(du.slug("If the spike fails"), "if-the-spike-fails")
        self.assertEqual(du.slug("Step 1. Hook spike (30 minutes)"), "step-1-hook-spike-30-minutes")
        self.assertEqual(du.slug("2. Day 0 results"), "2-day-0-results")
        self.assertEqual(du.slug("Create `mkt-bot`"), "create-mkt-bot")

    def test_links_skip_code(self):
        text = "a [x](y.md) `[z](w.md)`\n```\n[q](r.md)\n```\n<https://example.com>"
        self.assertEqual([t for _, t in du.links(text)], ["y.md", "https://example.com"])


if __name__ == "__main__":
    unittest.main()
