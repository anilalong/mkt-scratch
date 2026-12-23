"""File names that no path check may decide on (review finding M1 and its dependency: what the checks do with a name
that holds a line break).

lib/pack.py bad_path_name refuses a name with a control character (a line feed, a carriage return, a tab, an escape),
U+2028 or U+2029, an invisible or direction-changing character (it includes the Hangul fillers, the variation selectors
and the tag characters), a blank other than a plain space (category Zs), a private-use character, a byte that is not
UTF-8, a backslash, a look-alike of a slash, a part that is empty, . or .. or ends in a dot or a space, a .git or
git~1 part, a part over 255 characters or a path over 500 (counted in UTF-16 units). The path classes make such a name
owner, in the marketing classes and in the eng pack's. The glob matcher lets ** match a line break. The end anchors of
the path regular expressions are \\Z, never $ (which matches before a final line feed).

Owner Desk (src/core/paths.ts, oddNameReason) has the same rule. tests/fixtures/path_names.json is the list of names and
verdicts that both must agree on (SharedListTest below; Desk can load the same file).
"""

import json
import os
import sys
import unicodedata
import unittest

from tests.packs import support
from tests.packs_eng import support as eng_support

from lib import bash_policy, pack, paths  # noqa: E402

sys.path.insert(0, os.path.join(support.SCRIPTS))
from control import merge_audit  # noqa: E402

# (path, a word the reason must contain)
BAD = [
    ("docs/a\nb.md", "control"),
    ("docs/a\rb.md", "control"),
    ("docs/a\tb.md", "control"),
    ("docs/a\x1bb.md", "control"),
    ("docs/a\x7fb.md", "control"),
    ("docs/a\x85b.md", "control"),
    (".github/workflows/pwn\n.yml", "control"),
    ("docs/trailing.md\n", "control"),
    ("packages/licence/evil .ts", "separator"),
    ("packages/licence/evil .ts", "separator"),
    ("docs/a‮b.md", "invisible"),
    ("docs/a‪b.md", "invisible"),
    ("docs/a⁦b.md", "invisible"),
    ("docs/a‎b.md", "invisible"),
    ("docs/a؜b.md", "invisible"),
    ("docs/a​b.md", "invisible"),
    ("docs/a‍b.md", "invisible"),
    ("docs/a﻿b.md", "invisible"),
    ("docs/a­b.md", "invisible"),
    ("docs/a\udcffb.md", "UTF-8"),
    ("docs/\udc80", "UTF-8"),
    ("docs/a\ufffdb.md", "UTF-8"),
    (".github\\workflows\\ci.yml", "backslash"),
    ("docs/a\\b.md", "backslash"),
    (".github∕workflows∕ci.yml", "slash"),
    ("docs⁄a.md", "slash"),
    ("docs／a.md", "slash"),
    ("docs⧸a.md", "slash"),
    ("docs╱a.md", "slash"),
    ("docs＼a.md", "slash"),
    ("docs/a//b.md", "empty"),
    ("/docs/a.md", "empty"),
    ("docs/a/", "empty"),
    ("docs/./a.md", "empty"),
    ("docs/../a.md", "empty"),
    ("..", "empty"),
    (".", "empty"),
    ("docs/a.md.", "dot or a space"),
    ("docs/a.md ", "dot or a space"),
    (".github/workflows/ci.yml.", "dot or a space"),
    (".github /workflows/ci.yml", "dot or a space"),
    ("docs/.git/config", ".git"),
    ("docs/.GIT/config", ".git"),
    ("docs/．", "folds"),
    ("docs/․", "folds"),
    ("docs/‥", "folds"),
    ("", "empty"),
    # The odd names of review N2 (2026-10-22): the NTFS short name of .git, letters that draw nothing, blanks that are
    # not a plain space, private-use characters, very long names. Owner Desk refuses them too.
    ("GIT~1/config", "git~"),
    ("docs/git~1", "git~"),
    ("docs/Git~12/x", "git~"),
    ("docs/a\u3164b.md", "invisible"),          # HANGUL FILLER
    ("docs/a\u115fb.md", "invisible"),          # HANGUL CHOSEONG FILLER
    ("docs/a\u1160b.md", "invisible"),          # HANGUL JUNGSEONG FILLER
    ("docs/a\uffa0b.md", "invisible"),          # HALFWIDTH HANGUL FILLER
    ("docs/a\u034fb.md", "invisible"),          # COMBINING GRAPHEME JOINER
    ("docs/a\u17b4b.md", "invisible"),          # KHMER VOWEL INHERENT AQ
    ("docs/a\u180bb.md", "invisible"),          # MONGOLIAN FREE VARIATION SELECTOR ONE
    ("docs/a\ufe0fb.md", "invisible"),          # VARIATION SELECTOR-16
    ("docs/a\U000e0100b.md", "invisible"),      # VARIATION SELECTOR-17
    ("docs/a\u00a0b.md", "blank"),              # NO-BREAK SPACE
    ("docs/a\u3000b.md", "blank"),              # IDEOGRAPHIC SPACE
    ("docs/a\u202fb.md", "blank"),              # NARROW NO-BREAK SPACE
    ("docs/a\u2000b.md", "blank"),              # EN QUAD
    ("docs/a\u200ab.md", "blank"),              # HAIR SPACE
    ("docs/Screenshot 2026-01-01 at 10.00.00\u202fAM.png", "blank"),
    ("docs/a\ue000b.md", "private-use"),
    ("docs/a\U000f0000b.md", "private-use"),
    ("docs/" + "a" * 253 + ".md", "too long"),                      # a part of 256
    ("/".join(["a" * 200, "b" * 200, "c" * 99]), "too long"),         # a path of 501
    ("docs/" + "\U0001f600" * 128 + ".md", "too long"),              # 128 emoji = 256 UTF-16 units
]

