#!/usr/bin/env python3
"""The monthly scope audit of the tool access registry (roadmap Phase 2: "The monthly scope audit
runs in the sweep from week 7"; design/spec.json hitl.toolScopes; the department rule "Least
scope per tool"). The audit belongs to compliance_policy_reviewer. It has no model: every
finding comes from the files below, read at one commit of main, and control/trust.yaml.

What it compares

    registry  the table under "## Tool access registry" in memory/17-tracking-plan-registry.md,
              columns exactly: agent | tool | scope | secret store | granted by PR | date
    awake     an agent with a file in .claude/agents/ is awake; every other agent sleeps. Each
              file's `tools:` line is the agent's tool set (no line: it inherits every tool)
    sessions  the main session of a doer run plays chief_of_staff, head_analytics and cmo
              (MAIN_SESSION_ROLES in scripts/lib/killswitch.py) and holds every tool, so it runs
              every script on DOER_SCRIPTS (scripts/lib/bash_policy.py). A registry row for any
              awake one of the three covers what the main session reaches
    reach     analytics.sh reaches the host of the configured analytics vendor (R, the
              analytics key): ANALYTICS_HOST for posthog, api.cloudflare.com for cloudflare,
              from ANALYTICS_VENDOR (--analytics-vendor; the sweep passes the repository
              variable), both when it is unset or unknown;
              fetch_untrusted.sh reaches third-party hosts (R, no key) while
              scripts/fetch_untrusted.py refuses every host that carries a network secret
              (SECRET_HOSTS api.cloudflare.com and api.github.com, SECRET_HOST_VARS
              ANALYTICS_HOST; fetch_guarded), else those hosts too, with their secret; card.sh,
              fetch_control_memory.sh, lock.sh and open_pr.sh call the GitHub API of this
              repository (the platform: no registry row); day0.sh, route.sh and wake.sh stay
              local (LOCAL_SCRIPTS) while neither their text, nor the scripts/*.py they run,
              nor those files' direct scripts/lib imports name curl, wget, a URL or a socket
              library. Any other script on DOER_SCRIPTS counts as reaching an external host the
              audit cannot name (fail closed: a wrapper that runs a .py hides its host from a
              text check). WebFetch and WebSearch reach third-party hosts; an mcp__ tool its server
    hooks     ALLOWED_TOOLS and MCP_ALLOWED in .claude/hooks/hooks.py: any other tool is denied
              in every doer and control session, so it reaches nothing
    deny      permissions.deny in .claude/settings.json: a bare tool name, mcp__<server>,
              mcp__<server>__* or mcp__<server>__<tool> removes the tool in every mode
    design    design/spec.json: each agent's tools with their scopes (R, WD, WL, WL internal,
              spend), and hitl.toolScopes
    trust     control/trust.yaml on control-state: each agent's level and lanes

Findings (type, severity, rule)

    no-scope        block  missing: the row has no scope; unknown-scope: a scope that is not R,
                           WD, WL, WL internal or spend ("any grant without a scope is revoked")
    scope-too-wide  block  level-wl: WL without a lane the row names that the agent holds at L2
                           or L3 (L0 and L1 hold R or WD only); spend-lower-only: spend for any
                           agent but budget_controller holding lower=L3; always-human: WL on
                           pricing, payments, store submission or legal text; denied-in-settings:
                           a tool the deny list removes; design: a scope the agent's design tools
                           never give it (WL internal is open to every agent)
    sleeping-agent  warn   asleep: the agent has no file in .claude/agents/; unknown-agent: not
                           an agent of the design
    unregistered    block  a tool a session can reach (after the hook allowlist and the deny
                           list) that reaches outside the repository, with no registry row for
                           one of its holders
    no-pr           warn   the "granted by PR" cell names no pull request (#12, or a /pull/12 link)

Registry text never enters the output, the ledger or the page: a tool is named by a recognised
key (scripts/<name>.sh or .py, .github/workflows/<name>.yml, mcp__<server>[__<tool>], WebFetch,
WebSearch) or by its registry line; an agent cell that is not an id becomes "?".

The sweep (scripts/control/sweep_scan.py) runs it on the first sweep of each calendar month in
MKT_TZ from week 7 after day0 (memory/enable-list.yaml): the first sweep whose month has no
scope-audit line in control/ledger/controls.md. scripts/control/sweep_apply.py writes one
scope-audit line per finding (one `clean` line when there is none) and pages the owner when a
finding is a block.

CLI

    scope_audit.py run [--root DIR] [--ref REF] [--trust FILE] [--date YYYY-MM-DD]
                       [--json FILE] [--md FILE] [--analytics-vendor posthog|cloudflare]
    scope_audit.py due [--root DIR] [--ref REF] [--ledger FILE] [--date YYYY-MM-DD] [--force]

--root is the repository (default: this checkout); with --ref the files are read from that git
commit instead of the working tree. --date defaults to today in MKT_TZ. run prints the Markdown
summary unless --md is given; exit 0 when there is no block finding, 1 when there is one or the
audit is incomplete (an input could not be read), 2 on a usage or file error. due prints JSON;
exit 0 when the audit is due, 1 when it is not, 2 on an error.
"""

import ast
import datetime
import json
import os
import re
import subprocess
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import REPO_ROOT, ladder  # noqa: E402
from lib import miniyaml, runclock  # noqa: E402

__all__ = [
    "REGISTRY_PATH", "ENABLE_LIST_PATH", "AGENTS_DIR", "SETTINGS_PATH", "HOOKS_PATH", "BASH_POLICY_PATH",
    "KILLSWITCH_PATH", "SPEC_PATH", "WATCHED_PATHS", "START_WEEK", "EVENT", "CONTROL", "COLUMNS", "TYPES",
    "SCRIPT_REACH", "PLATFORM_SCRIPTS", "LOCAL_SCRIPTS", "FALLBACK_TOOLS", "script_code",
    "FETCH_GUARD_FILE", "FETCH_SECRET_HOSTS", "FETCH_SECRET_VARS", "FETCH_UNGUARDED", "fetch_guarded",
    "ANALYTICS_VENDORS", "ANALYTICS_REACH", "analytics_vendor", "analytics_reach",
    "SEVERITY", "MAIN_SESSION", "FsReader", "GitReader", "parse_registry", "parse_scope", "tool_key",
    "design_scopes", "deny_rules", "gate", "month_done", "due", "audit", "markdown", "ledger_reason",
    "clean_reason", "ledger_rows", "page_title", "page_body", "month_start",
]

