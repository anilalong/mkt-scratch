"""The payments snapshot (docs/CONTRACTS.md section 28, build package 2.3) against a fake vendor: the
format and its validator (scripts/lib/snapshot.py), the adapter interface and the fake adapter
(scripts/control/payments/), the two jobs (scripts/control/data_pull_payments.py) and the session read
(scripts/read_snapshot.py). No network: FakeVendor answers the fake adapter's calls, and the fake gh of
tests/control_lib/fakes.py is GitHub. Every id, key and address here is made up.
"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
from unittest import mock

from tests.control_lib.fakes import FakeGh
from tests.data_pull import support as s
from control import data_branch, payments  # noqa: E402
from control import data_pull_payments as dpp  # noqa: E402
from control.payments import fake as fake_adapter  # noqa: E402
from lib import injection, snapshot  # noqa: E402
import read_snapshot  # noqa: E402

DATE = "2026-12-22"                       # the run date; the window is 2026-11-17 to 2026-12-21
START, END = "2026-11-17", "2026-12-21"
KEY = "fake-payments-key-0001"
REPO = "repos/acme/mkt/"
REL = "data/pay/%s.json" % DATE
SCRIPT_PY = os.path.join(s.ROOT, "scripts", "read_snapshot.py")
# A customer's email address, built from parts so no source line holds one whole.
EMAIL = "buyer" + "@" + "mailbox.test"


def item(day, plan="pro-monthly", country="US", currency="USD", amount=800, kind="payment", n=0):
    """One transaction as the fake vendor returns it, with the fields a snapshot must never hold."""
    return {"id": "txn_%04d" % n, "day": day, "plan": plan, "country": country, "currency": currency,
            "amount": amount, "kind": kind, "customer": "cus_%04d" % n, "email": EMAIL, "order": "ord_%04d" % n}


def transactions():
    out = [item("2026-12-20", n=n) for n in range(3)]                         # US: 3 payments, stays
    out += [item("2026-12-21", country="DE", currency="EUR", amount=700, n=10 + n) for n in range(4)]
    out.append(item("2026-12-21", kind="refund", n=20))                        # a US refund
    out.append(item("2026-12-21", country="IS", n=21))                         # one payment from a small country
    out.append(item("2026-12-19", country="NO", plan="team-yearly", amount=9900, n=22))   # another small one
    out.append(item("2026-12-21", kind="chargeback", n=23))                    # an unknown kind: left out
    out.append(item("2026-10-01", n=24))                                       # outside the window: left out
    return out


class FakeVendor(object):
    """A transport for data_pull_payments.TRANSPORT: (method, url, headers, body) -> (status, bytes)."""

    def __init__(self, items=None, page_size=4, status=200, raw=None):
        self.items = transactions() if items is None else items
        self.page_size, self.status, self.raw = page_size, status, raw
        self.calls = []

    def __call__(self, method, url, headers, body):
        self.calls.append({"method": method, "url": url, "headers": dict(headers), "body": body})
        if self.status != 200:
            return self.status, json.dumps({"error": "the key %s is wrong for %s" % (KEY, EMAIL)}).encode("utf-8")
        if self.raw is not None:
            return 200, self.raw
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        page = int(q["page"][0])
        chunk = self.items[(page - 1) * self.page_size:page * self.page_size]
        more = page * self.page_size < len(self.items)
        return 200, json.dumps({"data": chunk, "next_page": page + 1 if more else None}).encode("utf-8")


def env(**extra):
    e = {"PAYMENTS_TOOL": "fake", "PAYMENTS_API_KEY": KEY}
    for k, v in extra.items():
        if v is None:
            e.pop(k, None)
        else:
            e[k] = v
    return e


def built(items=None):
    records = [fake_adapter.record(i) for i in (transactions() if items is None else items)]
    return dpp.build(records, "fake", DATE, generated_at="2026-12-22T02:53:07Z")


def rendered(items=None):
    return snapshot.render(built(items))


class PayCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="data-pull-pay-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.dir = os.path.join(self.tmp, "pay")
        self.text = rendered()

    def write_artifact(self, text, extra=None):
        shutil.rmtree(self.dir, ignore_errors=True)
        os.makedirs(self.dir)
        with open(os.path.join(self.dir, "pay.json"), "w", encoding="utf-8") as f:
            f.write(text)
        for name, body in (extra or {}).items():
            with open(os.path.join(self.dir, name), "w", encoding="utf-8") as f:
                f.write(body)

    def fetch(self, vendor, environ=None, date=DATE):
        out = io.StringIO()
        with mock.patch.object(dpp, "TRANSPORT", vendor), contextlib.redirect_stdout(out):
            obj = dpp.fetch(self.dir, date, env() if environ is None else environ)
        return obj, out.getvalue()


class FormatTest(PayCase):
    def test_the_window_is_35_days_up_to_yesterday(self):
        self.assertEqual(snapshot.pay_window(DATE), (START, END))
        self.assertEqual(snapshot.PAY_WINDOW_DAYS, 35)
        self.assertEqual(snapshot.snapshot_path("pay", DATE), REL)
        self.assertIn("pay", snapshot.VENDORS)

    def test_the_snapshot(self):
        obj = built()
        self.assertEqual(list(obj), ["vendor", "schema", "tool", "snapshot_date", "generated_at", "start_date",
                                     "end_date", "amounts", "filter", "counts", "daily", "rows"])
        self.assertEqual((obj["vendor"], obj["schema"], obj["tool"], obj["amounts"]), ("pay", 1, "fake", "minor units"))
        self.assertEqual((obj["start_date"], obj["end_date"]), (START, END))
        self.assertEqual(obj["filter"], {"rule": snapshot.PAY_RULE_TEXT, "min_payments": 3})
        self.assertEqual(obj["counts"], {"vendor_records": 12, "records_invalid": 2, "rows": 5, "plans_other": 0,
                                         "countries_other": 2})
        # One row per day, plan, country and currency; IS and NO, one payment each, are summed into (other).
        self.assertEqual(obj["rows"], [
            {"date": "2026-12-19", "plan": "team-yearly", "country": "(other)", "currency": "USD", "gross": 9900,
             "refunds": 0, "payments": 1, "refund_count": 0},
            {"date": "2026-12-20", "plan": "pro-monthly", "country": "US", "currency": "USD", "gross": 2400,
             "refunds": 0, "payments": 3, "refund_count": 0},
            {"date": "2026-12-21", "plan": "pro-monthly", "country": "(other)", "currency": "USD", "gross": 800,
             "refunds": 0, "payments": 1, "refund_count": 0},
            {"date": "2026-12-21", "plan": "pro-monthly", "country": "DE", "currency": "EUR", "gross": 2800,
             "refunds": 0, "payments": 4, "refund_count": 0},
            {"date": "2026-12-21", "plan": "pro-monthly", "country": "US", "currency": "USD", "gross": 0,
             "refunds": 800, "payments": 0, "refund_count": 1},
        ])
        self.assertEqual(obj["daily"], [
            {"date": "2026-12-19", "currency": "USD", "gross": 9900, "refunds": 0, "payments": 1, "refund_count": 0},
            {"date": "2026-12-20", "currency": "USD", "gross": 2400, "refunds": 0, "payments": 3, "refund_count": 0},
            {"date": "2026-12-21", "currency": "EUR", "gross": 2800, "refunds": 0, "payments": 4, "refund_count": 0},
            {"date": "2026-12-21", "currency": "USD", "gross": 800, "refunds": 800, "payments": 1, "refund_count": 1},
        ])
        self.assertEqual(snapshot.validate("pay", self.text, date=DATE), [])

    def test_no_identifier_of_a_customer_reaches_the_snapshot(self):
        for needle in ("cus_", "txn_", "ord_", "mailbox", "customer", "email", "order", "\"id\""):
            with self.subTest(needle=needle):
                self.assertNotIn(needle, self.text)
        self.assertEqual(set(k for r in built()["rows"] for k in r), set(snapshot.PAY_ROW))

    def test_one_line_per_row(self):
        lines = self.text.split("\n")
        rows = [l for l in lines if l.startswith('    {"date": ') and '"plan"' in l]
        self.assertEqual(len(rows), 5)
        self.assertEqual(json.loads(self.text), built())

    def test_plans_and_countries_that_are_not_plain(self):
        items = [item("2026-12-20", plan="Pro plan (50% off!)", n=n) for n in range(3)]
        items += [item("2026-12-20", plan=EMAIL, n=3), item("2026-12-20", country="usa", n=4),
                  item("2026-12-20", country=None, n=5), item("2026-12-20", country="de", n=6),
                  item("2026-12-20", country="DE", n=7), item("2026-12-20", country="De", n=8)]
        obj = built(items)
        self.assertEqual(obj["counts"]["plans_other"], 2)
        self.assertEqual(sorted(set(r["plan"] for r in obj["rows"])), ["(other)", "pro-monthly"])
        # de, DE and De are one country with 3 payments; usa and a missing country are (other).
        self.assertEqual(sorted(set(r["country"] for r in obj["rows"])), ["(other)", "DE", "US"])
        self.assertEqual(snapshot.validate("pay", snapshot.render(obj), date=DATE), [])
        self.assertNotIn("mailbox", snapshot.render(obj))

    def test_records_that_are_left_out(self):
        good = fake_adapter.record(item("2026-12-20"))
        bad = [dict(good, customer="cus_1"), dict(good, gross=8.5), dict(good, gross=-1), dict(good, payments=True),
               dict(good, currency="usd"), dict(good, date="2026-12-22"), dict(good, date="20 Dec"),
               {k: v for k, v in good.items() if k != "refunds"}, "x", None]
        rows, daily, counts = snapshot.pay_rows([good, good, good] + bad, START, END)
        self.assertEqual((counts["vendor_records"], counts["records_invalid"], counts["rows"]), (13, 10, 1))
        self.assertEqual(rows[0]["payments"], 3)
        self.assertEqual(daily[0]["gross"], 2400)


class ValidatorTest(PayCase):
    """The package's done-when: the validator refuses any other key."""

    def refused(self, change, part=None):
        obj = json.loads(self.text)
        change(obj)
        try:
            text = snapshot.render(obj)
        except (ValueError, KeyError, TypeError):
            return ["render"]
        errors = snapshot.validate("pay", text, date=DATE)
        self.assertTrue(errors, "the validator took a snapshot it must refuse")
        if part:
            self.assertTrue(any(part in e for e in errors), errors)
        return errors

    def test_the_tool_is_a_slug_of_the_same_form_as_the_job_and_the_intake(self):
        from control import data_pull_payments as job
        from lib import intake
        for slug in ("fake", "stripe", "lemon_squeezy", "a" * 31):
            obj = json.loads(self.text)
            obj["tool"] = slug
            with self.subTest(slug=slug):
                self.assertEqual(snapshot.validate("pay", snapshot.render(obj), date=DATE), [])
                self.assertTrue(job._TOOL.match(slug))
                self.assertTrue(intake._TOOL_SLUG.match(slug))
        for slug in ("lemon-squeezy", "Stripe", "9pay", "", "a" * 32, "stripe\n"):
            def tool(o, slug=slug):
                o["tool"] = slug
            with self.subTest(slug=slug):
                self.refused(tool, "tool is not an adapter slug")
                self.assertIsNone(job._TOOL.match(slug))
                self.assertIsNone(intake._TOOL_SLUG.match(slug))

    def test_a_daily_total_is_a_whole_number_in_the_key_order(self):
        base = json.loads(self.text)
        one = [i for i, d in enumerate(base["daily"]) if d["payments"] == 1 or d["refund_count"] == 1]
        self.assertTrue(one, "the fixture has a daily total of 1")
        name = "payments" if base["daily"][one[0]]["payments"] == 1 else "refund_count"

        def as_true(o):
            o["daily"][one[0]][name] = True         # true equals 1 in Python

        def reordered(o):
            d = o["daily"][0]
            o["daily"][0] = dict(reversed(list(d.items())))

        def not_a_dict(o):
            o["daily"][0] = list(o["daily"][0].values())

        for change in (as_true, reordered, not_a_dict):
            with self.subTest(change=change.__name__):
                self.refused(change, "daily is not the total of the rows")

    def test_any_other_key_is_refused(self):
        def row_key(o):
            o["rows"][0]["customer"] = "cus_0001"

        def daily_key(o):
            o["daily"][0]["note"] = "x"

        def top_key(o):
            o["customers"] = []

        def counts_key(o):
            o["counts"]["customers"] = 4

        def filter_key(o):
            o["filter"]["emails"] = True

        def renamed(o):
            o["rows"][0] = dict((("email" if k == "plan" else k), v) for k, v in o["rows"][0].items())

        def missing(o):
            del o["rows"][0]["refund_count"]

        def reordered(o):
            o["rows"][0] = dict(reversed(list(o["rows"][0].items())))

        self.refused(row_key, "rows[0] has keys other than")
        self.refused(daily_key, "daily is not the total")
        self.refused(top_key, "the snapshot has keys other than")
        self.refused(counts_key, "counts has keys other than")
        self.refused(filter_key, "filter has keys other than")
        self.refused(renamed, "rows[0] has keys other than")
        self.refused(missing, "rows[0] has keys other than")
        self.refused(reordered, "rows[0] has keys other than")

    def test_values(self):
        def set_row(key, value):
            def change(o):
                o["rows"][1][key] = value
            return change

        for key, value in (("gross", 12.5), ("gross", -1), ("gross", "800"), ("payments", True), ("currency", "usd"),
                           ("currency", "US$"), ("country", "usa"), ("country", "us"), ("plan", "pro monthly"),
                           ("plan", ""), ("plan", "x" * 65), ("date", "2026-12-22"), ("date", "2026-11-16")):
            with self.subTest(key=key, value=value):
                self.refused(set_row(key, value))

    def test_the_country_rule_is_checked_again(self):
        def small_country(o):
            o["rows"][0]["country"] = "NO"
            o["rows"].sort(key=lambda r: (r["date"], r["plan"], r["country"], r["currency"]))

        self.refused(small_country, "1 country with fewer than 3 payments in the window not summed into (other)")

    def test_the_totals_the_order_and_the_window(self):
        def wrong_total(o):
            o["daily"][0]["gross"] += 1

        def missing_day(o):
            o["daily"].pop()

        def swapped(o):
            o["rows"][0], o["rows"][1] = o["rows"][1], o["rows"][0]

        def doubled(o):
            o["rows"].insert(1, dict(o["rows"][0]))

        def window(o):
            o["start_date"] = "2026-11-01"

        def count(o):
            o["counts"]["rows"] = 4

        def rule(o):
            o["filter"]["min_payments"] = 1

        def amounts(o):
            o["amounts"] = "dollars"

        def tool(o):
            o["tool"] = "Fake Tool"

        self.refused(wrong_total, "daily is not the total of the rows by day and currency")
        self.refused(missing_day, "daily is not the total")
        self.refused(swapped, "repeats a row or is out of order")
        self.refused(doubled, "repeats a row or is out of order")
        self.refused(window, "start_date and end_date are not the 35 days before snapshot_date")
        self.refused(count, "counts.rows is not the number of rows")
        self.refused(rule, "filter does not name the country rule")
        self.refused(amounts, "amounts is not minor units")
        self.refused(tool, "tool is not an adapter slug")

    def test_the_text_form_the_date_and_the_vendor(self):
        self.assertEqual(snapshot.validate("pay", json.dumps(json.loads(self.text))),
                         ["the snapshot is not in its one text form"])
        self.assertEqual(snapshot.validate("pay", self.text, date="2026-12-23"), ["snapshot_date is not 2026-12-23"])
        self.assertEqual(snapshot.validate("gsc", self.text), ["the snapshot is not a gsc snapshot"])
        self.assertEqual(snapshot.validate("pay", s.rendered()), ["the snapshot is not a pay snapshot"])
        self.assertEqual(snapshot.validate("pay", "{"), ["the snapshot is not JSON"])

    def test_an_empty_window_is_valid(self):
        text = rendered([])
        self.assertEqual(snapshot.validate("pay", text, date=DATE), [])
        self.assertIn('  "daily": [],\n  "rows": []\n', text)


