"""COMPAT.md in the template sync: merged, not excluded. The product's file is the base and keeps
every line (its Day 0 results); the template's rows, numbered items, tables and sections the
product lacks are added by id, so a synced runbook never names a row the product's file lacks
(CI of 2026-10-19: "unknown rows: [69]" on a product synced from a newer template)."""

import os
import re
import unittest

from tests.phase5 import support
from tests.phase5.test_phase5_template_sync import BRANCH, SyncCase

import template_sync as ts  # noqa: E402  (support puts scripts/ on sys.path)

HEAD = "| # | Question | Where it is tested | Result | Evidence | Date |"
SEP = "| --- | --- | --- | --- | --- | --- |"
F_HEAD = "| # | Feature | Status | What depends on it | Fallback | Switch when |"
F_SEP = "| --- | --- | --- | --- | --- | --- |"
CAPS_HEAD = "| Shared item | Limit | Consequence | Control |"
CAPS_SEP = "| --- | --- | --- | --- |"

D1 = "| D1 | GitHub terms allow the machine account | Before Day 0, item 3 | | | |"
D2 = "| D2 | Names in use | Before Day 0 | | | |"
D3_BLANK = "| D3 | Claude Code version on your machine (`claude --version`) | Step 1 | | | |"
D3_FILLED = "| D3 | Claude Code version on your machine (`claude --version`) | Step 1 | 2.1.296 | `claude --version` | 2026-10-20 |"
D69 = "| D69 | On a personal repository, the merge box offers the bypass | Step 3, test B | | | |"
F1 = "| F1 | Routines | Research preview | Sense, Make, Retro | Actions cron | Routines fail |"
F2 = "| F2 | Routine API trigger | Research preview | Nothing | `workflow_dispatch` | Needed |"
F11 = "| F11 | Rulesets on a private repository | Needs a paid plan | The review rule | A public repository | Free plan |"


def compat(f_rows=(F1, F2), d_rows=(D1, D2, D3_BLANK), items=None, tail=None, caps=True):
    """A small COMPAT.md with the real file's shape: title and preamble, sections 1 to 4, the F
    and D tables, the text after the D table, numbered items with a sub-list and group intros."""
    if items is None:
        items = ["1. **Lock branch name** (CONTRACTS.md section 4). The lock is a branch.",
                 "2. **Facts that changed the design**:",
                 "   - The proxy does not restrict pushes.",
                 "   - `gh pr` gets HTTP 403.",
                 "",
                 "Control plane, Phase 1 week 2 (CONTRACTS.md section 16):",
                 "",
                 "3. **Model jobs run the CLI** (CONTRACTS.md 16.3). The CLI, not the action."]
    lines = ["# Compatibility record", "",
             "This file records what the department depends on.", "",
             "Sections: 1. Fallbacks. 2. Day 0 results. 3. Interpretations and deviations. 4. Shared caps.", "",
             "## 1. Fallbacks for preview features", "", "One fallback per feature.", "",
             F_HEAD, F_SEP] + list(f_rows) + ["",
             "## 2. Day 0 results", "", "Fill on Day 0. One row per question.", "",
             HEAD, SEP] + list(d_rows) + ["",
             "Rows D42 to D63 are filled when their phase runbook runs them.", "",
             "Re-tests:", "", "- none yet", "",
             "## 3. Interpretations and deviations", "",
             "Where this repository reads the roadmap differently. Each item names its source.", ""] + list(items) + [""]
    if caps:
        lines += ["## 4. Shared caps of the account", "", "Products are isolated by repository.", "",
                  CAPS_HEAD, CAPS_SEP,
                  "| Scheduled runs | 100 scheduled runs per hour | A runaway | The ceiling |",
                  "| Owner | You | Single point of failure | 72-hour rule |", "",
                  "This product's daily run ceiling: `MKT_DAILY_RUN_CEILING`."]
    if tail:
        lines += [""] + list(tail)
    return "\n".join(lines) + "\n"


def lines_of(text):
    return text.split("\n")


