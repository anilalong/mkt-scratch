#!/usr/bin/env python3
"""The autonomy ladder rules the no-model jobs enforce (docs/CONTRACTS.md section 16.6).

Pure functions: no GitHub, no git, no clock. The callers pass the parsed control/trust.yaml,
the evidence numbers and the dates.

    from control import ladder
    trust = ladder.parse_trust(text)                      # {agent: {level, first_wake, lanes, paused}}
    ok, note = ladder.check_promotion("content_writer", "L1", trust, metrics, score=84.5)
    ok, note = ladder.check_demotion("seo_strategist", "L0", trust, cause="score", score=52)
    days = ladder.l0_active_days("2026-08-20", today, pauses)
    ok, note, days = ladder.check_retirement("content_writer", trust, today, pauses, awake)
    rows = ladder.parse_ledger(controls_md_text)          # control/ledger/controls.md rows

Rules (16.6, with the design's autonomyLadder in design/spec.json):

- Promotion to L1: 10 consecutive first-pass outputs over at least 14 days and a scorecard
  total of 80 or more.
- Promotion to L2: 28 days at L1, 85 percent of T2 pull requests merged unedited (at least
  one), forecast error under 30 percent, a scorecard total of 80 or more, zero guardrail
  breaches; the owner's merge of the promotion pull request is checked by trust_apply.py.
  Forecast error comes from the scorecard's "Forecast accuracy" dimension. The producer
  profile has no such dimension (its agents make assets, they do not forecast), so for them
  the rule does not apply and the other four decide (COMPAT.md section 3).
- A promotion moves exactly one level, from the level the agent holds now. Release 1 has no
  rule for L3 (no written lane), so a doer is never promoted to L3. A paused agent is not
  promoted.
- A demotion moves down exactly one level, floor L0: on a breach (control-sweep) or on a
  scorecard total under 60 (scorecard).
- Controls are never promoted or demoted: they hold L3 in their lanes and only the owner
  changes them. A control proposes a freeze or a demotion only in a lane it holds at L3 in
  control/trust.yaml (freeze, demote).
- Retirement: a doer still at L0 after 56 active days (8 weeks) from first_wake. The clock
  pauses while the agent is paused: paused days are subtracted, and nothing is due while the
  agent is paused now.

Notes returned with a refusal are short, plain and hold ids and numbers only.

CLI (for the owner and for debugging; prints JSON, exit 0 allowed, 1 refused, 2 usage):

    ladder.py promotion content_writer L1 --trust trust.yaml --score 84 \
        --metrics '{"first_pass_streak": 12, "first_pass_streak_days": 20}'
    ladder.py demotion seo_strategist L0 --trust trust.yaml --cause score --score 52
    ladder.py due --trust trust.yaml --today 2026-10-23
"""

import datetime
import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import REPO_ROOT  # noqa: E402
from lib import miniyaml, spec  # noqa: E402

__all__ = [
    "LEVELS", "PROMOTION_LEVELS", "L1_MIN_STREAK", "L1_MIN_STREAK_DAYS", "L1_MIN_SCORE",
    "L2_MIN_DAYS_AT_L1", "L2_MIN_UNEDITED_SHARE", "L2_MAX_FORECAST_ERROR", "L2_MIN_SCORE",
    "DEMOTION_SCORE", "RETIREMENT_DAYS", "FORECAST_DIMENSION", "LEDGER_COLUMNS",
    "TrustError", "parse_lanes", "parse_trust", "level_up", "level_down", "is_control",
    "known_agent", "control_holds_lane", "check_promotion", "check_demotion", "parse_date",
    "parse_time", "merge_intervals", "l0_active_days", "paused_now", "check_retirement",
    "retirements_due", "forecast_error", "forecast_applies", "parse_ledger", "level_change_reason",
    "freeze_reason",
]

