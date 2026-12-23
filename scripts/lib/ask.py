"""An ask: asks/<ask_id>.md, one item of the owner's queue (docs/CONTRACTS.md section 29, "Asks").

Only three kinds of item reach the owner: a budget, a tool, or an action only a human may take. The
head of a department writes each one as a file. The file states the exact change that the owner's
approval makes, so nothing is approved that the owner did not read: for the mandate, the settings of
lib/mandate.py, one a line; for the lane registry, the four values scripts/new_lane.sh takes.
An ask approves nothing by itself. Merged, it waits in the queue; with no answer by its `expires`
date nothing runs. Only the owner's own pull request changes the mandate or the registry.

validate_text(text, ask_id, root=None, mandate_text=None, departments=None) returns a list of errors;
an empty list means the ask is valid. Errors name keys, sections and rules, never the file's text.

Front matter (flat `key: value`, as in briefs), every key required, no other key:

    ask_id                     A-<YYYY>w<WW>-<NN>; it is the file name
    kind                       budget, tools or human-only
    from_agent                 the head of `department`
    department                 a department id of design/spec.json
    target                     mandate (policy/mandate.yaml), lanes (policy/lanes.yaml) or none
    expected_net_revenue_usd   a whole number of USD for the 28 days after the change, or unknown
    cost_usd                   a whole number of USD a month that the change adds
    expires                    YYYY-MM-DD: with no answer by the end of that day, nothing runs
    prepared                   none, or a file under actions/ or drafts/ that the owner acts with

Sections, in this order, none empty: ask, change, expected_net_revenue, cost, risk, undo, no_answer.
`change` holds the exact change: with target mandate, one setting a line (`departments.marketing.mode = B`)
that the mandate accepts; with target lanes, the four lines of one lane; with target none, the steps
in words. A human-only ask has target none. The whole file passes the PII scan.

Standard library only.
"""

import datetime
import os
import posixpath
import re

from . import mandate, miniyaml, pii, spec
from .cards import sections, split_front_matter

__all__ = ["FOLDER", "ASK_ID_RE", "KEYS", "SECTIONS", "KINDS", "TARGETS", "KIND_TARGETS", "LANE_KEYS", "MAX_CHARS",
           "MAX_SETTINGS", "MAX_DAYS", "UNKNOWN", "ask_path", "path_ask_id", "heads", "settings_of",
           "lane_change", "validate_text", "validate_file"]

FOLDER = "asks"
ASK_ID_RE = re.compile(r"^A-\d{4}w\d{2}-\d{2}\Z")
KEYS = ("ask_id", "kind", "from_agent", "department", "target", "expected_net_revenue_usd", "cost_usd",
        "expires", "prepared")
SECTIONS = ("ask", "change", "expected_net_revenue", "cost", "risk", "undo", "no_answer")
KINDS = ("budget", "tools", "human-only")
TARGETS = ("mandate", "lanes", "none")
# What each kind may change: a budget ask an envelope of the mandate (a cap of the intake is `none`,
# in words); a tools ask the mandate (a ceiling), the lane registry, or nothing a file holds (a key,
# a scope, a network host, a data source, a department); a human-only ask changes no file.
KIND_TARGETS = {"budget": ("mandate", "none"), "tools": ("mandate", "lanes", "none"), "human-only": ("none",)}
# The values of one lane in policy/lanes.yaml that scripts/new_lane.sh takes.
LANE_KEYS = ("adapter", "agents", "channel", "undo")
UNKNOWN = "unknown"
MAX_CHARS = 20000
MAX_SETTINGS = 20
# An ask waits at most this many days: `expires` lies no further from the day the ask is added.
MAX_DAYS = 90

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}\Z")
_USD = re.compile(r"^(?:0|[1-9]\d{0,8})\Z")
_PREPARED = re.compile(r"^(?:actions|drafts)/[A-Za-z0-9._/-]{1,200}\Z")
_LANE_SETTING = re.compile(r"^\s*lanes\.([a-z0-9:\-]+)\.([a-z_]+)\s*=\s*([A-Za-z0-9._,:\-]*)\s*\Z")


def ask_path(ask_id):
    return "%s/%s.md" % (FOLDER, ask_id)


def path_ask_id(path):
    """The ask id a path names, or None when the path is not asks/<ask_id>.md."""
    if not isinstance(path, str) or not path.startswith(FOLDER + "/") or not path.endswith(".md"):
        return None
    stem = path[len(FOLDER) + 1:-3]
    return stem if ASK_ID_RE.match(stem) else None


