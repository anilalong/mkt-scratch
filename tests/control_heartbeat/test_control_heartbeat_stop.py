"""scripts/control/stop_all.py: which pull requests STOP ALL closes, the close calls through a
fake gh, and the ledger lines."""

import os
import subprocess
import sys
import tempfile
import unittest

from tests.control_heartbeat import support as s
from tests.control_lib.fakes import FakeGh

from control import kill_apply, stop_all  # noqa: E402

SCRIPT = os.path.join(s.ROOT, "scripts", "control", "stop_all.py")
LEDGER = "control-state:control/ledger/controls.md"


def row(scope, target="", agents=""):
    return kill_apply.validate("add", scope, target, agents, "test")


def card(agent):
    return ("---\nbrief_id: B-2026w43-01\nagent: %s\ntier: T2\nconfidence: 0.8\ninstruction_found: no\n"
            "first_run: no\nsources: none\npii_scan: clean\nstatus: done\naction_hash: none\n---\n\n## brief_id\n"
            % agent)


def f(name, status="added"):
    return {"filename": name, "status": status}


class Fixture(object):
    """Open PRs and their files and cards, for select()."""

    def __init__(self):
        self.prs = []
        self.files = {}
        self.cards = {}

    def add(self, n, ref, files, labels=(), agent=None, base="main"):
        p = s.pr(n, ref, labels=labels, base=base)
        self.prs.append(p)
        self.files[n] = list(files)
        if agent is not None:
            path = "cards/B-2026w43-%02d.md" % n
            self.files[n].append(f(path))
            self.cards[(path, p["head"]["sha"])] = card(agent)
        return p

    def select(self, r):
        return stop_all.select(r, self.prs, lambda n: self.files[n], lambda path, ref: self.cards.get((path, ref)))


class SelectTest(unittest.TestCase):
    def setUp(self):
        self.fx = Fixture()
        self.fx.add(1, "claude/make/2026-10-20/B-2026w43-01", [f("actions/B-2026w43-01.json"), f("drafts/a.md")],
                    agent="content_writer")
        self.fx.add(2, "claude/make/2026-10-20/B-2026w43-02", [f("drafts/b.md")], agent="content_writer")
        self.fx.add(3, "claude/make/2026-10-20/B-2026w43-03", [f("drafts/c.md")], labels=["T3"],
                    agent="seo_strategist")
        self.fx.add(4, "claude/make/2026-10-20/B-2026w43-04", [f("actions/B-2026w43-04.json", "removed")],
                    agent="content_writer")
        self.fx.add(5, "owner/fix", [f("actions/x.json")])
        self.fx.add(6, "claude/make/2026-10-20/B-2026w43-06", [f("actions/y.json")], base="claude/plan/x")
        self.fx.add(7, "claude/make/2026-10-20/B-2026w43-07", [f("actions/B-2026w43-07.json", "modified")],
                    agent="head_lifecycle")
        self.fx.add(8, "claude/make/2026-10-20/B-2026w43-08", [f("actions/B-2026w43-08.json")])   # no card
        # T1 pull requests into live/<slug> (review finding F9): one with an action, one without.
        self.fx.add(9, "claude/make/2026-10-20/B-2026w43-09", [f("actions/B-2026w43-09.json"), f("drafts/t1.md")],
                    agent="positioning_messaging_specialist", base="live/dryrun-noop")
        self.fx.add(10, "claude/make/2026-10-20/B-2026w43-10", [f("drafts/t1.md")],
                    agent="positioning_messaging_specialist", base="live/dryrun-noop")

    def closed(self, r):
        to_close, _skipped, errors = self.fx.select(r)
        self.assertEqual(errors, [])
        return [c["pr"] for c in to_close]

    def test_scope_all_closes_every_pr_with_an_external_action(self):
        self.assertEqual(self.closed(row("all")), [1, 3, 7, 8, 9])
        _c, skipped, _e = self.fx.select(row("all"))
        why = {x["pr"]: x["why"] for x in skipped}
        self.assertEqual(why[2], "no external action")
        self.assertEqual(why[4], "no external action")   # the action file is removed
        self.assertEqual(why[10], "no external action")
        self.assertIn("not an open claude/", why[5])
        self.assertIn("not an open claude/", why[6])

    def test_scoped_rows_follow_the_card_agent(self):
        self.assertEqual(self.closed(row("agent", "content_writer")), [1, 8])
        self.assertEqual(self.closed(row("agent", "seo_strategist")), [3, 8])
        self.assertEqual(self.closed(row("pod", "organic")), [1, 3, 8])
        self.assertEqual(self.closed(row("pod", "lifecycle")), [7, 8])
        self.assertEqual(self.closed(row("lane", "email", "head_lifecycle")), [7, 8])
        self.assertEqual(self.closed(row("channel", "blog")), [1, 3, 7, 8, 9])   # empty agents covers every doer
        self.assertEqual(self.closed(row("agent", "positioning_messaging_specialist")), [8, 9])
        self.assertEqual(self.closed(row("lane", "dryrun-noop", "positioning_messaging_specialist")), [8, 9])
        # A card by a named agent is not the main session: a cmo row does not cover it.
        self.assertEqual(self.closed(row("agent", "cmo")), [8])

    def test_unreadable_files_are_errors(self):
        from control import gh

        def boom(n):
            raise gh.GhError(500, "GET", "x", "boom")
        to_close, _s, errors = stop_all.select(row("all"), self.fx.prs, boom, lambda p, r: None)
        self.assertEqual(to_close, [])
        self.assertEqual(len(errors), 8)

    def test_card_agent(self):
        self.assertEqual(stop_all.card_agent(card("content_writer")), "content_writer")
        self.assertEqual(stop_all.card_agent("no front matter"), "")
        self.assertEqual(stop_all.card_agent(None), "")


