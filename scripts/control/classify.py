#!/usr/bin/env python3
"""Work classes: the one class of a pull request (docs/CONTRACTS.md section 29.4).

classify() gives an agent pull request one class from its paths, its labels, its branch and its
card: `plan`, `brief`, `memory`, `draft`, `report`, `directive`, `claim-fact`, or `owner`. The first
seven are the classes a delegation row of the mandate may name (lib.mandate.CLASSES). `owner` means
that only the owner approves the pull request, whatever the mandate says.

The function is pure: it reads no file, no git object and nothing from the network, and the same
facts always give the same class. precheck.py collects the facts and writes the answer into
precheck.json as `work_class`. Nothing acts on the class yet: the `delegate` job is package 3.5.

It fails closed. Anything it does not know is `owner`, in two steps:

1. Refusals. Each one that applies is listed, and one is enough for `owner`:

   branch         the head branch is not an item branch of a routine a class belongs to
   owner-path     a path is owner-only (lib.paths says `owner`: policy/, .github/, scripts/, an agent
                  file, an agent instruction file, an odd file name, ...) or is the intake
   action         a path under actions/: a prepared action is the owner's until the class `action` exists
   untrusted      a path under inputs/untrusted/, a card that cites one, or a card with
                  instruction_found yes
   ask            an ask to the owner (asks/): the owner reads it by merging it
   eng-request    a request to engineering (drafts/eng-requests/): the merge sends it out
   rerun          a blind rerun (drafts/rerun/)
   failed-run     a cards/*.failed sentinel of the Stop hook
   removal        a file is deleted, renamed, copied or changes its type (a wake or a pause in a plan
                  pull request is the one rename a class holds)
   rewrite        a business review, a directive or a claim proposal is changed: each is a new file
   unknown-path   a doer-writable path that no class holds
   t3             a T3 label, or T3 on a card, on its brief or as the recomputed tier
   human-only     the brief's tier names a human-only router signal: price, legal, payment, list
                  export, or contact with a named person
   label          a label of the owner or of the controls (gate, promotion, overturned, stale, page,
                  integrity, duplicate), or a label this code does not know
   no-card        the pull request changes no result card
   card-invalid   a changed card does not validate
   card-status    a changed card's status is not `done`
   card-agent     the changed cards do not name one agent
   no-department  the card's agent belongs to no department (a control agent, an unknown id)

2. The shape. The paths, the branch and the labels together must be exactly one class (below);
   otherwise the refusal `shape` applies: two classes in one pull request, the paths of a class on
   the branch of another, a class label on another class, a missing class label.

   plan        claude/plan/<date>/plan (the Plan routine) or claude/plan/<date>/owner (the owner's own
               session; claude/plan/<date> before package 3.2), label `plan`: plan/,
               memory/enable-list.yaml, wakes and pauses, briefs/
   brief       claude/make/<date>/<name>: briefs/ only
   memory      claude/<make|sense|retro>/<date>/<name>-memory, label `memory`: one memory section, one card
   draft       claude/<make|sense|retro|smoke>/<date>/<name>: drafts/, and memory/proposals/ but for section 5
   report      claude/review/<date>/<name>, label `report`: business reviews only
   directive   claude/talk*/<date>/<name>, label `directive`: directives/<date>-<n>.md, added
   claim-fact  claude/make/<date>/<name>: one new memory/proposals/05-<brief_id>.md, and the card's
               sources are files of the repository with memory/01-product-facts.md among them

   Result cards (cards/<id>.md) and audit lines (ledger/audit/) ride in every class.

CLI, for a drill or a port: the facts as one JSON object, the answer as one JSON line.

    classify.py FACTS.json      {"changes": [["A", "drafts/a.md"], ...], "labels": [...], "branch": "...",
                                 "cards": [...], "briefs": [...], "recomputed_tier": "T2"}
    classify.py -               the same object on standard input

Exit 0 with an answer, 2 when the facts cannot be read.

Standard library only. Output names rule ids, class names and agent ids, never file content.
"""

