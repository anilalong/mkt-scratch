#!/usr/bin/env python3
"""Week-4 decision inputs from ledger/usage.md. Owner tool (docs/roadmap.md, Phase 2).

Reads the two tables of ledger/usage.md and prints one Markdown block for the body of the
week-4 decision PR: the plan tier (Pro or Max) and the model mix (sonnet everywhere or the
mixed option of the design). Run it through scripts/usage_report.sh on your own machine.

    scripts/usage_report.sh --plan max5x [--ledger ledger/usage.md] [--window-percent 1]
                            [--make-days 5] [--opus-factor F] [--target-share 40]

What it prints:

- per routine and model: runs, mean and max plan-meter delta per run, total;
- weekly totals (ISO weeks, Monday to Sunday) as a share of the weekly window;
- the stop rule: more than half the weekly window means Make drops to 3 days a week and opus
  leaves the routines;
- the Friday workspace spend per week, USD per control run, and the control-check cost per
  pull request when the table carries it;
- the projected department week on each plan, for sonnet everywhere and the mixed option;
- one recommendation line, computed from the thresholds below.

The meter. ledger/usage.md records the plan usage meter before and after each routine run,
read on the usage page as a percentage of the weekly window. The delta of one run is
after minus before. When your meter does not read in percent, give --window-percent: the
percent of the weekly window that one meter unit is (for a meter in hours on a 40-hour
window, 2.5). A reading that falls (after below before) means the window reset between the
two readings; that run is skipped and listed. Weeks are ISO weeks of the reading date; your
plan's window may reset on another weekday, so a week's total is an estimate.

Thresholds (each is a constant below, printed in the report):

- MIN_RUNS 10 runs with both readings and MIN_DAYS 14 days from the first to the last
  reading, else no recommendation (roadmap: "No dollar figure is written into the plan
  until ledger/usage.md holds two weeks of readings"; G1 asks for 10 runs). Exit code 1.
- G2_DAYS 28 days from the first to the last reading: the G2 line ("4 weeks of usage are in
  the ledger"). The coverage line gives full weeks as days // 7; the count of ISO weeks the
  readings fall in is printed beside it and is not the G2 measure.
- STOP_SHARE 50 percent: the stop rule fires when a measured week, or the projected full
  week as run, takes more than half the weekly window.
- TARGET_SHARE 40 percent (--target-share, at most 50): a plan is recommended only when the
  department's projected week stays at or under it, which leaves 10 points under the stop
  rule for week-to-week variation and the rest of the window for your own sessions.
- The projected week: the mean delta per run of each routine times its runs per week
  (sense 1, make --make-days, review 1, retro 1, plan 1 when your Monday session is logged as routine
  `plan`, smoke 0; any other routine name at its measured rate).
- The mixed option (design/agent-models.json): opus for cmo and agent_evaluator, haiku for
  juniors, sonnet for the rest. In the plan window it changes the routines the CMO runs:
  retro (the Retro main session plays the CMO) and plan (the /plan session calls the cmo
  subagent). Their sonnet mean is multiplied by the opus factor. agent_evaluator runs in the
  control workflows on the Console key, so it moves workspace spend, not the plan window.
  Juniors are not awake in Foundation; their haiku saving is left out (conservative).
- The opus factor: --opus-factor when given; else measured, the highest ratio of the mean
  opus delta to the mean sonnet delta of one routine that has at least 1 opus run and 2
  sonnet runs (log one Retro on opus to measure it); else DEFAULT_OPUS_FACTOR 2.0, the list
  price ratio of Claude Opus 5.5 to Claude Sonnet 5.5 (4 and 20 against 2 and 10 USD per
  million input and output tokens, list prices of 2026-10-06). Plan usage is not documented
  to follow list prices, so a measured factor is better.
- Plan sizes: Pro 1, Max 5x 5, Max 20x 20 (the relative usage the plans are sold with). The
  readings were taken on --plan; a share on another plan is that share times the size of
  --plan over the size of the other plan, an estimate.
- The decision: the cheapest plan whose projected week with sonnet everywhere is at or under
  the target; on that plan the mixed option when a CMO routine (retro or plan) was measured,
  its projected week is at or under the target too, and the stop rule is not in force on the
  readings' plan. When no plan holds sonnet everywhere under the target: Max 20x, sonnet
  everywhere, and the stop rule.

Exit codes: 0 report with a recommendation, 1 report without one (not enough readings),
2 usage error, unreadable ledger or a refused environment (ROLE, CLAUDE_CODE_REMOTE or
GITHUB_ACTIONS set: this is an owner tool).
"""

