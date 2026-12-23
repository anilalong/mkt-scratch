"""scripts/build_preflight.sh: the checks of a build session before its first edit (build package 0.6,
docs/CONTRACTS.md section 1.1, COMPAT.md item 238).

Every test builds its own repositories under a temporary folder: a bare origin whose folder name is
the repository name (mkt-template.git, owner-desk.git or a product), and a clone of it. The tool is
called from the clone, with an environment that holds none of ROLE, CLAUDE_CODE_REMOTE and
GITHUB_ACTIONS unless the test sets one (the tests workflow sets GITHUB_ACTIONS).
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import build_preflight as bp  # noqa: E402
from lib import bash_policy  # noqa: E402

SH = os.path.join(SCRIPTS, "build_preflight.sh")
ALERT = re.compile(r"^BUILD ALERT (E[345]): (.+)\. Fix: (.+)\.$")
_CLEAR = ("ROLE", "CLAUDE_CODE_REMOTE", "GITHUB_ACTIONS", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")


def clean_env(**extra):
    env = dict(os.environ)
    for name in _CLEAR:
        env.pop(name, None)
    env.update({"GIT_AUTHOR_NAME": "Owner", "GIT_AUTHOR_EMAIL": "owner@example.invalid",
                "GIT_COMMITTER_NAME": "Owner", "GIT_COMMITTER_EMAIL": "owner@example.invalid",
                "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, "GIT_TERMINAL_PROMPT": "0"})
    env.update(extra)
    return env


def git(cwd, *args):
    p = subprocess.run(("git", "-C", cwd) + args, env=clean_env(), stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, universal_newlines=True, timeout=60)
    if p.returncode != 0:
        raise AssertionError("git %s failed in %s:\n%s" % (" ".join(args), cwd, p.stdout))
    return p.stdout.strip()


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="aw-preflight-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def origin(self, name):
        """A bare repository <name>.git with one commit on main."""
        bare = os.path.join(self.tmp, "remotes", name + ".git")
        if os.path.isdir(bare):
            return bare
        os.makedirs(bare)
        git(bare, "init", "--bare", "--initial-branch=main", ".")
        seed = os.path.join(self.tmp, "seed-" + name)
        os.makedirs(seed)
        git(seed, "init", "--initial-branch=main", ".")
        with open(os.path.join(seed, "README.md"), "w", encoding="utf-8") as f:
            f.write("# %s\n" % name)
        git(seed, "add", "README.md")
        git(seed, "commit", "-m", "first")
        git(seed, "remote", "add", "origin", bare)
        git(seed, "push", "origin", "main")
        return bare

    def clone(self, name="mkt-template", branch=None, folder=None):
        """A clone of a new origin <name>.git, on a new branch from origin/main when one is named."""
        bare = self.origin(name)
        work = os.path.join(self.tmp, folder or name)
        git(self.tmp, "clone", bare, work)
        if branch:
            git(work, "switch", "-c", branch, "origin/main")
        return work

    def advance_main(self, name):
        """One more commit on main of the origin <name>.git, pushed from its seed clone."""
        seed = os.path.join(self.tmp, "seed-" + name)
        with open(os.path.join(seed, "more.txt"), "a", encoding="utf-8") as f:
            f.write("more\n")
        git(seed, "add", "more.txt")
        git(seed, "commit", "-m", "more")
        git(seed, "push", "origin", "main")

    def run_tool(self, cwd, package, script=SH, **extra):
        p = subprocess.run(("bash", script, package) if package is not None else ("bash", script),
                           cwd=cwd, env=clean_env(**extra), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True, timeout=120)
        return p.returncode, p.stdout, p.stderr

    def alerts(self, out):
        """{rule: (what is wrong, fix)} of the alert lines; every line that says BUILD ALERT has the form."""
        found = {}
        order = []
        for line in out.splitlines():
            if "BUILD ALERT" not in line:
                continue
            m = ALERT.match(line)
            self.assertIsNotNone(m, "not in the alert form: %r" % line)
            self.assertNotIn(m.group(1), found, "two lines for %s" % m.group(1))
            found[m.group(1)] = (m.group(2), m.group(3))
            order.append(m.group(1))
        self.assertEqual(order, sorted(order))
        return found

    def assertOnly(self, result, rule, *needles):
        rc, out, err = result
        found = self.alerts(out)
        self.assertEqual(rc, 2, out + err)
        self.assertEqual(sorted(found), [rule], out)
        for needle in needles:
            self.assertIn(needle, found[rule][0] + " | " + found[rule][1])
        return found[rule]


class PassTest(Case):
    def test_a_package_branch_from_the_newest_main_passes(self):
        work = self.clone(branch="owner/aw-2-1-office-finance")
        rc, out, err = self.run_tool(work, "2.1")
        self.assertEqual((rc, err), (0, ""), out)
        self.assertEqual(self.alerts(out), {})
        lines = out.splitlines()
        self.assertEqual(lines[0], "build preflight: package 2.1 in mkt-template on owner/aw-2-1-office-finance. "
                                   "E3, E4 and E5 hold.")
        self.assertIn("the model, the effort and the package number (E6)", lines[1])
        self.assertIn("No parallel multi-agent run for step zero, R2 and R3 (E7)", lines[1])
        self.assertIn("claude --setting-sources user,local", lines[2])
        self.assertEqual(len(lines), 3)

    def test_it_writes_nothing(self):
        work = self.clone(branch="owner/aw-0-6-preflight")
        before = (git(work, "rev-parse", "HEAD"), git(work, "status", "--porcelain", "--ignored"),
                  sorted(os.listdir(work)), git(work, "for-each-ref"))
        self.assertEqual(self.run_tool(work, "0.6")[0], 0)
        self.assertEqual(self.run_tool(work, "2.7")[0], 2)
        after = (git(work, "rev-parse", "HEAD"), git(work, "status", "--porcelain", "--ignored"),
                 sorted(os.listdir(work)), git(work, "for-each-ref"))
        self.assertEqual(before, after)

    def test_a_branch_stacked_on_another_package_passes(self):
        work = self.clone(branch="owner/aw-0-1-decisions")
        with open(os.path.join(work, "note.md"), "w", encoding="utf-8") as f:
            f.write("note\n")
        git(work, "add", "note.md")
        git(work, "commit", "-m", "0.1")
        git(work, "switch", "-c", "owner/aw-0-2-roadmap")
        self.assertEqual(self.run_tool(work, "0.2")[0], 0)

    def test_two_digit_package_numbers(self):
        work = self.clone("owner-desk", branch="owner/aw-3-10-queue")
        rc, out, _ = self.run_tool(work, "3.10")
        self.assertEqual(rc, 0, out)
        self.assertIn("package 3.10 in owner-desk on owner/aw-3-10-queue", out)

    def test_the_python_file_runs_as_the_wrapper_does(self):
        work = self.clone(branch="owner/aw-2-2-memory")
        p = subprocess.run((sys.executable, os.path.join(SCRIPTS, "build_preflight.py"), "2.2"), cwd=work,
                           env=clean_env(), stdout=subprocess.PIPE, universal_newlines=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stdout)


class E3Test(Case):
    def test_each_variable_gives_the_alert(self):
        work = self.clone(branch="owner/aw-2-1-office-finance")
        for name, value in (("ROLE", "doer"), ("ROLE", "control"), ("ROLE", "anything"), ("ROLE", ""),
                            ("CLAUDE_CODE_REMOTE", "true"), ("CLAUDE_CODE_REMOTE", ""),
                            ("GITHUB_ACTIONS", "true")):
            with self.subTest(name=name, value=value):
                wrong, fix = self.assertOnly(self.run_tool(work, "2.1", **{name: value}), "E3",
                                             "not on the owner's machine", "%s is set" % name)
                self.assertIn("ROLE, CLAUDE_CODE_REMOTE and GITHUB_ACTIONS not set", fix)

    def test_a_cloud_session_names_every_variable_that_is_set(self):
        work = self.clone(branch="owner/aw-2-1-office-finance")
        self.assertOnly(self.run_tool(work, "2.1", ROLE="doer", CLAUDE_CODE_REMOTE="true"), "E3",
                        "ROLE and CLAUDE_CODE_REMOTE are set")


class E4Test(Case):
    def test_a_template_package_in_another_repository(self):
        for name in ("owner-desk", "mkt-someproduct"):
            with self.subTest(repository=name):
                work = self.clone(name, branch="owner/aw-2-1-office-finance")
                self.assertOnly(self.run_tool(work, "2.1"), "E4",
                                "package 2.1 is built in mkt-template, and this repository is %s" % name,
                                "start the session in the mkt-template folder")

    def test_a_base_package_in_the_template(self):
        for package in bp.BASE_PACKAGES:
            with self.subTest(package=package):
                self.assertEqual(bp.package_home(package), "base")
        work = self.clone(branch="owner/aw-2-7-reports-screen")
        self.assertOnly(self.run_tool(work, "2.7"), "E4",
                        "package 2.7 is built in owner-desk, and this repository is mkt-template",
                        "start the session in the owner-desk folder")

    def test_a_product_package_in_the_template_and_in_the_product(self):
        work = self.clone(branch="owner/aw-2-10-sync")
        self.assertOnly(self.run_tool(work, "2.10"), "E4",
                        "package 2.10 is a pull request in the product repository, and this repository is "
                        "mkt-template", "the product repository")
        product = self.clone("mkt-someproduct", branch="owner/aw-2-10-sync")
        self.assertEqual(self.run_tool(product, "2.10")[0], 0)

    def test_a_spike_runs_in_a_scratch_repository(self):
        work = self.clone(branch="owner/aw-0-4-talk-spike")
        self.assertOnly(self.run_tool(work, "0.4"), "E4",
                        "package 0.4 is a spike in a scratch repository, and this repository is mkt-template")
        scratch = self.clone("scratch-spikes", branch="owner/aw-3-1-delegated-merge")
        self.assertEqual(self.run_tool(scratch, "3.1")[0], 0)

    def test_the_preflight_package_is_built_in_both(self):
        for name, expect in (("mkt-template", 0), ("owner-desk", 0), ("mkt-someproduct", 2)):
            with self.subTest(repository=name):
                work = self.clone(name, branch="owner/aw-0-6-preflight")
                rc, out, _ = self.run_tool(work, "0.6")
                self.assertEqual(rc, expect, out)
                if expect:
                    self.assertOnly((rc, out, ""), "E4", "built in mkt-template and in owner-desk")

    def test_a_folder_that_is_not_the_root(self):
        work = self.clone(branch="owner/aw-2-1-office-finance")
        sub = os.path.join(work, "docs")
        os.makedirs(sub)
        wrong, fix = self.assertOnly(self.run_tool(sub, "2.1"), "E4", "is not the root of the repository")
        self.assertIn(work, fix)

    def test_a_folder_that_holds_two_repositories(self):
        self.clone("mkt-template", branch="owner/aw-2-1-office-finance")
        self.clone("owner-desk")
        rc, out, _ = self.run_tool(self.tmp, "2.1")
        found = self.alerts(out)
        self.assertEqual(rc, 2)
        self.assertIn("is not a git repository", found["E4"][0])
        self.assertIn("E5", found)

    def test_a_repository_inside_the_repository(self):
        work = self.clone(branch="owner/aw-2-1-office-finance")
        inner = os.path.join(work, "drafts", "other")
        os.makedirs(inner)
        git(inner, "init", "--initial-branch=main", ".")
        self.assertOnly(self.run_tool(work, "2.1"), "E4", "holds more than one repository",
                        os.path.join("drafts", "other"))

    def test_a_worktree_is_not_another_repository(self):
        work = self.clone(branch="owner/aw-2-1-office-finance")
        git(work, "worktree", "add", "-b", "owner/aw-2-2-memory", os.path.join(work, ".claude", "worktrees", "w"),
            "origin/main")
        self.assertEqual(self.run_tool(work, "2.1")[0], 0)

    def test_no_origin(self):
        work = self.clone(branch="owner/aw-2-1-office-finance")
        git(work, "remote", "remove", "origin")
        rc, out, _ = self.run_tool(work, "2.1")
        found = self.alerts(out)
        self.assertEqual(rc, 2)
        self.assertIn("has no origin remote", found["E4"][0])
        self.assertIn("main of origin cannot be read", found["E5"][0])

    def test_remote_url_forms(self):
        for url, name in (("https://github.com/someone/mkt-template.git", "mkt-template"),
                          ("https://github.com/someone/mkt-template", "mkt-template"),
                          ("https://github.com/someone/mkt-template/", "mkt-template"),
                          ("git@github.com:someone/owner-desk.git", "owner-desk"),
                          ("ssh://git@github.com/someone/owner-desk.git", "owner-desk"),
                          ("/tmp/remotes/mkt-someproduct.git", "mkt-someproduct"),
                          ("mkt-template.git\n", "mkt-template")):
            with self.subTest(url=url):
                self.assertEqual(bp.repo_name(url), name)


class E5Test(Case):
    def test_main(self):
        work = self.clone()
        wrong, fix = self.assertOnly(self.run_tool(work, "2.1"), "E5", "the branch is main")
        self.assertIn("git switch -c owner/aw-2-1-<topic> origin/main", fix)

    def test_an_agent_branch(self):
        work = self.clone(branch="claude/make/2026-12-22/B-2026w52-01")
        self.assertOnly(self.run_tool(work, "2.1"), "E5",
                        "the branch claude/make/2026-12-22/B-2026w52-01 is an agent branch")

    def test_a_branch_that_does_not_name_the_package(self):
        for branch in ("owner/reports-screen", "owner/aw-2-2-memory", "owner/aw-2-10-sync", "owner/aw-2-1",
                       "owner/aw-2-1-", "owner/aw-2-1-Office", "aw-2-1-office", "owner/aw-21-office",
                       "feature/owner/aw-2-1-office"):
            with self.subTest(branch=branch):
                work = self.clone(branch=branch, folder="mkt-template-" + re.sub(r"\W", "_", branch))
                self.assertOnly(self.run_tool(work, "2.1"), "E5", "does not name package 2.1")

    def test_no_branch(self):
        work = self.clone(branch="owner/aw-2-1-office-finance")
        git(work, "checkout", "--detach")
        self.assertOnly(self.run_tool(work, "2.1"), "E5", "no branch is checked out")

    def test_a_branch_behind_the_newest_main(self):
        work = self.clone(branch="owner/aw-2-1-office-finance")
        self.advance_main("mkt-template")
        wrong, fix = self.assertOnly(self.run_tool(work, "2.1"), "E5", "does not hold the newest main")
        self.assertIn("git fetch origin", fix)
        git(work, "fetch", "origin")
        self.assertOnly(self.run_tool(work, "2.1"), "E5", "does not hold the newest main")
        git(work, "rebase", "origin/main")
        self.assertEqual(self.run_tool(work, "2.1")[0], 0)

    def test_an_origin_that_does_not_answer_falls_back_to_the_local_main_with_a_note(self):
        work = self.clone(branch="owner/aw-2-1-office-finance")
        git(work, "remote", "set-url", "origin", os.path.join(self.tmp, "gone", "mkt-template.git"))
        rc, out, _ = self.run_tool(work, "2.1")
        self.assertEqual(rc, 0, out)
        self.assertTrue(out.splitlines()[0].startswith("note: origin did not answer"), out)
        self.assertEqual(self.alerts(out), {})


class SeveralRulesTest(Case):
    def test_one_line_for_each_rule_that_fails_in_order(self):
        work = self.clone("owner-desk")
        rc, out, _ = self.run_tool(work, "2.1", ROLE="doer", GITHUB_ACTIONS="true")
        self.assertEqual(rc, 2)
        lines = [l for l in out.splitlines() if l.startswith("BUILD ALERT")]
        self.assertEqual([l.split(":")[0] for l in lines], ["BUILD ALERT E3", "BUILD ALERT E4", "BUILD ALERT E5"])
        self.assertEqual(sorted(self.alerts(out)), ["E3", "E4", "E5"])
        self.assertNotIn("build preflight:", out)

    def test_the_done_when_of_the_package(self):
        """A run in a cloud session, on main and on a claude/ branch each gives its alert."""
        work = self.clone(branch="owner/aw-0-6-preflight")
        self.assertOnly(self.run_tool(work, "0.6", CLAUDE_CODE_REMOTE="true"), "E3")
        git(work, "switch", "main")
        self.assertOnly(self.run_tool(work, "0.6"), "E5", "the branch is main")
        git(work, "switch", "-c", "claude/plan/2026-12-22")
        self.assertOnly(self.run_tool(work, "0.6"), "E5", "is an agent branch")


class UsageTest(Case):
    def test_a_call_it_cannot_read(self):
        work = self.clone(branch="owner/aw-2-1-office-finance")
        for package in (None, "", "2", "2.", "x", "2.0", "1.2", "10.1", "2.1.3", "2-1", " 2.1", "2.100"):
            with self.subTest(package=package):
                rc, out, err = self.run_tool(work, package)
                self.assertEqual(rc, 2)
                self.assertEqual(out, "")
                self.assertIn("usage: scripts/build_preflight.sh <package>", err)
                self.assertNotIn("BUILD ALERT", err)

    def test_help(self):
        work = self.clone()
        rc, out, _ = self.run_tool(work, "--help")
        self.assertEqual(rc, 0)
        self.assertIn("BUILD ALERT <rule>: <what is wrong>. Fix: <one step>.", out)

    def test_package_numbers(self):
        self.assertEqual(bp.parse_package("0.6"), (0, 6))
        self.assertEqual(bp.parse_package("3.12"), (3, 12))
        self.assertEqual(bp.RELEASES, (0, 2, 3, 4, 5, 6, 7, 8, 9))
        homes = dict((p, bp.package_home(p)) for p in ("0.1", "0.4", "0.5", "0.6", "2.1", "2.3", "2.9", "2.11",
                                                       "3.1", "3.5", "3.10", "3.12", "4.6", "9.7"))
        self.assertEqual(homes, {"0.1": "template", "0.4": "scratch", "0.5": "template", "0.6": "both",
                                 "2.1": "template", "2.3": "template", "2.9": "base", "2.11": "product",
                                 "3.1": "scratch", "3.5": "template", "3.10": "base", "3.12": "product",
                                 "4.6": "template", "9.7": "base"})
        lists = bp.BASE_PACKAGES + bp.PRODUCT_PACKAGES + bp.SCRATCH_PACKAGES + bp.BOTH_PACKAGES
        self.assertEqual(len(lists), len(set(lists)))
        for package in lists:
            with self.subTest(package=package):
                self.assertIsNotNone(bp.parse_package(package))


class OwnerToolTest(unittest.TestCase):
    def test_it_is_not_a_session_script(self):
        self.assertNotIn("build_preflight.sh", bash_policy.DOER_SCRIPTS)

    def test_the_wrapper(self):
        with open(SH, encoding="utf-8") as f:
            text = f.read()
        self.assertTrue(text.startswith("#!/bin/bash\n"))
        self.assertIn('exec python3 "$here/build_preflight.py" "$@"', text)
        self.assertTrue(os.access(SH, os.X_OK))

    def test_the_tool_only_reads(self):
        """No git call of the tool can write: it calls git only through git(), with these subcommands."""
        with open(os.path.join(SCRIPTS, "build_preflight.py"), encoding="utf-8") as f:
            text = f.read()
        calls = re.findall(r"\bgit\(cwd, \"([a-z-]+)\"", text)
        self.assertEqual(sorted(set(calls)), ["branch", "ls-remote", "merge-base", "remote", "rev-parse"])
        self.assertEqual(text.count("subprocess.run("), 1)
        for word in ("open(", "os.remove", "os.makedirs", "shutil"):
            with self.subTest(word=word):
                self.assertNotIn(word, text)
        self.assertEqual(text.count("write("), text.count("sys.stderr.write("))


if __name__ == "__main__":
    unittest.main()
