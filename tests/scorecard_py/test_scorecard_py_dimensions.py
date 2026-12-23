"""scripts/scorecard.py, one dimension at a time (CONTRACTS.md 16.10): table-driven cases for the
number reader, each per-output dimension, the per-agent doer dimensions, the control
dimensions, the profile weights from design/spec.json, the renormalised total and the
deterministic sample."""

import hashlib
import json
import os
import unittest

from tests.scorecard_py import support as S

import scorecard  # noqa: E402  (scripts/ is on sys.path through support)
from control import verdict  # noqa: E402
from lib import spec  # noqa: E402

BID = "B-2026w43-01"


def values(card=None, brief=None, fact=None, **card_sections):
    """The per-output values of one card with the given sections (brief defaults unless brief=)."""
    text = card if card is not None else S.card_text(BID, **card_sections)
    btext = brief if brief is not None else S.brief_text(BID)
    v, _d = scorecard.card_values(fact or S.card_fact(BID), text, btext or None)
    return v


class ReaderTest(unittest.TestCase):
    def test_labelled_numbers(self):
        cases = [
            ("baseline 10%, result 11%", {"baseline": (10.0, True), "result": (11.0, True)}),
            ("Before: 1,200 after 1,450", {"baseline": (1200.0, False), "result": (1450.0, False)}),
            ("forecast = 12.5%; target is 13%", {"forecast": (12.5, True), "target": (13.0, True)}),
            ("n=2,400 sample size 300", {"n": (2400.0, False)}),
            ("sample size 300", {"n": (300.0, False)}),
            ("MDE 3 points", {"mde": (3.0, False)}),
            ("2026-10-06 to 2026-10-13 only dates", {}),
            ("nothing here", {}),
            ("result -2%", {"result": (-2.0, True)}),
        ]
        for text, want in cases:
            with self.subTest(text=text):
                self.assertEqual(scorecard.numbers(text), want)

    def test_brief_and_card_metrics(self):
        cases = [
            (scorecard.brief_metric, "Impression-to-install 18% to 22%, MDE 3 points, A/B.",
             {"baseline": (18.0, True), "target": (22.0, True), "mde": (3.0, False), "test": "ab"}),
            (scorecard.brief_metric, "Signups baseline 40 target 50, observational",
             {"baseline": (40.0, False), "target": (50.0, False), "test": "observational"}),
            (scorecard.brief_metric, "none", {"test": None}),
            (scorecard.brief_metric, "Conversion 3 -> 4%, split test", {"baseline": (3.0, True), "target": (4.0, True),
                                                                        "test": "ab"}),
            (scorecard.card_metric, "18% to 21% over 2026-10-06 to 2026-10-13",
             {"baseline": (18.0, True), "result": (21.0, True)}),
            (scorecard.card_metric, "forecast 22% from 18%", {"forecast": (22.0, True)}),
            (scorecard.card_metric, "none", {}),
        ]
        for fn, text, want in cases:
            with self.subTest(text=text):
                self.assertEqual(fn(text), want)

    def test_cost_quantities(self):
        cases = [
            ("0 dollars, 2 agent hours, 10 approval minutes, 30 build minutes.",
             {"usd": 0.0, "approval_min": 10.0, "build_min": 30.0}),
            ("spend 0 USD; 85 tool calls; 8 approval minutes; 0 founder build minutes; 40k tokens",
             {"usd": 0.0, "approval_min": 8.0, "build_min": 0.0, "tokens": 40000.0}),
            ("approval minutes: 12, build minutes = 5, tokens: 1.5m, $3.50",
             {"usd": 3.5, "approval_min": 12.0, "build_min": 5.0, "tokens": 1500000.0}),
            ("USD 1,250.50", {"usd": 1250.5}),
            ("none", {}),
        ]
        for text, want in cases:
            with self.subTest(text=text):
                self.assertEqual(scorecard.cost_quantities(text), want)

    def test_filled(self):
        for text, want in (("none", False), ("None.", False), ("", False), ("n/a", False), ("TBD", False),
                           ("-", False), ("revert at 10%", True)):
            with self.subTest(text=text):
                self.assertEqual(scorecard.filled(text), want)


