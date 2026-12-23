#!/usr/bin/env python3
"""control-check ledger: lines in control/ledger/controls.md on control-state. No model.

Runs in the ledger job of .github/workflows/control-check.yml (docs/CONTRACTS.md section
16.5). Two steps, two tokens:

    ledger_check.py collect --out .mkt/ledger/entries.json [--precheck F] [--result F]
        Reads the pull request with GITHUB_TOKEN and decides the lines. Environment:
        EVENT_ACTION, PR_MERGED ("true" on a merge), PR_NUMBER, HEAD_SHA, HEAD_REF, MODE (the
        precheck mode), MKT_OWNER_LOGIN, MKT_BOT_LOGIN (required, no default: a run that
        writes a merged line stops with exit 2 and writes nothing while it is unset, empty or
        not a GitHub login; the error names the variable, never its value).
    ledger_check.py write .mkt/ledger/entries.json
        Appends the lines with the mkt-control App token, through scripts/control/state_commit.py
        (sha precondition, retries). One commit for all lines of a run.

Lines (columns: time (UTC) | PR | control | event | edited | reason):

    block       one per control that blocked an agent pull request (head branch under
                claude/), from the precheck block or the merged verdict; reason: its rule ids
                and the short head sha. A control's first block on a pull request is recorded;
                later blocks of the same control on the same pull request are not, so the
                false-block rate counts pull requests.
    overturned  the precheck passed the head as overturned: one per control with a block line
                for the pull request (control-check when there is none); reason: "head <short
                sha>: " and the text after "overturned:" in the newest such comment by
                MKT_OWNER_LOGIN (by the repository owner when the variable is unset), one line,
                at most 140 characters, PII-scanned. Once per pull request, control and head
                commit; when that line says "no reason given" (the label came before the
                comment), a later run on the same head that finds the reason appends one more
                line with it.
    merged      a merged agent pull request (head branch under claude/): edited=true when any
                commit's GitHub author is not MKT_BOT_LOGIN (a commit without a GitHub author,
                or an empty commit list, counts as edited), else edited=false. Once per pull
                request.

The pure function apply_entries(text, pr, entries, now) does the deduplication; the same
run twice adds nothing. Exit 0 done, 1 refused (PII, bad table), 2 GitHub or file error.
"""

import json
import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import switch  # noqa: E402
from lib import pii  # noqa: E402

__all__ = ["WORKFLOW", "LEDGER", "MAX_REASON", "overturn_reason", "edited_from_commits", "block_entries",
           "collect", "parse_rows", "apply_entries", "main"]

WORKFLOW = "control-check"
LEDGER = "controls"
MAX_REASON = 140
NO_REASON = "no reason given"
HEAD_PREFIX = "head "
PII_REASON = "reason withheld: it failed the PII scan"
FALLBACK_CONTROL = "control-check"
_SEPARATOR = re.compile(r"^\|(\s*:?-{3,}:?\s*\|)+\s*$")
_PREFIX = re.compile(r"^\s*overturned\s*:", re.I)


def _one_line(text, limit):
    s = " ".join(str(text).split())
    return s if len(s) <= limit else s[: limit - 3].rstrip() + "..."


# ---------------------------------------------------------------- deciding the lines

def overturn_reason(comments, owner=None):
    """The reason from the newest comment by the owner that starts with 'overturned:'."""
    best = None
    for c in comments or []:
        if not isinstance(c, dict):
            continue
        login = ((c.get("user") or {}).get("login") or "")
        if owner:
            if login.lower() != owner.lower():
                continue
        elif c.get("author_association") != "OWNER":
            continue
        body = c.get("body") or ""
        if not _PREFIX.match(body):
            continue
        stamp = c.get("created_at") or ""
        if best is None or stamp >= best[0]:
            best = (stamp, body)
    if best is None:
        return NO_REASON
    text = _PREFIX.sub("", best[1], count=1)
    first = text.strip().split("\n", 1)[0] if text.strip() else ""
    reason = _one_line(first, MAX_REASON)
    if not reason:
        return NO_REASON
    if pii.scan(reason):
        return PII_REASON
    return reason


