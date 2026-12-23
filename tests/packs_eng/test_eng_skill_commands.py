"""Every command that the eng skills tell a session to run passes the eng Bash policy, in the
installed layout, exactly as the PreToolUse hook checks it (docs/CONTRACTS.md sections 10 and 26.5).

The commands are taken from the fenced code blocks and the code spans of
packs/eng/files/.claude/skills/{eng,card}/SKILL.md and of packs/eng/session-rules.md (eng/CLAUDE.md).
Placeholders (words in capitals) are replaced by sample values first."""

import os
import re
import shutil
import unittest

from tests.packs_eng import support

from lib import bash_policy, pack  # noqa: E402

ENG_SKILL = support.pack_file("files/.claude/skills/eng/SKILL.md")
CARD_SKILL = support.pack_file("files/.claude/skills/card/SKILL.md")
SESSION_RULES = support.pack_file("session-rules.md")


class SkillCommandsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root, _ = support.installed()
        cls.pk = pack.load_file(os.path.join(cls.root, "eng", "pack.json"))
        cls.eng = support.skill_commands(support.read(ENG_SKILL))
        cls.card = support.skill_commands(support.read(CARD_SKILL))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def check(self, cmd, mode=""):
        return bash_policy.check(cmd, support.SLUG, self.root, cwd=self.root, pack=self.pk, mode=mode)

    def test_every_skill_command_is_allowed(self):
        total = 0
        for name, cmds in (("eng", self.eng), ("card", self.card)):
            self.assertTrue(cmds, name)
            for span, cmd in cmds:
                total += 1
                with self.subTest(skill=name, command=span):
                    unquoted = re.sub(r'"[^"]*"', '""', cmd).replace("HEAD", "head").replace("-X GET", "")
                    self.assertNotRegex(unquoted, r"\b[A-Z][A-Z_]{2,}\b(?![a-z])", "a placeholder was left")
                    mode = "verify" if cmd == "pnpm e2e:live" else ""
                    ok, rule, reason = self.check(cmd, mode)
                    self.assertTrue(ok, "%r denied by %s: %s" % (cmd, rule, reason))
        # The two skills give well over sixty commands; a sudden drop means the extraction broke.
        self.assertGreater(total, 60)

    def test_e2e_live_runs_only_in_the_verify_environment(self):
        self.assertIn("pnpm e2e:live", [c for _s, c in self.eng])
        ok, rule, _reason = self.check("pnpm e2e:live")
        self.assertEqual((ok, rule), (False, "bash-pnpm"))
        self.assertTrue(self.check("pnpm e2e:live", "verify")[0])

    def test_the_skills_call_exactly_the_pack_scripts(self):
        called = set()
        for _span, cmd in self.eng + self.card:
            m = re.match(r"^(?:bash )?(?:\./)?eng/core/([A-Za-z0-9_.-]+\.sh)\b", cmd)
            if m:
                called.add(m.group(1))
        self.assertEqual(sorted(called), sorted(self.pk.scripts))

    def test_no_direct_gh_api_write_but_issue_comments(self):
        for _span, cmd in self.eng + self.card:
            if not cmd.startswith("gh api"):
                continue
            with self.subTest(command=cmd):
                self.assertNotRegex(cmd, r"/labels|/pulls\S* .*-f|/git/|-X (POST|PATCH|PUT|DELETE)")
                if " -f " in cmd and "-X GET" not in cmd:
                    self.assertRegex(cmd, r"^gh api repos/%s/issues/[0-9]+/comments -f \"body=" % support.SLUG)

    def test_key_flows_are_present(self):
        cmds = [c for _s, c in self.eng]
        for needle in ("eng/core/card.sh today", "eng/core/lock.sh plan 2026-11-03", "eng/core/lock.sh make 2026-11-03",
                       "eng/core/card.sh due 2026-11-03 --max 1", "eng/core/card.sh close-briefs",
                       "gh api -X GET repos/airalong/unplugpdf/issues -f state=open -f labels=eng-request -f creator=anilalong",
                       "git switch -c eng/plan/2026-11-03/week origin/main", "pnpm install --frozen-lockfile",
                       "pnpm e2e --project=chromium e2e/seo.spec.ts e2e/network.spec.ts e2e/tools/merge.spec.ts",
                       "pnpm lhci", "eng/core/route.sh --tier-floor T2 --card eng/cards/E-2026w45-01.md",
                       "eng/core/card.sh validate --changed", "git add eng/ledger/audit", "git remote get-url origin",
                       "eng/core/card.sh new verify-2026-11-03 --agent qa_engineer --tier T0"):
            with self.subTest(command=needle):
                self.assertTrue(any(c.startswith(needle) for c in cmds), needle)
        opens = [c for c in cmds if c.startswith("eng/core/open_pr.sh")]
        self.assertTrue(any("--label eng-plan" in c for c in opens))
        self.assertTrue(any("--label api-deploy-first" in c for c in opens) or
                        "--label api-deploy-first" in support.read(ENG_SKILL))

    def test_a_branch_behind_main_ends_in_a_failed_run(self):
        """Review of template PR #1, M2: make state=pushed and fix switch to an existing branch; one cut from an
        older main is refused with git-behind-main, and the run says the owner must press Update branch."""
        text = support.read(ENG_SKILL)
        rules = text.split("## Rules for every mode", 1)[1].split("### The fire payload", 1)[0]
        self.assertIn("denied with `git-behind-main`", rules)
        self.assertIn('Do "Failed run" with that reason', rules)
        self.assertIn("press Update branch", rules)
        self.assertIn("An Agent call denied with `agent-not-main` is the same case for an agent", rules)
        self.assertIn("run `git switch BRANCH` and go to step g", text)
        self.assertIn("Run `git switch BRANCH`, then `git rev-parse HEAD`", text)

    def test_open_pr_labels_are_doer_labels(self):
        text = support.read(ENG_SKILL)
        for label in re.findall(r"--label ([A-Za-z0-9._-]+)", text):
            label = {"TIER": "T2"}.get(label, label)
            self.assertIn(label, self.pk.doer_labels, label)
        for label in ("owner-ok", "eng-overturned", "cross-browser", "eng-request", "page"):
            self.assertNotIn("--label %s" % label, text)

    def test_run_branches_never_collide_with_a_lock(self):
        """git cannot hold eng/<routine>/<date> beside eng/<routine>/<date>/lock (CONTRACTS section 4)."""
        for _span, cmd in self.eng + self.card:
            if not cmd.startswith(("git ", "eng/core/open_pr.sh")):
                continue
            for ref in re.findall(r"(?<![A-Za-z0-9_/.-])eng/(?:plan|make|fix|verify)/[A-Za-z0-9._/-]+", cmd):
                if ref.endswith(".md"):
                    continue
                with self.subTest(ref=ref):
                    self.assertEqual(len(ref.split("/")), 4, ref)

    def test_the_session_rules_list_the_pack_pnpm_commands(self):
        text = support.read(SESSION_RULES)
        for c in self.pk.pnpm["commands"]:
            self.assertIn("`pnpm %s`" % " ".join(c["words"]), text)
        self.assertIn("`pnpm e2e --project=chromium`", text)
        for name in self.pk.scripts:
            self.assertIn("`eng/core/%s`" % name, text)

    def test_the_policy_is_not_vacuous(self):
        for cmd in ("pnpm add left-pad", "pnpm e2e --project=chromium", "pnpm e2e --project=webkit e2e/seo.spec.ts",
                    "npx wrangler deploy", "node scripts/check-deploy.mjs", "pnpm cf:deploy", "pnpm run cf:deploy:api",
                    "pnpm --filter @unplugpdf/web exec wrangler deploy", "pnpm install",
                    "git push origin HEAD:claude/x", "git push origin HEAD:main", "git merge origin/main",
                    "gh pr create --fill", "gh api repos/airalong/unplugpdf/issues/1/labels -f labels=owner-ok",
                    "gh api repos/other/repo/issues", "eng/core/gen_agents.sh", "scripts/deploy-from-ci.sh --run 1",
                    "scripts/card.sh today", "curl https://example.com"):
            with self.subTest(command=cmd):
                self.assertFalse(self.check(cmd, "verify")[0], cmd)

    def test_routine_prompts_name_the_skill_modes(self):
        text = support.read(ENG_SKILL)
        for r in self.pk.routines:
            self.assertTrue(r["prompt"].startswith("Run /eng %s" % r["name"]), r["prompt"])
            self.assertIn("## Mode %s" % r["name"], text)
            self.assertIn("`Run /eng %s`" % r["name"], text)


if __name__ == "__main__":
    unittest.main()
