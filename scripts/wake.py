#!/usr/bin/env python3
"""Wake or pause agents: git mv between agents-dormant/ and .claude/agents/, and keep
memory/enable-list.yaml in step. Run it through scripts/wake.sh.

  wake ID... [--dry-run]    agents-dormant/ID.md -> .claude/agents/ID.md, add to awake, drop from paused
  pause ID... [--dry-run]   .claude/agents/ID.md -> agents-dormant/ID.md, drop from awake, add to paused
  phase NAME [--dry-run]    set phase: to NAME, a phase of the product type's rollout, at most
                            one step after the current phase and never back
  gate yes|no [--dry-run]   set canvas_gate: (yes once canvas v1 is approved)

The file content never changes. The enable-list CI check enforces the phase caps, the
manager rule and the canvas gate; this script only moves files and rewrites the one key
the verb names. It refuses unknown ids and refuses to pause a control agent (controls
report to the owner, not to the CMO). canvas_gate must be merged in an earlier plan PR
before any channel agent wakes.

See docs/CONTRACTS.md sections 2, 3 and 8.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from lib import miniyaml, pack, spec  # noqa: E402

# The pack's folders (docs/CONTRACTS.md section 26): memory/ and agents-dormant/ sit under its root.
PACK = pack.active()
ROOT = pack.repo_root()
ENABLE_LIST = PACK.path("memory/enable-list.yaml")
DORMANT = PACK.dormant_dir
AWAKE = PACK.awake_dir
KEY_ORDER = ["product_type", "day0", "phase", "canvas_gate", "awake", "paused"]
HEADER = "# Owner: cmo. Data, not a memory section (docs/CONTRACTS.md section 8). Changed only in plan PRs and the Day 0 intake PR."
COMMENTS = {
    "product_type": "One of: Free online tool, Mobile app, Prosumer SaaS, B2B SaaS",
    "day0": "YYYY-MM-DD; week 0 of both clocks",
    "phase": "The rollout phase name, from design/spec.json",
    "canvas_gate": "yes once the Foundation exit approves canvas v1",
    "awake": "Agents with a file in .claude/agents/ (scripts/day0.sh and scripts/wake.sh keep this list)",
    "paused": "Agents paused by a plan PR",
}
DEFAULT_ENABLE_LIST = {"product_type": "", "day0": "", "phase": "", "canvas_gate": "no", "awake": [], "paused": []}


class WakeError(RuntimeError):
    pass


def read_enable_list(root=ROOT):
    path = os.path.join(root, ENABLE_LIST)
    data = dict(DEFAULT_ENABLE_LIST)
    if not os.path.isfile(path):
        return data
    try:
        loaded = miniyaml.load(path)
    except (miniyaml.MiniYamlError, OSError, UnicodeDecodeError) as e:
        raise WakeError("%s does not parse: %s" % (ENABLE_LIST, e))
    data.update(loaded)
    for key in ("awake", "paused"):
        value = data.get(key)
        if value in ("", None):
            data[key] = []
        elif not isinstance(value, list) or not all(isinstance(x, str) for x in value):
            raise WakeError("%s: %s must be a list of agent ids" % (ENABLE_LIST, key))
    return data


def _ordered(data):
    ordered = {}
    for key in KEY_ORDER:
        ordered[key] = data.get(key, DEFAULT_ENABLE_LIST[key])
    for key, value in data.items():
        if key not in ordered:
            ordered[key] = value
    for key in ("awake", "paused"):
        ordered[key] = sorted(set(ordered[key]))
    return ordered


def _split_comment(line):
    """Split 'key: value   # comment' into ('key: value', '# comment'), respecting quotes."""
    quote = None
    prev = " "
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = None
        elif ch in ("'", '"') and (prev.isspace() or prev in ":-[,"):
            quote = ch
        elif ch == "#" and prev.isspace():
            return line[:i].rstrip(), line[i:].rstrip()
        prev = ch
    return line.rstrip(), ""


def _render_key(key, value, comment):
    lines = miniyaml.dumps({key: value}).rstrip("\n").split("\n")
    if comment:
        first = lines[0]
        lines[0] = first + " " * max(1, 26 - len(first)) + comment
    return lines


def render_enable_list(data, old_text=None):
    """Render the enable list. With old_text, keep its comment lines and trailing comments."""
    ordered = _ordered(data)
    plain = HEADER + "\n" + miniyaml.dumps(ordered, comments=COMMENTS)
    if not old_text:
        return plain
    out = []
    seen = set()
    lines = old_text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        m = re.match(r"^([A-Za-z0-9_][A-Za-z0-9_.\-]*):", line)
        if not m:
            out.append(line)
            i += 1
            continue
        key = m.group(1)
        j = i + 1
        while j < len(lines) and lines[j][:1] in (" ", "\t") and lines[j].strip():
            j += 1
        if key in ordered and key not in seen:
            out.extend(_render_key(key, ordered[key], _split_comment(line)[1]))
            seen.add(key)
        else:
            out.extend(lines[i:j])
        i = j
    for key in ordered:
        if key not in seen:
            out.extend(_render_key(key, ordered[key], ""))
    text = "\n".join(out) + "\n"
    try:
        if miniyaml.loads(text) == miniyaml.loads(plain):
            return text
    except miniyaml.MiniYamlError:
        pass
    return plain


def enable_list_text(root=ROOT):
    path = os.path.join(root, ENABLE_LIST)
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as f:
        return f.read()


def write_enable_list(data, root=ROOT, dry_run=False):
    """Write memory/enable-list.yaml. Returns True when the content changed."""
    old = enable_list_text(root)
    new = render_enable_list(data, old)
    if old is not None:
        try:
            if miniyaml.loads(old) == miniyaml.loads(new):
                return False
        except miniyaml.MiniYamlError:
            pass
    if not dry_run:
        path = os.path.join(root, ENABLE_LIST)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(new)
    return True


def in_git_worktree(root=ROOT):
    try:
        p = subprocess.run(["git", "-C", root, "rev-parse", "--is-inside-work-tree"],
                           capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return p.returncode == 0 and p.stdout.strip() == "true"


def move(src_rel, dst_rel, root=ROOT):
    """git mv src dst; plain rename when the file is not tracked. Returns a note or ''."""
    src = os.path.join(root, src_rel)
    dst = os.path.join(root, dst_rel)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if in_git_worktree(root):
        p = subprocess.run(["git", "-C", root, "mv", "--", src_rel, dst_rel],
                           capture_output=True, text=True, timeout=60)
        if p.returncode == 0:
            return ""
    shutil.move(src, dst)
    return " (plain rename: the file is not tracked by git)"


def agent_state(agent_id, root=ROOT):
    dormant = os.path.isfile(os.path.join(root, DORMANT, agent_id + ".md"))
    awake = os.path.isfile(os.path.join(root, AWAKE, agent_id + ".md"))
    if dormant and awake:
        return "both"
    if awake:
        return "awake"
    if dormant:
        return "dormant"
    return "missing"


def plan_moves(verb, ids, root=ROOT):
    """Validate everything first. Returns a list of (id, src, dst) or (id, None, None) for no-ops."""
    known = set(spec.agent_ids(root))
    unknown = [i for i in ids if i not in known]
    if unknown:
        raise WakeError("unknown agent id: " + ", ".join(unknown))
    if verb == "pause":
        controls = [i for i in ids if i in set(spec.control_ids(root))]
        if controls:
            raise WakeError("control agents report to the owner and are not paused by a plan: " + ", ".join(controls))
    moves = []
    for agent_id in ids:
        state = agent_state(agent_id, root)
        if state == "both":
            raise WakeError("%s has a file in both %s/ and %s/; fix that by hand first" % (agent_id, DORMANT, AWAKE))
        if state == "missing":
            raise WakeError("%s has no file in %s/ or %s/" % (agent_id, DORMANT, AWAKE))
        if verb == "wake":
            if state == "awake":
                moves.append((agent_id, None, None))
            else:
                moves.append((agent_id, "%s/%s.md" % (DORMANT, agent_id), "%s/%s.md" % (AWAKE, agent_id)))
        else:
            if state == "dormant":
                moves.append((agent_id, None, None))
            else:
                moves.append((agent_id, "%s/%s.md" % (AWAKE, agent_id), "%s/%s.md" % (DORMANT, agent_id)))
    return moves


def apply(verb, ids, root=ROOT, dry_run=False, emit=print):
    """Wake or pause. Returns 0. Raises WakeError before changing anything when an id is bad."""
    ids = list(dict.fromkeys(ids))
    data = read_enable_list(root)
    moves = plan_moves(verb, ids, root)
    prefix = "would " if dry_run else ""
    for agent_id, src, dst in moves:
        if src is None:
            emit("%s %s: already %s" % (verb, agent_id, "awake" if verb == "wake" else "dormant"))
            continue
        note = "" if dry_run else move(src, dst, root)
        emit("%s%s %s: %s -> %s%s" % (prefix, verb, agent_id, src, dst, note))
    awake = set(data["awake"])
    paused = set(data["paused"])
    if verb == "wake":
        awake.update(ids)
        paused.difference_update(ids)
    else:
        awake.difference_update(ids)
        paused.update(ids)
    data["awake"] = sorted(awake)
    data["paused"] = sorted(paused)
    changed = write_enable_list(data, root, dry_run)
    emit((prefix + "update " + ENABLE_LIST) if changed else ("unchanged " + ENABLE_LIST))
    return 0


def _rewrite_scalar(text, key, value):
    """text with only the line of KEY rewritten (comment kept), or None when that is not possible."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if re.match(r"^%s:" % re.escape(key), line):
            lines[i] = _render_key(key, value, _split_comment(line)[1])[0]
            return "\n".join(lines) + "\n"
    return None


