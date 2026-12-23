"""Effective role, test overrides, ConfigChange, and fail-closed behaviour of hooks.sh."""

import os
import shutil
import sys
import unittest

from tests.hooks import support

GH_STUB = """#!/bin/bash
printf '%%s\\n' "$*" >> "%(log)s"
%(body)s
"""


class Roles(support.HookTestCase):

    def gh_stub(self, body):
        """Put a fake gh first on PATH. Returns (bin dir, call log path)."""
        bindir = os.path.join(self.tmp, "ghbin")
        os.makedirs(bindir, exist_ok=True)
        log = os.path.join(self.tmp, "gh-calls.log")
        support.write(self.tmp, "ghbin/gh", GH_STUB % {"log": log, "body": body}, mode=0o755)
        return bindir, log

    def remote_env(self, gh_body, **extra):
        bindir, log = self.gh_stub(gh_body)
        env = self.env(**extra)
        env["PATH"] = bindir + os.pathsep + env["PATH"]
        env["CLAUDE_CODE_REMOTE"] = "true"
        env.pop("ROLE", None)
        env["GITHUB_REPOSITORY"] = support.SLUG
        return env, log

    # --- owner-local

    def test_owner_local_passes_everything(self):
        self.set_kill("kill-all.yaml")
        for role in (None, "", "owner", "DOER", "admin"):
            env = self.env(ROLE=role)
            with self.subTest(role=role):
                self.assertAllowed(self.pre("Bash", {"command": "curl https://example.com"}, env=env))
                self.assertAllowed(self.pre("Write", {"file_path": os.path.join(self.root, ".claude/settings.json"),
                                                      "content": "{}"}, env=env))
                self.assertAllowed(self.pre("Agent", {"subagent_type": "general-purpose", "prompt": "x"}, env=env))
                self.assertEqual(self.post("Bash", {"command": "x"}, env=env).code, 0)
                r = self.run_hook("ConfigChange", {"session_id": "s", "source": "project_settings"}, env=env)
                self.assertEqual((r.code, r.stdout), (0, ""))
                self.assertEqual(self.stop(env=env).stdout, "")
        self.assertFalse(os.path.exists(self.state))
        self.assertFalse(os.path.exists(self.audit_dir))
        self.assertEqual(os.listdir(os.path.join(self.root, "ledger", "audit")), [])

    # --- remote without ROLE behaves as doer, and test overrides are ignored

    def test_remote_without_role_is_doer_and_ignores_overrides(self):
        env, log = self.remote_env("echo 'HTTP 404: Not Found' >&2\nexit 1")
        r = self.pre("Read", {"file_path": "x"}, env=env)
        reason = self.assertDenied(r, "kill-unreadable")
        self.assertIn("status 1", reason)
        with open(log) as f:
            calls = f.read().splitlines()
        self.assertEqual(calls, ["api repos/acme/mkt-demo/contents/control/kill.yaml?ref=control-state "
                                 "-H Accept: application/vnd.github.raw"])
        # MKT_STATE_DIR and MKT_AUDIT_DIR were ignored: nothing there.
        self.assertFalse(os.path.exists(self.state))
        self.assertFalse(os.path.exists(self.audit_dir))
        lines = self.audit_lines(os.path.join(self.root, "ledger", "audit"))
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].endswith("\tdeny:kill-unreadable"))

    def test_remote_doer_policy_applies(self):
        env, _ = self.remote_env("printf 'rows: []\\n'")
        self.assertAllowed(self.pre("Bash", {"command": "git status"}, env=env))
        self.assertDenied(self.pre("Bash", {"command": "curl https://example.com"}, env=env), "bash-command")
        self.assertDenied(self.pre("Write", {"file_path": os.path.join(self.root, "scripts/x.sh"), "content": ""},
                                   env=env), "write-path")
        self.assertDenied(self.pre("Agent", {"subagent_type": "general-purpose", "prompt": "x"}, env=env),
                          "agent-type")
        # This copy is not a git repository: state went to ${TMPDIR}/mkt-hooks, not MKT_STATE_DIR.
        self.assertTrue(os.path.isdir(os.path.join(self.tmp, "mkt-hooks")))
        self.assertFalse(os.path.exists(self.state))

    def test_remote_state_lives_in_the_git_dir_not_tmpdir(self):
        """Review of template PR #1, finding M3: code a session runs in the eng sandbox may be able to write $TMPDIR
        (not verified), and the kill cache there is trusted for 60 seconds. In a repository the state is
        <git common dir>/mkt-hooks, which the sandbox denies, and a planted cache in $TMPDIR is never read."""
        support.git_init(self.root)
        planted = os.path.join(self.tmp, "mkt-hooks")
        os.makedirs(planted)
        env, log = self.remote_env("printf 'rows:\\n  - scope: all\\n    reason: stop\\n'")
        # A cache that says "no rows", fresh, for the key the hook would use, in the old place.
        sys.path.insert(0, os.path.join(self.root, "scripts"))
        from lib import killswitch
        import json, time
        with open(killswitch.cache_path(planted, support.SLUG), "w", encoding="utf-8") as f:
            json.dump({"source": "gh", "key": support.SLUG, "fetched_at": time.time(), "rows": []}, f)
        self.assertDenied(self.pre("Read", {"file_path": "x"}, env=env), "kill-switch")
        state = os.path.join(self.root, ".git", "mkt-hooks")
        self.assertTrue(os.path.isfile(killswitch.cache_path(state, support.SLUG)))
        self.assertEqual(os.stat(state).st_mode & 0o777, 0o700)
        self.assertEqual(sorted(os.listdir(planted)), [os.path.basename(killswitch.cache_path(planted, support.SLUG))])

    def test_remote_budget_lives_in_the_common_git_dir_of_a_worktree_too(self):
        support.git_init(self.root)
        env, _log = self.remote_env("printf 'rows: []\\n'")
        self.assertAllowed(self.pre("Read", {"file_path": "x"}, env=env))
        state = os.path.join(self.root, ".git", "mkt-hooks")
        self.assertIn("budget-%s.json" % self.session, os.listdir(state))
        wt = os.path.join(self.tmp, "wt")
        support.git(self.root, "worktree", "add", "-q", "-b", "claude/wt", wt)
        env2 = dict(env, CLAUDE_PROJECT_DIR=os.path.realpath(wt))
        self.assertAllowed(self.pre("Read", {"file_path": "x"}, env=env2, session="sess-wt", cwd=wt))
        self.assertIn("budget-sess-wt.json", os.listdir(state))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "mkt-hooks")), "nothing in $TMPDIR")

    def test_remote_kill_row_from_gh(self):
        env, _ = self.remote_env("printf 'rows:\\n  - scope: all\\n    reason: stop\\n'")
        self.assertDenied(self.pre("Read", {"file_path": "x"}, env=env), "kill-switch")

    def test_github_actions_ignores_overrides(self):
        env, log = self.remote_env("exit 1")
        env.pop("CLAUDE_CODE_REMOTE")
        env["GITHUB_ACTIONS"] = "true"
        env["ROLE"] = "control"
        self.assertDenied(self.pre("Read", {"file_path": "x"}, env=env), "kill-unreadable")
        self.assertTrue(os.path.exists(log))

    def test_remote_without_slug_denies(self):
        env, log = self.remote_env("printf 'rows: []\\n'")
        env.pop("GITHUB_REPOSITORY")
        self.assertDenied(self.pre("Read", {"file_path": "x"}, env=env), "kill-unreadable")
        self.assertFalse(os.path.exists(log))

    def test_remote_gh_missing_denies(self):
        env = self.env(ROLE=None, CLAUDE_CODE_REMOTE="true", GITHUB_REPOSITORY=support.SLUG)
        empty = os.path.join(self.tmp, "nogh")
        os.makedirs(empty)
        env["PATH"] = support.python_bin_dir(self.tmp) + os.pathsep + empty + os.pathsep + "/usr/bin:/bin"
        if shutil.which("gh", path=env["PATH"]):
            self.skipTest("a gh binary is on the system path")
        self.assertDenied(self.pre("Read", {"file_path": "x"}, env=env), "kill-unreadable")

    def test_overrides_need_mkt_hook_test(self):
        env = self.env(MKT_HOOK_TEST=None)
        # Without test mode the kill file is ignored and the slug comes from git: none here.
        self.assertDenied(self.pre("Read", {"file_path": "x"}, env=env), "kill-unreadable")

    def test_mkt_role_is_not_a_role(self):
        env = self.env(ROLE=None, MKT_ROLE="doer")
        self.assertAllowed(self.pre("Bash", {"command": "curl https://example.com"}, env=env))

    # --- ConfigChange

    def config(self, source, env=None):
        data = {"session_id": self.session, "hook_event_name": "ConfigChange", "cwd": self.root}
        if source is not None:
            data["source"] = source
            data["file_path"] = os.path.join(self.root, ".claude", "settings.json")
        return self.run_hook("ConfigChange", data, env=env)

    def test_config_change_blocked_for_doer_and_control(self):
        for role in ("doer", "control"):
            for source in ("user_settings", "project_settings", "local_settings", "skills", "something_new", None):
                with self.subTest(role=role, source=source):
                    r = self.config(source, env=self.env(ROLE=role))
                    self.assertEqual(r.code, 2, r)
                    self.assertIn("config-change", r.stderr)
        self.assertTrue(all(l.endswith("\tdeny:config-change") for l in self.audit_lines()))

    def test_config_change_policy_settings_allowed(self):
        r = self.config("policy_settings")
        self.assertEqual((r.code, r.stdout), (0, ""), r)

    def test_config_change_remote_without_role(self):
        env = self.env(ROLE=None, CLAUDE_CODE_REMOTE="true")
        self.assertEqual(self.config("project_settings", env=env).code, 2)

    # --- input and failure handling

    def test_bad_stdin(self):
        r = self.run_hook("PreToolUse", None, stdin=b"not json")
        self.assertDenied(r, "hook-input")
        r = self.run_hook("PreToolUse", None, stdin=b"[1, 2]")
        self.assertDenied(r, "hook-input")
        self.assertEqual(self.run_hook("ConfigChange", None, stdin=b"{").code, 2)
        self.assertEqual(self.run_hook("Stop", None, stdin=b"{").code, 0)
        self.assertEqual(self.run_hook("PostToolUse", None, stdin=b"").code, 0)
        self.assertDenied(self.pre("", {}), "hook-input")

    def test_missing_lib_fails_closed(self):
        os.unlink(os.path.join(self.root, "scripts", "lib", "killswitch.py"))
        self.assertDenied(self.pre("Read", {"file_path": "x"}), "hook-error")
        self.assertEqual(self.config("project_settings").code, 2)
        self.assertEqual(self.post("Read", {"file_path": "x"}).code, 0)

    def test_python_crash_fails_closed(self):
        support.write(self.root, ".claude/hooks/hooks.py", "this is not python\n")
        r = self.pre("Read", {"file_path": "x"})
        self.assertEqual(r.code, 2, r)
        self.assertIn("hook-error", r.stderr)
        self.assertEqual(self.config("project_settings").code, 2)
        self.assertEqual(self.post("Read", {"file_path": "x"}).code, 0)
        stop = self.stop()
        self.assertEqual((stop.code, stop.stdout), (0, ""))
        # owner-local never runs hooks.py at all
        self.assertAllowed(self.pre("Read", {"file_path": "x"}, env=self.env(ROLE=None)))

    def test_missing_hooks_py_fails_closed(self):
        os.unlink(os.path.join(self.root, ".claude", "hooks", "hooks.py"))
        self.assertEqual(self.pre("Read", {"file_path": "x"}).code, 2)
        self.assertEqual(self.stop().code, 0)

    def test_no_python(self):
        empty = os.path.join(self.tmp, "emptybin")
        os.makedirs(empty)
        for role in ("doer", None):
            env = self.env(ROLE=role)
            env["PATH"] = empty
            with self.subTest(role=role):
                r = self.run_hook("PreToolUse", {"session_id": "s", "tool_name": "Read", "tool_input": {}},
                                  env=env, bash="/bin/bash")
                self.assertDenied(r, "no-python")
                for event in ("PostToolUse", "Stop", "ConfigChange"):
                    r = self.run_hook(event, {"session_id": "s"}, env=env, bash="/bin/bash")
                    self.assertEqual((r.code, r.stdout), (0, ""), r)

    def test_unknown_event_exits_zero(self):
        r = self.run_hook("SessionStart", {"session_id": "s"})
        self.assertEqual((r.code, r.stdout), (0, ""))


if __name__ == "__main__":
    unittest.main()
