#!/usr/bin/env python3
"""The weekly and the monthly business review (docs/CONTRACTS.md section 27.2).

A report is one Markdown file in reports/ with a fixed form, so that weeks compare:

    reports/wbr-<YYYY-MM-DD>.md   the weekly review of the run's Monday; it covers the 7 days before
    reports/mbr-<YYYY-MM>.md      the monthly review of the month it covers, written on the first
                                  Monday of the next month

    # WBR 2026-12-28              (or: # MBR 2026-11)

    Week: 2026-12-21 to 2026-12-27.    (or: Month: 2026-11.)

    ## Headline
    ...                           the ten sections of WBR_SECTIONS, in order, none missing, none added
    ## Control note
    <the fixed line of control_note()>

The monthly review holds the first nine sections for the month, then the seven of MBR_ADDED, then
the control note.

The number rule. A line that holds a number names its source: a file of this repository, in
backticks, on the same line. A number with no source is not written; the line says "not measured".
A number is a token that starts with a digit, after a sign or a currency sign, whatever follows the
digit: 120, 1,200.50, $40, 12%, 3/5, 10x, 7d, $8/month, 10-20%, 50+, 3:1. A currency sign before
a digit makes a number anywhere in a token (US$40), and so does a digit after a comparison sign
behind a letter (n=50, p<0.05). Not numbers: an ISO date or month, a time of day (16:00), a compound
word of digits, a hyphen and a word (7-day, 5-second, 3rd-party, 2026-w52), an id that starts with
a letter (B-2026w43-01, g28, T2, D7), a pull request reference (#12), anything in backticks, a link
target, and the marker of a numbered list. The rule errs on the side of asking for a source: a
token that starts with a digit and is none of these is a number.

The control note belongs to the controls: its section holds one fixed line that points at their
note on control-state, and nothing else. A doer writes the line as it is.

Pure functions; no git, no file system except through the `exists` callable of validate().
"""

import datetime
import re

__all__ = [
    "FOLDER", "WBR", "MBR", "WBR_SECTIONS", "MBR_ADDED", "MBR_SECTIONS", "NOT_MEASURED", "NONE", "PATH_RE",
    "MAX_LINES", "SENSE_SOURCE_RE", "CONTROL_MEMORY", "CONTROL_MEMORY_COPY", "kind_of", "report_id", "path_for",
    "sections_of", "is_first_monday", "covered_week", "covered_month", "title", "period_line", "control_note",
    "skeleton", "number_tokens", "sources", "split_sections", "number_lines", "validate", "local_source",
]

FOLDER = "reports"
WBR, MBR = "wbr", "mbr"
WBR_SECTIONS = ("Headline", "Funnel", "Bottleneck", "Decisions made without you", "Experiments", "Money",
                "Exceptions", "Next week", "Asks", "Control note")
MBR_ADDED = ("P&L", "Unit economics", "Retention", "Departments", "Forecast", "What we got wrong",
             "The mandate for next month")
MBR_SECTIONS = WBR_SECTIONS[:-1] + MBR_ADDED + WBR_SECTIONS[-1:]
NOT_MEASURED = "not measured"
NONE = "None."
# Two screens on a phone for the week; the month holds 17 sections.
MAX_LINES = {WBR: 120, MBR: 220}

PATH_RE = re.compile(r"^reports/(?:(wbr)-(\d{4}-\d{2}-\d{2})|(mbr)-(\d{4}-\d{2}))\.md\Z")
# The one source a report may cite from another branch: the Sense report of a date, while its pull
# request is open (the Sense run of the same Monday ends two hours before the review starts).
SENSE_SOURCE_RE = re.compile(r"^drafts/sense/(\d{4}-\d{2}-\d{2})\.md\Z")
# A control-owned memory section is cited by its path on control-state; a session reads its copy.
CONTROL_MEMORY = "control/memory/"
CONTROL_MEMORY_COPY = ".mkt/control-memory/"

