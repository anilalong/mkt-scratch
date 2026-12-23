#!/usr/bin/env python3
"""The Search Console snapshot job, no model (docs/CONTRACTS.md section 21; .github/workflows/data-pull-google.yml).

Job fetch (Actions environment data-google, id-token: write, no secret, no App token):

    data_pull_google.py require              exit 0 only when MKT_DATA_GOOGLE_ENABLED is exactly `true` and the
                                             run is on refs/heads/main (RUN_REF); else one ::error:: line, exit 1
    data_pull_google.py fetch --out DIR [--date YYYY-MM-DD]
        1. Checks the three variables of data-google: GOOGLE_WIF_PROVIDER, GOOGLE_SERVICE_ACCOUNT, GSC_SITE_URL
           (the same checks as the Owner Desk catalog).
        2. Gets a short Google token with no long-lived key (Workload Identity Federation): the GitHub OIDC
           token of this job (audience: the provider), exchanged at sts.googleapis.com, then a 10-minute
           access token of the service account with the one scope webmasters.readonly from
           iamcredentials.googleapis.com. The provider's attribute condition decides who gets a token (the
           Cloud Shell commands of `cloud-shell` below).
        3. Reads fixed reports for the last 16 days up to yesterday (UTC): searchAnalytics.query by date, and by
           date, page, query, country and device (dataState all, so first_incomplete_date marks the days that
           are not final), and the sitemap list.
        4. Keeps only the named fields. Query text stays only when every word is on
           policy/search-console/terms.txt (one number of 1 to 4 digits may stand beside the words; numbers
           alone never pass) and its row has at least 10 impressions (plan decision M15); every
           other query is summed into one "(other)" row. A page or sitemap address with personal data, with a
           query (?) or a fragment (#) or another odd shape, or outside the property, becomes "(other)" too.
        5. Writes DIR/gsc.json (lib.snapshot.render) and prints counts, never a value or a token.

Job commit (Actions environment control, the mkt-control App token in GH_TOKEN, no Google token):

    data_pull_google.py check --dir DIR [--date YYYY-MM-DD]
        Validates DIR/gsc.json again with the term list of this checkout of main: the shape, the M15 rule on
        every kept query, no personal data. Exit 1 on any error; nothing is written.
    data_pull_google.py commit --dir DIR [--date YYYY-MM-DD]
        The check, then one commit on the branch data (created as a branch with no history on the first run):
        data/gsc/<date>.json, and data/gsc/<date>.json.flag in the .flag format of scripts/fetch_untrusted.sh
        when lib.injection finds an instruction-like pattern (an old flag of that date is removed when the
        new text has none). Git data API only (blobs, a tree, a commit, a fast-forward ref update). The same
        content again is "unchanged" and writes nothing.

Owner tool, prints only:

    data_pull_google.py cloud-shell --project-id ID --project-number N --repo OWNER/NAME --repo-id N
                                    [--pool github] [--provider NAME] [--account mkt-gsc-reader]
        The Google Cloud Shell commands of runbooks/search-console.md step 3, with the provider's attribute
        condition: this repository (name and id), refs/heads/main, this workflow file on main, the environment
        data-google and the events schedule and workflow_dispatch.

Exit codes: 0 done (or unchanged), 1 refused by a check (nothing written), 2 error (Google, GitHub, files,
usage). Output names fields, counts and HTTP statuses, never a token, a variable's value or a body.
"""

import argparse
import datetime
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import REPO_ROOT  # noqa: E402
from control import data_branch, gh  # noqa: E402
from lib import pii, snapshot  # noqa: E402

__all__ = [
    "SWITCH", "VARIABLES", "ENVIRONMENT", "WORKFLOW", "SCOPE", "WINDOW_DAYS", "PAGE_ROWS", "MAX_PAGES",
    "Refused", "Failed", "check_variables", "provider_condition", "attribute_mapping", "cloud_shell",
    "google_token", "fetch", "build", "check_dir", "commit", "main",
]

