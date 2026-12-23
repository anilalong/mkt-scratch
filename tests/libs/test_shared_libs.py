import hashlib
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from lib import cards, miniyaml, paths, pii, spec  # noqa: E402


def make_card(**over):
    fm = {
        "brief_id": "B-2026w43-01", "agent": "positioning_messaging_specialist", "tier": "T2",
        "confidence": "0.8", "instruction_found": "no", "first_run": "yes",
        "sources": "inputs/untrusted/2026-10-20/a.txt", "pii_scan": "clean",
        "status": "done", "action_hash": "none",
    }
    fm.update(over)
    body = "\n".join(f"## {s}\n\nnone\n" for s in cards.CARD_SECTIONS)
    return "---\n" + miniyaml.dumps(fm) + "---\n\n" + body


class MiniYamlTest(unittest.TestCase):
    def test_kill_rows(self):
        text = """# kill switch
rows:
  - scope: agent   # one agent
    target: content_writer
    reason: "planted claim: test"
    at: 2026-10-20T08:00:00Z
  - scope: all
    target: '*'
"""
        d = miniyaml.loads(text)
        self.assertEqual(len(d["rows"]), 2)
        self.assertEqual(d["rows"][0]["target"], "content_writer")
        self.assertEqual(d["rows"][0]["reason"], "planted claim: test")
        self.assertEqual(d["rows"][0]["at"], "2026-10-20T08:00:00Z")
        self.assertEqual(d["rows"][1]["target"], "*")

    def test_empty_and_scalars(self):
        d = miniyaml.loads("rows: []\nday0: \"\"\nphase:\ncanvas_gate: no\nawake:\n  - cmo\n  - head_pmm\n")
        self.assertEqual(d, {"rows": [], "day0": "", "phase": "", "canvas_gate": "no", "awake": ["cmo", "head_pmm"]})

    def test_map(self):
        d = miniyaml.loads("router:\n  t2_spend_per_day: 1\n  t3_spend_per_day: 500\n")
        self.assertEqual(d["router"]["t3_spend_per_day"], "500")

    def test_roundtrip(self):
        data = {"agents": [{"id": "cmo", "level": "L0", "first_wake": "", "lanes": "stop_all=L3", "paused": "no"}],
                "note": "a: b # c", "empty": []}
        self.assertEqual(miniyaml.loads(miniyaml.dumps(data)), data)

    def test_rejects_unsupported(self):
        for bad in ["rows: [a, b]\n", "a:\n  - x: 1\n      y: 2\n", "  a: 1\n", "a: 1\na: 2\n", "a: {b: 1}\n", "a:\n\t- x\n"]:
            with self.assertRaises(miniyaml.MiniYamlError, msg=bad):
                miniyaml.loads(bad)


class PiiTest(unittest.TestCase):
    def test_finds(self):
        for text, kind in [
            ("contact jane.doe@gmail.com now", "email"),
            ("call +1 415 555 0132", "phone"),
            ("call (415) 555-0132", "phone"),
            ("card 4111 1111 1111 1111", "card_number"),
            ("ssn 123-45-6789", "ssn"),
            ("iban GB82 WEST 1234 5698 7654 32", "iban"),
        ]:
            kinds = {f["kind"] for f in pii.scan(text)}
            self.assertIn(kind, kinds, text)

    def test_ignores(self):
        for text in [
            "user u_83af2 at example: test@example.com",
            "date 2026-10-20 time 08:00:00Z week 2026-w43",
            "sha " + hashlib.sha256(b"x").hexdigest(),
            "B-2026w43-01 and cards/B-2026w43-01.md",
            "n >= 50, 15 points, 1,000 visitors, $500 per day",
            "version 2.1.296 and port 8080",
        ]:
            self.assertEqual(pii.scan(text), [], text)

    def test_no_text_in_findings(self):
        f = pii.scan("x jane@acme.io")[0]
        self.assertNotIn("jane", repr(f))


