"""Snapshots of a vendor's reports on the branch `data` (docs/CONTRACTS.md sections 21 and 28).

A no-model workflow (`.github/workflows/data-pull-<vendor>.yml`) writes one snapshot a day,
`data/<vendor>/<YYYY-MM-DD>.json`, and a `.flag` beside it when the text holds an instruction-like
pattern. A session reads a snapshot only through `scripts/read_snapshot.sh`, which copies it into
`inputs/untrusted/`. This module holds what the job and the read script share:

    render(obj)                 the one text form of a snapshot: the header keys one per line, then
                                one compact JSON object per line for each row, so a scan hit and a
                                .flag line name one row
    validate(vendor, text)      [] or the errors; the text must be exactly render(json.loads(text))
    terms_from_text(text)       the product-term list (policy/search-console/terms.txt)
    query_allowed(q, terms)     the M15 rule: every word of the query is on the list, but for at
                                most one short number, and at least one word is a listed word
    canonical_query(q)          the text a kept query is stored as: its words, folded, one space apart
    flag_text(rel, hits)        a .flag file in the format of scripts/fetch_untrusted.sh

Only numbers, ids, dates, the product's own page addresses and query text that passed the M15 rule
enter a snapshot. Everything else is summed into one "(other)" row.

The payments snapshot (vendor pay, section 28) holds totals only: one row per day, plan, country and
currency for 35 days, with gross, refunds, the payment count and the refund count, and one total per
day and currency. No customer id, email or order id has a key to live in. A country with fewer than
PAY_MIN_PAYMENTS payments in the window is summed into "(other)".

    pay_window(date)            (first day, last day): the 35 days that end the day before the date
    pay_rows(records, ...)      the rows, the daily totals and the counts from an adapter's records
"""

import datetime
import hashlib
import json
import re
import unicodedata
from urllib.parse import unquote

from . import injection, pii

__all__ = [
    "BRANCH", "VENDORS", "OTHER", "MIN_IMPRESSIONS", "MAX_NUMBERS", "MAX_BYTES", "MAX_ROWS", "MAX_UNESCAPES",
    "TERMS_PATH", "DATE", "snapshot_path", "flag_path", "dump", "render", "validate", "terms_from_text",
    "terms_digest", "words", "query_shape_ok", "query_allowed", "canonical_query", "unescaped_forms",
    "page_allowed", "flag_text", "reading_hits", "add_reading_hits", "scan", "git_blob_sha",
    "PAY_WINDOW_DAYS", "PAY_MIN_PAYMENTS", "PAY_AMOUNTS", "PAY_RULE_TEXT", "PAY_ROW", "PAY_DAILY", "LISTS",
    "pay_window", "pay_rows",
]