SWITCH = "MKT_DATA_GOOGLE_ENABLED"
ENVIRONMENT = "data-google"
WORKFLOW = ".github/workflows/data-pull-google.yml"
VENDOR = "gsc"
OUT_NAME = "gsc.json"
# The checks of the Owner Desk catalog (plans/mcp-reads-plan.md Part B, B2): the job refuses what the Desk refuses.
VARIABLES = {
    "GOOGLE_WIF_PROVIDER": re.compile(
        r"^projects/[0-9]{1,20}/locations/global/workloadIdentityPools/[a-z0-9-]{4,32}/providers/[a-z0-9-]{4,32}\Z"),
    "GOOGLE_SERVICE_ACCOUNT": re.compile(
        r"^[a-z][a-z0-9-]{4,28}[a-z0-9]@[a-z][a-z0-9-]{4,28}[a-z0-9]\.iam\.gserviceaccount\.com\Z"),
    "GSC_SITE_URL": re.compile(r"^(sc-domain:[a-z0-9.-]{1,253}|https?://[a-z0-9.-]{1,253}(/[A-Za-z0-9._~%-]+)*/)\Z"),
}
SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
STS_URL = "https://sts.googleapis.com/v1/token"
IAM_URL = "https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/%s:generateAccessToken"
GSC_BASE = "https://searchconsole.googleapis.com/webmasters/v3/sites/%s"
GOOGLE_HOSTS = ("sts.googleapis.com", "iamcredentials.googleapis.com", "searchconsole.googleapis.com")
OIDC_HOST_SUFFIX = ".actions.githubusercontent.com"
WINDOW_DAYS = 16
PAGE_ROWS = 25000
MAX_PAGES = 4
TIMEOUT = 30
MAX_ANSWER = 32 * 1024 * 1024
DIMENSIONS = ["date", "page", "query", "country", "device"]
COMMIT_PREFIX = "data-pull-google: "
MAX_WRITE_TRIES = data_branch.MAX_WRITE_TRIES


class Refused(Exception):
    """A check failed; nothing is fetched or written. Exit 1."""


class Failed(Exception):
    """Google, GitHub or a file failed. Exit 2."""


def _clean(text, limit=200):
    """One printable ASCII line, for a status word or an error message Google wrote."""
    s = re.sub(r"[^ -~]", " ", str(text or ""))
    s = " ".join(s.split())
    return s[:limit]


def _error(message):
    print("::error::" + _clean(message, 400))


# --------------------------------------------------------------------------- the switch

def require(environ=None):
    env = os.environ if environ is None else environ
    if env.get(SWITCH) != "true":
        raise Refused("%s is not exactly true: the Search Console snapshot is off (runbooks/search-console.md)"
                      % SWITCH)
    if env.get("RUN_REF") != "refs/heads/main":
        raise Refused("run data-pull-google from main (Use workflow from: main)")


def check_variables(environ=None):
    """{name: value} of the three data-google variables, or Refused naming the bad ones (never a value)."""
    env = os.environ if environ is None else environ
    bad, out = [], {}
    for name, rx in VARIABLES.items():
        value = env.get(name) or ""
        if not rx.match(value):
            bad.append(name)
        out[name] = value
    if bad:
        raise Refused("set the variable%s %s of the environment %s (runbooks/search-console.md step 5): "
                      "unset or not of the expected form" % ("" if len(bad) == 1 else "s", ", ".join(bad),
                                                             ENVIRONMENT))
    return out


# --------------------------------------------------------------------------- HTTP

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "redirect refused", headers, fp)


def _urllib_transport(method, url, headers, body):
    """(status, bytes). No redirect is followed."""
    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with opener.open(req, timeout=TIMEOUT) as resp:
            data = resp.read(MAX_ANSWER + 1)
            if len(data) > MAX_ANSWER:
                raise Failed("%s %s: the answer is larger than %d bytes"
                             % (method, urllib.parse.urlsplit(url).hostname, MAX_ANSWER))
            return resp.status, data
    except urllib.error.HTTPError as e:
        try:
            data = e.read(65536)
        except Exception:  # noqa: BLE001
            data = b""
        return e.code, data
    except (urllib.error.URLError, OSError) as e:
        raise Failed("%s %s: no answer (%s)" % (method, urllib.parse.urlsplit(url).hostname, _clean(type(e).__name__)))


