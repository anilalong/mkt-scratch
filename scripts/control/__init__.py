"""Control plane helpers for the GitHub Actions control workflows (docs/CONTRACTS.md section 16).

Modules:

    gh            thin wrapper over the gh CLI (JSON in and out, retries, clear errors)
    github        statuses, comments, labels, pull requests, issues, branch + file + PR
    state_commit  the only writer of the control-state branch (contents API, sha precondition)
    bundle        the review bundle a model job reads (.mkt/control/bundle/)
    verdict       validators for the verdict files a model job writes
    render_prompt renders .github/control/prompts/<name>.md into .mkt/control/prompt.md
    switch        the control-plane switch MKT_CONTROL_ENABLED (exactly "true" is on)
    limits        the model jobs' turns, budget and timeout from variables, clamped to ceilings

Workflow scripts (one per no-model job; README.md lists which job runs which):

    precheck, post_check, ledger_check,    control-check (freeze_commit: the freeze path of the
      freeze_commit, check_copy              ledger job, CONTRACTS.md 23.9; check_copy: the App's
                                           copy of control/check, the app-copy job)
    post_premortem                         control-premortem
    sweep_scan, sweep_apply                control-sweep
    scorecard_collect, scorecard_publish   scorecard
    trust_apply, ladder                    trust (ladder: the 16.6 rules, shared)
    heartbeat, guardrails_eval             heartbeat (guardrails_eval: the numeric guardrails)
    takedown_dispatch, t1_digest           heartbeat (the takedown dispatch; the daily T1 digest)
    lower                                  heartbeat (budget_controller's lower-only path: the
                                           check step and the lower job)
    kill_apply, stop_all                   kill
    merge_audit                            merge-audit (the tripwire for a machine-account pull
                                           request merged without your approval; not gated)
    gate_t1, t1_merge                      gate-t1 (Phase 4, the T1 gate and its merge)
    ship, undo                             ship-<slug> and undo-<slug> (Phase 4, the lane jobs;
                                           the adapters are in scripts/lanes/)
    data_pull_google                       data-pull-google (section 21, the Search Console snapshot;
                                           not a control workflow, its own switch)

Each module is importable (scripts/ on sys.path, then `from control import gh`) and runs as
a script with its own CLI. See scripts/control/README.md.
"""

import os
import sys

CONTROL_DIR = os.path.dirname(os.path.abspath(__file__))
SCRIPTS_DIR = os.path.dirname(CONTROL_DIR)

if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from lib import pack as _pack  # noqa: E402

# The repository root of this core: the folder above scripts/ (marketing), or two above
# eng/core/ in an installed pack (docs/CONTRACTS.md section 26).
REPO_ROOT = _pack.repo_root()

# The control workflows (docs/CONTRACTS.md section 16.1), and gate-t1 (section 23.6: its post
# job writes one gate-t1 line in control/ledger/controls.md per review). Commit messages on
# control-state start with one of these names, or with "owner".
WORKFLOWS = (
    "control-check", "control-premortem", "control-sweep", "scorecard", "trust", "heartbeat", "kill", "gate-t1",
)
