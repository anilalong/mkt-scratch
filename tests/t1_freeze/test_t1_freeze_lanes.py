"""Lane names, slugs and switches for the T1 path (scripts/control/gate_t1.py)."""

import json
import os
import unittest

from tests.repo_state import IN_PRODUCT
from tests.t1_freeze import support as s

from control import gate_t1, ladder  # noqa: E402


class LaneNameTest(unittest.TestCase):
    def test_slug_replaces_the_colon(self):
        self.assertEqual(gate_t1.lane_slug("dryrun:noop"), "dryrun-noop")
        self.assertEqual(gate_t1.lane_slug("customer-io:wl"), "customer-io-wl")
        self.assertEqual(gate_t1.tool_slug("customer-io:wl"), "customer-io")
        for bad in ("dryrun", "Dryrun:noop", "a:b:c", "a :b", "", None, "live/x", "a:-b"):
            with self.subTest(lane=bad):
                with self.assertRaises(ValueError):
                    gate_t1.lane_slug(bad)

    def test_switch_names(self):
        self.assertEqual(gate_t1.switch_name("dryrun:noop", "T1"), "MKT_LANE_DRYRUN_NOOP_T1")
        self.assertEqual(gate_t1.switch_name("customer-io:wl", "ENABLED"), "MKT_LANE_CUSTOMER_IO_WL_ENABLED")
        with self.assertRaises(ValueError):
            gate_t1.switch_name("dryrun:noop", "ON")

    def test_switches_are_on_only_for_exactly_true(self):
        on = gate_t1.switches(s.LANE, json.dumps(s.ON_VARS))
        self.assertEqual(on, {"enabled": True, "t1": True})
        for value in ("TRUE", " true", "yes", "1", "", "false"):
            with self.subTest(value=value):
                v = dict(s.ON_VARS, MKT_LANE_DRYRUN_NOOP_T1=value)
                self.assertEqual(gate_t1.switches(s.LANE, json.dumps(v)), {"enabled": True, "t1": False})
        self.assertEqual(gate_t1.switches(s.LANE, ""), {"enabled": False, "t1": False})
        self.assertEqual(gate_t1.switches(s.LANE, "not json"), {"enabled": False, "t1": False})
        self.assertEqual(gate_t1.switches(s.LANE, "[1, 2]"), {"enabled": False, "t1": False})
        # Another lane's switch does not open this lane.
        other = {"MKT_LANE_REDDIT_WL_ENABLED": "true", "MKT_LANE_REDDIT_WL_T1": "true"}
        self.assertEqual(gate_t1.switches(s.LANE, json.dumps(other)), {"enabled": False, "t1": False})


