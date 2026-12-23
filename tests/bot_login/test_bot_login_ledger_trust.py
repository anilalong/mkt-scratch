"""MKT_BOT_LOGIN in ledger_check.py (the merged line's `edited`) and trust_apply.py (the promotion
guard): unset, empty and malformed fail closed with an error naming the variable, never its value,
and before any GitHub read; a valid login works, compared without regard to case."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.bot_login import support as s
from tests.control_lib.fakes import FakeGh
from tests.control_sweep import test_control_sweep_trust as tt

from control import ledger_check, switch, trust_apply  # noqa: E402

LEDGER_SCRIPT = os.path.join(s.CONTROL, "ledger_check.py")
TRUST_SCRIPT = os.path.join(s.CONTROL, "trust_apply.py")
SHA = "0123456789abcdef0123456789abcdef01234567"


def commit(login):
    return {"sha": "x", "author": {"login": login} if login else None, "commit": {"author": {"name": "n"}}}


class FakeGithub(object):
    def __init__(self, commits=(), comments=()):
        self.commits = list(commits)
        self.comments = list(comments)
        self.calls = []

    def list_pr_commits(self, pr):
        self.calls.append(("commits", pr))
        return self.commits

    def list_issue_comments(self, pr):
        self.calls.append(("comments", pr))
        return self.comments


def merged_env(value, **over):
    e = {"PR_NUMBER": "12", "HEAD_SHA": SHA, "HEAD_REF": "claude/make/2026-10-20/B-2026w43-01",
         "EVENT_ACTION": "closed", "PR_MERGED": "true", "MODE": "closed", "MKT_OWNER_LOGIN": s.OWNER}
    e.update(over)
    return s.with_bot(e, value)


class LedgerCheckTest(unittest.TestCase):
    def test_merged_line_needs_the_login(self):
        for label, value in s.bad_cases():
            gh = FakeGithub(commits=[commit(s.BOT)])
            with self.subTest(case=label):
                with self.assertRaises(switch.LoginError) as cm:
                    ledger_check.collect(merged_env(value), github=gh)
                self.assertIsInstance(cm.exception, ValueError)   # main() maps it to exit 2
                self.assertTrue(str(cm.exception).startswith(s.VAR + " is not "))
                self.assertNotIn(s.MARKER, str(cm.exception))
                self.assertEqual(gh.calls, [], "no read before the login is known")

    def test_merged_line_with_a_valid_login(self):
        for value in s.VALID:
            login = value.strip()
            with self.subTest(value=value):
                gh = FakeGithub(commits=[commit(login), commit(login.upper())])
                plan = ledger_check.collect(merged_env(value), github=gh)
                self.assertEqual(plan["entries"], [{"event": "merged", "control": "control-check", "edited": "false",
                                                    "reason": "2 commits, 0 not by %s" % login}])
                gh = FakeGithub(commits=[commit(login), commit(s.OWNER)])
                plan = ledger_check.collect(merged_env(value), github=gh)
                self.assertEqual(plan["entries"][0]["edited"], "true")
        # The default the scripts once had is gone: its commits are someone else's.
        gh = FakeGithub(commits=[commit("mkt-bot")])
        plan = ledger_check.collect(merged_env(s.BOT), github=gh)
        self.assertEqual(plan["entries"][0]["edited"], "true")
        self.assertFalse(hasattr(ledger_check, "DEFAULT_BOT"))

    def test_lines_that_do_not_name_the_bot_do_not_need_it(self):
        # Block and overturned lines never read MKT_BOT_LOGIN; only the merged line does.
        pre = {"mode": "block", "findings": [{"control": "claims_fact_checker", "rule": "claim-not-on-sheet",
                                              "severity": "block"}]}
        for label, value in s.bad_cases()[:3]:
            with self.subTest(case=label):
                plan = ledger_check.collect(merged_env(value, EVENT_ACTION="synchronize", PR_MERGED="false",
                                                       MODE="block"), precheck=pre, github=FakeGithub())
                self.assertEqual([e["event"] for e in plan["entries"]], ["block"])
                plan = ledger_check.collect(merged_env(value, EVENT_ACTION="labeled", PR_MERGED="false",
                                                       MODE="overturned"), github=FakeGithub())
                self.assertEqual([e["event"] for e in plan["entries"]], ["overturned"])
        # A merged pull request from an owner branch writes no merged line, so it needs no login.
        plan = ledger_check.collect(merged_env(None, HEAD_REF="owner/fix"), github=FakeGithub())
        self.assertEqual(plan["entries"], [])


class LedgerCheckCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mkt-bot-login-ledger-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.out = os.path.join(self.tmp, "entries.json")

    def run_cli(self, fake, value):
        env = s.clean_env(**fake.vars())
        env.update(merged_env(value))
        env = s.with_bot(env, value)
        env["GITHUB_OUTPUT"] = os.path.join(self.tmp, "gh-output")
        return subprocess.run([sys.executable, LEDGER_SCRIPT, "collect", "--out", self.out], env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)

    def test_every_case(self):
        for label, value, ok in s.cases():
            author = value.strip() if ok else s.BOT
            routes = [{"method": "GET", "path": "repos/acme/mkt/pulls/12/commits", "pages": [[commit(author)]]}]
            with self.subTest(case=label), FakeGh(routes) as fake:
                if os.path.exists(self.out):
                    os.remove(self.out)
                p = self.run_cli(fake, value)
                if ok:
                    self.assertEqual(p.returncode, 0, p.stderr)
                    with open(self.out) as f:
                        plan = json.load(f)
                    self.assertEqual(plan["entries"][0]["edited"], "false")
                    continue
                self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                self.assertTrue(p.stderr.startswith("ledger_check.py: %s is not " % s.VAR), p.stderr)
                self.assertNotIn(s.MARKER, p.stdout + p.stderr)
                self.assertFalse(os.path.exists(self.out), "no plan, so the write step has nothing to write")
                self.assertEqual(fake.calls(), [])


class TrustGuardTest(unittest.TestCase):
    def test_without_the_owner_the_guard_needs_the_bot_login(self):
        commits = [{"author": {"login": tt.BOT}}]
        for label, value in s.bad_cases():
            with self.subTest(case=label):
                with self.assertRaises(trust_apply.Refused) as cm:
                    trust_apply.check_pull_request(tt.pr(), tt.FILES, commits, None, None, value)
                self.assertIn(s.VAR + " is not set or not a GitHub login", str(cm.exception))
                self.assertNotIn(s.MARKER, str(cm.exception))
        self.assertEqual(trust_apply.check_pull_request(tt.pr(), tt.FILES, commits, None, None, s.BOT), tt.PATH)
        # The machine account never confirms a promotion, whatever the case of its login.
        for merger in (s.BOT, s.BOT.upper()):
            with self.assertRaises(trust_apply.Refused):
                trust_apply.check_pull_request(tt.pr(merged_by={"login": merger}), tt.FILES, commits, None, None,
                                               s.BOT)
        self.assertFalse(hasattr(trust_apply, "DEFAULT_BOT_LOGIN"))

    def test_with_the_owner_the_merger_must_be_the_owner(self):
        self.assertEqual(trust_apply.check_pull_request(tt.pr(), tt.FILES, tt.COMMITS, tt.OWNER, tt.BOT, s.BOT),
                         tt.PATH)
        with self.assertRaises(trust_apply.Refused):
            trust_apply.check_pull_request(tt.pr(merged_by={"login": s.BOT}), tt.FILES, tt.COMMITS, tt.OWNER,
                                           tt.BOT, s.BOT)


class TrustCliTest(unittest.TestCase):
    def run_cli(self, fake, value, summary):
        env = s.clean_env(**fake.vars())
        env.update({"MKT_OWNER_LOGIN": tt.OWNER, "MKT_CONTROL_BOT_LOGIN": tt.BOT, "GITHUB_STEP_SUMMARY": summary})
        env = s.with_bot(env, value)
        return subprocess.run([sys.executable, TRUST_SCRIPT, "--pr", "77"], env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True)

    def test_every_case(self):
        text = tt.scorecard_text([tt.GOOD])
        tmp = tempfile.mkdtemp(prefix="mkt-bot-login-trust-")
        self.addCleanup(shutil.rmtree, tmp, True)
        for n, (label, value, ok) in enumerate(s.cases()):
            summary = os.path.join(tmp, "summary-%d.md" % n)
            with self.subTest(case=label), FakeGh(tt.routes(), tt.gh_files(text)) as fake:
                p = self.run_cli(fake, value, summary)
                if ok:
                    self.assertEqual(p.returncode, 0, p.stderr)
                    self.assertEqual(json.loads(p.stdout)["promotions"][0]["applied"], True)
                    continue
                self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
                self.assertTrue(p.stderr.startswith("trust_apply.py: refused: %s is not " % s.VAR), p.stderr)
                with open(summary) as f:
                    self.assertIn("trust: refused: %s is not " % s.VAR, f.read())
                self.assertNotIn(s.MARKER, p.stdout + p.stderr)
                self.assertEqual(fake.calls(), [], "refused before any read")
                self.assertEqual(fake.state()["commits"], [])


if __name__ == "__main__":
    unittest.main()
