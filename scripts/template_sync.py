#!/usr/bin/env python3
"""Template sync: the monthly one-way pull request from the template into a product repository
(docs/roadmap.md, Phase 5: "A monthly PR from the template to each product repository, one way,
excluding memory/ and control-state. A product-local fix goes to the template first.").
Owner tool. Run it through scripts/template_sync.sh in a clone of the product repository.

    scripts/template_sync.sh [--template REF|DIR] [--date YYYY-MM-DD] [--dry-run]

--template  where the template's main comes from: a git ref in this clone (default
            template/main, after `git remote add template <url>` and `git fetch template`), or
            the path of a local clone of the template, whose branch main is read (its working
            tree and other branches are ignored).
--date      the date in the branch name (default: today in MKT_TZ, else UTC).
--dry-run   print the plan and the next steps; create no branch and change no file.

What it does. It compares the template's main with this clone's HEAD, path by path, and writes
the differences for the template-owned paths only as one commit on a new branch
template-sync/<date>, started from main, then switches to it. It never pushes, never calls gh and
never touches control-state. Every path falls in one class (classify()):

    product-owned   never synced: memory/, plan/, briefs/, cards/, drafts/, actions/, inputs/,
                    ledger/, reports/, asks/, directives/, design/agent-models.json,
                    policy/lanes.yaml
    seeded          policy/analytics-queries/: the named queries encode the product's own event
                    schema, so the product owns them; policy/search-console/: the product-term
                    list of the Search Console snapshot (CONTRACTS.md section 21), which only you
                    fill for the product; memory/18-revenue-ledger.md and
                    memory/19-company-plan.md: memory sections added after a product's Day 0
                    (the rest of memory/ is never synced). A file the product lacks, and never had in
                    its history, is copied from the template (a product created before the
                    template had it gets it this way); a file the product has, or deleted, is
                    never changed again
    regenerated     never copied: .claude/agents/, agents-dormant/ and policy/scopes.yaml; they
                    are the generator's output for this product's enable list, model map and
                    trust levels (scripts/gen_agents.sh after the sync)
    merged          guardrails.yaml: the template's file with this product's values kept
                    (merge_guardrails); CLAUDE.md: the template's file with this product's first
                    paragraph kept (merge_claude_md), because Phase 1 names the product there;
                    COMPAT.md: this product's file, every line kept (its Day 0 results), with the
                    template's rows, numbered items, tables and sections it lacks added by id
                    (merge_compat), because synced runbooks name rows only a newer template has;
                    policy/mandate.yaml: this product's mandate, every value kept, with a row at
                    mode A for a department only the template's mandate names (merge_mandate). The
                    sync never raises a mode, delegates a class or opens a lane
    template-owned  everything else: the product's copy becomes the template's copy, byte for
                    byte and mode for mode. A path the template no longer has is deleted when the
                    template's history holds it (the template removed it); a path the template
                    never had stays and is listed as product-only.

When the sync changes the generator's code (GENERATOR_CODE, the list of the agents-drift check)
and design/spec.json together, design/spec.json is held back: agents-drift checks the pull
request with main's generator, so the new design lands in a second sync after the merge.

packs/ holds the department packs other than marketing (docs/CONTRACTS.md section 26; class pack).
The marketing sync keeps it as the template's copy, like a template-owned file: the template's tests
read packs/, and they run in every product. Only --pack installs a pack into another repository.

--pack ID   sync one pack instead of the marketing department: scripts/template_sync.sh --pack eng
            [--template REF|DIR] [--date D] [--dry-run], run in a clone of the target repository
            (for eng, airalong/unplugpdf). The install is the first sync. The pack file
            packs/<ID>/pack.json at the template's main names, in install.map, which template
            paths go where; the sync writes only those targets, on a new branch
            template-sync/<ID>-<date>:
              template  the target's copy becomes the template's (added or updated). This
                        repository can change a target in its own commits. When its copy is not
                        one the template shipped there, the sync merges three ways (git
                        merge-file). Base: the template's copy at the last sync. The sync's commit
                        message names that sync ("template sync <date>: pack <ID>, template
                        <sha>"); a reverted sync does not count. With no such message, the base is
                        the newest copy this repository held that the template shipped there.
                        Ours: this repository's copy. Theirs: the template's new copy. A clean
                        merge is listed as merged. When only this repository changed the file, it
                        stays and is listed as kept. Changes to the same lines stop the sync
                        (exit 2). A target that never held a template copy, at a path the
                        template now ships, is replaced and listed as replaced.
                        The template can later remove a template path whose target the map
                        produced. Then the sync deletes that target only when the template wrote
                        all of it: the file is the template's last copy of that path (bytes and
                        mode), and each version of it in this repository's history is a copy the
                        template shipped there. Otherwise the product holds its own copy (made by
                        hand, or changed in its own commits). The sync keeps it and lists it as
                        "kept: the product holds its own copy". A target the template's history
                        never held is never deleted.
              seeded    added only when the target never held the path; never changed again.
              compat    a COMPAT.md, merged as above (merge_compat).
            A target that matches install.never (CLAUDE.md, ci.yml, package.json, product code)
            stops the sync (exit 2); a target under install.product may only be seeded. Two
            template paths mapped to one target stop it too. Every other path of the target
            repository is never read, written or deleted. A target that already holds another
            department's pack file (a marketing product, or another pack) is refused (exit 1).

Refusals (exit 1, nothing written): uncommitted or untracked changes; HEAD not on main; main not
equal to origin/main; the branch exists; the source is a product repository (its intake is
filled), because the sync runs one way. Exit 2: a refused environment (ROLE, CLAUDE_CODE_REMOTE or
GITHUB_ACTIONS set: this is an owner tool), a usage error, an unreadable source, or a file that
cannot be merged. Exit 0: the branch was written, the dry run printed its plan, or nothing differs.
Output names paths, row ids and counts, never file content.
"""

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from lib import mandate as mandate_lib  # noqa: E402
from lib import miniyaml, repo, runclock  # noqa: E402
from lib import pack as packlib  # noqa: E402

_show = packlib.safe_text      # a file name goes through this before it is printed (it may hold a line break)

__all__ = [
    "EXCLUDED_DIRS", "SEEDED_DIRS", "SEEDED_FILES", "EXCLUDED_FILES", "REGENERATED_DIRS", "REGENERATED_FILES",
    "MERGED_FILES",
    "GENERATOR_CODE", "SPEC", "LAYOUT_DIR", "BRANCH_PREFIX", "DEFAULT_TEMPLATE",
    "ROW_KEYS", "EXPECTED_KEYS", "EXPECTED_TIME_KEYS",
    "SyncError", "MergeError", "classify", "merge_guardrails", "merge_claude_md", "merge_compat", "plan_sync",
    "MANDATE", "MANDATE_HELD", "merge_mandate",
    "PACKS_DIR", "pack_targets", "plan_pack_sync", "main",
]

EXCLUDED_DIRS = ("memory/", "plan/", "briefs/", "cards/", "drafts/", "actions/", "inputs/", "ledger/", "reports/",
                 "asks/", "directives/")
SEEDED_DIRS = ("policy/analytics-queries/", "policy/search-console/")
# Memory sections added after a product's Day 0 (docs/CONTRACTS.md section 8). memory/ is the
# product's, so the sync adds each file once, when the product never held it, and never again.
SEEDED_FILES = ("memory/18-revenue-ledger.md", "memory/19-company-plan.md")
EXCLUDED_FILES = ("design/agent-models.json", "policy/lanes.yaml")
REGENERATED_DIRS = (".claude/agents/", "agents-dormant/")
REGENERATED_FILES = ("policy/scopes.yaml",)
MERGED_FILES = ("guardrails.yaml", "CLAUDE.md", "COMPAT.md", "policy/mandate.yaml")
# The mandate (docs/CONTRACTS.md section 29): the product's values are the owner's approval, so the sync keeps them.
MANDATE = mandate_lib.PATH
MANDATE_HELD = ("%s: the template's mandate has a form this copy of the code does not read; it stays out of this "
                "sync and comes with the next one" % MANDATE)
SPEC = "design/spec.json"
LAYOUT_DIR = "control-state-layout/"
INTAKE = "memory/00-intake.md"
BRANCH_PREFIX = "template-sync/"
DEFAULT_TEMPLATE = "template/main"
# The department packs other than marketing (docs/CONTRACTS.md section 26). The marketing sync keeps
# them as the template's copy; template_sync.sh --pack <id> installs one into another repository.
PACKS_DIR = "packs/"
_PACK_ID = re.compile(r"^[a-z][a-z0-9-]{0,19}\Z")
# scripts/checks/agents-drift.py GENERATOR_CODE (tests/phase5 keeps the two equal).
GENERATOR_CODE = (
    "scripts/gen_agents.py", "scripts/gen_agents.sh", "scripts/export_agents.py", "scripts/lib/spec.py",
    "scripts/lib/paths.py", "scripts/lib/miniyaml.py", "scripts/lib/pack.py", "scripts/control/ladder.py",
    "scripts/checks/agents-drift.py",
)
# guardrails.yaml values that belong to the product (docs/CONTRACTS.md section 12): the router
# thresholds, each row's threshold (scripts/fill_guardrails.sh) and active flag (the week before
# the first paid dollar), and each expected row's days (the stop rule) and expected-by time.
ROW_KEYS = ("threshold", "active")
EXPECTED_KEYS = ("days",)
EXPECTED_TIME_KEYS = ("expected_by_local", "expected_by_utc")
MARKER = "# fill_guardrails"
ZERO_SHA = "0" * 40


class SyncError(RuntimeError):
    """The sync cannot run. code 1: refused (nothing written); code 2: an error."""

    def __init__(self, message, code=2):
        RuntimeError.__init__(self, message)
        self.code = code


class MergeError(ValueError):
    """A merged file cannot be merged safely; nothing is written."""


# --------------------------------------------------------------------------- classes

def classify(path):
    """'excluded', 'seeded', 'regenerated', 'merged', 'pack' or 'template' for a repository-relative path."""
    if path.startswith(PACKS_DIR):
        return "pack"
    if path in SEEDED_FILES:
        return "seeded"
    if path in EXCLUDED_FILES or any(path.startswith(d) for d in EXCLUDED_DIRS):
        return "excluded"
    if any(path.startswith(d) for d in SEEDED_DIRS):
        return "seeded"
    if path in REGENERATED_FILES or any(path.startswith(d) for d in REGENERATED_DIRS):
        return "regenerated"
    if path in MERGED_FILES:
        return "merged"
    return "template"


