"""The mandate: policy/mandate.yaml, the one file the owner approves (docs/CONTRACTS.md section 29).

The mandate says, for each department, who approves its work (the mode), and the limits the
department works inside: its envelope of paid spend and agent cost, its headcount, the classes of
work the controls may approve and the agent level each class needs, the ceiling an agent may reach
without the owner, and two limits of the circuit breakers. It changes only by an owner pull request,
so a change to it is the owner's approval. The required check `mandate-check` reads every change.

    schema       1
    objective    period, net_revenue_target_usd and five limits on the counter-metrics
    limits       overturn_rate_max_pct, check_in_days
    ceiling      the highest level an agent reaches without the owner: L0, L1 or L2
    departments  one row for each department of design/spec.json: id, mode, headcount, paid_usd, agent_usd
    delegation   one row for each class of work the controls may approve: class, level
    lanes        one row for each lane with its own ceiling or envelope: id, ceiling, paid_usd

The file is in the subset of lib/miniyaml.py. An empty value means "not set": the rule of today
applies (the cap of the spec, the number of the guardrail row, no envelope of its own).

Fail closed. load() never raises. A file that is missing, does not parse or breaks any rule of
validate() gives the closed mandate: mode A for every department, nothing delegated, ceiling L0, no
lane, no number. Mode A is the behaviour before the mandate: the owner approves everything. A reader
therefore never needs its own error handling to stay safe: it asks mode(), delegation_level() and
ceiling(), and an unreadable mandate answers A, None and L0.

What the code of a release supports is narrower than the form: MODE_MAX and CEILING_MAX name the
highest mode and ceiling that are built. A mandate above them is invalid, so it is closed too.

A change to the form takes two pull requests, as for the agent files (section 29, "A change to the
form"): mandate-check validates the file with the code of the base commit.

Standard library only. Every message names keys, ids and rules, never a value of the file.
"""

import copy
import os
import re

from . import miniyaml, spec

__all__ = [
    "PATH", "SCHEMAS", "SCHEMA", "MODES", "MODE_MAX", "LEVELS", "CEILING_MAX", "CLASSES", "TOP_KEYS",
    "OBJECTIVE_KEYS", "LIMIT_KEYS", "DEPARTMENT_KEYS", "DELEGATION_KEYS", "LANE_KEYS", "PHASE_CAP_MAX",
    "CHECK_IN_DAYS_MAX", "DEFAULT_LIMITS", "MandateError", "Mandate", "parse", "validate", "default_data",
    "render", "closed", "load_text", "load", "department_ids", "mode_allows", "cross_errors", "caps_of",
    "lane_ids", "parse_setting", "apply_settings", "SETTING_RE", "LANE_ID_RE", "REMOVE",
]

PATH = "policy/mandate.yaml"

# The forms of the file this code reads. A number it does not know is an error, never an older form.
SCHEMAS = (1,)
SCHEMA = 1

# Who approves (docs/CONTRACTS.md section 29): A the owner, as before the mandate; B the controls
# approve internal work; C mode B and live actions on named lanes; D mode C and spend inside the
# envelope. MODE_MAX is the highest mode the code of this release supports: B opens in R3, C in R4
# and D in R6. A mandate that names a higher mode is invalid.
MODES = ("A", "B", "C", "D")
MODE_MAX = "B"

# The ladder a doer climbs (scripts/control/ladder.py: a doer is never promoted to L3). A ceiling and
# the level a class needs are on it. CEILING_MAX is the highest ceiling of this release: L1 in R3,
# L2 for a lane in R4.
LEVELS = ("L0", "L1", "L2")
CEILING_MAX = "L1"

# The classes of work a delegation row may name: the classes of a pull request (section 29, "Work
# classes") without `owner`, which is never delegated. All seven are internal work, which mode B
# covers; a live or a spend class arrives with mode C and mode D.
CLASSES = ("plan", "brief", "memory", "draft", "report", "directive", "claim-fact")
_MODE_CLASSES = {"A": (), "B": CLASSES, "C": CLASSES, "D": CLASSES}