# Names that real repositories hold, in other scripts too: none of them is odd.
GOOD = [
    "apps/web/src/pages/[lang]/privacy.astro", "packages/i18n/pt-br.json", ".github/workflows/ci.yml", ".gitignore",
    ".gitattributes", "docs/name with spaces.md", "docs/Zaż\xf3łć gęślą.md",
    "docs/日本語/ファイル.txt", "docs/emoji \U0001F600.md", "docs/Loading….md",
    "docs/Screenshot 2026-01-01 at 10.00.00 AM.png", "docs/.hidden", "docs/..b", "docs/b..c", "e2e/\xfc.spec.ts",
    "apps/web/public/.well-known/security.txt", "a/b.ts", "eng/cards/E-2026w45-01.md",
    "docs/" + "a" * 252 + ".md", "/".join(["a" * 200, "b" * 200, "c" * 98]), "docs/" + "\U0001f600" * 127 + "a",
    "docs/git~1.md", "docs/legit~1",
]

# Ordinary names that must stay plain: spaces inside a name, dots, dashes, letters of other scripts (the site's Arabic and
# Japanese files), an emoji. A rule that refused one of them would send a normal pull request to the owner.
ORDINARY = [
    "docs/name with spaces.md", "docs/two  spaces.md", "docs/my file (1).md", "docs/v1.2.3-release_notes.md",
    "docs/a...b", "docs/-dash.md", "docs/UPPER lower.MD", "docs/it's [v2] {x} #1 & 100%.md",
    "apps/web/src/i18n/ar.json", "apps/web/src/i18n/ja.json", "packages/i18n/pt-br.json",
    "docs/\u0645\u0631\u062d\u0628\u0627.md",                          # Arabic: marhaba
    "docs/ar/\u0627\u0644\u062e\u0635\u0648\u0635\u064a\u0629.md",   # Arabic folder and a name with a vowel mark
    "docs/\u0633\u0644\u0627\u0645 \u0639\u0627\u0644\u0645.md",     # Arabic with a plain space
    "docs/\u65e5\u672c\u8a9e.md",                                      # Japanese: nihongo
    "apps/web/src/content/ja/\u30d7\u30e9\u30a4\u30d0\u30b7\u30fc.md",  # katakana with the long vowel mark
    "docs/\u3072\u3089\u304c\u306a \u30ab\u30bf\u30ab\u30ca \u6f22\u5b57.md",
    "docs/\ud55c\uad6d\uc5b4.md", "docs/\u1112\u1161\u11ab.md",         # Korean, also as Hangul letters (not fillers)
    "docs/\u05e9\u05dc\u05d5\u05dd.md", "docs/\u041f\u0440\u0438\u0432\u0435\u0442.md",
    "docs/cafe\u0301.md",                                                 # e and a combining acute, as macOS writes it
    "docs/emoji \U0001f600.md", "docs/\U0001f389 launch.md", "docs/thumbs \U0001f44d\U0001f3fd.md",
    "docs/flag \U0001f1e9\U0001f1ea.md",
    ".gitignore", ".gitattributes", ".github/workflows/ci.yml", "docs/.hidden", "docs/..b",
    "docs/Screenshot 2026-01-01 at 10.00.00 AM.png",
]


