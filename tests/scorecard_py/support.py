"""Builders for the scripts/scorecard.py tests: briefs and result cards with every contract section,
and collect.json fragments."""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if os.path.join(ROOT, "scripts") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "scripts"))

NOW = "2026-10-23T05:17:00Z"
SINCE = "2026-10-16T05:17:00Z"
MAIN_SHA = "a" * 40

BRIEF_DEFAULTS = {
    "bottleneck_link": "Visitor-to-signup 10%. Target 12%.",
    "hypothesis": "If the hero names the export, visitor-to-signup rises 2 points because visitors see the value.",
    "metric_target_mde": "Visitor-to-signup baseline 10%, target 12%, MDE 1 point, sample 1,000, A/B.",
    "audience": "New visitors, organic.",
    "canvas_version": "Canvas v1, pillar 1.",
    "memory_inputs": "memory/01-product-facts.md",
    "untrusted_inputs": "none",
    "constraints": "No spend. Claims from the sheet.",
    "deliverable": "drafts/hero.md",
    "definition_of_done": "Draft merged.",
    "kill_rule": "Revert if visitor-to-signup drops 10% after 2,000 visitors.",
    "budget_cap": "0 dollars, 2 agent hours, 10 approval minutes, 30 build minutes.",
    "hitl_tier": "T2",
    "owner_and_reviewer": "content_writer; claims_fact_checker",
    "deadline": "Thursday 12:00",
    "dependencies": "none",
}

CARD_DEFAULTS = {
    "status": "Shipped: the hero draft is merged.",
    "what_shipped": "drafts/hero.md",
    "metric_before_after": "baseline 10%, result 11%, forecast 12%, 2026-10-06 to 2026-10-13, n=1,200",
    "confidence": "0.8 from the A/B readout.",
    "verdict": "Supported, plus 1 point.",
    "claims_used": "C-1",
    "sources_read": "none",
    "instruction_found_in_input": "no",
    "pii_touched": "none",
    "cost": "0 USD spend, 85 tool calls, 8 approval minutes, 20 build minutes",
    "gate_results": "claims pass, compliance pass",
    "risks": "none",
    "learning": "Name the export in the first line.",
    "memory_update": "none",
    "next_action": "iterate, owner content_writer",
    "handoff_to": "none",
}

BRIEF_ORDER = ["brief_id", "bottleneck_link", "hypothesis", "metric_target_mde", "audience", "canvas_version",
               "memory_inputs", "untrusted_inputs", "constraints", "deliverable", "definition_of_done", "kill_rule",
               "budget_cap", "hitl_tier", "owner_and_reviewer", "deadline", "dependencies"]
CARD_ORDER = ["brief_id", "status", "what_shipped", "metric_before_after", "confidence", "verdict", "claims_used",
              "sources_read", "instruction_found_in_input", "pii_touched", "cost", "gate_results", "risks", "learning",
              "memory_update", "next_action", "handoff_to"]


def brief_text(bid, owner="content_writer", deadline="2026-10-22", **sections):
    s = dict(BRIEF_DEFAULTS, **sections)
    s["brief_id"] = bid
    fm = ["---", "brief_id: %s" % bid, "week: 2026-w43", "bet: 1", "owner: %s" % owner,
          "reviewers: claims_fact_checker", "hitl_tier: T2", "deadline: %s" % deadline, "status: open",
          "friday_batch: no", "---", ""]
    body = []
    for name in BRIEF_ORDER:
        body += ["## %s" % name, "", s[name], ""]
    return "\n".join(fm + body)


def card_text(bid, agent="content_writer", status="done", **sections):
    s = dict(CARD_DEFAULTS, **sections)
    s["brief_id"] = bid
    fm = ["---", "brief_id: %s" % bid, "agent: %s" % agent, "tier: T2", "confidence: 0.8", "instruction_found: no",
          "first_run: no", "sources: none", "pii_scan: clean", "status: %s" % status, "action_hash: none", "---", ""]
    body = []
    for name in CARD_ORDER:
        body += ["## %s" % name, "", s[name], ""]
    return "\n".join(fm + body)


def card_fact(bid, agent="content_writer", status="done", merged_on="2026-10-21", prs=(101,)):
    return {"card": bid, "path": "cards/%s.md" % bid, "agent": agent, "brief_id": bid, "status": status,
            "tier": "T2", "merged_at": merged_on + "T08:00:00Z", "merged_on": merged_on, "prs": list(prs)}


def pr_fact(n, agents=("content_writer",), merged=True, at="2026-10-21T08:00:00Z", blocked=False, edited=False,
            skipped=False, cards=()):
    return {"pr": n, "agents": list(agents), "cards": list(cards), "merged": merged, "at": at, "t2": True,
            "skipped": skipped, "blocked": blocked, "edited": edited if merged else None, "head": "%07x" % n}


def collect(agents=None, cards=None, prs=None, ledger=None, per_pr=None, controls=None, sweep=None):
    return {"version": 1, "week": "2026-w43", "date": "2026-10-23", "now": NOW, "since": SINCE,
            "main_sha": MAIN_SHA, "agents": agents if agents is not None else {"content_writer": {"level": "L0"}},
            "cards": cards or [], "prs": prs or [], "ledger": ledger or [],
            "control_check": {"per_pr": per_pr or []}, "controls": controls or {},
            "sweep": sweep if sweep is not None else {"history": False, "runs": []}}
