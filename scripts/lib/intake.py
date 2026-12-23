"""The Day 0 intake file: its 14 fields and the one validator (docs/CONTRACTS.md section 14).

Twelve fields are the design's Day 0 questions. Two more came with release R2 (the payments snapshot,
section 28): payments_tool and payments_pull. They are optional, so an intake written before them stays
valid: a missing one reads as `none` and `no`. A file that holds one of them holds a valid value.

Used by scripts/day0.py (before it writes anything) and by the `intake-check`
required check, so the two can never disagree. Every message names a rule and a
field, never a value, so no intake value (or PII planted in one) leaks into a
log, a check summary or a PR.
"""

import re

from . import cards, miniyaml, pii, spec

__all__ = [
    "PATH", "FIELDS", "CAP_FIELDS", "OPTIONAL_FIELDS", "PAYMENTS_NONE", "IntakeError", "fields", "parse",
    "validate", "validate_text", "payments",
]

PATH = "memory/00-intake.md"

# The design's order (design/spec.json orchestration.intake). fields() reads the
# spec; this constant is the fallback and is tested against the spec.
FIELDS = [
    "product_type", "platforms", "core_value_event", "alternative_today", "price_and_trial",
    "target_markets", "monthly_paid_budget_cap", "monthly_agent_budget_cap",
    "founder_hours_per_week", "existing_accounts_and_tools", "launch_status", "legal_constraints",
    "payments_tool", "payments_pull",
]
CAP_FIELDS = ("monthly_paid_budget_cap", "monthly_agent_budget_cap")
# The fields a file may lack (release R2): a product that ran its Day 0 before them keeps a valid intake.
OPTIONAL_FIELDS = ("payments_tool", "payments_pull")
PAYMENTS_NONE = "none"
# A payment tool's slug: the value of the variable PAYMENTS_TOOL and the name of its adapter module.
_TOOL_SLUG = re.compile(r"^[a-z][a-z0-9_]{0,30}\Z")

_WHOLE = re.compile(r"^\d+$")
# A number standing on its own: "11", "5 approval hours; 6 build hours", "7.5".
_NUMBER_IN_TEXT = re.compile(r"(?<![\w.-])\d+(?:\.\d+)?(?![\w.])")


class IntakeError(ValueError):
    """The file cannot be read as an intake. `rule` is a short id; the message holds no value."""

    def __init__(self, rule, message):
        ValueError.__init__(self, message)
        self.rule = rule


def fields(root=None):
    """The 14 field names in the design's order."""
    try:
        names = [f["field"] for f in spec.load_spec(root)["orchestration"]["intake"]]
    except (OSError, KeyError, TypeError, ValueError):
        names = []
    return names or list(FIELDS)


def _line_only(err):
    m = re.match(r"^line (\d+)", str(err))
    return ("line %s" % m.group(1)) if m else "unreadable"


def parse(text):
    """Return the front matter map of an intake file. Raises IntakeError (content-free)."""
    try:
        fm_text, _body = cards.split_front_matter(text)
    except ValueError:
        raise IntakeError("frontmatter", "the file must start with a '---' front matter block")
    try:
        return miniyaml.loads(fm_text)
    except miniyaml.MiniYamlError as e:
        raise IntakeError("frontmatter", "front matter does not parse (%s)" % _line_only(e))


def validate(fm, root=None):
    """Validate an intake front matter map.

    Returns (product_type or None, errors). Each error is (rule, field, detail):
    rules `unknown-field`, `missing`, `single-line`, `empty`, `pii`, `invalid`.
    """
    names = fields(root)
    errors = []
    for key in fm:
        if key not in names:
            errors.append(("unknown-field", key, "not one of the intake fields"))

    values = {}
    for key in names:
        if key not in fm:
            if key not in OPTIONAL_FIELDS:
                errors.append(("missing", key, "field is missing"))
            continue
        v = fm[key]
        if not isinstance(v, str):
            errors.append(("single-line", key, "must be one single-line value"))
            continue
        v = v.strip()
        if v == "":
            errors.append(("empty", key, "field is empty"))
            continue
        if pii.scan(v):
            errors.append(("pii", key, "holds personal data (an email, phone or card number); remove it"))
            continue
        values[key] = v

    product_type = None
    types = spec.product_types(root)
    if "product_type" in values:
        if values["product_type"] in types:
            product_type = values["product_type"]
        else:
            errors.append(("invalid", "product_type", "must be exactly one of: " + ", ".join(types)))
    if "monthly_paid_budget_cap" in values and not _WHOLE.match(values["monthly_paid_budget_cap"]):
        errors.append(("invalid", "monthly_paid_budget_cap",
                       "must be a whole number of USD, digits only (for example 1500), 0 or more"))
    if "monthly_agent_budget_cap" in values:
        v = values["monthly_agent_budget_cap"]
        if not _WHOLE.match(v) or int(v) <= 0:
            errors.append(("invalid", "monthly_agent_budget_cap",
                           "must be a whole number of USD, digits only (for example 400), above 0"))
    if "founder_hours_per_week" in values:
        numbers = [float(n) for n in _NUMBER_IN_TEXT.findall(values["founder_hours_per_week"])]
        if not numbers or sum(numbers) <= 0:
            errors.append(("invalid", "founder_hours_per_week", "must give a number of hours above 0"))
    tool = values.get("payments_tool")
    if tool is not None and tool != PAYMENTS_NONE and not _TOOL_SLUG.match(tool):
        errors.append(("invalid", "payments_tool", "must be none or the tool's name as one word of small letters, "
                                                   "digits and _ (for example stripe)"))
    pull = values.get("payments_pull")
    if pull is not None:
        if pull not in ("yes", "no"):
            errors.append(("invalid", "payments_pull", "must be yes or no"))
        elif pull == "yes" and "payments_tool" not in fm:
            errors.append(("invalid", "payments_pull", "yes needs the field payments_tool"))
        elif pull == "yes" and tool == PAYMENTS_NONE:
            errors.append(("invalid", "payments_pull", "yes needs a payments_tool other than none"))
    return product_type, errors


def payments(fm):
    """(tool or None, pull) from a valid intake front matter: the payment tool's slug, and whether the daily
    job may read it. A file without the two fields, or with the tool none, gives (None, False)."""
    tool = str((fm or {}).get("payments_tool") or PAYMENTS_NONE).strip()
    if tool == PAYMENTS_NONE or not _TOOL_SLUG.match(tool):
        return None, False
    return tool, str((fm or {}).get("payments_pull") or "no").strip() == "yes"


def validate_text(text, root=None):
    """parse() then validate(). Returns (front matter or None, product_type or None, errors)."""
    try:
        fm = parse(text)
    except IntakeError as e:
        return None, None, [(e.rule, PATH, str(e))]
    product_type, errors = validate(fm, root)
    return fm, product_type, errors
