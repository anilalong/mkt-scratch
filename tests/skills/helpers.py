"""Temp repository fixtures for the skills tests. Scripts run from a copy, never from the real repo."""

import json
import os
import shutil
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

with open(os.path.join(ROOT, "design", "spec.json"), encoding="utf-8") as _f:
    SPEC = json.load(_f)
AGENT_IDS = [a["id"] for a in SPEC["agents"]]
CONTROL_IDS = [a["id"] for a in SPEC["agents"] if a["level"] == "Control"]

INTAKE_VALUES = {
    "product_type": "Mobile app",
    "platforms": "iOS, Android",
    "core_value_event": "User exports a finished file",
    "alternative_today": "A spreadsheet and screenshots",
    "price_and_trial": "Free tier; Pro 8 dollars per month; 7-day trial",
    "target_markets": "US, UK, DE",
    "monthly_paid_budget_cap": "1500",
    "monthly_agent_budget_cap": "400",
    "founder_hours_per_week": "5 approval hours; 6 build hours",
    "existing_accounts_and_tools": "App Store Connect, Play Console, RevenueCat, PostHog",
    "launch_status": "Launched 3 weeks ago, 400 installs",
    "legal_constraints": "GDPR; no health claims; no users under 16",
    "payments_tool": "revenuecat",
    "payments_pull": "yes",
}

ENABLE_LIST_TEMPLATE = """# memory/enable-list.yaml: who is awake and who is paused. Data, not a memory section.
# Owner: cmo.
product_type: ""          # one of: Free online tool, Mobile app, Prosumer SaaS, B2B SaaS
day0: ""                  # YYYY-MM-DD; week 0 of both clocks
phase: ""                 # the rollout phase name, from design/spec.json
canvas_gate: no           # yes once the Foundation exit approves canvas v1
awake: []                 # agent ids with a file in .claude/agents/
paused: []                # agent ids paused by a plan PR
"""

GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
           "GIT_CONFIG_NOSYSTEM": "1"}


def clean_env(**extra):
    env = {k: v for k, v in os.environ.items()
           if k not in ("GITHUB_ACTIONS", "CLAUDE_CODE_REMOTE", "CLAUDE_PROJECT_DIR", "ROLE",
                        "MKT_HOOK_TEST", "MKT_REPO_SLUG", "MKT_NOW", "GITHUB_REPOSITORY")}
    env.update(GIT_ENV)
    env.update(extra)
    return env


def intake_text(values=None, blank=False):
    values = dict(INTAKE_VALUES if values is None else values)
    lines = ["---"]
    for field in SPEC["orchestration"]["intake"]:
        name = field["field"]
        lines.append("# %s Example: %s" % (field["description"], field["example"]))
        v = "" if blank else values.get(name, "")
        lines.append('%s: "%s"' % (name, v.replace('"', "'")))
    lines += ["---", "", "# Day 0 intake", "", "Free notes."]
    return "\n".join(lines) + "\n"


def git(root, *args, **kw):
    env = clean_env()
    env.update(kw.pop("env", {}))
    return subprocess.run(["git", "-C", root] + list(args), capture_output=True, text=True,
                          env=env, timeout=60, **kw)


def make_repo(tmp, git_init=True, origin=False, intake=None, enable_list=ENABLE_LIST_TEMPLATE):
    """Build a small template copy in tmp/repo and return its path."""
    root = os.path.join(tmp, "repo")
    os.makedirs(root)
    shutil.copytree(os.path.join(ROOT, "scripts"), os.path.join(root, "scripts"),
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    os.makedirs(os.path.join(root, "design"))
    shutil.copy(os.path.join(ROOT, "design", "spec.json"), os.path.join(root, "design", "spec.json"))
    for d in ("agents-dormant", ".claude/agents", "briefs", "cards", "drafts", "actions", "plan",
              "memory/proposals", "ledger/audit"):
        os.makedirs(os.path.join(root, d), exist_ok=True)
        with open(os.path.join(root, d, ".gitkeep"), "w"):
            pass
    for a in SPEC["agents"]:
        with open(os.path.join(root, "agents-dormant", a["id"] + ".md"), "w") as f:
            f.write("---\nname: %s\ndescription: test stub\n---\nROLE: %s\n" % (a["id"], a["name"]))
    with open(os.path.join(root, "memory", "00-intake.md"), "w") as f:
        f.write(intake if intake is not None else intake_text(blank=True))
    if enable_list is not None:
        with open(os.path.join(root, "memory", "enable-list.yaml"), "w") as f:
            f.write(enable_list)
    with open(os.path.join(root, ".gitignore"), "w") as f:
        f.write(".mkt/\n__pycache__/\n")
    if git_init:
        git(root, "init", "-q", "-b", "main")
        with open(os.path.join(root, ".git", "info", "exclude"), "a") as f:  # a branch without .gitignore keeps them out too
            f.write("__pycache__/\n*.pyc\n")
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "template")
        if origin:
            bare = os.path.join(tmp, "origin.git")
            subprocess.run(["git", "init", "-q", "--bare", "-b", "main", bare], capture_output=True,
                           env=clean_env(), timeout=60)
            git(root, "remote", "add", "origin", bare)
            git(root, "push", "-q", "origin", "main")
    return root


def run_script(root, name, *args, env=None, timeout=60):
    return subprocess.run([os.path.join(root, "scripts", name)] + list(args), capture_output=True,
                          text=True, env=env if env is not None else clean_env(), cwd=root, timeout=timeout)


def snapshot(root):
    """Map of relative path -> bytes for every file outside .git."""
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        if ".git" in dirnames:
            dirnames.remove(".git")
        if "__pycache__" in dirnames:
            dirnames.remove("__pycache__")
        for name in filenames:
            p = os.path.join(dirpath, name)
            with open(p, "rb") as f:
                out[os.path.relpath(p, root)] = f.read()
    return out


def write(root, rel, text):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def brief_text(brief_id, owner="head_pmm", deadline="2026-10-20", status="open", friday_batch="no",
               tier="T2", week=None):
    week = week or "%s-w%s" % (brief_id[2:6], brief_id[7:9])
    fm = ["---", "brief_id: %s" % brief_id, "week: %s" % week, "bet: 1", "owner: %s" % owner,
          "reviewers: claims_fact_checker, compliance_policy_reviewer", "hitl_tier: %s" % tier,
          "deadline: %s" % deadline, "status: %s" % status, "friday_batch: %s" % friday_batch, "---", ""]
    sections = ["brief_id", "bottleneck_link", "hypothesis", "metric_target_mde", "audience", "canvas_version",
                "memory_inputs", "untrusted_inputs", "constraints", "deliverable", "definition_of_done",
                "kill_rule", "budget_cap", "hitl_tier", "owner_and_reviewer", "deadline", "dependencies"]
    body = "\n".join("## %s\n\nnone\n" % s for s in sections)
    return "\n".join(fm) + body
