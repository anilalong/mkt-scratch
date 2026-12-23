"""Owner page addresses (review 2, finding R2-M3) and the letter case of the owner and gated patterns (finding R2-L4).

R2-M3: on the code repository a new file such as apps/web/src/pages/en/privacy.astro or
apps/web/src/pages/[lang]/terms/index.astro took the address of an owner page in a real Astro 7.3.5 build, and the
path classes called it code. The "routes" key of packs/eng/policy/paths.json now names the owner page addresses, and
lib/pack.py PathPolicy.route_match makes such a file owner (it keeps every fixed name of the address) or gated (only a
parameter of its own stands for one). The probe builds are in the review's notes and in this track's probe folder.

tests/fixtures/eng_path_classes.json is the shared list of paths and classes; Owner Desk compares classifyPath with it.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
import unittest

from tests.hooks import support as hs
from tests.packs import support as ps
from tests.packs_eng import fixture as fx
from tests.packs_eng.test_eng_hooks_real_spec import RealSpecHookCase

from lib import pack  # noqa: E402

FIXTURE = os.path.join(ps.ROOT, "tests", "fixtures", "eng_path_classes.json")
P = "apps/web/src/pages/"


def load_fixture():
    with open(FIXTURE, encoding="ascii") as f:
        return json.load(f)


class SharedFixtureTest(unittest.TestCase):
    def setUp(self):
        self.policy = ps.eng_pack().path_policy()
        self.data = load_fixture()

    def test_every_path_has_the_class_of_the_list(self):
        wrong = ["%s: list %s, template %s" % (ascii(e["path"]), e["class"], self.policy.classify(e["path"]))
                 for e in self.data["paths"] if self.policy.classify(e["path"]) != e["class"]]
        self.assertEqual(wrong, [])

    def test_the_list_covers_each_class_and_each_finding(self):
        classes = set(e["class"] for e in self.data["paths"])
        self.assertEqual(classes, {"owner", "gated", "code"})
        paths = [e["path"] for e in self.data["paths"]]
        for p in (P + "en/privacy.astro", P + "[lang]/terms/index.astro", P + "[lang]/[tool].astro",
                  P + "blog/privacy-tips.astro", "apps/web/src/components/privacy.astro",
                  "apps/web/src/lib/l\u0131mits.ts", "apps/web/src/lib/event\u017f.ts"):
            self.assertIn(p, paths)
        self.assertEqual(len(paths), len(set(paths)))

    def test_every_line_says_why(self):
        for e in self.data["paths"]:
            self.assertEqual(set(e), {"path", "class", "why"})
            self.assertTrue(e["why"].strip(), e["path"])

    def test_the_file_is_ascii_with_escapes(self):
        with open(FIXTURE, "rb") as f:
            raw = f.read()
        self.assertTrue(all(b < 128 for b in raw))
        self.assertIn(b"\\u0131", raw)

    def test_owner_desk_nfkc_lists_each_line_where_the_nfkc_form_is_stricter(self):
        # Owner Desk takes the stricter of the class of a name and the class of its NFKC form (its decision B160), so
        # it is stricter than PathPolicy.classify where NFKC changes the name. The note must not claim that the two
        # agree on every line: the key owner_desk_nfkc lists the lines where they do not, with Owner Desk's class.
        rank = {"owner": 3, "gated": 2, "dept": 1, "code": 1}
        want = []
        for e in self.data["paths"]:
            folded = unicodedata.normalize("NFKC", e["path"])
            other = self.policy.classify(folded)
            if rank[other] > rank[e["class"]]:
                want.append({"path": e["path"], "class": other})
        self.assertEqual(self.data["owner_desk_nfkc"], want)
        self.assertEqual(len(want), 3)
        note = " ".join(self.data["note"])
        self.assertNotIn("must agree on every line", note)
        self.assertIn("owner_desk_nfkc", note)
        self.assertIn("B160", note)

    def test_no_line_is_an_odd_name(self):
        # The odd-name rule is the test of tests/fixtures/path_names.json; here every name is plain, so the class
        # comes from the patterns and the routes alone.
        self.assertEqual([e["path"] for e in self.data["paths"] if pack.bad_path_name(e["path"])], [])


class RouteRuleTest(unittest.TestCase):
    def setUp(self):
        self.policy = ps.eng_pack().path_policy()

    def match(self, path):
        return self.policy.route_match(path)

    def test_the_routes_of_the_policy(self):
        pages, public, owners = self.policy.routes
        self.assertEqual(pages, "apps/web/src/pages")
        self.assertEqual(public, "apps/web/public")
        self.assertEqual([r for r, _p in owners],
                         ["pro", "[lang]/pro", "[lang]/privacy", "[lang]/terms", "[lang]/refunds",
                          "[lang]/how-it-works", "robots.txt"])

    def test_each_owner_page_file_has_its_route(self):
        # The owner page files of the owner list each make one owner address, so a new owner page needs both.
        policy = self.policy
        files = [p for p in policy.patterns["owner"] if p.startswith(P) and "*" not in p]
        self.assertEqual(len(files), 7)
        for f in files:
            with self.subTest(path=f):
                self.assertEqual(self.match(f)[0], "owner")

    def test_the_probe_shapes_take_the_owner_address(self):
        for path, route in ((P + "en/privacy.astro", "[lang]/privacy"), (P + "de/terms.astro", "[lang]/terms"),
                            (P + "[lang]/terms/index.astro", "[lang]/terms"), (P + "[lang]/terms.ts", "[lang]/terms"),
                            (P + "[lang]/privacy.html.ts", "[lang]/privacy"), (P + "pro/index.astro", "pro"),
                            (P + "robots.txt.js", "robots.txt")):
            with self.subTest(path=path):
                self.assertEqual(self.match(path), ("owner", route))

    def test_a_parameter_for_a_fixed_name_is_gated(self):
        for path in (P + "[lang]/[tool].astro", P + "[...slug].astro", P + "en/[...slug].astro", P + "blog/[slug].astro"):
            with self.subTest(path=path):
                self.assertEqual(self.match(path)[0], "gated")

    def test_other_files_have_no_route(self):
        for path in (P + "blog/privacy-tips.astro", P + "[lang]/privacy/[slug].astro", "apps/web/src/components/privacy.astro",
                     "apps/web/src/lib/privacy.ts", P + "en/privacy.json.ts", "apps/web/public/og/en/privacy.png",
                     "apps/web/src/pagesx/en/privacy.astro", "apps/web/src/pages", "eng/cards/E-2026w45-01.md"):
            with self.subTest(path=path):
                self.assertEqual(self.match(path), (None, None))

    def test_the_parts_of_an_address(self):
        rp = pack._route_parts
        name, param, rest = pack._NAME, pack._PARAM, pack._REST
        self.assertEqual(rp("[lang]/privacy.astro", True), ((param, ""), (name, "privacy")))
        self.assertEqual(rp("[lang]/privacy/index.astro", True), ((param, ""), (name, "privacy")))
        self.assertEqual(rp("[lang]/privacy/index.html.ts", True), ((param, ""), (name, "privacy")))
        self.assertEqual(rp("[lang]/Privacy.HTML.ts", True), ((param, ""), (name, "privacy")))
        self.assertEqual(rp("index.astro", True), ())
        self.assertEqual(rp("robots.txt.ts", True), ((name, "robots.txt"),))
        self.assertEqual(rp(".html", True), ((name, ".html"),))
        self.assertEqual(rp("README", True), ((name, "readme"),))
        self.assertEqual(rp("a/[...x]/b.md", True), ((name, "a"), (rest, ""), (name, "b")))
        self.assertEqual(rp("og/privacy.png", False), ((name, "og"), (name, "privacy.png")))
        self.assertEqual(rp("en/privacy/index.html", False), ((name, "en"), (name, "privacy")))
        self.assertEqual(rp("en/privacy/index", False), ((name, "en"), (name, "privacy"), (name, "index")))
        self.assertEqual(rp("x%41/\u0131/\uff50.ts", True), ((param, ""), (name, "i"), (param, "")))

    def test_the_fold_is_that_of_re_I_for_an_ascii_pattern(self):
        # Every code point that re.I matches with an ASCII letter folds to that letter, and no other one does.
        every = "".join(chr(cp) for cp in range(0x110000) if not 0xD800 <= cp <= 0xDFFF)
        matched = {}
        for letter in "abcdefghijklmnopqrstuvwxyz":
            for ch in re.findall(letter, every, re.I):
                matched[ch] = letter
        self.assertEqual(sorted("U+%04X" % ord(c) for c in matched if ord(c) > 127),
                         ["U+0130", "U+0131", "U+017F", "U+212A"])
        letters = set("abcdefghijklmnopqrstuvwxyz")
        wrong = []
        for ch in every:
            folded = pack._route_fold(ch)
            if (folded if folded in letters else None) != matched.get(ch):
                wrong.append("U+%04X" % ord(ch))
        self.assertEqual(wrong, [])

    def test_the_overlap_scores(self):
        ov = pack._route_overlap
        n, d, r = (lambda t: (pack._NAME, t)), (pack._PARAM, ""), (pack._REST, "")
        owner = (d, n("privacy"))
        self.assertEqual(ov((n("en"), n("privacy")), owner), 2)
        self.assertEqual(ov((d, n("privacy")), owner), 2)
        self.assertEqual(ov((d, n("privacy"), r), owner), 2)
        self.assertEqual(ov((r, n("privacy")), owner), 2)          # the rest stands for the language
        self.assertEqual(ov((d, d), owner), 1)
        self.assertEqual(ov((r,), owner), 1)
        self.assertEqual(ov((n("en"), r), owner), 1)
        self.assertEqual(ov((r, r, r), owner), 1)
        self.assertEqual(ov((d, n("privacy"), d), owner), 0)
        self.assertEqual(ov((d, n("terms")), owner), 0)
        self.assertEqual(ov((d,), owner), 0)
        self.assertEqual(ov((), (n("pro"),)), 0)
        self.assertEqual(ov((r,), (n("pro"),)), 1)
        self.assertEqual(ov((d,), (n("pro"),)), 1)
        # Many rest parts stay fast (the scores are kept per position).
        self.assertEqual(ov(tuple([r] * 200) + (n("x"),), tuple([d] * 40) + (n("x"),)), 2)

    def test_more_than_one_owner_address_takes_the_strongest(self):
        # [lang]/[tool] is gated against [lang]/pro; [lang]/privacy.astro is owner against [lang]/privacy only.
        self.assertEqual(self.match(P + "[lang]/[tool].astro"), ("gated", "[lang]/pro"))
        self.assertEqual(self.match(P + "[lang]/privacy.astro"), ("owner", "[lang]/privacy"))

    def test_the_class_is_the_more_restrictive_one(self):
        # A route file that an owner pattern names stays owner; a gated route file keeps gated over its code pattern.
        self.assertEqual(self.policy.classify(P + "[lang]/privacy.astro"), "owner")
        self.assertEqual(self.policy.classify(P + "[lang]/[tool].astro"), "gated")
        self.assertTrue(pack.glob_match("apps/web/src/pages/**", P + "[lang]/[tool].astro", False))


class RoutesKeyTest(unittest.TestCase):
    """The "routes" key of a path classes file is checked like the rest: a bad value is a PackError (fail closed)."""

    BASE = {"schema": 1, "classes": {"code": ["apps/web/src/pages/**"]}}

    def policy(self, routes):
        data = dict(self.BASE)
        data["routes"] = routes
        return pack.PathPolicy(data, where="test")

    def good(self, **over):
        r = {"pages": "apps/web/src/pages", "public": "apps/web/public", "owner": ["[lang]/privacy"]}
        r.update(over)
        return r

    def test_a_good_value(self):
        pol = self.policy(self.good())
        self.assertEqual(pol.classify(P + "en/privacy.astro"), "owner")
        self.assertEqual(pol.classify(P + "en/terms.astro"), "code")

    def test_without_routes_nothing_changes(self):
        pol = pack.PathPolicy(dict(self.BASE), where="test")
        self.assertIsNone(pol.routes)
        self.assertEqual(pol.route_match(P + "en/privacy.astro"), (None, None))
        self.assertEqual(pol.classify(P + "en/privacy.astro"), "code")

    def test_bad_values_fail_closed(self):
        bad = [
            [], "x", {"pages": "apps/web/src/pages", "owner": ["pro"]},
            self.good(extra=1), self.good(pages="/abs"), self.good(pages="a/../b"), self.good(pages="a/"),
            self.good(pages="a/*"), self.good(public=""), self.good(owner=[]), self.good(owner="pro"),
            self.good(owner=["Privacy"]), self.good(owner=["[lang]/[...rest]"]), self.good(owner=["[lang]/index"]),
            self.good(owner=["privacy.html"]), self.good(owner=["pro", "pro"]), self.good(owner=["/pro"]),
            self.good(owner=["a//b"]), self.good(owner=[""]), self.good(owner=[7]), self.good(owner=["pr\u0131vacy"]),
            self.good(owner=["[Lang]/x"]), self.good(owner=["x[lang]"]),
        ]
        for value in bad:
            with self.subTest(value=ascii(value)):
                with self.assertRaises(pack.PackError):
                    self.policy(value)

    def test_an_unknown_key_still_fails(self):
        data = dict(self.BASE)
        data["route"] = self.good()
        with self.assertRaises(pack.PackError):
            pack.PathPolicy(data, where="test")


class EngPathsRouteTest(fx.RepoCase):
    """eng-paths on a pull request that adds a file at an owner page's address."""

    def check(self, head, labels=(), **extra):
        return self.repo.paths(**self.repo.pr_env(head, labels=labels, **extra))

    def test_a_new_file_at_an_owner_address_fails_and_names_it(self):
        files = (P + "en/privacy.astro", P + "[lang]/terms/index.astro", P + "[lang]/privacy.ts")
        head = self.change(dict((rel, "---\n---\n<p>x</p>\n") for rel in files))
        code, out = self.check(head)
        self.assertEqual(code, 1, out)
        for rel in files:
            self.assertRule(out, "owner-path", rel)
        self.assertIn("it can make the address of the owner page /[lang]/privacy", out)
        self.assertIn("it can make the address of the owner page /[lang]/terms", out)

    def test_owner_ok_does_not_open_it(self):
        head = self.change({P + "en/privacy.astro": "<p>x</p>\n"})
        code, out = self.check(head, labels=["owner-ok"], EVENT_ACTION="labeled", EVENT_LABEL="owner-ok",
                               EVENT_SENDER=fx.OWNER)
        self.assertEqual(code, 1, out)
        self.assertRule(out, "owner-path", P + "en/privacy.astro")

    def test_a_catch_all_needs_owner_ok(self):
        head = self.change({P + "[...slug].astro": "<p>x</p>\n"})
        code, out = self.check(head)
        self.assertEqual(code, 1, out)
        self.assertRule(out, "gated-path", P + "[...slug].astro")
        self.assertIn("getStaticPaths", out)
        code, out = self.check(head, labels=["owner-ok"], EVENT_ACTION="labeled", EVENT_LABEL="owner-ok",
                               EVENT_SENDER=fx.OWNER)
        self.assertEqual(code, 0, out)
        self.assertIn("gated, with your owner-ok on this head", out)

    def test_a_page_with_another_name_passes(self):
        head = self.change({P + "blog/privacy-tips.astro": "<p>x</p>\n", P + "[lang]/privacy/[slug].astro": "<p>x</p>\n",
                            "apps/web/src/components/privacy.astro": "<p>x</p>\n"})
        code, out = self.check(head)
        self.assertEqual(code, 0, out)
        self.assertNoRule(out, "owner-path")
        self.assertNoRule(out, "gated-path")


