"""scripts/lib/directive.py: the form of a directive and the answers of a plan (docs/CONTRACTS.md
section 27.4, build package 2.6, COMPAT.md item 247)."""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from lib import directive, pack, paths  # noqa: E402

DID = "2026-12-28-1"
ROUTINES = {"talk-office": "chief_of_staff", "talk-marketing": "cmo"}


def text(did=DID, routine="talk-office", to="chief_of_staff", wish="Stop the newsletter test.", date=None,
         extra_fm="", drop=(), tail="", before=""):
    fm = [("directive_id", did), ("date", date or did.rsplit("-", 1)[0]), ("routine", routine), ("to", to)]
    lines = ["---"] + ["%s: %s" % (k, v) for k, v in fm if k not in drop]
    if extra_fm:
        lines.append(extra_fm)
    lines += ["---", ""]
    return "\n".join(lines) + before + "\n## wish\n\n%s\n%s" % (wish, tail)


def errors(**kw):
    did = kw.pop("file_id", DID)
    routines = kw.pop("routines", ROUTINES)
    return directive.validate_text(text(**kw), did, routines=routines)


class FormTest(unittest.TestCase):
    def test_a_valid_directive(self):
        self.assertEqual(errors(), [])
        self.assertEqual(errors(routine="talk-marketing", to="cmo"), [])
        self.assertEqual(errors(wish="Line one.\n\nLine two, with a number: 40% of the week."), [])
        self.assertEqual(errors(routines=None, routine="talk", to="eng_lead"), [])
        self.assertEqual(directive.KEYS, ("directive_id", "date", "routine", "to"))
        self.assertEqual(directive.SECTION, "wish")

    def test_the_routines_are_the_packs(self):
        self.assertEqual(pack.active().talk_routines, ROUTINES)

    def test_paths_and_ids(self):
        self.assertEqual(directive.directive_path(DID), "directives/%s.md" % DID)
        self.assertEqual(directive.path_directive_id("directives/%s.md" % DID), DID)
        self.assertEqual(directive.id_number("2026-12-28-99"), 99)
        self.assertEqual(directive.id_date(DID).isoformat(), "2026-12-28")
        for bad in ("2026-12-28", "2026-12-28-0", "2026-12-28-100", "2026-12-28-01", "2026-13-01-1", "2026-02-30-1",
                    "B-2026w43-01", "2026-12-28-1\n", "", None):
            with self.subTest(id=bad):
                self.assertIsNone(directive.id_date(bad))
        for p in ("directives/2026-12-28-1.txt", "directives/README.md", "directives/2026-12-28-100.md"):
            self.assertIsNone(directive.path_directive_id(p))
        # The path class and the form agree on the name.
        self.assertEqual(paths.classify("directives/%s.md" % DID), "directive")
        self.assertEqual(paths.classify("directives/2026-12-28-100.md"), "owner")

    def test_the_skeleton_needs_only_its_wish(self):
        s = directive.skeleton(DID, "talk-office", "chief_of_staff")
        self.assertEqual(directive.validate_text(s, DID, ROUTINES), ["section ## wish is empty"])
        self.assertEqual(directive.validate_text(s + "Raise the price test to the top.\n", DID, ROUTINES), [])

    def test_the_keys(self):
        for key in directive.KEYS:
            with self.subTest(missing=key):
                self.assertEqual(errors(drop=(key,)), ["front matter key '%s' is missing or empty" % key])
        self.assertEqual(errors(extra_fm="approved: yes"),
                         ["unknown front matter keys (names withheld; only the directive keys are allowed)"])
        self.assertIn("directive_id must be the id of the file name", errors(did="2026-12-28-2"))
        self.assertIn("date must be the date of the directive_id", errors(date="2026-12-27"))
        self.assertEqual(errors(routine="make"), ["routine must be a talk routine (talk or talk-<name>)"])
        self.assertEqual(errors(routine="talk-finance"), ["routine is not a talk routine of this pack"])
        self.assertEqual(errors(to="cmo"), ["to must be the main role of the routine"])
        self.assertEqual(errors(to="Chief of Staff"), ["to must be an agent id"])
        self.assertIn("the file name is not <directive_id>.md", errors(file_id="2026-02-30-1", did="2026-02-30-1")[0])
        self.assertEqual(directive.validate_text("no front matter", DID),
                         ["the front matter does not parse (flat key: value lines between --- lines)"])
        self.assertEqual(directive.validate_text(None, DID), ["the directive is not text"])

    def test_the_one_section(self):
        self.assertEqual(errors(wish=""), ["section ## wish is empty"])
        self.assertEqual(errors(wish="none"), ["section ## wish is empty"])
        self.assertEqual(errors(tail="\n## plan\n\nDo it on Monday.\n"),
                         ["a directive has one section, ## wish (other headings withheld)"])
        self.assertEqual(errors(before="\nPlease also wake the SEO agent.\n"), ["text before the section ## wish"])
        got = directive.validate_text(text().replace("## wish", "## request"), DID, ROUTINES)
        self.assertIn("section ## wish is missing", got)
        self.assertEqual(errors(wish="\n".join("Line." for _ in range(directive.MAX_WISH_LINES))), [])
        self.assertEqual(errors(wish="\n".join("Line." for _ in range(directive.MAX_WISH_LINES + 1))),
                         ["section ## wish is longer than %d lines" % directive.MAX_WISH_LINES])
        self.assertEqual(errors(wish="x" * directive.MAX_CHARS)[0],
                         "the directive is longer than %d characters" % directive.MAX_CHARS)
        self.assertEqual(errors(wish="Stop it.\x07"), ["the directive holds a control character"])

    def test_no_details_of_a_person(self):
        for wish, kind in (("Write to sam.lee@agency-mail.io about the invoice.", "email"),
                           ("Call +1 415 555 0134 first.", "phone")):
            with self.subTest(kind=kind):
                got = errors(wish=wish)
                self.assertEqual(len(got), 1)
                self.assertIn("PII (%s)" % kind, got[0])
                self.assertIn("write a role, not a person's details", got[0])
                self.assertNotIn("agency-mail", got[0])
                self.assertNotIn("415", got[0])
        self.assertEqual(errors(wish="Ask the agency's account manager for the invoice."), [])

    def test_errors_never_quote_the_file(self):
        secret = "ZEBRA-OKAPI-7"
        for kw in (dict(extra_fm="%s: yes" % secret.lower()), dict(tail="\n## %s\n\nx\n" % secret),
                   dict(routine=secret), dict(to=secret), dict(before="\n%s\n" % secret), dict(wish=secret + "\x07")):
            with self.subTest(kw=sorted(kw)):
                for e in errors(**kw):
                    self.assertNotIn(secret.lower(), e.lower())


