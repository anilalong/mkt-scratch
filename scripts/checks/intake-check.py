#!/usr/bin/env python3
"""intake-check: the Day 0 intake is complete and valid (docs/CONTRACTS.md section 14).

Applies when the pull request changes memory/00-intake.md. Checks the
fields of the head version (14; the two payments fields may be absent). When the same pull request adds files to
.claude/agents/ (the Day 0 PR), the awake set must equal the Foundation agents
of the product type. Prints field names, never values.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from checks import common  # noqa: E402
from lib import intake, spec  # noqa: E402

CHECK = "intake-check"
INTAKE = intake.PATH
AGENTS_DIR = ".claude/agents"
FIELDS = intake.FIELDS


def check_fields(text, report):
    """Validate the intake front matter with lib.intake (the validator scripts/day0.py uses too).

    Reports rule ids and field names only. Returns the product type when it is valid, else None.
    """
    _fm, product_type, errors = intake.validate_text(text, common.CODE_ROOT)
    for rule, field, detail in errors:
        report.fail(rule, field, detail)
    return product_type


def run():
    base, head = common.pr_context()
    changes = common.changed_files(base, head)
    touched = set()
    for c in changes:
        touched.update(c.paths())
    if INTAKE not in touched:
        return common.not_applicable(CHECK, "memory/00-intake.md is not changed")

    report = common.Report(CHECK)
    text = common.show(head, INTAKE)
    if text is None:
        report.fail("missing-file", INTAKE, "the pull request deletes or moves the intake file")
        return report.finish("")

    product_type = check_fields(text, report)

    adds_agents = any(
        c.status in ("A", "R", "C") and c.path.startswith(AGENTS_DIR + "/") and c.path.endswith(".md")
        for c in changes
    )
    if adds_agents:
        awake = set(n[:-3] for n in common.list_dir(head, AGENTS_DIR) if n.endswith(".md"))
        if product_type is None:
            report.fail("agents", AGENTS_DIR, "cannot check the Foundation agents without a valid product_type")
        else:
            want = set(spec.foundation_agents(product_type, common.CODE_ROOT))
            missing = sorted(want - awake)
            extra = sorted(awake - want)
            if missing:
                report.fail("agents", AGENTS_DIR, "Foundation agents not awake: " + ", ".join(missing))
            if extra:
                report.fail("agents", AGENTS_DIR, "agents awake outside the Foundation set: " + ", ".join(extra))
        report.note("Day 0 PR: the awake agents equal the Foundation agents of the product type")

    return report.finish("all intake fields are present and valid")


if __name__ == "__main__":
    common.main(CHECK, run)
