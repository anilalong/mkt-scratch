#!/usr/bin/env python3
"""Owner labels on a pull request: owner-ok and eng-overturned (eng/WORKFLOWS.md, eng-owner-ok).

Only the owner adds these labels. Each one covers the head commit that the owner saw when the
label went on, never a later push:

    owner-ok        lets one gated change through eng-paths and privacy-guard; status eng/owner-ok
    eng-overturned  one half of the overturn of an eng/review block; status eng/overturned
                    (the other half is the owner's comment "overturned: <reason>", eng_review.py)

`record` runs in the workflow eng-owner-ok (pull_request_target, labeled and unlabeled; the file
and this script come from main). It reads the event from the environment:

    EVENT_ACTION   labeled or unlabeled
    EVENT_LABEL    owner-ok or eng-overturned (any other label: nothing to do)
    EVENT_SENDER   the login that added or removed the label
    HEAD_SHA       the pull request head in the event: the commit the owner saw
    HEAD_REPO      owner/repo of the head branch; a fork gets nothing
    PR_NUMBER      the pull request
    ENG_OWNER_LOGIN  you; no default

When the owner added the label, it posts the commit status eng/owner-ok (or eng/overturned) with
the state success on HEAD_SHA, as github-actions[bot]. A new push needs a new label: the status
stays on the old commit.

Only the newest status of a context counts (eng/core/checks/owner_ok.py reads it the same way), so
record also takes a record back:

- When the label is removed (by anyone), it posts the state failure on HEAD_SHA: an old owner-ok
  does not come back when someone adds the label again.
- When someone else added it, it posts the state failure, removes the label and opens one page:
  "page: <label> added by someone other than you on PR #<n>".
- When ENG_OWNER_LOGIN is unset or not a login, nothing is recorded, the label is removed, a page
  says the record cannot run, and the exit is 1.
- A re-run replays the first run's event: its sender is still you. So a labeled event records
  only in the run's first attempt or in a re-run that you started (GITHUB_RUN_ATTEMPT,
  GITHUB_TRIGGERING_ACTOR; eng_common.fresh_run). A re-run by anyone else records nothing
  (result rerun): it cannot bring back an owner-ok that you took back.

`wait` runs in eng-paths and privacy-guard before the check. Those workflows start on the same
labeled event as eng-owner-ok. So on a labeled owner-ok event, wait polls the head's statuses until
the eng/owner-ok record is there, for at most --timeout seconds. On any other event it returns at
once. It never fails the job: the check itself decides.

    from control import owner_label
    owner_label.has_record(sha, "owner-ok")      # True when a record covers this commit

CLI:

    owner_label.py record
    owner_label.py wait [--timeout 120] [--interval 10]

Exit codes: 0 done or nothing to do; 1 the record cannot run (a login variable); 2 a GitHub error.
"""

import argparse
import json
import os
import sys
import time

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import eng_common as ec  # noqa: E402
from control import gh, github, switch  # noqa: E402

__all__ = ["CONTEXTS", "description", "revoke_description", "decide", "has_record", "record", "wait", "main"]

# The label and the status context that records it.
CONTEXTS = {"owner-ok": "eng/owner-ok", "eng-overturned": "eng/overturned"}
DEFAULT_TIMEOUT = 120
DEFAULT_INTERVAL = 10
MAX_TIMEOUT = 600


def description(label, owner):
    """The status description: the label, who added it and that it covers this commit only."""
    return "%s by %s for this head commit only" % (label, owner)


def revoke_description(label, why):
    """The description of a failure status that takes a record back."""
    return "%s %s; it does not count" % (label, why)


def _env(env, name):
    return (env.get(name) or "").strip()


