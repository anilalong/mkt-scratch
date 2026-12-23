"""scripts/analytics.sh and scripts/analytics.py: the vendor switch (PostHog or Cloudflare
Workers Analytics Engine), the named queries in policy/analytics-queries/, the read-only rule,
the placeholders, the Markdown table, and the Bash policy for the session commands.

No network: curl is the stub of tests/config/test_config_scripts.py, first on PATH.
"""

import json
import os
import re
import shutil
import sys
import unittest

from tests.config.test_config_scripts import ROOT, StubCurlCase, run
from tests.repo_state import IN_PRODUCT, seed_read, seed_rels

sys.path.insert(0, os.path.join(ROOT, "scripts"))

import analytics  # noqa: E402
from lib import bash_policy  # noqa: E402

ACCOUNT = "0123456789abcdef0123456789abcdef"
DATASET = "product_events"
CF_URL = "https://api.cloudflare.com/client/v4/accounts/%s/analytics_engine/sql" % ACCOUNT
PH_URL = "https://us.posthog.com/api/projects/12345/query/"
CF_RESPONSE = json.dumps({
    "meta": [{"name": "tool", "type": "String"}, {"name": "job_done", "type": "UInt64"},
             {"name": "job_error", "type": "UInt64"}],
    "data": [{"tool": "merge", "job_done": "120", "job_error": "3"},
             {"tool": "a|b", "job_done": 7.0, "job_error": 0}],
    "rows": 2, "rows_before_limit_at_least": 2})
SHIPPED = ("by-language", "by-tool", "funnel", "installs", "limits", "upsell")
QUERY_DIR = "policy/analytics-queries/"
SLUG = "acme/mkt-demo"

# The event layout the Cloudflare queries are written against: each event's properties in the
# order they are stored, blob2 onwards (blob1 and index1 hold the name, double1 is 1). Taken from
# the first product's event schema on 2026-10-20 (its events.ts, EVENTS).
EVENTS = {
    "tool_view": ("tool", "lang"),
    "job_start": ("tool", "file_count", "size_bucket", "page_bucket"),
    "job_done": ("tool", "duration_ms_bucket", "output_size_bucket"),
    "job_error": ("tool", "error_code"),
    "limit_hit": ("tool", "limit_type"),
    "pro_click": ("source",),
    "upsell_shown": ("tool", "reason"),
    "upsell_clicked": ("tool", "reason", "plan"),
    "pwa_install": ("platform",),
}
PLANS = ("pass", "pro")


class AnalyticsCase(StubCurlCase):
    script = os.path.join(ROOT, "scripts", "analytics.sh")

    def cloudflare(self, *args, **env):
        e = dict(self.env)
        e.update({"ANALYTICS_VENDOR": "cloudflare", "ANALYTICS_ACCOUNT_ID": ACCOUNT, "ANALYTICS_DATASET": DATASET,
                  "STUB_RESPONSE": CF_RESPONSE})
        e.update(env)
        return run([self.script] + list(args), self.tmp, e)

    def posthog(self, *args, **env):
        e = dict(self.env)
        e.update({"ANALYTICS_HOST": "us.posthog.com", "ANALYTICS_PROJECT_ID": "12345",
                  "STUB_RESPONSE": '{"results": [["$pageview", 42]], "columns": ["event", "count()"]}'})
        e.update(env)
        return run([self.script] + list(args), self.tmp, e)

    def body(self, suffix):
        files = self.curl_log()["files"]
        bodies = [v for k, v in files.items() if k.endswith(suffix)]
        self.assertEqual(len(bodies), 1, files)
        return bodies[0]

    def assert_refused_offline(self, p, needle="refused"):
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn(needle, p.stderr)
        self.assertEqual(p.stdout, "")
        self.assertFalse(os.path.exists(self.log), "curl must not run")


class CopyRepoCase(AnalyticsCase):
    """A copy of the two scripts and the seed's query folder (a product edits, adds and drops its own;
    in the template the seed is the live folder), so a test sends a known query or adds its own."""

    def setUp(self):
        super().setUp()
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, "scripts"))
        for name in ("analytics.sh", "analytics.py"):
            shutil.copy2(os.path.join(ROOT, "scripts", name), os.path.join(self.repo, "scripts", name))
        for rel in seed_rels():
            if rel.startswith(QUERY_DIR):
                dest = os.path.join(self.repo, *rel.split("/"))
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, "wb") as f:
                    f.write(seed_read(rel, binary=True))
        self.script = os.path.join(self.repo, "scripts", "analytics.sh")

    def query_file(self, vendor, name, text):
        d = os.path.join(self.repo, "policy", "analytics-queries", vendor)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, name + ".sql"), "w", encoding="utf-8") as f:
            f.write(text)


