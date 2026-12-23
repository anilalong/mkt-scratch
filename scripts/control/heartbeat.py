#!/usr/bin/env python3
"""The heartbeat: hourly checks with no model (docs/CONTRACTS.md sections 12 and 16.1).

Two steps, so the mkt-control App token is used only for control-state writes:

    heartbeat.py check [--out .mkt/heartbeat/plan.json] [--now 2026-10-20T15:47:00Z]
        GH_TOKEN = GITHUB_TOKEN (issues write, pull-requests read, statuses read, contents read).
        Reads GitHub, opens the page issues, writes the plan file.
    heartbeat.py apply [.mkt/heartbeat/plan.json]
        GH_TOKEN = the mkt-control App token. Writes the ceiling kill row (when planned) and
        control/state.json (pause_72h, last_owner_action, runs, guardrail_state) through
        state_commit.
    heartbeat.py takedowns
        GH_TOKEN = the mkt-control App token, LANE_VARS = the repository variables as JSON. Its
        own step, after the token step, run even when check or apply failed (it needs no plan):
        scripts/control/takedown_dispatch.py run when it exists (it dispatches undo-<slug> for
        each live takedown whose lane is open, and marks the row), then (g) below.
    heartbeat.py lanes
        GH_TOKEN = GITHUB_TOKEN. On the hourly schedule, scripts/control/t1_digest.py run when it
        exists (the daily T1 digest issue; absent means nothing to do).
    heartbeat.py audit [--now 2026-10-20T15:47:00Z]
        GH_TOKEN = GITHUB_TOKEN, MKT_CONTROL_BOT_LOGIN (optional). The daily owner audit, (h)
        below. Hourly runs only.

What `check` looks at:

(a) Expected PRs. Each `expected:` row of guardrails.yaml (name, branch_prefix, days, and
    expected_by_local, HH:MM on the MKT_TZ clock; a row may give expected_by_utc instead, a
    fixed UTC time). The run date is today in MKT_TZ. On an expected day, once the
    expected-by time has passed, a pull request (any state) from a branch under
    <branch_prefix><date>/ must exist, else: page "missing run <name>". A local time keeps its
    distance from the 06:17 local routines across daylight-saving changes. A row may name a
    `switch`, a repository variable: the row counts only while that variable is exactly `true`,
    so a routine a product has not started yet is never missed (the `review` row and
    MKT_REVIEW_ENABLED, CONTRACTS.md section 27.2; the `plan` row and MKT_PLAN_ENABLED, section
    29.5). heartbeat.yml passes the variables.
(b) The control/check SLA. Every open pull request into main from a claude/ branch whose
    newest control/check status on the head commit is missing, pending or error, more than 4
    hours after the current check started: the oldest status of the newest unbroken run of
    pending and error statuses (a rerun, a label change or a reopen starts a new run), or,
    with no status at all, the later of the PR's creation and its head commit's committer
    date: page "control/check SLA PR <n>".
(c) The daily run ceiling. Runs today = branches claude/<routine>/<date>/lock, plus
    claude/make/<date>/<brief_id>-lock (a one-brief Make run, CONTRACTS.md section 4), plus
    claude/<routine>/<date>/duplicate-* (a duplicate run pushes one), for sense, make, plan,
    review, retro and smoke. PRs opened today by MKT_BOT_LOGIN are counted too, for the record only (one run
    opens several PRs). MKT_BOT_LOGIN has no default: while it is unset, empty or not a GitHub
    login the plan carries an error naming it (the run ends red) and no pull request is counted
    as the machine account's (runs.<date>.prs is not written); every other check still runs,
    so a forgotten variable never silences a page. Over MKT_DAILY_RUN_CEILING (default 12):
    page "daily run ceiling"; with MKT_CEILING_ENFORCE=kill (default) also a kill row scope
    all, by heartbeat, reason "daily run ceiling", at most once per run date
    (runs.<date>.ceiling_kill in state.json).
(d) The 72-hour rule. The last owner action is the newest of these, by MKT_OWNER_LOGIN,
    within the last 7 days, and the stored last_owner_action:
      - pushes and merges to main: GET /repos/{r}/activity?ref=refs/heads/main&actor=<owner>
        &time_period=week (types push, force_push, pr_merge, merge_queue_merge);
      - merges: GET /repos/{r}/pulls?state=closed&sort=updated&direction=desc, then
        GET /repos/{r}/pulls/{n} for merged_by (newest merges first, at most 20);
      - reviews: GET /repos/{r}/pulls/{n}/reviews for open PRs and PRs updated in the window
        (at most 30), submitted_at;
      - comments: GET /repos/{r}/issues/comments?since=... (issue and PR conversation) and
        GET /repos/{r}/pulls/comments?since=... (review comments), created_at.
    pause_72h is true when that action is more than 72 hours old (or none is known). A flip
    from false to true pages "72-hour pause".
(e) runs.<date> in state.json: runs, locks, duplicates, prs, ceiling, over, ceiling_kill.
    The last 14 run dates are kept.
(f) The numeric guardrails (scripts/control/guardrails_eval.py, roadmap Phase 4). MKT_GUARDRAILS_MODE
    dry-run (unset means dry-run) reads the replayed ledger tests/fixtures/guardrails/replayed-ledger;
    live reads memory/08-channel-ledger.md of the checkout and control/ledger/actions.md on
    control-state. Each trip opens a page "guardrail <id> <scope>"; a row executed by
    budget_controller also pauses each campaign in scope through scripts/control/lower.py
    (--dry-run unless live); a row executed by you only pages. The page names each campaign
    verbatim and is opened with them as ids the PII scan skips (guardrails_eval.page_ids: a
    numeric campaign id can pass the card number check).
    Edge triggers: guardrail_state.<mode> in state.json holds the fired keys (never a PII-shaped
    scope: guardrails_eval.trigger_key); apply writes the changes. HEARTBEAT_SCHEDULE "*/15 * * * *" (the second schedule, always declared, switched
    on by the variable MKT_GUARDRAILS_15MIN only while a paid campaign runs) evaluates only the
    rows with a 15-minute SLA and skips (a) to (d); a 15-minute run while that variable is not
    exactly `true` stops red (exit 2) before it reads anything.
(g) Takedowns, in the takedowns step from the dispatch's result: a takedown row whose action
    control/ledger/actions.md does not show undone 90 minutes after its `at`, whatever
    dispatched_at says, pages "takedown late <action id>" (the undo is due within 2 hours); a
    live action whose lane switch is shut pages "takedown blocked <action id>" (undo-<slug>
    cannot start, so nothing was dispatched).
(h) The daily owner audit (build plan 5.5, milestone M1), in the audit step. For each of the last
    AUDIT_DAYS whole days on the MKT_TZ clock, oldest first, with no page of its title yet (open
    or closed): one page "page: bypasses and control-state commits <YYYY-MM-DD>" that lists
      - the ruleset bypasses of that day: GET /repos/{r}/rulesets/rule-suites
        (rule_suite_result=bypass, time_period=week), each with its actor, ref, time and SHAs.
        GitHub may refuse this read to GITHUB_TOKEN (build plan Q25; not verified). Then the page
        lists the direct pushes and force pushes to main of that day instead (GET
        /repos/{r}/activity, ref main), and says that the bypass list could not be read;
      - the commits on control-state of that day (GET /repos/{r}/commits, sha control-state).
    Rows by the control App (MKT_CONTROL_BOT_LOGIN, with or without "[bot]") are counted, not
    listed: its hourly writes are expected. While the variable is unset every row is listed. At
    most 30 rows per list; the rest are counted. A day with no row to confirm opens no page. A
    list that cannot be read is a row to confirm: the page says so, and the step ends red. You
    close the page when each row was you; a row that was not is the W7 runbook (build plan 5.5).

Pages: an issue labelled `page`, assigned to MKT_OWNER_LOGIN, whose body starts with an
@mention (GitHub's notification email is the page), titled "page: <item> <date>". One per
item per day: a title already used by a page issue created today (MKT_TZ) is not opened
again. At most 5 issues per run; with more, 4 pages and one "heartbeat summary" page that
lists the rest (the rest get their own pages in the next runs).

Exit codes: 0 done, 2 error (GitHub, configuration). `check` writes the plan even when one
source failed; `apply` exits 2 when the plan holds errors, so the run shows red.
"""

import datetime
import json
import os
import re
import subprocess
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import REPO_ROOT  # noqa: E402
from control import gh, github, guardrails_eval, state_commit, switch  # noqa: E402
from lib import miniyaml, runclock  # noqa: E402

__all__ = [
    "Config", "Reader", "parse_ts", "iso", "parse_days", "parse_hhmm", "deadline_utc",
    "deadline_local", "day_start_utc", "load_expected", "expected_items", "sla_items", "run_counts",
    "ceiling_decision", "owner_last_action", "pause_decision", "plan_pages", "page_body", "check_run_start",
    "guardrail_check", "guardrail_state_fn", "takedown_items", "run_lane_script", "takedown_dispatch", "takedowns",
    "lanes", "audit_days", "audit_title", "audit_rows", "audit_item", "owner_audit",
    "check", "apply_plan", "state_patch_fn", "main",
]

