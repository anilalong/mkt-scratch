#!/usr/bin/env python3
"""control-check's freeze path: a lane freeze proposed in control-check.json becomes a row in
control/state.json (docs/CONTRACTS.md section 23.9; roadmap Phase 4, "Freeze paths"). No model.

Runs in the ledger job of .github/workflows/control-check.yml after a model review that blocked
(the post job's verdict is block). The model never writes: compliance_policy_reviewer or
measurement_integrity_auditor proposes a lane freeze in the verdict file, and this script
decides and commits it, as sweep_apply.py does for the sweep's proposals.

Inputs, all from the same workflow run:

    --precheck  the precheck job's own precheck.json (trusted: pr, head_sha, mode review, the
                changed cards and their agents)
    --verdict   .mkt/control/control-check.json from the model artifact, validated here with
                scripts/control/verdict.py (pr and head_sha pinned to the precheck's; the text
                of the bundle's inputs/untrusted/ files is what a reason may not quote).
                Missing or invalid: nothing is proposed.
    --bundle    the precheck job's bundle, never the model artifact's copy: the paths of the
                pull request, and the lane named by each actions/*.json it adds or changes

Rules, in this order; the first that fails drops the proposal with its rule id:

    control-not-allowed  the proposing control is not compliance_policy_reviewer or
                         measurement_integrity_auditor
    scope-not-lane       the scope is not lane: an agent freeze rests on the sweep's evidence
                         (control-sweep), never on one pull request
    unknown-lane         the target is not the slug of a lane of policy/lanes.yaml or of a lane
                         id of policy/scopes.yaml (the checkout of main)
    ambiguous-lane       two known lanes have that slug
    no-block-finding     the same verdict holds no block finding by that control on a file of
                         this pull request (control-unavailable is no evidence)
    lane-not-in-pr       the lane is not this pull request's: neither the lane of an
                         actions/*.json it adds or changes, nor a lane of the agent of a changed
                         card (its lanes in policy/lanes.yaml, its WL and spend grants in
                         policy/scopes.yaml)
    duplicate            an earlier proposal of the verdict names the same lane
  commit only, after reading control/trust.yaml on control-state:
    no-freeze-lane       the control is not at L3 holding freeze=L3 (the sweep's rule,
                         ladder.control_holds_lane)

Writes reuse the sweep's (sweep_apply.py): freeze_state_update adds one row
{"scope": "lane", "target": <slug>, "control", "reason": "#<pr>: <reason>", "by": "control-check",
"at"} and never a second row for a lane already frozen (state_commit.update_state_json, the
mkt-control App token); ledger_append_once writes one `freeze` line per pull request and lane in
control/ledger/controls.md (time, the pull request, the control, freeze, "", "lane <slug>:
<reason>"). A lane frozen earlier by someone else (the sweep, you, another pull request) gets no
line. A rerun writes nothing twice: the row exists, the line exists.

CLI:

    freeze_commit.py plan   [--precheck F] [--verdict F] [--bundle DIR] [--out FILE]
    freeze_commit.py commit [--precheck F] [--verdict F] [--bundle DIR] [--out FILE]
                            [--repo owner/repo] [--now YYYY-MM-DDTHH:MM:SSZ]

plan sends nothing and writes only --out; it sets the step outputs `freezes` (the count kept)
and `commit` (true when one was kept). commit decides again from the same files (it trusts no
file of an earlier step), then writes with the App token in GH_TOKEN; it refuses inside a
Claude Code session (ROLE, CLAUDE_CODE_REMOTE or CLAUDECODE set; CONTRACTS.md 23.13). Output
names ids, paths and rule ids, never a reason. Exit 0 done (also when every proposal was
dropped), 1 refused (a session), 2 error (precheck, registry, GitHub, control-state).
"""

import json
import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import REPO_ROOT, gate_t1, gh, ladder, post_check, sweep_apply, verdict  # noqa: E402
from control import state_commit as sc  # noqa: E402
from lanes import registry as lane_core  # noqa: E402
from lib import spec  # noqa: E402

