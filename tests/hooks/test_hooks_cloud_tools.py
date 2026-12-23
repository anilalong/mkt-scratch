"""Tools that only cloud sessions use, as seen in the Day 0 hook spike (2026-10-19).

A routine on claude.ai ran one general-purpose subagent. Its hook log showed the subagent's
last call as tool SubagentHandback, with agent_type and agent_id in the hook input: the
cloud build returns a subagent's answer to the parent session through that tool. Local
`claude -p` runs never call it, so no earlier test saw it. Denying it would leave every
/make subagent call without a result.
"""

from tests.hooks import support


class CloudSubagentHandback(support.HookTestCase):

    HANDBACK = {"result": "First line of README.md"}

    def test_handback_allowed_inside_a_doer_subagent(self):
        self.assertAllowed(self.pre("SubagentHandback", self.HANDBACK, agent_type="content_writer"))

    def test_handback_allowed_for_doer_and_control(self):
        for role in ("doer", "control"):
            with self.subTest(role=role):
                self.assertAllowed(self.pre("SubagentHandback", self.HANDBACK, env=self.env(ROLE=role)))

    def test_handback_still_stopped_by_a_kill_row(self):
        self.set_kill("rows:\n  - scope: all\n    target: \"\"\n    agents: \"\"\n"
                      "    reason: drill\n    by: owner\n    at: 2026-10-19T18:00:00Z\n", raw=True)
        self.assertDenied(self.pre("SubagentHandback", self.HANDBACK, agent_type="content_writer"),
                          "kill-switch")
