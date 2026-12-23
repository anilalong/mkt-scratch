"""Rerun card ids <brief_id>-r<n> (n 1 to 99): lib.cards and scripts/card.sh new and validate."""

import hashlib
import os
import sys
import tempfile
import unittest

from tests.skills import helpers
from tests.skills.helpers import make_repo, run_script

from .support import BID, OWNER, card_text, fill

ROOT = helpers.ROOT
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from lib import cards, miniyaml  # noqa: E402


def done_card(card_id, sources="briefs/%s.md, memory/01-product-facts.md" % BID, **over):
    fm = {"brief_id": BID, "agent": OWNER, "tier": "T2", "confidence": "0.8", "instruction_found": "no",
          "first_run": "no", "sources": sources, "pii_scan": "clean", "status": "done", "action_hash": "none"}
    fm.update(over)
    body = "".join("## %s\n\nnone\n\n" % s for s in cards.CARD_SECTIONS)
    return "---\n" + miniyaml.dumps(fm) + "---\n\n" + body


class RerunIdRegexTest(unittest.TestCase):
    def test_r1_to_r99_are_card_ids(self):
        for n in range(1, 100):
            cid = "%s-r%d" % (BID, n)
            with self.subTest(card_id=cid):
                self.assertTrue(cards.CARD_ID_RE.match(cid))
                self.assertEqual(cards.split_rerun_card_id(cid), (BID, n))
                self.assertEqual(cards.rerun_card_id(BID, n), cid)
                self.assertFalse(cards.BRIEF_ID_RE.match(cid), "a rerun id is not a brief id")

    def test_malformed_suffixes_are_refused(self):
        for cid in ("%s-r0" % BID, "%s-r00" % BID, "%s-r01" % BID, "%s-r100" % BID, "%s-r" % BID,
                    "%s-rx" % BID, "%s-R1" % BID, "%s-r1-r2" % BID, "%s-memory" % BID, "%s-r-1" % BID,
                    "%sr1" % BID, "%s-r1\n" % BID, "make-2026-10-20-r1", "B-2026w43-1-r1"):
            with self.subTest(card_id=cid):
                self.assertIsNone(cards.split_rerun_card_id(cid))
                if not cid.endswith("\n"):
                    self.assertFalse(cards.CARD_ID_RE.match(cid))

    def test_existing_card_ids_are_unchanged(self):
        for cid in (BID, "make-2026-10-20", "sense-2026-10-19", "retro-2026-10-23", "smoke-2026-10-18"):
            with self.subTest(card_id=cid):
                self.assertTrue(cards.CARD_ID_RE.match(cid))
                self.assertIsNone(cards.split_rerun_card_id(cid))
        for cid in ("notes", "rerun-2026-10-27", "B-2026w43-01.md"):
            self.assertFalse(cards.CARD_ID_RE.match(cid), cid)

    def test_rerun_card_id_refuses_out_of_range(self):
        for args in ((BID, 0), (BID, 100), (BID, "1"), ("B-2026w43-1", 1), ("make-2026-10-20", 1)):
            with self.subTest(args=args):
                with self.assertRaises(ValueError):
                    cards.rerun_card_id(*args)

    def test_outputs_dir(self):
        self.assertEqual(cards.rerun_outputs_dir(BID, 3), "drafts/rerun/%s/r3/" % BID)