# Tests replace this with a fake: transport(method, url, headers, body) -> (status, bytes).
TRANSPORT = _urllib_transport


def _host_ok(url, oidc_host=None):
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or "@" in parts.netloc:
        return False
    host = (parts.hostname or "").lower()
    return host in GOOGLE_HOSTS or (oidc_host is not None and host == oidc_host)


def _call(what, method, url, headers=None, body=None, oidc_host=None):
    """The parsed JSON answer of one HTTPS call to an allowed host. Failed with the HTTP status and the
    status word or error code of the answer, never the body."""
    if not _host_ok(url, oidc_host):
        raise Failed("%s: refused a call to a host that is not allowed" % what)
    data = None
    h = dict(headers or {})
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        h["Content-Type"] = "application/json"
    status, raw = TRANSPORT(method, url, h, data)
    try:
        parsed = json.loads(raw.decode("utf-8")) if raw else None
    except (ValueError, UnicodeDecodeError):
        parsed = None
    if not 200 <= int(status) < 300:
        detail = ""
        if isinstance(parsed, dict):
            err = parsed.get("error")
            if isinstance(err, dict):
                detail = "%s: %s" % (_clean(err.get("status"), 40), _clean(err.get("message"), 200))
            elif isinstance(err, str):
                detail = "%s: %s" % (_clean(err, 40), _clean(parsed.get("error_description"), 200))
        raise Failed("%s: HTTP %s%s" % (what, int(status), (" " + detail) if detail else ""))
    if not isinstance(parsed, (dict, list)):
        raise Failed("%s: the answer is not JSON" % what)
    return parsed


def _mask(value):
    """Ask the runner to hide the value in every later log line (a token is never printed otherwise)."""
    if value and os.environ.get("GITHUB_ACTIONS") == "true":
        print("::add-mask::" + value)


# --------------------------------------------------------------------------- the Google token

def google_token(variables, environ=None):
    """A 10-minute access token of the service account, scope webmasters.readonly, through the job's
    GitHub OIDC token and the Workload Identity Federation provider. No key file, no secret."""
    env = os.environ if environ is None else environ
    req_url = env.get("ACTIONS_ID_TOKEN_REQUEST_URL") or ""
    req_token = env.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN") or ""
    parts = urllib.parse.urlsplit(req_url)
    oidc_host = (parts.hostname or "").lower()
    if not req_url or not req_token or parts.scheme != "https" or not oidc_host.endswith(OIDC_HOST_SUFFIX):
        raise Refused("no GitHub OIDC token for this job: the job needs permissions id-token: write")
    provider = variables["GOOGLE_WIF_PROVIDER"]
    audience = "https://iam.googleapis.com/" + provider
    sep = "&" if parts.query else "?"
    oidc = _call("GitHub OIDC token", "GET", req_url + sep + urllib.parse.urlencode({"audience": audience}),
                 {"Authorization": "Bearer " + req_token, "Accept": "application/json"}, oidc_host=oidc_host)
    jwt = oidc.get("value") if isinstance(oidc, dict) else None
    if not isinstance(jwt, str) or not jwt:
        raise Failed("GitHub OIDC token: the answer has no token")
    _mask(jwt)
    sts = _call("Google STS token exchange", "POST", STS_URL, body={
        "audience": "//iam.googleapis.com/" + provider,
        "grantType": "urn:ietf:params:oauth:grant-type:token-exchange",
        "requestedTokenType": "urn:ietf:params:oauth:token-type:access_token",
        "scope": "https://www.googleapis.com/auth/cloud-platform",
        "subjectTokenType": "urn:ietf:params:oauth:token-type:jwt",
        "subjectToken": jwt,
    })
    federated = sts.get("access_token") if isinstance(sts, dict) else None
    if not isinstance(federated, str) or not federated:
        raise Failed("Google STS token exchange: the answer has no token")
    _mask(federated)
    account = variables["GOOGLE_SERVICE_ACCOUNT"]
    iam = _call("Google service account token", "POST", IAM_URL % urllib.parse.quote(account, safe="@."),
                {"Authorization": "Bearer " + federated}, body={"scope": [SCOPE], "lifetime": "600s"})
    token = iam.get("accessToken") if isinstance(iam, dict) else None
    if not isinstance(token, str) or not token:
        raise Failed("Google service account token: the answer has no token")
    _mask(token)
    return token