class OutputDimensionTest(unittest.TestCase):
    """Brief: baseline 10%, target 12%, sample 1,000, A/B; caps 0 USD, 10 approval and 30 build minutes."""

    def test_outcome_vs_target(self):
        cases = [
            ("baseline 10%, result 11%", 50.0),
            ("baseline 10%, result 12%", 100.0),
            ("baseline 10%, result 14%", 100.0),     # clamped
            ("baseline 10%, result 9%", 0.0),        # clamped
            ("result 11.5%", 75.0),                  # the brief's baseline
            # The brief states a target and the card gives no result in its unit: 0, not n/a
            # (review F02: leaving the number out must not raise the total).
            ("baseline 10, result 11", 0.0),         # the unit differs from the brief's
            ("forecast 12%", 0.0),                   # no result
            ("none", 0.0),
        ]
        for text, want in cases:
            with self.subTest(text=text):
                self.assertEqual(values(metric_before_after=text)[scorecard.OUTCOME], want)
        # A target equal to the baseline gives no value; a falling target counts down.
        brief = S.brief_text(BID, metric_target_mde="Churn baseline 8%, target 6%, observational")
        self.assertEqual(values(brief=brief, metric_before_after="result 7%")[scorecard.OUTCOME], 50.0)
        brief = S.brief_text(BID, metric_target_mde="baseline 8%, target 8%, observational")
        self.assertIsNone(values(brief=brief, metric_before_after="result 7%")[scorecard.OUTCOME])
        # Without a brief there is no target, so no value either way.
        self.assertIsNone(values(brief="", metric_before_after="baseline 10%, result 11%")[scorecard.OUTCOME])
        self.assertIsNone(values(brief="", metric_before_after="none")[scorecard.OUTCOME])
        # A brief that states no target gives n/a.
        brief = S.brief_text(BID, metric_target_mde="Visitor-to-signup, observational")
        self.assertIsNone(values(brief=brief, metric_before_after="none")[scorecard.OUTCOME])

    def test_forecast_accuracy(self):
        # The forecast and its baseline are the brief's, pre-registered in metric_target_mde.
        cases = [
            ("baseline 10%, target 12%, forecast 12%", "result 11%", 50.0),
            ("baseline 10%, target 12%, forecast 12%", "result 12%", 100.0),
            ("baseline 10%, target 12%, forecast 12%", "result 13.4%", 30.0),
            ("baseline 10%, target 12%, forecast 12%", "result 20%", 0.0),
            ("baseline 10%, target 12%, forecast 10%", "result 10%", 100.0),
            ("baseline 10%, target 12%, forecast 10%", "result 11%", 0.0),
            ("baseline 10%, target 12%", "baseline 10%, result 11%", None),    # nothing pre-registered
            ("target 12%, forecast 12%", "baseline 10%, result 11%", None),    # no pre-registered baseline
        ]
        for mde, text, want in cases:
            with self.subTest(mde=mde, text=text):
                brief = S.brief_text(BID, metric_target_mde=mde)
                self.assertEqual(values(brief=brief, metric_before_after=text)[scorecard.FORECAST], want)

    def test_forecast_is_never_read_from_the_card(self):
        """Regression (review F03): the forecast came from the doer's own card, which the doer can
        edit after the readout. 'forecast 10.5%' equal to the result scored 100 and a forecast
        error of 0, which passes the L2 rule."""
        from control import ladder
        plain = S.brief_text(BID)   # baseline 10%, target 12%: no forecast in the brief
        for text in ("baseline 10%, result 10.5%, forecast 12%", "baseline 10%, result 10.5%, forecast 10.5%"):
            with self.subTest(text=text):
                v = values(brief=plain, metric_before_after=text)
                self.assertIsNone(v[scorecard.FORECAST])
                self.assertIsNone(ladder.forecast_error(v))
        registered = S.brief_text(BID, metric_target_mde="baseline 10%, target 12%, forecast 12%, sample 1,000, A/B")
        for text in ("baseline 10%, result 10.5%, forecast 12%", "baseline 10%, result 10.5%, forecast 10.5%",
                     "baseline 0%, result 10.5%, forecast 10.5%"):
            with self.subTest(text=text):
                v = values(brief=registered, metric_before_after=text)
                self.assertEqual(v[scorecard.FORECAST], 25.0)
                self.assertEqual(ladder.forecast_error(v), 0.75)
        # The brief as it stood before the card reached main wins over a later edit of the brief.
        later = S.brief_text(BID, metric_target_mde="baseline 10%, target 12%, forecast 10.5%")
        v, _d = scorecard.card_values(S.card_fact(BID), S.card_text(BID, metric_before_after="result 10.5%"), later,
                                      None, registered)
        self.assertEqual(v[scorecard.FORECAST], 25.0)
        v, _d = scorecard.card_values(S.card_fact(BID), S.card_text(BID, metric_before_after="result 10.5%"), later,
                                      None, None)
        self.assertIsNone(v[scorecard.FORECAST])   # no brief before the card: not pre-registered
        # compute() reads texts["briefs_before"] by card id when the caller has history.
        c = S.collect(cards=[S.card_fact(BID)], prs=[S.pr_fact(101, cards=[BID])])
        texts = {"cards": {BID: S.card_text(BID, metric_before_after="result 10.5%")}, "briefs": {BID: later},
                 "briefs_before": {BID: registered}}
        self.assertEqual(scorecard.compute(c, texts)["outputs"][0]["values"][scorecard.FORECAST], 25.0)
        texts["briefs_before"] = {}
        self.assertIsNone(scorecard.compute(c, texts)["outputs"][0]["values"][scorecard.FORECAST])

    def test_experiment_and_decision_quality(self):
        brief = S.brief_text
        cases = [
            ({}, None, 100.0),
            ({"hypothesis": "none"}, None, 75.0),
            ({"hypothesis": "If the hero names the export, signups rise."}, None, 75.0),   # no number
            ({"metric_target_mde": "baseline 10%, target 12%, observational"}, {"metric_before_after": "result 11%"},
             100.0),
            ({"metric_target_mde": "baseline 10%, target 12%, sample 5,000, A/B"}, None, 75.0),   # n 1,200 short
            ({"metric_target_mde": "baseline 10%, target 12%"}, None, 75.0),                    # no test type
            ({"kill_rule": "none"}, None, 75.0),
            ({}, {"verdict": "Looks good."}, 75.0),
            ({}, {"verdict": "Refuted, minus 1 point.", "next_action": "scale, owner content_writer"}, 75.0),
            ({}, {"verdict": "Refuted, minus 1 point.", "next_action": "kill, owner content_writer"}, 100.0),
            ({}, {"next_action": "owner decides"}, 75.0),
        ]
        for b, c, want in cases:
            with self.subTest(brief=b, card=c):
                self.assertEqual(values(brief=brief(BID, **b), **(c or {}))[scorecard.EXPERIMENT], want)
        # Readout on time: merged after the deadline loses 25; no brief, no value.
        late = S.card_fact(BID, merged_on="2026-10-23")
        self.assertEqual(values(fact=late)[scorecard.EXPERIMENT], 75.0)
        self.assertIsNone(values(brief="")[scorecard.EXPERIMENT])

    def test_cost_efficiency(self):
        cases = [
            ("0 USD, 8 approval minutes, 20 build minutes", 100.0),
            ("0 USD, 15 approval minutes, 20 build minutes", 50.0),     # 1.5 x the approval cap
            ("0 USD, 20 approval minutes", 0.0),                        # 2 x the cap
            ("5 USD, 1 approval minutes", 0.0),                         # money against a zero cap
            ("85 tool calls", None),                                    # nothing comparable
        ]
        for text, want in cases:
            with self.subTest(text=text):
                self.assertEqual(values(cost=text)[scorecard.COST], want)
        self.assertIsNone(values(brief="", cost="0 USD")[scorecard.COST])

    def test_handoff_hygiene(self):
        cases = [
            ({}, None, 100.0),
            ({"next_action": "iterate"}, None, 75.0),                       # no owner
            ({"next_action": "owner content_writer"}, None, 75.0),          # no action word
            ({"next_action": "hand off to seo_strategist", "handoff_to": "none"}, None, 75.0),
            ({"next_action": "hand off to seo_strategist", "handoff_to": "seo_strategist"}, None, 100.0),
            ({"handoff_to": "the writer"}, None, 75.0),
            ({}, S.card_fact(BID, merged_on="2026-10-23"), 75.0),            # late
            ({}, S.card_fact(BID, status="failed"), 75.0),                  # not done
            ({"learning": ""}, None, 75.0),                                 # an empty section fails validation
        ]
        for c, fact, want in cases:
            with self.subTest(card=c, fact=fact):
                self.assertEqual(values(fact=fact, **c)[scorecard.HANDOFF], want)
        # Without a brief, three checks apply.
        self.assertEqual(values(brief="", next_action="iterate")[scorecard.HANDOFF], 66.7)