import json
import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lib import mandate, paths  # noqa: E402
from lib import pack as _pack  # noqa: E402

__all__ = ["OWNER", "CLASSES", "RULES", "CLASS_LABELS", "NEUTRAL_LABELS", "OWNER_LABELS", "HUMAN_ONLY_PHRASES",
           "FACTS_SECTION", "CLAIM_PROPOSAL_RE", "DIRECTIVE_RE", "human_only_signals", "branch_kind", "owner",
           "classify", "main"]

OWNER = "owner"
# The classes of a pull request: the seven a delegation row may name, and `owner`.
CLASSES = mandate.CLASSES + (OWNER,)

RULES = {
    "branch": "the head branch is not an item branch of a routine a class belongs to",
    "owner-path": "a path is owner-only, or is the intake",
    "action": "a prepared action (actions/) is the owner's to approve",
    "untrusted": "third-party text: a path under inputs/untrusted/, a card that cites one, or instruction_found yes",
    "ask": "an ask to the owner rides in the pull request",
    "eng-request": "a request to engineering rides in the pull request",
    "rerun": "a blind rerun",
    "failed-run": "a cards/*.failed sentinel of the Stop hook",
    "removal": "a file is deleted, renamed, copied or changes its type",
    "rewrite": "a business review, a directive or a claim proposal is changed; each is a new file",
    "unknown-path": "a doer-writable path that no class holds",
    "t3": "T3: a label, a card, a brief or the recomputed tier",
    "human-only": "the brief names a human-only router signal (price, legal, payment, list export, named person)",
    "label": "a label of the owner or the controls, or an unknown label",
    "no-card": "the pull request changes no result card",
    "card-invalid": "a changed card does not validate",
    "card-status": "a changed card's status is not done",
    "card-agent": "the changed cards do not name one agent",
    "no-department": "the card's agent belongs to no department",
    "shape": "the paths, the branch and the labels are not exactly one class",
    "not-evaluated": "the rules of the precheck did not run on this pull request",
}

# The label a class needs. A class without one (brief, draft, claim-fact) carries none of these.
CLASS_LABELS = {"plan": "plan", "memory": "memory", "report": "report", "directive": "directive"}
# Labels that say nothing about the class (docs/CONTRACTS.md section 11). T3 is the rule `t3`.
NEUTRAL_LABELS = ("T2", "friday-batch")
OWNER_LABELS = ("gate", "promotion", "overturned", "stale", "page", "integrity", "duplicate")
T3 = "T3"

# The router's reasons of the human-only kind (scripts/route.py REASON_ALWAYS_T3 and
# REASON_NAMED_PERSON), as the words a brief's `## hitl_tier` section holds. Compared without case
# and with every run of other characters read as one space.
HUMAN_ONLY_PHRASES = {"always-t3": "always t3", "named-person": "named person"}

# The memory section a claim of fact rests on (memory/INDEX.md section 1), and the proposal file of a
# new claim: memory/proposals/05-<brief_id>.md (section 5 is the Approved Claims Sheet).
FACTS_SECTION = "memory/01-product-facts.md"
CLAIM_PROPOSAL_RE = re.compile(r"^memory/proposals/05-B-\d{4}w\d{2}-\d{2}\.md\Z")
# A directive (docs/CONTRACTS.md section 27.4): directives/<YYYY-MM-DD>-<n>.md, written in a talk
# session, on the branch claude/<talk routine>/<date>/<n>, with no result card.
DIRECTIVE_RE = paths.DIRECTIVE_FILE_RE

