"""Memory sections 18 and 19 (build package 2.2, COMPAT.md item 240): the table of scripts/lib/spec.py,
docs/CONTRACTS.md section 8, memory/INDEX.md, memory/OWNERS, the design's shared memory and the two
section files say the same thing.
"""

import re
import unittest

from tests.docs import docs_util as du

from lib import spec  # noqa: E402  (docs_util puts scripts/ on the path)

ROOT = du.ROOT
LATE = [row for row in spec.MEMORY_SECTIONS if row[0] >= 18]


class MemorySectionsTest(unittest.TestCase):
    def test_the_table_of_the_contract(self):
        secs, _ = du.sections(du.read("docs/CONTRACTS.md"))
        body = secs["8. Memory"]
        n = len(spec.MEMORY_SECTIONS)
        self.assertIn("%d sections, numbered in the design's order." % n, body)
        self.assertIn("`memory/INDEX.md` lists all %d with their location." % n, body)
        rows = [r for r in du.table_rows(body) if r and r[0].isdigit()][:n]
        self.assertEqual(rows, [[str(r[0]), "`%s`" % r[3], r[2], r[4]] for r in spec.MEMORY_SECTIONS])
        flat = re.sub(r"\s+", " ", body)
        for needle in ("`chief_of_staff` owns 16 and 19, and its agent file names both",
                       "never changes a section file, `memory/INDEX.md` or `memory/OWNERS`",
                       "each is added once, to a product that never held it",
                       "a product's stale `memory/OWNERS` weakens no check"):
            with self.subTest(needle=needle):
                self.assertIn(needle, flat)

    def test_the_index_and_the_design(self):
        index = du.read("memory/INDEX.md")
        self.assertIn("%d sections, numbered in the design's order." % len(spec.MEMORY_SECTIONS), index)
        shared = spec.load_spec(ROOT)["orchestration"]["sharedMemory"]
        # The design numbers its first entry in the name ("0. Day 0 intake"); the table does not.
        self.assertEqual([(re.sub(r"^\d+\. ", "", s["section"]), s["owner"]) for s in shared],
                         [(row[1], row[2]) for row in spec.MEMORY_SECTIONS])
        for row, entry in zip(spec.MEMORY_SECTIONS, shared):
            if row[0] >= 18:
                with self.subTest(section=row[0]):
                    self.assertIn("| %d | %s | %s | `%s` | %s | %s |" % (row + (entry["contents"],)), index)

    def test_the_two_section_files(self):
        self.assertEqual([(r[0], r[2], r[3]) for r in LATE],
                         [(18, "finance_lead", "memory/18-revenue-ledger.md"),
                          (19, "chief_of_staff", "memory/19-company-plan.md")])
        tables = {
            18: (["week", "currency", "gross", "refunds", "revenue after refunds", "payments", "refunds count",
                  "source"],
                 ["month", "currency", "revenue", "refunds", "paid spend", "agent cost", "tool cost", "net revenue",
                  "sources"]),
            19: (["week", "bottleneck", "number", "source", "target", "plan"],
                 ["request_id", "from", "to", "kind", "metric", "deadline", "status", "answered in"],
                 ["directive", "date", "answer", "reason", "plan"]),
        }
        for number, name, owner, path, _branch in LATE:
            with self.subTest(path=path):
                text = du.read(path)
                self.assertTrue(text.startswith("# %d %s\n\nOwner: %s. Branch: main. Every other agent proposes "
                                                "changes in `memory/proposals/`.\n\nHolds: " % (number, name, owner)))
                self.assertRegex(text, r"(?m)^Status: empty until ")
                self.assertIn("`not measured`", text)
                self.assertNotIn("<!-- provenance", text)
                headers = [r for r in du.table_rows(text) if r and not set("".join(r)) <= set("- ")]
                self.assertEqual(headers, [list(h) for h in tables[number]])
        ledger = du.read("memory/18-revenue-ledger.md")
        for needle in ("Net revenue is payments received, minus refunds, paid spend, and agent and tool cost.",
                       "Revenue is counted from payments only", "The limit is 5 percent.",
                       "its verdict is in the integrity status (section 13)"):
            with self.subTest(needle=needle):
                self.assertIn(needle, ledger)

    def test_the_sync_runbook_and_the_phase_2_runbook(self):
        sync = du.read("runbooks/template-sync.md")
        for row in LATE:
            self.assertIn("`%s`" % row[3], sync)
        self.assertIn("copy its row from the template's `memory/INDEX.md` and `memory/OWNERS`", sync)
        on_main = len([r for r in spec.MEMORY_SECTIONS if r[4] == "main"])
        phase2 = du.read("runbooks/phase2.md")
        self.assertIn("the %d memory sections (the %d in `memory/` on `main`" % (len(spec.MEMORY_SECTIONS), on_main),
                      phase2)
        self.assertIn("all %d sections" % len(spec.MEMORY_SECTIONS), phase2)

    def test_compat_item(self):
        secs, _ = du.sections(du.read("COMPAT.md"))
        items = [l for l in secs["3. Interpretations and deviations"].split("\n") if l.startswith("240. ")]
        self.assertEqual(len(items), 1)
        for needle in ("owner branch `owner/aw-2-2-memory`", "build package 2.2", "sections 8 and 25",
                       "**Seeded by file name.**", "`SEEDED_FILES`", "**The index and the owner map stay the product's.**",
                       "**An agent may own two sections.**", "`MEMORY_SECTION_RE`", "limit of 5 percent",
                       "**The agent files change in a second pull request: the agent file format.**", "`agentFileFormat`"):
            with self.subTest(needle=needle):
                self.assertIn(needle, items[0])


if __name__ == "__main__":
    unittest.main()