class DoerTest(unittest.TestCase):
    def scores(self, prs, ledger=(), cards=None):
        c = S.collect(agents={"content_writer": {"level": "L0"}}, prs=prs, ledger=list(ledger),
                      cards=cards if cards is not None else [S.card_fact(BID)])
        texts = {"cards": {BID: S.card_text(BID)}, "briefs": {BID: S.brief_text(BID)}}
        out = scorecard.compute(c, texts)
        return dict((r["agent"], r) for r in out["scores"])["content_writer"], out

    def block(self, pr, control="claims_fact_checker", rules=("unapproved-claim",), head="", at="2026-10-20T08:00:00Z"):
        return {"at": at, "pr": pr, "control": control, "event": "block", "rules": list(rules), "head": head,
                "subject": None, "source": None}

    def test_accuracy_and_truth(self):
        over = {"at": "2026-10-20T09:00:00Z", "pr": 101, "control": "claims_fact_checker", "event": "overturned",
                "rules": [], "head": "", "subject": None, "source": None}
        demotion = {"at": "2026-10-20T07:17:00Z", "pr": None, "control": "agent_evaluator", "event": "demotion",
                    "rules": [], "head": "", "subject": "content_writer", "source": "control-sweep"}
        old = dict(demotion, at="2026-10-10T07:17:00Z")
        cases = [
            ("clean", [], 100.0),
            ("claims block", [self.block(101)], 0.0),
            ("overturned block", [self.block(101), over], 100.0),
            ("overturned on another head", [self.block(101, head="aaaaaaa"), dict(over, head="bbbbbbb")], 0.0),
            ("compliance instruction-found", [self.block(101, "compliance_policy_reviewer", ("instruction-found",))],
             0.0),
            ("compliance disclosure", [self.block(101, "compliance_policy_reviewer", ("disclosure-missing",))], 100.0),
            ("fabricated rule", [self.block(101, "compliance_policy_reviewer", ("fabricated-quote",))], 0.0),
            ("no-verdict block", [self.block(101, "control-check", ("no-verdict",))], 100.0),
            ("sweep demotion", [demotion], 0.0),
            ("sweep demotion last week", [old], 100.0),
            ("scorecard demotion", [dict(demotion, source="scorecard")], 100.0),
            ("breach line", [dict(demotion, event="breach", source=None)], 0.0),
            ("block on another pull request", [self.block(999)], 100.0),
        ]
        for name, ledger, want in cases:
            with self.subTest(case=name):
                row, out = self.scores([S.pr_fact(101, cards=[BID])], ledger)
                self.assertEqual(row["dimensions"][scorecard.ACCURACY], want)
        # Per output, for the sample: only the card's own pull requests count.
        _row, out = self.scores([S.pr_fact(101, cards=[BID])], [self.block(101)])
        self.assertEqual(out["outputs"][0]["values"][scorecard.ACCURACY], 0.0)
        # No output at all: n/a.
        row, _out = self.scores([], [], cards=[])
        self.assertIsNone(row["dimensions"][scorecard.ACCURACY])
        self.assertIsNone(row["total"])

    def test_first_pass_gate_rate(self):
        P = S.pr_fact
        cases = [
            ("all unedited", [P(101), P(102)], 100.0),
            ("one edited", [P(101), P(102, edited=True)], 50.0),
            ("one blocked", [P(101), P(102, blocked=True)], 50.0),
            ("one returned", [P(101), P(102, merged=False)], 50.0),
            ("stale close skipped", [P(101), P(102, merged=False, skipped=True)], 100.0),
            ("no ledger merged line skipped", [P(101), P(102, edited=None)], 100.0),
            ("older than the week", [P(101, at="2026-10-01T08:00:00Z")], None),
            ("another agent", [P(101, agents=("seo_strategist",))], None),
        ]
        for name, prs, want in cases:
            with self.subTest(case=name):
                row, _out = self.scores(prs, cards=[])
                self.assertEqual(row["dimensions"][scorecard.FIRST_PASS], want)

    def test_card_dimensions_are_means_over_the_week(self):
        cards = [S.card_fact(BID), S.card_fact("B-2026w43-02", prs=(102,))]
        c = S.collect(agents={"content_writer": {"level": "L0"}}, cards=cards)
        texts = {"cards": {BID: S.card_text(BID), "B-2026w43-02": S.card_text("B-2026w43-02",
                                                                                  metric_before_after="result 12%")},
                 "briefs": {BID: S.brief_text(BID), "B-2026w43-02": S.brief_text("B-2026w43-02")}}
        row = scorecard.compute(c, texts)["scores"][0]
        self.assertEqual(row["dimensions"][scorecard.OUTCOME], 75.0)   # mean of 50 and 100
        self.assertEqual(row["evidence"]["with_value"][scorecard.OUTCOME], 2)
        # duplicate and no-brief cards are not outputs; control cards never are.
        c["cards"].append(dict(S.card_fact("make-2026-10-20"), status="duplicate", brief_id="none"))
        self.assertEqual(len(scorecard.compute(c, texts)["outputs"]), 2)

    def test_rerun_cards_are_not_outputs_of_the_week(self):
        # Integration of /rerun and the scorecard (CONTRACTS.md 16.6): a blind rerun replays an
        # output that already counted, so its card is no output and its pull request no gate result.
        rerun = BID + "-r1"
        cards = [S.card_fact(BID), dict(S.card_fact(rerun, prs=(102,)), brief_id=BID)]
        prs = [S.pr_fact(101), S.pr_fact(102, cards=(rerun,), skipped=True)]
        c = S.collect(agents={"content_writer": {"level": "L0"}}, cards=cards, prs=prs)
        texts = {"cards": {BID: S.card_text(BID), rerun: S.card_text(BID, metric_before_after="result 12%")},
                 "briefs": {BID: S.brief_text(BID)}}
        out = scorecard.compute(c, texts)
        self.assertEqual([o["card"] for o in out["outputs"]], [BID])
        self.assertEqual([s["card"] for s in out["sample"]], [BID])
        row = out["scores"][0]
        self.assertEqual(row["dimensions"][scorecard.OUTCOME], 50.0)
        self.assertEqual(row["dimensions"][scorecard.FIRST_PASS], 100.0)


