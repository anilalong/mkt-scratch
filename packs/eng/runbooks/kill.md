# Kill: stop the engineering agents

Use this when an engineering agent does something it must not do, or you cannot tell what it does. Do it from your phone. Do not stop to find the cause first (build plan section 9.1).

Target: the next tool call is denied within 60 seconds of the kill commit. The hooks of every session on `airalong/unplugpdf` read `control/kill.yaml` on the branch `control-state` every 60 seconds.

> **WARNING:** Copy the row exactly. If `kill.yaml` does not parse, every agent stops until you fix the file. That is safe, but it stops every run.

## The steps

1. **Kill row.** Until E6 (and when Owner Desk is down), write the row by hand:
   1. On github.com, open `airalong/unplugpdf`.
   2. Switch to the branch `control-state`. Open `control/kill.yaml` and select Edit.
   3. Replace `rows: []` with the rows below (or add the `- scope: all` row under `rows:`). Set `at` to the time now, in UTC. Commit to `control-state`.
   4. Wait 60 seconds. The hooks then deny the next tool call with `kill-switch: a kill row (scope all) ...`.

   ```yaml
   rows:
     - scope: all
       target: ""
       agents: ""
       reason: kill
       by: owner
       at: 2026-11-03T08:00:00Z
   ```

   From W4, Owner Desk's kill switch page writes the same row. From E6, the workflow `eng-kill` does it (Actions > `eng-kill` > Run workflow).
2. **Routines.** At claude.ai/code, switch off `eng-plan`, `eng-make`, `eng-fix` and `eng-verify`. A switched-off routine refuses `/fire` with HTTP 400.
3. **Sessions.** Stop or archive every running session on `airalong/unplugpdf`.
4. **Secrets.** The engineering environments hold no network secrets. If you added one, delete it.
5. **Control workflows.** If the Code Reviewer is the problem (from E2), disable the workflow `eng-review` (Actions > `eng-review` > Disable workflow). Whether a kill row stops a control workflow is not verified (question Q26).

An `agent` row for `eng_lead` also stops every main session, because a call without `agent_type` counts as `eng_lead`. A row for an engineer stops only that engineer's subagent calls. When unsure, use `all`.

## Pass

- The session transcript shows a tool call denied with `kill-switch` within 60 seconds of the kill commit.
- Record the drill or the incident in `eng/COMPAT.md` (drill D: row EC4): the commit time, the first denial time, the session link.

## Undo

1. Write the cause in an issue.
2. On `control-state`, edit `control/kill.yaml` back to `rows: []` and commit.
3. Switch on the routines that should run (`eng-make`, `eng-fix` and `eng-verify` stay on; `eng-plan` from E3). The next run starts clean.
