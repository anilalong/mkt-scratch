# The control-state branch

This folder on `main` is the seed of the `control-state` branch. It mirrors that branch's tree file for file. No workflow or agent reads this folder; it exists only so that `scripts/init_control_state.sh` can create the branch once per product repository.

## What the branch holds

| Path | What | Written by |
| --- | --- | --- |
| `control/kill.yaml` | Kill rows. Empty is `rows: []`. | The `kill` workflow (week 2) or the owner |
| `control/trust.yaml` | One autonomy level per agent, every agent of `design/spec.json` | The `trust` workflow, the sweep's freeze job, the owner (`scripts/set_first_wake.sh`) |
| `control/state.json` | Freezes, takedowns, the 72-hour pause flag, the last owner action, run counts | The heartbeat and the freeze job |
| `control/memory/` | The 5 control-owned memory sections (5, 11, 12, 13, 14) | The control workflows |
| `control/ledger/actions.md` | Live actions, from P4 | `ship-<lane>`, `undo-<lane>` |
| `control/ledger/controls.md` | Blocks, overturns, edited flags | `control-check`, `control-sweep` |
| `README.md` | This file | The owner |

Workflows write with the `mkt-control` App token. The `control-state` ruleset restricts updates and deletions; its bypass actors are the owner and the `mkt-control` App. A doer session never writes this branch: the `PreToolUse` Bash rule denies the push before it leaves the VM, and the ruleset rejects it at GitHub.

## Create it, once per product repository

1. Commit this folder on `main` (it comes with the template).
2. On your own machine, with `ROLE` unset: `scripts/init_control_state.sh`. It builds an orphan commit from the committed `control-state-layout/` tree without touching your working tree, and refuses when `control-state` already exists.
3. Push it: `git push origin control-state`.
4. Add the `control-state` ruleset (`runbooks/day0.md`).

On Day 0, after the intake PR merges, write the Foundation agents' first wake date: `scripts/set_first_wake.sh <YYYY-MM-DD> [agent ids]`, then push again.

Format of every file: `docs/CONTRACTS.md` section 7.
