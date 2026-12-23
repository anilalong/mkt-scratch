#!/usr/bin/env python3
"""An alarm of the eng workflows (eng/WORKFLOWS.md). An alarm is one issue labelled page,
assigned to you, with an @mention, so GitHub emails it.

    eng_alarm.py red-main --check privacy-guard|eng-paths
        A required check did not pass on a push to main. Reads CHECK_SHA (the pushed commit) and
        CHECK_RESULT (the check job's result). Opens "page: <check> is red on main at <sha7>",
        once per check and commit (a re-run reuses it). A success opens nothing.

The merge rule of plan 6.4 item 5 (only you merge into main) is not here: rule 2 of
merge_audit.py pages a merge by anyone but you, in both packs (workflow eng-merge-audit).

ENG_OWNER_LOGIN has no default. While it is unset or not a login, red-main still opens its page
(without a mention), then exits 1, so the run is red.

A page names numbers, logins, SHAs and check names only, never text a pull request author wrote.

Exit codes: 0 done (paged or nothing to page); 1 cannot run (the owner variable); 2 a GitHub error.
"""

import argparse
import json
import os
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import eng_common as ec  # noqa: E402
from control import gh, github, switch  # noqa: E402

__all__ = ["CHECKS", "RESULTS", "red_main_title", "red_main_body", "red_main", "main"]

# The required checks that also run on every push to main (plan 6.6).
CHECKS = ("privacy-guard", "eng-paths")
RESULTS = ("success", "failure", "cancelled", "skipped")


def red_main_title(check, sha):
    return "page: %s is red on main at %s" % (check, sha[:7])


def red_main_body(check, sha, result, owner, run_url=""):
    head = "@%s " % owner if owner else ""
    lines = [
        "%sThe required check `%s` did not pass on `main` at commit `%s` (job result: `%s`)." % (
            head, check, sha, result),
        "",
        "What it means: `main` holds a change that breaks the rule this check enforces, or the check could not run. "
        "A pull request into `main` runs the same check; a red result on `main` means a change reached `main` "
        "without a green check, or two green changes break the rule together.",
        "",
        "What to do:",
        "",
        "1. Open the run and read which rule failed (it names paths and rule ids only).",
        "2. Do not deploy `main` until this check is green again. The deploy build runs `privacy-guard` again and "
        "stops on a red result.",
        "3. Revert the change that broke the rule with a pull request of your own, or fix the rule's allowlist by "
        "your own pull request if the change is right.",
        "",
        "Close this issue when the check is green on `main`.",
    ]
    if not owner:
        lines += ["", "Note: %s is not set, so this page is not assigned to anyone. Set the repository variable." %
                  ec.OWNER_VARIABLE]
    if run_url:
        lines += ["", "Run: %s" % run_url]
    return "\n".join(lines) + "\n"


def red_main(check, env=None, slug=None):
    """Returns (result dict, exit code)."""
    env = os.environ if env is None else env
    out = {"check": check, "result": None, "page": None, "errors": []}
    if check not in CHECKS:
        out["errors"].append("--check must be one of %s" % ", ".join(CHECKS))
        return out, 2
    sha = (env.get("CHECK_SHA") or "").strip()
    result = (env.get("CHECK_RESULT") or "").strip()
    if not ec.valid_sha(sha):
        out["errors"].append("CHECK_SHA is missing or malformed")
        return out, 2
    if result not in RESULTS:
        result = "unknown"
    out["result"] = result
    if result == "success":
        return out, 0
    try:
        owner = ec.owner_login(env)
        owner_problem = None
    except switch.LoginError as e:
        owner, owner_problem = "", str(e)
    try:
        out["page"] = ec.open_page(red_main_title(check, sha), red_main_body(check, sha, result, owner,
                                                                            ec.run_url(env)), owner, slug)
    except (gh.GhError, github.Refused) as e:
        out["errors"].append("page not opened (%s)" % e)
        return out, 2
    if owner_problem:
        out["errors"].append(owner_problem)
        return out, 1
    return out, 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="eng_alarm.py", description="Alarms of the eng workflows.")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("red-main")
    p.add_argument("--check", required=True)
    args = ap.parse_args(argv)
    if args.cmd == "red-main":
        res, code = red_main(args.check)
    else:
        ap.print_help(sys.stderr)
        return 2
    sys.stdout.write(json.dumps({k: v for k, v in res.items() if k != "errors"}) + "\n")
    for e in res["errors"]:
        sys.stderr.write("eng_alarm.py: %s\n" % e)
        if code == 1:
            print("::error title=%s missing::%s" % (ec.OWNER_VARIABLE, e))
    page = res.get("page") or {}
    ec.write_summary(["### eng alarm: %s" % args.cmd, "", "Result: %s. Page: %s." % (
        res.get("result") or "error", ("#%s%s" % (page.get("number"), " (already there)" if page.get("reused") else ""))
        if page else "none")])
    return code


if __name__ == "__main__":
    sys.exit(main())
