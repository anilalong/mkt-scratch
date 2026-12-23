#!/usr/bin/env python3
"""Day 0: turn the intake into the standing Foundation plan and wake the 12 Foundation agents.

Run it through scripts/day0.sh from /intake, on a claude/intake/<date> branch.

  scripts/day0.sh [--date YYYY-MM-DD] [--dry-run]

1. Reads memory/00-intake.md and validates its fields with lib/intake.py (docs/CONTRACTS.md section 14).
2. Writes plan/foundation.md from design/spec.json rollout phase 0 of the product type.
3. git mv agents-dormant/<id>.md -> .claude/agents/<id>.md for the 12 (skips ones already moved).
4. Updates memory/enable-list.yaml: product_type, day0, phase, canvas_gate no, awake, paused.
5. Writes .mkt/first-wake.txt ("<id>  # <day0>" per line) and .mkt/intake-pr.md (the PR body).

Day 0 is --date, else the day0 already in memory/enable-list.yaml, else today in the run
zone (MKT_TZ, else UTC; lib/runclock.py).
Idempotent: a second run changes nothing. --dry-run prints the actions and writes nothing.
Exit 1 when the intake is incomplete or invalid; nothing is written then.
"""

import argparse
import datetime
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from lib import intake, runclock, spec  # noqa: E402
import wake  # noqa: E402  (enable-list helpers and the git mv)

INTAKE = intake.PATH
PLAN = "plan/foundation.md"
FIRST_WAKE = ".mkt/first-wake.txt"
PR_BODY = ".mkt/intake-pr.md"
CAP_FIELDS = intake.CAP_FIELDS


class Day0Error(RuntimeError):
    pass


def intake_fields(root=ROOT):
    return intake.fields(root)


def read_intake(root=ROOT):
    path = os.path.join(root, INTAKE)
    if not os.path.isfile(path):
        raise Day0Error("%s does not exist" % INTAKE)
    with open(path, encoding="utf-8") as f:
        text = f.read()
    try:
        return intake.parse(text)
    except intake.IntakeError as e:
        raise Day0Error("%s: %s" % (INTAKE, e))


def validate_intake(fm, root=ROOT):
    """Return a list of error lines. The validator is lib.intake, shared with intake-check."""
    _product_type, errors = intake.validate(fm, root)
    return ["%s: %s (%s)" % (field, detail, rule) for rule, field, detail in errors]


def parse_date(text):
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", text or ""):
        raise Day0Error("dates are YYYY-MM-DD")
    try:
        return datetime.date(int(text[0:4]), int(text[5:7]), int(text[8:10]))
    except ValueError:
        raise Day0Error("not a calendar date: %s" % text)


def phase_end_weeks(weeks):
    m = re.match(r"^\s*(\d+)\s*-\s*(\d+)\s*$", weeks or "")
    if not m:
        raise Day0Error("rollout phase weeks %r is not 'a-b'" % weeks)
    return int(m.group(2))


# ---------------------------------------------------------------- the plan

THEMES = [
    ("measurement", "Measurement"),
    ("message", "Message test"),
    ("research", "Customer research"),
]


def classify(sentence):
    s = sentence.lower()
    if re.search(r"interview|review|research", s):
        return "research"
    if re.search(r"track|analytics|event|activation|cohort|mmp|pql|consent|utm|search console", s):
        return "measurement"
    if re.search(r"canvas|claim|hero|subtitle|icp|test", s):
        return "message"
    return "other"


def split_actions(actions):
    """Sentences of the phase's actions, minus the intake itself, grouped by theme."""
    groups = {"measurement": [], "message": [], "research": [], "other": []}
    for action in actions:
        for sentence in re.split(r"(?<=\.)\s+", action.strip()):
            sentence = sentence.strip()
            if not sentence or sentence.lower().startswith("human completes the intake"):
                continue
            groups[classify(sentence)].append(sentence)
    return groups


