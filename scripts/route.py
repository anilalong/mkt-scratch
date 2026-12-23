#!/usr/bin/env python3
"""Approval router. A port of route() on the department page and its 12 router signals.

See docs/CONTRACTS.md section 12. Run it through scripts/route.sh.

Output: one JSON line {"tier", "blocked", "reasons", "approver", "sla"}. Exit 0 on a
routing result, 2 on a usage error.

Thresholds: the page defaults (t_spend2 50, t_spend3 500, t_reach2 1000), overridden by
the router: map in guardrails.yaml when a value is a non-empty whole number.

Two rules are added to the page's logic (see the deviations in the skills PR):
- instruction_found (from a result card) raises to T2 minimum, as the design's result card
  field says.
- T1 needs an agent at L2 or higher (design tier rule); a final T1 below L2 becomes T2.
"""

import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from lib import cards, miniyaml, pack, spec  # noqa: E402

# The repository root of this core (the folder above scripts/, or above eng/ in an installed pack).
ROOT = pack.repo_root()

# key, label, base tier, always T3, spend allowed inside the T1 band (page ACTIONS table)
ACTIONS = [
    ("research_draft", "Research, drafts or an internal report", 0, False, False),
    ("bid_budget_change", "Bid or budget change inside an approved campaign cap", 1, False, True),
    ("scheduled_post", "Scheduled post from an approved format", 1, False, False),
    ("review_reply", "Review reply from a template", 1, False, False),
    ("new_organic_page", "New organic page or post outside a template", 2, False, False),
    ("email_push_segment", "Email or push to a segment", 1, False, False),
    ("new_paid_campaign", "New paid campaign or channel", 2, False, False),
    ("store_or_hero_copy", "Store listing or hero copy change", 2, False, False),
    ("draft_outreach", "Draft outreach to a named person", 2, False, False),
    ("new_claim", "New claim onto the claims sheet", 2, False, False),
    ("price_trial_paywall", "Price, trial or paywall change", 3, True, False),
    ("contract_payment_card", "Contract, payment or card limit", 3, True, False),
    ("crisis_legal_statement", "Crisis, outage or legal statement", 3, True, False),
    ("list_export_audience", "List export or custom audience upload", 3, True, False),
]
ACTION_KEYS = [a[0] for a in ACTIONS]

DEFAULTS = {"t2_spend_per_day": 50, "t3_spend_per_day": 500, "t2_reach": 1000}

# The two reasons of the human-only kind: an always-T3 action or a sensitive subject (price, legal,
# payment, list export), and contact with a named person. The /route skill writes the reasons into the
# brief's `## hitl_tier` section, and scripts/control/classify.py reads them there (docs/CONTRACTS.md
# section 29.4, the refusal `human-only`), so a change to this wording is a change to that rule.
REASON_ALWAYS_T3 = "Price, legal, privacy, data export, cards and caps are always T3"
REASON_NAMED_PERSON = "Contact with a named person: T2 for the draft. Sending from your accounts is T3."

BOOL_SIGNALS = [
    "claim_not_on_sheet", "contact_named_person", "untrusted_inputs", "irreversible",
    "first_run", "touches_sensitive", "over_20pct_cap", "freeze_active", "instruction_found",
]
INPUT_KEYS = ["action", "spend_per_day", "reach", "level", "confidence", "tier_floor", "card"] + BOOL_SIGNALS


class UsageError(ValueError):
    pass


def _num(text):
    """Format a number the way toLocaleString('en-US') does for whole numbers."""
    if float(text) == int(float(text)):
        return "{:,}".format(int(float(text)))
    return "{:,}".format(float(text))


def _bool(value, key):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str) and value.strip().lower() in ("yes", "true", "1", "y"):
        return True
    if isinstance(value, str) and value.strip().lower() in ("no", "false", "0", "n", ""):
        return False
    raise UsageError("%s must be true or false" % key)


def _level(value):
    if value is None:
        return 0
    s = str(value).strip().upper()
    if s.startswith("L"):
        s = s[1:]
    if s not in ("0", "1", "2", "3"):
        raise UsageError("level must be L0, L1, L2 or L3")
    return int(s)


