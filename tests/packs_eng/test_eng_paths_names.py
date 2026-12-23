"""eng-paths and file names that no check may decide on (review finding M1, its dependency: "Does GitHub accept them in
.github/workflows? What does eng-paths do with them?").

A pull request that adds a file with a line feed, a carriage return, a tab, an escape, U+2028 or U+2029, a bidi or
zero-width character, a backslash, a look-alike of a slash, a byte that is not UTF-8, a trailing dot or space, or a ..
part, a .git or git~1 part, a blank other than a plain space (a no-break space, the narrow no-break space of a macOS
screenshot name), a letter that draws nothing (a Hangul filler), a private-use character, or a name over 255 characters in a
part or 500 in all, fails the rule bad-path-name, whatever else it does. The commits are built with git plumbing (tests/packs/gitnames.py)
in a real repository, and the real check runs on them. Whether GitHub accepts such a name in .github/workflows is not
tested here (drill K of eng/runbooks/drills.md does).
"""

import os
import re

from tests.control_lib.fakes import FakeGh
from tests.packs import gitnames
from tests.packs_eng import fixture as fx
from tests.packs_eng.test_eng_paths_live import LiveCase, commit

WORKFLOW_LF = ".github/workflows/pwn\n.yml"
LICENCE_2028 = "packages/licence/evil .ts"

# (label, path): every one of these must fail with bad-path-name when an agent branch adds it.
ODD = [
    ("line feed in a workflow name", WORKFLOW_LF),
    ("carriage return in a workflow name", ".github/workflows/pwn\r.yml"),
    ("tab in a workflow name", ".github/workflows/pwn\t.yml"),
    ("escape in a workflow name", ".github/workflows/pwn\x1b[31m.yml"),
    ("line feed at the end of a workflow name", ".github/workflows/ci.yml\n"),
    ("U+2028 in a licence name", LICENCE_2028),
    ("U+2029 in a licence name", "packages/licence/evil .ts"),
    ("right-to-left override", ".github/workflows/ci‮yml."),
    ("zero-width space", ".github/workflows/ci​.yml"),
    ("byte order mark", ".github/workflows/﻿ci.yml"),
    ("trailing dot", ".github/workflows/ci.yml."),
    ("trailing space", ".github/workflows/ci.yml "),
    ("backslash", ".github\\workflows\\x.yml"),
    ("division slash", ".github∕workflows∕x.yml"),
    ("fullwidth solidus", ".github／workflows／x.yml"),
    ("byte that is not UTF-8, in a workflow name", ".github/workflows/\udcff.yml"),
    ("byte that is not UTF-8, in a code name", "apps/web/src/lib/\udcff.ts"),
    ("replacement character", "apps/web/src/lib/x\ufffd.ts"),
    ("line feed in a code name", "apps/web/src/lib/x\n.ts"),
    ("carriage return in a code name", "apps/web/src/lib/x\r.ts"),
    ("U+2028 in a code name", "apps/web/src/lib/x .ts"),
    ("carriage return in a code folder", "apps/web/src/lib/a\rb/x.ts"),
    ("line feed in a docs name", "docs/a\nb.md"),
    ("line feed in a scripts name", "scripts/a\nb.sh"),
    ("line feed in a card name", "eng/cards/E-2026w45-01.md\n"),
    ("line feed in a test name", "e2e/home\n.spec.ts"),
    ("a .. part", "apps/web/src/lib/../../../../.github/workflows/x.yml"),
    ("a . part", "apps/web/src/lib/./x.ts"),
    ("a .git part", "apps/web/src/.git/hooks/x"),
    # Review N2: Owner Desk refused these and the rule did not.
    ("a git~1 folder (the NTFS short name of .git)", "apps/web/src/GIT~1/hooks/x"),
    ("a git~1 file", "apps/web/src/lib/git~1"),
    ("no-break space in a code name", "apps/web/src/lib/x\u00a0y.ts"),
    ("ideographic space in a code name", "apps/web/src/lib/x\u3000y.ts"),
    ("narrow no-break space (a macOS screenshot name)", "apps/web/src/lib/Screenshot 10.00.00\u202fAM.ts"),
    ("en quad in a workflow name", ".github/workflows/ci\u2000.yml"),
    ("Hangul filler in a code name", "apps/web/src/lib/x\u3164y.ts"),
    ("Hangul filler as the whole name", "apps/web/src/lib/\u3164.ts"),
    ("halfwidth Hangul filler in a workflow name", ".github/workflows/ci\uffa0.yml"),
    ("Hangul jungseong filler in a licence name", "packages/licence/key\u1160.ts"),
    ("Hangul choseong filler in a licence name", "packages/licence/key\u115f.ts"),
    ("private-use character in a code name", "apps/web/src/lib/x\ue000y.ts"),
    ("private-use character from plane 15", "apps/web/src/lib/x\U000f0000y.ts"),
    ("variation selector in a code name", "apps/web/src/lib/x\ufe0fy.ts"),
    ("a part of 256 characters", "apps/web/src/lib/" + "a" * 253 + ".ts"),
    ("a path of 501 characters", "/".join(["apps/web/src/lib", "b" * 200, "c" * 200, "d" * 79 + ".ts"])),
]


