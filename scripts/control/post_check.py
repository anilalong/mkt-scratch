#!/usr/bin/env python3
"""control-check post: validate the model's verdict, merge it with the precheck, post the result.

No model. Runs in the post job of .github/workflows/control-check.yml after the review job
(docs/CONTRACTS.md sections 16.4 and 16.5). Inputs:

    --precheck  the precheck job's own precheck.json (trusted: from the precheck artifact)
    --verdict   .mkt/control/control-check.json from the model artifact (untrusted until
                scripts/control/verdict.py says otherwise; missing or invalid is a no-verdict block)
    --bundle    the precheck job's bundle, never the copy inside the model artifact; its
                inputs/untrusted/ files are the text a note may not quote
    --run-json  run.json from the model artifact (metadata only, for the comment)

Merge rules:

- precheck findings (warnings by then: a deterministic block skips the model) come first;
- a no-verdict file is one block finding, rule no-verdict;
- each control in the precheck's list (claims_fact_checker, compliance_policy_reviewer, and
  budget_controller when budget_review) must appear in the verdict's controls, else a block
  finding control-missing for that control;
- the tier is the higher of the precheck's and the model's recomputed tier, at least T2 when
  an instruction was found; above the pull request's tier (its T2/T3 label, else T2) it is a
  block finding tier-above-label;
- the final verdict is block when any control or finding says block.

Outputs: <out>/result.json (the merged verdict), <out>/comment.md (the PR comment, marked
<!-- control-check -->), the step output `verdict` (pass or block). With --post it posts the
commit status control/check (success or failure, at most 140 characters, target_url RUN_URL)
and upserts the comment through scripts/control/github.py. Exit 0 when the result was
written (and posted), 2 when it could not be (missing precheck, GitHub error).
"""

import json
import os
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import verdict as verdict_mod  # noqa: E402
from lib import pii  # noqa: E402

__all__ = ["MARKER", "CONTEXT", "merge", "description", "comment", "sanitize", "main"]

MARKER = "<!-- control-check -->"
CONTEXT = "control/check"
MAX_DESCRIPTION = 140
COMPLIANCE = "compliance_policy_reviewer"
_TIER_ORDER = {"T0": 0, "T1": 1, "T2": 2, "T3": 3}


class PostError(Exception):
    """The result cannot be built. Exit 2."""


def _tier_max(*tiers):
    vals = [t for t in tiers if t in _TIER_ORDER]
    return max(vals, key=lambda t: _TIER_ORDER[t]) if vals else None


def _one_line(text, limit):
    s = " ".join(str(text).split())
    return s if len(s) <= limit else s[: limit - 3].rstrip() + "..."


def sanitize(text, limit=300):
    """One line for a markdown code span in a table: no backticks, pipes or line breaks."""
    return _one_line(text, limit).replace("`", "'").replace("|", "/")


def _key(f):
    return (f.get("control") or "", f.get("rule") or "", f.get("severity") or "", f.get("file") or "",
            int(f.get("line") or 0), f.get("note") or "")


def load_precheck(path):
    try:
        with open(path, encoding="utf-8") as f:
            pre = json.load(f)
    except (OSError, ValueError, UnicodeDecodeError):
        raise PostError("the precheck result is missing or not JSON")
    if not isinstance(pre, dict) or not isinstance(pre.get("pr"), int) or not pre.get("head_sha"):
        raise PostError("the precheck result has no pr or head_sha")
    if pre.get("mode") != "review":
        raise PostError("the precheck did not ask for a model review")
    return pre


def required_controls(pre):
    out = ["claims_fact_checker", "compliance_policy_reviewer"]
    if pre.get("budget_review"):
        out.append("budget_controller")
    return out


