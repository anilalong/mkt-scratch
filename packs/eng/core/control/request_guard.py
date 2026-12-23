#!/usr/bin/env python3
"""eng-request-guard (eng/WORKFLOWS.md; decision Y30): only you open and change eng-request issues.

An eng-request issue is a request from you to the engineering department. eng_lead reads only open
issues with the label eng-request that you opened. The machine account has Write on the repository,
so it could edit your issue, label its own, or take the label off before a run reads it. A cloud
session cannot see who edited an issue. This guard can.

The workflow eng-request-guard runs on the issues events opened, edited, labeled, unlabeled and
reopened, and on the label events created, edited and deleted (the file and this script come from
main). It decides on the event alone, never on the issue as it is when the job starts: a job starts
10 to 30 seconds after the event, and by then the label may be gone. It reads:

    EVENT_NAME      issues or label
    EVENT_ACTION    the action
    EVENT_SENDER    the login that did it
    EVENT_LABEL     issues: the label added or removed; label: the label's name now
    LABEL_OLD_NAME  label edited: the label's old name ("" when the name did not change)
    ISSUE_NUMBER    the issue (issues events)
    ISSUE_AUTHOR    the login that opened the issue, from the event
    ISSUE_LABELS    the issue's labels in the event, as JSON
    IS_PULL_REQUEST true for a pull request (nothing to do)
    ENG_OWNER_LOGIN you; no default

Rules, each a page "page: eng-request #<n> changed by someone other than you" (an open page with
that title is reused) and, while the label is on, its removal, so eng_lead ignores the issue:

1. opened, edited, labeled or reopened, when the event's labels hold eng-request (or this event
   added it): the sender is not you, or the issue was not opened by you.
2. The same events: the issue text was edited by an account that is not you. The guard reads the
   edits of the issue body (GraphQL userContentEdits; GITHUB_TOKEN can read it). An edit history
   that cannot be read, or holds more than 100 edits, counts as a violation (fail closed).
3. unlabeled: someone other than you removed eng-request. The label is already gone; the page asks
   you to read the issue's timeline and put the label back yourself.

A label event pages "page: the label eng-request was <action>": always when eng-request was edited
(renamed or recoloured) or deleted, and when someone other than you created it. A rename fires no
issues event, so it could hide or bring back a label without the issues rules above.

The page names the issue number, the logins and the event, never the issue's text. You read the
issue's history; if all is well, you add the label again yourself.

While ENG_OWNER_LOGIN is unset or not a login, the guard cannot tell who you are: on an issue that
holds eng-request it removes the label (fail closed), opens "page: eng-request-guard cannot run:
ENG_OWNER_LOGIN is not set" and exits 1.

The workflow has no concurrency group: GitHub cancels a pending run of a group when a newer one
queues, so a run for a change by the machine account could be dropped. Each run is idempotent and
reuses pages by title.

Exit codes: 0 done; 1 cannot run (the owner variable); 2 a GitHub error or a bad event.
"""

import json
import os
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import eng_common as ec  # noqa: E402
from control import gh, github, switch  # noqa: E402

__all__ = ["LABEL", "ACTIONS", "LABEL_ACTIONS", "MAX_EDITS", "violation", "editors", "page_title", "page_body",
           "label_page_title", "run", "main"]

LABEL = "eng-request"
ACTIONS = ("opened", "edited", "labeled", "unlabeled", "reopened")
LABEL_ACTIONS = ("created", "edited", "deleted")
MAX_EDITS = 100

_EDITS_QUERY = (
    "query($owner: String!, $name: String!, $number: Int!) { repository(owner: $owner, name: $name) { "
    "issue(number: $number) { userContentEdits(first: %d) { totalCount nodes { editor { login } } } } } }" % MAX_EDITS)


def violation(action, sender, author, owner):
    """None when the change is fine, else a short reason (logins only)."""
    if not ec.same(sender, owner):
        return "%s by `%s`, not by you" % (action, sender or "an unknown account")
    if not ec.same(author, owner):
        return "the issue was opened by `%s`, not by you" % (author or "an unknown account")
    return None


