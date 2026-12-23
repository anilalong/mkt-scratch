#!/usr/bin/env python3
"""The no-model collect job of the scorecard workflow (docs/CONTRACTS.md sections 16.1 and 16.6).

Runs on a checkout of main with full history and GITHUB_TOKEN (contents, pull requests and
statuses read). It gathers the evidence the agent_evaluator scores from, and the numbers the
ladder rules need, into one JSON file. No text from a card, a pull request or an input enters
it: ids, counts, times and levels only.

Sources:

- design/spec.json performance.scorecard and scorecardProfiles: the profiles and weights
  (control/verdict.py profile_of and profile_dimensions).
- control/trust.yaml and control/ledger/controls.md on control-state.
- Result cards merged into main in the last 7 days (first-parent history of main).
- Pull requests into main from claude/ branches closed in the lookback window (default 56
  days), each attributed to the agents of the result cards it changed (read from git
  objects of the fetched head, never checked out). A card that names a brief counts for the
  brief's owner (the brief on main, else at the head), not for the agent the card names; a
  card whose agent differs is listed under card_owner_mismatches and in errors (ids only).
- The ledger: `merged` lines (edited true or false, CONTRACTS 16.5), `block` and
  `overturned` lines, `sla-miss` lines, and the promotion, demotion and freeze lines.
- control/check commit statuses on the head of each claude/ pull request open now or closed
  in the last 7 days: failures (state failure; an error is a check that did not run),
  detection latency (the first success or failure minus the later of the PR's creation and
  its head commit's committer time) and the 4-hour SLA (an error is not a result: the head
  stays open, then missed).
- memory/enable-list.yaml history on main: the paused intervals that stop the L0 clock.
- The control-state history in the checkout (fetched from the remote, best effort): the times
  of the commits "control-sweep: state.json sweep watermark", one per daily sweep applied in
  full. Without that history "sweep" says so and scripts/scorecard.py scores no sweep slots.
- The first wake of an awake doer whose control/trust.yaml row has no first_wake: the
  first-parent commit on main that added .claude/agents/<id>.md (its date in MKT_TZ). The
  clock then runs from that date, and an error line asks the owner to run
  scripts/set_first_wake.sh; with no such commit the clock does not run (an error line too).

Definitions:

- An output is a closed claude/ pull request; it is first-pass when it was merged and the
  ledger has no block line for it. A pull request closed unmerged with the label stale (the
  sweep's 72-hour close) or by STOP ALL (a stop-all-closed ledger line) is not a gate result:
  it neither counts nor breaks the streak. Nor is a blind rerun, merged or closed: it replays
  an output that already counted, so it is not in the streak or the unedited share either
  (CONTRACTS.md 16.6). A pull request is a rerun only when its branch is
  claude/rerun/<date>/<brief_id> and it changes nothing outside that brief's rerun scope
  (lib.paths.rerun_scope_errors); any other claude/rerun/ pull request is an ordinary gate
  result. The streak counts first-pass outputs back from the
  newest and stops at the first that is not (a block, or a pull request the owner closed);
  streak_days is the span of the streak.
- unedited_share is unedited merges over merges with a ledger merged line, for T2 pull
  requests merged since the agent reached its level (level_since: the newest promotion or
  demotion line to that level, first_wake for L0, else unknown).
- breaches are freeze, demotion and breach ledger lines naming the agent since level_since
  (the last 28 days when level_since is unknown).
- false_block_rate per control is overturned pull requests over blocked pull requests of
  that control; for control/check overall (7 and 28 days) it is the same over every control:
  pull requests with a block line in the window, and of those the ones with an overturned
  line. Both come from the ledger, so a blocked pull request that stays open counts once.

The facts scripts/scorecard.py computes the scores from (CONTRACTS.md 16.10), still ids,
numbers and times only:

- cards: the result cards of the week (card id, path, agent, brief id, status, tier, the time
  and MKT_TZ date of the newest first-parent commit on main that changed it, and the closed
  claude/ pull requests that changed it).
- prs: every closed claude/ pull request of the lookback window (number, agents, card ids,
  merged, time, T2, rerun, skipped as a stale or STOP ALL close or a claude/rerun/ pull
  request, blocked, edited, head).
- ledger: the block, overturned, demotion, breach, no-verdict and freeze lines of the lookback
  window, with the rule ids of a block line and the short head of a block or overturned line;
  never a reason text.
- sweep: whether the control-state history was found and the sweep watermark commit times.

Output directory (default .mkt/scorecard/), uploaded as the artifact scorecard-collect:
collect.json. The next step, scripts/scorecard.py compute, adds scores.json and vars.json (the
values of .github/control/prompts/scorecard.md). GITHUB_OUTPUT gets week=YYYY-wWW and
date=YYYY-MM-DD.

CLI:

    scorecard_collect.py [--out .mkt/scorecard] [--repo-dir .] [--main-ref HEAD] [--now ISO]
                         [--lookback-days 56] [--remote origin] [--repo owner/repo]

Exit 0 written, 2 when it cannot run (no trust.yaml, git or GitHub failure).
"""