def merge(pre, ok, errors, normalized):
    """The merged result from the precheck and the validated (normalized) verdict."""
    findings = []
    seen = set()

    def add(f, source):
        item = {"control": f.get("control") or "", "rule": f.get("rule") or "", "severity": f.get("severity"),
                "file": f.get("file") or "", "line": int(f.get("line") or 0), "note": f.get("note") or "",
                "source": source}
        k = _key(item)
        if k not in seen:
            seen.add(k)
            findings.append(item)

    for f in pre.get("findings") or []:
        add(f, "precheck")
    no_verdict = bool(normalized.get("no_verdict")) or not ok
    controls = []
    if no_verdict:
        for f in normalized.get("findings") or []:
            add(dict(f, control=f.get("control") or "control-check"), "validator")
    else:
        for c in normalized.get("controls") or []:
            controls.append({"control": c["control"], "verdict": c["verdict"], "findings": len(c["findings"])})
            for f in c["findings"]:
                add(dict(f, control=c["control"]), "model")
        for f in normalized.get("findings") or []:
            add(f, "model")
        ran = set(c["control"] for c in controls)
        for r in required_controls(pre):
            if r not in ran:
                add({"control": r, "rule": "control-missing", "severity": "block",
                     "note": "%s did not report; the verdict must list every control the precheck named" % r},
                    "post")
    instruction = bool(pre.get("instruction_found")) or bool(normalized.get("instruction_found"))
    pr_tier = pre.get("pr_tier") or "T2"
    tier = _tier_max(pre.get("recomputed_tier"), None if no_verdict else normalized.get("recomputed_tier"))
    if instruction:
        tier = _tier_max(tier, "T2")
    if tier and _TIER_ORDER[tier] > _TIER_ORDER.get(pr_tier, 2):
        add({"control": COMPLIANCE, "rule": "tier-above-label", "severity": "block",
             "note": "recomputed %s is above the pull request's %s" % (tier, pr_tier)}, "post")
    blocked = no_verdict or any(f["severity"] == "block" for f in findings) or \
        any(c["verdict"] == "block" for c in controls)
    blocking = set(f["control"] for f in findings if f["severity"] == "block")
    blocking |= set(c["control"] for c in controls if c["verdict"] == "block")
    return {
        "pr": pre["pr"],
        "head_sha": pre["head_sha"],
        "verdict": "block" if blocked else "pass",
        "no_verdict": no_verdict,
        "validation_errors": len(errors or []),
        "recomputed_tier": tier,
        "pr_tier": pr_tier,
        "pr_tier_from_label": bool(pre.get("pr_tier_from_label")),
        "instruction_found": instruction,
        "controls": controls,
        "findings": findings,
        "blocking_controls": sorted(blocking) if blocked else [],
    }


def description(result):
    """The commit status text, at most 140 characters."""
    blocks = [f for f in result["findings"] if f["severity"] == "block"]
    warns = [f for f in result["findings"] if f["severity"] == "warn"]
    tier = result["recomputed_tier"] or result["pr_tier"]
    if result["no_verdict"]:
        text = "block: no valid verdict from the control review (fail closed)"
    elif result["verdict"] == "block":
        rules = []
        for f in blocks:
            if f["rule"] not in rules:
                rules.append(f["rule"])
        if not rules:
            rules = ["control verdict block"]
        text = "block: %s; tier %s" % (", ".join(rules), tier)
    else:
        text = "pass: %d control%s, tier %s" % (len(result["controls"]), "" if len(result["controls"]) == 1 else "s",
                                                tier)
        if warns:
            text += ", %d warning%s" % (len(warns), "" if len(warns) == 1 else "s")
    return _one_line(text, MAX_DESCRIPTION)


def comment(result, run_info=None, run_url=None):
    """The marked PR comment. Model text appears only in code spans, one line each.

    When the comment would fail the PII scan (a file name, say), paths and notes are withheld.
    """
    body = _comment(result, run_info, run_url, redact=False)
    if pii.scan(body):
        body = _comment(result, run_info, run_url, redact=True)
    return body


