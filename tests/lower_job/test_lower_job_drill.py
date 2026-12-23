"""tests/integration/forced_trip_drill.sh end to end, for the lower job's part: after the trip run,
check's planner plans the drill lane in lane-dryrun-noop and the lower job records the pause in
control/ledger/actions.md past a kill row, a lane freeze and pause_72h; the next run plans
nothing; the lower job's latency is within the SLA; the drills.md line says so."""

import os
import re
import subprocess
import unittest

from tests.lower_job import support as s

DRILL = os.path.join(s.ROOT, "tests", "integration", "forced_trip_drill.sh")


def run(argv):
    p = subprocess.run(argv, env=s.clean_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       universal_newlines=True, timeout=300)
    return p.returncode, p.stdout, p.stderr


class DrillLowerJobTest(unittest.TestCase):
    def test_the_lower_job_path(self):
        code, out, err = run(["bash", DRILL])
        self.assertEqual(code, 0, out + err)
        self.assertIn("Forced trip drill: PASS (5 of 5 steps).", out)
        self.assertRegex(out, r"(?m)^PASS  2 trip: .*; the lower job \(lane-dryrun-noop\) recorded the pause as "
                              r"lower-[0-9a-f]{12} in control/ledger/actions\.md, with a kill row, a lane freeze and "
                              r"pause_72h in control-state$")
        self.assertIn("PASS  3 once: the 2026-10-12T10:30:00Z run: 0 trips, 0 pages, 0 lower.py calls, "
                      "0 lower-job lanes", out)
        m = re.search(r"(?m)^PASS  5 latency: .*; ([0-9.]+) s to the end of the lower job's pause", out)
        self.assertIsNotNone(m, out)
        self.assertTrue(600 <= float(m.group(1)) < 660, m.group(1))
        self.assertRegex(out, r"(?m)^\| \d{4}-\d{2}-\d{2} \| Forced trip \| pass \| .*the lower job "
                              r"\(lane-dryrun-noop\) recorded the pause .* past a kill row, a lane freeze and "
                              r"pause_72h .*latency [0-9.]+ s, SLA 900 s \|$")

    def test_a_late_start_misses_the_sla_for_the_lower_job_too(self):
        code, out, _err = run(["bash", DRILL, "--start-delay", "400"])
        self.assertEqual(code, 1)
        m = re.search(r"(?m)^FAIL  5 latency: .*; ([0-9.]+) s to the end of the lower job's pause", out)
        self.assertIsNotNone(m, out)
        self.assertGreater(float(m.group(1)), 900)
        self.assertRegex(out, r"(?m)^PASS  2 trip: .*the lower job", "the job still pauses when it is late")

    def test_the_drill_refuses_in_a_session(self):
        p = subprocess.run(["bash", DRILL], env=s.clean_env(CLAUDECODE="1"), stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual((p.returncode, p.stdout), (2, ""))


if __name__ == "__main__":
    unittest.main()
