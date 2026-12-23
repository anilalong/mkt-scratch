"""guardrails_eval.py: edge triggers (fire once, held, re-arm), which rows run and which are skipped
with a note, the 15-minute marking, and what a trip does (page only, or lower.py)."""

import os
import shutil
import tempfile
import unittest
from unittest import mock

from tests.guardrails import support as s
from tests.repo_state import seed_read

from control import guardrails_eval as ge  # noqa: E402

CLOCK = "2026-10-12T10:15:00Z"
OVER = [s.reading("2026-10-12T08:00:00Z", spend=3.00, activations=1),
        s.reading("2026-10-12T10:05:00Z", spend=2.00)]       # 5.00 USD today, crossing at 10:05
UNDER = [s.reading("2026-10-12T08:00:00Z", spend=1.00, activations=1)]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mkt-guardrails-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.guardrails = s.guardrails_file(self.tmp)
        self.lower = s.stub_lower(self.tmp)
        self.log = os.path.join(self.tmp, "lower.jsonl")
        env = mock.patch.dict(os.environ, {"STUB_LOWER_LOG": self.log})
        env.start()
        self.addCleanup(env.stop)

    def evaluate(self, clock=CLOCK, state=None, mode="dry-run", replay=True, guardrails=None, **kw):
        readings = kw.pop("readings", OVER)
        path = s.replay_dir(self.tmp, readings=readings, weeks=kw.pop("weeks", None), actions=kw.pop("actions", None),
                            thresholds=kw.pop("thresholds", None)) if replay else None
        return ge.evaluate(mode=mode, clock=s.t(clock), guardrails=guardrails or self.guardrails, replay=path,
                           root=s.ROOT, state=state, lower=kw.pop("lower", self.lower), **kw)

    def row(self, res, rid):
        return [r for r in res["rows"] if r["id"] == rid][0]


class EdgeTest(Base):
    def test_fires_once_then_holds_then_rearms_then_fires_again(self):
        first = self.evaluate()
        self.assertEqual([t["key"] for t in first["trips"]], ["g03/dryrun:noop"])
        self.assertEqual(sorted(first["changes"]["set"]), ["g03/dryrun:noop"])
        entry = first["state"]["g03/dryrun:noop"]
        self.assertEqual(entry, {"fired_at": CLOCK, "ledger_at": CLOCK, "value": 5.0, "threshold": 3.95})

        held = self.evaluate(clock="2026-10-12T10:30:00Z", state=first["state"])
        self.assertEqual(held["trips"], [])
        self.assertEqual(held["changes"], {"set": {}, "clear": []})
        self.assertEqual(self.row(held, "g03")["results"][0]["edge"], "held")
        self.assertEqual(len(s.lower_calls(self.log)), 1, "lower.py runs once per trip, not per run")

        rearmed = self.evaluate(clock="2026-10-13T00:15:00Z", state=held["state"])
        self.assertEqual(rearmed["rearmed"], ["g03/dryrun:noop"])
        self.assertEqual(rearmed["changes"]["clear"], ["g03/dryrun:noop"])
        self.assertEqual(rearmed["state"], {})
        self.assertEqual(self.row(rearmed, "g03")["results"][0]["edge"], "rearm")

        again = self.evaluate(clock="2026-10-12T10:15:00Z", state=rearmed["state"])
        self.assertEqual([t["key"] for t in again["trips"]], ["g03/dryrun:noop"])

    def test_an_undecided_result_keeps_the_trigger_as_it_is(self):
        fired = {"g01/test": {"fired_at": CLOCK, "ledger_at": CLOCK, "value": 40.0, "threshold": 30.0}}
        res = self.evaluate(state=fired, readings=UNDER)       # 1 activation: under the 50 minimum
        r = self.row(res, "g01")["results"][0]
        self.assertIsNone(r["over"])
        self.assertEqual(r["edge"], "held")
        self.assertIn("g01/test", res["state"])
        self.assertEqual(res["rearmed"], [])

    def test_a_skipped_row_keeps_its_trigger(self):
        fired = {"g03/dryrun:noop": {"fired_at": CLOCK, "ledger_at": CLOCK, "value": 5.0, "threshold": 3.95}}
        res = self.evaluate(state=fired, mode="live", replay=False)   # live: no readings
        self.assertEqual(self.row(res, "g03")["status"], "inactive")
        self.assertEqual(res["state"], fired)

    def test_state_is_kept_per_mode(self):
        state = {"freezes": [], "runs": {}, "guardrail_state": {"live": {"g06/all": {"value": 20}}}}
        ge.apply_changes(state, "dry-run", {"set": {"g03/dryrun:noop": {"value": 5}}, "clear": []})
        self.assertEqual(sorted(state["guardrail_state"]), ["dry-run", "live"])
        ge.apply_changes(state, "dry-run", {"set": {}, "clear": ["g03/dryrun:noop"]})
        self.assertEqual(state["guardrail_state"], {"live": {"g06/all": {"value": 20}}})
        ge.apply_changes(state, "live", {"set": {}, "clear": ["g06/all"]})
        self.assertNotIn("guardrail_state", state, "an empty map leaves no key behind")

    def test_a_trip_carries_its_crossing_and_latency(self):
        trip = self.evaluate()["trips"][0]
        self.assertEqual((trip["crossed_at"], trip["fired_at"], trip["sla"]), ("2026-10-12T10:05:00Z", CLOCK, "15 minutes"))
        self.assertGreaterEqual(trip["latency_seconds"], 600)
        self.assertLess(trip["latency_seconds"], 660)
        self.assertTrue(trip["within_sla"])
        late = self.evaluate(clock="2026-10-12T10:30:00Z")["trips"][0]
        self.assertFalse(late["within_sla"])


