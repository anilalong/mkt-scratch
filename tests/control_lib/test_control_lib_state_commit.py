"""scripts/control/state_commit.py: the text edits, update() with its sha precondition and
retries against a fake gh, and the CLI."""

import base64
import json
import os
import subprocess
import sys
import unittest

from tests.control_lib.fakes import FakeGh, contents_body

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from control import state_commit as sc  # noqa: E402
from lib import killswitch, miniyaml  # noqa: E402

LAYOUT = os.path.join(ROOT, "control-state-layout", "control")
R = "repos/acme/mkt"
CONTENTS = R + "/contents/"
SCRIPT = os.path.join(ROOT, "scripts", "control", "state_commit.py")


def layout(rel):
    with open(os.path.join(LAYOUT, rel), encoding="utf-8") as f:
        return f.read()


def put_text(call):
    return base64.b64decode(call["body"]["content"]).decode("utf-8")


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self.text = layout("ledger/controls.md")

    def test_appends_one_row_at_the_end(self):
        out = sc.ledger_append(self.text, ["2026-10-20T08:00:00Z", "12", "claims_fact_checker", "block", "",
                                           "C-7 not on the sheet"])
        self.assertTrue(out.startswith(self.text))
        self.assertTrue(out.endswith("| 2026-10-20T08:00:00Z | 12 | claims_fact_checker | block |  | C-7 not on the sheet |\n"))

    def test_same_row_twice_is_one_row(self):
        cols = ["2026-10-20T08:00:00Z", "12", "claims_fact_checker", "block", "", "x"]
        once = sc.ledger_append(self.text, cols)
        self.assertEqual(sc.ledger_append(once, cols), once)

    def test_cells_are_one_line_and_pipes_are_neutralized(self):
        out = sc.ledger_append(self.text, ["t", "1", "c", "e", "", "a | b\nc"])
        self.assertTrue(out.endswith("| t | 1 | c | e |  | a / b c |\n"))

    def test_refusals(self):
        with self.assertRaises(sc.Refused):
            sc.ledger_append(self.text, ["only", "three", "columns"])
        with self.assertRaises(sc.Refused):
            sc.ledger_append(self.text, ["t", "1", "c", "e", "", "mail jane.doe@acme-corp.com"])
        with self.assertRaises(sc.Refused):
            sc.ledger_append(self.text, ["t", "1", "c", "e", "", "x" * 301])
        with self.assertRaises(sc.Refused):
            sc.ledger_append("# no table here\n", ["a"])
        with self.assertRaises(sc.Refused):
            sc.ledger_append(self.text + "\nA paragraph after the table.\n", ["t", "1", "c", "e", "", "r"])

    def test_actions_ledger_has_nine_columns(self):
        out = sc.ledger_append(layout("ledger/actions.md"), [str(i) for i in range(9)])
        self.assertTrue(out.endswith("| 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 |\n"))


class TrustTest(unittest.TestCase):
    def setUp(self):
        self.text = layout("trust.yaml")

    def rows(self, text):
        return {a["id"]: a for a in miniyaml.loads(text)["agents"]}

    def test_sets_one_level_and_keeps_everything_else(self):
        out = sc.trust_set_level(self.text, "content_writer", "L1")
        before, after = self.rows(self.text), self.rows(out)
        self.assertEqual(after["content_writer"]["level"], "L1")
        for k in before:
            if k != "content_writer":
                self.assertEqual(before[k], after[k])
        self.assertEqual(len(out.splitlines()), len(self.text.splitlines()))
        self.assertTrue(out.startswith("# control/trust.yaml"))  # header comments kept

    def test_same_level_is_unchanged(self):
        self.assertEqual(sc.trust_set_level(self.text, "content_writer", "L0"), self.text)

    def test_only_if_current(self):
        one = sc.trust_set_level(self.text, "content_writer", "L1")
        self.assertEqual(self.rows(sc.trust_set_level(one, "content_writer", "L0", only_if_current="L1"))
                         ["content_writer"]["level"], "L0")
        with self.assertRaises(sc.Refused):
            sc.trust_set_level(self.text, "content_writer", "L0", only_if_current="L1")

    def test_refuses_unknown_agents_controls_and_levels(self):
        for agent, level in (("nobody", "L1"), ("budget_controller", "L2"), ("content_writer", "L4"),
                             ("CONTENT_WRITER", "L1")):
            with self.subTest(agent=agent, level=level):
                with self.assertRaises(sc.Refused):
                    sc.trust_set_level(self.text, agent, level)

    def test_refuses_a_file_without_the_row(self):
        text = "agents:\n  - id: cmo\n    level: L0\n"
        with self.assertRaises(sc.Refused):
            sc.trust_set_level(text, "content_writer", "L1")

    def test_level_on_the_dash_line(self):
        text = "agents:\n  - level: L0\n    id: content_writer\n  - level: L0\n    id: cmo\n"
        out = sc.trust_set_level(text, "content_writer", "L1")
        self.assertEqual(out, "agents:\n  - level: L1\n    id: content_writer\n  - level: L0\n    id: cmo\n")


