#!/bin/bash
# Day 0: validate memory/00-intake.md, write plan/foundation.md, wake the 12 Foundation agents,
# update memory/enable-list.yaml and write .mkt/first-wake.txt. Used by /intake.
# Usage: scripts/day0.sh [--date YYYY-MM-DD] [--dry-run]
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$here/day0.py" "$@"
