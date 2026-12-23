# Runbooks

One page each, numbered steps, a pass condition. Each is written in the phase that first needs it; the later ones are stubs until then. Record every run that is a drill in `ledger/drills.md`.

| Runbook | Phase | Use it when | Status |
| --- | --- | --- | --- |
| [day0.md](day0.md) | P0 | Setting up a product repository, its identities, environment and routines | Ready |
| [phase1.md](phase1.md) | P1 | Weeks 1 to 3: build steps (week 2: the Actions environment `control`, the switch `MKT_CONTROL_ENABLED`, the model limits), the six drills, the G1 gate | Ready |
| [kill.md](kill.md) | P1 | An agent must stop now; from your phone | Ready |
| [no-pr-today.md](no-pr-today.md) | P1 | The weekday check finds no Make PR dated today | Ready |
| [routine-outage.md](routine-outage.md) | P1 | Routines fail for a cause outside the repository; switch to Actions cron | Ready |
| [secret-rotation.md](secret-rotation.md) | P1 | Quarterly, or after a suspected leak or a kill | Ready |
| [phase2.md](phase2.md) | P2 | Weeks 3 to 6: the agents' Foundation deliverables, your tests and interviews, claims onto the sheet, the week-4 decision PR, guardrail thresholds, the injection drill, the stop rule, the G2 gate | Ready |
| [search-console.md](search-console.md) | P2 | Before "Search and shareability": the Google Cloud project, the trust between GitHub and Google with no key, the environment `data-google`, the ruleset `data`, the term list, and the daily job `data-pull-google` | Ready |
| [memory-revert.md](memory-revert.md) | P2 | A merged memory PR holds a wrong fact, an injection or PII | Stub |
| [scope-audit.md](scope-audit.md) | P2 | The monthly scope audit paged you, or you want to run it now | Ready |
| [phase3.md](phase3.md) | P3 | Weeks 6 to 13: wakes, promotions and retirements, the generator and the `agents-drift` check, the deterministic scorecard, `/rerun`, the G3 gate | Ready |
| [promotion-demotion-retirement.md](promotion-demotion-retirement.md) | P3 | The scorecard proposes a promotion or a retirement, the sweep demotes, or an agent reaches L2 and T1 goes on | Ready |
| [phase4.md](phase4.md) | P4 | Weeks 13 to 17: choose the lane and vendor, the registry PR, `scripts/new_lane.sh`, the Actions environment `lane-<slug>`, the lane switch, the drills (hash, age and kill-at-merge refusal, undo, T1 gate, forced trip), the G4 and G4b gates | Ready |
| [takedown-undo.md](takedown-undo.md) | P4 | A live action must be taken down or reverted; the undo drill | Ready |
| [phase5.md](phase5.md) | P5 | Week 17 onward: product 2, the isolation drill, the monthly and quarterly cadence, the revisit list, the G5 gate | Ready |
| [payments.md](payments.md) | R2 | A product takes payments: naming the tool in the intake, the read-only key in the environment `data-payments`, the switch `MKT_DATA_PAYMENTS_ENABLED`, reading a snapshot, a red job, rotating the key | Ready, for the day an adapter for your tool exists |
| [reports.md](reports.md) | R2 | Switching on the Monday report (the Review routine, the variable `MKT_REVIEW_ENABLED`), reading a report, or a page for a missing one | Ready |
| [talk.md](talk.md) | R2 | Spike 0.4 in the scratch repository, switching on the talk routines, talking to the chief of staff or the CMO, or a directive's pull request is red | Ready. Rows D88 to D90 are open until the spike has run |
| [plan-routine.md](plan-routine.md) | R3 | Switching on the Plan routine (the variable `MKT_PLAN_ENABLED`), reading a plan it wrote, your own `/plan` session beside it, or a page for a missing plan | Ready. Row D91 is open until the first run in the cloud |
| [mandate.md](mandate.md) | R3 | A product receives the mandate (`policy/mandate.yaml`), you change one of its values with `scripts/fill_mandate.sh`, an ask in `asks/` waits for your answer, or `mandate-check` is red | Ready. Nothing acts on the mandate until the `delegate` job is built |
| [template-sync.md](template-sync.md) | P5 | The monthly template sync PR into each product repository (`scripts/template_sync.sh`) | Ready |
| [new-product.md](new-product.md) | P5 | Starting product 2: Day 0, its own control App, run ceilings, shared caps, the isolation drill | Ready |
