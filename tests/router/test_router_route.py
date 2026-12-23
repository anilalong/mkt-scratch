"""Router tests: scripts/route.py against the department page's route() logic, case by case."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import route  # noqa: E402
from lib import spec  # noqa: E402

TIERS = spec.load_spec(ROOT)["hitl"]["tiers"]
NO_GUARDRAILS = os.path.join(ROOT, "tests", "router", "no-such-guardrails.yaml")


def run(**raw):
    """Route with the page defaults. Keyword names are the JSON input keys."""
    th = raw.pop("_th", dict(route.DEFAULTS))
    return route.route(route.normalize(raw), th, TIERS)


class PageLogicTest(unittest.TestCase):
    # The page's own default state: New paid campaign, $30/day, reach 800, L2, confidence high.
    def test_01_page_default_state(self):
        r = run(action="new_paid_campaign", spend_per_day=30, reach=800, level="L2")
        self.assertEqual(r["tier"], "T2")
        self.assertFalse(r["blocked"])
        self.assertEqual(r["reasons"], [
            "Base tier for this action: T2",
            "Money leaves the account outside a bid or budget change inside an approved cap: T2 minimum",
        ])

    def test_02_research_internal_is_t0(self):
        r = run(action="research_draft", level="L2")
        self.assertEqual(r["tier"], "T0")
        self.assertEqual(r["reasons"], ["Base tier for this action: T0"])

    def test_03_research_at_l0_stays_t0_with_l0_note(self):
        r = run(action="research_draft", level="L0")
        self.assertEqual(r["tier"], "T0")
        self.assertTrue(r["reasons"][-1].startswith("Agent at L0 cannot execute"))

    def test_04_default_level_is_l0(self):
        r = run(action="scheduled_post")
        self.assertEqual(r["tier"], "T2")
        self.assertIn("Agent at L0 or L1: any external action is at least T2", r["reasons"])

    def test_05_bid_change_inside_cap_at_l2_is_t1(self):
        r = run(action="bid_budget_change", spend_per_day=30, level="L2")
        self.assertEqual(r["tier"], "T1")
        self.assertIn("Agent is L2 or higher and inside a template and cap: T1 allowed", r["reasons"])

    def test_06_bid_change_over_20pct_is_t2(self):
        r = run(action="bid_budget_change", spend_per_day=30, level="L2", over_20pct_cap=True)
        self.assertEqual(r["tier"], "T2")
        self.assertIn("Bid or budget change above 20% of the cap leaves the T1 band: T2", r["reasons"])

    def test_07_over_20pct_ignored_for_actions_without_spend_band(self):
        r = run(action="scheduled_post", level="L2", over_20pct_cap=True)
        self.assertEqual(r["tier"], "T1")

    def test_08_l0_external_action_is_t2(self):
        r = run(action="review_reply", level="L0")
        self.assertEqual(r["tier"], "T2")

    def test_09_l1_external_action_is_t2(self):
        r = run(action="email_push_segment", level="L1")
        self.assertEqual(r["tier"], "T2")

    def test_10_untrusted_raises_external_only(self):
        self.assertEqual(run(action="scheduled_post", level="L2", untrusted_inputs=True)["tier"], "T2")
        self.assertEqual(run(action="research_draft", level="L2", untrusted_inputs=True)["tier"], "T0")

    def test_11_spend_band_non_spend_action(self):
        # Any spend on an action outside the bid band is T2 minimum; 50 or more is the T2 band.
        r49 = run(action="research_draft", level="L2", spend_per_day=49)
        self.assertEqual(r49["tier"], "T2")
        self.assertIn("Money leaves the account", r49["reasons"][1])
        r50 = run(action="research_draft", level="L2", spend_per_day=50)
        self.assertEqual(r50["reasons"][1], "Spend of $50 or more per day is T2")

    def test_12_spend_bands_bid_change(self):
        self.assertEqual(run(action="bid_budget_change", level="L2", spend_per_day=49)["tier"], "T1")
        self.assertEqual(run(action="bid_budget_change", level="L2", spend_per_day=50)["tier"], "T2")
        self.assertEqual(run(action="bid_budget_change", level="L2", spend_per_day=500)["tier"], "T2")
        r = run(action="bid_budget_change", level="L2", spend_per_day=501)
        self.assertEqual(r["tier"], "T3")
        self.assertIn("Spend above $500 per day is T3", r["reasons"])

    def test_13_zero_spend_changes_nothing(self):
        self.assertEqual(run(action="scheduled_post", level="L2", spend_per_day=0)["tier"], "T1")

    def test_14_reach_threshold_is_strictly_above(self):
        self.assertEqual(run(action="scheduled_post", level="L2", reach=1000)["tier"], "T1")
        r = run(action="scheduled_post", level="L2", reach=1001)
        self.assertEqual(r["tier"], "T2")
        self.assertIn("Reach above 1,000 is T2", r["reasons"])

    def test_15_reach_raises_internal_work(self):
        self.assertEqual(run(action="research_draft", level="L2", reach=5000)["tier"], "T2")

    def test_16_contact_named_person(self):
        r = run(action="research_draft", level="L2", contact_named_person=True)
        self.assertEqual(r["tier"], "T2")
        self.assertIn("Contact with a named person: T2 for the draft. Sending from your accounts is T3.", r["reasons"])

    def test_17_claim_not_on_sheet(self):
        r = run(action="research_draft", level="L3", claim_not_on_sheet=True)
        self.assertEqual(r["tier"], "T2")

    def test_18_always_t3_actions(self):
        for key in ("price_trial_paywall", "contract_payment_card", "crisis_legal_statement", "list_export_audience"):
            r = run(action=key, level="L3")
            self.assertEqual(r["tier"], "T3", key)
            self.assertIn("Price, legal, privacy, data export, cards and caps are always T3", r["reasons"])

    def test_19_touches_sensitive_is_t3(self):
        self.assertEqual(run(action="research_draft", level="L2", touches_sensitive=True)["tier"], "T3")

    def test_20_freeze_blocks(self):
        r = run(action="research_draft", level="L2", freeze_active=True)
        self.assertTrue(r["blocked"])
        self.assertEqual(r["tier"], "T0")
        self.assertIn("A guardrail or freeze is active on this lane. The router blocks and sends it to you.", r["reasons"])
        self.assertEqual(r["approver"], "Human owner")
        self.assertTrue(r["sla"].startswith("Blocked"))

    def test_21_irreversible_bumps_one(self):
        self.assertEqual(run(action="research_draft", level="L2", irreversible=True)["tier"], "T1")
        self.assertEqual(run(action="scheduled_post", level="L2", irreversible=True)["tier"], "T2")

    def test_22_first_run_bumps_one(self):
        r = run(action="new_paid_campaign", level="L2", first_run=True)
        self.assertEqual(r["tier"], "T3")
        self.assertIn("First time for this agent: one tier up", r["reasons"])

    def test_23_low_confidence_bumps_one(self):
        r = run(action="scheduled_post", level="L2", confidence=0.5)
        self.assertEqual(r["tier"], "T2")
        self.assertIn("Confidence below 0.7: one tier up", r["reasons"])
        self.assertEqual(run(action="scheduled_post", level="L2", confidence=0.7)["tier"], "T1")

    def test_24_max_is_t3(self):
        r = run(action="price_trial_paywall", level="L2", irreversible=True, first_run=True, confidence=0.1,
                spend_per_day=10000, reach=10 ** 6)
        self.assertEqual(r["tier"], "T3")
        self.assertNotIn("Not reversible within 24 hours: one tier up", r["reasons"])

    def test_25_order_untrusted_then_bumps(self):
        # untrusted lifts T1 to T2 first, then irreversible lifts it to T3 (page order)
        r = run(action="scheduled_post", level="L2", untrusted_inputs=True, irreversible=True)
        self.assertEqual(r["tier"], "T3")

    def test_26_stacked_bumps_on_internal_work(self):
        self.assertEqual(run(action="research_draft", level="L2", irreversible=True, first_run=True)["tier"], "T2")

    def test_27_t1_below_l2_becomes_t2(self):
        # Page shows T1 here; the design's T1 rule needs L2, so the port raises it to T2.
        r = run(action="research_draft", level="L0", first_run=True)
        self.assertEqual(r["tier"], "T2")
        self.assertIn("T1 needs an agent at L2 or higher: T2", r["reasons"])
        self.assertEqual(run(action="research_draft", level="L2", first_run=True)["tier"], "T1")

    def test_28_instruction_found_is_t2_minimum(self):
        r = run(action="research_draft", level="L2", instruction_found=True)
        self.assertEqual(r["tier"], "T2")

    def test_29_tier_floor_never_lowers(self):
        r = run(action="research_draft", level="L2", tier_floor="T2")
        self.assertEqual(r["tier"], "T2")
        r = run(tier_floor="T2", confidence=0.5)
        self.assertEqual(r["tier"], "T3")
        self.assertEqual(r["reasons"][0], "Base tier from the brief: T2")
        self.assertEqual(run(tier_floor="T0")["tier"], "T0")

    def test_30_approver_and_sla_from_spec(self):
        for key, tier in (("research_draft", "T0"), ("new_claim", "T2"), ("price_trial_paywall", "T3")):
            r = run(action=key, level="L2")
            idx = int(r["tier"][1])
            self.assertEqual(r["tier"], tier)
            self.assertEqual(r["approver"], TIERS[idx]["approver"])
            self.assertEqual(r["sla"], TIERS[idx]["sla"])

    def test_31_usage_errors(self):
        for raw in ({}, {"action": "nope"}, {"action": "research_draft", "level": "L7"},
                    {"action": "research_draft", "confidence": 1.5},
                    {"action": "research_draft", "spend_per_day": -1},
                    {"action": "research_draft", "bogus": 1}):
            with self.assertRaises(route.UsageError, msg=str(raw)):
                route.normalize(raw)


class ThresholdTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "guardrails.yaml")

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, text):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(text)

    def test_missing_file_uses_page_defaults(self):
        th, notes = route.load_thresholds(self.path)
        self.assertEqual(th, {"t2_spend_per_day": 50, "t3_spend_per_day": 500, "t2_reach": 1000})
        self.assertEqual(notes, [])

    def test_overrides_from_router_map(self):
        self.write('router:\n  t2_spend_per_day: "100"   # USD\n  t3_spend_per_day: 1000\n  t2_reach: 5000\n'
                   'rows:\n  - id: g01\n    signal: x\n')
        th, _ = route.load_thresholds(self.path)
        self.assertEqual(th, {"t2_spend_per_day": 100, "t3_spend_per_day": 1000, "t2_reach": 5000})
        self.assertEqual(run(action="bid_budget_change", level="L2", spend_per_day=600, _th=th)["tier"], "T2")
        r = run(action="bid_budget_change", level="L2", spend_per_day=1001, _th=th)
        self.assertEqual(r["tier"], "T3")
        self.assertIn("Spend above $1,000 per day is T3", r["reasons"])
        self.assertEqual(run(action="bid_budget_change", level="L2", spend_per_day=99, _th=th)["tier"], "T1")
        self.assertEqual(run(action="scheduled_post", level="L2", reach=2000, _th=th)["tier"], "T1")

    def test_empty_and_invalid_values_keep_defaults(self):
        self.write('router:\n  t2_spend_per_day: ""\n  t3_spend_per_day: 1.5k\n  t2_reach:\n')
        th, notes = route.load_thresholds(self.path)
        self.assertEqual(th, dict(route.DEFAULTS))
        self.assertEqual(len(notes), 1)
        self.assertIn("t3_spend_per_day", notes[0])

    def test_unparseable_file_falls_back_to_router_block(self):
        self.write('router:\n  t2_spend_per_day: 75\n  t3_spend_per_day: ""\nrows: [broken, flow]\n')
        th, notes = route.load_thresholds(self.path)
        self.assertEqual(th["t2_spend_per_day"], 75)
        self.assertEqual(th["t3_spend_per_day"], 500)
        self.assertTrue(notes)


class CliTest(unittest.TestCase):
    def sh(self, *args):
        env = dict(os.environ)
        env.pop("CLAUDE_PROJECT_DIR", None)
        return subprocess.run([os.path.join(SCRIPTS, "route.sh")] + list(args),
                              capture_output=True, text=True, env=env, timeout=30)

    def test_flags_output_one_json_line(self):
        p = self.sh("--action", "new_paid_campaign", "--spend-per-day", "30", "--reach", "800", "--level", "L2",
                    "--guardrails", NO_GUARDRAILS)
        self.assertEqual(p.returncode, 0, p.stderr)
        lines = p.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1)
        out = json.loads(lines[0])
        self.assertEqual(sorted(out), ["approver", "blocked", "reasons", "sla", "tier"])
        self.assertEqual(out["tier"], "T2")

    def test_json_input_matches_flags(self):
        a = self.sh("--action", "scheduled_post", "--level", "L2", "--untrusted-inputs", "--irreversible",
                    "--guardrails", NO_GUARDRAILS)
        b = self.sh("--json", '{"action": "scheduled_post", "level": "L2", "untrusted-inputs": true, '
                              '"irreversible": "yes"}', "--guardrails", NO_GUARDRAILS)
        self.assertEqual(a.returncode, 0, a.stderr)
        self.assertEqual(json.loads(a.stdout), json.loads(b.stdout))
        self.assertEqual(json.loads(a.stdout)["tier"], "T3")

    def test_json_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "in.json")
            with open(path, "w") as f:
                json.dump({"action": "research_draft", "freeze_active": True}, f)
            out = json.loads(self.sh("--json-file", path, "--guardrails", NO_GUARDRAILS).stdout)
        self.assertTrue(out["blocked"])

    def test_threshold_file_flag(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "guardrails.yaml")
            with open(path, "w") as f:
                f.write("router:\n  t2_spend_per_day: 10\n  t3_spend_per_day: 20\n  t2_reach: 100\n")
            out = json.loads(self.sh("--action", "bid_budget_change", "--level", "L2", "--spend-per-day", "21",
                                     "--guardrails", path).stdout)
        self.assertEqual(out["tier"], "T3")
        self.assertIn("Spend above $20 per day is T3", out["reasons"])

    def test_card_signals(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "B-2026w43-01.md")
            with open(path, "w") as f:
                f.write("---\nbrief_id: B-2026w43-01\nagent: head_pmm\ntier: T0\nconfidence: 0.5\n"
                        "instruction_found: no\nfirst_run: no\nsources: none\npii_scan: clean\n"
                        "status: done\naction_hash: none\n---\n")
            out = json.loads(self.sh("--tier-floor", "T0", "--card", path, "--guardrails", NO_GUARDRAILS).stdout)
            self.assertEqual(out["tier"], "T2")  # T0 -> T1 (confidence) -> T2 (T1 needs L2)
            with open(path, "w") as f:
                f.write("---\nbrief_id: B-2026w43-01\nagent: head_pmm\ntier: T2\nconfidence: 0.9\n"
                        "instruction_found: yes\nfirst_run: yes\nsources: none\npii_scan: clean\n"
                        "status: done\naction_hash: none\n---\n")
            out = json.loads(self.sh("--tier-floor", "T0", "--card", path, "--guardrails", NO_GUARDRAILS).stdout)
            # instruction found: T2. The card's first_run is ignored with --tier-floor: the brief's
            # tier already holds the first-run step.
            self.assertEqual(out["tier"], "T2")
            out = json.loads(self.sh("--action", "research_draft", "--card", path,
                                     "--guardrails", NO_GUARDRAILS).stdout)
            self.assertEqual(out["tier"], "T3")  # without a floor the card's first_run counts: T2, then T3

    def test_first_run_raises_the_tier_once(self):
        """Regression (review F4, roadmap): a first deliverable was routed T2 for the brief (first run)
        and then T3 by the card re-route, which read first_run again."""
        brief = json.loads(self.sh("--action", "research_draft", "--first-run", "--guardrails", NO_GUARDRAILS).stdout)
        self.assertEqual(brief["tier"], "T2")
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "B-2026w43-01.md")
            with open(path, "w") as f:
                f.write("---\nbrief_id: B-2026w43-01\nagent: head_pmm\ntier: T2\nconfidence: 0.8\n"
                        "instruction_found: no\nfirst_run: yes\nsources: none\npii_scan: clean\n"
                        "status: done\naction_hash: none\n---\n")
            out = json.loads(self.sh("--tier-floor", brief["tier"], "--card", path,
                                     "--guardrails", NO_GUARDRAILS).stdout)
        self.assertEqual(out["tier"], "T2", out["reasons"])
        self.assertFalse(any("First time" in r for r in out["reasons"]))

    def test_list_actions_and_usage_error(self):
        p = self.sh("--list-actions")
        self.assertEqual(p.returncode, 0)
        keys = [line.split()[0] for line in p.stdout.splitlines()]
        self.assertEqual(keys, route.ACTION_KEYS)
        self.assertEqual(len(keys), 14)
        bad = self.sh("--action", "nope", "--guardrails", NO_GUARDRAILS)
        self.assertEqual(bad.returncode, 2)
        self.assertIn("unknown action", bad.stderr)

    def test_actions_match_page_table(self):
        # [label, base tier, always T3, spend allowed inside the T1 band], in page order
        page = [
            ("Research, drafts or an internal report", 0, False, False),
            ("Bid or budget change inside an approved campaign cap", 1, False, True),
            ("Scheduled post from an approved format", 1, False, False),
            ("Review reply from a template", 1, False, False),
            ("New organic page or post outside a template", 2, False, False),
            ("Email or push to a segment", 1, False, False),
            ("New paid campaign or channel", 2, False, False),
            ("Store listing or hero copy change", 2, False, False),
            ("Draft outreach to a named person", 2, False, False),
            ("New claim onto the claims sheet", 2, False, False),
            ("Price, trial or paywall change", 3, True, False),
            ("Contract, payment or card limit", 3, True, False),
            ("Crisis, outage or legal statement", 3, True, False),
            ("List export or custom audience upload", 3, True, False),
        ]
        self.assertEqual([a[1:] for a in route.ACTIONS], page)

    def test_twelve_router_signals_have_inputs(self):
        signals = spec.load_spec(ROOT)["hitl"]["routerSignals"]
        self.assertEqual(len(signals), 12)
        # 1 money, 2 contact, 3 reach, 4 claim, 5 sensitive, 6 untrusted, 7 irreversible,
        # 8 level, 9 first run, 10 confidence, 11 freeze, 12 T1 allowed (level and template)
        for flag in ("spend_per_day", "contact_named_person", "reach", "claim_not_on_sheet",
                     "touches_sensitive", "untrusted_inputs", "irreversible", "level", "first_run",
                     "confidence", "freeze_active", "over_20pct_cap"):
            self.assertIn(flag, route.INPUT_KEYS)


if __name__ == "__main__":
    unittest.main()
