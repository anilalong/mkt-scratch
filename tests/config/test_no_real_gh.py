"""tests/__init__.py: every test run starts with a gh that refuses, so no test reaches the real GitHub."""

import os
import shutil
import subprocess
import unittest

STUB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "no_gh", "gh")


class NoRealGhTest(unittest.TestCase):
    def test_gh_bin_and_path_point_at_the_refusing_stub(self):
        self.assertEqual(os.environ.get("GH_BIN"), STUB)
        self.assertEqual(shutil.which("gh"), STUB)

    def test_the_stub_refuses_and_says_why(self):
        p = subprocess.run([STUB, "api", "repos/x/y/issues", "--method", "POST"], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=10)
        self.assertEqual(p.returncode, 97)
        self.assertEqual(p.stdout, b"")
        self.assertIn(b"never call the real GitHub", p.stderr)

    def test_the_stub_is_executable(self):
        self.assertTrue(os.access(STUB, os.X_OK))
