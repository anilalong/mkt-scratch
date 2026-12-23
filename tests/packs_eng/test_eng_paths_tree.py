"""The eng path classes (packs/eng/policy/paths.json) on the real tree of airalong/unplugpdf at
origin/main bc1c94f (fixtures/unplugpdf-tree.txt): owner-only and gated paths of build plan 6.1
and 6.6 and engineering draft 1.2 and 6.3, decisions Y21 and Y22, and the push ruleset limits."""

import collections
import json
import unittest

from tests.packs import support as ps
from tests.packs_eng import support

from lib import pack, paths  # noqa: E402

OWNER = [
    # Deploy and Worker configs, payments, licences, the analytics Worker.
    "apps/web/wrangler.jsonc", "apps/web/api/wrangler.jsonc", "apps/web/pay/wrangler.jsonc",
    "apps/web/www-redirect/wrangler.jsonc", "apps/web/www-redirect/index.ts", "apps/web/api/index.ts",
    "apps/web/api/licence.ts", "apps/web/api/db.ts", "apps/web/api/paddle.ts", "apps/web/api/migrations/0001_licences.sql",
    "apps/web/pay/page.ts", "apps/web/src/lib/pay.ts", "apps/web/src/lib/pay.test.ts", "apps/web/src/lib/checkout.ts",
    "apps/web/src/lib/checkout.test.ts", "apps/web/src/lib/licence.ts", "apps/web/src/lib/licence-boot.ts",
    "apps/web/src/lib/licence-keys.ts", "apps/web/src/lib/pro-return.ts", "packages/licence/src/token.ts",
    # Prices and plans, legal and privacy text, switches.
    "apps/web/src/lib/pricing.ts", "apps/web/src/lib/pricing.local.test.ts", "apps/web/src/lib/entitlements.ts",
    "packages/tool-specs/src/specs.ts", "packages/tool-specs/src/ids.ts", "packages/i18n/policy.ts",
    "apps/web/src/pages/pro.astro", "apps/web/src/pages/[lang]/pro.astro", "apps/web/src/pages/[lang]/privacy.astro",
    "apps/web/src/pages/[lang]/terms.astro", "apps/web/src/pages/[lang]/refunds.astro",
    "apps/web/src/pages/[lang]/how-it-works.astro", "apps/web/src/components/LegalPage.astro",
    "apps/web/src/lib/company.ts", "packages/i18n/locales.ts", "apps/web/src/lib/site-env.ts",
    "apps/web/src/pages/robots.txt.ts",
    # Security and the host setup.
    "apps/web/src/lib/csp.ts", "apps/web/src/lib/csp.test.ts", "apps/web/public/_headers", "apps/web/public/_redirects",
    "apps/web/src/domain-lock/targets.ts", "apps/web/src/ai/models.ts", "apps/web/src/ai/ai.worker.ts",
    "apps/web/src/workers/engine.worker.ts", "apps/web/src/lib/build-info.ts", "apps/web/src/env.d.ts",
    # Rules, CI and the privacy tests.
    "CLAUDE.md", ".github/workflows/ci.yml", ".claude/launch.json", "eslint.config.js", "playwright.config.ts",
    "vitest.config.ts", "tsconfig.base.json", "apps/web/tsconfig.json", "e2e/support.ts", "e2e/network.spec.ts",
    "e2e/privacy-harness.spec.ts", "e2e/privacy-page.spec.ts", "e2e/ai-network.spec.ts", "e2e/ai-privacy.spec.ts",
    "e2e/worker-policy.spec.ts", "e2e/pay-page.spec.ts", "e2e/licence-helpers.ts", "e2e/licence-test-key.json",
    "e2e/pro.spec.ts", "e2e/pro-page.spec.ts", "e2e/legal-pages.spec.ts", "e2e/trust-pages.spec.ts",
    "e2e/domain.spec.ts", "e2e/domain-lock.spec.ts", "e2e/build-artifacts.spec.ts",
    "scripts/build-headers.mjs", "scripts/check-deploy.mjs", "scripts/licence-key.mjs", "scripts/upload-models.ts",
    "scripts/build-pay.mjs", "scripts/check-deploy-pay.mjs", "docs/decisions.md", "docs/HANDOVER.md",
    # Dependencies, new tools, the engine.
    "package.json", "apps/web/package.json", "packages/ui/package.json", "pnpm-lock.yaml", "pnpm-workspace.yaml",
    ".npmrc", ".nvmrc", ".gitignore", "packages/engine/package.json",
    "packages/detection/package.json", "packages/fonts/files/NotoSans-Regular.ttf", "packages/i18n/glossary.json",
    "packages/i18n/t.ts", "packages/i18n/test/locales.test.ts", "fixtures/pdfs/acroform.pdf",
    # The integration of steps C2 and C4 took the more restrictive class of the two for these.
    "apps/web/src/lib/limits.ts", "packages/tool-specs/test/slugs.test.ts",
    "packages/tool-specs/test/specs.test.ts", "apps/web/src/islands/ProPanel.tsx",
]

