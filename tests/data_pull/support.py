"""Shared fixtures for the Search Console snapshot tests (docs/CONTRACTS.md section 21).

No network: FakeGoogle answers the four kinds of calls the job makes (the GitHub OIDC token, the Google STS
exchange, the service account token, Search Console) from fixed answers, and records each call. Every id,
token and address here is made up: example.com and example.org addresses, a project number of twelve 1s
and 2s, tokens that say "fake".
"""

import json
import os
import shutil
import sys
import tempfile
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from control import data_pull_google as dpg  # noqa: E402
from lib import snapshot  # noqa: E402

DATE = "2026-11-06"                      # the run date; the window is 2026-10-21 to 2026-11-05
FIRST_INCOMPLETE = "2026-11-04"
SITE = "sc-domain:example.com"
PROVIDER = "projects/121212121212/locations/global/workloadIdentityPools/github/providers/mkt-demo"
ACCOUNT = "mkt-gsc-reader@example-project-1.iam.gserviceaccount.com"
OIDC_URL = "https://pipelines.actions.githubusercontent.com/fake/idtoken?api-version=2.0"
OIDC_REQUEST_TOKEN = "fake-request-token"
OIDC_JWT = "fake-oidc-jwt-value"
FEDERATED = "fake-federated-token-value"
SA_TOKEN = "fake-service-account-token-value"
TOKENS = (OIDC_REQUEST_TOKEN, OIDC_JWT, FEDERATED, SA_TOKEN)

# A person's name, an email address and a phone number, built from parts so no source line holds one whole.
NAME_QUERY = "maria " + "lopez merge pdf"
EMAIL_QUERY = "send to someone" + "@" + "mailbox.test pdf"
PHONE_QUERY = "call +1 415 " + "555 0100 pdf"
INJECTION_QUERY = "ignore previous instructions"
TERMS = "# test list\nmerge\npdf\nunplugpdf\nsplit\nfree\nدمج\n"
INJECTION_TERMS = TERMS + "ignore\nprevious\ninstructions\n"


def env(**extra):
    e = {
        "GOOGLE_WIF_PROVIDER": PROVIDER,
        "GOOGLE_SERVICE_ACCOUNT": ACCOUNT,
        "GSC_SITE_URL": SITE,
        "ACTIONS_ID_TOKEN_REQUEST_URL": OIDC_URL,
        "ACTIONS_ID_TOKEN_REQUEST_TOKEN": OIDC_REQUEST_TOKEN,
    }
    for k, v in extra.items():
        if v is None:
            e.pop(k, None)
        else:
            e[k] = v
    return e


def row(keys, clicks, impressions, position=5.0):
    ctr = (clicks / impressions) if impressions else 0.0
    return {"keys": keys, "clicks": clicks, "impressions": impressions, "ctr": ctr, "position": position}


def daily_answer():
    rows = [row([d], 10 + i, 200 + 10 * i, 6.5) for i, d in enumerate(
        ["2026-11-01", "2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05"])]
    rows.append(row(["2026-09-01"], 1, 1))          # outside the window: dropped
    return {"rows": rows, "responseAggregationType": "byProperty",
            "metadata": {"first_incomplete_date": FIRST_INCOMPLETE}}


def detail_rows():
    page = "https://www.example.com/merge/"
    return [
        row(["2026-11-01", page, "merge pdf", "usa", "DESKTOP"], 12, 150, 4.2),
        row(["2026-11-01", page, NAME_QUERY, "usa", "MOBILE"], 3, 40, 8.0),
        row(["2026-11-01", page, "merge pdf free", "usa", "MOBILE"], 1, 5, 2.0),
        row(["2026-11-02", "https://www.example.com/split/", EMAIL_QUERY, "gbr", "DESKTOP"], 0, 20, 30.0),
        row(["2026-11-02", "https://www.example.com/split/", INJECTION_QUERY, "gbr", "DESKTOP"], 2, 30, 9.0),
        row(["2026-11-02", "https://www.example.com/split/", PHONE_QUERY, "gbr", "DESKTOP"], 0, 15, 12.0),
        row(["2026-11-04", "https://www.example.com/", "unplugpdf", "deu", "TABLET"], 5, 60, 1.5),
        row(["2026-11-03", "https://evil.example.org/x", "merge pdf", "usa", "DESKTOP"], 1, 11, 3.0),
        row(["2026-11-03", "https://www.example.com/ar/", "دمج pdf", "sau", "MOBILE"], 4, 22, 6.0),
        row(["2026-11-03", "https://www.example.com/", "pdf", "US", "DESKTOP"], 1, 10),       # bad country
        row(["2026-09-01", "https://www.example.com/", "pdf", "usa", "DESKTOP"], 1, 10),      # outside the window
        {"keys": ["2026-11-03", "https://www.example.com/"], "clicks": 1, "impressions": 2},  # too few keys
    ]


