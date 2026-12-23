"""lib.pii.scan(text, ids): the vendor ids a control script validated are skipped where they stand as
whole tokens; nothing else is skipped, so real PII next to them is still found."""

import unittest

from tests.pii_ids import support as s

from lib import pii  # noqa: E402
from control import github, state_commit as sc  # noqa: E402


def kinds(text, ids=()):
    return [f["kind"] for f in pii.scan(text, ids)]


class ScanIdsTest(unittest.TestCase):
    def test_a_luhn_valid_campaign_id_is_a_card_number_without_ids(self):
        for cid in (s.CAMPAIGN, s.CAMPAIGN19):
            with self.subTest(cid=cid):
                self.assertEqual(kinds("pause %s now" % cid), ["card_number"])
                self.assertEqual(kinds("pause %s now" % cid, [cid]), [])
                self.assertTrue(pii.is_clean("pause %s now" % cid, [cid]))

    def test_whole_occurrences_in_every_place_a_control_script_writes_them(self):
        for text in ("page: lower %s on dryrun:noop not paused" % s.CAMPAIGN,
                     "tripped on `%s`: 61.0" % s.CAMPAIGN,
                     "| done: pause %s |" % s.CAMPAIGN,
                     "guardrail g02: %s" % s.CAMPAIGN,
                     "the campaign %s." % s.CAMPAIGN,
                     "%s: paused" % s.CAMPAIGN,
                     "(%s)" % s.CAMPAIGN,
                     s.CAMPAIGN):
            with self.subTest(text=text):
                self.assertTrue(pii.scan(text))
                self.assertEqual(kinds(text, [s.CAMPAIGN]), [])

    def test_an_id_inside_a_longer_token_is_not_skipped(self):
        # A digit, a letter, a dash, a dot, + or @ next to it makes it part of something else.
        for text in ("9%s" % s.CAMPAIGN, "%s7" % s.CAMPAIGN, "+%s" % s.CAMPAIGN, "%s@acme-corp.com" % s.CAMPAIGN,
                     "x%s" % s.CAMPAIGN, "%s.5" % s.CAMPAIGN):
            with self.subTest(text=text):
                masked = pii._mask_ids(text, [s.CAMPAIGN])
                self.assertEqual(masked, text, "nothing masked")

    def test_real_pii_around_an_id_is_still_found(self):
        text = "pause %s; card %s; mail jane.doe@acme-corp.com; call 555-123-4567" % (s.CAMPAIGN, s.CARD)
        self.assertEqual(kinds(text, [s.CAMPAIGN]), ["card_number", "email", "phone"])
        # The positions of the other findings do not move.
        self.assertEqual(pii.scan(text, [s.CAMPAIGN])[0]["column"], pii.scan(text)[1]["column"])

    def test_free_text_is_never_an_id(self):
        # An "id" with a space or longer than 64 characters is ignored: a caller cannot skip free text.
        for bad in (s.CARD, "jane.doe@acme-corp.com", "a" * 65, "", None, 1202):
            with self.subTest(bad=bad):
                self.assertFalse(pii.is_id(bad))
        self.assertEqual(kinds("card %s" % s.CARD, [s.CARD]), ["card_number"])
        self.assertEqual(kinds("mail jane.doe@acme-corp.com", ["jane.doe@acme-corp.com"]), ["email"])
        self.assertEqual(kinds("mail jane.doe@acme-corp.com", ["jane.doe"]), ["email"], "x@ still reads as an email")

    def test_only_an_id_that_looks_like_pii_on_its_own_is_skipped(self):
        # 4111 is a whole token of the card (spaces join it), and passes the scan alone: it is never
        # masked, so it cannot hide the card it is part of. Only an id that fails the scan by itself
        # needs the exemption, and masking it removes that id and nothing else.
        self.assertTrue(pii.is_id("4111"))
        self.assertEqual(pii._mask_ids("pause %s" % s.CARD, ["4111", "1111"]), "pause %s" % s.CARD)
        self.assertEqual(kinds("pause %s" % s.CARD, ["4111", "1111", s.CAMPAIGN]), ["card_number"])
        self.assertEqual(kinds("pause %s %s" % (s.CAMPAIGN, s.CARD), [s.CAMPAIGN]), ["card_number"])


class WritersTest(unittest.TestCase):
    """The writers a control script calls take the same ids."""

    def test_the_issue_guard(self):
        with self.assertRaises(github.Refused):
            github._clean_text("pause %s" % s.CAMPAIGN, "the issue body")
        self.assertEqual(github._clean_text("pause %s" % s.CAMPAIGN, "the issue body", ids=[s.CAMPAIGN]),
                         "pause %s" % s.CAMPAIGN)
        with self.assertRaises(github.Refused):
            github._clean_text("pause %s, card %s" % (s.CAMPAIGN, s.CARD), "the issue body", ids=[s.CAMPAIGN])

    def test_the_ledger_cell_guard(self):
        table = ("| time (UTC) | action id | lane | agent | PR | merge commit | action_hash | outcome | undo |\n"
                 "| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n")
        cols = ["2026-10-19T10:16:00Z", "lower-0123456789ab", "dryrun:noop", "budget_controller", "-", "-", "h" * 64,
                "recorded (dryrun:noop): would pause %s" % s.CAMPAIGN, "-"]
        with self.assertRaises(sc.Refused):
            sc.ledger_append(table, cols)
        out = sc.ledger_append(table, cols, ids=[s.CAMPAIGN])
        self.assertIn("would pause %s |" % s.CAMPAIGN, out)
        cols[8] = s.CARD
        with self.assertRaises(sc.Refused):
            sc.ledger_append(table, cols, ids=[s.CAMPAIGN])


if __name__ == "__main__":
    unittest.main()
