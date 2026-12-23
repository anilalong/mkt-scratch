"""scripts/control/heartbeat.py: the pure parts, with a fixed clock and no GitHub."""

import datetime
import os
import tempfile
import unittest

from tests.control_heartbeat import support as s
from tests.repo_state import IN_PRODUCT, seed_read

from control import gh, heartbeat as hb  # noqa: E402  (support puts scripts/ on sys.path)
from lib import miniyaml  # noqa: E402

UTC = datetime.timezone.utc


def cfg(now=s.NOW, **extra):
    return hb.Config(now=hb.parse_ts(now), env=s.env(**extra))


def rows():
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "guardrails.yaml")
        with open(p, "w") as f:
            f.write(s.EXPECTED)
        out, errors = hb.load_expected(p)
    assert errors == [], errors
    return out


class TimeTest(unittest.TestCase):
    def test_parse_days(self):
        self.assertEqual(hb.parse_days("mon"), {0})
        self.assertEqual(hb.parse_days("mon-fri"), {0, 1, 2, 3, 4})
        self.assertEqual(hb.parse_days("mon,thu"), {0, 3})
        self.assertEqual(hb.parse_days("fri-mon"), {4, 5, 6, 0})
        self.assertEqual(hb.parse_days("daily"), set(range(7)))
        for bad in ("", "monday", "mon-xyz", "1-5"):
            with self.subTest(days=bad):
                with self.assertRaises(hb.ConfigError):
                    hb.parse_days(bad)

    def test_deadline_lands_inside_the_local_run_date(self):
        from zoneinfo import ZoneInfo
        d = datetime.date(2026, 10, 20)
        # UTC-7: 14:30 UTC is 07:30 local the same day.
        self.assertEqual(hb.deadline_utc(d, "14:30", ZoneInfo("America/Los_Angeles")),
                         datetime.datetime(2026, 10, 20, 14, 30, tzinfo=UTC))
        # UTC+9: 22:30 UTC is 07:30 local on the next day, so the deadline of the 20th is the 19th UTC.
        self.assertEqual(hb.deadline_utc(d, "22:30", ZoneInfo("Asia/Tokyo")),
                         datetime.datetime(2026, 10, 19, 22, 30, tzinfo=UTC))
        self.assertEqual(hb.deadline_utc(d, "05:30", UTC), datetime.datetime(2026, 10, 20, 5, 30, tzinfo=UTC))
        with self.assertRaises(hb.ConfigError):
            hb.deadline_utc(d, "7:30", UTC)

    def test_local_deadline_follows_daylight_saving(self):
        # Regression (roadmap F7): a fixed UTC expected-by time lost an hour of slack when the
        # clocks went back, and paged "missing run" while the 06:17 local run was still working.
        from zoneinfo import ZoneInfo
        berlin = ZoneInfo("Europe/Berlin")
        for day, utc_hour in (("2026-10-23", 5), ("2026-10-26", 6)):   # CEST, then CET
            d = datetime.date.fromisoformat(day)
            due = hb.deadline_local(d, "07:30", berlin)
            self.assertEqual(due, datetime.datetime(d.year, d.month, d.day, utc_hour, 30, tzinfo=UTC))
            fire = datetime.datetime(d.year, d.month, d.day, 6, 17, tzinfo=berlin).astimezone(UTC)
            self.assertEqual((due - fire).total_seconds(), 73 * 60, day)
        # The heartbeat right after the change does not page while the run can still be working.
        c = cfg(now="2026-10-26T05:47:00Z", MKT_TZ="Europe/Berlin")
        local = [{"name": "make", "branch_prefix": "claude/make/", "days": hb.parse_days("mon-fri"),
                  "expected_by_local": "07:30"}]
        items, notes = hb.expected_items(c, local, [])
        self.assertEqual(items, [])
        self.assertTrue(any("not due before 2026-10-26T06:30:00Z" in n for n in notes), notes)
        # A local time inside a spring-forward gap still resolves.
        self.assertEqual(hb.deadline_local(datetime.date(2026, 3, 29), "02:30", berlin),
                         datetime.datetime(2026, 3, 29, 1, 30, tzinfo=UTC))   # 02:30 CET
        with self.assertRaises(hb.ConfigError):
            hb.deadline_local(datetime.date(2026, 3, 29), "2:30", berlin)

    def test_run_date_follows_mkt_tz(self):
        c = cfg(now="2026-10-21T02:00:00Z")   # 19:00 on the 20th in Los Angeles
        self.assertEqual(c.date, "2026-10-20")
        self.assertEqual(cfg(now="2026-10-21T02:00:00Z", MKT_TZ="").date, "2026-10-21")

    def test_config_defaults_and_errors(self):
        c = cfg(MKT_DAILY_RUN_CEILING="", MKT_CEILING_ENFORCE="")
        self.assertEqual((c.ceiling, c.enforce, c.bot), (12, "kill", s.BOT))
        self.assertEqual(c.errors, [])
        # MKT_BOT_LOGIN has no default: empty is an error naming it and no login (tests/bot_login).
        nobot = cfg(MKT_BOT_LOGIN="")
        self.assertEqual(nobot.bot, "")
        self.assertEqual(len(nobot.errors), 1)
        self.assertTrue(nobot.errors[0].startswith("MKT_BOT_LOGIN is not set"), nobot.errors)
        self.assertEqual(c.run_url, "https://github.com/acme/mkt/actions/runs/4242")
        bad = cfg(MKT_DAILY_RUN_CEILING="many", MKT_CEILING_ENFORCE="maybe", MKT_OWNER_LOGIN="")
        self.assertEqual((bad.ceiling, bad.enforce), (12, "kill"))
        self.assertEqual(len(bad.errors), 3)


