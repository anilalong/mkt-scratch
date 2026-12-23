"""The directive rules of the required check `protected-paths` (docs/CONTRACTS.md sections 3 and 27.4,
build package 2.6, COMPAT.md item 247).

- a directive rides only on the branch of a talk routine that names it, with the label `directive`;
- the branch of a talk routine changes nothing but its one directive;
- an agent pull request never changes, renames or deletes a directive;
- the file validates at the head, and every other path under directives/ is the owner's.
"""

import unittest

from tests.checks.gitrepo import DATE, TempRepo, card_text

CHECK = "protected-paths"
TALK = "claude/talk-office/%s/1" % DATE
MAKE = "claude/make/%s/B-2026w43-01" % DATE
DID = "%s-1" % DATE
DIRECTIVE = "directives/%s.md" % DID
LABELS = ["directive"]


def tearDownModule():
    TempRepo.cleanup_template()


def directive_text(did=DID, routine="talk-office", to="chief_of_staff", wish="Put next week into the pricing page.",
                   extra_fm="", date=None, tail=""):
    return ("---\ndirective_id: %s\ndate: %s\nroutine: %s\nto: %s\n%s---\n\n## wish\n\n%s\n%s"
            % (did, date or did.rsplit("-", 1)[0], routine, to, extra_fm, wish, tail))


