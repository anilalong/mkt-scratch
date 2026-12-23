#!/usr/bin/env python3
"""The numeric guardrails, evaluated with no model (roadmap Phase 4, "numeric guardrails, dry run").

    guardrails_eval.py evaluate [--mode dry-run|live] [--replay DIR] [--clock ISO]
                                [--schedule hourly|15min] [--state FILE [--write-state]]
                                [--guardrails FILE] [--channel-ledger FILE] [--actions-ledger FILE]
                                [--lower PATH | --no-lower] [--zone NAME] [--out FILE]

The hourly heartbeat imports evaluate() (scripts/control/heartbeat.py check), and so does the
15-minute schedule while it is switched on. The CLI is for the forced-trip drill and dry runs on
your machine. It prints one JSON object: the rows, the trips, the re-armed triggers and the new
edge state.

What it evaluates: the `kind: numeric` rows of guardrails.yaml that have a threshold and whose
inputs exist. A row whose trigger names a cap (g01, g02, g03, g04, g22, g27) needs a number in
`threshold`; `needs: ...` or an empty threshold skips it with a note. The other rows carry their
numbers in the trigger text; the code below holds the same numbers and checks that the trigger
text still matches, so an owner edit to a trigger skips the row with a note instead of
evaluating an old rule.

Inputs:
  dry-run (MKT_GUARDRAILS_MODE unset or dry-run): the replayed ledger, a folder with
      readings.md (what the read APIs would return), memory/08-channel-ledger.md,
      control/ledger/actions.md and replay.yaml (window and cap thresholds). Default:
      tests/fixtures/guardrails/replayed-ledger. The clock is mapped into the replay window by
      whole spans; rows under "## Forced readings" keep their absolute time (minus the same spans).
  live: memory/08-channel-ledger.md of the checkout and control/ledger/actions.md of
      control-state (the heartbeat reads it through the contents API; the CLI takes a file).
      There is no read API yet, so the rows that need readings are skipped with a note.

Formula families (each row's family is in RULES):
  absolute_cap        a sum over the day or the month against the threshold (g03, g04)
  cap_ratio_days      a trailing-window ratio above the threshold on each of N days, with a
                      minimum sample (g01)
  spend_no_result     spend on one campaign with zero activations (g02)
  drop_dod_flat       conversions day over day with spend flat, or events hour over hour (g05)
  latest_week_over    the newest complete week of the reconciliation table (g06)
  share_week          a share of one complete week with a minimum sample (g07)
  pct_drop_wow        a percentage drop week over week with a minimum sample (g12, g13)
  event_count         any matching event in the last 7 days (g18)
  event_share         a share of events in the last 7 days with a minimum sample (g19)
  cap_ratio_months    a monthly ratio above the threshold for N complete months (g27)

Edge triggers: a trigger fires once when its value crosses the threshold and re-arms when the
value is back under. The state is the guardrail_state object of control/state.json, one map per
mode: {"dry-run": {"g03/dryrun:noop": {"fired_at", "ledger_at", "value", "threshold"}}}. A key
is present while the trigger has fired and is not re-armed. A result that cannot be decided (no
data, a sample under the minimum) leaves the key as it is. A key is `<row id>/<scope>`, or
`<row id>/id-<16 hex>` when that fails the PII scan (trigger_key: a numeric campaign id can pass
the card number check, and every control-state writer scans the whole state.json).

Vendor ids in pages: a campaign id is written verbatim in the trip's page (the owner pauses it by
hand when the lower path cannot), and the page is opened with page_ids(trip), which the PII scan
of github.create_issue skips. lower.py does the same for its ledger line and its own pages.

Actions: every trip is a page (the heartbeat opens it). A row whose executor names
budget_controller also pauses each campaign in scope through scripts/control/lower.py:
    lower.py run --lane <lane> --target <campaign> --pause --reason "guardrail <id>: <scope>"
                 [--trust FILE] [--dry-run]
with --dry-run unless the mode is live (lower.py reads control/trust.yaml on control-state
unless --trust names a file). Each call's record in the trip's `lower` list also carries what
the heartbeat's lower job reads (lower.py plan): row, key, reason, fired_at, crossing_age_seconds
and sla_seconds. On a lane whose adapter needs the spend-scope key, lower.py in this step holds
none and answers "deferred": the lower job pauses it (CONTRACTS.md 24.5), and the page says so.
lower.py absent: nothing is called and the trip says so. g04 is
the exception: at 90 percent of the cap it pages ("further spend moves to T2"), at 100 percent
it pauses. A row whose executor is human only pages. Rows with a 15-minute SLA are marked
"15min": the second heartbeat schedule (*/15, switched on only while a paid campaign runs)
evaluates only those.

Exit codes: 0 done (with or without trips), 1 refused (live with --replay), 2 an error (bad
arguments, an unreadable input, a lower.py failure). Output names ids, numbers and paths, never
ledger text.
"""

import datetime
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import time

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import REPO_ROOT  # noqa: E402
from lib import miniyaml, pii, runclock  # noqa: E402

__all__ = [
    "MODES", "SCHEDULES", "RULES", "REPLAY_REL", "LOWER_REL", "ACTIONS_LEDGER", "CHANNEL_LEDGER_REL",
    "Refused", "parse_time", "iso", "md_table", "load_rows", "Inputs", "load_replay", "load_live",
    "evaluate", "lower_argv", "sla_seconds", "page_item", "page_ids", "trigger_key", "apply_changes", "outcome_word",
    "main",
]

MODES = ("dry-run", "live")
DEFAULT_MODE = "dry-run"
SCHEDULES = ("hourly", "15min")
FIFTEEN_MINUTES = "15 minutes"
REPLAY_REL = "tests/fixtures/guardrails/replayed-ledger"
LOWER_REL = "scripts/control/lower.py"
CHANNEL_LEDGER_REL = "memory/08-channel-ledger.md"
ACTIONS_LEDGER = "control/ledger/actions.md"
LOWER_TIMEOUT = 120
UTC = datetime.timezone.utc
# Outcomes in control/ledger/actions.md that count as a platform policy strike (g18), and the
# subset that counts as an ad disapproval (g19). Matched on the outcome's first word.
STRIKE_WORDS = ("rejected", "disapproved", "flagged", "warning", "strike", "suspended")
# Events of control/ledger/actions.md that are not a vendor action: g18 and g19 skip them, so one
# shipped action (a started line, then a shipped line) counts once and a refusal never counts.
NOT_ACTION_EVENTS = ("started", "refused", "undo-started", "undone", "undo-failed", "undo-in-doubt",
                     "undo-refused")
DISAPPROVAL_WORDS = ("rejected", "disapproved")
# Channels of memory/08 whose users count as untracked signups (g07).
UNTRACKED_CHANNELS = ("untracked", "unattributed", "unknown")

_LANE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*:[a-z0-9]+(?:-[a-z0-9]+)*\Z")
_TARGET = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}\Z")   # the target ids lower.py accepts
_SCOPE = re.compile(r"[^A-Za-z0-9_.:-]+")
_WEEK = re.compile(r"^(\d{4})-[wW](\d{1,2})\Z")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}\Z")


class Refused(ValueError):
    """The call breaks a rule (live mode never reads a replayed ledger). CLI exit 1."""


class Skip(Exception):
    """A row or a result that cannot be evaluated; the message is the note."""


# ---------------------------------------------------------------- the rules