class KnownLanesTest(unittest.TestCase):
    def setUp(self):
        self.grants = gate_t1.load_grants()

    def test_the_wl_lanes_of_scopes_yaml_plus_the_drill_lane(self):
        lanes = gate_t1.known_lanes(self.grants)
        self.assertIn("dryrun:noop", lanes)
        self.assertIn("reddit:wl", lanes)
        self.assertNotIn("reddit:r", lanes)
        self.assertNotIn("notion:wl-internal", lanes)
        self.assertNotIn("meta-ads-api:spend", lanes)
        self.assertTrue(all(gate_t1.lane_slug(lane) for lane in lanes))
        # Every slug names exactly one lane, so live/<slug> is never ambiguous.
        slugs = [gate_t1.lane_slug(lane) for lane in lanes]
        self.assertEqual(len(slugs), len(set(slugs)))

    def test_lane_of_base(self):
        lanes = gate_t1.known_lanes(self.grants)
        self.assertEqual(gate_t1.lane_of_base("live/dryrun-noop", lanes), "dryrun:noop")
        self.assertEqual(gate_t1.lane_of_base("live/reddit-wl", lanes), "reddit:wl")
        for bad in ("main", "live/", "live/reddit", "live/reddit-r", "live/../main", "live/Reddit-wl",
                    "claude/live/dryrun-noop", None):
            with self.subTest(base=bad):
                self.assertIsNone(gate_t1.lane_of_base(bad, lanes))

    def test_a_slug_shared_by_two_lanes_names_none(self):
        self.assertIsNone(gate_t1.lane_for_slug("a-b-c", ["a:b-c", "a-b:c"]))
        self.assertEqual(gate_t1.lane_for_slug("a-b-c", ["a:b-c"]), "a:b-c")

    def test_cli_lists_lanes_and_refuses_in_a_session(self):
        import subprocess
        script = os.path.join(s.ROOT, "scripts", "control", "gate_t1.py")
        p = subprocess.run(["python3", script, "lanes"], env=s.clean_env(), stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        rows = json.loads(p.stdout)
        drill = [r for r in rows if r["lane"] == "dryrun:noop"][0]
        self.assertEqual({k: drill[k] for k in ("lane", "slug", "branch", "registered", "enabled", "t1")},
                         {"lane": "dryrun:noop", "slug": "dryrun-noop", "branch": "live/dryrun-noop", "registered": True,
                          "enabled": "MKT_LANE_DRYRUN_NOOP_ENABLED", "t1": "MKT_LANE_DRYRUN_NOOP_T1"})
        self.assertIn(s.AGENT, drill["agents"], "policy/lanes.yaml names the drill lane's agent")
        reddit = [r for r in rows if r["lane"] == "reddit:wl"][0]
        held = gate_t1.lane_registry()
        for r in rows:
            self.assertEqual(r["registered"], r["lane"] in held, "registered exactly when policy/lanes.yaml holds it")
        if not IN_PRODUCT:
            self.assertFalse(reddit["registered"], "a design WL lane is not a lane until policy/lanes.yaml holds it")
        for name, value in (("ROLE", "doer"), ("ROLE", "control"), ("CLAUDE_CODE_REMOTE", "true"), ("CLAUDECODE", "1")):
            with self.subTest(var=name, value=value):
                p = subprocess.run(["python3", script, "lanes"], env=s.clean_env(**{name: value}),
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
                self.assertEqual(p.returncode, 1)
                self.assertIn("refused", p.stderr)
                self.assertEqual(p.stdout, "")


class LaneHoldTest(unittest.TestCase):
    """The agent holds the lane at L2 (CONTRACTS pending t1_freeze: the T1 eligibility rule)."""

    def setUp(self):
        self.grants = gate_t1.load_grants()

    def hold(self, lane="dryrun:noop", agent=s.AGENT, **row):
        trust = ladder.parse_trust(s.trust_text({agent: row}) if row else s.layout("trust.yaml"))
        return gate_t1.lane_hold(trust, agent, lane, self.grants)

    def test_drill_lane_needs_an_explicit_entry_and_level_l2(self):
        self.assertEqual(self.hold(level="L2", lanes="dryrun:noop=L2"), (True, ""))
        self.assertEqual(self.hold(level="L2", lanes="dryrun:noop=L3")[0], True)
        self.assertFalse(self.hold(level="L2", lanes="")[0], "no entry: the drill lane is closed")
        self.assertFalse(self.hold(level="L1", lanes="dryrun:noop=L2")[0], "the entry never raises the level")
        self.assertFalse(self.hold(level="L0", lanes="dryrun:noop=L3")[0])
        self.assertFalse(self.hold(level="L2", lanes="dryrun:noop=L1")[0])
        self.assertFalse(self.hold(level="L2", lanes="dryrun:noop=L2", paused="yes")[0])

    def test_design_lane_needs_the_wl_grant_at_l2(self):
        # community_specialist has reddit:wl with condition L2 in policy/scopes.yaml.
        cs = "community_specialist"
        self.assertEqual(self.hold("reddit:wl", cs, level="L2", lanes=""), (True, ""))
        self.assertFalse(self.hold("reddit:wl", cs, level="L1", lanes="")[0])
        self.assertFalse(self.hold("reddit:wl", cs, level="L2", lanes="reddit:wl=L1")[0],
                         "a lanes entry below L2 closes the lane for that agent")
        # A lane the design never gives the agent.
        ok, note = self.hold("webflow:wl", cs, level="L2", lanes="")
        self.assertFalse(ok)
        self.assertIn("no WL grant", note)

    def test_controls_and_unknown_agents_never_hold_a_t1_lane(self):
        trust = ladder.parse_trust(s.layout("trust.yaml"))
        for agent in ("compliance_policy_reviewer", "budget_controller", "nobody"):
            with self.subTest(agent=agent):
                self.assertFalse(gate_t1.lane_hold(trust, agent, "dryrun:noop", self.grants)[0])


if __name__ == "__main__":
    unittest.main()
