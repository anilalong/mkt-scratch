"""scripts/template_sync.sh --pack eng (docs/CONTRACTS.md section 26.6): the first sync installs only
the pack's paths into a code repository, later syncs update and delete only those paths. The
marketing sync keeps packs/ as the template's copy, as a template-owned file (the template's tests
read packs/, and they run in every product)."""

import json
import os
import subprocess
import sys
import unittest

from tests.packs import support as ps
from tests.phase5 import support
from tests.repo_state import seed_intake

import template_sync as ts  # noqa: E402

# Plan 6.3 (engineering draft 3.3): the install writes only .claude/, .github/ (the eng workflows,
# their prompt and CODEOWNERS), eng/ and scripts/privacy-guard.mjs. Its allowlist is under eng/policy/.
INSTALL_PREFIXES = (".claude/", ".github/", "eng/")
INSTALL_FILES = ("scripts/privacy-guard.mjs",)
DATE = "2026-11-02"
BRANCH = "template-sync/eng-" + DATE

# A small code repository, as airalong/unplugpdf is today: its own CLAUDE.md, scripts/, CI and code.
PRODUCT_FILES = {
    "CLAUDE.md": "# UnplugPDF\n\nRule 1: file bytes never go over the network.\n",
    "package.json": "{\"name\": \"unplugpdf\"}\n",
    "pnpm-lock.yaml": "lockfileVersion: 9\n",
    ".github/workflows/ci.yml": "name: ci\n",
    ".claude/launch.json": "{}\n",
    "scripts/build-og.mjs": "export {}\n",
    "scripts/licences.mjs": "export {}\n",
    "apps/web/src/pages/index.astro": "---\n---\n",
    "apps/web/api/index.ts": "export {}\n",
    "e2e/home.spec.ts": "test\n",
    "docs/decisions.md": "# Decisions\n",
}


class PackSyncCase(support.GitCase):
    def setUp(self):
        support.GitCase.setUp(self)
        self.tpl = os.path.join(self.tmp, "mkt-template")
        os.makedirs(self.tpl)
        self.git(self.tpl, "init", "-q")
        for rel in ps.template_files():
            with open(os.path.join(ps.ROOT, rel), "rb") as f:
                data = f.read()
            dst = os.path.join(self.tpl, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "wb") as f:
                f.write(data)
            os.chmod(dst, 0o755 if os.access(os.path.join(ps.ROOT, rel), os.X_OK) else 0o644)
        intake_path = os.path.join(self.tpl, "memory", "00-intake.md")   # the template's blank intake,
        if os.path.exists(intake_path):                                     # also in a product past Day 0
            with open(intake_path, encoding="utf-8") as f:
                seeded = seed_intake(f.read())
            with open(intake_path, "w", encoding="utf-8") as f:
                f.write(seeded)
        self.commit_all(self.tpl, "template")
        self.origin = os.path.join(self.tmp, "origin.git")
        self.git(self.tmp, "init", "-q", "--bare", self.origin)
        self.prod = os.path.join(self.tmp, "unplugpdf")
        os.makedirs(self.prod)
        self.git(self.prod, "init", "-q")
        for rel, text in PRODUCT_FILES.items():
            self.write(self.prod, rel, text)
        self.commit_all(self.prod, "code")
        self.git(self.prod, "remote", "add", "origin", self.origin)
        self.git(self.prod, "push", "-q", "origin", "main")
        self.git(self.prod, "fetch", "-q", "origin")
        self.product_main = self.git(self.prod, "rev-parse", "main")

    def sync(self, *args, **kw):
        argv = ["bash", support.SYNC_SH, "--pack", "eng", "--template", self.tpl, "--date", kw.pop("date", DATE)]
        return self.run_cmd(argv + list(args), self.prod, env_extra=kw.pop("env", None))

    def template_change(self, edits=None, removes=()):
        for rel, text in (edits or {}).items():
            self.write(self.tpl, rel, text)
        for rel in removes:
            self.remove(self.tpl, rel)
        return self.commit_all(self.tpl, "template change")

    def merge_branch(self, branch=BRANCH):
        """Act as the owner's merge: main moves to the sync branch, pushed to origin."""
        self.git(self.prod, "checkout", "-q", "main")
        self.git(self.prod, "merge", "-q", "--ff-only", branch)
        self.git(self.prod, "push", "-q", "origin", "main")
        self.git(self.prod, "fetch", "-q", "origin")

    def changed(self, a, b):
        return sorted(self.git(self.prod, "diff", "--name-only", a, b).split())

    def expected_targets(self):
        return sorted(ps.install_pack(os.path.join(self.tmp, "expected"), "eng"))