WORKFLOW = "heartbeat"
ROUTINES = ("sense", "make", "plan", "review", "retro", "smoke")
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DEFAULT_CEILING = 12
SLA_HOURS = 4
PAUSE_HOURS = 72
WINDOW_DAYS = 7
MAX_PAGES = 5
KEEP_RUN_DATES = 14
MAX_MERGE_LOOKUPS = 20
MAX_REVIEW_LOOKUPS = 30
CEILING_REASON = "daily run ceiling"
CHECK_CONTEXT = "control/check"
OWNER_ACTIVITY_TYPES = ("push", "force_push", "pr_merge", "merge_queue_merge")
DEFAULT_PLAN = os.path.join(".mkt", "heartbeat", "plan.json")
# The second schedule (heartbeat.yml, commented out until a paid campaign runs). A run started
# by it evaluates only the guardrail rows with a 15-minute SLA.
FIFTEEN_MINUTE_CRON = "*/15 * * * *"
# Its switch: heartbeat.yml always declares the schedule (a template sync keeps the file as the
# template has it), and a run of it does anything only while this variable is exactly `true`.
FIFTEEN_MINUTE_SWITCH = "MKT_GUARDRAILS_15MIN"
# The P4 lane scripts (the T1 builder's), each run only when it exists.
TAKEDOWN_SCRIPT = "takedown_dispatch.py"   # in the takedowns step, with the App token
DIGEST_SCRIPT = "t1_digest.py"             # in lanes, with GITHUB_TOKEN, hourly runs only
LANE_TIMEOUT = 300
SESSION_VARS = ("ROLE", "CLAUDE_CODE_REMOTE", "CLAUDECODE")   # the lane scripts refuse under any of them
_ACTION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
# (h) The daily owner audit: the whole days it looks back on, the rows one list names, and the
# control App's login variable (its rows are counted, not listed).
AUDIT_DAYS = 3
AUDIT_MAX_ROWS = 30
CONTROL_BOT_VARIABLE = "MKT_CONTROL_BOT_LOGIN"
STATE_BRANCH = "control-state"
_APP_LOGIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}\[bot\]\Z")
_SHA40 = re.compile(r"^[0-9a-f]{40}\Z")
_REF = re.compile(r"^refs/[A-Za-z0-9._/-]{1,200}\Z")

_LOGIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}\Z")
_PREFIX = re.compile(r"^claude/[a-z0-9][a-z0-9_.-]*/\Z")
_SWITCH = re.compile(r"^[A-Z][A-Z0-9_]{0,63}\Z")
_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)\Z")
# The lock of a one-brief Make run: claude/make/<date>/<brief_id>-lock (CONTRACTS.md section 4).
_BRIEF_LOCK = re.compile(r"^B-\d{4}w\d{2}-\d{2}-lock\Z")


class ConfigError(ValueError):
    """A variable or guardrails.yaml row is not usable."""


# ---------------------------------------------------------------- time helpers

def parse_ts(value):
    """A GitHub timestamp ('2026-10-20T08:00:00Z' or with an offset) as aware UTC, else None."""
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


def iso(dt):
    return dt.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_days(text):
    """'mon', 'mon-fri', 'mon,thu', 'fri-mon', 'daily' -> set of weekday numbers (Monday 0)."""
    s = (text or "").strip().lower()
    if s in ("daily", "all", "mon-sun"):
        return set(range(7))
    out = set()
    if not s:
        raise ConfigError("days is empty")
    for part in s.split(","):
        part = part.strip()
        if "-" in part:
            a, b = [p.strip() for p in part.split("-", 1)]
            if a not in DAYS or b not in DAYS:
                raise ConfigError("days has an unknown day name")
            i, j = DAYS.index(a), DAYS.index(b)
            k = i
            while True:
                out.add(k)
                if k == j:
                    break
                k = (k + 1) % 7
        elif part in DAYS:
            out.add(DAYS.index(part))
        else:
            raise ConfigError("days has an unknown day name")
    return out


def parse_hhmm(text, key="expected_by_utc"):
    m = _HHMM.match((text or "").strip())
    if not m:
        raise ConfigError("%s must be HH:MM (24-hour clock)" % key)
    return int(m.group(1)), int(m.group(2))


def deadline_local(run_date, hhmm, tz):
    """The instant run_date hhmm on the tz clock, with that date's UTC offset (so the time
    stays put in local terms across daylight-saving changes). A time that does not exist on
    the day (inside a spring-forward gap) resolves with the offset before the change."""
    h, m = parse_hhmm(hhmm, "expected_by_local")
    local = datetime.datetime(run_date.year, run_date.month, run_date.day, h, m)
    try:
        aware = local.replace(tzinfo=tz)
    except TypeError:
        aware = local.replace(tzinfo=datetime.timezone.utc)
    return aware.astimezone(datetime.timezone.utc)


def deadline_utc(run_date, hhmm, tz):
    """The instant inside the local day run_date (in tz) whose UTC clock reads hhmm."""
    h, m = parse_hhmm(hhmm)
    for delta in (-1, 0, 1):
        d = run_date + datetime.timedelta(days=delta)
        cand = datetime.datetime(d.year, d.month, d.day, h, m, tzinfo=datetime.timezone.utc)
        if cand.astimezone(tz).date() == run_date:
            return cand
    # A local day without that UTC minute (a short DST day): use the UTC date of the run date.
    return datetime.datetime(run_date.year, run_date.month, run_date.day, h, m, tzinfo=datetime.timezone.utc)


def day_start_utc(run_date, tz):
    """Midnight of run_date in tz, as aware UTC."""
    local = datetime.datetime(run_date.year, run_date.month, run_date.day)
    try:
        aware = local.replace(tzinfo=tz)
    except TypeError:
        aware = local.replace(tzinfo=datetime.timezone.utc)
    return aware.astimezone(datetime.timezone.utc)


# ---------------------------------------------------------------- configuration

class Config(object):
    """Everything check() needs besides GitHub: the clock, the zone and the variables."""

    def __init__(self, now=None, env=None, root=None, slug=None):
        env = os.environ if env is None else env
        self.errors = []
        self.root = root or REPO_ROOT
        self.slug = slug
        self.tz = runclock.zone(env)  # raises runclock.ZoneError
        self.tz_name = runclock.zone_name(env)
        self.now = (now or datetime.datetime.now(datetime.timezone.utc)).astimezone(datetime.timezone.utc)
        self.today = self.now.astimezone(self.tz).date()
        self.owner = (env.get("MKT_OWNER_LOGIN") or "").strip()
        if self.owner and not _LOGIN.match(self.owner):
            self.errors.append("MKT_OWNER_LOGIN is not a GitHub login")
            self.owner = ""
        if not self.owner:
            self.errors.append("MKT_OWNER_LOGIN is not set: pages carry no mention and the 72-hour rule is off")
        # The machine account (CONTRACTS.md 16.2): required, no default. Unset or malformed, its
        # pull requests are not counted and the run ends red; the pages still go out.
        self.bot = ""
        try:
            self.bot = switch.require_login(switch.BOT_VARIABLE, env)
        except switch.LoginError as e:
            self.errors.append("%s; pull requests by the machine account are not counted" % e)
        raw = (env.get("MKT_DAILY_RUN_CEILING") or "").strip()
        self.ceiling = DEFAULT_CEILING
        if raw:
            if raw.isdigit() and int(raw) >= 1:
                self.ceiling = int(raw)
            else:
                self.errors.append("MKT_DAILY_RUN_CEILING is not a whole number of 1 or more; using %d"
                                   % DEFAULT_CEILING)
        enforce = (env.get("MKT_CEILING_ENFORCE") or "").strip().lower() or "kill"
        if enforce not in ("kill", "page"):
            self.errors.append("MKT_CEILING_ENFORCE must be kill or page; using kill")
            enforce = "kill"
        self.enforce = enforce
        self.guardrails_mode = guardrails_mode(env, self.errors)
        self._env = env
        self.schedule = "15min" if (env.get("HEARTBEAT_SCHEDULE") or "").strip() == FIFTEEN_MINUTE_CRON else "hourly"
        self.replay = None   # dry run: the replayed ledger folder (default guardrails_eval.REPLAY_REL)
        self.lower = None    # lower.py (default scripts/control/lower.py)
        server = (env.get("GITHUB_SERVER_URL") or "https://github.com").rstrip("/")
        repo = env.get("GITHUB_REPOSITORY") or ""
        run_id = env.get("GITHUB_RUN_ID") or ""
        self.run_url = ("%s/%s/actions/runs/%s" % (server, repo, run_id)) if (repo and run_id.isdigit()) else ""

    @property
    def date(self):
        return self.today.isoformat()

    def variable_on(self, name):
        """True while the repository variable of an expected row's `switch` is exactly `true`
        (heartbeat.yml passes it in the environment). Unset, empty or any other value: off."""
        return self._env.get(name) == switch.ON


def guardrails_mode(env, errors=None):
    """MKT_GUARDRAILS_MODE: dry-run (also when unset or empty) or live. Anything else is an error
    and runs the dry run."""
    raw = (env.get("MKT_GUARDRAILS_MODE") or "").strip()
    if not raw:
        return guardrails_eval.DEFAULT_MODE
    if raw in guardrails_eval.MODES:
        return raw
    if errors is not None:
        errors.append("MKT_GUARDRAILS_MODE must be dry-run or live; using dry-run")
    return guardrails_eval.DEFAULT_MODE


