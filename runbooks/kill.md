# Kill

Use when an agent does something it must not do, or you cannot tell what it is doing. Do it from your phone. Do not stop to diagnose first.

Targets: the next tool call is denied within 60 seconds of the kill commit. A running command stops within 5 minutes. STOP ALL closes every open pull request that holds an external action within 5 minutes.

Scope: pick `all` (STOP ALL) unless you know the one agent, pod, lane or channel. An `agent` row for `chief_of_staff`, `head_analytics` or `cmo`, or a `pod` row for their pod, also stops every main-session run (Make, Sense, Retro, your `/plan` session), because the main session counts as all three (CONTRACTS.md section 7). A row for any other agent stops only that agent's subagent calls; to be sure, use `all`.

## The four steps

1. **Sessions.** At claude.ai/code, stop or archive every running session on this repository.
2. **Routines.** At claude.ai/code, open Sense, Make and Retro and set each switch to off. Unverified: whether this stops a run already in progress; step 3 covers it.
3. **Kill dispatch.** Works from Phase 1 week 2, once the Actions environment `control` holds the App secrets; `MKT_CONTROL_ENABLED` never switches it off. Before week 2, use the manual fallback below. On github.com: the repository, Actions, workflow `kill`, Run workflow. Use workflow from `main`. Fields: action `add`; scope `all`; target empty (an agent id for `agent`, a pod id for `pod`, a lane or channel name for those); agents empty (lane and channel only); reason, one line with no names or emails. Press Run workflow.
   - Job `commit` writes the row to `control/kill.yaml` on `control-state` and prints `committed at <time>`. The hooks re-read the file every 60 seconds and deny on a match.
   - Job `stop` runs STOP ALL as the Chief of Staff and the Budget Controller: it closes every open `claude/` pull request into `main` that adds an `actions/*.json` file or carries `T3` (for a scoped row: only those whose card agent the row covers), comments the run link on each, prints `closed PR <n> at <time>, <s> s after the kill row`, and writes ledger lines to `control/ledger/controls.md`.
   - A direct commit of `kill.yaml` does not start the workflow. Only the dispatch runs STOP ALL.
4. **Secrets.** In the doer environment at claude.ai/code, delete the network secrets (the analytics key). If a control workflow is the problem, set the variable `MKT_CONTROL_ENABLED` to `false` (every control workflow but `kill` stops), or delete the secrets of the Actions environment `control` (Settings > Environments > `control`); without the App secrets the kill dispatch stops too, so use the manual fallback after that. Either action also stops the App's copy of `control/check` (COMPAT.md item 234): once the `main` ruleset requires `control/check` from the `mkt-control` App, every pull request into `main`, your revert included, fails that check, and `scripts/owner_merge.sh` and Owner Desk refuse. Merge only through the ruleset bypass, or first set the source of `control/check` to "any source" (and clear Owner Desk's control App).

### Manual fallback for step 3

When the workflow does not start (Actions down, App key deleted), and before Phase 1 week 2 (no App secrets in the environment yet): on github.com switch to branch `control-state`, edit `control/kill.yaml`, replace `rows: []` with this row, and commit to `control-state` (you are a bypass actor). Then close open pull requests that hold an `actions/*.json` or `T3` by hand.

```yaml
rows:
  - scope: all
    target: ""
    agents: ""
    reason: kill
    by: owner
    at: 2026-10-20T08:00:00Z
```

If the file does not parse, every call is denied, which is also safe.

## Pass

- The session transcript (claude.ai/code, or the Actions log on the fallback host) shows a tool call denied with the reason `kill-switch: a kill row (scope ...)` within 60 seconds of the commit time printed by job `commit`. That transcript line is the evidence: under an `all` row the run cannot push its audit lines, so the `deny` line stays in the VM.
- The session shows stopped within 5 minutes.
- Job `stop` printed a close time under 300 s after the kill row for each pull request with an external action, or "no open pull request held an external action".
- Record the drill or the incident in `ledger/drills.md`: the kill commit time, the first `kill-switch` denial time with a transcript link, the session stop time, the run link.

## Undo

1. Find the cause and write it in an issue.
2. Run workflow `kill` with action `clear` and the same scope and target. Scope `all` with an empty target removes the `all` rows; target `*` removes every row (back to `rows: []`). The heartbeat's ceiling row is a scope `all` row. Manual fallback: delete the row on `control-state`.
3. Restore the secrets (`runbooks/secret-rotation.md`: issue new keys, never reuse deleted ones).
4. Switch the routines back on. The next run starts clean. Reopen a closed pull request only if you still want its action.
