#!/usr/bin/env python3
"""The logic behind scripts/analytics.sh (docs/CONTRACTS.md section 10, "Analytics reads").

Read-only product analytics (scope R) from one of two vendors, chosen by ANALYTICS_VENDOR:

    posthog     (the default) HogQL through POST https://$ANALYTICS_HOST/api/projects/$ANALYTICS_PROJECT_ID/query/
                with the JSON body {"query": {"kind": "HogQLQuery", "query": "<query>"}}
    cloudflare  Workers Analytics Engine SQL through
                POST https://api.cloudflare.com/client/v4/accounts/$ANALYTICS_ACCOUNT_ID/analytics_engine/sql
                with the SQL text as the body

Subcommands (the wrapper passes its own arguments through):

    prepare DIR hogql '<SELECT query>'               PostHog only: an inline HogQL query, as before
    prepare DIR query NAME [--days N] [--table]      a named query, policy/analytics-queries/<vendor>/NAME.sql
    table FILE                                       a JSON response as a small Markdown table
    error FILE                                       what a non-2xx response says (Cloudflare: each error's
                                                     code and a cleaned, shortened message), for stderr

prepare writes DIR/request (four lines: url, content type or empty, body path, table yes or no)
and the body file. It makes no network call; the wrapper runs the one curl call. Exit 2 on a
usage, environment or refused query, before any network call.

Named queries exist because the doer Bash rule denies $, <, > and the other metacharacters in a
command, so a session never types SQL: it names a query the owner reviewed. A query file holds
one SELECT and may use two placeholders: {{days}}, the --days value (an integer from 1 to 90,
default 7), and {{dataset}}, ANALYTICS_DATASET checked as an identifier. Every query sent, inline
or named, is one SELECT statement: no ';', no write or admin keyword. A named query also may hold
no comment ('--', '/*', '#'), and its keyword check skips single-quoted string literals, so a value
such as 'rename-pdf-files' is not read as RENAME (a query with a backslash is searched whole); the
';' and comment checks read the whole text.
ANALYTICS_API_KEY, when set, must be printable ASCII without spaces: the wrapper writes it into a
header file, where a line break would add a header of its own. Standard library only, Python 3.9.
"""

import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QUERY_DIR = os.path.join(ROOT, "policy", "analytics-queries")
VENDORS = ("posthog", "cloudflare")
DEFAULT_VENDOR = "posthog"
CLOUDFLARE_HOST = "api.cloudflare.com"
DAYS_MIN, DAYS_MAX, DAYS_DEFAULT = 1, 90, 7
MAX_QUERY = 20000
TABLE_ROWS = 100
TABLE_CELL = 80
USAGE = ("usage: scripts/analytics.sh query <name> [--days N] [--table]\n"
         "       scripts/analytics.sh hogql '<SELECT query>'   (ANALYTICS_VENDOR posthog only)")

NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,47}\Z")
DAYS_RE = re.compile(r"^[1-9][0-9]?\Z")
DATASET_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}\Z")
ACCOUNT_RE = re.compile(r"^[0-9A-Fa-f]{32}\Z")
HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]{0,252}\Z")
PROJECT_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}\Z")
PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
PLACEHOLDERS = ("days", "dataset")
WRITE_WORDS = re.compile(r"(?i)\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|attach|detach|rename"
                         r"|optimize|kill|system)\b")
COMMENT_RE = re.compile(r"--|/\*|\*/|#")
# An API key or token: printable ASCII, no space. Anything else would break the header line.
KEY_RE = re.compile(r"^[\x21-\x7e]+\Z")
ERROR_BYTES = 65536
ERROR_TEXT = 200
ERROR_ITEMS = 3
# Cloudflare API error codes with their meaning for this script, each one observed live: 9106 is
# what the API answers (HTTP 400) when no token arrives or the token is not valid (review of
# 2026-10-20, COMPAT.md item 196). Any other code prints with Cloudflare's own message.
CLOUDFLARE_ERRORS = {
    9106: "authentication: the API token is missing or not valid; check the network secret (host "
          "api.cloudflare.com, header Authorization: Bearer <token>)",
}


class Refused(Exception):
    """A usage, environment or query error: exit 2, no network call."""

    def __init__(self, message, refused=False):
        Exception.__init__(self, message)
        self.refused = refused


def refuse(message):
    raise Refused(message, refused=True)


