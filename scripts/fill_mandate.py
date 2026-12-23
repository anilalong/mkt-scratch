#!/usr/bin/env python3
"""The mandate's values, written in its one form. Owner tool (docs/CONTRACTS.md section 29).

Run it through scripts/fill_mandate.sh on your own machine, then open an owner pull request with the
change. The mandate changes only by your own pull request, and the required check mandate-check reads
it there.

    scripts/fill_mandate.sh [--dry-run] [--envelopes] [--set PATH=VALUE ...] [--ask FILE] [--root DIR]

It reads policy/mandate.yaml, applies what the flags ask for, in this order, and writes the file with
lib.mandate.render:

--envelopes  Each department's two envelopes from the intake (P = monthly_paid_budget_cap,
             A = monthly_agent_budget_cap, whole USD a month) and the agents that are awake
             (memory/enable-list.yaml):

             paid_usd   P for the department that holds the pod `paid`, 0 for every other one. Only
                        that department has a paid channel.
             agent_usd  A x (agents of the department awake) / (all agents awake), rounded down to a
                        whole dollar. The control agents are awake and belong to no department, so
                        their share stays in no envelope: the envelopes together are under A.

             It needs a complete intake and at least one agent awake (exit 1 before Day 0). A hand
             edit of an envelope is overwritten by the next run with this flag.
--set        One setting of lib.mandate (repeatable): ceiling=L1, objective.<key>=..., limits.<key>=...,
             departments.<id>.<mode|headcount|paid_usd|agent_usd>=..., delegation.<class>=<level or none>,
             lanes.<lane id>.<ceiling|paid_usd>=..., lanes.<lane id>=none. An empty value unsets.
--ask        The change of one ask, asks/<ask_id>.md, with target mandate. The ask must validate
             (lib.ask) and may not have expired. Read it first: your run is the approval.
--root       The checkout to work in (default: this repository).

With none of the three, the file is written again as it is, in the one form.

Before it writes, the result must hold the form (lib.mandate.validate) and the limits of the other
files (lib.mandate.cross_errors: the two caps and the product type of the intake, the caps of the
spec, the lanes of policy/lanes.yaml), the rules mandate-check applies. Otherwise nothing is
written (exit 1). A second run with the same flags changes nothing.

Exit codes: 0 written, unchanged or dry run; 1 refused (a rule, the intake, the ask); 2 a file that
cannot be read, a usage error or a refused environment (ROLE, CLAUDE_CODE_REMOTE or GITHUB_ACTIONS
set: this is an owner tool). Messages name keys and rules; the values printed are the mandate's own
and the two caps.
"""

import argparse
import datetime
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from lib import ask, intake, mandate, miniyaml, runclock, spec  # noqa: E402

__all__ = ["PAID_POD", "ENABLE_LIST", "LANES", "FillError", "effective_role", "envelopes", "flatten", "plan",
           "main"]

PAID_POD = "paid"
ENABLE_LIST = "memory/enable-list.yaml"
LANES = "policy/lanes.yaml"


class FillError(ValueError):
    """The mandate cannot be filled; nothing is written. `code` is the exit code."""

    def __init__(self, message, code=1):
        ValueError.__init__(self, message)
        self.code = code


def effective_role(environ=None):
    env = os.environ if environ is None else environ
    if env.get("ROLE"):
        return env.get("ROLE")
    if env.get("CLAUDE_CODE_REMOTE") or env.get("GITHUB_ACTIONS"):
        return "doer"
    return ""