class RowsTest(unittest.TestCase):
    def test_a_filled_row_stays_and_a_new_row_comes_in_place(self):
        product = compat(d_rows=(D1, D2, D3_FILLED))
        template = compat(d_rows=(D1, D2, D3_BLANK, D69))
        merged, notes = ts.merge_compat(template, product)
        self.assertEqual(merged, product.replace(D3_FILLED + "\n", D3_FILLED + "\n" + D69 + "\n", 1))
        lines = lines_of(merged)
        self.assertEqual(lines[lines.index(D69) - 1], D3_FILLED)
        self.assertEqual(lines[lines.index(D69) + 1], "")
        self.assertNotIn(D3_BLANK, lines)
        self.assertTrue(any("1 row (D69)" in n for n in notes), notes)
        # A blank template cell is the product's to fill: no wording note for D3.
        self.assertFalse(any("wording differs" in n for n in notes), notes)

    def test_a_second_run_changes_nothing(self):
        product = compat(d_rows=(D1, D2, D3_FILLED))
        template = compat(f_rows=(F1, F2, F11), d_rows=(D1, D2, D3_BLANK, D69),
                          items=None, tail=["## 5. Re-test log", "", "| # | Drill | Date |", "| --- | --- | --- |",
                                            "| R1 | Kill row | 2026-10-20 |"])
        merged, _notes = ts.merge_compat(template, product)
        again, notes = ts.merge_compat(template, merged)
        self.assertEqual(again, merged)
        self.assertFalse(any("new entries" in n for n in notes), notes)
        self.assertEqual(ts.merge_compat(template, template), (template, []))

    def test_rows_keep_the_template_order_and_another_table_gets_its_own(self):
        d4 = "| D4 | Hooks run in a routine | Step 1 | | | |"
        product = compat(f_rows=(F1,), d_rows=(D1, D3_FILLED))
        template = compat(f_rows=(F1, F2, F11), d_rows=(D1, D2, D3_BLANK, d4))
        merged, notes = ts.merge_compat(template, product)
        lines = lines_of(merged)
        self.assertEqual(lines[lines.index(F1):lines.index(F1) + 3], [F1, F2, F11])
        self.assertEqual(lines[lines.index(D1):lines.index(D1) + 4], [D1, D2, D3_FILLED, d4])
        self.assertTrue(any("4 rows (F2, F11, D2, D4)" in n for n in notes), notes)

    def test_a_template_row_the_product_has_keeps_the_products_text(self):
        reworded = D2.replace("Names in use", "Names in use, and the App's slug")
        product = compat(d_rows=(D1, D2, D3_FILLED))
        template = compat(d_rows=(D1, reworded, D3_BLANK, D69))
        merged, notes = ts.merge_compat(template, product)
        self.assertIn(D2, lines_of(merged))
        self.assertNotIn(reworded, merged)
        self.assertIn("COMPAT.md: 1 row keeps this product's text; the template's wording differs (D2)", notes)

    def test_rows_only_the_product_has_are_kept(self):
        d70 = "| D70 | A product-local question | Week 3 | yes | run 12 | 2026-11-01 |"
        f12 = "| F12 | A product fallback | Unverified | Nothing | None | Never |"
        product = compat(f_rows=(F1, F2, f12), d_rows=(D1, D2, D3_FILLED, d70))
        template = compat(d_rows=(D1, D2, D3_BLANK, D69))
        merged, _notes = ts.merge_compat(template, product)
        lines = lines_of(merged)
        for row in (d70, f12, D3_FILLED):
            self.assertIn(row, lines)
        # D69 comes after D3, the row that precedes it in the template; D70 stays where it was.
        self.assertEqual(lines[lines.index(D1):lines.index(D1) + 5], [D1, D2, D3_FILLED, D69, d70])

    def test_a_row_without_an_id_only_the_template_has_is_named_not_copied(self):
        # Regression, 2026-10-20: section 4 of the template gained a shared-item row (rows there
        # have no id), and the sync to an older product dropped it without a word.
        product = compat()
        row = "| Cloudflare account | Account-wide token | Cross-reads | One account per product |"
        template = product.replace("| Owner | You |", row + "\n| Owner | You |", 1)
        merged, notes = ts.merge_compat(template, product)
        self.assertEqual(merged, product)
        line = lines_of(template).index(row) + 1
        self.assertIn("COMPAT.md: 1 table row without an id is only in the template (template line %d), never "
                      "copied: add it by hand if it applies to this product" % line, notes)
        self.assertNotIn("Cloudflare", " ".join(notes))
        # A row whose first cell the product has (its own wording of the other cells) is not named.
        edited = product.replace("| A runaway | The ceiling |", "| A runaway loop | Our ceiling |", 1)
        _merged, notes = ts.merge_compat(product, edited)
        self.assertFalse([n for n in notes if "without an id" in n], notes)

    def test_the_product_file_is_never_rewritten(self):
        product = compat(d_rows=(D1, D2, D3_FILLED)).replace("One row per question.", "One row per question (ours).")
        template = compat(f_rows=(F1, F2, F11), d_rows=(D1, D2, D3_BLANK, D69))
        merged, _notes = ts.merge_compat(template, product)
        rest = iter(lines_of(merged))
        self.assertTrue(all(ln in rest for ln in lines_of(product)), "a product line changed or moved")
        self.assertEqual(len(lines_of(merged)), len(lines_of(product)) + 2)


