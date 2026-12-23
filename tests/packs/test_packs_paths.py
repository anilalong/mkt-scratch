"""Path classes (docs/CONTRACTS.md sections 3 and 26.4): the marketing classes stay as they were;
the eng pack's path classes file gives owner, gated, dept and code."""

import os
import unittest

from tests.packs import support

from lib import pack, paths  # noqa: E402


class MarketingClassesTest(unittest.TestCase):
    """The builtin classes: unchanged, and the new classes never appear."""

    CASES = {
        "always": ["drafts/a.md", "briefs/B-2026w43-01.md", "cards/B-2026w43-01.md", "actions/B-2026w43-01.json",
                   "inputs/untrusted/2026-10-20/a.txt", "ledger/audit/2026-10-20/s.tsv", "memory/proposals/x.md"],
        "plan": ["plan/foundation.md", "memory/enable-list.yaml"],
        "intake": ["memory/00-intake.md"],
        "memory": ["memory/01-product-facts.md", "memory/17-tracking-plan-registry.md"],
        "owner": ["scripts/card.sh", ".claude/settings.json", "pack.json", "packs/eng/pack.json", "memory/05-x.md",
                  "apps/web/src/pages/index.astro", "eng/cards/E-2026w45-01.md", "docs/CONTRACTS.md"],
    }

    def test_classes(self):
        mk = pack.defaults()
        for want, items in self.CASES.items():
            for p in items:
                with self.subTest(path=p):
                    self.assertEqual(paths.classify(p), want)
                    self.assertEqual(paths.classify(p, mk), want)

    def test_writable(self):
        self.assertTrue(paths.is_doer_writable("drafts/a.md"))
        self.assertFalse(paths.is_doer_writable("ledger/audit/x.tsv"))
        self.assertFalse(paths.is_doer_writable("cards/B-2026w43-01.failed"))
        self.assertFalse(paths.is_doer_writable("pack.json"))
        self.assertFalse(paths.is_doer_writable("apps/web/src/pages/index.astro"))


