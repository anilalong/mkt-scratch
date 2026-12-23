#!/usr/bin/env python3
"""eng-heartbeat: hourly checks with no model (eng/WORKFLOWS.md; plan E6).

    eng_heartbeat.py check [--now 2026-11-03T09:23:00Z]
    eng_heartbeat.py audit [--now 2026-11-03T09:23:00Z]

(a) A missed eng-make day. The make routine's schedule comes from eng/pack.json (cron, minute
    hour * * days; today "17 10 * * 2-4", Tuesday to Thursday 10:17). Its clock is ENG_TZ, the
    IANA zone the routines use (MKT_TZ in the cloud environments). On a scheduled day, once the
    scheduled time plus ENG_MAKE_GRACE_MINUTES (default 60) has passed, a run must have left a
    mark: a branch under eng/make/<date>/ (the lock, or a brief branch) or a pull request from
    one. Else one page: "page: eng-make missing <date>". The workflow runs every hour, so the page
    opens within one hour of the deadline.
(b) The daily run ceiling (decision Y20). Runs today: one per lock branch eng/<routine>/<date>/lock
    of a routine that takes the lock (plan, make), one per one-brief make lock
    eng/make/<date>/<brief_id>-lock (decision Y24, milestone M1), and one per branch under
    eng/<routine>/<date>/ of a routine that does not (fix, verify). A fix run that pushes to the pull
    request's own eng/make/ branch leaves no branch of its own, so only a failed fix run counts (its
    branch eng/fix/<date>/failed-<time>). Over ENG_DAILY_RUN_CEILING (default 4): one page "page:
    eng daily run ceiling <date>". It only pages; stop the agents with eng-kill if you want them
    stopped.

(h) The daily owner audit (build plan 6.4 item 5, milestone M1; the same item as the marketing
    heartbeat's (h)), subcommand audit, once a day from its own job. For each of the last AUDIT_DAYS
    whole days on the ENG_TZ clock (UTC while ENG_TZ is unset), oldest first, with no page of its title
    yet (open or closed): one page "page: bypasses and control-state commits <YYYY-MM-DD>" that lists
      - the ruleset bypasses of that day (GET rulesets/rule-suites, rule_suite_result=bypass). GitHub
        may refuse this read to GITHUB_TOKEN (HTTP 403 or 404, not verified); then the direct pushes
        and force pushes to main of that day stand in (GET activity, ref main), and the page says so;
      - the commits on control-state of that day (GET commits, sha control-state): a kill row, an
        edit of control/kill.yaml, anything.
    Rows by the engineering control App (ENG_CONTROL_BOT_LOGIN, with or without "[bot]") are counted,
    not listed. At most AUDIT_MAX_ROWS rows a list. A day with no row opens no page. A list that cannot
    be read is a row to confirm, and the run ends red. You close the page when each row was you.
    The audit needs only ENG_OWNER_LOGIN; it does not wait for ENG_HEARTBEAT_ENABLED, because the
    rulesets and control-state exist from Day 0 (step O7).

The switch: the workflow's check job runs only while ENG_HEARTBEAT_ENABLED is `true` (switch it on in E3,
when eng-make gets its schedule). This script stops red on any other value, such as `TRUE`.
ENG_TZ is required and has no default: the run date must be the routines' date. ENG_OWNER_LOGIN is
required: pages are assigned to you.

A page is one issue labelled page, assigned to you, with an @mention. A title already used by an
issue (open or closed) is not opened again, so each item pages once a day.

Exit codes: 0 done; 1 cannot run (the switch or a variable); 2 a GitHub error.
"""

import argparse
import datetime
import json
import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import eng_common as ec  # noqa: E402
from control import gh, github, switch  # noqa: E402
from lib import runclock  # noqa: E402

