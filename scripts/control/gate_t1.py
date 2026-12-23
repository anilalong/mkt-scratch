#!/usr/bin/env python3
"""gate-t1: the T1 gate on pull requests into live/<slug> (roadmap Phase 4, "Work: T1";
docs/CONTRACTS.md section 23).

A T1 pull request comes from a claude/ branch, targets the branch live/<slug> of one lane and
adds exactly one prepared action, actions/<id>.json, with its result card cards/<id>.md at
tier T1. Nothing in this file calls a vendor: the gate decides, the pod head scores, a no-model
job posts the commit status gate/t1, and t1_merge.py merges with the mkt-control App token.
The ship-<slug> workflow (another part of Phase 4) ships the merged action.

Jobs of .github/workflows/gate-t1.yml and the subcommand each one runs:

    check   no model; the mkt-control App token          gate_t1.py check --post
    review  model, ROLE=doer, Read/Grep/Glob only        gate_t1.py model
    post    no model; the mkt-control App token          gate_t1.py post --post
    merge   no model; the mkt-control App token          t1_merge.py run

Lanes. A lane id is `<tool slug>:<scope slug>` (policy/scopes.yaml, CONTRACTS.md section 19),
plus the drill lane `dryrun:noop`, whose adapter calls no vendor. A lane's slug replaces the
colon with a dash (`dryrun:noop` -> `dryrun-noop`); it names the branch live/<slug>, the
workflows ship-<slug>.yml and undo-<slug>.yml and the Actions environment lane-<slug>. Its
switches are the repository variables MKT_LANE_<SLUG>_ENABLED (the lane is open) and
MKT_LANE_<SLUG>_T1 (T1 is on), SLUG being the slug in capitals with `_` for `-`
(MKT_LANE_DRYRUN_NOOP_T1). Each switch is on only when it is exactly `true`. The workflow
passes the variables as one JSON object (LANE_VARS, toJSON(vars)); only those two names are
read from it and no value is ever printed.

A pull request is T1-eligible (decide(), in this order; the first rule that fails decides):

    base live/<slug> names a known lane       a WL lane of policy/scopes.yaml, or a lane of
                                               policy/lanes.yaml (dryrun:noop)
    the lane is registered                     policy/lanes.yaml lists it (it has ship-<slug>)
    head in this repository, branch claude/    fork-pr, not-agent-branch
    the lane is open and T1 is on              lane-closed, t1-off
    the App's login is known                   MKT_CONTROL_BOT_LOGIN (no-control-bot)
    control/check success on the head          newest status of the context, posted by the
                                               mkt-control App (control-check's app-copy
                                               job); missing or pending waits
    control-state readable                     control/trust.yaml, state.json, kill.yaml
    no 72-hour pause                           state.json pause_72h false
    shape                                      exactly one added actions/<id>.json, its card
                                               cards/<id>.md valid at the head with tier T1,
                                               status done and the action's sha256, the brief
                                               briefs/<id>.md owned by the card's agent with
                                               hitl_tier T1, no .flag file, and nothing outside
                                               actions/<id>.json, cards/<id>.md, drafts/,
                                               inputs/untrusted/ and ledger/audit/
    the agent is one of the lane's agents      policy/lanes.yaml agents
    no kill row covers it                      ship.py's rules (kill_match): all; agent; the
                                               agent's pod; lane (empty target, the lane id,
                                               slug or tool slug); channel (empty target or the
                                               lane's channel); any other scope
    no freeze row covers it                    state.json freezes, the same targets
                                               (freeze_match); a row present is active
    the agent holds the lane at L2 (not-l2)    level L2 or L3, not paused, a doer, and either
                                               a lanes entry <lane>=L2|L3 in trust.yaml or (not
                                               dryrun:noop) a WL grant with condition L2 for the
                                               agent and lane in policy/scopes.yaml; a lanes
                                               entry below L2 closes the lane for that agent
    the router keeps it at T1 (tier-above-t1)  route_tier(): floor T1, the agent's level, the
                                               card's confidence and instruction_found, and
                                               untrusted_inputs when the card cites or the pull
                                               request carries inputs/untrusted/ text
    the reviewer is awake                      the head of the agent's pod; the agent's manager
                                               when the agent is that head; awake means
                                               .claude/agents/<id>.md on main; not paused

Then the gate ledger (gate-t1 lines of control/ledger/controls.md, one per review, written by
post before it posts) and the newest gate/t1 status on the head decide. The action's newest
review on another pull request fails (gated-elsewhere); a review below 8 on any head of this
pull request ends it (done on that head, reviewed-below-8 on a later one); a pass for this
pull request and head, in the ledger and in the status, retries the merge only (merge);
anything else is a new review. A dispatch with the pull request number reviews again.
Statuses count only when the mkt-control App posted them: any workflow's GITHUB_TOKEN posts as
github-actions[bot]. A review result's description ends with " #<pull request>".

Modes: not-applicable (no status), wait (pending), fail (failure), error (error), review
(pending, the model runs), merge (no status), done (no status). Statuses are posted only when
they differ from the newest gate/t1 status on the head.

The review runs the pod head's agent file (claude -p --agent <reviewer>) with ROLE=doer, the
project settings and hooks, permission mode dontAsk, the tools Read, Grep and Glob only, and
no other tool. The session writes nothing: its final message is the verdict, one JSON object

    {"pr": 12, "head_sha": "<40 hex>", "score": 0-10, "reasons": ["...", ...]}

with 1 to 5 reasons of at most 300 characters each (the free-text rules of verdict.py). The
runner, not the model, writes it to gate-t1.json. post validates it (fail closed: missing or
invalid is a failure "no valid verdict"), writes one gate-t1 line in control/ledger/controls.md,
posts gate/t1 success when the score is 8 or more, else failure, and upserts one comment
marked <!-- gate-t1 -->.

CLI (exit 0 done, 1 refused by a guard, 2 error; output names ids, paths and rules only):

    gate_t1.py check [--pr N] [--out-dir .mkt/gate-t1/check] [--post] [--no-fetch] [--force]
        env: PR_NUMBER (pull_request_target) or DISPATCH_PR (workflow_dispatch); neither: scan
        every open pull request into live/**; LANE_VARS; MKT_CONTROL_ENABLED; RUN_URL;
        DISPATCH_PR also sets --force. Step outputs: mode, pr, head_sha, lane, agent, reviewer.
    gate_t1.py model [--check-dir .mkt/gate-t1/check] [--out-dir .mkt/gate-t1/out]
    gate_t1.py post [--check-dir ...] [--verdict .mkt/gate-t1/out/gate-t1.json] [--out-dir
        .mkt/gate-t1/post] [--post]          step outputs: passed (true|false), score
    gate_t1.py lanes                         prints the known lanes, their branch, whether
                                             policy/lanes.yaml registers them, their agents and
                                             their two switch names
    gate_t1.py t1-status                     an alias of `check_copy.py post` (control-check's
                                             app-copy job): posts the App's copy of
                                             control/check from that run's job results

Every subcommand refuses to run inside a Claude Code session (ROLE, CLAUDE_CODE_REMOTE or
CLAUDECODE set): nothing here may run where a model could drive it.
"""

import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import REPO_ROOT  # noqa: E402
from control import gh, github, render_prompt, switch, verdict  # noqa: E402
from control import bundle as bundle_mod  # noqa: E402
from control import check_copy  # noqa: E402
from control import state_commit as sc  # noqa: E402
from checks import common  # noqa: E402
from lib import cards, killswitch, miniyaml, spec  # noqa: E402
from lanes import registry as lane_core_registry  # noqa: E402

__all__ = [
    "CONTEXT", "CHECK_CONTEXT", "BOT", "PASS_SCORE", "DRYRUN_LANE", "LIVE_PREFIX", "MARKER",
    "GateError", "session_guard", "lane_slug", "tool_slug", "switch_name", "switches", "load_grants",
    "known_lanes", "lane_registry", "lane_for_slug", "lane_of_base", "lane_hold", "kill_match", "freeze_match",
    "newest_status", "status_ok", "review_result", "reviewer_for", "route_tier", "pr_shape", "Gate", "decide",
    "validate_verdict", "extract_verdict", "run_model", "post_result", "main",
    "CONTROL_BOT_VAR", "LEDGER_EVENT", "control_bot", "posted_by", "status_pr", "with_pr", "record_reason",
    "parse_records", "history_state", "read_records", "t1_check_status", "check_ok",
]

