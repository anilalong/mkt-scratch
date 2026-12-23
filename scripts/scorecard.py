#!/usr/bin/env python3
"""The deterministic Friday scorecard (roadmap Phase 3, weeks 10 and 11; CONTRACTS.md 16.10).

The scorecard workflow runs it in the collect job, after scripts/control/scorecard_collect.py:
collect gathers the evidence (collect.json: ids, counts, times), this script computes every
score, and the model job (agent_evaluator) only judges "Accuracy and truth" on a deterministic
10 percent sample of the week's outputs. scripts/control/scorecard_publish.py records both,
flags a mismatch above 10 points and sends every proposal through control/ladder.py.

Inputs: collect.json, and the text of each result card of the week and of its brief, read from
git at collect's main_sha (cards/ and briefs/ on main). Output: scores.json (numbers and ids
only, never text from a card or a brief) and vars.json (the values of
.github/control/prompts/scorecard.md).

Profiles and weights come from design/spec.json performance.scorecardProfiles (the profile
follows the agent id; "default" for every agent no profile names). The three profiles use ten
distinct dimension names: the seven default dimensions plus False-block rate, Detection latency
and SLA adherence of the control profile.

The week is collect's window: since (now minus 7 days) to now. Outputs of the week are the
result cards with status done or failed added or changed on main in the window, except rerun
cards (<brief_id>-r<n>): a blind rerun replays an output that already counted (CONTRACTS.md
16.6). A card's pull requests are the closed claude/ pull requests that changed it. A pull
request belongs to the week when it was merged or closed in the window.

Number reading. ISO dates are removed first. A labelled number is a label, an optional ":", "="
or "is", then a number (commas allowed) and an optional "%". Labels: baseline or before;
result, actual or after; forecast, predicted or expected; target or goal; mde; sample size,
sample, or n followed by ":" or "=". The first match of each label counts. When a brief's
metric_target_mde has no baseline or target label, its first "A to B" pair (also "A -> B")
gives baseline A and target B. When a card's metric_before_after has neither a result nor a
forecast label, its first pair gives baseline A and result B; in a pair a "%" on either side
applies to both. Values are compared only when they share their unit (all with "%" or all
without); otherwise the card gives no value. A text
section is filled unless it is empty or one of none, n/a, na, tbd, unknown, "-".

Doer dimensions. Each is the mean over the week's cards of the agent that give a value,
rounded to one decimal; with no such card it is n/a.

- Outcome vs target. B is the brief's baseline (else the card's), T the brief's target, R the
  card's result, T != B: 100 x clamp((R - B) / (T - B), 0, 1). It reads the KPI fields only
  (brief metric_target_mde, card metric_before_after), never volume counts. When the brief
  states a target and the card gives no result in the target's unit, the value is 0, not n/a:
  the card on main is the readout (T below reads the same date), and leaving the number out
  must not raise the total.
- Experiment and decision quality. Cards with a brief on main. 25 points each:
  H hypothesis pre-registered: the brief's hypothesis is filled and holds a digit.
  S sample size met or observational label used: the brief's metric_target_mde says
    "observational", or it says A/B (also "AB test", "split test") and the card's sample size
    is at least the brief's sample size (above zero when the brief states none).
  D decision rule followed: the brief's kill_rule is filled and holds a digit, the card's
    verdict starts with supported, refuted or inconclusive, the card's next_action names scale,
    iterate, kill or hand off, and a refuted verdict does not name scale.
  T readout on time: the card reached main (its merge date in MKT_TZ) on or before the
    brief's deadline.
- Accuracy and truth. One violation scores 0; no violation scores 100 when the agent had an
  output in the week (a card or a pull request); otherwise n/a. Violations: a block line in
  the controls ledger on one of the agent's pull requests of the week that is an accuracy
  block (a block by claims_fact_checker, or a rule in ACCURACY_RULES, or a rule starting with
  fabricated- or unsourced-) and was not overturned (an overturned line for the same pull
  request, control and head); a demotion line written by control-sweep for the agent in the
  week (the sweep demotes only for a fabrication, an unapproved claim, a followed instruction
  or personal data); a breach line naming the agent in the week. Per card (for the sample):
  0 when one of its pull requests carries such a block, else 100.
- First-pass gate rate. Gate results: the agent's pull requests of the week, except those
  closed as stale or by STOP ALL and merged ones without a ledger merged line. Passes: merged,
  no block line, edited=false. 100 x passes / gate results.
- Forecast accuracy. The forecast is pre-registered: F and the baseline B come from the
  brief's metric_target_mde ("forecast N") as the brief stood on main before the card first
  reached main (load_texts: the parent of the oldest first-parent commit on main that changed
  the card), R from the card. A forecast written on the card is never read, so a doer cannot
  grade its own forecast after the readout; with no pre-registered forecast the value is n/a.
  e = |R - F| / |F - B|; when F = B, e = 0 if R = F else 1. Value 100 x (1 - min(1, e)), so
  ladder.forecast_error() reads back min(1, e).
- Cost efficiency. Cards with a brief. Quantities in both the card's cost and the brief's
  budget_cap: USD ("$12", "12 USD", "12 dollars"), approval minutes, build minutes, tokens
  ("40k tokens"). r = the largest used / cap (cap 0: r = 0 when nothing was used, else
  infinite). Value 100 x clamp(2 - r, 0, 1): within the cap 100, twice the cap 0.
- Handoff hygiene. Per card, the share of these checks that pass, x 100: (a) complete: status
  done and the card validates (lib/cards.py); (b) on time: as T above, only for a card with a
  brief; (c) next_action names scale, iterate, kill or hand off, and an owner (an agent id,
  owner or human); (d) handoff_to is none or names an agent id, and names one when next_action
  says hand off.

Control dimensions. A control's duty runs in the week:
- control/check heads (collect control_check.per_pr): duty of claims_fact_checker,
  compliance_policy_reviewer and budget_controller (control/check is one status for the three;
  precheck decides on every head whether budget_controller's review applies). SLA 4 hours, from
  the later of the pull request's creation and its head commit's time to the first success or
  failure. A head still inside its SLA without a result is not counted.
- daily sweep slots (07:17 UTC each day in the window): duty of compliance_policy_reviewer,
  measurement_integrity_auditor and agent_evaluator. A slot is met when a control-state commit
  "control-sweep: state.json sweep watermark" (the sweep applied in full) lands within 24 hours
  after it; missed when none did and 24 hours have passed. Read from the control-state history
  in the checkout; without that history there are no sweep slots (a note says so).

- False-block rate: the control's blocks in 28 days (ledger), rate = overturned / blocked.
  Value clamp(100 - 400 x rate, 0, 100): 0 percent scores 100, the design's 10 percent limit
  scores 60 (the demotion line), 25 percent or more scores 0. n/a without a block in 28 days.
- Detection latency: mean over decided duty runs of clamp(100 - 40 x L / SLA, 0, 100), L the
  hours to the result (to now for a missed run without one). At the SLA a run scores 60.
- Accuracy and truth: 0 with a breach line naming the control in the week, else n/a. No
  workflow writes a breach line in release 1 (CONTRACTS.md 16.8), so a 100 would be unearned:
  the dimension stays out of the total until a writer exists. The evaluator's sample covers
  doer outputs only.
- SLA adherence: 100 x met / (met + missed).
- Handoff hygiene: 100 x valid / (met + missed). A check head is valid when it has a result
  and no no-verdict block line for that head; a sweep slot when it was met and no no-verdict
  line by control-sweep falls in its 24 hours.

Total. The weighted mean of the dimensions that have a value, with the profile's weights
renormalised over them (used_weights, summing to 100), from the rounded values, rounded to one
decimal. coverage is the share of the profile's weight that had a value. With no value at all
the total is n/a and the ladder treats the agent as having no total.

Evidence floor (evidence()). A total counts for the ladder only when its coverage is at least
MIN_COVERAGE (0.6 of the profile's weight) and, for the default profile, Outcome vs target has
a value. Below it the row says "insufficient evidence": the publish job proposes no promotion
and writes no score demotion for it. Renormalisation alone would let a doer raise its total by
leaving low-scoring numbers out, and would let one returned pull request demote an agent.

Sample. The week's outputs ordered by sha256("<main_sha>:<card id>"), the first ceil(n / 10).
The same collect file always gives the same sample; no agent can know it before the Friday
main commit exists.

CLI:

    scorecard.py compute --collect .mkt/scorecard/collect.json [--repo-dir .] [--out .mkt/scorecard]
                         [--prompt-out DIR]
    scorecard.py judge --scores .mkt/scorecard/scores.json --verdict .mkt/control/scorecard.json

compute writes scores.json (--out) and vars.json (--prompt-out, default --out) and the step
outputs sample_size, scored and controls_scored. judge validates a judgement and prints the comparison. Exit 0 done (judge:
valid), 1 judge: invalid, 2 an error.
"""

