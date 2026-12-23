"""Per-session budget (doer only): deny the 401st call and every call 45 minutes after the first."""

import json
import os
import subprocess
import sys
import unittest

from tests.hooks import support

T0 = 1000000000


class BudgetHook(support.HookTestCase):

    def budget_file(self, session=None):
        return os.path.join(self.state, "budget-%s.json" % (session or self.session))

    def seed(self, count, first=T0, session=None):
        os.makedirs(self.state, exist_ok=True)
        with open(self.budget_file(session), "w") as f:
            json.dump({"first": first, "count": count}, f)

    def call(self, now=T0, **kw):
        return self.pre("Glob", {"pattern": "cards/*.md"}, env=self.env(MKT_NOW=str(now)), **kw)

    def test_400_calls_then_deny(self):
        self.seed(398)
        self.assertAllowed(self.call())          # call 399
        self.assertAllowed(self.call())          # call 400
        reason = self.assertDenied(self.call(), "budget")   # call 401
        self.assertIn("401", reason)
        self.assertDenied(self.call(), "budget")
        with open(self.budget_file()) as f:
            self.assertEqual(json.load(f)["count"], 402)

    def test_45_minutes(self):
        self.assertAllowed(self.call(now=T0))
        self.assertAllowed(self.call(now=T0 + 45 * 60 - 1))
        reason = self.assertDenied(self.call(now=T0 + 45 * 60), "budget")
        self.assertIn("45 minutes", reason)
        self.assertDenied(self.call(now=T0 + 3600), "budget")

    def test_sessions_are_separate(self):
        self.seed(400)
        self.assertDenied(self.call(), "budget")
        self.assertAllowed(self.call(session="another-session"))

    def test_control_role_has_no_budget(self):
        self.seed(5000)
        self.assertAllowed(self.pre("Glob", {"pattern": "*"}, env=self.env(ROLE="control", MKT_NOW=str(T0))))

    def test_missing_session_id_denies(self):
        data = {"hook_event_name": "PreToolUse", "tool_name": "Glob", "tool_input": {"pattern": "*"}, "cwd": self.root}
        self.assertDenied(self.run_hook("PreToolUse", data), "hook-input")

    def test_corrupt_state_denies(self):
        os.makedirs(self.state, exist_ok=True)
        with open(self.budget_file(), "w") as f:
            f.write("{broken")
        self.assertDenied(self.call(), "budget")

    def test_hostile_session_id_stays_in_state_dir(self):
        r = self.call(session="../../../../tmp/evil")
        self.assertAllowed(r)
        names = os.listdir(self.state)
        self.assertIn("budget-____________tmp_evil.json", names)

    def test_parallel_calls_lose_no_counts(self):
        n = 16
        data = json.dumps({
            "session_id": self.session, "cwd": self.root, "hook_event_name": "PreToolUse",
            "tool_name": "Glob", "tool_input": {"pattern": "*"},
        }).encode()
        script = os.path.join(self.root, ".claude", "hooks", "hooks.sh")
        env = self.env(MKT_NOW=str(T0))
        procs = [subprocess.Popen(["bash", script, "PreToolUse"], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
                 for _ in range(n)]
        for p in procs:
            out, err = p.communicate(data, timeout=90)
            self.assertEqual(p.returncode, 0, err)
            self.assertEqual(out.strip(), b"", out)
        with open(self.budget_file()) as f:
            self.assertEqual(json.load(f)["count"], n)


class BudgetInProcess(support.HookTestCase):
    """401 calls through budget_rule itself, without a process per call."""

    def test_exactly_400_allowed(self):
        saved = list(sys.path)
        self.addCleanup(lambda: sys.path.__setitem__(slice(None), saved))
        hooks = support.load_hooks_module(self.root)
        env = self.env(MKT_NOW=str(T0))
        ctx = hooks.Context("PreToolUse", env, hooks.Libs())
        results = [hooks.budget_rule(ctx, "loop-session") for _ in range(401)]
        self.assertTrue(all(r is None for r in results[:400]))
        self.assertEqual(results[400][0], "budget")


if __name__ == "__main__":
    unittest.main()
