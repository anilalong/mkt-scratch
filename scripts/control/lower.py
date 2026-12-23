#!/usr/bin/env python3
"""lower: the Budget Controller's lower-only actions (roadmap Phase 4, "Freeze paths": "The
Budget Controller's lower-only actions run in a second no-model job with a spend-scope key, a
vendor key limited to pause and reduce").

It runs only in a no-model GitHub Actions job (never in a session, never in a model job), for
one lane at a time, and can do exactly two things through the lane's adapter:

    pause  TARGET              stop a campaign, ad set or card
    lower  TARGET --to AMOUNT  set a cap to a value strictly below the current cap

It can never raise a cap, resume, create or delete anything: the adapter is wrapped in
LowerOnly, which calls read_cap(), pause() and lower() only (never do(), undo() or anything
else) and checks that the new cap is below the cap the adapter reads (no readable cap: refused).

The interface (one, settled in scripts/lanes/base.py, "The lower-only protocol"). A lower
adapter is a lanes.base.Adapter subclass whose LANE is the lane, with CONDITIONAL_LOWER = True,
read_cap(target), pause(target) and lower(target, value, expected). lower() is a conditional
write: it changes the cap only while the vendor's cap is still `expected` (an ETag or version
precondition, or a decrease-only endpoint), else it changes nothing and returns
{"conflict": true}. A read, then a plain absolute write, could raise a cap that someone lowered
in between (100 read, lowered to 50 elsewhere, then set to 80); LowerOnly refuses an adapter
without CONDITIONAL_LOWER before it reads anything and refuses on a conflict. After a write that
was performed, or whose outcome it cannot tell (an exception, a malformed result), it reads the
cap again and pauses the target when the cap is unreadable or above the new value. So a lower
leaves the cap at or below what it was just before the write, or the target paused.

ADAPTERS maps a lane to its adapter module (`lanes.<module>`, whose ADAPTER is the class); the
first real spend adapter adds one entry. Phase 4 ships one: dryrun:noop (lanes.dryrun_noop),
which needs no key, calls nothing and records what it would do (its current cap is the
--current value the caller passes, so a lower with no --current is refused). Any other lane is
refused "no adapter yet", and --dry-run on another lane uses the dryrun:noop adapter as a
stand-in (NoopAdapter).

Lanes. A spend lane of policy/scopes.yaml (`<tool slug>:spend`, granted to budget_controller
with condition lower-only), or the drill lane dryrun:noop. control/trust.yaml must show
budget_controller at L3 with lower=L3 (ladder.control_holds_lane), read from control-state, or
from --trust FILE for a local dry run.

The key. A vendor adapter (LOWER_KEY_REQUIRED) needs the spend-scope key, the secret
MKT_LANE_<SLUG>_KEY of the Actions environment lane-<slug> of the spend lane (deployment
branch main). Only the heartbeat's lower job declares that environment; it passes the value as
LOWER_LANE_KEY. This script removes LOWER_LANE_KEY from its own environment before anything
else (so no child process, such as gh for the ledger line, inherits it), hands it to the
adapter's constructor, and never prints or records it.

What never stops a lower. A kill row, a freeze row, a takedown row and the 72-hour pause
(pause_72h) are never read here: lowering spend is always allowed. CLAUDE.md rule 14 gives the
controls L3 for pause and lower; the roadmap pauses T1 and T2 external actions after 72 hours
"and the controls keep running"; the kill workflow runs STOP ALL as the Chief of Staff and the
Budget Controller; a pause or a lower only reduces what is live (as an undo does, CONTRACTS.md
22.5). What stops the lower path: MKT_CONTROL_ENABLED, MKT_GUARDRAILS_LOWER and the lane switch
MKT_LANE_<SLUG>_ENABLED (none exactly `true`), and budget_controller without lower=L3 in
control/trust.yaml.

Subcommands (exit 0 done, 1 refused by a guard, 2 error):

    lower.py run --lane LANE --target TARGET (--pause | --to AMOUNT) --reason TEXT
                 [--current AMOUNT] [--trust FILE] [--dry-run] [--out FILE]
                 [--ledger --workflow heartbeat]
        One action. The heartbeat's check step calls it for each campaign of a guardrail trip
        (guardrails_eval.py), with GITHUB_TOKEN and no key. On a lane whose adapter needs the
        key it performs nothing: while MKT_GUARDRAILS_LOWER and the lane switch (LANE_VARS) are
        exactly `true` it prints a record with "deferred": "lower-job" (exit 0: the lower job
        performs it); otherwise it refuses with the switch that is off (pause it by hand).

    lower.py plan --plan .mkt/heartbeat/plan.json
        The check job's planner step: the pauses of the plan's guardrails.trips[].lower records
        that the lower job performs, written to GITHUB_OUTPUT as `lanes` (the matrix: id, slug,
        environment lane-<slug>, key MKT_LANE_<SLUG>_KEY, switch) and `pauses` (lane, target,
        reason, rows, mode, fired_at, crossing_age_seconds, sla_seconds). A lane is planned
        only when MKT_GUARDRAILS_LOWER is exactly `true`, its switch in LANE_VARS is exactly
        `true`, it has an adapter, and it is a lower-only spend lane; in a dry-run plan only the
        drill lane dryrun:noop is planned (the replayed ledger is not real spend). Nothing
        planned: `lanes` is [] and the lower job does not start.

    lower.py job [--lane LANE] [--now ISO] [--trust FILE] [--out FILE] [--workflow heartbeat]
        The heartbeat's lower job, one lane (LOWER_LANE) of the matrix, in the environment
        lane-<slug>, with the App token (GH_TOKEN), the key (LOWER_LANE_KEY), the planned
        pauses (LOWER_PAUSES), LANE_VARS and MKT_GUARDRAILS_LOWER. It refuses unless
        MKT_GUARDRAILS_LOWER and the lane switch are exactly `true`, a vendor adapter has its
        key, and a pause of a dry-run plan is on dryrun:noop. Each pause goes through
        lower_action() and LowerOnly, then one line in control/ledger/actions.md (state_commit,
        message "heartbeat: ledger actions, one line"). A pause that was refused, failed or is
        in doubt opens one `page` issue (title "page: lower <target> on <lane> not paused").
        It prints the latency from the crossing to the end of each pause (crossing_age_seconds
        plus the time since fired_at); --now fixes the job's start time (drills, tests).

    lower.py failed
        The heartbeat's lower-failed job (GITHUB_TOKEN with issues write, no environment, no
        secret): it runs when check planned a lane and the lower job did not end in success, for
        example when the App token could not be minted in an empty lane-<slug> before lower.py
        ran. From LOWER_LANES, LOWER_PAUSES and LOWER_RESULT (needs.lower.result) it opens one
        `page` issue "page: lower job did not finish for <lanes> <date>" (date in MKT_TZ; an open
        issue with that title is reused) that lists every planned pause to pause by hand: the
        trigger stays fired, so no later run plans it again. Exit 0 when the page is open, 2 when
        it could not be opened.

Vendor ids and the PII scan. A target is written verbatim in a page title and body and in the
ledger outcome, because you pause it by hand when the lower path cannot; _TARGET validated it,
so those writes pass it as an id the PII scan skips (lib.pii.scan ids): a numeric campaign id
passes the card number check about one time in ten. The reason never refuses an action: it is a
label kept only in --out (clean_reason: one line, at most 140 characters, "no reason given"
when empty, "withheld: ..." when it fails the PII scan with the target skipped).

Records. Every action prints one JSON record (lane, target, op, from, to, would, performed,
action id lower-<12 hex>, request hash, time; deferred, doubt, paused_after and after when they
apply); --out also writes it with the reason. The ledger line: time, action id, lane,
budget_controller, `-`, `-`, request hash, outcome, `-`. The outcome is "done: <would>" when the
vendor changed, "in-doubt: <would>" when the outcome cannot be told (check the vendor), else
"recorded (<lane>): would <would>". The reason stays out of the ledger. Raising a cap again is
an owner action.

Refuses inside a Claude Code session (ROLE, CLAUDE_CODE_REMOTE or CLAUDECODE set).
"""

