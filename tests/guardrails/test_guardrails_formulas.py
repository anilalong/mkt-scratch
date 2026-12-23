"""guardrails_eval.py: each formula family on a small replayed ledger, with a fixed clock.

Families: absolute cap (g03 per day, g04 per month), ratio to cap over N days with a minimum
sample (g01), spend with no result (g02), drop day over day with spend flat or hour over hour
(g05), the newest complete week (g06), a share of one week with a minimum sample (g07),
percentage drop week over week with a minimum sample (g12 from the ledger, g13 from readings),
events in 7 days (g18) and their share with a minimum sample (g19), ratio to cap over N months
(g27)."""

import datetime
import shutil
import tempfile
import unittest

from tests.guardrails import support as s

from control import guardrails_eval as ge  # noqa: E402  (support puts scripts/ on sys.path)
from lib import runclock  # noqa: E402

DAY = datetime.timedelta(days=1)
CLOCK = "2026-10-12T10:15:00Z"    # a Monday inside the replay window


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mkt-guardrails-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.guardrails = s.guardrails_file(self.tmp)

    def evaluate(self, clock=CLOCK, zone=None, thresholds=None, **replay):
        path = s.replay_dir(self.tmp, thresholds=thresholds, **replay)
        return ge.evaluate(clock=s.t(clock), guardrails=self.guardrails, replay=path, root=s.ROOT,
                           zone=zone, lower=False)

    def row(self, res, rid):
        return [r for r in res["rows"] if r["id"] == rid][0]

    def result(self, res, rid, scope=None):
        row = self.row(res, rid)
        self.assertEqual(row["status"], "evaluated", row)
        found = [r for r in row["results"] if scope is None or r["scope"] == scope]
        self.assertEqual(len(found), 1, row["results"])
        return found[0]


class AbsoluteCapTest(Base):
    def test_daily_spend_over_the_threshold_trips_with_its_crossing_time(self):
        res = self.evaluate(readings=[s.reading("2026-10-12T08:00:00Z", spend=2.00),
                                      s.reading("2026-10-12T09:30:00Z", spend=2.00),
                                      s.reading("2026-10-12T10:00:00Z", spend=0.10)])
        r = self.result(res, "g03", s.LANE)
        self.assertEqual((r["value"], r["threshold"], r["over"]), (4.1, 3.95, True))
        self.assertEqual(r["crossed_at"], "2026-10-12T09:30:00Z")
        self.assertEqual(r["targets"], [[s.LANE, "camp-1"]])
        self.assertEqual([t["key"] for t in res["trips"]], ["g03/dryrun:noop"])

    def test_at_or_under_the_threshold_and_yesterday_do_not_count(self):
        res = self.evaluate(readings=[s.reading("2026-10-11T23:00:00Z", spend=9.00),
                                      s.reading("2026-10-12T00:00:00Z", spend=9.00),   # ends yesterday
                                      s.reading("2026-10-12T08:00:00Z", spend=3.95)])
        r = self.result(res, "g03", s.LANE)
        self.assertEqual((r["value"], r["over"]), (3.95, False))
        self.assertNotIn("crossed_at", r)
        self.assertEqual(res["trips"], [])

    def test_the_day_follows_the_zone(self):
        # 06:00 UTC on the 12th is 23:00 on the 11th in Los Angeles: yesterday there.
        readings = [s.reading("2026-10-12T06:00:00Z", spend=5.00), s.reading("2026-10-12T09:00:00Z", spend=0.10)]
        utc = self.result(self.evaluate(readings=readings), "g03", s.LANE)
        la = self.result(self.evaluate(readings=readings, zone=runclock.zone({"MKT_TZ": "America/Los_Angeles"})),
                         "g03", s.LANE)
        self.assertEqual((utc["value"], utc["over"]), (5.1, True))
        self.assertEqual((la["value"], la["over"]), (0.1, False))

    def test_every_lane_with_history_gets_a_result(self):
        res = self.evaluate(readings=[s.reading("2026-10-10T08:00:00Z", spend=1.0, lane="other-ads:spend"),
                                      s.reading("2026-10-12T08:00:00Z", spend=1.0)])
        scopes = sorted(r["scope"] for r in self.row(res, "g03")["results"])
        self.assertEqual(scopes, ["dryrun:noop", "other-ads:spend"])
        self.assertEqual(self.result(res, "g03", "other-ads:spend")["value"], 0.0)

    def test_monthly_cap_pages_at_90_percent_and_pauses_at_the_cap(self):
        res = self.evaluate(readings=[s.reading("2026-10-01T08:00:00Z", spend=90.00, activations=1)])
        page = self.result(res, "g04", "all")
        cap = self.result(res, "g04", "all-at-cap")
        self.assertEqual((page["value"], page["threshold"], page["over"], page["does"]), (90.0, 90.0, True, "page"))
        self.assertEqual((cap["threshold"], cap["over"], cap["does"]), (100.0, False, "lower"))
        res = self.evaluate(readings=[s.reading("2026-10-01T08:00:00Z", spend=60.00, activations=1),
                                      s.reading("2026-10-12T08:00:00Z", spend=40.00)])
        cap = self.result(res, "g04", "all-at-cap")
        self.assertEqual((cap["value"], cap["over"], cap["crossed_at"]), (100.0, True, "2026-10-12T08:00:00Z"))
        trips = dict((t["key"], t["does"]) for t in res["trips"])
        self.assertEqual(trips, {"g04/all": "page", "g04/all-at-cap": "lower", "g03/dryrun:noop": "lower"})

    def test_last_month_does_not_count(self):
        res = self.evaluate(readings=[s.reading("2026-09-30T23:00:00Z", spend=95.00)])
        self.assertEqual(self.result(res, "g04", "all")["over"], False)