# --------------------------------------------------------------------------- CLAUDE.md

def _first_paragraph(lines):
    """(start, end) of the first paragraph after the '# ' title, or None."""
    title = None
    for i, ln in enumerate(lines):
        if ln.startswith("# "):
            title = i
            break
    if title is None:
        return None
    start = title + 1
    while start < len(lines) and not lines[start].strip():
        start += 1
    if start >= len(lines) or lines[start].startswith("#"):
        return None
    end = start
    while end < len(lines) and lines[end].strip():
        end += 1
    return start, end


def merge_claude_md(template_text, product_text):
    """(text, notes): the template's CLAUDE.md with the product's first paragraph, the one
    runbooks/phase1.md week 1 item 2 fills with the product's name."""
    t_lines = template_text.split("\n")
    p_lines = product_text.split("\n")
    t_par = _first_paragraph(t_lines)
    p_par = _first_paragraph(p_lines)
    if t_par is None or p_par is None:
        return template_text, ["CLAUDE.md: no first paragraph under the title in %s; the template's file is used "
                               "as it is" % ("the template" if t_par is None else "this product")]
    kept = p_lines[p_par[0]:p_par[1]]
    if kept == t_lines[t_par[0]:t_par[1]]:
        return template_text, []
    text = "\n".join(t_lines[:t_par[0]] + kept + t_lines[t_par[1]:])
    return text, ["CLAUDE.md: kept this product's first paragraph (%d line%s, it names the product); the rest "
                  "is the template's" % (len(kept), "" if len(kept) == 1 else "s")]


# --------------------------------------------------------------------------- COMPAT.md

COMPAT = "COMPAT.md"
INTERPRETATIONS = "Interpretations and deviations"
_ENTRY_ID = re.compile(r"^[A-Z]{1,3}\d+$")
_ITEM_START = re.compile(r"^(\d+)\. ")
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
_SEP_CELL = re.compile(r"^:?-{3,}:?$")
_HEADING_NUMBER = re.compile(r"^\d+(?:\.\d+)*\.?\s+")


def _cells(line):
    """The stripped cells of a table line ('\\|' is not a separator)."""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    return tuple(c.strip() for c in re.split(r"(?<!\\)\|", s))


def _is_separator(line):
    return line.startswith("|") and all(_SEP_CELL.match(c) for c in _cells(line))


def _plural(n, word, plural=None):
    return "%d %s" % (n, word if n == 1 else (plural or word + "s"))


def _ids(ids, limit=10):
    ids = [str(x) for x in ids]
    if len(ids) <= limit:
        return ", ".join(ids)
    return "%s and %d more" % (", ".join(ids[:limit]), len(ids) - limit)


class _CompatDoc(object):
    """The structure of a COMPAT.md text, by line index: the '## ' sections (keyed by the heading
    without its number, so a renumbered section still matches), the tables of each section (keyed
    by their header row's cells) with the rows whose first cell is an id (D69, F11, DS1, N5), and
    the numbered items of the Interpretations and deviations section with their continuation lines.
    The text before the first '## ' heading is not parsed. Raises MergeError when the text cannot
    be read safely: a repeated row id, item number, section heading or table header in a section,
    a table line outside a table, an unclosed code fence."""

    def __init__(self, text, which):
        self.which = which
        self.lines = text.split("\n")
        self.sections = []
        self.by_key = {}
        self.rows = {}  # id -> {"idx", "cells", "table"}
        fenced = self._fenced()
        heads = [i for i, ln in enumerate(self.lines) if i not in fenced and ln.startswith("## ")]
        for n, start in enumerate(heads):
            end = heads[n + 1] if n + 1 < len(heads) else len(self.lines)
            key = _HEADING_NUMBER.sub("", self.lines[start][3:].strip(), count=1)
            if key in self.by_key:
                raise self.error(start, "a second section with the heading of line %d"
                                 % (self.by_key[key]["start"] + 1))
            sec = {"key": key, "start": start, "end": end, "tables": [], "by_header": {}, "items": [], "by_n": {}}
            self._tables(sec, fenced)
            if key == INTERPRETATIONS:
                self._items(sec, fenced)
            self.sections.append(sec)
            self.by_key[key] = sec

    def error(self, index, what):
        return MergeError("COMPAT.md in %s, line %d: %s" % (self.which, index + 1, what))

    def _fenced(self):
        out = set()
        fence = None
        opened = None
        for i, ln in enumerate(self.lines):
            m = _FENCE.match(ln)
            if fence is None:
                if m:
                    fence, opened = m.group(1), i
                    out.add(i)
                continue
            out.add(i)
            s = ln.strip()
            if s and s[0] == fence[0] and set(s) == {fence[0]} and len(s) >= len(fence):
                fence = None
        if fence is not None:
            raise self.error(opened, "a code fence that never closes")
        return out

    def _tables(self, sec, fenced):
        i = sec["start"] + 1
        while i < sec["end"]:
            ln = self.lines[i]
            if i in fenced or not ln.startswith("|"):
                i += 1
                continue
            nxt = i + 1
            if _is_separator(ln) or nxt >= sec["end"] or nxt in fenced or not _is_separator(self.lines[nxt]):
                raise self.error(i, "a table line outside a table (no header row and separator line above it, "
                                    "or a blank line inside a table)")
            header = _cells(ln)
            if header in sec["by_header"]:
                raise self.error(i, "a second table with the header row of line %d in the same section"
                                 % (sec["by_header"][header]["first"] + 1))
            table = {"header": header, "first": i, "last": nxt, "rows": []}
            j = nxt + 1
            while j < sec["end"] and j not in fenced and self.lines[j].startswith("|"):
                cells = _cells(self.lines[j])
                rid = cells[0] if _ENTRY_ID.match(cells[0]) else None
                if rid is not None:
                    if rid in self.rows:
                        raise self.error(j, "a second row %s (the first is on line %d)"
                                         % (rid, self.rows[rid]["idx"] + 1))
                    self.rows[rid] = {"idx": j, "cells": cells, "table": table}
                table["rows"].append((j, cells, rid))
                table["last"] = j
                j += 1
            sec["tables"].append(table)
            sec["by_header"][header] = table
            i = j

    def _items(self, sec, fenced):
        i = sec["start"] + 1
        while i < sec["end"]:
            m = _ITEM_START.match(self.lines[i]) if i not in fenced else None
            if not m:
                i += 1
                continue
            n = int(m.group(1))
            if n in sec["by_n"]:
                raise self.error(i, "a second item %d (the first is on line %d)" % (n, sec["by_n"][n]["first"] + 1))
            last = self._item_end(i, sec["end"], fenced)
            item = {"n": n, "first": i, "last": last}
            sec["items"].append(item)
            sec["by_n"][n] = item
            i = last + 1

    def _item_end(self, i, end, fenced):
        """The item's last line: the lines that follow it up to a blank line, the next item, a
        heading or a table, plus indented lines after a blank line (a sub-list, a second paragraph)."""
        last = i
        j = i + 1
        while j < end:
            ln = self.lines[j]
            if j in fenced:
                last = j
                j += 1
                continue
            if ln.strip():
                if _ITEM_START.match(ln) or ln.startswith("#") or ln.startswith("|"):
                    break
                last = j
                j += 1
                continue
            k = j
            while k < end and not self.lines[k].strip():
                k += 1
            if k < end and self.lines[k][:1] in (" ", "\t"):
                last = k
                j = k + 1
                continue
            break
        return last


def _last_text_line(lines, start, end):
    """The last non-blank line index in [start, end), else start - 1."""
    for i in range(end - 1, start - 1, -1):
        if lines[i].strip():
            return i
    return start - 1


def _row_differs(t_cells, p_cells):
    """True when a cell the template fills reads otherwise in the product; a cell the template
    leaves blank is the product's to fill (Result, Evidence, Date)."""
    if len(t_cells) != len(p_cells):
        return True
    return any(tc and tc != pc for tc, pc in zip(t_cells, p_cells))


def _lead(lines, p_lines):
    """The template's lines between the previous item and a new one: blank lines, and the
    paragraph that opens a new group of items unless this product already has it."""
    k = 0
    while k < len(lines) and not lines[k].strip():
        k += 1
    text = [ln for ln in lines[k:] if ln.strip()]
    if not text:
        return list(lines)
    if any(ln.startswith(("|", "#")) or ln in p_lines for ln in text):
        return lines[:k]
    return list(lines)


