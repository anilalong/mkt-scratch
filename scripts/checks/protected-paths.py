#!/usr/bin/env python3
"""protected-paths: a claude/ pull request touches only the paths its branch may change.

Rules (docs/CONTRACTS.md section 3, path classes from scripts/lib/paths.py):

- bad-path-name  a changed path has a name with a line break, another control, invisible or blank character, a
           private-use character, a backslash, a look-alike of a slash, an invalid byte, a very long name, or a part
           that is empty, ., .., .git or git~1 or ends in a dot or a space (lib/pack.py bad_path_name, the same rule
           as Owner Desk's). No other rule decides on such a name, and none can allow it.
- agent instruction files  CLAUDE.md, CLAUDE.local.md, .mcp.json, an entry named .claude and anything under
           .claude/, in any folder and in any letter case (lib/paths.py is_agent_instruction_file, review 2 finding
           R2-M2): owner-only, also under drafts/ and the other folders below (rule owner-only).
- always   drafts/, briefs/, cards/, actions/, inputs/untrusted/, ledger/audit/,
           memory/proposals/: any claude/ branch.
- plan     plan/, memory/enable-list.yaml: claude/plan/** and claude/intake/** only.
- intake   memory/00-intake.md: claude/intake/** only.
- agents   agents-dormant/<id>.md <-> .claude/agents/<id>.md as a pure rename (R100),
           on claude/plan/** and claude/intake/** only. Any add, edit or delete fails.
- memory   one doer-owned section memory/NN-*.md: label `memory`, exactly one section
           file in the PR, at most 200 changed lines, a new provenance block naming the
           section owner. The PR changes nothing but that section and one result card,
           cards/<id>.md, whose agent is the section owner and equals the provenance
           agent (memory-only, memory-card).
- report   a business review, reports/wbr-<YYYY-MM-DD>.md or reports/mbr-<YYYY-MM>.md (CONTRACTS.md
           section 27.2): only on claude/review/<date>/<name> (report-branch), with the label `report`
           (report-label), as a new file (report-rewrite: an agent pull request never changes, renames
           or deletes a review), named after a Monday or a month (report-name). control-check reads its
           form. Every other path under reports/ is the owner's.
- ask      an ask to the owner, asks/<ask_id>.md (CONTRACTS.md section 29, "Asks"): any claude/ branch
           may add one (ask-rewrite: an agent pull request never changes, renames or deletes an ask; a
           new ask gets a new id), and it validates at the head (ask-invalid, lib.ask: the keys, the
           sections, the head of the department as from_agent, an expiry date that is not past, and a
           change the mandate accepts). An ask approves nothing: only the owner's own pull request
           changes the mandate. Every other path under asks/ is the owner's.
- directive  the owner's wish from a talk session, directives/<YYYY-MM-DD>-<n>.md (CONTRACTS.md section
           27.4): only on the branch of a talk routine that names it, claude/<talk routine>/<date>/<n>
           (directive-branch), with the label `directive` (directive-label), as a new file
           (directive-rewrite: an agent pull request never changes, renames or deletes one), valid at the
           head (directive-invalid, lib.directive: the keys, the routine of the branch and its head, the
           one section, the PII scan). A talk branch changes nothing but that one file (directive-scope).
           Every other path under directives/ is the owner's.
- owner    everything else fails.
- file-type  added or changed files are regular files (no symlinks, no submodules).
- memory-pii   the changed memory section and memory/proposals/ files pass the PII scan.
- rerun    a claude/rerun/ branch is claude/rerun/<YYYY-MM-DD>/<brief_id> and changes only
           drafts/rerun/<brief_id>/, cards/<brief_id>-r<n>.md and ledger/audit/
           (rerun-scope; lib.paths.rerun_scope_errors). The scorecard exempts a rerun from
           the ladder, so an ordinary output may not ride a rerun branch.
- eng-request  a request to engineering (milestone M1, build plan E3; CONTRACTS.md section
           3.1), drafts/eng-requests/<brief_id>.md, is allowed on a claude/ branch only as
           its brief's own file in that brief's Make pull request
           (claude/make/<date>/<brief_id>, eng-request-branch), labelled T2 or T3
           (eng-request-tier), valid at the head (lib.eng_request, eng-request-invalid), with
           from_agent the brief's owner (eng-request-agent). An agent pull request never deletes
           or renames one (eng-request-delete): a merged request is your approved record.

Then every added or modified cards/*.md must pass lib.cards.validate_card (with the .flag
files of the third-party sources it cites, read from the head) and every briefs/*.md must
pass lib.cards.validate_brief_text. A card whose brief_id names a brief on the base or the
head must have that brief's owner as its agent (card-owner; the base's owner when the brief
is on both, so a pull request cannot reassign a brief to match its card). A pull request from a branch
outside claude/ is an owner PR: not applicable. Output names paths and rule ids only.

The pack (lib.pack, docs/CONTRACTS.md section 26) gives the agent branch prefix (claude/ in the
marketing pack). The rules above are the builtin marketing path classes; a pack with its own path
classes file has its own check (eng-paths), and this check stops with an error under it.
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from checks import common  # noqa: E402
from lib import ask as ask_format  # noqa: E402
from lib import cards, eng_request, mandate, miniyaml, paths, pii, spec  # noqa: E402
from lib import directive as directive_format  # noqa: E402
from lib import pack as packlib  # noqa: E402
from lib import report as report_format  # noqa: E402

CHECK = "protected-paths"
PREFIX = common.PACK.branch_prefix
MEMORY_LABEL = "memory"
REPORT_LABEL = "report"
DIRECTIVE_LABEL = "directive"
MEMORY_MAX_LINES = 200
PROVENANCE_RE = re.compile(r"<!--[ \t]*provenance[ \t]*\r?\n(.*?)-->", re.S)
PROVENANCE_KEYS = ("brief_id", "agent", "sources", "date")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}\Z")
CARD_PATH_RE = re.compile(r"^cards/[^/]+\.md\Z")

RULES = {
    packlib.BAD_PATH_RULE: packlib.BAD_PATH_TEXT,
    "owner-only": "owner-only path; a %s branch may not change it" % PREFIX,
    "plan-branch": "plan/ and memory/enable-list.yaml change only on %splan/** or %sintake/**" % (PREFIX, PREFIX),
    "intake-branch": "memory/00-intake.md changes only on %sintake/**" % PREFIX,
    "agent-edit": "agent files change only as pure renames (R100) between agents-dormant/ and .claude/agents/",
    "agent-rename": "a wake or pause renames agents-dormant/<id>.md to .claude/agents/<id>.md or back, same spec id",
    "agent-branch": "wakes and pauses happen only on %splan/** or %sintake/**" % (PREFIX, PREFIX),
    "memory-label": "a memory section change needs the label 'memory'",
    "memory-one-section": "a memory PR changes exactly one memory section file",
    "memory-lines": "a memory PR changes at most 200 lines of its section",
    "memory-provenance": "the section's new version needs a new provenance block (brief_id, agent, sources, date)",
    "memory-owner": "the provenance agent must be the section owner and the agent of the PR's card",
    "memory-only": "a memory PR changes only its one section file and one result card; ship the deliverable "
                   "in its own PR",
    "memory-card": "a memory PR carries exactly one result card, cards/<id>.md, by the section owner",
    "memory-section": "not a doer-owned memory section on main, or the section is deleted",
    "report-branch": "a business review in reports/ rides only on %sreview/<date>/<name>" % PREFIX,
    "report-label": "a pull request with a business review needs the label 'report'",
    "report-name": "a weekly review is reports/wbr-<a Monday>.md, a monthly review reports/mbr-<YYYY-MM>.md",
    "report-rewrite": "an agent pull request adds a business review; it never changes, renames or deletes one",
    "ask-rewrite": "an agent pull request adds an ask; it never changes, renames or deletes one",
    "ask-invalid": "the ask does not validate (docs/CONTRACTS.md section 29)",
    "directive-branch": "a directive rides only on the branch of a talk routine that names it, "
                        "%s<talk routine>/<date>/<n> for directives/<date>-<n>.md" % PREFIX,
    "directive-label": "a pull request with a directive needs the label 'directive'",
    "directive-rewrite": "an agent pull request adds a directive; it never changes, renames or deletes one",
    "directive-invalid": "the directive does not validate (docs/CONTRACTS.md section 27.4)",
    "directive-scope": "the branch of a talk routine changes only its one directive",
    "file-type": "a %s branch adds regular files only, no symlinks or submodules" % PREFIX,
    "memory-pii": "shared memory holds pseudonymized ids only; the PII scan found a match",
    "rerun-scope": "a %srerun/<date>/<brief_id> branch changes only drafts/rerun/<brief_id>/, "
                   "cards/<brief_id>-r<n>.md and ledger/audit/" % PREFIX,
    "card-owner": "a card's agent is the owner of the brief it names",
    "eng-request-path": "a request to engineering is %s/<brief_id>.md" % eng_request.FOLDER,
    "eng-request-branch": "a request rides only in its brief's Make pull request, from %smake/<date>/<brief_id>"
                          % PREFIX,
    "eng-request-tier": "a request rides in a pull request labelled T2 or T3, so your merge approves it",
    "eng-request-invalid": "the request does not validate (docs/CONTRACTS.md section 3.1)",
    "eng-request-agent": "a request's from_agent is the owner of its brief",
    "eng-request-delete": "an agent pull request never deletes or renames a request to engineering",
}
ENG_REQUEST_DIR = eng_request.FOLDER + "/"
_MAKE_ITEM = re.compile(r"^%smake/\d{4}-\d{2}-\d{2}/([^/]+)\Z" % re.escape(PREFIX))
REGULAR_MODES = ("100644", "100755")

_MAIN_SECTIONS = dict((row[3], row[2]) for row in spec.MEMORY_SECTIONS if row[4] == "main" and row[2] != "human")


def _parse_provenance(block_body):
    fields = {}
    for line in block_body.splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        fields[k.strip()] = v.strip()
    return fields


def _new_provenance_blocks(base_text, head_text):
    base_blocks = set(m.group(0) for m in PROVENANCE_RE.finditer(base_text or ""))
    out = []
    for m in PROVENANCE_RE.finditer(head_text or ""):
        if m.group(0) not in base_blocks:
            out.append(_parse_provenance(m.group(1)))
    return out


def _check_agent_change(change, ref, known_ids, report):
    if not change.is_pure_rename:
        for p in change.paths():
            if paths.AGENT_RENAME_RE.match(p):
                report.fail("agent-edit", p, RULES["agent-edit"] + " (status %s)" % change.raw_status)
        return
    # The shape and the branch are lib.paths' rule, which merge-audit rule 4 reads too.
    agent = paths.agent_rename_id(change.old_path, change.path)
    if agent is None or agent not in known_ids:
        report.fail("agent-rename", "%s -> %s" % (change.old_path, change.path), RULES["agent-rename"])
        return
    if not paths.agent_rename_branch(ref):
        report.fail("agent-branch", change.path, RULES["agent-branch"])


def _is_agent_path(p):
    return bool(paths.AGENT_RENAME_RE.match(p))


def check_report_file(change, p, ref, labels, report):
    """The rules for a business review, reports/wbr-<date>.md or reports/mbr-<month>.md (CONTRACTS.md
    section 27.2). Its form (the sections, a source on every number line) is control-check's."""
    if not paths.is_review_branch(ref):
        report.fail("report-branch", p, RULES["report-branch"])
    if REPORT_LABEL not in labels:
        report.fail("report-label", p, RULES["report-label"])
    if change.status != "A":
        report.fail("report-rewrite", p, RULES["report-rewrite"] + " (status %s)" % change.raw_status)
    elif report_format.kind_of(p) is None:
        report.fail("report-name", p, RULES["report-name"])