REGISTRY_PATH = "memory/17-tracking-plan-registry.md"
ENABLE_LIST_PATH = "memory/enable-list.yaml"
AGENTS_DIR = ".claude/agents"
SETTINGS_PATH = ".claude/settings.json"
HOOKS_PATH = ".claude/hooks/hooks.py"
BASH_POLICY_PATH = "scripts/lib/bash_policy.py"
KILLSWITCH_PATH = "scripts/lib/killswitch.py"
SPEC_PATH = "design/spec.json"
# Files whose change can move a finding; an open pull request that touches one is named to the
# reviewer (sweep_scan.py).
WATCHED_PATHS = (REGISTRY_PATH, AGENTS_DIR, ENABLE_LIST_PATH, SETTINGS_PATH, HOOKS_PATH, BASH_POLICY_PATH,
                 SPEC_PATH)
START_WEEK = 7
EVENT = "scope-audit"
CONTROL = "compliance_policy_reviewer"
COLUMNS = ("agent", "tool", "scope", "secret store", "granted by pr", "date")
TYPES = ("no-scope", "scope-too-wide", "unregistered", "sleeping-agent", "no-pr")
SEVERITY = {"no-scope": "block", "scope-too-wide": "block", "unregistered": "block",
            "sleeping-agent": "warn", "no-pr": "warn"}
MAIN_SESSION = "main-session"
DEFAULT_MAIN_SESSION_ROLES = ("chief_of_staff", "head_analytics", "cmo")
SCOPE_NAMES = ("R", "WD", "WL", "WL internal", "spend")

# What each session script reaches. Scripts not named here are classified by their text.
# analytics.sh's entry is the reach when the analytics vendor is not known (analytics_reach).
SCRIPT_REACH = {
    "analytics.sh": {"reaches": "the analytics vendor host (ANALYTICS_HOST for posthog, api.cloudflare.com for "
                                "cloudflare; ANALYTICS_VENDOR not given to the audit)",
                     "scope": "R", "secret": "analytics key"},
    "fetch_untrusted.sh": {"reaches": "third-party hosts, never a host that carries a network secret (SECRET_HOSTS "
                                      "and ANALYTICS_HOST in scripts/fetch_untrusted.py)",
                           "scope": "R", "secret": ""},
}
# fetch_untrusted.sh holds no key only while scripts/fetch_untrusted.py refuses the hosts the proxy
# attaches a network secret to: the analytics hosts (api.cloudflare.com; ANALYTICS_HOST for
# PostHog) and the GitHub API. Without that guard it reaches them too, with their secret.
FETCH_GUARD_FILE = "scripts/fetch_untrusted.py"
FETCH_SECRET_HOSTS = ("api.cloudflare.com", "api.github.com")
FETCH_SECRET_VARS = ("ANALYTICS_HOST",)
FETCH_UNGUARDED = {"reaches": "third-party hosts and the hosts that carry a network secret (api.cloudflare.com, "
                              "api.github.com, ANALYTICS_HOST): scripts/fetch_untrusted.py does not refuse them",
                   "scope": "R", "secret": "the network secret the proxy attaches to those hosts (the analytics key or "
                                           "token)"}
# The host scripts/analytics.sh calls for each value of ANALYTICS_VENDOR (scripts/analytics.py).
ANALYTICS_VENDORS = ("posthog", "cloudflare")
ANALYTICS_REACH = {
    "posthog": {"reaches": "the PostHog API host in ANALYTICS_HOST", "scope": "R", "secret": "PostHog read key"},
    "cloudflare": {"reaches": "api.cloudflare.com (Workers Analytics Engine SQL API)", "scope": "R",
                   "secret": "Cloudflare API token, Account Analytics: Read"},
}
# Scripts that call only the GitHub API of this repository (card.sh: `gh api` reads in prs and
# rerun; read_snapshot.sh: the contents API on the branch data, CONTRACTS.md section 21). Every
# DOER_SCRIPTS entry must be in SCRIPT_REACH, PLATFORM_SCRIPTS or LOCAL_SCRIPTS; an unlisted one
# counts as an external reach (tests/scope_audit keeps the lists complete).
PLATFORM_SCRIPTS = ("card.sh", "fetch_control_memory.sh", "lock.sh", "open_pr.sh", "read_snapshot.sh")
LOCAL_SCRIPTS = ("day0.sh", "route.sh", "wake.sh")
# The tools a session may hold when the hook constants cannot be read: every tool the hook
# could allow plus the web tools, so an incomplete audit over-reports reach (fail closed).
FALLBACK_TOOLS = ("Read", "Glob", "Grep", "Write", "Edit", "MultiEdit", "Bash", "Agent", "Task", "Skill",
                  "WebFetch", "WebSearch")
TOOL_REACH = {
    "WebFetch": {"reaches": "third-party hosts", "scope": "R", "secret": ""},
    "WebSearch": {"reaches": "search engine and third-party hosts", "scope": "R", "secret": ""},
}
# Tools a main session could be given beyond ALLOWED_TOOLS; listed so the output shows them blocked.
EXTRA_SESSION_TOOLS = ("WebFetch", "WebSearch")
_NETWORK = re.compile(r"\b(?:curl|wget)\b|https?://|\burllib\b|\bhttp\.client\b|\bsocket\b|\brequests\.")
# A .py file a shell script runs from scripts/ ("$here/route.py", "scripts/x.py").
_RUNS_PY = re.compile(r"(?:\$here/|\$\{here\}/|\bscripts/|\$root/scripts/)([A-Za-z0-9_-]+\.py)\b")
_LIB_IMPORT = re.compile(r"^\s*from\s+lib\s+import\s+([A-Za-z0-9_, ]+)", re.M)
_PLAIN_IMPORT = re.compile(r"^\s*import\s+([A-Za-z0-9_]+)\b", re.M)
# The design: pricing, payments, store submission and legal text have no WL for any agent.
ALWAYS_HUMAN_WORDS = (
    "price", "prices", "pricing", "payment", "payments", "billing", "checkout", "paywall", "refund", "refunds",
    "store submission", "app store connect", "play console", "legal", "terms of service", "privacy policy",
    "contract", "contracts", "stripe", "paddle", "revenuecat", "superwall", "chargebee", "lemonsqueezy",
    "lemon squeezy", "docusign", "pandadoc", "ironclad",
)
EMPTY_CELLS = ("", "-", "--", "none", "n/a", "na", "pending", "tbd", "?")

