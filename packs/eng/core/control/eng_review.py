#!/usr/bin/env python3
"""The Code Reviewer's jobs without a model (eng/WORKFLOWS.md, eng-review; plan 6.6, Y28).

The workflow eng-review runs on pull_request_target. The file and this script come from main, so a
pull request cannot change the job that holds the API key. No job runs code from the pull request.
The precheck fetches the head as git objects and copies the changed files into a review bundle
(control/bundle.py), with one diff per file. The model job reads that bundle and writes one verdict
file. The post job checks the verdict and posts the commit status eng/review.

    eng_review.py precheck [--out-dir .mkt/precheck] [--post]
    eng_review.py post --precheck FILE --verdict FILE [--run-json FILE] [--out-dir .mkt/post] [--post]
    eng_review.py validate FILE --pr N --head-sha SHA

precheck reads the event from the environment: PR_NUMBER, BASE_SHA, HEAD_SHA, HEAD_REF, BASE_REF,
HEAD_REPO, GITHUB_REPOSITORY, PR_AUTHOR, PR_DRAFT, PR_LABELS, EVENT_ACTION, EVENT_LABEL,
EVENT_SENDER, ENG_OWNER_LOGIN, ENG_BOT_LOGIN, ENG_REVIEW_ENABLED and RUN_URL. Branch names and
labels are data, never run. The modes, in order:

    rerun-refused   a re-run that someone other than ENG_OWNER_LOGIN started (GITHUB_RUN_ATTEMPT above
                    1, GITHUB_TRIGGERING_ACTOR not you): no status and no model run. A re-run keeps
                    the first run's event, so it would replay your labels, and a re-run of a review
                    would roll the model again until it passes (eng_common.fresh_run)
    fork            the head branch is in another repository, or unknown: failure
    cannot-run      ENG_OWNER_LOGIN or ENG_BOT_LOGIN is unset or not a login: error (exit 1)
    owner           your own pull request: you opened it, its branch is outside eng/, every commit
                    is authored by you and committed by you or GitHub's web-flow, and no commit names
                    the machine account (the rule of eng-paths): success "not applicable"
    overturned      the owner's overturn (below): success "overturned by owner"
    overturn-refused  a labeled eng-overturned event that does not meet the overturn rules: the
                    status stays as it is
    disabled        ENG_REVIEW_ENABLED is not exactly `true`: failure "not enabled yet"
    draft           a draft pull request: pending until it is ready for review
    no-changes      nothing changed: success "not applicable"
    review          the model reviews the bundle: pending, needs_model=true

The overturn (plan 6.6). You comment `overturned: <reason>` on the pull request, then add the
label eng-overturned. On that labeled event the overturn passes when all of these hold:
the label's sender is ENG_OWNER_LOGIN; this head commit carries an eng/review failure posted by
github-actions[bot] (an overturn passes a block only); and your comment, whose first line starts
with `overturned:` and a reason, was made at or after the first such failure on this head. The
success says "overturned by owner (PR #<n>)". It covers this head and this pull request only. A
new push gets a new review. On a later event for the same head (a reopen), that success is kept
only while all of these hold (kept_overturn): eng-overturned is on the pull request now (read from
the API, not the event), the newest eng/overturned status of github-actions[bot] on the head is a
success, and the success names this pull request. A new pull request with the same head is
reviewed again.

You take an overturn back by removing eng-overturned. On that unlabeled event the precheck posts
eng/review failure "overturn taken back" on the head, then reviews the change again.

The verdict file (.mkt/control/eng-review.json), one JSON object with exactly these keys:

    {"pr": 41, "head_sha": "<40 hex>", "verdict": "pass" | "block", "instruction_found": false,
     "cross_browser": false, "deploy_class": "none" | "site" | "api-then-site",
     "findings": [{"rule": "privacy", "severity": "block" | "warn", "file": "apps/web/src/x.ts",
                   "line": 12, "note": "one plain sentence"}]}

Text fields pass the checks of control/verdict.py: at most 300 characters, the PII scan, no
instruction-like text, no URL, link, HTML, @mention or secret-shaped string. Anything missing,
malformed, stale (another pr or head_sha) or unreadable is a block with the rule no-verdict. The
post job adds two rules of its own: instruction-found when instruction_found is true, and
deploy-class when the reviewer's deploy class is not the deploy key of a card in the pull request.

Exit codes: 0 done (every mode); 1 cannot run (a login variable); 2 an error (the workflow then
posts an error status).
"""

