"""The Phase 4 and Phase 5 runbooks: links and anchors, named files, the gate criteria against the
roadmap, the drill flags against the script, length limits; and the pending contract notes."""

import os
import re
import sys
import unittest

from tests.docs import docs_util as du
from tests.phase5 import support

import template_sync as ts  # noqa: E402

RUNBOOKS = ("runbooks/template-sync.md", "runbooks/new-product.md", "runbooks/phase4.md", "runbooks/phase5.md")
# Files the Phase 4 builders write; a runbook may name one before it lands (the test skips it then).
OTHER_BUILDERS = (
    "scripts/new_lane.sh", "policy/lanes.yaml", ".github/workflows/ship-dryrun-noop.yml",
    ".github/workflows/undo-dryrun-noop.yml", "scripts/lanes/dryrun_noop.py", "tests/integration/forced_trip_drill.sh",
)
_PATH = re.compile(r"`((?:scripts|tests|\.github|policy|runbooks|docs|control-state-layout|ledger|memory)/"
                   r"[A-Za-z0-9_./-]+)`")


def text(rel):
    return du.read(rel)


def roadmap_bullets(title):
    """The bullets under '**Exit criteria, <title>.**' in docs/roadmap.md."""
    body = du.read("docs/roadmap.md").split("**Exit criteria, %s.**" % title, 1)[1]
    out = []
    for line in body.strip().split("\n"):
        if not line.startswith("- "):
            break
        out.append(line[2:].strip())
    return out


class LinksAndFiles(unittest.TestCase):
    def test_every_relative_link_and_anchor_resolves(self):
        for rel in RUNBOOKS:
            doc_dir = os.path.dirname(du.path(rel))
            problems = []
            body = text(rel)
            for lineno, target in du.links(body):
                if re.match(r"^(https?|mailto):", target):
                    continue
                file_part, _, anchor = target.partition("#")
                if not file_part:
                    if anchor not in du.anchors(body):
                        problems.append("%d: no heading #%s" % (lineno, anchor))
                    continue
                abs_target = os.path.normpath(os.path.join(doc_dir, file_part))
                if not os.path.exists(abs_target):
                    problems.append("%d: %s does not exist" % (lineno, target))
                    continue
                if anchor and abs_target.endswith(".md"):
                    trel = os.path.relpath(abs_target, support.ROOT)
                    if anchor not in du.anchors(du.read(trel)):
                        problems.append("%d: %s has no heading #%s" % (lineno, trel, anchor))
            with self.subTest(runbook=rel):
                self.assertEqual(problems, [])

    def test_named_files_exist(self):
        missing, deferred = [], []
        for rel in RUNBOOKS:
            for path in sorted(set(_PATH.findall(du.strip_fences(text(rel))))):
                path = path.rstrip(".")
                if path.endswith("/") or os.path.exists(os.path.join(support.ROOT, path)):
                    continue
                if path in OTHER_BUILDERS:
                    deferred.append("%s names %s" % (rel, path))
                else:
                    missing.append("%s names %s" % (rel, path))
        self.assertEqual(missing, [])
        if deferred:
            self.skipTest("written by another builder, not there yet: " + "; ".join(deferred))

    def test_named_scripts_are_executable(self):
        for rel in RUNBOOKS:
            for name in set(re.findall(r"`(?:bash )?((?:scripts|tests/integration)/[A-Za-z0-9_]+\.sh)\b", text(rel))):
                p = os.path.join(support.ROOT, name)
                if not os.path.exists(p) and name in OTHER_BUILDERS:
                    continue
                with self.subTest(runbook=rel, script=name):
                    self.assertTrue(os.access(p, os.X_OK), name)