_HEADING = re.compile(r"^##\s+tool access registry\s*$", re.I)
_LEVEL2 = re.compile(r"^#{1,2}\s")
_SEPARATOR = re.compile(r"^\|(\s*:?-{3,}:?\s*\|)+\s*$")
_ID = re.compile(r"^[a-z][a-z0-9_]{0,63}\Z")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}\Z")
_MONTH = re.compile(r"^(\d{4})-(\d{2})\Z")
_PR = re.compile(r"(?:#|/pull/|\bPR\s+#?)(\d{1,7})\b", re.I)
_LOGIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}\Z")
_KEYS = (
    re.compile(r"\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml"),
    re.compile(r"\bscripts/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*\.(?:sh|py)\b"),
    re.compile(r"\bmcp__[A-Za-z0-9_*-]+"),
    re.compile(r"\b(?:WebFetch|WebSearch)\b"),
)
_BARE_SCRIPT = re.compile(r"(?<![/A-Za-z0-9_.-])([a-z0-9][a-z0-9_-]*\.sh)\b")
_SCOPE_PARTS = (
    ("R", re.compile(r"^(?:r|read)$", re.I)),
    ("WD", re.compile(r"^(?:wd|write[ -]draft)$", re.I)),
    ("WL internal", re.compile(r"^wl[ -]internal$", re.I)),
    ("WL", re.compile(r"^(?:wl|write[ -]live)(?:\s*[:(]?\s*(?:lane\s+)?([a-z0-9][a-z0-9_:.-]{0,63})\s*\)?)?$", re.I)),
    ("spend", re.compile(r"^spend(?:\s*[:(]?\s*lower[ -]only\s*\)?)?$", re.I)),
)
_SCOPE_SPLIT = re.compile(r"\s*(?:[,;+/]|\band\b)\s*", re.I)


class AuditError(Exception):
    """An input the audit needs cannot be read (usage or file error in the CLI)."""


# ---------------------------------------------------------------- readers

class FsReader(object):
    """Files of a working tree."""

    def __init__(self, root):
        self.root = os.path.abspath(root)
        self.ref = None

    def _path(self, rel):
        return os.path.join(self.root, *rel.split("/"))

    def read(self, rel):
        try:
            with open(self._path(rel), encoding="utf-8") as f:
                return f.read()
        except (OSError, UnicodeDecodeError):
            return None

    def list(self, rel):
        try:
            return sorted(n for n in os.listdir(self._path(rel)) if os.path.isfile(os.path.join(self._path(rel), n)))
        except OSError:
            return []


class GitReader(object):
    """Files of one commit in a git repository (nothing is checked out)."""

    def __init__(self, repo, ref):
        self.repo = os.path.abspath(repo)
        self.ref = ref

    def _git(self, args):
        env = dict(os.environ)
        env["GIT_TERMINAL_PROMPT"] = "0"
        return subprocess.run(["git", "-C", self.repo, "-c", "core.quotepath=off"] + list(args),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)

    def read(self, rel):
        p = self._git(["cat-file", "blob", "%s:%s" % (self.ref, rel)])
        if p.returncode != 0:
            return None
        try:
            return p.stdout.decode("utf-8")
        except UnicodeDecodeError:
            return None

    def list(self, rel):
        # -z: a name with a line break is one name (git would quote it, and splitlines would cut it).
        p = self._git(["ls-tree", "--name-only", "-z", self.ref, "--", rel.rstrip("/") + "/"])
        if p.returncode != 0:
            return []
        names = []
        for line in p.stdout.decode("utf-8", "surrogateescape").split("\0"):
            if line.startswith(rel.rstrip("/") + "/"):
                names.append(line[len(rel.rstrip("/")) + 1:])
        return sorted(n for n in names if n and "/" not in n)


# ---------------------------------------------------------------- small parsers

def _cells(line):
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    return [c.strip() for c in re.split(r"(?<!\\)\|", s)]


def _norm_header(cell):
    return " ".join(cell.replace("`", "").replace("*", "").split()).lower()


def tool_key(cell):
    """The recognised tool key in a registry tool cell, or "" when there is none."""
    text = str(cell or "")
    for rx in _KEYS:
        m = rx.search(text)
        if m:
            return m.group(0)
    m = _BARE_SCRIPT.search(text)
    if m:
        return "scripts/" + m.group(1)
    return ""


def parse_scope(cell):
    """(scopes, lane, problem). scopes: the scope names in the cell, in order; lane: the lane a WL
    scope names, or None; problem: None, "missing" or "unknown-scope"."""
    s = " ".join(str(cell or "").replace("`", " ").split())
    if s.lower() in EMPTY_CELLS:
        return [], None, "missing"
    scopes, lane = [], None
    for part in _SCOPE_SPLIT.split(s):
        part = part.strip()
        if not part:
            continue
        for name, rx in _SCOPE_PARTS:
            m = rx.match(part)
            if m:
                if name == "WL" and m.group(1):
                    lane = m.group(1).lower()
                if name not in scopes:
                    scopes.append(name)
                break
        else:
            return scopes, lane, "unknown-scope"
    if not scopes:
        return [], None, "missing"
    return scopes, lane, None


def _pr_number(cell):
    m = _PR.search(str(cell or ""))
    return int(m.group(1)) if m else None


def parse_registry(text):
    """(rows, errors) from the registry section text. Each row: line, agent (an id or "?"),
    tool (a key or ""), scopes, lane, scope_problem, pr (int or None), date (or None),
    secret_store (True when the cell names one), cells (the cell count), and _text (the raw tool
    cell, kept in memory for the keyword checks and never written out)."""
    if text is None:
        return [], ["%s could not be read" % REGISTRY_PATH]
    lines = text.split("\n")
    start = next((i for i, l in enumerate(lines) if _HEADING.match(l.strip())), None)
    if start is None:
        return [], ["%s has no '## Tool access registry' section" % REGISTRY_PATH]
    end = next((j for j in range(start + 1, len(lines)) if _LEVEL2.match(lines[j])), len(lines))
    header = None
    for k in range(start + 1, end - 1):
        if lines[k].strip().startswith("|") and _SEPARATOR.match(lines[k + 1].strip()):
            header = k
            break
    if header is None:
        return [], ["the tool access registry section has no table"]
    if [_norm_header(c) for c in _cells(lines[header])] != list(COLUMNS):
        return [], ["the tool access registry table's columns are not: agent | tool | scope | secret store | "
                    "granted by PR | date"]
    rows = []
    for k in range(header + 2, end):
        s = lines[k].strip()
        if not s.startswith("|"):
            break
        raw = _cells(lines[k])
        cells = (raw + [""] * len(COLUMNS))[:len(COLUMNS)]
        agent_cell = cells[0].replace("`", "").strip()
        scopes, lane, problem = parse_scope(cells[2])
        date = cells[5].replace("`", "").strip()
        rows.append({
            "line": k + 1,
            "agent": agent_cell if _ID.match(agent_cell) else "?",
            "tool": tool_key(cells[1]),
            "scopes": scopes,
            "lane": lane,
            "scope_problem": problem,
            "pr": _pr_number(cells[4]),
            "date": date if _DATE.match(date) else None,
            "secret_store": cells[3].replace("`", "").strip().lower() not in EMPTY_CELLS,
            "cells": len(raw),
            "_text": cells[1],
        })
    return rows, []


