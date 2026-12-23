"""control-sweep.yml and trust.yml run end to end on the local Actions runner
(tests/integration/actions_runner.py) with MKT_BOT_LOGIN unset, empty, malformed and valid: the
require-var step stops the job red before any GitHub call and before the App token; a valid login
runs the job as before."""

import datetime
import shutil
import tempfile
import unittest

from tests.bot_login import support as s
from tests.control_lib.fakes import FakeGh
from tests.control_sweep import test_control_sweep_trust as tt
from tests.control_sweep.support import closed_prs_path, open_prs_path
from tests.integration.actions_runner import Runner
from tests.integration.test_integration_control_flow import Origin, control_state, iso, memory_routes, utc_now

from control import ladder  # noqa: E402

SWITCH_ON = {"MKT_CONTROL_ENABLED": "true", "MKT_OWNER_LOGIN": s.OWNER, "MKT_TZ": "UTC"}
BAD = (("unset", None), ("empty", ""), ("malformed", "not a login"), ("planted", s.PLANTED))


def variables(value, **extra):
    v = dict(SWITCH_ON, **extra)
    return s.with_bot(v, value)


class FlowBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="mkt-bot-login-flow-")
        cls.origin = Origin(cls.tmp, iso(utc_now() - datetime.timedelta(days=10)))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def assertRun(self, run, expected):
        self.assertEqual({j: run.result(j) for j in run.jobs}, expected, run.text())

    def assertStoppedByTheLoginStep(self, run, value, fake):
        text = run.text()
        title = "missing" if value is None or not value.strip() else "invalid"
        self.assertIn("::error title=%s %s::%s is not " % (s.VAR, title, s.VAR), text)
        self.assertNotIn(s.MARKER, text)
        self.assertEqual(fake.calls(), [], "nothing read or written")
        self.assertNotIn("app token", text)


class SweepFlowTest(FlowBase):
    def routes(self):
        return [{"method": "GET", "path": open_prs_path(), "pages": [[]]},
                {"method": "GET", "path": closed_prs_path(1), "body": []}] + memory_routes()

    def test_the_scan_stops_without_a_login(self):
        for label, value in BAD:
            with self.subTest(case=label), FakeGh(self.routes(), control_state()) as fake:
                run = Runner(self.tmp, self.origin.bare, fake, variables(value)).run("control-sweep.yml", "schedule")
                self.assertRun(run, {"scan": "failure", "review": "skipped", "apply": "skipped"})
                self.assertStoppedByTheLoginStep(run, value, fake)

    def test_a_valid_login_runs_the_sweep(self):
        with FakeGh(self.routes(), control_state()) as fake:
            run = Runner(self.tmp, self.origin.bare, fake, variables(s.BOT)).run("control-sweep.yml", "schedule")
            self.assertRun(run, {"scan": "success", "review": "skipped", "apply": "success"})
            self.assertIn("%s: set (a GitHub login)" % s.VAR, run.text())
            self.assertTrue(fake.calls())


class TrustFlowTest(FlowBase):
    def event(self):
        pr = tt.pr()
        return {"action": "closed", "number": 77, "pull_request": dict(pr, state="closed", title="Scorecard", body="")}

    def test_the_promotion_job_stops_without_a_login(self):
        text = tt.scorecard_text([tt.GOOD])
        for label, value in BAD:
            with self.subTest(case=label), FakeGh(tt.routes(), tt.gh_files(text)) as fake:
                run = Runner(self.tmp, self.origin.bare, fake,
                             variables(value, MKT_OWNER_LOGIN=tt.OWNER, MKT_CONTROL_BOT_LOGIN=tt.BOT)).run(
                    "trust.yml", "pull_request_target", self.event())
                self.assertRun(run, {"apply": "failure"})
                self.assertStoppedByTheLoginStep(run, value, fake)
                self.assertEqual(fake.state()["commits"], [])

    def test_a_valid_login_writes_the_promotion(self):
        text = tt.scorecard_text([tt.GOOD])
        with FakeGh(tt.routes(), tt.gh_files(text)) as fake:
            run = Runner(self.tmp, self.origin.bare, fake,
                         variables(s.BOT, MKT_OWNER_LOGIN=tt.OWNER, MKT_CONTROL_BOT_LOGIN=tt.BOT)).run(
                "trust.yml", "pull_request_target", self.event())
            self.assertRun(run, {"apply": "success"})
            self.assertIn('"applied": true', run.text())
            trust = ladder.parse_trust(fake.file("control-state:control/trust.yaml"))
        self.assertEqual(trust["content_writer"]["level"], "L1")


if __name__ == "__main__":
    unittest.main()