__all__ = ["SWITCH", "TZ_VARIABLE", "GRACE_VARIABLE", "CEILING_VARIABLE", "CONTROL_BOT_VARIABLE", "AUDIT_DAYS",
           "AUDIT_MAX_ROWS", "ConfigError", "parse_schedule", "make_deadline", "make_seen", "run_count", "check",
           "audit_rows", "audit_title", "audit", "main"]

SWITCH = "ENG_HEARTBEAT_ENABLED"
TZ_VARIABLE = "ENG_TZ"
GRACE_VARIABLE = "ENG_MAKE_GRACE_MINUTES"
CEILING_VARIABLE = "ENG_DAILY_RUN_CEILING"
DEFAULT_GRACE = 60
DEFAULT_CEILING = 4
DAY_NAMES = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
MAX_RECENT_PRS = 50
CONTROL_BOT_VARIABLE = "ENG_CONTROL_BOT_LOGIN"
STATE_BRANCH = "control-state"
AUDIT_DAYS = 3
AUDIT_MAX_ROWS = 30
_PLAIN_LOGIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}(\[bot\])?\Z")
_PLAIN_REF = re.compile(r"^refs/[A-Za-z0-9._/-]{1,200}\Z")
_PLAIN_SHA = re.compile(r"^[0-9a-f]{40}\Z")


class ConfigError(ValueError):
    """A variable or the pack's schedule is wrong. The message names the variable, never its value."""


def _whole(env, name, default, lo, hi):
    raw = (env.get(name) or "").strip()
    if not raw:
        return default
    if not re.match(r"^\d{1,4}\Z", raw) or not lo <= int(raw) <= hi:
        raise ConfigError("%s must be a whole number from %d to %d" % (name, lo, hi))
    return int(raw)


def _dow_field(field):
    days = set()
    for part in field.split(","):
        m = re.match(r"^(\d)(?:-(\d))?\Z", part)
        if not m:
            raise ConfigError("the make schedule's day field must be numbers and ranges, such as 2-4")
        a, b = int(m.group(1)), int(m.group(2) if m.group(2) is not None else m.group(1))
        if a > 7 or b > 7 or a > b:
            raise ConfigError("the make schedule's day field is out of range")
        days.update(d % 7 for d in range(a, b + 1))
    return days


def parse_schedule(expr):
    """(minute, hour, days) from a 5-field cron of the form `M H * * DOW` (DOW `*`, numbers, lists
    and ranges; 0 and 7 are Sunday). days is a set of 0 (Sunday) to 6. None for an empty schedule."""
    if not expr:
        return None
    fields = expr.split()
    if len(fields) != 5 or not fields[0].isdigit() or not fields[1].isdigit() or fields[2] != "*" or fields[3] != "*":
        raise ConfigError("the make schedule in eng/pack.json must look like '17 10 * * 2-4'")
    minute, hour = int(fields[0]), int(fields[1])
    if minute > 59 or hour > 23:
        raise ConfigError("the make schedule's time is out of range")
    days = set(range(7)) if fields[4] == "*" else _dow_field(fields[4])
    return minute, hour, days


def make_deadline(now_local, schedule, grace_minutes):
    """The deadline (aware, local) of today's make run, or None when today is not a make day."""
    if schedule is None:
        return None
    minute, hour, days = schedule
    today = now_local.date()
    if today.isoweekday() % 7 not in days:
        return None
    start = datetime.datetime(today.year, today.month, today.day, hour, minute, tzinfo=now_local.tzinfo)
    return start + datetime.timedelta(minutes=grace_minutes)


def _under(name, prefix):
    return isinstance(name, str) and name.startswith(prefix) and len(name) > len(prefix)


def make_seen(refs, prs, day):
    """True when a branch under eng/make/<day>/ or a pull request from one exists."""
    prefix = "%smake/%s/" % (ec.PACK.branch_prefix, day)
    if any(_under(r, prefix) for r in refs):
        return True
    return any(_under(((p.get("head") or {}).get("ref")), prefix) for p in prs if isinstance(p, dict))