CONTEXT = "gate/t1"
CHECK_CONTEXT = "control/check"
# Any workflow's GITHUB_TOKEN posts as github-actions[bot], including a workflow file a writer
# pushes on a claude/ branch. T1 therefore trusts only statuses created by the mkt-control App
# (MKT_CONTROL_BOT_LOGIN): its token is minted only in jobs on main that declare the Actions
# environment `control` (or a lane environment), whose deployment branch rule refuses any
# other ref.
BOT = "github-actions[bot]"
CONTROL_BOT_VAR = "MKT_CONTROL_BOT_LOGIN"
# The gate's results in control/ledger/controls.md (event and control column), one line per
# review (CONTRACTS.md section 23.6).
LEDGER_EVENT = "gate-t1"
WORKFLOW = "gate-t1"
PASS_SCORE = 8
MAX_SCORE = 10
DRYRUN_LANE = "dryrun:noop"
LIVE_PREFIX = "live/"
MARKER = "<!-- gate-t1 -->"
SWITCH_ON = "true"
LEVELS = ("L0", "L1", "L2", "L3")
# The review run. Fixed values: no repository variable reaches them.
MAX_TURNS = 20
MAX_BUDGET_USD = "1.00"
TIMEOUT_SECONDS = 900
DEFAULT_CLAUDE_VERSION = "2.1.296"
ALLOWED_TOOLS = "Read,Grep,Glob"
DISALLOWED_TOOLS = ("Bash,Write,Edit,MultiEdit,NotebookEdit,Agent,Task,WebFetch,WebSearch,Skill,"
                    "Monitor,PowerShell,RemoteTrigger,SendMessage,CronCreate,PushNotification,Artifact")
MAX_REASONS = 5
MAX_VERDICT_BYTES = 64 * 1024
CHECK_DIR = os.path.join(".mkt", "gate-t1", "check")
OUT_DIR = os.path.join(".mkt", "gate-t1", "out")
POST_DIR = os.path.join(".mkt", "gate-t1", "post")
VERDICT_NAME = "gate-t1.json"
REVIEW_PREFIXES = ("pass ", "below 8:", "no valid verdict")
# Inherited variables that must not reach the review session (run_model.sh drops the same).
SCRUB_PREFIXES = ("CLAUDE_CODE_",)
SCRUB_NAMES = ("CLAUDECODE", "CLAUDE_PROJECT_DIR", "MKT_HOOK_TEST", "MKT_KILL_FILE", "MKT_STATE_DIR",
               "MKT_AUDIT_DIR", "MKT_NOW", "MKT_REPO_SLUG", "LANE_VARS", "ROLE")
T1_FREE_PREFIXES = ("drafts/", "inputs/untrusted/", "ledger/audit/")

_LANE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*:[a-z0-9]+(?:-[a-z0-9]+)*\Z")
_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*\Z")
_SHA = re.compile(r"^[0-9a-f]{40}\Z")
_ACTION = re.compile(r"^actions/([A-Za-z0-9][A-Za-z0-9._-]{0,63})\.json\Z")
_ID = re.compile(r"^[a-z][a-z0-9_]{0,63}\Z")
_PASS = re.compile(r"^pass (\d{1,2})/10\b")
_BOT_LOGIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}\[bot\]\Z")
# A review result's description ends with the pull request it was posted for: " #12".
_PR_SUFFIX = re.compile(r" #([1-9][0-9]{0,8})\Z")
_RECORD = re.compile(r"^(?P<aid>[A-Za-z0-9][A-Za-z0-9._-]{0,63}) head (?P<head>[0-9a-f]{12}): (?P<rest>.+)\Z")


class GateError(Exception):
    """The gate could not decide (GitHub, git or files). CLI exit 2."""


class Refused(Exception):
    """A guard refused. CLI exit 1."""


def session_guard(environ=None):
    """Raise Refused inside a Claude Code session: ROLE, CLAUDE_CODE_REMOTE or CLAUDECODE set.

    The T1 and lane scripts run only in no-model GitHub Actions jobs, which set none of them.
    A model job sets ROLE (control or doer); Claude Code sets CLAUDECODE in its Bash tool."""
    env = os.environ if environ is None else environ
    for name in ("ROLE", "CLAUDE_CODE_REMOTE", "CLAUDECODE"):
        if (env.get(name) or "").strip():
            raise Refused("refused: %s is set; this script runs only in a no-model Actions job" % name)


# ---------------------------------------------------------------- lanes

def lane_slug(lane):
    """'dryrun:noop' -> 'dryrun-noop'. Raises ValueError for anything that is not a lane id."""
    if not isinstance(lane, str) or not _LANE.match(lane):
        raise ValueError("not a lane id (<tool slug>:<scope slug>)")
    return lane.replace(":", "-")


def tool_slug(lane):
    return lane.split(":", 1)[0]


def switch_name(lane, which):
    """MKT_LANE_<SLUG>_ENABLED or MKT_LANE_<SLUG>_T1."""
    if which not in ("ENABLED", "T1"):
        raise ValueError("which is ENABLED or T1")
    return "MKT_LANE_%s_%s" % (lane_slug(lane).upper().replace("-", "_"), which)


def switches(lane, lane_vars):
    """{"enabled": bool, "t1": bool} from the JSON object of repository variables (LANE_VARS).
    A value is on only when it is exactly "true". Unreadable JSON means both off."""
    data = {}
    if isinstance(lane_vars, dict):
        data = lane_vars
    elif isinstance(lane_vars, str) and lane_vars.strip():
        try:
            parsed = json.loads(lane_vars)
        except ValueError:
            parsed = {}
        data = parsed if isinstance(parsed, dict) else {}
    return {"enabled": data.get(switch_name(lane, "ENABLED")) == SWITCH_ON,
            "t1": data.get(switch_name(lane, "T1")) == SWITCH_ON}


def load_grants(root=None):
    """The grants list of policy/scopes.yaml (CONTRACTS.md section 19). Raises GateError."""
    path = os.path.join(root or REPO_ROOT, "policy", "scopes.yaml")
    try:
        data = miniyaml.load(path)
    except (OSError, miniyaml.MiniYamlError) as e:
        raise GateError("policy/scopes.yaml cannot be read (%s)" % e.__class__.__name__)
    grants = data.get("grants") if isinstance(data, dict) else None
    if not isinstance(grants, list):
        raise GateError("policy/scopes.yaml has no grants list")
    return [g for g in grants if isinstance(g, dict)]


def known_lanes(grants, scopes=("WL",)):
    """Sorted lane ids whose grants carry one of the scopes, plus dryrun:noop."""
    out = set([DRYRUN_LANE])
    for g in grants:
        lane = str(g.get("lane") or "")
        if g.get("scope") in scopes and _LANE.match(lane):
            out.add(lane)
    return sorted(out)


def lane_for_slug(slug, lanes):
    """The one lane whose slug is slug, or None (unknown, or two lanes share the slug)."""
    if not isinstance(slug, str) or not _SLUG.match(slug):
        return None
    hits = [lane for lane in lanes if lane_slug(lane) == slug]
    return hits[0] if len(hits) == 1 else None


def lane_of_base(base_ref, lanes):
    """The lane of a base branch live/<slug>, or None."""
    if not isinstance(base_ref, str) or not base_ref.startswith(LIVE_PREFIX):
        return None
    return lane_for_slug(base_ref[len(LIVE_PREFIX):], lanes)


# ---------------------------------------------------------------- trust, kill, freeze

def _rank(level):
    return LEVELS.index(level) if level in LEVELS else -1


