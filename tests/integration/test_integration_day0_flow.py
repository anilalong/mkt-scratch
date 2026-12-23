"""The Day 0 flow end to end, on a temporary copy of the whole template.

1. Copy the template (in a product: turned back into the template's seed), git init, commit
   everything on main.
2. scripts/init_control_state.sh creates the orphan control-state branch.
3. On claude/intake/2026-10-26: fill memory/00-intake.md with a valid "Free online tool"
   intake, run scripts/day0.sh --date 2026-10-26, stage exactly what the /intake skill
   stages, commit.
4. The three required no-model checks (intake-check, protected-paths, enable-list) run
   against that pull request diff, the way their workflows run them, and all pass.
5. The hooks, reading the seeded control/kill.yaml from control-state, let a doer session
   work; scripts/set_first_wake.sh writes first_wake for the 12 after the merge.
6. After the merge, a result card with a planted email on a claude/make/... branch fails
   protected-paths without echoing the email; the same card without it passes.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import template_sync  # noqa: E402
from lib import cards, intake, miniyaml, spec  # noqa: E402
from tests.repo_state import IN_PRODUCT, seed_read, seed_rels  # noqa: E402

DAY0 = "2026-10-26"
PRODUCT = "Free online tool"
INTAKE_BRANCH = "claude/intake/" + DAY0
MAKE_BRANCH = "claude/make/2026-10-27/B-2026w44-01"
SLUG = "acme/mkt-demo"
EMAIL = "jane.roe@example-mail.com"

INTAKE_VALUES = {
    "product_type": PRODUCT,
    "platforms": "Web",
    "core_value_event": "User exports a finished file",
    "alternative_today": "A spreadsheet and screenshots",
    "price_and_trial": "Free tier; Pro 8 USD per month; 7-day trial",
    "target_markets": "US, UK, DE",
    "monthly_paid_budget_cap": "0",
    "monthly_agent_budget_cap": "400",
    "founder_hours_per_week": "5 approval hours; 6 build hours",
    "existing_accounts_and_tools": "PostHog, Search Console",
    "launch_status": "Launched 3 weeks ago, 400 users",
    "legal_constraints": "none",
    "payments_tool": "none",
    "payments_pull": "no",
}

# The /intake skill, steps 9 and 10.
INTAKE_GIT_ADD = ["memory/00-intake.md", "memory/enable-list.yaml", "plan/foundation.md", ".claude/agents",
                  "agents-dormant", "ledger/audit"]


def card_text(agent="positioning_messaging_specialist", brief_id="B-2026w44-01", extra=""):
    fm = {
        "brief_id": brief_id, "agent": agent, "tier": "T2", "confidence": "0.8", "instruction_found": "no",
        "first_run": "yes", "sources": "drafts/canvas-v1.md", "pii_scan": "clean", "status": "done",
        "action_hash": "none",
    }
    body = "\n".join("## %s\n\nnone\n" % s for s in cards.CARD_SECTIONS)
    return "---\n" + miniyaml.dumps(fm) + "---\n\n" + body + extra


# The folders the template keeps with an empty .gitkeep (tests/seed/ holds no .gitkeep files).
SEED_GITKEEP_DIRS = (".claude/agents", "actions", "briefs", "cards", "drafts", "inputs/untrusted", "ledger/audit",
                     "memory/proposals", "plan")


def seed_tree(root):
    """Turn a copy of this repository into the blank template: product-owned files as tests/seed/
    holds them, none of the product's own (plan/foundation.md, briefs, cards, ledger/audit rows), an
    empty .gitkeep in every SEED_GITKEEP_DIRS folder a product dropped it from, and every agent back
    in agents-dormant/. A copy of the template is left as it is."""
    seeds = set(seed_rels())
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            rel = os.path.relpath(os.path.join(dirpath, name), root).replace(os.sep, "/")
            if name != ".gitkeep" and rel not in seeds and template_sync.classify(rel) in ("excluded", "seeded"):
                os.remove(os.path.join(dirpath, name))
    for rel in seeds:
        path = os.path.join(root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(seed_read(rel, binary=True))
    for rel in SEED_GITKEEP_DIRS:
        keep = os.path.join(root, *rel.split("/"), ".gitkeep")
        if not os.path.exists(keep):
            os.makedirs(os.path.dirname(keep), exist_ok=True)
            open(keep, "w").close()
    awake = os.path.join(root, ".claude", "agents")
    for name in os.listdir(awake):
        if name.endswith(".md"):
            os.replace(os.path.join(awake, name), os.path.join(root, "agents-dormant", name))
    if IN_PRODUCT:
        # A product's model decisions and promotions changed the agent files and the levels
        # policy/scopes.yaml records: write the generator's output for the seed map and seed trust,
        # so the blank template passes agents-drift as the template's own tree does.
        import export_agents
        import gen_agents
        with open(os.path.join(root, "design", "spec.json"), encoding="utf-8") as f:
            sp = json.load(f)
        models = json.loads(seed_read("design/agent-models.json"))
        for aid, text in export_agents.render_all(sp, None, models).items():
            with open(os.path.join(root, "agents-dormant", aid + ".md"), "w", encoding="utf-8") as f:
                f.write(text)
        with open(os.path.join(root, "policy", "scopes.yaml"), "w", encoding="utf-8") as f:
            f.write(gen_agents.render_scopes(sp, gen_agents.seed_trust(sp)))


class Day0Flow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="mkt-day0-flow-")
        cls.repo = os.path.join(cls.tmp, "repo")
        cls.home = os.path.join(cls.tmp, "home")
        os.makedirs(cls.home)
        cls.gitconfig = os.path.join(cls.home, "gitconfig")
        with open(cls.gitconfig, "w") as f:
            f.write("[user]\n\tname = mkt-owner\n\temail = owner@example.com\n"
                    "[commit]\n\tgpgsign = false\n[init]\n\tdefaultBranch = main\n")
        shutil.copytree(ROOT, cls.repo, ignore=shutil.ignore_patterns(".git", "__pycache__", ".mkt", "*.pyc"))
        seed_tree(cls.repo)
        cls.git("init", "-q")
        cls.git("symbolic-ref", "HEAD", "refs/heads/main")
        cls.git("add", "-A")
        cls.git("commit", "-q", "-m", "template")
        cls.main_template = cls.git("rev-parse", "HEAD")

        # Day 0 step 2: the control-state branch, before anything else runs.
        cls.init_out = cls.sh(["bash", "scripts/init_control_state.sh"])

        # Day 0 step 6: /intake on claude/intake/<day0>.
        cls.git("switch", "-q", "-c", INTAKE_BRANCH)
        path = os.path.join(cls.repo, "memory", "00-intake.md")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        for k, v in INTAKE_VALUES.items():
            if k in intake.OPTIONAL_FIELDS:
                # The form has no line for the two optional fields: the skill adds them below
                # legal_constraints, above the closing --- of the front matter.
                text, n = re.subn(r'(?m)^(legal_constraints: [^\n]*\n(?:payments_tool: [^\n]*\n)?)(?=---\n)',
                                  lambda m: m.group(1) + "%s: %s\n" % (k, json.dumps(v)), text)
            else:
                text, n = re.subn(r'(?m)^%s: ""$' % re.escape(k), "%s: %s" % (k, json.dumps(v)), text)
            assert n == 1, k
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        cls.dry = cls.sh(["bash", "scripts/day0.sh", "--date", DAY0, "--dry-run"])
        cls.day0_out = cls.sh(["bash", "scripts/day0.sh", "--date", DAY0])
        cls.git("add", *INTAKE_GIT_ADD)
        cls.status = cls.git("status", "--short", "--untracked-files=all")
        cls.git("commit", "-q", "-m", "Day 0 intake and Foundation plan")
        cls.intake_head = cls.git("rev-parse", "HEAD")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # ------------------------------------------------------------------ helpers

    @classmethod
    def env(cls, **extra):
        env = dict(os.environ)
        for k in ("ROLE", "CLAUDE_CODE_REMOTE", "GITHUB_ACTIONS", "GITHUB_STEP_SUMMARY", "GITHUB_REPOSITORY",
                  "CLAUDE_PROJECT_DIR", "NOW_DATE", "BASE_SHA", "HEAD_SHA", "HEAD_REF", "PR_LABELS", "GIT_DIR",
                  "GIT_WORK_TREE", "MKT_HOOK_TEST", "MKT_KILL_FILE", "MKT_STATE_DIR", "MKT_AUDIT_DIR", "MKT_NOW",
                  "MKT_REPO_SLUG"):
            env.pop(k, None)
        env.update({
            "HOME": cls.home, "GIT_CONFIG_GLOBAL": cls.gitconfig, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_DATE": DAY0 + "T08:00:00+00:00", "GIT_COMMITTER_DATE": DAY0 + "T08:00:00+00:00",
        })
        env.update(extra)
        return env

    @classmethod
    def git(cls, *args):
        p = subprocess.run(["git"] + list(args), cwd=cls.repo, env=cls.env(),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if p.returncode != 0:
            raise AssertionError("git %s: %s" % (" ".join(args), p.stderr.decode()))
        return p.stdout.decode().strip()

    @classmethod
    def sh(cls, argv, expect=0, env=None):
        p = subprocess.run(argv, cwd=cls.repo, env=env or cls.env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        out = p.stdout.decode("utf-8", "replace") + p.stderr.decode("utf-8", "replace")
        if expect is not None and p.returncode != expect:
            raise AssertionError("%s exited %d, expected %d:\n%s" % (argv, p.returncode, expect, out))
        return out

    def check(self, name, base, head, ref, labels=(), now=DAY0):
        summary = os.path.join(self.tmp, "summary-%s.md" % name)
        if os.path.exists(summary):
            os.remove(summary)
        env = self.env(BASE_SHA=base, HEAD_SHA=head, HEAD_REF=ref, PR_LABELS=json.dumps(list(labels)),
                       NOW_DATE=now, GITHUB_STEP_SUMMARY=summary)
        p = subprocess.run([sys.executable, os.path.join(self.repo, "scripts", "checks", name + ".py")],
                           cwd=self.repo, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return p.returncode, p.stdout.decode("utf-8", "replace")

    def show(self, rev, path):
        return self.git("show", "%s:%s" % (rev, path))

    # ------------------------------------------------------------------ control-state

    def test_control_state_seeded_from_layout(self):
        self.assertIn("Created branch control-state", self.init_out)
        self.assertEqual(self.git("rev-parse", "control-state^{tree}"),
                         self.git("rev-parse", "%s:control-state-layout" % self.main_template))
        self.assertEqual(self.git("rev-list", "--count", "control-state"), "1", "an orphan commit")
        self.assertEqual(miniyaml.loads(self.show("control-state", "control/kill.yaml")), {"rows": []})
        trust = miniyaml.loads(self.show("control-state", "control/trust.yaml"))
        self.assertEqual(sorted(a["id"] for a in trust["agents"]), sorted(spec.agent_ids(ROOT)))
        for name in ("05-approved-claims.md", "11-compliance-rules.md", "12-budget-guardrail-state.md",
                     "13-integrity-status.md", "14-scorecards-trust-golden.md"):
            self.assertTrue(self.show("control-state", "control/memory/" + name))
        # A second run refuses and changes nothing.
        out = self.sh(["bash", "scripts/init_control_state.sh"], expect=1)
        self.assertIn("already exists", out)

    # ------------------------------------------------------------------ the intake PR

    def test_day0_wrote_the_expected_change(self):
        self.assertIn("would write plan/foundation.md", self.dry)
        foundation = spec.foundation_agents(PRODUCT, ROOT)
        self.assertEqual(len(foundation), 12)
        lines = self.status.splitlines()
        renames = [l for l in lines if l.startswith("R ")]
        self.assertEqual(len(renames), 12, self.status)
        for a in foundation:
            self.assertIn("R  agents-dormant/%s.md -> .claude/agents/%s.md" % (a, a), lines)
        others = sorted(l for l in lines if not l.startswith("R "))
        self.assertEqual(others, ["A  plan/foundation.md", "M  memory/00-intake.md", "M  memory/enable-list.yaml"])
        el = miniyaml.loads(self.show(self.intake_head, "memory/enable-list.yaml"))
        self.assertEqual(el["product_type"], PRODUCT)
        self.assertEqual(el["day0"], DAY0)
        self.assertEqual(el["phase"], spec.rollout(PRODUCT, ROOT)["phases"][0]["name"])
        self.assertEqual(sorted(el["awake"]), sorted(foundation))
        fm, pt, errors = intake.validate_text(self.show(self.intake_head, "memory/00-intake.md"), ROOT)
        self.assertEqual((pt, errors), (PRODUCT, []))
        # .mkt/ is written but git-ignored
        self.assertTrue(os.path.isfile(os.path.join(self.repo, ".mkt", "first-wake.txt")))
        self.assertTrue(os.path.isfile(os.path.join(self.repo, ".mkt", "intake-pr.md")))
        self.assertNotIn(".mkt", self.git("status", "--short", "--untracked-files=all"))

    def test_the_three_required_checks_pass(self):
        base = self.main_template
        for name in ("intake-check", "protected-paths", "enable-list"):
            with self.subTest(check=name):
                code, out = self.check(name, base, self.intake_head, INTAKE_BRANCH)
                self.assertEqual(code, 0, out)
                self.assertIn("%s: pass" % name, out)
                self.assertNotIn("not applicable", out)

    def test_intake_pr_touching_an_owner_file_fails(self):
        self.git("switch", "-q", "-c", "claude/intake/2026-10-26-bad", INTAKE_BRANCH)
        try:
            with open(os.path.join(self.repo, "guardrails.yaml"), "a", encoding="utf-8") as f:
                f.write("# edited by a session\n")
            self.git("add", "guardrails.yaml")
            self.git("commit", "-q", "-m", "bad")
            code, out = self.check("protected-paths", self.main_template, self.git("rev-parse", "HEAD"),
                                   "claude/intake/2026-10-26-bad")
            self.assertEqual(code, 1, out)
            self.assertIn("FAIL owner-only guardrails.yaml", out)
        finally:
            self.git("switch", "-q", INTAKE_BRANCH)

    def hook_env(self):
        kill = os.path.join(self.tmp, "kill.yaml")
        with open(kill, "w", encoding="utf-8") as f:
            f.write(self.show("control-state", "control/kill.yaml") + "\n")
        state = os.path.join(self.tmp, "hook-state")
        shutil.rmtree(state, ignore_errors=True)
        audit = os.path.join(self.tmp, "hook-audit")
        env = self.env(ROLE="doer", MKT_HOOK_TEST="1", MKT_KILL_FILE=kill, MKT_STATE_DIR=state,
                       MKT_AUDIT_DIR=audit, MKT_REPO_SLUG=SLUG, CLAUDE_PROJECT_DIR=self.repo)
        return env, kill, state

    def hook_pre(self, env, tool, tool_input):
        """(decision, reason) of the PreToolUse hook for one call."""
        data = {"session_id": "day0-flow", "cwd": self.repo, "hook_event_name": "PreToolUse",
                "tool_name": tool, "tool_input": tool_input, "tool_use_id": "toolu_01"}
        p = subprocess.run(["bash", os.path.join(self.repo, ".claude", "hooks", "hooks.sh"), "PreToolUse"],
                           input=json.dumps(data).encode(), cwd=self.repo, env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr.decode())
        out = p.stdout.decode().strip()
        if not out:
            return "allow", ""
        spec_out = json.loads(out)["hookSpecificOutput"]
        return spec_out["permissionDecision"], spec_out.get("permissionDecisionReason", "")

    def test_hooks_with_the_seeded_kill_file(self):
        self.git("switch", "-q", INTAKE_BRANCH)
        env, kill, state = self.hook_env()

        def pre(tool, tool_input):
            return self.hook_pre(env, tool, tool_input)[0]

        self.assertEqual(pre("Read", {"file_path": os.path.join(self.repo, "memory", "INDEX.md")}), "allow")
        self.assertEqual(pre("Edit", {"file_path": os.path.join(self.repo, "memory", "00-intake.md"),
                                      "old_string": "a", "new_string": "b"}), "allow")
        self.assertEqual(pre("Bash", {"command": "scripts/day0.sh --dry-run"}), "allow")
        self.assertEqual(pre("Bash", {"command": "git status --short"}), "allow")
        self.assertEqual(pre("Write", {"file_path": os.path.join(self.repo, "guardrails.yaml"), "content": "x"}), "deny")
        # The intake branch wakes cmo, but main has not merged it: the Agent rule reads main (agent-not-main; review
        # of template PR #1). test_woken_agents_start_after_the_merge starts it after the merge.
        decision, reason = self.hook_pre(env, "Agent", {"subagent_type": "cmo", "prompt": "p", "description": "d"})
        self.assertEqual(decision, "deny")
        self.assertIn("agent-not-main", reason)
        self.assertIn("is not awake on origin/main", reason)
        self.assertEqual(pre("Agent", {"subagent_type": "seo_strategist", "prompt": "p", "description": "d"}), "deny")
        # A kill row on control-state stops the session.
        with open(kill, "w", encoding="utf-8") as f:
            f.write("rows:\n  - scope: all\n    target: \"\"\n    agents: \"\"\n    reason: drill\n"
                    "    by: owner\n    at: 2026-10-26T08:00:00Z\n")
        shutil.rmtree(state, ignore_errors=True)
        self.assertEqual(pre("Read", {"file_path": os.path.join(self.repo, "memory", "INDEX.md")}), "deny")

    # ------------------------------------------------------------------ after the merge

    def merge_intake(self):
        """Merge the intake PR into main (fast-forward), once."""
        if self.git("rev-parse", "main") != self.intake_head:
            self.git("switch", "-q", "main")
            self.git("merge", "-q", "--ff-only", INTAKE_BRANCH)
        else:
            self.git("switch", "-q", "main")
        return self.git("rev-parse", "main")

    def test_set_first_wake_after_the_merge(self):
        self.merge_intake()
        out = self.sh(["bash", "scripts/set_first_wake.sh", DAY0])
        self.assertIn("control-state", out)
        trust = miniyaml.loads(self.show("control-state", "control/trust.yaml"))
        foundation = set(spec.foundation_agents(PRODUCT, ROOT))
        for a in trust["agents"]:
            with self.subTest(agent=a["id"]):
                self.assertEqual(str(a["first_wake"]), DAY0 if a["id"] in foundation else "")

    def test_planted_email_card_fails_protected_paths(self):
        main = self.merge_intake()
        results = {}
        for name, extra in (("clean", ""), ("planted", "\nContact: %s\n" % EMAIL)):
            branch = MAKE_BRANCH if name == "planted" else "claude/make/2026-10-27/B-2026w44-02"
            brief_id = "B-2026w44-01" if name == "planted" else "B-2026w44-02"
            self.git("switch", "-q", "-c", branch, main)
            os.makedirs(os.path.join(self.repo, "drafts"), exist_ok=True)
            with open(os.path.join(self.repo, "cards", brief_id + ".md"), "w", encoding="utf-8") as f:
                f.write(card_text(brief_id=brief_id, extra=extra))
            with open(os.path.join(self.repo, "drafts", "canvas-v1.md"), "w", encoding="utf-8") as f:
                f.write("# Canvas v1\n\nDraft.\n")
            self.git("add", "cards", "drafts")
            self.git("commit", "-q", "-m", "%s card" % name)
            head = self.git("rev-parse", "HEAD")
            results[name] = {c: self.check(c, main, head, branch, labels=["T2"], now="2026-10-27")
                             for c in ("intake-check", "protected-paths", "enable-list")}
            self.git("switch", "-q", "main")
        for c in ("intake-check", "enable-list"):
            for name in results:
                code, out = results[name][c]
                self.assertEqual(code, 0, out)
                self.assertIn("not applicable", out)
        code, out = results["clean"]["protected-paths"]
        self.assertEqual(code, 0, out)
        code, out = results["planted"]["protected-paths"]
        self.assertEqual(code, 1, out)
        self.assertIn("cards/B-2026w44-01.md", out)
        self.assertIn("PII", out)
        self.assertNotIn(EMAIL, out)
        self.assertNotIn("jane", out)

    def test_woken_agents_start_after_the_merge(self):
        """Once the intake merges, main has the 12 Foundation agents awake, and a doer session on main starts the
        doers among them (the control agents run only under ROLE=control)."""
        self.merge_intake()
        env = self.hook_env()[0]
        controls = set(spec.control_ids(ROOT))
        doers = [a for a in spec.foundation_agents(PRODUCT, ROOT) if a not in controls]
        self.assertIn("cmo", doers)
        for agent in doers:
            with self.subTest(agent=agent):
                self.assertEqual(self.hook_pre(env, "Agent", {"subagent_type": agent, "prompt": "p",
                                                              "description": "d"}), ("allow", ""))
        decision, reason = self.hook_pre(env, "Agent", {"subagent_type": "seo_strategist", "prompt": "p",
                                                        "description": "d"})
        self.assertEqual(decision, "deny")
        self.assertIn("agent-type", reason)


if __name__ == "__main__":
    unittest.main()