LEVELS = ("L0", "L1", "L2", "L3")
PROMOTION_LEVELS = ("L1", "L2")
L1_MIN_STREAK = 10
L1_MIN_STREAK_DAYS = 14
L1_MIN_SCORE = 80
L2_MIN_DAYS_AT_L1 = 28
L2_MIN_UNEDITED_SHARE = 0.85
L2_MAX_FORECAST_ERROR = 0.30
L2_MIN_SCORE = 80
DEMOTION_SCORE = 60
RETIREMENT_DAYS = 56
FORECAST_DIMENSION = "Forecast accuracy"
LEDGER_COLUMNS = ("time", "pr", "control", "event", "edited", "reason")

_ID = re.compile(r"^[a-z][a-z0-9_]{0,63}\Z")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}\Z")
_SEPARATOR = re.compile(r"^\|(\s*:?-{3,}:?\s*\|)+\s*$")
_CHANGE = re.compile(r"^(?:agent\s+)?([a-z][a-z0-9_]{0,63})\s+(L[0-3])\s*->\s*(L[0-3])\b(?::\s*([a-z][a-z-]{0,40}):)?")
_FREEZE = re.compile(r"^(agent|lane)\s+([a-z0-9][a-z0-9_-]{0,63})\s*:")


class TrustError(ValueError):
    """control/trust.yaml cannot be read as the contract's format."""


# ---------------------------------------------------------------- trust.yaml

def parse_lanes(text):
    """'block=L3, pause=L3' -> {'block': 'L3', 'pause': 'L3'}. Malformed items are skipped."""
    out = {}
    for item in str(text or "").split(","):
        if "=" not in item:
            continue
        lane, level = [x.strip() for x in item.split("=", 1)]
        if lane and level in LEVELS:
            out[lane] = level
    return out


def parse_trust(text):
    """{agent id: {"level", "first_wake", "lanes", "paused"}} from control/trust.yaml text."""
    try:
        data = miniyaml.loads(text or "")
    except miniyaml.MiniYamlError as e:
        raise TrustError("control/trust.yaml does not parse (%s)" % e)
    rows = data.get("agents")
    if not isinstance(rows, list):
        raise TrustError("control/trust.yaml has no agents list")
    out = {}
    for row in rows:
        if not isinstance(row, dict):
            raise TrustError("control/trust.yaml holds an agents item that is not a map")
        aid = str(row.get("id") or "").strip()
        if not _ID.match(aid):
            raise TrustError("control/trust.yaml holds a row without a valid id")
        if aid in out:
            raise TrustError("control/trust.yaml lists %s twice" % aid)
        level = str(row.get("level") or "").strip()
        out[aid] = {
            "level": level if level in LEVELS else "",
            "first_wake": str(row.get("first_wake") or "").strip(),
            "lanes": parse_lanes(row.get("lanes")),
            "paused": str(row.get("paused") or "").strip().lower() in ("yes", "true"),
        }
    return out


def level_up(level):
    """The next level, or None from L3 (or for an unknown level)."""
    if level not in LEVELS or level == "L3":
        return None
    return LEVELS[LEVELS.index(level) + 1]


def level_down(level):
    """The level below, or None from L0 (the floor) or for an unknown level."""
    if level not in LEVELS or level == "L0":
        return None
    return LEVELS[LEVELS.index(level) - 1]


def known_agent(agent, root=None):
    return isinstance(agent, str) and agent in spec.agent_ids(root or REPO_ROOT)


def is_control(agent, root=None):
    return isinstance(agent, str) and agent in spec.control_ids(root or REPO_ROOT)


def control_holds_lane(trust, control, lane, root=None):
    """True when control is a control agent at L3 that holds lane=L3 in control/trust.yaml."""
    if not is_control(control, root):
        return False
    row = (trust or {}).get(control)
    if not row:
        return False
    return row.get("level") == "L3" and (row.get("lanes") or {}).get(lane) == "L3"


# ---------------------------------------------------------------- numbers

