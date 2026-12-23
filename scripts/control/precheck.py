#!/usr/bin/env python3
"""control-check precheck: the deterministic rules of docs/CONTRACTS.md section 16.5. No model.

Runs in the precheck job of .github/workflows/control-check.yml, from a checkout of main with
the pull request head fetched as git objects. Nothing from the pull request runs: every file
is read with `git cat-file` (scripts/checks/common.py), the rules, guardrails.yaml and
design/spec.json come from main.

Inputs (environment):

    PR_NUMBER, BASE_SHA, HEAD_SHA, HEAD_REF   the pull request (HEAD_REF is data, never run)
    PR_LABELS        JSON list of label names (toJSON of the payload's labels)
    EVENT_ACTION     the pull_request_target action; "closed" short-circuits everything
    EVENT_LABEL      the label of a labeled or unlabeled event (data); `overturned` on a
                     labeled event is the owner's overturn of HEAD_SHA
    HEAD_REPO        owner/repo of the head branch; empty or another repository fails the check
    GITHUB_REPOSITORY  this repository (MKT_REPO_SLUG outside GitHub Actions, tests only)
    MKT_OWNER_LOGIN  with --live, only this login's `overturned` label counts
    MKT_CONTROL_BOT_LOGIN  with --live, the overturn history counts only statuses this login
                     (the mkt-control App's bot) created
    MKT_CONTROL_ENABLED  the control-plane switch (scripts/control/switch.py): anything but
                     exactly `true` gives mode disabled on agent pull requests
    RUN_URL          target_url of the status (with --post)
    NOW_DATE         YYYY-MM-DD for claim expiry, honoured only outside GitHub Actions (tests)

Modes, in this order:

    closed          the pull request was closed: nothing to post (the ledger job handles merges)
    block (fork)    the head branch lives in another repository, or its repository is
                    unknown (a deleted fork): failure, whatever the branch name
    not-applicable  branch outside claude/ of this repository: success "not applicable (owner PR)"
    disabled        MKT_CONTROL_ENABLED is not exactly `true`: failure "control plane not
                    enabled yet". No rule runs, the model is never asked for, and the step
                    output enabled=false keeps the ledger job (and so the App token) off
    overturned      label `overturned` added by the owner for this head commit: success
                    "overturned by owner". It is for this head when this run is the owner's
                    labeled event (EVENT_LABEL overturned) and, with --live, the head carries
                    a control/check failure (an overturn passes a block); or, with --live, when
                    this head already carries a control/check success "overturned by owner".
                    Both statuses count only when the mkt-control App created them
                    (MKT_CONTROL_BOT_LOGIN; control-check's app-copy job); while that login is
                    unset or malformed no overturn passes. A label given for an earlier head
                    does not pass a new push (warn overturn-stale).
    not-applicable  no changed files: success
    block           a deterministic rule failed: failure, the model is skipped
    review          everything passed: the model reviews the bundle (needs_model true)

Rules (rule id, control it belongs to, severity):

    card-invalid       compliance_policy_reviewer  block  a changed cards/*.md fails lib.cards
    pii-found          compliance_policy_reviewer  block  a changed text file fails the PII scan
    binary-in-text-path compliance_policy_reviewer block  an added or changed file under drafts/,
                                                          actions/, memory/, briefs/, plan/, cards/
                                                          or inputs/ is not a regular file of
                                                          NUL-free UTF-8 text, so the PII and claim
                                                          rules could not read it
    instruction-found  compliance_policy_reviewer  warn   inputs/untrusted/**.flag in the PR
    untrusted-source-missing compliance_policy_reviewer block  a changed card cites a file under
                                                          inputs/untrusted/ that is not in the
                                                          head commit, so its .flag (if any)
                                                          never reaches this check or the sweep
    card-owner         compliance_policy_reviewer  block  a changed card names a brief whose owner
                                                          (on the base, else the head) is not
                                                          the card's agent
    tier-above-label   compliance_policy_reviewer  block  route.py --tier-floor <brief tier> --card
                                                          is above the PR's T2/T3 label
    card-below-brief   compliance_policy_reviewer  block  a changed card's tier is below the
                                                          hitl_tier of its brief (the higher of
                                                          base and head): a card never lowers it
    claim-not-on-sheet claims_fact_checker         block  a C-<digits> id in drafts/ or actions/
                                                          is not on the Approved Claims Sheet
    claim-expired      claims_fact_checker         block  its expiry date has passed
    claim-withdrawn    claims_fact_checker         block  it is listed under "Expired and withdrawn"
    claims-sheet-unavailable claims_fact_checker   warn   the sheet could not be read
    report-invalid     measurement_integrity_auditor block a business review in reports/ (CONTRACTS
                                                          section 27.2) fails lib.report.validate:
                                                          the title, the period, the sections in
                                                          order, the control note line, a source
                                                          file on every line that holds a number,
                                                          and each source a file that exists (at
                                                          the head, as a control-owned section, or
                                                          as the Sense report of a date on its
                                                          branch)
    report-scope       measurement_integrity_auditor block a pull request with a business review,
                                                          or labelled `report`, changes a file
                                                          outside reports/, the run's card
                                                          cards/review-<date>.md, the fetched
                                                          inputs a report or that card cites, and
                                                          ledger/audit/
    brief-missing      compliance_policy_reviewer  warn   a card's brief is on neither commit
    fork-pr            compliance_policy_reviewer  block  the head branch is in another repository
    overturn-not-by-owner compliance_policy_reviewer warn with --live and MKT_OWNER_LOGIN, the
                                                          label was added by someone else (or
                                                          the events could not be read): the
                                                          full check runs
    overturn-stale     compliance_policy_reviewer  warn   the label does not cover this head: it
                                                          was given for an earlier head, or on a
                                                          head with no control/check failure (or
                                                          the statuses could not be read): the
                                                          full check runs

The PR's tier is the highest of its T2 and T3 labels. Without either label it is T2: every
pull request into main waits for the owner's merge, which is the T2 gate.

Work class (docs/CONTRACTS.md section 29.4): precheck.json holds `work_class`, the answer of
scripts/control/classify.py for the pull request's paths, labels, branch, cards and briefs: one of
plan, brief, memory, draft, report, directive, claim-fact or owner, with the refusals that make it
owner. It is `owner` (not-evaluated) in every mode in which the rules do not run. The class changes
no mode, state or finding, and the model is not told it; the delegate job (build package 3.5) reads it.

The brief tier is the higher hitl_tier of briefs/<id>.md at the head and at the base (a pull
request cannot lower it); a card with no brief uses its own tier. budget_review is true when
a brief named by a changed card, or a changed brief, has a budget_cap section that names
money above zero (a currency sign or code next to a positive amount).

Approved Claims Sheet (.mkt/control-memory/05-approved-claims.md, fetched by
scripts/fetch_control_memory.sh): the markdown table under "## Claims" with a "claim id"
column (ids C-<digits>, leading zeros ignored) and an "expiry" column (YYYY-MM-DD, empty or
"none" for no expiry); ids in the table under "## Expired and withdrawn" are withdrawn. A
sheet without the "## Claims" table (the placeholder written when the fetch fails) approves
nothing.

CLI:

    precheck.py [--repo DIR] [--out-dir .mkt/precheck] [--claims FILE] [--live] [--post]

--live reads the current labels and the `overturned` label's author through the REST API.
--post posts `pending` first, then the result status (context control/check). Writes
<out>/precheck.json always and, in review mode, <out>/vars.json (the prompt values) and
<out>/bundle/ (scripts/control/bundle.py). In review mode with a business review in the pull
request it also writes <out>/report/ (the reviews, their number lines and a copy of each cited
source, for the report job of section 27.3) and <out>/report-vars.json. Prints rule ids, paths
and line numbers only. Sets the step outputs mode, needs_model, state, enabled (true only when
the switch is on) and report (true when the report job has something to read). Exit 0 for every
mode, 2 when the check could not run.
"""

