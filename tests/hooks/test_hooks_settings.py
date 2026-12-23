"""The checked-in .claude/settings.json and the hook files themselves."""

import json
import os
import py_compile
import stat
import subprocess
import tempfile
import unittest

from tests.hooks import support

SETTINGS = os.path.join(support.REPO, ".claude", "settings.json")
OWNER_ONLY = [
    ".claude/**", ".github/**", "scripts/**", "tests/**", "docs/**", "CLAUDE.md", "design/**", "policy/**",
    "runbooks/**", "guardrails.yaml", "CODEOWNERS", "COMPAT.md", "README.md", "memory/INDEX.md",
    "memory/OWNERS", "ledger/usage.md", "ledger/drills.md", "agents-dormant/**", "control-state-layout/**",
    ".git/**",
    # Agent instruction files in any folder (review 2, R2-M2; lib/paths.py AGENT_INSTRUCTION_PATTERNS).
    "**/CLAUDE.md", "**/CLAUDE.local.md", "**/.claude/**", "**/.claude", "**/.mcp.json",
]
BASH_DENY = [
    "gh pr *", "gh issue *", "gh workflow *", "gh run *", "gh secret *", "gh variable *", "gh repo *",
    "gh auth *", "gh release *", "gh ruleset *", "git push --force *", "git push -f *", "git config *",
    "curl *", "wget *",
]
# Paths only hooks and scripts write (lib/paths.py is_script_only).
SCRIPT_ONLY = ["inputs/untrusted/**", "ledger/audit/**", "cards/*.failed"]
# Tools that can run commands, message out or schedule work: removed from the session by name.
BARE_TOOL_DENY = ["WebFetch", "WebSearch", "Monitor", "RemoteTrigger", "SendMessage", "Artifact",
                  "PushNotification", "CronCreate"]
MCP_DENY = [
    "stripe", "paddle", "lemonsqueezy", "revenuecat", "superwall", "chargebee", "app-store-connect",
    "appstoreconnect", "google-play", "play-console", "docusign", "pandadoc", "ironclad", "hubspot",
    "mailchimp", "klaviyo", "customerio", "meta-ads", "google-ads", "linkedin-ads", "tiktok-ads",
    "apple-search-ads",
]


# M11 (plans/mcp-reads-plan.md, decision M11; CONTRACTS.md section 9): one glob removes every MCP tool from the
# session, beside the hook's empty MCP_ALLOWED, and the project opts out of the claude.ai connectors that Claude Code
# loads itself in a terminal session. Both packs carry the same two settings (tests/packs_eng/test_eng_pack_values.py).
MCP_GLOB = "mcp__*"
# Tool names an MCP server can give a session: the configured form, the terminal connector form and the desktop
# app form (a uuid as the server name). No allow or ask rule may match any of them.
MCP_SAMPLE_NAMES = ("mcp__stripe__create_refund", "mcp__claude_ai_Meta_Ads__ads_get_ad_entities",
                    "mcp__1a59c906-04da-521d-bda7-7f71b9f9e01c__read", "mcp__x__y")


def rule_matches_mcp(rule, name):
    """True when a permission rule can match the MCP tool name (Claude Code reads * as a glob in the tool-name
    position; a rule with parentheses never names an MCP tool, and mcp__<server> covers every tool of the server)."""
    import fnmatch
    if not isinstance(rule, str) or "(" in rule:
        return False
    r = rule.strip()
    return fnmatch.fnmatchcase(name, r) or (r.startswith("mcp__") and name.startswith(r.rstrip("*").rstrip("_") + "__"))


BLOCKING = ("PreToolUse", "ConfigChange")


def hook_command(settings, event):
    return settings["hooks"][event][0]["hooks"][0]["command"]


