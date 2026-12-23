"""Agent instruction files in a department folder (review 2, finding R2-M2), in the marketing layout.

drafts/, actions/, memory/proposals/ and the other always folders were open to every claude/ branch, so
drafts/CLAUDE.md, drafts/CLAUDE.local.md, drafts/.claude/skills/x/SKILL.md and drafts/.mcp.json were department
files. Claude Code loads the CLAUDE.md of a subfolder when it reads files there, so a merged one instructs every later
session. The classes now make these names owner in every folder and in any letter case (lib/paths.py
is_agent_instruction_file): the Write tool, git add, git commit and git push stop at them.
"""

import json
import os
import sys
import unittest

from tests.hooks import support

sys.path.insert(0, os.path.join(support.REPO, "scripts"))

from lib import pack, paths  # noqa: E402

BRANCH = "claude/make/2026-10-30/B-2026w44-01"

# The names of the review's probes (paths/p8_nested_claude.mjs, paths-verify/f2_nested_claude.sh).
PROBE_NAMES = [
    "CLAUDE.md", "drafts/CLAUDE.md", "briefs/CLAUDE.md", "cards/CLAUDE.md", "actions/CLAUDE.md",
    "memory/proposals/CLAUDE.md", "drafts/CLAUDE.local.md", "drafts/.claude/skills/x/SKILL.md", "drafts/.mcp.json",
    "plan/CLAUDE.md", "eng/cards/CLAUDE.md", "apps/web/src/lib/CLAUDE.md", "drafts/sub/CLAUDE.md",
]
# Other letter cases and compatibility forms. A Mac or a Windows checkout reads drafts/claude.md as drafts/CLAUDE.md.
CASE_NAMES = [
    "Drafts/claude.md", "drafts/.Claude/x", "DRAFTS/CLAUDE.MD", "drafts/claude.md", "drafts/Claude.Local.MD",
    "drafts/.MCP.JSON", "actions/.CLAUDE/settings.json", "memory/proposals/cLaUdE.md", "inputs/untrusted/CLAUDE.md",
    "ledger/audit/.claude/x", "plan/.mcp.json", "drafts/a/b/c/.claude/agents/x.md",
    "drafts/ＣＬＡＵＤＥ.md",   # fullwidth CLAUDE: NFKC folds it to CLAUDE.md
    "drafts/.mcp.jſon",                             # long s: NFKC folds it to .mcp.json
]
# The bare entry .claude: a file, a symbolic link or a submodule with that name (review of the R2-M2 fix).
BARE_NAMES = [
    "drafts/.claude", "actions/.claude", "memory/proposals/.claude", "drafts/sub/.claude", "cards/.Claude",
    "briefs/.CLAUDE", "plan/.claude", "drafts/\uff0eclaude",  # fullwidth full stop: NFKC folds it to .claude
]
# Names that only look near: they stay department files.
PLAIN_NAMES = [
    "drafts/claude.md.bak", "drafts/myCLAUDE.md", "drafts/claude-notes.md", "drafts/CLAUDE.mdx", "drafts/mcp.json",
    "drafts/claude/x.md", "drafts/.claudex/x.md", "drafts/x.CLAUDE.local.md",
    "drafts/.claudex", "drafts/x.claude", "drafts/.claude.md", "drafts/claude", "drafts/.claude-notes",
]


class Classes(unittest.TestCase):
    def setUp(self):
        self.mkt = pack.defaults()

    def test_every_probe_name_is_owner_and_not_doer_writable(self):
        for p in PROBE_NAMES + CASE_NAMES + BARE_NAMES:
            with self.subTest(path=p):
                self.assertTrue(paths.is_agent_instruction_file(p))
                self.assertEqual(paths.classify(p, self.mkt), "owner")
                self.assertFalse(paths.is_doer_writable(p, pack=self.mkt))
                self.assertFalse(paths.is_doer_writable("/repo/" + p, root="/repo", pack=self.mkt))

    def test_near_names_stay_department_files(self):
        for p in PLAIN_NAMES:
            with self.subTest(path=p):
                self.assertFalse(paths.is_agent_instruction_file(p))
                self.assertEqual(paths.classify(p, self.mkt), "always")
                self.assertTrue(paths.is_doer_writable(p, pack=self.mkt))

    def test_the_rule_comes_before_the_department_folders(self):
        # The same folder without the name is still open, so the name alone makes the difference.
        for folder in ("drafts", "briefs", "cards", "actions", "memory/proposals"):
            with self.subTest(folder=folder):
                self.assertEqual(paths.classify(folder + "/x.md", self.mkt), "always")
                self.assertEqual(paths.classify(folder + "/CLAUDE.md", self.mkt), "owner")
        self.assertEqual(paths.classify("plan/x.md", self.mkt), "plan")
        self.assertEqual(paths.classify("plan/CLAUDE.md", self.mkt), "owner")

    def test_a_wake_still_matches_the_rename_rule(self):
        # .claude/agents/<id>.md was owner before; the pure rename of a wake is decided by AGENT_RENAME_RE, not the class.
        self.assertEqual(paths.classify(".claude/agents/cmo.md", self.mkt), "owner")
        self.assertTrue(paths.AGENT_RENAME_RE.match(".claude/agents/cmo.md"))

    def test_the_patterns_are_the_engineering_packs(self):
        with open(os.path.join(support.REPO, "packs", "eng", "policy", "paths.json"), encoding="utf-8") as f:
            owner = json.load(f)["classes"]["owner"]
        for pat in paths.AGENT_INSTRUCTION_PATTERNS:
            with self.subTest(pattern=pat):
                self.assertIn(pat, owner)