class CapRatioDaysTest(Base):
    def days(self, spend, acts, n=10, end="2026-10-12T00:00:00Z"):
        out = []
        for i in range(n):
            day = s.t(end) - DAY * (n - i)
            out.append(s.reading(day + datetime.timedelta(hours=12), spend=spend, activations=acts))
        return out

    def test_over_the_cap_on_each_of_three_days_with_the_sample(self):
        res = self.evaluate(readings=self.days(400.0, 10) + [s.reading("2026-10-12T09:00:00Z", spend=400, activations=10)])
        r = self.result(res, "g01", "test")
        self.assertEqual((r["value"], r["threshold"], r["over"]), (40.0, 30.0, True))
        self.assertEqual(r["days"], [40.0, 40.0, 40.0])
        self.assertEqual(r["targets"], [[s.LANE, "camp-1"]])

    def test_one_day_over_is_not_three(self):
        res = self.evaluate(readings=self.days(100.0, 10) + [s.reading("2026-10-12T09:00:00Z", spend=5000, activations=1)])
        r = self.result(res, "g01", "test")
        self.assertGreater(r["value"], 30)
        self.assertEqual(r["over"], False)
        self.assertEqual(r["days"][1:], [10.0, 10.0])

    def test_under_the_minimum_sample_is_undecided(self):
        res = self.evaluate(readings=self.days(400.0, 5))
        r = self.result(res, "g01", "test")
        self.assertIsNone(r["over"])
        self.assertIn("sample 35 activations in 7 days, under 50", r["note"])


class SpendNoResultTest(Base):
    def test_spend_on_one_ad_with_no_activation(self):
        res = self.evaluate(readings=[s.reading("2026-10-10T08:00:00Z", spend=40.0, campaign="ad-7"),
                                      s.reading("2026-10-11T08:00:00Z", spend=30.0, campaign="ad-7"),
                                      s.reading("2026-10-11T08:00:00Z", spend=90.0, activations=1, campaign="ad-8")])
        r7 = self.result(res, "g02", "ad-7")
        r8 = self.result(res, "g02", "ad-8")
        self.assertEqual((r7["value"], r7["over"], r7["crossed_at"]), (70.0, True, "2026-10-11T08:00:00Z"))
        self.assertEqual(r7["targets"], [[s.LANE, "ad-7"]])
        self.assertEqual((r8["value"], r8["over"], r8["activations"]), (90.0, False, 1))


class DropDayOverDayTest(Base):
    def test_conversions_halved_with_spend_flat(self):
        res = self.evaluate(readings=[s.reading("2026-10-10T12:00:00Z", spend=10, conversions=20, events=100),
                                      s.reading("2026-10-11T12:00:00Z", spend=10.5, conversions=9, events=100)])
        r = self.result(res, "g05", "all")
        self.assertEqual((r["over"], r["conversions_change"]), (True, -55.0))

    def test_conversions_halved_with_spend_cut_is_not_a_tracking_break(self):
        res = self.evaluate(readings=[s.reading("2026-10-10T12:00:00Z", spend=10, conversions=20),
                                      s.reading("2026-10-11T12:00:00Z", spend=4, conversions=9)])
        self.assertEqual(self.result(res, "g05", "all")["over"], False)

    def test_events_down_a_fifth_in_one_hour(self):
        res = self.evaluate(readings=[s.reading("2026-10-12T09:00:00Z", events=100),
                                      s.reading("2026-10-12T10:00:00Z", events=70)])
        r = self.result(res, "g05", "all")
        self.assertEqual((r["over"], r["events_change"]), (True, -30.0))
        res = self.evaluate(readings=[s.reading("2026-10-12T09:00:00Z", events=100),
                                      s.reading("2026-10-12T10:00:00Z", events=90)])
        self.assertEqual(self.result(res, "g05", "all")["over"], False)

    def test_no_data_is_undecided(self):
        res = self.evaluate(readings=[s.reading("2026-10-01T10:00:00Z", spend=1)])
        self.assertIsNone(self.result(res, "g05", "all")["over"])