# One entry per numeric row of guardrails.yaml. "trigger" is the row's trigger text, which
# must still match; "cap" rows take their number from `threshold`; the others hold the trigger's
# numbers in "params". "source" names the input: readings, weeks (memory/08 Ledger), recon
# (memory/08 Reconciliation to payments), actions (control/ledger/actions.md).
RULES = {
    "g01": {"family": "cap_ratio_days", "source": "readings", "cap": True, "group": "channel",
            "trigger": "> 1.5x cap for 3 days with 50+ activations", "unit": "USD per activation",
            "params": {"window_days": 7, "days": 3, "min_activations": 50}},
    "g02": {"family": "spend_no_result", "source": "readings", "cap": True, "group": "campaign",
            "trigger": "> 3x cap on one ad, 0 activations", "unit": "USD on one ad, 0 activations"},
    "g03": {"family": "absolute_cap", "source": "readings", "cap": True, "group": "lane",
            "trigger": "> 120% of daily cap", "unit": "USD per day",
            "params": {"period": "day", "op": ">", "levels": [[1.0, "", ""]]}},
    "g04": {"family": "absolute_cap", "source": "readings", "cap": True, "group": "all",
            "trigger": "90% of cap", "unit": "USD this month",
            # At 90 percent further spend moves to T2 (a page); at 100 percent all paid pauses.
            "params": {"period": "month", "op": ">=",
                       "levels": [[1.0, "page", ""], [1.0 / 0.9, "lower", "at-cap"]]}},
    "g05": {"family": "drop_dod_flat", "source": "readings", "cap": False, "group": "all",
            "trigger": "Conversions -50% DoD with spend flat, or events -20% in 1 hour", "unit": "percent change",
            "params": {"conversions_drop": 0.50, "spend_flat": 0.10, "events_drop": 0.20}},
    "g06": {"family": "latest_week_over", "source": "recon", "cap": False, "group": "all",
            "trigger": "> 15% for 7 days", "unit": "percent variance", "params": {"limit": 15.0}},
    "g07": {"family": "share_week", "source": "weeks", "cap": False, "group": "all",
            "trigger": "> 20% in a week with 100+ signups", "unit": "percent of signups",
            "params": {"limit": 0.20, "min_total": 100}},
    "g12": {"family": "pct_drop_wow", "source": "weeks", "cap": False, "group": "all",
            "trigger": "-25% WoW after a change, 50+ trials or 500+ visitors", "unit": "percent change",
            "params": {"drop": 0.25, "arms": [["trial-to-paid", "paid", "activated", 50],
                                              ["free-to-paid", "paid", "users", 500]]}},
    "g13": {"family": "pct_drop_wow", "source": "readings", "cap": False, "group": "all",
            "trigger": "-25% WoW on a baseline of 200+ clicks per week", "unit": "percent change",
            "params": {"drop": 0.25, "field": "clicks", "channel": "organic", "min_baseline": 200}},
    "g18": {"family": "event_count", "source": "actions", "cap": False, "group": "lane",
            "trigger": "Any ad rejection, store warning, account flag", "unit": "strikes in 7 days",
            "params": {"window_days": 7, "words": list(STRIKE_WORDS)}},
    "g19": {"family": "event_share", "source": "actions", "cap": False, "group": "lane",
            "trigger": "> 10% of 10+ ads in a week", "unit": "percent of ads",
            "params": {"window_days": 7, "limit": 0.10, "min_total": 10, "words": list(DISAPPROVAL_WORDS)}},
    "g27": {"family": "cap_ratio_months", "source": "weeks", "cap": True, "group": "all",
            "trigger": "> paid cap for 2 months", "unit": "USD per incremental activation",
            "params": {"months": 2}},
}

# Numeric rows with no input among the ledgers this job reads: skipped with this note.
NO_INPUT = {
    "g08": "send statistics (sends, unsubscribes, complaints) from the CRM tool",
    "g09": "push statistics (recipients, opt-outs)",
    "g10": "store ratings and their 7-day change",
    "g11": "purchases and refunds after a paywall or price change",
    "g14": "programmatic pages and their clicks",
    "g15": "community account events (bans, removals, warnings)",
    "g16": "mention counts and their 30-day baseline",
    "g20": "concurrent experiments per surface (memory/09)",
    "g21": "referred signups and fraud flags",
    "g22": "agent token and tool spend in USD per week",
    "g24": "quality gate failures per agent",
}
# Numeric rows another control path evaluates.
ELSEWHERE = {
    "g28": "the heartbeat's 72-hour rule (pause_72h in control/state.json)",
    "g29": "the kill workflow (STOP ALL, runbooks/kill.md)",
}

SOURCE_LABELS = {
    "readings": "read API readings",
    "weeks": "memory/08-channel-ledger.md, table Ledger",
    "recon": "memory/08-channel-ledger.md, table Reconciliation to payments",
    "actions": "control/ledger/actions.md",
}


# ---------------------------------------------------------------- small helpers

