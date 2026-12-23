#!/bin/bash
# Export the agent files from design/spec.json. See scripts/export_agents.py.
# Arguments pass through: --check, --ids a,b, --out DIR, --models FILE (relative to the
# repository root). The model: line of each file comes from design/agent-models.json.
set -euo pipefail
cd "$(dirname "$0")/.."
exec python3 scripts/export_agents.py "$@"
