"""Helpers for the eng workflow tests (packs/eng/WORKFLOWS.md).

- workflows(): every workflow of the pack, parsed with the YAML subset reader of the check tests.
- InstalledCase: the pack installed into a temporary repository (tests.packs.support.install_pack),
  with the 5-agent fixture spec and a first commit. run() starts an installed script the way a
  workflow step does: from the repository root, with the environment given, never in-process, so the
  installed core (eng/core/control) is the one that runs.
- py(): a short Python snippet run against the installed core, for the pure functions.

Standard library only.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.checks.test_checks_workflows import load
from tests.packs import support as ps
from tests.skills.helpers import GIT_ENV

ROOT = ps.ROOT
PACK_DIR = os.path.join(ROOT, "packs", "eng")
WORKFLOW_DIR = os.path.join(PACK_DIR, "files", ".github", "workflows")
DOC = os.path.join(PACK_DIR, "WORKFLOWS.md")
OWNER = "owner-login"
BOT = "machine-bot"
SLUG = "acme/mkt"   # FakeGh sets GITHUB_REPOSITORY to this
R = "repos/" + SLUG
HEAD = "a" * 40
BASE = "b" * 40
OLD = "c" * 40


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def workflow_files():
    return sorted(n for n in os.listdir(WORKFLOW_DIR) if n.endswith(".yml"))


def workflows():
    """{file name: (text, parsed)}."""
    out = {}
    for name in workflow_files():
        text = read(os.path.join(WORKFLOW_DIR, name))
        out[name] = (text, load(text))
    return out


def base_env(**extra):
    """A clean environment for an installed script: no Actions, no session, git identity set."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("GITHUB_ACTIONS", "CLAUDE_CODE_REMOTE", "CLAUDE_PROJECT_DIR", "ROLE", "MKT_HOOK_TEST",
                        "MKT_REPO_SLUG", "GITHUB_REPOSITORY", "GH_TOKEN", "GITHUB_TOKEN", "GITHUB_OUTPUT",
                        "GITHUB_STEP_SUMMARY", "GITHUB_RUN_ID", "ENG_OWNER_LOGIN", "ENG_BOT_LOGIN",
                        "MKT_COMMENT_AUTHOR")}
    env.update(GIT_ENV)
    for k, v in extra.items():
        if v is None:
            env.pop(k, None)
        else:
            env[k] = v
    return env


def git(root, *args):
    p = subprocess.run(["git"] + list(args), cwd=root, env=base_env(), stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, universal_newlines=True)
    if p.returncode != 0:
        raise AssertionError("git %s failed: %s" % (" ".join(args), p.stderr))
    return p.stdout.strip()


class InstalledCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mkt-eng-wf-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.realpath(os.path.join(self.tmp, "repo"))
        os.makedirs(self.root)
        ps.install_pack(self.root, "eng")
        ps.write_eng_spec(self.root)
        ps.write(self.root, ".gitignore", ".mkt/\n")
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "install")
        self.outputs = os.path.join(self.tmp, "github_output")
        self.summary = os.path.join(self.tmp, "github_summary")

    def script(self, name):
        return os.path.join(self.root, "eng", "core", "control", name)

    def run_script(self, name, *args, fake=None, **env):
        e = base_env()
        if fake is not None:
            e.update(fake.vars())
        e.update({"GITHUB_OUTPUT": self.outputs, "GITHUB_STEP_SUMMARY": self.summary})
        for k, v in env.items():
            if v is None:
                e.pop(k, None)
            else:
                e[k] = v
        return subprocess.run([sys.executable, self.script(name)] + list(args), cwd=self.root, env=e,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=120)

    def outputs_dict(self):
        out = {}
        if os.path.exists(self.outputs):
            for line in read(self.outputs).splitlines():
                if "=" in line:
                    k, v = line.split("=", 1)
                    out[k] = v
        return out

    def py(self, code, **env):
        """Run code with the installed core on sys.path; return its stdout parsed as JSON."""
        prog = "import json, sys\nsys.path.insert(0, %r)\n%s\n" % (os.path.join(self.root, "eng", "core"), code)
        e = base_env(**env)
        p = subprocess.run([sys.executable, "-c", prog], cwd=self.root, env=e, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True, timeout=60)
        if p.returncode != 0:
            raise AssertionError("snippet failed: %s" % p.stderr)
        return json.loads(p.stdout)


def posts(fake, path_start):
    return [c for c in fake.calls() if c.get("method") == "POST" and c.get("path", "").startswith(path_start)]


def statuses_posted(fake, sha=HEAD):
    return [c["body"] for c in posts(fake, R + "/statuses/" + sha)]


def status(state, context, description="", creator="github-actions[bot]", created="2026-11-03T10:00:00Z"):
    return {"state": state, "context": context, "description": description, "creator": {"login": creator},
            "created_at": created}


def issue(title, number=40, state="open"):
    return {"number": number, "title": title, "state": state, "labels": [{"name": "page"}]}


def page_routes(issues=(), created=900):
    return [
        {"method": "GET", "path": R + "/issues", "pages": [list(issues)]},
        {"method": "POST", "path": R + "/issues", "status": 201, "body": {"number": created}},
    ]


def sha_like(text):
    return bool(re.match(r"^[0-9a-f]{40}$", text or ""))


def dumps(data):
    return json.dumps(data)
