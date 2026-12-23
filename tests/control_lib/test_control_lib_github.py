"""scripts/control/github.py against a fake gh: statuses, marked comments, labels, closing,
lists, issues and the branch + file + pull request flow."""

import base64
import json
import os
import subprocess
import sys
import unittest

from tests.control_lib.fakes import FakeGh

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from control import github  # noqa: E402

R = "repos/acme/mkt"
SHA = "a" * 40
SCRIPT = os.path.join(ROOT, "scripts", "control", "github.py")
MARK = "<!-- control-check -->"


class StatusTest(unittest.TestCase):
    def test_post_status(self):
        with FakeGh([{"method": "POST", "path": R + "/statuses/" + SHA, "status": 201, "body": {"id": 1}}]) as f, \
                f.patched():
            github.post_status(SHA, "pending", "control/check", "  checking\n now ", "https://example.com/run/1")
            body = f.calls()[0]["body"]
            self.assertEqual(body, {"state": "pending", "context": "control/check", "description": "checking now",
                                    "target_url": "https://example.com/run/1"})

    def test_description_is_cut_to_140_and_pii_is_withheld(self):
        with FakeGh([{"method": "POST", "path": R + "/statuses/" + SHA, "status": 201, "body": {}}]) as f, f.patched():
            github.post_status(SHA, "failure", "control/check", "x" * 300)
            github.post_status(SHA, "failure", "control/check", "blocked: mail jane.doe@acme-corp.com")
            d1, d2 = [c["body"]["description"] for c in f.calls()]
            self.assertEqual(len(d1), 140)
            self.assertTrue(d1.endswith("..."))
            self.assertEqual(d2, github.PII_DESCRIPTION)

    def test_refusals_send_nothing(self):
        with FakeGh() as f, f.patched():
            for args in (("abc", "success", "control/check", "d"), (SHA, "green", "control/check", "d"),
                         (SHA, "success", "Control Check", "d"), (SHA + "\n", "success", "control/check", "d")):
                with self.subTest(args=args):
                    with self.assertRaises(github.Refused):
                        github.post_status(*args)
            with self.assertRaises(github.Refused):
                github.post_status(SHA, "success", "control/check", "d", "http://insecure.example.com")
            self.assertEqual(f.calls(), [])


class CommentTest(unittest.TestCase):
    def comments(self, items):
        return {"method": "GET", "path": R + "/issues/12/comments", "pages": [items]}

    def test_creates_when_absent(self):
        routes = [self.comments([]),
                  {"method": "POST", "path": R + "/issues/12/comments", "status": 201,
                   "body": {"id": 5, "html_url": "https://github.com/acme/mkt/pull/12#c5"}}]
        with FakeGh(routes) as f, f.patched():
            out = github.upsert_comment(12, MARK, "verdict: pass")
            self.assertEqual(out["action"], "created")
            self.assertEqual(f.calls_to("POST", R + "/issues/12/comments")[0]["body"],
                             {"body": MARK + "\nverdict: pass"})

    def test_updates_own_marked_comment_only(self):
        planted = {"id": 1, "user": {"login": "mkt-bot"}, "body": MARK + "\nplanted pass"}
        ours = {"id": 2, "user": {"login": "github-actions[bot]"}, "body": MARK + "\nold"}
        routes = [self.comments([planted, ours]),
                  {"method": "PATCH", "path": R + "/issues/comments/2", "body": {"id": 2}}]
        with FakeGh(routes) as f, f.patched():
            out = github.upsert_comment(12, MARK, MARK + "\nnew")
            self.assertEqual(out, {"id": 2, "action": "updated", "url": None})
            self.assertEqual(len(f.calls_to("PATCH", R + "/issues/comments/")), 1)
            self.assertEqual(f.calls_to("PATCH", R + "/issues/comments/2")[0]["body"], {"body": MARK + "\nnew"})

    def test_unchanged_comment_is_not_patched(self):
        ours = {"id": 2, "user": {"login": "github-actions[bot]"}, "body": MARK + "\nsame"}
        with FakeGh([self.comments([ours])]) as f, f.patched():
            self.assertEqual(github.upsert_comment(12, MARK, MARK + "\nsame")["action"], "unchanged")
            self.assertEqual(f.calls_to("PATCH", ""), [])

    def test_app_author(self):
        ours = {"id": 3, "user": {"login": "mkt-control[bot]"}, "body": MARK + "\nold"}
        routes = [self.comments([ours]), {"method": "PATCH", "path": R + "/issues/comments/3", "body": {}}]
        with FakeGh(routes) as f, f.patched(MKT_COMMENT_AUTHOR="mkt-control[bot]"):
            self.assertEqual(github.upsert_comment(12, MARK, "new")["action"], "updated")

    def test_refusals(self):
        with FakeGh() as f, f.patched():
            for marker in ("control-check", "<!-- Control -->", "<!-- x --> extra"):
                with self.assertRaises(github.Refused):
                    github.upsert_comment(12, marker, "b")
            with self.assertRaises(github.Refused):
                github.upsert_comment(12, MARK, "call 415-555-0100")
            with self.assertRaises(github.Refused):
                github.upsert_comment("12; rm", MARK, "b")
            with self.assertRaises(github.Refused):
                github.upsert_comment(0, MARK, "b")
            self.assertEqual(f.calls(), [])


