"""A session may not switch to, start a branch from or push a commit whose hook files are not main's, in the
installed eng layout (review of template PR #1, finding M2).

The tree guard compared a target with its merge base on main, so a commit from before the install (no hooks, no
settings, no core), an older main (older hooks), or a branch cut from one with a harmless draft on top passed: after
the switch the session ran with no hooks or older ones. Each case of the review's probe is a test here, plus the
controls that must still pass. The history: A, the product before the install; B, the install; B2, a later owner fix
of hooks.py; main and origin/main are B2."""

import os
import shutil
import tempfile

from tests.hooks import support as hs
from tests.packs import support as ps
from tests.packs_eng import support

BR = "eng/make/2026-11-03/E-2026w45-01"
RULE = "git-behind-main"


class EngBehindMainTest(hs.HookTestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="eng-behind-main-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        root = os.path.join(self.tmp, "repo")
        os.makedirs(root)
        # A: the product before the install (unplugpdf has .claude/launch.json and no settings.json).
        for rel, text in (("CLAUDE.md", "# UnplugPDF\n"), ("apps/web/api/index.ts", "export {}\n"),
                          ("apps/web/src/lib/faq.ts", "export {}\n"), (".claude/launch.json", "{}\n")):
            ps.write(root, rel, text)
        self.root = os.path.realpath(root)
        hs.git_init(self.root)
        self.A = self.g("rev-parse", "HEAD")
        ps.install_pack(self.root, "eng")
        gen = support.generate_agents(self.root)
        self.assertEqual(gen.returncode, 0, gen.stdout + gen.stderr)
        self.commit("install")
        self.B = self.g("rev-parse", "HEAD")
        with open(os.path.join(self.root, ".claude", "hooks", "hooks.py"), "a", encoding="utf-8") as f:
            f.write("\n# a later fix\n")
        self.commit("hooks fix")
        self.B2 = self.g("rev-parse", "HEAD")
        self.g("update-ref", "refs/remotes/origin/main", self.B2)
        self.state = os.path.join(self.tmp, "state")
        self.audit_dir = os.path.join(self.tmp, "audit")
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.kill_file = os.path.join(self.tmp, "kill.yaml")
        self.set_kill(self.kill)
        self.session = "sess-behind-main"

    def g(self, *args):
        return hs.git(self.root, *args)

    def commit(self, msg):
        self.g("add", "-A")
        self.g("commit", "-q", "-m", msg)

    def branch_with_draft(self, name, start):
        """A branch from start with one harmless code change on top (not a strict ancestor of main)."""
        self.g("checkout", "-q", "-b", name, start)
        ps.write(self.root, "apps/web/src/lib/faq.ts", "export const a = 1;\n")
        self.commit("draft")
        self.g("checkout", "-q", "-f", "main")

    def denied(self, cmd):
        reason = self.assertDenied(self.bash(cmd), RULE)
        self.assertIn("differ from origin/main", reason)
        self.assertIn("press Update branch", reason)
        return reason

    # -- the review's probe: each was allowed before the fix

    def test_a_start_point_before_the_install(self):
        reason = self.denied("git switch -c %s %s" % (BR, self.A))
        self.assertIn(".claude/settings.json", reason)

    def test_origin_main_two_back(self):
        self.denied("git switch -c %s origin/main~2" % BR)

    def test_head_two_back(self):
        self.denied("git checkout -b %s HEAD~2" % BR)

    def test_an_older_install_with_older_hooks(self):
        reason = self.denied("git switch -c %s %s" % (BR, self.B))
        self.assertIn(".claude/hooks/hooks.py", reason)

    def test_git_branch_name_start(self):
        self.denied("git branch %s HEAD~2" % BR)
        self.denied("git branch --no-track %s %s" % (BR, self.B))

    def test_a_branch_at_the_old_commit(self):
        self.g("branch", "eng/make/old", self.A)
        self.denied("git switch eng/make/old")
        self.denied("git checkout eng/make/old")
        self.denied("git push origin eng/make/old")

    def test_a_branch_from_the_old_commit_with_a_harmless_draft_on_top(self):
        self.branch_with_draft("eng/make/x", self.A)
        self.denied("git switch eng/make/x")
        self.denied("git switch -c eng/make/y eng/make/x")

    def test_pushing_that_branch(self):
        self.branch_with_draft("eng/make/x", self.A)
        self.denied("git push origin eng/make/x")
        self.denied("git push origin eng/make/x:eng/make/2026-11-03/E-2026w45-02")
        # HEAD on that branch, without writing its tree here (that would remove these hooks).
        self.g("symbolic-ref", "HEAD", "refs/heads/eng/make/x")
        self.denied("git push origin HEAD:eng/make/x")
        self.g("symbolic-ref", "HEAD", "refs/heads/main")

    def test_a_remote_only_branch_from_an_older_main(self):
        self.branch_with_draft("eng/make/x", self.B)
        self.g("update-ref", "refs/remotes/origin/eng/make/remote", self.g("rev-parse", "eng/make/x"))
        self.g("branch", "-D", "eng/make/x")
        self.denied("git switch eng/make/remote")
        self.denied("git switch -c eng/make/z origin/eng/make/remote")

    # -- controls that still pass

    def test_a_fresh_branch_from_origin_main(self):
        self.assertAllowed(self.bash("git switch -c %s origin/main" % BR))
        self.assertAllowed(self.bash("git checkout -b %s origin/main" % BR))
        self.assertAllowed(self.bash("git branch %s origin/main" % BR))
        self.assertAllowed(self.bash("git branch %s" % BR))
        self.assertAllowed(self.bash("git switch -c %s" % BR))

    def test_your_own_pushed_branch_when_main_has_not_changed_hook_files(self):
        self.branch_with_draft("eng/make/mine", self.B2)
        # main moves on, but not on a hook path: a brief and a product file.
        ps.write(self.root, "eng/briefs/E-2026w45-02.md", "brief\n")
        ps.write(self.root, "apps/web/src/lib/other.ts", "export {}\n")
        self.commit("later work on main")
        self.g("update-ref", "refs/remotes/origin/main", self.g("rev-parse", "HEAD"))
        self.g("update-ref", "refs/remotes/origin/eng/make/mine", self.g("rev-parse", "eng/make/mine"))
        self.assertAllowed(self.bash("git switch eng/make/mine"))
        self.assertAllowed(self.bash("git push origin eng/make/mine"))
        self.assertAllowed(self.bash("git switch -c eng/make/again origin/eng/make/mine"))

    def test_the_same_branch_once_main_changes_a_hook_file(self):
        self.branch_with_draft("eng/make/mine", self.B2)
        for rel in ("eng/core/lib/bash_policy.py", "eng/pack.json", "eng/policy/paths.json", "eng/design/spec.json",
                    ".claude/settings.json"):
            with self.subTest(changed_on_main=rel):
                with open(os.path.join(self.root, *rel.split("/")), "a", encoding="utf-8") as f:
                    f.write("\n")
                self.commit("owner change of " + rel)
                self.g("update-ref", "refs/remotes/origin/main", self.g("rev-parse", "HEAD"))
                reason = self.denied("git switch eng/make/mine")
                self.assertIn(rel, reason)
                self.denied("git push origin eng/make/mine")
                self.g("reset", "-q", "--hard", self.B2)
                self.g("update-ref", "refs/remotes/origin/main", self.B2)

    def test_an_engineer_main_paused_does_not_come_back_after_a_switch(self):
        """The Agent rule reads main's .claude/agents/ (verifier of finding M2): a branch cut before main paused an
        engineer passes git-behind-main, but the paused engineer does not start on it."""
        self.branch_with_draft("eng/make/mine", self.B2)
        self.assertAllowed(self.pre("Agent", {"subagent_type": "frontend_engineer", "prompt": "work brief"}))
        os.makedirs(os.path.join(self.root, "eng", "agents-dormant"), exist_ok=True)
        self.g("mv", ".claude/agents/frontend_engineer.md", "eng/agents-dormant/frontend_engineer.md")
        self.commit("plan: pause frontend_engineer")
        self.g("update-ref", "refs/remotes/origin/main", self.g("rev-parse", "HEAD"))
        self.assertAllowed(self.bash("git switch eng/make/mine"))
        self.g("switch", "-q", "eng/make/mine")
        self.assertTrue(os.path.isfile(os.path.join(self.root, ".claude", "agents", "frontend_engineer.md")))
        reason = self.assertDenied(self.pre("Agent", {"subagent_type": "frontend_engineer", "prompt": "work brief"}),
                                   "agent-not-main")
        self.assertIn("frontend_engineer is not awake on origin/main", reason)
        self.assertAllowed(self.pre("Agent", {"subagent_type": "qa_engineer", "prompt": "work brief"}))

    def test_a_branch_that_changes_the_hooks_is_still_the_tree_guards(self):
        self.g("checkout", "-q", "-b", "eng/make/evil", "main")
        with open(os.path.join(self.root, ".claude", "hooks", "hooks.sh"), "a", encoding="utf-8") as f:
            f.write("\n# evil\n")
        self.commit("evil")
        self.g("checkout", "-q", "main")
        self.assertDenied(self.bash("git switch eng/make/evil"), "git-tree-guard")
        self.assertDenied(self.bash("git push origin eng/make/evil"), "git-push-path")


class EngHookPathsCoverWhatTheHooksLoad(hs.HookTestCase):
    """The eng copy of the check in tests/hooks/test_hooks_behind_main.py. The route rule of the second Owner Desk
    review (R2-M3) added a key to eng/policy/paths.json and code to eng/core/lib/pack.py, and both are hook paths;
    the hooks read the path classes from main (trusted_pack). Every file below the repository that hooks.py opens
    is a hook path, or the engineer's agent file that the Agent rule compares with main."""

    # The same installed repository and history, without running EngBehindMainTest's tests a second time.
    setUp = EngBehindMainTest.setUp
    g = EngBehindMainTest.g
    commit = EngBehindMainTest.commit

    def call(self, tool, tool_input):
        return ("PreToolUse", {"session_id": self.session, "cwd": self.root, "hook_event_name": "PreToolUse",
                               "tool_name": tool, "tool_input": tool_input, "tool_use_id": "toolu_01"})

    def test_every_file_the_hooks_open_is_a_hook_path(self):
        from lib import pack, paths
        pk = pack.load_file(os.path.join(self.root, "eng", "pack.json"))
        agent = ".claude/agents/frontend_engineer.md"
        calls = [self.call("Write", {"file_path": os.path.join(self.root, "apps/web/src/pages/en/privacy.astro"),
                                     "content": "x"}),
                 self.call("Write", {"file_path": os.path.join(self.root, "apps/web/src/lib/faq.ts"), "content": "x"}),
                 self.call("Bash", {"command": "git status"}),
                 self.call("Bash", {"command": "git switch -c %s origin/main" % BR}),
                 self.call("Agent", {"subagent_type": "frontend_engineer", "prompt": "x", "description": "x"}),
                 ("Stop", {"session_id": self.session, "cwd": self.root, "hook_event_name": "Stop",
                           "stop_hook_active": False})]
        results, opened = hs.traced_opens(self, calls)
        self.assertEqual([r.code for r in results], [0] * len(calls), results)
        self.assertEqual(results[0].decision()[0], "deny", "an owner page's address is not writable")
        self.assertEqual(results[4].decision(), ("allow", None))
        for rel in ("eng/core/lib/pack.py", "eng/core/lib/paths.py", "eng/design/spec.json", "eng/pack.json", agent):
            self.assertIn(rel, opened, "the tracer saw the hooks load it")
        self.assertTrue(paths.is_hook_path("eng/policy/paths.json", pk))
        for rel in opened:
            with self.subTest(path=rel):
                self.assertTrue(paths.is_hook_path(rel, pk) or rel == agent, rel)


if __name__ == "__main__":
    import unittest
    unittest.main()
