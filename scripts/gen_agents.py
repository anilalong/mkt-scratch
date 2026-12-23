#!/usr/bin/env python3
"""Generate every agent file and policy/scopes.yaml (roadmap Phase 3, weeks 10 and 11).

Inputs:

- design/spec.json: the agents, their system prompt text and their tools field;
- design/agent-models.json: the model: line of each agent file;
- memory/enable-list.yaml: an agent listed in awake lives in .claude/agents/<id>.md, every
  other agent in agents-dormant/<id>.md;
- control/trust.yaml on control-state: each agent's level and lanes, for the at_level and
  effective columns of policy/scopes.yaml.

Outputs:

- the agent files, byte for byte what scripts/export_agents.py renders (this script calls
  its render functions), each in the folder the enable list names. A wake or a pause moves a
  file with git mv (scripts/wake.sh); the content never depends on the folder.
- policy/scopes.yaml: one entry per agent (level and lanes from control/trust.yaml, the design's
  tools field, the lanes it holds now) and one entry per grant parsed from the tools field:
  tool, scope (R, WD, WL internal, WL, spend), condition (L2, lower-only, freeze-only,
  stop-all-only), lane (<tool slug>:<scope slug>), at_level (what the autonomy ladder allows
  at the agent's level) and effective (what release 1 allows: R or WD; no agent holds WL or
  spend in release 1). A tools item in a format this script does not know stops it (exit 2).

Usage:

  scripts/gen_agents.py                  write every file that differs (owner-local only)
  scripts/gen_agents.py --check          write nothing; exit 1 and list every drifted file
  scripts/gen_agents.py --trust FILE     read levels and lanes from this copy of control/trust.yaml
  scripts/gen_agents.py --trust-ref REF  read control/trust.yaml at a git ref (origin/control-state)

Without --trust or --trust-ref the levels come from .mkt/control-memory/trust.yaml when that
file exists, else from the levels policy/scopes.yaml already records, else from the seed of
docs/CONTRACTS.md section 7 (doers L0; controls L3 with lanes block, pause, freeze, lower and
demote; chief_of_staff L0 with stop_all=L3). The first line of output names the source.

Writes need the owner-local role: they refuse when ROLE, CLAUDE_CODE_REMOTE or GITHUB_ACTIONS
is set. --check writes nothing and runs anywhere. The required check agents-drift
(scripts/checks/agents-drift.py) runs the same check on a pull request.

Exit codes: 0 written or no drift, 1 drift (--check) or a layout problem, 2 usage or input error.
"""

import argparse
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import export_agents as ex  # noqa: E402
from control import ladder  # noqa: E402
from lib import miniyaml  # noqa: E402
from lib import pack as _pack  # noqa: E402

# The pack's folders (docs/CONTRACTS.md section 26): the spec, the model map, the enable list, the
# scopes file and agents-dormant/ sit under its root (eng/ in the eng pack); .claude/agents/ does not.
_PACK = _pack.active()
ROOT = _pack.repo_root()

__all__ = [
    "GenError", "SCOPES", "CONDITIONS", "LANE_CONDITIONS", "NOT_GRANTED", "SCOPES_PATH",
    "parse_tools_item", "agent_grants", "all_grants", "slug", "lane_name",
    "seed_trust", "trust_from_text", "snapshot", "at_level", "effective_scope",
    "render_scopes", "read_awake", "load_inputs", "agent_findings", "scopes_findings",
    "check_tree", "resolve_trust", "main",
]

SCOPES_PATH = _PACK.path("policy/scopes.yaml")
ENABLE_LIST = _PACK.path("memory/enable-list.yaml")
MODELS_FILE = _PACK.path("design/agent-models.json")
SPEC_FILE = _PACK.spec_path
DORMANT_DIR = _PACK.dormant_dir
AWAKE_DIR = _PACK.awake_dir
LOCAL_TRUST = ".mkt/control-memory/trust.yaml"
TRUST_PATH = "control/trust.yaml"
RELEASE = "1"