__all__ = [
    "WORKFLOW", "PROPOSERS", "RULES", "FreezeError", "load_precheck", "load_policy", "known_lanes",
    "pull_request_lanes",
    "block_finding", "plan", "freeze_row_update", "commit", "main",
]

WORKFLOW = "control-check"
# Roadmap Phase 4, "Freeze paths": "as the Compliance and Policy Reviewer or the Measurement
# Integrity Auditor".
PROPOSERS = ("compliance_policy_reviewer", "measurement_integrity_auditor")
RULES = ("control-not-allowed", "scope-not-lane", "unknown-lane", "ambiguous-lane", "no-block-finding",
         "lane-not-in-pr", "duplicate", "no-freeze-lane")
# A finding that records a control which could not run proves nothing about the pull request.
NOT_EVIDENCE = ("control-unavailable", "no-verdict")
LIVE_SCOPES = lane_core.LIVE_SCOPES
MAX_LEDGER_REASON = 140
_ACTION = re.compile(r"^actions/[^/]+\.json\Z")
_BUNDLE_NAME = re.compile(r"^\d+\.txt\Z")
_NOW = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z")


class FreezeError(Exception):
    """The decision cannot be made (inputs, registry). CLI exit 2."""


# ---------------------------------------------------------------- inputs

def load_precheck(path):
    """The precheck job's own result (post_check's loader: pr, head_sha, mode review)."""
    try:
        return post_check.load_precheck(path)
    except post_check.PostError as e:
        raise FreezeError(str(e))


def _manifest(bundle_dir):
    try:
        with open(os.path.join(bundle_dir, "manifest.json"), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError, UnicodeDecodeError):
        return {}
    files = data.get("files") if isinstance(data, dict) else None
    return files if isinstance(files, dict) else {}


def _lane_id(value):
    """value when it is a lane id (<tool slug>:<scope slug>), else None."""
    try:
        gate_t1.lane_slug(value)
    except ValueError:
        return None
    return value


def load_policy(root=None):
    """(registry, grants): {lane id: {"agents", "channel", "undo"}} of policy/lanes.yaml (the lane
    core's parser, as the gate and ship.py read it) and the grants of policy/scopes.yaml. Raises
    FreezeError when either file cannot be read."""
    try:
        return gate_t1.lane_registry(root), gate_t1.load_grants(root)
    except gate_t1.GateError as e:
        raise FreezeError(str(e))


def known_lanes(registry, grants):
    """{slug: sorted lane ids}: the lanes of policy/lanes.yaml and every lane id of
    policy/scopes.yaml."""
    ids = set(registry)
    for g in grants:
        lane = _lane_id(g.get("lane"))
        if lane:
            ids.add(lane)
    out = {}
    for lane in ids:
        out.setdefault(gate_t1.lane_slug(lane), []).append(lane)
    return {s: sorted(v) for s, v in out.items()}


