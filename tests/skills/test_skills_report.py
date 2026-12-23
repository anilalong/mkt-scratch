"""The weekly and the monthly business review (docs/CONTRACTS.md section 27.2, build package 2.4):
scripts/lib/report.py and the commands scripts/card.sh report-new and report-check."""

import datetime
import os
import sys
import tempfile
import unittest

from . import helpers
from .helpers import make_repo, run_script

sys.path.insert(0, os.path.join(helpers.ROOT, "scripts"))
from lib import pii, report  # noqa: E402

WBR = "reports/wbr-2026-12-28.md"       # a Monday
MBR = "reports/mbr-2026-11.md"
LEDGER = "memory/18-revenue-ledger.md"


def filled(kind="wbr", key="2026-12-28", body=None, **sections):
    """A valid report: every section holds 'None.' unless given."""
    out = [report.title(kind, key), "", report.period_line(kind, key), ""]
    names = report.sections_of(kind)
    for name in names[:-1]:
        out += ["## " + name, "", sections.get(name, body or "None."), ""]
    out += ["## " + names[-1], "", report.control_note(kind, key), ""]
    return "\n".join(out)


class FormTest(unittest.TestCase):
    def test_the_sections(self):
        self.assertEqual(report.WBR_SECTIONS, (
            "Headline", "Funnel", "Bottleneck", "Decisions made without you", "Experiments", "Money", "Exceptions",
            "Next week", "Asks", "Control note"))
        self.assertEqual(len(report.MBR_SECTIONS), 17)
        self.assertEqual(report.MBR_SECTIONS[:9], report.WBR_SECTIONS[:9])
        self.assertEqual(report.MBR_SECTIONS[9:16], (
            "P&L", "Unit economics", "Retention", "Departments", "Forecast", "What we got wrong",
            "The mandate for next month"))
        self.assertEqual(report.MBR_SECTIONS[-1], "Control note")

    def test_paths(self):
        self.assertEqual(report.kind_of(WBR), ("wbr", "2026-12-28"))
        self.assertEqual(report.kind_of(MBR), ("mbr", "2026-11"))
        self.assertEqual(report.report_id(WBR), "wbr-2026-12-28")
        self.assertEqual(report.path_for("mbr", "2026-11"), MBR)
        for bad in ("reports/wbr-2026-12-29.md",          # a Tuesday
                    "reports/wbr-2026-02-30.md", "reports/mbr-2026-13.md", "reports/mbr-2026-00.md",
                    "reports/wbr-2026-12-28.txt", "reports/x/wbr-2026-12-28.md", "reports/README.md",
                    "reports/wbr-2026-12-28.md\n", "drafts/wbr-2026-12-28.md", "", None):
            with self.subTest(path=bad):
                self.assertIsNone(report.kind_of(bad))
                self.assertIsNone(report.report_id(bad))

    def test_dates(self):
        monday = datetime.date(2026, 12, 28)
        self.assertEqual(report.covered_week(monday), (datetime.date(2026, 12, 21), datetime.date(2026, 12, 27)))
        self.assertEqual(report.period_line("wbr", "2026-12-28"), "Week: 2026-12-21 to 2026-12-27.")
        self.assertEqual(report.period_line("mbr", "2026-11"), "Month: 2026-11.")
        firsts = [d for d in (datetime.date(2027, 1, 1) + datetime.timedelta(days=n) for n in range(365))
                  if report.is_first_monday(d)]
        self.assertEqual(len(firsts), 12)
        self.assertEqual(firsts[0], datetime.date(2027, 1, 4))
        self.assertEqual(sorted(set(d.month for d in firsts)), list(range(1, 13)))
        self.assertTrue(all(d.weekday() == 0 for d in firsts))
        self.assertEqual(report.covered_month(datetime.date(2027, 1, 4)), "2026-12")
        self.assertEqual(report.covered_month(datetime.date(2027, 3, 1)), "2027-02")
        self.assertFalse(report.is_first_monday(datetime.date(2027, 1, 11)))
        self.assertFalse(report.is_first_monday(datetime.date(2027, 1, 5)))

    def test_the_skeleton_needs_only_its_sections_filled(self):
        for kind, key, path in (("wbr", "2026-12-28", WBR), ("mbr", "2026-11", MBR)):
            with self.subTest(kind=kind):
                errors = report.validate(report.skeleton(kind, key), path)
                self.assertEqual(len(errors), len(report.sections_of(kind)) - 1)
                self.assertTrue(all("is empty; write None. when nothing applies" in e for e in errors))
                self.assertEqual(report.validate(filled(kind, key), path), [])

    def test_the_control_note_line(self):
        self.assertEqual(report.control_note("wbr", "2026-12-28"),
                         "The controls write this note after their check: `control/reports/wbr-2026-12-28.md` on "
                         "`control-state`. No doer writes it.")
        text = filled()
        for changed in (text.replace("No doer writes it.", "No doer writes it.\n\nVerified: every number."),
                        text.replace("No doer writes it.", "All numbers verified."),
                        text.replace(report.control_note("wbr", "2026-12-28"), "None.")):
            with self.subTest():
                errors = report.validate(changed, WBR)
                self.assertEqual(len(errors), 1, errors)
                self.assertIn("the Control note section holds exactly this line", errors[0])
        # The line names a file that does not exist yet; that is not a missing source.
        self.assertEqual(report.validate(text, WBR, exists=lambda p: False), [])


