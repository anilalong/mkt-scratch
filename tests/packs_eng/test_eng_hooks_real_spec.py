"""The hooks in the installed eng layout with the pack's real spec and the generated agent files
(not the five-agent fixture of tests/packs): subagents, control agents, owner files and cards."""

import os
import shutil
import tempfile

from tests.hooks import support as hs
from tests.packs import support as ps
from tests.packs_eng import support


class RealSpecHookCase(hs.HookTestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="eng-real-hooks-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        root = os.path.join(self.tmp, "repo")
        os.makedirs(root)
        ps.install_pack(root, "eng")
        gen = support.generate_agents(root)
        self.assertEqual(gen.returncode, 0, gen.stdout + gen.stderr)
        for rel, text in (("CLAUDE.md", "# UnplugPDF\n"), ("apps/web/api/index.ts", "export {}\n"),
                          ("apps/web/src/lib/faq.ts", "export {}\n")):
            ps.write(root, rel, text)
        self.root = os.path.realpath(root)
        hs.git_init(self.root)
        self.state = os.path.join(self.tmp, "state")
        self.audit_dir = os.path.join(self.tmp, "audit")
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.kill_file = os.path.join(self.tmp, "kill.yaml")
        self.set_kill(self.kill)
        self.session = "sess-%s" % self.id().rsplit(".", 1)[-1][:40]


class RealSpecHooksTest(RealSpecHookCase):
    def test_the_engineers_run_as_subagents(self):
        for aid in ("frontend_engineer", "tracking_engineer", "qa_engineer"):
            with self.subTest(agent=aid):
                self.assertAllowed(self.pre("Agent", {"subagent_type": aid, "prompt": "work brief"}))

    def test_the_code_reviewer_never_runs_in_a_doer_session(self):
        self.assertDenied(self.pre("Agent", {"subagent_type": "code_reviewer", "prompt": "review"}), "agent-control")

    def test_built_in_agents_are_refused(self):
        self.assertDenied(self.pre("Agent", {"subagent_type": "general-purpose", "prompt": "x"}), "agent-type")

    def test_owner_files_of_the_pack(self):
        for rel in ("eng/CLAUDE.md", "eng/RULES.md", "eng/memory/enable-list.yaml", ".claude/agents/eng_lead.md",
                    ".claude/skills/eng/SKILL.md", "scripts/deploy-from-ci.sh", "apps/web/src/lib/event-parser.ts",
                    "eng/runbooks/kill.md", "eng/policy/scopes.yaml"):
            with self.subTest(path=rel):
                self.assertDenied(self.pre("Write", {"file_path": os.path.join(self.root, rel), "content": "x"}),
                                  "write-path")
        for rel in ("apps/web/src/lib/faq.ts", "eng/memory/01-codebase-map.md", "packages/i18n/ar.json"):
            with self.subTest(path=rel):
                self.assertAllowed(self.pre("Write", {"file_path": os.path.join(self.root, rel), "content": "x"}))

    def test_cards_are_checked_against_the_real_spec(self):
        ps.write(self.root, "eng/cards/E-2026w45-01.md", ps.ENG_CARD.replace("agent: frontend_engineer",
                                                                              "agent: chief_of_staff"))
        block = self.stop().json()
        self.assertEqual(block["decision"], "block")
        self.assertIn("agent is not an agent id from eng/design/spec.json", block["reason"])
        ps.write(self.root, "eng/cards/E-2026w45-01.md", ps.ENG_CARD)
        self.assertIsNone(self.stop().json())

    def test_the_owner_tool_is_not_a_session_script(self):
        self.assertDenied(self.bash("bash eng/core/gen_agents.sh"), "bash-script")
        self.assertDenied(self.bash("scripts/deploy-from-ci.sh --run 1"), "bash-command")


class RealSpecControlHooksTest(RealSpecHookCase):
    """The workflow eng-review runs the Code Reviewer under ROLE=control in this layout. With the real spec
    and agent files, the session writes only the pack's control file (pack.json control_files)."""

    role = "control"

    def test_the_verdict_file_is_the_only_write(self):
        self.assertAllowed(self.pre("Write", {"file_path": os.path.join(self.root, ".mkt", "control", "eng-review.json"),
                                              "content": "{}"}))
        for rel in (".mkt/control/control-check.json", "apps/web/src/lib/faq.ts", "eng/cards/E-2026w45-01.md"):
            with self.subTest(path=rel):
                self.assertDenied(self.pre("Write", {"file_path": os.path.join(self.root, rel), "content": "x"}),
                                  "control-write")


if __name__ == "__main__":
    import unittest
    unittest.main()