def load_expected(path=None, root=None):
    """The expected: rows of guardrails.yaml as (rows, errors). A bad row is left out with an error."""
    path = path or os.path.join(root or REPO_ROOT, "guardrails.yaml")
    try:
        data = miniyaml.load(path)
    except (OSError, miniyaml.MiniYamlError) as e:
        return [], ["guardrails.yaml cannot be read (%s)" % e.__class__.__name__]
    rows = data.get("expected")
    if not isinstance(rows, list):
        return [], ["guardrails.yaml has no expected: list"]
    out, errors = [], []
    for n, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            errors.append("expected row %d is not a map" % n)
            continue
        name = (row.get("name") or "").strip()
        label = name if re.match(r"^[a-z0-9_-]{1,32}\Z", name) else "row %d" % n
        prefix = (row.get("branch_prefix") or "").strip()
        if not re.match(r"^[a-z0-9_-]{1,32}\Z", name):
            errors.append("expected %s: name must be a short lowercase word" % label)
            continue
        if not _PREFIX.match(prefix):
            errors.append("expected %s: branch_prefix must look like claude/<routine>/" % label)
            continue
        try:
            days = parse_days(row.get("days"))
        except ConfigError as e:
            errors.append("expected %s: %s" % (label, e))
            continue
        local = (row.get("expected_by_local") or "").strip()
        utc = (row.get("expected_by_utc") or "").strip()
        if local and utc:
            errors.append("expected %s: give expected_by_local or expected_by_utc, not both" % label)
            continue
        if not local and not utc:
            errors.append("expected %s: expected_by_local is empty; fill it in guardrails.yaml" % label)
            continue
        key, by = ("expected_by_local", local) if local else ("expected_by_utc", utc)
        try:
            parse_hhmm(by, key)
        except ConfigError as e:
            errors.append("expected %s: %s" % (label, e))
            continue
        item = {"name": name, "branch_prefix": prefix, "days": days}
        item[key] = by
        variable = row.get("switch")
        if variable is not None:
            if not isinstance(variable, str) or not _SWITCH.match(variable):
                errors.append("expected %s: switch must be the name of a repository variable" % label)
                continue
            item["switch"] = variable
        out.append(item)
    return out, errors


# ---------------------------------------------------------------- the checks (pure)

def _item(key, title_item, date, priority, lines, ids=()):
    """A page item. ids: the vendor ids its title and lines name verbatim (guardrails_eval.page_ids),
    which the PII scan of github.create_issue skips."""
    item = {"key": key, "title": "page: %s %s" % (title_item, date), "priority": priority, "lines": lines}
    if ids:
        item["ids"] = sorted(set(ids))
    return item


def expected_items(cfg, rows, prs):
    """Page items for expected runs whose PR is missing after the expected-by time."""
    items, notes = [], []
    refs = [((p.get("head") or {}).get("ref") or "") for p in prs or [] if isinstance(p, dict)]
    for row in rows:
        if row.get("switch") and not cfg.variable_on(row["switch"]):
            notes.append("%s: off (%s is not true)" % (row["name"], row["switch"]))
            continue
        if cfg.today.weekday() not in row["days"]:
            notes.append("%s: not expected on %s" % (row["name"], DAYS[cfg.today.weekday()]))
            continue
        if row.get("expected_by_local"):
            due = deadline_local(cfg.today, row["expected_by_local"], cfg.tz)
        else:
            due = deadline_utc(cfg.today, row["expected_by_utc"], cfg.tz)
        prefix = "%s%s/" % (row["branch_prefix"], cfg.date)
        if cfg.now < due:
            notes.append("%s: not due before %s" % (row["name"], iso(due)))
            continue
        if any(r.startswith(prefix) for r in refs):
            notes.append("%s: PR present under %s" % (row["name"], prefix))
            continue
        items.append(_item("missing-run-" + row["name"], "missing run %s" % row["name"], cfg.date, 2, [
            "No pull request from a branch under `%s` exists, and it was expected by %s (UTC)."
            % (prefix, iso(due)),
            "Runbook: `runbooks/no-pr-today.md`.",
        ]))
    return items, notes


def check_run_start(statuses):
    """(state, start): the newest control/check state ("missing" when there is none) and, when
    that state is pending or error, the time the current check started: the oldest status of
    the newest unbroken run of pending and error statuses. A rerun after a result starts a new
    run, so an old pull request that is re-checked is not late."""
    rows = []
    for i, s in enumerate(statuses or []):
        if isinstance(s, dict) and s.get("context") == CHECK_CONTEXT:
            t = parse_ts(s.get("created_at") or s.get("updated_at"))
            if t is not None:
                rows.append((t, -i, s.get("state") or ""))   # GitHub lists newest first
    if not rows:
        return "missing", None
    rows.sort()
    state = rows[-1][2]
    if state not in ("pending", "error"):
        return state, None
    start = rows[-1][0]
    for t, _i, st in reversed(rows):
        if st not in ("pending", "error"):
            break
        start = t
    return state, start


def is_claude_pr_into_main(pr):
    return (isinstance(pr, dict) and pr.get("state", "open") == "open"
            and ((pr.get("base") or {}).get("ref") == "main")
            and ((pr.get("head") or {}).get("ref") or "").startswith("claude/"))