BRANCH = "data"
# The vendor slugs a snapshot may have. gsc: Google Search Console (data-pull-google.yml). pay: the
# payment tool's totals (data-pull-payments.yml, section 28).
VENDORS = ("gsc", "pay")
OTHER = "(other)"
# M15 (plans/mcp-reads-plan.md): a query text stays only with at least this many impressions in its row
# (an estimate of the plan) and when every word is on the product-term list.
MIN_IMPRESSIONS = 10
# A kept query may hold at most this many numbers of 1 to 4 digits beside its listed words, so a phone
# number, a card number or a date typed with spaces never passes as "numbers only" (review of the
# owner/reads-step1 branch).
MAX_NUMBERS = 1
TERMS_PATH = "policy/search-console/terms.txt"
MAX_BYTES = 8 * 1024 * 1024
MAX_ROWS = 100000
MAX_TERMS = 2000
DATE = re.compile(r"^20[0-9]{2}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])\Z")
_WORD = re.compile(r"\w+", re.U)
_SHORT_NUMBER = re.compile(r"^[0-9]{1,4}\Z")
_COUNTRY = re.compile(r"^[a-z]{3}\Z")
_DEVICES = ("DESKTOP", "MOBILE", "TABLET")
_TIME = re.compile(r"^20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,9})?(Z|[+-][0-9]{2}:[0-9]{2})\Z")
_SHA = re.compile(r"^[0-9a-f]{64}\Z")
_SITE = re.compile(r"^(sc-domain:[a-z0-9.-]{1,253}|https?://[a-z0-9.-]{1,253}(/[A-Za-z0-9._~%-]+)*/)\Z")
_CONTROL = re.compile("[\x00-\x1f\x7f-\x9f  ]")
# A page or sitemap address (page_allowed): no query, no fragment, no user part, a plain path. A link that a
# stranger made to the site can carry any text in its query (?name=...), and Search Console reports the
# address Google indexed (review of the owner/reads-step1 branch).
_PAGE = re.compile(r"^https?://([A-Za-z0-9.-]+)(?::[0-9]{1,5})?(/[A-Za-z0-9._~%/+-]*)?\Z")
_SITEMAP_TYPES = ("sitemap", "rssFeed", "atomFeed", "urlList", "notSitemap", "patternSitemap", "")
# A page address is read with its %-escapes decoded again and again until it stops changing (%2540 is %40 is @):
# at most this many rounds, and an address that still changes after them is refused (review of the
# owner/reads-step1 branch).
MAX_UNESCAPES = 3

# The keys of a Search Console snapshot, in their order (schema 1).
GSC_HEADER = ("vendor", "schema", "site", "snapshot_date", "generated_at", "start_date", "end_date", "data_state",
              "first_incomplete_date", "filter", "counts")
GSC_LISTS = ("daily", "rows", "sitemaps")
GSC_FILTER = ("rule", "min_impressions", "terms", "terms_sha256")
GSC_COUNTS = ("api_rows", "rows", "queries_kept", "queries_other", "pages_other", "rows_invalid", "truncated",
              "sitemaps_other")
GSC_DAILY = ("date", "clicks", "impressions", "ctr", "position", "final")
GSC_ROW = ("date", "page", "query", "country", "device", "clicks", "impressions", "ctr", "position", "final")
GSC_SITEMAP = ("path", "type", "last_submitted", "last_downloaded", "is_pending", "is_index", "warnings", "errors",
               "contents")
GSC_CONTENT = ("type", "submitted", "indexed")
RULE_TEXT = ("a query stays when every word is on the product-term list (beside at most one short number) and its "
             "row has the minimum impressions")


# The keys of a payments snapshot, in their order (schema 1, section 28).
PAY_HEADER = ("vendor", "schema", "tool", "snapshot_date", "generated_at", "start_date", "end_date", "amounts",
              "filter", "counts")
PAY_LISTS = ("daily", "rows")
PAY_FILTER = ("rule", "min_payments")
PAY_COUNTS = ("vendor_records", "records_invalid", "rows", "plans_other", "countries_other")
PAY_DAILY = ("date", "currency", "gross", "refunds", "payments", "refund_count")
PAY_ROW = ("date", "plan", "country", "currency", "gross", "refunds", "payments", "refund_count")
PAY_WINDOW_DAYS = 35
# A country stays only with at least this many payments in the window, over all plans and currencies.
PAY_MIN_PAYMENTS = 3
# Every amount is a whole number of the currency's smallest unit (cents for USD, yen for JPY), as payment
# tools report it. No decimal point, so no rounding between the tool and the ledger.
PAY_AMOUNTS = "minor units"
PAY_RULE_TEXT = ("a country stays when the window holds at least the minimum number of payments from it; every "
                 "other country is summed into (other)")
