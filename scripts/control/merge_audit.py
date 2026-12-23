#!/usr/bin/env python3
"""The merge audit: a tripwire for a merge the owner rule forbids (docs/CONTRACTS.md sections 11,
16.1 and 16.2; COMPAT.md rows D70 and D71).

The owner rule: agents propose; only you approve and merge. A machine-account pull request merges
only after your submitted approving review, you never tick the bypass box on one, and the machine
account never reviews or merges anything. The ruleset cannot hold either back: GitHub's merge box
offers the bypass on a machine-account pull request (row D70: one was merged that way with no
review; a bypass merge skips the review rule and every required check), and on a pull request
you authored you are the only code owner, so GitHub counts the machine account's approval as the
required review (row D71: one was approved and merged by the machine account). This audit tells
you afterwards.

The workflow `merge-audit` runs it when a pull request into main closes merged
(pull_request_target, closed; the file and this script come from main). With gh api and
GITHUB_TOKEN it reads the pull request (`GET repos/<r>/pulls/<n>`: merged, its base the default
branch, the author, the head branch and head SHA, merged_by, merged_at, the merge commit and the
commit and file counts), its commits (`GET repos/<r>/pulls/<n>/commits`) when the author and the
branch do not already make it a machine-account pull request, its reviews
(`GET repos/<r>/pulls/<n>/reviews`), and the files of your own pull request
(`GET repos/<r>/pulls/<n>/files`); for a rename with the shape of a wake or pause, the merge base
(`GET repos/<r>/compare/<base>...<head>`) and the old file's blob id there
(`GET repos/<r>/contents/<path>?ref=<merge base>`). Four rules, with five pages:

1. Unapproved merge: "page: machine-account PR #<n> merged without your approval". A
   machine-account pull request is authored by MKT_BOT_LOGIN, comes from a head branch under
   `claude/` and is not authored by you, or holds a commit by the machine account (milestone M1):
   a commit whose author or committer login is MKT_BOT_LOGIN, or whose git author or committer
   address is the one a Claude Code cloud session writes (CLOUD_SESSION_EMAILS, COMPAT.md row D10;
   such a session acts as the machine account). The commit rule covers your own pull requests too:
   you cannot approve your own pull request, so one that holds a machine-account commit always
   pages. It passes when your newest decisive review (APPROVED, CHANGES_REQUESTED or DISMISSED)
   submitted before merged_at is APPROVED, and its commit_id is the merged head SHA. A pending
   review (a draft never submitted, "1 pending review" in the merge box) counts for nothing; so
   does an approval on an older commit, one you later replaced with a request for changes, a
   dismissed one, or one submitted after the merge.
2. A merge by anyone but you. "page: the machine account merged PR #<n>" when merged_by is
   MKT_BOT_LOGIN; "page: PR #<n> was merged by someone other than you" when merged_by is any other
   login that is not yours, or cannot be read (milestone M1). The control App's T1 merges go into
   `live/<slug>` branches, never into main, so this audit never sees them.
3. Machine review: "page: the machine account reviewed PR #<n>", when a review by MKT_BOT_LOGIN
   has the state APPROVED or CHANGES_REQUESTED, or DISMISSED (GitHub dismisses only those two), at
   any time, whoever merged.
4. Owner-only paths, on every merged pull request (lib.paths.classify with the active pack; a
   renamed file's old path counts too; a file list shorter than the pull request's count pages).
   - A pull request that is not wholly yours (another author, or a machine-account one by rule 1):
     "page: PR #<n> merged owner-only paths that only you change". It is an incident: on GitHub
     Free, or with the admin bypass, nothing else stops it.
   - Your own pull request: "page: your PR #<n> changed owner-only paths" for the sensitive paths
     only (SENSITIVE: the workflows, the hooks, CODEOWNERS, the pack file, the core and the
     policies, and the pack's own list), so a merge made with your sign-in or a token of yours by
     someone else is seen (build plan 5.5). The other owner-only paths (docs, scripts, package
     files) go to one digest issue a day, with no page label and no @mention:
     "digest: owner-only paths your merges changed <YYYY-MM-DD>", one comment per pull request.
   - Left out, in the marketing pack only (review of template PR #1, finding M1): a wake or pause rename
     (is_wake_rename: status renamed, 0 lines added or deleted, lib.paths.agent_rename_id with an id of
     the spec, on claude/plan/ or claude/intake/ of this repository, and exact: the entry's blob id equals
     the old file's at the merge base, read with GET compare/<base>...<head> and GET contents/<old>?ref=<merge
     base>; a binary edit shows 0 lines too) and the weekly scorecard
     (is_scorecard: ledger/scorecards/<date>.md alone, from control/scorecard/<the same date> of this
     repository, by the control App, MKT_CONTROL_BOT_LOGIN). Every other owner-only path still counts.
   A page lists at most 20 paths, and only paths of plain characters; it counts the rest.
5. Required checks: "page: PR #<n> merged without green required checks", when a required status
   check of the base branch (GET rules/branches/<base>: every required_status_checks context; a
   context pinned to an app counts only from it) had no success on the merged head at merged_at:
   the newest check run of that name completed by then, or the newest commit status of that
   context created by then (pinned to GitHub Actions: the newest by github-actions[bot]; pinned
   to another app, such as control/check pinned to the mkt-control App: the newest by anyone,
   which must be a success created by a `<slug>[bot]` login whose app, GET apps/<slug>, has
   the pinned id; when that read answers 403 or 404, a creator equal to MKT_CONTROL_BOT_LOGIN
   still counts, with a note; for control/check its description must also end with " #<n>" of
   the merged pull request: an App copy for another pull request on the same head does not
   count). With no readable rules (HTTP 403
   or 404, GitHub Free) the pack's list stands in (eng: ci, privacy-guard, eng-paths, eng/review);
   a pack without one, or a list that cannot be read, pages that the checks could not be read
   (fail closed) and ends red.

You are MKT_OWNER_LOGIN or, while it is unset, the owner of the repository (GITHUB_REPOSITORY).
Logins compare case-insensitively. Rule 1 audits your own pull request only for the commit rule:
an author cannot approve their own pull request. Rules 2 to 5 apply to every pull request into
main, whoever authored it, yours included. On the fallback (COMPAT.md
F10) MKT_BOT_LOGIN is your login: the review rule is dropped, your merges, reviews and commits are
not the machine account's, the machine-account parts of rules 1, 2 and 3 are off, and a merge by
any other login still pages.

Each page is one issue labelled `page`, assigned to you, with an @mention. One per pull request
and rule: an issue with that title, open or closed, updated since the merge, is reused, so a
re-run never opens a second one. A page names the pull request number, logins, times, review
states and commit SHAs only: never the pull request's title, body or branch name, or a review's
text, which their authors wrote.

MKT_BOT_LOGIN is required and has no default (CONTRACTS.md 16.2). While it is unset, empty or not
a GitHub login the audit cannot run: it reads no pull request, opens one page "page: merge audit
cannot run: MKT_BOT_LOGIN is not set" (or "is not a GitHub login"; one while it is open) and exits
1, so the run is red. A MKT_OWNER_LOGIN that is set but not a GitHub login does the same. Set the
variable, then re-run the red runs: each audits its merge.

    from control import merge_audit
    result, code = merge_audit.run(2)

Packs (CONTRACTS.md section 26): the variable names, the branch prefix and the workflow file come
from the active pack (lib.pack). The names above are the marketing pack's; the eng pack reads
ENG_BOT_LOGIN and ENG_OWNER_LOGIN, audits head branches under eng/, and names
.github/workflows/eng-merge-audit.yml.

CLI (prints the result as JSON; never a token or any text the pull request's author wrote):

    merge_audit.py --pr N [--repo owner/name]

Exit codes: 0 audited (nothing to audit, nothing found, or every page opened or already there); 1
the audit cannot run (a login variable is missing or malformed; its page opened or already open);
2 a GitHub error, an unreadable pull request, review, commit or file list, an incomplete commit
list, or a page that could not open (the rules it could still check have paged).
"""

import argparse
import datetime
import json
import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import gh, github, switch  # noqa: E402
from lib import pack as _pack  # noqa: E402
from lib import paths as _paths  # noqa: E402
from lib import spec as _spec  # noqa: E402

__all__ = [
    "BOT_VARIABLE", "OWNER_VARIABLE", "MACHINE_BRANCH_PREFIX", "PAGE_LABEL", "MARKER", "DECISIVE",
    "MACHINE_REVIEW_STATES", "UNAPPROVED", "MACHINE_MERGED", "OTHER_MERGED", "MACHINE_REVIEWED", "OWNER_PATHS",
    "RULES", "CLOUD_SESSION_EMAILS", "AuditError", "AGENT_OWNER_PATHS", "RED_CHECKS", "SENSITIVE", "FALLBACK_CONTEXTS",
    "page_title", "machine_merged_title", "other_merged_title", "machine_reviewed_title", "owner_paths_title",
    "agent_owner_paths_title", "red_checks_title", "digest_title", "is_sensitive", "required_contexts",
    "red_contexts", "newest_status_then", "pinned_app_bots",
    "cannot_run_title", "machine_reason", "machine_commits", "owner_paths", "check_reviews", "machine_reviews",
    "page_body", "machine_body", "other_merged_body", "owner_paths_body", "cannot_run_body", "run", "main",
    "CONTROL_VARIABLE", "control_login", "is_wake_rename", "scorecard_shape", "is_scorecard", "routine_entries",
    "wake_rename_shape", "merge_base", "blob_at", "base_blobs",
]