import argparse
import datetime
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from lib import spec  # noqa: E402

__all__ = [
    "LEDGER", "MIN_RUNS", "MIN_DAYS", "G2_WEEKS", "G2_DAYS", "STOP_SHARE", "TARGET_SHARE", "DEFAULT_OPUS_FACTOR",
    "PLANS", "CMO_ROUTINES", "LedgerError", "parse_tables", "read_runs", "read_spend", "analyse",
    "render", "main",
]

LEDGER = "ledger/usage.md"
MIN_RUNS = 10
MIN_DAYS = 14
G2_WEEKS = 4
# G2 asks that the ledger cover 4 weeks: 28 days or more from the first to the last reading. A
# count of ISO weeks touched is no measure of that (16 days can touch 4 ISO weeks).
G2_DAYS = 7 * G2_WEEKS
STOP_SHARE = 50.0
TARGET_SHARE = 40.0
DEFAULT_OPUS_FACTOR = 2.0
DEFAULT_MAKE_DAYS = 5
WEEKS_PER_MONTH = 4.33
# (key, name, relative window size), cheapest first.
PLANS = [("pro", "Pro", 1), ("max5x", "Max 5x", 5), ("max20x", "Max 20x", 20)]
# Scheduled runs per week; make comes from --make-days, smoke is a one-off.
SCHEDULE = {"sense": 1, "review": 1, "retro": 1, "plan": 1, "smoke": 0}
CMO_ROUTINES = ("retro", "plan")
ROUTINE_ORDER = ("sense", "make", "review", "retro", "plan", "smoke")
RUNS_HEADING = "routine runs"
SPEND_HEADING = "friday workspace spend"

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}\Z")
_WORD = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,39}\Z")


class LedgerError(ValueError):
    """The ledger cannot be read as the usage ledger."""


# ---------------------------------------------------------------------------- parsing

def _cells(line):
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def _is_separator(cells):
    return bool(cells) and all(re.match(r"^:?-{3,}:?\Z", c) for c in cells)


def parse_tables(text):
    """{lowercase heading: (header cells lowercased, [(line number, cells)])} for the first
    table under each '## ' heading."""
    out = {}
    heading = None
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("## "):
            heading = line[3:].strip().lower()
            i += 1
            continue
        if heading is not None and heading not in out and line.strip().startswith("|"):
            header = [" ".join(c.lower().split()) for c in _cells(line)]
            rows = []
            j = i + 1
            if j < len(lines) and _is_separator(_cells(lines[j])):
                j += 1
            while j < len(lines) and lines[j].strip().startswith("|"):
                cells = _cells(lines[j])
                if any(c for c in cells):
                    rows.append((j + 1, cells))
                j += 1
            out[heading] = (header, rows)
            i = j
            continue
        i += 1
    return out


def _column(header, *names, **kw):
    """Index of the first header cell equal to a name, else containing every word of `contains`."""
    for n in names:
        if n in header:
            return header.index(n)
    contains = kw.get("contains")
    exclude = kw.get("exclude", ())
    if contains:
        for k, h in enumerate(header):
            if all(w in h for w in contains) and not any(w in h for w in exclude):
                return k
    return None


def _number(raw):
    """A float from '12', '12.5%', '$1,200.50', '12 USD'; None when empty or not a number."""
    s = (raw or "").strip().replace(",", "")
    s = re.sub(r"(?i)^\$|\$$|%$|\s*usd$", "", s).strip()
    if not s:
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    if math.isnan(v) or math.isinf(v):
        return None
    return v


def _date(raw):
    s = (raw or "").strip().strip("`")
    if not _DATE.match(s):
        return None
    try:
        return datetime.date(int(s[:4]), int(s[5:7]), int(s[8:]))
    except ValueError:
        return None


