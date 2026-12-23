#!/usr/bin/env python3
"""GitHub calls the control workflows' no-model jobs make (docs/CONTRACTS.md section 16).

Statuses, one marked comment per pull request, labels, closing pull requests, issues, the
lists the jobs read, and the scorecard pull request (branch from main, one file, labels).
Everything goes through control.gh (the gh CLI with GH_TOKEN), so the token is the job's:
GITHUB_TOKEN for statuses, comments, labels and closing; the mkt-control App token for the
scorecard pull request (a pull request opened with GITHUB_TOKEN starts no workflows).

Guards, so a bad input never reaches GitHub:

- labels: only the contract's labels (section 11);
- a status description is one line of at most 140 characters; one that fails the PII scan
  is replaced by a fixed text;
- comment, issue and pull request text that fails the PII scan is refused;
- upsert_comment edits only a comment that starts with the marker AND was written by the
  expected author (default github-actions[bot]), so a planted comment is never edited;
- open_pr_with_file writes only under OPEN_PR_PATHS, on a branch under control/.

Refused (exit 1 in the CLI) means nothing was sent. gh.GhError (exit 2) is a GitHub failure.

CLI (prints JSON):

    github.py post-status <sha> <state> <context> <description> [target_url]
    github.py upsert-comment <pr> <marker> <body-file> [--author LOGIN]
    github.py add-label <pr> <label>...
    github.py remove-label <pr> <label>...
    github.py close-pr <pr> <comment-file>          (an empty file closes without a comment)
    github.py open-pr-with-file --branch B --path P --file F --title T --body-file F2
                                [--label L]... [--base main] [--message M]
    github.py list-prs [--state open] [--base main]
    github.py pr <pr> | pr-files <pr> | pr-commits <pr> | pr-reviews <pr> | pr-comments <pr>
    github.py list-issues [--state open] [--label L]...
    github.py create-issue --title T --body-file F [--label L]... [--assignee LOGIN]...
    github.py statuses <sha>
    common option: --repo owner/repo (default GITHUB_REPOSITORY)
"""

import base64
import json
import os
import re
import sys
from urllib.parse import quote

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import gh  # noqa: E402
from lib import pii  # noqa: E402

__all__ = [
    "Refused", "LABELS", "STATUS_STATES", "MAX_DESCRIPTION", "OPEN_PR_PATHS", "DEFAULT_COMMENT_AUTHOR",
    "post_status", "list_statuses", "list_issue_comments", "upsert_comment", "add_labels",
    "remove_label", "close_pr", "get_pr", "list_prs", "list_pr_files", "list_pr_commits",
    "list_pr_reviews", "list_issues", "create_issue", "branch_sha", "create_branch", "get_file",
    "put_file", "find_open_pr", "open_pr", "open_pr_with_file",
]

# docs/CONTRACTS.md section 11.
LABELS = ("plan", "memory", "gate", "promotion", "overturned", "stale", "friday-batch", "page",
          "integrity", "T2", "T3", "duplicate")
STATUS_STATES = ("error", "failure", "pending", "success")
MAX_DESCRIPTION = 140
MAX_BODY = 60000
DEFAULT_COMMENT_AUTHOR = "github-actions[bot]"
# Paths open_pr_with_file may write. Extend by pull request when a new workflow needs one.
OPEN_PR_PATHS = ("ledger/scorecards/",)
PII_DESCRIPTION = "description withheld: it failed the PII scan"

_SHA = re.compile(r"^[0-9a-f]{40}\Z")
_CONTEXT = re.compile(r"^[a-z0-9][a-z0-9/_.-]{0,63}\Z")
_MARKER = re.compile(r"^<!-- [a-z0-9][a-z0-9-]{0,63} -->\Z")
_LOGIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}(\[bot\])?\Z")
_BRANCH = re.compile(r"^control/[a-z0-9][a-z0-9_.-]*(/[a-z0-9][a-z0-9_.-]*)*\Z")
_FILE = re.compile(r"^[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)*\Z")


class Refused(ValueError):
    """The input breaks a guard. Nothing was sent."""


