#!/usr/bin/env python3
"""The no-model publish job of the scorecard workflow (docs/CONTRACTS.md sections 16.1, 16.4, 16.6
and 16.10).

Inputs: the collect job's own artifact (.mkt/scorecard/collect.json and scores.json, the
scores scripts/scorecard.py computed) and, when the model job ran, the agent_evaluator's
judgement of the accuracy sample (.mkt/control/scorecard.json). Runs with the mkt-control App
token: the demotions go to control-state and the pull request it opens must start the required
checks.

1. Validate the judgement with scorecard.validate_judgement (week pinned, one item per sampled
   output; the notes are checked against the inputs/untrusted/ text of the main checkout, like
   every other verdict). A missing or invalid judgement is recorded as such; the computed
   scores still stand.
2. Compare: for each sampled output, the computed "Accuracy and truth" beside the evaluator's
   score. A difference above 10 points is a mismatch, flagged in the file.
3. Proposals, from the computed totals, each checked by control/ladder.py against the current
   control/trust.yaml: a promotion one level up for every doer the ladder allows (L0 to L1, L1
   to L2), held when a judgement was needed and none is valid, or when the evaluator scored one
   of the agent's sampled outputs more than 10 points below the computed value; a demotion one
   level down for every doer whose total is under 60 (never a control; agent_evaluator must
   hold the demote lane at L3). A total below the evidence floor (scorecard.evidence: coverage
   under 60 percent, or the default profile without Outcome vs target) proposes nothing: the
   promotion is held and the demotion is not written, each with a note.
4. Write each demotion to control/trust.yaml at once, ledger line first
   (trust_apply.write_level_change).
5. File a retirement proposal for every doer the collect job found due (8 active weeks at L0).
6. Write ledger/scorecards/<date>.md: the gate numbers, the L0 clock notes, the computed scores
   (dimensions, n/a, renormalised weights, coverage), the per-output values, the accuracy check,
   the promotions, the demotions written, the retirement proposals, the held proposals, and the
   proposals block (a marker comment and a fenced yaml block) that trust_apply.py reads at the
   merge commit. The evaluator's notes are written as inert code spans (verdict.inert).
7. Open (or update) the pull request from control/scorecard/<date> into main with that one
   file, labelled promotion only when a promotion survived; a rerun without one removes the
   label.

CLI:

    scorecard_publish.py [--collect .mkt/scorecard/collect.json] [--scores .mkt/scorecard/scores.json]
                         [--verdict .mkt/control/scorecard.json] [--out .mkt/scorecard/publish]
                         [--dry-run] [--repo owner/repo]

--dry-run writes the file under --out and sends nothing. Exit 0 published; 1 a judgement was
needed and missing or invalid (the file still went out) or the pull request was refused; 2 an
error.
"""

import json
import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import REPO_ROOT, gh, github, ladder, trust_apply, verdict  # noqa: E402
from control import state_commit as sc  # noqa: E402
import scorecard  # noqa: E402

__all__ = ["WORKFLOW", "decide", "render", "pr_body", "apply_demotions", "publish"]

WORKFLOW = "scorecard"
RETIREMENT_REASON = "8 active weeks at L0 since first wake; filed by the scorecard workflow"
SOURCE = "scripts/scorecard.py"


def _cell(text):
    """Our own text (numbers, ids, check notes) as one table-safe line."""
    return trust_apply.one_line(text, 300).replace("|", "/")


def _quote(text):
    """Model text (the evaluator's notes) as an inert code span."""
    return verdict.inert(text) or "none"


def _rate(v):
    return "n/a" if v is None else "%.1f%%" % (float(v) * 100)


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return "n/a"
    return "%d" % f if f.is_integer() else "%.1f" % f