import datetime
import json
import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import REPO_ROOT, SCRIPTS_DIR  # noqa: E402
from control import classify, switch  # noqa: E402
from checks import common  # noqa: E402
from lib import cards, miniyaml, paths, pii, spec  # noqa: E402
from lib import report as report_format  # noqa: E402

if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)
import route as router  # noqa: E402

__all__ = [
    "CHECK", "CONTEXT", "RULES", "BASE_CONTROLS", "BUDGET_CONTROL", "DEFAULT_PR_TIER",
    "PrecheckError", "parse_claims_sheet", "claim_status", "find_claims", "names_money",
    "pr_tier", "evaluate", "main", "INTEGRITY", "REPORT_LABEL", "check_reports", "report_bundle", "report_vars",
]

CHECK = "control-check"
CONTEXT = "control/check"
CLAIMS = "claims_fact_checker"
COMPLIANCE = "compliance_policy_reviewer"
BUDGET_CONTROL = "budget_controller"
INTEGRITY = "measurement_integrity_auditor"
BASE_CONTROLS = (CLAIMS, COMPLIANCE)
REPORT_LABEL = "report"
REPORT_CARD_RE = re.compile(r"^cards/review-\d{4}-\d{2}-\d{2}\.md\Z")
MAX_REPORT_FINDINGS = 20
MAX_SOURCE_BYTES = 200 * 1024
DEFAULT_PR_TIER = "T2"
TIER_LABELS = ("T2", "T3")
OVERTURNED = "overturned"
CLAIMS_PATH = os.path.join(".mkt", "control-memory", "05-approved-claims.md")
CLAIM_SCAN_PREFIXES = ("drafts/", "actions/")
# Doer-writable text paths (docs/CONTRACTS.md section 3): every added or changed file there must
# be NUL-free UTF-8 text, or the PII and claim rules would skip it.
TEXT_PATH_PREFIXES = ("drafts/", "actions/", "memory/", "briefs/", "plan/", "cards/", "inputs/")
# The overturn history counts only control/check statuses created by the mkt-control App
# (MKT_CONTROL_BOT_LOGIN, read with gate_t1.control_bot): control-check's app-copy job posts them
# with the App token. Any workflow's GITHUB_TOKEN posts as github-actions[bot], so a status by
# that login can neither start nor carry an overturn.
CONTROL_BOT_VAR = "MKT_CONTROL_BOT_LOGIN"
OVERTURN_DESCRIPTION = "overturned by owner"
CARD_PATH_RE = re.compile(r"^cards/[^/]+\.md\Z")
BRIEF_PATH_RE = re.compile(r"^briefs/(B-\d{4}w\d{2}-\d{2})\.md\Z")
CLAIM_RE = re.compile(r"(?<![A-Za-z0-9_-])C-(\d{1,9})(?![A-Za-z0-9_])")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}\Z")
_SEPARATOR = re.compile(r"^\|(\s*:?-{3,}:?\s*\|)+\s*$")
_TIER_ORDER = {"T0": 0, "T1": 1, "T2": 2, "T3": 3}
MAX_NOTE = 300
MAX_DESCRIPTION = 140

# rule id: (control, severity, plain description for the comment)
RULES = {
    "card-invalid": (COMPLIANCE, "block", "a changed result card fails validation (CONTRACTS section 6)"),
    "pii-found": (COMPLIANCE, "block", "a changed text file fails the PII scan"),
    "instruction-found": (COMPLIANCE, "warn", "the pull request carries a flagged third-party input"),
    "untrusted-source-missing": (COMPLIANCE, "block", "a card cites a third-party file the pull request does not "
                                                      "carry"),
    "card-owner": (COMPLIANCE, "block", "a card's agent is not the owner of the brief it names"),
    "tier-above-label": (COMPLIANCE, "block", "the recomputed tier is above the pull request's tier label"),
    "card-below-brief": (COMPLIANCE, "block", "a card's tier is below its brief's hitl_tier"),
    "claim-not-on-sheet": (CLAIMS, "block", "a claim id is not on the Approved Claims Sheet"),
    "claim-expired": (CLAIMS, "block", "a claim id is past its expiry on the Approved Claims Sheet"),
    "claim-withdrawn": (CLAIMS, "block", "a claim id is withdrawn on the Approved Claims Sheet"),
    "claims-sheet-unavailable": (CLAIMS, "warn", "the Approved Claims Sheet could not be read"),
    "report-invalid": (INTEGRITY, "block", "a business review does not have its form, or a number in it names no "
                                           "source file that exists (CONTRACTS section 27.2)"),
    "report-scope": (INTEGRITY, "block", "a pull request with a business review changes a file outside reports/, "
                                         "the run's card and the inputs it cites"),
    "brief-missing": (COMPLIANCE, "warn", "a card's brief is on neither the head nor the base"),
    "fork-pr": (COMPLIANCE, "block", "the head branch lives in another repository"),
    "binary-in-text-path": (COMPLIANCE, "block", "a changed file under a doer text path is not plain UTF-8 text"),
    "overturn-not-by-owner": (COMPLIANCE, "warn", "the overturned label was not added by the owner"),
    "overturn-stale": (COMPLIANCE, "warn", "the overturned label does not cover this head commit"),
}

_CURRENCY_CODES = r"USD|EUR|GBP|CAD|AUD|NZD|CHF|JPY|INR|SEK|NOK|DKK|PLN|BRL|MXN|SGD|HKD"
_AMOUNT = r"(\d[\d,]*(?:\.\d+)?)"
_MONEY = re.compile(
    r"[$€£¥]\s?" + _AMOUNT
    + r"|\b(?:" + _CURRENCY_CODES + r")\s?" + _AMOUNT
    + r"|" + _AMOUNT + r"\s?(?:k|m)?\s?(?:" + _CURRENCY_CODES + r"|dollars?|euros?|pounds?)\b",
    re.I)


