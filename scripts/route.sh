#!/bin/bash
# Approval router: prints {"tier","blocked","reasons","approver","sla"} as one JSON line.
# Usage: scripts/route.sh --action KEY [signals]   (scripts/route.sh --help, --list-actions)
# See docs/CONTRACTS.md section 12.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$here/route.py" "$@"
