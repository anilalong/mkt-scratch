#!/usr/bin/env python3
"""control-premortem: the bundle before the model, the comment after it. No model.

.github/workflows/control-premortem.yml runs on a pull request into main labelled `plan`
(docs/CONTRACTS.md sections 16.1 and 16.4). agent_evaluator writes three failure modes for
the plan; this script prepares its input and posts its output.

    post_premortem.py prepare [--repo .] [--out-dir .mkt/premortem]
        From BASE_SHA, HEAD_SHA, PR_NUMBER (HEAD_REF, BASE_REF, PR_LABELS as metadata), builds
        the review bundle with scripts/control/bundle.py and keeps only the files under plan/
        and briefs/. Writes <out>/bundle/ and <out>/vars.json, and the step output
        needs_model (true when at least one plan or brief file was copied).

    post_premortem.py post --verdict .mkt/control/premortem.json [--pr N] [--bundle DIR]
                           [--no-plan] [--out-dir .mkt/premortem-post] [--post]
        Validates premortem.json with scripts/control/verdict.py (exactly three failure
        modes, each text at most 300 characters, PII-free, no instruction-like text) against
        the pull request number, writes <out>/comment.md marked <!-- control-premortem -->, and
        with --post upserts it on the pull request. --no-plan writes the "nothing to review"
        comment. Exit 0 posted, 1 when the verdict was missing or invalid (the comment says so
        and the run shows red), 2 on a GitHub or file error.

The comment is advice for the owner's merge decision, not a status check.
"""

import json
import os
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import verdict as verdict_mod  # noqa: E402
from lib import pii  # noqa: E402

__all__ = ["MARKER", "PLAN_PREFIXES", "prune_bundle", "prepare", "comment", "main"]

MARKER = "<!-- control-premortem -->"
PLAN_PREFIXES = ("plan/", "briefs/")


def plain(text):
    """Model text as one inert markdown code span (verdict.inert): one line, and no link,
    image, HTML or mention renders inside it. The validator already refuses those; this is the
    second layer."""
    return verdict_mod.inert(text)


def prune_bundle(bundle_dir, prefixes=PLAN_PREFIXES):
    """Keep only bundle files under the prefixes. Returns the rewritten manifest."""
    path = os.path.join(bundle_dir, "manifest.json")
    with open(path, encoding="utf-8") as f:
        manifest = json.load(f)
    kept = {}
    counts = {"listed": 0, "copied": 0, "skipped": 0}
    for n, entry in sorted((manifest.get("files") or {}).items(), key=lambda kv: int(kv[0])):
        name = entry.get("bundle")
        if any(str(entry.get("path", "")).startswith(p) for p in prefixes):
            kept[n] = entry
            counts["listed"] += 1
            counts["copied" if entry.get("copied") else "skipped"] += 1
        elif name and os.path.isfile(os.path.join(bundle_dir, name)):
            os.unlink(os.path.join(bundle_dir, name))
    manifest["files"] = kept
    manifest["counts"] = counts
    manifest["filter"] = list(prefixes)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
        f.write("\n")
    return manifest


def prepare(out_dir, repo="."):
    from control import bundle as bundle_mod
    pr_raw = os.environ.get("PR_NUMBER", "").strip()
    if not pr_raw.isdigit() or int(pr_raw) <= 0:
        raise ValueError("PR_NUMBER is not a pull request number")
    pr = int(pr_raw)
    meta = bundle_mod.pr_metadata()
    bdir = os.path.join(out_dir, "bundle")
    m = bundle_mod.build(os.environ.get("BASE_SHA", ""), os.environ.get("HEAD_SHA", ""), bdir, repo, meta)
    m = prune_bundle(bdir)
    files = [{"n": int(n), "path": e["path"], "status": e["status"], "copied": e["copied"], "reason": e["reason"]}
             for n, e in sorted(m["files"].items(), key=lambda kv: int(kv[0]))]
    variables = {
        "pr": pr,
        "head_sha": m["head_sha"],
        "plan": {
            "bundle_dir": ".mkt/control/bundle",
            "manifest": ".mkt/control/bundle/manifest.json",
            "files": files,
            "verdict_file": ".mkt/control/premortem.json",
            "control_memory_dir": ".mkt/control-memory",
        },
    }
    with open(os.path.join(out_dir, "vars.json"), "w", encoding="utf-8") as f:
        json.dump(variables, f, indent=2, sort_keys=True)
        f.write("\n")
    return m["counts"]["copied"] > 0, m["counts"]