def run_count(refs_by_routine, lock_routines, day):
    """Runs today, from the branch names under eng/<routine>/<day>/ of each routine. A routine that
    takes the lock counts its lock, and make also each one-brief lock <brief_id>-lock."""
    brief_lock = re.compile(r"^%s-\d{4}w\d{2}-\d{2}-lock\Z" % re.escape(ec.PACK.brief_prefix))
    total = 0
    for routine, refs in refs_by_routine.items():
        prefix = "%s%s/%s/" % (ec.PACK.branch_prefix, routine, day)
        names = sorted(set(r[len(prefix):] for r in refs if _under(r, prefix)))
        if routine in lock_routines:
            total += sum(1 for n in names if n == "lock" or (routine == "make" and brief_lock.match(n)))
        else:
            total += len(names)
    return total


def _refs(routine, day, slug=None):
    prefix = "heads/%s%s/%s/" % (ec.PACK.branch_prefix, routine, day)
    data = gh.get(gh.repo_path("git/matching-refs/" + prefix, slug), params={"per_page": 100}, paginate=True) or []
    out = []
    for item in data:
        ref = item.get("ref") if isinstance(item, dict) else None
        if isinstance(ref, str) and ref.startswith("refs/heads/"):
            out.append(ref[len("refs/heads/"):])
    return out


def _recent_prs(slug=None):
    return gh.get(gh.repo_path("pulls", slug), params={"state": "all", "sort": "created", "direction": "desc",
                                                       "per_page": MAX_RECENT_PRS}) or []


def _missing_body(day, deadline, zone, owner, run_url):
    lines = [
        "@%s The eng-make routine left no mark on %s, a scheduled make day (%s)." % (owner, day, DAY_NAMES[
            deadline.isoweekday() % 7]),
        "",
        "- Expected by: %s %s" % (deadline.strftime("%H:%M"), zone),
        "- Looked for: a branch under `%smake/%s/` (the run lock or a brief branch) and a pull request from one."
        % (ec.PACK.branch_prefix, day),
        "",
        "What it means: the routine did not start, or it stopped before it took the lock. Engineering waits; "
        "nothing else runs it (decision Y19).",
        "",
        "What to do:",
        "",
        "1. At claude.ai/code, open the routine eng-make: is it switched on, and does it have its schedule? Read its "
        "last session.",
        "2. If the Max plan limit is spent, the run was refused; wait for the reset (plan 6.7).",
        "3. Start it now from the app (Runs page) or with Run now, if a brief is due.",
        "",
        "Close this issue when you know the cause.",
    ]
    if run_url:
        lines += ["", "Run: %s" % run_url]
    return "\n".join(lines) + "\n"


def _ceiling_body(day, runs, ceiling, owner, run_url):
    lines = [
        "@%s Engineering started %d runs on %s; the ceiling is %d (`%s`)." % (owner, runs, day, ceiling,
                                                                         CEILING_VARIABLE),
        "",
        "What it means: more runs than planned used the Max plan today. A loop of fires or a stuck routine can do "
        "this.",
        "",
        "What to do:",
        "",
        "1. Read today's branches under `%s` and the routines' sessions at claude.ai/code." % ec.PACK.branch_prefix,
        "2. If a routine runs on its own again and again, stop the agents: Actions > eng-kill > Run workflow with "
        "scope `all` (or the app's kill switch), then switch the routine off.",
        "",
        "Close this issue when you know the cause.",
    ]
    if run_url:
        lines += ["", "Run: %s" % run_url]
    return "\n".join(lines) + "\n"