class ItemsSectionsTablesTest(unittest.TestCase):
    def test_a_new_numbered_item_with_its_group_intro(self):
        product = compat()
        items = ["1. **Lock branch name** (CONTRACTS.md section 4). The lock is a branch.",
                 "2. **Facts that changed the design**:",
                 "   - The proxy does not restrict pushes.",
                 "   - `gh pr` gets HTTP 403.",
                 "",
                 "Control plane, Phase 1 week 2 (CONTRACTS.md section 16):",
                 "",
                 "3. **Model jobs run the CLI** (CONTRACTS.md 16.3). The CLI, not the action.",
                 "4. **Workflows on `pull_request_target`** (CONTRACTS.md 16.1). From main.",
                 "",
                 "The machine account login, 2026-10-19 (CONTRACTS.md 16.2):",
                 "",
                 "5. **`MKT_BOT_LOGIN` has no default** (CONTRACTS.md 16.2). Required.",
                 "   A second paragraph of item 5."]
        template = compat(items=items)
        merged, notes = ts.merge_compat(template, product)
        self.assertEqual(merged, template)
        self.assertTrue(any("2 numbered items (4, 5)" in n for n in notes), notes)
        self.assertEqual(ts.merge_compat(template, merged), (merged, []))

    def test_a_new_item_goes_in_numeric_order(self):
        items = ["1. One.", "2. Two.", "3. Three."]
        product = compat(items=["1. One.", "3. Three, as this product reads it."])
        template = compat(items=items)
        merged, notes = ts.merge_compat(template, product)
        lines = lines_of(merged)
        i = lines.index("1. One.")
        self.assertEqual(lines[i:i + 3], ["1. One.", "2. Two.", "3. Three, as this product reads it."])
        self.assertIn("COMPAT.md: 1 numbered item keeps this product's text; the template's wording differs (3)",
                      notes)

    def test_continuation_lines_belong_to_their_item(self):
        doc = ts._CompatDoc(compat(), "the test")
        items = doc.by_key[ts.INTERPRETATIONS]["by_n"]
        self.assertEqual(sorted(items), [1, 2, 3])
        self.assertEqual(doc.lines[items[2]["last"]], "   - `gh pr` gets HTTP 403.")
        self.assertEqual(items[3]["first"], items[3]["last"])

    def test_a_section_only_the_template_has(self):
        section = ["## 5. Re-test log", "", "One line per re-test.", "",
                   "| # | Drill | Date |", "| --- | --- | --- |", "| R1 | Kill row | 2026-10-20 |"]
        product = compat(d_rows=(D1, D2, D3_FILLED))
        template = compat(tail=section)
        merged, notes = ts.merge_compat(template, product)
        self.assertEqual(merged, product.rstrip("\n") + "\n\n" + "\n".join(section) + "\n")
        self.assertTrue(any("1 row (R1)" in n and "1 section" in n for n in notes), notes)
        # A renumbered section is the same section: matched by its heading without the number.
        renumbered = template.replace("## 2. Day 0 results", "## 7. Day 0 results")
        self.assertEqual(ts.merge_compat(renumbered, merged)[0], merged)

    def test_a_table_only_the_template_has(self):
        product = compat(d_rows=(D1, D2, D3_FILLED))
        table = ["", "| # | Re-test | Date |", "| --- | --- | --- |", "| R1 | D4 after 2.1.300 | 2026-11-02 |"]
        template = compat().replace("| D3 | Claude Code version on your machine (`claude --version`) | Step 1 | | | |\n",
                                    D3_BLANK + "\n" + "\n".join(table) + "\n", 1)
        merged, notes = ts.merge_compat(template, product)
        lines = lines_of(merged)
        i = lines.index(D3_FILLED)
        self.assertEqual(lines[i + 1:i + 5], table)
        self.assertTrue(any("1 row (R1)" in n and "1 table" in n for n in notes), notes)
        self.assertEqual(ts.merge_compat(template, merged)[0], merged)

    def test_a_new_table_in_a_section_without_tables_goes_at_its_end(self):
        product = compat(caps=False, tail=["## 4. Shared caps of the account", "", "Products are isolated."])
        template = compat()
        merged, _notes = ts.merge_compat(template, product)
        self.assertTrue(merged.endswith("Products are isolated.\n\n" + CAPS_HEAD + "\n" + CAPS_SEP + "\n"
                                        "| Scheduled runs | 100 scheduled runs per hour | A runaway | The ceiling |\n"
                                        "| Owner | You | Single point of failure | 72-hour rule |\n"), merged[-400:])