class SwitchedRowTest(unittest.TestCase):
    """An expected row with a `switch` counts only while that repository variable is exactly `true`
    (docs/CONTRACTS.md section 27.2): the review row is off in every product until its owner sets
    MKT_REVIEW_ENABLED."""

    ROW = {"name": "review", "branch_prefix": "claude/review/", "days": hb.parse_days("mon"),
           "expected_by_local": "10:00", "switch": "MKT_REVIEW_ENABLED"}
    MONDAY_NOON = "2026-10-19T19:47:00Z"       # 12:47 in Los Angeles, after 10:00

    def test_off_unless_the_variable_is_exactly_true(self):
        for value in (None, "", "false", "True", "TRUE", " true", "true ", "1", "yes"):
            with self.subTest(value=value):
                extra = {} if value is None else {"MKT_REVIEW_ENABLED": value}
                c = cfg(now=self.MONDAY_NOON, **extra)
                self.assertFalse(c.variable_on("MKT_REVIEW_ENABLED"))
                items, notes = hb.expected_items(c, [self.ROW], [])
                self.assertEqual(items, [])
                self.assertEqual(notes, ["review: off (MKT_REVIEW_ENABLED is not true)"])

    def test_on_it_pages_for_a_missing_review(self):
        c = cfg(now=self.MONDAY_NOON, MKT_REVIEW_ENABLED="true")
        self.assertTrue(c.variable_on("MKT_REVIEW_ENABLED"))
        items, _notes = hb.expected_items(c, [self.ROW], [])
        self.assertEqual([i["title"] for i in items], ["page: missing run review 2026-10-19"])
        self.assertIn("`claude/review/2026-10-19/`", items[0]["lines"][0])
        there = [{"head": {"ref": "claude/review/2026-10-19/report"}}]
        self.assertEqual(hb.expected_items(c, [self.ROW], there)[0], [])
        # Before 10:00 local, and on another day, nothing is due.
        early = cfg(now="2026-10-19T16:47:00Z", MKT_REVIEW_ENABLED="true")
        self.assertEqual(hb.expected_items(early, [self.ROW], [])[0], [])
        tuesday = cfg(MKT_REVIEW_ENABLED="true")
        self.assertEqual(hb.expected_items(tuesday, [self.ROW], []),
                         ([], ["review: not expected on tue"]))

    def test_a_row_without_a_switch_is_as_before(self):
        row = dict(self.ROW, name="sense", branch_prefix="claude/sense/")
        del row["switch"]
        items, _ = hb.expected_items(cfg(now=self.MONDAY_NOON), [row], [])
        self.assertEqual([i["title"] for i in items], ["page: missing run sense 2026-10-19"])

    def test_load_reads_and_checks_the_switch(self):
        def load(switch_line):
            with tempfile.TemporaryDirectory() as d:
                p = os.path.join(d, "guardrails.yaml")
                with open(p, "w", encoding="utf-8") as f:
                    f.write("expected:\n  - name: review\n    branch_prefix: claude/review/\n    days: mon\n"
                            "    expected_by_local: \"10:00\"\n" + switch_line)
                return hb.load_expected(p)
        self.assertEqual(load("    switch: MKT_REVIEW_ENABLED\n"), ([self.ROW], []))
        rows, errors = load("")
        self.assertNotIn("switch", rows[0])
        self.assertEqual(errors, [])
        for bad in ("    switch: mkt_review\n", "    switch: \"\"\n", "    switch: \"A B\"\n", "    switch: 1\n"):
            with self.subTest(line=bad):
                self.assertEqual(load(bad), ([], ["expected review: switch must be the name of a repository "
                                                  "variable"]))

    def test_the_workflow_passes_the_variable_and_the_heartbeat_counts_the_runs(self):
        with open(os.path.join(s.ROOT, ".github", "workflows", "heartbeat.yml"), encoding="utf-8") as f:
            self.assertIn("      MKT_REVIEW_ENABLED: ${{ vars.MKT_REVIEW_ENABLED }}\n", f.read())
        self.assertIn("review", hb.ROUTINES)
        from lib import pack
        # The heartbeat counts a run by its lock. A talk routine takes none (docs/CONTRACTS.md section 27.4):
        # the owner starts each talk, and it does not count toward the daily run ceiling.
        defaults = pack.Pack(pack.DEFAULTS, "defaults")
        self.assertEqual(sorted(hb.ROUTINES), sorted(defaults.lock_routines))
        self.assertEqual(sorted(set(defaults.routine_names) - set(hb.ROUTINES)), sorted(defaults.talk_routines))


