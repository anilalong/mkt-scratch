"""The hooks refuse a branch whose hook files are not main's (review of template PR #1, finding M2), in the
marketing layout.

The tree guard compared a branch with its merge base on main. A branch that changes nothing since it left an older
main passed, and after the switch the session ran that main's hooks.py and scripts/lib. The routines switch to
existing branches (Make state=pushed, the Thursday refresh, rework, the T0 branch): such a branch is now refused with
rule git-behind-main, whose message tells the routine to skip it and the owner to press Update branch."""

import os

from tests.hooks import support

RULE = "git-behind-main"
OLD = "claude/make/2026-10-20/B-2026w43-01"


class BehindMain(support.HookTestCase):
    def setUp(self):
        super(BehindMain, self).setUp()
        support.write(self.root, "agents-dormant/content_writer.md", "---\nname: content_writer\n---\nbody\n")
        support.git_init(self.root)
        self.cut = self.g("rev-parse", "HEAD")
        # A Make branch cut from this main, with its draft and card.
        self.g("checkout", "-q", "-b", OLD)
        support.write(self.root, "drafts/B-2026w43-01.md", "draft\n")
        self.commit("B-2026w43-01 draft")
        self.g("checkout", "-q", "main")
        self.g("update-ref", "refs/remotes/origin/" + OLD, self.g("rev-parse", OLD))

    def g(self, *args):
        return support.git(self.root, *args)

    def commit(self, msg):
        self.g("add", "-A")
        self.g("commit", "-q", "-m", msg)

    def main_changes(self, rel, text="\n# changed on main\n"):
        with open(os.path.join(self.root, *rel.split("/")), "a", encoding="utf-8") as f:
            f.write(text)
        self.commit("owner change of " + rel)

    def denied(self, cmd, path=None):
        reason = self.assertDenied(self.bash(cmd), RULE)
        self.assertIn("differ from origin/main", reason)
        self.assertIn("Skip this branch, and ask the owner to press Update branch", reason)
        if path:
            self.assertIn(path, reason)
        return reason

    def test_a_branch_from_before_a_hook_fix_is_refused(self):
        for rel in (".claude/hooks/hooks.py", ".claude/hooks/hooks.sh", ".claude/settings.json",
                    "scripts/lib/bash_policy.py", "design/spec.json"):
            with self.subTest(changed_on_main=rel):
                self.main_changes(rel, "\n" if rel.endswith(".json") else "\n# fix\n")
                self.denied("git switch " + OLD, rel)
                self.denied("git checkout " + OLD, rel)
                self.denied("git switch -c claude/make/2026-10-21/B-2026w43-01 origin/" + OLD, rel)
                self.denied("git branch claude/make/x " + OLD, rel)
                self.denied("git push origin " + OLD, rel)
                self.g("reset", "-q", "--hard", self.cut)

    def test_a_pack_file_or_settings_file_only_main_or_only_the_branch_has(self):
        with open(os.path.join(support.REPO, "pack.json"), encoding="utf-8") as f:
            support.write(self.root, "pack.json", f.read())      # the marketing pack file, valid
        self.commit("main gets a pack file")
        self.denied("git switch " + OLD, "pack.json")
        self.g("reset", "-q", "--hard", self.cut)
        # The other way: the start point holds a file main lacks (an older main that still had it).
        support.write(self.root, ".claude/settings.local.json", "{}\n")
        self.commit("an older main with a local settings file")
        old_main = self.g("rev-parse", "HEAD")
        self.g("rm", "-q", ".claude/settings.local.json")
        self.commit("main drops it")
        self.denied("git switch -c claude/make/y %s" % old_main, ".claude/settings.local.json")

    def test_the_old_branch_passes_while_main_changes_no_hook_file(self):
        for rel in ("drafts/other.md", "docs/notes.md", "runbooks/x.md", "scripts/card.py", "COMPAT.md"):
            support.write(self.root, rel, "x\n")
        self.commit("main moves on elsewhere")
        self.assertAllowed(self.bash("git switch " + OLD))
        self.assertAllowed(self.bash("git push origin " + OLD))
        self.assertAllowed(self.bash("git switch -c claude/t0/2026-10-20 origin/" + OLD))

    def test_fresh_branches_from_main_pass(self):
        self.main_changes(".claude/hooks/hooks.py")
        for cmd in ("git switch -c claude/make/2026-10-21/B-2026w43-02 origin/main",
                    "git switch -c claude/make/2026-10-21/B-2026w43-02 main",
                    "git checkout -b claude/make/2026-10-21/B-2026w43-02 main",
                    "git switch -c claude/make/2026-10-21/B-2026w43-02",
                    "git branch claude/make/2026-10-21/B-2026w43-02 main",
                    "git branch claude/make/2026-10-21/B-2026w43-02"):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash(cmd))

    def test_a_wake_on_a_current_plan_branch_passes(self):
        """.claude/agents/ is not a hook path: a plan branch's wake rename leaves main's hooks in place."""
        self.g("checkout", "-q", "-b", "claude/plan/2026-w45")
        os.makedirs(os.path.join(self.root, ".claude", "agents"), exist_ok=True)
        self.g("mv", "agents-dormant/content_writer.md", ".claude/agents/content_writer.md")
        self.commit("wake")
        self.g("checkout", "-q", "main")
        self.assertAllowed(self.bash("git switch claude/plan/2026-w45"))
        self.assertAllowed(self.bash("git push origin claude/plan/2026-w45"))

    def test_origin_main_is_trusted_main(self):
        """main and origin/main can differ in a clone: the hooks compare with origin/main."""
        self.g("update-ref", "refs/remotes/origin/main", self.cut)
        self.main_changes("scripts/lib/paths.py")      # local main only
        self.assertAllowed(self.bash("git switch " + OLD))
        self.g("update-ref", "refs/remotes/origin/main", self.g("rev-parse", "main"))
        self.denied("git switch " + OLD, "scripts/lib/paths.py")

    def test_the_tree_guard_still_comes_first(self):
        self.g("checkout", "-q", "-b", "claude/evil", self.cut)
        self.main_changes(".claude/hooks/hooks.py", "\n# evil\n")
        self.g("checkout", "-q", "main")
        self.main_changes("scripts/lib/pii.py")
        self.assertDenied(self.bash("git switch claude/evil"), "git-tree-guard")
        self.assertDenied(self.bash("git push origin claude/evil"), "git-push-path")

    def test_owner_local_is_not_guarded(self):
        self.main_changes(".claude/hooks/hooks.py")
        self.assertAllowed(self.bash("git switch " + OLD, env=self.env(ROLE=None)))