class WeeklyLedgerTest(Base):
    def test_reconciliation_variance_of_the_newest_complete_week(self):
        res = self.evaluate(recon=[s.recon_row("2026-w41", 80, 65, "23.1"), s.recon_row("2026-w42", 70, 69, "1.4")])
        r = self.result(res, "g06", "all")
        # On Monday 2026-10-12 10:15 week 42 has just begun: week 41 is the newest complete one.
        self.assertEqual((r["value"], r["over"], r["week"]), (23.1, True, "2026-10-05"))
        self.assertEqual(r["crossed_at"], "2026-10-12T00:00:00Z")
        res = self.evaluate(recon=[s.recon_row("2026-w40", 80, 70, "")])
        self.assertEqual(self.result(res, "g06", "all")["value"], 14.3)
        res = self.evaluate(recon=[])
        self.assertIsNone(self.result(res, "g06", "all")["over"])

    def test_untracked_share_with_a_minimum_sample(self):
        weeks = [s.week_row("2026-w40", "test", users=90), s.week_row("2026-w40", "untracked", users=30)]
        r = self.result(self.evaluate(weeks=weeks), "g07", "all")
        self.assertEqual((r["value"], r["threshold"], r["over"]), (25.0, 20.0, True))
        weeks = [s.week_row("2026-w40", "test", users=60), s.week_row("2026-w40", "untracked", users=30)]
        r = self.result(self.evaluate(weeks=weeks), "g07", "all")
        self.assertIsNone(r["over"])
        self.assertIn("under 100", r["note"])

    def test_percentage_drop_week_over_week_with_a_minimum_sample(self):
        weeks = [s.week_row("2026-w39", users=200, activated=100, paid=10),
                 s.week_row("2026-w40", users=200, activated=100, paid=7)]
        r = self.result(self.evaluate(weeks=weeks), "g12", "all")
        self.assertEqual((r["value"], r["threshold"], r["over"]), (-30.0, -25.0, True))
        self.assertEqual(r["arms"], {"trial-to-paid": -30.0})
        # Under 50 trials the trial arm does not count; 500+ visitors carries the free-to-paid arm.
        weeks = [s.week_row("2026-w39", users=600, activated=40, paid=10),
                 s.week_row("2026-w40", users=600, activated=40, paid=9)]
        r = self.result(self.evaluate(weeks=weeks), "g12", "all")
        self.assertEqual((r["over"], r["arms"]), (False, {"free-to-paid": -10.0}))
        weeks = [s.week_row("2026-w39", users=100, activated=40, paid=10),
                 s.week_row("2026-w40", users=100, activated=40, paid=1)]
        r = self.result(self.evaluate(weeks=weeks), "g12", "all")
        self.assertIsNone(r["over"])
        self.assertIn("under 50", r["note"])

    def test_two_weeks_must_be_consecutive(self):
        weeks = [s.week_row("2026-w37", activated=100, paid=10), s.week_row("2026-w40", activated=100, paid=1)]
        r = self.result(self.evaluate(weeks=weeks), "g12", "all")
        self.assertIsNone(r["over"])

    def test_cost_per_incremental_activation_over_the_cap_for_two_months(self):
        weeks = [s.week_row("2026-08-03", spend=1000, icpa="25"), s.week_row("2026-09-07", spend=1000, icpa="25")]
        th = {"g27": "20.00"}
        r = self.result(self.evaluate(weeks=weeks, thresholds=th), "g27", "all")
        self.assertEqual((r["value"], r["over"], r["months"]), (25.0, True, [25.0, 25.0]))
        weeks = [s.week_row("2026-08-03", spend=1000, icpa="15"), s.week_row("2026-09-07", spend=1000, icpa="25")]
        self.assertEqual(self.result(self.evaluate(weeks=weeks, thresholds=th), "g27", "all")["over"], False)
        weeks = [s.week_row("2026-09-07", spend=1000, icpa="25")]
        self.assertIsNone(self.result(self.evaluate(weeks=weeks, thresholds=th), "g27", "all")["over"])


