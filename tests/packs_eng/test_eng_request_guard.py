"""eng/core/control/request_guard.py in the installed layout (decision Y30): a change to an
eng-request issue by anyone but the owner removes the label and pages.

The guard decides on the event, never on the issue as it is when the job starts (review finding: the
machine account removed the label before the job read the issue, and no page opened)."""

import json

from tests.control_lib.fakes import FakeGh
from tests.packs_eng import wf_support as s

N = 31


def edits(*logins):
    nodes = [{"editor": {"login": x} if x else None} for x in logins]
    return {"data": {"repository": {"issue": {"userContentEdits": {"totalCount": len(nodes), "nodes": nodes}}}}}


def routes(history=None, issues=(), graphql_status=200, delete_status=200):
    out = [
        {"method": "DELETE", "path": s.R + "/issues/%d/labels/eng-request" % N, "status": delete_status,
         "body": [] if delete_status == 200 else {"message": "Label does not exist"}},
        {"method": "POST", "path": "graphql", "status": graphql_status,
         "body": edits(s.OWNER) if history is None else history},
    ]
    return out + s.page_routes(issues)


class GuardTest(s.InstalledCase):
    def guard(self, fake, **over):
        env = {"EVENT_NAME": "issues", "EVENT_ACTION": "edited", "EVENT_SENDER": s.OWNER, "ISSUE_NUMBER": str(N),
               "ISSUE_AUTHOR": s.OWNER, "ISSUE_LABELS": '["eng-request"]', "EVENT_LABEL": "",
               "IS_PULL_REQUEST": "false", "ENG_OWNER_LOGIN": s.OWNER}
        env.update(over)
        p = self.run_script("request_guard.py", fake=fake, **env)
        return p.returncode, json.loads(p.stdout.splitlines()[0]), p

    def test_your_own_changes_pass(self):
        for action in ("opened", "edited", "labeled", "reopened"):
            with self.subTest(action=action), FakeGh(routes()) as fake:
                code, res, p = self.guard(fake, EVENT_ACTION=action)
                self.assertEqual((code, res["result"]), (0, "ok"), p.stderr)
                self.assertEqual(fake.calls_to("DELETE", s.R), [])
                self.assertEqual(s.posts(fake, s.R + "/issues"), [])

    def test_an_edit_by_the_machine_removes_the_label_and_pages(self):
        with FakeGh(routes()) as fake:
            code, res, p = self.guard(fake, EVENT_SENDER=s.BOT)
            deletes = fake.calls_to("DELETE", s.R + "/issues/%d/labels/eng-request" % N)
            made = s.posts(fake, s.R + "/issues")
        self.assertEqual((code, res["result"], res["label_removed"]), (0, "removed", True), p.stderr)
        self.assertEqual(len(deletes), 1)
        page = made[0]["body"]
        self.assertEqual(page["title"], "page: eng-request #31 changed by someone other than you")
        self.assertEqual(page["assignees"], [s.OWNER])
        self.assertIn("`%s`" % s.BOT, page["body"])

    def test_probe_the_label_removed_before_the_job_still_pages(self):
        # The event still lists the label; the label is gone by the time the job runs (DELETE answers 404).
        with FakeGh(routes(delete_status=404)) as fake:
            code, res, p = self.guard(fake, EVENT_SENDER=s.BOT)
            made = s.posts(fake, s.R + "/issues")
        self.assertEqual((code, res["result"], res["label_removed"]), (0, "removed", False), p.stderr)
        self.assertEqual(len(made), 1)

    def test_an_issue_you_did_not_open_loses_the_label(self):
        with FakeGh(routes()) as fake:
            code, res, _p = self.guard(fake, EVENT_ACTION="labeled", EVENT_LABEL="eng-request", ISSUE_AUTHOR=s.BOT,
                                       ISSUE_LABELS='["eng-request"]')
            made = s.posts(fake, s.R + "/issues")
        self.assertEqual((code, res["result"]), (0, "removed"))
        self.assertIn("opened by `%s`" % s.BOT, made[0]["body"]["body"])

    def test_an_edit_of_the_text_by_another_account_is_found_in_the_history(self):
        # Your own later event (your label) runs, and the history shows the machine account's earlier edit.
        with FakeGh(routes(history=edits(s.OWNER, s.BOT, s.OWNER))) as fake:
            code, res, _p = self.guard(fake, EVENT_ACTION="labeled", EVENT_LABEL="eng-request")
            made = s.posts(fake, s.R + "/issues")
            query = [c for c in fake.calls() if c.get("path") == "graphql"]
        self.assertEqual((code, res["result"]), (0, "removed"))
        self.assertIn("edited by `%s`" % s.BOT, made[0]["body"]["body"])
        self.assertIn("userContentEdits", query[0]["body"]["query"])
        self.assertEqual(query[0]["body"]["variables"], {"owner": "acme", "name": "mkt", "number": N})

    def test_an_unreadable_history_fails_closed(self):
        too_long = edits(s.OWNER)
        too_long["data"]["repository"]["issue"]["userContentEdits"]["totalCount"] = 101
        for name, fake_routes in {"error": routes(graphql_status=502), "too long": routes(history=too_long),
                                  "a deleted editor": routes(history=edits(s.OWNER, None))}.items():
            with self.subTest(case=name), FakeGh(fake_routes) as fake:
                code, res, _p = self.guard(fake)
                self.assertEqual(res["result"], "removed")

    def test_a_removal_by_another_account_pages(self):
        with FakeGh(routes()) as fake:
            code, res, p = self.guard(fake, EVENT_ACTION="unlabeled", EVENT_LABEL="eng-request", EVENT_SENDER=s.BOT,
                                      ISSUE_LABELS="[]")
            made = s.posts(fake, s.R + "/issues")
        self.assertEqual((code, res["result"]), (0, "paged"), p.stderr)
        self.assertIn("removed the label", made[0]["body"]["body"])
        self.assertEqual(fake.calls_to("DELETE", s.R), [])
        with FakeGh(routes()) as fake:
            self.assertEqual(self.guard(fake, EVENT_ACTION="unlabeled", EVENT_LABEL="eng-request",
                                        ISSUE_LABELS="[]")[1]["result"], "ok")

    def test_label_events(self):
        cases = {
            ("edited", s.OWNER, "eng-request", ""): "paged",
            ("edited", s.BOT, "eng-req", "eng-request"): "paged",
            ("deleted", s.OWNER, "eng-request", ""): "paged",
            ("created", s.BOT, "eng-request", ""): "paged",
            ("created", s.OWNER, "eng-request", ""): "ok",
            ("edited", s.BOT, "T2", ""): "skip",
        }
        for (action, sender, name, old), want in cases.items():
            with self.subTest(action=action, sender=sender, name=name), FakeGh(routes()) as fake:
                code, res, _p = self.guard(fake, EVENT_NAME="label", EVENT_ACTION=action, EVENT_SENDER=sender,
                                           EVENT_LABEL=name, LABEL_OLD_NAME=old, ISSUE_NUMBER="1")
                self.assertEqual((code, res["result"]), (0, want))
                made = s.posts(fake, s.R + "/issues")
                self.assertEqual(len(made), 1 if want == "paged" else 0)
                if made:
                    self.assertEqual(made[0]["body"]["title"], "page: the label eng-request was %s" % action)

    def test_nothing_to_do(self):
        with FakeGh(routes()) as fake:
            self.assertEqual(self.guard(fake, EVENT_SENDER=s.BOT, ISSUE_LABELS='["T2"]')[1]["result"], "not-labeled")
            self.assertEqual(self.guard(fake, EVENT_SENDER=s.BOT, IS_PULL_REQUEST="true")[1]["result"], "skip")
            self.assertEqual(self.guard(fake, EVENT_ACTION="closed", EVENT_SENDER=s.BOT)[1]["result"], "skip")
            self.assertEqual(self.guard(fake, EVENT_ACTION="unlabeled", EVENT_LABEL="T2",
                                        EVENT_SENDER=s.BOT)[1]["result"], "skip")
            self.assertEqual(fake.calls(), [])

    def test_no_owner_variable_fails_closed(self):
        with FakeGh(routes()) as fake:
            code, res, p = self.guard(fake, ENG_OWNER_LOGIN=None)
            deletes = fake.calls_to("DELETE", s.R + "/issues/%d/labels/eng-request" % N)
            made = s.posts(fake, s.R + "/issues")
        self.assertEqual((code, res["result"]), (1, "cannot-run"))
        self.assertEqual(len(deletes), 1)
        self.assertEqual(made[0]["body"]["title"], "page: eng-request-guard cannot run: ENG_OWNER_LOGIN is not set")
        self.assertIn("::error", p.stdout)


if __name__ == "__main__":
    import unittest
    unittest.main()