# --------------------------------------------------------------------------- reading Search Console

def window(date):
    """(start, end): the 16 days that end the day before the snapshot date."""
    d = datetime.date.fromisoformat(date)
    end = d - datetime.timedelta(days=1)
    start = end - datetime.timedelta(days=WINDOW_DAYS - 1)
    return start.isoformat(), end.isoformat()


def _site_base(site):
    return GSC_BASE % urllib.parse.quote(site, safe="")


def _query(token, site, body, what):
    return _call(what, "POST", _site_base(site) + "/searchAnalytics/query",
                 {"Authorization": "Bearer " + token}, body=body)


def fetch_reports(token, site, start, end):
    """{"daily": [...], "rows": [...], "first_incomplete_date": d|None, "truncated": bool, "sitemaps": [...]}
    as the API gives them (rows with keys), before any filter."""
    base = {"startDate": start, "endDate": end, "type": "web", "dataState": "all"}
    daily = _query(token, site, dict(base, dimensions=["date"], rowLimit=WINDOW_DAYS + 5),
                   "Search Console daily totals")
    first = _first_incomplete(daily)
    rows, truncated = [], False
    for page in range(MAX_PAGES):
        got = _query(token, site, dict(base, dimensions=DIMENSIONS, rowLimit=PAGE_ROWS, startRow=page * PAGE_ROWS),
                     "Search Console rows (page %d)" % (page + 1))
        batch = got.get("rows") if isinstance(got, dict) else None
        batch = batch if isinstance(batch, list) else []
        rows.extend(batch)
        first = first or _first_incomplete(got)
        if len(batch) < PAGE_ROWS:
            break
    else:
        truncated = True
    maps = _call("Search Console sitemaps", "GET", _site_base(site) + "/sitemaps", {"Authorization": "Bearer " + token})
    daily_rows = daily.get("rows") if isinstance(daily, dict) else None
    return {"daily": daily_rows if isinstance(daily_rows, list) else [], "rows": rows, "first_incomplete_date": first,
            "truncated": truncated, "sitemaps": (maps.get("sitemap") or []) if isinstance(maps, dict) else []}


def _first_incomplete(answer):
    meta = answer.get("metadata") if isinstance(answer, dict) else None
    if not isinstance(meta, dict):
        return None
    for key in ("first_incomplete_date", "firstIncompleteDate"):
        v = meta.get(key)
        if isinstance(v, str) and snapshot.DATE.match(v):
            return v
    return None


# --------------------------------------------------------------------------- the filter (M15) and the snapshot