def set_key(key, value, root=ROOT, dry_run=False, emit=print):
    """Rewrite one scalar key of the enable list, and nothing else. Returns 0."""
    data = read_enable_list(root)
    old = str(data.get(key, "")).strip()
    data[key] = value
    old_text = enable_list_text(root)
    new_text = _rewrite_scalar(old_text, key, value) if old_text else None
    try:
        exact = new_text is not None and miniyaml.loads(new_text) == miniyaml.loads(render_enable_list(data))
    except miniyaml.MiniYamlError:
        exact = False
    if exact:
        changed = new_text != old_text
        if changed and not dry_run:
            with open(os.path.join(root, ENABLE_LIST), "w", encoding="utf-8") as f:
                f.write(new_text)
    else:
        changed = write_enable_list(data, root, dry_run)
    prefix = "would " if dry_run else ""
    if changed:
        emit("%sset %s: %s -> %s in %s" % (prefix, key, old or '""', value, ENABLE_LIST))
    else:
        emit("unchanged %s (%s is already %s)" % (ENABLE_LIST, key, value))
    return 0


def set_phase(name, root=ROOT, dry_run=False, emit=print):
    """Move phase: to NAME, one step forward at most. Raises WakeError."""
    data = read_enable_list(root)
    pt = str(data.get("product_type", "")).strip()
    rollout = spec.rollout(pt, root) if pt else None
    if rollout is None:
        raise WakeError("%s has no product_type of a rollout; run Day 0 first" % ENABLE_LIST)
    names = [ph["name"] for ph in rollout["phases"]]
    if name not in names:
        raise WakeError("not a phase of the %s rollout; one of: %s" % (rollout["productType"], "; ".join(names)))
    current = str(data.get("phase", "")).strip()
    if current in names:
        ci, ni = names.index(current), names.index(name)
        if ni < ci or ni > ci + 1:
            raise WakeError("the phase moves at most one step forward and never back (current: %s)" % current)
    return set_key("phase", name, root, dry_run, emit)


def set_gate(value, root=ROOT, dry_run=False, emit=print):
    if value not in ("yes", "no"):
        raise WakeError("gate takes yes or no")
    return set_key("canvas_gate", value, root, dry_run, emit)


def main(argv=None):
    p = argparse.ArgumentParser(prog="scripts/wake.sh",
                                description="Wake or pause agents, or set the enable list's phase or canvas gate.")
    p.add_argument("verb", choices=["wake", "pause", "phase", "gate"])
    p.add_argument("args", nargs="+", metavar="ARG",
                   help="agent ids (wake, pause), a phase name (phase) or yes|no (gate)")
    p.add_argument("--dry-run", action="store_true", help="print the changes, write nothing")
    a = p.parse_args(argv)
    try:
        if a.verb == "phase":
            return set_phase(" ".join(a.args).strip(), ROOT, a.dry_run)
        if a.verb == "gate":
            if len(a.args) != 1:
                raise WakeError("gate takes one word: yes or no")
            return set_gate(a.args[0], ROOT, a.dry_run)
        return apply(a.verb, a.args, ROOT, a.dry_run)
    except WakeError as e:
        sys.stderr.write("wake: %s\n" % e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