GATED = [
    "apps/web/src/lib/events.ts", "apps/web/src/lib/events.test.ts", "apps/web/src/layouts/BaseLayout.astro",
    "apps/web/src/sw/sw.js", "apps/web/src/sw/sw.test.ts", "packages/tool-specs/src/slugs.ts",
    "apps/web/src/lib/analytics.ts", "e2e/analytics.spec.ts", "apps/web/astro.config.ts", ".lighthouserc.json",
    ".size-limit.mjs",
    # The code modules that owner pages import (review finding: the JSON-LD, dates and links of an owner page).
    "apps/web/src/lib/structured-data.ts", "apps/web/src/lib/urls.ts", "apps/web/src/lib/content-dates.ts",
    # The routes rule (review 2, finding R2-M3): [tool] could stand for privacy, and [lang] for pro.
    "apps/web/src/pages/[lang]/[tool].astro", "apps/web/src/pages/[lang]/index.astro",
]

CODE = [
    "apps/web/src/pages/index.astro", "apps/web/src/pages/[lang]/manifest.webmanifest.ts",
    "apps/web/src/pages/[lang]/about.astro", "apps/web/src/pages/[lang]/open.astro", "apps/web/src/pages/llms.txt.ts",
    "apps/web/src/components/StepFlow.tsx", "apps/web/src/components/UpgradeOffer.tsx",
    "apps/web/src/islands/tools/MergeTool.tsx", "apps/web/src/lib/page-view.ts",
    "apps/web/src/lib/useJob.ts", "apps/web/src/lib/faq.ts", "apps/web/src/lib/structured-data.test.ts",
    "apps/web/src/styles/global.css", "apps/web/public/favicon.svg",
    "apps/web/public/icons/icon-192.png", "apps/web/content-dates.json", "apps/web/og-images.json",
    "packages/ui/src/Button.tsx", "packages/i18n/ar.json", "packages/i18n/en.json", "packages/i18n/de.json",
    "packages/i18n/es.json", "packages/i18n/fr.json", "packages/i18n/id.json", "packages/i18n/ja.json",
    "packages/i18n/pt-br.json", "e2e/seo.spec.ts", "e2e/home.spec.ts",
    "e2e/tools/merge.spec.ts",
]

