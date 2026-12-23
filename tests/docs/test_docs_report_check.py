"""docs/CONTRACTS.md section 27.3 says what the code does: the two precheck rules for a business
review, the report job with its verdict file, and the control note on control-state (build package
2.5, COMPAT.md item 242).
"""

import json
import os
import re
import unittest

from tests.docs import docs_util as du

import control  # noqa: E402  (docs_util puts scripts/ on the path)
from control import precheck, report_note, verdict  # noqa: E402
from lib import pack  # noqa: E402

ROOT = du.ROOT


def section():
    text = du.read("docs/CONTRACTS.md")
    start = text.index("### 27.3 The report check and the control note\n")
    return text[start:text.index("\n## 28. Payments snapshot\n")]


class ReportCheckContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.body = section()
        cls.flat = re.sub(r"\s+", " ", cls.body)
        cls.workflow = du.read(".github/workflows/control-check.yml")

    def test_the_two_rules(self):
        rows = dict((r[0], r[1]) for r in du.table_rows(self.body) if r and r[0].startswith("`report-"))
        self.assertEqual(sorted(rows), ["`report-invalid`", "`report-scope`"])
        for rule in ("report-invalid", "report-scope"):
            self.assertEqual(precheck.RULES[rule][:2], (precheck.INTEGRITY, "block"))
        self.assertEqual(precheck.INTEGRITY, "measurement_integrity_auditor")
        self.assertIn("both by measurement_integrity_auditor, both a block before any model runs", self.flat)
        self.assertIn("at most %d per file" % precheck.MAX_REPORT_FINDINGS, rows["`report-invalid`"])
        self.assertIn("carries the label `%s`" % precheck.REPORT_LABEL, self.flat)
        self.assertIn("A source over %d KB is not copied" % (precheck.MAX_SOURCE_BYTES // 1024), self.flat)

    def test_the_verdict(self):
        self.assertIn("report", verdict.KINDS)
        rows = [r[0] for r in du.table_rows(self.body) if r and r[0].strip("`") in verdict.REPORT_STATUSES]
        self.assertEqual(rows, ["`%s`" % s for s in verdict.REPORT_STATUSES])
        self.assertIn("at most %d lines" % verdict.MAX_REPORT_LINES, self.flat)
        example = json.loads(self.body.split("```json\n", 1)[1].split("```", 1)[0].replace("<40 hex>", "a" * 40))
        ok, errors, _ = verdict.validate("report", example, {"pr": 12, "head_sha": "a" * 40,
                                                              "lines": [("wbr-2026-12-28", 7), ("wbr-2026-12-28", 27)]})
        self.assertTrue(ok, errors)
        self.assertIn("`.mkt/control/report.json`, the fifth verdict file of the pack's `control_files`", self.flat)
        self.assertEqual(pack.active().control_files[-1], ".mkt/control/report.json")
        self.assertEqual(len(pack.active().control_files), 5)
        self.assertEqual(pack.DEFAULTS["control_files"], list(pack.active().control_files))
        # Section 16.4 carries the short form, section 9 the hook's list.
        text = du.read("docs/CONTRACTS.md")
        self.assertIn("`report.json` (section 27.3): `{\"pr\": 12, \"head_sha\": \"<40 hex>\", \"lines\": [", text)
        self.assertIn("`.mkt/control/{control-check,premortem,sweep,scorecard,report}.json`", text)

    def test_the_note(self):
        self.assertEqual(report_note.FOLDER, "control/reports")
        self.assertEqual(report_note.note_path("wbr-2026-12-28"), "control/reports/wbr-2026-12-28.md")
        self.assertIn("as `control/reports/<id>.md` on `control-state`", self.flat)
        self.assertIn("message `%s: report note <id> PR <n>`" % report_note.WORKFLOW, self.flat)
        self.assertIn(report_note.WORKFLOW, control.WORKFLOWS)
        titles = ", ".join("`%s`" % t for _s, t, _x in report_note.STATUS_TITLES)
        self.assertIn("three tables in this order, %s" % titles, self.flat)
        self.assertIn("It never changes `control/check`.", self.flat)
        self.assertIn("no number in it is verified, and the job ends red", self.flat)
        readme = du.read("control-state-layout/control/reports/README.md")
        self.assertIn("`wbr-<YYYY-MM-DD>.md`", readme)
        self.assertIn("section 27.3", readme)

    def test_the_workflow(self):
        wf = self.workflow
        for needle in ("\n  report:\n    name: report\n    needs: precheck\n",
                       "needs.precheck.outputs.report == 'true'",
                       "          name: report\n          prompt: report-check\n"
                       "          vars-file: .mkt/control/report-vars.json\n",
                       "\n  report-note:\n    name: report-note\n    needs: [precheck, report]\n",
                       "report_note.py build --precheck .mkt/precheck/precheck.json",
                       "--bundle .mkt/precheck/report",
                       "run: python3 scripts/control/report_note.py write .mkt/report-note/notes.json",
                       '"+refs/heads/claude/sense/*:refs/remotes/origin/claude/sense/*"'):
            with self.subTest(needle=needle[:50]):
                self.assertIn(needle, wf)
        self.assertTrue(os.path.exists(du.path(".github/control/prompts/report-check.md")))
        # The model job holds no App token, and the note job no API key.
        report = wf.split("\n  report:\n", 1)[1].split("\n  report-note:\n", 1)[0]
        note = wf.split("\n  report-note:\n", 1)[1].split("\n  app-copy:\n", 1)[0]
        self.assertNotIn("MKT_CONTROL_APP", report)
        self.assertNotIn("ANTHROPIC_API_KEY", note)
        self.assertNotIn("control-model", note)
        for job in (report, note):
            self.assertIn("    environment: control\n", job)
            self.assertIn("needs.precheck.outputs.enabled == 'true'", job)
            self.assertIn("          ref: main\n", job)

    def test_the_table_of_workflows_and_the_rules(self):
        text = du.read("docs/CONTRACTS.md")
        self.assertIn("**`report`** → `report-note` for a pull request with a business review (section 27.3)", text)
        self.assertIn("the control note `control/reports/<id>.md` of a business review (section 27.3)", text)
        self.assertIn("`report-invalid` and `report-scope`, and after a precheck without a block the jobs `report` "
                      "and `report-note`", text)
        self.assertIn("R2 writer. `report_note.py write`", text)

    def test_the_agent_file_names_the_check_from_format_2(self):
        # New wording in an agent file waits for the design's agent file format (CONTRACTS.md section 19).
        import export_agents
        from lib import spec
        line = "control-check, on a pull request with a business review (label report)"
        lines = export_agents.CONTROL_WORKFLOWS_FORMAT_2["measurement_integrity_auditor"]
        self.assertTrue(any(l.startswith(line) for l in lines))
        text = du.read("agents-dormant/measurement_integrity_auditor.md")
        fmt = spec.agent_file_format(spec.load_spec(du.ROOT))
        self.assertEqual(line in text, fmt >= 2)

    def test_compat_item(self):
        secs, _ = du.sections(du.read("COMPAT.md"))
        items = [l for l in secs["3. Interpretations and deviations"].split("\n") if l.startswith("242. ")]
        self.assertEqual(len(items), 1)
        for needle in ("owner branch `owner/aw-2-5-report-check`", "build package 2.5", "27.3", "Twelve readings.",
                       "**Which pull request.**", "**A job of its own.**",
                       "**The note does not change `control/check`.**", "**No verdict.**", "**Known gaps.**",
                       "`report-invalid`", "`report-scope`"):
            with self.subTest(needle=needle):
                self.assertIn(needle, items[0])
        self.assertEqual(len(re.findall(r"\(([a-l])\) \*\*", items[0])), 12)


if __name__ == "__main__":
    unittest.main()