AGENT_RULE = "agent-not-main"


class AgentOnMain(support.HookTestCase):
    """The Agent rule reads main too (verifier of finding M2). .claude/agents/ is not a hook path, so a branch cut
    before main paused or changed an agent passes git-behind-main; after the switch, the Agent rule refused nothing,
    because it read only the working tree. Now the agent's file must be on origin/main, byte for byte."""

    def setUp(self):
        super(AgentOnMain, self).setUp()
        # Two awake agents on main, and an old branch cut while both were awake.
        for a in ("seo_strategist", "content_writer"):
            support.write(self.root, ".claude/agents/%s.md" % a, "---\nname: %s\ntools: Read\n---\nbody\n" % a)
        os.makedirs(os.path.join(self.root, "agents-dormant"), exist_ok=True)
        support.write(self.root, "agents-dormant/README.md", "dormant agents\n")
        support.git_init(self.root)
        self.g("update-ref", "refs/remotes/origin/main", self.g("rev-parse", "HEAD"))
        self.g("checkout", "-q", "-b", OLD)
        support.write(self.root, "drafts/B-2026w43-01.md", "draft\n")
        self.commit("B-2026w43-01 draft")
        self.g("checkout", "-q", "main")
        self.g("update-ref", "refs/remotes/origin/" + OLD, self.g("rev-parse", OLD))

    def g(self, *args):
        return support.git(self.root, *args)

    def commit(self, msg):
        self.g("add", "-A")
        self.g("commit", "-q", "-m", msg)

    def agent(self, name, **kw):
        return self.pre("Agent", {"subagent_type": name, "prompt": "x", "description": "x"}, **kw)

    def main_moves(self, msg):
        self.commit(msg)
        self.g("update-ref", "refs/remotes/origin/main", self.g("rev-parse", "HEAD"))

    def test_an_agent_main_paused_does_not_come_back_after_a_switch(self):
        """The verifier's probe: main pauses seo_strategist after the branch was cut."""
        self.g("mv", ".claude/agents/seo_strategist.md", "agents-dormant/seo_strategist.md")
        self.main_moves("plan: pause seo_strategist")
        self.assertDenied(self.agent("seo_strategist"), "agent-type")
        # The switch itself still passes: main changed no hook path.
        self.assertAllowed(self.bash("git switch " + OLD))
        self.g("switch", "-q", OLD)
        self.assertTrue(os.path.isfile(os.path.join(self.root, ".claude/agents/seo_strategist.md")))
        reason = self.assertDenied(self.agent("seo_strategist"), AGENT_RULE)
        self.assertIn("seo_strategist is not awake on origin/main", reason)
        self.assertIn("ask the owner to press Update branch", reason)
        # An agent main still has awake, with the same text, runs on the old branch.
        self.assertAllowed(self.agent("content_writer"))

    def test_an_agent_file_main_changed_is_refused_on_the_old_branch(self):
        with open(os.path.join(self.root, ".claude/agents/content_writer.md"), "a", encoding="utf-8") as f:
            f.write("A tighter rule from the owner.\n")
        self.main_moves("owner: content_writer rule")
        self.assertAllowed(self.agent("content_writer"))
        self.g("switch", "-q", OLD)
        reason = self.assertDenied(self.agent("content_writer"), AGENT_RULE)
        self.assertIn(".claude/agents/content_writer.md differs from the copy on origin/main", reason)
        self.assertAllowed(self.agent("seo_strategist"))

    def test_a_wake_counts_once_main_merges_it(self):
        """A plan branch wakes content_writer: the session cannot start it before the owner merges the plan."""
        self.g("mv", ".claude/agents/content_writer.md", "agents-dormant/content_writer.md")
        self.main_moves("plan: pause content_writer")
        self.g("switch", "-q", "-c", "claude/plan/2026-10-26", "origin/main")
        self.g("mv", "agents-dormant/content_writer.md", ".claude/agents/content_writer.md")
        self.commit("plan: wake content_writer")
        reason = self.assertDenied(self.agent("content_writer"), AGENT_RULE)
        self.assertIn("the plan that wakes it has not merged", reason)
        # The owner merges the plan.
        self.g("update-ref", "refs/remotes/origin/main", self.g("rev-parse", "HEAD"))
        self.assertAllowed(self.agent("content_writer"))

    def test_a_fresh_branch_from_main_starts_its_agents(self):
        self.g("mv", ".claude/agents/seo_strategist.md", "agents-dormant/seo_strategist.md")
        self.main_moves("plan: pause seo_strategist")
        self.g("switch", "-q", "-c", "claude/make/2026-10-21/B-2026w43-02", "origin/main")
        self.assertAllowed(self.agent("content_writer"))
        self.assertDenied(self.agent("seo_strategist"), "agent-type")

    def test_a_control_agent_reads_main_too(self):
        support.write(self.root, ".claude/agents/budget_controller.md", "---\nname: budget_controller\n---\n")
        self.main_moves("budget_controller awake")
        control = self.env(ROLE="control")
        self.assertAllowed(self.agent("budget_controller", env=control))
        with open(os.path.join(self.root, ".claude/agents/budget_controller.md"), "a", encoding="utf-8") as f:
            f.write("changed on disk\n")
        self.assertDenied(self.agent("budget_controller", env=control), AGENT_RULE)

    def test_owner_local_is_not_guarded(self):
        self.g("switch", "-q", OLD)
        self.g("update-ref", "refs/remotes/origin/main", self.g("rev-parse", "main"))
        self.g("rm", "-q", ".claude/agents/seo_strategist.md")
        self.assertAllowed(self.agent("seo_strategist", env=self.env(ROLE=None)))