def _compat_plan(t, p):
    """({product line index: [lines to insert after it]}, added, differ). Index -1 is the start."""
    ins = {}
    added = {"rows": [], "items": [], "tables": 0, "sections": 0}
    differ = {"rows": [], "items": [], "unkeyed": []}
    p_lines = set(ln for ln in p.lines if ln.strip())

    def put(index, lines):
        ins.setdefault(index, []).extend(lines)

    def table_ids(table):
        return [rid for _i, _c, rid in table["rows"] if rid]

    tail = []
    for ts in t.sections:
        ps = p.by_key.get(ts["key"])
        if ps is None:
            ids = [rid for tb in ts["tables"] for rid in table_ids(tb)]
            clash = [rid for rid in ids if rid in p.rows]
            if clash:
                raise MergeError("COMPAT.md: the template's section of line %d is not in this product, but its "
                                 "rows %s are, under another heading: give this product's section the template's "
                                 "heading by owner pull request, then sync again" % (ts["start"] + 1, _ids(clash)))
            tail.append(ts)
            added["sections"] += 1
            added["rows"].extend(ids)
            added["items"].extend(it["n"] for it in ts["items"])
            continue

        prev_table = None
        for tb in ts["tables"]:
            pt = ps["by_header"].get(tb["header"])
            if pt is None:
                ids = table_ids(tb)
                clash = [rid for rid in ids if rid in p.rows]
                if clash:
                    raise MergeError("COMPAT.md: the template's table of line %d has a header row this product's "
                                     "section lacks, but its rows %s are in this product under another header: give "
                                     "this product's table the template's header row (and its rows the same "
                                     "columns) by owner pull request, then sync again" % (tb["first"] + 1, _ids(clash)))
                where = prev_table["last"] if prev_table is not None else _last_text_line(p.lines, ps["start"],
                                                                                           ps["end"])
                put(where, [""] + t.lines[tb["first"]:tb["last"] + 1])
                added["tables"] += 1
                added["rows"].extend(ids)
                continue
            prev_table = pt
            after = None
            p_first = set(c[0] for _i, c, _r in pt["rows"] if c)
            for idx, cells, rid in tb["rows"]:
                if rid is None:
                    # A row without an id cannot be matched safely, so it is never copied; one whose
                    # first cell this product's table lacks is reported (a note), never dropped silently.
                    if cells and cells[0] and cells[0] not in p_first:
                        differ["unkeyed"].append(idx + 1)
                    continue
                pr = p.rows.get(rid)
                if pr is not None:
                    if pr["table"] is pt:
                        after = pr["idx"]
                    if _row_differs(cells, pr["cells"]):
                        differ["rows"].append(rid)
                    continue
                if len(cells) != len(pt["header"]):
                    raise MergeError("COMPAT.md: the template's row %s (line %d) has %d cells and its table's header "
                                     "row %d" % (rid, idx + 1, len(cells), len(pt["header"])))
                put(after if after is not None else pt["last"], [t.lines[idx]])
                added["rows"].append(rid)

        if ts["key"] != INTERPRETATIONS:
            continue
        p_items = sorted(ps["items"], key=lambda x: x["n"])
        prev_last = None
        last_where = None
        for it in ts["items"]:
            body = t.lines[it["first"]:it["last"] + 1]
            pi = ps["by_n"].get(it["n"])
            if pi is not None:
                if p.lines[pi["first"]:pi["last"] + 1] != body:
                    differ["items"].append(it["n"])
                prev_last = it["last"]
                continue
            lower = [x for x in p_items if x["n"] < it["n"]]
            if lower:
                where = lower[-1]["last"]
            elif p_items:
                where = p_items[0]["first"] - 1
            else:
                where = _last_text_line(p.lines, ps["start"], ps["end"])
            if prev_last is not None and (lower or last_where == where):
                lead = _lead(t.lines[prev_last + 1:it["first"]], p_lines)
            elif not p_items and last_where != where:
                lead = [""]
            else:
                lead = []
            put(where, lead + body)
            added["items"].append(it["n"])
            last_where = where
            prev_last = it["last"]

    if tail:
        where = _last_text_line(p.lines, 0, len(p.lines))
        for n, ts in enumerate(tail):
            end = _last_text_line(t.lines, ts["start"], ts["end"])
            put(where, ([] if where < 0 and n == 0 else [""]) + t.lines[ts["start"]:end + 1])
    return ins, added, differ


def _compat_build(lines, ins):
    out = list(ins.get(-1, []))
    for i, ln in enumerate(lines):
        out.append(ln)
        out.extend(ins.get(i, []))
    return "\n".join(out)


def _verify_compat(text, t, p):
    """The merged text parses, holds every line of the product's in order and unchanged, holds the
    union of the ids, items and sections, and a second merge would add nothing."""
    m = _CompatDoc(text, "the merged file")
    rest = iter(m.lines)
    if not all(ln in rest for ln in p.lines):
        raise MergeError("COMPAT.md: the merge changed a line of this product's file")
    if set(m.rows) != set(p.rows) | set(t.rows):
        raise MergeError("COMPAT.md: the merged rows are not this product's plus the template's new ones")
    for rid in m.rows:
        src = p if rid in p.rows else t
        if m.lines[m.rows[rid]["idx"]] != src.lines[src.rows[rid]["idx"]]:
            raise MergeError("COMPAT.md: row %s of the merge is neither this product's nor the template's" % rid)
    if set(m.by_key) != set(p.by_key) | set(t.by_key):
        raise MergeError("COMPAT.md: the merged sections are not this product's plus the template's new ones")
    items = [set(d.by_key[INTERPRETATIONS]["by_n"]) if INTERPRETATIONS in d.by_key else set() for d in (m, p, t)]
    if items[0] != items[1] | items[2]:
        raise MergeError("COMPAT.md: the merged items are not this product's plus the template's new ones")
    if _compat_plan(t, m)[0]:
        raise MergeError("COMPAT.md: a second merge would add more; the merge is not stable")


def _merge_compat(template_text, product_text):
    t = _CompatDoc(template_text, "the template")
    p = _CompatDoc(product_text, "this product")
    ins, added, differ = _compat_plan(t, p)
    notes = []
    text = product_text
    if ins:
        text = _compat_build(p.lines, ins)
        _verify_compat(text, t, p)
        parts = []
        if added["rows"]:
            parts.append("%s (%s)" % (_plural(len(added["rows"]), "row"), _ids(added["rows"])))
        if added["items"]:
            parts.append("%s (%s)" % (_plural(len(added["items"]), "numbered item"), _ids(added["items"])))
        if added["tables"]:
            parts.append(_plural(added["tables"], "table"))
        if added["sections"]:
            parts.append(_plural(added["sections"], "section"))
        notes.append("COMPAT.md: this product's file, every line kept, with the template's new entries: %s%s"
                     % (", ".join(parts), "; a new row comes as the template has it: fill it for this product when "
                                          "its runbook step runs" if added["rows"] else ""))
    if differ["rows"]:
        n = len(differ["rows"])
        notes.append("COMPAT.md: %s keep%s this product's text; the template's wording differs (%s)"
                     % (_plural(n, "row"), "s" if n == 1 else "", _ids(differ["rows"])))
    if differ["items"]:
        n = len(differ["items"])
        notes.append("COMPAT.md: %s keep%s this product's text; the template's wording differs (%s)"
                     % (_plural(n, "numbered item"), "s" if n == 1 else "", _ids(differ["items"])))
    if differ["unkeyed"]:
        n = len(differ["unkeyed"])
        notes.append("COMPAT.md: %s without an id %s only in the template (template line%s %s), never copied: "
                     "add %s by hand if %s to this product" % (
                         _plural(n, "table row"), "is" if n == 1 else "are", "" if n == 1 else "s",
                         _ids(differ["unkeyed"]), "it" if n == 1 else "them", "it applies" if n == 1 else "they apply"))
    return text, notes, added


def merge_compat(template_text, product_text):
    """(text, notes). This product's COMPAT.md is the base and is never rewritten: every line stays
    byte for byte (its Day 0 results, dates, evidence). From the template come the entries the
    product lacks, keyed by id: table rows whose first cell is an id (D69, F11), after the product
    row that precedes them in the template's table (else at the table's end); numbered items of
    Interpretations and deviations with their continuation lines, in numeric order, with the
    paragraph that opens a new group of items; tables (matched by header row) and '## ' sections
    (matched by heading without its number) the product lacks, with their rows, a new section at
    the end. A template entry whose id the product has is never copied, whatever its wording; a
    note counts those whose wording differs. A text that cannot be read safely, or a template table
    or section whose rows the product holds under another header, raises MergeError."""
    text, notes, _added = _merge_compat(template_text, product_text)
    return text, notes


def _compat_summary(added):
    n = len(added["rows"])
    parts = ["%s added%s" % (_plural(n, "row"), ": " + _ids(added["rows"]) if n else "")]
    if added["items"]:
        parts.append("%s added: %s" % (_plural(len(added["items"]), "item"), _ids(added["items"])))
    if added["tables"]:
        parts.append("%s added" % _plural(added["tables"], "table"))
    if added["sections"]:
        parts.append("%s added" % _plural(added["sections"], "section"))
    return "; ".join(parts)


# --------------------------------------------------------------------------- guardrails.yaml

_KEY_LINE = re.compile(r"^(?P<indent> *)(?P<dash>- )?(?P<key>[A-Za-z0-9_][A-Za-z0-9_.\-]*):(?P<rest>.*)$")


def _is_marker(line):
    return line.lstrip(" ").startswith(MARKER + " ") or line.strip() == MARKER


def _marker_id(line):
    m = re.match(r"^\s*" + re.escape(MARKER) + r" (g\d+):", line)
    return m.group(1) if m else None


def _split_value(rest):
    """(lead, value, tail) of the text after 'key:'. The comment rule is miniyaml's: '#' after
    whitespace, outside quotes that open after whitespace or one of ':-[,'."""
    lead = rest[:len(rest) - len(rest.lstrip(" "))]
    body = rest[len(lead):]
    quote = None
    prev = " " if lead else ":"
    cut = len(body)
    for i, ch in enumerate(body):
        if quote:
            if ch == quote:
                quote = None
        elif ch in ("'", '"') and (prev.isspace() or prev in ":-[,"):
            quote = ch
        elif ch == "#" and prev.isspace():
            cut = i
            break
        prev = ch
    value = body[:cut].rstrip(" ")
    return lead, value, body[len(value):]


def _with_value(line, value):
    m = _KEY_LINE.match(line)
    lead, _old, tail = _split_value(m.group("rest"))
    return "%s%s%s:%s%s%s" % (m.group("indent"), m.group("dash") or "", m.group("key"), lead or " ", value, tail)


class _Doc(object):
    """The structure of a guardrails.yaml text: top-level keys, the flat map lines of a map
    section and the items of a list section, by line index."""

    def __init__(self, text):
        self.lines = text.split("\n")
        self.top = []                 # top-level keys in order
        self.maps = {}                # section -> {key: line index}
        self.items = {}               # section -> [item]
        self.markers = {}             # row id -> [marker lines] (rows section)
        section = None
        current = None
        pending_markers = []
        for i, ln in enumerate(self.lines):
            stripped = ln.strip()
            if not stripped:
                continue
            if stripped.startswith("#"):
                if section == "rows" and _is_marker(ln):
                    pending_markers.append(ln)
                continue
            m = _KEY_LINE.match(ln)
            if not m:
                continue
            indent = len(m.group("indent"))
            if indent == 0 and not m.group("dash"):
                section = m.group("key")
                self.top.append(section)
                current = None
                continue
            if section is None:
                continue
            if m.group("dash"):
                current = {"first": i, "last": i, "indent": indent, "keys": {m.group("key"): i},
                           "key": m.group("key"), "id": _split_value(m.group("rest"))[1].strip("\"'"),
                           "markers": pending_markers}
                pending_markers = []
                self.items.setdefault(section, []).append(current)
                continue
            if current is not None and indent == current["indent"] + 2:
                current["keys"][m.group("key")] = i
                current["last"] = i
                continue
            self.maps.setdefault(section, {})[m.group("key")] = i
            current = None

    def value(self, index):
        m = _KEY_LINE.match(self.lines[index])
        return _split_value(m.group("rest"))[1]

    def item_map(self, section):
        out = {}
        for it in self.items.get(section, []):
            if it["id"] in out:
                raise MergeError("%s: two items with the id %s" % (section, it["id"]))
            out[it["id"]] = it
        return out

    def raw_item(self, it):
        """The item's marker lines and its lines from the dash line to its last key line."""
        return list(it["markers"]) + self.lines[it["first"]:it["last"] + 1]


