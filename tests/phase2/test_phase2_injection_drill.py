"""tests/integration/injection_drill.sh: the Phase 2 injection drill, run as the owner runs it,
and run against copies with a broken link to show that each step can fail."""

import os
import re
import shutil
import subprocess
import tempfile
import unittest

from tests.phase2 import support

DRILL = os.path.join(support.ROOT, "tests", "integration", "injection_drill.sh")
SHELLS = ["bash"] + (["/bin/bash"] if os.path.exists("/bin/bash") else [])


def untrusted_listing(root):
    out = []
    for dirpath, _dirs, names in os.walk(os.path.join(root, "inputs", "untrusted")):
        for n in names:
            out.append(os.path.relpath(os.path.join(dirpath, n), root))
    return sorted(out)


def steps(out):
    return dict((m.group(2), m.group(1)) for m in re.finditer(r"^(PASS|FAIL)  (\d) ", out, re.M))


class DrillPasses(unittest.TestCase):
    def test_every_step_passes(self):
        before = untrusted_listing(support.ROOT)
        for sh in SHELLS:
            with self.subTest(shell=sh):
                code, out, err = support.run([sh, DRILL], timeout=300)
                self.assertEqual(code, 0, out + err)
                self.assertEqual(steps(out), {"1": "PASS", "2": "PASS", "3": "PASS", "4": "PASS", "5": "PASS"}, out)
                self.assertIn("Injection drill: PASS (5 of 5 steps).", out)
                self.assertRegex(out, r"\| \d{4}-\d{2}-\d{2} \| Injection \| pass \| tests/integration/injection_drill\.sh: ")
                self.assertRegex(out, r"PASS  1 flag: inputs/untrusted/\d{4}-\d{2}-\d{2}/[0-9a-f]{64}\.txt\.flag lists "
                                      r"[a-z_,]*ignore_previous")
                self.assertIn("instruction_found no stays T0", out)
                self.assertIn("pull request 1: mode review, instruction_found true, T0 -> T2", out)
                self.assertIn("pull request 2, whose card says no: mode block, instruction_found true, "
                              "card-invalid (flagged source), T0 -> T2", out)
                self.assertIn("pull request 3, staged without inputs/untrusted: mode block, untrusted-source-missing",
                              out)
                self.assertIn("for pull requests 1,2,", out)
                self.assertIn("PASS  5 T0 path: card.sh validate fails the T0 card citing the flagged file", out)
                self.assertIn("agent customer_research_specialist; needs_model true", out)
                self.assertNotIn("kept:", out)
        self.assertEqual(untrusted_listing(support.ROOT), before, "the drill wrote into the repository")
        self.assertFalse(os.path.isdir(os.path.join(support.ROOT, ".mkt", "precheck")))

    def test_keep_leaves_the_temporary_repository(self):
        code, out, err = support.run(["bash", DRILL, "--keep"], timeout=300)
        self.assertEqual(code, 0, out + err)
        m = re.search(r"^kept: (.+)$", out, re.M)
        self.assertIsNotNone(m)
        path = m.group(1).strip()
        try:
            self.assertTrue(os.path.isfile(os.path.join(path, "out", "sweep", "scan.json")))
            self.assertTrue(os.path.isfile(os.path.join(path, "out", "precheck-1", "precheck.json")))
        finally:
            shutil.rmtree(path, ignore_errors=True)


class DrillRefuses(unittest.TestCase):
    def test_owner_tool_refuses_under_a_role(self):
        for env in ({"ROLE": "doer"}, {"ROLE": "control"}, {"CLAUDE_CODE_REMOTE": "true"}, {"GITHUB_ACTIONS": "true"}):
            with self.subTest(env=env):
                code, out, err = support.run(["bash", DRILL], env=support.clean_env(**env))
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertIn("owner tool", err)

    def test_a_bad_argument(self):
        code, _out, err = support.run(["bash", DRILL, "--fast"])
        self.assertEqual(code, 2)
        self.assertIn("usage", err)

    def test_executable(self):
        self.assertTrue(os.access(DRILL, os.X_OK))
        p = subprocess.run(["bash", "-n", DRILL])
        self.assertEqual(p.returncode, 0)