def _cell(cells, k):
    return cells[k] if k is not None and k < len(cells) else ""


def read_runs(text, window_percent=1.0):
    """(runs, skipped). A run: {line, date, routine, model, before, after, delta}; delta is in
    percent of the weekly window. skipped: [(line, reason)]."""
    tables = parse_tables(text)
    if RUNS_HEADING not in tables:
        raise LedgerError("no table under '## Routine runs'")
    header, rows = tables[RUNS_HEADING]
    cols = {
        "date": _column(header, "date"),
        "routine": _column(header, "routine"),
        "model": _column(header, "model"),
        "before": _column(header, "meter before", contains=("before",)),
        "after": _column(header, "meter after", contains=("after",)),
    }
    missing = [k for k, v in cols.items() if v is None]
    if missing:
        raise LedgerError("the routine runs table has no column for: " + ", ".join(missing))
    runs, skipped = [], []
    for line, cells in rows:
        d = _date(_cell(cells, cols["date"]))
        routine = _cell(cells, cols["routine"]).strip().strip("`").lower()
        model = _cell(cells, cols["model"]).strip().strip("`").lower() or "unknown"
        before = _number(_cell(cells, cols["before"]))
        after = _number(_cell(cells, cols["after"]))
        if d is None:
            skipped.append((line, "the date is not YYYY-MM-DD"))
        elif not _WORD.match(routine):
            skipped.append((line, "no routine name"))
        elif not _WORD.match(model):
            skipped.append((line, "the model is not one word"))
        elif before is None or after is None:
            skipped.append((line, "a meter reading is missing or not a number"))
        elif before < 0 or after < 0 or max(before, after) * window_percent > 100.0 + 1e-9:
            skipped.append((line, "a reading is outside 0 to 100 percent of the window"))
        elif after < before:
            skipped.append((line, "the meter fell: the window reset between the two readings"))
        else:
            runs.append({"line": line, "date": d, "routine": routine, "model": model,
                         "before": before, "after": after, "delta": (after - before) * window_percent})
    return runs, skipped


def read_spend(text):
    """(rows, columns found, skipped). A row: {line, week_ending, spend, mtd, limit, runs,
    cc_usd, prs, per_pr}; missing optional values are None."""
    tables = parse_tables(text)
    if SPEND_HEADING not in tables:
        return [], {}, []
    header, rows = tables[SPEND_HEADING]
    cols = {
        "week_ending": _column(header, "week ending", contains=("week ending",)),
        "spend": _column(header, contains=("spend",), exclude=("month", "per", "control-check")),
        "mtd": _column(header, contains=("month to date",)),
        "limit": _column(header, contains=("limit",)),
        "runs": _column(header, contains=("control runs",)),
        "per_pr": _column(header, contains=("per pr",)),
        "cc_usd": _column(header, contains=("control-check",), exclude=("per pr", "runs")),
        "prs": None,
    }
    for k, h in enumerate(header):
        if re.search(r"\bprs\b|pull requests", h) and "per pr" not in h:
            cols["prs"] = k
            break
    found = dict((k, v) for k, v in cols.items() if v is not None)
    out, skipped = [], []
    if cols["week_ending"] is None or cols["spend"] is None:
        return [], found, ([(rows[0][0], "the spend table needs 'week ending' and a spend column")] if rows else [])
    for line, cells in rows:
        d = _date(_cell(cells, cols["week_ending"]))
        spend = _number(_cell(cells, cols["spend"]))
        if d is None:
            skipped.append((line, "the week ending is not YYYY-MM-DD"))
            continue
        if spend is None or spend < 0:
            skipped.append((line, "the spend is missing or not a number"))
            continue
        row = {"line": line, "week_ending": d, "spend": spend}
        for k in ("mtd", "limit", "runs", "cc_usd", "prs", "per_pr"):
            v = _number(_cell(cells, cols[k])) if cols[k] is not None else None
            row[k] = v if (v is None or v >= 0) else None
        out.append(row)
    return out, found, skipped


# ---------------------------------------------------------------------------- analysis