def _one_line(text):
    return " ".join(str(text).split())


def _number(n):
    try:
        v = int(str(n).strip())
    except (TypeError, ValueError):
        raise Refused("a pull request or issue number must be a positive integer")
    if v <= 0:
        raise Refused("a pull request or issue number must be a positive integer")
    return v


def _clean_text(text, what, limit=MAX_BODY, ids=()):
    """ids: vendor ids the caller validated and names verbatim (pii.scan skips their whole occurrences)."""
    if not isinstance(text, str):
        raise Refused("%s must be text" % what)
    if len(text) > limit:
        raise Refused("%s is longer than %d characters" % (what, limit))
    if pii.scan(text, ids):
        raise Refused("%s fails the PII scan" % what)
    return text


def _labels(labels):
    out = []
    for name in labels:
        if name not in LABELS:
            raise Refused("not a contract label (docs/CONTRACTS.md section 11): %s"
                          % (name if re.match(r"^[A-Za-z0-9-]{1,40}\Z", str(name)) else "?"))
        if name not in out:
            out.append(name)
    return out


# ---------------------------------------------------------------- statuses

def post_status(sha, state, context, description, target_url=None, slug=None):
    """POST a commit status. The description becomes one line of at most 140 characters."""
    if not isinstance(sha, str) or not _SHA.match(sha):
        raise Refused("the commit must be a 40-character lowercase sha")
    if state not in STATUS_STATES:
        raise Refused("state must be one of %s" % ", ".join(STATUS_STATES))
    if not isinstance(context, str) or not _CONTEXT.match(context):
        raise Refused("the context must be a short lowercase name such as control/check")
    desc = _one_line(description or "")
    if pii.scan(desc):
        desc = PII_DESCRIPTION
    if len(desc) > MAX_DESCRIPTION:
        desc = desc[: MAX_DESCRIPTION - 3].rstrip() + "..."
    body = {"state": state, "context": context, "description": desc}
    if target_url:
        if not re.match(r"^https://[^\s]{1,500}\Z", str(target_url)):
            raise Refused("target_url must be an https URL")
        body["target_url"] = target_url
    return gh.post(gh.repo_path("statuses/" + sha, slug), body)


def list_statuses(ref, slug=None):
    """Every status of a commit, newest first."""
    return gh.get(gh.repo_path("commits/%s/statuses" % quote(str(ref), safe=""), slug),
                  params={"per_page": 100}, paginate=True)


# ---------------------------------------------------------------- comments

def list_issue_comments(number, slug=None):
    return gh.get(gh.repo_path("issues/%d/comments" % _number(number), slug),
                  params={"per_page": 100}, paginate=True)


def upsert_comment(number, marker, body, author=None, slug=None):
    """Create or edit the one comment that starts with marker and was written by author.

    Returns {"id", "action": "created" | "updated" | "unchanged", "url"}.
    """
    n = _number(number)
    if not isinstance(marker, str) or not _MARKER.match(marker):
        raise Refused("the marker must look like <!-- control-check -->")
    author = author or os.environ.get("MKT_COMMENT_AUTHOR") or DEFAULT_COMMENT_AUTHOR
    if not _LOGIN.match(author):
        raise Refused("the author must be a GitHub login")
    if not isinstance(body, str):
        raise Refused("the comment body must be text")
    if not body.lstrip().startswith(marker):
        body = marker + "\n" + body
    _clean_text(body, "the comment body")
    existing = None
    for c in list_issue_comments(n, slug) or []:
        if not isinstance(c, dict):
            continue
        login = ((c.get("user") or {}).get("login") or "")
        if login == author and str(c.get("body") or "").lstrip().startswith(marker):
            existing = c
            break
    if existing is None:
        made = gh.post(gh.repo_path("issues/%d/comments" % n, slug), {"body": body}) or {}
        return {"id": made.get("id"), "action": "created", "url": made.get("html_url")}
    if existing.get("body") == body:
        return {"id": existing.get("id"), "action": "unchanged", "url": existing.get("html_url")}
    cid = existing.get("id")
    if not isinstance(cid, int):
        raise Refused("the existing comment has no numeric id")
    made = gh.patch(gh.repo_path("issues/comments/%d" % cid, slug), {"body": body}) or {}
    return {"id": cid, "action": "updated", "url": made.get("html_url", existing.get("html_url"))}


