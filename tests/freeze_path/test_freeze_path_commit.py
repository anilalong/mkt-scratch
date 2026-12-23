"""scripts/control/freeze_commit.py: which proposals of a control-check verdict become a freeze row
(docs/CONTRACTS.md 23.9), the writes through the sweep's writers and state_commit.py against the fake
gh, idempotency, and the refusal paths of the CLI."""

import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from tests.freeze_path.support import (ACTION, AGENT, BID, CARD, COMPLIANCE, CONTROLS, DRAFT, INTEGRITY, LANE, NOW,
                                       PR, REASON, ROOT, SHA, SLUG, STATE, TRUST, FakeGh, Inputs, action_text,
                                       clean_env, control_state, finding, freeze, layout, ledger_rows, read_outputs,
                                       run_cli, trust_without_freeze, verdict)

from control import freeze_commit as fc  # noqa: E402
from control import ladder, sweep_apply  # noqa: E402
from control import state_commit as sc  # noqa: E402


def rules(decision):
    return [d["rule"] for d in decision["dropped"]]


class PlanCase(unittest.TestCase):
    def setUp(self):
        self.inputs = Inputs()
        self.addCleanup(self.inputs.close)

    def plan(self, data, root=None, inputs=None):
        inputs = inputs or self.inputs
        inputs.write_verdict(data)
        return fc.plan(fc.load_precheck(inputs.precheck), inputs.verdict_path, inputs.bundle, root=root)