class EngClassesTest(unittest.TestCase):
    def setUp(self):
        self.pk = support.eng_pack()

    CASES = {
        "owner": [
            ".claude/settings.json", ".claude/hooks/hooks.py", ".github/workflows/ci.yml", "CLAUDE.md", "docs/decisions.md",
            "scripts/build-headers.mjs", "scripts/privacy-guard.mjs", "eng/pack.json", "eng/core/lib/paths.py",
            "eng/policy/paths.json", "eng/design/spec.json", "eng/RULES.md", "package.json", "apps/web/package.json",
            "pnpm-lock.yaml", "tsconfig.base.json", "apps/web/tsconfig.json", "e2e/support.ts",
            "e2e/privacy-harness.spec.ts", "e2e/ai-network.spec.ts", "e2e/pay-page.spec.ts", "e2e/licence-helpers.ts",
            "apps/web/pay/index.html", "apps/web/src/lib/pay.ts", "apps/web/src/lib/checkout.ts",
            "apps/web/src/lib/licence-keys.ts", "apps/web/api/index.ts", "apps/web/api/migrations/0001.sql",
            "apps/web/src/lib/pricing.ts", "apps/web/src/lib/pricing.local.test.ts", "packages/licence/src/x.ts",
            "apps/web/src/pages/[lang]/privacy.astro", "apps/web/src/pages/[lang]/terms.astro",
            "apps/web/src/pages/[lang]/pro.astro", "packages/i18n/locales.ts", "apps/web/src/lib/csp.ts",
            "apps/web/public/_headers", "apps/web/wrangler.jsonc", "apps/web/api/wrangler.jsonc",
            "packages/engine/src/x.ts", "packages/tool-specs/src/ids.ts", "fixtures/a.pdf", "apps/web/src/workers/x.ts",
            ".gitignore", "eng/agents-dormant/qa_engineer.md",
        ],
        "gated": ["apps/web/src/lib/events.ts", "apps/web/src/layouts/BaseLayout.astro", "apps/web/src/sw/sw.js",
                  "packages/tool-specs/src/slugs.ts", "apps/web/astro.config.ts", ".lighthouserc.json", ".size-limit.mjs",
                  # The routes rule (review 2, R2-M3): a parameter of these could stand for an owner page's fixed name.
                  "apps/web/src/pages/[lang]/index.astro", "apps/web/src/pages/[lang]/[tool].astro"],
        "dept": ["eng/cards/E-2026w45-01.md", "eng/plan/2026-w45.md", "eng/briefs/E-2026w45-01.md",
                 "eng/memory/01-codebase-map.md", "eng/ledger/audit/2026-11-03/s.tsv"],
        "code": ["apps/web/src/pages/[lang]/about.astro", "apps/web/src/pages/[lang]/compare/[competitor].astro",
                 "apps/web/src/components/Hero.astro", "apps/web/src/lib/faq.ts", "apps/web/src/lib/faq.test.ts",
                 "packages/i18n/en.json", "packages/i18n/ar.json", "e2e/home.spec.ts", "e2e/tools/compress.spec.ts",
                 "apps/web/og-images.json", "packages/ui/src/Button.tsx"],
    }

    def test_classes(self):
        for want, items in self.CASES.items():
            for p in items:
                with self.subTest(path=p):
                    self.assertEqual(paths.classify(p, self.pk), want)

    def test_owner_patterns_match_without_case(self):
        """An owner or gated pattern restricts in any case; a code pattern permits only in its own case."""
        for p in ("apps/web/src/lib/PAY.ts", ".Claude/settings.json", "APPS/WEB/API/index.ts", "Apps/Web/Src/Lib/Events.ts"):
            with self.subTest(path=p):
                self.assertIn(paths.classify(p, self.pk), ("owner", "gated"))
        self.assertEqual(paths.classify("Apps/web/src/pages/x.astro", self.pk), "owner")

    def test_writable(self):
        pk = self.pk
        for p in ("apps/web/src/pages/x.astro", "apps/web/src/lib/events.ts", "eng/cards/E-2026w45-01.md",
                  "eng/plan/2026-w45.md", "e2e/home.spec.ts"):
            self.assertTrue(paths.is_doer_writable(p, pack=pk), p)
        for p in ("apps/web/api/index.ts", "eng/ledger/audit/2026-11-03/s.tsv", "eng/cards/E-2026w45-01.failed",
                  "eng/pack.json", ".claude/settings.json", "../x", "/etc/passwd", "scripts/x.mjs"):
            self.assertFalse(paths.is_doer_writable(p, pack=pk), p)
        self.assertTrue(paths.is_script_only("eng/ledger/audit/x.tsv", pk))

    def test_branch_rows(self):
        policy = self.pk.path_policy()
        self.assertFalse(policy.branch_ok("eng/plan/2026-w45.md", "eng/make/2026-11-03/E-2026w45-01"))
        self.assertTrue(policy.branch_ok("eng/plan/2026-w45.md", "eng/plan/2026-11-02"))
        self.assertFalse(policy.branch_ok("eng/briefs/E-2026w45-01.md", "eng/fix/2026-11-04/pr-41"))
        self.assertTrue(policy.branch_ok("eng/cards/E-2026w45-01.md", "eng/make/2026-11-03/E-2026w45-01"))

    def test_hook_paths(self):
        """The eng copy of what must equal main (review of template PR #1, M2): its core library, path classes and
        spec. Every one is owner class."""
        hp = paths.hook_paths(self.pk)
        self.assertEqual(hp, (".claude/settings.json", ".claude/settings.local.json", ".claude/hooks/", "pack.json",
                              "eng/pack.json", "eng/core/lib/", "eng/policy/paths.json", "eng/design/spec.json"))
        for p in hp:
            self.assertEqual(paths.classify(p.rstrip("/") + ("/x.py" if p.endswith("/") else ""), self.pk), "owner", p)
        self.assertTrue(paths.is_hook_path("eng/core/lib/killswitch.py", self.pk))
        self.assertFalse(paths.is_hook_path("eng/core/card.py", self.pk))
        self.assertFalse(paths.is_hook_path("scripts/lib/x.py", self.pk))

    def test_agent_renames(self):
        rx = paths.agent_rename_re(self.pk)
        self.assertEqual(rx.match("eng/agents-dormant/qa_engineer.md").group(2), "qa_engineer")
        self.assertTrue(rx.match(".claude/agents/qa_engineer.md"))
        self.assertFalse(rx.match("agents-dormant/qa_engineer.md"))

    def test_marketing_classes_never_appear(self):
        for items in self.CASES.values():
            for p in items:
                self.assertIn(paths.classify(p, self.pk), pack.CLASSES)


