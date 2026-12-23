"""Cross-component consistency: the pieces six builders wrote agree with each other.

- one intake validator (lib/intake.py) behind scripts/day0.py and intake-check, and the
  intake template, CONTRACTS section 14 and the spec agree on the 14 fields;
- the .claude/settings.json Edit deny rules cover only owner-only and script-only paths
  (lib/paths.py) and never a path a doer session must write;
- guardrails.yaml router keys are the keys scripts/route.py reads;
- agent files' tools agree with the hook's Agent rule (no doer gets Agent or Bash; awake
  doers can be spawned, controls cannot be spawned by a doer session);
- .gitignore covers .mkt/;
- every .sh passes bash -n, every .py compiles, every .json parses, every SKILL.md and
  agent front matter parses, and the hook commands in settings.json point at real files.
"""

import fnmatch
import glob
import importlib.util
import json
import os
import py_compile
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from lib import cards, intake, miniyaml, paths, spec  # noqa: E402
from tests.hooks import support  # noqa: E402
from tests.repo_state import IN_PRODUCT, agent_path, seed_intake, seed_read  # noqa: E402

SKIP_DIRS = {".git", "__pycache__", ".mkt"}


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def walk(suffix):
    out = []
    for dirpath, dirnames, files in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in files:
            if name.endswith(suffix):
                out.append(os.path.join(dirpath, name))
    return sorted(out)


def load_module(name, rel):
    s = importlib.util.spec_from_file_location(name, os.path.join(ROOT, rel))
    mod = importlib.util.module_from_spec(s)
    s.loader.exec_module(mod)
    return mod


# --------------------------------------------------------------------------- (b) intake

GOOD = {
    "product_type": "Free online tool", "platforms": "Web", "core_value_event": "User exports a finished file",
    "alternative_today": "A spreadsheet and screenshots", "price_and_trial": "Free tier; Pro 8 USD per month",
    "target_markets": "US, UK, DE", "monthly_paid_budget_cap": "0", "monthly_agent_budget_cap": "400",
    "founder_hours_per_week": "5 approval hours; 6 build hours",
    "existing_accounts_and_tools": "PostHog, Search Console", "launch_status": "Launched 3 weeks ago, 400 users",
    "legal_constraints": "none",
}