class PlanTest(PlanCase):
    def test_a_compliance_lane_freeze_with_a_block_finding_is_kept(self):
        d = self.plan(verdict(freezes=[freeze()]))
        self.assertEqual(d["verdict"], "block")
        self.assertEqual(d["dropped"], [])
        self.assertEqual(d["freezes"], [{
            "scope": "lane", "target": SLUG, "lane": LANE, "control": COMPLIANCE, "reason": REASON,
            "evidence": {"rule": "policy", "file": ACTION, "line": 1},
            "tie": [ACTION, "agent " + AGENT]}])
        self.assertEqual((d["pr"], d["head_sha"], d["proposed"]), (PR, SHA, 1))

    def test_measurement_integrity_auditor_may_propose_too(self):
        v = verdict(freezes=[freeze(control=INTEGRITY)])
        v["controls"].append({"control": INTEGRITY, "verdict": "block",
                              "findings": [finding(rule="tracking-broken", file=DRAFT)]})
        d = self.plan(v)
        self.assertEqual([(f["control"], f["evidence"]["rule"]) for f in d["freezes"]], [(INTEGRITY, "tracking-broken")])

    def test_only_the_two_freeze_controls_may_propose(self):
        for control in ("claims_fact_checker", "budget_controller", "agent_evaluator"):
            with self.subTest(control=control):
                v = verdict(freezes=[freeze(control=control)], claims=[finding(rule="unapproved-claim")])
                v["controls"].append({"control": control, "verdict": "block", "findings": [finding()]}) \
                    if control != "claims_fact_checker" else None
                d = self.plan(v)
                self.assertEqual(d["freezes"], [])
                self.assertEqual(rules(d), ["control-not-allowed"])

    def test_an_agent_freeze_is_dropped(self):
        d = self.plan(verdict(freezes=[freeze(scope="agent", target=AGENT)]))
        self.assertEqual(rules(d), ["scope-not-lane"])

    def test_the_lane_must_be_known(self):
        for target in ("no-such-lane", "dryrun", "noop"):
            with self.subTest(target=target):
                self.assertEqual(rules(self.plan(verdict(freezes=[freeze(target=target)]))), ["unknown-lane"])

    def test_a_lane_of_scopes_yaml_is_known_and_needs_the_card_agent(self):
        # reddit:wl is a WL grant of community_specialist in policy/scopes.yaml, not a lane of
        # policy/lanes.yaml: it is known, and tied to a pull request whose card is that agent's.
        tied = Inputs(files={CARD: ("A", "card\n"), DRAFT: ("A", "draft\n")}, cards=("community_specialist",))
        self.addCleanup(tied.close)
        d = self.plan(verdict(freezes=[freeze(target="reddit-wl")], compliance=[finding(file=DRAFT)]), inputs=tied)
        self.assertEqual([(f["lane"], f["tie"]) for f in d["freezes"]], [("reddit:wl", ["agent community_specialist"])])
        # The same lane for this pull request (the drill lane's agent): not its lane.
        d = self.plan(verdict(freezes=[freeze(target="reddit-wl")]))
        self.assertEqual(rules(d), ["lane-not-in-pr"])

    def test_a_read_grant_is_no_tie(self):
        # posthog:r is a lane id of policy/scopes.yaml (known), but an R grant is no live lane.
        tied = Inputs(files={CARD: ("A", "card\n"), DRAFT: ("A", "draft\n")}, cards=("cmo",))
        self.addCleanup(tied.close)
        d = self.plan(verdict(freezes=[freeze(target="posthog-r")], compliance=[finding(file=DRAFT)]), inputs=tied)
        self.assertEqual(rules(d), ["lane-not-in-pr"])

    def test_evidence_is_a_block_finding_by_the_same_control_on_a_file_of_the_pull_request(self):
        cases = {
            "warn only": verdict(freezes=[freeze()], compliance=[finding(severity="warn")]),
            "no finding": verdict(freezes=[freeze()], compliance=[]),
            "another control's block": verdict(freezes=[freeze()], compliance=[],
                                               claims=[finding(rule="unapproved-claim")]),
            "a file outside the pull request": verdict(freezes=[freeze()],
                                                       compliance=[finding(file="drafts/elsewhere.md")]),
            "no file": verdict(freezes=[freeze()], compliance=[finding(file="", line=0)]),
            "control-unavailable": verdict(freezes=[freeze()], compliance=[finding(rule="control-unavailable")]),
        }
        for name, v in cases.items():
            with self.subTest(case=name):
                d = self.plan(v)
                self.assertEqual(d["freezes"], [])
                self.assertEqual(rules(d), ["no-block-finding"])

    def test_evidence_in_the_findings_list_alone_counts(self):
        v = verdict(freezes=[freeze()], compliance=[])
        v["findings"] = [dict(finding(), control=COMPLIANCE)]
        d = self.plan(v)
        self.assertEqual(len(d["freezes"]), 1)

    def test_the_lane_must_be_this_pull_requests(self):
        # No action file, and the card's agent is not on the drill lane.
        other = Inputs(files={CARD: ("A", "card\n"), DRAFT: ("A", "draft\n")}, cards=("content_writer",))
        self.addCleanup(other.close)
        d = self.plan(verdict(freezes=[freeze()], compliance=[finding(file=DRAFT)]), inputs=other)
        self.assertEqual(rules(d), ["lane-not-in-pr"])

    def test_the_card_agent_ties_the_lane_without_an_action_file(self):
        only_card = Inputs(files={CARD: ("A", "card\n"), DRAFT: ("A", "draft\n")})
        self.addCleanup(only_card.close)
        d = self.plan(verdict(freezes=[freeze()], compliance=[finding(file=DRAFT)]), inputs=only_card)
        self.assertEqual(d["freezes"][0]["tie"], ["agent " + AGENT])

    def test_an_action_file_ties_its_lane_only_when_added_or_changed_and_readable(self):
        cases = {
            "deleted": {ACTION: ("D", None), DRAFT: ("A", "draft\n")},
            "not copied": {ACTION: ("A", None), DRAFT: ("A", "draft\n")},
            "not JSON": {ACTION: ("A", "{not json"), DRAFT: ("A", "draft\n")},
            "no lane id": {ACTION: ("A", action_text(lane="dryrun-noop")), DRAFT: ("A", "draft\n")},
            "outside actions/": {"drafts/x.json": ("A", action_text()), DRAFT: ("A", "draft\n")},
        }
        for name, files in cases.items():
            with self.subTest(case=name):
                inp = Inputs(files=files, cards=("content_writer",))
                try:
                    d = self.plan(verdict(freezes=[freeze()], compliance=[finding(file=DRAFT)]), inputs=inp)
                finally:
                    inp.close()
                self.assertEqual(rules(d), ["lane-not-in-pr"])
        changed = Inputs(files={ACTION: ("M", action_text()), DRAFT: ("A", "draft\n")}, cards=("content_writer",))
        self.addCleanup(changed.close)
        d = self.plan(verdict(freezes=[freeze()], compliance=[finding(file=DRAFT)]), inputs=changed)
        self.assertEqual(d["freezes"][0]["tie"], [ACTION])

    def test_one_freeze_per_lane(self):
        d = self.plan(verdict(freezes=[freeze(), freeze(reason="a second reason for the same lane")]))
        self.assertEqual(len(d["freezes"]), 1)
        self.assertEqual(d["freezes"][0]["reason"], REASON)
        self.assertEqual(rules(d), ["duplicate"])

    def test_a_missing_invalid_or_stale_verdict_proposes_nothing(self):
        for name, data in (("invalid JSON", "{"), ("stale head", verdict(freezes=[freeze()], head="f" * 40)),
                           ("other pull request", verdict(freezes=[freeze()], pr=PR + 1)),
                           ("bad freeze item", verdict(freezes=[freeze(target="dryrun:noop")]))):
            with self.subTest(case=name):
                d = self.plan(data)
                self.assertEqual((d["verdict"], d["freezes"], d["dropped"]), ("no-verdict", [], []))
        os.remove(self.inputs.verdict_path)
        d = fc.plan(fc.load_precheck(self.inputs.precheck), self.inputs.verdict_path, self.inputs.bundle)
        self.assertEqual(d["verdict"], "no-verdict")

    def test_a_reason_quoting_the_bundles_third_party_text_proposes_nothing(self):
        quoted = "pricing starts at eight dollars for every team that signs up this month only"
        inp = Inputs(files={ACTION: ("A", action_text()), "inputs/untrusted/2026-10-20/a.txt": ("A", quoted + "\n")})
        self.addCleanup(inp.close)
        d = self.plan(verdict(freezes=[freeze(reason="the action repeats " + quoted)]), inputs=inp)
        self.assertEqual(d["verdict"], "no-verdict")

    def test_every_rule_id_is_a_named_rule(self):
        d = self.plan(verdict(freezes=[freeze(), freeze(), freeze(control="claims_fact_checker"),
                                       freeze(scope="agent", target=AGENT), freeze(target="no-such-lane"),
                                       freeze(target="reddit-wl")]))
        self.assertEqual(rules(d), ["duplicate", "control-not-allowed", "scope-not-lane", "unknown-lane",
                                    "lane-not-in-pr"])
        self.assertLessEqual(set(rules(d)), set(fc.RULES))
        self.assertEqual([x["index"] for x in d["dropped"]], [1, 2, 3, 4, 5])

    def test_the_precheck_must_be_the_review_precheck(self):
        os.remove(self.inputs.precheck)
        with self.assertRaises(fc.FreezeError):
            fc.load_precheck(self.inputs.precheck)
        self.inputs.write_precheck(mode="block")
        with self.assertRaises(fc.FreezeError):
            fc.load_precheck(self.inputs.precheck)


