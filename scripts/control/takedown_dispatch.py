#!/usr/bin/env python3
"""takedown_dispatch: run undo-<slug>.yml for each takedown row in control/state.json until the
actions ledger shows the action undone (roadmap Phase 4: "a takedown row in control/state.json
runs it for that id within 2 hours").

The heartbeat runs it in its own step after the App token step (heartbeat.py takedowns), every
run, even when the check or the control-state write failed, so a row lands as a dispatch within
about one hour and the undo within the 2-hour target. No model, no vendor call: the undo-<slug>
workflow makes the vendor call with the lane key from the Actions environment lane-<slug>.

A takedown row (control/state.json "takedowns", a list):

    {"action_id": "B-2026w43-02", "lane": "dryrun:noop", "reason": "unapproved claim C-9",
     "at": "2026-10-20T08:00:00Z", "by": "owner"}

action_id is the <id> of actions/<id>.json; lane is a lane of policy/lanes.yaml with undo: yes
(it has undo-<slug>.yml); reason is one line of at most 140 characters (PII-scanned); at is UTC; by is
`owner` or a control id. `run` sets "dispatched_at" (UTC, the newest dispatch) and "workflow"
(undo-<slug>.yml) on each row of the action id it dispatched. Two rows of one action id are one
takedown. A row is closed by its outcome, never by its dispatch: control/ledger/actions.md (the
lines of the row's lane) decides, every run.

    done        an `undone` line after the action's `shipped` line: nothing is live. Nothing to do.
    held        no `shipped` line and no open ship attempt: nothing is live, and ship.py refuses an
                action a takedown row names (rule takedown). Nothing to do.
    shut        live, and the lane switch MKT_LANE_<SLUG>_ENABLED (read from LANE_VARS, the
                repository variables as JSON) is not exactly true: the undo job would not start,
                so nothing is dispatched; the heartbeat pages "takedown blocked".
    dispatched  live, never dispatched, or dispatched 45 minutes ago or more with no undo line
                since (the run never started or was lost): POST
                repos/<repo>/actions/workflows/undo-<slug>.yml/dispatches
                {"ref": "main", "inputs": {"action_id": "<id>"}}, then one state_commit write
                marks every dispatched row.
    waiting     live and dispatched: the undo run is under way, or it ran and wrote
                undo-refused, undo-failed or undo-in-doubt (it paged; it is not sent again).
    in-doubt    a ship (started, no outcome) or an undo (undo-started, no outcome) of the action
                is open: undo-<slug> refuses until you resolve that line, so nothing is sent.
    late        live (or the ledger cannot be read) 90 minutes after `at`: the heartbeat pages
                "takedown late", whatever dispatched_at says.

The ledger cannot be read: every valid row is treated as live (dispatched when due) and the run
exits 2. Delivery is at least once: when a dispatch succeeded and the mark failed, the next run
dispatches again; undo-<slug> exits 0 for an id already undone.

Token: GH_TOKEN must be able to dispatch workflows (Actions write) and to write control-state
(Contents write, ruleset bypass): the mkt-control App token, with the App's Actions permission
set to Read and write (runbooks/takedown-undo.md).

CLI (prints one JSON object; exit 0 done, 1 refused, 2 when a dispatch or the mark failed, a row
is invalid, a lane is shut for a live action or the ledger cannot be read, so the heartbeat step
shows red):

    takedown_dispatch.py run [--dry-run] [--workflow heartbeat] [--now ISO]
    takedown_dispatch.py add --action-id ID --lane LANE --reason TEXT [--by owner|<control id>]
                             [--workflow owner|heartbeat|...]
    takedown_dispatch.py pending                 reads only; prints the rows and their state

`add` appends one row (the same action id twice is one row) through state_commit.py; the owner
runs it with --workflow owner, a workflow with its own name. Both refuse inside a Claude Code
session (ROLE, CLAUDE_CODE_REMOTE or CLAUDECODE set).
"""

import datetime
import json
import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import REPO_ROOT, WORKFLOWS  # noqa: E402
from control import gate_t1, gh, ship  # noqa: E402
from control import state_commit as sc  # noqa: E402
from lib import pii, spec  # noqa: E402

__all__ = ["UNDO_INPUT", "LATE_MINUTES", "REDISPATCH_MINUTES", "undo_workflow", "check_row", "pending_rows",
           "takedown_state", "mark_dispatched", "add_row", "run", "main"]

UNDO_INPUT = "action_id"
DISPATCH_REF = "main"
# A live action whose takedown row is this old without an `undone` line pages "takedown late":
# 30 minutes before the 2-hour target.
LATE_MINUTES = 90
# A dispatch that left no undo line in the ledger after this long is sent again (the run never
# started, or GitHub lost it). An hourly heartbeat sends at most one per run.
REDISPATCH_MINUTES = 45
UNDO_EVENTS = ("undo-started", "undo-refused", "undone", "undo-failed", "undo-in-doubt")
MAX_REASON = 140
_ACTION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
_AT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z")


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_at(value):
    try:
        return datetime.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
    except (TypeError, ValueError):
        return None