def _week(d):
    iso = d.isocalendar()
    return "%d-w%02d" % (iso[0], iso[1])


def _mean(xs):
    return sum(xs) / len(xs) if xs else 0.0


def _routine_key(r):
    return (ROUTINE_ORDER.index(r) if r in ROUTINE_ORDER else len(ROUTINE_ORDER), r)


def _plan(key):
    for p in PLANS:
        if p[0] == key:
            return p
    raise ValueError("unknown plan %r" % key)


def _mixed_models(root=None):
    """(opus ids, haiku ids) of the mixed option, from the design levels."""
    opus, haiku = [], []
    try:
        for a in spec.agents(root):
            target = spec.TARGET_MODEL_OVERRIDES.get(a["id"], spec.LEVEL_TARGET_MODEL.get(a.get("level"), "sonnet"))
            if target == "opus":
                opus.append(a["id"])
            elif target == "haiku":
                haiku.append(a["id"])
    except (OSError, ValueError, KeyError, TypeError):
        return ["cmo", "agent_evaluator"], []
    return sorted(opus), sorted(haiku)


def analyse(runs, spend_rows, plan="max5x", make_days=DEFAULT_MAKE_DAYS, opus_factor=None,
            target=TARGET_SHARE, root=None):
    """Every number of the report and the recommendation, as a dict."""
    _key, plan_name, plan_size = _plan(plan)
    a = {"plan": plan, "plan_name": plan_name, "make_days": make_days, "target": target,
         "runs": len(runs)}
    dates = sorted(r["date"] for r in runs)
    a["first"] = dates[0] if dates else None
    a["last"] = dates[-1] if dates else None
    a["span_days"] = ((dates[-1] - dates[0]).days + 1) if dates else 0
    weeks = {}
    for r in runs:
        w = weeks.setdefault(_week(r["date"]), {"runs": 0, "total": 0.0, "make": 0})
        w["runs"] += 1
        w["total"] += r["delta"]
        if r["routine"] == "make":
            w["make"] += 1
    a["weeks"] = [dict(week=k, **weeks[k]) for k in sorted(weeks)]
    n_weeks = len(weeks)
    a["n_weeks"] = n_weeks
    a["full_weeks"] = a["span_days"] // 7
    a["g2_covered"] = a["span_days"] >= G2_DAYS

    # Per routine and model.
    groups = {}
    for r in runs:
        groups.setdefault((r["routine"], r["model"]), []).append(r["delta"])
    a["groups"] = [{"routine": k[0], "model": k[1], "runs": len(v), "mean": _mean(v), "max": max(v),
                    "total": sum(v)} for k, v in sorted(groups.items(), key=lambda kv: (_routine_key(kv[0][0]), kv[0][1]))]

    # The projected week.
    routines = sorted(set(r["routine"] for r in runs), key=_routine_key)
    proj = []
    for name in routines:
        deltas = [r["delta"] for r in runs if r["routine"] == name]
        sonnet = [r["delta"] for r in runs if r["routine"] == name and r["model"] == "sonnet"]
        if name == "make":
            per_week = float(make_days)
        elif name in SCHEDULE:
            per_week = float(SCHEDULE[name])
        else:
            per_week = round(len(deltas) / float(max(1, n_weeks)), 2)
        proj.append({"routine": name, "per_week": per_week, "mean_all": _mean(deltas),
                     "mean_sonnet": _mean(sonnet) if sonnet else _mean(deltas), "sonnet_runs": len(sonnet),
                     "cmo": name in CMO_ROUTINES})
    a["projection"] = proj

    # The opus factor.
    measured = []
    for name in routines:
        o = [r["delta"] for r in runs if r["routine"] == name and r["model"] == "opus"]
        s = [r["delta"] for r in runs if r["routine"] == name and r["model"] == "sonnet"]
        if len(o) >= 1 and len(s) >= 2 and _mean(s) > 0:
            measured.append((name, _mean(o) / _mean(s), len(o), len(s)))
    if opus_factor is not None:
        a["opus_factor"] = float(opus_factor)
        a["opus_factor_source"] = "given with --opus-factor"
    elif measured:
        best = max(measured, key=lambda m: m[1])
        a["opus_factor"] = best[1]
        a["opus_factor_source"] = ("measured on %s: %d opus run(s) against %d sonnet run(s), the highest "
                                   "ratio in the ledger" % (best[0], best[2], best[3]))
    else:
        a["opus_factor"] = DEFAULT_OPUS_FACTOR
        a["opus_factor_source"] = ("default: the list price ratio of Claude Opus 5.5 to Claude Sonnet 5.5; "
                                   "log one Retro run on opus to measure it")

    a["as_run"] = sum(p["mean_all"] * p["per_week"] for p in proj)
    a["sonnet"] = sum(p["mean_sonnet"] * p["per_week"] for p in proj)
    a["mixed"] = sum(p["mean_sonnet"] * p["per_week"] * (a["opus_factor"] if p["cmo"] else 1.0) for p in proj)
    a["cmo_measured"] = any(p["cmo"] and p["per_week"] > 0 for p in proj)

    def share(value, other_size):
        return value * plan_size / float(other_size)

    a["plans"] = [{"key": k, "name": n, "size": s, "sonnet": share(a["sonnet"], s), "mixed": share(a["mixed"], s),
                   "readings": k == plan} for k, n, s in PLANS]

    # The stop rule on the readings' plan.
    top = max(a["weeks"], key=lambda w: w["total"]) if a["weeks"] else None
    a["top_week"] = top
    a["stop"] = bool((top and top["total"] > STOP_SHARE) or a["as_run"] > STOP_SHARE)

    # Spend.
    sweeks = {}
    for row in spend_rows:
        k = _week(row["week_ending"])
        w = sweeks.setdefault(k, {"week": k, "week_ending": row["week_ending"], "spend": 0.0, "runs": None,
                                  "mtd": None, "limit": None, "cc_usd": None, "prs": None, "per_pr": []})
        w["spend"] += row["spend"]
        if row["week_ending"] >= w["week_ending"]:
            w["week_ending"] = row["week_ending"]
            if row["mtd"] is not None:
                w["mtd"] = row["mtd"]
            if row["limit"] is not None:
                w["limit"] = row["limit"]
        for k2 in ("runs", "cc_usd", "prs"):
            if row[k2] is not None:
                w[k2] = (w[k2] or 0.0) + row[k2]
        if row["per_pr"] is not None:
            w["per_pr"].append(row["per_pr"])
    a["spend_weeks"] = [sweeks[k] for k in sorted(sweeks)]
    per_pr = [v for w in a["spend_weeks"] for v in w["per_pr"]]
    cc = [(w["cc_usd"], w["prs"]) for w in a["spend_weeks"] if w["cc_usd"] is not None and w["prs"]]
    if per_pr:
        a["cc_per_pr"] = (_mean(per_pr), "the mean of the table's per-PR column")
    elif cc:
        a["cc_per_pr"] = (sum(c for c, _ in cc) / sum(p for _, p in cc),
                          "control-check USD over pull requests checked, from the table")
    else:
        a["cc_per_pr"] = None
    runs_total = sum(w["runs"] for w in a["spend_weeks"] if w["runs"])
    spend_with_runs = sum(w["spend"] for w in a["spend_weeks"] if w["runs"])
    a["usd_per_control_run"] = (spend_with_runs / runs_total) if runs_total else None
    a["opus_ids"], a["haiku_ids"] = _mixed_models(root)

    # The recommendation.
    enough = a["runs"] >= MIN_RUNS and a["span_days"] >= MIN_DAYS
    a["enough"] = enough
    rec = None
    if enough:
        fits = [p for p in a["plans"] if p["sonnet"] <= target]
        if not fits:
            rec = {"plan": "max20x", "mix": "sonnet", "stop": True}
        else:
            chosen = fits[0]
            mixed_ok = (a["cmo_measured"] and chosen["mixed"] <= target
                        and not (a["stop"] and chosen["key"] == plan))
            rec = {"plan": chosen["key"], "mix": "mixed" if mixed_ok else "sonnet", "stop": False}
            if not mixed_ok and a["cmo_measured"]:
                alt = [p for p in a["plans"] if p["mixed"] <= target]
                rec["mixed_from"] = alt[0]["key"] if alt else None
    a["recommendation"] = rec
    a["spend_projection"] = None
    if enough and len(a["spend_weeks"]) >= 2:
        mean_week = _mean([w["spend"] for w in a["spend_weeks"]])
        a["spend_projection"] = {"mean_week": mean_week, "month": mean_week * WEEKS_PER_MONTH,
                                 "weeks": len(a["spend_weeks"]),
                                 "limit": a["spend_weeks"][-1]["limit"]}
    return a


