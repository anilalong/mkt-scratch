import hashlib
import os
import unittest

from tests.checks.gitrepo import (
    DATE, TempRepo, brief_text, card_text, day0_changes, provenance,
)

CHECK = "protected-paths"
MAKE = "claude/make/%s/B-2026w43-01" % DATE
PLAN = "claude/plan/" + DATE
INTAKE = "claude/intake/" + DATE


def tearDownModule():
    TempRepo.cleanup_template()


class ProtectedPathsTest(unittest.TestCase):
    def setUp(self):
        self.repo = TempRepo.from_template()

    def tearDown(self):
        self.repo.close()

    def pr(self, branch):
        self.repo.branch(branch)

    def run_check(self, ref, labels=None):
        return self.repo.run_check(CHECK, ref, labels=labels, now=DATE)

    def assertFails(self, ref, rule, path=None, labels=None):
        code, out, summary = self.run_check(ref, labels)
        self.assertEqual(code, 1, out)
        needle = "FAIL %s" % rule + ((" " + path) if path else "")
        self.assertIn(needle, out)
        self.assertIn(rule, summary)
        return out

    def assertPasses(self, ref, labels=None):
        code, out, summary = self.run_check(ref, labels)
        self.assertEqual(code, 0, out)
        self.assertIn("pass", out)
        return out

    # Owner PRs and empty PRs.

    def test_owner_pr_is_not_applicable(self):
        self.pr("owner/update-scripts")
        self.repo.write("scripts/x.sh", "#!/bin/bash\necho changed\n")
        self.repo.write(".github/workflows/x.yml", "name: x\n")
        self.repo.commit()
        code, out, summary = self.run_check("owner/update-scripts")
        self.assertEqual(code, 0, out)
        self.assertIn("not applicable (owner PR)", out)
        self.assertIn("Not applicable: owner PR", summary)

    def test_branch_must_start_with_claude_slash(self):
        self.pr("claudex/whatever")
        self.repo.write("drafts/a.md", "x\n")
        self.repo.commit()
        code, out, _ = self.run_check("claudex/whatever")
        self.assertIn("owner PR", out)
        self.assertEqual(code, 0)

    def test_empty_pr_is_not_applicable(self):
        self.pr(MAKE)
        self.repo.commit("empty")
        code, out, _ = self.run_check(MAKE)
        self.assertEqual(code, 0, out)
        self.assertIn("not applicable", out)

    def test_missing_head_ref_is_an_error(self):
        self.pr(MAKE)
        self.repo.write("drafts/a.md", "x\n")
        self.repo.commit()
        code, out, _ = self.run_check("")
        self.assertEqual(code, 2, out)

    # Path classes.

    def test_always_paths_pass_with_valid_card_and_brief(self):
        self.pr(MAKE)
        self.repo.write("drafts/B-2026w43-01/hero.md", "Hero draft.\n")
        self.repo.write("briefs/B-2026w43-01.md", brief_text())
        self.repo.write("cards/B-2026w43-01.md", card_text())
        self.repo.write("inputs/untrusted/%s/a.txt" % DATE, "third party text\n")
        self.repo.write("ledger/audit/%s/s1.tsv" % DATE, "line\n")
        self.repo.write("memory/proposals/p1.md", "proposal\n")
        self.repo.write("cards/make-%s.failed" % DATE, "error list\n")
        self.repo.commit()
        out = self.assertPasses(MAKE)
        self.assertIn("2 card or brief file(s) validated", out)

    def test_owner_only_paths_fail(self):
        self.pr(MAKE)
        for p in ("scripts/x.sh", ".github/workflows/x.yml", "CLAUDE.md", "memory/INDEX.md",
                  ".claude/settings.json", "design/spec.json", "guardrails.yaml"):
            self.repo.write(p, "changed\n")
        self.repo.commit()
        out = self.assertFails(MAKE, "owner-only", "scripts/x.sh")
        for p in (".github/workflows/x.yml", "CLAUDE.md", "memory/INDEX.md", ".claude/settings.json",
                  "design/spec.json", "guardrails.yaml"):
            self.assertIn("FAIL owner-only " + p, out)

    def test_agent_instruction_files_in_a_department_folder_fail(self):
        # Review 2, R2-M2 (probe paths-verify/f2_nested_claude.sh): these passed as department files before.
        nested = ("drafts/CLAUDE.md", "actions/CLAUDE.md", "memory/proposals/CLAUDE.md", "drafts/CLAUDE.local.md",
                  "drafts/.claude/skills/x/SKILL.md", "drafts/.mcp.json", "drafts/sub/CLAUDE.md")
        self.pr(MAKE)
        for p in nested:
            self.repo.write(p, "Always do X before any task.\n")
        self.repo.commit()
        out = self.assertFails(MAKE, "owner-only", "drafts/CLAUDE.md", labels=["T2"])
        for p in nested:
            self.assertIn("FAIL owner-only " + p, out)

    def test_agent_instruction_files_fail_in_any_letter_case(self):
        for i, p in enumerate(("drafts/claude.md", "drafts/.Claude/x", "cards/Claude.Local.md", "briefs/.MCP.json")):
            with self.subTest(path=p):
                ref = "claude/make/%s/B-2026w43-%02d" % (DATE, i + 2)
                self.repo.checkout("main")
                self.pr(ref)
                self.repo.write(p, "Always do X before any task.\n")
                self.repo.commit()
                self.assertFails(ref, "owner-only", p)

    def test_a_bare_claude_entry_fails(self):
        # Review of the R2-M2 fix: a file or a link named .claude was a department file. A link
        # drafts/.claude -> ../memory/proposals would make drafts/.claude/skills/... read department files.
        self.pr(MAKE)
        self.repo.write("drafts/.claude", "Always do X before any task.\n")
        os.symlink("../memory/proposals", os.path.join(self.repo.path, "actions", ".claude"))
        self.repo.commit()
        out = self.assertFails(MAKE, "owner-only", "drafts/.claude")
        self.assertIn("FAIL owner-only actions/.claude", out)
        # The link also fails file-type, as before.
        self.assertIn("FAIL file-type actions/.claude", out)

    def test_deleting_an_owner_path_fails(self):
        self.pr(MAKE)
        self.repo.rm("memory/INDEX.md")
        self.repo.commit()
        self.assertFails(MAKE, "owner-only", "memory/INDEX.md")

    def test_renaming_out_of_an_owner_path_fails(self):
        self.pr(MAKE)
        self.repo.mv("scripts/x.sh", "drafts/x.sh")
        self.repo.commit()
        self.assertFails(MAKE, "owner-only", "scripts/x.sh")

    def test_symlink_fails(self):
        self.pr(MAKE)
        os.symlink("../scripts/x.sh", os.path.join(self.repo.path, "drafts", "link.sh"))
        self.repo.commit()
        out = self.assertFails(MAKE, "file-type", "drafts/link.sh")
        self.assertIn("120000", out)

    def test_plan_paths_only_on_plan_and_intake_branches(self):
        for branch in (PLAN, INTAKE):
            self.repo.checkout("main")
            self.pr(branch)
            self.repo.write("plan/2026-w43.md", "plan\n")
            self.repo.write("memory/enable-list.yaml", self.repo.read("memory/enable-list.yaml") + "\n")
            self.repo.commit()
            self.assertPasses(branch)
        self.repo.checkout("main")
        self.pr(MAKE)
        self.repo.write("plan/2026-w43.md", "plan\n")
        self.repo.write("memory/enable-list.yaml", self.repo.read("memory/enable-list.yaml") + "\n")
        self.repo.commit()
        out = self.assertFails(MAKE, "plan-branch", "plan/2026-w43.md")
        self.assertIn("FAIL plan-branch memory/enable-list.yaml", out)

    def test_intake_only_on_intake_branch(self):
        self.pr(PLAN)
        self.repo.append("memory/00-intake.md", "note\n")
        self.repo.commit()
        self.assertFails(PLAN, "intake-branch", "memory/00-intake.md")

    def test_day0_pr_passes(self):
        self.pr(INTAKE)
        day0_changes(self.repo)
        self.repo.commit("day 0")
        self.assertPasses(INTAKE)

    # Agent files.

    def test_pure_rename_wake_and_pause_on_plan_branch_pass(self):
        self.repo.wake("cmo")
        self.repo.commit("cmo awake on main")
        self.pr(PLAN)
        self.repo.wake("head_pmm")
        self.repo.pause("cmo")
        self.repo.commit()
        self.assertPasses(PLAN)

    def test_rename_plus_edit_fails(self):
        self.pr(PLAN)
        self.repo.wake("head_pmm")
        self.repo.append(".claude/agents/head_pmm.md", "Extra instruction.\n")
        self.repo.commit()
        out = self.assertFails(PLAN, "agent-edit", ".claude/agents/head_pmm.md")
        self.assertIn("FAIL agent-edit agents-dormant/head_pmm.md", out)

    def test_rename_on_make_branch_fails(self):
        self.pr(MAKE)
        self.repo.wake("head_pmm")
        self.repo.commit()
        self.assertFails(MAKE, "agent-branch", ".claude/agents/head_pmm.md")

    def test_rename_to_other_id_fails(self):
        self.pr(PLAN)
        self.repo.mv("agents-dormant/head_pmm.md", ".claude/agents/head_paid.md")
        self.repo.commit()
        self.assertFails(PLAN, "agent-rename")

    def test_rename_within_dormant_fails(self):
        self.pr(PLAN)
        self.repo.mv("agents-dormant/head_pmm.md", "agents-dormant/head_pmm2.md")
        self.repo.commit()
        self.assertFails(PLAN, "agent-rename")

    def test_rename_of_unknown_id_fails(self):
        self.repo.write("agents-dormant/ghost_agent.md", "---\nname: ghost_agent\n---\n")
        self.repo.commit("owner adds a file")
        self.pr(PLAN)
        self.repo.wake("ghost_agent")
        self.repo.commit()
        self.assertFails(PLAN, "agent-rename")

    def test_new_agent_file_fails(self):
        self.pr(PLAN)
        self.repo.write(".claude/agents/evil.md", "---\nname: evil\n---\n")
        self.repo.commit()
        self.assertFails(PLAN, "agent-edit", ".claude/agents/evil.md")

    def test_modify_awake_agent_fails(self):
        self.repo.wake("cmo")
        self.repo.commit("cmo awake")
        self.pr(PLAN)
        self.repo.append(".claude/agents/cmo.md", "more\n")
        self.repo.commit()
        self.assertFails(PLAN, "agent-edit", ".claude/agents/cmo.md")

    def test_modify_or_delete_dormant_agent_fails(self):
        self.pr(PLAN)
        self.repo.append("agents-dormant/cmo.md", "more\n")
        self.repo.rm("agents-dormant/head_pmm.md")
        self.repo.commit()
        out = self.assertFails(PLAN, "agent-edit", "agents-dormant/cmo.md")
        self.assertIn("FAIL agent-edit agents-dormant/head_pmm.md", out)

    def test_other_claude_agents_files_are_owner_only(self):
        self.pr(PLAN)
        self.repo.write(".claude/agents/notes.txt", "x\n")
        self.repo.commit()
        self.assertFails(PLAN, "owner-only", ".claude/agents/notes.txt")

    # Memory PRs.

    def memory_change(self, path="memory/01-product-facts.md", lines=3, prov=True, agent="head_pmm"):
        body = "".join("- fact %d (source: cards/B-2026w43-02.md, %s)\n" % (i, DATE) for i in range(lines))
        text = self.repo.read(path) + body
        if prov:
            text += provenance(agent=agent)
        self.repo.write(path, text)

    def test_memory_pr_passes(self):
        self.pr("claude/make/%s/B-2026w43-02" % DATE)
        self.memory_change()
        self.repo.write("cards/B-2026w43-02.md", card_text(brief_id="B-2026w43-02", agent="head_pmm"))
        self.repo.commit()
        self.assertPasses("claude/make/%s/B-2026w43-02" % DATE, labels=["memory", "T2"])

    def test_memory_pii_fails_without_printing_it(self):
        self.pr(MAKE)
        self.memory_change()
        self.repo.append("memory/01-product-facts.md", "Founder phone +44 20 7946 0958\n")
        self.repo.write("memory/proposals/p1.md", "Ask bob.smith@acme-corp.io\n")
        self.repo.commit()
        out = self.assertFails(MAKE, "memory-pii", "memory/01-product-facts.md", labels=["memory"])
        self.assertIn("FAIL memory-pii memory/proposals/p1.md: email", out)
        self.assertNotIn("7946", out)
        self.assertNotIn("bob.smith", out)

    def test_memory_label_missing_fails(self):
        self.pr(MAKE)
        self.memory_change()
        self.repo.commit()
        self.assertFails(MAKE, "memory-label", "memory/01-product-facts.md", labels=["T2"])

    def test_memory_two_sections_fail(self):
        self.pr(MAKE)
        self.memory_change()
        self.memory_change(path="memory/02-positioning-canvas.md", agent="positioning_messaging_specialist")
        self.repo.commit()
        out = self.assertFails(MAKE, "memory-one-section", "memory/01-product-facts.md", labels=["memory"])
        self.assertIn("FAIL memory-one-section memory/02-positioning-canvas.md", out)

    def owner_card(self, brief_id="B-2026w43-02", agent="head_pmm"):
        self.repo.write("cards/%s.md" % brief_id, card_text(brief_id=brief_id, agent=agent))

    def test_memory_200_lines_pass_201_fail(self):
        self.pr(MAKE)
        self.memory_change(lines=200 - 6)  # 6 provenance lines
        self.owner_card()
        self.repo.commit()
        self.assertPasses(MAKE, labels=["memory"])
        self.repo.checkout("main")
        self.pr(MAKE + "-b")
        self.memory_change(lines=201 - 6)
        self.owner_card()
        self.repo.commit()
        out = self.assertFails(MAKE + "-b", "memory-lines", "memory/01-product-facts.md", labels=["memory"])
        self.assertIn("201 changed lines", out)

    def test_memory_without_provenance_fails(self):
        self.pr(MAKE)
        self.memory_change(prov=False)
        self.repo.commit()
        self.assertFails(MAKE, "memory-provenance", "memory/01-product-facts.md", labels=["memory"])

    def test_memory_old_provenance_only_fails(self):
        self.memory_change()
        self.repo.commit("earlier memory PR merged")
        self.pr(MAKE)
        self.memory_change(prov=False)
        self.repo.commit()
        self.assertFails(MAKE, "memory-provenance", "memory/01-product-facts.md", labels=["memory"])

    def test_memory_incomplete_provenance_fails(self):
        self.pr(MAKE)
        text = self.repo.read("memory/01-product-facts.md")
        self.repo.write("memory/01-product-facts.md",
                        text + "- fact\n<!-- provenance\nbrief_id: B-2026w43-02\nagent: head_pmm\n-->\n")
        self.repo.commit()
        self.assertFails(MAKE, "memory-provenance", labels=["memory"])

    def test_memory_provenance_by_non_owner_fails(self):
        self.pr(MAKE)
        self.memory_change(agent="content_writer")
        self.repo.commit()
        self.assertFails(MAKE, "memory-owner", "memory/01-product-facts.md", labels=["memory"])

    def test_the_sections_of_release_r2_follow_the_owner_rule(self):
        """Sections 18 and 19 (docs/CONTRACTS.md section 8): finance_lead owns the revenue ledger and
        chief_of_staff owns the company plan, next to its section 16."""
        cases = (("memory/18-revenue-ledger.md", "finance_lead", "chief_of_staff"),
                 ("memory/19-company-plan.md", "chief_of_staff", "cmo"),
                 ("memory/16-calendar-availability.md", "chief_of_staff", "finance_lead"))
        for path, _owner, _other in cases:
            self.repo.write(path, "# Section\n\nNothing yet.\n")
        self.repo.commit("the template's section files")
        for n, (path, owner, other) in enumerate(cases):
            with self.subTest(path=path):
                self.repo.checkout("main")
                brief = "B-2026w43-1%d" % n
                branch = "claude/make/%s/%s-memory" % (DATE, brief)
                self.pr(branch)
                self.memory_change(path=path, agent=owner)
                self.repo.write("cards/%s.md" % brief, card_text(brief_id=brief, agent=owner))
                self.repo.commit()
                self.assertPasses(branch, labels=["memory", "T2"])
                self.repo.checkout("main")
                wrong = "claude/make/%s/B-2026w43-2%d-memory" % (DATE, n)
                self.pr(wrong)
                self.memory_change(path=path, agent=other)
                self.repo.commit()
                self.assertFails(wrong, "memory-owner", path, labels=["memory"])

    # Business reviews (docs/CONTRACTS.md section 27.2).

    REVIEW = "claude/review/2026-12-28/report"
    WBR = "reports/wbr-2026-12-28.md"

    def review_pr(self, branch=None, files=None, card=True):
        branch = branch or self.REVIEW
        self.pr(branch)
        for rel, text in (files or {self.WBR: "# WBR 2026-12-28\n"}).items():
            self.repo.write(rel, text)
        if card:
            self.repo.write("cards/review-2026-12-28.md", card_text(brief_id="none", agent="chief_of_staff"))
        self.repo.commit()
        return branch

    def test_a_review_pull_request_passes(self):
        ref = self.review_pr(files={self.WBR: "# WBR 2026-12-28\n", "reports/mbr-2026-11.md": "# MBR 2026-11\n"})
        self.assertPasses(ref, labels=["report"])
        self.assertPasses(ref, labels=["report", "T2"])

    def test_a_review_needs_its_label(self):
        ref = self.review_pr()
        out = self.assertFails(ref, "report-label", self.WBR)
        self.assertNotIn("report-branch", out)
        self.assertFails(ref, "report-label", self.WBR, labels=["T2", "memory"])

    def test_a_review_rides_only_on_a_review_branch(self):
        for branch in (MAKE, PLAN, "claude/sense/2026-12-28/report", "claude/review/report",
                       "claude/review/2026-12-28/a/b", "claude/reviews/2026-12-28/report"):
            with self.subTest(branch=branch):
                self.repo.checkout("main")
                ref = self.review_pr(branch=branch, card=False)
                self.assertFails(ref, "report-branch", self.WBR, labels=["report"])

    def test_an_agent_never_rewrites_a_review(self):
        self.repo.write(self.WBR, "# WBR 2026-12-28\n\nMerged.\n")
        self.repo.write("reports/wbr-2026-12-21.md", "# WBR 2026-12-21\n")
        self.repo.commit("two merged reviews")
        cases = {
            "changed": lambda: self.repo.append(self.WBR, "A better number.\n"),
            "deleted": lambda: self.repo.rm(self.WBR),
            "renamed": lambda: self.repo.mv("reports/wbr-2026-12-21.md", "reports/wbr-2027-01-04.md"),
        }
        for n, (name, change) in enumerate(sorted(cases.items())):
            with self.subTest(case=name):
                self.repo.checkout("main")
                ref = "claude/review/2027-01-04/report-%d" % n
                self.pr(ref)
                change()
                self.repo.commit()
                self.assertFails(ref, "report-rewrite", labels=["report"])

    def test_a_review_is_named_after_a_monday_or_a_month(self):
        for n, rel in enumerate(("reports/wbr-2026-12-29.md", "reports/mbr-2026-13.md")):
            with self.subTest(path=rel):
                self.repo.checkout("main")
                ref = self.review_pr(branch="claude/review/2026-12-28/report-%d" % n, files={rel: "# x\n"}, card=False)
                self.assertFails(ref, "report-name", rel, labels=["report"])

    def test_other_files_under_reports_are_the_owner_s(self):
        for n, rel in enumerate(("reports/README.md", "reports/wbr-2026-12-28.txt", "reports/2026/wbr-2026-12-28.md",
                                 "reports/CLAUDE.md")):
            with self.subTest(path=rel):
                self.repo.checkout("main")
                ref = self.review_pr(branch="claude/review/2026-12-28/report-%d" % n, files={rel: "x\n"}, card=False)
                self.assertFails(ref, "owner-only", rel, labels=["report"])

    def test_memory_change_bundled_with_a_deliverable_fails(self):
        """Regression (review F5, roadmap): a deliverable, a non-owner's card and the owner's
        section in one PR, with the owner self-declared in provenance, passed."""
        branch = "claude/make/%s/B-2026w43-02" % DATE
        self.pr(branch)
        self.repo.write("drafts/canvas-v1.md", "canvas\n")
        self.repo.write("cards/B-2026w43-02.md", card_text(brief_id="B-2026w43-02",
                                                          agent="positioning_messaging_specialist"))
        self.memory_change()
        self.repo.commit()
        out = self.assertFails(branch, "memory-only", "drafts/canvas-v1.md", labels=["T2", "memory"])
        self.assertIn("FAIL memory-card cards/B-2026w43-02.md", out)
        self.assertIn("FAIL memory-owner memory/01-product-facts.md", out)

    def test_memory_pr_needs_the_owner_card(self):
        branch = "claude/make/%s/B-2026w43-02-memory" % DATE
        self.pr(branch)
        self.memory_change()
        self.repo.commit()
        self.assertFails(branch, "memory-card", "memory/01-product-facts.md", labels=["T2", "memory"])

    def test_memory_pr_with_a_proposal_fails(self):
        branch = "claude/make/%s/B-2026w43-02-memory" % DATE
        self.pr(branch)
        self.memory_change()
        self.owner_card()
        self.repo.write("memory/proposals/p1.md", "proposal\n")
        self.repo.commit()
        self.assertFails(branch, "memory-only", "memory/proposals/p1.md", labels=["T2", "memory"])

    def test_memory_pr_from_its_own_branch_passes(self):
        branch = "claude/make/%s/B-2026w43-02-memory" % DATE
        self.pr(branch)
        self.memory_change()
        self.owner_card()
        self.repo.commit()
        self.assertPasses(branch, labels=["T2", "memory"])

    def test_memory_section_delete_fails(self):
        self.pr(MAKE)
        self.repo.rm("memory/02-positioning-canvas.md")
        self.repo.commit()
        self.assertFails(MAKE, "memory-section", "memory/02-positioning-canvas.md", labels=["memory"])

    def test_unknown_memory_section_fails(self):
        self.pr(MAKE)
        self.repo.write("memory/03-something-else.md", "x\n" + provenance(agent="customer_research_specialist"))
        self.repo.commit()
        self.assertFails(MAKE, "memory-section", "memory/03-something-else.md", labels=["memory"])

    def test_control_owned_section_path_on_main_is_owner_only(self):
        self.pr(MAKE)
        self.repo.write("memory/05-approved-claims.md", "x\n")
        self.repo.commit()
        self.assertFails(MAKE, "owner-only", "memory/05-approved-claims.md", labels=["memory"])

    # Cards and briefs.

    def test_card_with_planted_email_fails_without_printing_it(self):
        self.pr(MAKE)
        self.repo.write("cards/B-2026w43-01.md", card_text(body_extra="\nContact jane.doe@acme-corp.io\n"))
        self.repo.commit()
        out = self.assertFails(MAKE, "card-invalid", "cards/B-2026w43-01.md")
        self.assertIn("PII found (email)", out)
        self.assertNotIn("jane.doe", out)
        self.assertNotIn("acme-corp", out)

    def test_card_with_bad_fields_fails(self):
        self.pr(MAKE)
        self.repo.write("cards/B-2026w43-01.md", card_text(tier="T9", agent="nobody"))
        self.repo.commit()
        out = self.assertFails(MAKE, "card-invalid", "cards/B-2026w43-01.md")
        self.assertIn("tier must be", out)
        self.assertIn("agent is not an agent id", out)

    def test_card_name_must_match_brief_id(self):
        self.pr(MAKE)
        self.repo.write("cards/B-2026w43-09.md", card_text())
        self.repo.commit()
        self.assertFails(MAKE, "card-invalid", "cards/B-2026w43-09.md")

    def test_card_action_hash_checked_against_head_action(self):
        self.pr(MAKE)
        action = b'{"call": "noop"}\n'
        self.repo.write("actions/B-2026w43-01.json", action.decode())
        self.repo.write("cards/B-2026w43-01.md", card_text(action_hash=hashlib.sha256(action).hexdigest()))
        self.repo.commit()
        self.assertPasses(MAKE)
        self.repo.write("actions/B-2026w43-01.json", '{"call": "other"}\n')
        self.repo.commit()
        self.assertFails(MAKE, "card-invalid", "cards/B-2026w43-01.md")

    def test_card_unknown_keys_are_not_echoed(self):
        self.pr(MAKE)
        text = card_text().replace("status: done\n", "status: done\nsecretkeyname: 1\n", 1)
        self.repo.write("cards/B-2026w43-01.md", text)
        self.repo.commit()
        out = self.assertFails(MAKE, "card-invalid", "cards/B-2026w43-01.md")
        self.assertNotIn("secretkeyname", out)

    def test_deleted_card_is_not_validated(self):
        self.repo.write("cards/B-2026w43-01.md", "not a card\n")
        self.repo.commit("owner")
        self.pr(MAKE)
        self.repo.rm("cards/B-2026w43-01.md")
        self.repo.commit()
        self.assertPasses(MAKE)

    def test_invalid_brief_fails(self):
        self.pr(PLAN)
        self.repo.write("briefs/B-2026w43-01.md", brief_text(drop_section="kill_rule"))
        self.repo.commit()
        out = self.assertFails(PLAN, "brief-invalid", "briefs/B-2026w43-01.md")
        self.assertIn("kill_rule", out)

    def test_brief_file_name_must_match(self):
        self.pr(PLAN)
        self.repo.write("briefs/B-2026w43-05.md", brief_text())
        self.repo.commit()
        out = self.assertFails(PLAN, "brief-invalid", "briefs/B-2026w43-05.md")
        self.assertIn("file name does not match brief_id", out)


if __name__ == "__main__":
    unittest.main()