class BadPathNameTest(unittest.TestCase):
    def test_the_odd_names_are_refused_with_a_reason(self):
        for path, word in BAD:
            with self.subTest(path=ascii(path)):
                reason = pack.bad_path_name(path)
                self.assertTrue(reason, "accepted %s" % ascii(path))
                self.assertIn(word, reason)

    def test_plain_names_pass(self):
        for path in GOOD:
            with self.subTest(path=ascii(path)):
                self.assertIsNone(pack.bad_path_name(path))

    def test_something_that_is_not_text_is_refused(self):
        for value in (None, b"docs/a.md", 5):
            with self.subTest(value=value):
                self.assertTrue(pack.bad_path_name(value))

    def test_the_real_tree_of_the_code_repository_holds_no_odd_name(self):
        # origin/main bc1c94f of airalong/unplugpdf: 1251 files. Not one may fail the new rule, or the check would
        # turn the first push to main red.
        tree = eng_support.real_tree()
        self.assertGreater(len(tree), 1000)
        self.assertEqual([p for p in tree if pack.bad_path_name(p)], [])

    def test_the_template_holds_no_odd_name(self):
        odd = [p for p in support.template_files() if pack.bad_path_name(p)]
        self.assertEqual(odd, [])


SHARED_LIST = os.path.join(support.ROOT, "tests", "fixtures", "path_names.json")


def shared_names():
    with open(SHARED_LIST, encoding="ascii") as f:
        return json.load(f)["names"]


class SharedListTest(unittest.TestCase):
    """tests/fixtures/path_names.json holds names and verdicts. Owner Desk's oddNameReason (src/core/paths.ts) must give
    the same verdict on every line; its test can load this file. The Python side is the one tested here."""

    def test_the_list_is_there_and_holds_both_kinds(self):
        names = shared_names()
        self.assertGreater(len([e for e in names if e["odd"]]), 80)
        self.assertGreater(len([e for e in names if not e["odd"]]), 40)
        for e in names:
            self.assertEqual(sorted(e), ["name", "odd", "why"])
            self.assertIsInstance(e["odd"], bool)
        self.assertEqual(len({e["name"] for e in names}), len(names), "a name is listed twice")

    def test_the_file_holds_only_ascii_so_no_invisible_character_sits_in_it(self):
        with open(SHARED_LIST, "rb") as f:
            data = f.read()
        data.decode("ascii")
        self.assertFalse(any(b < 0x20 and b != 0x0A for b in data))

    def test_every_name_gets_the_verdict_of_the_list(self):
        for e in shared_names():
            with self.subTest(why=e["why"], name=ascii(e["name"])[:90]):
                self.assertEqual(bool(pack.bad_path_name(e["name"])), e["odd"], pack.bad_path_name(e["name"]))

    def test_the_names_of_this_file_are_in_the_list_with_the_same_verdict(self):
        verdict = {e["name"]: e["odd"] for e in shared_names()}
        for path, _word in BAD:
            with self.subTest(path=ascii(path)[:90]):
                self.assertIs(verdict.get(path), True)
        for path in GOOD + ORDINARY:
            with self.subTest(path=ascii(path)[:90]):
                self.assertIs(verdict.get(path), False)

    def test_the_list_covers_the_cases_of_review_n2(self):
        odd = [e["name"] for e in shared_names() if e["odd"]]
        chars = {ch for name in odd for ch in name}
        for cp in (0x3164, 0x115F, 0x1160, 0xFFA0, 0x00A0, 0x3000, 0x202F, 0x2000, 0x200A, 0xE000, 0xF0000):
            with self.subTest(cp="U+%04X" % cp):
                self.assertIn(chr(cp), chars)
        self.assertTrue(any(part.lower().startswith("git~") for name in odd for part in name.split("/")))
        self.assertTrue(any(len(part) > 255 for name in odd for part in name.split("/")))
        self.assertTrue(any(len(name) > 500 for name in odd))