import argparse
import datetime
import json
import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import eng_common as ec  # noqa: E402
from control import gh, github, switch, verdict  # noqa: E402
from checks import common  # noqa: E402
from lib import pii  # noqa: E402

__all__ = [
    "CONTEXT", "MARKER", "VERDICT_FILE", "OVERTURN_LABEL", "OVERTURN_DESCRIPTION", "TAKEBACK_DESCRIPTION",
    "overturn_description", "SWITCH", "MAX_TURNS",
    "MAX_BUDGET_USD", "TIMEOUT_SECONDS", "DEPLOY_CLASSES", "ReviewError", "is_owner_pr", "overturn_decision",
    "kept_overturn", "card_facts", "validate", "validate_file", "no_verdict", "merge", "describe", "comment_body",
    "precheck", "post", "main",
]

CONTEXT = "eng/review"
MARKER = "<!-- eng-review -->"
KIND = "eng-review"
VERDICT_FILE = ".mkt/control/eng-review.json"
OVERTURN_LABEL = "eng-overturned"
OVERTURN_DESCRIPTION = "overturned by owner"
TAKEBACK_DESCRIPTION = "block: overturn taken back (eng-overturned removed); reviewing again"
OVERTURN_CONTEXT = "eng/overturned"
SWITCH = "ENG_REVIEW_ENABLED"
# Y28: sonnet, at most 30 turns and 1.50 USD a review. The workflow passes the same values to
# run_model.sh, which refuses more than 60 turns, 5.00 USD or 2700 seconds.
MODEL = "sonnet"
MAX_TURNS = 30
MAX_BUDGET_USD = "1.50"
TIMEOUT_SECONDS = 1200
DEPLOY_CLASSES = tuple(ec.PACK.card_keys.get("deploy") or ("none", "site", "api-then-site"))
MAX_FINDINGS = 50
MAX_DIFF_BYTES = 200 * 1024
MAX_DIFF_TOTAL = 8 * 1024 * 1024
MAX_PR_COMMITS = 250   # GitHub lists at most 250 commits of a pull request
WEB_FLOW = "web-flow"  # GitHub's committer for a commit made on github.com
CROSS_BROWSER_LABEL = "cross-browser"

_RULE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}\Z")
_PATH = re.compile(r"^[A-Za-z0-9_.@+\[\]-][A-Za-z0-9_.@+/ \[\]-]{0,299}\Z")
_OVERTURN = re.compile(r"^\s*overturned:\s*\S", re.I)
_TIME = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.\d+)?Z\Z")
_CARD_PATH = re.compile(r"^%scards/[^/]+\.md\Z" % re.escape(ec.PACK.root))
_REQUIRED = ("pr", "head_sha", "verdict", "instruction_found", "cross_browser", "deploy_class", "findings")


class ReviewError(Exception):
    """The job cannot run (a bad event field, a bundle that cannot be built). Exit 2."""


def _env(env, name):
    return (env.get(name) or "").strip()


def _time(value):
    m = _TIME.match(value) if isinstance(value, str) else None
    if not m:
        return None
    return datetime.datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=datetime.timezone.utc)


# ---------------------------------------------------------------- pure rules

def is_owner_pr(author, head_ref, commits, owner, bot):
    """True for your own pull request: you opened it, its branch is outside the agent prefix, every
    commit is authored by you and committed by you or GitHub's web-flow, and no commit names the
    machine account. The same rule as eng-paths' "not applicable (owner PR)". An empty or unreadable
    commit list (None), or a list GitHub may have cut (MAX_PR_COMMITS), never counts as yours."""
    if not ec.same(author, owner):
        return False
    if common.branch_kind(head_ref or "", ec.PACK) != "owner":
        return False
    if not commits or len(commits) >= MAX_PR_COMMITS:
        return False
    for c in commits:
        if not isinstance(c, dict):
            return False
        a, m = ec.login_of(c.get("author")), ec.login_of(c.get("committer"))
        if ec.same(a, bot) or ec.same(m, bot):
            return False
        if not ec.same(a, owner) or not (ec.same(m, owner) or m == WEB_FLOW):
            return False
    return True