class PrecheckError(common.CheckError):
    """The precheck could not run. Exit 2."""


# ---------------------------------------------------------------- small helpers

def _one_line(text, limit=MAX_NOTE):
    s = " ".join(str(text).split())
    if len(s) > limit:
        s = s[: limit - 3].rstrip() + "..."
    return s


def _finding(rule, file_="", line=0, note=""):
    control, severity, desc = RULES[rule]
    return {"control": control, "rule": rule, "severity": severity, "file": file_ or "",
            "line": int(line or 0), "note": _one_line(note or desc)}


def _tier_max(*tiers):
    vals = [t for t in tiers if t in _TIER_ORDER]
    if not vals:
        return None
    return max(vals, key=lambda t: _TIER_ORDER[t])


def _above(a, b):
    return a in _TIER_ORDER and b in _TIER_ORDER and _TIER_ORDER[a] > _TIER_ORDER[b]


def _today():
    override = os.environ.get("NOW_DATE", "").strip()
    if override and not os.environ.get("GITHUB_ACTIONS"):
        d = common.parse_date(override)
        if d is None:
            raise PrecheckError("NOW_DATE must be YYYY-MM-DD")
        return d
    return common.today_utc()


def _front_matter(text):
    try:
        fm_text, body = cards.split_front_matter(text)
        fm = miniyaml.loads(fm_text)
    except (ValueError, miniyaml.MiniYamlError):
        return None, ""
    return (fm if isinstance(fm, dict) else None), body


def _read_text(sha, path, modes=None):
    """(text, None) for a regular file of NUL-free UTF-8 text at a commit, else (None, why):
    why is 'missing', 'symlink', 'submodule', 'NUL byte' or 'not UTF-8'."""
    mode = modes.get(path) if modes is not None else None
    if mode == "120000":
        return None, "symlink"
    if mode == "160000":
        return None, "submodule"
    data = common.show_bytes(sha, path)
    if data is None:
        return None, "missing"
    if b"\x00" in data:
        return None, "NUL byte"
    try:
        return data.decode("utf-8"), None
    except UnicodeDecodeError:
        return None, "not UTF-8"


def _text_at(sha, path, modes=None):
    """UTF-8 text of a regular file at a commit, or None (missing, symlink, submodule, binary)."""
    return _read_text(sha, path, modes)[0]


def pr_tier(labels):
    """(tier, from_label): the highest T2/T3 label, else (DEFAULT_PR_TIER, False)."""
    found = [lb for lb in labels if lb in TIER_LABELS]
    if not found:
        return DEFAULT_PR_TIER, False
    return _tier_max(*found), True


# ---------------------------------------------------------------- claims sheet

def _tables(lines):
    """[(header cells lowercased, [row cells])] for the markdown tables in lines."""
    out = []
    i = 0
    while i < len(lines) - 1:
        if lines[i].strip().startswith("|") and _SEPARATOR.match(lines[i + 1].strip()):
            header = [c.strip().lower() for c in lines[i].strip().strip("|").split("|")]
            rows = []
            j = i + 2
            while j < len(lines) and lines[j].strip().startswith("|"):
                rows.append([c.strip() for c in lines[j].strip().strip("|").split("|")])
                j += 1
            out.append((header, rows))
            i = j
        else:
            i += 1
    return out


def _sections_lines(text):
    out = {}
    current = None
    for line in text.splitlines():
        m = re.match(r"^##\s+(\S.*?)\s*$", line)
        if m and not line.startswith("###"):
            current = m.group(1).strip().lower()
            out[current] = []
        elif current is not None:
            out[current].append(line)
    return out


def _claim_key(raw):
    m = re.match(r"^`?C-(\d{1,9})`?\Z", (raw or "").strip())
    return ("C-%d" % int(m.group(1))) if m else None


def parse_claims_sheet(text):
    """{"available": bool, "approved": {id: expiry text}, "withdrawn": set of ids}."""
    sheet = {"available": False, "approved": {}, "withdrawn": set()}
    if not text:
        return sheet
    secs = _sections_lines(text)
    claims = secs.get("claims")
    if claims is not None:
        for header, rows in _tables(claims):
            if "claim id" not in header:
                continue
            sheet["available"] = True
            idc = header.index("claim id")
            exc = header.index("expiry") if "expiry" in header else None
            for row in rows:
                key = _claim_key(row[idc] if idc < len(row) else "")
                if key:
                    expiry = row[exc].strip() if exc is not None and exc < len(row) else ""
                    sheet["approved"][key] = expiry
            break
    for name, lines in secs.items():
        if name.startswith("expired") or "withdrawn" in name:
            for header, rows in _tables(lines):
                idc = header.index("claim id") if "claim id" in header else 0
                for row in rows:
                    key = _claim_key(row[idc] if idc < len(row) else "")
                    if key:
                        sheet["withdrawn"].add(key)
    return sheet


def claim_status(sheet, claim_id, today):
    """'ok', 'missing', 'expired' or 'withdrawn'."""
    key = _claim_key(claim_id)
    if key is None or key not in sheet["approved"]:
        return "missing"
    if key in sheet["withdrawn"]:
        return "withdrawn"
    expiry = (sheet["approved"][key] or "").strip("` ")
    if _DATE.match(expiry):
        d = common.parse_date(expiry)
        if d is not None and d < today:
            return "expired"
    return "ok"


def find_claims(text):
    """[(claim id normalized, first line)] in order of first use."""
    seen = {}
    for n, line in enumerate(text.splitlines(), 1):
        for m in CLAIM_RE.finditer(line):
            key = "C-%d" % int(m.group(1))
            if key not in seen:
                seen[key] = n
    return sorted(seen.items(), key=lambda kv: kv[1])


# ---------------------------------------------------------------- briefs

def names_money(text):
    """True when the text names an amount of money above zero."""
    for m in _MONEY.finditer(text or ""):
        raw = next((g for g in m.groups() if g), "")
        try:
            if float(raw.replace(",", "")) > 0:
                return True
        except ValueError:
            continue
    return False


