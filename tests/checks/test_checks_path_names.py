"""protected-paths and file names that no check may decide on (review finding M1, its dependency).

A claude/ pull request that adds a file with a line feed, a carriage return, a tab, U+2028, a bidi or zero-width
character, a blank other than a plain space (a no-break space, the narrow no-break space of a macOS screenshot name), a
letter that draws nothing (a Hangul filler), a private-use character, a backslash, a look-alike of a slash, a byte that is
not UTF-8, a trailing dot or space, a .. part, a .git or git~1 part, or a name over 255 characters in a part or 500 in all
fails the rule bad-path-name. The commits are built with git plumbing (tests/packs/gitnames.py) in a real repository.
"""

import os
import re
import shutil
import tempfile
import unittest

from tests.checks.gitrepo import DATE, ROOT, TempRepo
from tests.packs import gitnames

from lib import spec  # noqa: E402

CHECK = "protected-paths"
MAKE = "claude/make/%s/B-2026w43-01" % DATE
PLAN = "claude/plan/" + DATE


def tearDownModule():
    TempRepo.cleanup_template()


ODD = [
    ("line feed in a workflow name", ".github/workflows/pwn\n.yml"),
    ("line feed in a drafts name", "drafts/a\nplan/foundation.md"),
    ("carriage return in a drafts name", "drafts/a\rb.md"),
    ("tab in a drafts name", "drafts/a\tb.md"),
    ("escape in a drafts name", "drafts/a\x1b[0m.md"),
    ("U+2028 in a drafts name", "drafts/a b.md"),
    ("U+2029 in a drafts name", "drafts/a b.md"),
    ("right-to-left override", "drafts/a‮.md"),
    ("zero-width space", "drafts/a​.md"),
    ("byte that is not UTF-8", "drafts/\udcff.md"),
    ("replacement character", "drafts/a\ufffd.md"),
    ("U+2028 in a licence name", "packages/licence/evil\u2028.ts"),
    ("backslash", "drafts\\a.md"),
    ("division slash", "drafts∕a.md"),
    ("trailing dot", "drafts/a.md."),
    ("trailing space", "drafts/a.md "),
    ("final line feed on a card", "cards/B-2026w43-01.md\n"),
    ("final line feed on a memory section", "memory/01-product-facts.md\n"),
    ("final line feed on an agent file", ".claude/agents/chief_of_staff.md\n"),
    ("final line feed on a plan file", "plan/foundation.md\n"),
    ("a .. part", "drafts/../scripts/x.sh"),
    ("a . part", "drafts/./a.md"),
    ("a .git part", "drafts/.git/config"),
    # Review N2: Owner Desk refused these and the rule did not.
    ("a git~1 folder (the NTFS short name of .git)", "drafts/GIT~1/config"),
    ("a git~1 file", "drafts/git~1"),
    ("no-break space in a drafts name", "drafts/a\u00a0.md"),
    ("ideographic space in a drafts name", "drafts/a\u3000.md"),
    ("narrow no-break space (a macOS screenshot name)", "drafts/Screenshot 10.00.00\u202fAM.md"),
    ("em space in a drafts name", "drafts/a\u2003.md"),
    ("Hangul filler in a drafts name", "drafts/a\u3164.md"),
    ("Hangul filler as the whole name", "drafts/\u3164.md"),
    ("halfwidth Hangul filler in a drafts name", "drafts/a\uffa0.md"),
    ("Hangul jungseong filler in a licence name", "packages/licence/key\u1160.ts"),
    ("Hangul choseong filler in a drafts name", "drafts/a\u115f.md"),
    ("private-use character in a drafts name", "drafts/a\ue000.md"),
    ("private-use character from plane 15", "drafts/a\U000f0000.md"),
    ("variation selector in a drafts name", "drafts/a\ufe0f.md"),
    ("a part of 256 characters", "drafts/" + "a" * 253 + ".md"),
    ("a path of 501 characters", "/".join(["drafts", "b" * 200, "c" * 200, "d" * 89 + ".md"])),
]


class PathNamesCase(unittest.TestCase):
    def setUp(self):
        self.repo = TempRepo.from_template()
        self.addCleanup(self.repo.close)
        self.count = 0

    def next_branch(self):
        self.count += 1
        return "claude/make/%s/B-2026w43-%02d" % (DATE, self.count)

    def odd(self, files, branch, **kw):
        return gitnames.commit_files(self.repo.path, self.repo.env(), "main", files, branch=branch, **kw)

    def check(self, files, branch=MAKE, labels=None, extra_env=None):
        self.odd(files, branch)
        return self.repo.run_check(CHECK, branch, head=branch, labels=labels, now=DATE, extra_env=extra_env)

    def fail_lines(self, out, rule="bad-path-name"):
        return [ln for ln in out.split("\n") if ln.startswith("FAIL %s " % rule)]


class TheProbeTest(PathNamesCase):
    def test_a_pull_request_whose_only_change_is_a_workflow_with_a_line_feed_fails(self):
        code, out, summary = self.check({".github/workflows/pwn\n.yml": "name: pwn\non: push\n"})
        self.assertEqual(code, 1, out)
        lines = self.fail_lines(out)
        self.assertEqual(len(lines), 1, out)
        self.assertIn(".github/workflows/pwn\\n.yml", lines[0])
        self.assertIn("bad-path-name", summary)
        self.assertNotIn("FAIL owner-only", out)

    def test_a_file_in_an_allowed_folder_with_a_line_feed_fails_too(self):
        # drafts/ is open to any claude/ branch; a name with a line feed in it is not.
        code, out, _ = self.check({"drafts/a\nb.md": "x\n"})
        self.assertEqual(code, 1, out)
        self.assertEqual(len(self.fail_lines(out)), 1, out)