def _review_statuses(statuses):
    return [s for s in statuses or [] if isinstance(s, dict) and s.get("context") == CONTEXT
            and ec.login_of(s.get("creator")) == ec.STATUS_BOT]


def overturn_decision(statuses, comments, owner, sender):
    """(ok, reason) for a labeled eng-overturned event. statuses: the head commit's statuses;
    comments: the pull request's conversation comments."""
    if not ec.same(sender, owner):
        return False, "the label was not added by %s" % ec.OWNER_VARIABLE
    failures = [_time(s.get("created_at")) for s in _review_statuses(statuses) if s.get("state") == "failure"]
    failures = [t for t in failures if t is not None]
    if not failures:
        return False, "this head commit has no eng/review block; an overturn passes a block only"
    first_block = min(failures)
    for c in comments or []:
        if not isinstance(c, dict) or not ec.same(ec.login_of(c.get("user")), owner):
            continue
        made = _time(c.get("created_at"))
        if made is None or made < first_block:
            continue
        body = str(c.get("body") or "")
        first = next((line for line in body.splitlines() if line.strip()), "")
        if _OVERTURN.match(first):
            return True, OVERTURN_DESCRIPTION
    return False, "no comment 'overturned: <reason>' by the owner after the block on this head; comment first"


def overturn_description(pr):
    """The eng/review success of an overturn: it names the pull request it covers."""
    return "%s (PR #%d)" % (OVERTURN_DESCRIPTION, int(pr))


def kept_overturn(statuses, labels, pr):
    """True when this head keeps an earlier overturn of this pull request: eng-overturned is in labels (the labels
    now, from the API), the newest eng/overturned status of github-actions[bot] on the head is a success (eng-owner-ok
    posts a failure when the label is removed), and the head carries an eng/review success of github-actions[bot]
    that names this pull request (overturn_description)."""
    if OVERTURN_LABEL not in (labels or ()):
        return False
    record = [x for x in statuses or [] if isinstance(x, dict) and x.get("context") == OVERTURN_CONTEXT
              and ec.login_of(x.get("creator")) == ec.STATUS_BOT]
    if not record or record[0].get("state") != "success":
        return False
    return any(x.get("state") == "success" and x.get("description") == overturn_description(pr)
               for x in _review_statuses(statuses))


def card_facts(text):
    """{"brief_id", "deploy"} from a card's front matter ("" when absent)."""
    out = {"brief_id": "", "deploy": ""}
    lines = (text or "").splitlines()
    if not lines or lines[0].strip() != "---":
        return out
    for line in lines[1:]:
        if line.strip() == "---":
            break
        m = re.match(r"^(brief_id|deploy):\s*(\S+)\s*$", line)
        if m:
            out[m.group(1)] = m.group(2)
    if out["deploy"] and out["deploy"] not in DEPLOY_CLASSES:
        out["deploy"] = "invalid"
    if out["brief_id"] and not ec.PACK.brief_id_re.match(out["brief_id"]):
        out["brief_id"] = ""
    return out


# ---------------------------------------------------------------- the verdict

class _Checker(verdict._Checker):
    """control/verdict.py's field checks without the design spec: eng findings name no control.
    A path may hold brackets, as the site's routes do (apps/web/src/pages/[lang]/merge.astro)."""

    def __init__(self):  # noqa: D107 - no spec lookups
        self.root = None
        self.untrusted = []
        self.errors = []
        self.agents = set()
        self.controls = set()

    def rel_path(self, value, path):
        if value in (None, ""):
            return ""
        if not isinstance(value, str) or not _PATH.match(value) or ".." in value.split("/") \
                or value.startswith("/"):
            self.err(path, "must be a repository-relative path")
            return None
        if verdict.secret_shaped(value):
            self.err(path, "holds a key, token or other secret-shaped string")
            return None
        if pii.scan(value):
            self.err(path, "fails the PII scan")
            return None
        return value


