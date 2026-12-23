#!/usr/bin/env python3
"""Shared helpers of the eng workflow scripts (eng/WORKFLOWS.md).

The eng workflows run these scripts from a checkout of main. They never run code from a pull
request. Each script reads GitHub through control.gh (the gh CLI with GH_TOKEN). Output names
numbers, logins, SHAs and rule names only, never text that a pull request or issue author wrote.

The logins come from the pack (eng/pack.json): ENG_OWNER_LOGIN is you, ENG_BOT_LOGIN is the
machine account. Neither has a default. A script that needs one fails closed when it is unset.

    from control import eng_common as ec
    owner = ec.owner_login()                    # or switch.LoginError
    ec.open_page("page: ...", body, owner)      # one issue labelled page, reused by title

CLI:

    eng_common.py require-owner-actor
        exit 0 when GITHUB_ACTOR and GITHUB_TRIGGERING_ACTOR are both ENG_OWNER_LOGIN; else exit 1
        with one ::error:: line. eng-kill runs it before a clear.
"""

import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import gh, github, switch  # noqa: E402
from lib import pack as _pack  # noqa: E402

__all__ = [
    "PACK", "OWNER_VARIABLE", "BOT_VARIABLE", "STATUS_BOT", "PAGE_LABEL", "same", "login_of", "valid_sha",
    "owner_login", "bot_login", "fresh_run", "current_labels", "pack_label", "remove_label", "bot_statuses",
    "find_page", "open_page", "run_url", "write_outputs", "write_summary", "main",
]

PACK = _pack.active()
OWNER_VARIABLE = PACK.owner_variable
BOT_VARIABLE = PACK.bot_variable
# The login GitHub shows for a status or comment posted with a workflow's GITHUB_TOKEN.
STATUS_BOT = "github-actions[bot]"
PAGE_LABEL = "page"

_SHA = re.compile(r"^[0-9a-f]{40}\Z")
_ANY_LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}(\[bot\])?\Z")


def same(a, b):
    """True when two logins are equal, ignoring case. An empty login equals nothing."""
    return bool(a) and bool(b) and str(a).lower() == str(b).lower()


def login_of(obj):
    """The login of a user object ({"login": ...}), or "" when it is missing or malformed."""
    value = obj.get("login") if isinstance(obj, dict) else None
    return value if isinstance(value, str) and _ANY_LOGIN.match(value) else ""


def valid_sha(value):
    return isinstance(value, str) and bool(_SHA.match(value))


def owner_login(env=None):
    """ENG_OWNER_LOGIN, stripped. Raises switch.LoginError when it is unset or not a login."""
    return switch.require_login(OWNER_VARIABLE, env)


def bot_login(env=None):
    """ENG_BOT_LOGIN, stripped. Raises switch.LoginError when it is unset or not a login."""
    return switch.require_login(BOT_VARIABLE, env)


def fresh_run(owner, env=None):
    """True when a decision taken from the event may count in this run: the run's first attempt
    (GITHUB_RUN_ATTEMPT is 1), or a re-run that the owner started (GITHUB_TRIGGERING_ACTOR is the
    owner login). A re-run keeps the first run's event: its sender and labels are still yours. Anyone
    with Write can start a re-run, the machine account too, so a re-run that someone else started
    never counts your old label event again. A missing GITHUB_RUN_ATTEMPT counts as a re-run (fail
    closed); GitHub sets both variables in every job."""
    env = os.environ if env is None else env
    attempt = (env.get("GITHUB_RUN_ATTEMPT") or "").strip()
    trigger = (env.get("GITHUB_TRIGGERING_ACTOR") or "").strip()
    return attempt == "1" or same(trigger, owner)


def current_labels(number, slug=None):
    """The labels on an issue or pull request now (GET issues/<n>/labels), not the labels of the
    event that started the run. Raises gh.GhError when they cannot be read."""
    n = int(number)
    if n <= 0:
        raise github.Refused("an issue number must be positive")
    data = gh.get(gh.repo_path("issues/%d/labels" % n, slug), params={"per_page": 100}) or []
    return [lb.get("name") for lb in data if isinstance(lb, dict) and isinstance(lb.get("name"), str)]


