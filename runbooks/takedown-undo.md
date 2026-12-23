# Takedown and undo

Use it when a live action must come down: an unapproved claim is live (guardrail g17: down within 2 hours), compliance finds a problem, or an action was wrong. Every lane with `undo: yes` in `policy/lanes.yaml` has `undo-<slug>.yml`, which reverts one action by its action id through the lane's adapter and writes `undone` to `control/ledger/actions.md`. Rules: [CONTRACTS.md](../docs/CONTRACTS.md) sections 22.5 (undo) and 23.11 (takedown rows and the dispatch).

## Before the first live action, once per lane

1. `undo-<slug>.yml` exists and its environment `lane-<slug>` holds the lane key ([phase4.md](phase4.md)).
2. The `mkt-control` App (its real name in COMPAT.md row D2) has Actions set to Read and write, accepted on the installation: the takedown dispatch starts the undo with the App token (COMPAT.md row D53, checked at the undo drill).
3. The heartbeat's step `Dispatch takedowns` runs `scripts/control/takedown_dispatch.py run` every run, even when the check step failed. Check one run's log line `takedowns:`.

## The action id

The action id is the `<id>` of `actions/<id>.json`, the brief id. Find it in `control/ledger/actions.md` on `control-state` (the `shipped` line: lane, agent, PR, merge commit), or in the daily issue "T1 digest <date>", which lists each T1 action with its undo link.

## Take it down yourself (minutes)

1. Actions > `undo-<slug>` > Run workflow, Use workflow from `main`, `action_id` the id, reason `owner`.
2. The run's ledger line `undone: owner` is the proof. A failed or in-doubt undo opens a `page` issue that says what to do; `undo-in-doubt` means check the vendor by hand. A refused run names its rule in the run log.
3. A store surface has no lane: take the asset down by hand in the store console.

## Compliance takedown (within 2 hours)

A takedown row in `control/state.json` on `control-state` runs the undo without you:

```json
{"action_id": "B-2026w43-02", "lane": "dryrun:noop", "reason": "unapproved claim C-9", "at": "2026-10-20T08:00:00Z", "by": "compliance_policy_reviewer"}
```

1. Add the row. From your own terminal (not inside a Claude Code session; the script refuses there), with your `gh` login: `python3 scripts/control/takedown_dispatch.py add --action-id <id> --lane <lane id> --reason "<one line, no names>" --by owner`. Or edit `control/state.json` on `control-state` in the web editor and append the row to `takedowns`.
2. The next heartbeat dispatches `undo-<slug>` with that action id and marks the row `dispatched_at`, but only while the lane switch is `true`: a shut lane starts no undo job, so nothing is sent and you get "takedown blocked <id>" instead. Open the lane (or revert at the vendor by hand and append `undone: owner` for the id to `control/ledger/actions.md`). A second row for the same id changes nothing.
3. The row stays a takedown until the ledger shows `undone` for the id: `dispatched_at` closes nothing. A dispatch that left no undo line within 45 minutes is sent again. A row not undone 90 minutes after its `at` pages you ("takedown late <id>"), whatever `dispatched_at` says. Then read the undo run's page or log and run the undo yourself (above): the 2-hour target is yours now.
4. An action the row names never ships, now or on a re-run of its ship job (rule `takedown`). A row on an action that never shipped is held: nothing to undo.
5. Stop the next one: a kill row scoped to the lane (the `kill` workflow, scope `lane`, target the lane slug such as `dryrun-noop`, `agents` the lane's agents: an empty list denies every doer session), or ask compliance for a freeze. Both stop `ship-<slug>` and `gate-t1` before the next merge.
6. A claim incident is a breach. The sweep demotes the producing agent one level only when its scan names the agent; otherwise demote it yourself ([promotion-demotion-retirement.md](promotion-demotion-retirement.md), Demotion).

Timeline for one row: written at T; dispatched by the heartbeat at the next :47, so before T + 60 minutes; the undo job runs within minutes; the `undone` line lands before T + 2 hours. No `undone` line at T + 90 minutes: a page.

## The undo drill (G4, then quarterly)

1. On `dryrun:noop` (nothing reaches a vendor): ship one drill action ([phase4.md](phase4.md), the drills). Note the `shipped` line's time.
2. Add a takedown row for its action id (step 1 of the compliance takedown) with reason `undo drill`.
3. Wait for the heartbeat. Check: the row has `dispatched_at`; the run of `undo-dryrun-noop` was started by `mkt-control` (its triggering actor is the App's bot login: COMPAT.md row D47; the dispatch returned 204: row D53); `control/ledger/actions.md` has `undo-started: takedown` and `undone: takedown` for the id.
4. Run `python3 scripts/control/takedown_dispatch.py pending` (reads only): the id's state is `done`.
5. Record `| <date> | Undo | pass | <undo run link>; shipped <time>, undone <time> |` in `ledger/drills.md`.

Repeat it on the real lane's first action, with your own dispatch (reason `owner`).

## Pass

- The `undone` line lands within 24 hours of the request, and within 2 hours of a takedown row.
- Each takedown row ends with an `undone` line for its action id, and one undo dispatch per action id unless a dispatch was lost.
- No takedown row waits more than 90 minutes without `undone` and without a page; a shut lane pages at once.
