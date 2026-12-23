#!/usr/bin/env python3
"""ship-<slug>, job ship: run the live actions that an owner-approved merge added (roadmap Phase 4,
"Work: the T2 lane"; docs/CONTRACTS.md section 22).

No model. The job checks out main (the code that runs is main's), mints the mkt-control App token
(GH_TOKEN) and runs:

    python3 scripts/control/ship.py --lane dryrun:noop --out .mkt/ship

Inputs from the job's env (data, never code): PUSH_SHA (github.event.after), PUSH_REF (github.ref),
MKT_OWNER_LOGIN, the lane's switch variables and its key variable (names in policy/lanes.yaml).

What it does, for the pushed commit only:

1. The files: actions/<name>.json files ADDED by the commit against its first parent
   (`git diff-tree --no-commit-id -r --no-renames --diff-filter=A`). A changed or removed file is
   never read, so a revert push ships nothing. A file whose lane is another registered lane is
   that lane's business and is skipped without a page.
2. For each file of this lane, every check below; the first that fails refuses the file, writes a
   `refused: <rule>` line (when the file names a valid action id) and opens one `page` issue:
   lane-off            the lane switch is not exactly true (GitHub's == ignores case, so TRUE
                       reaches this step)
   t1-off, t1-*        a push to live/<slug> (T1): the T1 switch; then, instead of the owner's
                       review: merged by the mkt-control App (t1-merged-by), control/check success
                       and a gate/t1 pass of 8 or more for this pull request, both posted by that
                       App (MKT_CONTROL_BOT_LOGIN; t1-control-check, t1-gate), the pass at most 72
                       hours before merged_at (t1-gate-too-old) and before this run
                       (approval-expired), and the agent at L2 on the lane (t1-not-l2)
   no-owner-login      MKT_OWNER_LOGIN is empty, so no approval can be checked
   invalid-action      the file is not {lane, brief_id, agent, call[, undo]} or its name is not
                       actions/<brief_id>.json; unknown-lane: it names no registered lane
   agent-not-on-lane   the agent is not one of the lane's agents
   lane-adapter        the lane's adapter module cannot be loaded
   invalid-call, invalid-undo   the lane's adapter refuses the call or the undo object
   pii                 the file fails the PII scan
   ledger-unreadable   control/ledger/actions.md cannot be read (the idempotency check fails closed)
   in-doubt            an earlier attempt for this id has a started line and no shipped or
                       failed line: the vendor call may have happened. Never retried by itself.
   not-merged, ambiguous-pr, not-on-main   through the REST API: the commit is the merge commit
                       of exactly one merged pull request into main, and is still on main
   t3-label            the pull request carries the label T3 (you perform T3 actions by hand)
   not-owner-merge     T2: merged_by is not MKT_OWNER_LOGIN (your merge is the approval)
   approval-expired    the merge (T1: the gate/t1 pass) is more than 72 hours before this run,
                       so a re-run (GitHub allows one for 30 days) never ships an old approval
   no-owner-approval, approval-withdrawn, approval-too-old, approval-not-on-head   the newest
                       decisive review by MKT_OWNER_LOGIN before merged_at is APPROVED, at most
                       72 hours before merged_at, on the pull request's final head commit
   card-missing, card-invalid, card-agent, card-tier, card-status, hash-mismatch   the result
                       card cards/<brief_id>.md at the merge commit says this agent, tier T2,
                       status done and action_hash = sha256 of the file's bytes at the merge
                       commit
   brief-missing, brief-owner, brief-tier   briefs/<brief_id>.md at the merge's first parent,
                       at the merge commit and on main: at least one copy, each owned by the
                       agent, none with a hitl_tier above the path's tier (a T3 brief never ships)
   kill-unreadable, kill-row   control/kill.yaml on control-state: a row matching the action's
                       agent, pod, lane (its id, slug or tool slug, or empty) or the lane's
                       channel, or `all`
   state-unreadable, takedown, freeze, pause-72h   control/state.json: a takedown row naming the
                       action id (dispatched or not); a freeze row on the lane, the agent, its pod
                       or the lane's channel; pause_72h true
   ledger-unwritable   the started line could not be written: nothing is sent
3. Idempotency: an action id with a `shipped` line in control/ledger/actions.md is skipped (no
   page, no line). An id ships at most once; undo does not make it shippable again.
4. Then one `started` line, the adapter's do(call) with the lane key, and one outcome line:
   `shipped` (undo column: the vendor ref), `failed: <code>` (nothing happened), or
   `in-doubt: <code>` (it cannot tell; the attempt stays open and pages).

Every control-state write uses the contents API with a sha precondition (lane_update, the
state_commit.update loop with a lane workflow name in the commit message).

Writes <out>/result.json (ids, rules, refs and the adapter's records; never file content) and a
step summary. Exit 0: everything shipped or skipped; 1: a refusal, a failure or an in-doubt
attempt (the job turns red, and each one paged); 2: a setup error (registry, git, arguments).
"""

import argparse
import base64
import datetime
import json
import os
import random
import re
import subprocess
import sys
import time
from urllib.parse import quote

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import REPO_ROOT, gate_t1, gh, github, ladder  # noqa: E402
from control import state_commit as sc  # noqa: E402
from lanes import base, registry  # noqa: E402
from lib import cards, killswitch, miniyaml, pii, spec  # noqa: E402

__all__ = [
    "APPROVAL_HOURS", "LEDGER", "COLUMNS", "RULES", "Refusal", "SetupError",
    "parse_time", "iso", "parse_ledger", "action_state", "lane_message_ok", "lane_update", "append_event", "append_line",
    "added_action_files", "kill_matches", "freeze_matches", "check_approval", "check_card", "find_pr",
    "check_merger", "check_fresh", "check_brief", "takedown_named",
    "Ship", "main",
]

APPROVAL_HOURS = 72
TIERS = ("T0", "T1", "T2", "T3")
LEDGER = sc.LEDGERS["actions"]
COLUMNS = ("time", "action id", "lane", "agent", "PR", "merge commit", "action_hash", "outcome", "undo")

