"""The replayed ledger tests/fixtures/guardrails/replayed-ledger: it runs green at every hour of its
window in three zones, the clock is mapped into the window by whole spans, a forced reading keeps
its absolute time, and its files have the formats of the files they stand in for."""

import datetime
import os
import re
import shutil
import tempfile
import unittest

from tests.guardrails import support as s
from tests.repo_state import IN_PRODUCT, seed_read

from control import guardrails_eval as ge  # noqa: E402
from lib import miniyaml, runclock  # noqa: E402

HOUR = datetime.timedelta(hours=1)


def first_table_header(path, heading=None):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if heading:
        text = text.split(heading, 1)[1]
    return [ln for ln in text.splitlines() if ln.startswith("| ")][0]


class GreenTest(unittest.TestCase):
    def test_green_every_hour_of_the_window_in_three_zones(self):
        """G4: "The numeric guardrail job ran green for 7 days on the dry run": the hourly run over
        the whole 14-day window, no trip and no error at any hour, the same rows evaluated."""
        for name in ("UTC", "America/Los_Angeles", "Asia/Tokyo"):
            zone = runclock.zone({"MKT_TZ": name})
            state, t, end = {}, s.t("2026-10-05T00:47:00Z"), s.t("2026-10-19T00:47:00Z")
            evaluated = set()
            with self.subTest(zone=name):
                while t < end:
                    res = ge.evaluate(clock=t, zone=zone, state=state, lower=False)
                    self.assertEqual((res["trips"], res["errors"]), ([], []), ge.iso(t))
                    evaluated.add(res["counts"]["evaluated"])
                    state = res["state"]
                    t += HOUR
                # The repository's guardrails.yaml: a product's evaluates g27 too once its threshold is filled.
                self.assertEqual(evaluated, {s.replay_evaluated()} if IN_PRODUCT else {11})
                self.assertEqual(state, {})

    def test_the_fifteen_minute_schedule_on_the_replay(self):
        res = ge.evaluate(clock=s.t("2026-10-14T09:15:00Z"), schedule="15min", lower=False)
        self.assertEqual(sorted(r["id"] for r in res["rows"] if r["status"] == "evaluated"),
                         ["g01", "g02", "g03", "g04"])
        self.assertEqual((res["trips"], res["errors"]), ([], []))


class MappingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mkt-guardrails-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_the_clock_maps_into_the_window_by_whole_spans(self):
        for now, ledger in (("2026-10-12T10:15:00Z", "2026-10-12T10:15:00Z"),
                            ("2026-10-26T10:15:00Z", "2026-10-12T10:15:00Z"),
                            ("2026-11-27T23:59:00Z", "2026-10-16T23:59:00Z"),
                            ("2026-10-04T23:00:00Z", "2026-10-18T23:00:00Z")):
            with self.subTest(now=now):
                res = ge.evaluate(clock=s.t(now), lower=False)
                self.assertEqual(res["ledger_clock"], ledger)
                self.assertEqual(s.t(ledger).weekday(), s.t(now).weekday())
                self.assertEqual((res["trips"], res["errors"]), ([], []))
                self.assertEqual(res["replay"], "tests/fixtures/guardrails/replayed-ledger")

    def test_a_forced_reading_keeps_its_absolute_time(self):
        """The GitHub drill: an owner PR adds a forced reading a few minutes ahead; the next run trips
        on it, whatever cycle of the replay the wall clock is in."""
        replay = os.path.join(self.tmp, "replayed-ledger")
        shutil.copytree(s.FIXTURE, replay)
        with open(os.path.join(replay, "readings.md"), "a", encoding="utf-8") as f:
            f.write(s.reading("2026-10-26T10:05:00Z", spend=5.0, campaign="dryrun-test-1") + "\n")
        lower = s.stub_lower(self.tmp)
        res = ge.evaluate(clock=s.t("2026-10-26T10:15:00Z"), replay=replay, lower=lower)
        self.assertEqual([t["key"] for t in res["trips"]], ["g03/dryrun:noop"])
        trip = res["trips"][0]
        self.assertEqual((trip["crossed_at"], trip["ledger_clock"], trip["fired_at"]),
                         ("2026-10-12T10:05:00Z", "2026-10-12T10:15:00Z", "2026-10-26T10:15:00Z"))
        self.assertTrue(600 <= trip["latency_seconds"] < 660)
        self.assertEqual(trip["targets"], [["dryrun:noop", "dryrun-test-1"]])
        # Two weeks later the same line maps 14 days back: outside the day, nothing trips.
        res = ge.evaluate(clock=s.t("2026-11-09T10:15:00Z"), replay=replay, lower=False)
        self.assertEqual(res["trips"], [])