_PACK = _pack.active()
# The marketing pack's values are switch.BOT_VARIABLE, MKT_OWNER_LOGIN and claude/.
BOT_VARIABLE = _PACK.bot_variable
OWNER_VARIABLE = _PACK.owner_variable
MACHINE_BRANCH_PREFIX = _PACK.branch_prefix
PAGE_LABEL = "page"
MARKER = "<!-- merge-audit -->"
WORKFLOW_FILE = ".github/workflows/%s.yml" % ("merge-audit" if _PACK.id == "marketing" else _PACK.id + "-merge-audit")
# The review states GitHub's review rule reads; COMMENTED and PENDING never approve or block.
DECISIVE = ("APPROVED", "CHANGES_REQUESTED", "DISMISSED")
# A review by the machine account in one of these states pages (rule 3). GitHub dismisses only an
# approval or a request for changes, so a dismissed one was one of them.
MACHINE_REVIEW_STATES = ("APPROVED", "CHANGES_REQUESTED", "DISMISSED")
# The rules, in the order they page: an unapproved merge of a machine-account pull request, a merge
# by the machine account or by another login that is not yours, a review by the machine account,
# and your own pull request that changed owner-only paths.
UNAPPROVED = "unapproved"
MACHINE_MERGED = "machine-merged"
OTHER_MERGED = "other-merged"
MACHINE_REVIEWED = "machine-reviewed"
OWNER_PATHS = "owner-paths"
AGENT_OWNER_PATHS = "agent-owner-paths"
RED_CHECKS = "red-checks"
RULES = (UNAPPROVED, MACHINE_MERGED, OTHER_MERGED, MACHINE_REVIEWED, OWNER_PATHS, AGENT_OWNER_PATHS, RED_CHECKS)
# Rule 4 on your own pull request: the owner-only paths that page. The rest go to the daily digest. Every pack has
# the common list; a pack id outside this map counts every owner-only path as sensitive (fail closed).
SENSITIVE_COMMON = (".github/**", ".claude/**", "**/.claude/**", "CODEOWNERS", "**/CODEOWNERS", ".gitattributes",
                    ".gitmodules")
SENSITIVE = {
    "marketing": ("pack.json", "scripts/**", "policy/**", "guardrails.yaml", "design/**"),
    "eng": ("eng/pack.json", "eng/core/**", "eng/policy/**", "eng/design/**", "scripts/privacy-guard.mjs",
            "apps/web/api/**", "apps/web/pay/**", "apps/web/src/lib/csp*.ts", "apps/web/public/_headers",
            "**/wrangler.jsonc", "**/wrangler.json", "**/wrangler.toml"),
}
# Rule 5: the required checks when the rules of the base branch cannot be read (GitHub Free answers 403).
FALLBACK_CONTEXTS = {"eng": ("ci", "privacy-guard", "eng-paths", "eng/review")}
ACTIONS_APP_ID = 15368
ACTIONS_BOT = "github-actions[bot]"
# The context of control-check's App copy (check_copy.CONTEXT). Its description ends with " #<pr>", the pull request
# whose run judged it (gate_t1.with_pr); rule 5 counts the App's copy only for the merged pull request.
CONTROL_CHECK = "control/check"
_PR_SUFFIX = re.compile(r" #([1-9][0-9]{0,8})\Z")
_APP_BOT = re.compile(r"^([A-Za-z0-9][A-Za-z0-9-]{0,38})\[bot\]\Z")
# At most this many of the machine account's reviews are listed on a page; the rest are counted.
MAX_LISTED_REVIEWS = 10
# At most this many machine-account commits and owner-only paths are listed on a page.
MAX_LISTED_COMMITS = 10
MAX_LISTED_PATHS = 20
# The git author address of a commit that a Claude Code cloud session made (COMPAT.md row D10:
# commit author "Claude", Anthropic's noreply address). Such a session acts as the machine account,
# whatever GitHub login the address maps to, so its commits count as the machine account's.
CLOUD_SESSION_EMAILS = ("noreply@anthropic.com",)

_SHA = re.compile(r"^[0-9a-f]{40}\Z")
# A path a page may name: plain characters only, so no mention, link or code span can ride in it.
_SAFE_PATH = re.compile(r"^[A-Za-z0-9._/+-]{1,200}\Z")
_TIME = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.\d+)?Z\Z")
# A login as the API returns it: a user login, or an App's <slug>[bot].
_ANY_LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}(\[bot\])?\Z")
_FULL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}\Z")
# Rule 4 leaves out two routine shapes (review of template PR #1, finding M1), in the marketing pack only:
# - a wake or pause: an exact rename (status renamed, 0 lines added or deleted, and the same blob id at the head as
#   the old file's at the merge base) between agents-dormant/<id>.md and .claude/agents/<id>.md, the same id of the
#   design spec (lib.paths.agent_rename_id, the rule protected-paths uses), on a claude/plan/ or claude/intake/ branch
#   of this repository (lib.paths.agent_rename_branch);
# - the weekly scorecard: ledger/scorecards/<date>.md added or changed, the pull request's only file, from
#   control/scorecard/<the same date> of this repository, authored by the control App (CONTROL_VARIABLE), with no
#   commit of the machine account.
# Every other owner-only path, next to them or not, still counts.
CONTROL_VARIABLE = "MKT_CONTROL_BOT_LOGIN"
SCORECARD_FILE = re.compile(r"^ledger/scorecards/(\d{4}-\d{2}-\d{2})\.md\Z")
SCORECARD_BRANCH = "control/scorecard/"


class AuditError(Exception):
    """The pull request could not be read, or its record lacks a field the audit needs."""


# ---------------------------------------------------------------- pure parts

def page_title(number):
    return "page: machine-account PR #%d merged without your approval" % number


def machine_merged_title(number):
    return "page: the machine account merged PR #%d" % number


def other_merged_title(number):
    return "page: PR #%d was merged by someone other than you" % number


def machine_reviewed_title(number):
    return "page: the machine account reviewed PR #%d" % number


def owner_paths_title(number):
    return "page: your PR #%d changed owner-only paths" % number


def agent_owner_paths_title(number):
    return "page: PR #%d merged owner-only paths that only you change" % number


def red_checks_title(number):
    return "page: PR #%d merged without green required checks" % number


def digest_title(day):
    return "digest: owner-only paths your merges changed %s" % day


def is_sensitive(path, pack=None):
    """True when an owner-only path pages even on your own pull request (rule 4). An empty path (an unreadable
    name) and a pack without a list count as sensitive."""
    pk = pack or _PACK
    if not path or pk.id not in SENSITIVE:
        return True
    return any(_pack.glob_match(p, path) for p in SENSITIVE_COMMON + SENSITIVE[pk.id])


def cannot_run_title(name, problem):
    what = "is not set" if problem == switch.MISSING else "is not a GitHub login"
    return "page: merge audit cannot run: %s %s" % (name, what)


def _login(obj):
    value = ((obj or {}).get("login") if isinstance(obj, dict) else None) or ""
    return value if isinstance(value, str) and _ANY_LOGIN.match(value) else ""


def _time(value):
    """A GitHub timestamp (`2026-10-19T20:03:30Z`) as an aware datetime, or None."""
    m = _TIME.match(value) if isinstance(value, str) else None
    if not m:
        return None
    return datetime.datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=datetime.timezone.utc)


def _same(a, b):
    return bool(a) and bool(b) and a.lower() == b.lower()


def _count(value):
    """A non-negative count from the API, or None."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _sha(value):
    """A 40-hex commit or blob id from the API, lowercased, or ''."""
    value = value.lower() if isinstance(value, str) else ""
    return value if _SHA.match(value) else ""


def _full_name(repo):
    """A repository's owner/name from the API, lowercased, or ''."""
    value = repo.get("full_name") if isinstance(repo, dict) else None
    return value.lower() if isinstance(value, str) and _FULL_NAME.match(value) else ""