class PathPolicyTest(unittest.TestCase):
    def policy(self, **classes):
        return pack.PathPolicy({"schema": 1, "classes": classes})

    def test_unmatched_is_owner(self):
        self.assertEqual(self.policy(code=["src/**"]).classify("lib/x.ts"), "owner")

    def test_the_most_restrictive_class_wins(self):
        p = self.policy(code=["src/**"], gated=["src/lib/events.ts"], owner=["src/lib/pay.ts"], dept=["src/notes/**"])
        self.assertEqual(p.classify("src/lib/events.ts"), "gated")
        self.assertEqual(p.classify("src/lib/pay.ts"), "owner")
        self.assertEqual(p.classify("src/notes/a.md"), "dept")
        self.assertEqual(p.classify("src/lib/x.ts"), "code")

    def test_glob_syntax(self):
        self.assertTrue(pack.glob_match("**/package.json", "package.json"))
        self.assertTrue(pack.glob_match("**/package.json", "apps/web/package.json"))
        self.assertTrue(pack.glob_match("a/*.ts", "a/x.ts"))
        self.assertFalse(pack.glob_match("a/*.ts", "a/b/x.ts"))
        self.assertTrue(pack.glob_match("a/**", "a/b/c.ts"))
        self.assertFalse(pack.glob_match("a/**", "ab/c.ts"))
        self.assertTrue(pack.glob_match("pages/[lang]/x.astro", "pages/[lang]/x.astro"))
        self.assertFalse(pack.glob_match("pages/[lang]/x.astro", "pages/l/x.astro"))
        self.assertFalse(pack.glob_match("a.ts", "a_ts"))
        self.assertFalse(pack.glob_match("Code/x", "code/x", ignore_case=False))

    def test_bad_files_are_refused(self):
        bad = [
            {"schema": 2, "classes": {"code": []}},
            {"schema": 1, "classes": {"public": ["x"]}},
            {"schema": 1, "classes": {"code": ["a/**b"]}},
            {"schema": 1, "classes": {"code": ["../x"]}},
            {"schema": 1, "classes": {"code": ["/abs"]}},
            {"schema": 1, "classes": {"code": ["a//b"]}},
            {"schema": 1, "classes": {"code": ["a\\b"]}},
            {"schema": 1, "classes": {"code": ["x", "x"]}},
            {"schema": 1, "classes": {"code": []}, "extra": 1},
            {"schema": 1, "classes": {"code": []}, "branch_only": [{"paths": ["x"]}]},
            {"schema": 1, "classes": {"code": []}, "branch_only": [{"paths": ["x"], "branches": ["main"]}]},
            {"schema": 1, "classes": {}},
        ]
        for data in bad:
            with self.subTest(data=data):
                with self.assertRaises(pack.PackError):
                    pack.PathPolicy(data)

    def test_a_missing_classes_file_fails_closed(self):
        data = support.eng_pack().to_json()
        pk = pack.parse(data, base=os.path.join(support.ROOT, "nowhere"), source="pack.json")
        with self.assertRaises(pack.PackError):
            paths.classify("apps/web/src/pages/x.astro", pk)
        with self.assertRaises(pack.PackError):
            paths.is_doer_writable("apps/web/src/pages/x.astro", pack=pk)


if __name__ == "__main__":
    unittest.main()
