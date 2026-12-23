"""Helpers for the lane tests: a local origin whose main is this working tree, merges of action
pull requests, the fake control-state and REST routes, and a runner that knows the lane
environments.

The runner is tests/integration/actions_runner.py. It knows one Actions environment, `control`;
LaneRunner adds the lane environment lane-<slug> (deployment branch main, secrets: the lane key
and copies of the App secrets) for the jobs of ship-<slug>.yml and undo-<slug>.yml, and the
`github.triggering_actor` of a dispatch. Nothing reaches the network or a real gh.
"""

import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

from tests.checks.gitrepo import brief_text, card_text
from tests.control_lib.fakes import FakeGh
from tests.integration import actions_runner
from tests.integration.actions_runner import APP_TOKEN, GITHUB_TOKEN, Runner  # noqa: F401

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if os.path.join(ROOT, "scripts") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "scripts"))

R = "repos/acme/mkt"
LANE = "dryrun:noop"
SLUG = "dryrun-noop"
ENVIRONMENT = "lane-dryrun-noop"
ENABLED = "MKT_LANE_DRYRUN_NOOP_ENABLED"
T1 = "MKT_LANE_DRYRUN_NOOP_T1"
KEY = "MKT_LANE_DRYRUN_NOOP_KEY"
SHIP = "ship-dryrun-noop.yml"
UNDO = "undo-dryrun-noop.yml"
AGENT = "positioning_messaging_specialist"
POD = "strategy"
OWNER = "owner-login"
BOT = "mkt-bot"
APP_BOT = "mkt-control[bot]"   # MKT_CONTROL_BOT_LOGIN: the mkt-control App's bot login
LEDGER = "control-state:control/ledger/actions.md"
KILL = "control-state:control/kill.yaml"
STATE = "control-state:control/state.json"
LANE_SECRETS = {
    "MKT_CONTROL_APP_CLIENT_ID": actions_runner.SECRETS["MKT_CONTROL_APP_CLIENT_ID"],
    "MKT_CONTROL_APP_PRIVATE_KEY": actions_runner.SECRETS["MKT_CONTROL_APP_PRIVATE_KEY"],
    KEY: "lane-key-not-real",
}
ON = {"MKT_CONTROL_ENABLED": "true", ENABLED: "true", "MKT_OWNER_LOGIN": OWNER, "MKT_CONTROL_BOT_LOGIN": APP_BOT}
IGNORE = shutil.ignore_patterns(".git", ".mkt", "__pycache__", "*.pyc", ".DS_Store", "tests")


def layout(rel):
    with open(os.path.join(ROOT, "control-state-layout", "control", rel), encoding="utf-8") as f:
        return f.read()


def iso(dt):
    return dt.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)


def call(**over):
    c = {"op": "create", "target": "hero-banner", "payload": {"headline": "One click export"}}
    c.update(over)
    return c


def action_bytes(brief_id, lane=LANE, agent=AGENT, call_obj=None, undo=None, extra=None):
    data = {"lane": lane, "brief_id": brief_id, "agent": agent, "call": call_obj if call_obj is not None else call()}
    if undo is not None:
        data["undo"] = undo
    data.update(extra or {})
    return (json.dumps(data, indent=2) + "\n").encode("utf-8")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def brief_for(brief_id, agent=AGENT, tier="T2"):
    """The brief of an action, as the plan PR put it on main before Make prepared the action."""
    return brief_text(brief_id).replace("owner: %s" % AGENT, "owner: %s" % agent, 1).replace(
        "hitl_tier: T2", "hitl_tier: %s" % tier, 1)


def pr_files(brief_id, raw=None, card_hash=None, card_over=None, **action_over):
    """The files of an action pull request: the action file and its card (action_hash bound)."""
    raw = raw if raw is not None else action_bytes(brief_id, **action_over)
    over = dict(card_over or {})
    over.setdefault("action_hash", card_hash or sha256(raw))
    agent = over.pop("agent", action_over.get("agent", AGENT))
    return {"actions/%s.json" % brief_id: raw,
            "cards/%s.md" % brief_id: card_text(brief_id, agent, **over).encode("utf-8")}