class KillTest(unittest.TestCase):
    def setUp(self):
        self.text = layout("kill.yaml")

    def test_add_row_round_trips_through_the_hook_parser(self):
        out = sc.kill_add_row(self.text, "agent", "content_writer", "", "planted claim: C-12", "kill",
                              at="2026-10-20T08:00:00Z")
        rows = killswitch.parse(out)
        self.assertEqual(rows, [{"scope": "agent", "target": "content_writer", "agents": [],
                                 "reason": "planted claim: C-12"}])
        raw = miniyaml.loads(out)["rows"][0]
        self.assertEqual((raw["by"], raw["at"]), ("kill", "2026-10-20T08:00:00Z"))
        self.assertTrue(out.startswith("# control/kill.yaml"))
        self.assertTrue(killswitch.matches(rows[0], "content_writer", lambda a: None))

    def test_add_is_idempotent_and_appends(self):
        one = sc.kill_add_row(self.text, "all", "", "", "stop all", "owner", at="2026-10-20T08:00:00Z")
        self.assertEqual(sc.kill_add_row(one, "all", "", "", "again", "kill"), one)
        two = sc.kill_add_row(one, "lane", "email", "crm_email_push_specialist, head_lifecycle", "unsub spike",
                              "control-sweep", at="2026-10-20T09:00:00Z")
        rows = killswitch.parse(two)
        self.assertEqual([r["scope"] for r in rows], ["all", "lane"])
        self.assertEqual(rows[1]["agents"], ["crm_email_push_specialist", "head_lifecycle"])
        pod = sc.kill_add_row(two, "pod", "paid", "", "spend", "kill", at="2026-10-20T09:00:00Z")
        self.assertEqual(len(killswitch.parse(pod)), 3)

    def test_add_refusals(self):
        bad = [
            dict(scope="agent", target="nobody"),
            dict(scope="pod", target="marketing"),
            dict(scope="all", target="content_writer"),
            dict(scope="everything", target=""),
            dict(scope="agent", target="content_writer", agents="cmo"),
            dict(scope="lane", target="email", agents="ghost_agent"),
            dict(scope="lane", target="Email Lane"),
            dict(scope="agent", target="content_writer", reason=""),
            dict(scope="agent", target="content_writer", reason="call +1 415 555 0100 now"),
            dict(scope="agent", target="content_writer", reason="x" * 141),
            dict(scope="agent", target="content_writer", by="mallory"),
            dict(scope="agent", target="content_writer", at="yesterday"),
        ]
        for case in bad:
            args = dict(agents="", reason="r", by="kill", at="2026-10-20T08:00:00Z")
            args.update(case)
            with self.subTest(case=case):
                with self.assertRaises(sc.Refused):
                    sc.kill_add_row(self.text, args["scope"], args["target"], args["agents"], args["reason"],
                                    args["by"], at=args["at"])

    def test_add_refuses_a_broken_file(self):
        with self.assertRaises(sc.Refused):
            sc.kill_add_row("rows:\n  - scope: nope\n", "all", "", "", "r", "kill")

    def test_clear(self):
        t = sc.kill_add_row(self.text, "agent", "content_writer", "", "a", "kill", at="2026-10-20T08:00:00Z")
        t = sc.kill_add_row(t, "agent", "seo_strategist", "", "b", "kill", at="2026-10-20T08:00:00Z")
        one = sc.kill_clear_rows(t, "agent", "content_writer")
        self.assertEqual([r["target"] for r in killswitch.parse(one)], ["seo_strategist"])
        self.assertEqual(sc.kill_clear_rows(one, "agent", "content_writer"), one)
        empty = sc.kill_clear_rows(t, everything=True)
        self.assertEqual(killswitch.parse(empty), [])
        self.assertIn("rows: []", empty)
        self.assertTrue(empty.startswith("# control/kill.yaml"))
        with self.assertRaises(sc.Refused):
            sc.kill_clear_rows(t, "galaxy", "x")

    def test_empty_file_counts_as_no_rows(self):
        out = sc.kill_add_row("", "all", "", "", "r", "kill", at="2026-10-20T08:00:00Z")
        self.assertEqual(len(killswitch.parse(out)), 1)