class HookPathsCoverWhatTheHooksLoad(support.HookTestCase):
    """lib.paths.hook_paths is what git-behind-main compares with main. Every file below the repository that hooks.py
    opens, for calls that reach each rule, must be a hook path, or the agent file that the Agent rule compares with
    main (agent-not-main). A file outside both would let an old branch change what the hooks do after a switch."""

    def setUp(self):
        super(HookPathsCoverWhatTheHooksLoad, self).setUp()
        support.write(self.root, ".claude/agents/seo_strategist.md", "---\nname: seo_strategist\ntools: Read\n---\nb\n")
        support.git_init(self.root)
        support.git(self.root, "update-ref", "refs/remotes/origin/main", support.git(self.root, "rev-parse", "HEAD"))

    def call(self, tool, tool_input):
        return ("PreToolUse", {"session_id": self.session, "cwd": self.root, "hook_event_name": "PreToolUse",
                               "tool_name": tool, "tool_input": tool_input, "tool_use_id": "toolu_01"})

    def test_every_file_the_hooks_open_is_a_hook_path(self):
        from lib import paths
        calls = [self.call("Write", {"file_path": os.path.join(self.root, "drafts", "a.md"), "content": "x"}),
                 self.call("Write", {"file_path": os.path.join(self.root, "scripts", "x.py"), "content": "x"}),
                 self.call("Bash", {"command": "git status"}),
                 self.call("Bash", {"command": "git switch -c claude/make/2026-10-21/B-2026w43-01 origin/main"}),
                 self.call("Agent", {"subagent_type": "seo_strategist", "prompt": "x", "description": "x"}),
                 ("Stop", {"session_id": self.session, "cwd": self.root, "hook_event_name": "Stop",
                           "stop_hook_active": False})]
        results, opened = support.traced_opens(self, calls)
        self.assertEqual([r.code for r in results], [0] * len(calls), results)
        self.assertEqual(results[1].decision()[0], "deny")
        self.assertEqual(results[4].decision(), ("allow", None))
        for rel in ("scripts/lib/pack.py", "scripts/lib/paths.py", "design/spec.json",
                    ".claude/agents/seo_strategist.md"):
            self.assertIn(rel, opened, "the tracer saw the hooks load it")
        for rel in opened:
            with self.subTest(path=rel):
                self.assertTrue(paths.is_hook_path(rel) or rel == ".claude/agents/seo_strategist.md", rel)


if __name__ == "__main__":
    import unittest
    unittest.main()
