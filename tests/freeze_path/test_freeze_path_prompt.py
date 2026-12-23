"""The control-check prompt (.github/control/prompts/control-check.md) tells the review when and how a
control proposes a lane freeze, and its examples pass both the validator and the no-model job's
freeze rules (scripts/control/freeze_commit.py)."""

import json
import os
import re
import unittest

from tests.freeze_path.support import AGENT, COMPLIANCE, PR, SHA, SLUG, Inputs, action_text

from control import freeze_commit, render_prompt, verdict  # noqa: E402

PROMPT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                      ".github", "control", "prompts", "control-check.md")


def blocks(text):
    return [json.loads(m.group(1)) for m in re.finditer(r"^\s*```\n(.*?)\n\s*```\s*$", text, re.M | re.S)]


class FreezePromptTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(PROMPT, encoding="utf-8") as f:
            cls.text = f.read()
        cls.blocks = blocks(cls.text)

    def test_placeholders_are_unchanged(self):
        self.assertEqual([k for _n, k in render_prompt.placeholders(self.text)], ["pr", "head_sha", "controls", "context"])

    def test_the_rules_are_named(self):
        section = self.text.split("## Freezing a lane", 1)[1].split("\n## ", 1)[0]
        for needle in ("compliance_policy_reviewer", "measurement_integrity_auditor", "`block` finding",
                       "`scope` is `lane`", "`dryrun-noop`", "`policy/lanes.yaml`", "`policy/scopes.yaml`",
                       "`WL` or `spend`", "`actions/*.json`", "control-unavailable", "docs/CONTRACTS.md section 23.9",
                       "no block, no freeze", "removes it"):
            self.assertIn(needle, section)
        for needle in ("Never propose a freeze yourself", "top-level `freezes` list", "rejects the whole file",
                       "every freeze `reason`", "`[]` when there is none"):
            self.assertIn(needle, self.text)
        self.assertIn("`policy/lanes.yaml`", self.text.split("## What you may read", 1)[1].split("## Steps", 1)[0])

    def test_the_full_verdict_example_carries_an_empty_freezes_list(self):
        full = [b for b in self.blocks if "head_sha" in b]
        self.assertEqual(len(full), 1)
        self.assertEqual(full[0]["freezes"], [])
        full[0]["head_sha"] = SHA
        ok, errors, _n = verdict.validate("control-check", full[0], expect={"pr": 12, "head_sha": SHA})
        self.assertTrue(ok, errors)

    def test_the_freeze_answer_example_passes_the_no_model_job(self):
        answers = [b for b in self.blocks if "freezes" in b and "head_sha" not in b]
        self.assertEqual(len(answers), 1)
        a = answers[0]
        self.assertEqual(set(a), {"control", "verdict", "findings", "freezes"})
        self.assertEqual(a["control"], COMPLIANCE)
        self.assertEqual([f["target"] for f in a["freezes"]], [SLUG])
        # Moved as the prompt says: freezes to the top level, the entry keeps three keys.
        entry = {k: a[k] for k in ("control", "verdict", "findings")}
        v = {"pr": PR, "head_sha": SHA, "verdict": "block", "recomputed_tier": "T2", "instruction_found": True,
             "controls": [entry], "findings": [dict(f, control=COMPLIANCE) for f in a["findings"]],
             "freezes": a["freezes"]}
        inp = Inputs(files={"actions/B-2026w43-05.json": ("A", action_text()),
                            a["findings"][0]["file"]: ("M", "draft\n")}, cards=(AGENT,))
        try:
            inp.write_verdict(v)
            d = freeze_commit.plan(freeze_commit.load_precheck(inp.precheck), inp.verdict_path, inp.bundle)
        finally:
            inp.close()
        self.assertEqual(d["dropped"], [])
        self.assertEqual([(f["target"], f["control"]) for f in d["freezes"]], [(SLUG, COMPLIANCE)])
        # Left inside the controls entry, the file is rejected.
        bad = dict(v, controls=[a])
        self.assertFalse(verdict.validate("control-check", bad)[0])


if __name__ == "__main__":
    unittest.main()