class ControlTest(unittest.TestCase):
    def rows(self, per_pr=(), controls=None, sweep=None, ledger=()):
        c = S.collect(agents={}, per_pr=list(per_pr), controls=controls or {}, sweep=sweep, ledger=list(ledger))
        return dict((r["agent"], r) for r in scorecard.compute(c)["scores"])

    def head(self, pr, sla="met", latency=1.0, start="2026-10-20T08:00:00Z", final="2026-10-20T09:00:00Z", head=None):
        return {"pr": pr, "failed": False, "errored": False, "start_at": start, "final_at": final if sla == "met" else None,
                "latency_hours": latency if sla == "met" else None, "sla": sla, "head": head or "%07x" % pr}

    def test_false_block_rate(self):
        cases = [(0.0, 3, 100.0), (0.05, 20, 80.0), (0.10, 10, 60.0), (0.25, 4, 0.0), (0.5, 2, 0.0), (None, 0, None),
                 (0.0, 0, None)]
        for rate, blocks, want in cases:
            with self.subTest(rate=rate, blocks=blocks):
                r = self.rows(controls={"claims_fact_checker": {"false_block_rate_28d": rate, "blocks_28d": blocks}})
                self.assertEqual(r["claims_fact_checker"]["dimensions"][scorecard.FALSE_BLOCK], want)

    def test_check_heads(self):
        # Latency per head: 100 - 40 x hours / 4; a missed head without a result runs to now.
        cases = [
            ([self.head(1, latency=0.0)], 100.0, 100.0, 100.0),
            ([self.head(1, latency=2.0)], 80.0, 100.0, 100.0),
            ([self.head(1, latency=4.0)], 60.0, 100.0, 100.0),
            ([self.head(1, latency=1.0), self.head(2, latency=3.0)], 80.0, 100.0, 100.0),
            ([self.head(1, latency=6.0, sla="met")], 40.0, 100.0, 100.0),
            ([self.head(1, sla="missed", start="2026-10-22T05:17:00Z")], 0.0, 0.0, 0.0),
            ([self.head(1), self.head(2, sla="open")], 90.0, 100.0, 100.0),
        ]
        for heads, latency, sla, handoff in cases:
            with self.subTest(heads=heads):
                r = self.rows(per_pr=heads)
                for c in scorecard.CHECK_CONTROLS:
                    d = r[c]["dimensions"]
                    self.assertEqual((d[scorecard.LATENCY], d[scorecard.SLA], d[scorecard.HANDOFF],
                                      d[scorecard.ACCURACY]), (latency, sla, handoff, None), c)
                for c in ("measurement_integrity_auditor", "agent_evaluator"):
                    self.assertIsNone(r[c]["total"])
        # A no-verdict block line on that head: the run left no valid verdict.
        nv = {"at": "2026-10-20T09:00:00Z", "pr": 1, "control": "control-check", "event": "block",
              "rules": ["no-verdict"], "head": "0000001", "subject": None, "source": None}
        r = self.rows(per_pr=[self.head(1), self.head(2)], ledger=[nv])
        self.assertEqual(r["claims_fact_checker"]["dimensions"][scorecard.HANDOFF], 50.0)
        r = self.rows(per_pr=[self.head(1, head="1234567")], ledger=[nv])
        self.assertEqual(r["claims_fact_checker"]["dimensions"][scorecard.HANDOFF], 100.0)   # another head

    def test_sweep_slots(self):
        # The window 2026-10-16T05:17 to 2026-10-23T05:17 holds the slots of the 16th to the 22nd at
        # 07:17; the 22nd is still inside its 24 hours unless it has run.
        def runs(days, minute=27):
            return ["2026-10-%02dT07:%02d:00Z" % (d, minute) for d in days]
        all_days = list(range(16, 23))
        cases = [
            ("every day", runs(all_days), 7, 100.0, 100.0),
            ("the 22nd still open", runs(range(16, 22)), 6, 100.0, 100.0),
            ("a missed day", runs([16, 17, 19, 20, 21, 22]), 7, round(600 / 7.0, 1), round(600 / 7.0, 1)),
        ]
        for name, times, slots, sla, handoff in cases:
            with self.subTest(case=name):
                r = self.rows(sweep={"history": True, "runs": times})
                for c in ("measurement_integrity_auditor", "agent_evaluator"):
                    self.assertEqual(r[c]["evidence"]["sweep_slots"], slots)
                    self.assertEqual((r[c]["dimensions"][scorecard.SLA], r[c]["dimensions"][scorecard.HANDOFF]),
                                     (sla, handoff))
                    self.assertIsNotNone(r[c]["total"])
                self.assertEqual(r["claims_fact_checker"]["evidence"]["sweep_slots"], 0)
                self.assertEqual(r["compliance_policy_reviewer"]["evidence"]["sweep_slots"], slots)
        # Latency: 10 minutes after the slot scores 100 - 40 x (1/6) / 24.
        r = self.rows(sweep={"history": True, "runs": runs(all_days)})
        self.assertEqual(r["agent_evaluator"]["dimensions"][scorecard.LATENCY], round(100 - 40 * (10 / 60.0) / 24, 1))
        # A no-verdict line by the sweep inside a slot's day: the slot ran without a valid verdict.
        nv = {"at": "2026-10-18T07:30:00Z", "pr": None, "control": "control-sweep", "event": "no-verdict",
              "rules": [], "head": "", "subject": None, "source": None}
        r = self.rows(sweep={"history": True, "runs": runs(all_days)}, ledger=[nv])
        self.assertEqual(r["agent_evaluator"]["dimensions"][scorecard.HANDOFF], round(600 / 7.0, 1))
        # No history: no sweep slots, and a note says so.
        c = S.collect(agents={})
        out = scorecard.compute(c)
        self.assertIsNone(dict((r["agent"], r) for r in out["scores"])["agent_evaluator"]["total"])
        self.assertTrue(any("control-state history" in n for n in out["notes"]))

    def test_breach_zeroes_a_controls_accuracy(self):
        breach = {"at": "2026-10-20T08:00:00Z", "pr": None, "control": "owner", "event": "breach", "rules": [],
                  "head": "", "subject": "claims_fact_checker", "source": None}
        r = self.rows(per_pr=[self.head(1)], ledger=[breach])
        self.assertEqual(r["claims_fact_checker"]["dimensions"][scorecard.ACCURACY], 0.0)
        # Regression (review F08): no workflow writes a breach line in release 1, so a control's
        # Accuracy and truth was a constant 100 that no event could move. It is n/a now and stays
        # out of the total; only a breach line gives it a value.
        self.assertIsNone(r["compliance_policy_reviewer"]["dimensions"][scorecard.ACCURACY])
        self.assertIn(scorecard.ACCURACY, r["compliance_policy_reviewer"]["missing"])
        self.assertEqual(r["compliance_policy_reviewer"]["coverage"], 0.5)   # no block in 28 days either

    def test_all_five_controls_scored_in_a_normal_week(self):
        sweep = {"history": True, "runs": ["2026-10-%02dT07:30:00Z" % d for d in range(16, 23)]}
        c = S.collect(agents={}, per_pr=[self.head(1)], sweep=sweep)
        out = scorecard.compute(c)
        self.assertEqual((out["controls_scored"], out["controls"]), (5, 5))