def design_scopes(tools):
    """The scope names an agent's design tools give it ("PostHog (R)", "Webflow (WD; WL at L2 ...)",
    "Ads APIs (R; spend: lower caps and pause only)", "Notion (WL internal)")."""
    out = set()
    for t in tools or []:
        m = re.search(r"\(([^()]*)\)\s*$", str(t))
        if not m:
            continue
        for part in m.group(1).split(";"):
            p = part.strip()
            if re.match(r"^R\b", p):
                out.add("R")
            elif re.match(r"^WD\b", p):
                out.add("WD")
            elif re.match(r"^WL internal\b", p):
                out.add("WL internal")
            elif re.match(r"^WL\b", p):
                out.add("WL")
            elif re.match(r"^spend\b", p):
                out.add("spend")
    return out


def deny_rules(settings_text):
    """(tools, mcp, servers) the deny list removes whole: bare tool names, mcp__ rules (server
    or tool), and the server names. Raises ValueError when the file is not the settings JSON."""
    data = json.loads(settings_text)
    deny = ((data.get("permissions") or {}).get("deny") or []) if isinstance(data, dict) else None
    if not isinstance(deny, list):
        raise ValueError("permissions.deny is not a list")
    tools, mcp, servers = set(), [], set()
    for rule in deny:
        if not isinstance(rule, str) or "(" in rule:
            continue   # Bash(...), Edit(...), WebFetch(domain:...) limit a tool; they do not remove it
        r = rule.strip()
        if r.startswith("mcp__"):
            body = r[len("mcp__"):]
            server = body.split("__", 1)[0]
            if any(ch in server for ch in "*?["):
                # A glob in the server name, such as mcp__* (decision M11). The audit does not count a glob as a
                # removal until a test records how Claude Code matches it, so the reach it reports stays the
                # wider one (fail closed); the hook's empty MCP_ALLOWED still holds every MCP tool back.
                continue
            if server:
                servers.add(server)
                mcp.append(r[:-3] if r.endswith("__*") else r)
        elif re.match(r"^[A-Za-z][A-Za-z0-9_]*\Z", r):
            tools.add(r)
    return tools, mcp, servers


def _denied(tool, deny):
    tools, mcp, _servers = deny
    if tool in tools:
        return True
    if tool.startswith("mcp__"):
        for rule in mcp:
            if tool == rule or tool.startswith(rule + "__"):
                return True
    return False


def _literals(text, names):
    """{name: value} for top-level `NAME = <literal>` assignments in Python source."""
    out = {}
    tree = ast.parse(text)
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name in names:
                try:
                    out[name] = ast.literal_eval(node.value)
                except ValueError:
                    pass
    return out


def _frontmatter_tools(text):
    """The agent file's tools list, or None when the front matter has no tools line."""
    lines = (text or "").split("\n")
    if not lines or lines[0].strip() != "---":
        return None
    for line in lines[1:]:
        if line.strip() == "---":
            break
        m = re.match(r"^tools:\s*(.*)$", line)
        if m:
            value = m.group(1).split(" #", 1)[0].strip().strip("[]")
            return [t.strip().strip("'\"") for t in value.split(",") if t.strip()]
    return None


def _words(text):
    return " " + " ".join(re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).split()) + " "


# ---------------------------------------------------------------- the gate

def month_of(day):
    return "%04d-%02d" % (day.year, day.month)


def month_start(month):
    """The first day of a YYYY-MM month as a date."""
    m = _MONTH.match(str(month or ""))
    if not m:
        raise ValueError("a month is YYYY-MM")
    return datetime.date(int(m.group(1)), int(m.group(2)), 1)


def gate(enable_text, today, force=False):
    """{"due", "reason", "month", "week", "day0"}: the week-7 gate only (the ledger is month_done)."""
    out = {"due": False, "reason": "", "month": month_of(today), "week": None, "day0": None, "forced": bool(force)}
    day0 = None
    if enable_text is not None:
        try:
            data = miniyaml.loads(enable_text)
        except miniyaml.MiniYamlError:
            data = {}
        value = str((data or {}).get("day0") or "").strip()
        day0 = ladder.parse_date(value)
    if day0 is not None:
        out["day0"] = day0.isoformat()
        days = (today - day0).days
        out["week"] = days // 7 if days >= 0 else None
    if force:
        out.update(due=True, reason="forced: the dispatch input scope_audit or --force")
        return out
    if day0 is None:
        out["reason"] = "day0 is not set in %s; the audit starts in week %d" % (ENABLE_LIST_PATH, START_WEEK)
    elif out["week"] is None or out["week"] < START_WEEK:
        out["reason"] = "week %s after day0; the audit starts in week %d" % (
            out["week"] if out["week"] is not None else "before 0", START_WEEK)
    else:
        out.update(due=True, reason="first sweep of %s from week %d" % (out["month"], START_WEEK))
    return out


def month_done(ledger_text, month):
    """True when control/ledger/controls.md holds a scope-audit line for month (YYYY-MM)."""
    for row in ladder.parse_ledger(ledger_text or ""):
        if row["event"] == EVENT and row["reason"].startswith(month + " "):
            return True
    return False


def due(enable_text, today, ledger_text=None, force=False):
    """The full decision: the gate, then (unless forced) no scope-audit line this month. An
    unreadable ledger (None) does not stop the audit."""
    g = gate(enable_text, today, force)
    if g["due"] and not force and ledger_text is not None and month_done(ledger_text, g["month"]):
        g.update(due=False, reason="the scope audit for %s is already in control/ledger/controls.md" % g["month"])
    return g


