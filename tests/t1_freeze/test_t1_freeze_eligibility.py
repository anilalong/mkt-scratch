"""gate-t1 eligibility (scripts/control/gate_t1.py decide()): the lane switches, the agent at L2,
control/check green, the 72-hour pause, kill and freeze rows, the reviewer, and what an earlier
gate/t1 status means. Fakes stand in for GitHub, control-state and git."""

import json
import unittest

from tests.t1_freeze import support as s

from control import gate_t1, ladder  # noqa: E402
from lib import killswitch  # noqa: E402

SHA = "a" * 40
GREEN = [s.status("control/check", "success", "pass: 2 controls, tier T2")]


def shape(agent=s.AGENT, errors=(), confidence="0.9", instruction_found=False, untrusted=False):
    return {"action_id": s.BRIEF, "action_path": s.ACTION, "card_path": s.CARD, "agent": agent,
            "brief_path": "briefs/%s.md" % s.BRIEF, "base_sha": "b" * 40, "files": [], "errors": list(errors),
            "confidence": confidence, "instruction_found": instruction_found, "untrusted": untrusted}


class Env(object):
    """A configurable fake world for one decision."""

    def __init__(self):
        self.vars = dict(s.ON_VARS)
        self.statuses = list(GREEN)
        self.trust = s.eligible_trust()
        self.state = json.loads(s.state_text())
        self.kill = []
        self.shape = shape()
        self.awake = {s.REVIEWER, "cmo"}
        self.force = False
        self.registry = None   # None: the repository's policy/lanes.yaml
        self.calls = []
        self.cs_error = None
        self.bot = s.APP_BOT
        self.records = []      # the gate-t1 lines of control/ledger/controls.md

    def gate(self):
        def statuses(sha):
            self.calls.append(("statuses", sha))
            return self.statuses

        def control_state():
            self.calls.append(("control_state",))
            if self.cs_error:
                raise self.cs_error
            return ladder.parse_trust(self.trust), self.state, killswitch.parse(s.kill_text(self.kill))

        def shp(pr, lane):
            self.calls.append(("shape", pr["number"], lane))
            return self.shape

        def history():
            self.calls.append(("history",))
            if isinstance(self.records, Exception):
                raise self.records
            return gate_t1.parse_records(s.controls_ledger(*self.records))

        return gate_t1.Gate(s.SLUG, gate_t1.load_grants(), json.dumps(self.vars), statuses, control_state, shp,
                            lambda a: a in self.awake, force=self.force, registry=self.registry, bot=self.bot,
                            history=history)

    def decide(self, **pr_over):
        kw = dict({"head_sha": SHA}, **pr_over)
        return gate_t1.decide(s.pr_json(**kw), self.gate())