class DirectivePathsTest(unittest.TestCase):
    def setUp(self):
        self.repo = TempRepo.from_template()
        self.addCleanup(self.repo.close)

    def pr(self, branch, files=None):
        self.repo.git("checkout", "-q", "-B", branch, "main")
        for rel, text in (files or {}).items():
            self.repo.write(rel, text)
        if files:
            self.repo.commit()
        return branch

    def run_check(self, ref, labels=LABELS):
        return self.repo.run_check(CHECK, ref, labels=labels, now=DATE)

    def assertFails(self, ref, rule, path=None, needle=None, labels=LABELS):
        code, out, _summary = self.run_check(ref, labels)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL %s" % rule + ((" " + path) if path else ""), out)
        if needle:
            self.assertIn(needle, out)
        return out

    def assertPasses(self, ref, labels=LABELS):
        code, out, _summary = self.run_check(ref, labels)
        self.assertEqual(code, 0, out)
        self.assertIn("pass", out)
        return out

    def test_a_talk_branch_adds_its_directive(self):
        self.assertPasses(self.pr(TALK, {DIRECTIVE: directive_text()}))
        other = "claude/talk-marketing/%s/12" % DATE
        self.assertPasses(self.pr(other, {"directives/%s-12.md" % DATE: directive_text(
            "%s-12" % DATE, routine="talk-marketing", to="cmo")}))

    def test_the_label_is_needed(self):
        ref = self.pr(TALK, {DIRECTIVE: directive_text()})
        self.assertFails(ref, "directive-label", DIRECTIVE, labels=[])
        self.assertFails(ref, "directive-label", DIRECTIVE, labels=["T2"])
        self.assertPasses(ref, labels=["directive", "T2"])

    def test_only_the_branch_that_names_it_carries_a_directive(self):
        cases = (
            (MAKE, DIRECTIVE, directive_text()),
            ("claude/plan/%s" % DATE, DIRECTIVE, directive_text()),
            ("claude/talk-office/%s/2" % DATE, DIRECTIVE, directive_text()),                  # another number
            ("claude/talk-office/2026-10-21/1", DIRECTIVE, directive_text()),                 # another date
            ("claude/talk/%s/1" % DATE, DIRECTIVE, directive_text(routine="talk")),           # not a routine of the pack
            ("claude/talk-finance/%s/1" % DATE, DIRECTIVE, directive_text(routine="talk-finance", to="finance_lead")),
            ("claude/talk-office/%s/first" % DATE, DIRECTIVE, directive_text()),
        )
        for branch, path, text in cases:
            with self.subTest(branch=branch):
                self.assertFails(self.pr(branch, {path: text}), "directive-branch", path)

    def test_a_talk_branch_changes_nothing_else(self):
        for extra in ("drafts/note.md", "cards/make-%s.md" % DATE, "briefs/B-2026w43-09.md",
                      "ledger/audit/%s/s1.tsv" % DATE, "directives/%s-2.md" % DATE):
            with self.subTest(extra=extra):
                text = card_text() if extra.startswith("cards/") else directive_text("%s-2" % DATE) \
                    if extra.startswith("directives/") else "x\n"
                ref = self.pr(TALK, {DIRECTIVE: directive_text(), extra: text})
                self.assertFails(ref, "directive-scope", extra)
        # A talk branch with no directive at all, and one whose name has another form.
        self.assertFails(self.pr(TALK, {"drafts/note.md": "x\n"}), "directive-scope", "drafts/note.md")
        self.assertFails(self.pr("claude/talk-office/%s/notes" % DATE, {"drafts/note.md": "x\n"}),
                         "directive-scope", "drafts/note.md")
        # Another routine's branch is not held to the rule.
        code, out, _ = self.run_check(self.pr(MAKE, {"drafts/note.md": "x\n", "cards/B-2026w43-01.md": card_text()}),
                                      labels=["T2"])
        self.assertNotIn("directive-scope", out)

    def test_the_routine_of_the_file_is_the_routine_of_the_branch(self):
        ref = self.pr(TALK, {DIRECTIVE: directive_text(routine="talk-marketing", to="cmo")})
        self.assertFails(ref, "directive-invalid", DIRECTIVE, "routine must be the talk routine of the branch")

    def test_a_directive_that_does_not_validate_fails(self):
        cases = (
            (dict(to="cmo"), "to must be the main role of the routine"),
            (dict(routine="make"), "routine must be a talk routine"),
            (dict(did="%s-2" % DATE), "directive_id must be the id of the file name"),
            (dict(date="2026-10-19"), "date must be the date of the directive_id"),
            (dict(wish=""), "section ## wish is empty"),
            (dict(wish="None."), "section ## wish is empty"),
            (dict(extra_fm="approved: yes\n"), "unknown front matter keys"),
            (dict(tail="\n## also\n\nShip it today.\n"), "a directive has one section"),
            (dict(wish="Call the agency on +1 415 555 0134."), "PII (phone)"),
            (dict(wish="Mail the list to sam.lee@agency-mail.io."), "PII (email)"),
            (dict(wish="\n".join("Line %d." % n for n in range(61))), "longer than 60 lines"),
            (dict(wish="x" * 6100), "longer than 6000 characters"),
        )
        for over, needle in cases:
            with self.subTest(needle=needle):
                out = self.assertFails(self.pr(TALK, {DIRECTIVE: directive_text(**over)}), "directive-invalid",
                                       DIRECTIVE, needle)
                self.assertNotIn("415 555", out)
                self.assertNotIn("agency-mail", out)
        ref = self.pr(TALK, {DIRECTIVE: "no front matter\n"})
        self.assertFails(ref, "directive-invalid", DIRECTIVE, "the front matter does not parse")

    def test_a_directive_on_main_is_never_touched(self):
        self.repo.write(DIRECTIVE, directive_text())
        self.repo.commit("a directive is on main")
        ref = self.pr(TALK, {DIRECTIVE: directive_text(wish="Something else.")})
        self.assertFails(ref, "directive-rewrite", DIRECTIVE, "status M")
        self.repo.git("checkout", "-q", "-B", "claude/talk-office/%s/3" % DATE, "main")
        self.repo.git("rm", "-q", DIRECTIVE)
        self.repo.commit("delete")
        self.assertFails("claude/talk-office/%s/3" % DATE, "directive-rewrite", DIRECTIVE, "status D")
        self.repo.git("checkout", "-q", "-B", "claude/talk-office/%s/2" % DATE, "main")
        self.repo.git("mv", DIRECTIVE, "directives/%s-2.md" % DATE)
        self.repo.commit("rename")
        out = self.assertFails("claude/talk-office/%s/2" % DATE, "directive-rewrite", DIRECTIVE)
        self.assertIn("status R", out)

    def test_every_other_path_under_directives_is_the_owners(self):
        for rel in ("directives/README.md", "directives/%s-0.md" % DATE, "directives/%s-100.md" % DATE,
                    "directives/%s.md" % DATE, "directives/2026/%s.md" % DID, "directives/%s.txt" % DID,
                    "directives/CLAUDE.md"):
            with self.subTest(rel=rel):
                self.assertFails(self.pr(TALK, {rel: directive_text()}), "owner-only", rel)

    def test_an_owner_pull_request_is_not_checked(self):
        ref = self.pr("owner/directive-by-hand", {DIRECTIVE: directive_text()})
        code, out, _ = self.run_check(ref)
        self.assertEqual(code, 0, out)
        self.assertIn("not applicable (owner PR)", out)


if __name__ == "__main__":
    unittest.main()