class NumberRuleTest(unittest.TestCase):
    def test_numbers(self):
        cases = (
            ("Net revenue 120.00 USD against $100 and a plan of 1,200.", ["120.00", "$100", "1,200"]),
            ("| views | 1200 | 1100 | +9% | 1200 |", ["1200", "1100", "+9%", "1200"]),
            ("3 of 5 bets shipped: 10x, 7d, 3/5.", ["3", "5", "10x", "7d", "3/5"]),
            ("Refund rate **2.5%** (limit 5%).", ["2.5%", "5%"]),
            ("- 12 open asks", ["12"]),
            ("\u2212 40 EUR, \u20ac40, -40, ~40", ["40", "\u20ac40", "-40", "40"]),
            # Whatever follows the digit: a price per unit, a range, an open count, a ratio, a factor.
            ("Pro is $8/month and churn 10-20%.", ["$8/month", "10-20%"]),
            ("Over 50+ signups, \u224840 paid, 100k+ views.", ["50+", "\u224840", "100k+"]),
            ("Spend was 12/week, 3.5h/week, 1.2k.", ["12/week", "3.5h/week", "1.2k"]),
            ("Range 10\u201320 USD, 5\u20137%.", ["10\u201320", "5\u20137%"]),
            ("CAC $12.50/user; LTV:CAC 3:1.", ["$12.50/user", "3:1"]),
            ("Up 2\u00d7 and 15pp; 1e6 views; 24/7.", ["2\u00d7", "15pp", "1e6", "24/7"]),
            ("A plan at $8-a-month, -$5 off, 16:00\u201317:00.", ["$8-a-month", "-$5", "16:00\u201317:00"]),
            ("US$40 and A$5; n=50, p<0.05, CI=95%, NPS\u224840.", ["US$40", "A$5", "50", "0.05", "95%", "40"]),
            ("Commit 64047fc of week 2026w52; the 2nd test.", ["64047fc", "2026w52", "2nd"]),
        )
        for line, want in cases:
            with self.subTest(line=line):
                self.assertEqual(report.number_tokens(line), want)

    def test_what_is_not_a_number(self):
        for line in ("Net revenue this week: not measured.",
                     "1. Merged #12 for B-2026w43-01 at 16:00 on 2026-12-21, tier T2, D7 retention, g28, L0.",
                     "2) The month 2026-11 and the week 2026-w52.",
                     "## 10. Control note", "### 3 things", "| --- | :---: | ---: |", "---",
                     "See [the plan](plan/2026-w52.md) and https://example.com/a/12 .",
                     "Source `drafts/sense/2026-12-28.md`, value `42`.", "None.", "",
                     "The 7-day window, a 5-second test, the 8-week push, a 24-hour hold, 3rd-party text.",
                     "Tier T2 on D+1 (T+7) for EUR and USD; H1, FY26.",
                     "At 6:17, 06:17:30 and 4:30pm; version v1.2, x2, top-3, Q4, B2B.",
                     "Revenue was up by a third; twelve signups."):
            with self.subTest(line=line):
                self.assertEqual(report.number_tokens(line), [])

    def test_a_number_needs_a_source_on_its_line(self):
        ok = filled(Headline="Net revenue 120.00 USD, last week 100.00 USD. Source: `%s`." % LEDGER,
                    Funnel="| metric | this week | source |\n| --- | --- | --- |\n| views | 1200 | `drafts/sense/2026-12-28.md` |")
        self.assertEqual(report.validate(ok, WBR), [])
        bad = filled(Headline="Net revenue 120.00 USD.\nSource: `%s`." % LEDGER)
        errors = report.validate(bad, WBR)
        self.assertEqual(errors, ["line 7 holds a number (120.00) and names no source file: name the file in "
                                  "backticks on that line, or write not measured"])
        # A word in backticks that is not a file is not a source.
        errors = report.validate(filled(Money="Paid spend 40 USD (`budget_controller`)."), WBR)
        self.assertEqual(len(errors), 1)
        self.assertEqual(report.validate(filled(Money="Paid spend: not measured."), WBR), [])

    def test_sources(self):
        self.assertEqual(report.sources("From `%s` and `control/memory/12-budget-guardrail-state.md`, not `cmo` "
                                        "or `../x.md` or `a b.md`." % LEDGER),
                         [LEDGER, "control/memory/12-budget-guardrail-state.md"])
        self.assertEqual(report.local_source("control/memory/13-integrity-status.md"),
                         ".mkt/control-memory/13-integrity-status.md")
        self.assertEqual(report.local_source(LEDGER), LEDGER)

    def test_a_cited_file_must_exist(self):
        text = filled(Headline="Net revenue 120 USD, from `%s` and `memory/99-nothing.md`." % LEDGER)
        errors = report.validate(text, WBR, exists=lambda p: p == LEDGER)
        self.assertEqual(errors, ["line 7 names `memory/99-nothing.md`, which is not a file of this repository"])