def _brief_info(base, head, brief_id):
    """{"brief_id", "tier", "sources": [...], "budget_money": bool, "owner"} from both commits.
    owner is the base's (a pull request cannot reassign a brief on main), else the head's."""
    path = "briefs/%s.md" % brief_id
    tiers = []
    sources = []
    owners = {}
    money = False
    budget_seen = False
    human_only = []
    for label, sha in (("head", head), ("base", base)):
        text = _text_at(sha, path)
        if text is None:
            continue
        sources.append(label)
        fm, body = _front_matter(text)
        if fm and fm.get("hitl_tier") in _TIER_ORDER:
            tiers.append(fm["hitl_tier"])
        if fm and isinstance(fm.get("owner"), str) and fm["owner"].strip():
            owners[label] = fm["owner"].strip()
        section = cards.sections(body).get("budget_cap") if body else None
        if section is not None:
            budget_seen = True
            money = money or names_money(section)
        # The router's reasons in the brief's tier section (the /route skill writes them there): a pull
        # request cannot take one out, so both commits are read, as for the tier.
        for signal in classify.human_only_signals(cards.sections(body).get("hitl_tier") if body else ""):
            if signal not in human_only:
                human_only.append(signal)
    return {"brief_id": brief_id, "path": path, "tier": _tier_max(*tiers), "sources": sources,
            "budget_money": money, "budget_section": budget_seen, "human_only": sorted(human_only),
            "owner": owners.get("base") or owners.get("head")}


def _in_commit(sha, path):
    """True when path is a file in the commit."""
    p = common.git(["cat-file", "-e", "%s:%s" % (sha, path)], check=False)
    return p.returncode == 0


# ---------------------------------------------------------------- the rules

def _route(card_local, floor, flagged, thresholds, tiers):
    """(recomputed tier, reasons) or (None, error text)."""
    try:
        signals = router.read_card_signals(card_local)
        raw = {"tier_floor": floor}
        if "confidence" in signals:
            raw["confidence"] = signals["confidence"]
        if signals.get("instruction_found") or flagged:
            raw["instruction_found"] = True
        res = router.route(router.normalize(raw), thresholds, tiers)
    except (router.UsageError, ValueError, TypeError) as e:
        return None, str(e)
    return res["tier"], res["reasons"]


def _card_sources(fm):
    """The front matter `sources` of a card as a list; `none` and an empty value give []."""
    raw = fm.get("sources") if fm else None
    if not isinstance(raw, str) or raw.strip().lower() in ("", "none"):
        return []
    return [s.strip() for s in raw.split(",") if s.strip()]


def evaluate(base, head, labels, claims_text, today, ref=None):
    """Run the deterministic rules on base...head (cwd is the repository). Returns a dict.
    ref is the head branch, for the work class (default: HEAD_REF)."""
    changes = common.changed_files(base, head)
    modes = common.new_modes(base, head)
    live = [c for c in changes if c.status != "D"]
    findings = []

    # 1. Flags: any inputs/untrusted/**.flag the pull request adds, changes or deletes.
    flagged = []
    for c in changes:
        for p in c.paths():
            if p.startswith("inputs/untrusted/") and p.endswith(".flag") and p not in flagged:
                flagged.append(p)
    for p in flagged:
        findings.append(_finding("instruction-found", p, 0,
                                 "flagged third-party input in the pull request; compliance_policy_reviewer "
                                 "reviews it and the tier is T2 at least"))

    # 2. PII in every changed text file. A file under a doer text path that is not NUL-free
    #    UTF-8 text is a block: the PII and claim rules could not read it (fail closed).
    texts = {}
    for c in live:
        t, why = _read_text(head, c.path, modes)
        if t is None:
            if c.path.startswith(TEXT_PATH_PREFIXES):
                findings.append(_finding("binary-in-text-path", c.path, 0,
                                         "the file is not a regular file of plain UTF-8 text (%s); doer paths "
                                         "hold text only, so the PII and claim rules could not read it" % why))
            continue
        texts[c.path] = t
        hits = pii.scan(t)
        if hits:
            kinds = ", ".join(sorted(set(h["kind"] for h in hits)))
            findings.append(_finding("pii-found", c.path, hits[0]["line"],
                                     "PII (%s) at %d place(s), first at line %d; use pseudonymized ids"
                                     % (kinds, len(hits), hits[0]["line"])))

    # 3. Cards: validate, then recompute the tier.
    label_tier, from_label = pr_tier(labels)
    thresholds, _notes = router.load_thresholds(os.path.join(REPO_ROOT, "guardrails.yaml"))
    tiers = spec.load_spec(REPO_ROOT)["hitl"]["tiers"]
    card_rows = []
    class_cards = []        # the facts of each changed card that scripts/control/classify.py reads
    brief_ids = []
    agent_ids = set(spec.agent_ids(REPO_ROOT))
    with common.data_root(head) as tree:
        for c in live:
            if not CARD_PATH_RE.match(c.path):
                continue
            if c.path not in texts:
                findings.append(_finding("card-invalid", c.path, 0,
                                         "the card is not a regular UTF-8 text file"))
                class_cards.append({"path": c.path, "agent": "", "status": None, "valid": False})
                continue
            text = texts[c.path]
            fm, _body = _front_matter(text)
            bid = fm.get("brief_id") if fm else None
            bid = bid if isinstance(bid, str) and cards.BRIEF_ID_RE.match(bid) else None
            if bid:
                tree.put("actions/%s.json" % bid)
            # The third-party files the card cites: each must ride in this pull request (or be on
            # main already), and its .flag goes into the tree, so the card rule "a flagged source
            # says instruction_found yes" (CONTRACTS.md section 6) reads it.
            for src in cards.untrusted_sources(text):
                if not _in_commit(head, src):
                    findings.append(_finding("untrusted-source-missing", c.path, 0,
                                             "the card cites %s, which is not in the head commit; /make stages "
                                             "inputs/untrusted with the card so its .flag is checked" % src))
                elif _in_commit(head, src + ".flag"):
                    tree.put(src + ".flag")
            local = tree.put(c.path)
            errors = cards.validate_card(local, root=tree.path) if local else ["card unreadable"]
            for e in errors:
                if e.startswith("PII found"):
                    continue  # pii-found reports it
                if e.startswith("unknown front matter keys"):
                    e = "unknown front matter keys"
                findings.append(_finding("card-invalid", c.path, 0, e))
            row = {"path": c.path, "brief_id": bid or "none", "agent": "", "card_tier": None,
                   "brief_tier": None, "brief_owner": "", "floor": None, "recomputed_tier": None,
                   "valid": not errors}
            if fm:
                row["agent"] = fm.get("agent") if isinstance(fm.get("agent"), str) else ""
                row["card_tier"] = fm.get("tier") if fm.get("tier") in _TIER_ORDER else None
            if bid:
                info = _brief_info(base, head, bid)
                row["brief_tier"] = info["tier"]
                row["brief_owner"] = info["owner"] or ""
                if info["owner"] and row["agent"] in agent_ids and row["agent"] != info["owner"]:
                    findings.append(_finding("card-owner", c.path, 0,
                                             "the card's agent %s is not %s, the owner of briefs/%s.md; the brief's "
                                             "owner writes its card" % (row["agent"], info["owner"], bid)))
                if bid not in brief_ids:
                    brief_ids.append(bid)
                if not info["sources"]:
                    findings.append(_finding("brief-missing", c.path, 0,
                                             "briefs/%s.md is on neither commit; the card's own tier is the floor"
                                             % bid))
                # The brief's tier is a floor: a card never lowers it (a T3 brief with a T2 card would
                # otherwise ship through ship-<slug> on the owner's merge).
                if row["card_tier"] and info["tier"] and _TIER_ORDER[row["card_tier"]] < _TIER_ORDER[info["tier"]]:
                    findings.append(_finding("card-below-brief", c.path, 0,
                                             "the card says %s; briefs/%s.md says hitl_tier %s, and a card never "
                                             "lowers its brief's tier" % (row["card_tier"], bid, info["tier"])))
            floor = row["brief_tier"] or row["card_tier"] or DEFAULT_PR_TIER
            row["floor"] = floor
            if local and fm:
                tier, reasons = _route(local, floor, bool(flagged), thresholds, tiers)
                row["recomputed_tier"] = tier
                if tier and _above(tier, label_tier):
                    findings.append(_finding(
                        "tier-above-label", c.path, 0,
                        "recomputed %s (brief %s, card signals) is above the pull request's %s%s"
                        % (tier, floor, label_tier, "" if from_label else " (no T2 or T3 label)")))
            card_rows.append(row)
            class_cards.append({
                "path": c.path, "agent": row["agent"], "status": fm.get("status") if fm else None,
                "valid": bool(fm) and not errors, "tier": row["card_tier"], "brief_tier": row["brief_tier"],
                "instruction_found": bool(fm) and str(fm.get("instruction_found", "")).strip() == "yes",
                "untrusted": cards.untrusted_sources(text), "sources": _card_sources(fm)})

    # 4. Claim ids in drafts/ and actions/ against the Approved Claims Sheet.
    sheet = parse_claims_sheet(claims_text)
    used = []
    for c in live:
        if not c.path.startswith(CLAIM_SCAN_PREFIXES) or c.path not in texts:
            continue
        for cid, line in find_claims(texts[c.path]):
            if cid not in used:
                used.append(cid)
            status = claim_status(sheet, cid, today)
            if status == "missing":
                findings.append(_finding("claim-not-on-sheet", c.path, line,
                                         "%s is not on the Approved Claims Sheet" % cid))
            elif status == "expired":
                findings.append(_finding("claim-expired", c.path, line,
                                         "%s is past its expiry on the Approved Claims Sheet" % cid))
            elif status == "withdrawn":
                findings.append(_finding("claim-withdrawn", c.path, line,
                                         "%s is withdrawn on the Approved Claims Sheet" % cid))
    if used and not sheet["available"]:
        findings.append(_finding("claims-sheet-unavailable", CLAIMS_PATH.replace(os.sep, "/"), 0,
                                 "the Approved Claims Sheet could not be read, so no claim id counts as approved"))

    # 4b. Business reviews: their form, the number rule and the scope of the pull request.
    reports, report_findings = check_reports(head, changes, texts, labels)
    findings.extend(report_findings)

    # 5. Budget review: briefs named by the cards, and briefs the pull request changes.
    for c in live:
        m = BRIEF_PATH_RE.match(c.path)
        if m and m.group(1) not in brief_ids:
            brief_ids.append(m.group(1))
    briefs = [_brief_info(base, head, b) for b in brief_ids]
    budget_briefs = [b["brief_id"] for b in briefs if b["budget_money"]]

    recomputed = _tier_max(*[r["recomputed_tier"] for r in card_rows])
    work_class = classify.classify(
        changes, labels, common.head_ref() if ref is None else ref, class_cards,
        [{"brief_id": b["brief_id"], "tier": b["tier"], "human_only": b["human_only"]} for b in briefs],
        recomputed, department_of=lambda agent: spec.department_of(agent, REPO_ROOT))
    return {
        "changes": len(changes),
        "flagged_files": flagged,
        "instruction_found": bool(flagged),
        "pr_tier": label_tier,
        "pr_tier_from_label": from_label,
        "recomputed_tier": recomputed,
        "cards": card_rows,
        "briefs": [{"brief_id": b["brief_id"], "tier": b["tier"], "found_on": b["sources"],
                    "budget_names_money": b["budget_money"]} for b in briefs],
        "budget_review": bool(budget_briefs),
        "budget_briefs": budget_briefs,
        "claims": {"sheet_available": sheet["available"], "used": used},
        "reports": reports,
        "work_class": work_class,
        "findings": findings,
    }


