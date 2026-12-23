"""scripts/template_sync.sh: path classes, exclusions and regenerated paths, deletions, modes, the
held-back design, refusals, dry run and no change, on temporary template and product repositories."""

import importlib.util
import os
import re
import subprocess
import unittest

from tests.phase5 import support
from tests.integration.test_integration_day0_flow import seed_tree
from tests.repo_state import seed_read

import template_sync as ts  # noqa: E402  (support puts scripts/ on sys.path)

DATE = "2026-11-02"
BRANCH = "template-sync/" + DATE

# Every class of path, with the template's v1 text. CLAUDE.md, guardrails.yaml and the intake are
# the template's real files, read from its seed (a product has filled its own).
TEMPLATE_FILES = {
    "README.md": "# mkt-template\n",
    ".gitignore": ".mkt/\n__pycache__/\n*.pyc\n",
    "scripts/tool.sh": "#!/bin/bash\necho v1\n",
    "scripts/gen_agents.py": "# generator v1\n",
    "scripts/lib/helper.py": "VALUE = 1\n",
    "runbooks/old.md": "# Old\n",
    "runbooks/keep.md": "# Keep\n",
    ".github/workflows/tests.yml": "name: tests\n",
    "design/spec.json": "{\"v\": 1}\n",
    "design/agent-models.json": "{\"cmo\": \"sonnet\"}\n",
    "policy/scopes.yaml": "release: 1\n",
    "policy/lanes.yaml": "lanes: []\n",
    "policy/README.md": "# Policy\n",
    "agents-dormant/cmo.md": "cmo v1\n",
    ".claude/agents/.gitkeep": "",
    ".claude/settings.json": "{}\n",
    "control-state-layout/control/kill.yaml": "rows: []\n",
    "memory/INDEX.md": "# Memory index\n",
    "memory/01-product-facts.md": "# 01\n",
    "plan/README.md": "# Plans\n",
    "briefs/.gitkeep": "",
    "cards/.gitkeep": "",
    "drafts/.gitkeep": "",
    "actions/.gitkeep": "",
    "inputs/untrusted/.gitkeep": "",
    "ledger/drills.md": "# Drills\n",
    "COMPAT.md": "# Compatibility record\n",
}
EXECUTABLE = ("scripts/tool.sh",)

# What every product changes after Day 0 (never synced or merged back).
PRODUCT_EDITS = {
    "memory/01-product-facts.md": "# 01\n\nThe product exports files.\n",
    "COMPAT.md": "# Compatibility record\n\nD1 filled.\n",
    "design/agent-models.json": "{\"cmo\": \"opus\"}\n",
    "policy/lanes.yaml": "lanes:\n  - id: ghost:wl\n",
    "policy/scopes.yaml": "release: 1\n# product levels\n",
    ".claude/agents/cmo.md": "cmo v1\n",
    "ledger/drills.md": "# Drills\n\n| 2026-10-20 | Kill row | pass | x |\n",
    "plan/foundation.md": "# Foundation\n",
    ".github/workflows/ship-ghost-wl.yml": "name: ship-ghost-wl\n",
    "scripts/lanes_local.py": "LOCAL = 1\n",
}


def product_claude_md(text):
    return text.replace("This repository is the marketing department of one product.",
                        "This repository is the marketing department of Acme Notes.", 1)


class SyncCase(support.GitCase):
    """A template repository and a product cloned from it, with an origin and the template remote."""

    def setUp(self):
        support.GitCase.setUp(self)
        self.tpl = os.path.join(self.tmp, "mkt-template")
        os.makedirs(self.tpl)
        self.git(self.tpl, "init", "-q")
        files = dict(TEMPLATE_FILES)
        files["CLAUDE.md"] = seed_read("CLAUDE.md")
        files["guardrails.yaml"] = seed_read("guardrails.yaml")
        files["memory/00-intake.md"] = seed_read("memory/00-intake.md")
        for rel, text in files.items():
            self.write(self.tpl, rel, text, executable=rel in EXECUTABLE)
        self.commit_all(self.tpl, "template v1")

        self.origin = os.path.join(self.tmp, "origin.git")
        self.git(self.tmp, "init", "-q", "--bare", self.origin)
        self.prod = os.path.join(self.tmp, "mkt-acme")
        self.git(self.tmp, "clone", "-q", self.tpl, self.prod)
        self.git(self.prod, "remote", "rename", "origin", "template")
        self.git(self.prod, "remote", "add", "origin", self.origin)
        # Day 0 and later product work.
        self.write(self.prod, "memory/00-intake.md",
                   seed_read("memory/00-intake.md").replace('product_type: ""', 'product_type: "Mobile app"', 1))
        self.write(self.prod, "CLAUDE.md", product_claude_md(seed_read("CLAUDE.md")))
        guard = seed_read("guardrails.yaml")
        guard = guard.replace('t2_spend_per_day: ""', 't2_spend_per_day: "10"', 1)
        guard = guard.replace("    days: mon-fri\n    expected_by_local: \"\"",
                              "    days: mon,wed,fri\n    expected_by_local: \"07:30\"", 1)
        self.write(self.prod, "guardrails.yaml", guard)
        for rel, text in PRODUCT_EDITS.items():
            self.write(self.prod, rel, text)
        self.commit_all(self.prod, "product day 0")
        self.git(self.prod, "push", "-q", "origin", "main")
        self.git(self.prod, "fetch", "-q", "origin")
        self.git(self.prod, "fetch", "-q", "template")
        self.product_main = self.git(self.prod, "rev-parse", "main")

    def template_change(self, edits=None, removes=(), executable=()):
        for rel, text in (edits or {}).items():
            self.write(self.tpl, rel, text, executable=rel in executable)
        for rel in removes:
            self.remove(self.tpl, rel)
        sha = self.commit_all(self.tpl, "template change")
        if "template" in self.git(self.prod, "remote").split():
            self.git(self.prod, "fetch", "-q", "template")
        return sha

    def sync(self, *args, **kw):
        argv = ["bash", support.SYNC_SH, "--date", DATE] + list(args)
        return self.run_cmd(argv, kw.pop("cwd", self.prod), env_extra=kw.pop("env", None))

    def blob(self, root, ref, rel):
        return self.git(root, "rev-parse", "%s:%s" % (ref, rel))

    def changed(self, a, b):
        return sorted(self.git(self.prod, "diff", "--name-only", a, b).split())

    def show(self, ref, rel):
        return self.git(self.prod, "show", "%s:%s" % (ref, rel))


