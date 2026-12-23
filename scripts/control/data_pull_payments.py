#!/usr/bin/env python3
"""The payments snapshot job, no model (docs/CONTRACTS.md section 28; .github/workflows/data-pull-payments.yml).

Job fetch (Actions environment data-payments, whose only secret is the read-only key; no App token):

    data_pull_payments.py require            exit 0 only when MKT_DATA_PAYMENTS_ENABLED is exactly `true` and the
                                             run is on refs/heads/main (RUN_REF); else one ::error:: line, exit 1
    data_pull_payments.py fetch --out DIR [--date YYYY-MM-DD]
        1. Checks the settings of data-payments: the variable PAYMENTS_TOOL names an adapter of
           scripts/control/payments/, and the secret PAYMENTS_API_KEY is set. The fake adapter is refused on
           GitHub Actions: it reads no payment tool.
        2. Asks the adapter for the records of the 35 days that end the day before the run date (UTC). The
           adapter reaches the network only through this script's one HTTPS function: its own hosts, no
           redirect, and an error names the HTTP status, never a body.
        3. Keeps eight fields of a record and no other: date, plan, country, currency, gross, refunds, payments,
           refund_count. Sums the records of one day, plan, country and currency. A country with fewer than 3
           payments in the window is summed into "(other)". No customer id, email or order id has a key.
        4. Writes DIR/pay.json (lib.snapshot.render) and prints counts, never an amount, a plan or the key.

Job commit (Actions environment control, the mkt-control App token in GH_TOKEN, no payments key):

    data_pull_payments.py check --dir DIR [--date YYYY-MM-DD]
        Validates DIR/pay.json again in this checkout of main: the keys and their order, the window, the
        country rule, the daily totals, no personal data. Exit 1 on any error; nothing is written.
    data_pull_payments.py commit --dir DIR [--date YYYY-MM-DD]
        The check, then one commit on the branch data (control.data_branch.write): data/pay/<date>.json, and
        its .flag when lib.injection finds an instruction-like pattern. The same content again is "unchanged".

Exit codes: 0 done (or unchanged), 1 refused by a check (nothing written), 2 error (the vendor, GitHub, files,
usage). Output names fields, counts and HTTP statuses, never the key, a variable's value, a body or an amount.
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

from control import data_branch, gh, payments  # noqa: E402
from lib import snapshot  # noqa: E402

__all__ = [
    "SWITCH", "ENVIRONMENT", "WORKFLOW", "VENDOR", "OUT_NAME", "TOOL_VARIABLE", "KEY_SECRET", "COMMIT_PREFIX",
    "Refused", "Failed", "require", "settings", "build", "fetch", "check_dir", "commit", "main",
]

SWITCH = "MKT_DATA_PAYMENTS_ENABLED"
ENVIRONMENT = "data-payments"
WORKFLOW = ".github/workflows/data-pull-payments.yml"
VENDOR = "pay"
OUT_NAME = "pay.json"
TOOL_VARIABLE = "PAYMENTS_TOOL"
KEY_SECRET = "PAYMENTS_API_KEY"
COMMIT_PREFIX = "data-pull-payments: "
TIMEOUT = 30
MAX_ANSWER = 32 * 1024 * 1024
_TOOL = re.compile(r"^[a-z][a-z0-9_]{0,30}\Z")
# A key is printable ASCII with no space. The form says nothing about the tool; it only refuses an empty or
# pasted-with-a-line-break value before any call.
_KEY = re.compile(r"^[\x21-\x7e]{8,512}\Z")


class Refused(Exception):
    """A check failed; nothing is fetched or written. Exit 1."""


class Failed(Exception):
    """The vendor, GitHub or a file failed. Exit 2."""


def _clean(text, limit=200):
    """One printable ASCII line."""
    s = re.sub(r"[^ -~]", " ", str(text or ""))
    return " ".join(s.split())[:limit]


def _error(message):
    print("::error::" + _clean(message, 400))


# --------------------------------------------------------------------------- the switch and the settings

def require(environ=None):
    env = os.environ if environ is None else environ
    if env.get(SWITCH) != "true":
        raise Refused("%s is not exactly true: the payments snapshot is off (runbooks/payments.md)" % SWITCH)
    if env.get("RUN_REF") != "refs/heads/main":
        raise Refused("run data-pull-payments from main (Use workflow from: main)")


def settings(environ=None):
    """(adapter module, key) from the environment data-payments, or Refused naming what is wrong (never a value)."""
    env = os.environ if environ is None else environ
    tool = env.get(TOOL_VARIABLE) or ""
    if not _TOOL.match(tool):
        raise Refused("set the variable %s of the environment %s (runbooks/payments.md): unset or not a tool slug"
                      % (TOOL_VARIABLE, ENVIRONMENT))
    try:
        adapter = payments.load(tool)
    except payments.AdapterError:
        raise Refused("no adapter for the payment tool that %s names; this checkout holds: %s. A real adapter is "
                      "built for the first product that names its tool (runbooks/payments.md)"
                      % (TOOL_VARIABLE, ", ".join(payments.ADAPTERS)))
    if adapter.TEST_ONLY and env.get("GITHUB_ACTIONS") == "true":
        raise Refused("the %s adapter reads no payment tool and is for tests only; leave %s off until the adapter "
                      "of your tool exists (runbooks/payments.md)" % (adapter.SLUG, SWITCH))
    key = env.get(KEY_SECRET) or ""
    if not _KEY.match(key):
        raise Refused("set the secret %s of the environment %s (runbooks/payments.md): unset or not of the "
                      "expected form" % (KEY_SECRET, ENVIRONMENT))
    return adapter, key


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
                raise Failed("%s: the answer is larger than %d bytes" % (method, MAX_ANSWER))
            return resp.status, data
    except urllib.error.HTTPError as e:
        code = e.code
        e.close()               # the body of an error answer is never read
        return code, b""
    except (urllib.error.URLError, OSError) as e:
        raise Failed("%s: no answer (%s)" % (method, _clean(type(e).__name__)))


# Tests replace this with a fake vendor: transport(method, url, headers, body) -> (status, bytes).
TRANSPORT = _urllib_transport


def _host_ok(url, hosts):
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or "@" in parts.netloc:
        return False
    try:
        port = parts.port
    except ValueError:
        return False
    return (parts.hostname or "").lower() in hosts and port in (None, 443)


def caller(adapter):
    """The one HTTPS function an adapter gets: call(what, method, url, headers=None, body=None) -> parsed JSON.
    Only the adapter's own hosts, over HTTPS, with no redirect. Failed names the step and the HTTP status; the
    body of an error answer is never read, because a vendor may repeat the key or a customer's data in it."""
    def call(what, method, url, headers=None, body=None):
        what = _clean(what, 60) or "call"
        if method not in ("GET", "POST") or not isinstance(url, str) or not _host_ok(url, adapter.HOSTS):
            raise Failed("%s: refused a call that is not GET or POST to a host of the adapter" % what)
        h = dict(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            h["Content-Type"] = "application/json"
        status, raw = TRANSPORT(method, url, h, data)
        if not 200 <= int(status) < 300:
            raise Failed("%s: HTTP %d" % (what, int(status)))
        try:
            parsed = json.loads(raw.decode("utf-8")) if raw else None
        except (ValueError, UnicodeDecodeError):
            parsed = None
        if not isinstance(parsed, (dict, list)):
            raise Failed("%s: the answer is not JSON" % what)
        return parsed
    return call


# --------------------------------------------------------------------------- the snapshot

def _today():
    return datetime.datetime.now(datetime.timezone.utc).date().isoformat()


def build(records, tool, date, generated_at=None):
    """The snapshot object of a run date from an adapter's records (lib.snapshot.pay_rows)."""
    start, end = snapshot.pay_window(date)
    rows, daily, counts = snapshot.pay_rows(records, start, end)
    stamp = generated_at or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "vendor": VENDOR, "schema": 1, "tool": tool, "snapshot_date": date, "generated_at": stamp,
        "start_date": start, "end_date": end, "amounts": snapshot.PAY_AMOUNTS,
        "filter": {"rule": snapshot.PAY_RULE_TEXT, "min_payments": snapshot.PAY_MIN_PAYMENTS},
        "counts": counts, "daily": daily, "rows": rows,
    }


