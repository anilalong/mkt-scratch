#!/usr/bin/env python3
"""The only writer of the control-state branch (docs/CONTRACTS.md sections 7 and 16.7).

    from control import state_commit as sc
    sc.update("control/state.json", fn, "heartbeat: runs 2026-10-20")
    sc.append_ledger_line("controls", [time, "12", "claims_fact_checker", "block", "", "C-7 not on sheet"],
                          workflow="control-check")
    sc.set_trust_level("content_writer", "L0", workflow="control-sweep", only_if_current="L1")
    sc.add_kill_row("agent", "content_writer", "", "planted claim", workflow="kill")
    sc.clear_kill_rows(workflow="kill", scope="agent", target="content_writer")
    sc.update_state_json(lambda s: dict(s, pause_72h=True), workflow="heartbeat", summary="pause_72h on")

update(path, fn, message) reads the file through the contents API (?ref=control-state),
applies fn(text) -> text, and writes it back with a PUT that carries the file's blob sha as
the precondition. On a 409 or 422 (another writer got there first), or a 5xx or lost
response on the PUT, it re-reads the file and applies fn again, up to 5 retries. fn must be
pure and idempotent: the helpers below return the text unchanged when their change is
already there, so a retried write never doubles a row. A missing file is created only with
allow_create=True (fn then gets ""). Text that fn returns unchanged is not written.

Commit messages start with the workflow name (`control-check`, `control-premortem`,
`control-sweep`, `scorecard`, `trust`, `heartbeat`, `kill`) or `owner`, then a colon. They
hold ids and levels only, never free text.

The pure text functions (ledger_append, trust_set_level, kill_add_row, kill_clear_rows,
state_json_update) do the edits and can be tested without GitHub. Each re-parses its
output and refuses (Refused) anything that would not round-trip.

CLI (prints a JSON result; exit 0 written or already so, 1 refused, 2 error):

    state_commit.py read <path>
    state_commit.py ledger <controls|actions> --workflow W -- <column>...
    state_commit.py trust <agent> <L0-L3> --workflow W [--only-if-current L1]
    state_commit.py kill-add --scope S [--target T] [--agents a,b] --reason R --workflow W [--by B]
    state_commit.py kill-clear --workflow W (--scope S [--target T] | --all)
    state_commit.py state-set <key> <json value> --workflow W
    state_commit.py state-merge <json file> --workflow W
    common options: --branch (default control-state), --repo owner/repo
"""

import base64
import copy
import datetime
import json
import os
import random
import re
import sys
import time
from urllib.parse import quote

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import REPO_ROOT, WORKFLOWS  # noqa: E402
from control import gh  # noqa: E402
from lib import killswitch, miniyaml, pii, spec  # noqa: E402

__all__ = [
    "BRANCH", "MAX_RETRIES", "LEDGERS", "TRUST_PATH", "KILL_PATH", "STATE_PATH", "LEVELS",
    "StateError", "Refused", "Missing", "Conflict",
    "check_message", "read", "update",
    "ledger_append", "trust_set_level", "kill_add_row", "kill_clear_rows", "state_json_update",
    "append_ledger_line", "set_trust_level", "add_kill_row", "clear_kill_rows", "update_state_json",
    "utc_now",
]

BRANCH = "control-state"
MAX_RETRIES = 5
TRUST_PATH = "control/trust.yaml"
KILL_PATH = "control/kill.yaml"
STATE_PATH = "control/state.json"
LEDGERS = {
    "controls": "control/ledger/controls.md",
    "actions": "control/ledger/actions.md",
}
LEVELS = ("L0", "L1", "L2", "L3")
STATE_KEYS = (("freezes", list), ("takedowns", list), ("pause_72h", bool),
              ("last_owner_action", str), ("runs", dict))
# Optional keys: absent in older files and in the seed. sweep is control-sweep's scan watermark
# ({"main_sha": <40 hex>, "scanned_at": <ISO time>}), written by sweep_apply.py. guardrail_state
# is the numeric guardrails' edge state ({<mode>: {<row>/<scope>: {...}}}), written only by the
# heartbeat's apply step (heartbeat.py, guardrails_eval.apply_changes; CONTRACTS.md section 24).
OPTIONAL_STATE_KEYS = (("sweep", dict), ("guardrail_state", dict))
DEFAULT_STATE = {"freezes": [], "takedowns": [], "pause_72h": False, "last_owner_action": "", "runs": {}}
MAX_CELL = 300
MAX_REASON = 140