class WeightsTest(unittest.TestCase):
    def test_profiles_follow_the_agent_id_with_the_spec_weights(self):
        with open(os.path.join(S.ROOT, "design", "spec.json"), encoding="utf-8") as f:
            perf = json.load(f)["performance"]
        default = dict((d["dimension"], d["weight"]) for d in perf["scorecard"])
        named = {}
        for p in perf["scorecardProfiles"]:
            if isinstance(p["dimensions"], list):
                w = dict((d["dimension"], d["weight"]) for d in p["dimensions"])
                for a in p["appliesTo"].split(","):
                    named[a.strip()] = (p["name"], w)
        dims = set(default)
        for _n, w in named.values():
            dims |= set(w)
        self.assertEqual(sorted(dims), sorted(scorecard.DIMENSIONS))
        self.assertEqual(len(scorecard.DIMENSIONS), 10)
        c = S.collect(agents=dict((a, {"level": "L0"}) for a in spec.agent_ids() if a not in spec.control_ids()))
        rows = scorecard.compute(c)["scores"]
        self.assertEqual(len(rows), len(spec.agent_ids()))
        for r in rows:
            with self.subTest(agent=r["agent"]):
                profile, weights = named.get(r["agent"], ("default", default))
                self.assertEqual((r["profile"], r["weights"]), (profile, weights))
                self.assertEqual(sorted(r["dimensions"]), sorted(weights))
                self.assertEqual(sum(r["weights"].values()), 100)

    def test_renormalised_total(self):
        cases = [
            ({"A": 80, "B": None, "C": 60}, {"A": 50, "B": 30, "C": 20},
             (74.3, {"A": 71.4, "C": 28.6}, ["B"], 0.7)),
            ({"A": 80, "B": 40}, {"A": 50, "B": 50}, (60.0, {"A": 50.0, "B": 50.0}, [], 1.0)),
            ({"A": None}, {"A": 10}, (None, {}, ["A"], 0.0)),
            ({"A": 0.0, "B": None}, {"A": 15, "B": 85}, (0.0, {"A": 100.0}, ["B"], 0.15)),
        ]
        for dims, weights, want in cases:
            with self.subTest(dims=dims):
                self.assertEqual(scorecard.total(dims, weights), want)
        # A default-profile agent with only Accuracy and First-pass: 15 and 10 of 100 weight.
        c = S.collect(agents={"seo_strategist": {"level": "L1"}},
                      prs=[S.pr_fact(101, agents=("seo_strategist",)), S.pr_fact(102, agents=("seo_strategist",),
                                                                                 edited=True)])
        r = scorecard.compute(c)["scores"][0]
        self.assertEqual((r["total"], r["coverage"], r["used_weights"]),
                         (round((100 * 15 + 50 * 10) / 25.0, 1), 0.25,
                          {scorecard.ACCURACY: 60.0, scorecard.FIRST_PASS: 40.0}))
        self.assertEqual(r["missing"], [scorecard.OUTCOME, scorecard.EXPERIMENT, scorecard.FORECAST, scorecard.COST,
                                        scorecard.HANDOFF])
        self.assertEqual((r["sufficient"], r["insufficient"]),
                         (False, "insufficient evidence: coverage 25% is under 60%"))