LEVELS = ladder.LEVELS
SCOPES = ("R", "WD", "WL internal", "WL", "spend")
SCOPE_SLUGS = {"R": "r", "WD": "wd", "WL internal": "wl-internal", "WL": "wl", "spend": "spend"}
RELEASE_SCOPES = ("R", "WD")
NOT_GRANTED = "not granted (release 1)"

# A lane condition names the lane in control/trust.yaml that must be at L3.
LANE_CONDITIONS = {"lower-only": "lower", "freeze-only": "freeze", "stop-all-only": "stop_all"}
CONDITIONS = ("", "L1", "L2", "L3") + tuple(sorted(LANE_CONDITIONS))

# docs/CONTRACTS.md section 7: the seed of control/trust.yaml.
CONTROL_LANES = ("block", "pause", "freeze", "lower", "demote")
STOP_ALL_AGENT = "chief_of_staff"
STOP_ALL_LANE = "stop_all"

# Tools field syntax (design/spec.json agents[].tools): "<names> (<clause>; <clause>...)".
_ITEM = re.compile(r"^(?P<names>[^()]+?) \((?P<clauses>[^()]+)\)\Z")
# A names part may start with a label that is not a tool.
LABEL_PREFIXES = ("Publishing tools: ", "Automation switches in ")
# "Meta, Google, Apple, TikTok Ads APIs": the last item's suffix belongs to every item.
SHARED_SUFFIXES = ((" Ads APIs", " Ads API"),)
_TOOL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 .&'+/-]*\Z")

# Scope clauses. Anything else must be a note (it names the human or "inside tool").
_R = re.compile(r"^R(?:, (?P<detail>[a-z][a-z ]*))?\Z")
_WD = re.compile(r"^WD\Z")
_BARE = re.compile(r"^(?P<scope>WL|spend)\Z")
_WL_INTERNAL = re.compile(r"^WL internal(?::?\s+(?P<detail>\S.*))?\Z")
_WL_ONLY = re.compile(r"^WL: (?P<detail>.+ only)\Z")
_SPEND = re.compile(r"^spend: (?P<detail>.+ only)\Z")
_WL_AT = re.compile(r"^WL at (?P<level>L[0-3])(?::?\s+(?P<detail>\S.*))?\Z")
_STOP_ALL = re.compile(r"^STOP ALL cancel lane\Z")
_SCOPE_WORD = re.compile(r"^(R|WD|WL|spend|STOP ALL)\b")
_NOTE = re.compile(r"\bhuman\b|\binside tool\b")
HALT_VERBS = ("pause", "freeze", "halt", "unpublish")


class GenError(Exception):
    """An input cannot be read or breaks a rule. Exit 2."""


# ---------------------------------------------------------------------------
# Parsing the tools field.


def slug(name):
    """'Customer.io' -> 'customer-io'."""
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not s:
        raise GenError("tool name %r has no letters or digits" % name)
    return s


def lane_name(tool, scope):
    return "%s:%s" % (slug(tool), SCOPE_SLUGS[scope])


def _tool_names(names, where):
    """[(tool, one_of)] from the part before the parenthesis."""
    text = names.strip()
    for prefix in LABEL_PREFIXES:
        if text.startswith(prefix):
            text = text[len(prefix):]
            break
    items = [x.strip() for x in text.split(",")]
    if any(not x for x in items):
        raise GenError("%s: an empty tool name" % where)
    for plural, singular in SHARED_SUFFIXES:
        if len(items) > 1 and items[-1].endswith(plural):
            items[-1] = items[-1][: -len(plural)]
            items = [x + singular for x in items]
    out = []
    for item in items:
        alternatives = [x.strip() for x in item.split(" or ")]
        one_of = item if len(alternatives) > 1 else ""
        for name in alternatives:
            if not _TOOL_NAME.match(name):
                raise GenError("%s: %r is not a tool name this generator knows how to read" % (where, name))
            out.append((name, one_of))
    return out