def check(env=None, now=None, slug=None):
    """Returns (result dict, exit code)."""
    env = os.environ if env is None else env
    out = {"date": None, "make": None, "runs": None, "ceiling": None, "pages": [], "errors": []}
    if env.get(SWITCH) != "true":
        out["errors"].append("%s is not exactly true; nothing ran" % SWITCH)
        return out, 1
    try:
        owner = ec.owner_login(env)
    except switch.LoginError as e:
        out["errors"].append(str(e))
        return out, 1
    try:
        zone_name = (env.get(TZ_VARIABLE) or "").strip()
        if not zone_name:
            raise ConfigError("%s is not set; set it to the IANA zone of the routines, such as Asia/Dubai"
                              % TZ_VARIABLE)
        try:
            tz = runclock.zone({"MKT_TZ": zone_name})
        except runclock.ZoneError:
            raise ConfigError("%s is not a known IANA time zone" % TZ_VARIABLE)
        grace = _whole(env, GRACE_VARIABLE, DEFAULT_GRACE, 15, 600)
        ceiling = _whole(env, CEILING_VARIABLE, DEFAULT_CEILING, 1, 50)
        routine = ec.PACK.routine("make")
        schedule = parse_schedule((routine or {}).get("schedule", ""))
    except ConfigError as e:
        out["errors"].append(str(e))
        return out, 1
    now = now or datetime.datetime.now(datetime.timezone.utc)
    local = now.astimezone(tz)
    day = local.date().isoformat()
    out["date"] = day
    out["ceiling"] = ceiling
    url = ec.run_url(env)
    try:
        refs = dict((r, _refs(r, day, slug)) for r in ec.PACK.routine_names)
    except (gh.GhError, github.Refused) as e:
        out["errors"].append("cannot read today's branches (%s)" % e)
        return out, 2

    deadline = make_deadline(local, schedule, grace)
    if deadline is None:
        out["make"] = "not-a-make-day"
    elif local < deadline:
        out["make"] = "not-yet"
    else:
        try:
            prs = [] if refs.get("make") else _recent_prs(slug)
        except (gh.GhError, github.Refused) as e:
            prs = None
            out["errors"].append("cannot read recent pull requests (%s)" % e)
        if make_seen(refs.get("make") or [], prs or [], day):
            out["make"] = "seen"
        elif prs is not None:
            out["make"] = "missing"
            try:
                out["pages"].append(ec.open_page("page: eng-make missing %s" % day,
                                                 _missing_body(day, deadline, zone_name, owner, url), owner, slug,
                                                 reuse="all"))
            except (gh.GhError, github.Refused) as e:
                out["errors"].append("page not opened (%s)" % e)

    runs = run_count(refs, set(ec.PACK.lock_routines), day)
    out["runs"] = runs
    if runs > ceiling:
        try:
            out["pages"].append(ec.open_page("page: eng daily run ceiling %s" % day,
                                             _ceiling_body(day, runs, ceiling, owner, url), owner, slug, reuse="all"))
        except (gh.GhError, github.Refused) as e:
            out["errors"].append("page not opened (%s)" % e)
    return out, 2 if out["errors"] else 0


# ---------------------------------------------------------------- (h) the daily owner audit

def _ts(value):
    if not isinstance(value, str) or not value.strip():
        return None
    v = value.strip()
    if v.endswith("Z"):
        v = v[:-1] + "+00:00"
    try:
        dt = datetime.datetime.fromisoformat(v)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _day_start(day, tz):
    return datetime.datetime(day.year, day.month, day.day, tzinfo=tz).astimezone(datetime.timezone.utc)


def _plain_login(value):
    v = value.strip() if isinstance(value, str) else ""
    return v if _PLAIN_LOGIN.match(v) else ""


def _is_app(login, control):
    """True when a login is the engineering control App's. control: ENG_CONTROL_BOT_LOGIN, '' while unset."""
    if not control or not login:
        return False
    c = control.lower()
    bare = c[:-len("[bot]")] if c.endswith("[bot]") else c
    return login.lower() in (bare, bare + "[bot]")


def audit_title(day):
    return "page: bypasses and control-state commits %s" % day.isoformat()


