#!/bin/bash
# Write every agent file and policy/scopes.yaml from design/spec.json, design/agent-models.json,
# memory/enable-list.yaml and control/trust.yaml. See scripts/gen_agents.py.
# Owner tool: writes refuse to run when ROLE, CLAUDE_CODE_REMOTE or GITHUB_ACTIONS is set;
# --check writes nothing and runs anywhere.
# Usage: scripts/gen_agents.sh [--check] [--trust FILE | --trust-ref REF]
#   after a promotion or demotion: git fetch origin control-state
#                                  scripts/gen_agents.sh --trust-ref origin/control-state
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$here/gen_agents.py" "$@"