class NewOddNamesTest(unittest.TestCase):
    """Review N2: names that the rule let through and Owner Desk refused."""

    def reason(self, path):
        out = pack.bad_path_name(path)
        self.assertTrue(out, "accepted %s" % ascii(path))
        return out

    def test_the_short_name_of_a_git_folder_is_odd_in_any_case(self):
        for name in ("git~1", "GIT~1", "Git~2", "git~10", "git~0123456789"):
            with self.subTest(name=name):
                self.assertIn("git~", self.reason("docs/%s/config" % name))
                self.assertIn("git~", self.reason("docs/%s" % name))

    def test_a_name_that_only_looks_like_it_is_plain(self):
        for name in ("git~1.md", "legit~1", "mygit~1", "git~", "git~x", "git~\u0661", "xgit~1", ".git-notes", "gitignore"):
            with self.subTest(name=ascii(name)):
                self.assertIsNone(pack.bad_path_name("docs/" + name))

    def test_a_letter_that_draws_nothing_is_odd(self):
        for cp in (0x3164, 0x115F, 0x1160, 0xFFA0, 0x034F, 0x17B4, 0x17B5, 0x180B, 0x180E, 0xFE00, 0xFE0F, 0xE0100):
            with self.subTest(cp="U+%04X" % cp):
                self.assertIn("invisible", self.reason("docs/a%sb.md" % chr(cp)))

    def test_a_name_made_only_of_invisible_letters_is_odd(self):
        self.assertTrue(pack.bad_path_name("docs/\u3164.md"))
        self.assertTrue(pack.bad_path_name("\u3164/config"))
        self.assertTrue(pack.bad_path_name("packages/licence/\u3164\u3164.ts"))

    def test_a_blank_other_than_a_plain_space_is_odd(self):
        blanks = [0x00A0, 0x1680, 0x202F, 0x205F, 0x3000] + list(range(0x2000, 0x200B))
        for cp in blanks:
            with self.subTest(cp="U+%04X" % cp):
                self.assertEqual(unicodedata.category(chr(cp)), "Zs")
                self.assertIn("blank", self.reason("docs/a%sb.md" % chr(cp)))
                self.assertIn("blank", self.reason("docs/a%s" % chr(cp)))           # at the end of a name too

    def test_a_plain_space_inside_a_name_stays_plain(self):
        for path in ("docs/a b.md", "docs/a  b.md", "docs/ leading.md", "docs/a b/c d.md"):
            with self.subTest(path=path):
                self.assertIsNone(pack.bad_path_name(path))
        self.assertTrue(pack.bad_path_name("docs/trailing "))      # only a trailing one is odd

    def test_a_private_use_character_is_odd(self):
        for cp in (0xE000, 0xF8FF, 0xF0000, 0xFFFFD, 0x100000, 0x10FFFD):
            with self.subTest(cp="U+%04X" % cp):
                self.assertIn("private-use", self.reason("docs/a%sb.md" % chr(cp)))

    def test_the_limits_of_length_are_a_part_over_255_and_a_path_over_500(self):
        self.assertIsNone(pack.bad_path_name("a" * 255))
        self.assertIn("too long", self.reason("a" * 256))
        self.assertIsNone(pack.bad_path_name("docs/" + "b" * 255 + "/x.md"))
        self.assertIn("too long", self.reason("docs/" + "b" * 256 + "/x.md"))
        self.assertIsNone(pack.bad_path_name("/".join(["a" * 200, "b" * 200, "c" * 98])))          # 500
        self.assertIn("too long", self.reason("/".join(["a" * 200, "b" * 200, "c" * 99])))         # 501
        self.assertIn("too long", self.reason("/".join(["a" * 255, "b" * 255, "c" * 255])))

    def test_length_counts_utf16_units_as_owner_desk_does(self):
        # An emoji outside the basic plane is one character in Python and two units in JavaScript. 128 of them are 128
        # characters but 256 units, so the part is too long.
        emoji = "\U0001f600"
        self.assertEqual(len(emoji * 128), 128)
        self.assertIn("too long", self.reason("docs/" + emoji * 128))
        self.assertIsNone(pack.bad_path_name("docs/" + emoji * 127 + "a"))                      # 255 units
        self.assertIn("too long", self.reason("docs/" + emoji * 127 + "ab"))                    # 256 units
        self.assertIsNone(pack.bad_path_name("/".join([emoji * 124, emoji * 125])))             # 499 units in the path
        self.assertIn("too long", self.reason("/".join([emoji * 125, emoji * 125])))            # 501 units

    def test_a_name_with_a_byte_that_is_not_utf8_has_a_length_too(self):
        # surrogateescape: a lone surrogate must not break the length count (it is odd for its own reason first).
        self.assertTrue(pack.bad_path_name("docs/" + "\udcff" * 300))