class VendorSwitchTest(CopyRepoCase):
    def test_cloudflare_request(self):
        p = self.cloudflare("query", "by-tool", "--days", "14")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout), json.loads(CF_RESPONSE))
        argv = self.curl_log()["argv"]
        self.assertEqual(argv[-1], CF_URL)
        self.assertEqual(argv[argv.index("-X") + 1], "POST")
        for opt in ("--proto", "=https", "--max-time", "60", "--data-binary"):
            self.assertIn(opt, argv)
        self.assertNotIn("--location", argv)
        # The SQL is the raw body, as Cloudflare's documented curl --data example sends it.
        self.assertFalse(any(a.lower().startswith("content-type") for a in argv))
        sql = self.body("body.sql")
        self.assertTrue(sql.startswith("SELECT "))
        self.assertIn("FROM %s " % DATASET, sql)
        self.assertIn("INTERVAL '14' DAY", sql)
        self.assertNotIn("\n", sql)

    def test_posthog_is_the_default_and_can_be_named(self):
        for vendor in (None, "", "posthog"):
            with self.subTest(vendor=vendor):
                if os.path.exists(self.log):
                    os.remove(self.log)
                env = {} if vendor is None else {"ANALYTICS_VENDOR": vendor}
                p = self.posthog("hogql", "SELECT count() FROM events WHERE event = '{dollar}pageview'", **env)
                self.assertEqual(p.returncode, 0, p.stderr)
                argv = self.curl_log()["argv"]
                self.assertEqual(argv[-1], PH_URL)
                self.assertIn("Content-Type: application/json", argv)
                self.assertEqual(json.loads(self.body("body.json")), {"query": {
                    "kind": "HogQLQuery", "query": "SELECT count() FROM events WHERE event = '$pageview'"}})

    def test_unknown_vendor_is_refused(self):
        for vendor in ("Cloudflare", "bigquery", "posthog cloudflare"):
            with self.subTest(vendor=vendor):
                p = self.cloudflare("query", "funnel", ANALYTICS_VENDOR=vendor)
                self.assert_refused_offline(p, "ANALYTICS_VENDOR must be posthog or cloudflare")

    def test_hogql_is_refused_for_cloudflare(self):
        p = self.cloudflare("hogql", "SELECT 1")
        self.assert_refused_offline(p, "hogql is PostHog's query language")

    def test_cloudflare_settings_are_required_and_checked(self):
        for env, needle in (({"ANALYTICS_ACCOUNT_ID": ""}, "ANALYTICS_ACCOUNT_ID is not set"),
                            ({"ANALYTICS_ACCOUNT_ID": "abc"}, "32 hexadecimal"),
                            ({"ANALYTICS_ACCOUNT_ID": ACCOUNT + "/../x"}, "32 hexadecimal"),
                            ({"ANALYTICS_ACCOUNT_ID": "evil.example.com"}, "32 hexadecimal")):
            with self.subTest(env=env):
                p = self.cloudflare("query", "funnel", **env)
                self.assert_refused_offline(p, needle)

    def test_cloudflare_ignores_the_posthog_settings(self):
        p = self.cloudflare("query", "funnel", ANALYTICS_HOST="evil.example.com", ANALYTICS_PROJECT_ID="1")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.curl_log()["argv"][-1], CF_URL)

    def test_http_error_prints_status_only_for_posthog(self):
        p = self.posthog("hogql", "SELECT 1", STUB_STATUS="400",
                         STUB_RESPONSE='{"errors": [{"code": 9106, "message": "posthog detail"}]}')
        self.assertEqual(p.returncode, 1)
        self.assertEqual(p.stdout, "")
        self.assertEqual(p.stderr, "analytics.sh: HTTP 400\n")

    def test_missing_token_is_named(self):
        """Regression: Cloudflare answers a missing or invalid token with HTTP 400 and error code
        9106, not 401 or 403. The script printed only "HTTP 400", the same as a SQL rejection, so a
        wrong network secret could not be told apart on Day 0. Bodies as the API sent them."""
        for message in ("Missing X-Auth-Key, X-Auth-Email or Authorization headers", "Authentication failed"):
            with self.subTest(message=message):
                body = json.dumps({"success": False, "errors": [{"code": 9106, "message": message}],
                                   "messages": [], "result": None})
                p = self.cloudflare("query", "funnel", "--table", STUB_STATUS="400", STUB_RESPONSE=body)
                self.assertEqual(p.returncode, 1)
                self.assertEqual(p.stdout, "")
                lines = p.stderr.splitlines()
                self.assertEqual(lines[0], "analytics.sh: HTTP 400")
                self.assertEqual(len(lines), 2, p.stderr)
                self.assertTrue(lines[1].startswith("analytics.sh: Cloudflare error 9106 (authentication: "), lines[1])
                self.assertIn("api.cloudflare.com", lines[1])
                self.assertTrue(lines[1].endswith(": " + message), lines[1])

    def test_other_errors_show_code_and_a_clean_short_message(self):
        """A SQL rejection shows its code and message, so Day 0 row D72 can name the construct."""
        long_message = "unknown function sumIf " + "x" * 400
        body = json.dumps({"success": False, "errors": [
            {"code": 7400, "message": "line one\nline two\x1b[31m red\u202e"},
            {"code": "12", "message": long_message},
            {"code": True, "message": "bool code"}, {"code": 1, "message": "fourth, not shown"}]})
        p = self.cloudflare("query", "funnel", STUB_STATUS="422", STUB_RESPONSE=body)
        self.assertEqual(p.returncode, 1)
        lines = p.stderr.splitlines()
        self.assertEqual(lines[0], "analytics.sh: HTTP 422")
        self.assertEqual(lines[1], "analytics.sh: Cloudflare error 7400: line one line two [31m red")
        self.assertTrue(lines[2].startswith("analytics.sh: Cloudflare error 12: unknown function sumIf xxx"))
        self.assertTrue(lines[2].endswith("..."))
        self.assertEqual(len(lines[2]), len("analytics.sh: Cloudflare error 12: ") + 200)
        self.assertEqual(lines[3], "analytics.sh: Cloudflare error: bool code")
        self.assertEqual(lines[4], "analytics.sh: 1 more errors not shown.")
        self.assertEqual(len(lines), 5)
        self.assertNotIn("fourth", p.stderr)
        for ch in p.stderr:
            self.assertTrue(ch == "\n" or " " <= ch <= "~", repr(ch))

    def test_a_body_without_the_envelope_is_shortened(self):
        for body, want in (("Bad query: sumIf is not supported\n\tat line 2", "Bad query: sumIf is not supported at line 2"),
                           ("<html>" + "y" * 500 + "</html>", "<html>" + "y" * 191 + "..."),
                           ('{"errors": []}', '{"errors": []}')):
            with self.subTest(body=body[:20]):
                p = self.cloudflare("query", "funnel", STUB_STATUS="500", STUB_RESPONSE=body)
                self.assertEqual(p.returncode, 1)
                self.assertEqual(p.stderr, "analytics.sh: HTTP 500\nanalytics.sh: Cloudflare's response: %s\n" % want)
        p = self.cloudflare("query", "funnel", STUB_STATUS="502", STUB_RESPONSE="")
        self.assertEqual(p.stderr, "analytics.sh: HTTP 502\n")

    def test_usage(self):
        for args in ((), ("query",), ("query", "funnel", "--days"), ("query", "funnel", "--weeks", "2"),
                     ("query", "funnel", "--table", "--table"), ("query", "funnel", "--days", "7", "--days", "8"),
                     ("sql", "SELECT 1"), ("hogql",), ("hogql", "SELECT 1", "extra")):
            with self.subTest(args=args):
                p = self.cloudflare(*args)
                self.assert_refused_offline(p, "usage")


