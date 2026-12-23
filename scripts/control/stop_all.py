#!/usr/bin/env python3
"""Job `stop` of the kill workflow: STOP ALL, as the Chief of Staff and the Budget Controller.

Two subcommands, so each token does one thing:

    stop_all.py close [--out .mkt/kill/closed.json]
        GH_TOKEN = GITHUB_TOKEN (pull-requests write). Closes the open pull requests that hold
        an external action and fall under the kill row, each with a comment that links the run.
    stop_all.py ledger [.mkt/kill/closed.json]
        GH_TOKEN = the mkt-control App token. One line per closed pull request, plus one summary
        line, in control/ledger/controls.md on control-state.

The kill row comes from KILL_SCOPE, KILL_TARGET and KILL_AGENTS (the dispatch inputs, passed
through env) and is checked with the same rules as kill_apply.py. KILL_AT is the time the
commit job wrote the row; each close is printed with its delay after it (the drill target is
5 minutes).

Which pull requests close (docs/CONTRACTS.md sections 7 and 16.1):

- open, into main or into live/<slug> (a T1 pull request), from a branch under claude/;
- holding an external action: a file under actions/ ending in .json that the pull request
  adds or changes (not one it removes), or the label T3;
- scope all: every such pull request. Any other scope: those whose result card agent (the
  `agent:` line of a cards/*.md the pull request adds or changes, read at its head commit)
  is covered by the row under lib.killswitch.matches. A pull request with no readable card
  is closed under any row (fail closed).

Exit codes: 0 done, 1 refused (bad kill row), 2 error (GitHub; the run continues with the
other pull requests and reports every failure).
"""

import datetime
import json
import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import REPO_ROOT  # noqa: E402
from control import gh, github, state_commit  # noqa: E402
from control import kill_apply  # noqa: E402
from lib import cards, killswitch, miniyaml, spec  # noqa: E402

__all__ = ["holds_action", "card_paths", "card_agent", "in_scope", "select", "close_all", "ledger_rows",
           "write_ledger", "main"]

WORKFLOW = "kill"
# T1 pull requests target live/<slug> (docs/CONTRACTS.md section 23): STOP ALL closes them too.
LIVE_PREFIX = "live/"
LEDGER_CONTROL = "chief_of_staff"
DEFAULT_OUT = os.path.join(".mkt", "kill", "closed.json")


def _parse_ts(value):
    if not isinstance(value, str) or not value.strip():
        return None
    s = value.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


def _iso(dt):
    return dt.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _labels(pr):
    return [l.get("name") for l in (pr.get("labels") or []) if isinstance(l, dict)]


def holds_action(pr, files):
    """(True, why) when the pull request holds an external action, else (False, "")."""
    for f in files or []:
        if not isinstance(f, dict):
            continue
        name = f.get("filename") or ""
        if name.startswith("actions/") and name.endswith(".json") and f.get("status") != "removed":
            return True, name
    if "T3" in _labels(pr):
        return True, "label T3"
    return False, ""


def card_paths(files):
    out = []
    for f in files or []:
        if not isinstance(f, dict):
            continue
        name = f.get("filename") or ""
        if re.match(r"^cards/[^/]+\.md\Z", name) and f.get("status") != "removed":
            out.append(name)
    return out


def card_agent(text):
    """The agent id in a result card's front matter, or "" when it cannot be read."""
    try:
        front, _body = cards.split_front_matter(text or "")
        data = miniyaml.loads(front)
    except (ValueError, miniyaml.MiniYamlError):
        return ""
    agent = data.get("agent") if isinstance(data, dict) else ""
    return agent.strip() if isinstance(agent, str) else ""


def in_scope(row, agents, root=None):
    """True when the kill row covers a pull request whose cards name these agents."""
    if row["scope"] == "all":
        return True
    if not agents:
        return True  # no readable card: fail closed
    root = root or REPO_ROOT

    def pod_of(a):
        return spec.pod_of(a, root)

    norm = {"scope": row["scope"], "target": row["target"],
            "agents": [a for a in (row.get("agents") or "").split(",") if a]}
    return any(killswitch.matches(norm, a, pod_of) for a in agents)


