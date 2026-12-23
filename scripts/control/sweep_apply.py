#!/usr/bin/env python3
"""The no-model apply job of control-sweep (docs/CONTRACTS.md sections 16.1, 16.4 and 16.6).

Inputs: the scan job's own artifact (.mkt/sweep/scan.json and its bundles) and, when the
model job ran, its verdict (.mkt/control/sweep.json). The verdict is validated with
control/verdict.py before anything is applied, with the scanned inputs/untrusted/ files as
the text it must not quote. A missing or invalid verdict applies nothing from the model.

Two phases, one per workflow step, so each step holds one token:

state (the mkt-control App token; control-state writes through control/state_commit.py):
    evidence   a freeze or demotion must rest on the scan: an agent target must be named in
               the agents of an injection hit, a T0 sample item or an integrity pull request;
               a lane freeze needs an injection hit or integrity pull request that names no
               agent (release 1 has no lane map). Anything else is dropped with that reason.
    freezes    a row in control/state.json per freeze ({scope, target, control, reason, by,
               at}); one row per scope and target. The proposing control must hold the
               freeze lane at L3 in control/trust.yaml; an agent target must be a doer.
    demotions  one level down (floor L0) in control/trust.yaml, never a control, proposed by
               agent_evaluator holding the demote lane at L3. The ledger line is written
               first, so a rerun of the same run neither doubles nor loses a demotion.
    watermark  control/state.json `sweep` = the scan's next_watermark (main_sha, scanned_at),
               only when the scan covered everything, the model verdict (when needed) was
               valid and every other write succeeded; never moved backwards. The next scan
               starts there (sweep_scan.py).
    ledger     control/ledger/controls.md: one sla-miss line per pull request (once ever),
               one freeze line per new freeze, one demotion line per demotion, and a
               no-verdict line when the model was needed and left no valid verdict.
    scope      when the scan ran the monthly scope audit in full (scan.json scope_audit,
               scope_audit.py): first a page issue (label page, assigned to MKT_OWNER_LOGIN)
               when a finding is a block, once per month by title; then one scope-audit line
               per finding, control compliance_policy_reviewer (one `<month> clean` line when
               there is none), never twice for the same month and reason. A failed page writes
               no scope-audit line, so the next sweep runs the audit again. Nothing from the
               model is needed; the reviewer's comments go through the prs phase.

prs (GITHUB_TOKEN):
    stale      label stale, comment and close each stale T2 pull request; the pull request is
               re-read first and skipped when it is closed, no longer counts as T2
               (sweep_scan.counts_as_t2) or gained friday-batch.
    comments   the model's comments, one marked comment per pull request per day
               (<!-- control-sweep-<date> -->), only on pull requests that were open at scan
               time, each body PII-scanned again (a body that fails is dropped).

CLI:

    sweep_apply.py state|prs [--scan .mkt/sweep/scan.json] [--verdict .mkt/control/sweep.json]
                             [--repo owner/repo]

Exit 0 done; 1 something needs the owner (no valid verdict when one was needed, or the scan
listed errors); 2 a GitHub or state error (the other items were still tried).
"""

import datetime
import json
import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import gh, github, ladder, scope_audit, sweep_scan, trust_apply, verdict  # noqa: E402
from control import state_commit as sc  # noqa: E402
from lib import pii  # noqa: E402

__all__ = [
    "WORKFLOW", "STALE_COMMENT", "load_scan", "untrusted_corpus", "load_verdict", "freeze_state_update",
    "ledger_append_once", "apply_state", "apply_prs", "comment_marker", "scope_audit_page",
]

WORKFLOW = "control-sweep"
STALE_COMMENT = (
    "control-sweep: this T2 pull request has waited more than 72 hours for approval, so it is "
    "stale and closed (docs/CONTRACTS.md section 16.1; friday-batch pull requests are exempt). "
    "Reopen it, or let the next run open a fresh one, if the work is still wanted."
)
SLA_REASON = "T2 pull request without an owner action in its first 24 h"
_SPACE = re.compile(r"\s+")


# ---------------------------------------------------------------- inputs

