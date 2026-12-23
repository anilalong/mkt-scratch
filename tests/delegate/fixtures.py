"""Fixture pull requests for the work classes (docs/CONTRACTS.md section 29.4, build package 3.4).

A fixture is the facts scripts/control/classify.py reads: the changed paths, the labels, the head
branch, the cards and the briefs. CLASS has one pull request for each class a delegation row may
name. REFUSALS has, for each refusal rule, the pull requests that the rule alone makes `owner`:
each is a class fixture with one thing changed.
"""

import copy

DATE = "2026-12-28"
BRIEF = "B-2026w53-01"
MAKE = "claude/make/%s/%s" % (DATE, BRIEF)
# A directive (build package 2.6): one file on the branch of a talk routine that names it, with no card.
DIRECTIVE = "directives/%s-1.md" % DATE
TALK = "claude/talk-marketing/%s/1" % DATE


def card(agent, path="cards/%s.md" % BRIEF, **over):
    row = {"path": path, "agent": agent, "status": "done", "valid": True, "tier": "T2", "brief_tier": "T2",
           "instruction_found": False, "untrusted": [], "sources": ["drafts/blog/merge-guide.md"]}
    row.update(over)
    return row


def brief(**over):
    row = {"brief_id": BRIEF, "tier": "T2", "human_only": []}
    row.update(over)
    return row


def pull_request(changes, branch, labels=(), cards=(), briefs=None, recomputed_tier="T2"):
    return {"changes": [tuple(c) for c in changes], "branch": branch, "labels": list(labels),
            "cards": [dict(c) for c in cards], "briefs": [brief()] if briefs is None else briefs,
            "recomputed_tier": recomputed_tier}


CLASS = {
    "plan": pull_request(
        [("A", "plan/2026-w53.md"), ("M", "memory/enable-list.yaml"),
         ("R100", ".claude/agents/content_writer.md", "agents-dormant/content_writer.md"),
         ("A", "briefs/B-2026w53-01.md"), ("A", "briefs/B-2026w53-02.md"), ("M", "briefs/B-2026w52-03.md"),
         ("A", "cards/plan-%s.md" % DATE), ("A", "ledger/audit/%s/s1.tsv" % DATE)],
        "claude/plan/%s/plan" % DATE, labels=["plan"], cards=[card("cmo", "cards/plan-%s.md" % DATE, tier="T2")],
        briefs=[]),
    "brief": pull_request(
        [("A", "briefs/B-2026w53-01.md"), ("A", "briefs/B-2026w53-02.md"), ("A", "cards/make-%s.md" % DATE)],
        "claude/make/%s/foundation-briefs" % DATE,
        cards=[card("chief_of_staff", "cards/make-%s.md" % DATE, sources=["plan/foundation.md"])], briefs=[]),
    "memory": pull_request(
        [("M", "memory/01-product-facts.md"), ("A", "cards/%s.md" % BRIEF)],
        MAKE + "-memory", labels=["memory", "T2"],
        cards=[card("head_pmm", sources=["cards/%s.md" % BRIEF])]),
    "draft": pull_request(
        [("A", "drafts/blog/merge-guide.md"), ("M", "drafts/blog/index.md"), ("A", "cards/%s.md" % BRIEF),
         ("A", "memory/proposals/04-%s.md" % BRIEF), ("A", "ledger/audit/%s/s1.tsv" % DATE)],
        MAKE, labels=["T2", "friday-batch"], cards=[card("positioning_messaging_specialist")]),
    "report": pull_request(
        [("A", "reports/wbr-%s.md" % DATE), ("A", "reports/mbr-2026-12.md"), ("A", "cards/review-%s.md" % DATE)],
        "claude/review/%s/report" % DATE, labels=["report"],
        cards=[card("chief_of_staff", "cards/review-%s.md" % DATE, sources=["memory/18-revenue-ledger.md"])],
        briefs=[]),
    "directive": pull_request([("A", DIRECTIVE)], TALK, labels=["directive"], cards=[], briefs=[]),
    "claim-fact": pull_request(
        [("A", "memory/proposals/05-%s.md" % BRIEF), ("A", "cards/%s.md" % BRIEF)],
        MAKE, cards=[card("positioning_messaging_specialist",
                          sources=["memory/01-product-facts.md", "briefs/%s.md" % BRIEF])]),
}