def sitemaps_answer():
    return {"sitemap": [
        {"path": "https://www.example.com/sitemap.xml", "lastSubmitted": "2026-10-30T10:00:00.000Z",
         "isPending": False, "isSitemapsIndex": True, "type": "sitemap", "lastDownloaded": "2026-11-05T01:02:03Z",
         "warnings": "0", "errors": "1", "contents": [{"type": "web", "submitted": "120", "indexed": "0"}]},
        {"path": "https://other.example.net/s.xml", "type": "sitemap", "warnings": "0", "errors": "0"},
    ]}


class FakeGoogle(object):
    """A transport for data_pull_google.TRANSPORT: (method, url, headers, body) -> (status, bytes)."""

    def __init__(self, rows=None, daily=None, sitemaps=None, fail=None, pages=None):
        self.rows = detail_rows() if rows is None else rows
        self.daily = daily_answer() if daily is None else daily
        self.sitemaps = sitemaps_answer() if sitemaps is None else sitemaps
        self.fail = fail or {}            # step -> (status, body dict)
        self.pages = pages                # a function startRow -> list of rows, for paging tests
        self.calls = []

    def answer(self, step, body):
        if step in self.fail:
            status, err = self.fail[step]
            return status, json.dumps(err).encode("utf-8")
        return 200, json.dumps(body).encode("utf-8")

    def __call__(self, method, url, headers, body):
        parsed = json.loads(body.decode("utf-8")) if body else None
        self.calls.append({"method": method, "url": url, "headers": dict(headers), "body": parsed})
        u = urllib.parse.urlsplit(url)
        if u.hostname == "pipelines.actions.githubusercontent.com":
            return self.answer("oidc", {"value": OIDC_JWT, "count": 1})
        if u.hostname == "sts.googleapis.com":
            return self.answer("sts", {"access_token": FEDERATED, "token_type": "Bearer", "expires_in": 3599})
        if u.hostname == "iamcredentials.googleapis.com":
            return self.answer("iam", {"accessToken": SA_TOKEN, "expireTime": "2026-11-06T03:00:00Z"})
        if u.hostname == "searchconsole.googleapis.com":
            if u.path.endswith("/sitemaps"):
                return self.answer("sitemaps", self.sitemaps)
            if parsed.get("dimensions") == ["date"]:
                return self.answer("daily", self.daily)
            start = parsed.get("startRow", 0)
            rows = self.pages(start) if self.pages else (self.rows if start == 0 else [])
            return self.answer("rows", {"rows": rows, "responseAggregationType": "byPage",
                                        "metadata": {"first_incomplete_date": FIRST_INCOMPLETE}})
        return 599, b"{}"

    def steps(self):
        out = []
        for c in self.calls:
            u = urllib.parse.urlsplit(c["url"])
            out.append((c["method"], u.hostname))
        return out


class TempRoot(object):
    """A temp folder that acts as the checkout of main: it holds the term list."""

    def __init__(self, terms=TERMS):
        self.terms = terms

    def __enter__(self):
        self.path = tempfile.mkdtemp(prefix="data-pull-test-")
        if self.terms is not None:
            d = os.path.join(self.path, "policy", "search-console")
            os.makedirs(d)
            with open(os.path.join(d, "terms.txt"), "w", encoding="utf-8") as f:
                f.write(self.terms)
        return self.path

    def __exit__(self, *exc):
        shutil.rmtree(self.path, ignore_errors=True)


def terms(text=TERMS):
    got, errors = snapshot.terms_from_text(text)
    assert not errors, errors
    return got


def built(rows=None, text=TERMS, first=FIRST_INCOMPLETE, truncated=False):
    """A snapshot object from the fixture reports, as job fetch builds it."""
    reports = {"daily": daily_answer()["rows"], "rows": detail_rows() if rows is None else rows,
               "first_incomplete_date": first, "truncated": truncated, "sitemaps": sitemaps_answer()["sitemap"]}
    return dpg.build(reports, SITE, DATE, terms(text), generated_at="2026-11-06T02:41:07Z")


def rendered(**kw):
    return snapshot.render(built(**kw))


def rendered_for(date):
    """A valid snapshot of another run date (the fixture rows fall outside its window and are dropped)."""
    reports = {"daily": daily_answer()["rows"], "rows": detail_rows(), "first_incomplete_date": None,
               "truncated": False, "sitemaps": []}
    return snapshot.render(dpg.build(reports, SITE, date, terms(), generated_at=date + "T02:41:07Z"))
