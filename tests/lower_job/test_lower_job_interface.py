"""The one lower-only interface (scripts/lanes/base.py): read_cap, pause and a conditional
lower(target, value, expected) on a lanes.base.Adapter subclass that declares CONDITIONAL_LOWER.
lower.py's view of an adapter calls those three and nothing else; the open form
Adapter.lower(call) is gone; the drill lane implements the protocol and performs nothing."""

import ast
import decimal
import os
import unittest

from tests.lower_job import support as s

from control import lower  # noqa: E402
from lanes import base, dryrun_noop  # noqa: E402


class ProtocolTest(unittest.TestCase):
    def test_the_base_adapter_never_lowers(self):
        a = base.Adapter(key="k")
        self.assertIs(base.Adapter.CONDITIONAL_LOWER, False)
        self.assertIs(base.Adapter.LOWER_KEY_REQUIRED, True)
        self.assertFalse(hasattr(base.Adapter, "LOWER"), "the open form's flag is gone")
        for call in (lambda: a.read_cap("t"), lambda: a.pause("t"), lambda: a.lower("t", 1, 2), lambda: a.lower({})):
            with self.assertRaises(base.Unsupported):
                call()

    def test_check_lower_adapter(self):
        self.assertEqual(base.check_lower_adapter(dryrun_noop.DryrunNoop, s.DRYRUN), [])
        self.assertEqual(base.check_lower_adapter(s.SpendAdapter, s.SPEND), [])
        self.assertTrue(base.check_lower_adapter(dryrun_noop.DryrunNoop, s.SPEND), "another lane")
        self.assertTrue(base.check_lower_adapter(object, s.DRYRUN))
        self.assertTrue(base.check_lower_adapter("lanes.dryrun_noop", s.DRYRUN))

        class NoFlag(s.SpendAdapter):
            CONDITIONAL_LOWER = False

        class Half(base.Adapter):
            LANE = s.SPEND
            CONDITIONAL_LOWER = True

            def pause(self, target):
                return {}

        self.assertIn("CONDITIONAL_LOWER", " ".join(base.check_lower_adapter(NoFlag, s.SPEND)))
        errors = " ".join(base.check_lower_adapter(Half, s.SPEND))
        self.assertIn("read_cap()", errors)
        self.assertIn("lower()", errors)
        self.assertNotIn("pause()", errors)

    def test_check_lower_result(self):
        self.assertEqual(base.check_lower_result({"performed": True, "would": "a\nb"}),
                         {"performed": True, "conflict": False, "would": "a b"})
        self.assertEqual(base.check_lower_result({"performed": False, "conflict": True}),
                         {"performed": False, "conflict": True, "would": ""})
        for raw in (None, [], "x", {"performed": "true"}, {"performed": 1}):
            self.assertIsNone(base.check_lower_result(raw)["performed"], raw)
        self.assertEqual(len(base.check_lower_result({"would": "x" * 999})["would"]), base.MAX_WOULD)

    def test_the_drill_lane_implements_it_and_performs_nothing(self):
        a = dryrun_noop.DryrunNoop(cap=decimal.Decimal("50"))
        self.assertIs(dryrun_noop.DryrunNoop.CONDITIONAL_LOWER, True)
        self.assertIs(dryrun_noop.DryrunNoop.LOWER_KEY_REQUIRED, False)
        self.assertEqual(a.read_cap("c"), decimal.Decimal("50"))
        self.assertEqual(a.pause("c"), {"performed": False, "would": "pause c"})
        self.assertEqual(a.lower("c", decimal.Decimal("40"), decimal.Decimal("50")),
                         {"performed": False, "would": "lower c from 50 to 40"})
        self.assertIsNone(dryrun_noop.DryrunNoop().read_cap("c"))
        # The ship side is unchanged: do() still makes a noop ref.
        self.assertEqual(a.do({"op": "create", "target": "x"})["status"], "done")

    def test_lower_py_resolves_adapters_through_the_protocol(self):
        self.assertEqual(lower.ADAPTERS, {s.DRYRUN: "lanes.dryrun_noop"})
        self.assertIs(lower.adapter_class(s.DRYRUN), dryrun_noop.DryrunNoop)
        self.assertIs(lower.NoopAdapter, dryrun_noop.DryrunNoop)
        inst = lower.adapter_for(s.DRYRUN, decimal.Decimal("7"))
        self.assertEqual(inst.read_cap("x"), decimal.Decimal("7"))
        with self.assertRaises(lower.LowerRefused):
            lower.adapter_class(s.SPEND)
        for bad in ("lanes.base", "lanes.registry", "os", "lanes.missing_module"):
            with self.subTest(ref=bad):
                lower.ADAPTERS["x:spend"] = bad
                try:
                    with self.assertRaises(lower.LowerRefused):
                        lower.adapter_class("x:spend")
                finally:
                    del lower.ADAPTERS["x:spend"]


class SourceTest(unittest.TestCase):
    """lower.py calls no other adapter method: no do(), undo(), resume or raise anywhere."""

    def test_lower_py_calls_only_the_protocol_on_an_adapter(self):
        with open(s.LOWER, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        calls = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                owner = node.func.value
                if isinstance(owner, ast.Attribute) and owner.attr == "_adapter":
                    calls.add(node.func.attr)
                calls.add("." + node.func.attr)
        self.assertEqual({c for c in calls if not c.startswith(".")}, set(base.LOWER_METHODS))
        for forbidden in (".do", ".undo", ".resume", ".raise_cap", ".set_cap", ".create", ".increase"):
            self.assertNotIn(forbidden, calls)

    def test_the_lower_only_view_exposes_pause_and_lower(self):
        public = sorted(n for n in vars(lower.LowerOnly) if not n.startswith("_"))
        self.assertEqual(public, ["lower", "pause"])

    def test_the_lane_modules_stay_offline(self):
        for name in ("base.py", "dryrun_noop.py"):
            with open(os.path.join(s.ROOT, "scripts", "lanes", name), encoding="utf-8") as f:
                tree = ast.parse(f.read())
            names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
            attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
            self.assertFalse((names | attrs) & {"environ", "getenv", "open", "urlopen", "socket"}, name)


if __name__ == "__main__":
    unittest.main()
