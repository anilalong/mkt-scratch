"""Kill switch: control/kill.yaml parsing, row matching, the 60-second cache, fail closed."""

import json
import os
import shutil
import sys
import tempfile
import unittest

from tests.hooks import support

sys.path.insert(0, os.path.join(support.REPO, "scripts"))
from lib import killswitch  # noqa: E402

POD = {"content_writer": "organic", "seo_strategist": "organic", "head_pmm": "strategy",
       "social_specialist": "organic", "crm_email_push_specialist": "lifecycle"}.get


def rows_of(name):
    with open(support.fixture(name), encoding="utf-8") as f:
        return killswitch.parse(f.read())


class Parse(unittest.TestCase):
    def test_empty_forms(self):
        self.assertEqual(rows_of("kill-empty.yaml"), [])
        self.assertEqual(rows_of("kill-comments-only.yaml"), [])
        self.assertEqual(killswitch.parse(""), [])

    def test_rows(self):
        rows = rows_of("kill-lane-agents.yaml")
        self.assertEqual(rows[0]["scope"], "lane")
        self.assertEqual(rows[0]["agents"], ["social_specialist", "content_writer"])
        self.assertEqual(rows_of("kill-agent.yaml")[0]["target"], "content_writer")

    def test_malformed(self):
        for name in ("kill-malformed.yaml", "kill-unknown-scope.yaml", "kill-rows-blank.yaml",
                     "kill-agent-no-target.yaml", "kill-no-rows-key.yaml"):
            with self.subTest(name=name):
                with self.assertRaises(killswitch.KillUnreadable):
                    rows_of(name)
        for text in ("rows:\n  - all\n", "rows: {}\n", "rows:\n  - scope: pod\n", "\trows: []\n", None):
            with self.subTest(text=text):
                with self.assertRaises(killswitch.KillUnreadable):
                    killswitch.parse(text)


class Matching(unittest.TestCase):
    def match(self, name, agent):
        return killswitch.first_match(rows_of(name), agent, POD) is not None

    def test_all(self):
        self.assertTrue(self.match("kill-all.yaml", None))
        self.assertTrue(self.match("kill-all.yaml", "content_writer"))

    def test_agent(self):
        self.assertTrue(self.match("kill-agent.yaml", "content_writer"))
        self.assertFalse(self.match("kill-agent.yaml", "seo_strategist"))
        self.assertFalse(self.match("kill-agent.yaml", None))

    def test_pod(self):
        self.assertTrue(self.match("kill-pod.yaml", "content_writer"))
        self.assertTrue(self.match("kill-pod.yaml", "seo_strategist"))
        self.assertFalse(self.match("kill-pod.yaml", "head_pmm"))
        self.assertFalse(self.match("kill-pod.yaml", None))
        self.assertFalse(self.match("kill-pod.yaml", "unknown_agent"))

    def test_lane_and_channel(self):
        self.assertTrue(self.match("kill-lane-empty.yaml", None))
        self.assertTrue(self.match("kill-lane-empty.yaml", "head_pmm"))
        self.assertTrue(self.match("kill-lane-agents.yaml", "content_writer"))
        self.assertFalse(self.match("kill-lane-agents.yaml", "head_pmm"))
        self.assertFalse(self.match("kill-lane-agents.yaml", None))
        self.assertTrue(self.match("kill-channel-agents.yaml", "crm_email_push_specialist"))
        self.assertFalse(self.match("kill-channel-agents.yaml", "content_writer"))

    def test_unknown_scope_fails_closed(self):
        self.assertTrue(killswitch.matches({"scope": "galaxy"}, None, POD))

    def test_main_session_counts_as_its_three_roles(self):
        """Regression (review F1 roadmap, F3 claude_code): agent and pod rows never matched the
        main session, which runs Sense (head_analytics), Make (chief_of_staff), Retro and /plan (cmo)."""
        from lib import spec
        pod = lambda a: spec.pod_of(a, support.REPO)  # noqa: E731
        self.assertEqual(killswitch.callers(None), ["chief_of_staff", "head_analytics", "cmo"])
        self.assertEqual(killswitch.callers("content_writer"), ["content_writer"])
        for target in ("head_analytics", "chief_of_staff", "cmo"):
            with self.subTest(target=target):
                row = {"scope": "agent", "target": target}
                self.assertTrue(killswitch.matches(row, None, pod))
                self.assertTrue(killswitch.matches(row, "", pod))
                self.assertFalse(killswitch.matches(row, "content_writer", pod))
                row = {"scope": "pod", "target": pod(target)}
                self.assertTrue(killswitch.matches(row, None, pod))
        self.assertFalse(killswitch.matches({"scope": "agent", "target": "content_writer"}, None, pod))
        self.assertFalse(killswitch.matches({"scope": "pod", "target": "organic"}, None, pod))
        self.assertTrue(killswitch.matches({"scope": "lane", "agents": ["cmo"]}, None, pod))
        self.assertFalse(killswitch.matches({"scope": "lane", "agents": ["content_writer"]}, None, pod))
        self.assertFalse(killswitch.matches({"scope": "agent", "target": ""}, None, pod))