class Settings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(SETTINGS, encoding="utf-8") as f:
            cls.s = json.load(f)

    def test_schema_and_env(self):
        self.assertEqual(self.s["$schema"], "https://json.schemastore.org/claude-code-settings.json")
        # CLAUDE_CODE_DISABLE_BACKGROUND_TASKS: Claude waits for subagents (COMPAT.md item 233).
        self.assertEqual(self.s["env"], {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
                                         "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1",
                                         "CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH": "1"})

    def test_no_allow_and_no_default_mode(self):
        perms = self.s["permissions"]
        self.assertNotIn("allow", perms)
        self.assertNotIn("ask", perms)
        self.assertNotIn("defaultMode", perms)
        self.assertNotIn("defaultMode", self.s)

    def test_deny_list(self):
        deny = self.s["permissions"]["deny"]
        self.assertEqual(len(deny), len(set(deny)), "duplicate deny rules")
        for rule in BARE_TOOL_DENY + ["Bash(%s)" % b for b in BASH_DENY] \
                + ["Edit(/%s)" % p for p in OWNER_ONLY + SCRIPT_ONLY] + ["mcp__%s" % m for m in MCP_DENY]:
            self.assertIn(rule, deny)
        for rule in deny:
            if rule.startswith("Edit("):
                self.assertTrue(rule.startswith("Edit(/") and not rule.startswith("Edit(//"), rule)
            if rule.startswith("Bash("):
                self.assertIn(" *)", rule, "keep the space before *: " + rule)

    def test_every_mcp_tool_is_denied_and_none_is_allowed(self):
        deny = self.s["permissions"]["deny"]
        self.assertIn(MCP_GLOB, deny)
        self.assertEqual(deny[-1], MCP_GLOB, "the glob closes the list")
        for name in MCP_SAMPLE_NAMES:
            with self.subTest(name=name):
                self.assertTrue(any(rule_matches_mcp(r, name) for r in deny), "no deny rule removes %s" % name)
                for kind in ("allow", "ask"):
                    for rule in self.s["permissions"].get(kind, []):
                        self.assertFalse(rule_matches_mcp(rule, name), "%s rule %s matches %s" % (kind, rule, name))
        # The matcher itself: a glob, a server rule and a server glob match; a Bash or Edit rule never does.
        self.assertTrue(rule_matches_mcp("mcp__*", "mcp__a__b"))
        self.assertTrue(rule_matches_mcp("mcp__stripe", "mcp__stripe__x"))
        self.assertTrue(rule_matches_mcp("mcp__stripe__*", "mcp__stripe__x"))
        self.assertFalse(rule_matches_mcp("mcp__stripe", "mcp__stripes__x"))
        self.assertFalse(rule_matches_mcp("Bash(mcp__*)", "mcp__a__b"))
        self.assertFalse(rule_matches_mcp("WebFetch", "mcp__a__b"))

    def test_claude_ai_connectors_are_off_for_this_project(self):
        self.assertIs(self.s["disableClaudeAiConnectors"], True)

    def test_hooks(self):
        hooks = self.s["hooks"]
        self.assertEqual(sorted(hooks), ["ConfigChange", "PostToolUse", "PostToolUseFailure", "PreToolUse", "Stop"])
        expected_matchers = {
            "PreToolUse": "*", "PostToolUse": "*", "PostToolUseFailure": "*", "Stop": None,
            "ConfigChange": "user_settings|project_settings|local_settings|skills",
        }
        for event, groups in hooks.items():
            self.assertEqual(len(groups), 1, event)
            group = groups[0]
            self.assertEqual(group.get("matcher"), expected_matchers[event], event)
            self.assertEqual(len(group["hooks"]), 1)
            h = group["hooks"][0]
            self.assertEqual(h["type"], "command")
            # PreToolUse and ConfigChange end with || exit 2 (review of template PR #1, M2): when hooks.sh is missing,
            # bash exits 127, which Claude Code reads as a non-blocking error; exit 2 blocks instead.
            tail = " || exit 2" if event in BLOCKING else ""
            self.assertEqual(h["command"], 'bash "${CLAUDE_PROJECT_DIR}/.claude/hooks/hooks.sh" %s%s' % (event, tail))
            self.assertEqual(h["timeout"], 30)

    def test_hook_files(self):
        sh = os.path.join(support.REPO, ".claude", "hooks", "hooks.sh")
        self.assertTrue(os.stat(sh).st_mode & stat.S_IXUSR)
        subprocess.run(["bash", "-n", sh], check=True)
        if os.path.exists("/bin/bash"):
            subprocess.run(["/bin/bash", "-n", sh], check=True)
        with tempfile.TemporaryDirectory() as d:
            for rel in (".claude/hooks/hooks.py", "scripts/lib/bash_policy.py", "scripts/lib/ghapi_policy.py",
                        "scripts/lib/killswitch.py", "scripts/lib/audit.py"):
                py_compile.compile(os.path.join(support.REPO, rel), cfile=os.path.join(d, "x.pyc"), doraise=True)