def vendor(env=None):
    env = os.environ if env is None else env
    v = (env.get("ANALYTICS_VENDOR") or "").strip()
    if not v:
        return DEFAULT_VENDOR
    if v not in VENDORS:
        raise Refused("ANALYTICS_VENDOR must be posthog or cloudflare (unset means posthog)")
    return v


def check_select(q, named=True):
    """Refuse anything but one SELECT statement. named=False keeps the inline hogql check as it was
    before named queries existed: comments allowed, and string literals searched for keywords too.
    For a named query the write and admin keywords are searched outside single-quoted literals,
    and ';' and comments anywhere."""
    if not q:
        refuse("empty query")
    if len(q) > MAX_QUERY:
        refuse("query longer than %d characters" % MAX_QUERY)
    if not re.match(r"(?is)^select\b", q):
        refuse("read scope R allows SELECT queries only")
    if ";" in q:
        refuse("one statement only; remove ';'")
    if named and COMMENT_RE.search(q):
        refuse("comments are not allowed in a query ('--', '/*', '#')")
    w = WRITE_WORDS.search(outside_literals(q) if named else q)
    if w:
        refuse("write or admin keyword '%s' is not allowed in a read query" % w.group(1).upper())
    return q


def outside_literals(q):
    """The query with every single-quoted string literal emptied, read left to right as the SQL
    engine reads it: a double-quoted or backquoted identifier stays as it is, and a quote inside it
    opens nothing; an unterminated literal stays. A query with a backslash is returned whole,
    because engines differ on backslash escapes, so its keywords are searched everywhere."""
    if "\\" in q:
        return q
    out, i, n = [], 0, len(q)
    while i < n:
        ch = q[i]
        if ch in "\"`":
            j = q.find(ch, i + 1)
            j = n - 1 if j < 0 else j
            out.append(q[i:j + 1])
            i = j + 1
        elif ch == "'":
            j = q.find("'", i + 1)
            if j < 0:
                out.append(q[i:])
                break
            out.append("''")
            i = j + 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def parse_days(value):
    if value is None:
        return DAYS_DEFAULT
    if not DAYS_RE.match(value) or not DAYS_MIN <= int(value) <= DAYS_MAX:
        refuse("--days must be a whole number from %d to %d" % (DAYS_MIN, DAYS_MAX))
    return int(value)


def query_path(vendor_name, name, base_dir=None):
    """The file of a named query, inside policy/analytics-queries/<vendor>/ after resolving links."""
    if not NAME_RE.match(name or ""):
        refuse("a query name is lowercase letters, digits, - or _ (the file policy/analytics-queries/%s/<name>.sql)"
               % vendor_name)
    base = os.path.realpath(os.path.join(base_dir or QUERY_DIR, vendor_name))
    path = os.path.realpath(os.path.join(base, name + ".sql"))
    if os.path.dirname(path) != base or not os.path.isfile(path):
        refuse("no query named %s for %s (policy/analytics-queries/%s/%s.sql)" % (name, vendor_name, vendor_name, name))
    return path


def render(template, days, dataset):
    """The SQL to send: placeholders filled, lines joined with single spaces, then checked."""
    used = set(PLACEHOLDER_RE.findall(template))
    unknown = sorted(used - set(PLACEHOLDERS))
    if unknown:
        refuse("unknown placeholder {{%s}}; a query may use {{days}} and {{dataset}}" % unknown[0])
    values = {"days": str(days)}
    if "dataset" in used:
        dataset = (dataset or "").strip()
        if not dataset:
            raise Refused("ANALYTICS_DATASET is not set; the query reads {{dataset}}")
        if not DATASET_RE.match(dataset):
            raise Refused("ANALYTICS_DATASET must be an identifier: letters, digits and _, not starting with a digit")
        values["dataset"] = dataset
    text = PLACEHOLDER_RE.sub(lambda m: values[m.group(1)], template)
    if "{{" in text or "}}" in text:
        refuse("a placeholder is not of the form {{days}} or {{dataset}}")
    sql = " ".join(line.strip() for line in text.splitlines() if line.strip())
    return check_select(sql, named=True)


def load_query(vendor_name, name, days, env, base_dir=None):
    path = query_path(vendor_name, name, base_dir)
    with open(path, "rb") as f:
        raw = f.read(MAX_QUERY + 1)
    if len(raw) > MAX_QUERY:
        refuse("query file longer than %d bytes" % MAX_QUERY)
    try:
        template = raw.decode("utf-8")
    except UnicodeDecodeError:
        refuse("the query file is not UTF-8")
    return render(template, days, env.get("ANALYTICS_DATASET"))


