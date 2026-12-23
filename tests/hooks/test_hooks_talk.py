"""The talk mode of the hooks (docs/CONTRACTS.md section 27.4, build package 2.6).

A talk session runs in the cloud environment `talk`, which sets the pack's mode variable (MKT_MODE)
to `talk`. In that mode the session writes directives/<date>-<n>.md and nothing else, and git add,
git commit and git push carry nothing else. In every other session a directive is not writable: the
owner's wish is written only where the owner types.
"""

import os
import unittest

from tests.hooks import support

DIRECTIVE = "directives/2026-12-28-1.md"
TALK_BRANCH = "claude/talk-office/2026-12-28/1"
MAKE_BRANCH = "claude/make/2026-12-28/B-2026w53-01"
TEXT = ("---\ndirective_id: 2026-12-28-1\ndate: 2026-12-28\nroutine: talk-office\nto: chief_of_staff\n---\n\n"
        "## wish\n\nStop the newsletter test and put the week into the pricing page.\n")


class TalkWriteRule(support.HookTestCase):

    def write_tool(self, rel, tool="Write", **kw):
        tool_input = {"file_path": os.path.join(self.root, rel)}
        if tool == "Write":
            tool_input["content"] = "x"
        elif tool == "Edit":
            tool_input.update({"old_string": "a", "new_string": "b"})
        else:
            tool_input["edits"] = [{"old_string": "a", "new_string": "b"}]
        return self.pre(tool, tool_input, **kw)

    def talk(self, **extra):
        return self.env(MKT_MODE="talk", **extra)

    def test_a_talk_session_writes_a_directive(self):
        for tool in ("Write", "Edit", "MultiEdit"):
            for rel in (DIRECTIVE, "directives/2027-01-04-12.md", "directives/2026-12-28-99.md"):
                with self.subTest(tool=tool, rel=rel):
                    self.assertAllowed(self.write_tool(rel, tool=tool, env=self.talk()))

    def test_a_talk_session_writes_nothing_else(self):
        """The done-when of the package: the hooks deny a write outside directives/ in a talk session."""
        for rel in ("drafts/a.md", "briefs/B-2026w53-01.md", "cards/talk-office-2026-12-28.md", "actions/x.json",
                    "memory/proposals/p.md", "memory/19-company-plan.md", "memory/enable-list.yaml",
                    "plan/2026-w53.md", "reports/wbr-2026-12-28.md", "asks/A-2026w53-01.md",
                    "memory/00-intake.md"):
            with self.subTest(rel=rel):
                reason = self.assertDenied(self.write_tool(rel, env=self.talk()), "write-path")
                self.assertIn("a talk session changes only directives/<date>-<n>.md", reason)
        for rel in ("scripts/card.sh", "CLAUDE.md", "policy/mandate.yaml", ".claude/settings.json", "pack.json"):
            with self.subTest(rel=rel):
                reason = self.assertDenied(self.write_tool(rel, env=self.talk()), "write-path")
                self.assertIn("not a doer-writable path", reason)

    def test_only_the_directive_file_name_is_writable_under_directives(self):
        for rel in ("directives/README.md", "directives/2026-12-28-1.txt", "directives/2026-12-28-0.md",
                    "directives/2026-12-28-100.md", "directives/2026-12-28.md", "directives/x/2026-12-28-1.md",
                    "directives/CLAUDE.md", "directives/.claude/settings.json", "directives/2026-12-28-1.md.bak",
                    "directive/2026-12-28-1.md", "directives"):
            with self.subTest(rel=rel):
                self.assertDenied(self.write_tool(rel, env=self.talk()), "write-path")
        os.makedirs(os.path.join(self.root, "directives"), exist_ok=True)
        os.symlink("../CLAUDE.md", os.path.join(self.root, "directives", "2026-12-28-2.md"))
        self.assertDenied(self.write_tool("directives/2026-12-28-2.md", env=self.talk()), "write-path")

    def test_no_other_session_writes_a_directive(self):
        """A Make, Sense, Review or plan session never writes the owner's wish: with no mode, or any other
        value of the variable, the file is denied."""
        for env in (self.env(), self.env(MKT_MODE=""), self.env(MKT_MODE="make"), self.env(MKT_MODE="TALK"),
                    self.env(MKT_MODE="talk "), self.env(ENG_MODE="talk")):
            with self.subTest(mode=env.get("MKT_MODE"), eng=env.get("ENG_MODE")):
                for tool in ("Write", "Edit", "MultiEdit"):
                    reason = self.assertDenied(self.write_tool(DIRECTIVE, tool=tool, env=env), "write-path")
                    self.assertIn("only a talk session writes a directive", reason)
                self.assertAllowed(self.write_tool("drafts/a.md", env=env))

    def test_the_mode_does_not_reach_the_control_role_or_the_owners_machine(self):
        self.assertDenied(self.write_tool(DIRECTIVE, env=self.env(ROLE="control", MKT_MODE="talk")),
                          "control-write")
        self.assertAllowed(self.write_tool("scripts/card.sh", env=self.env(ROLE=None, MKT_MODE="talk")))

    def test_a_subagent_of_a_talk_is_held_to_the_same_paths(self):
        self.assertDenied(self.write_tool("drafts/a.md", env=self.talk(), agent_type="cmo"), "write-path")
        self.assertAllowed(self.write_tool(DIRECTIVE, env=self.talk(), agent_type="cmo"))

    def test_reads_are_not_narrowed(self):
        support.write(self.root, "drafts/a.md", "draft\n")
        self.assertAllowed(self.pre("Read", {"file_path": os.path.join(self.root, "drafts", "a.md")},
                                    env=self.talk()))


