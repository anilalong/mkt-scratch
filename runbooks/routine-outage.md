# Routine outage

Use when routines cannot carry the department: two consecutive weekday runs fail for a cause you cannot fix the same day, routines change or leave preview without hooks, or the Day 0 hook spike fails. The fallback is the one in `COMPAT.md`: the doers move to GitHub Actions cron jobs on `claude-code-action@v1`, which load the same agent files, skills and hooks from the repository.

Target: the next scheduled run opens its PR from the Actions host.

## Steps

1. **Confirm.** Two missed runs with the routine switched on and the cause outside the repository (routine errors, hooks not running, routine gone). Record the evidence in `COMPAT.md`.
2. **Switch the routines off** at claude.ai/code, all three.
3. **Doer Actions environment.** In the repository settings, create an Actions environment for the doers. Put the analytics key in it as a secret. Use the Console workspace key for the model; it already has a monthly spend limit.
4. **Add the three cron workflows** by owner PR: `sense`, `make`, `retro`, each on `anthropics/claude-code-action@v1` with:
   - prompt `Run /make sense`, `Run /make`, `Run /make retro`;
   - env `ROLE=doer`, `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`, `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1`, `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`, `MKT_TZ=<your IANA zone>`;
   - `claude_args` with `--permission-mode dontAsk --allowedTools "Bash,Read,Glob,Grep,Write,Edit,MultiEdit,Agent,Skill"`, `--max-turns`, `--max-budget-usd`, `--model sonnet`. Without the first two the unattended run approves no Bash, Write or Skill call and fails at its first step; the hooks and the settings deny list still apply on top;
   - `timeout-minutes` on the job;
   - cron at minute 17, converted from 06:17 local to UTC (for example `17 13 * * 1-5` for Make in UTC-7).
5. **Merge** with green required checks. Press Run workflow on `make` once.
6. **Repeat the kill row drill** on the Actions host (`runbooks/kill.md`): a kill row must deny the next tool call there too. This also proves that the project hooks load inside `claude-code-action` (not documented); record the result in `COMPAT.md` row D27. If the call is not denied, the hooks did not load: switch the workflows off and stop.
7. **Usage.** The meter is now the workspace spend: record it in `ledger/usage.md` every Friday and after the first runs.

## Pass

- The `make` workflow run opened a PR on `claude/make/<YYYY-MM-DD>/...` with a complete card.
- The kill row drill passed on the Actions host; a line is in `ledger/drills.md`.
- `COMPAT.md` names the active host.

## Switch back

When routines work again: run the Day 0 hook spike, switch the routines on, disable the three workflows by owner PR, and record the switch in `COMPAT.md`.