def deliverables(pt):
    """The roadmap's Phase 2 deliverables table for one product type: (theme, item, agents, check)."""
    mobile = pt == "Mobile app"
    saas = "SaaS" in pt
    rows = [
        # First: the canvas and its claims read product truth from section 1, which no other step fills
        # (COMPAT.md item 233).
        ("message", "Product facts v1: memory update of section 1 from the Day 0 intake",
         "head_pmm",
         ("Every fact has a date and a source path. It ships as its own memory PR (label `memory`). "
          "The canvas brief waits until it merges.")),
        ("message", "Canvas v1 and 10 sourced claims (depends on Product facts v1)",
         "head_pmm, positioning_messaging_specialist",
         "claims_fact_checker verifies each source. You approve each claim onto the Approved Claims Sheet."),
        ("message", "Subtitle test script against the top competitor" if mobile
         else "5-second test script with two headline variants", "positioning_messaging_specialist",
         "Compliance check on the claims. You run the test with 50 or more strangers."),
        ("research", "Survey and interview guide with consent text", "customer_research_specialist",
         "compliance_policy_reviewer reads the consent text."),
    ]
    if mobile:
        rows.append(("research", "Review tagging digest of every existing review", "customer_research_specialist",
                     "Public data only."))
    if pt == "B2B SaaS":
        rows.append(("message", "ICP draft and PQL definition", "head_pmm, head_analytics",
                     "Backed by the interviews."))
    tracking = ("Tracking plan: activation event, 30-day return or retention events, UTM standard, consent, "
                "self-reported source")
    if mobile:
        tracking += "; MMP SDK and ATT"
    if saas:
        tracking += "; trial events"
    rows.append(("measurement", tracking, "tracking_ops_specialist, head_analytics",
                 "measurement_integrity_auditor reviews it from the daily sweep and comments under the label "
                 "integrity. You ship it."))
    rows.append(("measurement", "Baseline dashboard and the Monday Sense PR" +
                 ("; the D1, D7 and D30 cohort chart" if mobile else ""), "head_analytics",
                 "Cohorts under 20 users are not reported."))
    rows.append(("control", "Golden examples per output type", "agent_evaluator",
                 "Stored in control/memory/ on control-state."))
    return rows


def interview_count(pt, actions):
    m = re.search(r"runs (\d+) (?:consented )?interviews", " ".join(actions))
    if m:
        return int(m.group(1))
    return 8 if pt == "B2B SaaS" else 4


def bet_metric(theme, criteria, n_interviews):
    patterns = {"measurement": r"track|retention curve", "message": r"beats", "research": r"interview|icp"}
    hits = [c for c in criteria if re.search(patterns[theme], c, re.I)]
    if hits:
        return "; ".join(hits)
    if theme == "research":
        return "%d interviews done; verbatims stored without names" % n_interviews
    if theme == "measurement":
        return "Tracking plan merged and shipped; events verified by measurement_integrity_auditor"
    return "Test result merged"


