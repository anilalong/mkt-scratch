"""The Bash rule per pack (docs/CONTRACTS.md sections 10 and 26.5): the eng pack allows fixed pnpm
commands only, eng/ branches and the eng/core/ scripts; marketing is unchanged."""

import os
import shutil
import tempfile
import unittest

from tests.packs import support

from lib import bash_policy, pack  # noqa: E402

SLUG = "airalong/unplugpdf"


class EngBashTest(unittest.TestCase):
    def setUp(self):
        self.pk = support.eng_pack()
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="mkt-packs-bash-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        for name in ("card.sh", "lock.sh", "open_pr.sh", "route.sh", "gen_agents.sh"):
            support.write(self.root, "eng/core/" + name, "#!/bin/bash\n", mode=0o755)
        support.write(self.root, "scripts/card.sh", "#!/bin/bash\n", mode=0o755)

    def check(self, cmd, mode="", cwd=None):
        return bash_policy.check(cmd, SLUG, self.root, cwd=cwd or self.root, pack=self.pk, mode=mode)

    def assertAllowed(self, cmd, **kw):
        ok, rule, reason = self.check(cmd, **kw)
        self.assertTrue(ok, "%s: %s %s" % (cmd, rule, reason))

    def assertDenied(self, cmd, rule=None, **kw):
        ok, got, reason = self.check(cmd, **kw)
        self.assertFalse(ok, cmd)
        if rule:
            self.assertEqual(got, rule, "%s: %s" % (cmd, reason))
        return reason

    def test_fixed_pnpm_commands(self):
        for cmd in ("pnpm install --frozen-lockfile", "pnpm typecheck", "pnpm lint", "pnpm test", "pnpm build",
                    "pnpm size", "pnpm content-dates", "pnpm og", "pnpm lhci", "pnpm run licences"):
            with self.subTest(cmd=cmd):
                self.assertAllowed(cmd)

    def test_named_e2e_specs(self):
        self.assertAllowed("pnpm e2e --project=chromium e2e/home.spec.ts")
        self.assertAllowed("pnpm e2e --project=chromium e2e/home.spec.ts e2e/tools/compress.spec.ts")
        for cmd in ("pnpm e2e", "pnpm e2e --project=chromium", "pnpm e2e --project=firefox e2e/home.spec.ts",
                    "pnpm e2e e2e/home.spec.ts", "pnpm e2e --project=chromium ../e2e/home.spec.ts",
                    "pnpm e2e --project=chromium e2e/../x.spec.ts", "pnpm e2e --project=chromium /tmp/x.spec.ts",
                    "pnpm e2e --project=chromium e2e/home.ts", "pnpm e2e --project=chromium apps/x.spec.ts",
                    "pnpm e2e --project=chromium e2e/home.spec.ts --headed",
                    "pnpm e2e --project=chromium " + " ".join("e2e/s%d.spec.ts" % i for i in range(11))):
            with self.subTest(cmd=cmd):
                self.assertDenied(cmd, "bash-pnpm")

    def test_e2e_live_runs_only_in_verify_mode(self):
        self.assertAllowed("pnpm e2e:live", mode="verify")
        for mode in ("", "doer", "VERIFY", "verify "):
            with self.subTest(mode=mode):
                reason = self.assertDenied("pnpm e2e:live", "bash-pnpm", mode=mode)
                self.assertIn("verify", reason)
        self.assertDenied("E2E_BASE_URL=https://x pnpm e2e:live", mode="verify")
        self.assertDenied("pnpm e2e:live --grep x", "bash-pnpm", mode="verify")

    def test_dependency_tool_and_deploy_commands_are_denied(self):
        for cmd in ("pnpm add left-pad", "pnpm add -D x", "pnpm remove x", "pnpm rm x", "pnpm update", "pnpm up",
                    "pnpm upgrade", "pnpm dlx create-x", "pnpm exec vitest", "pnpm exec wrangler deploy", "pnpm x y",
                    "pnpm cf:deploy", "pnpm cf:deploy:api", "pnpm cf:dry", "pnpm run cf:deploy", "pnpm install",
                    "pnpm install --no-frozen-lockfile", "pnpm i", "pnpm --filter @unplugpdf/web build",
                    "pnpm -r test", "pnpm lint --fix", "pnpm test -- --watch", "pnpm publish", "pnpm patch x",
                    "pnpm", "pnpm dev", "pnpm fixtures", "pnpm eval:ai", "pnpm preview"):
            with self.subTest(cmd=cmd):
                self.assertDenied(cmd, "bash-pnpm")
        for cmd in ("npx playwright test", "node scripts/licences.mjs", "wrangler deploy", "corepack enable",
                    "npm install", "yarn add x", "bun x", "pnpx x", "tsx x.ts", "./node_modules/.bin/vitest"):
            with self.subTest(cmd=cmd):
                reason = self.assertDenied(cmd, "bash-command")
                self.assertIn("pnpm commands", reason)

    def test_pnpm_runs_from_the_root_only(self):
        os.makedirs(os.path.join(self.root, "apps", "web"))
        self.assertDenied("pnpm lint", "bash-pnpm", cwd=os.path.join(self.root, "apps", "web"))

    def test_shell_tricks_stay_denied(self):
        for cmd in ("pnpm lint; rm -rf x", "pnpm lint && pnpm add x", "pnpm lint | cat", "pnpm $X", "pnpm `x`",
                    "pnpm lint > out.txt", "pnpm 'add' x"):
            with self.subTest(cmd=cmd):
                self.assertDenied(cmd)

    def test_eng_branches(self):
        self.assertAllowed("git push origin HEAD:eng/make/2026-11-03/E-2026w45-01")
        self.assertAllowed("git checkout -b eng/fix/2026-11-04/pr-41 origin/main")
        self.assertAllowed("git switch -c eng/plan/2026-11-02")
        self.assertAllowed("git branch eng/t0/2026-11-05")
        self.assertAllowed("git fetch origin eng/make/2026-11-03/lock:refs/remotes/origin/eng/make/2026-11-03/lock")
        for cmd in ("git push origin HEAD:claude/make/2026-11-03/x", "git checkout -b claude/x",
                    "git push origin HEAD:main", "git push origin HEAD:engx/y", "git switch claude/x",
                    "git push origin HEAD:refs/heads/claude/x", "git branch claude/x"):
            with self.subTest(cmd=cmd):
                self.assertDenied(cmd)
        self.assertEqual(bash_policy.worktree_sources("git switch eng/make/2026-11-03/E-2026w45-01", self.pk),
                         [("branch", "eng/make/2026-11-03/E-2026w45-01")])
        self.assertEqual(bash_policy.worktree_sources("git switch eng/make/2026-11-03/E-2026w45-01"), [])
        self.assertEqual(bash_policy.push_sources("git push origin HEAD:eng/x/y", self.pk), ["HEAD"])
        self.assertTrue(bash_policy.is_agent_branch("eng/make/2026-11-03/lock", "eng/"))
        self.assertFalse(bash_policy.is_agent_branch("eng", "eng/"))

    def test_core_scripts(self):
        self.assertAllowed("eng/core/card.sh validate --changed")
        self.assertAllowed("./eng/core/lock.sh make 2026-11-03")
        self.assertAllowed("bash eng/core/open_pr.sh --branch eng/x/y --title t --body-file eng/cards/E-2026w45-01.md")
        for cmd, why in (("scripts/card.sh new x", "scripts/card.sh is not allowed"),
                         ("eng/core/gen_agents.sh", "not on the session script list"),
                         ("eng/core/day0.sh", "not on the session script list"),
                         ("bash scripts/card.sh", "bash may only run eng/core/<name>.sh")):
            with self.subTest(cmd=cmd):
                reason = self.assertDenied(cmd)
                self.assertIn(why, reason)

    def test_gh_api_files_follow_the_pack_paths(self):
        support.write(self.root, "eng/cards/E-2026w45-01.md", "x")
        support.write(self.root, "drafts/a.md", "x")
        ok = "gh api repos/airalong/unplugpdf/issues/3/comments -F body=@eng/cards/E-2026w45-01.md"
        self.assertAllowed(ok)
        self.assertDenied("gh api repos/airalong/unplugpdf/issues/3/comments -F body=@drafts/a.md", "bash-gh")


