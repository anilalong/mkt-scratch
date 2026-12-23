"""The guardrails in scripts/control/heartbeat.py, against the fake gh: the hourly run evaluates
them, a trip opens one page and calls lower.py, apply writes guardrail_state, the next run holds,
a later one re-arms; the 15-minute schedule; live mode reads the actions ledger on control-state;
the takedowns step pages late and blocked takedowns from the dispatch's result; the takedown dispatch
and the T1 digest run only when their scripts exist."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tests.control_heartbeat import support as hs
from tests.control_lib.fakes import FakeGh
from tests.guardrails import support as s

from control import guardrails_eval as ge  # noqa: E402
from control import heartbeat as hb  # noqa: E402
from control import state_commit as sc  # noqa: E402

NOW = "2026-10-12T10:15:00Z"   # a Monday; expected_by 23:59, so no missing-run page
WITH_KEY = sc.OPTIONAL_STATE_KEYS + ((("guardrail_state", dict),) if "guardrail_state" not in
                                     dict(sc.OPTIONAL_STATE_KEYS) else ())
WITHOUT_KEY = tuple(k for k in sc.OPTIONAL_STATE_KEYS if k[0] != "guardrail_state")
STATE = "control-state:control/state.json"
TITLE = "page: guardrail g03 dryrun:noop (dry run) 2026-10-12"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mkt-guardrails-hb-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.replay = os.path.join(self.tmp, "replayed-ledger")
        shutil.copytree(s.FIXTURE, self.replay)
        with open(os.path.join(self.replay, "readings.md"), "a", encoding="utf-8") as f:
            f.write(s.reading("2026-10-12T10:05:00Z", spend=5.0, campaign="dryrun-test-1") + "\n")
        # guardrails.yaml: the template's rows and an expected: list the run can read.
        self.guardrails = s.guardrails_file(self.tmp)
        with open(self.guardrails, "a", encoding="utf-8") as f:
            f.write(hs.EXPECTED.replace('"07:30"', '"23:59"'))
        self.lower = s.stub_lower(self.tmp)
        self.log = os.path.join(self.tmp, "lower.jsonl")
        self.sc = hs.Scenario()
        self.sc.date = "2026-10-12"
        self.sc.activity = [{"id": 1, "timestamp": "2026-10-12T09:00:00Z", "activity_type": "pr_merge",
                             "actor": {"login": hs.OWNER}, "ref": "refs/heads/main"}]
        self.files = self.sc.files()
        patcher = mock.patch.object(sc, "OPTIONAL_STATE_KEYS", WITH_KEY)
        patcher.start()
        self.addCleanup(patcher.stop)

    def env(self, **extra):
        e = hs.env(MKT_TZ="UTC")
        e.update(extra)
        return e

    def run_hb(self, now=NOW, files=None, apply=True, **env):
        """check (and apply) once; returns (plan, files after, calls)."""
        with FakeGh(self.sc.routes(), files or self.files) as fg, fg.patched(STUB_LOWER_LOG=self.log):
            cfg = hb.Config(now=hb.parse_ts(now), env=self.env(**env))
            cfg.replay = self.replay
            cfg.lower = self.lower
            plan = hb.check(cfg, guardrails=self.guardrails)
            self.applied = hb.apply_plan(json.loads(json.dumps(plan))) if apply else None
            return plan, fg.state()["files"], fg.calls()

    @staticmethod
    def pages(calls):
        return [c["body"]["title"] for c in calls if c["method"] == "POST" and c["path"] == hs.R + "/issues"]

    @staticmethod
    def gstate(files):
        return (json.loads(files[STATE]["content"]).get("guardrail_state") or {}).get("dry-run") or {}


class HourlyRunTest(Base):
    def test_a_trip_pages_once_lowers_once_and_rearms(self):
        plan, files, calls = self.run_hb()
        g = plan["guardrails"]
        self.assertEqual((g["mode"], g["schedule"], g["counts"]["evaluated"]), ("dry-run", "hourly", 11))
        self.assertEqual([t["key"] for t in g["trips"]], ["g03/dryrun:noop"])
        self.assertEqual(self.pages(calls), [TITLE])
        body = [c["body"]["body"] for c in calls if c["method"] == "POST"][0]
        self.assertTrue(body.startswith("@%s heartbeat page." % hs.OWNER))
        self.assertIn("`lower.py` paused `dryrun-test-1` on `dryrun:noop` with --dry-run: exit 0", body)
        self.assertEqual(s.lower_calls(self.log)[0][:7], ["run", "--lane", "dryrun:noop", "--target", "dryrun-test-1",
                                                          "--pause", "--reason"])
        self.assertEqual(plan["errors"], [])
        self.assertEqual(list(self.gstate(files)), ["g03/dryrun:noop"])
        self.assertTrue(self.applied["guardrails"]["changed"])
        state = json.loads(files[STATE]["content"])
        self.assertIn("2026-10-12", state["runs"], "the runs and owner fields are written as before")

        plan, files, calls = self.run_hb(now="2026-10-12T11:15:00Z", files=files)
        self.assertEqual((plan["guardrails"]["trips"], self.pages(calls)), ([], []))
        self.assertNotIn("guardrails", self.applied)
        self.assertEqual(len(s.lower_calls(self.log)), 1)

        plan, files, calls = self.run_hb(now="2026-10-13T00:47:00Z", files=files)
        self.assertEqual(plan["guardrails"]["rearmed"], ["g03/dryrun:noop"])
        self.assertEqual(self.gstate(files), {})
        self.assertNotIn("guardrail_state", json.loads(files[STATE]["content"]))

    def test_without_guardrail_state_in_control_state_apply_refuses_after_the_other_writes(self):
        """Before the integrator adds guardrail_state to state_commit.OPTIONAL_STATE_KEYS the edge
        cannot be stored: apply says so and fails, the runs fields are already written, and the
        next run pages again (deduplicated by title within the day)."""
        with mock.patch.object(sc, "OPTIONAL_STATE_KEYS", WITHOUT_KEY):
            with self.assertRaises(sc.Refused) as cm:
                self.run_hb()
        self.assertIn("guardrail_state not written", str(cm.exception))

    def test_no_replay_folder_is_a_note(self):
        self.replay = os.path.join(self.tmp, "nowhere")
        plan, _files, calls = self.run_hb(apply=False)
        self.assertEqual(plan["errors"], [])
        self.assertTrue(any("no replayed ledger" in n for n in plan["notes"]))
        self.assertEqual(self.pages(calls), [])

    def test_a_bad_mode_is_an_error_and_runs_the_dry_run(self):
        plan, _files, _calls = self.run_hb(apply=False, MKT_GUARDRAILS_MODE="Live")
        self.assertIn("MKT_GUARDRAILS_MODE must be dry-run or live; using dry-run", plan["errors"])
        self.assertEqual(plan["guardrails"]["mode"], "dry-run")

    def test_an_evaluation_fault_does_not_stop_the_other_checks(self):
        with mock.patch.object(ge, "evaluate", side_effect=KeyError("x")):
            plan, _files, _calls = self.run_hb(apply=False)
        self.assertIn("guardrails: evaluation failed (KeyError)", plan["errors"])
        self.assertIsNotNone(plan["runs"])
        self.assertIsNone(plan["guardrails"])

    def test_live_mode_reads_the_actions_ledger_on_control_state(self):
        g = s.guardrails_file(self.tmp, {"g18": {"active": "yes"}}, name="live.yaml")
        with open(g, "a", encoding="utf-8") as f:
            f.write(hs.EXPECTED.replace('"07:30"', '"23:59"'))
        self.guardrails = g
        files = dict(self.files)
        files["control-state:control/ledger/actions.md"] = {
            "content": "# Actions ledger\n\n" + s.ACTION_HEAD + s.action_row("2026-10-11T09:00:00Z", "rejected") + "\n",
            "sha": "a1"}
        self.replay = None
        plan, _files, calls = self.run_hb(files=files, apply=False, MKT_GUARDRAILS_MODE="live")
        self.assertIn("repos/acme/mkt/contents/control/ledger/actions.md?ref=control-state",
                      [c["path"] for c in calls])
        self.assertEqual([t["key"] for t in plan["guardrails"]["trips"]], ["g18/dryrun:noop"])
        self.assertEqual(self.pages(calls), ["page: guardrail g18 dryrun:noop 2026-10-12"])
        self.assertEqual(s.lower_calls(self.log), [], "compliance_policy_reviewer's row only pages")


class FifteenMinuteRunTest(Base):
    def test_only_the_15_minute_rows_and_no_other_check(self):
        plan, _files, calls = self.run_hb(HEARTBEAT_SCHEDULE="*/15 * * * *")
        self.assertEqual(plan["schedule"], "15min")
        self.assertEqual((plan["runs"], plan["owner"], plan["kill"]), (None, None, None))
        self.assertFalse([c for c in calls if "/pulls" in c["path"] or "/activity" in c["path"]])
        g = plan["guardrails"]
        self.assertEqual((g["schedule"], g["counts"]["evaluated"], g["counts"]["not-due"]), ("15min", 4, 19))
        self.assertEqual(self.pages(calls), [TITLE])
        self.assertTrue(any("15-minute run" in n for n in plan["notes"]))
        self.assertEqual(plan["errors"], [])

    def test_the_cron_string_picks_the_scope(self):
        for value, scope in (("*/15 * * * *", "15min"), ("47 * * * *", "hourly"), ("", "hourly")):
            with self.subTest(value=value):
                self.assertEqual(hb.Config(now=hb.parse_ts(NOW), env=self.env(HEARTBEAT_SCHEDULE=value)).schedule, scope)


class TakedownTest(Base):
    """(g) now runs in the takedowns step from the dispatch's result, not in check."""

    def result(self, **over):
        res = {"dispatched": [], "done": [], "held": [], "waiting": [], "in_doubt": [], "shut": [], "failed": [],
               "invalid": [], "late": [], "dry_run": False, "marked": False, "ledger": True}
        res.update(over)
        return res

    def fake_run(self, result, code=0):
        def run(argv, **kw):
            self.argv = argv
            return mock.Mock(returncode=code, stdout=json.dumps(result) + "\n")
        return run

    def test_check_no_longer_pages_takedowns(self):
        state = json.loads(self.files[STATE]["content"])
        state["takedowns"] = [{"action_id": "B-2026w42-01", "lane": "dryrun:noop", "reason": "claim",
                               "at": "2026-10-12T08:00:00Z", "by": "owner"}]
        files = dict(self.files)
        files[STATE] = {"content": json.dumps(state), "sha": "st9"}
        _plan, _files, calls = self.run_hb(files=files, apply=False)
        self.assertEqual([t for t in self.pages(calls) if "takedown" in t], [])

    def test_late_and_blocked_takedowns_page_from_the_dispatch_result(self):
        late = [{"action_id": "B-2026w42-01", "lane": "dryrun:noop", "at": "2026-10-12T08:00:00Z", "minutes": 135,
                 "state": "waiting"},
                {"action_id": "bad id!", "lane": "dryrun:noop", "at": "2026-10-12T08:00:00Z", "minutes": 1}]
        shut = [{"action_id": "B-2026w42-04", "lane": "dryrun:noop", "at": "2026-10-12T10:00:00Z",
                 "switch": "MKT_LANE_DRYRUN_NOOP_ENABLED"}]
        root = tempfile.mkdtemp(prefix="mkt-td-root-", dir=self.tmp)
        os.makedirs(os.path.join(root, "scripts", "control"))
        s.write(os.path.join(root, "scripts", "control", "takedown_dispatch.py"), "# stub\n")
        with mock.patch.dict(os.environ, s.clean_env(), clear=True), \
                FakeGh(self.sc.routes(), self.files) as fg, fg.patched():
            cfg = hb.Config(now=hb.parse_ts(NOW), env=self.env())
            out = hb.takedowns(cfg, root=root, run=self.fake_run(self.result(late=late, shut=shut), code=2))
            calls = fg.calls()
        self.assertEqual(self.argv[-3:], ["run", "--workflow", "heartbeat"])
        self.assertEqual(sorted(self.pages(calls)), ["page: takedown blocked B-2026w42-04 2026-10-12",
                                                     "page: takedown late B-2026w42-01 2026-10-12"])
        bodies = {c["body"]["title"]: c["body"]["body"] for c in calls if c["method"] == "POST"}
        self.assertIn("written 135 minutes ago", bodies["page: takedown late B-2026w42-01 2026-10-12"])
        self.assertIn("runbooks/takedown-undo.md", bodies["page: takedown late B-2026w42-01 2026-10-12"])
        blocked = bodies["page: takedown blocked B-2026w42-04 2026-10-12"]
        self.assertIn("`MKT_LANE_DRYRUN_NOOP_ENABLED` is not exactly `true`", blocked)
        self.assertEqual(out["errors"], ["takedown_dispatch.py run --workflow heartbeat failed (exit 2)"])

    def test_a_page_already_opened_today_is_not_opened_again(self):
        late = [{"action_id": "B-2026w42-01", "lane": "dryrun:noop", "at": "2026-10-12T08:00:00Z", "minutes": 135,
                 "state": "live"}]
        root = tempfile.mkdtemp(prefix="mkt-td-root-", dir=self.tmp)
        os.makedirs(os.path.join(root, "scripts", "control"))
        s.write(os.path.join(root, "scripts", "control", "takedown_dispatch.py"), "# stub\n")
        self.sc.issues = [{"number": 3, "title": "page: takedown late B-2026w42-01 2026-10-12",
                                "created_at": "2026-10-12T09:47:00Z"}]
        with mock.patch.dict(os.environ, s.clean_env(), clear=True), \
                FakeGh(self.sc.routes(), self.files) as fg, fg.patched():
            cfg = hb.Config(now=hb.parse_ts(NOW), env=self.env())
            out = hb.takedowns(cfg, root=root, run=self.fake_run(self.result(late=late)))
            calls = fg.calls()
        self.assertEqual(self.pages(calls), [])
        self.assertEqual(out["errors"], [])


class LaneScriptsTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="mkt-guardrails-lanes-")
        self.addCleanup(shutil.rmtree, self.root, True)
        os.makedirs(os.path.join(self.root, "scripts", "control"))
        self.log = os.path.join(self.root, "calls.jsonl")

    def script(self, name, code=0):
        path = os.path.join(self.root, "scripts", "control", name)
        s.write(path, "import json, sys\nwith open(%r, 'a') as f:\n    f.write(json.dumps([%r] + sys.argv[1:]) + '\\n')\n"
                      "sys.exit(%d)\n" % (self.log, name, code))
        return path

    def calls(self):
        return s.lower_calls(self.log)

    def test_absent_scripts_are_nothing_to_do(self):
        with mock.patch.dict(os.environ, s.clean_env(), clear=True):
            self.assertEqual(hb.lanes(env={}, root=self.root), ([], ["t1_digest.py absent: nothing to do"], []))
            self.assertEqual(hb.takedown_dispatch(root=self.root),
                             (None, None, "takedown_dispatch.py absent: nothing to do", None))

    def test_present_scripts_run_with_their_arguments(self):
        self.script("t1_digest.py")
        self.script("takedown_dispatch.py")
        with mock.patch.dict(os.environ, s.clean_env(), clear=True):
            records, notes, errors = hb.lanes(env={}, root=self.root)
            self.assertEqual((notes, errors), ([], []))
            self.assertEqual(records[0]["exit"], 0)
            rec, result, note, err = hb.takedown_dispatch(root=self.root)
            self.assertEqual((rec["exit"], result, note, err), (0, None, None, None))
            # The 15-minute run leaves the daily digest to the hourly run.
            self.assertEqual(hb.lanes(env={"HEARTBEAT_SCHEDULE": "*/15 * * * *"}, root=self.root)[1],
                             ["t1_digest.py waits for the hourly run"])
        self.assertEqual(self.calls(), [["t1_digest.py", "run"], ["takedown_dispatch.py", "run", "--workflow", "heartbeat"]])

    def test_a_failure_is_an_error_and_a_session_is_skipped(self):
        self.script("t1_digest.py", code=2)
        with mock.patch.dict(os.environ, s.clean_env(), clear=True):
            _r, _n, errors = hb.lanes(env={}, root=self.root)
        self.assertEqual(errors, ["t1_digest.py run failed (exit 2)"])
        with mock.patch.dict(os.environ, s.clean_env(CLAUDECODE="1"), clear=True):
            records, notes, errors = hb.lanes(env={}, root=self.root)
        self.assertEqual((records, errors), ([], []))
        self.assertIn("t1_digest.py skipped: CLAUDECODE is set", notes[0])

    def test_apply_no_longer_dispatches_takedowns(self):
        # The dispatch has its own step (heartbeat.py takedowns), which needs no plan file, so a
        # failed check step cannot stop a takedown (review finding F11).
        plan = os.path.join(self.root, "plan.json")
        s.write(plan, json.dumps({"version": 1, "date": "2026-10-12", "errors": []}))
        with mock.patch.object(hb, "apply_plan", side_effect=sc.Refused("no")), \
                mock.patch.object(hb, "takedown_dispatch") as td, \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = hb.main(["apply", plan])
        self.assertEqual(code, 2)
        td.assert_not_called()

    def test_the_takedowns_step_runs_without_a_plan_and_with_a_bad_zone(self):
        self.script("takedown_dispatch.py")
        with mock.patch.object(hb, "takedowns", return_value={"record": None, "result": None, "pages": [],
                                                             "notes": [], "errors": []}) as td, \
                mock.patch.dict(os.environ, s.clean_env(MKT_TZ="Europe/Nowhere", MKT_OWNER_LOGIN="owner-login"),
                                clear=True), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
            code = hb.main(["takedowns"])
        td.assert_called_once()
        self.assertEqual(td.call_args[0][0].tz_name, "UTC")
        self.assertEqual(code, 2, "the bad zone is still an error")
        self.assertIn("Europe/Nowhere", err.getvalue())

    def test_the_lanes_cli(self):
        # CLAUDECODE set: the repository's own t1_digest.py is never started here (no real gh).
        p = subprocess.run([sys.executable, os.path.join(s.ROOT, "scripts", "control", "heartbeat.py"), "lanes"],
                           env=s.clean_env(CLAUDECODE="1"), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True, cwd=self.root, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        if os.path.isfile(os.path.join(s.ROOT, "scripts", "control", "t1_digest.py")):
            self.assertIn("lanes: t1_digest.py skipped: CLAUDECODE is set", p.stdout)
        else:
            self.assertIn("lanes: t1_digest.py absent: nothing to do", p.stdout)
        p = subprocess.run([sys.executable, os.path.join(s.ROOT, "scripts", "control", "heartbeat.py"), "lanes"],
                           env=s.clean_env(CLAUDECODE="1", HEARTBEAT_SCHEDULE="*/15 * * * *"), stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True, cwd=self.root, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("lanes: t1_digest.py waits for the hourly run", p.stdout)


if __name__ == "__main__":
    unittest.main()
