#!/usr/bin/env python3
"""The no-model scan of control-sweep (docs/CONTRACTS.md section 16.1; roadmap weeks 2 and 3).

Runs in the `scan` job on a checkout of main with full history (fetch-depth 0). It reads the
open pull requests through the REST API (control.github, GITHUB_TOKEN) and the files from
git objects; nothing from a pull request is checked out or run.

    T2 pull requests are those labelled T2, and claude/ pull requests with neither a T2 nor a
    T3 label (precheck counts no label as T2); friday-batch is exempt from (a).
(a) stale     open T2 pull requests into main older than 72 hours: the apply job labels them
              stale and closes them.
    sla_miss  T2 pull requests at least 24 hours old with no owner action (a review or a
              comment by MKT_OWNER_LOGIN) within their first 24 hours: the open ones, and the
              ones closed since the last sweep (open for 24 hours or more before they closed),
              so a miss is not lost when the pull request closes between two sweeps. The apply
              job records one owner SLA miss per pull request in the ledger.
(b) injection lib.injection over the inputs/untrusted/ files changed on main since the
              watermark (first-parent history, so the times are GitHub's merge times), over
              the inputs/untrusted/ files of open claude/ pull request heads whose last commit
              touching the file is at most 6 hours older than the last scan, and over the
              added lines of memory/ changes merged into main since the watermark. The
              watermark is control/state.json `sweep` (main_sha and scanned_at of the last
              sweep that was applied in full, written by sweep_apply.py); a missing, unreadable
              or foreign watermark falls back to the last 48 hours (--hours). A hit is file, line and
              pattern id; no text. The producing agents are the `agent` fields of the result
              cards changed with the file. A memory line may name a session script
              (lib.bash_policy.DOER_SCRIPTS, such as scripts/fetch_untrusted.sh) without a
              tool_command hit; untrusted files get no such allowance.
(c) t0_sample on Friday (MKT_TZ) or when asked: ceil(10 percent) of the files changed on the
              claude/t0/<date> branches of the last 7 days (ledger/audit/ and cards/*.failed
              left out), ordered by sha256 of "<branch>\\n<path>", the first ones taken.
(d) integrity open pull requests labelled integrity, each with a review bundle.
(e) scope_audit the monthly scope audit of the tool access registry (scope_audit.py), read at
              the main commit: on the first sweep of each calendar month (MKT_TZ) from week 7
              after day0 (memory/enable-list.yaml), that is the first sweep whose month has no
              scope-audit line in control/ledger/controls.md, or when asked (FORCE_SCOPE_AUDIT
              "true", --scope-audit yes). It writes scope-audit.json and scope-audit.md, appends
              the summary to GITHUB_STEP_SUMMARY, and names the open claude/ pull requests that
              change a file the audit reads (scope_prs). When the audit has findings, each of those
              pull requests gets a review bundle (scope/<pr>/, scripts/control/bundle.py), so the
              reviewer can see the change it comments on. An input it cannot read is listed under
              errors, and the apply job then records nothing for the month.
(f) needs_model is true when (b), (c) or (d) found anything, or when (e) ran in full with findings
              and an open claude/ pull request changes a file the audit reads (the reviewer's
              only output for a scope finding is a comment on such a pull request; the ledger
              lines and the page need no model).

Output directory (default .mkt/sweep/), uploaded as the artifact sweep-scan:

    scan.json             everything above, for the apply job (stale and sla_miss included),
                          with the window used and next_watermark
    vars.json             the values of .github/control/prompts/sweep.md for the model job
    untrusted/<n>.txt     the files with hits, with untrusted/manifest.json
    t0/<n>.txt            the sampled T0 files, with t0/manifest.json
    integrity/<pr>/       a scripts/control/bundle.py bundle per integrity pull request
    scope/<pr>/           a bundle per scope_prs pull request, when the scope audit has findings
    scope-audit.json      the scope audit result, when it ran (scope_audit.py)
    scope-audit.md        its Markdown summary

The git helpers here (git, fetch, changed, show, card_agents, first_parent_base) are also
used by scorecard_collect.py.

CLI:

    sweep_scan.py [--out .mkt/sweep] [--repo-dir .] [--main-ref HEAD] [--now ISO] [--hours 48]
                  [--t0 auto|yes|no] [--scope-audit auto|yes|no] [--remote origin]

--hours is the fallback window when control/state.json holds no usable watermark.

Environment: GITHUB_REPOSITORY, GH_TOKEN, MKT_TZ, MKT_OWNER_LOGIN, MKT_BOT_LOGIN (required, no
default: unset, empty or not a GitHub login stops the scan with exit 2 before any read; the error
names the variable, never its value), FORCE_T0_SAMPLE ("true" draws the T0 sample on any day),
FORCE_SCOPE_AUDIT ("true" runs the scope audit before week 7 or a second time in a month),
GITHUB_OUTPUT (gets needs_model=true|false), GITHUB_STEP_SUMMARY (gets the scope audit summary).
Exit 0 when the outputs are written (partial failures are listed under "errors" in scan.json), 2
when they cannot be.
"""

