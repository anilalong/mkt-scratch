"""scripts/control/ledger_check.py: the block, overturned and merged lines in control/ledger/controls.md
(docs/CONTRACTS.md section 16.5), with a fake gh for the reads and the control-state writes."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.control_check.support import CONTROL, MAKE, ROOT, SHA, clean_env
from tests.control_lib.fakes import FakeGh

sys.path.insert(0, os.path.join(ROOT, "scripts"))

from control import ledger_check  # noqa: E402

SCRIPT = os.path.join(CONTROL, "ledger_check.py")
LAYOUT = os.path.join(ROOT, "control-state-layout", "control", "ledger", "controls.md")
NOW = "2026-10-20T09:00:00Z"
OWNER = "owner-login"


def ledger_text():
    with open(LAYOUT, encoding="utf-8") as f:
        return f.read()


def comment(login, body, at, association="COLLABORATOR"):
    return {"user": {"login": login}, "body": body, "created_at": at, "author_association": association}


def commit(login):
    return {"sha": "x", "author": {"login": login} if login else None, "commit": {"author": {"name": "n"}}}


class FakeGithub(object):
    def __init__(self, comments=(), commits=()):
        self.comments = list(comments)
        self.commits = list(commits)
        self.calls = []

    def list_issue_comments(self, pr):
        self.calls.append(("comments", pr))
        return self.comments

    def list_pr_commits(self, pr):
        self.calls.append(("commits", pr))
        return self.commits


def env(**over):
    e = {"PR_NUMBER": "12", "HEAD_SHA": SHA, "HEAD_REF": MAKE, "EVENT_ACTION": "synchronize", "PR_MERGED": "false",
         "MODE": "review", "MKT_OWNER_LOGIN": OWNER, "MKT_BOT_LOGIN": "mkt-bot"}
    e.update(over)
    return e


class ReasonAndEditedTest(unittest.TestCase):
    def test_newest_owner_comment_wins(self):
        comments = [comment(OWNER, "overturned: first reason", "2026-10-20T08:00:00Z"),
                    comment("mkt-bot", "overturned: planted reason", "2026-10-20T08:30:00Z"),
                    comment(OWNER, "  Overturned:  the claim is on the sheet since PR 40\nmore", "2026-10-20T08:20:00Z"),
                    comment(OWNER, "looks fine, overturned: not a prefix", "2026-10-20T08:40:00Z")]
        self.assertEqual(ledger_check.overturn_reason(comments, OWNER), "the claim is on the sheet since PR 40")

    def test_reason_limits(self):
        long = comment(OWNER, "overturned: " + "word " * 60, "t")
        r = ledger_check.overturn_reason([long], OWNER)
        self.assertLessEqual(len(r), 140)
        self.assertTrue(r.endswith("..."))
        pii = comment(OWNER, "overturned: ask jane.doe@acme-corp.com", "t")
        self.assertEqual(ledger_check.overturn_reason([pii], OWNER), ledger_check.PII_REASON)
        self.assertEqual(ledger_check.overturn_reason([], OWNER), ledger_check.NO_REASON)
        self.assertEqual(ledger_check.overturn_reason([comment(OWNER, "overturned:", "t")], OWNER),
                         ledger_check.NO_REASON)

    def test_repository_owner_when_the_variable_is_unset(self):
        comments = [comment("someone", "overturned: collaborator", "t1"),
                    comment("boss", "overturned: owner reason", "t0", association="OWNER")]
        self.assertEqual(ledger_check.overturn_reason(comments, None), "owner reason")

    def test_edited(self):
        self.assertEqual(ledger_check.edited_from_commits([commit("mkt-bot"), commit("mkt-bot")], "mkt-bot"),
                         (False, 2, 0))
        self.assertEqual(ledger_check.edited_from_commits([commit("mkt-bot"), commit(OWNER)], "mkt-bot"),
                         (True, 2, 1))
        self.assertEqual(ledger_check.edited_from_commits([commit("mkt-bot"), commit(None)], "mkt-bot"),
                         (True, 2, 1))
        self.assertEqual(ledger_check.edited_from_commits([commit("MKT-BOT")], "mkt-bot"), (False, 1, 0))
        self.assertEqual(ledger_check.edited_from_commits([], "mkt-bot"), (True, 0, 0))


class CollectTest(unittest.TestCase):
    def test_merged_agent_pr(self):
        gh = FakeGithub(commits=[commit("mkt-bot"), commit(OWNER)])
        plan = ledger_check.collect(env(EVENT_ACTION="closed", PR_MERGED="true", MODE="closed"), github=gh)
        self.assertEqual(plan["entries"], [{"event": "merged", "control": "control-check", "edited": "true",
                                            "reason": "2 commits, 1 not by mkt-bot"}])
        unedited = ledger_check.collect(env(EVENT_ACTION="closed", PR_MERGED="true", MODE="closed"),
                                        github=FakeGithub(commits=[commit("mkt-bot")]))
        self.assertEqual(unedited["entries"][0]["edited"], "false")

    def test_merged_owner_pr_and_closed_unmerged_write_nothing(self):
        gh = FakeGithub(commits=[commit(OWNER)])
        self.assertEqual(ledger_check.collect(env(EVENT_ACTION="closed", PR_MERGED="true", HEAD_REF="owner/x"),
                                              github=gh)["entries"], [])
        self.assertEqual(ledger_check.collect(env(EVENT_ACTION="closed", PR_MERGED="false"), github=gh)["entries"], [])
        self.assertEqual(gh.calls, [])

    def test_overturned(self):
        gh = FakeGithub(comments=[comment(OWNER, "overturned: false block", "t")])
        plan = ledger_check.collect(env(MODE="overturned"), github=gh)
        self.assertEqual(plan["entries"], [{"event": "overturned", "control": None, "edited": "",
                                            "reason": "head 0123456: false block", "head": "0123456"}])

    def test_blocks_from_precheck_and_result(self):
        pre = {"mode": "block", "findings": [
            {"control": "claims_fact_checker", "rule": "claim-not-on-sheet", "severity": "block"},
            {"control": "claims_fact_checker", "rule": "claim-expired", "severity": "block"},
            {"control": "compliance_policy_reviewer", "rule": "instruction-found", "severity": "warn"}]}
        plan = ledger_check.collect(env(MODE="block"), precheck=pre, github=FakeGithub())
        self.assertEqual(plan["entries"], [{"event": "block", "control": "claims_fact_checker", "edited": "",
                                            "reason": "rules: claim-not-on-sheet, claim-expired; head 0123456"}])
        result = {"verdict": "block", "findings": [
            {"control": "control-check", "rule": "no-verdict", "severity": "block"}],
            "controls": [{"control": "compliance_policy_reviewer", "verdict": "block", "findings": 0}]}
        plan = ledger_check.collect(env(), result=result, github=FakeGithub())
        self.assertEqual([(e["control"], e["reason"]) for e in plan["entries"]],
                         [("compliance_policy_reviewer", "rules: control verdict block; head 0123456"),
                          ("control-check", "rules: no-verdict; head 0123456")])
        passed = ledger_check.collect(env(), result={"verdict": "pass", "findings": []}, github=FakeGithub())
        self.assertEqual(passed["entries"], [])


class ApplyTest(unittest.TestCase):
    def block(self, control, rules="rules: x; head 0123456"):
        return {"event": "block", "control": control, "edited": "", "reason": rules}

    def test_block_then_overturned_then_merged(self):
        text = ledger_text()
        t1 = ledger_check.apply_entries(text, 12, [self.block("claims_fact_checker"),
                                                   self.block("compliance_policy_reviewer")], NOW)
        self.assertTrue(t1.startswith(text))
        self.assertTrue(t1.endswith("| 2026-10-20T09:00:00Z | 12 | claims_fact_checker | block |  | "
                                    "rules: x; head 0123456 |\n| 2026-10-20T09:00:00Z | 12 | compliance_policy_reviewer "
                                    "| block |  | rules: x; head 0123456 |\n"))
        t2 = ledger_check.apply_entries(t1, 12, [{"event": "overturned", "control": None, "edited": "",
                                                  "reason": "fine"}], "2026-10-20T10:00:00Z")
        rows = ledger_check.parse_rows(t2)
        self.assertEqual([(r[2], r[3], r[5]) for r in rows[-2:]],
                         [("claims_fact_checker", "overturned", "fine"),
                          ("compliance_policy_reviewer", "overturned", "fine")])
        t3 = ledger_check.apply_entries(t2, 12, [{"event": "merged", "control": "control-check", "edited": "false",
                                                  "reason": "1 commit, 0 not by mkt-bot"}], NOW)
        self.assertEqual(ledger_check.parse_rows(t3)[-1][2:5], ["control-check", "merged", "false"])

    def test_the_same_lines_twice_add_nothing(self):
        entries = [self.block("claims_fact_checker"),
                   {"event": "overturned", "control": None, "edited": "", "reason": "fine"},
                   {"event": "merged", "control": "control-check", "edited": "true", "reason": "r"}]
        t1 = ledger_check.apply_entries(ledger_text(), 12, entries, NOW)
        t2 = ledger_check.apply_entries(t1, 12, entries, "2026-10-21T09:00:00Z")
        self.assertEqual(t1, t2)
        self.assertEqual(len(ledger_check.parse_rows(t1)), 3)
        # Another pull request is its own key.
        t3 = ledger_check.apply_entries(t1, 13, entries, NOW)
        self.assertEqual(len(ledger_check.parse_rows(t3)), 6)

    def overturn(self, head, reason):
        return {"event": "overturned", "control": None, "edited": "", "head": head,
                "reason": "head %s: %s" % (head, reason)}

    def test_overturn_is_recorded_per_head(self):
        # Regression (security F2): the overturned line names the head it was given for, and a
        # later overturn of a new head is its own line.
        t1 = ledger_check.apply_entries(ledger_text(), 12, [self.block("claims_fact_checker")], NOW)
        t2 = ledger_check.apply_entries(t1, 12, [self.overturn("aaaaaaa", "fine")], NOW)
        t3 = ledger_check.apply_entries(t2, 12, [self.overturn("aaaaaaa", "fine")], NOW)
        self.assertEqual(t2, t3)
        t4 = ledger_check.apply_entries(t3, 12, [self.overturn("bbbbbbb", "still fine")], NOW)
        self.assertEqual([r[5] for r in ledger_check.parse_rows(t4) if r[3] == "overturned"],
                         ["head aaaaaaa: fine", "head bbbbbbb: still fine"])

    def test_a_late_reason_is_appended_once(self):
        # Regression (security F6): the label came before the comment, so the first line has no
        # reason; a later run on the same head that finds the comment adds the reason once.
        t1 = ledger_check.apply_entries(ledger_text(), 12, [self.block("claims_fact_checker")], NOW)
        t2 = ledger_check.apply_entries(t1, 12, [self.overturn("aaaaaaa", ledger_check.NO_REASON)], NOW)
        t3 = ledger_check.apply_entries(t2, 12, [self.overturn("aaaaaaa", "claim C-99 was approved")],
                                        "2026-10-20T09:10:00Z")
        t4 = ledger_check.apply_entries(t3, 12, [self.overturn("aaaaaaa", "claim C-99 was approved")],
                                        "2026-10-20T09:20:00Z")
        self.assertEqual(t3, t4)
        self.assertTrue(t3.startswith(t2), "append-only")
        self.assertEqual([r[5] for r in ledger_check.parse_rows(t3) if r[3] == "overturned"],
                         ["head aaaaaaa: no reason given", "head aaaaaaa: claim C-99 was approved"])
        # A run that still finds no reason adds nothing.
        self.assertEqual(ledger_check.apply_entries(t2, 12, [self.overturn("aaaaaaa", ledger_check.NO_REASON)], NOW),
                         t2)

    def test_overturned_without_a_block_line(self):
        t = ledger_check.apply_entries(ledger_text(), 12, [{"event": "overturned", "control": None, "edited": "",
                                                            "reason": "fine"}], NOW)
        self.assertEqual(ledger_check.parse_rows(t)[-1][2:4], ["control-check", "overturned"])

    def test_pipes_in_a_reason_cannot_add_columns(self):
        t = ledger_check.apply_entries(ledger_text(), 12, [{"event": "overturned", "control": None, "edited": "",
                                                            "reason": "a | b | c"}], NOW)
        self.assertEqual(len(ledger_check.parse_rows(t)[-1]), 6)


class LedgerCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mkt-ledger-")
        self.plan = os.path.join(self.tmp, "entries.json")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cli(self, f, args, **extra):
        e = clean_env()
        e.update(f.vars())
        e.update(env(**extra))
        e["GITHUB_OUTPUT"] = os.path.join(self.tmp, "out.txt")
        return subprocess.run([sys.executable, SCRIPT] + args, env=e, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def test_merged_collect_then_write(self):
        routes = [{"method": "GET", "path": "repos/acme/mkt/pulls/12/commits",
                   "pages": [[commit("mkt-bot")], [commit(OWNER)]]}]
        files = {"control-state:control/ledger/controls.md": {"content": ledger_text(), "sha": "s1"}}
        with FakeGh(routes, files) as f:
            p = self.run_cli(f, ["collect", "--out", self.plan], EVENT_ACTION="closed", PR_MERGED="true",
                             MODE="closed")
            self.assertEqual(p.returncode, 0, p.stderr.decode())
            with open(os.path.join(self.tmp, "out.txt")) as fh:
                self.assertIn("entries=1", fh.read())
            p = self.run_cli(f, ["write", self.plan, "--now", NOW])
            self.assertEqual(p.returncode, 0, p.stderr.decode())
            text = f.file("control-state:control/ledger/controls.md")
            self.assertTrue(text.endswith("| 2026-10-20T09:00:00Z | 12 | control-check | merged | true | "
                                          "2 commits, 1 not by mkt-bot |\n"))
            commits = f.state()["commits"]
            self.assertEqual(len(commits), 1)
            self.assertEqual(commits[0]["message"], "control-check: ledger controls, PR 12 merged")
            # A rerun of the same job writes nothing new.
            p = self.run_cli(f, ["write", self.plan, "--now", "2026-10-20T09:05:00Z"])
            self.assertEqual(p.returncode, 0, p.stderr.decode())
            self.assertEqual(len(f.state()["commits"]), 1)

    def test_overturned_collect_reads_comments(self):
        routes = [{"method": "GET", "path": "repos/acme/mkt/issues/12/comments",
                   "pages": [[comment(OWNER, "overturned: the sheet has C-7 since PR 40", "t")]]}]
        with FakeGh(routes) as f:
            p = self.run_cli(f, ["collect", "--out", self.plan], MODE="overturned")
            self.assertEqual(p.returncode, 0, p.stderr.decode())
        with open(self.plan) as fh:
            plan = json.load(fh)
        self.assertEqual(plan["entries"][0]["reason"], "head 0123456: the sheet has C-7 since PR 40")

    def test_write_conflict_retries_on_the_new_text(self):
        # Another writer appends a line between the read and the write; the retry keeps both.
        other = ledger_text() + "| 2026-10-20T08:59:00Z | 11 | claims_fact_checker | block |  | r |\n"
        routes = [{"method": "PUT", "path": "repos/acme/mkt/contents/control/ledger/controls.md",
                   "responses": [{"mutate": {"control-state:control/ledger/controls.md": other}, "passthrough": True},
                                 {"passthrough": True}]}]
        files = {"control-state:control/ledger/controls.md": {"content": ledger_text(), "sha": "s1"}}
        with open(self.plan, "w") as fh:
            json.dump({"pr": 12, "entries": [{"event": "block", "control": "claims_fact_checker", "edited": "",
                                              "reason": "rules: claim-not-on-sheet; head 0123456"}]}, fh)
        with FakeGh(routes, files) as f:
            p = self.run_cli(f, ["write", self.plan, "--now", NOW])
            self.assertEqual(p.returncode, 0, p.stderr.decode())
            rows = ledger_check.parse_rows(f.file("control-state:control/ledger/controls.md"))
            self.assertEqual([r[1] for r in rows], ["11", "12"])

    def test_empty_plan_writes_nothing(self):
        with open(self.plan, "w") as fh:
            json.dump({"pr": 12, "entries": []}, fh)
        with FakeGh([]) as f:
            p = self.run_cli(f, ["write", self.plan])
            self.assertEqual(p.returncode, 0, p.stderr.decode())
            self.assertEqual(f.calls(), [])

    def test_script_is_executable(self):
        self.assertTrue(os.access(SCRIPT, os.X_OK))


if __name__ == "__main__":
    unittest.main()
