"""lower.py job: the heartbeat's lower job for one lane. It pauses every planned target through the
lane's lower adapter with the spend-scope key and writes one control/ledger/actions.md line each;
a kill row, a freeze, a takedown row or the 72-hour pause never stops it; its own switches,
the lane's key and budget_controller's lower=L3 do."""

import datetime
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tests.control_lib.fakes import FakeGh
from tests.lower_job import support as s

from control import ladder, lower  # noqa: E402

R = "repos/%s" % FakeGh.SLUG
ROUTES = [{"method": "GET", "path": R + "/issues", "pages": [[]]},
          {"method": "POST", "path": R + "/issues", "responses": [{"status": 201, "body": {"number": 900 + i}}
                                                                 for i in range(20)]}]
ON = {"MKT_GUARDRAILS_LOWER": "true", "LANE_VARS": s.lane_vars(dryrun_noop="true", meta_ads_api_spend="true"),
      "MKT_OWNER_LOGIN": "owner-login"}
NOW = "2026-10-19T10:16:00Z"


def control_reads(fake):
    return sorted(set(c["path"].split("?")[0] for c in fake.calls()
                      if c["method"] == "GET" and "/contents/control/" in c["path"]))


class JobCli(unittest.TestCase):
    """The job as the workflow step runs it: a subprocess, the fake gh, env only."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lower-job-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def run_job(self, fake, pauses, lane=s.DRYRUN, args=(), **env):
        e = fake.env(**dict(ON, LOWER_LANE=lane, LOWER_PAUSES=json.dumps(pauses)))
        for k in ("CLAUDECODE", "ROLE", "CLAUDE_CODE_REMOTE", "LOWER_LANE_KEY"):
            e.pop(k, None)
        e.update(env)
        for k in [k for k, v in e.items() if v is None]:
            del e[k]
        p = subprocess.run(["python3", s.LOWER, "job", "--workflow", "heartbeat", "--now", NOW] + list(args),
                           env=e, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        return p

    def test_a_kill_row_a_freeze_a_takedown_and_the_72_hour_pause_never_stop_a_lower(self):
        with FakeGh(ROUTES, s.control_state(blocking=True)) as fake:
            p = self.run_job(fake, [s.pause_entry(target="dryrun-test-1")])
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            posts, lines = s.pages_and_ledger(fake)
            self.assertEqual(posts, [])
            self.assertEqual(len(lines), 1)
            self.assertIn("| dryrun:noop | budget_controller | - | - |", lines[0])
            self.assertIn("recorded (dryrun:noop): would pause dryrun-test-1", lines[0])
            self.assertEqual([c["message"] for c in fake.state()["commits"]], ["heartbeat: ledger actions, one line"])
            # It never even reads the files that hold those rows.
            self.assertEqual(control_reads(fake), ["%s/contents/control/ledger/actions.md" % R,
                                                   "%s/contents/control/trust.yaml" % R])
        doc = json.loads(p.stdout)
        rec = doc["records"][0]
        self.assertEqual((rec["op"], rec["target"], rec["performed"], rec["agent"]),
                         ("pause", "dryrun-test-1", False, "budget_controller"))
        self.assertNotIn("reason", rec, "the reason stays out of stdout")
        self.assertEqual(rec["latency_seconds"] // 1, 660)   # 600 s crossing age + 60 s since fired_at
        self.assertTrue(rec["within_sla"])

    def test_every_switch_is_rechecked_exactly(self):
        cases = [({"MKT_GUARDRAILS_LOWER": None}, "MKT_GUARDRAILS_LOWER is not exactly"),
                 ({"MKT_GUARDRAILS_LOWER": "TRUE"}, "MKT_GUARDRAILS_LOWER is not exactly"),
                 ({"LANE_VARS": s.lane_vars(dryrun_noop="True")}, "MKT_LANE_DRYRUN_NOOP_ENABLED is not exactly"),
                 ({"LANE_VARS": None}, "MKT_LANE_DRYRUN_NOOP_ENABLED is not exactly")]
        for env, needle in cases:
            with self.subTest(env=env), FakeGh(ROUTES, s.control_state(blocking=False)) as fake:
                p = self.run_job(fake, [s.pause_entry()], **env)
                self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
                self.assertIn(needle, p.stdout)
                posts, lines = s.pages_and_ledger(fake)
                self.assertEqual(lines, [], "nothing recorded")
                self.assertEqual(len(posts), 1, "the refusal pages")
                self.assertRegex(posts[0]["body"]["title"], r"^page: lower .+ on dryrun:noop not paused$")
                self.assertIn("@owner-login", posts[0]["body"]["body"])

    def test_budget_controller_without_lower_l3_is_refused(self):
        files = s.control_state(blocking=False)
        files["control-state:control/trust.yaml"]["content"] = s.layout("trust.yaml").replace(
            "lower=L3, ", "")
        with FakeGh(ROUTES, files) as fake:
            p = self.run_job(fake, [s.pause_entry()])
            self.assertEqual(p.returncode, 1)
            self.assertIn("lower=L3", p.stdout)
            self.assertEqual(s.pages_and_ledger(fake)[1], [])

    def test_a_lane_outside_the_spend_lanes_and_other_lanes_pauses(self):
        with FakeGh(ROUTES, s.control_state(blocking=False)) as fake:
            p = self.run_job(fake, [s.pause_entry(lane="reddit:wl")], lane="reddit:wl")
            self.assertEqual(p.returncode, 1)
            self.assertIn("not a lower-only spend lane", p.stdout)
        with FakeGh(ROUTES, s.control_state(blocking=False)) as fake:
            # Pauses of another lane are that matrix job's: nothing here.
            p = self.run_job(fake, [s.pause_entry(lane=s.SPEND, mode="live")])
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("no planned pause for dryrun:noop", p.stdout)
            self.assertEqual(fake.calls(), [])

    def test_a_vendor_lane_without_an_adapter_is_refused(self):
        with FakeGh(ROUTES, s.control_state(blocking=False)) as fake:
            p = self.run_job(fake, [s.pause_entry(lane=s.SPEND, mode="live")], lane=s.SPEND, LOWER_LANE_KEY=s.KEY)
            self.assertEqual(p.returncode, 1)
            self.assertIn("no adapter yet", p.stdout)
            self.assertNotIn(s.KEY, p.stdout + p.stderr + json.dumps(fake.calls()))

    def test_refuses_in_a_session(self):
        for k in ("ROLE", "CLAUDECODE", "CLAUDE_CODE_REMOTE"):
            with self.subTest(var=k), FakeGh(ROUTES, s.control_state()) as fake:
                p = self.run_job(fake, [s.pause_entry()], **{k: "1"})
                self.assertEqual(p.returncode, 1)
                self.assertEqual(fake.calls(), [])

    def test_the_drill_lane_key_never_reaches_a_child_process_or_the_output(self):
        spy = os.path.join(self.tmp, "gh-spy")
        seen = os.path.join(self.tmp, "seen")
        with FakeGh(ROUTES, s.control_state(blocking=False)) as fake:
            with open(spy, "w") as f:
                f.write("#!%s\nimport os, sys\nopen(%r, 'a').write(repr(os.environ.get('LOWER_LANE_KEY')) + '\\n')\n"
                        "os.execv(%r, [%r] + sys.argv[1:])\n" % (sys.executable, seen, fake.gh, fake.gh))
            os.chmod(spy, os.stat(spy).st_mode | stat.S_IXUSR)
            out = os.path.join(self.tmp, "out.json")
            p = self.run_job(fake, [s.pause_entry()], args=("--out", out), LOWER_LANE_KEY=s.KEY, GH_BIN=spy)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            with open(seen) as f:
                self.assertEqual(set(f.read().split()), {"None"}, "gh never inherits the key")
            with open(out) as f:
                text = f.read()
            for where in (p.stdout, p.stderr, text, json.dumps(fake.state())):
                self.assertNotIn(s.KEY, where)


class JobInProcess(unittest.TestCase):
    """A vendor lane, with a simulated vendor behind a registered lower adapter (ADAPTERS)."""

    def setUp(self):
        self.vendor = s.Vendor({"camp-1": 100, "camp-2": 50})
        self.cls = s.adapter_class(self.vendor)
        p = mock.patch.dict(lower.ADAPTERS, {s.SPEND: self.cls})
        p.start()
        self.addCleanup(p.stop)
        self.trust = ladder.parse_trust(s.layout("trust.yaml"))
        self.now = datetime.datetime(2026, 10, 19, 10, 16, tzinfo=s.UTC)

    def job(self, fake, pauses, key=s.KEY, env=None, **kw):
        with fake.patched():
            return lower.run_job(s.SPEND, json.dumps(pauses), key, dict(ON, **(env or {})), trust=kw.pop("trust", self.trust),
                                 now=self.now, **kw)

    def test_pauses_every_target_through_the_adapter_past_every_stop_row(self):
        pauses = [s.pause_entry(lane=s.SPEND, target=t, mode="live") for t in ("camp-1", "camp-2")]
        with FakeGh(ROUTES, s.control_state(blocking=True)) as fake:
            res, code = self.job(fake, pauses)
            posts, lines = s.pages_and_ledger(fake)
            self.assertEqual(control_reads(fake), ["%s/contents/control/ledger/actions.md" % R])
        self.assertEqual(code, 0, res)
        self.assertEqual(self.vendor.paused, {"camp-1", "camp-2"})
        self.assertEqual([c[0] for c in self.vendor.log], ["pause", "pause"])
        self.assertEqual(posts, [])
        self.assertEqual(len(lines), 2)
        self.assertTrue(all("done: pause camp-" in ln and "| meta-ads-api:spend | budget_controller |" in ln
                            for ln in lines))

    def test_the_key_reaches_the_adapter_constructor_only(self):
        made = []

        class Keyed(self.cls):
            def __init__(self, key=None):
                made.append(key)
                s.SpendAdapter.__init__(self, key)

        with mock.patch.dict(lower.ADAPTERS, {s.SPEND: Keyed}), \
                FakeGh(ROUTES, s.control_state(blocking=False)) as fake:
            res, code = self.job(fake, [s.pause_entry(lane=s.SPEND, mode="live")])
            self.assertNotIn(s.KEY, json.dumps(fake.state()) + json.dumps(fake.calls()))
        self.assertEqual(code, 0, res)
        self.assertEqual(made, [s.KEY])
        self.assertNotIn(s.KEY, json.dumps(res))

    def test_no_key_refuses_before_any_vendor_call(self):
        with FakeGh(ROUTES, s.control_state(blocking=False)) as fake:
            res, code = self.job(fake, [s.pause_entry(lane=s.SPEND, mode="live")], key=None)
            posts, lines = s.pages_and_ledger(fake)
        self.assertEqual(code, 1)
        self.assertIn("the spend-scope key MKT_LANE_META_ADS_API_SPEND_KEY is not set in the Actions environment "
                      "lane-meta-ads-api-spend", res["refused"][0]["why"])
        self.assertEqual(self.vendor.log, [])
        self.assertEqual((len(posts), lines), (1, []))
        self.assertIn("lane-meta-ads-api-spend", posts[0]["body"]["body"])

    def test_a_dry_run_plan_never_pauses_a_vendor_lane(self):
        with FakeGh(ROUTES, s.control_state(blocking=False)) as fake:
            res, code = self.job(fake, [s.pause_entry(lane=s.SPEND, mode="dry-run")])
        self.assertEqual(code, 1)
        self.assertIn("never pauses a vendor lane", res["refused"][0]["why"])
        self.assertEqual(self.vendor.log, [])

    def test_a_pause_in_doubt_is_recorded_paged_and_red(self):
        class Down(self.cls):
            def pause(self, target):
                raise RuntimeError("vendor down")

        with mock.patch.dict(lower.ADAPTERS, {s.SPEND: Down}), \
                FakeGh(ROUTES, s.control_state(blocking=False)) as fake:
            res, code = self.job(fake, [s.pause_entry(lane=s.SPEND, mode="live")])
            posts, lines = s.pages_and_ledger(fake)
        self.assertEqual(code, 2)
        self.assertEqual(len(lines), 1)
        self.assertIn("in-doubt: pause camp-1", lines[0])
        self.assertEqual(len(posts), 1)
        self.assertIn("in doubt", posts[0]["body"]["body"])

    def test_a_ledger_that_cannot_be_written_is_an_error_after_the_pause(self):
        files = s.control_state(blocking=False)
        del files[s.ACTIONS]
        with FakeGh(ROUTES, files) as fake:
            res, code = self.job(fake, [s.pause_entry(lane=s.SPEND, mode="live")])
        self.assertEqual(code, 2)
        self.assertEqual(self.vendor.paused, {"camp-1"}, "the pause does not wait for the ledger")
        self.assertIn("ledger line not written", res["errors"][0])

    def test_latency_and_the_sla(self):
        with FakeGh(ROUTES, s.control_state(blocking=False)) as fake:
            res, _ = self.job(fake, [s.pause_entry(lane=s.SPEND, mode="live", fired_at="2026-10-19T10:15:00Z",
                                                   age=600.0, sla=900)])
        rec = res["records"][0]
        self.assertGreaterEqual(rec["latency_seconds"], 660.0)
        self.assertLess(rec["latency_seconds"], 670.0)
        self.assertTrue(rec["within_sla"])
        self.now = datetime.datetime(2026, 10, 19, 10, 21, tzinfo=s.UTC)
        with FakeGh(ROUTES, s.control_state(blocking=False)) as fake:
            res, _ = self.job(fake, [s.pause_entry(lane=s.SPEND, mode="live", target="camp-2")])
        self.assertFalse(res["records"][0]["within_sla"], "960 s is over the 900 s SLA")

    def test_the_main_entry_removes_the_key_from_its_environment(self):
        with FakeGh(ROUTES, s.control_state(blocking=False)) as fake, \
                mock.patch.dict(os.environ, dict(fake.vars(), LOWER_LANE=s.SPEND, LOWER_LANE_KEY=s.KEY,
                                                 LOWER_PAUSES=json.dumps([s.pause_entry(lane=s.SPEND, mode="live")]),
                                                 **ON)):
            for k in ("CLAUDECODE", "ROLE", "CLAUDE_CODE_REMOTE"):
                os.environ.pop(k, None)
            out = os.path.join(tempfile.mkdtemp(prefix="lower-main-"), "o.json")
            self.addCleanup(shutil.rmtree, os.path.dirname(out), True)
            with mock.patch("sys.stdout"):
                code = lower.main(["job", "--now", NOW, "--out", out])
            self.assertNotIn("LOWER_LANE_KEY", os.environ)
        self.assertEqual(code, 0)
        self.assertEqual(self.vendor.paused, {"camp-1"})


if __name__ == "__main__":
    unittest.main()