def edited_from_commits(commits, bot):
    """(edited, total, by_others) from the pull request's commits."""
    total = 0
    others = 0
    for c in commits or []:
        if not isinstance(c, dict):
            continue
        total += 1
        login = ((c.get("author") or {}).get("login") or "")
        if login.lower() != (bot or "").lower():
            others += 1
    return others > 0 or total == 0, total, others


def block_entries(findings, controls=(), head_sha=""):
    """One block entry per control that blocked, with its rule ids."""
    rules = {}
    for f in findings or []:
        if not isinstance(f, dict) or f.get("severity") != "block":
            continue
        ctl = f.get("control") or FALLBACK_CONTROL
        rules.setdefault(ctl, [])
        if f.get("rule") and f["rule"] not in rules[ctl]:
            rules[ctl].append(f["rule"])
    for c in controls or []:
        if isinstance(c, dict) and c.get("verdict") == "block":
            rules.setdefault(c.get("control") or FALLBACK_CONTROL, [])
    out = []
    short = (head_sha or "")[:7]
    for ctl in sorted(rules):
        reason = "rules: %s" % (", ".join(rules[ctl]) or "control verdict block")
        if short:
            reason += "; head %s" % short
        out.append({"event": "block", "control": ctl, "edited": "", "reason": _one_line(reason, MAX_REASON)})
    return out


def _load(path):
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def collect(env, precheck=None, result=None, github=None):
    """{"pr": n, "entries": [...]} for this run. github is the control.github module (reads)."""
    pr_raw = (env.get("PR_NUMBER") or "").strip()
    if not pr_raw.isdigit() or int(pr_raw) <= 0:
        raise ValueError("PR_NUMBER is not a pull request number")
    pr = int(pr_raw)
    action = (env.get("EVENT_ACTION") or "").strip()
    merged = (env.get("PR_MERGED") or "").strip().lower() == "true"
    mode = (env.get("MODE") or "").strip()
    head_ref = (env.get("HEAD_REF") or "").strip()
    head_sha = (env.get("HEAD_SHA") or "").strip()
    entries = []
    agent_pr = head_ref.startswith("claude/")
    if agent_pr and mode == "block" and precheck and precheck.get("mode") == "block":
        entries += block_entries(precheck.get("findings"), (), head_sha)
    if agent_pr and result and result.get("verdict") == "block":
        entries += block_entries(result.get("findings"), result.get("controls"), head_sha)
    if mode == "overturned":
        owner = (env.get("MKT_OWNER_LOGIN") or "").strip() or None
        comments = github.list_issue_comments(pr) if github else []
        reason = overturn_reason(comments, owner)
        short = head_sha[:7] if re.match(r"^[0-9a-f]{7,40}\Z", head_sha) else ""
        if short:
            reason = _one_line("%s%s: %s" % (HEAD_PREFIX, short, reason), MAX_REASON)
        entries.append({"event": "overturned", "control": None, "edited": "", "reason": reason,
                        "head": short})
    if action == "closed" and merged and agent_pr:
        # Required, no default (switch.LoginError, a ValueError): a fallback login would count
        # a stranger's commits as the machine account's.
        bot = switch.require_login(switch.BOT_VARIABLE, env)
        commits = github.list_pr_commits(pr) if github else []
        edited, total, others = edited_from_commits(commits, bot)
        entries.append({"event": "merged", "control": FALLBACK_CONTROL, "edited": "true" if edited else "false",
                        "reason": "%d commit%s, %d not by %s" % (total, "" if total == 1 else "s", others, bot)})
    return {"pr": pr, "entries": entries}


# ---------------------------------------------------------------- writing the lines

def parse_rows(text):
    """[[time, pr, control, event, edited, reason]] of the table that ends the ledger."""
    lines = text.split("\n")
    for i in range(len(lines) - 1):
        if lines[i].strip().startswith("|") and _SEPARATOR.match(lines[i + 1].strip()):
            rows = []
            for line in lines[i + 2:]:
                s = line.strip()
                if s.startswith("|"):
                    rows.append([c.strip() for c in s.strip("|").split("|")])
            return rows
    return []


