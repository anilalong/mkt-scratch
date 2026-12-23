"""The hooks and file names that no check may decide on (review finding M1, its dependency), in the installed eng layout.

Before the fix, a name with a carriage return, U+2028, a tab, a bidi character, a trailing dot or a backslash in a code
folder (apps/web/src/lib/) was class code: the Write tool, git add, git commit, git push and git switch all allowed it.
The path classes now make such a name owner (lib/pack.py bad_path_name), so every one of them is denied. A name with a
final line feed on an agent file no longer reads as a wake (the end anchor is \\Z, not $). A blank other than a plain
space, a Hangul filler, a private-use character, a git~1 part and a very long name are odd too (review N2).
"""

import os

from tests.hooks import support as hs
from tests.packs import gitnames
from tests.packs import support as ps
from tests.packs_eng.test_eng_hooks_real_spec import RealSpecHookCase

BRANCH = "eng/make/2026-10-21/E-2026w43-01"

# Names the file system holds (macOS and Linux). An invalid UTF-8 name is only possible in git, below.
ON_DISK = [
    ("line feed", "apps/web/src/lib/x\n.ts"),
    ("carriage return", "apps/web/src/lib/x\r.ts"),
    ("tab", "apps/web/src/lib/x\t.ts"),
    ("escape", "apps/web/src/lib/x\x1b.ts"),
    ("U+2028", "apps/web/src/lib/x .ts"),
    ("U+2029", "apps/web/src/lib/x .ts"),
    ("right-to-left override", "apps/web/src/lib/x‮.ts"),
    ("zero-width space", "apps/web/src/lib/x​.ts"),
    ("trailing dot", "apps/web/src/lib/x.ts."),
    ("trailing space", "apps/web/src/lib/x.ts "),
    ("backslash", "apps/web/src/lib/x\\y.ts"),
    ("division slash", "apps/web/src/lib∕x.ts"),
    ("carriage return in a folder", "apps/web/src/lib/a\rb/x.ts"),
    ("no-break space", "apps/web/src/lib/x\u00a0y.ts"),
    ("ideographic space", "apps/web/src/lib/x\u3000y.ts"),
    ("narrow no-break space (a macOS screenshot name)", "apps/web/src/lib/Screenshot 10.00.00\u202fAM.ts"),
    ("Hangul filler", "apps/web/src/lib/x\u3164y.ts"),
    ("private-use character", "apps/web/src/lib/x\ue000y.ts"),
]


class OddNamesHookCase(RealSpecHookCase):
    def setUp(self):
        super(OddNamesHookCase, self).setUp()
        hs.git(self.root, "checkout", "-q", "-b", BRANCH)

    def env_git(self):
        e = dict(os.environ)
        e.update({"GIT_CONFIG_NOSYSTEM": "1", "HOME": os.path.dirname(self.root), "GIT_AUTHOR_NAME": "t",
                  "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"})
        return e

    def plumb(self, files, branch="odd", parent="main"):
        return gitnames.commit_files(self.root, self.env_git(), parent, files, branch=branch)

    def write_disk(self, rel, text="export const a = 1;\n"):
        path = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)


class DiskNamesTest(OddNamesHookCase):
    def test_the_write_tool_refuses_every_odd_name(self):
        for label, rel in ON_DISK:
            with self.subTest(label):
                reason = self.assertDenied(self.pre("Write", {"file_path": os.path.join(self.root, rel), "content": "x"}),
                                           "write-path")
                for ch in "\n\r\t\x1b\u2028\u2029\u202e\u200b\u00a0\u3000\u202f\u3164\ue000":
                    self.assertNotIn(ch, reason)

    def test_git_add_and_commit_refuse_every_odd_name_on_disk(self):
        for label, rel in ON_DISK:
            with self.subTest(label):
                self.write_disk(rel)
                try:
                    for cmd in ("git add -A", "git add apps", "git add -- apps/web/src"):
                        reason = self.assertDenied(self.bash(cmd), "git-stage-path")
                        self.assertIn("restore", reason)
                    # Code that wrote .git/index directly could stage it; the commit still stops.
                    hs.git(self.root, "add", "-A")
                    self.assertDenied(self.bash("git commit -m x"), "git-stage-path")
                finally:
                    hs.git(self.root, "reset", "-q")
                    hs.git(self.root, "clean", "-fdq", "apps")

    def test_a_pushed_commit_with_an_odd_name_is_refused(self):
        for label, rel in ON_DISK:
            with self.subTest(label):
                self.plumb({rel: "export const a = 1;\n"}, branch="odd")
                self.assertDenied(self.bash("git push origin odd:%s" % BRANCH), "git-push-path")

    def test_switching_to_a_branch_that_carries_an_odd_name_is_refused(self):
        for label, rel in ON_DISK:
            with self.subTest(label):
                self.plumb({rel: "export const a = 1;\n"}, branch="eng/make/2026-10-21/E-2026w43-09")
                self.assertDenied(self.bash("git switch eng/make/2026-10-21/E-2026w43-09"), "git-tree-guard")
                self.assertDenied(self.bash("git checkout eng/make/2026-10-21/E-2026w43-09"), "git-tree-guard")


