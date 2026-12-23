"""scripts/control/scope_audit.py: reading the tool access registry table, scope cells, tool keys,
the design's tool scopes and the settings deny list."""

import json
import os
import sys
import unittest

from tests.repo_state import IS_TEMPLATE
from tests.scope_audit.support import ANALYTICS_ROW, FETCH_ROW, ROOT, SHIPPED_GRANTS, read, registry

sys.path.insert(0, os.path.join(ROOT, "scripts"))

from control import scope_audit as sa  # noqa: E402


class RegistryTableTest(unittest.TestCase):
    def test_the_template_registry_parses(self):
        rows, errors = sa.parse_registry(read(sa.REGISTRY_PATH))
        self.assertEqual(errors, [])
        text = read(sa.REGISTRY_PATH).split("\n")
        if IS_TEMPLATE:   # exactly the three shipped grants, each "pending Day 0"
            self.assertEqual([(r["agent"], r["tool"], r["scopes"]) for r in rows],
                             [(a, t, ["R"]) for a, t in SHIPPED_GRANTS])
        for agent, tool in SHIPPED_GRANTS:
            # A product keeps the three grants: its Day 0 registry PR fills their PR number and date
            # (runbooks/day0.md step 4 action 7); later grants are rows of their own.
            found = [r for r in rows if (r["agent"], r["tool"]) == (agent, tool)]
            with self.subTest(agent=agent, tool=tool):
                self.assertEqual(len(found), 1)
                r = found[0]
                self.assertEqual(r["scopes"], ["R"])
                self.assertIn(r["tool"], text[r["line"] - 1])
                self.assertTrue(r["secret_store"])
                if IS_TEMPLATE or "pending Day 0" in text[r["line"] - 1]:
                    self.assertIsNone(r["pr"])
                    self.assertIsNone(r["date"])
                else:
                    self.assertIsInstance(r["pr"], int)
                    self.assertIsNotNone(r["date"])

    def test_row_fields(self):
        rows, errors = sa.parse_registry(registry([
            ANALYTICS_ROW, FETCH_ROW,
            "| `content_writer` | Webflow publish via `.github/workflows/ship-webflow.yml` | WL (lane web_publish) | "
            "Actions environment ship | https://github.com/acme/mkt/pull/41 | 2026-12-01 |\n",
            "| budget_controller | `mcp__meta-ads__pause` | spend (lower-only) | Actions environment | PR 9 | |\n",
        ]))
        self.assertEqual(errors, [])
        cw = rows[2]
        self.assertEqual((cw["agent"], cw["tool"], cw["scopes"], cw["lane"], cw["pr"], cw["date"]),
                         ("content_writer", ".github/workflows/ship-webflow.yml", ["WL"], "web_publish", 41,
                          "2026-12-01"))
        bc = rows[3]
        self.assertEqual((bc["tool"], bc["scopes"], bc["pr"], bc["date"]), ("mcp__meta-ads__pause", ["spend"], 9, None))
        self.assertEqual(rows[1]["pr"], 3)
        self.assertFalse(rows[1]["secret_store"])   # "none"

    def test_missing_section_table_or_columns_is_an_error(self):
        self.assertIn("no '## Tool access registry' section", sa.parse_registry("# 17\n\nNothing.\n")[1][0])
        self.assertIn("has no table", sa.parse_registry("## Tool access registry\n\nNone.\n")[1][0])
        bad = "## Tool access registry\n\n| agent | tool | scope |\n| --- | --- | --- |\n| cmo | x | R |\n"
        self.assertIn("columns are not", sa.parse_registry(bad)[1][0])
        self.assertIn("could not be read", sa.parse_registry(None)[1][0])

    def test_the_table_ends_at_a_blank_line_or_the_next_section(self):
        text = registry([ANALYTICS_ROW]) + "\nA note.\n\n| not | the | registry | table | at | all |\n" \
            "## Next section\n| cmo | scripts/x.sh | R | | #1 | |\n"
        rows, errors = sa.parse_registry(text)
        self.assertEqual(errors, [])
        self.assertEqual(len(rows), 1)

    def test_agent_cell_that_is_not_an_id(self):
        rows, _e = sa.parse_registry(registry(["| Head of Analytics | scripts/analytics.sh | R | x | #1 | |\n",
                                               "| | scripts/analytics.sh | R | x | #1 | |\n"]))
        self.assertEqual([r["agent"] for r in rows], ["?", "?"])

    def test_short_rows_are_padded(self):
        rows, errors = sa.parse_registry(registry(["| cmo | scripts/analytics.sh |\n"]))
        self.assertEqual(errors, [])
        self.assertEqual((rows[0]["scope_problem"], rows[0]["pr"], rows[0]["cells"]), ("missing", None, 2))