class Shape(unittest.TestCase):
    def test_title_pass_and_length(self):
        for rel in RUNBOOKS:
            t = text(rel)
            with self.subTest(runbook=rel):
                self.assertTrue(t.startswith("# "))
                self.assertIn("Pass", t)
                self.assertIsNone(re.search(u"[\U0001F300-\U0001FAFF☀-➿]", t))
                self.assertNotIn("!", du.strip_fences(t).replace("<!--", ""))
        # The index test of tests/config holds these two to one page.
        for rel in ("runbooks/template-sync.md", "runbooks/new-product.md"):
            self.assertLessEqual(len(text(rel).splitlines()), 80, rel)

    def test_the_stubs_are_replaced(self):
        for rel in ("runbooks/template-sync.md", "runbooks/new-product.md"):
            with self.subTest(runbook=rel):
                self.assertNotIn("Stub.", text(rel))
                self.assertNotIn("(draft)", text(rel))


class TemplateSyncRunbook(unittest.TestCase):
    def test_the_classes_are_the_tools(self):
        t = text("runbooks/template-sync.md")
        for path in ts.EXCLUDED_DIRS + ts.EXCLUDED_FILES + ts.REGENERATED_DIRS + ts.REGENERATED_FILES + \
                ts.MERGED_FILES:
            with self.subTest(path=path):
                self.assertIn("`%s`" % path, t)
        for needle in ("`scripts/template_sync.sh --dry-run`", "template-sync/<date>",
                       "scripts/gen_agents.sh --trust-ref origin/control-state", "git remote add template",
                       "A fix found in a product goes to the template first", "`control-state-layout/`",
                       "`design/spec.json`", "no manual fix"):
            self.assertIn(needle, t)

    def test_every_refusal_has_a_row(self):
        t = text("runbooks/template-sync.md")
        for needle in ("uncommitted or untracked changes", "not `main`, or `main` is not `origin/main`",
                       "the branch exists", "the source is a product repository", "cannot merge `guardrails.yaml`"):
            self.assertIn(needle, t)


class NewProductRunbook(unittest.TestCase):
    def test_links_and_items(self):
        t = text("runbooks/new-product.md")
        self.assertIn("(day0.md)", t)
        self.assertIn("(phase5.md#the-isolation-drill)", t)
        for needle in ("`mkt-bot`", "`control-state`", "`MKT_DAILY_RUN_CEILING`", "`COMPAT.md`", "Console workspace",
                       "Analytics key and project", "Routines", "environment", "100 scheduled runs per hour", "hook-spike",
                       "Name the other product nowhere"):
            with self.subTest(needle=needle):
                self.assertIn(needle, t)


class Phase4Runbook(unittest.TestCase):
    def test_g4_and_g4b_criteria_follow_the_roadmap(self):
        t = text("runbooks/phase4.md")
        for needle in ("One real T2 live action ran through", "The hash, age and kill-at-merge refusal drills and the "
                       "undo drill passed.", "The numeric guardrail job ran green for 7 days on the dry run, and one "
                       "forced trip paused the test campaign within the SLA.", "The Console workspace spend and the "
                       "plan window both stayed under their limits for 4 weeks.",
                       "The 15-minute schedule ran 7 days on real spend with zero false trips.",
                       "One forced trip paused the platform within the SLA.", "Zero overspend events.",
                       "The spend ledger matches the vendor invoice within 5 percent.",
                       "week 17 at the earliest for a mobile app, week 23 or later"):
            with self.subTest(needle=needle):
                self.assertIn(needle, t)
        for bullet in roadmap_bullets("G4"):
            first = bullet.split(". ")[0].replace("`ship-<lane>`", "`ship-<slug>`")
            with self.subTest(bullet=first):
                self.assertIn(first, t)

    def test_the_drills_and_the_lane_names(self):
        t = text("runbooks/phase4.md")
        for drill in ("Hash refusal", "Age refusal", "Kill at merge", "Undo", "T1 gate", "Forced trip"):
            self.assertIn("| %s |" % drill, t)
        for needle in ("73 hours", "within 24 hours", "below 8", "`lane-<slug>`", "`dryrun:noop`",
                       "`scripts/new_lane.sh --check`", "`policy/lanes.yaml`", "exactly `true`"):
            self.assertIn(needle, t)
        try:
            sys.path.insert(0, support.SCRIPTS)
            from lanes import registry
        except ImportError:
            self.skipTest("scripts/lanes/registry.py is not there yet")
        names = registry.names("dryrun:noop")
        self.assertIn("`%s`" % names["environment"], t)
        # The lane names are the pattern row of CONTRACTS.md 16.2 (LANE_NAME in tests/integration):
        # the runbook names the drill lane's switch and the pattern, beside its registry field.
        self.assertIn("`%s`" % names["enabled_variable"], t)
        self.assertIn("`MKT_LANE_<SLUG>_ENABLED` (`enabled_variable`)", t)
        self.assertIn(names["ship_workflow"], t)
        self.assertIn(names["undo_workflow"], t)


