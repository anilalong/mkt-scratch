"""The five SKILL.md files: front matter, size, and that every command they give is allowed."""

import os
import re
import sys
import unittest

from . import helpers

ROOT = helpers.ROOT
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from lib import miniyaml  # noqa: E402

try:
    from lib import bash_policy  # noqa: E402
except ImportError:  # written by another builder; the policy test skips without it
    bash_policy = None

SKILLS = ["intake", "plan", "make", "route", "card", "rerun", "talk"]
# make is not human-only: the routine prompts are "Run /make ..." (roadmap Phase 0 step 5), which the
# model turns into a Skill call, so disable-model-invocation would block every routine run. The same
# holds for plan since the Plan routine (`Run /plan routine`, docs/CONTRACTS.md section 29.5) and
# for talk.
HUMAN_ONLY = {"intake", "rerun"}
SHELL_WORDS = {
    "git", "gh", "bash", "sh", "python", "python3", "curl", "wget", "cat", "echo", "date", "printenv",
    "ls", "mkdir", "rm", "cd", "sed", "awk", "jq", "env", "export", "source", "cp", "mv", "touch",
    "grep", "find", "claude", "npm", "pip", "uv", "make",
}
FORBIDDEN_CHARS = set("|<>$;&\\`")
FORBIDDEN_TOKENS = ("python3", "python ", "gh pr", "curl", "wget", "gh issue")
PLACEHOLDERS = [
    ("ROLE_AGENT", "chief_of_staff"), ("BRIEF_ID", "B-2026w43-01"), ("CARD_ID", "B-2026w43-01"),
    ("ROUTINE", "talk-office"), ("DIRECTIVE", "directives/2026-10-20-1.md"),
    ("CARD_TIER", "T2"),
    ("BRANCH", "claude/make/2026-10-20/B-2026w43-01"), ("MONDAY", "2026-10-19"), ("DATE", "2026-10-20"),
    ("TIME", "061700"), ("MODE", "make"), ("OWNER", "head_pmm"), ("AGENT", "head_pmm"), ("TIER", "T2"),
    ("STATUS", "done"), ("WEEK", "2026-w43"), ("PLAN", "plan/2026-w43.md"), ("KEY", "research_draft"),
    ("FLAGS", "--first-run"), ("TITLE", "T0 B-2026w43-01"), ("DELIVERABLE", "Canvas v1"),
    ("QUERY", "SELECT count() FROM events"), ("ID", "cmo"), ("N", "3"), ("BASE", "main"),
    ("URL", "https://example.com/pricing"), ("PHASE", "Compound and second channel"),
]


def read(name):
    with open(os.path.join(ROOT, ".claude", "skills", name, "SKILL.md"), encoding="utf-8") as f:
        return f.read()


def front_matter(text):
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    return m.group(1) if m else None


def code_spans(text):
    """Inline code spans and fenced code block lines, outside the front matter."""
    body = re.sub(r"^---\n.*?\n---\n", "", text, count=1, flags=re.S)
    spans = []
    fences = re.findall(r"^```[^\n]*\n(.*?)^```", body, re.S | re.M)
    for block in fences:
        spans.extend(line for line in block.splitlines() if line.strip())
    body = re.sub(r"^```[^\n]*\n.*?^```", "", body, flags=re.S | re.M)
    spans.extend(re.findall(r"`([^`\n]+)`", body))
    return spans


def substitute(cmd):
    for word, value in PLACEHOLDERS:
        cmd = re.sub(r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])" % word, value, cmd)
    return cmd


def is_command(span):
    first = span.split()[0] if span.split() else ""
    return first in SHELL_WORDS or first.startswith("scripts/") or first.startswith("./scripts/")