class PolicyFilesTest(PlanCase):
    def setUp(self):
        PlanCase.setUp(self)
        self.root = tempfile.mkdtemp(prefix="mkt-freeze-root-")
        self.addCleanup(shutil.rmtree, self.root, True)
        for rel in ("design/spec.json", "policy/lanes.yaml", "policy/scopes.yaml"):
            os.makedirs(os.path.dirname(os.path.join(self.root, rel)), exist_ok=True)
            shutil.copy(os.path.join(ROOT, rel), os.path.join(self.root, rel))

    def append_grants(self, *lanes):
        with open(os.path.join(self.root, "policy", "scopes.yaml"), "a", encoding="utf-8") as f:
            for lane in lanes:
                f.write("  - agent: %s\n    lane: %s\n    tool: X\n    one_of: \"\"\n    scope: WL\n    condition: L2\n"
                        "    detail: \"\"\n    notes: \"\"\n    at_level: WD\n    effective: WD\n" % (AGENT, lane))

    def test_two_lanes_with_one_slug_are_ambiguous(self):
        self.append_grants("ab:c-d", "ab-c:d")
        d = self.plan(verdict(freezes=[freeze(target="ab-c-d")]), root=self.root)
        self.assertEqual(rules(d), ["ambiguous-lane"])

    def test_a_grant_lane_of_the_card_agent_is_kept(self):
        self.append_grants("vendor:wl")
        d = self.plan(verdict(freezes=[freeze(target="vendor-wl")]), root=self.root)
        self.assertEqual([(f["lane"], f["tie"]) for f in d["freezes"]], [("vendor:wl", ["agent " + AGENT])])

    def test_an_unreadable_registry_is_an_error(self):
        with open(os.path.join(self.root, "policy", "lanes.yaml"), "a", encoding="utf-8") as f:
            f.write("    surprise: yes\n")
        with self.assertRaises(fc.FreezeError):
            self.plan(verdict(freezes=[freeze()]), root=self.root)
        os.remove(os.path.join(self.root, "policy", "scopes.yaml"))
        with self.assertRaises(fc.FreezeError):
            self.plan(verdict(freezes=[freeze()]), root=self.root)

    def test_no_proposal_reads_no_policy_file(self):
        os.remove(os.path.join(self.root, "policy", "scopes.yaml"))
        d = self.plan(verdict(), root=self.root)
        self.assertEqual((d["freezes"], d["dropped"]), ([], []))