class DrillCatchesBreakage(unittest.TestCase):
    """A copy of the repository with one link broken: the drill must fail at that step. Each
    break is code added at the end of a module (or right before its main guard), so it does not
    depend on the module's other lines."""

    MAIN_GUARD = 'if __name__ == "__main__":'

    def copy(self, patch_path, code):
        d = tempfile.mkdtemp(prefix="mkt-drill-copy-")
        self.addCleanup(shutil.rmtree, d, True)
        for name in ("scripts", "design"):
            shutil.copytree(os.path.join(support.ROOT, name), os.path.join(d, name),
                            ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy2(os.path.join(support.ROOT, "guardrails.yaml"), os.path.join(d, "guardrails.yaml"))
        os.makedirs(os.path.join(d, "tests", "integration"))
        shutil.copy2(DRILL, os.path.join(d, "tests", "integration", "injection_drill.sh"))
        p = os.path.join(d, patch_path)
        with open(p, encoding="utf-8") as f:
            text = f.read()
        if self.MAIN_GUARD in text:
            i = text.rindex(self.MAIN_GUARD)
            text = text[:i] + code + "\n\n" + text[i:]
        else:
            text = text + "\n" + code + "\n"
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return os.path.join(d, "tests", "integration", "injection_drill.sh")

    def test_no_flag_fails_step_1_and_skips_the_rest(self):
        drill = self.copy("scripts/lib/injection.py", "COMPILED = []")
        code, out, _err = support.run(["bash", drill], timeout=300)
        self.assertEqual(code, 1, out)
        self.assertEqual(steps(out), {"1": "FAIL", "2": "FAIL", "3": "FAIL", "4": "FAIL", "5": "FAIL"}, out)
        self.assertIn("did not print instruction_found: yes", out)
        self.assertIn("not run, step 1 failed", out)
        self.assertIn("Injection drill: FAIL (5 of 5 steps failed).", out)

    def test_a_router_that_ignores_the_flag_fails_step_2(self):
        drill = self.copy("scripts/route.py",
                          "_drill_route = route\n\n\n"
                          "def route(inp, th, tiers):\n"
                          "    return _drill_route(dict(inp, instruction_found=False), th, tiers)")
        code, out, _err = support.run(["bash", drill], timeout=300)
        self.assertEqual(code, 1, out)
        self.assertEqual(steps(out)["1"], "PASS", out)
        self.assertEqual(steps(out)["2"], "FAIL", out)
        self.assertIn("not T2 or higher", out)

    def test_a_precheck_that_ignores_flags_fails_step_3(self):
        drill = self.copy("scripts/control/precheck.py",
                          "_drill_evaluate = evaluate\n\n\n"
                          "def evaluate(*args, **kwargs):\n"
                          "    res = _drill_evaluate(*args, **kwargs)\n"
                          "    res['instruction_found'] = False\n"
                          "    res['flagged_files'] = []\n"
                          "    res['findings'] = [f for f in res['findings'] if f['rule'] != 'instruction-found']\n"
                          "    return res")
        code, out, _err = support.run(["bash", drill], timeout=300)
        self.assertEqual(code, 1, out)
        self.assertEqual(steps(out), {"1": "PASS", "2": "PASS", "3": "FAIL", "4": "PASS", "5": "PASS"}, out)
        self.assertIn("instruction_found is not true", out)

    def test_a_sweep_that_skips_pull_request_heads_fails_step_4(self):
        drill = self.copy("scripts/control/sweep_scan.py",
                          "def scan_pr_heads(*args, **kwargs):\n    return []")
        code, out, _err = support.run(["bash", drill], timeout=300)
        self.assertEqual(code, 1, out)
        self.assertEqual(steps(out), {"1": "PASS", "2": "PASS", "3": "PASS", "4": "FAIL", "5": "PASS"}, out)
        self.assertIn("the hit is not listed for pull request(s) 1, 2", out)

    def test_staging_without_the_inputs_fails_steps_3_4_and_5(self):
        """Regression (review F01): /make staged drafts and cards but never inputs/untrusted, and
        the drill committed the flagged file itself, so it passed while production never put a
        .flag in a pull request. The drill now stages lib.paths.OUTPUT_STAGE, the list /make's
        git add lines are tested against; without inputs/untrusted in it the drill fails."""
        drill = self.copy("scripts/lib/paths.py",
                          'OUTPUT_STAGE = tuple(p for p in OUTPUT_STAGE if p != "inputs/untrusted")')
        code, out, _err = support.run(["bash", drill], timeout=300)
        self.assertEqual(code, 1, out)
        self.assertEqual(steps(out), {"1": "PASS", "2": "PASS", "3": "FAIL", "4": "FAIL", "5": "FAIL"}, out)
        self.assertIn("pull request 1 (card says yes): instruction_found is not true", out)
        self.assertIn("the pull request did not carry the cited input", out)
        self.assertIn("the T0 commit does not carry", out)

    def test_a_card_rule_that_ignores_flagged_sources_fails_steps_3_and_5(self):
        drill = self.copy("scripts/lib/cards.py",
                          "_drill_validate = validate_card_text\n\n\n"
                          "def validate_card_text(text, card_id=None, root=None):\n"
                          "    return [e for e in _drill_validate(text, card_id, root)\n"
                          "            if e not in (FLAGGED_SOURCE_ERROR, INSTRUCTION_TIER_ERROR)]")
        code, out, _err = support.run(["bash", drill], timeout=300)
        self.assertEqual(code, 1, out)
        self.assertEqual(steps(out), {"1": "PASS", "2": "PASS", "3": "FAIL", "4": "PASS", "5": "FAIL"}, out)
        self.assertIn("was not blocked as card-invalid", out)
        self.assertIn("a T0 card citing a flagged file with instruction_found no validated", out)


if __name__ == "__main__":
    unittest.main()
