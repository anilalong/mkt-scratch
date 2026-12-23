"""scripts/checks/agents-drift.py on temporary git repositories holding the real generator files.

The check code runs from this repository (as from the base commit in CI); the pull request's
files are read from git objects at HEAD_SHA. Trust comes from the seed while the switch is off,
and from a fake gh (the contents API on control-state) while it is on.
"""

import json
import unittest

from tests.control_lib.fakes import FakeGh
from tests.generator.support import DriftRepo, gen_agents, miniyaml, spec, trust_text

PLAN = "claude/plan/2026-11-02"
OWNER = "owner/regenerate"
TRUST_KEY = "control-state:control/trust.yaml"
FOUNDATION = ["cmo", "chief_of_staff", "head_pmm", "positioning_messaging_specialist"]


def tearDownModule():
    DriftRepo.cleanup_drift_template()


class DriftCheck(unittest.TestCase):
    def setUp(self):
        self.repo = DriftRepo.from_drift_template()

    def tearDown(self):
        self.repo.close()

    def wake(self, ids, branch=PLAN):
        self.repo.branch(branch)
        self.repo.wake_many(ids)
        self.repo.set_awake(ids)

    def assertPasses(self, **kw):
        code, out, summary = self.repo.drift(**kw)
        self.assertEqual(code, 0, out)
        self.assertIn("agents-drift: pass", out)
        self.assertIn("Pass", summary)
        return out

    def assertFails(self, rule, subject=None, **kw):
        code, out, summary = self.repo.drift(**kw)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL %s" % rule + ((" " + subject) if subject else ""), out)
        self.assertIn(rule, summary)
        return out

    # -- applicability

    def test_not_applicable_without_generator_paths(self):
        self.repo.branch("claude/make/2026-10-20/B-2026w43-01")
        self.repo.write("drafts/hero.md", "draft\n")
        self.repo.commit()
        code, out, summary = self.repo.drift(ref="claude/make/2026-10-20/B-2026w43-01")
        self.assertEqual(code, 0, out)
        self.assertIn("not applicable", out)
        self.assertIn("Not applicable", summary)

    def test_template_itself_passes(self):
        """An owner pull request that touches the enable list and changes nothing generated."""
        self.repo.branch(OWNER)
        self.repo.append("memory/enable-list.yaml", "# comment\n")
        self.repo.commit()
        out = self.assertPasses(ref=OWNER)
        self.assertIn("seed levels", out)

    # -- wakes

    def test_wake_pr_passes(self):
        self.wake(FOUNDATION)
        self.repo.commit("wake")
        self.assertPasses()

    def test_one_byte_edit_of_an_awake_file_fails(self):
        self.wake(FOUNDATION)
        data = bytearray(self.repo.read_bytes(".claude/agents/cmo.md"))
        data[100] = ord("X") if data[100] != ord("X") else ord("Y")
        self.repo.write_bytes(".claude/agents/cmo.md", bytes(data))
        self.repo.commit("wake and edit")
        out = self.assertFails("drift", ".claude/agents/cmo.md")
        self.assertIn("Fix: the owner runs scripts/gen_agents.sh", out)

    def test_hand_edit_of_a_dormant_file_on_an_owner_branch_fails(self):
        self.repo.branch(OWNER)
        self.repo.append("agents-dormant/seo_strategist.md", "Also write the tweets.\n")
        self.repo.commit()
        self.assertFails("drift", "agents-dormant/seo_strategist.md", ref=OWNER)

    def test_move_without_the_enable_list_fails(self):
        self.repo.branch(PLAN)
        self.repo.wake("head_pmm")
        self.repo.commit()
        self.assertFails("layout", ".claude/agents/head_pmm.md")

    def test_enable_list_without_the_move_fails(self):
        self.repo.branch(PLAN)
        self.repo.set_awake(["cmo"])
        self.repo.commit()
        self.assertFails("layout", "agents-dormant/cmo.md")

    def test_stray_agent_file_fails(self):
        self.repo.branch(OWNER)
        self.repo.write("agents-dormant/growth_hacker.md", "---\nname: growth_hacker\n---\n")
        self.repo.commit()
        self.assertFails("layout", "agents-dormant/growth_hacker.md", ref=OWNER)

    # -- policy/scopes.yaml

    def test_hand_edit_of_scopes_fails(self):
        self.repo.branch(OWNER)
        text = self.repo.read("policy/scopes.yaml")
        self.repo.write("policy/scopes.yaml", text.replace("effective: not granted (release 1)", "effective: WL", 1))
        self.repo.commit()
        self.assertFails("drift", "policy/scopes.yaml", ref=OWNER)

    def test_level_edit_in_scopes_fails_even_when_consistent(self):
        """A hand edit that changes a recorded level and regenerates around it still fails: the
        levels must be those of control/trust.yaml (here the seed, the switch is off)."""
        self.repo.branch(OWNER)
        trust = gen_agents.seed_trust(spec())
        trust["cmo"] = {"level": "L2", "lanes": {}}
        self.repo.regenerate_scopes(trust)
        self.repo.commit()
        out = self.assertFails("trust", "policy/scopes.yaml", ref=OWNER)
        self.assertIn("cmo L2 -> L0", out)

    def test_spec_change_without_regeneration_fails(self):
        self.repo.branch(OWNER)
        sp = json.loads(self.repo.read("design/spec.json"))
        for a in sp["agents"]:
            if a["id"] == "content_writer":
                a["tools"][0] = "Google Docs, Notion (WD)"
        self.repo.write("design/spec.json", json.dumps(sp, indent=1, ensure_ascii=False) + "\n")
        self.repo.commit()
        out = self.assertFails("drift", "policy/scopes.yaml", ref=OWNER)
        self.assertIn("FAIL drift agents-dormant/content_writer.md", out)
        # The owner regenerates both outputs: green.
        self.repo.regenerate_scopes(gen_agents.seed_trust(sp))
        import export_agents
        self.repo.write("agents-dormant/content_writer.md", export_agents.render_all(sp, ["content_writer"])["content_writer"])
        self.repo.commit("regenerate")
        self.assertPasses(ref=OWNER)

    def test_unknown_tools_format_in_the_spec_fails_loudly(self):
        self.repo.branch(OWNER)
        sp = json.loads(self.repo.read("design/spec.json"))
        sp["agents"][0]["tools"].append("Slack (post anything)")
        self.repo.write("design/spec.json", json.dumps(sp, indent=1, ensure_ascii=False) + "\n")
        self.repo.commit()
        out = self.assertFails("input", "head", ref=OWNER)
        self.assertIn("unknown clause", out)

    def test_generator_code_change_is_checked_with_a_note(self):
        self.repo.branch(OWNER)
        self.repo.write("scripts/gen_agents.py", "# changed\n")
        self.repo.commit()
        out = self.assertPasses(ref=OWNER)
        self.assertIn("changes generator code (scripts/gen_agents.py)", out)

    # -- trust while the switch is on

    def fake(self, trust=None, routes=None):
        files = {} if trust is None else {TRUST_KEY: {"content": trust, "sha": "t1"}}
        return FakeGh(routes=routes or [], files=files)

    def test_switch_on_reads_trust_through_the_api(self):
        self.wake(FOUNDATION)
        self.repo.commit()
        with self.fake(trust_text()) as gh:
            out = self.assertPasses(switch="true", extra_env=gh.vars())
            calls = gh.calls()
        self.assertIn("control/trust.yaml on control-state", out)
        self.assertEqual([(c["method"], c["path"]) for c in calls],
                         [("GET", "repos/acme/mkt/contents/control/trust.yaml?ref=control-state")])
        self.assertTrue(calls[0]["has_token"])

    def test_switch_on_fails_closed_without_trust(self):
        self.wake(FOUNDATION)
        self.repo.commit()
        with self.fake(None) as gh:
            out = self.assertFails("trust", "control/trust.yaml", switch="true", extra_env=gh.vars())
        self.assertIn("not found on control-state", out)
        routes = [{"method": "GET", "path": "repos/acme/mkt/contents/control/trust.yaml", "status": 500,
                   "body": {"message": "Server Error"}}]
        with self.fake(trust_text(), routes=routes) as gh:
            out = self.assertFails("trust", "control/trust.yaml", switch="true", extra_env=gh.vars())
        self.assertIn("fails closed", out)
        with self.fake(trust_text(), routes=[dict(routes[0], status=403, body={"message": "Forbidden"})]) as gh:
            self.assertFails("trust", "control/trust.yaml", switch="true", extra_env=gh.vars())
        with self.fake("agents: [broken]\n") as gh:
            self.assertFails("trust", "control/trust.yaml", switch="true", extra_env=gh.vars())

    def test_switch_off_values_use_the_seed_without_a_call(self):
        self.wake(FOUNDATION)
        self.repo.commit()
        for value in ("", "false", "TRUE", " true"):
            with self.subTest(value=value):
                with self.fake(None) as gh:
                    out = self.assertPasses(switch=value, extra_env=gh.vars())
                    self.assertEqual(gh.calls(), [])
                self.assertIn("MKT_CONTROL_ENABLED is not exactly true", out)

    def test_promotion_on_control_state_is_a_note_until_the_owner_regenerates(self):
        live = trust_text(levels={"content_writer": "L1"})
        self.wake(FOUNDATION)
        self.repo.commit()
        with self.fake(live) as gh:
            out = self.assertPasses(switch="true", extra_env=gh.vars())
        self.assertIn("records older trust levels than control/trust.yaml on control-state", out)
        self.assertIn("content_writer L0 -> L1", out)

        # The owner's regeneration with the live levels passes with no note.
        self.repo.checkout("main")
        self.repo.branch(OWNER)
        trust, _n = gen_agents.trust_from_text(live, spec())
        self.repo.regenerate_scopes(trust)
        self.repo.commit()
        with self.fake(live) as gh:
            out = self.assertPasses(ref=OWNER, switch="true", extra_env=gh.vars())
        self.assertNotIn("older trust levels", out)
        # A regeneration with levels control-state does not hold fails.
        with self.fake(trust_text(levels={"content_writer": "L0"})) as gh:
            self.assertFails("trust", "policy/scopes.yaml", ref=OWNER, switch="true", extra_env=gh.vars())


class RepoShape(unittest.TestCase):
    def test_enable_list_helper_keeps_the_format(self):
        repo = DriftRepo.from_drift_template()
        try:
            repo.set_awake(["cmo"])
            data = miniyaml.loads(repo.read("memory/enable-list.yaml"))
            self.assertEqual(data["awake"], ["cmo"])
        finally:
            repo.close()


if __name__ == "__main__":
    unittest.main()
