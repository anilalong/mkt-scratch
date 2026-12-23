# Phase 3: weeks 6 to 13

Your checklist from the merged G2 gate PR to the merged G3 gate PR ([roadmap](../docs/roadmap.md), Phase 3): wake agents by plan PR up to the cap of 25, earn the first promotions, and replace hand-maintained agent files with generated ones. Time: 4.5 approval hours, 6 to 8 build hours and 1 to 2 platform hours a week, plus about 2 hours once for the steps below. The heaviest phase.

The phase's code is built ahead in the template, so a product repository created from it already holds it: `scripts/gen_agents.sh`, `policy/scopes.yaml` and the `agents-drift` check (CONTRACTS.md section 19), `scripts/scorecard.py` in the Friday `scorecard` workflow (16.10), the `/rerun` skill (section 20) and the monthly scope audit in `control-sweep` (16.9, [scope-audit.md](scope-audit.md)). A repository created from an older template gets them by the template sync PR. Nothing here adds a write-live tool.

## Every week

1. **Weekday block, 15 minutes.** As in Phase 2: merge or return the T2 PRs, T3 by hand.
2. **Monday plan PR.** Wakes stay inside the `enable-list` check: current or next rollout phase, cap 25 until week 13, manager awake, canvas gate before any channel agent. After the merge, run `scripts/set_first_wake.sh` with the merge date and the woken ids, and push `control-state`.
3. **Friday scorecard PR.** Read the scores table (each dimension or n/a, the coverage), "Controls scored this week" and the accuracy check ("Matched: m of n"). A held promotion names its reason. A total marked "(insufficient evidence)" covers under 60% of its profile's weight, or has no Outcome vs target for a default-profile agent: it proposes no promotion and writes no demotion. Forecast accuracy needs `forecast N` in the brief's `metric_target_mde`, which `/plan` writes; without it the L2 forecast rule refuses. Merge a `promotion` PR to confirm; `trust` writes `control/trust.yaml` within 10 minutes. Then regenerate `policy/scopes.yaml` (step 4 below).
4. **Retirement clock.** At 8 active weeks at L0 the scorecard files a retirement proposal: confirm it, waive it with a reason in the PR, or pause the agent in the next plan PR.
5. **Registry.** Every new grant lands with its registry PR. The scope audit pages you on a block on the first sweep of each month from week 7.

## Generator and drift check, about 1 hour once

1. A repository from an older template: merge the template sync PR that brings the generator, `policy/scopes.yaml`, `.github/workflows/agents-drift.yml` and `tests/generator/` as an owner PR. Its own `agents-drift` run fails, because the base has no check script yet; the check is not required yet, so this is expected.
2. On your machine: `git fetch origin control-state`, then `scripts/gen_agents.sh --trust-ref origin/control-state`. If it wrote `policy/scopes.yaml` (promotions since Day 0), open an owner pull request with it. `agents-drift` is green on it.
3. Add `agents-drift` to the `main` ruleset's required checks, source GitHub Actions. Record the date in `ledger/drills.md` as the start of the G3 count (7 consecutive green runs).
4. After each merged promotion pull request and each demotion, run step 2 again within the week. Until you do, pull requests that touch agent files pass with a note that names the lag.
5. A model change (week-4 style): edit `design/agent-models.json`, run `scripts/gen_agents.sh --trust-ref origin/control-state`, open an owner pull request.
6. A design change: replace `design/spec.json`, run step 2, open an owner pull request. If the generator stops on an unknown tools format, extend the grammar in `scripts/gen_agents.py` in its own owner pull request first.
7. A change to the generator's code: one pull request with the code and unchanged outputs, then one with the regenerated files after it merges. New wording in the agent files waits behind the next `agentFileFormat` number in the first one, and the second one raises the number in `design/spec.json` ([docs/CONTRACTS.md](../docs/CONTRACTS.md) section 19, "A change to the rendering").

Stop rule: the drift check stays red for 2 weeks: freeze wakes until it is green. Rollback: remove `agents-drift` from the required checks, then a revert pull request removes the generator, the workflow and `policy/scopes.yaml`. The agent files stay valid (`scripts/export_agents.sh --check`).

## Blind rerun

When a brief failed (a `failed` card, a pull request closed unmerged, a `control/check` block), start a cloud session on the repository and type `/rerun <brief_id>`. It replays the brief for its owner with the brief and its memory inputs only, and opens one T2 pull request from `claude/rerun/<date>/<brief_id>` whose body lists the earlier pull request and card. Merge keeps it as evidence for the evaluator; close returns it. A rerun pull request neither counts toward nor breaks a promotion streak. The first one fills COMPAT.md row D39.

## G3 exit criteria

- [ ] At least one doer is at L1, or the gate PR shows the scorecards that explain why none qualified. Every doer past 8 active weeks at L0 has a merged retirement, waiver or pause decision. Evidence: `control/trust.yaml`, the scorecard PRs.
- [ ] `scripts/gen_agents.sh --check --trust-ref origin/control-state` exits 0, and `agents-drift` has been green on at least 7 consecutive runs since it became required. Evidence: the output and the run links.
- [ ] `scripts/scorecard.py` produced the Friday scorecard 2 weeks in a row, each with "Controls scored this week: 5 of 5" and its accuracy check matched on the sample. Evidence: the two `ledger/scorecards/<date>.md` files (COMPAT.md row D41).
- [ ] 25 or fewer agents awake, every one with an awake manager. Evidence: `memory/enable-list.yaml`, the `enable-list` check on the last plan PR.
- [ ] The tool access registry matches the doer environment's network secrets and the Actions environments, and no grant lacks a scope. Evidence: the month's `scope-audit` lines (a `<month> clean` line), and your own comparison with the environments, which the audit cannot read.
- [ ] The rollout phase 2 exit criteria of your product type passed, or the plan PR says why not.

## Gate PR

From `owner/gate-g3`, title `Gate G3: grow the department`, label `gate`. Body: one table row per criterion above, `| # | Exit criterion | Result | Evidence |`, with the links. Merge with every required check green. Pass: the merged gate PR; Phase 4 starts after it.
