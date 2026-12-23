"""eng/core/control/eng_heartbeat.py in the installed layout (plan E6): the missed eng-make day and the
daily run ceiling, on the routines' clock (packs/eng/WORKFLOWS.md)."""

import json

from tests.control_lib.fakes import FakeGh
from tests.packs_eng import wf_support as s

TUESDAY = "2026-11-03"          # the pack's make schedule: 17 10 * * 2-4 (Tuesday to Thursday 10:17)
TZ = "Asia/Dubai"               # UTC+4: 10:17 local is 06:17 UTC; the deadline (plus 60) is 07:17 UTC


def ref(name):
    return {"ref": "refs/heads/" + name, "object": {"sha": s.HEAD}}


def routes(refs=None, prs=(), issues=()):
    refs = refs or {}
    out = []
    for routine in ("plan", "make", "fix", "verify"):
        out.append({"method": "GET", "path": s.R + "/git/matching-refs/heads/eng/%s/%s/" % (routine, TUESDAY),
                    "pages": [[ref(n) for n in refs.get(routine, [])]]})
    out.append({"method": "GET", "path": s.R + "/pulls", "body": list(prs)})
    return out + s.page_routes(issues)


class CheckTest(s.InstalledCase):
    def check(self, fake, now, **over):
        env = {"ENG_HEARTBEAT_ENABLED": "true", "ENG_OWNER_LOGIN": s.OWNER, "ENG_TZ": TZ}
        env.update(over)
        p = self.run_script("eng_heartbeat.py", "check", "--now", now, fake=fake, **env)
        return p.returncode, json.loads(p.stdout.splitlines()[0]), p

    def titles(self, fake):
        return [c["body"]["title"] for c in s.posts(fake, s.R + "/issues")]

    def test_a_missed_make_day_pages_after_the_deadline(self):
        with FakeGh(routes()) as fake:
            code, res, p = self.check(fake, "2026-11-03T07:23:00Z")
            titles = self.titles(fake)
        self.assertEqual((code, res["date"], res["make"]), (0, TUESDAY, "missing"), p.stderr)
        self.assertEqual(titles, ["page: eng-make missing 2026-11-03"])

    def test_before_the_deadline_nothing_pages(self):
        with FakeGh(routes()) as fake:
            code, res, _p = self.check(fake, "2026-11-03T07:16:00Z")
            self.assertEqual(self.titles(fake), [])
        self.assertEqual((code, res["make"]), (0, "not-yet"))

    def test_the_grace_variable_moves_the_deadline(self):
        with FakeGh(routes()) as fake:
            self.assertEqual(self.check(fake, "2026-11-03T07:23:00Z", ENG_MAKE_GRACE_MINUTES="120")[1]["make"],
                             "not-yet")

    def test_a_lock_branch_or_a_pull_request_is_a_run(self):
        with FakeGh(routes(refs={"make": ["eng/make/%s/lock" % TUESDAY]})) as fake:
            self.assertEqual(self.check(fake, "2026-11-03T09:00:00Z")[1]["make"], "seen")
            self.assertEqual(self.titles(fake), [])
        pr = {"number": 4, "head": {"ref": "eng/make/%s/E-2026w45-01" % TUESDAY}}
        with FakeGh(routes(prs=[pr])) as fake:
            self.assertEqual(self.check(fake, "2026-11-03T09:00:00Z")[1]["make"], "seen")

    def test_a_day_without_a_make_run_is_quiet(self):
        monday = "2026-11-02T09:00:00Z"
        r = [{"method": "GET", "path": s.R + "/git/matching-refs/heads/eng/%s/2026-11-02/" % x, "pages": [[]]}
             for x in ("plan", "make", "fix", "verify")] + s.page_routes()
        with FakeGh(r) as fake:
            code, res, _p = self.check(fake, monday)
            self.assertEqual(self.titles(fake), [])
        self.assertEqual((code, res["make"]), (0, "not-a-make-day"))

    def test_the_local_date_decides_the_day(self):
        # 21:00 UTC on Monday is 01:00 Tuesday in Dubai: Tuesday's run is not due yet.
        with FakeGh(routes()) as fake:
            code, res, _p = self.check(fake, "2026-11-02T21:00:00Z")
        self.assertEqual((code, res["date"], res["make"]), (0, TUESDAY, "not-yet"))

    def test_the_run_ceiling(self):
        # The branch names the /eng skill and eng/core/lock.sh write: the day's make lock, a one-brief
        # make lock (milestone M1), an item branch (not a run), the plan lock, a failed fix run and a
        # live check report.
        refs = {"make": ["eng/make/%s/lock" % TUESDAY, "eng/make/%s/E-2026w45-01" % TUESDAY,
                         "eng/make/%s/E-2026w45-02-lock" % TUESDAY],
                "plan": ["eng/plan/%s/lock" % TUESDAY, "eng/plan/%s/week" % TUESDAY],
                "fix": ["eng/fix/%s/failed-101700" % TUESDAY],
                "verify": ["eng/verify/%s/run-121500" % TUESDAY]}
        with FakeGh(routes(refs=refs)) as fake:
            code, res, _p = self.check(fake, "2026-11-03T09:00:00Z")
            titles = self.titles(fake)
        self.assertEqual((code, res["runs"]), (0, 5))
        self.assertEqual(titles, ["page: eng daily run ceiling 2026-11-03"])
        with FakeGh(routes(refs=refs)) as fake:
            self.assertEqual(self.check(fake, "2026-11-03T09:00:00Z", ENG_DAILY_RUN_CEILING="5")[1]["runs"], 5)
            self.assertEqual(self.titles(fake), [])

    def test_a_page_opens_once_a_day(self):
        title = "page: eng-make missing 2026-11-03"
        with FakeGh(routes(issues=[s.issue(title, state="closed")])) as fake:
            code, res, _p = self.check(fake, "2026-11-03T09:00:00Z")
            self.assertEqual(self.titles(fake), [])
        self.assertTrue(res["pages"][0]["reused"])

    def test_it_stops_red_without_its_settings(self):
        cases = {
            "switch off": dict(ENG_HEARTBEAT_ENABLED="TRUE"),
            "no owner": dict(ENG_OWNER_LOGIN=None),
            "no zone": dict(ENG_TZ=None),
            "bad zone": dict(ENG_TZ="Mars/Base"),
            "bad grace": dict(ENG_MAKE_GRACE_MINUTES="5"),
            "bad ceiling": dict(ENG_DAILY_RUN_CEILING="many"),
        }
        for name, over in cases.items():
            with self.subTest(case=name), FakeGh(routes()) as fake:
                code, _res, p = self.check(fake, "2026-11-03T09:00:00Z", **over)
                self.assertEqual(code, 1, p.stderr)
                self.assertIn("::error", p.stdout)
                self.assertEqual(fake.calls(), [])

    def test_a_github_error_is_red(self):
        bad = [{"method": "GET", "path": s.R + "/git/matching-refs/heads/eng/plan/%s/" % TUESDAY, "status": 500,
                "body": {"message": "boom"}}]
        with FakeGh(bad) as fake:
            self.assertEqual(self.check(fake, "2026-11-03T09:00:00Z")[0], 2)


