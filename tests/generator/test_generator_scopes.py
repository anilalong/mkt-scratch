"""policy/scopes.yaml: the committed file, its schema, trust levels and the release-1 invariant
that no agent holds WL or spend (scripts/gen_agents.py)."""

import itertools
import os
import unittest

from tests.generator.support import ROOT, gen_agents, miniyaml, read, recorded_trust, seed_text, spec, trust_text
from tests.repo_state import IN_PRODUCT

SCOPES = os.path.join(ROOT, "policy", "scopes.yaml")
AGENT_KEYS = ["id", "level", "trust_lanes", "tools", "allowed"]
GRANT_KEYS = ["agent", "lane", "tool", "one_of", "scope", "condition", "detail", "notes", "at_level", "effective"]
EFFECTIVE = ("R", "WD", gen_agents.NOT_GRANTED)


def render(sp, levels=None, lanes=None):
    trust, _notes = gen_agents.trust_from_text(trust_text(levels, lanes), sp)
    return gen_agents.render_scopes(sp, trust), trust


def grants_of(text, agent):
    return dict((g["lane"], g) for g in miniyaml.loads(text)["grants"] if g["agent"] == agent)


class CommittedFile(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sp = spec()
        cls.text = read(SCOPES)
        cls.data = miniyaml.loads(cls.text)

    def test_committed_file_is_the_seed_output_byte_for_byte(self):
        """The template ships control-state-layout/control/trust.yaml as the seed; the committed
        policy/scopes.yaml is the generator's output for it and for the seed defaults alike. A product
        regenerates the file after a promotion: there it is the output for the levels it records."""
        seed = gen_agents.seed_trust(self.sp)
        from_file, notes = gen_agents.trust_from_text(seed_text(), self.sp)
        self.assertEqual(notes, [])
        self.assertEqual(from_file, seed)
        if IN_PRODUCT:
            seed = from_file = recorded_trust(self.sp)
        self.assertEqual(gen_agents.render_scopes(self.sp, seed), self.text)
        with open(SCOPES, "rb") as f:
            raw = f.read()
        self.assertEqual(raw, gen_agents.render_scopes(self.sp, from_file).encode("utf-8"))
        self.assertTrue(raw.endswith(b"\n") and not raw.endswith(b"\n\n"))
        self.assertNotIn(b"\r", raw)

    def test_schema(self):
        self.assertEqual(sorted(self.data), ["agents", "grants", "release"])
        self.assertEqual(self.data["release"], "1")
        self.assertEqual([a["id"] for a in self.data["agents"]], [a["id"] for a in self.sp["agents"]])
        for a in self.data["agents"]:
            self.assertEqual(list(a), AGENT_KEYS)
        ids = set(a["id"] for a in self.sp["agents"])
        for g in self.data["grants"]:
            with self.subTest(agent=g.get("agent"), lane=g.get("lane")):
                self.assertEqual(list(g), GRANT_KEYS)
                self.assertIn(g["agent"], ids)
                self.assertIn(g["scope"], gen_agents.SCOPES)
                self.assertIn(g["effective"], EFFECTIVE)

    def test_one_agent_entry_per_agent_with_its_tools(self):
        by_id = dict((a["id"], a) for a in self.data["agents"])
        for a in self.sp["agents"]:
            with self.subTest(agent=a["id"]):
                self.assertEqual(by_id[a["id"]]["tools"], " | ".join(a["tools"]))
                lanes = [g["lane"] for g in self.data["grants"] if g["agent"] == a["id"]]
                self.assertEqual(lanes, [g["lane"] for g in gen_agents.agent_grants(a)])
                allowed = ["%s=%s" % (g["lane"], g["effective"]) for g in self.data["grants"]
                           if g["agent"] == a["id"] and g["effective"] in ("R", "WD")]
                self.assertEqual(by_id[a["id"]]["allowed"], ", ".join(allowed))

    def test_release_one_grants_no_write_live_and_no_spend(self):
        for g in self.data["grants"]:
            with self.subTest(agent=g["agent"], lane=g["lane"]):
                self.assertIn(g["effective"], EFFECTIVE)
                if g["scope"] in ("WL", "spend"):
                    self.assertEqual(g["effective"], gen_agents.NOT_GRANTED)
        for a in self.data["agents"]:
            self.assertNotRegex(a["allowed"], r"=(WL|spend)")

    def test_seed_levels_match_contracts_section_7(self):
        # A product's file records its promotions; check the seed output it started from.
        data = miniyaml.loads(gen_agents.render_scopes(self.sp, gen_agents.seed_trust(self.sp))) if IN_PRODUCT \
            else self.data
        by_id = dict((a["id"], a) for a in data["agents"])
        for a in self.sp["agents"]:
            with self.subTest(agent=a["id"]):
                row = by_id[a["id"]]
                if a["level"] == "Control":
                    self.assertEqual(row["level"], "L3")
                    self.assertEqual(row["trust_lanes"], "block=L3, demote=L3, freeze=L3, lower=L3, pause=L3")
                elif a["id"] == "chief_of_staff":
                    self.assertEqual((row["level"], row["trust_lanes"]), ("L0", "stop_all=L3"))
                else:
                    self.assertEqual((row["level"], row["trust_lanes"]), ("L0", ""))

    def test_header_says_generated_and_names_the_contract(self):
        head = self.text.split("\nrelease:", 1)[0]
        self.assertIn("Generated by scripts/gen_agents.py", head)
        self.assertIn("agents-drift", head)
        self.assertIn("docs/CONTRACTS.md", head)
        self.assertIn("Agent generator and tool scopes", head)
        for line in head.splitlines():
            self.assertTrue(line.startswith("#"), line)
            self.assertLessEqual(len(line), 100)


class TrustLevels(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sp = spec()

    def test_no_level_or_lane_ever_grants_wl_or_spend_in_release_1(self):
        """Property over every agent, level and lane set: effective is R, WD or not granted, and
        a WL or spend grant is never effective."""
        lane_sets = [{}, {"stop_all": "L3"}, dict((x, "L3") for x in gen_agents.CONTROL_LANES)]
        for a in self.sp["agents"]:
            for g in gen_agents.agent_grants(a):
                for level, lanes in itertools.product(gen_agents.LEVELS, lane_sets):
                    held = gen_agents.at_level(g, level, lanes)
                    eff = gen_agents.effective_scope(g, held)
                    self.assertIn(eff, EFFECTIVE, (a["id"], g["lane"], level))
                    if g["scope"] in ("WL", "spend"):
                        self.assertEqual(eff, gen_agents.NOT_GRANTED, (a["id"], g["lane"], level))

    def test_l2_condition_follows_the_level(self):
        for level, want in (("L0", "not held at L0 (needs L2)"), ("L1", "not held at L1 (needs L2)"),
                            ("L2", "WL"), ("L3", "WL")):
            text, _trust = render(self.sp, levels={"community_specialist": level})
            g = grants_of(text, "community_specialist")
            with self.subTest(level=level):
                self.assertEqual(g["reddit:wl"]["at_level"], want)
                self.assertEqual(g["reddit:wl"]["effective"], gen_agents.NOT_GRANTED)
                self.assertEqual((g["reddit:r"]["at_level"], g["reddit:r"]["effective"]), ("R", "R"))

    def test_unconditional_wl_internal_is_wd_below_l2_and_in_release_1(self):
        for level, held in (("L0", "WD"), ("L1", "WD"), ("L2", "WL internal")):
            text, _trust = render(self.sp, levels={"cmo": level})
            g = grants_of(text, "cmo")["notion:wl-internal"]
            with self.subTest(level=level):
                self.assertEqual((g["at_level"], g["effective"]), (held, "WD"))
            agent = [a for a in miniyaml.loads(text)["agents"] if a["id"] == "cmo"][0]
            self.assertEqual(agent["level"], level)
            self.assertIn("notion:wl-internal=WD", agent["allowed"])

    def test_control_lanes_come_from_trust_lanes(self):
        text, _trust = render(self.sp, lanes={"budget_controller": "block=L3, pause=L3, freeze=L3, demote=L3"})
        g = grants_of(text, "budget_controller")
        self.assertEqual(g["ramp:spend"]["at_level"], "not held (needs lane lower=L3)")
        self.assertEqual(g["ramp:spend"]["effective"], gen_agents.NOT_GRANTED)
        text, _trust = render(self.sp)
        self.assertEqual(grants_of(text, "budget_controller")["ramp:spend"]["at_level"], "spend")
        self.assertEqual(grants_of(text, "compliance_policy_reviewer")["cms:wl"]["at_level"], "WL")
        text, _trust = render(self.sp, lanes={"chief_of_staff": ""})
        self.assertEqual(grants_of(text, "chief_of_staff")["n8n:wl"]["at_level"], "not held (needs lane stop_all=L3)")

    def test_missing_row_bad_level_and_extra_ids(self):
        text = trust_text(levels={"cmo": "L7"}, drop=("head_pmm", "agent_evaluator"))
        text += "  - id: not_an_agent\n    level: L1\n"
        trust, notes = gen_agents.trust_from_text(text, self.sp)
        seed = gen_agents.seed_trust(self.sp)
        self.assertEqual(trust["head_pmm"], seed["head_pmm"])
        self.assertEqual(trust["agent_evaluator"], seed["agent_evaluator"])
        self.assertEqual(trust["cmo"]["level"], "L0")
        joined = "\n".join(notes)
        for needle in ("head_pmm has no row", "agent_evaluator has no row", "cmo has no valid level", "not_an_agent"):
            self.assertIn(needle, joined)

    def test_malformed_trust_raises(self):
        for text in ("agents: [x]\n", "nothing: here\n", "agents:\n  - level: L0\n"):
            with self.subTest(text=text):
                with self.assertRaises(gen_agents.GenError):
                    gen_agents.trust_from_text(text, self.sp)

    def test_snapshot_round_trip(self):
        text, trust = render(self.sp, levels={"content_writer": "L2", "seo_strategist": "L1"})
        self.assertEqual(gen_agents.snapshot(text), trust)
        for bad in (None, "", "agents: []\n", "release: 1\nagents:\n  - id: cmo\n    level: L9\n", ": no\n"):
            snap = gen_agents.snapshot(bad)
            self.assertTrue(snap is None or snap == {}, bad)


class ScopesFindings(unittest.TestCase):
    """The pull request rule: a file that records the base's levels passes with a note when only
    control/trust.yaml moved; any other difference fails."""

    @classmethod
    def setUpClass(cls):
        cls.sp = spec()
        cls.seed = gen_agents.seed_trust(cls.sp)
        cls.seed_text = gen_agents.render_scopes(cls.sp, cls.seed)
        cls.live_text, cls.live = render(cls.sp, levels={"content_writer": "L1"})

    def find(self, head, trust, base=None, pr=True):
        return gen_agents.scopes_findings(self.sp, head, trust, "control/trust.yaml on control-state", base, pr)

    def test_equal_passes(self):
        self.assertEqual(self.find(self.seed_text, self.seed), ([], []))
        self.assertEqual(self.find(self.live_text, self.live, self.seed_text), ([], []))

    def test_stale_levels_inherited_from_the_base_are_a_note(self):
        findings, notes = self.find(self.seed_text, self.live, base=self.seed_text)
        self.assertEqual(findings, [])
        self.assertEqual(len(notes), 1)
        self.assertIn("content_writer L0 -> L1", notes[0])
        self.assertIn("scripts/gen_agents.sh --trust-ref origin/control-state", notes[0])

    def test_changed_levels_that_trust_does_not_hold_fail(self):
        edited, _t = render(self.sp, levels={"cmo": "L2"})
        findings, notes = self.find(edited, self.seed, base=self.seed_text)
        self.assertEqual([f[0] for f in findings], ["trust"])
        self.assertIn("cmo L2 -> L0", findings[0][2])
        self.assertEqual(notes, [])
        # Outside a pull request (the CLI) the same stale file fails too.
        findings, _n = self.find(self.seed_text, self.live, base=self.seed_text, pr=False)
        self.assertEqual([f[0] for f in findings], ["trust"])

    def test_hand_edit_fails_even_with_the_base_levels(self):
        edited = self.seed_text.replace("effective: not granted (release 1)", "effective: WL", 1)
        findings, _n = self.find(edited, self.seed, base=self.seed_text)
        self.assertEqual([(f[0], f[1]) for f in findings], [("drift", "policy/scopes.yaml")])
        one_byte = self.seed_text[:-2] + "X\n"
        self.assertEqual(self.find(one_byte, self.seed, base=self.seed_text)[0][0][0], "drift")
        self.assertEqual(self.find(None, self.seed, base=self.seed_text)[0], [("drift", "policy/scopes.yaml", "missing")])

    def test_no_base_file_means_the_levels_must_be_live(self):
        findings, _n = self.find(self.seed_text, self.live, base=None)
        self.assertEqual([f[0] for f in findings], ["trust"])


if __name__ == "__main__":
    unittest.main()