def facts(pr):
    """What the audit reads from a pull request record. Raises AuditError when a field it needs is
    missing or malformed (a merged pull request without merged_at or a head SHA)."""
    if not isinstance(pr, dict):
        raise AuditError("the pull request record is not an object")
    base = pr.get("base") or {}
    head = pr.get("head") or {}
    out = {
        "merged": pr.get("merged") is True or bool(pr.get("merged_at")),
        "base": base.get("ref") if isinstance(base.get("ref"), str) else "",
        "default_branch": ((base.get("repo") or {}).get("default_branch") or "main"),
        "author": _login(pr.get("user")),
        "merged_by": _login(pr.get("merged_by")),
        "merged_at": pr.get("merged_at") if _time(pr.get("merged_at")) else "",
        "merge_sha": (pr.get("merge_commit_sha") or "") if _SHA.match(str(pr.get("merge_commit_sha") or "")) else "",
        "head_sha": str(head.get("sha") or "").lower(),
        "head_ref": head.get("ref") if isinstance(head.get("ref"), str) else "",
        # The base commit GitHub compared the head with, "" when unreadable: rule 4 reads the merge base of the two to
        # show that a wake or pause rename is exact.
        "base_sha": _sha(base.get("sha")),
        # The repositories of the head and the base (owner/name), "" when unreadable: a fork's branch is never
        # one of this repository's routine branches (rule 4).
        "head_repo": _full_name(head.get("repo")),
        "base_repo": _full_name(base.get("repo")),
        # The counts GitHub gives, to tell a cut list (250 commits, 3000 files) from a whole one.
        "commits": _count(pr.get("commits")),
        "changed_files": _count(pr.get("changed_files")),
        # The SHAs of the machine account's commits, when rule 1's commit rule found any.
        "machine_commits": [],
    }
    if out["merged"]:
        if not out["merged_at"]:
            raise AuditError("the merged pull request has no readable merged_at")
        if not _SHA.match(out["head_sha"]):
            raise AuditError("the merged pull request has no head SHA")
        if not out["author"]:
            raise AuditError("the merged pull request has no readable author")
    return out


def machine_reason(f, bot, owner):
    """'author' or 'branch' for a machine-account pull request, else None. Yours never is by its
    author or branch; run() then reads the commits ('commit', machine_commits)."""
    if _same(f["author"], owner):
        return None
    if _same(f["author"], bot):
        return "author"
    if f["head_ref"].startswith(MACHINE_BRANCH_PREFIX):
        return "branch"
    return None


def machine_commits(commits, bot):
    """The SHAs of the machine account's commits, in GitHub's order ("" for one without a readable
    SHA): the commit's author or committer login is bot, or its git author or committer address is
    a cloud session's (CLOUD_SESSION_EMAILS). Only those fields are read, never the message."""
    out = []
    for c in commits or []:
        if not isinstance(c, dict):
            continue
        logins = (_login(c.get("author")), _login(c.get("committer")))
        git = c.get("commit") if isinstance(c.get("commit"), dict) else {}
        emails = []
        for who in ("author", "committer"):
            person = git.get(who)
            email = person.get("email") if isinstance(person, dict) else None
            if isinstance(email, str):
                emails.append(email.strip().lower())
        if any(_same(login, bot) for login in logins) or any(e in CLOUD_SESSION_EMAILS for e in emails):
            sha = str(c.get("sha") or "").lower()
            out.append(sha if _SHA.match(sha) else "")
    return out


def owner_paths(files, pack=None):
    """(paths, listed) for a pull request's file list: the paths of the class `owner`
    (lib.paths.classify with the pack, the active one by default), a renamed file's old path
    included, each once in GitHub's order; "" stands for a file entry with no readable name (fail
    closed: it counts as owner-only). listed is the number of file entries."""
    pk = pack or _PACK
    out, listed = [], 0
    for f in files or []:
        if not isinstance(f, dict):
            continue
        listed += 1
        names = [f.get("filename")] + ([f.get("previous_filename")] if f.get("previous_filename") else [])
        for p in names:
            if not isinstance(p, str) or not p:
                if "" not in out:
                    out.append("")
                continue
            if _paths.classify(p, pk) == "owner" and p not in out:
                out.append(p)
    return out, listed


def control_login(env):
    """The control App's login from CONTROL_VARIABLE (`<slug>[bot]`; the bare slug is read the same), lowercased and
    without `[bot]`, or '' while it is unset or not a login."""
    value = (env.get(CONTROL_VARIABLE) or "").strip()
    if not _ANY_LOGIN.match(value):
        return ""
    value = value.lower()
    return value[:-len("[bot]")] if value.endswith("[bot]") else value


def _zero(value):
    return isinstance(value, int) and not isinstance(value, bool) and value == 0


def _same_repo(f):
    return bool(f["head_repo"]) and f["head_repo"] == f["base_repo"]


def _known_agents(pk):
    """The agent ids of the design spec on main (the checkout this script runs from); none when it cannot be read."""
    try:
        return frozenset(_spec.agent_ids(_pack.repo_root(), pk))
    except (OSError, ValueError, KeyError, TypeError):
        return frozenset()


def wake_rename_shape(entry, f, pack=None, known=None):
    """True when a file entry of GET pulls/<n>/files has the shape of a wake or a pause: status renamed with 0
    additions and 0 deletions (and 0 changes), the shape of lib.paths.agent_rename_id with an id of the design spec,
    on a claude/plan/ or claude/intake/ branch of this repository (lib.paths.agent_rename_branch). The shape alone does
    not show the rename is exact: GitHub counts no lines for a file it reads as binary (is_wake_rename). Only the
    marketing classes allow a wake on an agent branch, so a pack with a path classes file has no such shape."""
    pk = pack or _PACK
    if pk.paths_source != "builtin" or not isinstance(entry, dict) or entry.get("status") != "renamed":
        return False
    if not (_zero(entry.get("additions")) and _zero(entry.get("deletions"))):
        return False
    if "changes" in entry and not _zero(entry.get("changes")):
        return False
    if not _same_repo(f) or not _paths.agent_rename_branch(f["head_ref"], pk):
        return False
    agent = _paths.agent_rename_id(entry.get("previous_filename"), entry.get("filename"), pk)
    return agent is not None and agent in (_known_agents(pk) if known is None else known)


def is_wake_rename(entry, f, pack=None, known=None, base_blob=None):
    """True when a file entry is a wake or a pause that rule 4 leaves out: wake_rename_shape, and the rename is exact,
    the way `git diff -M100%` of protected-paths pairs only the same blob. The entry's blob id (`sha`, the file at
    the head) must equal base_blob(previous_filename), the old file's blob id at the merge base that GitHub's file list
    compares with. A binary edit shows 0 lines added and 0 deleted, so the counts alone are not enough (finding R2-L7
    of the second Owner Desk review; COMPAT.md items 218 and 227). Fail closed: an entry without a blob id, no
    base_blob, or a base blob that cannot be read ('') is not left out."""
    if not wake_rename_shape(entry, f, pack, known):
        return False
    new = _sha(entry.get("sha"))
    if not new or base_blob is None:
        return False
    old = base_blob(entry.get("previous_filename"))
    return bool(old) and old == new


def merge_base(f, slug=None):
    """The merge base of the pull request's base and head commits (GET compare/<base_sha>...<head_sha>,
    merge_base_commit), the commit GitHub's file list compares with; '' when it cannot be read."""
    if not f.get("base_sha") or not _SHA.match(f.get("head_sha") or ""):
        return ""
    try:
        data = gh.get(gh.repo_path("compare/%s...%s" % (f["base_sha"], f["head_sha"]), slug))
    except (gh.GhError, github.Refused):
        return ""
    commit = data.get("merge_base_commit") if isinstance(data, dict) else None
    return _sha(commit.get("sha")) if isinstance(commit, dict) else ""


def blob_at(path, ref, slug=None):
    """The blob id of a regular file at a commit (GET contents/<path>?ref=<commit>, which answers `sha` without
    reading the bytes as text); '' when it is missing, not a file, or cannot be read."""
    if not isinstance(path, str) or not path or not _SAFE_PATH.match(path) or not _SHA.match(ref or ""):
        return ""
    try:
        data = gh.get(gh.repo_path("contents/" + path, slug), params={"ref": ref})
    except (gh.GhError, github.Refused):
        return ""
    if not isinstance(data, dict) or data.get("type") != "file":
        return ""
    return _sha(data.get("sha"))


def base_blobs(f, slug=None):
    """A base_blob function for is_wake_rename: path -> its blob id at the merge base ('' when unreadable). The merge
    base is read once, on the first call, and each path once."""
    cache = {}

    def read(path):
        if "" not in cache:
            cache[""] = merge_base(f, slug)
        if not cache[""]:
            return ""
        if path not in cache:
            cache[path] = blob_at(path, cache[""], slug)
        return cache[path]
    return read


def scorecard_shape(files, f, why, pack=None):
    """True when the pull request has the shape of the weekly scorecard: its only file (by GitHub's count too) is
    ledger/scorecards/<date>.md, added or modified, its head is control/scorecard/<the same date> of this repository,
    and it is not a machine-account pull request (why is None: no machine author, branch or commit). The author is
    checked by is_scorecard. Marketing classes only."""
    pk = pack or _PACK
    if pk.paths_source != "builtin" or why is not None or f["changed_files"] != 1:
        return False
    if not isinstance(files, list) or len(files) != 1 or not isinstance(files[0], dict):
        return False
    entry = files[0]
    if entry.get("status") not in ("added", "modified") or entry.get("previous_filename"):
        return False
    name = entry.get("filename")
    m = SCORECARD_FILE.match(name) if isinstance(name, str) else None
    if not m or f["head_ref"] != SCORECARD_BRANCH + m.group(1) or not _same_repo(f):
        return False
    try:
        datetime.datetime.strptime(m.group(1), "%Y-%m-%d")
    except ValueError:
        return False
    return True