def decide(env):
    """What record must do, from the event alone (no GitHub call).

    Returns {"result", "label", "context", "sha", "pr", "reason"}. result: record, revoke (the
    label was removed), skip (not a labeled or unlabeled event for an owner label), refused
    (someone else added the label), rerun (a re-run of your labeled event that you did not start),
    cannot-run (the owner variable), or invalid (a malformed event field)."""
    action = _env(env, "EVENT_ACTION")
    label = _env(env, "EVENT_LABEL")
    out = {"result": "skip", "label": label if label in CONTEXTS else "", "context": CONTEXTS.get(label, ""),
           "sha": "", "pr": 0, "reason": ""}
    if action not in ("labeled", "unlabeled") or label not in CONTEXTS:
        out["reason"] = "not a labeled or unlabeled event for owner-ok or eng-overturned"
        return out
    try:
        out["pr"] = int(_env(env, "PR_NUMBER"))
    except ValueError:
        out["pr"] = 0
    sha = _env(env, "HEAD_SHA")
    if out["pr"] <= 0 or not ec.valid_sha(sha):
        out.update(result="invalid", reason="PR_NUMBER or HEAD_SHA is missing or malformed")
        return out
    out["sha"] = sha
    head_repo, this_repo = _env(env, "HEAD_REPO"), _env(env, "GITHUB_REPOSITORY")
    if not head_repo or not this_repo or head_repo.lower() != this_repo.lower():
        out.update(result="invalid", reason="the head branch is not in this repository (a fork or unknown)")
        return out
    if action == "unlabeled":
        out.update(result="revoke", reason="the label was removed")
        return out
    try:
        owner = ec.owner_login(env)
    except switch.LoginError as e:
        out.update(result="cannot-run", reason=str(e))
        return out
    sender = _env(env, "EVENT_SENDER")
    if not ec.same(sender, owner):
        out.update(result="refused", reason="the label was added by an account that is not %s" % ec.OWNER_VARIABLE)
        return out
    if not ec.fresh_run(owner, env):
        out.update(result="rerun", reason="a re-run of your label event that %s did not start; nothing is recorded"
                   % ec.OWNER_VARIABLE)
        return out
    out.update(result="record", reason="added by the owner")
    return out


def has_record(sha, label, slug=None):
    """True when the newest eng/owner-ok (or eng/overturned) status on sha, posted by
    github-actions[bot], is a success."""
    context = CONTEXTS[label]
    statuses = ec.bot_statuses(sha, context, slug)
    return bool(statuses) and statuses[0].get("state") == "success"


def _refused_title(label, pr):
    return "page: %s added by someone other than you on PR #%d" % (label, pr)


def _cannot_run_title():
    return "page: eng-owner-ok cannot run: %s is not set" % ec.OWNER_VARIABLE


def _refused_body(label, pr, sender, owner, run_url):
    lines = [
        "@%s The label `%s` was added to pull request #%d by `%s`, not by you." % (owner, label, pr, sender or "unknown"),
        "",
        "Only you add `owner-ok` and `eng-overturned`. The workflow recorded a failure for this head commit, "
        "so an earlier record of yours does not count either, and it removed the label.",
        "",
        "What to do:",
        "",
        "1. Find out who added it: the pull request's timeline shows the account.",
        "2. If it was the machine account, treat it as a fault of an agent: stop the agents (`eng/runbooks/kill.md`) "
        "and examine its recent pull requests.",
        "3. If you want the change, read it and add the label yourself.",
        "",
        "Close this issue when you know the cause.",
    ]
    if run_url:
        lines += ["", "Run: %s" % run_url]
    return "\n".join(lines) + "\n"


def _cannot_run_body(label, pr, run_url):
    lines = [
        "The workflow eng-owner-ok could not record the label `%s` on pull request #%d: %s is not set, or it is "
        "not a GitHub login. Nothing was recorded, and the workflow removed the label." % (label, pr, ec.OWNER_VARIABLE),
        "",
        "What to do: set the repository variable `%s` to your GitHub login (Settings > Secrets and variables > "
        "Actions > Variables). Then add the label again." % ec.OWNER_VARIABLE,
    ]
    if run_url:
        lines += ["", "Run: %s" % run_url]
    return "\n".join(lines) + "\n"