def gate_lines(collect):
    """The '## Gate numbers' section: the G1 to G3 numbers the weekly scorecard keeps."""
    cc = collect.get("control_check") or {}
    lat = cc.get("latency_hours") or {}
    owner = collect.get("owner") or {}

    def n(key, src=cc):
        v = src.get(key)
        return "n/a" if v is None else str(v)
    return [
        "## Gate numbers", "",
        "From the controls ledger and the control/check statuses (the collect job; CONTRACTS.md 16.5).", "",
        "| number | value |", "| --- | --- |",
        "| control/check heads (claude/ pull requests open now or closed in 7 days) | %s |" % n("prs"),
        "| heads with a failure (state failure) | %s |" % n("failures"),
        "| heads with an error (the check did not run) | %s |" % n("errors"),
        "| pull requests blocked, 7 days | %s |" % n("blocked_7d"),
        "| of those overturned, 7 days | %s |" % n("overturned"),
        "| false-block rate, 7 days | %s |" % _rate(cc.get("false_block_rate")),
        "| pull requests blocked, 28 days | %s |" % n("blocked_28d"),
        "| of those overturned, 28 days | %s |" % n("overturned_28d"),
        "| false-block rate, 28 days | %s |" % _rate(cc.get("false_block_rate_28d")),
        "| control/check SLA met / missed / open (4 hours) | %s / %s / %s |" % (n("sla_met"), n("sla_missed"),
                                                                              n("sla_open")),
        "| latency median / p90 / max, hours | %s / %s / %s |" % (n("median", lat), n("p90", lat), n("max", lat)),
        "| owner SLA misses (24 hours), 7 days / 28 days | %s / %s |" % (n("sla_misses_7d", owner),
                                                                         n("sla_misses_28d", owner)),
    ]


def clock_lines(collect):
    """'## L0 clock notes': awake doers whose first_wake is missing in control/trust.yaml."""
    clock = collect.get("clock") or {}
    if not clock:
        return []
    lines = ["## L0 clock notes", ""]
    for agent in sorted(clock):
        c = clock[agent] or {}
        if c.get("source") == "git":
            lines.append("- %s: no first_wake in `control/trust.yaml`; the clock runs from %s, the commit that woke "
                         "it. Run `scripts/set_first_wake.sh %s %s` on `control-state`." % (
                             agent, c.get("first_wake"), c.get("first_wake"), agent))
        else:
            lines.append("- %s: no first_wake in `control/trust.yaml` and no commit that woke it: the clock is not "
                         "running. Run `scripts/set_first_wake.sh <date> %s`." % (agent, agent))
    return lines + [""]


def _metrics(agent_data, score):
    a = agent_data or {}
    fp = a.get("first_pass") or {}
    return {
        "first_pass_streak": fp.get("streak"),
        "first_pass_streak_days": fp.get("streak_days"),
        "days_at_level": a.get("days_at_level"),
        "unedited_share": a.get("unedited_share_at_level"),
        "t2_merged": a.get("t2_merged_at_level"),
        "forecast_error": ladder.forecast_error((score or {}).get("dimensions")),
        "breaches": a.get("breaches_at_level"),
    }


def _holds(check):
    """{agent: reason} of the promotions the accuracy check holds; "*" holds every one."""
    out = {}
    if check["needed"] and not check["valid"]:
        out["*"] = "no valid evaluator judgement of the accuracy sample"
    for r in check["rows"]:
        if r["judged"] is not None and r["judged"] < r["computed"] - scorecard.MISMATCH_POINTS:
            out.setdefault(r["agent"], "accuracy mismatch on %s: evaluator %s, computed %s" % (
                r["card"], _num(r["judged"]), _num(r["computed"])))
    return out


