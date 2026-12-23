"""Milestone M1 in the eng layout (eng/core/): the one-brief lock takes E- brief ids and eng/ branches (lock.sh
writes with git, here against a local bare origin), and owner_merge's agent prefix of a repository with the
eng pack is eng/."""

import json
import os

from tests.packs import support  # noqa: F401  (puts scripts/ on sys.path)
from tests.packs.test_packs_core_scripts import EngScriptsCase
from tests.skills.fake_gh import FakeGh
from tests.skills.lock_support import NO_PRS, add_origin, commit, lock_env, plant_lock, remote_ref, run_lock

import owner_merge  # noqa: E402

DAY = "2026-11-03"


class EngOneBriefLockTest(EngScriptsCase):
    def lock(self, gh, *args, **kw):
        return run_lock(self.root, args, lock_env(gh, **kw), core="eng/core")

    def test_the_one_brief_lock_is_an_eng_branch(self):
        bare = add_origin(self.root, self.tmp)
        with FakeGh(NO_PRS) as gh:
            p = self.lock(gh, "make", DAY, "--brief", "E-2026w45-01")
            self.assertEqual((p.returncode, p.stdout.strip()), (0, "acquired"), p.stderr)
            sha = remote_ref(bare, "eng/make/%s/E-2026w45-01-lock" % DAY)
            self.assertTrue(commit(bare, sha)["message"].startswith("lock eng/make/%s/E-2026w45-01-lock\n" % DAY))
            for args in (("make", DAY, "--brief", "B-2026w45-01"), ("plan", DAY, "--brief", "E-2026w45-01")):
                with self.subTest(args=args):
                    p = self.run_core("lock.sh", *args, env=gh.env())
                    self.assertEqual(p.returncode, 2, p.stdout + p.stderr)

    def test_a_daily_eng_run_at_90_minutes_still_holds_the_day(self):
        """Review finding: the lock age was 60 minutes, but an eng session runs up to 120. The stale age is the
        pack's budget plus 15 minutes (135 for eng), for the one-brief wait and for a takeover."""
        bare = add_origin(self.root, self.tmp)
        for minutes, want in ((90, "duplicate"), (134, "duplicate"), (140, "acquired")):
            with self.subTest(minutes=minutes), FakeGh(NO_PRS) as gh:
                plant_lock(bare, "eng/make/%s/lock" % DAY, minutes)
                p = self.lock(gh, "make", DAY, "--brief", "E-2026w45-01")
                self.assertEqual((p.returncode, p.stdout.strip()), (0, want), p.stderr)

    def test_a_daily_eng_lock_at_90_minutes_is_not_stale(self):
        bare = add_origin(self.root, self.tmp)
        ref = "eng/make/%s/lock" % DAY
        for minutes, want in ((90, "duplicate"), (134, "duplicate"), (140, "resume")):
            with self.subTest(minutes=minutes), FakeGh(NO_PRS) as gh:
                old = plant_lock(bare, ref, minutes)
                p = self.lock(gh, "make", DAY)
                self.assertEqual((p.returncode, p.stdout.strip()), (0, want), p.stderr)
                if want == "resume":
                    c = commit(bare, remote_ref(bare, ref))
                    self.assertEqual(c["parents"], [old])
                    self.assertTrue(c["message"].startswith("lock %s resume\n\nrun " % ref))
                else:
                    self.assertEqual(remote_ref(bare, ref), old)

    def test_a_marketing_lock_commit_has_no_eng_age(self):
        """A lock commit must start with "lock eng/" in the eng pack: any other has no usable age."""
        bare = add_origin(self.root, self.tmp)
        with FakeGh(NO_PRS) as gh:
            plant_lock(bare, "eng/make/%s/lock" % DAY, 500, message="lock claude/make/%s/lock" % DAY)
            p = self.lock(gh, "make", DAY)
            self.assertEqual(p.stdout.strip(), "duplicate", p.stderr)
            self.assertIn("no usable age", p.stderr)

    def test_due_brief_takes_eng_ids_only(self):
        p = self.run_core("card.sh", "due", DAY, "--brief", "B-2026w45-01")
        self.assertEqual(p.returncode, 2)
        self.assertIn("E-2026w43-01", p.stderr)

    def test_request_check_says_the_module_is_not_installed(self):
        p = self.run_core("card.sh", "request-check", "drafts/eng-requests/B-2026w45-01.md")
        self.assertEqual(p.returncode, 2)
        self.assertIn("eng/core/lib/eng_request.py", p.stderr)


class OwnerMergePrefixTest(EngScriptsCase):
    def test_the_eng_pack_file_names_the_agent_prefix(self):
        with open(os.path.join(self.root, "eng", "pack.json"), encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(owner_merge.agent_prefixes({"pack.json": None, "eng/pack.json": text}), ["eng/"])
        self.assertEqual(json.loads(text)["branch_prefix"], "eng/")