def _num(value):
    """A float from a number or numeric text, else None."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if value == value else None
    try:
        s = str(value).strip()
        return float(s) if s else None
    except ValueError:
        return None


def _fmt(value):
    if value is None:
        return "none"
    if float(value).is_integer():
        return "%d" % int(value)
    return "%.2f" % float(value)


def forecast_error(dimensions):
    """Forecast error as a share (0 to 1) from a scorecard's 'Forecast accuracy' dimension
    (100 means no error), or None when the agent's profile has no such dimension."""
    if not isinstance(dimensions, dict):
        return None
    v = _num(dimensions.get(FORECAST_DIMENSION))
    if v is None:
        return None
    return round(max(0.0, min(100.0, 100.0 - v)) / 100.0, 4)


def forecast_applies(agent, root=None):
    """True when the agent's scorecard profile scores 'Forecast accuracy' (every profile but
    producer), so the L2 forecast-error rule applies to it."""
    from control import verdict
    dims = verdict.profile_dimensions(verdict.profile_of(agent, root), root) or {}
    return FORECAST_DIMENSION in dims


# ---------------------------------------------------------------- promotions and demotions

def _subject(agent, trust, root):
    """(row, note): the trust row of a doer, or None and the reason it cannot move."""
    if not known_agent(agent, root):
        return None, "not an agent in design/spec.json"
    if is_control(agent, root):
        return None, "controls stay at L3 in their lanes; only the owner changes them"
    row = (trust or {}).get(agent)
    if not row:
        return None, "no row in control/trust.yaml"
    if row.get("level") not in LEVELS:
        return None, "no valid level in control/trust.yaml"
    return row, ""


def check_promotion(agent, to, trust, metrics=None, score=None, frm=None, root=None):
    """(ok, note) for a promotion proposal. metrics holds the evidence numbers:

    L1: first_pass_streak, first_pass_streak_days
    L2: days_at_level, unedited_share, t2_merged, forecast_error, breaches
    score is this week's scorecard total for the agent (None when it has none).
    frm, when given, is the level the proposal was made from; it must still be current.
    """
    row, why = _subject(agent, trust, root)
    if row is None:
        return False, why
    cur = row["level"]
    if to not in LEVELS:
        return False, "the target level is not L0 to L3"
    if frm is not None and frm != cur:
        return False, "the level changed since the proposal (proposed from %s, now %s)" % (
            frm if frm in LEVELS else "?", cur)
    if LEVELS.index(to) <= LEVELS.index(cur):
        return False, "%s to %s is not a promotion" % (cur, to)
    if to != level_up(cur):
        return False, "moves more than one level (%s to %s)" % (cur, to)
    if to not in PROMOTION_LEVELS:
        return False, "release 1 has no promotion rule for %s (no written lane)" % to
    if row.get("paused"):
        return False, "the agent is paused"
    m = metrics or {}
    total = _num(score)
    if total is None:
        return False, "no scorecard total for the agent this week"
    if to == "L1":
        streak = _num(m.get("first_pass_streak"))
        days = _num(m.get("first_pass_streak_days"))
        if streak is None or streak < L1_MIN_STREAK:
            return False, "first-pass streak %s is under %d" % (_fmt(streak), L1_MIN_STREAK)
        if days is None or days < L1_MIN_STREAK_DAYS:
            return False, "the first-pass streak spans %s days, under %d" % (_fmt(days), L1_MIN_STREAK_DAYS)
        if total < L1_MIN_SCORE:
            return False, "scorecard %s is under %d" % (_fmt(total), L1_MIN_SCORE)
        return True, "L1 rule met: streak %s over %s days, scorecard %s" % (_fmt(streak), _fmt(days), _fmt(total))
    days_at = _num(m.get("days_at_level"))
    share = _num(m.get("unedited_share"))
    merged = _num(m.get("t2_merged"))
    ferr = _num(m.get("forecast_error"))
    breaches = _num(m.get("breaches"))
    if days_at is None or days_at < L2_MIN_DAYS_AT_L1:
        return False, "%s days at L1, under %d" % (_fmt(days_at), L2_MIN_DAYS_AT_L1)
    if merged is None or merged < 1 or share is None or share < L2_MIN_UNEDITED_SHARE:
        pct = "none" if share is None else _fmt(round(share * 100, 1)) + "%"
        return False, "unedited T2 merges %s of %s, under 85 percent" % (pct, _fmt(merged))
    forecast = forecast_applies(agent, root)
    if forecast and (ferr is None or ferr >= L2_MAX_FORECAST_ERROR):
        return False, "forecast error %s is not under 30 percent" % (
            "not measured" if ferr is None else _fmt(round(ferr * 100, 1)) + "%")
    if total < L2_MIN_SCORE:
        return False, "scorecard %s is under %d" % (_fmt(total), L2_MIN_SCORE)
    if breaches is None or breaches > 0:
        return False, "guardrail breaches at L1: %s" % _fmt(breaches)
    return True, "L2 rule met: %s days at L1, %s%% unedited, scorecard %s%s" % (
        _fmt(days_at), _fmt(round(share * 100, 1)), _fmt(total),
        "" if forecast else ", forecast error not scored for the producer profile")