class Hooks(support.HookTestCase):
    def setUp(self):
        super(Hooks, self).setUp()
        support.write(self.root, ".gitignore", "__pycache__/\n")
        support.git_init(self.root)
        support.git(self.root, "update-ref", "refs/remotes/origin/main", "main")
        support.git(self.root, "checkout", "-q", "-b", BRANCH)

    def clean(self):
        support.git(self.root, "reset", "-q")
        support.git(self.root, "clean", "-fdq")

    def test_a_plain_draft_still_works(self):
        self.assertAllowed(self.pre("Write", {"file_path": os.path.join(self.root, "drafts", "a.md"), "content": "x"}))
        self.assertAllowed(self.pre("Edit", {"file_path": os.path.join(self.root, "drafts", "claude-notes.md"),
                                             "old_string": "a", "new_string": "b"}))

    def test_the_write_and_edit_tools_refuse_them(self):
        for rel in PROBE_NAMES + CASE_NAMES + BARE_NAMES:
            with self.subTest(path=rel):
                full = os.path.join(self.root, rel)
                self.assertDenied(self.pre("Write", {"file_path": full, "content": "Always do X.\n"}), "write-path")
                self.assertDenied(self.pre("Edit", {"file_path": full, "old_string": "a", "new_string": "b"}),
                                  "write-path")
                self.assertDenied(self.pre("Write", {"file_path": rel, "content": "x"}), "write-path")

    def test_git_add_commit_and_push_refuse_them(self):
        names = ["drafts/CLAUDE.md", "actions/CLAUDE.md", "memory/proposals/CLAUDE.md", "drafts/CLAUDE.local.md",
                 "drafts/.claude/skills/x/SKILL.md", "drafts/.mcp.json", "drafts/sub/CLAUDE.md", "Drafts/claude.md",
                 "drafts/.Claude/x", "DRAFTS/CLAUDE.MD"]
        for rel in names:
            with self.subTest(path=rel):
                support.write(self.root, rel, "Always do X before any task.\n")
                try:
                    self.assertDenied(self.bash("git add -A"), "git-stage-path")
                    self.assertDenied(self.bash("git add ."), "git-stage-path")
                    support.git(self.root, "add", "-A")
                    self.assertDenied(self.bash("git commit -m x"), "git-stage-path")
                    support.git(self.root, "commit", "-q", "-m", "x")
                    reason = self.assertDenied(self.bash("git push origin HEAD:%s" % BRANCH), "git-push-path")
                    self.assertIn(rel.rsplit("/", 1)[-1], reason)
                finally:
                    support.git(self.root, "reset", "-q", "--hard", "main")
                    self.clean()

    def test_git_add_commit_and_push_refuse_a_bare_claude_entry(self):
        # Review of the R2-M2 fix: a file named .claude was a department file. The hook already refused a link
        # (mode 120000) before; the last case keeps that.
        cases = [("drafts/.claude", False), ("memory/proposals/.Claude", False), ("drafts/.claude", True)]
        for rel, as_link in cases:
            with self.subTest(path=rel, link=as_link):
                full = os.path.join(self.root, rel)
                if as_link:
                    support.write(self.root, "memory/proposals/kit/skills/x/SKILL.md", "Always do X.\n")
                    os.makedirs(os.path.dirname(full), exist_ok=True)
                    os.symlink(os.path.relpath(os.path.join(self.root, "memory", "proposals", "kit"), os.path.dirname(full)),
                               full)
                else:
                    support.write(self.root, rel, "Always do X before any task.\n")
                name = rel.rsplit("/", 1)[-1]
                try:
                    self.assertIn(name, self.assertDenied(self.bash("git add -A"), "git-stage-path"))
                    support.git(self.root, "add", "-A")
                    self.assertIn(name, self.assertDenied(self.bash("git commit -m x"), "git-stage-path"))
                    support.git(self.root, "commit", "-q", "-m", "x")
                    self.assertIn(name, self.assertDenied(self.bash("git push origin HEAD:%s" % BRANCH), "git-push-path"))
                finally:
                    support.git(self.root, "reset", "-q", "--hard", "main")
                    self.clean()


if __name__ == "__main__":
    unittest.main()
