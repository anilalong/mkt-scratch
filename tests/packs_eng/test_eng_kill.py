"""eng-kill in the installed layout (plan 9.1, E6): only the owner clears a kill row
(eng_common.py require-owner-actor), and the template's row writer kill_apply.py works with the eng
spec and writes control/kill.yaml on control-state (packs/eng/WORKFLOWS.md)."""

from tests.control_lib.fakes import FakeGh
from tests.packs_eng import wf_support as s


class OwnerActorTest(s.InstalledCase):
    def require(self, **env):
        return self.run_script("eng_common.py", "require-owner-actor", **env)

    def test_only_the_owner_passes(self):
        p = self.require(ENG_OWNER_LOGIN=s.OWNER, GITHUB_ACTOR="Owner-Login", GITHUB_TRIGGERING_ACTOR=s.OWNER)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        for env in (dict(GITHUB_ACTOR=s.BOT, GITHUB_TRIGGERING_ACTOR=s.BOT),
                    dict(GITHUB_ACTOR=s.OWNER, GITHUB_TRIGGERING_ACTOR=s.BOT),
                    dict(GITHUB_ACTOR=s.BOT, GITHUB_TRIGGERING_ACTOR=s.OWNER),
                    dict(GITHUB_ACTOR="", GITHUB_TRIGGERING_ACTOR="")):
            with self.subTest(env=env):
                p = self.require(ENG_OWNER_LOGIN=s.OWNER, **env)
                self.assertEqual(p.returncode, 1)
                self.assertIn("::error title=owner only::", p.stdout)

    def test_no_owner_variable_fails(self):
        p = self.require(ENG_OWNER_LOGIN=None, GITHUB_ACTOR=s.OWNER)
        self.assertEqual(p.returncode, 1)
        self.assertIn("ENG_OWNER_LOGIN", p.stdout)


class KillApplyTest(s.InstalledCase):
    def apply(self, fake=None, *args, **env):
        base = {"KILL_ACTION": "add", "KILL_SCOPE": "all", "KILL_TARGET": "", "KILL_AGENTS": "",
                "KILL_REASON": "drill"}
        base.update(env)
        return self.run_script("kill_apply.py", *args, fake=fake, **base)

    def test_the_dry_run_checks_eng_agent_ids(self):
        self.assertEqual(self.apply(None, "--dry-run").returncode, 0)
        self.assertEqual(self.apply(None, "--dry-run", KILL_SCOPE="agent", KILL_TARGET="frontend_engineer").returncode, 0)
        p = self.apply(None, "--dry-run", KILL_SCOPE="agent", KILL_TARGET="chief_of_staff")
        self.assertEqual(p.returncode, 1)
        self.assertIn("agent id", p.stderr)
        self.assertEqual(self.apply(None, "--dry-run", KILL_REASON="").returncode, 1)

    def test_an_add_writes_the_row_on_control_state(self):
        files = {"control-state:control/kill.yaml": {"content": "rows: []\n", "sha": "s1"}}
        routes = [{"method": "GET", "path": s.R + "/git/commits/c1", "status": 404, "body": {"message": "x"}}]
        with FakeGh(routes, files) as fake:
            p = self.apply(fake)
            text = fake.file("control-state:control/kill.yaml")
            commits = fake.state()["commits"]
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("scope: all", text)
        self.assertIn("reason: drill", text)
        self.assertTrue(commits[0]["message"].startswith("kill: "))