class ClassifyTest(unittest.TestCase):
    def test_every_class(self):
        cases = {
            "excluded": ["memory/INDEX.md", "memory/00-intake.md", "memory/proposals/README.md", "plan/foundation.md",
                         "briefs/B-2026w43-01.md", "cards/x.md", "drafts/a/b.md", "actions/x.json",
                         "inputs/untrusted/2026-10-20/a.txt", "ledger/drills.md", "ledger/usage.md",
                         "ledger/audit/2026-10-20/s.tsv", "design/agent-models.json", "policy/lanes.yaml",
                         # The owner's queue (CONTRACTS.md section 29.3): the asks are this product's.
                         "asks/A-2026w52-01.md", "asks/README.md"],
            "seeded": ["policy/analytics-queries/cloudflare/funnel.sql", "policy/analytics-queries/README.md",
                       "policy/analytics-queries/posthog/pageviews.sql",
                       # The Search Console product-term list (CONTRACTS.md section 21): the product's own words.
                       "policy/search-console/terms.txt",
                       # The memory sections of release R2 (CONTRACTS.md section 8): added once.
                       "memory/18-revenue-ledger.md", "memory/19-company-plan.md"],
            "regenerated": [".claude/agents/cmo.md", ".claude/agents/.gitkeep", "agents-dormant/cmo.md",
                            "policy/scopes.yaml"],
            "merged": ["guardrails.yaml", "CLAUDE.md", "COMPAT.md", "policy/mandate.yaml"],
            "template": ["README.md", "CODEOWNERS", ".gitignore", "scripts/card.sh", "scripts/lib/paths.py",
                         ".claude/settings.json", ".claude/hooks/hooks.py", ".claude/skills/make/SKILL.md",
                         ".github/workflows/ship-dryrun-noop.yml", "design/spec.json", "policy/README.md",
                         "policy/always-human.md", "control-state-layout/control/kill.yaml", "docs/CONTRACTS.md",
                         "runbooks/day0.md", "tests/phase5/support.py", "memoryx.md", "docs/COMPAT.md",
                         "scripts/memory/x.py", "ledger.md", "policy/analytics-queries.md", "scripts/analytics.py"],
        }
        for want, paths in cases.items():
            for p in paths:
                with self.subTest(path=p):
                    self.assertEqual(ts.classify(p), want)

    def test_generator_code_is_the_drift_checks(self):
        path = os.path.join(support.SCRIPTS, "checks", "agents-drift.py")
        spec = importlib.util.spec_from_file_location("mkt_agents_drift_for_phase5", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(tuple(ts.GENERATOR_CODE), tuple(mod.GENERATOR_CODE))
        self.assertEqual(ts.SPEC, mod.gen_agents.SPEC_FILE)
        self.assertEqual(set(ts.REGENERATED_FILES), {mod.gen_agents.SCOPES_PATH})
        self.assertEqual(set(d.rstrip("/") for d in ts.REGENERATED_DIRS), set(mod.AGENT_DIRS))
        self.assertIn(mod.gen_agents.MODELS_FILE, ts.EXCLUDED_FILES)
        self.assertTrue(mod.gen_agents.ENABLE_LIST.startswith("memory/"))

    def test_the_template_itself_is_classified(self):
        """The template's own files: 42 agent files and policy/scopes.yaml are regenerated, four files merged."""
        out = subprocess.run(["git", "-C", support.ROOT, "ls-files", "-z"], stdout=subprocess.PIPE).stdout
        counts = {}
        for p in out.decode("utf-8").split("\0"):
            if p:
                counts[ts.classify(p)] = counts.get(ts.classify(p), 0) + 1
        self.assertGreater(counts.get("template", 0), 200)
        self.assertGreaterEqual(counts.get("regenerated", 0), 43)
        self.assertEqual(counts.get("merged"), 4)
        self.assertEqual(sorted(ts.MERGED_FILES),
                         ["CLAUDE.md", "COMPAT.md", "guardrails.yaml", "policy/mandate.yaml"])


class SyncFlowTest(SyncCase):
    def test_writes_only_template_owned_changes_on_a_branch(self):
        tsha = self.template_change(
            edits={"scripts/tool.sh": "#!/bin/bash\necho v2\n", "scripts/new.sh": "#!/bin/bash\necho new\n",
                   "runbooks/new.md": "# New\n", "memory/INDEX.md": "# Memory index v2\n",
                   "memory/02-canvas.md": "# 02\n", "COMPAT.md": "# Compatibility record v2\n",
                   "design/agent-models.json": "{\"cmo\": \"haiku\"}\n", "policy/lanes.yaml": "lanes: [] # v2\n",
                   "policy/scopes.yaml": "release: 2\n", "agents-dormant/cmo.md": "cmo v2\n",
                   "agents-dormant/new_agent.md": "new\n", "ledger/drills.md": "# Drills v2\n",
                   "plan/README.md": "# Plans v2\n", "control-state-layout/control/kill.yaml": "rows: [] # v2\n",
                   "CLAUDE.md": seed_read("CLAUDE.md").replace("## Roles", "## Roles and hosts", 1)},
            removes=("runbooks/old.md",), executable=("scripts/new.sh",))
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.git(self.prod, "symbolic-ref", "--short", "HEAD"), BRANCH)
        self.assertEqual(self.git(self.prod, "rev-parse", "main"), self.product_main, "main moved")
        self.assertEqual(self.git(self.prod, "rev-parse", BRANCH + "^"), self.product_main)
        self.assertEqual(self.git(self.prod, "rev-list", "--count", "main.." + BRANCH), "1")
        self.assertEqual(self.git(self.prod, "status", "--porcelain"), "")
        self.assertEqual(self.changed("main", BRANCH),
                         ["CLAUDE.md", "control-state-layout/control/kill.yaml", "runbooks/new.md", "runbooks/old.md",
                          "scripts/new.sh", "scripts/tool.sh"])
        # Template-owned files are the template's blobs and modes.
        for rel in ("scripts/tool.sh", "scripts/new.sh", "runbooks/new.md", "control-state-layout/control/kill.yaml"):
            with self.subTest(path=rel):
                self.assertEqual(self.blob(self.prod, BRANCH, rel), self.blob(self.tpl, "main", rel))
        mode = self.git(self.prod, "ls-tree", BRANCH, "scripts/new.sh").split()[0]
        self.assertEqual(mode, "100755")
        # Excluded and regenerated paths are the product's; so is COMPAT.md, which gains nothing from a
        # template text without rows (merged: the product's lines are the base).
        for rel in ("memory/INDEX.md", "memory/01-product-facts.md", "memory/00-intake.md", "COMPAT.md",
                    "design/agent-models.json", "policy/lanes.yaml", "policy/scopes.yaml", "agents-dormant/cmo.md",
                    ".claude/agents/cmo.md", "ledger/drills.md", "plan/README.md", "plan/foundation.md"):
            with self.subTest(path=rel):
                self.assertEqual(self.blob(self.prod, BRANCH, rel), self.blob(self.prod, "main", rel))
        for rel in ("memory/02-canvas.md", "agents-dormant/new_agent.md"):
            code_, _o, _e = self.run_cmd(["git", "cat-file", "-e", "%s:%s" % (BRANCH, rel)], self.prod)
            self.assertNotEqual(code_, 0, rel)
        # Product-only files under template-owned paths stay.
        for rel in (".github/workflows/ship-ghost-wl.yml", "scripts/lanes_local.py"):
            self.assertEqual(self.blob(self.prod, BRANCH, rel), self.blob(self.prod, "main", rel))
        # CLAUDE.md: the template's change, the product's first paragraph.
        claude = self.show(BRANCH, "CLAUDE.md")
        self.assertIn("marketing department of Acme Notes.", claude)
        self.assertIn("## Roles and hosts", claude)
        # The output.
        self.assertIn("template_sync: template template/main at %s" % tsha[:12], out)
        self.assertIn("2 added, 2 updated, 1 deleted, 1 merged", out)
        self.assertRegex(out, r"deleted \(the template removed them\) \(1\):\n    runbooks/old\.md")
        self.assertRegex(out, r"kept: only in this product, never in the template \(2\):\n"
                              r"    \.github/workflows/ship-ghost-wl\.yml\n    scripts/lanes_local\.py")
        self.assertIn("not synced, product-owned", out)
        self.assertRegex(out, r"not synced, product-owned, \d+ files differ from the template: "
                              r"design/agent-models\.json, ledger/ \(1\), memory/ \(4\), plan/ \(2\), policy/lanes\.yaml")
        self.assertIn("not copied, regenerated by scripts/gen_agents.sh", out)
        self.assertIn("wrote branch %s" % BRANCH, out)
        self.assertIn("scripts/gen_agents.sh --trust-ref origin/control-state", out)
        self.assertIn("git push origin %s" % BRANCH, out)
        self.assertIn("control-state-layout/ changed (control-state-layout/control/kill.yaml)", out)
        self.assertNotIn("gh pr", out)
        msg = self.git(self.prod, "log", "-1", "--format=%B", BRANCH)
        self.assertIn("Template: template/main at %s" % tsha, msg)
        # Nothing was pushed.
        self.assertNotIn(BRANCH, self.git(self.origin, "for-each-ref", "--format=%(refname)"))

    def test_guardrails_keep_the_products_values(self):
        guard = seed_read("guardrails.yaml").replace('trigger: "> 120% of daily cap"',
                                                    'trigger: "> 125% of daily cap"', 1)
        self.template_change(edits={"guardrails.yaml": guard})
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        merged = self.show(BRANCH, "guardrails.yaml")
        self.assertIn('trigger: "> 125% of daily cap"', merged)
        self.assertIn('t2_spend_per_day: "10"', merged)
        self.assertIn('    days: mon,wed,fri\n    expected_by_local: "07:30"', merged)
        self.assertEqual(self.changed("main", BRANCH), ["guardrails.yaml"])
        self.assertIn("guardrails.yaml: the template's file with this product's values", out)

    def test_a_local_clone_of_the_template_works_as_source(self):
        self.git(self.prod, "remote", "remove", "template")
        self.template_change(edits={"scripts/tool.sh": "#!/bin/bash\necho v3\n", "runbooks/new.md": "# New\n"},
                             removes=("runbooks/old.md",), executable=("scripts/tool.sh",))
        code, out, err = self.sync("--template", self.tpl)
        self.assertEqual(code, 0, out + err)
        self.assertIn("(branch main)", out)
        self.assertEqual(self.changed("main", BRANCH), ["runbooks/new.md", "runbooks/old.md", "scripts/tool.sh"])
        for rel in ("scripts/tool.sh", "runbooks/new.md"):
            self.assertEqual(self.blob(self.prod, BRANCH, rel), self.blob(self.tpl, "main", rel))
        self.assertEqual(self.git(self.prod, "ls-tree", BRANCH, "scripts/tool.sh").split()[0], "100755")
        # Only main of the clone counts: another branch and the working tree are ignored.
        self.git(self.tpl, "checkout", "-q", "-b", "wip")
        self.write(self.tpl, "scripts/tool.sh", "#!/bin/bash\necho wip\n", executable=True)
        self.commit_all(self.tpl, "wip")
        self.write(self.tpl, "README.md", "dirty\n")
        self.git(self.prod, "checkout", "-q", "main")
        code, out, err = self.sync("--template", self.tpl, "--dry-run")
        self.assertEqual(code, 0, out + err)
        self.assertIn("1 added, 1 updated, 1 deleted", out)

    def test_deletes_only_what_the_template_removed(self):
        # The product's own file never was in the template: it stays even though the template lacks it.
        self.template_change(removes=("runbooks/keep.md",))
        code, out, err = self.sync("--dry-run")
        self.assertEqual(code, 0, out + err)
        self.assertRegex(out, r"deleted \(the template removed them\) \(1\):\n    runbooks/keep\.md")
        self.assertIn("    scripts/lanes_local.py", out.split("kept:", 1)[1])

    def test_a_product_path_that_looks_like_a_pattern_is_kept(self):
        """The history check reads paths literally: runbooks/[k]eep.md is not runbooks/keep.md."""
        self.write(self.prod, "runbooks/[k]eep.md", "# product note\n")
        self.commit_all(self.prod, "product note")
        self.git(self.prod, "push", "-q", "origin", "main")
        self.git(self.prod, "fetch", "-q", "origin")
        self.template_change(edits={"scripts/tool.sh": "#!/bin/bash\necho v2\n"}, executable=("scripts/tool.sh",))
        code, out, err = self.sync("--dry-run")
        self.assertEqual(code, 0, out + err)
        self.assertIn("    runbooks/[k]eep.md", out.split("kept:", 1)[1])
        self.assertIn(", 0 deleted,", out)
        self.assertNotIn("the template removed them", out)

    def test_the_design_waits_when_the_generator_changes(self):
        self.template_change(edits={"scripts/gen_agents.py": "# generator v2\n", "design/spec.json": "{\"v\": 2}\n"})
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.changed("main", BRANCH), ["scripts/gen_agents.py"])
        self.assertRegex(out, r"held back for a second sync \(1\):\n    design/spec\.json")
        self.assertIn("Do not regenerate agent files on this branch", out)
        self.assertIn("run scripts/template_sync.sh again: it brings design/spec.json", out)
        self.assertIn("Held back: design/spec.json", self.git(self.prod, "log", "-1", "--format=%B"))
        # After the merge the second sync brings the design and asks to regenerate.
        self.git(self.prod, "checkout", "-q", "main")
        self.git(self.prod, "merge", "-q", "--ff-only", BRANCH)
        self.git(self.prod, "push", "-q", "origin", "main")
        self.git(self.prod, "fetch", "-q", "origin")
        code, out, err = self.sync("--date", "2026-11-03")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.changed("main", "template-sync/2026-11-03"), ["design/spec.json"])
        self.assertIn("Regenerate the agent files", out)

    def test_a_design_change_alone_is_synced(self):
        self.template_change(edits={"design/spec.json": "{\"v\": 2}\n"})
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.changed("main", BRANCH), ["design/spec.json"])
        self.assertNotIn("held back", out)

    def test_a_second_run_after_the_merge_changes_nothing(self):
        self.template_change(edits={"scripts/tool.sh": "#!/bin/bash\necho v2\n",
                                    "CLAUDE.md": seed_read("CLAUDE.md").replace("## Roles", "## Roles v2", 1),
                                    "guardrails.yaml": seed_read("guardrails.yaml") + "# tail\n"})
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.git(self.prod, "checkout", "-q", "main")
        self.git(self.prod, "merge", "-q", "--ff-only", BRANCH)
        self.git(self.prod, "push", "-q", "origin", "main")
        self.git(self.prod, "fetch", "-q", "origin")
        before = self.refs(self.prod)
        code, out, err = self.sync("--dry-run")
        self.assertEqual(code, 0, out + err)
        self.assertIn("template_sync: no change", out)
        self.assertEqual(self.refs(self.prod), before)
        code, out, err = self.sync("--date", "2026-11-03")
        self.assertEqual(code, 0, out + err)
        self.assertIn("no branch written", out)
        self.assertNotIn("template-sync/2026-11-03", self.refs(self.prod))

    def test_no_change_writes_no_branch(self):
        before = self.refs(self.prod)
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.assertIn("template_sync: no change", out)
        self.assertEqual(self.refs(self.prod), before)

    def test_dry_run_writes_nothing(self):
        self.template_change(edits={"scripts/tool.sh": "#!/bin/bash\necho v2\n"})
        before = self.refs(self.prod)
        objects = self.git(self.prod, "count-objects", "-v")
        code, out, err = self.sync("--dry-run")
        self.assertEqual(code, 0, out + err)
        self.assertIn("dry run: no branch written, no file changed", out)
        self.assertIn("Run it again without --dry-run", out)
        self.assertEqual(self.refs(self.prod), before)
        self.assertEqual(self.git(self.prod, "count-objects", "-v"), objects)
        self.assertEqual(self.git(self.prod, "status", "--porcelain"), "")
        self.assertEqual(self.git(self.prod, "symbolic-ref", "--short", "HEAD"), "main")

    def test_calls_no_gh(self):
        self.template_change(edits={"scripts/tool.sh": "#!/bin/bash\necho v2\n"})
        fake = os.path.join(self.tmp, "bin")
        log = os.path.join(self.tmp, "gh.log")
        self.write(fake, "gh", "#!/bin/bash\necho \"$@\" >> %s\nexit 1\n" % log, executable=True)
        code, out, err = self.sync(env={"PATH": fake + os.pathsep + self.env["PATH"]})
        self.assertEqual(code, 0, out + err)
        self.assertFalse(os.path.exists(log), "gh was called")