def check_directive_file(change, p, ref, labels, head, report):
    """The rules for a directive, directives/<date>-<n>.md (CONTRACTS.md section 27.4). The talk
    routines and their heads are the base's (common.PACK)."""
    routines = common.PACK.talk_routines
    talk = paths.talk_branch(ref)
    m = paths.DIRECTIVE_FILE_RE.match(p)
    named = talk is not None and talk[0] in routines and (talk[1], talk[2]) == (m.group(1), int(m.group(2)))
    if not named:
        report.fail("directive-branch", p, RULES["directive-branch"])
    if DIRECTIVE_LABEL not in labels:
        report.fail("directive-label", p, RULES["directive-label"])
    if change.status != "A":
        report.fail("directive-rewrite", p, RULES["directive-rewrite"] + " (status %s)" % change.raw_status)
        return
    text = common.show(head, p)
    if text is None:
        report.fail("directive-invalid", p, "the file cannot be read at the head")
        return
    errors = directive_format.validate_text(text, directive_format.path_directive_id(p), routines=routines)
    if named and not errors and _front_matter_value(text, "routine") != talk[0]:
        errors.append("routine must be the talk routine of the branch")
    for e in errors:
        report.fail("directive-invalid", p, e)


def check_ask_file(change, p, head, report):
    """The rules for an ask, asks/<ask_id>.md (CONTRACTS.md section 29). The spec is the base's
    (common.data_root); the mandate the change is applied to is the head's, which an agent pull
    request cannot differ in from the base."""
    if change.status != "A":
        report.fail("ask-rewrite", p, RULES["ask-rewrite"] + " (status %s)" % change.raw_status)
        return
    with common.data_root(head) as tree:
        local = tree.put(p)
        if local is None:
            report.fail("ask-invalid", p, "the file cannot be read at the head")
            return
        with open(local, encoding="utf-8", errors="replace") as f:
            text = f.read()
        prepared = _front_matter_value(text, "prepared")
        if prepared and prepared != "none" and prepared.split("/")[0] in ("actions", "drafts") \
                and ".." not in prepared.split("/"):
            tree.put(prepared)
        errors = ask_format.validate_text(text, ask_format.path_ask_id(p), root=tree.path,
                                          mandate_text=common.show(head, mandate.PATH),
                                          today=common.now_date(head))
    for e in errors:
        report.fail("ask-invalid", p, e)