# The adapter's slug: a module name of scripts/control/payments/, the same form as the intake's payments_tool.
_PAY_TOOL = re.compile(r"^[a-z][a-z0-9_]{0,30}\Z")
_PAY_PLAN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}\Z")
_PAY_COUNTRY = re.compile(r"^[A-Z]{2}\Z")
_PAY_CURRENCY = re.compile(r"^[A-Z]{3}\Z")
_PAY_NUMBERS = ("gross", "refunds", "payments", "refund_count")
# The list keys of each vendor's snapshot: render writes one item a line.
LISTS = {"gsc": GSC_LISTS, "pay": PAY_LISTS}


def snapshot_path(vendor, date):
    """data/<vendor>/<date>.json"""
    if vendor not in VENDORS or not DATE.match(str(date)):
        raise ValueError("unknown vendor or bad date")
    return "data/%s/%s.json" % (vendor, date)


def flag_path(vendor, date):
    return snapshot_path(vendor, date) + ".flag"


def git_blob_sha(data):
    """The git blob id of bytes, as git hash-object gives it."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


# --------------------------------------------------------------------------- the term list (M15)

def _fold(text):
    return unicodedata.normalize("NFKC", str(text)).casefold()


def words(text):
    """The words of a text, folded (NFKC, then case-folded): letters and digits of any script."""
    return _WORD.findall(_fold(text))


def terms_from_text(text):
    """(terms, errors) from the term file: one word per line; # starts a comment line; blank lines
    are skipped. A line with more than one word, or a word that is not letters and digits, is an
    error, so the list stays a list of words you approved one by one."""
    terms, errors = set(), []
    for n, raw in enumerate(str(text or "").split("\n"), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        got = words(line)
        if len(got) != 1 or _fold(line) != got[0]:
            errors.append("line %d is not one word of letters and digits" % n)
            continue
        if pii.scan(line):
            errors.append("line %d holds personal data" % n)
            continue
        terms.add(got[0])
    if len(terms) > MAX_TERMS:
        errors.append("more than %d terms" % MAX_TERMS)
    return frozenset(terms), errors


def terms_digest(terms):
    return hashlib.sha256("\n".join(sorted(terms)).encode("utf-8")).hexdigest()


def query_shape_ok(query):
    """The part of M15 that needs no term list: the query holds at least one word that is not a
    number, and at most MAX_NUMBERS numbers of 1 to 4 digits. A query of numbers only, or a run of
    short numbers (a phone number, a card number or a date of birth typed with spaces), is never
    kept, whatever the list holds."""
    got = words(query) if isinstance(query, str) else []
    numbers = sum(1 for w in got if _SHORT_NUMBER.match(w))
    return len(got) > numbers and numbers <= MAX_NUMBERS


def query_allowed(query, terms, impressions=None):
    """M15: True when every word of the query is on the term list, or is the one number of 1 to 4
    digits the query may hold (query_shape_ok: at least one listed word, at most MAX_NUMBERS
    numbers), the query holds no personal data, no control or invisible character, and (when given)
    the row has at least MIN_IMPRESSIONS impressions. A query with a word that is not on the list,
    such as a person's name, is summed into "(other)"; with an empty list every query is."""
    if not isinstance(query, str) or not query.strip() or len(query) > 512:
        return False
    if impressions is not None and (not isinstance(impressions, int) or impressions < MIN_IMPRESSIONS):
        return False
    if _CONTROL.search(query) or injection.INVISIBLE.search(query) or pii.scan(query):
        return False
    got = words(query)
    if not got or not query_shape_ok(query):
        return False
    return all(w in terms or _SHORT_NUMBER.match(w) for w in got)


def canonical_query(query):
    """The stored text of a kept query: its words (NFKC, case-folded) joined by one space. No
    punctuation or other character of the stranger's text survives, and "Merge PDF" and "merge pdf"
    become one row."""
    return " ".join(words(query))


def unescaped_forms(text):
    """(forms, settled): the text, then the text with its %-escapes decoded once, twice and so on until it
    stops changing, at most MAX_UNESCAPES rounds. settled is False when it still changes after them."""
    forms = [text]
    for _ in range(MAX_UNESCAPES):
        nxt = unquote(forms[-1])
        if nxt == forms[-1]:
            return forms, True
        forms.append(nxt)
    return forms, unquote(forms[-1]) == forms[-1]