import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import REPO_ROOT  # noqa: E402
from control import bundle as bundle_mod  # noqa: E402
from control import gh, github, ladder, scope_audit, switch  # noqa: E402
from lib import bash_policy, cards, injection, miniyaml, runclock, spec  # noqa: E402

__all__ = [
    "EMPTY_TREE", "STALE_HOURS", "SLA_HOURS", "T0_DAYS", "MAX_HITS_PER_FILE", "MAX_INTEGRITY_PRS",
    "ScanError", "git", "fetch", "resolve", "changed", "show", "card_agents", "first_parent_base",
    "pr_labels", "counts_as_t2", "owner_acted_within", "stale_and_sla", "closed_prs_since", "read_watermark",
    "scan_main", "scan_pr_heads", "t0_population", "t0_sample", "scope_prs", "run_scope_audit", "scan",
    "write_outputs",
]

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
STALE_HOURS = 72
SLA_HOURS = 24
FALLBACK_HOURS = 48
# Pull request heads are scanned by commit time, which is when a commit was made, not pushed:
# a commit made before the last scan and pushed after it must still be seen.
PR_OVERLAP_HOURS = 6
T0_DAYS = 7
MAX_HITS_PER_FILE = 50
MAX_INTEGRITY_PRS = 10
MAX_TEXT_BYTES = 200 * 1024
MAX_UNTRUSTED_BYTES = 3 * 1024 * 1024

_REF = re.compile(r"^[A-Za-z0-9._/-]{1,200}\Z")
_T0_BRANCH = re.compile(r"^claude/t0/(\d{4}-\d{2}-\d{2})\Z")
_CARD = re.compile(r"^cards/[^/]+\.md\Z")
_SHA = re.compile(r"^[0-9a-f]{40}\Z")


class ScanError(Exception):
    """The scan cannot run at all (no repository, no main)."""


# ---------------------------------------------------------------- git helpers

