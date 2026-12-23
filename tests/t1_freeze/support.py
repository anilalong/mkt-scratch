"""Helpers for the T1, freeze and takedown tests (tests/t1_freeze/): temporary git repositories
holding a live/<slug> branch and a T1 pull request head, trust texts with levels and lanes,
FakeGh routes for statuses and pull requests, and a fake claude whose final message is a
gate verdict. Standard library only; no network, no real gh or claude."""

import base64
import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from lib import cards, miniyaml  # noqa: E402

SLUG = "acme/mkt"
R = "repos/" + SLUG
LANE = "dryrun:noop"
LANE_SLUG = "dryrun-noop"
LIVE = "live/" + LANE_SLUG
AGENT = "positioning_messaging_specialist"   # the agent of dryrun:noop in policy/lanes.yaml
REVIEWER = "head_pmm"                       # the head of its pod, strategy
BRIEF = "B-2026w43-02"
ACTION = "actions/%s.json" % BRIEF
CARD = "cards/%s.md" % BRIEF
BRANCH = "claude/make/2026-10-20/%s" % BRIEF
BOT = "github-actions[bot]"        # any workflow's GITHUB_TOKEN: never trusted for T1
APP_BOT = "mkt-control[bot]"       # MKT_CONTROL_BOT_LOGIN: the only creator T1 trusts
ON_VARS = {"MKT_LANE_DRYRUN_NOOP_ENABLED": "true", "MKT_LANE_DRYRUN_NOOP_T1": "true"}
ACTION_TEXT = '{"lane": "dryrun:noop", "call": "noop", "args": {"post": "drafts/post.md"}}\n'
LAYOUT = os.path.join(ROOT, "control-state-layout", "control")
# Variables that would make the scripts refuse (a session) or change where they write.
SESSION_VARS = ("ROLE", "CLAUDE_CODE_REMOTE", "CLAUDECODE", "GITHUB_ACTIONS", "GITHUB_OUTPUT", "GH_TOKEN",
                "GITHUB_TOKEN", "LANE_VARS", "MKT_CONTROL_ENABLED", "PR_NUMBER", "DISPATCH_PR", "RUN_URL",
                "MKT_OWNER_LOGIN", "MKT_HOOK_TEST", "MKT_COMMENT_AUTHOR", "CLAUDE_BIN", "MKT_REPO_SLUG",
                "MKT_CONTROL_BOT_LOGIN")


def layout(rel):
    with open(os.path.join(LAYOUT, rel), encoding="utf-8") as f:
        return f.read()


def clean_env(**extra):
    """os.environ without the session variables, with the App's bot login set (override it in extra)."""
    env = {k: v for k, v in os.environ.items() if k not in SESSION_VARS}
    env["MKT_CONTROL_BOT_LOGIN"] = APP_BOT
    env.update(extra)
    return env


@contextlib.contextmanager
def no_session(**extra):
    """os.environ without the session variables (the tests may themselves run inside Claude Code)."""
    with mock.patch.dict(os.environ, {}, clear=False):
        for k in SESSION_VARS:
            os.environ.pop(k, None)
        os.environ["MKT_CONTROL_BOT_LOGIN"] = APP_BOT
        os.environ.update(extra)
        yield


def sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def unregistered_wl_lane():
    """A WL lane of policy/scopes.yaml that policy/lanes.yaml does not register: reddit:wl in the
    template; in a product, reddit:wl until scripts/new_lane.sh registers it, then the first one left."""
    from tests.repo_state import IN_PRODUCT
    if not IN_PRODUCT:
        return "reddit:wl"
    from control import gate_t1
    held = gate_t1.lane_registry()
    free = [lane for lane in gate_t1.known_lanes(gate_t1.load_grants())
            if lane not in held and not lane.startswith("dryrun:")]
    if not free:
        raise unittest.SkipTest("policy/lanes.yaml registers every WL lane of policy/scopes.yaml")
    return "reddit:wl" if "reddit:wl" in free else free[0]


def off_lane_agent():
    """A doer agent that policy/lanes.yaml does not list on the drill lane: content_writer in the template;
    in a product, content_writer unless a lane change listed it there (new_lane.sh, the L2 runbook step),
    then the first doer of the design that is on no list of the drill lane."""
    from tests.repo_state import IN_PRODUCT
    if not IN_PRODUCT:
        return "content_writer"
    from control import gate_t1
    from lib import spec
    agents = gate_t1.lane_registry().get(LANE, {}).get("agents") or []
    on_lane = set(agents.split(",") if isinstance(agents, str) else agents)
    if "content_writer" not in on_lane:
        return "content_writer"
    controls = set(spec.control_ids(ROOT))
    return [a for a in spec.agent_ids(ROOT) if a not in on_lane | controls | {AGENT, REVIEWER}][0]