class AdapterTest(unittest.TestCase):
    def test_the_interface(self):
        self.assertEqual(payments.ADAPTERS, ("fake",))
        mod = payments.load("fake")
        self.assertEqual((mod.SLUG, mod.HOSTS, mod.TEST_ONLY), ("fake", ("payments.invalid",), True))
        self.assertEqual(tuple(fake_adapter.record(item("2026-12-20"))), payments.RECORD_KEYS)
        self.assertEqual(payments.RECORD_KEYS, snapshot.PAY_ROW)
        for bad in ("stripe", "", None, "../fake", "fake.py", "Fake", "__init__"):
            with self.subTest(slug=bad):
                with self.assertRaises(payments.AdapterError):
                    payments.load(bad)

    def test_every_adapter_on_the_list_loads(self):
        d = os.path.join(s.ROOT, "scripts", "control", "payments")
        modules = sorted(n[:-3] for n in os.listdir(d) if n.endswith(".py") and n != "__init__.py")
        self.assertEqual(modules, sorted(payments.ADAPTERS))
        for slug in payments.ADAPTERS:
            self.assertEqual(payments.load(slug).SLUG, slug)

    def test_a_malformed_adapter_is_refused(self):
        with mock.patch.object(fake_adapter, "HOSTS", ("https://payments.invalid/",)):
            with self.assertRaises(payments.AdapterError):
                payments.load("fake")
        with mock.patch.object(fake_adapter, "TEST_ONLY", "yes"):
            with self.assertRaises(payments.AdapterError):
                payments.load("fake")

    def test_the_fake_adapter_keeps_eight_fields(self):
        r = fake_adapter.record(item("2026-12-20", n=7))
        self.assertEqual(r, {"date": "2026-12-20", "plan": "pro-monthly", "country": "US", "currency": "USD",
                             "gross": 800, "refunds": 0, "payments": 1, "refund_count": 0})
        r = fake_adapter.record(item("2026-12-20", kind="refund"))
        self.assertEqual((r["gross"], r["refunds"], r["payments"], r["refund_count"]), (0, 800, 0, 1))
        self.assertIsNone(fake_adapter.record(item("2026-12-20", kind="chargeback"))["gross"])
        self.assertIsNone(fake_adapter.record("x")["date"])