class GitOnlyNamesTest(OddNamesHookCase):
    """Names a file system cannot hold: only git objects carry them (a push from somewhere else)."""

    def test_a_byte_that_is_not_utf8_is_refused_at_push_and_switch(self):
        self.plumb({"apps/web/src/lib/\udcff.ts": "export const a = 1;\n"}, branch="eng/make/2026-10-21/E-2026w43-08")
        self.assertDenied(self.bash("git switch eng/make/2026-10-21/E-2026w43-08"), "git-tree-guard")
        reason = self.assertDenied(self.bash("git push origin eng/make/2026-10-21/E-2026w43-08:%s" % BRANCH), "git-push-path")
        self.assertIn("apps/web/src/lib/\\xff.ts", reason)       # written with an escape, not a crash

    def test_a_git_short_name_and_a_very_long_name_are_refused_at_push_and_switch(self):
        # A file system may hold these (git~1 is a plain name on macOS), but git on Windows reads git~1 as .git, and
        # no file system holds a part over 255 characters. Only git objects carry them here.
        for n, rel in enumerate(("apps/web/src/lib/GIT~1/hooks/x", "apps/web/src/lib/git~1",
                                 "apps/web/src/lib/" + "a" * 253 + ".ts",
                                 "/".join(["apps/web/src/lib", "b" * 200, "c" * 200, "d" * 79 + ".ts"]))):
            with self.subTest(rel[:60]):
                branch = "eng/make/2026-10-21/E-2026w43-%02d" % (20 + n)
                self.plumb({rel: "export const a = 1;\n"}, branch=branch)
                self.assertDenied(self.bash("git switch %s" % branch), "git-tree-guard")
                self.assertDenied(self.bash("git push origin %s:%s" % (branch, BRANCH)), "git-push-path")

    def test_a_dotdot_part_is_refused_at_push(self):
        self.plumb({"apps/web/src/lib/../../../../.github/workflows/x.yml": "on: push\n"})
        self.assertDenied(self.bash("git push origin odd:%s" % BRANCH), "git-push-path")


class AgentFileTest(OddNamesHookCase):
    """A pure rename between .claude/agents/ and eng/agents-dormant/ is a wake or a pause and pushes. With a final line
    feed on the new name, $ matched before it and the pair counted as one; \\Z does not."""

    def pause(self, new_name):
        text = ps.read(".claude/agents/frontend_engineer.md", self.root)
        return self.plumb({".claude/agents/frontend_engineer.md": None, new_name: text})

    def test_a_pure_pause_pushes(self):
        self.pause("eng/agents-dormant/frontend_engineer.md")
        self.assertAllowed(self.bash("git push origin odd:%s" % BRANCH))

    def test_a_pause_to_a_name_with_a_final_line_feed_is_refused(self):
        self.pause("eng/agents-dormant/frontend_engineer.md\n")
        self.assertDenied(self.bash("git push origin odd:%s" % BRANCH), "git-push-path")


class PlainNamesTest(OddNamesHookCase):
    def test_unusual_but_fine_names_still_stage_and_push(self):
        for rel in ("apps/web/src/lib/Zaż\xf3łć.ts", "apps/web/src/lib/a..b.ts", "apps/web/src/lib/Loading….ts",
                    "apps/web/src/lib/Screenshot 10.00.00 AM.ts",
                    "apps/web/src/lib/\u0645\u0631\u062d\u0628\u0627.ts", "apps/web/src/lib/\u65e5\u672c\u8a9e \u30d5\u30a1\u30a4\u30eb.ts",
                    "apps/web/src/lib/emoji \U0001f600.ts", "apps/web/src/lib/two  words-and.dots.v1.2.ts"):
            with self.subTest(rel):
                self.write_disk(rel)
                self.assertAllowed(self.bash("git add apps"))
        hs.git(self.root, "add", "apps")
        hs.git(self.root, "commit", "-q", "-m", "plain")
        self.assertAllowed(self.bash("git push origin HEAD:%s" % BRANCH))