class RefusalTest(unittest.TestCase):
    def assertRefused(self, template, product, needle):
        with self.assertRaises(ts.MergeError) as cm:
            ts.merge_compat(template, product)
        self.assertIn(needle, str(cm.exception))
        self.assertTrue(str(cm.exception).startswith("COMPAT.md"))

    def test_a_repeated_row_id(self):
        self.assertRefused(compat(), compat(d_rows=(D1, D2, D3_FILLED, D3_BLANK)), "a second row D3")
        self.assertRefused(compat(d_rows=(D1, D1)), compat(), "in the template")

    def test_a_repeated_item_number(self):
        self.assertRefused(compat(), compat(items=["1. One.", "1. One again."]), "a second item 1")

    def test_a_table_line_outside_a_table(self):
        broken = compat().replace(D2 + "\n", D2 + "\n\n", 1)
        self.assertRefused(compat(), broken, "a table line outside a table")
        self.assertRefused(compat(), compat().replace(SEP + "\n", "", 1), "a table line outside a table")

    def test_a_repeated_section_and_an_open_fence(self):
        self.assertRefused(compat(), compat(tail=["## 2. Day 0 results", "", "Again."]), "a second section")
        self.assertRefused(compat(), compat(tail=["```", "| D99 | x |"]), "a code fence that never closes")

    def test_a_changed_header_whose_rows_the_product_has(self):
        template = compat(d_rows=(D1, D2, D3_BLANK, D69)).replace(HEAD, HEAD.replace("Evidence", "Evidence link"))
        self.assertRefused(template, compat(), "under another header")
        renamed = compat().replace("## 2. Day 0 results", "## 2. Day 0 and later results")
        self.assertRefused(renamed, compat(), "under another heading")

    def test_a_new_row_with_the_wrong_cell_count(self):
        self.assertRefused(compat(d_rows=(D1, D2, D3_BLANK, "| D69 | Short | row |")), compat(), "cells")

    def test_text_without_sections_merges_to_itself(self):
        self.assertEqual(ts.merge_compat("# Compatibility record v2\n", "# Compatibility record\n\nD1 filled.\n"),
                         ("# Compatibility record\n\nD1 filled.\n", []))


class RealFileTest(unittest.TestCase):
    """The template's own COMPAT.md: it parses, merges with itself to itself, and a product that
    lacks its newest rows and items gets them back exactly as the template has them."""

    def setUp(self):
        self.real = support.read("COMPAT.md")

    def test_the_real_file_merges_with_itself(self):
        self.assertEqual(ts.merge_compat(self.real, self.real), (self.real, []))
        doc = ts._CompatDoc(self.real, "the template")
        self.assertIn("D1", doc.rows)
        self.assertIn("F1", doc.rows)
        self.assertGreaterEqual(len(doc.by_key[ts.INTERPRETATIONS]["items"]), 10)

    def test_an_older_product_gets_the_newest_rows_and_items(self):
        lines = lines_of(self.real)
        d_ids = sorted(int(r[1:]) for r in ts._CompatDoc(self.real, "t").rows if r.startswith("D"))
        newest = "| D%d |" % d_ids[-1]
        f_ids = sorted(int(r[1:]) for r in ts._CompatDoc(self.real, "t").rows if r.startswith("F"))
        newest_f = "| F%d |" % f_ids[-1]
        filled = [ln for ln in lines if ln.startswith("| D1 |")][0]
        product_lines = [ln for ln in lines if not ln.startswith((newest, newest_f))]
        d1 = filled.split("|")
        d1[4], d1[5], d1[6] = " Yes ", " a link ", " 2026-10-20 "
        product_lines = ["|".join(d1) if ln == filled else ln for ln in product_lines]
        # Drop the last group of items with its intro paragraph.
        sec4 = [i for i, ln in enumerate(product_lines) if ln.startswith("## 4. ")][0]
        intro = max(i for i in range(sec4) if product_lines[i].strip() and not re.match(r"^\d+\. ", product_lines[i])
                    and not product_lines[i].startswith(" ") and i > 0 and not product_lines[i - 1].strip())
        product_lines = product_lines[:intro - 1] + product_lines[sec4 - 1:]
        product = "\n".join(product_lines)
        merged, notes = ts.merge_compat(self.real, product)
        self.assertEqual(merged, self.real.replace(filled, "|".join(d1), 1))
        self.assertTrue(any(newest.strip("| ") in n for n in notes), notes)
        # What the docs test asks of a product: rows D1..Dn, consecutive.
        d_rows = [r for r in ts._CompatDoc(merged, "m").rows if r.startswith("D")]
        self.assertEqual(sorted(int(r[1:]) for r in d_rows), list(range(1, d_ids[-1] + 1)))