class LoadRows(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mkt-kill-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.calls = []

    def fetch(self, text=None, fail=False):
        def f(slug):
            self.calls.append(slug)
            if fail:
                raise killswitch.KillUnreadable("gh api exited with status 1")
            return text
        return f

    def test_gh_source_and_cache(self):
        rows = killswitch.load_rows("acme/mkt-demo", self.tmp, 1000.0, fetch=self.fetch("rows: []\n"))
        self.assertEqual(rows, [])
        killswitch.load_rows("acme/mkt-demo", self.tmp, 1059.0, fetch=self.fetch("rows: []\n"))
        self.assertEqual(self.calls, ["acme/mkt-demo"])
        killswitch.load_rows("acme/mkt-demo", self.tmp, 1060.0, fetch=self.fetch("rows: []\n"))
        self.assertEqual(len(self.calls), 2)
        path = killswitch.cache_path(self.tmp, "acme/mkt-demo")
        with open(path, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["fetched_at"], 1060.0)

    def test_failure_never_uses_a_stale_cache(self):
        killswitch.load_rows("acme/mkt-demo", self.tmp, 1000.0, fetch=self.fetch("rows: []\n"))
        with self.assertRaises(killswitch.KillUnreadable):
            killswitch.load_rows("acme/mkt-demo", self.tmp, 1100.0, fetch=self.fetch(fail=True))

    def test_future_cache_is_stale(self):
        killswitch.load_rows("acme/mkt-demo", self.tmp, 5000.0, fetch=self.fetch("rows: []\n"))
        with self.assertRaises(killswitch.KillUnreadable):
            killswitch.load_rows("acme/mkt-demo", self.tmp, 1000.0, fetch=self.fetch(fail=True))

    def test_corrupt_cache_is_a_miss(self):
        path = killswitch.cache_path(self.tmp, "acme/mkt-demo")
        with open(path, "w") as f:
            f.write("{not json")
        rows = killswitch.load_rows("acme/mkt-demo", self.tmp, 1000.0,
                                    fetch=self.fetch("rows:\n  - scope: all\n"))
        self.assertEqual(rows[0]["scope"], "all")

    def test_no_slug(self):
        with self.assertRaises(killswitch.KillUnreadable):
            killswitch.load_rows(None, self.tmp, 1000.0, fetch=self.fetch("rows: []\n"))
        self.assertEqual(self.calls, [])

    def test_parse_error_is_not_cached(self):
        with self.assertRaises(killswitch.KillUnreadable):
            killswitch.load_rows("acme/mkt-demo", self.tmp, 1000.0, fetch=self.fetch("rows: [x]\n"))
        self.assertFalse(os.path.exists(killswitch.cache_path(self.tmp, "acme/mkt-demo")))

    def test_gh_missing(self):
        old = os.environ.get("PATH")
        os.environ["PATH"] = self.tmp
        try:
            with self.assertRaises(killswitch.KillUnreadable):
                killswitch.fetch_gh("acme/mkt-demo")
        finally:
            os.environ["PATH"] = old


class KillHook(support.HookTestCase):
    """End to end through hooks.sh with MKT_KILL_FILE."""

    def read(self, agent_type=None, now="1000000000", **env):
        e = self.env(MKT_NOW=now, **env)
        return self.pre("Read", {"file_path": os.path.join(self.root, "CLAUDE.md")}, agent_type=agent_type, env=e)

    def test_empty_rows_allow(self):
        self.assertAllowed(self.read())
        self.set_kill("kill-comments-only.yaml")
        self.assertAllowed(self.read(now="1000000100"))

    def test_all_row_denies_every_tool(self):
        self.set_kill("kill-all.yaml")
        for tool, tool_input in (("Read", {"file_path": "x"}), ("Glob", {"pattern": "*"}),
                                 ("Bash", {"command": "git status"}), ("TodoWrite", {"todos": []}),
                                 ("mcp__analytics__query", {"q": 1})):
            with self.subTest(tool=tool):
                self.assertDenied(self.pre(tool, tool_input, env=self.env(MKT_NOW="1000000000")), "kill-switch")

    def test_agent_row(self):
        self.set_kill("kill-agent.yaml")
        self.assertAllowed(self.read())  # content_writer never runs as the main session
        self.assertDenied(self.read(agent_type="content_writer"), "kill-switch")
        self.assertAllowed(self.read(agent_type="seo_strategist"))

    def test_pod_row(self):
        self.set_kill("kill-pod.yaml")
        self.assertDenied(self.read(agent_type="seo_strategist"), "kill-switch")
        self.assertAllowed(self.read(agent_type="head_pmm"))
        self.assertAllowed(self.read())

    def test_lane_rows(self):
        self.set_kill("kill-lane-empty.yaml")
        self.assertDenied(self.read(), "kill-switch")
        self.set_kill("kill-lane-agents.yaml")
        later = "1000000100"
        self.assertDenied(self.read(agent_type="social_specialist", now=later), "kill-switch")
        self.assertAllowed(self.read(agent_type="head_pmm", now=later))
        self.assertAllowed(self.read(now=later))

    def test_agent_and_pod_rows_stop_the_main_session(self):
        """Regression (review F1 roadmap, F3 claude_code), reproduced through hooks.sh with no agent_type."""
        from lib import spec
        support.write(self.root, "scripts/analytics.sh", "#!/bin/bash\necho {}\n", mode=0o755)
        calls = [
            ("Bash", {"command": 'scripts/analytics.sh hogql "SELECT 1"'}),
            ("Write", {"file_path": os.path.join(self.root, "drafts", "retro", "x.md"), "content": "x"}),
            ("Bash", {"command": "git push origin claude/make/2026-10-20/x"}),
        ]
        now = 1000000000
        self.assertAllowed(self.pre(*calls[0], env=self.env(MKT_NOW=str(now))))
        rows = [("agent", "head_analytics"), ("pod", spec.pod_of("head_analytics", support.REPO)),
                ("agent", "cmo"), ("agent", "chief_of_staff")]
        for scope, target in rows:
            now += 100
            self.set_kill("rows:\n  - scope: %s\n    target: %s\n    reason: drill\n" % (scope, target), raw=True)
            for tool, tool_input in calls:
                with self.subTest(scope=scope, target=target, tool=tool):
                    self.assertDenied(self.pre(tool, tool_input, env=self.env(MKT_NOW=str(now))), "kill-switch")
        # A row for an agent that never runs as the main session leaves the main session alone.
        now += 100
        self.set_kill("rows:\n  - scope: agent\n    target: content_writer\n    reason: drill\n", raw=True)
        self.assertAllowed(self.pre(*calls[0], env=self.env(MKT_NOW=str(now))))
        self.assertDenied(self.pre(*calls[0], agent_type="content_writer", env=self.env(MKT_NOW=str(now))),
                          "kill-switch")

    def test_missing_file_denies(self):
        os.unlink(self.kill_file)
        self.assertDenied(self.read(), "kill-unreadable")

    def test_malformed_files_deny(self):
        for i, name in enumerate(("kill-malformed.yaml", "kill-unknown-scope.yaml", "kill-rows-blank.yaml",
                                  "kill-no-rows-key.yaml")):
            with self.subTest(name=name):
                self.set_kill(name)
                self.assertDenied(self.read(now=str(1000000000 + 100 * i)), "kill-unreadable")

    def test_cache_respects_60_seconds(self):
        self.assertAllowed(self.read(now="1000000000"))
        self.set_kill("kill-all.yaml")
        self.assertAllowed(self.read(now="1000000030"))
        self.assertAllowed(self.read(now="1000000059"))
        self.assertDenied(self.read(now="1000000060"), "kill-switch")
        # Removing the row takes effect after the next refresh too.
        self.set_kill("kill-empty.yaml")
        self.assertDenied(self.read(now="1000000100"), "kill-switch")
        self.assertAllowed(self.read(now="1000000120"))

    def test_kill_applies_to_control_role(self):
        self.set_kill("kill-all.yaml")
        self.assertDenied(self.read(ROLE="control"), "kill-switch")

    def test_owner_local_ignores_kill(self):
        self.set_kill("kill-all.yaml")
        env = self.env(ROLE=None)
        r = self.pre("Read", {"file_path": "x"}, env=env)
        self.assertAllowed(r)
        os.unlink(self.kill_file)
        self.assertAllowed(self.pre("Bash", {"command": "curl https://example.com"}, env=env))
        self.assertFalse(os.path.exists(self.state))
        self.assertFalse(os.path.exists(self.audit_dir))

    def test_pod_row_with_broken_spec_fails_closed(self):
        self.set_kill("kill-pod.yaml")
        support.write(self.root, "design/spec.json", "{not json")
        self.assertDenied(self.read(agent_type="seo_strategist"), "hook-error")


if __name__ == "__main__":
    unittest.main()
