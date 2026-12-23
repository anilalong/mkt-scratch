"""scripts/control/gh.py against a fake gh: JSON in and out, pagination, retries, errors."""

import os
import subprocess
import sys
import unittest

from tests.control_lib.fakes import FakeGh

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from control import gh  # noqa: E402

R = "repos/acme/mkt"


class GhApiTest(unittest.TestCase):
    def test_get_parses_json_and_sends_headers(self):
        with FakeGh([{"method": "GET", "path": R + "/pulls/3", "body": {"number": 3}}]) as fake, fake.patched():
            self.assertEqual(gh.api(R + "/pulls/3"), {"number": 3})
            call = fake.calls()[0]
            self.assertEqual(call["method"], "GET")
            self.assertIn("Accept: application/vnd.github+json", call["headers"])
            self.assertTrue(call["has_token"])
            self.assertNotIn("test-token-not-real", " ".join(call["argv"]))

    def test_body_goes_on_stdin(self):
        with FakeGh([{"method": "POST", "path": R + "/issues/3/comments", "status": 201, "body": {"id": 9}}]) as fake, \
                fake.patched():
            out = gh.post(gh.repo_path("issues/3/comments"), {"body": "hello"})
            self.assertEqual(out, {"id": 9})
            call = fake.calls()[0]
            self.assertEqual(call["body"], {"body": "hello"})
            self.assertIn("--input", call["argv"])
            self.assertNotIn("hello", " ".join(call["argv"]))

    def test_params_become_the_query_string(self):
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": []}]) as fake, fake.patched():
            gh.get(R + "/pulls", params={"state": "open", "per_page": 100, "base": None, "x": True})
            self.assertEqual(fake.calls()[0]["path"], R + "/pulls?state=open&per_page=100&x=true")

    def test_paginate_joins_list_pages(self):
        with FakeGh([{"method": "GET", "path": R + "/pulls", "pages": [[{"n": 1}, {"n": 2}], [{"n": 3}]]}]) as fake, \
                fake.patched():
            self.assertEqual(gh.get(R + "/pulls", paginate=True), [{"n": 1}, {"n": 2}, {"n": 3}])
            self.assertTrue(fake.calls()[0]["paginate"])

    def test_paginate_object_pages_come_back_as_a_list(self):
        pages = [{"total_count": 3, "workflow_runs": [1, 2]}, {"total_count": 3, "workflow_runs": [3]}]
        with FakeGh([{"method": "GET", "path": R + "/actions/runs", "pages": pages}]) as fake, fake.patched():
            self.assertEqual(gh.get(R + "/actions/runs", paginate=True), pages)

    def test_empty_response_is_none(self):
        with FakeGh([{"method": "DELETE", "path": R + "/issues/3/labels/stale", "status": 204, "body": None}]) as fake, \
                fake.patched():
            self.assertIsNone(gh.delete(R + "/issues/3/labels/stale"))

    def test_404_raises_without_retry(self):
        with FakeGh([]) as fake, fake.patched():
            with self.assertRaises(gh.GhError) as cm:
                gh.get(R + "/pulls/99")
            self.assertEqual(cm.exception.status, 404)
            self.assertEqual(cm.exception.path, R + "/pulls/99")
            self.assertEqual(len(fake.calls()), 1)
            self.assertIn("HTTP 404", str(cm.exception))

    def test_5xx_and_secondary_rate_limit_are_retried(self):
        routes = [{"method": "GET", "path": R + "/pulls", "responses": [
            {"status": 502, "body": {"message": "Bad Gateway"}},
            {"status": 403, "body": {"message": "You have exceeded a secondary rate limit"}},
            {"status": 429, "body": {"message": "Too many"}},
            {"status": 200, "body": [{"n": 1}]}]}]
        with FakeGh(routes) as fake, fake.patched():
            self.assertEqual(gh.get(R + "/pulls"), [{"n": 1}])
            self.assertEqual(len(fake.calls()), 4)

    def test_retries_stop_at_the_limit(self):
        routes = [{"method": "GET", "path": R + "/pulls", "status": 503, "body": {"message": "down"}}]
        with FakeGh(routes) as fake, fake.patched():
            with self.assertRaises(gh.GhError) as cm:
                gh.get(R + "/pulls", retries=2)
            self.assertEqual(cm.exception.status, 503)
            self.assertEqual(len(fake.calls()), 3)

    def test_plain_403_is_not_retried(self):
        routes = [{"method": "POST", "path": R + "/statuses/x", "status": 403,
                   "body": {"message": "Resource not accessible by integration"}}]
        with FakeGh(routes) as fake, fake.patched():
            with self.assertRaises(gh.GhError) as cm:
                gh.post(R + "/statuses/x", {"state": "pending"})
            self.assertEqual(cm.exception.status, 403)
            self.assertEqual(cm.exception.message, "Resource not accessible by integration")
            self.assertEqual(len(fake.calls()), 1)

    def test_error_never_carries_the_request_body(self):
        routes = [{"method": "POST", "path": R + "/issues/1/comments", "status": 422,
                   "body": {"message": "Validation Failed"}}]
        with FakeGh(routes) as fake, fake.patched():
            with self.assertRaises(gh.GhError) as cm:
                gh.post(R + "/issues/1/comments", {"body": "SECRET-BODY-TEXT"})
            self.assertNotIn("SECRET-BODY-TEXT", str(cm.exception))
            self.assertTrue(cm.exception.conflict)

    def test_bad_paths_are_refused_before_gh_runs(self):
        with FakeGh([]) as fake, fake.patched():
            for p in ("https://evil.example.com/x", "graphql", "repos/a/b/../../x", "repos/a b", "", "repos/a\nb"):
                with self.subTest(path=p):
                    with self.assertRaises(gh.GhError):
                        gh.get(p)
            with self.assertRaises(gh.GhError):
                gh.get(R + "/pulls", headers={"Bad\nHeader": "x"})
            self.assertEqual(fake.calls(), [])

    def test_missing_binary_is_a_clear_error(self):
        with FakeGh([]) as fake, fake.patched(GH_BIN="/nonexistent/gh"):
            with self.assertRaises(gh.GhError) as cm:
                gh.get(R + "/pulls")
            self.assertIsNone(cm.exception.status)
            self.assertIn("could not run", str(cm.exception))

    def test_repo_path(self):
        with FakeGh([]) as fake, fake.patched():
            self.assertEqual(gh.repo_path("pulls/1"), "repos/acme/mkt/pulls/1")
            self.assertEqual(gh.repo_path("/pulls", "o/r"), "repos/o/r/pulls")
            with self.assertRaises(gh.GhError):
                gh.repo("not a slug")


class GhCliTest(unittest.TestCase):
    def test_cli_prints_json_and_fills_repo(self):
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": [{"number": 1}]}]) as fake:
            p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "control", "gh.py"), "GET",
                                "repos/{repo}/pulls"], env=fake.env(), capture_output=True, text=True, timeout=60)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn('"number": 1', p.stdout)

    def test_cli_error_exit_2(self):
        with FakeGh([]) as fake:
            p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "control", "gh.py"), "GET",
                                "repos/{repo}/nope"], env=fake.env(), capture_output=True, text=True, timeout=60)
            self.assertEqual(p.returncode, 2)
            self.assertIn("HTTP 404", p.stderr)


if __name__ == "__main__":
    unittest.main()
