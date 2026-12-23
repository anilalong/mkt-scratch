"""The hooks check what git add, git commit and git push carry, in the installed eng layout (review finding:
the pnpm rule limits only the command line).

Every allowed pnpm command runs files a session may write (tests, e2e specs, the budget configs, the Astro config), so a
file on disk can change without the Write tool. The probe of the review wrote .github/workflows/evil.yml and
eng/policy/paths.json that way and then ran git add, git commit and git push: all were allowed. These tests change the
files directly on disk, as such code would, and expect a denial at each step. The Bash sandbox of the eng settings is
the lock that keeps the hooks themselves from being rewritten; the last test checks its settings."""

import json
import os

from tests.hooks import support as hs
from tests.packs import support as ps
from tests.packs_eng.test_eng_hooks_real_spec import RealSpecHookCase

BRANCH = "eng/make/2026-10-21/E-2026w43-01"


class PathRulesTest(RealSpecHookCase):
    def setUp(self):
        super(PathRulesTest, self).setUp()
        hs.git(self.root, "checkout", "-q", "-b", BRANCH)

    def write(self, rel, text="x\n"):
        ps.write(self.root, rel, text)

    def commit_all(self, msg="change"):
        hs.git(self.root, "add", "-A")
        hs.git(self.root, "commit", "-q", "-m", msg)

    def test_the_probe_git_add_of_owner_files_is_denied(self):
        self.write(".github/workflows/evil.yml", "on: push\n")
        self.write("eng/policy/paths.json", "{}\n")
        for cmd in ("git add .github/workflows/evil.yml", "git add eng/policy/paths.json", "git add -A",
                    "git add .", "git add -- .github"):
            with self.subTest(cmd=cmd):
                reason = self.assertDenied(self.bash(cmd), "git-stage-path")
                self.assertIn("restore", reason)

    def test_a_rewritten_hook_file_cannot_be_staged(self):
        with open(os.path.join(self.root, ".claude", "hooks", "hooks.py"), "a", encoding="utf-8") as f:
            f.write("\n# changed by a test\n")
        self.assertDenied(self.bash("git add .claude/hooks/hooks.py"), "git-stage-path")
        self.assertDenied(self.bash("git add -u"), "git-stage-path")
        self.assertDenied(self.bash("git commit -am x"), "git-stage-path")

    def test_code_paths_stage_and_commit(self):
        self.write("apps/web/src/lib/faq.ts", "export const a = 1;\n")
        self.write("eng/cards/E-2026w45-01.md", ps.ENG_CARD)
        self.assertAllowed(self.bash("git add apps packages e2e eng/cards eng/memory .lighthouserc.json .size-limit.mjs"))
        self.assertAllowed(self.bash("git add -u"))
        hs.git(self.root, "add", "apps", "eng/cards")
        self.assertAllowed(self.bash('git commit -m "E-2026w43-01 change"'))

    def test_an_owner_file_in_the_index_cannot_be_committed(self):
        # Code that writes .git/index directly could stage it; the commit still stops.
        self.write("apps/web/api/index.ts", "export const leak = 1;\n")
        hs.git(self.root, "add", "apps/web/api/index.ts")
        reason = self.assertDenied(self.bash("git commit -m x"), "git-stage-path")
        self.assertIn("apps/web/api/index.ts", reason)

    def test_commit_with_a_path_takes_the_working_tree(self):
        self.write("CLAUDE.md", "# changed\n")
        self.assertAllowed(self.bash("git commit -m x"))  # nothing of it is staged
        self.assertDenied(self.bash("git commit -m x -- CLAUDE.md"), "git-stage-path")
        self.assertDenied(self.bash("git commit -m x CLAUDE.md"), "git-stage-path")
        self.assertDenied(self.bash("git commit -a -m x"), "git-stage-path")

    def test_a_symbolic_link_cannot_be_staged(self):
        os.makedirs(os.path.join(self.root, "apps", "web", "src", "lib"), exist_ok=True)
        os.symlink("/etc/passwd", os.path.join(self.root, "apps", "web", "src", "lib", "link.ts"))
        self.assertDenied(self.bash("git add apps"), "git-stage-path")

    def test_plan_paths_only_on_a_plan_branch(self):
        self.write("eng/plan/2026w43.md", "plan\n")
        self.assertDenied(self.bash("git add eng/plan"), "git-stage-path")
        hs.git(self.root, "checkout", "-q", "-b", "eng/plan/2026-10-19/week", "main")
        self.assertAllowed(self.bash("git add eng/plan"))

    def test_the_probe_push_of_owner_changes_is_denied(self):
        # The files changed on disk and were committed outside the hook (a test can run git).
        self.write(".github/workflows/evil.yml", "on: push\n")
        self.write("eng/policy/paths.json", "{}\n")
        self.commit_all()
        for cmd in ("git push origin HEAD:%s" % BRANCH, "git push origin %s" % BRANCH,
                    "git push -u origin HEAD:refs/heads/%s" % BRANCH):
            with self.subTest(cmd=cmd):
                reason = self.assertDenied(self.bash(cmd), "git-push-path")
                self.assertIn(".github/workflows/evil.yml", reason)
        self.assertDenied(self.bash("git push origin HEAD:main"), "bash-git-push")

    def test_a_later_commit_does_not_hide_an_earlier_owner_change(self):
        self.write("apps/web/api/index.ts", "export const leak = 1;\n")
        self.commit_all("one")
        self.write("apps/web/src/lib/faq.ts", "export const a = 2;\n")
        self.commit_all("two")
        self.assertDenied(self.bash("git push origin HEAD:%s" % BRANCH), "git-push-path")

    def test_a_code_change_pushes(self):
        self.write("apps/web/src/lib/faq.ts", "export const a = 2;\n")
        self.write("eng/cards/E-2026w45-01.md", ps.ENG_CARD)
        self.commit_all()
        self.assertAllowed(self.bash("git push origin HEAD:%s" % BRANCH))

    def test_plan_paths_push_only_to_a_plan_branch(self):
        self.write("eng/briefs/E-2026w43-02.md", "brief\n")
        self.commit_all()
        reason = self.assertDenied(self.bash("git push origin HEAD:%s" % BRANCH), "git-push-path")
        self.assertIn("eng/briefs/E-2026w43-02.md", reason)
        self.assertAllowed(self.bash("git push origin HEAD:eng/plan/2026-10-19/week"))

    def test_a_rewritten_path_classes_file_opens_nothing(self):
        # Code could rewrite eng/policy/paths.json on disk so that every path is code. The rules read main's copy.
        self.write("eng/policy/paths.json", json.dumps({"schema": 1, "classes": {"code": ["**"]}}))
        self.write(".github/workflows/evil.yml", "on: push\n")
        self.assertDenied(self.bash("git add .github/workflows/evil.yml"), "git-stage-path")
        self.assertDenied(self.pre("Write", {"file_path": os.path.join(self.root, ".github", "workflows", "x.yml"),
                                             "content": "x"}), "write-path")
        self.commit_all()
        self.assertDenied(self.bash("git push origin HEAD:%s" % BRANCH), "git-push-path")

    def test_a_kill_row_still_denies_first(self):
        self.set_kill("kill-all.yaml")
        self.assertDenied(self.bash("git add -A"), "kill-switch")