class CloseTest(unittest.TestCase):
    def scenario(self):
        fx = Fixture()
        fx.add(1, "claude/make/2026-10-20/B-2026w43-01", [f("actions/B-2026w43-01.json")], agent="content_writer")
        fx.add(2, "claude/make/2026-10-20/B-2026w43-02", [f("drafts/b.md")], agent="content_writer")
        fx.add(3, "claude/make/2026-10-20/B-2026w43-03", [f("actions/B-2026w43-03.json")], agent="seo_strategist")
        fx.add(4, "claude/make/2026-10-20/B-2026w43-04", [f("actions/B-2026w43-04.json")], agent="content_writer",
               base="live/dryrun-noop")
        routes = [{"method": "GET", "path": s.R + "/pulls?state=open&per_page=100", "pages": [fx.prs]}]
        for p in fx.prs:
            n = p["number"]
            routes.append({"method": "GET", "path": s.R + "/pulls/%d/files" % n, "pages": [fx.files[n]]})
            routes.append({"method": "PATCH", "path": s.R + "/pulls/%d" % n,
                           "body": {"number": n, "state": "closed", "closed_at": "2026-10-20T08:01:30Z"}})
            routes.append({"method": "POST", "path": s.R + "/issues/%d/comments" % n, "status": 201,
                           "body": {"id": 100 + n}})
        files = {"control-state:control/ledger/controls.md": {"content": s.layout("ledger/controls.md"),
                                                              "sha": "l1"}}
        for (path, ref), text in fx.cards.items():
            files["%s:%s" % (ref, path)] = {"content": text, "sha": "x"}
        return routes, files

    def test_close_comments_and_times(self):
        routes, files = self.scenario()
        with FakeGh(routes, files) as fg, fg.patched():
            result = stop_all.close_all(row("agent", "content_writer"), "https://github.com/acme/mkt/actions/runs/7",
                                        "2026-10-20T08:00:00Z")
            calls = fg.calls()
        # The kill drill: one pull request into main and one T1 pull request into live/dryrun-noop,
        # both with an action of the agent: both close (review finding F9).
        self.assertEqual([c["pr"] for c in result["closed"]], [1, 4])
        self.assertEqual(result["closed"][0]["seconds_after_kill"], 90)
        self.assertEqual(result["closed"][0]["why"], "actions/B-2026w43-01.json")
        patches = [c for c in calls if c["method"] == "PATCH"]
        self.assertEqual([c["path"] for c in patches], [s.R + "/pulls/1", s.R + "/pulls/4"])
        self.assertEqual(patches[0]["body"], {"state": "closed"})
        comment = [c for c in calls if c["method"] == "POST"][0]
        self.assertEqual(comment["path"], s.R + "/issues/1/comments")
        self.assertIn("https://github.com/acme/mkt/actions/runs/7", comment["body"]["body"])
        self.assertIn("runbooks/kill.md", comment["body"]["body"])
        # The card was read at the pull request's head commit.
        self.assertTrue(any(c["path"].startswith(s.R + "/contents/cards/B-2026w43-01.md?ref=" + s.sha("1"))
                            for c in calls))

    def test_cli_close_then_ledger(self):
        routes, files = self.scenario()
        with tempfile.TemporaryDirectory() as d, FakeGh(routes, files) as fg:
            out = os.path.join(d, "closed.json")
            e = fg.env(KILL_SCOPE="all", KILL_TARGET="", KILL_AGENTS="", KILL_AT="2026-10-20T08:00:00Z",
                       GITHUB_RUN_ID="7", GITHUB_SERVER_URL="https://github.com")
            p = subprocess.run([sys.executable, SCRIPT, "close", "--out", out], env=e, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, universal_newlines=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("closed PR 1 at 2026-10-20T08:01:30Z, 90 s after the kill row", p.stdout)
            self.assertIn("closed PR 3 at", p.stdout)
            self.assertIn("closed PR 4 at", p.stdout, "the T1 pull request into live/dryrun-noop")
            self.assertIn("left open PR 2: no external action", p.stdout)
            p = subprocess.run([sys.executable, SCRIPT, "ledger", out], env=e, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, universal_newlines=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            ledger = fg.file(LEDGER)
            # Rerun: identical rows are not added twice.
            p = subprocess.run([sys.executable, SCRIPT, "ledger", out], env=e, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, universal_newlines=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(fg.file(LEDGER), ledger)
        rows = [l for l in ledger.splitlines() if l.startswith("| 2026")]
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[0], "| 2026-10-20T08:01:30Z | 1 | chief_of_staff | stop-all-closed |  | kill all; run 7 |")
        self.assertEqual(rows[2], "| 2026-10-20T08:01:30Z | 4 | chief_of_staff | stop-all-closed |  | kill all; run 7 |")
        self.assertIn("| stop-all |  | kill all; 3 closed, 0 errors; run 7 |", rows[3])

    def test_cli_refuses_a_bad_row(self):
        with FakeGh() as fg:
            p = subprocess.run([sys.executable, SCRIPT, "close", "--out", "/nonexistent/x.json"],
                               env=fg.env(KILL_SCOPE="agent", KILL_TARGET="nobody"), stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, universal_newlines=True)
            self.assertEqual(p.returncode, 1)
            self.assertEqual(fg.calls(), [])


class LedgerRowsTest(unittest.TestCase):
    def test_rows(self):
        result = {"row": {"scope": "agent", "target": "content_writer", "agents": ""},
                  "closed": [{"pr": 4, "closed_at": "2026-10-20T08:02:00Z"}], "errors": [],
                  "finished_at": "2026-10-20T08:02:10Z"}
        rows = stop_all.ledger_rows(result, "99")
        self.assertEqual(rows[0], ["2026-10-20T08:02:00Z", "4", "chief_of_staff", "stop-all-closed", "",
                                   "kill agent content_writer; run 99"])
        self.assertEqual(rows[1][3], "stop-all")
        self.assertEqual(len(rows[0]), 6)


if __name__ == "__main__":
    unittest.main()
