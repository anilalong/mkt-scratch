"""gate-t1 end to end: the real workflow file run by the local Actions stand-in
(tests/integration/actions_runner.py) against a local origin whose main is this working tree,
the fake gh and a fake claude whose final message is the pod head's verdict. No network.

- a T1 pull request on live/dryrun-noop with control/check green and the agent at L2: check
  (pending), review by head_pmm under ROLE=doer, post (success 9/10), merge with the App
  token at the gated head;
- a score of 7: failure, no merge (the T1 gate drill);
- no valid verdict: failure, no merge (fail closed);
- the lane's T1 switch off: failure "T1 is off", no model, no merge;
- the control plane switch off: nothing starts;
- a kill row committed after the gate passed: the merge job refuses, no merge;
- workflow_run of control-check: the scan finds the T1 pull request among the open ones.
"""

import json
import os
import shutil
import tempfile
import unittest

from tests.control_lib.fakes import FakeGh
from tests.integration.actions_runner import APP_TOKEN, GITHUB_TOKEN, Runner
from tests.integration.test_integration_control_flow import Origin
from tests.repo_state import agent_path
from tests.t1_freeze import support as s

R = s.R
OWNER = "owner-login"
ON = dict({"MKT_CONTROL_ENABLED": "true", "MKT_OWNER_LOGIN": OWNER, "MKT_CONTROL_BOT_LOGIN": s.APP_BOT}, **s.ON_VARS)
JOBS = ("check", "review", "post", "merge")


def head_agent_file():
    with open(agent_path(s.REVIEWER, s.ROOT), encoding="utf-8") as f:
        return f.read()