def lane_hold(trust, agent, lane, grants, root=None):
    """(True, "") when the agent holds the lane at L2 or above, else (False, note).

    trust is ladder.parse_trust() output. The rule: a doer of the design, not paused, at level
    L2 or L3; a lanes entry <lane>=L<n> caps the level for that lane (it never raises it); with
    no entry the lane must be a WL grant of policy/scopes.yaml for the agent whose condition
    is L2 or L3, at or below the agent's level. dryrun:noop has no grant: only an entry
    dryrun:noop=L2 (or L3) by the owner opens it."""
    root = root or REPO_ROOT
    if agent not in spec.agent_ids(root) or agent in spec.control_ids(root):
        return False, "%s is not a doer of the design" % (agent if _ID.match(str(agent)) else "?")
    row = (trust or {}).get(agent)
    if not row:
        return False, "%s has no row in control/trust.yaml" % agent
    if row.get("paused"):
        return False, "%s is paused" % agent
    level = row.get("level") or ""
    if _rank(level) < _rank("L2"):
        return False, "%s is at %s, not L2" % (agent, level or "no level")
    entry = (row.get("lanes") or {}).get(lane)
    if entry is not None and _rank(entry) < _rank("L2"):
        return False, "%s holds %s at %s" % (agent, lane, entry)
    if lane == DRYRUN_LANE:
        if entry is None:
            return False, "%s has no %s=L2 entry in control/trust.yaml" % (agent, lane)
        return True, ""
    if entry is not None:
        return True, ""
    for g in grants:
        if g.get("agent") == agent and g.get("lane") == lane and g.get("scope") == "WL" \
                and g.get("condition") in ("L2", "L3") and _rank(g.get("condition")) <= _rank(level):
            return True, ""
    return False, "policy/scopes.yaml gives %s no WL grant on %s at L2" % (agent, lane)


def _lane_targets(lane):
    return ("", lane, lane_slug(lane), tool_slug(lane))


def kill_match(rows, agent, lane, root=None, channel=""):
    """The first kill row (lib.killswitch.parse rows) that covers this agent's action on the lane,
    or None. The rules of ship.py: all; agent = the agent; pod = its pod; lane with an empty
    target, the lane id, slug or tool slug; channel with an empty target or the lane's channel
    (every channel row when the lane has none); lane and channel rows only for the agents they
    list (empty: every agent); any other scope covers everything (fail closed)."""
    root = root or REPO_ROOT
    pod = spec.pod_of(agent, root)
    for row in rows or []:
        scope = row.get("scope")
        target = (row.get("target") or "").strip()
        agents = row.get("agents") or []
        covers = not agents or agent in agents
        if scope == "all":
            hit = True
        elif scope == "agent":
            hit = target == agent
        elif scope == "pod":
            hit = bool(pod) and target == pod
        elif scope == "lane":
            hit = target in _lane_targets(lane) and covers
        elif scope == "channel":
            hit = (target == "" or not channel or target == channel) and covers
        else:
            hit = True
        if hit:
            return row
    return None


def freeze_match(state, agent, lane, root=None, channel=""):
    """The first freeze row of control/state.json that covers the action, or None. A row present
    is active: lane (empty target, id, slug or tool slug), agent, the agent's pod, channel (empty
    target or the lane's channel; every channel row when the lane has none); a row that is not
    an object or has any other scope covers everything (fail closed)."""
    pod = spec.pod_of(agent, root or REPO_ROOT)
    for row in (state or {}).get("freezes") or []:
        if not isinstance(row, dict) or not isinstance(row.get("target", ""), str):
            return {"scope": "?", "target": ""}
        scope = row.get("scope")
        target = (row.get("target") or "").strip()
        if scope == "lane":
            hit = target in _lane_targets(lane)
        elif scope == "agent":
            hit = target == agent
        elif scope == "pod":
            hit = bool(pod) and target == pod
        elif scope == "channel":
            hit = target == "" or not channel or target == channel
        else:
            hit = True
        if hit:
            return row
    return None


def lane_registry(root=None):
    """{lane id: {"agents": [...], "channel": "...", "undo": bool}} from policy/lanes.yaml, the
    registry of lanes that have a ship-<slug> workflow (CONTRACTS.md section 22). It is read with
    the lane core's own parser (lanes.registry.parse), so the gate accepts exactly the registry
    ship.py and undo.py accept. A missing file is an empty registry: no lane is registered.
    Raises GateError when the file cannot be read or breaks a registry rule."""
    root = root or REPO_ROOT
    path = os.path.join(root, "policy", "lanes.yaml")
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        lanes = lane_core_registry.parse(text, root)
    except (OSError, UnicodeDecodeError):
        raise GateError("policy/lanes.yaml cannot be read")
    except lane_core_registry.RegistryError:
        raise GateError("policy/lanes.yaml breaks a registry rule (scripts/new_lane.sh --check)")
    return {lane.id: {"agents": list(lane.agents), "channel": lane.channel, "undo": lane.undo} for lane in lanes}


# ---------------------------------------------------------------- statuses

def newest_status(statuses, context):
    """The newest status of a context (the API lists newest first), or None."""
    for s in statuses or []:
        if isinstance(s, dict) and s.get("context") == context:
            return s
    return None


def _creator(s):
    return ((s or {}).get("creator") or {}).get("login") or ""


def control_bot(environ=None):
    """The mkt-control App's bot login (MKT_CONTROL_BOT_LOGIN, such as mkt-control[bot]), or ""
    when the variable is unset or is not an App bot login. github-actions[bot] never counts: any
    workflow's GITHUB_TOKEN posts as that login. Without this login no T1 status is trusted, so
    nothing is reviewed, merged or shipped on live/<slug>."""
    env = os.environ if environ is None else environ
    login = (env.get(CONTROL_BOT_VAR) or "").strip()
    if not _BOT_LOGIN.match(login) or login.lower() == BOT:
        return ""
    return login


def posted_by(s, login):
    """True when the status was created by login (GitHub compares logins without case).
    github-actions[bot] is never a trusted creator, whatever the caller passes."""
    return bool(login) and login.lower() != BOT and _creator(s).lower() == login.lower()


def status_ok(statuses, context, creator):
    """True when the newest status of the context is success and `creator` posted it. The newest
    status decides whoever posted it: a later status by another login is not success by creator."""
    s = newest_status(statuses, context)
    return bool(s) and s.get("state") == "success" and posted_by(s, creator)


def status_pr(description):
    """The pull request number a review result's description names (" #12" at the end), or None."""
    m = _PR_SUFFIX.search(description or "")
    return int(m.group(1)) if m else None


def with_pr(description, pr):
    """A description ending with " #<pr>", cut so that the whole stays at most 140 characters."""
    tail = " #%d" % int(pr)
    return (description or "")[:140 - len(tail)].rstrip() + tail


def check_ok(statuses, creator, pr):
    """True when the newest control/check on the head is a success that `creator` (the mkt-control
    App) posted for pull request `pr`: status_ok, and its description ends with " #<pr>"
    (check_copy.copy_status). A status belongs to a commit, and the same commit can be the head of
    another pull request whose run passed it (an owner-branch pull request into main gets
    "precheck not-applicable"), so a copy for another pull request never counts."""
    if not status_ok(statuses, CHECK_CONTEXT, creator):
        return False
    s = newest_status(statuses, CHECK_CONTEXT)
    return pr is not None and status_pr(s.get("description")) == pr


def review_result(statuses, creator, pr=None):
    """('pass', score) | ('fail', None) | (None, None): the newest gate/t1 status when it is a
    review result posted by `creator` (the mkt-control App) for pull request `pr` (the " #<n>"
    at the end of its description; any pull request when pr is None)."""
    s = newest_status(statuses, CONTEXT)
    if not s or not posted_by(s, creator):
        return None, None
    desc = s.get("description") or ""
    if pr is not None and status_pr(desc) != pr:
        return None, None
    m = _PASS.match(desc)
    if s.get("state") == "success" and m and int(m.group(1)) >= PASS_SCORE:
        return "pass", int(m.group(1))
    if s.get("state") == "failure" and desc.startswith(REVIEW_PREFIXES[1:]):
        return "fail", None
    return None, None


# ---------------------------------------------------------------- the gate ledger