class AuthHeaderTest(CopyRepoCase):
    def test_no_key_no_header(self):
        """The doer environment: the proxy attaches the network secret for api.cloudflare.com."""
        p = self.cloudflare("query", "funnel")
        self.assertEqual(p.returncode, 0, p.stderr)
        log = self.curl_log()
        self.assertFalse(any("Authorization" in a for a in log["argv"]))
        self.assertFalse(any("Authorization" in v for v in log["files"].values()))
        self.assertFalse(any(k.endswith("auth.hdr") for k in log["files"]))

    def test_key_goes_in_a_private_header_file(self):
        p = self.cloudflare("query", "funnel", ANALYTICS_API_KEY="cf_test_token_123")
        self.assertEqual(p.returncode, 0, p.stderr)
        log = self.curl_log()
        self.assertFalse(any("cf_test_token_123" in a for a in log["argv"]))
        self.assertIn("Authorization: Bearer cf_test_token_123\n", list(log["files"].values()))
        self.assertIn("-H", log["argv"])
        self.assertFalse(any("cf_test_token_123" in v for k, v in log["files"].items() if not k.endswith("auth.hdr")))

    def test_a_key_with_a_line_break_is_refused(self):
        """Regression: the key went into the curl header file with printf, so a line break in it
        added a header of its own (X-Forwarded-Host here). Refused before curl, never echoed."""
        for key in ("tok\r\nX-Forwarded-Host: other.example", "tok\nX-Evil: 1", "tok en", "tok\t", "t\u00f6k",
                    "tok\x7f"):
            with self.subTest(key=repr(key)):
                os.path.exists(self.log) and os.remove(self.log)
                for p in (self.cloudflare("query", "funnel", ANALYTICS_API_KEY=key),
                          self.posthog("hogql", "SELECT 1", ANALYTICS_API_KEY=key)):
                    self.assert_refused_offline(p, "ANALYTICS_API_KEY holds a space, a line break")
                    self.assertNotIn("tok", p.stderr)
                    self.assertNotIn("other.example", p.stderr)

    def test_posthog_key_unchanged(self):
        p = self.posthog("query", "funnel")
        self.assert_refused_offline(p, "no query named funnel for posthog")
        p = self.posthog("hogql", "SELECT 1", ANALYTICS_API_KEY="phx_test_key_123")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("Authorization: Bearer phx_test_key_123\n", list(self.curl_log()["files"].values()))