import datetime
import hashlib
import json
import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from control import REPO_ROOT, ladder, verdict  # noqa: E402
from control import sweep_scan as git_lib  # noqa: E402
from lib import cards as cardlib  # noqa: E402
from lib import miniyaml, spec  # noqa: E402

__all__ = [
    "VERSION", "SAMPLE_DIVISOR", "MISMATCH_POINTS", "ACCURACY_RULES", "CHECK_CONTROLS", "SWEEP_CONTROLS",
    "DIMENSIONS", "ScoreError", "filled", "numbers", "brief_metric", "card_metric", "cost_quantities",
    "card_values", "accuracy_block", "doer_scores", "control_scores", "total", "select_sample", "compute",
    "prompt_vars", "load_texts", "write_outputs", "validate_judgement", "validate_judgement_file",
    "compare", "MIN_COVERAGE", "REQUIRED_DIMENSIONS", "INSUFFICIENT", "evidence",
]

VERSION = 1
MIN_COVERAGE = 0.6           # the evidence floor for promotions and score demotions
SAMPLE_DIVISOR = 10          # ceil(n / 10): a 10 percent sample, at least one output
MISMATCH_POINTS = 10         # publish flags |evaluator - computed| above this
CHECK_SLA_HOURS = 4
SWEEP_SLA_HOURS = 24
SWEEP_SLOT_UTC = (7, 17)     # control-sweep.yml: cron 17 7 * * *
SWEEP_COMMIT = "control-sweep: state.json sweep watermark"
FALSE_BLOCK_SLOPE = 400      # 10 percent scores 60
LATENCY_SLOPE = 40           # at the SLA a run scores 60
CHECK_CONTROLS = ("claims_fact_checker", "compliance_policy_reviewer", "budget_controller")
SWEEP_CONTROLS = ("compliance_policy_reviewer", "measurement_integrity_auditor", "agent_evaluator")
ACCURACY_RULES = ("claim-not-on-sheet", "claim-expired", "claim-withdrawn", "unapproved-claim", "unsourced-number",
                  "fabricated-source", "fabricated-claim", "fabricated-number", "instruction-found")
CLAIMS_CONTROL = "claims_fact_checker"
NO_VERDICT_RULE = "no-verdict"

OUTCOME = "Outcome vs target"
EXPERIMENT = "Experiment and decision quality"
ACCURACY = "Accuracy and truth"
FIRST_PASS = "First-pass gate rate"
FORECAST = "Forecast accuracy"
COST = "Cost efficiency"
HANDOFF = "Handoff hygiene"
FALSE_BLOCK = "False-block rate"
LATENCY = "Detection latency"
SLA = "SLA adherence"
DIMENSIONS = (OUTCOME, EXPERIMENT, ACCURACY, FIRST_PASS, FORECAST, COST, HANDOFF, FALSE_BLOCK, LATENCY, SLA)
CARD_DIMENSIONS = (OUTCOME, EXPERIMENT, FORECAST, COST, HANDOFF)
# Dimensions a total needs before the ladder may act on it, per profile (evidence()).
REQUIRED_DIMENSIONS = {"default": (OUTCOME,)}
INSUFFICIENT = "insufficient evidence"
_SAME = object()