def foundation_plan(fm, day0, root=ROOT):
    pt = fm["product_type"]
    phase = spec.rollout(pt, root)["phases"][0]
    kill = day0 + datetime.timedelta(days=7 * phase_end_weeks(phase["weeks"]))
    groups = split_actions(phase["actions"])
    rows = deliverables(pt)
    n_int = interview_count(pt, phase["actions"])
    text_all = " ".join(phase["actions"])
    test = ("subtitle test against the top competitor" if "subtitle" in text_all.lower()
            else "5-second hero test against the alternative")
    your_part = {
        "measurement": "Ship the tracking. Paste the event check into a PR.",
        "message": "Run the %s with 50 or more strangers. Approve each claim onto the Approved Claims Sheet." % test,
        "research": "Run the %d interviews. Paste the notes in by PR, without names." % n_int,
    }
    agents = spec.agents(root)
    by_id = {a["id"]: a for a in agents}
    L = []
    w = L.append
    w("# Standing Foundation plan")
    w("")
    w("Product type: %s. Phase: %s (rollout weeks %s). Day 0: %s. Kill date: %s." % (
        pt, phase["name"], phase["weeks"], day0.isoformat(), kill.isoformat()))
    w("")
    w("Written by `scripts/day0.sh` from `design/spec.json` and `memory/00-intake.md`. It stands until the "
      "first plan the CMO agent diagnoses, in week 2. On its first run Make has chief_of_staff write the "
      "Foundation briefs from this file.")
    w("")
    w("## Bottleneck")
    w("")
    w("Foundation: " + "; ".join(phase["exitCriteria"]))
    w("")
    w("## Bets")
    for i, (theme, title) in enumerate(THEMES, 1):
        w("")
        w("### Bet %d. %s" % (i, title))
        w("")
        work = groups[theme] or ["See the agent deliverables below."]
        w("- Work: " + " ".join(work))
        items = ["%s (%s)" % (item, who) for t, item, who, _ in rows if t == theme]
        w("- Agent deliverables: " + ("; ".join(items) if items else "none"))
        w("- Your part: " + your_part[theme])
        w("- Metric: " + bet_metric(theme, phase["exitCriteria"], n_int))
        w("- Kill date: %s. If the metric is not met by then, the CMO's next plan decides ship, kill or iterate." % kill.isoformat())
    if groups["other"]:
        w("")
        w("Also in this phase: " + " ".join(groups["other"]))
    w("")
    w("## Budget split")
    w("")
    w("- Paid spend: 0 USD in Foundation. The paid cap of %s USD per month stays unused until the rollout's "
      "paid phase and the retention gate." % fm["monthly_paid_budget_cap"])
    w("- Agent budget: %s USD per month at most (intake)." % fm["monthly_agent_budget_cap"])
    w("- Founder hours: %s (intake). The design's Foundation row needs %s of build time." % (
        fm["founder_hours_per_week"], phase.get("founderBuildHours", "2-4h/wk")))
    w("")
    w("## Wake list")
    w("")
    w("The %d Foundation agents, moved into `.claude/agents/` by the Day 0 PR. Controls run only in the "
      "control workflows." % len(phase["agents"]))
    w("")
    w("| Agent | Name | Level | Reports to |")
    w("| --- | --- | --- | --- |")
    for agent_id in phase["agents"]:
        a = by_id.get(agent_id, {})
        w("| %s | %s | %s | %s |" % (agent_id, a.get("name", ""), a.get("level", ""), a.get("reportsTo", "")))
    w("")
    w("## Pause list")
    w("")
    w(", ".join(phase.get("pause") or []) or "None.")
    w("")
    w("## Exit criteria")
    w("")
    for c in phase["exitCriteria"]:
        w("- " + c)
    w("")
    w("## Kill dates")
    w("")
    w("| Item | Date |")
    w("| --- | --- |")
    for i, (_theme, title) in enumerate(THEMES, 1):
        w("| Bet %d. %s | %s |" % (i, title, kill.isoformat()))
    w("| Foundation exit review (gate PR) | %s |" % kill.isoformat())
    w("")
    w("## Agent actions")
    w("")
    w("Each item is one T2 pull request from Make. A memory update also opens its own memory PR. A row that "
      "depends on another waits until that one merges.")
    w("")
    w("| Deliverable | Agent | Check before you merge |")
    w("| --- | --- | --- |")
    for _theme, item, who, check in rows:
        w("| %s | %s | %s |" % (item, who, check))
    w("")
    w("## Owner actions")
    w("")
    w("- Merge the Day 0 PR once `intake-check` is green.")
    w("- After the merge, write `first_wake: %s` for the %d agents into `control/trust.yaml` on `control-state`."
      % (day0.isoformat(), len(phase["agents"])))
    w("- Product facts v1 comes from the intake alone: the Foundation briefs are written before your notes can "
      "reach head_pmm, so it lists the gaps. Write dated product notes for section 1 (features, limits, plans "
      "and prices, platforms, release dates) and give them as owner notes of your first /plan, with a task "
      "Product facts v2 for head_pmm.")
    w("- Run the %s with 50 or more strangers." % test)
    w("- Run the %d interviews. Store verbatims without names." % n_int)
    w("- Ship the tracking.")
    w("- Paste the results in by PR.")
    w("- Approve each claim onto the Approved Claims Sheet.")
    return "\n".join(L) + "\n", phase, kill


def first_wake_text(agents, day0):
    """One agent per line with its first_wake date. scripts/set_first_wake.sh reads the ids and
    ignores everything after '#', so the date sits in a comment."""
    lines = ["# first_wake %s for the Foundation agents. On your machine, after the merge:" % day0.isoformat(),
             "#   scripts/set_first_wake.sh %s" % day0.isoformat()]
    lines += ["%s  # %s" % (a, day0.isoformat()) for a in agents]
    return "\n".join(lines) + "\n"