class RerunCardValidationTest(unittest.TestCase):
    def validate(self, text, card_id="%s-r1" % BID, root=ROOT):
        return cards.validate_card_text(text, card_id=card_id, root=root)

    def test_valid_rerun_card(self):
        self.assertEqual(self.validate(done_card("%s-r1" % BID)), [])
        self.assertEqual(self.validate(done_card("%s-r99" % BID), card_id="%s-r99" % BID), [])

    def test_brief_id_is_the_original_brief(self):
        for bid in ("B-2026w43-02", "none"):
            with self.subTest(brief_id=bid):
                errs = self.validate(done_card("x", brief_id=bid))
                self.assertIn("a rerun card <brief_id>-r<n> carries the original brief's brief_id", errs)

    def test_file_name_message_names_the_rerun_form(self):
        errs = self.validate(done_card("x"), card_id="%s-r0" % BID)
        self.assertIn("card file name must be <brief_id>.md, <brief_id>-r<n>.md or <routine>-<YYYY-MM-DD>.md", errs)

    def test_action_hash_is_always_none(self):
        """A rerun prepares no action: even with actions/<brief_id>.json present the hash stays none."""
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "actions"))
            os.makedirs(os.path.join(tmp, "design"))
            with open(os.path.join(ROOT, "design", "spec.json"), "rb") as s, \
                    open(os.path.join(tmp, "design", "spec.json"), "wb") as d:
                d.write(s.read())
            payload = b'{"call": "x"}'
            with open(os.path.join(tmp, "actions", BID + ".json"), "wb") as f:
                f.write(payload)
            digest = hashlib.sha256(payload).hexdigest()
            self.assertEqual(self.validate(done_card("x"), root=tmp), [])
            errs = self.validate(done_card("x", action_hash=digest), root=tmp)
            self.assertIn("a rerun card's action_hash is none: a rerun prepares no action under actions/", errs)
            # The original brief card keeps its rule.
            self.assertEqual(cards.validate_card_text(done_card("x", action_hash=digest), card_id=BID, root=tmp), [])

    def test_blind_sources_rule(self):
        cid = "%s-r2" % BID
        allowed = ("none", "briefs/%s.md" % BID,
                   "memory/01-product-facts.md, .mkt/control-memory/05-approved-claims.md",
                   "CLAUDE.md, memory/INDEX.md, .claude/agents/head_pmm.md", "drafts/rerun/%s/r2/canvas.md" % BID,
                   "drafts/rerun/%s/r2" % BID, "cards/%s.md" % cid, "./memory/02-positioning-canvas.md",
                   "`briefs/%s.md`" % BID, "design/spec.json, docs/CONTRACTS.md")
        forbidden = ("cards/%s.md" % BID, "cards/%s-r1.md" % BID, "drafts/canvas-v1.md", "drafts",
                     "drafts/rerun/%s/r1/canvas.md" % BID, "drafts/rerun/%s/r20/x.md" % BID,
                     "drafts/rerun/%s/manifest.md" % BID, "actions/%s.json" % BID, "actions",
                     "inputs/untrusted/2026-10-20/3f2a.txt", "https://github.com/acme/mkt/pull/12",
                     "www.example.com", "memory/01-product-facts.md, Cards/%s.md" % BID,
                     "drafts/rerun/%s/r2/../../../canvas-v1.md" % BID, "./cards/%s.md" % BID)
        for sources in allowed:
            with self.subTest(allowed=sources):
                self.assertEqual(self.validate(done_card(cid, sources=sources), card_id=cid), [])
        for sources in forbidden:
            with self.subTest(forbidden=sources):
                errs = self.validate(done_card(cid, sources=sources), card_id=cid)
                self.assertEqual(errs, [cards.RERUN_SOURCES_ERROR])  # one fixed text: no source is quoted
                # Status failed records a rerun that was not blind; the card stays valid.
                self.assertEqual(self.validate(done_card(cid, sources=sources, status="failed"), card_id=cid), [])

    def test_sources_rule_applies_to_rerun_cards_only(self):
        text = done_card("x", sources="cards/%s.md, drafts/canvas-v1.md" % BID)
        self.assertEqual(cards.validate_card_text(text, card_id=BID, root=ROOT), [])
        self.assertEqual(cards.rerun_source_errors("cards/x.md", BID), [])

    def test_validate_card_reads_the_id_from_the_file_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "%s-r7.md" % BID)
            with open(path, "w") as f:
                f.write(done_card("x"))
            self.assertEqual(cards.validate_card(path, root=ROOT), [])
            bad = os.path.join(tmp, "%s-r07.md" % BID)
            with open(bad, "w") as f:
                f.write(done_card("x"))
            self.assertTrue(cards.validate_card(bad, root=ROOT))