def undo_workflow(lane):
    return "undo-%s.yml" % gate_t1.lane_slug(lane)


def check_row(row, lanes, root=None):
    """None when the row is a valid takedown row, else a short reason (ids only)."""
    root = root or REPO_ROOT
    if not isinstance(row, dict):
        return "not an object"
    if not _ACTION_ID.match(str(row.get("action_id") or "")):
        return "action_id is not an id"
    if row.get("lane") not in lanes:
        return "lane has no undo workflow (policy/lanes.yaml, undo: yes)"
    reason = row.get("reason")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > MAX_REASON or "\n" in reason:
        return "reason must be one line of 1 to %d characters" % MAX_REASON
    if pii.scan(reason):
        return "reason fails the PII scan"
    if not _AT.match(str(row.get("at") or "")):
        return "at must be YYYY-MM-DDTHH:MM:SSZ"
    by = row.get("by", "owner")
    if by != "owner" and by not in spec.control_ids(root):
        return "by must be owner or a control id"
    if "dispatched_at" in row and not _AT.match(str(row.get("dispatched_at") or "")):
        return "dispatched_at must be YYYY-MM-DDTHH:MM:SSZ"
    return None


def pending_rows(state, lanes, root=None):
    """(rows, invalid): the first valid row of each action id, in file order, and
    [{"index", "why"}] for rows that cannot be dispatched. Every row stays a takedown until the
    ledger shows its action undone (takedown_state)."""
    rows = (state or {}).get("takedowns") or []
    out, invalid, seen = [], [], set()
    for i, row in enumerate(rows):
        why = check_row(row, lanes, root)
        if why:
            invalid.append({"index": i, "why": why})
            continue
        aid = row["action_id"]
        if aid in seen:
            continue
        seen.add(aid)
        out.append(row)
    return out, invalid


def _newest_dispatch(state, action_id):
    times = [_parse_at(r.get("dispatched_at")) for r in (state or {}).get("takedowns") or []
             if isinstance(r, dict) and r.get("action_id") == action_id and r.get("dispatched_at")]
    times = [x for x in times if x is not None]
    return max(times) if times else None


def takedown_state(row, ledger_rows, dispatched_at, now):
    """done | held | in-doubt | live | waiting | unknown for one takedown row, from the lines of its
    lane in control/ledger/actions.md (ship.action_state). unknown: the ledger cannot be read."""
    if ledger_rows is None:
        return "unknown"
    lines = [r for r in ledger_rows if r["lane"] == row["lane"] and r["action id"] == row["action_id"]]
    st = ship.action_state(lines, row["action_id"])
    if st["undone"]:
        return "done"
    if st["shipped"] is None and not st["ship_open"]:
        return "held"
    if st["shipped"] is None or st["undo_open"]:
        # A ship or an undo started and has no outcome line: undo-<slug> refuses until you
        # resolve that line by hand, so nothing is dispatched.
        return "in-doubt"
    if dispatched_at is not None:
        ran = any(r["event"] in UNDO_EVENTS and (ship.parse_time(r["time"]) or dispatched_at) >= dispatched_at
                  for r in lines)
        if ran or (now - dispatched_at).total_seconds() < REDISPATCH_MINUTES * 60:
            return "waiting"
    return "live"


def mark_dispatched(done, at):
    """A state_commit fn: set dispatched_at (the newest dispatch) and workflow on every row of
    each dispatched id."""
    def fn(state):
        for row in state.get("takedowns") or []:
            if isinstance(row, dict) and row.get("action_id") in done:
                row["dispatched_at"] = at
                row["workflow"] = done[row["action_id"]]
        return state
    return fn


def _lanes():
    """The lanes a takedown can name: the lanes of policy/lanes.yaml with undo: yes."""
    return sorted(lane for lane, r in gate_t1.lane_registry().items() if r["undo"])


def _read_state():
    text, _sha = sc.read(sc.STATE_PATH)
    if text is None:
        raise sc.Missing("control/state.json does not exist on control-state")
    try:
        state = json.loads(text)
    except ValueError:
        raise sc.StateError("control/state.json is not JSON")
    if not isinstance(state, dict) or not isinstance(state.get("takedowns", []), list):
        raise sc.StateError("control/state.json has no takedowns list")
    return state


def _lane_vars(environ=None):
    env = os.environ if environ is None else environ
    return env.get("LANE_VARS", "")


