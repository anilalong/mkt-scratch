#!/usr/bin/env python3
"""Job `commit` of the kill workflow: validate the dispatch inputs, then add or clear kill rows.

    KILL_ACTION=add KILL_SCOPE=all KILL_TARGET= KILL_AGENTS= KILL_REASON="planted claim" \
        GH_TOKEN=<mkt-control App token> python3 scripts/control/kill_apply.py

Inputs come from the environment (the workflow passes the dispatch inputs through env, never
into the run line) or from the matching flags. Rules (docs/CONTRACTS.md section 7):

- action: add or clear.
- scope: all, pod, lane, channel or agent.
- target: for all, empty or '*'; for agent, an agent id from design/spec.json; for pod, a
  pod id from design/spec.json; for lane and channel, a lowercase slug or empty.
- agents: lane and channel rows only; a comma list of agent ids from design/spec.json.
- reason: required, one line, at most 140 characters, no PII.

add writes one row with by=kill and at=now through scripts/control/state_commit.py (the same
row twice is one row). clear removes the rows with that scope and target; clear with scope
all and target '*' removes every row (back to `rows: []`).

Prints the commit time from GitHub (evidence for the kill drill) and writes it as the step
outputs committed_at, commit and changed when GITHUB_OUTPUT is set. Exit 0 done (or already
so), 1 refused (nothing written), 2 error.
"""

import json
import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import REPO_ROOT  # noqa: E402
from control import gh, state_commit  # noqa: E402
from lib import killswitch, miniyaml, pii, spec  # noqa: E402

__all__ = ["Refused", "validate", "apply", "commit_time", "main"]

WORKFLOW = "kill"
ACTIONS = ("add", "clear")
MAX_REASON = 140
_SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}\Z")


class Refused(ValueError):
    """The inputs break a rule. Nothing was written."""


def _one_line(value):
    return " ".join(str(value or "").split())


def validate(action, scope, target="", agents="", reason="", root=None):
    """Return the normalized request {action, scope, target, agents, reason, everything}. Raises Refused."""
    root = root or REPO_ROOT
    action = (action or "").strip().lower()
    scope = (scope or "").strip().lower()
    target = (target or "").strip()
    reason = _one_line(reason)
    if action not in ACTIONS:
        raise Refused("action must be add or clear")
    if scope not in killswitch.SCOPES:
        raise Refused("scope must be one of %s" % ", ".join(killswitch.SCOPES))
    everything = False
    if scope == "all":
        if target not in ("", "*", "all"):
            raise Refused("scope all takes no target (leave it empty or write *)")
        everything = action == "clear" and target == "*"
        target = ""
    elif scope == "agent":
        if target not in spec.agent_ids(root):
            raise Refused("scope agent needs an agent id from design/spec.json as target")
    elif scope == "pod":
        if target not in [p["id"] for p in spec.load_spec(root)["pods"]]:
            raise Refused("scope pod needs a pod id from design/spec.json as target (%s)"
                          % ", ".join(p["id"] for p in spec.load_spec(root)["pods"]))
    else:
        if target and not _SLUG.match(target):
            raise Refused("a lane or channel target is a lowercase slug, or empty")
    items = [a.strip() for a in str(agents or "").split(",") if a.strip()]
    if items:
        if action == "clear":
            raise Refused("clear removes rows by scope and target; leave agents empty")
        if scope not in ("lane", "channel"):
            raise Refused("only lane and channel rows carry agents")
        known = set(spec.agent_ids(root))
        if any(a not in known for a in items):
            raise Refused("agents holds an id that is not in design/spec.json")
    if not reason:
        raise Refused("a reason is required")
    if len(reason) > MAX_REASON:
        raise Refused("the reason is longer than %d characters" % MAX_REASON)
    if pii.scan(reason):
        raise Refused("the reason fails the PII scan (no names, emails or numbers of people)")
    return {"action": action, "scope": scope, "target": target, "agents": ",".join(items),
            "reason": reason, "everything": everything}


def commit_time(sha, slug=None):
    """The committer date GitHub recorded for a commit, or "" when it cannot be read."""
    if not sha or not re.match(r"^[0-9a-f]{40}\Z", sha):
        return ""
    try:
        data = gh.get(gh.repo_path("git/commits/" + sha, slug)) or {}
    except gh.GhError:
        return ""
    return ((data.get("committer") or {}).get("date")) or ""


