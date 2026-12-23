"""eng/core/control/owner_label.py in the installed layout: the workflow eng-owner-ok records owner-ok
and eng-overturned only for the owner, on the event's head commit, takes a record back when the label
is removed or another account adds it, and eng-paths and privacy-guard wait for that record
(packs/eng/WORKFLOWS.md)."""

import json

from tests.control_lib.fakes import FakeGh
from tests.packs_eng import wf_support as s

N = 7


def routes(statuses=(), issues=()):
    return [
        {"method": "POST", "path": s.R + "/statuses/" + s.HEAD, "status": 201, "body": {"id": 1}},
        {"method": "DELETE", "path": s.R + "/issues/%d/labels/owner-ok" % N, "status": 200, "body": []},
        {"method": "DELETE", "path": s.R + "/issues/%d/labels/eng-overturned" % N, "status": 404,
         "body": {"message": "Label does not exist"}},
        {"method": "GET", "path": s.R + "/commits/%s/statuses" % s.HEAD, "pages": [list(statuses)]},
    ] + s.page_routes(issues)


class RecordTest(s.InstalledCase):
    def record(self, fake, **over):
        env = {"EVENT_ACTION": "labeled", "EVENT_LABEL": "owner-ok", "EVENT_SENDER": s.OWNER, "HEAD_SHA": s.HEAD,
               "HEAD_REPO": s.SLUG, "PR_NUMBER": str(N), "ENG_OWNER_LOGIN": s.OWNER,
               "GITHUB_RUN_ID": "99", "GITHUB_SERVER_URL": "https://github.com", "GITHUB_RUN_ATTEMPT": "1",
               "GITHUB_TRIGGERING_ACTOR": s.OWNER}
        env.update(over)
        p = self.run_script("owner_label.py", "record", fake=fake, **env)
        return p.returncode, json.loads(p.stdout.splitlines()[0]), p

    def test_the_owner_label_is_recorded_on_the_event_head(self):
        for label, context in (("owner-ok", "eng/owner-ok"), ("eng-overturned", "eng/overturned")):
            with self.subTest(label=label), FakeGh(routes()) as fake:
                code, res, p = self.record(fake, EVENT_LABEL=label, EVENT_SENDER="Owner-Login")
                posted = s.statuses_posted(fake)
                self.assertEqual(code, 0, p.stderr)
                self.assertEqual(res["result"], "record")
                self.assertEqual(posted, [{"state": "success", "context": context,
                                           "description": "%s by owner-login for this head commit only" % label,
                                           "target_url": "https://github.com/acme/mkt/actions/runs/99"}])
                self.assertEqual(fake.calls_to("POST", s.R + "/issues"), [])

    def test_another_account_gets_a_failure_and_a_page(self):
        with FakeGh(routes()) as fake:
            code, res, p = self.record(fake, EVENT_SENDER=s.BOT)
            posted = s.statuses_posted(fake)
            deletes = fake.calls_to("DELETE", s.R + "/issues/%d/labels/owner-ok" % N)
            pages = s.posts(fake, s.R + "/issues")
        self.assertEqual(code, 0, p.stderr)
        self.assertEqual((res["result"], res["label_removed"]), ("refused", True))
        # The failure takes back an earlier record of the owner on this head: only the newest status counts.
        self.assertEqual([(x["state"], x["context"]) for x in posted], [("failure", "eng/owner-ok")])
        self.assertEqual(posted[0]["description"], "owner-ok added by someone other than you; it does not count")
        self.assertEqual(len(deletes), 1)
        self.assertEqual(pages[0]["body"]["title"], "page: owner-ok added by someone other than you on PR #7")
        self.assertEqual(pages[0]["body"]["assignees"], [s.OWNER])
        self.assertIn("`%s`" % s.BOT, pages[0]["body"]["body"])

    def test_an_open_page_is_reused(self):
        title = "page: owner-ok added by someone other than you on PR #7"
        with FakeGh(routes(issues=[s.issue(title)])) as fake:
            code, res, _p = self.record(fake, EVENT_SENDER=s.BOT)
            self.assertEqual(s.posts(fake, s.R + "/issues"), [])
        self.assertEqual((code, res["page"]["reused"]), (0, True))

    def test_no_owner_variable_records_nothing_and_is_red(self):
        with FakeGh(routes()) as fake:
            code, res, p = self.record(fake, ENG_OWNER_LOGIN=None)
            self.assertEqual(s.statuses_posted(fake), [])
            pages = s.posts(fake, s.R + "/issues")
        self.assertEqual((code, res["result"], res["label_removed"]), (1, "cannot-run", True))
        self.assertEqual(pages[0]["body"]["title"], "page: eng-owner-ok cannot run: ENG_OWNER_LOGIN is not set")
        self.assertIn("::error", p.stdout)

    def test_a_removed_label_takes_the_record_back(self):
        for label, context in (("owner-ok", "eng/owner-ok"), ("eng-overturned", "eng/overturned")):
            for sender in (s.OWNER, s.BOT):
                with self.subTest(label=label, sender=sender), FakeGh(routes()) as fake:
                    code, res, p = self.record(fake, EVENT_ACTION="unlabeled", EVENT_LABEL=label, EVENT_SENDER=sender)
                    posted = s.statuses_posted(fake)
                    self.assertEqual(fake.calls_to("DELETE", s.R + "/issues/"), [])
                    self.assertEqual(s.posts(fake, s.R + "/issues"), [])
                self.assertEqual((code, res["result"]), (0, "revoke"), p.stderr)
                self.assertEqual([(x["state"], x["context"], x["description"]) for x in posted],
                                 [("failure", context, "%s removed; it does not count" % label)])

    def test_a_removal_that_cannot_post_is_red(self):
        bad = [{"method": "POST", "path": s.R + "/statuses/" + s.HEAD, "status": 500, "body": {"message": "boom"}}]
        with FakeGh(bad) as fake:
            code, res, _p = self.record(fake, EVENT_ACTION="unlabeled")
        self.assertEqual((code, res["result"], res["status_posted"]), (2, "revoke", False))

    def test_events_that_record_nothing(self):
        cases = {
            "another label": dict(EVENT_LABEL="T2"),
            "another label removed": dict(EVENT_ACTION="unlabeled", EVENT_LABEL="T2"),
            "another action": dict(EVENT_ACTION="synchronize"),
            "a fork": dict(HEAD_REPO="someone/fork"),
            "a bad head": dict(HEAD_SHA="abc"),
        }
        for name, over in cases.items():
            with self.subTest(case=name), FakeGh(routes()) as fake:
                code, res, p = self.record(fake, **over)
                self.assertEqual(code, 0, p.stderr)
                self.assertIn(res["result"], ("skip", "invalid"))
                self.assertEqual(fake.calls(), [])


