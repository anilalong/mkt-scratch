""".github/workflows/merge-audit.yml: its shape (one no-model job, no secret, no environment, no App
token, GITHUB_TOKEN with issues write, main checked out, the event's number through env only), its
`if` as GitHub decides it (merged only, whatever MKT_CONTROL_ENABLED says), and the whole file under
the local Actions stand-in against the fake gh."""

import shutil
import tempfile
import unittest

from tests.checks.test_checks_workflows import load, walk
from tests.control_lib.fakes import FakeGh
from tests.integration import actions_runner as ar
from tests.integration.test_integration_control_flow import Origin
from tests.merge_audit import support as s

STEP_ENV = {"GH_TOKEN": "${{ github.token }}", "PR_NUMBER": "${{ github.event.pull_request.number }}",
            "MKT_BOT_LOGIN": "${{ vars.MKT_BOT_LOGIN }}", "MKT_OWNER_LOGIN": "${{ vars.MKT_OWNER_LOGIN }}",
            # Rule 4 leaves out the weekly scorecard only when the control App wrote it.
            "MKT_CONTROL_BOT_LOGIN": "${{ vars.MKT_CONTROL_BOT_LOGIN }}"}


def doc():
    with open(s.WORKFLOW, encoding="utf-8") as f:
        return load(f.read())


def text():
    with open(s.WORKFLOW, encoding="utf-8") as f:
        return f.read()


class StructureTest(unittest.TestCase):
    def test_trigger_and_top_level(self):
        wf = doc()
        self.assertEqual(wf["name"], "merge-audit")
        self.assertEqual(wf["on"], {"pull_request_target": {"branches": ["main"], "types": ["closed"]}})
        self.assertEqual(wf["permissions"], {})
        self.assertNotIn("concurrency", wf, "a cancelled pending run would be a merge nobody audited")
        self.assertEqual(list(wf["jobs"]), ["audit"])

    def test_the_job(self):
        job = doc()["jobs"]["audit"]
        self.assertEqual(job["name"], "audit")
        self.assertEqual(job["if"], "github.event.pull_request.merged == true")
        self.assertEqual(job["timeout-minutes"], "5")
        self.assertEqual(job["permissions"], {"contents": "read", "pull-requests": "read", "issues": "write",
                                              "checks": "read", "statuses": "read"})
        for key in ("environment", "needs", "strategy", "concurrency", "env", "outputs"):
            self.assertNotIn(key, job)
        st = job["steps"]
        self.assertEqual(len(st), 2)
        self.assertEqual(st[0]["uses"], "actions/checkout@v4")
        self.assertEqual(st[0]["with"], {"ref": "main", "persist-credentials": "false"})
        self.assertEqual(st[1]["run"], 'python3 scripts/control/merge_audit.py --pr "$PR_NUMBER"')
        self.assertEqual(st[1]["env"], STEP_ENV)
        self.assertNotIn("if", st[1])
        self.assertNotIn("continue-on-error", st[1])

    def test_not_gated_no_secret_no_model_no_app_token(self):
        raw = text().split("\nname: merge-audit", 1)[1]
        for word in ("MKT_CONTROL_ENABLED", "switch.py", "secrets", "create-github-app-token", "control-model",
                     "ANTHROPIC", "environment:", "require-var"):
            with self.subTest(word=word):
                self.assertNotIn(word, raw)
        for _path, node in walk(doc()):
            if isinstance(node, str) and "${{" in node:
                self.assertNotRegex(node, r"pull_request\.(title|body|head\.ref|head\.label|labels)|head_ref")


class GatingTest(unittest.TestCase):
    """The job's if, as GitHub decides it before a runner starts."""

    def decide(self, merged, variables):
        job = doc()["jobs"]["audit"]
        ctx = {"github": {"event_name": "pull_request_target", "ref": "refs/heads/main",
                          "event": {"action": "closed", "pull_request": {"number": s.N, "merged": merged}}},
               "inputs": {}, "vars": ar._Defaulting(variables), "secrets": {}, "steps": {}, "needs": {}}
        return ar.condition(job["if"], ctx, lambda kind: kind == "success")

    def test_every_merge_starts_the_job_whatever_the_switch(self):
        for variables in ({}, {"MKT_CONTROL_ENABLED": "true"}, {"MKT_CONTROL_ENABLED": "false"},
                          {"MKT_BOT_LOGIN": ""}, {"MKT_CONTROL_ENABLED": "TRUE", "MKT_BOT_LOGIN": s.BOT}):
            with self.subTest(variables=variables):
                self.assertTrue(self.decide(True, variables))
                self.assertFalse(self.decide(False, variables), "closed without a merge: nothing to audit")


