"""t1_digest.py: the daily digest issue listing each T1 action with its undo link."""

import datetime
import json
import unittest

from tests.control_lib.fakes import FakeGh
from tests.t1_freeze import support as s

from control import gate_t1, t1_digest  # noqa: E402

R = s.R
NOW = datetime.datetime(2026, 10, 21, 7, 0, 0, tzinfo=datetime.timezone.utc)
HEAD = "a" * 40
ACTIONS = s.layout("ledger/actions.md") + (
    "| 2026-10-20T10:01:00Z | B-2026w43-02 | dryrun:noop | positioning_messaging_specialist | #7 | %s | %s | queued | - |\n"
    "| 2026-10-20T10:02:00Z | B-2026w43-02 | dryrun:noop | positioning_messaging_specialist | #7 | %s | %s | recorded (dryrun:noop) | - |\n"
    % ("m" * 40, "h" * 64, "m" * 40, "h" * 64))


def closed(number, merged_at, base=s.LIVE, head=HEAD):
    pr = s.pr_json(number=number, head_sha=head, base=base, state="closed", merged=bool(merged_at),
                   merged_at=merged_at)
    return pr


def routes(prs, issues=()):
    return [
        {"method": "GET", "path": R + "/pulls", "pages": [list(prs)]},
        {"method": "GET", "path": R + "/pulls/7/files", "pages": [s.pr_files()]},
        {"method": "GET", "path": R + "/pulls/6/files", "pages": [s.pr_files()]},
        {"method": "GET", "path": R + "/pulls/8/files", "pages": [s.pr_files(s.CARD, "drafts/x.md")]},
        {"method": "GET", "path": R + "/commits/%s/statuses" % HEAD,
         "pages": [[s.status("gate/t1", "success", "pass 9/10 by head_pmm #7"), s.status("control/check", "success")]]},
        {"method": "GET", "path": R + "/issues", "pages": [list(issues)]},
        {"method": "POST", "path": R + "/issues", "status": 201, "body": {"number": 90}},
    ]


def store():
    files = {"control-state:control/ledger/actions.md": {"content": ACTIONS, "sha": "a0"}}
    files["%s:%s" % (HEAD, s.CARD)] = {"content": s.card(), "sha": "c1"}
    return files