class ScheduleTest(s.InstalledCase):
    def test_parse_schedule(self):
        out = self.py(
            "from control import eng_heartbeat as h\n"
            "res = {}\n"
            "for e in ('17 10 * * 2-4', '0 6 * * *', '5 7 * * 0,6', '30 8 * * 7', ''):\n"
            "    v = h.parse_schedule(e)\n"
            "    res[e] = None if v is None else [v[0], v[1], sorted(v[2])]\n"
            "bad = []\n"
            "for e in ('17 10 1 * 2', '*/5 10 * * 2', '17 10 * * MON', '17 25 * * 2', '17 10 * * 5-2'):\n"
            "    try:\n"
            "        h.parse_schedule(e)\n"
            "    except h.ConfigError:\n"
            "        bad.append(e)\n"
            "res['bad'] = bad\n"
            "print(json.dumps(res))")
        self.assertEqual(out["17 10 * * 2-4"], [17, 10, [2, 3, 4]])
        self.assertEqual(out["0 6 * * *"], [0, 6, [0, 1, 2, 3, 4, 5, 6]])
        self.assertEqual(out["5 7 * * 0,6"], [5, 7, [0, 6]])
        self.assertEqual(out["30 8 * * 7"], [30, 8, [0]])
        self.assertIsNone(out[""])
        self.assertEqual(len(out["bad"]), 5)