class ReadOnlyTest(CopyRepoCase):
    def test_named_queries_must_be_one_select(self):
        cases = {
            "delete": "DELETE FROM {{dataset}}",
            "two": "SELECT 1; DROP TABLE {{dataset}}",
            "insert": "INSERT INTO {{dataset}} VALUES (1)",
            "show": "SHOW TABLES",
            "with": "WITH x AS (SELECT 1) SELECT * FROM x",
            "empty": "  \n",
            "line-comment": "SELECT 1 -- note\nFROM {{dataset}}",
            "block-comment": "SELECT /* note */ 1 FROM {{dataset}}",
            "hash-comment": "SELECT 1 FROM {{dataset}} # note",
            "system": "SELECT * FROM system.tables",
            "alter": "SELECT 1 FROM {{dataset}} WHERE 1 = 1 UNION ALL ALTER",
            "trailing": "SELECT 1 FROM {{dataset}};",
        }
        for name, text in cases.items():
            self.query_file("cloudflare", name, text)
            with self.subTest(query=name):
                p = self.cloudflare("query", name)
                self.assert_refused_offline(p)

    def test_posthog_named_queries_are_checked_too(self):
        self.query_file("posthog", "bad", "SELECT 1 -- note")
        p = self.posthog("query", "bad")
        self.assert_refused_offline(p, "comments are not allowed")
        self.query_file("posthog", "drop", "DROP TABLE events")
        p = self.posthog("query", "drop")
        self.assert_refused_offline(p, "SELECT queries only")

    def test_inline_hogql_rules_unchanged(self):
        """The hogql path keeps the check it had: a '--' inside a string is not refused there."""
        p = self.posthog("hogql", "SELECT count() FROM events WHERE properties.x = 'a--b'")
        self.assertEqual(p.returncode, 0, p.stderr)
        for q in ("DELETE FROM events", "SELECT 1; DROP TABLE events", "show tables"):
            with self.subTest(query=q):
                if os.path.exists(self.log):
                    os.remove(self.log)
                self.assert_refused_offline(self.posthog("hogql", q))

    def test_check_select_unit(self):
        self.assertEqual(analytics.check_select("SELECT 1"), "SELECT 1")
        for q in ("select\n1", "Select 1 FROM t"):
            self.assertEqual(analytics.check_select(q), q)
        for q in ("", "x" * 20001, "UPDATE t SET a = 1", "SELECT 1 /*"):
            with self.subTest(query=q[:30]):
                with self.assertRaises(analytics.Refused):
                    analytics.check_select(q)
        # The inline hogql check reads string literals too, as it always did.
        with self.assertRaises(analytics.Refused):
            analytics.check_select("SELECT * FROM t WHERE a = 'grant'", named=False)

    def test_keywords_inside_string_literals_are_values(self):
        """Regression: 'rename-pdf-files', a real tool id, was refused as the keyword RENAME. A named
        query's keyword check skips single-quoted literals; ';' and comments count everywhere."""
        ok = ("SELECT SUM(_sample_interval) AS n FROM unplugpdf_events WHERE blob2 = 'rename-pdf-files' FORMAT JSON",
              "SELECT 1 FROM t WHERE a IN ('grant', 'drop-pages', 'system') AND b = 'it''s'",
              "SELECT 1 FROM t WHERE a = '' AND b = 'delete'")
        for q in ok:
            with self.subTest(query=q):
                self.assertEqual(analytics.check_select(q), q)
        refused = ("SELECT 1 FROM t WHERE a = 'x' OR DROP",              # outside the literal
                   "SELECT 'abc DROP",                                    # unterminated literal
                   "SELECT \"a'b\" DROP 'c'",                             # a quote inside an identifier
                   "SELECT 1 FROM t WHERE a = 'x\\' DROP'",               # a backslash: searched whole
                   "SELECT \"rename\" FROM t",                            # an identifier is not a literal
                   "SELECT 1 FROM t WHERE a = 'a;b'",                     # ';' anywhere
                   "SELECT 1 FROM t WHERE a = 'a--b'")                    # a comment anywhere
        for q in refused:
            with self.subTest(query=q):
                with self.assertRaises(analytics.Refused):
                    analytics.check_select(q)
        self.query_file("cloudflare", "rename", "SELECT SUM(_sample_interval) AS n FROM {{dataset}}\n"
                        "WHERE blob2 = 'rename-pdf-files' AND timestamp > now() - INTERVAL '{{days}}' DAY")
        p = self.cloudflare("query", "rename")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("blob2 = 'rename-pdf-files'", self.body("body.sql"))