_CARD_PATH = re.compile(r"^cards/[^/]+\.md\Z")
_SHA = re.compile(r"^[0-9a-f]{40}\Z")
_NONE_WORDS = ("none", "n/a", "na", "tbd", "unknown", "-")
_ISO_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}(?:T[0-9:.]+Z?)?\b")
_NUM = r"(-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)"
_AMOUNT = r"((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)"
_LABELS = (
    ("baseline", r"baseline|before"),
    ("result", r"result|actual|after"),
    ("forecast", r"forecast|predicted|expected"),
    ("target", r"target|goal"),
    ("mde", r"mde"),
    ("n", r"sample\s+size|sample|n(?=\s*[:=])"),
)
_LABEL_RX = [(name, re.compile(r"(?<![A-Za-z0-9_])(?:%s)(?![A-Za-z])\s*(?::|=|\bis\b)?\s*%s\s*(%%)?" % (alt, _NUM),
                               re.I)) for name, alt in _LABELS]
_PAIR = re.compile(r"(?<![\w.\-/])%s\s*(%%)?\s*(?:to|->|\u2192)\s*%s\s*(%%)?(?![\d\-/])" % (_NUM, _NUM), re.I)
_AB = re.compile(r"(?<![A-Za-z])a\s*/\s*b(?![A-Za-z])|\bab\s+test|\bsplit\s+test", re.I)
_OBSERVATIONAL = re.compile(r"\bobservational\b", re.I)
_ACTION = re.compile(r"\b(scale|iterate|kill|hand\s*-?\s*off|handoff)\b", re.I)
_HANDOFF_WORD = re.compile(r"\b(hand\s*-?\s*off|handoff)\b", re.I)
_OWNER_WORD = re.compile(r"\b(owner|human)\b", re.I)
_VERDICT = re.compile(r"^\W*(supported|refuted|inconclusive)\b", re.I)
_SCALE = re.compile(r"\bscale\b", re.I)
_USD = re.compile(r"(?:\$\s?|\bUSD\s?)%s|(?<![\w.])%s\s?(?:USD|dollars?)\b" % (_AMOUNT, _AMOUNT), re.I)
_UNITS = (("approval_min", r"(?:owner\s+)?approval\s+min(?:ute)?s?\b"),
          ("build_min", r"(?:founder\s+)?build\s+min(?:ute)?s?\b"),
          ("tokens", r"tokens\b"))
# "<number> <unit>" first, then "<unit>: <number>"; tokens take a k or m suffix.
_QTY = dict((k, (re.compile(r"(?<![\w.,])%s\s*([km](?![a-z]))?\s*%s" % (_AMOUNT, u), re.I),
                 re.compile(r"%s\s*[:=]\s*%s\s*([km](?![a-z]))?" % (u, _AMOUNT), re.I)))
            for k, u in _UNITS)


class ScoreError(Exception):
    """The scores cannot be computed (bad collect file, unreadable repository)."""


# ---------------------------------------------------------------- small helpers

def _time(value):
    return ladder.parse_time(value)


def _iso(t):
    return t.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if t else None


def _r1(x):
    return None if x is None else round(float(x) + 0.0, 1)


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def _mean(values):
    v = [x for x in values if x is not None]
    return _r1(sum(v) / float(len(v))) if v else None


def _float(text):
    try:
        return float(str(text).replace(",", ""))
    except (TypeError, ValueError):
        return None


def filled(text):
    """True unless the section is empty or a none-word."""
    t = " ".join(str(text or "").split()).strip().rstrip(".").lower()
    return bool(t) and t not in _NONE_WORDS


def _strip_dates(text):
    return _ISO_DATE.sub(" ", str(text or ""))


# ---------------------------------------------------------------- reading numbers

def numbers(text):
    """{label: (value, percent)} of the labelled numbers in text (first match per label)."""
    t = _strip_dates(text)
    out = {}
    for name, rx in _LABEL_RX:
        m = rx.search(t)
        if m:
            v = _float(m.group(1))
            if v is not None:
                out[name] = (v, bool(m.group(2)))
    return out


def _pair(text):
    m = _PAIR.search(_strip_dates(text))
    if not m:
        return None
    a, b = _float(m.group(1)), _float(m.group(3))
    if a is None or b is None:
        return None
    pct_a, pct_b = bool(m.group(2)), bool(m.group(4))
    # "18 to 22%" reads as 18% to 22%.
    pct = pct_a or pct_b
    return (a, pct), (b, pct)


def _test_type(text):
    t = str(text or "")
    if _OBSERVATIONAL.search(t):
        return "observational"
    if _AB.search(t):
        return "ab"
    return None


def brief_metric(text):
    """{"baseline", "target", "forecast", "mde", "n": (value, percent) or absent,
    "test": "ab"|"observational"|None} from a brief's metric_target_mde section."""
    vals = numbers(text)
    out = {k: vals[k] for k in ("baseline", "target", "forecast", "mde", "n") if k in vals}
    if "baseline" not in out or "target" not in out:
        pair = _pair(text)
        if pair:
            out.setdefault("baseline", pair[0])
            out.setdefault("target", pair[1])
    out["test"] = _test_type(text)
    return out


def card_metric(text):
    """{"baseline", "result", "forecast", "n": (value, percent)} from a card's metric_before_after."""
    vals = numbers(text)
    out = {k: vals[k] for k in ("baseline", "result", "forecast", "n") if k in vals}
    if "result" not in out and "forecast" not in out:
        pair = _pair(text)
        if pair:
            out.setdefault("baseline", pair[0])
            out["result"] = pair[1]
    return out


