#!/usr/bin/env python3
"""Thin wrapper over the gh CLI for the control workflows (docs/CONTRACTS.md section 16).

    from control import gh
    prs = gh.api(gh.repo_path("pulls"), params={"state": "open", "per_page": 100}, paginate=True)
    gh.api(gh.repo_path("statuses/" + sha), method="POST", body={"state": "pending", ...})

- Runs `gh api` as a subprocess. The binary is $GH_BIN when set (tests), else `gh` on PATH.
  gh reads GH_TOKEN (or GITHUB_TOKEN) from the environment; this module never reads, prints
  or logs a token.
- A request body goes to gh as JSON on stdin (`--input -`). The response comes back parsed:
  JSON by default, text with raw=True, None for an empty response (204).
- paginate=True passes --paginate. gh prints one JSON value per page; list pages are joined
  into one list, object pages come back as a list of objects.
- Retries with exponential backoff on HTTP 5xx, 429, a 403 whose message names a rate limit
  (the secondary rate limit), and timeouts. The base delay is $MKT_GH_BACKOFF_SECONDS
  (default 2; tests set 0).
- Any failure raises GhError with .status (an int, or None when no HTTP status is known),
  .method, .path (without the query string) and GitHub's one-line message. Request and
  response bodies never enter an error or a log line.

CLI (for debugging and one-off workflow steps; prints the JSON response):

    python3 scripts/control/gh.py GET 'repos/{repo}/pulls?state=open' --paginate
    python3 scripts/control/gh.py POST 'repos/{repo}/issues/12/comments' --body-file body.json

`{repo}` is replaced by owner/repo (GITHUB_REPOSITORY, else the origin remote).
"""

import json
import os
import re
import subprocess
import sys
import time
from urllib.parse import urlencode

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import REPO_ROOT  # noqa: E402
from lib import repo as repo_lib  # noqa: E402

__all__ = [
    "GhError", "api", "graphql", "get", "post", "patch", "put", "delete", "repo", "repo_path",
    "DEFAULT_RETRIES", "DEFAULT_TIMEOUT",
]

DEFAULT_RETRIES = 3
DEFAULT_TIMEOUT = 60
MAX_BACKOFF = 60.0
METHODS = ("GET", "POST", "PATCH", "PUT", "DELETE")

_STATUS = re.compile(r"\(HTTP (\d{3})\)")
_PATH_OK = re.compile(r"^[A-Za-z0-9_.~/%:@,;=+!*'()&?\[\]-]+\Z")
_HEADER_OK = re.compile(r"^[A-Za-z0-9-]{1,64}: [ -~]{1,256}\Z")


class GhError(Exception):
    """A gh api call failed. status is the HTTP status (int) or None."""

    def __init__(self, status, method, path, message):
        self.status = status
        self.method = method
        self.path = path
        self.message = message
        where = ("%s %s" % (method, path)).strip()
        what = ("HTTP %d" % status) if status else "no HTTP status"
        super(GhError, self).__init__("gh api %s failed: %s%s" % (where or "?", what,
                                                                   (": " + message) if message else ""))

    @property
    def conflict(self):
        """True for 409 and 422: the precondition or validation failed."""
        return self.status in (409, 422)


def _short(text, n=200):
    s = " ".join(str(text).split())
    return s if len(s) <= n else s[: n - 3] + "..."


def repo(slug=None):
    """owner/repo: the argument, GITHUB_REPOSITORY, else the origin remote. Raises GhError."""
    if slug:
        if not re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z", slug):
            raise GhError(None, "", "", "not an owner/repo slug")
        return slug
    found = repo_lib.repo_slug(REPO_ROOT)
    if not found:
        raise GhError(None, "", "", "cannot tell owner/repo (set GITHUB_REPOSITORY)")
    return found


def repo_path(suffix, slug=None):
    """'repos/<owner>/<repo>/<suffix>'."""
    return "repos/%s/%s" % (repo(slug), suffix.lstrip("/"))


def _query(params):
    if not params:
        return ""
    pairs = []
    for k, v in params.items():
        if v is None:
            continue
        if isinstance(v, bool):
            v = "true" if v else "false"
        pairs.append((k, str(v)))
    return urlencode(pairs)


def _check_path(path):
    p = (path or "").lstrip("/")
    low = p.lower()
    if not p or low.startswith("http") or "://" in p or low.split("?")[0] == "graphql":
        raise GhError(None, "", "", "the API path must be a REST path such as repos/<owner>/<repo>/...")
    if not _PATH_OK.match(p) or ".." in p.split("?")[0].split("/"):
        raise GhError(None, "", "", "the API path holds characters that are not allowed")
    return p


def _backoff_base():
    raw = os.environ.get("MKT_GH_BACKOFF_SECONDS", "")
    try:
        v = float(raw) if raw.strip() else 2.0
    except ValueError:
        v = 2.0
    return max(0.0, v)


def _sleep(seconds):
    if seconds > 0:
        time.sleep(seconds)


def _parse_values(text):
    """Parse one or more concatenated JSON values (gh --paginate prints one per page)."""
    dec = json.JSONDecoder()
    values = []
    i = 0
    n = len(text)
    while True:
        while i < n and text[i] in " \t\r\n":
            i += 1
        if i >= n:
            break
        value, i = dec.raw_decode(text, i)
        values.append(value)
    return values


def _retryable(status, message):
    if status is None:
        return True  # a timeout or a dropped connection
    if status >= 500 or status == 429:
        return True
    if status == 403 and "rate limit" in message.lower():
        return True
    return False