def sla_items(cfg, open_prs, statuses_of, commit_time_of):
    """Page items for open claude/ PRs into main whose control/check is missing, pending or
    error more than 4 hours after the current check started (check_run_start).

    statuses_of(sha) -> list of statuses; commit_time_of(sha) -> aware datetime or None.
    Both may raise gh.GhError; the PR is then reported as an error, not paged.
    """
    items, notes, errors = [], [], []
    limit = datetime.timedelta(hours=SLA_HOURS)
    for pr in sorted([p for p in open_prs or [] if is_claude_pr_into_main(p)],
                     key=lambda p: p.get("number") or 0):
        n = pr.get("number")
        sha = (pr.get("head") or {}).get("sha") or ""
        created = parse_ts(pr.get("created_at"))
        if not isinstance(n, int) or not re.match(r"^[0-9a-f]{40}\Z", sha) or created is None:
            errors.append("an open pull request lacks a number, head sha or creation time")
            continue
        if cfg.now - created <= limit:
            continue  # cannot be late yet
        try:
            state, started = check_run_start(statuses_of(sha))
        except gh.GhError as e:
            errors.append("PR %d: statuses unreadable (%s)" % (n, e.status or "no status"))
            continue
        if state not in ("missing", "pending", "error"):
            continue
        if started is not None:
            ref = started
        else:
            ref = created
            try:
                pushed = commit_time_of(sha)
            except gh.GhError:
                pushed = None
            if pushed and pushed > ref:
                ref = pushed
        age = cfg.now - ref
        if age <= limit:
            continue
        hours = int(age.total_seconds() // 3600)
        items.append(_item("sla-%d" % n, "control/check SLA PR %d" % n, cfg.date, 3, [
            "Pull request #%d has `control/check` %s on its head commit %s, %d hours after %s (UTC)."
            % (n, state, sha[:7], hours, iso(ref)),
            "The SLA is 4 hours. Look at the `control-check` runs for this pull request in the Actions tab"
            + ("; an error means the check could not run: rerun the workflow." if state == "error" else "."),
        ]))
        notes.append("PR %d: control/check %s for %d h" % (n, state, hours))
    return items, notes, errors


def run_counts(cfg, refs_by_routine, prs):
    """{'runs', 'locks', 'duplicates', 'prs', 'ceiling', 'over'} for the run date.

    refs_by_routine: {routine: [full ref names under refs/heads/claude/<routine>/<date>/]}.
    """
    locks = dups = 0
    for routine, refs in (refs_by_routine or {}).items():
        base = "refs/heads/claude/%s/%s/" % (routine, cfg.date)
        for ref in refs or []:
            if not isinstance(ref, str) or not ref.startswith(base):
                continue
            leaf = ref[len(base):]
            if leaf == "lock" or _BRIEF_LOCK.match(leaf):
                locks += 1
            elif leaf.startswith("duplicate-") and "/" not in leaf:
                dups += 1
    by_bot = 0
    for p in prs or []:
        if not cfg.bot:
            break   # no machine account login: nothing is counted as its pull requests
        if not isinstance(p, dict) or ((p.get("user") or {}).get("login") or "").lower() != cfg.bot.lower():
            continue
        t = parse_ts(p.get("created_at"))
        if t and t.astimezone(cfg.tz).date() == cfg.today:
            by_bot += 1
    runs = locks + dups
    out = {"runs": runs, "locks": locks, "duplicates": dups, "prs": by_bot,
           "ceiling": cfg.ceiling, "over": runs > cfg.ceiling}
    if not cfg.bot:
        del out["prs"]
    return out


def ceiling_decision(cfg, counts, prev_state):
    """(items, kill) for the daily run ceiling. kill is a dict or None (at most once per run date)."""
    if not counts or not counts.get("over"):
        return [], None
    already = bool((((prev_state or {}).get("runs") or {}).get(cfg.date) or {}).get("ceiling_kill"))
    kill = None
    if cfg.enforce == "kill" and not already:
        kill = {"scope": "all", "target": "", "agents": "", "reason": CEILING_REASON}
    if cfg.enforce == "kill":
        action = ("A kill row with scope all (reason \"%s\") is being written to `control/kill.yaml` on "
                  "`control-state`; every session stops at its next tool call." % CEILING_REASON) if not already \
            else "The kill row for today was already written once; it is not written again today."
        clear = ("To resume: find the cause, then run the `kill` workflow with action `clear`, scope `all` "
                 "(`runbooks/kill.md`, Undo).")
    else:
        action = "MKT_CEILING_ENFORCE is page: no kill row is written."
        clear = "To stop the runs: the `kill` workflow, scope `all` (`runbooks/kill.md`)."
    items = [_item("ceiling", "daily run ceiling", cfg.date, 0, [
        "%d runs today (%d lock and %d duplicate branches) against a ceiling of %d."
        % (counts["runs"], counts["locks"], counts["duplicates"], counts["ceiling"]),
        action,
        clear,
    ])]
    return items, kill


def owner_last_action(times, stored):
    """The newest of the found action times and the stored last_owner_action (aware UTC or None)."""
    best = parse_ts(stored) if stored else None
    for t in times:
        if t is not None and (best is None or t > best):
            best = t
    return best


def pause_decision(cfg, last, prev_state):
    """(pause_72h, items). Pages once, when pause_72h flips from false to true."""
    pause = last is None or (cfg.now - last) > datetime.timedelta(hours=PAUSE_HOURS)
    was = bool((prev_state or {}).get("pause_72h"))
    items = []
    if pause and not was:
        since = ("since %s (UTC)" % iso(last)) if last else "in the last %d days" % WINDOW_DAYS
        items.append(_item("pause-72h", "72-hour pause", cfg.date, 1, [
            "No owner action (merge, review, comment or push to main) %s. `pause_72h` is now true in "
            "`control/state.json`: T1 and T2 external actions pause; the controls keep running." % since,
            "Any merge, review, comment or push to main by you lifts it at the next heartbeat.",
        ]))
    return pause, items


def page_body(cfg, item):
    lines = []
    if cfg.owner:
        lines.append("@%s heartbeat page." % cfg.owner)
    else:
        lines.append("Heartbeat page. MKT_OWNER_LOGIN is not set, so nobody was mentioned.")
    lines.append("")
    lines.extend(item["lines"])
    lines.append("")
    if cfg.run_url:
        lines.append("Heartbeat run: %s" % cfg.run_url)
    lines.append("Write the cause in a comment, then close this issue.")
    lines.append("")
    lines.append("<!-- heartbeat %s %s -->" % (item["key"], cfg.date))
    return "\n".join(lines) + "\n"


def plan_pages(cfg, items, existing_titles, cap=MAX_PAGES):
    """(to_create, duplicates, deferred). to_create is a list of items, maybe with a summary item."""
    fresh, dups = [], []
    for it in sorted(items, key=lambda i: (i["priority"], i["key"])):
        (dups if it["title"] in existing_titles else fresh).append(it)
    if len(fresh) <= cap:
        return fresh, dups, []
    summary_title = "page: heartbeat summary %s" % cfg.date
    if summary_title in existing_titles:
        return fresh[:cap], dups, fresh[cap:]
    head, rest = fresh[:cap - 1], fresh[cap - 1:]
    summary = _item("summary", "heartbeat summary", cfg.date, 9, [
        "This run found %d more items than the %d pages one run may open. They get their own pages "
        "in the next runs:" % (len(rest), cap - 1),
    ] + ["- %s" % it["title"] for it in rest], ids=[i for it in rest for i in it.get("ids") or ()])
    return head + [summary], dups, rest


# ---------------------------------------------------------------- GitHub reads

class Reader(object):
    """Every GitHub read check() makes, through control.gh (GH_TOKEN)."""

    def __init__(self, slug=None):
        self.slug = slug
        self._commit_times = {}

    def path(self, suffix):
        return gh.repo_path(suffix, self.slug)

    def recent_prs(self):
        """The 100 newest pull requests, any state (one page)."""
        return gh.get(self.path("pulls"), params={"state": "all", "sort": "created", "direction": "desc",
                                                   "per_page": 100}) or []

    def open_prs(self):
        return github.list_prs("open", base="main", slug=self.slug) or []

    def closed_prs(self):
        """The 100 most recently updated closed pull requests (one page)."""
        return gh.get(self.path("pulls"), params={"state": "closed", "sort": "updated", "direction": "desc",
                                                   "per_page": 100}) or []

    def pr(self, number):
        return github.get_pr(number, self.slug) or {}

    def statuses(self, sha):
        return github.list_statuses(sha, self.slug) or []

    def commit_time(self, sha):
        if sha not in self._commit_times:
            data = gh.get(self.path("commits/" + sha)) or {}
            self._commit_times[sha] = parse_ts((((data.get("commit") or {}).get("committer")) or {}).get("date"))
        return self._commit_times[sha]

    def refs(self, prefix):
        """Full ref names that start with refs/heads/<prefix> (git/matching-refs)."""
        data = gh.get(self.path("git/matching-refs/heads/" + prefix)) or []
        return [r.get("ref") for r in data if isinstance(r, dict) and isinstance(r.get("ref"), str)]

    def activity(self, owner):
        return gh.get(self.path("activity"), params={"ref": "refs/heads/main", "actor": owner,
                                                      "time_period": "week", "per_page": 100}) or []

    def issue_comments(self, since):
        return gh.get(self.path("issues/comments"), params={"sort": "created", "direction": "desc",
                                                             "since": since, "per_page": 100},
                      paginate=True) or []

    def review_comments(self, since):
        return gh.get(self.path("pulls/comments"), params={"sort": "created", "direction": "desc",
                                                            "since": since, "per_page": 100},
                      paginate=True) or []

    def reviews(self, number):
        return github.list_pr_reviews(number, self.slug) or []

    def page_issues(self, since):
        return github.list_issues("all", labels=["page"], since=since, slug=self.slug) or []

    def rule_suites(self):
        """(h) The ruleset bypasses of the last week (GET rulesets/rule-suites). GitHub may refuse
        it to GITHUB_TOKEN (build plan Q25)."""
        return gh.get(self.path("rulesets/rule-suites"), params={"time_period": "week", "rule_suite_result": "bypass",
                                                                  "per_page": 100}, paginate=True) or []

    def main_activity(self):
        """(h) The fallback for the bypasses: every actor's activity on main in the last week."""
        return gh.get(self.path("activity"), params={"ref": "refs/heads/main", "time_period": "week",
                                                      "per_page": 100}, paginate=True) or []

    def state_commits(self, since, until):
        """(h) The commits on control-state between two times (GET commits?sha=control-state)."""
        return gh.get(self.path("commits"), params={"sha": STATE_BRANCH, "since": since, "until": until,
                                                     "per_page": 100}, paginate=True) or []

    def actions_ledger(self):
        """control/ledger/actions.md on control-state as text, or None when it does not exist."""
        text, _sha = state_commit.read(guardrails_eval.ACTIONS_LEDGER, slug=self.slug)
        return text

    def state(self):
        text, _sha = state_commit.read(state_commit.STATE_PATH, slug=self.slug)
        if text is None:
            return dict(state_commit.DEFAULT_STATE)
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("control/state.json is not an object")
        return data

    def create_page(self, title, body, owner, ids=()):
        """ids: the vendor ids the page names verbatim (the PII scan skips them)."""
        assignees = [owner] if owner else []
        try:
            return github.create_issue(title, body, labels=["page"], assignees=assignees, slug=self.slug, ids=ids)
        except gh.GhError as e:
            if assignees and e.status == 422:
                # The login cannot be assigned here; the @mention in the body still notifies.
                return github.create_issue(title, body, labels=["page"], slug=self.slug, ids=ids)
            raise


def _login(obj):
    return ((obj or {}).get("user") or {}).get("login") or ""


def owner_action_times(cfg, reader, open_prs, closed_prs):
    """(times, sources_ok, errors): owner action times found in the window, from five sources."""
    times, errors = [], []
    ok = 0
    owner = cfg.owner
    since_dt = cfg.now - datetime.timedelta(days=WINDOW_DAYS)
    since = iso(since_dt)

    try:
        for it in reader.activity(owner):
            if not isinstance(it, dict) or ((it.get("actor") or {}).get("login") or "") != owner:
                continue
            if it.get("activity_type") in OWNER_ACTIVITY_TYPES and it.get("ref") in ("refs/heads/main", "main"):
                times.append(parse_ts(it.get("timestamp")))
        ok += 1
    except gh.GhError as e:
        errors.append("owner activity on main unreadable (%s)" % (e.status or "no status"))

    for name, fetch in (("issue comments", reader.issue_comments), ("review comments", reader.review_comments)):
        try:
            for c in fetch(since):
                if isinstance(c, dict) and _login(c) == owner:
                    times.append(parse_ts(c.get("created_at")))
            ok += 1
        except gh.GhError as e:
            errors.append("%s unreadable (%s)" % (name, e.status or "no status"))

    if closed_prs is not None:
        merged = []
        for p in closed_prs:
            t = parse_ts((p or {}).get("merged_at")) if isinstance(p, dict) else None
            if t and t >= since_dt and isinstance(p.get("number"), int):
                merged.append((t, p["number"]))
        merged.sort(reverse=True)
        best = max([t for t in times if t] or [since_dt])
        try:
            for t, n in merged[:MAX_MERGE_LOOKUPS]:
                if t <= best:
                    break
                detail = reader.pr(n)
                if ((detail.get("merged_by") or {}).get("login") or "") == owner:
                    times.append(t)
                    break
            ok += 1
        except gh.GhError as e:
            errors.append("merged pull requests unreadable (%s)" % (e.status or "no status"))

    candidates = {}
    for p in list(open_prs or []) + list(closed_prs or []):
        if not isinstance(p, dict) or not isinstance(p.get("number"), int):
            continue
        t = parse_ts(p.get("updated_at"))
        if p.get("state") == "open" or (t and t >= since_dt):
            candidates[p["number"]] = t or since_dt
    order = sorted(candidates.items(), key=lambda kv: kv[1], reverse=True)[:MAX_REVIEW_LOOKUPS]
    try:
        for n, _t in order:
            for r in reader.reviews(n):
                if isinstance(r, dict) and _login(r) == owner:
                    times.append(parse_ts(r.get("submitted_at")))
        ok += 1
    except gh.GhError as e:
        errors.append("reviews unreadable (%s)" % (e.status or "no status"))
    return [t for t in times if t is not None], ok, errors


# ---------------------------------------------------------------- (f) numeric guardrails

def guardrail_check(cfg, reader, prev, guardrails=None):
    """(items, summary, notes, errors) for the numeric guardrails. summary goes into the plan as
    `guardrails`; its state_changes are what apply writes to guardrail_state.<mode>."""
    mode = cfg.guardrails_mode
    notes, errors = [], []
    stored = ((prev or {}).get("guardrail_state") or {}) if isinstance(prev, dict) else {}
    state = dict(stored.get(mode) or {}) if isinstance(stored, dict) else {}
    if prev is None:
        notes.append("guardrails: control/state.json unreadable, so the edges start from an empty state "
                     "(a trip that already fired may page again)")
    actions_text = None
    if mode == "live":
        try:
            actions_text = reader.actions_ledger()
        except (gh.GhError, state_commit.StateError) as e:
            errors.append("guardrails: %s unreadable (%s)" % (guardrails_eval.ACTIONS_LEDGER, e.__class__.__name__))
    try:
        res = guardrails_eval.evaluate(mode=mode, clock=cfg.now, guardrails=guardrails, replay=cfg.replay,
                                       root=cfg.root, zone=cfg.tz, state=state, schedule=cfg.schedule,
                                       actions_text=actions_text, lower=cfg.lower)
    except Exception as e:  # noqa: BLE001 - a guardrail fault must not stop the other heartbeat checks
        errors.append("guardrails: evaluation failed (%s)" % e.__class__.__name__)
        return [], None, notes, errors
    notes.extend("guardrails: %s" % n for n in res["notes"])
    errors.extend("guardrails: %s" % e for e in res["errors"])
    items = []
    for trip in res["trips"]:
        title_item, lines = guardrails_eval.page_item(trip, mode, res.get("replay"))
        # The marker key comes from the trigger key, which never holds a PII-shaped scope (24.3).
        items.append(_item("guardrail-%s" % trip["key"].replace("/", "-"), title_item, cfg.date,
                           0 if trip["schedule"] == "15min" else 1, lines, ids=guardrails_eval.page_ids(trip)))
    c = res["counts"]
    summary = {
        "mode": mode, "schedule": res["schedule"], "replay": res.get("replay"), "clock": res["clock"],
        "ledger_clock": res["ledger_clock"], "counts": c,
        "skipped": [{"id": r["id"], "status": r["status"], "note": r.get("note", "")}
                    for r in res["rows"] if r["status"] not in ("evaluated",)],
        "trips": [{k: t.get(k) for k in ("id", "key", "scope", "value", "threshold", "unit", "sla", "schedule", "does",
                                          "lanes", "lower", "crossed_at", "fired_at", "latency_seconds", "within_sla",
                                          "notes")} for t in res["trips"]],
        "rearmed": res["rearmed"],
        "state_changes": res["changes"],
    }
    notes.append("guardrails: %s, %s schedule, %d rows evaluated, %d trips, %d re-armed"
                 % (mode, res["schedule"], c.get("evaluated", 0), c.get("trips", 0), c.get("rearmed", 0)))
    return items, summary, notes, errors


def takedown_items(cfg, result):
    """(g) Page items from takedown_dispatch.py's result: "takedown late" for each row whose action
    is not undone 90 minutes after `at`, "takedown blocked" for each live action whose lane is shut."""
    items = []
    result = result if isinstance(result, dict) else {}

    def clean(entry):
        aid = str(entry.get("action_id") or "")
        lane = str(entry.get("lane") or "")
        return (aid if _ACTION_ID.match(aid) else None), (lane if guardrails_eval.valid_lane(lane) else "?")

    for entry in result.get("shut") or []:
        if not isinstance(entry, dict):
            continue
        aid, lane = clean(entry)
        if aid is None:
            continue
        switch = str(entry.get("switch") or "")
        switch = switch if re.match(r"^MKT_LANE_[A-Z0-9_]+_ENABLED\Z", switch) else "the lane switch"
        items.append(_item("takedown-blocked-%s" % aid, "takedown blocked %s" % aid, cfg.date, 0, [
            "The takedown row for action `%s` on lane `%s` (written %s UTC) cannot run: `%s` is not exactly "
            "`true`, and `undo-<lane>` starts nothing while its lane is shut. Nothing was dispatched."
            % (aid, lane, entry.get("at") if parse_ts(entry.get("at")) else "?", switch),
            "Open the lane (set `%s` to `true`): the next heartbeat dispatches the undo. Or revert the action at "
            "the vendor by hand and append `undone: owner` for this id to `control/ledger/actions.md` on "
            "`control-state`: `runbooks/takedown-undo.md`." % switch,
        ]))
    what = {
        "in-doubt": "A ship or an undo of this action has a started line and no outcome line, so `undo-<lane>` "
                    "refuses. Check the vendor, append the outcome line by hand, then the next heartbeat "
                    "dispatches the undo.",
        "unknown": "`control/ledger/actions.md` cannot be read, so the heartbeat cannot tell whether the undo "
                   "ran. Look at the `undo-<lane>` runs.",
    }
    for entry in result.get("late") or []:
        if not isinstance(entry, dict):
            continue
        aid, lane = clean(entry)
        if aid is None:
            continue
        minutes = entry.get("minutes") if isinstance(entry.get("minutes"), int) else 0
        state = entry.get("state") if entry.get("state") in ("live", "waiting", "in-doubt", "unknown") else "live"
        items.append(_item("takedown-%s" % aid, "takedown late %s" % aid, cfg.date, 0, [
            "The takedown row for action `%s` on lane `%s` was written %d minutes ago and "
            "`control/ledger/actions.md` has no `undone` line for it; the undo is due within 2 hours of the row."
            % (aid, lane, minutes),
            what.get(state, "Look at the `undo-<lane>` runs of this action: a refused or failed undo paged its "
                            "reason. Run `undo-<lane>` by hand with this action id, or revert at the vendor and "
                            "append `undone: owner`: `runbooks/takedown-undo.md`."),
        ]))
    return items


# ---------------------------------------------------------------- check

def check(cfg, reader=None, guardrails=None):
    """Run every check, open the pages, return the plan (a JSON-able dict). On the 15-minute
    schedule only the guardrail rows with a 15-minute SLA run."""
    reader = reader or Reader(cfg.slug)
    errors = list(cfg.errors)
    notes = []
    items = []
    full = cfg.schedule != "15min"

    try:
        prev = reader.state()
    except (gh.GhError, state_commit.StateError, ValueError) as e:
        errors.append("control/state.json unreadable (%s)" % e.__class__.__name__)
        prev = None

    def fetch(what, fn, default=None):
        try:
            return fn()
        except gh.GhError as e:
            errors.append("%s unreadable (%s)" % (what, e.status or "no status"))
            return default

    if full:
        recent = fetch("recent pull requests", reader.recent_prs)
        open_prs = fetch("open pull requests", reader.open_prs)
        closed = fetch("closed pull requests", reader.closed_prs)
        plan = _full_checks(cfg, reader, guardrails, prev, recent, open_prs, closed, items, notes, errors)
    else:
        notes.append("15-minute run: only the guardrail rows with a 15-minute SLA; the hourly run does the rest")
        plan = {"runs": None, "kill": None, "owner": None}

    # (f) numeric guardrails
    g_items, g_summary, g_notes, g_errors = guardrail_check(cfg, reader, prev, guardrails)
    items.extend(g_items)
    notes.extend(g_notes)
    errors.extend(g_errors)

    # pages
    created, duplicates, deferred = [], [], []
    try:
        existing = reader.page_issues(iso(day_start_utc(cfg.today, cfg.tz)))
        start = day_start_utc(cfg.today, cfg.tz)
        titles = set(i.get("title") for i in existing
                     if isinstance(i, dict) and (parse_ts(i.get("created_at")) or start) >= start)
    except gh.GhError as e:
        errors.append("page issues unreadable (%s): no page opened this run" % (e.status or "no status"))
        titles = None
    if titles is not None:
        to_create, dup_items, deferred_items = plan_pages(cfg, items, titles)
        duplicates = [i["title"] for i in dup_items]
        deferred = [i["title"] for i in deferred_items]
        for it in to_create:
            try:
                made = reader.create_page(it["title"], page_body(cfg, it), cfg.owner, ids=it.get("ids") or ()) or {}
                created.append({"title": it["title"], "number": made.get("number")})
            except (gh.GhError, github.Refused) as e:
                errors.append("page not opened: %s (%s)" % (it["title"], getattr(e, "status", None) or
                                                           e.__class__.__name__))

    return {
        "version": 1,
        "date": cfg.date,
        "now": iso(cfg.now),
        "zone": cfg.tz_name,
        "schedule": cfg.schedule,
        "runs": plan["runs"],
        "kill": plan["kill"],
        "owner": plan["owner"],
        "guardrails": g_summary,
        "pages": {"created": created, "duplicates": duplicates, "deferred": deferred},
        "notes": notes,
        "errors": errors,
    }


def _full_checks(cfg, reader, guardrails, prev, recent, open_prs, closed, items, notes, errors):
    """Checks (a) to (d) of the hourly run. Appends to items, notes and errors; returns
    {"runs", "kill", "owner"}."""
    # (a) expected runs
    rows, row_errors = load_expected(guardrails, cfg.root)
    errors.extend(row_errors)
    if recent is not None:
        got, n = expected_items(cfg, rows, recent)
        items.extend(got)
        notes.extend(n)

    # (b) control/check SLA
    if open_prs is not None:
        got, n, errs = sla_items(cfg, open_prs, reader.statuses, reader.commit_time)
        items.extend(got)
        notes.extend(n)
        errors.extend(errs)

    # (c) run ceiling
    counts = None
    refs = {}
    try:
        for routine in ROUTINES:
            refs[routine] = reader.refs("claude/%s/%s" % (routine, cfg.date))
        counts = run_counts(cfg, refs, recent or [])
    except gh.GhError as e:
        errors.append("run branches unreadable (%s)" % (e.status or "no status"))
    kill = None
    if counts is not None:
        got, kill = ceiling_decision(cfg, counts, prev if prev is not None else {"runs": {}})
        if prev is None and kill is not None:
            # Without the stored state the once-per-day rule cannot be checked: apply re-reads it.
            notes.append("state unreadable: apply checks the once-per-day rule again")
        items.extend(got)
        if "prs" in counts:
            notes.append("runs today: %d (ceiling %d), PRs by %s today: %d"
                         % (counts["runs"], counts["ceiling"], cfg.bot, counts["prs"]))
        else:
            notes.append("runs today: %d (ceiling %d), PRs by the machine account today: not counted (%s)"
                         % (counts["runs"], counts["ceiling"], switch.BOT_VARIABLE))

    # (d) 72-hour rule
    owner = None
    if cfg.owner:
        times, ok, errs = owner_action_times(cfg, reader, open_prs or [], closed)
        errors.extend(errs)
        if ok == 0:
            errors.append("no owner-action source could be read: pause_72h left as it was")
        else:
            stored = (prev or {}).get("last_owner_action") or ""
            last = owner_last_action(times, stored)
            pause, got = pause_decision(cfg, last, prev or {})
            if prev is None:
                got = []  # cannot tell a flip without the stored state; dedupe would still hold
            items.extend(got)
            owner = {"last_owner_action": iso(last) if last else "", "pause_72h": pause}
            notes.append("last owner action: %s; pause_72h %s" % (owner["last_owner_action"] or "none found",
                                                                  "true" if pause else "false"))
    return {"runs": counts, "kill": kill, "owner": owner}


# ---------------------------------------------------------------- apply

def state_patch_fn(plan):
    """The pure state.json update for a plan: runs.<date> merged, owner fields set, 14 dates kept."""
    date = plan.get("date")
    now = parse_ts(plan.get("now"))
    counts = plan.get("runs")
    owner = plan.get("owner")
    killed = bool(plan.get("_ceiling_killed"))

    def fn(state):
        runs = state.get("runs") if isinstance(state.get("runs"), dict) else {}
        if counts is not None and date:
            entry = dict(runs.get(date) or {}) if isinstance(runs.get(date), dict) else {}
            for k in ("runs", "locks", "duplicates", "prs", "ceiling", "over"):
                if k in counts:
                    entry[k] = counts[k]
            entry["ceiling_kill"] = bool(entry.get("ceiling_kill")) or killed
            runs[date] = entry
        elif killed and date:
            entry = dict(runs.get(date) or {}) if isinstance(runs.get(date), dict) else {}
            entry["ceiling_kill"] = True
            runs[date] = entry
        for old in sorted(runs)[:-KEEP_RUN_DATES]:
            del runs[old]
        state["runs"] = runs
        if owner is not None:
            stored = parse_ts(state.get("last_owner_action") or "")
            found = parse_ts(owner.get("last_owner_action") or "")
            last = found if (found and (stored is None or found > stored)) else stored
            state["last_owner_action"] = iso(last) if last else ""
            if last is not None and now is not None:
                state["pause_72h"] = (now - last) > datetime.timedelta(hours=PAUSE_HOURS)
            else:
                state["pause_72h"] = bool(owner.get("pause_72h"))
        return state
    return fn


def _ceiling_flag_fn(date, value):
    def fn(state):
        runs = state.get("runs") if isinstance(state.get("runs"), dict) else {}
        entry = dict(runs.get(date) or {}) if isinstance(runs.get(date), dict) else {}
        entry["ceiling_kill"] = value
        runs[date] = entry
        state["runs"] = runs
        return state
    return fn


def apply_plan(plan, slug=None):
    """Write the kill row (when planned, once per run date) and control/state.json. Returns a summary.

    The once-per-day flag runs.<date>.ceiling_kill is written before the row: when the flag
    cannot be written, no row is added (the check step already paged), so a row the owner
    clears never comes back that day. When the row then fails, the flag is reset (best effort)
    so the next hour tries again, and the error is raised."""
    out = {"kill": None, "state": None}
    date = plan.get("date") or ""
    if plan.get("kill"):
        text, _sha = state_commit.read(state_commit.STATE_PATH, slug=slug)
        state = json.loads(text) if text else {}
        done = bool((((state or {}).get("runs") or {}).get(date) or {}).get("ceiling_kill"))
        if done:
            out["kill"] = {"skipped": "already written for %s" % date}
        elif not re.match(r"^\d{4}-\d{2}-\d{2}\Z", date):
            raise ValueError("the plan has no run date for the once-per-day flag")
        else:
            state_commit.update_state_json(_ceiling_flag_fn(date, True), workflow=WORKFLOW,
                                           summary="ceiling_kill %s" % date, slug=slug)
            k = plan["kill"]
            try:
                res = state_commit.add_kill_row(k.get("scope", "all"), k.get("target", ""), k.get("agents", ""),
                                                k.get("reason", CEILING_REASON), workflow=WORKFLOW, slug=slug)
            except (state_commit.StateError, gh.GhError):
                try:
                    state_commit.update_state_json(_ceiling_flag_fn(date, False), workflow=WORKFLOW,
                                                   summary="ceiling_kill %s reset" % date, slug=slug)
                except (state_commit.StateError, gh.GhError):
                    pass
                raise
            out["kill"] = res
            plan = dict(plan, _ceiling_killed=True)
    res = state_commit.update_state_json(state_patch_fn(plan), workflow=WORKFLOW,
                                         summary="runs %s" % date if re.match(r"^\d{4}-\d{2}-\d{2}\Z", date)
                                         else "update", slug=slug)
    out["state"] = res
    # The guardrail edges, in their own commit after the runs and owner fields, so a refusal here
    # (a control-state that does not accept guardrail_state yet) leaves those written.
    g = plan.get("guardrails") or {}
    changes = g.get("state_changes") or {}
    if g.get("mode") in guardrails_eval.MODES and (changes.get("set") or changes.get("clear")):
        try:
            out["guardrails"] = state_commit.update_state_json(
                guardrail_state_fn(g["mode"], changes), workflow=WORKFLOW,
                summary="guardrail_state %s, %d fired, %d re-armed" % (g["mode"], len(changes.get("set") or {}),
                                                                       len(changes.get("clear") or [])), slug=slug)
        except state_commit.Refused as e:
            raise state_commit.Refused("guardrail_state not written (the trips page again next run): %s" % e)
    return out


def guardrail_state_fn(mode, changes):
    """The pure state.json update for the guardrail edges: guardrail_state.<mode> gets the fired
    keys and loses the re-armed ones; an empty map is removed."""
    def fn(state):
        return guardrails_eval.apply_changes(state, mode, changes)
    return fn


# ---------------------------------------------------------------- (h) the daily owner audit

def audit_days(cfg, days=AUDIT_DAYS):
    """The last whole days on the MKT_TZ clock, oldest first; yesterday is the last one."""
    return [cfg.today - datetime.timedelta(days=k) for k in range(days, 0, -1)]


def audit_title(day):
    return "page: bypasses and control-state commits %s" % day.isoformat()


def _is_control_app(login, control):
    """True when a login (a commit author, a rule suite actor) is the control App's. control is
    MKT_CONTROL_BOT_LOGIN, '' while unset: then nothing counts as the App's."""
    if not control or not login:
        return False
    c = control.lower()
    bare = c[:-len("[bot]")] if c.endswith("[bot]") else c
    return login.lower() in (bare, bare + "[bot]")


def _plain_login(value):
    """A login as a page names it (a user login or an App's <slug>[bot]), else ''."""
    v = value.strip() if isinstance(value, str) else ""
    return v if (_LOGIN.match(v) or _APP_LOGIN.match(v)) else ""


def _plain_sha(value):
    v = str(value or "").lower()
    return v if _SHA40.match(v) else ""


def _in_day(t, start, end):
    return t is not None and start <= t < end


def audit_rows(day, tz, suites, activity, commits, control):
    """The rows of one day. suites, activity and commits are the API lists, or None when unread.
    Returns {"bypasses", "pushes", "commits"} (each a list of rows, or None when its list is
    unread; pushes is None too when it was not needed) and {"app_bypasses", "app_commits"} counts.
    A row holds plain values only: who, at (UTC), ref, sha and, for a push, its kind."""
    start, end = day_start_utc(day, tz), day_start_utc(day + datetime.timedelta(days=1), tz)
    out = {"bypasses": None, "pushes": None, "commits": None, "app_bypasses": 0, "app_commits": 0}
    if suites is not None:
        out["bypasses"] = []
        for s in suites:
            if not isinstance(s, dict) or s.get("result") != "bypass":
                continue
            t = parse_ts(s.get("pushed_at"))
            if not _in_day(t, start, end):
                continue
            who = _plain_login(s.get("actor_name"))
            if _is_control_app(who, control):
                out["app_bypasses"] += 1
                continue
            ref = s.get("ref") if isinstance(s.get("ref"), str) and _REF.match(s.get("ref")) else ""
            out["bypasses"].append({"who": who, "at": iso(t), "ref": ref, "sha": _plain_sha(s.get("after_sha"))})
    elif activity is not None:
        out["pushes"] = []
        for a in activity:
            if not isinstance(a, dict) or a.get("activity_type") not in ("push", "force_push"):
                continue
            if a.get("ref") not in ("refs/heads/main", "main"):
                continue
            t = parse_ts(a.get("timestamp"))
            if not _in_day(t, start, end):
                continue
            out["pushes"].append({"who": _plain_login((a.get("actor") or {}).get("login")
                                                      if isinstance(a.get("actor"), dict) else ""),
                                  "at": iso(t), "ref": "refs/heads/main", "sha": _plain_sha(a.get("after")),
                                  "kind": a.get("activity_type")})
    if commits is not None:
        out["commits"] = []
        for c in commits:
            if not isinstance(c, dict):
                continue
            git = c.get("commit") if isinstance(c.get("commit"), dict) else {}
            t = parse_ts(((git.get("committer") or {}) if isinstance(git.get("committer"), dict) else {}).get("date"))
            if not _in_day(t, start, end):
                continue
            who = _plain_login((c.get("author") or {}).get("login") if isinstance(c.get("author"), dict) else "")
            if _is_control_app(who, control):
                out["app_commits"] += 1
                continue
            committer = _plain_login((c.get("committer") or {}).get("login")
                                     if isinstance(c.get("committer"), dict) else "")
            out["commits"].append({"who": who, "committer": committer, "at": iso(t), "sha": _plain_sha(c.get("sha"))})
    return out


def _confirm(rows):
    """True when a day has a row to confirm, or a list that could not be read."""
    if rows["commits"] is None or (rows["bypasses"] is None and rows["pushes"] is None):
        return True
    return bool(rows["bypasses"] or rows["pushes"] or rows["commits"])


def _listed(rows, line):
    out = [line(r) for r in rows[:AUDIT_MAX_ROWS]]
    if len(rows) > AUDIT_MAX_ROWS:
        out.append("- %d more, not listed here" % (len(rows) - AUDIT_MAX_ROWS))
    return out


def audit_item(cfg, day, rows, control, suites_status=None):
    """The page item of one day (its title carries the day it covers, not today's date)."""
    zone = cfg.tz_name
    lines = ["Rows to confirm for %s (%s): the ruleset bypasses and the commits on `%s` of that day, except "
             "the control App's own writes. Close this issue when each row was you." % (day.isoformat(), zone,
                                                                                        STATE_BRANCH), ""]

    def who(r):
        return "`%s`" % r["who"] if r["who"] else "an unknown login"

    if rows["bypasses"] is not None:
        lines.append("Ruleset bypasses:")
        lines += _listed(rows["bypasses"], lambda r: "- %s at %s (UTC) on `%s`, commit `%s`" % (
            who(r), r["at"], r["ref"] or "an unknown ref", r["sha"] or "unknown"))
        if not rows["bypasses"]:
            lines.append("- none")
    else:
        lines.append("Ruleset bypasses: GitHub refused to list them to this workflow's token%s, so this page cannot "
                     "name them. Read them yourself: Settings > Rules > Insights, filter Bypassed (build plan Q25)."
                     % (" (HTTP %s)" % suites_status if suites_status else ""))
        if rows["pushes"] is not None:
            lines += ["", "Direct pushes and force pushes to `main` instead (each skips the pull request rule):"]
            lines += _listed(rows["pushes"], lambda r: "- %s: %s at %s (UTC), commit `%s`" % (
                who(r), "force push" if r["kind"] == "force_push" else "push", r["at"], r["sha"] or "unknown"))
            if not rows["pushes"]:
                lines.append("- none")
        else:
            lines.append("The activity of `main` could not be read either: nothing on this page covers the bypasses.")
    if rows["app_bypasses"]:
        lines.append("- %d bypasses by the control App (`%s`), not listed" % (rows["app_bypasses"],
                                                                             CONTROL_BOT_VARIABLE))
    lines.append("")
    if rows["commits"] is not None:
        lines.append("Commits on `%s`:" % STATE_BRANCH)
        lines += _listed(rows["commits"], lambda r: "- `%s` by %s%s at %s (UTC)" % (
            r["sha"] or "unknown", who(r), "" if not r["committer"] or r["committer"] == r["who"]
            else " (committer `%s`)" % r["committer"], r["at"]))
        if not rows["commits"]:
            lines.append("- none")
    else:
        lines.append("Commits on `%s`: they could not be read. Read the branch history yourself." % STATE_BRANCH)
    if rows["app_commits"]:
        lines.append("- %d commits by the control App (`%s`), not listed" % (rows["app_commits"],
                                                                            CONTROL_BOT_VARIABLE))
    if not control:
        lines += ["", "`%s` is not set, so the control App's own writes are listed too. Set it to the App's login "
                      "to list only the rows that need you." % CONTROL_BOT_VARIABLE]
    lines += ["",
              "If a row was not you: revoke the owner app's authorization and your tokens, read the audit logs, the "
              "ruleset bypasses and the `%s` history since the last good day, and revert each change you did not "
              "make (build plan 5.5, the W7 steps)." % STATE_BRANCH]
    return _item("audit-%s" % day.isoformat(), "bypasses and control-state commits", day.isoformat(), 4, lines)


def owner_audit(cfg, reader=None, control=None):
    """(h) The audit step. Returns {"pages", "notes", "errors"}. control: MKT_CONTROL_BOT_LOGIN
    ('' or None when unset)."""
    reader = reader or Reader(cfg.slug)
    control = (control or "").strip()
    if control and not (_LOGIN.match(control) or _APP_LOGIN.match(control)):
        control = ""
    out = {"pages": [], "notes": [], "errors": []}
    days = audit_days(cfg)
    start_all = day_start_utc(days[0], cfg.tz)
    end_all = day_start_utc(cfg.today, cfg.tz)
    try:
        titles = set(i.get("title") for i in reader.page_issues(iso(start_all)) if isinstance(i, dict))
    except gh.GhError as e:
        out["errors"].append("page issues unreadable (%s): no audit page opened" % (e.status or "no status"))
        return out
    pending = [d for d in days if audit_title(d) not in titles]
    if not pending:
        out["notes"].append("every audited day has its page")
        return out
    suites, suites_status, activity = None, None, None
    try:
        suites = reader.rule_suites()
    except gh.GhError as e:
        suites_status = e.status
        if e.status in (403, 404):
            out["notes"].append("rule suites unreadable with this token (HTTP %s): the pushes to main stand in"
                                % e.status)
        else:
            out["errors"].append("rule suites unreadable (%s)" % (e.status or "no status"))
    if suites is None:
        try:
            activity = reader.main_activity()
        except gh.GhError as e:
            out["errors"].append("the activity of main unreadable (%s)" % (e.status or "no status"))
    try:
        commits = reader.state_commits(iso(start_all), iso(end_all))
    except gh.GhError as e:
        commits = None
        out["errors"].append("the commits of %s unreadable (%s)" % (STATE_BRANCH, e.status or "no status"))
    for day in pending:
        rows = audit_rows(day, cfg.tz, suites, activity, commits, control)
        if not _confirm(rows):
            out["notes"].append("%s: nothing to confirm (%d App bypasses, %d App commits)" % (
                day.isoformat(), rows["app_bypasses"], rows["app_commits"]))
            continue
        it = audit_item(cfg, day, rows, control, suites_status)
        try:
            made = reader.create_page(it["title"], page_body(cfg, it), cfg.owner) or {}
            out["pages"].append({"title": it["title"], "number": made.get("number")})
        except (gh.GhError, github.Refused) as e:
            out["errors"].append("page not opened: %s (%s)" % (it["title"], getattr(e, "status", None) or
                                                              e.__class__.__name__))
    return out


# ---------------------------------------------------------------- CLI

def _summary(lines):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except OSError:
        pass


def _print_plan(plan):
    lines = ["heartbeat %s (%s), run date %s" % (plan["now"], plan["zone"], plan["date"])]
    for n in plan["notes"]:
        lines.append("  note: %s" % n)
    for p in plan["pages"]["created"]:
        lines.append("  page opened: %s (#%s)" % (p["title"], p.get("number")))
    for t in plan["pages"]["duplicates"]:
        lines.append("  page already open today: %s" % t)
    for t in plan["pages"]["deferred"]:
        lines.append("  page deferred to the next run: %s" % t)
    if plan.get("kill"):
        lines.append("  kill row planned: scope all, reason \"%s\"" % plan["kill"]["reason"])
    g = plan.get("guardrails") or {}
    for t in g.get("trips") or []:
        lines.append("  guardrail trip: %s %s, value %s against %s, does %s, latency %s s%s"
                     % (t["id"], t["scope"], t.get("value"), t.get("threshold"), t.get("does"),
                        t.get("latency_seconds"), "" if t.get("within_sla") is not False else " (over the SLA)"))
        for rec in t.get("lower") or []:
            lines.append("    lower.py %s%s: exit %s in %s s" % (rec.get("lane"), " --dry-run" if rec.get("dry_run") else "",
                                                               rec.get("exit"), rec.get("seconds")))
    for k in g.get("rearmed") or []:
        lines.append("  guardrail re-armed: %s" % k)
    for e in plan["errors"]:
        lines.append("  ERROR: %s" % e)
    sys.stdout.write("\n".join(lines) + "\n")
    _summary(["### heartbeat %s" % plan["date"], ""] + ["- " + l.strip() for l in lines[1:]])


# ---------------------------------------------------------------- lanes

def run_lane_script(name, args, root=None, run=None, capture=False):
    """Run scripts/control/<name> <args> when it exists. Returns (record or None, note or None,
    error or None); a missing script is a note, never an error. capture: the record holds the
    script's standard output as `stdout`."""
    root = root or REPO_ROOT
    run = run or subprocess.run
    path = os.path.join(root, "scripts", "control", name)
    if not os.path.isfile(path):
        return None, "%s absent: nothing to do" % name, None
    session = [k for k in SESSION_VARS if os.environ.get(k)]
    if session:
        # The lane scripts refuse inside a Claude Code session; the heartbeat job sets none of these.
        return None, "%s skipped: %s is set, and it runs only in a no-model Actions job" % (name, session[0]), None
    argv = [sys.executable, path] + list(args)
    started = datetime.datetime.now(datetime.timezone.utc)
    out = None
    try:
        if capture:
            p = run(argv, cwd=root, timeout=LANE_TIMEOUT, stdout=subprocess.PIPE, universal_newlines=True)
            out = p.stdout if isinstance(p.stdout, str) else ""
        else:
            p = run(argv, cwd=root, timeout=LANE_TIMEOUT)
        code = p.returncode
    except (subprocess.TimeoutExpired, OSError):
        code = None
    rec = {"script": name, "args": list(args), "exit": code,
           "seconds": round((datetime.datetime.now(datetime.timezone.utc) - started).total_seconds(), 1)}
    if capture:
        rec["stdout"] = out or ""
    err = None
    if code != 0:
        err = "%s %s failed (%s)" % (name, " ".join(args), "exit %s" % code if code is not None else "did not finish")
    return rec, None, err


def takedown_dispatch(root=None, run=None):
    """takedown_dispatch.py run --workflow heartbeat (the App token in GH_TOKEN, LANE_VARS in env).
    No --dry-run: a takedown row is an instruction from a control or the owner. Returns (record,
    result or None, note, error): result is the script's JSON output."""
    rec, note, err = run_lane_script(TAKEDOWN_SCRIPT, ["run", "--workflow", WORKFLOW], root, run, capture=True)
    result = None
    if rec is not None:
        for line in reversed((rec.get("stdout") or "").strip().splitlines()):
            try:
                value = json.loads(line)
            except ValueError:
                continue
            if isinstance(value, dict):
                result = value
                break
    return rec, result, note, err


def takedowns(cfg, reader=None, root=None, run=None):
    """The takedowns step: the dispatch, then (g). Returns {"record", "result", "pages", "notes",
    "errors"}. It needs no plan file, so a failed check step does not stop it."""
    reader = reader or Reader(cfg.slug)
    rec, result, note, err = takedown_dispatch(root, run)
    out = {"record": rec, "result": result, "pages": [], "notes": [note] if note else [], "errors": [err] if err else []}
    items = takedown_items(cfg, result)
    if not items:
        return out
    try:
        start = day_start_utc(cfg.today, cfg.tz)
        titles = set(i.get("title") for i in reader.page_issues(iso(start))
                     if isinstance(i, dict) and (parse_ts(i.get("created_at")) or start) >= start)
    except gh.GhError as e:
        out["errors"].append("page issues unreadable (%s): no takedown page opened" % (e.status or "no status"))
        return out
    to_create, dups, deferred = plan_pages(cfg, items, titles)
    for it in to_create:
        try:
            made = reader.create_page(it["title"], page_body(cfg, it), cfg.owner, ids=it.get("ids") or ()) or {}
            out["pages"].append({"title": it["title"], "number": made.get("number")})
        except (gh.GhError, github.Refused) as e:
            out["errors"].append("page not opened: %s (%s)" % (it["title"], getattr(e, "status", None) or
                                                              e.__class__.__name__))
    out["notes"].extend("page already open today: %s" % i["title"] for i in dups)
    out["notes"].extend("page deferred to the next run: %s" % i["title"] for i in deferred)
    return out


def lanes(env=None, root=None, run=None):
    """The lanes step (GITHUB_TOKEN): t1_digest.py run on the hourly schedule, when it exists.
    Returns (records, notes, errors)."""
    env = os.environ if env is None else env
    if (env.get("HEARTBEAT_SCHEDULE") or "").strip() == FIFTEEN_MINUTE_CRON:
        return [], ["%s waits for the hourly run" % DIGEST_SCRIPT], []
    rec, note, err = run_lane_script(DIGEST_SCRIPT, ["run"], root, run)
    return ([rec] if rec else []), ([note] if note else []), ([err] if err else [])


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="heartbeat.py", description="Hourly heartbeat checks, no model.")
    ap.add_argument("--repo", default=None, help="owner/repo (default: GITHUB_REPOSITORY)")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("check", help="read GitHub, open pages, write the plan (GITHUB_TOKEN)")
    p.add_argument("--out", default=DEFAULT_PLAN)
    p.add_argument("--now", help="the current time, ISO 8601 UTC (tests and dry runs)")
    p.add_argument("--guardrails", help="path of guardrails.yaml (default: the repository's)")
    p.add_argument("--replay", help="dry run: the replayed ledger folder (default %s)" % guardrails_eval.REPLAY_REL)
    p.add_argument("--lower", help="lower.py to call (default %s; drills)" % guardrails_eval.LOWER_REL)
    p = sub.add_parser("apply", help="write the kill row and control/state.json (mkt-control token)")
    p.add_argument("plan", nargs="?", default=DEFAULT_PLAN)
    sub.add_parser("takedowns", help="dispatch the takedowns and page the late and blocked ones (mkt-control token)")
    sub.add_parser("lanes", help="the T1 digest, when its script exists (GITHUB_TOKEN)")
    p = sub.add_parser("audit", help="the daily owner audit: bypasses and control-state commits (GITHUB_TOKEN)")
    p.add_argument("--now", help="the current time, ISO 8601 UTC (tests and dry runs)")
    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help(sys.stderr)
        return 2

    if args.cmd == "audit":
        now = None
        if args.now:
            now = parse_ts(args.now)
            if now is None:
                sys.stderr.write("heartbeat.py: --now is not an ISO 8601 time\n")
                return 2
        if (os.environ.get("HEARTBEAT_SCHEDULE") or "").strip() == FIFTEEN_MINUTE_CRON:
            sys.stdout.write("audit: waits for the hourly run\n")
            return 0
        try:
            cfg = Config(now=now, slug=args.repo)
        except runclock.ZoneError as e:
            sys.stderr.write("heartbeat.py: %s\n" % e)
            return 2
        res = owner_audit(cfg, control=os.environ.get(CONTROL_BOT_VARIABLE, ""))
        for n in res["notes"]:
            sys.stdout.write("audit: %s\n" % n)
        for p in res["pages"]:
            sys.stdout.write("audit: page opened: %s (#%s)\n" % (p["title"], p.get("number")))
        for e in res["errors"]:
            sys.stderr.write("heartbeat.py: audit: %s\n" % e)
        _summary(["### heartbeat audit", ""] + ["- %s" % n for n in res["notes"]] +
                 ["- page opened: %s" % p["title"] for p in res["pages"]] + ["- ERROR: %s" % e for e in res["errors"]])
        return 2 if res["errors"] else 0

    if args.cmd == "lanes":
        records, notes, errors = lanes()
        for n in notes:
            sys.stdout.write("lanes: %s\n" % n)
        for r in records:
            sys.stdout.write("lanes: %s %s: exit %s in %s s\n" % (r["script"], " ".join(r["args"]), r["exit"],
                                                                  r["seconds"]))
        for e in errors:
            sys.stderr.write("heartbeat.py: lanes: %s\n" % e)
        return 2 if errors else 0

    if args.cmd == "takedowns":
        try:
            cfg = Config(slug=args.repo)
            zone_note = None
        except runclock.ZoneError as e:
            # A bad zone must not stop a takedown: page dates fall back to UTC.
            cfg = Config(env=dict(os.environ, MKT_TZ="UTC"), slug=args.repo)
            zone_note = "%s; page dates use UTC" % e
        res = takedowns(cfg)
        if zone_note:
            res["errors"].append(zone_note)
        rec = res["record"]
        if rec:
            sys.stdout.write((rec.get("stdout") or "").rstrip("\n") + "\n" if rec.get("stdout") else "")
            sys.stdout.write("takedowns: %s %s: exit %s in %s s\n" % (rec["script"], " ".join(rec["args"]), rec["exit"],
                                                                      rec["seconds"]))
        for n in res["notes"]:
            sys.stdout.write("takedowns: %s\n" % n)
        for p in res["pages"]:
            sys.stdout.write("takedowns: page opened: %s (#%s)\n" % (p["title"], p.get("number")))
        for e in res["errors"]:
            sys.stderr.write("heartbeat.py: takedowns: %s\n" % e)
        return 2 if res["errors"] else 0

    if args.cmd == "check":
        now = None
        if args.now:
            now = parse_ts(args.now)
            if now is None:
                sys.stderr.write("heartbeat.py: --now is not an ISO 8601 time\n")
                return 2
        try:
            cfg = Config(now=now, slug=args.repo)
        except runclock.ZoneError as e:
            sys.stderr.write("heartbeat.py: %s\n" % e)
            return 2
        if cfg.schedule == "15min" and os.environ.get(FIFTEEN_MINUTE_SWITCH, "") != "true":
            # The job's if let a case variant through (GitHub's == ignores case): stop red.
            sys.stderr.write("heartbeat.py: a 15-minute run while %s is not exactly `true`; nothing ran\n"
                             % FIFTEEN_MINUTE_SWITCH)
            return 2
        cfg.replay = args.replay
        cfg.lower = args.lower
        try:
            plan = check(cfg, guardrails=args.guardrails)
        except gh.GhError as e:
            sys.stderr.write("heartbeat.py: %s\n" % e)
            return 2
        d = os.path.dirname(args.out)
        if d:
            os.makedirs(d, exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(plan, f, indent=2, sort_keys=True)
            f.write("\n")
        _print_plan(plan)
        return 0

    try:
        with open(args.plan, encoding="utf-8") as f:
            plan = json.load(f)
        if not isinstance(plan, dict) or plan.get("version") != 1:
            raise ValueError("not a heartbeat plan")
    except (OSError, ValueError) as e:
        sys.stderr.write("heartbeat.py: cannot read the plan (%s)\n" % e.__class__.__name__)
        return 2
    code = 0
    res = None
    try:
        res = apply_plan(plan, slug=args.repo)
    except state_commit.Refused as e:
        sys.stderr.write("heartbeat.py: refused: %s\n" % e)
        code = 2
    except (state_commit.StateError, gh.GhError, ValueError) as e:
        sys.stderr.write("heartbeat.py: control-state write failed: %s\n" % e)
        code = 2
    if res is not None:
        k = res.get("kill")
        if k and k.get("commit"):
            sys.stdout.write("kill row committed: %s\n" % k["commit"])
        elif k:
            sys.stdout.write("kill row: %s\n" % (k.get("skipped") or "already present"))
        s = res.get("state") or {}
        sys.stdout.write("control/state.json: %s\n" % ("written (%s)" % s.get("commit") if s.get("changed")
                                                        else "unchanged"))
        g = res.get("guardrails")
        if g is not None:
            sys.stdout.write("guardrail_state: %s\n" % ("written (%s)" % g.get("commit") if g.get("changed")
                                                        else "unchanged"))
    if plan.get("errors"):
        sys.stderr.write("heartbeat.py: the check step reported %d error(s); see its log\n" % len(plan["errors"]))
        code = 2
    return code


if __name__ == "__main__":
    sys.exit(main())
