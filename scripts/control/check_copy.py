#!/usr/bin/env python3
"""control-check's app-copy job: the mkt-control App's copy of control/check (docs/CONTRACTS.md
sections 11, 16.1, 16.5 and 23.5).

Why. precheck and post post control/check with GITHUB_TOKEN, so its creator is
github-actions[bot]. Any workflow's GITHUB_TOKEN posts as that login, a workflow file a writer
pushes on any branch included, so a status by that login proves nothing. The app-copy job runs
last in every control-check run on a pull request into the default branch or into live/**, and
posts the same context, control/check, a second time with the mkt-control App token. Only a job
on main in the Actions environment `control` can mint that token. So after a normal run the
newest control/check on the head is the App's, and a status that anyone posts later is newer and
not the App's: every reader that requires "the newest control/check was created by
MKT_CONTROL_BOT_LOGIN" fails closed on it. The readers: the main ruleset (control/check pinned to
the App as its source), the T1 gate, t1_merge.py and ship.py (gate_t1.status_ok), precheck's
overturn history (precheck.head_check_history), owner_merge.py and merge_audit.py.

The copy comes from this run's own job results and outputs, never from a status read back from
GitHub (copy_status). Every description ends with " #<pr>" (gate_t1.with_pr), the pull request
whose run judged it: a status is tied to a commit, and the same commit can be the head of more
than one pull request (into main and into live/<slug>, or an owner-branch pull request, which
gets "precheck not-applicable"). gate_t1.check_ok (the T1 gate, t1_merge.py, ship.py),
precheck.head_check_history and rule 5 of merge_audit.py count the App's copy only for their own
pull request. The main ruleset and owner_merge.py read the creator only: the ruleset cannot read a
description, and owner_merge.sh merges only your own branches, whose own run posts "precheck
not-applicable" anyway.

    the job is a re-run of app-copy alone      error   "control-check was re-run without its
    (PRECHECK_ATTEMPT is not RUN_ATTEMPT)              precheck; re-run all jobs (by mkt-control)"
    precheck failed or was cancelled           error   "control-check could not run; see the
                                                        workflow run (by mkt-control)"
    the model ran: post succeeded, pass        success "pass: the control review passed (by
                                                        mkt-control)"
    the model ran: post succeeded, block       failure "block: see the control-check comment (by
                                                        mkt-control)"
    the model ran: anything else               error
    no model, mode overturned, state success   success "overturned by owner" (exactly
                                                        precheck.OVERTURN_DESCRIPTION: the
                                                        overturn history reads it back)
    no model: the precheck's state             success, failure or error, "precheck <mode>:
                                               <state> (by mkt-control)"; anything else: error
    PR_NUMBER is not a pull request number     error   "control-check has no pull request number
                                                        (by mkt-control)", with no " #<pr>"

Why the attempt rule. GitHub's "Re-run this job" (or "Re-run failed jobs" when precheck passed)
runs app-copy again with the stored outputs of the earlier attempt's precheck and post. Without
the rule, anyone who may re-run jobs could make an older App verdict (an overturn the owner has
since taken back, a pass from before a claim expired) the newest control/check on the head.
precheck's output `attempt` is the attempt that judged; app-copy's RUN_ATTEMPT is its own. Only
"Re-run all jobs" judges again.

CLI (exit 0 posted, 1 refused by a guard, 2 GitHub error):

    check_copy.py post    env: BASE_REF, DEFAULT_BRANCH, HEAD_SHA, PR_NUMBER, PRECHECK_ATTEMPT,
                          RUN_ATTEMPT, PRECHECK_RESULT, PRECHECK_MODE, PRECHECK_STATE,
                          NEEDS_MODEL, POST_RESULT, POST_VERDICT, RUN_URL; GH_TOKEN is the App
                          token (minted with statuses: write only).
                          Refuses unless BASE_REF is DEFAULT_BRANCH or starts with live/, and
                          HEAD_SHA is a 40-character sha.
    check_copy.py show    prints the state and description it would post (no call)

Refuses to run inside a Claude Code session (ROLE, CLAUDE_CODE_REMOTE or CLAUDECODE set).
"""

import json
import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import gh, github  # noqa: E402

__all__ = ["CONTEXT", "OVERTURN_DESCRIPTION", "LIVE_PREFIX", "SUFFIX", "Refused", "copy_status",
           "t1_check_status", "pr_number", "base_allowed", "post", "main"]

CONTEXT = "control/check"
# precheck.OVERTURN_DESCRIPTION; precheck.head_check_history reads it back from the App's copy.
OVERTURN_DESCRIPTION = "overturned by owner"
LIVE_PREFIX = "live/"
SUFFIX = " (by mkt-control)"