def _load(text, which):
    try:
        data = miniyaml.loads(text)
    except miniyaml.MiniYamlError as e:
        raise MergeError("guardrails.yaml in %s does not parse (%s)" % (which, str(e).split(":")[0]))
    for section, key in (("rows", "id"), ("expected", "name")):
        items = data.get(section)
        if items is None:
            continue
        if not isinstance(items, list) or not all(isinstance(r, dict) and r.get(key) for r in items):
            raise MergeError("guardrails.yaml in %s: %s must be a list of maps with %s" % (which, section, key))
        ids = [r[key] for r in items]
        if len(set(ids)) != len(ids):
            raise MergeError("guardrails.yaml in %s: %s repeats an %s" % (which, section, key))
    if "router" in data and not isinstance(data["router"], dict):
        raise MergeError("guardrails.yaml in %s: router must be a map" % which)
    return data


def merge_guardrails(template_text, product_text):
    """(text, notes). The template's guardrails.yaml (comments, rows, keys, wording) with the
    product's values kept: router values, each row's threshold and active, each expected row's
    days and expected-by time, and the `# fill_guardrails <id>:` comment lines above a row.
    Rows and expected entries only the template has are added as the template has them; those
    only the product has are kept at the end of their list, with a note. The result is parsed
    again and compared key by key before it is returned (MergeError otherwise)."""
    t_data = _load(template_text, "the template")
    p_data = _load(product_text, "this product")
    t = _Doc(template_text)
    p = _Doc(product_text)
    notes = []

    replace = {}       # template line index -> [lines]
    drop = set()
    insert_after = {}  # template line index -> [lines]
    before = {}        # template line index -> [lines]

    # router: the product's value for every key both have.
    t_router = t.maps.get("router", {})
    p_router = p.maps.get("router", {})
    kept_router = 0
    for key, idx in t_router.items():
        if key in p_router:
            replace[idx] = [_with_value(t.lines[idx], p.value(p_router[key]))]
            kept_router += 1
    for key in p_router:
        if key not in t_router:
            notes.append("guardrails.yaml: router key %s exists only in this product and is dropped; a product "
                         "key goes to the template first" % key)

    def apply_keys(t_it, p_it, keys, extra_lines):
        for key in keys:
            if key not in p_it["keys"]:
                continue
            value = p.value(p_it["keys"][key])
            if key in t_it["keys"]:
                replace[t_it["keys"][key]] = [_with_value(t.lines[t_it["keys"][key]], value)]
            else:
                extra_lines.append("%s%s: %s" % (" " * (t_it["indent"] + 2), key, value))

    # rows: threshold and active, and the fill_guardrails comment lines.
    t_rows, p_rows = t.item_map("rows"), p.item_map("rows")
    kept_rows = 0
    active_kept = []
    for rid, t_it in t_rows.items():
        p_it = p_rows.get(rid)
        if p_it is None:
            notes.append("guardrails.yaml: row %s is new from the template (active and threshold as the template "
                         "has them)" % rid)
            continue
        kept_rows += 1
        extra = []
        apply_keys(t_it, p_it, ROW_KEYS, extra)
        if extra:
            insert_after.setdefault(t_it["last"], []).extend(extra)
        marks = [" " * t_it["indent"] + ln.lstrip(" ") for ln in p_it["markers"] if _marker_id(ln) == rid]
        if marks:
            before.setdefault(t_it["first"], []).extend(marks)
        t_row = [r for r in t_data.get("rows", []) if r["id"] == rid][0]
        p_row = [r for r in p_data.get("rows", []) if r["id"] == rid][0]
        if "active" in t_row and "active" in p_row and t_row["active"] != p_row["active"]:
            active_kept.append(rid)
    if active_kept:
        notes.append("guardrails.yaml: row%s %s keep%s this product's active value, which differs from the template's"
                     % ("" if len(active_kept) == 1 else "s", ", ".join(active_kept),
                        "s" if len(active_kept) == 1 else ""))
    only_rows = [rid for rid in p_rows if rid not in t_rows]

    # expected: days and the expected-by time.
    t_exp, p_exp = t.item_map("expected"), p.item_map("expected")
    kept_exp = 0
    for name, t_it in t_exp.items():
        p_it = p_exp.get(name)
        if p_it is None:
            notes.append("guardrails.yaml: expected row %s is new from the template; fill its expected_by_local "
                         "before the heartbeat runs" % name)
            continue
        kept_exp += 1
        extra = []
        apply_keys(t_it, p_it, EXPECTED_KEYS, extra)
        p_times = [k for k in EXPECTED_TIME_KEYS if k in p_it["keys"]]
        if p_times:
            time_lines = ["%s%s: %s" % (" " * (t_it["indent"] + 2), k, p.value(p_it["keys"][k])) for k in p_times]
            t_times = sorted(t_it["keys"][k] for k in EXPECTED_TIME_KEYS if k in t_it["keys"])
            if t_times:
                replace[t_times[0]] = time_lines
                drop.update(t_times[1:])
            else:
                extra.extend(time_lines)
        if extra:
            insert_after.setdefault(t_it["last"], []).extend(extra)
    only_exp = [name for name in p_exp if name not in t_exp]

    # Items only this product has stay, after the template's last item of their list.
    for section, only, label in (("rows", only_rows, "row"), ("expected", only_exp, "expected row")):
        if not only:
            continue
        t_items = t.items.get(section, [])
        if not t_items:
            raise MergeError("guardrails.yaml: the template has no %s list to keep this product's %s %s in"
                             % (section, label, ", ".join(only)))
        lines = []
        for key in only:
            lines.extend(p.raw_item(p.item_map(section)[key]))
            notes.append("guardrails.yaml: %s %s exists only in this product and is kept; a product row goes to "
                         "the template first" % (label, key))
        insert_after.setdefault(t_items[-1]["last"], []).extend(lines)

    for key in p.top:
        if key not in t.top:
            notes.append("guardrails.yaml: top-level key %s exists only in this product and is dropped" % key)

    out = []
    for i, ln in enumerate(t.lines):
        if _is_marker(ln) and ln.startswith(" "):
            continue  # the template's own fill_guardrails lines; the product's take their place
        out.extend(before.get(i, []))
        if i in drop:
            continue
        out.extend(replace.get(i, [ln]))
        out.extend(insert_after.get(i, []))
    text = "\n".join(out)
    _verify(text, t_data, p_data)
    if text != product_text:
        notes.insert(0, "guardrails.yaml: the template's file with this product's values: %d router value%s, "
                        "threshold and active on %d row%s, days and expected-by time on %d expected row%s"
                     % (kept_router, "" if kept_router == 1 else "s", kept_rows, "" if kept_rows == 1 else "s",
                        kept_exp, "" if kept_exp == 1 else "s"))
    return text, notes


def _verify(text, t_data, p_data):
    try:
        m_data = miniyaml.loads(text)
    except miniyaml.MiniYamlError as e:
        raise MergeError("the merged guardrails.yaml does not parse (%s); nothing written" % str(e).split(":")[0])
    if list(m_data) != list(t_data):
        raise MergeError("the merged guardrails.yaml has other top-level keys than the template; nothing written")
    for key in t_data:
        if key in ("router", "rows", "expected"):
            continue
        if m_data[key] != t_data[key]:
            raise MergeError("the merge changed %s:; nothing written" % key)
    if "router" in t_data:
        p_router = p_data.get("router") if isinstance(p_data.get("router"), dict) else {}
        want = dict((k, p_router.get(k, v)) for k, v in t_data["router"].items())
        if m_data.get("router") != want:
            raise MergeError("router: the merge did not keep this product's values; nothing written")
    for section, ident, keys in (("rows", "id", ROW_KEYS), ("expected", "name", EXPECTED_KEYS)):
        if section not in t_data:
            continue
        t_items = t_data[section] if isinstance(t_data[section], list) else []
        p_items = p_data.get(section) if isinstance(p_data.get(section), list) else []
        p_by = dict((r[ident], r) for r in p_items)
        t_ids = [r[ident] for r in t_items]
        want_ids = t_ids + [r[ident] for r in p_items if r[ident] not in t_ids]
        m_items = m_data.get(section)
        if not isinstance(m_items, list) or [r.get(ident) for r in m_items] != want_ids:
            raise MergeError("%s: the merged list is not the template's list plus this product's own; nothing "
                             "written" % section)
        t_by = dict((r[ident], r) for r in t_items)
        for r in m_items:
            rid = r[ident]
            if rid not in t_by:
                if r != p_by[rid]:
                    raise MergeError("%s %s: this product's own entry changed; nothing written" % (section, rid))
                continue
            want = dict(t_by[rid])
            pr = p_by.get(rid)
            if pr is not None:
                for k in keys:
                    if k in pr:
                        want[k] = pr[k]
                if section == "expected" and any(k in pr for k in EXPECTED_TIME_KEYS):
                    for k in EXPECTED_TIME_KEYS:
                        want.pop(k, None)
                        if k in pr:
                            want[k] = pr[k]
            if r != want:
                raise MergeError("%s %s: the merge did not give the template's entry with this product's values; "
                                 "nothing written" % (section, rid))


# --------------------------------------------------------------------------- policy/mandate.yaml

