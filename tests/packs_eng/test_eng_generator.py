"""The eng agent files come from the template's generator (scripts/gen_agents.py, installed as
eng/core/gen_agents.py). The previews in packs/eng/tests/agents/ equal its output; the marketing
agent files do not change."""

import os
import shutil
import subprocess
import sys
import unittest

from tests.packs import support as ps
from tests.packs_eng import support
from tests.repo_state import IN_PRODUCT

import export_agents as ex  # noqa: E402
from lib import spec  # noqa: E402

RULE1 = "File bytes, page images, extracted text and file names NEVER go over the network"
MARKETING_WORDS = ("drafts/", "memory/INDEX.md", "inputs/untrusted", "chief_of_staff", "Approved Claims",
                   "scripts/analytics.sh", "claude/", ".mkt/control-memory", "scripts/card.sh")


class GeneratorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root, cls.targets = support.installed()
        cls.gen = support.generate_agents(cls.root)
        cls.files = {}
        for aid in support.AGENT_IDS:
            path = os.path.join(cls.root, ".claude", "agents", aid + ".md")
            if os.path.isfile(path):
                with open(path, encoding="utf-8") as f:
                    cls.files[aid] = f.read()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def test_the_installed_generator_writes_five_awake_agents(self):
        self.assertEqual(self.gen.returncode, 0, self.gen.stdout + self.gen.stderr)
        self.assertEqual(sorted(self.files), sorted(support.AGENT_IDS))
        self.assertFalse(os.path.isdir(os.path.join(self.root, "eng", "agents-dormant")))
        self.assertTrue(os.path.isfile(os.path.join(self.root, "eng", "policy", "scopes.yaml")))
        check = support.generate_agents(self.root, "--check")
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertIn("5 agent file(s) and eng/policy/scopes.yaml match", check.stdout)

    def test_the_previews_equal_the_generator(self):
        for aid in support.AGENT_IDS:
            with self.subTest(agent=aid):
                self.assertEqual(support.read(os.path.join(support.PREVIEW_DIR, aid + ".md")), self.files[aid],
                                 "run python3 -m tests.packs_eng.regen_agents")

    def test_scopes_record_block_only_for_the_reviewer(self):
        text = support.read(os.path.join(self.root, "eng", "policy", "scopes.yaml"))
        self.assertIn('trust_lanes: block=L3', text.replace('"', ""))
        self.assertNotIn("pause=L3", text)

    def test_front_matter(self):
        turns = {"eng_lead": 30, "frontend_engineer": 25, "tracking_engineer": 25, "qa_engineer": 25,
                 "code_reviewer": 30}
        for aid, text in self.files.items():
            with self.subTest(agent=aid):
                tools = "Read, Grep, Glob" if aid == "code_reviewer" else "Read, Grep, Glob, Write, Edit"
                self.assertIn("\ntools: %s\n" % tools, text)
                self.assertIn("\nmodel: sonnet\n", text)
                self.assertIn("\nmaxTurns: %d\n" % turns[aid], text)
                self.assertNotIn("Bash", text.split("---", 2)[1])

    def test_the_text_is_the_engineering_text(self):
        for aid, text in self.files.items():
            with self.subTest(agent=aid):
                self.assertIn("HOW YOU WORK IN THIS REPOSITORY", text)
                self.assertIn("eng/cards/<brief_id>.md", text)
                self.assertIn("- deploy: none, site or api-then-site.", text)
                self.assertIn("All 11 keys are required", text)
                self.assertIn("for example E-2026w43-01", text)
                body = text.split("HOW YOU WORK IN THIS REPOSITORY", 1)[1]
                for word in MARKETING_WORDS:
                    self.assertNotIn(word, body, "%s names %s" % (aid, word))
        self.assertIn(RULE1, self.files["frontend_engineer"])
        self.assertIn("THE RESULT CARD YOU CHECK", self.files["code_reviewer"])
        self.assertIn("WHERE YOU RUN", self.files["code_reviewer"])
        self.assertNotIn("WHERE YOU RUN", self.files["qa_engineer"])
        self.assertIn("YOUR ROLE AS THE MAIN SESSION", self.files["eng_lead"])
        self.assertIn("You have no Bash", self.files["tracking_engineer"])
        self.assertIn("how.page.send.p", self.files["tracking_engineer"])
        self.assertIn("privacy., terms., refunds., pay., pro., legal. or how.", self.files["frontend_engineer"])

    def test_writes_are_owner_only(self):
        env = support.clean_env(ROLE="doer")
        p = subprocess.run([sys.executable, os.path.join(self.root, "eng", "core", "gen_agents.py")], cwd=self.root,
                           env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(p.returncode, 2)
        self.assertIn("owner tool", p.stderr)


class MarketingUnchangedTest(unittest.TestCase):
    """A spec without a repository object renders the marketing text, byte for byte."""

    def test_marketing_agent_files(self):
        sp = spec.load_spec(ps.ROOT)
        self.assertNotIn("repository", sp)
        # The model: line follows design/agent-models.json, which a product's model decisions edit.
        models = ex.load_models(os.path.join(ps.ROOT, "design", "agent-models.json"), set(spec.agent_ids(ps.ROOT))) \
            if IN_PRODUCT else None
        rendered = ex.render_all(sp, ["cmo", "budget_controller", "tracking_ops_specialist"], models)
        for aid, text in rendered.items():
            for folder in ("agents-dormant", os.path.join(".claude", "agents")):
                path = os.path.join(ps.ROOT, folder, aid + ".md")
                if os.path.isfile(path):
                    self.assertEqual(support.read(path), text, aid)


if __name__ == "__main__":
    unittest.main()