class StateJsonTest(unittest.TestCase):
    def setUp(self):
        self.text = layout("state.json")

    def test_update_and_no_change(self):
        out = sc.state_json_update(self.text, lambda s: dict(s, pause_72h=True))
        self.assertTrue(json.loads(out)["pause_72h"])
        self.assertEqual(sc.state_json_update(self.text, lambda s: s), self.text)

        def mutate(s):
            s["runs"]["2026-10-20"] = {"make": 1}
        self.assertEqual(json.loads(sc.state_json_update(self.text, mutate))["runs"], {"2026-10-20": {"make": 1}})

    def test_refusals(self):
        for fn in (lambda s: dict(s, extra=1), lambda s: dict(s, pause_72h="yes"), lambda s: [],
                   lambda s: {k: v for k, v in s.items() if k != "runs"},
                   lambda s: dict(s, last_owner_action="owner@acme-corp.com")):
            with self.assertRaises(sc.Refused):
                sc.state_json_update(self.text, fn)
        with self.assertRaises(sc.Refused):
            sc.state_json_update("{not json", lambda s: s)

    def test_missing_file_starts_from_the_contract_default(self):
        out = json.loads(sc.state_json_update("", lambda s: s))
        self.assertEqual(out, {"freezes": [], "takedowns": [], "pause_72h": False, "last_owner_action": "", "runs": {}})


class MessageTest(unittest.TestCase):
    def test_message_must_start_with_a_workflow(self):
        for good in ("kill: kill add all", "control-sweep: trust content_writer L0", "owner: fix"):
            sc.check_message(good)
        for bad in ("fix things", "kill:no space", "Kill: x", "control-check : x", "kill: mail a@acme-corp.com", ""):
            with self.subTest(msg=bad):
                with self.assertRaises(sc.Refused):
                    sc.check_message(bad)


