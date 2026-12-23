#!/usr/bin/env python3
"""Merge your own pull request past the review rule, only when every check is green. Owner tool.

    scripts/owner_merge.sh <pr-number> [--method merge|squash|rebase] [--repo owner/name] [--dry-run]
        [--agent-prefix PREFIX]

Why. The `main` ruleset gives you a bypass in "For pull requests only" mode, because an author
cannot approve their own pull request. A bypass merge skips every rule, required checks
included, so the owner rule is: bypass only after every required check is green, and never on
a machine-account pull request (approve that one instead). On a personal repository GitHub's merge box
may not offer the bypass at all (COMPAT.md row D69); a REST merge by you works. This tool is
that REST merge, with the owner rule enforced.

What it checks, with `gh api` only (never a `gh pr` command, never GraphQL):

1. You: `GET user` (the login gh is signed in as).
2. The pull request (`GET repos/<r>/pulls/<n>`): open, not a draft, its base the default branch
   (`GET repos/<r>`), its author you (logins compared case-insensitively), its head in this
   repository (not a fork). A pull request by anyone else is refused: a machine-account pull
   request is approved and merged normally.
2a. Flow C of the build plan (milestone M1): the head branch is not an agent branch, and every
   commit is yours.
   - Agent branch: the branch prefix of each pack file on the default branch of the target
     repository (`GET repos/<r>/contents/pack.json` and `.../eng/pack.json`, lib/pack.py
     PACK_FILES); with none, the marketing prefix `claude/` (pack.DEFAULTS), as the core does. So
     on the code repository, once the eng pack is installed, `eng/` is refused and your own
     `claude/` branches pass; on a marketing repository `claude/` is refused. A pack file that
     cannot be read or holds no valid prefix refuses. With no pack file, a `claude/` head is
     refused as an agent branch only on a marketing repository (it holds `design/spec.json`);
     on any other repository the agent prefix is unknown, so a `claude/` head refuses with a
     message that says so (a code repository before its pack install, whose own branches use
     `claude/`). `--agent-prefix PREFIX` names the prefix of such a repository instead.
   - Commits: `GET repos/<r>/compare/<default>...<head>` (paginated) lists the commits the merge
     adds. Each commit's author login and committer login must be yours; the committer
     `web-flow` (GitHub's own, for an edit or a merge on github.com) passes. A commit GitHub
     matched to no login (an address that is not on your account) refuses, and so does a list
     that is shorter than total_commits. Commit names can be faked: the real lock is the
     `agent-branches` ruleset (build plan 6.6); this rule catches mistakes and a stolen bot token.
3. The required checks: `GET repos/<r>/rules/branches/<default branch>` (paginated) gives the
   effective rules of the active rulesets; every `required_status_checks` context counts. With
   none, it refuses: there is nothing to hold the merge to.
4. The head commit's results: `GET repos/<r>/commits/<sha>/check-runs` (paginated, the latest
   run per name) and `GET repos/<r>/commits/<sha>/status` (paginated, the latest status per
   context). A required context is green when a check run of that name completed with
   `success`, or the commit status of that context is `success`. When the ruleset pins the
   context to an app (`integration_id`), a check run counts only from that app, and a commit
   status only when the newest status of that context (`GET repos/<r>/commits/<sha>/statuses`,
   any creator) is a success created by that app's bot: `github-actions[bot]` for GitHub Actions
   (id 15368); for any other app a `<slug>[bot]` creator whose app (`GET apps/<slug>`) has that
   id, such as the mkt-control App that posts its copy of `control/check` (control-check's
   app-copy job). A newer status by anyone else, or an app that cannot be read, refuses.
5. Nothing on the head commit may be failing or unfinished: a check run must be completed with
   `success`, `neutral` or `skipped` (so `failure`, `cancelled`, `timed_out`,
   `action_required`, `stale`, `startup_failure`, `queued`, `in_progress`, `waiting`, `pending`
   and `requested` all refuse), and a commit status must be `success` (`failure`, `error` and
   `pending` refuse). This holds for checks that are not required too.

Then it prints what it checked. With --dry-run it stops there. Otherwise it reads the pull
request again and refuses when the head moved since the checks were read, then merges with
`PUT repos/<r>/pulls/<n>/merge` and `{"merge_method": <method>, "sha": <head>}`, so GitHub
itself refuses (HTTP 409) a head that moves after that read. It prints the merge commit.

--repo defaults to GITHUB_REPOSITORY, else the origin remote of the current clone.

Refuses to run when ROLE, CLAUDE_CODE_REMOTE or GITHUB_ACTIONS is set (an owner tool). It is
not on the session script list (scripts/lib/bash_policy.py DOER_SCRIPTS).

Exit codes: 0 merged, or a dry run whose rules all hold; 1 refused, nothing merged (a rule
above, a moved head, GitHub's 409); 2 usage error, refused environment, or a gh or GitHub error
(a merge call that got no HTTP answer says so: look at the pull request before you run it again).
"""

