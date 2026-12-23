"""A lower never raises a cap or creates spend, property style: thousands of seeded (cap, new cap)
pairs through LowerOnly against a simulated vendor, with a racer that changes the cap between the
read and the write, and adapters that break the protocol one way each."""

import decimal
import random
import unittest

from tests.lower_job import support as s

from control import ladder, lower  # noqa: E402

D = decimal.Decimal
SEED = 20261019
N = 3000


def amount(rng):
    """A cap or a target: whole, two decimals, zero, or large."""
    pick = rng.random()
    if pick < 0.05:
        return D("0")
    if pick < 0.10:
        return D(rng.randint(10 ** 6, 10 ** 11))
    if pick < 0.55:
        return D(rng.randint(0, 5000))
    return D(rng.randint(0, 500000)) / 100


class Racers(object):
    """Someone else changes the cap between our read and our write."""

    @staticmethod
    def none(vendor, target):
        pass

    @staticmethod
    def lowered(vendor, target):
        cap = vendor.caps[target]
        vendor.caps[target] = (cap / 2).quantize(D("0.01"))

    @staticmethod
    def raised(vendor, target):
        vendor.caps[target] = vendor.caps[target] + 1000

    @staticmethod
    def to_zero(vendor, target):
        vendor.caps[target] = D("0")


RACERS = [Racers.none, Racers.lowered, Racers.raised, Racers.to_zero]


class NeverRaisesTest(unittest.TestCase):
    def check_one(self, cap, to, racer, cls=s.SpendAdapter):
        vendor = s.Vendor({"camp": cap})
        vendor.racer = racer
        adapter = s.adapter_class(vendor, cls)(key=s.KEY)
        before_write = {}

        def record(v, target, inner=racer):
            inner(v, target)
            before_write["cap"] = v.caps[target]
        vendor.racer = record
        try:
            res = lower.LowerOnly(adapter).lower("camp", to)
        except lower.LowerRefused as e:
            res = None
            why = str(e)
        after = vendor.caps["camp"]
        at_write = before_write.get("cap", cap)
        # The invariant: our call never leaves the cap above what it was just before our write,
        # nor above what we read, unless someone else raised it (then we left it as they set it).
        self.assertLessEqual(after, max(at_write, D("0")), (cap, to, racer.__name__))
        self.assertTrue(after <= cap or after == at_write, (cap, to, racer.__name__, after))
        names = [c[0] for c in vendor.log]
        self.assertTrue(set(names) <= {"read_cap", "lower", "pause"}, names)
        if not to < cap:
            self.assertIsNone(res, "a cap at or above the read cap is refused")
            self.assertIn("not below", why)
            self.assertEqual(names, ["read_cap"], "a refused lower writes nothing")
            return
        if res is None:
            # Refused: only a conflict (the cap moved), and the conditional write changed nothing.
            self.assertIn("changed between the read and the write", why)
            self.assertNotEqual(at_write, cap)
            self.assertEqual(after, at_write)
            self.assertNotIn("pause", names)
            return
        self.assertTrue(res["performed"])
        self.assertEqual(at_write, cap, "a write happens only while the cap is the one read")
        self.assertEqual(after, to)
        self.assertNotIn("camp", vendor.paused, "a write that held needs no pause")

    def test_never_raises_over_many_pairs_and_races(self):
        rng = random.Random(SEED)
        for i in range(N):
            cap, to = amount(rng), amount(rng)
            if rng.random() < 0.1:
                to = cap   # equal: keeping a cap is not a lower
            racer = RACERS[i % len(RACERS)]
            with self.subTest(i=i, cap=str(cap), to=str(to), racer=racer.__name__):
                self.check_one(cap, to, racer)

    def test_the_read_then_write_race(self):
        # COMPAT.md 144: 100 read, lowered to 50 elsewhere, then a plain write of 80 would raise it.
        vendor = s.Vendor({"camp": 100})
        vendor.racer = Racers.lowered
        adapter = s.adapter_class(vendor)(key=s.KEY)
        with self.assertRaises(lower.LowerRefused) as cm:
            lower.LowerOnly(adapter).lower("camp", D("80"))
        self.assertIn("changed between the read and the write", str(cm.exception))
        self.assertEqual(vendor.caps["camp"], D("50.00"))
        self.assertEqual([c[0] for c in vendor.log], ["read_cap", "lower"])

    def test_a_plain_write_adapter_never_reads_or_writes(self):
        class Plain(s.SpendAdapter):
            CONDITIONAL_LOWER = False

        vendor = s.Vendor({"camp": 100})
        with self.assertRaises(lower.LowerRefused) as cm:
            lower.LowerOnly(s.adapter_class(vendor, Plain)()).lower("camp", D("80"))
        self.assertIn("conditional", str(cm.exception))
        self.assertEqual(vendor.log, [])
        # A truthy value that is not True does not count either.
        class Truthy(s.SpendAdapter):
            CONDITIONAL_LOWER = "yes"
        with self.assertRaises(lower.LowerRefused):
            lower.LowerOnly(s.adapter_class(vendor, Truthy)()).lower("camp", D("80"))
        self.assertEqual(vendor.log, [])