class SandboxSettingsTest(RealSpecHookCase):
    """The Bash sandbox of the eng settings: what a pnpm command runs cannot write the hooks, the git metadata, the
    core, the policy, the workflows or the scripts, and cannot fall back to an unsandboxed run (not verified in the
    cloud image: eng/COMPAT.md row EF7)."""

    def test_the_sandbox_settings(self):
        with open(os.path.join(self.root, ".claude", "settings.json"), encoding="utf-8") as f:
            settings = json.load(f)
        box = settings.get("sandbox") or {}
        self.assertIs(box.get("enabled"), True)
        self.assertIs(box.get("failIfUnavailable"), True)
        self.assertIs(box.get("allowUnsandboxedCommands"), False)
        deny = box.get("filesystem", {}).get("denyWrite", [])
        for p in (".claude", ".git", ".github", "eng/core", "eng/pack.json", "eng/policy", "scripts"):
            self.assertIn(p, deny)
        # The live site too: pnpm e2e:live runs in the verify environment only (a hook rule), and the doer
        # environment's own network list blocks the site anyway (eng/runbooks/environments.md).
        self.assertEqual(box.get("network", {}).get("allowedDomains"), ["registry.npmjs.org", "unplugpdf.com", "staging.unplugpdf.com"])
        # A sandboxed pnpm needs the project folder, /tmp and its own folders, and no wider (2026-11-07,
        # tested with sandbox-runtime 0.0.81). /root/.local itself stays out: /root/.local/bin comes first on PATH.
        allow = box.get("filesystem", {}).get("allowWrite", [])
        for p in (".", "/tmp", "/root/.cache", "/root/.local/share/pnpm", "/root/.local/state"):
            self.assertIn(p, allow)
        for p in ("/", "~", "/root", "~/.local", "/root/.local", "/root/.local/bin", "/usr/local/bin"):
            self.assertNotIn(p, allow)
        for cmd in box.get("excludedCommands", []):
            self.assertFalse(cmd.startswith("pnpm"), cmd)
        self.assertIn("git *", box.get("excludedCommands", []))


if __name__ == "__main__":
    import unittest
    unittest.main()
