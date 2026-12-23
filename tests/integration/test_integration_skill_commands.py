"""Every shell command the skills (and CLAUDE.md) tell a session to run passes the Bash policy.

The commands are taken from the fenced code blocks and the backticked spans of each
.claude/skills/*/SKILL.md and of CLAUDE.md. Placeholders (words in capitals such as
DATE or BRIEF_ID, and <date>-style ones) are replaced by sample values, then each
command goes through scripts/lib/bash_policy.check with the repository slug
acme/mkt-demo, exactly as the PreToolUse hook would check it in a doer session.

Also: every scripts/<name>.sh that the skills, CLAUDE.md, the runbooks, README.md,
COMPAT.md or docs/before-day0.md name exists directly in scripts/ and is executable.
"""

import glob
import os
import re
import stat
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from lib import bash_policy  # noqa: E402

SLUG = "acme/mkt-demo"
SKILLS_DIR = os.path.join(ROOT, ".claude", "skills")

# Programs that start a shell command. Anything else in a code span is prose
# (a path, a key, a value), not a command.
SHELL_WORDS = {
    "git", "gh", "bash", "sh", "zsh", "python", "python3", "curl", "wget", "cat", "echo", "date",
    "printenv", "ls", "mkdir", "rm", "cd", "sed", "awk", "jq", "env", "export", "source", "cp", "mv",
    "touch", "grep", "find", "claude", "npm", "npx", "pip", "uv", "make", "head", "tail", "tee",
}

# Placeholder -> sample value. Longer names first so BRIEF_ID wins over ID.
PLACEHOLDERS = [
    ("ROLE_AGENT", "chief_of_staff"), ("BRIEF_ID", "B-2026w43-01"), ("CARD_ID", "B-2026w43-01"),
    ("CARD_TIER", "T2"), ("ROUTINE", "talk-office"), ("DIRECTIVE", "directives/2026-10-20-1.md"),
    ("DELIVERABLE", "Canvas v1"), ("BRANCH", "claude/make/2026-10-20/B-2026w43-01"),
    ("MONDAY", "2026-10-19"), ("FROM", "2026-10-12"), ("STATUS", "done"), ("OWNER", "head_pmm"), ("AGENT", "head_pmm"),
    ("ANSWER", "acquired"), ("TITLE", "T0 B-2026w43-01"), ("QUERY_NAME", "by-tool"),
    ("QUERY", "SELECT count() FROM events"),
    ("FLAGS", "--first-run"), ("WEEK", "2026-w43"), ("PLAN", "plan/2026-w43.md"), ("DATE", "2026-10-20"),
    ("TIME", "061700"), ("MODE", "make"), ("TIER", "T2"), ("ROLE", "doer"), ("KEY", "research_draft"),
    ("ID", "cmo"), ("N", "3"), ("BASE", "main"), ("URL", "https://example.com/pricing"),
    ("PHASE", "Compound and second channel"),
    ("<date>", "2026-10-20"), ("<YYYY-MM-DD>", "2026-10-20"), ("<day0>", "2026-10-26"),
    ("<brief_id>", "B-2026w43-01"), ("<id>", "cmo"), ("<routine>", "make"),
]


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def strip_front_matter(text):
    return re.sub(r"\A---\n.*?\n---\n", "", text, count=1, flags=re.S)


def code_spans(text):
    """Lines of fenced code blocks, then inline code spans, outside the front matter."""
    body = strip_front_matter(text)
    spans = []
    for block in re.findall(r"^```[^\n]*\n(.*?)^```", body, re.S | re.M):
        spans.extend(line.strip() for line in block.splitlines() if line.strip())
    body = re.sub(r"^```[^\n]*\n.*?^```", "", body, flags=re.S | re.M)
    spans.extend(s.strip() for s in re.findall(r"`([^`\n]+)`", body))
    return spans


def is_command(span):
    words = span.split()
    if not words:
        return False
    first = words[0]
    return first in SHELL_WORDS or first.startswith("scripts/") or first.startswith("./scripts/")


def substitute(cmd):
    for word, value in PLACEHOLDERS:
        if word.startswith("<"):
            cmd = cmd.replace(word, value)
        else:
            cmd = re.sub(r"(?<![A-Za-z0-9_<])%s(?![A-Za-z0-9_>])" % re.escape(word), value, cmd)
    return cmd


def skill_files():
    return sorted(glob.glob(os.path.join(SKILLS_DIR, "*", "SKILL.md")))


def commands_in(path):
    return [(span, substitute(span)) for span in code_spans(read(path)) if is_command(span)]