# Paths that do not exist yet: their class is a decision too.
FUTURE = {
    "apps/web/src/lib/event-parser.ts": "owner",        # decision Y21: the owner's split of events.ts
    "apps/web/src/lib/event-parser.test.ts": "owner",
    "e2e/live/home.spec.ts": "owner",                    # the owner's live specs (pnpm e2e:live)
    "apps/web/src/lib/new-helper.ts": "code",
    "apps/web/src/pages/[lang]/new-landing.astro": "code",
    # Another file that makes an owner page's address (review 2, finding R2-M3; more in tests/fixtures/eng_path_classes.json).
    "apps/web/src/pages/en/privacy.astro": "owner", "apps/web/src/pages/[lang]/terms/index.astro": "owner",
    "apps/web/src/pages/[lang]/privacy.ts": "owner", "apps/web/src/pages/[...slug].astro": "gated",
    "apps/web/src/pages/blog/privacy-tips.astro": "code", "apps/web/src/middleware.ts": "owner",
    "e2e/new-tool.spec.ts": "code",
    # Code modules whose values decide where a build step after astro build writes (verification of R2-M3; they are
    # in the tree after bc1c94f): gated. A module that a build step imports for other values stays code.
    "apps/web/src/lib/fact-sheet.ts": "gated", "apps/web/src/lib/it-guide.ts": "gated",
    "apps/web/src/lib/engine-files.ts": "code",
    "apps/web/src/lib/page-path.ts": "gated",            # urls.ts builds every link of an owner page on it
    "apps/web/src/new-folder/x.ts": "owner",             # unmatched: owner
    "packages/new-package/src/x.ts": "owner",
    "packages/i18n/xx.json": "owner",                    # a new language is the owner's
    ".mcp.json": "owner", "apps/web/.claude/settings.json": "owner", "apps/web/CLAUDE.md": "owner",
    "apps/web/.pnpmfile.cjs": "owner", "apps/web/public/_routes.json": "owner", "apps/web/public/x.js": "owner",
    "scripts/privacy-guard.mjs": "owner", "scripts/deploy-from-ci.sh": "owner",
    "eng/memory/enable-list.yaml": "owner", "eng/memory/01-codebase-map.md": "dept", "eng/cards/E-2026w45-01.md": "dept",
    "eng/CLAUDE.md": "owner", "eng/RULES.md": "owner", "eng/runbooks/deploy.md": "owner", "eng/policy/scopes.yaml": "owner",
    ".claude/agents/eng_lead.md": "owner", ".claude/skills/eng/SKILL.md": "owner",
    # A bare .claude entry (a file, a link or a submodule) in a code or dept folder (review of the R2-M2 fix).
    ".claude": "owner", "apps/web/src/lib/.claude": "owner", "e2e/.Claude": "owner", "eng/cards/.claude": "owner",
    "apps/web/src/lib/.claudex": "code", "apps/web/src/lib/x.claude": "code",
}

# The real tree's classes (bc1c94f): a change in these numbers is a change in the path classes.
COUNTS = {"owner": 671, "code": 564, "gated": 16}

# The relative imports of the owner pages at bc1c94f (how-it-works, privacy, terms, refunds, the two Pro pages and
# LegalPage.astro). None of them may be code: an agent could change what an owner page shows without an owner path.
OWNER_PAGE_IMPORTS = [
    "apps/web/src/layouts/BaseLayout.astro", "apps/web/src/lib/content-dates.ts", "apps/web/src/lib/structured-data.ts",
    "apps/web/src/lib/urls.ts", "apps/web/src/components/LegalPage.astro", "apps/web/src/lib/company.ts",
    "apps/web/src/ai/assists.ts", "apps/web/src/ai/device.ts", "apps/web/src/islands/ProPanel.tsx",
    "apps/web/src/lib/checkout.ts", "apps/web/src/lib/pay.ts", "apps/web/src/lib/pricing.ts",
    "apps/web/src/lib/build-info.ts", "apps/web/src/lib/csp.ts", "apps/web/src/lib/pro-return.ts",
]


