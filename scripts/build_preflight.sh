#!/bin/bash
# Build preflight: the checks of a build session before its first edit (rules E3, E4 and E5).
# One line "BUILD ALERT <rule>: <what is wrong>. Fix: <one step>." for each rule that fails, exit 2.
# Owner tool: it writes nothing, and it is not on the session script list. See scripts/build_preflight.py
# and docs/CONTRACTS.md section 1.
# Usage: scripts/build_preflight.sh <package>      for example: scripts/build_preflight.sh 2.1
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$here/build_preflight.py" "$@"