class FirstInstallTest(PackSyncCase):
    def test_installs_only_the_packs_paths(self):
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.assertIn("(first install)", out)
        self.assertEqual(self.git(self.prod, "symbolic-ref", "--short", "HEAD"), BRANCH)
        self.assertEqual(self.git(self.prod, "rev-parse", "main"), self.product_main, "main moved")
        self.assertEqual(self.git(self.prod, "rev-list", "--count", "main.." + BRANCH), "1")
        self.assertEqual(self.git(self.prod, "status", "--porcelain"), "")
        added = self.changed("main", BRANCH)
        self.assertEqual(added, self.expected_targets())
        # The pack's own root files (packs/eng/files/, CONTRACTS 26.7) install at the root too.
        root_files = set(t for t, s in ps.install_pack(os.path.join(self.tmp, "files"), "eng").items()
                         if s.startswith("packs/eng/files/"))
        for rel in added:
            # Plan 6.3: a pack root file is in the pack's files/ folder and under the paths the plan names.
            self.assertTrue(rel.startswith((".claude/hooks/", "eng/"))
                            or (rel in root_files and (rel.startswith(INSTALL_PREFIXES) or rel in INSTALL_FILES)), rel)
        # Every product file is as it was.
        for rel, text in PRODUCT_FILES.items():
            self.assertEqual(self.git(self.prod, "show", "%s:%s" % (BRANCH, rel)), text.rstrip("\n"), rel)
        # The template's own files and the marketing department are not installed.
        tree = self.git(self.prod, "ls-tree", "-r", "--name-only", BRANCH).split()
        for rel in ("pack.json", "scripts/day0.py", "scripts/lib/pack.py", "memory/INDEX.md", "packs/eng/pack.json",
                    "design/spec.json", "eng/core/day0.py", "eng/core/protected-paths.py"):
            self.assertNotIn(rel, tree)
        # The marketing .claude/settings.json never installs; the pack's hooks-only file may.
        if ".claude/settings.json" in tree:
            self.assertEqual(self.git(self.prod, "show", BRANCH + ":.claude/settings.json"),
                             ps.read("packs/eng/files/.claude/settings.json").rstrip("\n"))
        self.assertEqual(self.git(self.prod, "show", BRANCH + ":eng/pack.json"), ps.read("packs/eng/pack.json").rstrip("\n"))
        self.assertEqual(self.git(self.prod, "show", BRANCH + ":eng/core/lib/pack.py"),
                         ps.read("scripts/lib/pack.py").rstrip("\n"))
        msg = self.git(self.prod, "log", "-1", "--format=%B", BRANCH)
        self.assertIn("pack eng", msg)
        self.assertIn("Installed pack eng", msg)
        self.assertIn("Set ENG_MODE=verify", out)
        self.assertIn("git push origin " + BRANCH, out)

    def test_the_installed_core_reads_the_eng_pack(self):
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        p = subprocess.run([sys.executable, "-I", os.path.join(self.prod, "eng", "core", "lib", "pack.py"), "get",
                            "branch_prefix"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "eng/"), p.stderr)

    def test_dry_run_writes_nothing(self):
        before = self.refs(self.prod)
        code, out, err = self.sync("--dry-run")
        self.assertEqual(code, 0, out + err)
        self.assertIn("dry run", out)
        self.assertEqual(self.refs(self.prod), before)
        self.assertEqual(self.git(self.prod, "status", "--porcelain"), "")

    def test_a_product_file_the_install_replaces_is_named(self):
        self.write(self.prod, ".claude/hooks/hooks.sh", "#!/bin/bash\necho mine\n")
        self.commit_all(self.prod, "own hook")
        self.git(self.prod, "push", "-q", "origin", "main")
        self.git(self.prod, "fetch", "-q", "origin")
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.assertIn("replaced: this repository had them before the first install", out)
        self.assertIn("replaces 1 file this repository already had (.claude/hooks/hooks.sh)", out)