class AuditTest(s.InstalledCase):
    """(h) The daily owner audit (review finding: plan 6.4 item 5 was built for marketing only, so an admin-bypass
    merge, a direct push to main or an edit of control/kill.yaml on control-state raised no alarm on unplugpdf)."""

    NOW = "2026-11-04T05:41:00Z"   # the audit runs on Wednesday; it covers Sunday 1 to Tuesday 3 November (UTC)

    def routes(self, suites=None, suites_status=200, activity=(), commits=(), issues=()):
        out = [{"method": "GET", "path": s.R + "/rulesets/rule-suites", "pages": [list(suites or [])]}
               if suites_status == 200 else
               {"method": "GET", "path": s.R + "/rulesets/rule-suites", "status": suites_status, "body": {"message": "x"}},
               {"method": "GET", "path": s.R + "/activity", "pages": [list(activity)]},
               {"method": "GET", "path": s.R + "/commits", "pages": [list(commits)]}]
        return out + s.page_routes(issues)

    def audit(self, fake, **over):
        env = {"ENG_OWNER_LOGIN": s.OWNER, "ENG_TZ": None, "ENG_CONTROL_BOT_LOGIN": None}
        env.update(over)
        p = self.run_script("eng_heartbeat.py", "audit", "--now", self.NOW, fake=fake, **env)
        return p.returncode, json.loads(p.stdout.splitlines()[0]), p

    def made(self, fake):
        return [c["body"] for c in s.posts(fake, s.R + "/issues")]

    def test_a_bypass_and_a_kill_file_edit_page_once_a_day(self):
        suites = [{"result": "bypass", "pushed_at": "2026-11-03T12:00:00Z", "actor_name": s.BOT,
                   "ref": "refs/heads/main", "after_sha": s.HEAD}]
        commits = [{"sha": s.BASE, "author": {"login": s.BOT},
                    "commit": {"committer": {"date": "2026-11-03T13:00:00Z"}}}]
        with FakeGh(self.routes(suites, commits=commits)) as fake:
            code, res, p = self.audit(fake)
            made = self.made(fake)
        self.assertEqual(code, 0, p.stderr)
        self.assertEqual([m["title"] for m in made], ["page: bypasses and control-state commits 2026-11-03"])
        body = made[0]["body"]
        self.assertIn("- `%s` at 2026-11-03T12:00:00Z (UTC) on `refs/heads/main`, commit `%s`" % (s.BOT, s.HEAD), body)
        self.assertIn("- `%s` by `%s` at 2026-11-03T13:00:00Z (UTC)" % (s.BASE, s.BOT), body)
        self.assertEqual(made[0]["assignees"], [s.OWNER])
        self.assertEqual(res["days"], ["2026-11-01", "2026-11-02", "2026-11-03"])

    def test_a_day_with_its_page_is_not_paged_again(self):
        suites = [{"result": "bypass", "pushed_at": "2026-11-03T12:00:00Z", "actor_name": s.BOT}]
        issues = [s.issue("page: bypasses and control-state commits 2026-11-03")]
        with FakeGh(self.routes(suites, issues=issues)) as fake:
            code, res, _p = self.audit(fake)
            self.assertEqual(self.made(fake), [])
        self.assertEqual(code, 0)

    def test_when_github_refuses_the_bypasses_the_pushes_to_main_stand_in(self):
        activity = [{"activity_type": "force_push", "ref": "refs/heads/main", "timestamp": "2026-11-02T08:00:00Z",
                     "actor": {"login": s.BOT}, "after": s.HEAD}]
        with FakeGh(self.routes(suites_status=403, activity=activity)) as fake:
            code, res, _p = self.audit(fake)
            made = self.made(fake)
        self.assertEqual(code, 0)
        self.assertEqual([m["title"] for m in made], ["page: bypasses and control-state commits 2026-11-02"])
        self.assertIn("GitHub refused to list them to this workflow's token (HTTP 403)", made[0]["body"])
        self.assertIn("force push at 2026-11-02T08:00:00Z", made[0]["body"])

    def test_the_apps_own_writes_are_counted_not_listed(self):
        commits = [{"sha": s.BASE, "author": {"login": "eng-control[bot]"},
                    "commit": {"committer": {"date": "2026-11-03T13:00:00Z"}}}]
        with FakeGh(self.routes(commits=commits)) as fake:
            code, res, _p = self.audit(fake, ENG_CONTROL_BOT_LOGIN="eng-control")
            self.assertEqual(self.made(fake), [])
        self.assertIn("2026-11-03: nothing to confirm", res["notes"])

    def test_unreadable_lists_page_and_end_red(self):
        routes = self.routes(suites_status=500)
        routes[2] = {"method": "GET", "path": s.R + "/commits", "status": 502, "body": {"message": "x"}}
        with FakeGh(routes) as fake:
            code, res, _p = self.audit(fake)
            made = self.made(fake)
        self.assertEqual(code, 2)
        self.assertEqual(len(made), 3, "every day has a list that could not be read")

    def test_no_owner_login_cannot_run(self):
        with FakeGh(self.routes()) as fake:
            code, _res, p = self.audit(fake, ENG_OWNER_LOGIN=None)
        self.assertEqual(code, 1)
        self.assertIn("::error", p.stdout)
