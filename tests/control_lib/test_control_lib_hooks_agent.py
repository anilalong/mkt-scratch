"""PreToolUse Agent rule under ROLE=control (docs/CONTRACTS.md section 16.3): a control model
job may start only control agents that have a file in .claude/agents/. Doer behaviour is
unchanged."""

import os
import unittest

from tests.hooks import support


class ControlAgentRule(support.HookTestCase):
    role = "control"

    def setUp(self):
        super(ControlAgentRule, self).setUp()
        for name in ("budget_controller", "claims_fact_checker", "content_writer"):
            support.write(self.root, ".claude/agents/%s.md" % name, "---\nname: %s\n---\n" % name)
        support.write(self.root, "drafts/evil-control.md", "---\nname: agent_evaluator\n---\n")
        os.symlink("../../drafts/evil-control.md", os.path.join(self.root, ".claude", "agents", "agent_evaluator.md"))

    def agent(self, subagent_type, tool="Agent", **kw):
        tool_input = {"description": "review", "prompt": "Review the bundle."}
        if subagent_type is not None:
            tool_input["subagent_type"] = subagent_type
        return self.pre(tool, tool_input, **kw)

    def test_awake_control_agents_allowed(self):
        self.assertAllowed(self.agent("budget_controller"))
        self.assertAllowed(self.agent("claims_fact_checker", tool="Task"))

    def test_control_agent_without_a_file_denied(self):
        reason = self.assertDenied(self.agent("compliance_policy_reviewer"), "agent-type")
        self.assertIn("compliance_policy_reviewer.md", reason)

    def test_symlinked_control_file_denied(self):
        self.assertDenied(self.agent("agent_evaluator"), "agent-type")

    def test_doer_builtin_and_odd_names_denied(self):
        for name in ("content_writer", "general-purpose", "Explore", "Plan", "Budget_Controller",
                     "budget_controller ", "budget_controller.md", "../agents/budget_controller", "", None, 7):
            with self.subTest(name=name):
                self.assertDenied(self.agent(name), "agent-type")

    def test_nesting_denied(self):
        self.assertDenied(self.agent("budget_controller", agent_type="claims_fact_checker"), "agent-depth")

    def test_denials_are_audited(self):
        self.agent("general-purpose")
        lines = self.audit_lines()
        self.assertTrue(lines and lines[-1].endswith("\tdeny:agent-type"), lines)

    def test_doer_rule_unchanged(self):
        doer = self.env(ROLE="doer")
        self.assertAllowed(self.agent("content_writer", env=doer))
        self.assertDenied(self.agent("budget_controller", env=doer), "agent-control")
        self.assertDenied(self.agent("general-purpose", env=doer), "agent-type")


class ControlVerdictFiles(unittest.TestCase):
    def test_hook_list_matches_the_verdict_kinds(self):
        import sys
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        sys.path.insert(0, os.path.join(root, "scripts"))
        from control import verdict
        hooks = support.load_hooks_module(root)
        self.assertEqual(sorted(hooks.CONTROL_VERDICT_FILES),
                         sorted(".mkt/control/" + n for n in verdict.FILE_NAMES.values()))


if __name__ == "__main__":
    unittest.main()
