"""Shared fixtures for the heartbeat and kill tests: a GitHub scenario for the fake gh.

The fake gh (tests/control_lib/fakes.py) matches a route with "?" exactly and a route
without "?" on any query. The three pull request lists differ only by query, so their
routes carry the exact query the code sends; the paths double as the documented endpoints.
"""

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if os.path.join(ROOT, "scripts") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "scripts"))

from control import heartbeat as _heartbeat  # noqa: E402

# The routines whose run branches the heartbeat reads, one lookup each.
ROUTINES = _heartbeat.ROUTINES

R = "repos/acme/mkt"
RECENT = R + "/pulls?state=all&sort=created&direction=desc&per_page=100"
OPEN = R + "/pulls?state=open&per_page=100&base=main"
CLOSED = R + "/pulls?state=closed&sort=updated&direction=desc&per_page=100"
LAYOUT = os.path.join(ROOT, "control-state-layout", "control")

OWNER = "owner-login"
BOT = "mkt-bot"
ZONE = "America/Los_Angeles"   # UTC-7 in October
DATE = "2026-10-20"            # a Tuesday
NOW = "2026-10-20T15:47:00Z"   # 08:47 local
# 07:30 in Los Angeles: 14:30 UTC in October (daylight time).
EXPECTED = """expected:
  - name: sense
    branch_prefix: claude/sense/
    days: mon
    expected_by_local: "07:30"
  - name: make
    branch_prefix: claude/make/
    days: mon-fri
    expected_by_local: "07:30"
  - name: retro
    branch_prefix: claude/retro/
    days: fri
    expected_by_local: "07:30"
"""


def layout(rel):
    with open(os.path.join(LAYOUT, rel), encoding="utf-8") as f:
        return f.read()


def sha(ch):
    return ch * 40


def pr(n, ref, created="2026-10-20T14:00:00Z", state="open", base="main", head_sha=None, login=BOT,
       labels=(), updated=None, merged_at=None):
    return {"number": n, "state": state, "head": {"ref": ref, "sha": head_sha or sha("%x" % (n % 16))},
            "base": {"ref": base}, "user": {"login": login}, "created_at": created,
            "updated_at": updated or created, "merged_at": merged_at,
            "labels": [{"name": l} for l in labels], "draft": False}


def env(**extra):
    e = {"MKT_TZ": ZONE, "MKT_OWNER_LOGIN": OWNER, "MKT_BOT_LOGIN": BOT, "MKT_DAILY_RUN_CEILING": "12",
         "MKT_CEILING_ENFORCE": "kill", "GITHUB_REPOSITORY": "acme/mkt", "GITHUB_RUN_ID": "4242",
         "GITHUB_SERVER_URL": "https://github.com"}
    e.update(extra)
    return e


class Scenario(object):
    """What GitHub holds. routes() and files() feed tests.control_lib.fakes.FakeGh."""

    def __init__(self):
        self.recent = []
        self.open = []
        self.closed = []
        self.details = {}
        self.statuses = {}
        self.commit_dates = {}
        self.refs = dict((routine, []) for routine in ROUTINES)
        self.activity = []
        self.issue_comments = []
        self.review_comments = []
        self.reviews = {}
        self.issues = []
        # The daily owner audit (milestone M1): the ruleset bypasses and the control-state commits.
        self.rule_suites = []
        self.state_commits = []
        self.state = json.loads(layout("state.json"))
        self.kill = layout("kill.yaml")
        self.date = DATE

    def add_open(self, p):
        self.open.append(p)
        self.recent.append(p)
        return p

    def lock(self, routine, leaf="lock", date=None):
        self.refs[routine].append("refs/heads/claude/%s/%s/%s" % (routine, date or self.date, leaf))

    def routes(self):
        rs = [
            {"method": "GET", "path": RECENT, "body": self.recent},
            {"method": "GET", "path": OPEN, "pages": [self.open]},
            {"method": "GET", "path": CLOSED, "body": self.closed},
            {"method": "GET", "path": R + "/activity", "body": self.activity},
            {"method": "GET", "path": R + "/issues/comments", "pages": [self.issue_comments]},
            {"method": "GET", "path": R + "/pulls/comments", "pages": [self.review_comments]},
            {"method": "GET", "path": R + "/issues", "pages": [self.issues]},
            {"method": "POST", "path": R + "/issues", "responses": [
                {"status": 201, "body": {"number": 900 + i}} for i in range(12)]},
            {"method": "GET", "path": R + "/rulesets/rule-suites", "pages": [self.rule_suites]},
            {"method": "GET", "path": R + "/commits", "pages": [self.state_commits]},
        ]
        for routine, refs in self.refs.items():
            rs.append({"method": "GET", "path": R + "/git/matching-refs/heads/claude/%s/%s" % (routine, self.date),
                       "body": [{"ref": r, "object": {"sha": sha("1"), "type": "commit"}} for r in refs]})
        numbers = set(p["number"] for p in self.open + self.closed + self.recent)
        for n in sorted(numbers):
            rs.append({"method": "GET", "path": R + "/pulls/%d/reviews" % n, "pages": [self.reviews.get(n, [])]})
            if n in self.details:
                rs.append({"method": "GET", "path": R + "/pulls/%d" % n, "body": self.details[n]})
        heads = set(p["head"]["sha"] for p in self.open + self.recent)
        for h in sorted(heads):
            rs.append({"method": "GET", "path": R + "/commits/%s/statuses" % h,
                       "pages": [self.statuses.get(h, [])]})
            if h in self.commit_dates:
                rs.append({"method": "GET", "path": R + "/commits/%s" % h,
                           "body": {"sha": h, "commit": {"committer": {"date": self.commit_dates[h]}}}})
        return rs

    def files(self):
        return {
            "control-state:control/state.json": {"content": json.dumps(self.state, indent=2) + "\n", "sha": "st1"},
            "control-state:control/kill.yaml": {"content": self.kill, "sha": "k1"},
            "control-state:control/ledger/controls.md": {"content": layout("ledger/controls.md"), "sha": "l1"},
        }
