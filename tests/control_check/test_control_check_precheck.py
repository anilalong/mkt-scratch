"""scripts/control/precheck.py: the deterministic control-check rules (docs/CONTRACTS.md section 16.5)
on temporary pull requests, and its pure helpers."""

import datetime
import json
import os
import sys
import unittest

from tests.checks.gitrepo import DATE, TempRepo, card_text
from tests.control_check.support import (
    BRIEF, CONTROL, MAKE, ROOT, SHEET, PullRequest, good_brief, good_card, rules,
)
from tests.control_lib.fakes import FakeGh

sys.path.insert(0, os.path.join(ROOT, "scripts"))

from control import precheck  # noqa: E402

CARD = "cards/%s.md" % BRIEF
# MKT_CONTROL_BOT_LOGIN: the overturn history counts only statuses this login created.
APP_BOT = "mkt-control[bot]"
BRIEF_PATH = "briefs/%s.md" % BRIEF


def tearDownModule():
    TempRepo.cleanup_template()


class PrecheckRepoTest(unittest.TestCase):
    def setUp(self):
        self.pr = PullRequest()
        self.pr.on_main({BRIEF_PATH: good_brief()})

    def tearDown(self):
        self.pr.close()

    def assertMode(self, mode, state, **kw):
        code, out, res, outs, out_dir = self.pr.precheck(**kw)
        self.assertEqual(code, 0, out)
        self.assertEqual(res["mode"], mode, out)
        self.assertEqual(res["state"], state)
        self.assertEqual(outs["mode"], mode)
        self.assertEqual(outs["needs_model"], "true" if mode == "review" else "false")
        return res, out, out_dir

    # Short circuits.

    def test_owner_pr_is_not_applicable(self):
        self.pr.open({"scripts/x.sh": "#!/bin/bash\necho changed\n"}, branch="owner/scripts")
        res, out, out_dir = self.assertMode("not-applicable", "success")
        self.assertEqual(res["reason"], "not applicable (owner PR)")
        self.assertEqual(res["description"], "not applicable (owner PR)")
        self.assertFalse(os.path.exists(os.path.join(out_dir, "bundle")))
        self.assertFalse(os.path.exists(os.path.join(out_dir, "vars.json")))

    def test_owner_pr_with_pii_is_still_not_applicable(self):
        self.pr.open({"drafts/a.md": "mail jane.doe@acme-corp.com\n"}, branch="feature/x")
        self.assertMode("not-applicable", "success")

    def test_overturned_label_passes_without_checks(self):
        # The owner's labeled event: the overturn is for the head of that event.
        self.pr.open({CARD: "not a card\n", "drafts/a.md": "mail jane.doe@acme-corp.com\n"})
        res, out, _ = self.assertMode("overturned", "success", labels=("T2", "overturned"), action="labeled",
                                      extra_env={"EVENT_LABEL": "overturned"})
        self.assertEqual(res["description"], "overturned by owner")
        self.assertEqual(res["findings"], [])

    def test_overturned_label_does_not_pass_a_later_push(self):
        # Regression (security F2, roadmap F1): after an overturn, a new commit on the same pull
        # request with an email and an unknown claim passed with no checks.
        self.pr.open({CARD: good_card(), "drafts/hero.md": "Hero copy citing C-1.\n"})
        self.pr.repo.write("drafts/hero.md", "Hero copy citing C-99. Write to jane.doe@acme-widgets.io\n")
        self.pr.repo.commit("refresh after the overturn")
        for action, label in (("synchronize", ""), ("labeled", "friday-batch"), ("reopened", "")):
            with self.subTest(action=action):
                res, _out, _d = self.assertMode("block", "failure", labels=("T2", "overturned"), action=action,
                                                extra_env={"EVENT_LABEL": label})
                self.assertEqual(sorted(rules(res, "block")), ["claim-not-on-sheet", "pii-found"])
                self.assertIn("overturn-stale", rules(res, "warn"))

    def test_another_label_event_is_not_an_overturn(self):
        self.pr.open({CARD: good_card(), "drafts/a.md": "mail jane.doe@acme-corp.com\n"})
        res, _o, _d = self.assertMode("block", "failure", labels=("T2", "overturned"), action="labeled",
                                      extra_env={"EVENT_LABEL": "T2"})
        self.assertIn("pii-found", rules(res, "block"))

    def test_closed_does_nothing(self):
        self.pr.open({CARD: good_card()})
        code, out, res, outs, _ = self.pr.precheck(action="closed")
        self.assertEqual(code, 0, out)
        self.assertEqual(res["mode"], "closed")
        self.assertEqual(outs["state"], "none")

    def test_fork_fails(self):
        self.pr.open({CARD: good_card()})
        res, out, _ = self.assertMode("block", "failure", extra_env={"HEAD_REPO": "someone/fork",
                                                                       "GITHUB_REPOSITORY": "acme/mkt"})
        self.assertEqual(rules(res), ["fork-pr"])

    def test_fork_outside_claude_is_not_an_owner_pr(self):
        # Regression (security F5): a fork PR from a branch outside claude/ got "not applicable
        # (owner PR)" before the fork rule ran.
        self.pr.open({CARD: good_card(), "drafts/hero.md": "Mail jane.doe@acme-widgets.io (C-99).\n"},
                     branch="feature")
        res, _o, _d = self.assertMode("block", "failure", extra_env={"HEAD_REPO": "stranger/fork",
                                                                      "GITHUB_REPOSITORY": "acme/mkt"})
        self.assertEqual(rules(res), ["fork-pr"])

    def test_unknown_head_repository_fails_closed(self):
        # A deleted fork has head.repo null, so HEAD_REPO arrives empty.
        for branch in ("feature/y", MAKE):
            with self.subTest(branch=branch):
                self.pr.open({"drafts/n.md": "note %s\n" % branch}, branch=branch)
                res, _o, _d = self.assertMode("block", "failure", extra_env={"HEAD_REPO": ""})
                self.assertEqual(rules(res), ["fork-pr"])
                self.assertIn("unknown", res["findings"][0]["note"])
        res, _o, _d = self.assertMode("block", "failure", extra_env={"GITHUB_REPOSITORY": ""})
        self.assertEqual(rules(res), ["fork-pr"])

    # The control-plane switch MKT_CONTROL_ENABLED (docs/CONTRACTS.md 16.2).

    def test_switch_off_fails_an_agent_pr_without_any_rule(self):
        self.pr.open({CARD: good_card(), "drafts/a.md": "mail jane.doe@acme-corp.com (C-99)\n"})
        for value in ("", "false", "TRUE", "True", " true", "true\n", "1", "yes"):
            with self.subTest(value=value):
                code, out, res, outs, out_dir = self.pr.precheck(extra_env={"MKT_CONTROL_ENABLED": value})
                self.assertEqual(code, 0, out)
                self.assertEqual((res["mode"], res["state"]), ("disabled", "failure"))
                self.assertEqual(res["description"], "control plane not enabled yet")
                self.assertEqual(res["findings"], [], "no rule ran")
                self.assertEqual(outs, {"mode": "disabled", "needs_model": "false", "state": "failure",
                                        "enabled": "false", "report": "false"})
                self.assertFalse(os.path.exists(os.path.join(out_dir, "bundle")))
                self.assertFalse(os.path.exists(os.path.join(out_dir, "vars.json")))

    def test_switch_on_only_for_exactly_true_and_unset_is_off(self):
        self.pr.open({CARD: good_card()})
        code, out, res, outs, _ = self.pr.precheck(extra_env={"MKT_CONTROL_ENABLED": "true"})
        self.assertEqual((res["mode"], outs["enabled"], outs["needs_model"]), ("review", "true", "true"))
        code, out, res, outs, _ = self.pr.precheck(extra_env={"MKT_CONTROL_ENABLED": None})
        self.assertEqual((res["mode"], outs["enabled"], outs["needs_model"]), ("disabled", "false", "false"))

    def test_switch_off_keeps_owner_prs_not_applicable(self):
        self.pr.open({"scripts/x.sh": "#!/bin/bash\necho changed\n"}, branch="owner/scripts")
        res, _o, _d = self.assertMode("not-applicable", "success", extra_env={"MKT_CONTROL_ENABLED": "false"})
        self.assertEqual(res["description"], "not applicable (owner PR)")
        self.assertFalse(res["enabled"])

    def test_switch_off_keeps_the_fork_rule_first(self):
        self.pr.open({CARD: good_card()})
        code, out, res, outs, _ = self.pr.precheck(extra_env={"MKT_CONTROL_ENABLED": "",
                                                              "HEAD_REPO": "someone/fork"})
        self.assertEqual((res["mode"], rules(res)), ("block", ["fork-pr"]))
        # enabled=false keeps the ledger job, and so the App token, off.
        self.assertEqual(outs["enabled"], "false")

    def test_switch_off_overturn_does_not_pass(self):
        self.pr.open({CARD: good_card()})
        code, out, res, outs, _ = self.pr.precheck(labels=("T2", "overturned"), action="labeled",
                                                  extra_env={"MKT_CONTROL_ENABLED": "",
                                                             "EVENT_LABEL": "overturned"})
        self.assertEqual(res["mode"], "disabled")

    def test_switch_off_closed_still_does_nothing(self):
        self.pr.open({CARD: good_card()})
        code, out, res, outs, _ = self.pr.precheck(action="closed", extra_env={"MKT_CONTROL_ENABLED": ""})
        self.assertEqual((res["mode"], outs["enabled"]), ("closed", "false"))

    def test_same_repository_owner_pr_still_not_applicable(self):
        self.pr.open({"drafts/a.md": "x\n"}, branch="owner/x")
        self.assertMode("not-applicable", "success", extra_env={"HEAD_REPO": "ACME/mkt"})

    def test_no_changes_is_not_applicable(self):
        self.pr.repo.branch(MAKE)
        self.pr.repo.commit("empty")
        res, _, _ = self.assertMode("not-applicable", "success")
        self.assertEqual(res["reason"], "not applicable (no changed files)")

    # Deterministic blocks skip the model.

    def test_pii_blocks(self):
        self.pr.open({CARD: good_card(), "drafts/hero.md": "Line one.\nCall +1 415 555 0100 now.\n"})
        res, out, out_dir = self.assertMode("block", "failure")
        f = [x for x in res["findings"] if x["rule"] == "pii-found"][0]
        self.assertEqual((f["file"], f["line"], f["severity"], f["control"]),
                         ("drafts/hero.md", 2, "block", "compliance_policy_reviewer"))
        self.assertNotIn("415", json.dumps(res))
        self.assertNotIn("415", out)
        self.assertTrue(res["description"].startswith("block: pii-found"))
        self.assertLessEqual(len(res["description"]), 140)
        self.assertFalse(os.path.exists(os.path.join(out_dir, "vars.json")))

    def test_binary_draft_blocks(self):
        # Regression (security F1): a NUL byte or one invalid UTF-8 byte made the draft "binary",
        # so the PII and claim rules skipped it and the model was told to review it by path only.
        text = "Call jane.doe@acme-widgets.io or +1 415 555 0134. Trusted by 10,000 teams (C-99).\n"
        cases = {"nul first": b"\x00\n" + text.encode(), "0xff first": b"\xff\n" + text.encode(),
                 "nul late": ("x" * 9000 + "\n").encode() + b"\x00" + text.encode()}
        for name, data in cases.items():
            with self.subTest(case=name):
                pr = PullRequest()
                try:
                    pr.on_main({BRIEF_PATH: good_brief()})
                    pr.open({CARD: good_card()})
                    with open(os.path.join(pr.repo.path, "drafts", "hero.md"), "wb") as f:
                        f.write(data)
                    pr.repo.commit("binary draft")
                    code, out, res, outs, out_dir = pr.precheck()
                    self.assertEqual((res["mode"], res["state"]), ("block", "failure"), out)
                    f = [x for x in res["findings"] if x["rule"] == "binary-in-text-path"]
                    self.assertEqual([(x["file"], x["severity"], x["control"]) for x in f],
                                     [("drafts/hero.md", "block", "compliance_policy_reviewer")])
                    self.assertFalse(os.path.exists(os.path.join(out_dir, "vars.json")))
                finally:
                    pr.close()

    def test_binary_anywhere_under_a_doer_text_path_blocks(self):
        for path in ("memory/proposals/05-x.md", "actions/%s.json" % BRIEF, "inputs/untrusted/2026-10-20/a.txt",
                     "briefs/B-2026w43-09.md", "plan/2026-w43.md"):
            with self.subTest(path=path):
                pr = PullRequest()
                try:
                    pr.open({})
                    full = os.path.join(pr.repo.path, *path.split("/"))
                    os.makedirs(os.path.dirname(full), exist_ok=True)
                    with open(full, "wb") as f:
                        f.write(b"ok\x00\n")
                    pr.repo.commit("binary")
                    code, out, res, outs, _d = pr.precheck()
                    self.assertEqual(rules(res, "block"), ["binary-in-text-path"], out)
                finally:
                    pr.close()

    def test_binary_card_gets_both_findings(self):
        self.pr.open({})
        with open(os.path.join(self.pr.repo.path, "cards", "%s.md" % BRIEF), "wb") as f:
            f.write(good_card().encode() + b"\xfe")
        self.pr.repo.commit("bad card")
        res, _o, _d = self.assertMode("block", "failure")
        self.assertEqual(sorted(set(rules(res, "block"))), ["binary-in-text-path", "card-invalid"])

    def test_pii_in_a_card_is_reported_once(self):
        self.pr.open({CARD: good_card(body_extra="\ncontact jane.doe@acme-corp.com\n")})
        res, _, _ = self.assertMode("block", "failure")
        self.assertIn("pii-found", rules(res))
        self.assertFalse(any(f["rule"] == "card-invalid" and f["note"].startswith("PII") for f in res["findings"]))

    def test_bad_card_blocks(self):
        bad = good_card().replace("pii_scan: clean\n", "")
        self.pr.open({CARD: bad})
        res, _, _ = self.assertMode("block", "failure")
        notes = [f["note"] for f in res["findings"] if f["rule"] == "card-invalid"]
        self.assertTrue(any("pii_scan" in n for n in notes), notes)

    def test_card_with_wrong_action_hash_blocks(self):
        self.pr.open({CARD: good_card(action_hash="a" * 64)})
        res, _, _ = self.assertMode("block", "failure")
        self.assertIn("card-invalid", rules(res))

    def test_recomputed_tier_above_label_blocks(self):
        # Brief T2, confidence 0.5: the router raises one tier to T3.
        self.pr.open({CARD: good_card(confidence="0.5")})
        res, _, _ = self.assertMode("block", "failure", labels=("T2",))
        self.assertEqual(rules(res, "block"), ["tier-above-label"])
        self.assertEqual(res["recomputed_tier"], "T3")
        self.assertEqual(res["cards"][0]["floor"], "T2")

    def test_recomputed_tier_within_a_t3_label_passes(self):
        self.pr.open({CARD: good_card(confidence="0.5")})
        res, _, _ = self.assertMode("review", "pending", labels=("T2", "T3"))
        self.assertEqual(res["pr_tier"], "T3")

    def test_brief_tier_is_the_higher_of_head_and_base(self):
        # The pull request lowers its brief to T0; the base still says T3.
        self.pr.on_main({BRIEF_PATH: good_brief(tier="T3")})
        self.pr.open({BRIEF_PATH: good_brief(tier="T0"), CARD: good_card(tier="T0")})
        res, _, _ = self.assertMode("block", "failure", labels=("T2",))
        self.assertEqual(res["cards"][0]["floor"], "T3")
        self.assertIn("tier-above-label", rules(res))

    def test_a_card_below_its_brief_tier_blocks(self):
        # Regression (F6): the brief on main says T3 (you act by hand); the doer's card says T2,
        # which ship-<slug> would run on your merge. The card never lowers the brief.
        self.pr.on_main({BRIEF_PATH: good_brief(tier="T3")})
        self.pr.open({CARD: good_card(tier="T2")})
        res, _, _ = self.assertMode("block", "failure", labels=("T3",))
        self.assertEqual(rules(res, "block"), ["card-below-brief"])
        f = [x for x in res["findings"] if x["rule"] == "card-below-brief"][0]
        self.assertEqual((f["control"], f["file"]), ("compliance_policy_reviewer", CARD))
        self.assertIn("hitl_tier T3", f["note"])

    def test_a_card_at_or_above_its_brief_tier_passes_that_rule(self):
        self.pr.on_main({BRIEF_PATH: good_brief(tier="T2")})
        self.pr.open({CARD: good_card(tier="T3")})
        res, _, _ = self.assertMode("review", "pending", labels=("T3",))
        self.assertNotIn("card-below-brief", rules(res))

    def test_no_tier_label_counts_as_t2(self):
        self.pr.open({CARD: good_card()})
        res, _, _ = self.assertMode("review", "pending", labels=())
        self.assertEqual((res["pr_tier"], res["pr_tier_from_label"]), ("T2", False))

    def test_unknown_claim_id_blocks(self):
        self.pr.open({CARD: good_card(), "drafts/hero.md": "Fast.\nUsed by many (C-7).\n"})
        res, _, _ = self.assertMode("block", "failure")
        f = [x for x in res["findings"] if x["rule"] == "claim-not-on-sheet"][0]
        self.assertEqual((f["file"], f["line"], f["control"]), ("drafts/hero.md", 2, "claims_fact_checker"))
        self.assertIn("C-7", f["note"])

    def test_expired_and_withdrawn_claims_block(self):
        self.pr.open({CARD: good_card(), "drafts/hero.md": "C-2 and C-3.\n", "actions/%s.txt" % BRIEF: "C-04 ok\n"})
        res, _, _ = self.assertMode("block", "failure")
        self.assertEqual(sorted(rules(res, "block")), ["claim-expired", "claim-withdrawn"])
        self.assertEqual(sorted(res["claims"]["used"]), ["C-2", "C-3", "C-4"])

    def test_claims_outside_drafts_and_actions_are_not_checked(self):
        self.pr.open({CARD: good_card(body_extra="\nC-99 proposed in memory/proposals\n"),
                      "memory/proposals/05-%s.md" % BRIEF: "Propose C-99.\n"})
        self.assertMode("review", "pending")

    def test_missing_sheet_blocks_every_claim(self):
        self.pr.open({CARD: good_card(), "drafts/hero.md": "C-1\n"})
        res, _, _ = self.assertMode("block", "failure", claims=False)
        self.assertEqual(sorted(rules(res)), ["claim-not-on-sheet", "claims-sheet-unavailable"])

    def test_missing_sheet_without_claims_passes(self):
        self.pr.open({CARD: good_card(), "drafts/hero.md": "No numbers here.\n"})
        self.assertMode("review", "pending", claims=False)

    # Review mode.

    def test_clean_pull_request_needs_the_model(self):
        self.pr.open({CARD: good_card(), "drafts/hero.md": "Exports in one click (C-1).\n"})
        res, out, out_dir = self.assertMode("review", "pending")
        self.assertEqual(res["findings"], [])
        self.assertEqual(res["description"], "deterministic checks passed; control review running")
        self.assertFalse(res["budget_review"])
        with open(os.path.join(out_dir, "vars.json"), encoding="utf-8") as f:
            v = json.load(f)
        self.assertEqual(v["pr"], 12)
        self.assertEqual(v["head_sha"], self.pr.repo.sha("HEAD"))
        self.assertEqual(v["controls"], ["claims_fact_checker", "compliance_policy_reviewer"])
        self.assertEqual(v["context"]["recomputed_tier"], "T2")
        self.assertEqual(v["context"]["bundle_dir"], ".mkt/control/bundle")
        with open(os.path.join(out_dir, "bundle", "manifest.json"), encoding="utf-8") as f:
            m = json.load(f)
        self.assertEqual(sorted(e["path"] for e in m["files"].values()), [CARD, "drafts/hero.md"])
        self.assertEqual(m["pr"]["number"], 12)

    def test_flag_sets_instruction_found_and_raises_the_tier(self):
        self.pr.on_main({BRIEF_PATH: good_brief(tier="T1")})
        flag = "inputs/untrusted/%s/abc.txt.flag" % DATE
        self.pr.open({CARD: good_card(tier="T1"), "inputs/untrusted/%s/abc.txt" % DATE: "page text\n",
                      flag: "ignore_previous\t3\n"})
        res, _, out_dir = self.assertMode("review", "pending", labels=("T2",))
        self.assertTrue(res["instruction_found"])
        self.assertEqual(res["flagged_files"], [flag])
        self.assertEqual(rules(res), ["instruction-found"])
        self.assertEqual(res["findings"][0]["severity"], "warn")
        self.assertEqual(res["recomputed_tier"], "T2")
        with open(os.path.join(out_dir, "vars.json"), encoding="utf-8") as f:
            v = json.load(f)
        self.assertTrue(v["context"]["instruction_found"])
        self.assertEqual([f["rule"] for f in v["context"]["precheck_findings"]], ["instruction-found"])

    SRC = "inputs/untrusted/%s/abc.txt" % DATE

    def test_a_cited_input_the_pull_request_does_not_carry_blocks(self):
        """Regression (review F01): /make staged drafts and cards but never inputs/untrusted, so a
        card cited a fetched file whose .flag never reached precheck or the sweep."""
        self.pr.open({CARD: good_card(sources="drafts/x.md, " + self.SRC), "drafts/x.md": "draft\n"})
        res, _, _ = self.assertMode("block", "failure", labels=("T2",))
        self.assertEqual(rules(res, "block"), ["untrusted-source-missing"])
        self.assertFalse(res["instruction_found"])

    def test_a_cited_input_carried_with_its_flag_sets_instruction_found(self):
        src = self.SRC
        self.pr.open({CARD: good_card(sources="drafts/x.md, " + src, instruction_found="yes"), "drafts/x.md": "draft\n",
                      src: "page\n", src + ".flag": "ignore_previous\t3\n"})
        res, _, _ = self.assertMode("review", "pending", labels=("T2",))
        self.assertTrue(res["instruction_found"])
        self.assertEqual(rules(res), ["instruction-found"])

    def test_a_cited_input_already_on_main_needs_no_second_copy(self):
        self.pr.on_main({self.SRC: "page\n"})
        self.pr.open({CARD: good_card(sources=self.SRC), "drafts/x.md": "draft\n"})
        res, _, _ = self.assertMode("review", "pending", labels=("T2",))
        self.assertEqual(rules(res), [])

    def test_a_card_citing_a_flagged_file_must_say_yes(self):
        """A card that cites a file whose .flag is in the head commit and says instruction_found
        no fails validation (CONTRACTS.md section 6 item 7), also when the flag is on main."""
        self.pr.on_main({self.SRC: "page\n", self.SRC + ".flag": "ignore_previous\t3\n"})
        self.pr.open({CARD: good_card(sources=self.SRC), "drafts/x.md": "draft\n"})
        res, _, _ = self.assertMode("block", "failure", labels=("T2",))
        self.assertIn("card-invalid", rules(res, "block"))
        notes = [f["note"] for f in res["findings"] if f["rule"] == "card-invalid"]
        self.assertTrue(any(".flag" in n for n in notes), notes)

    def test_instruction_found_below_t2_is_invalid(self):
        self.pr.open({CARD: good_card(instruction_found="yes", tier="T1"), "drafts/x.md": "draft\n"})
        res, _, _ = self.assertMode("block", "failure", labels=("T2",))
        self.assertIn("card-invalid", rules(res, "block"))

    def test_the_card_agent_must_own_the_brief(self):
        """Regression (review F04): nothing bound a card's agent to its brief's owner, so scorecard
        credit and blame followed whatever agent the card named."""
        self.pr.open({CARD: card_text(BRIEF, "head_analytics")})
        res, _, _ = self.assertMode("block", "failure", labels=("T2",))
        self.assertEqual(rules(res, "block"), ["card-owner"])
        self.assertIn("positioning_messaging_specialist", res["findings"][0]["note"])
        self.assertEqual(res["cards"][0]["brief_owner"], "positioning_messaging_specialist")

    def test_a_rerun_card_must_be_the_brief_owners_too(self):
        self.pr.open({"cards/%s-r1.md" % BRIEF: card_text(BRIEF, "head_analytics")},
                     branch="claude/rerun/%s/%s" % (DATE, BRIEF))
        res, _, _ = self.assertMode("block", "failure", labels=("T2",))
        self.assertIn("card-owner", rules(res, "block"))

    def test_a_pull_request_cannot_reassign_the_brief_to_match_its_card(self):
        moved = good_brief().replace("owner: positioning_messaging_specialist", "owner: head_analytics")
        self.pr.open({CARD: card_text(BRIEF, "head_analytics"), BRIEF_PATH: moved})
        res, _, _ = self.assertMode("block", "failure", labels=("T2",))
        self.assertIn("card-owner", rules(res, "block"))

    def test_a_card_for_a_brief_only_in_the_pull_request_uses_that_owner(self):
        bid = "B-2026w43-07"
        brief = good_brief().replace(BRIEF, bid)
        self.pr.open({"briefs/%s.md" % bid: brief, "cards/%s.md" % bid: card_text(bid, "head_analytics")})
        res, _, _ = self.assertMode("block", "failure", labels=("T2",))
        self.assertIn("card-owner", rules(res, "block"))

    def test_budget_cap_with_money_adds_the_budget_controller(self):
        self.pr.on_main({BRIEF_PATH: good_brief(budget="200 USD per month for the creator test")})
        self.pr.open({CARD: good_card()})
        res, _, out_dir = self.assertMode("review", "pending")
        self.assertTrue(res["budget_review"])
        self.assertEqual(res["budget_briefs"], [BRIEF])
        with open(os.path.join(out_dir, "vars.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["controls"],
                             ["claims_fact_checker", "compliance_policy_reviewer", "budget_controller"])

    def test_zero_budget_needs_no_budget_controller(self):
        self.pr.on_main({BRIEF_PATH: good_brief(budget="$0, no paid spend in Foundation")})
        self.pr.open({CARD: good_card()})
        res, _, _ = self.assertMode("review", "pending")
        self.assertFalse(res["budget_review"])

    def test_missing_brief_is_a_warning(self):
        other = "B-2026w43-02"
        self.pr.open({"cards/%s.md" % other: good_card().replace(BRIEF, other)})
        res, _, _ = self.assertMode("review", "pending")
        self.assertEqual(rules(res), ["brief-missing"])

    def test_output_holds_no_file_content(self):
        secret = "UNIQUE-DRAFT-TEXT-1234"
        self.pr.open({CARD: good_card(), "drafts/hero.md": secret + " C-77\n"})
        code, out, res, _o, _d = self.pr.precheck()
        self.assertNotIn(secret, out)
        self.assertNotIn(secret, json.dumps(res))


class PrecheckLiveTest(unittest.TestCase):
    """--live and --post against a fake gh."""

    def setUp(self):
        self.pr = PullRequest()
        self.pr.on_main({BRIEF_PATH: good_brief()})

    def tearDown(self):
        self.pr.close()

    def routes(self, labels, events=(), statuses=()):
        head = self.pr.repo.sha("HEAD")
        return [
            {"method": "POST", "path": "repos/acme/mkt/statuses/" + head, "status": 201, "body": {"id": 1}},
            {"method": "GET", "path": "repos/acme/mkt/pulls/12", "body": {"number": 12, "labels":
                                                                          [{"name": n} for n in labels]}},
            {"method": "GET", "path": "repos/acme/mkt/issues/12/events", "pages": [list(events)]},
            {"method": "GET", "path": "repos/acme/mkt/commits/%s/statuses" % head, "pages": [list(statuses)]},
        ]

    @staticmethod
    def status(state, description, creator=APP_BOT, t="2026-10-20T09:00:00Z", pr=12):
        # The App's copy ends with " #<pr>" (check_copy.copy_status); the test pull request is #12.
        desc = description if pr is None else "%s #%d" % (description, pr)
        return {"context": "control/check", "state": state, "description": desc, "created_at": t,
                "creator": {"login": creator}}

    def run_live(self, routes, owner="owner-login", payload_labels=("T2",), action="synchronize", label="",
                 control_bot=APP_BOT):
        with FakeGh(routes) as f:
            env = dict(f.vars())
            env["MKT_OWNER_LOGIN"] = owner
            env["MKT_CONTROL_BOT_LOGIN"] = control_bot
            env["RUN_URL"] = "https://github.com/acme/mkt/actions/runs/7"
            env["EVENT_LABEL"] = label
            code, out, res, outs, _ = self.pr.precheck(labels=payload_labels, extra_env=env, action=action,
                                                       args=("--live", "--post"))
            return code, out, res, f.calls()

    def statuses(self, calls):
        return [(c["body"]["state"], c["body"]["description"]) for c in calls if "/statuses/" in c["path"]]

    def test_pending_first_then_the_result(self):
        self.pr.open({CARD: good_card(), "drafts/a.md": "mail jane.doe@acme-corp.com\n"})
        code, out, res, calls = self.run_live(self.routes(["T2"]))
        self.assertEqual(code, 0, out)
        st = self.statuses(calls)
        self.assertEqual(st[0], ("pending", "control-check running"))
        self.assertEqual(st[-1][0], "failure")
        self.assertTrue(st[-1][1].startswith("block: pii-found"))
        post = [c for c in calls if "/statuses/" in c["path"]][-1]["body"]
        self.assertEqual(post["context"], "control/check")
        self.assertEqual(post["target_url"], "https://github.com/acme/mkt/actions/runs/7")

    def test_switch_off_posts_the_off_failure_and_reads_nothing_else(self):
        self.pr.open({CARD: good_card(), "drafts/a.md": "mail jane.doe@acme-corp.com\n"})
        with FakeGh(self.routes(["T2"])) as f:
            env = dict(f.vars(), MKT_CONTROL_ENABLED="", RUN_URL="https://github.com/acme/mkt/actions/runs/7")
            code, out, res, outs, _ = self.pr.precheck(extra_env=env, args=("--live", "--post"))
            calls = f.calls()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.statuses(calls), [("pending", "control-check running"),
                                                ("failure", "control plane not enabled yet")])
        self.assertEqual([c["method"] for c in calls], ["POST", "POST"], "no label, event or status read")

    def test_labels_come_from_the_api(self):
        # The payload has no labels (the labels were added after the opened event).
        self.pr.open({CARD: good_card(confidence="0.5")})
        code, out, res, calls = self.run_live(self.routes(["T3"]), payload_labels=())
        self.assertEqual(res["labels"], ["T3"])
        self.assertEqual(res["mode"], "review")
        self.assertEqual(self.statuses(calls)[-1][0], "pending")

    def test_overturn_by_the_owner_counts(self):
        self.pr.open({CARD: "broken\n"})
        events = [{"event": "labeled", "label": {"name": "overturned"}, "actor": {"login": "Owner-Login"}}]
        blocked = [self.status("failure", "block: card-invalid (1 finding)")]
        code, out, res, calls = self.run_live(self.routes(["T2", "overturned"], events, blocked),
                                              action="labeled", label="overturned")
        self.assertEqual(res["mode"], "overturned")
        self.assertEqual(self.statuses(calls)[-1], ("success", "overturned by owner"))

    def test_overturn_stays_on_its_head_for_later_events(self):
        # A later label event on the same head: this head already carries the overturn status.
        self.pr.open({CARD: "broken\n"})
        events = [{"event": "labeled", "label": {"name": "overturned"}, "actor": {"login": "owner-login"}}]
        history = [self.status("success", "overturned by owner", t="2026-10-20T10:00:00Z"),
                   self.status("failure", "block: card-invalid (1 finding)")]
        code, out, res, calls = self.run_live(self.routes(["T2", "overturned", "friday-batch"], events, history),
                                              action="labeled", label="friday-batch")
        self.assertEqual(res["mode"], "overturned", out)

    def test_overturn_does_not_cover_a_new_head(self):
        # Regression (security F2, roadmap F1): the doer pushes after the overturn; the new head
        # has no overturn status of its own, so the full check runs and blocks.
        self.pr.open({CARD: good_card(), "drafts/hero.md": "fine text\n"})
        self.pr.repo.write("drafts/hero.md", "Mail jane.doe@acme-widgets.io. Trusted by 10,000 teams (C-99).\n")
        self.pr.repo.commit("pushed after the overturn")
        events = [{"event": "labeled", "label": {"name": "overturned"}, "actor": {"login": "owner-login"}}]
        code, out, res, calls = self.run_live(self.routes(["T2", "overturned"], events, []))
        self.assertEqual((res["mode"], res["state"]), ("block", "failure"))
        self.assertEqual(sorted(rules(res, "block")), ["claim-not-on-sheet", "pii-found"])
        self.assertIn("overturn-stale", rules(res, "warn"))
        self.assertEqual([st for st, _d in self.statuses(calls)], ["pending", "failure"])

    def test_overturn_needs_a_block_on_the_head(self):
        # The label arrives while the new head's check is still pending (no failure yet): an
        # overturn passes a block only, so the full check runs.
        self.pr.open({CARD: good_card(), "drafts/a.md": "mail jane.doe@acme-corp.com\n"})
        events = [{"event": "labeled", "label": {"name": "overturned"}, "actor": {"login": "owner-login"}}]
        pending = [self.status("pending", "control-check running")]
        code, out, res, calls = self.run_live(self.routes(["T2", "overturned"], events, pending),
                                              action="labeled", label="overturned")
        self.assertEqual(res["mode"], "block")
        self.assertIn("overturn-stale", rules(res, "warn"))

    def test_statuses_by_another_creator_do_not_count(self):
        self.pr.open({CARD: "broken\n"})
        events = [{"event": "labeled", "label": {"name": "overturned"}, "actor": {"login": "owner-login"}}]
        forged = [self.status("success", "overturned by owner", creator="mkt-bot")]
        code, out, res, calls = self.run_live(self.routes(["T2", "overturned"], events, forged))
        self.assertEqual(res["mode"], "block")
        forged = [self.status("failure", "block: x", creator="mkt-bot")]
        code, out, res, calls = self.run_live(self.routes(["T2", "overturned"], events, forged),
                                              action="labeled", label="overturned")
        self.assertEqual(res["mode"], "block")

    def test_github_actions_statuses_never_carry_an_overturn(self):
        # The latent bypass this change closes: the owner overturned an earlier head; a writer's
        # workflow on a side branch posts control/check success "overturned by owner" (or a
        # failure) as github-actions[bot] on a new head, then pushes that head to the pull request.
        # Only the mkt-control App's statuses count, so the full check runs.
        self.pr.open({CARD: "broken\n"})
        events = [{"event": "labeled", "label": {"name": "overturned"}, "actor": {"login": "owner-login"}}]
        forged = [self.status("success", "overturned by owner", creator="github-actions[bot]")]
        code, out, res, calls = self.run_live(self.routes(["T2", "overturned"], events, forged))
        self.assertEqual((res["mode"], res["state"]), ("block", "failure"), out)
        self.assertIn("overturn-stale", rules(res, "warn"))
        self.assertNotIn(("success", "overturned by owner"), self.statuses(calls))
        # The owner's labeled event on a head whose only failure is a github-actions[bot] one.
        forged = [self.status("failure", "block: x", creator="github-actions[bot]")]
        code, out, res, calls = self.run_live(self.routes(["T2", "overturned"], events, forged),
                                              action="labeled", label="overturned")
        self.assertEqual(res["mode"], "block", out)
        # A github-actions[bot] status newer than the App's failure does not hide it.
        history = [self.status("success", "pass: forged", creator="github-actions[bot]", t="2026-10-20T10:00:00Z"),
                   self.status("failure", "block: card-invalid (1 finding)")]
        code, out, res, calls = self.run_live(self.routes(["T2", "overturned"], events, history),
                                              action="labeled", label="overturned")
        self.assertEqual(res["mode"], "overturned", out)

    def test_app_statuses_of_another_pull_request_do_not_count(self):
        # Review finding: a status belongs to a commit, and the same commit can be the head of
        # another pull request (an owner-branch one gets "precheck not-applicable"). Only the
        # App's copies for this pull request (#12) start or carry an overturn.
        self.pr.open({CARD: "broken\n"})
        events = [{"event": "labeled", "label": {"name": "overturned"}, "actor": {"login": "owner-login"}}]
        other = [self.status("success", "overturned by owner", pr=13)]
        code, out, res, calls = self.run_live(self.routes(["T2", "overturned"], events, other))
        self.assertEqual(res["mode"], "block", out)
        self.assertIn("overturn-stale", rules(res, "warn"))
        for desc in ("overturned by owner", "overturned by owner #1", "overturned by owner #120"):
            unbound = [dict(self.status("success", "x"), description=desc)]
            with self.subTest(description=desc):
                code, out, res, calls = self.run_live(self.routes(["T2", "overturned"], events, unbound))
                self.assertEqual(res["mode"], "block", out)
        other = [self.status("failure", "block: card-invalid (1 finding)", pr=13)]
        code, out, res, calls = self.run_live(self.routes(["T2", "overturned"], events, other),
                                              action="labeled", label="overturned")
        self.assertEqual(res["mode"], "block", out)

    def test_the_app_login_is_compared_without_case(self):
        self.pr.open({CARD: "broken\n"})
        events = [{"event": "labeled", "label": {"name": "overturned"}, "actor": {"login": "owner-login"}}]
        blocked = [self.status("failure", "block: card-invalid (1 finding)", creator="MKT-Control[bot]")]
        code, out, res, calls = self.run_live(self.routes(["T2", "overturned"], events, blocked),
                                              action="labeled", label="overturned")
        self.assertEqual(res["mode"], "overturned", out)

    def test_no_overturn_without_the_app_login(self):
        # MKT_CONTROL_BOT_LOGIN unset, malformed or github-actions[bot]: no status is trusted, so
        # no overturn passes (fail closed) and the statuses are not even read.
        self.pr.open({CARD: "broken\n"})
        events = [{"event": "labeled", "label": {"name": "overturned"}, "actor": {"login": "owner-login"}}]
        blocked = [self.status("failure", "block: card-invalid (1 finding)", creator="github-actions[bot]"),
                   self.status("failure", "block: card-invalid (1 finding)")]
        for login in ("", "mkt-control", "github-actions[bot]", "GitHub-Actions[bot]"):
            with self.subTest(login=login):
                code, out, res, calls = self.run_live(self.routes(["T2", "overturned"], events, blocked),
                                                      action="labeled", label="overturned", control_bot=login)
                self.assertEqual(res["mode"], "block", out)
                self.assertIn("overturn-stale", rules(res, "warn"))
                self.assertIn("MKT_CONTROL_BOT_LOGIN is not set; no overturn passes until it is", res["notes"])
                self.assertEqual([c for c in calls if "/commits/" in c["path"]], [])

    def test_overturn_by_someone_else_does_not_count(self):
        self.pr.open({CARD: "broken\n"})
        events = [{"event": "labeled", "label": {"name": "overturned"}, "actor": {"login": "owner-login"}},
                  {"event": "unlabeled", "label": {"name": "overturned"}, "actor": {"login": "owner-login"}},
                  {"event": "labeled", "label": {"name": "overturned"}, "actor": {"login": "mkt-bot"}}]
        code, out, res, calls = self.run_live(self.routes(["T2", "overturned"], events),
                                              action="labeled", label="overturned")
        self.assertEqual(res["mode"], "block")
        self.assertIn("overturn-not-by-owner", rules(res, "warn"))
        self.assertIn("card-invalid", rules(res, "block"))

    def test_events_error_fails_closed(self):
        self.pr.open({CARD: good_card()})
        routes = self.routes(["T2", "overturned"])
        routes[2] = {"method": "GET", "path": "repos/acme/mkt/issues/12/events", "status": 404,
                     "body": {"message": "Not Found"}}
        code, out, res, calls = self.run_live(routes)
        self.assertEqual(code, 0, out)
        self.assertEqual(res["mode"], "review")
        self.assertIn("overturn-not-by-owner", rules(res))


