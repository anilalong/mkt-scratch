#!/usr/bin/env python3
"""enable-list: the wake list in memory/enable-list.yaml follows the rollout rules.

Applies when the pull request changes memory/enable-list.yaml, .claude/agents/**
or agents-dormant/**. Not applicable before Day 0: product_type and day0 empty and no
agent file in .claude/agents/, on the head and on the merge base alike (a PR that blanks
a Day 0 enable list is checked, and fails). Rules (roadmap Phase 3 "Wake list",
docs/CONTRACTS.md section 8):

- product-type   product_type is one of the four rollout product types.
- day0           day0 is a YYYY-MM-DD date, at most one day after the check date (a
                 run zone ahead of UTC, MKT_TZ); a newly set day0 lies within 14 days
                 before today; once set on the base it never changes, and neither does
                 product_type.
- control-moved  a control agent awake on the base stays awake, and no control agent is
                 listed in paused.
- phase          phase is a phase name of the product type's rollout, and a PR moves it
                 at most one phase forward and never back.
- canvas-gate    canvas_gate is yes or no.
- unknown-id     every id in awake, paused and .claude/agents/ is a spec agent id.
- awake-files    awake equals the ids of the files in .claude/agents/, no duplicates.
- paused-awake   no paused agent has a file in .claude/agents/.
- manager        every awake agent's manager is awake or is "human".
- cap            12 while phase is the first rollout phase, else 25 through week 13
                 and 30 from week 14, weeks counted from day0. A department that the
                 rollout lists under departments (the office, finance) is not counted
                 here: it has its own cap there (docs/CONTRACTS.md section 27.1).
- wake-phase     a newly woken agent belongs to a rollout phase up to the next phase
                 after the current one (the base's phase), or to a phase of its
                 department that starts from one of those rollout phases.
- wake-channel   a channel agent (pods organic, paid, lifecycle) wakes only when the
                 base already has canvas_gate: yes.
"""

import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from checks import common  # noqa: E402
from lib import miniyaml, spec  # noqa: E402

CHECK = "enable-list"
ENABLE_LIST = "memory/enable-list.yaml"
AWAKE_DIR = ".claude/agents"
DORMANT_DIR = "agents-dormant"
CHANNEL_PODS = ("organic", "paid", "lifecycle")
FIRST_PHASE_CAP = 12
CAP_BEFORE = 25
CAP_AFTER = 30
# The spec says "25 through week 13, 30 after"; week 0 is day0 to day0 + 6.
CAP_AFTER_FROM_WEEK = 14
NEW_DAY0_MAX_AGE_DAYS = 14
# Run dates follow MKT_TZ (docs/CONTRACTS.md section 1); the check date is UTC, so a
# zone ahead of UTC can write a day0 one day after it.
DAY0_ZONE_SLACK_DAYS = 1


def _awake_files(sha):
    return [n[:-3] for n in common.list_dir(sha, AWAKE_DIR) if n.endswith(".md")]


def _load(sha):
    """(data, error) for the enable list at a commit. data is None when the file is absent."""
    text = common.show(sha, ENABLE_LIST)
    if text is None:
        return None, None
    try:
        data = miniyaml.loads(text)
    except miniyaml.MiniYamlError:
        return None, "parse"
    return data, None


def _str(data, key):
    v = data.get(key, "") if data else ""
    return v.strip() if isinstance(v, str) else None


def _list(data, key):
    v = data.get(key, []) if data else []
    if v == "":
        return []
    if isinstance(v, list) and all(isinstance(x, str) for x in v):
        return [x.strip() for x in v]
    return None


def _phase_index(rollout, name):
    for i, ph in enumerate(rollout["phases"]):
        if ph["name"] == name:
            return i
    return None


def _department_rows(product_type, root):
    """[(department id, cap, pods, phases)] for the departments with their own cap and phases in
    the rollout of the product type. A cap that is not a whole number of 0 or more counts as 0,
    and a department the spec does not name has no pods: both fail closed."""
    pods = dict((d.get("id"), [p for p in (d.get("pods") or []) if isinstance(p, str)])
                for d in spec.departments(root))
    rows = []
    for row in spec.department_rollout(product_type, root):
        dept = row.get("department")
        cap = row.get("cap")
        if not isinstance(cap, int) or isinstance(cap, bool) or cap < 0:
            cap = 0
        phases = [ph for ph in (row.get("phases") or []) if isinstance(ph, dict)]
        rows.append((dept, cap, pods.get(dept, []), phases))
    return rows


def _own_cap(agent_ids, dept_rows, pod_of):
    """{agent id: department id} for the agents whose pod belongs to a department with its own cap."""
    out = {}
    for dept, _cap, pods, _phases in dept_rows:
        for i in agent_ids:
            if pod_of(i) in pods:
                out[i] = dept
    return out


