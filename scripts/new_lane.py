#!/usr/bin/env python3
"""Open a write-live lane in this repository: the registry entry and its two workflows (owner tool;
docs/CONTRACTS.md section 22, roadmap Phase 4).

    scripts/new_lane.sh --lane dryrun:noop --adapter lanes.dryrun_noop \
        --agents positioning_messaging_specialist --channel dryrun
    scripts/new_lane.sh --check

A write adds or replaces the lane in policy/lanes.yaml and renders
.github/workflows/ship-<slug>.yml (and undo-<slug>.yml when --undo is yes) from the templates in
.github/lane-templates/. The same inputs give the same bytes, so a second run changes nothing.
Before it writes, it checks the entry (registry.parse: ids, derived names, doer agents), imports
the adapter (its LANE must be the id; undo yes needs its undo()), and, for a lane other than
dryrun:*, that every agent holds a WL or spend grant on the lane in policy/scopes.yaml.

--check writes nothing and runs anywhere: exit 1 with one line per workflow that is missing,
differs from its rendering, or belongs to no lane, and per lane the registry or the scopes refuse.

Writes refuse to run when ROLE, CLAUDE_CODE_REMOTE or GITHUB_ACTIONS is set (exit 2): a session
or a workflow never opens a lane. The lane stays shut after the write: nothing starts until you
create the Actions environment, add its secrets and set the switch variable to true (the steps
are printed at the end).

Exit 0 written or clean, 1 drift (--check) or a refused entry, 2 a usage or input error.
"""

import argparse
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from lanes import base, registry  # noqa: E402

ROOT = os.path.dirname(HERE)
TEMPLATES = ".github/lane-templates"
WORKFLOWS = ".github/workflows"
TEMPLATE_FILES = {"ship": "ship.yml.tmpl", "undo": "undo.yml.tmpl"}
_LANE_WORKFLOW = re.compile(r"^(ship|undo)-([a-z0-9]+(?:-[a-z0-9]+)*)\.yml\Z")
_PLACEHOLDER = re.compile(r"@@[A-Z0-9_]+@@")


class NewLaneError(Exception):
    pass


def _path(root, rel):
    return os.path.join(root, *rel.split("/"))