class ScopeCellTest(unittest.TestCase):
    def test_scopes(self):
        cases = {
            "R": (["R"], None, None), "`WD`": (["WD"], None, None), "read": (["R"], None, None),
            "WL internal": (["WL internal"], None, None), "WL": (["WL"], None, None),
            "WL social_post": (["WL"], "social_post", None), "WL (lane social_post)": (["WL"], "social_post", None),
            "WL: social_post": (["WL"], "social_post", None), "WL webflow:wl": (["WL"], "webflow:wl", None),
            "WL:": ([], None, "unknown-scope"), "spend": (["spend"], None, None),
            "spend (lower-only)": (["spend"], None, None), "R, WD": (["R", "WD"], None, None),
            "R and WD": (["R", "WD"], None, None),
            "": ([], None, "missing"), " - ": ([], None, "missing"), "pending": ([], None, "missing"),
            "admin": ([], None, "unknown-scope"), "R, owner": (["R"], None, "unknown-scope"),
            "full access": ([], None, "unknown-scope"),
        }
        for cell, want in cases.items():
            with self.subTest(cell=cell):
                self.assertEqual(sa.parse_scope(cell), want)

    def test_tool_keys(self):
        cases = {
            "`scripts/analytics.sh` (product analytics read API)": "scripts/analytics.sh",
            "analytics.sh": "scripts/analytics.sh",
            "./scripts/fetch_untrusted.sh": "scripts/fetch_untrusted.sh",
            "data pull: .github/workflows/data-pull-searchconsole.yml": ".github/workflows/data-pull-searchconsole.yml",
            "`mcp__posthog__query`": "mcp__posthog__query",
            "mcp__stripe (all tools)": "mcp__stripe",
            "WebFetch on review sites": "WebFetch",
            "PostHog read API": "",
            "": "",
        }
        for cell, want in cases.items():
            with self.subTest(cell=cell):
                self.assertEqual(sa.tool_key(cell), want)


class DesignAndDenyTest(unittest.TestCase):
    def test_design_scopes_of_every_agent(self):
        spec = json.loads(read("design/spec.json"))
        got = {a["id"]: sa.design_scopes(a["tools"]) for a in spec["agents"]}
        self.assertEqual(got["head_analytics"], {"R"})
        self.assertEqual(got["tracking_ops_specialist"], {"WD"})
        self.assertEqual(got["cmo"], {"R", "WL internal"})
        self.assertEqual(got["content_writer"], {"WD", "WL"})
        self.assertEqual(got["budget_controller"], {"R", "spend"})
        self.assertEqual(got["compliance_policy_reviewer"], {"R", "WL"})
        for aid, scopes in got.items():
            with self.subTest(agent=aid):
                self.assertTrue(scopes, "every agent of the design has at least one scope")
                self.assertLessEqual(scopes, set(sa.SCOPE_NAMES))
        self.assertEqual([a for a, s in got.items() if "spend" in s], ["budget_controller"])

    def test_deny_rules_of_the_template_settings(self):
        tools, mcp, servers = sa.deny_rules(read(sa.SETTINGS_PATH))
        self.assertTrue({"WebFetch", "WebSearch", "Monitor"} <= tools)
        self.assertNotIn("Bash", tools)       # Bash(gh pr *) limits Bash, it does not remove it
        self.assertNotIn("Edit", tools)
        self.assertIn("mcp__stripe", mcp)
        self.assertIn("app-store-connect", servers)
        self.assertTrue(sa._denied("mcp__stripe__create_price", (tools, mcp, servers)))
        self.assertTrue(sa._denied("mcp__stripe", (tools, mcp, servers)))
        self.assertFalse(sa._denied("mcp__stripey__x", (tools, mcp, servers)))
        self.assertFalse(sa._denied("Bash", (tools, mcp, servers)))
        # The settings glob mcp__* (decision M11) is in the file, but the audit does not count a glob as a removal:
        # an MCP tool that only the glob would remove keeps its reach in the audit (fail closed).
        self.assertIn("mcp__*", json.loads(read(sa.SETTINGS_PATH))["permissions"]["deny"])
        self.assertNotIn("*", servers)
        self.assertNotIn("mcp", mcp)
        self.assertFalse(sa._denied("mcp__claude_ai_Meta_Ads__ads_get_ad_entities", (tools, mcp, servers)))

    def test_deny_rule_forms(self):
        text = json.dumps({"permissions": {"deny": ["mcp__a__*", "mcp__b__one", "WebFetch(domain:x.com)", 7, "Read"]}})
        tools, mcp, servers = sa.deny_rules(text)
        self.assertEqual((tools, sorted(mcp), sorted(servers)), ({"Read"}, ["mcp__a", "mcp__b__one"], ["a", "b"]))
        deny = (tools, mcp, servers)
        self.assertTrue(sa._denied("mcp__a__anything", deny))
        self.assertTrue(sa._denied("mcp__b__one", deny))
        self.assertFalse(sa._denied("mcp__b__two", deny))
        self.assertFalse(sa._denied("WebFetch", deny))   # a domain rule does not remove the tool
        with self.assertRaises(ValueError):
            sa.deny_rules('{"permissions": {"deny": "WebFetch"}}')
        with self.assertRaises(ValueError):
            sa.deny_rules("not json")

    def test_constants_are_read_without_running_the_files(self):
        hooks = sa._literals(read(sa.HOOKS_PATH), ("ALLOWED_TOOLS", "MCP_ALLOWED"))
        self.assertIn("Bash", hooks["ALLOWED_TOOLS"])
        self.assertEqual(hooks["MCP_ALLOWED"], ())
        policy = sa._literals(read(sa.BASH_POLICY_PATH), ("DOER_SCRIPTS",))
        from lib import bash_policy, killswitch
        self.assertEqual(policy["DOER_SCRIPTS"], bash_policy.DOER_SCRIPTS)
        roles = sa._literals(read(sa.KILLSWITCH_PATH), ("MAIN_SESSION_ROLES",))
        self.assertEqual(roles["MAIN_SESSION_ROLES"], killswitch.MAIN_SESSION_ROLES)
        self.assertEqual(sa.DEFAULT_MAIN_SESSION_ROLES, killswitch.MAIN_SESSION_ROLES)


if __name__ == "__main__":
    unittest.main()
