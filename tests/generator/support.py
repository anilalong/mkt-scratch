"""Helpers for the generator tests: copies of the repository's generator files, git repositories
for the drift check, and trust texts. Standard library only, Python 3.9 compatible."""

import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import gen_agents  # noqa: E402
from lib import miniyaml  # noqa: E402
from tests.checks.gitrepo import TempRepo  # noqa: E402
from tests.repo_state import IN_PRODUCT, seed_enable_list, seed_read  # noqa: E402

SEED_TRUST = os.path.join(ROOT, "control-state-layout", "control", "trust.yaml")
TREE_FILES = ("design/spec.json", "design/agent-models.json", "memory/enable-list.yaml", "policy/scopes.yaml")
AGENT_DIRS = ("agents-dormant", ".claude/agents")
DROP_VARS = (
    "ROLE", "CLAUDE_CODE_REMOTE", "GITHUB_ACTIONS", "CLAUDE_PROJECT_DIR", "MKT_HOOK_TEST", "MKT_CONTROL_ENABLED",
    "GH_TOKEN", "GITHUB_TOKEN", "GITHUB_REPOSITORY", "GITHUB_STEP_SUMMARY", "BASE_SHA", "HEAD_SHA", "HEAD_REF",
    "PR_LABELS", "NOW_DATE", "GH_BIN",
)
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_NOSYSTEM": "1"}


def spec():
    with open(os.path.join(ROOT, "design", "spec.json"), encoding="utf-8") as f:
        return json.load(f)


def read(path, mode="r"):
    with open(path, mode) as f:
        return f.read()


def seed_text():
    return read(SEED_TRUST)


def trust_text(levels=None, lanes=None, drop=()):
    """The seed control/trust.yaml with some levels or lanes changed: {id: level}, {id: lanes text}."""
    data = miniyaml.loads(seed_text())
    rows = []
    for row in data["agents"]:
        if row["id"] in drop:
            continue
        row = dict(row)
        if levels and row["id"] in levels:
            row["level"] = levels[row["id"]]
        if lanes and row["id"] in lanes:
            row["lanes"] = lanes[row["id"]]
        rows.append(row)
    return miniyaml.dumps({"agents": rows})


def recorded_trust(sp, root=ROOT):
    """The levels the repository's policy/scopes.yaml records (the seed for an agent it lacks). A
    product regenerates the file after a promotion on control-state, so its levels move off the seed."""
    seed = gen_agents.seed_trust(sp)
    snap = gen_agents.snapshot(read(os.path.join(root, "policy", "scopes.yaml"))) or {}
    return dict((aid, snap.get(aid, seed[aid])) for aid in seed)


def clean_env(**extra):
    env = dict((k, v) for k, v in os.environ.items() if k not in DROP_VARS)
    env.update(GIT_ENV)
    env.update(extra)
    return env