class LaterSyncTest(PackSyncCase):
    def setUp(self):
        PackSyncCase.setUp(self)
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.merge_branch()

    def test_nothing_to_do(self):
        code, out, err = self.sync(date="2026-11-09")
        self.assertEqual(code, 0, out + err)
        self.assertIn("no change", out)
        self.assertNotIn("first install", out)

    def test_updates_only_the_changed_core_file(self):
        self.template_change(edits={"scripts/lib/paths.py": ps.read("scripts/lib/paths.py") + "\n# v2\n",
                                    "scripts/day0.py": ps.read("scripts/day0.py") + "\n# v2\n"})
        code, out, err = self.sync(date="2026-11-09")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.changed("main", "template-sync/eng-2026-11-09"), ["eng/core/lib/paths.py"])

    def test_a_removed_pack_file_is_deleted_and_product_files_stay(self):
        self.template_change(edits={"packs/eng/files/scripts/privacy-guard.mjs": "export {}\n"})
        code, out, err = self.sync(date="2026-11-09")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.changed("main", "template-sync/eng-2026-11-09"), ["scripts/privacy-guard.mjs"])
        self.merge_branch("template-sync/eng-2026-11-09")
        self.template_change(removes=("packs/eng/files/scripts/privacy-guard.mjs",))
        code, out, err = self.sync(date="2026-11-16")
        self.assertEqual(code, 0, out + err)
        self.assertIn("deleted (the template removed them)", out)
        self.assertEqual(self.changed("main", "template-sync/eng-2026-11-16"), ["scripts/privacy-guard.mjs"])
        tree = self.git(self.prod, "ls-tree", "-r", "--name-only", "template-sync/eng-2026-11-16").split()
        self.assertIn("scripts/build-og.mjs", tree)

    def test_seeded_files_come_once(self):
        self.template_change(edits={"packs/eng/seed/memory/01-codebase-map.md": "# Codebase map\n"})
        code, out, err = self.sync(date="2026-11-09")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.changed("main", "template-sync/eng-2026-11-09"), ["eng/memory/01-codebase-map.md"])
        self.merge_branch("template-sync/eng-2026-11-09")
        self.write(self.prod, "eng/memory/01-codebase-map.md", "# Codebase map\n\nFacts of this repository.\n")
        self.commit_all(self.prod, "eng_lead memory")
        self.git(self.prod, "push", "-q", "origin", "main")
        self.git(self.prod, "fetch", "-q", "origin")
        self.template_change(edits={"packs/eng/seed/memory/01-codebase-map.md": "# Codebase map v2\n"})
        code, out, err = self.sync(date="2026-11-16")
        self.assertEqual(code, 0, out + err)
        self.assertIn("no change", out)

    def test_compat_merge_keeps_every_line_of_the_repository(self):
        head = "# eng COMPAT\n\n## 2. Day 0\n\n| Id | Item | Result |\n| --- | --- | --- |\n"
        self.template_change(edits={"packs/eng/COMPAT.md": head + "| E1 | Drill A | not run |\n"})
        code, out, err = self.sync(date="2026-11-09")
        self.assertEqual(code, 0, out + err)
        self.merge_branch("template-sync/eng-2026-11-09")
        self.write(self.prod, "eng/COMPAT.md", head + "| E1 | Drill A | pass 2026-11-10 |\n")
        self.commit_all(self.prod, "drill A")
        self.git(self.prod, "push", "-q", "origin", "main")
        self.git(self.prod, "fetch", "-q", "origin")
        self.template_change(edits={"packs/eng/COMPAT.md": head + "| E1 | Drill A | not run |\n| E2 | Drill B | not run |\n"})
        code, out, err = self.sync(date="2026-11-16")
        self.assertEqual(code, 0, out + err)
        text = self.git(self.prod, "show", "template-sync/eng-2026-11-16:eng/COMPAT.md")
        self.assertIn("| E1 | Drill A | pass 2026-11-10 |", text)
        self.assertIn("| E2 | Drill B | not run |", text)


KEPT = "kept: the product holds its own copy"
REMOVED = "deleted (the template removed them)"
TOOL_SRC = "packs/eng/files/scripts/eng-tool.sh"
TOOL = "scripts/eng-tool.sh"


