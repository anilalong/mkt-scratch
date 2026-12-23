"""undo-dryrun-noop.yml end to end through the local Actions runner, the fake gh and the fake
control-state: an owner undo after a real ship, the takedown path, and every refusal of
scripts/control/undo.py. No network.
"""

import os
import shutil
import tempfile
import unittest

from tests.lanes.support import (AGENT, APP_TOKEN, BOT, ENABLED, LANE, LEDGER, ON, OWNER, FakeGh, LaneRunner, Origin,
                                 call, control_state, control_state_writes, kill_yaml, ledger_rows, ledger_text,
                                 page_routes, pages, pr_files, result_of, sha256, ship_routes)

from lanes import base  # noqa: E402


def ref_of(call_obj):
    return "noop-" + sha256(base.canonical(call_obj))[:16]


class UndoFlowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="mkt-lane-undo-")
        cls.origin = Origin(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.case = tempfile.mkdtemp(prefix="case-", dir=self.tmp)

    def shipped(self, **action_over):
        """A merged action and the ledger rows of its ship (started, shipped), written by hand."""
        bid = self.origin.next_brief()
        files = pr_files(bid, **action_over)
        merge, head, _base = self.origin.merge(files)
        raw = files["actions/%s.json" % bid]
        cols = ["2026-10-20T08:00:00Z", bid, LANE, AGENT, "12", merge, sha256(raw)]
        ref = ref_of(action_over.get("call_obj") or call())
        rows = [cols + ["started", ""], cols + ["shipped", ref]]
        return bid, merge, head, rows, ref

    def undo(self, bid, rows=(), reason="owner", actor=OWNER, state=None, kill=None, variables=None,
             ref="refs/heads/main", extra_routes=()):
        cs = control_state(kill=kill, state=state, ledger=ledger_text(rows))
        with FakeGh(page_routes() + list(extra_routes), cs) as fake:
            run = LaneRunner(self.case, self.origin.bare, fake, variables if variables is not None else ON,
                             actor=actor).undo(bid, reason, ref=ref)
            out = {"result": run.jobs["undo"]["result"], "rows": ledger_rows(fake.file(LEDGER)),
                   "pages": pages(fake), "writes": control_state_writes(fake), "calls": fake.calls(),
                   "out": result_of(run, "undo", "undo"), "text": run.text()}
        return out

    def test_ship_then_owner_undo(self):
        bid = self.origin.next_brief()
        merge, head, base_sha = self.origin.merge(pr_files(bid))
        with FakeGh(ship_routes(merge, head), control_state()) as fake:
            LaneRunner(self.case, self.origin.bare, fake, ON).ship(merge, base_sha)
            ledger = fake.file(LEDGER)
        rows = [r for r in ledger_rows(ledger)]
        self.assertEqual([r[7] for r in rows], ["started", "shipped"])
        o = self.undo(bid, rows)
        self.assertEqual(o["result"], "success", o["text"])
        self.assertEqual([r[7] for r in o["rows"]], ["started", "shipped", "undo-started: owner", "undone: owner"])
        last = o["rows"][-1]
        self.assertEqual(last[1:7], rows[1][1:7])
        self.assertEqual(last[8], ref_of(call()))
        self.assertEqual(o["out"]["record"], {"would": "revert", "ref": ref_of(call()), "key_present": True,
                                              "network": False})
        self.assertEqual({w["token"] for w in o["writes"]}, {APP_TOKEN})
        self.assertTrue(all(w["body"]["message"].startswith("undo-dryrun-noop: ") for w in o["writes"]))
        self.assertEqual(o["pages"], [])
        # A second dispatch finds it undone: nothing written.
        again = self.undo(bid, o["rows"])
        self.assertEqual(again["result"], "success", again["text"])
        self.assertEqual(again["out"]["decision"], "skipped")
        self.assertEqual(again["writes"], [])

    def test_only_the_owner_may_dispatch_an_owner_undo(self):
        bid, _merge, _head, rows, _ref = self.shipped()
        for actor in (BOT, "github-actions[bot]", ""):
            with self.subTest(actor=actor):
                o = self.undo(bid, rows, actor=actor)
                self.assertEqual(o["result"], "failure")
                self.assertEqual((o["out"]["decision"], o["out"]["rule"]), ("refused", "not-owner"))
                self.assertEqual(o["writes"], [])
                # A refused dispatch by anyone but you pages you.
                self.assertEqual(len(o["pages"]), 1)
                self.assertIn("refused (not-owner)", o["pages"][0]["body"]["title"])
        variables = dict(ON)
        del variables["MKT_OWNER_LOGIN"]
        o = self.undo(bid, rows, variables=variables)
        self.assertEqual(o["out"]["rule"], "not-owner")

    def test_the_takedown_path(self):
        bid, _merge, _head, rows, ref = self.shipped()
        state = {"takedowns": [{"action_id": bid, "reason": "unapproved claim", "at": "2026-10-20T09:00:00Z"}]}
        o = self.undo(bid, rows, reason="takedown", actor="mkt-control[bot]", state=state)
        self.assertEqual(o["result"], "success", o["text"])
        self.assertEqual([r[7] for r in o["rows"]][-2:], ["undo-started: takedown", "undone: takedown"])
        self.assertEqual(o["rows"][-1][8], ref)
        # takedown_dispatch.py sends the action id only: the default reason, by the App, with the
        # row, runs as a takedown.
        o = self.undo(bid, rows, actor="mkt-control[bot]", state=state)
        self.assertEqual(o["result"], "success", o["text"])
        self.assertEqual([r[7] for r in o["rows"]][-1], "undone: takedown")
        # A row for another lane is no authority here.
        other = {"takedowns": [dict(state["takedowns"][0], lane="reddit:wl")]}
        o = self.undo(bid, rows, actor="mkt-control[bot]", state=other)
        self.assertEqual(o["out"]["rule"], "not-owner")
        # Without a takedown row: refused and paged.
        o = self.undo(bid, rows, reason="takedown", actor="mkt-control[bot]")
        self.assertEqual((o["out"]["decision"], o["out"]["rule"]), ("refused", "no-takedown"))
        self.assertEqual(len(o["pages"]), 1)
        self.assertIn("page: undo %s refused (no-takedown)" % bid, o["pages"][0]["body"]["title"])
        # Refused before the ledger was read: no line, the page is the record.
        self.assertEqual([r[7] for r in o["rows"]], ["started", "shipped"])
        self.assertEqual(o["writes"], [])

    def test_kill_freeze_and_pause_do_not_stop_an_undo(self):
        bid, _merge, _head, rows, _ref = self.shipped()
        state = {"pause_72h": True, "freezes": [{"scope": "lane", "target": LANE, "control": "compliance_policy_reviewer",
                                                 "reason": "drill"}]}
        o = self.undo(bid, rows, state=state, kill=kill_yaml({"scope": "all"}))
        self.assertEqual(o["result"], "success", o["text"])
        self.assertEqual([r[7] for r in o["rows"]][-1], "undone: owner")

    def test_refusals(self):
        bid, merge, _head, rows, _ref = self.shipped()
        open_undo = rows + [rows[1][:7] + ["undo-started: owner", ""]]
        other_hash = [r[:6] + ["0" * 64] + r[7:] for r in rows]
        other_lane = [r[:2] + ["dryrun:other"] + r[3:] for r in rows]
        for rule, kw in (("invalid-id", {"bid": "B-2026w43-1x"}),
                         ("not-shipped", {"rows": rows[:1]}),
                         ("not-shipped", {"rows": other_lane}),
                         ("in-doubt", {"rows": open_undo}),
                         ("hash-mismatch", {"rows": other_hash}),
                         ("action-file-missing", {"rows": [r[:5] + ["f" * 40] + r[6:] for r in rows]})):
            with self.subTest(rule=rule, case=sorted(kw)):
                o = self.undo(kw.get("bid", bid), kw.get("rows", rows))
                self.assertEqual(o["result"], "failure", o["text"])
                self.assertEqual((o["out"]["decision"], o["out"]["rule"]), ("refused", rule))
                self.assertIsNone(o["out"]["record"])
                self.assertNotIn("undo-started: owner", [r[7] for r in o["rows"]][len(kw.get("rows", rows)):])

    def test_a_failed_revert_is_written_and_paged(self):
        bid, _merge, _head, rows, _ref = self.shipped(undo={"simulate": "fail"})
        o = self.undo(bid, rows)
        self.assertEqual(o["result"], "failure")
        self.assertEqual([r[7] for r in o["rows"]][-2:], ["undo-started: owner", "undo-failed: simulated-failure"])
        self.assertEqual(len(o["pages"]), 1)
        self.assertIn("undo failed", o["pages"][0]["body"]["title"])

    def test_a_shut_lane_runs_no_undo(self):
        bid, _merge, _head, rows, _ref = self.shipped()
        o = self.undo(bid, rows, variables={"MKT_CONTROL_ENABLED": "true", "MKT_OWNER_LOGIN": OWNER})
        self.assertEqual(o["result"], "skipped")
        self.assertEqual(o["calls"], [])
        o = self.undo(bid, rows, variables=dict(ON, **{ENABLED: "True"}))
        self.assertEqual((o["out"]["decision"], o["out"]["rule"]), ("refused", "lane-off"))
        self.assertEqual(o["writes"], [])

    def test_a_dispatch_from_another_branch_gets_no_secret(self):
        bid, _merge, _head, rows, _ref = self.shipped()
        o = self.undo(bid, rows, ref="refs/heads/claude/make/2026-10-20/x")
        self.assertEqual(o["result"], "failure")
        self.assertIn("does not allow refs/heads/claude/make/2026-10-20/x", o["text"])
        self.assertEqual(o["calls"], [])

    def test_the_action_id_input_is_data(self):
        bid, _merge, _head, rows, _ref = self.shipped()
        pwned = "%s/pwned" % self.case
        o = self.undo("$(touch %s)" % pwned, rows)
        self.assertEqual((o["out"]["decision"], o["out"]["rule"]), ("refused", "invalid-id"))
        self.assertFalse(os.path.exists(pwned))


if __name__ == "__main__":
    unittest.main()