class PlaceholderTest(CopyRepoCase):
    def test_days_range(self):
        for days in ("0", "91", "100", "-1", "7.5", "abc", "007", "07", "", " 7", "1e1"):
            with self.subTest(days=days):
                p = self.cloudflare("query", "funnel", "--days", days)
                self.assert_refused_offline(p, "--days must be a whole number from 1 to 90")
        for days, want in (("1", "'1'"), ("90", "'90'"), ("30", "'30'")):
            with self.subTest(days=days):
                os.path.exists(self.log) and os.remove(self.log)
                p = self.cloudflare("query", "funnel", "--days", days)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertIn("INTERVAL %s DAY" % want, self.body("body.sql"))

    def test_days_default_is_seven(self):
        p = self.cloudflare("query", "funnel")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("INTERVAL '7' DAY", self.body("body.sql"))

    def test_dataset_identifier(self):
        p = self.cloudflare("query", "funnel", ANALYTICS_DATASET="")
        self.assert_refused_offline(p, "ANALYTICS_DATASET is not set")
        for value in ("my-events", "1events", "a b", "x;drop", "events)", "a.b", "e" * 65, "events--"):
            with self.subTest(dataset=value):
                p = self.cloudflare("query", "funnel", ANALYTICS_DATASET=value)
                self.assert_refused_offline(p, "ANALYTICS_DATASET must be an identifier")
        for value in ("product_events", "_x", "Events2"):
            with self.subTest(dataset=value):
                os.path.exists(self.log) and os.remove(self.log)
                p = self.cloudflare("query", "funnel", ANALYTICS_DATASET=value)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertIn("FROM %s WHERE" % value, self.body("body.sql"))

    def test_dataset_keyword_is_refused_after_rendering(self):
        p = self.cloudflare("query", "funnel", ANALYTICS_DATASET="system")
        self.assert_refused_offline(p, "SYSTEM")

    def test_a_query_without_dataset_needs_no_dataset(self):
        self.query_file("cloudflare", "plain", "SELECT 1 FROM t WHERE timestamp > now() - INTERVAL '{{days}}' DAY")
        p = self.cloudflare("query", "plain", ANALYTICS_DATASET="")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.body("body.sql"), "SELECT 1 FROM t WHERE timestamp > now() - INTERVAL '7' DAY")

    def test_unknown_or_broken_placeholders(self):
        for name, text in (("table", "SELECT 1 FROM {{table}}"), ("broken", "SELECT 1 FROM {{ dataset"),
                           ("closing", "SELECT 1 FROM x }}"), ("nested", "SELECT 1 FROM {{{{days}}}}")):
            self.query_file("cloudflare", name, text)
            with self.subTest(query=name):
                p = self.cloudflare("query", name)
                self.assert_refused_offline(p)

    def test_query_names(self):
        for name in ("../funnel", "Funnel", "funnel.sql", "SELECT 1", "", "-x", "a/b", "nope"):
            with self.subTest(name=name):
                p = self.cloudflare("query", name)
                self.assert_refused_offline(p)

    def test_a_link_out_of_the_folder_is_refused(self):
        outside = os.path.join(self.tmp, "outside.sql")
        with open(outside, "w", encoding="utf-8") as f:
            f.write("SELECT 1")
        os.symlink(outside, os.path.join(self.repo, "policy", "analytics-queries", "cloudflare", "sneaky.sql"))
        p = self.cloudflare("query", "sneaky")
        self.assert_refused_offline(p, "no query named sneaky")

    def test_posthog_query_from_its_own_folder(self):
        self.query_file("posthog", "pageviews",
                        "SELECT count() FROM events\nWHERE event = '$pageview'\n"
                        "AND timestamp > now() - INTERVAL {{days}} DAY")
        p = self.posthog("query", "pageviews", "--days", "28")
        self.assertEqual(p.returncode, 0, p.stderr)
        argv = self.curl_log()["argv"]
        self.assertEqual(argv[-1], PH_URL)
        self.assertIn("Content-Type: application/json", argv)
        self.assertEqual(json.loads(self.body("body.json")), {"query": {
            "kind": "HogQLQuery",
            "query": "SELECT count() FROM events WHERE event = '$pageview' AND timestamp > now() - INTERVAL 28 DAY"}})
        # A Cloudflare product never reads the PostHog folder, and the other way round.
        p = self.cloudflare("query", "pageviews")
        self.assertEqual(p.returncode, 2)
        self.assertIn("no query named pageviews for cloudflare", p.stderr)