_SOURCE_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_.-]+)*\.[a-z0-9]{2,5}\Z")
_BACKTICK = re.compile(r"`([^`\n]*)`")
_LINK_TARGET = re.compile(r"\]\([^)\n]*\)")
_URL = re.compile(r"https?://\S+")
_ISO_DATE = re.compile(r"(?<![0-9A-Za-z])\d{4}-\d{2}(?:-\d{2})?(?![0-9A-Za-z])")
_LIST_MARKER = re.compile(r"^\s*(?:\d{1,3}[.)]|[-*+])\s+")
_STRIP = "()[]{}<>,.;:!?\"'*_~"
# A number: a digit after any signs and at most one currency sign, whatever follows. The earlier form
# listed what may follow the digits, and so did not see $8/month, 10-20%, 50+ or 3:1.
_SIGNS = "+\\-\u2212\u2013\u2014~=\u2248\u2264\u2265"
_CURRENCY = "$\u20ac\u00a3\u00a5"
_NUMBER = re.compile(r"^[%s]*\d" % _SIGNS)
_TIME_OF_DAY = re.compile(r"^\d{1,2}:\d{2}(?::\d{2})?(?:[AaPp][Mm])?\Z")
# 7-day, 5-second, 24-hour, 2026-w52: digits, a hyphen and a word. Not a range (10-20) and not money ($8-a-month).
_COMPOUND = re.compile(r"^\d+(?:st|nd|rd|th)?-[A-Za-z][A-Za-z0-9-]*\Z")
_MONEY = re.compile(r"[%s]\d" % _CURRENCY)
# n=50, p<0.05, CI=95%: the value stands behind a comparison sign that follows a letter.
_SPLIT = re.compile(r"[\s|]+|(?<=[A-Za-z])[=<>\u2264\u2265\u2248]+")
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*\Z")
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*\Z")


def kind_of(path):
    """('wbr', '2026-12-28') or ('mbr', '2026-11') for a report path, else None. The date of a weekly
    review is a real Monday, the month of a monthly review is a real month."""
    m = PATH_RE.match(str(path or ""))
    if not m:
        return None
    if m.group(1):
        try:
            day = datetime.date.fromisoformat(m.group(2))
        except ValueError:
            return None
        return (WBR, m.group(2)) if day.weekday() == 0 else None
    month = int(m.group(4)[5:7])
    return (MBR, m.group(4)) if 1 <= month <= 12 and m.group(4)[:4] != "0000" else None


def report_id(path):
    """'wbr-2026-12-28' for reports/wbr-2026-12-28.md: the name of the control note too."""
    return str(path)[len(FOLDER) + 1:-3] if kind_of(path) else None


def path_for(kind, key):
    return "%s/%s-%s.md" % (FOLDER, kind, key)


def sections_of(kind):
    return MBR_SECTIONS if kind == MBR else WBR_SECTIONS


def is_first_monday(day):
    """True on the first Monday of a month: the day the monthly review is due."""
    return day.weekday() == 0 and day.day <= 7


def covered_week(monday):
    """(first day, last day) of the week a weekly review of this Monday covers: the 7 days before."""
    return monday - datetime.timedelta(days=7), monday - datetime.timedelta(days=1)


def covered_month(monday):
    """'2026-11' for a first Monday in December 2026: the month before."""
    last = monday.replace(day=1) - datetime.timedelta(days=1)
    return "%04d-%02d" % (last.year, last.month)


def title(kind, key):
    return "# %s %s" % (kind.upper(), key)


def period_line(kind, key):
    if kind == MBR:
        return "Month: %s." % key
    first, last = covered_week(datetime.date.fromisoformat(key))
    return "Week: %s to %s." % (first.isoformat(), last.isoformat())


def control_note(kind, key):
    """The one line of the Control note section. The controls write the note itself."""
    return ("The controls write this note after their check: `control/reports/%s-%s.md` on `control-state`. "
            "No doer writes it." % (kind, key))


def skeleton(kind, key):
    """The file as report-new writes it: title, period, every heading, and the control note line."""
    out = [title(kind, key), "", period_line(kind, key), ""]
    names = sections_of(kind)
    for name in names[:-1]:
        out += ["## " + name, "", ""]
    out += ["## " + names[-1], "", control_note(kind, key), ""]
    return "\n".join(out)


def _cleaned(line):
    line = _BACKTICK.sub(" ", line)
    line = _LINK_TARGET.sub("] ", line)
    line = _URL.sub(" ", line)
    line = _ISO_DATE.sub(" ", line)
    return _LIST_MARKER.sub("", line, count=1)


def number_tokens(line):
    """The numbers a line holds (module docstring), as written."""
    if _HEADING.match(line) or _TABLE_RULE.match(line):
        return []
    out = []
    for raw in _SPLIT.split(_cleaned(line)):
        token = raw.strip(_STRIP)
        if not token:
            continue
        if _MONEY.search(token):
            out.append(token)
        elif _NUMBER.match(token) and not _TIME_OF_DAY.match(token) and not _COMPOUND.match(token):
            out.append(token)
    return out


def sources(line):
    """The repository files a line names in backticks."""
    out = []
    for m in _BACKTICK.finditer(line):
        value = m.group(1).strip()
        if _SOURCE_RE.match(value) and ".." not in value.split("/") and value not in out:
            out.append(value)
    return out


