"""The two merged files of the template sync: guardrails.yaml keeps the product's values, CLAUDE.md
keeps the product's first paragraph. On the template's real files."""

import re
import unittest

from tests.phase5 import support  # noqa: F401  (puts scripts/ on sys.path)

import fill_guardrails  # noqa: E402
import route  # noqa: E402
import template_sync as ts  # noqa: E402
from lib import miniyaml  # noqa: E402
from tests.repo_state import seed_read  # noqa: E402

# The template's copies (the seed): a product's own files hold its values.
GUARD = seed_read("guardrails.yaml")
CLAUDE = seed_read("CLAUDE.md")
ACTIVE = ("g01", "g02", "g03", "g04", "g05")


def set_row_key(text, rid, key, value):
    out, cur = [], None
    for ln in text.split("\n"):
        m = re.match(r"^  - id: (g\d+)$", ln)
        if m:
            cur = m.group(1)
        if cur == rid and ln.startswith("    %s:" % key):
            ln = "    %s: %s" % (key, value)
        out.append(ln)
    return "\n".join(out)


def product_guardrails():
    """What a product holds by Phase 4: thresholds from the caps, five rows active, the heartbeat
    times, the stop rule's Make days, one router value."""
    text, _changes = fill_guardrails.apply(GUARD, fill_guardrails.plan_rows(1500, 400))
    for rid in ACTIVE:
        text = set_row_key(text, rid, "active", "yes")
    text = text.replace('t2_spend_per_day: ""', 't2_spend_per_day: "75"', 1)
    text = text.replace("  - name: sense\n    branch_prefix: claude/sense/\n    days: mon\n    expected_by_local: \"\"",
                        "  - name: sense\n    branch_prefix: claude/sense/\n    days: mon\n    expected_by_local: \"07:30\"")
    text = text.replace("    days: mon-fri\n    expected_by_local: \"\"", "    days: mon,wed,fri\n    expected_by_local: \"07:30\"")
    text = text.replace("  - name: retro\n    branch_prefix: claude/retro/\n    days: fri\n    expected_by_local: \"\"",
                        "  - name: retro\n    branch_prefix: claude/retro/\n    days: fri\n    expected_by_utc: \"05:30\"")
    return text


NEW_ROW = ("  - id: g30\n    signal: \"Lane actions per day\"\n    trigger: \"> 10 actions\"\n    action: \"Page\"\n"
           "    owner: \"human\"\n    executor: \"human\"\n    kind: numeric\n    active: no\n    threshold: \"\"\n"
           "    sla: \"1 hour\"\n")


def template_v2(new_row=True):
    """The template a month later: reworded trigger, a new key on one row, a new comment, a new
    expected row and, optionally, a 30th row."""
    text = GUARD.replace('trigger: "> 120% of daily cap"', 'trigger: "> 125% of daily cap"', 1)
    text = text.replace("# Router thresholds for scripts/route.sh.", "# Router thresholds for scripts/route.sh (v2).", 1)
    text = text.replace('    sla: "15 minutes"\n  - id: g02', '    sla: "15 minutes"\n    unit: "USD"\n  - id: g02', 1)
    if new_row:
        text = text.replace('    sla: "5 minutes"\n', '    sla: "5 minutes"\n' + NEW_ROW, 1)
    return text.rstrip("\n") + "\n  - name: weekly\n    branch_prefix: claude/weekly/\n    days: mon\n    expected_by_local: \"\"\n"


def rows(text):
    return dict((r["id"], r) for r in miniyaml.loads(text)["rows"])


def expected(text):
    return dict((r["name"], r) for r in miniyaml.loads(text)["expected"])