class OddNamesCase(LiveCase):
    def odd(self, files, branch=fx.AGENT_BRANCH, **kw):
        """Commit the files on a branch from main with plumbing. Returns the head sha."""
        return gitnames.commit_files(self.repo.root, fx.git_env(), "main", files, branch=branch, **kw)

    def check_odd(self, files, labels=(), **env):
        head = self.odd(files)
        return self.check_head(head, labels=labels, **env)

    def check_head(self, head, ref=fx.AGENT_BRANCH, labels=(), **env):
        e = self.repo.pr_env(head, ref=ref, labels=labels, **env)
        return self.repo.paths(**e)

    def fail_lines(self, out, rule="bad-path-name"):
        return [ln for ln in out.split("\n") if ln.startswith("FAIL %s " % rule)]


class TheProbeTest(OddNamesCase):
    """The two pull requests of the task: one changed file, a workflow named with a line feed; one named with U+2028."""

    def test_a_pull_request_whose_only_change_is_a_workflow_with_a_line_feed_fails(self):
        code, out = self.check_odd({WORKFLOW_LF: "name: pwn\non: push\n"})
        self.assertEqual(code, 1, out)
        lines = self.fail_lines(out)
        self.assertEqual(len(lines), 1, out)
        self.assertIn(".github/workflows/pwn\\n.yml", lines[0])
        self.assertIn("eng-paths: fail (1)", out)
        self.assertNoRule(out, "owner-path")           # one failure, and it is the name

    def test_a_pull_request_whose_only_change_is_a_licence_file_with_u2028_fails(self):
        code, out = self.check_odd({LICENCE_2028: "export const key = 'x';\n"})
        self.assertEqual(code, 1, out)
        lines = self.fail_lines(out)
        self.assertEqual(len(lines), 1, out)
        self.assertIn("packages/licence/evil\\u2028.ts", lines[0])
        self.assertIn("line or paragraph separator", lines[0])

    def test_the_failure_says_what_is_wrong_in_plain_words(self):
        _, out = self.check_odd({WORKFLOW_LF: "x\n"})
        line = self.fail_lines(out)[0]
        self.assertIn("the name holds a control character", line)
        self.assertIn("an agent pull request may not add a file name with a line break", line)


