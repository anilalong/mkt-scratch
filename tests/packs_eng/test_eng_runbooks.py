"""The eng runbooks, the cloud setup script and eng/COMPAT.md: pins, the kill row, the deploy build
contract, the COMPAT merge, and the links between the documents."""

import os
import re
import subprocess
import unittest

from tests.packs import support as ps
from tests.packs_eng import support

import template_sync as ts  # noqa: E402
from lib import killswitch  # noqa: E402

RUNBOOKS = support.pack_file("runbooks")
SETUP = os.path.join(RUNBOOKS, "cloud-setup.sh")
DEPLOY_SCRIPT = support.pack_file("runbooks/deploy-from-ci.sh")
DOCS = ["session-rules.md", "RULES.md", "COMPAT.md", "README.md", "runbooks/README.md", "runbooks/day0.md",
        "runbooks/drills.md", "runbooks/deploy.md", "runbooks/rollback.md", "runbooks/kill.md",
        "runbooks/environments.md", "runbooks/routines.md", "files/.claude/skills/eng/SKILL.md",
        "files/.claude/skills/card/SKILL.md"]


def doc(rel):
    return support.read(support.pack_file(rel))


class SetupScriptTest(unittest.TestCase):
    def setUp(self):
        self.text = support.read(SETUP)

    def value(self, name):
        m = re.search(r'^%s="([^"]*)"$' % name, self.text, re.M)
        self.assertTrue(m, name)
        return m.group(1)

    def test_parses(self):
        p = subprocess.run(["bash", "-n", SETUP], stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("set -euo pipefail", self.text)

    def test_pins(self):
        self.assertRegex(self.value("NODE_VERSION"), r"^v24\.\d+\.\d+$")
        self.assertRegex(self.value("NODE_SHA256_X64"), r"^[0-9a-f]{64}$")
        self.assertRegex(self.value("NODE_SHA256_ARM64"), r"^[0-9a-f]{64}$")
        # package.json of airalong/unplugpdf at bc1c94f: packageManager pnpm@12.9.1, @playwright/test 1.63.0.
        self.assertEqual(self.value("PNPM_VERSION"), "12.9.1")
        self.assertEqual(self.value("PLAYWRIGHT_VERSION"), "1.63.0")
        self.assertEqual(self.value("BROWSERS"), "/opt/ms-playwright")

    def test_the_sandbox_tools_install_first(self):
        # .claude/settings.json requires the Bash sandbox (failIfUnavailable); without bwrap and
        # socat no cloud session starts (2026-11-06).
        self.assertIn("apt-get install -y -qq bubblewrap socat", self.text)
        self.assertLess(self.text.index("bubblewrap socat"), self.text.index("curl -fsSL"))
        self.assertIn('die "bubblewrap did not install"', self.text)
        # The sandbox's allowWrite folders must exist before a session starts (2026-11-07).
        self.assertIn("mkdir -p /root/.local/share/pnpm /root/.local/state /root/.cache", self.text)
        # Node 24 and pnpm 12.9.1 come before the image's /opt/node22/bin on a session PATH (2026-11-07).
        self.assertIn('ln -sf "$NODE_HOME/bin/$name" "/root/.local/bin/$name"', self.text)
        self.assertIn("for name in node npm npx pnpm; do", self.text)
        # pnpm's store sits in a sandbox-writable folder (2026-11-07).
        self.assertIn("storeDir: /root/.cache/pnpm-store", self.text)
        self.assertIn("/root/.config/pnpm/config.yaml", self.text)

    def test_the_archive_is_checked_before_it_is_unpacked(self):
        check = self.text.index('[ "$got" = "$want" ]')
        self.assertLess(self.text.index("curl -fsSL"), check)
        self.assertLess(check, self.text.index("tar -xJf"))
        self.assertIn("--ignore-scripts", self.text)

    def test_no_secret(self):
        for word in ("TOKEN", "API_KEY", "SECRET", "PASSWORD", "Authorization"):
            self.assertNotIn(word, self.text)

    def test_the_environment_values_match(self):
        env = doc("runbooks/environments.md")
        self.assertIn("CHROME_PATH=/usr/local/bin/eng-chromium", env)
        self.assertIn("ln -sf \"$chrome\" /usr/local/bin/eng-chromium", self.text)
        self.assertIn("PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright", env)
        self.assertIn("/opt/eng-setup/versions.txt", env)
        self.assertIn("`ENG_MODE=verify`", env)
        self.assertEqual(ps.eng_pack().mode_variable, "ENG_MODE")


class KillRowTest(unittest.TestCase):
    def test_the_row_parses_and_stops_every_eng_call(self):
        text = doc("runbooks/kill.md")
        block = re.search(r"```yaml\n(.*?)```", text, re.S).group(1)
        rows = killswitch.parse("\n".join(line[3:] if line.startswith("   ") else line for line in block.splitlines()))
        self.assertEqual(rows[0]["scope"], "all")
        roles = ps.eng_pack().kill_roles
        self.assertIsNotNone(killswitch.first_match(rows, None, lambda a: None, roles=roles))
        self.assertIsNotNone(killswitch.first_match(rows, "frontend_engineer", lambda a: "build", roles=roles))

    def test_the_plan_names_the_row(self):
        self.assertIn("eng/runbooks/kill.md", doc("runbooks/day0.md") + doc("runbooks/drills.md"))


class AgentBranchesRulesetTest(unittest.TestCase):
    """Review of the R2-M1 fix: GitHub reads a branch pattern as fnmatch with the path flag, where eng/** does not
    match a deep name such as eng/make/<date>/<id>. The runbooks exclude eng/**/*, as the marketing Day 0 runbook
    excludes claude/**/* (eng/COMPAT.md item 35)."""

    def test_the_runbooks_exclude_every_agent_branch(self):
        self.assertEqual(ps.eng_pack().branch_prefix, "eng/")
        for rel in ("runbooks/day0.md", "runbooks/drills.md"):
            text = doc(rel)
            with self.subTest(doc=rel):
                self.assertIn("`main`, `control-state` and `eng/**/*`", text)
                self.assertNotIn("`control-state` and `eng/**`", text)
                # The short pattern is named only with the reason not to type it.
                for m in re.finditer(r"`eng/\*\*`", text):
                    line = text[text.rfind("\n", 0, m.start()) + 1:text.find("\n", m.end())]
                    self.assertIn("does not match a deep name", line, rel)


class DeployContractTest(unittest.TestCase):
    """The ci.yml job of eng/runbooks/deploy.md and scripts/deploy-from-ci.sh use the same names."""

    def setUp(self):
        self.runbook = doc("runbooks/deploy.md")
        self.script = support.read(DEPLOY_SCRIPT)

    def test_names(self):
        for needle in ("deploy-build", "site.tar.gz", "site.tar.gz.sha256", "build.json", "deploy-build sha256"):
            self.assertIn(needle, self.runbook)
            self.assertIn(needle, self.script)
        self.assertIn("title=deploy-build sha256::", self.runbook)
        self.assertIn('select(.title == "deploy-build sha256")', self.script)

    def test_the_build_job_has_no_secret(self):
        job = re.search(r"```yaml\n(.*?)```", self.runbook, re.S).group(1)
        self.assertNotIn("${{ secrets.", job)
        self.assertIn("contents: read", job)
        self.assertIn("persist-credentials: false", job)
        self.assertIn("github.event_name == 'workflow_dispatch'", job)
        self.assertNotIn("cache:", job)

    def test_the_deny_rule_covers_the_deploy_commands(self):
        for rule in ('"Bash(pnpm cf:*)"', '"Bash(wrangler *)"', '"Bash(scripts/deploy-from-ci.sh *)"'):
            self.assertIn(rule, self.runbook)

    def test_the_script_parses_and_never_builds(self):
        p = subprocess.run(["bash", "-n", DEPLOY_SCRIPT], stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        code = "\n".join(line for line in self.script.splitlines() if not line.lstrip().startswith("#"))
        self.assertNotIn("pnpm build", code)
        self.assertNotIn("cf:deploy", code)


class CompatTest(unittest.TestCase):
    def setUp(self):
        self.text = doc("COMPAT.md")

    def test_merge_keeps_itself(self):
        merged, _notes = ts.merge_compat(self.text, self.text)
        self.assertEqual(merged, self.text)

    def test_merge_takes_a_new_row(self):
        newer = self.text.replace("| EC8 |", "| EC99 | (Z) A new drill | x | | | |\n| EC8 |", 1)
        merged, _notes = ts.merge_compat(newer, self.text)
        self.assertIn("| EC99 | (Z) A new drill |", merged)

    def test_merge_with_a_foreign_table(self):
        """The C1 sync test merges its own small COMPAT text into this one."""
        head = "# eng COMPAT\n\n## 2. Day 0\n\n| Id | Item | Result |\n| --- | --- | --- |\n"
        merged, _notes = ts.merge_compat(head + "| E1 | Drill A | not run |\n", self.text)
        self.assertTrue(merged.startswith(self.text.rstrip("\n")))

    def test_every_row_the_runbooks_name_exists(self):
        ids = re.findall(r"^\| (E[A-Z]\d+) \|", self.text, re.M)
        self.assertEqual(len(ids), len(set(ids)))
        for d in DOCS:
            for ref in re.findall(r"\b(E[CDF]\d+)\b", doc(d)):
                self.assertIn(ref, ids, "%s names %s" % (d, ref))
        for letter, n in zip("ABCDEFGH", range(1, 9)):
            self.assertIn("| EC%d | (%s)" % (n, letter), self.text)


class LinksTest(unittest.TestCase):
    def test_named_pack_files_exist(self):
        targets = set()
        with __import__("tempfile").TemporaryDirectory() as d:
            targets = set(ps.install_pack(d, "eng"))
        for rel in DOCS:
            for ref in set(re.findall(r"`(eng/[A-Za-z0-9_./-]+\.(?:md|sh|json))`", doc(rel))):
                if re.search(r"(cards|briefs|plan|memory|ledger)/", ref) or "<" in ref or ref.endswith("scopes.yaml"):
                    continue
                if ref in ("eng/policy/freeze.json",):  # written by step C4
                    continue
                with self.subTest(doc=rel, ref=ref):
                    self.assertIn(ref, targets)

    def test_runbook_index_lists_every_runbook(self):
        index = doc("runbooks/README.md")
        for name in sorted(os.listdir(RUNBOOKS)):
            if name != "README.md":
                self.assertIn("(%s)" % name, index, name)


class RequiredCheckSourceTest(unittest.TestCase):
    """Review finding: the docs said to add eng/review in E2 without its source. A required status with any source
    passes on a status that the machine account posts itself, so every required context names GitHub Actions."""

    CONTEXTS = ("ci", "privacy-guard", "eng-paths", "eng/review")

    def test_every_required_check_names_its_source(self):
        for rel, needle in (("runbooks/day0.md", "require status checks"), ("WORKFLOWS.md", "require the checks")):
            with self.subTest(doc=rel):
                lines = [line for line in doc(rel).splitlines() if needle in line]
                self.assertEqual(len(lines), 1, "one instruction line in %s" % rel)
                line = lines[0]
                for ctx in self.CONTEXTS:
                    self.assertIn("`%s`" % ctx, line)
                cut = line.index("`eng/review`")
                self.assertIn("from GitHub Actions", line[:cut], "the first three checks name their source")
                self.assertIn("from GitHub Actions", line[cut:], "eng/review names its source in its own clause")


if __name__ == "__main__":
    unittest.main()


class LocalSandboxOverrideTest(unittest.TestCase):
    """Regression (2026-10-21): the install puts the Bash sandbox in the shared project settings,
    which bind the owner's local sessions too (network to the npm registry only, no writes to the
    owner folders). Day 0 must turn it off locally, before the install merges."""

    def test_day0_turns_the_sandbox_off_locally_before_the_install(self):
        text = doc("runbooks/day0.md")
        self.assertIn('`{"sandbox": {"enabled": false}}`', text)
        self.assertLess(text.index("| O5a |"), text.index("| O6 |"))
        self.assertIn("Do step O5a first", text)

    def test_session_rules_say_the_sandbox_binds_local_sessions(self):
        self.assertIn("it also applies to your local sessions", doc("session-rules.md"))