class TalkGit(support.HookTestCase):

    def setUp(self):
        super(TalkGit, self).setUp()
        support.write(self.root, ".gitignore", "__pycache__/\n")
        support.git_init(self.root)
        support.git(self.root, "update-ref", "refs/remotes/origin/main", "main")

    def talk(self):
        return self.env(MKT_MODE="talk")

    def branch(self, name):
        support.git(self.root, "checkout", "-q", "-b", name)

    def commit(self):
        support.git(self.root, "add", "-A")
        support.git(self.root, "commit", "-q", "-m", "change")

    def test_a_talk_stages_commits_and_pushes_its_directive(self):
        self.branch(TALK_BRANCH)
        support.write(self.root, DIRECTIVE, TEXT)
        self.assertAllowed(self.bash("git add %s" % DIRECTIVE, env=self.talk()))
        support.git(self.root, "add", DIRECTIVE)
        self.assertAllowed(self.bash("git commit -m Directive", env=self.talk()))
        support.git(self.root, "commit", "-q", "-m", "Directive")
        self.assertAllowed(self.bash("git push origin %s" % TALK_BRANCH, env=self.talk()))

    def test_a_talk_ends_with_no_card_and_no_block(self):
        """Row D90, the part a test can show: the Stop hook checks changed cards, and a talk has none."""
        r = self.stop(env=self.talk())                       # no wish was given: nothing changed
        self.assertEqual((r.code, r.stdout), (0, ""), r)
        self.branch(TALK_BRANCH)
        support.write(self.root, DIRECTIVE, TEXT)
        r = self.stop(env=self.talk())                       # the directive is written, not yet committed
        self.assertEqual((r.code, r.stdout), (0, ""), r)
        self.commit()
        r = self.stop(env=self.talk())
        self.assertEqual((r.code, r.stdout), (0, ""), r)
        failed = [f for f in self.files_under(os.path.join(self.root, "cards")) if f.endswith(".failed")]
        self.assertEqual(failed, [], "the hook writes no .failed file for a talk")

    def test_a_talk_carries_nothing_else(self):
        self.branch(TALK_BRANCH)
        support.write(self.root, DIRECTIVE, TEXT)
        support.write(self.root, "drafts/a.md", "draft\n")
        reason = self.assertDenied(self.bash("git add -A", env=self.talk()), "git-stage-path")
        self.assertIn("drafts/a.md", reason)
        self.assertNotIn(DIRECTIVE, reason)
        self.assertDenied(self.bash("git add drafts", env=self.talk()), "git-stage-path")
        self.assertAllowed(self.bash("git add directives", env=self.talk()))
        self.commit()
        reason = self.assertDenied(self.bash("git push origin %s" % TALK_BRANCH, env=self.talk()), "git-push-path")
        self.assertIn("drafts/a.md", reason)
        self.assertIn("a talk session changes only directives/<date>-<n>.md", reason)

    def test_the_audit_lines_stay_out_of_a_talk_commit(self):
        self.branch(TALK_BRANCH)
        support.write(self.root, "ledger/audit/2026-12-28/s1.jsonl", "{}\n")
        self.assertDenied(self.bash("git add ledger/audit", env=self.talk()), "git-stage-path")

    def test_no_other_session_carries_a_directive(self):
        self.branch(MAKE_BRANCH)
        support.write(self.root, DIRECTIVE, TEXT)
        support.write(self.root, "drafts/a.md", "draft\n")
        reason = self.assertDenied(self.bash("git add -A"), "git-stage-path")
        self.assertIn(DIRECTIVE, reason)
        self.assertAllowed(self.bash("git add drafts"))
        self.assertDenied(self.bash("git add directives"), "git-stage-path")
        self.commit()
        reason = self.assertDenied(self.bash("git push origin HEAD:%s" % MAKE_BRANCH), "git-push-path")
        self.assertIn(DIRECTIVE, reason)
        self.assertIn("only a talk session writes a directive", reason)
        # Not on a talk branch either: the branch name is the session's own choice, the mode is not.
        self.assertDenied(self.bash("git push origin HEAD:%s" % TALK_BRANCH), "git-push-path")

    def test_another_session_may_switch_to_a_talk_branch_and_read_it(self):
        self.branch(TALK_BRANCH)
        support.write(self.root, DIRECTIVE, TEXT)
        self.commit()
        support.git(self.root, "checkout", "-q", "main")
        self.assertAllowed(self.bash("git switch %s" % TALK_BRANCH))


if __name__ == "__main__":
    unittest.main()