def page_allowed(page, site):
    """A page address stays when it is an https or http address of a plain shape on the property
    (site): on its domain or a subdomain for an sc-domain: property, under its address for a URL
    property; at most 2048 characters; a path of letters, digits, - . _ ~ + / and %-escapes only, so
    no query (?), no fragment (#) and no other character a stranger's link could add to your address;
    with no personal data and no control or invisible character, also after the %-escapes are read,
    as often as they decode again (%2540 is an @; unescaped_forms)."""
    if not isinstance(page, str) or not page or len(page) > 2048 or not isinstance(site, str):
        return False
    m = _PAGE.match(page)
    if not m:
        return False
    forms, settled = unescaped_forms(page)
    if not settled:
        return False
    for form in forms:
        if _CONTROL.search(form) or injection.INVISIBLE.search(form) or pii.scan(form):
            return False
    host = m.group(1).lower()
    if site.startswith("sc-domain:"):
        domain = site[len("sc-domain:"):]
        return host == domain or host.endswith("." + domain)
    return page.startswith(site) or page + "/" == site


# --------------------------------------------------------------------------- rendering

def dump(value):
    """One value as render writes it (one row a line)."""
    return json.dumps(value, ensure_ascii=False, separators=(", ", ": "))


_dump = dump


def render(obj):
    """The one text form of a snapshot. Raises ValueError for an object that is not a snapshot."""
    if not isinstance(obj, dict) or obj.get("vendor") not in VENDORS:
        raise ValueError("not a snapshot")
    list_keys = LISTS[obj["vendor"]]
    header = [k for k in obj if k not in list_keys]
    lists = [k for k in obj if k in list_keys]
    lines = ["{"]
    keys = header + lists
    for i, k in enumerate(keys):
        tail = "," if i < len(keys) - 1 else ""
        v = obj[k]
        if k in list_keys:
            if not isinstance(v, list):
                raise ValueError("%s is not a list" % k)
            if not v:
                lines.append("  %s: []%s" % (_dump(k), tail))
                continue
            lines.append("  %s: [" % _dump(k))
            for j, item in enumerate(v):
                lines.append("    %s%s" % (_dump(item), "," if j < len(v) - 1 else ""))
            lines.append("  ]%s" % tail)
        else:
            lines.append("  %s: %s%s" % (_dump(k), _dump(v), tail))
    lines.append("}")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- validation

def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 10 ** 12


def _is_num(v, top=10 ** 6):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= top


def _check_keys(obj, keys, where, errors):
    if not isinstance(obj, dict):
        errors.append("%s is not an object" % where)
        return False
    if tuple(obj) != tuple(keys):
        errors.append("%s has keys other than %s, or in another order" % (where, ", ".join(keys)))
        return False
    return True