def endpoint(vendor_name, env):
    """(url, content type) of the vendor's query API, from the environment."""
    if vendor_name == "posthog":
        host = env.get("ANALYTICS_HOST") or ""
        project = env.get("ANALYTICS_PROJECT_ID") or ""
        if not host:
            raise Refused("ANALYTICS_HOST is not set")
        if not project:
            raise Refused("ANALYTICS_PROJECT_ID is not set")
        if not HOST_RE.match(host):
            raise Refused("ANALYTICS_HOST must be a bare host name, for example us.posthog.com")
        if not PROJECT_RE.match(project):
            raise Refused("ANALYTICS_PROJECT_ID must be letters, digits, - or _")
        return "https://%s/api/projects/%s/query/" % (host, project), "application/json"
    account = env.get("ANALYTICS_ACCOUNT_ID") or ""
    if not account:
        raise Refused("ANALYTICS_ACCOUNT_ID is not set")
    if not ACCOUNT_RE.match(account):
        raise Refused("ANALYTICS_ACCOUNT_ID must be the 32 hexadecimal characters of the Cloudflare account id")
    # No Content-Type of our own: the SQL is the raw body, sent as Cloudflare's documented curl --data example does.
    return "https://%s/client/v4/accounts/%s/analytics_engine/sql" % (CLOUDFLARE_HOST, account), ""


def check_key(env):
    """Refuse an ANALYTICS_API_KEY with a space, a line break or any character outside printable
    ASCII: the wrapper writes it into a curl header file, where a line break starts another header.
    The message never repeats the key."""
    key = env.get("ANALYTICS_API_KEY") or ""
    if key and not KEY_RE.match(key):
        raise Refused("ANALYTICS_API_KEY holds a space, a line break or a character outside printable ASCII; "
                      "set it again from the vendor's page (the value is not shown)")


def parse_args(args):
    """(mode, value, days, table) from the wrapper's arguments."""
    if len(args) == 2 and args[0] == "hogql":
        return "hogql", args[1], None, False
    if not args or args[0] != "query" or len(args) < 2:
        raise Refused(USAGE)
    name, rest = args[1], list(args[2:])
    days, table, seen = None, False, set()
    while rest:
        a = rest.pop(0)
        if a in seen:
            raise Refused("%s given twice\n%s" % (a, USAGE))
        seen.add(a)
        if a == "--table":
            table = True
        elif a == "--days" and rest:
            days = rest.pop(0)
        else:
            raise Refused(USAGE)
    return "query", name, days, table


