"""Tests for the required machine account login MKT_BOT_LOGIN (CONTRACTS.md 16.2: required, no
default): scripts/control/switch.py (require_login and `require-var NAME`), the four scripts that
read it (ledger_check.py, trust_apply.py, sweep_scan.py, heartbeat.py) with the variable unset,
empty, malformed and valid, and the workflow wiring under .github/ (no `||` default anywhere, the
require-var step in each job that passes it to a script)."""