def record_reason(action_id, head_sha, description):
    """The reason cell of a gate-t1 line in control/ledger/controls.md:
    `<action id> head <12 hex>: <description without the pull request suffix>`."""
    desc = _PR_SUFFIX.sub("", description or "")
    return ("%s head %s: %s" % (action_id, (head_sha or "")[:12], desc))[:140]


def parse_records(text):
    """The gate-t1 lines of control/ledger/controls.md in file order:
    [{"at", "pr", "action_id", "head" (12 hex), "result" (pass | fail), "score"}]."""
    out = []
    for line in (text or "").splitlines():
        s = line.strip()
        if not (s.startswith("|") and s.endswith("|")):
            continue
        cells = [c.strip() for c in s[1:-1].split("|")]
        if len(cells) != 6 or cells[3] != LEDGER_EVENT or not re.match(r"^[1-9][0-9]{0,8}\Z", cells[1]):
            continue
        m = _RECORD.match(cells[5])
        if not m:
            continue
        p = _PASS.match(m.group("rest"))
        passed = bool(p) and int(p.group(1)) >= PASS_SCORE
        out.append({"at": cells[0], "pr": int(cells[1]), "action_id": m.group("aid"), "head": m.group("head"),
                    "result": "pass" if passed else "fail", "score": int(p.group(1)) if p else None})
    return out


def history_state(records, action_id, pr, head_sha):
    """(state, record) from the newest gate-t1 line of the action id, wherever it was gated:
    none (never reviewed); elsewhere (its newest review was on another pull request); pass or
    fail (on this pull request and this head); stale-pass or fail-earlier (on an earlier head of
    this pull request)."""
    mine = [r for r in records or [] if r.get("action_id") == action_id]
    if not mine:
        return "none", None
    newest = mine[-1]
    if newest["pr"] != pr:
        return "elsewhere", newest
    here = newest["head"] == (head_sha or "")[:12]
    if newest["result"] == "pass":
        return ("pass" if here else "stale-pass"), newest
    return ("fail" if here else "fail-earlier"), newest


def read_records(slug=None):
    """The gate-t1 lines of control/ledger/controls.md on control-state. Raises on a read error;
    a missing file holds no line."""
    text, _sha = sc.read(sc.LEDGERS["controls"], slug=slug)
    return parse_records(text)


# ---------------------------------------------------------------- the reviewer

def reviewer_for(agent, root=None):
    """The head of the agent's pod (the CMO for the leadership pod); the agent's manager when
    the agent is that head; None when there is none (the CMO itself, a control)."""
    root = root or REPO_ROOT
    a = spec.agent(agent, root)
    if not a or a.get("level") == "Control":
        return None
    heads = [x["id"] for x in spec.agents(root) if x.get("pod") == a.get("pod") and x.get("level") in ("Head", "CMO")]
    if heads and heads[0] != agent:
        return heads[0]
    manager = spec.manager_of(agent, root)
    if manager in spec.agent_ids(root) and manager not in spec.control_ids(root) and manager != agent:
        return manager
    return None