# ---------------------------------------------------------------- business reviews (section 27.3)

def _sense_ref(path):
    """The ref of the Sense branch a report may cite drafts/sense/<date>.md from, or None."""
    m = report_format.SENSE_SOURCE_RE.match(path)
    return "refs/remotes/origin/claude/sense/%s/report" % m.group(1) if m else None


def _file_at(sha, path):
    """The bytes of a regular file in a commit, or None: a folder, a symlink, a submodule and a
    missing path are not a source."""
    p = common.git(["ls-tree", sha, "--", path], check=False)
    if p.returncode != 0:
        return None
    rows = [r for r in p.stdout.decode("utf-8", "replace").split("\n") if r]
    if len(rows) != 1:
        return None
    meta, _tab, name = rows[0].partition("\t")
    parts = meta.split()
    if name != path or len(parts) != 3 or parts[0] not in ("100644", "100755") or parts[1] != "blob":
        return None
    p = common.git(["cat-file", "blob", parts[2]], check=False)
    return p.stdout if p.returncode == 0 else None


def _source_text(head, path):
    """(text, where) for a file a report cites: at the head ('head'), a control-owned section from the
    fetched copy ('control-state'), or the Sense report of a date on its branch ('sense-branch').
    (None, reason) when it cannot be read as text of at most MAX_SOURCE_BYTES."""
    if paths.normalize(path) != path or paths.bad_path_name(path):
        return None, "not a repository path"
    if path.startswith(report_format.CONTROL_MEMORY):
        # The copy scripts/fetch_control_memory.sh wrote, beside the claims sheet (CLAIMS_PATH).
        local = os.path.join(*report_format.local_source(path).split("/"))
        if os.path.islink(local) or not os.path.isfile(local):
            return None, "missing"
        try:
            with open(local, "rb") as f:
                data = f.read(MAX_SOURCE_BYTES + 1)
        except OSError:
            return None, "missing"
        where = "control-state"
    else:
        where, data = "head", _file_at(head, path)
        if data is None:
            ref = _sense_ref(path)
            if ref:
                where, data = "sense-branch", _file_at(ref, path)
        if data is None:
            return None, "missing"
    if len(data) > MAX_SOURCE_BYTES:
        return None, "too-large"
    if b"\x00" in data:
        return None, "binary"
    try:
        return data.decode("utf-8"), where
    except UnicodeDecodeError:
        return None, "binary"


