#!/usr/bin/env python3
"""agents-drift: every agent file and policy/scopes.yaml equal the generator's output.

Runs scripts/gen_agents.py's check (the base commit's code) on the pull request head's tree:
design/spec.json, design/agent-models.json, memory/enable-list.yaml, agents-dormant/,
.claude/agents/ and policy/scopes.yaml, all read from git objects at HEAD_SHA.

Applies when the pull request changes one of those paths or the generator's code
(GENERATOR_CODE). Any other pull request: not applicable. Rules (docs/CONTRACTS.md, the section
"Agent generator and tool scopes"):

- drift    an agent file in the folder memory/enable-list.yaml names is missing or differs
           from the generator's output, or policy/scopes.yaml is missing or is not the
           generator's output for design/spec.json and the levels it records.
- layout   an agent file in the other folder (a move without the enable list, or a second
           copy), or a .md file in either folder that is not a spec agent.
- trust    policy/scopes.yaml records levels that differ from control/trust.yaml and the pull
           request changed them; or control/trust.yaml cannot be read while the switch is on.
- input    an input does not parse, or the tools field holds a format the generator does
           not know.

Trust levels: while MKT_CONTROL_ENABLED is exactly `true`, control/trust.yaml is read from
control-state through the contents API with GH_TOKEN (GITHUB_TOKEN, contents: read); any
failure fails the check (fail closed). While the switch is off the seed levels of section 7
apply (only the owner changes trust.yaml then). When policy/scopes.yaml records the base's
levels and only control-state moved since (a promotion or a demotion), the check passes with a
note asking the owner to regenerate.

Exit codes: 0 pass or not applicable, 1 a rule failed, 2 the check could not run.
Output names paths, rule ids and agent ids, never file content.
"""

import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from checks import common  # noqa: E402
import gen_agents  # noqa: E402
from control import gh, state_commit, switch  # noqa: E402

CHECK = "agents-drift"
INPUT_FILES = (gen_agents.SPEC_FILE, gen_agents.MODELS_FILE, gen_agents.ENABLE_LIST, gen_agents.SCOPES_PATH)
AGENT_DIRS = (gen_agents.DORMANT_DIR, gen_agents.AWAKE_DIR)
# The code whose output this check compares. A pull request that changes it is checked with
# the base commit's copy; the note asks the owner to regenerate after the merge.
GENERATOR_CODE = (
    "scripts/gen_agents.py", "scripts/gen_agents.sh", "scripts/export_agents.py", "scripts/lib/spec.py",
    "scripts/lib/paths.py", "scripts/lib/miniyaml.py", "scripts/lib/pack.py", "scripts/control/ladder.py",
    "scripts/checks/agents-drift.py",
)
SEED_LABEL = "the seed levels of docs/CONTRACTS.md section 7 (MKT_CONTROL_ENABLED is not exactly true)"
LIVE_LABEL = "control/trust.yaml on control-state"
FIX = ("Fix: the owner runs scripts/gen_agents.sh --trust-ref origin/control-state on the branch (after "
       "git fetch origin control-state) and pushes the result; scripts/wake.sh moves agent files.")


def _is_tree_path(path):
    if path in INPUT_FILES:
        return True
    return any(path.startswith(d + "/") for d in AGENT_DIRS)


def _materialize(sha, root):
    """Copy the generator's inputs and outputs at a commit into a temporary tree."""
    paths = list(INPUT_FILES)
    for d in AGENT_DIRS:
        paths += ["%s/%s" % (d, name) for name in common.list_dir(sha, d)]
    for p in paths:
        data = common.show_bytes(sha, p)
        if data is None:
            continue
        local = os.path.join(root, *p.split("/"))
        if not os.path.isdir(os.path.dirname(local)):
            os.makedirs(os.path.dirname(local))
        with open(local, "wb") as f:
            f.write(data)


def _trust(sp, report):
    """(trust, label) or (None, None) after a failure is reported."""
    if not switch.enabled():
        return gen_agents.seed_trust(sp), SEED_LABEL
    try:
        text, _sha = state_commit.read(gen_agents.TRUST_PATH)
    except (state_commit.StateError, gh.GhError) as e:
        report.fail("trust", gen_agents.TRUST_PATH,
                    "cannot read it from control-state through the API (%s); the check fails closed "
                    "while MKT_CONTROL_ENABLED is true" % _short(str(e)))
        return None, None
    if text is None:
        report.fail("trust", gen_agents.TRUST_PATH,
                    "not found on control-state; the check fails closed while MKT_CONTROL_ENABLED is true")
        return None, None
    try:
        trust, notes = gen_agents.trust_from_text(text, sp)
    except gen_agents.GenError as e:
        report.fail("trust", gen_agents.TRUST_PATH, _short(str(e)))
        return None, None
    for n in notes:
        report.note(n)
    return trust, LIVE_LABEL


def _short(text, n=200):
    s = " ".join(text.split())
    return s if len(s) <= n else s[: n - 3] + "..."


def run():
    base, head = common.pr_context()
    changes = common.changed_files(base, head)
    touched = sorted(set(p for c in changes for p in c.paths()))
    tree = [p for p in touched if _is_tree_path(p)]
    code = [p for p in touched if p in GENERATOR_CODE]
    if not tree and not code:
        return common.not_applicable(CHECK, "no agent file, generator input, generator code or "
                                            "policy/scopes.yaml changed")

    report = common.Report(CHECK)
    merge_base = common.git(["merge-base", base, head]).stdout.decode("utf-8").strip()
    tmp = tempfile.mkdtemp(prefix="mkt-agents-drift-")
    try:
        _materialize(head, tmp)
        try:
            sp, _models, _awake, _rendered = gen_agents.load_inputs(tmp)
        except gen_agents.GenError as e:
            report.fail("input", "head", _short(str(e)))
            return report.finish("")
        trust, label = _trust(sp, report)
        if trust is None:
            return report.finish("")
        try:
            findings, notes = gen_agents.check_tree(
                tmp, trust, label, base_scopes=common.show(merge_base, gen_agents.SCOPES_PATH), pull_request=True)
        except gen_agents.GenError as e:
            report.fail("input", "head", _short(str(e)))
            return report.finish("")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    for rule, path, detail in findings:
        report.fail(rule, path, detail)
    for n in notes:
        report.note(n)
    if code:
        report.note("the pull request changes generator code (%s); this run used the base commit's generator. "
                    "If the new code renders differently, regenerate in a follow-up pull request after the merge"
                    % ", ".join(code))
    report.note("trust levels from " + label)
    result = report.finish("every agent file and policy/scopes.yaml match the generator")
    if findings:
        print(FIX)
        common.write_summary(["", FIX])
    return result


if __name__ == "__main__":
    common.main(CHECK, run)