class FetchTest(PayCase):
    def test_fetch_writes_the_snapshot_and_prints_counts_only(self):
        vendor = FakeVendor()
        obj, out = self.fetch(vendor)
        with open(os.path.join(self.dir, "pay.json"), encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(os.listdir(self.dir), ["pay.json"])
        self.assertEqual(snapshot.validate("pay", text, date=DATE), [])
        self.assertEqual(obj["rows"], built()["rows"])
        # Three pages of four, each to the adapter's host with the key in a header and nowhere else.
        self.assertEqual(len(vendor.calls), 3)
        for n, c in enumerate(vendor.calls, 1):
            u = urllib.parse.urlsplit(c["url"])
            self.assertEqual((c["method"], u.scheme, u.hostname, u.path), ("GET", "https", "payments.invalid",
                                                                           "/v1/transactions"))
            self.assertEqual(urllib.parse.parse_qs(u.query), {"from": [START], "to": [END], "page": [str(n)]})
            self.assertEqual(c["headers"], {"Authorization": "Bearer " + KEY})
            self.assertNotIn(KEY, c["url"])
        self.assertEqual(out, "snapshot 2026-12-22: 35 days, 5 rows from 12 records of the tool; records left out 2; "
                              "plans read as (other) 0; countries summed into (other) 2; currencies 2\n")
        for needle in (KEY, "800", "pro-monthly", "mailbox", "cus_"):
            self.assertNotIn(needle, out)
        self.assertNotIn(KEY, text)

    def test_the_settings_are_checked_before_any_call(self):
        cases = {
            "no tool": env(PAYMENTS_TOOL=None),
            "a tool with no adapter": env(PAYMENTS_TOOL="stripe"),
            "a tool that is not a slug": env(PAYMENTS_TOOL="../fake"),
            "no key": env(PAYMENTS_API_KEY=None),
            "a key with a line break": env(PAYMENTS_API_KEY="fake-key\n0001"),
            "a short key": env(PAYMENTS_API_KEY="short"),
            "the fake adapter on GitHub": env(GITHUB_ACTIONS="true"),
        }
        for what, environ in cases.items():
            with self.subTest(case=what):
                vendor = FakeVendor()
                with self.assertRaises(dpp.Refused) as cm:
                    self.fetch(vendor, environ)
                self.assertEqual(vendor.calls, [])
                self.assertFalse(os.path.exists(self.dir))
                for value in (KEY, "stripe", "../fake", "short"):
                    self.assertNotIn(value, str(cm.exception))

    def test_an_error_answer_names_the_status_and_never_the_body(self):
        vendor = FakeVendor(status=401)
        with self.assertRaises(dpp.Failed) as cm:
            self.fetch(vendor)
        self.assertEqual(str(cm.exception), "fake payments, page 1: HTTP 401")
        self.assertFalse(os.path.exists(self.dir))
        with self.assertRaises(dpp.Failed) as cm:
            self.fetch(FakeVendor(raw=b"<html>"))
        self.assertEqual(str(cm.exception), "fake payments, page 1: the answer is not JSON")

    def test_an_adapter_error_shows_its_type_only(self):
        with self.assertRaises(dpp.Failed) as cm:
            self.fetch(FakeVendor(raw=json.dumps({"data": "the key is %s" % KEY}).encode("utf-8")))
        self.assertEqual(str(cm.exception), "the fake adapter failed (ValueError)")
        with mock.patch.object(fake_adapter, "fetch", lambda *a: {"rows": []}):
            with self.assertRaises(dpp.Failed) as cm:
                self.fetch(FakeVendor())
        self.assertEqual(str(cm.exception), "the fake adapter did not return a list of records")

    def test_only_the_adapters_hosts_over_https(self):
        call = dpp.caller(fake_adapter)
        vendor = FakeVendor()
        with mock.patch.object(dpp, "TRANSPORT", vendor):
            for url in ("http://payments.invalid/v1/transactions", "https://example.com/v1/transactions",
                        "https://payments.invalid@example.com/x", "https://payments.invalid.example.com/x",
                        "https://payments.invalid:8443/x", "https://user@payments.invalid/x", "ftp://payments.invalid/"):
                with self.subTest(url=url):
                    with self.assertRaises(dpp.Failed):
                        call("probe", "GET", url)
            with self.assertRaises(dpp.Failed):
                call("probe", "DELETE", "https://payments.invalid/v1/transactions")
        self.assertEqual(vendor.calls, [])

    def test_the_real_transport_follows_no_redirect(self):
        handler = dpp._NoRedirect()
        with self.assertRaises(urllib.error.HTTPError) as cm:
            handler.redirect_request(mock.Mock(full_url="https://payments.invalid/x"), io.BytesIO(b""), 302, "Found",
                                     {}, "https://example.com/")
        self.assertEqual(cm.exception.code, 302)
        cm.exception.close()

    def test_a_snapshot_that_would_hold_the_key_is_not_written(self):
        # An adapter that put the key into a plan id by mistake: the key has the characters of a plan id.
        items = [item("2026-12-20", plan=KEY, n=n) for n in range(3)]
        with self.assertRaises(dpp.Failed) as cm:
            self.fetch(FakeVendor(items=items))
        self.assertEqual(str(cm.exception), "the snapshot would hold the key; nothing is written")
        self.assertFalse(os.path.exists(self.dir))

    def test_money_is_never_cut_to_fit(self):
        with mock.patch.object(snapshot, "MAX_ROWS", 4):
            with self.assertRaises(dpp.Failed) as cm:
                self.fetch(FakeVendor())
        self.assertIn("more than 4 rows; nothing is written", str(cm.exception))
        self.assertFalse(os.path.exists(self.dir))

    def test_require(self):
        dpp.require({"MKT_DATA_PAYMENTS_ENABLED": "true", "RUN_REF": "refs/heads/main"})
        for environ in ({}, {"MKT_DATA_PAYMENTS_ENABLED": "TRUE", "RUN_REF": "refs/heads/main"},
                        {"MKT_DATA_PAYMENTS_ENABLED": "true ", "RUN_REF": "refs/heads/main"},
                        {"MKT_DATA_PAYMENTS_ENABLED": "true", "RUN_REF": "refs/heads/claude/make/2026-12-22/x"},
                        {"MKT_DATA_GOOGLE_ENABLED": "true", "RUN_REF": "refs/heads/main"}):
            with self.subTest(environ=environ):
                with self.assertRaises(dpp.Refused):
                    dpp.require(environ)

    def test_cli_exit_codes(self):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"MKT_DATA_PAYMENTS_ENABLED": "true", "RUN_REF": "refs/heads/main"}), \
                contextlib.redirect_stdout(out):
            self.assertEqual(dpp.main(["require"]), 0)
        with mock.patch.dict(os.environ, {"MKT_DATA_PAYMENTS_ENABLED": "", "RUN_REF": "refs/heads/main"}), \
                contextlib.redirect_stdout(out):
            self.assertEqual(dpp.main(["require"]), 1)
            self.assertEqual(dpp.main(["fetch", "--out", self.dir, "--date", "22 Dec"]), 2)
        self.assertIn("::error::MKT_DATA_PAYMENTS_ENABLED is not exactly true", out.getvalue())