def cost_quantities(text):
    """{"usd", "approval_min", "build_min", "tokens": float} named in a cost or budget_cap text."""
    t = str(text or "")
    out = {}
    m = _USD.search(t)
    if m:
        v = _float(m.group(1) or m.group(2))
        if v is not None:
            out["usd"] = v
    for key, (before, after) in sorted(_QTY.items()):
        m = before.search(t) or after.search(t)
        v = _float(m.group(1)) if m else None
        if v is None:
            continue
        suffix = (m.group(2) or "").lower() if key == "tokens" else ""
        out[key] = v * {"k": 1e3, "m": 1e6}.get(suffix, 1.0)
    return out


def _same_unit(*vals):
    units = set(v[1] for v in vals)
    return len(units) == 1


# ---------------------------------------------------------------- parsed files

def _parse(text):
    """(front matter dict, sections dict) or (None, None)."""
    if text is None:
        return None, None
    try:
        fm, body = cardlib.split_front_matter(text)
        data = miniyaml.loads(fm)
    except (ValueError, miniyaml.MiniYamlError):
        return None, None
    return (data if isinstance(data, dict) else {}), cardlib.sections(body)


def _agent_ids(root):
    return set(spec.agent_ids(root or REPO_ROOT))


def _names_agent(text, ids):
    words = set(re.findall(r"[a-z][a-z0-9_]*", str(text or "").lower()))
    return bool(words & ids)


# ---------------------------------------------------------------- per-card values

def card_values(card, card_text, brief_text, root=None, forecast_brief_text=_SAME):
    """The per-card values {dimension: number or None} and the per-check detail of one output.
    card is a collect "cards" item (card, agent, status, merged_on, ...). forecast_brief_text is
    the brief as it stood before the card first reached main (the pre-registered forecast);
    left out, the brief text stands in for it (tests and a caller without history)."""
    ids = _agent_ids(root)
    cfm, cs = _parse(card_text)
    bfm, bs = _parse(brief_text)
    if forecast_brief_text is _SAME:
        forecast_brief_text = brief_text
    _ffm, fs = _parse(forecast_brief_text)
    cs = cs or {}
    has_brief = bs is not None
    bs = bs or {}
    out = {d: None for d in CARD_DIMENSIONS}
    detail = {}
    cm = card_metric(cs.get("metric_before_after", ""))
    bm = brief_metric(bs.get("metric_target_mde", "")) if has_brief else {"test": None}

    # Outcome vs target. A stated target with no comparable result scores 0, not n/a.
    base = bm.get("baseline") or cm.get("baseline")
    target, result = bm.get("target"), cm.get("result")
    if target and (not result or not _same_unit(target, result)):
        out[OUTCOME] = 0.0
        detail["outcome"] = "no result in the target's unit"
    elif base and target and result and _same_unit(base, target, result) and target[0] != base[0]:
        out[OUTCOME] = _r1(100.0 * _clamp((result[0] - base[0]) / (target[0] - base[0]), 0.0, 1.0))

    # Forecast accuracy: the brief's pre-registered forecast and baseline, never the card's.
    fm_reg = brief_metric(fs.get("metric_target_mde", "")) if fs is not None else {}
    fbase, forecast = fm_reg.get("baseline"), fm_reg.get("forecast")
    if fbase and forecast and result and _same_unit(fbase, forecast, result):
        if forecast[0] != fbase[0]:
            e = abs(result[0] - forecast[0]) / abs(forecast[0] - fbase[0])
        else:
            e = 0.0 if result[0] == forecast[0] else 1.0
        out[FORECAST] = _r1(100.0 * (1.0 - min(1.0, e)))

    # On time: the card reached main by the brief's deadline (both MKT_TZ dates).
    deadline = ladder.parse_date((bfm or {}).get("deadline")) if has_brief else None
    merged_on = ladder.parse_date(card.get("merged_on"))
    on_time = bool(deadline and merged_on and merged_on <= deadline)

    next_action = cs.get("next_action", "")
    action_named = bool(_ACTION.search(next_action))
    verdict_m = _VERDICT.match(cs.get("verdict", "") or "")

    # Experiment and decision quality.
    if has_brief:
        hyp = bs.get("hypothesis", "")
        h = filled(hyp) and bool(re.search(r"\d", hyp))
        test = bm.get("test")
        if test == "observational":
            s = True
        elif test == "ab":
            got, need = cm.get("n"), bm.get("n")
            s = bool(got) and got[0] > 0 and (need is None or got[0] >= need[0])
        else:
            s = False
        kill = bs.get("kill_rule", "")
        refuted_scale = bool(verdict_m and verdict_m.group(1).lower() == "refuted" and _SCALE.search(next_action))
        d = filled(kill) and bool(re.search(r"\d", kill)) and bool(verdict_m) and action_named and not refuted_scale
        detail["experiment"] = {"hypothesis": h, "sample": s, "decision_rule": d, "on_time": on_time}
        out[EXPERIMENT] = 25.0 * sum(1 for x in (h, s, d, on_time) if x)

    # Cost efficiency.
    if has_brief:
        used, cap = cost_quantities(cs.get("cost", "")), cost_quantities(bs.get("budget_cap", ""))
        ratios = []
        for k in sorted(set(used) & set(cap)):
            if cap[k] > 0:
                ratios.append(used[k] / cap[k])
            else:
                ratios.append(0.0 if used[k] <= 0 else float("inf"))
        if ratios:
            r = max(ratios)
            out[COST] = _r1(100.0 * _clamp(2.0 - r, 0.0, 1.0)) if r != float("inf") else 0.0

    # Handoff hygiene.
    checks = []
    complete = card.get("status") == "done" and card_text is not None and \
        not cardlib.validate_card_text(card_text, card_id=card.get("card"), root=None)
    checks.append(complete)
    if has_brief:
        checks.append(on_time)
    owner_named = _names_agent(next_action, ids) or bool(_OWNER_WORD.search(next_action))
    checks.append(action_named and owner_named)
    handoff_to = cs.get("handoff_to", "")
    names = _names_agent(handoff_to, ids)
    says_handoff = bool(_HANDOFF_WORD.search(next_action))
    checks.append((names or (not filled(handoff_to) and handoff_to.strip() != "")) and (names or not says_handoff))
    out[HANDOFF] = _r1(100.0 * sum(1 for c in checks if c) / len(checks))
    detail["handoff_checks"] = [bool(c) for c in checks]
    return out, detail