def editors(number, slug=None):
    """The logins that edited the issue body (GraphQL userContentEdits), oldest last. A deleted account counts as
    ''. Raises gh.GhError or ValueError when the history cannot be read whole."""
    repo = gh.repo(slug)
    owner, name = repo.split("/", 1)
    data = gh.graphql(_EDITS_QUERY, {"owner": owner, "name": name, "number": int(number)})
    try:
        edits = data["repository"]["issue"]["userContentEdits"]
        total = int(edits["totalCount"])
        nodes = edits["nodes"]
    except (KeyError, TypeError, ValueError):
        raise ValueError("the edit history has an unexpected shape")
    if total > len(nodes) or total > MAX_EDITS:
        raise ValueError("the edit history is longer than the guard reads")
    return [ec.login_of((n or {}).get("editor")) for n in nodes]


def page_title(number):
    return "page: eng-request #%d changed by someone other than you" % number


def label_page_title(action):
    return "page: the label eng-request was %s" % action


def page_body(number, action, sender, author, reason, owner, run_url="", label_gone=False):
    lines = [
        "@%s The eng-request issue #%d was changed: %s." % (owner, number, reason),
        "",
        "- Event: `%s`" % action,
        "- By: `%s`" % (sender or "unknown"),
        "- Issue author: `%s`" % (author or "unknown"),
        "",
    ]
    if label_gone:
        lines += [
            "What it means: someone other than you removed the label `eng-request`. No engineering run reads the "
            "issue now, so a request of yours may be lost, or the text was changed while the label was off.",
        ]
    else:
        lines += [
            "What it means: eng_lead reads only eng-request issues that you opened and changed. The guard removed the "
            "label `eng-request`, so no engineering run reads this issue now.",
        ]
    lines += [
        "",
        "What to do:",
        "",
        "1. Open the issue and read its edit history (the \"edited\" menu on the issue text) and its timeline.",
        "2. If the change is not yours and not wanted, put the text back or close the issue. If the machine account "
        "made it, stop the agents first (`eng/runbooks/kill.md`).",
        "3. If all is well, add the label `eng-request` again yourself.",
        "",
        "Close this issue when you know the cause.",
    ]
    if run_url:
        lines += ["", "Run: %s" % run_url]
    return "\n".join(lines) + "\n"


def _label_body(action, sender, owner, run_url=""):
    lines = [
        "@%s The label `eng-request` was %s by `%s`." % (owner, action, sender or "unknown"),
        "",
        "What it means: eng_lead reads only open issues that carry `eng-request`. A rename or a deletion takes the "
        "label off every request at once, and fires no issue event, so the issue guard does not see it. A label made "
        "again by another account could bring back a request that the guard took the label off.",
        "",
        "What to do: read Settings > Labels and the audit log of the repository. If it was not you, stop the agents "
        "(`eng/runbooks/kill.md`), put the label back as it was, and read every open request again.",
        "",
        "Close this issue when you know the cause.",
    ]
    if run_url:
        lines += ["", "Run: %s" % run_url]
    return "\n".join(lines) + "\n"


def _labels(env):
    raw = (env.get("ISSUE_LABELS") or "").strip()
    try:
        data = json.loads(raw) if raw else []
    except ValueError:
        return []
    return [x for x in data if isinstance(x, str)] if isinstance(data, list) else []


def _label_event(env, out, slug, url):
    action = (env.get("EVENT_ACTION") or "").strip()
    name = (env.get("EVENT_LABEL") or "").strip()
    old = (env.get("LABEL_OLD_NAME") or "").strip()
    if action not in LABEL_ACTIONS or LABEL not in (name, old):
        out["result"] = "skip"
        return out, 0
    sender = ec.login_of({"login": (env.get("EVENT_SENDER") or "").strip()})
    try:
        owner = ec.owner_login(env)
    except switch.LoginError:
        owner = ""
    if action == "created" and owner and ec.same(sender, owner):
        out["result"] = "ok"
        return out, 0
    out["result"] = "paged"
    try:
        out["page"] = ec.open_page(label_page_title(action), _label_body(action, sender, owner, url), owner, slug)
    except (gh.GhError, github.Refused) as e:
        out["errors"].append("page not opened (%s)" % e)
    return out, 2 if out["errors"] else 0


