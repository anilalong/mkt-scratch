"""scripts/template_sync.py and file names that hold a line break (review finding M1, its dependency).

The sync reads the template's tree with -z, so a name with a line feed is one name. Its history of deleted paths used
git log --name-only without -z and cut every name at a line break (and git quoted the rest); it reads -z now. And it
never writes a name that lib/pack.py bad_path_name refuses into another repository: the owner renames it in the template.
"""

import os

from tests.packs import support as ps
from tests.packs import test_packs_template_sync as base
from tests.phase5 import support
from tests.phase5 import test_phase5_template_sync as marketing

import template_sync as ts  # noqa: E402


class PackSyncNamesTest(base.PackSyncCase):
    def test_a_template_file_with_a_line_feed_stops_the_install(self):
        self.write(self.tpl, "packs/eng/files/eng/policy/odd\nname.md", "x\n")
        self.commit_all(self.tpl, "odd name")
        code, out, err = self.sync()
        self.assertEqual(code, 2, out + err)
        self.assertIn("the sync never writes such a name", err)
        self.assertIn("odd\\nname.md", err)               # written with an escape, not as a second line
        self.assertNotIn("odd\nname.md", err)
        self.assertNotIn("refs/heads/" + base.BRANCH, self.refs(self.prod))
        self.assertEqual(self.git(self.prod, "status", "--porcelain"), "")

    def test_each_odd_name_stops_the_install(self):
        for name in ("a\rb.md", "a\tb.md", "a b.md", "a‮b.md", "a​b.md", "a\\b.md", "a∕b.md", "a.md.", "a.md "):
            with self.subTest(name=ascii(name)):
                self.write(self.tpl, "packs/eng/files/eng/policy/" + name, "x\n")
                self.commit_all(self.tpl, "odd")
                code, out, err = self.sync()
                self.assertEqual(code, 2, out + err)
                self.assertIn("the sync never writes such a name", err)
                self.remove(self.tpl, "packs/eng/files/eng/policy/" + name)
                self.commit_all(self.tpl, "back")

    def test_plain_unusual_names_install(self):
        self.write(self.tpl, "packs/eng/files/eng/policy/Zaż\xf3łć gęślą.md", "x\n")
        self.commit_all(self.tpl, "plain")
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)

    def test_the_history_of_a_path_with_a_line_break_is_read_whole(self):
        names = ["packs/eng/files/eng/old\nname.md", "packs/eng/files/eng/old name.md", "packs/eng/files/eng/plain.md"]
        for n in names:
            self.write(self.tpl, n, "x\n")
        self.commit_all(self.tpl, "add")
        for n in names:
            self.remove(self.tpl, n)
        sha = self.commit_all(self.tpl, "remove")
        held = ts._history_paths(self.tpl, sha, ["packs/eng/files"])
        for n in names:
            self.assertIn(n, held)
        self.assertFalse([p for p in held if p.startswith('"') or p.endswith('"')], held)

    def test_pack_targets_names_the_odd_target(self):
        pk = ps.eng_pack()
        targets, errors = ts.pack_targets(pk.install, ["packs/eng/files/eng/policy/a\nb.md", "packs/eng/files/eng/policy/ok.md"])
        self.assertEqual(sorted(targets), ["eng/policy/ok.md"])
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("whose name holds a control character", errors[0])
        self.assertNotIn("\n", errors[0])


class MarketingSyncNamesTest(marketing.SyncCase):
    def test_a_template_file_with_a_line_feed_stops_the_sync(self):
        self.template_change(edits={"scripts/odd\nname.sh": "#!/bin/bash\necho odd\n"})
        code, out, err = self.sync()
        self.assertEqual(code, 2, out + err)
        self.assertIn("The sync never copies such a name", err)
        self.assertIn("scripts/odd\\nname.sh", err)
        self.assertNotIn("refs/heads/" + marketing.BRANCH, self.git(self.prod, "for-each-ref", "--format=%(refname)"))

    def test_a_plain_change_still_syncs(self):
        self.template_change(edits={"scripts/tool.sh": "#!/bin/bash\necho v2\n"}, executable=("scripts/tool.sh",))
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