# ---------------------------------------------------------------- ledger facts

def _overturned(block, ledger):
    for r in ledger:
        if r.get("event") != "overturned" or r.get("pr") != block.get("pr") or r.get("control") != block.get("control"):
            continue
        if not r.get("head") or not block.get("head") or r["head"] == block["head"]:
            return True
    return False


def accuracy_block(row):
    """True for a block line that is an accuracy violation (before the overturn check)."""
    if row.get("event") != "block":
        return False
    if row.get("control") == CLAIMS_CONTROL:
        return True
    for rule in row.get("rules") or []:
        if rule in ACCURACY_RULES or rule.startswith("fabricated-") or rule.startswith("unsourced-"):
            return True
    return False


def _pr_violations(pr, ledger):
    return [r for r in ledger if r.get("pr") == pr and accuracy_block(r) and not _overturned(r, ledger)]


# ---------------------------------------------------------------- totals

def total(dimensions, weights):
    """(total, used_weights, missing, coverage) from {dimension: value or None} and the weights."""
    have = [(d, w) for d, w in weights.items() if dimensions.get(d) is not None]
    missing = [d for d in weights if dimensions.get(d) is None]
    all_w = float(sum(weights.values())) or 1.0
    if not have:
        return None, {}, missing, 0.0
    sw = float(sum(w for _d, w in have))
    tot = _r1(sum(dimensions[d] * w for d, w in have) / sw)
    used = {d: _r1(100.0 * w / sw) for d, w in have}
    return tot, used, missing, round(sw / all_w, 2)


def evidence(row):
    """(sufficient, note) for a score row: whether the ladder may act on its total. The total
    needs a value, a coverage of at least MIN_COVERAGE, and a value for every dimension of
    REQUIRED_DIMENSIONS for its profile. Computed from the row itself, so a row from an older
    scores file is judged the same way."""
    row = row or {}
    if row.get("total") is None:
        return False, "%s: no total" % INSUFFICIENT
    try:
        cov = float(row.get("coverage") or 0.0)
    except (TypeError, ValueError):
        cov = 0.0
    if cov + 1e-9 < MIN_COVERAGE:
        return False, "%s: coverage %d%% is under %d%%" % (INSUFFICIENT, int(round(cov * 100)),
                                                         int(round(MIN_COVERAGE * 100)))
    dims = row.get("dimensions") or {}
    for d in REQUIRED_DIMENSIONS.get(row.get("profile"), ()):
        if dims.get(d) is None:
            return False, "%s: %s is n/a" % (INSUFFICIENT, d)
    return True, ""


def _row(agent, profile, level, dims, weights, facts):
    tot, used, missing, coverage = total(dims, weights)
    row = {"agent": agent, "profile": profile, "level": level,
           "dimensions": {d: dims.get(d) for d in weights}, "weights": dict(weights), "used_weights": used,
           "missing": missing, "coverage": coverage, "total": tot, "evidence": facts}
    ok, note = evidence(row)
    row["sufficient"] = ok
    row["insufficient"] = note
    return row


# ---------------------------------------------------------------- doers

def doer_scores(collect, outputs, root=None):
    """Score rows of the doers in collect["agents"]. outputs: {card id: per-card record}."""
    since = _time(collect.get("since"))
    ledger = collect.get("ledger") or []
    prs = [p for p in collect.get("prs") or [] if isinstance(p, dict)]
    week_prs = [p for p in prs if since and _time(p.get("at")) and _time(p["at"]) >= since]
    rows = []
    for agent in sorted(collect.get("agents") or {}):
        a = collect["agents"][agent] or {}
        profile = verdict.profile_of(agent, root)
        weights = verdict.profile_dimensions(profile, root)
        mine = [o for o in outputs.values() if o["agent"] == agent]
        my_prs = [p for p in week_prs if agent in (p.get("agents") or [])]
        dims = {}
        for d in CARD_DIMENSIONS:
            dims[d] = _mean([o["values"].get(d) for o in mine])
        violations = sum(len(_pr_violations(p.get("pr"), ledger)) for p in my_prs)
        violations += sum(1 for r in ledger if r.get("subject") == agent and _time(r.get("at"))
                          and since and _time(r["at"]) >= since and
                          ((r.get("event") == "demotion" and r.get("source") == "control-sweep")
                           or r.get("event") == "breach"))
        if violations:
            dims[ACCURACY] = 0.0
        elif mine or my_prs:
            dims[ACCURACY] = 100.0
        else:
            dims[ACCURACY] = None
        gate = [p for p in my_prs if not p.get("skipped") and (not p.get("merged") or p.get("edited") is not None)]
        passes = [p for p in gate if p.get("merged") and not p.get("blocked") and p.get("edited") is False]
        dims[FIRST_PASS] = _r1(100.0 * len(passes) / len(gate)) if gate else None
        for d in (FALSE_BLOCK, LATENCY, SLA):
            dims[d] = None
        evidence = {"outputs": len(mine), "prs": len(my_prs), "gate_results": len(gate), "first_pass": len(passes),
                    "accuracy_violations": violations,
                    "with_value": {d: sum(1 for o in mine if o["values"].get(d) is not None) for d in CARD_DIMENSIONS}}
        rows.append(_row(agent, profile, a.get("level", ""), dims, weights, evidence))
    return rows


# ---------------------------------------------------------------- controls

