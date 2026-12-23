"""The lane core: the action file parser and the result check (scripts/lanes/base.py), the
dry-run adapter (scripts/lanes/dryrun_noop.py) and the registry (scripts/lanes/registry.py,
policy/lanes.yaml)."""

import ast
import contextlib
import glob
import io
import json
import os
import re
import unittest

from tests.lanes.support import AGENT, LANE, ROOT, action_bytes, call
from tests.repo_state import IN_PRODUCT, seed_read

from lanes import base, dryrun_noop, registry  # noqa: E402
from lib import miniyaml  # noqa: E402

BID = "B-2026w43-01"
PATH = "actions/%s.json" % BID


class ParseActionTest(unittest.TestCase):
    def test_a_valid_file(self):
        action, errors = base.parse_action(action_bytes(BID, undo={"simulate": "ok"}), PATH)
        self.assertEqual(errors, [])
        self.assertEqual(action, {"lane": LANE, "brief_id": BID, "agent": AGENT, "call": call(),
                                  "undo": {"simulate": "ok"}})

    def test_shape_errors_name_fields_never_values(self):
        secret = "do-not-echo-this-value"
        cases = {
            "not json": b"{oops",
            "not an object": b"[1, 2]",
            "not utf-8": b"\xff\xfe{}",
            "duplicate key": ('{"lane": "dryrun:noop", "lane": "%s", "brief_id": "%s", "agent": "x", "call": {}}'
                              % (secret, BID)).encode(),
            "nan": ('{"lane": "dryrun:noop", "brief_id": "%s", "agent": "a", "call": {"n": NaN}}' % BID).encode(),
            "missing call": json.dumps({"lane": LANE, "brief_id": BID, "agent": AGENT}).encode(),
            "extra key": json.dumps({"lane": LANE, "brief_id": BID, "agent": AGENT, "call": {}, secret: 1}).encode(),
            "bad lane": json.dumps({"lane": secret, "brief_id": BID, "agent": AGENT, "call": {}}).encode(),
            "bad brief": json.dumps({"lane": LANE, "brief_id": secret, "agent": AGENT, "call": {}}).encode(),
            "bad agent": json.dumps({"lane": LANE, "brief_id": BID, "agent": "Not An Id", "call": {}}).encode(),
            "call not an object": json.dumps({"lane": LANE, "brief_id": BID, "agent": AGENT, "call": "x"}).encode(),
            "undo not an object": json.dumps({"lane": LANE, "brief_id": BID, "agent": AGENT, "call": {},
                                              "undo": [1]}).encode(),
            "too large": b" " * (base.MAX_ACTION_BYTES + 1),
        }
        for name, raw in cases.items():
            with self.subTest(case=name):
                action, errors = base.parse_action(raw, PATH)
                self.assertIsNone(action)
                self.assertTrue(errors)
                self.assertNotIn(secret, " ".join(errors))

    def test_the_file_name_is_the_brief_id(self):
        action, errors = base.parse_action(action_bytes(BID), "actions/B-2026w43-02.json")
        self.assertIsNone(action)
        self.assertIn("the file name is not actions/<brief_id>.json for its brief_id", errors)
        self.assertEqual(base.parse_action(action_bytes(BID))[1], [])

    def test_lane_ids(self):
        for good in ("dryrun:noop", "reddit:wl", "meta-ads-api:spend", "customer-io:wl"):
            self.assertTrue(base.LANE_ID_RE.match(good), good)
        for bad in ("dryrun", "Dryrun:noop", "a:b:c", "a-:b", "-a:b", "a--b:c", "a:b\n", "a_b:c", ""):
            self.assertFalse(base.LANE_ID_RE.match(bad), bad)


