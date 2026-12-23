"""The roadmap holds the releases R2 to R9 with their gates, and docs/CONTRACTS.md reserves sections 27
to 30 (build package 0.2, COMPAT.md item 236). Sections 27 and 29 are built in part, 28 in full.

- the roadmap section sits after Phase 5 and before the inventory, and links to the decision note;
- its table has one row per release, R2 to R9, each with a track, what it needs first and an exit gate;
- a release replaces no gate: the gates G0 to G5 and the sentences other tests rest on are still there;
- CONTRACTS.md has the sections 1 to 30 in order, and 27 to 30 are reserved: nothing reads them yet;
- while a section is reserved, the paths it will hold do not exist.
"""

import os
import re
import unittest

from tests.docs import docs_util as du

ROADMAP = "docs/roadmap.md"
CONTRACTS = "docs/CONTRACTS.md"
SECTION = "After Phase 5: releases R2 to R9, the autonomous workforce"
RELEASES = ["R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9"]
TRACKS = ("Autonomy", "Coverage", "Product type")
RESERVED = (
    (27, "Office, reports and directives", "R2"),
    (28, "Payments snapshot", "R2"),
    (29, "Mandate and delegated approval", "R3"),
    (30, "Requests between departments", "R5"),
)


def flat(text):
    return re.sub(r"\s+", " ", text)


class RoadmapReleasesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = du.read(ROADMAP)
        cls.secs, cls.order = du.sections(cls.text, level=3)
        cls.body = cls.secs[SECTION]
        cls.rows = [r for r in du.table_rows(cls.body) if r and re.match(r"^R\d\. ", r[0])]

    def test_the_section_sits_after_phase_5(self):
        at = self.order.index(SECTION)
        self.assertEqual(self.order[at - 1], "Phase 5. Week 17 onward: second product and steady state")
        self.assertEqual(self.order[at + 1], "Inventory: what gets built, where")

    def test_it_links_to_the_decision_note(self):
        targets = [t for _, t in du.links(self.body)]
        self.assertEqual(targets, ["decisions/autonomous-workforce.md"])
        self.assertTrue(os.path.isfile(du.path("docs/decisions/autonomous-workforce.md")))
        self.assertIn("decided 2026-12-21", self.body)

    def test_one_row_per_release(self):
        self.assertEqual([r[0].split(".")[0] for r in self.rows], RELEASES)
        for row in self.rows:
            with self.subTest(release=row[0]):
                self.assertEqual(len(row), 6)
                name, track, adds, earliest, needs, gate = row
                self.assertTrue(track.startswith(TRACKS), track)
                self.assertTrue(adds)
                self.assertTrue(earliest)
                self.assertTrue(needs)
                self.assertTrue(gate)

    def test_each_release_needs_a_gate_first(self):
        needs = dict((r[0].split(".")[0], r[4]) for r in self.rows)
        self.assertTrue(needs["R2"].startswith("G1."))
        self.assertTrue(needs["R3"].startswith("Gate R2. G2"))
        self.assertTrue(needs["R4"].startswith("Gate R3. G4"))
        self.assertTrue(needs["R5"].startswith("Gate R2."))
        self.assertTrue(needs["R6"].startswith("Gate R4. G4b"))
        self.assertTrue(needs["R7"].startswith("Gate R4"))
        self.assertTrue(needs["R8"].startswith("Gate R2."))
        self.assertTrue(needs["R9"].startswith("The gate of R5"))

    def test_exit_gates(self):
        gates = dict((r[0].split(".")[0], r[5]) for r in self.rows)
        for release, needle in (
                ("R2", "4 WBRs in a row on time, each with a control note"),
                ("R2", "within 5% of the payment tool for 4 weeks"),
                ("R2", "Every directive answered in the next plan"),
                ("R3", "4 weeks in mode B"),
                ("R3", "Overturn rate at or under 5%"),
                ("R3", "All five drills passed"),
                ("R4", "20 live actions shipped without you"),
                ("R4", "One takedown inside 2 hours"),
                ("R5", "The head's scorecard at 80 or more"),
                ("R6", "8 weeks with no overspend"),
                ("R7", "G5 of this roadmap"),
                ("R8", "within 5% of the store platform's report for 4 weeks"),
                ("R9", "Only then may the mandate delegate the outbound lane")):
            with self.subTest(release=release, needle=needle):
                self.assertIn(needle, gates[release])
        for release in ("R2", "R3", "R4", "R6", "R7", "R8", "R9"):
            with self.subTest(release=release):
                self.assertTrue(gates[release].startswith("Gate %s: " % release))
        self.assertTrue(gates["R5"].startswith("One gate per department: "))

    def test_the_rules_of_a_release(self):
        body = flat(self.body)
        for needle in ("**A release adds a gate and replaces none.**",
                       "**Template first, switched off.**",
                       "only the exact value `true` turns it on",
                       "**The mandate is the only thing that moves approval.**",
                       "`policy/mandate.yaml`",
                       "The template ships mode A for every department",
                       "Mode B opens in R3, mode C in R4 and mode D in R6",
                       "only you turn it up",
                       "**The gate is a pull request**",
                       "`Gate R2: reports and chat` from `owner/gate-r2`",
                       "`Gate R3: controls approve internal work` from `owner/gate-r3`",
                       "No session gets a write-live tool in any release",
                       "`owner/aw-<number>-<topic>`",
                       "reserves sections 27 to 30"):
            with self.subTest(needle=needle):
                self.assertIn(needle, body)

    def test_nothing_of_the_roadmap_is_replaced(self):
        for title in ("Phase 2. Weeks 3 to 6: Foundation in production",
                      "Phase 3. Weeks 6 to 13: grow the department",
                      "Phase 4. Weeks 13 to 17: first write-live lane",
                      "Phase 5. Week 17 onward: second product and steady state"):
            with self.subTest(title=title):
                self.assertIn(title, self.order)
        gate_rows = [r[0] for r in du.table_rows(self.secs["Timeline"]) if r and re.match(r"^G\d", r[0])]
        self.assertEqual(gate_rows, ["G0", "G1", "G2", "G3", "G4", "G4b", "G5"])
        text = flat(self.text)
        self.assertIn("An unread merge is not an approval", text)
        self.assertIn("After 72 hours without an owner action, T1 and T2 external actions pause on their own", text)
        # The new section names no script that does not exist (tests/docs/test_docs_links.py treats a
        # script named in the roadmap as planned).
        self.assertEqual(re.findall(r"scripts/[A-Za-z0-9_]+\.(?:sh|py)", self.body), [])

    def test_no_product_and_no_vendor(self):
        low = self.body.lower()
        for word in ("unplugpdf", "stripe", "paddle", "shopify", "hubspot", "salesforce"):
            with self.subTest(word=word):
                self.assertNotIn(word, low)


class ReservedContractSectionsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = du.read(CONTRACTS)
        cls.secs, cls.order = du.sections(cls.text)

    def test_sections_1_to_30_in_order(self):
        numbers = [int(m.group(1)) for m in (re.match(r"^(\d+)\. ", h) for h in self.order) if m]
        self.assertEqual(numbers, list(range(1, 31)))
        self.assertEqual(self.order[-4:], ["%d. %s" % (n, title) for n, title, _ in RESERVED])

    def test_section_27_is_built_in_part(self):
        """Packages 2.1, 2.4, 2.5 and 2.6 built 27.1 to 27.4. Nothing of the section is reserved; the talk
        routine of the engineering pack is not built."""
        body = self.secs["27. Office, reports and directives"].strip()
        first = body.split("\n\n", 1)[0]
        self.assertTrue(first.startswith(
            "Release R2 (`docs/roadmap.md`, \"%s\"). Built: 27.1, the departments with the `office` and "
            "`finance` pods (package 2.1), 27.2, the weekly and the monthly business review with the routine "
            "`review` and the label `report` (package 2.4), 27.3, the report check with its control note on "
            "`control-state` (package 2.5), and 27.4, the talk routines and the directives "
            "(`directives/<date>-<n>.md`, at the repository root, with the label `directive`; package 2.6). "
            "Not built: a talk routine in the engineering pack." % SECTION), first)
        self.assertNotIn("Reserved", first)
        self.assertIn("\n### 27.4 The talk routines and directives\n", body)
        self.assertEqual(re.findall(r"^### (27\.\d+) ", body, re.M), ["27.1", "27.2", "27.3", "27.4"])
        self.assertIn("\n### 27.3 The report check and the control note\n", body)
        self.assertIn("\n### 27.1 Departments, their caps and their phases\n", body)
        self.assertIn("\n### 27.2 The weekly and the monthly business review\n", body)

    def test_section_29_is_built_in_part(self):
        """Package 3.3 built 29.1 to 29.3, package 3.4 built 29.4 and package 3.2 built 29.5. The delegate
        job, the approvals ledger and the modes in the state file are still reserved."""
        body = self.secs["29. Mandate and delegated approval"].strip()
        first = body.split("\n\n", 1)[0]
        self.assertTrue(first.startswith(
            "Release R3 (`docs/roadmap.md`, \"%s\"). Built: 29.1, the mandate file `policy/mandate.yaml` with its "
            "loader, 29.2, the required check `mandate-check`, 29.3, the asks (package 3.3), 29.4, the "
            "work classes of a pull request (package 3.4), and 29.5, the plan routine (package 3.2). Reserved, and "
            "read by no script, hook, check or workflow "
            "yet: the conditions and the order of the `delegate` job, the approvals ledger on `control-state` and "
            "the modes in `control/state.json`." % SECTION), first)
        self.assertIn("Build packages 3.5 to 3.9 write them", first)
        second = body.split("\n\n", 2)[1]
        self.assertTrue(second.startswith("Nothing built here approves or merges anything."), second)
        self.assertIn("which is mode A, whatever the mandate says", second)
        self.assertIn("\n### 29.1 The mandate, `policy/mandate.yaml`\n", body)
        self.assertIn("\n### 29.2 The required check `mandate-check`\n", body)
        self.assertIn("\n### 29.3 Asks\n", body)
        self.assertIn("\n### 29.4 Work classes\n", body)
        self.assertEqual(re.findall(r"^### (29\.\d+) ", body, re.M), ["29.1", "29.2", "29.3", "29.4", "29.5"])

    def test_reserved_sections_say_what_they_are(self):
        for number, title, release in RESERVED:
            # built: 27 in part (packages 2.1, 2.4, 2.5), 28 by package 2.3, 29 in part (package 3.3)
            if number in (27, 28, 29):
                continue
            with self.subTest(section=number):
                body = self.secs["%d. %s" % (number, title)].strip()
                first = body.split("\n\n", 1)[0]
                self.assertTrue(first.startswith(
                    "Reserved for release %s (`docs/roadmap.md`, \"%s\"). Not built: no script, hook, check or "
                    "workflow reads this section, and nothing in it binds a session yet." % (release, SECTION)),
                    first)
                self.assertRegex(body, r"Build packages? [0-9. ,andto]+ writes? it")
                self.assertEqual(du.links(body), [])
        self.assertIn("| `reports/wbr-<YYYY-MM-DD>.md` | Every run.", self.secs["27. Office, reports and directives"])
        self.assertIn("| `reports/mbr-<YYYY-MM>.md` | A run on the first Monday of a month",
                      self.secs["27. Office, reports and directives"])
        self.assertIn("`directives/<date>-<n>.md`, at the repository root",
                      self.secs["27. Office, reports and directives"])
        self.assertIn("`policy/mandate.yaml`", self.secs["29. Mandate and delegated approval"])
        self.assertIn("which is mode A", self.secs["29. Mandate and delegated approval"])

    def test_a_reserved_section_has_no_files_yet(self):
        """While a section is reserved, the paths it will hold do not exist. The package that builds a
        section replaces its first paragraph, and this check then no longer applies to it."""
        paths = {27: ("directives",),
                 29: ("scripts/control/delegate.py", ".github/workflows/delegate.yml",
                      "control-state-layout/control/ledger/approvals.md")}
        for number, title, _ in RESERVED:
            body = self.secs["%d. %s" % (number, title)].strip()
            if not (body.startswith("Reserved for release") or "Reserved, and read by no script" in body):
                continue
            for rel in paths.get(number, ()):
                with self.subTest(section=number, path=rel):
                    self.assertFalse(os.path.exists(du.path(rel)), "%s exists while section %d is reserved"
                                     % (rel, number))

    def test_always_human_is_unchanged(self):
        rows = [r for r in du.table_rows(du.read("policy/always-human.md")) if r and re.match(r"^\d+$", r[0])]
        self.assertEqual([int(r[0]) for r in rows], list(range(1, 16)))

    def test_compat_item(self):
        secs, _ = du.sections(du.read("COMPAT.md"))
        items = [l for l in secs["3. Interpretations and deviations"].split("\n") if l.startswith("236. ")]
        self.assertEqual(len(items), 1)
        for needle in ("owner branch `owner/aw-0-2-roadmap`", "build package 0.2", "\"%s\"" % SECTION,
                       "27 Office, reports and directives", "28 Payments snapshot",
                       "29 Mandate and delegated approval", "30 Requests between departments",
                       "replaces none", "`tests/docs/test_docs_releases.py`"):
            with self.subTest(needle=needle):
                self.assertIn(needle, items[0])


if __name__ == "__main__":
    unittest.main()