def pack_label(name):
    """name when it is one of the pack's labels, else github.Refused."""
    if name not in PACK.labels:
        raise github.Refused("not a label of the %s pack: %s" % (
            PACK.id, name if re.match(r"^[A-Za-z0-9._-]{1,50}\Z", str(name)) else "?"))
    return name


def remove_label(number, name, slug=None):
    """Remove one pack label from an issue or pull request. False when it was not set (404)."""
    label = pack_label(name)
    n = int(number)
    if n <= 0:
        raise github.Refused("an issue number must be positive")
    try:
        gh.delete(gh.repo_path("issues/%d/labels/%s" % (n, label), slug))
    except gh.GhError as e:
        if e.status == 404:
            return False
        raise
    return True


def bot_statuses(sha, context, slug=None):
    """The statuses with this context on a commit that a workflow posted with GITHUB_TOKEN
    (creator github-actions[bot]), newest first. Any other creator is ignored."""
    out = []
    for st in github.list_statuses(sha, slug) or []:
        if not isinstance(st, dict) or st.get("context") != context:
            continue
        if login_of(st.get("creator")) != STATUS_BOT:
            continue
        out.append(st)
    return out


def find_page(title, state="open", slug=None):
    """The issue labelled page with exactly this title, or None."""
    for issue in github.list_issues(state, labels=[PAGE_LABEL], slug=slug) or []:
        if isinstance(issue, dict) and issue.get("title") == title:
            return issue
    return None


def open_page(title, body, owner, slug=None, reuse="open"):
    """Open one issue labelled page, assigned to owner, unless one with this title is there.
    reuse: "open" reuses an open issue only; "all" also a closed one. Returns {"title", "number",
    "reused"}. An owner GitHub cannot assign (HTTP 422) gets the issue unassigned; the @mention in
    the body still notifies."""
    existing = find_page(title, reuse, slug)
    if existing is not None:
        return {"title": title, "number": existing.get("number"), "reused": True}
    assignees = [owner] if owner else []
    try:
        made = github.create_issue(title, body, labels=[PAGE_LABEL], assignees=assignees, slug=slug)
    except gh.GhError as e:
        if not (assignees and e.status == 422):
            raise
        made = github.create_issue(title, body, labels=[PAGE_LABEL], slug=slug)
    return {"title": title, "number": (made or {}).get("number"), "reused": False}


def run_url(env=None):
    """The link to this workflow run, or "" outside GitHub Actions."""
    env = os.environ if env is None else env
    server = (env.get("GITHUB_SERVER_URL") or "https://github.com").rstrip("/")
    repo = (env.get("GITHUB_REPOSITORY") or "").strip()
    run_id = (env.get("GITHUB_RUN_ID") or "").strip()
    if not re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z", repo) or not re.match(r"^\d+\Z", run_id):
        return ""
    return "%s/%s/actions/runs/%s" % (server, repo, run_id)


def write_outputs(values):
    """Append key=value lines to GITHUB_OUTPUT. Values are short ids, never text."""
    path = os.environ.get("GITHUB_OUTPUT", "")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as f:
        for k, v in values.items():
            f.write("%s=%s\n" % (k, v))


def write_summary(lines):
    path = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except OSError:
        pass


def require_owner_actor(env=None):
    """(ok, message). Both the actor and the triggering actor must be the owner."""
    env = os.environ if env is None else env
    try:
        owner = owner_login(env)
    except switch.LoginError as e:
        return False, str(e)
    actor = (env.get("GITHUB_ACTOR") or "").strip()
    trigger = (env.get("GITHUB_TRIGGERING_ACTOR") or actor).strip()
    if not same(actor, owner) or not same(trigger, owner):
        return False, "only %s may do this; this run was started by another account" % OWNER_VARIABLE
    return True, "started by the owner"


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv != ["require-owner-actor"]:
        sys.stderr.write("usage: eng_common.py require-owner-actor\n")
        return 2
    ok, message = require_owner_actor()
    if not ok:
        print("::error title=owner only::%s" % message)
        return 1
    print("eng_common: %s" % message)
    return 0


if __name__ == "__main__":
    sys.exit(main())