class UpdateTest(unittest.TestCase):
    """update() against the fake contents API."""

    def test_read_modify_write_with_sha_and_branch(self):
        with FakeGh(files={"control-state:control/state.json": {"content": layout("state.json"), "sha": "s0"}}) as f, \
                f.patched():
            res = sc.update("control/state.json", lambda t: t.replace("false", "true"), "heartbeat: state.json test")
            self.assertTrue(res["changed"])
            self.assertEqual(res["attempts"], 1)
            get = f.calls_to("GET", CONTENTS + "control/state.json")[0]
            self.assertEqual(get["path"], CONTENTS + "control/state.json?ref=control-state")
            put = f.calls_to("PUT", CONTENTS + "control/state.json")[0]
            self.assertEqual(put["body"]["sha"], "s0")
            self.assertEqual(put["body"]["branch"], "control-state")
            self.assertEqual(put["body"]["message"], "heartbeat: state.json test")
            self.assertIn('"pause_72h": true', put_text(put))

    def test_conflict_rereads_and_reapplies(self):
        """409: another writer appended a row between our read and our write."""
        base = layout("ledger/controls.md")
        other = base + "| t0 | 1 | budget_controller | block |  | other writer |\n"
        routes = [{"method": "PUT", "path": CONTENTS + "control/ledger/controls.md", "responses": [
            {"status": 409, "body": {"message": "is at x but expected s0"},
             "mutate": {"control-state:control/ledger/controls.md": other}},
            {"passthrough": True}]}]
        files = {"control-state:control/ledger/controls.md": {"content": base, "sha": "s0"}}
        with FakeGh(routes, files) as f, f.patched():
            res = sc.append_ledger_line("controls", ["t1", "12", "claims_fact_checker", "block", "", "ours"],
                                        workflow="control-check")
            self.assertEqual(res["attempts"], 2)
            final = f.file("control-state:control/ledger/controls.md")
            self.assertTrue(final.endswith("| t0 | 1 | budget_controller | block |  | other writer |\n"
                                           "| t1 | 12 | claims_fact_checker | block |  | ours |\n"))
            puts = f.calls_to("PUT", CONTENTS)
            self.assertEqual(len(puts), 2)
            self.assertEqual(puts[0]["body"]["sha"], "s0")
            self.assertNotEqual(puts[1]["body"]["sha"], "s0")
            self.assertEqual(len(f.calls_to("GET", CONTENTS)), 2)
            self.assertTrue(puts[1]["body"]["message"].startswith("control-check: "))

    def test_422_is_retried_too(self):
        routes = [{"method": "PUT", "path": CONTENTS + "control/trust.yaml", "responses": [
            {"status": 422, "body": {"message": "sha does not match"}}, {"passthrough": True}]}]
        with FakeGh(routes, {"control-state:control/trust.yaml": {"content": layout("trust.yaml"), "sha": "s0"}}) as f, \
                f.patched():
            res = sc.set_trust_level("content_writer", "L1", workflow="trust")
            self.assertEqual(res["attempts"], 2)
            self.assertIn("  - id: content_writer\n    level: L1", f.file("control-state:control/trust.yaml"))
            self.assertEqual(f.calls_to("PUT", CONTENTS)[-1]["body"]["message"], "trust: trust content_writer L1")

    def test_gives_up_after_five_retries(self):
        routes = [{"method": "PUT", "path": CONTENTS + "control/kill.yaml", "status": 409,
                   "body": {"message": "conflict"}}]
        with FakeGh(routes, {"control-state:control/kill.yaml": {"content": layout("kill.yaml"), "sha": "s0"}}) as f, \
                f.patched():
            with self.assertRaises(sc.Conflict):
                sc.add_kill_row("all", "", "", "drill", workflow="kill")
            self.assertEqual(len(f.calls_to("PUT", CONTENTS)), 6)

    def test_other_errors_are_not_retried(self):
        routes = [{"method": "PUT", "path": CONTENTS + "control/kill.yaml", "status": 403,
                   "body": {"message": "Resource not accessible by integration"}}]
        with FakeGh(routes, {"control-state:control/kill.yaml": {"content": layout("kill.yaml"), "sha": "s0"}}) as f, \
                f.patched():
            with self.assertRaises(sc.StateError) as cm:
                sc.add_kill_row("all", "", "", "drill", workflow="kill")
            self.assertNotIsInstance(cm.exception, sc.Conflict)
            self.assertEqual(len(f.calls_to("PUT", CONTENTS)), 1)

    def test_missing_file_needs_allow_create(self):
        with FakeGh() as f, f.patched():
            with self.assertRaises(sc.Missing):
                sc.update("control/new.md", lambda t: t + "x\n", "owner: new file")
            self.assertEqual(f.calls_to("PUT", CONTENTS), [])
            res = sc.update("control/new.md", lambda t: t + "x\n", "owner: new file", allow_create=True)
            self.assertTrue(res["changed"])
            put = f.calls_to("PUT", CONTENTS)[0]
            self.assertNotIn("sha", put["body"])
            self.assertEqual(f.file("control-state:control/new.md"), "x\n")

    def test_no_change_means_no_write(self):
        with FakeGh(files={"control-state:control/kill.yaml": {"content": layout("kill.yaml"), "sha": "s0"}}) as f, \
                f.patched():
            res = sc.clear_kill_rows("kill", everything=True)
            self.assertFalse(res["changed"])
            self.assertEqual(f.calls_to("PUT", CONTENTS), [])

    def test_refused_change_writes_nothing(self):
        with FakeGh(files={"control-state:control/trust.yaml": {"content": layout("trust.yaml"), "sha": "s0"}}) as f, \
                f.patched():
            with self.assertRaises(sc.Refused):
                sc.set_trust_level("agent_evaluator", "L0", workflow="scorecard")
            with self.assertRaises(sc.Refused):
                sc.update("control/trust.yaml", lambda t: t, "no workflow prefix")
            with self.assertRaises(sc.Refused):
                sc.update("memory/01-product-facts.md", lambda t: t, "owner: outside control/")
            self.assertEqual(f.calls_to("PUT", ""), [])

    def test_large_file_is_read_through_the_blob_api(self):
        text = "big\n"
        routes = [
            {"method": "GET", "path": CONTENTS + "control/ledger/controls.md",
             "body": {"type": "file", "encoding": "none", "content": "", "size": 2000000, "sha": "b1"}},
            {"method": "GET", "path": R + "/git/blobs/b1", "body": {"encoding": "base64",
                                                                      "content": base64.b64encode(text.encode()).decode()}},
        ]
        with FakeGh(routes) as f, f.patched():
            self.assertEqual(sc.read("control/ledger/controls.md"), (text, "b1"))

    def test_read_of_a_missing_file(self):
        with FakeGh() as f, f.patched():
            self.assertEqual(sc.read("control/kill.yaml"), (None, None))
        routes = [{"method": "GET", "path": CONTENTS + "control/kill.yaml", "body": contents_body("rows: []\n", "k1")}]
        with FakeGh(routes) as f, f.patched():
            self.assertEqual(sc.read("control/kill.yaml"), ("rows: []\n", "k1"))