class ExpectedRowsTest(unittest.TestCase):
    def test_template_rows_are_reported_until_filled(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "guardrails.yaml")
            with open(p, "w", encoding="utf-8") as f:
                f.write(seed_read("guardrails.yaml"))
            seed = hb.load_expected(p)
        live = hb.load_expected(root=s.ROOT)
        for out, errors in (seed,) if IN_PRODUCT else (seed, live):
            # The review row and the plan row ship filled; each counts only while its switch variable is true.
            self.assertEqual(out, [{"name": "review", "branch_prefix": "claude/review/", "days": {0},
                                    "expected_by_local": "10:00", "switch": "MKT_REVIEW_ENABLED"},
                                   {"name": "plan", "branch_prefix": "claude/plan/", "days": {0},
                                    "expected_by_local": "09:00", "switch": "MKT_PLAN_ENABLED"}])
            self.assertEqual(len(errors), 3)
            self.assertTrue(all("expected_by_local is empty" in e for e in errors))
        if IN_PRODUCT:   # the owner fills the times (runbooks/phase1.md): each row loads or is still reported
            out, errors = live
            # Entries only the product has stay after the template's (CONTRACTS section 25).
            rows = miniyaml.load(os.path.join(s.ROOT, "guardrails.yaml"))["expected"]
            self.assertEqual(len(out) + len(errors), len(rows))
            self.assertTrue(all("expected_by_local is empty" in e for e in errors), errors)
            for name in [r["name"] for r in miniyaml.loads(seed_read("guardrails.yaml"))["expected"]]:
                self.assertTrue(name in [r["name"] for r in out]
                                or any(e.startswith("expected %s: " % name) for e in errors), name)

    def test_utc_rows_still_work_and_both_keys_are_an_error(self):
        text = ("expected:\n  - name: make\n    branch_prefix: claude/make/\n    days: mon-fri\n"
                "    expected_by_utc: \"14:30\"\n"
                "  - name: retro\n    branch_prefix: claude/retro/\n    days: fri\n    expected_by_utc: \"14:30\"\n"
                "    expected_by_local: \"07:30\"\n")
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "g.yaml")
            with open(p, "w") as f:
                f.write(text)
            out, errors = hb.load_expected(p)
        self.assertEqual([r["name"] for r in out], ["make"])
        self.assertEqual(out[0]["expected_by_utc"], "14:30")
        self.assertEqual(len(errors), 1)
        self.assertIn("not both", errors[0])

    def test_bad_rows_are_errors(self):
        text = ("expected:\n  - name: make\n    branch_prefix: main/\n    days: mon-fri\n    expected_by_utc: \"14:30\"\n"
                "  - name: sense\n    branch_prefix: claude/sense/\n    days: someday\n    expected_by_utc: \"14:30\"\n"
                "  - name: retro\n    branch_prefix: claude/retro/\n    days: fri\n    expected_by_utc: \"25:00\"\n")
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "g.yaml")
            with open(p, "w") as f:
                f.write(text)
            out, errors = hb.load_expected(p)
        self.assertEqual(out, [])
        self.assertEqual(len(errors), 3)