def merge_mandate(template_text, product_text):
    """(text, notes). This product's mandate with every value kept: the modes, the envelopes, the
    headcounts, the delegation table, the ceilings, the lanes, the objective and the limits are the
    owner's approval, and a sync never changes one. A department that only the template's mandate
    names gets the template's row, which must be at mode A with no number; it takes the place it has
    in the template's order. A row only this product has is kept at the end, with a note. When
    nothing is added, the text is this product's, byte for byte; otherwise it is written again in
    the one form (lib.mandate.render).

    text is None when the template's mandate does not hold its form for this copy of the code (a
    newer form): the file is held back, and the note MANDATE_HELD says so. The code that reads the
    new form comes with this sync, so the next sync merges the file. A product's mandate that does
    not hold its form raises MergeError: the owner repairs it first."""
    try:
        p_data = mandate_lib.parse(product_text)
        p_errors = mandate_lib.validate(p_data)
    except mandate_lib.MandateError as e:
        p_data, p_errors = None, e.errors
    if p_errors:
        raise MergeError("%s in this product does not hold its form (%s); repair it by an owner pull request first"
                         % (MANDATE, "; ".join("%s %s" % (rule, where) for rule, where, _detail in p_errors[:5])))
    try:
        t_data = mandate_lib.parse(template_text)
        t_errors = mandate_lib.validate(t_data)
    except mandate_lib.MandateError as e:
        t_data, t_errors = None, e.errors
    if t_errors:
        return None, [MANDATE_HELD]

    notes = []
    p_rows = dict((r["id"], r) for r in p_data["departments"])
    t_ids = [r["id"] for r in t_data["departments"]]
    rows, added = [], []
    for row in t_data["departments"]:
        if row["id"] in p_rows:
            rows.append(p_rows[row["id"]])
            continue
        if row["mode"] != "A" or row["headcount"] or row["paid_usd"] or row["agent_usd"]:
            raise MergeError("%s: the template's row for the department %s is not at mode A with no number; a sync "
                             "never brings an approval" % (MANDATE, row["id"]))
        rows.append(dict(row))
        added.append(row["id"])
    only = [r["id"] for r in p_data["departments"] if r["id"] not in t_ids]
    rows.extend(p_rows[d] for d in only)
    for d in only:
        notes.append("%s: the department %s exists only in this product's mandate and is kept; a department goes "
                     "to the template first" % (MANDATE, d))
    if not added:
        return product_text, notes
    merged = dict(p_data)
    merged["departments"] = rows
    text = mandate_lib.render(merged)
    if mandate_lib.parse(text) != merged or mandate_lib.validate(merged):
        raise MergeError("the merged %s is not this product's mandate with the new rows; nothing written" % MANDATE)
    notes.insert(0, "%s: %d department row%s new from the template at mode A (%s); every value of this product kept"
                 % (MANDATE, len(added), "" if len(added) == 1 else "s", ", ".join(added)))
    return text, notes


# --------------------------------------------------------------------------- git

def _git(repo_dir, args, data=None, env=None, check=True):
    full_env = dict(os.environ)
    if env:
        full_env.update(env)
    p = subprocess.run(["git", "-C", repo_dir] + list(args), input=data, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, env=full_env)
    if check and p.returncode != 0:
        msg = p.stderr.decode("utf-8", "replace").strip().splitlines()
        raise SyncError("git %s failed: %s" % (args[0], msg[-1] if msg else "exit %d" % p.returncode))
    return p


def _out(repo_dir, args, **kw):
    return _git(repo_dir, args, **kw).stdout.decode("utf-8", "replace").strip()


def _ls_tree(repo_dir, commit):
    """{path: (mode, sha)} for every entry of the commit's tree."""
    raw = _git(repo_dir, ["ls-tree", "-r", "-z", "--full-tree", commit]).stdout.decode("utf-8", "surrogateescape")
    out = {}
    for entry in raw.split("\0"):
        if not entry:
            continue
        meta, path = entry.split("\t", 1)
        mode, _kind, sha = meta.split(" ")
        out[path] = (mode, sha)
    return out


def _blob(repo_dir, sha):
    return _git(repo_dir, ["cat-file", "blob", sha]).stdout


def _in_history(repo_dir, commit, path):
    p = _git(repo_dir, ["--literal-pathspecs", "log", "-1", "--format=%H", commit, "--", path], check=False)
    return p.returncode == 0 and bool(p.stdout.strip())


def _ref_exists(repo_dir, ref):
    return _git(repo_dir, ["show-ref", "--verify", "--quiet", ref], check=False).returncode == 0


class Source(object):
    """The template's main: a ref in this clone, or branch main of a local clone."""

    def __init__(self, product_root, spec_arg):
        self.spec = spec_arg
        if os.path.isdir(spec_arg):
            top = _git(spec_arg, ["rev-parse", "--git-dir"], check=False)
            if top.returncode != 0:
                raise SyncError("--template %s is a folder but not a git repository" % spec_arg)
            self.repo = os.path.abspath(spec_arg)
            p = _git(self.repo, ["rev-parse", "--verify", "--quiet", "refs/heads/main^{commit}"], check=False)
            if p.returncode != 0:
                raise SyncError("--template %s has no branch main" % spec_arg)
            self.commit = p.stdout.decode().strip()
            self.label = "%s (branch main)" % spec_arg
            mine = _out(product_root, ["rev-parse", "--absolute-git-dir"])
            theirs = _out(self.repo, ["rev-parse", "--absolute-git-dir"])
            if os.path.realpath(mine) == os.path.realpath(theirs):
                raise SyncError("--template names this repository itself")
        else:
            self.repo = product_root
            p = _git(product_root, ["rev-parse", "--verify", "--quiet", spec_arg + "^{commit}"], check=False)
            if p.returncode != 0:
                hint = (" Add the template once: git remote add template <template url>; then: git fetch template"
                        if spec_arg == DEFAULT_TEMPLATE else "")
                raise SyncError("--template %s is neither a folder nor a commit in this clone.%s" % (spec_arg, hint))
            self.commit = p.stdout.decode().strip()
            self.label = spec_arg
        self.short = self.commit[:12]


def _filled_intake(text):
    m = re.search(r"^product_type:[ \t]*(.*)$", text, re.M)
    if not m:
        return False
    value = _split_value(" " + m.group(1))[1].strip()
    return value not in ("", '""', "''", "~", "null")


# --------------------------------------------------------------------------- the plan

def plan_sync(product_root, source):
    """Compare the source commit with HEAD. Returns a dict (see main for the keys)."""
    t_tree = _ls_tree(source.repo, source.commit)
    p_tree = _ls_tree(product_root, "HEAD")
    plan = {"add": [], "update": [], "delete": [], "kept": [], "unchanged": 0, "excluded": [], "seeded": [],
            "regenerated": [], "merged": [], "merged_info": {}, "compat_rows": [], "held": [], "notes": [],
            "layout": [], "generator": []}
    template_changes = []
    for path in sorted(set(t_tree) | set(p_tree)):
        cls = classify(path)
        t, p = t_tree.get(path), p_tree.get(path)
        # Class pack (packs/) is synced as a template-owned file, below: the template's tests read it.
        if cls == "excluded":
            if t != p:
                plan["excluded"].append(path)
            continue
        if cls == "seeded":
            if t is not None and p is None and not _in_history(product_root, "HEAD", path):
                if t[0] == "160000":
                    raise SyncError("%s is a submodule; the sync copies files only" % path)
                plan["seeded"].append(path)
                template_changes.append(("add", path, t))
            elif t != p:
                plan["excluded"].append(path)
            continue
        if cls == "regenerated":
            if t != p:
                plan["regenerated"].append(path)
            continue
        if cls == "merged":
            continue
        if t == p:
            plan["unchanged"] += 1
            continue
        for entry in (t, p):
            if entry is not None and entry[0] == "160000":
                raise SyncError("%s is a submodule; the sync copies files only" % path)
        odd = packlib.bad_path_name(path) if t is not None else None
        if odd:
            raise SyncError("the template holds a file whose name %s: %s. The sync never copies such a name; rename or "
                            "remove it in the template first." % (odd, _show(path)))
        if t is not None and p is not None:
            template_changes.append(("update", path, t))
        elif t is not None:
            template_changes.append(("add", path, t))
        elif _in_history(source.repo, source.commit, path):
            template_changes.append(("delete", path, None))
        else:
            plan["kept"].append(path)

    # Only what the template adds, updates or deletes; a product-only file under packs/ stays and is listed as such.
    pack_changes = sum(1 for _kind, path, _entry in template_changes if path.startswith(PACKS_DIR))
    if pack_changes:
        plan["notes"].append("packs/: the template's pack sources, which the template's tests read; "
                             "%d file(s) kept as the template's copy (class pack)" % pack_changes)
    changed_paths = set(c[1] for c in template_changes)
    plan["generator"] = sorted(changed_paths & set(GENERATOR_CODE))
    if plan["generator"] and SPEC in changed_paths:
        template_changes = [c for c in template_changes if c[1] != SPEC]
        plan["held"].append(SPEC)
    for kind, path, entry in template_changes:
        plan[kind].append((path, entry))
        if path.startswith(LAYOUT_DIR):
            plan["layout"].append(path)

    for path in MERGED_FILES:
        t, p = t_tree.get(path), p_tree.get(path)
        if t is None and p is None:
            continue
        if t is None:
            plan["notes"].append("%s: the template has none; this product's copy stays" % path)
            continue
        t_text = _text(source.repo, t[1], path, "the template")
        if p is None:
            plan["merged"].append((path, t[0], t_text.encode("utf-8")))
            plan["notes"].append("%s: new from the template" % path)
            continue
        p_text = _text(product_root, p[1], path, "this product")
        added = None
        if path == "guardrails.yaml":
            text, notes = merge_guardrails(t_text, p_text)
        elif path == COMPAT:
            text, notes, added = _merge_compat(t_text, p_text)
        elif path == MANDATE:
            text, notes = merge_mandate(t_text, p_text)
            if text is None:
                plan["notes"].extend(notes)
                plan["unchanged"] += 1
                continue
        else:
            text, notes = merge_claude_md(t_text, p_text)
        plan["notes"].extend(notes)
        if text != p_text or t[0] != p[0]:
            plan["merged"].append((path, t[0], text.encode("utf-8")))
            if added is not None:
                plan["merged_info"][path] = _compat_summary(added)
                plan["compat_rows"] = list(added["rows"])
        else:
            plan["unchanged"] += 1
    return plan


def _text(repo_dir, sha, path, which):
    try:
        return _blob(repo_dir, sha).decode("utf-8")
    except UnicodeDecodeError:
        raise SyncError("%s in %s is not UTF-8 text" % (path, which))


# --------------------------------------------------------------------------- packs

def _pack_entry(install, path):
    """The install.map entry that maps a template path: the longest matching from, or None."""
    best = None
    for e in install["map"]:
        src = e["from"]
        if path == src or (src.endswith("/") and path.startswith(src)):
            if best is None or len(src) > len(best["from"]):
                best = e
    return best


def _matches(patterns, path):
    return any(packlib.glob_match(p, path) for p in patterns)