import datetime
import decimal
import hashlib
import importlib
import json
import os
import re
import sys
import time

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import REPO_ROOT, WORKFLOWS  # noqa: E402
from control import gate_t1, gh, ladder  # noqa: E402
from control import state_commit as sc  # noqa: E402
from lanes import base, dryrun_noop, registry  # noqa: E402
from lib import pii, runclock  # noqa: E402

__all__ = ["OPS", "AGENT", "LowerRefused", "NoopAdapter", "LowerOnly", "ADAPTERS", "spend_lanes", "adapter_class",
           "adapter_for", "request_hash", "lower_action", "ledger_columns", "lower_route", "lane_entry",
           "plan_lower_job", "parse_pauses", "run_job", "parse_lanes", "failed_page", "run_failed", "clean_reason",
           "main", "LOWER_SWITCH", "KEY_ENV", "LANE_ENV", "PAUSES_ENV", "LANES_ENV", "RESULT_ENV", "DEFERRED",
           "NO_REASON", "REASON_WITHHELD"]

OPS = ("pause", "lower")
AGENT = "budget_controller"
MAX_REASON = 140
NO_REASON = "no reason given"
REASON_WITHHELD = "withheld: the reason failed the PII scan"
MAX_PAUSES = 50
MAX_LANES = 20
DEFERRED = "lower-job"
SWITCH_ON = "true"
# The heartbeat's lower job (CONTRACTS.md 24.5): its own switch, and the names of its step env.
LOWER_SWITCH = "MKT_GUARDRAILS_LOWER"
KEY_ENV = "LOWER_LANE_KEY"
LANE_ENV = "LOWER_LANE"
PAUSES_ENV = "LOWER_PAUSES"
LANE_VARS_ENV = "LANE_VARS"
PAGE_MARKER = "<!-- lower -->"
# The heartbeat's lower-failed job (CONTRACTS.md 24.5): the planned lanes, and the lower job's result.
LANES_ENV = "LOWER_LANES"
RESULT_ENV = "LOWER_RESULT"
JOB_RESULTS = ("success", "failure", "cancelled", "skipped")
FAILED_MARKER = "<!-- lower-failed -->"
_TARGET = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}\Z")
_AMOUNT = re.compile(r"^(0|[1-9][0-9]{0,11})(\.[0-9]{1,2})?\Z")
_ROW = re.compile(r"^g[0-9]{2}\Z")

# lane id -> the module whose ADAPTER serves it through the lower-only protocol (lanes.base).
# The first real spend adapter adds its line here, e.g. "meta-ads-api:spend": "lanes.meta_ads_spend".
ADAPTERS = {gate_t1.DRYRUN_LANE: "lanes.dryrun_noop"}
# The --dry-run stand-in for any lane: records what it would do, calls nothing.
NoopAdapter = dryrun_noop.DryrunNoop


class LowerRefused(Exception):
    """The request is not a lower-only action, or a rule refused it. Exit 1."""


def _amount(text, what):
    if text is None:
        return None
    s = str(text).strip()
    if not _AMOUNT.match(s):
        raise LowerRefused("%s must be a non-negative amount with at most two decimals" % what)
    return decimal.Decimal(s)


