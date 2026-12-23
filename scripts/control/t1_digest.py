#!/usr/bin/env python3
"""t1_digest: the daily digest issue of T1 actions, each with its undo link (roadmap Phase 4,
"Work: T1": "The daily digest issue lists each T1 action with its undo link").

No model. The heartbeat calls `run` on every hourly run (heartbeat.py lanes). Each run looks at
the last 7 whole UTC days, yesterday included, and opens the digest of every one of them that
had a T1 action and has no digest issue yet: the first run of a day writes the day before, every
later run finds it and writes nothing, and a day whose runs all failed is digested by the first
run that works within a week. One digest covers one whole UTC day, so no T1 action falls
between two digests. It reads, through the REST API:

    the T1 pull requests merged that day: closed pull requests into live/<slug> of a known lane
    whose merged_at is inside the day (closed pull requests by update time, every page)
    each one's added actions/<id>.json (the action id) and its card's agent at the head
    the gate/t1 score on the head (the newest mkt-control App status "pass N/10 ... #<pr>")
    control/ledger/actions.md on control-state: the newest outcome of each action id

and opens one issue titled "T1 digest <YYYY-MM-DD>" (the day it covers), assigned to
MKT_OWNER_LOGIN with an @mention so GitHub emails it, holding one table row per action:
pull request, lane, agent, action id, gate score, merged at, outcome, and the undo link
(<server>/<repo>/actions/workflows/undo-<slug>.yml, "Run workflow" with action_id <id>).
Ids, numbers and links only; no card or pull request text.

Nothing is opened when the day holds no T1 action, or when an issue with that title was opened
since the day began (so a second run opens nothing).

CLI (prints one JSON object; exit 0 done or nothing to do, 1 refused, 2 error):

    t1_digest.py run [--date YYYY-MM-DD] [--now ISO] [--dry-run] [--out FILE]
        --date: the one UTC day to digest (default: the last 7 days, from --now or the clock)
        env: GH_TOKEN (GITHUB_TOKEN with issues write and pull-requests read is enough; the
        actions ledger read needs contents read on control-state), GITHUB_REPOSITORY,
        GITHUB_SERVER_URL, MKT_OWNER_LOGIN

--dry-run builds the body (written to --out) and opens nothing. Refuses inside a Claude Code
session (ROLE, CLAUDE_CODE_REMOTE or CLAUDECODE set).
"""

import datetime
import json
import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import gate_t1, gh, github  # noqa: E402
from control import state_commit as sc  # noqa: E402

__all__ = ["TITLE", "window", "t1_prs", "ledger_outcomes", "undo_link", "build_body", "run", "main"]

TITLE = "T1 digest %s"
# Each run looks back this many whole UTC days, so a day whose hourly runs all failed is still
# digested by the first run that works within a week.
LOOKBACK_DAYS = 7
_ACTION = re.compile(r"^actions/([A-Za-z0-9][A-Za-z0-9._-]{0,63})\.json\Z")
_LOGIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}\Z")