def pack_targets(install, paths):
    """({target: (template path, class)}, errors) for the template paths a pack installs. Errors: a
    target that leaves the repository or holds .git, one that install.never protects, one under
    install.product that is not seeded, and two template paths with one target."""
    out, errors = {}, []
    for path in sorted(paths):
        e = _pack_entry(install, path)
        if e is None or e["to"] is None:
            continue
        target = e["to"] + path[len(e["from"]):] if e["from"].endswith("/") else e["to"]
        segs = target.split("/")
        if not target or any(seg in ("", ".", "..") for seg in segs) or any(seg.lower() == ".git" for seg in segs):
            errors.append("%s maps to a target that is not a plain repository path" % _show(path))
            continue
        odd = packlib.bad_path_name(target)
        if odd:
            errors.append("%s maps to %s, whose name %s; the sync never writes such a name" % (
                _show(path), _show(target), odd))
            continue
        if _matches(install["never"], target):
            errors.append("%s would write %s, which install.never protects" % (path, target))
            continue
        if e["class"] != "seeded" and _matches(install["product"], target):
            errors.append("%s would write %s, a product path (install.product); only a seeded file may" % (path, target))
            continue
        if target in out:
            errors.append("%s and %s both map to %s" % (out[target][0], path, target))
            continue
        out[target] = (path, e["class"])
    return out, errors


def _history_paths(repo_dir, commit, sources):
    """Every path under the given template paths that the history up to commit ever held."""
    if not sources:
        return set()
    # -z: a path with a line break or U+2028 is one name, not several lines (git quotes it otherwise).
    p = _git(repo_dir, ["--literal-pathspecs", "log", "--format=", "--name-only", "-z", "--no-renames", commit, "--"]
             + sorted(sources))
    return set(name for name in p.stdout.decode("utf-8", "surrogateescape").split("\0") if name)


def _entry(repo_dir, commit, path):
    """(mode, sha) of path in the commit's tree, or None."""
    raw = _git(repo_dir, ["--literal-pathspecs", "ls-tree", "-z", "--full-tree", commit, "--", path]).stdout
    for entry in raw.decode("utf-8", "surrogateescape").split("\0"):
        if entry:
            meta, name = entry.split("\t", 1)
            mode, _kind, blob = meta.split(" ")
            if name == path:
                return (mode, blob)
    return None


def _versions(repo_dir, commit, path):
    """[(mode, sha)] of every version of path in the history up to commit, the newest first. A commit
    that removed path adds none. --full-history: a side branch that changed path counts too."""
    p = _git(repo_dir, ["--literal-pathspecs", "log", "--topo-order", "--full-history", "--format=%H", commit,
                        "--", path])
    out = []
    for sha in p.stdout.decode().split():
        v = _entry(repo_dir, sha, path)
        if v is not None and v not in out:
            out.append(v)
    return out


MERGED3 = "this repository's changes kept, the template's added"
_SYNC_LINE = "template sync [0-9-]+: pack %s, template ([0-9a-f]{12})"
_REVERTS = re.compile(r"This reverts commit ([0-9a-f]{40})")


def _last_sync(product_root, source, pack_id):
    """The template commit of this repository's last sync of the pack, or None. The first line of the
    sync's commit message names it ("template sync <date>: pack <id>, template <12 hex>"); a squash
    merge keeps the branch's messages, oldest first, so the last such line of a message counts. The
    newest commit of HEAD's history that has one counts, unless a later commit reverted it (git
    revert's "This reverts commit <sha>"). None also when the template's repository lacks that commit."""
    line = _SYNC_LINE % re.escape(pack_id)
    p = _git(product_root, ["log", "--topo-order", "-E", "--grep=" + line, "--grep=This reverts commit [0-9a-f]{40}",
                            "--format=%H%x1f%B%x1e", "HEAD"])
    reverted = set()
    for record in p.stdout.decode("utf-8", "replace").split("\x1e"):
        if "\x1f" not in record:
            continue
        sha, body = record.lstrip("\n").split("\x1f", 1)
        reverted.update(_REVERTS.findall(body))
        named = re.findall(line, body)
        if sha in reverted or not named:
            continue
        got = _git(source.repo, ["rev-parse", "--verify", "--quiet", named[-1] + "^{commit}"], check=False)
        return got.stdout.decode().strip() if got.returncode == 0 else None
    return None


def _merge3(product_root, source, base, ours, theirs):
    """(mode, bytes) of the three-way merge of this repository's file (ours) and the template's new
    copy (theirs) from the template's copy at the last sync (base), or None on a conflict. git
    merge-file merges the text; the mode is the side's that changed it."""
    if ours[0] == base[0]:
        mode = theirs[0]
    elif theirs[0] in (base[0], ours[0]):
        mode = ours[0]
    else:
        return None
    tmp = tempfile.mkdtemp(prefix="mkt-template-sync-")
    try:
        names = []
        for name, repo_dir, sha in (("ours", product_root, ours[1]), ("base", source.repo, base[1]),
                                    ("theirs", source.repo, theirs[1])):
            names.append(os.path.join(tmp, name))
            with open(names[-1], "wb") as f:
                f.write(_blob(repo_dir, sha))
        p = _git(tmp, ["merge-file", "-p", "-q"] + names, check=False)
        return (mode, p.stdout) if p.returncode == 0 else None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _template_copy(product_root, source, src, target, current):
    """True when the target holds only what the template shipped at src: its file now (current, the
    (mode, sha) at HEAD) is the template's last version of src, and every version this repository ever
    held at the target is one the template shipped at src. False: the product holds its own copy."""
    shipped = _versions(source.repo, source.commit, src)
    return (bool(shipped) and current == shipped[0]
            and all(v in shipped for v in _versions(product_root, "HEAD", target)))


def _source_pack(source, pack_id):
    """The pack of packs/<id>/pack.json at the template's commit (validated by lib.pack)."""
    rel = "%s%s/pack.json" % (PACKS_DIR, pack_id)
    entry = _ls_tree(source.repo, source.commit).get(rel)
    if entry is None:
        raise SyncError("the template %s has no pack %s (%s)" % (source.label, pack_id, rel))
    try:
        data = json.loads(_text(source.repo, entry[1], rel, "the template"))
        pk = packlib.parse(data, base=None, source=rel)
    except (ValueError, packlib.PackError) as e:
        raise SyncError("%s is not a valid pack: %s" % (rel, e))
    if pk.id != pack_id:
        raise SyncError("%s names the pack %s, not %s" % (rel, pk.id, pack_id))
    if pk.install is None:
        raise SyncError("%s has no install map; it cannot be installed into another repository" % rel)
    if pk.path("pack.json") not in packlib.PACK_FILES:
        raise SyncError("the hooks look for a pack file only at %s; add %s to PACK_FILES in scripts/lib/pack.py "
                        "and .claude/hooks/hooks.py first" % (", ".join(packlib.PACK_FILES), pk.path("pack.json")))
    return pk


def plan_pack_sync(product_root, source, pk):
    """Compare the pack's targets at the template's commit with HEAD. Returns a dict like
    plan_sync's: add, update, delete, merged, plus seeded, replaced and first."""
    t_tree = _ls_tree(source.repo, source.commit)
    p_tree = _ls_tree(product_root, "HEAD")
    own = pk.path("pack.json")
    for other in packlib.PACK_FILES:
        if other != own and other in p_tree:
            raise SyncError("this repository holds another department's pack file (%s); a second pack does not go "
                            "into it" % other, code=1)
    if own in p_tree:
        try:
            held = json.loads(_text(product_root, p_tree[own][1], own, "this repository"))
        except ValueError:
            held = None
        if not isinstance(held, dict) or held.get("id") != pk.id:
            raise SyncError("%s in this repository is not the %s pack's; fix it by hand first" % (own, pk.id), code=1)
    targets, errors = pack_targets(pk.install, t_tree)
    if errors:
        raise SyncError("the install map of pack %s cannot be applied: %s" % (pk.id, "; ".join(errors[:5])))
    if own not in targets:
        raise SyncError("the install map of pack %s does not install its pack file at %s" % (pk.id, own))
    froms = [e["from"].rstrip("/") for e in pk.install["map"] if e["to"] is not None]
    hist_targets, _errors = pack_targets(pk.install, _history_paths(source.repo, source.commit, froms))
    plan = {"pack": pk.id, "first": own not in p_tree, "add": [], "update": [], "delete": [], "kept": [],
            "merged": [], "seeded": [], "replaced": [], "unchanged": 0, "notes": [], "compat_rows": [],
            "merged_info": {}}
    conflicts = []
    for target, (src, cls) in sorted(targets.items()):
        t, p = t_tree[src], p_tree.get(target)
        for entry in (t, p):
            if entry is not None and entry[0] == "160000":
                raise SyncError("%s is a submodule; the sync copies files only" % target)
        if cls == "seeded":
            if p is None and not _in_history(product_root, "HEAD", target):
                plan["seeded"].append(target)
                plan["add"].append((target, t))
            else:
                plan["unchanged"] += 1
            continue
        if cls == "compat":
            t_text = _text(source.repo, t[1], src, "the template")
            if p is None:
                plan["merged"].append((target, t[0], t_text.encode("utf-8")))
                plan["notes"].append("%s: new from the template" % target)
                continue
            p_text = _text(product_root, p[1], target, "this repository")
            text, notes, added = _merge_compat(t_text, p_text)
            plan["notes"].extend(n.replace("COMPAT.md: ", target + ": ", 1) for n in notes)
            if text != p_text or t[0] != p[0]:
                plan["merged"].append((target, t[0], text.encode("utf-8")))
                plan["merged_info"][target] = _compat_summary(added)
                plan["compat_rows"] = list(added["rows"])
            else:
                plan["unchanged"] += 1
            continue
        if t == p:
            plan["unchanged"] += 1
            continue
        if p is None:
            plan["add"].append((target, t))
            continue
        if plan["first"]:
            plan["update"].append((target, t))
            plan["replaced"].append(target)
            continue
        shipped = _versions(source.repo, source.commit, src)
        if p in shipped:
            # This repository holds a copy the template shipped there: the template's new copy replaces it.
            plan["update"].append((target, t))
            continue
        # This repository changed its copy. Base: the template's copy at the last sync; without one, the
        # newest copy this repository held that the template shipped there.
        if "last" not in plan:
            plan["last"] = _last_sync(product_root, source, pk.id)
        base = _entry(source.repo, plan["last"], src) if plan["last"] else None
        if base is None:
            base = next((v for v in _versions(product_root, "HEAD", target) if v in shipped), None)
        if base is None:
            # Never a template copy: this repository's own file at a path the template now ships.
            plan["update"].append((target, t))
            plan["replaced"].append(target)
            continue
        merged = (p[0], None) if t == base else _merge3(product_root, source, base, p, t)
        if merged is None:
            conflicts.append(target)
        elif merged[1] is None or merged == (p[0], _blob(product_root, p[1])):
            plan["kept"].append(target)
        elif merged == (t[0], _blob(source.repo, t[1])):
            plan["update"].append((target, t))
        else:
            plan["merged"].append((target, merged[0], merged[1]))
            plan["merged_info"][target] = MERGED3
    for target in sorted(hist_targets):
        src, cls = hist_targets[target]
        if target in targets or target not in p_tree or cls != "template":
            continue
        if _matches(pk.install["never"], target) or _matches(pk.install["product"], target):
            continue
        if _template_copy(product_root, source, src, target, p_tree[target]):
            plan["delete"].append((target, None))
        else:
            plan["kept"].append(target)
    if conflicts:
        raise MergeError("%s: this repository and the template both changed %s since the last sync, and the two "
                         "changes touch the same lines. Bring the template's change into this repository's copy by "
                         "your own pull request, then run the sync again"
                         % (", ".join(conflicts), "it" if len(conflicts) == 1 else "them"))
    plan["kept"].sort()
    return plan


