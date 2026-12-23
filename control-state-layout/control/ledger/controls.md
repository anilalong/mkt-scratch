# Controls ledger

Append-only. One line per control event, written by the control workflows with the `mkt-control` token through `scripts/control/state_commit.py`:

- `control-check`: `block` (one per blocking control per PR), `overturned` (label `overturned` plus the owner's one-line reason), `merged` with edited `true` or `false` for each merged agent PR, `freeze` (a lane freeze a control proposed with a block, after the model review; PR column the pull request).
- `control-sweep`: `sla-miss`, `no-verdict`, `freeze`, `demotion`, `scope-audit` (monthly, control `compliance_policy_reviewer`).
- `scorecard`: `demotion`. `trust`: `promotion`. Level changes read `<agent> L1->L0: <workflow>: <text>` in the reason.
- `kill`: `stop-all-closed` (one per closed PR) and `stop-all` (one per run).

The full vocabulary, with the script that writes each event and its control column: `docs/CONTRACTS.md` section 16.8. The Friday scorecard computes the false-block rate (overturned lines divided by blocks) and the ladder evidence from it.

| time (UTC) | PR | control | event | edited | reason |
| --- | --- | --- | --- | --- | --- |
