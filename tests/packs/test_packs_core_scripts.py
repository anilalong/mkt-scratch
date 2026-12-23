"""The core scripts in the eng layout (eng/core/): card.sh, lock.sh, open_pr.sh and route.sh read the
eng pack's ids, prefix, routines, labels and folders (docs/CONTRACTS.md section 26)."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.packs import support
from tests.skills.fake_gh import FakeGh
from tests.skills.lock_support import (NO_PRS, add_origin, clone, commit, local_state, lock_env, plant_lock,
                                       remote_ref, run_lock, run_parallel)
from tests.skills.helpers import clean_env, git

SLUG = "acme/mkt"   # FakeGh sets GITHUB_REPOSITORY to this
R = "repos/" + SLUG


class EngScriptsCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mkt-packs-core-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "repo")
        os.makedirs(self.root)
        support.install_pack(self.root, "eng")
        support.write_eng_spec(self.root)
        for d in ("eng/cards", "eng/briefs", ".claude/agents"):
            support.write(self.root, d + "/.gitkeep", "")
        support.write(self.root, ".claude/agents/frontend_engineer.md", "---\nname: frontend_engineer\n---\n")
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "install")

    def run_core(self, name, *args, env=None):
        return subprocess.run([os.path.join(self.root, "eng", "core", name)] + list(args), capture_output=True,
                              text=True, env=env or clean_env(), cwd=self.root, timeout=60)


class CardTest(EngScriptsCase):
    def test_today_names_the_eng_folders_and_ids(self):
        p = self.run_core("card.sh", "today", "2026-11-03")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("plan=eng/plan/2026-w45.md", p.stdout)
        self.assertIn("next_brief=E-2026w45-01", p.stdout)
        support.write(self.root, "eng/briefs/E-2026w45-01.md", "x")
        self.assertIn("next_brief=E-2026w45-02", self.run_core("card.sh", "today", "2026-11-03").stdout)

    def test_new_and_validate(self):
        p = self.run_core("card.sh", "new", "E-2026w45-01", "--agent", "frontend_engineer")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("wrote eng/cards/E-2026w45-01.md", p.stdout)
        self.assertIn("eng/core/card.sh validate", p.stdout)
        text = support.read("eng/cards/E-2026w45-01.md", self.root)
        self.assertIn('deploy: ""', text)
        self.assertIn("deploy: one of none, site, api-then-site.", text)
        p = self.run_core("card.sh", "validate", "eng/cards/E-2026w45-01.md")
        self.assertEqual(p.returncode, 1)
        self.assertIn("front matter key 'deploy' is missing or empty", p.stdout)
        support.write(self.root, "eng/cards/E-2026w45-01.md", support.ENG_CARD)
        p = self.run_core("card.sh", "validate", "eng/cards/E-2026w45-01.md")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        p = self.run_core("card.sh", "new", "make-2026-11-03", "--agent", "eng_lead", "--tier", "T0")
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_marketing_ids_are_refused(self):
        p = self.run_core("card.sh", "new", "B-2026w45-01", "--agent", "frontend_engineer")
        self.assertEqual(p.returncode, 2)
        self.assertIn("E-2026w43-01", p.stderr)
        p = self.run_core("card.sh", "new", "sense-2026-11-02", "--agent", "eng_lead")
        self.assertEqual(p.returncode, 2)
        p = self.run_core("card.sh", "rerun", "E-2026w45-01")
        self.assertEqual(p.returncode, 2)
        self.assertIn("no blind reruns", p.stderr)

    def test_hash_and_brief_ids(self):
        p = self.run_core("card.sh", "hash", "E-2026w45-01")
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "none"))
        p = self.run_core("card.sh", "hash", "B-2026w45-01")
        self.assertEqual(p.returncode, 2)


class LockAndPrTest(EngScriptsCase):
    def test_lock_takes_eng_branches_and_lock_routines(self):
        """eng/core/lock.sh writes with git (COMPAT.md item 232): eng/<routine>/<date>/lock, a lock commit
        with the eng prefix, and the eng routines only."""
        bare = add_origin(self.root, self.tmp)
        before = local_state(self.root)
        with FakeGh(NO_PRS) as gh:
            p = run_lock(self.root, ("make", "2026-11-03"), lock_env(gh), core="eng/core")
            self.assertEqual((p.returncode, p.stdout.strip()), (0, "acquired"), p.stderr)
            sha = remote_ref(bare, "eng/make/2026-11-03/lock")
            c = commit(bare, sha)
            self.assertTrue(c["message"].startswith("lock eng/make/2026-11-03/lock\n\nrun "))
            self.assertEqual((c["parents"], c["cz"]), ([remote_ref(bare, "main")], "+0000"))
            self.assertEqual(remote_ref(bare, "claude/make/2026-11-03/lock"), "")
            p = run_lock(self.root, ("plan", "2026-11-03"), lock_env(gh), core="eng/core")
            self.assertEqual(p.stdout.strip(), "acquired", p.stderr)
            self.assertTrue(remote_ref(bare, "eng/plan/2026-11-03/lock"))
            p = run_lock(self.root, ("make", "2026-11-03"), lock_env(gh), core="eng/core")
            self.assertEqual(p.stdout.strip(), "duplicate", p.stderr)
            self.assertEqual(remote_ref(bare, "eng/make/2026-11-03/lock"), sha)
            for args in (("sense", "2026-11-03"), ("fix", "2026-11-03"), ("make plan", "2026-11-03")):
                p = self.run_core("lock.sh", *args, env=gh.env())
                self.assertEqual(p.returncode, 2, args)
                self.assertIn("usage: eng/core/lock.sh <plan|make> <YYYY-MM-DD>", p.stderr)
        self.assertEqual(local_state(self.root), before)

    def test_parallel_eng_takes_and_resumes(self):
        """Six eng sessions take the same lock at once: one acquired; then the same for a stale lock (135
        minutes in eng): one resume."""
        bare = add_origin(self.root, self.tmp)
        clones = [clone(bare, os.path.join(self.tmp, "c%d" % i)) for i in range(6)]
        with FakeGh(NO_PRS) as gh:
            for n in range(4):
                day = "2026-11-%02d" % (n + 3)
                res = run_parallel(clones, ("make", day), lock_env(gh), core="eng/core")
                self.assertEqual(sorted(w for w, _e, _rc in res), ["acquired"] + ["duplicate"] * 5, res)
            for n in range(4):
                day = "2026-11-%02d" % (n + 10)
                old = plant_lock(bare, "eng/make/%s/lock" % day, 140)
                res = run_parallel(clones, ("make", day), lock_env(gh), core="eng/core")
                self.assertEqual(sorted(w for w, _e, _rc in res), ["duplicate"] * 5 + ["resume"], res)
                self.assertEqual(commit(bare, remote_ref(bare, "eng/make/%s/lock" % day))["parents"], [old])

    def test_open_pr_takes_eng_branches_and_eng_labels(self):
        support.write(self.root, "eng/cards/E-2026w45-01.md", support.ENG_CARD)
        routes = [{"method": "GET", "path": R + "/pulls", "body": []},
                  {"method": "POST", "path": R + "/pulls", "body": {"number": 7, "html_url": "u7"}},
                  {"method": "POST", "path": R + "/issues/7/labels", "body": []}]
        base = ["--title", "E-2026w45-01 Event", "--body-file", "eng/cards/E-2026w45-01.md"]
        with FakeGh(routes) as gh:
            p = self.run_core("open_pr.sh", "--branch", "eng/make/2026-11-03/E-2026w45-01", *base,
                              "--label", "T2", "--label", "api-deploy-first", env=gh.env())
            self.assertEqual((p.returncode, p.stdout.strip()), (0, "u7"), p.stderr)
            self.assertEqual(gh.calls_to("POST", R + "/issues/7/labels")[0]["fields"]["labels[]"],
                             ["T2", "api-deploy-first"])
        with FakeGh([]) as gh:
            for extra, needle in ((["--branch", "claude/make/2026-11-03/x"], "must start with eng/"),
                                  (["--branch", "eng/x", "--label", "owner-ok"], "section 11"),
                                  (["--branch", "eng/x", "--label", "friday-batch"], "section 11"),
                                  (["--branch", "eng/x", "--label", "eng-overturned"], "section 11")):
                p = self.run_core("open_pr.sh", *(extra[:2] + base + extra[2:]), env=gh.env())
                self.assertEqual(p.returncode, 1, extra)
                self.assertIn(needle, p.stderr)
            self.assertEqual(gh.calls(), [])


class RouteTest(EngScriptsCase):
    def test_route_reads_the_eng_spec(self):
        p = self.run_core("route.sh", "--action", "research_draft")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["tier"], "T0")


if __name__ == "__main__":
    unittest.main()