class RealTreeTest(unittest.TestCase):
    def setUp(self):
        self.pk = ps.eng_pack()
        self.policy = self.pk.path_policy()
        self.tree = support.real_tree()

    def test_what_an_owner_page_imports_is_never_code(self):
        for p in OWNER_PAGE_IMPORTS:
            with self.subTest(path=p):
                self.assertIn(p, self.tree)
                self.assertIn(self.policy.classify(p), ("owner", "gated"))

    def test_the_fixture_is_the_real_tree(self):
        self.assertEqual(len(self.tree), 1251)
        for p in OWNER + GATED + CODE:
            self.assertIn(p, self.tree, p)

    def test_named_paths(self):
        for want, items in (("owner", OWNER), ("gated", GATED), ("code", CODE)):
            for p in items:
                with self.subTest(path=p):
                    self.assertEqual(paths.classify(p, self.pk), want)

    def test_future_paths(self):
        for p, want in sorted(FUTURE.items()):
            with self.subTest(path=p):
                self.assertEqual(paths.classify(p, self.pk), want)

    def test_whole_folders(self):
        for p in self.tree:
            cls = self.policy.classify(p)
            if p.startswith(("apps/web/api/", "apps/web/pay/", "packages/licence/", "packages/engine/",
                             "packages/detection/", "packages/fonts/", "docs/", "scripts/", ".github/", ".claude/",
                             "fixtures/", "apps/web/src/workers/", "apps/web/src/ai/", "apps/web/src/domain-lock/")):
                self.assertEqual(cls, "owner", p)
            if p.endswith(("package.json", "wrangler.jsonc")) or p.split("/")[-1].startswith("tsconfig"):
                self.assertEqual(cls, "owner", p)
            if p.startswith("apps/web/public/og/"):
                self.assertEqual(cls, "code", p)

    def test_exactly_the_named_gated_paths(self):
        gated = sorted(p for p in self.tree if self.policy.classify(p) == "gated")
        self.assertEqual(gated, sorted(GATED))

    def test_counts(self):
        counts = collections.Counter(self.policy.classify(p) for p in self.tree)
        self.assertEqual(dict(counts), COUNTS)

    def test_writable_follows_the_class(self):
        for p in self.tree:
            cls = self.policy.classify(p)
            self.assertEqual(paths.is_doer_writable(p, pack=self.pk), cls in ("code", "gated"), p)

    def test_restrictive_patterns_match_without_case(self):
        for p in ("APPS/WEB/API/index.ts", "apps/web/src/lib/Pricing.ts", "E2E/Support.ts", "Packages/I18n/Locales.ts"):
            self.assertEqual(paths.classify(p, self.pk), "owner", p)
        self.assertEqual(paths.classify("Apps/Web/Src/Lib/Events.ts", self.pk), "gated")

    def test_owner_list_fits_the_push_ruleset(self):
        owner = self.policy.patterns["owner"]
        self.assertLessEqual(len(owner), 200)
        self.assertTrue(all(len(p) <= 200 for p in owner))

    def test_notes_name_y21_and_y22(self):
        notes = json.loads(support.read(support.pack_file("policy/paths.json")))["notes"]
        self.assertIn("apps/web/src/lib/event-parser.ts", notes)
        for prefix in ("privacy.", "terms.", "refunds.", "pay.", "pro.", "legal.", "how."):
            self.assertIn(prefix, notes)
        rules = support.read(support.pack_file("RULES.md"))
        self.assertIn("`privacy.`, `terms.`, `refunds.`, `pay.`, `pro.`, `legal.` or `how.`", rules)

    def test_plan_files_only_on_plan_branches(self):
        self.assertTrue(self.policy.branch_ok("eng/plan/2026-w45.md", "eng/plan/2026-11-02/week"))
        self.assertFalse(self.policy.branch_ok("eng/briefs/E-2026w45-01.md", "eng/make/2026-11-03/E-2026w45-01"))
        self.assertTrue(self.policy.branch_ok("eng/memory/02-test-map.md", "eng/make/2026-11-03/E-2026w45-01"))

    def test_the_pack_check_passes(self):
        pk = pack.load_file(support.pack_file("pack.json"))
        self.assertEqual(pk.path_policy().classify("apps/web/api/index.ts"), "owner")


if __name__ == "__main__":
    unittest.main()
