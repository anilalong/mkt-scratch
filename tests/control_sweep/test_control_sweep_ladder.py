"""scripts/control/ladder.py: the 16.6 rules as table-driven cases, the L0 clock, and the
trust and ledger parsers."""

import datetime
import os
import sys
import unittest

from tests.control_sweep.support import ROOT, layout, trust_with

sys.path.insert(0, os.path.join(ROOT, "scripts"))

from control import ladder  # noqa: E402
from lib import spec  # noqa: E402

D = datetime.date

L1_OK = {"first_pass_streak": 10, "first_pass_streak_days": 14}
L2_OK = {"days_at_level": 28, "unedited_share": 0.9, "t2_merged": 10, "forecast_error": 0.2, "breaches": 0}


class TrustParseTest(unittest.TestCase):
    def test_layout_parses(self):
        t = ladder.parse_trust(layout("trust.yaml"))
        self.assertEqual(sorted(t), sorted(spec.agent_ids(ROOT)))
        self.assertEqual(t["cmo"], {"level": "L0", "first_wake": "", "lanes": {}, "paused": False})
        self.assertEqual(t["chief_of_staff"]["lanes"], {"stop_all": "L3"})
        self.assertEqual(t["agent_evaluator"]["lanes"],
                         {"block": "L3", "pause": "L3", "freeze": "L3", "lower": "L3", "demote": "L3"})

    def test_bad_files(self):
        for text in ("agents: x\n", "nothing: []\n", "agents:\n  - id: cmo\n    level: L0\n  - id: cmo\n    level: L1\n",
                     "agents:\n  - level: L0\n"):
            with self.subTest(text=text):
                with self.assertRaises(ladder.TrustError):
                    ladder.parse_trust(text)

    def test_control_holds_lane(self):
        t = ladder.parse_trust(layout("trust.yaml"))
        self.assertTrue(ladder.control_holds_lane(t, "compliance_policy_reviewer", "freeze"))
        self.assertTrue(ladder.control_holds_lane(t, "agent_evaluator", "demote"))
        self.assertFalse(ladder.control_holds_lane(t, "chief_of_staff", "freeze"))   # a doer
        self.assertFalse(ladder.control_holds_lane(t, "agent_evaluator", "publish"))  # no such lane
        t["agent_evaluator"]["lanes"]["demote"] = "L2"
        self.assertFalse(ladder.control_holds_lane(t, "agent_evaluator", "demote"))

    def test_level_steps(self):
        self.assertEqual([ladder.level_up(x) for x in ladder.LEVELS], ["L1", "L2", "L3", None])
        self.assertEqual([ladder.level_down(x) for x in ladder.LEVELS], [None, "L0", "L1", "L2"])
        self.assertIsNone(ladder.level_up("L9"))


