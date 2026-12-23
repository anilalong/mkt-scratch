"""The hooks in a repository with the eng pack installed (the layout template_sync.sh --pack eng
writes): the core is eng/core/, the values come from eng/pack.json (docs/CONTRACTS.md section 26)."""

import json
import os
import shutil
import tempfile
import unittest

from tests.hooks import support as hs
from tests.packs import support

T0 = 1793000000  # a fixed clock, 2026-10-26


class EngHookCase(hs.HookTestCase):
    """hs.HookTestCase with the eng layout instead of the marketing copy."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mkt-packs-hooks-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        root = os.path.join(self.tmp, "repo")
        os.makedirs(root)
        support.install_pack(root, "eng")
        support.write_eng_spec(root)
        for d in ("eng/cards", "eng/briefs", "eng/plan", "eng/memory", "eng/ledger/audit", ".claude/agents",
                  "apps/web/src/pages", "apps/web/api"):
            os.makedirs(os.path.join(root, *d.split("/")), exist_ok=True)
        support.write(root, "CLAUDE.md", "# UnplugPDF\n")
        support.write(root, "apps/web/api/index.ts", "export {}\n")
        for aid in ("frontend_engineer", "qa_engineer", "tracking_engineer"):
            support.write(root, ".claude/agents/%s.md" % aid, "---\nname: %s\n---\n" % aid)
        self.root = os.path.realpath(root)
        hs.git_init(self.root)
        self.state = os.path.join(self.tmp, "state")
        self.audit_dir = os.path.join(self.tmp, "audit")
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.kill_file = os.path.join(self.tmp, "kill.yaml")
        self.set_kill(self.kill)
        self.session = "sess-%s" % self.id().rsplit(".", 1)[-1][:40]


class EngHooksTest(EngHookCase):
    def test_pnpm_commands(self):
        self.assertAllowed(self.bash("pnpm lint"))
        self.assertAllowed(self.bash("pnpm e2e --project=chromium e2e/home.spec.ts"))
        self.assertDenied(self.bash("pnpm add left-pad"), "bash-pnpm")
        self.assertDenied(self.bash("pnpm cf:deploy"), "bash-pnpm")
        self.assertDenied(self.bash("npx playwright test"), "bash-command")
        self.assertDenied(self.bash("node scripts/build-og.mjs"), "bash-command")
        self.assertDenied(self.bash("wrangler deploy"), "bash-command")

    def test_e2e_live_needs_the_verify_environment(self):
        reason = self.assertDenied(self.bash("pnpm e2e:live"), "bash-pnpm")
        self.assertIn("verify", reason)
        self.assertDenied(self.bash("pnpm e2e:live", env=self.env(ENG_MODE="doer")), "bash-pnpm")
        self.assertAllowed(self.bash("pnpm e2e:live", env=self.env(ENG_MODE="verify")))

    def test_branches_and_scripts(self):
        self.assertAllowed(self.bash("git checkout -b eng/make/2026-11-03/E-2026w45-01"))
        self.assertDenied(self.bash("git checkout -b claude/make/2026-11-03/x"), "bash-git")
        self.assertAllowed(self.bash("eng/core/card.sh today"))
        self.assertDenied(self.bash("eng/core/route.py"), "bash-script")
        self.assertDenied(self.bash("scripts/card.sh today"), "bash-command")

    def test_write_paths_follow_the_eng_classes(self):
        for rel in ("apps/web/src/pages/x.astro", "apps/web/src/lib/events.ts", "eng/cards/E-2026w45-01.md",
                    "e2e/home.spec.ts"):
            with self.subTest(path=rel):
                self.assertAllowed(self.pre("Write", {"file_path": os.path.join(self.root, rel), "content": "x"}))
        for rel in ("apps/web/api/index.ts", "CLAUDE.md", "eng/pack.json", "eng/policy/paths.json",
                    ".claude/settings.json", "eng/ledger/audit/x.tsv", "eng/cards/E-2026w45-01.failed",
                    "package.json", "scripts/build-og.mjs", "drafts/a.md"):
            with self.subTest(path=rel):
                self.assertDenied(self.pre("Write", {"file_path": os.path.join(self.root, rel), "content": "x"}),
                                  "write-path")

    def test_budget_is_600_calls(self):
        os.makedirs(self.state, exist_ok=True)
        with open(os.path.join(self.state, "budget-%s.json" % self.session), "w") as f:
            json.dump({"first": T0, "count": 599}, f)
        env = self.env(MKT_NOW=str(T0 + 60))
        self.assertAllowed(self.bash("pnpm lint", env=env))           # call 600
        reason = self.assertDenied(self.bash("pnpm lint", env=env), "budget")  # call 601
        self.assertIn("the limit is 600", reason)

    def test_budget_is_120_minutes(self):
        self.assertAllowed(self.bash("pnpm lint", env=self.env(MKT_NOW=str(T0))))
        self.assertAllowed(self.bash("pnpm lint", env=self.env(MKT_NOW=str(T0 + 119 * 60))))
        reason = self.assertDenied(self.bash("pnpm lint", env=self.env(MKT_NOW=str(T0 + 120 * 60))), "budget")
        self.assertIn("the limit is 120 minutes", reason)

    def test_kill_row_on_eng_lead_stops_the_main_session(self):
        self.set_kill("rows:\n  - scope: agent\n    target: eng_lead\n    reason: drill\n", raw=True)
        self.assertDenied(self.bash("pnpm lint"), "kill-switch")
        self.assertAllowed(self.bash("pnpm lint", agent_type="frontend_engineer"))

    def test_kill_row_on_a_marketing_role_does_not_touch_eng(self):
        self.set_kill("rows:\n  - scope: agent\n    target: chief_of_staff\n    reason: drill\n", raw=True)
        self.assertAllowed(self.bash("pnpm lint"))

    def test_audit_lines_go_under_eng(self):
        env = self.env(MKT_AUDIT_DIR=None)
        self.assertAllowed(self.bash("pnpm lint", env=env))
        self.post("Bash", {"command": "pnpm lint"}, env=env)
        found = self.files_under(os.path.join(self.root, "eng", "ledger", "audit"))
        self.assertEqual(len(found), 1, found)
        self.assertFalse(os.path.exists(os.path.join(self.root, "ledger")))

    def test_stop_validates_eng_cards(self):
        support.write(self.root, "eng/cards/E-2026w45-01.md", support.ENG_CARD.replace("deploy: site\n", ""))
        out = self.stop()
        self.assertEqual(out.code, 0, out)
        block = out.json()
        self.assertEqual(block["decision"], "block")
        self.assertIn("front matter key 'deploy' is missing or empty", block["reason"])
        support.write(self.root, "eng/cards/E-2026w45-01.md", support.ENG_CARD)
        self.assertIsNone(self.stop().json())

    def test_a_second_pack_file_denies_every_call(self):
        support.write(self.root, "pack.json", support.read("pack.json"))
        self.assertDenied(self.bash("pnpm lint"), "hook-error")

    def test_a_pack_file_with_a_bad_core_denies_every_call(self):
        data = json.loads(support.read("eng/pack.json", self.root))
        data["core"] = "scripts"
        support.write(self.root, "eng/pack.json", json.dumps(data))
        self.assertDenied(self.bash("pnpm lint"), "hook-error")

    def test_local_sessions_are_not_affected(self):
        """The owner's own machine: no ROLE, not in the cloud: the hooks allow everything."""
        env = self.env(ROLE=None)
        self.assertAllowed(self.bash("npx anything", env=env))


if __name__ == "__main__":
    unittest.main()