class Phase5Runbook(unittest.TestCase):
    def test_g5_criteria_are_the_roadmaps(self):
        t = text("runbooks/phase5.md")
        bullets = roadmap_bullets("G5")
        self.assertEqual(len(bullets), 4)
        for b in bullets:
            with self.subTest(bullet=b):
                self.assertIn(b, t)

    def test_the_drill_command_uses_the_scripts_flags(self):
        t = text("runbooks/phase5.md")
        blocks = [b for b in du.fenced_blocks(t) if "isolation_drill.sh" in b]
        self.assertEqual(len(blocks), 1)
        drill = support.read("tests/integration/isolation_drill.sh")
        flags = set(re.findall(r"(--p[12][a-z-]*|--[a-z]+)\b", blocks[0]))
        self.assertTrue({"--p1", "--p2", "--p1-name", "--p2-name", "--p1-analytics-id", "--p2-analytics-id"} <= flags)
        for flag in flags:
            with self.subTest(flag=flag):
                self.assertIn('"%s"' % flag, drill)
        for flag in ("--p1-id", "--p2-id"):
            self.assertIn(flag, t)

    def test_cadence_revisit_list_and_stop_rule(self):
        t = text("runbooks/phase5.md")
        for needle in ("(new-product.md)", "(template-sync.md)", "(scope-audit.md)", "(secret-rotation.md)",
                       "cap of 30", "Managed Agents", "`claude-code-action`", "Claude Projects", "A Team plan",
                       "A second claude.ai account", "Any cross-product page", "week 21 at the earliest",
                       "week 24 at the earliest", "never by repository name or link", "`ISOLATION_CANARY`"):
            with self.subTest(needle=needle):
                self.assertIn(needle, t)


class MergedContracts(unittest.TestCase):
    """The Phase 5 contract text, COMPAT rows and index rows are merged (CONTRACTS.md section 25)."""

    def test_the_contract_section(self):
        t = du.read("docs/CONTRACTS.md")
        self.assertIn("## 25. Template sync and product isolation (Phase 5)", t)
        sec = t.split("## 25. ", 1)[1]
        for needle in ("`scripts/template_sync.sh`", "`tests/integration/isolation_drill.sh`", "GENERATOR_CODE",
                       "`template-sync/<date>`", "Held back", "`ISOLATION_CANARY=mkt-canary-<24 hex>`"):
            with self.subTest(needle=needle):
                self.assertIn(needle, sec)
        for path in ts.EXCLUDED_DIRS + ts.EXCLUDED_FILES + ts.REGENERATED_DIRS + ts.REGENERATED_FILES:
            self.assertIn("`%s`" % path, sec)
        # The three amendments: sections 10, 15 and 19 name the sync.
        self.assertIn("`template_sync.sh` (section 25.1)", t)
        self.assertIn("follows the template through the template sync (section 25)", t)
        self.assertIn("Template sync (P5, section 25)", t)
        self.assertFalse(os.path.isdir(os.path.join(support.ROOT, "docs", "contracts-pending")))

    def test_compat_rows_and_index_rows(self):
        t = du.read("COMPAT.md")
        for row in ("D59", "D60", "D61", "D62", "D63"):
            self.assertIn("| %s |" % row, t)
        self.assertIn("Never name the other product here.", t)
        index = du.read("runbooks/README.md")
        self.assertIn("| [phase4.md](phase4.md) | P4 |", index)
        self.assertIn("| [phase5.md](phase5.md) | P5 |", index)


if __name__ == "__main__":
    unittest.main()
