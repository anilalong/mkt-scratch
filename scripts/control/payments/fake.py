"""The fake payments adapter, for the tests (docs/CONTRACTS.md section 28). It reads no real tool.

Its vendor is made up: `payments.invalid` (a name under .invalid never resolves, RFC 2606) answers a list
of single transactions, each with a customer id, an email address and an order id, the fields a real
payment tool returns and a snapshot must never hold. The adapter shows the rule every real adapter
follows: it copies eight named fields and nothing else.

    GET https://payments.invalid/v1/transactions?from=<start>&to=<end>&page=<n>
    Authorization: Bearer <key>
    -> {"data": [{"id", "day", "plan", "country", "currency", "amount", "kind", "customer", "email",
                  "order"}, ...], "next_page": <n or null>}

`kind` is `payment` or `refund`; `amount` is a whole number of the currency's smallest unit. An item of
another kind becomes a record the job counts as invalid.
"""

import urllib.parse

SLUG = "fake"
HOSTS = ("payments.invalid",)
TEST_ONLY = True
BASE = "https://payments.invalid/v1/transactions"
MAX_PAGES = 200


def record(item):
    """One record from one transaction: the eight fields, and no other field of the item."""
    kind = item.get("kind") if isinstance(item, dict) else None
    amount = item.get("amount") if isinstance(item, dict) else None
    paid, refunded = kind == "payment", kind == "refund"
    known = paid or refunded
    return {
        "date": item.get("day") if isinstance(item, dict) else None,
        "plan": item.get("plan") if isinstance(item, dict) else None,
        "country": item.get("country") if isinstance(item, dict) else None,
        "currency": item.get("currency") if isinstance(item, dict) else None,
        "gross": (amount if paid else 0) if known else None,
        "refunds": (amount if refunded else 0) if known else None,
        "payments": 1 if paid else 0,
        "refund_count": 1 if refunded else 0,
    }


def fetch(key, start, end, call):
    records, page = [], 1
    for _ in range(MAX_PAGES):
        url = BASE + "?" + urllib.parse.urlencode({"from": start, "to": end, "page": page})
        answer = call("fake payments, page %d" % page, "GET", url, headers={"Authorization": "Bearer " + key})
        items = answer.get("data") if isinstance(answer, dict) else None
        if not isinstance(items, list):
            raise ValueError("the answer has no list of transactions")
        records.extend(record(item) for item in items)
        nxt = answer.get("next_page")
        if not isinstance(nxt, int) or isinstance(nxt, bool) or nxt <= page:
            return records
        page = nxt
    raise ValueError("more than %d pages" % MAX_PAGES)