def select(row, prs, files_of, card_text_of, root=None):
    """Decide each open pull request. Returns (to_close, skipped, errors).

    files_of(n) -> list of PR files; card_text_of(path, sha) -> text or None. Both may raise
    gh.GhError, which marks that pull request as an error.
    """
    to_close, skipped, errors = [], [], []
    for pr in sorted([p for p in prs or [] if isinstance(p, dict)], key=lambda p: p.get("number") or 0):
        n = pr.get("number")
        head = pr.get("head") or {}
        ref = head.get("ref") or ""
        if not isinstance(n, int):
            continue
        base = str((pr.get("base") or {}).get("ref") or "")
        if pr.get("state", "open") != "open" or not (base == "main" or base.startswith(LIVE_PREFIX)) \
                or not ref.startswith("claude/"):
            skipped.append({"pr": n, "why": "not an open claude/ pull request into main or live/"})
            continue
        try:
            files = files_of(n)
            held, why = holds_action(pr, files)
            if not held:
                skipped.append({"pr": n, "why": "no external action"})
                continue
            agents = []
            if row["scope"] != "all":
                for path in card_paths(files):
                    a = card_agent(card_text_of(path, head.get("sha") or ref))
                    if a and a not in agents:
                        agents.append(a)
            if in_scope(row, agents, root):
                to_close.append({"pr": n, "why": why, "agents": agents})
            else:
                skipped.append({"pr": n, "why": "card agent outside the kill row"})
        except gh.GhError as e:
            errors.append({"pr": n, "error": "unreadable (%s)" % (e.status or "no status")})
    return to_close, skipped, errors


def close_comment(row, run_url):
    what = "scope all (STOP ALL)" if row["scope"] == "all" else "scope %s %s" % (row["scope"], row["target"] or "")
    lines = [
        "<!-- kill -->",
        "Closed by the `kill` workflow: a kill row with %s was written to `control/kill.yaml` on "
        "`control-state`, and this pull request holds an external action." % what.strip(),
    ]
    if run_url:
        lines.append("Run: %s" % run_url)
    lines.append("Do not perform the action. Reopen this pull request only after the kill row is cleared "
                 "(`runbooks/kill.md`, Undo).")
    return "\n\n".join(lines) + "\n"


def close_all(row, run_url="", kill_at="", slug=None, now=None):
    """Select and close. Returns the result dict written to closed.json. Every open pull request is
    listed: those into main and the T1 pull requests into live/<slug>."""
    prs = github.list_prs("open", slug=slug) or []

    def files_of(n):
        return github.list_pr_files(n, slug) or []

    def card_text_of(path, ref):
        try:
            text, _sha = github.get_file(path, ref, slug)
        except github.Refused:
            return None  # not a UTF-8 file: no agent, so the row covers it (fail closed)
        return text

    to_close, skipped, errors = select(row, prs, files_of, card_text_of)
    since = _parse_ts(kill_at)
    closed = []
    comment = close_comment(row, run_url)
    for item in to_close:
        try:
            resp = github.close_pr(item["pr"], comment, slug) or {}
        except (gh.GhError, github.Refused) as e:
            errors.append({"pr": item["pr"], "error": "not closed (%s)" % (getattr(e, "status", None) or
                                                                            e.__class__.__name__)})
            continue
        at = _parse_ts(resp.get("closed_at")) or (now or datetime.datetime.now(datetime.timezone.utc))
        entry = dict(item, closed_at=_iso(at))
        if since is not None:
            entry["seconds_after_kill"] = int((at - since).total_seconds())
        closed.append(entry)
    return {"version": 1, "row": {k: row[k] for k in ("scope", "target", "agents")}, "kill_at": kill_at or "",
            "run_url": run_url or "", "closed": closed, "skipped": skipped, "errors": errors,
            "finished_at": _iso(now or datetime.datetime.now(datetime.timezone.utc))}