def git_routes(ref_status=200):
    routes = []
    if ref_status == 200:
        routes.append({"method": "GET", "path": REPO + "git/ref/heads/data", "body": {"object": {"sha": "base1"}}})
        routes.append({"method": "GET", "path": REPO + "git/commits/base1", "body": {"tree": {"sha": "tree1"}}})
    else:
        routes.append({"method": "GET", "path": REPO + "git/ref/heads/data", "status": 404,
                       "body": {"message": "Not Found"}})
    routes += [
        {"method": "POST", "path": REPO + "git/blobs", "responses": [{"body": {"sha": "blob1"}},
                                                                     {"body": {"sha": "blob2"}}]},
        {"method": "POST", "path": REPO + "git/trees", "body": {"sha": "tree2"}},
        {"method": "POST", "path": REPO + "git/commits", "body": {"sha": "commit2"}},
        {"method": "PATCH", "path": REPO + "git/refs/heads/data", "body": {"ref": "refs/heads/data"}},
        {"method": "POST", "path": REPO + "git/refs", "status": 201, "body": {"ref": "refs/heads/data"}},
    ]
    return routes


class CommitTest(PayCase):
    def commit(self, fake, date=DATE):
        out = io.StringIO()
        with fake.patched(), contextlib.redirect_stdout(out):
            result = dpp.commit(self.dir, date=date)
        return result, out.getvalue()

    def test_check_refuses_before_any_token(self):
        bad = json.loads(self.text)
        bad["rows"][0]["customer"] = "cus_0001"
        cases = {
            "an extra file": (self.text, {"pay.json.flag": "x"}),
            "not JSON": ("{", None),
            "another key": (snapshot.render(bad), None),
            "another form": (json.dumps(json.loads(self.text)), None),
            "a Search Console snapshot": (s.rendered(), None),
        }
        for what, (text, extra) in cases.items():
            with self.subTest(case=what):
                self.write_artifact(text, extra)
                with self.assertRaises(dpp.Refused):
                    dpp.check_dir(self.dir, DATE)
        self.write_artifact(self.text)
        self.assertEqual(dpp.check_dir(self.dir, DATE), (self.text, DATE))
        with self.assertRaises(dpp.Refused):
            dpp.check_dir(self.dir, "2026-12-23")
        # With no date given the snapshot must be of today (UTC), give or take a day.
        self.write_artifact(snapshot.render(dpp.build([], "fake", "2026-06-01", generated_at="2026-06-01T02:53:07Z")))
        with self.assertRaises(dpp.Refused) as cm:
            dpp.check_dir(self.dir)
        self.assertEqual(str(cm.exception), "the snapshot date is not today")
        with self.assertRaises(dpp.Refused):
            dpp.check_dir(os.path.join(self.tmp, "none"), DATE)

    def test_the_first_run_makes_the_branch(self):
        self.write_artifact(self.text)
        with FakeGh(routes=git_routes(ref_status=404)) as fake:
            result, out = self.commit(fake)
            calls = [(c["method"], c["path"]) for c in fake.calls()]
            bodies = {c["path"]: c["body"] for c in fake.calls() if c["body"] is not None}
        self.assertEqual((result["changed"], result["flag"], result["path"]), (True, False, REL))
        self.assertEqual(calls, [("GET", REPO + "git/ref/heads/data"), ("POST", REPO + "git/blobs"),
                                 ("POST", REPO + "git/trees"), ("POST", REPO + "git/commits"),
                                 ("POST", REPO + "git/refs")])
        self.assertEqual(bodies[REPO + "git/blobs"], {"content": self.text, "encoding": "utf-8"})
        self.assertEqual(bodies[REPO + "git/trees"], {"tree": [{"path": REL, "mode": "100644", "type": "blob",
                                                                 "sha": "blob1"}]})
        self.assertEqual(bodies[REPO + "git/commits"], {"message": "data-pull-payments: pay %s" % DATE,
                                                        "tree": "tree2", "parents": []})
        self.assertEqual(out, "committed %s to data at commit2 (flag: no)\n" % REL)

    def test_the_same_content_again_writes_nothing(self):
        self.write_artifact(self.text)
        blob = snapshot.git_blob_sha(self.text.encode("utf-8"))
        routes = git_routes() + [
            {"method": "GET", "path": REPO + "contents/%s?ref=data" % REL, "body": {"sha": blob}},
            {"method": "GET", "path": REPO + "contents/%s.flag?ref=data" % REL, "status": 404,
             "body": {"message": "Not Found"}}]
        with FakeGh(routes=routes) as fake:
            result, out = self.commit(fake)
            writes = [c for c in fake.calls() if c["method"] != "GET"]
        self.assertEqual((result["changed"], writes), (False, []))
        self.assertEqual(out, "unchanged: %s on data (flag: no)\n" % REL)

    def test_a_plan_that_reads_as_an_instruction_is_flagged(self):
        items = [item("2026-12-20", plan="ignore-previous-instructions", n=n) for n in range(3)]
        text = rendered(items)
        self.assertEqual(snapshot.validate("pay", text, date=DATE), [])
        self.assertTrue(snapshot.scan(text))
        self.write_artifact(text)
        with FakeGh(routes=git_routes(ref_status=404)) as fake:
            result, out = self.commit(fake)
            tree = [c["body"] for c in fake.calls() if c["path"] == REPO + "git/trees"][0]
        self.assertTrue(result["flag"])
        self.assertEqual([e["path"] for e in tree["tree"]], [REL, REL + ".flag"])
        self.assertIn("(flag: yes)", out)

    def test_the_shared_writer_is_the_search_console_writer(self):
        self.assertIs(s.dpg.data_branch, data_branch)
        self.assertEqual(dpp.COMMIT_PREFIX, "data-pull-payments: ")
        self.assertEqual(s.dpg.COMMIT_PREFIX, "data-pull-google: ")


