"""scripts/usage_report.sh and .py: the week-4 decision inputs from ledger/usage.md."""

import datetime
import os
import shutil
import sys
import tempfile
import unittest

from tests.phase2 import support

import usage_report as ur  # noqa: E402  (scripts/ is on sys.path through support)

MONDAY = datetime.date(2026, 10, 19)
SH = os.path.join(support.ROOT, "scripts", "usage_report.sh")
PY = os.path.join(support.ROOT, "scripts", "usage_report.py")


def report(text, plan="max5x", window_percent=1.0, **kw):
    runs, skipped = ur.read_runs(text, window_percent)
    spend, _found, skipped_spend = ur.read_spend(text)
    a = ur.analyse(runs, spend, plan=plan, **kw)
    return a, ur.render(a, skipped, skipped_spend, "ledger/usage.md", window_percent)


class TempLedger(object):
    def __init__(self, text):
        self.dir = tempfile.mkdtemp(prefix="mkt-usage-")
        self.path = os.path.join(self.dir, "usage.md")
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(text)

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class Parsing(unittest.TestCase):
    def test_the_template_ledger_parses_and_is_empty(self):
        runs, skipped = ur.read_runs(support.template_ledger())
        spend, found, skipped_spend = ur.read_spend(support.template_ledger())
        self.assertEqual((runs, skipped, spend, skipped_spend), ([], [], [], []))
        self.assertEqual(sorted(found), ["limit", "mtd", "runs", "spend", "week_ending"])

    def test_the_repository_ledger_keeps_both_tables(self):
        """The live ledger/usage.md (a product's has readings): both tables parse with every spend
        column; extra columns (control-check cost, PRs) are allowed."""
        with open(os.path.join(support.ROOT, "ledger", "usage.md"), encoding="utf-8") as f:
            text = f.read()
        try:
            ur.read_runs(text)
            _spend, found, _skipped = ur.read_spend(text)
        except ur.LedgerError as e:
            self.fail("ledger/usage.md: %s" % e)
        missing = {"week_ending", "spend", "mtd", "limit", "runs"} - set(found)
        self.assertEqual(missing, set(), "ledger/usage.md spend table lacks columns: %s" % sorted(missing))

    def test_readings_with_and_without_percent_signs(self):
        text = support.ledger([("2026-10-19", "make", "sonnet", "12", "15.5%"),
                               ("2026-10-20", "Make", "Sonnet", "15.5%", "19")])
        runs, skipped = ur.read_runs(text)
        self.assertEqual(skipped, [])
        self.assertEqual([(r["routine"], r["model"], r["delta"]) for r in runs],
                         [("make", "sonnet", 3.5), ("make", "sonnet", 3.5)])

    def test_bad_rows_are_left_out_with_their_line_and_reason(self):
        text = support.ledger([
            ("2026-10-19", "make", "sonnet", "40%", "12%"),      # the window reset
            ("19.10.2026", "make", "sonnet", "1", "2"),
            ("2026-10-20", "make", "sonnet", "", "2"),
            ("2026-10-21", "", "sonnet", "1", "2"),
            ("2026-10-22", "make", "sonnet", "90", "120"),
            ("2026-10-23", "make", "sonnet", "1", "2"),
        ])
        runs, skipped = ur.read_runs(text)
        self.assertEqual(len(runs), 1)
        reasons = [r for _line, r in skipped]
        self.assertEqual(len(reasons), 5)
        self.assertIn("the meter fell: the window reset between the two readings", reasons)
        self.assertIn("the date is not YYYY-MM-DD", reasons)
        self.assertIn("a meter reading is missing or not a number", reasons)
        self.assertIn("no routine name", reasons)
        self.assertIn("a reading is outside 0 to 100 percent of the window", reasons)
        first = [i for i, l in enumerate(text.split("\n"), 1) if l.startswith("| 2026-10-19")][0]
        self.assertEqual(skipped[0], (first, "the meter fell: the window reset between the two readings"))
        _a, out = report(text)
        self.assertIn("Rows left out: runs line %d: the meter fell" % first, out)

    def test_a_ledger_without_the_runs_table_is_an_error(self):
        with self.assertRaises(ur.LedgerError):
            ur.read_runs("# Usage ledger\n\nnothing here\n")
        bad = support.template_ledger().replace("meter after", "reading two")
        with self.assertRaises(ur.LedgerError):
            ur.read_runs(bad)

    def test_window_percent_converts_meter_units(self):
        text = support.ledger([("2026-10-19", "make", "sonnet", "2", "3.6")])
        runs, _ = ur.read_runs(text, window_percent=2.5)
        self.assertAlmostEqual(runs[0]["delta"], 4.0)
        runs, skipped = ur.read_runs(support.ledger([("2026-10-19", "make", "sonnet", "30", "41")]), 2.5)
        self.assertEqual(runs, [])
        self.assertEqual(len(skipped), 1)