# ---------------------------------------------------------------- the audit

def script_code(name, reader):
    """[(path, text)]: scripts/<name>, the scripts/*.py files it runs, and the scripts/lib modules
    and scripts/*.py modules those import directly. Unreadable files are left out."""
    out, seen = [], set()

    def add(rel):
        if rel in seen:
            return None
        seen.add(rel)
        text = reader.read(rel)
        if text is not None:
            out.append((rel, text))
        return text

    sh = add("scripts/" + name)
    pys = sorted(set(_RUNS_PY.findall(sh or "")))
    for py in pys:
        text = add("scripts/" + py)
        if not text:
            continue
        for group in _LIB_IMPORT.findall(text):
            for mod in group.split(","):
                mod = mod.strip()
                if re.match(r"^[A-Za-z0-9_]+\Z", mod):
                    add("scripts/lib/%s.py" % mod)
        for mod in _PLAIN_IMPORT.findall(text):
            if reader.read("scripts/%s.py" % mod) is not None:
                add("scripts/%s.py" % mod)
    return out


def analytics_vendor(value):
    """'posthog' or 'cloudflare' from an ANALYTICS_VENDOR value; '' when it is unset or unknown."""
    v = (value or "").strip()
    return v if v in ANALYTICS_VENDORS else ""


def analytics_reach(vendor):
    """What scripts/analytics.sh reaches for the vendor: its host, scope and secret. An unknown
    vendor names both hosts."""
    return dict(ANALYTICS_REACH.get(analytics_vendor(vendor)) or SCRIPT_REACH["analytics.sh"])


def fetch_guarded(reader):
    """True when scripts/fetch_untrusted.py refuses every host that carries a network secret: its
    SECRET_HOSTS tuple names FETCH_SECRET_HOSTS, its SECRET_HOST_VARS tuple names FETCH_SECRET_VARS,
    and check_url calls secret_hosts(). An unreadable file is not guarded (fail closed)."""
    text = reader.read(FETCH_GUARD_FILE) or ""
    hosts = re.search(r"^SECRET_HOSTS\s*=\s*\(([^)]*)\)", text, re.M)
    names = re.search(r"^SECRET_HOST_VARS\s*=\s*\(([^)]*)\)", text, re.M)
    check = re.search(r"^def check_url\(.*?(?=^def |\Z)", text, re.M | re.S)
    if not hosts or not names or not check or "secret_hosts(" not in check.group(0):
        return False
    return (all('"%s"' % h in hosts.group(1) for h in FETCH_SECRET_HOSTS)
            and all('"%s"' % v in names.group(1) for v in FETCH_SECRET_VARS))


def _script_reach(name, reader, vendor=None):
    """{"kind": external|platform|local, ...} for a session script. A script on no list is
    external (fail closed); a listed local one turns external when its code names a host."""
    if name == "analytics.sh":
        return dict(analytics_reach(vendor), kind="external")
    if name == "fetch_untrusted.sh" and not fetch_guarded(reader):
        return dict(FETCH_UNGUARDED, kind="external")
    if name in SCRIPT_REACH:
        return dict(SCRIPT_REACH[name], kind="external")
    if name in PLATFORM_SCRIPTS:
        return {"kind": "platform", "reaches": "GitHub API of this repository"}
    code = script_code(name, reader)
    named = next((rel for rel, text in code if _NETWORK.search(text)), None)
    if name in LOCAL_SCRIPTS and named is None:
        return {"kind": "local"}
    if named is not None:
        where = "the script" if named == "scripts/" + name else named
        return {"kind": "external", "reaches": "an external host named in %s" % where, "scope": "", "secret": ""}
    return {"kind": "external", "reaches": "an external host the audit cannot name (a session script on none of "
                                           "its lists)", "scope": "", "secret": ""}


def _expand(holder, holders, tools, reader, doer_scripts, platform, vendor=None):
    """Capabilities that reach outside the repository, from a session's reachable tools."""
    caps = []
    for tool in tools:
        if tool == "Bash":
            for name in doer_scripts:
                reach = _script_reach(name, reader, vendor)
                key = "scripts/" + name
                if reach["kind"] == "external":
                    caps.append({"holder": holder, "agents": list(holders), "tool": key, "via": "Bash",
                                 "reaches": reach["reaches"], "scope": reach.get("scope", ""),
                                 "secret": reach.get("secret", "")})
                elif reach["kind"] == "platform":
                    platform.append({"holder": holder, "tool": key, "reaches": reach["reaches"]})
        elif tool in TOOL_REACH:
            r = TOOL_REACH[tool]
            caps.append({"holder": holder, "agents": list(holders), "tool": tool, "via": tool,
                         "reaches": r["reaches"], "scope": r["scope"], "secret": r["secret"]})
        elif tool.startswith("mcp__"):
            server = tool[len("mcp__"):].split("__", 1)[0]
            caps.append({"holder": holder, "agents": list(holders), "tool": tool, "via": tool,
                         "reaches": "MCP server %s" % server, "scope": "", "secret": ""})
    return caps


def _covers(row, cap):
    if row["agent"] not in cap["agents"] or not row["tool"]:
        return False
    if row["tool"] == cap["tool"]:
        return True
    return cap["tool"].startswith("mcp__") and cap["tool"].startswith(row["tool"] + "__")


def _finding(ftype, agent, tool, scope="", rule="", line=None, detail=""):
    return {"id": "", "type": ftype, "severity": SEVERITY[ftype], "agent": agent, "tool": tool,
            "scope": scope, "rule": rule, "line": line, "detail": detail}


def _tool_label(row):
    return row["tool"] or "line-%d" % row["line"]


