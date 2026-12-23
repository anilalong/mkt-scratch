"""Parsing the tools field of every agent into grants (scripts/gen_agents.py).

Every scope is recognised, every grant gets a lane, and a format the generator does not know
fails loudly with the agent id and the item in the message.
"""

import re
import unittest

from tests.generator.support import gen_agents, spec

LANE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*:(r|wd|wl-internal|wl|spend)$")
KEYS = ["tool", "one_of", "scope", "condition", "detail", "notes", "lane", "source"]


def grant(item, agent="content_writer", control=False):
    return gen_agents.parse_tools_item(item, agent, control=control)


class AllAgentsParse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sp = spec()
        cls.grants = gen_agents.all_grants(cls.sp)

    def test_every_agent_has_grants(self):
        self.assertEqual(list(self.grants), [a["id"] for a in self.sp["agents"]])
        for aid, gs in self.grants.items():
            with self.subTest(agent=aid):
                self.assertTrue(gs)

    def test_every_tools_item_yields_grants_with_known_values(self):
        items = 0
        for a in self.sp["agents"]:
            for item in a["tools"]:
                items += 1
                gs = gen_agents.parse_tools_item(item, a["id"], control=a["level"] == "Control")
                with self.subTest(agent=a["id"], item=item):
                    self.assertTrue(gs)
                    for g in gs:
                        self.assertEqual(sorted(g), sorted(KEYS))
                        self.assertIn(g["scope"], gen_agents.SCOPES)
                        self.assertIn(g["condition"], gen_agents.CONDITIONS)
                        self.assertRegex(g["lane"], LANE)
                        self.assertEqual(g["source"], item)
                        self.assertTrue(g["tool"])
        self.assertEqual(items, sum(len(a["tools"]) for a in self.sp["agents"]))

    def test_every_scope_of_the_design_occurs(self):
        seen = set(g["scope"] for gs in self.grants.values() for g in gs)
        self.assertEqual(seen, set(gen_agents.SCOPES))
        conds = set(g["condition"] for gs in self.grants.values() for g in gs)
        self.assertEqual(conds, {"", "L2", "lower-only", "freeze-only", "stop-all-only"})

    def test_lanes_are_unique_per_agent(self):
        for aid, gs in self.grants.items():
            lanes = [g["lane"] for g in gs]
            with self.subTest(agent=aid):
                self.assertEqual(len(lanes), len(set(lanes)))

    def test_least_scope_rules_of_the_design(self):
        """Principle 'Least scope per tool': WL only for named L2 lanes (or a control lane),
        spend only for budget_controller lower-only actions; chief_of_staff holds STOP ALL."""
        controls = set(a["id"] for a in self.sp["agents"] if a["level"] == "Control")
        for aid, gs in self.grants.items():
            for g in gs:
                with self.subTest(agent=aid, lane=g["lane"]):
                    if g["scope"] == "WL":
                        self.assertTrue(g["condition"])
                    if g["scope"] == "spend":
                        self.assertEqual((aid, g["condition"]), ("budget_controller", "lower-only"))
                    if g["condition"] in ("lower-only", "freeze-only"):
                        self.assertIn(aid, controls)
                    if g["condition"] == "stop-all-only":
                        self.assertEqual(aid, "chief_of_staff")

    def test_the_four_examples(self):
        self.assertEqual(
            [(g["tool"], g["scope"], g["condition"], g["lane"]) for g in grant("PostHog (R)", "cmo")],
            [("PostHog", "R", "", "posthog:r")])
        self.assertEqual(
            [(g["tool"], g["scope"], g["condition"], g["lane"]) for g in grant("Notion (WL internal)", "head_pmm")],
            [("Notion", "WL internal", "", "notion:wl-internal")])
        g = grant("Superwall (WD; human publishes)", "pricing_packaging_specialist")
        self.assertEqual([(x["scope"], x["condition"], x["notes"]) for x in g], [("WD", "", "human publishes")])
        g = grant("Reddit (R; WL at L2 from a disclosed brand account)", "community_specialist")
        self.assertEqual([(x["lane"], x["scope"], x["condition"], x["detail"]) for x in g],
                         [("reddit:r", "R", "", ""),
                          ("reddit:wl", "WL", "L2", "from a disclosed brand account")])

    def test_conditions_details_and_notes(self):
        g = grant("Apple Search Ads Advanced (WD; WL at L2: bids within 20% inside a T2-approved cap)")
        self.assertEqual(g[1]["detail"], "bids within 20% inside a T2-approved cap")
        self.assertEqual(g[1]["condition"], "L2")
        g = grant("Customer.io (WD; WL at L2: copy tweaks inside a live flow; PII inside tool only)")
        self.assertEqual([(x["lane"], x["detail"], x["notes"]) for x in g],
                         [("customer-io:wd", "", "PII inside tool only"),
                          ("customer-io:wl", "copy tweaks inside a live flow", "PII inside tool only")])
        g = grant("BigQuery (R, aggregate)", "head_analytics")
        self.assertEqual((g[0]["scope"], g[0]["detail"]), ("R", "aggregate"))
        g = grant("Attio or HubSpot (WL internal CRM records; PII inside tool only)", "b2b_pipeline_specialist")
        self.assertEqual([(x["tool"], x["one_of"], x["scope"], x["detail"]) for x in g],
                         [("Attio", "Attio or HubSpot", "WL internal", "CRM records"),
                          ("HubSpot", "Attio or HubSpot", "WL internal", "CRM records")])
        g = grant("Google Sheets, Notion (WL internal: scorecards, trust levels)", "agent_evaluator", control=True)
        self.assertEqual([x["detail"] for x in g], ["scorecards, trust levels"] * 2)

    def test_control_and_stop_all_lanes(self):
        g = grant("Meta, Google, Apple, TikTok Ads APIs (R; spend: lower caps and pause only)",
                  "budget_controller", control=True)
        self.assertEqual([x["lane"] for x in g], [
            "meta-ads-api:r", "meta-ads-api:spend", "google-ads-api:r", "google-ads-api:spend",
            "apple-ads-api:r", "apple-ads-api:spend", "tiktok-ads-api:r", "tiktok-ads-api:spend"])
        self.assertEqual(set(x["condition"] for x in g if x["scope"] == "spend"), {"lower-only"})
        g = grant("Ramp or Brex (R; spend: lower limit and freeze only)", "budget_controller", control=True)
        self.assertEqual([(x["lane"], x["condition"]) for x in g],
                         [("ramp:r", ""), ("ramp:spend", "lower-only"), ("brex:r", ""), ("brex:spend", "lower-only")])
        g = grant("Publishing tools: CMS, Typefully, AppFollow, Customer.io (WL: unpublish and freeze only)",
                  "compliance_policy_reviewer", control=True)
        self.assertEqual([(x["tool"], x["condition"]) for x in g],
                         [("CMS", "freeze-only"), ("Typefully", "freeze-only"), ("AppFollow", "freeze-only"),
                          ("Customer.io", "freeze-only")])
        g = grant("Automation switches in n8n, Customer.io, OneSignal, ad platform rules (WL: freeze and halt only)",
                  "measurement_integrity_auditor", control=True)
        self.assertEqual([x["lane"] for x in g], ["n8n:wl", "customer-io:wl", "onesignal:wl", "ad-platform-rules:wl"])
        g = grant("n8n (R; STOP ALL cancel lane)", "chief_of_staff")
        self.assertEqual([(x["lane"], x["scope"], x["condition"]) for x in g],
                         [("n8n:r", "R", ""), ("n8n:wl", "WL", "stop-all-only")])

    def test_alternatives_and_slugs(self):
        g = grant("App Store Connect, Adjust or AppsFlyer (R)", "apple_search_ads_specialist")
        self.assertEqual([(x["tool"], x["one_of"], x["lane"]) for x in g],
                         [("App Store Connect", "", "app-store-connect:r"),
                          ("Adjust", "Adjust or AppsFlyer", "adjust:r"),
                          ("AppsFlyer", "Adjust or AppsFlyer", "appsflyer:r")])
        self.assertEqual(gen_agents.slug("PageSpeed Insights"), "pagespeed-insights")
        self.assertEqual(gen_agents.slug("Customer.io"), "customer-io")
        self.assertEqual(gen_agents.lane_name("Notion claims database", "WL internal"), "notion-claims-database:wl-internal")


