"""tests/repo_state.py: how the tests tell the template from a product past Day 0."""

import os
import shutil
import subprocess
import tempfile
import unittest

from tests import repo_state as rs

FILLED_INTAKE_VALUES = {
    "product_type": "Free online tool", "platforms": "Web", "core_value_event": "A tool finishes a job",
    "alternative_today": "Online PDF tools", "price_and_trial": "Free tier", "target_markets": "UAE, US",
    "monthly_paid_budget_cap": "0", "monthly_agent_budget_cap": "150",
    "founder_hours_per_week": "3 approval hours", "existing_accounts_and_tools": "Cloudflare",
    "launch_status": "Launched with a baseline", "legal_constraints": "GDPR",
}


def seed(rel):
    with open(os.path.join(rs.ROOT, *rel.split("/")), encoding="utf-8") as f:
        return rs.seed_intake(f.read()) if rel.endswith("00-intake.md") else rs.seed_enable_list(f.read())


def filled_intake():
    text = seed("memory/00-intake.md")
    for key, value in FILLED_INTAKE_VALUES.items():
        text = text.replace('%s: ""' % key, '%s: "%s"' % (key, value), 1)
    return text


def filled_enable_list():
    text = seed("memory/enable-list.yaml")
    text = text.replace('product_type: ""          #', "product_type: Free online tool #", 1)
    text = text.replace('day0: ""                  #', "day0: 2026-11-08          #", 1)
    text = text.replace('phase: ""                 #', "phase: Foundation         #", 1)
    return text.replace("awake: []                 # agent ids with a file in .claude/agents/",
                        "awake:                    # agent ids with a file in .claude/agents/\n  - cmo\n  - head_pmm", 1)


