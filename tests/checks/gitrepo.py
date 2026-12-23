"""Temporary git repositories for the check tests.

A template repository is built once per test class: the 42 dormant agent
files, the empty intake and enable list, three memory sections and the
doer folders. Each test copies it, commits on main, branches, and runs a check
script as a subprocess with BASE_SHA, HEAD_SHA, HEAD_REF and PR_LABELS.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CHECKS = os.path.join(ROOT, "scripts", "checks")
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from lib import cards, miniyaml, spec  # noqa: E402

DATE = "2026-10-20"
COMMIT_TIME = DATE + "T08:00:00+00:00"

INTAKE_FIELDS = [
    "product_type", "platforms", "core_value_event", "alternative_today", "price_and_trial",
    "target_markets", "monthly_paid_budget_cap", "monthly_agent_budget_cap",
    "founder_hours_per_week", "existing_accounts_and_tools", "launch_status", "legal_constraints",
    "payments_tool", "payments_pull",
]
# The two fields of release R2 (CONTRACTS.md section 14): a file may lack them.
OPTIONAL_INTAKE_FIELDS = ("payments_tool", "payments_pull")

GOOD_INTAKE = {
    "product_type": "Free online tool",
    "platforms": "Web",
    "core_value_event": "User exports a finished file",
    "alternative_today": "A spreadsheet and screenshots",
    "price_and_trial": "Free tier; Pro 8 USD per month",
    "target_markets": "US, UK, DE",
    "monthly_paid_budget_cap": "0",
    "monthly_agent_budget_cap": "400",
    "founder_hours_per_week": "11",
    "existing_accounts_and_tools": "PostHog, Search Console",
    "launch_status": "Launched 3 weeks ago, 400 users",
    "legal_constraints": "none",
    "payments_tool": "none",
    "payments_pull": "no",
}


def intake_text(values=None, extra=None, drop=()):
    values = dict(GOOD_INTAKE if values is None else values)
    lines = ["---"]
    for k in INTAKE_FIELDS:
        if k in drop:
            continue
        lines.append("# Question for %s. Example: something." % k)
        lines.append("%s: %s" % (k, miniyaml.dumps({k: values.get(k, "")}).split(": ", 1)[1].rstrip("\n")))
    for k, v in (extra or {}).items():
        lines.append("%s: %s" % (k, v))
    lines.append("---")
    lines.append("")
    lines.append("Free notes.")
    return "\n".join(lines) + "\n"


def enable_list_text(product_type="", day0="", phase="", canvas_gate="no", awake=(), paused=()):
    return miniyaml.dumps({
        "product_type": product_type,
        "day0": day0,
        "phase": phase,
        "canvas_gate": canvas_gate,
        "awake": list(awake),
        "paused": list(paused),
    })


def card_text(brief_id="B-2026w43-01", agent="positioning_messaging_specialist", **over):
    fm = {
        "brief_id": brief_id, "agent": agent, "tier": "T2", "confidence": "0.8",
        "instruction_found": "no", "first_run": "yes", "sources": "drafts/x.md",
        "pii_scan": "clean", "status": "done", "action_hash": "none",
    }
    body_extra = over.pop("body_extra", "")
    fm.update(over)
    body = "\n".join("## %s\n\nnone\n" % s for s in cards.CARD_SECTIONS)
    return "---\n" + miniyaml.dumps(fm) + "---\n\n" + body + body_extra


def brief_text(brief_id="B-2026w43-01", drop_section=None):
    fm = {
        "brief_id": brief_id, "week": "2026-w43", "bet": "1", "owner": "positioning_messaging_specialist",
        "reviewers": "claims_fact_checker, compliance_policy_reviewer", "hitl_tier": "T2",
        "deadline": "2026-10-23", "status": "open", "friday_batch": "no",
    }
    body = "\n".join("## %s\n\nnone\n" % s for s in cards.BRIEF_SECTIONS if s != drop_section)
    return "---\n" + miniyaml.dumps(fm) + "---\n\n" + body


def provenance(agent="head_pmm", brief_id="B-2026w43-02", date=DATE):
    return ("<!-- provenance\nbrief_id: %s\nagent: %s\nsources: cards/%s.md\ndate: %s\n-->\n"
            % (brief_id, agent, brief_id, date))


def first_phase(product_type):
    return spec.rollout(product_type, ROOT)["phases"][0]["name"]


def phase(product_type, i):
    return spec.rollout(product_type, ROOT)["phases"][i]


def agents_through(product_type, last_index):
    out = []
    for ph in spec.rollout(product_type, ROOT)["phases"][: last_index + 1]:
        for a in ph["agents"]:
            if a not in out:
                out.append(a)
    return out


class TempRepo(object):
    _template = None

    @classmethod
    def build_template(cls):
        if cls._template and os.path.isdir(cls._template):
            return cls._template
        d = tempfile.mkdtemp(prefix="mkt-check-template-")
        r = cls(d, init=True)
        for a in spec.agent_ids(ROOT):
            r.write("agents-dormant/%s.md" % a, "---\nname: %s\ndescription: %s agent\n---\n\nROLE: %s\n" % (a, a, a))
        r.write(".claude/agents/.gitkeep", "")
        for folder in ("drafts", "briefs", "cards", "actions", "plan", "memory/proposals", "inputs/untrusted"):
            r.write(folder + "/.gitkeep", "")
        r.write("memory/00-intake.md", intake_text(dict((k, "") for k in INTAKE_FIELDS)))
        r.write("memory/enable-list.yaml", enable_list_text())
        r.write("memory/01-product-facts.md", "# Product facts\n\nNothing yet.\n")
        r.write("memory/02-positioning-canvas.md", "# Positioning canvas\n\nNothing yet.\n")
        r.write("memory/INDEX.md", "# Memory index\n")
        r.write("scripts/x.sh", "#!/bin/bash\necho x\n")
        r.commit("template")
        cls._template = d
        return d

    @classmethod
    def from_template(cls):
        src = cls.build_template()
        d = tempfile.mkdtemp(prefix="mkt-check-")
        shutil.rmtree(d)
        shutil.copytree(src, d, symlinks=True)
        return cls(d)

    @classmethod
    def cleanup_template(cls):
        if cls._template:
            shutil.rmtree(cls._template, ignore_errors=True)
            cls._template = None

    def __init__(self, path, init=False):
        self.path = path
        self.home = tempfile.mkdtemp(prefix="mkt-check-home-")
        self.gitconfig = os.path.join(self.home, "gitconfig")
        with open(self.gitconfig, "w") as f:
            # No automatic maintenance: a detached gc packs loose objects while a local clone
            # copies them ("failed to copy file").
            f.write("[user]\n\tname = mkt-test\n\temail = mkt-test@example.com\n[commit]\n\tgpgsign = false\n"
                    "[gc]\n\tauto = 0\n[maintenance]\n\tauto = false\n[receive]\n\tautogc = false\n")
        if init:
            self.git("init", "-q")
            self.git("symbolic-ref", "HEAD", "refs/heads/main")

    def env(self, date=COMMIT_TIME):
        env = dict(os.environ)
        for k in ("GITHUB_ACTIONS", "GITHUB_STEP_SUMMARY", "CLAUDE_PROJECT_DIR", "NOW_DATE",
                  "BASE_SHA", "HEAD_SHA", "HEAD_REF", "PR_LABELS", "GIT_DIR", "GIT_WORK_TREE"):
            env.pop(k, None)
        env["GIT_CONFIG_GLOBAL"] = self.gitconfig
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        env["GIT_AUTHOR_DATE"] = date
        env["GIT_COMMITTER_DATE"] = date
        return env

    def git(self, *args, **kw):
        proc = subprocess.run(["git"] + list(args), cwd=self.path, env=self.env(kw.get("date", COMMIT_TIME)),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if proc.returncode != 0:
            raise RuntimeError("git %s failed: %s" % (" ".join(args), proc.stderr.decode()))
        return proc.stdout.decode().strip()

    def write(self, rel, text):
        p = os.path.join(self.path, *rel.split("/"))
        d = os.path.dirname(p)
        if not os.path.isdir(d):
            os.makedirs(d)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)

    def read(self, rel):
        with open(os.path.join(self.path, *rel.split("/")), encoding="utf-8") as f:
            return f.read()

    def append(self, rel, text):
        self.write(rel, self.read(rel) + text)

    def rm(self, rel):
        self.git("rm", "-q", rel)

    def mv(self, a, b):
        self.git("mv", a, b)

    def wake(self, agent_id):
        self.mv("agents-dormant/%s.md" % agent_id, ".claude/agents/%s.md" % agent_id)

    def wake_many(self, agent_ids):
        """One `git mv` for many wakes (same result as wake() for each id)."""
        if agent_ids:
            self.git("mv", *(["agents-dormant/%s.md" % a for a in agent_ids] + [".claude/agents/"]))

    def pause(self, agent_id):
        self.mv(".claude/agents/%s.md" % agent_id, "agents-dormant/%s.md" % agent_id)

    def commit(self, msg="change", date=COMMIT_TIME):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", msg, date=date)
        return self.git("rev-parse", "HEAD")

    def branch(self, name):
        self.git("checkout", "-q", "-b", name)

    def checkout(self, name):
        self.git("checkout", "-q", name)

    def sha(self, ref="HEAD"):
        return self.git("rev-parse", ref)

    def run_check(self, check, ref, base="main", head="HEAD", labels=None, now=None, extra_env=None):
        """Run scripts/checks/<check>.py. Returns (exit code, combined output, summary text)."""
        env = self.env()
        env["BASE_SHA"] = self.sha(base)
        env["HEAD_SHA"] = self.sha(head)
        env["HEAD_REF"] = ref
        env["PR_LABELS"] = json.dumps(list(labels or []), indent=2)
        if now:
            env["NOW_DATE"] = now
        summary = os.path.join(self.home, "summary.md")
        if os.path.exists(summary):
            os.remove(summary)
        env["GITHUB_STEP_SUMMARY"] = summary
        env.update(extra_env or {})
        proc = subprocess.run([sys.executable, os.path.join(CHECKS, check + ".py")], cwd=self.path, env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        text = ""
        if os.path.exists(summary):
            with open(summary, encoding="utf-8") as f:
                text = f.read()
        return proc.returncode, proc.stdout.decode("utf-8", "replace"), text

    def close(self):
        shutil.rmtree(self.path, ignore_errors=True)
        shutil.rmtree(self.home, ignore_errors=True)


def day0_changes(repo, product_type="Free online tool", day0=DATE, intake=None, agents=None):
    """Stage the Day 0 PR content in the working tree: intake, enable list, wakes, plan."""
    values = dict(GOOD_INTAKE)
    values["product_type"] = product_type
    if intake:
        values.update(intake)
    repo.write("memory/00-intake.md", intake_text(values))
    agents = list(spec.foundation_agents(product_type, ROOT) if agents is None else agents)
    repo.wake_many(agents)
    repo.write("memory/enable-list.yaml", enable_list_text(
        product_type=product_type, day0=day0, phase=first_phase(product_type), awake=agents))
    repo.write("plan/foundation.md", "# Foundation plan\n\nBets from the rollout table.\n")


def merged_state(repo, product_type="Free online tool", day0=DATE, last_phase=0, canvas_gate="no",
                 paused=()):
    """Commit on main a state where every agent of phases 0..last_phase is awake."""
    values = dict(GOOD_INTAKE)
    values["product_type"] = product_type
    repo.write("memory/00-intake.md", intake_text(values))
    agents = [a for a in agents_through(product_type, last_phase) if a not in paused]
    repo.wake_many(agents)
    repo.write("memory/enable-list.yaml", enable_list_text(
        product_type=product_type, day0=day0, phase=phase(product_type, last_phase)["name"],
        canvas_gate=canvas_gate, awake=agents, paused=paused))
    return repo.commit("merged state")
