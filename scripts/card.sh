#!/bin/bash
# Result card and brief tooling.
# Usage: scripts/card.sh <new|validate|hash|brief-check|today|due|prs|show|close-briefs|rerun|rework|request-check|ask-check|directive-next|directive-check|directives> ...
# See scripts/card.py and docs/CONTRACTS.md sections 5, 6, 20, 27.4 and 29.3.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$here/card.py" "$@"