class MarketingBashUnchangedTest(unittest.TestCase):
    """pnpm and eng/ do not exist for the marketing pack; its messages stay as they were."""

    def test_pnpm_is_not_a_marketing_command(self):
        ok, rule, reason = bash_policy.check("pnpm lint", "acme/mkt", support.ROOT, cwd=support.ROOT)
        self.assertEqual((ok, rule), (False, "bash-command"))
        self.assertEqual(reason, "only git, gh api and scripts/<name>.sh may run in this session; pnpm is not allowed")

    def test_eng_branches_are_not_marketing_branches(self):
        for cmd in ("git push origin HEAD:eng/make/x", "git checkout -b eng/x"):
            ok, _rule, reason = bash_policy.check(cmd, "acme/mkt", support.ROOT, cwd=support.ROOT)
            self.assertFalse(ok, cmd)
            self.assertIn("claude/", reason)

    def test_the_default_pack_is_the_marketing_pack(self):
        for cmd in ("scripts/card.sh validate --changed", "git push origin HEAD:claude/make/2026-10-20/B-2026w43-01"):
            self.assertEqual(bash_policy.check(cmd, "acme/mkt", support.ROOT, cwd=support.ROOT),
                             bash_policy.check(cmd, "acme/mkt", support.ROOT, cwd=support.ROOT, pack=pack.defaults()))


if __name__ == "__main__":
    unittest.main()