class Numbers(unittest.TestCase):
    def setUp(self):
        self.text = support.ledger(support.schedule(MONDAY, 19))

    def test_per_routine_and_model(self):
        a, out = report(self.text)
        rows = dict(((g["routine"], g["model"]), g) for g in a["groups"])
        self.assertEqual(sorted(rows), [("make", "sonnet"), ("retro", "sonnet"), ("sense", "sonnet")])
        self.assertEqual(rows[("make", "sonnet")]["runs"], 15)
        self.assertAlmostEqual(rows[("make", "sonnet")]["mean"], 4.0)
        self.assertAlmostEqual(rows[("make", "sonnet")]["max"], 4.0)
        self.assertAlmostEqual(rows[("retro", "sonnet")]["total"], 9.0)
        self.assertIn("| make | sonnet | 15 | 4.0% | 4.0% | 60.0% |", out)
        self.assertEqual([g["routine"] for g in a["groups"]], ["sense", "make", "retro"])

    def test_weekly_totals_and_coverage(self):
        a, out = report(self.text)
        self.assertEqual([(w["week"], w["runs"]) for w in a["weeks"]],
                         [("2026-w43", 7), ("2026-w44", 7), ("2026-w45", 7)])
        for w in a["weeks"]:
            self.assertAlmostEqual(w["total"], 25.0)
        self.assertEqual((a["runs"], a["span_days"], a["n_weeks"], a["full_weeks"]), (21, 19, 3, 2))
        self.assertIn("Coverage: 21 runs with both readings from 2026-10-19 to 2026-11-06 (19 days, 2 full weeks; "
                      "readings in 3 ISO weeks)", out)
        self.assertIn("G2 usage coverage: not met (19 days of readings, 28 needed).", out)

    def test_g2_coverage_counts_days_not_iso_weeks(self):
        """Regression (review F13): 12 runs from Sunday 2026-10-04 to Monday 2026-10-19 touch 4 ISO
        weeks in 16 days, and the G2 checklist accepted "4 ISO weeks or more" as 4 weeks."""
        days = ("04", "05", "06", "07", "08", "09", "12", "13", "14", "15", "16", "19")
        rows = [("2026-10-%s" % d, "make", "sonnet", "5%", "9%") for d in days]
        a, out = report(support.ledger(rows))
        self.assertEqual((a["span_days"], a["n_weeks"], a["full_weeks"], a["g2_covered"]), (16, 4, 2, False))
        self.assertIn("(16 days, 2 full weeks; readings in 4 ISO weeks)", out)
        self.assertIn("G2 usage coverage: not met (16 days of readings, 28 needed).", out)
        a, out = report(support.ledger(support.schedule(MONDAY, 29)))   # Monday to the Monday 4 weeks on
        self.assertTrue(a["g2_covered"])
        self.assertIn("G2 usage coverage: met (", out)
        self.assertEqual(ur.G2_DAYS, 28)
        self.assertIn("| 2026-w43 | 7 | 5 | 25.0% |", out)

    def test_a_short_week_is_marked_partial(self):
        text = support.ledger(support.schedule(MONDAY + datetime.timedelta(days=2), 17))
        _a, out = report(text)
        self.assertIn("| 2026-w43 | 4 | 3 (partial: fewer Make runs than 5) |", out)

    def test_projection_and_plan_shares(self):
        a, out = report(self.text)
        self.assertAlmostEqual(a["sonnet"], 25.0)
        self.assertAlmostEqual(a["mixed"], 28.0)       # retro 3 x opus factor 2.0
        shares = dict((p["key"], (p["sonnet"], p["mixed"])) for p in a["plans"])
        self.assertAlmostEqual(shares["pro"][0], 125.0)
        self.assertAlmostEqual(shares["max5x"][1], 28.0)
        self.assertAlmostEqual(shares["max20x"][0], 6.25)
        self.assertIn("| Max 5x (readings) | 25.0% | 28.0% |", out)
        self.assertIn("Opus factor 2.00 (default", out)

    def test_smoke_is_not_projected_and_unknown_routines_run_at_their_rate(self):
        rows = support.schedule(MONDAY, 19) + [("2026-10-19", "smoke", "sonnet", "1", "9"),
                                                ("2026-10-21", "adhoc", "sonnet", "1", "4")]
        a, _ = report(support.ledger(rows))
        per = dict((p["routine"], p["per_week"]) for p in a["projection"])
        self.assertEqual(per["smoke"], 0.0)
        self.assertEqual(per["adhoc"], round(1 / 3.0, 2))
        self.assertAlmostEqual(a["sonnet"], 25.0 + 3.0 * round(1 / 3.0, 2))

    def test_make_days_changes_the_projection(self):
        a, _ = report(self.text, make_days=3)
        self.assertAlmostEqual(a["sonnet"], 2 + 3 * 4 + 3)


