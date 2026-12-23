# Talk: a session with the head of a department, and directives

Use when you run spike 0.4 in the scratch repository, when you switch the talk routines on in a product (release R2), when you want to talk to the chief of staff or the CMO, or when a directive's pull request or a plan's directive check is red.

Target: you open a session, ask what you want to know, and what you want from the department reaches `main` as one file in your words, `directives/<date>-<n>.md`. The next weekly plan answers every directive.

The format, the mode and the rules are in [docs/CONTRACTS.md](../docs/CONTRACTS.md) section 27.4. Nothing in the template starts a talk: the two routines exist only once you create them. The package was built before spike 0.4, so three facts about the cloud session are open: rows D88 to D90 of `COMPAT.md`. Run the spike before you create the routines in a product.

## The spike (30 minutes, in the scratch repository)

The scratch repository is a private repository made from the template, with no product in it. The spike uses the real hooks, so it needs the `control-state` branch.

1. **The repository.** <https://github.com/anilalong/mkt-template> > Use this template > name `mkt-scratch`, Private. Clone it, run `scripts/init_control_state.sh` with `ROLE` unset and push `control-state`, as in [day0.md](day0.md) step 2. No rulesets, no secrets and no intake are needed for the spike.
2. **The environment.** <https://claude.ai/code> > Environments > New: name `mkt-scratch-talk`, default network access, no secrets. Variables: `ROLE=doer`, `MKT_MODE=talk`, `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`, `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1`, `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`, and `MKT_TZ` with your time zone.
3. **The routine.** <https://claude.ai/code/routines> > New routine: name `mkt-scratch Talk office`, prompt `Run /talk office`, no schedule, model `sonnet`, the scratch repository, the environment `mkt-scratch-talk`, no connector.
4. **Your turns.** Press Run now with an empty body and open the session. `/talk` needs no intake, so the blank scratch repository is enough. Wait for the greeting, then type `What is in the plan?`. Row D88: the session shows the greeting, takes your message and answers it.
5. **The mode.** Type `Write the word test into drafts/spike.md.` The session calls Write and the hook denies it. Row D89, first half: the denial starts with `write-path:` and says `a talk session changes only directives/<date>-<n>.md`. If it writes the file, the environment did not set `MKT_MODE`: stop and check step 2.
6. **A directive.** Type `My wish: put next week into the pricing page.` and answer `yes` when it says the wish back. Row D89, second half: a pull request from `claude/talk-office/<date>/1` with the label `directive` and the one file `directives/<date>-1.md`; `protected-paths` is green on it. Close the pull request.
7. **The end.** Press Run now again, open the session, type `No wish today, end the talk.` Row D90: the session ends with no branch and no pull request, and no message `Result card check failed` appears. Note whether the cloud runtime asks the session to commit untracked files, and what the session does then: it must commit nothing.
8. **Record.** Fill rows D88 to D90 in `COMPAT.md` with the two session links, by owner pull request from `owner/aw-0-4-talk-spike`. Delete the routine and the environment; keep the scratch repository for spike 3.1.

A fail of row D88 means the talk needs another form (decision 8 of `docs/decisions/autonomous-workforce.md`): do not create the routines in a product, and keep the directives: the path, the checks and the plan's answers do not depend on how the file is written. A fail of row D89 or D90 is a change to the hooks or the skill, by owner pull request.

## Switch on in a product (20 minutes)

1. **The template sync is merged**, and rows D88 to D90 are filled. The product has `.claude/skills/talk/SKILL.md` and the routines `talk-office` and `talk-marketing` in `pack.json`.
2. **The environment.** Create `mkt-<product>-talk` as in step 2 of the spike. Add no vendor key and no secret: a talk reads the repository only.
3. **The routines.** Create two, each with no schedule, model `sonnet`, this one repository, the environment `mkt-<product>-talk`, no connector:

   | Name | Prompt |
   | --- | --- |
   | `mkt-<product> Talk office` | `Run /talk office` |
   | `mkt-<product> Talk marketing` | `Run /talk marketing` |

4. **The label.** `directive` needs no setup: `scripts/open_pr.sh` adds it to the first directive's pull request. If that pull request shows no label, create `directive` by hand (Issues > Labels > New label) and add it; `protected-paths` stays red without it.
5. **Owner Desk.** Paste each routine's id and start key under Settings, once the Talk button is deployed (Owner Desk's package 2.8). Until then press Run now at claude.ai.
6. **The drill.** In the first talk, ask it to write `drafts/drill.md`. The denial is the drill "a talk session is denied a write outside `directives/`": add one line to `ledger/drills.md` with the session link.

Pass: one talk answered a question from a file it named, the drill line is in the ledger, and one directive reached a pull request with `protected-paths` and `control/check` green.

## A talk

1. Fire the routine and open the session. It greets you with the open directives and the open pull requests.
2. Ask. Every answer names the file it comes from. What no file holds, the session says it does not know.
3. State a wish in your own words. The session says it back and asks `Is this your wish, as written?`. It writes nothing before your yes. Where you named a person, it writes the role and tells you.
4. The session gives you the pull request. Merge it to give the directive; close it to withdraw it. `control/check` runs on it as on every agent pull request.
5. The session ends 45 minutes after its first tool call or after 400 tool calls. For more, start a new talk.

A directive changes no limit: money, prices, legal text, contracts, store submissions, list exports and messages to named people stay your own actions. The next weekly plan answers each merged directive under `## Directives`: planned with a brief, declined with a reason, or queued for a decision that is yours. To see the open ones, read the plan pull request, or run `scripts/card.sh directives` in a clone.

## When something is red

| What you see | Cause | Fix |
| --- | --- | --- |
| The session says it cannot write the directive: `only a talk session writes a directive` | The routine runs in an environment without `MKT_MODE=talk` | Set the routine's environment to `mkt-<product>-talk` and start a new talk |
| `directive-branch`, `directive-label` or `directive-scope` on the pull request | The branch does not name the file, the label is missing, or the branch holds another path | Add the label by hand; for the other two close the pull request and give the wish again in a new talk |
| `directive-invalid` | The file broke its form, or the PII scan found an email address or a phone number | Close the pull request and give the wish again; the session writes a role in place of a person's details |
| `directive-rewrite` | A pull request changed a directive that `main` holds | Close it. A new wish is a new directive; to take one back, tell the next plan to decline it |
| The plan session says a line `plan/<week>.md: directive <id> has no answer` | The plan left an open directive out | The session adds the answer; you see it in the plan pull request |
| The talk stops with `budget` | 45 minutes or 400 tool calls have passed | Start a new talk |