def comment(pr, ok, normalized, errors=(), no_plan=False, head_sha=""):
    lines = [MARKER, "### Pre-mortem: three ways this plan fails", ""]
    if no_plan:
        lines.append("This pull request changes no file under `plan/` or `briefs/`, so there is no plan to review.")
    elif not ok:
        lines.append("No pre-mortem this time: agent_evaluator left no valid `premortem.json` (%d validation "
                     "error(s)). The plan can still merge; rerun the workflow to try again." % len(errors or []))
    else:
        if head_sha:
            lines.append("agent_evaluator, on head `%s`. Each item: how the plan fails, the earliest sign, and "
                         "what prevents it." % head_sha[:12])
            lines.append("")
        for i, m in enumerate(normalized.get("failure_modes") or [], 1):
            lines.append("%d. %s" % (i, plain(m["mode"])))
            lines.append("   - Early signal: %s" % plain(m["early_signal"]))
            lines.append("   - Prevention: %s" % plain(m["prevention"]))
    lines += ["", "Merge means approved; close means returned. This comment is advice, not a required check."]
    body = "\n".join(lines) + "\n"
    if pii.scan(body):
        body = "\n".join([MARKER, "### Pre-mortem: three ways this plan fails", "",
                          "The pre-mortem text failed the PII scan and is withheld. Rerun the workflow."]) + "\n"
    return body


def _set_outputs(values):
    path = os.environ.get("GITHUB_OUTPUT", "")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            for k, v in values.items():
                f.write("%s=%s\n" % (k, v))


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="post_premortem.py", description="control-premortem bundle and comment.")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("prepare")
    p.add_argument("--repo", default=".")
    p.add_argument("--out-dir", default=os.path.join(".mkt", "premortem"))
    p = sub.add_parser("post")
    p.add_argument("--verdict", required=True)
    p.add_argument("--pr", type=int, default=None)
    p.add_argument("--head-sha", default=None)
    p.add_argument("--bundle", default=None)
    p.add_argument("--no-plan", action="store_true")
    p.add_argument("--out-dir", default=os.path.join(".mkt", "premortem-post"))
    p.add_argument("--post", action="store_true")
    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help(sys.stderr)
        return 2
    if args.cmd == "prepare":
        from control import bundle as bundle_mod
        try:
            needs, counts = prepare(args.out_dir, args.repo)
        except (ValueError, OSError, bundle_mod.BundleError) as e:
            sys.stderr.write("post_premortem.py: %s\n" % e)
            return 2
        print("premortem: %d plan or brief file(s) copied, %d listed" % (counts["copied"], counts["listed"]))
        _set_outputs({"needs_model": "true" if needs else "false"})
        return 0

    pr = args.pr
    if pr is None:
        raw = os.environ.get("PR_NUMBER", "").strip()
        pr = int(raw) if raw.isdigit() else None
    if not pr or pr <= 0:
        sys.stderr.write("post_premortem.py: give --pr or PR_NUMBER\n")
        return 2
    head_sha = args.head_sha or os.environ.get("HEAD_SHA", "")
    if args.no_plan:
        ok, errors, normalized = True, [], {}
    else:
        corpus = verdict_mod.untrusted_from_bundle(args.bundle) if args.bundle else []
        ok, errors, normalized = verdict_mod.validate_file("premortem", args.verdict, expect={"pr": pr},
                                                           untrusted=corpus)
    body = comment(pr, ok, normalized, errors, args.no_plan, head_sha)
    os.makedirs(args.out_dir, exist_ok=True)
    with open(os.path.join(args.out_dir, "comment.md"), "w", encoding="utf-8") as f:
        f.write(body)
    for e in errors[:20]:
        sys.stderr.write("post_premortem.py: verdict: %s\n" % e)
    print("premortem: %s" % ("no plan" if args.no_plan else ("valid" if ok else "no verdict")))
    if args.post:
        from control import gh, github
        try:
            github.upsert_comment(pr, MARKER, body)
        except (github.Refused, gh.GhError) as e:
            sys.stderr.write("post_premortem.py: %s\n" % e)
            return 2
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