import argparse
import base64
import json
import os
import re
import subprocess
import sys
from urllib.parse import quote

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from lib import pack as pack_lib  # noqa: E402
from lib import repo as repo_lib  # noqa: E402

__all__ = ["GhError", "Refused", "required_contexts", "evaluate", "app_slug", "pinned_app_bots", "agent_prefixes",
           "commit_problems", "main"]

PROG = "owner_merge"
METHODS = ("merge", "squash", "rebase")
ACTIONS_APP_ID = 15368
ACTIONS_BOT = "github-actions[bot]"
_APP_BOT = re.compile(r"^([A-Za-z0-9][A-Za-z0-9-]{0,38})\[bot\]\Z")
GOOD_CONCLUSIONS = ("success", "neutral", "skipped")
TIMEOUT = 60
# Flow C: GitHub's committer login for a commit made on github.com (an edit, a merge of the base).
WEB_FLOW = "web-flow"
_PREFIX = re.compile(r"^[a-z][a-z0-9-]{0,19}/\Z")

_SLUG = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z")
_SHA = re.compile(r"^[0-9a-f]{40}\Z")
_STATUS = re.compile(r"\(HTTP (\d{3})\)")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


class GhError(Exception):
    """A gh api call failed. status is the HTTP status (int) or None."""

    def __init__(self, status, method, path, message):
        Exception.__init__(self, "gh api %s %s failed: %s%s" % (
            method, path.split("?")[0], ("HTTP %d" % status) if status else "no HTTP status",
            (": " + message) if message else ""))
        self.status = status
        self.uncertain = False


class Refused(Exception):
    """A rule does not hold; nothing is merged."""

    def __init__(self, reasons):
        Exception.__init__(self, "; ".join(reasons))
        self.reasons = list(reasons)


def clean(text, n=100):
    """One printable line of at most n characters (titles and names come from GitHub)."""
    s = " ".join(_CONTROL.sub(" ", str(text if text is not None else "")).split())
    return s if len(s) <= n else s[: n - 3] + "..."


# --------------------------------------------------------------------------- gh

def _parse_values(text):
    """Every JSON value in text (gh --paginate prints one per page)."""
    dec = json.JSONDecoder()
    values, i, n = [], 0, len(text)
    while True:
        while i < n and text[i] in " \t\r\n":
            i += 1
        if i >= n:
            return values
        value, i = dec.raw_decode(text, i)
        values.append(value)


def _message(stdout, stderr):
    try:
        values = _parse_values(stdout)
        if values and isinstance(values[-1], dict) and isinstance(values[-1].get("message"), str):
            return clean(values[-1]["message"], 200)
    except ValueError:
        pass
    for line in stderr.splitlines():
        if line.strip().startswith("gh: "):
            return clean(_STATUS.sub("", line.strip()[4:]), 200)
    return clean(stderr, 200)


def gh(path, method="GET", body=None, paginate=False):
    """Run `gh api` and return the parsed response (a list of page values with paginate)."""
    cmd = ["gh", "api", "--method", method, path,
           "-H", "Accept: application/vnd.github+json", "-H", "X-GitHub-Api-Version: 2022-11-28"]
    if paginate:
        cmd.append("--paginate")
    data = b""
    if body is not None:
        cmd += ["--input", "-"]
        data = json.dumps(body).encode("utf-8")
    try:
        p = subprocess.run(cmd, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=TIMEOUT)
    except OSError:
        raise GhError(None, method, path, "gh is not installed or not on PATH")
    except subprocess.TimeoutExpired:
        raise GhError(None, method, path, "timed out after %d s" % TIMEOUT)
    out = p.stdout.decode("utf-8", "replace")
    err = p.stderr.decode("utf-8", "replace")
    if p.returncode != 0:
        m = _STATUS.search(err)
        raise GhError(int(m.group(1)) if m else None, method, path, _message(out, err))
    try:
        values = _parse_values(out)
    except ValueError:
        raise GhError(None, method, path, "the response is not JSON")
    if paginate:
        return values
    return values[0] if values else None