class EveryOddNameTest(OddNamesCase):
    def test_each_odd_name_fails_with_one_bad_path_name_line(self):
        for label, path in ODD:
            with self.subTest(label):
                code, out = self.check_odd({path: "x\n"})
                self.assertEqual(code, 1, "%s\n%s" % (ascii(path), out))
                self.assertEqual(len(self.fail_lines(out)), 1, out)
                self.assertNotIn("error:", out)                # the check ran: exit 1, not exit 2

    def test_the_output_never_holds_the_raw_name(self):
        for label, path in ODD:
            with self.subTest(label):
                _, out = self.check_odd({path: "x\n"})
                for ch in "\r\t\x1b  ‮​﻿\u00a0\u3000\u202f\u2000\u3164\uffa0\u115f\u1160\ue000\ufe0f\\":
                    if ch == "\\":
                        continue               # a backslash in a name stays one (the reason names it)
                    self.assertNotIn(ch, out)
                self.assertFalse(any(ln.startswith("::") for ln in out.split("\n")), out)
                out.encode("utf-8")

    def test_a_name_cannot_start_a_workflow_command_line(self):
        _, out = self.check_odd({"apps/web/src/lib/x\n::error::pwned.ts": "x\n"})
        self.assertFalse(any(ln.startswith("::") for ln in out.split("\n")), out)
        self.assertEqual(len(self.fail_lines(out)), 1)
        self.assertIn("x\\n::error::pwned.ts", out)

    def test_the_step_summary_table_keeps_one_row_per_failure(self):
        summary = os.path.join(self.tmp, "summary.md")
        _, out = self.check_odd({"apps/web/src/lib/x\n| `evil` | `row` |.ts": "x\n"}, GITHUB_STEP_SUMMARY=summary)
        with open(summary, encoding="utf-8") as f:
            text = f.read()
        rows = [ln for ln in text.split("\n") if ln.startswith("| `")]
        self.assertEqual(len(rows), 1, text)
        self.assertEqual(len(re.findall(r"(?<!\\)\|", rows[0])), 4, rows[0])     # | rule | name | detail |, cells apart
        self.assertIn("bad-path-name", rows[0])
        self.assertNotIn(" ", text)

    def test_strict_utf8_output_does_not_stop_the_check(self):
        # GitHub's runner has LANG=C.UTF-8: a lone surrogate would raise UnicodeEncodeError (exit 2) if it were printed.
        for path in (".github/workflows/\udcff.yml", "apps/web/src/lib/\udcff.ts"):
            with self.subTest(path=ascii(path)):
                code, out = self.check_odd({path: "x\n"}, PYTHONIOENCODING="utf-8", LC_ALL="C.UTF-8", LANG="C.UTF-8")
                self.assertEqual(code, 1, out)
                self.assertIn("\\xff", out)

    def test_a_good_name_beside_an_odd_one_is_still_checked(self):
        code, out = self.check_odd({"apps/web/src/lib/ok.ts": "export const a = 1;\n", "apps/web/api/index.ts": "x\n",
                                    WORKFLOW_LF: "x\n"})
        self.assertEqual(code, 1, out)
        self.assertRule(out, "bad-path-name")
        self.assertRule(out, "owner-path", "apps/web/api/index.ts")


class UnreadableTreeTest(OddNamesCase):
    def test_a_tree_with_an_empty_name_stops_the_check_and_that_is_red(self):
        # git cannot parse a tree entry with an empty name (badTree), so there is no path to name: the check cannot run
        # (exit 2). A required check that cannot run is not a pass, so the merge is blocked all the same.
        head = self.odd({"apps/web/src/lib//x.ts": "x\n"})
        code, out = self.check_head(head)
        self.assertEqual(code, 2, out)
        self.assertIn("eng-paths: error: git diff failed", out)
        self.assertNotIn("eng-paths: pass", out)


class RenameTest(OddNamesCase):
    def test_a_rename_to_an_odd_name_fails(self):
        # The same bytes under a new name: git reports R100, and both names are checked.
        content = self.repo.read("apps/web/src/lib/faq.ts").encode()
        head = self.odd({"apps/web/src/lib/faq.ts": None, "apps/web/src/lib/faq\n.ts": content})
        code, out = self.check_head(head)
        self.assertEqual(code, 1, out)
        self.assertRule(out, "bad-path-name", "apps/web/src/lib/faq\\n.ts")

    def test_a_rename_away_from_an_odd_name_fails_too(self):
        base = self.odd({"apps/web/src/lib/odd\r.ts": "export const a = 1;\n"}, branch="base-odd")
        self.repo.base = base
        head = gitnames.commit_files(self.repo.root, fx.git_env(), base,
                                     {"apps/web/src/lib/odd\r.ts": None, "apps/web/src/lib/plain.ts": "export const a = 1;\n"},
                                     branch="eng/make/2026-11-03/E-2026w45-02")
        code, out = self.check_head(head, ref="eng/make/2026-11-03/E-2026w45-02")
        self.assertEqual(code, 1, out)
        self.assertRule(out, "bad-path-name", "odd\\r.ts")


