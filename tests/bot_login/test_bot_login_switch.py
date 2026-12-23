"""scripts/control/switch.py: require_login() and the CLI `switch.py require-var NAME`, with the
variable unset, empty, malformed and valid. The value is never printed."""

import os
import subprocess
import sys
import unittest

from tests.bot_login import support as s

from control import switch  # noqa: E402

SCRIPT = os.path.join(s.CONTROL, "switch.py")


def run_cli(args, value, **extra):
    env = s.with_bot(s.clean_env(**extra), value)
    p = subprocess.run([sys.executable, SCRIPT] + list(args), env=env, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, universal_newlines=True)
    return p.returncode, p.stdout, p.stderr


class LibraryTest(unittest.TestCase):
    def test_valid_login_is_a_github_user_login(self):
        for value in ("anilalong-mkt-bot", "A1", "x", "a" * 39, "Mixed-Case-9", "a-b-c"):
            with self.subTest(value=value):
                self.assertTrue(switch.valid_login(value))
        for value in [v for v in s.MALFORMED] + ["", " x", "x ", None, 7, ["x"]]:
            with self.subTest(value=value):
                self.assertFalse(switch.valid_login(value))

    def test_require_login_every_case(self):
        for label, value, ok in s.cases():
            env = s.with_bot({}, value)
            with self.subTest(case=label):
                if ok:
                    self.assertEqual(switch.require_login(s.VAR, env), value.strip())
                    self.assertIsNone(switch.login_problem(s.VAR, env))
                    continue
                with self.assertRaises(switch.LoginError) as cm:
                    switch.require_login(s.VAR, env)
                e = cm.exception
                self.assertIsInstance(e, ValueError)
                self.assertEqual(e.name, s.VAR)
                expected = switch.MISSING if value is None or not value.strip() else switch.INVALID
                self.assertEqual(e.problem, expected)
                self.assertEqual(switch.login_problem(s.VAR, env), expected)
                self.assertTrue(str(e).startswith(s.VAR + " is not "), str(e))
                self.assertIn("no default" if expected == switch.MISSING else "not a GitHub login", str(e))
                if value and value.strip():
                    self.assertNotIn(value.strip(), str(e))
                self.assertNotIn(s.MARKER, str(e))
                self.assertNotIn("\n", str(e))

    def test_reads_the_process_environment_by_default(self):
        from unittest import mock
        with mock.patch.dict(os.environ, {s.VAR: s.BOT}):
            self.assertEqual(switch.require_login(s.VAR), s.BOT)
        with mock.patch.dict(os.environ, s.clean_env(), clear=True):
            with self.assertRaises(switch.LoginError):
                switch.require_login(s.VAR)

    def test_no_default_anywhere_in_the_module(self):
        self.assertEqual(switch.BOT_VARIABLE, s.VAR)
        with open(os.path.join(s.CONTROL, "switch.py"), encoding="utf-8") as f:
            text = f.read()
        self.assertNotRegex(text, r"(?<![A-Za-z0-9-])mkt-bot(?![A-Za-z0-9-])")


class RequireVarCliTest(unittest.TestCase):
    def test_every_case(self):
        for label, value, ok in s.cases():
            with self.subTest(case=label):
                code, out, err = run_cli(["require-var", s.VAR], value)
                if ok:
                    self.assertEqual(code, 0, out + err)
                    self.assertEqual(out, "%s: set (a GitHub login)\n" % s.VAR)
                    self.assertNotIn(value.strip(), out + err)
                    continue
                self.assertEqual(code, 1, out + err)
                lines = out.splitlines()
                self.assertEqual(len(lines), 1, out)
                missing = value is None or not value.strip()
                title = "%s %s" % (s.VAR, "missing" if missing else "invalid")
                self.assertTrue(lines[0].startswith("::error title=%s::%s is not " % (title, s.VAR)), lines[0])
                self.assertTrue(lines[0].endswith("; nothing ran"), lines[0])
                self.assertIn("runbooks/day0.md step 2", lines[0])
                self.assertNotIn(s.MARKER, out + err)
                if not missing:
                    self.assertNotIn(value.strip(), out + err)

    def test_works_for_another_login_variable_and_ignores_the_switch(self):
        # require-var is independent of MKT_CONTROL_ENABLED and of every other variable.
        code, out, _err = run_cli(["require-var", "MKT_OWNER_LOGIN"], None, MKT_OWNER_LOGIN="owner-login")
        self.assertEqual((code, out), (0, "MKT_OWNER_LOGIN: set (a GitHub login)\n"))
        code, out, _err = run_cli(["require-var", "MKT_OWNER_LOGIN"], s.BOT)
        self.assertEqual(code, 1)
        self.assertIn("::error title=MKT_OWNER_LOGIN missing::", out)
        code, _out, _err = run_cli(["require-var", s.VAR], s.BOT, MKT_CONTROL_ENABLED="false")
        self.assertEqual(code, 0)

    def test_a_bad_name_is_a_usage_error(self):
        for name in ("mkt_bot_login", "MKT BOT", "", "MKT_BOT_LOGIN=x", "::error::x", "A" * 65):
            with self.subTest(name=name):
                code, out, err = run_cli(["require-var", name], s.BOT)
                self.assertEqual(code, 2, out + err)
                self.assertEqual(out, "")
                self.assertNotIn("::", err)
        code, _out, _err = run_cli(["require-var"], s.BOT)
        self.assertEqual(code, 2)

    def test_existing_subcommands_are_unchanged(self):
        code, out, _err = run_cli(["require"], None, MKT_CONTROL_ENABLED="true")
        self.assertEqual((code, out), (0, "control plane: on\n"))
        code, out, _err = run_cli(["require"], s.BOT, MKT_CONTROL_ENABLED="TRUE")
        self.assertEqual(code, 1)
        self.assertIn("control plane not enabled yet", out)
        code, out, _err = run_cli(["require", "--owner"], s.BOT, MKT_CONTROL_ENABLED="true")
        self.assertEqual(code, 1)
        self.assertIn("MKT_OWNER_LOGIN missing", out)
        code, out, _err = run_cli(["status"], None, MKT_CONTROL_ENABLED="true")
        self.assertEqual((code, out), (0, "control plane: on\n"))
        code, _out, _err = run_cli([], None)
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