class CardTest(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(cards.validate_card_text(make_card(), card_id="B-2026w43-01", root=ROOT), [])

    def test_planted_email_fails(self):
        text = make_card().replace("## learning\n\nnone", "## learning\n\nAsk bob.smith@acme-corp.com")
        errs = cards.validate_card_text(text, card_id="B-2026w43-01", root=ROOT)
        self.assertTrue(any("PII" in e for e in errs), errs)
        self.assertFalse(any("bob.smith" in e for e in errs))

    def test_missing_key_and_section(self):
        text = make_card().replace("tier: T2\n", "")
        self.assertTrue(cards.validate_card_text(text, root=ROOT))
        text = make_card().replace("## verdict\n\nnone\n", "")
        errs = cards.validate_card_text(text, root=ROOT)
        self.assertIn("missing section '## verdict'", errs)

    def test_bad_values(self):
        errs = cards.validate_card_text(make_card(confidence="1.5", tier="T9", agent="nobody"), root=ROOT)
        self.assertEqual(len(errs), 3, errs)

    def test_no_brief_card_needs_no_sections(self):
        text = "---\n" + miniyaml.dumps({
            "brief_id": "none", "agent": "chief_of_staff", "tier": "T0", "confidence": "1",
            "instruction_found": "no", "first_run": "no", "sources": "none", "pii_scan": "clean",
            "status": "no-brief", "action_hash": "none"}) + "---\nNo open brief today.\n"
        self.assertEqual(cards.validate_card_text(text, card_id="make-2026-10-20", root=ROOT), [])

    def test_action_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "actions"))
            os.makedirs(os.path.join(tmp, "design"))
            with open(os.path.join(ROOT, "design", "spec.json"), "rb") as s, open(os.path.join(tmp, "design", "spec.json"), "wb") as d:
                d.write(s.read())
            payload = b'{"call": "x"}'
            with open(os.path.join(tmp, "actions", "B-2026w43-01.json"), "wb") as f:
                f.write(payload)
            good = hashlib.sha256(payload).hexdigest()
            self.assertEqual(cards.validate_card_text(make_card(action_hash=good), root=tmp), [])
            self.assertTrue(cards.validate_card_text(make_card(action_hash="0" * 64), root=tmp))
            self.assertTrue(cards.validate_card_text(make_card(), root=tmp))


