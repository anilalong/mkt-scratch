"""open_pr.sh and fetch_control_memory.sh against a fake gh that records every call. lock.sh writes with git
(COMPAT.md item 232): its tests are in test_skills_lock.py."""

import os
import sys
import re
import tempfile
import unittest

from . import helpers
from .fake_gh import FakeGh
from .helpers import make_repo, run_script

SLUG = "acme/mkt"
R = "repos/" + SLUG


class OpenPrTest(unittest.TestCase):
    BRANCH = "claude/make/2026-10-20/B-2026w43-01"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_repo(self.tmp.name, git_init=False)
        self.body = helpers.write(self.root, "cards/B-2026w43-01.md",
                                  "---\nbrief_id: B-2026w43-01\nstatus: done\n---\n\n## brief_id\n\nB-2026w43-01\n")

    def tearDown(self):
        self.tmp.cleanup()

    def open_pr(self, gh, *extra, **kw):
        args = ["--branch", kw.get("branch", self.BRANCH), "--title", "B-2026w43-01 Canvas v1",
                "--body-file", "cards/B-2026w43-01.md"] + list(extra)
        return run_script(self.root, "open_pr.sh", *args, env=gh.env())

    def test_opens_pr_and_labels(self):
        routes = [
            {"method": "GET", "path": R + "/pulls", "body": []},
            {"method": "POST", "path": R + "/pulls", "status": 201,
             "body": {"number": 7, "html_url": "https://github.com/acme/mkt/pull/7"}},
            {"method": "POST", "path": R + "/issues/7/labels", "body": []},
        ]
        with FakeGh(routes) as gh:
            p = self.open_pr(gh, "--label", "T2", "--label", "friday-batch")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(p.stdout.strip(), "https://github.com/acme/mkt/pull/7")
            get = gh.calls_to("GET", R + "/pulls")[0]
            self.assertIn("head=acme:" + self.BRANCH, get["path"])
            self.assertIn("state=all", get["path"])
            post = gh.calls_to("POST", R + "/pulls")[0]["fields"]
            self.assertEqual(post["head"], self.BRANCH)
            self.assertEqual(post["base"], "main")
            self.assertEqual(post["title"], "B-2026w43-01 Canvas v1")
            self.assertTrue(post["body"].startswith("```yaml\nbrief_id: B-2026w43-01\nstatus: done\n```\n"))
            self.assertNotIn("draft", post)
            labels = gh.calls_to("POST", R + "/issues/7/labels")[0]["fields"]
            self.assertEqual(labels["labels[]"], ["T2", "friday-batch"])

    def test_existing_open_pr_is_idempotent(self):
        routes = [
            {"method": "GET", "path": R + "/pulls", "body": [
                {"number": 9, "state": "open", "html_url": "https://github.com/acme/mkt/pull/9",
                 "head": {"ref": self.BRANCH}}]},
            {"method": "POST", "path": R + "/issues/9/labels", "body": []},
        ]
        with FakeGh(routes) as gh:
            p = self.open_pr(gh, "--label", "T2")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(p.stdout.strip(), "https://github.com/acme/mkt/pull/9")
            self.assertEqual(gh.calls_to("POST", R + "/pulls"), [])
            self.assertEqual(len(gh.calls_to("POST", R + "/issues/9/labels")), 1)

    def test_existing_closed_pr_is_not_reopened(self):
        routes = [{"method": "GET", "path": R + "/pulls", "body": [
            {"number": 9, "state": "closed", "html_url": "https://github.com/acme/mkt/pull/9",
             "head": {"ref": self.BRANCH}}]}]
        with FakeGh(routes) as gh:
            p = self.open_pr(gh, "--label", "T2")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(p.stdout.strip(), "https://github.com/acme/mkt/pull/9")
            self.assertEqual([c["method"] for c in gh.calls()], ["GET"])

    def test_race_on_create(self):
        routes = [
            {"method": "GET", "path": R + "/pulls", "responses": [
                {"body": []},
                {"body": [{"number": 11, "state": "open", "html_url": "https://github.com/acme/mkt/pull/11",
                           "head": {"ref": self.BRANCH}}]}]},
            {"method": "POST", "path": R + "/pulls", "status": 422,
             "body": {"message": "A pull request already exists for acme:" + self.BRANCH + "."}},
        ]
        with FakeGh(routes) as gh:
            p = self.open_pr(gh)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(p.stdout.strip(), "https://github.com/acme/mkt/pull/11")

    def test_draft(self):
        routes = [
            {"method": "GET", "path": R + "/pulls", "body": []},
            {"method": "POST", "path": R + "/pulls", "body": {"number": 2, "html_url": "u2"}},
        ]
        with FakeGh(routes) as gh:
            p = self.open_pr(gh, "--draft")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIs(gh.calls_to("POST", R + "/pulls")[0]["fields"]["draft"], True)
            self.assertEqual(gh.calls_to("POST", R + "/issues"), [])

    def test_refusals(self):
        with FakeGh([]) as gh:
            p = self.open_pr(gh, branch="feature/x")
            self.assertEqual(p.returncode, 1)
            p = self.open_pr(gh, "--label", "urgent")
            self.assertEqual(p.returncode, 1)
            self.assertIn("section 11", p.stderr)
            p = run_script(self.root, "open_pr.sh", "--branch", self.BRANCH, "--title", "x",
                           "--body-file", "cards/missing.md", env=gh.env())
            self.assertEqual(p.returncode, 1)
            p = run_script(self.root, "open_pr.sh", "--branch", self.BRANCH, env=gh.env())
            self.assertEqual(p.returncode, 2)
            self.assertEqual(gh.calls(), [])

    def test_a_directive_pull_request_is_opened_in_a_talk_session_only(self):
        """docs/CONTRACTS.md section 27.4: the mode of the session (MKT_MODE, set by the talk environment)
        decides. A talk session opens a pull request from its talk branch with the label directive and no
        other; no other session sets that label or opens a pull request from a talk branch."""
        talk = "claude/talk-office/2026-10-20/1"
        routes = [
            {"method": "GET", "path": R + "/pulls", "body": []},
            {"method": "POST", "path": R + "/pulls", "status": 201,
             "body": {"number": 9, "html_url": "https://github.com/acme/mkt/pull/9"}},
            {"method": "POST", "path": R + "/issues/9/labels", "body": []},
        ]

        def run(gh, branch, labels, mode):
            args = ["--branch", branch, "--title", "Directive 2026-10-20-1", "--body-file", "cards/B-2026w43-01.md"]
            for label in labels:
                args += ["--label", label]
            env = gh.env()
            env.pop("MKT_MODE", None)
            if mode is not None:
                env["MKT_MODE"] = mode
            return run_script(self.root, "open_pr.sh", *args, env=env)

        with FakeGh(routes) as gh:
            p = run(gh, talk, ["directive"], "talk")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(gh.calls_to("POST", R + "/issues/9/labels")[0]["fields"]["labels[]"], ["directive"])
        refused = [
            (talk, ["directive"], None, "only in a talk session"),
            (talk, ["directive"], "", "only in a talk session"),
            (talk, ["directive"], "make", "only in a talk session"),
            (talk, ["directive"], "TALK", "only in a talk session"),
            (self.BRANCH, ["T2", "directive"], None, "only in a talk session"),
            (talk, [], None, "only a talk session opens a pull request from a talk branch"),
            (talk, ["T2"], None, "only a talk session opens a pull request from a talk branch"),
            (self.BRANCH, ["directive"], "talk", "a talk session opens a pull request only from"),
            ("claude/talk-office/2026-10-20/first", ["directive"], "talk", "a talk session opens a pull request only"),
            (talk, [], "talk", "with the label 'directive' and no other"),
            (talk, ["directive", "T2"], "talk", "with the label 'directive' and no other"),
            (talk, ["T2"], "talk", "with the label 'directive' and no other"),
        ]
        with FakeGh([]) as gh:
            for branch, labels, mode, why in refused:
                with self.subTest(branch=branch, labels=labels, mode=mode):
                    p = run(gh, branch, labels, mode)
                    self.assertEqual(p.returncode, 1)
                    self.assertIn(why, p.stderr)
            self.assertEqual(gh.calls(), [])

    def test_only_doer_labels(self):
        """D3: a session may set T2, T3, friday-batch, memory, plan, duplicate and report; never the
        owner's and the control workflows' labels."""
        with FakeGh([]) as gh:
            for label in ("promotion", "gate", "overturned", "page", "stale", "integrity", "Gate"):
                with self.subTest(label=label):
                    p = self.open_pr(gh, "--label", "T2", "--label", label)
                    self.assertEqual(p.returncode, 1)
                    self.assertIn("section 11", p.stderr)
            self.assertEqual(gh.calls(), [])
        with open(os.path.join(helpers.ROOT, "scripts", "open_pr.sh"), encoding="utf-8") as f:
            m = re.search(r'^allowed_labels=" ([^"]*) "$', f.read(), re.M)
        sys.path.insert(0, os.path.join(helpers.ROOT, "scripts"))
        from lib import ghapi_policy
        self.assertEqual(sorted(m.group(1).split()), sorted(ghapi_policy.DOER_LABELS))
        self.assertEqual(sorted(ghapi_policy.DOER_LABELS),
                         sorted(["T2", "T3", "friday-batch", "memory", "plan", "duplicate", "report", "directive"]))

    def test_create_error_is_nonzero(self):
        routes = [{"method": "GET", "path": R + "/pulls", "body": []},
                  {"method": "POST", "path": R + "/pulls", "status": 500, "body": {"message": "boom"}}]
        with FakeGh(routes) as gh:
            p = self.open_pr(gh)
            self.assertEqual(p.returncode, 1)
            self.assertEqual(p.stdout.strip(), "")

    def test_label_error_is_nonzero_but_prints_url(self):
        routes = [{"method": "GET", "path": R + "/pulls", "body": []},
                  {"method": "POST", "path": R + "/pulls", "body": {"number": 5, "html_url": "u5"}},
                  {"method": "POST", "path": R + "/issues/5/labels", "status": 403, "body": {"message": "no"}}]
        with FakeGh(routes) as gh:
            p = self.open_pr(gh, "--label", "T3")
            self.assertEqual(p.returncode, 1)
            self.assertEqual(p.stdout.strip(), "u5")


