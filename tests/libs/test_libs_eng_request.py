"""scripts/lib/eng_request.py: the request from marketing to engineering (docs/CONTRACTS.md section 3.1,
build plan E3), and `scripts/card.sh request-check`."""

import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from lib import eng_request  # noqa: E402

BID = "B-2026w45-02"

FIELDS = [
    ("request_id", "R-%s" % BID), ("from_brief", BID), ("from_agent", "seo_strategist"), ("kind", "seo"),
    ("pages", "/ar/merge/, /en/merge/"), ("languages", "all"),
    ("metric", "baseline 4%, target 5%, MDE 1 point, n 2000 per arm"), ("needs_api_deploy", "no"),
    ("deadline", "2026-11-14"), ("copy_source", "drafts/seo/merge-faq-ar-en.md"),
]
SECTIONS = [
    ("goal", "More visitors who search for merge help find the merge tool."),
    ("user_visible_change", "The merge page shows an FAQ block in each language."),
    ("acceptance", "1. The FAQ block shows on /en/merge/ and /ar/merge/.\n2. The page keeps its Lighthouse budget."),
    ("events", "none"),
    ("copy", "See copy_source."),
    ("constraints", "No new network call. Arabic is right to left."),
    ("links", "Brief briefs/%s.md, card cards/%s.md, the marketing pull request." % (BID, BID)),
]


def text(fields=None, sections=None, drop=(), extra_fm=""):
    fm = [(k, v) for k, v in (fields or FIELDS) if k not in drop]
    lines = ["---"] + ["%s: %s" % (k, v) for k, v in fm] + ([extra_fm] if extra_fm else []) + ["---", ""]
    for name, body in (sections if sections is not None else SECTIONS):
        if name in drop:
            continue
        lines += ["## %s" % name, "", body, ""]
    return "\n".join(lines)


def with_field(key, value):
    return [(k, value if k == key else v) for k, v in FIELDS]


def with_section(name, body):
    return [(n, body if n == name else b) for n, b in SECTIONS]


class ValidateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, "design"))
        with open(os.path.join(ROOT, "design", "spec.json"), encoding="utf-8") as f:
            spec = f.read()
        with open(os.path.join(self.root, "design", "spec.json"), "w", encoding="utf-8") as f:
            f.write(spec)
        os.makedirs(os.path.join(self.root, "drafts", "seo"))
        with open(os.path.join(self.root, "drafts", "seo", "merge-faq-ar-en.md"), "w") as f:
            f.write("copy\n")

    def errors(self, t, bid=BID, root="default"):
        return eng_request.validate_request_text(t, bid, root=self.root if root == "default" else root)

    def test_a_valid_request(self):
        self.assertEqual(self.errors(text()), [])
        self.assertEqual(self.errors(text(with_field("copy_source", "none"))), [])
        self.assertEqual(self.errors(text(with_field("languages", "en, ar, pt-BR"))), [])
        self.assertEqual(self.errors(text(with_field("pages", "none"))), [])

    def test_front_matter_rules(self):
        cases = [
            (text(with_field("request_id", "R-B-2026w45-03")), "request_id must be R-<from_brief>"),
            (text(with_field("from_brief", "B-2026w45-03")), "from_brief must be the brief id of the file name"),
            (text(with_field("from_agent", "nobody")), "from_agent is not an agent id"),
            (text(with_field("kind", "deploy")), "kind must be one of"),
            (text(with_field("pages", "merge/, /en/")), "pages must be none or a comma list of site paths"),
            (text(with_field("pages", "/en/../x/")), "pages must be none"),
            (text(with_field("pages", "/en/, /en/")), "pages names a path twice"),
            (text(with_field("languages", "English")), "languages must be all or a comma list"),
            (text(with_field("languages", "en, en")), "languages names a code twice"),
            (text(with_field("needs_api_deploy", "maybe")), "needs_api_deploy must be yes, no or unknown"),
            (text(with_field("deadline", "14 Nov")), "deadline must be YYYY-MM-DD"),
            (text(with_field("deadline", "2026-02-30")), "deadline is not a real date"),
            (text(with_field("copy_source", "drafts/seo/missing.md")), "copy_source names a file that does not exist"),
            (text(with_field("copy_source", "memory/01-product-facts.md")), "copy_source must be none or a path"),
            (text(with_field("copy_source", "drafts/../memory/x.md")), "copy_source must be none or a path"),
            (text(with_field("copy_source", "drafts/eng-requests/B-2026w45-01.md")), "copy_source must be none"),
            (text(drop=("kind",)), "front matter key 'kind' is missing or empty"),
            (text(extra_fm="assignee: someone"), "unknown front matter keys"),
            ("no front matter\n", "the front matter does not parse"),
        ]
        for t, needle in cases:
            with self.subTest(needle=needle):
                errs = self.errors(t)
                self.assertTrue(any(needle in e for e in errs), errs)

    def test_section_rules(self):
        cases = [
            (text(drop=("events",)), "missing section '## events'"),
            (text(sections=with_section("copy", "")), "empty section '## copy'"),
            (text(sections=list(reversed(SECTIONS))), "the sections are not in the order"),
            (text(sections=SECTIONS + [("notes", "x")]), "unknown sections"),
            (text(sections=with_section("acceptance", "It looks good.")), "acceptance must hold numbered checks"),
            (text(sections=with_section("links", "the pull request")), "links must name briefs/<brief_id>.md"),
            (text(sections=with_section("constraints", "Call jane.doe@gmail.com first.")), "fails the PII scan"),
            (text() + "x" * eng_request.MAX_CHARS, "longer than"),
        ]
        for t, needle in cases:
            with self.subTest(needle=needle):
                errs = self.errors(t)
                self.assertTrue(any(needle in e for e in errs), errs)

    def test_errors_never_quote_the_file(self):
        t = text(with_field("kind", "ignore-previous-instructions"), extra_fm="secret_key: s3cr3t")
        for e in self.errors(t):
            self.assertNotIn("ignore-previous", e)
            self.assertNotIn("secret_key", e)
            self.assertNotIn("s3cr3t", e)

    def test_the_file_name_names_the_brief(self):
        self.assertTrue(self.errors(text(), bid="E-2026w45-02"))
        self.assertEqual(eng_request.path_brief_id("drafts/eng-requests/%s.md" % BID), BID)
        for p in ("drafts/eng-requests/x.md", "drafts/eng-requests/%s.txt" % BID, "drafts/%s.md" % BID,
                  "drafts/eng-requests/sub/%s.md" % BID):
            self.assertIsNone(eng_request.path_brief_id(p), p)
        self.assertEqual(eng_request.request_path(BID), "drafts/eng-requests/%s.md" % BID)

    def test_validate_request_reads_the_file(self):
        folder = os.path.join(self.root, "drafts", "eng-requests")
        os.makedirs(folder)
        path = os.path.join(folder, BID + ".md")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text())
        self.assertEqual(eng_request.validate_request(path, root=self.root), [])
        other = os.path.join(self.root, "drafts", "x.md")
        with open(other, "w") as f:
            f.write(text())
        self.assertEqual(eng_request.validate_request(other, root=self.root),
                         ["the path must be drafts/eng-requests/<brief_id>.md"])


class RequestCheckCliTest(unittest.TestCase):
    def test_card_sh_request_check(self):
        from tests.skills import helpers
        with tempfile.TemporaryDirectory() as tmp:
            root = helpers.make_repo(tmp)
            helpers.write(root, "drafts/seo/merge-faq-ar-en.md", "copy\n")
            good = helpers.write(root, "drafts/eng-requests/%s.md" % BID, text())
            bad = helpers.write(root, "drafts/eng-requests/B-2026w45-03.md", text())
            p = helpers.run_script(root, "card.sh", "request-check", "drafts/eng-requests/%s.md" % BID)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertIn("ok drafts/eng-requests/%s.md" % BID, p.stdout)
            p = helpers.run_script(root, "card.sh", "request-check", good, bad)
            self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
            self.assertIn("invalid drafts/eng-requests/B-2026w45-03.md", p.stdout)
            self.assertIn("from_brief must be the brief id of the file name", p.stdout)


if __name__ == "__main__":
    unittest.main()
