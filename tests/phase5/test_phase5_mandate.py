"""The template sync and the mandate (docs/CONTRACTS.md sections 25.1 and 29.1, build package 3.3,
COMPAT.md item 245): policy/mandate.yaml is merged, and asks/ is the product's.

- a sync never changes a value of the product's mandate: the values are the owner's approval;
- a department that only the template names gets a row at mode A with no number, and nothing else;
- a template mandate in a newer form is held back; a product mandate that does not hold is refused;
- the asks of a product are never synced, changed or deleted.
"""

import os
import unittest

from tests.phase5 import support
from tests.phase5.test_phase5_template_sync import BRANCH, SyncCase
from tests.repo_state import seed_read

import template_sync as ts  # noqa: E402  (support puts scripts/ on sys.path)
from lib import mandate  # noqa: E402

PATH = "policy/mandate.yaml"
DEPARTMENTS = ["office", "marketing", "finance"]
TEMPLATE = seed_read(PATH)       # the template's mandate; a product's own copy holds its values


def render(departments=DEPARTMENTS, *settings):
    data = mandate.apply_settings(mandate.default_data(list(departments)),
                                  [mandate.parse_setting(s) for s in settings])
    return mandate.render(data)


PRODUCT = render(DEPARTMENTS, "departments.marketing.mode = B", "departments.marketing.agent_usd = 250",
                 "departments.marketing.paid_usd = 100", "departments.office.headcount = 1", "delegation.plan = L1",
                 "delegation.brief = L0", "ceiling = L1", "limits.check_in_days = 7", "objective.period = 2027-01",
                 "objective.net_revenue_target_usd = 500", "lanes.ghost:wl.ceiling = L1")


class MergeMandateTest(unittest.TestCase):
    def test_the_templates_file_is_the_form_this_code_reads(self):
        self.assertEqual(TEMPLATE, render())
        self.assertEqual(ts.MANDATE, PATH)
        self.assertEqual(ts.classify(PATH), "merged")
        self.assertEqual(ts.classify("asks/A-2026w52-01.md"), "excluded")

    def test_the_same_departments_give_the_products_file_byte_for_byte(self):
        for product in (TEMPLATE, PRODUCT, "# my own note\n" + PRODUCT.replace("\n\n", "\n")):
            with self.subTest(length=len(product)):
                text, notes = ts.merge_mandate(TEMPLATE, product)
                self.assertEqual(text, product)
                self.assertEqual(notes, [])

    def test_no_value_of_the_template_reaches_the_product(self):
        template = render(DEPARTMENTS, "limits.check_in_days = 30", "limits.overturn_rate_max_pct = 50",
                          "ceiling = L1", "departments.marketing.mode = B", "delegation.draft = L0")
        text, notes = ts.merge_mandate(template, PRODUCT)
        self.assertEqual(text, PRODUCT)
        text, notes = ts.merge_mandate(template, TEMPLATE)
        self.assertEqual(text, TEMPLATE, "a template that delegates brings no delegation to a product")

    def test_a_new_department_gets_a_row_at_mode_a_and_every_value_is_kept(self):
        template = render(["office", "marketing", "support", "finance"])
        text, notes = ts.merge_mandate(template, PRODUCT)
        got, want = mandate.parse(text), mandate.parse(PRODUCT)
        self.assertEqual([r["id"] for r in got["departments"]], ["office", "marketing", "support", "finance"])
        self.assertEqual(got["departments"][2], {"id": "support", "mode": "A", "headcount": "", "paid_usd": "",
                                                 "agent_usd": ""})
        for key in ("schema", "objective", "limits", "ceiling", "delegation", "lanes"):
            self.assertEqual(got[key], want[key])
        self.assertEqual([r for r in got["departments"] if r["id"] != "support"], want["departments"])
        self.assertEqual(text, mandate.render(got), "written in the one form")
        self.assertEqual(notes, ["policy/mandate.yaml: 1 department row new from the template at mode A (support); "
                                 "every value of this product kept"])
        m = mandate.load_text(text, ["office", "marketing", "support", "finance"])
        self.assertFalse(m.closed)
        self.assertEqual(m.mode("support"), "A")
        self.assertIsNone(m.delegation_level("support", "plan"))
        self.assertEqual(m.delegation_level("marketing", "plan"), "L1")
        again, notes = ts.merge_mandate(template, text)
        self.assertEqual(again, text)
        self.assertEqual(notes, [])

    def test_a_sync_never_brings_an_approval(self):
        for setting in ("departments.support.mode = B", "departments.support.headcount = 3",
                        "departments.support.paid_usd = 0", "departments.support.agent_usd = 50"):
            with self.subTest(setting=setting):
                template = render(["office", "marketing", "support", "finance"], setting)
                with self.assertRaises(ts.MergeError) as cm:
                    ts.merge_mandate(template, PRODUCT)
                self.assertIn("a sync never brings an approval", str(cm.exception))

    def test_a_department_only_the_product_has_is_kept(self):
        product = render(DEPARTMENTS + ["sales"], "departments.sales.mode = B")
        text, notes = ts.merge_mandate(TEMPLATE, product)
        self.assertEqual(text, product)
        self.assertEqual(len(notes), 1)
        self.assertIn("the department sales exists only in this product's mandate and is kept", notes[0])
        template = render(["office", "marketing", "support", "finance"])
        text, notes = ts.merge_mandate(template, product)
        self.assertEqual([r["id"] for r in mandate.parse(text)["departments"]],
                         ["office", "marketing", "support", "finance", "sales"])
        self.assertEqual(mandate.parse(text)["departments"][4]["mode"], "B")

    def test_a_newer_form_is_held_back(self):
        for template in (TEMPLATE.replace("schema: 1\n", "schema: 2\n"), TEMPLATE + "audit:\n  sample_pct: 10\n",
                         "schema: 2\n\t[", ""):
            with self.subTest(template=template[-30:]):
                text, notes = ts.merge_mandate(template, PRODUCT)
                self.assertIsNone(text)
                self.assertEqual(notes, [ts.MANDATE_HELD])

    def test_a_product_mandate_that_does_not_hold_is_refused(self):
        for product in (PRODUCT.replace("ceiling: L1", "ceiling: L9"), "schema: 1\n\t[", "",
                        PRODUCT.replace("schema: 1\n", "schema: 2\n")):
            with self.subTest(product=product[-30:]):
                with self.assertRaises(ts.MergeError) as cm:
                    ts.merge_mandate(TEMPLATE, product)
                self.assertIn("repair it by an owner pull request first", str(cm.exception))
                self.assertNotIn("L9", str(cm.exception))


