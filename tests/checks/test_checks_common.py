import os
import unittest
from unittest import mock

from tests.checks.gitrepo import TempRepo

from checks import common  # noqa: E402  (scripts/ is on sys.path through gitrepo)


def tearDownModule():
    TempRepo.cleanup_template()


class ChangedFilesTest(unittest.TestCase):
    def setUp(self):
        self.repo = TempRepo.from_template()
        self.cwd = os.getcwd()
        os.chdir(self.repo.path)

    def tearDown(self):
        os.chdir(self.cwd)
        self.repo.close()

    def changes(self):
        return dict((c.path, c) for c in common.changed_files(self.repo.sha("main"), self.repo.sha("HEAD")))

    def test_statuses_and_renames(self):
        self.repo.branch("claude/plan/x")
        self.repo.wake("cmo")                                   # pure rename
        self.repo.wake("head_pmm")
        self.repo.append(".claude/agents/head_pmm.md", "edit\n")  # rename + edit
        self.repo.write("drafts/new file é.md", "x\n")       # add, space and non-ASCII name
        self.repo.append("memory/01-product-facts.md", "y\n")    # modify
        self.repo.rm("memory/INDEX.md")                           # delete
        self.repo.commit()
        ch = self.changes()
        self.assertTrue(ch[".claude/agents/cmo.md"].is_pure_rename)
        self.assertEqual(ch[".claude/agents/cmo.md"].old_path, "agents-dormant/cmo.md")
        self.assertEqual(ch[".claude/agents/head_pmm.md"].status, "A")
        self.assertEqual(ch["agents-dormant/head_pmm.md"].status, "D")
        self.assertEqual(ch["drafts/new file é.md"].status, "A")
        self.assertEqual(ch["memory/01-product-facts.md"].status, "M")
        self.assertEqual(ch["memory/INDEX.md"].status, "D")

    def test_diff_is_against_the_merge_base(self):
        self.repo.branch("claude/make/x")
        self.repo.write("drafts/a.md", "a\n")
        self.repo.commit()
        self.repo.checkout("main")
        self.repo.write("scripts/x.sh", "changed on main later\n")
        self.repo.commit("main moves on")
        self.repo.checkout("claude/make/x")
        self.assertEqual(sorted(self.changes()), ["drafts/a.md"])

    def test_list_dir_and_show(self):
        self.repo.wake("cmo")
        sha = self.repo.commit()
        self.assertEqual(common.list_dir(sha, ".claude/agents"), [".gitkeep", "cmo.md"])
        self.assertIsNone(common.show(sha, "nope.md"))
        self.assertIn("name: cmo", common.show(sha, ".claude/agents/cmo.md"))

    def test_numstat_binary(self):
        self.repo.branch("claude/make/x")
        with open(os.path.join(self.repo.path, "drafts", "img.bin"), "wb") as f:
            f.write(b"\x00\x01\x02" * 100)
        self.repo.append("memory/01-product-facts.md", "a\nb\n")
        self.repo.commit()
        base, head = self.repo.sha("main"), self.repo.sha("HEAD")
        self.assertIsNone(common.numstat(base, head, "drafts/img.bin"))
        self.assertEqual(common.numstat(base, head, "memory/01-product-facts.md"), (2, 0))

    def test_pr_context_rejects_unknown_commit(self):
        with mock.patch.dict(os.environ, {"BASE_SHA": "f" * 40, "HEAD_SHA": self.repo.sha()}):
            with self.assertRaises(common.CheckError):
                common.pr_context()
        with mock.patch.dict(os.environ, {"BASE_SHA": "", "HEAD_SHA": self.repo.sha()}):
            with self.assertRaises(common.CheckError):
                common.pr_context()


class EnvHelpersTest(unittest.TestCase):
    def test_labels(self):
        cases = [
            ('[\n  "memory",\n  "T2"\n]', ["memory", "T2"]),
            ("[]", []),
            ("", []),
            ("not json", []),
            ('[{"name": "memory"}]', ["memory"]),
            ('"memory"', ["memory"]),
            ("{}", []),
        ]
        for raw, want in cases:
            with mock.patch.dict(os.environ, {"PR_LABELS": raw}):
                self.assertEqual(common.labels(), want, raw)

    def test_branch_kind(self):
        self.assertEqual(common.branch_kind("claude/intake/2026-10-20"), "intake")
        self.assertEqual(common.branch_kind("claude/plan/2026-10-20"), "plan")
        self.assertEqual(common.branch_kind("claude/make/2026-10-20/B-2026w43-01"), "claude")
        self.assertEqual(common.branch_kind("claude/planx"), "claude")
        self.assertEqual(common.branch_kind("main"), "owner")
        self.assertEqual(common.branch_kind("claudex/a"), "owner")

    def test_head_ref_strips_refs_heads(self):
        with mock.patch.dict(os.environ, {"HEAD_REF": "refs/heads/claude/plan/x"}):
            self.assertEqual(common.head_ref(), "claude/plan/x")

    def test_now_date(self):
        env = dict(os.environ)
        env.pop("GITHUB_ACTIONS", None)
        env["NOW_DATE"] = "2027-01-02"
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(common.now_date().isoformat(), "2027-01-02")
        env["GITHUB_ACTIONS"] = "true"
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(common.now_date(), common.today_utc())
        env.pop("GITHUB_ACTIONS")
        env["NOW_DATE"] = "02/01/2027"
        with mock.patch.dict(os.environ, env, clear=True):
            with self.assertRaises(common.CheckError):
                common.now_date()

    def test_summary_written_when_set(self):
        import tempfile
        d = tempfile.mkdtemp()
        path = os.path.join(d, "summary.md")
        try:
            import contextlib
            import io
            with mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": path}), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(common.not_applicable("x-check", "nothing to do"), 0)
            with open(path) as f:
                self.assertIn("Not applicable: nothing to do.", f.read())
        finally:
            import shutil
            shutil.rmtree(d)


if __name__ == "__main__":
    unittest.main()