TOP_KEYS = ("schema", "objective", "limits", "ceiling", "departments", "delegation", "lanes")
OBJECTIVE_KEYS = ("period", "net_revenue_target_usd", "refund_rate_max_pct", "unsubscribe_rate_max_pct",
                  "complaint_rate_max_pct", "store_rating_min", "retention_min_pct")
LIMIT_KEYS = ("overturn_rate_max_pct", "check_in_days")
DEPARTMENT_KEYS = ("id", "mode", "headcount", "paid_usd", "agent_usd")
DELEGATION_KEYS = ("class", "level")
LANE_KEYS = ("id", "ceiling", "paid_usd")

# The limits the template ships: the overturn rate of the R3 gate and the check-in window of
# decision 10 (docs/decisions/autonomous-workforce.md). Nothing reads them before package 3.8.
DEFAULT_LIMITS = {"overturn_rate_max_pct": "5", "check_in_days": "10"}
CHECK_IN_DAYS_MAX = 30
# A department with no cap of its own in the rollout (marketing) counts toward the phase cap of the
# enable-list check, 12, 25, then 30. Its headcount in the mandate is at most the last of them.
PHASE_CAP_MAX = 30

_USD = re.compile(r"^(?:0|[1-9]\d{0,8})\Z")
_COUNT = re.compile(r"^(?:0|[1-9]\d{0,3})\Z")
_PCT = re.compile(r"^(?:0|[1-9]\d{0,2})(?:\.\d{1,2})?\Z")
_RATING = re.compile(r"^[1-5](?:\.\d)?\Z")
_PERIOD = re.compile(r"^\d{4}-(?:0[1-9]|1[0-2])\Z")
_DEPARTMENT = re.compile(r"^[a-z][a-z0-9_]{0,39}\Z")
# A lane id: <tool slug>:<scope slug> (docs/CONTRACTS.md section 19). It holds no dot, so a setting
# path can name it.
LANE_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*:[a-z0-9]+(?:-[a-z0-9]+)*\Z")
_KEY_LINE = re.compile(r"^([A-Za-z0-9_][A-Za-z0-9_.\-]*):")


class MandateError(ValueError):
    """The text is not a mandate, or a setting cannot be applied. `errors` is a list of
    (rule, where, detail); no part holds a value of the file."""

    def __init__(self, errors):
        self.errors = [tuple(e) for e in errors]
        ValueError.__init__(self, "; ".join("%s %s: %s" % e for e in self.errors) or "invalid mandate")


def _line_only(err):
    m = re.match(r"^line (\d+)", str(err))
    return ("line %s" % m.group(1)) if m else "unreadable"


def parse(text):
    """The file's data as lib/miniyaml.py reads it. Raises MandateError (rule `parse`) when the text
    is not in the subset or is not a map."""
    if not isinstance(text, str):
        raise MandateError([("parse", PATH, "the file is not text")])
    try:
        data = miniyaml.loads(text)
    except miniyaml.MiniYamlError as e:
        raise MandateError([("parse", PATH, "the file does not parse (%s)" % _line_only(e))])
    return data


def _is_text(value):
    return isinstance(value, str)


def _pct_ok(value):
    return bool(_PCT.match(value)) and float(value) <= 100.0


def _flat_map(data, key, keys, errors):
    """The map under a top-level key, with exactly these keys and text values; {} after an error."""
    value = data.get(key)
    if not isinstance(value, dict):
        errors.append(("schema", key, "must be a map with the keys %s" % ", ".join(keys)))
        return {}
    ok = True
    for k in value:
        if k not in keys:
            errors.append(("schema", "%s.%s" % (key, k), "unknown key"))
            ok = False
    for k in keys:
        if k not in value:
            errors.append(("schema", "%s.%s" % (key, k), "the key is missing"))
            ok = False
        elif not _is_text(value[k]):
            errors.append(("schema", "%s.%s" % (key, k), "must be one single-line value"))
            ok = False
    return value if ok else {}