def heads(root=None, pack=None):
    """{department id: head agent id} from design/spec.json."""
    out = {}
    for d in spec.departments(root, pack):
        if isinstance(d.get("id"), str) and isinstance(d.get("head"), str):
            out[d["id"]] = d["head"]
    return out


def _lines(section_text):
    return [ln.strip() for ln in (section_text or "").splitlines() if ln.strip()]


def settings_of(change_text):
    """The settings of a `change` section with target mandate: [(path parts, value)]. Raises
    mandate.MandateError when a line is not a setting, when there is none, or when there are too many."""
    lines = _lines(change_text)
    if not lines:
        raise mandate.MandateError([("setting", "change", "no setting")])
    if len(lines) > MAX_SETTINGS:
        raise mandate.MandateError([("setting", "change", "more than %d settings" % MAX_SETTINGS)])
    return [mandate.parse_setting(ln) for ln in lines]


def lane_change(change_text):
    """(lane id, {key: value}) of a `change` section with target lanes: the four lines of one lane.
    Raises ValueError with a content-free message."""
    lines = _lines(change_text)
    lane, values = None, {}
    for ln in lines:
        m = _LANE_SETTING.match(ln)
        if not m:
            raise ValueError("a line is not `lanes.<lane id>.<key> = <value>`")
        if lane is not None and m.group(1) != lane:
            raise ValueError("an ask opens one lane; the lines name more than one")
        lane = m.group(1)
        if m.group(2) not in LANE_KEYS:
            raise ValueError("a key is not one of %s" % ", ".join(LANE_KEYS))
        if m.group(2) in values:
            raise ValueError("a key is set twice")
        if not m.group(3):
            raise ValueError("a value is empty")
        values[m.group(2)] = m.group(3)
    if lane is None or sorted(values) != sorted(LANE_KEYS):
        raise ValueError("the change must set %s of one lane, one a line" % ", ".join(LANE_KEYS))
    if not mandate.LANE_ID_RE.match(lane):
        raise ValueError("the lane id is not <tool slug>:<scope slug>")
    if values["undo"] not in ("yes", "no"):
        raise ValueError("undo must be yes or no")
    return lane, values