def is_scorecard(files, f, why, control, pack=None):
    """scorecard_shape, authored by the control App: the author is `<control>[bot]` (control from control_login)."""
    return bool(control) and f["author"].lower() == control + "[bot]" and scorecard_shape(files, f, why, pack)


def routine_entries(files, f, why, control, pack=None, base_blob=None):
    """(kept, left_out, inexact): the file entries rule 4 reads, those it leaves out (is_wake_rename, is_scorecard),
    and the kept entries that have the shape of a wake or pause but could not be shown exact (wake_rename_shape)."""
    entries = files if isinstance(files, list) else []
    if is_scorecard(entries, f, why, control, pack):
        return [], list(entries), []
    pk = pack or _PACK
    known = _known_agents(pk) if pk.paths_source == "builtin" else frozenset()
    kept, out, inexact = [], [], []
    for e in entries:
        if is_wake_rename(e, f, pk, known, base_blob):
            out.append(e)
        else:
            kept.append(e)
            if wake_rename_shape(e, f, pk, known):
                inexact.append(e)
    return kept, out, inexact


def check_reviews(reviews, owner, head_sha, merged_at):
    """(approved, reason, detail) for the merged head. reason: approved, no-review, pending-only,
    after-merge, not-approved (detail: the state) or older-commit (detail: the reviewed SHA)."""
    merged = _time(merged_at)
    head_sha = (head_sha or "").lower()
    mine = [r for r in (reviews or []) if isinstance(r, dict) and _same(_login(r.get("user")), owner)]
    before, late, pending = [], [], []
    for i, r in enumerate(mine):
        state = r.get("state")
        if state == "PENDING":
            pending.append(r)
            continue
        if state not in DECISIVE:
            continue
        t = _time(r.get("submitted_at"))
        if t is None:
            continue
        if merged is None or t >= merged:
            late.append(r)
            continue
        before.append((t, i, r))
    if not before:
        if any(r.get("state") == "APPROVED" for r in late):
            return False, "after-merge", ""
        if pending:
            return False, "pending-only", ""
        return False, "no-review", ""
    newest = sorted(before, key=lambda x: (x[0], x[1]))[-1][2]
    if newest.get("state") != "APPROVED":
        return False, "not-approved", newest.get("state")
    commit = str(newest.get("commit_id") or "").lower()
    if commit != head_sha:
        return False, "older-commit", commit if _SHA.match(commit) else ""
    return True, "approved", ""


def machine_reviews(reviews, bot):
    """The machine account's reviews that page (rule 3), in GitHub's order, as {"state",
    "submitted_at", "commit"}: the checked fields only ("" where one is missing or malformed), never
    the review's text. Any time, before or after the merge."""
    out = []
    for r in reviews or []:
        if not isinstance(r, dict) or not _same(_login(r.get("user")), bot):
            continue
        state = r.get("state")
        if state not in MACHINE_REVIEW_STATES:
            continue
        commit = str(r.get("commit_id") or "").lower()
        out.append({"state": state, "submitted_at": r.get("submitted_at") if _time(r.get("submitted_at")) else "",
                    "commit": commit if _SHA.match(commit) else ""})
    return out


def required_contexts(rules):
    """[(context, integration_id or None)] of every required_status_checks rule, in order, once."""
    found = []
    for rule in rules or []:
        if not isinstance(rule, dict) or rule.get("type") != "required_status_checks":
            continue
        for check in (rule.get("parameters") or {}).get("required_status_checks") or []:
            if not isinstance(check, dict) or not isinstance(check.get("context"), str):
                continue
            app = check.get("integration_id")
            key = (check["context"], app if isinstance(app, int) and not isinstance(app, bool) else None)
            if key not in found:
                found.append(key)
    return found


def _app_slug(login):
    m = _APP_BOT.match(login or "")
    return m.group(1) if m else None


def newest_status_then(statuses, context, merged_at):
    """The newest commit status of a context created by merged_at (any creator), or None."""
    merged = _time(merged_at)
    sts = []
    for i, st in enumerate(statuses or []):
        if not isinstance(st, dict) or st.get("context") != context:
            continue
        t = _time(st.get("created_at"))
        if t is not None and merged is not None and t <= merged:
            sts.append((t, -i, st))   # GitHub lists newest first: the earlier entry wins a tie
    return max(sts, key=lambda x: (x[0], x[1]))[2] if sts else None


def status_pr(description):
    """The pull request number at the end of a status description (" #12"), or None."""
    m = _PR_SUFFIX.search(description if isinstance(description, str) else "")
    return int(m.group(1)) if m else None


def red_contexts(required, runs, statuses, merged_at, app_bots=None, pr=None, notes=None):
    """The required contexts that had no success on the head at merged_at: the newest check run of that name
    (from the pinned app) completed by then is not a success, and the commit status of that context does not count
    either. A commit status counts: unpinned, when the newest one created by then is a success; pinned to GitHub
    Actions, when the newest one by github-actions[bot] created by then is; pinned to another app, when the newest
    one created by then, whoever created it, is a success created by that app's bot (app_bots: {app id: bot login},
    the logins GitHub answered that id for, such as the mkt-control App's copy of control/check). Pinned to an app
    missing from app_bots, none counts. For control/check pinned to another app, the success must also end with
    " #<pr>" of the merged pull request pr: the same commit can be the head of another pull request whose run passed
    it (an owner-branch pull request gets "precheck not-applicable"), and the ruleset cannot read the number. With
    pr None, no App copy of control/check counts. notes, when given, gets a line for a copy of another pull request."""
    merged = _time(merged_at)
    app_bots = app_bots or {}
    bad = []
    for context, app in required:
        runs_then = []
        for r in runs or []:
            if not isinstance(r, dict) or r.get("name") != context:
                continue
            if app is not None and ((r.get("app") or {}).get("id")) != app:
                continue
            t = _time(r.get("completed_at"))
            if t is not None and merged is not None and t <= merged:
                runs_then.append((t, r))
        green = bool(runs_then) and max(runs_then, key=lambda x: x[0])[1].get("conclusion") == "success"
        if not green and app in (None, ACTIONS_APP_ID):
            sts = []
            for st in statuses or []:
                if not isinstance(st, dict) or st.get("context") != context:
                    continue
                if app == ACTIONS_APP_ID and _login(st.get("creator")) != ACTIONS_BOT:
                    continue
                t = _time(st.get("created_at"))
                if t is not None and merged is not None and t <= merged:
                    sts.append((t, st))
            green = bool(sts) and max(sts, key=lambda x: x[0])[1].get("state") == "success"
        elif not green and app_bots.get(app):
            st = newest_status_then(statuses, context, merged_at)
            green = bool(st) and st.get("state") == "success" and _same(_login(st.get("creator")), app_bots[app])
            if green and context == CONTROL_CHECK:
                other = status_pr(st.get("description"))
                if pr is None or other != pr:
                    green = False
                    if notes is not None:
                        notes.append("the newest %s on the head at the merge was the App's success for %s, not for "
                                     "pull request #%s: it does not count" % (
                                         context, "pull request #%d" % other if other else "no pull request",
                                         pr if pr is not None else "?"))
        if not green:
            bad.append(context)
    return bad


def pinned_app_bots(required, statuses, merged_at, app_of, control=""):
    """{app id: bot login} for each context pinned to an app other than GitHub Actions whose newest commit status
    created by merged_at was created by a `<slug>[bot]` login that app_of(slug) (GET apps/<slug>) answers with that
    id. app_of returns the app's id; None when GitHub answered 403 or 404 (an installation token may not see a
    private app); 0 for any other failure. On None, and only then, the login still counts when its slug is the
    control App's (control: control_login of MKT_CONTROL_BOT_LOGIN, the variable merge-audit.yml passes): only
    the mkt-control App's token posts as that login."""
    found = {}
    for context, app in required:
        if app is None or app == ACTIONS_APP_ID or app in found:
            continue
        st = newest_status_then(statuses, context, merged_at)
        login = _login((st or {}).get("creator"))
        slug = _app_slug(login)
        if not slug:
            continue
        got = app_of(slug)
        if got == app or (got is None and control and slug.lower() == control):
            found[app] = login
    return found


def _review_text(reason, detail, head_sha):
    if reason == "no-review":
        return "there is no submitted review by you on this pull request."
    if reason == "pending-only":
        return ("your only review is pending: a draft that was never submitted counts for nothing (the merge box "
                "said \"1 pending review\").")
    if reason == "after-merge":
        return "your approval was submitted after the merge."
    if reason == "not-approved":
        return ("your newest review before the merge was `%s`, not an approval." % detail if detail in DECISIVE
                else "your newest review before the merge was not an approval.")
    if reason == "older-commit":
        return ("your approval was on commit `%s`, not on the merged head `%s`." % (detail[:7], head_sha[:7])
                if detail else "your approval was not on the merged head `%s`." % head_sha[:7])
    return "no approval of yours on the merged head."