def check_paths(base, head, ref, changes, labels, report):
    kind = common.branch_kind(ref)
    known_ids = set(spec.agent_ids(common.CODE_ROOT))
    memory_paths = []
    bad_names = common.fail_bad_names(changes, report)
    for c in changes:
        if any(_is_agent_path(p) for p in c.paths()):
            _check_agent_change(c, ref, known_ids, report)
            # A rename between an agent path and a non-agent path also checks the other side.
            others = [p for p in c.paths() if not _is_agent_path(p)]
        else:
            others = c.paths()
        for p in others:
            if p in bad_names:
                continue        # failed as bad-path-name; no other rule decides on it
            cls = paths.classify(p)
            if cls == "always":
                continue
            if cls == "plan":
                if kind not in ("plan", "intake"):
                    report.fail("plan-branch", p, RULES["plan-branch"])
                continue
            if cls == "intake":
                if kind != "intake":
                    report.fail("intake-branch", p, RULES["intake-branch"])
                continue
            if cls == "memory":
                if p not in memory_paths:
                    memory_paths.append(p)
                continue
            if cls == "report":
                check_report_file(c, p, ref, labels, report)
                continue
            if cls == "ask":
                if c.status == "R" and p == c.old_path:
                    report.fail("ask-rewrite", p, RULES["ask-rewrite"] + " (status %s)" % c.raw_status)
                else:
                    check_ask_file(c, p, head, report)
                continue
            if cls == paths.TALK_CLASS:
                if c.status == "R" and p == c.old_path:
                    report.fail("directive-rewrite", p, RULES["directive-rewrite"] + " (status %s)" % c.raw_status)
                else:
                    check_directive_file(c, p, ref, labels, head, report)
                continue
            report.fail("owner-only", p, RULES["owner-only"])

    if memory_paths:
        check_memory(base, head, changes, memory_paths, labels, report)

    for p, mode in sorted(common.new_modes(base, head).items()):
        if mode not in REGULAR_MODES:
            report.fail("file-type", p, RULES["file-type"] + " (mode %s)" % mode)

    changed_paths = []
    for c in changes:
        for p in c.paths():
            if p not in changed_paths:
                changed_paths.append(p)
    for p in paths.rerun_scope_errors(ref, changed_paths):
        report.fail("rerun-scope", p, RULES["rerun-scope"])
    talk = paths.talk_branch(ref)
    if talk is not None or re.match(r"^%stalk(?:-[a-z0-9]+)*/" % re.escape(PREFIX), ref):
        # A talk session writes one directive and nothing else; so does its branch, whatever wrote it.
        own = "directives/%s-%d.md" % (talk[1], talk[2]) if talk is not None else None
        for p in changed_paths:
            if p != own and p not in bad_names:
                report.fail("directive-scope", p, RULES["directive-scope"])

    check_memory_pii(head, changes, memory_paths, report)