class DecideTest(unittest.TestCase):
    def setUp(self):
        self.env = Env()

    def assertMode(self, d, mode, rule=None, state=None):
        self.assertEqual(d["mode"], mode, d)
        if rule is not None:
            self.assertEqual(d["rule"], rule, d)
        if state is not None:
            self.assertEqual(d["state"], state, d)
        self.assertLessEqual(len(d["description"]), 140)

    def test_an_eligible_pull_request_goes_to_review_by_the_pod_head(self):
        d = self.env.decide()
        self.assertMode(d, "review", state="pending")
        self.assertEqual((d["lane"], d["agent"], d["reviewer"], d["action_id"]),
                         (s.LANE, s.AGENT, s.REVIEWER, s.BRIEF))
        self.assertEqual(d["description"], "gate review by %s running" % s.REVIEWER)

    # -- switches

    def test_t1_switch_off_fails_before_anything_is_read(self):
        for value in ("", "false", "TRUE", None):
            with self.subTest(value=value):
                env = Env()
                if value is None:
                    env.vars.pop("MKT_LANE_DRYRUN_NOOP_T1")
                else:
                    env.vars["MKT_LANE_DRYRUN_NOOP_T1"] = value
                d = env.decide()
                self.assertMode(d, "fail", "t1-off", "failure")
                self.assertEqual(env.calls, [], "no status, control-state or git read while T1 is off")

    def test_lane_switch_off_fails(self):
        self.env.vars["MKT_LANE_DRYRUN_NOOP_ENABLED"] = "false"
        self.assertMode(self.env.decide(), "fail", "lane-closed")

    # -- control/check

    def test_control_check_missing_or_pending_waits(self):
        for statuses in ([], [s.status("control/check", "pending")]):
            with self.subTest(statuses=statuses):
                self.env.statuses = statuses
                d = self.env.decide()
                self.assertMode(d, "wait", "control-check", "pending")
                self.assertNotIn(("control_state",), self.env.calls)

    def test_control_check_not_green_fails(self):
        cases = [
            [s.status("control/check", "failure", "block: pii-found")],
            [s.status("control/check", "error")],
            # A newer failure hides an older success: the newest status decides.
            [s.status("control/check", "failure"), s.status("control/check", "success")],
            # A success posted by anyone but the mkt-control App does not count (F4: any
            # workflow's GITHUB_TOKEN posts as github-actions[bot]).
            [s.status("control/check", "success", creator="mkt-bot")],
            [s.status("control/check", "success", creator=s.BOT)],
            # The App's copy for another pull request with the same head, or with no number.
            [s.status("control/check", "success", "precheck not-applicable: success (by mkt-control)", pr=8)],
            [s.status("control/check", "success", "pass: the control review passed (by mkt-control)", pr=None)],
        ]
        for statuses in cases:
            with self.subTest(statuses=statuses):
                self.env.statuses = statuses
                self.assertMode(self.env.decide(), "fail", "control-check", "failure")

    # -- control-state

    def test_control_state_unreadable_is_an_error(self):
        self.env.cs_error = gate_t1.GateError("control/trust.yaml is missing on control-state")
        self.assertMode(self.env.decide(), "error", "control-state", "error")

    def test_72_hour_pause_fails(self):
        self.env.state["pause_72h"] = True
        self.assertMode(self.env.decide(), "fail", "pause-72h")

    def test_kill_rows(self):
        covering = [
            {"scope": "all"},
            {"scope": "agent", "target": s.AGENT},
            {"scope": "pod", "target": "strategy"},
            {"scope": "lane", "target": "dryrun-noop"},
            {"scope": "lane", "target": "dryrun"},
            {"scope": "lane", "target": ""},
            {"scope": "lane", "target": "dryrun-noop", "agents": s.AGENT},
            {"scope": "channel", "target": "dryrun"},
            {"scope": "channel", "target": ""},
        ]
        for row in covering:
            with self.subTest(row=row):
                env = Env()
                env.kill = [row]
                self.assertMode(env.decide(), "fail", "killed")
        not_covering = [
            {"scope": "agent", "target": "content_writer"},
            {"scope": "pod", "target": "paid"},
            {"scope": "lane", "target": "reddit-wl"},
            {"scope": "lane", "target": "dryrun-noop", "agents": "content_writer"},
            {"scope": "channel", "target": "reddit"},
            {"scope": "channel", "target": "dryrun", "agents": "content_writer"},
        ]
        for row in not_covering:
            with self.subTest(row=row):
                env = Env()
                env.kill = [row]
                self.assertMode(env.decide(), "review")

    def test_freeze_rows(self):
        for row in ({"scope": "agent", "target": s.AGENT}, {"scope": "lane", "target": "dryrun-noop"},
                    {"scope": "lane", "target": "dryrun:noop"}, {"scope": "lane", "target": "dryrun"},
                    {"scope": "lane", "target": ""}, {"scope": "pod", "target": "strategy"},
                    {"scope": "channel", "target": "dryrun"}, {"scope": "other", "target": "x"}):
            with self.subTest(row=row):
                env = Env()
                env.state["freezes"] = [dict(row, control="compliance_policy_reviewer", reason="r")]
                self.assertMode(env.decide(), "fail", "frozen")
        env = Env()
        env.state["freezes"] = [{"scope": "lane", "target": "reddit-wl"}, {"scope": "agent", "target": "seo_strategist"},
                                {"scope": "pod", "target": "paid"}, {"scope": "channel", "target": "reddit"}]
        self.assertMode(env.decide(), "review")

    # -- the agent at L2

    def test_agent_must_hold_the_lane_at_l2(self):
        for level, lanes in (("L1", "dryrun:noop=L2"), ("L0", ""), ("L2", ""), ("L2", "dryrun:noop=L1")):
            with self.subTest(level=level, lanes=lanes):
                env = Env()
                env.trust = s.eligible_trust(level=level, lanes=lanes)
                self.assertMode(env.decide(), "fail", "not-l2")
        env = Env()
        env.trust = s.eligible_trust(paused="yes")
        self.assertMode(env.decide(), "fail", "not-l2")

    def test_the_lane_must_be_registered_with_the_agent(self):
        env = Env()
        env.registry = {}
        self.assertMode(env.decide(), "fail", "lane-not-registered")
        env = Env()
        other = s.off_lane_agent()
        env.shape = shape(agent=other)
        env.trust = s.eligible_trust(extra={other: {"level": "L2", "lanes": "dryrun:noop=L2"}})
        self.assertMode(env.decide(), "fail", "agent-not-on-lane")

    def test_the_router_must_keep_the_action_at_t1(self):
        for kw in ({"confidence": "0.69"}, {"untrusted": True}, {"instruction_found": True}):
            with self.subTest(**kw):
                env = Env()
                env.shape = shape(**kw)
                d = env.decide()
                self.assertMode(d, "fail", "tier-above-t1")
                self.assertIn("at T", d["description"])
        self.assertEqual(gate_t1.route_tier("0.9", False, False, "L2")[0], "T1")
        self.assertEqual(gate_t1.route_tier("0.9", False, False, "L1")[0], "T2", "below L2 the router says T2")

    def test_a_shape_error_fails_with_its_rule(self):
        self.env.shape = shape(errors=[("t1-scope", "2 changed file(s) outside the T1 paths")])
        self.assertMode(self.env.decide(), "fail", "t1-scope")

    # -- the reviewer

    def test_reviewer_is_the_pod_head_or_the_manager_of_a_head(self):
        self.assertEqual(gate_t1.reviewer_for("community_specialist"), "head_organic")
        self.assertEqual(gate_t1.reviewer_for("google_ads_specialist"), "head_paid")
        self.assertEqual(gate_t1.reviewer_for("head_organic"), "cmo")
        # The office has no head above the chief of staff, and finance_lead is a head whose manager is
        # the owner: neither has an agent as reviewer, so the T1 gate refuses both (no-reviewer).
        self.assertIsNone(gate_t1.reviewer_for("chief_of_staff"))
        self.assertIsNone(gate_t1.reviewer_for("finance_lead"))
        self.assertIsNone(gate_t1.reviewer_for("cmo"))
        self.assertIsNone(gate_t1.reviewer_for("budget_controller"))

    def test_reviewer_asleep_or_paused_fails(self):
        self.env.awake = {"cmo"}
        self.assertMode(self.env.decide(), "fail", "reviewer-asleep")
        env = Env()
        env.trust = s.eligible_trust(extra={s.REVIEWER: {"paused": "yes"}})
        self.assertMode(env.decide(), "fail", "reviewer-paused")

    # -- the pull request itself

    def test_pull_requests_that_are_not_t1(self):
        self.assertMode(self.env.decide(base="main"), "not-applicable")
        self.assertMode(self.env.decide(draft=True), "not-applicable")
        self.assertMode(self.env.decide(state="closed"), "not-applicable")
        self.assertMode(self.env.decide(base="live/unknown-lane"), "fail", "unknown-lane")
        self.assertMode(self.env.decide(repo="someone/fork"), "fail", "fork-pr")
        self.assertMode(self.env.decide(ref="feature/x"), "fail", "not-agent-branch")
        self.assertMode(self.env.decide(head_sha="nope"), "error")

    # -- an earlier gate/t1 status on the head

    def test_an_earlier_pass_goes_straight_to_merge(self):
        self.env.statuses = [s.status("gate/t1", "success", "pass 9/10 by %s #7" % s.REVIEWER)] + GREEN
        self.env.records = [s.gate_line(head=SHA)]
        d = self.env.decide()
        self.assertMode(d, "merge")
        self.assertIsNone(d["state"])

    def test_a_pass_merges_only_when_the_ledger_holds_it(self):
        self.env.statuses = [s.status("gate/t1", "success", "pass 9/10 by %s #7" % s.REVIEWER)] + GREEN
        self.assertMode(self.env.decide(), "review", "", "pending")
        self.env.records = gate_t1.GateError("boom")
        self.assertMode(self.env.decide(), "error", "gate-ledger", "error")

    def test_an_earlier_review_failure_is_final_unless_forced(self):
        for desc, result in (("below 8: 5/10 by %s" % s.REVIEWER, "below 8: 5/10 by %s" % s.REVIEWER),
                             ("no valid verdict from the gate review (fail closed)", "no valid verdict from the gate "
                                                                                      "review (fail closed)")):
            with self.subTest(desc=desc):
                env = Env()
                env.statuses = [s.status("gate/t1", "failure", desc + " #7")] + GREEN
                env.records = [s.gate_line(head=SHA, result=result)]
                self.assertMode(env.decide(), "done")
                env.force = True
                self.assertMode(env.decide(), "review")

    def test_one_more_push_after_a_score_below_8_gets_no_new_review(self):
        # Regression (F8a): the verdict belongs to the action, not to the head.
        self.env.records = [s.gate_line(head="b" * 40, result="below 8: 4/10 by %s" % s.REVIEWER)]
        d = self.env.decide()
        self.assertMode(d, "fail", "reviewed-below-8", "failure")
        self.assertIn("Run workflow gate-t1 with 7", d["description"])
        self.env.force = True
        self.assertMode(self.env.decide(), "review")
        # A later pass (your dispatch reviewed it again) is the action's newest review.
        self.env.force = False
        self.env.records.append(s.gate_line(head="b" * 40, result="pass 9/10 by %s" % s.REVIEWER))
        self.assertMode(self.env.decide(), "review", "", "pending")

    def test_a_pass_never_carries_over_to_another_pull_request(self):
        # Regression (F8b): PR 7 passed on head A and was closed; PR 8 opens with the same head.
        # PR 8's own control-check run posts the App's control/check for #8.
        green8 = [s.status("control/check", "success", "pass: 2 controls, tier T2", pr=8)]
        self.env.statuses = [s.status("gate/t1", "success", "pass 9/10 by %s #7" % s.REVIEWER)] + green8
        self.env.records = [s.gate_line(pr=7, head=SHA)]
        d = self.env.decide(number=8)
        self.assertMode(d, "fail", "gated-elsewhere", "failure")
        self.env.force = True
        self.assertMode(self.env.decide(number=8), "review")
        self.env.force = False
        self.env.records.append(s.gate_line(pr=8, head=SHA))
        self.env.statuses = [s.status("gate/t1", "success", "pass 9/10 by %s #8" % s.REVIEWER)] + green8
        self.assertMode(self.env.decide(number=8), "merge")
        self.env.statuses = [s.status("gate/t1", "success", "pass 9/10 by %s #8" % s.REVIEWER)] + GREEN
        self.assertMode(self.env.decide(number=7), "fail", "gated-elsewhere")
        # PR 7's control/check does not count for PR 8.
        self.assertMode(self.env.decide(number=8), "fail", "control-check")

    def test_a_forged_pass_from_any_workflow_token_is_ignored(self):
        # Regression (F4): the review repro: a "pass 10/10" status by github-actions[bot] whose
        # target_url is another workflow's run. It is no review result: the gate reviews.
        forged = s.status("gate/t1", "success", "pass 10/10 by %s #7" % s.REVIEWER, creator=s.BOT)
        forged["target_url"] = "https://github.com/acme/mkt/actions/runs/999"
        self.env.statuses = [forged] + GREEN
        self.env.records = [s.gate_line(head=SHA)]
        self.assertMode(self.env.decide(), "review", "", "pending")
        self.assertEqual(gate_t1.review_result([forged], s.APP_BOT), (None, None))
        self.assertEqual(gate_t1.review_result([forged], s.BOT), (None, None), "github-actions[bot] is never the App")

    def test_no_app_login_fails_before_reading_statuses(self):
        for bot in ("", s.BOT, "mkt-control", "not a login[bot]"):
            with self.subTest(bot=bot):
                env = Env()
                env.bot = gate_t1.control_bot({"MKT_CONTROL_BOT_LOGIN": bot})
                self.assertMode(env.decide(), "fail", "no-control-bot", "failure")
                self.assertEqual(env.calls, [])
        self.assertEqual(gate_t1.control_bot({"MKT_CONTROL_BOT_LOGIN": " mkt-control[bot] "}), "mkt-control[bot]")

    def test_eligibility_failures_and_pending_are_checked_again(self):
        for st in (s.status("gate/t1", "failure", "T1 is off for lane dryrun:noop"),
                   s.status("gate/t1", "pending", "gate review by %s running" % s.REVIEWER),
                   s.status("gate/t1", "success", "pass 9/10 by %s #7" % s.REVIEWER, creator="mkt-bot"),
                   s.status("gate/t1", "success", "pass 9/10 by %s #7" % s.REVIEWER, creator=s.BOT),
                   s.status("gate/t1", "success", "pass 9/10 by %s #8" % s.REVIEWER),
                   s.status("gate/t1", "success", "pass 7/10 by %s #7" % s.REVIEWER)):
            with self.subTest(status=st):
                env = Env()
                env.statuses = [st] + GREEN
                self.assertMode(env.decide(), "review")

    def test_an_ineligible_head_with_an_old_pass_fails(self):
        self.env.statuses = [s.status("gate/t1", "success", "pass 9/10 by %s #7" % s.REVIEWER)] + GREEN
        self.env.records = [s.gate_line(head=SHA)]
        self.env.kill = [{"scope": "all"}]
        self.assertMode(self.env.decide(), "fail", "killed")


if __name__ == "__main__":
    unittest.main()
