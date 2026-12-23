"""The installed core scripts with the pack's real spec and generated agent files: the steps the
/eng skill runs first (card.sh today, due, new, validate, brief-check, and the one-brief mode of
milestone M1: card.sh due --brief, lock.sh make --brief, which writes with git against a local bare origin)
give what the skill expects."""

import os
import shutil
import subprocess
import tempfile
import unittest

from tests.packs import support as ps
from tests.packs_eng import support
from tests.packs_eng.test_eng_spec import BRIEF
from tests.skills.fake_gh import FakeGh
from tests.skills.helpers import clean_env, git
from tests.skills.lock_support import add_origin, commit, lock_env, remote_ref, run_lock

R = "repos/acme/mkt"   # FakeGh sets GITHUB_REPOSITORY to acme/mkt


class RealCoreScriptsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="eng-real-core-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "repo")
        os.makedirs(self.root)
        ps.install_pack(self.root, "eng")
        gen = support.generate_agents(self.root)
        self.assertEqual(gen.returncode, 0, gen.stdout + gen.stderr)
        ps.write(self.root, "eng/briefs/E-2026w45-01.md", BRIEF)
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "install")

    def core(self, *args, env=None):
        return subprocess.run([os.path.join(self.root, "eng", "core", "card.sh")] + list(args), capture_output=True,
                              text=True, env=env or clean_env(), cwd=self.root, timeout=60)

    def test_brief_check_and_due(self):
        p = self.core("brief-check", "eng/briefs/E-2026w45-01.md")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": []}]) as gh:
            p = self.core("due", "2026-11-03", "--max", "1", env=gh.env())
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("foundation_briefs=no", p.stdout)
        self.assertIn("brief E-2026w45-01 owner=frontend_engineer tier=T2 deadline=2026-11-14 friday_batch=no "
                      "branch=eng/make/2026-11-03/E-2026w45-01 state=new", p.stdout)
        self.assertIn("count=1", p.stdout)

    def test_the_one_brief_mode(self):
        """A make run with the payload brief_id=E-... (decision Y24) checks that brief only and takes its
        own lock beside the item branches."""
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": []}]) as gh:
            p = self.core("due", "2026-11-03", "--brief", "E-2026w45-01", env=gh.env())
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("brief E-2026w45-01 owner=frontend_engineer", p.stdout)
        self.assertIn("branch=eng/make/2026-11-03/E-2026w45-01 state=new", p.stdout)
        bare = add_origin(self.root, self.tmp)
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": []}]) as gh:
            p = run_lock(self.root, ("make", "2026-11-03", "--brief", "E-2026w45-01"), lock_env(gh), core="eng/core")
            self.assertEqual((p.returncode, p.stdout.strip()), (0, "acquired"), p.stderr)
            self.assertEqual(gh.calls(), [], "the lock is written with git; no API call when it is free")
        sha = remote_ref(bare, "eng/make/2026-11-03/E-2026w45-01-lock")
        self.assertTrue(commit(bare, sha)["message"].startswith("lock eng/make/2026-11-03/E-2026w45-01-lock\n"))

    def test_run_cards_of_every_mode(self):
        for card_id, agent, status in (("plan-2026-11-02", "eng_lead", "done"), ("make-2026-11-03", "eng_lead", "no-brief"),
                                       ("fix-2026-11-04", "eng_lead", "failed"),
                                       ("verify-2026-11-05", "qa_engineer", "done")):
            with self.subTest(card=card_id):
                p = self.core("new", card_id, "--agent", agent, "--tier", "T0", "--status", status)
                self.assertEqual(p.returncode, 0, p.stderr)
                text = ps.read("eng/cards/%s.md" % card_id, self.root)
                self.assertIn("- gate_results: Each session check (the pnpm command)", text)
        p = self.core("validate", "eng/cards/make-2026-11-03.md")
        self.assertEqual(p.returncode, 1)  # deploy is still empty
        ps.write(self.root, "eng/cards/make-2026-11-03.md",
                 ps.read("eng/cards/make-2026-11-03.md", self.root).replace('deploy: ""', "deploy: none"))
        p = self.core("validate", "eng/cards/make-2026-11-03.md")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_today(self):
        p = self.core("today", "2026-11-02")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("plan=eng/plan/2026-w45.md", p.stdout)
        self.assertIn("next_brief=E-2026w45-02", p.stdout)


if __name__ == "__main__":
    unittest.main()