_MESSAGE = re.compile(r"^(%s): \S" % "|".join(re.escape(w) for w in WORKFLOWS + ("owner",)))
_SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}\Z")
_AT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z")
_PATH = re.compile(r"^control/[A-Za-z0-9_./-]+\Z")
_SEPARATOR = re.compile(r"^\|(\s*:?-{3,}:?\s*\|)+\s*$")


class StateError(Exception):
    """The write could not be done (GitHub error, bad file). CLI exit 2."""


class Refused(StateError):
    """The change breaks a rule (unknown agent, PII, bad format). Nothing is written. CLI exit 1."""


class Missing(StateError):
    """The file does not exist on the branch and allow_create was not given."""


class Conflict(StateError):
    """Every retry met a conflicting write."""


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _one_line(value):
    return " ".join(str(value).split())


def check_message(message):
    """Raise Refused unless the message starts with '<workflow>: ' and holds no PII."""
    if not isinstance(message, str) or not _MESSAGE.match(message):
        raise Refused("the commit message must start with a workflow name (%s) or 'owner', then ': '"
                      % ", ".join(WORKFLOWS))
    if len(message.split("\n", 1)[0]) > 200:
        raise Refused("the commit message's first line is longer than 200 characters")
    if pii.scan(message):
        raise Refused("the commit message fails the PII scan")


def _check_path(path):
    if not isinstance(path, str) or not _PATH.match(path) or ".." in path.split("/"):
        raise Refused("only files under control/ are written on control-state")


def _contents_path(path, slug):
    return gh.repo_path("contents/" + quote(path, safe="/"), slug)


def _decode(b64, path):
    try:
        raw = base64.b64decode(b64 or "")
        return raw.decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        raise StateError("%s on control-state is not UTF-8 text" % path)


def read(path, branch=BRANCH, slug=None):
    """Return (text, blob_sha) of a file on the branch, or (None, None) when it does not exist."""
    _check_path(path)
    try:
        data = gh.get(_contents_path(path, slug), params={"ref": branch})
    except gh.GhError as e:
        if e.status == 404:
            return None, None
        raise StateError(str(e))
    if not isinstance(data, dict) or data.get("type") != "file" or not data.get("sha"):
        raise StateError("%s on %s is not a file" % (path, branch))
    sha = data["sha"]
    if data.get("encoding") == "base64" and (data.get("content") or not data.get("size")):
        return _decode(data.get("content"), path), sha
    # Files over 1 MB come back with encoding "none": read the blob instead.
    try:
        blob = gh.get(gh.repo_path("git/blobs/" + sha, slug))
    except gh.GhError as e:
        raise StateError(str(e))
    if not isinstance(blob, dict) or blob.get("encoding") != "base64":
        raise StateError("%s on %s could not be read as a blob" % (path, branch))
    return _decode(blob.get("content"), path), sha


def _backoff(attempt):
    raw = os.environ.get("MKT_GH_BACKOFF_SECONDS", "")
    try:
        base = float(raw) if raw.strip() else 1.0
    except ValueError:
        base = 1.0
    delay = min(30.0, base * (2 ** attempt)) * (0.5 + random.random())
    if delay > 0:
        time.sleep(delay)


def update(path, fn, message, branch=BRANCH, allow_create=False, slug=None, retries=MAX_RETRIES):
    """Read, transform and write one file on control-state with a sha precondition.

    Returns {"path", "branch", "changed", "commit", "content_sha", "attempts"}. Raises
    Refused (from fn or the message check), Missing, Conflict or StateError.
    """
    _check_path(path)
    check_message(message)
    attempt = 0
    while True:
        text, sha = read(path, branch, slug)
        if text is None and not allow_create:
            raise Missing("%s does not exist on %s" % (path, branch))
        new = fn(text if text is not None else "")
        if not isinstance(new, str):
            raise StateError("the update function must return text")
        if text is not None and new == text:
            return {"path": path, "branch": branch, "changed": False, "commit": None,
                    "content_sha": sha, "attempts": attempt + 1}
        body = {"message": message, "branch": branch,
                "content": base64.b64encode(new.encode("utf-8")).decode("ascii")}
        if sha:
            body["sha"] = sha
        try:
            resp = gh.put(_contents_path(path, slug), body, retries=0)
        except gh.GhError as e:
            lost = e.status is None and "timed out" in (e.message or "")
            again = e.conflict or lost or (e.status is not None and e.status >= 500)
            if not again:
                raise StateError(str(e))
            if attempt >= retries:
                raise Conflict("%s: still conflicting after %d retries (%s)" % (path, retries, e))
            _backoff(attempt)
            attempt += 1
            continue
        resp = resp if isinstance(resp, dict) else {}
        return {"path": path, "branch": branch, "changed": True,
                "commit": (resp.get("commit") or {}).get("sha"),
                "content_sha": (resp.get("content") or {}).get("sha"),
                "attempts": attempt + 1}