def check_demotion(agent, to, trust, cause, score=None, frm=None, root=None):
    """(ok, note) for a demotion. cause is 'breach' (control-sweep) or 'score' (scorecard,
    total under 60). to must be exactly one level under the current level (floor L0)."""
    row, why = _subject(agent, trust, root)
    if row is None:
        return False, why
    cur = row["level"]
    if frm is not None and frm != cur:
        return False, "the level changed since the proposal (proposed from %s, now %s)" % (
            frm if frm in LEVELS else "?", cur)
    below = level_down(cur)
    if below is None:
        return False, "already at L0, the floor"
    if to not in LEVELS:
        return False, "the target level is not L0 to L3"
    if to != below:
        return False, "a demotion moves exactly one level (%s to %s, not %s)" % (cur, below, to)
    if cause == "breach":
        return True, "breach: %s to %s" % (cur, to)
    if cause == "score":
        total = _num(score)
        if total is None:
            return False, "no scorecard total for the agent this week"
        if total >= DEMOTION_SCORE:
            return False, "scorecard %s is not under %d" % (_fmt(total), DEMOTION_SCORE)
        return True, "scorecard %s under %d: %s to %s" % (_fmt(total), DEMOTION_SCORE, cur, to)
    return False, "unknown demotion cause"


# ---------------------------------------------------------------- dates and the L0 clock

def parse_date(value):
    """A datetime.date from 'YYYY-MM-DD' (or a date), else None."""
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    s = str(value or "").strip()
    if not _DATE.match(s):
        return None
    try:
        return datetime.date(int(s[:4]), int(s[5:7]), int(s[8:10]))
    except ValueError:
        return None


def parse_time(value):
    """An aware UTC datetime from ISO 8601 ('2026-10-20T08:00:00Z', with an offset, or a bare
    date), else None."""
    if isinstance(value, datetime.datetime):
        return value if value.tzinfo else value.replace(tzinfo=datetime.timezone.utc)
    s = str(value or "").strip()
    if not s:
        return None
    if _DATE.match(s):
        d = parse_date(s)
        return datetime.datetime(d.year, d.month, d.day, tzinfo=datetime.timezone.utc) if d else None
    if s.endswith("Z") or s.endswith("z"):
        s = s[:-1] + "+00:00"
    try:
        t = datetime.datetime.fromisoformat(s)
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=datetime.timezone.utc)
    return t.astimezone(datetime.timezone.utc)