class OrdinaryNamesTest(unittest.TestCase):
    """A rule that is too strict sends a normal pull request to the owner. These names must stay plain."""

    def test_ordinary_names_are_plain(self):
        for path in ORDINARY:
            with self.subTest(path=ascii(path)):
                self.assertIsNone(pack.bad_path_name(path))

    def test_a_name_in_arabic_or_japanese_keeps_its_class_in_the_eng_pack(self):
        eng = support.eng_pack()
        for path in ("apps/web/src/lib/\u0645\u0631\u062d\u0628\u0627.ts", "apps/web/src/lib/\u65e5\u672c\u8a9e.ts",
                     "apps/web/src/lib/emoji \U0001f600.ts", "apps/web/src/lib/two words.ts"):
            with self.subTest(path=ascii(path)):
                self.assertEqual(eng.path_policy().classify(path), "code")

    def test_a_name_with_spaces_dots_and_dashes_keeps_its_marketing_class(self):
        self.assertEqual(paths.classify("drafts/my post-1.0 final.md"), "always")
        self.assertEqual(paths.classify("drafts/\u65e5\u672c\u8a9e.md"), "always")
        self.assertEqual(paths.classify("drafts/\u0645\u0631\u062d\u0628\u0627.md"), "always")
        self.assertEqual(paths.classify("drafts/emoji \U0001f600.md"), "always")