class ShippedQueriesTest(AnalyticsCase):
    """The seed's queries (tests/seed/) hold the shipped shape. This repository's own are the seed in
    the template; a product edits, adds and drops its own, so only the rules are checked there."""

    def query_text(self, name):
        return seed_read(QUERY_DIR + "cloudflare/%s.sql" % name)

    def live_names(self):
        if not IN_PRODUCT:
            return SHIPPED
        folder = os.path.join(ROOT, "policy", "analytics-queries", "cloudflare")
        return sorted(n[:-4] for n in os.listdir(folder) if n.endswith(".sql")) if os.path.isdir(folder) else []

    def live_text(self, name):
        with open(os.path.join(ROOT, "policy", "analytics-queries", "cloudflare", name + ".sql"), encoding="utf-8") as f:
            return f.read()

    def test_the_shipped_set(self):
        seeded = sorted(r[len(QUERY_DIR):] for r in seed_rels() if r.startswith(QUERY_DIR))
        self.assertEqual(seeded, sorted(["README.md"] + ["cloudflare/%s.sql" % n for n in SHIPPED]))
        readme = seed_read(QUERY_DIR + "README.md")
        for name in SHIPPED:
            self.assertIn("| `%s` |" % name, readme)
        folder = os.path.join(ROOT, "policy", "analytics-queries", "cloudflare")
        if not IN_PRODUCT:
            self.assertEqual(sorted(n[:-4] for n in os.listdir(folder) if n.endswith(".sql")), list(SHIPPED))
            self.assertEqual(sorted(os.listdir(folder)), sorted(n + ".sql" for n in SHIPPED))
            self.assertFalse(os.path.isdir(os.path.join(ROOT, "policy", "analytics-queries", "posthog")))
            # A product rewrites its README as it likes; the seed's rows are checked above.
            with open(os.path.join(ROOT, "policy", "analytics-queries", "README.md"), encoding="utf-8") as f:
                readme = f.read()
            for name in SHIPPED:
                self.assertIn("| `%s` |" % name, readme)

    def test_each_query_renders_and_is_sent(self):
        for name in SHIPPED:
            with self.subTest(seed=name):
                sql = analytics.render(self.query_text(name), 30, DATASET)
                self.assertTrue(sql.endswith(" FORMAT JSON"), sql)
                self.assertIn(" FROM %s WHERE timestamp > now() - INTERVAL '30' DAY AND blob1 " % DATASET, sql)
        for name in self.live_names():
            with self.subTest(query=name):
                os.path.exists(self.log) and os.remove(self.log)
                p = self.cloudflare("query", name, "--days", "30")
                self.assertEqual(p.returncode, 0, p.stderr)
                sql = self.body("body.sql")
                self.assertTrue(sql.startswith("SELECT "), sql)
                if not IN_PRODUCT:  # the seed's window and layout; a product's own query may differ
                    self.assertTrue(sql.endswith(" FORMAT JSON"), sql)
                    self.assertIn(" FROM %s WHERE timestamp > now() - INTERVAL '30' DAY AND blob1 " % DATASET, sql)
                self.assertNotRegex(sql, r"\{\{|\}\}|;|--|/\*|#")
                self.assertEqual(analytics.check_select(sql), sql)

    def test_counts_respect_sampling(self):
        """Analytics Engine samples: a count is SUM(_sample_interval), never count()."""
        for name in self.live_names():
            with self.subTest(query=name):
                sql = self.live_text(name)
                self.assertNotRegex(sql, r"(?i)\bcount\s*\(")
                aggregates = re.findall(r"(?i)\b(sum|sumIf)\s*\(([^,)]*)", sql)
                self.assertTrue(aggregates)
                for _fn, first in aggregates:
                    self.assertEqual(first.strip(), "_sample_interval")

    def test_written_against_the_event_layout(self):
        """Every event a seed query names exists, and every blobN it reads is that event's property
        N-1 in schema order (blob1 is the name). A product's queries follow its own schema."""
        for name in SHIPPED:
            with self.subTest(query=name):
                sql = self.query_text(name)
                where = sql.split("WHERE", 1)[1]
                events = re.findall(r"'([a-z_]+)'", where.split("GROUP BY", 1)[0])
                self.assertTrue(events)
                for e in events:
                    self.assertIn(e, EVENTS)
                for n, alias in re.findall(r"\bblob(\d+) AS ([a-z_]+)", sql):
                    for e in events:
                        props = EVENTS[e]
                        self.assertGreater(len(props), int(n) - 2, "%s has no blob%s" % (e, n))
                        self.assertEqual(props[int(n) - 2], alias, "%s blob%s" % (e, n))
                for n, value in re.findall(r"\bblob(\d+) = '([a-z_]+)'", sql):
                    if n == "1":
                        self.assertIn(value, EVENTS)
                    else:
                        # upsell: blob4 is upsell_clicked's plan.
                        self.assertEqual((n, EVENTS["upsell_clicked"][int(n) - 2]), ("4", "plan"))
                        self.assertIn(value, PLANS)

    def test_funnel_and_upsell_columns(self):
        funnel = self.query_text("funnel")
        for e in ("tool_view", "job_start", "job_done", "upsell_shown", "upsell_clicked", "pro_click"):
            self.assertIn("sumIf(_sample_interval, blob1 = '%s') AS %s" % (e, e), funnel)
        self.assertIn("toStartOfDay(timestamp) AS day_utc", funnel)
        upsell = self.query_text("upsell")
        for col in ("reason", "upsell_shown", "upsell_clicked", "clicked_pass", "clicked_pro"):
            self.assertIn(" AS %s" % col, upsell)