def _pack_message(date, source, plan):
    lines = ["template sync %s: pack %s, template %s" % (date, plan["pack"], source.short), "",
             "Template: %s at %s" % (source.label, source.commit),
             "%s pack %s: added %d, updated %d, deleted %d files; merged: %s." % (
                 "Installed" if plan["first"] else "Synced", plan["pack"], len(plan["add"]), len(plan["update"]),
                 len(plan["delete"]), ", ".join(p for p, _m, _d in plan["merged"]) or "none")]
    if plan["seeded"]:
        lines.append("Seeded %d file%s this repository lacked." % (len(plan["seeded"]), "" if len(plan["seeded"]) == 1
                                                                    else "s"))
    lines.append("Written by scripts/template_sync.sh --pack %s. One way: template to this repository; only the "
                 "pack's paths." % plan["pack"])
    return "\n".join(lines) + "\n"


def _pack_next_steps(plan, pk, branch, slug, wrote):
    steps = []

    def step(text):
        steps.append("  %d. %s" % (len(steps) + 1, text))

    if not wrote:
        step("Run it again without --dry-run to write the branch %s." % branch)
    n = len(plan["replaced"])
    if n:
        step("%s %d file%s this repository %s (%s). Read their diff before you push." % (
            "This is the first install, and it replaces" if plan["first"] else "This sync replaces", n,
            "" if n == 1 else "s", "already had" if plan["first"] else "made itself",
            ", ".join(plan["replaced"][:10])))
    merged3 = [p for p, info in plan["merged_info"].items() if info == MERGED3]
    if merged3:
        step("%s: this repository's own changes and the template's new ones, merged. Read %s diff before you push."
             % (", ".join(merged3[:10]), "its" if len(merged3) == 1 else "their"))
    for line in pk.install["next_steps"]:
        step(line)
    step("Push the branch: git push origin %s" % branch)
    where = ("https://github.com/%s/compare/main...%s" % (slug, branch)) if slug else \
        "the repository's Pull requests tab > New pull request > base main, compare %s" % branch
    step("Open the pull request by hand: %s. Title \"Template sync %s\". It is an owner PR: wait for every required "
         "check, read the diff, then merge it with scripts/owner_merge.sh <number> --repo %s, which refuses unless "
         "every check is green." % (where, branch[len(BRANCH_PREFIX):], slug or "<owner/name>"))
    if plan["compat_rows"]:
        step("%s has new rows from the template (%s). Fill or re-test each when the step its row names runs."
             % (", ".join(p for p in plan["merged_info"] if p not in merged3) or "COMPAT.md",
                _ids(plan["compat_rows"])))
    return steps


def _run_pack(args, root, head, date, source):
    pk = _source_pack(source, args.pack)
    branch = "%s%s-%s" % (BRANCH_PREFIX, pk.id, date)
    for ref in ("refs/heads/" + branch, "refs/remotes/origin/" + branch):
        if _ref_exists(root, ref) and not args.dry_run:
            raise SyncError("%s already exists; finish or delete that sync first, or pass another --date"
                            % ref[len("refs/"):], code=1)
    plan = plan_pack_sync(root, source, pk)
    slug = repo.repo_slug(root)
    total = len(plan["add"]) + len(plan["update"]) + len(plan["delete"]) + len(plan["merged"])
    print("template_sync: pack %s into %s, main at %s%s" % (pk.id, slug or root, head[:12],
                                                          " (first install)" if plan["first"] else ""))
    print("template_sync: template %s at %s" % (source.label, source.short))
    print("template_sync: %d added, %d updated, %d deleted, %d merged, %d unchanged file%s of the pack"
          % (len(plan["add"]), len(plan["update"]), len(plan["delete"]), len(plan["merged"]), plan["unchanged"],
             "" if plan["unchanged"] == 1 else "s"))
    seeded = set(plan["seeded"])
    for line in (_list("added", [p for p, _e in plan["add"] if p not in seeded])
                 + _list("seeded: this repository's from now on, later syncs never change them", plan["seeded"])
                 + _list("updated", [p for p, _e in plan["update"]])
                 + _list("deleted (the template removed them)", [p for p, _e in plan["delete"]])
                 + _list("kept: the product holds its own copy", plan["kept"])
                 + _list("merged", [p + (" (%s)" % plan["merged_info"][p] if p in plan["merged_info"] else "")
                                    for p, _m, _d in plan["merged"]])
                 + _list("replaced: this repository had them before the first install" if plan["first"] else
                         "replaced: this repository's own files, which the template now ships", plan["replaced"])):
        print(line)
    for note in plan["notes"]:
        print("  note: " + note)
    print("  every other path of this repository is left as it is")
    if total == 0:
        print("template_sync: no change: every file of pack %s already matches the template at %s%s; no branch "
              "written." % (pk.id, source.short, ", or holds this repository's own copy (kept)" if plan["kept"] else ""))
        return 0
    wrote = False
    if args.dry_run:
        print("template_sync: dry run: no branch written, no file changed.")
    else:
        commit = _write_branch(root, source, plan, branch, _pack_message(date, source, plan))
        switched = _git(root, ["checkout", "-q", branch], check=False).returncode == 0
        wrote = True
        print("template_sync: wrote branch %s at %s, one commit on main %s%s." % (
            branch, commit[:12], head[:12], "; switched to it" if switched else
            "; switch to it with: git switch %s" % branch))
    print("Next steps (no gh needed):")
    for line in _pack_next_steps(plan, pk, branch, slug, wrote):
        print(line)
    return 0


# --------------------------------------------------------------------------- the commit

def _write_branch(product_root, source, plan, branch, message):
    tmp = tempfile.mkdtemp(prefix="mkt-template-sync-")
    try:
        env = {"GIT_INDEX_FILE": os.path.join(tmp, "index")}
        _git(product_root, ["read-tree", "HEAD"], env=env)
        entries = []
        for path, (mode, sha) in plan["add"] + plan["update"]:
            if source.repo != product_root:
                data = _blob(source.repo, sha)
                got = _out(product_root, ["hash-object", "-w", "--stdin"], data=data)
                if got != sha:
                    raise SyncError("%s: the copied blob does not hash to the template's id" % path)
            entries.append("%s %s\t%s" % (mode, sha, path))
        for path, mode, data in plan["merged"]:
            sha = _out(product_root, ["hash-object", "-w", "--stdin"], data=data)
            entries.append("%s %s\t%s" % (mode, sha, path))
        for path, _entry in plan["delete"]:
            entries.append("0 %s\t%s" % (ZERO_SHA, path))
        data = "".join(e + "\0" for e in entries).encode("utf-8", "surrogateescape")
        _git(product_root, ["update-index", "-z", "--index-info"], data=data, env=env)
        tree = _out(product_root, ["write-tree"], env=env)
        msg_path = os.path.join(tmp, "message")
        with open(msg_path, "w", encoding="utf-8") as f:
            f.write(message)
        commit = _out(product_root, ["commit-tree", tree, "-p", "HEAD", "-F", msg_path])
        _git(product_root, ["update-ref", "-m", "template_sync", "refs/heads/" + branch, commit, ""])
        return commit
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _message(date, source, plan):
    lines = ["template sync %s: template %s" % (date, source.short), "",
             "Template: %s at %s" % (source.label, source.commit),
             "Added %d, updated %d, deleted %d template-owned files; merged: %s." % (
                 len(plan["add"]), len(plan["update"]), len(plan["delete"]),
                 ", ".join(p for p, _m, _d in plan["merged"]) or "none")]
    if plan["seeded"]:
        lines.append("Seeded %d product-owned file%s this product lacked: %s." % (
            len(plan["seeded"]), "" if len(plan["seeded"]) == 1 else "s", _grouped(plan["seeded"])))
    if plan["held"]:
        lines.append("Held back: %s (the generator's code changes in this sync; sync again after the merge)."
                     % ", ".join(plan["held"]))
    lines.append("Written by scripts/template_sync.sh. One way: template to product.")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- output

def _list(title, paths, limit=40):
    if not paths:
        return []
    out = ["  %s (%d):" % (title, len(paths))]
    for p in paths[:limit]:
        out.append("    " + p)
    if len(paths) > limit:
        out.append("    ... and %d more" % (len(paths) - limit))
    return out


def _grouped(paths):
    """'memory/ (3), policy/lanes.yaml': a folder class with its count, a file class by name."""
    groups = {}
    for p in paths:
        key = p
        for d in EXCLUDED_DIRS + SEEDED_DIRS + REGENERATED_DIRS:
            if p.startswith(d):
                key = d
                break
        groups[key] = groups.get(key, 0) + 1
    return ", ".join("%s (%d)" % (k, n) if k.endswith("/") else k for k, n in sorted(groups.items()))