def load_scan(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError("scan.json is not a version 1 scan")
    return data


def _norm(text):
    return _SPACE.sub(" ", text.lower()).strip()


def _body(text):
    m = re.search(r"===== BEGIN UNTRUSTED TEXT [0-9a-f]+ =====\n(.*)\n===== END UNTRUSTED TEXT", text, re.S)
    return m.group(1) if m else text


def untrusted_corpus(scan_dir):
    """Normalized third-party texts the verdict must not quote: every file of the untrusted
    bundle, and the sampled T0 files that live under inputs/untrusted/."""
    corpus = verdict.untrusted_from_dir(os.path.join(scan_dir, "untrusted"))
    try:
        with open(os.path.join(scan_dir, "t0", "manifest.json"), encoding="utf-8") as f:
            manifest = json.load(f)
    except (OSError, ValueError):
        manifest = {}
    for entry in (manifest.get("files") or {}).values():
        if not isinstance(entry, dict) or not entry.get("copied"):
            continue
        if not str(entry.get("path", "")).startswith("inputs/untrusted/"):
            continue
        name = str(entry.get("bundle") or "")
        if not re.match(r"^\d+\.txt\Z", name):
            continue
        try:
            with open(os.path.join(scan_dir, "t0", name), encoding="utf-8", errors="replace") as f:
                corpus.append(_norm(_body(f.read())))
        except OSError:
            continue
    return corpus


def load_verdict(scan, verdict_path, scan_dir):
    """(normalized, needed, errors). With no model needed and no file, the empty verdict."""
    needed = bool(scan.get("needs_model"))
    if not needed and not (verdict_path and os.path.exists(verdict_path)):
        return {"freezes": [], "demotions": [], "comments": [], "no_verdict": False}, False, []
    ok, errors, normalized = verdict.validate_file("sweep", verdict_path or "", untrusted=untrusted_corpus(scan_dir))
    return normalized, needed, errors


# ---------------------------------------------------------------- pure edits

def freeze_state_update(freeze, run_time):
    """A state_commit fn adding one freeze row unless the same scope and target is frozen."""
    def fn(state):
        rows = state.setdefault("freezes", [])
        for r in rows:
            if isinstance(r, dict) and r.get("scope") == freeze["scope"] and r.get("target") == freeze["target"]:
                return state
        rows.append({"scope": freeze["scope"], "target": freeze["target"], "control": freeze["control"],
                     "reason": " ".join(str(freeze.get("reason") or "").split())[:300], "by": WORKFLOW,
                     "at": run_time})
        return state
    return fn


def ledger_append_once(text, columns, unless=None):
    """sc.ledger_append, unless a row already matches unless(row) (rows from ladder.parse_ledger)."""
    if unless is not None and any(unless(r) for r in ladder.parse_ledger(text)):
        return text
    return sc.ledger_append(text, columns)


def comment_marker(date):
    return "<!-- control-sweep-%s -->" % date


# ---------------------------------------------------------------- state phase

def _active_freeze(state_text, scope, target):
    try:
        data = json.loads(state_text or "{}")
    except ValueError:
        return None
    for r in data.get("freezes") or []:
        if isinstance(r, dict) and r.get("scope") == scope and r.get("target") == target:
            return r
    return None


def evidence(scan):
    """(agents, unattributed): the agent ids the scan's evidence names (injection hits, the T0
    sample, integrity pull requests), and whether an injection hit or integrity pull request
    names no agent (the case where the sweep prompt asks for a lane freeze)."""
    agents = set()
    unattributed = False
    items = list(scan.get("injection") or []) + list(scan.get("integrity_prs") or [])
    for it in items + list((scan.get("t0") or {}).get("sample") or []):
        names = [a for a in (it.get("agents") or []) if isinstance(a, str)] if isinstance(it, dict) else []
        agents.update(names)
    for it in items:
        if isinstance(it, dict) and not [a for a in (it.get("agents") or []) if isinstance(a, str)]:
            unattributed = True
    return agents, unattributed


def watermark_update(mark):
    """A state_commit fn setting state["sweep"] to mark unless the stored one is newer."""
    def fn(state):
        old = state.get("sweep") if isinstance(state.get("sweep"), dict) else {}
        new_at = ladder.parse_time(mark.get("scanned_at"))
        old_at = ladder.parse_time(old.get("scanned_at"))
        if new_at is None or (old_at is not None and old_at >= new_at):
            return state
        state["sweep"] = {"main_sha": str(mark.get("main_sha") or ""), "scanned_at": mark["scanned_at"]}
        return state
    return fn


def _run_url():
    server = os.environ.get("GITHUB_SERVER_URL") or "https://github.com"
    repo = os.environ.get("GITHUB_REPOSITORY") or ""
    run_id = os.environ.get("GITHUB_RUN_ID") or ""
    return ("%s/%s/actions/runs/%s" % (server, repo, run_id)) if (repo and run_id.isdigit()) else ""


def scope_audit_page(summary, owner=None, slug=None):
    """Open the month's scope audit page unless an issue labelled page with its title exists.
    Returns {"title", "action": "created"|"exists", "number"}. Raises gh.GhError or
    github.Refused when the page cannot be read or opened."""
    title = scope_audit.page_title(summary["month"])
    since = scope_audit.month_start(summary["month"]) - datetime.timedelta(days=2)
    existing = github.list_issues("all", labels=["page"], since=since.isoformat() + "T00:00:00Z", slug=slug) or []
    for issue in existing:
        if isinstance(issue, dict) and issue.get("title") == title:
            return {"title": title, "action": "exists", "number": issue.get("number")}
    owner = owner if owner and re.match(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}\Z", owner) else None
    body = scope_audit.page_body(summary, owner, _run_url())
    assignees = [owner] if owner else []
    try:
        made = github.create_issue(title, body, labels=["page"], assignees=assignees, slug=slug) or {}
    except gh.GhError as e:
        if not (assignees and e.status == 422):
            raise
        # The login cannot be assigned here; the @mention in the body still notifies.
        made = github.create_issue(title, body, labels=["page"], slug=slug) or {}
    return {"title": title, "action": "created", "number": made.get("number")}


def apply_state(scan, model, needed, slug=None, root=None):
    """Freezes, demotions, ledger lines and the scan watermark. Returns a summary dict."""
    run_time = scan["now"]
    out = {"phase": "state", "freezes": [], "demotions": [], "ledger": [], "dropped": [], "errors": [],
           "watermark": None, "scope_audit": None}
    named, unattributed = evidence(scan)
    trust_text, _sha = sc.read(sc.TRUST_PATH, slug=slug)
    if trust_text is None:
        raise sc.Missing("control/trust.yaml does not exist on control-state")
    trust = ladder.parse_trust(trust_text)
    rows = []  # (columns, unless) for one batched ledger write

    for f in model.get("freezes") or []:
        scope, target, control = f.get("scope"), f.get("target"), f.get("control")
        if not ladder.control_holds_lane(trust, control, "freeze", root):
            out["dropped"].append("freeze %s %s: %s does not hold the freeze lane at L3" % (scope, target, control))
            continue
        if scope == "agent" and (not ladder.known_agent(target, root) or ladder.is_control(target, root)):
            out["dropped"].append("freeze agent %s: not a doer of the design" % target)
            continue
        if scope == "agent" and target not in named:
            out["dropped"].append("freeze agent %s: the scan's evidence names no such agent" % target)
            continue
        if scope == "lane" and not unattributed:
            out["dropped"].append("freeze lane %s: no injection hit or integrity pull request without an agent "
                                  "backs a lane freeze" % target)
            continue
        try:
            res = sc.update_state_json(freeze_state_update(f, run_time), WORKFLOW,
                                       "freeze %s %s" % (scope, target), slug=slug)
            state_text, _s = sc.read(sc.STATE_PATH, slug=slug) if not res["changed"] else (None, None)
        except (sc.StateError, gh.GhError) as e:
            out["errors"].append("freeze %s %s: %s" % (scope, target, e))
            continue
        existing = None if res["changed"] else _active_freeze(state_text, scope, target)
        if res["changed"] or (existing and existing.get("at") == run_time):
            reason = ladder.freeze_reason(scope, target, str(f.get("reason") or "")[:140])
            rows.append(([run_time, "", control, "freeze", "", reason], None))
            out["freezes"].append({"scope": scope, "target": target, "control": control, "written": True})
        else:
            out["freezes"].append({"scope": scope, "target": target, "control": control, "written": False,
                                   "note": "already frozen"})

    try:
        ledger_rows = ladder.parse_ledger(sc.read(sc.LEDGERS["controls"], slug=slug)[0] or "")
    except (sc.StateError, gh.GhError) as e:
        ledger_rows = None
        out["errors"].append("the controls ledger could not be read: %s" % e)
    for d in model.get("demotions") or []:
        agent, control = d.get("agent"), d.get("control")
        if not ladder.control_holds_lane(trust, control, "demote", root):
            out["dropped"].append("demotion %s: %s does not hold the demote lane at L3" % (agent, control))
            continue
        if ledger_rows is None:
            out["errors"].append("demotion %s: not applied, the ledger could not be read" % agent)
            continue
        done = trust_apply.recorded_change(ledger_rows, run_time, "demotion", agent)
        earlier = trust_apply.earlier_change(ledger_rows, run_time, "demotion", agent, WORKFLOW,
                                             ladder.parse_time(scan.get("since")))
        if done:
            frm, to = done
        elif earlier:
            out["dropped"].append("demotion %s: already demoted by control-sweep at %s" % (agent, earlier["time"]))
            continue
        else:
            frm = (trust.get(agent) or {}).get("level")
            to = ladder.level_down(frm)
            ok, note = ladder.check_demotion(agent, to, trust, "breach", root=root)
            if not ok:
                out["dropped"].append("demotion %s: %s" % (agent, note))
                continue
            if agent not in named:
                out["dropped"].append("demotion %s: the scan's evidence names no such agent" % agent)
                continue
        try:
            res = trust_apply.write_level_change(agent, frm, to, WORKFLOW, run_time, "demotion",
                                                 d.get("reason", ""), control=control, slug=slug)
        except sc.Refused as e:
            out["dropped"].append("demotion %s: %s" % (agent, e))
            continue
        except (sc.StateError, gh.GhError) as e:
            out["errors"].append("demotion %s: %s" % (agent, e))
            continue
        out["demotions"].append(res)
        trust.setdefault(agent, {})["level"] = to

    for m in scan.get("sla_miss") or []:
        pr = m.get("pr")
        if not isinstance(pr, int):
            continue
        rows.append(([run_time, str(pr), WORKFLOW, "sla-miss", "", SLA_REASON],
                     (lambda n: (lambda r: r["pr"] == n and r["event"] == "sla-miss"))(pr)))

    if needed and model.get("no_verdict"):
        what = "%d injection files, %d T0 files, %d integrity pull requests not judged" % (
            len(scan.get("injection") or []), len((scan.get("t0") or {}).get("sample") or []),
            len(scan.get("integrity_prs") or []))
        rows.append(([run_time, "", WORKFLOW, "no-verdict", "", "sweep verdict missing or invalid; " + what], None))

    # The monthly scope audit: the page first, then its ledger lines (a failed page writes none,
    # so the next sweep runs the audit again; the title keeps the page to one per month).
    sa = scan.get("scope_audit") if isinstance(scan.get("scope_audit"), dict) else {}
    if sa.get("ran") and sa.get("complete") and sa.get("month"):
        sa_out = {"month": sa["month"], "lines": 0, "page": None}
        page_ok = True
        if any(isinstance(f, dict) and f.get("severity") == "block" for f in sa.get("findings") or []):
            try:
                sa_out["page"] = scope_audit_page(sa, (os.environ.get("MKT_OWNER_LOGIN") or "").strip(), slug)
            except (gh.GhError, github.Refused) as e:
                out["errors"].append("scope audit page: %s" % e)
                page_ok = False
        if page_ok:
            sa_rows = scope_audit.ledger_rows(sa, run_time)
            rows.extend(sa_rows)
            sa_out["lines"] = len(sa_rows)
        out["scope_audit"] = sa_out

    if rows:
        def fn(text):
            for columns, unless in rows:
                text = ledger_append_once(text, columns, unless)
            return text
        try:
            res = sc.update(sc.LEDGERS["controls"], fn, "%s: ledger controls, %d line(s)" % (WORKFLOW, len(rows)),
                            slug=slug)
            out["ledger"] = [c[3] for c, _u in rows] if res["changed"] else []
        except (sc.StateError, gh.GhError) as e:
            out["errors"].append("ledger: %s" % e)

    mark = scan.get("next_watermark")
    if (isinstance(mark, dict) and mark.get("scanned_at") and not out["errors"]
            and not (needed and model.get("no_verdict"))):
        try:
            res = sc.update_state_json(watermark_update(mark), WORKFLOW, "sweep watermark", slug=slug)
            out["watermark"] = {"main_sha": mark.get("main_sha"), "scanned_at": mark.get("scanned_at"),
                                "written": bool(res.get("changed"))}
        except (sc.StateError, gh.GhError) as e:
            out["errors"].append("watermark: %s" % e)
    return out


# ---------------------------------------------------------------- prs phase

def _labels(pr):
    return [str((x or {}).get("name") or "") for x in (pr.get("labels") or []) if isinstance(x, dict)]


def apply_prs(scan, model, slug=None):
    """Stale labels and closes, then the model's comments. Returns a summary dict."""
    out = {"phase": "prs", "stale_closed": [], "stale_skipped": [], "comments": [], "dropped": [], "errors": []}
    for s in scan.get("stale") or []:
        n = s.get("pr")
        if not isinstance(n, int):
            continue
        try:
            pr = github.get_pr(n, slug) or {}
            labels = _labels(pr)
            if pr.get("state") != "open":
                out["stale_skipped"].append({"pr": n, "note": "no longer open"})
                continue
            if "friday-batch" in labels or not sweep_scan.counts_as_t2(labels, (pr.get("head") or {}).get("ref")):
                out["stale_skipped"].append({"pr": n, "note": "friday-batch, or no longer T2"})
                continue
            github.add_labels(n, ["stale"], slug)
            github.close_pr(n, STALE_COMMENT, slug)
            out["stale_closed"].append(n)
        except (gh.GhError, github.Refused) as e:
            out["errors"].append("stale pull request %d: %s" % (n, e))

    allowed = set(o.get("pr") for o in scan.get("open_prs") or [] if isinstance(o.get("pr"), int))
    bodies = {}
    for c in model.get("comments") or []:
        n, body = c.get("pr"), " ".join(str(c.get("body") or "").split())
        if n not in allowed:
            out["dropped"].append("comment on #%s: not an open pull request at scan time" % n)
            continue
        if not body:
            continue
        if pii.scan(body):
            out["dropped"].append("comment on #%d: fails the PII scan" % n)
            continue
        bodies.setdefault(n, []).append(body)
    marker = comment_marker(scan["date"])
    for n in sorted(bodies):
        # Each body is an inert code span (verdict.inert): no link, image, HTML or mention renders.
        text = "%s\ncontrol-sweep, %s:\n\n%s\n" % (marker, scan["date"],
                                                   "\n\n".join("- " + verdict.inert(b) for b in bodies[n]))
        try:
            res = github.upsert_comment(n, marker, text, slug=slug)
            out["comments"].append({"pr": n, "action": res.get("action")})
        except github.Refused as e:
            out["dropped"].append("comment on #%d: %s" % (n, e))
        except gh.GhError as e:
            out["errors"].append("comment on #%d: %s" % (n, e))
    return out


# ---------------------------------------------------------------- CLI

def _step_summary(lines):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except OSError:
        pass


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="sweep_apply.py", description="Apply the control-sweep scan and verdict.")
    ap.add_argument("phase", choices=("state", "prs"))
    ap.add_argument("--scan", default=".mkt/sweep/scan.json")
    ap.add_argument("--verdict", default=".mkt/control/sweep.json")
    ap.add_argument("--repo", default=None)
    args = ap.parse_args(argv)
    try:
        scan = load_scan(args.scan)
    except (OSError, ValueError) as e:
        sys.stderr.write("sweep_apply.py: cannot read the scan (%s)\n" % e.__class__.__name__)
        return 2
    scan_dir = os.path.dirname(os.path.abspath(args.scan))
    model, needed, verrors = load_verdict(scan, args.verdict, scan_dir)
    for e in verrors[:20]:
        sys.stderr.write("sweep_apply.py: verdict: %s\n" % e)
    try:
        if args.phase == "state":
            out = apply_state(scan, model, needed, slug=args.repo)
        else:
            out = apply_prs(scan, model, slug=args.repo)
    except (sc.StateError, gh.GhError, ladder.TrustError) as e:
        sys.stderr.write("sweep_apply.py: error: %s\n" % e)
        return 2
    out["no_verdict"] = bool(needed and model.get("no_verdict"))
    sys.stdout.write(json.dumps(out, indent=2) + "\n")
    lines = ["control-sweep %s phase:" % args.phase]
    for key in ("freezes", "demotions", "ledger", "scope_audit", "stale_closed", "stale_skipped", "comments",
                "dropped", "errors"):
        if out.get(key):
            lines.append("- %s: %s" % (key, json.dumps(out[key])))
    if out["no_verdict"]:
        lines.append("- the model verdict was missing or invalid: nothing from the model was applied")
    _step_summary(lines)
    for d in out.get("dropped") or []:
        sys.stderr.write("sweep_apply.py: dropped: %s\n" % d)
    if out.get("errors"):
        return 2
    if args.phase == "state" and (out["no_verdict"] or scan.get("errors")):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