class Origin(object):
    """A bare origin whose main is this working tree (no tests/), and a work clone that makes merges."""

    def __init__(self, tmp, extra=None):
        self.tmp = tmp
        self.work = os.path.join(tmp, "work")
        shutil.copytree(ROOT, self.work, ignore=IGNORE, symlinks=True)
        self.gitconfig = os.path.join(tmp, "origin-gitconfig")
        with open(self.gitconfig, "w") as f:
            f.write("[user]\n\tname = mkt-bot\n\temail = bot@example.com\n[commit]\n\tgpgsign = false\n"
                    "[gc]\n\tauto = 0\n[maintenance]\n\tauto = false\n[receive]\n\tautogc = false\n"
                    "[init]\n\tdefaultBranch = main\n")
        self.git(["init", "-q"])
        self.git(["symbolic-ref", "HEAD", "refs/heads/main"])
        self.write(extra or {})
        self.git(["add", "-A"])
        self.git(["commit", "-q", "-m", "main"])
        self.bare = os.path.join(tmp, "origin.git")
        self.git(["clone", "-q", "--bare", self.work, self.bare], cwd=tmp)
        self.git(["remote", "add", "origin", self.bare])
        self.counter = 0

    def git(self, args, cwd=None):
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": self.tmp, "GIT_CONFIG_NOSYSTEM": "1",
               "GIT_CONFIG_GLOBAL": self.gitconfig, "LANG": "C"}
        p = subprocess.run(["git"] + list(args), cwd=cwd or self.work, env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True)
        if p.returncode != 0:
            raise AssertionError("git %s failed: %s" % (" ".join(args), p.stderr))
        return p.stdout.strip()

    def write(self, files):
        for rel, data in files.items():
            path = os.path.join(self.work, *rel.split("/"))
            if data is None:
                if os.path.exists(path):
                    os.remove(path)
                continue
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(data if isinstance(data, bytes) else data.encode("utf-8"))

    def sha(self, ref="HEAD"):
        return self.git(["rev-parse", ref])

    def next_brief(self):
        self.counter += 1
        return "B-2026w%02d-%02d" % (40 + self.counter // 90, 1 + self.counter % 90)

    def plan_briefs(self, files, target="main", brief=True):
        """The briefs of the action files in files, committed to main first (the plan PR), owned by
        the action's agent, hitl_tier T2 (T1 for a merge into live/). brief=False skips it."""
        if not brief:
            return
        missing = {}
        for rel, data in files.items():
            m = re.match(r"^actions/([^/]+)\.json\Z", rel)
            if not m or data is None or os.path.exists(os.path.join(self.work, "briefs", m.group(1) + ".md")):
                continue
            try:
                agent = json.loads(data.decode("utf-8") if isinstance(data, bytes) else data).get("agent") or AGENT
            except (ValueError, AttributeError):
                agent = AGENT
            missing["briefs/%s.md" % m.group(1)] = brief_for(
                m.group(1), agent if isinstance(agent, str) else AGENT, "T1" if target.startswith("live/") else "T2")
        if not missing:
            return
        self.git(["checkout", "-q", "main"])
        self.write(missing)
        self.git(["add", "-A"])
        self.git(["commit", "-q", "-m", "plan: briefs"])
        self.git(["push", "-q", "origin", "main:refs/heads/main"])

    def merge(self, files, branch=None, squash=False, target="main", brief=True):
        """A pull request branch with files (None removes a path), merged into target with a merge
        commit (or one squash commit) and pushed. The briefs of its action files go to main first
        (brief=False leaves them out). Returns (merge sha, head sha, base sha)."""
        self.plan_briefs(files, target, brief)
        self.counter += 1
        branch = branch or "claude/make/2026-10-20/pr-%d" % self.counter
        self.git(["checkout", "-q", target])
        base = self.sha()
        self.git(["checkout", "-q", "-b", branch])
        self.write(files)
        self.git(["add", "-A"])
        self.git(["commit", "-q", "-m", "pull request %d" % self.counter])
        head = self.sha()
        self.git(["checkout", "-q", target])
        if squash:
            self.git(["merge", "-q", "--squash", branch])
            self.git(["commit", "-q", "-m", "squash %d" % self.counter])
        else:
            self.git(["merge", "-q", "--no-ff", "-m", "Merge pull request %d" % self.counter, branch])
        merge = self.sha()
        self.git(["push", "-q", "origin", "%s:refs/heads/%s" % (target, target)])
        self.git(["checkout", "-q", "main"])
        return merge, head, base

    def revert(self, sha):
        """git revert of a commit on main (a merge commit against its first parent), pushed."""
        self.git(["checkout", "-q", "main"])
        parents = self.git(["rev-list", "--parents", "-n", "1", sha]).split()
        self.git(["revert", "--no-edit"] + (["-m", "1"] if len(parents) > 2 else []) + [sha])
        sha = self.sha()
        self.git(["push", "-q", "origin", "main:refs/heads/main"])
        return sha

    def branch(self, name, start="main"):
        self.git(["checkout", "-q", "main"])
        self.git(["branch", "-f", name, start])
        self.git(["push", "-q", "-f", "origin", "%s:refs/heads/%s" % (name, name)])


def ledger_text(rows=()):
    text = layout("ledger/actions.md")
    for r in rows:
        text += "| " + " | ".join(r) + " |\n"
    return text


TRUST = "control-state:control/trust.yaml"


def control_state(kill=None, state=None, ledger=None, trust=None):
    st = json.loads(layout("state.json"))
    st.update(state or {})
    out = {} if trust is None else {TRUST: {"content": trust, "sha": "t0"}}
    return dict(out, **{
        KILL: {"content": kill if kill is not None else layout("kill.yaml"), "sha": "k0"},
        STATE: {"content": json.dumps(st, indent=2) + "\n", "sha": "s0"},
        LEDGER: {"content": ledger if ledger is not None else ledger_text(), "sha": "a0"},
    })


def kill_yaml(*rows):
    out = "rows:\n"
    for r in rows:
        r = dict({"target": "", "agents": "", "reason": "drill", "by": "owner", "at": "2026-10-20T08:00:00Z"}, **r)
        out += "  - scope: %s\n    target: \"%s\"\n    agents: \"%s\"\n    reason: %s\n    by: %s\n    at: %s\n" % (
            r["scope"], r["target"], r["agents"], r["reason"], r["by"], r["at"])
    return out


def review(state, submitted, commit, login=OWNER, rid=1):
    return {"id": rid, "user": {"login": login}, "state": state, "submitted_at": iso(submitted), "commit_id": commit}


def ship_routes(merge, head, number=12, merged_at=None, reviews=None, approved_hours=1.0, base_ref="main",
                compare="ahead", behind_by=0, pulls=None, merged=True, issues=(), merged_by=None, labels=()):
    """REST routes for one merge: the commit's pull requests, the pull request, its reviews, the
    compare call, and the page issues. merged_by defaults to you on main and to the mkt-control
    App on live/."""
    merged_at = merged_at or utc_now() - datetime.timedelta(minutes=5)
    if reviews is None:
        reviews = [review("APPROVED", merged_at - datetime.timedelta(hours=approved_hours), head)]
    if merged_by is None:
        merged_by = APP_BOT if base_ref.startswith("live/") else OWNER
    pr = {"number": number, "merged": merged, "merged_at": iso(merged_at) if merged else None,
          "merge_commit_sha": merge, "base": {"ref": base_ref}, "head": {"sha": head, "ref": "claude/x"},
          "user": {"login": BOT}, "merged_by": {"login": merged_by} if merged and merged_by else None,
          "labels": [{"name": n} for n in labels]}
    if pulls is None:
        pulls = [pr]
    return [
        {"method": "GET", "path": R + "/commits/%s/pulls" % merge, "pages": [pulls]},
        {"method": "GET", "path": R + "/pulls/%d" % number, "body": pr},
        {"method": "GET", "path": R + "/pulls/%d/reviews" % number, "pages": [reviews]},
        {"method": "GET", "path": R + "/compare/%s...%s" % (merge, base_ref),
         "body": {"status": compare, "ahead_by": 1, "behind_by": behind_by}},
    ] + page_routes(issues)


def page_routes(issues=()):
    return [
        {"method": "GET", "path": R + "/issues", "pages": [list(issues)]},
        {"method": "POST", "path": R + "/issues", "status": 201, "body": {"number": 77}},
    ]


def ledger_rows(text):
    rows = []
    for line in (text or "").splitlines():
        if re.match(r"^\| \d{4}-", line):
            rows.append([c.strip() for c in line.strip().strip("|").split("|")])
    return rows


def pages(fake):
    return [c for c in fake.calls() if c["method"] == "POST" and c["path"] == R + "/issues"]


def control_state_writes(fake):
    return [c for c in fake.calls() if c["method"] == "PUT" and "/contents/control/" in c["path"]]


class LaneRunner(Runner):
    """The runner with the lane environments and the dispatching actor."""

    def __init__(self, tmp, origin, fake, variables=None, actor=OWNER, environments=None, extra_env=None,
                 branches=None):
        Runner.__init__(self, tmp, origin, fake, variables, extra_env=extra_env)
        self.actor = actor
        self.environments = dict(environments if environments is not None else {ENVIRONMENT: LANE_SECRETS})
        # The deployment branch rule of each environment: main only, unless a test adds live/<slug>
        # (the T1 step of the lane).
        self.branches = dict(branches or {})

    def _job(self, run, wf, job_id, base, ctx_base):
        github = ctx_base["github"]
        github.setdefault("triggering_actor", self.actor)
        github.setdefault("actor", self.actor)
        env = wf["jobs"][job_id].get("environment")
        env = env.get("name") if isinstance(env, dict) else env
        saved = (actions_runner.ENVIRONMENT, actions_runner.SECRETS, actions_runner.ENVIRONMENT_BRANCH)
        if env in self.environments:
            actions_runner.ENVIRONMENT = env
            actions_runner.SECRETS = self.environments[env]
            if github.get("ref") in self.branches.get(env, ()):
                actions_runner.ENVIRONMENT_BRANCH = github["ref"]
        try:
            return Runner._job(self, run, wf, job_id, base, ctx_base)
        finally:
            actions_runner.ENVIRONMENT, actions_runner.SECRETS, actions_runner.ENVIRONMENT_BRANCH = saved

    def ship(self, sha, before="", ref="refs/heads/main"):
        return self.run(SHIP, "push", {"after": sha, "before": before, "ref": ref}, ref=ref)

    def undo(self, action_id, reason="owner", ref="refs/heads/main"):
        return self.run(UNDO, "workflow_dispatch", {"sender": {"login": self.actor}},
                        inputs={"action_id": action_id, "reason": reason}, ref=ref)


def result_of(run, job, name):
    """The result.json the job wrote, read from its workspace."""
    ws = run.jobs[job].get("workspace")
    path = os.path.join(ws, ".mkt", name, "result.json") if ws else None
    if not path or not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


__all__ = [n for n in dir() if not n.startswith("_")] + ["FakeGh"]