class CliTest(unittest.TestCase):
    def run_cli(self, fake, *args):
        return subprocess.run([sys.executable, SCRIPT] + list(args), env=fake.env(), capture_output=True,
                              text=True, timeout=60)

    def seeded(self):
        return {"control-state:control/" + rel: {"content": layout(rel), "sha": "s-" + rel}
                for rel in ("kill.yaml", "trust.yaml", "state.json", "ledger/controls.md")}

    def test_kill_add_then_clear(self):
        with FakeGh(files=self.seeded()) as f:
            p = self.run_cli(f, "kill-add", "--scope", "agent", "--target", "content_writer",
                             "--reason", "planted claim", "--workflow", "kill")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertTrue(json.loads(p.stdout)["changed"])
            rows = miniyaml.loads(f.file("control-state:control/kill.yaml"))["rows"]
            self.assertEqual((rows[0]["target"], rows[0]["by"]), ("content_writer", "kill"))
            p = self.run_cli(f, "kill-clear", "--all", "--workflow", "kill")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(killswitch.parse(f.file("control-state:control/kill.yaml")), [])
            msgs = [c["message"] for c in f.state()["commits"]]
            self.assertEqual(msgs, ["kill: kill add agent content_writer", "kill: kill clear all rows"])

    def test_ledger_trust_state_and_read(self):
        with FakeGh(files=self.seeded()) as f:
            p = self.run_cli(f, "ledger", "controls", "--workflow", "control-check", "--",
                             "2026-10-20T08:00:00Z", "12", "claims_fact_checker", "overturned", "", "-owner reason")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("| -owner reason |", f.file("control-state:control/ledger/controls.md"))
            p = self.run_cli(f, "trust", "seo_strategist", "L1", "--workflow", "trust", "--only-if-current", "L0")
            self.assertEqual(p.returncode, 0, p.stderr)
            p = self.run_cli(f, "state-set", "pause_72h", "true", "--workflow", "heartbeat")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertTrue(json.loads(f.file("control-state:control/state.json"))["pause_72h"])
            p = self.run_cli(f, "read", "control/trust.yaml")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("  - id: seo_strategist\n    level: L1", p.stdout)

    def test_state_merge(self):
        with FakeGh(files=self.seeded()) as f:
            patch = os.path.join(f.tmp.name, "patch.json")
            with open(patch, "w") as fh:
                json.dump({"runs": {"2026-10-20": {"make": 2}}, "last_owner_action": "2026-10-20T08:00:00Z"}, fh)
            p = self.run_cli(f, "state-merge", patch, "--workflow", "heartbeat")
            self.assertEqual(p.returncode, 0, p.stderr)
            state = json.loads(f.file("control-state:control/state.json"))
            self.assertEqual(state["runs"], {"2026-10-20": {"make": 2}})
            self.assertEqual(state["last_owner_action"], "2026-10-20T08:00:00Z")

    def test_exit_codes(self):
        with FakeGh(files=self.seeded()) as f:
            p = self.run_cli(f, "trust", "budget_controller", "L1", "--workflow", "trust")
            self.assertEqual(p.returncode, 1)
            self.assertIn("refused", p.stderr)
            p = self.run_cli(f, "read", "control/missing.md")
            self.assertEqual(p.returncode, 2)
        with FakeGh([{"method": "GET", "path": CONTENTS + "control/kill.yaml", "status": 500,
                      "body": {"message": "boom"}}]) as f:
            p = self.run_cli(f, "kill-add", "--scope", "all", "--reason", "r", "--workflow", "kill")
            self.assertEqual(p.returncode, 2)
            self.assertNotIn("test-token-not-real", p.stderr + p.stdout)


if __name__ == "__main__":
    unittest.main()