def _parse(ts):
    try:
        return datetime.datetime.strptime(str(ts), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
    except (TypeError, ValueError):
        return None


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def window(day):
    """[day 00:00, next day 00:00) in UTC, for a datetime.date."""
    start = datetime.datetime(day.year, day.month, day.day, tzinfo=datetime.timezone.utc)
    return start, start + datetime.timedelta(days=1)


def t1_prs(prs, lanes, start, end):
    """Merged pull requests into live/<slug> of a known lane, merged inside [start, end)."""
    out = []
    for pr in prs or []:
        if not isinstance(pr, dict) or not pr.get("merged_at"):
            continue
        lane = gate_t1.lane_of_base((pr.get("base") or {}).get("ref"), lanes)
        at = _parse(pr.get("merged_at"))
        if lane is None or at is None or not (start <= at < end):
            continue
        out.append((pr, lane))
    return sorted(out, key=lambda x: x[0].get("number") or 0)


def ledger_outcomes(text):
    """{action id: outcome} from control/ledger/actions.md, the newest line of each id winning."""
    out = {}
    for line in (text or "").splitlines():
        s = line.strip()
        if not (s.startswith("|") and s.endswith("|")):
            continue
        cells = [c.strip() for c in s[1:-1].split("|")]
        if len(cells) != 9 or not re.match(r"^\d{4}-", cells[0]):
            continue
        out[cells[1]] = cells[7]
    return out


def undo_link(server, slug, lane):
    return "%s/%s/actions/workflows/undo-%s.yml" % (server.rstrip("/"), slug, gate_t1.lane_slug(lane))


def _cell(text):
    s = " ".join(str(text if text is not None else "").split()).replace("|", "/").replace("`", "'")
    return s[:120]


def build_body(rows, date, owner, server, slug):
    lines = []
    if owner and _LOGIN.match(owner):
        lines.append("@%s: the T1 actions merged on %s (UTC), each with its undo." % (owner, date))
    else:
        lines.append("The T1 actions merged on %s (UTC), each with its undo." % date)
    lines += ["", "| PR | lane | agent | action id | gate/t1 | merged at (UTC) | outcome | undo |",
              "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for r in rows:
        lines.append("| #%d | `%s` | `%s` | `%s` | %s | %s | %s | [undo-%s](%s): Run workflow, action_id `%s` |" % (
            r["pr"], r["lane"], _cell(r["agent"] or "?"), r["action_id"],
            ("%d/10" % r["score"]) if r["score"] is not None else "?", r["merged_at"],
            _cell(r["outcome"] or "not in the ledger yet"), gate_t1.lane_slug(r["lane"]),
            undo_link(server, slug, r["lane"]), r["action_id"]))
    lines += ["", "To take an action down: run the undo link with its action id, or add a takedown row "
                  "(runbooks/takedown-undo.md). Day: %s, UTC." % date]
    return "\n".join(lines) + "\n"


def _score(statuses, pr=None):
    """The score of the newest gate/t1 pass the mkt-control App posted for the pull request."""
    kind, score = gate_t1.review_result(statuses, gate_t1.control_bot(), pr)
    return score if kind == "pass" else None


def _agent(card_path, ref):
    try:
        text, _sha = github.get_file(card_path, ref)
    except (gh.GhError, github.Refused):
        return None
    agent = gate_t1._front_matter(text or "").get("agent")
    return agent if isinstance(agent, str) and re.match(r"^[a-z][a-z0-9_]{0,63}\Z", agent) else None


def _rows(day, prs, lanes, outcomes, cache):
    """The digest rows of one UTC day. cache keeps the files, statuses and cards of a pull
    request read once per run."""
    start, end = window(day)
    rows = []
    for pr, lane in t1_prs(prs, lanes, start, end):
        n = pr["number"]
        if n not in cache:
            head = (pr.get("head") or {}).get("sha") or ""
            files = github.list_pr_files(n) or []
            added = [f.get("filename") for f in files if isinstance(f, dict) and f.get("status") == "added"
                     and _ACTION.match(str(f.get("filename") or ""))]
            score = _score(github.list_statuses(head), n) if head else None
            cache[n] = [(path, score, (_agent("cards/%s.md" % _ACTION.match(path).group(1), head) if head else None))
                        for path in added]
        for path, score, agent in cache[n]:
            aid = _ACTION.match(path).group(1)
            rows.append({"pr": n, "lane": lane, "action_id": aid, "score": score, "agent": agent,
                         "merged_at": pr.get("merged_at"), "outcome": outcomes.get(aid)})
    return rows


def run(now=None, day=None, dry_run=False, out_path=None):
    """Open the digest of each whole UTC day of the last LOOKBACK_DAYS (yesterday included) that
    had a T1 action and has no digest issue yet, oldest first; with day, that day only. A day
    whose runs all failed is therefore covered by the next run that works, up to 7 days later."""
    now = now or datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
    if day is not None:
        days = [day]
    else:
        last = (now - datetime.timedelta(days=1)).date()
        days = [last - datetime.timedelta(days=i) for i in range(LOOKBACK_DAYS - 1, -1, -1)]
    for d in days:
        if window(d)[1] > now:
            raise gate_t1.Refused("the day %s has not ended yet" % d.isoformat())
    slug = gh.repo()
    server = os.environ.get("GITHUB_SERVER_URL") or "https://github.com"
    lanes = sorted(set(gate_t1.known_lanes(gate_t1.load_grants())) | set(gate_t1.lane_registry()))
    prs = gh.get(gh.repo_path("pulls"), params={"state": "closed", "sort": "updated", "direction": "desc",
                                                "per_page": 100}, paginate=True) or []
    ledger_text, _sha = sc.read(sc.LEDGERS["actions"])
    outcomes = ledger_outcomes(ledger_text)
    owner = (os.environ.get("MKT_OWNER_LOGIN") or "").strip()
    assignees = [owner] if owner and _LOGIN.match(owner) else []
    existing = None
    cache = {}
    out = {"days": [], "created": 0, "dry_run": bool(dry_run)}
    bodies = []
    for d in days:
        start, end = window(d)
        date = d.isoformat()
        title = TITLE % date
        rows = _rows(d, prs, lanes, outcomes, cache)
        res = {"title": title, "actions": len(rows), "created": False, "window": [_iso(start), _iso(end)]}
        out["days"].append(res)
        if not rows:
            continue
        body = build_body(rows, date, owner, server, slug)
        bodies.append(body)
        if dry_run:
            continue
        if existing is None:
            # A digest is opened after its day ends, so it was updated after the oldest day began.
            existing = {}
            for issue in github.list_issues("all", since=_iso(window(days[0])[0])) or []:
                if isinstance(issue, dict) and isinstance(issue.get("title"), str):
                    existing.setdefault(issue["title"], issue.get("number"))
        if title in existing:
            res["existing"] = existing[title]
            continue
        try:
            made = github.create_issue(title, body, assignees=assignees) or {}
        except gh.GhError as e:
            if not assignees or e.status != 422:
                raise
            made = github.create_issue(title, body) or {}
        existing[title] = made.get("number")
        res.update(created=True, issue=made.get("number"))
        out["created"] += 1
    if out_path and bodies:
        with open(out_path, "w", encoding="utf-8") as f:
            f.write("\n".join(bodies))
    return out


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="t1_digest.py", description="The daily digest issue of T1 actions.")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("run", help="open the digest issue of one UTC day when T1 actions merged that day")
    p.add_argument("--date", default=None, help="the UTC day YYYY-MM-DD (default: yesterday)")
    p.add_argument("--now", default=None, help="UTC time YYYY-MM-DDTHH:MM:SSZ (tests)")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help(sys.stderr)
        return 2
    try:
        gate_t1.session_guard()
        now = _parse(args.now) if args.now else None
        if args.now and now is None:
            raise gate_t1.Refused("--now must be YYYY-MM-DDTHH:MM:SSZ")
        day = None
        if args.date:
            try:
                day = datetime.datetime.strptime(args.date, "%Y-%m-%d").date()
            except ValueError:
                raise gate_t1.Refused("--date must be YYYY-MM-DD")
        res = run(now, day, args.dry_run, args.out)
    except gate_t1.Refused as e:
        sys.stderr.write("t1_digest.py: %s\n" % e)
        return 1
    except (gh.GhError, github.Refused, sc.StateError, gate_t1.GateError, OSError) as e:
        sys.stderr.write("t1_digest.py: error: %s\n" % e)
        return 2
    sys.stdout.write(json.dumps(res) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