def _restriction(detail, where):
    """'lower caps and pause only' -> 'lower-only'; 'unpublish and freeze only' -> 'freeze-only'."""
    words = detail[: -len(" only")]
    verbs = [v.strip() for v in re.split(r",| and ", words) if v.strip()]
    if not verbs:
        raise GenError("%s: empty restriction %r" % (where, detail))
    lower = [v for v in verbs if v.startswith("lower")]
    other = [v for v in verbs if not v.startswith("lower")]
    unknown = [v for v in other if v not in HALT_VERBS]
    if unknown:
        raise GenError("%s: unknown restriction %r (known: lower..., %s)" % (where, detail, ", ".join(HALT_VERBS)))
    return "lower-only" if lower else "freeze-only"


def _clause(text, where):
    """('scope', (scope, condition, detail)) or ('note', text). Raises GenError."""
    if not text:
        raise GenError("%s: an empty clause" % where)
    m = _R.match(text)
    if m:
        return "scope", ("R", "", m.group("detail") or "")
    if _WD.match(text):
        return "scope", ("WD", "", "")
    m = _BARE.match(text)
    if m:
        # Recognised, then refused by the least-scope rule in parse_tools_item.
        return "scope", (m.group("scope"), "", "")
    m = _WL_INTERNAL.match(text)
    if m:
        return "scope", ("WL internal", "", m.group("detail") or "")
    m = _WL_AT.match(text)
    if m:
        return "scope", ("WL", m.group("level"), m.group("detail") or "")
    m = _WL_ONLY.match(text)
    if m:
        return "scope", ("WL", _restriction(m.group("detail"), where), m.group("detail"))
    m = _SPEND.match(text)
    if m:
        return "scope", ("spend", _restriction(m.group("detail"), where), m.group("detail"))
    if _STOP_ALL.match(text):
        return "scope", ("WL", "stop-all-only", text)
    if _SCOPE_WORD.match(text):
        raise GenError("%s: unknown scope clause %r (known: R, R, <qualifier>, WD, WL internal, "
                       "WL at L<n>, WL: <verbs> only, spend: <verbs> only, STOP ALL cancel lane)" % (where, text))
    if _NOTE.search(text):
        return "note", text
    raise GenError("%s: unknown clause %r: neither a scope nor a note that names the human or "
                   "'inside tool'" % (where, text))


def parse_tools_item(text, agent_id="?", control=False):
    """Grants from one tools item, e.g. 'Reddit (R; WL at L2 from a disclosed brand account)'.

    Returns a list of dicts with the keys tool, one_of, scope, condition, detail, notes, lane,
    source, in tool order, then clause order. Raises GenError on any format it does not know.
    """
    where = "%s: tools item %r" % (agent_id, text)
    if not isinstance(text, str):
        raise GenError("%s: a tools item must be a string" % agent_id)
    m = _ITEM.match(text.strip())
    if not m or text != text.strip():
        raise GenError("%s: expected '<tools> (<scope>; <clause>...)'" % where)
    tools = _tool_names(m.group("names"), where)
    scopes, notes = [], []
    for raw in m.group("clauses").split(";"):
        kind, value = _clause(raw.strip(), where)
        (scopes if kind == "scope" else notes).append(value)
    if not scopes:
        raise GenError("%s: no scope clause (R, WD, WL or spend)" % where)
    grants = []
    for tool, one_of in tools:
        for scope, condition, detail in scopes:
            if scope == "spend" and condition != "lower-only":
                raise GenError("%s: spend exists only for lower-only actions" % where)
            if scope == "WL" and not condition:
                raise GenError("%s: WL exists only for a named L2 lane or a control lane" % where)
            if condition in ("lower-only", "freeze-only") and not control:
                raise GenError("%s: %s is a control lane; %s is not a control agent" % (where, condition, agent_id))
            if condition == "stop-all-only" and agent_id != STOP_ALL_AGENT:
                raise GenError("%s: the STOP ALL lane belongs to %s only" % (where, STOP_ALL_AGENT))
            grants.append({
                "tool": tool, "one_of": one_of, "scope": scope, "condition": condition, "detail": detail,
                "notes": "; ".join(notes), "lane": lane_name(tool, scope), "source": text,
            })
    return grants


