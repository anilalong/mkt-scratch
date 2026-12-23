"""scripts/owner_merge.sh end to end against the fake gh on PATH (tests/control_lib/fakes.py): what it
reads, when it refuses, and the one merge call it makes."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.control_lib.fakes import FakeGh

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

SH = os.path.join(SCRIPTS, "owner_merge.sh")
PY = os.path.join(SCRIPTS, "owner_merge.py")
SHELLS = ["bash"] + (["/bin/bash"] if os.path.exists("/bin/bash") else [])
SLUG = FakeGh.SLUG
R = "repos/" + SLUG
N = 7
OWNER = "owner-login"
BOT = "machine-bot"
HEAD = "a" * 40
MOVED = "b" * 40
MERGED = "c" * 40
ACTIONS = {"id": 15368, "slug": "github-actions"}
OTHER_APP = {"id": 4242, "slug": "other-app"}
REQUIRED = [{"context": "intake-check", "integration_id": 15368}, {"context": "protected-paths"}]
MERGE_PATH = R + "/pulls/%d/merge" % N


def pr(**kw):
    p = {"number": N, "title": "Day 0 results; ruleset test B", "state": "open", "merged": False, "draft": False,
         "user": {"login": OWNER}, "base": {"ref": "main"}, "head": {"sha": HEAD, "ref": "owner/ruleset-test-b"}}
    p.update(kw)
    return p


def check_run(name, conclusion="success", status="completed", app=ACTIONS):
    return {"name": name, "status": status, "conclusion": conclusion if status == "completed" else None, "app": app}


def status(context, state="success"):
    return {"context": context, "state": state}


def rules(required=REQUIRED):
    found = [{"type": "deletion", "ruleset_id": 1},
             {"type": "pull_request", "ruleset_id": 1, "parameters": {"required_approving_review_count": 1}}]
    if required is not None:
        found.append({"type": "required_status_checks", "ruleset_id": 1,
                      "parameters": {"strict_required_status_checks_policy": False,
                                     "required_status_checks": required}})
    return found


GREEN = [check_run("intake-check"), check_run("protected-paths")]


def commit(sha=HEAD, author=OWNER, committer=None):
    """A commit as the compare API lists it: the logins GitHub matched to its author and committer."""
    return {"sha": sha, "author": {"login": author} if author else None,
            "committer": {"login": committer or author} if (committer or author) else None}


def routes(prs=None, rule_pages=None, runs=None, run_pages=None, statuses=None, statuses_list=None, merge=None,
           me=OWNER, commits=None):
    prs = prs if prs is not None else [pr(), pr()]
    if run_pages is None:
        run_pages = [{"total_count": len(GREEN if runs is None else runs), "check_runs": GREEN if runs is None else runs}]
    st = statuses or []
    return [
        {"method": "GET", "path": "user", "body": {"login": me}},
        {"method": "GET", "path": R, "body": {"full_name": SLUG, "default_branch": "main"}},
        {"method": "GET", "path": R + "/pulls/%d" % N, "responses": [{"body": p} for p in prs]},
        {"method": "GET", "path": R + "/rules/branches/main", "pages": rule_pages if rule_pages is not None else [rules()]},
        {"method": "GET", "path": R + "/commits/%s/check-runs" % HEAD, "pages": run_pages},
        {"method": "GET", "path": R + "/commits/%s/status" % HEAD,
         "pages": [{"state": "success" if st else "pending", "total_count": len(st), "statuses": st}]},
        {"method": "GET", "path": R + "/commits/%s/statuses" % HEAD, "pages": [statuses_list or []]},
        dict({"method": "PUT", "path": MERGE_PATH},
             **(merge or {"body": {"sha": MERGED, "merged": True, "message": "Pull Request successfully merged"}})),
        # Flow C (milestone M1): the commits the merge adds. Last, so a test that replaces r[3] keeps working.
        {"method": "GET", "path": R + "/compare/main...%s" % HEAD,
         "pages": [{"total_commits": len(commits if commits is not None else [commit()]),
                    "commits": commits if commits is not None else [commit()]}]},
    ]


class OwnerMergeCase(unittest.TestCase):
    def setUp(self):
        self.fake = FakeGh().__enter__()
        self.addCleanup(self.fake.__exit__, None, None, None)
        self.cwd = tempfile.mkdtemp(prefix="mkt-owner-merge-")
        self.addCleanup(shutil.rmtree, self.cwd, True)

    def merge(self, *args, **kw):
        """Run the tool; returns (exit code, stdout, stderr). kw: routes, shell, env, argv0, repo."""
        self.fake.set(kw.get("routes") or routes())
        env = self.fake.env()
        env.pop("GH_BIN", None)  # the tool runs gh from PATH
        env["PATH"] = self.fake.bin + os.pathsep + env.get("PATH", "")
        env.update(kw.get("env") or {})
        argv = kw.get("argv0") or [kw.get("shell", "bash"), SH]
        extra = ["--repo", SLUG] if kw.get("repo", True) else []
        p = subprocess.run(argv + [str(a) for a in args] + extra, cwd=self.cwd, env=env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")

    def puts(self):
        return self.fake.calls_to("PUT", MERGE_PATH)

    def assertMerged(self, result, method="merge"):
        code, out, err = result
        self.assertEqual(code, 0, out + err)
        puts = self.puts()
        self.assertEqual(len(puts), 1)
        self.assertEqual(puts[0]["body"], {"merge_method": method, "sha": HEAD})
        self.assertIn("Merged #%d: %s" % (N, MERGED), out)

    def assertRefused(self, result, *needles):
        code, out, err = result
        self.assertEqual(code, 1, out + err)
        self.assertIn("refused, nothing merged", err)
        for needle in needles:
            self.assertIn(needle, err)
        self.assertEqual(self.puts(), [])


class GreenMergeTest(OwnerMergeCase):
    def test_green_owner_pr_merges_at_the_head_sha(self):
        for shell in SHELLS:
            with self.subTest(shell=shell):
                result = self.merge(N, shell=shell)
                self.assertMerged(result)
                calls = self.fake.calls()
                self.assertTrue(all(c["argv"][0] == "api" and "graphql" not in c["path"] for c in calls))
                paginated = dict((c["path"].split("?")[0], c["paginate"]) for c in calls if c["method"] == "GET")
                for path in (R + "/rules/branches/main", R + "/commits/%s/check-runs" % HEAD,
                             R + "/commits/%s/status" % HEAD):
                    self.assertTrue(paginated[path], path)
                self.assertEqual(len(self.fake.calls_to("GET", R + "/pulls/%d" % N)), 2, "read again before the merge")
                out = result[1]
                for needle in ("required checks on main: intake-check (from GitHub Actions), protected-paths",
                               "author %s (you)" % OWNER, HEAD, "every required check is green"):
                    self.assertIn(needle, out)

    def test_merge_methods(self):
        for method in ("squash", "rebase", "merge"):
            with self.subTest(method=method):
                self.assertMerged(self.merge(N, "--method", method), method)

    def test_repo_defaults_to_github_repository(self):
        self.assertMerged(self.merge(N, repo=False))

    def test_skipped_and_neutral_results_are_fine(self):
        runs = GREEN + [check_run("tests", "skipped"), check_run("control-check / review", "neutral"),
                        check_run("docs", "success", app=OTHER_APP)]
        self.assertMerged(self.merge(N, routes=routes(runs=runs, statuses=[status("control/check")])))

    def test_required_check_satisfied_by_a_commit_status(self):
        required = [{"context": "intake-check", "integration_id": 15368}, {"context": "control/check"}]
        r = routes(rule_pages=[rules(required)], runs=[check_run("intake-check")],
                   statuses=[status("control/check")])
        self.assertMerged(self.merge(N, routes=r))

    def test_actions_pinned_status_counts_only_from_github_actions(self):
        required = [{"context": "intake-check", "integration_id": 15368},
                    {"context": "control/check", "integration_id": 15368}]
        newest = {"context": "control/check", "state": "success", "creator": {"login": "github-actions[bot]"}}
        older = {"context": "control/check", "state": "pending", "creator": {"login": "github-actions[bot]"}}
        r = routes(rule_pages=[rules(required)], runs=[check_run("intake-check")], statuses=[status("control/check")],
                   statuses_list=[newest, older])
        self.assertMerged(self.merge(N, routes=r))
        posted = dict(newest, creator={"login": BOT})
        r = routes(rule_pages=[rules(required)], runs=[check_run("intake-check")], statuses=[status("control/check")],
                   statuses_list=[posted, older])
        self.assertRefused(self.merge(N, routes=r), "required check control/check (from GitHub Actions)")

    def test_a_status_pinned_to_the_control_app_counts_only_from_its_bot(self):
        # control/check pinned to the mkt-control App (its id; control-check's app-copy job posts
        # the App's copy last): green only when the newest control/check is a success created by
        # a <slug>[bot] login whose app (GET apps/<slug>) has that id.
        app = {"method": "GET", "path": "apps/mkt-control-acme", "body": {"id": 5384414, "slug": "mkt-control-acme"}}
        required = [{"context": "intake-check", "integration_id": 15368},
                    {"context": "control/check", "integration_id": 5384414}]
        by_app = {"context": "control/check", "state": "success", "creator": {"login": "mkt-control-acme[bot]"}}
        by_actions = {"context": "control/check", "state": "success", "creator": {"login": "github-actions[bot]"}}

        def r(statuses_list, extra=(app,)):
            return routes(rule_pages=[rules(required)], runs=[check_run("intake-check")],
                          statuses=[status("control/check")], statuses_list=statuses_list) + list(extra)

        result = self.merge(N, routes=r([by_app, by_actions]))
        self.assertMerged(result)
        self.assertEqual(len(self.fake.calls_to("GET", "apps/mkt-control-acme")), 1)
        cases = {
            # A github-actions[bot] success newer than the App's copy: a forged status.
            "github-actions newest": r([by_actions, by_app]),
            # The App's newest status is not a success.
            "app pending": r([dict(by_app, state="pending"), by_app]),
            # A bot of another app.
            "other app": r([dict(by_app, creator={"login": "other-app[bot]"})],
                           [{"method": "GET", "path": "apps/other-app", "body": {"id": 4242}}]),
            # A user login, never an app.
            "a user": r([dict(by_app, creator={"login": OWNER})]),
            # The app cannot be read (a private app the sign-in cannot see): fail closed.
            "app unreadable": r([by_app], []),
            # The slug answers another id.
            "another id": r([by_app], [dict(app, body={"id": 1})]),
        }
        for name, case in cases.items():
            with self.subTest(case=name):
                self.assertRefused(self.merge(N, routes=case),
                                   "required check control/check (from app 5384414) has no success")

    def test_pages_are_joined(self):
        rule_pages = [rules([{"context": "intake-check"}]), [{"type": "required_status_checks", "parameters": {
            "required_status_checks": [{"context": "protected-paths"}]}}]]
        run_pages = [{"total_count": 2, "check_runs": [check_run("intake-check")]},
                     {"total_count": 2, "check_runs": [check_run("protected-paths")]}]
        self.assertMerged(self.merge(N, routes=routes(rule_pages=rule_pages, run_pages=run_pages)))
        run_pages[1]["check_runs"].append(check_run("tests", "failure"))
        self.assertRefused(self.merge(N, routes=routes(rule_pages=rule_pages, run_pages=run_pages)),
                           "check run tests is failure")


class CheckRefusalTest(OwnerMergeCase):
    def test_red_required_check_refuses(self):
        runs = [check_run("intake-check", "failure"), check_run("protected-paths")]
        self.assertRefused(self.merge(N, routes=routes(runs=runs)), "check run intake-check is failure",
                           "required check intake-check (from GitHub Actions) has no success")

    def test_pending_required_check_refuses(self):
        cases = {
            "queued run": dict(runs=[check_run("intake-check", status="queued"), check_run("protected-paths")]),
            "running run": dict(runs=[check_run("intake-check"), check_run("protected-paths", status="in_progress")]),
            "pending status": dict(runs=[check_run("intake-check")], statuses=[status("protected-paths", "pending")]),
        }
        for name, kw in cases.items():
            with self.subTest(case=name):
                self.assertRefused(self.merge(N, routes=routes(**kw)), "has no success on the head commit")

    def test_missing_required_check_refuses(self):
        self.assertRefused(self.merge(N, routes=routes(runs=[check_run("intake-check")])),
                           "required check protected-paths has no success on the head commit")

    def test_required_check_from_another_app_refuses(self):
        runs = [check_run("intake-check", app=OTHER_APP), check_run("protected-paths")]
        self.assertRefused(self.merge(N, routes=routes(runs=runs)), "required check intake-check (from GitHub Actions)")

    def test_any_failing_or_unfinished_check_refuses(self):
        for conclusion in ("failure", "cancelled", "timed_out", "action_required", "stale", "startup_failure"):
            with self.subTest(conclusion=conclusion):
                runs = GREEN + [check_run("tests", conclusion)]
                self.assertRefused(self.merge(N, routes=routes(runs=runs)), "check run tests is %s" % conclusion)
        for state in ("queued", "in_progress", "waiting", "pending", "requested"):
            with self.subTest(status=state):
                runs = GREEN + [check_run("tests", status=state)]
                self.assertRefused(self.merge(N, routes=routes(runs=runs)), "check run tests is %s" % state)
        for state in ("failure", "error", "pending"):
            with self.subTest(commit_status=state):
                r = routes(statuses=[status("deploy/preview", state)])
                self.assertRefused(self.merge(N, routes=r), "commit status deploy/preview is %s" % state)

    def test_no_required_check_refuses(self):
        self.assertRefused(self.merge(N, routes=routes(rule_pages=[rules(None)])), "require no status check")


class PullRequestRefusalTest(OwnerMergeCase):
    def test_bot_authored_pr_refuses_before_any_check_read(self):
        r = routes(prs=[pr(user={"login": BOT})])
        self.assertRefused(self.merge(N, routes=r), "its author is %s, not you (%s)" % (BOT, OWNER), "approve")
        self.assertEqual(self.fake.calls_to("GET", R + "/commits/"), [])

    def test_owner_login_is_compared_case_insensitively(self):
        self.assertMerged(self.merge(N, routes=routes(me="Owner-Login")))

    def test_closed_merged_draft_and_wrong_base_refuse(self):
        cases = {
            "closed": (pr(state="closed"), "is closed, not open"),
            "merged": (pr(state="closed", merged=True), "already merged"),
            "draft": (pr(draft=True), "draft"),
            "wrong base": (pr(base={"ref": "control-state"}), "base is control-state, not the default branch main"),
        }
        for name, (p, needle) in cases.items():
            with self.subTest(case=name):
                self.assertRefused(self.merge(N, routes=routes(prs=[p])), needle)


class MergeTimeTest(OwnerMergeCase):
    def test_head_moved_after_the_check_read_refuses(self):
        moved = pr(head={"sha": MOVED, "ref": "owner/ruleset-test-b"})
        self.assertRefused(self.merge(N, routes=routes(prs=[pr(), moved])),
                           "the head moved from %s to %s" % (HEAD, MOVED))

    def test_github_refusing_the_sha_refuses(self):
        r = routes(merge={"status": 409, "body": {"message": "Head branch was modified. Review and try the merge again."}})
        code, out, err = self.merge(N, routes=r)
        self.assertEqual(code, 1, out + err)
        self.assertIn("HTTP 409", err)
        puts = self.puts()
        self.assertEqual([c["body"]["sha"] for c in puts], [HEAD])

    def test_other_merge_errors_exit_2(self):
        r = routes(merge={"status": 405, "body": {"message": "Repository rule violations found"}})
        code, out, err = self.merge(N, routes=r)
        self.assertEqual(code, 2, out + err)
        self.assertIn("Repository rule violations found", err)
        self.assertNotIn("Merged", out)

    def test_dry_run_never_merges(self):
        code, out, err = self.merge(N, "--dry-run")
        self.assertEqual(code, 0, out + err)
        self.assertIn("Dry run: not merged", out)
        self.assertEqual(self.puts(), [])
        self.assertEqual(len(self.fake.calls_to("GET", R + "/pulls/%d" % N)), 1)

    def test_dry_run_still_refuses_a_red_check(self):
        runs = [check_run("intake-check", "failure"), check_run("protected-paths")]
        self.assertRefused(self.merge(N, "--dry-run", routes=routes(runs=runs)), "intake-check is failure")

    def test_a_read_error_exits_2_and_merges_nothing(self):
        r = routes()
        r[3] = {"method": "GET", "path": R + "/rules/branches/main", "status": 404, "body": {"message": "Not Found"}}
        code, out, err = self.merge(N, routes=r)
        self.assertEqual(code, 2, out + err)
        self.assertIn("nothing merged", err)
        self.assertEqual(self.puts(), [])


class EnvironmentTest(OwnerMergeCase):
    def test_refuses_under_a_role(self):
        for env in ({"ROLE": "doer"}, {"ROLE": "control"}, {"CLAUDE_CODE_REMOTE": "true"}, {"GITHUB_ACTIONS": "true"}):
            for argv0 in (["bash", SH], [sys.executable, PY]):
                with self.subTest(env=env, entry=os.path.basename(argv0[1])):
                    code, out, err = self.merge(N, env=env, argv0=argv0)
                    self.assertEqual(code, 2, out + err)
                    self.assertIn("owner tool", err)
                    self.assertEqual(self.fake.calls(), [])

    def test_usage_errors_call_nothing(self):
        for args in ([], ["x7"], ["0"], [N, "--method", "fast-forward"], [N, "--repo", "not a slug"]):
            with self.subTest(args=args):
                code, out, err = self.merge(*args, repo=False)
                self.assertEqual(code, 2, out + err)
                self.assertEqual(self.fake.calls(), [])

    def test_sessions_cannot_run_it(self):
        from lib import bash_policy
        self.assertNotIn("owner_merge.sh", bash_policy.DOER_SCRIPTS)
        for cmd in ("scripts/owner_merge.sh 7", "bash scripts/owner_merge.sh 7 --dry-run", "./scripts/owner_merge.sh 7"):
            with self.subTest(cmd=cmd):
                ok, rule, _ = bash_policy.check(cmd, "acme/mkt-demo", ROOT, cwd=ROOT)
                self.assertEqual((ok, rule), (False, "bash-script"))

    def test_executable(self):
        for path in (SH, PY):
            self.assertTrue(os.access(path, os.X_OK), path)


if __name__ == "__main__":
    unittest.main()
