"""Shared helpers for the hook tests.

Each test gets a minimal copy of the repository (hooks, scripts/lib, design/spec.json
and the doer folders) in a temp directory and drives .claude/hooks/hooks.sh through a
subprocess with JSON on stdin, the way Claude Code does.
"""

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FIXTURES = os.path.join(REPO, "tests", "fixtures", "hooks")
SLUG = "acme/mkt-demo"

DOER_DIRS = (
    "drafts", "briefs", "cards", "actions", "plan", "memory/proposals",
    "inputs/untrusted", "ledger/audit", ".claude/agents", "agents-dormant",
)


def fixture(name):
    return os.path.join(FIXTURES, name)


def make_root(base):
    """Build a minimal repository copy under base and return its real path."""
    root = os.path.join(base, "repo")
    os.makedirs(os.path.join(root, ".claude", "hooks"))
    for name in ("hooks.sh", "hooks.py"):
        shutil.copy2(os.path.join(REPO, ".claude", "hooks", name), os.path.join(root, ".claude", "hooks", name))
    shutil.copy2(os.path.join(REPO, ".claude", "settings.json"), os.path.join(root, ".claude", "settings.json"))
    lib_src = os.path.join(REPO, "scripts", "lib")
    lib_dst = os.path.join(root, "scripts", "lib")
    os.makedirs(lib_dst)
    for name in os.listdir(lib_src):
        if name.endswith(".py"):
            shutil.copy2(os.path.join(lib_src, name), os.path.join(lib_dst, name))
    os.makedirs(os.path.join(root, "design"))
    shutil.copy2(os.path.join(REPO, "design", "spec.json"), os.path.join(root, "design", "spec.json"))
    for d in DOER_DIRS:
        os.makedirs(os.path.join(root, d), exist_ok=True)
    os.makedirs(os.path.join(root, "memory"), exist_ok=True)
    write(root, "scripts/ok.sh", "#!/bin/bash\necho ok\n", mode=0o755)           # not a session script
    write(root, "scripts/card.sh", "#!/bin/bash\necho card\n", mode=0o755)       # on DOER_SCRIPTS
    write(root, "scripts/init_control_state.sh", "#!/bin/bash\necho owner\n", mode=0o755)  # owner tool
    write(root, "scripts/lib/nested.sh", "#!/bin/bash\necho nested\n", mode=0o755)
    write(root, "drafts/evil.sh", "#!/bin/bash\necho evil\n", mode=0o755)
    os.symlink("../drafts/evil.sh", os.path.join(root, "scripts", "link.sh"))
    write(root, "memory/INDEX.md", "# index\n")
    write(root, "CLAUDE.md", "# context\n")
    return os.path.realpath(root)


def write(root, rel, text, mode=None):
    path = os.path.join(root, rel)
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    if mode is not None:
        os.chmod(path, mode)
    return path


def python_bin_dir(base):
    """A directory whose python3 is the interpreter running the tests."""
    d = os.path.join(base, "pybin")
    if not os.path.isdir(d):
        os.makedirs(d)
        os.symlink(sys.executable, os.path.join(d, "python3"))
    return d


