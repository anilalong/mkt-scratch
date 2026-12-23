#!/usr/bin/env python3
"""Write confirmed promotions to control/trust.yaml (docs/CONTRACTS.md sections 16.1 and 16.6).

The trust workflow runs this on pull_request_target closed, when the pull request was merged
with the label promotion. It reads the proposals block of the scorecard file at the merge
commit, re-checks every promotion against the ladder (control/ladder.py) and the current
control/trust.yaml, and writes each surviving promotion one level up through
control/state_commit.py, with one line in control/ledger/controls.md.

Guards, each fail closed (nothing is written, exit 1):

- MKT_BOT_LOGIN, the machine account's login, is set and a GitHub login (required, no default;
  checked before any read, and the error names the variable, never its value);
- the pull request is merged into main, carries the label promotion, and its head branch is
  control/scorecard/<date>;
- it was opened by the mkt-control App (MKT_CONTROL_BOT_LOGIN, else any [bot] login other
  than github-actions[bot]) and merged by the owner (MKT_OWNER_LOGIN; when unset, by an
  account that is neither a bot nor MKT_BOT_LOGIN);
- it changes exactly one file, ledger/scorecards/<date>.md, and every commit was authored by
  the App or the owner;
- the file holds exactly one proposals block (PROPOSALS_MARKER, then a ```yaml fence).

Per promotion (refused ones are reported, the others still apply): a known doer, never a
control, exactly one level up from the level it holds now, which must equal the level the
proposal was made from, the agent not paused, and the evidence numbers recorded in the block
meeting the L1 or L2 rule.

Also here, for the other trust writers (control-sweep and scorecard demotions):
write_level_change(), which records the ledger line first and then moves the level, so a
rerun of the same run neither doubles nor loses a change.

CLI:

    trust_apply.py --pr N [--merge-sha SHA] [--repo owner/repo]

Exit 0 every promotion applied (or already applied), 1 a guard or a promotion refused,
2 GitHub or state error. Output: one JSON summary; ids, levels and notes only.
"""

import json
import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import gh, github, ladder, switch  # noqa: E402
from control import state_commit as sc  # noqa: E402
from lib import miniyaml  # noqa: E402

__all__ = [
    "PROPOSALS_MARKER", "SCORECARD_PATH", "SCORECARD_BRANCH", "Refused", "one_line", "recorded_change", "earlier_change",
    "render_proposals", "extract_proposals", "parse_proposals", "write_level_change",
    "check_pull_request", "apply_promotions", "run",
]

PROPOSALS_MARKER = "<!-- scorecard-proposals v1 -->"
SCORECARD_PATH = re.compile(r"^ledger/scorecards/(\d{4}-\d{2}-\d{2})\.md\Z")
SCORECARD_BRANCH = re.compile(r"^control/scorecard/\d{4}-\d{2}-\d{2}\Z")
PROMOTION_KEYS = ("agent", "from", "to", "score", "first_pass_streak", "first_pass_streak_days",
                  "days_at_level", "unedited_share", "t2_merged", "forecast_error", "breaches", "evidence")
RETIREMENT_KEYS = ("agent", "active_days", "reason")
DEMOTION_KEYS = ("agent", "from", "to", "reason")


class Refused(ValueError):
    """A guard failed; nothing was written."""


def one_line(text, limit=300):
    """One line, at most limit characters, without the characters that the miniyaml subset
    cannot round-trip inside a quoted value or that would end a markdown fence."""
    s = " ".join(str(text if text is not None else "").split())
    s = s.replace("`", "'").replace('"', "'").replace("\\", "/")
    return s[:limit]