class ExpectedItemsTest(unittest.TestCase):
    def test_missing_pr_pages_after_the_deadline(self):
        items, _notes = hb.expected_items(cfg(), rows(), [])
        self.assertEqual([i["title"] for i in items], ["page: missing run make 2026-10-20"])
        self.assertIn("claude/make/2026-10-20/", items[0]["lines"][0])

    def test_no_page_before_expected_by(self):
        items, notes = hb.expected_items(cfg(now="2026-10-20T14:29:00Z"), rows(), [])
        self.assertEqual(items, [])
        self.assertTrue(any("not due before 2026-10-20T14:30:00Z" in n for n in notes))

    def test_a_pr_in_any_state_under_the_prefix_counts(self):
        prs = [s.pr(5, "claude/make/2026-10-20/B-2026w43-01", state="closed")]
        items, _ = hb.expected_items(cfg(), rows(), prs)
        self.assertEqual(items, [])
        # A PR from yesterday's run or another routine does not count.
        prs = [s.pr(5, "claude/make/2026-10-19/B-2026w43-01"), s.pr(6, "claude/sense/2026-10-20/x")]
        items, _ = hb.expected_items(cfg(), rows(), prs)
        self.assertEqual(len(items), 1)

    def test_days_select_the_rows(self):
        monday = cfg(now="2026-10-19T15:47:00Z")
        items, _ = hb.expected_items(monday, rows(), [])
        self.assertEqual(sorted(i["title"] for i in items),
                         ["page: missing run make 2026-10-19", "page: missing run sense 2026-10-19"])
        saturday = cfg(now="2026-10-24T15:47:00Z")
        self.assertEqual(hb.expected_items(saturday, rows(), [])[0], [])