def git(repo, args, check=True, stdin=None):
    """Run git in repo. Returns the CompletedProcess (bytes). Raises ScanError when check."""
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env.pop("GIT_EXTERNAL_DIFF", None)
    proc = subprocess.run(["git", "-C", repo, "-c", "core.quotepath=off"] + list(args),
                          input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    if check and proc.returncode != 0:
        raise ScanError("git %s failed with exit code %d" % (args[0], proc.returncode))
    return proc


def fetch(repo, remote, refspecs):
    """git fetch the refspecs (no tags). True on success."""
    if not refspecs:
        return True
    p = git(repo, ["fetch", "--no-tags", "--quiet", remote] + list(refspecs), check=False)
    return p.returncode == 0


def resolve(repo, rev):
    """The full commit id of rev, or None."""
    if not rev:
        return None
    p = git(repo, ["rev-parse", "--verify", "--quiet", rev + "^{commit}"], check=False)
    if p.returncode != 0:
        return None
    return p.stdout.decode("utf-8").strip() or None


def changed(repo, base, head, paths=(), three_dot=False):
    """[(status letter, path)] between base and head (no rename detection). base None means
    the empty tree. three_dot diffs from the merge base of base and head."""
    if base is None:
        rng = [EMPTY_TREE, head]
    elif three_dot:
        rng = ["%s...%s" % (base, head)]
    else:
        rng = [base, head]
    args = ["diff", "--no-ext-diff", "--no-textconv", "--name-status", "-z", "--no-renames"] + rng
    if paths:
        args += ["--"] + list(paths)
    out = git(repo, args).stdout.decode("utf-8", "surrogateescape")
    parts = out.split("\0")
    if parts and parts[-1] == "":
        parts.pop()
    result = []
    for i in range(0, len(parts) - 1, 2):
        result.append((parts[i][:1], parts[i + 1]))
    return result


def show(repo, sha, path):
    """The bytes of path at sha, or None."""
    p = git(repo, ["cat-file", "blob", "%s:%s" % (sha, path)], check=False)
    return p.stdout if p.returncode == 0 else None


def blob_size(repo, sha, path):
    p = git(repo, ["cat-file", "-s", "%s:%s" % (sha, path)], check=False)
    try:
        return int(p.stdout.decode("utf-8").strip()) if p.returncode == 0 else None
    except ValueError:
        return None


def _is_text(data):
    if b"\x00" in data[:8000]:
        return False
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def card_agent(text, root=None):
    """The agent id in a result card's front matter, when it names an agent of the design."""
    try:
        fm, _body = cards.split_front_matter(text)
        data = miniyaml.loads(fm)
    except (ValueError, miniyaml.MiniYamlError):
        return None
    agent = str(data.get("agent") or "").strip()
    return agent if agent in spec.agent_ids(root or REPO_ROOT) else None


def card_agents(repo, base, head, three_dot=True, root=None):
    """Sorted agent ids of the result cards added or changed between base and head."""
    found = set()
    for status, path in changed(repo, base, head, ["cards"], three_dot=three_dot):
        if status not in ("A", "M") or not _CARD.match(path):
            continue
        data = show(repo, head, path)
        if data is None or len(data) > MAX_TEXT_BYTES or not _is_text(data):
            continue
        agent = card_agent(data.decode("utf-8"), root)
        if agent:
            found.add(agent)
    return sorted(found)


def first_parent_base(repo, ref, before):
    """The newest first-parent commit of ref committed at or before `before` (aware datetime),
    or None when ref has none that old."""
    stamp = before.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    p = git(repo, ["rev-list", "-1", "--first-parent", "--before=" + stamp, ref], check=False)
    sha = p.stdout.decode("utf-8").strip() if p.returncode == 0 else ""
    return sha or None


def _commit_agents(repo, commit, root=None):
    parent = resolve(repo, commit + "^1")
    return card_agents(repo, parent, commit, three_dot=False, root=root)


# ---------------------------------------------------------------- pull requests

def pr_labels(pr):
    """The contract labels on a pull request (other label names are left out)."""
    out = []
    for item in (pr or {}).get("labels") or []:
        name = item.get("name") if isinstance(item, dict) else item
        if isinstance(name, str) and name in github.LABELS and name not in out:
            out.append(name)
    return out


def _ref(value):
    s = str(value or "")
    return s if _REF.match(s) else "?"


def counts_as_t2(labels, head_ref):
    """True for a T2 pull request: labelled T2, or a claude/ head with neither T2 nor T3 (the
    precheck's rule: no tier label counts as T2). Owner branches need the label."""
    labels = list(labels or [])
    if "T2" in labels:
        return True
    return "T3" not in labels and str(head_ref or "").startswith("claude/")


def _login(user):
    return str((user or {}).get("login") or "") if isinstance(user, dict) else ""


def _is_owner(login, owner, bot_login):
    if not login:
        return False
    if owner:
        return login == owner
    if not bot_login:
        # Fail closed: without MKT_OWNER_LOGIN and MKT_BOT_LOGIN no person can be told from the
        # machine account, so nobody's review or comment counts as the owner's.
        return False
    return not login.endswith("[bot]") and login.lower() != bot_login.lower()


def owner_acted_within(reviews, comments, created, hours, owner, bot_login):
    """True when the owner reviewed or commented within `hours` of `created`."""
    limit = created + datetime.timedelta(hours=hours)
    for r in reviews or []:
        t = ladder.parse_time((r or {}).get("submitted_at"))
        if t and t <= limit and _is_owner(_login((r or {}).get("user")), owner, bot_login):
            return True
    for c in comments or []:
        t = ladder.parse_time((c or {}).get("created_at"))
        if t and t <= limit and _is_owner(_login((c or {}).get("user")), owner, bot_login):
            return True
    return False


def stale_and_sla(prs, now, owner=None, bot_login=None, slug=None, errors=None, closed=()):
    """(stale, sla_miss) lists from the open pull requests into main and the ones closed since
    the last sweep (closed: pull request objects; only the SLA applies to them). bot_login is
    MKT_BOT_LOGIN; it has no default, and without it and the owner no action counts as the
    owner's."""
    stale, misses = [], []
    seen = set()
    for pr, is_open in [(p, True) for p in prs or []] + [(p, False) for p in closed or []]:
        if not isinstance(pr, dict):
            continue
        labels = pr_labels(pr)
        head_ref = (pr.get("head") or {}).get("ref")
        if not counts_as_t2(labels, head_ref) or "friday-batch" in labels:
            continue
        created = ladder.parse_time(pr.get("created_at"))
        number = pr.get("number")
        if created is None or not isinstance(number, int) or number in seen:
            continue
        seen.add(number)
        end = now if is_open else ladder.parse_time(pr.get("closed_at") or pr.get("merged_at"))
        if end is None:
            continue
        age = (end - created).total_seconds() / 3600.0
        item = {"pr": number, "head_ref": _ref(head_ref),
                "created_at": created.strftime("%Y-%m-%dT%H:%M:%SZ"), "age_hours": round(age, 1),
                "labels": labels}
        if not is_open:
            item["closed"] = True
        if is_open and age >= STALE_HOURS:
            stale.append(item)
        if age >= SLA_HOURS:
            try:
                reviews = github.list_pr_reviews(number, slug)
                comments = github.list_issue_comments(number, slug)
            except gh.GhError as e:
                if errors is not None:
                    errors.append("owner actions of pull request %d could not be read (%s)" % (number, e.status))
                continue
            if not owner_acted_within(reviews, comments, created, SLA_HOURS, owner, bot_login):
                misses.append(item)
    return stale, misses


def closed_prs_since(since, slug=None, max_pages=20):
    """Closed pull requests into main updated since `since`, newest update first."""
    out = []
    for page in range(1, max_pages + 1):
        items = gh.get(gh.repo_path("pulls", slug), params={
            "state": "closed", "base": "main", "sort": "updated", "direction": "desc",
            "per_page": 100, "page": page}) or []
        if not isinstance(items, list) or not items:
            break
        stop = False
        for pr in items:
            t = ladder.parse_time((pr or {}).get("updated_at"))
            if t is not None and t < since:
                stop = True
                break
            out.append(pr)
        if stop or len(items) < 100:
            break
    return out


def read_watermark(repo, main_sha, slug=None, errors=None):
    """(base commit, scanned_at) from control/state.json `sweep`, or (None, None) when there
    is none or it cannot be used (unreadable, not a commit here, not an ancestor of main)."""
    from control import state_commit
    try:
        text, _sha = state_commit.read(state_commit.STATE_PATH, slug=slug)
    except (gh.GhError, state_commit.StateError) as e:
        if errors is not None:
            errors.append("control/state.json could not be read (%s); scanning the last %d hours"
                          % (e.__class__.__name__, FALLBACK_HOURS))
        return None, None
    try:
        data = json.loads(text) if text else {}
    except ValueError:
        data = {}
    mark = data.get("sweep") if isinstance(data, dict) else None
    if not isinstance(mark, dict):
        return None, None
    sha = str(mark.get("main_sha") or "")
    at = ladder.parse_time(mark.get("scanned_at"))
    if not _SHA.match(sha) or at is None or not resolve(repo, sha):
        if errors is not None:
            errors.append("the sweep watermark in control/state.json is not a commit of main; scanning the "
                          "last %d hours" % FALLBACK_HOURS)
        return None, None
    if sha != main_sha and git(repo, ["merge-base", "--is-ancestor", sha, main_sha], check=False).returncode != 0:
        if errors is not None:
            errors.append("the sweep watermark is not an ancestor of main; scanning the last %d hours"
                          % FALLBACK_HOURS)
        return None, None
    return sha, at


# ---------------------------------------------------------------- injection

def _file_entry(source, pr, head_ref, commit, path, kind, hits, agents):
    hits = sorted(set(hits), key=lambda h: (h[1], h[0]))
    return {"source": source, "pr": pr, "head_ref": head_ref, "commit": commit, "file": path, "kind": kind,
            "hits": [{"line": n, "pattern": pid} for pid, n in hits[:MAX_HITS_PER_FILE]],
            "more_hits": max(0, len(hits) - MAX_HITS_PER_FILE), "agents": agents, "bundle": None}


def _untrusted_text(repo, sha, path):
    size = blob_size(repo, sha, path)
    if size is None or size > MAX_UNTRUSTED_BYTES:
        return None
    data = show(repo, sha, path)
    if data is None or b"\x00" in data[:8000]:
        return None
    return data.decode("utf-8", "replace")


def scan_main(repo, main_sha, since, root=None, errors=None, base=None):
    """Injection entries for inputs/untrusted/ files and memory/ diffs merged after `base` (the
    watermark commit), else since `since`."""
    if base is None:
        base = first_parent_base(repo, main_sha, since)
    if base == main_sha:
        return []
    out = []
    for status, path in changed(repo, base, main_sha, ["inputs/untrusted", "memory"]):
        if status not in ("A", "M", "T"):
            continue
        if path.startswith("inputs/untrusted/"):
            if path.endswith(".flag"):
                continue
            text = _untrusted_text(repo, main_sha, path)
            if text is None:
                if errors is not None:
                    errors.append("main: %s is binary or too large to scan" % path)
                continue
            hits = injection.scan_untrusted_file(text)
            kind = "untrusted"
        elif path.startswith("memory/"):
            rng = [base or EMPTY_TREE, main_sha]
            diff = git(repo, ["diff", "--no-ext-diff", "--no-textconv", "-U0"] + rng + ["--", path]).stdout
            hits = injection.scan_added_lines(diff.decode("utf-8", "replace"), bash_policy.DOER_SCRIPTS)
            kind = "memory"
        else:
            continue
        if not hits:
            continue
        rev = ("%s..%s" % (base, main_sha)) if base else main_sha
        log = git(repo, ["log", "--first-parent", "--format=%H", rev, "--", path]).stdout.decode("utf-8")
        agents = set()
        for commit in log.split():
            agents.update(_commit_agents(repo, commit, root))
        out.append(_file_entry("main", None, "main", main_sha, path, kind, hits, sorted(agents)))
    return out


def scan_pr_heads(repo, main_sha, prs, since, root=None, errors=None):
    """Injection entries for inputs/untrusted/ files on open claude/ pull request heads whose
    last commit touching the file is from `since` on. prs: [{"pr", "sha", "head_ref"}] with
    the heads already fetched."""
    out = []
    since_epoch = since.timestamp()
    for pr in prs:
        number = pr["pr"]
        sha = pr["sha"]
        try:
            files = changed(repo, main_sha, sha, ["inputs/untrusted"], three_dot=True)
        except ScanError:
            if errors is not None:
                errors.append("pull request %d: its head could not be compared with main" % number)
            continue
        agents = None
        for status, path in files:
            if status not in ("A", "M", "T") or path.endswith(".flag"):
                continue
            p = git(repo, ["log", "-1", "--format=%ct", sha, "--", path], check=False)
            try:
                when = int(p.stdout.decode("utf-8").strip() or "0")
            except ValueError:
                when = 0
            if when < since_epoch:
                continue
            text = _untrusted_text(repo, sha, path)
            if text is None:
                if errors is not None:
                    errors.append("pull request %d: %s is binary or too large to scan" % (number, path))
                continue
            hits = injection.scan_untrusted_file(text)
            if not hits:
                continue
            if agents is None:
                agents = card_agents(repo, main_sha, sha, root=root)
            out.append(_file_entry("pr", number, pr["head_ref"], sha, path, "untrusted", hits, agents))
    return out


# ---------------------------------------------------------------- T0 sample

def t0_population(repo, main_sha, branches, today, root=None, errors=None):
    """[{branch, path, commit, agents}] for files changed on claude/t0/<date> branches dated in
    the last T0_DAYS days (today included). branches: {branch name: commit}."""
    first = today - datetime.timedelta(days=T0_DAYS - 1)
    items = []
    for name in sorted(branches):
        m = _T0_BRANCH.match(name)
        d = ladder.parse_date(m.group(1)) if m else None
        if d is None or d < first or d > today:
            continue
        sha = branches[name]
        try:
            agents = card_agents(repo, main_sha, sha, root=root)
            files = changed(repo, main_sha, sha, three_dot=True)
        except ScanError:
            if errors is not None:
                errors.append("%s could not be compared with main" % name)
            continue
        for status, path in files:
            if status not in ("A", "M", "T"):
                continue
            if path.startswith("ledger/audit/") or re.match(r"^cards/[^/]+\.failed\Z", path):
                continue
            items.append({"branch": name, "path": path, "commit": sha, "agents": agents})
    return items


def _sample_key(item):
    return hashlib.sha256(("%s\n%s" % (item["branch"], item["path"])).encode("utf-8")).hexdigest()


def t0_sample(population):
    """The first ceil(10 percent) of the population ordered by sha256 of "<branch>\\n<path>"."""
    if not population:
        return []
    n = (len(population) + 9) // 10
    return sorted(population, key=_sample_key)[:n]


# ---------------------------------------------------------------- scope audit

def scope_prs(repo, main_sha, prs):
    """Numbers of the open claude/ pull requests (heads fetched) that change a file the scope
    audit reads (scope_audit.WATCHED_PATHS)."""
    out = []
    for o in prs or []:
        if not o.get("claude") or not o.get("sha"):
            continue
        try:
            if changed(repo, main_sha, o["sha"], scope_audit.WATCHED_PATHS, three_dot=True):
                out.append(o["pr"])
        except ScanError:
            continue
    return sorted(out)


def _append_step_summary(text):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text)
    except OSError:
        pass