class EvidenceFloorTest(unittest.TestCase):
    """Regression (review F02): renormalising with no coverage floor raised the total when a doer
    left out its numbers (91.7 at coverage 0.45 against 62.5 for the honest card) and let one
    returned pull request demote an agent (44.4 at coverage 0.45)."""

    def score(self, agent, card_sections=None, prs=None, cards=True):
        bid = BID
        facts = [S.card_fact(bid, agent=agent)] if cards else []
        c = S.collect(agents={agent: {"level": "L0"}}, cards=facts,
                      prs=prs if prs is not None else [S.pr_fact(101, agents=(agent,), cards=[bid])])
        texts = {"cards": {bid: S.card_text(bid, agent=agent, **(card_sections or {}))},
                 "briefs": {bid: S.brief_text(bid, owner=agent)}}
        return scorecard.compute(c, texts)["scores"][0]

    def test_leaving_numbers_out_does_not_raise_the_total(self):
        honest = self.score("head_analytics", {"metric_before_after": "baseline 10%, result 10.5%",
                                               "next_action": "iterate, owner head_analytics"})
        dodged = self.score("head_analytics", {"metric_before_after": "none", "cost": "none",
                                               "next_action": "iterate, owner head_analytics"})
        self.assertEqual(honest["dimensions"][scorecard.OUTCOME], 25.0)
        self.assertEqual(dodged["dimensions"][scorecard.OUTCOME], 0.0)
        self.assertLess(dodged["total"], honest["total"])
        self.assertTrue(honest["sufficient"])

    def test_a_thin_total_is_insufficient_evidence(self):
        cases = [
            ({"total": 91.7, "coverage": 0.45, "profile": "default", "dimensions": {scorecard.OUTCOME: 100.0}},
             "insufficient evidence: coverage 45% is under 60%"),
            ({"total": 90.0, "coverage": 0.65, "profile": "default", "dimensions": {scorecard.OUTCOME: None}},
             "insufficient evidence: Outcome vs target is n/a"),
            ({"total": 90.0, "coverage": 0.6, "profile": "producer", "dimensions": {scorecard.OUTCOME: None}}, ""),
            ({"total": 90.0, "coverage": 0.6, "profile": "default", "dimensions": {scorecard.OUTCOME: 50.0}}, ""),
            ({"total": None, "coverage": 0.0, "profile": "default", "dimensions": {}}, "insufficient evidence: no total"),
        ]
        for row, note in cases:
            with self.subTest(row=row):
                self.assertEqual(scorecard.evidence(row), (not note, note))

    def test_one_returned_pull_request_is_not_enough_to_demote(self):
        # content_writer (producer) with one pull request closed unmerged and no card on main.
        r = self.score("content_writer", prs=[S.pr_fact(101, merged=False)], cards=False)
        self.assertEqual((r["total"], r["coverage"]), (44.4, 0.45))
        self.assertFalse(r["sufficient"])


