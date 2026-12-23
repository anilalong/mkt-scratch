#!/usr/bin/env python3
"""policy/lanes.yaml: the registry of write-live lanes (docs/CONTRACTS.md section 22).

One entry per lane, in the miniyaml subset (a top-level list of flat maps), written by
scripts/new_lane.sh (owner tool) with the lane's two workflow files:

    lanes:
      - id: dryrun:noop                              <tool slug>:<scope slug>
        slug: dryrun-noop                            the id with ":" replaced by "-"
        adapter: lanes.dryrun_noop                   a module under scripts/lanes/ with ADAPTER
        agents: positioning_messaging_specialist     comma list of doer ids whose actions it ships
        channel: dryrun                              the channel a kill or freeze row may name; "" = none
        undo: yes                                    yes: undo-<slug>.yml exists and the adapter has undo()
        environment: lane-dryrun-noop                the Actions environment that holds the key
        key_variable: MKT_LANE_DRYRUN_NOOP_KEY       the secret name of the lane key in that environment
        enabled_variable: MKT_LANE_DRYRUN_NOOP_ENABLED   the lane switch (exactly true opens the lane)
        t1_variable: MKT_LANE_DRYRUN_NOOP_T1         the T1 switch for pushes to live/<slug>

slug, environment and the three variable names derive from the id (names()); the file states
them so that you can read them, and load() refuses a file where they differ from the derived
ones. A lane other than dryrun:* must be a WL or spend grant of each of its agents in
policy/scopes.yaml (check_scopes()).

    from lanes import registry
    lane = registry.get("dryrun:noop")
    adapter = lane.adapter(key)          # an instance of the module's ADAPTER

CLI: registry.py list | show <lane id> | check   (exit 0 ok, 1 refused, 2 error)
"""

import importlib
import json
import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lanes import REPO_ROOT, base  # noqa: E402
from lib import miniyaml, spec  # noqa: E402

__all__ = [
    "LANES_PATH", "SCOPES_PATH", "FIELDS", "HEADER", "RegistryError", "Lane", "slug_of", "names",
    "parse", "load", "get", "render", "check_scopes", "is_dryrun",
]

LANES_PATH = "policy/lanes.yaml"
SCOPES_PATH = "policy/scopes.yaml"
FIELDS = ("id", "slug", "adapter", "agents", "channel", "undo", "environment", "key_variable",
          "enabled_variable", "t1_variable")
DERIVED = ("slug", "environment", "key_variable", "enabled_variable", "t1_variable")
_ADAPTER = re.compile(r"^lanes\.([a-z][a-z0-9_]*)\Z")
_CHANNEL = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}\Z")
_NOT_ADAPTERS = ("base", "registry")
LIVE_SCOPES = ("WL", "spend")

HEADER = """\
# policy/lanes.yaml: the write-live lanes (roadmap Phase 4; docs/CONTRACTS.md section 22).
# Written by scripts/new_lane.sh (owner tool) together with .github/workflows/ship-<slug>.yml
# and undo-<slug>.yml, rendered from .github/lane-templates/. Do not edit it by hand:
# scripts/new_lane.sh --check fails on any difference, and ship.py and undo.py refuse a file
# whose derived names (slug, environment, variables) are not the ones the id gives.
#
#   id                <tool slug>:<scope slug>; a WL or spend lane of policy/scopes.yaml for
#                     each agent (dryrun:* lanes are exempt: they never reach a vendor)
#   adapter           the module under scripts/lanes/ that performs the action
#   agents            the doers whose actions/<brief_id>.json this lane ships (comma list)
#   channel           the channel a kill or freeze row may name for this lane; empty: every
#                     channel row matches (fail closed)
#   undo              yes: undo-<slug>.yml exists and the adapter implements undo()
#   environment       the Actions environment (deployment branches: main) holding the lane key
#                     and the mkt-control App secrets
#   key_variable      the lane key's secret name in that environment
#   enabled_variable  the lane switch; exactly true opens the lane, anything else keeps it shut
#   t1_variable       the T1 switch: a push to live/<slug> ships only while it is exactly true
"""


class RegistryError(Exception):
    """policy/lanes.yaml cannot be read or breaks a rule."""