class ClassesTest(unittest.TestCase):
    def setUp(self):
        self.eng = support.eng_pack()
        self.policy = self.eng.path_policy()

    def test_an_odd_name_is_owner_in_every_folder_of_the_eng_classes(self):
        for folder in ("apps/web/src/lib/", "apps/web/src/components/", "e2e/", "packages/ui/src/", "eng/cards/",
                       "eng/plan/", "eng/memory/", "apps/web/src/layouts/", ".github/workflows/", "docs/", "scripts/",
                       "packages/licence/", "x/"):
            for name, _word in (("x\n.ts", 0), ("x\r.ts", 0), ("x .ts", 0), ("x .ts", 0), ("x\t.ts", 0),
                                ("x‮.ts", 0), ("x\udcff.ts", 0), ("x\\y.ts", 0), ("x∕y.ts", 0), ("x.ts.", 0),
                                ("x\u00a0.ts", 0), ("x\u3000.ts", 0), ("x\u3164.ts", 0), ("x\ue000.ts", 0),
                                ("git~1/x.ts", 0), ("%s.ts" % ("x" * 256), 0)):
                with self.subTest(path=ascii(folder + name)):
                    self.assertEqual(self.policy.classify(folder + name), "owner")
                    self.assertEqual(paths.classify(folder + name, self.eng), "owner")
                    self.assertFalse(self.policy.is_doer_writable(folder + name))

    def test_the_same_names_without_the_oddity_keep_their_class(self):
        for path, want in (("apps/web/src/lib/x.ts", "code"), ("e2e/x.spec.ts", "code"), ("eng/cards/E-2026w45-01.md", "dept"),
                           ("apps/web/src/layouts/BaseLayout.astro", "gated"), (".github/workflows/ci.yml", "owner"),
                           ("apps/web/src/lib/Zaż\xf3łć.ts", "code")):
            with self.subTest(path=path):
                self.assertEqual(self.policy.classify(path), want)

    def test_the_marketing_classes_make_an_odd_name_owner(self):
        for path in ("drafts/a\nb.md", "drafts/a\rb.md", "drafts/a b.md", "cards/B-2026w43-01.md\n",
                     "memory/01-product-facts.md\n", "plan/a\tb.md", "briefs/x‮.md", "drafts\\a.md", "drafts/a.md.",
                     "memory/proposals/\udcff.md"):
            with self.subTest(path=ascii(path)):
                self.assertEqual(paths.classify(path), "owner")
                self.assertFalse(paths.is_doer_writable(path))
        self.assertEqual(paths.classify("drafts/a.md"), "always")
        self.assertTrue(paths.is_doer_writable("drafts/a.md"))

    def test_a_backslash_is_not_read_as_a_slash_by_the_write_check(self):
        # normalize() turns \ into /, so drafts\x.md would have read as drafts/x.md, a doer-writable path.
        self.assertFalse(paths.is_doer_writable("drafts\\x.md"))
        self.assertFalse(paths.is_doer_writable("/repo/drafts/a\nb.md", root="/repo"))
        self.assertTrue(paths.is_doer_writable("/repo/drafts/a.md", root="/repo"))

    def test_the_trailing_line_feed_does_not_make_an_agent_file(self):
        # $ matches before a final line feed; \Z does not.
        for rx in (paths.AGENT_RENAME_RE, paths.agent_rename_re(self.eng)):
            self.assertFalse(rx.match(".claude/agents/eng_lead.md\n"))
            self.assertTrue(rx.match(".claude/agents/eng_lead.md"))
        self.assertFalse(paths.MEMORY_SECTION_RE.match("memory/01-product-facts.md\n"))
        self.assertTrue(paths.MEMORY_SECTION_RE.match("memory/01-product-facts.md"))
        self.assertFalse(self.eng.card_path_re.match("eng/cards/E-2026w45-01.md\n"))
        self.assertTrue(self.eng.card_path_re.match("eng/cards/E-2026w45-01.md"))
        self.assertFalse(paths.is_script_only("cards/B-2026w43-01.failed\n"))

    def test_the_agent_rename_of_a_line_feed_name_is_not_a_wake(self):
        # The hook and the check treat a rename of agents-dormant/x.md to .claude/agents/x.md as a wake; the same with a
        # final line feed on the new name is a junk file, and it is owner.
        self.assertEqual(paths.classify(".claude/agents/eng_lead.md\n", self.eng), "owner")
        self.assertEqual(paths.classify("agents-dormant/chief_of_staff.md\n"), "owner")


class GlobTest(unittest.TestCase):
    def test_a_double_star_matches_a_line_break(self):
        for pattern, path in ((".github/**", ".github/workflows/pwn\n.yml"), ("docs/**", "docs/a\rb.md"),
                              ("docs/**", "docs/a b.md"), ("docs/**", "docs/a b/c.md"),
                              ("**/.claude/**", "a\nb/.claude/x"), ("**/.claude/**", "a/.claude/x\ny"),
                              ("packages/licence/**", "packages/licence/evil .ts"), ("a/*.ts", "a/b\n.ts"),
                              ("a/**", "a/\n"), ("a/**/c", "a/\n/c")):
            with self.subTest(pattern=pattern, path=ascii(path)):
                self.assertTrue(pack.glob_match(pattern, path))
                self.assertTrue(pack.glob_match(pattern, path, ignore_case=False))

    def test_the_other_rules_of_the_syntax_are_unchanged(self):
        self.assertFalse(pack.glob_match("a/*.ts", "a/b/c.ts"))
        self.assertFalse(pack.glob_match("a/*.ts", "a/b\n/c.ts"))
        self.assertFalse(pack.glob_match("a/**", "ab/c.ts"))
        self.assertFalse(pack.glob_match("a.ts", "a.ts\n"))
        self.assertFalse(pack.glob_match("a.ts", "a\nts"))

    def test_the_sensitive_owner_paths_of_the_audit_include_a_line_break_name(self):
        eng = support.eng_pack()
        for path in (".github/workflows/pwn\n.yml", ".claude/hooks/x\r.py", "eng/core/lib/x .py"):
            with self.subTest(path=ascii(path)):
                self.assertTrue(merge_audit.is_sensitive(path, eng))

    def test_the_audit_counts_an_odd_name_as_owner_only(self):
        eng = support.eng_pack()
        files = [{"filename": p} for p in ("apps/web/src/lib/x\r.ts", "apps/web/src/lib/x .ts",
                                           "apps/web/src/lib/x\udcff.ts", ".github/workflows/pwn\n.yml",
                                           "apps/web/src/lib/ok.ts")]
        owner, listed = merge_audit.owner_paths(files, eng)
        self.assertEqual(listed, 5)
        self.assertEqual(owner, ["apps/web/src/lib/x\r.ts", "apps/web/src/lib/x .ts", "apps/web/src/lib/x\udcff.ts",
                                 ".github/workflows/pwn\n.yml"])
        owner, _ = merge_audit.owner_paths([{"filename": "docs/ok.md", "previous_filename": "drafts/a\nb.md"}],
                                           pack.defaults())
        self.assertEqual(owner, ["docs/ok.md", "drafts/a\nb.md"])


