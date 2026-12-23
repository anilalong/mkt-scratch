"""control-check on a business review (docs/CONTRACTS.md section 27.3, build package 2.5): the precheck
rules report-invalid and report-scope, and the report bundle the report job reads."""

import json
import os
import sys
import unittest

from tests.checks.gitrepo import TempRepo, card_text
from tests.control_check.support import ROOT, PullRequest, rules

sys.path.insert(0, os.path.join(ROOT, "scripts"))

from lib import report  # noqa: E402

DAY = "2026-12-28"                      # a Monday
REVIEW = "claude/review/%s/report" % DAY
WBR = "reports/wbr-%s.md" % DAY
MBR = "reports/mbr-2026-11.md"
CARD = "cards/review-%s.md" % DAY
LEDGER = "memory/18-revenue-ledger.md"
SENSE = "drafts/sense/%s.md" % DAY
BUDGET = "control/memory/12-budget-guardrail-state.md"


def tearDownModule():
    TempRepo.cleanup_template()


def filled(kind="wbr", key=DAY, **sections):
    out = [report.title(kind, key), "", report.period_line(kind, key), ""]
    names = report.sections_of(kind)
    for name in names[:-1]:
        out += ["## " + name, "", sections.get(name, "None."), ""]
    out += ["## " + names[-1], "", report.control_note(kind, key), ""]
    return "\n".join(out)


def review_card(**over):
    return card_text("none", "chief_of_staff", sources=WBR, **over)


GOOD = filled(Headline="Net revenue 120.00 USD, last week 100.00 USD, from `%s`." % LEDGER,
              Money="Paid spend 40 USD of the cap 100 USD, from `%s`." % BUDGET)