def slug_of(lane_id):
    if not isinstance(lane_id, str) or not base.LANE_ID_RE.match(lane_id):
        raise RegistryError("not a lane id (<tool slug>:<scope slug>, lowercase words joined by '-')")
    return lane_id.replace(":", "-")


def names(lane_id):
    """Every name a lane id derives: slug, environment, variables, workflows, concurrency group."""
    slug = slug_of(lane_id)
    up = slug.upper().replace("-", "_")
    return {
        "slug": slug,
        "environment": "lane-" + slug,
        "key_variable": "MKT_LANE_%s_KEY" % up,
        "enabled_variable": "MKT_LANE_%s_ENABLED" % up,
        "t1_variable": "MKT_LANE_%s_T1" % up,
        "ship_workflow": "ship-%s.yml" % slug,
        "undo_workflow": "undo-%s.yml" % slug,
        "ship_name": "ship-" + slug,
        "undo_name": "undo-" + slug,
        "concurrency": "ship-" + slug,
        "live_branch": "live/" + slug,
    }


def is_dryrun(lane_id):
    return isinstance(lane_id, str) and lane_id.startswith("dryrun:")


class Lane(object):
    """One registry entry, checked."""

    def __init__(self, entry):
        self.entry = dict(entry)
        self.id = entry["id"]
        self.slug = entry["slug"]
        self.adapter_name = entry["adapter"]
        self.agents = [a.strip() for a in entry["agents"].split(",") if a.strip()]
        self.channel = entry["channel"]
        self.undo = entry["undo"] == "yes"
        self.environment = entry["environment"]
        self.key_variable = entry["key_variable"]
        self.enabled_variable = entry["enabled_variable"]
        self.t1_variable = entry["t1_variable"]
        self.names = names(self.id)

    def adapter_class(self):
        m = _ADAPTER.match(self.adapter_name)
        if not m or m.group(1) in _NOT_ADAPTERS:
            raise RegistryError("lane %s: adapter must be lanes.<module>" % self.id)
        try:
            mod = importlib.import_module(self.adapter_name)
        except ImportError:
            raise RegistryError("lane %s: adapter module %s cannot be imported" % (self.id, self.adapter_name))
        cls = getattr(mod, "ADAPTER", None)
        if not (isinstance(cls, type) and issubclass(cls, base.Adapter)):
            raise RegistryError("lane %s: %s has no ADAPTER class derived from lanes.base.Adapter"
                                % (self.id, self.adapter_name))
        if cls.LANE != self.id:
            raise RegistryError("lane %s: %s serves the lane %s" % (self.id, self.adapter_name, cls.LANE or "?"))
        if self.undo and not cls.UNDO:
            raise RegistryError("lane %s: undo is yes but %s has no undo()" % (self.id, self.adapter_name))
        return cls

    def adapter(self, key=None):
        return self.adapter_class()(key=key)

    def as_dict(self):
        return {k: self.entry[k] for k in FIELDS}


def _entry_errors(e, n, doers):
    where = "lane %d" % n
    errors = []
    if not isinstance(e, dict):
        return ["%s is not a map" % where]
    missing = [k for k in FIELDS if k not in e]
    extra = [k for k in e if k not in FIELDS]
    if missing:
        errors.append("%s lacks %s" % (where, ", ".join(missing)))
    if extra:
        errors.append("%s has unknown keys %s" % (where, ", ".join(sorted(extra))))
    if missing:
        return errors
    lid = e["id"]
    try:
        derived = names(lid)
    except RegistryError as err:
        return errors + ["%s: %s" % (where, err)]
    where = "lane %s" % lid
    for k in DERIVED:
        if e[k] != derived[k]:
            errors.append("%s: %s must be %s" % (where, k, derived[k]))
    if not _ADAPTER.match(e["adapter"]) or _ADAPTER.match(e["adapter"]).group(1) in _NOT_ADAPTERS:
        errors.append("%s: adapter must be lanes.<module>" % where)
    agents = [a.strip() for a in e["agents"].split(",") if a.strip()]
    if not agents:
        errors.append("%s: agents is empty" % where)
    for a in agents:
        if a not in doers:
            errors.append("%s: agents names %s, which is not a doer of design/spec.json"
                          % (where, a if base.AGENT_RE.match(a) else "?"))
    if len(set(agents)) != len(agents):
        errors.append("%s: agents names an agent twice" % where)
    if e["channel"] and not _CHANNEL.match(e["channel"]):
        errors.append("%s: channel must be a lowercase slug or empty" % where)
    if e["undo"] not in ("yes", "no"):
        errors.append("%s: undo must be yes or no" % where)
    return errors


