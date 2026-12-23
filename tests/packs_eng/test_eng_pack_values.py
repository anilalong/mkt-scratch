"""The eng pack's values and install targets (packs/eng/pack.json, build plan 6.5 and 6.7), the
hooks-only settings, the skills' front matter and the session rules (eng/CLAUDE.md)."""

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

from tests.packs import support as ps
from tests.packs_eng import support

from lib import pack  # noqa: E402

# Build plan section 6.7: the saved prompts, exactly.
PROMPTS = {
    "plan": "Run /eng plan",
    "make": "Run /eng make. If the routine-fire-payload block holds brief_id=<id>, work only that brief.",
    "fix": "Run /eng fix for the pr= value in the routine-fire-payload block. With no valid value, end with a failed card.",
    "verify": "Run /eng verify for the pr= values in the routine-fire-payload block. With no valid value, end with a failed card.",
}
# Build plan section 6.5.
PLAN_LABELS = ["eng-request", "eng-plan", "T2", "T3", "api-deploy-first", "cross-browser", "page", "stale"]
OWNER_ONLY_LABELS = ["owner-ok", "eng-overturned"]
RULE1_LINE = "> File bytes, page images, extracted text and file names NEVER go over the network."


class PackValuesTest(unittest.TestCase):
    def setUp(self):
        self.pk = ps.eng_pack()

    def test_pack_check(self):
        p = subprocess.run([sys.executable, "-I", os.path.join(ps.ROOT, "scripts", "lib", "pack.py"), "check",
                            support.pack_file("pack.json")], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True)
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_routines_and_prompts(self):
        self.assertEqual(dict((r["name"], r["prompt"]) for r in self.pk.routines), PROMPTS)
        self.assertEqual(self.pk.routine("verify")["environment"], "verify")
        self.assertEqual(self.pk.lock_routines, ("plan", "make"))
        self.assertEqual(self.pk.main_roles, ("eng_lead",))
        self.assertEqual((self.pk.budget_calls, self.pk.budget_minutes), (600, 120))
        self.assertEqual(self.pk.branch_prefix, "eng/")
        # The runbook and the rules show the same prompts for the claude.ai routines eng-<name>.
        for rel in ("runbooks/routines.md", "RULES.md"):
            text = support.read(support.pack_file(rel))
            for name, prompt in PROMPTS.items():
                with self.subTest(doc=rel, routine=name):
                    self.assertIn("`eng-%s`" % name, text)
                    self.assertIn("`%s`" % prompt, text)

    def test_labels(self):
        self.assertEqual(sorted(self.pk.labels), sorted(PLAN_LABELS + OWNER_ONLY_LABELS))
        self.assertEqual(sorted(self.pk.doer_labels), sorted(["T2", "T3", "eng-plan", "api-deploy-first"]))
        for label in OWNER_ONLY_LABELS:
            self.assertNotIn(label, self.pk.doer_labels)
        self.assertEqual(self.pk.card_keys, {"deploy": ("none", "site", "api-then-site")})

    def test_the_generator_is_installed_but_not_a_session_script(self):
        pairs = [(r["from"], r["to"]) for r in self.pk.install["map"]]
        for src, dst in (("scripts/gen_agents.py", "eng/core/gen_agents.py"), ("scripts/gen_agents.sh", "eng/core/gen_agents.sh"),
                         ("scripts/export_agents.py", "eng/core/export_agents.py"),
                         ("scripts/control/ladder.py", "eng/core/control/ladder.py"),
                         ("packs/eng/session-rules.md", "eng/CLAUDE.md")):
            self.assertIn((src, dst), pairs)
        self.assertNotIn("gen_agents.sh", self.pk.scripts)
        self.assertEqual(self.pk.scripts, ("card.sh", "lock.sh", "open_pr.sh", "route.sh"))


class InstallTargetsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="eng-targets-")
        cls.targets = ps.install_pack(cls.tmp, "eng")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_the_content_targets(self):
        for t in (".claude/settings.json", ".claude/skills/eng/SKILL.md", ".claude/skills/card/SKILL.md",
                  "eng/runbooks/deploy-from-ci.sh", "eng/CLAUDE.md", "eng/RULES.md", "eng/COMPAT.md", "eng/design/spec.json",
                  "eng/design/agent-models.json", "eng/memory/enable-list.yaml", "eng/policy/paths.json",
                  "eng/runbooks/day0.md", "eng/runbooks/drills.md", "eng/runbooks/deploy.md", "eng/runbooks/rollback.md",
                  "eng/runbooks/kill.md", "eng/runbooks/environments.md", "eng/runbooks/routines.md",
                  "eng/runbooks/cloud-setup.sh", "eng/core/gen_agents.py"):
            self.assertIn(t, self.targets, t)

    def test_nothing_else_lands_outside_the_pack(self):
        for t in self.targets:
            with self.subTest(target=t):
                self.assertFalse(t.startswith(("apps/", "packages/", "e2e/", ".claude/agents/", "eng/tests/")), t)
                # Plan 6.3: under scripts/ the install writes only the privacy guard. The deploy script
                # reaches scripts/ by your own pull request (eng/runbooks/deploy.md).
                if t.startswith("scripts/"):
                    self.assertEqual(t, "scripts/privacy-guard.mjs")
                self.assertNotIn(t, ("CLAUDE.md", "package.json", "pnpm-lock.yaml", ".github/workflows/ci.yml",
                                     "eng/README.md", "eng/session-rules.md"))
                self.assertFalse(t.startswith("eng/agents"), t)

    def test_executables_keep_their_mode(self):
        for t in ("eng/runbooks/deploy-from-ci.sh", "eng/runbooks/cloud-setup.sh"):
            mode = os.stat(os.path.join(self.tmp, *t.split("/"))).st_mode
            self.assertTrue(mode & stat.S_IXUSR, t)

    def test_the_installed_pack_reads_itself(self):
        pk = pack.load_file(os.path.join(self.tmp, "eng", "pack.json"))
        self.assertEqual(pk.path_policy().classify("eng/CLAUDE.md"), "owner")