class BrokenAdapterTest(unittest.TestCase):
    """Adapters that claim the protocol and break it: the read back pauses the target."""

    def run_lower(self, cls, cap=100, to="80"):
        vendor = s.Vendor({"camp": cap})
        res = lower.LowerOnly(s.adapter_class(vendor, cls)(key=s.KEY)).lower("camp", D(to))
        return vendor, res

    def test_a_write_that_did_not_hold_pauses(self):
        class NoHold(s.SpendAdapter):
            def lower(self, target, value, expected):
                self.vendor.log.append(("lower",))
                return {"performed": True, "would": "said so"}   # the cap stays 100

        vendor, res = self.run_lower(NoHold)
        self.assertIn("camp", vendor.paused)
        self.assertTrue(res["paused_after"])
        self.assertEqual(res["after"], "100")
        self.assertNotIn("doubt", res)

    def test_a_cap_raised_right_after_the_write_pauses(self):
        class Raised(s.SpendAdapter):
            def lower(self, target, value, expected):
                out = s.SpendAdapter.lower(self, target, value, expected)
                self.vendor.caps[target] = D("999")
                return out

        vendor, res = self.run_lower(Raised)
        self.assertIn("camp", vendor.paused)
        self.assertEqual(res["after"], "999")

    def test_an_exception_reads_back_and_pauses_when_the_cap_is_above(self):
        class Boom(s.SpendAdapter):
            def lower(self, target, value, expected):
                self.vendor.log.append(("lower",))
                raise RuntimeError("timeout")

        vendor, res = self.run_lower(Boom)
        self.assertIn("camp", vendor.paused)
        self.assertIn("raised RuntimeError", res["doubt"])
        self.assertEqual(lower.ledger_columns(dict(res, lane=s.SPEND, at="t", action_id="lower-x",
                                                   request_hash="h"))[7][:9], "in-doubt:")

    def test_an_exception_after_the_write_held_needs_no_pause(self):
        class LateBoom(s.SpendAdapter):
            def lower(self, target, value, expected):
                s.SpendAdapter.lower(self, target, value, expected)
                raise RuntimeError("lost response")

        vendor, res = self.run_lower(LateBoom)
        self.assertNotIn("camp", vendor.paused)
        self.assertEqual(vendor.caps["camp"], D("80"))
        self.assertEqual(res["after"], "80")
        self.assertIn("doubt", res)

    def test_a_malformed_result_is_read_back(self):
        for raw in (None, "done", {"performed": "yes"}, {"performed": 1}, {"conflict": True, "performed": True}):
            class Odd(s.SpendAdapter):
                def lower(self, target, value, expected, raw=raw):
                    self.vendor.log.append(("lower",))
                    return raw

            with self.subTest(raw=raw):
                vendor, res = self.run_lower(Odd)
                self.assertIn("camp", vendor.paused, "the cap still reads 100 above 80: paused")
                self.assertIn("doubt", res)

    def test_a_pause_that_fails_after_a_bad_write_is_in_doubt(self):
        class Stuck(s.SpendAdapter):
            def lower(self, target, value, expected):
                return {"performed": True}

            def pause(self, target):
                raise RuntimeError("down")

        vendor, res = self.run_lower(Stuck)
        self.assertIn("the pause after the write did not report done", res["doubt"])
        self.assertIn("was to be paused", res["would"])

    def test_an_unreadable_cap_or_an_error_on_read_refuses_before_any_write(self):
        class NoRead(s.SpendAdapter):
            def read_cap(self, target):
                raise RuntimeError("down")

        for cls, cap in ((NoRead, 100), (s.SpendAdapter, None)):
            vendor = s.Vendor({"camp": cap} if cap is not None else {})
            with self.subTest(cls=cls.__name__), self.assertRaises(lower.LowerRefused):
                lower.LowerOnly(s.adapter_class(vendor, cls)()).lower("camp", D("80"))
            self.assertNotIn("lower", [c[0] for c in vendor.log])
        for bad in ("-5", "NaN", "1e9", True, "lots"):
            class BadCap(s.SpendAdapter):
                def read_cap(self, target, bad=bad):
                    return bad
            vendor = s.Vendor({"camp": 100})
            with self.subTest(cap=bad), self.assertRaises(lower.LowerRefused):
                lower.LowerOnly(s.adapter_class(vendor, BadCap)()).lower("camp", D("80"))
            self.assertEqual(vendor.caps["camp"], D("100"))

    def test_pause_is_the_only_other_call_and_never_reads(self):
        vendor = s.Vendor({"camp": 100})
        res = lower.LowerOnly(s.adapter_class(vendor)()).pause("camp")
        self.assertEqual(vendor.log, [("pause", "camp")])
        self.assertTrue(res["performed"])
        class Boom(s.SpendAdapter):
            def pause(self, target):
                raise RuntimeError("down")
        res = lower.LowerOnly(s.adapter_class(vendor, Boom)()).pause("camp")
        self.assertFalse(res["performed"])
        self.assertIn("raised RuntimeError", res["doubt"])

    def test_lower_action_records_never_carry_vendor_text(self):
        class Chatty(s.SpendAdapter):
            def lower(self, target, value, expected):
                out = s.SpendAdapter.lower(self, target, value, expected)
                out.update(vendor_reply="token=abc " * 50, would="line one\nline two " + "x" * 400)
                return out

        vendor = s.Vendor({"camp": 100})
        trust = ladder.parse_trust(s.layout("trust.yaml"))
        rec = lower.lower_action(s.SPEND, "camp", "lower", "80", reason="guardrail g03: drill", trust=trust,
                                 adapter=s.adapter_class(vendor, Chatty)(key=s.KEY), at="2026-10-19T10:00:00Z")
        self.assertNotIn("vendor_reply", rec)
        self.assertNotIn("\n", rec["would"])
        self.assertLessEqual(len(rec["would"]), 200)
        self.assertNotIn(s.KEY, repr(rec))


if __name__ == "__main__":
    unittest.main()