def run_scope_audit(repo, main_sha, today, out_dir, mode="auto", force=False, slug=None, prs=(), errors=None):
    """The monthly scope audit when it is due (see (e) above). Returns the summary that goes into
    scan.json as scope_audit: due, ran, forced, reason, month, week, and when it ran complete,
    counts, findings, scope_prs, file and summary."""
    from control import state_commit
    errors = errors if errors is not None else []
    month = scope_audit.month_of(today)
    if mode == "no":
        return {"due": False, "ran": False, "forced": False, "reason": "not asked (--scope-audit no)",
                "month": month, "week": None}
    forced = mode == "yes" or bool(force)
    reader = scope_audit.GitReader(repo, main_sha)
    g = scope_audit.gate(reader.read(scope_audit.ENABLE_LIST_PATH), today, forced)
    summary = {"due": g["due"], "ran": False, "forced": forced, "reason": g["reason"], "month": month,
               "week": g["week"]}
    if not g["due"]:
        return summary
    if not forced:
        try:
            ledger_text, _sha = state_commit.read(state_commit.LEDGERS["controls"], slug=slug)
        except (gh.GhError, state_commit.StateError):
            ledger_text = None
            summary["reason"] += "; the controls ledger could not be read, so the audit runs"
        if ledger_text is not None and scope_audit.month_done(ledger_text, month):
            summary.update(due=False, reason="the scope audit for %s is already in control/ledger/controls.md"
                           % month)
            return summary
    try:
        trust_text, _sha = state_commit.read(state_commit.TRUST_PATH, slug=slug)
    except (gh.GhError, state_commit.StateError):
        trust_text = None
    try:
        result = scope_audit.audit(reader, trust_text, today, g["week"], os.environ.get("ANALYTICS_VENDOR"))
    except scope_audit.AuditError as e:
        errors.append("scope audit: %s; nothing is recorded for %s" % (e, month))
        summary["complete"] = False
        return summary
    except Exception as e:  # noqa: BLE001 - a fault in the audit must not stop the daily sweep
        errors.append("scope audit failed (%s); nothing is recorded for %s" % (e.__class__.__name__, month))
        summary["complete"] = False
        return summary
    result["scope_prs"] = scope_prs(repo, main_sha, prs)
    result["scope_bundles"] = []
    if result["complete"] and result["findings"] and result["scope_prs"]:
        result["scope_bundles"] = _scope_bundles(repo, main_sha, out_dir, prs, result["scope_prs"], errors)
    md = scope_audit.markdown(result)
    os.makedirs(out_dir, exist_ok=True)
    _write_json(os.path.join(out_dir, "scope-audit.json"), result)
    with open(os.path.join(out_dir, "scope-audit.md"), "w", encoding="utf-8") as f:
        f.write(md)
    _append_step_summary(md)
    for e in result["errors"]:
        errors.append("scope audit: %s; nothing is recorded for %s" % (e, month))
    summary.update(ran=True, complete=result["complete"], counts=result["counts"], findings=result["findings"],
                   scope_prs=result["scope_prs"], scope_bundles=result["scope_bundles"], file="scope-audit.json",
                   summary="scope-audit.md")
    return summary


