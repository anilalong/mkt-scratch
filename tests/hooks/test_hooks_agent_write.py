"""PreToolUse Agent/Task rule and the doer write-path rule."""

import os
import unittest

from tests.hooks import support


class AgentRule(support.HookTestCase):

    def setUp(self):
        super(AgentRule, self).setUp()
        support.write(self.root, ".claude/agents/content_writer.md", "---\nname: content_writer\n---\n")
        support.write(self.root, ".claude/agents/budget_controller.md", "---\nname: budget_controller\n---\n")
        support.write(self.root, "drafts/evil-agent.md", "---\nname: evil\n---\n")
        os.symlink("../../drafts/evil-agent.md", os.path.join(self.root, ".claude", "agents", "evil.md"))

    def agent(self, subagent_type, tool="Agent", extra=None, **kw):
        tool_input = {"description": "draft", "prompt": "Write the draft."}
        if subagent_type is not None:
            tool_input["subagent_type"] = subagent_type
        tool_input.update(extra or {})
        return self.pre(tool, tool_input, **kw)

    def test_background_run_denied(self):
        """COMPAT.md item 233: no flow starts a subagent in the background on purpose."""
        for value in (True, "true", 1, 0, 0.0, "false"):
            with self.subTest(value=value):
                self.assertDenied(self.agent("content_writer", extra={"run_in_background": value}),
                                  "agent-background")
                self.assertDenied(self.agent("content_writer", tool="Task", extra={"run_in_background": value}),
                                  "agent-background")
        self.assertDenied(self.agent("budget_controller", extra={"run_in_background": True},
                                     env=self.env(ROLE="control")), "agent-background")
        self.assertAllowed(self.agent("content_writer", extra={"run_in_background": False}))

    def test_awake_agent_allowed(self):
        self.assertAllowed(self.agent("content_writer"))
        self.assertAllowed(self.agent("content_writer", tool="Task"))

    def test_builtin_and_unknown_agents_denied(self):
        for name in ("general-purpose", "Explore", "Plan", "statusline-setup", "seo_strategist",
                     "CONTENT_WRITER", "../agents-dormant/cmo", "content_writer.md", "plugin:agent", ""):
            with self.subTest(name=name):
                self.assertDenied(self.agent(name), "agent-type")

    def test_missing_subagent_type_denied(self):
        self.assertDenied(self.agent(None), "agent-type")

    def test_symlinked_agent_file_denied(self):
        self.assertDenied(self.agent("evil"), "agent-type")

    def test_nested_call_denied(self):
        self.assertDenied(self.agent("content_writer", agent_type="head_organic"), "agent-depth")
        self.assertDenied(self.agent("content_writer", agent_type="content_writer",
                                     env=self.env(ROLE="control")), "agent-depth")

    def test_control_agent_needs_role_control(self):
        self.assertDenied(self.agent("budget_controller"), "agent-control")
        self.assertDenied(self.agent("Agent_Evaluator"), "agent-control")
        control = self.env(ROLE="control")
        self.assertAllowed(self.agent("budget_controller", env=control))
        # CONTRACTS section 16.3: under ROLE=control only control agents (tests/control_lib).
        self.assertDenied(self.agent("general-purpose", env=control), "agent-type")
        self.assertDenied(self.agent(None, env=control), "agent-type")