_SHA = re.compile(r"^[0-9a-f]{40}\Z")
_ACTION_PATH = re.compile(r"^actions/[^/]+\.json\Z")
_SAFE_NAME = re.compile(r"^actions/([A-Za-z0-9][A-Za-z0-9_.-]{0,63})\.json\Z")
_LANE_MESSAGE = re.compile(r"^(ship|undo)-[a-z0-9]+(?:-[a-z0-9]+)*: \S")
_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})\Z")
_DECISIVE = ("APPROVED", "CHANGES_REQUESTED", "DISMISSED")

# rule -> what you do about it (one line in the page).
RULES = {
    "lane-off": "The lane switch is not exactly `true`. Set the variable to `true` (lowercase) to open the "
                "lane, then re-run this job within 72 hours of the merge (later, prepare a new brief); leave it "
                "unset to keep the lane shut.",
    "t1-off": "A push to the T1 branch arrived while the T1 switch is not exactly `true`. Nothing ships "
              "from live/ until you open T1.",
    "t1-gate": "The merged head of the T1 pull request has no passing gate/t1 review for this pull request "
               "posted by the mkt-control App (MKT_CONTROL_BOT_LOGIN).",
    "t1-control-check": "The merged head of the T1 pull request has no control/check success posted by the "
                        "mkt-control App (control-check's app-copy job).",
    "t1-merged-by": "The T1 pull request was not merged by the mkt-control App (t1_merge.py). Nothing ships from "
                    "live/ that the gate did not merge.",
    "t1-gate-too-old": "The gate/t1 pass was posted more than 72 hours before the merge into live/.",
    "t1-not-l2": "The agent does not hold this lane at L2 in control/trust.yaml. T1 waits for L2.",
    "t1-trust-unreadable": "control/trust.yaml or policy/scopes.yaml cannot be read (fail closed).",
    "no-owner-login": "MKT_OWNER_LOGIN is empty, so no owner approval can be checked. Set the variable, "
                      "then re-run this job within 72 hours of the merge (later, prepare a new brief).",
    "invalid-action": "The action file is not {lane, brief_id, agent, call[, undo]} in "
                      "actions/<brief_id>.json. Prepare a new brief with a valid file.",
    "unknown-lane": "The action file names a lane that policy/lanes.yaml does not hold. No workflow will "
                    "ship it. Prepare a new brief for a registered lane.",
    "agent-not-on-lane": "The action's agent is not one of the lane's agents in policy/lanes.yaml.",
    "invalid-call": "The lane's adapter refuses the call in the action file.",
    "invalid-undo": "The lane's adapter refuses the undo object in the action file.",
    "pii": "The action file fails the PII scan. Nothing with a name, email or phone number ships.",
    "in-doubt": "An earlier attempt for this id started and has no outcome line: the vendor call may have "
                "happened. Check the vendor, then append `shipped` (with the vendor id in the undo column) or "
                "`failed: owner` for this id to control/ledger/actions.md on control-state.",
    "not-merged": "The pushed commit is not the merge commit of a merged pull request into the lane's branch.",
    "ambiguous-pr": "More than one merged pull request names this merge commit.",
    "not-on-main": "The merge commit is no longer on the branch it was merged into.",
    "no-owner-approval": "The pull request has no approving review by you before the merge. An action PR "
                         "needs your review; a PR you authored cannot ship.",
    "approval-withdrawn": "Your newest review before the merge requested changes or was dismissed.",
    "approval-too-old": "Your approval was submitted more than 72 hours before the merge. Prepare the action "
                        "again in a new brief.",
    "approval-not-on-head": "Your approval was given on an earlier head commit than the one merged. Approve "
                            "the final head before merging.",
    "approval-expired": "The merge (T1: the gate/t1 pass) is more than 72 hours old, so this run no longer "
                        "carries your approval. A re-run never ships it: prepare the action again in a new brief.",
    "not-owner-merge": "The pull request was not merged by you (MKT_OWNER_LOGIN). Your merge is the approval: a "
                       "merge by anyone else ships nothing. Prepare the action again in a new brief and merge it "
                       "yourself.",
    "t3-label": "The pull request carries the T3 label. You perform a T3 action by hand; its file never ships.",
    "brief-missing": "briefs/<brief_id>.md is not on main before the merge, so the action's tier cannot be "
                     "checked.",
    "brief-owner": "The brief's owner is not the action's agent.",
    "brief-tier": "The brief's hitl_tier is above the lane path's tier (T2 on main, T1 on live/), for example a "
                  "T3 brief. You perform a T3 action by hand; its file never ships.",
    "takedown": "A takedown row in control/state.json names this action. Nothing with a takedown ships; remove "
                "the row on control-state only if the takedown was a mistake, then prepare a new brief.",
    "card-missing": "cards/<brief_id>.md is not in the merge commit.",
    "card-invalid": "The result card at the merge commit cannot be read or names another brief.",
    "card-agent": "The result card names another agent than the action file.",
    "card-tier": "The result card's tier is not the lane path's tier (T2 on main, T1 on live/).",
    "card-status": "The result card's status is not done.",
    "hash-mismatch": "The sha256 of the action file at the merge commit is not the card's action_hash.",
    "kill-unreadable": "control/kill.yaml on control-state cannot be read or parsed (fail closed).",
    "kill-row": "A kill row covers this action. Clear the row when the cause is fixed, then re-run this job "
                "within 72 hours of the merge (later, prepare a new brief).",
    "state-unreadable": "control/state.json on control-state cannot be read or parsed (fail closed).",
    "freeze": "A freeze row in control/state.json covers this action.",
    "pause-72h": "pause_72h is true: no owner action for 72 hours. Your next merge, review, comment or "
                 "push lifts it at the next heartbeat; then re-run this job within 72 hours of the merge "
                 "(later, prepare a new brief).",
    "ledger-unreadable": "control/ledger/actions.md on control-state cannot be read, so the job cannot tell "
                         "whether this id already shipped (fail closed). Re-run this job within 72 hours of "
                         "the merge (later, prepare a new brief).",
    "ledger-unwritable": "The started line could not be written to control/ledger/actions.md; nothing was "
                         "sent. Re-run this job within 72 hours of the merge (later, prepare a new brief).",
    "lane-adapter": "The lane's adapter module cannot be loaded (policy/lanes.yaml, scripts/lanes/). Nothing "
                    "was sent.",
    "failed": "The vendor call failed and the adapter reports that nothing changed. Re-run this job within "
              "72 hours of the merge to try again, or prepare a new brief.",
    "unknown": "The adapter cannot tell whether the vendor call happened. Check the vendor, then append "
               "`shipped` (with the vendor id in the undo column) or `failed: owner` for this id to "
               "control/ledger/actions.md on control-state. Until then a re-run refuses (in-doubt).",
    "outcome-unwritten": "The action shipped, but its shipped line could not be written. Append `shipped` "
                         "with the ref from the job log to control/ledger/actions.md on control-state; until "
                         "then a re-run refuses (in-doubt) and undo cannot find the action.",
}