def _check_runs(collect, now):
    ledger = collect.get("ledger") or []
    out = []
    for c in (collect.get("control_check") or {}).get("per_pr") or []:
        sla = c.get("sla")
        if sla not in ("met", "missed"):
            continue
        start, final = _time(c.get("start_at")), _time(c.get("final_at"))
        if c.get("latency_hours") is not None:
            hours = float(c["latency_hours"])
        elif start:
            hours = max(0.0, ((final or now) - start).total_seconds() / 3600.0)
        else:
            hours = None
        head = c.get("head") or ""
        nv = any(r.get("event") == "block" and r.get("pr") == c.get("pr") and NO_VERDICT_RULE in (r.get("rules") or [])
                 and (not head or not r.get("head") or r["head"] == head) for r in ledger)
        out.append({"kind": "check", "met": sla == "met", "hours": hours, "sla": CHECK_SLA_HOURS,
                    "valid": bool(final) and not nv})
    return out


def _sweep_slots(collect, since, now):
    sweep = collect.get("sweep") or {}
    if not sweep.get("history"):
        return None
    runs = sorted(t for t in (_time(x) for x in sweep.get("runs") or []) if t)
    ledger = collect.get("ledger") or []
    nv = [_time(r.get("at")) for r in ledger if r.get("event") == "no-verdict" and r.get("control") == "control-sweep"]
    out = []
    day = since.date()
    while day <= now.date():
        slot = datetime.datetime(day.year, day.month, day.day, SWEEP_SLOT_UTC[0], SWEEP_SLOT_UTC[1],
                                 tzinfo=datetime.timezone.utc)
        day += datetime.timedelta(days=1)
        if slot < since or slot > now:
            continue
        end = slot + datetime.timedelta(hours=SWEEP_SLA_HOURS)
        hit = next((t for t in runs if slot <= t < end), None)
        if hit is None and now < end:
            continue   # still inside its 24 hours
        later = next((t for t in runs if t >= slot), None)
        hours = ((hit or (later if later and later < now else now)) - slot).total_seconds() / 3600.0
        bad = any(t and slot <= t < end for t in nv)
        out.append({"kind": "sweep", "met": hit is not None, "hours": max(0.0, hours), "sla": SWEEP_SLA_HOURS,
                    "valid": hit is not None and not bad})
    return out


def control_scores(collect, root=None):
    """Score rows of the five controls."""
    since, now = _time(collect.get("since")), _time(collect.get("now"))
    ledger = collect.get("ledger") or []
    checks = _check_runs(collect, now)
    sweeps = _sweep_slots(collect, since, now)
    rows = []
    for control in spec.control_ids(root or REPO_ROOT):
        c = (collect.get("controls") or {}).get(control) or {}
        profile = verdict.profile_of(control, root)
        weights = verdict.profile_dimensions(profile, root)
        runs = []
        if control in CHECK_CONTROLS:
            runs += checks
        if control in SWEEP_CONTROLS and sweeps:
            runs += sweeps
        dims = {d: None for d in weights}
        rate, blocks = c.get("false_block_rate_28d"), c.get("blocks_28d") or 0
        if FALSE_BLOCK in weights and blocks and rate is not None:
            dims[FALSE_BLOCK] = _r1(_clamp(100.0 - FALSE_BLOCK_SLOPE * float(rate), 0.0, 100.0))
        lat = [_clamp(100.0 - LATENCY_SLOPE * r["hours"] / r["sla"], 0.0, 100.0) for r in runs if r["hours"] is not None]
        if LATENCY in weights:
            dims[LATENCY] = _mean(lat)
        breaches = sum(1 for r in ledger if r.get("event") == "breach" and r.get("subject") == control
                       and _time(r.get("at")) and _time(r["at"]) >= since)
        if ACCURACY in weights:
            # No workflow writes a breach line in release 1 (16.8): without one the dimension is
            # n/a, never an unearned 100.
            dims[ACCURACY] = 0.0 if breaches else None
        if SLA in weights and runs:
            dims[SLA] = _r1(100.0 * sum(1 for r in runs if r["met"]) / len(runs))
        if HANDOFF in weights and runs:
            dims[HANDOFF] = _r1(100.0 * sum(1 for r in runs if r["valid"]) / len(runs))
        evidence = {"check_heads": sum(1 for r in runs if r["kind"] == "check"),
                    "sweep_slots": sum(1 for r in runs if r["kind"] == "sweep"),
                    "met": sum(1 for r in runs if r["met"]), "valid": sum(1 for r in runs if r["valid"]),
                    "blocks_28d": blocks, "breaches": breaches}
        rows.append(_row(control, profile, c.get("level", ""), dims, weights, evidence))
    return rows


# ---------------------------------------------------------------- the sample

def _sample_key(main_sha, card):
    return hashlib.sha256(("%s:%s" % (main_sha, card)).encode("utf-8")).hexdigest()


def select_sample(card_ids, main_sha):
    """The first ceil(n / 10) card ids ordered by sha256("<main_sha>:<card id>")."""
    ids = sorted(set(card_ids))
    k = (len(ids) + SAMPLE_DIVISOR - 1) // SAMPLE_DIVISOR
    return sorted(ids, key=lambda c: (_sample_key(main_sha, c), c))[:k]


# ---------------------------------------------------------------- compute

def _check_collect(collect):
    if not isinstance(collect, dict) or collect.get("version") != 1:
        raise ScoreError("collect.json is not a version 1 collect file")
    for k in ("week", "date", "now", "since", "main_sha"):
        if not isinstance(collect.get(k), str):
            raise ScoreError("collect.json has no %s" % k)
    if not _time(collect["now"]) or not _time(collect["since"]):
        raise ScoreError("collect.json now or since is not an ISO time")