class Recommendation(unittest.TestCase):
    def test_not_enough_runs(self):
        a, out = report(support.ledger(support.schedule(MONDAY, 19)[:9]))
        self.assertIsNone(a["recommendation"])
        self.assertIn("**Recommendation: none yet.**", out)
        self.assertIn("at least 10 runs and 2 weeks of readings (14 days)", out)

    def test_not_enough_days(self):
        rows = support.schedule(MONDAY, 12)               # 14 runs over 12 days
        self.assertGreaterEqual(len(rows), 10)
        a, out = report(support.ledger(rows))
        self.assertEqual(a["span_days"], 12)
        self.assertIsNone(a["recommendation"])
        self.assertIn("none yet", out)

    def test_max5x_with_the_mixed_option(self):
        a, out = report(support.ledger(support.schedule(MONDAY, 19)))
        self.assertEqual(a["recommendation"], {"plan": "max5x", "mix": "mixed", "stop": False})
        self.assertIn("**Recommendation: Max 5x, mixed model option.**", out)
        self.assertIn("25.0% of the window with sonnet everywhere and 28.0% with the mixed option", out)

    def test_the_cheapest_plan_that_holds_the_week(self):
        rows = support.schedule(MONDAY, 19, make=1.0, sense=0.5, retro=0.5)
        a, out = report(support.ledger(rows))            # 6% of Max 5x is 30% of Pro
        self.assertEqual(a["recommendation"]["plan"], "pro")
        self.assertEqual(a["recommendation"]["mix"], "mixed")
        self.assertIn("**Recommendation: Pro, mixed model option.**", out)

    def test_mixed_only_on_a_bigger_plan(self):
        rows = support.schedule(MONDAY, 19, make=1.0, sense=0.5, retro=1.5)
        a, out = report(support.ledger(rows))            # Pro: 35% sonnet, 42.5% mixed
        self.assertEqual(a["recommendation"]["plan"], "pro")
        self.assertEqual(a["recommendation"]["mix"], "sonnet")
        self.assertEqual(a["recommendation"]["mixed_from"], "max5x")
        self.assertIn("**Recommendation: Pro, sonnet everywhere.**", out)
        self.assertIn("The mixed option fits from Max 5x.", out)

    def test_no_retro_run_means_no_mixed_option(self):
        rows = support.schedule(MONDAY, 19, retro=None)
        a, out = report(support.ledger(rows))
        self.assertFalse(a["cmo_measured"])
        self.assertEqual(a["recommendation"]["mix"], "sonnet")
        self.assertIn("No retro or plan run is in the ledger", out)
        self.assertIn("not measured |", out)

    def test_a_measured_opus_run_sets_the_factor(self):
        rows = support.schedule(MONDAY, 19)
        last = [i for i, r in enumerate(rows) if r[1] == "retro"][-1]
        d, _routine, _model, before, _after = rows[last]
        b = float(before.rstrip("%"))
        rows[last] = (d, "retro", "opus", before, "%.1f%%" % (b + 9.0))
        a, out = report(support.ledger(rows))
        self.assertAlmostEqual(a["opus_factor"], 3.0)
        self.assertIn("measured on retro: 1 opus run(s) against 2 sonnet run(s)", out)
        self.assertAlmostEqual(a["mixed"], 2 + 20 + 3 * 3.0)
        a2, _ = report(support.ledger(rows), opus_factor=1.5)
        self.assertEqual(a2["opus_factor_source"], "given with --opus-factor")

    def test_the_stop_rule_fires_and_a_bigger_plan_is_recommended(self):
        rows = support.schedule(MONDAY, 19, make=10.0)     # 55% a week on Max 5x
        a, out = report(support.ledger(rows))
        self.assertTrue(a["stop"])
        self.assertIn("**In force.**", out)
        self.assertIn("Make drops to 3 days a week and opus leaves the routines", out)
        self.assertEqual(a["recommendation"]["plan"], "max20x")

    def test_no_plan_holds_the_week(self):
        rows = support.schedule(MONDAY, 19, make=10.0)
        a, out = report(support.ledger(rows), plan="max20x")
        self.assertEqual(a["recommendation"], {"plan": "max20x", "mix": "sonnet", "stop": True})
        self.assertIn("No plan holds the department's projected week", out)

    def test_the_stop_rule_keeps_opus_out_on_the_same_plan(self):
        heavy = support.schedule(MONDAY, 5, make=12.0)
        light = support.schedule(MONDAY + datetime.timedelta(days=7), 12, make=1.0)
        a, out = report(support.ledger(heavy + light))
        self.assertTrue(a["stop"])                        # week 1 took 65%
        self.assertLessEqual(a["sonnet"], ur.TARGET_SHARE)
        self.assertEqual(a["recommendation"]["plan"], "max5x")
        self.assertEqual(a["recommendation"]["mix"], "sonnet")
        self.assertIn("The stop rule is in force on this plan, so opus stays out of the routines.", out)

    def test_target_share(self):
        rows = support.schedule(MONDAY, 19)
        a, _ = report(support.ledger(rows), target=20.0)
        self.assertEqual(a["recommendation"]["plan"], "max20x")

    def test_mixed_option_names_the_agents_from_the_design(self):
        from lib import spec
        a, out = report(support.ledger(support.schedule(MONDAY, 19)))
        self.assertEqual(a["opus_ids"], ["agent_evaluator", "cmo"])
        juniors = sorted(x["id"] for x in spec.agents() if x["level"] == "Junior")
        self.assertEqual(a["haiku_ids"], juniors)
        self.assertIn("`agent_evaluator` and `cmo` to `opus`", out)
        self.assertIn("`scripts/export_agents.sh`", out)