class SkillFilesTest(unittest.TestCase):
    def test_front_matter(self):
        for name in SKILLS:
            text = read(name)
            fm_text = front_matter(text)
            self.assertIsNotNone(fm_text, name)
            fm = miniyaml.loads(fm_text)
            self.assertEqual(fm.get("name"), name)
            self.assertTrue(len(fm.get("description", "")) > 40, name)
            if name in HUMAN_ONLY:
                self.assertEqual(fm.get("disable-model-invocation"), "true", name)
            else:
                self.assertNotEqual(fm.get("disable-model-invocation"), "true", name)
            # values must also be safe for a real YAML parser: quote anything with ': ' or ' #'
            for line in fm_text.splitlines():
                key, _, value = line.partition(":")
                value = value.strip()
                if value.startswith('"'):
                    self.assertTrue(value.endswith('"') and '"' not in value[1:-1].replace('\\"', ""), line)
                else:
                    self.assertNotIn(": ", value, line)
                    self.assertNotIn(" #", value, line)
                    self.assertFalse(value[:1] in "[{&*!|>%@`'", line)

    def test_size(self):
        for name in SKILLS:
            self.assertLess(len(read(name).splitlines()), 150, name)

    def test_no_forbidden_tokens(self):
        for name in SKILLS:
            text = read(name)
            for token in FORBIDDEN_TOKENS:
                self.assertNotIn(token, text, "%s mentions %r" % (name, token))
            # the only dollar sign is the skill argument placeholder, in prose
            self.assertEqual(re.findall(r"\$(?!ARGUMENTS\b)", text), [], name)
            for span in code_spans(text):
                bad = FORBIDDEN_CHARS.intersection(span)
                self.assertFalse(bad, "%s: %r holds %s" % (name, span, "".join(sorted(bad))))

    def test_commands_use_allowed_programs(self):
        for name in SKILLS:
            for span in code_spans(read(name)):
                if not is_command(span):
                    continue
                first = span.split()[0]
                self.assertIn(first.split("/")[0] if "/" in first else first, ("git", "gh", "scripts"),
                              "%s: %r" % (name, span))
                if first == "gh":
                    self.assertEqual(span.split()[1], "api", span)
                if first.startswith("scripts/"):
                    self.assertTrue(os.path.isfile(os.path.join(ROOT, first)), "%s: %s does not exist" % (name, first))
                if span.startswith("git push"):
                    self.assertRegex(substitute(span), r"^git push origin claude/", span)

    def test_commands_pass_the_bash_policy(self):
        if bash_policy is None:
            self.skipTest("scripts/lib/bash_policy.py is not present")
        for name in SKILLS:
            for span in code_spans(read(name)):
                if not is_command(span):
                    continue
                cmd = substitute(span)
                ok, rule, reason = bash_policy.check(cmd, "acme/mkt", ROOT, cwd=ROOT)
                self.assertTrue(ok, "%s: %r denied (%s: %s)" % (name, cmd, rule, reason))

    def test_intake_lists_the_12_questions(self):
        text = read("intake")
        for field in helpers.SPEC["orchestration"]["intake"]:
            row = "| %s | %s | %s |" % (field["field"], field["description"], field["example"])
            self.assertIn(row, text)
        self.assertIn("scripts/day0.sh --dry-run", text)
        self.assertIn("--title \"Day 0 intake and Foundation plan\"", text)
        self.assertIn("git switch -c claude/intake/DATE", text)

    def test_make_covers_the_modes(self):
        text = read("make")
        for part in ("## Mode make", "## Mode sense", "## Mode retro", "## Mode smoke", "scripts/lock.sh MODE DATE",
                     "scripts/fetch_control_memory.sh", "duplicate", "no-brief", "friday-batch", "Thursday",
                     "scripts/card.sh due DATE", "--tier-floor TIER --card", "ledger/audit",
                     "claude/t0/DATE", "claude/smoke/DATE/run", "foundation_briefs=needed",
                     "`Run /make`", "`Run /make sense`", "`Run /make retro`", "`Run /make smoke`"):
            self.assertIn(part, text, part)
        # A branch named claude/smoke cannot sit beside the lock claude/smoke/DATE/lock.
        self.assertNotRegex(text, r"claude/smoke(?!/DATE/)")

    def test_a_branch_behind_main_is_skipped_never_worked_around(self):
        """Review of template PR #1, M2: the hooks refuse a branch whose hook files are not main's (git-behind-main).
        Every skill that switches to a branch it did not just cut from origin/main says what to do then."""
        for name in ("make", "rerun", "intake"):
            text = read(name)
            with self.subTest(skill=name):
                self.assertIn("denied with `git-behind-main`", text)
                self.assertIn("press Update branch", text)
                self.assertIn("delete the branch when it has none" if name != "make" else
                              "delete a branch that has none", text)
        make = read("make")
        rules = make.split("## Rules for every mode", 1)[1].split("## Start", 1)[0]
        self.assertIn("Skip that branch only: its brief, refresh or rework", rules)
        self.assertIn("Then go on with the next item.", rules)
        # The Agent rule reads main too (rule agent-not-main): the same case for an agent file.
        self.assertIn("An Agent call denied with `agent-not-main` is the same case for an agent", rules)
        # The T0 commit and the smoke run have a way on that needs no old branch.
        self.assertIn("stay on the item's branch: Edit the card's tier to T2", make)
        self.assertIn("`git switch -c claude/smoke/DATE/run-TIME origin/main`", make)
        for skill in SKILLS:
            text = read(skill)
            switches = re.findall(r"`git (?:switch|checkout) (?!-c |-b )([^`]+)`", text)
            with self.subTest(skill=skill):
                if switches:
                    self.assertIn("git-behind-main", text, "%s switches to %s" % (skill, switches))

    def test_make_fetches_untrusted_inputs(self):
        """Regression (review F2, roadmap): no flow ran scripts/fetch_untrusted.sh."""
        text = read("make")
        step = text.split("   b. Third-party text", 1)[1].split("\n   c. ", 1)[0]
        for part in ("## untrusted_inputs", "scripts/fetch_untrusted.sh URL", "instruction_found: yes", ".flag"):
            self.assertIn(part, step)
        self.assertIn("--tier-floor TIER --card cards/BRIEF_ID.md --instruction-found", text)
        self.assertLess(text.index("`git switch -c BRANCH origin/BASE`"), text.index("scripts/fetch_untrusted.sh URL"))
        self.assertLess(text.index("scripts/fetch_untrusted.sh URL"), text.index("Call the Agent tool with subagent_type OWNER"))

    def test_make_stages_the_fetched_inputs_with_every_output(self):
        """Regression (review F01, Phase 2): /make never staged inputs/untrusted, so a .flag never
        reached a pull request and precheck and the sweep could not see it. Every git add that
        stages a deliverable is lib.paths.OUTPUT_STAGE (T2/T3 item commit and the T0 commit) or
        REPORT_STAGE (Sense, Retro, smoke); the injection drill builds its pull requests from
        OUTPUT_STAGE, so the drill and the skill cannot drift."""
        from lib import paths
        text = read("make")
        adds = re.findall(r"`git add ([^`]*)`", text)
        output = " ".join(paths.OUTPUT_STAGE)
        report = " ".join(paths.REPORT_STAGE)
        self.assertIn("inputs/untrusted", paths.OUTPUT_STAGE)
        self.assertIn("inputs/untrusted", paths.REPORT_STAGE)
        staging = [a for a in adds if a.split()[0] == "drafts"]
        self.assertEqual(sorted(set(staging)), sorted({output, report}), adds)
        # The Review commit stages the report in place of a draft (REVIEW_STAGE), once.
        review = " ".join(paths.REVIEW_STAGE)
        self.assertEqual(paths.REVIEW_STAGE, ("reports", "cards", "inputs/untrusted"))
        self.assertEqual([a for a in adds if a.split()[0] == "reports"], [review])
        self.assertEqual(staging.count(output), 2)   # step 3g and the T0 commit
        self.assertEqual(staging.count(report), 3)   # Sense, Retro, smoke
        t0 = text.split("- T0 commit:", 1)[1].split("\n", 1)[0]
        self.assertIn("`git add %s`" % output, t0)
        step_g = text.split("   g. Card tier T0", 1)[1].split("\n", 1)[0]
        self.assertIn("`git add %s`" % output, step_g)
        step_c = text.split("   c. Call the Agent tool with subagent_type OWNER", 1)[1].split("\n", 1)[0]
        self.assertIn("tier T2 when it is lower", step_c)
        drill_path = os.path.join(ROOT, "tests", "integration", "injection_drill.sh")
        with open(drill_path, encoding="utf-8") as f:
            drill = f.read()
        self.assertIn("paths.OUTPUT_STAGE", drill)

    def test_mode_review(self):
        """Build package 2.4 (docs/CONTRACTS.md section 27.2): the weekly business review is a mode of
        the make skill, run by the Review routine in the chief of staff's role."""
        from lib import pack, report
        text = read("make")
        self.assertIn("Run /make review", text.split("\n---\n", 1)[0])
        self.assertIn('argument-hint: "make | sense | review | retro | smoke"', text)
        self.assertIn("ROLE_AGENT: make, review and smoke chief_of_staff, sense head_analytics, retro cmo", text)
        routine = [r for r in pack.active().routines if r["name"] == "review"][0]
        self.assertEqual((routine["prompt"], routine["schedule"], routine["main_role"], routine["lock"]),
                         ("Run /make review", "17 8 * * 1", "chief_of_staff", True))
        mode = text.split("## Mode review (role: Chief of Staff; read .claude/agents/chief_of_staff.md)\n", 1)[1]
        mode = mode.split("\n## Mode retro", 1)[0]
        for part in ("`git switch -c claude/review/DATE/report origin/main`",
                     "`scripts/card.sh new review-DATE --agent chief_of_staff --tier T2`",
                     "`scripts/card.sh report-new DATE`", "`scripts/card.sh report-check reports/wbr-MONDAY.md`",
                     "`scripts/card.sh show claude/sense/DATE/report drafts/sense/DATE.md`",
                     "`scripts/card.sh validate cards/review-DATE.md`",
                     "`scripts/route.sh --action research_draft --card cards/review-DATE.md`",
                     "`git commit -m \"Review DATE\"`", "`git push origin claude/review/DATE/report`",
                     "`scripts/open_pr.sh --branch claude/review/DATE/report --title \"WBR MONDAY\" --body-file "
                     "reports/wbr-MONDAY.md --label report`",
                     "No subagent.", "write `not measured` instead, never 0",
                     "names its source file in backticks on the same line", "`control/memory/FILE`",
                     "Never change the title, the week line, a heading, the order of the sections or the line under "
                     "Control note", "at most %d lines" % report.MAX_LINES["wbr"],
                     "At most %d lines." % report.MAX_LINES["mbr"]):
            with self.subTest(part=part):
                self.assertIn(part, mode)
        self.assertNotIn("Agent tool", mode)
        # Every section of both reports is named in the mode, in the order of the format.
        last = -1
        for name in report.WBR_SECTIONS[:-1] + report.MBR_ADDED:
            with self.subTest(section=name):
                at = mode.find(name + ":" if name in report.WBR_SECTIONS else name + " (")
                self.assertGreater(at, last, name)
                last = at
        self.assertIn("FROM", text.split("Words in capitals inside commands are placeholders:", 1)[1].split(".", 1)[0])

    def test_make_ships_memory_changes_alone(self):
        """Regression (review F5, roadmap): the owner's section change rode in the deliverable PR or a T0 branch."""
        text = read("make")
        self.assertNotIn("`git add drafts cards actions memory`", text)
        self.assertEqual(text.count("`git add drafts cards actions memory/proposals inputs/untrusted`"), 2)
        self.assertNotIn("Add `--label memory` when", text)
        for part in ("`git switch -c claude/make/DATE/BRIEF_ID-memory origin/main`",
                     "`scripts/card.sh show BRANCH cards/BRIEF_ID.md --write`", "--label T2 --label memory"):
            self.assertIn(part, text)

    def test_make_validates_cards_before_the_last_push(self):
        """Regression (review F10 roadmap, F8/F10 claude_code): Stop fires after the last push."""
        finish = read("make").split("## Finish, every mode", 1)[1]
        self.assertLess(finish.index("`scripts/card.sh validate --changed`"), finish.index("`git push origin BRANCH`"))
        self.assertIn("kill-switch", finish)

    def test_make_works_pending_foundation_briefs(self):
        """Regression (review F3, roadmap): briefs on the open foundation-briefs PR were never worked."""
        text = read("make")
        self.assertIn("foundation_briefs=pending", text)
        self.assertIn("`git switch -c BRANCH origin/BASE`", text)

    def test_skills_find_files_with_git(self):
        """Regression (review F2, claude_code): grep, find and ls are denied and Glob or Grep may be missing."""
        for name in ("make", "plan"):
            self.assertIn("`git ls-files`", read(name), name)
        self.assertIn("`git grep -l \"agent: OWNER\" -- cards`", read("route"))

    def test_plan_uses_wake_route_and_label(self):
        text = read("plan")
        for part in ("subagent_type `cmo`", "subagent_type `chief_of_staff`", "scripts/wake.sh wake",
                     "scripts/wake.sh pause", "scripts/route.sh --action KEY FLAGS", "--label plan",
                     "scripts/card.sh brief-check", "claude/plan/DATE"):
            self.assertIn(part, text, part)

    def test_plan_advances_phase_and_gate(self):
        """Regression (review F6, roadmap): no step advanced phase or set canvas_gate."""
        text = read("plan")
        for part in ("## Phase", "## Canvas gate", '`scripts/wake.sh phase "PHASE"`', "`scripts/wake.sh gate yes`",
                     "wake no channel agent in this plan"):
            self.assertIn(part, text, part)

    def test_plan_closes_briefs_first(self):
        """D6: /plan closes briefs whose PRs merged or closed before it writes new ones."""
        steps = read("plan").split("## Steps", 1)[1]
        self.assertIn("`scripts/card.sh close-briefs`", steps.split("\n5. ", 1)[0])
        self.assertLess(steps.find("scripts/card.sh close-briefs"), steps.find("subagent_type"))

    def test_route_counts_first_run_once(self):
        """Regression (review F4, roadmap)."""
        text = read("route")
        self.assertIn("It ignores the card's first_run", text)
        self.assertNotIn("reads confidence, instruction_found and first_run from the card", text)


if __name__ == "__main__":
    unittest.main()