import datetime
import json
import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import REPO_ROOT  # noqa: E402
from control import gh, github, ladder, verdict  # noqa: E402
from control import state_commit as sc  # noqa: E402
from control import sweep_scan as git_lib  # noqa: E402
from lib import cards, miniyaml, paths, runclock, spec  # noqa: E402

__all__ = [
    "LOOKBACK_DAYS", "SLA_HOURS", "CollectError", "iso_week", "profiles", "awake_agents", "pause_intervals",
    "merged_cards", "closed_prs", "attribute_prs", "agent_metrics", "control_metrics", "check_statuses",
    "card_facts", "pr_facts", "ledger_facts", "sweep_history", "collect", "write_outputs",
]

LOOKBACK_DAYS = 56
SLA_HOURS = 4
CHECK_CONTEXT = "control/check"
_CARD = re.compile(r"^cards/[^/]+\.md\Z")
# Branches of the /rerun skill (CONTRACTS.md section 20): not gate results (16.6).
RERUN_PREFIX = "claude/rerun/"
_AGENT_FILE = re.compile(r"^\.claude/agents/([a-z][a-z0-9_]*)\.md\Z")
_SHA = re.compile(r"^[0-9a-f]{40}\Z")
_RULE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}\Z")
_BLOCK_RULES = re.compile(r"^rules:\s*([^;]*)")
_BLOCK_HEAD = re.compile(r";\s*head ([0-9a-f]{7,40})\s*$")
_OVERTURN_HEAD = re.compile(r"^head ([0-9a-f]{7,40}):")
LEDGER_EVENTS = ("block", "overturned", "demotion", "breach", "no-verdict", "freeze")
SWEEP_COMMIT = "control-sweep: state.json sweep watermark"
STATE_BRANCH = "control-state"


class CollectError(Exception):
    """The collect job cannot run."""


def _iso(t):
    return t.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if t else None


def iso_week(d):
    y, w, _ = d.isocalendar()
    return "%04d-w%02d" % (y, w)


def profiles(root=None):
    """{profile name: {dimension: weight}} for the three profiles of the design."""
    return {name: verdict.profile_dimensions(name, root) for name in ("default", "producer", "control")}


# ---------------------------------------------------------------- git sources

def awake_agents(repo, main_sha, root=None):
    """Agent ids with a file in .claude/agents/ at main."""
    p = git_lib.git(repo, ["ls-tree", "--name-only", "-z", main_sha, ".claude/agents/"], check=False)
    out = []
    ids = set(spec.agent_ids(root or REPO_ROOT))
    for name in p.stdout.decode("utf-8", "replace").split("\0"):
        m = _AGENT_FILE.match(name)
        if m and m.group(1) in ids:
            out.append(m.group(1))
    return sorted(out)


def pause_intervals(repo, main_sha, root=None):
    """{agent: [(start date, end date or None)]} from the paused list of memory/enable-list.yaml
    over main's first-parent history (commit times are GitHub's merge times)."""
    log = git_lib.git(repo, ["log", "--first-parent", "--reverse", "--format=%H %cI", main_sha, "--",
                             "memory/enable-list.yaml"], check=False).stdout.decode("utf-8")
    open_since = {}
    out = {}
    for line in log.splitlines():
        sha, _, when = line.partition(" ")
        t = ladder.parse_time(when)
        data = git_lib.show(repo, sha, "memory/enable-list.yaml")
        if t is None or data is None:
            continue
        try:
            paused = miniyaml.loads(data.decode("utf-8", "replace")).get("paused") or []
        except miniyaml.MiniYamlError:
            continue
        paused = set(p for p in paused if isinstance(p, str)) if isinstance(paused, list) else set()
        d = t.date()
        for agent in paused:
            if agent not in open_since:
                open_since[agent] = d
        for agent in list(open_since):
            if agent not in paused:
                out.setdefault(agent, []).append((open_since.pop(agent), d))
    for agent, start in open_since.items():
        out.setdefault(agent, []).append((start, None))
    return out


def _card_fields(text, root=None):
    try:
        fm, _body = cards.split_front_matter(text)
        data = miniyaml.loads(fm)
    except (ValueError, miniyaml.MiniYamlError):
        return None
    agent = str(data.get("agent") or "").strip()
    if agent not in spec.agent_ids(root or REPO_ROOT):
        return None
    try:
        conf = float(str(data.get("confidence") or "").strip())
    except ValueError:
        conf = None
    brief = str(data.get("brief_id") or "")
    return {"agent": agent,
            "brief_id": brief if re.match(r"^(B-\d{4}w\d{2}-\d{2}|none)\Z", brief) else "?",
            "tier": data.get("tier") if data.get("tier") in ("T0", "T1", "T2", "T3") else "?",
            "status": data.get("status") if data.get("status") in ("done", "failed", "no-brief", "duplicate") else "?",
            "confidence": conf if conf is not None and 0 <= conf <= 1 else None,
            "instruction_found": str(data.get("instruction_found") or "") == "yes",
            "first_run": str(data.get("first_run") or "") == "yes"}