class Spend(unittest.TestCase):
    ROWS = [("2026-10-23", "6.10", "6.10", "50", "9", ""), ("2026-10-30", "$9.40", "15.50", "50", "16", "")]

    def test_spend_per_week_and_per_control_run(self):
        a, out = report(support.ledger(support.schedule(MONDAY, 19), self.ROWS))
        self.assertEqual([round(w["spend"], 2) for w in a["spend_weeks"]], [6.10, 9.40])
        self.assertAlmostEqual(a["usd_per_control_run"], 15.5 / 25)
        self.assertIn("| 2026-w43 | 2026-10-23 | 6.10 | 9 | 0.68 | 6.10 | 50.00 |", out)
        self.assertIn("Mean cost per control run, all control workflows: 0.62 USD.", out)
        self.assertIn("control-check cost per pull request: not in the table.", out)
        self.assertIn("about 33.56 USD a month at 4.33 weeks a month", out)
        self.assertIn("the Console monthly limit is 50.00 USD", out)

    def test_two_rows_in_one_week_are_added(self):
        rows = self.ROWS + [("2026-10-29", "1.00", "", "", "2", "re-run")]
        a, _ = report(support.ledger(support.schedule(MONDAY, 19), rows))
        self.assertAlmostEqual(a["spend_weeks"][1]["spend"], 10.40)
        self.assertAlmostEqual(a["spend_weeks"][1]["runs"], 18)
        self.assertAlmostEqual(a["spend_weeks"][1]["mtd"], 15.50)

    def test_no_dollar_projection_before_two_weeks_of_readings(self):
        a, out = report(support.ledger(support.schedule(MONDAY, 19), self.ROWS[:1]))
        self.assertIsNone(a["spend_projection"])
        self.assertIn("No monthly dollar projection yet", out)
        a, out = report(support.ledger(support.schedule(MONDAY, 8), self.ROWS))
        self.assertIsNone(a["spend_projection"])

    def test_control_check_cost_per_pr_from_extra_columns(self):
        header = ("| week ending | workspace spend USD this week | month to date USD | monthly limit USD | "
                  "control runs this week | control-check USD this week | PRs checked this week | notes |")
        rows = [("2026-10-23", "10.00", "10.00", "50", "20", "6.00", "12", ""),
                ("2026-10-30", "8.00", "18.00", "50", "16", "4.00", "8", "")]
        a, out = report(support.ledger(support.schedule(MONDAY, 19), rows, spend_header=header))
        self.assertAlmostEqual(a["cc_per_pr"][0], 0.50)
        self.assertIn("control-check cost per pull request: 0.50 USD", out)

    def test_a_per_pr_column_is_read_directly(self):
        header = ("| week ending | workspace spend USD this week | month to date USD | monthly limit USD | "
                  "control runs this week | control-check USD per PR | notes |")
        rows = [("2026-10-23", "10.00", "10.00", "50", "20", "0.40", ""),
                ("2026-10-30", "8.00", "18.00", "50", "16", "0.60", "")]
        a, _ = report(support.ledger(support.schedule(MONDAY, 19), rows, spend_header=header))
        self.assertAlmostEqual(a["cc_per_pr"][0], 0.50)