def _int(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v if v >= 0 else None
    if isinstance(v, float) and v >= 0 and v == int(v):
        return int(v)
    if isinstance(v, str) and re.match(r"^[0-9]{1,12}\Z", v):
        return int(v)
    return None


def _num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
        return None
    return float(v)


def _final(date, first):
    return first is None or date < first


def _metrics(clicks, impressions, weighted_position):
    ctr = round(clicks / impressions, 4) if impressions else 0.0
    position = round(weighted_position / impressions, 2) if impressions else 0.0
    return ctr, position


def _time(v):
    if v is None:
        return None
    return v if isinstance(v, str) and snapshot._TIME.match(v) else None


def build(reports, site, date, terms, generated_at=None):
    """The snapshot object (lib.snapshot schema 1) from the raw reports. Only named fields enter it."""
    start, end = window(date)
    first = reports.get("first_incomplete_date")
    counts = {"api_rows": 0, "rows": 0, "queries_kept": 0, "queries_other": 0, "pages_other": 0, "rows_invalid": 0,
              "truncated": bool(reports.get("truncated")), "sitemaps_other": 0}
    daily = []
    for r in reports.get("daily") or []:
        if not isinstance(r, dict):
            continue
        keys = r.get("keys")
        d = keys[0] if isinstance(keys, list) and len(keys) == 1 else None
        clicks, imps, ctr, pos = _int(r.get("clicks")), _int(r.get("impressions")), _num(r.get("ctr")), \
            _num(r.get("position"))
        if not (isinstance(d, str) and snapshot.DATE.match(d) and start <= d <= end) or None in (clicks, imps, ctr, pos) \
                or ctr > 1:
            continue
        daily.append({"date": d, "clicks": clicks, "impressions": imps, "ctr": round(ctr, 4), "position": round(pos, 2),
                      "final": _final(d, first)})
    daily.sort(key=lambda x: x["date"])
    merged = {}
    for r in reports.get("rows") or []:
        counts["api_rows"] += 1
        keys = r.get("keys") if isinstance(r, dict) else None
        if not isinstance(keys, list) or len(keys) != len(DIMENSIONS):
            counts["rows_invalid"] += 1
            continue
        d, page, query, country, device = keys
        clicks, imps, pos = _int(r.get("clicks")), _int(r.get("impressions")), _num(r.get("position"))
        if not (isinstance(d, str) and snapshot.DATE.match(d) and start <= d <= end) or None in (clicks, imps, pos) \
                or not (isinstance(country, str) and re.match(r"^[a-z]{3}\Z", country)) \
                or device not in ("DESKTOP", "MOBILE", "TABLET"):
            counts["rows_invalid"] += 1
            continue
        if not snapshot.page_allowed(page, site):
            page = snapshot.OTHER
            counts["pages_other"] += 1
        if snapshot.query_allowed(query, terms, imps):
            query = snapshot.canonical_query(query)
            counts["queries_kept"] += 1
        else:
            query = snapshot.OTHER
            counts["queries_other"] += 1
        key = (d, page, query, country, device)
        acc = merged.setdefault(key, [0, 0, 0.0])
        acc[0] += clicks
        acc[1] += imps
        acc[2] += pos * imps
    rows = []
    for (d, page, query, country, device), (clicks, imps, wpos) in sorted(merged.items()):
        ctr, pos = _metrics(clicks, imps, wpos)
        rows.append({"date": d, "page": page, "query": query, "country": country, "device": device,
                     "clicks": clicks, "impressions": imps, "ctr": min(ctr, 1.0), "position": pos,
                     "final": _final(d, first)})
    maps = []
    for s in (reports.get("sitemaps") or [])[:200]:
        if not isinstance(s, dict):
            continue
        path = s.get("path")
        if not snapshot.page_allowed(path, site):
            path = snapshot.OTHER
            counts["sitemaps_other"] += 1
        contents = []
        for c in (s.get("contents") or [])[:20]:
            if not isinstance(c, dict):
                continue
            ctype = c.get("type") if isinstance(c.get("type"), str) and re.match(r"^[a-z]{1,20}\Z", c.get("type")) \
                else "other"
            contents.append({"type": ctype, "submitted": _int(c.get("submitted")) or 0,
                             "indexed": _int(c.get("indexed")) or 0})
        stype = s.get("type") if s.get("type") in snapshot._SITEMAP_TYPES else ""
        maps.append({"path": path, "type": stype, "last_submitted": _time(s.get("lastSubmitted")),
                     "last_downloaded": _time(s.get("lastDownloaded")), "is_pending": s.get("isPending") is True,
                     "is_index": s.get("isSitemapsIndex") is True, "warnings": _int(s.get("warnings")) or 0,
                     "errors": _int(s.get("errors")) or 0, "contents": contents})
    maps.sort(key=lambda m: (m["path"], m["type"]))
    now = generated_at or datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).strftime(
        "%Y-%m-%dT%H:%M:%SZ")
    obj = {
        "vendor": VENDOR, "schema": 1, "site": site, "snapshot_date": date, "generated_at": now,
        "start_date": start, "end_date": end, "data_state": "all", "first_incomplete_date": first,
        "filter": {"rule": snapshot.RULE_TEXT, "min_impressions": snapshot.MIN_IMPRESSIONS, "terms": len(terms),
                   "terms_sha256": snapshot.terms_digest(terms)},
        "counts": counts, "daily": daily, "rows": [], "sitemaps": maps,
    }
    rows, cut = _fit_rows(rows, len(snapshot.render(obj).encode("utf-8")))
    counts["truncated"] = counts["truncated"] or cut
    counts["rows"] = len(rows)
    obj["rows"] = rows
    return obj