class RemovedTemplatePathTest(PackSyncCase):
    """A target the map once produced from a template path that the template later removed. The sync
    deletes it only when it still holds the template's last copy and every version this repository ever
    held there came from the template. Otherwise the file is the product's own: it stays and is listed."""

    def owner_commit(self, rel, text, message, executable=False):
        """Act as the owner: a commit of their own on main, pushed to origin."""
        self.git(self.prod, "checkout", "-q", "main")
        self.write(self.prod, rel, text, executable=executable)
        self.commit_all(self.prod, message)
        self.git(self.prod, "push", "-q", "origin", "main")
        self.git(self.prod, "fetch", "-q", "origin")

    def assertKept(self, out, branch, target, text):
        self.assertIn(KEPT + " (1):\n    " + target + "\n", out)
        self.assertNotIn(REMOVED, out)
        self.assertEqual(self.git(self.prod, "show", "%s:%s" % (branch, target)), text.rstrip("\n"))

    def test_the_owners_deploy_script_stays(self):
        # airalong/unplugpdf, 2026-11-07. The template once shipped packs/eng/files/scripts/deploy-from-ci.sh
        # (install target scripts/deploy-from-ci.sh); b548996 moved it to packs/eng/runbooks/, because only
        # the owner writes scripts/. The owner copied eng/runbooks/deploy-from-ci.sh to scripts/ by hand
        # (deploy.md section 1, ED6), and ci.yml's deploy build uses it. The next sync deleted it.
        self.template_change(edits={"packs/eng/files/scripts/deploy-from-ci.sh": "#!/bin/bash\necho old\n"})
        self.template_change(removes=("packs/eng/files/scripts/deploy-from-ci.sh",))
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.merge_branch()
        with open(os.path.join(self.prod, "eng", "runbooks", "deploy-from-ci.sh"), encoding="utf-8") as f:
            runbook = f.read()
        self.owner_commit("scripts/deploy-from-ci.sh", runbook, "ci: the owner's deploy script", executable=True)
        self.template_change(edits={"scripts/lib/paths.py": ps.read("scripts/lib/paths.py") + "\n# v2\n"})
        code, out, err = self.sync(date="2026-11-09")
        self.assertEqual(code, 0, out + err)
        branch = "template-sync/eng-2026-11-09"
        self.assertKept(out, branch, "scripts/deploy-from-ci.sh", runbook)
        self.assertEqual(self.changed("main", branch), ["eng/core/lib/paths.py"])
        self.assertIn("deleted 0 files", self.git(self.prod, "log", "-1", "--format=%B", branch))

    def test_the_owners_copy_alone_writes_no_branch(self):
        self.template_change(edits={"packs/eng/files/scripts/deploy-from-ci.sh": "#!/bin/bash\necho old\n"})
        self.template_change(removes=("packs/eng/files/scripts/deploy-from-ci.sh",))
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.merge_branch()
        self.owner_commit("scripts/deploy-from-ci.sh", "#!/bin/bash\necho mine\n", "own deploy script", executable=True)
        before = self.refs(self.prod)
        code, out, err = self.sync(date="2026-11-09")
        self.assertEqual(code, 0, out + err)
        self.assertIn(KEPT + " (1):\n    scripts/deploy-from-ci.sh\n", out)
        self.assertIn("no change", out)
        self.assertEqual(self.refs(self.prod), before)

    def test_an_installed_file_the_product_changed_stays(self):
        self.template_change(edits={TOOL_SRC: "#!/bin/bash\necho v1\n"})
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.merge_branch()
        self.owner_commit(TOOL, "#!/bin/bash\necho mine\n", "own change to the tool")
        self.template_change(removes=(TOOL_SRC,))
        code, out, err = self.sync(date="2026-11-09")
        self.assertEqual(code, 0, out + err)
        self.assertIn(KEPT + " (1):\n    " + TOOL + "\n", out)
        self.assertNotIn(REMOVED, out)

    def test_a_file_the_product_once_changed_stays(self):
        # The owner changed the file and later put the template's copy back by hand. The template's last copy
        # is back, but the product changed the file in its own commit once, so the sync does not delete it.
        self.template_change(edits={TOOL_SRC: "#!/bin/bash\necho v1\n"})
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.merge_branch()
        self.owner_commit(TOOL, "#!/bin/bash\necho mine\n", "own change to the tool")
        self.owner_commit(TOOL, "#!/bin/bash\necho v1\n", "the template's copy again")
        self.template_change(removes=(TOOL_SRC,))
        code, out, err = self.sync(date="2026-11-09")
        self.assertEqual(code, 0, out + err)
        self.assertIn(KEPT + " (1):\n    " + TOOL + "\n", out)
        self.assertNotIn(REMOVED, out)

    def test_an_older_template_copy_stays(self):
        # The product holds v1; the template changed the file to v2 and then removed it before the next sync.
        self.template_change(edits={TOOL_SRC: "#!/bin/bash\necho v1\n"})
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.merge_branch()
        self.template_change(edits={TOOL_SRC: "#!/bin/bash\necho v2\n"})
        self.template_change(removes=(TOOL_SRC,))
        code, out, err = self.sync(date="2026-11-09")
        self.assertEqual(code, 0, out + err)
        self.assertIn(KEPT + " (1):\n    " + TOOL + "\n", out)

    def test_a_file_only_the_template_wrote_is_deleted(self):
        self.template_change(edits={TOOL_SRC: "#!/bin/bash\necho v1\n"})
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.merge_branch()
        self.template_change(edits={TOOL_SRC: "#!/bin/bash\necho v2\n"})
        code, out, err = self.sync(date="2026-11-09")
        self.assertEqual(code, 0, out + err)
        self.merge_branch("template-sync/eng-2026-11-09")
        self.template_change(removes=(TOOL_SRC,))
        code, out, err = self.sync(date="2026-11-16")
        self.assertEqual(code, 0, out + err)
        self.assertIn(REMOVED + " (1):\n    " + TOOL + "\n", out)
        self.assertNotIn(KEPT, out)
        self.assertEqual(self.changed("main", "template-sync/eng-2026-11-16"), [TOOL])