def decide(collect, scores, check, trust, root=None, ledger_rows=None):
    """The proposals from the computed totals, each checked by the ladder. Returns
    {"promotions", "demotions", "retirements", "dropped"}: promotions and demotions carry agent,
    from, to and their evidence; dropped are notes. check is scorecard.compare(); ledger_rows
    (ladder.parse_ledger of the controls ledger) lets a rerun of the same run see the demotions
    it already wrote."""
    rows = dict((s["agent"], s) for s in (scores or {}).get("scores") or [] if isinstance(s, dict))
    agents = collect.get("agents") or {}
    out = {"promotions": [], "demotions": [], "retirements": [], "dropped": []}
    holds = _holds(check)

    for agent in sorted(agents):
        score = rows.get(agent)
        total = (score or {}).get("total")
        frm = (trust.get(agent) or {}).get("level")
        to = ladder.level_up(frm)
        if to not in ladder.PROMOTION_LEVELS:
            continue
        metrics = _metrics(agents.get(agent), score)
        ok, note = ladder.check_promotion(agent, to, trust, metrics, total, frm=frm, root=root)
        if not ok:
            continue
        sufficient, why = scorecard.evidence(score)
        if not sufficient:
            out["dropped"].append("promotion %s to %s: held, %s" % (agent, to, why))
            continue
        held = holds.get(agent) or holds.get("*")
        if held:
            out["dropped"].append("promotion %s to %s: held, %s" % (agent, to, held))
            continue
        evidence = "first-pass streak %s over %s days, total %s, coverage %s%% (%s)" % (
            _num(metrics["first_pass_streak"]), _num(metrics["first_pass_streak_days"]), _num(total),
            _num(round(100 * float((score or {}).get("coverage") or 0))), SOURCE)
        item = dict(metrics, agent=agent, to=to, score=total, evidence=evidence, check=note)
        item["from"] = frm
        out["promotions"].append(item)

    lane = ladder.control_holds_lane(trust, "agent_evaluator", "demote", root)
    for agent in sorted(agents):
        total = (rows.get(agent) or {}).get("total")
        if total is None or total >= ladder.DEMOTION_SCORE:
            continue
        frm = (trust.get(agent) or {}).get("level")
        to = ladder.level_down(frm)
        reason = "total %s under %d (%s)" % (_num(total), ladder.DEMOTION_SCORE, SOURCE)
        done = trust_apply.recorded_change(ledger_rows, collect.get("now"), "demotion", agent)
        if done:
            out["demotions"].append({"agent": agent, "from": done[0], "to": done[1], "reason": reason,
                                     "check": "recorded earlier in this run"})
            continue
        if to is None:
            continue   # at L0, the floor
        sufficient, why = scorecard.evidence(rows.get(agent))
        if not sufficient:
            out["dropped"].append("demotion %s to %s: not written, total %s with %s" % (agent, to, _num(total), why))
            continue
        if not lane:
            out["dropped"].append("demotion %s: agent_evaluator does not hold the demote lane at L3" % agent)
            continue
        earlier = trust_apply.earlier_change(ledger_rows, collect.get("now"), "demotion", agent, WORKFLOW,
                                             ladder.parse_time(collect.get("since")))
        if earlier:
            out["dropped"].append("demotion %s: already demoted by the scorecard at %s" % (agent, earlier["time"]))
            continue
        ok, note = ladder.check_demotion(agent, to, trust, "score", score=total, root=root)
        if not ok:
            out["dropped"].append("demotion %s to %s: %s" % (agent, to, note))
            continue
        out["demotions"].append({"agent": agent, "from": frm, "to": to, "reason": reason, "check": note})

    for agent in collect.get("retirement_due") or []:
        days = ((agents.get(agent) or {}).get("l0_clock") or {}).get("active_days")
        out["retirements"].append({"agent": agent, "active_days": days, "reason": RETIREMENT_REASON})
    return out


def apply_demotions(demotions, run_time, slug=None):
    """Write each demotion (ledger line first). Returns (written, dropped notes, errors)."""
    written, dropped, errors = [], [], []
    for d in demotions:
        try:
            res = trust_apply.write_level_change(d["agent"], d["from"], d["to"], WORKFLOW, run_time, "demotion",
                                                 d.get("reason") or d.get("check", ""), slug=slug)
        except sc.Refused as e:
            dropped.append("demotion %s: %s" % (d["agent"], e))
            continue
        except (sc.StateError, gh.GhError) as e:
            errors.append("demotion %s: %s" % (d["agent"], e))
            continue
        written.append(dict(d, **{"from": res["from"], "to": res["to"]}))
    return written, dropped, errors