def card(agent=AGENT, tier="T1", action_text=ACTION_TEXT, brief_id=BRIEF, **over):
    fm = {"brief_id": brief_id, "agent": agent, "tier": tier, "confidence": "0.9", "instruction_found": "no",
          "first_run": "no", "sources": "drafts/post.md", "pii_scan": "clean", "status": "done",
          "action_hash": sha256(action_text) if action_text is not None else "none"}
    fm.update(over)
    body = "\n".join("## %s\n\nnone\n" % s for s in cards.CARD_SECTIONS)
    return "---\n" + miniyaml.dumps(fm) + "---\n\n" + body


def brief(owner=AGENT, tier="T1", brief_id=BRIEF):
    fm = {"brief_id": brief_id, "week": "2026-w43", "bet": "1", "owner": owner,
          "reviewers": "claims_fact_checker, compliance_policy_reviewer", "hitl_tier": tier,
          "deadline": "2026-10-23", "status": "open", "friday_batch": "no"}
    body = "\n".join("## %s\n\nnone\n" % s for s in cards.BRIEF_SECTIONS)
    return "---\n" + miniyaml.dumps(fm) + "---\n\n" + body


def t1_files(**over):
    """The files a T1 head adds on top of live/<slug>. The brief is on the base (main), never in
    the pull request."""
    files = {ACTION: ACTION_TEXT, CARD: card(), "drafts/post.md": "A plain draft post for the drill.\n"}
    files.update(over)
    return files


def trust_text(rows=None):
    """layout trust.yaml with some rows changed: {agent: {"level": "L2", "lanes": "...", "paused": "yes"}}."""
    text = layout("trust.yaml")
    for agent, change in (rows or {}).items():
        m = re.search(r"(  - id: %s\n(?:    .*\n)+?)(?=  - id: |\Z)" % re.escape(agent), text)
        if not m:
            raise AssertionError("no row for %s" % agent)
        block = m.group(1)
        new = block
        for key, value in change.items():
            v = '"%s"' % value if key == "lanes" else value
            new = re.sub(r"(    %s: ).*" % key, lambda mm: mm.group(1) + v, new, count=1)
        text = text.replace(block, new, 1)
    return text


def eligible_trust(level="L2", lanes="dryrun:noop=L2", paused="no", extra=None):
    rows = {AGENT: {"level": level, "lanes": lanes, "paused": paused}}
    rows.update(extra or {})
    return trust_text(rows)


def state_text(**over):
    data = {"freezes": [], "takedowns": [], "pause_72h": False, "last_owner_action": "", "runs": {}}
    data.update(over)
    return json.dumps(data, indent=2) + "\n"


def kill_text(rows=()):
    if not rows:
        return "rows: []\n"
    return miniyaml.dumps({"rows": [dict({"target": "", "agents": "", "reason": "test", "by": "owner",
                                          "at": "2026-10-20T08:00:00Z"}, **r) for r in rows]})


GATE_LEDGER = "control-state:control/ledger/controls.md"


def gate_line(pr=7, head="a" * 40, result="pass 9/10 by head_pmm", action_id=BRIEF, at="2026-10-20T08:55:00Z"):
    """One gate-t1 line of control/ledger/controls.md, as gate_t1.py post writes it."""
    return "| %s | %d | gate-t1 | gate-t1 |  | %s head %s: %s |\n" % (at, pr, action_id, head[:12], result)


def controls_ledger(*lines):
    return layout("ledger/controls.md") + "".join(lines)


def gate_t1_records(text):
    from control import gate_t1
    return gate_t1.parse_records(text)


def control_state(trust=None, state=None, kill=None, actions=None, controls=None):
    files = {
        "control-state:control/trust.yaml": {"content": trust if trust is not None else eligible_trust(), "sha": "t0"},
        "control-state:control/state.json": {"content": state if state is not None else state_text(), "sha": "s0"},
        "control-state:control/kill.yaml": {"content": kill if kill is not None else kill_text(), "sha": "k0"},
    }
    if actions is not None:
        files["control-state:control/ledger/actions.md"] = {"content": actions, "sha": "a0"}
    files[GATE_LEDGER] = {"content": controls if controls is not None else controls_ledger(), "sha": "g0"}
    return files