class GuardrailsMergeTest(unittest.TestCase):
    def setUp(self):
        self.product = product_guardrails()
        self.template = template_v2()
        self.merged, self.notes = ts.merge_guardrails(self.template, self.product)

    def test_rows_keep_the_products_threshold_and_active(self):
        m, p, t = rows(self.merged), rows(self.product), rows(self.template)
        self.assertEqual(list(m), list(t))
        for rid in t:
            with self.subTest(row=rid):
                for key in t[rid]:
                    want = p[rid][key] if (rid in p and key in ts.ROW_KEYS) else t[rid][key]
                    self.assertEqual(m[rid][key], want, key)
        self.assertEqual(m["g03"]["threshold"], "59.21")
        self.assertEqual(m["g04"]["threshold"], "1350.00")
        self.assertEqual(m["g01"]["threshold"], fill_guardrails.NEEDS_CPA)
        self.assertEqual(m["g05"]["active"], "yes")
        self.assertEqual(m["g03"]["trigger"], "> 125% of daily cap")
        self.assertEqual(m["g01"]["unit"], "USD")
        self.assertEqual(m["g30"], t["g30"])

    def test_the_fill_guardrails_lines_stay_above_their_rows(self):
        lines = self.merged.split("\n")
        for rid in fill_guardrails.CAP_ROWS:
            with self.subTest(row=rid):
                at = lines.index("  - id: %s" % rid)
                above = lines[at - 1]
                self.assertTrue(above.startswith("  %s %s: " % (fill_guardrails.MARKER, rid)), above)
        self.assertEqual(len([ln for ln in lines if ln.startswith("  # fill_guardrails g04:")]), 2)
        self.assertEqual(self.merged.count(fill_guardrails.MARKER),
                         self.product.count(fill_guardrails.MARKER))

    def test_fill_guardrails_finds_nothing_to_change_after_the_merge(self):
        merged, _notes = ts.merge_guardrails(template_v2(new_row=False), self.product)
        again, changes = fill_guardrails.apply(merged, fill_guardrails.plan_rows(1500, 400))
        self.assertEqual(changes, [])
        self.assertEqual(again, merged)

    def test_expected_rows_keep_days_and_time(self):
        m = expected(self.merged)
        self.assertEqual(m["make"]["days"], "mon,wed,fri")
        self.assertEqual(m["make"]["expected_by_local"], "07:30")
        self.assertEqual(m["sense"]["expected_by_local"], "07:30")
        self.assertEqual(m["retro"].get("expected_by_utc"), "05:30")
        self.assertNotIn("expected_by_local", m["retro"])
        self.assertEqual(m["weekly"], {"name": "weekly", "branch_prefix": "claude/weekly/", "days": "mon",
                                       "expected_by_local": ""})
        # The template's review row (CONTRACTS section 27.2) comes as the template has it, switch included.
        self.assertEqual(m["review"], {"name": "review", "branch_prefix": "claude/review/", "days": "mon",
                                       "expected_by_local": "10:00", "switch": "MKT_REVIEW_ENABLED"})
        # So does the plan row (CONTRACTS section 29.5).
        self.assertEqual(m["plan"], {"name": "plan", "branch_prefix": "claude/plan/", "days": "mon",
                                     "expected_by_local": "09:00", "switch": "MKT_PLAN_ENABLED"})
        self.assertEqual(list(m), ["sense", "make", "retro", "review", "plan", "weekly"])

    def test_router_keeps_the_products_value_and_the_router_reads_it(self):
        self.assertEqual(miniyaml.loads(self.merged)["router"]["t2_spend_per_day"], "75")
        self.assertIn("# Router thresholds for scripts/route.sh (v2).", self.merged)
        self.assertIn('t2_spend_per_day: "75"     # USD per day where the T2 spend band starts', self.merged)
        import tempfile
        import os
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "guardrails.yaml")
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.merged)
            th, notes = route.load_thresholds(path)
        self.assertEqual(th["t2_spend_per_day"], 75)
        self.assertEqual(notes, [])

    def test_notes_name_the_new_rows_and_the_kept_active_values(self):
        text = "\n".join(self.notes)
        self.assertIn("row g30 is new from the template", text)
        self.assertIn("expected row weekly is new from the template; fill its expected_by_local", text)
        self.assertIn("rows %s keep this product's active value" % ", ".join(ACTIVE), text)
        self.assertIn("the template's file with this product's values", text)

    def test_it_is_idempotent(self):
        again, notes = ts.merge_guardrails(self.template, self.merged)
        self.assertEqual(again, self.merged)
        self.assertFalse(any("the template's file with this product's values" in n for n in notes))

    def test_an_unchanged_template_gives_the_products_file(self):
        same, notes = ts.merge_guardrails(GUARD, self.product)
        self.assertEqual(same, self.product)
        self.assertEqual(ts.merge_guardrails(GUARD, GUARD), (GUARD, []))

    def test_product_only_entries(self):
        product = self.product.replace('    sla: "5 minutes"\n', '    sla: "5 minutes"\n' + NEW_ROW.replace(
            "g30", "g31").replace("Lane actions per day", "Product row"), 1)
        product = product.replace('  t2_reach: ""', '  t2_reach: ""\n  t9_extra: "1"', 1)
        merged, notes = ts.merge_guardrails(template_v2(), product)
        m = rows(merged)
        self.assertEqual(list(m)[-2:], ["g30", "g31"])
        self.assertEqual(m["g31"]["signal"], "Product row")
        self.assertNotIn("t9_extra", miniyaml.loads(merged)["router"])
        text = "\n".join(notes)
        self.assertIn("row g31 exists only in this product and is kept", text)
        self.assertIn("router key t9_extra exists only in this product and is dropped", text)

    def test_a_file_that_does_not_parse_is_refused(self):
        with self.assertRaises(ts.MergeError):
            ts.merge_guardrails(GUARD, "rows:\n\t- id: g01\n")
        with self.assertRaises(ts.MergeError):
            ts.merge_guardrails("rows: [", GUARD)
        dup = GUARD.replace("  - id: g02\n", "  - id: g01\n", 1)
        with self.assertRaises(ts.MergeError):
            ts.merge_guardrails(GUARD, dup)

    def test_the_merge_is_checked_before_it_is_returned(self):
        """A product value whose quoting would change the parsed value stops the merge."""
        product = set_row_key(self.product, "g06", "threshold", '"a # b"')
        merged, _notes = ts.merge_guardrails(GUARD, product)
        self.assertEqual(rows(merged)["g06"]["threshold"], "a # b")
        broken = set_row_key(self.product, "g06", "threshold", '"unterminated')
        with self.assertRaises(ts.MergeError):
            ts.merge_guardrails(GUARD, broken)