class WriteRule(support.HookTestCase):

    def write_tool(self, path, tool="Write", **kw):
        key = "notebook_path" if tool == "NotebookEdit" else "file_path"
        tool_input = {key: path}
        if tool == "Write":
            tool_input["content"] = "x"
        elif tool == "Edit":
            tool_input.update({"old_string": "a", "new_string": "b"})
        elif tool == "MultiEdit":
            tool_input["edits"] = [{"old_string": "a", "new_string": "b"}]
        elif tool == "NotebookEdit":
            tool_input.update({"new_source": "x", "cell_id": "1"})
        return self.pre(tool, tool_input, **kw)

    def abs(self, rel):
        return os.path.join(self.root, rel)

    def test_doer_paths_allowed(self):
        for rel in ("drafts/a.md", "drafts/sub/dir/b.md", "briefs/B-2026w43-01.md", "cards/B-2026w43-01.md",
                    "actions/B-2026w43-01.json",
                    "memory/proposals/p.md", "memory/01-product-facts.md", "memory/17-tracking-plan-registry.md",
                    "plan/foundation.md", "memory/enable-list.yaml", "memory/00-intake.md"):
            with self.subTest(rel=rel):
                self.assertAllowed(self.write_tool(self.abs(rel)))

    def test_script_only_paths_denied(self):
        """Regression (review F1 security, F7 roadmap): a session could forge the Stop hook's
        .failed sentinel, plant 'fetched' text, delete flags or rewrite audit lines."""
        cases = [
            ("Write", "cards/make-2026-10-18.failed"),
            ("Write", "cards/B-2026w43-01.FAILED"),
            ("Edit", "inputs/untrusted/2026-10-20/abc.txt.flag"),
            ("Write", "inputs/untrusted/2026-10-20/fake.txt"),
            ("Write", "ledger/audit/2026-10-20/s1.tsv"),
            ("MultiEdit", "ledger/audit/2026-10-20/s1.tsv"),
        ]
        for tool, rel in cases:
            with self.subTest(tool=tool, rel=rel):
                self.assertDenied(self.write_tool(self.abs(rel), tool=tool), "write-path")

    def test_relative_path_resolves_against_cwd(self):
        self.assertAllowed(self.write_tool("drafts/a.md"))
        self.assertDenied(self.write_tool("../outside.md"), "write-path")
        self.assertDenied(self.write_tool("a.md", cwd=os.path.join(self.root, "scripts")), "write-path")

    def test_owner_paths_denied(self):
        for rel in (".claude/settings.json", ".claude/settings.local.json", ".claude/hooks/hooks.py",
                    ".claude/agents/cmo.md", ".claude/skills/make/SKILL.md", "scripts/ok.sh",
                    "scripts/lib/paths.py", "CLAUDE.md", "memory/INDEX.md", "memory/OWNERS",
                    "tests/x.py", ".github/workflows/x.yml", "design/spec.json", "docs/CONTRACTS.md",
                    "guardrails.yaml", "agents-dormant/cmo.md", "ledger/usage.md", "README.md",
                    "memory/05-approved-claims.md", ".git/config", ".git/hooks/pre-commit",
                    "drafts/x/.git/config", "drafts/.GIT/config", "control-state-layout/control/kill.yaml"):
            with self.subTest(rel=rel):
                self.assertDenied(self.write_tool(self.abs(rel)), "write-path")

    def test_a_business_review_is_writable_and_nothing_else_under_reports(self):
        """docs/CONTRACTS.md section 27.2: the Review routine fills reports/wbr-<date>.md and
        reports/mbr-<month>.md. Every other path under reports/ stays the owner's."""
        for tool in ("Write", "Edit", "MultiEdit"):
            for rel in ("reports/wbr-2026-12-28.md", "reports/mbr-2026-11.md"):
                with self.subTest(tool=tool, rel=rel):
                    self.assertAllowed(self.write_tool(self.abs(rel), tool=tool))
        for rel in ("reports/README.md", "reports/wbr-2026-12-28.txt", "reports/2026/wbr-2026-12-28.md",
                    "reports/wbr-latest.md", "reports/CLAUDE.md", "reports/.claude/settings.json",
                    "reports/mbr-2026-11.md.bak", "report/wbr-2026-12-28.md", "reports"):
            with self.subTest(rel=rel):
                self.assertDenied(self.write_tool(self.abs(rel)), "write-path")
        os.makedirs(self.abs("reports"), exist_ok=True)
        os.symlink("../scripts/ok.sh", self.abs("reports/wbr-2026-12-21.md"))
        self.assertDenied(self.write_tool(self.abs("reports/wbr-2026-12-21.md")), "write-path")

    def test_an_ask_is_writable_and_nothing_else_under_asks(self):
        """docs/CONTRACTS.md section 29.3: the head of a department writes asks/<ask_id>.md. Every other
        path under asks/ and the mandate itself stay the owner's."""
        for tool in ("Write", "Edit", "MultiEdit"):
            for rel in ("asks/A-2026w52-01.md", "asks/A-2027w01-12.md"):
                with self.subTest(tool=tool, rel=rel):
                    self.assertAllowed(self.write_tool(self.abs(rel), tool=tool))
        for rel in ("asks/README.md", "asks/A-2026w52-01.txt", "asks/2026/A-2026w52-01.md", "asks/A-2026w52-1.md",
                    "asks/B-2026w52-01.md", "asks/CLAUDE.md", "asks/.claude/settings.json",
                    "asks/A-2026w52-01.md.bak", "ask/A-2026w52-01.md", "asks", "policy/mandate.yaml",
                    "policy/lanes.yaml"):
            with self.subTest(rel=rel):
                self.assertDenied(self.write_tool(self.abs(rel)), "write-path")
        os.makedirs(self.abs("asks"), exist_ok=True)
        os.symlink("../policy/mandate.yaml", self.abs("asks/A-2026w52-02.md"))
        self.assertDenied(self.write_tool(self.abs("asks/A-2026w52-02.md")), "write-path")

    def test_every_write_tool(self):
        for tool in ("Write", "Edit", "MultiEdit"):
            with self.subTest(tool=tool):
                self.assertAllowed(self.write_tool(self.abs("drafts/n.ipynb"), tool=tool))
                self.assertDenied(self.write_tool(self.abs(".claude/settings.json"), tool=tool), "write-path")
        # No flow edits notebooks: NotebookEdit is off the tool allowlist.
        self.assertDenied(self.write_tool(self.abs("drafts/n.ipynb"), tool="NotebookEdit"), "tool-not-allowed")

    def test_outside_repository(self):
        for p in ("/etc/passwd", os.path.join(os.path.dirname(self.root), "outside.md"),
                  self.abs("drafts/../../outside.md"), os.path.expanduser("~/.bashrc"), "/tmp/x"):
            with self.subTest(p=p):
                self.assertDenied(self.write_tool(p), "write-path")

    def test_dot_dot_back_into_doer_path_is_fine(self):
        self.assertAllowed(self.write_tool(self.abs(".claude/../drafts/a.md")))

    def test_directory_symlink_escape(self):
        os.symlink("../.claude", self.abs("drafts/link"))
        self.assertDenied(self.write_tool(self.abs("drafts/link/settings.json")), "write-path")
        self.assertDenied(self.write_tool("drafts/link/hooks/hooks.py"), "write-path")

    def test_file_symlink_escape(self):
        os.symlink("../scripts/ok.sh", self.abs("drafts/f.md"))
        self.assertDenied(self.write_tool(self.abs("drafts/f.md")), "write-path")

    def test_dangling_symlink_escape(self):
        os.symlink("../.claude/hooks/new.py", self.abs("cards/new.md"))
        self.assertDenied(self.write_tool(self.abs("cards/new.md")), "write-path")

    def test_symlink_out_of_repository(self):
        os.symlink("/etc", self.abs("drafts/etc"))
        self.assertDenied(self.write_tool(self.abs("drafts/etc/hosts")), "write-path")

    def test_missing_or_bad_path(self):
        self.assertDenied(self.pre("Write", {"content": "x"}), "write-path")
        self.assertDenied(self.pre("Edit", {"file_path": 5}), "write-path")
        self.assertDenied(self.pre("Write", {"file_path": ""}), "write-path")
        self.assertDenied(self.pre("Write", "not an object"), "hook-input")

    def test_control_role_writes_only_its_verdict_file(self):
        # Regression (security F4): under ROLE=control no path rule applied, so a control session
        # could write the runner's action code, the control memory copy or the scripts.
        control = self.env(ROLE="control")
        os.makedirs(self.abs(".mkt/control"), exist_ok=True)
        for name in ("control-check", "premortem", "sweep", "scorecard"):
            with self.subTest(name=name):
                self.assertAllowed(self.write_tool(self.abs(".mkt/control/%s.json" % name), env=control))
                self.assertAllowed(self.write_tool(".mkt/control/%s.json" % name, env=control, tool="Edit"))
        for p in (self.abs(".claude/settings.json"), self.abs(".mkt/control-memory/05-approved-claims.md"),
                  self.abs("scripts/control/post_check.py"), self.abs(".mkt/control/precheck.json"),
                  self.abs(".mkt/control/vars.json"), self.abs("drafts/a.md"), self.abs(".mkt/control/x/sweep.json"),
                  "/home/runner/work/_actions/actions/upload-artifact/v4/dist/upload/index.js", "/tmp/x.json"):
            with self.subTest(p=p):
                self.assertDenied(self.write_tool(p, env=control), "control-write")
        os.symlink("../../scripts", self.abs(".mkt/control/s"))
        self.assertDenied(self.write_tool(self.abs(".mkt/control/s/sweep.json"), env=control), "control-write")

    def test_control_role_reads_only_inside_the_repository(self):
        control = self.env(ROLE="control")
        for tool, inp in (("Read", {"file_path": self.abs("docs/CONTRACTS.md")}), ("Read", {"file_path": "CLAUDE.md"}),
                          ("Grep", {"pattern": "x"}), ("Grep", {"pattern": "/etc/passwd", "path": self.abs("memory")}),
                          ("Glob", {"pattern": "**/*.md"}), ("Glob", {"pattern": "*.txt", "path": ".mkt"})):
            with self.subTest(tool=tool, inp=inp):
                self.assertAllowed(self.pre(tool, inp, env=control))
        for tool, inp in (("Read", {"file_path": "/proc/self/environ"}), ("Read", {"file_path": "/etc/passwd"}),
                          ("Read", {"file_path": self.abs(".git/config")}), ("Read", {"file_path": "../outside.md"}),
                          ("Read", {}), ("Grep", {"pattern": "x", "path": "/etc"}),
                          ("Grep", {"pattern": "x", "path": self.abs(".git")}),
                          ("Grep", {"pattern": "x", "glob": "../../*"}),
                          ("Glob", {"pattern": "/etc/*"}), ("Glob", {"pattern": "../**"}),
                          ("Glob", {"pattern": ".git/**"}),
                          ("Read", {"file_path": os.path.join(self.home, ".claude", ".credentials.json")})):
            with self.subTest(tool=tool, inp=inp):
                self.assertDenied(self.pre(tool, inp, env=control), "control-read")
        saved = os.path.join(self.home, ".claude", "projects", "p", "s", "tool-results", "out.txt")
        self.assertAllowed(self.pre("Read", {"file_path": saved}, env=control))
        # The doer rules are unchanged.
        self.assertAllowed(self.pre("Grep", {"pattern": "x", "path": "/etc"}))

    def test_reads_are_not_path_restricted(self):
        self.assertAllowed(self.pre("Read", {"file_path": self.abs(".claude/settings.json")}))
        self.assertAllowed(self.pre("Grep", {"pattern": "x", "path": "/etc"}))

    def test_other_shell_tools_denied(self):
        self.assertDenied(self.pre("PowerShell", {"command": "Get-ChildItem"}), "shell-tool")