def agent_grants(a):
    """Every grant of one spec agent, in the order of its tools field."""
    aid = a.get("id", "?")
    tools = a.get("tools")
    if not isinstance(tools, list) or not tools:
        raise GenError("%s: tools must be a non-empty list" % aid)
    out = []
    seen = set()
    for item in tools:
        for g in parse_tools_item(item, aid, control=a.get("level") == "Control"):
            if g["lane"] in seen:
                raise GenError("%s: lane %s comes from two tools items" % (aid, g["lane"]))
            seen.add(g["lane"])
            out.append(g)
    return out


def all_grants(sp):
    """{agent id: [grant]} for every agent of the spec, in spec order."""
    return dict((a["id"], agent_grants(a)) for a in sp["agents"])


# ---------------------------------------------------------------------------
# Trust levels.


def seed_trust(sp):
    """docs/CONTRACTS.md section 7: doers L0; controls L3 in their five lanes; chief_of_staff stop_all=L3.
    A pack's spec may name fewer control lanes in controlLanes (eng: block only)."""
    lanes = sp.get("controlLanes", CONTROL_LANES)
    if not isinstance(lanes, (list, tuple)) or not lanes or not all(x in CONTROL_LANES for x in lanes):
        raise GenError("%s: controlLanes must name lanes from %s" % (SPEC_FILE, ", ".join(CONTROL_LANES)))
    out = {}
    for a in sp["agents"]:
        if a["level"] == "Control":
            out[a["id"]] = {"level": "L3", "lanes": dict((x, "L3") for x in lanes)}
        elif a["id"] == STOP_ALL_AGENT:
            out[a["id"]] = {"level": "L0", "lanes": {STOP_ALL_LANE: "L3"}}
        else:
            out[a["id"]] = {"level": "L0", "lanes": {}}
    return out


def trust_from_text(text, sp):
    """(trust, notes) from control/trust.yaml text. An agent without a row gets its seed level;
    a row without a valid level counts as L0 (the lowest, fail closed). Raises GenError."""
    try:
        parsed = ladder.parse_trust(text)
    except ladder.TrustError as e:
        raise GenError(str(e))
    seed = seed_trust(sp)
    out, notes = {}, []
    for a in sp["agents"]:
        aid = a["id"]
        row = parsed.get(aid)
        if row is None:
            out[aid] = seed[aid]
            notes.append("%s has no row in control/trust.yaml; the seed level %s is used" % (aid, seed[aid]["level"]))
            continue
        level = row["level"]
        if level not in LEVELS:
            notes.append("%s has no valid level in control/trust.yaml; L0 is used" % aid)
            level = "L0"
        out[aid] = {"level": level, "lanes": dict(row["lanes"])}
    extra = sorted(set(parsed) - set(out))
    if extra:
        notes.append("control/trust.yaml lists ids that are not agents in design/spec.json: " + ", ".join(extra))
    return out, notes


def _lanes_text(lanes):
    return ", ".join("%s=%s" % (k, lanes[k]) for k in sorted(lanes))


def snapshot(text):
    """{agent id: {"level", "lanes"}} that policy/scopes.yaml text records, or None."""
    if text is None:
        return None
    try:
        data = miniyaml.loads(text)
    except miniyaml.MiniYamlError:
        return None
    rows = data.get("agents")
    if not isinstance(rows, list):
        return None
    out = {}
    for row in rows:
        if not isinstance(row, dict):
            return None
        aid = row.get("id", "")
        level = row.get("level", "")
        if not aid or aid in out or level not in LEVELS:
            return None
        out[aid] = {"level": level, "lanes": ladder.parse_lanes(row.get("trust_lanes", ""))}
    return out


def _trust_changes(old, new, limit=6):
    """'content_writer L0 -> L1, ...' for the agents whose level or lanes differ."""
    items = []
    for aid in sorted(set(old) | set(new)):
        a, b = old.get(aid), new.get(aid)
        if a == b:
            continue
        if a is None or b is None:
            items.append("%s %s" % (aid, "added" if a is None else "removed"))
        elif a["level"] != b["level"]:
            items.append("%s %s -> %s" % (aid, a["level"], b["level"]))
        else:
            items.append("%s lanes '%s' -> '%s'" % (aid, _lanes_text(a["lanes"]), _lanes_text(b["lanes"])))
    if len(items) > limit:
        items = items[:limit] + ["and %d more" % (len(items) - limit)]
    return ", ".join(items)


