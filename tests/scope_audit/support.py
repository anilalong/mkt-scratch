"""Helpers for the scope audit tests: a repository tree built from this template's own files
(design, settings, hooks, bash policy, session scripts) with chosen agents awake, a registry
table, enable-list and trust texts."""

import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if os.path.join(ROOT, "scripts") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "scripts"))

from lib import miniyaml  # noqa: E402
from tests.repo_state import agent_rel, seed_enable_list  # noqa: E402

FOUNDATION = ("cmo", "chief_of_staff", "head_pmm", "positioning_messaging_specialist", "customer_research_specialist",
              "head_analytics", "tracking_ops_specialist", "claims_fact_checker", "compliance_policy_reviewer",
              "measurement_integrity_auditor", "budget_controller", "agent_evaluator")
SESSION_SCRIPTS = ("analytics.sh", "card.sh", "day0.sh", "fetch_control_memory.sh", "fetch_untrusted.sh", "lock.sh",
                   "open_pr.sh", "read_snapshot.sh", "route.sh", "wake.sh")
# The files the audit reads, copied from this repository.
# The local session scripts run .py files, and those import scripts/lib modules; the audit reads
# them too (scope_audit.script_code), and fetch_untrusted.py for its secret-host guard
# (scope_audit.fetch_guarded).
CODE = ("scripts/card.py", "scripts/day0.py", "scripts/route.py", "scripts/wake.py", "scripts/lib/cards.py",
        "scripts/lib/intake.py", "scripts/lib/miniyaml.py", "scripts/lib/pii.py", "scripts/lib/runclock.py",
        "scripts/lib/spec.py", "scripts/lib/repo.py", "scripts/fetch_untrusted.py")
COPIED = ("design/spec.json", ".claude/settings.json", ".claude/hooks/hooks.py", "scripts/lib/bash_policy.py",
          "scripts/lib/killswitch.py", "memory/17-tracking-plan-registry.md", "memory/enable-list.yaml") + tuple(
    "scripts/" + s for s in SESSION_SCRIPTS) + CODE

HEADER = ("| agent | tool | scope | secret store | granted by PR | date |\n"
          "| --- | --- | --- | --- | --- | --- |\n")
FETCH_ROW = ("| chief_of_staff | `scripts/fetch_untrusted.sh` (third-party pages, read) | R | none | #3 | "
             "2026-09-01 |\n")
ANALYTICS_ROW = ("| head_analytics | `scripts/analytics.sh` (product analytics read API) | R | "
                 "doer environment network secret | #3 | 2026-09-01 |\n")
# The two analytics rows the template shipped before the fetch_untrusted.sh row was added: the
# main session's third-party fetch has no row, which is an unregistered block.
NO_FETCH_ROWS = [
    "| head_analytics | `scripts/analytics.sh` (product analytics read API) | R | doer environment network secret | "
    "pending Day 0 | pending Day 0 |\n",
    "| tracking_ops_specialist | `scripts/analytics.sh` (product analytics read API) | R | "
    "doer environment network secret | pending Day 0 | pending Day 0 |\n",
]


def read(rel, root=ROOT):
    with open(os.path.join(root, *rel.split("/")), encoding="utf-8") as f:
        return f.read()


# The three grants the template ships in memory/17-tracking-plan-registry.md, "pending Day 0" until a
# product's Day 0 registry PR (runbooks/day0.md step 4 action 7). A product adds rows below them later
# (search-console.md step 8, phase4.md lanes) and may re-date a row (secret-rotation.md step 5).
SHIPPED_GRANTS = [("head_analytics", "scripts/analytics.sh"), ("tracking_ops_specialist", "scripts/analytics.sh"),
                  ("chief_of_staff", "scripts/fetch_untrusted.sh")]


def shipped_registry_rows(parse):
    """The repository registry's rows for the three shipped grants, as (parsed rows, markdown lines),
    in table order. parse: scope_audit.parse_registry."""
    text = read("memory/17-tracking-plan-registry.md")
    rows, _errors = parse(text)
    lines = text.split("\n")
    keep = [r for r in rows if (r["agent"], r["tool"]) in SHIPPED_GRANTS]
    return keep, [lines[r["line"] - 1] + "\n" for r in keep]


def registry(rows, intro="# 17 Tracking plan and tool access registry\n\n## Tracking plan\n\nNone yet.\n\n"):
    """A section 17 file whose registry table holds rows (markdown lines)."""
    return intro + "## Tool access registry\n\nEvery grant carries a scope.\n\n" + HEADER + "".join(rows)


def enable_list(day0=""):
    text = seed_enable_list(read("memory/enable-list.yaml"))   # the seed, also in a product past Day 0
    return text.replace('day0: ""', 'day0: "%s"' % day0, 1) if day0 else text


def trust(levels=None, lanes=None):
    """The control-state seed trust.yaml with some levels and lanes changed (lanes: {agent: text})."""
    text = read("control-state-layout/control/trust.yaml")
    header = "\n".join(l for l in text.split("\n") if l.startswith("#")) + "\n"
    data = miniyaml.loads(text)
    for row in data["agents"]:
        if levels and row["id"] in levels:
            row["level"] = levels[row["id"]]
        if lanes and row["id"] in lanes:
            row["lanes"] = lanes[row["id"]]
    return header + miniyaml.dumps(data)


def agent_file(agent, tools="Read, Grep, Glob, Write, Edit"):
    """The dormant agent file with its tools line replaced (tools None drops the line)."""
    text = read(agent_rel(agent))
    lines = text.split("\n")
    out = []
    for i, line in enumerate(lines):
        if line.startswith("tools:") and i < 12:
            if tools is None:
                continue
            line = "tools: " + tools
        out.append(line)
    return "\n".join(out)


def tree_files(awake=FOUNDATION, rows=None, day0="2026-09-07", tools=None, extra=None):
    """{relative path: text} of a repository tree for the audit."""
    files = {rel: read(rel) for rel in COPIED}
    if rows is not None:
        files["memory/17-tracking-plan-registry.md"] = registry(rows)
    files["memory/enable-list.yaml"] = enable_list(day0)
    for a in awake:
        files[".claude/agents/%s.md" % a] = agent_file(a, (tools or {}).get(a, read_tools(a)))
    files[".claude/agents/.gitkeep"] = ""
    files.update(extra or {})
    return files


def read_tools(agent):
    for line in read(agent_rel(agent)).split("\n")[:12]:
        if line.startswith("tools:"):
            return line[len("tools:"):].strip()
    return None


def write_tree(root, files):
    for rel, text in files.items():
        path = os.path.join(root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)


class Tree(object):
    """A temporary directory holding tree_files(...)."""

    def __init__(self, **kw):
        self.root = tempfile.mkdtemp(prefix="mkt-scope-")
        write_tree(self.root, tree_files(**kw))

    def cleanup(self):
        shutil.rmtree(self.root, ignore_errors=True)
