"""control-check's app-copy job (scripts/control/check_copy.py): the mkt-control App's copy of
control/check on every pull request into main and live/** (challenge H1, review finding F4).

The copy comes from the run's own job results and outputs; its descriptions are the vocabulary
the readers match (the overturn history reads "overturned by owner" back)."""

import os
import subprocess
import sys
import unittest

from tests.control_lib.fakes import FakeGh

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from control import check_copy, gate_t1, precheck  # noqa: E402

SCRIPT = os.path.join(SCRIPTS, "control", "check_copy.py")
GATE = os.path.join(SCRIPTS, "control", "gate_t1.py")
HEAD = "a" * 40
R = "repos/" + FakeGh.SLUG


def job_env(**kw):
    env = {"PRECHECK_RESULT": "success", "PRECHECK_MODE": "review", "PRECHECK_STATE": "pending",
           "NEEDS_MODEL": "true", "POST_RESULT": "success", "POST_VERDICT": "pass", "PR_NUMBER": "12",
           "PRECHECK_ATTEMPT": "1", "RUN_ATTEMPT": "1"}
    env.update(kw)
    return env


class CopyStatusTest(unittest.TestCase):
    def test_the_table(self):
        cases = [
            (job_env(), ("success", "pass: the control review passed (by mkt-control) #12")),
            (job_env(POST_VERDICT="block"),
             ("failure", "block: see the control-check comment (by mkt-control) #12")),
            (job_env(POST_RESULT="failure"),
             ("error", "control-check could not post its result; see the workflow run (by mkt-control) #12")),
            (job_env(POST_RESULT="skipped", POST_VERDICT=""),
             ("error", "control-check could not post its result; see the workflow run (by mkt-control) #12")),
            (job_env(POST_VERDICT="PASS"),
             ("error", "control-check could not post its result; see the workflow run (by mkt-control) #12")),
            (job_env(PRECHECK_RESULT="failure"),
             ("error", "control-check could not run; see the workflow run (by mkt-control) #12")),
            (job_env(PRECHECK_RESULT="cancelled", NEEDS_MODEL="false", PRECHECK_STATE="success"),
             ("error", "control-check could not run; see the workflow run (by mkt-control) #12")),
            (job_env(NEEDS_MODEL="false", PRECHECK_MODE="block", PRECHECK_STATE="failure"),
             ("failure", "precheck block: failure (by mkt-control) #12")),
            (job_env(NEEDS_MODEL="false", PRECHECK_MODE="not-applicable", PRECHECK_STATE="success"),
             ("success", "precheck not-applicable: success (by mkt-control) #12")),
            (job_env(NEEDS_MODEL="false", PRECHECK_MODE="overturned", PRECHECK_STATE="success"),
             ("success", "overturned by owner #12")),
            (job_env(NEEDS_MODEL="false", PRECHECK_MODE="overturned", PRECHECK_STATE="failure"),
             ("failure", "precheck overturned: failure (by mkt-control) #12")),
            (job_env(NEEDS_MODEL="false", PRECHECK_MODE="$(touch x)", PRECHECK_STATE="success"),
             ("success", "precheck ?: success (by mkt-control) #12")),
            (job_env(NEEDS_MODEL="false", PRECHECK_MODE="review", PRECHECK_STATE="pending"),
             ("error", "precheck ended without a result (by mkt-control) #12")),
        ]
        for env, want in cases:
            with self.subTest(env=env):
                self.assertEqual(check_copy.copy_status(env), want)
                self.assertEqual(gate_t1.status_pr(want[1]), 12)
                self.assertLessEqual(len(want[1]), 140)

    def test_a_rerun_of_app_copy_alone_posts_error(self):
        # Review finding: "Re-run this job" runs app-copy with the stored outputs of the earlier
        # attempt's precheck and post. The copy must not replay an older verdict as the newest.
        rerun = ("error", "control-check was re-run without its precheck; re-run all jobs (by mkt-control) #12")
        for kw in (dict(RUN_ATTEMPT="2"), dict(PRECHECK_ATTEMPT="2", RUN_ATTEMPT="3"), dict(PRECHECK_ATTEMPT=""),
                   dict(RUN_ATTEMPT=""), dict(PRECHECK_ATTEMPT=None, RUN_ATTEMPT=None), dict(RUN_ATTEMPT="0",
                   PRECHECK_ATTEMPT="0"), dict(NEEDS_MODEL="false", PRECHECK_MODE="overturned",
                                               PRECHECK_STATE="success", RUN_ATTEMPT="2")):
            env = job_env()
            for k, v in kw.items():
                if v is None:
                    env.pop(k)
                else:
                    env[k] = v
            with self.subTest(kw=kw):
                self.assertEqual(check_copy.copy_status(env), rerun)
        self.assertEqual(check_copy.copy_status(job_env(PRECHECK_ATTEMPT="2", RUN_ATTEMPT="2")),
                         ("success", "pass: the control review passed (by mkt-control) #12"))

    def test_without_a_pull_request_number_the_copy_is_an_error_for_no_pull_request(self):
        for pr in ("", "0", "x", "-3", None):
            env = job_env(PR_NUMBER=pr)
            if pr is None:
                env.pop("PR_NUMBER")
            with self.subTest(pr=pr):
                state, desc = check_copy.copy_status(env)
                self.assertEqual(state, "error")
                self.assertIsNone(gate_t1.status_pr(desc))

    def test_the_overturn_description_is_the_one_the_history_reads(self):
        self.assertEqual(check_copy.OVERTURN_DESCRIPTION, precheck.OVERTURN_DESCRIPTION)
        self.assertEqual(check_copy.CONTEXT, precheck.CONTEXT)
        self.assertEqual(check_copy.CONTEXT, gate_t1.CHECK_CONTEXT)

    def test_gate_t1_keeps_its_names(self):
        self.assertIs(gate_t1.t1_check_status, check_copy.copy_status)
        self.assertIn("t1_check_status", gate_t1.__all__)

    def test_base_allowed(self):
        self.assertTrue(check_copy.base_allowed("main", "main"))
        self.assertTrue(check_copy.base_allowed("trunk", "trunk"))
        self.assertTrue(check_copy.base_allowed("live/dryrun-noop", "main"))
        self.assertTrue(check_copy.base_allowed("live/dryrun-noop", ""))
        for base, default in (("main", ""), ("", ""), ("", "main"), ("dev", "main"), ("live/", "main"),
                              ("claude/make/x", "main")):
            with self.subTest(base=base, default=default):
                self.assertFalse(check_copy.base_allowed(base, default))