class WorkflowRunTest(unittest.TestCase):
    """merge-audit.yml run by the local Actions stand-in from a checkout of main (Day 0: the control
    plane switch is unset)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="mkt-merge-audit-")
        cls.origin = Origin(cls.tmp, "2026-10-19T08:00:00+00:00")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def event(self, merged=True, author=s.BOT):
        p = s.pr(author=author, merged=merged)
        return {"action": "closed", "number": s.N, "pull_request": p}

    def run_audit(self, variables, routes, **kw):
        with FakeGh(routes, {}) as fake:
            run = ar.Runner(self.tmp, self.origin.bare, fake, variables).run(
                "merge-audit.yml", "pull_request_target", event=self.event(**kw))
            return run, s.posts(fake), fake.calls()

    def test_an_unapproved_bot_merge_pages_with_the_github_token(self):
        run, posts, calls = self.run_audit({"MKT_BOT_LOGIN": s.BOT, "MKT_OWNER_LOGIN": s.OWNER},
                                           s.routes(reviews=[]))
        self.assertEqual(run.result("audit"), "success", run.text())
        self.assertEqual(len(posts), 1, run.text())
        self.assertEqual(posts[0]["body"]["title"], "page: machine-account PR #2 merged without your approval")
        self.assertEqual(posts[0]["token"], ar.GITHUB_TOKEN)
        self.assertTrue(all(c["token"] == ar.GITHUB_TOKEN for c in calls))

    def test_an_approved_bot_merge_pages_nothing(self):
        run, posts, _calls = self.run_audit({"MKT_BOT_LOGIN": s.BOT, "MKT_OWNER_LOGIN": s.OWNER},
                                            s.routes(reviews=[s.review()]))
        self.assertEqual(run.result("audit"), "success", run.text())
        self.assertEqual(posts, [])

    def test_your_pr_approved_and_merged_by_the_machine_account_pages_twice(self):
        """Incident 2 (COMPAT.md row D71) through the unchanged workflow."""
        run, posts, calls = self.run_audit({"MKT_BOT_LOGIN": s.BOT, "MKT_OWNER_LOGIN": s.OWNER},
                                           s.routes(pull=s.incident(),
                                                    reviews=[s.review(user=s.BOT, submitted=s.BOT_REVIEWED)]),
                                           author=s.OWNER)
        self.assertEqual(run.result("audit"), "success", run.text())
        self.assertEqual([p["body"]["title"] for p in posts], [s.MERGED_TITLE, s.REVIEWED_TITLE], run.text())
        self.assertTrue(all(c["token"] == ar.GITHUB_TOKEN for c in calls))

    def test_your_own_merge_pages_nothing(self):
        run, posts, calls = self.run_audit({"MKT_BOT_LOGIN": s.BOT, "MKT_OWNER_LOGIN": s.OWNER},
                                           s.routes(pull=s.pr(author=s.OWNER, branch="owner/x")), author=s.OWNER)
        self.assertEqual(run.result("audit"), "success", run.text())
        self.assertEqual(posts, [])
        # Milestone M1: the commit rule reads the commits, the owner-only paths rule the files.
        self.assertEqual([c["path"].split("?")[0] for c in calls],
                         [s.R + "/pulls/2", s.R + "/pulls/2/commits", s.R + "/pulls/2/reviews", s.R + "/pulls/2/files",
                          s.R + "/rules/branches/main"])

    def test_without_mkt_bot_login_the_run_is_red_and_pages(self):
        run, posts, _calls = self.run_audit({}, s.routes(reviews=[]))
        self.assertEqual(run.result("audit"), "failure", run.text())
        self.assertEqual([p["body"]["title"] for p in posts],
                         ["page: merge audit cannot run: MKT_BOT_LOGIN is not set"])
        self.assertEqual(posts[0]["body"]["assignees"], [s.REPO_OWNER], "MKT_OWNER_LOGIN unset: the repository owner")

    def test_a_close_without_merge_starts_nothing(self):
        run, posts, calls = self.run_audit({"MKT_BOT_LOGIN": s.BOT}, s.routes(), merged=False)
        self.assertEqual(run.result("audit"), "skipped")
        self.assertEqual((posts, calls), ([], []))


if __name__ == "__main__":
    unittest.main()