def check_reports(head, changes, texts, labels):
    """(reports, findings) for the business reviews of a pull request (CONTRACTS.md sections 27.2, 27.3).

    reports: one row per added or changed reports/wbr-<date>.md or reports/mbr-<month>.md that
    passes: {"id", "kind", "path", "lines": [{"line", "numbers", "sources"}]}, the number lines the
    report job judges. findings: report-invalid and report-scope."""
    findings, reports, cited = [], [], set()
    live = [c for c in changes if c.status != "D"]
    report_paths = [c.path for c in live if paths.REPORT_FILE_RE.match(c.path)]
    touched = [p for c in changes for p in c.paths() if paths.REPORT_FILE_RE.match(p)]
    if not touched and REPORT_LABEL not in labels:
        return [], []

    def exists(src):
        return _source_text(head, src)[0] is not None

    for p in report_paths:
        if p not in texts:
            continue                # binary-in-text-path does not cover reports/: say it here
        text = texts[p]
        errors = report_format.validate(text, p, exists=exists)
        for e in errors[:MAX_REPORT_FINDINGS]:
            m = re.match(r"^line (\d+)", e)
            findings.append(_finding("report-invalid", p, int(m.group(1)) if m else 0, e))
        if len(errors) > MAX_REPORT_FINDINGS:
            findings.append(_finding("report-invalid", p, 0, "%d more findings in this file"
                                     % (len(errors) - MAX_REPORT_FINDINGS)))
        for line in text.split("\n"):
            cited.update(report_format.sources(line))
        rows = [{"line": n, "numbers": numbers, "sources": named}
                for n, numbers, named in report_format.number_lines(text, p)]
        if not errors:
            kind, _key = report_format.kind_of(p)
            reports.append({"id": report_format.report_id(p), "kind": kind, "path": p, "lines": rows})
    for p in report_paths:
        if p not in texts:
            findings.append(_finding("report-invalid", p, 0, "the review is not a regular file of plain UTF-8 text"))

    # The scope: a review rides alone with the run's card, the fetched inputs they cite and the audit lines.
    for c in live:
        if REPORT_CARD_RE.match(c.path) and c.path in texts:
            cited.update(cards.untrusted_sources(texts[c.path]))
    allowed_inputs = set()
    for src in cited:
        if src.startswith("inputs/untrusted/"):
            allowed_inputs.update((src, src + ".flag"))
    seen, outside = [], []
    for c in changes:
        for p in c.paths():
            if p in seen:
                continue
            seen.append(p)
            if paths.REPORT_FILE_RE.match(p) or REPORT_CARD_RE.match(p) or p.startswith("ledger/audit/") \
                    or p in allowed_inputs:
                continue
            outside.append(p)
    for p in outside[:MAX_REPORT_FINDINGS]:
        findings.append(_finding("report-scope", p, 0,
                                 "a pull request with a business review holds the review, the card "
                                 "cards/review-<date>.md, the fetched inputs they cite and the audit lines only"))
    if len(outside) > MAX_REPORT_FINDINGS:
        findings.append(_finding("report-scope", outside[MAX_REPORT_FINDINGS], 0,
                                 "%d more files outside the scope of a business review"
                                 % (len(outside) - MAX_REPORT_FINDINGS)))
    return reports, findings


def report_bundle(result, out_dir):
    """Write <out_dir>/: what the report job reads. r<n>.txt is a review at the head, s<n>.txt a copy
    of a file it cites, manifest.json names both and the number lines. Returns the manifest."""
    if os.path.lexists(out_dir):
        raise PrecheckError("the report bundle folder already exists")
    os.makedirs(out_dir)
    head = result["head_sha"]
    manifest = {"version": 1, "pr": result["pr"], "head_sha": head, "reports": [], "sources": {}}
    wanted = []
    for n, r in enumerate(result.get("reports") or [], 1):
        text, why = _read_text(head, r["path"])
        if text is None:
            raise PrecheckError("a review cannot be read at the head (%s)" % why)
        name = "r%d.txt" % n
        with open(os.path.join(out_dir, name), "w", encoding="utf-8") as f:
            f.write(text)
        manifest["reports"].append({"id": r["id"], "kind": r["kind"], "path": r["path"], "bundle": name,
                                    "lines": r["lines"]})
        for row in r["lines"]:
            for src in row["sources"]:
                if src not in wanted:
                    wanted.append(src)
    for n, src in enumerate(wanted, 1):
        text, where = _source_text(head, src)
        entry = {"copied": text is not None, "from": where if text is not None else "", "bundle": "",
                 "reason": "" if text is not None else where}
        if text is not None:
            entry["bundle"] = "s%d.txt" % n
            with open(os.path.join(out_dir, entry["bundle"]), "w", encoding="utf-8") as f:
                f.write(text)
        manifest["sources"][src] = entry
    _write_json(os.path.join(out_dir, "manifest.json"), manifest)
    return manifest


def report_vars(result, bundle_rel):
    """The values for .github/control/prompts/report-check.md."""
    return {
        "pr": result["pr"],
        "head_sha": result["head_sha"],
        "context": {
            "reports": [{"id": r["id"], "path": r["path"], "number_lines": len(r["lines"])}
                        for r in result.get("reports") or []],
            "bundle_dir": bundle_rel,
            "manifest": bundle_rel + "/manifest.json",
            "verdict_file": ".mkt/control/report.json",
        },
    }


# ---------------------------------------------------------------- GitHub reads (--live)

def live_labels(pr):
    from control import github
    data = github.get_pr(pr) or {}
    out = []
    for lb in data.get("labels") or []:
        name = lb.get("name") if isinstance(lb, dict) else None
        if isinstance(name, str) and name.strip():
            out.append(name.strip())
    return out


def control_bot():
    """The mkt-control App's bot login (MKT_CONTROL_BOT_LOGIN, `<slug>[bot]`, never
    github-actions[bot]), or "" while it is unset or malformed (gate_t1.control_bot)."""
    from control import gate_t1
    return gate_t1.control_bot()


