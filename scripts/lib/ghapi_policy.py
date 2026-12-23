"""gh api allowlist for doer and control sessions. See docs/CONTRACTS.md section 10.

check(args, slug, repo_root, cwd=None) -> (allowed, rule, reason)

args are the words after "gh api", already split by lib.bash_policy. The function
is pure: it reads nothing but the file system metadata of @file and --input paths.

Endpoint: repos/<slug>/... or repos/{owner}/{repo}/... (leading slash optional).
The query string is ignored for matching. Method: -X/--method, else POST when any
field or --input is present, else GET.

Allowed (what the skills' own commands call directly, plus reads and comments):
    GET    any path of this repository except secrets, keys, hooks, environments,
           rulesets, collaborators, invitations, variables, actions/**,
           dependabot/** and codespaces/**, and except a read of the branch data
           (a ref, sha, branch, base or head value that names it, a path segment such as
           branches/data or compare/main...data, a matching-refs prefix of heads/data):
           a session reads a snapshot only with scripts/read_snapshot.sh (CONTRACTS.md 21)
    POST   issues/<n>/comments        (field body only)
Pull requests and labels are written only inside the reviewed script
scripts/open_pr.sh, which calls gh itself. Git data and refs (git/blobs, git/trees,
git/commits, git/refs) are never written through gh api: a session writes them with
git push only (its own claude/ branches, and the lock ref inside scripts/lock.sh,
COMPAT.md item 232). A session cannot call these endpoints directly.
DOER_LABELS are the labels open_pr.sh may set (the marketing pack's labels.doer; doer_labels()
gives the active pack's list).
Everything else is denied.
"""

import os
import re
from urllib.parse import unquote

from . import pack as _pack
from . import paths

__all__ = ["check", "parse", "RULE", "DOER_LABELS", "doer_labels", "reads_data_branch"]

RULE = "bash-gh"

_VALUE_FLAGS = {
    "-X": "method", "--method": "method",
    "-f": "raw", "--raw-field": "raw",
    "-F": "typed", "--field": "typed",
    "-H": "header", "--header": "header",
    "-q": "jq", "--jq": "jq",
    "-t": "template", "--template": "template",
    "--input": "input",
}
_BOOL_FLAGS = ("--paginate", "--slurp", "-i", "--include", "--silent")
_METHODS = ("GET", "POST", "PATCH")
_HEADERS = ("accept", "x-github-api-version")

_SEGMENT = re.compile(r"^[A-Za-z0-9_.-]+$")
_QUERY = re.compile(r"^[A-Za-z0-9_.~=,%+/:-]*$")
_KEY = re.compile(r"^[A-Za-z0-9_]+(\[[A-Za-z0-9_]*\])*$")
_JQ_ENV = re.compile(r"(?<![A-Za-z0-9_])(env|ENV|input_filename|\$__loc__)(?![A-Za-z0-9_])")

# GET is denied when the first segment after repos/<o>/<r>/ is one of these ...
_READ_DENY_FIRST = ("actions", "dependabot", "codespaces", "secret-scanning")
# ... or when any segment is one of these (except inside contents/...).
_READ_DENY_ANY = (
    "secrets", "keys", "hooks", "environments", "rulesets",
    "collaborators", "invitations", "variables",
)
# The labels a doer may set (docs/CONTRACTS.md section 11), only through
# scripts/open_pr.sh. promotion, gate, overturned, page, stale and integrity are the
# owner's and the control workflows'.
DOER_LABELS = ("T2", "T3", "friday-batch", "memory", "plan", "duplicate", "report", "directive")


# The branch data holds the vendor snapshots (docs/CONTRACTS.md section 21). The names GitHub resolves to
# it, the query and field names that take a ref, and the path segments that may not name it.
DATA_BRANCH = "data"
_DATA_NAMES = ("data", "heads/data", "refs/heads/data")
_REF_KEYS = ("ref", "sha", "branch", "base", "head", "commit_sha", "from_branch", "target_commitish")