def page_body(number, f, why, reason, detail, owner, slug, server="https://github.com", run_url=""):
    """The page for one pull request: logins, times and SHAs only, never text the author wrote."""
    yours = _same(f["author"], owner)
    if why == "author":
        author = "`%s`, the machine account (`%s`)" % (f["author"], BOT_VARIABLE)
    elif why == "branch":
        author = "`%s`, from a `%s` branch" % (f["author"], MACHINE_BRANCH_PREFIX)
    else:
        author = "`%s`%s" % (f["author"], " (you)" if yours else "")
    lines = [
        "@%s Pull request #%d, a machine-account pull request, was merged into `%s` without your approving review "
        "on the commit it merged." % (owner, number, f["base"] or "main"),
        "",
        "- Author: %s" % author,
        "- Merged by: `%s`" % (f["merged_by"] or "unknown"),
        "- Merged at: %s" % f["merged_at"],
        "- Merge commit: `%s`" % (f["merge_sha"] or "unknown"),
        "- Head commit: `%s`" % f["head_sha"],
    ]
    if why == "commit":
        shas = f.get("machine_commits") or []
        for sha in shas[:MAX_LISTED_COMMITS]:
            lines.append("- Commit by the machine account: `%s`" % (sha or "unknown"))
        if len(shas) > MAX_LISTED_COMMITS:
            lines.append("- %d more commits by the machine account" % (len(shas) - MAX_LISTED_COMMITS))
    lines += [
        "- Reviews: %s" % _review_text(reason, detail, f["head_sha"]),
        "",
        "What it means: the review rule of the `main` ruleset was bypassed. A machine-account pull request merges "
        "only after your submitted approval on its head commit; a bypass merge also skips every required check. "
        "Nobody reviewed this change before it reached `main`.",
        "",
    ]
    if why == "commit":
        lines += [
            "It is a machine-account pull request because it holds commits by the machine account: a commit whose "
            "author or committer is `%s`, or whose author address is the one a cloud session writes." % BOT_VARIABLE
            + (" You authored it, so you could not approve it: `scripts/owner_merge.sh` refuses such a pull "
               "request. Keep agent work on an agent branch, and your own work on a branch with only your "
               "commits." if yours else ""),
            "",
        ]
    lines += [
        "What to do:",
        "",
        "1. Read the diff: %s/%s/pull/%d/files" % (server, slug, number),
        "2. If anything in it is wrong, open an owner PR from a branch of your own that reverts it (`git revert -m 1 "
        "<merge commit>` for a merge commit, `git revert <commit>` for a squash commit) and merge that PR with "
        "`scripts/owner_merge.sh <n>`.",
        "3. Never tick the bypass box on a machine-account PR. Approve it (Files changed > Review changes > Approve > "
        "Submit review) and merge it normally.",
        "",
        "Write what you found in a comment, then close this issue. A re-run of the audit reuses this issue.",
    ]
    if run_url:
        lines += ["", "Run: %s" % run_url]
    return "\n".join(lines) + "\n\n" + MARKER + "\n"


def _who(login, bot, owner):
    """A login on a page, and whose it is: yours, the machine account's or another one's."""
    if not login:
        return "unknown"
    if _same(login, owner):
        return "`%s` (you)" % login
    if _same(login, bot):
        return "`%s`, the machine account (`%s`)" % (login, BOT_VARIABLE)
    return "`%s`" % login


def machine_body(rule, number, f, reviews, bot, owner, slug, server="https://github.com", run_url=""):
    """The page of rule 2 (MACHINE_MERGED) or rule 3 (MACHINE_REVIEWED). reviews: machine_reviews().
    Logins, times, review states and SHAs only, never text the author or a reviewer wrote."""
    base = f["base"] or "main"
    if rule == MACHINE_MERGED:
        lines = ["@%s Pull request #%d was merged into `%s` by the machine account." % (owner, number, base)]
        did = "merged a pull request"
    else:
        lines = ["@%s The machine account reviewed pull request #%d, which was merged into `%s`." % (
            owner, number, base)]
        did = "approved or requested changes on a pull request"
    lines += [
        "",
        "- Author: %s" % _who(f["author"], bot, owner),
        "- Merged by: %s" % _who(f["merged_by"], bot, owner),
        "- Merged at: %s" % f["merged_at"],
        "- Merge commit: `%s`" % (f["merge_sha"] or "unknown"),
        "- Head commit: `%s`" % f["head_sha"],
    ]
    if rule == MACHINE_REVIEWED:
        for r in reviews[:MAX_LISTED_REVIEWS]:
            lines.append("- Review by the machine account: `%s` at %s on commit `%s`" % (
                r["state"], r["submitted_at"] or "an unknown time", r["commit"] or "unknown"))
        if len(reviews) > MAX_LISTED_REVIEWS:
            lines.append("- %d more reviews by the machine account" % (len(reviews) - MAX_LISTED_REVIEWS))
    lines += [
        "",
        "What it means: the machine account %s. Agents propose; only you approve and merge. No agent, and "
        "nobody signed in as the machine account, may ever review or merge a pull request." % did,
    ]
    merged = _time(f["merged_at"])
    if (rule == MACHINE_REVIEWED and _same(f["author"], owner) and merged is not None
            and any(r["state"] == "APPROVED" and _time(r["submitted_at"]) and _time(r["submitted_at"]) < merged
                    for r in reviews)):
        lines += ["", "You authored this pull request, so you are its only code owner, and GitHub counts the "
                      "machine account's approval as the required review (COMPAT.md row D71): that approval alone "
                      "can make your pull request mergeable."]
    lines += [
        "",
        "- If you did it yourself from a browser window signed in as the machine account: sign out of the machine "
        "account in that window (profile picture > Sign out) and in every other browser. Sign in as the machine "
        "account only for the Day 0 tests.",
        "- If you did not: rotate the machine account's password, revoke its sessions and tokens, and examine its "
        "security log. Signed in as the machine account, in its own settings: Password and authentication (change "
        "the password), Sessions (revoke every other session), Developer settings > Personal access tokens (delete "
        "them), Applications (revoke every authorization; revoking Claude disconnects the department until you "
        "connect it again as in `runbooks/day0.md` step 2, action 6), then Security log (the events around the "
        "times above).",
        "",
    ] + _revert_steps(server, slug, number) + [
        "",
        "Write what you found in a comment, then close this issue. A re-run of the audit reuses this issue.",
    ]
    if run_url:
        lines += ["", "Run: %s" % run_url]
    return "\n".join(lines) + "\n\n" + MARKER + "\n"


def _revert_steps(server, slug, number):
    """The steps for a merged change that may be wrong, shared by the pages of rules 2, 3 and 4."""
    return [
        "What to do with the merged change:",
        "",
        "1. Read the diff: %s/%s/pull/%d/files and the checks of its head commit: %s/%s/pull/%d/checks" % (
            server, slug, number, server, slug, number),
        "2. If anything in it is wrong, open an owner PR from a branch of your own that reverts it (`git revert -m 1 "
        "<merge commit>` for a merge commit, `git revert <commit>` for a squash commit) and merge that PR with "
        "`scripts/owner_merge.sh <n>`.",
    ]


def other_merged_body(number, f, bot, owner, slug, server="https://github.com", run_url=""):
    """The page of rule 2 for a merger that is neither you nor the machine account (OTHER_MERGED).
    Logins, times and SHAs only."""
    lines = [
        "@%s Pull request #%d was merged into `%s` by %s, not by you." % (
            owner, number, f["base"] or "main", "`%s`" % f["merged_by"] if f["merged_by"] else "a login GitHub did "
            "not name"),
        "",
        "- Author: %s" % _who(f["author"], bot, owner),
        "- Merged by: %s" % _who(f["merged_by"], bot, owner),
        "- Merged at: %s" % f["merged_at"],
        "- Merge commit: `%s`" % (f["merge_sha"] or "unknown"),
        "- Head commit: `%s`" % f["head_sha"],
        "",
        "What it means: only you merge into `main`. Agents propose and never merge; the control App merges only T1 "
        "pull requests, and only into `live/<slug>` branches. Another login merged here: a person or an App that "
        "holds write access to this repository, or someone with its token.",
        "",
        "- If you know this login and you allowed the merge: write who it is and why in a comment.",
        "- If you do not: remove its access (Settings > Collaborators and teams; for an App, Settings > GitHub Apps > "
        "Configure > remove this repository), have its tokens revoked, and read the security log of your account "
        "and of the organization for the times above.",
        "",
    ] + _revert_steps(server, slug, number) + [
        "",
        "Write what you found in a comment, then close this issue. A re-run of the audit reuses this issue.",
    ]
    if run_url:
        lines += ["", "Run: %s" % run_url]
    return "\n".join(lines) + "\n\n" + MARKER + "\n"