class BashPolicyTest(unittest.TestCase):
    """A command cannot carry an odd character: bash_policy refuses control, invisible and unusual space characters and
    backslashes in any word, so a session cannot type such a name. The look-alike of a slash and a trailing dot pass the
    command rule; the git rules stop the file they name (classes owner), as the hook tests show."""

    def check(self, command):
        return bash_policy.check(command, "acme/mkt", "/repo")

    def test_a_word_with_an_odd_character_is_refused(self):
        for ch in ("\n", "\r", "\t", "\x1b", "\u2028", "\u2029", "\u202e", "\u200b", "\ufeff", "\u00a0", "\\"):
            with self.subTest(ch=ascii(ch)):
                ok, rule, _reason = self.check("git add 'drafts/a%sb.md'" % ch)
                self.assertFalse(ok)
                self.assertEqual(rule, "bash-chars")

    def test_a_plain_path_is_allowed(self):
        self.assertTrue(self.check("git add drafts/ok.md")[0])
        self.assertTrue(self.check("git add 'drafts/Za\u017c\xf3\u0142\u0107.md'")[0])


class SafeTextTest(unittest.TestCase):
    def test_a_plain_name_is_unchanged(self):
        for path in GOOD:
            self.assertEqual(pack.safe_text(path), path)

    def test_every_oddity_is_written_as_an_escape(self):
        self.assertEqual(pack.safe_text("a\nb\rc\td"), "a\\nb\\rc\\td")
        self.assertEqual(pack.safe_text("a\x1b[31mb"), "a\\x1b[31mb")
        self.assertEqual(pack.safe_text("a b c"), "a\\u2028b\\u2029c")
        self.assertEqual(pack.safe_text("a‮b​c"), "a\\u202eb\\u200bc")
        self.assertEqual(pack.safe_text("a\udcffb\udc80"), "a\\xffb\\x80")
        self.assertEqual(pack.safe_text("a\U000e0001b"), "a\\U000e0001b")

    def test_a_blank_that_looks_like_a_space_is_written_as_an_escape(self):
        # Printed raw, a no-break space or an ideographic space looks like the plain space in a log line.
        self.assertEqual(pack.safe_text("a b"), "a b")
        self.assertEqual(pack.safe_text("a\u00a0b\u3000c\u202fd\u2003e"), "a\\xa0b\\u3000c\\u202fd\\u2003e")

    def test_a_letter_that_draws_nothing_and_a_private_use_character_are_written_as_an_escape(self):
        self.assertEqual(pack.safe_text("a\u3164b\u115fc\u1160d\uffa0e"), "a\\u3164b\\u115fc\\u1160d\\uffa0e")
        self.assertEqual(pack.safe_text("a\ue000b\U000f0000c"), "a\\ue000b\\U000f0000c")
        self.assertEqual(pack.safe_text("a\ufe0fb\u034fc"), "a\\ufe0fb\\u034fc")

    def test_ordinary_text_is_not_changed(self):
        for text in ORDINARY:
            self.assertEqual(pack.safe_text(text), text)

    def test_the_result_has_no_line_break_and_encodes(self):
        for path, _word in BAD:
            out = pack.safe_text(path)
            self.assertNotRegex(out, r"[\x00-\x1f\x7f\x85\u00a0\u2028\u2029\u202f\u3000\u3164\ue000]")
            out.encode("utf-8")


if __name__ == "__main__":
    unittest.main()