class IntakeFormatAgrees(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.day0 = load_module("mkt_day0_under_test", "scripts/day0.py")
        cls.check = load_module("mkt_intake_check_under_test", "scripts/checks/intake-check.py")

    def test_fields_agree_everywhere(self):
        from_spec = [f["field"] for f in spec.load_spec(ROOT)["orchestration"]["intake"]]
        self.assertEqual(intake.FIELDS, from_spec)
        self.assertEqual(intake.fields(ROOT), from_spec)
        self.assertEqual(self.day0.intake_fields(ROOT), from_spec)
        self.assertEqual(self.check.FIELDS, from_spec)
        contracts = read("docs/CONTRACTS.md").split("## 14. Intake file", 1)[1].split("\n## ", 1)[0]
        self.assertEqual(re.findall(r"`([a-z_]+)`", contracts.split("in the design's order:", 1)[1].split(".", 1)[0]),
                         from_spec)
        # The file holds the required fields in the design's order; the two optional ones follow when the
        # intake skill wrote them (the template's own form never holds them: intake-check fails every pull
        # request that changes that file while its values are empty).
        template = intake.parse(read("memory/00-intake.md"))
        required = [f for f in from_spec if f not in intake.OPTIONAL_FIELDS]
        self.assertEqual(list(template), [f for f in from_spec if f in template])
        self.assertEqual([f for f in template if f in required], required)
        if not IN_PRODUCT:
            self.assertEqual(list(template), required)
        if IN_PRODUCT:   # a product's intake PR filled it, and intake-check passed it
            self.assertEqual(intake.validate(template, ROOT)[1], [])
        else:
            self.assertTrue(all(v == "" for v in template.values()))

    def test_one_validator(self):
        """day0.py and intake-check both delegate to lib.intake and keep no rules of their own."""
        for rel in ("scripts/day0.py", "scripts/checks/intake-check.py"):
            text = read(rel)
            with self.subTest(file=rel):
                self.assertRegex(text, r"from lib import [^\n]*\bintake\b")
                self.assertNotIn("pii.scan", text)
                self.assertNotIn(r"^\d+$", text)
                self.assertNotIn("product_types(", text)

    def test_template_intake_fails_both_ways(self):
        # The blank seed of the file (in a product past Day 0, its filled values blanked).
        fm = intake.parse(seed_intake(read("memory/00-intake.md")))
        _pt, errors = intake.validate(fm, ROOT)
        self.assertEqual(sorted(e[1] for e in errors if e[0] == "empty"), sorted(fm))
        self.assertGreaterEqual(len(fm), 12)
        self.assertEqual(len(self.day0.validate_intake(fm, ROOT)), len(fm))

    def test_day0_and_intake_check_agree_case_by_case(self):
        cases = [
            ({}, True),
            ({"monthly_paid_budget_cap": "1500"}, True),
            ({"founder_hours_per_week": "11"}, True),
            ({"legal_constraints": "GDPR; no health claims"}, True),
            ({"product_type": "B2B SaaS"}, True),
            ({"product_type": "mobile app"}, False),
            ({"product_type": ""}, False),
            ({"monthly_paid_budget_cap": "1,500"}, False),
            ({"monthly_paid_budget_cap": "$1500"}, False),
            ({"monthly_agent_budget_cap": "0"}, False),
            ({"founder_hours_per_week": "some"}, False),
            ({"founder_hours_per_week": "0"}, False),
            ({"existing_accounts_and_tools": "ask founder@acme-mail.com"}, False),
            ({"favourite_colour": "blue"}, False),
        ]
        for change, valid in cases:
            fm = dict(GOOD)
            fm.update(change)
            fm = dict((k, v) for k, v in fm.items())
            with self.subTest(change=change):
                day0_errors = self.day0.validate_intake(fm, ROOT)
                report = _Report()
                pt = self.check.check_fields(_render(fm), report)
                self.assertEqual(not day0_errors, valid, day0_errors)
                self.assertEqual(not report.failures, valid, report.failures)
                self.assertEqual(pt is not None, change.get("product_type", "Free online tool") in spec.product_types(ROOT))
                for line in day0_errors + ["%s %s %s" % f for f in report.failures]:
                    self.assertNotIn("acme-mail", line)
                    self.assertNotIn("blue", line)


class _Report(object):
    def __init__(self):
        self.failures = []

    def fail(self, rule, subject, detail=""):
        self.failures.append((rule, subject, detail))


def _render(fm):
    lines = ["---"] + ["%s: %s" % (k, json.dumps(v)) for k, v in fm.items()] + ["---", "", "notes"]
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- (c) settings vs paths

DOER_NEEDS = [
    "drafts/x.md", "drafts/sense/2026-10-20.md", "briefs/B-2026w43-01.md", "cards/B-2026w43-01.md",
    "cards/make-2026-10-20.md", "actions/B-2026w43-01.json",
    "memory/proposals/02-B-2026w43-01.md", "memory/01-product-facts.md",
    "memory/02-positioning-canvas.md", "memory/15-decision-log.md", "memory/17-tracking-plan-registry.md",
    "plan/foundation.md", "plan/2026-w43.md", "memory/enable-list.yaml", "memory/00-intake.md",
]


def deny_matches(pattern, path):
    """Gitignore-style match of a root-anchored Edit rule (Edit(/a/**), Edit(/file), Edit(/**/name))."""
    pat = pattern.lstrip("/")
    if pat.startswith("**/"):
        parts = path.split("/")
        return any(deny_matches(pat[3:], "/".join(parts[i:])) for i in range(len(parts)))
    if pat.endswith("/**"):
        return path.startswith(pat[:-2])
    return fnmatch.fnmatchcase(path, pat)


def sample_for(pattern):
    """A path the rule denies. A rule for any folder (/**/name) gets a name below drafts/, a doer folder."""
    pat = pattern.lstrip("/")
    if pat.startswith("**/"):
        pat = "drafts/" + pat[3:]
    return pat[:-2] + "x/y.md" if pat.endswith("/**") else pat


class SettingsAgreeWithPaths(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, ".claude", "settings.json"), encoding="utf-8") as f:
            cls.settings = json.load(f)
        cls.edit_rules = [r[len("Edit("):-1] for r in cls.settings["permissions"]["deny"] if r.startswith("Edit(")]

    def test_every_edit_deny_is_owner_only(self):
        self.assertGreater(len(self.edit_rules), 15)
        for rule in self.edit_rules:
            with self.subTest(rule=rule):
                self.assertTrue(rule.startswith("/"), "Edit rules are root-anchored")
                sample = sample_for(rule)
                self.assertTrue(paths.classify(sample) == "owner" or paths.is_script_only(sample), sample)
                self.assertFalse(paths.is_doer_writable(sample))

    def test_script_only_paths_are_denied_but_may_ride_on_a_branch(self):
        for path in ("inputs/untrusted/2026-10-20/a.txt", "inputs/untrusted/2026-10-20/a.txt.flag",
                     "ledger/audit/2026-10-20/s.tsv", "cards/B-2026w43-01.failed", "cards/make-2026-10-20.failed"):
            with self.subTest(path=path):
                self.assertTrue(paths.is_script_only(path))
                self.assertFalse(paths.is_doer_writable(path))
                self.assertEqual(paths.classify(path), "always", "protected-paths still accepts it on a branch")
                self.assertTrue([r for r in self.edit_rules if deny_matches(r, path)], "%s has no Edit deny" % path)

    def test_no_edit_deny_blocks_a_doer_path(self):
        for path in DOER_NEEDS:
            with self.subTest(path=path):
                self.assertTrue(paths.is_doer_writable(path), path)
                hits = [r for r in self.edit_rules if deny_matches(r, path)]
                self.assertEqual(hits, [], "%s is denied by %s" % (path, hits))

    def test_agent_instruction_files_are_denied_in_any_folder(self):
        # Review 2, R2-M2: the hook is the wall (any letter case); the Edit rules are a second layer for the usual case.
        for pat in paths.AGENT_INSTRUCTION_PATTERNS:
            with self.subTest(pattern=pat):
                self.assertIn("/" + pat, self.edit_rules)
        for path in ("CLAUDE.md", "drafts/CLAUDE.md", "memory/proposals/CLAUDE.md", "drafts/CLAUDE.local.md",
                     "drafts/.claude/skills/x/SKILL.md", "drafts/.mcp.json", ".mcp.json", "CLAUDE.local.md",
                     "drafts/.claude", "memory/proposals/.claude"):
            with self.subTest(path=path):
                self.assertTrue([r for r in self.edit_rules if deny_matches(r, path)], "%s has no Edit deny" % path)
                self.assertFalse(paths.is_doer_writable(path))

    def test_contract_owner_list_is_denied(self):
        contracts = read("docs/CONTRACTS.md")
        owner = contracts.split("Everything else is owner-only:", 1)[1].split("\n", 1)[0]
        for item in re.findall(r"`([^`]+)`", owner):
            with self.subTest(item=item):
                self.assertIn("/" + item, self.edit_rules)

    def test_hook_commands_point_at_real_files(self):
        hooks = self.settings["hooks"]
        self.assertEqual(sorted(hooks), ["ConfigChange", "PostToolUse", "PostToolUseFailure", "PreToolUse", "Stop"])
        for event, groups in hooks.items():
            for group in groups:
                for h in group["hooks"]:
                    with self.subTest(event=event):
                        m = re.match(r'^bash "\$\{CLAUDE_PROJECT_DIR\}/([^"]+)" (\w+)( \|\| exit 2)?$', h["command"])
                        self.assertIsNotNone(m, h["command"])
                        target = os.path.join(ROOT, m.group(1))
                        self.assertTrue(os.path.isfile(target), m.group(1))
                        self.assertTrue(os.stat(target).st_mode & stat.S_IXUSR)
                        self.assertEqual(m.group(2), event)
                        self.assertEqual(bool(m.group(3)), event in ("PreToolUse", "ConfigChange"), h["command"])
                        self.assertLess(h["timeout"], 60)
        hooks_py = os.path.join(ROOT, ".claude", "hooks", "hooks.py")
        self.assertTrue(os.path.isfile(hooks_py))
        self.assertIn("hooks.py", read(".claude/hooks/hooks.sh"))