class UnknownFormatsFailLoudly(unittest.TestCase):
    CASES = [
        ("PostHog", "expected '<tools>"),                                  # no parenthesis
        ("PostHog (R", "expected '<tools>"),
        ("PostHog (R) extra", "expected '<tools>"),
        ("PostHog ((R))", "expected '<tools>"),
        (" PostHog (R)", "expected '<tools>"),
        ("PostHog ()", "expected '<tools>"),
        ("PostHog (X)", "unknown clause"),                                 # unknown scope word
        ("PostHog (RW)", "unknown clause"),
        ("PostHog (R, WD)", "unknown scope clause"),                       # two scopes in one clause
        ("PostHog (WD, aggregate)", "unknown scope clause"),
        ("PostHog (WL)", "WL exists only"),                                # WL without a lane
        ("PostHog (WL at L9)", "unknown scope clause"),
        ("PostHog (spend)", "spend exists only"),
        ("PostHog (spend: raise caps only)", "unknown restriction"),
        ("PostHog (WL: publish only)", "unknown restriction"),
        ("PostHog (R; ask nicely)", "unknown clause"),                     # a note that names no human
        ("PostHog (human reads)", "no scope clause"),                      # notes only
        ("PostHog (R;)", "an empty clause"),
        ("PostHog, (R)", "an empty tool name"),
        ("Tools: PostHog (R)", "is not a tool name"),
        ("PostHog, PostHog (R)", "lane posthog:r"),
    ]

    def test_each_bad_item_raises_with_its_agent(self):
        for item, needle in self.CASES:
            with self.subTest(item=item):
                with self.assertRaises(gen_agents.GenError) as ctx:
                    gen_agents.agent_grants({"id": "content_writer", "level": "Specialist", "tools": [item]})
                self.assertIn("content_writer", str(ctx.exception))
                self.assertIn(needle, str(ctx.exception))

    def test_control_lanes_need_a_control_agent(self):
        for item in ("Meta Ads API (R; spend: lower caps and pause only)", "CMS (WL: unpublish and freeze only)"):
            with self.subTest(item=item):
                with self.assertRaises(gen_agents.GenError) as ctx:
                    grant(item, "head_paid", control=False)
                self.assertIn("not a control agent", str(ctx.exception))
        with self.assertRaises(gen_agents.GenError) as ctx:
            grant("n8n (R; STOP ALL cancel lane)", "cmo")
        self.assertIn("chief_of_staff", str(ctx.exception))

    def test_duplicate_lane_across_items(self):
        with self.assertRaises(gen_agents.GenError) as ctx:
            gen_agents.agent_grants({"id": "cmo", "level": "CMO", "tools": ["PostHog (R)", "PostHog, Mixpanel (R)"]})
        self.assertIn("lane posthog:r", str(ctx.exception))

    def test_tools_must_be_a_list(self):
        for tools in (None, [], "PostHog (R)", [3]):
            with self.subTest(tools=tools):
                with self.assertRaises(gen_agents.GenError):
                    gen_agents.agent_grants({"id": "cmo", "level": "CMO", "tools": tools})

    def test_a_bad_item_in_the_spec_stops_render(self):
        sp = spec()
        sp["agents"][0]["tools"] = ["PostHog (R)", "Slack (post freely)"]
        with self.assertRaises(gen_agents.GenError) as ctx:
            gen_agents.render_scopes(sp, gen_agents.seed_trust(sp))
        self.assertIn("cmo", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