def _tier(value, key):
    s = str(value).strip().upper()
    if s.startswith("T"):
        s = s[1:]
    if s not in ("0", "1", "2", "3"):
        raise UsageError("%s must be T0, T1, T2 or T3" % key)
    return int(s)


def _nonneg(value, key):
    try:
        v = float(value)
    except (TypeError, ValueError):
        raise UsageError("%s must be a number" % key)
    if v < 0 or v != v:
        raise UsageError("%s must be 0 or more" % key)
    return v


def _router_block_lines(path):
    """Fallback reader for the router: block when the whole file does not parse."""
    out = {}
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return out
    inside = False
    for line in lines:
        if re.match(r"^router:\s*(#.*)?$", line):
            inside = True
            continue
        if inside:
            if line.strip() == "" or line.lstrip().startswith("#"):
                continue
            if not line.startswith(" "):
                break
            m = re.match(r"^\s+([a-z0-9_]+):\s*(.*?)\s*(#.*)?$", line)
            if m:
                out[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    return out


def load_thresholds(path):
    """Return (thresholds, notes). Notes go to stderr; they never change the tier."""
    th = dict(DEFAULTS)
    notes = []
    if not path or not os.path.isfile(path):
        return th, notes
    router = None
    try:
        data = miniyaml.load(path)
        router = data.get("router") if isinstance(data, dict) else None
    except (miniyaml.MiniYamlError, OSError, UnicodeDecodeError):
        notes.append("guardrails.yaml did not parse; read its router: block line by line")
        router = _router_block_lines(path)
    if not isinstance(router, dict):
        return th, notes
    for key in DEFAULTS:
        raw = router.get(key, "")
        value = raw.strip() if isinstance(raw, str) else ""
        if value == "":
            continue
        if re.match(r"^\d+$", value):
            th[key] = int(value)
        else:
            notes.append("guardrails.yaml router.%s is not a whole number; page default %d used"
                         % (key, DEFAULTS[key]))
    return th, notes


def read_card_signals(path):
    """Signals from a result card: confidence, instruction_found, first_run."""
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        fm_text, _ = cards.split_front_matter(text)
        fm = miniyaml.loads(fm_text)
    except (OSError, ValueError) as e:
        raise UsageError("cannot read card %s: %s" % (path, e))
    out = {}
    if "confidence" in fm and str(fm["confidence"]).strip() != "":
        out["confidence"] = fm["confidence"]
    out["instruction_found"] = str(fm.get("instruction_found", "no")).strip() == "yes"
    out["first_run"] = str(fm.get("first_run", "no")).strip() == "yes"
    return out


def normalize(raw):
    """Turn a dict of raw inputs into typed inputs. Raises UsageError."""
    unknown = sorted(set(raw) - set(INPUT_KEYS))
    if unknown:
        raise UsageError("unknown input keys: " + ", ".join(unknown))
    inp = {}
    action = raw.get("action")
    if action is not None and action not in ACTION_KEYS:
        raise UsageError("unknown action %r; see --list-actions" % action)
    floor = raw.get("tier_floor")
    if action is None and floor is None:
        raise UsageError("give --action (see --list-actions) or --tier-floor")
    inp["action"] = action
    inp["tier_floor"] = None if floor is None else _tier(floor, "tier_floor")
    inp["spend_per_day"] = _nonneg(raw.get("spend_per_day", 0) or 0, "spend_per_day")
    inp["reach"] = _nonneg(raw.get("reach", 0) or 0, "reach")
    inp["level"] = _level(raw.get("level"))
    conf = raw.get("confidence")
    if conf is None or (isinstance(conf, str) and conf.strip() == ""):
        inp["confidence"] = None
    else:
        c = _nonneg(conf, "confidence")
        if c > 1:
            raise UsageError("confidence must be from 0 to 1")
        inp["confidence"] = c
    for key in BOOL_SIGNALS:
        inp[key] = _bool(raw.get(key, False), key)
    return inp


def route(inp, th, tiers):
    """Port of route() in the department page script. Returns the result dict."""
    if inp["action"] is not None:
        _key, _label, base, always3, spend_ok = ACTIONS[ACTION_KEYS.index(inp["action"])]
        why = ["Base tier for this action: T%d" % base]
    else:
        base, always3, spend_ok = inp["tier_floor"], False, False
        why = ["Base tier from the brief: T%d" % base]
    t = base
    if inp["tier_floor"] is not None and inp["action"] is not None and inp["tier_floor"] > t:
        t = inp["tier_floor"]
        why.append("The brief's tier is T%d: the router never lowers it" % t)
    blocked = False
    sp, rc, lvl = inp["spend_per_day"], inp["reach"], inp["level"]
    t2s, t3s, t2r = th["t2_spend_per_day"], th["t3_spend_per_day"], th["t2_reach"]

    if inp["freeze_active"]:
        blocked = True
        why.append("A guardrail or freeze is active on this lane. The router blocks and sends it to you.")
    if always3 or inp["touches_sensitive"]:
        t = 3
        why.append(REASON_ALWAYS_T3)
    if sp > t3s:
        t = max(t, 3)
        why.append("Spend above $%s per day is T3" % _num(t3s))
    elif sp >= t2s:
        t = max(t, 2)
        why.append("Spend of $%s or more per day is T2" % _num(t2s))
    elif sp > 0 and not spend_ok:
        t = max(t, 2)
        why.append("Money leaves the account outside a bid or budget change inside an approved cap: T2 minimum")
    if inp["over_20pct_cap"] and spend_ok and t < 2:
        t = 2
        why.append("Bid or budget change above 20% of the cap leaves the T1 band: T2")
    if rc > t2r and t < 2:
        t = 2
        why.append("Reach above %s is T2" % _num(t2r))
    if inp["contact_named_person"] and t < 2:
        t = 2
        why.append(REASON_NAMED_PERSON)
    if inp["claim_not_on_sheet"] and t < 2:
        t = 2
        why.append("Claim not on the sheet: T2. The claims checker must verify it before it reaches your approval queue.")
    if inp["untrusted_inputs"] and 1 <= t < 2:
        t = 2
        why.append("Untrusted inputs: any external action is T2 minimum")
    if lvl < 2 and 1 <= t < 2:
        t = 2
        why.append("Agent at L0 or L1: any external action is at least T2")
    if inp["instruction_found"] and t < 2:
        t = 2
        why.append("Instruction found in third-party input: T2 minimum. Route it to compliance_policy_reviewer.")
    if inp["irreversible"] and t < 3:
        t += 1
        why.append("Not reversible within 24 hours: one tier up")
    if inp["first_run"] and t < 3:
        t += 1
        why.append("First time for this agent: one tier up")
    if inp["confidence"] is not None and inp["confidence"] < 0.7 and t < 3:
        t += 1
        why.append("Confidence below 0.7: one tier up")
    if t == 1 and lvl < 2:
        t = 2
        why.append("T1 needs an agent at L2 or higher: T2")
    if t == 1 and base == 1 and lvl >= 2:
        why.append("Agent is L2 or higher and inside a template and cap: T1 allowed")
    if lvl == 0:
        why.append("Agent at L0 cannot execute: it drafts only. The pod head or you release every output. "
                   "You or an L2 agent in the lane performs any external step.")

    t = min(t, len(tiers) - 1, 3)
    tier = tiers[t] if t < len(tiers) else {}
    if blocked:
        approver = "Human owner"
        sla = "Blocked: nothing runs on this lane until a control agent or you clear the freeze."
    else:
        approver = tier.get("approver", "")
        sla = tier.get("sla", "")
    return {"tier": "T%d" % t, "blocked": blocked, "reasons": why, "approver": approver, "sla": sla}


def build_parser():
    p = argparse.ArgumentParser(
        prog="scripts/route.sh",
        description="Route a proposed action to an approval tier (T0 to T3).")
    p.add_argument("--list-actions", action="store_true", help="list the action keys and exit")
    p.add_argument("--action", help="action key (see --list-actions)")
    p.add_argument("--tier-floor", help="the brief's tier; the result is never lower (T0..T3)")
    p.add_argument("--card", help="result card: reads confidence and instruction_found, and first_run "
                                   "unless --tier-floor is given (the brief's tier already holds it)")
    p.add_argument("--spend-per-day", help="USD per day")
    p.add_argument("--reach", help="people or pages reached")
    p.add_argument("--level", help="agent trust level L0..L3 (default L0)")
    p.add_argument("--confidence", help="agent confidence 0..1; below 0.7 raises one tier")
    flags = [
        ("--claim-not-on-sheet", "uses a claim that is not on the Approved Claims Sheet"),
        ("--contact-named-person", "contacts a named person (press, creator, partner, customer)"),
        ("--untrusted-inputs", "inputs include third-party text"),
        ("--irreversible", "cannot be undone within 24 hours"),
        ("--first-run", "first time this agent runs this task type"),
        ("--touches-sensitive", "touches price, legal, privacy, list export, custom audience, card or cap"),
        ("--over-20pct-cap", "bid or budget change is more than 20%% of the approved cap"),
        ("--freeze-active", "a guardrail or freeze is active on this lane"),
        ("--instruction-found", "an instruction was found in third-party input"),
    ]
    for flag, text in flags:
        p.add_argument(flag, action="store_true", default=None, help=text)
    p.add_argument("--json", dest="json_text", help="inputs as a JSON object")
    p.add_argument("--json-file", help="inputs as a JSON file")
    p.add_argument("--guardrails", default=os.path.join(ROOT, "guardrails.yaml"),
                   help="guardrails.yaml with the router: thresholds")
    return p


def collect(args):
    raw = {}
    if args.json_file:
        try:
            with open(args.json_file, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError) as e:
            raise UsageError("cannot read --json-file: %s" % e)
        if not isinstance(data, dict):
            raise UsageError("--json-file must hold a JSON object")
        raw.update({str(k).replace("-", "_"): v for k, v in data.items()})
    if args.json_text:
        try:
            data = json.loads(args.json_text)
        except ValueError as e:
            raise UsageError("--json is not valid JSON: %s" % e)
        if not isinstance(data, dict):
            raise UsageError("--json must be a JSON object")
        raw.update({str(k).replace("-", "_"): v for k, v in data.items()})
    for key in ("action", "tier_floor", "card", "spend_per_day", "reach", "level", "confidence"):
        v = getattr(args, key)
        if v is not None:
            raw[key] = v
    for key in BOOL_SIGNALS:
        if getattr(args, key):
            raw[key] = True
    card = raw.pop("card", None)
    if card:
        path = card if os.path.isabs(card) else os.path.join(ROOT, card)
        if not os.path.isfile(path) and os.path.isfile(card):
            path = card
        signals = read_card_signals(path)
        if "confidence" in signals and raw.get("confidence") in (None, ""):
            raw["confidence"] = signals["confidence"]
        # With --tier-floor the brief's tier already holds the first-run raise (the page
        # router raises one tier, once); reading first_run again would raise it twice.
        keys = ("instruction_found",) if raw.get("tier_floor") not in (None, "") else ("instruction_found", "first_run")
        for key in keys:
            if signals.get(key):
                raw[key] = True
    return raw


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.list_actions:
        for key, label, base, always3, spend_ok in ACTIONS:
            extra = []
            if always3:
                extra.append("always T3")
            if spend_ok:
                extra.append("spend allowed inside the T1 band")
            print("%-24s T%d  %s%s" % (key, base, label, ("  (" + "; ".join(extra) + ")") if extra else ""))
        return 0
    try:
        inp = normalize(collect(args))
    except UsageError as e:
        sys.stderr.write("route: %s\n" % e)
        return 2
    th, notes = load_thresholds(args.guardrails)
    for n in notes:
        sys.stderr.write("route: note: %s\n" % n)
    tiers = spec.load_spec(ROOT)["hitl"]["tiers"]
    print(json.dumps(route(inp, th, tiers)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
