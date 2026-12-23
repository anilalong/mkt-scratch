"""scripts/control/run_model.sh with a fake claude (never the real one): flags, environment
scrubbing, run.json, failures that still exit 0, timeouts, setup errors, install or reuse."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from tests.control_lib import fakes

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
PROMPT = "# control-check\n\nReview the bundle and write .mkt/control/control-check.json.\n"
SYSTEM_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"


class RunModelCase(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="mkt-run-model-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.root, "scripts", "control"))
        self.script = os.path.join(self.root, "scripts", "control", "run_model.sh")
        shutil.copy2(os.path.join(ROOT, "scripts", "control", "run_model.sh"), self.script)
        self.control = os.path.join(self.root, ".mkt", "control")
        os.makedirs(self.control)
        with open(os.path.join(self.root, ".gitignore"), "w") as f:
            f.write(".mkt/\n")
        with open(os.path.join(self.control, "prompt.md"), "w") as f:
            f.write(PROMPT)
        genv = {"PATH": SYSTEM_PATH, "HOME": self.tmp, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
        subprocess.run(["git", "init", "-q", self.root], env=genv, check=True)
        self.bin = os.path.join(self.tmp, "bin")
        self.pybin = os.path.join(self.tmp, "pybin")
        os.makedirs(self.bin)
        os.makedirs(self.pybin)
        os.symlink(sys.executable, os.path.join(self.pybin, "python3"))
        self.claude = fakes.write_fake_claude(self.bin)
        self.log = os.path.join(self.tmp, "claude.jsonl")
        self.verdict = os.path.join(self.control, "control-check.json")

    def env(self, path_dirs=None, **extra):
        dirs = path_dirs if path_dirs is not None else [self.pybin]
        path = os.pathsep.join(dirs + [SYSTEM_PATH])
        for name in ("claude", "npm"):
            found = shutil.which(name, path=path)
            if found and not found.startswith(self.tmp):
                self.skipTest("a real %s is on the system PATH (%s); the test never runs it" % (name, found))
        env = {
            "PATH": path, "HOME": self.tmp, "TMPDIR": self.tmp, "LANG": "C",
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
            "ANTHROPIC_API_KEY": "test-key-not-real", "GH_TOKEN": "test-gh-not-real",
            "FAKE_CLAUDE_LOG": self.log, "CLAUDE_BIN": self.claude,
            "FAKE_CLAUDE_TARGET": self.verdict, "FAKE_CLAUDE_FIXTURE": os.path.join(FIXTURES, "control-check.json"),
        }
        for k, v in extra.items():
            if v is None:
                env.pop(k, None)
            else:
                env[k] = v
        return env

    def run_model(self, env, *args):
        argv = ["bash", self.script] + list(args or ("--name", "control-check", "--max-turns", "30",
                                                     "--max-budget-usd", "1.50"))
        return subprocess.run(argv, env=env, capture_output=True, text=True, timeout=120, cwd=self.tmp)

    def runs(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [json.loads(line) for line in f if line.strip()]

    def run_json(self):
        with open(os.path.join(self.control, "run.json")) as f:
            return json.load(f)


class RunTest(RunModelCase):
    def test_flags_environment_and_run_json(self):
        env = self.env(CLAUDE_CODE_SIMPLE="1", CLAUDE_CODE_ENTRYPOINT="cli", CLAUDECODE="1",
                       CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH="3", CLAUDE_CODE_DISABLE_AUTO_MEMORY="0",
                       CLAUDE_PROJECT_DIR="/elsewhere", ROLE="doer", MKT_HOOK_TEST="1", MKT_KILL_FILE="/tmp/k",
                       MKT_STATE_DIR="/tmp/s", MKT_AUDIT_DIR="/tmp/a", MKT_NOW="1", MKT_REPO_SLUG="x/y",
                       MKT_CONTROL_MODEL="claude-sonnet-4-5", MKT_TZ="Europe/Berlin")
        p = self.run_model(env)
        self.assertEqual(p.returncode, 0, p.stderr)
        runs = self.runs()
        self.assertEqual(len(runs), 1)
        r = runs[0]
        self.assertEqual(r["argv"], ["-p", "--setting-sources", "project", "--permission-mode", "dontAsk",
                                     "--allowedTools", "Read,Grep,Glob,Agent,Write", "--model", "claude-sonnet-4-5",
                                     "--max-turns", "30", "--max-budget-usd", "1.50", "--output-format", "json"])
        self.assertEqual(r["env"], {"ROLE": "control", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
                                    "CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH": "1", "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1",
                                    "DISABLE_AUTOUPDATER": "1",
                                    "CLAUDE_BIN": self.claude, "MKT_CONTROL_MODEL": "claude-sonnet-4-5",
                                    "MKT_TZ": "Europe/Berlin"})
        self.assertTrue(r["has_api_key"])
        self.assertTrue(r["has_gh_token"])
        self.assertEqual(os.path.realpath(r["cwd"]), self.root)
        self.assertEqual(r["stdin"], PROMPT)
        run = self.run_json()
        self.assertEqual(run["name"], "control-check")
        self.assertEqual(run["exit_code"], 0)
        self.assertFalse(run["timed_out"])
        self.assertTrue(run["verdict_present"])
        self.assertEqual(run["verdict_file"], ".mkt/control/control-check.json")
        self.assertEqual(run["claude_version"], "2.1.296")
        self.assertEqual((run["model"], run["max_turns"], run["max_budget_usd"]), ("claude-sonnet-4-5", 30, "1.50"))
        self.assertEqual(run["result"], {"subtype": "success", "is_error": False, "num_turns": 4,
                                         "total_cost_usd": 0.42, "duration_ms": 1234, "session_id": "sess-1"})
        self.assertEqual(run["worktree_changes"], [])
        with open(os.path.join(self.control, "run.json")) as f:
            self.assertNotIn("FINAL TEXT", f.read())
        self.assertNotIn("FINAL TEXT", p.stdout + p.stderr)
        self.assertNotIn("test-key-not-real", p.stdout + p.stderr)
        self.assertIn("verdict=present", p.stdout)
        self.assertEqual(sorted(os.listdir(self.control)), ["control-check.json", "prompt.md", "run.json"])

    def test_model_failure_exits_zero(self):
        p = self.run_model(self.env(FAKE_CLAUDE_EXIT="1", FAKE_CLAUDE_TARGET=None, FAKE_CLAUDE_SUBTYPE="error_max_turns"))
        self.assertEqual(p.returncode, 0, p.stderr)
        run = self.run_json()
        self.assertEqual(run["exit_code"], 1)
        self.assertFalse(run["verdict_present"])
        self.assertEqual(run["result"]["subtype"], "error_max_turns")
        self.assertIn("verdict=MISSING", p.stdout)
        self.assertIn("claude: fake claude: done", p.stdout)

    def test_an_old_verdict_is_removed_first(self):
        with open(self.verdict, "w") as f:
            f.write('{"stale": true}')
        p = self.run_model(self.env(FAKE_CLAUDE_TARGET=None))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertFalse(os.path.exists(self.verdict))
        self.assertFalse(self.run_json()["verdict_present"])

    def test_timeout_stops_the_run(self):
        start = time.time()
        p = self.run_model(self.env(FAKE_CLAUDE_SLEEP="20"), "--name", "control-check", "--max-turns", "5",
                           "--max-budget-usd", "1", "--timeout-seconds", "1")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertLess(time.time() - start, 15)
        run = self.run_json()
        self.assertTrue(run["timed_out"])
        self.assertNotEqual(run["exit_code"], 0)
        self.assertFalse(run["verdict_present"])

    def test_worktree_changes_and_symlinks(self):
        p = self.run_model(self.env(FAKE_CLAUDE_EXTRA=os.path.join(self.root, "planted.md"),
                                    FAKE_CLAUDE_SYMLINK=os.path.join(self.control, "secrets.txt")))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.run_json()["worktree_changes"], ["?? planted.md"])
        self.assertFalse(os.path.lexists(os.path.join(self.control, "secrets.txt")))


class SetupErrorTest(RunModelCase):
    def assertSetupError(self, p, fragment):
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn(fragment, p.stderr)
        self.assertEqual(self.runs(), [])

    def test_bad_arguments(self):
        cases = [
            (("--name", "Control Check", "--max-turns", "30", "--max-budget-usd", "1"), "--name"),
            (("--name", "control-check\nx", "--max-turns", "30", "--max-budget-usd", "1"), "--name"),
            (("--name", "control-check", "--max-turns", "0", "--max-budget-usd", "1"), "--max-turns"),
            (("--name", "control-check", "--max-turns", "3x", "--max-budget-usd", "1"), "--max-turns"),
            (("--name", "control-check", "--max-turns", "30", "--max-budget-usd", "0"), "--max-budget-usd"),
            (("--name", "control-check", "--max-turns", "30", "--max-budget-usd", "1.2.3"), "--max-budget-usd"),
            (("--name", "control-check", "--max-turns", "30", "--max-budget-usd", "$(id)"), "--max-budget-usd"),
            (("--name", "control-check", "--max-turns", "30"), "--max-budget-usd"),
            (("--name",), "needs a value"),
            (("--bogus", "1"), "unknown argument"),
        ]
        for args, fragment in cases:
            with self.subTest(args=args):
                self.assertSetupError(self.run_model(self.env(), *args), fragment)

    def test_hard_ceilings(self):
        """60 turns, 5.00 USD, 2700 seconds (docs/CONTRACTS.md 16.2): above is a setup error, never clamped."""
        over = [
            (("--max-turns", "61", "--max-budget-usd", "1"), "--max-turns must be a whole number from 1 to 60"),
            (("--max-turns", "30", "--max-budget-usd", "5.01"), "--max-budget-usd must be at most 5.00"),
            (("--max-turns", "30", "--max-budget-usd", "6"), "--max-budget-usd must be at most 5.00"),
            (("--max-turns", "30", "--max-budget-usd", "10.00"), "--max-budget-usd must be at most 5.00"),
            (("--max-turns", "30", "--max-budget-usd", "1", "--timeout-seconds", "2701"), "1 to 2700 seconds"),
        ]
        for args, fragment in over:
            with self.subTest(args=args):
                self.assertSetupError(self.run_model(self.env(), "--name", "control-check", *args), fragment)
        self.assertSetupError(self.run_model(self.env(MKT_CONTROL_TIMEOUT_SECONDS="3600"), "--name", "control-check",
                                             "--max-turns", "30", "--max-budget-usd", "1"), "1 to 2700 seconds")
        p = self.run_model(self.env(), "--name", "control-check", "--max-turns", "60", "--max-budget-usd", "5.00",
                           "--timeout-seconds", "2700")
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_bad_environment(self):
        self.assertSetupError(self.run_model(self.env(ANTHROPIC_API_KEY=None)), "ANTHROPIC_API_KEY")
        self.assertSetupError(self.run_model(self.env(MKT_CLAUDE_VERSION="latest")), "MKT_CLAUDE_VERSION")
        self.assertSetupError(self.run_model(self.env(MKT_CONTROL_MODEL="sonnet --dangerously")), "MKT_CONTROL_MODEL")
        self.assertSetupError(self.run_model(self.env(CLAUDE_BIN=os.path.join(self.tmp, "nope"))), "CLAUDE_BIN")

    def test_actions_holds_the_pin_for_claude_bin(self):
        old = fakes.write_fake_claude(self.tmp, name="claude-old", version="2.0.1")
        self.assertSetupError(self.run_model(self.env(CLAUDE_BIN=old, GITHUB_ACTIONS="true")), "expected 2.1.296")
        p = self.run_model(self.env(GITHUB_ACTIONS="true"))
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_missing_prompt(self):
        os.remove(os.path.join(self.control, "prompt.md"))
        self.assertSetupError(self.run_model(self.env()), "prompt.md")

    def test_missing_gh_token_only_warns(self):
        p = self.run_model(self.env(GH_TOKEN=None))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("GH_TOKEN is not set", p.stderr)


class InstallTest(RunModelCase):
    def setUp(self):
        super(InstallTest, self).setUp()
        self.npm_bin = os.path.join(self.tmp, "npmbin")
        self.install_dir = os.path.join(self.tmp, "installed")
        os.makedirs(self.npm_bin)
        os.makedirs(self.install_dir)
        fakes.write_fake_npm(self.npm_bin)
        self.npm_log = os.path.join(self.tmp, "npm.jsonl")

    def install_env(self, path_dirs, **extra):
        return self.env(path_dirs=path_dirs, CLAUDE_BIN=None, FAKE_NPM_LOG=self.npm_log,
                        FAKE_NPM_INSTALL_DIR=self.install_dir, FAKE_NPM_HELPERS=fakes.HELPERS_DIR, **extra)

    def npm_calls(self):
        if not os.path.exists(self.npm_log):
            return []
        with open(self.npm_log) as f:
            return [json.loads(line) for line in f if line.strip()]

    def test_installs_the_pinned_version(self):
        env = self.install_env([self.npm_bin, self.install_dir, self.pybin], MKT_CLAUDE_VERSION="2.1.296")
        p = self.run_model(env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.npm_calls(), [["install", "--global", "--no-audit", "--no-fund", "--loglevel=error",
                                             "@anthropic-ai/claude-code@2.1.296"]])
        self.assertEqual(len(self.runs()), 1)
        self.assertEqual(self.run_json()["claude_version"], "2.1.296")

    def test_reuses_a_matching_claude(self):
        fakes.write_fake_claude(self.install_dir, version="2.1.296")
        p = self.run_model(self.install_env([self.npm_bin, self.install_dir, self.pybin]))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.npm_calls(), [])
        self.assertEqual(len(self.runs()), 1)

    def test_replaces_a_claude_at_another_version(self):
        old_dir = os.path.join(self.tmp, "old")
        os.makedirs(old_dir)
        fakes.write_fake_claude(old_dir, version="2.0.1")
        p = self.run_model(self.install_env([self.npm_bin, self.install_dir, old_dir, self.pybin]))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(len(self.npm_calls()), 1)

    def test_install_failures_are_setup_errors(self):
        p = self.run_model(self.install_env([self.npm_bin, self.install_dir, self.pybin], FAKE_NPM_FAIL="1"))
        self.assertEqual(p.returncode, 2)
        self.assertIn("npm could not install", p.stderr)
        p = self.run_model(self.install_env([self.npm_bin, self.install_dir, self.pybin],
                                            FAKE_NPM_CLAUDE_VERSION="9.9.9"))
        self.assertEqual(p.returncode, 2)
        self.assertIn("expected 2.1.296", p.stderr)
        p = self.run_model(self.install_env([self.pybin]))
        self.assertEqual(p.returncode, 2)
        self.assertIn("npm is not installed", p.stderr)
        self.assertEqual(self.runs(), [])


if __name__ == "__main__":
    unittest.main()