# --------------------------------------------------------------------------- (d) router keys

class RouterReadsGuardrails(unittest.TestCase):
    def test_router_keys_match(self):
        route = load_module("mkt_route_under_test", "scripts/route.py")
        data = miniyaml.load(os.path.join(ROOT, "guardrails.yaml"))
        self.assertIsInstance(data.get("router"), dict)
        self.assertEqual(sorted(data["router"]), sorted(route.DEFAULTS))
        th, notes = route.load_thresholds(os.path.join(ROOT, "guardrails.yaml"))
        self.assertEqual(notes, [], "guardrails.yaml must parse with miniyaml")
        if IN_PRODUCT:   # the owner may set a key to a whole number by PR (CONTRACTS section 12)
            for key in route.DEFAULTS:
                value = data["router"][key].strip()
                self.assertEqual(th[key], int(value) if value else route.DEFAULTS[key], key)
        else:
            self.assertEqual(th, route.DEFAULTS)
        contracts = read("docs/CONTRACTS.md").split("## 12. Router", 1)[1]
        for key in route.DEFAULTS:
            self.assertIn(key + ":", contracts)

    def test_a_filled_threshold_changes_the_tier(self):
        route = load_module("mkt_route_under_test2", "scripts/route.py")
        with tempfile.TemporaryDirectory() as d:
            g = os.path.join(d, "guardrails.yaml")
            text = seed_read("guardrails.yaml").replace('t2_spend_per_day: ""', 't2_spend_per_day: "10"', 1)
            with open(g, "w", encoding="utf-8") as f:
                f.write(text)
            th, notes = route.load_thresholds(g)
            self.assertEqual(th["t2_spend_per_day"], 10)
            self.assertEqual(notes, [])