class TableTest(CopyRepoCase):
    def test_cloudflare_table(self):
        p = self.cloudflare("query", "by-tool", "--table")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, "| tool | job_done | job_error |\n"
                                   "| --- | --- | --- |\n"
                                   "| merge | 120 | 3 |\n"
                                   "| a\\|b | 7 | 0 |\n")

    def test_posthog_table(self):
        p = self.posthog("hogql", "SELECT event, count() FROM events GROUP BY event", "--table")
        self.assertEqual(p.returncode, 2, "hogql takes no options")
        p = self.posthog("hogql", "SELECT event, count() FROM events GROUP BY event")
        self.assertEqual(p.returncode, 0, p.stderr)
        doc = json.loads(p.stdout)
        self.assertEqual(analytics.markdown(doc), "| event | count() |\n| --- | --- |\n| $pageview | 42 |\n")

    def test_empty_and_long_results(self):
        empty = json.dumps({"meta": [{"name": "lang", "type": "String"}], "data": [], "rows": 0})
        p = self.cloudflare("query", "by-language", "--table", STUB_RESPONSE=empty)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, "| lang |\n| --- |\n\nNo rows.\n")
        many = json.dumps({"meta": [{"name": "n", "type": "UInt64"}], "data": [{"n": i} for i in range(130)]})
        p = self.cloudflare("query", "by-language", "--table", STUB_RESPONSE=many)
        self.assertEqual(p.returncode, 0, p.stderr)
        lines = p.stdout.splitlines()
        self.assertEqual(len([l for l in lines if l.startswith("| ") and l[2:3].isdigit()]), 100)
        self.assertEqual(lines[-1], "30 more rows not shown.")

    def test_cells_are_cleaned(self):
        doc = {"meta": [{"name": "x"}], "data": [{"x": "line\nbreak"}, {"x": "y" * 200}, {"x": None}, {"x": True}]}
        md = analytics.markdown(doc).splitlines()
        self.assertEqual(md[2], "| line break |")
        self.assertEqual(md[3], "| " + "y" * 77 + "... |")
        self.assertEqual(md[4:], ["|  |", "| true |"])

    def test_not_a_table(self):
        for body in ('{"success": false, "errors": []}', "not json", "[1, 2]"):
            with self.subTest(body=body):
                p = self.cloudflare("query", "funnel", "--table", STUB_RESPONSE=body)
                self.assertEqual(p.returncode, 1)
                self.assertEqual(p.stdout, "")
                self.assertIn("not a table", p.stderr)

    def test_without_table_the_json_is_printed(self):
        p = self.cloudflare("query", "funnel")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout), json.loads(CF_RESPONSE))