# ---------------------------------------------------------------- ledgers

def _cell(value, n, ids=()):
    s = _one_line(value).replace("|", "/")
    if len(s) > MAX_CELL:
        raise Refused("column %d is longer than %d characters" % (n, MAX_CELL))
    if pii.scan(s, ids):
        raise Refused("column %d fails the PII scan" % n)
    return s


def ledger_append(text, columns, ids=()):
    """Append one row to the markdown table that ends the file. Unchanged when the row exists.
    ids: vendor ids the writer validated and names verbatim (pii.scan skips them); the scan
    covers the new row only, so a later line of another writer never rescans them."""
    lines = text.split("\n")
    header = None
    for i in range(len(lines) - 1):
        if lines[i].strip().startswith("|") and _SEPARATOR.match(lines[i + 1].strip()):
            header = i
            break
    if header is None:
        raise Refused("the ledger has no table")
    for line in lines[header + 2:]:
        if line.strip() and not line.strip().startswith("|"):
            raise Refused("the ledger table is not at the end of the file")
    ncols = len(lines[header].strip().strip("|").split("|"))
    columns = list(columns)
    if len(columns) != ncols:
        raise Refused("the ledger table has %d columns, got %d" % (ncols, len(columns)))
    row = "| " + " | ".join(_cell(c, n, ids) for n, c in enumerate(columns, 1)) + " |"
    if any(line.strip() == row for line in lines[header + 2:]):
        return text
    if text and not text.endswith("\n"):
        text += "\n"
    return text + row + "\n"


# ---------------------------------------------------------------- trust

def _item_ranges(lines):
    """(start, end) line ranges of the list items under the top-level 'agents:' key."""
    ranges = []
    start = None
    in_agents = False
    for i, line in enumerate(lines):
        st = line.strip()
        if not st or st.startswith("#"):
            continue
        if not line[:1].isspace() and not st.startswith("-"):
            if start is not None:
                ranges.append((start, i))
                start = None
            in_agents = st.startswith("agents:")
            continue
        if in_agents and re.match(r"^\s*- ", line):
            if start is not None:
                ranges.append((start, i))
            start = i
    if start is not None:
        ranges.append((start, len(lines)))
    return ranges


def trust_set_level(text, agent, level, only_if_current=None, root=None):
    """Set one doer's level in control/trust.yaml. Unchanged when it already has that level."""
    root = root or REPO_ROOT
    if level not in LEVELS:
        raise Refused("the level must be one of %s" % ", ".join(LEVELS))
    if only_if_current is not None and only_if_current not in LEVELS:
        raise Refused("only_if_current must be one of %s" % ", ".join(LEVELS))
    if agent not in spec.agent_ids(root):
        raise Refused("not an agent in design/spec.json")
    if agent in spec.control_ids(root):
        raise Refused("controls stay at L3 in their lanes; only the owner changes them")
    try:
        before = miniyaml.loads(text)
    except miniyaml.MiniYamlError as e:
        raise Refused("control/trust.yaml does not parse: %s" % e)
    rows = before.get("agents")
    if not isinstance(rows, list):
        raise Refused("control/trust.yaml has no agents list")
    match = [r for r in rows if isinstance(r, dict) and r.get("id") == agent]
    if len(match) != 1:
        raise Refused("control/trust.yaml has %d rows for %s" % (len(match), agent))
    current = match[0].get("level", "")
    if only_if_current is not None and current != only_if_current:
        raise Refused("%s is at %s, not %s" % (agent, current or "no level", only_if_current))
    if current == level:
        return text
    lines = text.split("\n")
    done = False
    for start, end in _item_ranges(lines):
        ids = [miniyaml.loads(re.sub(r"^\s*(?:- )?", "", lines[j]))["id"] for j in range(start, end)
               if re.match(r"^\s*(?:- )?id:", lines[j])]
        if ids != [agent]:
            continue
        for j in range(start, end):
            m = re.match(r"^(\s*(?:- )?)level:", lines[j])
            if m:
                lines[j] = m.group(1) + "level: " + level
                done = True
                break
        break
    if not done:
        raise Refused("control/trust.yaml has no level line for %s" % agent)
    new = "\n".join(lines)
    expect = dict(before)
    expect["agents"] = [dict(r, level=level) if isinstance(r, dict) and r.get("id") == agent else r
                        for r in rows]
    try:
        after = miniyaml.loads(new)
    except miniyaml.MiniYamlError:
        after = None
    if after != expect:
        raise StateError("internal check failed: the trust edit changed more than one level")
    return new