def _validate_gsc(obj, errors, terms):
    if not _check_keys(obj, GSC_HEADER + GSC_LISTS, "the snapshot", errors):
        return
    if obj["schema"] != 1:
        errors.append("schema is not 1")
    if not isinstance(obj["site"], str) or not _SITE.match(obj["site"]):
        errors.append("site is not a Search Console property name")
    for k in ("snapshot_date", "start_date", "end_date"):
        if not isinstance(obj[k], str) or not DATE.match(obj[k]):
            errors.append("%s is not a date" % k)
    if not isinstance(obj["generated_at"], str) or not _TIME.match(obj["generated_at"]):
        errors.append("generated_at is not a UTC time")
    if obj["data_state"] not in ("all", "final"):
        errors.append("data_state is not all or final")
    fid = obj["first_incomplete_date"]
    if fid is not None and not (isinstance(fid, str) and DATE.match(fid)):
        errors.append("first_incomplete_date is not a date or null")
    if _check_keys(obj["filter"], GSC_FILTER, "filter", errors):
        f = obj["filter"]
        if f["rule"] != RULE_TEXT or f["min_impressions"] != MIN_IMPRESSIONS or not _is_int(f["terms"]) \
                or not (isinstance(f["terms_sha256"], str) and _SHA.match(f["terms_sha256"])):
            errors.append("filter does not name the M15 rule")
        elif terms is not None and (f["terms"] != len(terms) or f["terms_sha256"] != terms_digest(terms)):
            errors.append("filter names another term list than %s on main" % TERMS_PATH)
    if _check_keys(obj["counts"], GSC_COUNTS, "counts", errors):
        c = obj["counts"]
        if not all(_is_int(c[k]) for k in GSC_COUNTS if k != "truncated") or not isinstance(c["truncated"], bool):
            errors.append("counts are not whole numbers")
    start, end = obj["start_date"], obj["end_date"]

    def date_ok(d):
        return isinstance(d, str) and DATE.match(d) and start <= d <= end

    for n, d in enumerate(obj["daily"] if isinstance(obj["daily"], list) else [None]):
        where = "daily[%d]" % n
        if not _check_keys(d, GSC_DAILY, where, errors):
            continue
        if not date_ok(d["date"]) or not _is_int(d["clicks"]) or not _is_int(d["impressions"]) \
                or not _is_num(d["ctr"], 1) or not _is_num(d["position"]) or not isinstance(d["final"], bool):
            errors.append("%s has a bad value" % where)
    rows = obj["rows"] if isinstance(obj["rows"], list) else None
    if rows is None:
        errors.append("rows is not a list")
        rows = []
    if len(rows) > MAX_ROWS:
        errors.append("more than %d rows" % MAX_ROWS)
    seen = set()
    for n, r in enumerate(rows):
        where = "rows[%d]" % n
        if not _check_keys(r, GSC_ROW, where, errors):
            continue
        if not date_ok(r["date"]) or not _is_int(r["clicks"]) or not _is_int(r["impressions"]) \
                or not _is_num(r["ctr"], 1) or not _is_num(r["position"]) or not isinstance(r["final"], bool) \
                or not (isinstance(r["country"], str) and _COUNTRY.match(r["country"])) \
                or r["device"] not in _DEVICES:
            errors.append("%s has a bad value" % where)
            continue
        if r["page"] != OTHER and not page_allowed(r["page"], obj["site"]):
            errors.append("%s has a page that is not allowed" % where)
        if r["query"] != OTHER:
            if not isinstance(r["query"], str) or r["query"] != canonical_query(r["query"]):
                errors.append("%s keeps a query that is not in its stored form" % where)
            elif terms is None:
                if r["impressions"] < MIN_IMPRESSIONS:
                    errors.append("%s keeps a query below the minimum impressions" % where)
                elif not query_shape_ok(r["query"]):
                    errors.append("%s keeps a query that the M15 rule drops" % where)
            elif not query_allowed(r["query"], terms, r["impressions"]):
                errors.append("%s keeps a query that the M15 rule drops" % where)
        key = (r["date"], r["page"], r["query"], r["country"], r["device"])
        if key in seen:
            errors.append("%s repeats a row" % where)
        seen.add(key)
    for n, s in enumerate(obj["sitemaps"] if isinstance(obj["sitemaps"], list) else [None]):
        where = "sitemaps[%d]" % n
        if not _check_keys(s, GSC_SITEMAP, where, errors):
            continue
        if (s["path"] != OTHER and not page_allowed(s["path"], obj["site"])) or s["type"] not in _SITEMAP_TYPES \
                or not all(v is None or (isinstance(v, str) and _TIME.match(v))
                           for v in (s["last_submitted"], s["last_downloaded"])) \
                or not isinstance(s["is_pending"], bool) or not isinstance(s["is_index"], bool) \
                or not _is_int(s["warnings"]) or not _is_int(s["errors"]) or not isinstance(s["contents"], list) \
                or len(s["contents"]) > 20:
            errors.append("%s has a bad value" % where)
            continue
        for m, c in enumerate(s["contents"]):
            w = "%s.contents[%d]" % (where, m)
            if _check_keys(c, GSC_CONTENT, w, errors) and (
                    not (isinstance(c["type"], str) and re.match(r"^[a-z]{1,20}\Z", c["type"]))
                    or not _is_int(c["submitted"]) or not _is_int(c["indexed"])):
                errors.append("%s has a bad value" % w)


