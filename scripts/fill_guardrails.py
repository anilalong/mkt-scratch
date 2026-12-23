#!/usr/bin/env python3
"""Guardrail thresholds from the two intake caps. Owner tool (docs/roadmap.md, Phase 2:
"Guardrail thresholds filled from the two intake caps. The numeric rows stay inactive.").

Reads memory/00-intake.md (validated by scripts/lib/intake.py, the same validator as
intake-check) and guardrails.yaml, and writes the `threshold` of each numeric row whose
trigger names a cap. Run it through scripts/fill_guardrails.sh on your own machine, then open
an owner PR with the change.

    scripts/fill_guardrails.sh [--dry-run] [--intake memory/00-intake.md] [--guardrails guardrails.yaml]

The 29 triggers, row by row (P = monthly_paid_budget_cap, A = monthly_agent_budget_cap, USD):

    g03  Daily ad spend > 120% of daily cap. Daily cap = P / 30.4 (days in an average month).
         threshold = 1.2 x P / 30.4, USD per day.
    g04  Monthly spend incl. creator fees, 90% of cap. threshold = 0.9 x P, USD per calendar
         month; at 100% (P) all paid pauses until you raise the cap. A second comment line
         records the learning budget ceiling: one month of the paid cap, P (design principle
         "Retention gates acquisition"); no row holds it, and this row's monthly spend
         includes it.
    g22  Agent token and tool spend > 150% of weekly budget. Weekly budget = A / 4.33 (weeks
         in an average month). threshold = 1.5 x A / 4.33, USD per week, the department total
         until control memory section 12 holds per-agent budgets.
    g01  > 1.5x cap for 3 days with 50+ activations; g02 > 3x cap on one ad, 0 activations;
         g27 Department cost per incremental activation > paid cap for 2 months. Each cap is
         a cost per activation: the payback proxy that head_analytics keeps in
         memory/07-metrics-dictionary.md, not an intake value. threshold =
         "needs: memory/07 payback-proxy cap".
    g05 to g16, g18 to g21, g24, g28, g29 (19 numeric rows): no intake value; the trigger
         carries every number it needs (percentages, counts, hours). threshold stays as it is.
    g17, g23, g25, g26: the 4 active text rows. Never touched.

Each written row gets one comment line (g04 two) directly above `- id:`, starting with
`# fill_guardrails <id>:`, with the formula and the numbers. Numbers are USD with two
decimals, rounded half up. `active` is never changed: the numeric rows stay `active: no`
until the week before the first paid dollar. The router: block and the expected: rows are
never touched. A hand edit of the six written thresholds is overwritten on the next run;
change the intake, or this formula by PR, instead.

The edit is line based, so every other byte of guardrails.yaml stays as it is, and the
result is parsed again with scripts/lib/miniyaml.py and compared row by row before anything
is written. Running it twice gives the same file (idempotent). --dry-run prints the same
summary and writes nothing.

Exit codes: 0 written, unchanged or dry run; 1 refused: the intake is not complete (blank in
the template) or a cap is invalid; 2 guardrails.yaml unreadable or not the 29 rows, or a
refused environment (ROLE, CLAUDE_CODE_REMOTE or GITHUB_ACTIONS set: this is an owner tool).
Messages name fields and row ids; the only intake values printed are the two caps.
"""

import argparse
import os
import re
import sys
from decimal import Decimal, ROUND_HALF_UP

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from lib import intake, miniyaml  # noqa: E402

__all__ = [
    "GUARDRAILS", "MARKER", "NEEDS_CPA", "DAYS_PER_MONTH", "WEEKS_PER_MONTH", "TEXT_ROWS", "CAP_ROWS",
    "FillError", "plan_rows", "apply", "main",
]

GUARDRAILS = "guardrails.yaml"
MARKER = "# fill_guardrails"
NEEDS_CPA = "needs: memory/07 payback-proxy cap"
DAYS_PER_MONTH = Decimal("30.4")
WEEKS_PER_MONTH = Decimal("4.33")
ROW_IDS = ["g%02d" % n for n in range(1, 30)]
TEXT_ROWS = ("g17", "g23", "g25", "g26")
CAP_ROWS = ("g01", "g02", "g03", "g04", "g22", "g27")
CENT = Decimal("0.01")

_ROW_LINE = re.compile(r"^(\s*)- id:\s*(g\d{2})\s*$")
_THRESHOLD_LINE = re.compile(r"^(\s+)threshold:")
_MARKER_LINE = re.compile(r"^\s*" + re.escape(MARKER) + r"\b")


class FillError(ValueError):
    """guardrails.yaml cannot be edited safely."""


def _usd(value):
    return str(Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP))


