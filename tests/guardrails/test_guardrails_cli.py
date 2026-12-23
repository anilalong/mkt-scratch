"""guardrails_eval.py evaluate, run as the drill and the owner run it: --replay and --clock, the
edge state in a file, exit codes, and one dry-run call of the real lower.py."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.guardrails import support as s
from tests.repo_state import IN_PRODUCT

SCRIPT = os.path.join(s.ROOT, "scripts", "control", "guardrails_eval.py")
LOWER = os.path.join(s.ROOT, "scripts", "control", "lower.py")


class CliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mkt-guardrails-cli-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.replay = os.path.join(self.tmp, "replayed-ledger")
        shutil.copytree(s.FIXTURE, self.replay)
        with open(os.path.join(self.replay, "readings.md"), "a", encoding="utf-8") as f:
            f.write(s.reading("2026-10-12T10:05:00Z", spend=5.0, campaign="dryrun-test-1") + "\n")
        self.lower = s.stub_lower(self.tmp)
        self.log = os.path.join(self.tmp, "lower.jsonl")

    def run_cli(self, *args, **env):
        e = s.clean_env(STUB_LOWER_LOG=self.log, **env)
        p = subprocess.run([sys.executable, SCRIPT] + list(args), env=e, cwd=self.tmp, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True, timeout=120)
        return p.returncode, p.stdout, p.stderr

    def test_replay_and_clock_print_the_trips(self):
        code, out, err = self.run_cli("evaluate", "--replay", self.replay, "--clock", "2026-10-12T10:15:00Z",
                                      "--lower", self.lower)
        self.assertEqual(code, 0, err)
        res = json.loads(out)
        self.assertEqual((res["mode"], res["clock"], res["ledger_clock"]), ("dry-run", "2026-10-12T10:15:00Z",
                                                                            "2026-10-12T10:15:00Z"))
        self.assertEqual([t["key"] for t in res["trips"]], ["g03/dryrun:noop"])
        # The repository's guardrails.yaml: a product's evaluates g27 too once its threshold is filled.
        self.assertEqual(res["counts"]["evaluated"], s.replay_evaluated() if IN_PRODUCT else 11)
        self.assertEqual(len(s.lower_calls(self.log)), 1)

    def test_the_state_file_carries_the_edges_between_runs(self):
        state = os.path.join(self.tmp, "state.json")
        with open(state, "w") as f:
            f.write(s.layout("state.json"))
        base = ["evaluate", "--replay", self.replay, "--lower", self.lower, "--state", state, "--write-state",
                "--out", os.path.join(self.tmp, "o.json")]
        code, out, err = self.run_cli(*(base + ["--clock", "2026-10-12T10:15:00Z"]))
        self.assertEqual(code, 0, err)
        self.assertIn("1 trips, 0 re-armed, 0 errors", out)
        with open(state) as f:
            doc = json.load(f)
        self.assertEqual(sorted(doc), ["freezes", "guardrail_state", "last_owner_action", "pause_72h", "runs", "takedowns"])
        self.assertEqual(list(doc["guardrail_state"]["dry-run"]), ["g03/dryrun:noop"])
        code, out, _err = self.run_cli(*(base + ["--clock", "2026-10-12T10:30:00Z"]))
        self.assertIn("0 trips, 0 re-armed", out)
        code, out, _err = self.run_cli(*(base + ["--clock", "2026-10-13T00:15:00Z"]))
        self.assertIn("0 trips, 1 re-armed", out)
        with open(state) as f:
            self.assertNotIn("guardrail_state", json.load(f))
        self.assertEqual(len(s.lower_calls(self.log)), 1)

    def test_a_guardrail_state_file(self):
        state = os.path.join(self.tmp, "gs.json")
        code, _out, err = self.run_cli("evaluate", "--replay", self.replay, "--clock", "2026-10-12T10:15:00Z",
                                       "--no-lower", "--state", state, "--write-state")
        self.assertEqual(code, 0, err)
        with open(state) as f:
            self.assertEqual(list(json.load(f)), ["dry-run"])

    def test_exit_codes(self):
        code, _o, err = self.run_cli("evaluate", "--mode", "live", "--replay", self.replay)
        self.assertEqual(code, 1)
        self.assertIn("refused: live mode never reads a replayed ledger", err)
        for args, needle in ((["evaluate", "--clock", "noon"], "--clock"),
                             (["evaluate", "--write-state"], "--write-state needs --state"),
                             (["evaluate", "--zone", "Mars/Olympus"], "MKT_TZ"),
                             ([], "")):
            with self.subTest(args=args):
                code, _o, err = self.run_cli(*args)
                self.assertEqual(code, 2)
                self.assertIn(needle, err)
        code, _o, err = self.run_cli("evaluate", MKT_GUARDRAILS_MODE="LIVE")
        self.assertEqual(code, 2)
        self.assertIn("dry-run or live", err)
        code, out, _err = self.run_cli("evaluate", "--replay", self.replay, "--clock", "2026-10-12T10:15:00Z",
                                       "--lower", self.lower, STUB_LOWER_EXIT="2")
        self.assertEqual(code, 2, "a failed lower.py call makes the run red")
        self.assertIn("lower.py failed", json.loads(out)["errors"][0])

    def test_the_mode_comes_from_the_variable(self):
        # The template's rows (all numeric rows inactive); a product's own file has active rows.
        code, out, err = self.run_cli("evaluate", "--channel-ledger", os.path.join(s.ROOT, "memory", "08-channel-ledger.md"),
                                      "--guardrails", s.guardrails_file(self.tmp), MKT_GUARDRAILS_MODE="live")
        self.assertEqual(code, 0, err)
        res = json.loads(out)
        self.assertEqual((res["mode"], res["replay"], res["trips"]), ("live", None, []))
        self.assertTrue(all(r["status"] in ("inactive", "elsewhere") for r in res["rows"]))

    @unittest.skipUnless(os.path.isfile(LOWER), "scripts/control/lower.py is not in this checkout")
    def test_the_real_lower_py_pauses_the_noop_lane_in_a_dry_run(self):
        """The interface guardrails_eval.py calls: lower.py run --lane --target --pause --reason
        --trust --dry-run, on dryrun:noop, which calls nothing and records what it would do."""
        trust = os.path.join(s.LAYOUT, "trust.yaml")
        code, out, err = self.run_cli("evaluate", "--replay", self.replay, "--clock", "2026-10-12T10:15:00Z",
                                      "--trust", trust)
        self.assertEqual(code, 0, err + out)
        rec = json.loads(out)["trips"][0]["lower"][0]
        self.assertEqual((rec["exit"], rec["dry_run"], rec["script"]), (0, True, "scripts/control/lower.py"))
        self.assertEqual((rec["output"]["op"], rec["output"]["performed"], rec["output"]["target"]),
                         ("pause", False, "dryrun-test-1"))


if __name__ == "__main__":
    unittest.main()