def check_eng_requests(base, head, ref, changes, labels, report):
    """The eng-request rules for drafts/eng-requests/ (CONTRACTS.md section 3.1). Returns the
    number of request files validated."""
    m = _MAKE_ITEM.match(ref)
    branch_brief = m.group(1) if m and cards.BRIEF_ID_RE.match(m.group(1)) else None
    tiered = "T2" in labels or "T3" in labels
    n = 0
    for c in changes:
        if c.old_path and c.old_path.startswith(ENG_REQUEST_DIR) and c.status == "R":
            report.fail("eng-request-delete", c.old_path, RULES["eng-request-delete"])
        if not c.path.startswith(ENG_REQUEST_DIR):
            continue
        p = c.path
        if c.status == "D":
            report.fail("eng-request-delete", p, RULES["eng-request-delete"])
            continue
        bid = eng_request.path_brief_id(p)
        if bid is None:
            report.fail("eng-request-path", p, RULES["eng-request-path"])
            continue
        if bid != branch_brief:
            report.fail("eng-request-branch", p, RULES["eng-request-branch"])
        if not tiered:
            report.fail("eng-request-tier", p, RULES["eng-request-tier"])
        with common.data_root(head) as tree:
            local = tree.put(p)
            if local is None:
                report.fail("eng-request-invalid", p, "the file cannot be read at the head")
                continue
            with open(local, encoding="utf-8", errors="replace") as f:
                text = f.read()
            source = _front_matter_value(text, "copy_source")
            if source and source != "none" and source.startswith("drafts/") and ".." not in source.split("/"):
                tree.put(source)
            errors = eng_request.validate_request_text(text, bid, root=tree.path)
        n += 1
        for e in errors:
            report.fail("eng-request-invalid", p, e)
        agent = _front_matter_value(text, "from_agent")
        owner = _brief_owner(base, head, bid)
        if not owner or agent != owner:
            report.fail("eng-request-agent", p, RULES["eng-request-agent"] +
                        ("" if owner else " (briefs/%s.md is on neither the base nor the head)" % bid))
    return n