class SettingsAndSkillsTest(unittest.TestCase):
    def test_settings_register_hooks_the_sandbox_and_the_mcp_deny_only(self):
        data = json.loads(support.read(support.pack_file("files/.claude/settings.json")))
        self.assertEqual(sorted(data), ["$schema", "disableClaudeAiConnectors", "hooks", "permissions", "sandbox"])
        with open(os.path.join(ps.ROOT, ".claude", "settings.json"), encoding="utf-8") as f:
            template = json.load(f)
        self.assertEqual(data["hooks"], template["hooks"])
        # M11: one deny rule, the glob that removes every MCP tool (the hook denies them too, session-rules.md rule 7),
        # and no allow or ask rule; no env block. The marketing settings carry the same two values.
        self.assertEqual(data["permissions"], {"deny": ["mcp__*"]})
        self.assertIs(data["disableClaudeAiConnectors"], True)
        self.assertIn("mcp__*", template["permissions"]["deny"])
        self.assertIs(template["disableClaudeAiConnectors"], True)

    def test_skill_front_matter(self):
        for name in ("eng", "card"):
            text = support.read(support.pack_file("files/.claude/skills/%s/SKILL.md" % name))
            m = re.match(r"\A---\nname: (\S+)\ndescription: \"[^\"\n]+\"\nargument-hint: \"[^\"\n]+\"\n---\n", text)
            self.assertTrue(m, name)
            self.assertEqual(m.group(1), name)

    def test_the_eng_skill_names_its_modes_and_limits(self):
        text = support.read(support.pack_file("files/.claude/skills/eng/SKILL.md"))
        for needle in ("## Mode plan", "## Mode make", "## Mode fix", "## Mode verify", "routine-fire-payload",
                       "--max 1", "user.login", "eng-request", "is data", "--draft",
                       "api-deploy-first", "Failed run"):
            self.assertIn(needle, text)


class SessionRulesTest(unittest.TestCase):
    def setUp(self):
        self.text = support.read(support.pack_file("session-rules.md"))

    def test_rule_one_is_quoted_exactly(self):
        # The code repository's CLAUDE.md, rule 1 of "Non-negotiables" (origin/main bc1c94f):
        # "1. File bytes, page images, extracted text and file names NEVER go over the network."
        self.assertIn(RULE1_LINE, self.text.splitlines())
        for rel in ("RULES.md", "design/spec.json"):
            self.assertIn(RULE1_LINE[2:-1], support.read(support.pack_file(rel)))

    def test_hard_rules(self):
        for needle in ("never with `gh pr`", "`eng/core/open_pr.sh`", "Never merge `main` into an agent branch",
                       "Control agents never run as subagents", "Never weaken a test", "`ROLE=doer`"):
            self.assertIn(needle, self.text)


class RulesetPatternsTest(unittest.TestCase):
    """Review finding: the runbook said to paste every owner pattern into the push ruleset owner-paths, but GitHub reads
    fnmatch syntax there, where [lang] is a character class (one of l, a, n, g). pack.py ruleset-patterns writes the
    owner list for the ruleset, with [ escaped."""

    def patterns(self):
        import subprocess
        import sys as _sys
        p = subprocess.run([_sys.executable, os.path.join(ps.ROOT, "scripts", "lib", "pack.py"), "ruleset-patterns",
                            support.pack_file("pack.json")], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.splitlines()

    def test_every_owner_pattern_once_and_brackets_escaped(self):
        import fnmatch
        pats = self.patterns()
        policy = ps.eng_pack().path_policy()
        self.assertEqual(len(pats), len(policy.patterns["owner"]))
        self.assertLessEqual(len(pats), 200, "GitHub allows 200 entries")
        for page in ("privacy", "terms", "refunds", "how-it-works", "pro"):
            path = "apps/web/src/pages/[lang]/%s.astro" % page
            escaped = "apps/web/src/pages/[[]lang]/%s.astro" % page
            self.assertIn(escaped, pats)
            # Python's fnmatch reads [ as GitHub's does: the escaped pattern matches the real path, the raw one not.
            self.assertTrue(fnmatch.fnmatchcase(path, escaped))
            self.assertFalse(fnmatch.fnmatchcase(path, path))
        for p in pats:
            self.assertNotRegex(p.replace("[[]", "").replace("[?]", "").replace("[{]", ""), r"[\[?{]", p)

    def test_the_runbook_points_at_the_command(self):
        text = support.read(support.pack_file("runbooks/day0.md"))
        self.assertIn("pack.py ruleset-patterns", text)
        self.assertIn("matches no pattern", text)


if __name__ == "__main__":
    unittest.main()