class ClaimsSheetTest(unittest.TestCase):
    def test_template_sheet_is_available_and_empty(self):
        with open(os.path.join(ROOT, "control-state-layout", "control", "memory", "05-approved-claims.md"),
                  encoding="utf-8") as f:
            sheet = precheck.parse_claims_sheet(f.read())
        self.assertTrue(sheet["available"])
        self.assertEqual(sheet["approved"], {})

    def test_the_seed_states_the_format_the_parser_reads(self):
        """Every rule the seed of the sheet states holds for parse_claims_sheet and claim_status."""
        with open(os.path.join(ROOT, "control-state-layout", "control", "memory", "05-approved-claims.md"),
                  encoding="utf-8") as f:
            seed = f.read()
        for needle in ("`## Claims`", "`claim id`", "`C-007` is `C-7`", "`YYYY-MM-DD`", "up to and including that day",
                       "`none`", "mistyped date never expires", "starts with `Expired` or contains `withdrawn`",
                       "first column", "`ABC-12`", "approves nothing"):
            with self.subTest(needle=needle):
                self.assertIn(needle, seed)
        sheet = precheck.parse_claims_sheet(
            "## Notes\n\n### Claims\n\n| claim id |\n| --- |\n| C-50 |\n\n"
            "## CLAIMS\n\n| expiry | Claim ID | text |\n| :---: | --- | --- |\n"
            "| `2026-10-20` | `C-007` | a |\n| 2026/10/01 | C-8 | b |\n| none | C-9 | c |\n| 2026-01-01 | X-1 | d |\n"
            "| 2026-01-01 | C-10 |\n\n"
            "## Withdrawn claims\n\n| reason | id |\n| --- | --- |\n| C-9 | gone |\n")
        today = datetime.date(2026, 10, 20)
        self.assertEqual(precheck.claim_status(sheet, "C-7", today), "ok")              # through its expiry day
        self.assertEqual(precheck.claim_status(sheet, "C-7", datetime.date(2026, 10, 21)), "expired")
        self.assertEqual(precheck.claim_status(sheet, "C-8", today), "ok")              # a mistyped date never expires
        self.assertEqual(precheck.claim_status(sheet, "C-9", today), "withdrawn")       # no claim id column: the first
        self.assertEqual(precheck.claim_status(sheet, "C-10", today), "expired")
        self.assertEqual(precheck.claim_status(sheet, "C-50", today), "missing")        # ### does not start a section
        self.assertNotIn("X-1", json.dumps(sorted(sheet["approved"])))

    def test_placeholder_is_unavailable(self):
        sheet = precheck.parse_claims_sheet("<!-- placeholder: control/memory/05-approved-claims.md could not be "
                                            "read -->\n")
        self.assertFalse(sheet["available"])
        self.assertEqual(precheck.claim_status(sheet, "C-1", datetime.date(2026, 10, 20)), "missing")

    def test_statuses(self):
        sheet = precheck.parse_claims_sheet(SHEET)
        today = datetime.date(2026, 10, 20)
        self.assertEqual(precheck.claim_status(sheet, "C-1", today), "ok")
        self.assertEqual(precheck.claim_status(sheet, "C-001", today), "ok")
        self.assertEqual(precheck.claim_status(sheet, "C-2", today), "expired")
        self.assertEqual(precheck.claim_status(sheet, "C-3", today), "withdrawn")
        self.assertEqual(precheck.claim_status(sheet, "C-4", today), "ok")
        self.assertEqual(precheck.claim_status(sheet, "C-5", today), "missing")
        self.assertEqual(precheck.claim_status(sheet, "C-2", datetime.date(2026, 5, 1)), "ok")

    def test_find_claims(self):
        text = "Fast (C-1).\nABC-12 is a ticket, C-2x is not a claim.\nC-1 again, then `C-03`.\n"
        self.assertEqual(precheck.find_claims(text), [("C-1", 1), ("C-3", 3)])


class HelpersTest(unittest.TestCase):
    def test_names_money(self):
        for text in ("$50 per day", "200 USD per month", "EUR 1,200", "1.5k dollars", "£ 30"):
            self.assertTrue(precheck.names_money(text), text)
        for text in ("none", "$0", "0 USD", "no paid spend", "2 hours of founder time", "", "deadline 2026-10-23"):
            self.assertFalse(precheck.names_money(text), text)

    def test_pr_tier(self):
        self.assertEqual(precheck.pr_tier(["T2", "T3", "memory"]), ("T3", True))
        self.assertEqual(precheck.pr_tier(["friday-batch"]), ("T2", False))

    def test_every_rule_names_a_control(self):
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        from lib import spec
        controls = set(spec.control_ids(ROOT))
        for rule, (control, severity, desc) in precheck.RULES.items():
            self.assertIn(control, controls, rule)
            self.assertIn(severity, ("block", "warn"))
            self.assertTrue(desc)

    def test_script_is_executable(self):
        self.assertTrue(os.access(os.path.join(CONTROL, "precheck.py"), os.X_OK))


if __name__ == "__main__":
    unittest.main()
