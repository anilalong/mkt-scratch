"""Code points that draw nothing, assigned or not (review 2, finding R2-L5).

About 3,700 code points that Unicode has not assigned yet are Default_Ignorable_Code_Point (U+2065, U+FFF0 to U+FFF8,
U+E0080 to U+E00FF, U+E01F0 to U+E0FFF). unicodedata calls them Cn, so the category tests of bad_path_name did not see
them, and docs/admin<U+E0080>.md passed as a plain name that a browser shows as docs/admin.md. lib/pack.py now lists the
whole Default_Ignorable_Code_Point property of Unicode 16.0.0 (_HIDDEN_RANGES). Owner Desk tests the same names through
tests/fixtures/path_names.json.
"""

import json
import os
import shutil
import subprocess
import unittest

from tests.packs import support as ps

from lib import pack  # noqa: E402

NODE = shutil.which("node")

# DerivedCoreProperties.txt of Unicode 16.0.0, Default_Ignorable_Code_Point; the code points not assigned in 16.0.0.
UNASSIGNED = ((0x2065, 0x2065), (0xFFF0, 0xFFF8), (0xE0000, 0xE0000), (0xE0002, 0xE001F), (0xE0080, 0xE00FF),
              (0xE01F0, 0xE0FFF))


def every(ranges):
    for lo, hi in ranges:
        for cp in range(lo, hi + 1):
            yield cp


class DefaultIgnorableTest(unittest.TestCase):
    def test_the_list_holds_4174_code_points(self):
        self.assertEqual(sum(hi - lo + 1 for lo, hi in pack._HIDDEN_RANGES), 4174)
        self.assertEqual(sum(hi - lo + 1 for lo, hi in UNASSIGNED), 3769)

    def test_every_code_point_of_the_list_makes_a_name_odd(self):
        plain = ["U+%04X" % cp for cp in every(pack._HIDDEN_RANGES) if pack.bad_path_name("docs/a%sb.md" % chr(cp)) is None]
        self.assertEqual(plain, [])

    def test_the_unassigned_ones_are_odd_whatever_the_unicode_version(self):
        for cp in every(UNASSIGNED):
            reason = pack.bad_path_name("docs/admin%s.md" % chr(cp))
            if reason is None or "invisible" not in reason:
                self.fail("U+%04X: %r" % (cp, reason))

    def test_the_probe_names(self):
        for cp in (0xE0080, 0x2065, 0xFFF0):
            with self.subTest(cp="U+%04X" % cp):
                self.assertIn("invisible", pack.bad_path_name("docs/admin%s.md" % chr(cp)))
                self.assertIn("invisible", pack.bad_path_name("apps/web/src/lib/x%s.ts" % chr(cp)))

    def test_near_misses_stay_plain(self):
        # Unassigned but not Default_Ignorable (a browser draws a box), and visible symbols and letters next to the list.
        for cp in (0xE1000, 0xFFFC, 0x2070, 0x1BCA4, 0x1D17B, 0x0131, 0x017F, 0x212A):
            with self.subTest(cp="U+%04X" % cp):
                self.assertIsNone(pack.bad_path_name("docs/a%sb.md" % chr(cp)))

    def test_safe_text_writes_them_as_escapes(self):
        self.assertEqual(pack.safe_text("docs/admin\U000E0080.md"), "docs/admin\\U000e0080.md")
        self.assertEqual(pack.safe_text("a\u2065b\ufff0c"), "a\\u2065b\\ufff0c")
        self.assertEqual(pack.safe_text("a\u0131b"), "a\u0131b")

    def test_the_shared_list_names_them(self):
        with open(os.path.join(ps.ROOT, "tests", "fixtures", "path_names.json"), encoding="ascii") as f:
            names = dict((n["name"], n["odd"]) for n in json.load(f)["names"])
        for cp in (0xE0080, 0x2065, 0xFFF0, 0xFFF8, 0xE00FF, 0xE01F0, 0xE0FFF, 0xE0000, 0xE0002):
            self.assertTrue(any(chr(cp) in name and odd for name, odd in names.items()), "U+%04X" % cp)
        self.assertIs(names["docs/a\U000E1000b.md"], False)

    @unittest.skipUnless(NODE, "node is not on PATH")
    def test_the_list_is_that_of_node(self):
        # Node's \p{Default_Ignorable_Code_Point} (Node 24 has Unicode 16.0), which Owner Desk uses, gives the same list.
        script = ("const di=/^\\p{Default_Ignorable_Code_Point}$/u, out=[];"
                  "for(let c=0;c<=0x10ffff;c++){if(c>=0xd800&&c<=0xdfff)continue;"
                  "if(di.test(String.fromCodePoint(c))){const l=out[out.length-1];if(l&&l[1]===c-1)l[1]=c;else out.push([c,c]);}}"
                  "console.log(JSON.stringify({ranges:out,unicode:process.versions.unicode}));")
        p = subprocess.run([NODE, "-e", script], stdout=subprocess.PIPE, universal_newlines=True, timeout=120)
        data = json.loads(p.stdout)
        if data["unicode"].split(".")[0] != "16":
            self.skipTest("node has Unicode %s; the list is that of 16.0" % data["unicode"])
        self.assertEqual([tuple(r) for r in data["ranges"]], list(pack._HIDDEN_RANGES))

    @unittest.skipUnless(NODE, "node is not on PATH")
    def test_privacy_guard_prints_them_as_escapes(self):
        guard = os.path.join(ps.ROOT, "packs", "eng", "files", "scripts", "privacy-guard.mjs")
        script = ("import(process.env.GUARD).then((m) => console.log(m.safeText('docs/admin\\u{E0080}.md a\\u3164b "
                  "a\\u2065b')))")
        env = dict(os.environ, GUARD=guard)
        p = subprocess.run([NODE, "--input-type=module", "-e", script], stdout=subprocess.PIPE, universal_newlines=True,
                           env=env, timeout=60)
        self.assertEqual(p.stdout.strip(), "docs/admin\\u{e0080}.md a\\u3164b a\\u2065b")


if __name__ == "__main__":
    unittest.main()