# Room for the few bytes the header gains when the rows go in (the counts, "[" and "]" lines).
_FIT_MARGIN = 4096


def _fit_rows(rows, base_bytes):
    """(rows, cut): the rows (sorted by date) without those of the oldest days, when that is needed to keep
    the snapshot at most snapshot.MAX_ROWS rows and snapshot.MAX_BYTES bytes. The newest days always stay
    (a cut at the end of the list would drop them, and an oversize snapshot would fail the job); the daily
    totals keep every day."""
    count, size = {}, {}
    for r in rows:
        d = r["date"]
        count[d] = count.get(d, 0) + 1
        size[d] = size.get(d, 0) + len(snapshot.dump(r).encode("utf-8")) + 6   # 4 spaces, the comma, the line end
    total_rows, total_bytes = len(rows), base_bytes + _FIT_MARGIN + sum(size.values())
    dropped = set()
    for d in sorted(count):
        if total_rows <= snapshot.MAX_ROWS and total_bytes <= snapshot.MAX_BYTES:
            break
        dropped.add(d)
        total_rows -= count[d]
        total_bytes -= size[d]
    if not dropped:
        return rows, False
    return [r for r in rows if r["date"] not in dropped], True


def read_terms(root=None):
    """The product-term list from this checkout (main). A missing file is an empty list: no query text is kept."""
    path = os.path.join(root or REPO_ROOT, *snapshot.TERMS_PATH.split("/"))
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        return frozenset()
    except (OSError, UnicodeDecodeError):
        raise Failed("%s cannot be read" % snapshot.TERMS_PATH)
    terms, errors = snapshot.terms_from_text(text)
    if errors:
        raise Refused("%s: %s" % (snapshot.TERMS_PATH, "; ".join(errors[:5])))
    return terms


def _today():
    return datetime.datetime.now(datetime.timezone.utc).date().isoformat()


def fetch(out_dir, date=None, environ=None, root=None):
    variables = check_variables(environ)
    terms = read_terms(root)
    date = date or _today()
    start, end = window(date)
    token = google_token(variables, environ)
    reports = fetch_reports(token, variables["GSC_SITE_URL"], start, end)
    obj = build(reports, variables["GSC_SITE_URL"], date, terms)
    text = snapshot.render(obj)
    errors = snapshot.validate(VENDOR, text, terms=terms, date=date)
    if errors:
        raise Failed("the snapshot does not pass its own check: %s" % "; ".join(errors[:3]))
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, OUT_NAME), "w", encoding="utf-8") as f:
        f.write(text)
    c = obj["counts"]
    print("snapshot %s: %d days, %d rows from %d API rows; queries kept %d, summed into (other) %d; pages (other) %d; "
          "invalid rows %d; truncated %s; sitemaps %d; first incomplete date %s; terms %d"
          % (date, len(obj["daily"]), c["rows"], c["api_rows"], c["queries_kept"], c["queries_other"],
             c["pages_other"], c["rows_invalid"], "yes" if c["truncated"] else "no", len(obj["sitemaps"]),
             obj["first_incomplete_date"] or "none", len(terms)))
    return obj


# --------------------------------------------------------------------------- check and commit