def no_verdict(reason, expect=None):
    expect = expect or {}
    return {"pr": expect.get("pr") or 0, "head_sha": expect.get("head_sha") or "", "verdict": "block",
            "instruction_found": False, "cross_browser": False, "deploy_class": "",
            "findings": [{"rule": "no-verdict", "severity": "block", "file": "", "line": 0,
                          "note": reason[:verdict.MAX_TEXT]}],
            "no_verdict": True}


def validate(data, expect=None):
    """(ok, errors, normalized). errors name field paths and problems, never the text."""
    expect = expect or {}
    c = _Checker()
    if not isinstance(data, dict):
        c.err("$", "must be a JSON object")
        return False, c.errors, no_verdict("verdict file failed validation (1 error(s))", expect)
    try:
        c.obj(data, "$", _REQUIRED)
        pr = c.integer(data.get("pr"), "pr", 1)
        if pr is not None and expect.get("pr") is not None and pr != int(expect["pr"]):
            c.err("pr", "does not match the pull request under review")
        sha = data.get("head_sha")
        if not ec.valid_sha(sha):
            c.err("head_sha", "must be 40 lowercase hex characters")
        elif expect.get("head_sha") and sha != expect["head_sha"]:
            c.err("head_sha", "does not match the head commit under review (stale verdict)")
        result = c.enum(data.get("verdict"), "verdict", ("pass", "block"))
        instr = c.boolean(data.get("instruction_found"), "instruction_found")
        cross = c.boolean(data.get("cross_browser"), "cross_browser")
        deploy = c.enum(data.get("deploy_class"), "deploy_class", DEPLOY_CLASSES)
        findings = []
        for i, f in enumerate(c.lst(data.get("findings"), "findings", 0, MAX_FINDINGS)):
            p = "findings[%d]" % i
            if c.obj(f, p, ("rule", "severity", "note"), ("file", "line")) is None:
                continue
            rule = f.get("rule")
            if not isinstance(rule, str) or not _RULE.match(rule):
                c.err(p + ".rule", "must be a lowercase slug")
                rule = None
            elif rule == "no-verdict":
                c.err(p + ".rule", "no-verdict is reserved for the validator")
            severity = c.enum(f.get("severity"), p + ".severity", ("block", "warn"))
            file_ = c.rel_path(f.get("file"), p + ".file")
            line = f.get("line")
            line = c.integer(0 if line is None else line, p + ".line", 0, 10 ** 7)
            note = c.text(f.get("note"), p + ".note")
            findings.append({"rule": rule, "severity": severity, "file": file_ or "", "line": line or 0,
                             "note": note})
    except (TypeError, ValueError, KeyError, AttributeError) as e:
        c.err("$", "could not be checked (%s)" % e.__class__.__name__)
    if c.errors:
        return False, c.errors, no_verdict("verdict file failed validation (%d error(s))" % len(c.errors), expect)
    blocked = result == "block" or instr or any(f["severity"] == "block" for f in findings)
    return True, [], {"pr": pr, "head_sha": sha, "verdict": "block" if blocked else "pass",
                      "instruction_found": instr, "cross_browser": cross, "deploy_class": deploy,
                      "findings": findings, "no_verdict": False}


def validate_file(path, expect=None):
    """Read and validate a verdict file. A missing or unreadable file is a no-verdict block."""
    try:
        size = os.path.getsize(path)
    except OSError:
        return False, ["file: missing"], no_verdict("verdict file missing", expect)
    if os.path.islink(path) or size > verdict.MAX_FILE_BYTES:
        return False, ["file: a link or too large"], no_verdict("verdict file is a link or too large", expect)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f, object_pairs_hook=verdict._pairs, parse_constant=verdict._no_constant)
    except (OSError, ValueError, UnicodeDecodeError):
        return False, ["file: not valid JSON"], no_verdict("verdict file is not valid JSON", expect)
    return validate(data, expect)