def _row_at(scope, target, slug=None):
    """The at value of the existing row with this scope and target (for an unchanged add)."""
    try:
        text, _sha = state_commit.read(state_commit.KILL_PATH, slug=slug)
        data = miniyaml.loads(text or "")
    except (state_commit.StateError, gh.GhError, miniyaml.MiniYamlError):
        return ""
    for r in (data.get("rows") or []) if isinstance(data, dict) else []:
        if isinstance(r, dict) and r.get("scope") == scope and (r.get("target") or "").strip() == target:
            return r.get("at") or ""
    return ""


def apply(req, slug=None):
    """Write the request. Returns {action, scope, target, changed, commit, committed_at}."""
    if req["action"] == "add":
        res = state_commit.add_kill_row(req["scope"], req["target"], req["agents"], req["reason"],
                                        workflow=WORKFLOW, slug=slug)
    else:
        res = state_commit.clear_kill_rows(WORKFLOW, scope=None if req["everything"] else req["scope"],
                                           target=req["target"], everything=req["everything"], slug=slug)
    when = ""
    if res.get("changed"):
        when = commit_time(res.get("commit"), slug) or state_commit.utc_now()
    elif req["action"] == "add":
        when = _row_at(req["scope"], req["target"], slug)
    return {"action": req["action"], "scope": req["scope"], "target": req["target"],
            "everything": req["everything"], "changed": bool(res.get("changed")),
            "commit": res.get("commit") or "", "committed_at": when}


def _outputs(result):
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write("committed_at=%s\n" % result["committed_at"])
                f.write("commit=%s\n" % result["commit"])
                f.write("changed=%s\n" % ("true" if result["changed"] else "false"))
        except OSError:
            pass
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write("### kill %s\n\n- scope: %s\n- target: %s\n- changed: %s\n- commit: %s\n- committed at: %s\n"
                        % (result["action"], result["scope"], "*" if result["everything"] else
                           (result["target"] or "(none)"), result["changed"], result["commit"] or "(none)",
                           result["committed_at"] or "(unknown)"))
        except OSError:
            pass


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="kill_apply.py", description="Add or clear kill rows on control-state.")
    ap.add_argument("--action", default=os.environ.get("KILL_ACTION", ""))
    ap.add_argument("--scope", default=os.environ.get("KILL_SCOPE", ""))
    ap.add_argument("--target", default=os.environ.get("KILL_TARGET", ""))
    ap.add_argument("--agents", default=os.environ.get("KILL_AGENTS", ""))
    ap.add_argument("--reason", default=os.environ.get("KILL_REASON", ""))
    ap.add_argument("--repo", default=None, help="owner/repo (default: GITHUB_REPOSITORY)")
    ap.add_argument("--dry-run", action="store_true", help="validate only")
    args = ap.parse_args(argv)
    try:
        req = validate(args.action, args.scope, args.target, args.agents, args.reason)
    except Refused as e:
        sys.stderr.write("kill_apply.py: refused: %s\n" % e)
        return 1
    if args.dry_run:
        sys.stdout.write(json.dumps({k: v for k, v in req.items() if k != "reason"}) + "\n")
        return 0
    try:
        result = apply(req, slug=args.repo)
    except state_commit.Refused as e:
        sys.stderr.write("kill_apply.py: refused: %s\n" % e)
        return 1
    except (state_commit.StateError, gh.GhError) as e:
        sys.stderr.write("kill_apply.py: error: %s\n" % e)
        return 2
    what = "row added" if req["action"] == "add" else ("every row cleared" if req["everything"] else "rows cleared")
    if result["changed"]:
        sys.stdout.write("kill %s: %s, scope %s%s, commit %s, committed at %s\n"
                         % (req["action"], what, req["scope"], (" target " + req["target"]) if req["target"] else "",
                            result["commit"][:7] or "?", result["committed_at"]))
    else:
        sys.stdout.write("kill %s: nothing to change (%s)%s\n"
                         % (req["action"], "the row is already there" if req["action"] == "add"
                            else "no matching row",
                            (", row written at " + result["committed_at"]) if result["committed_at"] else ""))
    _outputs(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