class FixtureFormatTest(unittest.TestCase):
    def test_the_files_have_the_formats_they_stand_in_for(self):
        self.assertEqual(first_table_header(os.path.join(s.FIXTURE, "memory", "08-channel-ledger.md"), "## Ledger"),
                         first_table_header(os.path.join(s.ROOT, "memory", "08-channel-ledger.md"), "## Ledger"))
        self.assertEqual(first_table_header(os.path.join(s.FIXTURE, "control", "ledger", "actions.md")),
                         first_table_header(os.path.join(s.LAYOUT, "ledger", "actions.md")))
        live = os.path.join(s.ROOT, "memory", "08-channel-ledger.md")
        with open(live, encoding="utf-8") as f:
            fmt = f.read().split("## Reconciliation to payments", 1)[1]
        line = "Format: week, platform-reported conversions, payments, variance percent."
        recon = first_table_header(os.path.join(s.FIXTURE, "memory", "08-channel-ledger.md"),
                                   "## Reconciliation to payments")
        self.assertEqual(recon, "| week | platform-reported conversions | payments | variance percent |")
        if IN_PRODUCT:
            # The template's file states the format; a product's first reconciliation rows replace
            # that line with the table, which has the fixture's header.
            self.assertIn(line, seed_read("memory/08-channel-ledger.md").split("## Reconciliation to payments", 1)[1])
            section = fmt.split("\n## ", 1)[0]
            if any(row.startswith("| ") for row in section.split("\n")):   # rows added, the line kept or not
                self.assertEqual(first_table_header(live, "## Reconciliation to payments"), recon)
            else:
                self.assertIn(line, section)
        else:
            self.assertIn(line, fmt)

    def test_the_cap_thresholds_follow_fill_guardrails(self):
        """replay.yaml writes the four cap thresholds of a 100 USD monthly paid cap and a
        payback-proxy cap of 20 USD per activation, two decimals, the formulas of CONTRACTS.md 12."""
        data = miniyaml.load(os.path.join(s.FIXTURE, "replay.yaml"))
        th = dict((r["id"], r["threshold"]) for r in data["thresholds"])
        self.assertEqual(th, {"g01": "%.2f" % (1.5 * 20), "g02": "%.2f" % (3 * 20), "g03": "%.2f" % (1.2 * 100 / 30.4),
                              "g04": "%.2f" % (0.9 * 100)})
        self.assertEqual(data["start"], "2026-10-05T00:00:00Z")
        self.assertEqual(s.t(data["start"]).weekday(), 0)
        self.assertEqual(int(data["span_days"]) % 7, 0, "whole weeks keep the weekday")

    def test_no_forced_reading_ships_and_nothing_names_a_vendor(self):
        with open(os.path.join(s.FIXTURE, "readings.md"), encoding="utf-8") as f:
            forced = f.read().split("## Forced readings", 1)[1]
        self.assertEqual([ln for ln in forced.splitlines() if re.match(r"^\| \d{4}-", ln)], [])
        lanes = set()
        for path in ("readings.md", "control/ledger/actions.md"):
            with open(os.path.join(s.FIXTURE, path), encoding="utf-8") as f:
                for ln in f:
                    cells = [c.strip() for c in ln.strip().strip("|").split("|")]
                    if len(cells) >= 3 and re.match(r"^\d{4}-", cells[0]):
                        lanes.add(cells[1] if path == "readings.md" else cells[2])
        self.assertEqual(lanes, {"dryrun:noop", "-"})


if __name__ == "__main__":
    unittest.main()
