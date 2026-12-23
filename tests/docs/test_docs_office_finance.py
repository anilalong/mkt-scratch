"""docs/CONTRACTS.md section 27.1 says what design/spec.json holds: the departments, their heads, and
the cap and phases of the office and of finance (build package 2.1, COMPAT.md item 239).
"""

import json
import re
import unittest

from tests.docs import docs_util as du

from lib import spec  # noqa: E402  (docs_util puts scripts/ on the path)

ROOT = du.ROOT


def section_27_1():
    text = du.read("docs/CONTRACTS.md")
    start = text.index("### 27.1 Departments, their caps and their phases\n")
    return text[start:text.index("\n### 27.2 ")]


class DepartmentsContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.body = section_27_1()

    def test_the_table_is_the_spec_s(self):
        rows = [r for r in du.table_rows(self.body) if r and r[0] != "Department"]
        want = []
        for d in spec.departments(ROOT):
            manager = spec.manager_of(d["head"], ROOT)
            want.append(["`%s`" % d["id"], ", ".join("`%s`" % p for p in d["pods"]), "`%s`" % d["head"],
                         "The owner" if manager == "human" else "`%s`" % manager])
        self.assertEqual(rows, want)

    def test_the_json_example_is_the_spec_s_shape(self):
        blocks = [b for b in du.fenced_blocks(self.body) if b.lstrip().startswith('"departments"')]
        self.assertEqual(len(blocks), 1)
        example = json.loads("{%s}" % blocks[0])["departments"]
        for product_type in spec.product_types(ROOT):
            with self.subTest(product_type=product_type):
                first = spec.rollout(product_type, ROOT)["phases"][0]["name"]
                filled = json.loads(json.dumps(example).replace("<first phase>", first))
                self.assertEqual(filled, spec.department_rollout(product_type, ROOT))

    def test_what_the_section_states(self):
        flat = re.sub(r"\s+", " ", self.body)
        counts = "%d agents in %d pods" % (len(spec.agent_ids(ROOT)), len(spec.load_spec(ROOT)["pods"]))
        self.assertIn(counts, du.read("docs/CONTRACTS.md"))
        self.assertIn(counts, du.read("CLAUDE.md"))
        for needle in ("The `control` pod is in no department, and no pod is in two.",
                       "`departments()`, `department_of(<agent>)` and `department_rollout(<product type>)`",
                       "until package 5.5 gives that loop to the CMO",
                       "`Payments snapshot (R)` (lane `payments-snapshot:r`",
                       "counts the marketing pods and the control pod",
                       "A value that is not a whole number of 0 or more counts as 0.",
                       "A `from` that names no phase never opens.",
                       "Day 0 still wakes the 12 agents of `phases[0].agents`",
                       "It never raises a cap of the spec.",
                       "adds its row on `control-state` by an owner step before the wake",
                       "(`no-reviewer`)"):
            with self.subTest(needle=needle):
                self.assertIn(needle, flat)

    def test_the_new_agent(self):
        a = spec.agent("finance_lead", ROOT)
        self.assertEqual((a["level"], a["pod"], a["reportsTo"], a["autonomy"], a["tools"]),
                         ("Head", "finance", "human", "L0", ["Payments snapshot (R)"]))
        cos = spec.agent("chief_of_staff", ROOT)
        self.assertEqual((cos["level"], cos["pod"], cos["reportsTo"], cos["autonomy"]),
                         ("Specialist", "office", "human", "L3"))
        self.assertEqual([x["id"] for x in spec.agents(ROOT) if x["pod"] == "leadership"], ["cmo"])
        models = json.loads(du.read("design/agent-models.json"))
        self.assertEqual(models["finance_lead"], "sonnet")

    def test_compat_item(self):
        secs, _ = du.sections(du.read("COMPAT.md"))
        items = [l for l in secs["3. Interpretations and deviations"].split("\n") if l.startswith("239. ")]
        self.assertEqual(len(items), 1)
        for needle in ("owner branch `owner/aw-2-1-office-finance`", "build package 2.1", "sections 2 and 27.1",
                       "43 agents in 9 pods", "**What the phase cap counts.**", "**One agent of slack.**",
                       "cap 1 and finance cap 2", "(`no-reviewer`)", "**Trust rows.**",
                       "**Counts come from the spec.**"):
            with self.subTest(needle=needle):
                self.assertIn(needle, items[0])


if __name__ == "__main__":
    unittest.main()