# ---------------------------------------------------------------- kill

def _split_header(text):
    """(leading comment and blank lines, rest)."""
    lines = text.split("\n")
    i = 0
    while i < len(lines) and (not lines[i].strip() or lines[i].lstrip().startswith("#")):
        i += 1
    return "\n".join(lines[:i]), "\n".join(lines[i:])


def _kill_doc(text):
    try:
        killswitch.parse(text)
        data = miniyaml.loads(text)
    except (killswitch.KillUnreadable, miniyaml.MiniYamlError) as e:
        raise Refused("control/kill.yaml does not parse (%s); fix it by hand" % e)
    if data == {}:
        data = {"rows": []}
    return data


def _render_kill(text, data):
    header, _rest = _split_header(text)
    body = miniyaml.dumps(data)
    out = (header.rstrip("\n") + "\n" + body) if header.strip() else body
    try:
        killswitch.parse(out)
    except killswitch.KillUnreadable as e:
        raise StateError("internal check failed: the new kill.yaml does not parse (%s)" % e)
    return out


def _agent_list(agents, root):
    if isinstance(agents, (list, tuple)):
        items = [str(a).strip() for a in agents]
    else:
        items = [a.strip() for a in str(agents or "").split(",")]
    items = [a for a in items if a]
    known = set(spec.agent_ids(root))
    if any(a not in known for a in items):
        raise Refused("agents holds an id that is not in design/spec.json")
    return items


def kill_add_row(text, scope, target="", agents="", reason="", by="", at=None, root=None):
    """Add one kill row (CONTRACTS section 7). Unchanged when the same scope, target and agents exist."""
    root = root or REPO_ROOT
    if scope not in killswitch.SCOPES:
        raise Refused("scope must be one of %s" % ", ".join(killswitch.SCOPES))
    target = (target or "").strip()
    if scope == "all" and target:
        raise Refused("an 'all' row has no target")
    if scope == "agent" and target not in spec.agent_ids(root):
        raise Refused("an 'agent' row needs an agent id from design/spec.json as target")
    if scope == "pod" and target not in [p["id"] for p in spec.load_spec(root)["pods"]]:
        raise Refused("a 'pod' row needs a pod id from design/spec.json as target")
    if scope in ("lane", "channel") and target and not _SLUG.match(target):
        raise Refused("a lane or channel target is a lowercase slug")
    agent_list = _agent_list(agents, root)
    if agent_list and scope not in ("lane", "channel"):
        raise Refused("only lane and channel rows carry agents")
    reason = _one_line(reason)
    if not reason:
        raise Refused("a kill row needs a reason")
    if len(reason) > MAX_REASON:
        raise Refused("the reason is longer than %d characters" % MAX_REASON)
    if pii.scan(reason):
        raise Refused("the reason fails the PII scan")
    if by not in WORKFLOWS + ("owner",):
        raise Refused("by must be a workflow name or 'owner'")
    at = at or utc_now()
    if not _AT.match(at):
        raise Refused("at must be YYYY-MM-DDTHH:MM:SSZ (UTC)")
    data = _kill_doc(text)
    rows = data.get("rows") or []
    joined = ",".join(agent_list)
    for r in rows:
        if (r.get("scope"), (r.get("target") or "").strip(),
                ",".join(a.strip() for a in (r.get("agents") or "").split(",") if a.strip())) == \
                (scope, target, joined):
            return text
    row = {"scope": scope, "target": target, "agents": joined, "reason": reason, "by": by, "at": at}
    data = dict(data)
    data["rows"] = list(rows) + [row]
    out = _render_kill(text, data)
    if len(killswitch.parse(out)) != len(rows) + 1:
        raise StateError("internal check failed: the kill row was not added")
    return out


