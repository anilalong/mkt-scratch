"""A directive: directives/<YYYY-MM-DD>-<n>.md, the owner's wish in the owner's words
(docs/CONTRACTS.md section 27.4).

The owner talks to the head of a department in a talk session (the routines `talk-office` and
`talk-marketing`). When the owner states a wish for the department, the session writes it down as one
file and opens one pull request with the label `directive`. Merged, the directive is open until a
weekly plan answers it under `## Directives`: planned, declined with a reason, or sent to the owner's
queue. A plan that leaves an open directive unanswered fails `scripts/card.sh brief-check`.

validate_text(text, directive_id, routines=None) returns a list of errors; an empty list means the
directive is valid. Errors name keys, sections and rules, never the file's text.

Front matter (flat `key: value`, as in briefs), every key required, no other key:

    directive_id   <YYYY-MM-DD>-<n>, n from 1 to 99; it is the file name
    date           the date of the talk, the date in the id
    routine        the talk routine the owner spoke in (a routine of the pack named talk or talk-<name>)
    to             the head the owner spoke to: that routine's main role

One section, `## wish`, not empty: the wish, at most MAX_WISH_LINES lines. The whole file has at
most MAX_CHARS characters and passes the PII scan (no email address, phone number or card number; a
name is replaced by a role in the talk, which no scan can check).

Answers. A weekly plan answers a directive with one line under `## Directives`:

    - 2026-12-28-1: planned, B-2026w53-02
    - 2026-12-28-2: declined, <the reason>
    - 2026-12-29-1: queued, <what waits for the owner>

`planned` names one or more brief ids of that plan. A section with no directive to answer holds `None.`.

Standard library only.
"""

import datetime
import re

from . import miniyaml, pii
from .cards import sections, split_front_matter

__all__ = ["FOLDER", "DIRECTIVE_ID_RE", "KEYS", "SECTION", "ANSWERS", "ANSWER_SECTION", "MAX_CHARS",
           "MAX_WISH_LINES", "MAX_PER_DAY", "directive_path", "path_directive_id", "id_date", "id_number",
           "skeleton", "validate_text", "answers", "answer_errors", "planned_briefs", "unanswered", "next_number"]

FOLDER = "directives"
DIRECTIVE_ID_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-([1-9]\d?)\Z")
KEYS = ("directive_id", "date", "routine", "to")
SECTION = "wish"
# How a plan answers a directive, and the section of the plan that holds the answers.
ANSWERS = ("planned", "declined", "queued")
ANSWER_SECTION = "directives"
MAX_CHARS = 6000
MAX_WISH_LINES = 60
MAX_PER_DAY = 99

_ROUTINE = re.compile(r"^talk(?:-[a-z0-9]+)*\Z")
_AGENT = re.compile(r"^[a-z][a-z0-9_]{1,63}\Z")
_ANSWER_LINE = re.compile(r"^-\s+(\d{4}-\d{2}-\d{2}-[1-9]\d?):\s+([a-z]+)(?:,\s*(.*?))?\s*\Z")
_BRIEF_ID = re.compile(r"[A-Z]-\d{4}w\d{2}-\d{2}")
_NONE = re.compile(r"^none\.?\Z", re.I)


def directive_path(directive_id, pack=None):
    """directives/<directive_id>.md, under the pack's root."""
    folder = pack.path(FOLDER) if pack is not None else FOLDER
    return "%s/%s.md" % (folder, directive_id)


def path_directive_id(path):
    """The id a path names (its file name without .md), or None when the name is not an id."""
    name = str(path).replace("\\", "/").rsplit("/", 1)[-1]
    if not name.endswith(".md"):
        return None
    stem = name[:-len(".md")]
    return stem if DIRECTIVE_ID_RE.match(stem) else None


def id_date(directive_id):
    """The date an id names, as a date, or None when the id or its date is not valid."""
    m = DIRECTIVE_ID_RE.match(str(directive_id or ""))
    if not m:
        return None
    try:
        return datetime.date.fromisoformat(m.group(1))
    except ValueError:
        return None


def id_number(directive_id):
    """The number of an id (the n of <date>-<n>), or None."""
    m = DIRECTIVE_ID_RE.match(str(directive_id or ""))
    return int(m.group(2)) if m else None


def skeleton(directive_id, routine, to):
    """The file of a directive with an empty wish, for the session to fill."""
    date = directive_id.rsplit("-", 1)[0]
    return ("---\ndirective_id: %s\ndate: %s\nroutine: %s\nto: %s\n---\n\n## wish\n\n"
            % (directive_id, date, routine, to))