def route_tier(confidence, instruction_found, untrusted, level, root=None):
    """(tier, reasons) from the router (scripts/route.py) for a T1 card: floor T1 (the brief),
    the agent's level, the card's confidence and instruction_found, and untrusted_inputs when
    the card cites or the pull request carries third-party text. T1 holds only for an agent at
    L2 or L3 with confidence 0.7 or more and no third-party input (design rule 16: an external
    action with untrusted inputs is T2 or higher). Raises GateError when the router cannot run."""
    root = root or REPO_ROOT
    scripts = os.path.join(root, "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    try:
        import route as router
        thresholds, _notes = router.load_thresholds(os.path.join(root, "guardrails.yaml"))
        tiers = spec.load_spec(root)["hitl"]["tiers"]
        raw = {"tier_floor": "T1", "level": level}
        if confidence not in (None, ""):
            raw["confidence"] = confidence
        if instruction_found:
            raw["instruction_found"] = True
        if untrusted:
            raw["untrusted_inputs"] = True
        res = router.route(router.normalize(raw), thresholds, tiers)
    except Exception as e:  # noqa: BLE001 - the router failing refuses T1
        raise GateError("the router could not run (%s)" % e.__class__.__name__)
    return res["tier"], res.get("reasons") or []


# ---------------------------------------------------------------- the pull request's shape

@contextlib.contextmanager
def _cwd(path):
    old = os.getcwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(old)


def _front_matter(text):
    try:
        fm_text, _body = cards.split_front_matter(text)
        fm = miniyaml.loads(fm_text)
    except (ValueError, miniyaml.MiniYamlError):
        return {}
    return fm if isinstance(fm, dict) else {}


def _tier_rank(tier):
    return ("T0", "T1", "T2", "T3").index(tier) if tier in ("T0", "T1", "T2", "T3") else 9


def pr_shape(base_sha, head_sha, repo=".", root=None):
    """Read the pull request from git objects. Returns {"action_id", "action_path", "card_path",
    "agent", "brief_path", "files", "errors": [(rule, note)]}. Nothing from the head runs."""
    root = root or REPO_ROOT
    out = {"action_id": None, "action_path": None, "card_path": None, "agent": None, "brief_path": None,
           "files": [], "errors": [], "confidence": None, "instruction_found": False, "untrusted": False}
    err = out["errors"]
    with _cwd(repo):
        changes = common.changed_files(base_sha, head_sha)
        out["files"] = [{"path": c.path, "status": c.status} for c in changes]
        actions = [c for c in changes if _ACTION.match(c.path)]
        if len(actions) != 1 or actions[0].status != "A":
            err.append(("t1-action", "a T1 pull request adds exactly one actions/<id>.json and changes no other"))
            return out
        action_id = _ACTION.match(actions[0].path).group(1)
        card_path = "cards/%s.md" % action_id
        out.update(action_id=action_id, action_path=actions[0].path, card_path=card_path)
        outside = [c for c in changes
                   if c.path not in (actions[0].path, card_path)
                   and not (c.status in ("A", "M") and c.path.startswith(T1_FREE_PREFIXES))]
        if outside or any(c.status not in ("A", "M") for c in changes):
            err.append(("t1-scope", "%d changed file(s) outside actions/<id>.json, cards/<id>.md, drafts/, "
                                    "inputs/untrusted/ and ledger/audit/" % max(1, len(outside))))
            return out
        if any(c.path.startswith("inputs/untrusted/") and c.path.endswith(".flag") for c in changes):
            err.append(("instruction-found", "a third-party file in the pull request is flagged; T1 never "
                                             "ships flagged input"))
            return out
        if card_path not in [c.path for c in changes]:
            err.append(("card-invalid", "the pull request does not add or change cards/%s.md" % action_id))
            return out
        text = common.show(head_sha, card_path)
        if text is None:
            err.append(("card-invalid", "cards/%s.md is missing at the head" % action_id))
            return out
        with common.data_root(head_sha) as tree:
            tree.put(actions[0].path)
            for p in cards.untrusted_sources(text):
                tree.put(p + ".flag")
            problems = cards.validate_card_text(text, card_id=action_id, root=tree.path)
        if problems:
            err.append(("card-invalid", "cards/%s.md fails validation (%d problem(s))" % (action_id, len(problems))))
            return out
        fm = _front_matter(text)
        agent = fm.get("agent")
        out["agent"] = agent
        out["confidence"] = fm.get("confidence")
        out["instruction_found"] = fm.get("instruction_found") == "yes"
        out["untrusted"] = bool(cards.untrusted_sources(text)) or \
            any(c.path.startswith("inputs/untrusted/") for c in changes)
        if fm.get("tier") != "T1" or fm.get("status") != "done" or fm.get("brief_id") != action_id:
            err.append(("card-tier", "the card must say tier T1, status done and brief_id %s" % action_id))
            return out
        data = common.show_bytes(head_sha, actions[0].path) or b""
        if fm.get("action_hash") != hashlib.sha256(data).hexdigest():
            err.append(("card-invalid", "action_hash is not the sha256 of the action file"))
            return out
        for c in changes:
            if c.path.startswith("cards/") and c.path.endswith(".md"):
                other = _front_matter(common.show(head_sha, c.path) or "")
                if other.get("agent") != agent:
                    err.append(("t1-agent", "every card in a T1 pull request names the same agent"))
                    return out
        brief_path = "briefs/%s.md" % action_id
        briefs = [t for t in (common.show(base_sha, brief_path), common.show(head_sha, brief_path)) if t]
        main_brief = os.path.join(root, "briefs", action_id + ".md")
        if os.path.isfile(main_brief):
            with open(main_brief, encoding="utf-8", errors="replace") as f:
                briefs.append(f.read())
            out["brief_path"] = brief_path
        if not briefs:
            err.append(("brief-missing", "briefs/%s.md is on neither main, the base nor the head" % action_id))
            return out
        owners = set(_front_matter(t).get("owner") for t in briefs)
        if owners != {agent}:
            err.append(("card-owner", "the brief's owner is not the card's agent"))
            return out
        tiers = [_front_matter(t).get("hitl_tier") for t in briefs]
        if max(_tier_rank(t) for t in tiers) != _tier_rank("T1"):
            err.append(("brief-tier", "the brief's hitl_tier is not T1"))
            return out
    return out


# ---------------------------------------------------------------- the decision

class Gate(object):
    """The I/O the decision needs. Every callable may raise; decide() turns that into an error.

        statuses(sha) -> list            newest first (github.list_statuses)
        control_state() -> (trust, state, kill_rows)
        shape(pr, lane) -> pr_shape dict
        awake(agent_id) -> bool          .claude/agents/<id>.md on main
        registry                         lane_registry() (policy/lanes.yaml) unless given
        bot                              the mkt-control App's login (control_bot()) unless given
        history() -> list                the gate-t1 lines of control/ledger/controls.md
                                         (read_records) unless given
    """

    def __init__(self, slug, grants, lane_vars, statuses, control_state, shape, awake, root=None, force=False,
                 registry=None, bot=None, history=None):
        self.slug = slug
        self.grants = grants
        self.registry = registry if registry is not None else lane_registry(root)
        self.lanes = sorted(set(known_lanes(grants)) | set(self.registry))
        self.lane_vars = lane_vars
        self.statuses = statuses
        self._control_state = control_state
        self._cs = None
        self.shape = shape
        self.awake = awake
        self.root = root or REPO_ROOT
        self.force = force
        self.bot = control_bot() if bot is None else bot
        self.history = history if history is not None else (lambda: read_records(slug))

    def control_state(self):
        if self._cs is None:
            self._cs = self._control_state()
        return self._cs


def _decision(pr, **kw):
    head = (pr.get("head") or {})
    d = {"pr": pr.get("number"), "head_sha": head.get("sha") or "", "base_ref": (pr.get("base") or {}).get("ref") or "",
         "lane": None, "mode": "not-applicable", "state": None, "description": "", "rule": "", "agent": None,
         "reviewer": None, "action_id": None, "action_path": None, "card_path": None, "brief_path": None,
         "notes": []}
    d.update(kw)
    return d


def _fail(d, rule, description, state="failure", mode="fail"):
    d.update(mode=mode, state=state, rule=rule, description=description[:140])
    return d


def decide(pr, gate):
    """The decision for one open pull request (see the module docstring)."""
    d = _decision(pr)
    base = d["base_ref"]
    if not base.startswith(LIVE_PREFIX):
        d["notes"].append("not a pull request into live/")
        return d
    if pr.get("state", "open") != "open" or pr.get("merged"):
        d["notes"].append("not open")
        return d
    if pr.get("draft"):
        d["notes"].append("draft")
        return d
    if not _SHA.match(d["head_sha"]):
        return _fail(d, "head", "the pull request head is unknown", state="error", mode="error")
    lane = lane_of_base(base, gate.lanes)
    if lane is None:
        return _fail(d, "unknown-lane", "the base branch names no known lane (live/<slug> of policy/scopes.yaml)")
    d["lane"] = lane
    reg = gate.registry.get(lane)
    if reg is None:
        return _fail(d, "lane-not-registered", "lane %s has no ship workflow (policy/lanes.yaml)" % lane)
    head = pr.get("head") or {}
    if ((head.get("repo") or {}).get("full_name") or "") != gate.slug:
        return _fail(d, "fork-pr", "the head branch is not in this repository")
    if not str(head.get("ref") or "").startswith("claude/"):
        return _fail(d, "not-agent-branch", "T1 pull requests come from claude/ branches")
    sw = switches(lane, gate.lane_vars)
    if not sw["enabled"]:
        return _fail(d, "lane-closed", "lane %s is closed (its lane switch is off)" % lane)
    if not sw["t1"]:
        return _fail(d, "t1-off", "T1 is off for lane %s" % lane)
    if not gate.bot:
        return _fail(d, "no-control-bot", "MKT_CONTROL_BOT_LOGIN is not the mkt-control App's bot login; T1 "
                                          "trusts only statuses that App posted")
    d["bot"] = gate.bot
    try:
        statuses = gate.statuses(d["head_sha"]) or []
    except (gh.GhError, github.Refused) as e:
        return _fail(d, "statuses", "could not read the statuses of the head (%s)" % e.__class__.__name__,
                     state="error", mode="error")
    d["statuses"] = statuses
    cc = newest_status(statuses, CHECK_CONTEXT)
    if cc is None or cc.get("state") == "pending":
        d.update(mode="wait", state="pending", rule="control-check", description="waiting for control/check")
        return d
    if not check_ok(statuses, gate.bot, d["pr"]):
        if cc.get("state") == "success":
            return _fail(d, "control-check", "control/check success was not posted by %s (control-check's "
                                             "app-copy job) for this pull request" % gate.bot)
        return _fail(d, "control-check", "control/check is %s, not success" % (
            cc.get("state") if cc.get("state") in ("error", "failure") else "unknown"))
    try:
        trust, state, kill_rows = gate.control_state()
    except Exception as e:  # noqa: BLE001 - any read or parse error fails closed
        return _fail(d, "control-state", "could not read control-state (%s)" % e.__class__.__name__,
                     state="error", mode="error")
    if state.get("pause_72h") is True:
        return _fail(d, "pause-72h", "T1 paused: 72 hours without an owner action")
    try:
        shape = gate.shape(pr, lane)
    except Exception as e:  # noqa: BLE001
        return _fail(d, "shape", "could not read the pull request from git (%s)" % e.__class__.__name__,
                     state="error", mode="error")
    for k in ("action_id", "action_path", "card_path", "agent", "brief_path", "base_sha"):
        d[k] = shape.get(k)
    if shape.get("errors"):
        rule, note = shape["errors"][0]
        return _fail(d, rule, note)
    agent = shape["agent"]
    if agent not in reg["agents"]:
        return _fail(d, "agent-not-on-lane", "%s is not an agent of lane %s (policy/lanes.yaml)" % (agent, lane))
    row = kill_match(kill_rows, agent, lane, gate.root, reg["channel"])
    if row is not None:
        return _fail(d, "killed", "a kill row covers this action (scope %s)" % row.get("scope"))
    fz = freeze_match(state, agent, lane, gate.root, reg["channel"])
    if fz is not None:
        return _fail(d, "frozen", "a freeze row covers this action (scope %s)" % (
            fz.get("scope") if fz.get("scope") in ("agent", "lane", "pod", "channel") else "unknown"))
    held, note = lane_hold(trust, agent, lane, gate.grants, gate.root)
    if not held:
        return _fail(d, "not-l2", note)
    try:
        tier, _reasons = route_tier(shape.get("confidence"), shape.get("instruction_found"), shape.get("untrusted"),
                                    (trust.get(agent) or {}).get("level"), gate.root)
    except GateError:
        return _fail(d, "router", "the router could not recompute the tier", state="error", mode="error")
    if tier != "T1":
        return _fail(d, "tier-above-t1", "the router puts this action at %s (confidence, third-party input or "
                                         "level); T1 needs T1" % tier)
    reviewer = reviewer_for(agent, gate.root)
    if not reviewer:
        return _fail(d, "no-reviewer", "%s has no pod head or manager to review it" % agent)
    d["reviewer"] = reviewer
    if not gate.awake(reviewer):
        return _fail(d, "reviewer-asleep", "the reviewer %s is not awake on main" % reviewer)
    if (trust.get(reviewer) or {}).get("paused"):
        return _fail(d, "reviewer-paused", "the reviewer %s is paused" % reviewer)
    # The verdict belongs to the action, not to a commit: the gate ledger holds every review of
    # the action id. A review below 8 is final for the pull request (one more push gets no new
    # review), and a pass on one pull request never carries over to another; only your dispatch
    # with the pull request number reviews again.
    try:
        records = gate.history()
    except Exception as e:  # noqa: BLE001 - an unreadable ledger fails closed
        return _fail(d, "gate-ledger", "could not read the gate results in control/ledger/controls.md (%s)"
                     % e.__class__.__name__, state="error", mode="error")
    hist, rec = history_state(records, d["action_id"], d["pr"], d["head_sha"])
    result, _score = review_result(statuses, gate.bot, d["pr"])
    if hist == "elsewhere" and not gate.force:
        return _fail(d, "gated-elsewhere", "action %s was last reviewed on pull request #%d; Run workflow gate-t1 "
                                           "with %d to review it here" % (d["action_id"], rec["pr"], d["pr"]))
    if hist in ("fail", "fail-earlier") and not gate.force:
        if hist == "fail" and result == "fail":
            d.update(mode="done", state=None, rule="", description="")
            return d
        return _fail(d, "reviewed-below-8", "a review of this action scored below 8 (head %s); Run workflow "
                                            "gate-t1 with %d to review it again" % (rec["head"][:7], d["pr"]))
    if result == "pass" and hist == "pass":
        d.update(mode="merge", state=None, rule="", description="")
        return d
    if result == "fail" and not gate.force:
        d.update(mode="done", state=None, rule="", description="")
        return d
    d.update(mode="review", state="pending", rule="", description="gate review by %s running" % reviewer)
    return d


# ---------------------------------------------------------------- check: I/O

def _set_outputs(values):
    path = os.environ.get("GITHUB_OUTPUT", "")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as f:
        for k, v in values.items():
            f.write("%s=%s\n" % (k, "" if v is None else v))


def _read_control_state():
    from control import ladder
    texts = {}
    for p in (sc.TRUST_PATH, sc.STATE_PATH, sc.KILL_PATH):
        text, _sha = sc.read(p)
        if text is None:
            raise GateError("%s is missing on control-state" % p)
        texts[p] = text
    trust = ladder.parse_trust(texts[sc.TRUST_PATH])
    state = json.loads(texts[sc.STATE_PATH])
    if not isinstance(state, dict):
        raise GateError("control/state.json is not an object")
    rows = killswitch.parse(texts[sc.KILL_PATH])
    return trust, state, rows


def _git(args, repo="."):
    p = subprocess.run(["git"] + list(args), cwd=repo, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       universal_newlines=True)
    if p.returncode != 0:
        raise GateError("git %s failed" % args[0])
    return p.stdout.strip()


def _shape_live(repo, fetch):
    def shape(pr, lane):
        n = int(pr["number"])
        base_ref = pr["base"]["ref"]
        head_sha = pr["head"]["sha"]
        if fetch:
            _git(["fetch", "--no-tags", "--quiet", "origin",
                  "+refs/pull/%d/head:refs/remotes/origin/pr-%d" % (n, n),
                  "+refs/heads/%s:refs/remotes/origin/%s" % (base_ref, base_ref)], repo)
            got = _git(["rev-parse", "refs/remotes/origin/pr-%d" % n], repo)
            if got != head_sha:
                raise GateError("the head moved during the check")
        base_sha = _git(["rev-parse", "refs/remotes/origin/%s" % base_ref], repo)
        s = pr_shape(base_sha, head_sha, repo)
        s["base_sha"] = base_sha
        return s
    return shape


def _awake(agent):
    return isinstance(agent, str) and bool(_ID.match(agent)) and \
        os.path.isfile(os.path.join(REPO_ROOT, ".claude", "agents", agent + ".md"))


def _post_if_changed(d, run_url):
    """Post the decision's status unless the newest gate/t1 status already says the same."""
    if not d.get("state"):
        return False
    cur = newest_status(d.get("statuses") or [], CONTEXT)
    if cur and posted_by(cur, d.get("bot") or "") and cur.get("state") == d["state"] and \
            (cur.get("description") or "") == d["description"]:
        return False
    github.post_status(d["head_sha"], d["state"], CONTEXT, d["description"], run_url or None)
    return True


def _public(d):
    return {k: d.get(k) for k in ("pr", "head_sha", "base_ref", "base_sha", "lane", "mode", "state", "description", "rule",
                                  "agent", "reviewer", "action_id", "action_path", "card_path", "brief_path",
                                  "notes")}


def review_vars(d, bundle_dir):
    """The values of .github/control/prompts/gate-t1.md: ids and paths only."""
    manifest = os.path.join(bundle_dir, "manifest.json")
    with open(manifest, encoding="utf-8") as f:
        files = json.load(f).get("files") or {}
    by_path = {e.get("path"): e for e in files.values() if isinstance(e, dict)}

    def where(path):
        e = by_path.get(path) or {}
        return os.path.join(bundle_dir, e["bundle"]).replace(os.sep, "/") if e.get("bundle") else None

    brief = where("briefs/%s.md" % d["action_id"]) or d.get("brief_path")
    return {
        "pr": d["pr"], "head_sha": d["head_sha"], "lane": d["lane"], "agent": d["agent"], "reviewer": d["reviewer"],
        "context": {
            "bundle_dir": bundle_dir.replace(os.sep, "/"),
            "manifest": manifest.replace(os.sep, "/"),
            "action_file": where(d["action_path"]),
            "card": where(d["card_path"]),
            "brief": brief,
            "golden_examples": ".mkt/control-memory/14-scorecards-trust-golden.md",
            "claims_sheet": ".mkt/control-memory/05-approved-claims.md",
            "compliance_rules": ".mkt/control-memory/11-compliance-rules.md",
            "pass_score": PASS_SCORE,
            "max_score": MAX_SCORE,
        },
    }


def _candidates(number):
    if number is not None:
        pr = github.get_pr(number)
        return [pr] if isinstance(pr, dict) else []
    prs = github.list_prs("open") or []
    return sorted([p for p in prs if isinstance(p, dict) and str((p.get("base") or {}).get("ref") or "")
                   .startswith(LIVE_PREFIX)], key=lambda p: p.get("number") or 0)


def _number(raw):
    raw = str(raw or "").strip()
    if not raw:
        return None
    if not re.match(r"^[1-9][0-9]{0,8}\Z", raw):
        raise Refused("refused: the pull request number is not a positive integer")
    return int(raw)


def cmd_check(args):
    if not switch.enabled():
        print("gate-t1: control plane off (MKT_CONTROL_ENABLED is not exactly true); nothing ran")
        _set_outputs({"mode": "off"})
        return 0
    dispatch = _number(os.environ.get("DISPATCH_PR"))
    number = _number(args.pr) if args.pr else (dispatch if dispatch is not None else _number(os.environ.get("PR_NUMBER")))
    force = bool(args.force or dispatch is not None)
    out_dir = os.path.abspath(args.out_dir)
    os.makedirs(out_dir, exist_ok=True)
    grants = load_grants()
    gate = Gate(gh.repo(), grants, os.environ.get("LANE_VARS", ""), github.list_statuses, _read_control_state,
                _shape_live(".", not args.no_fetch), _awake, force=force)
    decisions = []
    selected = None
    for pr in _candidates(number):
        d = decide(pr, gate)
        if d["mode"] in ("review", "merge") and selected is not None:
            d.update(mode="wait", state="pending", rule="queued",
                     description="queued behind pull request #%d; checked again on the next run" % selected["pr"])
        if args.post:
            try:
                d["posted"] = _post_if_changed(d, os.environ.get("RUN_URL", ""))
            except (gh.GhError, github.Refused) as e:
                d["notes"].append("status not posted (%s)" % e.__class__.__name__)
        if d["mode"] in ("review", "merge") and selected is None:
            selected = d
        decisions.append(d)
        print("gate-t1: pr %s mode %s%s" % (d["pr"], d["mode"], (" rule " + d["rule"]) if d["rule"] else ""))
    result = {"version": 1, "selected": _public(selected) if selected else None,
              "decisions": [_public(d) for d in decisions]}
    if selected and selected["mode"] == "review":
        bdir = os.path.join(out_dir, "bundle")
        bundle_mod.build(selected["base_sha"], selected["head_sha"], bdir, repo=".",
                         pr={"number": selected["pr"], "head_ref": "", "base_ref": selected["base_ref"], "labels": []})
        rel = os.path.relpath(bdir, os.getcwd()).replace(os.sep, "/")
        with open(os.path.join(out_dir, "vars.json"), "w", encoding="utf-8") as f:
            json.dump(review_vars(selected, rel), f, indent=2)
            f.write("\n")
    with open(os.path.join(out_dir, "check.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2)
        f.write("\n")
    s = selected or {}
    _set_outputs({"mode": s.get("mode") or "none", "pr": s.get("pr") or "", "head_sha": s.get("head_sha") or "",
                  "lane": s.get("lane") or "", "agent": s.get("agent") or "", "reviewer": s.get("reviewer") or ""})
    errors = [d for d in decisions if d["mode"] == "error"]
    return 2 if errors and not selected else 0


# ---------------------------------------------------------------- model: the review run

def _claude_version(binary):
    env = dict(os.environ, DISABLE_AUTOUPDATER="1")
    try:
        p = subprocess.run([binary, "--version"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           stdin=subprocess.DEVNULL, universal_newlines=True, timeout=60, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    first = (p.stdout or "").strip().split("\n")[0].split()
    return first[0] if first else ""


def find_claude(version):
    """The claude binary at the pinned version: CLAUDE_BIN, else claude on PATH, else npm install."""
    explicit = os.environ.get("CLAUDE_BIN", "")
    if explicit:
        if not (os.path.isfile(explicit) and os.access(explicit, os.X_OK)):
            raise GateError("CLAUDE_BIN is not an executable file")
        if os.environ.get("GITHUB_ACTIONS") and _claude_version(explicit) != version:
            raise GateError("CLAUDE_BIN does not report version %s" % version)
        return explicit
    found = shutil.which("claude")
    if found and _claude_version(found) == version:
        return found
    npm = shutil.which("npm")
    if not npm:
        raise GateError("npm is not installed and no claude %s is on PATH" % version)
    p = subprocess.run([npm, "install", "--global", "--no-audit", "--no-fund", "--loglevel=error",
                        "@anthropic-ai/claude-code@%s" % version], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    found = shutil.which("claude")
    if p.returncode != 0 or not found or _claude_version(found) != version:
        raise GateError("could not install claude %s" % version)
    return found


def review_env(environ=None):
    """The environment of the review session: inherited host variables dropped, ROLE=doer."""
    env = dict(os.environ if environ is None else environ)
    for k in list(env):
        if k.startswith(SCRUB_PREFIXES) or k in SCRUB_NAMES:
            env.pop(k, None)
    env.update({"ROLE": "doer", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH": "1",
                "DISABLE_AUTOUPDATER": "1"})
    return env


def review_argv(binary, reviewer):
    return [binary, "-p", "--agent", reviewer, "--setting-sources", "project", "--permission-mode", "dontAsk",
            "--allowedTools", ALLOWED_TOOLS, "--disallowedTools", DISALLOWED_TOOLS,
            "--max-turns", str(MAX_TURNS), "--max-budget-usd", MAX_BUDGET_USD, "--output-format", "json"]


def _json_values(text):
    dec = json.JSONDecoder()
    out, i, n = [], 0, len(text)
    while i < n:
        while i < n and text[i] in " \t\r\n":
            i += 1
        if i >= n:
            break
        try:
            v, i = dec.raw_decode(text, i)
        except ValueError:
            nl = text.find("\n", i)
            if nl < 0:
                break
            i = nl + 1
            continue
        out.append(v)
    return out


def _no_duplicates(pairs):
    seen = {}
    for k, v in pairs:
        if k in seen:
            raise ValueError("duplicate key")
        seen[k] = v
    return seen


def extract_verdict(stdout):
    """(metadata, verdict object or None) from claude -p --output-format json output. The verdict
    is the final message: one JSON object, alone or in one fenced code block. Nothing else."""
    objs = [v for v in _json_values(stdout or "") if isinstance(v, dict)]
    pick = [v for v in objs if v.get("type") == "result"] or objs
    if not pick:
        return None, None
    r = pick[-1]
    meta = {}
    for key, kinds in (("subtype", str), ("is_error", bool), ("num_turns", int), ("total_cost_usd", (int, float)),
                       ("duration_ms", int), ("session_id", str)):
        v = r.get(key)
        if isinstance(v, kinds) and not (kinds is int and isinstance(v, bool)):
            meta[key] = v if not isinstance(v, str) else v[:120]
    text = r.get("result")
    if not isinstance(text, str) or len(text.encode("utf-8")) > MAX_VERDICT_BYTES or r.get("is_error"):
        return meta, None
    s = text.strip()
    m = re.match(r"^```(?:json)?[ \t]*\n(.*)\n```$", s, re.S)
    if m:
        s = m.group(1).strip()
    try:
        data = json.loads(s, object_pairs_hook=_no_duplicates)
    except ValueError:
        return meta, None
    return meta, (data if isinstance(data, dict) else None)


def run_model(check_dir, out_dir, environ=None):
    """Run the pod head on the review bundle. Writes <out>/gate-t1.json (only when the final
    message is one JSON object) and <out>/run.json. Returns 0 whenever the model ran."""
    with open(os.path.join(check_dir, "check.json"), encoding="utf-8") as f:
        sel = (json.load(f) or {}).get("selected") or {}
    if sel.get("mode") != "review":
        raise Refused("refused: the check selected no review")
    reviewer = sel.get("reviewer")
    if not _awake(reviewer):
        raise Refused("refused: the reviewer has no agent file on main")
    os.makedirs(out_dir, exist_ok=True)
    target = os.path.join(out_dir, VERDICT_NAME)
    run_path = os.path.join(out_dir, "run.json")
    for p in (target, run_path):
        if os.path.lexists(p):
            os.unlink(p)
    env = review_env(environ)
    if not env.get("ANTHROPIC_API_KEY"):
        raise GateError("ANTHROPIC_API_KEY is not set")
    prompt_path = os.path.join(os.path.dirname(os.path.abspath(out_dir)), "prompt.md")
    try:
        render_prompt.render_file("gate-t1", os.path.join(check_dir, "vars.json"), prompt_path)
    except Exception as e:  # noqa: BLE001
        raise GateError("the prompt could not be rendered (%s)" % e.__class__.__name__)
    binary = find_claude(os.environ.get("MKT_CLAUDE_VERSION") or DEFAULT_CLAUDE_VERSION)
    with open(prompt_path, encoding="utf-8") as f:
        prompt = f.read()
    timed_out, rc, stdout = False, None, ""
    try:
        p = subprocess.run(review_argv(binary, reviewer), input=prompt, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True, env=env, cwd=REPO_ROOT,
                           timeout=TIMEOUT_SECONDS)
        rc, stdout = p.returncode, p.stdout
    except subprocess.TimeoutExpired as e:
        timed_out = True
        stdout = e.stdout if isinstance(e.stdout, str) else (e.stdout or b"").decode("utf-8", "replace")
    meta, data = extract_verdict(stdout)
    if data is not None:
        with open(target, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.write("\n")
    run = {"name": "gate-t1", "pr": sel.get("pr"), "head_sha": sel.get("head_sha"), "reviewer": reviewer,
           "role": "doer", "max_turns": MAX_TURNS, "max_budget_usd": MAX_BUDGET_USD,
           "timeout_seconds": TIMEOUT_SECONDS, "exit_code": rc, "timed_out": timed_out,
           "verdict_present": data is not None, "result": meta}
    with open(run_path, "w", encoding="utf-8") as f:
        json.dump(run, f, indent=2)
        f.write("\n")
    print("gate-t1: review by %s exit=%s timed_out=%s verdict=%s" % (
        reviewer, rc, "yes" if timed_out else "no", "present" if data is not None else "MISSING"))
    return 0


# ---------------------------------------------------------------- post

def validate_verdict(data, expect, untrusted=(), root=None):
    """(ok, errors, normalized) for a gate-t1.json object. expect pins pr and head_sha."""
    c = verdict._Checker(root or REPO_ROOT, untrusted)  # the free-text rules every verdict passes
    if not isinstance(data, dict):
        return False, ["$: must be a JSON object"], None
    c.obj(data, "$", ("pr", "head_sha", "score", "reasons"))
    pr = c.integer(data.get("pr"), "pr", 1)
    if pr is not None and pr != expect.get("pr"):
        c.err("pr", "does not match the pull request under review")
    sha = data.get("head_sha")
    if not isinstance(sha, str) or sha != expect.get("head_sha"):
        c.err("head_sha", "does not match the head under review")
    score = c.integer(data.get("score"), "score", 0, MAX_SCORE)
    reasons = [c.text(r, "reasons[%d]" % i) for i, r in enumerate(c.lst(data.get("reasons"), "reasons", 1, MAX_REASONS))]
    if c.errors:
        return False, c.errors, None
    return True, [], {"pr": pr, "head_sha": sha, "score": score, "reasons": reasons}


def _load_verdict(path):
    try:
        if os.path.islink(path) or os.path.getsize(path) > MAX_VERDICT_BYTES:
            return None
        with open(path, encoding="utf-8") as f:
            return json.load(f, object_pairs_hook=_no_duplicates)
    except (OSError, ValueError, UnicodeDecodeError):
        return None


def post_result(sel, data, untrusted=()):
    """(state, description, comment body, passed, score) for the selected pull request."""
    ok, errors, norm = validate_verdict(data, {"pr": sel["pr"], "head_sha": sel["head_sha"]}, untrusted) \
        if data is not None else (False, ["file: missing or not JSON"], None)
    reviewer = sel.get("reviewer") or "?"
    head = "Reviewer: `%s` (pod head, ROLE=doer). Agent: `%s`. Lane: `%s`. Head: `%s`." % (
        reviewer, sel.get("agent") or "?", sel.get("lane") or "?", (sel.get("head_sha") or "")[:7])
    if not ok:
        desc = "no valid verdict from the gate review (fail closed)"
        body = "%s\n### gate/t1: no valid verdict\n\n%s\n\nThe review left no valid verdict (%d error(s)); " \
               "nothing merges. Actions > gate-t1 > Run workflow with this pull request number reviews it " \
               "again.\n" % (MARKER, head, len(errors))
        return "failure", with_pr(desc, sel["pr"]), body, False, None
    score = norm["score"]
    passed = score >= PASS_SCORE
    desc = ("pass %d/10 by %s" % (score, reviewer)) if passed else ("below 8: %d/10 by %s" % (score, reviewer))
    desc = with_pr(desc, sel["pr"])
    lines = [MARKER, "### gate/t1: %s (%d of 10)" % ("pass" if passed else "below 8", score), "", head, "",
             "Reasons:"]
    for i, r in enumerate(norm["reasons"], 1):
        lines.append("%d. %s" % (i, verdict.inert(r)))
    lines += ["", ("mkt-control merges this pull request when control/check and gate/t1 are both success on "
                   "this head." if passed else "Nothing merges. A new push is gated again.")]
    return ("success" if passed else "failure"), desc, "\n".join(lines) + "\n", passed, score


def cmd_post(args):
    with open(os.path.join(args.check_dir, "check.json"), encoding="utf-8") as f:
        sel = (json.load(f) or {}).get("selected") or {}
    if sel.get("mode") != "review" or not _SHA.match(str(sel.get("head_sha") or "")):
        raise Refused("refused: the check selected no review")
    untrusted = verdict.untrusted_from_bundle(os.path.join(args.check_dir, "bundle"))
    state, desc, body, passed, score = post_result(sel, _load_verdict(args.verdict), untrusted)
    os.makedirs(args.out_dir, exist_ok=True)
    with open(os.path.join(args.out_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump({"pr": sel["pr"], "head_sha": sel["head_sha"], "state": state, "description": desc,
                   "passed": passed, "score": score}, f, indent=2)
        f.write("\n")
    if args.post:
        bot = control_bot()
        if not bot:
            raise Refused("refused: MKT_CONTROL_BOT_LOGIN is not the mkt-control App's bot login")
        # The ledger line first: a result that is not in the ledger is never posted, so the
        # gate can always tell what the action's newest review said (decide, t1_merge).
        sc.append_ledger_line("controls", [sc.utc_now(), str(sel["pr"]), WORKFLOW, LEDGER_EVENT, "",
                                           record_reason(sel.get("action_id") or "?", sel["head_sha"], desc)],
                              WORKFLOW)
        github.post_status(sel["head_sha"], state, CONTEXT, desc, os.environ.get("RUN_URL") or None)
        github.upsert_comment(sel["pr"], MARKER, body, author=bot)
    _set_outputs({"passed": "true" if passed else "false", "score": "" if score is None else score})
    print("gate-t1: pr %s %s (%s)" % (sel["pr"], state, desc))
    return 0


# ---------------------------------------------------------------- t1-status (control-check)

# control-check's app-copy job posts the App's copy of control/check on every pull request into
# the default branch and into live/** (check_copy.py). The T1 copy of review finding F4 moved
# there; t1_check_status and `gate_t1.py t1-status` stay as aliases.
t1_check_status = check_copy.copy_status


def cmd_t1_status(_args):
    try:
        return check_copy.post()
    except check_copy.Refused as e:
        raise Refused(str(e))


# ---------------------------------------------------------------- CLI

def cmd_lanes(_args):
    registry = lane_registry()
    lanes = sorted(set(known_lanes(load_grants())) | set(registry))
    print(json.dumps([{"lane": lane, "slug": lane_slug(lane), "branch": LIVE_PREFIX + lane_slug(lane),
                       "registered": lane in registry, "agents": (registry.get(lane) or {}).get("agents", []),
                       "enabled": switch_name(lane, "ENABLED"), "t1": switch_name(lane, "T1")} for lane in lanes],
                     indent=2))
    return 0


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="gate_t1.py", description="The T1 gate on pull requests into live/<slug>.")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("check", help="decide which T1 pull request to review")
    p.add_argument("--pr", default=None)
    p.add_argument("--out-dir", default=CHECK_DIR)
    p.add_argument("--post", action="store_true")
    p.add_argument("--no-fetch", action="store_true")
    p.add_argument("--force", action="store_true")
    p = sub.add_parser("model", help="run the pod head on the bundle (ROLE=doer, read-only)")
    p.add_argument("--check-dir", default=CHECK_DIR)
    p.add_argument("--out-dir", default=OUT_DIR)
    p = sub.add_parser("post", help="validate the verdict and post gate/t1")
    p.add_argument("--check-dir", default=CHECK_DIR)
    p.add_argument("--verdict", default=os.path.join(OUT_DIR, VERDICT_NAME))
    p.add_argument("--out-dir", default=POST_DIR)
    p.add_argument("--post", action="store_true")
    sub.add_parser("lanes", help="print the known lanes and their switch names")
    sub.add_parser("t1-status", help="an alias of check_copy.py post (the App's copy of control/check)")
    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help(sys.stderr)
        return 2
    try:
        session_guard()
        if args.cmd == "check":
            return cmd_check(args)
        if args.cmd == "model":
            return run_model(args.check_dir, args.out_dir)
        if args.cmd == "post":
            return cmd_post(args)
        if args.cmd == "t1-status":
            return cmd_t1_status(args)
        return cmd_lanes(args)
    except Refused as e:
        sys.stderr.write("gate_t1.py: %s\n" % e)
        return 1
    except (GateError, gh.GhError, github.Refused, bundle_mod.BundleError, sc.StateError, OSError, ValueError) as e:
        sys.stderr.write("gate_t1.py: error: %s\n" % e)
        return 2


if __name__ == "__main__":
    sys.exit(main())