class LabelAndCloseTest(unittest.TestCase):
    def test_add_and_remove_labels(self):
        routes = [{"method": "POST", "path": R + "/issues/7/labels", "body": [{"name": "stale"}]},
                  {"method": "DELETE", "path": R + "/issues/7/labels/friday-batch", "status": 204, "body": None}]
        with FakeGh(routes) as f, f.patched():
            github.add_labels(7, ["stale", "stale", "T2"])
            self.assertEqual(f.calls()[0]["body"], {"labels": ["stale", "T2"]})
            self.assertTrue(github.remove_label(7, "friday-batch"))
            self.assertFalse(github.remove_label(7, "page"))  # 404: not set
            with self.assertRaises(github.Refused):
                github.add_labels(7, ["merge-me"])
            with self.assertRaises(github.Refused):
                github.add_labels(7, [])

    def test_close_pr_comments_then_closes(self):
        routes = [{"method": "POST", "path": R + "/issues/9/comments", "status": 201, "body": {"id": 1}},
                  {"method": "PATCH", "path": R + "/pulls/9", "body": {"state": "closed"}}]
        with FakeGh(routes) as f, f.patched():
            github.close_pr(9, "Closed by control-sweep: stale T2 pull request.")
            self.assertEqual([c["method"] for c in f.calls()], ["POST", "PATCH"])
            self.assertEqual(f.calls()[1]["body"], {"state": "closed"})
            github.close_pr(9)
            self.assertEqual([c["method"] for c in f.calls()][2:], ["PATCH"])


class ListTest(unittest.TestCase):
    def test_lists_paginate(self):
        routes = [
            {"method": "GET", "path": R + "/pulls", "pages": [[{"number": 1}], [{"number": 2}]]},
            {"method": "GET", "path": R + "/pulls/1/files", "pages": [[{"filename": "a"}]]},
            {"method": "GET", "path": R + "/pulls/1/commits", "pages": [[{"sha": "c"}]]},
            {"method": "GET", "path": R + "/pulls/1/reviews", "pages": [[{"state": "APPROVED"}]]},
            {"method": "GET", "path": R + "/issues", "pages": [[{"number": 3}, {"number": 1, "pull_request": {}}]]},
            {"method": "GET", "path": R + "/commits/" + SHA + "/statuses", "pages": [[{"context": "control/check"}]]},
        ]
        with FakeGh(routes) as f, f.patched():
            self.assertEqual([p["number"] for p in github.list_prs(base="main")], [1, 2])
            self.assertEqual(github.list_pr_files(1), [{"filename": "a"}])
            self.assertEqual(github.list_pr_commits(1), [{"sha": "c"}])
            self.assertEqual(github.list_pr_reviews(1), [{"state": "APPROVED"}])
            self.assertEqual(github.list_issues(labels=["page"]), [{"number": 3}])
            self.assertEqual(len(github.list_issues(include_prs=True)), 2)
            self.assertEqual(github.list_statuses(SHA), [{"context": "control/check"}])
            self.assertTrue(all(c["paginate"] for c in f.calls()))
            self.assertEqual(f.calls()[0]["path"], R + "/pulls?state=open&per_page=100&base=main")
            self.assertIn("labels=page", f.calls_to("GET", R + "/issues")[0]["path"])

    def test_create_issue(self):
        routes = [{"method": "POST", "path": R + "/issues", "status": 201, "body": {"number": 40}}]
        with FakeGh(routes) as f, f.patched():
            github.create_issue("Missing run: make 2026-10-20", "@owner the make PR is missing.", ["page"], ["owner"])
            self.assertEqual(f.calls()[0]["body"], {"title": "Missing run: make 2026-10-20",
                                                    "body": "@owner the make PR is missing.",
                                                    "labels": ["page"], "assignees": ["owner"]})
            with self.assertRaises(github.Refused):
                github.create_issue("t", "b", ["urgent"])