def check_memory_pii(head, changes, memory_paths, report):
    """Scan the changed shared-memory files (the section and memory/proposals/) for PII."""
    targets = list(memory_paths)
    for c in changes:
        if c.status != "D" and c.path.startswith("memory/proposals/") and c.path not in targets:
            targets.append(c.path)
    for p in targets:
        text = common.show(head, p)
        if text is None:
            continue
        findings = pii.scan(text)
        if findings:
            kinds = ", ".join(sorted(set(f["kind"] for f in findings)))
            where = ", ".join("line %d" % f["line"] for f in findings[:5])
            report.fail("memory-pii", p, "%s at %s" % (kinds, where))


def check_memory(base, head, changes, memory_paths, labels, report):
    if MEMORY_LABEL not in labels:
        for p in memory_paths:
            report.fail("memory-label", p, RULES["memory-label"])
    if len(memory_paths) > 1:
        for p in memory_paths:
            report.fail("memory-one-section", p, RULES["memory-one-section"])
        return
    p = memory_paths[0]
    deleted = any(p in c.paths() and (c.status == "D" or (c.status == "R" and c.old_path == p)) for c in changes)
    if p not in _MAIN_SECTIONS or deleted:
        report.fail("memory-section", p, RULES["memory-section"])
        return
    stat = common.numstat(base, head, p)
    if stat is None:
        report.fail("memory-lines", p, "binary change")
    elif stat[0] + stat[1] > MEMORY_MAX_LINES:
        report.fail("memory-lines", p, "%d changed lines; the cap is %d" % (stat[0] + stat[1], MEMORY_MAX_LINES))
    merge_base = common.git(["merge-base", base, head], check=False).stdout.decode("utf-8").strip()
    base_text = common.show(merge_base, p) if merge_base else None
    head_text = common.show(head, p)
    blocks = _new_provenance_blocks(base_text, head_text)
    complete = [b for b in blocks if all(b.get(k) for k in PROVENANCE_KEYS)
                and _DATE.match(b["date"])
                and (b["brief_id"] == "none" or cards.BRIEF_ID_RE.match(b["brief_id"]))]
    if not complete:
        report.fail("memory-provenance", p, RULES["memory-provenance"])
        return
    owner = _MAIN_SECTIONS[p]
    card_paths = sorted(set(c.path for c in changes if c.status != "D" and CARD_PATH_RE.match(c.path)))
    for c in changes:
        for q in c.paths():
            if q != p and q not in card_paths:
                report.fail("memory-only", q, RULES["memory-only"])
    card_agent = None
    if len(card_paths) != 1:
        report.fail("memory-card", p, RULES["memory-card"] + " (found %d)" % len(card_paths))
    else:
        card_agent = _front_matter_value(common.show(head, card_paths[0]) or "", "agent")
        if card_agent != owner:
            report.fail("memory-card", card_paths[0], "the card's agent must be the section owner %s" % owner)
    if not any(b["agent"] == owner and (card_agent is None or b["agent"] == card_agent) for b in complete):
        report.fail("memory-owner", p, RULES["memory-owner"])