# ---------------------------------------------------------------- labels and pull requests

def add_labels(number, labels, slug=None):
    """Add contract labels to an issue or pull request. Returns the labels now set."""
    names = _labels(labels)
    if not names:
        raise Refused("no label given")
    return gh.post(gh.repo_path("issues/%d/labels" % _number(number), slug), {"labels": names})


def remove_label(number, label, slug=None):
    """Remove one label. Returns False when the label was not set (404), True otherwise."""
    name = _labels([label])[0]
    try:
        gh.delete(gh.repo_path("issues/%d/labels/%s" % (_number(number), quote(name, safe="")), slug))
    except gh.GhError as e:
        if e.status == 404:
            return False
        raise
    return True


def close_pr(number, comment=None, slug=None):
    """Comment (when given), then close the pull request. Closing a closed one is a no-op."""
    n = _number(number)
    if comment:
        _clean_text(comment, "the closing comment")
        gh.post(gh.repo_path("issues/%d/comments" % n, slug), {"body": comment})
    return gh.patch(gh.repo_path("pulls/%d" % n, slug), {"state": "closed"})


def get_pr(number, slug=None):
    return gh.get(gh.repo_path("pulls/%d" % _number(number), slug))


def list_prs(state="open", base=None, head=None, slug=None):
    """Pull requests, every page. head is 'owner:branch'."""
    if state not in ("open", "closed", "all"):
        raise Refused("state must be open, closed or all")
    params = {"state": state, "per_page": 100, "base": base, "head": head}
    return gh.get(gh.repo_path("pulls", slug), params=params, paginate=True)


def list_pr_files(number, slug=None):
    return gh.get(gh.repo_path("pulls/%d/files" % _number(number), slug), params={"per_page": 100},
                  paginate=True)


def list_pr_commits(number, slug=None):
    return gh.get(gh.repo_path("pulls/%d/commits" % _number(number), slug), params={"per_page": 100},
                  paginate=True)


def list_pr_reviews(number, slug=None):
    return gh.get(gh.repo_path("pulls/%d/reviews" % _number(number), slug), params={"per_page": 100},
                  paginate=True)


# ---------------------------------------------------------------- issues

def list_issues(state="open", labels=(), since=None, include_prs=False, slug=None):
    """Issues with all the given labels. Pull requests are left out unless include_prs."""
    if state not in ("open", "closed", "all"):
        raise Refused("state must be open, closed or all")
    names = _labels(labels) if labels else []
    params = {"state": state, "per_page": 100, "labels": ",".join(names) or None, "since": since}
    items = gh.get(gh.repo_path("issues", slug), params=params, paginate=True) or []
    if include_prs:
        return items
    return [i for i in items if isinstance(i, dict) and "pull_request" not in i]


def create_issue(title, body, labels=(), assignees=(), slug=None, ids=()):
    """ids: vendor ids a control script validated and names verbatim, such as the campaign a page
    tells you to pause (a numeric id can pass the card number check); the PII scan skips them."""
    title = _one_line(title or "")
    if not title or len(title) > 200:
        raise Refused("an issue title is 1 to 200 characters")
    _clean_text(title, "the issue title", ids=ids)
    _clean_text(body or "", "the issue body", ids=ids)
    for a in assignees:
        if not _LOGIN.match(str(a)):
            raise Refused("an assignee must be a GitHub login")
    payload = {"title": title, "body": body or ""}
    if labels:
        payload["labels"] = _labels(labels)
    if assignees:
        payload["assignees"] = list(assignees)
    return gh.post(gh.repo_path("issues", slug), payload)


# ---------------------------------------------------------------- branch, file, pull request