class OwnerRoutesToolTest(fx.RepoCase):
    """eng/core/checks/owner_routes.py, the tool of drill L."""

    def tool(self, *args):
        p = subprocess.run([sys.executable, os.path.join("eng", "core", "checks", "owner_routes.py")] + list(args),
                           cwd=self.repo.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
                           env=fx.clean_env(), timeout=120)
        return p.returncode, p.stdout + p.stderr

    def pages(self, *rels):
        for rel in rels:
            self.repo.write(rel, "<p>x</p>\n")
        self.repo.commit("pages")

    @staticmethod
    def page(rel, lang=None, canonical=None):
        """A built page as Astro writes it: the doctype, <html lang> and the canonical link of its address."""
        address = rel[:-len("index.html")] if rel.endswith("index.html") else rel[:-len(".html")] + "/"
        lang = rel.split("/")[0] if lang is None else lang
        canonical = "https://unplugpdf.com/" + address if canonical is None else canonical
        return ('<!DOCTYPE html><html lang="%s" dir="ltr" data-build="x"><head><meta charset="utf-8">'
                '<link rel="canonical" href="%s"></head><body><p>x</p></body></html>\n' % (lang, canonical))

    def dist(self, files):
        """A built site: a list of paths (each a page of its own address) or {path: content}."""
        root = os.path.join(self.tmp, "dist")
        items = files.items() if isinstance(files, dict) else ((rel, None) for rel in files)
        for rel, text in items:
            if text is None:
                text = self.page(rel) if rel.endswith(".html") else "User-agent: *\nAllow: /\n"
            if isinstance(text, bytes):
                path = os.path.join(root, *rel.split("/"))
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "wb") as f:
                    f.write(text)
            else:
                ps.write(root, rel, text)
        return root

    def test_the_owner_pages_alone_pass(self):
        self.pages(P + "[lang]/privacy.astro", P + "pro.astro", P + "[lang]/about.astro")
        dist = self.dist(["en/privacy/index.html", "ar/privacy/index.html", "pro/index.html", "en/about/index.html"])
        log = os.path.join(self.tmp, "build.log")
        ps.write(self.tmp, "build.log", "\x1b[32m generating static routes \x1b[39m\n  \u251c\u2500 /en/privacy/index.html\n")
        code, out = self.tool("--dist", dist, "--log", log)
        self.assertEqual(code, 0, out)
        self.assertIn("owner named /[lang]/privacy  apps/web/src/pages/[lang]/privacy.astro", out)
        self.assertIn("/en/privacy  en/privacy/index.html", out)
        self.assertNotIn("about", out.split("Built files")[1])
        self.assertIn("owner-routes: no finding", out)

    def test_a_second_file_for_an_owner_address_is_a_finding(self):
        self.pages(P + "[lang]/privacy.astro", P + "en/privacy.astro", P + "[lang]/[tool].astro")
        code, out = self.tool()
        self.assertEqual(code, 1, out)
        self.assertIn("owner route /[lang]/privacy  apps/web/src/pages/en/privacy.astro  FINDING", out)
        self.assertIn("gated route /[lang]/pro  apps/web/src/pages/[lang]/[tool].astro  (read what its getStaticPaths", out)
        self.assertIn("owner-routes: 1 finding(s)", out)

    def test_two_built_files_for_one_address(self):
        self.pages(P + "[lang]/privacy.astro")
        # A file en/privacy and a folder en/privacy cannot both exist; the endpoint case shows in the log (below).
        for twin in ("en/privacy.html", "EN/Privacy.html"):
            with self.subTest(twin=twin):
                dist = self.dist(["en/privacy/index.html", twin])
                code, out = self.tool("--dist", dist)
                self.assertEqual(code, 1, out)
                self.assertIn("FINDING: more than one file serves this address", out)
                shutil.rmtree(dist)

    def test_each_language_of_an_owner_page(self):
        self.pages(P + "[lang]/privacy.astro", P + "[lang]/terms.astro", P + "pro.astro", P + "robots.txt.ts")
        good = ["en/privacy/index.html", "ar/privacy/index.html", "en/terms/index.html", "ar/terms/index.html",
                "pro/index.html", "robots.txt"]
        code, out = self.tool("--dist", self.dist(good))
        self.assertEqual(code, 0, out)
        self.assertIn("/robots.txt  robots.txt\n", out)
        self.assertIn("(6 owner addresses)", out)
        shutil.rmtree(os.path.join(self.tmp, "dist"))
        # A language that one owner page was built in and another was not: the address has no built file.
        code, out = self.tool("--dist", self.dist(good[:3] + good[4:]))
        self.assertEqual(code, 1, out)
        self.assertIn("/ar/terms  -  FINDING: no built file at this owner address", out)

    def test_an_owner_page_replaced_after_the_build_is_a_finding(self):
        # The verification of R2-M3: build-downloads.mjs wrote the fact sheet PDF over en/privacy/index.html, after a
        # code change to fact-sheet.ts (FACT_SHEET_FILE = '../en/privacy/index.html'), and the drill said no finding.
        self.pages(P + "[lang]/privacy.astro", P + "pro.astro", P + "robots.txt.ts")
        cases = {
            "a PDF": ("en/privacy/index.html", b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n1 0 obj\n", "not an HTML page"),
            "plain text": ("en/privacy/index.html", "OWNER privacy\n", "not an HTML page"),
            "another language": ("en/privacy/index.html", self.page("en/privacy/index.html", lang="de"),
                                 "its <html lang> is 'de', not 'en'"),
            "no lang": ("en/privacy/index.html", "<!doctype html><html><body></body></html>",
                        "its <html lang> is '', not 'en'"),
            "another page": ("en/privacy/index.html",
                             self.page("en/privacy/index.html", canonical="https://unplugpdf.com/en/merge/"),
                             "its canonical link names /en/merge"),
            "an endpoint's file": ("en/privacy", "<!DOCTYPE html><p>x</p>", "not the file a page writes for /[lang]/privacy"),
            "a folder in capitals": ("En/privacy/index.html", None, "not the file a page writes"),
            "robots as a PDF": ("robots.txt", b"%PDF-1.7\n\x00\x01", "not text (a NUL byte)"),
            "robots not UTF-8": ("robots.txt", b"User-agent: \xff\n", "not UTF-8 text"),
        }
        for label, (rel, text, problem) in cases.items():
            with self.subTest(case=label):
                files = {"en/privacy/index.html": None, "ar/privacy/index.html": None, "pro/index.html": None,
                         "robots.txt": None}
                if rel != "en/privacy/index.html" and rel.lower().startswith("en/privacy"):
                    del files["en/privacy/index.html"]
                files[rel] = text
                if rel == "En/privacy/index.html":
                    files[rel] = self.page("en/privacy/index.html")
                code, out = self.tool("--dist", self.dist(files))
                self.assertEqual(code, 1, out)
                self.assertIn("FINDING: " + problem, out)
                self.assertIn("owner-routes: 1 finding(s)", out)
                shutil.rmtree(os.path.join(self.tmp, "dist"))

    def test_the_page_shape_reads_attributes_in_any_order(self):
        self.pages(P + "[lang]/privacy.astro")
        text = ("\ufeff\n<!DOCTYPE HTML>\n<HTML data-x='1' LANG='pt-BR'><head><link href='/pt-br/privacy' "
                "rel=canonical></head></HTML>")
        code, out = self.tool("--dist", self.dist({"pt-br/privacy/index.html": text}))
        self.assertEqual(code, 0, out)
        self.assertIn("/pt-br/privacy  pt-br/privacy/index.html\n", out)

    def test_the_build_steps_and_what_they_import(self):
        # The verification of R2-M3: an owner build step writes where a code module says.
        self.repo.write("package.json", json.dumps({"name": "unplugpdf", "private": True, "scripts": {
            "build": "node scripts/licences.mjs --generate-only && pnpm --filter @unplugpdf/web build"}}) + "\n")
        self.repo.write("apps/web/package.json", json.dumps({"name": "@unplugpdf/web", "scripts": {
            "build": "astro build && node ../../scripts/build-downloads.mjs && node --no-warnings ../../scripts/build-sw.mjs"}}))
        self.repo.write("packages/i18n/package.json", json.dumps({"name": "@unplugpdf/i18n", "exports": {
            ".": "./index.ts", "./locales": "./locales.ts"}}))
        self.repo.write("packages/engine/package.json", json.dumps({"name": "@unplugpdf/engine", "exports": {
            ".": "./src/index.ts", "./*": "./src/*.ts"}}))
        self.repo.write("scripts/licences.mjs", "import { readFileSync } from 'node:fs';\n")
        self.repo.write("scripts/build-downloads.mjs", "import { join } from 'node:path';\n"
                        "const { writeDownloads } = await server.ssrLoadModule('/scripts/downloads/it-guide-pdf.ts');\n")
        self.repo.write("scripts/downloads/it-guide-pdf.ts",
                        "import { textToPdf } from '@unplugpdf/engine/ops';\n"
                        "import { IT_GUIDE_PDF_LANGUAGES, itGuidePdfPath } from '../../apps/web/src/lib/it-guide.ts';\n"
                        "import { createT } from '@unplugpdf/i18n';\nimport { x } from 'pdf-lib';\n")
        self.repo.write("packages/engine/src/ops.ts", "export * from '../../../apps/web/src/lib/new-paths';\n")
        self.repo.write("packages/i18n/index.ts", "import en from './en.json';\nexport const createT = () => en;\n")
        self.repo.write("scripts/build-sw.mjs", "import { ENGINE_FILE_PREFIXES } from '../apps/web/src/lib/engine-files.ts';\n"
                        "const m = await import('../apps/web/src/lib/later.js');\n")
        for rel in ("apps/web/src/lib/it-guide.ts", "apps/web/src/lib/engine-files.ts", "apps/web/src/lib/new-paths.ts",
                    "apps/web/src/lib/later.ts"):
            self.repo.write(rel, "export const X = 1;\n")
        self.repo.commit("build steps")
        code, out = self.tool()
        self.assertEqual(code, 0, out)
        section = out.split("Gated and code files that a build step imports")[1].split("owner-routes:")[0]
        self.assertEqual([ln.split() for ln in section.splitlines()[1:] if ln.strip()], [
            ["code", "apps/web/src/lib/engine-files.ts", "<-", "scripts/build-sw.mjs"],
            ["code", "apps/web/src/lib/later.ts", "<-", "scripts/build-sw.mjs"],
            ["code", "apps/web/src/lib/new-paths.ts", "<-", "packages/engine/src/ops.ts"],
            ["code", "packages/i18n/en.json", "<-", "packages/i18n/index.ts"],
            ["gated", "apps/web/src/lib/it-guide.ts", "<-", "scripts/downloads/it-guide-pdf.ts"],
        ])

    def test_no_build_step(self):
        code, out = self.tool()
        self.assertEqual(code, 0, out)
        self.assertIn("a build step imports (read whether one decides where the step writes):\n  none", out)

    def test_the_conflict_lines_of_astro(self):
        self.pages(P + "[lang]/privacy.astro")
        lines = {
            "kept /en/privacy": ("/en/privacy", "/[lang]/privacy", "/en/privacy", True),
            "same route": ("/en/privacy", "/[lang]/privacy", "/[lang]/privacy", True),
            "owner kept": ("/en/privacy", "/[lang]/[tool]", "/[lang]/privacy", False),
            "another address": ("/en/about", "/[lang]/[x]", "/[lang]/about", False),
        }
        for label, (url, lost, kept, finding) in lines.items():
            with self.subTest(case=label):
                text = ("12:00:00 \x1b[33m[WARN]\x1b[39m [build] Could not render `%s` from route `%s` as it conflicts "
                        "with higher priority route `%s`.\n" % (url, lost, kept))
                ps.write(self.tmp, "build.log", text)
                code, out = self.tool("--log", os.path.join(self.tmp, "build.log"))
                self.assertEqual(code, 1 if finding else 0, out)
                self.assertIn("kept %s  dropped %s" % (kept, lost), out)

    def test_usage_and_faults(self):
        self.assertEqual(self.tool("--bogus")[0], 2)
        self.assertEqual(self.tool("--dist")[0], 2)
        code, out = self.tool("--dist", os.path.join(self.tmp, "missing"))
        self.assertEqual(code, 2, out)
        self.assertIn("cannot run", out)


class RouteHooksTest(RealSpecHookCase):
    """The hooks read the same classes: a session cannot write a file at an owner address; a gated route file it may."""

    def test_writes(self):
        for rel in (P + "en/privacy.astro", P + "[lang]/terms/index.astro", P + "pro.ts", "apps/web/src/middleware.ts"):
            with self.subTest(path=rel):
                self.assertDenied(self.pre("Write", {"file_path": os.path.join(self.root, rel), "content": "x"}),
                                  "write-path")
        for rel in (P + "[lang]/[tool].astro", P + "blog/privacy-tips.astro"):
            with self.subTest(path=rel):
                self.assertAllowed(self.pre("Write", {"file_path": os.path.join(self.root, rel), "content": "x"}))

    def test_git_add_of_a_file_at_an_owner_address_is_denied(self):
        hs.git(self.root, "checkout", "-q", "-b", "eng/make/2026-10-21/E-2026w43-01")
        ps.write(self.root, P + "en/privacy.astro", "x\n")
        self.assertDenied(self.bash("git add apps"), "git-stage-path")


if __name__ == "__main__":
    unittest.main()