def owner_paths_body(number, f, found, listed, expected, owner, slug, server="https://github.com", run_url="",
                     show_paths=True):
    """The page of rule 4 (OWNER_PATHS). found: owner_paths()'s paths; listed: the number of file
    entries GitHub gave; expected: the pull request's changed_files when the list is cut, else None.
    It names at most MAX_LISTED_PATHS paths, only those of plain characters (_SAFE_PATH), and
    counts the rest; with show_paths False it names none (the PII scan matched one)."""
    safe = [p for p in found if p and _SAFE_PATH.match(p)] if show_paths else []
    shown = safe[:MAX_LISTED_PATHS]
    lines = [
        "@%s Your pull request #%d was merged into `%s` and changed %d owner-only path%s." % (
            owner, number, f["base"] or "main", len(found), "" if len(found) == 1 else "s"),
        "",
        "- Author: `%s` (you)" % f["author"],
        "- Merged by: `%s`" % (f["merged_by"] or "unknown"),
        "- Merged at: %s" % f["merged_at"],
        "- Merge commit: `%s`" % (f["merge_sha"] or "unknown"),
        "- Head commit: `%s`" % f["head_sha"],
    ]
    for p in shown:
        lines.append("- Owner-only path: `%s`" % p)
    rest = len(found) - len(shown)
    if rest > 0:
        lines.append("- %d more owner-only path%s (not named here: over the limit of %d, or a name with other "
                     "characters)" % (rest, "" if rest == 1 else "s", MAX_LISTED_PATHS))
    if expected is not None:
        lines.append("- GitHub listed %d of the %d changed files: read the rest on the pull request" % (listed, expected))
    lines += [
        "",
        "What it means: owner-only paths hold the rules that bind the agents: the hooks, the checks, the workflows, "
        "the scripts, the policies and the runbooks (CONTRACTS.md section 3, or the pack's path classes). Only you "
        "change them, by your own pull request. This page is how you notice such a merge made with your sign-in or "
        "a token of yours by someone else.",
        "",
        "- If you made and merged this pull request: write `mine` in a comment, then close this issue.",
        "- If you did not: revoke the sessions and tokens of your account (Settings > Sessions; Developer settings; "
        "Applications, including the owner app's authorization), change your password, and read your security log "
        "for the times above.",
        "",
    ] + _revert_steps(server, slug, number) + [
        "",
        "A re-run of the audit reuses this issue.",
    ]
    if run_url:
        lines += ["", "Run: %s" % run_url]
    return "\n".join(lines) + "\n\n" + MARKER + "\n"


def agent_owner_paths_body(number, f, found, listed, expected, bot, owner, slug, server="https://github.com",
                           run_url="", show_paths=True, scorecard_hint=False, renames_hint=0):
    """The page of rule 4 for a pull request that is not wholly yours (AGENT_OWNER_PATHS). scorecard_hint: the pull
    request has the shape of the weekly scorecard but CONTROL_VARIABLE is not set, so its author could not be
    checked. renames_hint: the number of wake or pause renames with no changed lines that could not be shown exact
    (routine_entries' inexact)."""
    safe = [p for p in found if p and _SAFE_PATH.match(p)] if show_paths else []
    shown = safe[:MAX_LISTED_PATHS]
    lines = [
        "@%s Pull request #%d was merged into `%s` and changed %d owner-only path%s, and it is not wholly yours." % (
            owner, number, f["base"] or "main", len(found), "" if len(found) == 1 else "s"),
        "",
        "- Author: %s" % _who(f["author"], bot, owner),
        "- Merged by: %s" % _who(f["merged_by"], bot, owner),
        "- Merged at: %s" % f["merged_at"],
        "- Merge commit: `%s`" % (f["merge_sha"] or "unknown"),
        "- Head commit: `%s`" % f["head_sha"],
    ]
    for p in shown:
        lines.append("- Owner-only path: `%s`" % p)
    rest = len(found) - len(shown)
    if rest > 0:
        lines.append("- %d more owner-only path%s (not named here: over the limit of %d, or a name with other "
                     "characters)" % (rest, "" if rest == 1 else "s", MAX_LISTED_PATHS))
    if expected is not None:
        lines.append("- GitHub listed %d of the %d changed files: read the rest on the pull request" % (listed, expected))
    if scorecard_hint:
        lines += [
            "",
            "It has the shape of the weekly scorecard pull request, but the variable `%s` is not set, so the audit "
            "cannot check that the control App wrote it. When the author above is the App's bot login, set the "
            "variable (runbooks/phase1.md, week 2 step 2), comment and close this issue. Otherwise read on." %
            CONTROL_VARIABLE,
        ]
    if renames_hint:
        lines += [
            "",
            "%d of the changes %s a wake or pause rename of an agent file with no changed lines, but the audit could "
            "not show that the file kept every byte: its blob id at the head differs from the old file's at the merge "
            "base, or one of them could not be read. GitHub counts no lines for a file it reads as binary, so an edit "
            "can look like a plain rename. Compare the two files on the pull request: when they are the same, comment "
            "and close this issue. Otherwise read on." % (renames_hint, "is" if renames_hint == 1 else "are"),
        ]
    lines += [
        "",
        "What it means: only your own pull request changes owner-only paths: the hooks, the checks, the workflows, the "
        "scripts, the policies and the other paths of the owner class. The check that refuses them (protected-paths or "
        "eng-paths) was red or skipped, or the merge bypassed it. Treat it as an incident.",
        "",
        "- Stop the agents first (the kill switch runbook).",
        "- Find how it merged: the merge box with the bypass, a red required check, or a token of the machine account.",
        "",
    ] + _revert_steps(server, slug, number) + [
        "",
        "Write what you found in a comment, then close this issue. A re-run of the audit reuses this issue.",
    ]
    if run_url:
        lines += ["", "Run: %s" % run_url]
    return "\n".join(lines) + "\n\n" + MARKER + "\n"


def red_checks_body(number, f, red, unread, bot, owner, slug, server="https://github.com", run_url=""):
    """The page of rule 5 (RED_CHECKS). red: the contexts that were not green at the merge; unread: why the checks
    could not be read ('' when they were read)."""
    lines = [
        "@%s Pull request #%d was merged into `%s` without green required checks on the commit it merged." % (
            owner, number, f["base"] or "main"),
        "",
        "- Author: %s" % _who(f["author"], bot, owner),
        "- Merged by: %s" % _who(f["merged_by"], bot, owner),
        "- Merged at: %s" % f["merged_at"],
        "- Merge commit: `%s`" % (f["merge_sha"] or "unknown"),
        "- Head commit: `%s`" % f["head_sha"],
    ]
    for c in red:
        lines.append("- Not green at the merge: `%s`" % (c if _SAFE_PATH.match(c) else "a check with other characters"))
    if unread:
        lines.append("- The required checks could not be read: %s. The audit cannot tell whether they were green, so "
                     "it pages (fail closed)." % unread)
    lines += [
        "",
        "What it means: a merge with a red, pending or missing required check skipped a rule that holds the agents: "
        "on GitHub Free nothing enforces the checks, and the admin bypass skips them. Merge your own pull requests "
        "only with `scripts/owner_merge.sh <n>`, which waits for green.",
        "",
    ] + _revert_steps(server, slug, number) + [
        "",
        "Write what you found in a comment, then close this issue. A re-run of the audit reuses this issue.",
    ]
    if run_url:
        lines += ["", "Run: %s" % run_url]
    return "\n".join(lines) + "\n\n" + MARKER + "\n"


def digest_comment(number, f, paths, show_paths=True):
    """One pull request's lines in the daily digest of rule 4: numbers, times and plain paths only."""
    safe = [p for p in paths if p and _SAFE_PATH.match(p)] if show_paths else []
    lines = ["Pull request #%d, merged at %s (merge commit `%s`), changed %d owner-only path%s outside the paths "
             "that page:" % (number, f["merged_at"], f["merge_sha"] or "unknown", len(paths),
                             "" if len(paths) == 1 else "s")]
    lines += ["- `%s`" % p for p in safe[:MAX_LISTED_PATHS]]
    rest = len(paths) - len(safe[:MAX_LISTED_PATHS])
    if rest > 0:
        lines.append("- %d more, not named here" % rest)
    return "\n".join(lines) + "\n"


def digest_body(day):
    return ("Your own merged pull requests of %s (UTC) that changed owner-only paths outside the paths that page "
            "(the workflows, the hooks, the core, the policies and the pack's own list). One comment per pull "
            "request. Nothing is wrong when you made each change: read the list, then close this issue. A pull "
            "request you do not know is the W7 runbook (build plan 5.5).\n\n%s\n" % (day, MARKER))


def cannot_run_body(name, problem, number, owner, run_url=""):
    lines = [
        "@%s The merge audit (`%s`) could not audit the merge of pull request #%d: %s." % (
            owner, WORKFLOW_FILE, number, switch.login_message(name, problem)),
        "",
        "What it means: the audit checks every merge into `main`: a machine-account pull request needs your "
        "submitted approval on the merged head commit, and the machine account never merges or reviews a pull "
        "request. Until the variable holds a GitHub login, no merge into `main` is audited and every merge-audit run "
        "ends red.",
        "",
        "What to do: set the repository variable `%s` (Settings > Secrets and variables > Actions > Variables)%s. "
        "Then re-run the red merge-audit runs (Actions > merge-audit > each failed run > Re-run jobs); each one "
        "audits its merge. This page is opened once while it is open." % (
            name, " to the machine account's login (COMPAT.md row D2; your own login on the fallback, F10)"
            if name == BOT_VARIABLE else " to your GitHub login"),
    ]
    if run_url:
        lines += ["", "Run: %s" % run_url]
    return "\n".join(lines) + "\n\n" + MARKER + "\n"