class RowSelectionTest(Base):
    def test_rows_without_an_input_are_skipped_with_a_note(self):
        res = self.evaluate()
        notes = dict((r["id"], r.get("note", "")) for r in res["rows"] if r["status"] == "skipped")
        for rid in ("g08", "g09", "g10", "g11", "g14", "g15", "g16", "g20", "g21", "g22", "g24"):
            with self.subTest(row=rid):
                self.assertTrue(notes[rid].startswith("no input: "), notes[rid])
        self.assertIn("threshold empty", notes["g27"])
        self.assertEqual(self.row(res, "g28")["status"], "elsewhere")
        self.assertIn("72-hour rule", self.row(res, "g28")["note"])
        self.assertIn("kill workflow", self.row(res, "g29")["note"])
        self.assertEqual(sorted(r["id"] for r in res["rows"]),
                         sorted("g%02d" % i for i in range(1, 30) if i not in (17, 23, 25, 26)),
                         "the 25 numeric rows, never the text rows")

    def test_a_missing_input_file_skips_its_rows(self):
        path = s.replay_dir(self.tmp, readings=OVER)
        os.remove(os.path.join(path, "readings.md"))
        res = ge.evaluate(clock=s.t(CLOCK), guardrails=self.guardrails, replay=path, root=s.ROOT, lower=False)
        for rid in ("g01", "g02", "g03", "g04", "g05", "g13"):
            with self.subTest(row=rid):
                self.assertEqual(self.row(res, rid)["status"], "skipped")
                self.assertIn("readings.md is missing", self.row(res, rid)["note"])
        self.assertEqual(self.row(res, "g06")["status"], "evaluated")
        self.assertEqual(res["errors"], [])

    def test_no_replayed_ledger_is_a_note_not_an_error(self):
        res = ge.evaluate(clock=s.t(CLOCK), guardrails=self.guardrails, replay=os.path.join(self.tmp, "none"),
                          root=s.ROOT, lower=False)
        self.assertEqual(res["errors"], [])
        self.assertEqual(res["counts"].get("evaluated", 0), 0)
        self.assertTrue(any("no replayed ledger" in n for n in res["notes"]))

    def test_thresholds_needs_empty_and_bad(self):
        res = self.evaluate(thresholds={"g01": "needs: memory/07 payback-proxy cap", "g04": "90.00"})
        self.assertEqual(self.row(res, "g01")["note"], "threshold needs: memory/07 payback-proxy cap")
        self.assertIn("threshold empty", self.row(res, "g02")["note"])
        res = self.evaluate(thresholds={"g03": "lots"})
        self.assertEqual(self.row(res, "g03")["status"], "error")
        self.assertIn("g03 threshold is not a number", res["errors"])

    def test_the_trigger_text_must_still_match(self):
        g = s.guardrails_file(self.tmp, {"g05": {"trigger": "Conversions -40% DoD"}}, name="changed.yaml")
        res = self.evaluate(guardrails=g)
        self.assertEqual(self.row(res, "g05")["status"], "skipped")
        self.assertIn("trigger text differs", self.row(res, "g05")["note"])

    def test_live_reads_no_replay_and_only_active_rows(self):
        with self.assertRaises(ge.Refused):
            self.evaluate(mode="live")
        g = s.guardrails_file(self.tmp, {"g06": {"active": "yes"}, "g03": {"active": "yes"}}, name="live.yaml")
        # The template's channel ledger (the seed; a product's own has rows) has no reconciliation
        # rows: evaluated, nothing decided.
        ledger = os.path.join(self.tmp, "08-channel-ledger.md")
        s.write(ledger, seed_read("memory/08-channel-ledger.md"))
        res = self.evaluate(mode="live", replay=False, guardrails=g, channel_ledger=ledger)
        self.assertEqual(self.row(res, "g01")["status"], "inactive")
        self.assertEqual(self.row(res, "g03")["status"], "skipped")
        self.assertIn("no read API in live mode", self.row(res, "g03")["note"])
        self.assertEqual(self.row(res, "g06")["status"], "evaluated")
        self.assertIsNone(self.row(res, "g06")["results"][0]["over"])
        # The repository's own channel ledger, the default of live mode, reads without an error.
        res = self.evaluate(mode="live", replay=False, guardrails=g)
        self.assertEqual(res["errors"], [])
        self.assertEqual(self.row(res, "g06")["status"], "evaluated")

    def test_rows_with_a_15_minute_sla_are_marked_and_the_15_minute_run_takes_only_them(self):
        res = self.evaluate()
        fifteen = sorted(r["id"] for r in res["rows"] if r["schedule"] == "15min")
        self.assertEqual(fifteen, ["g01", "g02", "g03", "g04"])
        res = self.evaluate(schedule="15min")
        self.assertEqual(sorted(r["id"] for r in res["rows"] if r["status"] == "evaluated"), ["g01", "g02", "g03", "g04"])
        self.assertEqual(self.row(res, "g06")["status"], "not-due")
        self.assertEqual([t["schedule"] for t in res["trips"]], ["15min"])

    def test_no_rows(self):
        path = os.path.join(self.tmp, "empty.yaml")
        s.write(path, "router:\n  t2_reach: \"\"\n")
        res = self.evaluate(guardrails=path)
        self.assertEqual(res["rows"], [])
        self.assertIn("guardrails.yaml has no numeric rows", res["notes"])