def _rows(data, key, keys, ident, errors):
    """The list of flat maps under a top-level key: each row has exactly these keys, text values, and
    no id twice. Rows with an error are left out."""
    value = data.get(key)
    if value == "":
        errors.append(("schema", key, "must be a list; write [] for an empty one"))
        return []
    if not isinstance(value, list):
        errors.append(("schema", key, "must be a list of rows with the keys %s" % ", ".join(keys)))
        return []
    rows, seen = [], set()
    for n, row in enumerate(value, 1):
        where = "%s[%d]" % (key, n)
        if not isinstance(row, dict):
            errors.append(("schema", where, "must be a row with the keys %s" % ", ".join(keys)))
            continue
        bad = False
        for k in row:
            if k not in keys:
                errors.append(("schema", "%s.%s" % (where, k), "unknown key"))
                bad = True
        for k in keys:
            if k not in row:
                errors.append(("schema", "%s.%s" % (where, k), "the key is missing"))
                bad = True
            elif not _is_text(row[k]):
                errors.append(("schema", "%s.%s" % (where, k), "must be one single-line value"))
                bad = True
        if bad:
            continue
        if row[ident] in seen:
            errors.append(("schema", where, "the %s of this row is named twice" % ident))
            continue
        seen.add(row[ident])
        rows.append(row)
    return rows