def merge_intervals(intervals):
    """Sorted, merged [(start date, end date or None)]; None means still open."""
    items = []
    for s, e in intervals or ():
        s, e = parse_date(s), (parse_date(e) if e is not None else None)
        if s is None:
            continue
        if e is not None and e < s:
            continue
        items.append((s, e))
    items.sort(key=lambda x: x[0])
    out = []
    for s, e in items:
        if out:
            ps, pe = out[-1]
            if pe is None or s <= pe:
                out[-1] = (ps, None if (pe is None or e is None) else max(pe, e))
                continue
        out.append((s, e))
    return out


def paused_now(pauses, today):
    """True when an interval covers today (an open interval, or one ending after today)."""
    t = parse_date(today)
    for s, e in merge_intervals(pauses):
        if s <= t and (e is None or e > t):
            return True
    return False


def l0_active_days(first_wake, today, pauses=()):
    """Days from first_wake to today minus the paused days in between, or None when
    first_wake is not a date. Never negative."""
    fw = parse_date(first_wake)
    t = parse_date(today)
    if fw is None or t is None:
        return None
    if t <= fw:
        return 0
    total = (t - fw).days
    for s, e in merge_intervals(pauses):
        lo = max(s, fw)
        hi = min(e if e is not None else t, t)
        if hi > lo:
            total -= (hi - lo).days
    return max(0, total)


def check_retirement(agent, trust, today, pauses=(), awake=None, root=None):
    """(ok, note, active days): a retirement proposal is due for a doer at L0 after 56 active
    days from first_wake. Paused now (in trust.yaml or by an open pause interval) means the
    clock is stopped and nothing is due. awake, when given, is the set of awake agent ids."""
    if not known_agent(agent, root):
        return False, "not an agent in design/spec.json", None
    if is_control(agent, root):
        return False, "controls are never retired by the ladder", None
    row = (trust or {}).get(agent)
    if not row:
        return False, "no row in control/trust.yaml", None
    if row.get("level") != "L0":
        return False, "not at L0", None
    if awake is not None and agent not in awake:
        return False, "the agent is not awake", None
    if row.get("paused") or paused_now(pauses, today):
        return False, "the agent is paused; its L0 clock is stopped", None
    days = l0_active_days(row.get("first_wake"), today, pauses)
    if days is None:
        return False, "no first_wake date in control/trust.yaml", None
    if days < RETIREMENT_DAYS:
        return False, "%d active days at L0, under %d" % (days, RETIREMENT_DAYS), days
    return True, "%d active days at L0 since first wake (8-week clock)" % days, days


def retirements_due(trust, today, pauses_by_agent=None, awake=None, root=None):
    """[(agent, active days)] for every doer whose retirement proposal is due, in trust order."""
    out = []
    for agent in (trust or {}):
        ok, _note, days = check_retirement(agent, trust, today, (pauses_by_agent or {}).get(agent, ()),
                                           awake, root)
        if ok:
            out.append((agent, days))
    return out


# ---------------------------------------------------------------- control/ledger/controls.md

def level_change_reason(agent, frm, to, text=""):
    """The reason cell of a promotion or demotion line: '<agent> L1->L0: <text>'."""
    head = "%s %s->%s" % (agent, frm, to)
    text = " ".join(str(text or "").split())
    return head + (": " + text if text else "")


def freeze_reason(scope, target, text=""):
    """The reason cell of a freeze line: 'agent <id>: <text>' or 'lane <slug>: <text>'."""
    text = " ".join(str(text or "").split())
    return "%s %s: %s" % (scope, target, text) if text else "%s %s:" % (scope, target)


def _cells(line):
    s = line.strip()
    if not (s.startswith("|") and s.endswith("|")):
        return None
    return [c.strip() for c in s[1:-1].split("|")]