# --------------------------------------------------------------------------- the payments snapshot

def pay_window(date):
    """(start, end) as YYYY-MM-DD: the PAY_WINDOW_DAYS days that end the day before the run date."""
    day = datetime.date.fromisoformat(str(date))
    end = day - datetime.timedelta(days=1)
    return (end - datetime.timedelta(days=PAY_WINDOW_DAYS - 1)).isoformat(), end.isoformat()


def _pay_record_ok(r, start, end):
    """True when an adapter's record has the eight keys with usable values (plan and country are judged later)."""
    if not isinstance(r, dict) or set(r) != set(PAY_ROW):
        return False
    if not (isinstance(r["date"], str) and DATE.match(r["date"]) and start <= r["date"] <= end):
        return False
    if not (isinstance(r["currency"], str) and _PAY_CURRENCY.match(r["currency"])):
        return False
    return all(_is_int(r[k]) for k in _PAY_NUMBERS)


def _pay_sum(rows, key):
    """Rows summed by key(row), sorted by that key. key returns the leading values of the result row."""
    out = {}
    for r in rows:
        k = key(r)
        got = out.setdefault(k, [0, 0, 0, 0])
        for i, name in enumerate(_PAY_NUMBERS):
            got[i] += r[name]
    return [k + tuple(out[k]) for k in sorted(out)]


def pay_rows(records, start, end):
    """(rows, daily, counts) of a payments snapshot from an adapter's records.

    A record is {"date", "plan", "country", "currency", "gross", "refunds", "payments", "refund_count"}: one
    payment, one refund or a total. A record with another key, a date outside the window, a currency that is
    not three capital letters or a number that is not a whole number of 0 or more is left out and counted
    (records_invalid). A plan that is not a plain id becomes "(other)", and so does a country that is not two
    letters. Then the records of one day, plan, country and currency are summed, every country with fewer
    than PAY_MIN_PAYMENTS payments in the whole window is summed into "(other)", and daily holds the total
    of each day and currency."""
    counts = dict.fromkeys(PAY_COUNTS, 0)
    kept, odd_plans, plain = [], set(), {}
    for r in records:
        counts["vendor_records"] += 1
        if not _pay_record_ok(r, start, end):
            counts["records_invalid"] += 1
            continue
        plan, country = r["plan"], r["country"]
        if not isinstance(plan, str):
            ok = False
        else:
            if plan not in plain:           # one check per plan id, not per record
                plain[plan] = bool(_PAY_PLAN.match(plan)) and not pii.scan(plan)
            ok = plain[plan]
        if not ok:
            odd_plans.add(repr(plan))
            plan = OTHER
        country = country.upper() if isinstance(country, str) else None
        if country is None or not _PAY_COUNTRY.match(country):
            country = OTHER
        kept.append(dict(r, plan=plan, country=country))
    counts["plans_other"] = len(odd_plans)
    per_country = {}
    for r in kept:
        per_country[r["country"]] = per_country.get(r["country"], 0) + r["payments"]
    small = set(c for c, n in per_country.items() if c != OTHER and n < PAY_MIN_PAYMENTS)
    counts["countries_other"] = len(small)
    for r in kept:
        if r["country"] in small:
            r["country"] = OTHER
    rows = [dict(zip(PAY_ROW, t)) for t in _pay_sum(kept, lambda r: (r["date"], r["plan"], r["country"],
                                                                      r["currency"]))]
    daily = [dict(zip(PAY_DAILY, t)) for t in _pay_sum(rows, lambda r: (r["date"], r["currency"]))]
    counts["rows"] = len(rows)
    return rows, daily, counts