class SlaTest(unittest.TestCase):
    def run_sla(self, prs, statuses=None, pushed=None, now=s.NOW):
        statuses = statuses or {}
        pushed = pushed or {}
        return hb.sla_items(cfg(now=now), prs, lambda h: statuses.get(h, []), lambda h: hb.parse_ts(pushed.get(h)))

    def test_missing_or_pending_over_four_hours_pages(self):
        old = s.pr(12, "claude/make/2026-10-20/B-2026w43-01", created="2026-10-20T10:00:00Z")
        items, _n, errors = self.run_sla([old])
        self.assertEqual(errors, [])
        self.assertEqual([i["title"] for i in items], ["page: control/check SLA PR 12 2026-10-20"])
        pending = [{"context": "control/check", "state": "pending", "created_at": "2026-10-20T10:01:00Z"}]
        items, _n, _e = self.run_sla([old], {old["head"]["sha"]: pending})
        self.assertEqual(len(items), 1)
        self.assertIn("pending", items[0]["lines"][0])

    def test_no_page_when_reported_young_or_freshly_pushed(self):
        old = s.pr(12, "claude/make/2026-10-20/B-2026w43-01", created="2026-10-20T10:00:00Z")
        done = [{"context": "control/check", "state": "success", "created_at": "2026-10-20T12:00:00Z"},
                {"context": "control/check", "state": "pending", "created_at": "2026-10-20T10:01:00Z"}]
        self.assertEqual(self.run_sla([old], {old["head"]["sha"]: done})[0], [])
        failed = [{"context": "control/check", "state": "failure", "created_at": "2026-10-20T12:00:00Z"}]
        self.assertEqual(self.run_sla([old], {old["head"]["sha"]: failed})[0], [])
        young = s.pr(13, "claude/make/2026-10-20/B-2026w43-02", created="2026-10-20T13:00:00Z")
        self.assertEqual(self.run_sla([young])[0], [])
        self.assertEqual(self.run_sla([old], pushed={old["head"]["sha"]: "2026-10-20T14:00:00Z"})[0], [])

    def test_other_contexts_do_not_count_and_owner_prs_are_skipped(self):
        old = s.pr(12, "claude/make/2026-10-20/B-2026w43-01", created="2026-10-20T10:00:00Z")
        other = [{"context": "protected-paths", "state": "success", "created_at": "2026-10-20T10:05:00Z"}]
        self.assertEqual(len(self.run_sla([old], {old["head"]["sha"]: other})[0]), 1)
        owner = s.pr(14, "owner/fix-docs", created="2026-10-20T01:00:00Z", login=s.OWNER)
        into_other = s.pr(15, "claude/make/2026-10-20/x", created="2026-10-20T01:00:00Z", base="claude/plan/x")
        self.assertEqual(self.run_sla([owner, into_other])[0], [])

    def test_a_rerun_on_an_old_pull_request_is_not_late(self):
        # Regression (roadmap F3): a re-check of a PR older than 4 hours paged at once, because
        # the age was taken from the PR's creation, not from the start of the current check.
        old = s.pr(9, "claude/make/2026-10-18/B-2026w43-01", created="2026-10-18T13:17:00Z")
        st = [{"context": "control/check", "state": "pending", "created_at": "2026-10-20T15:40:00Z"},
              {"context": "control/check", "state": "success", "created_at": "2026-10-18T13:30:00Z"},
              {"context": "control/check", "state": "pending", "created_at": "2026-10-18T13:18:00Z"}]
        self.assertEqual(self.run_sla([old], {old["head"]["sha"]: st},
                                      pushed={old["head"]["sha"]: "2026-10-18T13:16:00Z"})[0], [])
        # The same rerun still pending 5 hours later pages, measured from its own start.
        items, _n, _e = self.run_sla([old], {old["head"]["sha"]: st}, now="2026-10-20T20:47:00Z")
        self.assertEqual(len(items), 1)
        self.assertIn("after 2026-10-20T15:40:00Z", items[0]["lines"][0])

    def test_an_error_older_than_four_hours_pages(self):
        # Regression (roadmap F5): an errored check that was never re-run was neither paged nor
        # counted as missed.
        old = s.pr(12, "claude/make/2026-10-20/B-2026w43-01", created="2026-10-20T10:00:00Z")
        st = [{"context": "control/check", "state": "error", "created_at": "2026-10-20T10:05:00Z"},
              {"context": "control/check", "state": "pending", "created_at": "2026-10-20T10:01:00Z"}]
        items, _n, _e = self.run_sla([old], {old["head"]["sha"]: st})
        self.assertEqual(len(items), 1)
        self.assertIn("error", items[0]["lines"][0])
        self.assertIn("after 2026-10-20T10:01:00Z", items[0]["lines"][0])
        self.assertIn("rerun", items[0]["lines"][1])
        young = [{"context": "control/check", "state": "error", "created_at": "2026-10-20T13:05:00Z"},
                 {"context": "control/check", "state": "pending", "created_at": "2026-10-20T13:01:00Z"}]
        self.assertEqual(self.run_sla([old], {old["head"]["sha"]: young})[0], [])

    def test_check_run_start(self):
        f = hb.check_run_start
        self.assertEqual(f([]), ("missing", None))
        st = [{"context": "control/check", "state": "success", "created_at": "2026-10-20T10:00:00Z"}]
        self.assertEqual(f(st), ("success", None))
        st = [{"context": "control/check", "state": "pending", "created_at": "2026-10-20T12:00:00Z"},
              {"context": "control/check", "state": "error", "created_at": "2026-10-20T11:00:00Z"},
              {"context": "control/check", "state": "failure", "created_at": "2026-10-20T10:00:00Z"},
              {"context": "protected-paths", "state": "pending", "created_at": "2026-10-20T13:00:00Z"}]
        self.assertEqual(f(st), ("pending", hb.parse_ts("2026-10-20T11:00:00Z")))

    def test_unreadable_statuses_are_errors_not_pages(self):
        old = s.pr(12, "claude/make/2026-10-20/B-2026w43-01", created="2026-10-20T10:00:00Z")

        def boom(_sha):
            raise gh.GhError(502, "GET", "x", "bad gateway")
        items, _n, errors = hb.sla_items(cfg(), [old], boom, lambda h: None)
        self.assertEqual(items, [])
        self.assertEqual(len(errors), 1)