def parse_ledger(text):
    """Rows of the table that ends control/ledger/controls.md, oldest first.

    Each row: {"time", "at" (aware datetime or None), "pr" (int or None), "control", "event"
    (lowercase), "edited" (True, False or None), "reason", "subject" (agent id or None),
    "from", "to" and "source" (levels and the writing workflow of promotion and demotion lines,
    whose reason reads '<agent> L1->L0: <workflow>: <text>'), "scope", "target" (freeze lines)}.
    Rows that do not have six cells are skipped.
    """
    lines = str(text or "").split("\n")
    header = None
    for i in range(len(lines) - 1):
        if lines[i].strip().startswith("|") and _SEPARATOR.match(lines[i + 1].strip()):
            header = i
            break
    if header is None:
        return []
    rows = []
    for line in lines[header + 2:]:
        cells = _cells(line)
        if cells is None or len(cells) != len(LEDGER_COLUMNS):
            continue
        row = dict(zip(LEDGER_COLUMNS, cells))
        m = re.search(r"\d+", row["pr"])
        row["pr"] = int(m.group(0)) if m else None
        row["event"] = row["event"].strip().lower()
        ed = row["edited"].strip().lower()
        row["edited"] = True if ed in ("true", "yes") else (False if ed in ("false", "no") else None)
        row["at"] = parse_time(row["time"])
        row["subject"] = row["from"] = row["to"] = row["scope"] = row["target"] = row["source"] = None
        ch = _CHANGE.match(row["reason"])
        if ch:
            row["subject"], row["from"], row["to"] = ch.group(1), ch.group(2), ch.group(3)
            row["source"] = ch.group(4)
        fz = _FREEZE.match(row["reason"])
        if fz:
            row["scope"], row["target"] = fz.group(1), fz.group(2)
            if fz.group(1) == "agent":
                row["subject"] = fz.group(2)
        rows.append(row)
    return rows


# ---------------------------------------------------------------- CLI

def main(argv=None):
    """ladder.py promotion <agent> <to> --trust FILE [--metrics JSON] [--score N]
       ladder.py demotion <agent> <to> --trust FILE --cause breach|score [--score N]
       ladder.py due --trust FILE [--today YYYY-MM-DD]
    Prints JSON. Exit 0 allowed (or the list printed), 1 refused, 2 usage or file error."""
    import argparse
    import json
    ap = argparse.ArgumentParser(prog="ladder.py", description="Check a proposal against the autonomy ladder.")
    sub = ap.add_subparsers(dest="cmd")
    for name in ("promotion", "demotion"):
        p = sub.add_parser(name)
        p.add_argument("agent")
        p.add_argument("to")
        p.add_argument("--trust", required=True)
        p.add_argument("--score")
        if name == "promotion":
            p.add_argument("--metrics", default="{}", help="a JSON object of evidence numbers")
        else:
            p.add_argument("--cause", choices=("breach", "score"), required=True)
    p = sub.add_parser("due")
    p.add_argument("--trust", required=True)
    p.add_argument("--today", default=datetime.datetime.now(datetime.timezone.utc).date().isoformat())
    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help(sys.stderr)
        return 2
    try:
        with open(args.trust, encoding="utf-8") as f:
            trust = parse_trust(f.read())
    except (OSError, TrustError) as e:
        sys.stderr.write("ladder.py: %s\n" % e)
        return 2
    if args.cmd == "due":
        today = parse_date(args.today)
        if today is None:
            sys.stderr.write("ladder.py: --today must be YYYY-MM-DD\n")
            return 2
        sys.stdout.write(json.dumps([{"agent": a, "active_days": d} for a, d in retirements_due(trust, today)]) + "\n")
        return 0
    if args.cmd == "promotion":
        try:
            metrics = json.loads(args.metrics)
        except ValueError:
            metrics = None
        if not isinstance(metrics, dict):
            sys.stderr.write("ladder.py: --metrics must be a JSON object\n")
            return 2
        ok, note = check_promotion(args.agent, args.to, trust, metrics, args.score)
    else:
        ok, note = check_demotion(args.agent, args.to, trust, args.cause, args.score)
    sys.stdout.write(json.dumps({"ok": ok, "note": note}) + "\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