class RepoStateTest(unittest.TestCase):
    def test_a_filled_intake_maps_back_to_the_seed(self):
        self.assertNotEqual(filled_intake(), seed("memory/00-intake.md"))
        self.assertEqual(rs.seed_intake(filled_intake()), seed("memory/00-intake.md"))

    def test_a_filled_enable_list_maps_back_to_the_seed(self):
        self.assertNotEqual(filled_enable_list(), seed("memory/enable-list.yaml"))
        self.assertEqual(rs.seed_enable_list(filled_enable_list()), seed("memory/enable-list.yaml"))

    def test_the_seed_is_unchanged(self):
        for rel in ("memory/00-intake.md", "memory/enable-list.yaml"):
            self.assertEqual(seed(rel), rs.seed_intake(seed(rel)) if "intake" in rel else rs.seed_enable_list(seed(rel)))

    def test_the_shipped_files_are_their_own_seed(self):
        """Outside a product the files are the seed byte for byte, so the seed lines that
        seed_enable_list writes can never drift from the shipped file."""
        if rs.IN_PRODUCT:
            self.skipTest("product past Day 0: its files hold the filled values")
        for rel, fn in (("memory/00-intake.md", rs.seed_intake), ("memory/enable-list.yaml", rs.seed_enable_list)):
            with open(os.path.join(rs.ROOT, *rel.split("/")), encoding="utf-8") as f:
                raw = f.read()
            with self.subTest(file=rel):
                self.assertEqual(fn(raw), raw)

    def test_repository_name(self):
        cases = {"anilalong/mkt-template": "mkt-template", "anilalong/mkt-unplugpdf": "mkt-unplugpdf"}
        for full, name in cases.items():
            self.assertEqual(rs._repo_name(environ={"GITHUB_REPOSITORY": full}), name)
        tmp = tempfile.mkdtemp(prefix="mkt-repo-state-")
        self.addCleanup(shutil.rmtree, tmp, True)
        for url, name in (("https://github.com/anilalong/mkt-template.git", "mkt-template"),
                          ("https://github.com/anilalong/mkt-template", "mkt-template"),
                          ("git@github.com:anilalong/mkt-template.git", "mkt-template"),
                          ("https://github.com/anilalong/mkt-unplugpdf.git", "mkt-unplugpdf")):
            d = os.path.join(tmp, name + str(abs(hash(url))))
            os.makedirs(d)
            subprocess.run(["git", "init", "-q", d], check=True)
            subprocess.run(["git", "-C", d, "remote", "add", "origin", url], check=True)
            with self.subTest(url=url):
                self.assertEqual(rs._repo_name(d, environ={}), name)
        self.assertEqual(rs._repo_name(os.path.join(tmp, "missing"), environ={}), "")

    def test_past_day0_reads_the_intake(self):
        tmp = tempfile.mkdtemp(prefix="mkt-repo-state-")
        self.addCleanup(shutil.rmtree, tmp, True)
        os.makedirs(os.path.join(tmp, "memory"))
        path = os.path.join(tmp, "memory", "00-intake.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write(seed("memory/00-intake.md"))
        self.assertFalse(rs._intake_filled(tmp))
        with open(path, "w", encoding="utf-8") as f:
            f.write(filled_intake())
        self.assertTrue(rs._intake_filled(tmp))
        self.assertFalse(rs._intake_filled(os.path.join(tmp, "missing")))

    def test_agent_path_prefers_the_awake_file(self):
        tmp = tempfile.mkdtemp(prefix="mkt-repo-state-")
        self.addCleanup(shutil.rmtree, tmp, True)
        for d in ("agents-dormant", os.path.join(".claude", "agents")):
            os.makedirs(os.path.join(tmp, d))
        open(os.path.join(tmp, "agents-dormant", "cmo.md"), "w").close()
        self.assertEqual(rs.agent_rel("cmo", tmp), "agents-dormant/cmo.md")
        os.rename(os.path.join(tmp, "agents-dormant", "cmo.md"), os.path.join(tmp, ".claude", "agents", "cmo.md"))
        self.assertEqual(rs.agent_rel("cmo", tmp), ".claude/agents/cmo.md")

    def test_this_repository(self):
        """The template's intake stays blank: a Day 0 run in the template by mistake fails here (and in
        the seed tests, which never skip there), because template_sync refuses a filled source."""
        self.assertEqual(rs.PAST_DAY0, rs._intake_filled())
        self.assertEqual(rs.IN_PRODUCT, rs.PAST_DAY0 and not rs.IS_TEMPLATE)
        if rs.IS_TEMPLATE:
            self.assertFalse(rs.PAST_DAY0, "the template's memory/00-intake.md must stay blank")


class SeedTest(unittest.TestCase):
    """tests/seed/ holds the template's copy of every product-owned file (repo_state.SEED_CLASSES)."""

    def test_the_seed_holds_the_shipped_files(self):
        self.assertIn("memory/00-intake.md", rs.seed_rels())
        self.assertIn("guardrails.yaml", rs.seed_rels())
        for rel in rs.seed_rels():
            with self.subTest(rel=rel):
                self.assertTrue(os.path.isfile(rs.seed_path(rel)))

    def test_the_template_seed_equals_the_live_files(self):
        """In mkt-template every copy is byte for byte the shipped file, and every product-owned file
        has one: refresh with python3 -m tests.repo_state --refresh-seed."""
        if not rs.IS_TEMPLATE:
            self.skipTest("a product's own files change; its seed is the template's, brought by each sync")
        self.assertEqual(rs.seed_rels(), rs.expected_seed_rels())
        for rel in rs.seed_rels():
            with self.subTest(rel=rel):
                with open(os.path.join(rs.ROOT, *rel.split("/")), "rb") as f:
                    self.assertEqual(rs.seed_read(rel, binary=True), f.read())

    def test_the_seed_intake_and_enable_list_are_blank(self):
        self.assertEqual(rs.seed_intake(rs.seed_read("memory/00-intake.md")), rs.seed_read("memory/00-intake.md"))
        self.assertEqual(rs.seed_enable_list(rs.seed_read("memory/enable-list.yaml")),
                         rs.seed_read("memory/enable-list.yaml"))
