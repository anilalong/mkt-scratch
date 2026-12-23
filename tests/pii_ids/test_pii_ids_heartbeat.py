"""The guardrails with a Luhn-valid 18-digit campaign id (review finding L1): g02 (per campaign) and
g03 (per lane) trip, their pages open naming the campaign, the lower.py call is clean, and apply
stores the trigger under a key the PII scan of control/state.json accepts."""

import json
import os
import shutil
import tempfile
import unittest

from tests.control_heartbeat import support as hs
from tests.control_lib.fakes import FakeGh
from tests.guardrails import support as gs
from tests.guardrails.test_guardrails_heartbeat import STATE, Base
from tests.pii_ids import support as s

from control import github, guardrails_eval as ge  # noqa: E402
from control import heartbeat as hb  # noqa: E402
from control import state_commit as sc  # noqa: E402
from lib import pii  # noqa: E402

NOW = "2026-10-12T10:15:00Z"
UTC = ge.UTC


class KeyTest(unittest.TestCase):
    def test_a_clean_scope_keeps_its_key(self):
        for rid, scope, key in (("g03", "dryrun:noop", "g03/dryrun:noop"), ("g02", "dryrun-test-1", "g02/dryrun-test-1"),
                                ("g04", "all-at-cap", "g04/all-at-cap"), ("g01", "a b", "g01/a-b")):
            with self.subTest(scope=scope):
                self.assertEqual(ge.trigger_key(rid, scope), key)

    def test_a_pii_shaped_scope_is_hashed(self):
        for cid in (s.CAMPAIGN, s.CAMPAIGN19, "555-123-4567", "123-45-6789"):
            with self.subTest(cid=cid):
                key = ge.trigger_key("g02", cid)
                self.assertRegex(key, r"^g02/id-[0-9a-f]{16}\Z")
                self.assertEqual(pii.scan(key), [])
                self.assertEqual(key, ge.trigger_key("g02", cid), "stable from run to run")
                self.assertNotIn(cid, key)
        self.assertNotEqual(ge.trigger_key("g02", s.CAMPAIGN), ge.trigger_key("g02", s.CAMPAIGN19))


class EvaluateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pii-ids-eval-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.replay = os.path.join(self.tmp, "replayed-ledger")
        shutil.copytree(gs.FIXTURE, self.replay)
        with open(os.path.join(self.replay, "readings.md"), "a", encoding="utf-8") as f:
            f.write(gs.reading("2026-10-12T10:07:00Z", spend=61.0, campaign=s.CAMPAIGN) + "\n")
        self.log = os.path.join(self.tmp, "lower.jsonl")
        self.lower = gs.stub_lower(self.tmp)

    def evaluate(self, state=None):
        from unittest import mock
        with mock.patch.dict(os.environ, {"STUB_LOWER_LOG": self.log}):
            return ge.evaluate(mode="dry-run", clock=ge.parse_time(NOW), replay=self.replay, root=gs.ROOT, zone=UTC,
                               state=state or {}, schedule="15min", lower=self.lower)

    def test_g02_and_g03_trip_with_clean_keys_and_reasons(self):
        res = self.evaluate()
        trips = dict((t["id"], t) for t in res["trips"])
        self.assertIn("g02", trips)
        self.assertIn("g03", trips)
        g02 = trips["g02"]
        self.assertEqual(g02["scope"], s.CAMPAIGN, "the page names the campaign")
        self.assertRegex(g02["key"], r"^g02/id-[0-9a-f]{16}\Z")
        self.assertEqual(res["errors"], [])
        # The check step's lower.py calls: each reason passes lower.py's rule with the target skipped.
        for t in (g02, trips["g03"]):
            for rec in t["lower"]:
                self.assertEqual(lower_clean(rec["reason"], rec["target"]), rec["reason"])
        # The edge state: every key passes the scan state.json gets on every write.
        text = sc.state_json_update(json.dumps(dict(sc.DEFAULT_STATE)), hb.guardrail_state_fn("dry-run", res["changes"]))
        self.assertIn(g02["key"], text)
        self.assertNotIn(s.CAMPAIGN, text)
        self.assertEqual(pii.scan(json.dumps(res["state"])), [])
        # The next run holds the trigger: no second trip, no second lower.py call.
        calls = len(gs.lower_calls(self.log))
        again = self.evaluate(state=res["state"])
        self.assertEqual([t["id"] for t in again["trips"]], [])
        self.assertEqual(len(gs.lower_calls(self.log)), calls)

    def test_the_trip_pages_open_with_the_campaign(self):
        res = self.evaluate()
        routes = [{"method": "POST", "path": "repos/%s/issues" % FakeGh.SLUG,
                   "responses": [{"status": 201, "body": {"number": 900 + i}} for i in range(10)]}]
        for trip in res["trips"]:
            if trip["id"] not in ("g02", "g03"):
                continue
            title_item, lines = ge.page_item(trip, "live")
            ids = ge.page_ids(trip)
            self.assertIn(s.CAMPAIGN, ids)
            body = "\n".join(lines)
            self.assertIn("`%s`" % s.CAMPAIGN, body)
            with FakeGh(routes, {}) as fake, fake.patched():
                with self.assertRaises(github.Refused):
                    github.create_issue("page: %s 2026-10-12" % title_item, body, labels=["page"])
                github.create_issue("page: %s 2026-10-12" % title_item, body, labels=["page"], ids=ids)
                posts = [c for c in fake.calls() if c["method"] == "POST"]
            self.assertEqual(len(posts), 1, trip["id"])

    def test_page_ids_are_the_validated_campaigns_only(self):
        trip = {"targets": [["dryrun:noop", s.CAMPAIGN], ["dryrun:noop", "a b"], ["x"]],
                "lower": [{"lane": "dryrun:noop", "target": s.CAMPAIGN19}, "junk"]}
        self.assertEqual(ge.page_ids(trip), sorted([s.CAMPAIGN, s.CAMPAIGN19]))