def brief_owner(repo, shas, brief_id, root=None):
    """The owner of briefs/<brief_id>.md at the first of shas that has it (an agent id of the
    design), or None."""
    if not cards.BRIEF_ID_RE.match(str(brief_id or "")):
        return None
    for sha in shas:
        if not sha:
            continue
        data = git_lib.show(repo, sha, "briefs/%s.md" % brief_id)
        if data is None or len(data) > git_lib.MAX_TEXT_BYTES:
            continue
        try:
            fm, _body = cards.split_front_matter(data.decode("utf-8", "replace"))
            owner = str(miniyaml.loads(fm).get("owner") or "").strip()
        except (ValueError, miniyaml.MiniYamlError, AttributeError):
            continue
        if owner in spec.agent_ids(root or REPO_ROOT):
            return owner
    return None


def merged_cards(repo, main_sha, since, root=None, errors=None):
    """Card fields of the result cards added or changed on main since `since`. A card that names
    a brief is attributed to the brief's owner; card_agent keeps the agent the card names."""
    base = git_lib.first_parent_base(repo, main_sha, since)
    if base == main_sha:
        return []
    out = []
    for status, path in git_lib.changed(repo, base, main_sha, ["cards"]):
        if status not in ("A", "M") or not _CARD.match(path):
            continue
        data = git_lib.show(repo, main_sha, path)
        if data is None or len(data) > git_lib.MAX_TEXT_BYTES:
            continue
        fields = _card_fields(data.decode("utf-8", "replace"), root)
        if fields:
            fields["path"] = path
            fields["card_agent"] = fields["agent"]
            owner = brief_owner(repo, [main_sha], fields["brief_id"], root)
            if owner and owner != fields["agent"]:
                fields["agent"] = owner
                if errors is not None:
                    errors.append("%s names agent %s, not %s, the owner of briefs/%s.md; it counts for %s"
                                  % (path, fields["card_agent"], owner, fields["brief_id"], owner))
            out.append(fields)
    return out


# ---------------------------------------------------------------- GitHub sources

def closed_prs(since, slug=None, max_pages=20):
    """Closed pull requests into main updated since `since`, newest update first."""
    return git_lib.closed_prs_since(since, slug, max_pages)


def _pr_summary(pr):
    head = pr.get("head") or {}
    base = pr.get("base") or {}
    labels = [str((x or {}).get("name") or "") for x in (pr.get("labels") or []) if isinstance(x, dict)]
    ref = str(head.get("ref") or "")
    # A rerun only by branch name until attribute_prs has read what the pull request changes.
    return {"pr": pr.get("number"), "head_ref": ref, "stale": "stale" in labels,
            "rerun": paths.rerun_brief(ref) is not None,
            "head_sha": head.get("sha") if _SHA.match(str(head.get("sha") or "")) else None,
            "base_sha": base.get("sha") if _SHA.match(str(base.get("sha") or "")) else None,
            "created_at": ladder.parse_time(pr.get("created_at")),
            "closed_at": ladder.parse_time(pr.get("closed_at")),
            "merged_at": ladder.parse_time(pr.get("merged_at")),
            "t2": "T2" in labels, "t3": "T3" in labels}


def _pr_cards(repo, base, head, main_sha, root=None):
    """(agents, card ids, mismatches) of the result cards a pull request adds or changes. A card
    that names a brief counts for the brief's owner (on main, else at the head)."""
    found, ids, mismatches = set(), [], []
    for status, path in git_lib.changed(repo, base, head, ["cards"], three_dot=True):
        if status not in ("A", "M") or not _CARD.match(path):
            continue
        ids.append(path[len("cards/"):-3])
        data = git_lib.show(repo, head, path)
        if data is None or len(data) > git_lib.MAX_TEXT_BYTES:
            continue
        fields = _card_fields(data.decode("utf-8", "replace"), root)
        if not fields:
            continue
        owner = brief_owner(repo, [main_sha, head], fields["brief_id"], root)
        agent = owner or fields["agent"]
        if owner and owner != fields["agent"]:
            mismatches.append({"card": path[len("cards/"):-3], "card_agent": fields["agent"], "owner": owner})
        found.add(agent)
    return sorted(found), sorted(ids), mismatches