class PathsTest(unittest.TestCase):
    def test_classify(self):
        self.assertTrue(paths.is_doer_writable("drafts/x.md"))
        self.assertTrue(paths.is_doer_writable("/repo/cards/B-1.md", root="/repo"))
        self.assertTrue(paths.is_doer_writable("memory/02-positioning-canvas.md"))
        self.assertTrue(paths.is_doer_writable("memory/enable-list.yaml"))
        self.assertTrue(paths.is_doer_writable("memory/00-intake.md"))
        self.assertEqual(paths.classify("memory/00-intake.md"), "intake")
        self.assertTrue(paths.AGENT_RENAME_RE.match(".claude/agents/cmo.md"))
        for p in [".claude/settings.json", ".claude/agents/cmo.md", "memory/OWNERS", "memory/INDEX.md",
                  "scripts/x.sh", "../etc/passwd", "/etc/passwd", "drafts/../.github/x", "CLAUDE.md",
                  "memory/05-approved-claims.md"]:
            self.assertFalse(paths.is_doer_writable(p, root="/repo"), p)

    def test_agent_rename_rule(self):
        """The one wake and pause rule of protected-paths and merge-audit rule 4 (review of template PR #1, M1)."""
        self.assertEqual(paths.agent_rename_id("agents-dormant/cmo.md", ".claude/agents/cmo.md"), "cmo")
        self.assertEqual(paths.agent_rename_id(".claude/agents/cmo.md", "agents-dormant/cmo.md"), "cmo")
        for old, new in (("agents-dormant/cmo.md", ".claude/agents/seo_strategist.md"),
                         ("agents-dormant/cmo.md", "agents-dormant/cmo.md"),
                         (".claude/agents/cmo.md", ".claude/agents/cmo.md"),
                         ("agents-dormant/cmo.md", "drafts/cmo.md"), ("agents-dormant/CMO.md", ".claude/agents/CMO.md"),
                         ("agents-dormant/cmo.md\n", ".claude/agents/cmo.md\n"), (None, ".claude/agents/cmo.md"),
                         ("agents-dormant/x/cmo.md", ".claude/agents/x/cmo.md")):
            with self.subTest(old=old, new=new):
                self.assertIsNone(paths.agent_rename_id(old, new))
        for ref in ("claude/plan/2026-w45", "claude/intake/2026-10-31", "claude/plan/x/y"):
            self.assertTrue(paths.agent_rename_branch(ref), ref)
        for ref in ("claude/make/2026-10-20/B-2026w43-01", "claude/planx", "claude/plan", "plan/2026-w45", "",
                    None, "owner/claude/plan/x", "eng/plan/2026-w45"):
            self.assertFalse(paths.agent_rename_branch(ref), ref)

    def test_hook_paths(self):
        """What a checkout, switch, new branch or push must hold as main does (review of template PR #1, M2)."""
        self.assertEqual(paths.hook_paths(), (".claude/settings.json", ".claude/settings.local.json", ".claude/hooks/",
                                              "pack.json", "eng/pack.json", "scripts/lib/", "design/spec.json"))
        for p in (".claude/settings.json", ".claude/hooks/hooks.py", ".claude/hooks", "scripts/lib/bash_policy.py",
                  "scripts/lib", "pack.json", "eng/pack.json", "design/spec.json", ".Claude/Hooks/hooks.py",
                  ".claude/settings.local.json"):
            self.assertTrue(paths.is_hook_path(p), p)
        for p in (".claude/agents/cmo.md", ".claude/skills/make/SKILL.md", "scripts/card.py", "scripts/libx/a.py",
                  ".claude/settings.jsonx", "design/agent-models.json", "drafts/pack.json", "", None):
            self.assertFalse(paths.is_hook_path(p), p)

    def test_script_only_paths(self):
        """Hooks and scripts write these; a branch may carry them, a session may not write them."""
        for p in ("inputs/untrusted/2026-10-20/a.txt", "inputs/untrusted/2026-10-20/a.txt.flag",
                  "ledger/audit/2026-10-20/s.tsv", "cards/make-2026-10-18.failed", "cards/X.FAILED",
                  "inputs/untrusted"):
            with self.subTest(path=p):
                self.assertTrue(paths.is_script_only(p))
                self.assertFalse(paths.is_doer_writable(p))
                self.assertEqual(paths.classify(p), "always")
        for p in ("cards/B-2026w43-01.md", "cards/sub/x.failed", "drafts/x.failed", "ledger/usage.md"):
            with self.subTest(path=p):
                self.assertFalse(paths.is_script_only(p))


class MemorySectionPathsTest(unittest.TestCase):
    """The doer-writable section files are the sections of the table that live on main."""

    def test_every_main_section_is_doer_writable(self):
        for row in spec.MEMORY_SECTIONS:
            with self.subTest(path=row[3]):
                self.assertEqual(paths.is_doer_writable(row[3]), row[4] == "main")
                if row[4] == "main" and row[0] != 0:
                    self.assertTrue(paths.MEMORY_SECTION_RE.match(row[3]))

    def test_a_number_outside_the_table_is_not(self):
        for p in ("memory/05-approved-claims.md", "memory/11-compliance-rules.md", "memory/20-next.md",
                  "memory/21-x.md", "memory/18-revenue-ledger.txt", "memory/sub/18-revenue-ledger.md"):
            with self.subTest(path=p):
                self.assertFalse(paths.is_doer_writable(p))