def merge(v, pre):
    """The verdict with the post job's own rules. Returns a new dict."""
    out = json.loads(json.dumps(v))
    rules = set(f["rule"] for f in out["findings"])
    if out.get("instruction_found") and "instruction-found" not in rules:
        out["findings"].append({"rule": "instruction-found", "severity": "block", "file": "", "line": 0,
                                "note": "the reviewer found instruction-like text in the diff; it is a fault, "
                                        "never an order"})
    cards = [d for d in pre.get("card_deploy") or [] if d]
    if not out.get("no_verdict") and cards and out.get("deploy_class") not in cards:
        out["findings"].append({"rule": "deploy-class", "severity": "block", "file": "", "line": 0,
                                "note": "the deploy class in the card is not the deploy class the reviewer found"})
    if any(f["severity"] == "block" for f in out["findings"]):
        out["verdict"] = "block"
    return out


def describe(v, labels=()):
    """The one-line status description (at most 140 characters)."""
    if v.get("no_verdict"):
        return "block: no-verdict (the review did not finish or its verdict was invalid)"
    blocks = [f for f in v["findings"] if f["severity"] == "block"]
    warns = [f for f in v["findings"] if f["severity"] == "warn"]
    if v["verdict"] == "block":
        rules = []
        for f in blocks:
            if f["rule"] not in rules:
                rules.append(f["rule"])
        text = "block: %s (%d finding%s)" % (", ".join(rules) or "verdict", len(blocks), "" if len(blocks) == 1 else "s")
    else:
        text = "pass" + (" (%d warning%s)" % (len(warns), "" if len(warns) == 1 else "s") if warns else "")
    if v.get("cross_browser") and CROSS_BROWSER_LABEL not in (labels or ()):
        text += "; asks for the cross-browser label"
    return text if len(text) <= github.MAX_DESCRIPTION else text[: github.MAX_DESCRIPTION - 3] + "..."


def comment_body(v, pre, problems=0, run=None):
    """The marked comment: verdict facts and inert finding notes, never raw model text."""
    head = pre.get("head_sha") or ""
    lines = [MARKER, "### eng/review: %s" % ("block" if v["verdict"] == "block" else "pass"), "",
             "Head commit: `%s`. This review covers this commit only; a new push gets a new review." % head[:12], ""]
    if v.get("no_verdict"):
        lines += ["The review did not finish, or its verdict file was missing or invalid (%d problem%s). "
                  "The check stays closed. Re-run the workflow, or overturn the block." % (
                      problems, "" if problems == 1 else "s"), ""]
    else:
        cards = ", ".join("`%s`" % d for d in (pre.get("card_deploy") or [])) or "no card in this pull request"
        lines += [
            "- Deploy class found by the reviewer: `%s`. In the card: %s." % (v.get("deploy_class") or "none", cards),
            "- Cross-browser run: %s" % (
                "needed. Add the label `cross-browser` yourself if you agree." if v.get("cross_browser")
                else "not needed."),
            "- Instruction-like text in the diff: %s" % ("yes (reported as a fault)" if v.get("instruction_found")
                                                         else "no"),
            "",
        ]
    if v["findings"]:
        lines += ["| Severity | Rule | File | Line | Note |", "| --- | --- | --- | --- | --- |"]
        for f in v["findings"]:
            lines.append("| %s | %s | %s | %s | %s |" % (
                f["severity"], verdict.inert(f["rule"], 64), verdict.inert(f["file"], 200) or "-",
                f["line"] or "-", verdict.inert(f["note"])))
        lines.append("")
    if run and isinstance(run.get("result"), dict):
        r = run["result"]
        lines += ["Model run: %s turns, %s USD." % (r.get("num_turns", "?"), r.get("total_cost_usd", "?")), ""]
    lines += ["To overturn a block on this head commit: comment `overturned: <reason>` first, then add the label "
              "`eng-overturned`. Only your own comment and label count."]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- precheck

def _write_json(path, data):
    d = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(d):
        os.makedirs(d)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


def _labels(env):
    raw = _env(env, "PR_LABELS")
    try:
        data = json.loads(raw) if raw else []
    except ValueError:
        return []
    return [x.strip() for x in data if isinstance(x, str) and x.strip()] if isinstance(data, list) else []