def validate(data, departments=None):
    """The errors of a parsed mandate, as (rule, where, detail). An empty list means the form holds.

    Rules: `schema` (keys, value forms), `mode` (a mode of MODES, at most MODE_MAX), `ceiling` (a
    level of LEVELS, at most CEILING_MAX), `delegation` (a class of CLASSES with a level of LEVELS),
    `department` (with departments, the ids of the spec: each one once and no other).
    The rules that need another file (the intake caps, the caps of the spec, the lane registry) are
    cross_errors()."""
    errors = []
    if not isinstance(data, dict):
        return [("schema", PATH, "the file must be a map of the keys %s" % ", ".join(TOP_KEYS))]
    for key in data:
        if key not in TOP_KEYS:
            errors.append(("schema", key, "unknown key"))
    for key in TOP_KEYS:
        if key not in data:
            errors.append(("schema", key, "the key is missing"))
    if errors:
        return errors

    schema = data["schema"]
    if not _is_text(schema) or not schema.isdigit() or int(schema) not in SCHEMAS:
        errors.append(("schema", "schema", "must be one of %s: a form this code does not know is never read as "
                                           "an older one" % ", ".join(str(n) for n in SCHEMAS)))
        return errors

    objective = _flat_map(data, "objective", OBJECTIVE_KEYS, errors)
    if objective:
        if objective["period"] and not _PERIOD.match(objective["period"]):
            errors.append(("schema", "objective.period", "must be empty or a month, YYYY-MM"))
        if objective["net_revenue_target_usd"] and not _USD.match(objective["net_revenue_target_usd"]):
            errors.append(("schema", "objective.net_revenue_target_usd", "must be empty or a whole number of USD"))
        if objective["net_revenue_target_usd"] and not objective["period"]:
            errors.append(("schema", "objective.period", "a target needs the month it is for"))
        for k in ("refund_rate_max_pct", "unsubscribe_rate_max_pct", "complaint_rate_max_pct", "retention_min_pct"):
            if objective[k] and not _pct_ok(objective[k]):
                errors.append(("schema", "objective." + k, "must be empty or a percent from 0 to 100, at most two "
                                                           "decimals"))
        if objective["store_rating_min"] and not _RATING.match(objective["store_rating_min"]):
            errors.append(("schema", "objective.store_rating_min", "must be empty or a rating from 1 to 5, at most "
                                                                   "one decimal"))

    limits = _flat_map(data, "limits", LIMIT_KEYS, errors)
    if limits:
        if limits["overturn_rate_max_pct"] and not _pct_ok(limits["overturn_rate_max_pct"]):
            errors.append(("schema", "limits.overturn_rate_max_pct", "must be empty or a percent from 0 to 100, at "
                                                                     "most two decimals"))
        days = limits["check_in_days"]
        if days and not (_COUNT.match(days) and 1 <= int(days) <= CHECK_IN_DAYS_MAX):
            errors.append(("schema", "limits.check_in_days", "must be empty or a whole number of days from 1 to %d"
                           % CHECK_IN_DAYS_MAX))

    ceiling = data["ceiling"]
    if not _is_text(ceiling) or ceiling not in LEVELS:
        errors.append(("ceiling", "ceiling", "must be one of %s" % ", ".join(LEVELS)))
    elif LEVELS.index(ceiling) > LEVELS.index(CEILING_MAX):
        errors.append(("ceiling", "ceiling", "is above %s, the highest ceiling of this release" % CEILING_MAX))

    rows = _rows(data, "departments", DEPARTMENT_KEYS, "id", errors)
    for row in rows:
        where = "departments.%s" % (row["id"] if _DEPARTMENT.match(row["id"]) else "?")
        if not _DEPARTMENT.match(row["id"]):
            errors.append(("schema", where, "the id must be a department id of the spec"))
        if row["mode"] not in MODES:
            errors.append(("mode", where + ".mode", "must be one of %s" % ", ".join(MODES)))
        elif MODES.index(row["mode"]) > MODES.index(MODE_MAX):
            errors.append(("mode", where + ".mode", "is above %s, the highest mode of this release" % MODE_MAX))
        if row["headcount"] and not _COUNT.match(row["headcount"]):
            errors.append(("schema", where + ".headcount", "must be empty or a whole number of agents"))
        for k in ("paid_usd", "agent_usd"):
            if row[k] and not _USD.match(row[k]):
                errors.append(("schema", "%s.%s" % (where, k), "must be empty or a whole number of USD a month"))
    if departments is not None and isinstance(data["departments"], list):
        named = [r["id"] for r in rows]
        for d in departments:
            if d not in named:
                errors.append(("department", "departments.%s" % d, "the department of the spec has no row"))
        for d in named:
            if d not in departments and _DEPARTMENT.match(d):
                errors.append(("department", "departments.%s" % d, "is not a department of the spec"))

    for row in _rows(data, "delegation", DELEGATION_KEYS, "class", errors):
        if row["class"] not in CLASSES:
            errors.append(("delegation", "delegation", "a row names a class that is not one of %s"
                           % ", ".join(CLASSES)))
        elif row["level"] not in LEVELS:
            errors.append(("delegation", "delegation.%s.level" % row["class"], "must be one of %s"
                           % ", ".join(LEVELS)))

    for row in _rows(data, "lanes", LANE_KEYS, "id", errors):
        if not LANE_ID_RE.match(row["id"]):
            errors.append(("schema", "lanes", "a row's id is not a lane id, <tool slug>:<scope slug>"))
            continue
        where = "lanes.%s" % row["id"]
        if row["ceiling"] not in LEVELS:
            errors.append(("ceiling", where + ".ceiling", "must be one of %s" % ", ".join(LEVELS)))
        elif LEVELS.index(row["ceiling"]) > LEVELS.index(CEILING_MAX):
            errors.append(("ceiling", where + ".ceiling", "is above %s, the highest ceiling of this release"
                           % CEILING_MAX))
        if row["paid_usd"] and not _USD.match(row["paid_usd"]):
            errors.append(("schema", where + ".paid_usd", "must be empty or a whole number of USD a month"))
    return errors


def default_data(departments):
    """The mandate the template ships for these department ids: mode A everywhere, nothing delegated,
    ceiling L0, no envelope, no headcount, no lane, and the two limits of DEFAULT_LIMITS."""
    return {
        "schema": str(SCHEMA),
        "objective": dict((k, "") for k in OBJECTIVE_KEYS),
        "limits": dict((k, DEFAULT_LIMITS[k]) for k in LIMIT_KEYS),
        "ceiling": "L0",
        "departments": [{"id": d, "mode": "A", "headcount": "", "paid_usd": "", "agent_usd": ""}
                        for d in departments],
        "delegation": [],
        "lanes": [],
    }