def apply_entries(text, pr, entries, now):
    """Append the entries' lines to the ledger text, skipping lines already recorded."""
    from control import state_commit
    pr = str(pr)

    def has(control, event):
        for r in parse_rows(text):
            if len(r) >= 4 and r[1] == pr and r[3] == event and (control is None or r[2] == control):
                return True
        return False

    def overturn_lines(control, head):
        """Reasons of the overturned lines for this pull request, control and head commit."""
        out = []
        for r in parse_rows(text):
            if len(r) < 6 or r[1] != pr or r[3] != "overturned" or r[2] != control:
                continue
            line_head = r[5][len(HEAD_PREFIX):].split(":", 1)[0] if r[5].startswith(HEAD_PREFIX) else ""
            if line_head == (head or ""):
                out.append(r[5])
        return out

    def no_reason(reason):
        return reason.endswith(NO_REASON) or reason.endswith(PII_REASON)

    for e in entries:
        event = e.get("event")
        if event == "block":
            if not has(e["control"], "block"):
                text = state_commit.ledger_append(text, [now, pr, e["control"], "block", "", e["reason"]])
        elif event == "overturned":
            blocked = []
            for r in parse_rows(text):
                if len(r) >= 4 and r[1] == pr and r[3] == "block" and r[2] not in blocked:
                    blocked.append(r[2])
            for ctl in blocked or [FALLBACK_CONTROL]:
                seen = overturn_lines(ctl, e.get("head") or "")
                # One line per pull request, control and head; one more when the first had no
                # reason and the owner's comment now gives one (append-only, never rewritten).
                if not seen or (all(no_reason(x) for x in seen) and not no_reason(e["reason"])):
                    text = state_commit.ledger_append(text, [now, pr, ctl, "overturned", "", e["reason"]])
        elif event == "merged":
            if not has(None, "merged"):
                text = state_commit.ledger_append(text, [now, pr, e.get("control") or FALLBACK_CONTROL, "merged",
                                                         e.get("edited", ""), e.get("reason", "")])
    return text


def write(plan, now=None):
    from control import state_commit
    entries = plan.get("entries") or []
    if not entries:
        return {"changed": False, "entries": 0}
    pr = int(plan["pr"])
    now = now or state_commit.utc_now()
    events = ",".join(sorted(set(e.get("event", "") for e in entries)))
    msg = "%s: ledger controls, PR %d %s" % (WORKFLOW, pr, events)
    res = state_commit.update(state_commit.LEDGERS[LEDGER], lambda t: apply_entries(t, pr, entries, now), msg)
    res["entries"] = len(entries)
    return res


def _set_outputs(values):
    path = os.environ.get("GITHUB_OUTPUT", "")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            for k, v in values.items():
                f.write("%s=%s\n" % (k, v))


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="ledger_check.py", description="control-check lines in controls.md.")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("collect")
    p.add_argument("--precheck", default=None)
    p.add_argument("--result", default=None)
    p.add_argument("--out", required=True)
    p = sub.add_parser("write")
    p.add_argument("plan")
    p.add_argument("--now", default=None, help="ISO time for the lines (tests)")
    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help(sys.stderr)
        return 2
    from control import gh, github, state_commit
    try:
        if args.cmd == "collect":
            plan = collect(os.environ, _load(args.precheck), _load(args.result), github)
            d = os.path.dirname(os.path.abspath(args.out))
            if not os.path.isdir(d):
                os.makedirs(d)
            with open(args.out, "w", encoding="utf-8") as f:
                json.dump(plan, f, indent=2)
                f.write("\n")
            print("ledger: %d line(s) to write: %s" % (len(plan["entries"]),
                                                       ", ".join(e["event"] for e in plan["entries"]) or "none"))
            _set_outputs({"entries": str(len(plan["entries"]))})
            return 0
        plan = _load(args.plan)
        if plan is None or not isinstance(plan.get("entries"), list):
            sys.stderr.write("ledger_check.py: the plan file is missing or not JSON\n")
            return 2
        res = write(plan, args.now)
        print("ledger: %s" % json.dumps({k: res.get(k) for k in ("changed", "entries", "commit", "attempts")}))
        return 0
    except state_commit.Refused as e:
        sys.stderr.write("ledger_check.py: refused: %s\n" % e)
        return 1
    except (ValueError, state_commit.StateError, gh.GhError, github.Refused, OSError) as e:
        sys.stderr.write("ledger_check.py: %s\n" % e)
        return 2


if __name__ == "__main__":
    sys.exit(main())