def _row_findings(row, awake, spec_agents, trust, deny, controls):
    out = []
    agent, tool = row["agent"], _tool_label(row)
    line = row["line"]
    scope_text = ", ".join(row["scopes"])
    known = agent in spec_agents
    if row["scope_problem"]:
        detail = ("registry line %d grants %s with no scope" % (line, tool) if row["scope_problem"] == "missing"
                  else "registry line %d: the scope is not R, WD, WL, WL internal or spend" % line)
        out.append(_finding("no-scope", agent, tool, scope_text, row["scope_problem"], line, detail))
    t = trust.get(agent) or {}
    lanes = t.get("lanes") or {}
    level = t.get("level") or ""
    words = _words(row["_text"])
    dscopes = design_scopes((spec_agents.get(agent) or {}).get("tools")) if known else set()
    for scope in row["scopes"]:
        if scope == "WL":
            if not row["lane"]:
                out.append(_finding("scope-too-wide", agent, tool, scope, "level-wl", line,
                                    "WL names no lane; write-live exists only for a named lane held at L2 or L3"))
            elif lanes.get(row["lane"]) not in ("L2", "L3"):
                out.append(_finding("scope-too-wide", agent, tool, scope, "level-wl", line,
                                    "WL on lane %s, which %s does not hold at L2 or L3 in control/trust.yaml "
                                    "(level %s)" % (row["lane"], agent, level or "unknown")))
            if any(" %s " % w in words for w in ALWAYS_HUMAN_WORDS):
                out.append(_finding("scope-too-wide", agent, tool, scope, "always-human", line,
                                    "no agent holds WL on pricing, payments, store submission or legal text"))
        if scope == "spend":
            ok = agent == "budget_controller" and agent in controls and lanes.get("lower") == "L3" \
                and level == "L3"
            if not ok:
                out.append(_finding("scope-too-wide", agent, tool, scope, "spend-lower-only", line,
                                    "spend is only for budget_controller holding lower=L3, lower-only"))
        if known and scope != "WL internal":
            allowed = {"R": bool(dscopes), "WD": bool({"WD", "WL"} & dscopes), "WL": "WL" in dscopes,
                       "spend": "spend" in dscopes}[scope]
            if not allowed:
                out.append(_finding("scope-too-wide", agent, tool, scope, "design", line,
                                    "design/spec.json gives %s %s, not %s" % (
                                        agent, ", ".join(sorted(dscopes)) or "no scope", scope)))
    if row["tool"] and _denied(row["tool"], deny) and row["scopes"]:
        out.append(_finding("scope-too-wide", agent, tool, scope_text, "denied-in-settings", line,
                            "the deny list in %s removes this tool in every mode" % SETTINGS_PATH))
    if not known:
        out.append(_finding("sleeping-agent", agent, tool, scope_text, "unknown-agent", line,
                            "registry line %d names no agent of design/spec.json" % line))
    elif agent not in awake:
        out.append(_finding("sleeping-agent", agent, tool, scope_text, "asleep", line,
                            "%s has no file in %s/" % (agent, AGENTS_DIR)))
    if row["pr"] is None:
        out.append(_finding("no-pr", agent, tool, scope_text, "", line,
                            "registry line %d names no pull request number under granted by PR" % line))
    return out


def audit(reader, trust_text, today=None, week=None, analytics_vendor_value=None):
    """Run the audit on the files the reader gives and the control/trust.yaml text (None when it
    could not be read). analytics_vendor_value is ANALYTICS_VENDOR as the sweep sees it (the
    repository variable); it picks the host scripts/analytics.sh reaches. Returns the result dict
    (version 1); complete is False when an input was missing, and the checks that needed it ran
    fail closed."""
    today = today or runclock.today()
    errors, notes = [], []
    vendor = analytics_vendor(analytics_vendor_value)
    if (analytics_vendor_value or "").strip() and not vendor:
        notes.append("ANALYTICS_VENDOR is not posthog or cloudflare; the analytics reach names both hosts")

    spec_text = reader.read(SPEC_PATH)
    try:
        spec = json.loads(spec_text) if spec_text is not None else None
        spec_agents = {a["id"]: a for a in spec["agents"]}
    except (ValueError, TypeError, KeyError):
        raise AuditError("%s could not be read" % SPEC_PATH)
    controls = set(a for a, v in spec_agents.items() if v.get("level") == "Control")

    rows, reg_errors = parse_registry(reader.read(REGISTRY_PATH))
    errors.extend(reg_errors)

    hooks_text = reader.read(HOOKS_PATH)
    try:
        consts = _literals(hooks_text, ("ALLOWED_TOOLS", "MCP_ALLOWED")) if hooks_text is not None else {}
    except SyntaxError:
        consts = {}
    allowed = consts.get("ALLOWED_TOOLS")
    mcp_allowed = consts.get("MCP_ALLOWED")
    if not isinstance(allowed, (tuple, list)) or not isinstance(mcp_allowed, (tuple, list)):
        errors.append("ALLOWED_TOOLS or MCP_ALLOWED could not be read from %s; every tool counts as allowed"
                      % HOOKS_PATH)
        allowed, mcp_allowed, hook_known = (), (), False
    else:
        hook_known = True

    policy_text = reader.read(BASH_POLICY_PATH)
    try:
        doer_scripts = _literals(policy_text, ("DOER_SCRIPTS",)).get("DOER_SCRIPTS") if policy_text else None
    except SyntaxError:
        doer_scripts = None
    if not isinstance(doer_scripts, (tuple, list)):
        errors.append("DOER_SCRIPTS could not be read from %s" % BASH_POLICY_PATH)
        doer_scripts = ()

    ks_text = reader.read(KILLSWITCH_PATH)
    try:
        roles = _literals(ks_text, ("MAIN_SESSION_ROLES",)).get("MAIN_SESSION_ROLES") if ks_text else None
    except SyntaxError:
        roles = None
    if not isinstance(roles, (tuple, list)):
        notes.append("MAIN_SESSION_ROLES not found in %s; using chief_of_staff, head_analytics, cmo"
                     % KILLSWITCH_PATH)
        roles = DEFAULT_MAIN_SESSION_ROLES

    try:
        deny = deny_rules(reader.read(SETTINGS_PATH) or "")
    except (ValueError, TypeError, AttributeError):
        errors.append("%s could not be read; no tool counts as denied" % SETTINGS_PATH)
        deny = (set(), [], set())

    if trust_text is None:
        errors.append("control/trust.yaml could not be read; every agent counts as L0 without lanes")
        trust = {}
    else:
        try:
            trust = ladder.parse_trust(trust_text)
        except ladder.TrustError:
            errors.append("control/trust.yaml does not parse; every agent counts as L0 without lanes")
            trust = {}

    # Awake agents and their tools.
    awake, agents_out, files = [], [], {}
    for name in reader.list(AGENTS_DIR):
        if not name.endswith(".md"):
            continue
        aid = name[:-3]
        if aid not in spec_agents:
            notes.append("%s/%s is not an agent of the design; left out"
                         % (AGENTS_DIR, name if _ID.match(aid) else "?"))
            continue
        awake.append(aid)
        files[aid] = reader.read("%s/%s" % (AGENTS_DIR, name))
    awake_set = set(awake)
    main_roles = [r for r in roles if r in awake_set]

    def hook_allows(tool):
        if not hook_known:
            return True
        if tool.startswith("mcp__"):
            return tool in mcp_allowed
        return tool in allowed

    capabilities, blocked, platform = [], [], []

    def session(holder, holders, candidates):
        reach = []
        for tool in candidates:
            if not hook_allows(tool):
                blocked.append({"holder": holder, "tool": tool, "by": "hook allowlist"})
            elif _denied(tool, deny):
                blocked.append({"holder": holder, "tool": tool, "by": "settings deny list"})
            else:
                reach.append(tool)
        capabilities.extend(_expand(holder, holders, reach, reader, doer_scripts, platform, vendor))
        return reach

    if hook_known:
        every_tool = list(allowed) + list(mcp_allowed)
    else:
        # Unknown constants: a superset, so the reach is over-reported, never dropped (fail closed).
        named_mcp = sorted(set(r["tool"] for r in rows if r["tool"].startswith("mcp__")) | set(deny[1]))
        every_tool = list(FALLBACK_TOOLS) + [t for t in named_mcp if t not in FALLBACK_TOOLS]
    for aid in awake:
        tools = _frontmatter_tools(files.get(aid))
        inherits = tools is None
        cand = every_tool if inherits else tools
        t = trust.get(aid) or {}
        reach = session(aid, [aid], [x for x in cand if isinstance(x, str)])
        agents_out.append({"id": aid, "level": t.get("level") or "", "lanes": t.get("lanes") or {},
                           "main_session": aid in main_roles, "tools": tools if tools is not None else "inherits all",
                           "reachable_tools": reach,
                           "design_scopes": sorted(design_scopes(spec_agents[aid].get("tools")))})
    if main_roles:
        session(MAIN_SESSION, main_roles, every_tool + [x for x in EXTRA_SESSION_TOOLS if x not in every_tool])
    else:
        notes.append("no main-session role (%s) is awake; the main session's reach is not audited" % ", ".join(roles))

    # Findings.
    findings = []
    for row in rows:
        findings.extend(_row_findings(row, awake_set, spec_agents, trust, deny, controls))
    for cap in capabilities:
        cover = [r["line"] for r in rows if _covers(r, cap)]
        cap["registry_lines"] = cover
        if not cover:
            if cap["holder"] == MAIN_SESSION:
                detail = "the main session (%s) reaches %s through %s; no registry row names it for any of them" % (
                    ", ".join(cap["agents"]), cap["reaches"], cap["tool"])
            else:
                detail = "%s reaches %s through %s; no registry row names it for this agent" % (
                    cap["holder"], cap["reaches"], cap["tool"])
            findings.append(_finding("unregistered", cap["holder"], cap["tool"], cap["scope"], "", None, detail))
    for row in rows:
        row["reachable"] = any(_covers(row, c) for c in capabilities)

    order = {t: i for i, t in enumerate(TYPES)}
    findings.sort(key=lambda f: (0 if f["severity"] == "block" else 1, order[f["type"]], f["agent"], f["tool"],
                                 f["line"] or 0, f["rule"]))
    for n, f in enumerate(findings, 1):
        f["id"] = "SA-%02d" % n

    public_rows = [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]
    return {
        "version": 1,
        "month": month_of(today),
        "date": today.isoformat(),
        "week": week,
        "ref": getattr(reader, "ref", None),
        "analytics_vendor": vendor,
        "complete": not errors,
        "errors": errors,
        "notes": notes,
        "registry": {"path": REGISTRY_PATH, "rows": public_rows},
        "awake": awake,
        "main_session_roles": main_roles,
        "agents": agents_out,
        "capabilities": capabilities,
        "blocked": blocked,
        "platform": platform,
        "findings": findings,
        "counts": {"block": sum(1 for f in findings if f["severity"] == "block"),
                   "warn": sum(1 for f in findings if f["severity"] == "warn"),
                   "rows": len(rows), "capabilities": len(capabilities)},
    }