def kill_clear_rows(text, scope=None, target="", everything=False):
    """Remove the rows with this scope and target, or every row. Unchanged when none match."""
    data = _kill_doc(text)
    rows = data.get("rows") or []
    if everything:
        keep = []
    else:
        if scope not in killswitch.SCOPES:
            raise Refused("scope must be one of %s (or clear everything)" % ", ".join(killswitch.SCOPES))
        target = (target or "").strip()
        keep = [r for r in rows if not (r.get("scope") == scope and (r.get("target") or "").strip() == target)]
    if len(keep) == len(rows):
        return text
    data = dict(data)
    data["rows"] = keep
    return _render_kill(text, data)


# ---------------------------------------------------------------- state.json

def _check_state(data):
    if not isinstance(data, dict):
        raise Refused("control/state.json must hold a JSON object")
    allowed = dict(STATE_KEYS + OPTIONAL_STATE_KEYS)
    extra = [k for k in data if k not in allowed]
    if extra:
        raise Refused("control/state.json may hold only %s" % ", ".join(allowed))
    for key, kind in STATE_KEYS:
        if key not in data:
            raise Refused("control/state.json lacks %s" % key)
    for key, kind in STATE_KEYS + OPTIONAL_STATE_KEYS:
        if key in data and not isinstance(data[key], kind):
            raise Refused("control/state.json %s must be a %s" % (key, kind.__name__))


def state_json_update(text, fn):
    """Apply fn(dict) -> dict (or mutate and return None) to control/state.json text."""
    if text.strip():
        try:
            before = json.loads(text)
        except ValueError:
            raise Refused("control/state.json is not JSON")
    else:
        before = copy.deepcopy(DEFAULT_STATE)
    work = copy.deepcopy(before)
    after = fn(work)
    if after is None:
        after = work
    _check_state(after)
    out = json.dumps(after, indent=2, ensure_ascii=False) + "\n"
    if pii.scan(out):
        raise Refused("the new control/state.json fails the PII scan")
    if text.strip() and after == before:
        return text
    return out


# ---------------------------------------------------------------- helpers that write

def _ledger_path(ledger):
    if ledger in LEDGERS:
        return LEDGERS[ledger]
    if ledger in LEDGERS.values():
        return ledger
    raise Refused("unknown ledger; one of %s" % ", ".join(sorted(LEDGERS)))


def append_ledger_line(ledger, columns, workflow, branch=BRANCH, slug=None, ids=()):
    """Append one row to control/ledger/<ledger>.md ('controls' or 'actions'). ids: see ledger_append."""
    path = _ledger_path(ledger)
    columns = list(columns)
    ids = tuple(ids)
    msg = "%s: ledger %s, one line" % (workflow, os.path.basename(path)[:-3])
    return update(path, lambda t: ledger_append(t, columns, ids), msg, branch=branch, slug=slug)


def set_trust_level(agent, level, workflow, only_if_current=None, branch=BRANCH, slug=None, root=None):
    """Set a doer's level in control/trust.yaml. Refuses unknown agents and controls."""
    msg = "%s: trust %s %s" % (workflow, agent if re.match(r"^[a-z0-9_]{1,64}\Z", str(agent)) else "?", level)
    return update(TRUST_PATH, lambda t: trust_set_level(t, agent, level, only_if_current, root),
                  msg, branch=branch, slug=slug)


def add_kill_row(scope, target, agents, reason, workflow, by=None, at=None, branch=BRANCH, slug=None,
                 root=None):
    """Add a kill row with by = the workflow name (or 'owner')."""
    by = by or workflow
    at = at or utc_now()
    label = target if _SLUG.match(target or "") else ""
    msg = ("%s: kill add %s %s" % (workflow, scope, label)).rstrip()
    return update(KILL_PATH, lambda t: kill_add_row(t, scope, target, agents, reason, by, at, root),
                  msg, branch=branch, slug=slug)


def clear_kill_rows(workflow, scope=None, target="", everything=False, branch=BRANCH, slug=None):
    """Remove kill rows by scope and target, or all of them."""
    label = "all rows" if everything else ("%s %s" % (scope, target if _SLUG.match(target or "") else "")).rstrip()
    msg = "%s: kill clear %s" % (workflow, label)
    return update(KILL_PATH, lambda t: kill_clear_rows(t, scope, target, everything),
                  msg, branch=branch, slug=slug)