# ---------------------------------------------------------------------------
# Effective scopes.


def at_level(grant, level, lanes):
    """What the autonomy ladder allows for this grant at this level.

    R and WD: always. A lane condition: the scope when control/trust.yaml holds that lane at L3.
    A level condition (L2): the scope from that level up. An unconditional WL internal grant:
    the scope from L2 up; L0 and L1 hold R or WD, so WD below L2.
    """
    scope, cond = grant["scope"], grant["condition"]
    if level not in LEVELS:
        level = "L0"
    if scope in RELEASE_SCOPES:
        return scope
    if cond in LANE_CONDITIONS:
        lane = LANE_CONDITIONS[cond]
        if lanes.get(lane) == "L3":
            return scope
        return "not held (needs lane %s=L3)" % lane
    if cond:
        if LEVELS.index(level) >= LEVELS.index(cond):
            return scope
        return "not held at %s (needs %s)" % (level, cond)
    return scope if LEVELS.index(level) >= 2 else "WD"


def effective_scope(grant, held):
    """What release 1 allows: R or WD. An unconditional grant above WD keeps WD; a conditional
    grant (a level or lane condition) is not granted, because release 1 has no WL or spend tool."""
    if held in RELEASE_SCOPES:
        return held
    if not grant["condition"] and grant["scope"] == "WL internal":
        return "WD"
    return NOT_GRANTED


HEADER = """\
# policy/scopes.yaml: the tools and scopes of every agent (docs/CONTRACTS.md, the section
# "Agent generator and tool scopes").
# Generated by scripts/gen_agents.py from design/spec.json (each agent's tools field) and
# control/trust.yaml on control-state (level and lanes). Do not edit it by hand: the
# agents-drift check fails any difference. Regenerate after a design change or a level
# change: scripts/gen_agents.sh --trust-ref origin/control-state
#
# agents: one entry per agent, in design order.
#   level, trust_lanes  from control/trust.yaml (seed levels while it is missing)
#   tools               the design's tools field, items joined with " | "
#   allowed             lane=scope for each grant release 1 allows at that level
# grants: one entry per agent, tool and scope.
#   lane       <tool slug>:<scope slug>, the name kill rows (scope lane) and the P4 jobs use
#   one_of     the design names alternatives; the product uses one of them
#   scope      R read, WD write draft, WL internal, WL write live, spend
#   condition  empty; L2: from level L2; lower-only, freeze-only: a control lane (lower or
#              freeze) at L3; stop-all-only: chief_of_staff's lane stop_all at L3
#   detail     the design's words for the condition or the qualifier
#   notes      the design's limits on the tool (human steps, data that stays in the tool)
#   at_level   what the autonomy ladder allows at the agent's level (L0 and L1: R or WD)
#   effective  what release 1 allows: R or WD. No agent holds WL or spend in release 1.
"""


def render_scopes(sp, trust):
    """policy/scopes.yaml text for the spec and the trust levels {id: {"level", "lanes"}}."""
    grants = all_grants(sp)
    agents_out, grants_out = [], []
    for a in sp["agents"]:
        aid = a["id"]
        t = trust.get(aid) or {"level": "L0", "lanes": {}}
        level = t["level"] if t["level"] in LEVELS else "L0"
        granted = []
        for g in grants[aid]:
            held = at_level(g, level, t["lanes"])
            eff = effective_scope(g, held)
            if eff in RELEASE_SCOPES:
                granted.append("%s=%s" % (g["lane"], eff))
            grants_out.append({
                "agent": aid, "lane": g["lane"], "tool": g["tool"], "one_of": g["one_of"],
                "scope": g["scope"], "condition": g["condition"], "detail": g["detail"],
                "notes": g["notes"], "at_level": held, "effective": eff,
            })
        agents_out.append({
            "id": aid, "level": level, "trust_lanes": _lanes_text(t["lanes"]),
            "tools": " | ".join(a["tools"]), "allowed": ", ".join(granted),
        })
    body = miniyaml.dumps({"release": RELEASE, "agents": agents_out, "grants": grants_out})
    text = HEADER + body
    try:
        back = miniyaml.loads(text)
    except miniyaml.MiniYamlError as e:
        raise GenError("%s would not parse back (%s)" % (SCOPES_PATH, e))
    if back.get("agents") != agents_out or back.get("grants") != grants_out:
        raise GenError("%s would not read back as written" % SCOPES_PATH)
    return text