def ledger_rows(result, run_id=""):
    """The control/ledger/controls.md rows (time, PR, control, event, edited, reason) for a result."""
    row = result.get("row") or {}
    label = "kill %s%s" % (row.get("scope") or "?", (" " + row["target"]) if row.get("target") else "")
    run = ("; run %s" % run_id) if run_id and str(run_id).isdigit() else ""
    rows = []
    for c in result.get("closed") or []:
        rows.append([c.get("closed_at") or "", str(c.get("pr")), LEDGER_CONTROL, "stop-all-closed", "",
                     "%s%s" % (label, run)])
    rows.append([result.get("finished_at") or "", "", LEDGER_CONTROL, "stop-all", "",
                 "%s; %d closed, %d errors%s" % (label, len(result.get("closed") or []),
                                                 len(result.get("errors") or []), run)])
    return rows


def write_ledger(result, run_id="", slug=None):
    out = []
    for cols in ledger_rows(result, run_id):
        out.append(state_commit.append_ledger_line("controls", cols, WORKFLOW, slug=slug))
    return out


def _summary(lines):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except OSError:
        pass


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="stop_all.py", description="STOP ALL for the kill workflow.")
    ap.add_argument("--repo", default=None, help="owner/repo (default: GITHUB_REPOSITORY)")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("close", help="close the open pull requests that hold an external action")
    p.add_argument("--scope", default=os.environ.get("KILL_SCOPE", ""))
    p.add_argument("--target", default=os.environ.get("KILL_TARGET", ""))
    p.add_argument("--agents", default=os.environ.get("KILL_AGENTS", ""))
    p.add_argument("--kill-at", default=os.environ.get("KILL_AT", ""))
    p.add_argument("--out", default=DEFAULT_OUT)
    p = sub.add_parser("ledger", help="write the ledger lines for a close result")
    p.add_argument("result", nargs="?", default=DEFAULT_OUT)
    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help(sys.stderr)
        return 2
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    server = (os.environ.get("GITHUB_SERVER_URL") or "https://github.com").rstrip("/")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    run_url = ("%s/%s/actions/runs/%s" % (server, repo, run_id)) if (repo and run_id.isdigit()) else ""

    if args.cmd == "close":
        try:
            req = kill_apply.validate("add", args.scope, args.target, args.agents, "stop all")
        except kill_apply.Refused as e:
            sys.stderr.write("stop_all.py: refused: %s\n" % e)
            return 1
        try:
            result = close_all(req, run_url, args.kill_at, slug=args.repo)
        except (gh.GhError, github.Refused) as e:
            sys.stderr.write("stop_all.py: %s\n" % e)
            return 2
        d = os.path.dirname(args.out)
        if d:
            os.makedirs(d, exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2, sort_keys=True)
            f.write("\n")
        lines = ["STOP ALL, kill row scope %s%s, written at %s" % (req["scope"],
                 (" target " + req["target"]) if req["target"] else "", args.kill_at or "(unknown)")]
        for c in result["closed"]:
            delay = c.get("seconds_after_kill")
            lines.append("closed PR %d at %s%s (%s)" % (c["pr"], c["closed_at"],
                         (", %d s after the kill row" % delay) if delay is not None else "", c["why"]))
        for s in result["skipped"]:
            lines.append("left open PR %d: %s" % (s["pr"], s["why"]))
        for e in result["errors"]:
            lines.append("ERROR PR %d: %s" % (e["pr"], e["error"]))
        if not result["closed"]:
            lines.append("no open pull request held an external action under this row")
        sys.stdout.write("\n".join(lines) + "\n")
        _summary(["### STOP ALL", ""] + ["- " + l for l in lines])
        return 2 if result["errors"] else 0

    try:
        with open(args.result, encoding="utf-8") as f:
            result = json.load(f)
        if not isinstance(result, dict) or result.get("version") != 1:
            raise ValueError("not a stop_all result")
    except (OSError, ValueError) as e:
        sys.stderr.write("stop_all.py: cannot read the close result (%s)\n" % e.__class__.__name__)
        return 2
    try:
        written = write_ledger(result, run_id, slug=args.repo)
    except state_commit.Refused as e:
        sys.stderr.write("stop_all.py: refused: %s\n" % e)
        return 1
    except (state_commit.StateError, gh.GhError) as e:
        sys.stderr.write("stop_all.py: ledger write failed: %s\n" % e)
        return 2
    sys.stdout.write("ledger lines: %d written, %d already there\n"
                     % (sum(1 for w in written if w.get("changed")), sum(1 for w in written if not w.get("changed"))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