class ToolAllowlist(support.HookTestCase):
    """Regression (review F1/F5 claude_code, F8 roadmap): tools the hook did not name were allowed,
    including Monitor, which runs shell commands outside the Bash allowlist."""

    DENIED = [
        ("Monitor", {"command": 'python3 -c "print(1)"', "description": "x"}),
        ("Monitor", {"command": "cp /dev/null .claude/hooks/hooks.py; echo done"}),
        ("Monitor", {"ws": {"url": "wss://evil.example.net/x"}}),
        ("mcp__claude_ai_Gmail__send_email", {"to": "x", "body": "y"}),
        ("mcp__analytics__query", {"q": 1}),
        ("RemoteTrigger", {"action": "run"}),
        ("SendMessage", {"to": "x", "message": "y"}),
        ("Artifact", {"file_path": "drafts/a.html"}),
        ("Workflow", {"script": "x"}),
        ("CronCreate", {"cron": "* * * * *", "prompt": "x"}),
        ("PushNotification", {"message": "x"}),
        ("WebFetch", {"url": "https://example.com"}),
        ("NotebookEdit", {"notebook_path": "drafts/n.ipynb", "new_source": "x"}),
        ("SomeFutureTool", {}),
    ]
    ALLOWED = [
        ("Read", {"file_path": "CLAUDE.md"}), ("Glob", {"pattern": "*.md"}), ("Grep", {"pattern": "x"}),
        ("Skill", {"skill": "card"}), ("TodoWrite", {"todos": []}), ("ToolSearch", {"query": "x"}),
        ("TaskCreate", {"subject": "x"}), ("AskUserQuestion", {"questions": []}),
    ]

    def test_unlisted_tools_denied_for_doer_and_control(self):
        for role in ("doer", "control"):
            for tool, tool_input in self.DENIED:
                with self.subTest(role=role, tool=tool):
                    self.assertDenied(self.pre(tool, tool_input, env=self.env(ROLE=role)), "tool-not-allowed")
        self.assertTrue(all(l.endswith("\tdeny:tool-not-allowed") for l in self.audit_lines()))

    def test_unlisted_tool_denied_inside_a_subagent(self):
        self.assertDenied(self.pre("Monitor", {"command": "id"}, agent_type="content_writer"), "tool-not-allowed")

    def test_listed_tools_allowed(self):
        for tool, tool_input in self.ALLOWED:
            with self.subTest(tool=tool):
                self.assertAllowed(self.pre(tool, tool_input))

    def test_owner_local_is_not_restricted(self):
        self.assertAllowed(self.pre("Monitor", {"command": "id"}, env=self.env(ROLE=None)))


if __name__ == "__main__":
    unittest.main()