# ---------------------------------------------------------------------------
# Inputs, agent files and the check.


def _path(root, rel):
    return os.path.join(root, *rel.split("/"))


def _read_bytes(root, rel):
    try:
        with open(_path(root, rel), "rb") as f:
            return f.read()
    except (IOError, OSError):
        return None


def _read_text(root, rel):
    data = _read_bytes(root, rel)
    if data is None:
        return None
    return data.decode("utf-8", "replace")


def read_awake(root, known):
    """The ids in awake of memory/enable-list.yaml (none when the file is missing). Raises GenError."""
    text = _read_text(root, ENABLE_LIST)
    if text is None:
        return set()
    try:
        data = miniyaml.loads(text)
    except miniyaml.MiniYamlError as e:
        raise GenError("%s does not parse (%s)" % (ENABLE_LIST, e))
    awake = data.get("awake", [])
    if awake == "":
        awake = []
    if not isinstance(awake, list) or not all(isinstance(x, str) for x in awake):
        raise GenError("%s: awake must be a list of agent ids" % ENABLE_LIST)
    unknown = sorted(set(awake) - set(known))
    if unknown:
        raise GenError("%s: awake lists ids that are not agents in design/spec.json: %s"
                       % (ENABLE_LIST, ", ".join(unknown)))
    return set(awake)


def load_inputs(root):
    """(spec, models, awake, rendered) from a repository tree. rendered: {id: bytes}. Raises GenError."""
    text = _read_text(root, SPEC_FILE)
    if text is None:
        raise GenError("%s is missing" % SPEC_FILE)
    try:
        sp = json.loads(text)
    except ValueError as e:
        raise GenError("%s does not parse (%s)" % (SPEC_FILE, e.__class__.__name__))
    if not isinstance(sp, dict) or not isinstance(sp.get("agents"), list):
        raise GenError("%s has no agents list" % SPEC_FILE)
    known = [a.get("id") for a in sp["agents"] if isinstance(a, dict)]
    try:
        models = ex.load_models(_path(root, MODELS_FILE), set(known))
        rendered = dict((k, v.encode("utf-8")) for k, v in ex.render_all(sp, None, models).items())
    except ex.ExportError as e:
        raise GenError(str(e))
    except (KeyError, TypeError) as e:
        raise GenError("%s: an agent lacks a field the agent file needs (%s)" % (SPEC_FILE, e))
    awake = read_awake(root, known)
    all_grants(sp)  # fail on an unknown tools format before anything is written
    return sp, models, awake, rendered


def _target(aid, awake):
    return "%s/%s.md" % (AWAKE_DIR if aid in awake else DORMANT_DIR, aid)


def _other(aid, awake):
    return "%s/%s.md" % (DORMANT_DIR if aid in awake else AWAKE_DIR, aid)


def _strays(root, known):
    out = []
    for d in (DORMANT_DIR, AWAKE_DIR):
        full = _path(root, d)
        if not os.path.isdir(full):
            continue
        for name in sorted(os.listdir(full)):
            if name.endswith(".md") and name[:-3] not in known:
                out.append("%s/%s" % (d, name))
    return out


