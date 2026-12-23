"""scripts/wake.sh: git mv between agents-dormant/ and .claude/agents/ plus the enable list."""

import os
import re
import sys
import tempfile
import unittest

from . import helpers
from .helpers import make_repo, run_script, snapshot

sys.path.insert(0, os.path.join(helpers.ROOT, "scripts"))
from lib import miniyaml  # noqa: E402


class WakeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_repo(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def wake(self, *args):
        return run_script(self.root, "wake.sh", *args)

    def enable(self):
        with open(os.path.join(self.root, "memory/enable-list.yaml")) as f:
            return f.read()

    def test_wake_then_pause(self):
        p = self.wake("wake", "head_organic", "seo_strategist")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("wake head_organic: agents-dormant/head_organic.md -> .claude/agents/head_organic.md", p.stdout)
        self.assertTrue(os.path.isfile(os.path.join(self.root, ".claude/agents/seo_strategist.md")))
        status = helpers.git(self.root, "status", "--porcelain").stdout
        self.assertRegex(status, r"(?m)^R  agents-dormant/head_organic\.md -> \.claude/agents/head_organic\.md$")
        el = miniyaml.loads(self.enable())
        self.assertEqual(el["awake"], ["head_organic", "seo_strategist"])
        self.assertEqual(el["paused"], [])
        self.assertIn("# Owner: cmo.", self.enable())

        p = self.wake("pause", "seo_strategist")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(os.path.isfile(os.path.join(self.root, "agents-dormant/seo_strategist.md")))
        el = miniyaml.loads(self.enable())
        self.assertEqual(el["awake"], ["head_organic"])
        self.assertEqual(el["paused"], ["seo_strategist"])

        p = self.wake("wake", "seo_strategist")
        el = miniyaml.loads(self.enable())
        self.assertEqual(el["awake"], ["head_organic", "seo_strategist"])
        self.assertEqual(el["paused"], [])

    def test_content_unchanged_by_move(self):
        with open(os.path.join(self.root, "agents-dormant/content_writer.md"), "rb") as f:
            before = f.read()
        self.assertEqual(self.wake("wake", "content_writer").returncode, 0)
        with open(os.path.join(self.root, ".claude/agents/content_writer.md"), "rb") as f:
            self.assertEqual(f.read(), before)

    def test_unknown_id_refused_before_any_change(self):
        before = snapshot(self.root)
        p = self.wake("wake", "head_organic", "not_an_agent")
        self.assertEqual(p.returncode, 1)
        self.assertIn("unknown agent id: not_an_agent", p.stderr)
        self.assertEqual(snapshot(self.root), before)

    def test_pause_control_refused(self):
        self.wake("wake", "budget_controller")
        before = snapshot(self.root)
        p = self.wake("pause", "budget_controller")
        self.assertEqual(p.returncode, 1)
        self.assertIn("control agents", p.stderr)
        self.assertEqual(snapshot(self.root), before)

    def test_noops_and_dry_run(self):
        self.assertEqual(self.wake("wake", "cmo").returncode, 0)
        p = self.wake("wake", "cmo")
        self.assertIn("wake cmo: already awake", p.stdout)
        self.assertIn("unchanged memory/enable-list.yaml", p.stdout)
        before = snapshot(self.root)
        p = self.wake("pause", "cmo", "--dry-run")
        self.assertEqual(p.returncode, 0)
        self.assertIn("would pause cmo", p.stdout)
        self.assertIn("would update memory/enable-list.yaml", p.stdout)
        self.assertEqual(snapshot(self.root), before)

    def test_missing_enable_list_is_created(self):
        os.remove(os.path.join(self.root, "memory/enable-list.yaml"))
        self.assertEqual(self.wake("wake", "cmo").returncode, 0)
        el = miniyaml.loads(self.enable())
        self.assertEqual(el["awake"], ["cmo"])
        self.assertEqual(el["canvas_gate"], "no")

    def test_unparseable_enable_list_refused(self):
        helpers.write(self.root, "memory/enable-list.yaml", "awake: [a, b]\n")
        before = snapshot(self.root)
        p = self.wake("wake", "cmo")
        self.assertEqual(p.returncode, 1)
        self.assertEqual(snapshot(self.root), before)

    def test_works_without_git(self):
        with tempfile.TemporaryDirectory() as d:
            root = make_repo(d, git_init=False)
            p = run_script(root, "wake.sh", "wake", "cmo")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("plain rename", p.stdout)
            self.assertTrue(os.path.isfile(os.path.join(root, ".claude/agents/cmo.md")))

    def set_list(self, product_type="Free online tool", phase="", gate="no"):
        helpers.write(self.root, "memory/enable-list.yaml", helpers.ENABLE_LIST_TEMPLATE
                      .replace('product_type: ""', 'product_type: "%s"' % product_type)
                      .replace('phase: ""', 'phase: "%s"' % phase)
                      .replace("canvas_gate: no", "canvas_gate: %s" % gate))

    def test_phase_moves_one_step_forward(self):
        """Regression (review F6, roadmap): no step could advance phase or set canvas_gate."""
        sys.path.insert(0, os.path.join(helpers.ROOT, "scripts"))
        from lib import spec
        names = [ph["name"] for ph in spec.rollout("Free online tool", helpers.ROOT)["phases"]]
        self.set_list(phase=names[0])
        before = self.enable()
        p = self.wake("phase", names[1])
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(miniyaml.loads(self.enable())["phase"], names[1])
        # Only the phase line changed; comments stay.
        changed = [(a, b) for a, b in zip(before.splitlines(), self.enable().splitlines()) if a != b]
        self.assertEqual(len(changed), 1, changed)
        self.assertTrue(changed[0][1].startswith("phase:"))
        self.assertIn("# the rollout phase name", self.enable())
        for bad in (names[0], names[3], "Not a phase"):
            with self.subTest(phase=bad):
                snap = snapshot(self.root)
                p = self.wake("phase", bad)
                self.assertEqual(p.returncode, 1)
                self.assertEqual(snapshot(self.root), snap)
        # Words of the name may come unquoted.
        self.assertEqual(self.wake("phase", *names[2].split()).returncode, 0)
        self.assertEqual(miniyaml.loads(self.enable())["phase"], names[2])

    def test_phase_needs_a_product_type(self):
        p = self.wake("phase", "Foundation")
        self.assertEqual(p.returncode, 1)
        self.assertIn("product_type", p.stderr)

    def test_gate(self):
        self.set_list(phase="x")
        p = self.wake("gate", "yes", "--dry-run")
        self.assertIn("would set canvas_gate: no -> yes", p.stdout)
        self.assertEqual(miniyaml.loads(self.enable())["canvas_gate"], "no")
        self.assertEqual(self.wake("gate", "yes").returncode, 0)
        el = miniyaml.loads(self.enable())
        self.assertEqual((el["canvas_gate"], el["phase"], el["product_type"]), ("yes", "x", "Free online tool"))
        self.assertEqual(self.wake("gate", "maybe").returncode, 1)
        self.assertEqual(self.wake("gate", "yes", "no").returncode, 1)

    def test_file_in_both_places_refused(self):
        helpers.write(self.root, ".claude/agents/cmo.md", "x")
        p = self.wake("wake", "cmo")
        self.assertEqual(p.returncode, 1)
        self.assertTrue(re.search(r"both", p.stderr))


if __name__ == "__main__":
    unittest.main()