def validate_text(text, directive_id, routines=None):
    """The errors of one directive for directive_id (the file name's id).

    routines: {talk routine name: main role} of the pack, to check `routine` and `to` against; None
    checks their form only."""
    errors = []
    if not isinstance(text, str):
        return ["the directive is not text"]
    if len(text) > MAX_CHARS:
        errors.append("the directive is longer than %d characters" % MAX_CHARS)
    try:
        fm_text, body = split_front_matter(text)
        fm = miniyaml.loads(fm_text)
    except (ValueError, miniyaml.MiniYamlError):
        return errors + ["the front matter does not parse (flat key: value lines between --- lines)"]
    if not isinstance(fm, dict):
        return errors + ["the front matter does not parse (flat key: value lines between --- lines)"]
    if [k for k in fm if k not in KEYS]:
        errors.append("unknown front matter keys (names withheld; only the directive keys are allowed)")
    for k in KEYS:
        if not isinstance(fm.get(k), str) or not fm.get(k).strip():
            errors.append("front matter key '%s' is missing or empty" % k)
    if errors:
        return errors
    v = dict((k, fm[k].strip()) for k in KEYS)

    if id_date(directive_id) is None:
        errors.append("the file name is not <directive_id>.md, <YYYY-MM-DD>-<n> with a real date and n from 1 to %d"
                      % MAX_PER_DAY)
    if v["directive_id"] != directive_id:
        errors.append("directive_id must be the id of the file name")
    if directive_id and v["date"] != str(directive_id).rsplit("-", 1)[0]:
        errors.append("date must be the date of the directive_id")
    if not _ROUTINE.match(v["routine"]):
        errors.append("routine must be a talk routine (talk or talk-<name>)")
    elif routines is not None and v["routine"] not in routines:
        errors.append("routine is not a talk routine of this pack")
    if not _AGENT.match(v["to"]):
        errors.append("to must be an agent id")
    elif routines is not None and v["routine"] in routines and routines[v["routine"]] != v["to"]:
        errors.append("to must be the main role of the routine")

    found = sections(body)
    extra = [name for name in found if name != SECTION]
    if extra:
        errors.append("a directive has one section, ## %s (other headings withheld)" % SECTION)
    if body.strip() and not body.lstrip().startswith("## "):
        errors.append("text before the section ## %s" % SECTION)
    wish = found.get(SECTION)
    if wish is None:
        errors.append("section ## %s is missing" % SECTION)
    elif not wish.strip() or _NONE.match(wish.strip()):
        errors.append("section ## %s is empty" % SECTION)
    elif len(wish.splitlines()) > MAX_WISH_LINES:
        errors.append("section ## %s is longer than %d lines" % (SECTION, MAX_WISH_LINES))
    if "\0" in text or any(ord(c) < 32 and c not in "\n\t" for c in text):
        errors.append("the directive holds a control character")

    hits = pii.scan(text)
    if hits:
        kinds = ", ".join(sorted(set(h["kind"] for h in hits)))
        errors.append("PII (%s) at %d place(s), first at line %d; write a role, not a person's details"
                      % (kinds, len(hits), hits[0]["line"]))
    return errors


def _answer_lines(plan_text):
    """The lines of the plan's `## Directives` section, or None when the plan has no such section."""
    body = plan_text
    try:
        _fm, body = split_front_matter(plan_text)
    except ValueError:
        pass
    found = sections(body)
    if ANSWER_SECTION not in found:
        return None
    return [line.rstrip() for line in found[ANSWER_SECTION].splitlines() if line.strip()]


def answers(plan_text):
    """{directive_id: (answer, detail)} of the well-formed answer lines of a plan. A plan without the
    section, or a line in another form, answers nothing."""
    out = {}
    for line in _answer_lines(plan_text or "") or []:
        m = _ANSWER_LINE.match(line)
        if not m or m.group(2) not in ANSWERS or m.group(1) in out:
            continue
        detail = (m.group(3) or "").strip()
        if not detail:
            continue
        if m.group(2) == "planned" and not _BRIEF_ID.search(detail):
            continue
        out[m.group(1)] = (m.group(2), detail)
    return out


def answer_errors(plan_text):
    """The errors in the form of a plan's `## Directives` section (an empty list for a plan without it)."""
    lines = _answer_lines(plan_text or "")
    if lines is None:
        return []
    errors, seen = [], []
    for n, line in enumerate(lines, 1):
        if _NONE.match(line.strip()):
            continue
        m = _ANSWER_LINE.match(line)
        if not m:
            errors.append("## Directives line %d is not `- <directive_id>: planned|declined|queued, <detail>`" % n)
            continue
        did, word, detail = m.group(1), m.group(2), (m.group(3) or "").strip()
        if did in seen:
            errors.append("## Directives answers %s twice" % did)
        seen.append(did)
        if word not in ANSWERS:
            errors.append("## Directives line %d: the answer is one of %s" % (n, ", ".join(ANSWERS)))
        elif not detail:
            errors.append("## Directives line %d: %s needs %s after the comma"
                          % (n, word, "a brief id" if word == "planned" else "a reason"))
        elif word == "planned" and not _BRIEF_ID.search(detail):
            errors.append("## Directives line %d: planned names the brief id of the work" % n)
    return errors


def planned_briefs(plan_text):
    """{directive_id: [brief ids]} of the `planned` answers of a plan."""
    return dict((did, _BRIEF_ID.findall(detail)) for did, (word, detail) in answers(plan_text).items()
                if word == "planned")


def unanswered(open_ids, plan_text):
    """The ids of open_ids that the plan does not answer, in order."""
    got = answers(plan_text or "")
    return [d for d in open_ids if d not in got]


def next_number(date, taken_ids):
    """The next free number for a date (a str, YYYY-MM-DD): one above the highest number among
    taken_ids of that date, or None when the day is full."""
    used = [id_number(d) for d in taken_ids if DIRECTIVE_ID_RE.match(str(d)) and str(d).rsplit("-", 1)[0] == date]
    n = max(used) + 1 if used else 1
    return n if n <= MAX_PER_DAY else None