def _scope_bundles(repo, main_sha, out_dir, prs, numbers, errors):
    """A scripts/control/bundle.py bundle under <out>/scope/<pr>/ for each pull request in numbers,
    so the reviewer reads the change it says fixes a finding or leaves it open. Returns
    [{pr, head_ref, head_sha, bundle}] for the bundles written."""
    by_number = dict((o["pr"], o) for o in prs or [] if o.get("sha"))
    out = []
    for n in numbers:
        o = by_number.get(n)
        if not o:
            continue
        d = os.path.join(out_dir, "scope", str(n))
        meta = {"number": n, "head_ref": o.get("head_ref"), "base_ref": "main", "labels": o.get("labels") or []}
        try:
            bundle_mod.build(main_sha, o["sha"], d, repo=repo, pr=meta)
        except bundle_mod.BundleError as e:
            errors.append("pull request %d: the scope audit bundle failed (%s)" % (n, e))
            continue
        out.append({"pr": n, "head_ref": o.get("head_ref"), "head_sha": o["sha"], "bundle": "scope/%d" % n})
    return out


# ---------------------------------------------------------------- outputs

def _prepare_dir(path):
    if os.path.islink(path):
        raise ScanError("%s is a symlink" % path)
    if os.path.isdir(path):
        shutil.rmtree(path)
    os.makedirs(path)


