"""scripts/control/limits.py (the model limits of docs/CONTRACTS.md 16.2) and scripts/control/switch.py
(the control-plane switch MKT_CONTROL_ENABLED): defaults, fallbacks, ceilings, step outputs, and
the exact `true`."""

import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CONTROL = os.path.join(ROOT, "scripts", "control")
if os.path.join(ROOT, "scripts") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "scripts"))

from control import limits, switch  # noqa: E402

TODAY = {"check": (40, "2.00", 20), "premortem": (20, "1.00", 15), "sweep": (40, "3.00", 30),
         "scorecard": (40, "3.00", 30)}


def run(script, args, env):
    base = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8"}
    base.update(env)
    out = os.path.join(tempfile.mkdtemp(prefix="mkt-limits-"), "output")
    open(out, "w").close()
    base["GITHUB_OUTPUT"] = out
    p = subprocess.run([sys.executable, os.path.join(CONTROL, script)] + list(args), env=base,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
    with open(out, encoding="utf-8") as f:
        outputs = dict(line.rstrip("\n").split("=", 1) for line in f if "=" in line)
    return p.returncode, p.stdout, p.stderr, outputs


class LimitsTest(unittest.TestCase):
    def test_defaults_are_todays_values(self):
        self.assertEqual(limits.JOBS, ("check", "premortem", "sweep", "scorecard"))
        for job, (turns, budget, minutes) in TODAY.items():
            with self.subTest(job=job):
                values, warnings = limits.resolve(job, {})
                self.assertEqual(values, {"max_turns": turns, "max_budget_usd": budget, "timeout_minutes": minutes,
                                          "timeout_seconds": minutes * 60})
                self.assertEqual(warnings, [])

    def test_variable_names(self):
        self.assertEqual(limits.variable_names("check"), {
            "max_turns": "MKT_CHECK_MAX_TURNS", "max_budget_usd": "MKT_CHECK_MAX_BUDGET_USD",
            "timeout_minutes": "MKT_CHECK_TIMEOUT_MINUTES"})
        self.assertEqual(limits.variable_names("scorecard")["max_turns"], "MKT_SCORECARD_MAX_TURNS")
        with self.assertRaises(ValueError):
            limits.variable_names("review")

    def test_valid_values_are_used(self):
        env = {"MKT_SWEEP_MAX_TURNS": "12", "MKT_SWEEP_MAX_BUDGET_USD": "0.5", "MKT_SWEEP_TIMEOUT_MINUTES": " 7 "}
        values, warnings = limits.resolve("sweep", env)
        self.assertEqual(values, {"max_turns": 12, "max_budget_usd": "0.50", "timeout_minutes": 7,
                                  "timeout_seconds": 420})
        self.assertEqual(warnings, [])
        values, _w = limits.resolve("sweep", {"MKT_SWEEP_MAX_BUDGET_USD": "4"})
        self.assertEqual(values["max_budget_usd"], "4.00")

    def test_ceilings_clamp(self):
        self.assertEqual(limits.CEILINGS, {"max_turns": 60, "max_budget_usd": "5.00", "timeout_minutes": 45})
        env = {"MKT_CHECK_MAX_TURNS": "61", "MKT_CHECK_MAX_BUDGET_USD": "5.01", "MKT_CHECK_TIMEOUT_MINUTES": "999999"}
        values, warnings = limits.resolve("check", env)
        self.assertEqual(values, {"max_turns": 60, "max_budget_usd": "5.00", "timeout_minutes": 45,
                                  "timeout_seconds": 2700})
        self.assertEqual(len(warnings), 3)
        for w in warnings:
            self.assertIn("above the ceiling", w)
        values, warnings = limits.resolve("check", {"MKT_CHECK_MAX_TURNS": "60", "MKT_CHECK_MAX_BUDGET_USD": "5.00",
                                                    "MKT_CHECK_TIMEOUT_MINUTES": "45"})
        self.assertEqual((values["max_turns"], values["max_budget_usd"], values["timeout_minutes"]), (60, "5.00", 45))
        self.assertEqual(warnings, [], "the ceiling itself is allowed")

    def test_bad_values_fall_back_to_the_default(self):
        bad = ["0", "-1", "1.5", "4O", "1e3", "$(id)", "40; rm -rf /", "0x10", "+5", "NaN", "inf",
               "٤٠", "1234567"]
        for raw in bad:
            with self.subTest(raw=raw):
                values, warnings = limits.resolve("premortem", {"MKT_PREMORTEM_MAX_TURNS": raw,
                                                                "MKT_PREMORTEM_TIMEOUT_MINUTES": raw})
                self.assertEqual((values["max_turns"], values["timeout_minutes"]), (20, 15))
                self.assertEqual(len(warnings), 2)
                for w in warnings:
                    if len(raw) > 3:
                        self.assertNotIn(raw, w, "the value is never echoed")
        for raw in ("0", "0.00", "0.001", "1.234", ".5", "5.", "1,5", "-2", "$(id)", "1e1", "NaN"):
            with self.subTest(budget=raw):
                values, warnings = limits.resolve("premortem", {"MKT_PREMORTEM_MAX_BUDGET_USD": raw})
                self.assertEqual(values["max_budget_usd"], "1.00")
                self.assertEqual(len(warnings), 1)
                self.assertIn("MKT_PREMORTEM_MAX_BUDGET_USD", warnings[0])

    def test_cli_writes_the_step_outputs(self):
        code, out, err, outputs = run("limits.py", ["scorecard"], {"MKT_SCORECARD_MAX_TURNS": "25"})
        self.assertEqual(code, 0, err)
        self.assertEqual(outputs, {"max_turns": "25", "max_budget_usd": "3.00", "timeout_minutes": "30",
                                   "timeout_seconds": "1800"})
        self.assertIn("limits scorecard: max_turns=25 max_budget_usd=3.00 timeout_minutes=30", out)

    def test_cli_warns_without_echoing_a_workflow_command(self):
        evil = "::set-env name=X::y"
        code, out, err, outputs = run("limits.py", ["check"], {"MKT_CHECK_MAX_TURNS": evil,
                                                               "MKT_CHECK_MAX_BUDGET_USD": "9"})
        self.assertEqual(code, 0, err)
        self.assertNotIn("set-env", out)
        self.assertEqual(len(re.findall(r"^::warning title=model limits::", out, re.M)), 2)
        self.assertEqual((outputs["max_turns"], outputs["max_budget_usd"]), ("40", "5.00"))

    def test_cli_refuses_an_unknown_job(self):
        code, out, err, outputs = run("limits.py", ["review"], {})
        self.assertEqual(code, 2)
        self.assertEqual(outputs, {})

    def test_job_timeout_leaves_room_for_the_upload(self):
        self.assertGreaterEqual(limits.JOB_TIMEOUT_MINUTES * 60, limits.CEILINGS["timeout_minutes"] * 60 + 300)

    def test_run_model_refuses_the_same_ceilings(self):
        with open(os.path.join(CONTROL, "run_model.sh"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("MAX_TURNS_CEILING=%d" % limits.CEILINGS["max_turns"], text)
        self.assertIn("MAX_BUDGET_CEILING=%d" % int(float(limits.CEILINGS["max_budget_usd"])), text)
        self.assertIn("MAX_TIMEOUT_CEILING=%d" % (limits.CEILINGS["timeout_minutes"] * 60), text)


class SwitchTest(unittest.TestCase):
    def test_only_exactly_true_is_on(self):
        self.assertTrue(switch.enabled({"MKT_CONTROL_ENABLED": "true"}))
        for value in (None, "", "false", "TRUE", "True", " true", "true ", "true\n", "1", "yes", "on"):
            with self.subTest(value=value):
                env = {} if value is None else {"MKT_CONTROL_ENABLED": value}
                self.assertFalse(switch.enabled(env))

    def test_require(self):
        code, out, err, _o = run("switch.py", ["require"], {"MKT_CONTROL_ENABLED": "true"})
        self.assertEqual(code, 0, err)
        for value in ("", "TRUE", "false"):
            with self.subTest(value=value):
                code, out, err, _o = run("switch.py", ["require"], {"MKT_CONTROL_ENABLED": value})
                self.assertEqual(code, 1)
                self.assertRegex(out, r"^::error title=control plane off::control plane not enabled yet")
                self.assertEqual(len(out.strip().splitlines()), 1)

    def test_require_owner(self):
        code, out, err, _o = run("switch.py", ["require", "--owner"], {"MKT_CONTROL_ENABLED": "true"})
        self.assertEqual(code, 1)
        self.assertIn("MKT_OWNER_LOGIN is not set", out)
        code, out, err, _o = run("switch.py", ["require", "--owner"], {"MKT_CONTROL_ENABLED": "true",
                                                                       "MKT_OWNER_LOGIN": "owner-login"})
        self.assertEqual(code, 0, out)
        self.assertNotIn("owner-login", out)

    def test_status_sets_the_output_and_never_echoes_the_value(self):
        code, out, err, outputs = run("switch.py", ["status"], {"MKT_CONTROL_ENABLED": "::stop-commands::x"})
        self.assertEqual((code, outputs), (0, {"enabled": "false"}))
        self.assertNotIn("stop-commands", out)
        code, out, err, outputs = run("switch.py", ["status"], {"MKT_CONTROL_ENABLED": "true"})
        self.assertEqual(outputs, {"enabled": "true"})

    def test_scripts_are_executable(self):
        for name in ("limits.py", "switch.py"):
            path = os.path.join(CONTROL, name)
            self.assertTrue(os.stat(path).st_mode & stat.S_IXUSR, name)
            with open(path, encoding="utf-8") as f:
                self.assertTrue(f.readline().startswith("#!"))


if __name__ == "__main__":
    unittest.main()