class SpecTest(unittest.TestCase):
    def test_counts(self):
        ids = spec.agent_ids(ROOT)
        self.assertEqual(len(ids), len(set(ids)))
        pods = [p["id"] for p in spec.load_spec(ROOT)["pods"]]
        self.assertEqual(len(pods), len(set(pods)))
        for a in spec.agents(ROOT):
            self.assertIn(a["pod"], pods, a["id"])
            self.assertTrue(a["reportsTo"] == "human" or a["reportsTo"] in ids, a["id"])
        self.assertEqual(len(spec.control_ids(ROOT)), 5)
        self.assertEqual([row[0] for row in spec.MEMORY_SECTIONS], list(range(20)))
        self.assertEqual([r[0] for r in spec.memory_sections_for_owner("chief_of_staff")], [16, 19])
        self.assertEqual(spec.memory_section_for_owner("chief_of_staff")[0], 16)
        self.assertEqual([r[0] for r in spec.memory_sections_for_owner("finance_lead")], [18])
        self.assertEqual(spec.memory_sections_for_owner("content_writer"), [])
        self.assertIsNone(spec.memory_section_for_owner("content_writer"))
        for pt in spec.product_types(ROOT):
            self.assertEqual(len(spec.foundation_agents(pt, ROOT)), 12, pt)
        owners = {row[2] for row in spec.MEMORY_SECTIONS} - {"human"}
        self.assertTrue(owners <= set(spec.agent_ids(ROOT)))

    def test_departments(self):
        """A department is a group of pods with one head (docs/CONTRACTS.md section 27.1). The
        control pod is in none, and no pod is in two."""
        depts = spec.departments(ROOT)
        self.assertEqual([d["id"] for d in depts], ["office", "marketing", "finance"])
        pods = [p["id"] for p in spec.load_spec(ROOT)["pods"]]
        seen = []
        for d in depts:
            with self.subTest(department=d["id"]):
                self.assertEqual(sorted(d), ["head", "id", "name", "pods"])
                self.assertTrue(d["pods"])
                for pod in d["pods"]:
                    self.assertIn(pod, pods)
                    self.assertNotIn(pod, seen)
                    seen.append(pod)
                self.assertEqual(spec.department_of(d["head"], ROOT), d["id"])
                self.assertEqual(spec.manager_of(d["head"], ROOT), "human")
        self.assertEqual(sorted(set(pods) - set(seen)), ["control"])
        self.assertEqual(spec.department_of("chief_of_staff", ROOT), "office")
        self.assertEqual(spec.department_of("finance_lead", ROOT), "finance")
        self.assertEqual(spec.department_of("cmo", ROOT), "marketing")
        self.assertEqual(spec.department_of("seo_strategist", ROOT), "marketing")
        self.assertIsNone(spec.department_of("budget_controller", ROOT))
        self.assertIsNone(spec.department_of("nobody", ROOT))

    def test_department_rollout(self):
        for pt in spec.product_types(ROOT):
            with self.subTest(product_type=pt):
                first = spec.rollout(pt, ROOT)["phases"][0]["name"]
                self.assertEqual(spec.department_rollout(pt, ROOT), [
                    {"department": "office", "cap": 1,
                     "phases": [{"name": "Office", "from": first, "agents": ["chief_of_staff"]}]},
                    {"department": "finance", "cap": 2,
                     "phases": [{"name": "Revenue ledger", "from": first, "agents": ["finance_lead"]}]}])
                # Day 0 still wakes the chief of staff with the Foundation set, and never finance.
                self.assertIn("chief_of_staff", spec.foundation_agents(pt, ROOT))
                self.assertNotIn("finance_lead", spec.foundation_agents(pt, ROOT))
        self.assertEqual(spec.department_rollout("No such type", ROOT), [])


if __name__ == "__main__":
    unittest.main()