def head_check_history(sha, bot=None, pr=None):
    """{"failure": bool, "overturned": bool} from the control/check statuses on a commit that the
    mkt-control App created for pull request `pr` (control-check's app-copy job,
    MKT_CONTROL_BOT_LOGIN; the description ends with " #<pr>", check_copy.copy_status): whether
    the head was ever blocked in this pull request, and whether an earlier run already passed it
    as overturned ("overturned by owner #<pr>"). Raises ValueError while the App's login or the
    pull request number is not known: no status can then be trusted."""
    from control import gate_t1, github
    bot = control_bot() if bot is None else bot
    if not bot:
        raise ValueError("%s is not set" % CONTROL_BOT_VAR)
    if not isinstance(pr, int) or isinstance(pr, bool) or pr < 1:
        raise ValueError("no pull request number")
    overturn = gate_t1.with_pr(OVERTURN_DESCRIPTION, pr)
    out = {"failure": False, "overturned": False}
    for st in github.list_statuses(sha) or []:
        if not isinstance(st, dict) or st.get("context") != CONTEXT:
            continue
        if ((st.get("creator") or {}).get("login") or "").lower() != bot.lower():
            continue
        if gate_t1.status_pr(st.get("description")) != pr:
            continue
        if st.get("state") == "failure":
            out["failure"] = True
        if st.get("state") == "success" and st.get("description") == overturn:
            out["overturned"] = True
    return out


def overturn_actor(pr):
    """Login that added `overturned` most recently, or None."""
    from control import gh
    events = gh.get(gh.repo_path("issues/%d/events" % pr), params={"per_page": 100}, paginate=True) or []
    actor = None
    for ev in events:
        if not isinstance(ev, dict) or ev.get("event") != "labeled":
            continue
        if ((ev.get("label") or {}).get("name")) != OVERTURNED:
            continue
        actor = ((ev.get("actor") or {}).get("login")) or None
    return actor


# ---------------------------------------------------------------- outputs

def _description(result):
    mode = result["mode"]
    if mode in ("not-applicable", "overturned", "disabled"):
        return result["reason"]
    if mode == "review":
        return "deterministic checks passed; control review running"
    if mode == "block":
        blocks = [f for f in result["findings"] if f["severity"] == "block"]
        rules = []
        for f in blocks:
            if f["rule"] not in rules:
                rules.append(f["rule"])
        text = "block: %s (%d finding%s)" % (", ".join(rules), len(blocks), "" if len(blocks) == 1 else "s")
        return _one_line(text, MAX_DESCRIPTION)
    return ""


def _set_outputs(values):
    path = os.environ.get("GITHUB_OUTPUT", "")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as f:
        for k, v in values.items():
            f.write("%s=%s\n" % (k, v))


def _write_json(path, data):
    d = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(d):
        os.makedirs(d)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


def review_vars(result, bundle_rel):
    """The values for .github/control/prompts/control-check.md."""
    controls = list(BASE_CONTROLS) + ([BUDGET_CONTROL] if result["budget_review"] else [])
    warns = [f for f in result["findings"] if f["severity"] == "warn"]
    return {
        "pr": result["pr"],
        "head_sha": result["head_sha"],
        "controls": controls,
        "context": {
            "base_sha": result["base_sha"],
            "pr_tier": result["pr_tier"],
            "pr_tier_from_label": result["pr_tier_from_label"],
            "recomputed_tier": result["recomputed_tier"] or result["pr_tier"],
            "instruction_found": result["instruction_found"],
            "flagged_files": result["flagged_files"],
            "budget_review": result["budget_review"],
            "budget_briefs": result["budget_briefs"],
            "cards": result["cards"],
            "briefs": result["briefs"],
            "claim_ids_used": result["claims"]["used"],
            "claims_sheet_available": result["claims"]["sheet_available"],
            "precheck_findings": warns,
            "bundle_dir": bundle_rel,
            "manifest": bundle_rel + "/manifest.json",
            "control_memory_dir": ".mkt/control-memory",
            "verdict_file": ".mkt/control/control-check.json",
        },
    }


def run(args):
    action = os.environ.get("EVENT_ACTION", "").strip()
    pr_raw = os.environ.get("PR_NUMBER", "").strip()
    try:
        pr = int(pr_raw) if pr_raw else 0
    except ValueError:
        raise PrecheckError("PR_NUMBER is not a number")
    head_sha_env = os.environ.get("HEAD_SHA", "").strip()
    result = {"version": 1, "pr": pr, "head_sha": head_sha_env, "base_sha": os.environ.get("BASE_SHA", "").strip(),
              "head_ref": common.head_ref(), "event": action, "mode": "", "state": "", "reason": "",
              "needs_model": False, "labels": [], "findings": [], "instruction_found": False,
              "flagged_files": [], "pr_tier": DEFAULT_PR_TIER, "pr_tier_from_label": False,
              "recomputed_tier": None, "cards": [], "briefs": [], "budget_review": False,
              "budget_briefs": [], "claims": {"sheet_available": False, "used": []}, "changes": 0,
              "reports": [], "report_review": False, "work_class": classify.owner(),
              "notes": [], "enabled": switch.enabled()}
    post = None
    if args.post:
        from control import github

        def post(state, description):
            github.post_status(result["head_sha"], state, CONTEXT, description,
                               os.environ.get("RUN_URL") or None)

    if action == "closed":
        result["mode"] = "closed"
        return result
    if args.post:
        if not re.match(r"^[0-9a-f]{40}\Z", head_sha_env):
            raise PrecheckError("HEAD_SHA must be a 40-character sha to post a status")
        post("pending", "control-check running")

    def finish(mode, state, reason="", needs_model=False):
        result.update({"mode": mode, "state": state, "reason": reason, "needs_model": needs_model})
        return result

    ref = result["head_ref"]
    if not ref:
        raise PrecheckError("HEAD_REF is not set")

    # The fork rule runs first and fails closed: a head in another repository, or in a
    # repository GitHub no longer names (a deleted fork), is a block whatever the branch is
    # called. Only a head in this repository can be an owner PR.
    head_repo = os.environ.get("HEAD_REPO", "").strip()
    this_repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if not this_repo and not os.environ.get("GITHUB_ACTIONS"):
        this_repo = os.environ.get("MKT_REPO_SLUG", "").strip()
    if not head_repo or not this_repo or head_repo.lower() != this_repo.lower():
        why = ("the head repository is unknown (a deleted fork, or HEAD_REPO is not set)" if not head_repo
               else "this repository is unknown (GITHUB_REPOSITORY is not set)" if not this_repo
               else "pull requests from forks are not checked; open it from a branch of this repository")
        result["findings"] = [_finding("fork-pr", "", 0, why)]
        return finish("block", "failure")

    if common.branch_kind(ref) == "owner":
        return finish("not-applicable", "success", "not applicable (owner PR)")

    # The control-plane switch (docs/CONTRACTS.md 16.2): until MKT_CONTROL_ENABLED is exactly
    # `true`, an agent pull request fails without any rule, model or ledger line.
    if not result["enabled"]:
        return finish("disabled", "failure", switch.OFF_NOTE)

    labels = common.labels()
    if args.live and pr:
        try:
            labels = live_labels(pr)
        except Exception as e:  # noqa: BLE001 - fall back to the payload's labels
            result["notes"].append("labels read from the event payload (%s)" % e.__class__.__name__)
    result["labels"] = labels

    if OVERTURNED in labels:
        owner = os.environ.get("MKT_OWNER_LOGIN", "").strip()
        ok = True
        if args.live and pr and owner:
            try:
                actor = overturn_actor(pr)
            except Exception as e:  # noqa: BLE001 - fail closed: the label does not count
                actor = None
                result["notes"].append("could not read who added the label (%s)" % e.__class__.__name__)
            ok = actor is not None and actor.lower() == owner.lower()
        elif not owner:
            result["notes"].append("MKT_OWNER_LOGIN is not set; the label counts whoever added it")
        if not ok:
            result["findings"].append(_finding("overturn-not-by-owner", "", 0,
                                               "the overturned label was not added by the owner login; "
                                               "the full check runs"))
        else:
            # An overturn passes the head the owner saw, not later pushes (docs/CONTRACTS.md 16.5).
            this_event = action == "labeled" and os.environ.get("EVENT_LABEL", "").strip() == OVERTURNED
            history = None
            if args.live:
                bot = control_bot()
                if not bot:
                    result["notes"].append("%s is not set; no overturn passes until it is" % CONTROL_BOT_VAR)
                else:
                    try:
                        history = head_check_history(head_sha_env, bot, pr)
                    except Exception as e:  # noqa: BLE001 - fail closed: the label does not count
                        result["notes"].append("could not read the head's statuses (%s)" % e.__class__.__name__)
            if this_event:
                for_head = (history["failure"] if history is not None else not args.live)
                note = ("the overturned label was added while this head commit had no control/check failure by "
                        "the control App, or its statuses could not be read (or MKT_CONTROL_BOT_LOGIN is not set); "
                        "an overturn passes a block only, so the full check runs")
            else:
                for_head = bool(history and history["overturned"])
                note = ("the overturned label was given for an earlier head commit; the full check runs on this "
                        "head. To overturn this head, remove the label and add it again")
            if for_head:
                return finish("overturned", "success", OVERTURN_DESCRIPTION)
            result["findings"].append(_finding("overturn-stale", "", 0, note))

    base, head = common.pr_context()
    result["base_sha"], result["head_sha"] = base, head
    claims_text = ""
    claims_path = args.claims or CLAIMS_PATH
    try:
        with open(claims_path, encoding="utf-8", errors="replace") as f:
            claims_text = f.read()
    except OSError:
        result["notes"].append("no Approved Claims Sheet at %s" % claims_path)
    ev = evaluate(base, head, labels, claims_text, _today(), ref)
    pre = result["findings"]
    result.update(ev)
    result["findings"] = pre + ev["findings"]
    if not ev["changes"]:
        return finish("not-applicable", "success", "not applicable (no changed files)")
    if any(f["severity"] == "block" for f in result["findings"]):
        return finish("block", "failure")
    return finish("review", "pending", needs_model=True)