class ModeTest(SyncCase):
    def test_a_mode_change_alone_is_synced(self):
        self.template_change(edits={"runbooks/keep.md": "# Keep\n"}, executable=("runbooks/keep.md",))
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.assertIn("0 added, 1 updated", out)
        self.assertEqual(self.git(self.prod, "ls-tree", BRANCH, "runbooks/keep.md").split()[0], "100755")


class FullTemplateTest(support.GitCase):
    """The template's real tree as the source (in a product, turned back into the template's seed
    by seed_tree: all 42 agents dormant, a blank intake), and a product made from it after Day 0
    and Phase 2."""

    def test_a_product_of_this_template_has_nothing_to_sync_but_the_template_change(self):
        out = subprocess.run(["git", "-C", support.ROOT, "ls-files", "-z"], stdout=subprocess.PIPE).stdout
        tpl = os.path.join(self.tmp, "mkt-template")
        os.makedirs(tpl)
        self.git(tpl, "init", "-q")
        for rel in out.decode("utf-8").split("\0"):
            src = os.path.join(support.ROOT, rel)
            if not rel or not os.path.isfile(src):
                continue
            with open(src, "rb") as f:
                data = f.read()
            dst = os.path.join(tpl, rel)
            if not os.path.isdir(os.path.dirname(dst)):
                os.makedirs(os.path.dirname(dst))
            with open(dst, "wb") as f:
                f.write(data)
            os.chmod(dst, 0o755 if os.access(src, os.X_OK) else 0o644)
        seed_tree(tpl)
        self.commit_all(tpl, "template")
        prod = os.path.join(self.tmp, "mkt-acme")
        self.git(self.tmp, "clone", "-q", tpl, prod)
        self.git(prod, "remote", "rename", "origin", "template")
        # Day 0, Phase 1 and Phase 2 edits of the product.
        import fill_guardrails
        guard, _c = fill_guardrails.apply(support.read("guardrails.yaml", prod), fill_guardrails.plan_rows(1500, 400))
        self.write(prod, "guardrails.yaml", guard.replace('expected_by_local: ""', 'expected_by_local: "07:30"'))
        self.write(prod, "CLAUDE.md", product_claude_md(support.read("CLAUDE.md", prod)))
        self.write(prod, "memory/00-intake.md", support.read("memory/00-intake.md", prod).replace(
            'product_type: ""', 'product_type: "Mobile app"', 1))
        self.git(prod, "mv", "agents-dormant/cmo.md", ".claude/agents/cmo.md")
        self.commit_all(prod, "day 0")
        code, out, err = self.run_cmd(["bash", support.SYNC_SH, "--date", DATE, "--dry-run"], prod)
        self.assertEqual(code, 0, out + err)
        self.assertIn("template_sync: no change", out)
        self.assertIn("regenerated by scripts/gen_agents.sh, 2 files differ", out)
        # A change in the template comes through, and only it.
        with open(os.path.join(tpl, "runbooks", "kill.md"), "a", encoding="utf-8") as f:
            f.write("\nOne more line.\n")
        self.commit_all(tpl, "template change")
        self.git(prod, "fetch", "-q", "template")
        code, out, err = self.run_cmd(["bash", support.SYNC_SH, "--date", DATE], prod)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.git(prod, "diff", "--name-only", "main", BRANCH), "runbooks/kill.md")