ALLOWLIST_SRC = "packs/eng/policy/privacy-allowlist.json"
ALLOWLIST = "eng/policy/privacy-allowlist.json"
GUARD_SRC = "packs/eng/files/scripts/privacy-guard.mjs"
GUARD = "scripts/privacy-guard.mjs"
OWN_LINE = "// the product's own change (CSP hash sources)\n"


def insert_after(text, n, line):
    """text with line put after its line n."""
    lines = text.splitlines(True)
    return "".join(lines[:n] + [line] + lines[n:])


class ProductChangeTest(PackSyncCase):
    """airalong/unplugpdf#62 (2026-11-07): the sync copied the template's copies over two files that the product had
    changed in its own pull requests after the install: eng/policy/privacy-allowlist.json (#45, #47: every line
    approved, require_approval true; #49) and scripts/privacy-guard.mjs (#45). privacy-guard then failed on main. Now
    a template file that this repository changed since its last sync is merged three ways: base = the template's copy
    at the last sync, ours = this repository's, theirs = the template's new copy. A conflict stops the sync."""

    def setUp(self):
        PackSyncCase.setUp(self)
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.install = self.squash_merge(BRANCH, "chore(eng): install the engineering pack (step C6)")

    def squash_merge(self, branch, title):
        """Act as the owner's merge in airalong/unplugpdf: squash only, and the message is the PR title and the
        branch's commit messages (squash_merge_commit_message COMMIT_MESSAGES)."""
        self.git(self.prod, "checkout", "-q", "main")
        body = self.git(self.prod, "log", "--reverse", "--format=* %B", "main.." + branch)
        self.git(self.prod, "merge", "-q", "--squash", branch)
        self.git(self.prod, "commit", "-q", "-m", "%s\n\n%s\n" % (title, body))
        self.git(self.prod, "push", "-q", "origin", "main")
        self.git(self.prod, "fetch", "-q", "origin")
        return self.git(self.prod, "rev-parse", "HEAD")

    def owner_commit(self, files, message):
        self.git(self.prod, "checkout", "-q", "main")
        for rel, text in files.items():
            self.write(self.prod, rel, text, executable=os.access(os.path.join(self.prod, rel), os.X_OK))
        self.commit_all(self.prod, message)
        self.git(self.prod, "push", "-q", "origin", "main")
        self.git(self.prod, "fetch", "-q", "origin")

    def read_prod(self, rel, rev="main"):
        p = subprocess.run(["git", "-C", self.prod, "show", "%s:%s" % (rev, rel)], stdout=subprocess.PIPE, env=self.env)
        self.assertEqual(p.returncode, 0, rel)
        return p.stdout.decode("utf-8")

    def product_changes(self):
        """#45 and #47: the owner approves the allowlist and changes privacy-guard.mjs."""
        allowlist = self.read_prod(ALLOWLIST).replace('"require_approval": false', '"require_approval": true', 1)
        guard = insert_after(self.read_prod(GUARD), 40, OWN_LINE)
        self.owner_commit({ALLOWLIST: allowlist, GUARD: guard}, "fix(privacy-guard): the owner's own changes (#45)")
        return allowlist, guard

    def test_the_products_changes_stay_and_the_templates_change_is_merged(self):
        allowlist, guard = self.product_changes()
        # The template leaves the allowlist alone and changes privacy-guard.mjs elsewhere (d83e63e, R2-L5).
        tpl_guard = ps.read(GUARD_SRC) + "// R2-L5: safeText\n"
        self.template_change(edits={GUARD_SRC: tpl_guard})
        code, out, err = self.sync(date="2026-11-09")
        self.assertEqual(code, 0, out + err)
        branch = "template-sync/eng-2026-11-09"
        self.assertEqual(self.read_prod(ALLOWLIST, branch), allowlist)             # byte for byte
        self.assertEqual(self.read_prod(GUARD, branch), guard + "// R2-L5: safeText\n")
        self.assertEqual(self.changed("main", branch), [GUARD])
        self.assertIn("merged (1):\n    %s (this repository's changes kept, the template's added)\n" % GUARD, out)
        self.assertIn(KEPT + " (1):\n    " + ALLOWLIST + "\n", out)
        self.assertIn("merged: " + GUARD, self.git(self.prod, "log", "-1", "--format=%B", branch))
        self.assertIn("%s: this repository's own changes and the template's new ones, merged. Read its diff" % GUARD,
                      out)

    def test_a_later_sync_takes_the_last_sync_as_its_base(self):
        allowlist, guard = self.product_changes()
        self.template_change(edits={GUARD_SRC: ps.read(GUARD_SRC) + "// R2-L5: safeText\n"})
        code, out, err = self.sync(date="2026-11-09")
        self.assertEqual(code, 0, out + err)
        self.squash_merge("template-sync/eng-2026-11-09", "Template sync eng-2026-11-09")
        # The template changes its own new line again. Base = its copy at the last sync, not the install's:
        # from the install's copy both sides would add a last line, a conflict.
        self.template_change(edits={GUARD_SRC: ps.read(GUARD_SRC) + "// R2-L5: safeText, v2\n"})
        code, out, err = self.sync(date="2026-11-16")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.read_prod(GUARD, "template-sync/eng-2026-11-16"), guard + "// R2-L5: safeText, v2\n")
        self.assertEqual(self.read_prod(ALLOWLIST, "template-sync/eng-2026-11-16"), allowlist)

    def test_a_reverted_sync_is_not_the_base(self):
        _allowlist, guard = self.product_changes()
        self.template_change(edits={GUARD_SRC: ps.read(GUARD_SRC) + "// one\n"})
        code, out, err = self.sync(date="2026-11-09")
        self.assertEqual(code, 0, out + err)
        merged = self.squash_merge("template-sync/eng-2026-11-09", "Template sync eng-2026-11-09")
        self.git(self.prod, "revert", "--no-edit", merged)
        self.git(self.prod, "push", "-q", "origin", "main")
        self.git(self.prod, "fetch", "-q", "origin")
        self.assertEqual(self.read_prod(GUARD), guard)
        # The next sync merges from the install's copy again, so "// one" is not lost.
        self.template_change(edits={GUARD_SRC: insert_after(ps.read(GUARD_SRC), 1000, "// two\n") + "// one\n"})
        code, out, err = self.sync(date="2026-11-16")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.read_prod(GUARD, "template-sync/eng-2026-11-16"),
                         insert_after(guard, 1001, "// two\n") + "// one\n")

    def test_changes_to_the_same_lines_stop_the_sync(self):
        self.owner_commit({GUARD: self.read_prod(GUARD) + "// the product's last line\n"}, "own last line")
        self.template_change(edits={GUARD_SRC: ps.read(GUARD_SRC) + "// the template's last line\n"})
        before = self.refs(self.prod)
        code, out, err = self.sync(date="2026-11-09")
        self.assertEqual(code, 2, out + err)
        self.assertIn("cannot merge: " + GUARD, err)
        self.assertIn("nothing written", err)
        self.assertEqual(self.refs(self.prod), before)
        self.assertEqual(self.git(self.prod, "status", "--porcelain"), "")

    def test_an_unchanged_template_copy_is_still_updated(self):
        self.template_change(edits={GUARD_SRC: ps.read(GUARD_SRC) + "// R2-L5: safeText\n"})
        code, out, err = self.sync(date="2026-11-09")
        self.assertEqual(code, 0, out + err)
        self.assertIn("updated (1):\n    " + GUARD + "\n", out)
        self.assertNotIn(KEPT, out)
        self.assertNotIn("merged (", out)

    def test_the_products_own_file_at_a_new_template_path_is_named(self):
        self.owner_commit({TOOL: "#!/bin/bash\necho mine\n"}, "own tool")
        self.template_change(edits={TOOL_SRC: "#!/bin/bash\necho template\n"})
        code, out, err = self.sync(date="2026-11-09")
        self.assertEqual(code, 0, out + err)
        self.assertIn("replaced: this repository's own files, which the template now ships (1):\n    " + TOOL, out)
        self.assertIn("replaces 1 file this repository made itself (%s)" % TOOL, out)