def attribute_prs(repo, main_sha, prs, remote="origin", slug=None, root=None, errors=None):
    """Set pr["agents"] for each pull request summary from the result cards at its head (each
    card counted for its brief's owner), pr["card_owner_mismatches"], and pr["rerun"]: true only
    for a claude/rerun/<date>/<brief_id> pull request that stays in that brief's rerun scope."""
    refspecs = ["+refs/pull/%d/head:refs/scorecard/pr/%d" % (p["pr"], p["pr"]) for p in prs
                if p["head_sha"] and not git_lib.resolve(repo, p["head_sha"])]
    if refspecs and not git_lib.fetch(repo, remote, refspecs):
        for spec_ in refspecs:
            git_lib.fetch(repo, remote, [spec_])
    for p in prs:
        p["agents"] = []
        p["cards"] = []
        p["card_owner_mismatches"] = []
        claimed_rerun, p["rerun"] = bool(p.get("rerun")), False
        head = p["head_sha"]
        if not head or not git_lib.resolve(repo, head):
            if errors is not None:
                errors.append("pull request %s: its head could not be read" % p["pr"])
            continue
        base = p["base_sha"] if p["base_sha"] and git_lib.resolve(repo, p["base_sha"]) else main_sha
        try:
            p["agents"], p["cards"], p["card_owner_mismatches"] = _pr_cards(repo, base, head, main_sha, root)
            if claimed_rerun:
                changed = [path for _status, path in git_lib.changed(repo, base, head, three_dot=True)]
                outside = paths.rerun_scope_errors(p["head_ref"], changed)
                p["rerun"] = not outside
                if outside and errors is not None:
                    errors.append("pull request %s: a claude/rerun/ branch that changes %d path(s) outside its rerun "
                                  "scope; it counts as an ordinary gate result" % (p["pr"], len(outside)))
        except git_lib.ScanError:
            p["agents"] = []
        if not p["agents"]:
            try:
                files = github.list_pr_files(p["pr"], slug) or []
            except gh.GhError:
                files = []
            found = set()
            ids = set(p["cards"])
            for f in files:
                path = str((f or {}).get("filename") or "")
                if _CARD.match(path) and (f or {}).get("status") != "removed":
                    data = git_lib.show(repo, head, path)
                    if data is not None and len(data) <= git_lib.MAX_TEXT_BYTES:
                        fields = _card_fields(data.decode("utf-8", "replace"), root)
                        if fields:
                            owner = brief_owner(repo, [main_sha, head], fields["brief_id"], root)
                            if owner and owner != fields["agent"]:
                                p["card_owner_mismatches"].append({"card": path[len("cards/"):-3],
                                                                   "card_agent": fields["agent"], "owner": owner})
                            found.add(owner or fields["agent"])
                            ids.add(path[len("cards/"):-3])
            p["agents"] = sorted(found)
            p["cards"] = sorted(ids)
        if p["card_owner_mismatches"] and errors is not None:
            for m in p["card_owner_mismatches"]:
                errors.append("pull request %s: cards/%s.md names agent %s, not %s, the brief's owner; it counts for %s"
                              % (p["pr"], m["card"], m["card_agent"], m["owner"], m["owner"]))
    return prs


def check_statuses(statuses, created_at, now, pushed_at=None):
    """control/check numbers for one head: {"failed", "errored", "final_at", "start_at",
    "latency_hours", "sla": "met" | "missed" | "open"}.

    The SLA clock starts at the later of the PR's creation and the head commit's time (when
    the work was there to check), not at the first status. It stops at the first success or
    failure; an error is a check that did not run, so it is neither a result nor a failure."""
    rows = [s for s in (statuses or []) if isinstance(s, dict) and s.get("context") == CHECK_CONTEXT]
    times = [(ladder.parse_time(s.get("created_at")), s.get("state")) for s in rows]
    times = sorted([(t, st) for t, st in times if t is not None], key=lambda x: x[0])
    failed = any(st == "failure" for _t, st in times)
    errored = any(st == "error" for _t, st in times)
    starts = [t for t in (created_at, pushed_at) if t is not None]
    start = max(starts) if starts else (times[0][0] if times else None)
    final = next((t for t, st in times if st in ("success", "failure")), None)
    latency = round(max(0.0, (final - start).total_seconds()) / 3600.0, 2) if final and start else None
    if final is not None:
        sla = "met" if latency is not None and latency <= SLA_HOURS else "missed"
    else:
        sla = "missed" if start and (now - start).total_seconds() > SLA_HOURS * 3600 else "open"
    return {"failed": failed, "errored": errored, "start_at": _iso(start), "final_at": _iso(final),
            "latency_hours": latency, "sla": sla}


def head_time(repo, sha):
    """The committer time of a commit in the local repository (aware UTC), or None."""
    if not sha or not git_lib.resolve(repo, sha):
        return None
    p = git_lib.git(repo, ["log", "-1", "--format=%cI", sha], check=False)
    return ladder.parse_time(p.stdout.decode("utf-8").strip()) if p.returncode == 0 else None


def first_wake_from_git(repo, main_sha, agent, tz):
    """The date (in tz) of the first-parent commit on main that added .claude/agents/<agent>.md,
    or None."""
    p = git_lib.git(repo, ["log", "--first-parent", "--diff-filter=A", "--reverse", "--format=%cI", main_sha,
                           "--", ".claude/agents/%s.md" % agent], check=False)
    lines = p.stdout.decode("utf-8").split() if p.returncode == 0 else []
    t = ladder.parse_time(lines[0]) if lines else None
    return t.astimezone(tz).date().isoformat() if t else None


# ---------------------------------------------------------------- metrics

def _median(values):
    v = sorted(values)
    if not v:
        return None
    m = len(v) // 2
    return round(v[m] if len(v) % 2 else (v[m - 1] + v[m]) / 2.0, 2)