_SHA = re.compile(r"^[0-9a-f]{40}\Z")
_MODE = re.compile(r"^[a-z-]{1,20}\Z")
_NUMBER = re.compile(r"^[1-9][0-9]{0,8}\Z")


class Refused(Exception):
    """A guard refused; nothing was posted. CLI exit 1."""


def session_guard(environ=None):
    env = os.environ if environ is None else environ
    for name in ("ROLE", "CLAUDE_CODE_REMOTE", "CLAUDECODE"):
        if (env.get(name) or "").strip():
            raise Refused("refused: %s is set; this script runs only in a no-model Actions job" % name)


def _verdict(env):
    """(state, description) without the pull request number (the table in the module docstring)."""
    attempt = (env.get("RUN_ATTEMPT") or "").strip()
    if not _NUMBER.match(attempt) or (env.get("PRECHECK_ATTEMPT") or "").strip() != attempt:
        return "error", "control-check was re-run without its precheck; re-run all jobs" + SUFFIX
    if env.get("PRECHECK_RESULT") != "success":
        return "error", "control-check could not run; see the workflow run" + SUFFIX
    if env.get("NEEDS_MODEL") == "true":
        verdict = env.get("POST_VERDICT")
        if env.get("POST_RESULT") == "success" and verdict == "pass":
            return "success", "pass: the control review passed" + SUFFIX
        if env.get("POST_RESULT") == "success" and verdict == "block":
            return "failure", "block: see the control-check comment" + SUFFIX
        return "error", "control-check could not post its result; see the workflow run" + SUFFIX
    state = env.get("PRECHECK_STATE")
    mode = env.get("PRECHECK_MODE") or ""
    mode = mode if _MODE.match(mode) else "?"
    if mode == "overturned" and state == "success":
        return "success", OVERTURN_DESCRIPTION
    if state in ("success", "failure", "error"):
        return state, "precheck %s: %s%s" % (mode, state, SUFFIX)
    return "error", "precheck ended without a result" + SUFFIX


def pr_number(env):
    """The pull request number from PR_NUMBER, or None when it is not one."""
    raw = (env.get("PR_NUMBER") or "").strip()
    return int(raw) if _NUMBER.match(raw) else None


def copy_status(env):
    """(state, description) of the App's copy of control/check, from this run's job results and
    outputs only (the table in the module docstring). The description ends with " #<pr>"."""
    from control import gate_t1
    state, desc = _verdict(env)
    pr = pr_number(env)
    if pr is None:
        return "error", "control-check has no pull request number" + SUFFIX
    return state, gate_t1.with_pr(desc, pr)


# The name gate_t1 has exported since the T1 copy (review finding F4).
t1_check_status = copy_status


def base_allowed(base, default_branch):
    """True for a pull request into the default branch or into live/<slug>."""
    base = base or ""
    default_branch = default_branch or ""
    return bool(base) and ((bool(default_branch) and base == default_branch) or
                           (base.startswith(LIVE_PREFIX) and len(base) > len(LIVE_PREFIX)))


def post(env=None):
    env = os.environ if env is None else env
    session_guard(env)
    base = (env.get("BASE_REF") or "").strip()
    head = (env.get("HEAD_SHA") or "").strip()
    if not base_allowed(base, (env.get("DEFAULT_BRANCH") or "").strip()):
        raise Refused("refused: the App's copy of control/check is only for pull requests into the default "
                      "branch (DEFAULT_BRANCH) or into live/")
    if not _SHA.match(head):
        raise Refused("refused: HEAD_SHA is not a 40-character sha")
    state, desc = copy_status(env)
    github.post_status(head, state, CONTEXT, desc, env.get("RUN_URL") or None)
    print("control-check app-copy: %s (%s)" % (state, desc))
    return 0


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="check_copy.py", description="Post the mkt-control App's copy of control/check.")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("post", help="post the copy with the App token (GH_TOKEN)")
    sub.add_parser("show", help="print the state and description the copy would have")
    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help(sys.stderr)
        return 2
    try:
        if args.cmd == "show":
            session_guard()
            state, desc = copy_status(os.environ)
            print(json.dumps({"state": state, "description": desc}))
            return 0
        return post()
    except (Refused, github.Refused) as e:
        sys.stderr.write("check_copy.py: %s\n" % e)
        return 1
    except gh.GhError as e:
        sys.stderr.write("check_copy.py: error: %s\n" % e)
        return 2


if __name__ == "__main__":
    sys.exit(main())