def fetch(out_dir, date=None, environ=None):
    adapter, key = settings(environ)
    date = date or _today()
    start, end = snapshot.pay_window(date)
    try:
        records = adapter.fetch(key, start, end, caller(adapter))
    except Failed:
        raise
    except Exception as e:  # noqa: BLE001 - an adapter's own error: its type, never its text
        raise Failed("the %s adapter failed (%s)" % (adapter.SLUG, _clean(type(e).__name__, 60)))
    if not isinstance(records, list):
        raise Failed("the %s adapter did not return a list of records" % adapter.SLUG)
    obj = build(records, adapter.SLUG, date)
    if len(obj["rows"]) > snapshot.MAX_ROWS:
        # Totals are never cut: a snapshot of part of the money would read as all of it.
        raise Failed("the snapshot would hold more than %d rows; nothing is written" % snapshot.MAX_ROWS)
    text = snapshot.render(obj)
    if key in text:
        raise Failed("the snapshot would hold the key; nothing is written")
    errors = snapshot.validate(VENDOR, text, date=date)
    if errors:
        raise Failed("the snapshot does not pass its own check: %s" % "; ".join(errors[:3]))
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, OUT_NAME), "w", encoding="utf-8") as f:
        f.write(text)
    c = obj["counts"]
    print("snapshot %s: %d days, %d rows from %d records of the tool; records left out %d; plans read as (other) "
          "%d; countries summed into (other) %d; currencies %d"
          % (date, snapshot.PAY_WINDOW_DAYS, c["rows"], c["vendor_records"], c["records_invalid"],
             c["plans_other"], c["countries_other"], len(set(d["currency"] for d in obj["daily"]))))
    return obj


# --------------------------------------------------------------------------- check and commit

def check_dir(directory, date=None):
    """(text, date): the artifact's snapshot after every check."""
    try:
        text = data_branch.read_out(directory, OUT_NAME)
        try:
            obj = json.loads(text)
        except ValueError:
            raise Refused("%s is not JSON" % OUT_NAME)
        got = data_branch.check_date(obj.get("snapshot_date") if isinstance(obj, dict) else None, date)
    except data_branch.Refused as e:
        raise Refused(str(e))
    errors = snapshot.validate(VENDOR, text, date=got)
    if errors:
        raise Refused("the snapshot fails its check: %s" % "; ".join(errors[:5]))
    return text, got


def commit(directory, date=None):
    """One commit on the branch data with the snapshot and its flag. Returns a result dict."""
    text, date = check_dir(directory, date)
    try:
        return data_branch.write(VENDOR, date, text, COMMIT_PREFIX)
    except data_branch.Failed as e:
        raise Failed(str(e))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="data_pull_payments.py")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("require")
    p = sub.add_parser("fetch")
    p.add_argument("--out", required=True)
    p.add_argument("--date")
    for name in ("check", "commit"):
        p = sub.add_parser(name)
        p.add_argument("--dir", required=True)
        p.add_argument("--date")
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
