"""lower.py failed: the page of the heartbeat's lower-failed job, in process and as the workflow step
runs it (a subprocess, the fake gh, env only)."""

import datetime
import json
import subprocess
import unittest

from tests.control_lib.fakes import FakeGh
from tests.lower_job import support as ls
from tests.pii_ids import support as ps

from control import lower  # noqa: E402

R = "repos/%s" % FakeGh.SLUG
NOW = datetime.datetime(2026, 10, 19, 23, 30, tzinfo=datetime.timezone.utc)
LANES = json.dumps([lower.lane_entry(ls.DRYRUN), lower.lane_entry(ls.SPEND)])
PAUSES = json.dumps([ls.pause_entry(target="dryrun-test-1", mode="dry-run", rows=("g03",)),
                     ls.pause_entry(lane=ls.SPEND, target=ps.CAMPAIGN, mode="live", rows=("g02", "g03"))])


def routes(open_issues=()):
    return [{"method": "GET", "path": R + "/issues", "pages": [list(open_issues)]},
            {"method": "POST", "path": R + "/issues", "responses": [{"status": 201, "body": {"number": 900 + i}}
                                                                   for i in range(5)]}]


def env(**extra):
    e = {"LOWER_LANES": LANES, "LOWER_PAUSES": PAUSES, "LOWER_RESULT": "failure", "MKT_OWNER_LOGIN": "owner-login",
         "MKT_TZ": "UTC", "GITHUB_REPOSITORY": FakeGh.SLUG, "GITHUB_RUN_ID": "4242"}
    e.update(extra)
    return dict((k, v) for k, v in e.items() if v is not None)


def posts(fake):
    return [c for c in fake.calls() if c["method"] == "POST" and c["path"] == R + "/issues"]