def _validate_pay(obj, errors):
    if not _check_keys(obj, PAY_HEADER + PAY_LISTS, "the snapshot", errors):
        return
    if obj["schema"] != 1:
        errors.append("schema is not 1")
    if not isinstance(obj["tool"], str) or not _PAY_TOOL.match(obj["tool"]):
        errors.append("tool is not an adapter slug")
    for k in ("snapshot_date", "start_date", "end_date"):
        if not isinstance(obj[k], str) or not DATE.match(obj[k]):
            errors.append("%s is not a date" % k)
    if errors:
        return
    try:
        window = pay_window(obj["snapshot_date"])
    except ValueError:
        errors.append("snapshot_date is not a date")
        return
    if (obj["start_date"], obj["end_date"]) != window:
        errors.append("start_date and end_date are not the %d days before snapshot_date" % PAY_WINDOW_DAYS)
    if not isinstance(obj["generated_at"], str) or not _TIME.match(obj["generated_at"]):
        errors.append("generated_at is not a UTC time")
    if obj["amounts"] != PAY_AMOUNTS:
        errors.append("amounts is not %s" % PAY_AMOUNTS)
    if _check_keys(obj["filter"], PAY_FILTER, "filter", errors):
        if obj["filter"]["rule"] != PAY_RULE_TEXT or obj["filter"]["min_payments"] != PAY_MIN_PAYMENTS \
                or isinstance(obj["filter"]["min_payments"], bool):
            errors.append("filter does not name the country rule")
    start, end = window
    rows = obj["rows"] if isinstance(obj["rows"], list) else None
    if rows is None:
        errors.append("rows is not a list")
        rows = []
    if len(rows) > MAX_ROWS:
        errors.append("more than %d rows" % MAX_ROWS)
    good, last = [], None
    for n, r in enumerate(rows):
        where = "rows[%d]" % n
        if not _check_keys(r, PAY_ROW, where, errors):
            continue
        if not _pay_record_ok(r, start, end) \
                or not (r["plan"] == OTHER or (isinstance(r["plan"], str) and _PAY_PLAN.match(r["plan"]))) \
                or not (r["country"] == OTHER or (isinstance(r["country"], str) and _PAY_COUNTRY.match(r["country"]))):
            errors.append("%s has a bad value" % where)
            continue
        key = (r["date"], r["plan"], r["country"], r["currency"])
        if last is not None and key <= last:
            errors.append("%s repeats a row or is out of order" % where)
        last = key
        good.append(r)
    per_country = {}
    for r in good:
        per_country[r["country"]] = per_country.get(r["country"], 0) + r["payments"]
    small = sorted(c for c, n in per_country.items() if c != OTHER and n < PAY_MIN_PAYMENTS)
    if small:
        errors.append("%d countr%s with fewer than %d payments in the window not summed into %s"
                      % (len(small), "y" if len(small) == 1 else "ies", PAY_MIN_PAYMENTS, OTHER))
    daily = obj["daily"] if isinstance(obj["daily"], list) else None
    if daily is None:
        errors.append("daily is not a list")
    elif len(good) == len(rows):
        want = [dict(zip(PAY_DAILY, t)) for t in _pay_sum(good, lambda r: (r["date"], r["currency"]))]
        # Compared as text: in Python true equals 1, and a total is a whole number, never true.
        if json.dumps(daily) != json.dumps(want):
            errors.append("daily is not the total of the rows by day and currency")
    if _check_keys(obj["counts"], PAY_COUNTS, "counts", errors):
        c = obj["counts"]
        if not all(_is_int(c[k]) for k in PAY_COUNTS):
            errors.append("counts are not whole numbers")
        elif c["rows"] != len(rows):
            errors.append("counts.rows is not the number of rows")