def _write_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False, sort_keys=False)
        f.write("\n")


def _bundle_files(repo, out_dir, items, path_key, commit_key):
    """Write <n>.txt for each item (text at most 200 KB, or 3 MB for inputs/untrusted/) and a
    manifest. Sets item["bundle"] to the relative name when copied."""
    _prepare_dir(out_dir)
    manifest = {"version": 1, "files": {}}
    for n, item in enumerate(items, 1):
        path, sha = item[path_key], item[commit_key]
        entry = {"path": path, "commit": sha, "size": blob_size(repo, sha, path), "copied": False,
                 "reason": None, "bundle": None}
        for k in ("branch", "source", "pr", "agents"):
            if k in item:
                entry[k] = item[k]
        limit = MAX_UNTRUSTED_BYTES if path.startswith("inputs/untrusted/") else MAX_TEXT_BYTES
        data = None
        if entry["size"] is None:
            entry["reason"] = "unreadable"
        elif entry["size"] > limit:
            entry["reason"] = "too-large"
        else:
            data = show(repo, sha, path)
            if data is None:
                entry["reason"] = "unreadable"
            elif not _is_text(data):
                entry["reason"] = "binary"
        if entry["reason"] is None:
            name = "%d.txt" % n
            with open(os.path.join(out_dir, name), "wb") as f:
                f.write(data)
            entry["copied"] = True
            entry["bundle"] = name
        item["bundle"] = (os.path.basename(out_dir) + "/" + entry["bundle"]) if entry["bundle"] else None
        manifest["files"][str(n)] = entry
    _write_json(os.path.join(out_dir, "manifest.json"), manifest)
    return manifest