def variant(name, **change):
    """A copy of a class fixture with one thing changed: `add` appends changes, `drop` removes the
    changes of a path, `labels`/`branch`/`briefs`/`recomputed_tier` replace, `card` updates the first
    card (a fixture without a card has none to update), `cards` replaces them."""
    pr = copy.deepcopy(CLASS[name])
    for path in change.pop("drop", ()):
        pr["changes"] = [c for c in pr["changes"] if c[1] != path]
    pr["changes"] += [tuple(c) for c in change.pop("add", ())]
    if "card" in change:
        update = change.pop("card")
        if pr["cards"]:
            pr["cards"][0].update(update)
    pr.update(change)
    return pr


SECOND_CARD = card("head_analytics", "cards/B-2026w53-02.md")

# rule id -> [(what the fixture shows, the pull request)]. Each gets `owner` with exactly this rule.
REFUSALS = {
    "branch": [
        ("an owner branch", variant("draft", branch="owner/drafts")),
        ("the Day 0 intake branch", variant("draft", branch="claude/intake/%s" % DATE)),
        ("a rerun branch", variant("draft", branch="claude/rerun/%s/%s" % (DATE, BRIEF))),
        ("the T0 branch", variant("draft", branch="claude/t0/%s" % DATE)),
        ("a lock branch", variant("draft", branch="claude/make/%s/lock" % DATE)),
        ("a one-brief lock branch", variant("draft", branch=MAKE + "-lock")),
        ("a branch without a date", variant("draft", branch="claude/make/%s" % BRIEF)),
        ("a routine no class belongs to", variant("draft", branch="claude/deploy/%s/%s" % (DATE, BRIEF))),
        ("a memory branch of the smoke run", variant("memory", branch="claude/smoke/%s/run-memory" % DATE)),
        ("another prefix", variant("draft", branch="eng/make/%s/%s" % (DATE, BRIEF))),
        ("no branch", variant("draft", branch="")),
    ],
    "owner-path": [
        ("the mandate", variant("draft", add=[("M", "policy/mandate.yaml")])),
        ("a workflow", variant("plan", add=[("A", ".github/workflows/delegate.yml")])),
        ("a script", variant("draft", add=[("M", "scripts/control/classify.py")])),
        ("an agent instruction file in a doer folder", variant("draft", add=[("A", "drafts/CLAUDE.md")])),
        ("an agent file that is edited", variant("plan", add=[("M", ".claude/agents/cmo.md")])),
        ("the intake", variant("plan", add=[("M", "memory/00-intake.md")])),
        ("the memory index", variant("memory", add=[("M", "memory/INDEX.md")])),
        ("an odd file name", variant("draft", add=[("A", "drafts/a\u202eb.md")])),
        ("another file in the directives folder", variant("draft", add=[("A", "directives/README.md")])),
        ("a directive with a number above 99", variant("draft", add=[("A", "directives/%s-100.md" % DATE)])),
        ("another file in the asks folder", variant("draft", add=[("A", "asks/README.md")])),
        ("a folder no class knows", variant("draft", add=[("A", "notes/todo.md")])),
    ],
    "action": [
        ("a prepared action", variant("draft", add=[("A", "actions/%s.json" % BRIEF)])),
    ],
    "untrusted": [
        ("a fetched file in the pull request", variant("draft", add=[("A", "inputs/untrusted/%s/3f2a.txt" % DATE)])),
        ("a flag file", variant("draft", add=[("A", "inputs/untrusted/%s/3f2a.txt.flag" % DATE)])),
        ("a card that cites a fetched file on main",
         variant("draft", card={"untrusted": ["inputs/untrusted/2026-12-21/9c1d.txt"]})),
        ("a card that found an instruction", variant("draft", card={"instruction_found": True})),
        ("a report whose card cites a snapshot",
         variant("report", card={"untrusted": ["inputs/untrusted/%s/payments.json" % DATE]})),
    ],
    "ask": [
        ("an ask in a plan", variant("plan", add=[("A", "asks/A-2026w53-01.md")])),
        ("an ask with a draft", variant("draft", add=[("A", "asks/A-2026w53-01.md")])),
    ],
    "eng-request": [
        ("a request to engineering", variant("draft", add=[("A", "drafts/eng-requests/%s.md" % BRIEF)])),
    ],
    "rerun": [
        ("rerun output on a Make branch", variant("draft", add=[("A", "drafts/rerun/%s/r1/guide.md" % BRIEF)])),
    ],
    "failed-run": [
        ("the Stop hook's sentinel", variant("draft", add=[("A", "cards/%s.failed" % BRIEF)])),
    ],
    "removal": [
        ("a deleted draft", variant("draft", add=[("D", "drafts/blog/old.md")])),
        ("a renamed draft", variant("draft", add=[("R100", "drafts/blog/new.md", "drafts/blog/old.md")])),
        ("a deleted brief", variant("plan", add=[("D", "briefs/B-2026w51-01.md")])),
        ("a type change", variant("draft", add=[("T", "drafts/blog/link.md")])),
        ("a copy", variant("draft", add=[("C100", "drafts/blog/copy.md", "drafts/blog/index.md")])),
    ],
    "rewrite": [
        ("a changed business review", variant("report", drop=["reports/mbr-2026-12.md"],
                                              add=[("M", "reports/mbr-2026-12.md")])),
        ("a changed claim proposal", variant("claim-fact", drop=["memory/proposals/05-%s.md" % BRIEF],
                                             add=[("M", "memory/proposals/05-%s.md" % BRIEF)])),
    ],
    "unknown-path": [
        ("a claim proposal under another name", variant("draft", add=[("A", "memory/proposals/05-notes.md")])),
        ("a file in cards that is no card", variant("draft", add=[("A", "cards/notes.txt")])),
    ],
    "t3": [
        ("the T3 label", variant("draft", labels=["T3"])),
        ("T2 and T3 labels", variant("draft", labels=["T2", "T3"])),
        ("a T3 card", variant("draft", card={"tier": "T3"})),
        ("a card whose brief is T3", variant("draft", card={"brief_tier": "T3"})),
        ("a T3 brief", variant("draft", briefs=[brief(tier="T3")])),
        ("a changed T3 brief in a plan", variant("plan", briefs=[brief(), brief(brief_id="B-2026w53-02", tier="T3")])),
        ("a recomputed tier of T3", variant("draft", recomputed_tier="T3")),
    ],
    "human-only": [
        ("a brief that contacts a named person", variant("draft", briefs=[brief(human_only=["named-person"])])),
        ("a brief with an always-T3 reason at T2", variant("draft", briefs=[brief(human_only=["always-t3"])])),
        ("a planned brief that contacts a named person",
         variant("plan", briefs=[brief(), brief(brief_id="B-2026w53-02", human_only=["named-person"])])),
    ],
    "label": [
        ("promotion", variant("draft", labels=["T2", "promotion"])),
        ("gate", variant("draft", labels=["gate"])),
        ("overturned", variant("draft", labels=["T2", "overturned"])),
        ("stale", variant("draft", labels=["stale"])),
        ("page", variant("draft", labels=["page"])),
        ("integrity", variant("draft", labels=["integrity"])),
        ("duplicate", variant("draft", labels=["duplicate"])),
        ("a label this code does not know", variant("plan", labels=["plan", "urgent"])),
        ("a class label in another letter case", variant("plan", labels=["plan", "Memory"])),
    ],
    "no-card": [
        ("a plan written before package 3.2, which has no card",
         variant("plan", drop=["cards/plan-%s.md" % DATE], cards=[])),
        ("a draft with no card", variant("draft", drop=["cards/%s.md" % BRIEF], cards=[])),
    ],
    "card-invalid": [
        ("a card that does not validate", variant("draft", card={"valid": False})),
    ],
    "card-status": [
        ("a failed run", variant("draft", card={"status": "failed"})),
        ("a run with no brief", variant("draft", card={"status": "no-brief"})),
        ("a duplicate run", variant("draft", card={"status": "duplicate"})),
        ("a card with no status", variant("draft", card={"status": None})),
    ],
    "card-agent": [
        ("two cards by two agents", variant("draft", add=[("A", "cards/B-2026w53-02.md")],
                                            cards=[CLASS["draft"]["cards"][0], SECOND_CARD])),
        ("a card that names no agent", variant("draft", card={"agent": ""})),
    ],
    "no-department": [
        ("a control agent", variant("draft", card={"agent": "budget_controller"})),
        ("an agent the spec does not have", variant("draft", card={"agent": "growth_hacker"})),
    ],
    "shape": [
        ("drafts and briefs together", variant("draft", add=[("A", "briefs/B-2026w53-09.md")])),
        ("a draft with a memory section", variant("draft", add=[("M", "memory/01-product-facts.md")])),
        ("a claim proposal that rides with a draft",
         variant("draft", add=[("A", "memory/proposals/05-%s.md" % BRIEF)])),
        ("plan paths on a Make branch", variant("plan", branch=MAKE, labels=[],
                                                drop=[".claude/agents/content_writer.md"])),
        ("a plan without its label", variant("plan", labels=[])),
        ("a draft with the plan label", variant("draft", labels=["plan"])),
        ("a draft on a plan branch", variant("draft", branch="claude/plan/%s" % DATE, labels=["plan"])),
        ("a draft on a review branch", variant("draft", branch="claude/review/%s/report" % DATE, labels=["report"])),
        ("a business review without its label", variant("report", labels=[])),
        ("a business review on a Make branch", variant("report", branch=MAKE)),
        ("a memory change without its label", variant("memory", labels=["T2"])),
        ("a memory change on the item branch", variant("memory", branch=MAKE)),
        ("two memory sections", variant("memory", add=[("M", "memory/02-positioning-canvas.md")])),
        ("a memory change with two cards", variant("memory", add=[("A", "cards/B-2026w53-02.md")],
                                                   cards=[card("head_pmm"), card("head_pmm", "cards/B-2026w53-02.md")])),
        ("a draft on a memory branch", variant("draft", branch=MAKE + "-memory")),
        ("briefs on a Sense branch", variant("brief", branch="claude/sense/%s/report" % DATE)),
        ("a claim proposal on a Sense branch", variant("claim-fact", branch="claude/sense/%s/report" % DATE)),
        ("a claim whose card cites a web page",
         variant("claim-fact", card={"sources": ["memory/01-product-facts.md", "https://example.com/pricing"]})),
        ("a claim that does not rest on the product facts",
         variant("claim-fact", card={"sources": ["drafts/blog/merge-guide.md"]})),
        ("a claim whose card names no source", variant("claim-fact", card={"sources": []})),
        ("two claim proposals", variant("claim-fact", add=[("A", "memory/proposals/05-B-2026w53-02.md")])),
        ("a card and nothing else", variant("draft", drop=["drafts/blog/merge-guide.md", "drafts/blog/index.md",
                                                           "memory/proposals/04-%s.md" % BRIEF])),
        ("a plan file with the Foundation briefs", variant("brief", add=[("A", "plan/2026-w53.md")])),
    ],
}