class FailedPageTest(unittest.TestCase):
    def run_failed(self, fake, **extra):
        with fake.patched():
            return lower.run_failed(env(**extra), now=NOW)

    def test_a_failed_lower_job_pages_every_planned_pause(self):
        with FakeGh(routes(), {}) as fake:
            res, code = self.run_failed(fake)
            made = posts(fake)
        self.assertEqual(code, 0, res)
        self.assertEqual(res["lanes"], [ls.DRYRUN, ls.SPEND])
        self.assertEqual(len(made), 1)
        body = made[0]["body"]
        self.assertEqual(body["title"], "page: lower job did not finish for dryrun:noop, meta-ads-api:spend 2026-10-19")
        self.assertEqual(body["labels"], ["page"])
        self.assertEqual(body["assignees"], ["owner-login"])
        text = body["body"]
        self.assertTrue(text.startswith("@owner-login "))
        self.assertIn("ended `failure`", text)
        self.assertIn("- `dryrun-test-1` on `dryrun:noop`, guardrail g03, dry-run plan (the drill lane: nothing live "
                      "to pause)", text)
        # The campaign id is written verbatim although it passes the card number check (finding L1).
        self.assertIn("- `%s` on `meta-ads-api:spend`, guardrail g02,g03, live plan" % ps.CAMPAIGN, text)
        self.assertIn("Pause each campaign above by hand", text)
        self.assertIn("The guardrail trigger stays fired", text)
        self.assertIn("`lane-dryrun-noop`, `lane-meta-ads-api-spend`", text)
        self.assertIn("`MKT_LANE_META_ADS_API_SPEND_KEY`", text)
        self.assertIn("Run: https://github.com/%s/actions/runs/4242" % FakeGh.SLUG, text)
        self.assertIn(lower.FAILED_MARKER, text)

    def test_every_result_but_success_pages(self):
        for result in ("failure", "cancelled", "skipped", "", "nonsense"):
            with self.subTest(result=result), FakeGh(routes(), {}) as fake:
                res, code = self.run_failed(fake, LOWER_RESULT=result)
                self.assertEqual((code, len(posts(fake))), (0, 1))
                self.assertIn("ended `%s`" % (result if result in lower.JOB_RESULTS else "unknown"),
                              posts(fake)[0]["body"]["body"])
        with FakeGh(routes(), {}) as fake:
            res, code = self.run_failed(fake, LOWER_RESULT="success")
            self.assertEqual((code, posts(fake), fake.calls()), (0, [], []))
        self.assertIn("nothing to page", res["notes"][0])

    def test_one_page_per_title_while_it_is_open(self):
        title = "page: lower job did not finish for dryrun:noop, meta-ads-api:spend 2026-10-19"
        with FakeGh(routes([{"number": 77, "title": title, "state": "open"}]), {}) as fake:
            res, code = self.run_failed(fake)
            self.assertEqual(posts(fake), [])
        self.assertEqual((code, res["page"]["number"], res["page"]["reused"]), (0, 77, True))

    def test_the_date_is_the_run_date_in_mkt_tz(self):
        with FakeGh(routes(), {}) as fake:
            self.run_failed(fake, MKT_TZ="Asia/Tokyo")
            self.assertTrue(posts(fake)[0]["body"]["title"].endswith(" 2026-10-20"))
        with FakeGh(routes(), {}) as fake:
            res, code = self.run_failed(fake, MKT_TZ="Not/AZone")
            self.assertEqual(code, 0)
            self.assertTrue(posts(fake)[0]["body"]["title"].endswith(" 2026-10-19"), "UTC with a bad zone")
            self.assertIn("MKT_TZ", posts(fake)[0]["body"]["body"])

    def test_unreadable_inputs_still_page(self):
        cases = [({"LOWER_LANES": "not json"}, "page: lower job did not finish for dryrun:noop, meta-ads-api:spend"),
                 ({"LOWER_LANES": None, "LOWER_PAUSES": None}, "page: lower job did not finish for the planned lanes"),
                 ({"LOWER_PAUSES": "[{\"lane\": \"x y\"}]"}, "page: lower job did not finish for dryrun:noop, "
                                                             "meta-ads-api:spend")]
        for extra, title in cases:
            with self.subTest(extra=extra), FakeGh(routes(), {}) as fake:
                res, code = self.run_failed(fake, **extra)
                self.assertEqual(code, 0)
                self.assertTrue(posts(fake)[0]["body"]["title"].startswith(title))
        self.assertIn("a planned pause names no valid lane and target", res["errors"])

    def test_many_lanes_are_counted_in_the_title(self):
        lanes = json.dumps([{"id": "lane-%02d-with-a-long-name:spend" % i} for i in range(6)])
        title, _lines, _ids = lower.failed_page(lower.parse_lanes(lanes)[0], [], "failure", "2026-10-19")
        self.assertEqual(title, "page: lower job did not finish for 6 lanes 2026-10-19")

    def test_a_page_that_cannot_open_is_exit_2(self):
        with FakeGh([{"method": "GET", "path": R + "/issues", "status": 500, "body": {}}], {}) as fake:
            res, code = self.run_failed(fake)
        self.assertEqual(code, 2)
        self.assertIn("page not opened", res["errors"][-1])


class FailedCliTest(unittest.TestCase):
    def cli(self, fake, **extra):
        e = ls.clean_env(**fake.vars())
        e.update(env(**extra))
        return subprocess.run(["python3", ls.LOWER, "failed"], env=e, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True)

    def test_the_step_opens_the_page(self):
        with FakeGh(routes(), {}) as fake:
            p = self.cli(fake)
            made = posts(fake)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(len(made), 1)
        self.assertTrue(made[0]["body"]["title"].startswith("page: lower job did not finish for dryrun:noop"))
        out = json.loads(p.stdout)
        self.assertEqual((out["result"], out["lanes"]), ("failure", [ls.DRYRUN, ls.SPEND]))

    def test_refuses_in_a_session(self):
        for k in ("ROLE", "CLAUDECODE", "CLAUDE_CODE_REMOTE"):
            with self.subTest(var=k), FakeGh(routes(), {}) as fake:
                p = self.cli(fake, **{k: "1"})
                self.assertEqual(p.returncode, 1)
                self.assertEqual(fake.calls(), [])


if __name__ == "__main__":
    unittest.main()