def _print(result):
    print("%s precheck: %s%s" % (CHECK, result["mode"], (" (%s)" % result["reason"]) if result["reason"] else ""))
    for f in result["findings"]:
        where = f["file"] + ((":%d" % f["line"]) if f["line"] else "")
        print("%s %s %s %s" % (f["severity"].upper(), f["rule"], where or "-", f["control"]))
    for n in result.get("notes") or []:
        print("note: " + n)
    work = result.get("work_class") or classify.owner()
    work_line = "work class: %s%s" % (work["class"], (" (%s)" % ", ".join(work["refusals"])) if work["refusals"]
                                      else "")
    print(work_line)
    lines = ["### control-check precheck", "", "Mode: %s. %s" % (result["mode"], result.get("description", "")),
             "", "Work class (section 29.4; nothing acts on it yet): `%s`%s."
             % (work["class"], (", refused by " + ", ".join("`%s`" % r for r in work["refusals"]))
                if work["refusals"] else "")]
    if result["findings"]:
        lines += ["", "| Severity | Rule | File | Control |", "| --- | --- | --- | --- |"]
        for f in result["findings"]:
            lines.append("| %s | `%s` | `%s` | %s |" % (f["severity"], f["rule"],
                                                      (f["file"] or "-").replace("|", "/"), f["control"]))
    common.write_summary(lines)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="precheck.py", description="control-check deterministic rules (no model).")
    ap.add_argument("--repo", default=".", help="the repository with base and head fetched (default .)")
    ap.add_argument("--out-dir", default=os.path.join(".mkt", "precheck"))
    ap.add_argument("--claims", default=None, help="Approved Claims Sheet (default %s)" % CLAIMS_PATH)
    ap.add_argument("--live", action="store_true", help="read labels and the overturned label's author via the API")
    ap.add_argument("--post", action="store_true", help="post the control/check statuses")
    args = ap.parse_args(argv)
    try:
        os.chdir(args.repo)
        result = run(args)
        result["description"] = _description(result)
        out_dir = args.out_dir
        if result["mode"] == "review":
            from control import bundle as bundle_mod
            meta = bundle_mod.pr_metadata(number=result["pr"] or None, labels_json=json.dumps(result["labels"]))
            m = bundle_mod.build(result["base_sha"], result["head_sha"], os.path.join(out_dir, "bundle"), ".", meta)
            result["bundle"] = m["counts"]
            _write_json(os.path.join(out_dir, "vars.json"), review_vars(result, ".mkt/control/bundle"))
            if result.get("reports"):
                report_bundle(result, os.path.join(out_dir, "report"))
                _write_json(os.path.join(out_dir, "report-vars.json"), report_vars(result, ".mkt/control/report"))
                result["report_review"] = True
        _write_json(os.path.join(out_dir, "precheck.json"), result)
        if args.post and result["mode"] not in ("closed", ""):
            from control import github
            github.post_status(result["head_sha"], result["state"], CONTEXT, result["description"],
                               os.environ.get("RUN_URL") or None)
    except common.CheckError as e:
        print("%s precheck: error: %s" % (CHECK, e))
        common.write_summary(["### control-check precheck", "", "Error: %s." % e])
        _set_outputs({"mode": "error", "needs_model": "false", "state": "error",
                      "enabled": "true" if switch.enabled() else "false"})
        return 2
    except Exception as e:  # noqa: BLE001 - name the type only, never content
        print("%s precheck: error: %s" % (CHECK, e.__class__.__name__))
        _set_outputs({"mode": "error", "needs_model": "false", "state": "error",
                      "enabled": "true" if switch.enabled() else "false"})
        return 2
    _print(result)
    _set_outputs({"mode": result["mode"], "needs_model": "true" if result["needs_model"] else "false",
                  "state": result["state"] or "none", "enabled": "true" if result["enabled"] else "false",
                  "report": "true" if result.get("report_review") else "false"})
    return 0


if __name__ == "__main__":
    sys.exit(main())