def _read(root, rel):
    try:
        with open(_path(root, rel), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def values(lane_id):
    n = registry.names(lane_id)
    return {"LANE": lane_id, "SLUG": n["slug"], "ENVIRONMENT": n["environment"],
            "KEY_VARIABLE": n["key_variable"], "ENABLED_VARIABLE": n["enabled_variable"],
            "T1_VARIABLE": n["t1_variable"]}


def render_template(text, lane_id):
    v = values(lane_id)
    out = _PLACEHOLDER.sub(lambda m: v.get(m.group(0)[2:-2], m.group(0)), text)
    left = _PLACEHOLDER.findall(out)
    if left:
        raise NewLaneError("the template has unknown placeholders: %s" % ", ".join(sorted(set(left))))
    return out


def rendered(root, lane):
    """{workflow path: text} for one registry Lane (or entry dict)."""
    lane_id = lane.id if isinstance(lane, registry.Lane) else lane["id"]
    undo = lane.undo if isinstance(lane, registry.Lane) else lane["undo"] == "yes"
    out = {}
    kinds = ("ship", "undo") if undo else ("ship",)
    for kind in kinds:
        tmpl = _read(root, "%s/%s" % (TEMPLATES, TEMPLATE_FILES[kind]))
        if tmpl is None:
            raise NewLaneError("%s/%s cannot be read" % (TEMPLATES, TEMPLATE_FILES[kind]))
        name = registry.names(lane_id)["%s_workflow" % kind]
        out["%s/%s" % (WORKFLOWS, name)] = render_template(tmpl, lane_id)
    return out


def entry(lane_id, adapter, agents, channel, undo):
    n = registry.names(lane_id)
    return {"id": lane_id, "slug": n["slug"], "adapter": adapter, "agents": ",".join(agents),
            "channel": channel, "undo": undo, "environment": n["environment"],
            "key_variable": n["key_variable"], "enabled_variable": n["enabled_variable"],
            "t1_variable": n["t1_variable"]}


def current_entries(root):
    """The entries now in policy/lanes.yaml, with the derived names taken again from each id, so a
    write repairs a hand-edited name. The full checks run on the file the write produces."""
    text = _read(root, registry.LANES_PATH)
    if text is None:
        return []
    try:
        rows = registry.miniyaml.loads(text).get("lanes") or []
    except registry.miniyaml.MiniYamlError as e:
        raise registry.RegistryError("%s does not parse: %s" % (registry.LANES_PATH, e))
    if not isinstance(rows, list) or not all(isinstance(r, dict) and base.LANE_ID_RE.match(str(r.get("id")))
                                             for r in rows):
        raise registry.RegistryError("%s holds an entry without a lane id; fix it by hand" % registry.LANES_PATH)
    return [entry(r["id"], r.get("adapter", ""), [a.strip() for a in str(r.get("agents", "")).split(",") if a.strip()],
                  r.get("channel", ""), r.get("undo", "")) for r in rows]


def check(root):
    """Lines describing every drift; empty when clean."""
    problems = []
    text = _read(root, registry.LANES_PATH)
    if text is None:
        return ["%s is missing" % registry.LANES_PATH]
    try:
        lanes = registry.parse(text, root)
    except registry.RegistryError as e:
        return ["%s: %s" % (registry.LANES_PATH, e)]
    if text != registry.render([lane.as_dict() for lane in lanes]):
        problems.append("%s is not in the form new_lane.sh writes" % registry.LANES_PATH)
    expected = {}
    for lane in lanes:
        try:
            lane.adapter_class()
        except registry.RegistryError as e:
            problems.append(str(e))
        problems += registry.check_scopes(lane, root)
        try:
            expected.update(rendered(root, lane))
        except NewLaneError as e:
            problems.append(str(e))
    for rel, want in sorted(expected.items()):
        got = _read(root, rel)
        if got is None:
            problems.append("%s is missing" % rel)
        elif got != want:
            problems.append("%s differs from its rendering" % rel)
    wf_dir = _path(root, WORKFLOWS)
    for name in sorted(os.listdir(wf_dir)) if os.path.isdir(wf_dir) else []:
        rel = "%s/%s" % (WORKFLOWS, name)
        if _LANE_WORKFLOW.match(name) and rel not in expected:
            problems.append("%s belongs to no lane in %s" % (rel, registry.LANES_PATH))
    return problems


def _writes_allowed():
    return not (os.environ.get("ROLE") or os.environ.get("CLAUDE_CODE_REMOTE") or os.environ.get("GITHUB_ACTIONS"))


def _write(root, rel, text):
    full = _path(root, rel)
    parent = os.path.dirname(full)
    if not os.path.isdir(parent):
        os.makedirs(parent)
    with open(full, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def write(root, new):
    """Add or replace one entry, then render its workflows. Returns the paths written."""
    before = current_entries(root)
    old = [e for e in before if e["id"] == new["id"]]
    entries = [new if e["id"] == new["id"] else e for e in before] if old else before + [new]
    text = registry.render(entries)
    lanes = registry.parse(text, root)
    lane = registry.get(new["id"], lanes=lanes)
    lane.adapter_class()
    errors = registry.check_scopes(lane, root)
    if errors:
        raise registry.RegistryError("; ".join(errors))
    files = rendered(root, lane)
    written = []
    if _read(root, registry.LANES_PATH) != text:
        _write(root, registry.LANES_PATH, text)
        written.append(registry.LANES_PATH)
    for rel, body in sorted(files.items()):
        if _read(root, rel) != body:
            _write(root, rel, body)
            written.append(rel)
    if old and old[0]["undo"] == "yes" and not lane.undo:
        stale = "%s/%s" % (WORKFLOWS, lane.names["undo_workflow"])
        if os.path.exists(_path(root, stale)):
            os.remove(_path(root, stale))
            written.append(stale + " (removed)")
    return lane, written


def next_steps(lane):
    n = lane.names
    if registry.is_dryrun(lane.id):
        key = ("  2. In that environment add the secrets MKT_CONTROL_APP_CLIENT_ID and MKT_CONTROL_APP_PRIVATE_KEY "
               "(the same values as in the environment control). %s is optional: the adapter only reports "
               "whether it is set." % n["key_variable"])
        registry_step = "  3. Merge this change as an owner PR. A dry-run lane holds no vendor key, so it needs no " \
                        "registry row."
    else:
        key = ("  2. In that environment add the secrets %s (the vendor key, scoped to this lane), "
               "MKT_CONTROL_APP_CLIENT_ID and MKT_CONTROL_APP_PRIVATE_KEY (the same values as in the environment "
               "control)." % n["key_variable"])
        registry_step = ("  3. Merge this change as an owner PR, with the registry PR for the key (memory "
                         "section 17: the workflow ship-%s as the tool, the environment %s as the secret store)."
                         % (n["slug"], n["environment"]))
    return [
        "Lane %s is registered and shut. Before it can ship:" % lane.id,
        "  1. Settings > Environments > New environment %s; deployment branches: selected, one rule: main."
        % n["environment"],
        key,
        registry_step,
        "  4. Run the refusal and undo drills, then set the repository variable %s to true." % n["enabled_variable"],
        "  T1 stays off until %s is true and the T1 gate exists." % n["t1_variable"],
    ]


def main(argv=None, root=None):
    ap = argparse.ArgumentParser(prog="scripts/new_lane.sh",
                                 description="Register a write-live lane and render its ship and undo workflows.")
    ap.add_argument("--check", action="store_true", help="write nothing; exit 1 and list every drift")
    ap.add_argument("--lane", help="the lane id, <tool slug>:<scope slug>")
    ap.add_argument("--adapter", help="the adapter module, lanes.<module>")
    ap.add_argument("--agents", help="comma list of doer ids whose actions the lane ships")
    ap.add_argument("--channel", default="", help="the channel a kill or freeze row may name (default none)")
    ap.add_argument("--undo", default="yes", choices=("yes", "no"))
    ap.add_argument("--root", default=None, help="the repository to write (default: this one)")
    args = ap.parse_args(argv)
    root = os.path.abspath(args.root or root or ROOT)

    if args.check:
        problems = check(root)
        for p in problems:
            print("new_lane: %s" % p)
        if problems:
            print("Run scripts/new_lane.sh with the lane's arguments to render it again.")
            return 1
        print("new_lane: %s and the lane workflows match the templates" % registry.LANES_PATH)
        return 0

    if not (args.lane and args.adapter and args.agents):
        print("new_lane: --lane, --adapter and --agents are required (or --check)", file=sys.stderr)
        return 2
    if not _writes_allowed():
        print("new_lane: owner tool: writes refuse to run when ROLE, CLAUDE_CODE_REMOTE or GITHUB_ACTIONS is set "
              "(the role may only run --check)", file=sys.stderr)
        return 2
    if not base.LANE_ID_RE.match(args.lane):
        print("new_lane: --lane is not <tool slug>:<scope slug> (lowercase words joined by '-')", file=sys.stderr)
        return 2
    agents = [a.strip() for a in args.agents.split(",") if a.strip()]
    try:
        lane, written = write(root, entry(args.lane, args.adapter, agents, args.channel.strip(), args.undo))
    except (registry.RegistryError, NewLaneError) as e:
        print("new_lane: refused: %s" % e, file=sys.stderr)
        return 1
    for rel in written:
        print("new_lane: wrote %s" % rel)
    if not written:
        print("new_lane: nothing changed")
    print("\n".join(next_steps(lane)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
