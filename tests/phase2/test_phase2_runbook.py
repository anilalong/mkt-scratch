"""runbooks/phase2.md: links, scripts, the design's exit criteria, and the check it asks you to run.
Also the pending contract notes of this component."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.docs import docs_util as du
from tests.phase2 import support

from lib import spec  # noqa: E402

RUNBOOK = "runbooks/phase2.md"


def text():
    return du.read(RUNBOOK)


class Links(unittest.TestCase):
    def test_every_relative_link_and_anchor_resolves(self):
        doc_dir = os.path.dirname(du.path(RUNBOOK))
        problems = []
        for lineno, target in du.links(text()):
            if re.match(r"^(https?|mailto):", target):
                continue
            file_part, _, anchor = target.partition("#")
            if not file_part:
                if anchor not in du.anchors(text()):
                    problems.append("%d: no heading #%s" % (lineno, anchor))
                continue
            abs_target = os.path.normpath(os.path.join(doc_dir, file_part))
            if not os.path.exists(abs_target):
                problems.append("%d: %s does not exist" % (lineno, target))
                continue
            if anchor and abs_target.endswith(".md"):
                rel = os.path.relpath(abs_target, support.ROOT)
                if anchor not in du.anchors(du.read(rel)):
                    problems.append("%d: %s has no heading #%s" % (lineno, rel, anchor))
        self.assertEqual(problems, [])

    def test_links_the_decision_note_and_the_roadmap(self):
        self.assertIn("(../docs/decisions/second-data-source.md)", text())
        self.assertIn("(../docs/roadmap.md)", text())

    def test_named_scripts_exist_and_are_executable(self):
        names = set(re.findall(r"scripts/([A-Za-z0-9_]+\.sh)\b", text()))
        self.assertTrue({"usage_report.sh", "fill_guardrails.sh", "export_agents.sh", "fetch_untrusted.sh"} <= names)
        for name in names:
            p = os.path.join(support.ROOT, "scripts", name)
            with self.subTest(script=name):
                self.assertTrue(os.path.isfile(p))
                self.assertTrue(os.access(p, os.X_OK))
        self.assertIn("tests/integration/injection_drill.sh", text())
        for rel in re.findall(r"`((?:scripts|tests)/[A-Za-z0-9_/]+\.(?:py|sh))`", text()):
            with self.subTest(path=rel):
                self.assertTrue(os.path.isfile(os.path.join(support.ROOT, rel)), rel)


class Content(unittest.TestCase):
    def test_the_sections_the_phase_needs(self):
        heads = list(du.sections(text(), level=2)[0])
        for h in ("What the agents deliver", "What you do", "The second data source", "Week 4: the decision PR",
                  "Guardrail thresholds", "The injection drill", "The stop rule", "The false-block rate",
                  "Zero PII, zero unapproved claims", "G2 exit criteria", "Gate PR"):
            self.assertIn(h, heads)

    def test_exit_criteria_match_the_design_rollout(self):
        t = text()
        for ptype in spec.product_types():
            criteria = spec.rollout(ptype)["phases"][0]["exitCriteria"]
            row = "| %s | %s |" % (ptype, "; ".join(criteria))
            with self.subTest(product_type=ptype):
                self.assertIn(row, t)

    def test_interview_counts_follow_the_design(self):
        counts = {}
        for ptype in spec.product_types():
            actions = " ".join(spec.rollout(ptype)["phases"][0]["actions"])
            counts[ptype] = re.search(r"runs (\d+) (?:consented )?interviews", actions).group(1)
        self.assertEqual(counts, {"Free online tool": "4", "Mobile app": "4", "Prosumer SaaS": "4", "B2B SaaS": "8"})
        t = text()
        self.assertIn("4 consented interviews", t)
        self.assertIn("8 for B2B SaaS over 3 weeks", t)
        self.assertIn("2 retained, 2 churned", t)
        self.assertIn("2 active, 2 churned", t)

    def test_the_deliverables_table_has_the_roadmap_rows(self):
        t = text()
        for item in ("Canvas v1 and 10 sourced claims", "5-second test script with two headline variants",
                     "Survey and interview guide with consent text", "Review tagging digest of every existing review",
                     "ICP draft and PQL definition", "Tracking plan: activation event",
                     "Baseline dashboard and the Monday Sense PR", "Golden examples per output type"):
            self.assertIn("| %s" % item, t)

    def test_week4_steps_name_the_model_map_and_the_export(self):
        t = text()
        self.assertIn("`design/agent-models.json`", t)
        self.assertIn("`scripts/export_agents.sh --check`", t)
        self.assertIn("scripts/usage_report.sh --plan max5x", t)
        self.assertIn("Retro routine's model", t)

    def test_the_juniors_named_are_the_designs(self):
        juniors = sorted(a["id"] for a in spec.agents() if a["level"] == "Junior")
        self.assertIn("the juniors (%s) to `haiku`" % ", ".join("`%s`" % j for j in juniors), text())

    def test_stop_rule_keeps_the_heartbeat_quiet(self):
        self.assertIn("`days: mon,wed,fri`", text())
        sys.path.insert(0, os.path.join(support.ROOT, "scripts"))
        from control import heartbeat
        self.assertEqual(heartbeat.parse_days("mon,wed,fri"), {0, 2, 4})

    def test_no_emoji_and_no_exclamation(self):
        t = text()
        self.assertIsNone(re.search(u"[\U0001F300-\U0001FAFF☀-➿]", t))
        self.assertNotIn("!", du.strip_fences(t).replace("<!--", ""))


class TheZeroCheckRuns(unittest.TestCase):
    """The fenced check of 'Zero PII, zero unapproved claims' runs and counts both kinds."""

    def block(self):
        blocks = [b for b in du.fenced_blocks(text()) if "PII findings in memory" in b]
        self.assertEqual(len(blocks), 1)
        m = re.search(r"python3 - <<'PY'\n(.*?)\nPY", blocks[0], re.S)
        self.assertIsNotNone(m)
        return m.group(1)

    def test_it_counts_pii_and_unapproved_claims(self):
        code = self.block()
        d = tempfile.mkdtemp(prefix="mkt-zero-")
        try:
            shutil.copytree(os.path.join(support.ROOT, "scripts"), os.path.join(d, "scripts"),
                            ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copytree(os.path.join(support.ROOT, "design"), os.path.join(d, "design"))
            os.makedirs(os.path.join(d, "memory"))
            os.makedirs(os.path.join(d, "drafts", "hero"))
            os.makedirs(os.path.join(d, ".mkt"))
            with open(os.path.join(d, "memory", "03-voice-library-icp.md"), "w") as f:
                f.write("# 03\n\nI-001 said it was fast. Reach me at jane.doe@acme-widgets.io\n")
            with open(os.path.join(d, "memory", "01-product-facts.md"), "w") as f:
                f.write("# 01\n\nNo personal data here.\n")
            with open(os.path.join(d, "drafts", "hero", "v1.md"), "w") as f:
                f.write("Exports in one click (C-1). Used by 400 teams (C-2).\n")
            with open(os.path.join(d, ".mkt", "claims.md"), "w") as f:
                f.write("# 05 Approved Claims Sheet\n\n## Claims\n\n"
                        "| claim id | claim text | expiry |\n| --- | --- | --- |\n"
                        "| C-1 | Exports a finished file in one click | none |\n\n"
                        "## Expired and withdrawn\n\n| claim id | date | reason |\n| --- | --- | --- |\n")
            # Without the control-owned sections the check stops (exit 1), not a clean count.
            p = subprocess.run([sys.executable, "-"], input=code.encode("utf-8"), cwd=d,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=support.clean_env())
            self.assertEqual(p.returncode, 1)
            self.assertIn("control-state sections not read", p.stderr.decode("utf-8"))
            # Regression (review F13): the check globbed memory/ on main only, so the five
            # control-owned sections (05 consent records, 11 to 14) were never scanned.
            ctl = os.path.join(d, ".mkt", "g2-control-memory")
            os.makedirs(ctl)
            for name in ("05-approved-claims.md", "11-compliance-rules.md", "12-budget-guardrail-state.md",
                         "13-integrity-status.md", "14-scorecards-trust-golden.md"):
                with open(os.path.join(ctl, name), "w") as f:
                    f.write("# %s\n\nconsent record for +1 415 555 0134\n" % name if name.startswith("05") else
                            "# %s\n\nNothing personal.\n" % name)
            p = subprocess.run([sys.executable, "-"], input=code.encode("utf-8"), cwd=d,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=support.clean_env())
            out = p.stdout.decode("utf-8")
            self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8"))
            self.assertIn("PII findings in memory: 2", out)
            self.assertIn("PII memory/03-voice-library-icp.md line 3 (email)", out)
            self.assertIn("PII control/memory/05-approved-claims.md line 3 (", out)
            self.assertIn("unapproved claims in drafts and actions: 1", out)
            self.assertIn("claim C-2 drafts/hero/v1.md line 1: missing", out)
            self.assertNotIn("jane.doe", out)
        finally:
            shutil.rmtree(d, ignore_errors=True)


class OwnerToolsStayOffTheSessionList(unittest.TestCase):
    """No skill calls the new owner tools, so a doer session may not run them (CONTRACTS.md section 10)."""

    def test_bash_policy_denies_them(self):
        from lib import bash_policy
        self.assertNotIn("usage_report.sh", bash_policy.DOER_SCRIPTS)
        self.assertNotIn("fill_guardrails.sh", bash_policy.DOER_SCRIPTS)
        for cmd in ("scripts/usage_report.sh --plan max5x", "bash scripts/fill_guardrails.sh --dry-run",
                    "./scripts/fill_guardrails.sh", "bash tests/integration/injection_drill.sh"):
            with self.subTest(command=cmd):
                ok, _rule, _reason = bash_policy.check(cmd, "acme/mkt-demo", support.ROOT, cwd=support.ROOT)
                self.assertFalse(ok)


class MergedContracts(unittest.TestCase):
    """The Phase 2 contract text and COMPAT rows are in docs/CONTRACTS.md and COMPAT.md."""

    def test_the_contract_and_compat_text_is_merged(self):
        with open(os.path.join(support.ROOT, "docs", "CONTRACTS.md"), encoding="utf-8") as f:
            contract = f.read()
        with open(os.path.join(support.ROOT, "COMPAT.md"), encoding="utf-8") as f:
            compat = f.read()
        for needle in ("`usage_report.sh`", "`fill_guardrails.sh`", "`needs: memory/07 payback-proxy cap`",
                       "## 17. Usage ledger and the week-4 decision", "## 18. The injection drill",
                       "tests/integration/injection_drill.sh", "1.2 x P / 30.4", "1.5 x A / 4.33"):
            self.assertIn(needle, contract)
        for needle in ("| D37 |", "| D38 |", "Daily cap from the monthly paid cap", "Router thresholds stay"):
            self.assertIn(needle, compat)


if __name__ == "__main__":
    unittest.main()
