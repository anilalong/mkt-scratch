"""When the scope audit runs: from week 7 after day0 (memory/enable-list.yaml), on the first sweep of
each calendar month in MKT_TZ, that is the first sweep whose month has no scope-audit line in
control/ledger/controls.md; a dispatch may force it. Fixed clocks throughout."""

import datetime
import os
import sys
import unittest

from tests.control_lib.fakes import FakeGh
from tests.control_sweep.support import GitRepos, closed_prs_path, layout, open_prs_path, state_files
from tests.scope_audit.support import ROOT, enable_list, tree_files, trust

sys.path.insert(0, os.path.join(ROOT, "scripts"))

from control import ladder, scope_audit as sa, sweep_scan  # noqa: E402

DAY0 = "2026-09-07"            # a Monday; week 7 starts on 2026-10-26
LEDGER = layout("ledger/controls.md")
CLEAN = "2026-10 clean: 0 findings in 2 registry rows and 2 capabilities"


def ledger_with(*reasons):
    text = LEDGER
    for when, reason in reasons:
        text += "| %s |  | compliance_policy_reviewer | scope-audit |  | %s |\n" % (when, reason)
    return text


class GateTest(unittest.TestCase):
    def test_week_seven_from_day0(self):
        text = enable_list(DAY0)
        g = sa.gate(text, datetime.date(2026, 10, 25))
        self.assertEqual((g["due"], g["week"], g["day0"]), (False, 6, DAY0))
        self.assertIn("week 6 after day0; the audit starts in week 7", g["reason"])
        g = sa.gate(text, datetime.date(2026, 10, 26))
        self.assertEqual((g["due"], g["week"], g["month"]), (True, 7, "2026-10"))
        self.assertEqual(g["reason"], "first sweep of 2026-10 from week 7")

    def test_no_day0_or_a_future_day0(self):
        for text in (enable_list(""), None, "day0: [not, a, date\n", enable_list("2026-13-40")):
            with self.subTest(text=text and text[-60:]):
                g = sa.gate(text, datetime.date(2026, 11, 2))
                self.assertFalse(g["due"])
                self.assertIn("day0 is not set", g["reason"])
        g = sa.gate(enable_list("2026-12-01"), datetime.date(2026, 11, 2))
        self.assertFalse(g["due"])
        self.assertIsNone(g["week"])
        self.assertIn("before 0", g["reason"])

    def test_force_ignores_the_week(self):
        g = sa.gate(enable_list(""), datetime.date(2026, 11, 2), force=True)
        self.assertTrue(g["due"])
        self.assertTrue(g["forced"])
        g = sa.gate(enable_list(DAY0), datetime.date(2026, 9, 8), force=True)
        self.assertEqual((g["due"], g["week"]), (True, 0))

    def test_once_per_calendar_month(self):
        text = enable_list(DAY0)
        october = ledger_with(("2026-10-26T07:17:00Z", CLEAN))
        self.assertTrue(sa.month_done(october, "2026-10"))
        self.assertFalse(sa.month_done(october, "2026-11"))
        self.assertFalse(sa.due(text, datetime.date(2026, 10, 31), october)["due"])
        self.assertIn("already in control/ledger/controls.md",
                      sa.due(text, datetime.date(2026, 10, 31), october)["reason"])
        self.assertTrue(sa.due(text, datetime.date(2026, 11, 1), october)["due"])
        self.assertTrue(sa.due(text, datetime.date(2026, 10, 31), october, force=True)["due"])
        # An unreadable ledger (None) does not stop the audit; the apply job dedupes its lines.
        self.assertTrue(sa.due(text, datetime.date(2026, 10, 31), None)["due"])
        # Other events and other months do not count.
        other = LEDGER + "| 2026-11-01T07:17:00Z | 12 | control-sweep | sla-miss |  | 2026-11 note |\n"
        self.assertFalse(sa.month_done(other, "2026-11"))
        self.assertEqual(ladder.parse_ledger(october)[0]["event"], "scope-audit")

    def test_month_start(self):
        self.assertEqual(sa.month_start("2026-11"), datetime.date(2026, 11, 1))
        with self.assertRaises(ValueError):
            sa.month_start("2026-1")


