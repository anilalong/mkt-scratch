"""Helpers for the Phase 5 tests: a hermetic git, small template and product repositories, and
two product clones for the isolation drill. Standard library only, Python 3.9 compatible."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

SYNC_SH = os.path.join(SCRIPTS, "template_sync.sh")
SYNC_PY = os.path.join(SCRIPTS, "template_sync.py")
DRILL = os.path.join(ROOT, "tests", "integration", "isolation_drill.sh")
SHELLS = ["bash"] + (["/bin/bash"] if os.path.exists("/bin/bash") else [])

# Names an owner tool refuses under, and names git or the scripts read; cleared so the developer's
# shell (or GITHUB_ACTIONS=true in the tests workflow) cannot leak into a test.
_CLEAR = ("ROLE", "CLAUDE_CODE_REMOTE", "GITHUB_ACTIONS", "GITHUB_REPOSITORY", "GH_TOKEN", "GITHUB_TOKEN",
          "MKT_REPO_SLUG", "MKT_TZ", "MKT_HOOK_TEST", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
          "GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE")

GITCONFIG = ("[user]\n\tname = mkt-test\n\temail = mkt-test@example.com\n[commit]\n\tgpgsign = false\n"
             "[init]\n\tdefaultBranch = main\n[gc]\n\tauto = 0\n[maintenance]\n\tauto = false\n"
             "[receive]\n\tautogc = false\n[advice]\n\tdetachedHead = false\n")


def read(rel, root=ROOT):
    with open(os.path.join(root, rel), encoding="utf-8") as f:
        return f.read()


class GitCase(unittest.TestCase):
    """A temporary folder with a hermetic git configuration."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mkt-phase5-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        cfg = os.path.join(self.tmp, "gitconfig")
        with open(cfg, "w") as f:
            f.write(GITCONFIG)
        env = dict(os.environ)
        for k in _CLEAR:
            env.pop(k, None)
        env.update(GIT_CONFIG_GLOBAL=cfg, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
                   PYTHONDONTWRITEBYTECODE="1")
        self.env = env

    def run_cmd(self, argv, cwd, env_extra=None, timeout=120):
        env = dict(self.env)
        if env_extra:
            env.update(env_extra)
        p = subprocess.run(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=timeout)
        return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")

    def git(self, cwd, *args):
        code, out, err = self.run_cmd(["git"] + list(args), cwd)
        if code != 0:
            raise AssertionError("git %s failed in %s: %s" % (" ".join(args), cwd, err))
        return out.strip()

    def write(self, root, rel, text, executable=False):
        path = os.path.join(root, rel)
        d = os.path.dirname(path)
        if not os.path.isdir(d):
            os.makedirs(d)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(path, 0o755 if executable else 0o644)

    def remove(self, root, rel):
        os.remove(os.path.join(root, rel))

    def commit_all(self, root, message):
        self.git(root, "add", "-A")
        self.git(root, "commit", "-q", "-m", message)
        return self.git(root, "rev-parse", "HEAD")

    def refs(self, root):
        return self.git(root, "for-each-ref", "--format=%(refname) %(objectname)")