_HEADER = """\
# policy/mandate.yaml: the mandate. The one file you approve (docs/CONTRACTS.md section 29).
#
# It says who approves the work of each department and the limits the department works inside.
# It changes only by your own pull request, so a change here is your approval. The required check
# mandate-check reads every change: the form holds, every envelope is at or under the intake caps,
# every ceiling is on the ladder, and every commit of the pull request is yours.
#
# Do not edit by hand when a tool can write it: scripts/fill_mandate.sh sets a value, fills the
# envelopes from the intake or applies an ask, and writes this form. An empty value ("") means
# "not set": the rule of today applies. A file that does not parse, or that breaks a rule, counts as
# mode A for every department with nothing delegated (fail closed).
# Parsed by scripts/lib/miniyaml.py, so keep to its subset: flat "key: value" lines.
"""

_COMMENTS = {
    "schema": ["# The form of this file. A number the code does not know is an error."],
    "objective": [
        "# The objective. period is the month the target is for (YYYY-MM), net_revenue_target_usd a whole",
        "# number of USD: payments minus refunds, paid spend, agent and tool cost. The five limits are the",
        "# counter-metrics that revenue may not be bought past. Empty: the number of the guardrail row",
        "# applies (guardrails.yaml, rows g08 to g11).",
    ],
    "limits": [
        "# The circuit breakers. overturn_rate_max_pct: the share of delegated approvals that the weekly",
        "# audit sample may overturn before a department drops to mode A. check_in_days: how long the",
        "# workforce runs without your check-in before live actions and spend pause (1 to %d)."
        % CHECK_IN_DAYS_MAX,
    ],
    "ceiling": [
        "# The highest level an agent reaches without you: L0 (you confirm every promotion, as today),",
        "# L1 or L2. A lane row below may set its own. This release supports up to %s." % CEILING_MAX,
    ],
    "departments": [
        "# One row for each department of design/spec.json.",
        "#   mode       A: you approve everything, as today. B: the controls approve the classes of the",
        "#              delegation table. C: mode B and live actions on named lanes. D: mode C and spend",
        "#              inside the envelope. This release supports up to %s. A circuit breaker turns a mode"
        % MODE_MAX,
        "#              down; only you turn it up.",
        "#   headcount  the number of agents of the department that may be awake. Empty: the cap of the",
        "#              spec. It never raises that cap.",
        "#   paid_usd   the monthly envelope of paid spend, whole USD. Empty: none of its own.",
        "#   agent_usd  the monthly envelope of agent cost, whole USD. Empty: none of its own.",
        "# The envelopes together stay at or under the two caps of memory/00-intake.md.",
    ],
    "delegation": [
        "# The classes of work the controls may approve in a department at mode B or above, each with",
        "# the level its agent needs (L0, L1 or L2). A row is two lines:",
        "#   - class: plan       one of: %s" % ", ".join(CLASSES),
        "#     level: L1",
        "# Empty ([]): nothing is delegated.",
    ],
    "lanes": [
        "# A lane of policy/lanes.yaml with its own ceiling or its own envelope of paid spend. A row is",
        "# three lines:",
        "#   - id: <tool slug>:<scope slug>",
        "#     ceiling: L1",
        "#     paid_usd: \"\"",
        "# Empty ([]): no lane has its own.",
    ],
}


def _value(v):
    return '""' if v == "" else v