class Refusal(Exception):
    def __init__(self, rule, detail=""):
        Exception.__init__(self, rule)
        self.rule = rule
        self.detail = detail


class SetupError(Exception):
    """Arguments, git or the registry: exit 2."""


# ---------------------------------------------------------------- time

def parse_time(value):
    if not isinstance(value, str) or not _ISO.match(value):
        return None
    v = value.replace("Z", "+00:00")
    if "." in v:
        head, _, tail = v.partition(".")
        digits = re.match(r"\d+", tail).group(0)
        v = head + tail[len(digits):]
    try:
        return datetime.datetime.strptime(v[:19] + v[19:].replace(":", ""), "%Y-%m-%dT%H:%M:%S%z")
    except ValueError:
        return None


def iso(dt):
    return dt.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)


# ---------------------------------------------------------------- the actions ledger

def parse_ledger(text):
    """Rows of control/ledger/actions.md in file order: dicts keyed by COLUMNS, plus `event`."""
    rows = []
    for line in (text or "").splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) != len(COLUMNS) or not re.match(r"^\d{4}-\d{2}-\d{2}T", cells[0]):
            continue
        row = dict(zip(COLUMNS, cells))
        row["event"] = cells[7].split(":", 1)[0].strip()
        rows.append(row)
    return rows


def action_state(rows, action_id):
    """What the ledger says about one action id.

    shipped: the newest `shipped` row or None. ship_open: a `started` (or `in-doubt`) line with no
    `shipped` or `failed` line after it. undone: an `undone` line after the shipped one.
    undo_open: an `undo-started` (or `undo-in-doubt`) line with no `undone` or `undo-failed` after it.
    """
    st = {"shipped": None, "ship_open": False, "undone": False, "undo_open": False}
    for r in rows:
        if r["action id"] != action_id:
            continue
        ev = r["event"]
        if ev in ("started", "in-doubt"):
            st["ship_open"] = True
        elif ev == "shipped":
            st["ship_open"] = False
            st["shipped"] = r
            st["undone"] = False
        elif ev == "failed":
            st["ship_open"] = False
        elif ev in ("undo-started", "undo-in-doubt"):
            st["undo_open"] = True
        elif ev == "undone":
            st["undo_open"] = False
            st["undone"] = True
        elif ev == "undo-failed":
            st["undo_open"] = False
    return st


def lane_message_ok(message):
    return isinstance(message, str) and bool(_LANE_MESSAGE.match(message)) and \
        len(message.split("\n", 1)[0]) <= 200 and not pii.scan(message)


def _backoff(attempt):
    raw = os.environ.get("MKT_GH_BACKOFF_SECONDS", "")
    try:
        b = float(raw) if raw.strip() else 1.0
    except ValueError:
        b = 1.0
    delay = min(30.0, b * (2 ** attempt)) * (0.5 + random.random())
    if delay > 0:
        time.sleep(delay)


def lane_update(path, fn, message, slug=None, retries=sc.MAX_RETRIES):
    """state_commit.update for the lane workflows: commit messages start with ship-<slug> or
    undo-<slug> (state_commit.WORKFLOWS names the control workflows only). Same contract: read
    through the contents API, apply fn, PUT with the blob sha, retry on 409, 422, 5xx or a lost
    response, never write unchanged text."""
    if not lane_message_ok(message):
        raise sc.Refused("the commit message must start with ship-<slug> or undo-<slug>, then ': '")
    if path != LEDGER:
        raise sc.Refused("the lane jobs write control/ledger/actions.md only")
    attempt = 0
    while True:
        text, sha = sc.read(path, slug=slug)
        if text is None:
            raise sc.Missing("%s does not exist on %s" % (path, sc.BRANCH))
        new = fn(text)
        if new == text:
            return {"path": path, "changed": False, "commit": None, "attempts": attempt + 1}
        body = {"message": message, "branch": sc.BRANCH, "sha": sha,
                "content": base64.b64encode(new.encode("utf-8")).decode("ascii")}
        try:
            resp = gh.put(gh.repo_path("contents/" + quote(path, safe="/"), slug), body, retries=0)
        except gh.GhError as e:
            lost = e.status is None and "timed out" in (e.message or "")
            again = e.conflict or lost or (e.status is not None and e.status >= 500)
            if not again:
                raise sc.StateError(str(e))
            if attempt >= retries:
                raise sc.Conflict("%s: still conflicting after %d retries" % (path, retries))
            _backoff(attempt)
            attempt += 1
            continue
        resp = resp if isinstance(resp, dict) else {}
        return {"path": path, "changed": True, "commit": (resp.get("commit") or {}).get("sha"),
                "attempts": attempt + 1}


_EMPTY_TABLE = "| " + " | ".join(COLUMNS) + " |\n| " + " | ".join(["---"] * len(COLUMNS)) + " |\n"


def append_event(text, columns):
    """state_commit.ledger_append for one event of an action. An identical row already in the file
    is this same write retried after a lost response only when it is the newest line of that action
    id; then nothing is added. Otherwise it is a new event that repeats an older one within the same
    second (a re-run after `failed`: started, failed, started, failed), and it is added, so the
    ledger never shows an attempt open that was closed."""
    new = sc.ledger_append(text, columns)
    if new != text:
        return new
    row = sc.ledger_append(_EMPTY_TABLE, columns).rstrip("\n").split("\n")[-1].strip()
    newest = None
    for r in parse_ledger(text):
        if r["action id"] == row.strip("|").split("|")[1].strip():
            newest = "| " + " | ".join(r[c] for c in COLUMNS) + " |"
    if newest == row:
        return text
    return (text if text.endswith("\n") else text + "\n") + row + "\n"