class ClicksDropTest(Base):
    def clicks(self, old, new):
        # Week 40 (2026-09-28) is the baseline, week 41 (2026-10-05) the newest complete week.
        return [s.reading("2026-10-01T12:00:00Z", clicks=old, lane="-", channel="organic", campaign="-"),
                s.reading("2026-10-08T12:00:00Z", clicks=new, lane="-", channel="organic", campaign="-"),
                s.reading("2026-10-12T08:00:00Z", clicks=1, lane="-", channel="organic", campaign="-")]

    def test_organic_clicks_down_a_quarter_on_a_baseline_of_200(self):
        r = self.result(self.evaluate(clock="2026-10-14T10:00:00Z", readings=self.clicks(300, 200)), "g13", "all")
        self.assertEqual((r["value"], r["over"]), (-33.3, True))
        r = self.result(self.evaluate(clock="2026-10-14T10:00:00Z", readings=self.clicks(300, 280)), "g13", "all")
        self.assertEqual(r["over"], False)
        r = self.result(self.evaluate(clock="2026-10-14T10:00:00Z", readings=self.clicks(150, 10)), "g13", "all")
        self.assertIsNone(r["over"])
        self.assertIn("under 200", r["note"])


class ActionsLedgerTest(Base):
    def test_a_strike_in_the_last_7_days(self):
        res = self.evaluate(actions=[s.action_row("2026-10-10T09:00:00Z", "rejected (policy)"),
                                     s.action_row("2026-10-11T09:00:00Z", "noop")])
        r = self.result(res, "g18", s.LANE)
        self.assertEqual((r["value"], r["over"], r["crossed_at"]), (1, True, "2026-10-10T09:00:00Z"))
        res = self.evaluate(actions=[s.action_row("2026-10-04T09:00:00Z", "rejected")])
        self.assertEqual(self.result(res, "g18", s.LANE)["over"], False)

    def test_disapproval_share_with_a_minimum_of_10_ads(self):
        rows = [s.action_row("2026-10-1%dT09:00:00Z" % (i % 2), "noop") for i in range(8)]
        rows += [s.action_row("2026-10-11T10:00:00Z", "disapproved")] * 2
        r = self.result(self.evaluate(actions=rows), "g19", s.LANE)
        self.assertEqual((r["value"], r["threshold"], r["over"]), (20.0, 10.0, True))
        r = self.result(self.evaluate(actions=rows[1:]), "g19", s.LANE)
        self.assertIsNone(r["over"])
        self.assertIn("under 10", r["note"])

    def test_the_lane_core_vocabulary(self):
        # ship.py writes a started line and then shipped, failed: <code> or in-doubt: <code> for one
        # action (CONTRACTS.md 22.6); a refusal and the undo events are no vendor action; lower.py
        # lines (action id lower-<hex>) are budget_controller's pauses. One action counts once.
        rows = []
        for i in range(9):
            aid = "B-2026w41-%02d" % (i + 1)
            rows += [s.action_row("2026-10-11T09:%02d:00Z" % i, "started", aid=aid),
                     s.action_row("2026-10-11T09:%02d:30Z" % i, "shipped", aid=aid)]
        rows += [s.action_row("2026-10-11T10:00:00Z", "started", aid="B-2026w41-20"),
                 s.action_row("2026-10-11T10:00:30Z", "failed: rejected", aid="B-2026w41-20"),
                 s.action_row("2026-10-11T10:05:00Z", "refused: kill-row", aid="B-2026w41-21"),
                 s.action_row("2026-10-11T10:06:00Z", "undo-started: takedown", aid="B-2026w41-01"),
                 s.action_row("2026-10-11T10:06:30Z", "undone: takedown", aid="B-2026w41-01"),
                 s.action_row("2026-10-11T10:07:00Z", "recorded (dryrun:noop): would pause test",
                              aid="lower-0123456789ab")]
        res = self.evaluate(actions=rows)
        r = self.result(res, "g18", s.LANE)
        self.assertEqual((r["value"], r["over"], r["crossed_at"]), (1, True, "2026-10-11T10:00:30Z"))
        r = self.result(res, "g19", s.LANE)
        self.assertEqual((r["value"], r["over"]), (10.0, False))   # 1 of 10 actions, not above 10 percent
        self.assertEqual(ge.outcome_word("failed: disapproved by the platform"), "disapproved")
        self.assertEqual(ge.outcome_word("in-doubt: timeout"), "timeout")
        for o in ("started", "refused: pii", "undo-refused: not-owner", "undo-failed: owner"):
            self.assertIsNone(ge.outcome_word(o), o)


if __name__ == "__main__":
    unittest.main()