class CeilingTest(unittest.TestCase):
    def refs(self, n_make, n_dup=0, date=s.DATE):
        out = {"sense": [], "make": [], "retro": [], "smoke": []}
        for i in range(n_make):
            out["make"].append("refs/heads/claude/make/%s/lock" % date)
        for i in range(n_dup):
            out["make"].append("refs/heads/claude/make/%s/duplicate-07%02d" % (date, i))
        out["make"].append("refs/heads/claude/make/%s/B-2026w43-01" % date)
        return out

    def test_counts_locks_and_duplicates_not_item_branches(self):
        c = cfg()
        refs = self.refs(1, 2)
        refs["sense"].append("refs/heads/claude/sense/%s/lock" % s.DATE)
        refs["smoke"].append("refs/heads/claude/smoke/2026-10-19/lock")   # another day
        prs = [s.pr(1, "claude/make/2026-10-20/a", created="2026-10-20T14:00:00Z"),
               s.pr(2, "claude/make/2026-10-20/b", created="2026-10-20T03:00:00Z"),   # the 19th locally
               s.pr(3, "claude/plan/2026-10-20", created="2026-10-20T15:00:00Z", login=s.OWNER)]
        counts = hb.run_counts(c, refs, prs)
        self.assertEqual(counts, {"runs": 4, "locks": 2, "duplicates": 2, "prs": 1, "ceiling": 12, "over": False})

    def test_over_the_ceiling_pages_and_kills_once_per_day(self):
        c = cfg(MKT_DAILY_RUN_CEILING="2")
        counts = hb.run_counts(c, self.refs(1, 2), [])
        self.assertTrue(counts["over"])
        items, kill = hb.ceiling_decision(c, counts, {"runs": {}})
        self.assertEqual([i["title"] for i in items], ["page: daily run ceiling 2026-10-20"])
        self.assertEqual(kill, {"scope": "all", "target": "", "agents": "", "reason": "daily run ceiling"})
        _items, again = hb.ceiling_decision(c, counts, {"runs": {s.DATE: {"ceiling_kill": True}}})
        self.assertIsNone(again)

    def test_page_mode_writes_no_kill_row(self):
        c = cfg(MKT_DAILY_RUN_CEILING="2", MKT_CEILING_ENFORCE="page")
        items, kill = hb.ceiling_decision(c, hb.run_counts(c, self.refs(1, 2), []), {"runs": {}})
        self.assertEqual(len(items), 1)
        self.assertIsNone(kill)

    def test_at_the_ceiling_is_not_over(self):
        c = cfg(MKT_DAILY_RUN_CEILING="3")
        self.assertEqual(hb.ceiling_decision(c, hb.run_counts(c, self.refs(1, 2), []), {}), ([], None))


class PauseTest(unittest.TestCase):
    def test_flip_pages_once(self):
        c = cfg()
        last = hb.parse_ts("2026-10-17T15:46:00Z")   # 72 h and 1 minute ago
        pause, items = hb.pause_decision(c, last, {"pause_72h": False})
        self.assertTrue(pause)
        self.assertEqual([i["title"] for i in items], ["page: 72-hour pause 2026-10-20"])
        pause, items = hb.pause_decision(c, last, {"pause_72h": True})
        self.assertTrue(pause)
        self.assertEqual(items, [])

    def test_recent_action_clears_the_pause_without_a_page(self):
        pause, items = hb.pause_decision(cfg(), hb.parse_ts("2026-10-17T15:48:00Z"), {"pause_72h": True})
        self.assertFalse(pause)
        self.assertEqual(items, [])

    def test_no_known_action_is_a_pause(self):
        pause, items = hb.pause_decision(cfg(), None, {})
        self.assertTrue(pause)
        self.assertEqual(len(items), 1)

    def test_last_action_is_the_newest_including_the_stored_one(self):
        t = [hb.parse_ts("2026-10-18T10:00:00Z"), hb.parse_ts("2026-10-19T09:00:00Z")]
        self.assertEqual(hb.iso(hb.owner_last_action(t, "2026-10-19T08:00:00Z")), "2026-10-19T09:00:00Z")
        self.assertEqual(hb.iso(hb.owner_last_action(t, "2026-10-20T08:00:00Z")), "2026-10-20T08:00:00Z")
        self.assertIsNone(hb.owner_last_action([], ""))