# ------------------------------------------------------------------ the writes

class CommitCase(PlanCase):
    def decide(self, freezes=None, **kw):
        return self.plan(verdict(freezes=[freeze()] if freezes is None else freezes, **kw))

    def commit(self, fake, decision=None, now=NOW):
        with fake.patched():
            return fc.commit(decision or self.decide(), now=now)

    def writes(self, fake):
        return [c for c in fake.calls() if c["method"] == "PUT" and "/contents/control/" in c["path"]]

    def state(self, fake):
        return json.loads(fake.file(STATE))


class CommitTest(CommitCase):
    def test_one_row_and_one_line(self):
        with FakeGh([], control_state()) as fake:
            out = self.commit(fake)
            state = self.state(fake)
            rows = ledger_rows(fake.file(CONTROLS))
            commits = fake.state()["commits"]
        self.assertEqual(out["errors"], [])
        self.assertEqual(out["freezes"], [{"scope": "lane", "target": SLUG, "lane": LANE, "control": COMPLIANCE,
                                           "written": True}])
        self.assertEqual(out["ledger"], ["freeze lane " + SLUG])
        self.assertEqual(state["freezes"], [{"scope": "lane", "target": SLUG, "control": COMPLIANCE,
                                             "reason": "#%d: %s" % (PR, REASON), "by": "control-check", "at": NOW}])
        self.assertEqual(rows, [[NOW, str(PR), COMPLIANCE, "freeze", "", "lane %s: %s" % (SLUG, REASON[:140])]])
        self.assertEqual([c["message"] for c in commits],
                         ["control-check: state.json freeze lane %s" % SLUG, "control-check: ledger controls, 1 freeze line(s)"])
        # The scorecard's reader sees a lane freeze, which names no agent (no breach for anyone).
        parsed = ladder.parse_ledger(fake_text(rows))
        self.assertEqual([(r["event"], r["scope"], r["target"], r["subject"], r["pr"]) for r in parsed],
                         [("freeze", "lane", SLUG, None, PR)])

    def test_a_rerun_writes_nothing(self):
        with FakeGh([], control_state()) as fake:
            self.commit(fake)
            before = len(self.writes(fake))
            again = self.commit(fake, now="2026-10-20T09:45:00Z")
            self.assertEqual(len(self.writes(fake)), before)
            self.assertEqual(len(self.state(fake)["freezes"]), 1)
            self.assertEqual(len(ledger_rows(fake.file(CONTROLS))), 1)
        self.assertEqual(again["freezes"][0]["written"], False)
        self.assertEqual(again["ledger"], [])
        self.assertEqual(again["errors"], [])

    def test_a_lost_ledger_line_is_written_by_the_rerun_once(self):
        row = {"scope": "lane", "target": SLUG, "control": COMPLIANCE, "reason": "#%d: %s" % (PR, REASON),
               "by": "control-check", "at": NOW}
        with FakeGh([], control_state(state={"freezes": [row]})) as fake:
            out = self.commit(fake, now="2026-10-20T10:00:00Z")
            rows = ledger_rows(fake.file(CONTROLS))
            self.assertEqual(self.state(fake)["freezes"], [row])
        self.assertEqual(out["freezes"][0]["written"], False)
        self.assertNotIn("note", out["freezes"][0])
        self.assertEqual([(r[1], r[3]) for r in rows], [(str(PR), "freeze")])

    def test_a_lane_frozen_by_someone_else_gets_no_line(self):
        others = (
            {"scope": "lane", "target": SLUG, "control": COMPLIANCE, "reason": "injection hit", "by": "control-sweep",
             "at": "2026-10-19T07:17:00Z"},
            {"scope": "lane", "target": SLUG, "control": COMPLIANCE, "reason": "#20: an earlier pull request",
             "by": "control-check", "at": "2026-10-19T09:00:00Z"},
            {"scope": "lane", "target": SLUG, "control": "", "reason": "by hand", "by": "owner",
             "at": "2026-10-19T09:00:00Z"},
        )
        for row in others:
            with self.subTest(by=row["by"], reason=row["reason"]):
                with FakeGh([], control_state(state={"freezes": [row]})) as fake:
                    out = self.commit(fake)
                    self.assertEqual(self.state(fake)["freezes"], [row])
                    self.assertEqual(ledger_rows(fake.file(CONTROLS)), [])
                    self.assertEqual(self.writes(fake), [])
                self.assertEqual(out["freezes"][0]["note"], "already frozen")

    def test_a_control_without_the_freeze_lane_is_dropped(self):
        with FakeGh([], control_state(trust=trust_without_freeze(COMPLIANCE))) as fake:
            out = self.commit(fake)
            self.assertEqual(self.writes(fake), [])
        self.assertEqual(out["freezes"], [])
        self.assertEqual([d["rule"] for d in out["dropped"]], ["no-freeze-lane"])

    def test_a_hand_made_decision_is_held_to_the_same_rules(self):
        decision = self.decide()
        decision["freezes"] += [dict(decision["freezes"][0], control="claims_fact_checker"),
                                dict(decision["freezes"][0], scope="agent", target=AGENT)]
        with FakeGh([], control_state()) as fake:
            out = self.commit(fake, decision)
            self.assertEqual(len(self.state(fake)["freezes"]), 1)
        self.assertEqual([d["rule"] for d in out["dropped"]], ["control-not-allowed", "scope-not-lane"])

    def test_nothing_to_commit_reads_nothing(self):
        with FakeGh([], control_state()) as fake:
            out = self.commit(fake, self.decide(freezes=[]))
            self.assertEqual(fake.calls(), [])
        self.assertEqual(out["freezes"], [])

    def test_trust_unreadable_is_an_error_before_any_write(self):
        cs = control_state()
        del cs[TRUST]
        with FakeGh([], cs) as fake:
            with self.assertRaises(sc.Missing):
                self.commit(fake)
            self.assertEqual(self.writes(fake), [])
        with FakeGh([], control_state(trust="agents: [broken\n")) as fake:
            with self.assertRaises(ladder.TrustError):
                self.commit(fake)
            self.assertEqual(self.writes(fake), [])

    def test_an_unreadable_state_is_an_error_and_writes_no_line(self):
        cs = control_state()
        cs[STATE] = {"content": "{not json", "sha": "s0"}
        with FakeGh([], cs) as fake:
            out = self.commit(fake)
            self.assertEqual(self.writes(fake), [])
        self.assertEqual(len(out["errors"]), 1)
        self.assertIn("freeze lane %s" % SLUG, out["errors"][0])

    def test_a_conflicting_state_write_is_retried(self):
        # Another writer changes state.json between the read and the PUT: state_commit re-reads and
        # applies the same function, so the other row stays and ours is added once.
        other = {"scope": "agent", "target": "content_writer", "control": COMPLIANCE, "reason": "x",
                 "by": "control-sweep", "at": "2026-10-20T07:17:00Z"}
        changed = json.dumps(dict(json.loads(layout("state.json")), freezes=[other]), indent=2) + "\n"
        path = "repos/acme/mkt/contents/control/state.json"
        routes = [{"method": "PUT", "path": path,
                   "responses": [{"status": 409, "body": {"message": "conflict"},
                                  "mutate": {STATE: changed}}, {"passthrough": True}]}]
        with FakeGh(routes, control_state()) as fake:
            out = self.commit(fake)
            state = self.state(fake)
        self.assertEqual(out["errors"], [])
        self.assertEqual([r["target"] for r in state["freezes"]], ["content_writer", SLUG])

    def test_the_sweeps_writers_do_the_writes(self):
        with FakeGh([], control_state()) as fake, \
                mock.patch.object(sweep_apply, "freeze_state_update", wraps=sweep_apply.freeze_state_update) as fsu, \
                mock.patch.object(sweep_apply, "ledger_append_once", wraps=sweep_apply.ledger_append_once) as lao:
            self.commit(fake)
        self.assertTrue(fsu.called)
        self.assertTrue(lao.called)
        self.assertIs(fc.sweep_apply, sweep_apply)