class RefusalTest(SyncCase):
    def setUp(self):
        SyncCase.setUp(self)
        self.template_change(edits={"scripts/tool.sh": "#!/bin/bash\necho v2\n"})

    def assertRefused(self, code, out, err, needle, exit_code=1):
        self.assertEqual(code, exit_code, out + err)
        self.assertIn(needle, err)
        self.assertNotIn("refs/heads/" + BRANCH, self.refs(self.prod))

    def test_uncommitted_change(self):
        self.write(self.prod, "scripts/tool.sh", "#!/bin/bash\necho local edit\n", executable=True)
        code, out, err = self.sync()
        self.assertRefused(code, out, err, "uncommitted or untracked")
        self.assertIn("local edit", support.read("scripts/tool.sh", self.prod), "the edit was lost")

    def test_staged_change(self):
        self.write(self.prod, "runbooks/keep.md", "# Keep, staged\n")
        self.git(self.prod, "add", "runbooks/keep.md")
        self.assertRefused(*self.sync(), needle="uncommitted or untracked")

    def test_untracked_file(self):
        self.write(self.prod, "notes.txt", "scratch\n")
        self.assertRefused(*self.sync(), needle="1 uncommitted or untracked change")

    def test_an_ignored_file_is_fine(self):
        self.write(self.prod, ".mkt/first-wake.txt", "cmo\n")
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)

    def test_not_on_main(self):
        self.git(self.prod, "checkout", "-q", "-b", "owner/work")
        self.assertRefused(*self.sync(), needle="not main")

    def test_main_differs_from_origin(self):
        self.write(self.prod, "runbooks/keep.md", "# Keep, local commit\n")
        self.commit_all(self.prod, "local only")
        self.assertRefused(*self.sync(), needle="main is not origin/main")

    def test_the_branch_exists(self):
        self.git(self.prod, "branch", BRANCH)
        code, out, err = self.sync()
        self.assertEqual(code, 1, out + err)
        self.assertIn("already exists", err)
        code, out, err = self.sync("--dry-run")
        self.assertEqual(code, 0, out + err)

    def test_the_branch_exists_on_origin(self):
        self.git(self.prod, "update-ref", "refs/remotes/origin/" + BRANCH, self.product_main)
        self.assertRefused(*self.sync(), needle="already exists")

    def test_a_product_as_source_is_refused(self):
        """One way: run in the template with a product clone as --template."""
        code, out, err = self.run_cmd(["bash", support.SYNC_SH, "--date", DATE, "--template", self.prod], self.tpl)
        self.assertEqual(code, 1, out + err)
        self.assertIn("one way", err)
        self.assertEqual(self.git(self.tpl, "for-each-ref", "--format=%(refname)", "refs/heads/template-sync"), "")

    def test_the_clone_itself_as_source(self):
        code, out, err = self.sync("--template", self.prod)
        self.assertEqual(code, 2, out + err)
        self.assertIn("this repository itself", err)
        code, out, err = self.sync("--template", os.path.join(self.prod, "scripts"))
        self.assertEqual(code, 2, out + err)

    def test_an_unknown_template(self):
        self.git(self.prod, "remote", "remove", "template")
        code, out, err = self.sync()
        self.assertEqual(code, 2, out + err)
        self.assertIn("git remote add template", err)
        code, out, err = self.sync("--template", "no/such/ref")
        self.assertEqual(code, 2, out + err)
        code, out, err = self.sync("--template", self.tmp)
        self.assertEqual(code, 2, out + err)
        self.assertIn("not a git repository", err)

    def test_a_bad_date(self):
        for bad in ("2026-13-01", "2026-1-2", "tomorrow"):
            with self.subTest(date=bad):
                code, out, err = self.run_cmd(["bash", support.SYNC_SH, "--date", bad], self.prod)
                self.assertEqual(code, 2, out + err)

    def test_outside_a_repository(self):
        code, out, err = self.run_cmd(["bash", support.SYNC_SH, "--date", DATE], self.tmp)
        self.assertEqual(code, 2, out + err)

    def test_an_unparsable_guardrails_file_stops_it(self):
        self.write(self.prod, "guardrails.yaml", "rows:\n\t- id: g01\n")
        self.commit_all(self.prod, "broken")
        self.git(self.prod, "push", "-q", "origin", "main")
        self.git(self.prod, "fetch", "-q", "origin")
        code, out, err = self.sync()
        self.assertEqual(code, 2, out + err)
        self.assertIn("cannot merge", err)
        self.assertNotIn("refs/heads/" + BRANCH, self.refs(self.prod))

    def test_owner_tool_refuses_under_a_role(self):
        for env in ({"ROLE": "doer"}, {"ROLE": "control"}, {"CLAUDE_CODE_REMOTE": "true"}, {"GITHUB_ACTIONS": "true"}):
            for argv in (["bash", support.SYNC_SH], ["python3", support.SYNC_PY]):
                with self.subTest(env=env, entry=os.path.basename(argv[1])):
                    code, out, err = self.run_cmd(argv + ["--date", DATE], self.prod, env_extra=env)
                    self.assertEqual(code, 2, out + err)
                    self.assertEqual(out, "")
                    self.assertIn("owner tool", err)
                    self.assertNotIn("refs/heads/" + BRANCH, self.refs(self.prod))