# The refusals of a directive (build package 2.6). A talk writes no card, so the card rules do not apply
# to it: a card on a talk branch is one more thing that is not the class.
REFUSALS_WITH_DIRECTIVES = {
    "rewrite": [("a changed directive", variant("directive", drop=[DIRECTIVE], add=[("M", DIRECTIVE)]))],
    "branch": [
        ("a talk routine the pack does not have", variant("directive", branch="claude/talk/%s/1" % DATE)),
    ],
    "shape": [
        ("a directive on a Make branch",
         variant("directive", branch=MAKE, cards=[card("positioning_messaging_specialist")],
                 add=[("A", "cards/%s.md" % BRIEF)])),
        ("a directive without its label", variant("directive", labels=[])),
        ("a directive with a draft", variant("directive", add=[("A", "drafts/note.md")])),
        ("a directive with a card", variant("directive", add=[("A", "cards/make-%s.md" % DATE)],
                                            cards=[card("cmo", "cards/make-%s.md" % DATE)])),
        ("a directive the branch does not name",
         variant("directive", branch="claude/talk-marketing/%s/2" % DATE)),
        ("two directives", variant("directive", add=[("A", "directives/%s-2.md" % DATE)])),
        ("only an audit line on a talk branch",
         variant("directive", drop=[DIRECTIVE], add=[("A", "ledger/audit/%s/s1.tsv" % DATE)])),
    ],
}