class PagesTest(unittest.TestCase):
    def items(self, n):
        return [{"key": "sla-%d" % i, "title": "page: control/check SLA PR %d 2026-10-20" % i, "priority": 3,
                 "lines": ["x"]} for i in range(10, 10 + n)]

    def test_dedupe_by_title(self):
        its = self.items(2)
        create, dups, deferred = hb.plan_pages(cfg(), its, {its[0]["title"]})
        self.assertEqual([i["title"] for i in create], [its[1]["title"]])
        self.assertEqual([i["title"] for i in dups], [its[0]["title"]])
        self.assertEqual(deferred, [])

    def test_cap_of_five_with_a_summary(self):
        create, _d, deferred = hb.plan_pages(cfg(), self.items(8), set())
        self.assertEqual(len(create), 5)
        self.assertEqual(create[-1]["title"], "page: heartbeat summary 2026-10-20")
        self.assertEqual(len(deferred), 4)
        for d in deferred:
            self.assertIn("- " + d["title"], create[-1]["lines"])
        # With today's summary already open, five plain pages and the rest wait.
        create, _d, deferred = hb.plan_pages(cfg(), self.items(8), {"page: heartbeat summary 2026-10-20"})
        self.assertEqual(len(create), 5)
        self.assertNotIn("summary", create[-1]["title"])
        self.assertEqual(len(deferred), 3)

    def test_priority_order(self):
        its = self.items(1) + [{"key": "ceiling", "title": "page: daily run ceiling 2026-10-20", "priority": 0,
                                "lines": []}]
        create, _d, _r = hb.plan_pages(cfg(), its, set())
        self.assertEqual(create[0]["key"], "ceiling")

    def test_body_mentions_the_owner_and_links_the_run(self):
        body = hb.page_body(cfg(), self.items(1)[0])
        self.assertTrue(body.startswith("@owner-login heartbeat page."))
        self.assertIn("https://github.com/acme/mkt/actions/runs/4242", body)
        self.assertIn("<!-- heartbeat sla-10 2026-10-20 -->", body)
        anon = hb.page_body(cfg(MKT_OWNER_LOGIN=""), self.items(1)[0])
        self.assertNotIn("@", anon)


class StatePatchTest(unittest.TestCase):
    def test_merges_runs_keeps_kill_flag_and_prunes(self):
        state = {"freezes": [], "takedowns": [], "pause_72h": False, "last_owner_action": "2026-10-19T09:00:00Z",
                 "runs": {"2026-10-%02d" % d: {"runs": 1} for d in range(1, 20)}}
        state["runs"][s.DATE] = {"runs": 3, "ceiling_kill": True}
        plan = {"date": s.DATE, "now": s.NOW,
                "runs": {"runs": 4, "locks": 4, "duplicates": 0, "prs": 2, "ceiling": 12, "over": False},
                "owner": {"last_owner_action": "2026-10-18T09:00:00Z", "pause_72h": False}}
        out = hb.state_patch_fn(plan)(state)
        self.assertEqual(out["runs"][s.DATE]["runs"], 4)
        self.assertTrue(out["runs"][s.DATE]["ceiling_kill"])
        self.assertEqual(len(out["runs"]), hb.KEEP_RUN_DATES)
        self.assertNotIn("2026-10-01", out["runs"])
        # The stored action is newer than the one found: it stays.
        self.assertEqual(out["last_owner_action"], "2026-10-19T09:00:00Z")
        self.assertFalse(out["pause_72h"])


if __name__ == "__main__":
    unittest.main()