def _read_out(directory):
    path = os.path.join(directory, OUT_NAME)
    names = sorted(os.listdir(directory)) if os.path.isdir(directory) else []
    if names != [OUT_NAME]:
        raise Refused("the artifact must hold %s and nothing else" % OUT_NAME)
    if os.path.islink(path) or not os.path.isfile(path):
        raise Refused("%s is not a plain file" % OUT_NAME)
    if os.path.getsize(path) > snapshot.MAX_BYTES:
        raise Refused("%s is larger than %d bytes" % (OUT_NAME, snapshot.MAX_BYTES))
    with open(path, "rb") as f:
        raw = f.read()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise Refused("%s is not UTF-8" % OUT_NAME)


def check_dir(directory, date=None, root=None):
    """(text, date): the artifact's snapshot after every check, with the term list of this checkout."""
    text = _read_out(directory)
    terms = read_terms(root)
    try:
        obj = json.loads(text)
    except ValueError:
        raise Refused("%s is not JSON" % OUT_NAME)
    got = obj.get("snapshot_date") if isinstance(obj, dict) else None
    if date is not None and got != date:
        raise Refused("the snapshot is not of %s" % date)
    if not (isinstance(got, str) and snapshot.DATE.match(got)):
        raise Refused("the snapshot has no date")
    today = datetime.datetime.now(datetime.timezone.utc).date()
    if abs((datetime.date.fromisoformat(got) - today).days) > 1 and date is None:
        raise Refused("the snapshot date is not today")
    errors = snapshot.validate(VENDOR, text, terms=terms, date=got)
    if errors:
        raise Refused("the snapshot fails its check: %s" % "; ".join(errors[:5]))
    return text, got


def commit(directory, date=None, root=None):
    """One commit on the branch data with the snapshot and its flag (control.data_branch.write, the one
    writer of that branch). Returns a result dict."""
    text, date = check_dir(directory, date, root)
    try:
        return data_branch.write(VENDOR, date, text, COMMIT_PREFIX)
    except data_branch.Failed as e:
        raise Failed(str(e))


# --------------------------------------------------------------------------- Cloud Shell commands

def attribute_mapping():
    return ",".join([
        "google.subject=assertion.sub", "attribute.repository=assertion.repository",
        "attribute.repository_id=assertion.repository_id", "attribute.ref=assertion.ref",
        "attribute.workflow_ref=assertion.workflow_ref", "attribute.environment=assertion.environment",
        "attribute.event_name=assertion.event_name",
    ])


def provider_condition(repo, repo_id):
    """The attribute condition of the provider: only this workflow on main, in data-google, started by its
    schedule or by Run workflow, in this repository (name and id). A condition on the repository and the ref
    only would also pass any other workflow on main, such as a pull_request_target job."""
    if not re.match(r"^[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}\Z", str(repo)) or not re.match(r"^[0-9]{1,20}\Z",
                                                                                              str(repo_id)):
        raise Refused("--repo is OWNER/NAME and --repo-id the repository's number")
    return ("assertion.repository_id == '%s' && assertion.repository == '%s' && assertion.ref == 'refs/heads/main' "
            "&& assertion.workflow_ref == '%s/%s@refs/heads/main' && assertion.environment == '%s' "
            "&& assertion.event_name in ['schedule', 'workflow_dispatch']"
            % (repo_id, repo, repo, WORKFLOW, ENVIRONMENT))