def score_lines(scores):
    """'## Scores' and '## Per-output values': the computed scores, n/a and weights."""
    rows = (scores or {}).get("scores") or []
    lines = ["## Scores", "",
             "Computed by `%s` (CONTRACTS.md 16.10). Each dimension is 0 to 100 or n/a (no data this week). "
             "The total is the weighted mean of the dimensions with a value, the profile's weights renormalised "
             "over them; coverage is the share of the profile's weight that had a value. A doer's total below "
             "%d%% coverage, or a default-profile total without Outcome vs target, is marked %s: it proposes no "
             "promotion and writes no demotion." % (SOURCE, int(round(scorecard.MIN_COVERAGE * 100)),
                                                   scorecard.INSUFFICIENT), ""]
    controls = [r for r in rows if r.get("profile") == "control"]
    lines.append("Controls scored this week: %d of %d. Outputs of the week: %d." % (
        sum(1 for r in controls if r.get("total") is not None), len(controls), len((scores or {}).get("outputs") or [])))
    lines.append("")
    if not rows:
        lines.append("No agent was scored.")
    else:
        lines += ["| agent | profile | total | coverage | dimensions (value, renormalised weight) |",
                  "| --- | --- | --- | --- | --- |"]
        for r in sorted(rows, key=lambda x: (x.get("profile") == "control", x["agent"])):
            used = r.get("used_weights") or {}
            dims = "; ".join("%s %s%s" % (k, _num(v), "" if v is None else " (w %s)" % _num(used.get(k)))
                             for k, v in (r.get("dimensions") or {}).items())
            total = _num(r.get("total"))
            if r.get("total") is not None and r.get("profile") != "control" and not scorecard.evidence(r)[0]:
                total += " (%s)" % scorecard.INSUFFICIENT
            lines.append("| %s | %s | %s | %s%% | %s |" % (r["agent"], r["profile"], total,
                                                           _num(round(100 * float(r.get("coverage") or 0))),
                                                           _cell(dims)))
    for n in (scores or {}).get("notes") or []:
        lines.append("")
        lines.append("Note: %s." % _cell(n))
    outputs = (scores or {}).get("outputs") or []
    if outputs:
        names = [scorecard.OUTCOME, scorecard.EXPERIMENT, scorecard.ACCURACY, scorecard.FORECAST, scorecard.COST,
                 scorecard.HANDOFF]
        lines += ["", "## Per-output values", "",
                  "| card | agent | pull requests | %s |" % " | ".join(names),
                  "| --- | --- | --- | %s |" % " | ".join("---" for _n in names)]
        for o in outputs:
            vals = o.get("values") or {}
            lines.append("| %s | %s | %s | %s |" % (o["card"], o["agent"],
                                                    ", ".join("#%d" % p for p in o.get("prs") or []) or "none",
                                                    " | ".join(_num(vals.get(n)) for n in names)))
    return lines


def accuracy_lines(check, judge_errors):
    """'## Accuracy check': the computed value beside the evaluator's judgement per sampled output."""
    lines = ["## Accuracy check", "",
             "agent_evaluator judged Accuracy and truth on the first ceil(n/10) outputs of the week ordered by "
             "sha256 of main_sha:card. A difference above %d points is a mismatch." % scorecard.MISMATCH_POINTS, ""]
    if not check["needed"]:
        return lines + ["No output this week, so no sample and no judgement."]
    if not check["valid"]:
        lines += ["No valid judgement this week (rule `no-verdict`, %d validation error(s)): the computed scores "
                  "stand and every promotion is held." % len(judge_errors), ""]
    lines += ["Matched: %d of %d sampled outputs. Mismatches: %s." % (
        check["matched"], check["sampled"], ", ".join(check["mismatches"]) or "none"), "",
        "| card | agent | computed | evaluator | difference | result | evaluator note |",
        "| --- | --- | --- | --- | --- | --- | --- |"]
    for r in check["rows"]:
        result = "not judged" if r["judged"] is None else ("mismatch" if r["mismatch"] else "match")
        lines.append("| %s | %s | %s | %s | %s | %s | %s |" % (
            r["card"], r["agent"], _num(r["computed"]), _num(r["judged"]), _num(r["difference"]), result,
            _quote(r.get("note")) if r["judged"] is not None else "none"))
    return lines