class SyncCompatTest(SyncCase):
    """End to end: the template's new D69 row reaches the product's branch; the product's filled
    rows stay; the dry run lists COMPAT.md under merged with the count of rows added."""

    def setUp(self):
        SyncCase.setUp(self)
        self.write(self.tpl, "COMPAT.md", compat())
        self.commit_all(self.tpl, "template: compat")
        self.git(self.prod, "fetch", "-q", "template")
        self.product_compat = compat(d_rows=(D1, D2, D3_FILLED))
        self.write(self.prod, "COMPAT.md", self.product_compat)
        self.commit_all(self.prod, "product: day 0 results")
        self.git(self.prod, "push", "-q", "origin", "main")
        self.git(self.prod, "fetch", "-q", "origin")

    def test_classified_as_merged(self):
        self.assertEqual(ts.classify("COMPAT.md"), "merged")
        self.assertIn("COMPAT.md", ts.MERGED_FILES)
        self.assertNotIn("COMPAT.md", ts.EXCLUDED_FILES)

    def test_plan_sync_merges_the_new_row(self):
        self.template_change(edits={"COMPAT.md": compat(d_rows=(D1, D2, D3_BLANK, D69))})
        source = ts.Source(self.prod, "template/main")
        plan = ts.plan_sync(self.prod, source)
        merged = dict((p, d) for p, _m, d in plan["merged"])
        self.assertEqual(sorted(merged), ["COMPAT.md"])
        self.assertEqual(merged["COMPAT.md"].decode("utf-8"),
                         self.product_compat.replace(D3_FILLED + "\n", D3_FILLED + "\n" + D69 + "\n"))
        self.assertEqual(plan["merged_info"]["COMPAT.md"], "1 row added: D69")
        self.assertNotIn("COMPAT.md", plan["excluded"])

    def test_dry_run_and_branch(self):
        self.template_change(edits={"COMPAT.md": compat(d_rows=(D1, D2, D3_BLANK, D69))})
        code, out, err = self.sync("--dry-run")
        self.assertEqual(code, 0, out + err)
        self.assertRegex(out, r"  merged \(1\):\n    COMPAT\.md \(1 row added: D69\)")
        self.assertIn("COMPAT.md has new rows from the template (D69)", out)
        self.assertNotIn("not synced, product-owned, 1 file differ", out)
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.changed("main", BRANCH), ["COMPAT.md"])
        text = self.show(BRANCH, "COMPAT.md") + "\n"
        self.assertIn(D3_FILLED + "\n" + D69 + "\n", text)
        self.assertIn("merged: COMPAT.md", self.git(self.prod, "log", "-1", "--format=%B", BRANCH))
        # After the merge the next dry run against the same template says no change.
        self.git(self.prod, "checkout", "-q", "main")
        self.git(self.prod, "merge", "-q", "--ff-only", BRANCH)
        self.git(self.prod, "push", "-q", "origin", "main")
        self.git(self.prod, "fetch", "-q", "origin")
        code, out, err = self.sync("--dry-run", "--date", "2026-11-03")
        self.assertEqual(code, 0, out + err)
        self.assertIn("template_sync: no change", out)

    def test_an_unreadable_product_file_stops_the_sync(self):
        self.write(self.prod, "COMPAT.md", compat(d_rows=(D1, D1)))
        self.commit_all(self.prod, "broken")
        self.git(self.prod, "push", "-q", "origin", "main")
        self.git(self.prod, "fetch", "-q", "origin")
        self.template_change(edits={"COMPAT.md": compat(d_rows=(D1, D2, D3_BLANK, D69))})
        code, out, err = self.sync()
        self.assertEqual(code, 2, out + err)
        self.assertIn("cannot merge: COMPAT.md in this product", err)
        self.assertNotIn("refs/heads/" + BRANCH, self.refs(self.prod))


if __name__ == "__main__":
    unittest.main()