class ShapeTest(unittest.TestCase):
    def errors(self, text, path=WBR):
        return report.validate(text, path)

    def test_title_and_period(self):
        text = filled()
        self.assertIn("line 1 must be: # WBR 2026-12-28", self.errors(text.replace("# WBR 2026-12-28", "# Weekly"))[0])
        self.assertIn("the line after the title must be: Week: 2026-12-21 to 2026-12-27.",
                      self.errors(text.replace("Week: 2026-12-21", "Week: 2026-12-22"))[0])
        self.assertIn("nothing stands between the period line and the first section",
                      self.errors(text.replace("\n## Headline", "\nHello.\n\n## Headline", 1))[0])
        self.assertTrue(any("a second title" in e for e in self.errors(text + "\n# Appendix\n")))
        # The file of one week does not pass under the name of another.
        self.assertTrue(self.errors(text, "reports/wbr-2027-01-04.md"))
        self.assertIn("is not a report path", self.errors(text, "reports/wbr-2026-12-29.md")[0])

    def test_sections_in_order_none_missing_none_added(self):
        text = filled()
        self.assertEqual(self.errors(text.replace("## Money\n\nNone.\n\n", "")), ["missing section: Money"])
        self.assertEqual(self.errors(text.replace("## Money", "## Cash")),
                         ["missing section: Money", "unknown section: Cash"])
        swapped = text.replace("## Money", "## X").replace("## Exceptions", "## Money").replace("## X", "## Exceptions")
        self.assertIn("out of order or doubled", self.errors(swapped)[0])
        self.assertIn("out of order or doubled", self.errors(text.replace("## Asks", "## Asks\n\nNone.\n\n## Asks"))[0])
        # A weekly review does not carry the sections of the month, and the month needs them.
        self.assertEqual(self.errors(text.replace("## Control note", "## P&L\n\nNone.\n\n## Control note")),
                         ["unknown section: P&L"])
        self.assertTrue(any(e.startswith("missing sections: P&L, Unit economics") for e in
                            self.errors(text.replace("# WBR 2026-12-28", "# MBR 2026-11")
                                        .replace("Week: 2026-12-21 to 2026-12-27.", "Month: 2026-11."), MBR)))

    def test_limits_and_characters(self):
        long = filled(Bottleneck="\n".join("Line." for _ in range(report.MAX_LINES["wbr"])))
        self.assertTrue(any("the limit is 120" in e for e in self.errors(long)))
        self.assertEqual(self.errors(filled("mbr", "2026-11", Bottleneck="\n".join("Line." for _ in range(150))), MBR), [])
        self.assertIn("a tab or a carriage return", self.errors(filled(Asks="a\tb"))[0])

    def test_the_pii_scan(self):
        text = filled(Asks="Write to someone@realcompany.io about the refund.")
        errors = report.validate(text, WBR, pii_scan=pii.scan)
        self.assertEqual(len(errors), 1)
        self.assertIn("the PII scan found a match (email)", errors[0])
        self.assertNotIn("realcompany", errors[0])


class CardCommandsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_repo(self.tmp.name, git_init=False)

    def tearDown(self):
        self.tmp.cleanup()

    def card(self, *args):
        return run_script(self.root, "card.sh", *args)

    def read(self, rel):
        with open(os.path.join(self.root, rel), encoding="utf-8") as f:
            return f.read()

    def test_report_new_writes_the_week(self):
        p = self.card("report-new", "2026-12-30")           # a Wednesday: the week's Monday is the 28th
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.splitlines(), ["wbr=%s week=2026-12-21..2026-12-27 state=wrote" % WBR, "mbr=none"])
        self.assertEqual(self.read(WBR), report.skeleton("wbr", "2026-12-28"))
        self.assertEqual(sorted(os.listdir(os.path.join(self.root, "reports"))), ["wbr-2026-12-28.md"])
        # A second call leaves the file as the session filled it.
        helpers.write(self.root, WBR, filled())
        p = self.card("report-new", "2026-12-28")
        self.assertEqual(p.stdout.splitlines()[0], "wbr=%s week=2026-12-21..2026-12-27 state=exists" % WBR)
        self.assertEqual(self.read(WBR), filled())

    def test_report_new_on_the_first_monday_writes_the_month_too(self):
        p = self.card("report-new", "2027-01-04")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.splitlines(), [
            "wbr=reports/wbr-2027-01-04.md week=2026-12-28..2027-01-03 state=wrote",
            "mbr=reports/mbr-2026-12.md month=2026-12 state=wrote"])
        self.assertEqual(self.read("reports/mbr-2026-12.md"), report.skeleton("mbr", "2026-12"))
        self.assertEqual(self.card("report-new", "2027-01-11").stdout.splitlines()[1], "mbr=none")
        self.assertEqual(self.card("report-new", "not-a-date").returncode, 2)

    def test_report_new_refuses_a_folder_that_is_a_link(self):
        os.makedirs(os.path.join(self.root, "drafts", "elsewhere"))
        os.symlink(os.path.join(self.root, "drafts", "elsewhere"), os.path.join(self.root, "reports"))
        p = self.card("report-new", "2026-12-28")
        self.assertEqual(p.returncode, 2)
        self.assertIn("reports/ is not a plain directory", p.stderr)
        self.assertEqual(os.listdir(os.path.join(self.root, "drafts", "elsewhere")), [])

    def test_report_check(self):
        self.card("report-new", "2026-12-28")
        p = self.card("report-check", WBR)
        self.assertEqual(p.returncode, 1)
        self.assertEqual(p.stdout.splitlines()[0], "invalid " + WBR)
        self.assertIn("  - line 5: section Headline is empty; write None. when nothing applies", p.stdout)
        helpers.write(self.root, LEDGER, "# 18\n")
        helpers.write(self.root, ".mkt/control-memory/12-budget-guardrail-state.md", "# 12\n")
        helpers.write(self.root, WBR, filled(
            Headline="Net revenue 120.00 USD, from `%s`." % LEDGER,
            Money="Paid spend 40 USD of the cap 100 USD, from `control/memory/12-budget-guardrail-state.md`."))
        p = self.card("report-check", WBR)
        self.assertEqual((p.returncode, p.stdout), (0, "ok %s\n" % WBR))
        # A file that is not there, a number with no source, and personal data.
        helpers.write(self.root, WBR, filled(
            Headline="Net revenue 120.00 USD, from `memory/18-ledger.md`.", Money="Paid spend 40 USD.",
            Asks="Call +1 415 555 0134."))
        p = self.card("report-check", WBR)
        self.assertEqual(p.returncode, 1)
        self.assertIn("line 7 names `memory/18-ledger.md`, which is not a file of this repository", p.stdout)
        self.assertIn("holds a number (40) and names no source file", p.stdout)
        self.assertIn("the PII scan found a match", p.stdout)
        self.assertNotIn("415", p.stdout)
        p = self.card("report-check", "reports/wbr-2026-12-21.md")
        self.assertEqual(p.returncode, 1)
        self.assertIn("cannot be read", p.stdout)

    def test_a_source_outside_the_repository_does_not_count(self):
        outside = os.path.join(self.tmp.name, "outside.md")
        with open(outside, "w") as f:
            f.write("x\n")
        helpers.write(self.root, WBR, filled(Headline="Net revenue 120 USD, from `../outside.md`."))
        p = self.card("report-check", WBR)
        self.assertEqual(p.returncode, 1)
        self.assertIn("names no source file", p.stdout)