def _error_message(stdout, stderr):
    """GitHub's one-line message: the 'message' field of the error body, else gh's stderr line."""
    try:
        values = _parse_values(stdout)
        if values and isinstance(values[-1], dict) and isinstance(values[-1].get("message"), str):
            return _short(values[-1]["message"])
    except ValueError:
        pass
    for line in stderr.splitlines():
        line = line.strip()
        if line.startswith("gh: "):
            return _short(_STATUS.sub("", line[4:]).strip())
    return ""


def api(path, method="GET", body=None, params=None, headers=None, paginate=False, raw=False,
        retries=None, timeout=DEFAULT_TIMEOUT, _graphql=False):
    """Call `gh api` and return the parsed response. Raises GhError.

    path: a REST path such as 'repos/acme/mkt/pulls' (no host). params: a dict appended as
    the query string. body: any JSON value, sent on stdin. headers: a dict of extra headers.
    A GraphQL query goes through graphql(), never through this path.
    """
    method = (method or "GET").upper()
    if method not in METHODS:
        raise GhError(None, method, "", "unsupported method")
    p = "graphql" if _graphql else _check_path(path)
    q = _query(params)
    if q:
        p = p + ("&" if "?" in p else "?") + q
    bare = p.split("?")[0]
    cmd = [os.environ.get("GH_BIN") or "gh", "api", "--method", method, p,
           "-H", "Accept: application/vnd.github+json", "-H", "X-GitHub-Api-Version: 2022-11-28"]
    for k, v in (headers or {}).items():
        h = "%s: %s" % (k, v)
        if not _HEADER_OK.match(h):
            raise GhError(None, method, bare, "a request header is not allowed")
        cmd += ["-H", h]
    data = None
    if body is not None:
        cmd += ["--input", "-"]
        data = json.dumps(body).encode("utf-8")
    if paginate:
        cmd.append("--paginate")
    retries = DEFAULT_RETRIES if retries is None else max(0, int(retries))
    attempt = 0
    while True:
        status = None
        message = ""
        try:
            proc = subprocess.run(cmd, input=data if data is not None else b"",
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        except subprocess.TimeoutExpired:
            message = "timed out after %d seconds" % timeout
        except OSError as e:
            raise GhError(None, method, bare, "gh could not run (%s)" % e.__class__.__name__)
        else:
            out = proc.stdout.decode("utf-8", "replace")
            if proc.returncode == 0:
                return _result(out, raw, paginate, method, bare)
            err = proc.stderr.decode("utf-8", "replace")
            m = _STATUS.search(err)
            status = int(m.group(1)) if m else None
            message = _error_message(out, err)
            if status is None:
                # gh failed before any HTTP exchange (auth, network): not worth a retry
                # unless it names a timeout or a connection problem.
                low = err.lower()
                if not any(w in low for w in ("timeout", "timed out", "connection", "eof", "reset")):
                    raise GhError(None, method, bare, message or "gh exited with status %d" % proc.returncode)
        if attempt >= retries or not _retryable(status, message):
            raise GhError(status, method, bare, message)
        _sleep(min(MAX_BACKOFF, _backoff_base() * (2 ** attempt)))
        attempt += 1


def _result(out, raw, paginate, method, path):
    if raw:
        return out
    if not out.strip():
        return None
    try:
        values = _parse_values(out)
    except ValueError:
        raise GhError(None, method, path, "the response is not JSON")
    if not paginate:
        if len(values) != 1:
            raise GhError(None, method, path, "expected one JSON value, got %d" % len(values))
        return values[0]
    if all(isinstance(v, list) for v in values):
        joined = []
        for v in values:
            joined.extend(v)
        return joined
    return values


def graphql(query, variables=None, **kw):
    """One GraphQL read (`gh api graphql`), for what the REST API cannot tell, such as who edited an
    issue (eng-request-guard). Returns the response's data. Raises GhError on an HTTP error and when
    the response holds errors. Control workflows only: sessions cannot run this file."""
    out = api("graphql", method="POST", body={"query": query, "variables": variables or {}}, _graphql=True, **kw)
    if not isinstance(out, dict) or out.get("errors") or not isinstance(out.get("data"), dict):
        raise GhError(None, "POST", "graphql", "the GraphQL response holds errors or no data")
    return out["data"]


def get(path, **kw):
    return api(path, method="GET", **kw)


def post(path, body=None, **kw):
    return api(path, method="POST", body=body if body is not None else {}, **kw)


def patch(path, body=None, **kw):
    return api(path, method="PATCH", body=body if body is not None else {}, **kw)


def put(path, body=None, **kw):
    return api(path, method="PUT", body=body if body is not None else {}, **kw)


def delete(path, **kw):
    return api(path, method="DELETE", **kw)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="gh.py", description="Call gh api and print the JSON response.")
    ap.add_argument("method", choices=METHODS)
    ap.add_argument("path", help="REST path; {repo} is replaced by owner/repo")
    ap.add_argument("--body-file", help="JSON file sent as the request body")
    ap.add_argument("--paginate", action="store_true")
    ap.add_argument("--raw", action="store_true", help="print the response as text")
    args = ap.parse_args(argv)
    try:
        path = args.path.replace("{repo}", repo()) if "{repo}" in args.path else args.path
        body = None
        if args.body_file:
            with open(args.body_file, encoding="utf-8") as f:
                body = json.load(f)
        result = api(path, method=args.method, body=body, paginate=args.paginate, raw=args.raw)
    except GhError as e:
        sys.stderr.write("gh.py: %s\n" % e)
        return 2
    except (OSError, ValueError) as e:
        sys.stderr.write("gh.py: cannot read the body file (%s)\n" % e.__class__.__name__)
        return 2
    if args.raw:
        sys.stdout.write(result or "")
    elif result is not None:
        sys.stdout.write(json.dumps(result, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
