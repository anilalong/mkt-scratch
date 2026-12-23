#!/usr/bin/env python3
"""t1_merge: merge one T1 pull request into live/<slug> with the mkt-control App token
(roadmap Phase 4, "Work: T1"; the merge job of .github/workflows/gate-t1.yml).

It merges only when every rule below holds at the moment of the merge; any failure, any error
and any missing fact refuses (fail closed). It re-reads everything through the REST API and
trusts nothing the earlier jobs wrote:

    1. the control-plane switch MKT_CONTROL_ENABLED is exactly true
    2. the pull request is open, not a draft, not merged; its base is live/<slug> of a lane
       registered in policy/lanes.yaml; its head is a claude/ branch of this repository at
       exactly --head-sha
    3. the lane is open and T1 is on (MKT_LANE_<SLUG>_ENABLED and MKT_LANE_<SLUG>_T1 exactly
       true, read from LANE_VARS)
    4. on the head: the newest control/check status is success and the newest gate/t1 status
       is success "pass N/10 ... #<this pull request>" with N of 8 or more, both posted by the
       mkt-control App (MKT_CONTROL_BOT_LOGIN; a GITHUB_TOKEN status of any workflow posts as
       github-actions[bot] and never counts), and the newest gate-t1 line of the action in
       control/ledger/controls.md is that pass, for this pull request and this head
    5. the files (REST): exactly one added actions/<id>.json, the card cards/<id>.md changed,
       nothing outside actions/<id>.json, cards/<id>.md, drafts/, inputs/untrusted/,
       ledger/audit/; the card at the head names the agent, tier T1 and the action's sha256
    6. the card's agent is one of the lane's agents (policy/lanes.yaml)
    7. control-state: no 72-hour pause, no kill row and no freeze row covering the action
       (gate_t1.kill_match, freeze_match: the rules ship.py applies), and the agent holds
       the lane at L2 (gate_t1.lane_hold)
    8. the router keeps the action at T1 (gate_t1.route_tier: the agent's level, the card's
       confidence and instruction_found, no third-party input)

Then PUT pulls/<n>/merge with sha = --head-sha (GitHub refuses when the head moved) and
merge_method merge, so the push to live/<slug> is one merge commit that adds the one action.
The App token makes that push start ship-<slug>; a GITHUB_TOKEN merge would start nothing.

CLI (prints one JSON line; exit 0 merged or already merged, 1 refused, 2 error):

    t1_merge.py run --pr N --head-sha SHA [--dry-run]
        env: GH_TOKEN (the App token), GITHUB_REPOSITORY, LANE_VARS, MKT_CONTROL_ENABLED,
        MKT_CONTROL_BOT_LOGIN

--dry-run runs every check and merges nothing. Refuses inside a Claude Code session.
"""

import base64
import hashlib
import json
import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import REPO_ROOT  # noqa: E402
from control import gate_t1, gh, github, ladder, switch  # noqa: E402
from control import state_commit as sc  # noqa: E402
from lib import cards, killswitch  # noqa: E402

__all__ = ["MergeRefused", "check_files", "card_facts", "merge", "main"]

_SHA = re.compile(r"^[0-9a-f]{40}\Z")
_ACTION = re.compile(r"^actions/([A-Za-z0-9][A-Za-z0-9._-]{0,63})\.json\Z")


class MergeRefused(Exception):
    """A rule refused the merge. Exit 1."""


def check_files(files):
    """(action_id, action_path, card_path) from the REST file list, or raise MergeRefused."""
    rows = [f for f in files or [] if isinstance(f, dict)]
    actions = [f for f in rows if _ACTION.match(str(f.get("filename") or ""))]
    if len(actions) != 1 or actions[0].get("status") != "added":
        raise MergeRefused("t1-action: exactly one added actions/<id>.json")
    action_path = actions[0]["filename"]
    action_id = _ACTION.match(action_path).group(1)
    card_path = "cards/%s.md" % action_id
    names = [str(f.get("filename") or "") for f in rows]
    if card_path not in names:
        raise MergeRefused("card-invalid: the pull request does not change cards/%s.md" % action_id)
    for f in rows:
        name = str(f.get("filename") or "")
        status = f.get("status")
        if name in (action_path, card_path):
            if status not in ("added", "modified"):
                raise MergeRefused("t1-scope: the action or card is not added or modified")
            continue
        if status not in ("added", "modified") or not name.startswith(gate_t1.T1_FREE_PREFIXES):
            raise MergeRefused("t1-scope: a changed file is outside the T1 paths")
        if name.startswith("inputs/untrusted/") and name.endswith(".flag"):
            raise MergeRefused("instruction-found: a third-party file is flagged")
    return action_id, action_path, card_path