def _p90(values):
    v = sorted(values)
    if not v:
        return None
    return round(v[min(len(v) - 1, int(round(0.9 * (len(v) - 1))))], 2)


def _rate(num, den):
    return round(float(num) / den, 4) if den else None


def _ledger_index(rows):
    idx = {"merged": {}, "blocks": {}, "overturned": {}, "stop_all": set()}
    for r in rows:
        if r["pr"] is None:
            continue
        if r["event"] == "merged":
            idx["merged"][r["pr"]] = r
        elif r["event"] == "block":
            idx["blocks"].setdefault(r["pr"], []).append(r)
        elif r["event"] == "overturned":
            idx["overturned"].setdefault(r["pr"], []).append(r)
        elif r["event"] == "stop-all-closed":
            idx["stop_all"].add(r["pr"])
    return idx


def _level_since(agent, level, first_wake, rows):
    t = None
    for r in rows:
        if r["subject"] == agent and r["event"] in ("promotion", "demotion") and r["to"] == level and r["at"]:
            t = r["at"]
    if t is None and level == "L0":
        d = ladder.parse_date(first_wake)
        if d:
            t = datetime.datetime(d.year, d.month, d.day, tzinfo=datetime.timezone.utc)
    return t


def _not_a_gate_result(p, merged, idx):
    """True for a pull request that neither counts toward nor breaks the L1 streak: closed
    unmerged by the sweep (stale) or by STOP ALL, or a blind rerun that stayed in its scope
    (attribute_prs sets rerun; CONTRACTS.md 16.6). The branch name alone is not enough."""
    if p.get("rerun"):
        return True
    return not merged and (bool(p.get("stale")) or p["pr"] in idx.get("stop_all", ()))


def agent_metrics(agent, trust_row, prs, card_rows, rows, idx, now, since7, today, pauses, awake, root=None):
    """The per-agent evidence: cards, pull request outcomes, first-pass streak, level data,
    breaches and the L0 clock."""
    mine = [p for p in prs if agent in p.get("agents", [])]
    outputs = []
    for p in mine:
        when = p["merged_at"] or p["closed_at"]
        if when is None:
            continue
        merged = p["merged_at"] is not None
        # Closed by the sweep (stale) or by STOP ALL, or a blind rerun: not a gate result, so it
        # neither counts nor breaks the streak.
        skipped = _not_a_gate_result(p, merged, idx)
        outputs.append({"pr": p["pr"], "at": when, "merged": merged, "t2": p["t2"], "skipped": skipped,
                        "first_pass": not skipped and merged and p["pr"] not in idx["blocks"]})
    outputs.sort(key=lambda o: o["at"], reverse=True)
    streak = []
    for o in outputs:
        if o["skipped"]:
            continue
        if not o["first_pass"]:
            break
        streak.append(o)
    streak_days = round((streak[0]["at"] - streak[-1]["at"]).total_seconds() / 86400.0, 1) if streak else 0.0

    week = [o for o in outputs if o["at"] >= since7]
    merged7 = [o for o in week if o["merged"]]
    edited = [idx["merged"].get(o["pr"], {}).get("edited") for o in merged7]
    level = trust_row.get("level", "")
    level_since = _level_since(agent, level, trust_row.get("first_wake"), rows)
    window_start = level_since or (now - datetime.timedelta(days=28))
    t2_at_level = [o for o in outputs if o["merged"] and o["t2"] and not o["skipped"] and o["at"] >= window_start]
    t2_lines = [idx["merged"][o["pr"]]["edited"] for o in t2_at_level if o["pr"] in idx["merged"]
                and idx["merged"][o["pr"]]["edited"] is not None]
    breaches = [r for r in rows if r["subject"] == agent and r["event"] in ("freeze", "demotion", "breach")
                and r["at"] and r["at"] >= window_start]
    cards7 = [c for c in card_rows if c["agent"] == agent]
    confs = [c["confidence"] for c in cards7 if c["confidence"] is not None]
    ok, _note, days = ladder.check_retirement(agent, {agent: trust_row}, today, pauses, awake, root)
    return {
        "profile": verdict.profile_of(agent, root),
        "level": level,
        "first_wake": trust_row.get("first_wake", ""),
        "paused": bool(trust_row.get("paused")),
        "awake": agent in awake,
        "cards_7d": {"count": len(cards7),
                     "status": {s: sum(1 for c in cards7 if c["status"] == s) for s in ("done", "failed", "no-brief", "duplicate")},
                     "tiers": {t: sum(1 for c in cards7 if c["tier"] == t) for t in ("T0", "T1", "T2", "T3")},
                     "mean_confidence": round(sum(confs) / len(confs), 3) if confs else None,
                     "instruction_found": sum(1 for c in cards7 if c["instruction_found"]),
                     "first_run": sum(1 for c in cards7 if c["first_run"]),
                     "ids": sorted(c["brief_id"] for c in cards7)},
        "prs_7d": {"closed": len(week), "merged": len(merged7),
                   "merged_unedited": sum(1 for e in edited if e is False),
                   "merged_edited": sum(1 for e in edited if e is True),
                   "merged_no_ledger_line": sum(1 for e in edited if e is None),
                   "returned": sum(1 for o in week if not o["merged"]),
                   "blocked": sum(1 for o in week if o["pr"] in idx["blocks"]),
                   "overturned": sum(1 for o in week if o["pr"] in idx["overturned"]),
                   "numbers": sorted(o["pr"] for o in week)},
        "first_pass": {"streak": len(streak), "streak_days": streak_days, "outputs": len(outputs),
                       "first_pass_outputs": sum(1 for o in outputs if o["first_pass"]),
                       "skipped": sum(1 for o in outputs if o["skipped"])},
        "level_since": _iso(level_since),
        "days_at_level": round((now - level_since).total_seconds() / 86400.0, 1) if level_since else None,
        "t2_merged_at_level": len(t2_lines),
        "unedited_share_at_level": _rate(sum(1 for e in t2_lines if e is False), len(t2_lines)),
        "breaches_at_level": len(breaches),
        "l0_clock": {"active_days": days if level == "L0" else None, "retirement_due": ok},
    }