class NoLoopholeTest(OddNamesCase):
    def test_owner_ok_does_not_cover_a_bad_name(self):
        code, out = self.check_odd({WORKFLOW_LF: "x\n"}, labels=["owner-ok"], EVENT_ACTION="labeled",
                                   EVENT_LABEL="owner-ok", EVENT_SENDER=fx.OWNER)
        self.assertEqual(code, 1, out)
        self.assertRule(out, "bad-path-name")

    def test_a_dept_branch_cannot_carry_one_either(self):
        code, out = self.check_odd({"eng/plan/2026w45\n.md": "x\n"})
        self.assertEqual(code, 1, out)
        self.assertRule(out, "bad-path-name")

    def test_a_change_with_plain_names_still_passes(self):
        files = {"apps/web/src/lib/Zaż\xf3łć.ts": "export const a = 1;\n",
                 "apps/web/src/lib/Screenshot 10.00.00 AM.ts": "export const b = 2;\n",
                 "apps/web/src/lib/a..b.ts": "export const c = 3;\n", "apps/web/src/lib/Loading….ts": "export const d = 4;\n"}
        code, out = self.check_odd(files)
        self.assertEqual(code, 0, out)
        self.assertIn("eng-paths: pass (4 changed file(s): code 4)", out)

    def test_names_in_arabic_japanese_and_with_an_emoji_pass(self):
        # Letters of other scripts, spaces inside a name, dashes and dots, an emoji of one character: all plain.
        files = {"apps/web/src/lib/\u0645\u0631\u062d\u0628\u0627.ts": "export const a = 1;\n",
                 "apps/web/src/lib/\u65e5\u672c\u8a9e \u30d5\u30a1\u30a4\u30eb.ts": "export const b = 2;\n",
                 "apps/web/src/lib/two  words-and.dots.v1.2.ts": "export const c = 3;\n",
                 "apps/web/src/lib/emoji \U0001f600.ts": "export const d = 4;\n",
                 "apps/web/src/lib/cafe\u0301.ts": "export const e = 5;\n"}
        code, out = self.check_odd(files)
        self.assertEqual(code, 0, out)
        self.assertIn("eng-paths: pass (5 changed file(s): code 5)", out)

    def test_the_longest_plain_names_pass(self):
        files = {"apps/web/src/lib/" + "a" * 252 + ".ts": "export const a = 1;\n"}       # a part of 255
        code, out = self.check_odd(files)
        self.assertEqual(code, 0, out)

    def test_a_symbolic_link_with_an_odd_name_fails_both_rules(self):
        head = self.odd({"apps/web/src/lib/link\n.ts": "../../../../.github/workflows/eng-paths.yml"},
                        modes={"apps/web/src/lib/link\n.ts": "120000"})
        code, out = self.check_head(head)
        self.assertEqual(code, 1, out)
        self.assertRule(out, "bad-path-name")
        self.assertRule(out, "file-type")


class OwnerPrTest(OddNamesCase):
    def test_your_own_pull_request_is_not_applicable(self):
        # "As before": an owner pull request is not applicable, whatever it changes, a bad name included. The ruleset and
        # the push check on main are the layers for the owner's own changes.
        head = self.odd({WORKFLOW_LF: "x\n"}, branch="owner/fix")
        with FakeGh(self.routes(head, commits=[commit(), commit(committer="web-flow")])) as fake:
            code, out = self.live(fake, head, "owner/fix")
        self.assertEqual(code, 0, out)
        self.assertIn("eng-paths: not applicable (owner PR)", out)

    def test_an_owner_branch_with_a_machine_commit_is_checked(self):
        head = self.odd({WORKFLOW_LF: "x\n"}, branch="owner/fix")
        with FakeGh(self.routes(head, commits=[commit(), commit(author=fx.BOT, committer=fx.BOT)])) as fake:
            code, out = self.live(fake, head, "owner/fix")
        self.assertEqual(code, 1, out)
        self.assertRule(out, "bad-path-name")


class TreeTest(OddNamesCase):
    def tree(self, head):
        e = self.repo.pr_env(head)
        return self.repo.paths("--tree", **e)

    def test_the_tree_of_main_with_plain_names_passes(self):
        code, out = self.tree(self.repo.base)
        self.assertEqual(code, 0, out)

    def test_a_tree_that_holds_an_odd_name_fails(self):
        # Pushed to main by the owner (or by a bypass): the push check turns red and opens the page.
        head = self.odd({WORKFLOW_LF: "x\n", "apps/web/src/lib/ok.ts": "x\n"}, branch="main-odd")
        code, out = self.tree(head)
        self.assertEqual(code, 1, out)
        lines = self.fail_lines(out)
        self.assertEqual(len(lines), 1, out)
        self.assertIn("main holds a file whose name holds a control character", lines[0])
        self.assertIn(".github/workflows/pwn\\n.yml", lines[0])

    def test_a_tree_with_a_name_that_is_not_utf8_fails_with_strict_output(self):
        head = self.odd({"apps/web/src/lib/\udcff.ts": "x\n"}, branch="main-odd")
        e = self.repo.pr_env(head, PYTHONIOENCODING="utf-8", LC_ALL="C.UTF-8")
        code, out = self.repo.paths("--tree", **e)
        self.assertEqual(code, 1, out)
        self.assertIn("\\xff", out)


if __name__ == "__main__":
    import unittest
    unittest.main()