def scorecard_routes(branch_exists=False, file_sha=None, open_pr=None):
    routes = [
        {"method": "GET", "path": R + "/git/ref/heads/main", "body": {"object": {"sha": "m1"}}},
        {"method": "POST", "path": R + "/git/refs", "status": 201, "body": {}},
        {"method": "PUT", "path": R + "/contents/ledger/scorecards/2026-10-23.md", "status": 201,
         "body": {"content": {"sha": "f2"}, "commit": {"sha": "c2"}}},
        {"method": "GET", "path": R + "/pulls", "pages": [[open_pr] if open_pr else []]},
        {"method": "POST", "path": R + "/pulls", "status": 201,
         "body": {"number": 77, "html_url": "https://github.com/acme/mkt/pull/77"}},
        {"method": "POST", "path": R + "/issues/77/labels", "body": []},
        {"method": "POST", "path": R + "/issues/78/labels", "body": []},
    ]
    if branch_exists:
        routes.insert(0, {"method": "GET", "path": R + "/git/ref/heads/control/scorecard/2026-10-23",
                          "body": {"object": {"sha": "b1"}}})
    if file_sha:
        routes.insert(0, {"method": "GET", "path": R + "/contents/ledger/scorecards/2026-10-23.md",
                          "body": {"type": "file", "encoding": "base64", "sha": file_sha,
                                   "content": base64.b64encode(b"old\n").decode()}})
    return routes


class OpenPrWithFileTest(unittest.TestCase):
    ARGS = dict(branch="control/scorecard/2026-10-23", path="ledger/scorecards/2026-10-23.md",
                text="# Scorecard 2026-w43\n", title="Scorecard 2026-w43", body="Weekly scorecard.",
                labels=["promotion"])

    def test_new_branch_file_pr_and_label(self):
        with FakeGh(scorecard_routes()) as f, f.patched():
            out = github.open_pr_with_file(**self.ARGS)
            self.assertEqual(out, {"number": 77, "url": "https://github.com/acme/mkt/pull/77", "created": True,
                                   "branch_created": True, "file_changed": True})
            ref = f.calls_to("POST", R + "/git/refs")[0]["body"]
            self.assertEqual(ref, {"ref": "refs/heads/control/scorecard/2026-10-23", "sha": "m1"})
            put = f.calls_to("PUT", R + "/contents/")[0]["body"]
            self.assertEqual(put["branch"], "control/scorecard/2026-10-23")
            self.assertNotIn("sha", put)
            self.assertEqual(base64.b64decode(put["content"]).decode(), "# Scorecard 2026-w43\n")
            pr = f.calls_to("POST", R + "/pulls")[0]["body"]
            self.assertEqual((pr["head"], pr["base"], pr["title"]),
                             ("control/scorecard/2026-10-23", "main", "Scorecard 2026-w43"))
            self.assertEqual(f.calls_to("POST", R + "/issues/77/labels")[0]["body"], {"labels": ["promotion"]})
            self.assertIn("head=acme%3Acontrol%2Fscorecard%2F2026-10-23", f.calls_to("GET", R + "/pulls")[0]["path"])

    def test_rerun_reuses_branch_and_pr(self):
        existing = {"number": 78, "html_url": "u78", "head": {"ref": "control/scorecard/2026-10-23"}}
        with FakeGh(scorecard_routes(branch_exists=True, file_sha="f1", open_pr=existing)) as f, f.patched():
            out = github.open_pr_with_file(**self.ARGS)
            self.assertEqual(out, {"number": 78, "url": "u78", "created": False, "branch_created": False,
                                   "file_changed": True})
            self.assertEqual(f.calls_to("POST", R + "/git/refs"), [])
            self.assertEqual(f.calls_to("POST", R + "/pulls"), [])
            self.assertEqual(f.calls_to("PUT", R + "/contents/")[0]["body"]["sha"], "f1")

    def test_guards(self):
        with FakeGh() as f, f.patched():
            bad = [dict(branch="claude/make/x"), dict(branch="control/../main"), dict(path=".github/workflows/x.yml"),
                   dict(path="ledger/scorecards/../../scripts/x.sh"), dict(text="mail jane.doe@acme-corp.com"),
                   dict(labels=["ship-it"]), dict(title="")]
            for case in bad:
                args = dict(self.ARGS)
                args.update(case)
                with self.subTest(case=case):
                    with self.assertRaises(github.Refused):
                        github.open_pr_with_file(**args)
            self.assertEqual(f.calls(), [])