def scan(repo=".", out_dir=".mkt/sweep", main_ref="HEAD", now=None, hours=FALLBACK_HOURS, t0="auto",
         remote="origin", owner=None, bot_login=None, slug=None, root=None, env=None, audit="auto"):
    """Run the whole scan and write the outputs. Returns the scan dict. bot_login (MKT_BOT_LOGIN)
    is required: anything but a GitHub login raises ScanError before any read."""
    if not switch.valid_login(bot_login):
        raise ScanError("%s is not set or not a GitHub login; it has no default" % switch.BOT_VARIABLE)
    env = os.environ if env is None else env
    root = root or REPO_ROOT
    repo = os.path.abspath(repo)
    now = now or datetime.datetime.now(datetime.timezone.utc)
    today = now.astimezone(runclock.zone(env)).date()
    errors = []
    incomplete = []   # a part that could not be scanned: the watermark must not move past it
    main_sha = resolve(repo, main_ref)
    if not main_sha:
        raise ScanError("the main checkout has no commit at %s" % main_ref)

    # The window: from the last applied sweep (control/state.json `sweep`), else the last
    # `hours` hours. A late or failed sweep therefore leaves nothing unscanned.
    mark_errors = []
    base, scanned_at = read_watermark(repo, main_sha, slug, mark_errors)
    errors.extend(mark_errors)
    if base is not None:
        since = scanned_at
        source = "state"
    else:
        since = now - datetime.timedelta(hours=hours)
        source = "fallback"
    pr_since = since - datetime.timedelta(hours=PR_OVERLAP_HOURS)

    prs = [p for p in (github.list_prs("open", base="main", slug=slug) or []) if isinstance(p, dict)]
    open_prs = []
    for p in prs:
        if not isinstance(p.get("number"), int):
            continue
        head = p.get("head") or {}
        open_prs.append({"pr": p["number"], "head_ref": _ref(head.get("ref")),
                         "sha": head.get("sha") if _SHA.match(str(head.get("sha") or "")) else None,
                         "labels": pr_labels(p), "claude": str(head.get("ref") or "").startswith("claude/")})

    try:
        closed = [p for p in closed_prs_since(pr_since, slug) if isinstance(p, dict)
                  and (ladder.parse_time(p.get("closed_at") or p.get("merged_at")) or now) >= pr_since]
    except gh.GhError as e:
        errors.append("closed pull requests could not be read (%s)" % e.status)
        incomplete.append("closed pull requests")
        closed = []
    stale, misses = stale_and_sla(prs, now, owner, bot_login, slug, errors, closed)

    # Fetch the heads the scan reads: claude/ pull requests and integrity pull requests.
    wanted = [o for o in open_prs if o["sha"] and (o["claude"] or "integrity" in o["labels"])]
    fetched = []
    for o in wanted:
        if resolve(repo, o["sha"]) or (fetch(repo, remote, ["+refs/pull/%d/head:refs/sweep/pr/%d" % (o["pr"], o["pr"])])
                                       and resolve(repo, o["sha"])):
            fetched.append(o)
        else:
            errors.append("pull request %d: its head could not be fetched" % o["pr"])
            incomplete.append("pull request %d" % o["pr"])

    hits = scan_main(repo, main_sha, since, root, errors, base=base)
    n_errors = len(errors)
    hits += scan_pr_heads(repo, main_sha, [o for o in fetched if o["claude"]], pr_since, root, errors)
    incomplete += [e for e in errors[n_errors:] if "could not be compared" in e]

    force = str(env.get("FORCE_T0_SAMPLE") or "").strip().lower() in ("true", "1", "yes")
    friday = today.weekday() == 4
    draw = t0 == "yes" or (t0 == "auto" and (friday or force))
    population, sample = [], []
    if draw:
        if not fetch(repo, remote, ["+refs/heads/claude/t0/*:refs/sweep/t0/*"]):
            errors.append("the claude/t0/ branches could not be fetched")
        refs = git(repo, ["for-each-ref", "--format=%(refname) %(objectname)", "refs/sweep/t0/"]).stdout
        branches = {}
        for line in refs.decode("utf-8").splitlines():
            name, _, sha = line.partition(" ")
            branches["claude/t0/" + name[len("refs/sweep/t0/"):]] = sha.strip()
        population = t0_population(repo, main_sha, branches, today, root, errors)
        sample = t0_sample(population)

    # The monthly scope audit (e): main's files at main_sha, trust and the ledger from control-state.
    force_audit = str(env.get("FORCE_SCOPE_AUDIT") or "").strip().lower() in ("true", "1", "yes")
    os.makedirs(out_dir, exist_ok=True)
    for name in ("scope-audit.json", "scope-audit.md"):
        if os.path.isfile(os.path.join(out_dir, name)):
            os.remove(os.path.join(out_dir, name))
    _prepare_dir(os.path.join(out_dir, "scope"))
    audit_summary = run_scope_audit(repo, main_sha, today, out_dir, audit, force_audit, slug, fetched, errors)

    integrity = [o for o in fetched if "integrity" in o["labels"]][:MAX_INTEGRITY_PRS]
    skipped_integrity = max(0, len([o for o in fetched if "integrity" in o["labels"]]) - MAX_INTEGRITY_PRS)

    os.makedirs(out_dir, exist_ok=True)
    _bundle_files(repo, os.path.join(out_dir, "untrusted"), hits, "file", "commit")
    _bundle_files(repo, os.path.join(out_dir, "t0"), sample, "path", "commit")
    integ_dir = os.path.join(out_dir, "integrity")
    _prepare_dir(integ_dir)
    integrity_out = []
    for o in integrity:
        d = os.path.join(integ_dir, str(o["pr"]))
        meta = {"number": o["pr"], "head_ref": o["head_ref"], "base_ref": "main", "labels": o["labels"]}
        try:
            m = bundle_mod.build(main_sha, o["sha"], d, repo=repo, pr=meta)
            counts = m.get("counts", {})
        except bundle_mod.BundleError as e:
            errors.append("pull request %d: the integrity bundle failed (%s)" % (o["pr"], e))
            counts = {}
        integrity_out.append({"pr": o["pr"], "head_ref": o["head_ref"], "head_sha": o["sha"],
                              "bundle": "integrity/%d" % o["pr"],
                              "agents": card_agents(repo, main_sha, o["sha"], root=root), "counts": counts})

    stamp = now.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    data = {
        "version": 1,
        "now": stamp,
        "since": since.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window": {"source": source, "base": base,
                   "pr_since": pr_since.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")},
        # The apply job stores this as the next watermark once the run is applied in full; it is
        # null when a part could not be scanned, so the next sweep covers it again.
        "next_watermark": None if incomplete else {"main_sha": main_sha, "scanned_at": stamp},
        "incomplete": incomplete,
        "date": today.isoformat(),
        "friday": friday,
        "main_sha": main_sha,
        "open_prs": [{k: o[k] for k in ("pr", "head_ref", "labels", "claude")} for o in open_prs],
        "stale": stale,
        "sla_miss": misses,
        "injection": hits,
        "injection_hits": sum(len(h["hits"]) + h["more_hits"] for h in hits),
        "t0": {"drawn": draw, "population": len(population), "sample": sample},
        "integrity_prs": integrity_out,
        "integrity_skipped": skipped_integrity,
        "scope_audit": audit_summary,
        "errors": errors,
    }
    audit_findings = bool(audit_summary.get("ran") and audit_summary.get("complete") and audit_summary.get("findings")
                          and audit_summary.get("scope_prs"))
    data["needs_model"] = bool(hits or sample or integrity_out or audit_findings)
    write_outputs(out_dir, data)
    return data