def _diffs(base, head, manifest, out_dir):
    """One unified diff per bundle entry: <out_dir>/<n>.diff. Large diffs get a one-line note."""
    if os.path.isdir(out_dir):
        for name in os.listdir(out_dir):
            if re.match(r"^\d+\.diff\Z", name):
                os.unlink(os.path.join(out_dir, name))
            else:
                raise ReviewError("the diff directory holds files that are not diffs")
    else:
        os.makedirs(out_dir)
    total = 0
    for n, entry in sorted(manifest["files"].items(), key=lambda kv: int(kv[0])):
        paths = [p for p in (entry.get("old_path"), entry.get("path")) if p]
        proc = common.git(["diff", "--no-ext-diff", "--no-textconv", "--no-color", "-M100%",
                           "%s...%s" % (base, head), "--"] + paths, check=False)
        data = proc.stdout if proc.returncode == 0 else b"(the diff could not be computed)\n"
        if len(data) > MAX_DIFF_BYTES or total + len(data) > MAX_DIFF_TOTAL:
            data = ("(the diff is %d bytes, over the limit; read the head file in the bundle)\n" % len(data)).encode()
        total += len(data)
        with open(os.path.join(out_dir, "%s.diff" % n), "wb") as f:
            f.write(data)


def _review_vars(result, cards):
    return {
        "pr": result["pr"],
        "head_sha": result["head_sha"],
        "context": {
            "base_sha": result["base_sha"],
            "labels": result["labels"],
            "cards": cards,
            "card_deploy": result["card_deploy"],
            "deploy_classes": list(DEPLOY_CLASSES),
            "changed_files": result["changes"],
            "manifest": ".mkt/control/bundle/manifest.json",
            "bundle_dir": ".mkt/control/bundle",
            "diffs_dir": ".mkt/control/diffs",
            "briefs_dir": ec.PACK.path("briefs"),
            "verdict_file": VERDICT_FILE,
        },
    }