# --------------------------------------------------------------------------- (e) agents vs hooks

DOER_TOOLS = ["Read", "Grep", "Glob", "Write", "Edit"]
CONTROL_TOOLS = ["Read", "Grep", "Glob"]


def agent_front_matter(path):
    with open(path, encoding="utf-8") as f:
        fm_text, _ = cards.split_front_matter(f.read())
    return miniyaml.loads(fm_text)


class AgentToolsAgreeWithHooks(support.HookTestCase):
    def test_agent_files_never_get_agent_or_bash(self):
        files = glob.glob(os.path.join(ROOT, "agents-dormant", "*.md")) + \
            glob.glob(os.path.join(ROOT, ".claude", "agents", "*.md"))
        self.assertEqual(sorted(os.path.basename(p)[:-3] for p in files), sorted(spec.agent_ids(ROOT)))
        controls = set(spec.control_ids(ROOT))
        for path in files:
            fm = agent_front_matter(path)
            tools = [t.strip() for t in fm["tools"].split(",")]
            with self.subTest(agent=fm["name"]):
                self.assertEqual(fm["name"], os.path.basename(path)[:-3])
                self.assertEqual(tools, CONTROL_TOOLS if fm["name"] in controls else DOER_TOOLS)
                for banned in ("Agent", "Task", "Bash", "WebFetch", "WebSearch", "NotebookEdit"):
                    self.assertNotIn(banned, tools)

    def test_hook_spawns_awake_doers_only(self):
        foundation = spec.foundation_agents("Free online tool", ROOT)
        for a in foundation:
            shutil.copy2(agent_path(a, ROOT), os.path.join(self.root, ".claude", "agents"))
        # one control file in .claude/agents still cannot be spawned by a doer session
        shutil.copy2(agent_path("budget_controller", ROOT),
                     os.path.join(self.root, ".claude", "agents"))
        call = lambda t, **kw: self.pre("Agent", {"description": "d", "prompt": "p", "subagent_type": t}, **kw)  # noqa: E731
        doers = [a for a in foundation if a not in spec.control_ids(ROOT)]
        for a in doers[:3]:
            self.assertAllowed(call(a))
        self.assertDenied(call("budget_controller"), "agent-control")
        dormant = [a for a in spec.agent_ids(ROOT) if a not in foundation and a not in spec.control_ids(ROOT)][0]
        self.assertDenied(call(dormant), "agent-type")
        self.assertDenied(call(doers[0], agent_type=doers[1]), "agent-depth")


