"""scripts/privacy-guard.mjs dist (build plan 6.6, step C3): the CSP meta tag on every page of the site, and the hosts
that the built first-party files name. Hosts in third-party bundles are reported without a verdict."""

import os
import unittest

from tests.packs_eng import fixture as fx

SITE_CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; connect-src 'self' blob: https://models.unplugpdf.com; "
            "form-action 'self'")


class DistCase(fx.RepoCase, fx.NodeCase):
    def setUp(self):
        fx.RepoCase.setUp(self)
        self.built = os.path.join(self.tmp, "built")
        self.put("apps/web/dist/en/index.html", fx.page_html(SITE_CSP, body='<a href="https://unplugpdf.com/en/">Home</a>'
                                                            '<script type="application/ld+json">{"@context": '
                                                            '"https://schema.org"}</script>'))
        self.put("apps/web/dist/en/privacy/index.html", fx.page_html(SITE_CSP, body='<a href="https://wethank.app/">Co</a>'))
        self.put("apps/web/dist/_astro/ai.worker-abc.js", "const u='https://huggingface.co/x';")
        self.put("apps/web/dist/THIRD_PARTY_LICENSES.md", "See https://www.apache.org/licenses/\n")
        self.put("apps/web/dist/sitemap-0.xml", '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                                                "<url><loc>https://unplugpdf.com/en/</loc></url></urlset>\n")
        self.put("apps/web/pay/dist/index.html", fx.page_html(None, body='<script src="https://cdn.paddle.com/paddle/v2/paddle.js">'
                                                                       '</script>'))
        self.put("apps/web/pay/dist/assets/pay.js", "const p='https://buy.paddle.com';")

    def put(self, rel, text):
        path = os.path.join(self.built, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def dist(self):
        return self.repo.guard("dist", "--root", self.built)


class DistTest(DistCase):
    def test_a_good_build_passes(self):
        code, out = self.dist()
        self.assertEqual(code, 0, out)
        self.assertIn("2 pages with the CSP meta tag", out)
        self.assertIn("known (bundle_hosts): huggingface.co", out)
        self.assertNotIn("apache.org", out, "licence files are not read")

    def test_a_page_without_the_meta_tag_fails(self):
        self.put("apps/web/dist/en/new/index.html", fx.page_html(None))
        code, out = self.dist()
        self.assertEqual(code, 1, out)
        self.assertRule(out, "csp-missing", "apps/web/dist/en/new/index.html")

    def test_a_script_before_the_policy_fails(self):
        self.put("apps/web/dist/en/early/index.html", fx.page_html(SITE_CSP, before='<script src="/_astro/a.js"></script>'))
        code, out = self.dist()
        self.assertEqual(code, 1, out)
        self.assertRule(out, "csp-order", "apps/web/dist/en/early/index.html")

    def test_an_outside_connect_source_fails(self):
        self.put("apps/web/dist/en/wide/index.html", fx.page_html("default-src 'self'; connect-src 'self' https://collector.example"))
        code, out = self.dist()
        self.assertEqual(code, 1, out)
        self.assertRule(out, "csp-connect", "apps/web/dist/en/wide/index.html")
        self.assertIn("https://collector.example", out)

    def test_a_policy_without_connect_src_falls_back_to_default_src(self):
        self.put("apps/web/dist/en/a/index.html", fx.page_html("default-src 'self'"))
        self.put("apps/web/dist/en/b/index.html", fx.page_html("default-src *"))
        self.put("apps/web/dist/en/c/index.html", fx.page_html("img-src 'self'"))
        code, out = self.dist()
        self.assertEqual(code, 1, out)
        self.assertNotIn("apps/web/dist/en/a/index.html", out)
        self.assertRule(out, "csp-connect", "apps/web/dist/en/b/index.html")
        self.assertRule(out, "csp-connect", "apps/web/dist/en/c/index.html")

    def test_entities_in_the_policy_are_read(self):
        self.put("apps/web/dist/en/e/index.html",
                 '<html><head><meta http-equiv="Content-Security-Policy" content="default-src &#39;self&#39;; '
                 'connect-src &#39;self&#39; blob:"></head></html>')
        code, out = self.dist()
        self.assertEqual(code, 0, out)

    def test_the_load_directives_of_the_policy_may_not_weaken(self):
        """Review finding: the CSP is the run-time backstop for what the source scan cannot see (a computed tag
        address, a CSS url(//host)), but dist mode checked connect-src only."""
        cases = {
            "script": "default-src 'self'; script-src 'self' https://cdn.example; connect-src 'self'",
            "img": "default-src 'self'; img-src 'self' data: https:; connect-src 'self'",
            "style": "default-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.example; connect-src 'self'",
            "frame": "default-src 'self'; frame-src https://frames.example; connect-src 'self'",
            "form": "default-src 'self'; form-action https://forms.example; connect-src 'self'",
            "eval": "default-src 'self'; script-src 'self' 'unsafe-eval'; connect-src 'self'",
            "default": "default-src *; connect-src 'self'",
            "no default": "script-src 'self'; connect-src 'self'",
        }
        for i, (name, csp) in enumerate(cases.items()):
            self.put("apps/web/dist/en/w%d/index.html" % i, fx.page_html(csp))
        code, out = self.dist()
        self.assertEqual(code, 1, out)
        for i, name in enumerate(cases):
            with self.subTest(case=name):
                self.assertRule(out, "csp-source", "apps/web/dist/en/w%d/index.html" % i)
        self.assertIn("the policy has no default-src", out)

    def test_the_sites_own_policy_passes(self):
        csp = ("default-src 'self'; script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; "
               "img-src 'self' data: blob:; font-src 'self'; connect-src 'self' blob:; worker-src 'self' blob:; "
               "manifest-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'")
        self.put("apps/web/dist/en/own/index.html", fx.page_html(csp))
        code, out = self.dist()
        self.assertEqual(code, 0, out)

    def test_a_first_party_host_outside_the_allowlist_fails(self):
        self.put("apps/web/dist/en/x/index.html", fx.page_html(SITE_CSP, body='<img src="https://tracker.example/p.gif">'))
        code, out = self.dist()
        self.assertEqual(code, 1, out)
        self.assertRule(out, "dist-host", "apps/web/dist/en/x/index.html")
        self.assertIn("tracker.example", out)

    def test_a_host_allowed_only_on_the_pay_page_fails_on_the_site(self):
        self.put("apps/web/dist/en/y/index.html", fx.page_html(SITE_CSP, body='<a href="https://buy.paddle.com/">x</a>'))
        code, out = self.dist()
        self.assertEqual(code, 1, out)
        self.assertRule(out, "dist-host", "apps/web/dist/en/y/index.html")

    def test_a_new_host_in_a_bundle_is_reported_without_a_verdict(self):
        self.put("apps/web/dist/_astro/vendor-1.js", "fetch('https://telemetry.example/v1')")
        code, out = self.dist()
        self.assertEqual(code, 0, out)
        self.assertIn("new: telemetry.example in apps/web/dist/_astro/vendor-1.js", out)

    def test_a_missing_build_cannot_be_checked(self):
        os.rename(os.path.join(self.built, "apps", "web", "pay"), os.path.join(self.built, "pay-elsewhere"))
        code, out = self.dist()
        self.assertEqual(code, 2, out)
        self.assertIn("apps/web/pay/dist does not exist", out)


if __name__ == "__main__":
    unittest.main()