class WaitTest(s.InstalledCase):
    def wait(self, fake, **over):
        env = {"EVENT_ACTION": "labeled", "EVENT_LABEL": "owner-ok", "HEAD_SHA": s.HEAD}
        env.update(over)
        return self.run_script("owner_label.py", "wait", "--timeout", "2", "--interval", "1", fake=fake, **env)

    def test_found(self):
        st = [s.status("success", "eng/owner-ok", "owner-ok by owner-login for this head commit only")]
        with FakeGh(routes(statuses=st)) as fake:
            p = self.wait(fake)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("found", p.stdout)

    def test_a_record_by_another_creator_does_not_count(self):
        st = [s.status("success", "eng/owner-ok", creator=s.BOT)]
        with FakeGh(routes(statuses=st)) as fake:
            p = self.wait(fake)
            reads = fake.calls_to("GET", s.R + "/commits/")
        self.assertEqual(p.returncode, 0)
        self.assertIn("timed-out", p.stdout)
        self.assertGreaterEqual(len(reads), 2)

    def test_other_events_do_not_wait(self):
        with FakeGh(routes()) as fake:
            p = self.wait(fake, EVENT_ACTION="synchronize")
            self.assertEqual(fake.calls(), [])
        self.assertIn("not-needed", p.stdout)
        with FakeGh(routes()) as fake:
            p = self.wait(fake, EVENT_LABEL="eng-overturned")
            self.assertEqual(fake.calls(), [])

    def test_an_unreadable_status_list_never_fails_the_job(self):
        bad = [{"method": "GET", "path": s.R + "/commits/%s/statuses" % s.HEAD, "status": 500,
                "body": {"message": "boom"}}]
        with FakeGh(bad) as fake:
            p = self.wait(fake)
        self.assertEqual(p.returncode, 0)
        self.assertIn("unreadable", p.stdout)


class RerunRecordTest(s.InstalledCase):
    """Review finding: a re-run of eng-owner-ok replays your old labeled event and posts the success record again."""

    record = RecordTest.record

    def test_a_rerun_by_another_account_records_nothing(self):
        with FakeGh(routes()) as fake:
            code, res, _p = self.record(fake, GITHUB_RUN_ATTEMPT="2", GITHUB_TRIGGERING_ACTOR=s.BOT)
            self.assertEqual((code, res["result"], res["status_posted"]), (0, "rerun", False))
            self.assertEqual(s.statuses_posted(fake), [])

    def test_a_rerun_that_you_start_records(self):
        with FakeGh(routes()) as fake:
            code, res, _p = self.record(fake, GITHUB_RUN_ATTEMPT="3", GITHUB_TRIGGERING_ACTOR=s.OWNER)
            self.assertEqual((code, res["result"], res["status_posted"]), (0, "record", True))

    def test_a_rerun_still_takes_a_record_back(self):
        with FakeGh(routes()) as fake:
            code, res, _p = self.record(fake, EVENT_ACTION="unlabeled", GITHUB_RUN_ATTEMPT="2",
                                        GITHUB_TRIGGERING_ACTOR=s.BOT)
            self.assertEqual((code, res["result"]), (0, "revoke"))
            self.assertEqual([b["state"] for b in s.statuses_posted(fake)], ["failure"])