# ---------------------------------------------------------------------------- output

def _pct(v):
    return "%.1f%%" % v


def _usd(v):
    return "n/a" if v is None else "%.2f" % v


def _plan_name(key):
    return _plan(key)[1]


def _ids(ids):
    names = ["`%s`" % i for i in ids]
    if not names:
        return "none"
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def render(a, skipped_runs=(), skipped_spend=(), ledger_path=LEDGER, window_percent=1.0):
    L = []
    w = L.append
    w("## Week-4 decision inputs: plan tier and model mix")
    w("")
    w("From `%s`, by `scripts/usage_report.sh --plan %s`. Readings taken on %s. One meter unit is %s%% of "
      "the weekly window%s." % (ledger_path, a["plan"], a["plan_name"], ("%g" % window_percent),
                                "" if window_percent == 1.0 else " (--window-percent)"))
    w("")
    if a["runs"]:
        w("Coverage: %d runs with both readings from %s to %s (%d days, %d full weeks; readings in %d ISO weeks). "
          "The decision needs at least %d runs over %d days; G2 needs %d days."
          % (a["runs"], a["first"].isoformat(), a["last"].isoformat(), a["span_days"], a["full_weeks"],
             a["n_weeks"], MIN_RUNS, MIN_DAYS, G2_DAYS))
        w("")
        w("G2 usage coverage: %s (%d days of readings, %d needed)."
          % ("met" if a["g2_covered"] else "not met", a["span_days"], G2_DAYS))
    else:
        w("Coverage: no run with both readings yet. The decision needs at least %d runs over %d days."
          % (MIN_RUNS, MIN_DAYS))
    w("")

    w("### Runs per routine and model")
    w("")
    w("Plan-meter delta per run, in percent of the weekly window.")
    w("")
    w("| routine | model | runs | mean per run | max per run | total |")
    w("| --- | --- | --- | --- | --- | --- |")
    for g in a["groups"]:
        w("| %s | %s | %d | %s | %s | %s |" % (g["routine"], g["model"], g["runs"], _pct(g["mean"]), _pct(g["max"]),
                                              _pct(g["total"])))
    if not a["groups"]:
        w("| none | | 0 | | | |")
    w("")

    w("### Weekly totals")
    w("")
    w("| ISO week | runs | Make runs | share of the weekly window |")
    w("| --- | --- | --- | --- |")
    for wk in a["weeks"]:
        partial = " (partial: fewer Make runs than %d)" % a["make_days"] if wk["make"] < a["make_days"] else ""
        w("| %s | %d | %d%s | %s |" % (wk["week"], wk["runs"], wk["make"], partial, _pct(wk["total"])))
    if not a["weeks"]:
        w("| none | 0 | 0 | |")
    w("")

    w("### Stop rule")
    w("")
    top = a["top_week"]
    basis = "highest measured week %s: %s; projected full week as run (Make %d days a week): %s" % (
        top["week"] if top else "none", _pct(top["total"]) if top else "n/a", a["make_days"], _pct(a["as_run"]))
    if a["stop"]:
        w("**In force.** The department takes more than %d%% of the weekly window (%s). Make drops to 3 days a "
          "week and opus leaves the routines (runbooks/phase2.md, The stop rule)." % (int(STOP_SHARE), basis))
    else:
        w("Not triggered: at most %d%% of the weekly window (%s)." % (int(STOP_SHARE), basis))
    w("")

    w("### Friday workspace spend")
    w("")
    if a["spend_weeks"]:
        w("| ISO week | week ending | spend USD | control runs | USD per control run | month to date USD | "
          "monthly limit USD |")
        w("| --- | --- | --- | --- | --- | --- | --- |")
        for sw in a["spend_weeks"]:
            per_run = (sw["spend"] / sw["runs"]) if sw["runs"] else None
            w("| %s | %s | %s | %s | %s | %s | %s |" % (
                sw["week"], sw["week_ending"].isoformat(), _usd(sw["spend"]),
                "n/a" if sw["runs"] is None else "%g" % sw["runs"], _usd(per_run), _usd(sw["mtd"]), _usd(sw["limit"])))
        w("")
        if a["usd_per_control_run"] is not None:
            w("Mean cost per control run, all control workflows: %s USD." % _usd(a["usd_per_control_run"]))
        if a["cc_per_pr"]:
            w("control-check cost per pull request: %s USD (%s)." % (_usd(a["cc_per_pr"][0]), a["cc_per_pr"][1]))
        else:
            w("control-check cost per pull request: not in the table. Add the columns `control-check USD this "
              "week` and `PRs checked this week` (from the Console usage page and the `control-check` runs) "
              "to get it.")
        if a["spend_projection"]:
            sp = a["spend_projection"]
            line = ("Workspace spend: mean %s USD a week over %d weeks, about %s USD a month at %.2f weeks a month"
                    % (_usd(sp["mean_week"]), sp["weeks"], _usd(sp["month"]), WEEKS_PER_MONTH))
            if sp["limit"]:
                line += "; the Console monthly limit is %s USD (%.0f%% used at that rate)" % (
                    _usd(sp["limit"]), 100.0 * sp["month"] / sp["limit"])
            w(line + ".")
        else:
            w("No monthly dollar projection yet: it needs %d runs over %d days and 2 Friday spend readings."
              % (MIN_RUNS, MIN_DAYS))
    else:
        w("No Friday spend readings yet.")
    w("")

    w("### Projected department week on each plan")
    w("")
    w("Mean delta per run times runs per week: %s. Opus factor %.2f (%s)." % (
        "; ".join("%s %g" % (p["routine"], p["per_week"]) for p in a["projection"]) or "no routine",
        a["opus_factor"], a["opus_factor_source"]))
    w("")
    w("| plan | sonnet everywhere | mixed option |")
    w("| --- | --- | --- |")
    for p in a["plans"]:
        w("| %s%s | %s | %s |" % (p["name"], " (readings)" if p["readings"] else "", _pct(p["sonnet"]),
                                  _pct(p["mixed"]) if a["cmo_measured"] else "not measured"))
    w("")
    w("Mixed option: in `design/agent-models.json` set %s to `opus` and %s to `haiku`, then run "
      "`scripts/export_agents.sh`; set the Retro routine's model to opus. `agent_evaluator` runs in the "
      "control workflows on the Console key, so it moves workspace spend, not the plan window."
      % (_ids(a["opus_ids"]), _ids(a["haiku_ids"])))
    w("")

    w("### Recommendation")
    w("")
    rec = a["recommendation"]
    if rec is None:
        w("**Recommendation: none yet.** `%s` holds %d runs with both readings over %d days. The roadmap needs at "
          "least %d runs and 2 weeks of readings (%d days) before a plan tier, a model mix or a dollar figure is "
          "written. Keep recording; run this again." % (ledger_path, a["runs"], a["span_days"], MIN_RUNS, MIN_DAYS))
    else:
        mix = "mixed model option" if rec["mix"] == "mixed" else "sonnet everywhere"
        chosen = [p for p in a["plans"] if p["key"] == rec["plan"]][0]
        w("**Recommendation: %s, %s.**" % (_plan_name(rec["plan"]), mix))
        w("")
        if rec["stop"]:
            w("No plan holds the department's projected week at or under %s with sonnet everywhere (Max 20x: %s). "
              "Keep the stop rule: Make 3 days a week, opus out of the routines." % (_pct(a["target"]),
                                                                                    _pct(chosen["sonnet"])))
        else:
            why = "On %s the projected week is %s of the window with sonnet everywhere" % (
                chosen["name"], _pct(chosen["sonnet"]))
            if a["cmo_measured"]:
                why += " and %s with the mixed option" % _pct(chosen["mixed"])
            why += "; the target is at most %s." % _pct(a["target"])
            if rec["mix"] == "sonnet":
                if not a["cmo_measured"]:
                    why += " No retro or plan run is in the ledger, so the mixed option is not measured."
                elif a["stop"] and rec["plan"] == a["plan"]:
                    why += " The stop rule is in force on this plan, so opus stays out of the routines."
                elif rec.get("mixed_from"):
                    why += " The mixed option fits from %s." % _plan_name(rec["mixed_from"])
                else:
                    why += " The mixed option fits on no plan."
            w(why)
    w("")
    w("Thresholds: at least %d runs over %d days; stop rule above %d%% of the weekly window; recommend at or "
      "under %s; plan sizes Pro 1, Max 5x 5, Max 20x 20; opus factor default %.1f. Source: "
      "`scripts/usage_report.py`." % (MIN_RUNS, MIN_DAYS, int(STOP_SHARE), _pct(a["target"]), DEFAULT_OPUS_FACTOR))
    if skipped_runs or skipped_spend:
        w("")
        w("Rows left out: %s." % "; ".join(
            ["runs line %d: %s" % s for s in skipped_runs] + ["spend line %d: %s" % s for s in skipped_spend]))
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------------------- CLI

