"""Job fetch of data-pull-google: the switch, the variables, the Google token by Workload Identity Federation,
the reports, and the artifact (scripts/control/data_pull_google.py). FakeGoogle answers; nothing leaves the
machine."""

import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
import urllib.parse
from unittest import mock

from tests.data_pull import support as s
from lib import snapshot  # noqa: E402

dpg = s.dpg

# On a GitHub runner GITHUB_ACTIONS is "true", so google_token prints ::add-mask:: lines with each token. The
# tests here run as on a laptop, so the log checks see the same output everywhere and no fake token reaches
# the CI log. TokenTest.test_masks_only_in_actions sets it to "true" itself.
_NOT_A_RUNNER = mock.patch.dict(os.environ, {"GITHUB_ACTIONS": ""})


def setUpModule():
    _NOT_A_RUNNER.start()


def tearDownModule():
    _NOT_A_RUNNER.stop()


@contextlib.contextmanager
def fake_google(fake):
    with mock.patch.object(dpg, "TRANSPORT", fake):
        yield fake


class SwitchTest(unittest.TestCase):
    def test_exactly_true_and_main(self):
        dpg.require({"MKT_DATA_GOOGLE_ENABLED": "true", "RUN_REF": "refs/heads/main"})
        for env in ({}, {"MKT_DATA_GOOGLE_ENABLED": "TRUE", "RUN_REF": "refs/heads/main"},
                    {"MKT_DATA_GOOGLE_ENABLED": " true", "RUN_REF": "refs/heads/main"},
                    {"MKT_DATA_GOOGLE_ENABLED": "true", "RUN_REF": "refs/heads/claude/x"},
                    {"MKT_DATA_GOOGLE_ENABLED": "true"}):
            with self.subTest(env=env):
                with self.assertRaises(dpg.Refused):
                    dpg.require(env)

    def test_cli_exit_codes(self):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"MKT_DATA_GOOGLE_ENABLED": "yes", "RUN_REF": "refs/heads/main"}), \
                contextlib.redirect_stdout(out):
            self.assertEqual(dpg.main(["require"]), 1)
        self.assertTrue(out.getvalue().startswith("::error::MKT_DATA_GOOGLE_ENABLED is not exactly true"))
        self.assertNotIn("yes", out.getvalue())
        with mock.patch.dict(os.environ, {"MKT_DATA_GOOGLE_ENABLED": "true", "RUN_REF": "refs/heads/main"}), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(dpg.main(["require"]), 0)


class VariablesTest(unittest.TestCase):
    def test_good_values(self):
        self.assertEqual(dpg.check_variables(s.env())["GSC_SITE_URL"], s.SITE)
        for site in ("sc-domain:example.com", "https://www.example.com/", "https://example.com/blog/"):
            dpg.check_variables(s.env(GSC_SITE_URL=site))

    def test_bad_values_are_named_never_shown(self):
        cases = {
            "GOOGLE_WIF_PROVIDER": ("projects/x/locations/global/workloadIdentityPools/github/providers/mkt-demo",
                                    s.PROVIDER + "\nx", "//iam.googleapis.com/" + s.PROVIDER, ""),
            "GOOGLE_SERVICE_ACCOUNT": ("mkt@gmail.com", s.ACCOUNT.upper(), s.ACCOUNT + " ", "$(id)@x.iam.gserviceaccount.com"),
            "GSC_SITE_URL": ("example.com", "https://www.example.com", "sc-domain:EXAMPLE.com", "https://x.com/`id`/"),
        }
        for name, values in cases.items():
            for value in values:
                with self.subTest(name=name, value=value):
                    with self.assertRaises(dpg.Refused) as cm:
                        dpg.check_variables(s.env(**{name: value}))
                    self.assertIn(name, str(cm.exception))
                    if value.strip():
                        self.assertNotIn(value.strip(), str(cm.exception))

    def test_the_same_checks_as_the_owner_desk_catalog(self):
        # plans/mcp-reads-plan.md Part B, B2: the patterns the Desk checks before it sets a value.
        desk = {
            "GOOGLE_WIF_PROVIDER": r"^projects/[0-9]{1,20}/locations/global/workloadIdentityPools/[a-z0-9-]{4,32}"
                                   r"/providers/[a-z0-9-]{4,32}\Z",
            "GOOGLE_SERVICE_ACCOUNT": r"^[a-z][a-z0-9-]{4,28}[a-z0-9]@[a-z][a-z0-9-]{4,28}[a-z0-9]"
                                      r"\.iam\.gserviceaccount\.com\Z",
            "GSC_SITE_URL": r"^(sc-domain:[a-z0-9.-]{1,253}|https?://[a-z0-9.-]{1,253}(/[A-Za-z0-9._~%-]+)*/)\Z",
        }
        self.assertEqual({k: v.pattern for k, v in dpg.VARIABLES.items()}, desk)