def _items(pages, key):
    """Join paginated pages: list pages, or object pages holding a list under key."""
    found = []
    for page in pages:
        if isinstance(page, list):
            found.extend(x for x in page if isinstance(x, dict))
        elif isinstance(page, dict) and isinstance(page.get(key), list):
            found.extend(x for x in page[key] if isinstance(x, dict))
    return found


# --------------------------------------------------------------------------- rules

def required_contexts(rules):
    """[(context, integration_id or None)] of every required_status_checks rule, in order, once."""
    found = []
    for rule in rules:
        if not isinstance(rule, dict) or rule.get("type") != "required_status_checks":
            continue
        params = rule.get("parameters") or {}
        for check in params.get("required_status_checks") or []:
            if not isinstance(check, dict) or not isinstance(check.get("context"), str):
                continue
            app = check.get("integration_id")
            key = (check["context"], app if isinstance(app, int) and not isinstance(app, bool) else None)
            if key not in found:
                found.append(key)
    return found


def _run_state(run):
    if run.get("status") != "completed":
        return str(run.get("status") or "unknown")
    return str(run.get("conclusion") or "unknown")


def _source(app_id):
    return "GitHub Actions" if app_id == ACTIONS_APP_ID else "app %s" % app_id


def app_slug(login):
    """The app slug of a bot login `<slug>[bot]`, or None for any other login."""
    m = _APP_BOT.match(login or "")
    return m.group(1) if m else None


def evaluate(required, runs, statuses, status_creators, app_bots=None):
    """(lines, problems) for the head commit.

    required: [(context, integration_id)]. runs: check runs. statuses: the combined status's
    statuses (latest per context). status_creators: {context: (state, creator login)} of the
    newest status per context from the statuses list, for contexts pinned to an app.
    app_bots: {app id: bot login} of the pinned apps other than GitHub Actions whose bot login
    was read from GitHub (GET apps/<slug> answered that id); a commit status pinned to such an
    app counts only when its newest status is a success created by that login.
    """
    app_bots = app_bots or {}
    lines, problems = [], []
    for run in runs:
        name = clean(run.get("name"), 60)
        state = _run_state(run)
        app = run.get("app") or {}
        lines.append("  %-4s %-28s check run, %s, from %s" % (
            "ok" if state in GOOD_CONCLUSIONS else "BAD", name, state, clean(app.get("slug") or app.get("id"), 40)))
        if state not in GOOD_CONCLUSIONS:
            problems.append("check run %s is %s" % (name, state))
    for st in statuses:
        name = clean(st.get("context"), 60)
        state = str(st.get("state") or "unknown")
        lines.append("  %-4s %-28s commit status, %s" % ("ok" if state == "success" else "BAD", name, state))
        if state != "success":
            problems.append("commit status %s is %s" % (name, state))
    for context, app_id in required:
        green = False
        for run in runs:
            if run.get("name") != context or _run_state(run) != "success":
                continue
            if app_id is None or (run.get("app") or {}).get("id") == app_id:
                green = True
        for st in statuses:
            if st.get("context") != context or st.get("state") != "success":
                continue
            if app_id is None:
                green = True
            elif app_id == ACTIONS_APP_ID and status_creators.get(context) == ("success", ACTIONS_BOT):
                green = True
            elif app_id != ACTIONS_APP_ID and app_bots.get(app_id):
                state, creator = status_creators.get(context) or (None, "")
                if state == "success" and creator.lower() == app_bots[app_id].lower():
                    green = True
        shown = clean(context, 60) + ("" if app_id is None else " (from %s)" % _source(app_id))
        if not green:
            problems.append("required check %s has no success on the head commit" % shown)
    return lines, problems


def pinned_app_bots(required, creators):
    """{app id: bot login} for each context pinned to an app other than GitHub Actions whose
    newest status was created by a `<slug>[bot]` login, when `GET apps/<slug>` answers that
    id. A creator that is not an app's bot, an app that cannot be read (HTTP 404: a private app
    your sign-in cannot see) or another id leaves the app out, so its status does not count."""
    found = {}
    for context, app_id in required:
        if app_id is None or app_id == ACTIONS_APP_ID or app_id in found:
            continue
        _state, creator = creators.get(context) or (None, "")
        slug = app_slug(creator)
        if not slug:
            continue
        try:
            app = gh("apps/%s" % quote(slug, safe="")) or {}
        except GhError as e:
            if e.status in (403, 404):
                continue
            raise
        if isinstance(app, dict) and app.get("id") == app_id and not isinstance(app.get("id"), bool):
            found[app_id] = creator
    return found