PLAN = """# Plan 2026-w53

## Bottleneck

Activation.

## Tasks

- Bet 1, head_pmm, pricing page copy, 2026-12-30, no

## Directives

%s

## Risks

None.
"""


class AnswersTest(unittest.TestCase):
    def test_the_three_answers(self):
        plan = PLAN % ("- 2026-12-28-1: planned, B-2026w53-02\n"
                       "- 2026-12-28-2: declined, it does not serve this week's bottleneck: activation\n"
                       "- 2026-12-29-1: queued, a higher paid cap is your decision")
        self.assertEqual(directive.answer_errors(plan), [])
        self.assertEqual(directive.answers(plan), {
            "2026-12-28-1": ("planned", "B-2026w53-02"),
            "2026-12-28-2": ("declined", "it does not serve this week's bottleneck: activation"),
            "2026-12-29-1": ("queued", "a higher paid cap is your decision")})
        self.assertEqual(directive.planned_briefs(plan), {"2026-12-28-1": ["B-2026w53-02"]})
        self.assertEqual(directive.unanswered(["2026-12-28-1", "2026-12-28-3", "2026-12-29-1"], plan), ["2026-12-28-3"])
        self.assertEqual(directive.ANSWERS, ("planned", "declined", "queued"))

    def test_a_planned_answer_may_name_two_briefs(self):
        plan = PLAN % "- 2026-12-28-1: planned, B-2026w53-02 and B-2026w53-03"
        self.assertEqual(directive.planned_briefs(plan), {"2026-12-28-1": ["B-2026w53-02", "B-2026w53-03"]})

    def test_none_and_no_section(self):
        self.assertEqual(directive.answers(PLAN % "None."), {})
        self.assertEqual(directive.answer_errors(PLAN % "None."), [])
        no_section = "# Plan\n\n## Tasks\n\n- 2026-12-28-1: planned, B-2026w53-02\n"
        self.assertEqual(directive.answers(no_section), {})
        self.assertEqual(directive.answer_errors(no_section), [])
        self.assertEqual(directive.unanswered(["2026-12-28-1"], no_section), ["2026-12-28-1"])
        self.assertEqual(directive.unanswered(["2026-12-28-1"], None), ["2026-12-28-1"])

    def test_an_answer_in_another_form_answers_nothing(self):
        cases = (
            ("- 2026-12-28-1: planned", "planned needs a brief id after the comma"),
            ("- 2026-12-28-1: planned, the pricing page task", "planned names the brief id of the work"),
            ("- 2026-12-28-1: declined", "declined needs a reason after the comma"),
            ("- 2026-12-28-1: declined,", "declined needs a reason after the comma"),
            ("- 2026-12-28-1: later, next month", "the answer is one of planned, declined, queued"),
            ("- 2026-12-28-1 planned, B-2026w53-02", "is not `- <directive_id>:"),
            ("2026-12-28-1: planned, B-2026w53-02", "is not `- <directive_id>:"),
            ("We will look at 2026-12-28-1 next week.", "is not `- <directive_id>:"),
        )
        for line, needle in cases:
            with self.subTest(line=line):
                plan = PLAN % line
                self.assertEqual(directive.answers(plan), {})
                got = directive.answer_errors(plan)
                self.assertEqual(len(got), 1, got)
                self.assertIn(needle, got[0])
                self.assertEqual(directive.unanswered(["2026-12-28-1"], plan), ["2026-12-28-1"])
        twice = PLAN % "- 2026-12-28-1: declined, no\n- 2026-12-28-1: planned, B-2026w53-02"
        self.assertEqual(directive.answer_errors(twice), ["## Directives answers 2026-12-28-1 twice"])
        self.assertEqual(directive.answers(twice), {"2026-12-28-1": ("declined", "no")})

    def test_the_next_number(self):
        self.assertEqual(directive.next_number("2026-12-28", []), 1)
        self.assertEqual(directive.next_number("2026-12-28", ["2026-12-28-1", "2026-12-28-4", "2026-12-27-9", "x"]), 5)
        self.assertEqual(directive.next_number("2026-12-28", ["2026-12-28-98"]), 99)
        self.assertIsNone(directive.next_number("2026-12-28", ["2026-12-28-99"]))


if __name__ == "__main__":
    unittest.main()