class ClaudeMdMergeTest(unittest.TestCase):
    PRODUCT_PARAGRAPH = ("This repository is the marketing department of Acme Notes, a note-taking app for small "
                         "teams. The department design is `design/spec.json`.")

    def product(self):
        lines = CLAUDE.split("\n")
        start, end = ts._first_paragraph(lines)
        return "\n".join(lines[:start] + [self.PRODUCT_PARAGRAPH] + lines[end:])

    def test_keeps_the_first_paragraph_and_takes_the_rest(self):
        template = CLAUDE.replace("## Roles", "## Roles and hosts", 1).replace("19. Outcomes, not output",
                                                                              "19. Outcomes, never output", 1)
        merged, notes = ts.merge_claude_md(template, self.product())
        self.assertIn(self.PRODUCT_PARAGRAPH, merged)
        self.assertNotIn("marketing department of one product.", merged)
        self.assertIn("## Roles and hosts", merged)
        self.assertIn("19. Outcomes, never output", merged)
        self.assertTrue(merged.startswith("# Marketing department for one product\n\n" + self.PRODUCT_PARAGRAPH + "\n\n"))
        self.assertEqual(len(notes), 1)
        self.assertIn("kept this product's first paragraph (1 line", notes[0])
        self.assertEqual(ts.merge_claude_md(template, merged), (merged, notes))

    def test_unchanged_paragraph_gives_the_template(self):
        self.assertEqual(ts.merge_claude_md(CLAUDE, CLAUDE), (CLAUDE, []))

    def test_no_paragraph_gives_the_template_with_a_note(self):
        merged, notes = ts.merge_claude_md(CLAUDE, "# Title only\n")
        self.assertEqual(merged, CLAUDE)
        self.assertIn("no first paragraph", notes[0])
        merged, notes = ts.merge_claude_md("no title\n", self.product())
        self.assertEqual(merged, "no title\n")


if __name__ == "__main__":
    unittest.main()