def plan_rows(paid, agent):
    """{row id: (threshold, [comment texts])} for the rows the caps decide. paid and agent are
    whole USD a month (ints)."""
    p, a = Decimal(paid), Decimal(agent)
    daily = p / DAYS_PER_MONTH
    weekly = a / WEEKS_PER_MONTH
    zero = " A paid cap of 0 means any paid spend trips it." if paid == 0 else ""
    return {
        "g01": (NEEDS_CPA, [
            "no intake value: the trigger's cap is the cost-per-activation cap (the payback proxy that "
            "head_analytics keeps in memory/07); threshold = 1.5 x that cap once it exists."]),
        "g02": (NEEDS_CPA, [
            "no intake value: the trigger's cap is the cost-per-activation cap (the payback proxy in "
            "memory/07); threshold = 3 x that cap on one ad once it exists."]),
        "g03": (_usd(daily * Decimal("1.2")), [
            "daily cap = monthly paid cap / 30.4 = %s / 30.4 = %s USD per day; threshold = 120%% of it = "
            "%s USD of ad spend per day.%s" % (paid, _usd(daily), _usd(daily * Decimal("1.2")), zero)]),
        "g04": (_usd(p * Decimal("0.9")), [
            "90%% of the monthly paid cap = 0.9 x %s = %s USD per calendar month, creator fees included; at "
            "100%% (%s USD) all paid pauses until you raise the cap.%s" % (paid, _usd(p * Decimal("0.9")), paid, zero),
            "learning budget ceiling = one month of the paid cap = %s USD (design principle Retention gates "
            "acquisition). No row of its own; this row's monthly spend includes it." % paid]),
        "g22": (_usd(weekly * Decimal("1.5")), [
            "weekly agent budget = monthly agent cap / 4.33 = %s / 4.33 = %s USD per week; threshold = 150%% "
            "of it = %s USD of agent token and tool spend per week, department total until section 12 holds "
            "per-agent budgets." % (agent, _usd(weekly), _usd(weekly * Decimal("1.5")))]),
        "g27": (NEEDS_CPA, [
            "no intake value: the paid cap of this trigger is a cost per activation (the payback proxy in "
            "memory/07), compared with the monthly Department P&L; threshold = that cap, for 2 months."]),
    }


def _rows(data):
    rows = data.get("rows") if isinstance(data, dict) else None
    if not isinstance(rows, list) or [r.get("id") if isinstance(r, dict) else None for r in rows] != ROW_IDS:
        raise FillError("rows: must be the 29 rows g01 to g29 in order")
    for r in rows:
        for key in ("kind", "active", "threshold"):
            if key not in r:
                raise FillError("row %s has no %s" % (r["id"], key))
    kinds = dict((r["id"], r["kind"]) for r in rows)
    for rid in ROW_IDS:
        want = "text" if rid in TEXT_ROWS else "numeric"
        if kinds[rid] != want:
            raise FillError("row %s must be kind %s" % (rid, want))
    return rows


def _quote(value):
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def apply(text, plan):
    """(new text, changes). changes: [(row id, old threshold, new threshold)]. Raises FillError."""
    try:
        old = miniyaml.loads(text)
    except miniyaml.MiniYamlError as e:
        raise FillError("guardrails.yaml does not parse (%s)" % str(e).split(":")[0])
    old_rows = _rows(old)
    lines = [ln for ln in text.split("\n") if not _MARKER_LINE.match(ln)]
    for rid in sorted(plan):
        value, comments = plan[rid]
        start = None
        for i, ln in enumerate(lines):
            m = _ROW_LINE.match(ln)
            if m and m.group(2) == rid:
                start = i
                break
        if start is None:
            raise FillError("row %s: no '- id: %s' line" % (rid, rid))
        indent = _ROW_LINE.match(lines[start]).group(1)
        target = None
        j = start + 1
        while j < len(lines):
            ln = lines[j]
            if ln.strip() and (len(ln) - len(ln.lstrip(" "))) <= len(indent):
                break
            if _THRESHOLD_LINE.match(ln):
                target = j
                break
            j += 1
        if target is None:
            raise FillError("row %s: no threshold line" % rid)
        key_indent = _THRESHOLD_LINE.match(lines[target]).group(1)
        lines[target] = "%sthreshold: %s" % (key_indent, _quote(value))
        lines[start:start] = ["%s%s %s: %s" % (indent, MARKER, rid, c) for c in comments]
    new_text = "\n".join(lines)

    # Check the result before anyone writes it: same structure, only the planned thresholds moved.
    try:
        new = miniyaml.loads(new_text)
    except miniyaml.MiniYamlError as e:
        raise FillError("the edited file does not parse (%s); nothing written" % str(e).split(":")[0])
    new_rows = _rows(new)
    if set(new) != set(old):
        raise FillError("the edit changed the top-level keys; nothing written")
    for key in old:
        if key != "rows" and new[key] != old[key]:
            raise FillError("the edit changed %s:; nothing written" % key)
    changes = []
    for o, n in zip(old_rows, new_rows):
        rid = o["id"]
        if set(o) != set(n):
            raise FillError("row %s changed its keys; nothing written" % rid)
        for key in o:
            if key == "threshold" and rid in plan:
                if n[key] != plan[rid][0]:
                    raise FillError("row %s: threshold did not take the value; nothing written" % rid)
            elif n[key] != o[key]:
                raise FillError("row %s: %s changed; nothing written" % (rid, key))
        if rid in plan and o["threshold"] != n["threshold"]:
            changes.append((rid, o["threshold"], n["threshold"]))
    return new_text, changes