def fake_text(rows):
    text = layout("ledger/controls.md")
    for r in rows:
        text += "| " + " | ".join(r) + " |\n"
    return text


# ------------------------------------------------------------------ the CLI

class CliTest(CommitCase):
    def args(self, cmd, *extra):
        return [cmd, "--precheck", self.inputs.precheck, "--verdict", self.inputs.verdict_path,
                "--bundle", self.inputs.bundle, "--out", os.path.join(self.inputs.tmp, "freeze", cmd + ".json")] \
            + list(extra)

    def outputs_file(self):
        p = os.path.join(self.inputs.tmp, "github_output")
        if os.path.exists(p):
            os.remove(p)
        return p

    def test_plan_sets_the_step_outputs_and_names_no_reason(self):
        self.inputs.write_verdict(verdict(freezes=[freeze(), freeze(control="claims_fact_checker")]))
        outputs = self.outputs_file()
        code, out, err = run_cli(self.args("plan"), clean_env(GITHUB_OUTPUT=outputs))
        self.assertEqual(code, 0, err)
        self.assertEqual(read_outputs(outputs), {"freezes": "1", "commit": "true"})
        self.assertNotIn(REASON, out + err)
        self.assertIn("control-not-allowed", err)
        with open(os.path.join(self.inputs.tmp, "freeze", "plan.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["freezes"][0]["reason"], REASON)

    def test_plan_with_nothing_kept(self):
        self.inputs.write_verdict(verdict())
        outputs = self.outputs_file()
        code, _out, err = run_cli(self.args("plan"), clean_env(GITHUB_OUTPUT=outputs))
        self.assertEqual(code, 0, err)
        self.assertEqual(read_outputs(outputs), {"freezes": "0", "commit": "false"})

    def test_plan_without_the_precheck_is_an_error(self):
        os.remove(self.inputs.precheck)
        outputs = self.outputs_file()
        code, _out, _err = run_cli(self.args("plan"), clean_env(GITHUB_OUTPUT=outputs))
        self.assertEqual(code, 2)
        self.assertEqual(read_outputs(outputs), {"freezes": "0", "commit": "false"})

    def test_commit_writes_through_gh(self):
        self.inputs.write_verdict(verdict(freezes=[freeze()]))
        with FakeGh([], control_state()) as fake:
            code, out, err = run_cli(self.args("commit", "--now", NOW), clean_env(fake.env()))
            self.assertEqual(code, 0, err)
            self.assertEqual(len(self.state(fake)["freezes"]), 1)
            self.assertEqual(len(ledger_rows(fake.file(CONTROLS))), 1)
        self.assertNotIn(REASON, out)
        with open(os.path.join(self.inputs.tmp, "freeze", "commit.json"), encoding="utf-8") as f:
            self.assertTrue(json.load(f)["freezes"][0]["written"])

    def test_commit_refuses_inside_a_session(self):
        self.inputs.write_verdict(verdict(freezes=[freeze()]))
        for name in ("ROLE", "CLAUDECODE", "CLAUDE_CODE_REMOTE"):
            with self.subTest(name=name), FakeGh([], control_state()) as fake:
                code, _out, err = run_cli(self.args("commit"), clean_env(fake.env(), **{name: "1"}))
                self.assertEqual(code, 1, err)
                self.assertEqual(fake.calls(), [])

    def test_commit_errors(self):
        self.inputs.write_verdict(verdict(freezes=[freeze()]))
        with FakeGh([], control_state()) as fake:
            code, _o, _e = run_cli(self.args("commit", "--now", "yesterday"), clean_env(fake.env()))
            self.assertEqual(code, 2)
            self.assertEqual(fake.calls(), [])
        cs = control_state()
        del cs[TRUST]
        with FakeGh([], cs) as fake:
            code, _o, err = run_cli(self.args("commit"), clean_env(fake.env()))
            self.assertEqual(code, 2, err)
            self.assertEqual(self.writes(fake), [])
        cs = control_state()
        cs[CONTROLS] = {"content": "no table here\n", "sha": "l0"}
        with FakeGh([], cs) as fake:
            code, _o, err = run_cli(self.args("commit"), clean_env(fake.env()))
            self.assertEqual(code, 2, err)
            self.assertEqual(len(self.state(fake)["freezes"]), 1, "the row stands; the rerun writes the line")

    def test_commit_names_a_control_without_the_freeze_lane(self):
        self.inputs.write_verdict(verdict(freezes=[freeze()]))
        with FakeGh([], control_state(trust=trust_without_freeze(COMPLIANCE))) as fake:
            code, _out, err = run_cli(self.args("commit"), clean_env(fake.env()))
            self.assertEqual(code, 0, err)
            self.assertEqual(self.writes(fake), [])
        self.assertIn("dropped freeze lane %s by %s: no-freeze-lane" % (SLUG, COMPLIANCE), err)

    def test_commit_with_every_proposal_dropped_succeeds(self):
        self.inputs.write_verdict(verdict(freezes=[freeze(target="no-such-lane")]))
        with FakeGh([], control_state()) as fake:
            code, _out, err = run_cli(self.args("commit"), clean_env(fake.env()))
            self.assertEqual(code, 0, err)
            self.assertEqual(fake.calls(), [])
        self.assertIn("unknown-lane", err)


if __name__ == "__main__":
    unittest.main()