class PromotionTableTest(unittest.TestCase):
    def setUp(self):
        self.trust = ladder.parse_trust(trust_with(
            levels={"content_writer": "L0", "seo_strategist": "L1", "head_pmm": "L2"},
            paused={"launch_specialist": "yes"}))

    CASES = [
        # (name, agent, to, metrics, score, frm, ok, note fragment)
        ("L1 met", "content_writer", "L1", L1_OK, 80, None, True, "L1 rule met"),
        ("L1 streak short", "content_writer", "L1", dict(L1_OK, first_pass_streak=9), 90, None, False, "streak 9"),
        ("L1 span short", "content_writer", "L1", dict(L1_OK, first_pass_streak_days=13.9), 90, None, False, "spans"),
        ("L1 score low", "content_writer", "L1", L1_OK, 79.9, None, False, "under 80"),
        ("no score", "content_writer", "L1", L1_OK, None, None, False, "no scorecard total"),
        ("two-level jump", "content_writer", "L2", dict(L1_OK, **L2_OK), 95, None, False, "more than one level"),
        ("to L3 from L0", "content_writer", "L3", L1_OK, 95, None, False, "more than one level"),
        ("L3 from L2", "head_pmm", "L3", L2_OK, 95, None, False, "no promotion rule for L3"),
        ("not a promotion", "seo_strategist", "L1", L1_OK, 95, None, False, "not a promotion"),
        ("demotion as promotion", "seo_strategist", "L0", L1_OK, 95, None, False, "not a promotion"),
        ("unknown agent", "growth_hacker", "L1", L1_OK, 95, None, False, "not an agent"),
        ("control", "claims_fact_checker", "L1", L1_OK, 95, None, False, "controls stay at L3"),
        ("paused", "launch_specialist", "L1", L1_OK, 95, None, False, "paused"),
        ("stale from", "seo_strategist", "L2", L2_OK, 95, "L0", False, "level changed"),
        ("bad level", "content_writer", "L7", L1_OK, 95, None, False, "not L0 to L3"),
        ("L2 met", "seo_strategist", "L2", L2_OK, 85, "L1", True, "L2 rule met"),
        ("L2 too soon", "seo_strategist", "L2", dict(L2_OK, days_at_level=27), 85, None, False, "days at L1"),
        ("L2 days unknown", "seo_strategist", "L2", dict(L2_OK, days_at_level=None), 85, None, False, "days at L1"),
        ("L2 edited", "seo_strategist", "L2", dict(L2_OK, unedited_share=0.84), 85, None, False, "85 percent"),
        ("L2 no T2 merges", "seo_strategist", "L2", dict(L2_OK, t2_merged=0), 85, None, False, "85 percent"),
        ("L2 forecast", "seo_strategist", "L2", dict(L2_OK, forecast_error=0.3), 85, None, False, "forecast"),
        ("L2 forecast unmeasured", "seo_strategist", "L2", dict(L2_OK, forecast_error=None), 85, None, False,
         "not measured"),
        ("L2 breach", "seo_strategist", "L2", dict(L2_OK, breaches=1), 85, None, False, "breaches"),
        ("L2 score", "seo_strategist", "L2", L2_OK, 79, None, False, "under 80"),
        ("numbers as text", "content_writer", "L1", {"first_pass_streak": "12", "first_pass_streak_days": "20.5"},
         "81", "L0", True, "L1 rule met"),
    ]

    def test_table(self):
        for name, agent, to, metrics, score, frm, ok, frag in self.CASES:
            with self.subTest(case=name):
                got, note = ladder.check_promotion(agent, to, self.trust, metrics, score, frm=frm)
                self.assertEqual(got, ok, note)
                self.assertIn(frag, note)

    def test_producers_reach_l2_without_a_forecast_dimension(self):
        # Regression (roadmap F11): the producer profile has no "Forecast accuracy" dimension, so
        # forecast error was never measured and L2 was unreachable for its 7 agents.
        trust = ladder.parse_trust(trust_with(levels={"customer_research_specialist": "L1", "seo_strategist": "L1"}))
        self.assertFalse(ladder.forecast_applies("customer_research_specialist"))
        self.assertTrue(ladder.forecast_applies("seo_strategist"))
        got, note = ladder.check_promotion("customer_research_specialist", "L2", trust,
                                           dict(L2_OK, forecast_error=None), 97)
        self.assertTrue(got, note)
        self.assertIn("forecast error not scored for the producer profile", note)
        # The other L2 rules still hold for producers.
        got, note = ladder.check_promotion("customer_research_specialist", "L2", trust,
                                           dict(L2_OK, forecast_error=None, breaches=1), 97)
        self.assertFalse(got)
        # A default-profile agent still needs a measured forecast error.
        got, note = ladder.check_promotion("seo_strategist", "L2", trust, dict(L2_OK, forecast_error=None), 97)
        self.assertFalse(got)
        self.assertIn("not measured", note)


class DemotionTableTest(unittest.TestCase):
    def setUp(self):
        self.trust = ladder.parse_trust(trust_with(levels={"content_writer": "L0", "seo_strategist": "L1",
                                                           "head_pmm": "L2"}))

    CASES = [
        ("breach one level", "seo_strategist", "L0", "breach", None, None, True),
        ("breach from L2", "head_pmm", "L1", "breach", None, None, True),
        ("two levels", "head_pmm", "L0", "breach", None, None, False),
        ("floor", "content_writer", None, "breach", None, None, False),
        ("floor named", "content_writer", "L0", "breach", None, None, False),
        ("score under 60", "seo_strategist", "L0", "score", 59.9, None, True),
        ("score 60", "seo_strategist", "L0", "score", 60, None, False),
        ("score missing", "seo_strategist", "L0", "score", None, None, False),
        ("control", "agent_evaluator", "L2", "breach", None, None, False),
        ("unknown", "growth_hacker", "L0", "breach", None, None, False),
        ("stale from", "seo_strategist", "L0", "breach", None, "L2", False),
        ("unknown cause", "seo_strategist", "L0", "mood", None, None, False),
        ("upwards", "seo_strategist", "L2", "breach", None, None, False),
    ]

    def test_table(self):
        for name, agent, to, cause, score, frm, ok in self.CASES:
            with self.subTest(case=name):
                got, note = ladder.check_demotion(agent, to, self.trust, cause, score=score, frm=frm)
                self.assertEqual(got, ok, note)


