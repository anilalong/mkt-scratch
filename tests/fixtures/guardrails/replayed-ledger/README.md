# Replayed ledger: the numeric guardrail dry run

Roadmap Phase 4, "numeric guardrails, dry run": "In P4 the job runs against a replayed ledger or a zero-budget test campaign." This folder is that replayed ledger. `scripts/control/guardrails_eval.py` reads it while `MKT_GUARDRAILS_MODE` is `dry-run` (the default), in the hourly heartbeat and in `tests/integration/forced_trip_drill.sh`. Nothing here came from a vendor and nothing reads a vendor.

| File | Stands in for | Rows it feeds |
| --- | --- | --- |
| `readings.md` | the read APIs: hourly spend, activations, conversions and events of the test campaign `dryrun-test-1` on lane `dryrun:noop`, and daily organic clicks, 2026-09-21 to 2026-10-18 | g01, g02, g03, g04, g05, g13 |
| `memory/08-channel-ledger.md` | the channel ledger on `main`, weeks 2026-w37 to 2026-w42, and the reconciliation to payments | g06, g07, g12, g27 |
| `control/ledger/actions.md` | the actions ledger on `control-state`: two `noop` actions a day on `dryrun:noop` | g18, g19 |
| `replay.yaml` | the replay window (start 2026-10-05, 14 days) and the cap thresholds of a 100 USD monthly paid cap | g01 to g04 |

The clock is mapped into the 14 days from 2026-10-05 00:00 UTC by whole spans, so the hourly run replays the same two weeks again and again on the same weekday and hour. Every row stays under its trigger at every hour of the window: the dry run runs green. A forced trip is a row under `## Forced readings` in `readings.md`, at an absolute UTC time.

Numbers: spend 0.10 USD an hour (2.40 a day against the g03 threshold of 3.95), one activation every 3 hours (56 a week, so g01 has its 50-activation sample), 10 conversions a day, 118 to 122 events an hour, 60 organic clicks a day.

Change it by owner PR. `tests/guardrails/` checks that it stays green over the whole window.