def canonical_hash(tool_input):
    text = json.dumps(tool_input, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def git(root, *args, **kw):
    env = dict(os.environ)
    env.update({
        "GIT_CONFIG_NOSYSTEM": "1", "HOME": os.path.dirname(root),
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
    })
    p = subprocess.run(["git", "-C", root] + list(args), stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, env=env, timeout=60)
    if kw.get("check", True) and p.returncode != 0:
        raise AssertionError("git %s failed: %s" % (" ".join(args), p.stderr.decode()))
    return p.stdout.decode().strip()


def ignore_bytecode(root):
    """Keep Python's cache files out of every commit of a test repository, on every branch: GitHub's runner does
    not set PYTHONDONTWRITEBYTECODE, and a branch from a commit before the ignore file would otherwise commit them."""
    path = os.path.join(root, ".git", "info", "exclude")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write("__pycache__/\n*.pyc\n")


def git_init(root):
    git(root, "init", "-q", "-b", "main")
    ignore_bytecode(root)
    git(root, "config", "commit.gpgsign", "false")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")


def load_hooks_module(root):
    """Import <root>/.claude/hooks/hooks.py as a module (for in-process tests)."""
    path = os.path.join(root, ".claude", "hooks", "hooks.py")
    spec = importlib.util.spec_from_file_location("mkt_hooks_under_test_%d" % id(root), path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# Runs hooks.py the way hooks.sh does (python3 -I -B), with an audit hook that logs every file Python opens
# (open(), and io.open_code for imports): argv is <log> <hooks.py> <event>.
OPEN_TRACER = r'''
import os, runpy, sys
log, script = sys.argv[1], sys.argv[2]
seen = []


def hook(event, args):
    if event == "open" and args and isinstance(args[0], (str, bytes)):
        seen.append(os.path.realpath(os.fsdecode(args[0])))


sys.addaudithook(hook)
sys.argv = [script] + sys.argv[3:]
try:
    runpy.run_path(script, run_name="__main__")
finally:
    with open(log, "a", encoding="utf-8") as f:
        f.write("".join(p + "\n" for p in seen))
'''


def _source_of(rel):
    """Python reads a module from lib/__pycache__/x.cpython-312.pyc when that file exists (on a runner that does not
    set PYTHONDONTWRITEBYTECODE, and on a machine that does, only the source): the module is lib/x.py either way."""
    head, _, name = rel.rpartition("/")
    if head.endswith("__pycache__") and name.endswith(".pyc"):
        return head[:-len("__pycache__")] + name.split(".")[0] + ".py"
    return rel


def traced_opens(test, calls):
    """Run each (event, data) of calls through hooks.py under OPEN_TRACER, in test's repository and environment.
    Returns (results, rel): the HookResults, and the sorted paths below test.root that Python opened, relative and
    with / (review of template PR #1, M2: lib.paths.hook_paths must cover what the hooks load)."""
    tracer = os.path.join(test.tmp, "open_tracer.py")
    log = os.path.join(test.tmp, "opens.log")
    with open(tracer, "w", encoding="utf-8") as f:
        f.write(OPEN_TRACER)
    script = os.path.join(test.root, ".claude", "hooks", "hooks.py")
    results = []
    for event, data in calls:
        p = subprocess.run([sys.executable, "-I", "-B", tracer, log, script, event],
                           input=json.dumps(data).encode("utf-8"), env=test.env(), stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=90)
        results.append(HookResult(p))
    with open(log, encoding="utf-8") as f:
        opened = set(line for line in f.read().splitlines() if line)
    prefix = test.root.rstrip(os.sep) + os.sep
    rel = sorted(set(_source_of(p[len(prefix):].replace(os.sep, "/")) for p in opened if p.startswith(prefix)))
    return results, rel


class HookResult(object):
    def __init__(self, proc):
        self.proc = proc
        self.code = proc.returncode
        self.stdout = proc.stdout.decode("utf-8", "replace")
        self.stderr = proc.stderr.decode("utf-8", "replace")

    def json(self):
        text = self.stdout.strip()
        return json.loads(text) if text else None

    def decision(self):
        """('allow', None) or (permissionDecision, reason) for PreToolUse."""
        d = self.json()
        if d is None:
            return "allow", None
        h = d["hookSpecificOutput"]
        assert h["hookEventName"] == "PreToolUse", d
        return h["permissionDecision"], h["permissionDecisionReason"]

    def __repr__(self):
        return "HookResult(code=%r, stdout=%r, stderr=%r)" % (self.code, self.stdout[:400], self.stderr[:400])


class HookTestCase(unittest.TestCase):
    """A temp repository copy plus helpers to call the hooks."""

    kill = "kill-empty.yaml"
    role = "doer"

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mkt-hooks-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = make_root(self.tmp)
        self.state = os.path.join(self.tmp, "state")
        self.audit_dir = os.path.join(self.tmp, "audit")
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.kill_file = os.path.join(self.tmp, "kill.yaml")
        self.set_kill(self.kill)
        self.session = "sess-%s" % self.id().rsplit(".", 1)[-1][:40]

    # --- environment

    def set_kill(self, name_or_text, raw=False):
        if raw:
            with open(self.kill_file, "w", encoding="utf-8") as f:
                f.write(name_or_text)
        else:
            shutil.copyfile(fixture(name_or_text), self.kill_file)

    def base_env(self):
        path = python_bin_dir(self.tmp) + os.pathsep + os.environ.get("PATH", "/usr/bin:/bin")
        return {
            "PATH": path,
            "HOME": self.home,
            "LANG": "C.UTF-8",
            "TMPDIR": self.tmp,
        }

    def env(self, **extra):
        e = self.base_env()
        if self.role is not None:
            e["ROLE"] = self.role
        e.update({
            "MKT_HOOK_TEST": "1",
            "MKT_KILL_FILE": self.kill_file,
            "MKT_STATE_DIR": self.state,
            "MKT_AUDIT_DIR": self.audit_dir,
            "MKT_REPO_SLUG": SLUG,
            "CLAUDE_PROJECT_DIR": self.root,
        })
        for k, v in extra.items():
            if v is None:
                e.pop(k, None)
            else:
                e[k] = v
        return e

    # --- calls

    def run_hook(self, event, data, env=None, stdin=None, hooks_sh=None, bash="bash"):
        payload = stdin if stdin is not None else json.dumps(data).encode("utf-8")
        script = hooks_sh or os.path.join(self.root, ".claude", "hooks", "hooks.sh")
        p = subprocess.run([bash, script, event], input=payload, env=env or self.env(),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90)
        return HookResult(p)

    def pre(self, tool, tool_input, agent_type=None, env=None, session=None, cwd=None, **extra):
        data = {
            "session_id": session or self.session,
            "transcript_path": os.path.join(self.tmp, "t.jsonl"),
            "cwd": cwd or self.root,
            "hook_event_name": "PreToolUse",
            "permission_mode": "default",
            "tool_name": tool,
            "tool_input": tool_input,
            "tool_use_id": "toolu_01",
        }
        if agent_type:
            data["agent_type"] = agent_type
        data.update(extra)
        return self.run_hook("PreToolUse", data, env=env)

    def post(self, tool, tool_input, agent_type=None, env=None, session=None):
        data = {
            "session_id": session or self.session,
            "cwd": self.root,
            "hook_event_name": "PostToolUse",
            "tool_name": tool,
            "tool_input": tool_input,
            "tool_response": {"ok": True},
            "tool_use_id": "toolu_01",
        }
        if agent_type:
            data["agent_type"] = agent_type
        return self.run_hook("PostToolUse", data, env=env)

    def stop(self, env=None, session=None):
        data = {
            "session_id": session or self.session,
            "cwd": self.root,
            "hook_event_name": "Stop",
            "stop_hook_active": False,
            "last_assistant_message": "done",
        }
        return self.run_hook("Stop", data, env=env)

    def bash(self, command, **kw):
        return self.pre("Bash", {"command": command, "description": "test"}, **kw)

    # --- assertions

    def assertAllowed(self, result):
        self.assertEqual(result.code, 0, result)
        self.assertEqual(result.decision(), ("allow", None), result)

    def assertDenied(self, result, rule):
        self.assertEqual(result.code, 0, result)
        decision, reason = result.decision()
        self.assertEqual(decision, "deny", result)
        self.assertTrue(reason.startswith(rule + ":"), "expected rule %s, got %r" % (rule, reason))
        return reason

    def audit_lines(self, base=None):
        base = base or self.audit_dir
        lines = []
        for dirpath, _, files in os.walk(base):
            for name in sorted(files):
                with open(os.path.join(dirpath, name), encoding="utf-8") as f:
                    lines.extend(f.read().splitlines())
        return lines

    def files_under(self, base):
        out = []
        for dirpath, _, files in os.walk(base):
            out.extend(os.path.join(dirpath, f) for f in files)
        return out


def make_card_text(**over):
    """A valid result card (contract section 6); keyword arguments override front matter."""
    sys.path.insert(0, os.path.join(REPO, "scripts"))
    from lib import cards, miniyaml  # noqa: E402
    fm = {
        "brief_id": "B-2026w43-01", "agent": "positioning_messaging_specialist", "tier": "T2",
        "confidence": "0.8", "instruction_found": "no", "first_run": "yes",
        "sources": "inputs/untrusted/2026-10-20/a.txt", "pii_scan": "clean",
        "status": "done", "action_hash": "none",
    }
    body_extra = over.pop("_body_extra", "")
    fm.update(over)
    body = "\n".join("## %s\n\nnone\n" % s for s in cards.CARD_SECTIONS)
    return "---\n" + miniyaml.dumps(fm) + "---\n\n" + body + body_extra