def prepare(out_dir, args, env=None, base_dir=None):
    """Validate everything and write the request; returns the request lines."""
    env = os.environ if env is None else env
    mode, value, days_text, table = parse_args(args)
    v = vendor(env)
    if mode == "hogql" and v != "posthog":
        raise Refused("hogql is PostHog's query language; with ANALYTICS_VENDOR=%s run "
                      "scripts/analytics.sh query <name> [--days N]" % v)
    url, ctype = endpoint(v, env)
    check_key(env)
    if mode == "hogql":
        q = check_select(value.replace("{dollar}", "$").strip(), named=False)
    else:
        days = parse_days(days_text)
        q = load_query(v, value, days, env, base_dir)
    if v == "posthog":
        body_path = os.path.join(out_dir, "body.json")
        with open(body_path, "w", encoding="utf-8") as f:
            json.dump({"query": {"kind": "HogQLQuery", "query": q}}, f)
    else:
        body_path = os.path.join(out_dir, "body.sql")
        with open(body_path, "w", encoding="utf-8") as f:
            f.write(q)
    lines = [url, ctype, body_path, "yes" if table else "no"]
    with open(os.path.join(out_dir, "request"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return lines


# ---------------------------------------------------------------- the Markdown table

def _cell(value):
    if value is None:
        s = ""
    elif isinstance(value, bool):
        s = "true" if value else "false"
    elif isinstance(value, float) and value.is_integer():
        s = str(int(value))
    elif isinstance(value, (dict, list)):
        s = json.dumps(value, ensure_ascii=False, sort_keys=True)
    else:
        s = str(value)
    s = "".join(ch if ch.isprintable() else " " for ch in s).strip()
    if len(s) > TABLE_CELL:
        s = s[:TABLE_CELL - 3] + "..."
    return s.replace("|", "\\|")


def table_of(doc):
    """(columns, rows) from a Cloudflare JSON response (meta, data) or a PostHog one (columns,
    results). None when the response has neither shape."""
    if not isinstance(doc, dict):
        return None
    if isinstance(doc.get("meta"), list) and isinstance(doc.get("data"), list):
        cols = [str(m.get("name", "")) if isinstance(m, dict) else str(m) for m in doc["meta"]]
        rows = []
        for r in doc["data"]:
            if isinstance(r, dict):
                rows.append([r.get(c) for c in cols])
            elif isinstance(r, list):
                rows.append(list(r))
            else:
                return None
        return cols, rows
    if isinstance(doc.get("columns"), list) and isinstance(doc.get("results"), list):
        cols = [str(c) for c in doc["columns"]]
        rows = [list(r) if isinstance(r, list) else [r] for r in doc["results"]]
        return cols, rows
    return None


def markdown(doc):
    t = table_of(doc)
    if t is None:
        return None
    cols, rows = t
    if not cols:
        return None
    out = ["| " + " | ".join(_cell(c) for c in cols) + " |", "|" + " --- |" * len(cols)]
    for r in rows[:TABLE_ROWS]:
        cells = (list(r) + [None] * len(cols))[:len(cols)]
        out.append("| " + " | ".join(_cell(c) for c in cells) + " |")
    if not rows:
        out.append("")
        out.append("No rows.")
    elif len(rows) > TABLE_ROWS:
        out.append("")
        out.append("%d more rows not shown." % (len(rows) - TABLE_ROWS))
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- an HTTP error

def _clean(text, limit=ERROR_TEXT):
    """One line of printable ASCII, at most limit characters."""
    s = "".join(ch if " " <= ch <= "~" else " " for ch in str(text))
    s = " ".join(s.split())
    if len(s) > limit:
        s = s[:limit - 3] + "..."
    return s


def error_lines(vendor_name, raw):
    """What a non-2xx response says, as lines for stderr. Cloudflare: each error's code (with its
    meaning when known) and its message, cleaned and shortened; a body without the API's error
    envelope gives its first characters, cleaned. PostHog: nothing (the status says it)."""
    if vendor_name != "cloudflare" or not raw:
        return []
    text = raw.decode("utf-8", "replace")
    try:
        doc = json.loads(text)
    except ValueError:
        doc = None
    errors = doc.get("errors") if isinstance(doc, dict) else None
    if not isinstance(errors, list) or not errors:
        s = _clean(text)
        return ["Cloudflare's response: %s" % s] if s else []
    out = []
    for e in errors[:ERROR_ITEMS]:
        if not isinstance(e, dict):
            continue
        code = e.get("code")
        if isinstance(code, bool) or not isinstance(code, (int, str)) or not re.match(r"^[0-9]{1,9}\Z", str(code)):
            code = None
        else:
            code = int(code)
        message = _clean(e.get("message") or "")
        head = "Cloudflare error %d" % code if code is not None else "Cloudflare error"
        if code in CLOUDFLARE_ERRORS:
            head += " (%s)" % CLOUDFLARE_ERRORS[code]
        out.append(head + (": " + message if message else ""))
    if len(errors) > ERROR_ITEMS:
        out.append("%d more errors not shown." % (len(errors) - ERROR_ITEMS))
    return out


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        if len(argv) >= 2 and argv[0] == "prepare":
            prepare(argv[1], argv[2:])
            return 0
        if len(argv) == 2 and argv[0] == "table":
            try:
                with open(argv[1], encoding="utf-8") as f:
                    doc = json.load(f)
            except (OSError, ValueError):
                doc = None
            md = markdown(doc)
            if md is None:
                sys.stderr.write("analytics.sh: the response is not a table (no meta and data, no columns and "
                                 "results); run the query without --table to see it\n")
                return 1
            sys.stdout.write(md)
            return 0
        if len(argv) == 2 and argv[0] == "error":
            try:
                with open(argv[1], "rb") as f:
                    raw = f.read(ERROR_BYTES)
            except OSError:
                raw = b""
            for line in error_lines(vendor(), raw):
                sys.stderr.write("analytics.sh: %s\n" % line)
            return 0
        raise Refused(USAGE)
    except Refused as e:
        sys.stderr.write("analytics.sh: %s%s\n" % ("refused: " if e.refused else "", e))
        return 2


if __name__ == "__main__":
    sys.exit(main())
