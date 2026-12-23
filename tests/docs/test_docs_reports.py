"""docs/CONTRACTS.md section 27.2 says what the code does: the form of a business review
(scripts/lib/report.py), the routine, the path class, the check rules and the heartbeat row
(build package 2.4, COMPAT.md item 241).
"""

import importlib.util
import os
import re
import unittest

from tests.docs import docs_util as du

from lib import miniyaml, pack, paths, report  # noqa: E402  (docs_util puts scripts/ on the path)
from lib import ghapi_policy  # noqa: E402

ROOT = du.ROOT


def section():
    text = du.read("docs/CONTRACTS.md")
    start = text.index("### 27.2 The weekly and the monthly business review\n")
    return text[start:text.index("\n### 27.3 The report check and the control note\n")]


def protected_paths():
    spec_ = importlib.util.spec_from_file_location("protected_paths_27", os.path.join(ROOT, "scripts", "checks",
                                                                                      "protected-paths.py"))
    mod = importlib.util.module_from_spec(spec_)
    spec_.loader.exec_module(mod)
    return mod


class ReportsContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.body = section()
        cls.flat = re.sub(r"\s+", " ", cls.body)

    def test_the_routine(self):
        routine = [r for r in pack.active().routines if r["name"] == "review"][0]
        self.assertIn("prompt `%s`, schedule `%s`" % (routine["prompt"], routine["schedule"]), self.flat)
        self.assertIn("main role `%s`" % routine["main_role"], self.flat)
        self.assertIn("`paths.REVIEW_STAGE` (`%s`)" % " ".join(paths.REVIEW_STAGE), self.flat)
        self.assertEqual([r["name"] for r in pack.active().routines if r["lock"]],
                         ["sense", "make", "plan", "review", "retro", "smoke"])
        self.assertIn("nothing in the template starts it", self.flat)

    def test_the_sections(self):
        rows = [r for r in du.table_rows(self.body) if r and r[0].isdigit()]
        self.assertEqual([r[1] for r in rows], ["`%s`" % s for s in report.WBR_SECTIONS])
        self.assertEqual([int(r[0]) for r in rows], list(range(1, 11)))
        added = ", ".join("`%s`" % s for s in report.MBR_ADDED[:-1]) + " and `%s`" % report.MBR_ADDED[-1]
        self.assertIn("holds sections 1 to 9 for the month, then %s, then `Control note`: %d sections"
                      % (added, len(report.MBR_SECTIONS)), self.flat)
        self.assertIn("at most %d lines and the monthly one %d" % (report.MAX_LINES["wbr"], report.MAX_LINES["mbr"]),
                      self.flat)
        self.assertIn("holds `%s`" % report.NONE, self.flat)
        self.assertIn("the line says `%s`, never 0" % report.NOT_MEASURED, self.flat)

    def test_the_examples_are_what_the_code_writes(self):
        self.assertIn("(`%s` or `%s`)" % (report.title("wbr", "2026-12-28"), report.title("mbr", "2026-11")),
                      self.flat)
        self.assertIn("(`%s` or `%s`)" % (report.period_line("wbr", "2026-12-28"), report.period_line("mbr", "2026-11")),
                      self.flat)
        blocks = du.fenced_blocks(self.body)
        self.assertEqual([b.strip() for b in blocks], [report.control_note("wbr", "2026-12-28")])
        for token in ("120", "1,200.50", "$40", "12%", "3/5", "10x", "7d"):
            with self.subTest(number=token):
                self.assertIn("`%s`" % token, self.flat)
                self.assertEqual(report.number_tokens("x %s y" % token), [token])
        for token in ("B-2026w43-01", "g28", "T2", "D7", "#12"):
            with self.subTest(not_a_number=token):
                self.assertIn("`%s`" % token, self.flat)
                self.assertEqual(report.number_tokens("x %s y" % token), [])

    def test_the_check_rules(self):
        mod = protected_paths()
        rows = dict((r[0], r[1]) for r in du.table_rows(self.body) if r and r[0].startswith("`report-"))
        self.assertEqual(sorted(rows), sorted("`%s`" % k for k in mod.RULES if k.startswith("report-")))
        self.assertEqual(len(rows), 4)
        self.assertEqual(mod.REPORT_LABEL, "report")
        self.assertIn("report", ghapi_policy.DOER_LABELS)
        self.assertIn("report", pack.active().doer_labels)
        self.assertEqual(paths.classify("reports/wbr-2026-12-28.md"), "report")
        self.assertEqual(paths.classify("reports/notes.md"), "owner")
        self.assertIn("every other path under `reports/` is owner-only", self.flat)
        contract = du.read("docs/CONTRACTS.md")
        self.assertIn("| `reports/wbr-<YYYY-MM-DD>.md`, `reports/mbr-<YYYY-MM>.md` (section 27.2) |", contract)
        self.assertIn("`duplicate`, `report` and `directive`, and only through", contract)

    def test_the_heartbeat_row(self):
        rows = miniyaml.loads(du.read("guardrails.yaml"))["expected"]
        row = [r for r in rows if r["name"] == "review"]
        self.assertEqual(row, [{"name": "review", "branch_prefix": "claude/review/", "days": "mon",
                                "expected_by_local": "10:00", "switch": "MKT_REVIEW_ENABLED"}])
        self.assertEqual([r["name"] for r in rows if "switch" in r], ["review", "plan"])
        self.assertIn("(branch prefix `claude/review/`, `days: mon`, `expected_by_local: \"10:00\"`) with the key "
                      "`switch: MKT_REVIEW_ENABLED`", self.flat)
        self.assertIn("counts only while that repository variable is exactly `true`", self.flat)
        self.assertIn("| `MKT_REVIEW_ENABLED` | variable, no default;", du.read("docs/CONTRACTS.md"))

    def test_the_runbook(self):
        text = du.read("runbooks/reports.md")
        for needle in ("`Run /make review`", "`17 8 * * 1`", "`MKT_REVIEW_ENABLED` to `true`",
                       "`page: missing run review <date>`", "`report-rewrite`", "`not measured`",
                       "`BUILD ALERT E3`", "section 27.2", "section 27.3", "`report-invalid`", "`report-scope`",
                       "| Disagreements |", "| Not verified |", "| Verified |",
                       "never turns `control/check` red or green"):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)
        self.assertIn("[reports.md](reports.md)", du.read("runbooks/README.md"))
        self.assertIn("`reports/`", du.read("CLAUDE.md"))

    def test_the_sync_leaves_reports_alone(self):
        import template_sync as ts
        self.assertIn("reports/", ts.EXCLUDED_DIRS)
        self.assertEqual(ts.classify("reports/wbr-2026-12-28.md"), "excluded")
        self.assertFalse(os.path.exists(du.path("reports")), "the template ships no report")

    def test_compat_item(self):
        secs, _ = du.sections(du.read("COMPAT.md"))
        items = [l for l in secs["3. Interpretations and deviations"].split("\n") if l.startswith("241. ")]
        self.assertEqual(len(items), 1)
        for needle in ("owner branch `owner/aw-2-4-review`", "build package 2.4", "sections 3, 4, 11 and 27.2",
                       "**The headings carry no numbers.**", "**What a number is.**", "**What a source is.**",
                       "**Switched off by default.**", "`switch: MKT_REVIEW_ENABLED`", "`report-rewrite`",
                       "**Known gaps.**", "`report.MAX_LINES`"):
            with self.subTest(needle=needle):
                self.assertIn(needle, items[0])


if __name__ == "__main__":
    unittest.main()