def pr_body(fm, day0, phase, kill):
    lines = [
        "Day 0 intake for a %s. Day 0 is %s. Foundation kill date: %s." % (fm["product_type"], day0.isoformat(),
                                                                          kill.isoformat()),
        "",
        "This PR:",
        "",
        "- fills `memory/00-intake.md` (%d fields);" % len(fm),
        "- adds `plan/foundation.md`, the standing Foundation plan (phase: %s);" % phase["name"],
        "- moves the %d Foundation agents from `agents-dormant/` into `.claude/agents/`;" % len(phase["agents"]),
        "- sets `memory/enable-list.yaml` (product type, day0, phase, %d awake)." % len(phase["agents"]),
        "",
        "Merge it once `intake-check` is green. Then write `first_wake` for each agent into `control/trust.yaml` "
        "on `control-state`. On your own machine, from a clone of this repository:",
        "",
        "```",
        "scripts/set_first_wake.sh %s %s" % (day0.isoformat(), " ".join(phase["agents"])),
        "git push origin control-state",
        "```",
        "",
        "Agents and first_wake dates:",
        "",
    ]
    lines += ["- %s: %s" % (a, day0.isoformat()) for a in phase["agents"]]
    lines += ["", "The 8-week L0 clock starts on Day 0."]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- run

def read_text(path):
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as f:
        return f.read()


def write_if_changed(root, rel_path, text, dry_run, emit):
    path = os.path.join(root, rel_path)
    if read_text(path) == text:
        emit("unchanged " + rel_path)
        return
    emit(("would write " if dry_run else "write ") + rel_path)
    if not dry_run:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)


def run(root=ROOT, date=None, dry_run=False, emit=print):
    fm = read_intake(root)
    errors = validate_intake(fm, root)
    if errors:
        raise Day0Error("the intake is not complete:\n" + "\n".join("  - " + e for e in errors))
    enable = wake.read_enable_list(root)
    if date:
        day0 = parse_date(date)
    elif str(enable.get("day0", "")).strip():
        day0 = parse_date(str(enable["day0"]).strip())
    else:
        day0 = runclock.today()
    plan_text, phase, kill = foundation_plan(fm, day0, root)
    agents = list(phase["agents"])

    # Check every move before changing anything.
    moves = []
    for agent_id in agents:
        state = wake.agent_state(agent_id, root)
        if state in ("both", "missing"):
            raise Day0Error("%s: expected exactly one of agents-dormant/%s.md or .claude/agents/%s.md"
                            % (agent_id, agent_id, agent_id))
        moves.append((agent_id, state))

    emit("intake ok: product_type=%s day0=%s phase=%s" % (fm["product_type"], day0.isoformat(), phase["name"]))
    write_if_changed(root, PLAN, plan_text, dry_run, emit)
    for agent_id, state in moves:
        if state == "awake":
            emit("skip %s: already in .claude/agents/" % agent_id)
            continue
        src = "agents-dormant/%s.md" % agent_id
        dst = ".claude/agents/%s.md" % agent_id
        if dry_run:
            emit("would move %s -> %s" % (src, dst))
        else:
            emit("move %s -> %s%s" % (src, dst, wake.move(src, dst, root)))

    new = dict(enable)
    new.update({"product_type": fm["product_type"], "day0": day0.isoformat(), "phase": phase["name"],
                "canvas_gate": "no"})
    new["awake"] = sorted(set(enable["awake"]) | set(agents))
    new["paused"] = sorted(set(enable["paused"]) - set(agents))
    changed = wake.write_enable_list(new, root, dry_run)
    emit((("would update " if dry_run else "update ") if changed else "unchanged ") + wake.ENABLE_LIST)

    write_if_changed(root, FIRST_WAKE, first_wake_text(agents, day0), dry_run, emit)
    write_if_changed(root, PR_BODY, pr_body(fm, day0, phase, kill), dry_run, emit)
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="scripts/day0.sh", description="Day 0: intake to Foundation plan.")
    p.add_argument("--date", help="Day 0 as YYYY-MM-DD (default: day0 in the enable list, else today in MKT_TZ, "
                                  "else UTC)")
    p.add_argument("--dry-run", action="store_true", help="print the actions, write nothing")
    a = p.parse_args(argv)
    try:
        return run(ROOT, a.date, a.dry_run)
    except (Day0Error, wake.WakeError, runclock.ZoneError) as e:
        sys.stderr.write("day0: %s\n" % e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