def render(data):
    """The one text form the tools write: the header, then each key with its comment. The data must
    pass validate(); a value is written as it is, so nothing here needs a quote but the empty value."""
    out = [_HEADER.rstrip("\n"), ""]

    def comment(key):
        out.extend(_COMMENTS[key])

    comment("schema")
    out.append("schema: %s" % data["schema"])
    out.append("")
    for key, keys in (("objective", OBJECTIVE_KEYS), ("limits", LIMIT_KEYS)):
        comment(key)
        out.append("%s:" % key)
        for k in keys:
            out.append("  %s: %s" % (k, _value(data[key][k])))
        out.append("")
    comment("ceiling")
    out.append("ceiling: %s" % data["ceiling"])
    out.append("")
    for key, keys in (("departments", DEPARTMENT_KEYS), ("delegation", DELEGATION_KEYS), ("lanes", LANE_KEYS)):
        comment(key)
        if not data[key]:
            out.append("%s: []" % key)
        else:
            out.append("%s:" % key)
            for row in data[key]:
                for i, k in enumerate(keys):
                    out.append("%s%s: %s" % ("  - " if i == 0 else "    ", k, _value(row[k])))
        out.append("")
    return "\n".join(out).rstrip("\n") + "\n"


def mode_allows(mode, work_class):
    """True when a mode lets the controls approve a class of work. Mode A allows none."""
    return work_class in _MODE_CLASSES.get(mode, ())


class Mandate(object):
    """A mandate that was read. `closed` is True when the file could not be used and the fail-closed
    answers apply; `errors` then says why, as (rule, where, detail)."""

    def __init__(self, data, departments, errors=()):
        self.data = data
        self.departments = tuple(departments)
        self.errors = [tuple(e) for e in errors]
        self.closed = bool(self.errors)

    def _department(self, department):
        for row in self.data["departments"]:
            if row["id"] == department:
                return row
        return None

    def mode(self, department):
        """The mode of a department. A department the mandate does not name is at mode A."""
        row = self._department(department)
        return row["mode"] if row else "A"

    def delegation_level(self, department, work_class):
        """The level an agent of the department needs for the controls to approve a pull request of
        this class, or None when the mandate does not delegate it: the class is not in the delegation
        table, or the department's mode does not allow it."""
        if not mode_allows(self.mode(department), work_class):
            return None
        for row in self.data["delegation"]:
            if row["class"] == work_class:
                return row["level"]
        return None

    def ceiling(self, lane=None):
        """The highest level an agent reaches without the owner, on a lane when one is named and has
        a row of its own."""
        if lane is not None:
            for row in self.data["lanes"]:
                if row["id"] == lane:
                    return row["ceiling"]
        return self.data["ceiling"]

    def headcount(self, department):
        """The department's headcount, or None when the mandate sets none (the cap of the spec applies)."""
        row = self._department(department)
        return int(row["headcount"]) if row and row["headcount"] else None

    def envelope(self, department):
        """(paid, agent): the department's monthly envelopes in whole USD, None where the mandate sets none."""
        row = self._department(department)
        if row is None:
            return None, None
        return (int(row["paid_usd"]) if row["paid_usd"] else None,
                int(row["agent_usd"]) if row["agent_usd"] else None)

    def lane_envelope(self, lane):
        """The lane's monthly envelope of paid spend in whole USD, or None."""
        for row in self.data["lanes"]:
            if row["id"] == lane:
                return int(row["paid_usd"]) if row["paid_usd"] else None
        return None

    def limit(self, name):
        """A limit of `limits` or a counter-metric limit of `objective` as text, or None when it is not set."""
        for key in ("limits", "objective"):
            if name in self.data[key]:
                return self.data[key][name] or None
        return None


def closed(departments, errors=()):
    """The fail-closed mandate for these department ids: mode A everywhere, nothing delegated, ceiling
    L0, no number at all (the limits too: a reader takes its own strictest value)."""
    data = default_data(departments)
    data["limits"] = dict((k, "") for k in LIMIT_KEYS)
    errors = list(errors) or [("closed", PATH, "no mandate was read")]
    return Mandate(data, departments, errors)


def load_text(text, departments):
    """The mandate of a text for these department ids. Never raises: any error gives closed()."""
    departments = list(departments)
    if text is None:
        return closed(departments, [("missing", PATH, "the file does not exist")])
    try:
        data = parse(text)
    except MandateError as e:
        return closed(departments, e.errors)
    errors = validate(data, departments)
    if errors:
        return closed(departments, errors)
    return Mandate(data, departments)