class GateT1FlowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="mkt-flow-t1-")
        cls.origin = Origin(cls.tmp, "2026-10-19T08:00:00+00:00", {
            "briefs/%s.md" % s.BRIEF: s.brief(),
            ".claude/agents/%s.md" % s.REVIEWER: head_agent_file(),
        })
        cls.origin.git(["branch", s.LIVE])
        cls.origin.git(["push", "-q", "origin", "%s:refs/heads/%s" % (s.LIVE, s.LIVE)])
        cls.head = cls.origin.pull_request(7, s.BRANCH, s.t1_files(), start=s.LIVE)
        cls.bin = os.path.join(cls.tmp, "fake-bin")
        os.makedirs(cls.bin)
        cls.claude = s.write_fake_claude(cls.bin)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.case = tempfile.mkdtemp(prefix="case-", dir=self.tmp)
        self.log = os.path.join(self.case, "claude.jsonl")
        self.result = os.path.join(self.case, "result.txt")

    def verdict(self, score=9, text=None):
        with open(self.result, "w") as f:
            f.write(text if text is not None else json.dumps({
                "pr": 7, "head_sha": self.head, "score": score,
                "reasons": ["The action matches the deliverable of brief B-2026w43-02 and stays on the drill lane."]}))

    def files(self, kill=None):
        f = s.control_state(kill=kill)
        f["%s:%s" % (self.head, s.CARD)] = {"content": s.card(), "sha": "c1"}
        f["%s:%s" % (self.head, s.ACTION)] = {"content": s.ACTION_TEXT, "sha": "a1"}
        return f

    def routes(self, after_gate=None, mutate=None, open_prs=None):
        cc = s.status("control/check", "success", "pass: 2 controls, tier T2")
        second = after_gate if after_gate is not None else [s.status("gate/t1", "success", "pass 9/10 by head_pmm #7"),
                                                            cc]
        resp2 = {"body": second}
        if mutate:
            resp2["mutate"] = mutate
        pr = s.pr_json(head_sha=self.head)
        return [
            {"method": "GET", "path": R + "/pulls/7", "body": pr},
            {"method": "GET", "path": R + "/pulls", "pages": [open_prs if open_prs is not None else [pr]]},
            {"method": "GET", "path": R + "/commits/%s/statuses" % self.head, "responses": [{"body": [cc]}, resp2]},
            {"method": "POST", "path": R + "/statuses/" + self.head, "status": 201, "body": {"id": 1}},
            {"method": "GET", "path": R + "/issues/7/comments", "pages": [[]]},
            {"method": "POST", "path": R + "/issues/7/comments", "status": 201, "body": {"id": 2}},
            {"method": "GET", "path": R + "/pulls/7/files", "pages": [s.pr_files()]},
            {"method": "PUT", "path": R + "/pulls/7/merge", "body": {"merged": True, "sha": "f" * 40}},
        ]

    def runner(self, fake, variables=None):
        return Runner(self.case, self.origin.bare, fake, variables if variables is not None else ON,
                      extra_env={"CLAUDE_BIN": self.claude, "FAKE_GATE_LOG": self.log, "FAKE_GATE_RESULT": self.result})

    def event(self):
        return {"action": "synchronize", "number": 7,
                "pull_request": {"number": 7, "state": "open", "merged": False, "title": "T1 $(touch pwned)",
                                 "head": {"sha": self.head, "ref": s.BRANCH, "repo": {"full_name": s.SLUG}},
                                 "base": {"sha": "b" * 40, "ref": s.LIVE}, "labels": []}}

    def statuses(self, fake):
        return [(c["body"]["state"], c["body"]["description"], c["token"])
                for c in fake.calls() if c["method"] == "POST" and "/statuses/" in c["path"]]

    def merges(self, fake):
        return fake.calls_to("PUT", R + "/pulls/7/merge")

    def assertRun(self, run, expected):
        self.assertEqual({j: run.result(j) for j in run.jobs}, expected, run.text())

    def test_a_passing_t1_pull_request_merges_with_the_app_token(self):
        self.verdict(9)
        with FakeGh(self.routes(), self.files()) as fake:
            run = self.runner(fake).run("gate-t1.yml", "pull_request_target", self.event())
            self.assertRun(run, dict.fromkeys(JOBS, "success"))
            self.assertEqual(run.outputs("check")["mode"], "review")
            self.assertEqual(run.outputs("check")["reviewer"], s.REVIEWER)
            self.assertEqual(run.outputs("post"), {"passed": "true"})
            self.assertEqual(self.statuses(fake), [("pending", "gate review by head_pmm running", APP_TOKEN),
                                                   ("success", "pass 9/10 by head_pmm #7", APP_TOKEN)])
            runs = s.read_log(self.log)
            self.assertEqual(len(runs), 1)
            self.assertEqual(runs[0]["env"]["ROLE"], "doer")
            self.assertEqual(runs[0]["argv"][:3], ["-p", "--agent", s.REVIEWER])
            self.assertEqual(runs[0]["argv"][runs[0]["argv"].index("--allowedTools") + 1], "Read,Grep,Glob")
            self.assertNotIn("LANE_VARS", runs[0]["env"])
            self.assertIn(self.head, runs[0]["stdin"])
            comments = fake.calls_to("POST", R + "/issues/7/comments")
            self.assertEqual(len(comments), 1)
            self.assertTrue(comments[0]["body"]["body"].startswith("<!-- gate-t1 -->\n### gate/t1: pass (9 of 10)"))
            put = self.merges(fake)
            self.assertEqual(len(put), 1)
            self.assertEqual(put[0]["token"], APP_TOKEN)
            self.assertEqual(put[0]["body"]["sha"], self.head)
            # Every write is the App's (F4: a GITHUB_TOKEN status proves nothing), and the one
            # control-state write is the gate-t1 line in the controls ledger, before the status.
            writes = [(c["method"], c["path"], c.get("token")) for c in fake.calls() if c["method"] != "GET"]
            self.assertEqual(set(w[2] for w in writes), {APP_TOKEN})
            self.assertEqual([w[1] for w in writes], [R + "/statuses/" + self.head, R + "/contents/control/ledger/controls.md",
                                                      R + "/statuses/" + self.head, R + "/issues/7/comments",
                                                      R + "/pulls/7/merge"])
            self.assertEqual([c["message"] for c in fake.state()["commits"]], ["gate-t1: ledger controls, one line"])
            recs = s.gate_t1_records(fake.file(s.GATE_LEDGER))
            self.assertEqual([(r["pr"], r["action_id"], r["result"], r["score"]) for r in recs], [(7, s.BRIEF, "pass", 9)])
        self.assertFalse(os.path.exists(os.path.join(self.case, "pwned")))

    def test_a_score_below_8_is_not_merged(self):
        self.verdict(7)
        with FakeGh(self.routes(), self.files()) as fake:
            run = self.runner(fake).run("gate-t1.yml", "pull_request_target", self.event())
            self.assertRun(run, {"check": "success", "review": "success", "post": "success", "merge": "skipped"})
            self.assertEqual(self.statuses(fake)[-1][:2], ("failure", "below 8: 7/10 by head_pmm #7"))
            self.assertEqual(self.merges(fake), [])

    def test_no_valid_verdict_fails_closed(self):
        self.verdict(text="I would give it a 9.")
        with FakeGh(self.routes(), self.files()) as fake:
            run = self.runner(fake).run("gate-t1.yml", "pull_request_target", self.event())
            self.assertRun(run, {"check": "success", "review": "success", "post": "success", "merge": "skipped"})
            self.assertEqual(self.statuses(fake)[-1][:2],
                             ("failure", "no valid verdict from the gate review (fail closed) #7"))
            self.assertEqual(self.merges(fake), [])

    def test_t1_switch_off_runs_no_model(self):
        self.verdict(10)
        variables = dict(ON, MKT_LANE_DRYRUN_NOOP_T1="false")
        with FakeGh(self.routes(), self.files()) as fake:
            run = self.runner(fake, variables).run("gate-t1.yml", "pull_request_target", self.event())
            self.assertRun(run, {"check": "success", "review": "skipped", "post": "skipped", "merge": "skipped"})
            self.assertEqual(self.statuses(fake), [("failure", "T1 is off for lane dryrun:noop", APP_TOKEN)])
            self.assertEqual(s.read_log(self.log), [])
            self.assertEqual(self.merges(fake), [])

    def test_control_plane_off_starts_nothing(self):
        self.verdict(10)
        for value in ("", "false"):
            with self.subTest(value=value), FakeGh(self.routes(), self.files()) as fake:
                run = self.runner(fake, dict(ON, MKT_CONTROL_ENABLED=value)).run(
                    "gate-t1.yml", "pull_request_target", self.event())
                self.assertRun(run, dict.fromkeys(JOBS, "skipped"))
                self.assertEqual(fake.calls(), [])
        # TRUE passes GitHub's case-blind `if` and is stopped by the first step.
        with FakeGh(self.routes(), self.files()) as fake:
            run = self.runner(fake, dict(ON, MKT_CONTROL_ENABLED="TRUE")).run(
                "gate-t1.yml", "pull_request_target", self.event())
            self.assertRun(run, {"check": "failure", "review": "skipped", "post": "skipped", "merge": "skipped"})
            self.assertEqual(fake.calls(), [])

    def test_a_kill_row_after_the_gate_stops_the_merge(self):
        self.verdict(9)
        kill = s.kill_text([{"scope": "lane", "target": "dryrun-noop"}])
        with FakeGh(self.routes(mutate={"control-state:control/kill.yaml": kill}), self.files()) as fake:
            run = self.runner(fake).run("gate-t1.yml", "pull_request_target", self.event())
            self.assertRun(run, {"check": "success", "review": "success", "post": "success", "merge": "failure"})
            self.assertIn("killed", run.text())
            self.assertEqual(self.merges(fake), [])

    def test_a_forged_pass_on_the_head_gets_a_real_review(self):
        # Regression (F4), the review's repro end to end: before the gate ever ran, a workflow's
        # GITHUB_TOKEN posted "pass 10/10" and control/check success on the head.
        self.verdict(4)
        forged = [s.status("gate/t1", "success", "pass 10/10 by head_pmm #7", creator=s.BOT),
                  s.status("control/check", "success", "pass", creator=s.BOT)]
        cc = s.status("control/check", "success", "pass: 2 controls, tier T2")
        routes = self.routes()
        routes[2] = {"method": "GET", "path": R + "/commits/%s/statuses" % self.head,
                     "responses": [{"body": forged + [cc]}, {"body": forged + [cc]}]}
        with FakeGh(routes, self.files()) as fake:
            run = self.runner(fake).run("gate-t1.yml", "pull_request_target", self.event())
            self.assertEqual(run.outputs("check")["mode"], "none", run.text())
            self.assertEqual(self.statuses(fake)[0][:2], ("failure", "control/check success was not posted by "
                                                                     "mkt-control[bot] (control-check's app-copy job) "
                                                                     "for this pull request"))
            self.assertEqual(self.merges(fake), [])
        # The App's control/check is newest: the forged pass is ignored and the pod head reviews.
        routes = self.routes()
        routes[2] = {"method": "GET", "path": R + "/commits/%s/statuses" % self.head,
                     "responses": [{"body": [cc] + forged}, {"body": [cc] + forged}]}
        with FakeGh(routes, self.files()) as fake:
            run = self.runner(fake).run("gate-t1.yml", "pull_request_target", self.event())
            self.assertEqual(run.outputs("check")["mode"], "review", run.text())
            self.assertEqual(len(s.read_log(self.log)), 1, "the model reviewed")
            self.assertEqual(self.statuses(fake)[-1][:2], ("failure", "below 8: 4/10 by head_pmm #7"))
            self.assertEqual(self.merges(fake), [])

    def test_without_the_app_login_nothing_is_reviewed(self):
        self.verdict(10)
        with FakeGh(self.routes(), self.files()) as fake:
            run = self.runner(fake, dict(ON, MKT_CONTROL_BOT_LOGIN="")).run(
                "gate-t1.yml", "pull_request_target", self.event())
            self.assertRun(run, {"check": "success", "review": "skipped", "post": "skipped", "merge": "skipped"})
            self.assertEqual(self.statuses(fake)[0][0], "failure")
            self.assertEqual(s.read_log(self.log), [])

    def test_workflow_run_scans_the_open_t1_pull_requests(self):
        self.verdict(9)
        other = s.pr_json(number=12, head_sha="9" * 40, base="main")
        with FakeGh(self.routes(open_prs=[other, s.pr_json(head_sha=self.head)]), self.files()) as fake:
            event = {"action": "completed", "workflow_run": {"name": "control-check", "conclusion": "success",
                                                             "head_sha": "0" * 40, "pull_requests": []}}
            run = self.runner(fake).run("gate-t1.yml", "workflow_run", event)
            self.assertRun(run, dict.fromkeys(JOBS, "success"))
            self.assertEqual(run.outputs("check")["pr"], "7")
            self.assertEqual(len(self.merges(fake)), 1)
            self.assertEqual([c for c in fake.calls() if "/statuses/" + "9" * 40 in c["path"]], [],
                             "a pull request into main is not the gate's")


if __name__ == "__main__":
    unittest.main()
