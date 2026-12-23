"""Read-only access to design/spec.json, the department design.

The spec sits under the pack's root (lib.pack): design/spec.json for marketing, eng/design/spec.json
for eng. Every function takes an optional pack and uses the active pack without one.
"""

import json
import os

from . import pack as _pack

__all__ = [
    "repo_root", "load_spec", "agents", "agent", "agent_ids", "control_ids",
    "pod_of", "manager_of", "product_types", "rollout", "foundation_agents",
    "departments", "department_of", "department_rollout",
    "MEMORY_SECTIONS", "memory_section_for_owner", "memory_sections_for_owner", "LEVEL_MAX_TURNS",
    "LEVEL_TARGET_MODEL", "TARGET_MODEL_OVERRIDES",
    "AGENT_FILE_FORMAT_KEY", "AGENT_FILE_FORMATS", "FormatError", "agent_file_format", "agent_file_sections",
]

_HERE = os.path.dirname(os.path.abspath(__file__))


def repo_root():
    """The repository root: $CLAUDE_PROJECT_DIR when it holds the spec, else the root of this core
    (two levels above this file for marketing)."""
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    if env and os.path.isfile(_pack.active().local(env, "design/spec.json")):
        return env
    return _pack.repo_root()


_CACHE = {}


def load_spec(root=None, pack=None):
    root = root or repo_root()
    path = (pack or _pack.active()).local(root, "design/spec.json")
    if path not in _CACHE:
        with open(path, encoding="utf-8") as f:
            _CACHE[path] = json.load(f)
    return _CACHE[path]


def agents(root=None, pack=None):
    return load_spec(root, pack)["agents"]


def agent(agent_id, root=None, pack=None):
    for a in agents(root, pack):
        if a["id"] == agent_id:
            return a
    return None


def agent_ids(root=None, pack=None):
    return [a["id"] for a in agents(root, pack)]


def control_ids(root=None, pack=None):
    return [a["id"] for a in agents(root, pack) if a["level"] == "Control"]


def pod_of(agent_id, root=None, pack=None):
    a = agent(agent_id, root, pack)
    return a["pod"] if a else None


def manager_of(agent_id, root=None, pack=None):
    a = agent(agent_id, root, pack)
    return a["reportsTo"] if a else None


def product_types(root=None):
    return [r["productType"] for r in load_spec(root)["rollout"]]


def rollout(product_type, root=None):
    for r in load_spec(root)["rollout"]:
        if r["productType"].lower() == product_type.strip().lower():
            return r
    return None


def foundation_agents(product_type, root=None):
    r = rollout(product_type, root)
    return list(r["phases"][0]["agents"]) if r else []


def departments(root=None, pack=None):
    """The departments of the spec, each {id, name, head, pods}; [] for a spec that names none.
    The control pod belongs to no department."""
    found = load_spec(root, pack).get("departments", [])
    return [d for d in found if isinstance(d, dict)] if isinstance(found, list) else []


def department_of(agent_id, root=None, pack=None):
    """The id of the department whose pods hold the agent, or None (a control agent, an unknown
    id, a spec that names no departments)."""
    pod = pod_of(agent_id, root, pack)
    if pod is None:
        return None
    for d in departments(root, pack):
        if pod in (d.get("pods") or []):
            return d.get("id")
    return None


def department_rollout(product_type, root=None):
    """The departments that have their own cap and phases in the rollout of a product type
    (docs/CONTRACTS.md section 27.1): [{department, cap, phases: [{name, from, agents}]}]. Every
    agent outside these departments counts toward the phase cap of the rollout itself."""
    r = rollout(product_type, root)
    found = r.get("departments", []) if r else []
    return [d for d in found if isinstance(d, dict)] if isinstance(found, list) else []