def audit_rows(day, tz, suites, activity, commits, control):
    """The rows of one day. suites, activity and commits are the API lists, or None when unread. Returns
    {"bypasses", "pushes", "commits"} (each a list of rows, or None when unread; pushes also None when not needed)
    and the counts of the App's own rows. A row holds plain values only: who, at (UTC), ref, sha, kind."""
    start, end = _day_start(day, tz), _day_start(day + datetime.timedelta(days=1), tz)
    out = {"bypasses": None, "pushes": None, "commits": None, "app_bypasses": 0, "app_commits": 0}

    def inside(t):
        return t is not None and start <= t < end

    if suites is not None:
        out["bypasses"] = []
        for x in suites:
            if not isinstance(x, dict) or x.get("result") != "bypass" or not inside(_ts(x.get("pushed_at"))):
                continue
            who = _plain_login(x.get("actor_name"))
            if _is_app(who, control):
                out["app_bypasses"] += 1
                continue
            ref = x.get("ref") if isinstance(x.get("ref"), str) and _PLAIN_REF.match(x.get("ref")) else ""
            sha = str(x.get("after_sha") or "").lower()
            out["bypasses"].append({"who": who, "at": _iso(_ts(x["pushed_at"])), "ref": ref,
                                    "sha": sha if _PLAIN_SHA.match(sha) else ""})
    elif activity is not None:
        out["pushes"] = []
        for a in activity:
            if not isinstance(a, dict) or a.get("activity_type") not in ("push", "force_push"):
                continue
            if a.get("ref") not in ("refs/heads/main", "main") or not inside(_ts(a.get("timestamp"))):
                continue
            sha = str(a.get("after") or "").lower()
            out["pushes"].append({"who": _plain_login((a.get("actor") or {}).get("login")
                                                      if isinstance(a.get("actor"), dict) else ""),
                                  "at": _iso(_ts(a["timestamp"])), "sha": sha if _PLAIN_SHA.match(sha) else "",
                                  "kind": a.get("activity_type")})
    if commits is not None:
        out["commits"] = []
        for c in commits:
            if not isinstance(c, dict):
                continue
            git = c.get("commit") if isinstance(c.get("commit"), dict) else {}
            t = _ts(((git.get("committer") or {}) if isinstance(git.get("committer"), dict) else {}).get("date"))
            if not inside(t):
                continue
            who = _plain_login((c.get("author") or {}).get("login") if isinstance(c.get("author"), dict) else "")
            if _is_app(who, control):
                out["app_commits"] += 1
                continue
            sha = str(c.get("sha") or "").lower()
            out["commits"].append({"who": who, "at": _iso(t), "sha": sha if _PLAIN_SHA.match(sha) else ""})
    return out


def _confirm(rows):
    if rows["commits"] is None or (rows["bypasses"] is None and rows["pushes"] is None):
        return True
    return bool(rows["bypasses"] or rows["pushes"] or rows["commits"])


def _listed(rows, line):
    out = [line(r) for r in rows[:AUDIT_MAX_ROWS]]
    if len(rows) > AUDIT_MAX_ROWS:
        out.append("- %d more, not listed here" % (len(rows) - AUDIT_MAX_ROWS))
    return out