def control_metrics(control, rows, now, since7):
    """Blocks, overturns and false-block rate of one control (every control when control is
    None) over 7 and 28 days."""
    since28 = now - datetime.timedelta(days=28)
    out = {}
    for label, since in (("7d", since7), ("28d", since28)):
        blocked = set(r["pr"] for r in rows if r["event"] == "block" and (control is None or r["control"] == control)
                      and r["pr"] is not None and r["at"] and r["at"] >= since)
        over = set(r["pr"] for r in rows if r["event"] == "overturned" and r["pr"] in blocked
                   and r["at"] and r["at"] >= since)
        over |= set(r["pr"] for r in rows if r["event"] == "overturned" and control is not None
                    and r["control"] == control and r["pr"] is not None and r["at"] and r["at"] >= since)
        out["blocks_" + label] = len(blocked)
        out["overturned_" + label] = len(over)
        out["false_block_rate_" + label] = _rate(len(over & blocked) if blocked else 0, len(blocked))
    return out


# ---------------------------------------------------------------- facts for scripts/scorecard.py

def card_time(repo, main_sha, path):
    """The committer time of the newest first-parent commit on main that changed path, or None."""
    p = git_lib.git(repo, ["log", "-1", "--first-parent", "--format=%cI", main_sha, "--", path], check=False)
    return ladder.parse_time(p.stdout.decode("utf-8").strip()) if p.returncode == 0 else None


def card_facts(repo, main_sha, card_rows, prs, zone):
    """The week's cards with their merge time and date (zone) and the pull requests that changed them."""
    out = []
    for c in card_rows:
        cid = c["path"][len("cards/"):-3]
        t = card_time(repo, main_sha, c["path"])
        out.append({"card": cid, "path": c["path"], "agent": c["agent"], "brief_id": c["brief_id"],
                    "status": c["status"], "tier": c["tier"], "merged_at": _iso(t),
                    "merged_on": t.astimezone(zone).date().isoformat() if t else None,
                    "prs": sorted(p["pr"] for p in prs if cid in (p.get("cards") or []))})
    return sorted(out, key=lambda x: x["card"])


def pr_facts(prs, idx):
    """One fact row per closed claude/ pull request of the lookback window."""
    out = []
    for p in prs:
        when = p["merged_at"] or p["closed_at"]
        merged = p["merged_at"] is not None
        out.append({"pr": p["pr"], "agents": list(p.get("agents") or []), "cards": list(p.get("cards") or []),
                    "merged": merged, "at": _iso(when), "t2": bool(p["t2"]), "rerun": bool(p.get("rerun")),
                    "card_owner_mismatches": list(p.get("card_owner_mismatches") or []),
                    "skipped": _not_a_gate_result(p, merged, idx),
                    "blocked": p["pr"] in idx["blocks"],
                    "edited": idx["merged"].get(p["pr"], {}).get("edited") if merged else None,
                    "head": (p["head_sha"] or "")[:7]})
    return sorted(out, key=lambda x: x["pr"])


def ledger_facts(rows, since):
    """The ledger lines scripts/scorecard.py reads, without reason text."""
    out = []
    for r in rows:
        if r["event"] not in LEDGER_EVENTS or not r["at"] or r["at"] < since:
            continue
        rules, head = [], ""
        if r["event"] == "block":
            m = _BLOCK_RULES.match(r["reason"])
            rules = [x.strip() for x in m.group(1).split(",")] if m else []
            rules = [x for x in rules if _RULE.match(x)]
            m = _BLOCK_HEAD.search(r["reason"])
            head = m.group(1)[:7] if m else ""
        elif r["event"] == "overturned":
            m = _OVERTURN_HEAD.match(r["reason"])
            head = m.group(1)[:7] if m else ""
        out.append({"at": _iso(r["at"]), "pr": r["pr"], "control": r["control"], "event": r["event"],
                    "rules": rules, "head": head, "subject": r["subject"], "source": r["source"]})
    return out


