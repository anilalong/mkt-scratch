"""Tests of control-check's freeze path (docs/CONTRACTS.md section 23.9): the freezes list of
control-check.json (scripts/control/verdict.py), scripts/control/freeze_commit.py, the freeze steps
of the ledger job in .github/workflows/control-check.yml and the control-check prompt, and the flow
from a block verdict with a freeze proposal to ship-dryrun-noop refusing on the frozen lane."""