class MandateSyncFlowTest(SyncCase):
    def give_both_the_mandate(self, product=PRODUCT):
        """The template ships the mandate, the product got it by an earlier sync and the owner set its values."""
        self.template_change(edits={PATH: TEMPLATE})
        self.write(self.prod, PATH, product)
        self.commit_all(self.prod, "owner: the mandate")
        self.git(self.prod, "push", "-q", "origin", "main")
        self.git(self.prod, "fetch", "-q", "origin")

    def test_a_product_without_a_mandate_gets_the_templates(self):
        self.template_change(edits={PATH: TEMPLATE})
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.changed("main", BRANCH), [PATH])
        self.assertEqual(self.blob(self.prod, BRANCH, PATH), self.blob(self.tpl, "main", PATH))
        self.assertIn("policy/mandate.yaml: new from the template", out)
        m = mandate.load_text(self.show(BRANCH, PATH) + "\n", DEPARTMENTS)
        self.assertFalse(m.closed)
        self.assertEqual([m.mode(d) for d in DEPARTMENTS], ["A", "A", "A"])

    def test_the_products_values_survive_every_sync(self):
        self.give_both_the_mandate()
        self.template_change(edits={PATH: render(DEPARTMENTS, "limits.check_in_days = 30"),
                                    "scripts/tool.sh": "#!/bin/bash\necho v2\n"}, executable=("scripts/tool.sh",))
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.changed("main", BRANCH), ["scripts/tool.sh"])
        self.assertEqual(self.show(BRANCH, PATH) + "\n", PRODUCT)

    def test_a_new_department_comes_at_mode_a(self):
        self.give_both_the_mandate()
        self.template_change(edits={PATH: render(["office", "marketing", "support", "finance"])})
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.changed("main", BRANCH), [PATH])
        merged = mandate.parse(self.show(BRANCH, PATH) + "\n")
        self.assertEqual([(r["id"], r["mode"]) for r in merged["departments"]],
                         [("office", "A"), ("marketing", "B"), ("support", "A"), ("finance", "A")])
        self.assertEqual(merged["delegation"], mandate.parse(PRODUCT)["delegation"])
        flat = " ".join(out.split())
        self.assertIn("1 department row new from the template at mode A (support); every value of this product kept",
                      flat)
        self.assertIn("The mandate has a row for each new department, at mode A: you approve everything there until "
                      "you raise the mode by your own pull request (scripts/fill_mandate.sh).", flat)

    def test_a_newer_form_waits_for_the_next_sync(self):
        self.give_both_the_mandate()
        self.template_change(edits={PATH: TEMPLATE.replace("schema: 1\n", "schema: 2\n"),
                                    "scripts/lib/helper.py": "VALUE = 2\n"})
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.changed("main", BRANCH), ["scripts/lib/helper.py"])
        flat = " ".join(out.split())
        self.assertIn(ts.MANDATE_HELD, flat)
        self.assertIn("After the merge, run scripts/template_sync.sh again: it brings the template's change to "
                      "policy/mandate.yaml, which the code of this sync reads.", flat)

    def test_a_broken_product_mandate_stops_the_sync(self):
        self.give_both_the_mandate(PRODUCT.replace("ceiling: L1", "ceiling: L9"))
        self.template_change(edits={"scripts/tool.sh": "#!/bin/bash\necho v2\n"}, executable=("scripts/tool.sh",))
        code, out, err = self.sync()
        self.assertEqual(code, 2, out + err)
        self.assertIn("cannot merge", err)
        self.assertIn("repair it by an owner pull request first", " ".join(err.split()))
        self.assertNotIn("refs/heads/" + BRANCH, self.refs(self.prod))

    def test_the_asks_are_the_products(self):
        ask = "asks/A-2026w52-01.md"
        self.write(self.prod, ask, "---\nask_id: A-2026w52-01\n---\n")
        self.commit_all(self.prod, "an ask")
        self.git(self.prod, "push", "-q", "origin", "main")
        self.git(self.prod, "fetch", "-q", "origin")
        self.template_change(edits={"asks/A-2026w01-01.md": "a template ask\n", "asks/README.md": "# Asks\n",
                                    "scripts/tool.sh": "#!/bin/bash\necho v2\n"}, executable=("scripts/tool.sh",))
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.changed("main", BRANCH), ["scripts/tool.sh"])
        self.assertEqual(self.show(BRANCH, ask), "---\nask_id: A-2026w52-01\n---")
        self.assertTrue(os.path.isfile(os.path.join(self.prod, ask)))


if __name__ == "__main__":
    unittest.main()