def agent_findings(root, rendered, awake):
    """[(rule, path, detail)] for the agent files: drift (missing, differs) and layout (a file in
    the folder the enable list does not name, a duplicate, a file that is not a spec agent)."""
    out = []
    for aid in sorted(rendered):
        want, other = _target(aid, awake), _other(aid, awake)
        cur, oth = _read_bytes(root, want), _read_bytes(root, other)
        if oth is not None:
            if cur is None:
                state = "awake" if aid in awake else "not awake"
                out.append(("layout", other, "in the wrong folder: %s lists %s as %s; scripts/wake.sh moves "
                                             "agent files" % (ENABLE_LIST, aid, state)))
            else:
                out.append(("layout", other, "a second copy of %s" % want))
        if cur is None:
            if oth is None:
                out.append(("drift", want, "missing"))
        elif cur != rendered[aid]:
            out.append(("drift", want, "differs from the generator's output"))
    for p in _strays(root, set(rendered)):
        out.append(("layout", p, "not an agent in design/spec.json"))
    return out


def scopes_findings(sp, head_text, trust, trust_label, base_text=None, pull_request=False):
    """([(rule, path, detail)], [note]) for policy/scopes.yaml.

    The file must equal render_scopes(spec, trust). On a pull request (pull_request=True) one
    difference is a note, not a failure: the file is the generator's output for the levels it
    records, those levels are the base's, and only control/trust.yaml moved since (a promotion
    or a demotion on control-state). Any other difference fails, including a pull request that
    changes the recorded levels to something control/trust.yaml does not hold.
    """
    if head_text is not None and head_text == render_scopes(sp, trust):
        return [], []
    if head_text is None:
        return [("drift", SCOPES_PATH, "missing")], []
    snap = snapshot(head_text)
    ids = [a["id"] for a in sp["agents"]]
    if snap is None or sorted(snap) != sorted(ids) or head_text != render_scopes(sp, snap):
        return [("drift", SCOPES_PATH, "differs from the generator's output for design/spec.json "
                                       "and the levels it records")], []
    changes = _trust_changes(snap, dict((k, trust[k]) for k in ids if k in trust))
    if pull_request and base_text is not None and snapshot(base_text) == snap:
        return [], ["%s records older trust levels than %s (%s). The pull request did not change them; "
                    "regenerate in an owner pull request: scripts/gen_agents.sh --trust-ref origin/control-state"
                    % (SCOPES_PATH, trust_label, changes)]
    return [("trust", SCOPES_PATH, "the levels it records differ from %s: %s" % (trust_label, changes))], []


def check_tree(root, trust, trust_label, base_scopes=None, pull_request=False):
    """([(rule, path, detail)], [note]) for a repository tree. Raises GenError on a bad input."""
    sp, _models, awake, rendered = load_inputs(root)
    findings = agent_findings(root, rendered, awake)
    more, notes = scopes_findings(sp, _read_text(root, SCOPES_PATH), trust, trust_label, base_scopes, pull_request)
    return findings + more, notes


