"""lower.py: the Budget Controller's lower-only path. It pauses or lowers a cap strictly below
the current one, never raises, keeps, creates or resumes anything, and on dryrun:noop records
only (no network)."""

import decimal
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.control_lib.fakes import FakeGh
from tests.t1_freeze import support as s

from control import ladder, lower  # noqa: E402

SCRIPT = os.path.join(s.ROOT, "scripts", "control", "lower.py")
AT = "2026-10-20T09:00:00Z"


class Spy(object):
    """A vendor adapter that records every method called on it, including ones it should never get."""

    CONDITIONAL_LOWER = True

    def __init__(self, cap):
        self.cap = cap
        self.calls = []

    def read_cap(self, target):
        self.calls.append("read_cap")
        return self.cap

    def pause(self, target):
        self.calls.append("pause")
        return {"performed": True, "would": "pause %s" % target}

    def lower(self, target, value, expected):
        self.calls.append("lower")
        self.cap = str(value)
        return {"performed": True, "would": "lower %s to %s" % (target, value)}

    def __getattr__(self, name):
        def forbidden(*a, **k):
            self.calls.append(name)
            raise AssertionError("lower.py called %s on the adapter" % name)
        return forbidden


class LowerOnlyTest(unittest.TestCase):
    def setUp(self):
        self.trust = ladder.parse_trust(s.layout("trust.yaml"))

    def act(self, op="lower", to="40", current="50", lane=s.LANE, adapter=None, trust=None, target="campaign-1",
            reason="forced trip drill"):
        return lower.lower_action(lane, target, op, to if op == "lower" else None, current, reason,
                                  trust if trust is not None else self.trust, at=AT, adapter=adapter)

    def test_noop_lower_records_without_performing(self):
        rec = self.act()
        self.assertEqual((rec["op"], rec["from"], rec["to"], rec["performed"]), ("lower", "50", "40", False))
        self.assertEqual(rec["would"], "lower campaign-1 from 50 to 40")
        self.assertEqual(rec["agent"], "budget_controller")
        self.assertRegex(rec["action_id"], r"^lower-[0-9a-f]{12}$")

    def test_noop_pause(self):
        rec = self.act(op="pause", current=None)
        self.assertEqual((rec["op"], rec["performed"], rec["would"]), ("pause", False, "pause campaign-1"))

    def test_never_raises_or_keeps_a_cap(self):
        for to, current in (("60", "50"), ("50", "50"), ("50.01", "50"), ("1000000", "0")):
            with self.subTest(to=to, current=current):
                spy = Spy(current)
                with self.assertRaises(lower.LowerRefused) as cm:
                    self.act(to=to, current=current, adapter=spy)
                self.assertIn("not below", str(cm.exception))
                self.assertEqual(spy.calls, ["read_cap"], "only the read ran; no write reached the adapter")

    def test_an_unreadable_cap_refuses(self):
        spy = Spy(None)
        with self.assertRaises(lower.LowerRefused):
            self.act(adapter=spy)
        self.assertEqual(spy.calls, ["read_cap"])
        with self.assertRaises(lower.LowerRefused):
            self.act(current=None)

    def test_the_adapter_only_ever_gets_read_cap_pause_and_lower(self):
        spy = Spy("50")
        self.act(adapter=spy)
        self.act(op="pause", adapter=spy)
        self.assertEqual(spy.calls, ["read_cap", "lower", "read_cap", "pause"])
        self.assertFalse(hasattr(lower.LowerOnly(spy), "raise_cap"))
        for name in ("raise_cap", "resume", "create", "set_cap", "delete"):
            self.assertNotIn(name, vars(lower.LowerOnly))

    def test_a_cap_changed_between_the_read_and_the_write_is_never_raised(self):
        # Regression (F12): the cap drops from 100 to 50 between read_cap and lower. A plain
        # absolute write of 80 would raise it; the conditional write changes nothing.
        class Vendor(object):
            CONDITIONAL_LOWER = True

            def __init__(self):
                self.cap = decimal.Decimal("100")
                self.calls = []

            def read_cap(self, target):
                self.calls.append("read_cap")
                cap = self.cap
                self.cap = decimal.Decimal("50")   # someone lowers it right after this read
                return str(cap)

            def lower(self, target, value, expected):
                self.calls.append("lower")
                if self.cap != expected:
                    return {"performed": False, "conflict": True}
                self.cap = value
                return {"performed": True, "would": "set %s to %s" % (target, value)}

            def pause(self, target):
                self.calls.append("pause")
                return {"performed": True}

        vendor = Vendor()
        with self.assertRaises(lower.LowerRefused) as cm:
            lower.LowerOnly(vendor).lower("camp-1", decimal.Decimal("80"))
        self.assertIn("changed between the read and the write", str(cm.exception))
        self.assertEqual(vendor.cap, decimal.Decimal("50"), "the cap was not raised")
        self.assertEqual(vendor.calls, ["read_cap", "lower"])

    def test_an_adapter_without_a_conditional_lower_is_refused(self):
        class Plain(object):
            def read_cap(self, target):
                raise AssertionError("never read: refused before")

            def lower(self, target, value):
                raise AssertionError("never written")

            def pause(self, target):
                return {"performed": True}

        with self.assertRaises(lower.LowerRefused) as cm:
            lower.LowerOnly(Plain()).lower("camp-1", decimal.Decimal("80"))
        self.assertIn("conditional", str(cm.exception))
        self.assertEqual(lower.LowerOnly(Plain()).pause("camp-1")["op"], "pause", "pause needs no read")

    def test_a_cap_above_the_new_value_after_the_write_pauses(self):
        class Raised(Spy):
            def lower(self, target, value, expected):
                self.calls.append("lower")
                self.cap = "90"   # raised again right after the write
                return {"performed": True, "would": "lower %s to %s" % (target, value)}

        spy = Raised("100")
        res = lower.LowerOnly(spy).lower("camp-1", decimal.Decimal("80"))
        self.assertEqual(spy.calls, ["read_cap", "lower", "read_cap", "pause"])
        self.assertTrue(res["paused_after"])
        self.assertEqual(res["after"], "90")
        self.assertIn("was paused", res["would"])
        ok = Spy("100")
        res = lower.LowerOnly(ok).lower("camp-1", decimal.Decimal("80"))
        self.assertNotIn("paused_after", res)
        self.assertEqual(ok.calls, ["read_cap", "lower", "read_cap"])

    def test_only_pause_and_lower_exist(self):
        for op in ("raise", "resume", "create", "set", "increase"):
            with self.subTest(op=op), self.assertRaises(lower.LowerRefused):
                lower.lower_action(s.LANE, "campaign-1", op, "40", "50", "x", self.trust, at=AT)

    def test_bad_amounts_targets_and_reasons(self):
        for to in ("-1", "1e3", "40.001", "forty", ""):
            with self.subTest(to=to), self.assertRaises(lower.LowerRefused):
                self.act(to=to)
        for target in ("../x", "a b", "", "x" * 65):
            with self.subTest(target=target), self.assertRaises(lower.LowerRefused):
                self.act(target=target)
        # The reason is a label kept only in --out: its text never refuses a lower or a pause
        # (review finding L1). Empty, too long or PII is recorded in a safe form instead.
        for reason, kept in (("", lower.NO_REASON), ("mail jane.doe@acme-corp.com now", lower.REASON_WITHHELD),
                             ("x" * 141, "x" * 140)):
            with self.subTest(reason=reason[:20]):
                rec = self.act(reason=reason)
                self.assertEqual(rec["reason"], kept)
                self.assertNotIn("jane.doe", json.dumps(rec))

    def test_only_lower_only_spend_lanes_and_the_drill_lane(self):
        grants = lower.gate_t1.load_grants()
        lanes = lower.spend_lanes(grants)
        self.assertIn("dryrun:noop", lanes)
        self.assertIn("meta-ads-api:spend", lanes)
        self.assertNotIn("reddit:wl", lanes)
        for lane in ("reddit:wl", "posthog:r", "nope:spend"):
            with self.subTest(lane=lane), self.assertRaises(lower.LowerRefused):
                self.act(lane=lane)
        # A real spend lane has no adapter in Phase 4: refused, nothing called.
        with self.assertRaises(lower.LowerRefused) as cm:
            self.act(lane="meta-ads-api:spend")
        self.assertIn("no adapter", str(cm.exception))

    def test_budget_controller_must_hold_lower_at_l3(self):
        text = s.layout("trust.yaml").replace(
            '  - id: budget_controller\n    level: L3\n    first_wake: ""\n    lanes: "block=L3, pause=L3, freeze=L3, lower=L3, demote=L3"',
            '  - id: budget_controller\n    level: L3\n    first_wake: ""\n    lanes: "block=L3, pause=L3, freeze=L3, demote=L3"')
        self.assertNotEqual(text, s.layout("trust.yaml"))
        with self.assertRaises(lower.LowerRefused):
            self.act(trust=ladder.parse_trust(text))

    def test_ledger_line(self):
        rec = self.act()
        cols = lower.ledger_columns(rec)
        self.assertEqual(cols[:7], [AT, rec["action_id"], s.LANE, "budget_controller", "-", "-", rec["request_hash"]])
        self.assertEqual(cols[7], "recorded (dryrun:noop): would lower campaign-1 from 50 to 40")
        self.assertEqual(cols[8], "-")
        self.assertNotIn("forced trip drill", " ".join(cols), "the reason stays out of the ledger")


class LowerCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lower-")
        self.trust = os.path.join(self.tmp, "trust.yaml")
        with open(self.trust, "w") as f:
            f.write(s.layout("trust.yaml"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def cli(self, *args, **env):
        return subprocess.run(["python3", SCRIPT, "run"] + list(args), env=s.clean_env(**env),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)

    def test_records_and_refuses(self):
        out = os.path.join(self.tmp, "rec.json")
        p = self.cli("--lane", "dryrun:noop", "--target", "campaign-1", "--to", "10", "--current", "25",
                     "--reason", "forced trip", "--trust", self.trust, "--out", out)
        self.assertEqual(p.returncode, 0, p.stderr)
        rec = json.loads(p.stdout)
        self.assertEqual((rec["op"], rec["performed"], rec["from"], rec["to"]), ("lower", False, "25", "10"))
        self.assertNotIn("reason", rec)
        with open(out) as f:
            self.assertEqual(json.load(f)["reason"], "forced trip")
        p = self.cli("--lane", "dryrun:noop", "--target", "campaign-1", "--to", "30", "--current", "25",
                     "--reason", "forced trip", "--trust", self.trust)
        self.assertEqual(p.returncode, 1)
        self.assertIn("not below", json.loads(p.stdout)["refused"])
        p = self.cli("--lane", "dryrun:noop", "--target", "c", "--pause", "--reason", "trip", "--trust", self.trust,
                     ROLE="control")
        self.assertEqual(p.returncode, 1, "a model job never runs the lower path")

    def test_ledger_line_on_control_state(self):
        files = {"control-state:control/ledger/actions.md": {"content": s.layout("ledger/actions.md"), "sha": "a0"}}
        with FakeGh([], files) as fake:
            p = self.cli("--lane", "dryrun:noop", "--target", "campaign-1", "--pause", "--reason", "forced trip",
                         "--trust", self.trust, "--ledger", **fake.vars())
            self.assertEqual(p.returncode, 0, p.stderr)
            text = fake.file("control-state:control/ledger/actions.md")
            line = [l for l in text.splitlines() if l.startswith("| 20")]
            self.assertEqual(len(line), 1)
            self.assertIn("| dryrun:noop | budget_controller | - | - |", line[0])
            self.assertIn("recorded (dryrun:noop): would pause campaign-1", line[0])
            self.assertTrue(fake.state()["commits"][0]["message"].startswith("heartbeat: "))


if __name__ == "__main__":
    unittest.main()