def _action_lane(bundle_dir, entry):
    """The lane named by the bundle's copy of an actions/*.json, or None."""
    name = os.path.basename(str(entry.get("bundle") or ""))
    if not entry.get("copied") or not _BUNDLE_NAME.match(name):
        return None
    try:
        with open(os.path.join(bundle_dir, name), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return _lane_id(data.get("lane")) if isinstance(data, dict) else None


def pull_request_lanes(precheck, manifest, bundle_dir, registry, grants, root=None):
    """{lane id: [why]}: the lanes this pull request touches. The lane of each actions/*.json
    it adds or changes (why: the path), and the lanes of the agent of each changed card (why:
    "agent <id>"): the lanes of policy/lanes.yaml that list the agent and its WL and spend
    grants in policy/scopes.yaml."""
    out = {}
    for entry in manifest.values():
        if not isinstance(entry, dict):
            continue
        path = str(entry.get("path") or "")
        if not _ACTION.match(path) or str(entry.get("status") or "")[:1] == "D":
            continue
        lane = _action_lane(bundle_dir, entry)
        if lane:
            out.setdefault(lane, []).append(path)
    doers = set(spec.agent_ids(root or REPO_ROOT)) - set(spec.control_ids(root or REPO_ROOT))
    agents = sorted(set(c.get("agent") for c in precheck.get("cards") or []
                        if isinstance(c, dict) and c.get("agent") in doers))
    for lane, info in sorted(registry.items()):
        for agent in agents:
            if agent in (info.get("agents") or ()):
                out.setdefault(lane, []).append("agent " + agent)
    for g in grants:
        lane = _lane_id(g.get("lane"))
        if lane and g.get("agent") in agents and g.get("scope") in LIVE_SCOPES:
            why = "agent " + g["agent"]
            if why not in out.get(lane, []):
                out.setdefault(lane, []).append(why)
    return out


def block_finding(normalized, control, paths):
    """The first block finding by control, on a file of this pull request, in the validated
    verdict (its controls entry or the findings list), or None."""
    found = []
    for c in normalized.get("controls") or []:
        if c.get("control") == control:
            found += c.get("findings") or []
    found += [f for f in normalized.get("findings") or [] if f.get("control") == control]
    for f in found:
        if f.get("severity") == "block" and f.get("rule") not in NOT_EVIDENCE and f.get("file") in paths:
            return {"rule": f["rule"], "file": f["file"], "line": int(f.get("line") or 0)}
    return None


# ---------------------------------------------------------------- the decision

def plan(precheck, verdict_path, bundle_dir, root=None):
    """The freezes this verdict may commit. Returns {"version", "pr", "head_sha", "verdict",
    "proposed", "freezes": [{"scope", "target", "lane", "control", "reason", "evidence", "tie"}],
    "dropped": [{"index", "scope", "target", "control", "rule"}], "notes"}. Raises FreezeError."""
    pr, head = precheck["pr"], precheck["head_sha"]
    out = {"version": 1, "pr": pr, "head_sha": head, "verdict": None, "proposed": 0, "freezes": [],
           "dropped": [], "notes": []}
    ok, errors, norm = verdict.validate_file(
        "control-check", verdict_path, expect={"pr": pr, "head_sha": head}, root=root,
        untrusted=verdict.untrusted_from_bundle(bundle_dir))
    if not ok or norm.get("no_verdict"):
        out["verdict"] = "no-verdict"
        out["notes"].append("the verdict is missing or invalid (%d error(s)): nothing is proposed" % len(errors))
        return out
    out["verdict"] = norm["verdict"]
    proposals = norm.get("freezes") or []
    out["proposed"] = len(proposals)
    if not proposals:
        return out
    manifest = _manifest(bundle_dir)
    paths = set(str(e.get("path")) for e in manifest.values() if isinstance(e, dict) and e.get("path"))
    registry, grants = load_policy(root)
    known = known_lanes(registry, grants)
    lanes = pull_request_lanes(precheck, manifest, bundle_dir, registry, grants, root)
    kept = set()
    for i, f in enumerate(proposals):
        scope, target, control = f.get("scope"), f.get("target"), f.get("control")

        def drop(rule):
            out["dropped"].append({"index": i, "scope": scope, "target": target, "control": control, "rule": rule})

        if control not in PROPOSERS:
            drop("control-not-allowed")
            continue
        if scope != "lane":
            drop("scope-not-lane")
            continue
        ids = known.get(target) or []
        if not ids:
            drop("unknown-lane")
            continue
        if len(ids) > 1:
            drop("ambiguous-lane")
            continue
        lane = ids[0]
        evidence = block_finding(norm, control, paths)
        if evidence is None:
            drop("no-block-finding")
            continue
        if lane not in lanes:
            drop("lane-not-in-pr")
            continue
        if lane in kept:
            drop("duplicate")
            continue
        kept.add(lane)
        out["freezes"].append({"scope": "lane", "target": target, "lane": lane, "control": control,
                               "reason": f.get("reason") or "", "evidence": evidence, "tie": lanes[lane]})
    return out


# ---------------------------------------------------------------- the writes

def freeze_row_update(freeze, run_time):
    """sweep_apply.freeze_state_update (one row per scope and target; a lane already frozen
    gets no second row), with by = control-check: the row names the workflow that wrote it."""
    add = sweep_apply.freeze_state_update(freeze, run_time)

    def fn(state):
        rows = state.get("freezes")
        before = len(rows) if isinstance(rows, list) else 0
        state = add(state)
        rows = state.get("freezes")
        if isinstance(rows, list) and len(rows) > before and isinstance(rows[-1], dict):
            rows[-1]["by"] = WORKFLOW
        return state
    return fn


def _row_reason(pr, reason):
    return "#%d: %s" % (pr, " ".join(str(reason or "").split()))


def _ours(row, pr, control):
    """True when an existing freeze row was written for this pull request by this workflow (an
    earlier run whose ledger line may be missing)."""
    return isinstance(row, dict) and row.get("by") == WORKFLOW and row.get("control") == control \
        and str(row.get("reason") or "").startswith("#%d:" % pr)


def commit(decision, slug=None, now=None, root=None):
    """Write the decided freezes: rows in control/state.json, then one ledger commit with a freeze
    line per pull request and lane. Returns {"phase", "pr", "freezes", "dropped", "ledger",
    "errors"}. Raises sc.StateError, gh.GhError or ladder.TrustError when control/trust.yaml
    cannot be read; per-freeze write errors go to errors."""
    now = now or sc.utc_now()
    pr = decision["pr"]
    out = {"phase": "commit", "pr": pr, "freezes": [], "dropped": list(decision.get("dropped") or []),
           "ledger": [], "errors": []}
    if not decision.get("freezes"):
        return out
    trust_text, _sha = sc.read(sc.TRUST_PATH, slug=slug)
    if trust_text is None:
        raise sc.Missing("control/trust.yaml does not exist on control-state")
    trust = ladder.parse_trust(trust_text)
    rows = []
    for f in decision["freezes"]:
        target, control = f["target"], f["control"]
        if f.get("scope") != "lane" or control not in PROPOSERS:
            # plan() never keeps these; a hand-made decision is refused the same way.
            out["dropped"].append({"index": None, "scope": f.get("scope"), "target": target, "control": control,
                                   "rule": "control-not-allowed" if control not in PROPOSERS else "scope-not-lane"})
            continue
        if not ladder.control_holds_lane(trust, control, "freeze", root):
            out["dropped"].append({"index": None, "scope": "lane", "target": target, "control": control,
                                   "rule": "no-freeze-lane"})
            continue
        row = {"scope": "lane", "target": target, "control": control, "reason": _row_reason(pr, f.get("reason"))}
        try:
            res = sc.update_state_json(freeze_row_update(row, now), WORKFLOW, "freeze lane %s" % target, slug=slug)
            ours = bool(res.get("changed"))
            if not ours:
                state_text, _s = sc.read(sc.STATE_PATH, slug=slug)
                ours = _ours(sweep_apply._active_freeze(state_text, "lane", target), pr, control)
        except (sc.StateError, gh.GhError) as e:
            out["errors"].append("freeze lane %s: %s" % (target, e))
            continue
        item = {"scope": "lane", "target": target, "lane": f.get("lane"), "control": control,
                "written": bool(res.get("changed"))}
        if ours:
            reason = ladder.freeze_reason("lane", target, str(f.get("reason") or "")[:MAX_LEDGER_REASON])
            rows.append((target, [now, str(pr), control, "freeze", "", reason],
                         (lambda t: (lambda r: r["event"] == "freeze" and r["pr"] == pr and r["scope"] == "lane"
                                     and r["target"] == t))(target)))
        else:
            item["note"] = "already frozen"
        out["freezes"].append(item)
    if rows:
        def fn(text):
            for _t, columns, unless in rows:
                text = sweep_apply.ledger_append_once(text, columns, unless)
            return text
        try:
            res = sc.update(sc.LEDGERS["controls"], fn, "%s: ledger controls, %d freeze line(s)" % (WORKFLOW, len(rows)),
                            slug=slug)
            out["ledger"] = ["freeze lane %s" % t for t, _c, _u in rows] if res.get("changed") else []
        except (sc.StateError, gh.GhError) as e:
            out["errors"].append("ledger: %s" % e)
    return out


# ---------------------------------------------------------------- CLI

def _set_outputs(values):
    path = os.environ.get("GITHUB_OUTPUT", "")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            for k, v in values.items():
                f.write("%s=%s\n" % (k, v))


def _step_summary(lines):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except OSError:
        pass


def _write(path, data):
    d = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(d):
        os.makedirs(d)
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(data, indent=2, sort_keys=True) + "\n")