def parse(text, root=None):
    """The checked lanes of a policy/lanes.yaml text. Raises RegistryError listing every problem."""
    root = root or REPO_ROOT
    try:
        data = miniyaml.loads(text)
    except miniyaml.MiniYamlError as e:
        raise RegistryError("%s does not parse: %s" % (LANES_PATH, e))
    if list(data.keys()) != ["lanes"]:
        raise RegistryError("%s holds exactly one key, lanes" % LANES_PATH)
    rows = data["lanes"]
    if rows == "":
        rows = []
    if not isinstance(rows, list):
        raise RegistryError("lanes must be a list (lanes: [] when empty)")
    doers = set(spec.agent_ids(root)) - set(spec.control_ids(root))
    errors = []
    for n, e in enumerate(rows, 1):
        errors += _entry_errors(e, n, doers)
    if not errors:
        ids = [e["id"] for e in rows]
        slugs = [e["slug"] for e in rows]
        if len(set(ids)) != len(ids):
            errors.append("a lane id appears twice")
        if len(set(slugs)) != len(slugs):
            errors.append("two lanes have the same slug")
    if errors:
        raise RegistryError("; ".join(errors))
    return [Lane(e) for e in rows]


def load(root=None):
    root = root or REPO_ROOT
    path = os.path.join(root, *LANES_PATH.split("/"))
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        raise RegistryError("%s cannot be read" % LANES_PATH)
    return parse(text, root)


def get(lane_id, root=None, lanes=None):
    for lane in (lanes if lanes is not None else load(root)):
        if lane.id == lane_id:
            return lane
    raise RegistryError("lane %s is not in %s" % (lane_id if base.LANE_ID_RE.match(str(lane_id)) else "?",
                                                   LANES_PATH))


def render(lanes):
    """The file text for a list of entry dicts (FIELDS), in the given order."""
    body = miniyaml.dumps({"lanes": [{k: e[k] for k in FIELDS} for e in lanes]})
    return HEADER + body


def check_scopes(lane, root=None, scopes_text=None):
    """Errors when a lane other than dryrun:* is not a WL or spend grant of each of its agents."""
    if is_dryrun(lane.id):
        return []
    root = root or REPO_ROOT
    if scopes_text is None:
        try:
            with open(os.path.join(root, *SCOPES_PATH.split("/")), encoding="utf-8") as f:
                scopes_text = f.read()
        except OSError:
            return ["%s cannot be read" % SCOPES_PATH]
    try:
        grants = miniyaml.loads(scopes_text).get("grants") or []
    except miniyaml.MiniYamlError:
        return ["%s does not parse" % SCOPES_PATH]
    errors = []
    for a in lane.agents:
        hit = [g for g in grants if isinstance(g, dict) and g.get("agent") == a and g.get("lane") == lane.id
               and g.get("scope") in LIVE_SCOPES]
        if not hit:
            errors.append("lane %s: %s holds no WL or spend grant on it in %s" % (lane.id, a, SCOPES_PATH))
    return errors


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="registry.py", description="Read policy/lanes.yaml.")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("list", help="the lane ids")
    p = sub.add_parser("show", help="one lane with its derived names, as JSON")
    p.add_argument("lane")
    sub.add_parser("check", help="parse the file, import every adapter, check the scope grants")
    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help(sys.stderr)
        return 2
    try:
        lanes = load()
        if args.cmd == "list":
            for lane in lanes:
                print(lane.id)
            return 0
        if args.cmd == "show":
            lane = get(args.lane, lanes=lanes)
            print(json.dumps(dict(lane.as_dict(), **lane.names), indent=2, sort_keys=True))
            return 0
        errors = []
        for lane in lanes:
            try:
                lane.adapter_class()
            except RegistryError as e:
                errors.append(str(e))
            errors += check_scopes(lane)
        for e in errors:
            print("registry: %s" % e, file=sys.stderr)
        if errors:
            return 1
        print("registry: %d lane(s) ok" % len(lanes))
        return 0
    except RegistryError as e:
        print("registry: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