# ---------------------------------------------------------------- outputs

def _code(value):
    s = str(value if value is not None else "")
    return "`%s`" % s.replace("`", "'").replace("|", "/") if s else ""


def markdown(result):
    """The Markdown summary of a result (every value is an id, a key, a number or fixed text)."""
    c = result["counts"]
    lines = ["# Scope audit %s" % result["month"], ""]
    week = ("week %d after day0" % result["week"]) if isinstance(result.get("week"), int) else "week not known"
    lines.append("Run date %s, %s. Registry `%s`: %d rows. Awake agents: %d. Capabilities that reach outside "
                 "the repository: %d." % (result["date"], week, REGISTRY_PATH, c["rows"], len(result["awake"]),
                                          c["capabilities"]))
    lines.append("")
    lines.append("Result: %d block, %d warn." % (c["block"], c["warn"]))
    if not result["complete"]:
        lines.append("")
        lines.append("Incomplete: an input could not be read (errors below). Nothing is recorded for this month; "
                     "the next sweep runs the audit again.")
    lines += ["", "## Findings", ""]
    if result["findings"]:
        lines += ["| id | severity | type | agent | tool | scope | rule | registry line |",
                  "| --- | --- | --- | --- | --- | --- | --- | --- |"]
        for f in result["findings"]:
            lines.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
                f["id"], f["severity"], f["type"], _code(f["agent"]), _code(f["tool"]), _code(f["scope"]),
                f["rule"], f["line"] if f["line"] else ""))
        lines.append("")
        for f in result["findings"]:
            lines.append("- %s: %s." % (f["id"], f["detail"]))
    else:
        lines.append("None.")
    lines += ["", "## Capabilities that reach outside the repository", ""]
    if result["capabilities"]:
        lines += ["| holder | tool | reaches | scope | registry lines |", "| --- | --- | --- | --- | --- |"]
        for cap in result["capabilities"]:
            lines.append("| %s | %s | %s | %s | %s |" % (
                _code(cap["holder"]), _code(cap["tool"]), cap["reaches"], _code(cap["scope"]),
                ", ".join(str(n) for n in cap.get("registry_lines") or []) or "none"))
    else:
        lines.append("None.")
    if result["blocked"]:
        seen = sorted(set((b["tool"], b["by"]) for b in result["blocked"]))
        lines += ["", "Blocked for every session: %s." % ", ".join("%s (%s)" % (_code(t), by) for t, by in seen)]
    if result["main_session_roles"]:
        lines += ["", "The main session plays %s; a registry row for any of them covers its reach." % ", ".join(
            _code(r) for r in result["main_session_roles"])]
    for title, items in (("Errors", result["errors"]), ("Notes", result["notes"])):
        if items:
            lines += ["", "## %s" % title, ""] + ["- %s" % e for e in items]
    return "\n".join(lines) + "\n"


