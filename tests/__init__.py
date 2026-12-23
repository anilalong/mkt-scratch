"""The test suite. Every run starts with a gh that refuses (tests/no_gh/gh): GH_BIN points at it and
it comes first on PATH, so a test reaches GitHub only through its own fake (FakeGh puts its own gh
in GH_BIN or first on PATH). Without this, a test that missed its fake would use the real gh of the
machine, with that machine's sign-in, and could write to a real repository (2026-11-08: a lane test
run on a simulated product opened a page on mkt-unplugpdf)."""

import os

_NO_GH_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "no_gh")
os.environ["GH_BIN"] = os.path.join(_NO_GH_DIR, "gh")
if os.environ.get("PATH", "").split(os.pathsep)[0] != _NO_GH_DIR:
    os.environ["PATH"] = _NO_GH_DIR + os.pathsep + os.environ.get("PATH", "")