def _safe_errors(errors):
    out = []
    for e in errors:
        if e.startswith("unknown front matter keys"):
            e = "unknown front matter keys"
        out.append(e)
    return out


def _brief_owner(base, head, brief_id):
    """The owner of briefs/<brief_id>.md on the base, else on the head, else None."""
    for sha in (base, head):
        text = common.show(sha, "briefs/%s.md" % brief_id) if sha else None
        owner = _front_matter_value(text or "", "owner")
        if owner:
            return owner.strip()
    return None


def check_cards_and_briefs(head, changes, report, base=None):
    targets = []
    for c in changes:
        if c.status not in ("A", "M", "R", "C", "T"):
            continue
        if c.path.endswith(".md") and (c.path.startswith("cards/") or c.path.startswith("briefs/")):
            targets.append(c.path)
    if not targets:
        return 0
    with common.data_root(head) as tree:
        for p in targets:
            local = tree.put(p)
            if local is None:
                continue
            if p.startswith("cards/"):
                with open(local, encoding="utf-8", errors="replace") as f:
                    text = f.read()
                fm_bid = _front_matter_value(text, "brief_id")
                if fm_bid and cards.BRIEF_ID_RE.match(fm_bid):
                    tree.put("actions/%s.json" % fm_bid)
                for src in cards.untrusted_sources(text):
                    tree.put(src + ".flag")   # None when the head has no flag for it
                errors = cards.validate_card(local, root=tree.path)
                for e in _safe_errors(errors):
                    report.fail("card-invalid", p, e)
                agent = _front_matter_value(text, "agent")
                ids = set(spec.agent_ids(common.CODE_ROOT))
                if fm_bid and cards.BRIEF_ID_RE.match(fm_bid) and agent in ids:
                    owner = _brief_owner(base, head, fm_bid)
                    if owner and owner != agent:
                        report.fail("card-owner", p, "the card's agent %s is not %s, the owner of briefs/%s.md"
                                    % (agent, owner if owner in ids else "?", fm_bid))
            else:
                with open(local, encoding="utf-8", errors="replace") as f:
                    text = f.read()
                errors = list(cards.validate_brief_text(text, root=tree.path))
                stem = os.path.splitext(os.path.basename(p))[0]
                bid = _front_matter_value(text, "brief_id")
                if bid and bid != stem:
                    errors.append("file name does not match brief_id")
                for e in _safe_errors(errors):
                    report.fail("brief-invalid", p, e)
    return len(targets)


def _front_matter_value(text, key):
    try:
        fm_text, _ = cards.split_front_matter(text)
        fm = miniyaml.loads(fm_text)
    except (ValueError, miniyaml.MiniYamlError):
        return None
    v = fm.get(key)
    return v if isinstance(v, str) else None


def run():
    if common.PACK.paths_source != "builtin":
        raise common.CheckError("this pack names its own path classes file (%s); its own check reads it"
                                % common.PACK.path(common.PACK.paths_source))
    ref = common.head_ref()
    if not ref:
        raise common.CheckError("HEAD_REF is not set")
    if common.branch_kind(ref) == "owner":
        return common.not_applicable(CHECK, "owner PR")
    base, head = common.pr_context()
    changes = common.changed_files(base, head)
    if not changes:
        return common.not_applicable(CHECK, "no changed files")
    report = common.Report(CHECK)
    labels = common.labels()
    check_paths(base, head, ref, changes, labels, report)
    n = check_cards_and_briefs(head, changes, report, base)
    requests = check_eng_requests(base, head, ref, changes, labels, report)
    report.note("%d changed path(s) on %s" % (len(changes), common.branch_kind(ref) + " branch"))
    if n:
        report.note("%d card or brief file(s) validated" % n)
    if requests:
        report.note("%d request(s) to engineering validated" % requests)
    return report.finish("every changed path is allowed on this branch")


if __name__ == "__main__":
    common.main(CHECK, run)