def department_ids(root=None, pack=None):
    """The department ids of design/spec.json, in its order; [] when the spec cannot be read."""
    try:
        return [d["id"] for d in spec.departments(root, pack) if isinstance(d.get("id"), str)]
    except (OSError, KeyError, TypeError, ValueError):
        return []


def load(root=None, pack=None):
    """The mandate of a checkout (default: this repository). Never raises: a missing file, a file that
    does not parse, a broken rule or an unreadable spec gives the closed mandate."""
    root = root or spec.repo_root()
    departments = department_ids(root, pack)
    try:
        with open(os.path.join(root, *PATH.split("/")), encoding="utf-8") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError):
        text = None
    return load_text(text, departments)


# --------------------------------------------------------------------------- the other files

def caps_of(intake_fm):
    """(paid cap, agent cap) of an intake front matter in whole USD, None for a cap that is empty or
    not a whole number (the template's blank intake gives None, None)."""
    out = []
    for key in ("monthly_paid_budget_cap", "monthly_agent_budget_cap"):
        v = (intake_fm or {}).get(key)
        v = v.strip() if isinstance(v, str) else ""
        out.append(int(v) if _USD.match(v) else None)
    return out[0], out[1]


def lane_ids(lanes_text):
    """The lane ids of a policy/lanes.yaml text, or None when it is missing or does not parse."""
    if lanes_text is None:
        return None
    try:
        rows = miniyaml.loads(lanes_text).get("lanes")
    except miniyaml.MiniYamlError:
        return None
    if rows in ("", None):
        return []
    if not isinstance(rows, list):
        return None
    return [r.get("id") for r in rows if isinstance(r, dict) and isinstance(r.get("id"), str)]


def _department_cap(department, product_type, root):
    """The cap of the spec for a department under a product type: its own cap in the rollout, or
    PHASE_CAP_MAX for a department that counts toward the phase cap."""
    for row in spec.department_rollout(product_type, root):
        if row.get("department") == department:
            cap = row.get("cap")
            return cap if isinstance(cap, int) and not isinstance(cap, bool) and cap >= 0 else 0
    return PHASE_CAP_MAX


def cross_errors(data, paid_cap, agent_cap, product_type, registry, root=None):
    """The errors of a valid mandate against the other files, as (rule, where, detail).

    - `envelope-cap`   the paid envelopes of the departments together, each lane's paid envelope and
                       the agent envelopes together are at or under the caps of the intake
                       (paid_cap, agent_cap; None: the intake holds no valid cap, so no envelope
                       may be set).
    - `headcount-cap`  a headcount is at or under the cap of the spec for that department under the
                       intake's product type (None: no product type, so no headcount may be set).
    - `lane`           a lane row names a lane of policy/lanes.yaml (registry: the ids; None: the
                       registry cannot be read).
    """
    errors = []
    for key, cap, name in (("paid_usd", paid_cap, "monthly_paid_budget_cap"),
                           ("agent_usd", agent_cap, "monthly_agent_budget_cap")):
        rows = [r for r in data["departments"] if r[key]]
        if not rows:
            continue
        if cap is None:
            for r in rows:
                errors.append(("envelope-cap", "departments.%s.%s" % (r["id"], key),
                               "an envelope is set, but memory/00-intake.md holds no valid %s to compare it with"
                               % name))
            continue
        total = sum(int(r[key]) for r in rows)
        if total > cap:
            errors.append(("envelope-cap", "departments.*.%s" % key,
                           "the envelopes add up to more than %s of memory/00-intake.md (%d departments)"
                           % (name, len(rows))))
    for r in data["lanes"]:
        if not r["paid_usd"]:
            continue
        where = "lanes.%s.paid_usd" % r["id"]
        if paid_cap is None:
            errors.append(("envelope-cap", where, "an envelope is set, but memory/00-intake.md holds no valid "
                                                  "monthly_paid_budget_cap to compare it with"))
        elif int(r["paid_usd"]) > paid_cap:
            errors.append(("envelope-cap", where, "is above monthly_paid_budget_cap of memory/00-intake.md"))

    for r in data["departments"]:
        if not r["headcount"]:
            continue
        where = "departments.%s.headcount" % r["id"]
        if not product_type:
            errors.append(("headcount-cap", where, "a headcount is set, but memory/00-intake.md holds no valid "
                                                   "product_type to read the cap of the spec for"))
            continue
        cap = _department_cap(r["id"], product_type, root)
        if int(r["headcount"]) > cap:
            errors.append(("headcount-cap", where, "is above %d, the cap of the spec; the mandate lowers a "
                                                   "headcount and never raises a cap" % cap))

    for r in data["lanes"]:
        if registry is None:
            errors.append(("lane", "lanes.%s" % r["id"], "policy/lanes.yaml cannot be read, so the lane is unknown"))
        elif r["id"] not in registry:
            errors.append(("lane", "lanes.%s" % r["id"], "is not a lane of policy/lanes.yaml"))
    return errors