class PostTest(unittest.TestCase):
    def run_post(self, script=SCRIPT, args=("post",), **env):
        routes = [{"method": "POST", "path": R + "/statuses/" + HEAD, "status": 201, "body": {"id": 1}}]
        with FakeGh(routes) as fake:
            e = fake.env(BASE_REF="main", DEFAULT_BRANCH="main", HEAD_SHA=HEAD,
                         RUN_URL="https://github.com/acme/mkt/actions/runs/7", **job_env())
            e.pop("CLAUDECODE", None)
            for k, v in env.items():
                if v is None:
                    e.pop(k, None)
                else:
                    e[k] = v
            p = subprocess.run([sys.executable, script] + list(args), env=e, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, universal_newlines=True, timeout=60)
            posted = [c["body"] for c in fake.calls() if c["method"] == "POST"]
        return p.returncode, p.stdout + p.stderr, posted

    def test_posts_the_copy_on_a_pull_request_into_main_and_live(self):
        for base in ("main", "live/dryrun-noop"):
            with self.subTest(base=base):
                code, out, posted = self.run_post(BASE_REF=base)
                self.assertEqual(code, 0, out)
                self.assertEqual(posted, [{"state": "success", "context": "control/check",
                                           "description": "pass: the control review passed (by mkt-control) #12",
                                           "target_url": "https://github.com/acme/mkt/actions/runs/7"}])

    def test_the_gate_t1_alias_posts_the_same_copy(self):
        code, out, posted = self.run_post(script=GATE, args=("t1-status",), BASE_REF="main")
        self.assertEqual(code, 0, out)
        self.assertEqual([p["description"] for p in posted],
                         ["pass: the control review passed (by mkt-control) #12"])

    def test_refusals_post_nothing(self):
        cases = {
            "another base": dict(BASE_REF="dev"),
            "no default branch": dict(DEFAULT_BRANCH=None),
            "not a sha": dict(HEAD_SHA="abc"),
            "in a session": dict(ROLE="control"),
            "in Claude Code": dict(CLAUDECODE="1"),
        }
        for name, env in cases.items():
            for script, args in ((SCRIPT, ("post",)), (GATE, ("t1-status",))):
                with self.subTest(case=name, script=os.path.basename(script)):
                    code, out, posted = self.run_post(script=script, args=args, **env)
                    self.assertEqual(code, 1, out)
                    self.assertEqual(posted, [])
                    self.assertIn("refused", out)

    def test_a_single_job_rerun_posts_error_not_the_old_verdict(self):
        # "Re-run this job" on app-copy: attempt 2, with precheck's outputs from attempt 1.
        code, out, posted = self.run_post(RUN_ATTEMPT="2", NEEDS_MODEL="false", PRECHECK_MODE="overturned",
                                          PRECHECK_STATE="success")
        self.assertEqual(code, 0, out)
        self.assertEqual([(p["state"], p["description"]) for p in posted], [
            ("error", "control-check was re-run without its precheck; re-run all jobs (by mkt-control) #12")])

    def test_a_github_error_exits_2(self):
        with FakeGh([]) as fake:
            e = fake.env(BASE_REF="main", DEFAULT_BRANCH="main", HEAD_SHA=HEAD, **job_env())
            e.pop("CLAUDECODE", None)
            p = subprocess.run([sys.executable, SCRIPT, "post"], env=e, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, universal_newlines=True, timeout=60)
        self.assertEqual(p.returncode, 2, p.stderr)


if __name__ == "__main__":
    unittest.main()