def _audit_vars(summary):
    """The scope audit as the reviewer sees it (run.scope_audit in the prompt)."""
    s = summary or {}
    if not (s.get("ran") and s.get("complete")):
        return {"ran": False, "reason": s.get("reason") or "not run"}
    return {"ran": True, "month": s.get("month"), "week": s.get("week"), "counts": s.get("counts"),
            "findings": s.get("findings") or [], "scope_prs": s.get("scope_prs") or [],
            "scope_bundles": s.get("scope_bundles") or [],
            "result_file": ".mkt/sweep/scope-audit.json", "summary_file": ".mkt/sweep/scope-audit.md"}


def prompt_vars(data):
    """The values for .github/control/prompts/sweep.md."""
    return {
        "run": {"date": data["date"], "now": data["now"], "since": data["since"], "friday": data["friday"],
                "main_sha": data["main_sha"], "data_dir": ".mkt/sweep",
                "verdict_file": ".mkt/control/sweep.json",
                "golden_examples": ".mkt/control-memory/14-scorecards-trust-golden.md",
                "scope_audit": _audit_vars(data.get("scope_audit"))},
        "injection_hits": data["injection"],
        "t0_sample": {"population": data["t0"]["population"], "drawn": data["t0"]["drawn"],
                      "sample": data["t0"]["sample"]},
        "integrity_prs": data["integrity_prs"],
        "open_prs": data["open_prs"],
    }


def write_outputs(out_dir, data):
    _write_json(os.path.join(out_dir, "scan.json"), data)
    _write_json(os.path.join(out_dir, "vars.json"), prompt_vars(data))
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write("needs_model=%s\n" % ("true" if data["needs_model"] else "false"))
            f.write("injection_files=%d\n" % len(data["injection"]))
            f.write("t0_sample=%d\n" % len(data["t0"]["sample"]))
            f.write("integrity_prs=%d\n" % len(data["integrity_prs"]))


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="sweep_scan.py", description="The no-model scan of control-sweep.")
    ap.add_argument("--out", default=".mkt/sweep")
    ap.add_argument("--repo-dir", default=".")
    ap.add_argument("--main-ref", default="HEAD")
    ap.add_argument("--now", help="ISO time (tests); default the current UTC time")
    ap.add_argument("--hours", type=int, default=FALLBACK_HOURS,
                    help="fallback window in hours when there is no watermark (default %d)" % FALLBACK_HOURS)
    ap.add_argument("--t0", choices=("auto", "yes", "no"), default="auto")
    ap.add_argument("--scope-audit", choices=("auto", "yes", "no"), default="auto",
                    help="the monthly scope audit: auto (first sweep of the month from week 7), yes, no")
    ap.add_argument("--remote", default="origin")
    ap.add_argument("--repo", default=None, help="owner/repo (default GITHUB_REPOSITORY)")
    args = ap.parse_args(argv)
    now = None
    if args.now:
        now = ladder.parse_time(args.now)
        if now is None:
            sys.stderr.write("sweep_scan.py: --now is not an ISO time\n")
            return 2
    owner = (os.environ.get("MKT_OWNER_LOGIN") or "").strip() or None
    try:
        bot_login = switch.require_login(switch.BOT_VARIABLE)
    except switch.LoginError as e:
        sys.stderr.write("sweep_scan.py: error: %s\n" % e)
        return 2
    try:
        data = scan(args.repo_dir, args.out, args.main_ref, now, args.hours, args.t0, args.remote, owner,
                    bot_login, args.repo, audit=args.scope_audit)
    except (ScanError, gh.GhError, github.Refused, runclock.ZoneError, OSError) as e:
        sys.stderr.write("sweep_scan.py: error: %s\n" % e)
        return 2
    sys.stdout.write("sweep scan: %d stale, %d owner SLA misses, %d files with injection hits, "
                     "%d T0 files sampled of %d, %d integrity pull requests, needs_model=%s, %d errors\n"
                     % (len(data["stale"]), len(data["sla_miss"]), len(data["injection"]),
                        len(data["t0"]["sample"]), data["t0"]["population"], len(data["integrity_prs"]),
                        "true" if data["needs_model"] else "false", len(data["errors"])))
    sa = data.get("scope_audit") or {}
    if sa.get("ran"):
        sys.stdout.write("scope audit %s: %d block, %d warn%s\n" % (
            sa.get("month"), (sa.get("counts") or {}).get("block", 0), (sa.get("counts") or {}).get("warn", 0),
            "" if sa.get("complete") else ", incomplete"))
    else:
        sys.stdout.write("scope audit: not run (%s)\n" % sa.get("reason", ""))
    for e in data["errors"]:
        sys.stderr.write("sweep_scan.py: warning: %s\n" % e)
    return 0


if __name__ == "__main__":
    sys.exit(main())
