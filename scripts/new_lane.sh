#!/bin/bash
# Register a write-live lane in policy/lanes.yaml and render .github/workflows/ship-<slug>.yml and
# undo-<slug>.yml from .github/lane-templates/. See scripts/new_lane.py.
# Owner tool: writes refuse to run when ROLE, CLAUDE_CODE_REMOTE or GITHUB_ACTIONS is set;
# --check writes nothing and runs anywhere.
# Usage: scripts/new_lane.sh --lane <tool>:<scope> --adapter lanes.<module> --agents <id,...>
#                            [--channel <slug>] [--undo yes|no]
#        scripts/new_lane.sh --check
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$here/new_lane.py" "$@"