def update_state_json(fn, workflow, summary="update", branch=BRANCH, slug=None):
    """Apply fn to control/state.json. summary is a few plain words for the commit message."""
    msg = "%s: state.json %s" % (workflow, _one_line(summary)[:80] or "update")
    return update(STATE_PATH, lambda t: state_json_update(t, fn), msg, branch=branch, slug=slug)


# ---------------------------------------------------------------- CLI

def _merge(patch):
    def fn(state):
        for k, v in patch.items():
            if k == "runs" and isinstance(v, dict) and isinstance(state.get("runs"), dict):
                state["runs"].update(v)
            else:
                state[k] = v
        return state
    return fn


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="state_commit.py", description="Write control-state files.")
    sub = ap.add_subparsers(dest="cmd")

    def common(p, workflow=True):
        p.add_argument("--branch", default=BRANCH)
        p.add_argument("--repo", default=None, help="owner/repo (default: GITHUB_REPOSITORY)")
        if workflow:
            p.add_argument("--workflow", required=True, choices=WORKFLOWS + ("owner",))

    p = sub.add_parser("read", help="print a control-state file")
    p.add_argument("path")
    common(p, workflow=False)

    p = sub.add_parser("ledger", help="append one row to a control ledger")
    p.add_argument("ledger", choices=sorted(LEDGERS))
    p.add_argument("columns", nargs="+")
    common(p)

    p = sub.add_parser("trust", help="set a doer's trust level")
    p.add_argument("agent")
    p.add_argument("level", choices=LEVELS)
    p.add_argument("--only-if-current", choices=LEVELS)
    common(p)

    p = sub.add_parser("kill-add", help="add a kill row")
    p.add_argument("--scope", required=True, choices=killswitch.SCOPES)
    p.add_argument("--target", default="")
    p.add_argument("--agents", default="")
    p.add_argument("--reason", required=True)
    p.add_argument("--by", default=None)
    common(p)

    p = sub.add_parser("kill-clear", help="remove kill rows")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--scope", choices=killswitch.SCOPES)
    g.add_argument("--all", action="store_true")
    p.add_argument("--target", default="")
    common(p)

    p = sub.add_parser("state-set", help="set one top-level key of control/state.json")
    p.add_argument("key", choices=[k for k, _ in STATE_KEYS])
    p.add_argument("value", help="a JSON value")
    common(p)

    p = sub.add_parser("state-merge", help="merge a JSON object into control/state.json")
    p.add_argument("file")
    common(p)

    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help(sys.stderr)
        return 2
    try:
        if args.cmd == "read":
            text, _sha = read(args.path, args.branch, args.repo)
            if text is None:
                raise Missing("%s does not exist on %s" % (args.path, args.branch))
            sys.stdout.write(text)
            return 0
        if args.cmd == "ledger":
            res = append_ledger_line(args.ledger, args.columns, args.workflow, args.branch, args.repo)
        elif args.cmd == "trust":
            res = set_trust_level(args.agent, args.level, args.workflow, args.only_if_current,
                                  args.branch, args.repo)
        elif args.cmd == "kill-add":
            res = add_kill_row(args.scope, args.target, args.agents, args.reason, args.workflow,
                               by=args.by, branch=args.branch, slug=args.repo)
        elif args.cmd == "kill-clear":
            res = clear_kill_rows(args.workflow, args.scope, args.target, args.all, args.branch, args.repo)
        elif args.cmd == "state-set":
            try:
                value = json.loads(args.value)
            except ValueError:
                raise Refused("the value is not JSON")
            res = update_state_json(_merge({args.key: value}) if args.key != "runs" else
                                    (lambda s: dict(s, runs=value)), args.workflow,
                                    "set " + args.key, args.branch, args.repo)
        else:
            try:
                with open(args.file, encoding="utf-8") as f:
                    patch = json.load(f)
            except (OSError, ValueError):
                raise Refused("the merge file is not a readable JSON object")
            if not isinstance(patch, dict):
                raise Refused("the merge file is not a JSON object")
            res = update_state_json(_merge(patch), args.workflow,
                                    "merge " + ",".join(sorted(k for k in patch if re.match(r"^[a-z_0-9]+\Z", k))),
                                    args.branch, args.repo)
    except Refused as e:
        sys.stderr.write("state_commit.py: refused: %s\n" % e)
        return 1
    except (StateError, gh.GhError) as e:
        sys.stderr.write("state_commit.py: error: %s\n" % e)
        return 2
    sys.stdout.write(json.dumps(res) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