class ClockTest(unittest.TestCase):
    def test_active_days(self):
        cases = [
            ("2026-08-01", D(2026, 9, 26), [], 56),
            ("2026-08-01", D(2026, 9, 26), [(D(2026, 8, 10), D(2026, 8, 17))], 49),
            ("2026-08-01", D(2026, 9, 26), [(D(2026, 7, 1), D(2026, 8, 3))], 54),   # starts before first wake
            ("2026-08-01", D(2026, 9, 26), [(D(2026, 9, 20), None)], 50),           # still paused
            ("2026-08-01", D(2026, 9, 26), [(D(2026, 8, 10), D(2026, 8, 20)), (D(2026, 8, 15), D(2026, 8, 25))], 41),
            ("2026-10-01", D(2026, 9, 26), [], 0),
            ("", D(2026, 9, 26), [], None),
        ]
        for fw, today, pauses, want in cases:
            with self.subTest(fw=fw, pauses=pauses):
                self.assertEqual(ladder.l0_active_days(fw, today, pauses), want)

    def test_retirement(self):
        trust = ladder.parse_trust(trust_with(
            levels={"seo_strategist": "L1"},
            first_wake={"content_writer": "2026-08-01", "seo_strategist": "2026-08-01", "head_pmm": "2026-09-01",
                        "launch_specialist": "2026-08-01", "claims_fact_checker": "2026-08-01"},
            paused={"launch_specialist": "yes"}))
        today = D(2026, 9, 26)
        awake = {"content_writer", "seo_strategist", "head_pmm", "launch_specialist"}
        cases = [
            ("content_writer", [], True),
            ("content_writer", [(D(2026, 8, 10), D(2026, 8, 11))], False),   # 55 active days
            ("content_writer", [(D(2026, 9, 20), None)], False),             # paused now
            ("seo_strategist", [], False),                                    # not at L0
            ("head_pmm", [], False),                                          # 25 days
            ("launch_specialist", [], False),                                 # paused in trust.yaml
            ("claims_fact_checker", [], False),                               # a control
            ("cmo", [], False),                                               # no first_wake
        ]
        for agent, pauses, want in cases:
            with self.subTest(agent=agent, pauses=pauses):
                ok, note, _days = ladder.check_retirement(agent, trust, today, pauses, awake)
                self.assertEqual(ok, want, note)
        ok, note, _d = ladder.check_retirement("content_writer", trust, today, [], awake=set())
        self.assertFalse(ok)
        self.assertIn("not awake", note)
        due = ladder.retirements_due(trust, today, {}, awake)
        self.assertEqual(due, [("content_writer", 56)])

    def test_paused_now(self):
        self.assertTrue(ladder.paused_now([(D(2026, 9, 1), None)], D(2026, 9, 26)))
        self.assertFalse(ladder.paused_now([(D(2026, 9, 1), D(2026, 9, 26))], D(2026, 9, 26)))

    def test_parse_time(self):
        t = ladder.parse_time("2026-10-20T08:00:00Z")
        self.assertEqual(t.isoformat(), "2026-10-20T08:00:00+00:00")
        self.assertEqual(ladder.parse_time("2026-10-20T10:00:00+02:00"), t)
        self.assertEqual(ladder.parse_time("2026-10-20").hour, 0)
        self.assertIsNone(ladder.parse_time("yesterday"))

    def test_forecast_error(self):
        self.assertEqual(ladder.forecast_error({"Forecast accuracy": 75}), 0.25)
        self.assertIsNone(ladder.forecast_error({"Outcome vs target": 75}))


class LedgerParseTest(unittest.TestCase):
    def test_rows(self):
        text = layout("ledger/controls.md") + "\n".join([
            "| 2026-10-20T08:00:00Z | 12 | claims_fact_checker | block |  | unapproved-claim |",
            "| 2026-10-20T09:00:00Z | #12 | control-check | overturned |  | owner: claim is on the sheet |",
            "| 2026-10-21T08:00:00Z | 12 | control-check | merged | false |  |",
            "| 2026-10-21T08:00:00Z |  | agent_evaluator | demotion |  | seo_strategist L1->L0: fabricated source |",
            "| 2026-10-21T08:00:00Z |  | compliance_policy_reviewer | freeze |  | agent content_writer: injection hit |",
            "| 2026-10-21T08:00:00Z |  | compliance_policy_reviewer | freeze |  | lane email_send: hit |",
            "| bad | row |",
        ]) + "\n"
        rows = ladder.parse_ledger(text)
        self.assertEqual(len(rows), 6)
        self.assertEqual((rows[0]["pr"], rows[0]["event"], rows[0]["control"]), (12, "block", "claims_fact_checker"))
        self.assertEqual(rows[1]["pr"], 12)
        self.assertIs(rows[2]["edited"], False)
        self.assertIsNone(rows[0]["edited"])
        self.assertEqual((rows[3]["subject"], rows[3]["from"], rows[3]["to"]), ("seo_strategist", "L1", "L0"))
        self.assertEqual((rows[4]["subject"], rows[4]["scope"], rows[4]["target"]), ("content_writer", "agent", "content_writer"))
        self.assertEqual((rows[5]["subject"], rows[5]["scope"]), (None, "lane"))
        self.assertEqual(rows[0]["at"], ladder.parse_time("2026-10-20T08:00:00Z"))

    def test_reason_formats_round_trip(self):
        line = "| t |  | agent_evaluator | promotion |  | %s |" % ladder.level_change_reason("content_writer", "L0", "L1", "PR #9")
        text = layout("ledger/controls.md") + line + "\n"
        row = ladder.parse_ledger(text)[0]
        self.assertEqual((row["subject"], row["from"], row["to"]), ("content_writer", "L0", "L1"))
        self.assertEqual(ladder.freeze_reason("lane", "ads", "x"), "lane ads: x")

    def test_no_table(self):
        self.assertEqual(ladder.parse_ledger("# nothing\n"), [])


if __name__ == "__main__":
    unittest.main()