class BlockingFallback(support.HookTestCase):
    """The hook commands as a shell runs them. hooks.sh exits only 0 or 2 for PreToolUse and ConfigChange, so
    || exit 2 changes no result of a hook that ran; it turns "hooks.sh is missing" (exit 127, a non-blocking error
    for Claude Code) into a block. Stop and the PostToolUse events keep their plain command: a block there would
    loop or mean nothing."""

    def run_command(self, event, project_dir, data, env=None):
        with open(SETTINGS, encoding="utf-8") as f:
            command = hook_command(json.load(f), event)
        e = dict(env or self.env())
        e["CLAUDE_PROJECT_DIR"] = project_dir
        return subprocess.run(["/bin/sh", "-c", command], input=json.dumps(data).encode("utf-8"), env=e,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90)

    def pre_data(self, command):
        return {"session_id": self.session, "cwd": self.root, "hook_event_name": "PreToolUse", "tool_name": "Bash",
                "tool_input": {"command": command}, "tool_use_id": "toolu_01"}

    def test_a_missing_hooks_sh_blocks(self):
        empty = os.path.join(self.tmp, "no-hooks")
        os.makedirs(empty)
        for event in BLOCKING:
            with self.subTest(event=event):
                p = self.run_command(event, empty, self.pre_data("git status"))
                self.assertEqual(p.returncode, 2, p.stderr)
                self.assertIn(b"No such file", p.stderr)

    def test_a_hook_that_ran_keeps_its_result(self):
        p = self.run_command("PreToolUse", self.root, self.pre_data("git status"))
        self.assertEqual((p.returncode, p.stdout), (0, b""), p.stderr)
        p = self.run_command("PreToolUse", self.root, self.pre_data("curl https://example.com"))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
        # Your own machine (ROLE unset): hooks.sh allows everything, and the fallback does not change that.
        p = self.run_command("PreToolUse", self.root, self.pre_data("curl https://example.com"),
                             env=self.env(ROLE=None, MKT_HOOK_TEST=None))
        self.assertEqual((p.returncode, p.stdout), (0, b""), p.stderr)
        change = {"session_id": self.session, "cwd": self.root, "hook_event_name": "ConfigChange",
                  "source": "project_settings", "file_path": os.path.join(self.root, ".claude", "settings.json")}
        p = self.run_command("ConfigChange", self.root, change)
        self.assertEqual(p.returncode, 2, "a doer's settings change is blocked, as before")
        p = self.run_command("ConfigChange", self.root, change, env=self.env(ROLE=None, MKT_HOOK_TEST=None))
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_the_other_events_never_block(self):
        with open(SETTINGS, encoding="utf-8") as f:
            settings = json.load(f)
        for event in ("PostToolUse", "PostToolUseFailure", "Stop"):
            with self.subTest(event=event):
                self.assertNotIn("exit", hook_command(settings, event))


if __name__ == "__main__":
    unittest.main()