_CARD_RE = re.compile(r"^cards/[^/]+\.md\Z")
_FAILED_RE = re.compile(r"^cards/[^/]+\.failed\Z", re.I)
_DATE = r"\d{4}-\d{2}-\d{2}"
_NAME = r"[A-Za-z0-9][A-Za-z0-9._-]*"
_URL = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_WORDS = re.compile(r"[^a-z0-9]+")
# routine -> the classes whose pull requests come from its item branches.
_ROUTINE_CLASSES = {
    "make": ("brief", "draft", "claim-fact"),
    "sense": ("draft",),
    "retro": ("draft",),
    "smoke": ("draft",),
}
_MEMORY_ROUTINES = ("make", "sense", "retro")
_MEMORY_SUFFIX = "-memory"
# Kinds of path that are only ever added.
_NEW_ONLY = ("report", "directive", "claim")


def human_only_signals(text):
    """The human-only router signals a brief's `## hitl_tier` text names, as keys of HUMAN_ONLY_PHRASES."""
    flat = " %s " % _WORDS.sub(" ", str(text or "").lower()).strip()
    return [key for key, phrase in sorted(HUMAN_ONLY_PHRASES.items()) if " %s " % phrase in flat]


def branch_kind(branch, pack=None):
    """(kind, routine) of a head branch: `plan`, `item`, `memory`, `review`, `talk`, or None for every
    other name (an owner branch, intake, rerun, t0, a lock, a name with another form)."""
    prefix = re.escape((pack or _pack.active()).branch_prefix)
    ref = str(branch or "")
    if re.match(r"^%splan/%s\Z" % (prefix, _DATE), ref):
        return "plan", "plan"               # the plan branch of a session before package 3.2
    m = re.match(r"^%s([a-z][a-z0-9-]*)/%s/(%s)\Z" % (prefix, _DATE, _NAME), ref)
    if not m:
        return None, None
    routine, name = m.group(1), m.group(2)
    if name == "lock" or name.endswith("-lock"):
        return None, None
    if routine == "plan":
        # The two plan branches of docs/CONTRACTS.md section 29.5; a duplicate run's branch is none.
        return ("plan", "plan") if name in paths.PLAN_BRANCH_LEAVES else (None, None)
    if routine == "review":
        return "review", routine
    if routine == "talk" or routine.startswith("talk-"):
        return ("talk", routine) if paths.talk_branch(ref) else (None, None)
    if routine not in _ROUTINE_CLASSES:
        return None, None
    if name.endswith(_MEMORY_SUFFIX):
        return ("memory", routine) if routine in _MEMORY_ROUTINES else (None, None)
    return "item", routine


def owner(rule="not-evaluated"):
    """The answer for a pull request the rules did not read: class `owner`."""
    return {"class": OWNER, "shape": "", "refusals": [rule], "agent": "", "department": ""}


def _change(c):
    """(status letter, path, old path, pure rename) of a checks.common.Change or of a tuple
    (status, path[, old_path])."""
    if isinstance(c, (tuple, list)):
        status, path = str(c[0]), c[1]
        old = c[2] if len(c) > 2 else None
        score = status[1:]
        return status[:1], path, old, status[:1] == "R" and score in ("", "100")
    return c.status, c.path, c.old_path, bool(c.is_pure_rename)


def _kind(path, path_class):
    """The kind of one doer-writable path, or a refusal rule id (the second value)."""
    cls = path_class(path)
    if cls in ("owner", "intake"):
        return None, "owner-path"
    if cls == "ask":
        return None, "ask"
    if path.startswith("inputs/untrusted/"):
        return None, "untrusted"
    if path.startswith("actions/"):
        return None, "action"
    if path.startswith("drafts/eng-requests/"):
        return None, "eng-request"
    if path.startswith("drafts/rerun/"):
        return None, "rerun"
    if _FAILED_RE.match(path):
        return None, "failed-run"
    if _CARD_RE.match(path) or path.startswith("ledger/audit/"):
        return "rides", None
    if cls == "plan":
        return "plan", None
    if cls == "memory":
        return "memory", None
    if cls == "report":
        return "report", None
    if DIRECTIVE_RE.match(path):
        return "directive", None
    if CLAIM_PROPOSAL_RE.match(path):
        return "claim", None
    if path.startswith("memory/proposals/"):
        # A proposal for section 5 under any other name is a claim that the class cannot read.
        return (None, "unknown-path") if path.startswith("memory/proposals/05") else ("proposal", None)
    if path.startswith("drafts/"):
        return "draft", None
    if path.startswith("briefs/"):
        return "brief", None
    return None, "unknown-path"


