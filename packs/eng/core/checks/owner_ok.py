#!/usr/bin/env python3
"""owner-ok: does the owner's owner-ok cover this head commit? (build plan section 6.6, step C4)

You add the label owner-ok to a pull request. The workflow eng-owner-ok then records the commit status eng/owner-ok
(success) on the head commit of that moment, as github-actions[bot]. A new push makes a new head commit without that
status, so a new push needs a new label. Removing the label takes the owner-ok back.

owner-ok covers HEAD_SHA when both hold:

1. The pull request holds owner-ok now. With --live the labels are read from the API (GET issues/<PR_NUMBER>/labels),
   not from PR_LABELS: a re-run keeps the labels of its first run. Without --live (local runs only), PR_LABELS.
2. One of:
   - this run is your own labeled event: EVENT_ACTION is labeled, EVENT_LABEL is owner-ok and EVENT_SENDER is the
     owner login (ENG_OWNER_LOGIN), and this is the run's first attempt or a re-run that you started
     (GITHUB_RUN_ATTEMPT, GITHUB_TRIGGERING_ACTOR). The label event names the head commit that you saw. A re-run by
     anyone else replays your old event, so it never counts.
   - with --live: HEAD_SHA carries a success status eng/owner-ok whose creator is github-actions[bot].

A status from any other creator never counts: the machine account can write statuses, but not as github-actions[bot].

The label binds to the head commit at the moment you add it. When an agent pushes while you read, the label covers
the new head, which you did not read: after you add the label, check that the head commit on the pull request is the
one you read (eng/policy/README.md).

    python3 eng/core/checks/owner_ok.py [--live]

prints OWNER_OK_SHA=<HEAD_SHA, or empty> and writes the same line to $GITHUB_OUTPUT. The privacy-guard workflow passes
the value to scripts/privacy-guard.mjs. eng-paths.py imports covers().

Exit codes: 0 (the answer is in the output), 2 the input is bad. Output names no file content.
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from checks import common  # noqa: E402

LABEL = "owner-ok"
CONTEXT = "eng/owner-ok"
STATUS_BOT = "github-actions[bot]"
_SHA = re.compile(r"^[0-9a-f]{40}\Z")


def owner_login():
    """The owner login from the pack's owner variable (ENG_OWNER_LOGIN), or ''."""
    return os.environ.get(common.PACK.owner_variable, "").strip()


def event_covers(labels, owner, env=None):
    """True when this run is the owner's own owner-ok label event, in its first attempt or in a re-run that the owner
    started (control.eng_common.fresh_run)."""
    env = os.environ if env is None else env
    if not (LABEL in labels and bool(owner)
            and env.get("EVENT_ACTION", "").strip() == "labeled"
            and env.get("EVENT_LABEL", "").strip() == LABEL
            and env.get("EVENT_SENDER", "").strip().lower() == owner.lower()):
        return False
    from control import eng_common
    return eng_common.fresh_run(owner, env)


def status_covers(statuses):
    """True when the newest eng/owner-ok status that github-actions[bot] created is a success. The list is newest
    first, as GitHub returns it. eng-owner-ok posts a failure when the label is removed or added by another login, so
    an old success does not come back."""
    for st in statuses or []:
        if not isinstance(st, dict) or st.get("context") != CONTEXT:
            continue
        if ((st.get("creator") or {}).get("login") or "") != STATUS_BOT:
            continue
        return st.get("state") == "success"
    return False


def covers(head_sha, labels, live=False, notes=None):
    """True when owner-ok covers head_sha. With live, reads the pull request's labels (PR_NUMBER) and the head's
    statuses through the REST API; a read error counts as no owner-ok (fail closed) and adds a note."""
    if live:
        try:
            from control import eng_common
            labels = eng_common.current_labels(int(os.environ.get("PR_NUMBER", "").strip() or 0))
        except Exception as e:  # noqa: BLE001 - fail closed: the label does not count
            if notes is not None:
                notes.append("could not read the labels of the pull request (%s); owner-ok does not count"
                             % e.__class__.__name__)
            return False
    if LABEL not in labels:
        return False
    owner = owner_login()
    if event_covers(labels, owner):
        return True
    if not live:
        return False
    try:
        from control import github
        statuses = github.list_statuses(head_sha)
    except Exception as e:  # noqa: BLE001 - fail closed: the label does not count
        if notes is not None:
            notes.append("could not read the statuses of the head commit (%s); owner-ok does not count" % e.__class__.__name__)
        return False
    return status_covers(statuses)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    live = "--live" in argv
    if any(a != "--live" for a in argv):
        print("usage: owner_ok.py [--live]")
        return 2
    head = os.environ.get("HEAD_SHA", "").strip().lower()
    if not _SHA.match(head):
        print("owner-ok: error: HEAD_SHA must be a full commit id")
        return 2
    notes = []
    ok = covers(head, common.labels(), live=live, notes=notes)
    line = "OWNER_OK_SHA=%s" % (head if ok else "")
    print(line)
    for n in notes:
        print("  " + n)
    out = os.environ.get("GITHUB_OUTPUT", "")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
