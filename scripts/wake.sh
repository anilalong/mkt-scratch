#!/bin/bash
# Wake or pause agents (git mv between agents-dormant/ and .claude/agents/) and update
# memory/enable-list.yaml, or set its phase or canvas gate.
# Usage: scripts/wake.sh <wake|pause> ID... [--dry-run]
#        scripts/wake.sh phase "NAME" [--dry-run]
#        scripts/wake.sh gate yes|no [--dry-run]
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$here/wake.py" "$@"