def _repository_file(source):
    s = str(source or "").strip()
    return bool(s) and not _URL.match(s) and not s.startswith(("/", "~", "..")) and "\\" not in s


def _shape(kinds, counts, kind, routine, class_labels, cards):
    """The one class the paths, the branch and the labels make, or "" when they make none."""
    def labelled(cls):
        want = CLASS_LABELS.get(cls)
        return class_labels == ([want] if want else [])

    if not kinds:
        return ""
    if kind == "plan":
        return "plan" if kinds <= {"plan", "brief"} and labelled("plan") else ""
    if kind == "review":
        return "report" if kinds == {"report"} and labelled("report") else ""
    if kind == "talk":
        # One directive, the one the branch names, and no card: a talk writes nothing else.
        return "directive" if kinds == {"directive"} and counts["directive"] == 1 and not cards \
            and labelled("directive") else ""
    if kind == "memory":
        ok = kinds == {"memory"} and counts["memory"] == 1 and len(cards) == 1 and labelled("memory")
        return "memory" if ok else ""
    if kind != "item":
        return ""
    allowed = _ROUTINE_CLASSES[routine]
    if kinds == {"brief"}:
        cls = "brief"
    elif kinds == {"claim"}:
        cls = "claim-fact"
        sources = [s for c in cards for s in (c.get("sources") or [])]
        if counts["claim"] != 1 or not sources or FACTS_SECTION not in sources \
                or not all(_repository_file(s) for s in sources):
            return ""
    elif kinds <= {"draft", "proposal"}:
        cls = "draft"
    else:
        return ""
    return cls if cls in allowed and labelled(cls) else ""


