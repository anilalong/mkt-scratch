"""docs/decisions/autonomous-workforce.md records the 14 design decisions of the autonomous workforce
(build package 0.1, COMPAT.md item 235).

- the status line carries the date and says that all 14 recommendations are accepted;
- the decisions table holds exactly the 14 design rows of the design's table (1 to 6, 8 to 12, 15 to 17),
  each with an answer and the date 2026-12-21;
- rows 7, 13 and 14 are product questions for the intake and sit in their own table;
- every decision on record that the design changes names a file that exists, and the rule it quotes is
  still in that file (the note changes no rule);
- the note names no product and no vendor.
"""

import os
import re
import unittest

from tests.docs import docs_util as du

NOTE = "docs/decisions/autonomous-workforce.md"
DECIDED = "2026-12-21"
DESIGN_ROWS = [1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12, 15, 16, 17]
PRODUCT_ROWS = [7, 13, 14]
RELEASES = {"R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9"}

SEC_DECISIONS = "The 14 design decisions"
SEC_PRODUCT = "Product questions, not design decisions"
SEC_ON_RECORD = "Decisions on record that these change"
SECTIONS = (
    "The problem",
    SEC_DECISIONS,
    SEC_PRODUCT,
    SEC_ON_RECORD,
    "What these decisions do not change",
    "What is needed from you",
)


def numbered_rows(body):
    return [r for r in du.table_rows(body) if r and re.match(r"^\d+$", r[0])]


class DecisionNoteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = du.read(NOTE)
        cls.secs, cls.order = du.sections(cls.text)

    def test_title_status_and_sections(self):
        self.assertTrue(self.text.startswith("# Decisions: the autonomous workforce (releases R2 to R9)\n"))
        self.assertIn("Status: decided %s: the recommendation of all 14 design decisions is accepted." % DECIDED,
                      self.text)
        self.assertEqual(tuple(self.order), SECTIONS)

    def test_the_14_design_decisions(self):
        rows = numbered_rows(self.secs[SEC_DECISIONS])
        self.assertEqual([int(r[0]) for r in rows], DESIGN_ROWS)
        self.assertEqual(len(rows), 14)
        for row in rows:
            with self.subTest(decision=row[0]):
                self.assertEqual(len(row), 5)
                number, decision, answer, decided, needed_by = row
                self.assertTrue(decision)
                self.assertTrue(answer)
                self.assertEqual(decided, DECIDED)
                releases = set(re.findall(r"R\d+", needed_by))
                self.assertTrue(releases and releases <= RELEASES, needed_by)

    def test_product_questions_are_not_design_decisions(self):
        rows = numbered_rows(self.secs[SEC_PRODUCT])
        self.assertEqual([int(r[0]) for r in rows], PRODUCT_ROWS)
        for row in rows:
            with self.subTest(question=row[0]):
                self.assertIn("intake", row[2])
                self.assertEqual(row[3], "Product setup")
        self.assertEqual(sorted(DESIGN_ROWS + PRODUCT_ROWS), list(range(1, 18)))

    def test_decisions_on_record_are_still_in_their_files(self):
        body = self.secs[SEC_ON_RECORD]
        rows = [r for r in du.table_rows(body) if r and r[0] != "Decision on record"]
        self.assertEqual(len(rows), 4)
        cited = set()
        for row in rows:
            self.assertEqual(len(row), 5)
            for n in re.findall(r"\d+", row[3]):
                self.assertIn(int(n), DESIGN_ROWS)
                cited.add(int(n))
        self.assertEqual(cited, {1, 4, 5, 6, 8, 10})
        # The note changes no rule: each rule it names is still where it says.
        self.assertIn("An unread merge is not an approval", du.read("docs/roadmap.md"))
        human = du.table_rows(du.read("policy/always-human.md"))
        by_item = dict((r[0], r[1]) for r in human if r and re.match(r"^\d+$", r[0]))
        self.assertIn("claims", by_item["10"])
        self.assertIn("promotions", by_item["13"])
        self.assertIn("tracking changes", by_item["15"])
        guardrails = du.read("guardrails.yaml")
        self.assertRegex(guardrails, r'- id: g28\n\s+signal: "Human availability"\n\s+trigger: "No human action for 72 hours"')
        for rel in ("docs/roadmap.md", "policy/always-human.md", "guardrails.yaml"):
            with self.subTest(file=rel):
                self.assertIn("`%s`" % rel, body)
                self.assertTrue(os.path.isfile(du.path(rel)))

    def test_no_product_and_no_vendor(self):
        low = self.text.lower()
        for word in ("unplugpdf", "stripe", "paddle", "lemon", "shopify", "hubspot", "salesforce"):
            with self.subTest(word=word):
                self.assertNotIn(word, low)

    def test_the_note_links_to_no_file(self):
        # The design is a Claude Doc outside the repository (COMPAT.md item 235, reading b).
        self.assertEqual(du.links(self.text), [])

    def test_compat_item(self):
        secs, _ = du.sections(du.read("COMPAT.md"))
        items = [l for l in secs["3. Interpretations and deviations"].split("\n") if l.startswith("235. ")]
        self.assertEqual(len(items), 1)
        for needle in ("owner branch `owner/aw-0-1-decisions`", "build package 0.1", "`%s`" % NOTE,
                       "1 to 6, 8 to 12 and 15 to 17", "rows 7, 13 and 14", "The note changes no rule",
                       "`tests/docs/test_docs_decisions.py`"):
            with self.subTest(needle=needle):
                self.assertIn(needle, items[0])


if __name__ == "__main__":
    unittest.main()