def _public(result):
    """The result without the model's reasons, for stdout and the step summary."""
    out = dict(result)
    out["freezes"] = [{k: v for k, v in f.items() if k != "reason"} for f in result.get("freezes") or []]
    return out


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="freeze_commit.py", description="Decide and commit control-check lane freezes.")
    sub = ap.add_subparsers(dest="cmd")
    for name in ("plan", "commit"):
        p = sub.add_parser(name)
        p.add_argument("--precheck", default=os.path.join(".mkt", "precheck", "precheck.json"))
        p.add_argument("--verdict", default=os.path.join(".mkt", "control", "control-check.json"))
        p.add_argument("--bundle", default=os.path.join(".mkt", "precheck", "bundle"))
        p.add_argument("--out", default=os.path.join(".mkt", "freeze", name + ".json"))
        if name == "commit":
            p.add_argument("--repo", default=None, help="owner/repo (default: GITHUB_REPOSITORY)")
            p.add_argument("--now", default=None, help="the row's time, YYYY-MM-DDTHH:MM:SSZ (tests)")
    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help(sys.stderr)
        return 2
    if args.cmd == "commit":
        try:
            gate_t1.session_guard()
        except gate_t1.Refused as e:
            sys.stderr.write("freeze_commit.py: %s\n" % e)
            return 1
        if args.now is not None and not _NOW.match(args.now):
            sys.stderr.write("freeze_commit.py: --now must be YYYY-MM-DDTHH:MM:SSZ\n")
            return 2
    try:
        decision = plan(load_precheck(args.precheck), args.verdict, args.bundle)
    except FreezeError as e:
        sys.stderr.write("freeze_commit.py: %s\n" % e)
        if args.cmd == "plan":
            _set_outputs({"freezes": "0", "commit": "false"})
        return 2
    for d in decision["dropped"]:
        sys.stderr.write("freeze_commit.py: dropped freeze %s %s by %s: %s\n"
                         % (d["scope"], d["target"], d["control"], d["rule"]))
    if args.cmd == "plan":
        _write(args.out, decision)
        n = len(decision["freezes"])
        _set_outputs({"freezes": str(n), "commit": "true" if n else "false"})
        sys.stdout.write(json.dumps(_public(decision), indent=2, sort_keys=True) + "\n")
        _step_summary(["control-check freeze plan: %d of %d proposal(s) kept (verdict %s)"
                       % (n, decision["proposed"], decision["verdict"])]
                      + ["- keep lane %s (%s)" % (f["target"], f["control"]) for f in decision["freezes"]]
                      + ["- drop %s %s (%s): %s" % (d["scope"], d["target"], d["control"], d["rule"])
                         for d in decision["dropped"]])
        return 0
    try:
        result = commit(decision, slug=args.repo, now=args.now)
    except (sc.StateError, gh.GhError, ladder.TrustError) as e:
        sys.stderr.write("freeze_commit.py: error: %s\n" % e)
        return 2
    result["verdict"] = decision["verdict"]
    _write(args.out, result)
    sys.stdout.write(json.dumps(_public(result), indent=2, sort_keys=True) + "\n")
    _step_summary(["control-check freezes for #%d:" % result["pr"]]
                  + ["- lane %s by %s: %s" % (f["target"], f["control"],
                                             "written" if f["written"] else f.get("note") or "already written")
                     for f in result["freezes"]]
                  + ["- dropped %s %s: %s" % (d["scope"], d["target"], d["rule"]) for d in result["dropped"]]
                  + ["- error: %s" % e for e in result["errors"]])
    for d in result["dropped"][len(decision["dropped"]):]:
        sys.stderr.write("freeze_commit.py: dropped freeze %s %s by %s: %s\n"
                         % (d["scope"], d["target"], d["control"], d["rule"]))
    for e in result["errors"]:
        sys.stderr.write("freeze_commit.py: error: %s\n" % e)
    return 2 if result["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
