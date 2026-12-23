# The mandate: who approves, and inside which limits

Use when a product receives the mandate by template sync (release R3), when you change a value of `policy/mandate.yaml`, or when an ask waits for your answer.

Target: `policy/mandate.yaml` on `main` always holds its form and its limits, and every change to it is a pull request whose every commit is yours.

The format, the check and the asks are in [docs/CONTRACTS.md](../docs/CONTRACTS.md) section 29. The template ships mode A for every department: you approve everything, as today. Nothing acts on the mandate until the `delegate` job exists and you switch it on, so no step here changes who merges.

## After the sync that brings the mandate (10 minutes)

1. **The sync pull request.** Its own `mandate-check` run is green with the line "not applicable (the base commit holds no mandate and no mandate check ...)": the base has no check script yet, and the pull request's copy never runs. Record row D86 in `COMPAT.md` with the run link. Merge with `scripts/owner_merge.sh <number>`.
2. **Read the file.** `policy/mandate.yaml` holds mode `A` for every department, `delegation: []` and `ceiling: L0`. `scripts/fill_mandate.sh --dry-run` prints "no change".
3. **Make the check required.** Settings > Rules > Rulesets > the ruleset of `main` > Require status checks to pass > add `mandate-check`, source GitHub Actions. Do it after one pull request showed the check green (step 1 counts).

Pass: the ruleset lists `mandate-check`, and the next pull request that changes no mandate input shows it green, "not applicable".

## Change a value (10 minutes)

1. On your machine, with `ROLE` unset, on a new branch `owner/<topic>` from `main`.
2. Preview: `scripts/fill_mandate.sh --dry-run --set departments.marketing.mode=B --set delegation.plan=L1`. It prints each value that changes and refuses a result the check would fail: a mode above the release's highest, an envelope above an intake cap, a headcount above the cap of the spec, a lane that is not in `policy/lanes.yaml`.
3. Envelopes from the intake: `scripts/fill_mandate.sh --dry-run --envelopes`. Paid spend goes to the department with the paid channels, agent cost follows the share of awake agents. Overrule a number with `--set departments.<id>.agent_usd=<USD>`.
4. Run the same command without `--dry-run`, commit the file, push the branch and open the pull request yourself. Commit on your machine or on github.com only: a commit by any other login fails `owner-commits`.
5. `mandate-check` runs on the pull request. The first time it passes on a real change, record row D87 in `COMPAT.md` with the run link. Merge with `scripts/owner_merge.sh <number>`.

Pass: `mandate-check` is green with "the mandate holds its form and its limits", and after the merge `merge-audit` opens `page: your PR #<n> changed owner-only paths` for `policy/mandate.yaml`; comment `mine` and close it.

Raise a mode only when the gate of its release has passed: mode B after gate R2 and G2. Only you raise a mode.

## Answer an ask (5 minutes each)

An ask is `asks/<ask_id>.md` on `main`: a budget, a tool, or an action only you may take. It approves nothing by itself.

1. Read it. The section `change` holds the exact change, and `expires` the last day it waits. With no answer, nothing runs.
2. **Yes, target `mandate`:** `scripts/fill_mandate.sh --dry-run --ask asks/<ask_id>.md`, then the steps of "Change a value" from step 4. The tool refuses an ask that has expired or that the mandate does not accept.
3. **Yes, target `lanes`:** the steps of [phase4.md](phase4.md) for a new lane, with the four values of the ask.
4. **Yes, target `none`:** do the steps of the ask by hand, with the file its `prepared` key names.
5. **No:** do nothing. The ask expires.

## When the check is red

| Rule | Do |
| --- | --- |
| `parse`, `schema`, `mode`, `ceiling`, `delegation`, `department` | Run `scripts/fill_mandate.sh --dry-run`; it names the key. A new department needs its row, at mode `A` |
| `envelope-cap`, `headcount-cap`, `lane` | Lower the value, or change the intake cap by an intake pull request first |
| `owner-branch`, `owner-commits` | The pull request is not wholly yours. Close it and make the change on your own branch. If you did not open it, treat it as an incident ([kill.md](kill.md)) |
| A pull request that changes the mandate and its code together | Split it: the code first, the file after the merge (section 29.1, "A change to the form") |