def classify(changes, labels, branch, cards, briefs=(), recomputed_tier=None, department_of=None,
             path_class=None, pack=None):
    """The class of one agent pull request.

    changes   the changed files: checks.common.Change objects or (status, path[, old_path]) tuples,
              as `git diff --name-status -M100%` gives them
    labels    the label names of the pull request
    branch    the head branch
    cards     one dict for each changed result card (cards/<id>.md, not deleted):
              {"path", "agent", "status", "valid" (bool), "tier" (the card's), "brief_tier",
               "instruction_found" (bool), "untrusted" (the inputs/untrusted/ files it cites),
               "sources" (its front matter sources, a list)}
    briefs    one dict for each brief a card names or the pull request changes:
              {"brief_id", "tier", "human_only" (the result of human_only_signals)}
    recomputed_tier  the tier the router gives from the briefs and the cards, or None
    department_of    agent id -> department id or None (default: design/spec.json of this checkout)
    path_class       path -> class (default: lib.paths.classify)

    Returns {"class", "shape", "refusals", "agent", "department"}: `class` is one of CLASSES, `shape`
    the class the paths, branch and labels make ("" for none), `refusals` the rule ids that make it
    `owner` (RULES; empty exactly when class is not `owner`), `agent` the one agent of the cards and
    `department` its department ("" when unknown)."""
    pk = pack or _pack.active()
    if path_class is None:
        def path_class(p):
            return paths.classify(p, pk)
    if department_of is None:
        from lib import spec
        root = _pack.repo_root()

        def department_of(agent):
            try:
                return spec.department_of(agent, root)
            except (OSError, KeyError, TypeError, ValueError):
                return None

    refusals = []

    def refuse(rule):
        if rule not in refusals:
            refusals.append(rule)

    labels = [str(x) for x in (labels or [])]
    cards = [c for c in (cards or []) if isinstance(c, dict)]
    briefs = [b for b in (briefs or []) if isinstance(b, dict)]
    kind, routine = branch_kind(branch, pk)

    # The paths.
    kinds, counts = set(), {"memory": 0, "claim": 0, "directive": 0}
    directive_paths = []
    for c in changes or []:
        status, path, old, pure = _change(c)
        rename = None
        if status == "R" and pure and kind == "plan":
            rename = paths.agent_rename_id(old, path, pk)
        if rename is not None:
            kinds.add("plan")       # a wake or a pause; protected-paths checks the id and the content
            continue
        for p in [x for x in (old, path) if x]:
            k, rule = _kind(p, path_class)
            if rule:
                refuse(rule)
            elif k != "rides":
                kinds.add(k)
                if k in counts:
                    counts[k] += 1
                if k == "directive":
                    directive_paths.append(p)
        if status not in ("A", "M"):
            refuse("removal")
        elif status == "M" and _kind(path, path_class)[0] in _NEW_ONLY:
            refuse("rewrite")

    # The labels.
    class_labels = sorted(set(x for x in labels if x in CLASS_LABELS.values()))
    for x in labels:
        if x == T3:
            refuse("t3")
        elif x in OWNER_LABELS or (x not in NEUTRAL_LABELS and x not in CLASS_LABELS.values()):
            refuse("label")

    # The cards and the briefs. A talk writes no card: the agent of a directive is the head the owner
    # spoke to, the main role of the branch's talk routine.
    agent = ""
    if kind == "talk":
        agent = pk.talk_routines.get(routine, "")
        if not agent:
            refuse("branch")
    elif not cards:
        refuse("no-card")
    else:
        agents = sorted(set(str(c.get("agent") or "") for c in cards))
        if len(agents) == 1 and agents[0]:
            agent = agents[0]
        else:
            refuse("card-agent")
    for c in cards:
        if not c.get("valid"):
            refuse("card-invalid")
        if c.get("status") != "done":
            refuse("card-status")
        if c.get("instruction_found") or c.get("untrusted"):
            refuse("untrusted")
        if T3 in (c.get("tier"), c.get("brief_tier")):
            refuse("t3")
    for b in briefs:
        if b.get("tier") == T3:
            refuse("t3")
        if b.get("human_only"):
            refuse("human-only")
    if recomputed_tier == T3:
        refuse("t3")
    department = ""
    if agent:
        department = department_of(agent) or ""
        if not department:
            refuse("no-department")

    shape = ""
    if kind is None:
        refuse("branch")
    else:
        shape = _shape(kinds, counts, kind, routine, class_labels, cards)
        if shape == "directive":
            # The branch names its directive: claude/<talk routine>/<date>/<n> holds directives/<date>-<n>.md.
            _routine, date, n = paths.talk_branch(branch)
            if directive_paths != ["directives/%s-%d.md" % (date, n)]:
                shape = ""
        if shape not in mandate.CLASSES:    # "" for no class; any other name would be a bug, and is owner too
            shape = ""
            refuse("shape")
    order = [r for r in RULES if r in refusals]
    return {"class": OWNER if order else shape, "shape": shape, "refusals": order, "agent": agent,
            "department": department}


def main(argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    if len(args) != 1 or args[0] in ("-h", "--help"):
        sys.stderr.write("usage: classify.py FACTS.json | -\n")
        return 2
    try:
        if args[0] == "-":
            facts = json.load(sys.stdin)
        else:
            with open(args[0], encoding="utf-8") as f:
                facts = json.load(f)
        if not isinstance(facts, dict):
            raise ValueError("not an object")
        changes = [tuple(c) for c in facts.get("changes") or []]
        if any(len(c) not in (2, 3) or not all(isinstance(x, str) for x in c) for c in changes):
            raise ValueError("a change is [status, path] or [status, path, old path]")
    except (OSError, ValueError, TypeError) as e:
        sys.stderr.write("classify: the facts cannot be read (%s)\n" % e.__class__.__name__)
        return 2
    answer = classify(changes, facts.get("labels"), facts.get("branch"), facts.get("cards"), facts.get("briefs"),
                      facts.get("recomputed_tier"))
    print(json.dumps(answer, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