def render(collect, scores, check, decided, demotions_written, judge_errors=()):
    """The text of ledger/scorecards/<date>.md."""
    week, date = collect["week"], collect["date"]
    lines = ["# Scorecard %s" % week, "",
             "Written by the `scorecard` workflow on %s from the scores `%s` computed and the evidence the "
             "collect job gathered for %s to %s (UTC); agent_evaluator's check of the accuracy sample is below."
             % (date, SOURCE, collect.get("since", "?"), collect.get("now", "?")),
             "",
             "Merge this pull request to confirm the promotions and retirement proposals below; the `trust` "
             "workflow then writes each promotion to `control/trust.yaml`. To decline one, delete its item from "
             "the proposals block before you merge, or close the pull request. Demotions are already written.",
             ""] + gate_lines(collect) + [""] + clock_lines(collect) + score_lines(scores) + [""] + \
        accuracy_lines(check, judge_errors)
    lines += ["", "## Promotions to confirm", ""]
    if decided["promotions"]:
        for p in decided["promotions"]:
            lines.append("- %s %s to %s: %s. Check: %s." % (p["agent"], p["from"], p["to"], _cell(p.get("evidence")),
                                                          _cell(p["check"])))
    else:
        lines.append("None.")
    lines += ["", "## Demotions written", ""]
    if demotions_written:
        for d in demotions_written:
            lines.append("- %s %s to %s: %s" % (d["agent"], d["from"], d["to"], _cell(d.get("reason") or d.get("check"))))
    else:
        lines.append("None.")
    lines += ["", "## Retirement proposals", ""]
    if decided["retirements"]:
        for r in decided["retirements"]:
            lines.append("- %s: %s active days at L0. %s" % (r["agent"], r["active_days"], _cell(r["reason"])))
    else:
        lines.append("None.")
    lines += ["", "## Held and dropped proposals", ""]
    if decided["dropped"]:
        lines += ["- " + _cell(n) for n in decided["dropped"]]
    else:
        lines.append("None.")
    block = trust_apply.render_proposals(
        week,
        [dict(p, evidence=trust_apply.one_line(p.get("evidence"), 300)) for p in decided["promotions"]],
        [dict(r, reason=trust_apply.one_line(r.get("reason"), 300)) for r in decided["retirements"]],
        [dict(d, reason=trust_apply.one_line(d.get("reason") or d.get("check"), 300)) for d in demotions_written])
    lines += ["", "## Proposals block", "", block.rstrip("\n")]
    return "\n".join(lines) + "\n"


def pr_body(collect, scores, check, decided, demotions_written):
    path = "ledger/scorecards/%s.md" % collect["date"]
    scored = sum(1 for r in (scores or {}).get("scores") or [] if r.get("total") is not None)
    parts = ["Friday scorecard for %s: `%s`." % (collect["week"], path), "",
             "- %d agent(s) scored by `%s`, %d of %d controls" % (
                 scored, SOURCE, (scores or {}).get("controls_scored", 0), (scores or {}).get("controls", 0)),
             "- accuracy sample: %d of %d matched%s" % (check["matched"], check["sampled"],
                                                        "" if check["valid"] else " (no valid judgement)"),
             "- %d promotion(s) to confirm by merging; `trust.yml` writes them" % len(decided["promotions"]),
             "- %d demotion(s) already written to `control/trust.yaml`" % len(demotions_written),
             "- %d retirement proposal(s)" % len(decided["retirements"]),
             "- %d proposal(s) held or dropped" % len(decided["dropped"])]
    return "\n".join(parts) + "\n"


def _load_scores(path, collect):
    with open(path, encoding="utf-8") as f:
        scores = json.load(f)
    if not isinstance(scores, dict) or scores.get("version") != scorecard.VERSION or \
            scores.get("week") != collect["week"] or not isinstance(scores.get("scores"), list) or \
            not isinstance(scores.get("sample"), list):
        raise ValueError("scores.json is not a version 1 scores file for %s" % collect["week"])
    return scores