def compute(collect, texts=None, root=None):
    """scores.json from a collect file and texts {"cards": {id: text}, "briefs": {id: text}}."""
    _check_collect(collect)
    texts = texts or {}
    card_texts, brief_texts = texts.get("cards") or {}, texts.get("briefs") or {}
    # The brief as it stood before each card first reached main (load_texts). Absent (a caller
    # without history), the brief at main stands in.
    before = texts.get("briefs_before")
    ledger = collect.get("ledger") or []
    notes = []
    outputs = {}
    for c in collect.get("cards") or []:
        if not isinstance(c, dict) or c.get("status") not in ("done", "failed") or not c.get("card"):
            continue
        if c.get("agent") in spec.control_ids(root or REPO_ROOT):
            continue
        if cardlib.RERUN_CARD_ID_RE.match(str(c["card"])):
            continue   # a blind rerun replays an output that already counted (CONTRACTS.md 16.6)
        ctext = card_texts.get(c["card"])
        bid = c.get("brief_id")
        btext = brief_texts.get(bid) if bid and bid != "none" else None
        if isinstance(before, dict):
            fbtext = before.get(c["card"]) if bid and bid != "none" else None
        else:
            fbtext = btext
        values, detail = card_values(c, ctext, btext, root, fbtext)
        prs = [p for p in c.get("prs") or [] if isinstance(p, int)]
        values[ACCURACY] = 0.0 if any(_pr_violations(p, ledger) for p in prs) else 100.0
        outputs[c["card"]] = {"card": c["card"], "agent": c.get("agent"), "path": c.get("path"), "prs": prs,
                              "brief": bool(btext), "values": values, "detail": detail}
        if ctext is None:
            notes.append("%s: the card text could not be read at main" % c["card"])
    sweep = collect.get("sweep") or {}
    if not sweep.get("history"):
        notes.append("no control-state history in the checkout: the daily sweep slots are not scored")
    rows = doer_scores(collect, outputs, root) + control_scores(collect, root)
    sample = [{"card": cid, "agent": outputs[cid]["agent"], "path": outputs[cid]["path"],
               "prs": outputs[cid]["prs"], "computed": outputs[cid]["values"][ACCURACY]}
              for cid in select_sample(list(outputs), collect["main_sha"])]
    controls = [r for r in rows if r["profile"] == "control"]
    return {
        "version": VERSION, "week": collect["week"], "date": collect["date"], "now": collect["now"],
        "since": collect["since"], "main_sha": collect["main_sha"],
        "method": {"script": "scripts/scorecard.py", "sample": "first ceil(n/10) by sha256(main_sha:card)",
                   "mismatch_points": MISMATCH_POINTS, "check_sla_hours": CHECK_SLA_HOURS,
                   "sweep_sla_hours": SWEEP_SLA_HOURS},
        "scores": rows,
        "outputs": sorted(outputs.values(), key=lambda o: o["card"]),
        "sample": sample,
        "controls_scored": sum(1 for r in controls if r["total"] is not None),
        "controls": len(controls),
        "notes": notes,
    }


def prompt_vars(scores):
    """The values of .github/control/prompts/scorecard.md: the run and the sample's ids and
    paths. Never a computed value: the evaluator judges Accuracy and truth without seeing the
    number it is checked against (CONTRACTS.md 16.10)."""
    return {
        "run": {"week": scores["week"], "date": scores["date"], "main_sha": scores["main_sha"],
                "verdict_file": ".mkt/control/scorecard.json",
                "golden_examples": ".mkt/control-memory/14-scorecards-trust-golden.md",
                "claims_sheet": ".mkt/control-memory/05-approved-claims.md",
                "sample_rule": "the first ceil(n/10) outputs of the week by sha256 of main_sha:card",
                "outputs_this_week": len(scores.get("outputs") or []), "sample_size": len(scores["sample"]),
                "mismatch_points": MISMATCH_POINTS},
        "sample": [{"card": s["card"], "agent": s["agent"], "path": s["path"], "prs": s["prs"]}
                   for s in scores["sample"]],
    }


# ---------------------------------------------------------------- texts from git

def _first_commit(repo, sha, path):
    """The oldest first-parent commit of sha that changed path, or None."""
    p = git_lib.git(repo, ["log", "--first-parent", "--format=%H", sha, "--", path], check=False)
    commits = p.stdout.decode("utf-8", "replace").split() if p.returncode == 0 else []
    return commits[-1] if commits else None


def load_texts(repo, collect):
    """{"cards": {id: text}, "briefs": {id: text}, "briefs_before": {card id: text}} at
    collect's main_sha. briefs_before holds each card's brief as it stood on main before the
    card first reached main (the pre-registered forecast). Without the commit in repo the
    working tree is read and briefs_before is empty, so no forecast is scored (fail closed)."""
    sha = collect.get("main_sha") if _SHA.match(str(collect.get("main_sha") or "")) else None
    if sha and not git_lib.resolve(repo, sha):
        sha = None

    def read(path, at=None):
        if at or sha:
            data = git_lib.show(repo, at or sha, path)
        else:
            try:
                with open(os.path.join(repo, path), "rb") as f:
                    data = f.read()
            except OSError:
                data = None
        if data is None or len(data) > git_lib.MAX_TEXT_BYTES:
            return None
        return data.decode("utf-8", "replace")

    out = {"cards": {}, "briefs": {}, "briefs_before": {}}
    for c in collect.get("cards") or []:
        if not isinstance(c, dict) or not _CARD_PATH.match(str(c.get("path") or "")):
            continue
        out["cards"][c["card"]] = read(c["path"])
        bid = str(c.get("brief_id") or "")
        if cardlib.BRIEF_ID_RE.match(bid) and bid not in out["briefs"]:
            out["briefs"][bid] = read("briefs/%s.md" % bid)
        if sha and cardlib.BRIEF_ID_RE.match(bid):
            first = _first_commit(repo, sha, c["path"])
            parent = git_lib.resolve(repo, first + "^1") if first else None
            out["briefs_before"][c["card"]] = read("briefs/%s.md" % bid, at=parent) if parent else None
    return out


def write_outputs(out_dir, scores, prompt_dir=None):
    """scores.json into out_dir and vars.json into prompt_dir (default out_dir). The workflow
    gives vars.json its own folder and artifact (scorecard-prompt), the only one the model job
    downloads, so the computed values never reach its workspace."""
    prompt_dir = prompt_dir or out_dir
    for d in (out_dir, prompt_dir):
        os.makedirs(d, exist_ok=True)
    for d, name, value in ((out_dir, "scores.json", scores), (prompt_dir, "vars.json", prompt_vars(scores))):
        with open(os.path.join(d, name), "w", encoding="utf-8") as f:
            json.dump(value, f, indent=2, ensure_ascii=False)
            f.write("\n")
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a", encoding="utf-8") as f:
            f.write("sample_size=%d\nscored=%d\ncontrols_scored=%d\n" % (
                len(scores["sample"]), sum(1 for r in scores["scores"] if r["total"] is not None),
                scores["controls_scored"]))