def _department_counts(own_cap, dept_rows):
    """[(department id, agents awake, cap)] in the order of the rollout."""
    return [(dept, sum(1 for i in own_cap if own_cap[i] == dept), cap) for dept, cap, _pods, _phases in dept_rows]


def _department_wakes(dept_rows, rollout, last, pod_of):
    """The agents that the departments' own phases allow to wake while the rollout is at most at
    phase index last. A phase of a department opens with the rollout phase it names in "from"; an
    unknown name opens never. An agent listed there counts only when its pod is of that
    department, so a department cannot list the agents of another."""
    allowed = set()
    for _dept, _cap, pods, phases in dept_rows:
        for ph in phases:
            start = _phase_index(rollout, ph.get("from"))
            if start is None or start > last:
                continue
            allowed.update(i for i in (ph.get("agents") or []) if isinstance(i, str) and pod_of(i) in pods)
    return allowed


def run():
    base, head = common.pr_context()
    changes = common.changed_files(base, head)
    relevant = False
    for c in changes:
        for p in c.paths():
            if p == ENABLE_LIST or p.startswith(AWAKE_DIR + "/") or p.startswith(DORMANT_DIR + "/"):
                relevant = True
    if not relevant:
        return common.not_applicable(CHECK, "no change to the enable list or agent files")

    head_data, head_err = _load(head)
    head_files = _awake_files(head)
    head_pt = _str(head_data, "product_type") if head_data is not None else ""
    head_day0 = _str(head_data, "day0") if head_data is not None else ""

    # "Base" is the merge base, the same commit the changed-file list is computed from.
    merge_base = common.git(["merge-base", base, head]).stdout.decode("utf-8").strip()
    base_data, _base_err = _load(merge_base)
    base_pt = _str(base_data, "product_type") or ""
    base_day0 = _str(base_data, "day0") or ""
    base_phase = _str(base_data, "phase") or ""
    base_gate = _str(base_data, "canvas_gate") or ""
    base_files = set(_awake_files(merge_base))

    if head_err is None and not head_pt and not head_day0 and not head_files:
        if not base_pt and not base_day0 and not base_files:
            return common.not_applicable(CHECK, "before Day 0: product_type is empty and no agent is awake")
        # The base is past Day 0: blanking the enable list is checked like any change.

    report = common.Report(CHECK)
    if head_err:
        report.fail("parse", ENABLE_LIST, "does not parse as the enable-list format")
        return report.finish("")
    if head_data is None:
        report.fail("parse", ENABLE_LIST, "missing while agents are awake")
        return report.finish("")

    root = common.CODE_ROOT
    known = set(spec.agent_ids(root))
    controls = set(spec.control_ids(root))
    now = common.now_date(head)

    # Scalars and lists.
    product_type = head_pt
    day0 = _str(head_data, "day0")
    phase = _str(head_data, "phase")
    gate = _str(head_data, "canvas_gate")
    awake = _list(head_data, "awake")
    paused = _list(head_data, "paused")
    for key, val in (("product_type", product_type), ("day0", day0), ("phase", phase), ("canvas_gate", gate)):
        if val is None:
            report.fail("parse", key, "must be a single value")
    for key, val in (("awake", awake), ("paused", paused)):
        if val is None:
            report.fail("parse", key, "must be a list of agent ids")
    if not report.ok:
        return report.finish("")

    rollout = spec.rollout(product_type, root) if product_type else None
    if not product_type or product_type not in spec.product_types(root) or rollout is None:
        report.fail("product-type", "product_type", "must be exactly one of: " + ", ".join(spec.product_types(root)))
    if gate not in ("yes", "no"):
        report.fail("canvas-gate", "canvas_gate", "must be yes or no")

    day0_date = common.parse_date(day0) if day0 else None
    if day0_date is None:
        report.fail("day0", "day0", "must be a YYYY-MM-DD date once agents are awake")
    elif day0_date > now + datetime.timedelta(days=DAY0_ZONE_SLACK_DAYS):
        report.fail("day0", "day0", "is more than %d day after the check date %s"
                    % (DAY0_ZONE_SLACK_DAYS, now.isoformat()))
    if base_day0:
        if day0 != base_day0:
            report.fail("day0", "day0", "is set on the base branch and may not change")
        if product_type != base_pt:
            report.fail("product-type", "product_type", "may not change once day0 is set")
    elif day0_date is not None and (common.now_date(None) - day0_date).days > NEW_DAY0_MAX_AGE_DAYS:
        # Measured to today, not to the head commit date: a backdated commit must not
        # carry a backdated day0 that later raises the cap.
        report.fail("day0", "day0", "a newly set day0 must lie within %d days before today"
                    % NEW_DAY0_MAX_AGE_DAYS)

    phase_idx = None
    if rollout is not None:
        phase_idx = _phase_index(rollout, phase)
        if phase_idx is None:
            report.fail("phase", "phase", "must be a phase name of the %s rollout" % product_type)

    # Ids.
    for listname, ids in (("awake", awake), ("paused", paused), (AWAKE_DIR, head_files)):
        for i in ids:
            if i not in known:
                report.fail("unknown-id", "%s: %s" % (listname, i), "not an agent id in design/spec.json")
    for listname, ids in (("awake", awake), ("paused", paused)):
        seen = set()
        for i in ids:
            if i in seen:
                report.fail("awake-files", "%s: %s" % (listname, i), "listed twice")
            seen.add(i)

    awake_set = set(awake)
    file_set = set(head_files)
    for i in sorted(awake_set - file_set):
        report.fail("awake-files", "awake: " + i, "listed awake but %s/%s.md does not exist" % (AWAKE_DIR, i))
    for i in sorted(file_set - awake_set):
        report.fail("awake-files", "%s/%s.md" % (AWAKE_DIR, i), "agent file exists but the id is not in awake")
    for i in sorted(set(paused) & file_set):
        report.fail("paused-awake", "%s/%s.md" % (AWAKE_DIR, i), "a paused agent may not be in .claude/agents/")

    # Controls report to the owner: once awake they stay awake.
    for i in sorted((base_files & controls) - file_set):
        report.fail("control-moved", "%s/%s.md" % (AWAKE_DIR, i),
                    "a control agent awake on the base stays awake; plans never pause or move controls")
    for i in sorted(set(paused) & controls):
        report.fail("control-moved", "paused: " + i, "control agents are never paused")

    # Managers.
    for i in sorted(file_set):
        if i not in known:
            continue
        mgr = spec.manager_of(i, root)
        if mgr != "human" and mgr not in file_set:
            report.fail("manager", "%s/%s.md" % (AWAKE_DIR, i), "manager %s is not awake" % mgr)

    # Departments with their own cap and phases (the office, finance). Their agents are not counted
    # toward the phase cap below.
    dept_rows = _department_rows(product_type, root) if rollout is not None else []

    def pod_of(agent_id):
        return spec.pod_of(agent_id, root)

    own_cap = _own_cap([i for i in file_set if i in known], dept_rows, pod_of)
    counted = set(i for i in file_set if i not in own_cap)

    # Cap. The week clock runs from the base's day0 when it is set, so a PR cannot move it.
    clock = common.parse_date(base_day0) if base_day0 else None
    clock = clock or day0_date
    if rollout is not None and phase_idx is not None and clock is not None:
        if phase_idx == 0:
            cap = FIRST_PHASE_CAP
            why = "first rollout phase"
        else:
            week = max(0, (now - clock).days) // 7
            cap = CAP_AFTER if week >= CAP_AFTER_FROM_WEEK else CAP_BEFORE
            why = "week %d after day0" % week
        if len(counted) > cap:
            report.fail("cap", AWAKE_DIR, "%d agents awake; the cap is %d (%s)" % (len(counted), cap, why))
        else:
            report.note("%d agents awake, cap %d (%s)" % (len(counted), cap, why))
        for dept, n, dept_cap in _department_counts(own_cap, dept_rows):
            if n > dept_cap:
                report.fail("cap", AWAKE_DIR, "%d agents of the %s department awake; its cap is %d"
                            % (n, dept, dept_cap))
            elif n:
                report.note("%d of the %s department awake, cap %d (not counted above)" % (n, dept, dept_cap))

    # Phase moves and new wakes.
    newly = sorted(file_set - base_files)
    if rollout is not None and phase_idx is not None:
        current_idx = phase_idx
        if base_day0 and base_pt == product_type:
            b_idx = _phase_index(rollout, base_phase)
            if b_idx is None:
                # The base holds no valid phase: allow wakes up to the second phase only.
                current_idx = 0
            else:
                if phase_idx < b_idx or phase_idx > b_idx + 1:
                    report.fail("phase", "phase", "may move at most one phase forward per PR and never back")
                current_idx = b_idx
        elif phase_idx != 0:
            report.fail("phase", "phase", "the Day 0 enable list starts in the first rollout phase")
            current_idx = 0
        last = min(current_idx + 1, len(rollout["phases"]) - 1)
        allowed = set()
        for ph in rollout["phases"][: last + 1]:
            allowed.update(ph["agents"])
        allowed.update(_department_wakes(dept_rows, rollout, last, pod_of))
        for i in newly:
            if i in known and i not in allowed:
                report.fail("wake-phase", "%s/%s.md" % (AWAKE_DIR, i),
                            "not in the current or next rollout phase (%s)" % rollout["phases"][last]["name"])

    for i in newly:
        if i in known and spec.pod_of(i, root) in CHANNEL_PODS:
            if not (base_gate == "yes" and gate == "yes"):
                report.fail("wake-channel", "%s/%s.md" % (AWAKE_DIR, i),
                            "a channel agent wakes only after canvas_gate: yes is merged")

    if newly:
        report.note("newly awake: " + ", ".join(newly))
    return report.finish("the wake list follows the rollout rules")


if __name__ == "__main__":
    common.main(CHECK, run)
