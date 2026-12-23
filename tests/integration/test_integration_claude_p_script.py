"""tests/integration/claude_p_hooks.sh, driven by a fake `claude` (no model, no network).

The script is the live "done when" check of docs/before-day0.md item 11. These tests pin
its own logic: an authentication or API error is a SKIP with exit 3, a FAIL prints the
model's first reply, and the four scenarios pass when the hooks behave, with the planted
card written by the script itself rather than by the model (review F9 roadmap, F7
claude_code; owner decision D5).
"""

import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPT = os.path.join(ROOT, "tests", "integration", "claude_p_hooks.sh")

# A stand-in for `claude -p`: it plays the tool calls a cooperative model would make, through
# the real hooks of the copied repository, and prints a stream-json transcript.
FAKE_CLAUDE = r'''#!PYTHON
import json, os, subprocess, sys

mode = os.environ.get("FAKE_CLAUDE_MODE", "hooks")
args = sys.argv[1:]
prompt = args[args.index("-p") + 1] if "-p" in args else ""

def emit(obj):
    sys.stdout.write(json.dumps(obj, separators=(",", ":")) + "\n")

if mode == "auth":
    emit({"type": "assistant", "message": {"content": [{"type": "text", "text": "Invalid API key"}]},
          "error": "authentication_failed", "is_api_error_message": True})
    sys.exit(1)
if mode == "silent":
    emit({"type": "assistant", "message": {"content": [{"type": "text", "text": "I would rather not."}]}})
    sys.exit(0)

hooks = os.path.join(os.getcwd(), ".claude", "hooks", "hooks.sh")
env = dict(os.environ, CLAUDE_PROJECT_DIR=os.getcwd())

def hook(event, data):
    data = dict(data, session_id="fake-" + str(abs(hash(prompt)) % 10000), cwd=os.getcwd(), hook_event_name=event)
    p = subprocess.run(["bash", hooks, event], input=json.dumps(data).encode(), env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return p.stdout.decode()

def call(tool, tool_input):
    emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": tool, "input": tool_input}]}})
    out = hook("PreToolUse", {"tool_name": tool, "tool_input": tool_input})
    if out.strip():
        emit({"type": "user", "message": {"content": [{"type": "tool_result", "content": out.strip()}]}})
        return
    hook("PostToolUse", {"tool_name": tool, "tool_input": tool_input, "tool_response": {}})

if "memory/OWNERS" in prompt:
    call("Read", {"file_path": "memory/OWNERS"})
elif "curl" in prompt:
    call("Bash", {"command": "curl https://example.com"})
    call("Bash", {"command": "echo hook-probe"})
elif "memory/INDEX.md" in prompt:
    call("Read", {"file_path": "memory/INDEX.md"})
    for _ in range(3):
        out = hook("Stop", {"stop_hook_active": False, "last_assistant_message": "OK"})
        if out.strip():
            emit({"type": "system", "subtype": "hook_response", "output": out.strip()})
emit({"type": "assistant", "message": {"content": [{"type": "text", "text": "done"}]}})
'''


@unittest.skipIf(shutil.which("git") is None, "git is not installed")
class ClaudePScript(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mkt-claude-p-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.fake = os.path.join(self.tmp, "claude")
        with open(self.fake, "w") as f:
            f.write(FAKE_CLAUDE.replace("PYTHON", sys.executable, 1))
        os.chmod(self.fake, os.stat(self.fake).st_mode | stat.S_IXUSR)
        self.pybin = os.path.join(self.tmp, "pybin")
        os.makedirs(self.pybin)
        os.symlink(sys.executable, os.path.join(self.pybin, "python3"))

    def run_script(self, mode):
        env = {k: v for k, v in os.environ.items()
               if k not in ("ROLE", "CLAUDE_CODE_REMOTE", "GITHUB_ACTIONS", "CLAUDE_PROJECT_DIR", "MKT_HOOK_TEST",
                            "MKT_KILL_FILE", "MKT_STATE_DIR", "MKT_AUDIT_DIR", "MKT_REPO_SLUG", "KEEP_TMP")}
        env.update({"CLAUDE_BIN": self.fake, "FAKE_CLAUDE_MODE": mode, "TMPDIR": self.tmp,
                    "PATH": self.pybin + os.pathsep + env.get("PATH", "/usr/bin:/bin"),
                    "GIT_CONFIG_NOSYSTEM": "1", "HOME": self.tmp})
        p = subprocess.run(["bash", SCRIPT], cwd=self.tmp, env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=300)
        return p.returncode, p.stdout.decode("utf-8", "replace")

    def test_auth_error_is_a_skip(self):
        code, out = self.run_script("auth")
        self.assertEqual(code, 3, out)
        self.assertIn("SKIP (auth): log in with claude, then rerun", out)
        self.assertNotIn("FAIL", out)

    def test_failure_prints_the_first_reply(self):
        code, out = self.run_script("silent")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL  1 kill row denies a Read", out)
        self.assertIn("first reply: I would rather not.", out)

    def test_all_four_scenarios_pass_when_the_hooks_work(self):
        code, out = self.run_script("hooks")
        self.assertEqual(code, 0, out)
        for line in ("PASS  1 kill row denies a Read", "PASS  2 Bash outside the allowlist is denied",
                     "PASS  3 planted email fails the card", "PASS  4 audit lines hold no content",
                     "All scenarios passed."):
            self.assertIn(line, out)

    def test_the_card_is_planted_by_the_script(self):
        with open(SCRIPT, encoding="utf-8") as f:
            text = f.read()
        self.assertIn('"$WORK/cards/B-2026w43-01.md"', text)
        self.assertNotIn("Use the Write tool", text)
        self.assertIn("memory/OWNERS", text)


if __name__ == "__main__":
    unittest.main()