def sweep_history(repo, remote, since):
    """{"history": bool, "runs": [ISO times]}: the control-sweep watermark commits on the
    control-state branch from `since`, read from the checkout's history (fetched best effort)."""
    ref = "refs/remotes/%s/%s" % (remote, STATE_BRANCH)
    git_lib.fetch(repo, remote, ["+refs/heads/%s:%s" % (STATE_BRANCH, ref)])
    if not git_lib.resolve(repo, ref):
        return {"history": False, "runs": []}
    p = git_lib.git(repo, ["log", "--format=%cI%x09%s", "--since=" + _iso(since), ref, "--", "control/state.json"],
                    check=False)
    runs = []
    for line in p.stdout.decode("utf-8", "replace").splitlines() if p.returncode == 0 else []:
        when, _tab, subject = line.partition("\t")
        t = ladder.parse_time(when)
        if t and subject.startswith(SWEEP_COMMIT):
            runs.append(t)
    return {"history": True, "runs": [_iso(t) for t in sorted(runs)]}


# ---------------------------------------------------------------- the job

def collect(repo=".", main_ref="HEAD", now=None, lookback_days=LOOKBACK_DAYS, remote="origin", slug=None,
            root=None, env=None):
    env = os.environ if env is None else env
    root = root or REPO_ROOT
    repo = os.path.abspath(repo)
    now = now or datetime.datetime.now(datetime.timezone.utc)
    since7 = now - datetime.timedelta(days=7)
    lookback = now - datetime.timedelta(days=lookback_days)
    today = now.astimezone(runclock.zone(env)).date()
    errors = []
    main_sha = git_lib.resolve(repo, main_ref)
    if not main_sha:
        raise CollectError("the main checkout has no commit at %s" % main_ref)

    trust_text, _sha = sc.read(sc.TRUST_PATH, slug=slug)
    if trust_text is None:
        raise CollectError("control/trust.yaml does not exist on control-state")
    trust = ladder.parse_trust(trust_text)
    ledger_text, _sha = sc.read(sc.LEDGERS["controls"], slug=slug)
    if ledger_text is None:
        errors.append("control/ledger/controls.md does not exist on control-state")
    rows = ladder.parse_ledger(ledger_text or "")
    idx = _ledger_index(rows)

    awake = awake_agents(repo, main_sha, root)
    pauses = pause_intervals(repo, main_sha, root)
    card_rows = merged_cards(repo, main_sha, since7, root, errors)

    closed = [_pr_summary(p) for p in closed_prs(lookback, slug) if isinstance(p, dict)]
    closed = [p for p in closed if isinstance(p["pr"], int) and p["head_ref"].startswith("claude/")
              and (p["closed_at"] or p["merged_at"]) and (p["merged_at"] or p["closed_at"]) >= lookback]
    attribute_prs(repo, main_sha, closed, remote, slug, root, errors)

    controls = spec.control_ids(root)
    doers = set(awake) | set(c["agent"] for c in card_rows) | set(a for p in closed for a in p["agents"])
    doers = [a for a in spec.agent_ids(root) if a in doers and a not in controls]

    # The L0 clock needs first_wake. An awake doer without one in control/trust.yaml (the owner
    # did not run scripts/set_first_wake.sh after its plan PR) takes the date of the commit
    # that woke it, and the owner is told to record it.
    clock = {}
    zone = runclock.zone(env)
    for a in doers:
        row = trust.get(a)
        if a not in awake or not row or ladder.parse_date(row.get("first_wake")):
            continue
        found = first_wake_from_git(repo, main_sha, a, zone)
        if found:
            trust[a] = dict(row, first_wake=found)
            clock[a] = {"first_wake": found, "source": "git"}
            errors.append("%s has no first_wake in control/trust.yaml; the L0 clock uses %s, the commit that woke "
                          "it. Run scripts/set_first_wake.sh %s %s" % (a, found, found, a))
        else:
            clock[a] = {"first_wake": "", "source": "none"}
            errors.append("%s has no first_wake in control/trust.yaml and no commit added .claude/agents/%s.md: "
                          "its L0 clock is not running. Run scripts/set_first_wake.sh" % (a, a))
    agents = {}
    for a in doers:
        agents[a] = agent_metrics(a, trust.get(a) or {}, closed, card_rows, rows, idx, now, since7, today,
                                  pauses.get(a, []), set(awake), root)
        if a in clock:
            agents[a]["first_wake_source"] = clock[a]["source"]
    ctl = {}
    for c in controls:
        row = trust.get(c) or {}
        ctl[c] = dict(control_metrics(c, rows, now, since7), profile="control", level=row.get("level", ""),
                      lanes=row.get("lanes", {}), awake=c in awake)

    # control/check over the claude/ pull requests open now or closed in the last 7 days.
    open_now = [_pr_summary(p) for p in (github.list_prs("open", base="main", slug=slug) or []) if isinstance(p, dict)]
    recent = [p for p in open_now if isinstance(p["pr"], int) and p["head_ref"].startswith("claude/")]
    recent += [p for p in closed if (p["merged_at"] or p["closed_at"]) >= since7]
    missing = ["+refs/pull/%d/head:refs/scorecard/pr/%d" % (p["pr"], p["pr"]) for p in recent
               if p["head_sha"] and not git_lib.resolve(repo, p["head_sha"])]
    if missing:
        git_lib.fetch(repo, remote, missing)   # best effort: without the head, the PR's creation time counts
    checks = []
    for p in recent:
        if not p["head_sha"]:
            continue
        try:
            st = github.list_statuses(p["head_sha"], slug)
        except gh.GhError as e:
            errors.append("statuses of pull request %d could not be read (%s)" % (p["pr"], e.status))
            continue
        checks.append(dict(check_statuses(st, p["created_at"], now, head_time(repo, p["head_sha"])), pr=p["pr"],
                           head=p["head_sha"][:7]))
    latencies = [c["latency_hours"] for c in checks if c["latency_hours"] is not None]
    failures = sum(1 for c in checks if c["failed"])
    overall = control_metrics(None, rows, now, since7)
    control_check = {
        "prs": len(checks), "failures": failures, "errors": sum(1 for c in checks if c["errored"]),
        "blocked_7d": overall["blocks_7d"], "overturned": overall["overturned_7d"],
        "false_block_rate": overall["false_block_rate_7d"],
        "blocked_28d": overall["blocks_28d"], "overturned_28d": overall["overturned_28d"],
        "false_block_rate_28d": overall["false_block_rate_28d"],
        "latency_hours": {"median": _median(latencies), "p90": _p90(latencies),
                          "max": max(latencies) if latencies else None},
        "sla_met": sum(1 for c in checks if c["sla"] == "met"),
        "sla_missed": sum(1 for c in checks if c["sla"] == "missed"),
        "sla_open": sum(1 for c in checks if c["sla"] == "open"),
        "sla_adherence": _rate(sum(1 for c in checks if c["sla"] == "met"),
                               sum(1 for c in checks if c["sla"] in ("met", "missed"))),
        "per_pr": sorted(checks, key=lambda c: c["pr"]),
    }
    owner = {"sla_misses_7d": len(set(r["pr"] for r in rows if r["event"] == "sla-miss" and r["at"]
                                      and r["at"] >= since7)),
             "sla_misses_28d": len(set(r["pr"] for r in rows if r["event"] == "sla-miss" and r["at"]
                                       and r["at"] >= now - datetime.timedelta(days=28)))}
    due = [a for a, _d in ladder.retirements_due(trust, today, pauses, set(awake), root)]
    # The ledger window reaches back as far as the pull requests do: a pull request closed this
    # week carries the block lines of its whole life.
    sweep = sweep_history(repo, remote, now - datetime.timedelta(days=8))
    return {
        "version": 1,
        "week": iso_week(today),
        "date": today.isoformat(),
        "now": _iso(now),
        "since": _iso(since7),
        "lookback_since": _iso(lookback),
        "main_sha": main_sha,
        "profiles": profiles(root),
        "awake": awake,
        "agents": agents,
        "controls": ctl,
        "control_check": control_check,
        "owner": owner,
        "retirement_due": due,
        "clock": clock,
        "cards": card_facts(repo, main_sha, card_rows, closed, zone),
        "prs": pr_facts(closed, idx),
        "ledger": ledger_facts(rows, lookback),
        "sweep": sweep,
        "errors": errors,
    }


