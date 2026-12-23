""".claude/skills/rerun/SKILL.md: front matter, style, and every command it gives passes the Bash policy.

The commands are extracted exactly as tests/integration/test_integration_skill_commands.py
extracts them (that test globs .claude/skills/*/SKILL.md, so it checks this skill too).
"""

import os
import re
import sys
import unittest

from tests.integration import test_integration_skill_commands as sc
from tests.skills import helpers
from tests.skills import test_skills_skillmd as sm

ROOT = helpers.ROOT
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from lib import bash_policy, miniyaml  # noqa: E402

PATH = os.path.join(ROOT, ".claude", "skills", "rerun", "SKILL.md")


def text():
    with open(PATH, encoding="utf-8") as f:
        return f.read()


def commands():
    return [c for _span, c in sc.commands_in(PATH)]


class RerunSkillFileTest(unittest.TestCase):
    def test_front_matter(self):
        fm_text = sm.front_matter(text())
        self.assertIsNotNone(fm_text)
        fm = miniyaml.loads(fm_text)
        self.assertEqual(fm.get("name"), "rerun")
        self.assertGreater(len(fm.get("description", "")), 40)
        self.assertIn("blind", fm["description"])
        # Owner-invoked only: the model may not start a rerun on its own.
        self.assertEqual(fm.get("disable-model-invocation"), "true")
        self.assertEqual(fm.get("argument-hint"), "BRIEF_ID")
        for line in fm_text.splitlines():
            _key, _, value = line.partition(":")
            value = value.strip()
            if value.startswith('"'):
                self.assertTrue(value.endswith('"') and '"' not in value[1:-1], line)
            else:
                self.assertNotIn(": ", value, line)
                self.assertNotIn(" #", value, line)

    def test_size_and_style(self):
        body = text()
        self.assertLess(len(body.splitlines()), 150)
        for token in sm.FORBIDDEN_TOKENS:
            self.assertNotIn(token, body)
        self.assertEqual(re.findall(r"\$(?!ARGUMENTS\b)", body), [])
        for span in sm.code_spans(body):
            self.assertFalse(sm.FORBIDDEN_CHARS.intersection(span), span)

    def test_the_skill_commands_test_picks_it_up(self):
        self.assertIn(PATH, sc.skill_files())
        self.assertGreater(len(commands()), 20)

    def test_every_command_passes_the_bash_policy(self):
        for span, cmd in sc.commands_in(PATH):
            with self.subTest(command=span):
                unquoted = re.sub(r'"[^"]*"', '""', cmd)
                self.assertNotRegex(unquoted, r"\b[A-Z][A-Z_]{2,}\b(?![a-z])", "a placeholder was left unsubstituted")
                ok, rule, reason = bash_policy.check(cmd, sc.SLUG, ROOT, cwd=ROOT)
                self.assertTrue(ok, "%r denied by %s: %s" % (cmd, rule, reason))
        # The skill_md test's own substitution agrees.
        for span in sm.code_spans(text()):
            if sm.is_command(span):
                ok, rule, reason = bash_policy.check(sm.substitute(span), "acme/mkt", ROOT, cwd=ROOT)
                self.assertTrue(ok, "%r denied by %s: %s" % (span, rule, reason))

    def test_scripts_are_already_on_the_session_list(self):
        """No DOER_SCRIPTS change: the skill calls only scripts other skills already call."""
        called = set()
        for cmd in commands():
            m = re.match(r"^(?:\./)?scripts/([A-Za-z0-9_.-]+\.sh)\b", cmd)
            if m:
                called.add(m.group(1))
        self.assertEqual(called, {"card.sh", "fetch_control_memory.sh", "route.sh", "open_pr.sh"})
        self.assertTrue(called.issubset(set(bash_policy.DOER_SCRIPTS)))
        self.assertNotIn("lock.sh", text(), "a rerun takes no run lock")

    def test_git_writes_only_the_rerun_branch(self):
        for cmd in commands():
            if not cmd.startswith("git "):
                continue
            for ref in re.findall(r"claude/[A-Za-z0-9._/-]+", cmd):
                with self.subTest(command=cmd, ref=ref):
                    self.assertEqual(ref, "claude/rerun/2026-10-20/B-2026w43-01")
            if cmd.startswith("git push"):
                self.assertEqual(cmd, "git push origin claude/rerun/2026-10-20/B-2026w43-01")
            self.assertNotRegex(cmd, r"^git (show|grep)\b.*(drafts|cards|actions)/",
                                "the session reads no earlier output")

    def test_no_direct_gh_api_write(self):
        for cmd in commands():
            if cmd.startswith("gh "):
                self.assertNotRegex(cmd, r"-X (POST|PATCH|PUT|DELETE)|/labels|/pulls\b.*-f|git/")

    def test_key_steps_in_order(self):
        body = text()
        order = [
            "`scripts/card.sh rerun BRIEF_ID DATE`",
            "`git switch -c claude/rerun/DATE/BRIEF_ID origin/main`",
            "`scripts/card.sh new CARD_ID --agent OWNER --tier TIER`",
            "Call the Agent tool with subagent_type OWNER",
            "`scripts/card.sh validate cards/CARD_ID.md`",
            "`scripts/route.sh --tier-floor TIER --card cards/CARD_ID.md`",
            "`git status --short`",
            "`scripts/card.sh rerun BRIEF_ID DATE --write`",
            "`git add drafts/rerun/BRIEF_ID cards/CARD_ID.md`",
            "`git push origin claude/rerun/DATE/BRIEF_ID`",
            "`scripts/open_pr.sh --branch claude/rerun/DATE/BRIEF_ID --title \"Rerun BRIEF_ID blind\" "
            "--body-file drafts/rerun/BRIEF_ID/manifest.md --label T2`",
            "`scripts/card.sh validate --changed`",
            "`git add ledger/audit`",
        ]
        positions = []
        for part in order:
            self.assertIn(part, body)
            positions.append(body.index(part, positions[-1] if positions else 0))
        self.assertEqual(positions, sorted(positions))

    def test_blind_rules_are_stated(self):
        body = text()
        rules = body.split("## Blind rules", 1)[1].split("## Steps", 1)[0]
        for part in ("`drafts/`", "`cards/`", "`actions/`", "`scripts/card.sh rerun`", "`context=`", "`input=`",
                     "untrusted_inputs are not fetched", "action_hash is none", "status must be failed"):
            self.assertIn(part, rules)
        prompt = body.split("Call the Agent tool with subagent_type OWNER", 1)[1].split("\n8. ", 1)[0]
        for part in ("Read only these files", "drafts/, cards/, actions/, inputs/untrusted/",
                     "do not search the repository for BRIEF_ID", "never under actions/", "sources lists exactly"):
            self.assertIn(part, prompt)
        # A retry gets the validator's lines, never the earlier result.
        self.assertIn("with the error lines only", body)

    def test_label_rule(self):
        body = text()
        self.assertIn("--label T2", body)
        self.assertIn("pass `--label T3` instead of `--label T2`", body)
        self.assertNotIn("friday-batch", body)

    def test_skill_directory_list(self):
        """The integration test's list of skills must gain rerun (an integrator edit, see the report)."""
        names = sorted(os.path.basename(os.path.dirname(p)) for p in sc.skill_files())
        self.assertIn("rerun", names)
        self.assertTrue({"card", "intake", "make", "plan", "route"}.issubset(names))


if __name__ == "__main__":
    unittest.main()