class SessionPolicyTest(unittest.TestCase):
    def test_sessions_cannot_run_the_owner_tools(self):
        from lib import bash_policy
        self.assertNotIn("template_sync.sh", bash_policy.DOER_SCRIPTS)
        for cmd in ("scripts/template_sync.sh", "bash scripts/template_sync.sh --dry-run", "./scripts/template_sync.sh",
                    "bash tests/integration/isolation_drill.sh", "tests/integration/isolation_drill.sh"):
            with self.subTest(command=cmd):
                ok, _rule, _reason = bash_policy.check(cmd, "acme/mkt-demo", support.ROOT, cwd=support.ROOT)
                self.assertFalse(ok)

    def test_files_are_executable_and_parse(self):
        for path in (support.SYNC_SH, support.SYNC_PY, support.DRILL):
            with self.subTest(path=path):
                self.assertTrue(os.access(path, os.X_OK))
        for sh in support.SHELLS:
            for path in (support.SYNC_SH, support.DRILL):
                code = os.spawnvp(os.P_WAIT, sh, [sh, "-n", path])
                self.assertEqual(code, 0, "%s -n %s" % (sh, path))

    def test_the_module_documents_its_classes(self):
        doc = ts.__doc__
        for path in ts.EXCLUDED_DIRS + ts.EXCLUDED_FILES + ts.REGENERATED_DIRS + ts.REGENERATED_FILES + \
                ts.MERGED_FILES:
            with self.subTest(path=path):
                self.assertIn(path.rstrip("/"), doc)
        self.assertTrue(re.search(r"one way", doc, re.I))