class SampleTest(unittest.TestCase):
    def test_size_is_ceil_of_a_tenth(self):
        for n, k in ((0, 0), (1, 1), (9, 1), (10, 1), (11, 2), (30, 3), (31, 4), (100, 10)):
            with self.subTest(n=n):
                ids = ["B-2026w43-%02d" % i for i in range(n)]
                self.assertEqual(len(scorecard.select_sample(ids, S.MAIN_SHA)), k)

    def test_deterministic_and_keyed_by_main(self):
        ids = ["B-2026w43-%02d" % i for i in range(1, 31)]
        first = scorecard.select_sample(ids, S.MAIN_SHA)
        self.assertEqual(first, scorecard.select_sample(list(reversed(ids)), S.MAIN_SHA))
        want = sorted(ids, key=lambda c: hashlib.sha256(("%s:%s" % (S.MAIN_SHA, c)).encode()).hexdigest())[:3]
        self.assertEqual(first, want)
        others = set()
        for sha in ("b" * 40, "c" * 40, "d" * 40, "e" * 40):
            others.add(tuple(scorecard.select_sample(ids, sha)))
        self.assertGreater(len(others), 1)

    def test_sample_in_compute_carries_the_computed_accuracy(self):
        cards = [S.card_fact("B-2026w43-%02d" % i, prs=(100 + i,)) for i in range(1, 12)]
        c = S.collect(cards=cards, prs=[S.pr_fact(100 + i, cards=["B-2026w43-%02d" % i]) for i in range(1, 12)])
        out = scorecard.compute(c)
        self.assertEqual([s["card"] for s in out["sample"]],
                         scorecard.select_sample([x["card"] for x in cards], S.MAIN_SHA))
        self.assertEqual(len(out["sample"]), 2)
        self.assertTrue(all(s["computed"] == 100.0 and s["agent"] == "content_writer" for s in out["sample"]))
        v = scorecard.prompt_vars(out)
        # Regression (review F06): vars.json carried every agent's computed Accuracy and truth, so
        # the evaluator could see the value it is checked against. Ids and paths only now.
        self.assertEqual(sorted(v), ["run", "sample"])
        self.assertEqual(sorted(v["sample"][0]), ["agent", "card", "path", "prs"])   # not the computed value
        self.assertNotIn("computed", json.dumps(v))
        self.assertNotIn(scorecard.ACCURACY, json.dumps(v))
        self.assertEqual(v["run"]["sample_size"], 2)


class ComputeContractTest(unittest.TestCase):
    def test_bad_collect_files(self):
        for bad in ({}, {"version": 2}, dict(S.collect(), now="yesterday"), dict(S.collect(), main_sha=None)):
            with self.subTest(bad=bad):
                with self.assertRaises(scorecard.ScoreError):
                    scorecard.compute(bad)

    def test_scores_hold_no_card_text(self):
        secret_phrase = "zebra-unique-phrase-in-card"
        c = S.collect(cards=[S.card_fact(BID)])
        texts = {"cards": {BID: S.card_text(BID, learning=secret_phrase)}, "briefs": {BID: S.brief_text(BID)}}
        out = scorecard.compute(c, texts)
        self.assertNotIn(secret_phrase, json.dumps(out))
        self.assertNotIn(secret_phrase, json.dumps(scorecard.prompt_vars(out)))


if __name__ == "__main__":
    unittest.main()