def _git_show(root, ref, path):
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._/@{}^~-]*\Z", ref) or ".." in ref:
        raise GenError("--trust-ref %r is not a plain git ref" % ref)
    try:
        p = subprocess.run(["git", "-C", root, "show", "%s:%s" % (ref, path)],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        raise GenError("git could not run (%s)" % e.__class__.__name__)
    if p.returncode != 0:
        raise GenError("cannot read %s at %s (fetch it first: git fetch origin control-state)" % (path, ref))
    return p.stdout.decode("utf-8", "replace")


def resolve_trust(root, sp, trust_file=None, trust_ref=None):
    """(trust, label, notes): the levels and lanes, where they came from, and parse notes."""
    if trust_file:
        try:
            with open(trust_file, encoding="utf-8") as f:
                text = f.read()
        except (IOError, OSError, UnicodeDecodeError):
            raise GenError("--trust file cannot be read: %s" % trust_file)
        trust, notes = trust_from_text(text, sp)
        return trust, "control/trust.yaml from %s" % trust_file, notes
    if trust_ref:
        trust, notes = trust_from_text(_git_show(root, trust_ref, TRUST_PATH), sp)
        return trust, "control/trust.yaml at %s" % trust_ref, notes
    local = _read_text(root, LOCAL_TRUST)
    if local is not None:
        trust, notes = trust_from_text(local, sp)
        return trust, "control/trust.yaml copied to %s" % LOCAL_TRUST, notes
    seed = seed_trust(sp)
    snap = snapshot(_read_text(root, SCOPES_PATH))
    if snap is not None:
        trust = dict((aid, snap.get(aid, seed[aid])) for aid in seed)
        return trust, "the levels %s records (pass --trust-ref origin/control-state to compare with " \
                      "control-state)" % SCOPES_PATH, []
    return seed, "the seed levels of docs/CONTRACTS.md section 7", []


def _writes_allowed():
    return not (os.environ.get("ROLE") or os.environ.get("CLAUDE_CODE_REMOTE") or os.environ.get("GITHUB_ACTIONS"))


def _write(root, rel, data):
    full = _path(root, rel)
    parent = os.path.dirname(full)
    if not os.path.isdir(parent):
        os.makedirs(parent)
    with open(full, "wb") as f:
        f.write(data)


def main(argv=None, root=None):
    ap = argparse.ArgumentParser(
        prog="scripts/gen_agents.sh",
        description="Write every agent file and policy/scopes.yaml from design/spec.json, "
                    "design/agent-models.json, memory/enable-list.yaml and control/trust.yaml.")
    ap.add_argument("--check", action="store_true", help="write nothing; exit 1 and list every drifted file")
    ap.add_argument("--trust", metavar="FILE", default=None, help="a copy of control/trust.yaml")
    ap.add_argument("--trust-ref", metavar="REF", default=None,
                    help="read control/trust.yaml at this git ref, for example origin/control-state")
    args = ap.parse_args(argv)
    root = root or ROOT
    if args.trust and args.trust_ref:
        print("gen_agents: use --trust or --trust-ref, not both", file=sys.stderr)
        return 2
    if not args.check and not _writes_allowed():
        print("gen_agents: owner tool: writes refuse to run when ROLE, CLAUDE_CODE_REMOTE or GITHUB_ACTIONS "
              "is set (the role may only run --check)", file=sys.stderr)
        return 2

    try:
        sp, _models, awake, rendered = load_inputs(root)
        trust, label, notes = resolve_trust(root, sp, args.trust, args.trust_ref)
        scopes_text = render_scopes(sp, trust)
    except GenError as e:
        print("gen_agents: %s" % e, file=sys.stderr)
        return 2
    print("gen_agents: trust levels from %s" % label)
    for n in notes:
        print("gen_agents: note: %s" % n)

    if args.check:
        findings = agent_findings(root, rendered, awake)
        more, extra = scopes_findings(sp, _read_text(root, SCOPES_PATH), trust, label)
        findings += more
        if findings:
            print("gen_agents: %d file(s) drifted from the generator:" % len(findings))
            for _rule, path, detail in findings:
                print("  %s (%s)" % (path, detail))
            print("Run scripts/gen_agents.sh --trust-ref origin/control-state to regenerate; scripts/wake.sh "
                  "moves agent files between folders.")
            return 1
        print("gen_agents: %d agent file(s) and %s match the generator" % (len(rendered), SCOPES_PATH))
        return 0

    layout = [f for f in agent_findings(root, rendered, awake) if f[0] == "layout"]
    blocking = [f for f in layout if "not an agent" not in f[2]]
    if blocking:
        for _rule, path, detail in blocking:
            print("gen_agents: %s: %s" % (path, detail), file=sys.stderr)
        print("gen_agents: nothing written; fix the layout first", file=sys.stderr)
        return 1
    changed = 0
    for aid in sorted(rendered):
        rel = _target(aid, awake)
        if _read_bytes(root, rel) == rendered[aid]:
            continue
        _write(root, rel, rendered[aid])
        changed += 1
        print("wrote " + rel)
    data = scopes_text.encode("utf-8")
    if _read_bytes(root, SCOPES_PATH) != data:
        _write(root, SCOPES_PATH, data)
        changed += 1
        print("wrote " + SCOPES_PATH)
    for _rule, path, detail in layout:
        if "not an agent" in detail:
            print("gen_agents: warning: %s is not an agent in design/spec.json" % path, file=sys.stderr)
    print("gen_agents: %d file(s) written, %d unchanged" % (changed, len(rendered) + 1 - changed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