def local_source(path):
    """Where a session finds a cited file: the copy of a control-owned section, else the path itself."""
    if path.startswith(CONTROL_MEMORY):
        return CONTROL_MEMORY_COPY + path[len(CONTROL_MEMORY):]
    return path


def split_sections(text):
    """(preamble lines, [(heading, first line number, body lines)]) by the ## headings. Line numbers
    count from 1."""
    pre, out, current = [], [], None
    for n, line in enumerate(text.split("\n"), 1):
        m = _HEADING.match(line)
        if m and len(m.group(1)) == 2:
            current = (m.group(2), n, [])
            out.append(current)
        elif current is None:
            pre.append((n, line))
        else:
            current[2].append((n, line))
    return pre, out


def number_lines(text, path):
    """[(line number, numbers, sources)] for every line of a report that holds a number: the lines the
    number rule is about, and the lines the report check judges (docs/CONTRACTS.md section 27.3). The
    control note line is never one: it names the controls' note, which no doer writes."""
    found = kind_of(path)
    note = control_note(*found) if found else None
    out = []
    for n, line in enumerate(text.split("\n"), 1):
        if line.strip() == note:
            continue
        numbers = number_tokens(line)
        if numbers:
            out.append((n, numbers, sources(line)))
    return out


def validate(text, path, exists=None, pii_scan=None):
    """[] when the text is a valid report for its path, else one error per finding.

    exists: a callable (repository path) -> bool for a cited file; None skips that check.
    pii_scan: a callable (text) -> findings, lib.pii.scan in the callers; None skips the scan.
    """
    found = kind_of(path)
    if found is None:
        return ["%s is not a report path: reports/wbr-<Monday as YYYY-MM-DD>.md or reports/mbr-<YYYY-MM>.md" % path]
    kind, key = found
    errors = []
    if "\r" in text or "\t" in text:
        errors.append("the file holds a tab or a carriage return")
    lines = text.split("\n")
    if len(lines) > MAX_LINES[kind] + 1:
        errors.append("the report has %d lines; the limit is %d" % (len(lines) - (1 if lines[-1] == "" else 0),
                                                                   MAX_LINES[kind]))
    pre, secs = split_sections(text)
    head = [line for _n, line in pre if line.strip()]
    if head[:1] != [title(kind, key)]:
        errors.append("line 1 must be: %s" % title(kind, key))
    if head[1:2] != [period_line(kind, key)]:
        errors.append("the line after the title must be: %s" % period_line(kind, key))
    if len(head) > 2:
        errors.append("nothing stands between the period line and the first section")
    for n, line in enumerate(lines, 1):
        m = _HEADING.match(line)
        if m and len(m.group(1)) == 1 and n != 1:
            errors.append("line %d: a second title; a report has one" % n)
    want = list(sections_of(kind))
    got = [name for name, _n, _body in secs]
    if got != want:
        missing = [s for s in want if s not in got]
        extra = [s for s in got if s not in want]
        if missing:
            errors.append("missing section%s: %s" % ("" if len(missing) == 1 else "s", ", ".join(missing)))
        if extra:
            errors.append("unknown section%s: %s" % ("" if len(extra) == 1 else "s", ", ".join(extra)))
        if not missing and not extra:
            errors.append("the sections are out of order or doubled; the order is: %s" % ", ".join(want))
    for name, first, body in secs:
        filled = [(n, line) for n, line in body if line.strip()]
        if name == want[-1]:
            if [line for _n, line in filled] != [control_note(kind, key)]:
                errors.append("line %d: the Control note section holds exactly this line: %s"
                              % (first, control_note(kind, key)))
            continue
        if not filled:
            errors.append("line %d: section %s is empty; write %s when nothing applies" % (first, name, NONE))
    note = control_note(kind, key)
    numbered = dict((n, numbers) for n, numbers, _named in number_lines(text, path))
    for n, line in enumerate(lines, 1):
        if line.strip() == note:
            continue            # it names the controls' note, which no doer writes
        numbers = numbered.get(n)
        named = sources(line)
        if numbers and not named:
            errors.append("line %d holds a number (%s) and names no source file: name the file in backticks on "
                          "that line, or write %s" % (n, numbers[0], NOT_MEASURED))
        if exists is not None:
            for src in named:
                if not exists(src):
                    errors.append("line %d names `%s`, which is not a file of this repository" % (n, src))
    if pii_scan is not None:
        for f in pii_scan(text):
            errors.append("line %d: the PII scan found a match (%s); a report holds pseudonymized ids only"
                          % (f["line"], f["kind"]))
    return errors