def cloud_shell(project_id, project_number, repo, repo_id, pool="github", provider=None, account="mkt-gsc-reader"):
    """The Cloud Shell commands, as text. Every value is checked first: the text is pasted into a shell."""
    provider = provider or repo.split("/", 1)[-1].lower()[:32]
    checks = (
        (project_id, r"^[a-z][a-z0-9-]{4,28}[a-z0-9]\Z", "--project-id"),
        (project_number, r"^[0-9]{1,20}\Z", "--project-number"),
        (pool, r"^[a-z0-9-]{4,32}\Z", "--pool"),
        (provider, r"^[a-z0-9-]{4,32}\Z", "--provider"),
        (account, r"^[a-z][a-z0-9-]{4,28}[a-z0-9]\Z", "--account"),
    )
    for value, rx, flag in checks:
        if not re.match(rx, str(value or "")):
            raise Refused("%s is not of the form Google Cloud takes" % flag)
    condition = provider_condition(repo, repo_id)
    email = "%s@%s.iam.gserviceaccount.com" % (account, project_id)
    resource = "projects/%s/locations/global/workloadIdentityPools/%s/providers/%s" % (project_number, pool, provider)
    member = ("principal://iam.googleapis.com/projects/%s/locations/global/workloadIdentityPools/%s/subject/"
              "repo:%s:environment:%s" % (project_number, pool, repo, ENVIRONMENT))
    lines = [
        "gcloud config set project %s" % project_id,
        "gcloud services enable searchconsole.googleapis.com iam.googleapis.com iamcredentials.googleapis.com "
        "sts.googleapis.com cloudresourcemanager.googleapis.com",
        "gcloud iam service-accounts create %s --display-name=\"Search Console reader, no key\"" % account,
        "gcloud iam workload-identity-pools create %s --location=global --display-name=\"GitHub Actions\"" % pool,
        "gcloud iam workload-identity-pools providers create-oidc %s --location=global --workload-identity-pool=%s "
        "--issuer-uri=\"https://token.actions.githubusercontent.com\" --attribute-mapping=\"%s\" "
        "--attribute-condition=\"%s\"" % (provider, pool, attribute_mapping(), condition),
        "gcloud iam service-accounts add-iam-policy-binding %s --role=roles/iam.workloadIdentityUser "
        "--member=\"%s\"" % (email, member),
        "# The check: send the output of the next three commands to Claude. The key list must be empty.",
        "gcloud iam workload-identity-pools providers describe %s --location=global --workload-identity-pool=%s "
        "--format=\"value(name,attributeCondition)\"" % (provider, pool),
        "gcloud iam service-accounts get-iam-policy %s --format=json" % email,
        "gcloud iam service-accounts keys list --iam-account=%s --managed-by=user" % email,
        "# The values for the environment data-google:",
        "#   GOOGLE_WIF_PROVIDER    %s" % resource,
        "#   GOOGLE_SERVICE_ACCOUNT %s" % email,
    ]
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- CLI

def main(argv=None):
    ap = argparse.ArgumentParser(prog="data_pull_google.py")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("require")
    p = sub.add_parser("fetch")
    p.add_argument("--out", required=True)
    p.add_argument("--date")
    for name in ("check", "commit"):
        p = sub.add_parser(name)
        p.add_argument("--dir", required=True)
        p.add_argument("--date")
    p = sub.add_parser("cloud-shell")
    p.add_argument("--project-id", required=True)
    p.add_argument("--project-number", required=True)
    p.add_argument("--repo", required=True)
    p.add_argument("--repo-id", required=True)
    p.add_argument("--pool", default="github")
    p.add_argument("--provider")
    p.add_argument("--account", default="mkt-gsc-reader")
    args = ap.parse_args(argv)
    date = getattr(args, "date", None)
    if date is not None and not snapshot.DATE.match(date):
        _error("--date is YYYY-MM-DD")
        return 2
    try:
        if args.cmd == "require":
            require()
            print("%s is on and the run is on main" % SWITCH)
        elif args.cmd == "fetch":
            fetch(args.out, date)
        elif args.cmd == "check":
            _text, got = check_dir(args.dir, date)
            print("ok: the %s snapshot passes its check" % got)
        elif args.cmd == "commit":
            commit(args.dir, date)
        elif args.cmd == "cloud-shell":
            sys.stdout.write(cloud_shell(args.project_id, args.project_number, args.repo, args.repo_id, args.pool,
                                         args.provider, args.account))
        else:
            ap.print_usage(sys.stderr)
            return 2
    except Refused as e:
        _error(str(e))
        return 1
    except (Failed, gh.GhError) as e:
        _error(str(e))
        return 2
    except OSError as e:
        _error("file error: %s" % (e.strerror or type(e).__name__))
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