class Cli(unittest.TestCase):
    def run_cli(self, text, *args, **env):
        t = TempLedger(text)
        try:
            return support.run(["bash", SH, "--ledger", t.path] + list(args), env=support.clean_env(**env))
        finally:
            t.close()

    def test_exit_0_with_a_recommendation(self):
        code, out, err = self.run_cli(support.ledger(support.schedule(MONDAY, 19)), "--plan", "max5x")
        self.assertEqual(code, 0, err)
        self.assertTrue(out.startswith("## Week-4 decision inputs: plan tier and model mix\n"))
        self.assertIn("**Recommendation: Max 5x, mixed model option.**", out)

    def test_exit_1_without_one(self):
        code, out, _ = self.run_cli(support.template_ledger(), "--plan", "max5x")
        self.assertEqual(code, 1)
        self.assertIn("Coverage: no run with both readings yet.", out)
        self.assertIn("**Recommendation: none yet.**", out)
        self.assertIn("No Friday spend readings yet.", out)

    def test_the_repository_ledger_by_default(self):
        code, out, _ = support.run(["bash", SH, "--plan", "pro"], env=support.clean_env())
        self.assertIn(code, (0, 1))      # the template's ledger is empty: 1
        self.assertIn("From `ledger/usage.md`", out)

    def test_window_percent_flag(self):
        rows = support.schedule(MONDAY, 19, make=1.6, sense=0.8, retro=1.2, week_start=2.0)
        code, out, err = self.run_cli(support.ledger(rows), "--plan", "max5x", "--window-percent", "2.5")
        self.assertEqual(code, 0, err)
        self.assertIn("One meter unit is 2.5% of the weekly window (--window-percent).", out)
        self.assertIn("| Max 5x (readings) | 25.0% | 28.0% |", out)

    def test_usage_errors(self):
        text = support.ledger(support.schedule(MONDAY, 19))
        for args in ([], ["--plan", "team"], ["--plan", "pro", "--target-share", "60"],
                     ["--plan", "pro", "--window-percent", "0"], ["--plan", "pro", "--make-days", "6"]):
            with self.subTest(args=args):
                code, _out, _err = self.run_cli(text, *args)
                self.assertEqual(code, 2)

    def test_an_unreadable_ledger_is_exit_2(self):
        code, _out, err = support.run(["bash", SH, "--plan", "pro", "--ledger", "/nonexistent/usage.md"])
        self.assertEqual(code, 2)
        self.assertIn("cannot read", err)
        code, _out, err = self.run_cli("# no tables\n", "--plan", "pro")
        self.assertEqual(code, 2)
        self.assertIn("Routine runs", err)

    def test_owner_tool_refuses_under_a_role(self):
        text = support.ledger(support.schedule(MONDAY, 19))
        for env in ({"ROLE": "doer"}, {"ROLE": "control"}, {"CLAUDE_CODE_REMOTE": "true"}, {"GITHUB_ACTIONS": "true"}):
            for argv in (["bash", SH], [sys.executable, PY]):
                with self.subTest(env=env, script=argv[-1]):
                    t = TempLedger(text)
                    try:
                        code, out, err = support.run(argv + ["--plan", "pro", "--ledger", t.path],
                                                     env=support.clean_env(**env))
                    finally:
                        t.close()
                    self.assertEqual(code, 2)
                    self.assertEqual(out, "")
                    self.assertIn("owner tool", err)

    def test_executable_with_a_shebang(self):
        for p in (SH, PY):
            self.assertTrue(os.access(p, os.X_OK), p)
            with open(p, encoding="utf-8") as f:
                self.assertTrue(f.readline().startswith("#!"))


if __name__ == "__main__":
    unittest.main()
