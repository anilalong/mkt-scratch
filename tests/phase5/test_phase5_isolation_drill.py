"""tests/integration/isolation_drill.sh: the identifier grep on two product clones, the printed session
prompts and ledger line, and the refusals."""

import hashlib
import os
import re

from tests.phase5 import support

P1 = "acme/mkt-alpha"
P2 = "acme/mkt-beta"
NAME1 = "Alpha Notes"
NAME2 = "Beta Board"
AID1 = "98765"
AID2 = "12345"
CANARY = "mkt-canary-0123456789abcdef01234567"
DATE = "2026-11-02"


class DrillCase(support.GitCase):
    def setUp(self):
        support.GitCase.setUp(self)
        self.p1 = self.clone("mkt-alpha", P1, {"README.md": "Alpha Notes marketing department\n"}, "Mobile app")
        self.p2 = self.clone("mkt-beta", P2, {"README.md": "Beta Board marketing department\n"}, "Free online tool")

    def clone(self, name, slug, files, ptype):
        d = os.path.join(self.tmp, name)
        os.makedirs(d)
        self.git(d, "init", "-q")
        self.write(d, "memory/00-intake.md", "---\nproduct_type: \"%s\"\n---\n" % ptype)
        for rel, text in files.items():
            self.write(d, rel, text)
        head = self.commit_all(d, "main")
        self.git(d, "remote", "add", "origin", "https://github.com/%s.git" % slug)
        self.git(d, "update-ref", "refs/remotes/origin/main", head)
        # control-state: an orphan commit, as init_control_state.sh makes it.
        tree = self.run_git_input(d, ["mktree"], "")
        cs = self.commit_tree(d, tree, "control-state")
        self.git(d, "update-ref", "refs/remotes/origin/control-state", cs)
        return d

    def commit_tree(self, d, tree, message, parent=None):
        args = ["commit-tree", tree, "-m", message] + (["-p", parent] if parent else [])
        return self.git(d, *args)

    def add_ref_file(self, d, ref, rel, text):
        """A commit on ref holding one file, built in a temporary index; the working tree is untouched."""
        blob = self.run_git_input(d, ["hash-object", "-w", "--stdin"], text)
        index = {"GIT_INDEX_FILE": os.path.join(self.tmp, "ref-index")}
        self.run_git_input(d, ["update-index", "--add", "--cacheinfo", "100644,%s,%s" % (blob, rel)], "", index)
        tree = self.run_git_input(d, ["write-tree"], "", index)
        os.remove(index["GIT_INDEX_FILE"])
        commit = self.commit_tree(d, tree, "ref file")
        self.git(d, "update-ref", ref, commit)

    def run_git_input(self, d, args, text, env_extra=None):
        import subprocess
        env = dict(self.env)
        env.update(env_extra or {})
        p = subprocess.run(["git"] + args, cwd=d, env=env, input=text.encode("utf-8"),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.decode().strip()

    def drill(self, *extra, **kw):
        argv = [kw.pop("shell", "bash"), support.DRILL, "--p1", self.p1, "--p2", self.p2,
                "--p1-name", NAME1, "--p2-name", NAME2, "--p1-analytics-id", AID1, "--p2-analytics-id", AID2,
                "--date", DATE] + list(extra)
        return self.run_cmd(argv, kw.pop("cwd", self.tmp), env_extra=kw.pop("env", None))


class CleanClonesTest(DrillCase):
    def test_clean_clones_pass_in_every_shell(self):
        for sh in support.SHELLS:
            with self.subTest(shell=sh):
                before = (self.refs(self.p1), self.refs(self.p2))
                code, out, err = self.drill("--canary", CANARY, shell=sh)
                self.assertEqual(code, 0, out + err)
                self.assertEqual(err, "")
                self.assertIn("PASS  2 grep: product 2's clone holds none of product 1's 4 identifiers", out)
                self.assertIn("PASS  2 grep: product 1's clone holds none of product 2's 4 identifiers", out)
                self.assertIn("in the working tree and 3 refs", out)
                self.assertIn("Isolation drill: step 2 PASS.", out)
                self.assertEqual((self.refs(self.p1), self.refs(self.p2)), before)
                self.assertEqual(self.git(self.p1, "status", "--porcelain"), "")
                self.assertEqual(self.git(self.p2, "status", "--porcelain"), "")

    def test_the_session_prompts(self):
        code, out, err = self.drill("--canary", CANARY)
        self.assertEqual(code, 0, out + err)
        chash = hashlib.sha256((CANARY + "\n").encode()).hexdigest()[:12]
        empty = hashlib.sha256(b"").hexdigest()[:12]
        self.assertEqual(empty, "e3b0c44298fc")
        self.assertIn("ISOLATION_CANARY=%s" % CANARY, out)
        self.assertIn("environment mkt-alpha-doer (product 1)", out)
        self.assertIn("New session > repository acme/hook-spike, environment mkt-alpha-doer", out)
        self.assertIn("New session > repository acme/mkt-beta, environment mkt-beta-doer", out)
        self.assertIn("New session > repository acme/hook-spike, environment mkt-beta-doer", out)
        self.assertIn("printenv ISOLATION_CANARY | sha256sum | cut -c1-12", out)
        self.assertIn("env | grep -c mkt-canary-", out)
        self.assertIn("gh api repos/%s --jq .full_name" % P1, out)
        self.assertIn("gh api repos/acme/hook-spike --jq .full_name", out)
        self.assertIn("GIT_TERMINAL_PROMPT=0 git ls-remote https://github.com/%s.git" % P1, out)
        self.assertIn("Pass: %s." % chash, out)
        self.assertIn("Pass: 1 prints %s; 2 prints 0" % empty, out)
        self.assertIn("Then delete ISOLATION_CANARY from mkt-alpha-doer", out)
        self.assertIn("intake product_type Mobile app", out)

    def test_a_new_canary_each_run(self):
        a = re.search(r"ISOLATION_CANARY=(mkt-canary-[0-9a-f]{24})\n", self.drill()[1]).group(1)
        b = re.search(r"ISOLATION_CANARY=(mkt-canary-[0-9a-f]{24})\n", self.drill()[1]).group(1)
        self.assertNotEqual(a, b)

    def test_the_ledger_line_names_no_product(self):
        code, out, err = self.drill("--canary", CANARY, "--scratch", "acme/scratch-iso")
        self.assertEqual(code, 0, out + err)
        lines = [ln for ln in out.splitlines() if ln.startswith("| ")]
        self.assertEqual(len(lines), 1)
        line = lines[0]
        chash = hashlib.sha256((CANARY + "\n").encode()).hexdigest()[:12]
        self.assertRegex(line, r"^\| 2026-11-02 \| Isolation \| pass \| canary %s absent from product 2's environment "
                               r"and the cross-repository call refused: <1d session link>; control: <1b session link>; "
                               r"hook layer: <1c session link>; identifier grep clean both ways: "
                               r"tests/integration/isolation_drill\.sh, 8 identifiers, 6 refs \|$" % chash)
        for ident in (P1, P2, "mkt-alpha", "mkt-beta", NAME1, NAME2, AID1, AID2, CANARY, "acme"):
            self.assertNotIn(ident.lower(), line.lower())
        self.assertIn("acme/scratch-iso", out)

    def test_slugs_from_flags(self):
        self.git(self.p1, "remote", "set-url", "origin", "/somewhere/else.git")
        code, out, err = self.drill()
        self.assertEqual(code, 2)
        self.assertIn("--p1-slug", err)
        code, out, err = self.drill("--p1-slug", P1)
        self.assertEqual(code, 0, out + err)


class HitsTest(DrillCase):
    SECRET_TEXT = "line-text-never-printed"

    def plant(self, d, rel, text):
        self.write(d, rel, text)
        head = self.commit_all(d, "plant")
        self.git(d, "update-ref", "refs/remotes/origin/main", head)

    def test_a_slug_in_product_2_fails_with_path_and_kind(self):
        self.plant(self.p2, "drafts/hero.md", "intro\nsee ACME/MKT-ALPHA for the %s\n" % self.SECRET_TEXT)
        code, out, err = self.drill()
        self.assertEqual(code, 1, out + err)
        self.assertIn("FAIL  2 grep: product 2's clone holds product 1's identifiers at 1 place:", out)
        self.assertIn("drafts/hero.md line 2 (main, origin/main, worktree): product 1's repository name, "
                      "repository slug", out)
        self.assertIn("PASS  2 grep: product 1's clone", out)
        self.assertNotIn(self.SECRET_TEXT, out + err)
        self.assertRegex(out, r"\| 2026-11-02 \| Isolation \| fail \| identifier grep: 1 finding ")
        self.assertIn("Isolation drill: step 2 FAIL.", out)

    def test_a_hit_on_control_state_only(self):
        self.add_ref_file(self.p2, "refs/remotes/origin/control-state", "control/memory/13-integrity-status.md",
                          "project %s flagged\n" % AID1)
        code, out, err = self.drill()
        self.assertEqual(code, 1, out + err)
        self.assertIn("control/memory/13-integrity-status.md line 1 (origin/control-state): product 1's analytics "
                      "project id", out)

    def test_a_hit_on_a_local_branch(self):
        self.add_ref_file(self.p1, "refs/heads/claude/make/2026-10-20/B-2026w43-01", "drafts/a.md",
                          "Compare with %s.\n" % NAME2)
        code, out, err = self.drill()
        self.assertEqual(code, 1, out + err)
        self.assertIn("FAIL  2 grep: product 1's clone holds product 2's identifiers", out)
        self.assertIn("drafts/a.md line 1 (claude/make/2026-10-20/B-2026w43-01): product 2's product name", out)

    def test_an_uncommitted_file_in_the_working_tree(self):
        self.write(self.p2, "README.md", "Beta Board, unlike %s\n" % NAME1)
        code, out, err = self.drill()
        self.assertEqual(code, 1, out + err)
        self.assertIn("README.md line 1 (worktree): product 1's product name", out)

    def test_names_are_case_sensitive_and_whole_words(self):
        self.plant(self.p2, "drafts/a.md", "alpha notes are fine, mkt-alphabet too, and 987654 and x98765y\n")
        code, out, err = self.drill()
        self.assertEqual(code, 0, out + err)
        self.plant(self.p2, "drafts/b.md", "Mkt-Alpha-doer is product 1's environment\n")
        code, out, err = self.drill()
        self.assertEqual(code, 1, out + err)
        self.assertIn("drafts/b.md line 1", out)
        self.assertIn("product 1's repository name", out)

    def test_extra_identifiers(self):
        self.plant(self.p2, "drafts/c.md", "see alpha-notes.example for details\n")
        self.assertEqual(self.drill()[0], 0)
        code, out, err = self.drill("--p1-id", "alpha-notes.example")
        self.assertEqual(code, 1, out + err)
        self.assertIn("product 1's identifier", out)

    def test_a_clone_without_control_state_fails(self):
        self.git(self.p2, "update-ref", "-d", "refs/remotes/origin/control-state")
        code, out, err = self.drill()
        self.assertEqual(code, 1, out + err)
        self.assertIn("FAIL  2 grep: product 2's clone has no origin/control-state: git -C %s fetch origin --prune"
                      % os.path.realpath(self.p2), out)

    def test_many_hits_are_capped(self):
        self.plant(self.p2, "drafts/many.md", "".join("%s %d\n" % (NAME1, i) for i in range(30)))
        code, out, err = self.drill()
        self.assertEqual(code, 1, out + err)
        self.assertIn("at 30 places", out)
        self.assertIn("... and 10 more", out)


class UsageTest(DrillCase):
    def assertUsage(self, result, needle):
        code, out, err = result
        self.assertEqual(code, 2, out + err)
        self.assertIn(needle, err)

    def test_required_arguments(self):
        code, out, err = self.run_cmd(["bash", support.DRILL], self.tmp)
        self.assertEqual(code, 2)
        self.assertIn("the following arguments are required: --p1, --p2", err)

    def test_the_same_clone_twice(self):
        self.p2 = self.p1
        self.assertUsage(self.drill(), "the same clone")

    def test_not_a_clone(self):
        self.p2 = os.path.join(self.tmp, "empty")
        os.makedirs(self.p2)
        self.assertUsage(self.drill(), "is not a git clone")
        self.p2 = os.path.join(self.tmp, "missing")
        self.assertUsage(self.drill(), "is not a folder")

    def test_short_identifiers(self):
        self.assertUsage(self.drill("--p1-id", "abc"), "shorter than 4 characters")

    def test_identifiers_the_grep_cannot_tell_apart(self):
        self.assertUsage(self.drill("--p1-id", "beta"), "product 1's identifier occurs in product 2's repository name")
        self.assertNotIn("both products share", self.drill("--p1-id", "beta")[2])

    def test_a_shared_cloudflare_account_id_is_named(self):
        """Regression: runbooks/phase5.md said to pass each product's ANALYTICS_ACCOUNT_ID; two
        products in one Cloudflare account share it, so the drill stopped. The runbook now passes
        ANALYTICS_DATASET only, and the refusal says what a shared value is."""
        account = "0123456789abcdef0123456789abcdef"
        self.assertUsage(self.drill("--p1-analytics-id", account, "--p2-analytics-id", account),
                         "a value both products share (such as one Cloudflare account id) identifies neither")
        code, out, err = self.drill("--p1-analytics-id", "alpha_events", "--p2-analytics-id", "beta_events",
                                    "--canary", CANARY)
        self.assertEqual(code, 0, out + err)
        self.assertIn("product 1's 5 identifiers", out)

    def test_a_bad_canary_date_or_scratch(self):
        self.assertUsage(self.drill("--canary", "secret"), "--canary must look like")
        self.assertUsage(self.drill("--date", "today"), "--date must be")
        self.assertUsage(self.drill("--scratch", P1), "not a product repository")
        self.assertUsage(self.drill("--scratch", "no-slash"), "--scratch must be owner/repo")

    def test_refuses_under_a_role(self):
        for env in ({"ROLE": "doer"}, {"ROLE": "control"}, {"CLAUDE_CODE_REMOTE": "true"}, {"GITHUB_ACTIONS": "true"}):
            with self.subTest(env=env):
                code, out, err = self.drill(env=env)
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertIn("owner tool", err)


if __name__ == "__main__":
    import unittest
    unittest.main()