def _read(root, rel):
    try:
        with open(os.path.join(root, *rel.split("/")), encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return None


def envelopes(paid_cap, agent_cap, awake, root=None):
    """{department id: (paid_usd, agent_usd)} for the two caps (ints) and the awake agent ids.
    Raises FillError when no agent is awake or no department holds the pod `paid`."""
    awake = [a for a in awake if a in set(spec.agent_ids(root))]
    if not awake:
        raise FillError("no agent is awake in %s: the agent envelopes follow the awake agents. Run it after "
                        "Day 0" % ENABLE_LIST)
    departments = spec.departments(root)
    paid_department = [d["id"] for d in departments if PAID_POD in (d.get("pods") or [])]
    if len(paid_department) != 1:
        raise FillError("the spec does not give exactly one department the pod %s" % PAID_POD, 2)
    out = {}
    for d in departments:
        n = sum(1 for a in awake if spec.department_of(a, root) == d["id"])
        out[d["id"]] = (paid_cap if d["id"] == paid_department[0] else 0, agent_cap * n // len(awake))
    return out


def flatten(data):
    """{setting path: value} of a mandate's data, for the summary of what changes."""
    out = {"ceiling": data["ceiling"]}
    for key in ("objective", "limits"):
        for k, v in data[key].items():
            out["%s.%s" % (key, k)] = v
    for row in data["departments"]:
        for k in mandate.DEPARTMENT_KEYS[1:]:
            out["departments.%s.%s" % (row["id"], k)] = row[k]
    for row in data["delegation"]:
        out["delegation.%s" % row["class"]] = row["level"]
    for row in data["lanes"]:
        for k in mandate.LANE_KEYS[1:]:
            out["lanes.%s.%s" % (row["id"], k)] = row[k]
    return out


def _intake(root):
    """(front matter or None, product type or None, errors) of the checkout's intake."""
    text = _read(root, intake.PATH)
    if text is None:
        return None, None, [("missing", intake.PATH, "the file cannot be read")]
    return intake.validate_text(text, root)


def plan(root, fill_envelopes=False, settings=(), ask_path=None, today=None):
    """(old text or None, new text, old data, new data, notes). Raises FillError; nothing is written here."""
    departments = mandate.department_ids(root)
    if not departments:
        raise FillError("design/spec.json names no department, or cannot be read", 2)
    notes = []
    old_text = _read(root, mandate.PATH)
    if old_text is None:
        data = mandate.default_data(departments)
        notes.append("%s does not exist: starting from the template's mandate (mode A everywhere)" % mandate.PATH)
    else:
        try:
            data = mandate.parse(old_text)
        except mandate.MandateError as e:
            raise FillError("%s: %s" % (mandate.PATH, e), 2)
        errors = mandate.validate(data, departments)
        if errors:
            raise FillError("%s does not hold its form as it stands: %s. Fix it by hand first"
                            % (mandate.PATH, "; ".join("%s %s: %s" % e for e in errors)), 2)
    old = data
    fm, product_type, intake_errors = _intake(root)

    if fill_envelopes:
        if intake_errors:
            fields = ", ".join("%s (%s)" % (field, rule) for rule, field, _detail in intake_errors)
            raise FillError("%s is not complete: %s. Merge the Day 0 intake first" % (intake.PATH, fields))
        paid_cap, agent_cap = mandate.caps_of(fm)
        enable_text = _read(root, ENABLE_LIST)
        try:
            awake = miniyaml.loads(enable_text or "").get("awake") or []
        except miniyaml.MiniYamlError:
            raise FillError("%s does not parse" % ENABLE_LIST, 2)
        shares = envelopes(paid_cap, agent_cap, awake if isinstance(awake, list) else [], root)
        notes.append("intake caps: paid %d USD a month, agent %d USD a month; %d agent(s) awake"
                     % (paid_cap, agent_cap, len(awake)))
        data = mandate.apply_settings(data, [
            (("departments", d, key), str(value))
            for d in departments for key, value in zip(("paid_usd", "agent_usd"), shares[d])])

    if ask_path:
        full = ask_path if os.path.isabs(ask_path) else os.path.join(root, ask_path)
        errors = ask.validate_file(full, root=root, today=today)
        if errors:
            raise FillError("the ask does not validate: " + "; ".join(errors))
        text = _read(root, os.path.relpath(full, root).replace(os.sep, "/")) or ""
        fm_ask = miniyaml.loads(ask.split_front_matter(text)[0])
        if fm_ask.get("target") != "mandate":
            raise FillError("the ask's target is not the mandate: this tool applies no other change")
        ask_settings = ask.settings_of(ask.sections(ask.split_front_matter(text)[1]).get("change"))
        notes.append("ask %s: %d setting(s), kind %s, from %s" % (fm_ask.get("ask_id"), len(ask_settings),
                                                                 fm_ask.get("kind"), fm_ask.get("from_agent")))
        settings = list(ask_settings) + list(settings)

    try:
        data = mandate.apply_settings(data, settings)
    except mandate.MandateError as e:
        raise FillError(str(e))
    errors = mandate.validate(data, departments)
    if not errors:
        paid_cap, agent_cap = mandate.caps_of(fm)
        types = spec.product_types(root)
        errors = mandate.cross_errors(data, paid_cap, agent_cap, product_type if product_type in types else None,
                                      mandate.lane_ids(_read(root, LANES)), root=root)
    if errors:
        raise FillError("the result breaks %d rule(s) of mandate-check: %s"
                        % (len(errors), "; ".join("%s %s: %s" % e for e in errors)))
    return old_text, mandate.render(data), old, data, notes


def main(argv=None):
    ap = argparse.ArgumentParser(prog="scripts/fill_mandate.sh",
                                 description="The mandate's values, written in its one form (owner tool).")
    ap.add_argument("--dry-run", action="store_true", help="print the summary, write nothing")
    ap.add_argument("--envelopes", action="store_true", help="fill the envelopes from the intake caps")
    ap.add_argument("--set", action="append", default=[], metavar="PATH=VALUE", help="one setting (repeatable)")
    ap.add_argument("--ask", default=None, metavar="FILE", help="apply the change of one ask")
    ap.add_argument("--root", default=None, help="the checkout (default: this repository)")
    args = ap.parse_args(argv)
    role = effective_role()
    if role:
        sys.stderr.write("fill_mandate: owner tool: refuses to run when ROLE, CLAUDE_CODE_REMOTE or "
                         "GITHUB_ACTIONS is set (role %s)\n" % role)
        return 2
    root = os.path.abspath(args.root) if args.root else ROOT
    try:
        settings = [mandate.parse_setting(s) for s in args.set]
    except mandate.MandateError:
        sys.stderr.write("fill_mandate: --set takes PATH=VALUE, such as departments.marketing.mode=B\n")
        return 2
    try:
        today = runclock.today()        # the run zone (MKT_TZ), as for every run date
    except Exception:  # noqa: BLE001 - an unknown zone name: the UTC date is the safe reading
        today = datetime.datetime.now(tz=datetime.timezone.utc).date()
    try:
        old_text, new_text, old, new, notes = plan(root, args.envelopes, settings, args.ask, today)
    except FillError as e:
        sys.stderr.write("fill_mandate: refused: %s. Nothing written.\n" % e)
        return e.code
    for n in notes:
        print("fill_mandate: %s." % n)
    before, after = flatten(old), flatten(new)
    changed = 0
    for path in sorted(set(before) | set(after)):
        a, b = before.get(path), after.get(path)
        if a != b:
            changed += 1
            show = lambda v: "(no row)" if v is None else ('""' if v == "" else v)  # noqa: E731
            print("  %s: %s -> %s" % (path, show(a), show(b)))
    if new_text == old_text:
        print("fill_mandate: no change: %s already holds these values in this form." % mandate.PATH)
        return 0
    if args.dry_run:
        print("fill_mandate: dry run: %d value(s) would change%s; nothing written."
              % (changed, "" if changed else " (only the form)"))
        return 0
    path = os.path.join(root, *mandate.PATH.split("/"))
    if not os.path.isdir(os.path.dirname(path)):
        os.makedirs(os.path.dirname(path))
    with open(path, "w", encoding="utf-8") as f:
        f.write(new_text)
    print("fill_mandate: wrote %s: %d value(s) changed%s. Open an owner pull request with it; mandate-check "
          "reads it there." % (mandate.PATH, changed, "" if changed else " (only the form)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