def _comment(result, run_info, run_url, redact):
    withheld = "withheld (PII scan)"
    lines = [MARKER, "### control/check: %s" % result["verdict"], ""]
    head = result["head_sha"][:12]
    tier = result["recomputed_tier"] or result["pr_tier"]
    lines.append("Head `%s`. Tier: recomputed %s, pull request %s%s. Instruction found in third-party input: %s."
                 % (head, tier, result["pr_tier"], "" if result["pr_tier_from_label"] else " (no T2 or T3 label)",
                    "yes" if result["instruction_found"] else "no"))
    if result["no_verdict"]:
        lines += ["", "The control review left no valid verdict file (%d validation error(s)), so the check "
                      "fails closed. Rerun the workflow, or overturn below." % result["validation_errors"]]
    if result["controls"]:
        lines += ["", "| Control | Verdict | Findings |", "| --- | --- | --- |"]
        for c in result["controls"]:
            lines.append("| %s | %s | %d |" % (c["control"], c["verdict"], c["findings"]))
    if result["findings"]:
        lines += ["", "| Severity | Control | Rule | Where | Note |", "| --- | --- | --- | --- | --- |"]
        for f in result["findings"]:
            where = f["file"] + ((":%d" % f["line"]) if f["line"] else "")
            if redact:
                where = withheld if where else ""
                f = dict(f, note=withheld if f["note"] else "")
            lines.append("| %s | %s | `%s` | %s | %s |" % (
                f["severity"], f["control"] or "-", sanitize(f["rule"], 64),
                ("`%s`" % sanitize(where, 300)) if where else "-",
                ("`%s`" % sanitize(f["note"])) if f["note"] else "-"))
    else:
        lines += ["", "No findings."]
    meta = []
    if isinstance(run_info, dict):
        if run_info.get("timed_out"):
            meta.append("the model run timed out")
        cost = run_info.get("total_cost_usd")
        if isinstance(cost, (int, float)) and not isinstance(cost, bool):
            meta.append("model cost %.2f USD" % cost)
        turns = run_info.get("num_turns")
        if isinstance(turns, int) and not isinstance(turns, bool):
            meta.append("%d turns" % turns)
    if meta:
        lines += ["", "Run: %s." % ", ".join(meta)]
    if result["verdict"] == "block":
        lines += ["", "To overturn this block: first comment `overturned: <one-line reason>`, then add the label "
                      "`overturned`. control-check then passes head `%s` and records the overturn with your reason "
                      "in `control/ledger/controls.md`. The overturn covers this head only: after a new push, remove "
                      "the label and add it again." % head]
    if run_url:
        lines += ["", "[Workflow run](%s)" % run_url]
    return "\n".join(lines) + "\n"


def _read_json(path):
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _write(path, text):
    d = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(d):
        os.makedirs(d)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _set_outputs(values):
    path = os.environ.get("GITHUB_OUTPUT", "")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            for k, v in values.items():
                f.write("%s=%s\n" % (k, v))


def build(precheck_path, verdict_path, bundle_dir=None):
    pre = load_precheck(precheck_path)
    corpus = verdict_mod.untrusted_from_bundle(bundle_dir) if bundle_dir else []
    ok, errors, normalized = verdict_mod.validate_file(
        "control-check", verdict_path, expect={"pr": pre["pr"], "head_sha": pre["head_sha"]}, untrusted=corpus)
    return merge(pre, ok, errors, normalized), errors


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="post_check.py", description="Validate, merge and post the control-check result.")
    ap.add_argument("--precheck", required=True)
    ap.add_argument("--verdict", required=True)
    ap.add_argument("--bundle", default=None)
    ap.add_argument("--run-json", default=None)
    ap.add_argument("--out-dir", default=os.path.join(".mkt", "post"))
    ap.add_argument("--post", action="store_true", help="post the status and upsert the comment")
    args = ap.parse_args(argv)
    try:
        result, errors = build(args.precheck, args.verdict, args.bundle)
    except PostError as e:
        sys.stderr.write("post_check.py: %s\n" % e)
        return 2
    run_url = os.environ.get("RUN_URL") or None
    result["description"] = description(result)
    body = comment(result, _read_json(args.run_json), run_url)
    _write(os.path.join(args.out_dir, "result.json"), json.dumps(result, indent=2, sort_keys=True) + "\n")
    _write(os.path.join(args.out_dir, "comment.md"), body)
    for e in errors[:20]:
        sys.stderr.write("post_check.py: verdict: %s\n" % e)
    print("control-check post: %s (%s)" % (result["verdict"], result["description"]))
    _set_outputs({"verdict": result["verdict"]})
    if args.post:
        from control import gh, github
        try:
            github.post_status(result["head_sha"], "success" if result["verdict"] == "pass" else "failure",
                               CONTEXT, result["description"], run_url)
            github.upsert_comment(result["pr"], MARKER, body)
        except (github.Refused, gh.GhError) as e:
            sys.stderr.write("post_check.py: %s\n" % e)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