def effective_role(environ=None):
    env = os.environ if environ is None else environ
    if env.get("ROLE"):
        return env.get("ROLE")
    if env.get("CLAUDE_CODE_REMOTE") or env.get("GITHUB_ACTIONS"):
        return "doer"
    return ""


def read_caps(intake_text, root=None):
    """(paid, agent) as ints, or raises FillError with the incomplete fields named."""
    _fm, _ptype, errors = intake.validate_text(intake_text, root)
    if errors:
        fields = ", ".join("%s (%s)" % (field, rule) for rule, field, _detail in errors)
        raise FillError("memory/00-intake.md is not complete: " + fields)
    fm = _fm
    return int(fm["monthly_paid_budget_cap"].strip()), int(fm["monthly_agent_budget_cap"].strip())


def main(argv=None):
    ap = argparse.ArgumentParser(prog="scripts/fill_guardrails.sh",
                                 description="Guardrail thresholds from the two intake caps (owner tool).")
    ap.add_argument("--dry-run", action="store_true", help="print the summary, write nothing")
    ap.add_argument("--intake", default=None, help="the intake file (default memory/00-intake.md)")
    ap.add_argument("--guardrails", default=None, help="the guardrails file (default guardrails.yaml)")
    args = ap.parse_args(argv)
    role = effective_role()
    if role:
        sys.stderr.write("fill_guardrails: owner tool: refuses to run when ROLE, CLAUDE_CODE_REMOTE or "
                         "GITHUB_ACTIONS is set (role %s)\n" % role)
        return 2
    intake_path = args.intake or os.path.join(ROOT, intake.PATH)
    guard_path = args.guardrails or os.path.join(ROOT, GUARDRAILS)
    shown = args.guardrails or GUARDRAILS
    try:
        with open(intake_path, encoding="utf-8") as f:
            intake_text = f.read()
    except (OSError, UnicodeDecodeError) as e:
        sys.stderr.write("fill_guardrails: cannot read the intake (%s)\n" % e.__class__.__name__)
        return 1
    try:
        paid, agent = read_caps(intake_text, ROOT)
    except FillError as e:
        sys.stderr.write("fill_guardrails: refused: %s. Merge the Day 0 intake first; nothing written.\n" % e)
        return 1
    try:
        with open(guard_path, encoding="utf-8") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError) as e:
        sys.stderr.write("fill_guardrails: cannot read %s (%s)\n" % (shown, e.__class__.__name__))
        return 2
    plan = plan_rows(paid, agent)
    try:
        new_text, changes = apply(text, plan)
    except FillError as e:
        sys.stderr.write("fill_guardrails: %s: %s\n" % (shown, e))
        return 2

    print("fill_guardrails: intake caps: paid %d USD a month, agent %d USD a month." % (paid, agent))
    for rid in sorted(plan):
        old = [c for c in changes if c[0] == rid]
        if old:
            print("  %s threshold: %s -> %s" % (rid, _quote(old[0][1]), _quote(old[0][2])))
        else:
            print("  %s threshold: %s (unchanged)" % (rid, _quote(plan[rid][0])))
    rows = miniyaml.loads(new_text)["rows"]
    rest = [r["id"] for r in rows if r["id"] not in plan and r["id"] not in TEXT_ROWS]
    active = [r["id"] for r in rows if r["id"] not in TEXT_ROWS and r.get("active") != "no"]
    print("  learning budget ceiling: %d USD (one month of the paid cap), in the comment above g04." % paid)
    print("  no intake value, threshold left as it is: %s (%d numeric rows)." % (", ".join(rest), len(rest)))
    print("  text rows %s: untouched. active: unchanged on every row." % ", ".join(TEXT_ROWS))
    if active:
        print("  note: numeric rows with active other than no: %s (fill_guardrails never changes active)."
              % ", ".join(active))
    if new_text == text:
        print("fill_guardrails: no change: %s already holds these values." % shown)
        return 0
    if args.dry_run:
        print("fill_guardrails: dry run: %d threshold(s) and the fill_guardrails comment lines would change; "
              "nothing written." % len(changes))
        return 0
    tmp = guard_path + ".tmp"
    try:
        mode = os.stat(guard_path).st_mode & 0o777
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(new_text)
        os.chmod(tmp, mode)
        os.replace(tmp, guard_path)
    except OSError as e:
        sys.stderr.write("fill_guardrails: cannot write %s (%s)\n" % (shown, e.__class__.__name__))
        return 2
    print("fill_guardrails: wrote %s: %d threshold(s) changed. Open an owner PR with it." % (shown, len(changes)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