class TokenTest(unittest.TestCase):
    def test_the_three_calls(self):
        with fake_google(s.FakeGoogle()) as fake:
            token = dpg.google_token(dpg.check_variables(s.env()), s.env())
        self.assertEqual(token, s.SA_TOKEN)
        self.assertEqual(fake.steps(), [("GET", "pipelines.actions.githubusercontent.com"),
                                        ("POST", "sts.googleapis.com"), ("POST", "iamcredentials.googleapis.com")])
        oidc, sts, iam = fake.calls
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(oidc["url"]).query)
        self.assertEqual(q["audience"], ["https://iam.googleapis.com/" + s.PROVIDER])
        self.assertEqual(q["api-version"], ["2.0"])
        self.assertEqual(oidc["headers"]["Authorization"], "Bearer " + s.OIDC_REQUEST_TOKEN)
        self.assertEqual(sts["body"], {
            "audience": "//iam.googleapis.com/" + s.PROVIDER,
            "grantType": "urn:ietf:params:oauth:grant-type:token-exchange",
            "requestedTokenType": "urn:ietf:params:oauth:token-type:access_token",
            "scope": "https://www.googleapis.com/auth/cloud-platform",
            "subjectTokenType": "urn:ietf:params:oauth:token-type:jwt",
            "subjectToken": s.OIDC_JWT})
        self.assertNotIn("Authorization", sts["headers"])
        self.assertEqual(iam["url"], "https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/"
                                     + s.ACCOUNT + ":generateAccessToken")
        self.assertEqual(iam["headers"]["Authorization"], "Bearer " + s.FEDERATED)
        # One read-only scope, ten minutes.
        self.assertEqual(iam["body"], {"scope": ["https://www.googleapis.com/auth/webmasters.readonly"],
                                       "lifetime": "600s"})

    def test_no_oidc_token_no_call(self):
        for extra in ({"ACTIONS_ID_TOKEN_REQUEST_URL": None}, {"ACTIONS_ID_TOKEN_REQUEST_TOKEN": None},
                      {"ACTIONS_ID_TOKEN_REQUEST_URL": "http://pipelines.actions.githubusercontent.com/x"},
                      {"ACTIONS_ID_TOKEN_REQUEST_URL": "https://evil.example.org/idtoken"},
                      {"ACTIONS_ID_TOKEN_REQUEST_URL": "https://actions.githubusercontent.com.evil.example.org/x"}):
            with self.subTest(extra=extra):
                with fake_google(s.FakeGoogle()) as fake:
                    with self.assertRaises(dpg.Refused):
                        dpg.google_token(dpg.check_variables(s.env()), s.env(**extra))
                self.assertEqual(fake.calls, [])

    def test_errors_name_the_step_and_status_never_a_token(self):
        for step, status, err, needle in (
                ("sts", 400, {"error": "invalid_grant", "error_description": "The given credential is rejected by "
                                                                            "the attribute condition."},
                 "Google STS token exchange: HTTP 400 invalid_grant: The given credential is rejected"),
                ("iam", 403, {"error": {"code": 403, "status": "PERMISSION_DENIED",
                                        "message": "Permission 'iam.serviceAccounts.getAccessToken' denied"}},
                 "Google service account token: HTTP 403 PERMISSION_DENIED"),
                ("oidc", 500, {}, "GitHub OIDC token: HTTP 500")):
            with self.subTest(step=step):
                with fake_google(s.FakeGoogle(fail={step: (status, err)})):
                    with self.assertRaises(dpg.Failed) as cm:
                        dpg.google_token(dpg.check_variables(s.env()), s.env())
                self.assertIn(needle, str(cm.exception))
                for t in s.TOKENS:
                    self.assertNotIn(t, str(cm.exception))

    def test_only_the_allowed_hosts(self):
        with fake_google(s.FakeGoogle()) as fake:
            with self.assertRaises(dpg.Failed):
                dpg._call("x", "GET", "https://evil.example.org/x")
            with self.assertRaises(dpg.Failed):
                dpg._call("x", "GET", "http://sts.googleapis.com/v1/token")
            with self.assertRaises(dpg.Failed):
                dpg._call("x", "GET", "https://user@sts.googleapis.com/v1/token")
        self.assertEqual(fake.calls, [])

    def test_masks_only_in_actions(self):
        out = io.StringIO()
        with fake_google(s.FakeGoogle()), mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}), \
                contextlib.redirect_stdout(out):
            dpg.google_token(dpg.check_variables(s.env()), s.env())
        self.assertEqual(out.getvalue().splitlines(), ["::add-mask::" + t for t in (s.OIDC_JWT, s.FEDERATED, s.SA_TOKEN)])
        out = io.StringIO()
        with fake_google(s.FakeGoogle()), mock.patch.dict(os.environ, {"GITHUB_ACTIONS": ""}), \
                contextlib.redirect_stdout(out):
            dpg.google_token(dpg.check_variables(s.env()), s.env())
        self.assertEqual(out.getvalue(), "")