def validate_text(text, ask_id, root=None, mandate_text=None, departments=None, today=None):
    """The errors of one ask for ask_id (the file name's id).

    root: a folder that holds the repository's files (the working tree or the head commit's files)
    for the spec and the `prepared` file; None skips the file check. mandate_text: the text of
    policy/mandate.yaml the settings are applied to; None skips that check (the settings are still
    read). departments: the department ids the mandate must name (default: those of the spec).
    today: a date; with it, `expires` may not lie before it or more than MAX_DAYS after it."""
    errors = []
    if not isinstance(text, str):
        return ["the ask is not text"]
    if len(text) > MAX_CHARS:
        errors.append("the ask is longer than %d characters" % MAX_CHARS)
    try:
        fm_text, body = split_front_matter(text)
        fm = miniyaml.loads(fm_text)
    except (ValueError, miniyaml.MiniYamlError):
        return errors + ["the front matter does not parse (flat key: value lines between --- lines)"]
    if not isinstance(fm, dict):
        return errors + ["the front matter does not parse (flat key: value lines between --- lines)"]
    if [k for k in fm if k not in KEYS]:
        errors.append("unknown front matter keys (names withheld; only the ask keys are allowed)")
    for k in KEYS:
        if not isinstance(fm.get(k), str) or not fm.get(k).strip():
            errors.append("front matter key '%s' is missing or empty" % k)
    if errors:
        return errors
    v = dict((k, fm[k].strip()) for k in KEYS)

    if not ASK_ID_RE.match(ask_id or ""):
        errors.append("the file name is not <ask_id>.md, A-<YYYY>w<WW>-<NN>")
    if v["ask_id"] != ask_id:
        errors.append("ask_id must be the id of the file name")
    if v["kind"] not in KINDS:
        errors.append("kind must be one of %s" % ", ".join(KINDS))
    if v["target"] not in TARGETS:
        errors.append("target must be one of %s" % ", ".join(TARGETS))
    elif v["kind"] in KINDS and v["target"] not in KIND_TARGETS[v["kind"]]:
        errors.append("an ask of this kind has the target %s" % " or ".join(KIND_TARGETS[v["kind"]]))
    try:
        by_department = heads(root)
    except (OSError, KeyError, TypeError, ValueError):
        by_department = None
    if by_department is None:
        errors.append("department cannot be checked: the design spec cannot be read")
    elif v["department"] not in by_department:
        errors.append("department is not a department id of the design spec")
    elif v["from_agent"] != by_department[v["department"]]:
        errors.append("from_agent must be the head of the department the ask names")
    if v["expected_net_revenue_usd"] != UNKNOWN and not _USD.match(v["expected_net_revenue_usd"]):
        errors.append("expected_net_revenue_usd must be a whole number of USD, or %s" % UNKNOWN)
    if not _USD.match(v["cost_usd"]):
        errors.append("cost_usd must be a whole number of USD a month, 0 or more")
    expires = None
    if not _DATE.match(v["expires"]):
        errors.append("expires must be YYYY-MM-DD")
    else:
        try:
            expires = datetime.date(int(v["expires"][:4]), int(v["expires"][5:7]), int(v["expires"][8:10]))
        except ValueError:
            errors.append("expires is not a real date")
    if expires is not None and today is not None:
        if expires < today:
            errors.append("expires lies in the past: an ask that has expired asks nothing")
        elif (expires - today).days > MAX_DAYS:
            errors.append("expires lies more than %d days ahead" % MAX_DAYS)
    if v["prepared"] != "none":
        src = v["prepared"]
        norm = posixpath.normpath(src)
        if not _PREPARED.match(src) or norm != src or ".." in src.split("/"):
            errors.append("prepared must be none or a path under actions/ or drafts/")
        elif root is not None and not os.path.isfile(os.path.join(root, *src.split("/"))):
            errors.append("prepared names a file that does not exist")

    found = sections(body)
    order = [name for name in found if name in SECTIONS]
    for name in SECTIONS:
        if name not in found:
            errors.append("missing section '## %s'" % name)
        elif not found[name]:
            errors.append("empty section '## %s'" % name)
    if all(name in found for name in SECTIONS) and order != list(SECTIONS):
        errors.append("the sections are not in the order %s" % ", ".join(SECTIONS))
    if any(name not in SECTIONS for name in found):
        errors.append("unknown sections (names withheld; only the ask sections are allowed)")

    change = found.get("change")
    if change and v["target"] == "mandate":
        errors.extend(_mandate_change_errors(change, root, mandate_text, departments))
    elif change and v["target"] == "lanes":
        try:
            lane_change(change)
        except ValueError as e:
            errors.append("change: %s" % e)
    if pii.scan(text):
        errors.append("the ask fails the PII scan: pseudonymized ids only")
    return errors


def _mandate_change_errors(change, root, mandate_text, departments):
    """The settings parse, and applied to the mandate they give a mandate whose form holds."""
    try:
        settings = settings_of(change)
    except mandate.MandateError as e:
        return ["change: %s (%s)" % (detail, where) for _rule, where, detail in e.errors]
    if mandate_text is None:
        return []
    if departments is None:
        departments = mandate.department_ids(root)
    try:
        data = mandate.parse(mandate_text)
    except mandate.MandateError:
        return ["change: %s does not parse, so no change to it can be checked" % mandate.PATH]
    if mandate.validate(data, departments):
        return ["change: %s is not valid as it stands, so no change to it can be checked" % mandate.PATH]
    try:
        after = mandate.apply_settings(data, settings)
    except mandate.MandateError as e:
        return ["change: %s (%s)" % (detail, where) for _rule, where, detail in e.errors]
    if after == data:
        return ["change: the settings change nothing in %s" % mandate.PATH]
    return ["change: the mandate would break rule %s at %s: %s" % e for e in mandate.validate(after, departments)]


def validate_file(path, root=None, today=None):
    """Validate an ask file of a checkout. root: the repository (for the spec, the mandate and
    the `prepared` file)."""
    rel = path.replace(os.sep, "/")
    if root is not None:
        rel_root = os.path.relpath(os.path.abspath(path), os.path.abspath(root)).replace(os.sep, "/")
        if not rel_root.startswith(".."):
            rel = rel_root
    aid = path_ask_id(rel)
    if aid is None:
        return ["the path must be %s/<ask_id>.md, A-<YYYY>w<WW>-<NN>" % FOLDER]
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError):
        return ["the file cannot be read as UTF-8 text"]
    mandate_text = None
    if root is not None:
        try:
            with open(os.path.join(root, *mandate.PATH.split("/")), encoding="utf-8") as f:
                mandate_text = f.read()
        except (OSError, UnicodeDecodeError):
            mandate_text = None
    return validate_text(text, aid, root=root, mandate_text=mandate_text, today=today)