class BashPolicyTest(unittest.TestCase):
    """The session commands pass the PreToolUse Bash rule; inline SQL with shell metacharacters does not."""

    def check(self, cmd):
        return bash_policy.check(cmd, SLUG, ROOT, cwd=ROOT)

    def test_named_queries_are_allowed(self):
        cmds = ["scripts/analytics.sh query funnel --days 7", "scripts/analytics.sh query funnel --days 7 --table",
                "scripts/analytics.sh query funnel"]
        cmds += ["scripts/analytics.sh query %s --days 28 --table" % n for n in SHIPPED]
        for cmd in cmds:
            with self.subTest(command=cmd):
                self.assertEqual(self.check(cmd), (True, "", ""))

    def test_inline_sql_with_metacharacters_is_denied(self):
        for cmd in ("scripts/analytics.sh hogql \"SELECT count() FROM events WHERE event = '$pageview'\"",
                    "scripts/analytics.sh query \"SELECT 1 FROM product_events WHERE timestamp > now()\"",
                    "scripts/analytics.sh query 'SELECT 1 FROM x WHERE a < 2'",
                    "scripts/analytics.sh hogql 'SELECT 1; DROP TABLE events'",
                    "scripts/analytics.sh query funnel --days 7 > out.json",
                    "scripts/analytics.sh query funnel --days 7 | head",
                    "scripts/analytics.sh query funnel --days $DAYS",
                    "ANALYTICS_VENDOR=posthog scripts/analytics.sh query funnel",
                    "curl -H 'Authorization: Bearer x' --data 'SELECT 1' https://api.cloudflare.com/client/v4/accounts"):
            with self.subTest(command=cmd):
                ok, rule, _reason = self.check(cmd)
                self.assertFalse(ok, cmd)
                self.assertIn(rule, ("bash-chars", "bash-command", "bash-expansion"))

    def test_quoted_sql_that_passes_the_rule_is_refused_by_the_script(self):
        """Quotes without metacharacters pass the Bash rule; the script then refuses the text as a
        query name, before any network call."""
        cmd = "scripts/analytics.sh query 'SELECT blob1 FROM events'"
        self.assertTrue(self.check(cmd)[0])
        with self.assertRaises(analytics.Refused):
            analytics.query_path("cloudflare", "SELECT blob1 FROM events")


if __name__ == "__main__":
    unittest.main()