class FetchTest(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp(prefix="data-pull-out-")
        self.addCleanup(shutil.rmtree, self.out, True)

    def run_fetch(self, fake, terms=s.TERMS):
        out = io.StringIO()
        with s.TempRoot(terms) as root, fake_google(fake), contextlib.redirect_stdout(out):
            obj = dpg.fetch(os.path.join(self.out, "gsc"), date=s.DATE, environ=s.env(), root=root)
        return obj, out.getvalue()

    def test_the_reports_and_the_artifact(self):
        fake = s.FakeGoogle()
        obj, out = self.run_fetch(fake)
        self.assertEqual(fake.steps(), [
            ("GET", "pipelines.actions.githubusercontent.com"), ("POST", "sts.googleapis.com"),
            ("POST", "iamcredentials.googleapis.com"), ("POST", "searchconsole.googleapis.com"),
            ("POST", "searchconsole.googleapis.com"), ("GET", "searchconsole.googleapis.com")])
        daily, rows, maps = fake.calls[3:]
        base = "https://searchconsole.googleapis.com/webmasters/v3/sites/sc-domain%3Aexample.com"
        self.assertEqual(daily["url"], base + "/searchAnalytics/query")
        self.assertEqual(maps["url"], base + "/sitemaps")
        for c in (daily, rows, maps):
            self.assertEqual(c["headers"]["Authorization"], "Bearer " + s.SA_TOKEN)
        self.assertEqual(daily["body"], {"startDate": "2026-10-21", "endDate": "2026-11-05", "type": "web",
                                         "dataState": "all", "dimensions": ["date"], "rowLimit": 21})
        self.assertEqual(rows["body"], {"startDate": "2026-10-21", "endDate": "2026-11-05", "type": "web",
                                        "dataState": "all", "dimensions": ["date", "page", "query", "country", "device"],
                                        "rowLimit": 25000, "startRow": 0})
        self.assertEqual(sorted(os.listdir(os.path.join(self.out, "gsc"))), ["gsc.json"])
        with open(os.path.join(self.out, "gsc", "gsc.json"), encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(snapshot.validate("gsc", text, terms=s.terms(), date=s.DATE), [])
        self.assertNotIn("maria", text)
        # The log: counts only, never a token, a query or an address.
        self.assertIn("snapshot 2026-11-06: 5 days, 6 rows from 12 API rows", out)
        for needle in s.TOKENS + ("merge pdf", "example.com", s.PROVIDER, s.ACCOUNT):
            self.assertNotIn(needle, out)

    def test_paging_stops_and_marks_truncated(self):
        page_row = s.row(["2026-11-01", "https://www.example.com/", "pdf", "usa", "DESKTOP"], 1, 10)
        fake = s.FakeGoogle(pages=lambda start: [page_row] * dpg.PAGE_ROWS)
        with mock.patch.object(dpg, "PAGE_ROWS", 3):
            fake.pages = lambda start: [page_row] * 3
            obj, _out = self.run_fetch(fake)
        starts = [c["body"].get("startRow") for c in fake.calls if c["body"] and "startRow" in c["body"]]
        self.assertEqual(starts, [0, 3, 6, 9])
        self.assertTrue(obj["counts"]["truncated"])
        fake = s.FakeGoogle(pages=lambda start: [page_row] * (3 if start == 0 else 1))
        with mock.patch.object(dpg, "PAGE_ROWS", 3):
            obj, _out = self.run_fetch(fake)
        self.assertFalse(obj["counts"]["truncated"])
        self.assertEqual(obj["counts"]["api_rows"], 4)

    def test_cli(self):
        env = dict(s.env(), MKT_DATA_GOOGLE_ENABLED="true")
        out = io.StringIO()
        with s.TempRoot() as root, fake_google(s.FakeGoogle()), mock.patch.dict(os.environ, env), \
                mock.patch.object(dpg, "REPO_ROOT", root), contextlib.redirect_stdout(out):
            self.assertEqual(dpg.main(["fetch", "--out", os.path.join(self.out, "a"), "--date", s.DATE]), 0)
        out = io.StringIO()
        with s.TempRoot() as root, fake_google(s.FakeGoogle(fail={"rows": (403, {"error": {
                "status": "PERMISSION_DENIED", "message": "User does not have sufficient permission"}})})), \
                mock.patch.dict(os.environ, env), mock.patch.object(dpg, "REPO_ROOT", root), \
                contextlib.redirect_stdout(out):
            self.assertEqual(dpg.main(["fetch", "--out", os.path.join(self.out, "b"), "--date", s.DATE]), 2)
        self.assertIn("::error::Search Console rows (page 1): HTTP 403 PERMISSION_DENIED", out.getvalue())
        self.assertFalse(os.path.exists(os.path.join(self.out, "b")), "nothing is written on an error")
        out = io.StringIO()
        with mock.patch.dict(os.environ, dict(env, GSC_SITE_URL="example.com")), contextlib.redirect_stdout(out):
            self.assertEqual(dpg.main(["fetch", "--out", os.path.join(self.out, "c")]), 1)
        self.assertIn("GSC_SITE_URL", out.getvalue())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(dpg.main(["fetch", "--out", "x", "--date", "2026-1-1"]), 2)


class CloudShellTest(unittest.TestCase):
    def test_the_condition(self):
        cond = dpg.provider_condition("acme/mkt-demo", "123456789")
        self.assertEqual(cond, "assertion.repository_id == '123456789' && assertion.repository == 'acme/mkt-demo' "
                               "&& assertion.ref == 'refs/heads/main' && assertion.workflow_ref == "
                               "'acme/mkt-demo/.github/workflows/data-pull-google.yml@refs/heads/main' "
                               "&& assertion.environment == 'data-google' "
                               "&& assertion.event_name in ['schedule', 'workflow_dispatch']")
        # The condition names the real workflow file and every attribute it reads is mapped.
        self.assertTrue(os.path.isfile(os.path.join(s.ROOT, dpg.WORKFLOW)))
        mapped = set(a.split("=", 1)[1] for a in dpg.attribute_mapping().split(","))
        for claim in ("repository_id", "repository", "ref", "workflow_ref", "environment", "event_name"):
            self.assertIn("assertion.%s" % claim, cond)
            self.assertIn("assertion.%s" % claim, mapped)

    def test_the_binding_names_one_principal(self):
        text = dpg.cloud_shell("example-project-1", "123456789012", "acme/mkt-demo", "123456789")
        self.assertIn("--role=roles/iam.workloadIdentityUser --member=\"principal://iam.googleapis.com/projects/"
                      "123456789012/locations/global/workloadIdentityPools/github/subject/"
                      "repo:acme/mkt-demo:environment:data-google\"", text)
        self.assertNotIn("principalSet", text)
        self.assertNotIn("keys create", text)
        self.assertIn("keys list", text)
        for ch in ("$", "`", ";", "|", ">", "<", "\\"):
            self.assertNotIn(ch, text)

    def test_the_runbook_shows_the_same_commands(self):
        with open(os.path.join(s.ROOT, "runbooks", "search-console.md"), encoding="utf-8") as f:
            runbook = f.read()
        block = runbook.split("```text\n", 1)[1].split("   ```", 1)[0]
        shown = "\n".join(line[3:] if line.startswith("   ") else line for line in block.split("\n")).strip()
        self.assertEqual(shown, dpg.cloud_shell("example-project-1", "123456789012", "acme/mkt-demo",
                                                "123456789").strip())

    def test_bad_values_are_refused(self):
        good = ("example-project-1", "123456789012", "acme/mkt-demo", "123456789")
        for i, bad in ((0, "Proj;rm"), (0, "x"), (1, "12a"), (2, "acme/mkt demo"), (2, "acme"), (3, "-1"),
                       (2, "acme/mkt'x")):
            args = list(good)
            args[i] = bad
            with self.subTest(args=args):
                with self.assertRaises(dpg.Refused):
                    dpg.cloud_shell(*args)
        with self.assertRaises(dpg.Refused):
            dpg.cloud_shell(*good, provider="Bad_Name")
        with self.assertRaises(dpg.Refused):
            dpg.cloud_shell("example-project-1", "123456789012", "acme/my.repo", "1")   # provider from the name


if __name__ == "__main__":
    unittest.main()
