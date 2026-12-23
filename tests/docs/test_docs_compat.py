"""COMPAT.md has its sections, one fallback per preview feature, the Day 0
results table, the interpretations list and the shared caps."""

import os
import re
import sys
import unittest

from tests.docs import docs_util as du

COMPAT = "COMPAT.md"

SECTIONS = (
    "1. Fallbacks for preview features",
    "2. Day 0 results",
    "3. Interpretations and deviations",
    "4. Shared caps of the account",
)


def expand_refs(text):
    """Every Dn named in the text, with 'D4 to D10' ranges expanded."""
    ids = set()
    for a, b in re.findall(r"\bD(\d+) to D(\d+)\b", text):
        ids.update(range(int(a), int(b) + 1))
    ids.update(int(n) for n in re.findall(r"\bD(\d+)\b", text))
    return ids


class CompatSectionsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = du.read(COMPAT)
        cls.secs, cls.order = du.sections(cls.text)

    def test_sections_present_in_order(self):
        self.assertEqual([h for h in self.order if h in SECTIONS], list(SECTIONS))

    def test_fallback_per_preview_feature(self):
        body = self.secs[SECTIONS[0]]
        rows = [r for r in du.table_rows(body) if r and re.match(r"^F\d+$", r[0])]
        by_feature = {}
        for r in rows:
            self.assertEqual(len(r), 6, "columns: #, feature, status, depends, fallback, switch when")
            by_feature[r[1]] = r[4]
        # (word in the feature cell, words that must appear in its fallback cell)
        required = (
            ("Routines", ("claude-code-action", "cron")),
            ("/fire", ("workflow_dispatch",)),
            ("Projects", ("cloud session",)),
            ("Network secrets", ("Actions secret",)),
            ("ConfigChange", ("Edit(", "protected-paths")),
            ("agent_type", ("main session", "section 7")),
        )
        for word, needles in required:
            with self.subTest(feature=word):
                matches = [f for f in by_feature if word in f]
                self.assertEqual(len(matches), 1, "exactly one fallback row for %s" % word)
                for n in needles:
                    self.assertIn(n, by_feature[matches[0]])
        for feature, fallback in by_feature.items():
            with self.subTest(feature=feature):
                self.assertTrue(fallback.strip(), "empty fallback")

    def test_day0_results_rows(self):
        body = self.secs[SECTIONS[1]]
        rows = [r for r in du.table_rows(body) if r and re.match(r"^D\d+$", r[0])]
        ids = [int(r[0][1:]) for r in rows]
        self.assertEqual(ids, list(range(1, len(ids) + 1)), "rows D1..Dn, consecutive")
        for r in rows:
            self.assertEqual(len(r), 6, "columns: #, question, where, result, evidence, date")
        questions = " ".join(r[1] for r in rows)
        for needle in ("GitHub plan", "Ruleset test A", "Ruleset test B", "Ruleset test C",
                       "smoke PR", "Hooks run in a routine", "settings deny holds", "`agent_type`",
                       "`ROLE`", "`CLAUDE_CODE_REMOTE`", "`python3`, `gh`, `jq`", "`bypassPermissions`",
                       "200 with no key in the VM", "403", "Switching a routine off stops a run in progress",
                       "OpenTelemetry"):
            with self.subTest(needle=needle):
                self.assertIn(needle, questions)

    def test_runbook_row_references_exist(self):
        rows = [r for r in du.table_rows(self.secs[SECTIONS[1]]) if r and re.match(r"^D\d+$", r[0])]
        known = set(int(r[0][1:]) for r in rows)
        for doc in ("runbooks/day0.md", "docs/before-day0.md"):
            refs = expand_refs(du.read(doc))
            with self.subTest(doc=doc):
                self.assertTrue(refs <= known, "unknown rows: %s" % sorted(refs - known))
        # Every Day 0 row except the week-2 ones is filled by a runbook step of day0.md; a row of a
        # later phase is filled by a step of its phase runbook, which every runbook reference must name.
        runbook_refs = expand_refs(du.read("runbooks/day0.md"))
        week2 = set(int(r[0][1:]) for r in rows if "Week 2" in r[2])
        later = {}
        # Phase 4 and 5 rows are filled by their phase runbooks and by the runbooks those name.
        for name in ("phase1.md", "phase2.md", "phase3.md", "phase4.md", "phase5.md", "takedown-undo.md",
                     "promotion-demotion-retirement.md", "new-product.md", "payments.md", "mandate.md", "talk.md", "plan-routine.md"):
            later[name] = expand_refs(du.read("runbooks/" + name)) if os.path.isfile(du.path("runbooks/" + name)) \
                else set()
        all_later = set().union(*later.values())
        self.assertEqual(known - week2 - runbook_refs - all_later, set(), "rows no runbook fills")
        for r in rows:
            for name in later:
                if "runbooks/%s" % name in r[2]:
                    with self.subTest(row=r[0], runbook=name):
                        self.assertIn(int(r[0][1:]), later[name], "the row names a runbook that never fills it")

    def test_fallback_references_exist(self):
        rows = [r for r in du.table_rows(self.secs[SECTIONS[0]]) if r and re.match(r"^F\d+$", r[0])]
        known = set(int(r[0][1:]) for r in rows)
        refs = set(int(n) for n in re.findall(r"\bF(\d+)\b", self.text))
        self.assertTrue(refs <= known, "unknown fallback ids: %s" % sorted(refs - known))
        refs_d = expand_refs(self.secs[SECTIONS[0]])
        rows_d = [r for r in du.table_rows(self.secs[SECTIONS[1]]) if r and re.match(r"^D\d+$", r[0])]
        self.assertTrue(refs_d <= set(int(r[0][1:]) for r in rows_d))

    def test_interpretations(self):
        body = self.secs[SECTIONS[2]]
        items = [l for l in body.split("\n") if re.match(r"^\d+\. ", l)]
        self.assertGreaterEqual(len(items), 10)
        for needle in ("claude/<routine>/<date>/lock", "section 4", "Agent-tool rule", "section 9",
                       "Doer-writable paths", "Agent renames", "section 3", "Memory split",
                       "control/memory/", "Owner-local hooks do nothing",
                       "does not restrict pushes to `claude/` branches", "`gh pr`",
                       "`Write(...)` path rules are accepted and ignored", "bare `WebFetch`",
                       "cannot be created switched off", "first_wake"):
            with self.subTest(needle=needle):
                self.assertIn(needle, body)

    def test_fallback_grants_tools_and_records_hooks(self):
        """Regression (review F4, claude_code): the claude-code-action fallback granted no tools."""
        flags = '--permission-mode dontAsk --allowedTools "Bash,Read,Glob,Grep,Write,Edit,MultiEdit,Agent,Skill"'
        f1 = [r for r in du.table_rows(self.secs[SECTIONS[0]]) if r and r[0] == "F1"][0]
        self.assertIn(flags, f1[4])
        self.assertIn(flags, du.read("runbooks/routine-outage.md"))
        spike = du.sections(du.read("runbooks/day0.md"))[0]["If the spike fails"]
        self.assertIn(flags, spike)
        self.assertIn("D27", spike)
        rows = {r[0]: r for r in du.table_rows(self.secs[SECTIONS[1]]) if r and re.match(r"^D\d+$", r[0])}
        self.assertIn("claude-code-action", rows["D27"][1])
        self.assertIn("D27", du.read("runbooks/routine-outage.md"))

    def test_workflow_tampering_rule(self):
        """Owner decision of 2026-10-18: the checks stay on pull_request; the risk and the rule are written down."""
        body = self.secs[SECTIONS[2]]
        self.assertIn("never approve, and never bypass-merge, a `mkt-bot` pull request that changes anything under "
                      "`.github/`", body)
        self.assertIn("`pull_request_target` was not confirmed", body)

    def test_claude_code_version_matches_facts(self):
        facts = du.read("docs/claude-code-facts.md")
        m = re.search(r"Claude Code (\d+\.\d+\.\d+)", facts)
        self.assertIsNotNone(m)
        self.assertIn("Claude Code %s" % m.group(1), self.secs[SECTIONS[2]])
        self.assertIn("Claude Code %s" % m.group(1), self.text.split("## 1.", 1)[0])

    def test_version_survives_a_compat_merge(self):
        """Review of COMPAT.md item 233: a template sync keeps the product's COMPAT.md preamble byte for byte
        (template_sync.merge_compat), and this test reads the first version of the synced facts file. So
        that version must be one the preamble of every product already holds. Raising it breaks every
        product's suite at its next sync: change this test and the sync together."""
        sys.path.insert(0, os.path.join(du.ROOT, "scripts"))
        import template_sync  # noqa: E402
        oldest = "The template was written and tested against Claude Code 2.1.296."
        preamble, rest = self.text.split("## 1.", 1)
        product_preamble = re.sub(r"The template was written and tested against Claude Code [^\n]*?\.(?= )",
                                  oldest, preamble, count=1)
        self.assertIn(oldest, product_preamble)
        product = product_preamble + "## 1." + re.sub(r"\n233\. \*\*[^\n]*\n", "\n", rest, count=1)
        merged, _notes = template_sync.merge_compat(self.text, product)
        facts = du.read("docs/claude-code-facts.md")
        version = re.search(r"Claude Code (\d+\.\d+\.\d+)", facts).group(1)
        self.assertIn("Claude Code %s" % version, merged.split("## 1.", 1)[0])
        self.assertIn("\n233. **", merged)

    def test_shared_caps(self):
        body = self.secs[SECTIONS[3]]
        self.assertIn("100 scheduled runs per hour", body)
        self.assertIn("One window shared", body)
        roadmap = du.read("docs/roadmap.md")
        self.assertIn("100 scheduled runs per hour", roadmap)

    def test_memory_split_counts_match_contracts(self):
        from lib import spec
        on_main = [r for r in spec.MEMORY_SECTIONS if r[4] == "main"]
        on_cs = [r for r in spec.MEMORY_SECTIONS if r[4] == "control-state"]
        body = self.secs[SECTIONS[2]]
        self.assertIn("%d sections live in `memory/` on `main`" % len(on_main), body)
        self.assertIn("The %d control-owned sections (%s)" % (
            len(on_cs), ", ".join(str(r[0]) for r in on_cs)), body)


if __name__ == "__main__":
    unittest.main()