def _value(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        return ("%.4f" % v).rstrip("0").rstrip(".")
    return one_line(v)


# ---------------------------------------------------------------- the proposals block

def render_proposals(week, promotions, retirements, demotions_applied):
    """The fenced yaml block (with its marker line) that scorecard_publish.py writes and this
    script reads back. Each list item is a dict; missing keys become ""."""
    data = {"week": week}
    data["promotions"] = [{k: _value(p.get(k)) for k in PROMOTION_KEYS} for p in promotions]
    data["retirements"] = [{k: _value(r.get(k)) for k in RETIREMENT_KEYS} for r in retirements]
    data["demotions_applied"] = [{k: _value(d.get(k)) for k in DEMOTION_KEYS} for d in demotions_applied]
    body = miniyaml.dumps(data)
    back = miniyaml.loads(body)
    if back != data:
        raise Refused("the proposals block does not read back as written")
    return "%s\n```yaml\n%s```\n" % (PROPOSALS_MARKER, body)


def extract_proposals(text):
    """The yaml text of the one proposals block in a scorecard file. Raises Refused."""
    lines = str(text or "").split("\n")
    marks = [i for i, line in enumerate(lines) if line.strip() == PROPOSALS_MARKER]
    if len(marks) != 1:
        raise Refused("the scorecard file must hold exactly one proposals block (found %d)" % len(marks))
    i = marks[0] + 1
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i >= len(lines) or lines[i].strip() != "```yaml":
        raise Refused("the proposals marker is not followed by a ```yaml fence")
    body = []
    i += 1
    while i < len(lines) and lines[i].strip() != "```":
        if lines[i].lstrip().startswith("```"):
            raise Refused("the proposals block holds a nested fence")
        body.append(lines[i])
        i += 1
    if i >= len(lines):
        raise Refused("the proposals block has no closing fence")
    return "\n".join(body) + "\n"


def parse_proposals(text):
    """{"week", "promotions", "retirements", "demotions_applied"} from a scorecard file's text."""
    raw = extract_proposals(text)
    try:
        data = miniyaml.loads(raw)
    except miniyaml.MiniYamlError as e:
        raise Refused("the proposals block does not parse (%s)" % e)
    out = {"week": str(data.get("week") or "")}
    for key in ("promotions", "retirements", "demotions_applied"):
        items = data.get(key, [])
        if items == "":
            items = []
        if not isinstance(items, list) or any(not isinstance(x, dict) for x in items):
            raise Refused("%s in the proposals block must be a list of maps" % key)
        out[key] = items
    return out


# ---------------------------------------------------------------- level changes

def _ledger_text(slug=None):
    text, _sha = sc.read(sc.LEDGERS["controls"], slug=slug)
    if text is None:
        raise sc.Missing("control/ledger/controls.md does not exist on control-state")
    return text


def recorded_change(rows, run_time, event, agent):
    """(from, to) of the ledger line this run already wrote for agent, or None.
    rows come from ladder.parse_ledger; run_time is the run's fixed time column."""
    done = [r for r in rows or [] if r["time"] == run_time and r["event"] == event and r["subject"] == agent]
    return (done[-1]["from"], done[-1]["to"]) if done else None


def earlier_change(rows, run_time, event, agent, workflow, since):
    """The ledger row of an earlier run of workflow that already made this kind of change for
    agent at or after since (an aware datetime), or None. It keeps a re-run of a whole
    workflow on the same evidence from moving an agent twice."""
    for r in rows or []:
        if r["event"] == event and r["subject"] == agent and r.get("source") == workflow \
                and r["time"] != run_time and r["at"] and since and r["at"] >= since:
            return r
    return None


def write_level_change(agent, frm, to, workflow, run_time, event, text="", pr="", control="agent_evaluator",
                       slug=None):
    """Move one doer from frm to to, recorded in control/ledger/controls.md.

    The ledger line is written first, keyed by (run_time, event, agent); the level is then set
    with frm as the precondition. A rerun with the same run_time finds the line and only
    finishes the level write when the level still equals frm, so it neither doubles nor loses
    the change. Returns {"agent", "from", "to", "changed", "note"}. Raises sc.Refused when
    the level moved to something else meanwhile, sc.StateError or gh.GhError on failures.
    """
    if event not in ("promotion", "demotion"):
        raise ValueError("event must be promotion or demotion")
    done = recorded_change(ladder.parse_ledger(_ledger_text(slug)), run_time, event, agent)
    trust_text, _sha = sc.read(sc.TRUST_PATH, slug=slug)
    if trust_text is None:
        raise sc.Missing("control/trust.yaml does not exist on control-state")
    current = (ladder.parse_trust(trust_text).get(agent) or {}).get("level")
    if done:
        frm, to = done
        if current == to:
            return {"agent": agent, "from": frm, "to": to, "changed": False, "note": "already applied in this run"}
        if current != frm:
            raise sc.Refused("%s moved to %s after this run recorded %s->%s" % (agent, current or "?", frm, to))
    else:
        if current != frm:
            raise sc.Refused("%s is at %s, not %s" % (agent, current or "no level", frm))
        reason = ladder.level_change_reason(agent, frm, to, "%s: %s" % (workflow, one_line(text, 120)))
        columns = [run_time, str(pr or ""), control, event, "", reason]
        sc.update(sc.LEDGERS["controls"], lambda t: sc.ledger_append(t, columns),
                  "%s: ledger controls, %s %s" % (workflow, event, agent), slug=slug)
    res = sc.set_trust_level(agent, to, workflow, only_if_current=frm, slug=slug)
    return {"agent": agent, "from": frm, "to": to, "changed": bool(res.get("changed")), "note": "written"}


# ---------------------------------------------------------------- the pull request

def _login(user):
    return str((user or {}).get("login") or "") if isinstance(user, dict) else ""


def _is_bot(login):
    return login.endswith("[bot]")


def check_pull_request(pr, files, commits, owner=None, control_bot=None, bot_login=None):
    """The scorecard file path if the merged pull request passes every guard. Raises Refused.
    bot_login is MKT_BOT_LOGIN, with no default: without the owner, a merge passes only when the
    machine account's login is known and is not the merger's."""
    if not isinstance(pr, dict):
        raise Refused("the pull request could not be read")
    if not (pr.get("merged") is True or (pr.get("merged") is None and pr.get("merged_at"))):
        raise Refused("the pull request is not merged")
    if ((pr.get("base") or {}).get("ref")) != "main":
        raise Refused("the pull request does not target main")
    labels = [str((x or {}).get("name") or "") for x in (pr.get("labels") or []) if isinstance(x, dict)]
    if "promotion" not in labels:
        raise Refused("the pull request does not carry the label promotion")
    head = str((pr.get("head") or {}).get("ref") or "")
    if not SCORECARD_BRANCH.match(head):
        raise Refused("the head branch is not control/scorecard/<date>")
    author = _login(pr.get("user"))
    if control_bot:
        if author != control_bot:
            raise Refused("the pull request was not opened by the mkt-control App")
    elif not _is_bot(author) or author == "github-actions[bot]":
        raise Refused("the pull request was not opened by the mkt-control App")
    merger = _login(pr.get("merged_by"))
    if owner:
        if merger != owner:
            raise Refused("the pull request was not merged by the owner (MKT_OWNER_LOGIN)")
    elif not switch.valid_login(bot_login):
        raise Refused("%s is not set or not a GitHub login: without MKT_OWNER_LOGIN the merger cannot be told "
                      "from the machine account" % switch.BOT_VARIABLE)
    elif not merger or _is_bot(merger) or merger.lower() == bot_login.lower():
        raise Refused("the pull request was not merged by a person")
    paths = [str((f or {}).get("filename") or "") for f in (files or [])]
    if len(paths) != 1 or not SCORECARD_PATH.match(paths[0]):
        raise Refused("the pull request must change exactly one file, ledger/scorecards/<date>.md")
    status = str((files[0] or {}).get("status") or "")
    if status not in ("added", "modified"):
        raise Refused("the scorecard file was not added or modified")
    allowed = {author, owner or merger}
    for c in commits or []:
        who = _login((c or {}).get("author"))
        if who not in allowed:
            raise Refused("a commit in the pull request was authored by someone other than the App or the owner")
    return paths[0]


def _time(value):
    t = ladder.parse_time(value)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ") if t else sc.utc_now()


def apply_promotions(proposals, trust, number, run_time, workflow="trust", root=None, slug=None, write=True):
    """Re-check and write each promotion. Returns [{"agent", "from", "to", "applied", "note"}].

    trust is updated in place as promotions are written. With write=False nothing is sent.
    """
    results = []
    seen = set()
    for item in proposals.get("promotions") or []:
        agent = str(item.get("agent") or "")
        frm, to = str(item.get("from") or ""), str(item.get("to") or "")
        res = {"agent": agent if re.match(r"^[a-z][a-z0-9_]{0,63}\Z", agent) else "?",
               "from": frm if frm in ladder.LEVELS else "?", "to": to if to in ladder.LEVELS else "?",
               "applied": False, "note": ""}
        results.append(res)
        if agent in seen:
            res["note"] = "refused: listed twice"
            continue
        seen.add(agent)
        row = trust.get(agent) or {}
        rerun = (write and row.get("level") == to and frm in ladder.LEVELS and ladder.level_up(frm) == to
                 and not ladder.is_control(agent, root))
        if not rerun:
            ok, note = ladder.check_promotion(agent, to, trust, metrics=item, score=item.get("score"),
                                              frm=frm, root=root)
            if not ok:
                res["note"] = "refused: %s" % note
                continue
            if not write:
                res["applied"] = True
                res["note"] = note
                continue
        # On a rerun of this job the agent already holds `to`: write_level_change finds this
        # run's ledger line and reports it, or refuses when another run moved the level.
        try:
            out = write_level_change(agent, frm, to, workflow, run_time, "promotion",
                                     "scorecard PR #%d merged" % number, pr=number, slug=slug)
        except sc.Refused as e:
            res["note"] = "refused: %s" % e
            continue
        res["applied"] = True
        res["note"] = out["note"] if rerun else note
        trust[agent] = dict(row, level=to)
    return results


def run(number, merge_sha=None, owner=None, control_bot=None, bot_login=None, slug=None, root=None):
    """The whole trust job. Returns (exit code, summary dict)."""
    pr = github.get_pr(number, slug)
    files = github.list_pr_files(number, slug)
    commits = github.list_pr_commits(number, slug)
    path = check_pull_request(pr, files, commits, owner, control_bot, bot_login)
    sha = str(pr.get("merge_commit_sha") or merge_sha or "")
    if not re.match(r"^[0-9a-f]{40}\Z", sha):
        raise Refused("the merge commit is unknown")
    text, _blob = github.get_file(path, sha, slug)
    if text is None:
        raise Refused("the scorecard file is not in the merge commit")
    proposals = parse_proposals(text)
    trust_text, _sha = sc.read(sc.TRUST_PATH, slug=slug)
    if trust_text is None:
        raise sc.Missing("control/trust.yaml does not exist on control-state")
    trust = ladder.parse_trust(trust_text)
    results = apply_promotions(proposals, trust, int(number), _time(pr.get("merged_at")), root=root, slug=slug)
    refused = [r for r in results if not r["applied"]]
    summary = {"pr": int(number), "file": path, "week": proposals["week"] if re.match(r"^\d{4}-w\d{2}\Z", proposals["week"]) else "?",
               "promotions": results}
    return (1 if refused else 0), summary


def _summary_lines(summary):
    lines = ["trust: pull request #%s, %s" % (summary.get("pr"), summary.get("file", ""))]
    for r in summary.get("promotions") or []:
        lines.append("- %s %s->%s: %s" % (r["agent"], r["from"] or "?", r["to"] or "?",
                                          "applied" if r["applied"] else r["note"]))
    if not summary.get("promotions"):
        lines.append("- no promotions in the block")
    return lines


def _write_step_summary(lines):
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
    ap = argparse.ArgumentParser(prog="trust_apply.py", description="Write confirmed promotions to control/trust.yaml.")
    ap.add_argument("--pr", required=True, help="the merged scorecard pull request number")
    ap.add_argument("--merge-sha", default=os.environ.get("MERGE_SHA", ""))
    ap.add_argument("--repo", default=None)
    args = ap.parse_args(argv)
    try:
        number = int(str(args.pr).strip())
    except ValueError:
        sys.stderr.write("trust_apply.py: --pr must be a number\n")
        return 2
    owner = (os.environ.get("MKT_OWNER_LOGIN") or "").strip() or None
    control_bot = (os.environ.get("MKT_CONTROL_BOT_LOGIN") or "").strip() or None
    try:
        bot_login = switch.require_login(switch.BOT_VARIABLE)
    except switch.LoginError as e:
        sys.stderr.write("trust_apply.py: refused: %s\n" % e)
        _write_step_summary(["trust: refused: %s" % e])
        return 1
    try:
        code, summary = run(number, args.merge_sha, owner, control_bot, bot_login, args.repo)
    except (Refused, github.Refused, sc.Refused, ladder.TrustError) as e:
        sys.stderr.write("trust_apply.py: refused: %s\n" % e)
        _write_step_summary(["trust: refused: %s" % e])
        return 1
    except (sc.StateError, gh.GhError) as e:
        sys.stderr.write("trust_apply.py: error: %s\n" % e)
        return 2
    _write_step_summary(_summary_lines(summary))
    sys.stdout.write(json.dumps(summary, indent=2) + "\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
