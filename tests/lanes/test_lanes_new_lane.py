"""scripts/new_lane.sh and new_lane.py: the owner tool renders policy/lanes.yaml and the lane workflows
from .github/lane-templates/, byte for byte; --check finds every drift; writes refuse under a role."""

import contextlib
import io
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from unittest import mock

from tests.lanes.support import AGENT, ROOT
from tests.repo_state import seed_read

import new_lane  # noqa: E402  (scripts/ is on sys.path through support)
from lanes import registry  # noqa: E402

DRYRUN = ["--lane", "dryrun:noop", "--adapter", "lanes.dryrun_noop", "--agents", AGENT, "--channel", "dryrun"]
FILES = ("policy/lanes.yaml", ".github/workflows/ship-dryrun-noop.yml", ".github/workflows/undo-dryrun-noop.yml")
NO_ROLE = ("ROLE", "CLAUDE_CODE_REMOTE", "GITHUB_ACTIONS")


def read_bytes(root, rel):
    with open(os.path.join(root, *rel.split("/")), "rb") as f:
        return f.read()


class NewLaneCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="mkt-new-lane-")
        for rel in (".github/lane-templates/ship.yml.tmpl", ".github/lane-templates/undo.yml.tmpl",
                    "design/spec.json", "policy/scopes.yaml"):
            dst = os.path.join(self.root, *rel.split("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy(os.path.join(ROOT, *rel.split("/")), dst)
        os.makedirs(os.path.join(self.root, ".github", "workflows"))

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def main(self, argv, env=None):
        clean = {k: v for k, v in os.environ.items() if k not in NO_ROLE}
        clean.update(env or {})
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, clean, clear=True), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = new_lane.main(list(argv) + ["--root", self.root])
        return code, out.getvalue() + err.getvalue()


class RenderTest(NewLaneCase):
    def test_dryrun_noop_renders_the_committed_files_byte_for_byte(self):
        code, out = self.main(DRYRUN)
        self.assertEqual(code, 0, out)
        for rel in FILES:
            with self.subTest(file=rel):
                # policy/lanes.yaml as shipped: a product adds its own lanes to it.
                want = seed_read(rel, binary=True) if rel == "policy/lanes.yaml" else read_bytes(ROOT, rel)
                self.assertEqual(read_bytes(self.root, rel), want)
        self.assertIn("Lane dryrun:noop is registered and shut", out)
        code, out = self.main(DRYRUN)
        self.assertEqual(code, 0, out)
        self.assertIn("new_lane: nothing changed", out)
        self.assertEqual(self.main(["--check"])[0], 0)

    def test_the_repository_is_clean(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(new_lane.main(["--check"]), 0, out.getvalue())

    def test_the_templates_are_generic(self):
        for name in ("ship.yml.tmpl", "undo.yml.tmpl"):
            with open(os.path.join(ROOT, ".github", "lane-templates", name), encoding="utf-8") as f:
                text = f.read()
            with self.subTest(template=name):
                self.assertNotIn("dryrun", text)
                self.assertNotIn("DRYRUN", text)
                self.assertEqual(set(new_lane._PLACEHOLDER.findall(text)) - {"@@%s@@" % k for k in new_lane.values("a:b")},
                                 set())

    def test_a_second_lane_is_appended_and_the_first_kept(self):
        self.main(DRYRUN)
        first = read_bytes(self.root, ".github/workflows/ship-dryrun-noop.yml")
        code, out = self.main(["--lane", "dryrun:second", "--adapter", "lanes.dryrun_noop", "--agents", AGENT],
                              env={})
        # lanes.dryrun_noop serves dryrun:noop only: refused, nothing written.
        self.assertEqual(code, 1, out)
        self.assertIn("serves the lane dryrun:noop", out)
        self.assertFalse(os.path.exists(os.path.join(self.root, ".github", "workflows", "ship-dryrun-second.yml")))
        self.assertEqual([lane.id for lane in registry.load(self.root)], ["dryrun:noop"])
        self.assertEqual(read_bytes(self.root, ".github/workflows/ship-dryrun-noop.yml"), first)

    def test_undo_no_renders_only_the_ship_workflow_and_removes_the_old_undo(self):
        self.main(DRYRUN)
        code, out = self.main(DRYRUN + ["--undo", "no"])
        self.assertEqual(code, 0, out)
        self.assertIn(".github/workflows/undo-dryrun-noop.yml (removed)", out)
        self.assertFalse(os.path.exists(os.path.join(self.root, ".github", "workflows", "undo-dryrun-noop.yml")))
        self.assertEqual(registry.load(self.root)[0].undo, False)
        self.assertEqual(self.main(["--check"])[0], 0)


class RefusalTest(NewLaneCase):
    def test_writes_refuse_under_a_role(self):
        for name, value in (("ROLE", "doer"), ("ROLE", "control"), ("CLAUDE_CODE_REMOTE", "true"),
                            ("GITHUB_ACTIONS", "true")):
            with self.subTest(env=name):
                code, out = self.main(DRYRUN, env={name: value})
                self.assertEqual(code, 2)
                self.assertIn("owner tool", out)
                self.assertFalse(os.path.exists(os.path.join(self.root, "policy", "lanes.yaml")))
        self.main(DRYRUN)
        self.assertEqual(self.main(["--check"], env={"ROLE": "doer"})[0], 0, "--check runs under a role")

    def test_entries_that_are_refused(self):
        cases = {
            "unknown adapter": ["--lane", "dryrun:noop", "--adapter", "lanes.nothing", "--agents", AGENT],
            "adapter outside lanes": ["--lane", "dryrun:noop", "--adapter", "subprocess", "--agents", AGENT],
            "a control agent": ["--lane", "dryrun:noop", "--adapter", "lanes.dryrun_noop", "--agents", "budget_controller"],
            "an unknown agent": ["--lane", "dryrun:noop", "--adapter", "lanes.dryrun_noop", "--agents", "nobody"],
            "a live lane without a grant": ["--lane", "reddit:wl", "--adapter", "lanes.dryrun_noop", "--agents", AGENT],
            "a bad channel": DRYRUN[:-1] + ["Paid Social"],
        }
        for name, argv in cases.items():
            with self.subTest(case=name):
                code, out = self.main(argv)
                self.assertEqual(code, 1, out)
                self.assertIn("refused", out)
                self.assertFalse(os.path.exists(os.path.join(self.root, "policy", "lanes.yaml")))
        for argv in (["--lane", "Not A Lane", "--adapter", "lanes.dryrun_noop", "--agents", AGENT],
                     ["--lane", "dryrun:noop"]):
            self.assertEqual(self.main(argv)[0], 2)


class CheckTest(NewLaneCase):
    def setUp(self):
        NewLaneCase.setUp(self)
        self.assertEqual(self.main(DRYRUN)[0], 0)

    def edit(self, rel, fn):
        path = os.path.join(self.root, *rel.split("/"))
        with open(path, encoding="utf-8") as f:
            text = f.read()
        with open(path, "w", encoding="utf-8") as f:
            f.write(fn(text))

    def assertDrift(self, needle):
        code, out = self.main(["--check"])
        self.assertEqual(code, 1, out)
        self.assertIn(needle, out)

    def test_a_hand_edit_of_a_workflow(self):
        self.edit(".github/workflows/ship-dryrun-noop.yml", lambda t: t.replace("timeout-minutes: 10", "timeout-minutes: 30"))
        self.assertDrift(".github/workflows/ship-dryrun-noop.yml differs from its rendering")

    def test_a_missing_workflow(self):
        os.remove(os.path.join(self.root, ".github", "workflows", "undo-dryrun-noop.yml"))
        self.assertDrift(".github/workflows/undo-dryrun-noop.yml is missing")

    def test_a_workflow_of_no_lane(self):
        shutil.copy(os.path.join(self.root, ".github", "workflows", "ship-dryrun-noop.yml"),
                    os.path.join(self.root, ".github", "workflows", "ship-reddit-wl.yml"))
        self.assertDrift(".github/workflows/ship-reddit-wl.yml belongs to no lane")

    def test_a_hand_edit_of_the_registry(self):
        self.edit("policy/lanes.yaml", lambda t: t + "# a note\n")
        self.assertDrift("policy/lanes.yaml is not in the form new_lane.sh writes")
        self.edit("policy/lanes.yaml", lambda t: t.replace("environment: lane-dryrun-noop", "environment: production"))
        self.assertDrift("environment must be lane-dryrun-noop")

    def test_a_template_change_shows_as_drift_until_rendered(self):
        self.edit(".github/lane-templates/ship.yml.tmpl", lambda t: t.replace("timeout-minutes: 10", "timeout-minutes: 12"))
        self.assertDrift("ship-dryrun-noop.yml differs from its rendering")
        self.assertEqual(self.main(DRYRUN)[0], 0)
        self.assertEqual(self.main(["--check"])[0], 0)
        self.edit(".github/lane-templates/undo.yml.tmpl", lambda t: t + "# @@NOT_A_NAME@@\n")
        self.assertDrift("unknown placeholders")


class WrapperTest(unittest.TestCase):
    def test_the_wrapper(self):
        path = os.path.join(ROOT, "scripts", "new_lane.sh")
        self.assertTrue(os.stat(path).st_mode & stat.S_IXUSR)
        self.assertTrue(os.stat(os.path.join(ROOT, "scripts", "new_lane.py")).st_mode & stat.S_IXUSR)
        with open(path, encoding="utf-8") as f:
            self.assertTrue(f.readline().startswith("#!/bin/bash"))
        p = subprocess.run(["bash", path, "--check"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           universal_newlines=True)
        self.assertEqual(p.returncode, 0, p.stdout)
        env = {k: v for k, v in os.environ.items() if k not in NO_ROLE}
        env["ROLE"] = "doer"
        p = subprocess.run(["bash", path] + DRYRUN, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           universal_newlines=True, env=env)
        self.assertEqual(p.returncode, 2, p.stdout)


if __name__ == "__main__":
    unittest.main()