class CardShNewRerunTest(unittest.TestCase):
    """scripts/card.sh new and validate with rerun ids, run from a template copy."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_repo(self.tmp.name, git_init=False)

    def tearDown(self):
        self.tmp.cleanup()

    def card(self, *args):
        return run_script(self.root, "card.sh", *args)

    def read(self, rel):
        with open(os.path.join(self.root, rel)) as f:
            return f.read()

    def test_new_accepts_r1_to_r99(self):
        for n in (1, 2, 9, 10, 42, 99):
            cid = "%s-r%d" % (BID, n)
            with self.subTest(card_id=cid):
                p = self.card("new", cid, "--agent", OWNER, "--tier", "T2")
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertIn("wrote cards/%s.md" % cid, p.stdout)
                fm_text, body = cards.split_front_matter(self.read("cards/%s.md" % cid))
                fm = miniyaml.loads(fm_text)
                self.assertEqual(fm["brief_id"], BID)
                self.assertEqual(fm["agent"], OWNER)
                self.assertEqual(fm["action_hash"], "none")
                self.assertEqual(list(cards.sections(body)), cards.CARD_SECTIONS)
                self.assertEqual(self.card("validate", "cards/%s.md" % cid).returncode, 1)  # empty sections
                fill(os.path.join(self.root, "cards", cid + ".md"), confidence="0.8",
                     sources="briefs/%s.md" % BID)
                p = self.card("validate", "cards/%s.md" % cid)
                self.assertEqual((p.returncode, p.stdout.strip()), (0, "ok cards/%s.md" % cid))

    def test_new_explicit_brief_must_be_the_original(self):
        cid = "%s-r1" % BID
        self.assertEqual(self.card("new", cid, "--agent", OWNER, "--brief", BID).returncode, 0)
        os.remove(os.path.join(self.root, "cards", cid + ".md"))
        for brief in ("B-2026w43-02", "none"):
            with self.subTest(brief=brief):
                p = self.card("new", cid, "--agent", OWNER, "--brief", brief)
                self.assertEqual(p.returncode, 2)
                self.assertIn("carries the original brief's brief_id", p.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.root, "cards", cid + ".md")))

    def test_new_refuses_malformed_rerun_ids(self):
        for cid in ("%s-r0" % BID, "%s-r100" % BID, "%s-r01" % BID, "%s-rx" % BID, "%s-r1 " % BID):
            with self.subTest(card_id=cid):
                p = self.card("new", cid, "--agent", OWNER)
                self.assertEqual(p.returncode, 2)
                self.assertIn("a rerun id (B-2026w43-01-r1)", p.stderr)
        self.assertEqual(sorted(os.listdir(os.path.join(self.root, "cards"))), [".gitkeep"])

    def test_new_rerun_ignores_the_brief_action_file(self):
        helpers.write(self.root, "actions/%s.json" % BID, '{"call": "x"}\n')
        self.card("new", "%s-r1" % BID, "--agent", OWNER, "--tier", "T3")
        self.assertIn("action_hash: none\n", self.read("cards/%s-r1.md" % BID))
        self.card("new", BID, "--agent", OWNER, "--tier", "T3")
        self.assertNotIn("action_hash: none\n", self.read("cards/%s.md" % BID))

    def test_new_sets_first_run_from_the_original_card(self):
        helpers.write(self.root, "cards/%s.md" % BID, card_text())
        self.card("new", "%s-r1" % BID, "--agent", OWNER)
        self.assertIn("first_run: no\n", self.read("cards/%s-r1.md" % BID))


if __name__ == "__main__":
    unittest.main()