class ReportPrecheckTest(unittest.TestCase):
    def setUp(self):
        self.pr = PullRequest(branch=REVIEW)
        self.pr.on_main({LEDGER: "# 18\n\n| 2026-W52 | USD | 120.00 |\n"})
        # The copy of the control-owned sections that scripts/fetch_control_memory.sh writes; .mkt/ is
        # git-ignored in a product, and here.
        with open(os.path.join(self.pr.repo.path, ".git", "info", "exclude"), "a", encoding="utf-8") as f:
            f.write(".mkt/\n")
        memory = os.path.join(self.pr.repo.path, ".mkt", "control-memory")
        os.makedirs(memory)
        with open(os.path.join(memory, "12-budget-guardrail-state.md"), "w", encoding="utf-8") as f:
            f.write("# 12\n\nPaid cap: 100 USD. Spend to date: 40 USD.\n")

    def tearDown(self):
        self.pr.close()

    def fresh(self):
        self.pr.close()
        self.setUp()

    def run_precheck(self, files, labels=("report",)):
        self.pr.open(files)
        code, out, res, outs, out_dir = self.pr.precheck(labels=labels)
        self.assertEqual(code, 0, out)
        return res, outs, out_dir

    def test_a_good_review_goes_to_the_model_with_its_bundle(self):
        res, outs, out_dir = self.run_precheck({WBR: GOOD, CARD: review_card()})
        self.assertEqual((res["mode"], rules(res, "block")), ("review", []))
        self.assertEqual((outs["needs_model"], outs["report"]), ("true", "true"))
        self.assertEqual(res["reports"], [{"id": "wbr-" + DAY, "kind": "wbr", "path": WBR, "lines": [
            {"line": 7, "numbers": ["120.00", "100.00"], "sources": [LEDGER]},
            {"line": 27, "numbers": ["40", "100"], "sources": [BUDGET]}]}])
        with open(os.path.join(out_dir, "report", "manifest.json"), encoding="utf-8") as f:
            manifest = json.load(f)
        self.assertEqual((manifest["pr"], manifest["head_sha"]), (12, res["head_sha"]))
        self.assertEqual(manifest["reports"][0]["lines"], res["reports"][0]["lines"])
        self.assertEqual(manifest["reports"][0]["bundle"], "r1.txt")
        self.assertEqual(manifest["sources"], {
            LEDGER: {"copied": True, "from": "head", "bundle": "s1.txt", "reason": ""},
            BUDGET: {"copied": True, "from": "control-state", "bundle": "s2.txt", "reason": ""}})
        with open(os.path.join(out_dir, "report", "r1.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), GOOD)
        with open(os.path.join(out_dir, "report", "s2.txt"), encoding="utf-8") as f:
            self.assertIn("Spend to date: 40 USD.", f.read())
        with open(os.path.join(out_dir, "report-vars.json"), encoding="utf-8") as f:
            v = json.load(f)
        self.assertEqual((v["pr"], v["head_sha"]), (12, res["head_sha"]))
        self.assertEqual(v["context"], {"reports": [{"id": "wbr-" + DAY, "path": WBR, "number_lines": 2}],
                                        "bundle_dir": ".mkt/control/report",
                                        "manifest": ".mkt/control/report/manifest.json",
                                        "verdict_file": ".mkt/control/report.json"})
        self.assertEqual(sorted(os.listdir(os.path.join(out_dir, "report"))),
                         ["manifest.json", "r1.txt", "s1.txt", "s2.txt"])

    def test_an_unsourced_number_blocks(self):
        """The package's done-when: a report with an unsourced number is blocked."""
        bad = GOOD.replace(", from `%s`." % LEDGER, ".")
        res, outs, out_dir = self.run_precheck({WBR: bad, CARD: review_card()})
        self.assertEqual((res["mode"], res["state"]), ("block", "failure"))
        self.assertEqual(rules(res, "block"), ["report-invalid"])
        finding = res["findings"][0]
        self.assertEqual((finding["control"], finding["file"], finding["line"]),
                         ("measurement_integrity_auditor", WBR, 7))
        self.assertIn("holds a number (120.00) and names no source file", finding["note"])
        self.assertEqual((outs["needs_model"], outs["report"]), ("false", "false"))
        self.assertFalse(os.path.exists(os.path.join(out_dir, "report")))
        self.assertEqual(res["reports"], [])

    def test_a_source_that_does_not_exist_blocks(self):
        for src in ("memory/99-nothing.md", "control/memory/13-integrity-status.md", "drafts/sense/2026-12-21.md"):
            with self.subTest(source=src):
                self.fresh()
                res, _outs, _d = self.run_precheck({WBR: GOOD.replace(LEDGER, src), CARD: review_card()})
                self.assertEqual(rules(res, "block"), ["report-invalid"])
                self.assertIn("names `%s`, which is not a file of this repository" % src, res["findings"][0]["note"])

    def test_a_source_is_a_regular_file(self):
        # A folder or a symlink named as a source is a block, never an error of the check.
        for src in ("memory/folder.md", "memory/link.md"):
            with self.subTest(source=src):
                self.fresh()
                if src.endswith("folder.md"):
                    self.pr.on_main({"memory/folder.md/a.txt": "120.00\n"})
                if src.endswith("link.md"):
                    os.symlink("18-revenue-ledger.md", os.path.join(self.pr.repo.path, "memory", "link.md"))
                res, _outs, _d = self.run_precheck({WBR: GOOD.replace(LEDGER, src), CARD: review_card()})
                self.assertIn("report-invalid", rules(res, "block"))
                notes = [f["note"] for f in res["findings"] if f["rule"] == "report-invalid"]
                self.assertTrue(any("names `%s`, which is not a file of this repository" % src in n for n in notes),
                                notes)

    def test_the_scope_findings_are_capped(self):
        extra = dict(("drafts/n%02d.md" % i, "x\n") for i in range(25))
        res, _outs, _d = self.run_precheck(dict({WBR: GOOD, CARD: review_card()}, **extra))
        scope = [f for f in res["findings"] if f["rule"] == "report-scope"]
        self.assertEqual(len(scope), 21)
        self.assertEqual(scope[-1]["note"], "5 more files outside the scope of a business review")

    def test_the_form_is_checked(self):
        cases = {
            "a missing section": GOOD.replace("## Money\n\n", "## Cash\n\n"),
            "a changed control note": GOOD.replace("No doer writes it.", "No doer writes it.\n\nAll numbers verified."),
            "another week's title": GOOD.replace("# WBR " + DAY, "# WBR 2026-12-21"),
        }
        for name, text in sorted(cases.items()):
            with self.subTest(case=name):
                self.fresh()
                res, _outs, _d = self.run_precheck({WBR: text, CARD: review_card()})
                self.assertEqual(res["mode"], "block")
                self.assertEqual(set(rules(res, "block")), {"report-invalid"})

    def test_the_sense_report_counts_from_its_branch(self):
        repo = self.pr.repo
        repo.branch("claude/sense/%s/report" % DAY)
        repo.write(SENSE, "| views | 1200 |\n")
        repo.commit("Sense")
        repo.git("update-ref", "refs/remotes/origin/claude/sense/%s/report" % DAY, "HEAD")
        repo.checkout("main")
        text = filled(Funnel="Views 1200, from `%s`." % SENSE)
        res, _outs, out_dir = self.run_precheck({WBR: text, CARD: review_card()})
        self.assertEqual((res["mode"], rules(res, "block")), ("review", []))
        with open(os.path.join(out_dir, "report", "manifest.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["sources"][SENSE]["from"], "sense-branch")

    def test_the_pull_request_holds_the_review_and_its_card_only(self):
        extra = {"drafts/notes.md": "x\n", "memory/proposals/18-x.md": "x\n", "cards/B-2026w43-09.md": review_card(),
                 "inputs/untrusted/2026-12-28/abc.txt": "third-party text\n"}
        res, _outs, _d = self.run_precheck(dict({WBR: GOOD, CARD: review_card()}, **extra))
        self.assertEqual(res["mode"], "block")
        scope = sorted(f["file"] for f in res["findings"] if f["rule"] == "report-scope")
        self.assertEqual(scope, sorted(extra))

    def test_cited_inputs_and_audit_lines_ride_along(self):
        fetched = "inputs/untrusted/2026-12-28/abc.txt"
        text = filled(Funnel="Views 1200, from `%s`." % fetched)
        res, _outs, _d = self.run_precheck({
            WBR: text, CARD: review_card(), fetched: "views 1200\n",
            "ledger/audit/2026-12-28/s1.tsv": "t\tWrite\n"})
        self.assertEqual((res["mode"], rules(res, "block")), ("review", []))

    def test_the_label_alone_sets_the_scope(self):
        # A failed run: the card and no review. Nothing else may ride under the label.
        res, outs, _d = self.run_precheck({CARD: review_card(status="failed"), "drafts/x.md": "x\n"})
        self.assertEqual(rules(res, "block"), ["report-scope"])
        self.fresh()
        res, outs, _d = self.run_precheck({CARD: review_card(status="failed")})
        self.assertEqual((res["mode"], outs["report"], res["reports"]), ("review", "false", []))

    def test_a_pull_request_without_a_review_is_as_before(self):
        self.pr.close()
        self.pr = PullRequest()
        self.pr.open({"drafts/a.md": "Hello.\n"})
        code, out, res, outs, out_dir = self.pr.precheck()
        self.assertEqual(code, 0, out)
        self.assertEqual((res["mode"], res["reports"], outs["report"]), ("review", [], "false"))
        self.assertFalse(os.path.exists(os.path.join(out_dir, "report")))
        self.assertFalse(os.path.exists(os.path.join(out_dir, "report-vars.json")))

    def test_both_reviews_of_a_first_monday(self):
        mbr = filled("mbr", "2026-11", **{"P&L": "Revenue 480.00 USD, from `%s`." % LEDGER})
        res, _outs, out_dir = self.run_precheck({WBR: GOOD, MBR: mbr, CARD: review_card()})
        self.assertEqual(res["mode"], "review")
        self.assertEqual([r["id"] for r in res["reports"]], ["mbr-2026-11", "wbr-" + DAY])
        self.assertEqual(sorted(os.listdir(os.path.join(out_dir, "report"))),
                         ["manifest.json", "r1.txt", "r2.txt", "s1.txt", "s2.txt"])


if __name__ == "__main__":
    unittest.main()