def _names_data(value):
    """True when a ref value names the branch data: data, heads/data, refs/heads/data (any letter
    case, URL-decoded), alone, as one side of a compare range, on either side of a colon (owner:data,
    data:path), or with ~n, ^n or @{...} after it (data~0, data^0)."""
    v = unquote(str(value or "")).strip().lower()
    for part in re.split(r"\.{2,3}", v):
        for side in part.lstrip("^").split(":"):
            for stop in ("~", "^", "@{"):
                i = side.find(stop)
                if i >= 0:
                    side = side[:i]
            if side in _DATA_NAMES:
                return True
    return False


def reads_data_branch(segs, query, fields=()):
    """True when a GET names the branch data in its query, its fields or its path. contents/ and
    readme/ paths name files of a branch, so only their ref decides there."""
    for kv in str(query or "").split("&"):
        k, _, v = kv.partition("=")
        if unquote(k).lower() in _REF_KEYS and _names_data(v):
            return True
    for _kind, k, v in fields:
        if k.split("[", 1)[0].lower() in _REF_KEYS and _names_data(v):
            return True
    if segs and segs[0].lower() in ("contents", "readme"):
        return False
    if any(_names_data(s) for s in segs[1:]):
        return True
    if len(segs) >= 2 and segs[0] == "git" and segs[1] == "matching-refs":
        prefix = "/".join(segs[2:]).lower()
        if "heads/data".startswith(prefix):
            return True
    return False


def doer_labels(pack=None):
    """The labels a doer may set through open_pr.sh: the pack's labels.doer."""
    return tuple((pack or _pack.active()).doer_labels)


def _deny(reason):
    return (False, RULE, reason)


def parse(args):
    """Return (parsed, error). parsed: dict with method, endpoint, fields, headers, input, jq."""
    out = {"method": None, "endpoint": None, "fields": [], "headers": [],
           "input": None, "jq": [], "template": [], "flags": []}
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--":
            return None, "'--' is not allowed in gh api"
        name, value, has_value = a, None, False
        if a.startswith("--") and "=" in a:
            name, value = a.split("=", 1)
            has_value = True
        if name in _VALUE_FLAGS:
            if not has_value:
                if i + 1 >= len(args):
                    return None, "flag %s needs a value" % name
                value = args[i + 1]
                i += 2
            else:
                if not name.startswith("--"):
                    return None, "flag %s must be followed by its value as a separate word" % name
                i += 1
            kind = _VALUE_FLAGS[name]
            if kind == "method":
                if out["method"] is not None:
                    return None, "give the method once"
                out["method"] = value
            elif kind in ("raw", "typed"):
                if "=" not in value:
                    return None, "a field must look like key=value"
                k, v = value.split("=", 1)
                if not _KEY.match(k):
                    return None, "field name %r is not allowed" % k[:40]
                out["fields"].append((kind, k, v))
            elif kind == "header":
                out["headers"].append(value)
            elif kind == "input":
                if out["input"] is not None:
                    return None, "give --input once"
                out["input"] = value
            elif kind == "jq":
                out["jq"].append(value)
            elif kind == "template":
                out["template"].append(value)
            continue
        if has_value:
            return None, "flag %s is not allowed" % name[:40]
        if a in _BOOL_FLAGS:
            out["flags"].append(a)
            i += 1
            continue
        if a.startswith("-") and a != "-":
            return None, "flag %s is not allowed in gh api" % a[:40]
        if out["endpoint"] is not None:
            return None, "gh api takes exactly one endpoint"
        out["endpoint"] = a
        i += 1
    if out["endpoint"] is None:
        return None, "gh api needs an endpoint"
    return out, None


def _repo_rest(endpoint, slug):
    """Return the path after repos/<owner>/<repo> ('' for the repo itself), or (None, reason)."""
    e = endpoint[1:] if endpoint.startswith("/") else endpoint
    if "://" in e or e.startswith("/"):
        return None, "full URLs are not allowed"
    if "#" in e:
        return None, "fragments are not allowed in the endpoint"
    path, _, query = e.partition("?")
    if not _QUERY.match(query):
        return None, "the query string holds characters that are not allowed"
    segs = path.split("/")
    if len(segs) < 3 or segs[0] != "repos":
        return None, "the endpoint must start with repos/<owner>/<repo>/ (graphql and other APIs are not allowed)"
    owner, repo, rest = segs[1], segs[2], segs[3:]
    this_repo = owner == "{owner}" and repo == "{repo}"
    if not this_repo and slug:
        so, _, sr = slug.partition("/")
        this_repo = owner.lower() == so.lower() and repo.lower() == sr.lower()
    if not this_repo:
        return None, "only this repository (repos/%s/... or repos/{owner}/{repo}/...) is allowed" % (slug or "<owner>/<repo>")
    for s in rest:
        if not _SEGMENT.match(s) or s in (".", ".."):
            return None, "the endpoint path holds an empty, relative or unusual segment"
    return "/".join(rest), None