# ---------------------------------------------------------------- GitHub

def _find(title, state, labels=(), since=None, slug=None):
    for issue in github.list_issues(state, labels=labels, since=since, slug=slug) or []:
        if isinstance(issue, dict) and issue.get("title") == title:
            return issue
    return None


def _existing(titles, since, slug=None):
    """{title: issue} for the pages already there: one issue list, open or closed, updated since the merge."""
    wanted, found = set(titles), {}
    for issue in github.list_issues("all", since=since, slug=slug) or []:
        if isinstance(issue, dict) and issue.get("title") in wanted:
            found.setdefault(issue["title"], issue)
    return found


def _open(title, body, owner, existing, slug=None):
    if existing is not None:
        return {"title": title, "number": existing.get("number"), "reused": True}
    assignees = [owner] if owner else []
    try:
        made = github.create_issue(title, body, labels=[PAGE_LABEL], assignees=assignees, slug=slug)
    except gh.GhError as e:
        if not (assignees and e.status == 422):
            raise
        # The login cannot be assigned here; the @mention in the body still notifies.
        made = github.create_issue(title, body, labels=[PAGE_LABEL], slug=slug)
    return {"title": title, "number": (made or {}).get("number"), "reused": False}


def _owner(env, slug):
    """(owner login, the configured value's problem or None). MKT_OWNER_LOGIN, else the owner of
    the repository; a set but malformed MKT_OWNER_LOGIN gives the repository owner and INVALID."""
    repo_owner = gh.repo(slug).split("/")[0]
    if not switch.valid_login(repo_owner):
        raise AuditError("the repository owner in GITHUB_REPOSITORY is not a GitHub login")
    problem = switch.login_problem(OWNER_VARIABLE, env)
    if problem is None:
        return (env.get(OWNER_VARIABLE) or "").strip(), None
    if problem == switch.MISSING:
        return repo_owner, None
    return repo_owner, problem


def run(number, env=None, slug=None):
    """Audit one merged pull request. Returns ({"pr", "result", "reason", "findings", "pages", "notes",
    "errors"}, exit code). result: cannot-run, not-merged, not-main, paged (at least one rule found
    something), or, when nothing paged, rule 1's outcome: not-machine, owner or approved (None when
    a list the rules need could not be read). reason: rule 1's reason (check_reviews) for a
    machine-account pull request, else None. findings: the rules that paged, in the order of RULES.
    pages: one {"title", "number", "reused"} per page opened or found."""
    env = os.environ if env is None else env
    out = {"pr": number, "result": None, "reason": None, "findings": [], "pages": [], "notes": [], "errors": []}
    try:
        n = int(str(number).strip())
        if n <= 0:
            raise ValueError
    except ValueError:
        out["errors"].append("--pr must be a positive pull request number")
        return out, 2
    out["pr"] = n
    server = (env.get("GITHUB_SERVER_URL") or "https://github.com").rstrip("/")
    run_id = env.get("GITHUB_RUN_ID") or ""
    try:
        repo = gh.repo(slug)
        owner, owner_problem = _owner(env, slug)
    except (gh.GhError, AuditError) as e:
        out["errors"].append(str(e))
        return out, 2
    run_url = "%s/%s/actions/runs/%s" % (server, repo, run_id) if re.match(r"^\d+\Z", run_id) else ""

    bot_problem = switch.login_problem(BOT_VARIABLE, env)
    problem = (BOT_VARIABLE, bot_problem) if bot_problem else ((OWNER_VARIABLE, owner_problem) if owner_problem
                                                                else None)
    if problem:
        name, what = problem
        out["result"] = "cannot-run"
        out["reason"] = "%s %s" % (name, what)
        out["errors"].append(switch.login_message(name, what))
        title = cannot_run_title(name, what)
        try:
            existing = _find(title, "open", labels=[PAGE_LABEL], slug=slug)
            out["pages"].append(_open(title, cannot_run_body(name, what, n, owner, run_url), owner, existing,
                                      slug=slug))
        except (gh.GhError, github.Refused) as e:
            out["errors"].append("page not opened (%s)" % e)
            return out, 2
        return out, 1
    bot = switch.require_login(BOT_VARIABLE, env)

    try:
        f = facts(github.get_pr(n, slug))
    except (gh.GhError, github.Refused, AuditError) as e:
        out["errors"].append("cannot read pull request #%d (%s)" % (n, e))
        return out, 2
    if not f["merged"]:
        out["result"] = "not-merged"
        out["notes"].append("pull request #%d is not merged: nothing to audit" % n)
        return out, 0
    if f["base"] != f["default_branch"]:
        out["result"] = "not-main"
        out["notes"].append("pull request #%d was not merged into the default branch: nothing to audit" % n)
        return out, 0
    why, outcome = machine_reason(f, bot, owner), None
    # The machine-account parts of rules 1 to 3 need a machine account that is not you: on the
    # fallback (F10) MKT_BOT_LOGIN is your login, and your own merges, reviews and commits are not
    # the machine account's.
    machine_rules = not _same(bot, owner)
    unread = False   # a list the rules need could not be read whole: the run ends red (exit 2)

    # Rule 1's commit rule: a pull request that its author and branch do not make a machine-account
    # one still is, when it holds a commit by the machine account.
    if why is None and machine_rules:
        try:
            commits = github.list_pr_commits(n, slug)
        except (gh.GhError, github.Refused) as e:
            commits = None
            unread = True
            out["errors"].append("cannot read the commits of pull request #%d (%s)" % (n, e))
        if commits is not None:
            commits = commits if isinstance(commits, list) else []
            if f["commits"] is not None and len(commits) < f["commits"]:
                unread = True
                out["errors"].append("GitHub listed %d of the %d commits of pull request #%d: the commit rule "
                                     "cannot see the rest" % (len(commits), f["commits"], n))
            f["machine_commits"] = machine_commits(commits, bot)
            if f["machine_commits"]:
                why = "commit"
    if why is None:
        outcome = "owner" if _same(f["author"], owner) else "not-machine"
        out["notes"].append("pull request #%d is %s: no approval of yours to check" % (
            n, "yours" if outcome == "owner" else "not a machine-account pull request"))
        if not machine_rules:
            out["notes"].append("%s is your login (the fallback): a merge or review by it is yours" % BOT_VARIABLE)

    reviews, reviews_unread = None, False
    if why is not None or machine_rules:
        try:
            reviews = github.list_pr_reviews(n, slug) or []
        except (gh.GhError, github.Refused) as e:
            reviews_unread = True
            out["errors"].append("cannot read the reviews of pull request #%d (%s)" % (n, e))

    found = []  # (rule, title, body, body without paths or None), in the order of RULES
    if why is not None and reviews is not None:
        approved, reason, detail = check_reviews(reviews, owner, f["head_sha"], f["merged_at"])
        out["reason"] = reason
        if approved:
            outcome = "approved"
            out["notes"].append("pull request #%d: your approval on the merged head was submitted before the merge"
                                % n)
        else:
            found.append((UNAPPROVED, page_title(n),
                          page_body(n, f, why, reason, detail, owner, repo, server, run_url), None))
    # Rule 2: only you merge into main. merged_by that cannot be read counts as someone else.
    if machine_rules and _same(f["merged_by"], bot):
        found.append((MACHINE_MERGED, machine_merged_title(n),
                      machine_body(MACHINE_MERGED, n, f, [], bot, owner, repo, server, run_url), None))
    elif not _same(f["merged_by"], owner):
        found.append((OTHER_MERGED, other_merged_title(n),
                      other_merged_body(n, f, bot, owner, repo, server, run_url), None))
    if machine_rules and reviews is not None:
        mine = machine_reviews(reviews, bot)
        if mine:
            found.append((MACHINE_REVIEWED, machine_reviewed_title(n),
                          machine_body(MACHINE_REVIEWED, n, f, mine, bot, owner, repo, server, run_url), None))
        elif not _same(f["merged_by"], bot):
            out["notes"].append("pull request #%d: the machine account neither merged nor reviewed it" % n)
    # Rule 4: owner-only paths, on every merged pull request. Yours: the sensitive ones page, the rest go to the
    # daily digest. Not wholly yours (another author, or a machine-account pull request): any of them pages.
    mine = _same(f["author"], owner) and why is None
    quiet = []
    try:
        files = github.list_pr_files(n, slug)
    except (gh.GhError, github.Refused) as e:
        files = None
        unread = True
        out["errors"].append("cannot read the files of pull request #%d (%s)" % (n, e))
    if files is not None:
        files = files if isinstance(files, list) else []
        # The routine shapes (a wake or pause rename, the weekly scorecard) are left out; the count of listed
        # entries, which tells a cut list, still counts every entry.
        control = control_login(env)
        kept, left_out, inexact = routine_entries(files, f, why, control, base_blob=base_blobs(f, slug))
        _all, listed = owner_paths(files)
        changed, _kept = owner_paths(kept)
        if left_out:
            # A scorecard is added or modified, never renamed; a wake or pause is a rename.
            renames = len([e for e in left_out if e.get("status") == "renamed"])
            out["notes"].append("pull request #%d: rule 4 left out %s" % (n, (
                "%d wake or pause rename%s" % (renames, "" if renames == 1 else "s") if renames
                else "the weekly scorecard file")))
        if inexact:
            out["notes"].append("pull request #%d: %d rename%s of an agent file with no changed lines could not be "
                                "shown exact (the blob ids differ or could not be read): rule 4 counts %s" % (
                                    n, len(inexact), "" if len(inexact) == 1 else "s",
                                    "it" if len(inexact) == 1 else "them"))
        hint = not control and scorecard_shape(files, f, why)
        if hint:
            out["notes"].append("pull request #%d has the shape of the weekly scorecard, but %s is not set: it "
                                "counts as any other author's" % (n, CONTROL_VARIABLE))
        cut = f["changed_files"] if (f["changed_files"] is not None and listed < f["changed_files"]) else None
        if mine:
            loud = [p for p in changed if is_sensitive(p)]
            quiet = [p for p in changed if not is_sensitive(p)]
            if loud or cut is not None:
                found.append((OWNER_PATHS, owner_paths_title(n),
                              owner_paths_body(n, f, loud, listed, cut, owner, repo, server, run_url),
                              owner_paths_body(n, f, loud, listed, cut, owner, repo, server, run_url,
                                               show_paths=False)))
        elif changed or cut is not None:
            found.append((AGENT_OWNER_PATHS, agent_owner_paths_title(n),
                          agent_owner_paths_body(n, f, changed, listed, cut, bot, owner, repo, server, run_url,
                                                 scorecard_hint=hint, renames_hint=len(inexact)),
                          agent_owner_paths_body(n, f, changed, listed, cut, bot, owner, repo, server, run_url,
                                                 show_paths=False, scorecard_hint=hint, renames_hint=len(inexact))))
        if not changed and cut is None:
            out["notes"].append("pull request #%d changed no owner-only path" % n)

    # Rule 5: every required check was green on the merged head at the merge.
    red, why_unread = _red_checks(f, slug, out["notes"], control_login(env), n)
    if red or why_unread:
        if why_unread:
            unread = True
            out["errors"].append("the required checks of pull request #%d could not be read (%s)" % (n, why_unread))
        found.append((RED_CHECKS, red_checks_title(n),
                      red_checks_body(n, f, red, why_unread, bot, owner, repo, server, run_url), None))

    out["digest"] = None
    if quiet:
        _post_digest(out, n, f, quiet, slug)

    if not found:
        if reviews_unread or unread or out["errors"]:
            return out, 2
        out["result"] = outcome
        return out, 0

    out["result"] = "paged"
    out["findings"] = [rule for rule, _title, _body, _plain in found]
    try:
        existing = _existing([title for _rule, title, _body, _plain in found], f["merged_at"], slug)
    except (gh.GhError, github.Refused) as e:
        out["errors"].append("page not opened (%s)" % e)
        return out, 2
    for _rule, title, body, plain in found:
        try:
            try:
                out["pages"].append(_open(title, body, owner, existing.get(title), slug=slug))
            except github.Refused:
                if plain is None:
                    raise
                # A path tripped the PII scan of create_issue: the page goes out without the paths.
                out["notes"].append("%s: opened without the paths (the PII scan matched one)" % title)
                out["pages"].append(_open(title, plain, owner, None, slug=slug))
        except (gh.GhError, github.Refused) as e:
            out["errors"].append("page not opened: %s (%s)" % (title, e))
    return out, 2 if out["errors"] else 0