def run(dry_run=False, workflow="heartbeat", now=None, lanes=None, lane_vars=None):
    """Dispatch each live takedown whose lane is open, then mark them. Returns (result, exit code)."""
    now = now or utc_now()
    lanes = lanes if lanes is not None else _lanes()
    lane_vars = _lane_vars() if lane_vars is None else lane_vars
    state = _read_state()
    rows, invalid = pending_rows(state, lanes)
    ledger_rows = ship.read_ledger() if rows else []
    out = {"dispatched": [], "done": [], "held": [], "waiting": [], "in_doubt": [], "shut": [], "failed": [],
           "invalid": invalid, "late": [], "dry_run": bool(dry_run), "marked": False, "ledger": ledger_rows is not None}
    done = {}
    for row in rows:
        aid, wf = row["action_id"], undo_workflow(row["lane"])
        st = takedown_state(row, ledger_rows, _newest_dispatch(state, aid), now)
        if st in ("done", "held"):
            out[st].append(aid)
            continue
        at = _parse_at(row["at"])
        if at is not None and (now - at).total_seconds() > LATE_MINUTES * 60:
            out["late"].append({"action_id": aid, "lane": row["lane"], "at": row["at"],
                                "minutes": int((now - at).total_seconds() // 60), "state": st})
        if not gate_t1.switches(row["lane"], lane_vars)["enabled"]:
            # undo-<slug> starts nothing while its lane is shut: a dispatch would be lost.
            out["shut"].append({"action_id": aid, "lane": row["lane"], "at": row["at"],
                                "switch": gate_t1.switch_name(row["lane"], "ENABLED")})
            continue
        if st in ("waiting", "in-doubt"):
            out[st.replace("-", "_")].append(aid)
            continue
        if dry_run:
            out["dispatched"].append(aid)
            continue
        try:
            gh.post(gh.repo_path("actions/workflows/%s/dispatches" % wf),
                    {"ref": DISPATCH_REF, "inputs": {UNDO_INPUT: aid}}, retries=2)
        except gh.GhError as e:
            out["failed"].append({"action_id": aid, "workflow": wf, "status": e.status})
            continue
        done[aid] = wf
        out["dispatched"].append(aid)
    if done:
        try:
            sc.update_state_json(mark_dispatched(done, _iso(now)), workflow,
                                 "takedowns dispatched %d" % len(done))
            out["marked"] = True
        except (sc.StateError, gh.GhError) as e:
            out["mark_error"] = e.__class__.__name__
    bad = out["failed"] or out["invalid"] or out["shut"] or not out["ledger"] or (done and not out["marked"])
    return out, (2 if bad else 0)


def add_row(action_id, lane, reason, by, workflow, at=None, lanes=None):
    """Append one takedown row through state_commit (the same action id twice is one row)."""
    lanes = lanes if lanes is not None else _lanes()
    row = {"action_id": action_id, "lane": lane, "reason": " ".join(str(reason or "").split()),
           "at": at or _iso(utc_now()), "by": by}
    why = check_row(row, lanes)
    if why:
        raise sc.Refused(why)

    def fn(state):
        rows = state.setdefault("takedowns", [])
        if not any(isinstance(r, dict) and r.get("action_id") == action_id for r in rows):
            rows.append(row)
        return state
    return sc.update_state_json(fn, workflow, "takedown %s" % action_id)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="takedown_dispatch.py", description="Dispatch undo-<slug> for takedowns.")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("run", help="dispatch every pending takedown, then mark it")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--workflow", default="heartbeat", choices=WORKFLOWS + ("owner",))
    p.add_argument("--now", default=None, help="UTC time YYYY-MM-DDTHH:MM:SSZ (tests)")
    sub.add_parser("pending", help="print the takedown rows and their state")
    p = sub.add_parser("add", help="add one takedown row")
    p.add_argument("--action-id", required=True)
    p.add_argument("--lane", required=True)
    p.add_argument("--reason", required=True)
    p.add_argument("--by", default="owner")
    p.add_argument("--workflow", default="owner", choices=WORKFLOWS + ("owner",))
    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help(sys.stderr)
        return 2
    try:
        gate_t1.session_guard()
        if args.cmd == "run":
            now = _parse_at(args.now) if args.now else None
            if args.now and now is None:
                raise sc.Refused("--now must be YYYY-MM-DDTHH:MM:SSZ")
            res, code = run(args.dry_run, args.workflow, now)
            sys.stdout.write(json.dumps(res) + "\n")
            return code
        if args.cmd == "pending":
            state = _read_state()
            rows, invalid = pending_rows(state, _lanes())
            ledger_rows = ship.read_ledger()
            now = utc_now()
            sys.stdout.write(json.dumps({"rows": [{"action_id": r["action_id"], "lane": r["lane"], "state": takedown_state(
                r, ledger_rows, _newest_dispatch(state, r["action_id"]), now)} for r in rows],
                "invalid": invalid}) + "\n")
            return 2 if invalid else 0
        res = add_row(args.action_id, args.lane, args.reason, args.by, args.workflow)
        sys.stdout.write(json.dumps(res) + "\n")
        return 0
    except (gate_t1.Refused, sc.Refused) as e:
        sys.stderr.write("takedown_dispatch.py: refused: %s\n" % e)
        return 1
    except (sc.StateError, gh.GhError, gate_t1.GateError, OSError) as e:
        sys.stderr.write("takedown_dispatch.py: error: %s\n" % e)
        return 2


if __name__ == "__main__":
    sys.exit(main())