def effective_role(environ=None):
    env = os.environ if environ is None else environ
    if env.get("ROLE"):
        return env.get("ROLE")
    if env.get("CLAUDE_CODE_REMOTE") or env.get("GITHUB_ACTIONS"):
        return "doer"
    return ""


def _positive(text):
    try:
        v = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError("must be a number")
    if not v > 0 or math.isinf(v):
        raise argparse.ArgumentTypeError("must be above 0")
    return v


def main(argv=None):
    ap = argparse.ArgumentParser(prog="scripts/usage_report.sh",
                                 description="Week-4 decision inputs from ledger/usage.md (owner tool).")
    ap.add_argument("--plan", required=True, choices=[p[0] for p in PLANS],
                    help="the claude.ai plan the meter readings were taken on")
    ap.add_argument("--ledger", default=None, help="the usage ledger (default ledger/usage.md)")
    ap.add_argument("--window-percent", type=_positive, default=1.0,
                    help="percent of the weekly window that one meter unit is (default 1: the meter reads in percent)")
    ap.add_argument("--make-days", type=int, choices=(3, 4, 5), default=DEFAULT_MAKE_DAYS,
                    help="Make runs per week in the projection (default 5; 3 under the stop rule)")
    ap.add_argument("--opus-factor", type=_positive, default=None,
                    help="opus delta over sonnet delta for one run (default: measured, else %.1f)" % DEFAULT_OPUS_FACTOR)
    ap.add_argument("--target-share", type=_positive, default=TARGET_SHARE,
                    help="highest projected share of the window a recommended plan may hold (default 40, at most 50)")
    args = ap.parse_args(argv)
    role = effective_role()
    if role:
        sys.stderr.write("usage_report: owner tool: refuses to run when ROLE, CLAUDE_CODE_REMOTE or "
                         "GITHUB_ACTIONS is set (role %s)\n" % role)
        return 2
    if args.target_share > STOP_SHARE:
        sys.stderr.write("usage_report: --target-share must be at most %d (the stop rule)\n" % int(STOP_SHARE))
        return 2
    path = args.ledger or os.path.join(ROOT, LEDGER)
    shown = args.ledger or LEDGER
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        runs, skipped_runs = read_runs(text, args.window_percent)
        spend, _found, skipped_spend = read_spend(text)
    except (OSError, UnicodeDecodeError) as e:
        sys.stderr.write("usage_report: cannot read %s (%s)\n" % (shown, e.__class__.__name__))
        return 2
    except LedgerError as e:
        sys.stderr.write("usage_report: %s: %s\n" % (shown, e))
        return 2
    a = analyse(runs, spend, plan=args.plan, make_days=args.make_days, opus_factor=args.opus_factor,
                target=args.target_share)
    sys.stdout.write(render(a, skipped_runs, skipped_spend, shown, args.window_percent))
    return 0 if a["recommendation"] else 1


if __name__ == "__main__":
    sys.exit(main())