def _items(pages, key):
    """Join paginated pages: list pages, or object pages holding a list under key."""
    found = []
    for page in pages if isinstance(pages, list) else [pages]:
        if isinstance(page, dict) and isinstance(page.get(key), list):
            found.extend(x for x in page[key] if isinstance(x, dict))
        elif isinstance(page, dict):
            found.append(page)
        elif isinstance(page, list):
            found.extend(x for x in page if isinstance(x, dict))
    return found


def _red_checks(f, slug, notes, control="", number=None):
    """(red contexts, why unread) for rule 5 of pull request number. why unread is '' when the checks were read."""
    base = f["base"] or "main"
    try:
        rules = gh.get(gh.repo_path("rules/branches/%s" % base, slug), params={"per_page": 100}, paginate=True)
        required = required_contexts(_items(rules, "rules"))
    except gh.GhError as e:
        fallback = FALLBACK_CONTEXTS.get(_PACK.id)
        if e.status not in (403, 404):
            return [], "the rules of %s: HTTP %s" % (base, e.status or "unknown")
        if not fallback:
            return [], "the rules of %s answer HTTP %s and the %s pack names no fallback list" % (
                base, e.status, _PACK.id)
        notes.append("the rules of %s answer HTTP %s (GitHub Free): the pack's checks stand in: %s" % (
            base, e.status, ", ".join(fallback)))
        required = [(c, ACTIONS_APP_ID) for c in fallback]
    if not required:
        notes.append("no required check on %s" % base)
        return [], ""
    sha = f["head_sha"]
    try:
        runs = _items(gh.get(gh.repo_path("commits/%s/check-runs" % sha, slug),
                             params={"per_page": 100, "filter": "all"}, paginate=True), "check_runs")
        statuses = _items(gh.get(gh.repo_path("commits/%s/statuses" % sha, slug), params={"per_page": 100},
                                 paginate=True), "statuses")
    except gh.GhError as e:
        return [], "the check runs or statuses of the head: HTTP %s" % (e.status or "unknown")
    def app_of(slug):
        try:
            app = gh.get("apps/%s" % slug)
        except gh.GhError as e:
            if e.status in (403, 404) and control and slug.lower() == control:
                notes.append("the app %s could not be read (HTTP %s); its statuses count as the control App's "
                             "(%s)" % (slug, e.status, CONTROL_VARIABLE))
                return None
            notes.append("the app %s could not be read (HTTP %s): its statuses do not count" % (slug, e.status or "?"))
            return 0
        app_id = app.get("id") if isinstance(app, dict) else None
        return app_id if isinstance(app_id, int) and not isinstance(app_id, bool) else 0

    app_bots = pinned_app_bots(required, statuses, f["merged_at"], app_of, control)
    red = red_contexts(required, runs, statuses, f["merged_at"], app_bots, pr=number, notes=notes)
    if not red:
        notes.append("every required check was green on the merged head at the merge")
    return red, ""


def _post_digest(out, n, f, paths, slug):
    """Add pull request n to the day's digest issue of rule 4 (one issue a day, no label, no @mention; one comment
    per pull request, reused by a re-run)."""
    day = f["merged_at"][:10]
    title = digest_title(day)
    marker = "<!-- merge-audit-digest-%d -->" % n
    try:
        existing = _find(title, "all", since=day + "T00:00:00Z", slug=slug)
        if existing is not None:
            number = existing.get("number")
        else:
            number = (github.create_issue(title, digest_body(day), slug=slug) or {}).get("number")
        try:
            github.upsert_comment(number, marker, digest_comment(n, f, paths), slug=slug)
        except github.Refused:
            out["notes"].append("%s: the comment went out without the paths (the PII scan matched one)" % title)
            github.upsert_comment(number, marker, digest_comment(n, f, paths, show_paths=False), slug=slug)
        out["digest"] = {"title": title, "number": number}
    except (gh.GhError, github.Refused) as e:
        out["errors"].append("digest not written: %s (%s)" % (title, e))


def _summary(lines):
    path = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    except OSError:
        pass


def main(argv=None):
    ap = argparse.ArgumentParser(prog="merge_audit.py",
                                 description="Page when a machine-account pull request merged without your approval, "
                                             "anyone but you merged, the machine account reviewed, or your "
                                             "own pull request changed owner-only paths.")
    ap.add_argument("--pr", required=True, help="the merged pull request's number")
    ap.add_argument("--repo", default=None, help="owner/repo (default: GITHUB_REPOSITORY)")
    args = ap.parse_args(argv)
    res, code = run(args.pr, slug=args.repo)
    sys.stdout.write(json.dumps(res) + "\n")
    lines = ["merge-audit: pull request #%s: %s" % (res["pr"], res["result"] or "error")]
    for page in res.get("pages") or []:
        lines.append("merge-audit: page #%s %s%s" % (page.get("number"), page.get("title"),
                                                     " (already there)" if page.get("reused") else ""))
    for e in res["errors"]:
        sys.stderr.write("merge_audit.py: %s\n" % e)
        if code == 1:
            print("::error title=merge audit cannot run::%s" % e)
    _summary(lines)
    return code


if __name__ == "__main__":
    sys.exit(main())
