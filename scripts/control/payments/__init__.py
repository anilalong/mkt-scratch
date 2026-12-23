"""Adapters of the payments snapshot (docs/CONTRACTS.md section 28): one module for each payment tool.

scripts/control/data_pull_payments.py is the job; an adapter is the only code that knows a vendor's API.
The template ships one adapter, `fake`, which reads no real tool and exists for the tests. A real adapter
is written for the first product whose intake names that tool (`payments_tool`), after the spike of build
package 0.5 recorded the tool's endpoints and the narrowest scope of its key.

An adapter is a module of this package with four names:

    SLUG        the tool's slug: the module's name, the value of the variable PAYMENTS_TOOL and of the
                snapshot's `tool`
    HOSTS       the HTTPS hosts it calls. The job refuses a call to any other host and follows no redirect
    TEST_ONLY   True for an adapter that reads no real tool. The job refuses it on GitHub Actions
    fetch(key, start, end, call) -> a list of records for the days start to end (UTC, both included)

A record is a dict with exactly these keys:

    {"date": "YYYY-MM-DD", "plan": "<plan id>", "country": "<two letters>", "currency": "<three letters>",
     "gross": <int>, "refunds": <int>, "payments": <int>, "refund_count": <int>}

Amounts are whole numbers of the currency's smallest unit. A refund counts on the day of the refund. A
record may be one payment, one refund or a total: the job sums the records of one day, plan, country and
currency (lib.snapshot.pay_rows). An adapter copies only those eight fields out of the vendor's answer.
A customer id, an email address, an order id or a card detail never enters a record, because a record has
no key for one, and the job leaves out a record with any other key.

`call(what, method, url, headers=None, body=None)` is the job's one HTTPS function: it returns the parsed
JSON answer or raises the job's Failed with the HTTP status, never a body. The adapter passes the key only
in a header of `call`. It never prints, never writes a file and never raises with text of the vendor.
"""

import importlib
import re

__all__ = ["ADAPTERS", "RECORD_KEYS", "AdapterError", "load"]

# The adapters this checkout holds. A slug that is not here has no adapter yet.
ADAPTERS = ("fake",)
RECORD_KEYS = ("date", "plan", "country", "currency", "gross", "refunds", "payments", "refund_count")
_SLUG = re.compile(r"^[a-z][a-z0-9_]{0,30}\Z")
_HOST = re.compile(r"^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?\Z")


class AdapterError(Exception):
    """The adapter is missing or does not have the four names. The message holds no value."""


def load(slug):
    """The adapter module of a slug, checked. AdapterError when there is none or it is malformed."""
    if not isinstance(slug, str) or not _SLUG.match(slug) or slug not in ADAPTERS:
        raise AdapterError("no adapter for that payment tool")
    mod = importlib.import_module("%s.%s" % (__name__, slug))
    hosts = getattr(mod, "HOSTS", None)
    if getattr(mod, "SLUG", None) != slug or not isinstance(getattr(mod, "TEST_ONLY", None), bool) \
            or not callable(getattr(mod, "fetch", None)) or not isinstance(hosts, tuple) or not hosts \
            or not all(isinstance(h, str) and _HOST.match(h) for h in hosts):
        raise AdapterError("the adapter does not have SLUG, HOSTS, TEST_ONLY and fetch")
    return mod