# --------------------------------------------------------------------------- main

def _pr_problems(pr, me, default_branch, slug=None):
    problems = []
    if pr.get("merged") or pr.get("merged_at"):
        problems.append("the pull request is already merged")
    elif pr.get("state") != "open":
        problems.append("the pull request is %s, not open" % clean(pr.get("state"), 20))
    if pr.get("draft"):
        problems.append("the pull request is a draft; mark it ready for review first")
    base = ((pr.get("base") or {}).get("ref")) or ""
    if base != default_branch:
        problems.append("its base is %s, not the default branch %s" % (clean(base, 60) or "unknown", default_branch))
    author = ((pr.get("user") or {}).get("login")) or ""
    if author.lower() != me.lower():
        problems.append("its author is %s, not you (%s): this tool merges only your own pull requests; "
                        "approve a machine-account pull request and merge it normally, never bypass it"
                        % (clean(author, 60) or "unknown", me))
    head = pr.get("head") or {}
    if slug and "repo" in head:
        full = ((head.get("repo") or {}).get("full_name")) or ""
        if full.lower() != slug.lower():
            problems.append("its head is in %s, not in %s: a pull request from a fork is refused"
                            % (clean(full, 80) or "a repository GitHub no longer names", slug))
    return problems


def agent_prefixes(files, fallback=None):
    """The agent branch prefixes of a repository. files: {pack file path: its text, or None when
    the default branch has no such file}. With no pack file, fallback (--agent-prefix) or the
    marketing prefix (pack.DEFAULTS), as the core reads a repository without one. Raises Refused
    for a pack file that is not JSON or holds no valid branch_prefix."""
    found = []
    for path in files:
        text = files[path]
        if text is None:
            continue
        try:
            data = json.loads(text)
        except ValueError:
            raise Refused(["%s on the default branch is not JSON: the agent branch prefix is unknown" % path])
        prefix = data.get("branch_prefix") if isinstance(data, dict) else None
        if not isinstance(prefix, str) or not _PREFIX.match(prefix):
            raise Refused(["%s on the default branch holds no valid branch_prefix: the agent branch prefix is "
                           "unknown" % path])
        if prefix not in found:
            found.append(prefix)
    return found or [fallback or pack_lib.DEFAULTS["branch_prefix"]]


def _commit_login(person):
    login = (person or {}).get("login") if isinstance(person, dict) else None
    return login if isinstance(login, str) else ""


def commit_problems(commits, me, total=None):
    """Flow C's commit rule: the problems with a list of commits (as the compare API lists them)
    for the owner login me. Each author login and committer login must be me; the committer
    web-flow passes. total: the commit count GitHub reported (a shorter list refuses)."""
    problems = []
    rows = [c for c in commits if isinstance(c, dict)]
    if total is not None and len(rows) < total:
        problems.append("GitHub listed %d of the %d commits, so not every commit could be checked" % (len(rows), total))
    if not rows:
        problems.append("the pull request adds no commit that GitHub listed")
    for c in rows:
        sha = str(c.get("sha") or "")
        short = sha[:7] if _SHA.match(sha) else "unknown"
        author = _commit_login(c.get("author"))
        committer = _commit_login(c.get("committer"))
        if author.lower() != me.lower():
            problems.append("commit %s has the author %s, not you (%s)" % (
                short, clean(author, 60) or "with no GitHub login (an address that is not on your account)", me))
        if committer.lower() != me.lower() and committer.lower() != WEB_FLOW:
            problems.append("commit %s has the committer %s, not you (%s) or GitHub's web-flow" % (
                short, clean(committer, 60) or "with no GitHub login", me))
    if problems:
        problems.append("this tool merges only pull requests whose every commit is yours; agent work is approved "
                        "and merged normally")
    return problems


def _pack_file(r, path, ref):
    """The text of a file on ref, or None when it does not exist (HTTP 404)."""
    try:
        data = gh("%s/contents/%s?ref=%s" % (r, path, quote(ref, safe=""))) or {}
    except GhError as e:
        if e.status == 404:
            return None
        raise
    if not isinstance(data, dict) or data.get("type") != "file" or data.get("encoding") != "base64":
        raise Refused(["%s on the default branch is not a file GitHub returned in base64" % path])
    try:
        return base64.b64decode(data.get("content") or "").decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        raise Refused(["%s on the default branch cannot be decoded" % path])