def parse_time(value):
    """An ISO 8601 time ('2026-10-20T08:00:00Z' or with an offset) as aware UTC, else None."""
    if isinstance(value, datetime.datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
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
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def iso(dt):
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None


def num(cell):
    """A ledger cell as a float: '$1,200.50', '12 USD', '4.5%' -> number; '', '-', 'n/a' -> None."""
    s = (cell or "").strip().lower()
    if s in ("", "-", "n/a", "na", "none", "tbd"):
        return None
    s = s.replace("usd", "").replace("$", "").replace(",", "").replace("%", "").strip()
    try:
        v = float(s)
    except ValueError:
        raise ValueError("not a number")
    if math.isnan(v) or math.isinf(v):
        raise ValueError("not a finite number")
    return v


def r2(v):
    return None if v is None else round(v + 0.0, 2)


def valid_lane(lane):
    return bool(lane) and bool(_LANE.match(lane))


def targets_of(readings):
    """The (lane, campaign) pairs with spend among readings, for lower.py --target; sorted."""
    pairs = set((r["lane"], r["campaign"]) for r in readings
                if valid_lane(r["lane"]) and _TARGET.match(r["campaign"] or "") and r["spend"] > 0)
    return [list(p) for p in sorted(pairs)]


def scope_name(text):
    s = _SCOPE.sub("-", (text or "").strip()).strip("-")[:48]
    return s or "?"


def trigger_key(row_id, scope):
    """A trigger's key, `<row id>/<scope>` (control/state.json guardrail_state, the page marker). When
    that fails the PII scan, the scope part is `id-` and 16 hex digits of its SHA-256: a numeric vendor
    campaign id is a card number to the Luhn check about one time in ten, and every control-state
    writer scans the whole state.json, so the file never holds such an id (the page names it)."""
    s = scope_name(scope)
    key = "%s/%s" % (row_id, s)
    if pii.scan(key):
        key = "%s/id-%s" % (row_id, hashlib.sha256(s.encode("utf-8")).hexdigest()[:16])
    return key


def local_midnight(day, zone):
    """Midnight of a local date in zone, as aware UTC."""
    naive = datetime.datetime(day.year, day.month, day.day)
    try:
        aware = naive.replace(tzinfo=zone)
    except TypeError:
        aware = naive.replace(tzinfo=UTC)
    return aware.astimezone(UTC)


def local_date(dt, zone):
    return dt.astimezone(zone).date()


def day_start(dt, zone, back=0):
    return local_midnight(local_date(dt, zone) - datetime.timedelta(days=back), zone)


def month_start(dt, zone, back=0):
    d = local_date(dt, zone)
    y, m = d.year, d.month - back
    while m < 1:
        m += 12
        y -= 1
    return local_midnight(datetime.date(y, m, 1), zone)


def week_start(dt, zone):
    d = local_date(dt, zone)
    return local_midnight(d - datetime.timedelta(days=d.weekday()), zone)


def sla_seconds(text):
    """'15 minutes' -> 900, '1 hour' -> 3600, '24 hours' -> 86400; anything else -> None."""
    m = re.match(r"^\s*(\d+)\s+(minute|minutes|hour|hours)\s*$", text or "")
    if not m:
        return None
    return int(m.group(1)) * (60 if m.group(2).startswith("minute") else 3600)


# ---------------------------------------------------------------- Markdown tables

def _norm_header(cell):
    return re.sub(r"\s+", " ", re.sub(r"\s*\([^)]*\)", "", cell)).strip().lower()


def md_table(text, heading):
    """The first pipe table under the heading `heading` (any level, case-insensitive), as a list
    of dicts keyed by the normalised header cells ('time (UTC)' -> 'time'). None when the heading
    is missing; [] when it has no table."""
    lines = (text or "").splitlines()
    starts = []
    for i, line in enumerate(lines):
        m = re.match(r"^#{1,6}\s+(.+?)\s*$", line)
        if m and m.group(1).strip().lower() == heading.strip().lower():
            starts.append(i + 1)
    if not starts:
        return None
    for start in starts:   # the first section of that name that holds a table
        header, rows = None, []
        for line in lines[start:]:
            s = line.strip()
            if re.match(r"^#{1,6}\s", s):
                break
            if not s.startswith("|"):
                if header is not None:
                    break
                continue
            cells = [c.strip() for c in s.strip().strip("|").split("|")]
            if header is None:
                header = [_norm_header(c) for c in cells]
                continue
            if all(re.match(r"^:?-{3,}:?$", c) for c in cells if c):
                continue
            rows.append(dict(zip(header, cells + [""] * (len(header) - len(cells)))))
        if header is not None:
            return rows
    return []


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


# ---------------------------------------------------------------- guardrails.yaml rows

def load_rows(path):
    """(numeric rows, errors). A row: id, signal, trigger, action, executor, sla, active, threshold."""
    try:
        data = miniyaml.load(path)
    except (OSError, miniyaml.MiniYamlError) as e:
        return [], ["guardrails.yaml cannot be read (%s)" % e.__class__.__name__]
    rows = data.get("rows")
    if rows in (None, ""):
        return [], []
    if not isinstance(rows, list):
        return [], ["guardrails.yaml rows: is not a list"]
    out, errors = [], []
    for n, row in enumerate(rows, 1):
        if not isinstance(row, dict) or not re.match(r"^g\d{2}\Z", str(row.get("id", ""))):
            errors.append("guardrails.yaml row %d has no id g01 to g29" % n)
            continue
        if (row.get("kind") or "").strip() != "numeric":
            continue
        out.append({k: (row.get(k) or "").strip() for k in
                    ("id", "signal", "trigger", "action", "owner", "executor", "kind", "active", "threshold", "sla")})
    return out, errors


# ---------------------------------------------------------------- inputs

class Inputs(object):
    """What one evaluation reads. A source that is None does not exist in this mode."""

    def __init__(self):
        self.readings = None
        self.weeks = None
        self.recon = None
        self.actions = None
        self.overrides = {}
        self.missing = {}       # source -> why it is missing
        self.labels = {}        # source -> where it came from
        self.notes = []
        self.errors = []


def _readings(rows, shift, where, errors):
    out = []
    for i, r in enumerate(rows or [], 1):
        t = parse_time(r.get("time"))
        if t is None:
            errors.append("%s row %d: time is not an ISO 8601 time" % (where, i))
            continue
        try:
            vals = dict((k, num(r.get(c)) or 0.0) for k, c in (
                ("spend", "spend usd"), ("activations", "activations"), ("conversions", "conversions"),
                ("events", "events"), ("clicks", "clicks")))
        except ValueError:
            errors.append("%s row %d: a value is not a number" % (where, i))
            continue
        vals.update({"t": t - shift, "lane": (r.get("lane") or "").strip(), "channel": (r.get("channel") or "").strip(),
                     "campaign": (r.get("campaign") or "").strip()})
        out.append(vals)
    out.sort(key=lambda x: x["t"])
    return out


def week_start_date(cell):
    """'2026-w41' -> the Monday of ISO week 41; 'YYYY-MM-DD' -> that date; else None."""
    s = (cell or "").strip()
    m = _WEEK.match(s)
    if m:
        try:
            return datetime.date.fromisocalendar(int(m.group(1)), int(m.group(2)), 1)
        except ValueError:
            return None
    if _DATE.match(s):
        try:
            return datetime.date.fromisoformat(s)
        except ValueError:
            return None
    return None


def _weeks(rows, where, errors):
    out = []
    for i, r in enumerate(rows or [], 1):
        d = week_start_date(r.get("week"))
        if d is None:
            errors.append("%s row %d: week is not YYYY-wWW or YYYY-MM-DD" % (where, i))
            continue
        try:
            out.append({"start": d, "channel": (r.get("channel") or "").strip().lower(),
                        "spend": num(r.get("spend usd")) or 0.0, "users": num(r.get("users")) or 0.0,
                        "activated": num(r.get("activated")) or 0.0, "paid": num(r.get("paid")) or 0.0,
                        "icpa": num(r.get("incremental cost per activation"))})
        except ValueError:
            errors.append("%s row %d: a value is not a number" % (where, i))
    return out


def _recon(rows, where, errors):
    out = []
    for i, r in enumerate(rows or [], 1):
        d = week_start_date(r.get("week"))
        if d is None:
            errors.append("%s row %d: week is not YYYY-wWW or YYYY-MM-DD" % (where, i))
            continue
        try:
            out.append({"start": d, "reported": num(r.get("platform-reported conversions")),
                        "payments": num(r.get("payments")), "variance": num(r.get("variance percent"))})
        except ValueError:
            errors.append("%s row %d: a value is not a number" % (where, i))
    return out


def outcome_word(outcome):
    """The word g18 and g19 match, from an outcome of control/ledger/actions.md (CONTRACTS.md
    section 22.6: the event is the text before the first colon, the code after it). A failed or
    in-doubt vendor call is matched on its code (`failed: rejected` gives `rejected`); any other
    line on the first word of its event, so a line you append by hand (`rejected (policy)`)
    counts too. None: the line is not a vendor action (an attempt opening, a refusal before any
    call, an undo event)."""
    text = (outcome or "").strip().lower()
    event, _sep, code = text.partition(":")
    event = event.strip()
    if event in NOT_ACTION_EVENTS:
        return None
    if event in ("failed", "in-doubt"):
        return (code.split() or [event])[0]
    return (event.split() or [""])[0]


def _actions(rows, where, errors):
    out = []
    for i, r in enumerate(rows or [], 1):
        t = parse_time(r.get("time"))
        if t is None:
            errors.append("%s row %d: time is not an ISO 8601 time" % (where, i))
            continue
        # budget_controller's lower-only lines (lower.py --ledger, action id lower-<hex>) are
        # pauses and cuts, not vendor actions of a lane.
        if (r.get("action id") or "").strip().startswith("lower-"):
            continue
        word = outcome_word(r.get("outcome"))
        if word is None:
            continue
        out.append({"t": t, "lane": (r.get("lane") or "").strip(), "outcome": word})
    out.sort(key=lambda x: x["t"])
    return out


def _channel_ledger(inputs, text, where):
    weeks = md_table(text, "Ledger")
    recon = md_table(text, "Reconciliation to payments")
    if weeks is None:
        inputs.missing["weeks"] = "%s has no Ledger table" % where
    else:
        inputs.weeks = _weeks(weeks, where, inputs.errors)
    if recon is None:
        inputs.missing["recon"] = "%s has no Reconciliation to payments section" % where
    else:
        inputs.recon = _recon(recon, where, inputs.errors)


def replay_window(manifest_path):
    """(start, span) from replay.yaml; raises ValueError."""
    data = miniyaml.load(manifest_path)
    start = parse_time(data.get("start"))
    span = str(data.get("span_days") or "").strip()
    if start is None or not span.isdigit() or int(span) < 1:
        raise ValueError("replay.yaml needs start (ISO time) and span_days (whole days)")
    return start, datetime.timedelta(days=int(span)), data


def load_replay(path, now):
    """(inputs, ledger_clock, shift). The clock is mapped into [start, start + span) by whole spans."""
    inputs = Inputs()
    rel = _rel(path)
    if not os.path.isdir(path):
        inputs.notes.append("dry run: no replayed ledger at %s; no row evaluated" % rel)
        for s in SOURCE_LABELS:
            inputs.missing[s] = "no replayed ledger at %s" % rel
        return inputs, now, datetime.timedelta(0)
    try:
        start, span, data = replay_window(os.path.join(path, "replay.yaml"))
    except (OSError, ValueError, miniyaml.MiniYamlError) as e:
        inputs.errors.append("%s/replay.yaml cannot be read (%s)" % (rel, e.__class__.__name__))
        for s in SOURCE_LABELS:
            inputs.missing[s] = "the replay window is unreadable"
        return inputs, now, datetime.timedelta(0)
    k = math.floor((now - start).total_seconds() / span.total_seconds())
    shift = span * k
    clock = now - shift
    for item in data.get("thresholds") or []:
        if isinstance(item, dict) and re.match(r"^g\d{2}\Z", item.get("id", "")):
            inputs.overrides[item["id"]] = (item.get("threshold") or "").strip()
    p = os.path.join(path, "readings.md")
    if os.path.isfile(p):
        text = _read(p)
        rows = md_table(text, "Readings")
        forced = md_table(text, "Forced readings")
        inputs.readings = (_readings(rows, datetime.timedelta(0), rel + "/readings.md Readings", inputs.errors)
                           + _readings(forced, shift, rel + "/readings.md Forced readings", inputs.errors))
        inputs.readings.sort(key=lambda x: x["t"])
        inputs.labels["readings"] = rel + "/readings.md"
    else:
        inputs.missing["readings"] = "%s/readings.md is missing" % rel
    p = os.path.join(path, CHANNEL_LEDGER_REL)
    if os.path.isfile(p):
        _channel_ledger(inputs, _read(p), rel + "/" + CHANNEL_LEDGER_REL)
        inputs.labels["weeks"] = inputs.labels["recon"] = rel + "/" + CHANNEL_LEDGER_REL
    else:
        inputs.missing["weeks"] = inputs.missing["recon"] = "%s/%s is missing" % (rel, CHANNEL_LEDGER_REL)
    p = os.path.join(path, ACTIONS_LEDGER)
    if os.path.isfile(p):
        rows = md_table(_read(p), "Actions ledger")
        inputs.actions = _actions(rows, rel + "/" + ACTIONS_LEDGER, inputs.errors) if rows is not None else None
        if rows is None:
            inputs.missing["actions"] = "%s/%s has no Actions ledger table" % (rel, ACTIONS_LEDGER)
        inputs.labels["actions"] = rel + "/" + ACTIONS_LEDGER
    else:
        inputs.missing["actions"] = "%s/%s is missing" % (rel, ACTIONS_LEDGER)
    return inputs, clock, shift


def load_live(root, actions_text=None, channel_ledger=None):
    """Inputs of live mode: the channel ledger of the checkout and the actions ledger text
    (control/ledger/actions.md on control-state, or None when it was not read)."""
    inputs = Inputs()
    inputs.missing["readings"] = "no read API in live mode yet (the dry run reads the replayed ledger)"
    path = channel_ledger or os.path.join(root, CHANNEL_LEDGER_REL)
    where = _rel(path, root)
    if os.path.isfile(path):
        _channel_ledger(inputs, _read(path), where)
        inputs.labels["weeks"] = inputs.labels["recon"] = where
    else:
        inputs.missing["weeks"] = inputs.missing["recon"] = "%s is missing" % where
    if actions_text is None:
        inputs.missing["actions"] = "%s was not read" % ACTIONS_LEDGER
    else:
        rows = md_table(actions_text, "Actions ledger")
        if rows is None:
            inputs.missing["actions"] = "%s has no Actions ledger table" % ACTIONS_LEDGER
        else:
            inputs.actions = _actions(rows, ACTIONS_LEDGER, inputs.errors)
            inputs.labels["actions"] = ACTIONS_LEDGER + " on control-state"
    return inputs


def _rel(path, root=None):
    root = root or REPO_ROOT
    try:
        rel = os.path.relpath(os.path.abspath(path), os.path.abspath(root))
    except ValueError:
        return path
    return path if rel.startswith("..") else rel.replace(os.sep, "/")


# ---------------------------------------------------------------- the families

class Ctx(object):
    def __init__(self, inputs, clock, zone):
        self.inputs = inputs
        self.clock = clock
        self.zone = zone
        rd = inputs.readings or []
        self.readings = [r for r in rd if r["t"] <= clock]

    def window(self, lo, hi, pred=None):
        return [r for r in self.readings if lo < r["t"] <= hi and (pred is None or pred(r))]

    def complete_weeks(self, rows):
        """The week starts (dates) whose 7 days ended at or before the clock, newest first."""
        starts = set(r["start"] for r in rows)
        done = [d for d in starts if local_midnight(d + datetime.timedelta(days=7), self.zone) <= self.clock]
        return sorted(done, reverse=True)


def _res(scope, value, threshold, over, **extra):
    out = {"scope": scope, "value": value, "threshold": threshold, "over": over}
    for k, v in extra.items():
        if v is not None:
            out[k] = iso(v) if isinstance(v, datetime.datetime) else v
    return out


def _cmp(op, a, b):
    return a >= b if op == ">=" else a > b


def fam_absolute_cap(rule, ctx, thr):
    p = rule["params"]
    lo = day_start(ctx.clock, ctx.zone) if p["period"] == "day" else month_start(ctx.clock, ctx.zone)
    if rule["group"] == "lane":
        groups = sorted(set(r["lane"] for r in ctx.readings if valid_lane(r["lane"])))
    else:
        groups = ["all"]
    out = []
    for g in groups:
        sel = ctx.window(lo, ctx.clock, None if g == "all" else (lambda r, g=g: r["lane"] == g))
        targets = targets_of(sel)
        for factor, does, suffix in p["levels"]:
            limit = r2(thr * factor)
            total, crossed = 0.0, None
            for r in sel:
                total += r["spend"]
                if crossed is None and _cmp(p["op"], round(total, 2), limit):
                    crossed = r["t"]
            value = r2(total)
            over = _cmp(p["op"], value, limit)
            out.append(_res(g + ("-" + suffix if suffix else ""), value, limit, over, targets=targets,
                            crossed_at=crossed if over else None, does=does or None,
                            window=[iso(lo), iso(ctx.clock)]))
    return out


def fam_cap_ratio_days(rule, ctx, thr):
    p = rule["params"]
    span = datetime.timedelta(days=p["window_days"])
    ends = [ctx.clock] + [day_start(ctx.clock, ctx.zone, back=i) for i in range(p["days"] - 1)]
    groups = sorted(set(r["channel"] for r in ctx.readings if r["channel"] not in ("", "-")
                        and (r["spend"] or r["activations"])))
    out = []
    for ch in groups:
        sel = [r for r in ctx.readings if r["channel"] == ch]
        targets = targets_of([r for r in sel if ctx.clock - span < r["t"]])
        values = []
        for e in ends:
            spend = sum(r["spend"] for r in sel if e - span < r["t"] <= e)
            acts = sum(r["activations"] for r in sel if e - span < r["t"] <= e)
            values.append(None if acts == 0 else spend / acts)
        acts_now = sum(r["activations"] for r in sel if ctx.clock - span < r["t"] <= ctx.clock)
        newest = max([r["t"] for r in sel if r["t"] <= ctx.clock] or [None]) if sel else None
        if acts_now < p["min_activations"]:
            out.append(_res(ch, r2(values[0]), thr, None,
                            note="sample %d activations in %d days, under %d" % (acts_now, p["window_days"],
                                                                                  p["min_activations"])))
            continue
        over = all(v is not None and v > thr for v in values)
        out.append(_res(ch, r2(values[0]), thr, over, targets=targets, crossed_at=newest if over else None,
                        days=[r2(v) for v in values]))
    return out


def fam_spend_no_result(rule, ctx, thr):
    out = []
    for c in sorted(set(r["campaign"] for r in ctx.readings if r["campaign"] not in ("", "-"))):
        sel = [r for r in ctx.readings if r["campaign"] == c]
        acts = sum(r["activations"] for r in sel)
        total, crossed = 0.0, None
        for r in sel:
            total += r["spend"]
            if crossed is None and round(total, 2) > thr:
                crossed = r["t"]
        over = acts == 0 and r2(total) > thr
        out.append(_res(c, r2(total), thr, over, targets=targets_of(sel), crossed_at=crossed if over else None,
                        activations=int(acts)))
    return out


def _change(new, old):
    return None if not old else (new - old) / old


def fam_drop_dod_flat(rule, ctx, thr):
    p = rule["params"]
    d0 = day_start(ctx.clock, ctx.zone)
    d1, d2 = day_start(ctx.clock, ctx.zone, back=1), day_start(ctx.clock, ctx.zone, back=2)
    c1 = sum(r["conversions"] for r in ctx.window(d1, d0))
    c2 = sum(r["conversions"] for r in ctx.window(d2, d1))
    s1 = sum(r["spend"] for r in ctx.window(d1, d0))
    s2 = sum(r["spend"] for r in ctx.window(d2, d1))
    hour = datetime.timedelta(hours=1)
    e1 = sum(r["events"] for r in ctx.window(ctx.clock - hour, ctx.clock))
    e2 = sum(r["events"] for r in ctx.window(ctx.clock - 2 * hour, ctx.clock - hour))
    arms, changes = [], []
    conv = _change(c1, c2)
    if conv is not None:
        flat = (s1 == 0 and s2 == 0) or (s2 > 0 and abs(s1 - s2) / s2 <= p["spend_flat"])
        arms.append(conv <= -p["conversions_drop"] and flat)
        changes.append(conv)
    ev = _change(e1, e2)
    if ev is not None:
        arms.append(ev <= -p["events_drop"])
        changes.append(ev)
    if not arms:
        return [_res("all", None, "-50/-20", None, note="no conversions on the day before yesterday and no "
                                                      "events in the hour before the last")]
    over = any(arms)
    newest = max([r["t"] for r in ctx.window(ctx.clock - 2 * hour, ctx.clock)] or [None])
    return [_res("all", round(100 * min(changes), 1), "-50/-20", over,
                 conversions_change=None if conv is None else round(100 * conv, 1),
                 events_change=None if ev is None else round(100 * ev, 1),
                 crossed_at=newest if over else None)]


def fam_latest_week_over(rule, ctx, thr):
    rows = ctx.inputs.recon or []
    weeks = ctx.complete_weeks(rows)
    if not weeks:
        return [_res("all", None, rule["params"]["limit"], None, note="no complete week in the reconciliation table")]
    row = [r for r in rows if r["start"] == weeks[0]][-1]
    v = row["variance"]
    if v is None and row["reported"] is not None and row["payments"]:
        v = 100.0 * (row["reported"] - row["payments"]) / row["payments"]
    if v is None:
        return [_res("all", None, rule["params"]["limit"], None, note="no variance for the newest complete week")]
    over = abs(v) > rule["params"]["limit"]
    return [_res("all", round(abs(v), 1), rule["params"]["limit"], over, week=weeks[0].isoformat(),
                 crossed_at=local_midnight(weeks[0] + datetime.timedelta(days=7), ctx.zone) if over else None)]


def fam_share_week(rule, ctx, thr):
    p = rule["params"]
    rows = ctx.inputs.weeks or []
    weeks = ctx.complete_weeks(rows)
    limit = round(100 * p["limit"], 1)
    if not weeks:
        return [_res("all", None, limit, None, note="no complete week in the ledger")]
    sel = [r for r in rows if r["start"] == weeks[0]]
    total = sum(r["users"] for r in sel)
    untracked = sum(r["users"] for r in sel if r["channel"] in UNTRACKED_CHANNELS)
    if total < p["min_total"]:
        return [_res("all", None, limit, None, week=weeks[0].isoformat(),
                     note="sample %d signups, under %d" % (total, p["min_total"]))]
    share = untracked / total
    over = share > p["limit"]
    return [_res("all", round(100 * share, 1), limit, over, week=weeks[0].isoformat(),
                 targets=_paid_targets(ctx) if over else None,
                 crossed_at=local_midnight(weeks[0] + datetime.timedelta(days=7), ctx.zone) if over else None)]


def fam_pct_drop_wow(rule, ctx, thr):
    p = rule["params"]
    limit = -round(100 * p["drop"], 1)
    if rule["source"] == "readings":
        w = week_start(ctx.clock, ctx.zone)
        w1 = local_midnight(local_date(w, ctx.zone) - datetime.timedelta(days=7), ctx.zone)
        w0 = local_midnight(local_date(w, ctx.zone) - datetime.timedelta(days=14), ctx.zone)

        def pick(r):
            return r["channel"] == p["channel"]
        new = sum(r[p["field"]] for r in ctx.window(w1, w, pick))
        old = sum(r[p["field"]] for r in ctx.window(w0, w1, pick))
        if old < p["min_baseline"]:
            return [_res("all", None, limit, None,
                         note="baseline %d %s in the week before, under %d" % (old, p["field"], p["min_baseline"]))]
        ch = _change(new, old)
        over = ch <= -p["drop"]
        return [_res("all", round(100 * ch, 1), limit, over, weeks=[iso(w0), iso(w1), iso(w)],
                     crossed_at=w if over else None)]
    rows = ctx.inputs.weeks or []
    weeks = ctx.complete_weeks(rows)
    if len(weeks) < 2 or weeks[0] - weeks[1] != datetime.timedelta(days=7):
        return [_res("all", None, limit, None, note="needs two consecutive complete weeks in the ledger")]
    cur = [r for r in rows if r["start"] == weeks[0]]
    prev = [r for r in rows if r["start"] == weeks[1]]
    arms, changes, notes = [], {}, []
    for name, numer, denom, minimum in p["arms"]:
        n1, d1 = sum(r[numer] for r in cur), sum(r[denom] for r in cur)
        n0, d0 = sum(r[numer] for r in prev), sum(r[denom] for r in prev)
        if d0 < minimum:
            notes.append("%s: %d %s, under %d" % (name, d0, denom, minimum))
            continue
        if d1 <= 0 or n0 <= 0:
            notes.append("%s: no rate" % name)
            continue
        ch = _change(n1 / d1, n0 / d0)
        changes[name] = round(100 * ch, 1)
        arms.append(ch <= -p["drop"])
    if not arms:
        return [_res("all", None, limit, None, week=weeks[0].isoformat(), note="; ".join(notes))]
    over = any(arms)
    return [_res("all", min(changes.values()), limit, over, week=weeks[0].isoformat(), arms=changes,
                 crossed_at=local_midnight(weeks[0] + datetime.timedelta(days=7), ctx.zone) if over else None)]


def _actions_in(ctx, days):
    lo = ctx.clock - datetime.timedelta(days=days)
    return [a for a in (ctx.inputs.actions or []) if lo < a["t"] <= ctx.clock]


def _lanes_of_actions(ctx):
    return sorted(set(a["lane"] for a in (ctx.inputs.actions or []) if a["t"] <= ctx.clock and a["lane"]))


def fam_event_count(rule, ctx, thr):
    p = rule["params"]
    window = _actions_in(ctx, p["window_days"])
    out = []
    for lane in _lanes_of_actions(ctx):
        hits = [a for a in window if a["lane"] == lane and a["outcome"] in p["words"]]
        over = len(hits) >= 1
        out.append(_res(scope_name(lane), len(hits), 1, over, crossed_at=hits[0]["t"] if over else None))
    return out


def fam_event_share(rule, ctx, thr):
    p = rule["params"]
    window = _actions_in(ctx, p["window_days"])
    limit = round(100 * p["limit"], 1)
    out = []
    for lane in _lanes_of_actions(ctx):
        sel = [a for a in window if a["lane"] == lane]
        hits = [a for a in sel if a["outcome"] in p["words"]]
        if len(sel) < p["min_total"]:
            out.append(_res(scope_name(lane), None, limit, None,
                            note="sample %d actions in %d days, under %d" % (len(sel), p["window_days"], p["min_total"])))
            continue
        share = float(len(hits)) / len(sel)
        over = share > p["limit"]
        out.append(_res(scope_name(lane), round(100 * share, 1), limit, over,
                        crossed_at=hits[-1]["t"] if over else None))
    return out


def fam_cap_ratio_months(rule, ctx, thr):
    months = rule["params"]["months"]
    rows = ctx.inputs.weeks or []
    values = []
    for back in range(1, months + 1):
        lo, hi = month_start(ctx.clock, ctx.zone, back), month_start(ctx.clock, ctx.zone, back - 1)
        sel = [r for r in rows if lo <= local_midnight(r["start"], ctx.zone) < hi]
        spend = sum(r["spend"] for r in sel)
        incr = sum(r["spend"] / r["icpa"] for r in sel if r["icpa"] and r["icpa"] > 0)
        if not sel or incr <= 0:
            return [_res("all", None, thr, None,
                         note="needs %d complete months with incremental cost per activation" % months)]
        values.append(spend / incr)
    over = all(v > thr for v in values)
    return [_res("all", r2(values[0]), thr, over, months=[r2(v) for v in values],
                 crossed_at=month_start(ctx.clock, ctx.zone) if over else None)]


def _paid_targets(ctx):
    """The campaigns with spend in the last 7 days of readings (none in live mode: no readings)."""
    return targets_of(ctx.window(ctx.clock - datetime.timedelta(days=7), ctx.clock))


FAMILIES = {
    "absolute_cap": fam_absolute_cap,
    "cap_ratio_days": fam_cap_ratio_days,
    "spend_no_result": fam_spend_no_result,
    "drop_dod_flat": fam_drop_dod_flat,
    "latest_week_over": fam_latest_week_over,
    "share_week": fam_share_week,
    "pct_drop_wow": fam_pct_drop_wow,
    "event_count": fam_event_count,
    "event_share": fam_event_share,
    "cap_ratio_months": fam_cap_ratio_months,
}


# ---------------------------------------------------------------- one row

def row_threshold(row, rule, overrides):
    """The number a cap row compares with, or None for a row whose trigger carries its numbers.
    Raises Skip for a missing threshold and ValueError for one that is not a number."""
    raw = overrides.get(row["id"], row.get("threshold") or "").strip()
    if not rule["cap"]:
        return None
    if raw.lower().startswith("needs:"):
        raise Skip("threshold %s" % raw)
    if not raw:
        raise Skip("threshold empty: scripts/fill_guardrails.sh writes it (g01, g02, g27 need the "
                   "payback-proxy cap in memory/07 first)")
    try:
        v = float(raw)
    except ValueError:
        raise ValueError("%s threshold is not a number" % row["id"])
    if math.isnan(v) or math.isinf(v) or v < 0:
        raise ValueError("%s threshold is not a number of 0 or more" % row["id"])
    return v


def row_schedule(row):
    return "15min" if (row.get("sla") or "").strip() == FIFTEEN_MINUTES else "hourly"


def eval_row(row, inputs, clock, zone, mode, schedule):
    """{"id", "signal", "family", "schedule", "status", "note", "results"}; may raise ValueError."""
    rid = row["id"]
    out = {"id": rid, "signal": row.get("signal", ""), "schedule": row_schedule(row), "results": []}
    rule = RULES.get(rid)
    out["family"] = rule["family"] if rule else None
    if rid in ELSEWHERE:
        out.update(status="elsewhere", note="evaluated by %s" % ELSEWHERE[rid])
        return out
    if schedule == "15min" and out["schedule"] != "15min":
        out.update(status="not-due", note="hourly row: the hourly run evaluates it")
        return out
    if mode == "live" and (row.get("active") or "").lower() != "yes":
        out.update(status="inactive", note="active: no in guardrails.yaml")
        return out
    if rule is None:
        out.update(status="skipped", note="no input: %s" % NO_INPUT.get(rid, "no evaluator for this row"))
        return out
    if (row.get("trigger") or "").strip() != rule["trigger"]:
        out.update(status="skipped", note="the trigger text differs from the coded rule; "
                                          "update RULES in scripts/control/guardrails_eval.py")
        return out
    src = rule["source"]
    if getattr(inputs, src) is None:
        out.update(status="skipped", note="no input: %s (%s)" % (SOURCE_LABELS[src],
                                                                 inputs.missing.get(src, "not available")))
        return out
    try:
        thr = row_threshold(row, rule, inputs.overrides if mode == "dry-run" else {})
    except Skip as e:
        out.update(status="skipped", note=str(e))
        return out
    if not rule["cap"] and (row.get("threshold") or "").strip():
        out["note"] = "threshold ignored: the trigger carries its numbers"
    ctx = Ctx(inputs, clock, zone)
    results = FAMILIES[rule["family"]](rule, ctx, thr)
    for r in results:
        r["key"] = trigger_key(rid, r["scope"])
        r["unit"] = rule["unit"]
    out.update(status="evaluated", results=results, source=inputs.labels.get(src, SOURCE_LABELS[src]))
    if not results:
        out["note"] = "nothing in scope at this time"
    return out


# ---------------------------------------------------------------- lower.py

def lower_argv(script, lane, target, reason, dry_run, trust=None, python=None):
    """The one call this job makes: pause one campaign of one lane (lower.py, the lower-only path)."""
    argv = [python or sys.executable, script, "run", "--lane", lane, "--target", target, "--pause",
            "--reason", reason]
    if trust:
        argv += ["--trust", trust]
    if dry_run:
        argv.append("--dry-run")
    return argv


def call_lower(script, lane, target, reason, dry_run, root, trust=None, run=None, timeout=LOWER_TIMEOUT):
    """Run lower.py once. Returns {"lane", "target", "dry_run", "exit", "seconds", "output"}; raises nothing."""
    run = run or subprocess.run
    started = time.monotonic()
    rec = {"lane": lane, "target": target, "dry_run": bool(dry_run), "script": _rel(script, root)}
    try:
        p = run(lower_argv(script, lane, target, reason, dry_run, trust), cwd=root, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, universal_newlines=True, timeout=timeout)
        rec["exit"] = p.returncode
        out = (p.stdout or "").strip().splitlines()
        try:
            parsed = json.loads(out[-1]) if out else None
        except ValueError:
            parsed = None
        if isinstance(parsed, dict) and len(json.dumps(parsed)) <= 2000:
            rec["output"] = parsed
        if p.returncode != 0:
            if isinstance(parsed, dict) and parsed.get("refused"):
                why = str(parsed["refused"])
                rec["error"] = (why if why.startswith("refused") else "refused: " + why)[:200]
            else:
                tail = [ln for ln in (p.stderr or "").strip().splitlines() if ln.strip()][-1:]
                rec["error"] = (tail[0] if tail else "no message")[:200]
    except subprocess.TimeoutExpired:
        rec["exit"] = None
        rec["error"] = "timed out after %d s" % timeout
    except OSError as e:
        rec["exit"] = None
        rec["error"] = "could not start (%s)" % e.__class__.__name__
    rec["seconds"] = round(time.monotonic() - started, 3)
    return rec


def lower_job_fields(row, key, reason, now, ledger_clock, crossed, sla):
    """What the heartbeat's lower job reads from each lower record (lower.py plan, CONTRACTS.md 24.5):
    the row, the trigger key, the reason lower.py got, the run's clock (fired_at), the seconds from
    the crossing to that clock in ledger time (crossing_age_seconds; None without a crossing) and
    the row's SLA in seconds. The job adds the time since fired_at to report its own latency."""
    age = None if crossed is None else round(max(0.0, (ledger_clock - crossed).total_seconds()), 1)
    return {"row": row, "key": key, "reason": reason, "fired_at": iso(now), "crossing_age_seconds": age,
            "sla_seconds": sla_seconds(sla)}


# ---------------------------------------------------------------- evaluate

def evaluate(mode=DEFAULT_MODE, clock=None, guardrails=None, replay=None, root=None, zone=None, state=None,
             schedule="hourly", actions_text=None, channel_ledger=None, lower=None, trust=None, run=None):
    """Evaluate the numeric rows once. Returns a JSON-able dict (see the module docstring).

    clock: the evaluation time (aware; default now). state: this mode's map of fired triggers.
    lower: the lower.py path (default <root>/scripts/control/lower.py), or False to call nothing.
    trust: a local control/trust.yaml for lower.py --trust (default: lower.py reads control-state).
    run: subprocess.run stand-in for tests."""
    t0 = time.monotonic()
    root = root or REPO_ROOT
    zone = zone or UTC
    now = parse_time(clock) or datetime.datetime.now(UTC).replace(microsecond=0)
    if mode not in MODES:
        raise ValueError("mode must be dry-run or live")
    if schedule not in SCHEDULES:
        raise ValueError("schedule must be hourly or 15min")
    if mode == "live" and replay:
        raise Refused("live mode never reads a replayed ledger")
    state = dict(state or {})
    result = {"version": 1, "mode": mode, "schedule": schedule, "clock": iso(now), "ledger_clock": iso(now),
              "replay": None, "rows": [], "trips": [], "rearmed": [], "state": {}, "changes": {"set": {}, "clear": []},
              "counts": {}, "notes": [], "errors": []}
    rows, errors = load_rows(guardrails or os.path.join(root, "guardrails.yaml"))
    result["errors"].extend(errors)
    if not rows:
        if not errors:
            result["notes"].append("guardrails.yaml has no numeric rows")
        result["state"] = state
        return result
    if mode == "dry-run":
        path = replay or os.path.join(root, *REPLAY_REL.split("/"))
        inputs, ledger_clock, _shift = load_replay(path, now)
        result["replay"] = _rel(path, root)
    else:
        inputs, ledger_clock = load_live(root, actions_text, channel_ledger), now
    result["ledger_clock"] = iso(ledger_clock)
    result["notes"].extend(inputs.notes)
    result["errors"].extend(inputs.errors)

    by_id = {}
    for row in rows:
        try:
            res = eval_row(row, inputs, ledger_clock, zone, mode, schedule)
        except ValueError as e:
            result["errors"].append(str(e))
            res = {"id": row["id"], "signal": row.get("signal", ""), "schedule": row_schedule(row),
                   "family": (RULES.get(row["id"]) or {}).get("family"), "status": "error", "results": []}
        result["rows"].append(res)
        by_id[row["id"]] = row

    # Edges.
    new_state = dict(state)
    fired = []
    for res in result["rows"]:
        for r in res["results"]:
            k = r["key"]
            was = k in state
            if r["over"] is True:
                if was:
                    r["edge"] = "held"
                else:
                    r["edge"] = "fire"
                    entry = {"fired_at": iso(now), "ledger_at": iso(ledger_clock), "value": r["value"],
                             "threshold": r["threshold"] if isinstance(r["threshold"], (int, float)) else None}
                    new_state[k] = entry
                    result["changes"]["set"][k] = entry
                    fired.append((res, r))
            elif r["over"] is False:
                if was:
                    r["edge"] = "rearm"
                    new_state.pop(k, None)
                    result["changes"]["clear"].append(k)
                    result["rearmed"].append(k)
                else:
                    r["edge"] = "ok"
            else:
                r["edge"] = "held" if was else "unknown"

    # Trips and lower.py.
    script = None
    if lower is not False:
        script = lower or os.path.join(root, *LOWER_REL.split("/"))
    for res, r in fired:
        row = by_id[res["id"]]
        executor = row.get("executor", "")
        does = r.get("does") or ("lower" if "budget_controller" in executor else "page")
        crossed = parse_time(r.get("crossed_at"))
        targets = [list(t) for t in (r.get("targets") or [])]
        trip = {"id": res["id"], "key": r["key"], "scope": scope_name(r["scope"]), "signal": row.get("signal", ""),
                "trigger": row.get("trigger", ""), "action": row.get("action", ""), "executor": executor,
                "sla": row.get("sla", ""), "schedule": res["schedule"], "value": r["value"],
                "threshold": r["threshold"], "unit": r.get("unit", ""), "crossed_at": iso(crossed),
                "fired_at": iso(now), "ledger_clock": iso(ledger_clock), "targets": targets,
                "lanes": sorted(set(t[0] for t in targets)), "does": does, "lower": [], "notes": []}
        if does == "lower":
            if not targets:
                trip["notes"].append("no campaign with spend in scope: nothing to pause")
            elif script is None:
                trip["notes"].append("lower.py not called (--no-lower)")
            elif not os.path.isfile(script):
                trip["notes"].append("lower.py absent: nothing to call")
            else:
                for lane, target in targets:
                    reason = "guardrail %s: %s" % (res["id"], trip["scope"])
                    rec = call_lower(script, lane, target, reason, mode != "live", root, trust=trust, run=run)
                    rec.update(lower_job_fields(res["id"], r["key"], reason, now, ledger_clock, crossed, trip["sla"]))
                    trip["lower"].append(rec)
                    if rec.get("exit") != 0:
                        result["errors"].append("lower.py failed for %s %s (%s): %s" % (
                            lane, target, res["id"], rec.get("error") or "exit %s" % rec.get("exit")))
        elapsed = time.monotonic() - t0
        if crossed is not None:
            trip["latency_seconds"] = round(max(0.0, (ledger_clock - crossed).total_seconds()) + elapsed, 1)
            limit = sla_seconds(trip["sla"])
            trip["within_sla"] = None if limit is None else trip["latency_seconds"] <= limit
        result["trips"].append(trip)

    counts = {}
    for res in result["rows"]:
        counts[res["status"]] = counts.get(res["status"], 0) + 1
    counts["trips"] = len(result["trips"])
    counts["rearmed"] = len(result["rearmed"])
    result["counts"] = counts
    result["state"] = new_state
    return result


# ---------------------------------------------------------------- the page and the state change

def page_ids(trip):
    """The vendor ids a trip's page names verbatim: each campaign in scope (targets_of validated it as a
    lower.py target) and its scope_name. github.create_issue skips them in its PII scan, so a numeric
    campaign id that passes the card number check still reaches you, and nothing else is skipped."""
    out = set()
    for t in list(trip.get("targets") or []) + [[r.get("lane"), r.get("target")] for r in trip.get("lower") or []
                                                if isinstance(r, dict)]:
        if isinstance(t, (list, tuple)) and len(t) == 2 and isinstance(t[1], str) and _TARGET.match(t[1]):
            out.update(i for i in (t[1], scope_name(t[1])) if pii.is_id(i))
    return sorted(out)


def page_item(trip, mode, replay=None):
    """(title item, lines) of the heartbeat page for one trip. The page names each campaign verbatim;
    open it with page_ids(trip)."""
    scope = trip["scope"]
    item = "guardrail %s %s%s" % (trip["id"], scope, " (dry run)" if mode == "dry-run" else "")
    value = "n/a" if trip["value"] is None else trip["value"]
    lines = [
        "Guardrail %s (%s) tripped on `%s`: %s %s against a threshold of %s (trigger: %s)."
        % (trip["id"], trip["signal"], scope, value, trip["unit"], trip["threshold"], trip["trigger"]),
    ]
    if mode == "dry-run":
        lines.append("Dry run: the input is the replayed ledger `%s`; nothing live was read or changed."
                     % (replay or REPLAY_REL))
    else:
        lines.append("Live: the inputs are `%s` and `%s`." % (CHANNEL_LEDGER_REL, ACTIONS_LEDGER))
    timing = "Fired at %s (UTC)" % trip["fired_at"]
    if trip.get("crossed_at"):
        timing += "; crossed at %s (ledger time)" % trip["crossed_at"]
    if trip.get("latency_seconds") is not None:
        timing += "; latency %s s" % trip["latency_seconds"]
    if trip.get("sla"):
        timing += "; SLA %s" % trip["sla"]
    lines.append(timing + ".")
    if trip["does"] == "lower":
        for rec in trip["lower"]:
            if rec.get("exit") == 0 and (rec.get("output") or {}).get("deferred"):
                # A lane whose adapter needs the spend-scope key: this step holds none (lower.py
                # planned it), and the heartbeat's lower job pauses it in the lane environment.
                lines.append("budget_controller: the heartbeat's `lower` job pauses `%s` on `%s` with the lane's "
                             "spend-scope key (lower.py in this step holds no key); its run shows the result."
                             % (rec["target"], rec["lane"]))
                continue
            lines.append("budget_controller: `lower.py` paused `%s` on `%s`%s: exit %s%s."
                         % (rec["target"], rec["lane"], " with --dry-run" if rec["dry_run"] else "", rec.get("exit"),
                            "" if rec.get("exit") == 0 else " (%s)" % rec.get("error", "no message")))
        for n in trip["notes"]:
            lines.append("budget_controller: %s; pause the campaign by hand if it is live." % n)
    elif (trip["executor"] or "").strip() == "human":
        lines.append("This row is yours (executor human): %s" % trip["action"])
    else:
        lines.append("Executor %s; the heartbeat pages only. The row's action: %s" % (trip["executor"], trip["action"]))
    lines.append("The trigger pages once and re-arms when the value is back under the threshold. "
                 "Rule: `guardrails.yaml` row %s." % trip["id"])
    return item, lines


def apply_changes(state, mode, changes):
    """Apply {"set", "clear"} to a control/state.json dict in place (guardrail_state[mode])."""
    gs = state.get("guardrail_state")
    gs = dict(gs) if isinstance(gs, dict) else {}
    m = dict(gs.get(mode) or {})
    for k, v in (changes.get("set") or {}).items():
        m[k] = v
    for k in changes.get("clear") or []:
        m.pop(k, None)
    if m:
        gs[mode] = m
    else:
        gs.pop(mode, None)
    if gs:
        state["guardrail_state"] = gs
    else:
        state.pop("guardrail_state", None)
    return state


# ---------------------------------------------------------------- CLI

def _load_state_file(path, mode):
    """(this mode's map, the whole document, kind) from a state.json or a guardrail_state file."""
    if not path or not os.path.exists(path):
        return {}, None, "guardrail_state"
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    if not isinstance(doc, dict):
        raise ValueError("the state file is not a JSON object")
    if "freezes" in doc or "runs" in doc or "guardrail_state" in doc:
        return dict(((doc.get("guardrail_state") or {}).get(mode)) or {}), doc, "state.json"
    return dict(doc.get(mode) or {}), doc, "guardrail_state"


def _write_state_file(path, doc, kind, mode, changes):
    if kind == "state.json":
        doc = apply_changes(dict(doc or {}), mode, changes)
    else:
        doc = (apply_changes({"guardrail_state": dict(doc or {})}, mode, changes).get("guardrail_state")) or {}
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2, sort_keys=True)
        f.write("\n")


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="guardrails_eval.py", description="Evaluate the numeric guardrails, no model.")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("evaluate", help="evaluate once and print the trips as JSON")
    p.add_argument("--mode", choices=MODES, help="default: MKT_GUARDRAILS_MODE, else dry-run")
    p.add_argument("--replay", help="dry run: the replayed ledger folder (default %s)" % REPLAY_REL)
    p.add_argument("--clock", help="the evaluation time, ISO 8601 (default now)")
    p.add_argument("--schedule", choices=SCHEDULES, default="hourly")
    p.add_argument("--state", help="control/state.json or a guardrail_state JSON file")
    p.add_argument("--write-state", action="store_true", help="write the new edge state back to --state")
    p.add_argument("--guardrails", help="guardrails.yaml (default: the repository's)")
    p.add_argument("--channel-ledger", help="live: memory/08-channel-ledger.md (default: the repository's)")
    p.add_argument("--actions-ledger", help="live: a local copy of control/ledger/actions.md")
    p.add_argument("--lower", help="lower.py (default %s)" % LOWER_REL)
    p.add_argument("--no-lower", action="store_true", help="never call lower.py")
    p.add_argument("--trust", help="a local control/trust.yaml for lower.py (default: control-state)")
    p.add_argument("--zone", help="IANA zone for days, weeks and months (default MKT_TZ, else UTC)")
    p.add_argument("--out", help="write the JSON here instead of stdout")
    args = ap.parse_args(argv)
    if args.cmd != "evaluate":
        ap.print_help(sys.stderr)
        return 2
    mode = args.mode or (os.environ.get("MKT_GUARDRAILS_MODE") or "").strip() or DEFAULT_MODE
    if mode not in MODES:
        sys.stderr.write("guardrails_eval.py: MKT_GUARDRAILS_MODE must be dry-run or live\n")
        return 2
    clock = None
    if args.clock:
        clock = parse_time(args.clock)
        if clock is None:
            sys.stderr.write("guardrails_eval.py: --clock is not an ISO 8601 time\n")
            return 2
    if args.write_state and not args.state:
        sys.stderr.write("guardrails_eval.py: --write-state needs --state\n")
        return 2
    try:
        zone = runclock.zone({"MKT_TZ": args.zone} if args.zone else None)
    except runclock.ZoneError as e:
        sys.stderr.write("guardrails_eval.py: %s\n" % e)
        return 2
    actions_text = None
    try:
        if args.actions_ledger:
            actions_text = _read(args.actions_ledger)
        state, doc, kind = _load_state_file(args.state, mode)
    except (OSError, ValueError) as e:
        sys.stderr.write("guardrails_eval.py: cannot read an input (%s)\n" % e.__class__.__name__)
        return 2
    try:
        result = evaluate(mode=mode, clock=clock, guardrails=args.guardrails, replay=args.replay, zone=zone,
                          state=state, schedule=args.schedule, actions_text=actions_text,
                          channel_ledger=args.channel_ledger, lower=False if args.no_lower else args.lower,
                          trust=os.path.abspath(args.trust) if args.trust else None)
    except Refused as e:
        sys.stderr.write("guardrails_eval.py: refused: %s\n" % e)
        return 1
    except ValueError as e:
        sys.stderr.write("guardrails_eval.py: %s\n" % e)
        return 2
    if args.write_state:
        _write_state_file(args.state, doc, kind, mode, result["changes"])
    text = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.out:
        d = os.path.dirname(args.out)
        if d:
            os.makedirs(d, exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
        c = result["counts"]
        sys.stdout.write("guardrails %s at %s (ledger %s): %d evaluated, %d trips, %d re-armed, %d errors\n"
                         % (mode, result["clock"], result["ledger_clock"], c.get("evaluated", 0), c["trips"],
                            c["rearmed"], len(result["errors"])))
    else:
        sys.stdout.write(text)
    return 2 if result["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