def lower_clean(reason, target):
    from control import lower
    return lower.clean_reason(reason, target)


class HeartbeatTest(Base):
    """heartbeat.py check and apply against the fake gh, a stub lower.py, as the hourly run."""

    def setUp(self):
        Base.setUp(self)
        with open(os.path.join(self.replay, "readings.md"), "a", encoding="utf-8") as f:
            f.write(gs.reading("2026-10-12T10:07:00Z", spend=61.0, campaign=s.CAMPAIGN) + "\n")

    def test_pages_open_and_the_edge_is_stored(self):
        plan, files, calls = self.run_hb()
        self.assertEqual(plan["errors"], [], plan["errors"])
        titles = self.pages(calls)
        self.assertIn("page: guardrail g02 %s (dry run) 2026-10-12" % s.CAMPAIGN, titles)
        self.assertIn("page: guardrail g03 dryrun:noop (dry run) 2026-10-12", titles)
        bodies = dict((c["body"]["title"], c["body"]["body"]) for c in calls
                      if c["method"] == "POST" and c["path"] == hs.R + "/issues")
        g02 = bodies["page: guardrail g02 %s (dry run) 2026-10-12" % s.CAMPAIGN]
        self.assertIn("`lower.py` paused `%s` on `dryrun:noop`" % s.CAMPAIGN, g02)
        key = [t["key"] for t in plan["guardrails"]["trips"] if t["id"] == "g02"][0]
        self.assertIn("<!-- heartbeat guardrail-%s 2026-10-12 -->" % key.replace("/", "-"), g02)
        self.assertNotIn("guardrail-g02-%s" % s.CAMPAIGN, g02)
        self.assertIn("`%s`" % s.CAMPAIGN, bodies["page: guardrail g03 dryrun:noop (dry run) 2026-10-12"])
        # apply stored both triggers; state.json never holds the campaign id.
        self.assertIn(key, self.gstate(files))
        self.assertIn("g03/dryrun:noop", self.gstate(files))
        self.assertNotIn(s.CAMPAIGN, files[STATE]["content"])
        # The next run holds: no page, no second lower.py call for the campaign.
        before = len(gs.lower_calls(self.log))
        plan, files, calls = self.run_hb(now="2026-10-12T11:15:00Z", files=files)
        self.assertEqual(self.pages(calls), [])
        self.assertEqual(len(gs.lower_calls(self.log)), before)

    def test_the_summary_page_carries_the_ids_of_what_it_lists(self):
        cfg = hb.Config(now=hb.parse_ts(NOW), env=self.env())
        # Sorted by priority, then key: the campaign's item comes last, past the cap, into the summary.
        items = [hb._item("a%d" % i, "other %d" % i, "2026-10-12", 1, ["x"]) for i in range(hb.MAX_PAGES)]
        items.append(hb._item("guardrail-g02-x", "guardrail g02 %s" % s.CAMPAIGN, "2026-10-12", 1, ["x"],
                              ids=[s.CAMPAIGN]))
        to_create, _dups, _deferred = hb.plan_pages(cfg, items, set())
        summary = [it for it in to_create if it["key"] == "summary"][0]
        self.assertEqual(summary["ids"], [s.CAMPAIGN])
        self.assertIn("- page: guardrail g02 %s 2026-10-12" % s.CAMPAIGN, summary["lines"])
        self.assertNotIn("ids", hb._item("k", "t", "2026-10-12", 1, []), "no ids, no key: the item is as before")


if __name__ == "__main__":
    unittest.main()