class SenseSourceTest(unittest.TestCase):
    """Today's Sense report counts as a source while its pull request is open: the file is on the
    Sense branch, not on main and not in the review's own branch."""

    def test_the_sense_report_of_a_branch_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp, origin=True)
            sense = "drafts/sense/2026-12-28.md"
            helpers.git(root, "switch", "-q", "-c", "claude/sense/2026-12-28/report")
            helpers.write(root, sense, "| views | 1200 |\n")
            helpers.git(root, "add", "-A")
            helpers.git(root, "commit", "-q", "-m", "Sense 2026-12-28")
            helpers.git(root, "push", "-q", "origin", "claude/sense/2026-12-28/report")
            helpers.git(root, "switch", "-q", "-c", "claude/review/2026-12-28/report", "origin/main")
            helpers.git(root, "fetch", "-q", "origin")
            self.assertFalse(os.path.exists(os.path.join(root, sense)))
            helpers.write(root, WBR, filled(Funnel="Views 1200, from `%s`." % sense))
            p = run_script(root, "card.sh", "report-check", WBR)
            self.assertEqual((p.returncode, p.stdout), (0, "ok %s\n" % WBR), p.stderr)
            # Another date has no such branch, and another draft is never read from a branch.
            helpers.write(root, WBR, filled(Funnel="Views 1200, from `drafts/sense/2026-12-21.md`."))
            self.assertEqual(run_script(root, "card.sh", "report-check", WBR).returncode, 1)
            # main already holds the review: it is written once.
            helpers.git(root, "switch", "-q", "main")
            helpers.write(root, WBR, filled())
            helpers.git(root, "add", "-A")
            helpers.git(root, "commit", "-q", "-m", "WBR")
            helpers.git(root, "push", "-q", "origin", "main")
            helpers.git(root, "fetch", "-q", "origin")
            p = run_script(root, "card.sh", "report-new", "2026-12-28")
            self.assertEqual(p.returncode, 1)
            self.assertIn("%s is already on main; a review is written once" % WBR, p.stderr)


class NumberLinesTest(unittest.TestCase):
    """report.number_lines: the lines the number rule and the report check (section 27.3) are about."""

    def test_number_lines(self):
        path = "reports/wbr-2026-12-28.md"
        text = "\n".join([
            report.title("wbr", "2026-12-28"), "", report.period_line("wbr", "2026-12-28"), "",
            "## Headline", "", "Net revenue 120.00 USD, from `memory/18-revenue-ledger.md`.", "",
            "Refunds: not measured.", "", "Spend 40 USD.", "",
            "## Control note", "", report.control_note("wbr", "2026-12-28"), ""])
        self.assertEqual(report.number_lines(text, path), [
            (7, ["120.00"], ["memory/18-revenue-ledger.md"]), (11, ["40"], [])])
        self.assertIn("number_lines", report.__all__)
        # The validator reads the same lines: the one without a source is its only number finding.
        errors = [e for e in report.validate(text, path) if "holds a number" in e]
        self.assertEqual(len(errors), 1)
        self.assertTrue(errors[0].startswith("line 11 holds a number (40)"))


if __name__ == "__main__":
    unittest.main()