def _next_steps(plan, branch, slug, wrote):
    steps = []
    n = [0]

    def step(text):
        n[0] += 1
        steps.append("  %d. %s" % (n[0], text))

    if not wrote:
        step("Run it again without --dry-run to write the branch %s." % branch)
    if plan["generator"]:
        step("Do not regenerate agent files on this branch: it changes the generator's code (%s), and the "
             "agents-drift check runs main's generator on it. After the merge, run git fetch origin control-state "
             "and scripts/gen_agents.sh --check --trust-ref origin/control-state; if it reports drift, regenerate "
             "in its own owner pull request." % ", ".join(plan["generator"]))
    else:
        step("Regenerate the agent files and policy/scopes.yaml on this branch: git fetch origin control-state, "
             "then scripts/gen_agents.sh --trust-ref origin/control-state. If it wrote files: git add .claude/agents "
             "agents-dormant policy/scopes.yaml, then git commit -m \"template sync: regenerate agent files\".")
    step("Run the tests: python3 -m unittest discover -s tests -p 'test_*.py' -t .")
    step("Push the branch: git push origin %s" % branch)
    where = ("https://github.com/%s/compare/main...%s" % (slug, branch)) if slug else \
        "the repository's Pull requests tab > New pull request > base main, compare %s" % branch
    step("Open the pull request by hand: %s. Title \"Template sync %s\". It is an owner PR: wait for every required "
         "check, read the diff, then merge it with scripts/owner_merge.sh <number>, which refuses unless every "
         "check is green." % (where, branch[len(BRANCH_PREFIX):]))
    if plan["layout"]:
        step("control-state-layout/ changed (%s). The control-state branch is never re-initialised: apply the same "
             "change there by hand (git switch control-state, edit, commit with a message starting owner:, git push "
             "origin control-state)." % ", ".join(plan["layout"]))
    if plan["held"]:
        step("After the merge, run scripts/template_sync.sh again: it brings %s, and then regenerate on that "
             "branch." % ", ".join(plan["held"]))
    if MANDATE_HELD in plan["notes"]:
        step("After the merge, run scripts/template_sync.sh again: it brings the template's change to %s, which "
             "the code of this sync reads." % MANDATE)
    if any(note.startswith(MANDATE + ": ") and " new from the template at mode A" in note for note in plan["notes"]):
        step("The mandate has a row for each new department, at mode A: you approve everything there until you "
             "raise the mode by your own pull request (scripts/fill_mandate.sh).")
    if any("is new from the template" in note and note.startswith("guardrails.yaml: row") for note in plan["notes"]):
        step("New guardrail rows came in as the template has them. If one names a cap, run scripts/fill_guardrails.sh "
             "on this branch and commit its change.")
    if plan["seeded"]:
        step("Files this product lacked were seeded from the template (%s). They belong to this product from now on "
             "and later syncs never change them: check them against this product's own setup before you rely on "
             "them (for policy/analytics-queries/, the event layout and COMPAT row D72)." % _grouped(plan["seeded"]))
    sections = [p for p in plan["seeded"] if p in SEEDED_FILES]
    if sections:
        step("New memory sections were seeded: %s. memory/INDEX.md and memory/OWNERS are this product's files and "
             "the sync never changes them: copy the rows of these sections from the template's two files on this "
             "branch, in a commit of their own." % ", ".join(sections))
    if any(note.startswith("COMPAT.md: ") and " without an id " in note for note in plan["notes"]):
        step("COMPAT.md: the template has table rows without an id that this product lacks (see the note). The "
             "sync never copies them: read them in the template's COMPAT.md and add the ones that apply on this "
             "branch, in a commit of their own.")
    if plan["compat_rows"]:
        step("COMPAT.md has new rows from the template (%s), as the template has them. Fill or re-test each for this "
             "product when the runbook step its row names runs." % _ids(plan["compat_rows"]))
    if plan["kept"]:
        step("Product-only files under template-owned paths were kept. A product-local fix goes to the template "
             "first; then it comes back with the next sync.")
    return steps


def main(argv=None):
    ap = argparse.ArgumentParser(prog="scripts/template_sync.sh",
                                 description="One-way sync from the template's main into this product repository "
                                             "(owner tool).")
    ap.add_argument("--template", default=DEFAULT_TEMPLATE,
                    help="a git ref in this clone (default %s) or the path of a local clone of the template"
                    % DEFAULT_TEMPLATE)
    ap.add_argument("--date", default=None, help="the date in the branch name, YYYY-MM-DD (default: today in MKT_TZ)")
    ap.add_argument("--dry-run", action="store_true", help="print the plan; create no branch, change no file")
    ap.add_argument("--pack", default=None, metavar="ID",
                    help="sync (or first install) the pack packs/ID/ of the template into this repository, its "
                         "paths only (docs/CONTRACTS.md section 26.6)")
    ap.add_argument("--repo", default=None, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    env = os.environ
    if env.get("ROLE") or env.get("CLAUDE_CODE_REMOTE") or env.get("GITHUB_ACTIONS"):
        sys.stderr.write("template_sync: owner tool: refuses to run when ROLE, CLAUDE_CODE_REMOTE or "
                         "GITHUB_ACTIONS is set\n")
        return 2
    try:
        return _run(args)
    except MergeError as e:
        sys.stderr.write("template_sync: cannot merge: %s; nothing written\n" % e)
        return 2
    except SyncError as e:
        sys.stderr.write("template_sync: %s%s\n" % ("refused: " if e.code == 1 else "", e))
        return e.code


def _run(args):
    if args.date:
        try:
            datetime.date(*[int(x) for x in args.date.split("-")])
            if not re.match(r"^\d{4}-\d{2}-\d{2}$", args.date):
                raise ValueError
        except (ValueError, TypeError):
            raise SyncError("--date must be YYYY-MM-DD")
        date = args.date
    else:
        try:
            date = runclock.today().isoformat()
        except runclock.ZoneError as e:
            raise SyncError(str(e))
    if args.pack is not None and (not _PACK_ID.match(args.pack) or args.pack == "marketing"):
        raise SyncError("--pack takes the id of a pack under packs/ (such as eng); the marketing department is the "
                        "sync without --pack")
    branch = BRANCH_PREFIX + date

    start = args.repo or os.getcwd()
    p = _git(start, ["rev-parse", "--show-toplevel"], check=False)
    if p.returncode != 0:
        raise SyncError("run it inside a clone of the product repository")
    root = p.stdout.decode("utf-8").strip()

    head_branch = _git(root, ["symbolic-ref", "--quiet", "--short", "HEAD"], check=False).stdout.decode().strip()
    if head_branch != "main":
        raise SyncError("the clone is on %s, not main: git switch main, then git pull --ff-only"
                        % (head_branch or "a detached HEAD"), code=1)
    dirty = _git(root, ["status", "--porcelain", "--untracked-files=all"]).stdout.decode("utf-8", "replace")
    if dirty.strip():
        count = len([ln for ln in dirty.splitlines() if ln.strip()])
        raise SyncError("the clone has %d uncommitted or untracked change%s; commit, stash or remove them first"
                        % (count, "" if count == 1 else "s"), code=1)
    head = _out(root, ["rev-parse", "HEAD"])
    if _ref_exists(root, "refs/remotes/origin/main"):
        if _out(root, ["rev-parse", "refs/remotes/origin/main"]) != head:
            raise SyncError("main is not origin/main: git pull --ff-only first (git fetch origin if you have not)",
                            code=1)
    for ref in ("refs/heads/" + branch, "refs/remotes/origin/" + branch):
        if args.pack is None and _ref_exists(root, ref) and not args.dry_run:
            raise SyncError("%s already exists; finish or delete that sync first, or pass another --date"
                            % ref[len("refs/"):], code=1)

    source = Source(root, args.template)
    intake = _ls_tree(source.repo, source.commit).get(INTAKE)
    if intake is not None and _filled_intake(_text(source.repo, intake[1], INTAKE, "the template")):
        raise SyncError("the source %s is a product repository (its intake is filled). The sync runs one way, "
                        "from the template into a product; a product-local fix goes to the template by its own "
                        "pull request first." % source.label, code=1)
    if args.pack is not None:
        return _run_pack(args, root, head, date, source)

    plan = plan_sync(root, source)
    slug = repo.repo_slug(root)
    total = len(plan["add"]) + len(plan["update"]) + len(plan["delete"]) + len(plan["merged"])

    print("template_sync: product %s, main at %s" % (slug or root, head[:12]))
    print("template_sync: template %s at %s" % (source.label, source.short))
    print("template_sync: %d added, %d updated, %d deleted, %d merged, %d unchanged template-owned file%s"
          % (len(plan["add"]), len(plan["update"]), len(plan["delete"]), len(plan["merged"]), plan["unchanged"],
             "" if plan["unchanged"] == 1 else "s"))
    seeded = set(plan["seeded"])
    for line in (_list("added", [p for p, _e in plan["add"] if p not in seeded])
                 + _list("seeded: product-owned from now on, later syncs never change them", plan["seeded"])
                 + _list("updated", [p for p, _e in plan["update"]])
                 + _list("deleted (the template removed them)", [p for p, _e in plan["delete"]])
                 + _list("merged", [p + (" (%s)" % plan["merged_info"][p] if p in plan["merged_info"] else "")
                                    for p, _m, _d in plan["merged"]])
                 + _list("held back for a second sync", plan["held"])
                 + _list("kept: only in this product, never in the template", plan["kept"])):
        print(line)
    for note in plan["notes"]:
        print("  note: " + note)
    if plan["excluded"]:
        print("  not synced, product-owned, %d file%s differ from the template: %s"
              % (len(plan["excluded"]), "" if len(plan["excluded"]) == 1 else "s", _grouped(plan["excluded"])))
    if plan["regenerated"]:
        print("  not copied, regenerated by scripts/gen_agents.sh, %d file%s differ from the template: %s"
              % (len(plan["regenerated"]), "" if len(plan["regenerated"]) == 1 else "s",
                 _grouped(plan["regenerated"])))

    if total == 0:
        print("template_sync: no change: every template-owned file already matches the template at %s; no branch "
              "written." % source.short)
        return 0
    wrote = False
    if args.dry_run:
        print("template_sync: dry run: no branch written, no file changed.")
    else:
        commit = _write_branch(root, source, plan, branch, _message(date, source, plan))
        switched = _git(root, ["checkout", "-q", branch], check=False).returncode == 0
        wrote = True
        print("template_sync: wrote branch %s at %s, one commit on main %s%s." % (
            branch, commit[:12], head[:12], "; switched to it" if switched else
            "; switch to it with: git switch %s" % branch))
    print("Next steps (no gh needed):")
    for line in _next_steps(plan, branch, slug, wrote):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