def card_facts(card_text, action_bytes, action_id):
    """The card's agent, after checking tier T1, status done, brief_id and action_hash."""
    fm = gate_t1._front_matter(card_text or "")
    if fm.get("tier") != "T1" or fm.get("status") != "done" or fm.get("brief_id") != action_id:
        raise MergeRefused("card-tier: the card must say tier T1, status done and brief_id %s" % action_id)
    if fm.get("action_hash") != hashlib.sha256(action_bytes or b"").hexdigest():
        raise MergeRefused("card-invalid: action_hash is not the sha256 of the action file")
    agent = fm.get("agent")
    if not isinstance(agent, str) or not re.match(r"^[a-z][a-z0-9_]{0,63}\Z", agent):
        raise MergeRefused("card-invalid: the card names no agent")
    return agent


def _raw_file(path, ref):
    """Bytes of a file at a ref through the contents API, or None."""
    try:
        data = gh.get(gh.repo_path("contents/" + path), params={"ref": ref})
    except gh.GhError as e:
        if e.status == 404:
            return None
        raise
    if not isinstance(data, dict) or data.get("type") != "file":
        return None
    try:
        return base64.b64decode(data.get("content") or "")
    except ValueError:
        return None


def merge(number, head_sha, lane_vars, dry_run=False, root=None):
    """Check every rule, then merge. Returns a result dict; raises MergeRefused or an error."""
    root = root or REPO_ROOT
    if not switch.enabled():
        raise MergeRefused("switch: the control plane is off")
    if not _SHA.match(str(head_sha or "")):
        raise MergeRefused("head: --head-sha is not a 40-character sha")
    pr = github.get_pr(number)
    if not isinstance(pr, dict):
        raise MergeRefused("pr: the pull request cannot be read")
    if pr.get("merged"):
        if (pr.get("head") or {}).get("sha") == head_sha:
            return {"pr": number, "merged": True, "already": True, "sha": pr.get("merge_commit_sha")}
        raise MergeRefused("pr: merged at another head")
    if pr.get("state") != "open" or pr.get("draft"):
        raise MergeRefused("pr: not open, or a draft")
    head = pr.get("head") or {}
    if head.get("sha") != head_sha:
        raise MergeRefused("head: the pull request head moved after the gate")
    if ((head.get("repo") or {}).get("full_name") or "") != gh.repo():
        raise MergeRefused("fork-pr: the head is not in this repository")
    if not str(head.get("ref") or "").startswith("claude/"):
        raise MergeRefused("not-agent-branch: T1 pull requests come from claude/ branches")
    grants = gate_t1.load_grants(root)
    registry = gate_t1.lane_registry(root)
    lane = gate_t1.lane_of_base((pr.get("base") or {}).get("ref"), sorted(set(gate_t1.known_lanes(grants)) | set(registry)))
    if lane is None:
        raise MergeRefused("unknown-lane: the base is not live/<slug> of a known lane")
    reg = registry.get(lane)
    if reg is None:
        raise MergeRefused("lane-not-registered: lane %s has no ship workflow" % lane)
    sw = gate_t1.switches(lane, lane_vars)
    if not sw["enabled"]:
        raise MergeRefused("lane-closed: lane %s is closed" % lane)
    if not sw["t1"]:
        raise MergeRefused("t1-off: T1 is off for lane %s" % lane)
    bot = gate_t1.control_bot()
    if not bot:
        raise MergeRefused("no-control-bot: MKT_CONTROL_BOT_LOGIN is not the mkt-control App's bot login")
    statuses = github.list_statuses(head_sha) or []
    if not gate_t1.check_ok(statuses, bot, number):
        raise MergeRefused("control-check: control/check is not success posted by %s for this pull request on the "
                           "head" % bot)
    result, score = gate_t1.review_result(statuses, bot, number)
    if result != "pass" or not gate_t1.status_ok(statuses, gate_t1.CONTEXT, bot):
        raise MergeRefused("gate: gate/t1 is not a passing review of this pull request posted by %s" % bot)
    files = github.list_pr_files(number) or []
    action_id, action_path, card_path = check_files(files)
    hist, _rec = gate_t1.history_state(gate_t1.read_records(), action_id, number, head_sha)
    if hist != "pass":
        raise MergeRefused("gate: the newest review of %s in control/ledger/controls.md is not a pass on this "
                           "pull request and head (%s)" % (action_id, hist))
    card_text, _sha = github.get_file(card_path, head_sha)
    agent = card_facts(card_text, _raw_file(action_path, head_sha), action_id)
    texts = {}
    for p in (sc.TRUST_PATH, sc.STATE_PATH, sc.KILL_PATH):
        text, _s = sc.read(p)
        if text is None:
            raise MergeRefused("control-state: %s is missing" % p)
        texts[p] = text
    try:
        trust = ladder.parse_trust(texts[sc.TRUST_PATH])
        state = json.loads(texts[sc.STATE_PATH])
        rows = killswitch.parse(texts[sc.KILL_PATH])
    except (ladder.TrustError, ValueError, killswitch.KillUnreadable):
        raise MergeRefused("control-state: a file does not parse")
    if not isinstance(state, dict) or state.get("pause_72h") is not False:
        raise MergeRefused("pause-72h: T1 is paused, or state.json says nothing about the pause")
    if agent not in reg["agents"]:
        raise MergeRefused("agent-not-on-lane: %s is not an agent of lane %s" % (agent, lane))
    row = gate_t1.kill_match(rows, agent, lane, root, reg["channel"])
    if row is not None:
        raise MergeRefused("killed: a kill row covers this action (scope %s)" % row.get("scope"))
    if gate_t1.freeze_match(state, agent, lane, root, reg["channel"]) is not None:
        raise MergeRefused("frozen: a freeze row covers this action")
    held, note = gate_t1.lane_hold(trust, agent, lane, grants, root)
    if not held:
        raise MergeRefused("not-l2: %s" % note)
    fm = gate_t1._front_matter(card_text or "")
    untrusted = bool(cards.untrusted_sources(card_text or "")) or any(
        str(f.get("filename") or "").startswith("inputs/untrusted/") for f in files if isinstance(f, dict))
    tier, _reasons = gate_t1.route_tier(fm.get("confidence"), fm.get("instruction_found") == "yes", untrusted,
                                        (trust.get(agent) or {}).get("level"), root)
    if tier != "T1":
        raise MergeRefused("tier-above-t1: the router puts this action at %s" % tier)
    out = {"pr": number, "head_sha": head_sha, "lane": lane, "agent": agent, "action_id": action_id,
           "score": score, "dry_run": bool(dry_run), "merged": False}
    if dry_run:
        return out
    body = {"sha": head_sha, "merge_method": "merge",
            "commit_title": "T1 %s: action %s (#%d)" % (lane, action_id, number),
            "commit_message": "gate/t1 pass %d/10; control/check success; merged by t1_merge.py" % score}
    try:
        resp = gh.put(gh.repo_path("pulls/%d/merge" % number), body, retries=0)
    except gh.GhError as e:
        if e.status in (405, 409, 422):
            raise MergeRefused("merge: GitHub refused the merge (HTTP %d)" % e.status)
        raise
    out.update(merged=bool((resp or {}).get("merged", True)), sha=(resp or {}).get("sha"))
    return out


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="t1_merge.py", description="Merge one gated T1 pull request.")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("run", help="check every rule, then merge")
    p.add_argument("--pr", required=True)
    p.add_argument("--head-sha", required=True)
    p.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help(sys.stderr)
        return 2
    try:
        gate_t1.session_guard()
        if not re.match(r"^[1-9][0-9]{0,8}\Z", str(args.pr)):
            raise MergeRefused("pr: not a positive integer")
        res = merge(int(args.pr), args.head_sha, os.environ.get("LANE_VARS", ""), args.dry_run)
    except (MergeRefused, gate_t1.Refused) as e:
        sys.stdout.write(json.dumps({"merged": False, "refused": str(e)}) + "\n")
        return 1
    except (gh.GhError, github.Refused, sc.StateError, gate_t1.GateError, OSError) as e:
        sys.stderr.write("t1_merge.py: error: %s\n" % e)
        return 2
    sys.stdout.write(json.dumps(res) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