def _head(pr):
    sha = ((pr.get("head") or {}).get("sha")) or ""
    if not _SHA.match(sha):
        raise GhError(None, "GET", "pulls", "the pull request has no head commit sha")
    return sha


def run(args, out):
    slug = args.repo or repo_lib.repo_slug(os.getcwd())
    if not slug or not _SLUG.match(slug):
        sys.stderr.write("%s: cannot tell owner/repo; pass --repo owner/name\n" % PROG)
        return 2
    n = int(args.pr)
    r = "repos/" + slug

    me = ((gh("user") or {}).get("login")) or ""
    if not me:
        raise GhError(None, "GET", "user", "no login in the response")
    default_branch = ((gh(r) or {}).get("default_branch")) or ""
    if not default_branch:
        raise GhError(None, "GET", r, "no default_branch in the response")
    pr = gh("%s/pulls/%d" % (r, n)) or {}
    out("%s: %s pull request #%d: %s" % (PROG, slug, n, clean(pr.get("title"), 80)))
    problems = _pr_problems(pr, me, default_branch, slug)
    if problems:
        raise Refused(problems)
    sha = _head(pr)
    out("  open; base %s (the default branch); author %s (you); head %s" % (default_branch, me, sha))

    # Flow C: not an agent branch, and every commit yours.
    files = dict((p, _pack_file(r, p, default_branch)) for p in pack_lib.PACK_FILES)
    prefixes = agent_prefixes(files, getattr(args, "agent_prefix", None))
    ref = ((pr.get("head") or {}).get("ref")) or ""
    no_pack = all(text is None for text in files.values()) and not getattr(args, "agent_prefix", None)
    if no_pack and ref.startswith(pack_lib.DEFAULTS["branch_prefix"]) and \
            _pack_file(r, "design/spec.json", default_branch) is None:
        raise Refused(["the default branch holds no pack file (%s) and no design/spec.json, so this is not a "
                       "marketing repository and no pack is installed: the agent branch prefix is unknown, and the "
                       "head branch %s may be an agent's or yours. Install the pack first, or name the agent prefix "
                       "with --agent-prefix (for the code repository before its eng install: --agent-prefix eng/)"
                       % (", ".join(pack_lib.PACK_FILES), clean(ref, 80))])
    if not ref or any(ref.startswith(p) for p in prefixes):
        raise Refused(["its head branch %s is an agent branch (agent prefix %s on this repository): approve an agent "
                       "pull request and merge it normally; put your own work on a branch outside %s"
                       % (clean(ref, 80) or "unknown", ", ".join(prefixes), ", ".join(prefixes))])
    pages = gh("%s/compare/%s...%s?per_page=100" % (r, quote(default_branch, safe=""), sha), paginate=True) or []
    totals = [p.get("total_commits") for p in pages if isinstance(p, dict)]
    total = totals[0] if totals and isinstance(totals[0], int) and not isinstance(totals[0], bool) else None
    commits = _items(pages, "commits")
    problems = commit_problems(commits, me, total)
    if problems:
        raise Refused(problems)
    out("  head branch %s is outside the agent prefix %s; %d commit(s), each by you" % (
        clean(ref, 80), ", ".join(prefixes), len(commits)))

    rules = _items(gh("%s/rules/branches/%s?per_page=100" % (r, quote(default_branch, safe="/")), paginate=True),
                   "rules")
    required = required_contexts(rules)
    if not required:
        raise Refused(["the active rulesets on %s require no status check, so there is no check to hold the merge "
                       "to; add the required checks (runbooks/day0.md step 3) or merge in the merge box"
                       % default_branch])
    out("  required checks on %s: %s" % (default_branch, ", ".join(
        clean(c, 60) + ("" if a is None else " (from %s)" % _source(a)) for c, a in required)))

    runs = _items(gh("%s/commits/%s/check-runs?per_page=100" % (r, sha), paginate=True), "check_runs")
    statuses = _items(gh("%s/commits/%s/status?per_page=100" % (r, sha), paginate=True), "statuses")
    creators = {}
    pinned = set(c for c, a in required if a is not None)
    if any(st.get("context") in pinned for st in statuses):
        for st in _items(gh("%s/commits/%s/statuses?per_page=100" % (r, sha), paginate=True), "statuses"):
            context = st.get("context")
            if context in pinned and context not in creators:  # newest first
                creators[context] = (st.get("state"), ((st.get("creator") or {}).get("login")) or "")
    app_bots = pinned_app_bots(required, creators)
    lines, problems = evaluate(required, runs, statuses, creators, app_bots)
    out("  results on the head commit: %d check runs, %d commit statuses" % (len(runs), len(statuses)))
    for line in lines:
        out(line)
    if problems:
        raise Refused(problems)
    out("  every required check is green; nothing on the head commit is failing or pending")

    if args.dry_run:
        out("Dry run: not merged. To merge: scripts/owner_merge.sh %d --method %s --repo %s" % (n, args.method, slug))
        return 0

    again = gh("%s/pulls/%d" % (r, n)) or {}
    now = ((again.get("head") or {}).get("sha")) or ""
    if now != sha:
        raise Refused(["the head moved from %s to %s after the checks were read; run the tool again once the new "
                       "head's checks are green" % (sha, clean(now, 40) or "unknown")])
    if again.get("state") != "open" or again.get("merged"):
        raise Refused(["the pull request is no longer open"])

    out("Merging #%d with method %s at head %s" % (n, args.method, sha))
    try:
        result = gh("%s/pulls/%d/merge" % (r, n), method="PUT", body={"merge_method": args.method, "sha": sha}) or {}
    except GhError as e:
        if e.status == 409:
            raise Refused(["GitHub refused the merge because the head is no longer %s (HTTP 409); run the tool "
                           "again" % sha])
        if e.status is None:
            e.uncertain = True  # no HTTP answer: the merge may have happened
        raise
    merged_sha = result.get("sha") or ""
    if not result.get("merged") or not _SHA.match(merged_sha):
        raise GhError(None, "PUT", "pulls/%d/merge" % n, "GitHub did not report a merge: %s"
                      % clean(result.get("message"), 120))
    out("Merged #%d: %s" % (n, merged_sha))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="scripts/owner_merge.sh",
                                 description="Merge your own pull request into the default branch through the REST "
                                             "API, only when every check on its head is green (owner tool).")
    ap.add_argument("pr", help="the pull request number")
    ap.add_argument("--method", choices=METHODS, default="merge", help="the merge method (default merge)")
    ap.add_argument("--repo", default=None, help="owner/name (default: GITHUB_REPOSITORY, else the origin remote)")
    ap.add_argument("--dry-run", action="store_true", help="check everything, print it, and stop before the merge")
    ap.add_argument("--agent-prefix", default=None,
                    help="the agent branch prefix of a repository with no pack file and no design/spec.json, such as "
                         "eng/ (a pack file on the default branch wins)")
    args = ap.parse_args(argv)

    env = os.environ
    if env.get("ROLE") or env.get("CLAUDE_CODE_REMOTE") or env.get("GITHUB_ACTIONS"):
        sys.stderr.write("%s: owner tool: refuses to run when ROLE, CLAUDE_CODE_REMOTE or GITHUB_ACTIONS is set\n"
                         % PROG)
        return 2
    if not re.match(r"^[1-9][0-9]{0,9}\Z", args.pr):
        sys.stderr.write("%s: the pull request number must be a positive integer\n" % PROG)
        return 2
    if args.repo is not None and not _SLUG.match(args.repo):
        sys.stderr.write("%s: --repo must be owner/name\n" % PROG)
        return 2
    if args.agent_prefix is not None and not _PREFIX.match(args.agent_prefix):
        sys.stderr.write("%s: --agent-prefix must be a branch prefix such as eng/\n" % PROG)
        return 2

    def out(line):
        sys.stdout.write(line + "\n")
        sys.stdout.flush()

    try:
        return run(args, out)
    except Refused as e:
        sys.stderr.write("%s: refused, nothing merged:\n" % PROG)
        for reason in e.reasons:
            sys.stderr.write("  - %s\n" % reason)
        return 1
    except GhError as e:
        if e.uncertain:
            sys.stderr.write("%s: %s; the merge call got no answer: open the pull request on GitHub to see whether "
                             "it merged before you run the tool again\n" % (PROG, e))
        else:
            sys.stderr.write("%s: %s; nothing merged\n" % (PROG, e))
        return 2


if __name__ == "__main__":
    sys.exit(main())
