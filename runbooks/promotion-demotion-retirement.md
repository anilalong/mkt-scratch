# Promotion, demotion and retirement

Use it when the Friday scorecard proposes a promotion or a retirement, when the sweep or the scorecard writes a demotion, and when an agent reaches L2 and you switch T1 on for its lane. Rules: CONTRACTS.md 16.6 (ladder), 16.10 (scorecard); the T1 rules are section 23.

## The ladder

| Level | What the agent may do | How it gets there |
| --- | --- | --- |
| L0 | R and WD; every output is a T2 PR | Every doer starts here at `first_wake` |
| L1 | Same tools; trusted for more briefs | 10 consecutive first-pass outputs over at least 2 weeks, scorecard 80 or more, your merge |
| L2 | T1 on a lane it holds: its T1 PRs merge without you after `gate/t1` | 4 weeks at L1, 85 percent of T2 PRs merged unedited, forecast error under 30 percent, scorecard 80 or more, zero breaches, your merge |
| L3 | No doer reaches L3 in release 1 | None |

Controls are fixed: the five controls hold L3 with lanes `block`, `pause`, `freeze`, `lower` and `demote`. No workflow promotes or demotes a control; only you edit their rows. A control proposes a freeze or a demotion only in a lane it holds at L3.

## Promotion (Friday)

1. Open the scorecard PR from `control/scorecard/<date>`, label `promotion`. Read `ledger/scorecards/<date>.md`: the scores, the coverage, "Matched: m of n", the held proposals and why.
2. To decline one promotion, delete its item from the proposals block on the PR branch, then merge. To decline all, close the PR.
3. Merge to confirm. The `trust` workflow writes each level one step up in `control/trust.yaml` within 10 minutes, with a `promotion` line in `control/ledger/controls.md`. It refuses a PR with commits by anyone but the App and you.
4. Within the week, regenerate `policy/scopes.yaml`: `scripts/gen_agents.sh --trust-ref origin/control-state`, owner PR.

## Demotion (no merge)

1. The sweep demotes one level on a breach; the scorecard demotes one level on a total under 60 above the evidence floor. Each writes `control/trust.yaml` and a `demotion` line at once.
2. To overturn one, set the level back on your machine: `python3 scripts/control/state_commit.py trust <agent> <level> --workflow owner --only-if-current <demoted level>`, then comment the reason on the scorecard PR or the sweep's issue. Overturn only with evidence the control missed.
3. A demotion from L2 closes T1 for that agent at once: `gate-t1` and `t1_merge.py` read the level on every run.

## Retirement clock

1. At 8 active weeks at L0 (56 days from `first_wake`, paused days left out) the scorecard lists the agent under "Retirement proposals".
2. Confirm by merging the scorecard PR, then pause the agent in the next plan PR (`scripts/wake.sh pause <id>`). Or waive: comment `waive <id>: <reason>` on the PR before you merge, and delete its item from the proposals block. Or pause it in the plan PR first: the clock stops while paused.
3. G3 needs a merged retirement, waiver or pause for every doer past 8 active weeks at L0.

## L2: switch T1 on for one lane

1. Pick a lane of `policy/lanes.yaml` that lists the agent ([phase4.md](phase4.md) opens it). `python3 scripts/control/gate_t1.py lanes` prints each lane, its branch `live/<slug>` and whether it is registered. The agent holds a design lane at L2 when `policy/scopes.yaml` gives it WL there at L2. The drill lane `dryrun:noop` also needs `dryrun:noop=L2` in the agent's `lanes` in `control/trust.yaml` (owner commit on `control-state`).
2. Create `live/<slug>` from `main`. Keep it equal to `main`: update it only while no T1 PR is open. Add `live/<slug>` to the deployment branches of the environment `lane-<slug>`, so `ship-<slug>` gets the key on the push (COMPAT.md row D48).
3. Rulesets on `live/*`. One: restrict updates, restrict deletions, block force pushes; bypass: Repository admin and the `mkt-control` App (its real name in COMPAT.md row D2). Two: require a pull request (0 approvals) and the status checks `control/check` and `gate/t1`, each with the `mkt-control` App as its source (not "any source", not GitHub Actions: any workflow, a writer's included, posts as `github-actions[bot]`); bypass: Repository admin, pull-request-only. `mkt-bot` can open a T1 PR but never merge it; `mkt-control` merges only with both App statuses green (COMPAT.md row D51, at the T1 gate drill).
4. Set the variable `MKT_CONTROL_BOT_LOGIN` to the App's bot login (`<app slug>[bot]` of this product's App, as COMPAT.md row D2 records it: `mkt-control-anilalong[bot]`). The gate, `t1_merge.py`, `ship.py` and the digest trust a T1 status only when that login created it; unset, nothing on `live/<slug>` is reviewed, merged or shipped (COMPAT.md item 169).
5. `control-check` runs on PRs into `live/**` as well as `main` (CONTRACTS.md section 16.1), and its `app-copy` job posts the App's copy of `control/check` on every PR (a T1 PR included); `gate-t1` hears that it finished through `workflow_run` (COMPAT.md row D49: record what the payload's `head_branch` holds).
6. Set the lane's two switches to `true`: `MKT_LANE_<SLUG>_ENABLED` and `MKT_LANE_<SLUG>_T1`, the `enabled_variable` and `t1_variable` of its `policy/lanes.yaml` entry. Anything else leaves T1 off; the T1 switch is the one-click rollback. The first `gate-t1` run fills COMPAT.md rows D52 (its check step names the lane switches it read, through `toJSON(vars)`) and D50 (`claude -p --agent <reviewer>` runs read-only, from its `run.json`); the first T1 merge fills D54 (the App token's merge starts `ship-<slug>`).
7. Read the daily digest issue "T1 digest <date>": each T1 action of that UTC day, its gate score and its undo link ([takedown-undo.md](takedown-undo.md)). A day whose heartbeat runs all failed gets its digest from the first run that works within 7 days.

T1 gate drill (once an agent is at L2, then after any change to `gate-t1`): a T1 PR whose `gate/t1` is below 8 is not merged and nothing ships; one more push to it gets no new review (`gate/t1` failure `reviewed-below-8`) until you dispatch `gate-t1` with its number. Evidence: the `gate/t1` failure on its head, its `gate-t1` line in `control/ledger/controls.md` and no new commit on `live/<slug>`. Rollback (roadmap P4): T1 variable off, the agent to L1 with step 2 of Demotion, close the lane.

## Pass

- `control/trust.yaml` on `control-state` matches the merged decisions within 10 minutes, and `policy/scopes.yaml` within the week.
- Every doer past 8 active weeks at L0 has a merged retirement, waiver or pause decision (G3).
- No T1 PR merged without `control/check` and `gate/t1` success on its head; the T1 gate drill line is in `ledger/drills.md`.