def copy_tree(dest, scripts=True):
    """Copy the generator's inputs and outputs (and scripts/) from the repository into dest."""
    for rel in TREE_FILES:
        src = os.path.join(ROOT, *rel.split("/"))
        dst = os.path.join(dest, *rel.split("/"))
        if not os.path.isdir(os.path.dirname(dst)):
            os.makedirs(os.path.dirname(dst))
        shutil.copyfile(src, dst)
    for d in AGENT_DIRS:
        shutil.copytree(os.path.join(ROOT, *d.split("/")), os.path.join(dest, *d.split("/")))
    if IN_PRODUCT:
        # A product past Day 0: put the tree back as the template ships it (all 42 agents dormant,
        # the seed enable list). A wake moves the file unchanged and Day 0 leaves policy/scopes.yaml as is.
        awake = os.path.join(dest, ".claude", "agents")
        for name in os.listdir(awake):
            if name.endswith(".md"):
                os.rename(os.path.join(awake, name), os.path.join(dest, "agents-dormant", name))
        enable = os.path.join(dest, "memory", "enable-list.yaml")
        with open(enable, encoding="utf-8") as f:
            seeded = seed_enable_list(f.read())
        with open(enable, "w", encoding="utf-8") as f:
            f.write(seeded)
        # Its model decisions and promotions change the model map, the agent files and the levels
        # policy/scopes.yaml records: put back the seed map and the generator's output for it.
        import export_agents
        sp = spec()
        models = seed_read("design/agent-models.json", binary=True)
        outputs = {"design/agent-models.json": models,
                   "policy/scopes.yaml": gen_agents.render_scopes(sp, gen_agents.seed_trust(sp)).encode("utf-8")}
        for aid, text in export_agents.render_all(sp, None, json.loads(models.decode("utf-8"))).items():
            outputs["agents-dormant/%s.md" % aid] = text.encode("utf-8")
        for rel, data in outputs.items():
            with open(os.path.join(dest, *rel.split("/")), "wb") as f:
                f.write(data)
    if scripts:
        shutil.copytree(SCRIPTS, os.path.join(dest, "scripts"),
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return dest


def run_gen(root, *args, **env_extra):
    """Run <root>/scripts/gen_agents.py. Returns (exit code, stdout, stderr)."""
    p = subprocess.run([sys.executable, os.path.join(root, "scripts", "gen_agents.py")] + list(args),
                       cwd=root, env=clean_env(**env_extra), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       timeout=120)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def git(root, *args):
    p = subprocess.run(["git", "-C", root] + list(args), env=clean_env(), stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, timeout=60)
    if p.returncode != 0:
        raise RuntimeError("git %s failed: %s" % (" ".join(args), p.stderr.decode()))
    return p.stdout.decode().strip()


def git_init(root):
    git(root, "init", "-q")
    git(root, "symbolic-ref", "HEAD", "refs/heads/main")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "template")


def snapshot_files(root):
    """{relative path: bytes} of every file under the agent folders, policy/ and memory/."""
    out = {}
    for top in AGENT_DIRS + ("policy", "memory"):
        base = os.path.join(root, *top.split("/"))
        for dirpath, _dirs, files in os.walk(base):
            for name in files:
                full = os.path.join(dirpath, name)
                out[os.path.relpath(full, root)] = read(full, "rb")
    return out


class DriftRepo(TempRepo):
    """A git repository holding the real generator files on main, for scripts/checks/agents-drift.py."""

    _drift_template = None

    @classmethod
    def build_drift_template(cls):
        if cls._drift_template and os.path.isdir(cls._drift_template):
            return cls._drift_template
        d = tempfile.mkdtemp(prefix="mkt-drift-template-")
        r = cls(d, init=True)
        copy_tree(d, scripts=False)
        r.write("drafts/.gitkeep", "")
        r.commit("template")
        cls._drift_template = d
        return d

    @classmethod
    def from_drift_template(cls):
        src = cls.build_drift_template()
        d = tempfile.mkdtemp(prefix="mkt-drift-")
        shutil.rmtree(d)
        shutil.copytree(src, d, symlinks=True)
        return cls(d)

    @classmethod
    def cleanup_drift_template(cls):
        if cls._drift_template:
            shutil.rmtree(cls._drift_template, ignore_errors=True)
            cls._drift_template = None

    def read_bytes(self, rel):
        return read(os.path.join(self.path, *rel.split("/")), "rb")

    def write_bytes(self, rel, data):
        p = os.path.join(self.path, *rel.split("/"))
        with open(p, "wb") as f:
            f.write(data)

    def set_awake(self, ids):
        data = miniyaml.loads(self.read("memory/enable-list.yaml"))
        data["awake"] = sorted(ids)
        self.write("memory/enable-list.yaml", miniyaml.dumps(data))

    def regenerate_scopes(self, trust):
        """Write policy/scopes.yaml for the repository's spec and these trust levels."""
        sp = json.loads(self.read("design/spec.json"))
        self.write("policy/scopes.yaml", gen_agents.render_scopes(sp, trust))

    def drift(self, ref="claude/plan/2026-11-02", switch="", extra_env=None):
        env = {"MKT_CONTROL_ENABLED": switch}
        env.update(extra_env or {})
        return self.run_check("agents-drift", ref, extra_env=env)