class HeartbeatScheduleTest(SyncCase):
    """Regression (F7): a product switched the 15-minute guardrail schedule on by uncommenting it
    in the template-owned .github/workflows/heartbeat.yml, and the monthly sync commented it out
    again. The schedule is now always declared and switched by the variable MKT_GUARDRAILS_15MIN,
    so the product never edits the file and the sync has nothing to revert."""

    HEARTBEAT = ".github/workflows/heartbeat.yml"

    def test_the_schedule_is_declared_in_the_template_and_kept_by_the_sync(self):
        real = support.read(self.HEARTBEAT)
        self.assertIn('    - cron: "*/15 * * * *"\n', real)
        self.assertNotRegex(real, r"(?m)^\s*#\s*- cron:", "no commented-out schedule a product would switch on")
        self.assertIn("vars.MKT_GUARDRAILS_15MIN == 'true'", real)
        self.write(self.tpl, self.HEARTBEAT, real)
        self.commit_all(self.tpl, "template: heartbeat")
        self.git(self.prod, "fetch", "-q", "template")
        # The product takes the template's file once (a sync), then switches the schedule with a
        # variable only: no product commit touches the file.
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.git(self.prod, "checkout", "-q", "main")
        self.git(self.prod, "merge", "-q", "--ff-only", BRANCH)
        self.git(self.prod, "branch", "-q", "-D", BRANCH)
        self.git(self.prod, "push", "-q", "origin", "main")
        self.git(self.prod, "fetch", "-q", "origin")
        self.template_change(edits={"README.md": "# mkt-template\n\nv2\n"})
        code, out, err = self.run_cmd(["bash", support.SYNC_SH, "--date", "2026-12-01"], self.prod)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.changed("main", "template-sync/2026-12-01"), ["README.md"])
        self.assertIn('    - cron: "*/15 * * * *"\n', self.show("template-sync/2026-12-01", self.HEARTBEAT) + "\n")