class SweepGateTest(unittest.TestCase):
    """sweep_scan.scan decides with the run date in MKT_TZ and reads control-state only when the
    week gate passes."""

    @classmethod
    def setUpClass(cls):
        cls.g = GitRepos()
        cls.g.commit(tree_files(day0=DAY0), "2026-10-01T09:00:00+00:00")
        cls.g.push("main")

    @classmethod
    def tearDownClass(cls):
        cls.g.cleanup()

    def scan(self, now, ledger=LEDGER, tz="UTC", force=None, mode="auto"):
        repo = self.g.clone("gate-%d" % len(os.listdir(self.g.tmp)))
        out = os.path.join(self.g.tmp, "out-%d" % len(os.listdir(self.g.tmp)))
        routes = [{"method": "GET", "path": open_prs_path(), "pages": [[]]},
                  {"method": "GET", "path": closed_prs_path(1), "body": []}]
        env = {"MKT_TZ": tz}
        if force:
            env["FORCE_SCOPE_AUDIT"] = force
        with FakeGh(routes, state_files(trust=trust(), controls=ledger)) as fake, fake.patched(**env):
            data = sweep_scan.scan(repo, out, now=ladder.parse_time(now), t0="no", slug="acme/mkt",
                                   env=dict(os.environ, **env), audit=mode,
                                   bot_login="anilalong-mkt-bot")   # MKT_BOT_LOGIN: no default
            calls = [c["path"] for c in fake.calls()]
        return data, out, calls

    def reads(self, calls, path):
        return [c for c in calls if "/contents/" + path in c]

    def test_before_week_seven_nothing_is_read(self):
        data, out, calls = self.scan("2026-10-25T07:17:00Z")
        sa_ = data["scope_audit"]
        self.assertEqual((sa_["due"], sa_["ran"], sa_["week"]), (False, False, 6))
        self.assertEqual(self.reads(calls, "control/ledger/controls.md"), [])
        self.assertEqual(self.reads(calls, "control/trust.yaml"), [])
        self.assertFalse(os.path.exists(os.path.join(out, "scope-audit.json")))
        self.assertEqual(data["errors"], [])

    def test_the_first_sweep_of_week_seven_runs_it(self):
        data, out, calls = self.scan("2026-10-26T07:17:00Z")
        sa_ = data["scope_audit"]
        self.assertEqual((sa_["ran"], sa_["complete"], sa_["month"], sa_["week"]), (True, True, "2026-10", 7))
        self.assertEqual(len(self.reads(calls, "control/ledger/controls.md")), 1)
        self.assertEqual(len(self.reads(calls, "control/trust.yaml")), 1)
        self.assertTrue(os.path.isfile(os.path.join(out, "scope-audit.json")))
        self.assertTrue(os.path.isfile(os.path.join(out, "scope-audit.md")))

    def test_a_later_sweep_in_the_same_month_does_not(self):
        done = ledger_with(("2026-10-26T07:17:00Z",
                            "2026-10 unregistered block: main-session scripts/fetch_untrusted.sh"))
        data, _out, calls = self.scan("2026-10-27T07:17:00Z", ledger=done)
        self.assertEqual((data["scope_audit"]["due"], data["scope_audit"]["ran"]), (False, False))
        self.assertEqual(self.reads(calls, "control/trust.yaml"), [])
        data, _out, _calls = self.scan("2026-11-01T07:17:00Z", ledger=done)
        self.assertEqual((data["scope_audit"]["ran"], data["scope_audit"]["month"]), (True, "2026-11"))

    def test_the_month_is_the_run_date_in_mkt_tz(self):
        # 23:30 UTC on 31 October is already 1 November in Tokyo.
        done = ledger_with(("2026-10-26T07:17:00Z", CLEAN))
        data, _out, _calls = self.scan("2026-10-31T23:30:00Z", ledger=done)
        self.assertFalse(data["scope_audit"]["ran"])
        data, _out, _calls = self.scan("2026-10-31T23:30:00Z", ledger=done, tz="Asia/Tokyo")
        self.assertEqual((data["scope_audit"]["ran"], data["scope_audit"]["month"]), (True, "2026-11"))

    def test_the_dispatch_input_and_the_cli_flag(self):
        data, _out, calls = self.scan("2026-10-01T07:17:00Z", force="true")
        self.assertEqual((data["scope_audit"]["ran"], data["scope_audit"]["forced"]), (True, True))
        self.assertEqual(self.reads(calls, "control/ledger/controls.md"), [], "a forced run skips the month check")
        data, _out, _calls = self.scan("2026-10-01T07:17:00Z", mode="yes")
        self.assertTrue(data["scope_audit"]["ran"])
        data, _out, calls = self.scan("2026-10-26T07:17:00Z", mode="no")
        self.assertFalse(data["scope_audit"]["ran"])
        self.assertEqual(self.reads(calls, "control/trust.yaml"), [])
        data, _out, _calls = self.scan("2026-10-01T07:17:00Z", force="false")
        self.assertFalse(data["scope_audit"]["ran"])


if __name__ == "__main__":
    unittest.main()