def append_line(columns, workflow, event, action_id, slug=None):
    """One row in control/ledger/actions.md (9 columns): append_event, so a retried write is not
    added twice and a repeated event is."""
    columns = list(columns)
    label = action_id if cards.BRIEF_ID_RE.match(action_id or "") else "?"
    msg = "%s: ledger actions, %s %s" % (workflow, event, label)
    return lane_update(LEDGER, lambda t: append_event(t, columns), msg, slug=slug)


# ---------------------------------------------------------------- git

def _git(repo, args, binary=False):
    p = subprocess.run(["git", "-C", repo] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode != 0:
        return None
    return p.stdout if binary else p.stdout.decode("utf-8", "replace")


def commit_exists(repo, sha):
    out = _git(repo, ["cat-file", "-t", sha])
    return (out or "").strip() == "commit"


def first_parent(repo, sha):
    out = _git(repo, ["rev-parse", "--verify", "--quiet", sha + "^1"])
    out = (out or "").strip()
    return out if _SHA.match(out) else None


def added_action_files(repo, sha):
    """actions/<name>.json paths the commit adds against its first parent, sorted. None on a git error."""
    parent = first_parent(repo, sha)
    if parent is None:
        return []
    out = _git(repo, ["diff-tree", "--no-commit-id", "-r", "--no-renames", "--diff-filter=A", "-z",
                      "--name-only", parent, sha], binary=True)
    if out is None:
        return None
    names = [n.decode("utf-8", "replace") for n in out.split(b"\0") if n]
    return sorted(n for n in names if _ACTION_PATH.match(n))


def blob(repo, sha, path):
    return _git(repo, ["cat-file", "blob", "%s:%s" % (sha, path)], binary=True)


# ---------------------------------------------------------------- matching

def lane_targets(lane):
    """The targets a lane row may use for this lane: empty (every lane), the id, the slug (what the
    kill dispatch can write: its target is a slug without ':') or the tool slug (every scope of
    the tool), as gate_t1.kill_match reads them."""
    return ("", lane.id, lane.slug, lane.id.split(":", 1)[0])


def kill_matches(row, lane, agent, pod):
    """True when a parsed kill row (lib.killswitch.parse) covers this action. Over-matching fails closed."""
    scope = row.get("scope")
    target = row.get("target") or ""
    agents = row.get("agents") or []
    if scope == "all":
        return True
    if scope == "agent":
        return target == agent
    if scope == "pod":
        return bool(pod) and target == pod
    covers = not agents or agent in agents
    if scope == "lane":
        return target in lane_targets(lane) and covers
    if scope == "channel":
        return (target == "" or not lane.channel or target == lane.channel) and covers
    return True


def freeze_matches(row, lane, agent, pod):
    """True when a freeze row of control/state.json covers this action. A row present is active."""
    if not isinstance(row, dict):
        return True
    scope = row.get("scope")
    target = row.get("target") or ""
    if not isinstance(target, str):
        return True
    if scope == "lane":
        return target in lane_targets(lane)
    if scope == "agent":
        return target == agent
    if scope == "pod":
        return bool(pod) and target == pod
    if scope == "channel":
        return target == "" or not lane.channel or target == lane.channel
    return True


# ---------------------------------------------------------------- the checks

def find_pr(sha, branch, slug=None):
    """The one merged pull request into `branch` whose merge commit is sha. Raises Refusal."""
    try:
        pulls = gh.get(gh.repo_path("commits/%s/pulls" % sha, slug), params={"per_page": 100}, paginate=True)
    except gh.GhError as e:
        raise Refusal("not-merged", "the pull requests of the commit cannot be read (%s)" % (e.status or "no status"))
    numbers = sorted(set(p.get("number") for p in (pulls or []) if isinstance(p, dict)
                         and p.get("merge_commit_sha") == sha and p.get("merged_at")
                         and isinstance(p.get("number"), int)))
    if not numbers:
        raise Refusal("not-merged", "no merged pull request has this merge commit")
    if len(numbers) > 1:
        raise Refusal("ambiguous-pr", "%d merged pull requests name this merge commit" % len(numbers))
    try:
        pr = github.get_pr(numbers[0], slug)
    except gh.GhError as e:
        raise Refusal("not-merged", "pull request %d cannot be read (%s)" % (numbers[0], e.status or "no status"))
    if not isinstance(pr, dict) or pr.get("merged") is not True or pr.get("merge_commit_sha") != sha \
            or parse_time(pr.get("merged_at")) is None:
        raise Refusal("not-merged", "pull request %d is not merged with this commit" % numbers[0])
    if ((pr.get("base") or {}).get("ref")) != branch:
        raise Refusal("not-merged", "pull request %d was merged into another branch" % numbers[0])
    try:
        cmp = gh.get(gh.repo_path("compare/%s...%s" % (sha, branch), slug))
    except gh.GhError as e:
        raise Refusal("not-on-main", "the compare call failed (%s)" % (e.status or "no status"))
    if not isinstance(cmp, dict) or cmp.get("status") not in ("ahead", "identical") or cmp.get("behind_by") != 0:
        raise Refusal("not-on-main", "the merge commit is not an ancestor of %s" % branch)
    return pr


def check_approval(pr, reviews, owner):
    """Refusal unless the owner's newest decisive review before merged_at is an APPROVED review on
    the final head, at most APPROVAL_HOURS before merged_at. Returns the review."""
    merged_at = parse_time(pr.get("merged_at"))
    head = (pr.get("head") or {}).get("sha")
    mine = []
    for r in reviews or []:
        if not isinstance(r, dict):
            continue
        login = ((r.get("user") or {}).get("login") or "")
        when = parse_time(r.get("submitted_at"))
        if login.lower() != owner.lower() or when is None or r.get("state") not in _DECISIVE:
            continue
        if when <= merged_at:
            mine.append((when, r))
    approvals = [x for x in mine if x[1].get("state") == "APPROVED"]
    if not approvals:
        raise Refusal("no-owner-approval", "no APPROVED review by the owner before the merge")
    when, newest = max(mine, key=lambda x: x[0])
    if newest.get("state") != "APPROVED":
        raise Refusal("approval-withdrawn", "the owner's newest review before the merge is %s"
                      % newest.get("state").lower().replace("_", " "))
    age = merged_at - when
    if age > datetime.timedelta(hours=APPROVAL_HOURS):
        raise Refusal("approval-too-old", "approval %.1f hours before the merge (limit %d)"
                      % (age.total_seconds() / 3600.0, APPROVAL_HOURS))
    if not head or newest.get("commit_id") != head:
        raise Refusal("approval-not-on-head", "the approval is on another commit than the merged head")
    return newest


def check_merger(pr, login, rule):
    """Refusal unless the pull request was merged by login (compared without case): T2 your login
    (your merge is the approval), T1 the mkt-control App's bot (t1_merge.py merges)."""
    merger = ((pr.get("merged_by") or {}).get("login") or "")
    if not login or merger.lower() != login.lower():
        raise Refusal(rule, "the pull request was merged by %s" % ("another login" if merger else "an unknown login"))


def check_fresh(approved_at, now, what):
    """Refusal approval-expired when the approval (T2: the merge; T1: the gate/t1 pass) is more than
    APPROVAL_HOURS before this run: a re-run of the job (GitHub allows one for 30 days, with the
    same commit and the lane environment) never carries an old approval."""
    if approved_at is None or now - approved_at > datetime.timedelta(hours=APPROVAL_HOURS):
        raise Refusal("approval-expired", "%s %.1f hours before this run (limit %d)" % (
            what, (now - approved_at).total_seconds() / 3600.0 if approved_at else -1, APPROVAL_HOURS))


def check_brief(texts, action, tier):
    """Refusal unless the brief binds the action to this path: briefs/<id>.md (texts: its text at
    the merge's first parent and at the merge commit; None where absent) exists, every copy is
    owned by the action's agent, and no copy's hitl_tier is above the path's tier (T2 on main, T1
    on live/). The card is the doer's; the brief is the plan you approved, so a T3 brief never
    ships whatever its card says."""
    present = [x for x in texts if x is not None]
    if not present:
        raise Refusal("brief-missing", "briefs/%s.md is not on main before the merge" % action["brief_id"])
    for text in present:
        try:
            fm_text, _body = cards.split_front_matter(text)
            fm = miniyaml.loads(fm_text)
        except (ValueError, miniyaml.MiniYamlError):
            raise Refusal("brief-tier", "the brief's front matter does not parse")
        fm = fm if isinstance(fm, dict) else {}
        if fm.get("owner") != action["agent"]:
            raise Refusal("brief-owner", "the brief's owner is not the action's agent")
        if fm.get("hitl_tier") not in TIERS or TIERS.index(fm["hitl_tier"]) > TIERS.index(tier):
            raise Refusal("brief-tier", "the brief's hitl_tier is %s; this path ships %s" % (
                fm.get("hitl_tier") if fm.get("hitl_tier") in TIERS else "missing", tier))


def takedown_named(state, action_id):
    """True when a takedown row of control/state.json names the action id (any lane, dispatched or
    not), or a row is not an object (fail closed)."""
    for row in state.get("takedowns") or []:
        if not isinstance(row, dict):
            return True
        if action_id in (row.get("action_id"), row.get("id")):
            return True
    return False


def check_card(text, action, digest, tier):
    """Refusal unless cards/<brief_id>.md (text at the merge commit) binds this file."""
    if text is None:
        raise Refusal("card-missing", "cards/%s.md is not in the merge commit" % action["brief_id"])
    try:
        fm_text, _body = cards.split_front_matter(text)
        fm = miniyaml.loads(fm_text)
    except (ValueError, miniyaml.MiniYamlError):
        raise Refusal("card-invalid", "the card's front matter does not parse")
    if fm.get("brief_id") != action["brief_id"]:
        raise Refusal("card-invalid", "the card names another brief")
    if fm.get("agent") != action["agent"]:
        raise Refusal("card-agent", "the card's agent is not the action's agent")
    if fm.get("tier") != tier:
        raise Refusal("card-tier", "the card's tier is not %s" % tier)
    if fm.get("status") != "done":
        raise Refusal("card-status", "the card's status is not done")
    if fm.get("action_hash") != digest:
        raise Refusal("hash-mismatch", "sha256 of the action file is not the card's action_hash")
    return fm


def read_kill(slug=None):
    try:
        text, _sha = sc.read(sc.KILL_PATH, slug=slug)
    except (sc.StateError, gh.GhError):
        raise Refusal("kill-unreadable", "control/kill.yaml cannot be read")
    if text is None:
        raise Refusal("kill-unreadable", "control/kill.yaml does not exist on control-state")
    try:
        return killswitch.parse(text)
    except killswitch.KillUnreadable:
        raise Refusal("kill-unreadable", "control/kill.yaml does not parse")


def read_state(slug=None):
    try:
        text, _sha = sc.read(sc.STATE_PATH, slug=slug)
    except (sc.StateError, gh.GhError):
        raise Refusal("state-unreadable", "control/state.json cannot be read")
    if text is None:
        raise Refusal("state-unreadable", "control/state.json does not exist on control-state")
    try:
        data = json.loads(text)
    except ValueError:
        raise Refusal("state-unreadable", "control/state.json is not JSON")
    if not isinstance(data, dict) or not isinstance(data.get("freezes", []), list) \
            or not isinstance(data.get("pause_72h", False), bool) \
            or not isinstance(data.get("takedowns", []), list):
        raise Refusal("state-unreadable", "control/state.json does not have the contract shape")
    return data


def read_ledger(slug=None):
    """The rows of control/ledger/actions.md, or None when it cannot be read."""
    try:
        text, _sha = sc.read(LEDGER, slug=slug)
    except (sc.StateError, gh.GhError):
        return None
    if text is None:
        return None
    return parse_ledger(text)


# ---------------------------------------------------------------- pages

def page_title(job, label, outcome):
    """job is ship or undo. The title names no lane, so the workflows of two lanes that refuse the
    same file (an unknown lane) reuse one issue."""
    return "page: %s %s %s" % (job, label, outcome)


def open_page(title, lines, owner, marker, slug=None, ids=()):
    """One issue labelled page per title: an open one with the same title is reused. ids: the
    vendor ids the page names verbatim (github.create_issue)."""
    for issue in github.list_issues("open", labels=["page"], slug=slug) or []:
        if isinstance(issue, dict) and issue.get("title") == title:
            return {"title": title, "number": issue.get("number"), "reused": True}
    head = ("@%s " % owner) if owner else "MKT_OWNER_LOGIN is not set, so nobody was mentioned. "
    body = head + "\n".join(lines) + "\n\nWrite the cause in a comment, then close this issue.\n\n" + marker + "\n"
    assignees = [owner] if owner else []
    try:
        res = github.create_issue(title, body, labels=["page"], assignees=assignees, slug=slug, ids=ids)
    except gh.GhError as e:
        if assignees and e.status == 422:
            res = github.create_issue(title, body, labels=["page"], slug=slug, ids=ids)
        else:
            raise
    return {"title": title, "number": (res or {}).get("number"), "reused": False}


# ---------------------------------------------------------------- the job

class Ship(object):
    """One run of the ship job for one lane and one pushed commit."""

    def __init__(self, lane, lanes, sha, ref, repo, owner, enabled, t1_enabled, key, now=None, run_url="",
                 slug=None, root=None):
        self.lane = lane
        self.lanes = lanes
        self.sha = sha
        self.ref = ref
        self.repo = repo
        self.owner = owner
        self.enabled = enabled
        self.t1_enabled = t1_enabled
        self.key = key
        self.now = now
        self.run_url = run_url
        self.slug = slug
        self.root = root or REPO_ROOT
        self.workflow = lane.names["ship_name"]
        if ref == "refs/heads/main":
            self.mode, self.branch, self.tier = "t2", "main", "T2"
        elif ref == "refs/heads/" + lane.names["live_branch"]:
            self.mode, self.branch, self.tier = "t1", lane.names["live_branch"], "T1"
        else:
            raise SetupError("the push is not to main or %s" % lane.names["live_branch"])
        self._pr = None
        self._pr_refusal = None
        self._adapter = None
        self._adapter_error = None
        self.items = []
        self.errors = []

    # -- shared by every file of the push

    def adapter(self):
        if self._adapter is None and self._adapter_error is None:
            try:
                self._adapter = self.lane.adapter(self.key)
            except registry.RegistryError as e:
                self._adapter_error = str(e)
        if self._adapter is None:
            raise Refusal("lane-adapter", self._adapter_error or "no adapter")
        return self._adapter

    def pull_request(self):
        if self._pr is None and self._pr_refusal is None:
            try:
                self._pr = find_pr(self.sha, self.branch, self.slug)
            except Refusal as r:
                self._pr_refusal = r
        if self._pr_refusal is not None:
            raise self._pr_refusal
        return self._pr

    def clock(self):
        return self.now or utc_now()

    def approval(self, pr, action):
        if any(isinstance(l, dict) and l.get("name") == "T3" for l in pr.get("labels") or []):
            raise Refusal("t3-label", "the pull request carries the T3 label")
        if self.mode == "t1":
            return self.t1_approval(pr, action)
        check_merger(pr, self.owner, "not-owner-merge")
        check_fresh(parse_time(pr.get("merged_at")), self.clock(), "merged")
        try:
            reviews = github.list_pr_reviews(pr["number"], self.slug)
        except gh.GhError as e:
            raise Refusal("no-owner-approval", "the reviews cannot be read (%s)" % (e.status or "no status"))
        return check_approval(pr, reviews, self.owner)

    def t1_approval(self, pr, action):
        """T1: no owner review. The pull request into live/<slug> carries a passing gate/t1 review
        posted by github-actions[bot] at most 72 hours before merged_at, and the agent holds the
        lane at L2 (gate_t1.lane_hold over control/trust.yaml and policy/scopes.yaml): the same
        functions the gate-t1 workflow and t1_merge.py use (CONTRACTS.md section 23)."""
        bot = gate_t1.control_bot()
        if not bot:
            raise Refusal("t1-gate", "MKT_CONTROL_BOT_LOGIN is not the mkt-control App's bot login")
        check_merger(pr, bot, "t1-merged-by")
        head = (pr.get("head") or {}).get("sha") or ""
        try:
            statuses = github.list_statuses(head, self.slug) if _SHA.match(head) else []
        except gh.GhError as e:
            raise Refusal("t1-gate", "the statuses of the head cannot be read (%s)" % (e.status or "no status"))
        if not gate_t1.check_ok(statuses, bot, pr.get("number")):
            raise Refusal("t1-control-check", "no control/check success posted by %s for this pull request on the "
                                              "merged head" % bot)
        kind, _score = gate_t1.review_result(statuses, bot, pr.get("number"))
        if kind != "pass":
            raise Refusal("t1-gate", "no passing gate/t1 review of this pull request on the merged head")
        newest = gate_t1.newest_status(statuses, gate_t1.CONTEXT) or {}
        when = parse_time(newest.get("created_at") or newest.get("updated_at"))
        merged_at = parse_time(pr.get("merged_at"))
        if when is None or when > merged_at or merged_at - when > datetime.timedelta(hours=APPROVAL_HOURS):
            raise Refusal("t1-gate-too-old", "the gate/t1 pass is not within %d hours before the merge"
                          % APPROVAL_HOURS)
        check_fresh(when, self.clock(), "gate/t1 pass")
        try:
            text, _sha = sc.read(sc.TRUST_PATH, slug=self.slug)
            trust = ladder.parse_trust(text or "")
            grants = gate_t1.load_grants(self.root)
        except Exception:  # noqa: BLE001 - unreadable trust or grants fail closed
            raise Refusal("t1-trust-unreadable", "control/trust.yaml or policy/scopes.yaml cannot be read")
        held, _note = gate_t1.lane_hold(trust, action["agent"], self.lane.id, grants, self.root)
        if not held:
            raise Refusal("t1-not-l2", "the agent does not hold the lane at L2")
        return None

    # -- one file

    def classify(self, path, raw):
        """(kind, action, errors): kind is mine, other (another registered lane) or unknown-lane."""
        action, errors = base.parse_action(raw, path)
        if action is not None:
            lane_id = action["lane"]
        else:
            try:
                data = json.loads(raw.decode("utf-8"))
                lane_id = data.get("lane") if isinstance(data, dict) else None
            except (ValueError, UnicodeDecodeError):
                lane_id = None
            lane_id = lane_id if isinstance(lane_id, str) else None
        registered = [x.id for x in self.lanes]
        if lane_id is not None and lane_id != self.lane.id and lane_id in registered:
            return "other", action, errors
        if action is not None and lane_id not in registered:
            return "unknown-lane", action, errors
        return "mine", action, errors

    def check_file(self, raw, action, errors, kind):
        """The checks that need no GitHub call, in order."""
        if self.enabled != "true":
            raise Refusal("lane-off", "the lane switch is not exactly true")
        if self.mode == "t1" and self.t1_enabled != "true":
            raise Refusal("t1-off", "the T1 switch is not exactly true")
        if self.mode == "t2" and not self.owner:
            raise Refusal("no-owner-login", "MKT_OWNER_LOGIN is empty")
        if kind == "unknown-lane":
            raise Refusal("unknown-lane", "the action names a lane that is not registered")
        if action is None:
            raise Refusal("invalid-action", "; ".join(errors))
        if action["agent"] not in self.lane.agents:
            raise Refusal("agent-not-on-lane", "the agent is not one of the lane's agents")
        adapter = self.adapter()
        errs = adapter.validate(action["call"])
        if errs:
            raise Refusal("invalid-call", "; ".join(errs[:5]))
        errs = adapter.validate_undo(action["undo"])
        if errs:
            raise Refusal("invalid-undo", "; ".join(errs[:5]))
        if pii.scan(raw.decode("utf-8")):
            raise Refusal("pii", "the action file fails the PII scan")

    def check_state(self, it, action):
        """Idempotency, approval, card and control-state, in order. Returns False to skip the file."""
        rows = read_ledger(self.slug)
        if rows is None:
            raise Refusal("ledger-unreadable", "control/ledger/actions.md cannot be read")
        st = action_state(rows, action["brief_id"])
        if st["shipped"] is not None:
            it["decision"], it["rule"], it["ref"] = "skipped", "already-shipped", st["shipped"]["undo"]
            return False
        if st["ship_open"]:
            raise Refusal("in-doubt", "an earlier attempt has a started line and no outcome line")
        pr = self.pull_request()
        it["pr"] = pr["number"]
        self.approval(pr, action)
        card = blob(self.repo, self.sha, "cards/%s.md" % action["brief_id"])
        check_card(card.decode("utf-8", "replace") if card is not None else None, action, it["action_hash"],
                   self.tier)
        # The brief at the merge's first parent and at the merge commit, and in the checkout of
        # main (a T1 brief is on main; live/<slug> may predate it).
        brief_path = "briefs/%s.md" % action["brief_id"]
        parent = first_parent(self.repo, self.sha)
        texts = [blob(self.repo, c, brief_path) if c else None for c in (parent, self.sha)]
        texts = [x.decode("utf-8", "replace") if x is not None else None for x in texts]
        try:
            with open(os.path.join(self.root, *brief_path.split("/")), encoding="utf-8", errors="replace") as f:
                texts.append(f.read())
        except OSError:
            texts.append(None)
        check_brief(texts, action, self.tier)
        pod = spec.pod_of(action["agent"], self.root)
        for row in read_kill(self.slug):
            if kill_matches(row, self.lane, action["agent"], pod):
                raise Refusal("kill-row", "a %s row covers the action" % row.get("scope"))
        state = read_state(self.slug)
        if takedown_named(state, action["brief_id"]):
            raise Refusal("takedown", "a takedown row in control/state.json names the action")
        for row in state.get("freezes") or []:
            if freeze_matches(row, self.lane, action["agent"], pod):
                raise Refusal("freeze", "a freeze row covers the action")
        if state.get("pause_72h") is True:
            raise Refusal("pause-72h", "pause_72h is true")
        return True

    def run_file(self, path):
        raw = blob(self.repo, self.sha, path)
        if raw is None:
            raise SetupError("%s cannot be read from the commit" % path)
        kind, action, errors = self.classify(path, raw)
        aid = action["brief_id"] if action else None
        m = _SAFE_NAME.match(path)
        it = {"path": path, "action_id": aid, "label": aid or (m.group(1) if m else "?"),
              "agent": action["agent"] if action else "", "action_hash": base.sha256_hex(raw),
              "decision": None, "rule": "", "detail": "", "pr": None, "ref": "", "record": None, "page": None,
              "kind": kind}
        self.items.append(it)
        if kind == "other":
            it["decision"], it["rule"] = "skipped", "other-lane"
            return
        try:
            self.check_file(raw, action, errors, kind)
            if not self.check_state(it, action):
                return
            try:
                self.write(it, "started", "started")
            except (sc.StateError, gh.GhError) as e:
                raise Refusal("ledger-unwritable", "the started line was not written (%s)" % e.__class__.__name__)
        except Refusal as r:
            self.refuse(it, r)
            return
        self.call(it, action)

    def call(self, it, action):
        try:
            raw_result = self.adapter().do(action["call"])
        except Exception:  # noqa: BLE001 - the adapter cannot say what happened
            raw_result = {"status": "unknown", "code": "adapter-exception"}
        result, errs = base.check_result(raw_result, "do")
        it["record"], it["ref"], it["rule"] = result["record"], result["ref"], result["code"]
        if errs:
            it["detail"] = "; ".join(errs)
        if result["status"] == "done":
            it["decision"], outcome, undo = "shipped", "shipped", result["ref"] or "none"
        elif result["status"] == "failed":
            it["decision"], outcome, undo = "failed", "failed: " + result["code"], ""
        else:
            it["decision"], outcome, undo = "in-doubt", "in-doubt: " + result["code"], ""
        try:
            self.write(it, outcome, it["decision"], undo)
        except (sc.StateError, gh.GhError) as e:
            self.errors.append("the %s line for %s was not written (%s); the started line stands, so a re-run "
                               "refuses (in-doubt)" % (it["decision"], it["label"], e.__class__.__name__))
            if it["decision"] == "shipped":
                self.page(it, "outcome-unwritten", "shipped, line not written")
        if it["decision"] == "failed":
            self.page(it, "failed", "failed")
        elif it["decision"] == "in-doubt":
            self.page(it, "unknown", "in doubt")

    # -- writes

    def write(self, it, outcome, event, undo=""):
        cols = [iso(self.now or utc_now()), it["action_id"], self.lane.id, it["agent"], str(it["pr"] or ""),
                self.sha, it["action_hash"], outcome, undo]
        return append_line(cols, self.workflow, event, it["action_id"], self.slug)

    def refuse(self, it, refusal):
        it["decision"], it["rule"], it["detail"] = "refused", refusal.rule, refusal.detail
        # A line only for an action of this lane: an unknown lane's file is no lane's action.
        if it["action_id"] and it["kind"] == "mine":
            try:
                self.write(it, "refused: " + refusal.rule, "refused")
            except (sc.StateError, gh.GhError) as e:
                self.errors.append("the refused line for %s was not written (%s)" % (it["label"], e.__class__.__name__))
        self.page(it, refusal.rule, "refused (%s)" % refusal.rule)

    def page(self, it, rule, outcome):
        lines = [
            "%s did not complete a live action.%s" % (
                self.workflow, " Nothing was sent to the vendor." if it["decision"] == "refused" else ""),
            "",
            "- action: `%s` (`%s`)" % (it["label"], it["path"]),
            "- lane: `%s`" % self.lane.id,
            "- outcome: `%s`" % outcome,
            "- pull request: %s" % (("#%d" % it["pr"]) if it["pr"] else "unknown"),
            "- commit: `%s`" % self.sha[:12],
        ]
        if it["ref"]:
            lines.append("- vendor ref: `%s`" % it["ref"])
        if self.run_url:
            lines.append("- run: %s" % self.run_url)
        lines += ["", "What to do: " + RULES.get(rule, "Read the job log.")]
        marker = "<!-- %s %s %s -->" % (self.workflow, it["label"], rule)
        try:
            it["page"] = open_page(page_title("ship", it["label"], outcome), lines, self.owner, marker, self.slug)
        except (gh.GhError, github.Refused) as e:
            self.errors.append("the page for %s was not opened (%s)" % (it["label"], e.__class__.__name__))

    # -- the run

    def run(self, out_dir=None):
        if not _SHA.match(self.sha or "") or not commit_exists(self.repo, self.sha):
            raise SetupError("PUSH_SHA is not a commit of this checkout (check out with fetch-depth 0)")
        paths = added_action_files(self.repo, self.sha)
        if paths is None:
            raise SetupError("git diff-tree failed")
        for p in paths:
            self.run_file(p)
        return self.report(out_dir)

    def report(self, out_dir):
        out = {"workflow": self.workflow, "lane": self.lane.id, "mode": self.mode, "sha": self.sha,
               "files": [{k: it[k] for k in ("path", "action_id", "decision", "rule", "detail", "pr", "ref",
                                             "action_hash", "record", "page")} for it in self.items],
               "errors": self.errors}
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
            with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
                json.dump(out, f, indent=2, sort_keys=True)
                f.write("\n")
        lines = ["%s: %s push %s: %d action file(s) added" % (self.workflow, self.mode, self.sha[:12],
                                                             len(self.items))]
        for it in self.items:
            lines.append("  %s: %s%s%s" % (it["path"], it["decision"], (" (%s)" % it["rule"]) if it["rule"] else "",
                                           (", ref %s" % it["ref"]) if it["ref"] else ""))
        for e in self.errors:
            lines.append("  error: %s" % e)
        print("\n".join(lines))
        _step_summary(lines)
        if any(it["decision"] in ("refused", "failed", "in-doubt") for it in self.items):
            return 1
        return 2 if self.errors else 0


def _step_summary(lines):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write("```\n" + "\n".join(lines) + "\n```\n")
        except OSError:
            pass


def _run_url():
    server = os.environ.get("GITHUB_SERVER_URL", "")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    return "%s/%s/actions/runs/%s" % (server, repo, run_id) if server and repo and run_id.isdigit() else ""


def take_key(lane, environ=None):
    """The lane key's value, removed from the environment so that no child process inherits it."""
    environ = os.environ if environ is None else environ
    value = environ.pop(lane.key_variable, None)
    return value or None


def main(argv=None):
    ap = argparse.ArgumentParser(prog="ship.py", description="Run the live actions an approved merge added.")
    ap.add_argument("--lane", required=True, help="the lane id, as in policy/lanes.yaml")
    ap.add_argument("--sha", default=None, help="the pushed commit (default: PUSH_SHA)")
    ap.add_argument("--ref", default=None, help="the pushed ref (default: PUSH_REF)")
    ap.add_argument("--repo", default=REPO_ROOT, help="the checkout to read the commit from")
    ap.add_argument("--out", default=None, help="folder for result.json")
    ap.add_argument("--now", default=None, help="ISO time for the ledger lines (tests)")
    args = ap.parse_args(argv)
    try:
        lanes = registry.load()
        lane = registry.get(args.lane, lanes=lanes)
    except registry.RegistryError as e:
        print("ship.py: %s" % e, file=sys.stderr)
        return 2
    key = take_key(lane)
    now = parse_time(args.now) if args.now else None
    if args.now and now is None:
        print("ship.py: --now is not an ISO time", file=sys.stderr)
        return 2
    try:
        job = Ship(lane, lanes, (args.sha or os.environ.get("PUSH_SHA", "")).strip(),
                   (args.ref or os.environ.get("PUSH_REF", "")).strip(), args.repo,
                   os.environ.get("MKT_OWNER_LOGIN", "").strip(), os.environ.get(lane.enabled_variable, ""),
                   os.environ.get(lane.t1_variable, ""), key, now, _run_url())
        return job.run(args.out)
    except SetupError as e:
        print("ship.py: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