class AnalyticsQueriesTest(SyncCase):
    """Regression: policy/analytics-queries/ was template-owned, so the monthly sync put the
    template's copy of each named query back over a product's edit. The queries encode one
    product's event schema (blob positions, event names, reasons), so a product adapts them; the
    folder is now seeded: the product owns it, and the sync only adds a file the product lacks and
    never had (a product created before the template had the folder gets it this way)."""

    FUNNEL = "policy/analytics-queries/cloudflare/funnel.sql"
    BY_TOOL = "policy/analytics-queries/cloudflare/by-tool.sql"
    README = "policy/analytics-queries/README.md"

    def test_a_products_query_edits_survive_the_sync(self):
        self.template_change(edits={self.FUNNEL: "SELECT 1 FROM {{dataset}} WHERE blob1 = 'tool_view'\n",
                                    self.README: "# Named analytics queries\n"})
        # The product was created after that template commit: it starts with the template's copy.
        self.write(self.prod, self.FUNNEL, "SELECT 1 FROM {{dataset}} WHERE blob1 = 'page_view'\n")
        self.write(self.prod, self.README, "# Named analytics queries\n\nThis product's layout.\n")
        self.write(self.prod, "policy/analytics-queries/cloudflare/signups.sql", "SELECT 2 FROM {{dataset}}\n")
        self.commit_all(self.prod, "product: queries for its own event schema")
        self.git(self.prod, "push", "-q", "origin", "main")
        self.git(self.prod, "fetch", "-q", "origin")
        self.template_change(edits={self.FUNNEL: "SELECT 1 FROM {{dataset}} WHERE blob1 = 'tool_view' -- v2\n",
                                    "runbooks/keep.md": "# Keep v2\n"})
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.changed("main", BRANCH), ["runbooks/keep.md"])
        for rel in (self.FUNNEL, self.README, "policy/analytics-queries/cloudflare/signups.sql"):
            with self.subTest(path=rel):
                self.assertEqual(self.blob(self.prod, BRANCH, rel), self.blob(self.prod, "main", rel))
        self.assertNotIn("policy/analytics-queries", out.split("not synced", 1)[0])
        self.assertNotIn("signups.sql", out)

    def test_a_product_without_the_folder_gets_it_seeded(self):
        # The product was created before the template had the folder (UnplugPDF's case).
        self.template_change(edits={self.FUNNEL: "SELECT 1 FROM {{dataset}}\n", self.BY_TOOL: "SELECT 3\n",
                                    self.README: "# Named analytics queries\n"})
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.changed("main", BRANCH), sorted([self.BY_TOOL, self.FUNNEL, self.README]))
        for rel in (self.FUNNEL, self.BY_TOOL, self.README):
            with self.subTest(path=rel):
                self.assertEqual(self.blob(self.prod, BRANCH, rel), self.blob(self.tpl, "main", rel))
        self.assertIn("seeded: product-owned from now on, later syncs never change them (3):", out)
        self.assertNotIn("  added (", out)
        self.assertIn("Seeded 3 product-owned files this product lacked: policy/analytics-queries/ (3).",
                      self.git(self.prod, "log", "-1", "--format=%B", BRANCH))
        self.assertIn("COMPAT row D72", out)

    def test_a_new_template_query_is_seeded_but_existing_ones_stay(self):
        self.template_change(edits={self.FUNNEL: "SELECT 1 FROM {{dataset}}\n"})
        self.write(self.prod, self.FUNNEL, "SELECT 1 FROM {{dataset}} -- this product\n")
        self.commit_all(self.prod, "product: its own funnel")
        self.git(self.prod, "push", "-q", "origin", "main")
        self.git(self.prod, "fetch", "-q", "origin")
        self.template_change(edits={self.FUNNEL: "SELECT 1 FROM {{dataset}} -- v2\n", self.BY_TOOL: "SELECT 3\n"})
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.changed("main", BRANCH), [self.BY_TOOL])
        self.assertEqual(self.blob(self.prod, BRANCH, self.FUNNEL), self.blob(self.prod, "main", self.FUNNEL))

    def test_a_query_the_product_deleted_is_not_put_back(self):
        self.template_change(edits={self.FUNNEL: "SELECT 1 FROM {{dataset}}\n", self.BY_TOOL: "SELECT 3\n"})
        # An earlier sync seeded both; then the product removed the one it has no use for.
        self.write(self.prod, self.FUNNEL, "SELECT 1 FROM {{dataset}}\n")
        self.write(self.prod, self.BY_TOOL, "SELECT 3\n")
        self.commit_all(self.prod, "template sync: seeded queries")
        self.remove(self.prod, self.BY_TOOL)
        self.commit_all(self.prod, "product: no per-tool query")
        self.git(self.prod, "push", "-q", "origin", "main")
        self.git(self.prod, "fetch", "-q", "origin")
        self.template_change(edits={"runbooks/keep.md": "# Keep v2\n"})
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.changed("main", BRANCH), ["runbooks/keep.md"])
        self.assertNotIn("seeded", out)