def ledger_reason(month, finding):
    """The reason cell of a scope-audit line (16.8): "<YYYY-MM> <type> <severity>: <agent> <tool>",
    then ": <rule>" when there is one and " (line N)" for a registry row."""
    s = "%s %s %s: %s %s" % (month, finding["type"], finding["severity"], finding["agent"], finding["tool"])
    if finding.get("rule"):
        s += ": " + finding["rule"]
    if finding.get("line"):
        s += " (line %d)" % finding["line"]
    return s


def clean_reason(month, counts):
    return "%s clean: 0 findings in %d registry rows and %d capabilities" % (
        month, counts.get("rows", 0), counts.get("capabilities", 0))


def ledger_rows(summary, run_time):
    """[(columns, unless)] for control/ledger/controls.md: one per finding, or one clean line.
    unless(row) is true for a line already written for the same month and reason."""
    month = summary["month"]
    reasons = [ledger_reason(month, f) for f in summary.get("findings") or []]
    if not reasons:
        reasons = [clean_reason(month, summary.get("counts") or {})]
    out = []
    for reason in reasons:
        out.append(([run_time, "", CONTROL, EVENT, "", reason],
                    (lambda text: (lambda r: r["event"] == EVENT and r["reason"] == text))(reason)))
    return out


def page_title(month):
    return "page: scope audit %s" % month


def page_body(summary, owner=None, run_url=""):
    """The page issue body for the block findings of a month's audit."""
    blocks = [f for f in summary.get("findings") or [] if f.get("severity") == "block"]
    warns = [f for f in summary.get("findings") or [] if f.get("severity") == "warn"]
    lines = []
    if owner and _LOGIN.match(owner):
        lines.append("@%s scope audit page." % owner)
    else:
        lines.append("Scope audit page. MKT_OWNER_LOGIN is not set, so nobody was mentioned.")
    lines.append("")
    week = summary.get("week")
    lines.append("The monthly scope audit of the tool access registry (`%s`) for %s%s, found %d block finding%s:"
                 % (REGISTRY_PATH, summary["month"], (", week %d after day0" % week) if isinstance(week, int) else "",
                    len(blocks), "" if len(blocks) == 1 else "s"))
    lines.append("")
    for f in blocks:
        lines.append("- %s %s%s: %s %s. %s." % (
            f["id"], _code(f["type"]), (" (%s)" % _code(f["rule"])) if f.get("rule") else "", _code(f["agent"]),
            _code(f["tool"]), f["detail"][:1].upper() + f["detail"][1:]))
    if warns:
        lines.append("")
        lines.append("Warnings: %d (in the run's step summary and in `control/ledger/controls.md`)." % len(warns))
    lines.append("")
    lines.append("What to do: granting or widening access is yours. Add or fix the registry row through "
                 "tracking_ops_specialist's memory pull request, or remove the capability by an owner pull "
                 "request (the agent file, `.claude/settings.json`, `DOER_SCRIPTS`). Each finding is a "
                 "`scope-audit` line in `control/ledger/controls.md` on control-state.")
    if run_url:
        lines.append("")
        lines.append("Sweep run: %s" % run_url)
    lines.append("Write the cause in a comment, then close this issue.")
    lines.append("")
    lines.append("<!-- scope-audit %s -->" % summary["month"])
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- CLI

def _reader(args):
    if args.ref:
        return GitReader(args.root, args.ref)
    return FsReader(args.root)


def _today(value):
    if value:
        d = ladder.parse_date(value)
        if d is None:
            raise AuditError("--date must be YYYY-MM-DD")
        return d
    return runclock.today()


def _write(path, text):
    d = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(d):
        os.makedirs(d)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="scope_audit.py", description="The monthly scope audit of the tool "
                                 "access registry.")
    sub = ap.add_subparsers(dest="cmd")
    for name in ("run", "due"):
        p = sub.add_parser(name)
        p.add_argument("--root", default=REPO_ROOT, help="the repository (default: this checkout)")
        p.add_argument("--ref", default=None, help="read the files at this git commit instead of the working tree")
        p.add_argument("--date", default=None, help="the run date, YYYY-MM-DD (default today in MKT_TZ)")
        if name == "run":
            p.add_argument("--trust", default=None, help="a copy of control/trust.yaml from control-state")
            p.add_argument("--json", default=None, help="write the result JSON here")
            p.add_argument("--md", default=None, help="write the Markdown summary here (default: stdout)")
            p.add_argument("--analytics-vendor", default=os.environ.get("ANALYTICS_VENDOR"),
                           help="posthog or cloudflare: the host scripts/analytics.sh reaches "
                                "(default: ANALYTICS_VENDOR; unset names both)")
        else:
            p.add_argument("--ledger", default=None, help="a copy of control/ledger/controls.md")
            p.add_argument("--force", action="store_true", help="due even before week 7 or after this month's audit")
    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help(sys.stderr)
        return 2
    try:
        today = _today(args.date)
        reader = _reader(args)
        if args.cmd == "due":
            ledger_text = None
            if args.ledger:
                with open(args.ledger, encoding="utf-8") as f:
                    ledger_text = f.read()
            g = due(reader.read(ENABLE_LIST_PATH), today, ledger_text, args.force)
            sys.stdout.write(json.dumps(g, indent=2) + "\n")
            return 0 if g["due"] else 1
        trust_text = None
        if args.trust:
            with open(args.trust, encoding="utf-8") as f:
                trust_text = f.read()
        g = gate(reader.read(ENABLE_LIST_PATH), today, True)
        result = audit(reader, trust_text, today, g["week"], args.analytics_vendor)
    except (AuditError, OSError, runclock.ZoneError) as e:
        sys.stderr.write("scope_audit.py: error: %s\n" % e)
        return 2
    md = markdown(result)
    if args.json:
        _write(args.json, json.dumps(result, indent=2) + "\n")
    if args.md:
        _write(args.md, md)
    else:
        sys.stdout.write(md)
    for e in result["errors"]:
        sys.stderr.write("scope_audit.py: warning: %s\n" % e)
    return 1 if (result["counts"]["block"] or not result["complete"]) else 0


if __name__ == "__main__":
    sys.exit(main())