class RefusalTest(PackSyncCase):
    def edit_manifest(self, fn):
        path = os.path.join(self.tpl, "packs", "eng", "pack.json")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        fn(data)
        self.template_change(edits={"packs/eng/pack.json": json.dumps(data, indent=2) + "\n"})

    def assertNothingWritten(self, code, out, err, exit_code, needle):
        self.assertEqual(code, exit_code, out + err)
        self.assertIn(needle, err)
        self.assertNotIn("refs/heads/" + BRANCH, self.refs(self.prod))
        self.assertEqual(self.git(self.prod, "status", "--porcelain"), "")

    def test_a_target_install_never_protects(self):
        self.write(self.tpl, "packs/eng/claude.md", "# x\n")
        self.edit_manifest(lambda d: d["install"]["map"].append({"from": "packs/eng/claude.md", "to": "CLAUDE.md"}))
        self.assertNothingWritten(*self.sync(), exit_code=2, needle="install.never protects")

    def test_product_code_is_never_a_target(self):
        self.write(self.tpl, "packs/eng/files/apps/web/src/x.ts", "export {}\n")
        self.commit_all(self.tpl, "x")
        self.assertNothingWritten(*self.sync(), exit_code=2, needle="apps/web/src/x.ts")

    def test_a_product_path_takes_only_seeded_files(self):
        self.write(self.tpl, "packs/eng/cards/x.md", "x\n")
        self.commit_all(self.tpl, "x")
        self.assertNothingWritten(*self.sync(), exit_code=2, needle="a product path (install.product)")

    def test_two_sources_for_one_target(self):
        self.write(self.tpl, "packs/eng/files/eng/core/lib/pack.py", "x\n")
        self.commit_all(self.tpl, "x")
        self.assertNothingWritten(*self.sync(), exit_code=2, needle="both map to eng/core/lib/pack.py")

    def test_a_marketing_product_is_refused(self):
        self.write(self.prod, "pack.json", ps.read("pack.json"))
        self.commit_all(self.prod, "marketing pack")
        self.git(self.prod, "push", "-q", "origin", "main")
        self.git(self.prod, "fetch", "-q", "origin")
        self.assertNothingWritten(*self.sync(), exit_code=1, needle="another department's pack file (pack.json)")

    def test_a_foreign_pack_file_at_the_place_is_refused(self):
        data = json.loads(ps.read("packs/eng/pack.json"))
        data["id"] = "other"
        self.write(self.prod, "eng/pack.json", json.dumps(data))
        self.commit_all(self.prod, "other")
        self.git(self.prod, "push", "-q", "origin", "main")
        self.git(self.prod, "fetch", "-q", "origin")
        self.assertNothingWritten(*self.sync(), exit_code=1, needle="is not the eng pack's")

    def test_unknown_and_marketing_pack_ids(self):
        argv = ["bash", support.SYNC_SH, "--template", self.tpl, "--date", DATE, "--pack"]
        code, out, err = self.run_cmd(argv + ["nope"], self.prod)
        self.assertNothingWritten(code, out, err, 2, "has no pack nope")
        code, out, err = self.run_cmd(argv + ["marketing"], self.prod)
        self.assertNothingWritten(code, out, err, 2, "the marketing department is the sync without --pack")
        code, out, err = self.run_cmd(argv + ["../eng"], self.prod)
        self.assertNothingWritten(code, out, err, 2, "--pack takes the id")

    def test_uncommitted_change(self):
        self.write(self.prod, "notes.txt", "x\n")
        code, out, err = self.sync()
        self.assertEqual(code, 1, out + err)
        self.assertIn("uncommitted or untracked", err)

    def test_owner_tool_refuses_a_session(self):
        code, out, err = self.sync(env={"ROLE": "doer"})
        self.assertEqual(code, 2, out + err)
        self.assertIn("owner tool", err)

    def test_the_branch_exists(self):
        self.git(self.prod, "branch", BRANCH)
        code, out, err = self.sync()
        self.assertEqual(code, 1, out + err)
        self.assertIn("already exists", err)


