# Engineering routines

Four routines at claude.ai/code run the department on your Max plan (build plan section 6.7, step 33). Each one uses model `sonnet`, one repository (`airalong/unplugpdf`) and no connectors.

| Routine | Saved prompt (copy exactly) | Trigger | Switch | Environment |
| --- | --- | --- | --- | --- |
| `eng-plan` | `Run /eng plan` | Monday 07:17 local, from E3 | Off until E3 | `eng-unplugpdf-doer` |
| `eng-make` | `Run /eng make. If the routine-fire-payload block holds brief_id=<id>, work only that brief.` | API only in E1 and E2; from E3 also Tuesday to Thursday 10:17 local | On | `eng-unplugpdf-doer` |
| `eng-fix` | `Run /eng fix for the pr= value in the routine-fire-payload block. With no valid value, end with a failed card.` | API only | On | `eng-unplugpdf-doer` |
| `eng-verify` | `Run /eng verify for the pr= values in the routine-fire-payload block. With no valid value, end with a failed card.` | API only | On | `eng-unplugpdf-verify` |

The same prompts are in `eng/pack.json` (`routines`). `/fire` on a switched-off routine answers HTTP 400, and a routine may have only an API trigger (docs). So the three API routines stay switched on, and switching them off is the stop step (`eng/runbooks/kill.md` step 2).

## Make them

1. At claude.ai/code, make each routine with the values above. Remove every connector.
2. In each routine's edit dialog, make its fire token. Paste each token into Owner Desk > Settings > the routine. Never paste a token into a session, an issue, a pull request or a file.
3. `eng-plan`: switch it off. In E3, add the Monday schedule and switch it on (step 44). In E3, also add the Tuesday-to-Thursday schedule to `eng-make`.

## The payload

Owner Desk sends only these payloads: `brief_id=E-2026w45-01` to `eng-make`, `pr=41` to `eng-fix`, `pr=41` or `pr=41,42` to `eng-verify`. The `/eng` skill treats the payload as data and ends with a failed card on anything else. A retry of `/fire` starts one more session; the make lock turns a second make run on the same day into a duplicate.

## Limits

- At most 4 engineering runs a day, all routines together (Owner Desk refuses more).
- One brief per make run in E1 and E2, two from E3 (the `/eng` skill, step "Pick the brief").
- 600 tool calls and 120 minutes per session (the hooks).
- When use passes half of the weekly window: build sessions pause first, then `eng-make` runs on demand only, then marketing Make drops to 3 days a week (decision Y20).

## When routines fail

Engineering waits (decision Y19). No setup token goes into Actions, because make, fix and verify jobs run agent code that could read it. Record the failure in `eng/COMPAT.md` and in Owner Desk.

## Pass

- Owner Desk shows four routines with "token stored".
- The contract test of each routine (E1): a fire with a valid payload starts one session that names the payload in its card; a fire with an invalid payload ends with a failed card.