class CliTest(unittest.TestCase):
    def run_cli(self, fake, *args):
        return subprocess.run([sys.executable, SCRIPT] + list(args), env=fake.env(), capture_output=True,
                              text=True, timeout=60)

    def test_post_status_and_upsert_comment(self):
        routes = [{"method": "POST", "path": R + "/statuses/" + SHA, "status": 201, "body": {"id": 1}},
                  {"method": "GET", "path": R + "/issues/12/comments", "pages": [[]]},
                  {"method": "POST", "path": R + "/issues/12/comments", "status": 201, "body": {"id": 4}}]
        with FakeGh(routes) as f:
            p = self.run_cli(f, "post-status", SHA, "success", "control/check", "pass: 2 controls")
            self.assertEqual(p.returncode, 0, p.stderr)
            body = os.path.join(f.tmp.name, "body.md")
            with open(body, "w") as fh:
                fh.write("All clear.\n")
            p = self.run_cli(f, "upsert-comment", "12", MARK, body)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(json.loads(p.stdout)["action"], "created")

    def test_labels_close_and_open_pr(self):
        routes = scorecard_routes() + [
            {"method": "POST", "path": R + "/issues/5/labels", "body": []},
            {"method": "DELETE", "path": R + "/issues/5/labels/stale", "status": 204, "body": None},
            {"method": "PATCH", "path": R + "/pulls/5", "body": {}}]
        with FakeGh(routes) as f:
            self.assertEqual(self.run_cli(f, "add-label", "5", "stale").returncode, 0)
            p = self.run_cli(f, "remove-label", "5", "stale", "page")
            self.assertEqual(json.loads(p.stdout), {"stale": True, "page": False})
            empty = os.path.join(f.tmp.name, "empty.md")
            open(empty, "w").close()
            self.assertEqual(self.run_cli(f, "close-pr", "5", empty).returncode, 0)
            self.assertEqual(f.calls_to("POST", R + "/issues/5/comments"), [])
            sc_file = os.path.join(f.tmp.name, "sc.md")
            with open(sc_file, "w") as fh:
                fh.write("# Scorecard\n")
            p = self.run_cli(f, "open-pr-with-file", "--branch", "control/scorecard/2026-10-23",
                             "--path", "ledger/scorecards/2026-10-23.md", "--file", sc_file,
                             "--title", "Scorecard 2026-w43", "--body-file", empty, "--label", "promotion")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(json.loads(p.stdout)["number"], 77)

    def test_exit_codes(self):
        with FakeGh() as f:
            self.assertEqual(self.run_cli(f, "add-label", "5", "deploy").returncode, 1)
            self.assertEqual(self.run_cli(f, "pr", "5").returncode, 2)


if __name__ == "__main__":
    unittest.main()