def publish(collect_path, verdict_path, out_dir, dry_run=False, slug=None, root=None, scores_path=None,
            untrusted_dir=None):
    """Returns (exit code, summary dict). untrusted_dir: the inputs/untrusted/ folder whose text
    the notes may not quote (default: the one in root, the main checkout)."""
    with open(collect_path, encoding="utf-8") as f:
        collect = json.load(f)
    if not isinstance(collect, dict) or collect.get("version") != 1 or \
            not re.match(r"^\d{4}-w\d{2}\Z", str(collect.get("week"))) or \
            not re.match(r"^\d{4}-\d{2}-\d{2}\Z", str(collect.get("date"))):
        raise ValueError("collect.json is not a version 1 collect file")
    scores = _load_scores(scores_path or os.path.join(os.path.dirname(collect_path), "scores.json"), collect)
    # The evaluator's Read can open inputs/untrusted/ on main, so its notes are checked against
    # that text like every other verdict (CONTRACTS.md 16.4).
    corpus = verdict.untrusted_from_dir(untrusted_dir or os.path.join(root or REPO_ROOT, "inputs", "untrusted"))
    ok, errors, judgement = scorecard.validate_judgement_file(verdict_path or "", scores, root=root,
                                                              untrusted=corpus)
    check = scorecard.compare(scores, judgement)
    no_verdict = check["needed"] and not check["valid"]
    trust_text, _sha = sc.read(sc.TRUST_PATH, slug=slug)
    if trust_text is None:
        raise sc.Missing("control/trust.yaml does not exist on control-state")
    trust = ladder.parse_trust(trust_text)
    ledger_text, _sha = sc.read(sc.LEDGERS["controls"], slug=slug)
    decided = decide(collect, scores, check, trust, root, ladder.parse_ledger(ledger_text or ""))
    summary = {"week": collect["week"], "date": collect["date"], "no_verdict": no_verdict,
               "verdict_errors": (errors if check["needed"] else [])[:20],
               "accuracy": {"sampled": check["sampled"], "judged": check["judged"], "matched": check["matched"],
                            "mismatches": check["mismatches"]},
               "controls_scored": scores.get("controls_scored"),
               "promotions": [p["agent"] for p in decided["promotions"]],
               "retirements": [r["agent"] for r in decided["retirements"]], "dropped": list(decided["dropped"]),
               "demotions": [], "errors": [], "pr": None}
    if dry_run:
        written = [dict(d) for d in decided["demotions"]]
    else:
        written, dropped, errs = apply_demotions(decided["demotions"], collect["now"], slug)
        decided["dropped"] += dropped
        summary["dropped"] += dropped
        summary["errors"] += errs
    summary["demotions"] = ["%s %s->%s" % (d["agent"], d["from"], d["to"]) for d in written]
    text = render(collect, scores, check, decided, written, errors if no_verdict else ())
    body = pr_body(collect, scores, check, decided, written)
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "%s.md" % collect["date"]), "w", encoding="utf-8") as f:
        f.write(text)
    if not dry_run:
        labels = ["promotion"] if decided["promotions"] else []
        res = github.open_pr_with_file("control/scorecard/%s" % collect["date"],
                                       "ledger/scorecards/%s.md" % collect["date"], text,
                                       "Scorecard %s" % collect["week"], body, labels, slug=slug,
                                       message="scorecard: ledger/scorecards/%s.md" % collect["date"])
        summary["pr"] = res.get("number")
        if not labels and not res.get("created") and isinstance(res.get("number"), int):
            github.remove_label(res["number"], "promotion", slug)
    code = 2 if summary["errors"] else (1 if no_verdict else 0)
    return code, summary


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="scorecard_publish.py", description="Publish the Friday scorecard.")
    ap.add_argument("--collect", default=".mkt/scorecard/collect.json")
    ap.add_argument("--scores", default=None, help="scores.json (default: beside --collect)")
    ap.add_argument("--verdict", default=".mkt/control/scorecard.json")
    ap.add_argument("--out", default=".mkt/scorecard/publish")
    ap.add_argument("--untrusted-dir", default=None,
                    help="inputs/untrusted/ of the main checkout (default: this checkout's)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--repo", default=None)
    args = ap.parse_args(argv)
    try:
        code, summary = publish(args.collect, args.verdict, args.out, args.dry_run, args.repo,
                                scores_path=args.scores, untrusted_dir=args.untrusted_dir)
    except github.Refused as e:
        sys.stderr.write("scorecard_publish.py: refused: %s\n" % e)
        return 1
    except (OSError, ValueError, sc.StateError, gh.GhError, ladder.TrustError, trust_apply.Refused) as e:
        sys.stderr.write("scorecard_publish.py: error: %s\n" % e)
        return 2
    sys.stdout.write(json.dumps(summary, indent=2) + "\n")
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write("scorecard %s: pull request %s, promotions %s, demotions %s, retirements %s, held or dropped "
                        "%d, accuracy sample %d of %d matched%s\n"
                        % (summary["week"], summary["pr"], summary["promotions"] or "none",
                           summary["demotions"] or "none", summary["retirements"] or "none",
                           len(summary["dropped"]), summary["accuracy"]["matched"], summary["accuracy"]["sampled"],
                           ", no valid judgement" if summary["no_verdict"] else ""))
        except OSError:
            pass
    return code


if __name__ == "__main__":
    sys.exit(main())