def write_outputs(out_dir, data):
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "collect.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write("week=%s\ndate=%s\n" % (data["week"], data["date"]))


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="scorecard_collect.py", description="Collect the scorecard evidence.")
    ap.add_argument("--out", default=".mkt/scorecard")
    ap.add_argument("--repo-dir", default=".")
    ap.add_argument("--main-ref", default="HEAD")
    ap.add_argument("--now")
    ap.add_argument("--lookback-days", type=int, default=LOOKBACK_DAYS)
    ap.add_argument("--remote", default="origin")
    ap.add_argument("--repo", default=None)
    args = ap.parse_args(argv)
    now = None
    if args.now:
        now = ladder.parse_time(args.now)
        if now is None:
            sys.stderr.write("scorecard_collect.py: --now is not an ISO time\n")
            return 2
    try:
        data = collect(args.repo_dir, args.main_ref, now, args.lookback_days, args.remote, args.repo)
        write_outputs(args.out, data)
    except (CollectError, git_lib.ScanError, sc.StateError, gh.GhError, github.Refused, ladder.TrustError,
            runclock.ZoneError, OSError) as e:
        sys.stderr.write("scorecard_collect.py: error: %s\n" % e)
        return 2
    sys.stdout.write("scorecard collect %s: %d agents, %d controls, %d control/check heads, %d retirements due, "
                     "%d errors\n" % (data["week"], len(data["agents"]), len(data["controls"]),
                                      data["control_check"]["prs"], len(data["retirement_due"]), len(data["errors"])))
    for e in data["errors"]:
        sys.stderr.write("scorecard_collect.py: warning: %s\n" % e)
    return 0


if __name__ == "__main__":
    sys.exit(main())