def run(env=None, slug=None):
    """Returns (result dict, exit code). result: ok, removed (paged, and the label removed when it was on), paged
    (a label event, or a removal by another account), not-labeled (the event's issue holds no eng-request),
    skip (not a guarded event) or cannot-run."""
    env = os.environ if env is None else env
    out = {"issue": None, "result": None, "reason": "", "label_removed": False, "page": None, "errors": []}
    url = ec.run_url(env)
    if (env.get("EVENT_NAME") or "issues").strip() == "label":
        return _label_event(env, out, slug, url)
    action = (env.get("EVENT_ACTION") or "").strip()
    try:
        number = int((env.get("ISSUE_NUMBER") or "").strip())
    except ValueError:
        number = 0
    if number <= 0:
        out["errors"].append("ISSUE_NUMBER is missing or malformed")
        return out, 2
    out["issue"] = number
    if action not in ACTIONS or (env.get("IS_PULL_REQUEST") or "").strip() == "true":
        out["result"] = "skip"
        return out, 0
    event_label = (env.get("EVENT_LABEL") or "").strip()
    if action == "unlabeled":
        if event_label != LABEL:
            out["result"] = "skip"
            return out, 0
    elif LABEL not in _labels(env) and not (action == "labeled" and event_label == LABEL):
        out["result"] = "not-labeled"
        return out, 0
    try:
        owner = ec.owner_login(env)
    except switch.LoginError as e:
        out["result"] = "cannot-run"
        out["reason"] = str(e)
        if action != "unlabeled":
            try:
                out["label_removed"] = ec.remove_label(number, LABEL, slug)
            except (gh.GhError, github.Refused) as e2:
                out["errors"].append("label not removed (%s)" % e2)
        body = ("eng-request-guard could not check a change to issue #%d: %s\n\nThe guard removed the label "
                "`eng-request` (fail closed). Set the repository variable `%s` to your GitHub login, then add the "
                "label again.\n" % (number, e, ec.OWNER_VARIABLE)) + (("\nRun: %s\n" % url) if url else "")
        try:
            out["page"] = ec.open_page("page: eng-request-guard cannot run: %s is not set" % ec.OWNER_VARIABLE,
                                       body, "", slug)
        except (gh.GhError, github.Refused) as e2:
            out["errors"].append("page not opened (%s)" % e2)
        return out, 1
    sender = ec.login_of({"login": (env.get("EVENT_SENDER") or "").strip()})
    author = ec.login_of({"login": (env.get("ISSUE_AUTHOR") or "").strip()})
    if action == "unlabeled":
        if ec.same(sender, owner):
            out["result"] = "ok"
            return out, 0
        out["reason"] = "the label eng-request was removed by `%s`, not by you" % (sender or "an unknown account")
        try:
            out["page"] = ec.open_page(page_title(number), page_body(number, action, sender, author, out["reason"],
                                                                     owner, url, label_gone=True), owner, slug)
        except (gh.GhError, github.Refused) as e:
            out["errors"].append("page not opened (%s)" % e)
        out["result"] = "paged"
        return out, 2 if out["errors"] else 0
    reason = violation(action, sender, author, owner)
    if reason is None:
        try:
            others = [x for x in editors(number, slug) if not ec.same(x, owner)]
        except (gh.GhError, ValueError) as e:
            others = None
            reason = "the edit history of the issue text could not be read (%s)" % e.__class__.__name__
        if others:
            reason = "the issue text was edited by `%s`, not by you" % (others[0] or "a deleted account")
    if reason is None:
        out["result"] = "ok"
        return out, 0
    out["reason"] = reason
    try:
        out["label_removed"] = ec.remove_label(number, LABEL, slug)
    except (gh.GhError, github.Refused) as e:
        out["errors"].append("label not removed (%s)" % e)
    try:
        out["page"] = ec.open_page(page_title(number), page_body(number, action, sender, author, reason, owner, url),
                                   owner, slug)
    except (gh.GhError, github.Refused) as e:
        out["errors"].append("page not opened (%s)" % e)
    out["result"] = "removed"
    return out, 2 if out["errors"] else 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv:
        sys.stderr.write("usage: request_guard.py (reads the event from the environment)\n")
        return 2
    res, code = run()
    sys.stdout.write(json.dumps({k: v for k, v in res.items() if k not in ("errors", "reason")}) + "\n")
    for e in res["errors"]:
        sys.stderr.write("request_guard.py: %s\n" % e)
    if code == 1:
        print("::error title=%s missing::%s" % (ec.OWNER_VARIABLE, res["reason"]))
    ec.write_summary(["### eng-request-guard", "", "Issue #%s: %s." % (res["issue"], res["result"] or "error")])
    return code


if __name__ == "__main__":
    sys.exit(main())