def status(context, state, description="", creator=APP_BOT, at="2026-10-20T09:00:00Z", pr=7):
    # The App's copy of control/check names its pull request (" #<pr>", check_copy.copy_status);
    # pr=None leaves the description as given.
    if context == "control/check" and pr is not None:
        description = "%s #%d" % (description, pr)
    return {"context": context, "state": state, "description": description, "creator": {"login": creator},
            "created_at": at}


def pr_json(number=7, head_sha="a" * 40, base=LIVE, ref=BRANCH, repo=SLUG, state="open", draft=False,
            merged=False, merged_at=None):
    return {"number": number, "state": state, "draft": draft, "merged": merged, "merged_at": merged_at,
            "head": {"sha": head_sha, "ref": ref, "repo": {"full_name": repo}},
            "base": {"sha": "b" * 40, "ref": base}, "user": {"login": "mkt-bot"}, "title": "T1"}


def pr_files(*names, **statuses):
    names = names or (ACTION, CARD, "drafts/post.md")
    return [{"filename": n, "status": statuses.get(n, "added")} for n in names]


def contents(text):
    data = text.encode("utf-8")
    return {"type": "file", "encoding": "base64", "size": len(data), "sha": sha256(text)[:40],
            "content": base64.b64encode(data).decode("ascii")}


# ---------------------------------------------------------------- git

def git(args, cwd, when="2026-10-20T08:00:00+00:00"):
    env = clean_env(GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when, GIT_CONFIG_NOSYSTEM="1",
                    GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t",
                    GIT_COMMITTER_EMAIL="t@example.com")
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    p = subprocess.run(["git", "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=main"] + list(args),
                       cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
    if p.returncode != 0:
        raise AssertionError("git %s failed: %s" % (" ".join(args), p.stderr))
    return p.stdout.strip()


class T1Repo(object):
    """A temporary repository: main, live/dryrun-noop from main, and a T1 head from the live branch."""

    def __init__(self, base_files=None):
        self.dir = tempfile.mkdtemp(prefix="t1-repo-")
        git(["init", "-q"], self.dir)
        files = {"README.md": "repo\n", "briefs/%s.md" % BRIEF: brief()}
        files.update(base_files or {})
        self.write(files)
        git(["add", "-A"], self.dir)
        git(["commit", "-q", "-m", "main"], self.dir)
        git(["branch", LIVE], self.dir)
        self.base = git(["rev-parse", LIVE], self.dir)

    def write(self, files):
        for rel, text in files.items():
            path = os.path.join(self.dir, *rel.split("/"))
            if text is None:
                if os.path.exists(path):
                    os.remove(path)
                continue
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)

    def head(self, files, branch=BRANCH):
        git(["checkout", "-q", "-B", branch, LIVE], self.dir)
        self.write(files)
        git(["add", "-A"], self.dir)
        git(["commit", "-q", "-m", "t1"], self.dir)
        sha = git(["rev-parse", "HEAD"], self.dir)
        git(["checkout", "-q", "main"], self.dir)
        return sha

    def cleanup(self):
        shutil.rmtree(self.dir, ignore_errors=True)


# ---------------------------------------------------------------- a fake claude for the review

FAKE_CLAUDE = r'''#!PYTHON
import json, os, sys, time
if sys.argv[1:] == ["--version"]:
    print("2.1.296 (Claude Code)")
    sys.exit(0)
keep = {k: v for k, v in os.environ.items()
        if k.startswith(("CLAUDE", "MKT_", "FAKE_")) or k in ("ROLE", "DISABLE_AUTOUPDATER", "LANE_VARS")}
entry = {"argv": sys.argv[1:], "env": keep, "cwd": os.getcwd(), "stdin": sys.stdin.read(),
         "has_api_key": bool(os.environ.get("ANTHROPIC_API_KEY")), "has_gh_token": bool(os.environ.get("GH_TOKEN"))}
with open(os.environ["FAKE_GATE_LOG"], "a") as f:
    f.write(json.dumps(entry) + "\n")
sleep = float(os.environ.get("FAKE_GATE_SLEEP", "0") or 0)
if sleep:
    time.sleep(sleep)
result = ""
path = os.environ.get("FAKE_GATE_RESULT")
if path and os.path.exists(path):
    result = open(path).read()
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 3,
                  "total_cost_usd": 0.12, "duration_ms": 900, "session_id": "s-1", "result": result}))
'''


def write_fake_claude(directory):
    path = os.path.join(directory, "claude")
    with open(path, "w") as f:
        f.write(FAKE_CLAUDE.replace("PYTHON", sys.executable, 1))
    os.chmod(path, 0o755)
    return path


def read_log(path):
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]