def branch_sha(branch, slug=None):
    """The commit sha a branch points at, or None when the branch does not exist."""
    try:
        ref = gh.get(gh.repo_path("git/ref/heads/" + quote(branch, safe="/"), slug))
    except gh.GhError as e:
        if e.status == 404:
            return None
        raise
    return ((ref or {}).get("object") or {}).get("sha")


def create_branch(branch, from_branch="main", slug=None):
    """Create refs/heads/<branch> at the tip of from_branch. Returns {"created", "sha"}."""
    existing = branch_sha(branch, slug)
    if existing:
        return {"created": False, "sha": existing}
    base = branch_sha(from_branch, slug)
    if not base:
        raise Refused("the base branch does not exist")
    try:
        gh.post(gh.repo_path("git/refs", slug), {"ref": "refs/heads/" + branch, "sha": base})
    except gh.GhError as e:
        if e.status == 422 and "exist" in (e.message or "").lower():
            return {"created": False, "sha": branch_sha(branch, slug)}
        raise
    return {"created": True, "sha": base}


def get_file(path, ref, slug=None):
    """(text, blob_sha) of a file at a ref, or (None, None) when it does not exist."""
    try:
        data = gh.get(gh.repo_path("contents/" + quote(path, safe="/"), slug), params={"ref": ref})
    except gh.GhError as e:
        if e.status == 404:
            return None, None
        raise
    if not isinstance(data, dict) or data.get("type") != "file":
        raise Refused("the path is not a file")
    try:
        text = base64.b64decode(data.get("content") or "").decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        raise Refused("the file is not UTF-8 text")
    return text, data.get("sha")


def put_file(path, text, message, branch, sha=None, slug=None):
    """Create or replace one file on a branch through the contents API."""
    body = {"message": message, "branch": branch,
            "content": base64.b64encode(text.encode("utf-8")).decode("ascii")}
    if sha:
        body["sha"] = sha
    return gh.put(gh.repo_path("contents/" + quote(path, safe="/"), slug), body, retries=0)


def find_open_pr(branch, base=None, slug=None):
    """The open pull request whose head is this repository's branch, or None."""
    owner = gh.repo(slug).split("/")[0]
    prs = list_prs("open", base=base, head="%s:%s" % (owner, branch), slug=slug) or []
    for pr in prs:
        if isinstance(pr, dict) and ((pr.get("head") or {}).get("ref") == branch):
            return pr
    return None


def open_pr(head, base, title, body, draft=False, slug=None):
    return gh.post(gh.repo_path("pulls", slug),
                   {"title": title, "head": head, "base": base, "body": body, "draft": bool(draft)})


def open_pr_with_file(branch, path, text, title, body, labels=(), base="main", message=None, slug=None):
    """Branch from base, write one file, open (or reuse) the pull request, add labels.

    Idempotent: a rerun on the same branch updates the file only when it changed and
    reuses the open pull request. Returns {"number", "url", "created", "branch_created",
    "file_changed"}.
    """
    if not isinstance(branch, str) or not _BRANCH.match(branch) or ".." in branch:
        raise Refused("the branch must be under control/, lowercase")
    if not isinstance(path, str) or not _FILE.match(path) or ".." in path.split("/") \
            or not any(path.startswith(p) for p in OPEN_PR_PATHS):
        raise Refused("the file must be under %s" % ", ".join(OPEN_PR_PATHS))
    title = _one_line(title or "")
    if not title or len(title) > 200:
        raise Refused("a pull request title is 1 to 200 characters")
    _clean_text(title, "the title")
    _clean_text(body or "", "the pull request body")
    _clean_text(text, "the file")
    names = _labels(labels) if labels else []
    message = _one_line(message or ("Add " + path))[:200]
    b = create_branch(branch, base, slug)
    current, sha = get_file(path, branch, slug)
    changed = current != text
    if changed:
        put_file(path, text, message, branch, sha=sha, slug=slug)
    pr = find_open_pr(branch, base, slug)
    created = False
    if pr is None:
        pr = open_pr(branch, base, title, body or "", slug=slug) or {}
        created = True
    number = pr.get("number")
    if names and isinstance(number, int):
        add_labels(number, names, slug)
    return {"number": number, "url": pr.get("html_url"), "created": created,
            "branch_created": b["created"], "file_changed": changed}