# (number, section name, owner, path, branch). The order and owners follow
# design/spec.json orchestration.sharedMemory; the five control-owned sections
# live on the control-state branch.
MEMORY_SECTIONS = [
    (0, "Day 0 intake", "human", "memory/00-intake.md", "main"),
    (1, "Product facts", "head_pmm", "memory/01-product-facts.md", "main"),
    (2, "Positioning Canvas and message hierarchy", "positioning_messaging_specialist", "memory/02-positioning-canvas.md", "main"),
    (3, "Voice Library and ICP", "customer_research_specialist", "memory/03-voice-library-icp.md", "main"),
    (4, "Competitor file", "competitive_intel_junior", "memory/04-competitor-file.md", "main"),
    (5, "Approved Claims Sheet", "claims_fact_checker", "control/memory/05-approved-claims.md", "control-state"),
    (6, "Brand voice, kit, asset library", "brand_voice_specialist", "memory/06-brand-voice-kit.md", "main"),
    (7, "Metrics dictionary and dashboard", "head_analytics", "memory/07-metrics-dictionary.md", "main"),
    (8, "Channel ledger", "attribution_specialist", "memory/08-channel-ledger.md", "main"),
    (9, "Experiment log", "experimentation_specialist", "memory/09-experiment-log.md", "main"),
    (10, "Channel playbooks and launch calendar", "head_organic", "memory/10-channel-playbooks.md", "main"),
    (11, "Compliance rules", "compliance_policy_reviewer", "control/memory/11-compliance-rules.md", "control-state"),
    (12, "Budget caps and guardrail state", "budget_controller", "control/memory/12-budget-guardrail-state.md", "control-state"),
    (13, "Integrity status", "measurement_integrity_auditor", "control/memory/13-integrity-status.md", "control-state"),
    (14, "Scorecards, trust levels, golden examples", "agent_evaluator", "control/memory/14-scorecards-trust-golden.md", "control-state"),
    (15, "Decision log and enable list", "cmo", "memory/15-decision-log.md", "main"),
    (16, "Calendar and availability", "chief_of_staff", "memory/16-calendar-availability.md", "main"),
    (17, "Tracking plan and tool access registry", "tracking_ops_specialist", "memory/17-tracking-plan-registry.md", "main"),
    # Release R2 (docs/CONTRACTS.md section 8): the first sections outside marketing. An agent may
    # own more than one section: chief_of_staff owns 16 and 19.
    (18, "Revenue ledger and company P&L", "finance_lead", "memory/18-revenue-ledger.md", "main"),
    (19, "Company plan and request log", "chief_of_staff", "memory/19-company-plan.md", "main"),
]


def memory_sections_for_owner(agent_id):
    """Every section the agent owns, in the order of the table."""
    return [row for row in MEMORY_SECTIONS if row[2] == agent_id]


# The format of the generated agent files (docs/CONTRACTS.md section 19, "A change to the rendering").
# The required check agents-drift renders the agent files with the generator of the base commit, and
# the tests render them with the generator of the pull request. Both must give the committed files, so
# new wording cannot land together with the files it changes. It lands in two pull requests: the first
# adds the wording to the generator for the next format number and changes no file; the second raises
# `agentFileFormat` in design/spec.json by one and regenerates. A design without the key is format 1.
#
#   1  the files of release 1: the 18 memory sections 0 to 17
#   2  release R2: the memory sections 18 and 19 (the count, and the lines of their owners); the
#      Review routine in the file of chief_of_staff (export_agents.MAIN_SESSION_ROLES_FORMAT_2); the
#      report check in the file of measurement_integrity_auditor (CONTROL_WORKFLOWS_FORMAT_2)
AGENT_FILE_FORMAT_KEY = "agentFileFormat"
AGENT_FILE_FORMATS = (1, 2)
# The highest memory section number an agent file of each format names.
_FORMAT_LAST_SECTION = {1: 17}


class FormatError(ValueError):
    """design/spec.json names an agent file format this generator does not know."""


def agent_file_format(sp):
    """The agent file format a design asks for: its `agentFileFormat`, or 1 without the key. A value this
    code does not know is an error, never a guess: a design that is ahead of the generator must not
    be rendered in an older format."""
    value = sp.get(AGENT_FILE_FORMAT_KEY, 1) if isinstance(sp, dict) else 1
    if isinstance(value, bool) or not isinstance(value, int) or value not in AGENT_FILE_FORMATS:
        raise FormatError("design/spec.json: %s must be one of %s"
                          % (AGENT_FILE_FORMAT_KEY, ", ".join(str(n) for n in AGENT_FILE_FORMATS)))
    return value


def agent_file_sections(fmt):
    """The memory sections an agent file of that format names. The rules on who may write a section
    never read this: they use MEMORY_SECTIONS whatever the format."""
    last = _FORMAT_LAST_SECTION.get(fmt)
    return [row for row in MEMORY_SECTIONS if last is None or row[0] <= last]


def memory_section_for_owner(agent_id):
    """The first section the agent owns, or None. Use memory_sections_for_owner for all of them."""
    rows = memory_sections_for_owner(agent_id)
    return rows[0] if rows else None


LEVEL_MAX_TURNS = {"CMO": 40, "Head": 30, "Specialist": 25, "Junior": 15, "Control": 30}
LEVEL_TARGET_MODEL = {"CMO": "opus", "Head": "sonnet", "Specialist": "sonnet", "Junior": "haiku", "Control": "sonnet"}
TARGET_MODEL_OVERRIDES = {"agent_evaluator": "opus"}