# --------------------------------------------------------------------------- settings

# One setting of an ask or of scripts/fill_mandate.sh --set: `<path> = <value>`, the value may be
# empty. Paths:
#   ceiling                                  objective.<key>          limits.<key>
#   departments.<id>.<mode|headcount|paid_usd|agent_usd>
#   delegation.<class>                       the level, or `none` to take the class out
#   lanes.<lane id>.<ceiling|paid_usd>       adds the lane's row when it has none
#   lanes.<lane id>                          only `none`: takes the row out
SETTING_RE = re.compile(r"^\s*([a-z][A-Za-z0-9_.:\-]*)\s*=\s*([A-Za-z0-9.:_\-]*)\s*\Z")
REMOVE = "none"


def parse_setting(line):
    """(path parts, value) of one setting line. Raises MandateError (rule `setting`)."""
    m = SETTING_RE.match(line if isinstance(line, str) else "")
    if not m:
        raise MandateError([("setting", "change", "a line is not `<path> = <value>`")])
    return tuple(m.group(1).split(".")), m.group(2)


def apply_settings(data, settings):
    """A copy of a valid mandate's data with the settings applied, in order. settings: an iterable of
    (path parts, value) from parse_setting(). Raises MandateError (rule `setting`) for a path that
    does not exist. The caller validates the result: a setting can give an invalid mandate."""
    out = copy.deepcopy(data)

    def bad(path, why):
        raise MandateError([("setting", ".".join(path), why)])

    for path, value in settings:
        head = path[0]
        if head == "ceiling" and len(path) == 1:
            out["ceiling"] = value
        elif head in ("objective", "limits") and len(path) == 2:
            if path[1] not in out[head]:
                bad(path, "no such key")
            out[head][path[1]] = value
        elif head == "departments" and len(path) == 3:
            rows = [r for r in out["departments"] if r["id"] == path[1]]
            if not rows:
                bad(path, "no such department in the mandate")
            if path[2] not in DEPARTMENT_KEYS[1:]:
                bad(path, "no such key")
            rows[0][path[2]] = value
        elif head == "delegation" and len(path) == 2:
            rows = [r for r in out["delegation"] if r["class"] == path[1]]
            if value == REMOVE:
                out["delegation"] = [r for r in out["delegation"] if r["class"] != path[1]]
            elif rows:
                rows[0]["level"] = value
            else:
                out["delegation"].append({"class": path[1], "level": value})
        elif head == "lanes" and len(path) == 2:
            if value != REMOVE:
                bad(path, "a lane row is set key by key; only `none` takes the whole row out")
            out["lanes"] = [r for r in out["lanes"] if r["id"] != path[1]]
        elif head == "lanes" and len(path) == 3:
            if path[2] not in LANE_KEYS[1:]:
                bad(path, "no such key")
            rows = [r for r in out["lanes"] if r["id"] == path[1]]
            if not rows:
                rows = [{"id": path[1], "ceiling": "L0", "paid_usd": ""}]
                out["lanes"].append(rows[0])
            rows[0][path[2]] = value
        else:
            bad(path, "no such path")
    return out