# ---------------------------------------------------------------- CLI

def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="github.py", description="GitHub calls for the control workflows.")
    ap.add_argument("--repo", default=None, help="owner/repo (default: GITHUB_REPOSITORY)")
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("post-status")
    p.add_argument("sha")
    p.add_argument("state", choices=STATUS_STATES)
    p.add_argument("context")
    p.add_argument("description")
    p.add_argument("target_url", nargs="?")

    p = sub.add_parser("upsert-comment")
    p.add_argument("pr")
    p.add_argument("marker")
    p.add_argument("body_file")
    p.add_argument("--author")

    for name in ("add-label", "remove-label"):
        p = sub.add_parser(name)
        p.add_argument("pr")
        p.add_argument("labels", nargs="+")

    p = sub.add_parser("close-pr")
    p.add_argument("pr")
    p.add_argument("comment_file")

    p = sub.add_parser("open-pr-with-file")
    p.add_argument("--branch", required=True)
    p.add_argument("--path", required=True)
    p.add_argument("--file", required=True)
    p.add_argument("--title", required=True)
    p.add_argument("--body-file", required=True)
    p.add_argument("--label", action="append", default=[])
    p.add_argument("--base", default="main")
    p.add_argument("--message")

    p = sub.add_parser("list-prs")
    p.add_argument("--state", default="open")
    p.add_argument("--base")
    for name in ("pr", "pr-files", "pr-commits", "pr-reviews", "pr-comments"):
        p = sub.add_parser(name)
        p.add_argument("pr")

    p = sub.add_parser("list-issues")
    p.add_argument("--state", default="open")
    p.add_argument("--label", action="append", default=[])

    p = sub.add_parser("create-issue")
    p.add_argument("--title", required=True)
    p.add_argument("--body-file", required=True)
    p.add_argument("--label", action="append", default=[])
    p.add_argument("--assignee", action="append", default=[])

    p = sub.add_parser("statuses")
    p.add_argument("sha")

    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help(sys.stderr)
        return 2
    r = args.repo
    try:
        c = args.cmd
        if c == "post-status":
            out = post_status(args.sha, args.state, args.context, args.description, args.target_url, r)
        elif c == "upsert-comment":
            out = upsert_comment(args.pr, args.marker, _read(args.body_file), args.author, r)
        elif c == "add-label":
            out = add_labels(args.pr, args.labels, r)
        elif c == "remove-label":
            out = {label: remove_label(args.pr, label, r) for label in args.labels}
        elif c == "close-pr":
            out = close_pr(args.pr, _read(args.comment_file).strip() or None, r)
        elif c == "open-pr-with-file":
            out = open_pr_with_file(args.branch, args.path, _read(args.file), args.title,
                                    _read(args.body_file), args.label, args.base, args.message, r)
        elif c == "list-prs":
            out = list_prs(args.state, args.base, slug=r)
        elif c == "pr":
            out = get_pr(args.pr, r)
        elif c == "pr-files":
            out = list_pr_files(args.pr, r)
        elif c == "pr-commits":
            out = list_pr_commits(args.pr, r)
        elif c == "pr-reviews":
            out = list_pr_reviews(args.pr, r)
        elif c == "pr-comments":
            out = list_issue_comments(args.pr, r)
        elif c == "list-issues":
            out = list_issues(args.state, args.label, slug=r)
        elif c == "create-issue":
            out = create_issue(args.title, _read(args.body_file), args.label, args.assignee, r)
        else:
            out = list_statuses(args.sha, r)
    except Refused as e:
        sys.stderr.write("github.py: refused: %s\n" % e)
        return 1
    except gh.GhError as e:
        sys.stderr.write("github.py: %s\n" % e)
        return 2
    except (OSError, UnicodeDecodeError) as e:
        sys.stderr.write("github.py: cannot read an input file (%s)\n" % e.__class__.__name__)
        return 2
    sys.stdout.write(json.dumps(out, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