class CheckResultTest(unittest.TestCase):
    def test_a_done_result(self):
        r, errors = base.check_result({"status": "done", "ref": "noop-0123456789abcdef", "record": {"a": 1}})
        self.assertEqual((r, errors), ({"status": "done", "ref": "noop-0123456789abcdef", "code": "", "record": {"a": 1}},
                                       []))

    def test_a_broken_done_result_counts_as_unknown(self):
        for bad in ({"status": "done", "ref": "has space"}, {"status": "done", "record": "text"},
                    {"status": "done", "record": {"x": "y" * 5000}}, {"status": "done", "code": "Bad Code"}):
            with self.subTest(result=bad):
                r, errors = base.check_result(bad)
                self.assertEqual(r["status"], "unknown")
                self.assertTrue(errors)

    def test_no_object_and_unknown_status(self):
        self.assertEqual(base.check_result(None)[0]["status"], "unknown")
        self.assertEqual(base.check_result({"status": "maybe"})[0]["status"], "unknown")
        self.assertEqual(base.check_result({"status": "failed"})[0]["code"], "no-code")

    def test_the_base_adapter_has_no_undo_and_no_lower(self):
        a = base.Adapter()
        with self.assertRaises(base.Unsupported):
            a.undo({})
        with self.assertRaises(base.Unsupported):
            a.lower({})
        self.assertFalse(a.has_key)
        self.assertTrue(base.Adapter(key="k").has_key)
        self.assertFalse(base.Adapter(key="").has_key)


class DryrunNoopTest(unittest.TestCase):
    def setUp(self):
        self.a = dryrun_noop.DryrunNoop(key=None)

    def test_validate(self):
        self.assertEqual(self.a.validate(call()), [])
        self.assertEqual(self.a.validate({"op": "delete", "target": "x"}), [])
        for bad in ([], {"op": "explode", "target": "x"}, {"op": "create"}, {"op": "create", "target": "Has Space"},
                    call(payload=[]), call(payload={"Bad Name": "x"}), call(payload={"a": "x" * 501}),
                    call(payload={"a": {"nested": 1}}), call(payload={"f%d" % i: 1 for i in range(21)}),
                    call(simulate="maybe"), dict(call(), extra=1)):
            with self.subTest(call=str(bad)[:60]):
                self.assertTrue(self.a.validate(bad))

    def test_validate_undo(self):
        self.assertEqual(self.a.validate_undo(None), [])
        self.assertEqual(self.a.validate_undo({"simulate": "fail"}), [])
        self.assertTrue(self.a.validate_undo({"simulate": "unknown"}))
        self.assertTrue(self.a.validate_undo({"other": 1}))
        self.assertTrue(self.a.validate_undo([]))

    def test_do_reports_what_it_would_do_and_sends_nothing(self):
        r, errors = base.check_result(self.a.do(call()))
        self.assertEqual(errors, [])
        self.assertEqual(r["status"], "done")
        self.assertEqual(r["ref"], "noop-" + base.sha256_hex(base.canonical(call()))[:16])
        self.assertEqual(r["record"], {"would": "create", "target": "hero-banner", "fields": ["headline"],
                                       "key_present": False, "network": False})
        self.assertEqual(self.a.do(call())["ref"], r["ref"], "the ref is stable for one call")
        self.assertTrue(dryrun_noop.DryrunNoop(key="k").do(call())["record"]["key_present"])
        self.assertEqual(self.a.do(call(simulate="fail"))["status"], "failed")
        self.assertEqual(self.a.do(call(simulate="unknown"))["status"], "unknown")

    def test_undo(self):
        ref = self.a.do(call())["ref"]
        self.assertEqual(self.a.undo({"ref": ref})["status"], "done")
        self.assertEqual(self.a.undo({"ref": ref, "undo": {"simulate": "fail"}})["status"], "failed")
        self.assertEqual(self.a.undo({"ref": "vendor-123"})["code"], "unknown-ref")
        self.assertEqual(self.a.undo({"ref": ""})["status"], "failed")

    def test_the_key_never_enters_a_record(self):
        a = dryrun_noop.DryrunNoop(key="lane-key-not-real")
        text = json.dumps([a.do(call()), a.undo({"ref": a.do(call())["ref"]})])
        self.assertNotIn("lane-key-not-real", text)