# ---------------------------------------------------------------- the evaluator's judgement

def _pairs(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("duplicate key")
        out[k] = v
    return out


def _no_constant(name):
    raise ValueError("%s is not allowed" % name)


def _no_judgement(scores, reason):
    return {"week": (scores or {}).get("week", ""), "accuracy": [], "no_verdict": True, "reason": reason}


def validate_judgement(data, scores, root=None, untrusted=()):
    """(ok, errors, normalized) for the model's .mkt/control/scorecard.json:

        {"week": "2026-w43", "accuracy": [{"card": "B-2026w43-01", "agent": "content_writer",
                                           "score": 100, "note": "..."}]}

    One item per sampled output, no other; agent equal to the card's; score 0 to 100; note
    under the verdict text rules. The checks are control/verdict.py's "scorecard" kind with the
    week and the sample of scores.json pinned. Invalid gives no judgement."""
    scores = scores or {}
    if not isinstance(data, dict):
        return False, ["$: must be a JSON object"], _no_judgement(scores, "not an object")
    if not scores.get("week"):
        return False, ["week: the scores file names no week"], _no_judgement(scores, "scores without a week")
    sample = dict((s["card"], s["agent"]) for s in scores.get("sample") or [])
    ok, errors, norm = verdict.validate("scorecard", data, {"week": scores["week"], "sample": sample}, root,
                                        untrusted)
    if not ok:
        return False, errors, _no_judgement(scores, "judgement failed validation (%d error(s))" % len(errors))
    return True, [], {"week": norm["week"], "accuracy": norm["accuracy"], "no_verdict": False}


def validate_judgement_file(path, scores, root=None, untrusted=()):
    """Read and validate the judgement file; missing or unreadable gives no judgement."""
    try:
        size = os.path.getsize(path)
    except (OSError, TypeError):
        return False, ["file: missing"], _no_judgement(scores, "judgement file missing")
    if size > verdict.MAX_FILE_BYTES:
        return False, ["file: too large"], _no_judgement(scores, "judgement file too large")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f, object_pairs_hook=_pairs, parse_constant=_no_constant)
    except (OSError, ValueError, UnicodeDecodeError):
        return False, ["file: not valid JSON"], _no_judgement(scores, "judgement file is not valid JSON")
    return validate_judgement(data, scores, root, untrusted)


def compare(scores, judgement):
    """{"needed", "valid", "rows", "sampled", "judged", "matched", "mismatches"}: the computed
    Accuracy and truth of each sampled output beside the evaluator's score."""
    judged = dict((j["card"], j) for j in (judgement or {}).get("accuracy") or [])
    rows = []
    for s in (scores or {}).get("sample") or []:
        j = judged.get(s["card"])
        score = j["score"] if j else None
        diff = None if score is None else _r1(score - s["computed"])
        rows.append({"card": s["card"], "agent": s["agent"], "computed": s["computed"], "judged": score,
                     "difference": diff, "mismatch": diff is not None and abs(diff) > MISMATCH_POINTS,
                     "note": (j or {}).get("note", "")})
    needed = bool(rows)
    valid = not (judgement or {}).get("no_verdict", True) if needed else True
    return {"needed": needed, "valid": valid, "rows": rows, "sampled": len(rows),
            "judged": sum(1 for r in rows if r["judged"] is not None),
            "matched": sum(1 for r in rows if r["judged"] is not None and not r["mismatch"]),
            "mismatches": [r["card"] for r in rows if r["mismatch"]]}


# ---------------------------------------------------------------- CLI

def _load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="scorecard.py", description="The deterministic Friday scorecard.")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("compute", help="compute scores.json and vars.json from collect.json")
    p.add_argument("--collect", default=".mkt/scorecard/collect.json")
    p.add_argument("--repo-dir", default=".")
    p.add_argument("--out", default=".mkt/scorecard")
    p.add_argument("--prompt-out", default=None, help="folder for vars.json (default: --out)")
    p = sub.add_parser("judge", help="validate the evaluator's judgement against the sample")
    p.add_argument("--scores", default=".mkt/scorecard/scores.json")
    p.add_argument("--verdict", default=".mkt/control/scorecard.json")
    args = ap.parse_args(argv)
    if args.cmd == "compute":
        try:
            collect = _load_json(args.collect)
            texts = load_texts(os.path.abspath(args.repo_dir), collect if isinstance(collect, dict) else {})
            scores = compute(collect, texts)
            write_outputs(args.out, scores, args.prompt_out)
        except (OSError, ValueError, ScoreError, git_lib.ScanError) as e:
            sys.stderr.write("scorecard.py: error: %s\n" % e)
            return 2
        sys.stdout.write("scorecard %s: %d agents scored, %d of %d controls scored, %d outputs, sample %d\n" % (
            scores["week"], sum(1 for r in scores["scores"] if r["total"] is not None), scores["controls_scored"],
            scores["controls"], len(scores["outputs"]), len(scores["sample"])))
        for n in scores["notes"]:
            sys.stderr.write("scorecard.py: note: %s\n" % n)
        return 0
    if args.cmd == "judge":
        try:
            scores = _load_json(args.scores)
        except (OSError, ValueError) as e:
            sys.stderr.write("scorecard.py: error: %s\n" % e)
            return 2
        ok, errors, judgement = validate_judgement_file(args.verdict, scores)
        result = compare(scores, judgement)
        sys.stdout.write(json.dumps({"valid": ok, "errors": errors[:50], "comparison": result}, indent=2) + "\n")
        return 0 if ok else 1
    ap.print_help(sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