class MarketingSyncSkipsPacksTest(support.GitCase):
    """Without --pack the sync is the marketing sync: packs/ is class pack, synced as a template-owned
    file. A product without packs/ gets it; a product that holds it keeps it as the template's copy."""

    def test_classify(self):
        self.assertEqual(ts.classify("packs/eng/pack.json"), "pack")
        self.assertEqual(ts.classify("packs/eng/files/.claude/settings.json"), "pack")
        self.assertEqual(ts.classify("pack.json"), "template")
        self.assertEqual(ts.classify("packsx/a"), "template")

    def test_a_product_without_packs_gets_the_templates_copy(self):
        # The template's tests read packs/: a product that has none (made before packs/, or one that
        # removed it) gets the template's copy, or those tests fail in it.
        tpl = os.path.join(self.tmp, "mkt-template")
        os.makedirs(tpl)
        self.git(tpl, "init", "-q")
        self.write(tpl, "README.md", "# mkt-template\n")
        self.write(tpl, "memory/00-intake.md", seed_intake(support.read("memory/00-intake.md")))
        self.commit_all(tpl, "template v1")
        prod = os.path.join(self.tmp, "mkt-acme")
        self.git(self.tmp, "clone", "-q", tpl, prod)
        self.git(prod, "remote", "rename", "origin", "template")
        self.write(tpl, "packs/eng/pack.json", ps.read("packs/eng/pack.json"))
        self.commit_all(tpl, "a pack")
        self.git(prod, "fetch", "-q", "template")
        code, out, err = self.run_cmd(["bash", support.SYNC_SH, "--date", DATE], prod)
        self.assertEqual(code, 0, out + err)
        self.assertIn("packs/: the template's pack sources", out)
        self.assertIn("1 file(s) kept as the template's copy", out)
        self.assertEqual(self.git(prod, "show", "HEAD:packs/eng/pack.json"), ps.read("packs/eng/pack.json").rstrip("\n"))

    def test_a_product_that_holds_packs_keeps_them_as_the_templates_copy(self):
        # A product made from the template holds packs/: it stays in step with the template's.
        tpl = os.path.join(self.tmp, "mkt-template")
        os.makedirs(tpl)
        self.git(tpl, "init", "-q")
        self.write(tpl, "README.md", "# mkt-template\n")
        self.write(tpl, "memory/00-intake.md", seed_intake(support.read("memory/00-intake.md")))
        self.write(tpl, "packs/eng/README.md", "v1\n")
        self.write(tpl, "packs/eng/old.md", "old\n")
        self.commit_all(tpl, "template v1")
        prod = os.path.join(self.tmp, "mkt-acme")
        self.git(self.tmp, "clone", "-q", tpl, prod)
        self.git(prod, "remote", "rename", "origin", "template")
        # A file of the product's own under packs/: it stays, and the note does not count it.
        self.write(prod, "packs/local/notes.md", "ours\n")
        self.commit_all(prod, "a product file under packs/")
        self.write(tpl, "packs/eng/README.md", "v2\n")
        self.remove(tpl, "packs/eng/old.md")
        self.write(tpl, "packs/eng/new.md", "new\n")
        self.commit_all(tpl, "template v2")
        self.git(prod, "fetch", "-q", "template")
        code, out, err = self.run_cmd(["bash", support.SYNC_SH, "--date", DATE], prod)
        self.assertEqual(code, 0, out + err)
        self.assertIn("packs/: the template's pack sources", out)
        self.assertIn("3 file(s) kept as the template's copy", out)
        self.assertEqual(self.git(prod, "show", "HEAD:packs/eng/README.md"), "v2")
        self.assertEqual(self.git(prod, "show", "HEAD:packs/eng/new.md"), "new")
        self.assertEqual(self.git(prod, "ls-tree", "--name-only", "HEAD", "packs/eng/"), "packs/eng/README.md\npacks/eng/new.md")
        self.assertEqual(self.git(prod, "show", "HEAD:packs/local/notes.md"), "ours")
        # The same template again: nothing left to do.
        self.git(prod, "switch", "-q", "main")
        self.git(prod, "merge", "-q", "--ff-only", "template-sync/" + DATE)
        code, out, err = self.run_cmd(["bash", support.SYNC_SH, "--date", "2026-11-03", "--dry-run"], prod)
        self.assertEqual(code, 0, out + err)
        self.assertIn("no change", out)


if __name__ == "__main__":
    unittest.main()
