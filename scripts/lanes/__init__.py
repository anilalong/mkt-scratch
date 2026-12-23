"""Write-live lanes (roadmap Phase 4; docs/CONTRACTS.md section 22).

A lane is one kind of live action on one vendor, named `<tool slug>:<scope slug>`. Each lane
has one adapter module here and one entry in `policy/lanes.yaml`.

Modules:

    base         the adapter interface (validate, do, undo, the lower-only protocol read_cap,
                 pause and a conditional lower) and the parser of the action file
                 actions/<brief_id>.json
    registry     reads and checks policy/lanes.yaml; derives a lane's slug, Actions environment,
                 key variable, switch variables and workflow names; loads its adapter
    dryrun_noop  the lane dryrun:noop: an adapter that makes no network call and returns what it
                 would do; the drills use it

Nothing here runs in an agent session. scripts/control/ship.py and undo.py call the adapters in
the no-model jobs of ship-<slug>.yml and undo-<slug>.yml after every check has passed;
scripts/control/lower.py calls only the lower-only protocol, in the heartbeat's check step and
lower job (docs/CONTRACTS.md sections 22.2, 23.10 and 24.5).
"""

import os
import sys

LANES_DIR = os.path.dirname(os.path.abspath(__file__))
SCRIPTS_DIR = os.path.dirname(LANES_DIR)
REPO_ROOT = os.path.dirname(SCRIPTS_DIR)

if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)