def validate(vendor, text, terms=None, date=None):
    """[] when text is a valid snapshot of the vendor (and of the date, when given), else the errors.
    With terms, every query text must also pass the M15 rule against that list, and the snapshot
    must name that list. The text must be the snapshot's one text form (render), hold no personal
    data, no control character other than the line ends and no invisible character."""
    errors = []
    if vendor not in VENDORS:
        return ["unknown vendor"]
    if not isinstance(text, str):
        return ["the snapshot is not text"]
    if len(text.encode("utf-8")) > MAX_BYTES:
        return ["the snapshot is larger than %d bytes" % MAX_BYTES]
    try:
        obj = json.loads(text)
    except ValueError:
        return ["the snapshot is not JSON"]
    if not isinstance(obj, dict) or obj.get("vendor") != vendor:
        return ["the snapshot is not a %s snapshot" % vendor]
    if vendor == "pay":
        _validate_pay(obj, errors)
    else:
        _validate_gsc(obj, errors, terms)
    if date is not None and obj.get("snapshot_date") != date:
        errors.append("snapshot_date is not %s" % date)
    if errors:
        return errors
    try:
        canonical = render(obj)
    except ValueError as e:
        return [str(e)]
    if canonical != text:
        errors.append("the snapshot is not in its one text form")
    if re.search("[\x00-\x09\x0b-\x1f\x7f-\x9f\u2028\u2029]", text) or injection.INVISIBLE.search(text):
        errors.append("the snapshot holds a control or invisible character")
    found = pii.scan(text)
    if found:
        errors.append("the snapshot holds personal data (%s) at line %d" % (found[0]["kind"], found[0]["line"]))
    return errors


# --------------------------------------------------------------------------- scan and flag

# The characters a page address puts between its words. reading_hits reads them as spaces.
_WORD_GLUE = re.compile(r"[-_+/]+")


def reading_hits(lines):
    """[(pattern id, 1-based line)] that lib.injection finds in a line as a reader sees it: the line with
    its %-escapes decoded (unescaped_forms), and each form with - _ + and / read as spaces. A kept page
    address holds no space, so it can spell words only that way, and the raw scan never sees them:
    /you%20are%20now and /you-are-now count as "you are now" (review of the owner/reads-step1 branch)."""
    hits = []
    for i, line in enumerate(lines):
        forms, _settled = unescaped_forms(line)
        found = set()
        for form in forms + [_WORD_GLUE.sub(" ", f) for f in forms]:
            if form != line:
                found.update(pid for pid, _n in injection.scan_text(form))
        hits.extend((pid, i + 1) for pid in injection.PATTERN_IDS if pid in found)
    return hits


def add_reading_hits(hits, lines):
    """The hits of lib.injection over the lines, with the reading_hits that are not among them yet, by line."""
    have = set(hits)
    return sorted(list(hits) + [h for h in reading_hits(lines) if h not in have], key=lambda h: h[1])


def scan(text):
    """[(pattern id, 1-based line)] of lib.injection over the snapshot text, as written and as a reader
    sees each line (reading_hits)."""
    return add_reading_hits(injection.scan_text(text), str(text).split("\n"))


def flag_text(rel, hits):
    """A .flag file in the format of scripts/fetch_untrusted.sh: three comment lines, then one
    `<pattern id><TAB><line>` line per hit. The matched text is never copied."""
    lines = [
        "# Instruction-like text found in " + rel,
        "# pattern_id<TAB>line in the snapshot file. The matched text is not copied here.",
        "# Route to compliance_policy_reviewer; any related external action is T2 minimum.",
    ]
    lines += ["%s\t%d" % (pid, n) for pid, n in hits]
    return "\n".join(lines) + "\n"
