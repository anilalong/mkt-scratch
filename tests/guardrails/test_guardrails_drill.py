"""tests/integration/forced_trip_drill.sh: the Phase 4 forced-trip drill on the dry run, run as the
owner runs it (bash, and macOS /bin/bash 3.2 when present), a late start that misses the SLA,
and the refusals."""

import hashlib
import os
import re
import shutil
import subprocess
import unittest

from tests.guardrails import support as s

DRILL = os.path.join(s.ROOT, "tests", "integration", "forced_trip_drill.sh")
SHELLS = ["bash"] + (["/bin/bash"] if os.path.exists("/bin/bash") else [])
LOWER = os.path.join(s.ROOT, "scripts", "control", "lower.py")


def run(argv, env=None, timeout=300):
    p = subprocess.run(argv, env=env if env is not None else s.clean_env(), stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, universal_newlines=True, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def steps(out):
    return dict((m.group(2), m.group(1)) for m in re.finditer(r"^(PASS|FAIL)  (\d) ", out, re.M))


def fixture_digest():
    h = hashlib.sha256()
    for dirpath, _dirs, names in sorted(os.walk(s.FIXTURE)):
        for n in sorted(names):
            with open(os.path.join(dirpath, n), "rb") as f:
                h.update(f.read())
    return h.hexdigest()


@unittest.skipUnless(os.path.isfile(LOWER), "scripts/control/lower.py is not in this checkout")
class DrillPasses(unittest.TestCase):
    def test_every_step_passes(self):
        before = fixture_digest()
        for sh in SHELLS:
            with self.subTest(shell=sh):
                code, out, err = run([sh, DRILL])
                self.assertEqual(code, 0, out + err)
                self.assertEqual(steps(out), {"1": "PASS", "2": "PASS", "3": "PASS", "4": "PASS", "5": "PASS"}, out)
                self.assertIn("Forced trip drill: PASS (5 of 5 steps).", out)
                self.assertIn("PASS  1 green: guardrails_eval.py on the replayed ledger at 2026-10-12T09:55:00Z: "
                              "11 rows evaluated, 0 trips, 0 errors", out)
                self.assertIn("PASS  2 trip: the 2026-10-12T10:15:00Z run fired g03 once on dryrun:noop (6.0 USD "
                              "against 3.95), opened \"page: guardrail g03 dryrun:noop (dry run) 2026-10-12\", "
                              "lower.py paused dryrun-test-1 with --dry-run (exit 0, would pause dryrun-test-1)", out)
                self.assertIn("PASS  3 once: the 2026-10-12T10:30:00Z run: 0 trips, 0 pages, 0 lower.py calls", out)
                self.assertIn("PASS  4 re-arm: the 2026-10-13T00:15:00Z run: re-armed g03/dryrun:noop", out)
                m = re.search(r"^PASS  5 latency: ([0-9.]+) s from the crossing at 2026-10-12T10:05:00Z", out, re.M)
                self.assertIsNotNone(m, out)
                self.assertTrue(600 <= float(m.group(1)) < 660, m.group(1))
                self.assertRegex(out, r"(?m)^\| \d{4}-\d{2}-\d{2} \| Forced trip \| pass \| "
                                      r"tests/integration/forced_trip_drill\.sh: dry run on the replayed ledger; .*"
                                      r"latency [0-9.]+ s, SLA 900 s \|$")
                self.assertNotIn("kept:", out)
        self.assertEqual(fixture_digest(), before, "the drill wrote into the repository")

    def test_a_late_start_misses_the_sla(self):
        code, out, _err = run(["bash", DRILL, "--start-delay", "400"])
        self.assertEqual(code, 1)
        self.assertEqual(steps(out)["5"], "FAIL")
        self.assertIn("Forced trip drill: FAIL (4 of 5 steps passed).", out)

    def test_keep_and_clock(self):
        code, out, err = run(["bash", DRILL, "--keep", "--clock", "2026-10-16T13:20:00Z"])
        self.assertEqual(code, 0, out + err)
        self.assertIn("the 2026-10-16T13:30:00Z run fired g03 once", out)
        path = re.search(r"^kept: (.+)$", out, re.M).group(1).strip()
        try:
            self.assertTrue(os.path.isfile(os.path.join(path, "out", "drill.json")))
            with open(os.path.join(path, "repo", "tests", "fixtures", "guardrails", "replayed-ledger",
                                   "readings.md")) as f:
                self.assertIn("| 2026-10-16T13:20:00Z | dryrun:noop | test | dryrun-test-1 | 5.00 |", f.read())
        finally:
            shutil.rmtree(path, ignore_errors=True)


class DrillRefuses(unittest.TestCase):
    def test_owner_tool_refuses_under_a_role(self):
        for env in ({"ROLE": "doer"}, {"ROLE": "control"}, {"CLAUDE_CODE_REMOTE": "true"}, {"GITHUB_ACTIONS": "true"}):
            with self.subTest(env=env):
                code, out, err = run(["bash", DRILL], env=s.clean_env(**env))
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertIn("owner tool", err)

    def test_refuses_inside_a_claude_code_session(self):
        code, out, err = run(["bash", DRILL], env=s.clean_env(CLAUDECODE="1"))
        self.assertEqual((code, out), (2, ""))
        self.assertIn("refuses inside a Claude Code session", err)

    def test_bad_arguments(self):
        for args, needle in ((["--fast"], "usage"), (["--clock"], "usage"), (["--start-delay", "soon"], "whole number"),
                             (["--clock", "2026-11-12T10:05:00Z"], "inside the replay window"),
                             (["--clock", "2026-10-12T23:40:00Z"], "before 23:30:00"),
                             (["--clock", "2026-10-12T00:00:00Z"], "after 00:00:00")):
            with self.subTest(args=args):
                code, _out, err = run(["bash", DRILL] + args)
                self.assertEqual(code, 2)
                self.assertIn(needle, err)


if __name__ == "__main__":
    unittest.main()