def precheck(args, env=None, slug=None):
    """Returns (result, exit code). Writes <out>/precheck.json, and in review mode vars.json,
    bundle/ and diffs/."""
    env = os.environ if env is None else env
    try:
        pr = int(_env(env, "PR_NUMBER"))
    except ValueError:
        pr = 0
    head_sha = _env(env, "HEAD_SHA")
    if pr <= 0 or not ec.valid_sha(head_sha):
        raise ReviewError("PR_NUMBER or HEAD_SHA is missing or malformed")
    action, label = _env(env, "EVENT_ACTION"), _env(env, "EVENT_LABEL")
    overturn_event = action == "labeled" and label == OVERTURN_LABEL
    takeback_event = action == "unlabeled" and label == OVERTURN_LABEL
    result = {"version": 1, "pr": pr, "head_sha": head_sha, "base_sha": _env(env, "BASE_SHA"), "event": action,
              "mode": "", "state": "", "description": "", "needs_model": False, "labels": _labels(env),
              "card_deploy": [], "changes": 0, "notes": []}
    url = _env(env, "RUN_URL") or ec.run_url(env) or None

    def post(state, desc):
        if args.post:
            github.post_status(head_sha, state, CONTEXT, desc, url, slug=slug)

    def finish(mode, state="", desc="", needs_model=False, code=0):
        result.update(mode=mode, state=state, description=desc, needs_model=needs_model)
        if state:
            post(state, desc)
        return result, code

    if action in ("labeled", "unlabeled") and label != OVERTURN_LABEL:
        return finish("skip")
    try:
        early_owner = ec.owner_login(env)
    except switch.LoginError:
        early_owner = ""  # cannot-run below says why
    if early_owner and not ec.fresh_run(early_owner, env):
        result["notes"].append("a re-run that %s did not start: no new verdict" % ec.OWNER_VARIABLE)
        return finish("rerun-refused")
    if takeback_event:
        # The overturn's success stays the newest status until something replaces it: replace it first.
        post("failure", TAKEBACK_DESCRIPTION)
        result["notes"].append("eng-overturned was removed: the overturn is taken back; the change is reviewed again")
    if not overturn_event:
        post("pending", "eng-review running")

    head_repo, this_repo = _env(env, "HEAD_REPO"), _env(env, "GITHUB_REPOSITORY")
    if not head_repo or not this_repo or head_repo.lower() != this_repo.lower():
        return finish("fork", "failure", "block: pull requests from forks or unknown repositories are not reviewed")
    try:
        owner = ec.owner_login(env)
        bot = ec.bot_login(env)
    except switch.LoginError as e:
        result["notes"].append(str(e))
        return finish("cannot-run", "error", "eng-review cannot run: %s is not set or not a login" % e.name, code=1)

    try:
        commits = github.list_pr_commits(pr, slug)
    except (gh.GhError, github.Refused) as e:
        commits = None
        result["notes"].append("the commits could not be read (%s); not an owner pull request" % e.__class__.__name__)
    if is_owner_pr(_env(env, "PR_AUTHOR"), _env(env, "HEAD_REF"), commits, owner, bot):
        return finish("owner", "success", "not applicable (owner PR)")

    try:
        statuses = github.list_statuses(head_sha, slug) or []
    except (gh.GhError, github.Refused) as e:
        statuses = None
        result["notes"].append("the head's statuses could not be read (%s)" % e.__class__.__name__)
    if overturn_event:
        ok, why = False, "the head's statuses could not be read"
        if statuses is not None:
            try:
                comments = github.list_issue_comments(pr, slug) or []
            except (gh.GhError, github.Refused):
                comments = None
            ok, why = (False, "the comments could not be read") if comments is None else \
                overturn_decision(statuses, comments, owner, _env(env, "EVENT_SENDER"))
        if ok:
            return finish("overturned", "success", overturn_description(pr))
        result["notes"].append(why)
        return finish("overturn-refused")
    if statuses and not takeback_event:
        try:
            labels_now = ec.current_labels(pr, slug)
        except (gh.GhError, github.Refused) as e:
            labels_now = []
            result["notes"].append("the labels could not be read (%s); an earlier overturn is not kept"
                                   % e.__class__.__name__)
        if kept_overturn(statuses, labels_now, pr):
            return finish("overturned", "success", overturn_description(pr))

    if env.get(SWITCH) != "true":
        return finish("disabled", "failure", "eng-review not enabled yet (%s is not true)" % SWITCH)
    if _env(env, "PR_DRAFT") == "true":
        return finish("draft", "pending", "waiting: a draft pull request is reviewed when it is ready")

    base = _env(env, "BASE_SHA")
    if not ec.valid_sha(base):
        raise ReviewError("BASE_SHA is missing or malformed")
    from control import bundle as bundle_mod
    out_dir = args.out_dir
    try:
        meta = bundle_mod.pr_metadata(number=pr, head_ref=_env(env, "HEAD_REF"), base_ref=_env(env, "BASE_REF"),
                                      labels_json=json.dumps(result["labels"]))
        manifest = bundle_mod.build(base, head_sha, os.path.join(out_dir, "bundle"), ".", meta)
        _diffs(base, head_sha, manifest, os.path.join(out_dir, "diffs"))
    except (bundle_mod.BundleError, common.CheckError) as e:
        raise ReviewError("the review bundle could not be built (%s)" % e)
    result["changes"] = manifest["counts"]["listed"]
    if not result["changes"]:
        return finish("no-changes", "success", "not applicable (no changed files)")
    cards = []
    for n, entry in sorted(manifest["files"].items(), key=lambda kv: int(kv[0])):
        if entry.get("status") == "D" or not _CARD_PATH.match(entry.get("path") or ""):
            continue
        text = ""
        if entry.get("copied") and entry.get("bundle"):
            with open(os.path.join(out_dir, "bundle", entry["bundle"]), encoding="utf-8", errors="replace") as f:
                text = f.read()
        facts = card_facts(text)
        cards.append({"path": entry["path"], "brief_id": facts["brief_id"], "deploy": facts["deploy"]})
    result["card_deploy"] = sorted(set(c["deploy"] for c in cards if c["deploy"]))
    _write_json(os.path.join(out_dir, "vars.json"), _review_vars(result, cards))
    return finish("review", "pending", "eng-review running: the Code Reviewer reads the change", needs_model=True)


# ---------------------------------------------------------------- post