def _file_ok(p, repo_root, cwd, pk=None):
    """True when p is a repo-relative file under the doer-writable paths."""
    if not p or p == "-" or p.startswith("/") or p.startswith("~"):
        return False
    if cwd and repo_root and os.path.realpath(cwd) != os.path.realpath(repo_root):
        return False
    rel = paths.normalize(p)
    if rel is None or not paths.is_doer_writable(rel, pack=pk):
        return False
    if repo_root:
        root = os.path.realpath(repo_root)
        real = os.path.realpath(os.path.join(root, rel))
        if not real.startswith(root + os.sep):
            return False
        if not paths.is_doer_writable(os.path.relpath(real, root).replace(os.sep, "/"), pack=pk):
            return False
    return True


def _only_keys(parsed, allowed):
    for _, k, _ in parsed["fields"]:
        base = k.split("[", 1)[0]
        if base not in allowed:
            return "field %s is not allowed on this endpoint" % base
    return None


def check(args, slug, repo_root, cwd=None, pack=None):
    parsed, err = parse(args)
    if err:
        return _deny(err)

    for h in parsed["headers"]:
        m = re.match(r"^([A-Za-z0-9-]+)\s*:", h)
        if not m or m.group(1).lower() not in _HEADERS:
            return _deny("only the Accept and X-GitHub-Api-Version headers are allowed")
    for q in parsed["jq"]:
        if _JQ_ENV.search(q):
            return _deny("jq expressions may not read the environment")
    for kind, k, v in parsed["fields"]:
        if kind == "typed" and v.startswith("@") and not _file_ok(v[1:], repo_root, cwd, pack):
            return _deny("-F %s=@file must name a repo-relative file under the doer-writable paths" % k)
    if parsed["input"] is not None and not _file_ok(parsed["input"], repo_root, cwd, pack):
        return _deny("--input must name a repo-relative file under the doer-writable paths")

    method = parsed["method"]
    if method is None:
        method = "POST" if (parsed["fields"] or parsed["input"] is not None) else "GET"
    if method not in _METHODS:
        return _deny("method %s is not allowed (GET, POST and PATCH only, in capitals)" % method[:10])

    rest, err = _repo_rest(parsed["endpoint"], slug)
    if err:
        return _deny(err)
    segs = rest.split("/") if rest else []

    if method == "GET":
        query = parsed["endpoint"].partition("?")[2]
        if reads_data_branch(segs, query, parsed["fields"]):
            return _deny("the branch %s holds vendor snapshots: read one only with scripts/read_snapshot.sh "
                         "<vendor> <date> (docs/CONTRACTS.md section 21)" % DATA_BRANCH)
        if segs and segs[0] == "contents":
            return (True, "", "")
        if segs and segs[0].lower() in _READ_DENY_FIRST:
            return _deny("reading %s/ is not allowed" % segs[0])
        for s in segs:
            if s.lower() in _READ_DENY_ANY:
                return _deny("reading %s is not allowed" % s)
        return (True, "", "")

    if method == "POST":
        if re.match(r"^issues/[0-9]+/comments$", rest):
            err = _only_keys(parsed, ("body",))
            return _deny(err) if err else (True, "", "")
        if rest == "pulls" or rest.startswith("pulls/"):
            return _deny("open pull requests with scripts/open_pr.sh, not gh api")
        if re.match(r"^issues/[0-9]+/labels$", rest):
            return _deny("labels are set by scripts/open_pr.sh only")
        if rest.startswith("git/"):
            return _deny("git data and refs are written by git push only (scripts/lock.sh pushes the lock ref)")
        return _deny("POST %s is not in the gh api allowlist" % (rest or "<repo>"))

    # PATCH: nothing is patched through gh api; scripts/lock.sh moves its lock ref with git push.
    return _deny("PATCH %s is not in the gh api allowlist" % (rest or "<repo>"))