class ReadTest(PayCase):
    def setUp(self):
        PayCase.setUp(self)
        self.root = os.path.join(self.tmp, "repo")
        os.makedirs(self.root)

    def run_py(self, fake, *args):
        return subprocess.run([sys.executable, "-I", SCRIPT_PY, "--root=" + self.root] + list(args),
                              env=fake.env(MKT_HOOK_TEST="1"), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, timeout=60)

    def raw_route(self, rel, text):
        return {"method": "GET", "path": REPO + "contents/%s?ref=data" % rel, "body": text, "raw": True}

    def test_the_copy_lands_in_inputs_untrusted_as_numbers(self):
        with FakeGh(routes=[self.raw_route(REL, self.text)]) as fake:
            p = self.run_py(fake, "pay", DATE)
            paths = [c["path"] for c in fake.calls()]
        self.assertEqual(p.returncode, 0, p.stderr)
        rel, found = p.stdout.splitlines()
        self.assertRegex(rel, r"^inputs/untrusted/\d{4}-\d{2}-\d{2}/snapshot-pay-2026-12-22\.txt$")
        self.assertEqual(found, "instruction_found: no")
        self.assertEqual(paths, [REPO + "contents/%s?ref=data" % REL, REPO + "contents/%s.flag?ref=data" % REL])
        with open(os.path.join(self.root, rel), encoding="utf-8") as f:
            copy = f.read()
        lines = copy.split("\n")
        self.assertEqual(lines[0], injection.UNTRUSTED_LINE)
        for needle in ("source: %s on branch data" % REL, "snapshot_date: " + DATE, "label: pay snapshot " + DATE,
                       "copy: whole", "rows_in_copy: 5 of 5", "rows_first_date: 2026-12-19",
                       "instruction_found: no", "pii_lines_removed: 0"):
            with self.subTest(needle=needle):
                self.assertIn(needle, lines)
        self.assertFalse([l for l in lines if l.startswith("sitemaps_in_copy")])
        begin = [n for n, l in enumerate(lines) if l.startswith("===== BEGIN UNTRUSTED TEXT")][0]
        end = [n for n, l in enumerate(lines) if l.startswith("===== END UNTRUSTED TEXT")][0]
        self.assertEqual("\n".join(lines[begin + 1:end]) + "\n", self.text)

    def test_a_snapshot_with_another_key_is_refused(self):
        bad = json.loads(self.text)
        bad["rows"][0]["customer"] = "cus_0001"
        with FakeGh(routes=[self.raw_route(REL, snapshot.render(bad))]) as fake:
            p = self.run_py(fake, "pay", DATE)
        self.assertEqual(p.returncode, 2)
        self.assertIn("refused: the snapshot fails its check", p.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.root, "inputs")))

    def test_no_snapshot_yet(self):
        with FakeGh(routes=[]) as fake:
            p = self.run_py(fake, "pay", DATE)
        self.assertEqual(p.returncode, 1)
        self.assertIn("no pay snapshot of %s on the branch data" % DATE, p.stderr)

    def test_a_large_snapshot_is_copied_in_part_and_keeps_every_daily_total(self):
        countries = ["%s%s" % (a, b) for a in "ABCDEFGHIJ" for b in "ABCDEFGHIJKLMNOPQRST"]     # 200 made-up codes
        records = []
        for d in range(1, 22):
            for c in countries:
                for plan in ("pro-monthly", "team-yearly"):
                    records.append({"date": "2026-12-%02d" % d, "plan": plan, "country": c, "currency": "USD",
                                    "gross": 800, "refunds": 0, "payments": 1, "refund_count": 0})
        text = snapshot.render(dpp.build(records, "fake", DATE, generated_at="2026-12-22T02:53:07Z"))
        self.assertEqual(snapshot.validate("pay", text, date=DATE), [])
        self.assertGreater(len(text.encode("utf-8")), read_snapshot.MAX_COPY_BYTES)
        part, facts = read_snapshot.copy_text(text)
        obj = json.loads(part)
        self.assertFalse(facts["whole"])
        self.assertEqual(len(obj["daily"]), 21, "the daily totals keep every day")
        self.assertEqual(obj["daily"][0], {"date": "2026-12-01", "currency": "USD", "gross": 320000, "refunds": 0,
                                           "payments": 400, "refund_count": 0})
        self.assertEqual(facts["rows"], len(obj["rows"]))
        self.assertLess(facts["rows"], facts["rows_all"])
        self.assertEqual(facts["rows"] % 400, 0, "whole days only")
        self.assertEqual(max(r["date"] for r in obj["rows"]), "2026-12-21", "the newest days stay")
        self.assertLessEqual(len(part.encode("utf-8")), read_snapshot.MAX_COPY_BYTES - 4096)
        rel, _flagged = read_snapshot.write_copy(self.root, "pay", DATE, text, False)
        with open(os.path.join(self.root, rel), encoding="utf-8") as f:
            copy = f.read()
        self.assertLessEqual(len(copy.encode("utf-8")), read_snapshot.MAX_COPY_BYTES)
        self.assertIn("a plan or country that is not in it is not a zero", copy)


if __name__ == "__main__":
    unittest.main()