class SkillCommandsPassTheBashPolicy(unittest.TestCase):
    def test_skills_exist(self):
        names = sorted(os.path.basename(os.path.dirname(p)) for p in skill_files())
        self.assertEqual(names, ["card", "intake", "make", "plan", "rerun", "route", "talk"])

    def test_every_skill_command_is_allowed(self):
        total = 0
        for path in skill_files():
            name = os.path.basename(os.path.dirname(path))
            cmds = commands_in(path)
            self.assertTrue(cmds, "%s names no command" % name)
            for span, cmd in cmds:
                total += 1
                with self.subTest(skill=name, command=span):
                    unquoted = re.sub(r'"[^"]*"', '""', cmd)
                    self.assertNotRegex(unquoted, r"\b[A-Z][A-Z_]{2,}\b(?![a-z])",
                                        "a placeholder was left unsubstituted")
                    ok, rule, reason = bash_policy.check(cmd, SLUG, ROOT, cwd=ROOT)
                    self.assertTrue(ok, "%r denied by %s: %s" % (cmd, rule, reason))
        # The five skills give well over a hundred commands; a sudden drop means the
        # extraction broke, not that the skills got simpler.
        self.assertGreater(total, 90)

    def test_claude_md_commands_are_allowed(self):
        # CLAUDE.md also names forbidden commands in prose ("never `gh pr`"), so only its
        # concrete script invocations are commands to check.
        cmds = [(s, c) for s, c in commands_in(os.path.join(ROOT, "CLAUDE.md"))
                if re.match(r"^scripts/[A-Za-z0-9_.-]+\.sh(\s|$)", c)]
        # One owner tool is named there for build sessions on the owner's machine (docs/CONTRACTS.md
        # section 1.1). It is not a session command: the policy denies it to a doer, as every owner tool.
        owner_tools = ("scripts/build_preflight.sh",)
        owner = [(s, c) for s, c in cmds if c.split()[0] in owner_tools]
        cmds = [(s, c) for s, c in cmds if c.split()[0] not in owner_tools]
        self.assertTrue(cmds)
        for span, cmd in cmds:
            with self.subTest(command=span):
                ok, rule, reason = bash_policy.check(cmd, SLUG, ROOT, cwd=ROOT)
                self.assertTrue(ok, "%r denied by %s: %s" % (cmd, rule, reason))
        self.assertEqual([s for s, _ in owner], ["scripts/build_preflight.sh <package number>"])
        for cmd in ("scripts/build_preflight.sh 2.1", "bash scripts/build_preflight.sh 0.6"):
            with self.subTest(owner_tool=cmd):
                ok, rule, _ = bash_policy.check(cmd, SLUG, ROOT, cwd=ROOT)
                self.assertEqual((ok, rule), (False, "bash-script"))

    def test_memory_command_examples_are_allowed(self):
        """Commands the memory sections show agents (analytics queries, fetches) pass too."""
        found = 0
        for path in sorted(glob.glob(os.path.join(ROOT, "memory", "*.md"))):
            for span, cmd in commands_in(path):
                found += 1
                with self.subTest(doc=os.path.basename(path), command=span):
                    ok, rule, reason = bash_policy.check(cmd, SLUG, ROOT, cwd=ROOT)
                    self.assertTrue(ok, "%r denied by %s: %s" % (cmd, rule, reason))
        self.assertGreater(found, 0)

    def test_key_flows_are_covered(self):
        """The commands that carry the Day 0 and routine flows are present and allowed."""
        wanted = {
            "intake": ["scripts/day0.sh --dry-run", "git switch -c claude/intake/2026-10-20",
                       "git push origin claude/intake/2026-10-20"],
            "make": ["scripts/lock.sh make 2026-10-20", "scripts/fetch_control_memory.sh",
                     "git switch -c claude/smoke/2026-10-20/run origin/main",
                     "git push origin claude/smoke/2026-10-20/run",
                     "scripts/card.sh due 2026-10-20"],
            # The plan branch is a placeholder (claude/plan/<date>/plan or /owner, section 29.5); the lock
            # and the branch of a duplicate run name the routine.
            "plan": ["scripts/lock.sh plan 2026-10-20", "scripts/card.sh new plan-2026-10-20 --agent cmo --tier T2",
                     "git switch -c claude/plan/2026-10-20/duplicate-061700 origin/main",
                     "git push origin claude/plan/2026-10-20/duplicate-061700", "scripts/wake.sh wake cmo cmo"],
        }
        for name, needles in wanted.items():
            cmds = [c for _s, c in commands_in(os.path.join(SKILLS_DIR, name, "SKILL.md"))]
            for needle in needles:
                with self.subTest(skill=name, command=needle):
                    self.assertTrue(any(c.startswith(needle) for c in cmds), "%s does not run %r" % (name, needle))

    def test_smoke_branch_does_not_collide_with_its_lock(self):
        """git cannot hold claude/smoke and claude/smoke/<date>/lock at once (CONTRACTS section 4)."""
        for path in skill_files():
            for _span, cmd in commands_in(path):
                if cmd.startswith("git ") and "claude/" in cmd:
                    for ref in re.findall(r"claude/[A-Za-z0-9._/-]+", cmd):
                        parts = ref.split("/")
                        with self.subTest(ref=ref):
                            # every run branch is claude/<routine>/<date>/<leaf>, or a t0/intake branch
                            if parts[1] in ("sense", "make", "plan", "review", "retro", "smoke"):
                                self.assertEqual(len(parts), 4, ref)

    def test_session_script_list_is_exactly_what_the_skills_call(self):
        """D1: bash_policy.DOER_SCRIPTS holds the scripts the skills invoke, no more and no fewer."""
        called = set()
        for path in skill_files():
            for _span, cmd in commands_in(path):
                m = re.match(r"^(?:bash )?(?:\./)?scripts/([A-Za-z0-9_.-]+\.sh)\b", cmd)
                if m:
                    called.add(m.group(1))
        self.assertEqual(sorted(called), sorted(bash_policy.DOER_SCRIPTS))
        for name in bash_policy.DOER_SCRIPTS:
            self.assertTrue(os.path.isfile(os.path.join(ROOT, "scripts", name)), name)

    def test_skills_call_no_direct_gh_api_write(self):
        """D2: pull requests, labels and git data go through open_pr.sh and lock.sh only."""
        for path in skill_files():
            for _span, cmd in commands_in(path):
                if cmd.startswith("gh api"):
                    with self.subTest(command=cmd):
                        self.assertNotRegex(cmd, r"-X (POST|PATCH|PUT|DELETE)|/labels|/pulls\b.*-f|git/")

    def test_the_policy_is_not_vacuous(self):
        """Sanity: the same check denies what the skills must never run."""
        for cmd in ("python3 scripts/card.py today", "gh pr create --fill", "git push origin main",
                    "git push --force origin claude/x", "curl https://example.com",
                    "scripts/card.sh today; rm -rf .", "scripts/nope.sh", "scripts/init_control_state.sh",
                    "gh api repos/acme/mkt-demo/pulls -f head=claude/x -f base=claude/y"):
            with self.subTest(command=cmd):
                ok, _rule, _reason = bash_policy.check(cmd, SLUG, ROOT, cwd=ROOT)
                self.assertFalse(ok, cmd)