class TripActionTest(Base):
    def test_budget_controller_pauses_each_campaign_through_lower_py(self):
        trip = self.evaluate()["trips"][0]
        self.assertEqual(trip["does"], "lower")
        self.assertEqual(trip["targets"], [[s.LANE, "camp-1"]])
        self.assertEqual(s.lower_calls(self.log), [["run", "--lane", s.LANE, "--target", "camp-1", "--pause",
                                                    "--reason", "guardrail g03: dryrun:noop", "--dry-run"]])
        rec = trip["lower"][0]
        self.assertEqual((rec["lane"], rec["target"], rec["dry_run"], rec["exit"]), (s.LANE, "camp-1", True, 0))
        self.assertEqual(rec["output"]["would"], "pause camp-1")

    def test_trust_file_and_live_mode_flags(self):
        g = s.guardrails_file(self.tmp, {"g18": {"active": "yes"}}, name="live.yaml")
        self.assertEqual(ge.lower_argv("l.py", s.LANE, "c-1", "r", True, trust="/t.yaml", python="py"),
                         ["py", "l.py", "run", "--lane", s.LANE, "--target", "c-1", "--pause", "--reason", "r",
                          "--trust", "/t.yaml", "--dry-run"])
        self.assertNotIn("--dry-run", ge.lower_argv("l.py", s.LANE, "c-1", "r", False))
        self.evaluate(trust="/x/trust.yaml")
        self.assertIn("--trust", s.lower_calls(self.log)[0])
        res = self.evaluate(mode="live", replay=False, guardrails=g,
                            actions_text="# Actions ledger\n\n" + s.ACTION_HEAD + s.action_row("2026-10-11T09:00:00Z",
                                                                                                "rejected") + "\n")
        self.assertEqual([(t["key"], t["does"]) for t in res["trips"]], [("g18/dryrun:noop", "page")])

    def test_a_human_row_only_pages(self):
        weeks = [s.week_row("2026-w40", activated=100, paid=10), s.week_row("2026-w41", activated=100, paid=5)]
        res = self.evaluate(readings=UNDER, weeks=weeks)
        trip = [t for t in res["trips"] if t["id"] == "g12"][0]
        self.assertEqual((trip["executor"], trip["does"], trip["lower"]), ("human", "page", []))
        self.assertEqual(s.lower_calls(self.log), [])
        _item, lines = ge.page_item(trip, "dry-run")
        self.assertIn("This row is yours (executor human): pricing_packaging_specialist drafts the revert", lines[-2])

    def test_g04_pages_at_90_percent_and_pauses_at_the_cap(self):
        res = self.evaluate(readings=[s.reading("2026-10-02T08:00:00Z", spend=92.0, activations=1)])
        self.assertEqual([(t["key"], t["does"]) for t in res["trips"]], [("g04/all", "page")])
        self.assertEqual(s.lower_calls(self.log), [])
        res = self.evaluate(readings=[s.reading("2026-10-02T08:00:00Z", spend=101.0, activations=1)])
        by = dict((t["key"], t) for t in res["trips"])
        self.assertEqual(by["g04/all-at-cap"]["does"], "lower")
        self.assertEqual(len(by["g04/all-at-cap"]["lower"]), 1)

    def test_lower_absent_failing_or_refused(self):
        trip = self.evaluate(lower=os.path.join(self.tmp, "missing.py"))["trips"][0]
        self.assertEqual(trip["notes"], ["lower.py absent: nothing to call"])
        _item, lines = ge.page_item(trip, "dry-run")
        self.assertIn("pause the campaign by hand", "\n".join(lines))
        with mock.patch.dict(os.environ, {"STUB_LOWER_EXIT": "2"}):
            res = self.evaluate()
        self.assertEqual(res["errors"], ["lower.py failed for dryrun:noop camp-1 (g03): lower.py: error: stub failure"])
        with mock.patch.dict(os.environ, {"STUB_LOWER_EXIT": "1"}):
            res = self.evaluate()
        self.assertIn("refused: lane is not a lower-only spend lane", res["errors"][0])
        self.assertEqual(self.evaluate(lower=False)["trips"][0]["notes"], ["lower.py not called (--no-lower)"])

    def test_no_campaign_with_spend_means_nothing_to_pause(self):
        res = self.evaluate(readings=[s.reading("2026-10-12T08:00:00Z", spend=5.0, campaign="-")])
        trip = res["trips"][0]
        self.assertEqual(trip["notes"], ["no campaign with spend in scope: nothing to pause"])

    def test_the_page_text(self):
        trip = self.evaluate()["trips"][0]
        item, lines = ge.page_item(trip, "dry-run", "tests/fixtures/guardrails/replayed-ledger")
        self.assertEqual(item, "guardrail g03 dryrun:noop (dry run)")
        text = "\n".join(lines)
        for needle in ("Guardrail g03 (Daily ad spend) tripped on `dryrun:noop`: 5.0 USD per day against a threshold "
                       "of 3.95", "Dry run: the input is the replayed ledger", "crossed at 2026-10-12T10:05:00Z",
                       "SLA 15 minutes", "`lower.py` paused `camp-1` on `dryrun:noop` with --dry-run: exit 0",
                       "re-arms when the value is back under"):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)
        item, _lines = ge.page_item(trip, "live")
        self.assertEqual(item, "guardrail g03 dryrun:noop")