FILES = ["05-approved-claims.md", "11-compliance-rules.md", "12-budget-guardrail-state.md",
         "13-integrity-status.md", "14-scorecards-trust-golden.md"]


class FetchControlMemoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_repo(self.tmp.name, git_init=False)
        self.dest = os.path.join(self.root, ".mkt", "control-memory")

    def tearDown(self):
        self.tmp.cleanup()

    def read(self, name):
        with open(os.path.join(self.dest, name)) as f:
            return f.read()

    def test_files_match_the_control_sections(self):
        import sys
        sys.path.insert(0, os.path.join(helpers.ROOT, "scripts"))
        from lib import spec
        control = [os.path.basename(row[3]) for row in spec.MEMORY_SECTIONS if row[4] == "control-state"]
        self.assertEqual(control, FILES)
        with open(os.path.join(helpers.ROOT, "scripts", "fetch_control_memory.sh")) as f:
            self.assertIn('files="%s"' % " ".join(FILES), f.read())

    def test_fetches_all_five(self):
        routes = [{"method": "GET", "path": "%s/contents/control/memory/%s?ref=control-state" % (R, n),
                   "raw": True, "body": "# section %s\n" % n} for n in FILES]
        with FakeGh(routes) as gh:
            p = run_script(self.root, "fetch_control_memory.sh", env=gh.env())
            self.assertEqual(p.returncode, 0, p.stderr)
            for n in FILES:
                self.assertEqual(self.read(n), "# section %s\n" % n)
            self.assertIn("5 of 5", p.stdout)
            for c in gh.calls():
                self.assertIn("Accept: application/vnd.github.raw+json", c["headers"])
                self.assertEqual(c["method"], "GET")

    def test_missing_files_get_placeholders(self):
        routes = [{"method": "GET", "path": "%s/contents/control/memory/%s?ref=control-state" % (R, FILES[0]),
                   "raw": True, "body": "claims\n"}]
        with FakeGh(routes) as gh:
            p = run_script(self.root, "fetch_control_memory.sh", env=gh.env())
            self.assertEqual(p.returncode, 0)
            self.assertEqual(self.read(FILES[0]), "claims\n")
            for n in FILES[1:]:
                self.assertTrue(self.read(n).startswith("<!-- placeholder: control/memory/%s" % n))
                self.assertIn("warning: control/memory/%s" % n, p.stdout)
            self.assertIn("1 of 5", p.stdout)

    def test_never_fails_without_slug_or_gh(self):
        env = helpers.clean_env(PATH="/usr/bin:/bin")
        p = run_script(self.root, "fetch_control_memory.sh", env=env)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(sorted(os.listdir(self.dest)), sorted(FILES))
        self.assertIn("warning", p.stdout)


if __name__ == "__main__":
    unittest.main()