DOCS_NAMING_SCRIPTS = ["CLAUDE.md", "README.md", "COMPAT.md", "docs/before-day0.md"]


class NamedScriptsExist(unittest.TestCase):
    def sources(self):
        out = [os.path.join(ROOT, p) for p in DOCS_NAMING_SCRIPTS]
        out += sorted(glob.glob(os.path.join(ROOT, "runbooks", "*.md")))
        out += skill_files()
        return [p for p in out if os.path.isfile(p)]

    def test_named_shell_scripts_exist_and_are_executable(self):
        seen = set()
        for path in self.sources():
            for name in re.findall(r"scripts/([A-Za-z0-9_.-]+\.sh)\b", read(path)):
                seen.add(name)
                full = os.path.join(ROOT, "scripts", name)
                with self.subTest(doc=os.path.relpath(path, ROOT), script=name):
                    self.assertTrue(os.path.isfile(full), "scripts/%s does not exist" % name)
                    self.assertTrue(os.stat(full).st_mode & stat.S_IXUSR, "scripts/%s is not executable" % name)
        for must in ("day0.sh", "card.sh", "open_pr.sh", "lock.sh", "wake.sh", "route.sh",
                     "fetch_control_memory.sh", "fetch_untrusted.sh", "init_control_state.sh",
                     "set_first_wake.sh", "analytics.sh"):
            self.assertIn(must, seen)

    def test_every_shell_script_is_executable(self):
        for path in sorted(glob.glob(os.path.join(ROOT, "scripts", "*.sh"))):
            with self.subTest(script=os.path.basename(path)):
                self.assertTrue(os.stat(path).st_mode & stat.S_IXUSR)
                with open(path, encoding="utf-8") as f:
                    self.assertTrue(f.readline().startswith("#!"), "no shebang")


if __name__ == "__main__":
    unittest.main()