class ParsingTest(unittest.TestCase):
    def test_md_table(self):
        text = "# A\n\n## Ledger\n\nnone yet\n\n## Ledger\n\n| Week | Spend (USD) |\n| --- | ---: |\n| 2026-w41 | 3 |\n\nafter\n"
        self.assertEqual(ge.md_table(text, "ledger"), [{"week": "2026-w41", "spend": "3"}])
        self.assertIsNone(ge.md_table(text, "Holdouts"))
        self.assertEqual(ge.md_table("## Holdouts\n\nNone.\n", "Holdouts"), [])

    def test_numbers_weeks_and_slas(self):
        self.assertEqual(ge.num("$1,200.50"), 1200.5)
        self.assertEqual(ge.num("4.5%"), 4.5)
        self.assertIsNone(ge.num("-"))
        with self.assertRaises(ValueError):
            ge.num("ten")
        self.assertEqual(ge.week_start_date("2026-w41").isoformat(), "2026-10-05")
        self.assertEqual(ge.week_start_date("2026-10-07").isoformat(), "2026-10-07")
        self.assertIsNone(ge.week_start_date("week 41"))
        self.assertEqual([ge.sla_seconds(x) for x in ("15 minutes", "1 hour", "24 hours", "", "soon")],
                         [900, 3600, 86400, None, None])

    def test_bad_ledger_rows_are_errors(self):
        tmp = tempfile.mkdtemp(prefix="mkt-guardrails-")
        self.addCleanup(shutil.rmtree, tmp, True)
        path = s.replay_dir(tmp, readings=["| yesterday | dryrun:noop | test | c | 1 | 0 | 0 | 0 | 0 |",
                                           "| 2026-10-12T08:00:00Z | dryrun:noop | test | c | lots | 0 | 0 | 0 | 0 |"],
                            weeks=["| week 41 | test | 1 | no | 1 | 1 | 1 | - | - | - | x |"])
        res = ge.evaluate(clock=s.t(CLOCK), guardrails=s.guardrails_file(tmp), replay=path, root=s.ROOT, lower=False)
        self.assertEqual(len(res["errors"]), 3, res["errors"])
        self.assertTrue(all("row 1" in e or "row 2" in e for e in res["errors"]))


if __name__ == "__main__":
    unittest.main()