def record(env=None, slug=None):
    """Run the record step. Returns (result dict, exit code)."""
    env = os.environ if env is None else env
    d = decide(env)
    d["status_posted"] = False
    d["label_removed"] = False
    d["page"] = None
    d["errors"] = []
    url = ec.run_url(env)
    if d["result"] in ("skip", "invalid", "rerun"):
        return d, 0
    if d["result"] in ("revoke", "refused"):
        why = "removed" if d["result"] == "revoke" else "added by someone other than you"
        try:
            github.post_status(d["sha"], "failure", d["context"], revoke_description(d["label"], why), url or None,
                               slug=slug)
            d["status_posted"] = True
        except (gh.GhError, github.Refused) as e:
            d["errors"].append("status not posted (%s)" % e)
            if d["result"] == "revoke":
                return d, 2
        if d["result"] == "revoke":
            return d, 0
    if d["result"] == "record":
        owner = ec.owner_login(env)
        try:
            github.post_status(d["sha"], "success", d["context"], description(d["label"], owner), url or None,
                               slug=slug)
            d["status_posted"] = True
        except (gh.GhError, github.Refused) as e:
            d["errors"].append("status not posted (%s)" % e)
            return d, 2
        return d, 0
    # refused (its failure status is posted above) or cannot-run: remove the label, then page.
    try:
        d["label_removed"] = ec.remove_label(d["pr"], d["label"], slug)
    except (gh.GhError, github.Refused) as e:
        d["errors"].append("label not removed (%s)" % e)
    try:
        if d["result"] == "refused":
            owner = ec.owner_login(env)
            sender = ec.login_of({"login": _env(env, "EVENT_SENDER")})
            d["page"] = ec.open_page(_refused_title(d["label"], d["pr"]),
                                     _refused_body(d["label"], d["pr"], sender, owner, url), owner, slug)
        else:
            d["page"] = ec.open_page(_cannot_run_title(), _cannot_run_body(d["label"], d["pr"], url), "", slug)
    except (gh.GhError, github.Refused) as e:
        d["errors"].append("page not opened (%s)" % e)
    if d["result"] == "cannot-run":
        return d, 1
    return d, 2 if d["errors"] else 0


def wait(env=None, timeout=DEFAULT_TIMEOUT, interval=DEFAULT_INTERVAL, slug=None, sleep=time.sleep):
    """Poll for the owner-ok record on a labeled owner-ok event. Returns a short result string:
    not-needed, found, timed-out or unreadable. Never raises a GitHub error."""
    env = os.environ if env is None else env
    if _env(env, "EVENT_ACTION") != "labeled" or _env(env, "EVENT_LABEL") != "owner-ok":
        return "not-needed"
    sha = _env(env, "HEAD_SHA")
    if not ec.valid_sha(sha):
        return "unreadable"
    timeout = max(0, min(int(timeout), MAX_TIMEOUT))
    interval = max(1, int(interval))
    waited = 0
    while True:
        try:
            if has_record(sha, "owner-ok", slug):
                return "found"
        except (gh.GhError, github.Refused):
            return "unreadable"
        if waited >= timeout:
            return "timed-out"
        step = min(interval, timeout - waited)
        sleep(step)
        waited += step


def main(argv=None):
    ap = argparse.ArgumentParser(prog="owner_label.py", description="Record or wait for an owner label.")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("record", help="record (or take back) owner-ok or eng-overturned on the event's head commit")
    p = sub.add_parser("wait", help="wait for the owner-ok record on a labeled owner-ok event")
    p.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    p.add_argument("--interval", type=int, default=DEFAULT_INTERVAL)
    args = ap.parse_args(argv)
    if args.cmd == "record":
        res, code = record()
        sys.stdout.write(json.dumps({k: res[k] for k in ("result", "label", "context", "sha", "pr", "status_posted",
                                                          "label_removed", "page")}) + "\n")
        for e in res["errors"]:
            sys.stderr.write("owner_label.py: %s\n" % e)
        if res["result"] == "cannot-run":
            print("::error title=%s missing::%s" % (ec.OWNER_VARIABLE, res["reason"]))
        ec.write_summary(["### eng-owner-ok", "", "Result: %s (%s)." % (res["result"], res["reason"])])
        return code
    if args.cmd == "wait":
        res = wait(timeout=args.timeout, interval=args.interval)
        print("owner_label.py: wait for the owner-ok record: %s" % res)
        return 0
    ap.print_help(sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