def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def post(args, slug=None):
    """Validate the verdict, add the post rules, post eng/review and the comment. Returns (result, code)."""
    pre = _load(args.precheck)
    if pre is None or pre.get("mode") != "review" or not ec.valid_sha(pre.get("head_sha") or ""):
        raise ReviewError("the precheck result is missing or is not a review")
    expect = {"pr": pre["pr"], "head_sha": pre["head_sha"]}
    ok, errors, v = validate_file(args.verdict, expect)
    run = _load(args.run_json) if args.run_json else None
    final = merge(v, pre)
    state = "failure" if final["verdict"] == "block" else "success"
    desc = describe(final, pre.get("labels") or ())
    out = {"pr": pre["pr"], "head_sha": pre["head_sha"], "verdict": final["verdict"], "state": state,
           "description": desc, "valid": ok, "problems": len(errors), "findings": final["findings"],
           "deploy_class": final.get("deploy_class"), "cross_browser": final.get("cross_browser"),
           "errors": []}
    if args.out_dir:
        _write_json(os.path.join(args.out_dir, "result.json"), out)
    for e in errors[:50]:
        sys.stderr.write("eng_review.py: verdict: %s\n" % e)
    code = 0
    if args.post:
        url = os.environ.get("RUN_URL") or ec.run_url() or None
        github.post_status(pre["head_sha"], state, CONTEXT, desc, url, slug=slug)
        try:
            github.upsert_comment(pre["pr"], MARKER, comment_body(final, pre, len(errors), run), slug=slug)
        except (gh.GhError, github.Refused) as e:
            out["errors"].append("comment not posted (%s)" % e)
            code = 2
    ec.write_outputs({"verdict": final["verdict"]})
    return out, code


def main(argv=None):
    ap = argparse.ArgumentParser(prog="eng_review.py", description="The Code Reviewer's jobs without a model.")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("precheck")
    p.add_argument("--out-dir", default=os.path.join(".mkt", "precheck"))
    p.add_argument("--post", action="store_true", help="post the eng/review statuses")
    p = sub.add_parser("post")
    p.add_argument("--precheck", required=True)
    p.add_argument("--verdict", required=True)
    p.add_argument("--run-json", default="")
    p.add_argument("--out-dir", default=os.path.join(".mkt", "post"))
    p.add_argument("--post", action="store_true", help="post the status and the comment")
    p = sub.add_parser("validate")
    p.add_argument("file")
    p.add_argument("--pr", type=int, required=True)
    p.add_argument("--head-sha", required=True)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "precheck":
            result, code = precheck(args)
            _write_json(os.path.join(args.out_dir, "precheck.json"), result)
            ec.write_outputs({"mode": result["mode"], "state": result["state"],
                              "needs_model": "true" if result["needs_model"] else "false"})
            print("eng-review precheck: %s%s" % (result["mode"], (" (%s)" % result["description"])
                                                 if result["description"] else ""))
            for n in result["notes"]:
                print("note: %s" % n)
            ec.write_summary(["### eng-review precheck", "", "Mode: %s. %s" % (result["mode"], result["description"])]
                             + ["- %s" % n for n in result["notes"]])
            if code == 1:
                print("::error title=eng-review cannot run::%s" % "; ".join(result["notes"]))
            return code
        if args.cmd == "post":
            out, code = post(args)
            print("eng-review post: %s (%s)" % (out["verdict"], out["description"]))
            for e in out["errors"]:
                sys.stderr.write("eng_review.py: %s\n" % e)
            ec.write_summary(["### eng/review", "", "%s: %s" % (out["state"], out["description"])])
            return code
        if args.cmd == "validate":
            ok, errors, v = validate_file(args.file, {"pr": args.pr, "head_sha": args.head_sha})
            sys.stdout.write(json.dumps(v, indent=2) + "\n")
            for e in errors[:50]:
                sys.stderr.write("eng_review.py: %s\n" % e)
            return 0 if ok else 1
    except ReviewError as e:
        sys.stderr.write("eng_review.py: error: %s\n" % e)
        return 2
    except (gh.GhError, github.Refused) as e:
        sys.stderr.write("eng_review.py: GitHub error: %s\n" % e)
        return 2
    ap.print_help(sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