def _audit_body(day, zone, rows, control, owner, suites_status, run_url):
    def who(r):
        return "`%s`" % r["who"] if r["who"] else "an unknown login"

    lines = ["@%s Rows to confirm for %s (%s): the ruleset bypasses and the commits on `%s` of that day, except "
             "the engineering control App's own writes. Close this issue when each row was you." % (
                 owner, day.isoformat(), zone, STATE_BRANCH), ""]
    if rows["bypasses"] is not None:
        lines.append("Ruleset bypasses:")
        lines += _listed(rows["bypasses"], lambda r: "- %s at %s (UTC) on `%s`, commit `%s`" % (
            who(r), r["at"], r["ref"] or "an unknown ref", r["sha"] or "unknown"))
        if not rows["bypasses"]:
            lines.append("- none")
    else:
        lines.append("Ruleset bypasses: GitHub refused to list them to this workflow's token%s, so this page cannot "
                     "name them. Read them yourself: Settings > Rules > Insights, filter Bypassed." % (
                         " (HTTP %s)" % suites_status if suites_status else ""))
        if rows["pushes"] is not None:
            lines += ["", "Direct pushes and force pushes to `main` instead (each skips the pull request rule):"]
            lines += _listed(rows["pushes"], lambda r: "- %s: %s at %s (UTC), commit `%s`" % (
                who(r), "force push" if r["kind"] == "force_push" else "push", r["at"], r["sha"] or "unknown"))
            if not rows["pushes"]:
                lines.append("- none")
        else:
            lines.append("The activity of `main` could not be read either: nothing on this page covers the bypasses.")
    if rows["app_bypasses"]:
        lines.append("- %d bypasses by the engineering control App (`%s`), not listed" % (rows["app_bypasses"],
                                                                                          CONTROL_BOT_VARIABLE))
    lines.append("")
    if rows["commits"] is not None:
        lines.append("Commits on `%s` (a kill row, an edit of `control/kill.yaml`, anything):" % STATE_BRANCH)
        lines += _listed(rows["commits"], lambda r: "- `%s` by %s at %s (UTC)" % (r["sha"] or "unknown", who(r),
                                                                                r["at"]))
        if not rows["commits"]:
            lines.append("- none")
    else:
        lines.append("Commits on `%s`: they could not be read. Read the branch history yourself." % STATE_BRANCH)
    if rows["app_commits"]:
        lines.append("- %d commits by the engineering control App (`%s`), not listed" % (rows["app_commits"],
                                                                                         CONTROL_BOT_VARIABLE))
    if not control:
        lines += ["", "`%s` is not set, so the App's own writes are listed too (none before E6)." % CONTROL_BOT_VARIABLE]
    lines += ["", "If a row was not you: stop the agents (`eng/runbooks/kill.md`), revoke the tokens that could make "
                  "it, read the audit log, and revert each change you did not make (an admin-bypass merge of a red pull "
                  "request: revert it by your own pull request)."]
    if run_url:
        lines += ["", "Run: %s" % run_url]
    return "\n".join(lines) + "\n"