class OwnerScriptsRefuseSessions(unittest.TestCase):
    """The owner-only scripts are off the session script list (lib/bash_policy.DOER_SCRIPTS), and
    they also guard themselves: they refuse to write under ROLE, CLAUDE_CODE_REMOTE or GITHUB_ACTIONS."""

    def test_bash_policy_denies_the_owner_scripts(self):
        from lib import bash_policy
        for cmd in ("scripts/init_control_state.sh", "scripts/set_first_wake.sh 2026-10-26 cmo",
                    "scripts/export_agents.sh --out drafts/x", "bash scripts/export_agents.sh --check",
                    "scripts/usage_report.sh --plan max5x", "scripts/fill_guardrails.sh --dry-run",
                    "scripts/fill_mandate.sh --dry-run", "bash scripts/fill_mandate.sh --envelopes",
                    "scripts/gen_agents.sh", "bash scripts/gen_agents.sh --check",
                    "scripts/owner_merge.sh 7", "bash scripts/owner_merge.sh 7 --dry-run"):
            with self.subTest(cmd=cmd):
                ok, rule, _ = bash_policy.check(cmd, "acme/mkt-demo", ROOT, cwd=ROOT)
                self.assertEqual((ok, rule), (False, "bash-script"))

    def run_script(self, argv, **env_extra):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "out")
            env = dict(os.environ)
            for k in ("ROLE", "CLAUDE_CODE_REMOTE", "GITHUB_ACTIONS"):
                env.pop(k, None)
            env.update(env_extra)
            argv = [a.replace("@OUT@", out) for a in argv]
            p = subprocess.run(argv, cwd=d, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            wrote = os.path.exists(out) and bool(os.listdir(out))
            return p.returncode, p.stderr.decode("utf-8", "replace"), wrote

    def test_owner_scripts_refuse(self):
        scripts = os.path.join(ROOT, "scripts")
        cases = [
            ["bash", os.path.join(scripts, "init_control_state.sh")],
            ["bash", os.path.join(scripts, "set_first_wake.sh"), "2026-10-26", "cmo"],
            ["bash", os.path.join(scripts, "export_agents.sh"), "--out", "@OUT@"],
            ["bash", os.path.join(scripts, "usage_report.sh"), "--plan", "max5x", "--ledger", "@OUT@/usage.md"],
            ["bash", os.path.join(scripts, "fill_guardrails.sh"), "--guardrails", "@OUT@/guardrails.yaml"],
            ["bash", os.path.join(scripts, "fill_mandate.sh"), "--root", "@OUT@", "--set", "ceiling=L1"],
            ["bash", os.path.join(scripts, "gen_agents.sh")],
            ["bash", os.path.join(scripts, "owner_merge.sh"), "7", "--repo", "acme/mkt-demo", "--dry-run"],
        ]
        for argv in cases:
            for env in ({"ROLE": "doer"}, {"ROLE": "control"}, {"CLAUDE_CODE_REMOTE": "true"},
                        {"GITHUB_ACTIONS": "true"}):
                with self.subTest(script=os.path.basename(argv[1]), env=env):
                    code, err, wrote = self.run_script(argv, **env)
                    self.assertNotEqual(code, 0, err)
                    self.assertFalse(wrote)
                    self.assertRegex(err, r"owner|role")


# --------------------------------------------------------------------------- (f) and (g)

class RepositoryHygiene(unittest.TestCase):
    def test_gitignore_covers_mkt(self):
        lines = [l.strip() for l in read(".gitignore").splitlines()]
        self.assertIn(".mkt/", lines)
        with tempfile.TemporaryDirectory() as d:
            shutil.copy2(os.path.join(ROOT, ".gitignore"), os.path.join(d, ".gitignore"))
            subprocess.run(["git", "init", "-q", d], check=True)
            for rel in (".mkt/first-wake.txt", ".mkt/intake-pr.md", ".mkt/control-memory/05-approved-claims.md"):
                p = subprocess.run(["git", "-C", d, "check-ignore", "-q", rel])
                self.assertEqual(p.returncode, 0, rel)

    def test_shell_scripts_parse(self):
        files = walk(".sh")
        self.assertGreater(len(files), 10)
        shells = ["bash"] + (["/bin/bash"] if os.path.exists("/bin/bash") else [])
        for path in files:
            for sh in shells:
                with self.subTest(script=os.path.relpath(path, ROOT), shell=sh):
                    p = subprocess.run([sh, "-n", path], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                    self.assertEqual(p.returncode, 0, p.stderr.decode())

    def test_python_compiles(self):
        files = walk(".py")
        self.assertGreater(len(files), 40)
        with tempfile.TemporaryDirectory() as d:
            for path in files:
                with self.subTest(file=os.path.relpath(path, ROOT)):
                    py_compile.compile(path, cfile=os.path.join(d, "x.pyc"), doraise=True)

    def test_json_parses(self):
        files = walk(".json")
        self.assertIn(os.path.join(ROOT, ".claude", "settings.json"), files)
        self.assertIn(os.path.join(ROOT, "design", "spec.json"), files)
        for path in files:
            with self.subTest(file=os.path.relpath(path, ROOT)):
                with open(path, encoding="utf-8") as f:
                    json.load(f)

    def test_skill_front_matter_parses(self):
        files = sorted(glob.glob(os.path.join(ROOT, ".claude", "skills", "*", "SKILL.md")))
        self.assertEqual(len(files), 7)
        for path in files:
            with self.subTest(skill=path):
                fm = agent_front_matter(path)
                self.assertEqual(fm["name"], os.path.basename(os.path.dirname(path)))
                self.assertTrue(fm["description"])

    def test_agent_front_matter_parses(self):
        for path in sorted(glob.glob(os.path.join(ROOT, "agents-dormant", "*.md")) +
                           glob.glob(os.path.join(ROOT, ".claude", "agents", "*.md"))):
            with self.subTest(agent=os.path.basename(path)):
                fm = agent_front_matter(path)
                self.assertEqual(list(fm), ["name", "description", "tools", "model", "maxTurns"])

    def test_yaml_files_parse(self):
        for rel in ("guardrails.yaml", "memory/enable-list.yaml", "control-state-layout/control/kill.yaml",
                    "control-state-layout/control/trust.yaml"):
            with self.subTest(file=rel):
                self.assertIsInstance(miniyaml.load(os.path.join(ROOT, rel)), dict)


if __name__ == "__main__":
    unittest.main()