class EveryOddNameTest(PathNamesCase):
    def test_each_odd_name_fails_with_one_bad_path_name_line(self):
        for label, path in ODD:
            with self.subTest(label):
                code, out, _ = self.check({path: "x\n"}, branch=self.next_branch())
                self.assertEqual(code, 1, "%s\n%s" % (ascii(path), out))
                self.assertEqual(len(self.fail_lines(out)), 1, out)
                self.assertNotIn("check: error", out)

    def test_the_output_never_holds_the_raw_name(self):
        for label, path in ODD:
            with self.subTest(label):
                _, out, summary = self.check({path: "x\n"}, branch=self.next_branch())
                for ch in "\r\t\x1b  ‮​\u00a0\u3000\u202f\u2000\u3164\uffa0\u115f\u1160\ue000\ufe0f":
                    self.assertNotIn(ch, out)
                    self.assertNotIn(ch, summary)
                self.assertFalse(any(ln.startswith("::") for ln in out.split("\n")), out)

    def test_a_name_cannot_start_a_workflow_command_line(self):
        _, out, _ = self.check({"drafts/x\n::error::pwned.md": "x\n"})
        self.assertFalse(any(ln.startswith("::") for ln in out.split("\n")), out)
        self.assertIn("drafts/x\\n::error::pwned.md", out)

    def test_the_step_summary_table_keeps_one_row_per_failure(self):
        _, _, summary = self.check({"drafts/x\n| `evil` | `row` |.md": "x\n"})
        rows = [ln for ln in summary.split("\n") if ln.startswith("| `")]
        self.assertEqual(len(rows), 1, summary)
        self.assertEqual(len(re.findall(r"(?<!\\)\|", rows[0])), 4, rows[0])

    def test_a_good_name_beside_an_odd_one_is_still_checked(self):
        code, out, _ = self.check({"drafts/ok.md": "x\n", "scripts/x.sh": "#!/bin/bash\necho changed\n", "drafts/a\rb.md": "x\n"})
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL bad-path-name", out)
        self.assertIn("FAIL owner-only scripts/x.sh", out)

    def test_plain_and_unusual_but_fine_names_pass(self):
        code, out, _ = self.check({"drafts/Zaż\xf3łć.md": "x\n", "drafts/Screenshot 10.00.00 AM.md": "x\n",
                                   "drafts/a..b.md": "x\n", "drafts/Loading….md": "x\n", "drafts/.hidden.md": "x\n"})
        self.assertEqual(code, 0, out)
        self.assertIn("5 changed path(s)", out)

    def test_names_in_arabic_japanese_and_with_an_emoji_pass(self):
        # Letters of other scripts, spaces inside a name, dashes and dots, an emoji of one character: all plain.
        code, out, _ = self.check({"drafts/\u0645\u0631\u062d\u0628\u0627.md": "x\n", "drafts/\u65e5\u672c\u8a9e \u30d5\u30a1\u30a4\u30eb.md": "x\n", "drafts/two  words-and.dots.v1.2.md": "x\n",
                                   "drafts/emoji \U0001f600.md": "x\n", "drafts/cafe\u0301.md": "x\n"})
        self.assertEqual(code, 0, out)
        self.assertIn("5 changed path(s)", out)

    def test_the_longest_plain_names_pass(self):
        code, out, _ = self.check({"drafts/" + "a" * 252 + ".md": "x\n"})                # a part of 255
        self.assertEqual(code, 0, out)


class AgentFilesTest(PathNamesCase):
    def test_a_wake_to_a_name_with_a_final_line_feed_is_not_a_wake(self):
        # $ matched before the final line feed, so this pure rename passed as a wake on a plan branch.
        agent = spec.agent_ids(ROOT)[0]
        content = self.repo.read("agents-dormant/%s.md" % agent)
        code, out, _ = self.check({"agents-dormant/%s.md" % agent: None, ".claude/agents/%s.md\n" % agent: content},
                                  branch=PLAN)
        self.assertEqual(code, 1, out)
        self.assertEqual(len(self.fail_lines(out)), 1, out)
        self.assertNotIn("passes", out)

    def test_a_real_wake_still_passes_on_a_plan_branch(self):
        agent = spec.agent_ids(ROOT)[0]
        content = self.repo.read("agents-dormant/%s.md" % agent)
        code, out, _ = self.check({"agents-dormant/%s.md" % agent: None, ".claude/agents/%s.md" % agent: content},
                                  branch=PLAN)
        self.assertEqual(code, 0, out)


class OwnerPrTest(PathNamesCase):
    def test_your_own_pull_request_is_not_applicable(self):
        code, out, _ = self.check({".github/workflows/pwn\n.yml": "x\n"}, branch="owner/fix")
        self.assertEqual(code, 0, out)
        self.assertIn("not applicable (owner PR)", out)


class CrafterTreeTest(PathNamesCase):
    def test_a_dotdot_part_never_writes_outside_the_work_folder(self):
        # The card checks copy each changed card into a temporary folder. cards/-a.md comes first and makes the folder
        # cards/ there; cards/../../escape.md then joined to <work folder>/cards/../../escape.md, the folder that holds the
        # work folder. git cannot add such a name, but a crafted tree object carries it.
        scratch = tempfile.mkdtemp(prefix="mkt-escape-")
        self.addCleanup(shutil.rmtree, scratch, True)
        code, out, _ = self.check({"cards/-a.md": "x\n", "cards/../../escape.md": "x\n"}, extra_env={"TMPDIR": scratch})
        leaked = [n for n in os.listdir(scratch) if not n.startswith("mkt-check-")]
        self.assertEqual(leaked, [], "the check wrote %s outside its work folder" % leaked)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL bad-path-name cards/../../escape.md", out)


if __name__ == "__main__":
    unittest.main()