def audit(env=None, now=None, slug=None):
    """(h). Returns (result dict, exit code)."""
    env = os.environ if env is None else env
    out = {"days": [], "pages": [], "notes": [], "errors": []}
    try:
        owner = ec.owner_login(env)
    except switch.LoginError as e:
        out["errors"].append(str(e))
        return out, 1
    zone_name = (env.get(TZ_VARIABLE) or "").strip() or "UTC"
    try:
        tz = runclock.zone({"MKT_TZ": zone_name})
    except runclock.ZoneError:
        out["errors"].append("%s is not a known IANA time zone" % TZ_VARIABLE)
        return out, 1
    control = _plain_login(env.get(CONTROL_BOT_VARIABLE) or "")
    now = now or datetime.datetime.now(datetime.timezone.utc)
    today = now.astimezone(tz).date()
    days = [today - datetime.timedelta(days=k) for k in range(AUDIT_DAYS, 0, -1)]
    out["days"] = [d.isoformat() for d in days]
    url = ec.run_url(env)
    try:
        titles = set(i.get("title") for i in github.list_issues("all", labels=[ec.PAGE_LABEL],
                                                                 since=_iso(_day_start(days[0], tz)), slug=slug) or []
                     if isinstance(i, dict))
    except (gh.GhError, github.Refused) as e:
        out["errors"].append("page issues unreadable (%s): no audit page opened" % e)
        return out, 2
    pending = [d for d in days if audit_title(d) not in titles]
    if not pending:
        out["notes"].append("every audited day has its page")
        return out, 0
    suites = activity = None
    suites_status = None
    try:
        suites = gh.get(gh.repo_path("rulesets/rule-suites", slug), params={
            "time_period": "week", "rule_suite_result": "bypass", "per_page": 100}, paginate=True) or []
    except gh.GhError as e:
        suites_status = e.status
        if e.status in (403, 404):
            out["notes"].append("rule suites unreadable with this token (HTTP %s): the pushes to main stand in" % e.status)
        else:
            out["errors"].append("rule suites unreadable (%s)" % (e.status or "no status"))
    if suites is None:
        try:
            activity = gh.get(gh.repo_path("activity", slug), params={"ref": "refs/heads/main", "time_period": "week",
                                                                      "per_page": 100}, paginate=True) or []
        except gh.GhError as e:
            out["errors"].append("the activity of main unreadable (%s)" % (e.status or "no status"))
    try:
        commits = gh.get(gh.repo_path("commits", slug), params={
            "sha": STATE_BRANCH, "since": _iso(_day_start(days[0], tz)), "until": _iso(_day_start(today, tz)),
            "per_page": 100}, paginate=True) or []
    except gh.GhError as e:
        commits = None
        out["errors"].append("the commits of %s unreadable (%s)" % (STATE_BRANCH, e.status or "no status"))
    for day in pending:
        rows = audit_rows(day, tz, suites, activity, commits, control)
        if not _confirm(rows):
            out["notes"].append("%s: nothing to confirm" % day.isoformat())
            continue
        try:
            out["pages"].append(ec.open_page(audit_title(day), _audit_body(day, zone_name, rows, control, owner,
                                                                           suites_status, url), owner, slug,
                                             reuse="all"))
        except (gh.GhError, github.Refused) as e:
            out["errors"].append("page not opened: %s (%s)" % (audit_title(day), e))
    return out, 2 if out["errors"] else 0


def _parse_now(value):
    m = re.match(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})Z\Z", value or "")
    if not m:
        raise SystemExit("eng_heartbeat.py: --now must look like 2026-11-03T09:23:00Z")
    return datetime.datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=datetime.timezone.utc)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="eng_heartbeat.py", description="The eng heartbeat checks.")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("check")
    p.add_argument("--now", default="", help="the time to check at, UTC (tests and drills)")
    p = sub.add_parser("audit", help="(h) the daily owner audit: bypasses and control-state commits")
    p.add_argument("--now", default="", help="the time to audit at, UTC (tests and drills)")
    args = ap.parse_args(argv)
    if args.cmd not in ("check", "audit"):
        ap.print_help(sys.stderr)
        return 2
    now = _parse_now(args.now) if args.now else None
    if args.cmd == "audit":
        res, code = audit(now=now)
        sys.stdout.write(json.dumps({k: v for k, v in res.items() if k != "errors"}) + "\n")
        for e in res["errors"]:
            sys.stderr.write("eng_heartbeat.py: %s\n" % e)
            if code == 1:
                print("::error title=eng-heartbeat audit cannot run::%s" % e)
        ec.write_summary(["### eng-heartbeat audit", "", "Days %s: %d page(s)." % (", ".join(res["days"]),
                                                                                  len(res["pages"]))])
        return code
    res, code = check(now=now)
    sys.stdout.write(json.dumps({k: v for k, v in res.items() if k != "errors"}) + "\n")
    for e in res["errors"]:
        sys.stderr.write("eng_heartbeat.py: %s\n" % e)
        if code == 1:
            print("::error title=eng-heartbeat cannot run::%s" % e)
    ec.write_summary(["### eng-heartbeat", "", "Date %s: make %s, runs %s of %s, %d page(s)." % (
        res["date"], res["make"], res["runs"], res["ceiling"], len(res["pages"]))])
    return code


if __name__ == "__main__":
    sys.exit(main())