class AdapterSourceTest(unittest.TestCase):
    """Adapters read no environment and reach no host; the framework passes them the key."""

    def test_no_adapter_reads_the_environment_or_a_network_library(self):
        for path in sorted(glob.glob(os.path.join(ROOT, "scripts", "lanes", "*.py"))):
            with open(path, encoding="utf-8") as f:
                tree = ast.parse(f.read())
            name = os.path.basename(path)
            names = set()
            imports = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute):
                    names.add(node.attr)
                elif isinstance(node, ast.Name):
                    names.add(node.id)
                elif isinstance(node, ast.Import):
                    imports.update(a.name.split(".")[0] for a in node.names)
                elif isinstance(node, ast.ImportFrom):
                    imports.add((node.module or "").split(".")[0])
            with self.subTest(module=name):
                self.assertEqual(names & {"environ", "getenv", "putenv", "environb"}, set())
                self.assertEqual(imports & {"subprocess", "socket", "urllib", "http", "ssl", "requests", "ftplib",
                                            "smtplib"}, set())
                if name not in ("__init__.py", "registry.py"):
                    self.assertNotIn("os", imports)
                    self.assertNotIn("open", names)


class RegistryTest(unittest.TestCase):
    def test_the_repository_registry(self):
        lanes = registry.load()
        if IN_PRODUCT:   # a product adds lanes with scripts/new_lane.sh; the drill lane stays
            self.assertIn(LANE, [lane.id for lane in lanes])
        else:
            self.assertEqual([lane.id for lane in lanes], [LANE])
        lane = registry.get(LANE, lanes=lanes)
        want = {
            "id": "dryrun:noop", "slug": "dryrun-noop", "adapter": "lanes.dryrun_noop",
            "agents": AGENT, "channel": "dryrun", "undo": "yes", "environment": "lane-dryrun-noop",
            "key_variable": "MKT_LANE_DRYRUN_NOOP_KEY", "enabled_variable": "MKT_LANE_DRYRUN_NOOP_ENABLED",
            "t1_variable": "MKT_LANE_DRYRUN_NOOP_T1"}
        if IN_PRODUCT:   # the L2 drills add an agent to the drill lane with scripts/new_lane.sh
            self.assertIn(AGENT, lane.agents)
            self.assertEqual({k: v for k, v in lane.as_dict().items() if k != "agents"},
                             {k: v for k, v in want.items() if k != "agents"})
        else:
            self.assertEqual(lane.as_dict(), want)
        self.assertIs(lane.adapter_class(), dryrun_noop.DryrunNoop)
        self.assertEqual(registry.check_scopes(lane), [])
        self.assertEqual(lane.names["live_branch"], "live/dryrun-noop")
        self.assertEqual(lane.names["concurrency"], "ship-dryrun-noop")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(registry.main(["check"]), 0)
        self.assertEqual(out.getvalue(), "registry: %d lane(s) ok\n" % len(lanes))

    def test_names(self):
        n = registry.names("meta-ads-api:spend")
        self.assertEqual((n["slug"], n["environment"], n["key_variable"], n["enabled_variable"], n["ship_workflow"]),
                         ("meta-ads-api-spend", "lane-meta-ads-api-spend", "MKT_LANE_META_ADS_API_SPEND_KEY",
                          "MKT_LANE_META_ADS_API_SPEND_ENABLED", "ship-meta-ads-api-spend.yml"))
        with self.assertRaises(registry.RegistryError):
            registry.names("not a lane")

    def entry(self, **over):
        e = registry.parse(seed_read("policy/lanes.yaml"))[0].as_dict()   # the shipped drill lane
        e.update(over)
        return e

    def lane_entry(self, lane_id, **over):
        e = self.entry(id=lane_id, **{k: v for k, v in registry.names(lane_id).items() if k in registry.DERIVED})
        e.update(over)
        return e

    def test_parse_refuses(self):
        cases = {
            "derived name edited": [self.entry(environment="production")],
            "unknown key": [dict(self.entry(), extra="x")],
            "missing key": [{k: v for k, v in self.entry().items() if k != "undo"}],
            "control agent": [self.entry(agents="budget_controller")],
            "unknown agent": [self.entry(agents="nobody")],
            "no agent": [self.entry(agents="")],
            "agent twice": [self.entry(agents="%s,%s" % (AGENT, AGENT))],
            "bad channel": [self.entry(channel="Paid Social")],
            "bad undo": [self.entry(undo="maybe")],
            "adapter outside lanes": [self.entry(adapter="os.path")],
            "adapter is the registry": [self.entry(adapter="lanes.registry")],
            "same id twice": [self.entry(), self.entry()],
            "same slug twice": [self.lane_entry("dryrun:noop-x"), self.lane_entry("dryrun-noop:x")],
        }
        for name, entries in cases.items():
            with self.subTest(case=name):
                text = registry.HEADER + miniyaml.dumps({"lanes": entries})
                with self.assertRaises(registry.RegistryError):
                    registry.parse(text)
        with self.assertRaises(registry.RegistryError):
            registry.parse("lanes: []\nother: 1\n")
        self.assertEqual(registry.parse("lanes: []\n"), [])

    def test_adapter_checks(self):
        lane = registry.parse(registry.render([self.entry(id="dryrun:other", **{
            k: v for k, v in registry.names("dryrun:other").items() if k in registry.DERIVED})]))[0]
        with self.assertRaises(registry.RegistryError) as cm:
            lane.adapter_class()
        self.assertIn("serves the lane dryrun:noop", str(cm.exception))
        lane = registry.parse(registry.render([self.entry(adapter="lanes.no_such_module")]))[0]
        with self.assertRaises(registry.RegistryError):
            lane.adapter_class()

    def test_a_live_lane_needs_a_wl_or_spend_grant_for_each_agent(self):
        entry = dict(self.entry(id="reddit:wl", adapter="lanes.dryrun_noop"), **{
            k: v for k, v in registry.names("reddit:wl").items() if k in registry.DERIVED})
        lane = registry.parse(registry.render([entry]))[0]
        scopes = ("grants:\n  - agent: %s\n    lane: reddit:wl\n    scope: WL\n"
                  "  - agent: head_pmm\n    lane: reddit:wl\n    scope: R\n" % AGENT)
        self.assertEqual(registry.check_scopes(lane, scopes_text=scopes), [])
        lane2 = registry.parse(registry.render([dict(entry, agents="%s,head_pmm" % AGENT)]))[0]
        errors = registry.check_scopes(lane2, scopes_text=scopes)
        self.assertEqual(len(errors), 1)
        self.assertIn("head_pmm holds no WL or spend grant", errors[0])
        # The real policy/scopes.yaml holds no reddit:wl grant for this agent.
        self.assertTrue(registry.check_scopes(lane))
        # A dry-run lane never needs one.
        self.assertEqual(registry.check_scopes(registry.get(LANE), scopes_text="grants: []\n"), [])

    def test_render_round_trips(self):
        text = registry.render([self.entry()])
        self.assertEqual(text, seed_read("policy/lanes.yaml"))
        self.assertEqual([lane.as_dict() for lane in registry.parse(text)], [self.entry()])
        self.assertTrue(re.search(r"^lanes:\n  - id: dryrun:noop$", text, re.M))
        # This repository's registry renders back byte for byte too (the seed, in the template).
        with open(os.path.join(ROOT, "policy", "lanes.yaml"), encoding="utf-8") as f:
            self.assertEqual(registry.render([lane.as_dict() for lane in registry.load()]), f.read())


if __name__ == "__main__":
    unittest.main()