def _utc(dt=None):
    return (dt or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_time(text):
    try:
        return datetime.datetime.strptime(str(text or ""), "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=datetime.timezone.utc)
    except ValueError:
        return None


# ---------------------------------------------------------------- the lower-only view

class LowerOnly(object):
    """The only view of an adapter this script uses: pause, or lower strictly below the cap with a
    conditional write (the cap must still be the one read), then a read back."""

    def __init__(self, adapter):
        self._adapter = adapter

    def _read(self, target):
        """The cap as a Decimal, or None when it is unreadable (None, not an amount, an error)."""
        try:
            raw = self._adapter.read_cap(target)
        except Exception:  # noqa: BLE001 - an unreadable cap is a refusal or a pause, never a crash
            return None
        if raw is None or isinstance(raw, bool):
            return None
        try:
            return _amount(raw, "the current cap")
        except LowerRefused:
            return None

    def _pause(self, target):
        """(result, error class name or None): the adapter's pause, never raising."""
        try:
            return base.check_lower_result(self._adapter.pause(target)), None
        except base.Unsupported:
            return base.check_lower_result(None), "Unsupported"
        except Exception as e:  # noqa: BLE001
            return base.check_lower_result(None), e.__class__.__name__

    def pause(self, target):
        res, err = self._pause(target)
        out = {"op": "pause", "from": None, "to": None, "would": res["would"] or "pause %s" % target,
               "performed": res["performed"] is True}
        if err == "Unsupported":
            raise LowerRefused("the lane's adapter has no pause()")
        if err or res["performed"] is None:
            out["doubt"] = ("the adapter's pause raised %s" % err) if err else "the adapter's pause gave no clear result"
        return out

    def lower(self, target, value):
        if value is None or value < 0:
            raise LowerRefused("lower needs a target cap of 0 or more")
        if getattr(type(self._adapter), "CONDITIONAL_LOWER", False) is not True:
            raise LowerRefused("the adapter has no conditional lower(target, value, expected): a read and a plain "
                               "write could raise a cap that changed in between")
        current = self._read(target)
        if current is None:
            raise LowerRefused("the current cap cannot be read, so a lower cannot be proven")
        if not value < current:
            raise LowerRefused("the new cap is not below the current cap: lower-only never raises or keeps a cap")
        err = None
        try:
            res = base.check_lower_result(self._adapter.lower(target, value, current))
        except base.Unsupported:
            raise LowerRefused("the lane's adapter has no lower()")
        except Exception as e:  # noqa: BLE001 - the write's outcome is unknown: read back below
            res, err = base.check_lower_result(None), e.__class__.__name__
        if err is None and res["conflict"] and res["performed"] is False:
            raise LowerRefused("the cap changed between the read and the write, and the conditional write changed "
                               "nothing; run again to lower from the new cap")
        out = {"op": "lower", "from": str(current), "to": str(value),
               "would": res["would"] or "lower %s from %s to %s" % (target, current, value),
               "performed": res["performed"] is True}
        if err is not None or res["performed"] is not False:
            # Performed, or cannot tell: read the cap back. Unreadable or above the new value means the
            # write did not hold (or the cap was raised right after it): stop the spend.
            after = self._read(target)
            if err is not None or res["performed"] is None or res["conflict"]:
                out["doubt"] = ("the adapter's lower raised %s" % err) if err else \
                    "the adapter's lower gave no clear result"
            if after is None or after > value:
                paused, perr = self._pause(target)
                out.update(paused_after=True, after=None if after is None else str(after),
                           would="%s; the cap then read %s, above %s, so %s was paused" % (
                               out["would"], "nothing" if after is None else after, value, target))
                out["performed"] = out["performed"] or paused["performed"] is True
                if perr or paused["performed"] is not True:
                    out["doubt"] = ("%s; " % out["doubt"] if out.get("doubt") else "") + \
                        "the pause after the write did not report done"
                    out["would"] = out["would"].replace("was paused", "was to be paused")
            else:
                out["after"] = str(after)
        return out


# ---------------------------------------------------------------- lanes and adapters

def spend_lanes(grants):
    """Lanes of policy/scopes.yaml that budget_controller holds as spend, lower-only, plus dryrun:noop."""
    out = set([gate_t1.DRYRUN_LANE])
    for g in grants:
        if g.get("agent") == AGENT and g.get("scope") == "spend" and g.get("condition") == "lower-only":
            out.add(str(g.get("lane")))
    return sorted(out)


def adapter_class(lane):
    """The lower adapter class of a lane (ADAPTERS), checked against the protocol. Raises LowerRefused."""
    ref = ADAPTERS.get(lane)
    if ref is None:
        raise LowerRefused("lane %s has no adapter yet; Phase 4 ships dryrun:noop only" % lane)
    if isinstance(ref, str):
        if not re.match(r"^lanes\.[a-z][a-z0-9_]*\Z", ref) or ref in ("lanes.base", "lanes.registry"):
            raise LowerRefused("lane %s: the adapter must be a module lanes.<name>" % lane)
        try:
            cls = getattr(importlib.import_module(ref), "ADAPTER", None)
        except ImportError:
            raise LowerRefused("lane %s: the adapter module cannot be imported" % lane)
    else:
        cls = ref
    errors = base.check_lower_adapter(cls, lane)
    if errors:
        raise LowerRefused("lane %s: %s" % (lane, "; ".join(errors)))
    return cls


def adapter_for(lane, current=None, key=None):
    """An instance of the lane's lower adapter. dryrun:noop gets the drill's cap stand-in."""
    cls = adapter_class(lane)
    if issubclass(cls, dryrun_noop.DryrunNoop):
        return cls(key=key, cap=current)
    return cls(key=key)


def _lane_switch_on(lane, env):
    try:
        return gate_t1.switches(lane, (env or {}).get(LANE_VARS_ENV, ""))["enabled"]
    except ValueError:
        return False


def lower_route(lane, env):
    """(True, "") when the heartbeat's lower job will perform a pause on this lane: the variable
    MKT_GUARDRAILS_LOWER and the lane switch (LANE_VARS) both exactly `true`. Else (False, why)."""
    env = env if env is not None else os.environ
    if env.get(LOWER_SWITCH, "") != SWITCH_ON:
        return False, ("%s is not exactly `true`, so the heartbeat's lower job does not run; pause it by hand"
                       % LOWER_SWITCH)
    if not _lane_switch_on(lane, env):
        return False, ("the lane switch %s is not exactly `true`, so the lower job does not run for this lane; "
                       "pause it by hand" % gate_t1.switch_name(lane, "ENABLED"))
    return True, ""


def lane_entry(lane):
    """The lower job's matrix entry for a lane: the names CONTRACTS.md 22.1 derives from its id."""
    n = registry.names(lane)
    return {"id": lane, "slug": n["slug"], "environment": n["environment"], "key": n["key_variable"],
            "switch": n["enabled_variable"]}


def request_hash(lane, target, op, to, at):
    canon = json.dumps({"lane": lane, "target": target, "op": op, "to": None if to is None else str(to), "at": at},
                       sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def _trust(path):
    if path:
        with open(path, encoding="utf-8") as f:
            return ladder.parse_trust(f.read())
    text, _sha = sc.read(sc.TRUST_PATH)
    if text is None:
        raise LowerRefused("control/trust.yaml is missing on control-state")
    return ladder.parse_trust(text)


# ---------------------------------------------------------------- one action

def clean_reason(text, target=None):
    """The reason as recorded: one line of at most MAX_REASON characters, never a refusal. The reason is
    a label (only --out keeps it), so its text never stops a pause: empty is NO_REASON, longer is cut,
    and one that fails the PII scan (the target, which _TARGET validated, is skipped: the heartbeat's
    reason "guardrail g02: <campaign>" names it) is REASON_WITHHELD."""
    reason = " ".join(str(text or "").split())[:MAX_REASON].strip()
    if not reason:
        return NO_REASON
    if pii.scan(reason, [target] if pii.is_id(target) else ()):
        return REASON_WITHHELD
    return reason


def lower_action(lane, target, op, to=None, current=None, reason="", trust=None, grants=None, at=None,
                 adapter=None, root=None, key=None, defer_without_key=False, env=None):
    """Check the request, then call the adapter through LowerOnly. Returns the record.

    adapter: an adapter instance (tests, the --dry-run stand-in); default the lane's (ADAPTERS)
    with key. A lane whose adapter needs the key and has none: with defer_without_key (the check
    step) a deferred record when the lower job will perform it (lower_route), else refused."""
    root = root or REPO_ROOT
    if op not in OPS:
        raise LowerRefused("the only actions are pause and lower")
    if not isinstance(target, str) or not _TARGET.match(target):
        raise LowerRefused("the target is an id: letters, digits, dot, dash, colon, underscore")
    reason = clean_reason(reason, target)
    grants = grants if grants is not None else gate_t1.load_grants(root)
    if lane not in spend_lanes(grants):
        raise LowerRefused("lane %s is not a lower-only spend lane of budget_controller" % lane)
    if not ladder.control_holds_lane(trust or {}, AGENT, "lower", root):
        raise LowerRefused("budget_controller does not hold lower=L3 in control/trust.yaml")
    value = _amount(to, "--to") if op == "lower" else None
    if op == "lower" and value is None:
        raise LowerRefused("lower needs --to")
    if op == "pause" and to is not None:
        raise LowerRefused("pause takes no --to")
    cur = _amount(current, "--current") if current is not None else None
    at = at or _utc()
    digest = request_hash(lane, target, op, value, at)
    rec = {"lane": lane, "target": target, "op": op, "from": None, "to": None if value is None else str(value),
           "would": "", "performed": False, "agent": AGENT, "action_id": "lower-%s" % digest[:12],
           "request_hash": digest, "at": at, "reason": reason}
    if adapter is None:
        cls = adapter_class(lane)
        if cls.LOWER_KEY_REQUIRED and not key:
            if not defer_without_key:
                raise LowerRefused("the spend-scope key %s is not set in the Actions environment %s"
                                   % (registry.names(lane)["key_variable"], registry.names(lane)["environment"]))
            ok, why = lower_route(lane, env)
            if not ok:
                raise LowerRefused("no spend-scope key in this job and %s" % why)
            rec.update(deferred=DEFERRED, would=("pause %s" % target) if op == "pause" else
                       "lower %s to %s" % (target, value))
            return rec
        adapter = adapter_for(lane, cur, key)
    wrapped = LowerOnly(adapter)
    res = wrapped.pause(target) if op == "pause" else wrapped.lower(target, value)
    rec.update({k: res[k] for k in ("from", "to", "would") if k in res})
    rec["performed"] = bool(res.get("performed"))
    for k in ("doubt", "paused_after", "after"):
        if k in res:
            rec[k] = res[k]
    return rec


def ledger_columns(rec):
    if rec.get("doubt"):
        outcome = "in-doubt: %s" % rec["would"]
    elif rec["performed"]:
        outcome = "done: %s" % rec["would"]
    else:
        outcome = "recorded (%s): would %s" % (rec["lane"], rec["would"])
    return [rec["at"], rec["action_id"], rec["lane"], AGENT, "-", "-", rec["request_hash"], outcome, "-"]


def _public(rec):
    out = dict(rec)
    out.pop("reason", None)
    return out


# ---------------------------------------------------------------- plan: the lower job's input

def _sla(value):
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0 else None


def plan_lower_job(plan, env=None, grants=None, root=None):
    """{"lanes": [matrix entries], "pauses": [...], "notes": [...], "errors": [...]} for the lower
    job, from a heartbeat plan (guardrails.trips[].lower, the records guardrails_eval.py wrote)."""
    env = env if env is not None else os.environ
    out = {"lanes": [], "pauses": [], "notes": [], "errors": []}
    raw = env.get(LOWER_SWITCH, "")
    if raw != SWITCH_ON and raw.strip().lower() == SWITCH_ON:
        # GitHub's == ignores case, so the job's if would pass: the planner decides exactly, and says so.
        out["errors"].append("%s is a variant of `true` (case or spaces): the lower job stays off until it is "
                             "exactly `true`" % LOWER_SWITCH)
        return out
    g = (plan or {}).get("guardrails") if isinstance(plan, dict) else None
    if not isinstance(g, dict):
        out["notes"].append("the plan has no guardrail evaluation: nothing to pause")
        return out
    mode = g.get("mode")
    if mode not in ("dry-run", "live"):
        out["errors"].append("the plan's guardrail mode is not dry-run or live: nothing planned")
        return out
    try:
        grants = grants if grants is not None else gate_t1.load_grants(root or REPO_ROOT)
    except gate_t1.GateError as e:
        out["errors"].append("%s: nothing planned" % e)
        return out
    lanes_ok = spend_lanes(grants)
    merged = {}
    for trip in g.get("trips") or []:
        if not isinstance(trip, dict) or trip.get("does") != "lower":
            continue
        row = str(trip.get("id") or "")
        for rec in trip.get("lower") or []:
            if not isinstance(rec, dict):
                continue
            lane, target = rec.get("lane"), rec.get("target")
            if not (isinstance(lane, str) and base.LANE_ID_RE.match(lane)) or \
                    not (isinstance(target, str) and _TARGET.match(target)):
                out["errors"].append("a planned pause of %s names no valid lane and target" % (row or "a trip"))
                continue
            if lane not in lanes_ok:
                out["notes"].append("%s %s: %s is not a lower-only spend lane; not planned" % (row, target, lane))
                continue
            if mode != "live" and lane != gate_t1.DRYRUN_LANE:
                out["notes"].append("%s %s on %s: a dry run plans only the drill lane %s (the replayed ledger is "
                                    "not real spend)" % (row, target, lane, gate_t1.DRYRUN_LANE))
                continue
            reason = " ".join(str(rec.get("reason") or "guardrail %s: %s" % (row, trip.get("scope") or lane)).split())
            entry = merged.get((lane, target))
            sla = _sla(rec.get("sla_seconds"))
            age = rec.get("crossing_age_seconds")
            age = float(age) if isinstance(age, (int, float)) and not isinstance(age, bool) and age >= 0 else None
            if entry is None:
                entry = merged[(lane, target)] = {
                    "lane": lane, "target": target, "reason": reason[:MAX_REASON], "rows": [], "mode": mode,
                    "fired_at": rec.get("fired_at") if _parse_time(rec.get("fired_at")) else None,
                    "crossing_age_seconds": age, "sla_seconds": sla}
            else:
                # The same campaign paused by two rows: one pause, the strictest SLA, the oldest crossing.
                if sla is not None and (entry["sla_seconds"] is None or sla < entry["sla_seconds"]):
                    entry["sla_seconds"] = sla
                if age is not None and (entry["crossing_age_seconds"] is None or age > entry["crossing_age_seconds"]):
                    entry["crossing_age_seconds"] = age
            if _ROW.match(row) and row not in entry["rows"]:
                entry["rows"].append(row)
    pauses = sorted(merged.values(), key=lambda p: (p["lane"], p["target"]))
    if not pauses:
        out["notes"].append("no planned pause for the lower job")
        return out
    if env.get(LOWER_SWITCH, "") != SWITCH_ON:
        out["notes"].append("%d pause(s) planned, but %s" % (len(pauses), lower_route(pauses[0]["lane"], env)[1]))
        return out
    lanes = []
    for lane in sorted(set(p["lane"] for p in pauses)):
        on, why = lower_route(lane, env)
        if not on:
            out["notes"].append("%s: %s" % (lane, why))
            continue
        try:
            adapter_class(lane)
        except LowerRefused as e:
            out["notes"].append("%s: %s (the check step's lower.py call reported it)" % (lane, e))
            continue
        lanes.append(lane)
    keep = [p for p in pauses if p["lane"] in lanes]
    if len(lanes) > MAX_LANES or len(keep) > MAX_PAUSES:
        out["errors"].append("more than %d lanes or %d pauses planned: the first ones only; pause the rest by hand"
                             % (MAX_LANES, MAX_PAUSES))
        lanes = lanes[:MAX_LANES]
        keep = [p for p in keep if p["lane"] in lanes][:MAX_PAUSES]
    out["lanes"] = [lane_entry(lane) for lane in lanes]
    out["pauses"] = keep
    return out


def _compact(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _write_outputs(pairs):
    path = os.environ.get("GITHUB_OUTPUT", "")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as f:
        for k, v in pairs:
            f.write("%s=%s\n" % (k, v))


def _summary(lines):
    path = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if path and lines:
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")


def plan_command(args):
    try:
        with open(args.plan, encoding="utf-8") as f:
            plan = json.load(f)
        if not isinstance(plan, dict):
            raise ValueError("not an object")
    except (OSError, ValueError) as e:
        _write_outputs([("lanes", "[]"), ("pauses", "[]"), ("count", "0")])
        sys.stderr.write("lower.py: plan: cannot read the heartbeat plan (%s): nothing planned\n" % e.__class__.__name__)
        return 2
    res = plan_lower_job(plan)
    _write_outputs([("lanes", _compact(res["lanes"])), ("pauses", _compact(res["pauses"])),
                    ("count", str(len(res["pauses"])))])
    for n in res["notes"]:
        sys.stdout.write("lower plan: %s\n" % n)
    for p in res["pauses"]:
        sys.stdout.write("lower plan: pause %s on %s (%s) in the lower job\n" % (p["target"], p["lane"],
                                                                                 ",".join(p["rows"]) or "-"))
    for e in res["errors"]:
        sys.stderr.write("lower.py: plan: %s\n" % e)
    return 2 if res["errors"] else 0


# ---------------------------------------------------------------- job: the heartbeat's lower job

def parse_pauses(text, lane):
    """(pauses of this lane, errors) from the LOWER_PAUSES JSON the planner wrote."""
    try:
        data = json.loads(text or "[]")
    except ValueError:
        return [], ["%s is not JSON" % PAUSES_ENV]
    if not isinstance(data, list):
        return [], ["%s is not a list" % PAUSES_ENV]
    out, errors = [], []
    for p in data[:MAX_PAUSES * MAX_LANES]:
        if not isinstance(p, dict):
            errors.append("a planned pause is not an object")
            continue
        if p.get("lane") != lane:
            continue
        if not (isinstance(p.get("target"), str) and _TARGET.match(p["target"])):
            errors.append("a planned pause names no valid target")
            continue
        if p.get("mode") not in ("dry-run", "live"):
            errors.append("a planned pause of %s has no mode" % p["target"])
            continue
        out.append(p)
    if len(out) > MAX_PAUSES:
        errors.append("more than %d pauses for one lane: the first ones only" % MAX_PAUSES)
        out = out[:MAX_PAUSES]
    return out, errors


def _latency(pause, started, elapsed):
    fired = _parse_time(pause.get("fired_at"))
    age = pause.get("crossing_age_seconds")
    if fired is None or not isinstance(age, (int, float)) or isinstance(age, bool):
        return None, None
    lat = round(max(0.0, float(age)) + max(0.0, (started - fired).total_seconds()) + elapsed, 1)
    sla = pause.get("sla_seconds")
    return lat, (lat <= sla) if isinstance(sla, int) and not isinstance(sla, bool) else None


def _page(lane, target, outcome, detail, owner, slug=None):
    from control import ship   # the lane jobs' page machinery (CONTRACTS.md 22.7)
    run = "%s/%s/actions/runs/%s" % (os.environ.get("GITHUB_SERVER_URL", "https://github.com"),
                                     os.environ.get("GITHUB_REPOSITORY", ""), os.environ.get("GITHUB_RUN_ID", ""))
    title = "page: lower %s on %s not paused" % (target, lane)
    lines = ["The heartbeat's lower job (budget_controller, lower-only) did not pause `%s` on `%s`: %s, `%s`."
             % (target, lane, outcome, detail[:200]),
             "Pause it by hand in the vendor's console now. Then check the lane environment `%s` (its spend-scope "
             "key `%s` and the App secrets), the switches `%s` and `%s`, and `lower=L3` of budget_controller in "
             "`control/trust.yaml`, and re-run the job." % (registry.names(lane)["environment"],
                                                           registry.names(lane)["key_variable"], LOWER_SWITCH,
                                                           registry.names(lane)["enabled_variable"]),
             "Run: %s" % run]
    # The target is written verbatim (you pause it by hand); _TARGET validated it, so the PII scan
    # skips it: a numeric campaign id can pass the card number check.
    return ship.open_page(title, lines, owner, PAGE_MARKER, slug=slug, ids=[target] if pii.is_id(target) else ())


def run_job(lane, pauses_text, key, env, trust=None, trust_path=None, now=None, workflow="heartbeat", root=None,
            ledger=True, page=True, grants=None):
    """The lower job for one lane. Returns {"lane", "records", "refused", "errors", "pages", "notes"}
    and the exit code. Every pause is attempted; a kill row, a freeze or the 72-hour pause is never read."""
    root = root or REPO_ROOT
    started = now or datetime.datetime.now(datetime.timezone.utc)
    t0 = time.monotonic()
    out = {"lane": lane, "records": [], "refused": [], "errors": [], "pages": [], "notes": []}
    owner = (env.get("MKT_OWNER_LOGIN") or "").strip()

    def fail(target, outcome, detail):
        if not page:
            return
        try:
            out["pages"].append(_page(lane, target, outcome, detail, owner))
        except Exception as e:  # noqa: BLE001 - a page that cannot open is an error, never a crash
            out["errors"].append("page not opened for %s (%s)" % (target, e.__class__.__name__))

    if not (isinstance(lane, str) and base.LANE_ID_RE.match(lane)):
        out["refused"].append({"target": "-", "why": "%s is not a lane id" % LANE_ENV})
        return out, 1
    if env.get(LOWER_SWITCH, "") != SWITCH_ON:
        # GitHub's == ignores case, so a case variant such as TRUE starts the job: stop red, page.
        why = "%s is not exactly `true`; nothing ran" % LOWER_SWITCH
        out["refused"].append({"target": "-", "why": why})
        fail("every-planned-target", "refused", why)
        return out, 1
    pauses, perr = parse_pauses(pauses_text, lane)
    out["errors"].extend(perr)
    if not pauses:
        out["notes"].append("no planned pause for %s" % lane)
        return out, 2 if out["errors"] else 0
    try:
        grants = grants if grants is not None else gate_t1.load_grants(root)
    except gate_t1.GateError as e:
        grants, setup = None, str(e)
    else:
        setup = None
        if lane not in spend_lanes(grants):
            setup = "lane %s is not a lower-only spend lane of budget_controller" % lane
        elif not _lane_switch_on(lane, env):
            setup = "the lane switch %s is not exactly `true`" % gate_t1.switch_name(lane, "ENABLED")
    if setup is None:
        try:
            cls = adapter_class(lane)
            if cls.LOWER_KEY_REQUIRED and not key:
                setup = "the spend-scope key %s is not set in the Actions environment %s" % (
                    registry.names(lane)["key_variable"], registry.names(lane)["environment"])
        except LowerRefused as e:
            setup = str(e)
    if setup is None and trust is None:
        try:
            trust = _trust(trust_path)
        except (LowerRefused, ladder.TrustError) as e:
            setup = str(e)
        except (sc.StateError, gh.GhError, OSError) as e:
            out["errors"].append("control/trust.yaml unreadable (%s)" % e.__class__.__name__)
            for p in pauses:
                fail(p["target"], "error", "control/trust.yaml unreadable")
            return out, 2
    if setup is not None:
        for p in pauses:
            out["refused"].append({"target": p["target"], "why": setup})
            fail(p["target"], "refused", setup)
        return out, 1
    for p in pauses:
        target = p["target"]
        if p["mode"] != "live" and lane != gate_t1.DRYRUN_LANE:
            why = "a dry-run plan never pauses a vendor lane"
            out["refused"].append({"target": target, "why": why})
            fail(target, "refused", why)
            continue
        at = _utc(started + datetime.timedelta(seconds=time.monotonic() - t0))
        try:
            adapter = adapter_for(lane, None, key)
            rec = lower_action(lane, target, "pause", reason=p.get("reason") or "guardrail: %s" % lane, trust=trust,
                               grants=grants, at=at, adapter=adapter, root=root)
        except LowerRefused as e:
            out["refused"].append({"target": target, "why": str(e)})
            fail(target, "refused", str(e))
            continue
        rec["rows"] = [r for r in (p.get("rows") or []) if isinstance(r, str) and _ROW.match(r)]
        rec["latency_seconds"], rec["within_sla"] = _latency(p, started, time.monotonic() - t0)
        if ledger:
            try:
                rec["ledger"] = sc.append_ledger_line("actions", ledger_columns(rec), workflow,
                                                      ids=[target]).get("changed")
            except (sc.StateError, gh.GhError) as e:
                out["errors"].append("ledger line not written for %s (%s)" % (target, e.__class__.__name__))
        if rec.get("doubt"):
            out["errors"].append("pause of %s in doubt: %s" % (target, rec["doubt"]))
            fail(target, "in doubt", rec["doubt"])
        out["records"].append(rec)
    code = 2 if out["errors"] else (1 if out["refused"] else 0)
    return out, code


def job_command(args, key):
    env = os.environ
    lane = args.lane or env.get(LANE_ENV, "")
    now = None
    if args.now:
        now = _parse_time(args.now)
        if now is None:
            sys.stderr.write("lower.py: job: --now is YYYY-MM-DDTHH:MM:SSZ\n")
            return 2
    res, code = run_job(lane, env.get(PAUSES_ENV, ""), key, env, trust_path=args.trust, now=now,
                        workflow=args.workflow)
    doc = dict(res, records=[_public(r) for r in res["records"]])
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(dict(res), f, indent=2)
            f.write("\n")
    sys.stdout.write(json.dumps(doc) + "\n")
    lines = []
    for r in res["records"]:
        lat = r.get("latency_seconds")
        lines.append("lower %s: %s %s%s" % (lane, "done" if r["performed"] else "recorded", r["would"],
                                            "" if lat is None else ", latency %s s from the crossing (within SLA: %s)"
                                            % (lat, r.get("within_sla"))))
    for x in res["refused"]:
        lines.append("lower %s: %s refused: %s" % (lane, x["target"], x["why"]))
    for e in res["errors"]:
        sys.stderr.write("lower.py: job: %s\n" % e)
        lines.append("lower %s: error: %s" % (lane, e))
    _summary(lines)
    return code


# ---------------------------------------------------------------- failed: the heartbeat's lower-failed job

def parse_lanes(text):
    """(lane ids, errors) from the LOWER_LANES JSON the planner wrote (the lower job's matrix)."""
    try:
        data = json.loads(text or "[]")
    except ValueError:
        return [], ["%s is not JSON" % LANES_ENV]
    if not isinstance(data, list):
        return [], ["%s is not a list" % LANES_ENV]
    out, errors = [], []
    for entry in data[:MAX_LANES]:
        lane = entry.get("id") if isinstance(entry, dict) else None
        if not (isinstance(lane, str) and base.LANE_ID_RE.match(lane)):
            errors.append("a planned lane names no valid lane id")
        elif lane not in out:
            out.append(lane)
    return out, errors


def _planned_pauses(text):
    """(every valid planned pause, errors) from LOWER_PAUSES, whatever its lane: the planner writes the
    pauses of planned lanes only."""
    try:
        data = json.loads(text or "[]")
    except ValueError:
        return [], ["%s is not JSON" % PAUSES_ENV]
    if not isinstance(data, list):
        return [], ["%s is not a list" % PAUSES_ENV]
    out, errors = [], []
    for p in data[:MAX_PAUSES]:
        if not (isinstance(p, dict) and isinstance(p.get("lane"), str) and base.LANE_ID_RE.match(p["lane"])
                and isinstance(p.get("target"), str) and _TARGET.match(p["target"])):
            errors.append("a planned pause names no valid lane and target")
            continue
        out.append(p)
    return out, errors


def failed_page(lanes, pauses, result, date, errors=()):
    """(title, lines, ids) of the lower-failed page: the planned pauses of a lower job that did not end
    in success, to pause by hand. ids: the targets it names verbatim (validated, so the PII scan skips
    them)."""
    label = ", ".join(lanes)
    if not lanes:
        label = "the planned lanes"
    elif len(label) > 100:
        label = "%d lanes" % len(lanes)
    title = "page: lower job did not finish for %s %s" % (label, date)
    lines = ["The heartbeat's `lower` job (budget_controller, lower-only) ended `%s` for the pauses below, planned "
             "by its check job in this run. When it failed before `lower.py` ran (the App token from the lane "
             "environment `lane-<slug>`, the switch step, the runner), nothing was paused and no other page opened; "
             "when `lower.py` ran, its run summary and any page `page: lower <target> on <lane> not paused` say "
             "what happened to each pause." % result, ""]
    ids = []
    for p in pauses:
        lane, target = p["lane"], p["target"]
        ids.append(target)
        rows = ",".join(r for r in (p.get("rows") or []) if isinstance(r, str) and _ROW.match(r)) or "-"
        drill = " (the drill lane: nothing live to pause)" if lane == gate_t1.DRYRUN_LANE else ""
        mode = p.get("mode") if p.get("mode") in ("dry-run", "live") else "?"
        lines.append("- `%s` on `%s`, guardrail %s, %s plan%s" % (target, lane, rows, mode, drill))
    if not pauses:
        lines.append("- no planned pause could be read (`%s`): open the check job's `Plan the lower job` step and "
                     "pause what it lists" % PAUSES_ENV)
    for e in errors:
        lines.append("- could not read: %s" % e)
    lines += ["",
              "Pause each campaign above by hand in the vendor's console now, unless this run shows it paused. "
              "The guardrail trigger stays fired, so the heartbeat does not plan these pauses again until the "
              "value is back under the threshold and crosses it again.",
              "Then fix the cause: each lane's environment %s needs the App secrets `MKT_CONTROL_APP_CLIENT_ID` and "
              "`MKT_CONTROL_APP_PRIVATE_KEY` and its spend-scope key %s (runbooks/phase4.md); re-run the failed "
              "jobs of this run once it holds them."
              % (", ".join("`%s`" % registry.names(l)["environment"] for l in lanes) or "`lane-<slug>`",
                 ", ".join("`%s`" % registry.names(l)["key_variable"] for l in lanes if l != gate_t1.DRYRUN_LANE)
                 or "(none for the drill lane)")]
    return title, lines, ids


def run_failed(env, now=None, page=True, slug=None):
    """The heartbeat's lower-failed job: one page for the planned pauses of a lower job that did not end
    in success. Returns ({"result", "lanes", "pauses", "page", "notes", "errors"}, exit code): 0 when
    the page opened (or one with its title is open) or the lower job succeeded, 2 when it could not."""
    out = {"result": None, "lanes": [], "pauses": [], "page": None, "notes": [], "errors": []}
    result = (env.get(RESULT_ENV) or "").strip()
    out["result"] = result if result in JOB_RESULTS else "unknown"
    if result == "success":
        out["notes"].append("the lower job succeeded: nothing to page")
        return out, 0
    lanes, lerr = parse_lanes(env.get(LANES_ENV, ""))
    pauses, perr = _planned_pauses(env.get(PAUSES_ENV, ""))
    for p in pauses:
        if p["lane"] not in lanes:
            lanes.append(p["lane"])
    out["lanes"], out["pauses"] = lanes, [{"lane": p["lane"], "target": p["target"]} for p in pauses]
    unread = lerr + perr
    try:
        date = (now or runclock.now(env)).astimezone(runclock.zone(env)).date().isoformat()
    except runclock.ZoneError as e:
        unread.append(str(e))
        date = (now or datetime.datetime.now(datetime.timezone.utc)).astimezone(datetime.timezone.utc).date().isoformat()
    title, lines, ids = failed_page(lanes, pauses, out["result"], date, unread)
    run = "%s/%s/actions/runs/%s" % (env.get("GITHUB_SERVER_URL") or "https://github.com",
                                     env.get("GITHUB_REPOSITORY") or "", env.get("GITHUB_RUN_ID") or "")
    lines.append("Run: %s" % run)
    out["errors"].extend(unread)
    if not page:
        out["page"] = {"title": title, "lines": lines, "ids": ids}
        return out, 0
    from control import ship   # the lane jobs' page machinery (CONTRACTS.md 22.7)
    try:
        out["page"] = ship.open_page(title, lines, (env.get("MKT_OWNER_LOGIN") or "").strip(), FAILED_MARKER,
                                     slug=slug, ids=ids)
    except Exception as e:  # noqa: BLE001 - a page that cannot open is an error, never a crash
        out["errors"].append("page not opened (%s)" % e.__class__.__name__)
        return out, 2
    return out, 0


def failed_command(args):
    res, code = run_failed(os.environ)
    sys.stdout.write(json.dumps(res) + "\n")
    lines = ["lower-failed: the lower job ended %s for %s" % (res["result"], ", ".join(res["lanes"]) or "no lane")]
    if res.get("page"):
        lines.append("lower-failed: page %s%s" % (res["page"].get("title"),
                                                   " (already open)" if res["page"].get("reused") else ""))
    for e in res["errors"]:
        sys.stderr.write("lower.py: failed: %s\n" % e)
        lines.append("lower-failed: %s" % e)
    _summary(lines)
    return code


# ---------------------------------------------------------------- CLI

def run_command(args):
    trust = _trust(args.trust)
    op = "pause" if args.pause else "lower"
    if args.dry_run and args.lane != gate_t1.DRYRUN_LANE:
        adapter = NoopAdapter(cap=_amount(args.current, "--current") if args.current is not None else None)
    else:
        adapter = None
    rec = lower_action(args.lane, args.target, op, args.to, args.current, args.reason, trust, adapter=adapter,
                       defer_without_key=True, env=os.environ)
    rec["dry_run"] = bool(args.dry_run)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(rec, f, indent=2)
            f.write("\n")
    if args.ledger and not args.dry_run and not rec.get("deferred"):
        rec["ledger"] = sc.append_ledger_line("actions", ledger_columns(rec), args.workflow,
                                              ids=[rec["target"]]).get("changed")
    sys.stdout.write(json.dumps(_public(rec)) + "\n")
    return 2 if rec.get("doubt") else 0


def main(argv=None):
    import argparse
    # The spend-scope key leaves this process's environment first: no child process inherits it.
    key = os.environ.pop(KEY_ENV, "") or None
    ap = argparse.ArgumentParser(prog="lower.py", description="Budget Controller lower-only actions.")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("run", help="pause, or lower a cap, through the lane's adapter")
    p.add_argument("--lane", required=True)
    p.add_argument("--target", required=True)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--pause", action="store_true")
    g.add_argument("--to", default=None)
    p.add_argument("--current", default=None)
    p.add_argument("--reason", required=True)
    p.add_argument("--trust", default=None)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--out", default=None)
    p.add_argument("--ledger", action="store_true")
    p.add_argument("--workflow", default="heartbeat", choices=WORKFLOWS)
    p = sub.add_parser("plan", help="the heartbeat's planner step: the lower job's matrix and pauses")
    p.add_argument("--plan", required=True)
    p = sub.add_parser("job", help="the heartbeat's lower job: the planned pauses of one lane, with its key")
    p.add_argument("--lane", default=None)
    p.add_argument("--now", default=None)
    p.add_argument("--trust", default=None)
    p.add_argument("--out", default=None)
    p.add_argument("--workflow", default="heartbeat", choices=WORKFLOWS)
    sub.add_parser("failed", help="the heartbeat's lower-failed job: page the planned pauses of a lower job that "
                                  "did not end in success")
    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help(sys.stderr)
        return 2
    try:
        gate_t1.session_guard()
        if args.cmd == "plan":
            return plan_command(args)
        if args.cmd == "job":
            return job_command(args, key)
        if args.cmd == "failed":
            return failed_command(args)
        return run_command(args)
    except (LowerRefused, gate_t1.Refused, sc.Refused, ladder.TrustError) as e:
        sys.stdout.write(json.dumps({"refused": str(e)}) + "\n")
        return 1
    except (sc.StateError, gh.GhError, gate_t1.GateError, OSError) as e:
        sys.stderr.write("lower.py: error: %s\n" % e)
        return 2


if __name__ == "__main__":
    sys.exit(main())