class DigestTest(unittest.TestCase):
    @staticmethod
    def day(res, date):
        return [d for d in res["days"] if d["title"] == "T1 digest " + date][0]

    def run_digest(self, fake, **kw):
        with s.no_session(MKT_OWNER_LOGIN="owner-login", GITHUB_SERVER_URL="https://github.com"), fake.patched():
            return t1_digest.run(now=NOW, **kw)

    def test_one_issue_with_each_action_and_its_undo_link(self):
        prs = [closed(7, "2026-10-20T10:00:00Z"), closed(6, "2026-10-19T23:59:59Z"), closed(2, "2026-10-21T00:00:00Z"),
               closed(5, None), closed(4, "2026-10-20T11:00:00Z", base="main"),
               closed(3, "2026-10-20T11:00:00Z", base="live/unknown")]
        with FakeGh(routes(prs), store()) as fake:
            res = self.run_digest(fake)
            day = self.day(res, "2026-10-20")
            self.assertEqual((day["actions"], day["created"], day["issue"]), (1, True, 90))
            self.assertEqual(res["created"], 2, "the day before had #6 and no digest yet")
            made = fake.calls_to("POST", R + "/issues")
            self.assertEqual([m["body"]["title"] for m in made], ["T1 digest 2026-10-19", "T1 digest 2026-10-20"])
            body = made[1]["body"]
            self.assertEqual(body["title"], "T1 digest 2026-10-20")
            self.assertEqual(body["assignees"], ["owner-login"])
            self.assertNotIn("labels", body)
            text = body["body"]
            self.assertTrue(text.startswith("@owner-login: the T1 actions merged on 2026-10-20 (UTC)"))
            self.assertIn("| #7 | `dryrun:noop` | `positioning_messaging_specialist` | `B-2026w43-02` | 9/10 | "
                          "2026-10-20T10:00:00Z | recorded (dryrun:noop) | "
                          "[undo-dryrun-noop](https://github.com/acme/mkt/actions/workflows/undo-dryrun-noop.yml)"
                          ": Run workflow, action_id `B-2026w43-02` |", text)
            for other in ("#6", "#5", "#4", "#3", "#2"):
                self.assertNotIn("| %s |" % other, text)

    def test_a_second_run_on_the_same_date_opens_nothing(self):
        prs = [closed(7, "2026-10-20T10:00:00Z")]
        issues = [{"number": 90, "title": "T1 digest 2026-10-20"}]
        with FakeGh(routes(prs, issues), store()) as fake:
            res = self.run_digest(fake)
            day = self.day(res, "2026-10-20")
            self.assertEqual((day["created"], day["existing"]), (False, 90))
            self.assertEqual(fake.calls_to("POST", R + "/issues"), [])

    def test_no_t1_action_opens_nothing(self):
        prs = [closed(8, "2026-10-20T10:00:00Z")]   # merged, but adds no action
        with FakeGh(routes(prs), store()) as fake:
            res = self.run_digest(fake)
            self.assertEqual((self.day(res, "2026-10-20")["actions"], res["created"]), (0, 0))
            self.assertEqual(fake.calls_to("POST", R + "/issues"), [])

    def test_dry_run_opens_nothing(self):
        with FakeGh(routes([closed(7, "2026-10-20T10:00:00Z")]), store()) as fake:
            res = self.run_digest(fake, dry_run=True)
            self.assertEqual((self.day(res, "2026-10-20")["actions"], res["created"]), (1, 0))
            self.assertEqual(fake.calls_to("POST", R + "/issues"), [])

    def test_a_day_whose_runs_all_failed_is_digested_later(self):
        # Regression (F13): every run of 2026-10-21 failed; the first run of 2026-10-22 opens the
        # digest of 2026-10-20 as well as the one of 2026-10-21.
        prs = [closed(7, "2026-10-20T10:00:00Z")]
        issues = [{"number": 80, "title": "T1 digest 2026-10-18"}]
        with FakeGh(routes(prs, issues), store()) as fake:
            with s.no_session(MKT_OWNER_LOGIN="owner-login"), fake.patched():
                res = t1_digest.run(now=NOW + datetime.timedelta(days=1))
            made = [c["body"]["title"] for c in fake.calls_to("POST", R + "/issues")]
            self.assertEqual(made, ["T1 digest 2026-10-20"])
            self.assertEqual(len(res["days"]), t1_digest.LOOKBACK_DAYS)
            self.assertEqual(res["days"][-1]["title"], "T1 digest 2026-10-21")
        # Eight days later the day is out of reach: at most 7 days back.
        with FakeGh(routes(prs), store()) as fake:
            with s.no_session(), fake.patched():
                res = t1_digest.run(now=NOW + datetime.timedelta(days=8))
            self.assertEqual(fake.calls_to("POST", R + "/issues"), [])

    def test_the_score_comes_only_from_the_app_for_this_pull_request(self):
        with s.no_session():
            self.assertEqual(t1_digest._score([s.status("gate/t1", "success", "pass 9/10 by head_pmm #7")], 7), 9)
            self.assertIsNone(t1_digest._score([s.status("gate/t1", "success", "pass 9/10 by head_pmm #7",
                                                         creator=s.BOT)], 7))
            self.assertIsNone(t1_digest._score([s.status("gate/t1", "success", "pass 9/10 by head_pmm #8")], 7))

    def test_helpers(self):
        self.assertEqual(t1_digest.ledger_outcomes(ACTIONS), {"B-2026w43-02": "recorded (dryrun:noop)"})
        self.assertEqual(t1_digest.undo_link("https://github.com/", "acme/mkt", "reddit:wl"),
                         "https://github.com/acme/mkt/actions/workflows/undo-reddit-wl.yml")
        lanes = gate_t1.known_lanes(gate_t1.load_grants())
        start, end = t1_digest.window(datetime.date(2026, 10, 20))
        got = t1_digest.t1_prs([closed(7, "2026-10-20T00:00:00Z"), closed(9, "2026-10-21T00:00:00Z"),
                                closed(8, "2026-10-20T23:59:59Z")], lanes, start, end)
        self.assertEqual([p["number"] for p, _lane in got], [7, 8], "one whole UTC day, [00:00, next 00:00)")
        with self.assertRaises(t1_digest.gate_t1.Refused):
            with s.no_session():
                t1_digest.run(now=NOW, day=datetime.date(2026, 10, 21))
        self.assertEqual(t1_digest.TITLE % "2026-10-20", "T1 digest 2026-10-20")


if __name__ == "__main__":
    unittest.main()