class NewMemorySectionsTest(SyncCase):
    """Build package 2.2: memory/ belongs to the product and is never synced, so a memory section the
    template adds after a product's Day 0 would never reach that product. The two sections of release
    R2 are seeded: added once to a product that never held them, and never changed again. No other
    memory file moves, the index and the owner map included (the sync asks the owner for those)."""

    LEDGER = "memory/18-revenue-ledger.md"
    PLAN = "memory/19-company-plan.md"

    def add_sections(self, extra=None):
        edits = {self.LEDGER: "# 18 Revenue ledger and company P&L\n\nOwner: finance_lead.\n",
                 self.PLAN: "# 19 Company plan and request log\n\nOwner: chief_of_staff.\n",
                 "memory/INDEX.md": "# Memory index\n\n20 sections.\n",
                 "memory/OWNERS": "memory/18-revenue-ledger.md finance_lead\n",
                 "memory/01-product-facts.md": "# 01\n\nA new layout.\n",
                 "memory/20-not-listed.md": "# 20\n"}
        edits.update(extra or {})
        self.template_change(edits=edits)

    def test_the_sync_adds_both_files_and_no_other_memory_file(self):
        self.add_sections()
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.changed("main", BRANCH), [self.LEDGER, self.PLAN])
        for rel in (self.LEDGER, self.PLAN):
            with self.subTest(path=rel):
                self.assertEqual(self.blob(self.prod, BRANCH, rel), self.blob(self.tpl, "main", rel))
        self.assertIn("seeded: product-owned from now on, later syncs never change them (2):", out)
        self.assertIn("Seeded 2 product-owned files this product lacked: memory/ (2).",
                      self.git(self.prod, "log", "-1", "--format=%B", BRANCH))
        flat = " ".join(out.split())
        self.assertIn("New memory sections were seeded: %s, %s. memory/INDEX.md and memory/OWNERS are this "
                      "product's files and the sync never changes them: copy the rows of these sections from the "
                      "template's two files on this branch, in a commit of their own." % (self.LEDGER, self.PLAN),
                      flat)
        # The product's own memory is as it was, and the template's other new memory file did not come.
        self.assertEqual(self.show(BRANCH, "memory/01-product-facts.md"), "# 01\n\nThe product exports files.")
        self.assertEqual(self.show(BRANCH, "memory/INDEX.md"), "# Memory index")
        self.assertNotIn("memory/20-not-listed.md", self.git(self.prod, "ls-tree", "-r", "--name-only", BRANCH))

    def test_a_dry_run_names_them_and_writes_nothing(self):
        self.add_sections()
        code, out, err = self.sync("--dry-run")
        self.assertEqual(code, 0, out + err)
        self.assertIn(self.LEDGER, out)
        self.assertIn(self.PLAN, out)
        self.assertEqual(self.git(self.prod, "rev-parse", "HEAD"), self.product_main)
        self.assertNotIn(BRANCH, self.git(self.prod, "branch", "--list"))

    def test_the_product_s_ledger_survives_later_syncs(self):
        self.add_sections()
        self.write(self.prod, self.LEDGER, "# 18 Revenue ledger and company P&L\n\n| 2026-W50 | USD | 120 |\n")
        self.write(self.prod, self.PLAN, "# 19 Company plan and request log\n")
        self.commit_all(self.prod, "template sync: two sections, then the first ledger row")
        self.git(self.prod, "push", "-q", "origin", "main")
        self.git(self.prod, "fetch", "-q", "origin")
        self.template_change(edits={self.LEDGER: "# 18 Revenue ledger and company P&L\n\nA new format.\n",
                                    "runbooks/keep.md": "# Keep v2\n"})
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.changed("main", BRANCH), ["runbooks/keep.md"])
        self.assertNotIn("seeded", out)
        self.assertNotIn("New memory sections", out)

    def test_a_section_the_product_deleted_is_not_put_back(self):
        self.add_sections()
        self.write(self.prod, self.LEDGER, "# 18\n")
        self.write(self.prod, self.PLAN, "# 19\n")
        self.commit_all(self.prod, "template sync: two sections")
        self.remove(self.prod, self.LEDGER)
        self.commit_all(self.prod, "product: no payments, no ledger")
        self.git(self.prod, "push", "-q", "origin", "main")
        self.git(self.prod, "fetch", "-q", "origin")
        self.template_change(edits={"runbooks/keep.md": "# Keep v2\n"})
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.changed("main", BRANCH), ["runbooks/keep.md"])

    def test_the_seeded_files_are_the_two_sections_of_the_table(self):
        from lib import spec as design
        mod = ts
        late = tuple(row[3] for row in design.MEMORY_SECTIONS if row[0] >= 18)
        self.assertEqual(mod.SEEDED_FILES, late)
        for rel in late:
            with self.subTest(path=rel):
                self.assertTrue(os.path.isfile(os.path.join(support.ROOT, rel)), rel)
                self.assertEqual(mod.classify(rel), "seeded")
        self.assertEqual(mod.classify("memory/17-tracking-plan-registry.md"), "excluded")
        self.assertEqual(mod.classify("memory/INDEX.md"), "excluded")
        self.assertEqual(mod.classify("memory/OWNERS"), "excluded")


if __name__ == "__main__":
    unittest.main()
