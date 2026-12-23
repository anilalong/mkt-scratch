"""The written rules match the build: CONTRACTS.md sections 9, 10, 21 and 21.1, CLAUDE.md, COMPAT.md, the decision
record, the runbooks and the policy index (the Search Console snapshot, and decision M11 for MCP)."""

import json
import os
import re
import unittest

from tests.data_pull import support as s
from lib import bash_policy, snapshot  # noqa: E402


def read(rel):
    with open(os.path.join(s.ROOT, rel), encoding="utf-8") as f:
        return f.read()


def section(text, start, end):
    i = text.index(start)
    return text[i:text.index(end, i)]


class ContractsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = read("docs/CONTRACTS.md")
        cls.s21 = section(cls.text, "## 21. ", "## 22. ")

    def test_section_21_is_built(self):
        self.assertIn("## 21. Second read-only data source (Phase 2): the Search Console snapshot (built)", self.text)
        self.assertNotIn("not built until this section says", self.s21)
        for needle in ("`.github/workflows/data-pull-google.yml`", "`MKT_DATA_GOOGLE_ENABLED`", "`data-google`",
                       "id-token: write", "auth/webmasters.readonly", "`scripts/read_snapshot.sh", "`bash-git-data`",
                       "`policy/search-console/terms.txt`", "at least 10 impressions", "`(other)`",
                       "`first_incomplete_date`", "ruleset `data`", "`PLATFORM_SCRIPTS`", "`permission-contents: write`",
                       "`refs/heads/main`", "`workflow_dispatch`", "M15", "M16", "Workload Identity Federation",
                       "`data/gsc/<YYYY-MM-DD>.json`", "`.flag`", "second layer"):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.s21)

    def test_the_names_table_is_what_the_workflow_reads(self):
        names = section(self.text, "### 21.1 ", "## 22. ")
        listed = set(re.findall(r"`([A-Z][A-Z0-9_]+)`", names))
        # The table lists the names of every data-pull workflow (the payments one too, section 28):
        # tests/data_pull/test_data_pull_payments_workflow.py checks the whole table against both files.
        read_names = set(re.findall(r"\$\{\{\s*(?:vars|secrets)\.([A-Z0-9_]+)", read(
            ".github/workflows/data-pull-google.yml")))
        self.assertLessEqual(read_names, listed)
        payments = set(re.findall(r"\$\{\{\s*(?:vars|secrets)\.([A-Z0-9_]+)", read(
            ".github/workflows/data-pull-payments.yml")))
        self.assertEqual(read_names | payments, listed)

    def test_the_snapshot_keys_are_the_contract_keys(self):
        obj = json.loads(s.rendered())
        m = re.search(r"Schema 1, keys in this order: (.*?)\. One text form", self.s21)
        self.assertEqual(re.findall(r"`([a-z_]+)`", m.group(1)), list(obj))

    def test_section_10_and_the_script_list(self):
        s10 = section(self.text, "## 10. ", "## 11. ")
        listed = re.search(r"The list is exactly the scripts the skills call: (.*?) \(`tests", s10).group(1)
        self.assertEqual(sorted(re.findall(r"`([a-z_0-9]+\.sh)`", listed)), sorted(bash_policy.DOER_SCRIPTS))
        self.assertIn("`bash-git-data`", s10)
        self.assertIn("No read of the branch `data`", s10)

    def test_section_9_names_the_mcp_glob(self):
        s9 = section(self.text, "## 9. ", "## 10. ")
        for needle in ("`mcp__*`", "`disableClaudeAiConnectors: true`", "M11", "item 229"):
            self.assertIn(needle, s9)

    def test_the_seeded_term_list(self):
        s25 = section(self.text, "### 25.1 ", "### 25.2 ")
        self.assertIn("`policy/search-console/`", s25)


class OtherDocsTest(unittest.TestCase):
    def test_claude_md(self):
        text = read("CLAUDE.md")
        rule2 = [line for line in text.splitlines() if line.startswith("2. Untrusted text")][0]
        self.assertIn("`scripts/read_snapshot.sh`", rule2)
        self.assertIn("| `data` branch |", text)

    def test_compat(self):
        text = read("COMPAT.md")
        for needle in ("| F12 | claude.ai connectors in cloud tasks", "| D75 | Search Console snapshot, the provider",
                       "| D76 | Search Console snapshot, the first run", "| D77 | Search Console snapshot, the branch rule",
                       "229. **MCP tools: a settings layer beside the hook**",
                       "230. **The Search Console snapshot is built**"):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)
        self.assertIn("44. Every MCP tool is denied by the settings too", read("packs/eng/COMPAT.md"))

    def test_the_runbook(self):
        text = read("runbooks/search-console.md")
        steps = re.findall(r"^(\d+)\. \*\*", text, re.M)
        self.assertEqual(steps, [str(n) for n in range(1, 11)])
        for needle in ("`data-google`", "`MKT_DATA_GOOGLE_ENABLED`", "`GOOGLE_WIF_PROVIDER`", "`GOOGLE_SERVICE_ACCOUNT`",
                       "`GSC_SITE_URL`", "Restricted", "Do not make a key", "Selected branches and tags",
                       "Block force pushes", "`policy/search-console/terms.txt`", "row D75", "row D76", "row D77",
                       "cloud-shell", "scripts/owner_merge.sh", "**Pass.**"):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)
        self.assertIn("](search-console.md)", read("runbooks/README.md"))
        self.assertIn("](search-console.md)", read("runbooks/phase2.md"))

    def test_decision_record_and_policy_index(self):
        self.assertIn("Status: decided 2026-11-06: Option A.", read("docs/decisions/second-data-source.md"))
        self.assertIn("`search-console/terms.txt`", read("policy/README.md"))

    def test_the_skill_calls_the_script(self):
        text = read(".claude/skills/make/SKILL.md")
        sense = section(text, "## Mode sense", "## Mode retro")
        self.assertIn("`scripts/read_snapshot.sh gsc latest`", sense)
        self.assertIn("`first_incomplete_date`", sense)

    def test_the_eng_pack_docs_name_the_mcp_deny(self):
        self.assertIn("one deny rule (`mcp__*`", read("packs/eng/README.md"))
        self.assertIn("`disableClaudeAiConnectors`", read("packs/eng/session-rules.md"))

    def test_the_vendor_list(self):
        self.assertEqual(snapshot.VENDORS, ("gsc", "pay"))
        self.assertEqual(snapshot.BRANCH, bash_policy.DATA_BRANCH)


if __name__ == "__main__":
    unittest.main()
