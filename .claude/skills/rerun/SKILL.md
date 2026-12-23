---
name: rerun
description: "Owner-run blind rerun of a failed brief for the evaluator. The brief's owner subagent does the brief again from the brief and its memory_inputs only, never the earlier draft, card or PR. Outputs go to drafts/rerun/, the card is cards/BRIEF_ID-rN.md, and one T2 PR lists the earlier result for comparison."
argument-hint: "BRIEF_ID"
disable-model-invocation: true
---

# /rerun

Brief to rerun: $ARGUMENTS

The owner runs this in a cloud session on this repository when a brief's result failed: its card says failed, the Stop hook wrote `cards/BRIEF_ID.failed`, its PR was closed unmerged, or `control/check` blocked it. The brief's owner agent does the brief again, blind: it gets the brief and the memory sections the brief names, nothing else. The run ends with one PR from `claude/rerun/DATE/BRIEF_ID`, labelled T2 (T3 when the card's tier is T3), whose body lists the earlier PRs and cards so that agent_evaluator can compare the two. Formats: `docs/CONTRACTS.md` sections 4, 6 and 20. Main-session role: Chief of Staff, as in Make.

Words in capitals inside commands are placeholders: DATE, BRIEF_ID, CARD_ID (the rerun card id, like B-2026w43-01-r1), OWNER, TIER. Run each command as written, one per Bash call. Bash may run only git on claude/ branches, gh api reads and comments on this repository, and the scripts these steps name. If a command is denied or fails, stop and show the owner; never work around a denial.

No brief id given: run `scripts/card.sh prs --state all`, show the owner the PRs whose card status is failed or that closed unmerged, and ask which brief to rerun.

## Blind rules

- You, the main session, never Read, `git show`, `git grep` or `scripts/card.sh show` anything under `drafts/`, `cards/` or `actions/` that belongs to BRIEF_ID or to an earlier rerun of it, and never open its earlier PRs or their comments. `scripts/card.sh rerun` reads the earlier result's states for you and prints ids, states and paths only.
- The subagent gets exactly the `context=` and `input=` paths that `scripts/card.sh rerun` prints, plus the card it fills. Nothing from the earlier attempt goes into its prompt: no draft text, card text, PR comment, control/check finding or reviewer note.
- The brief's untrusted_inputs are not fetched. The rerun prepares no action under `actions/`: a prepared call stays a JSON file in its outputs folder, and the card's action_hash is none.
- A rerun card with status done whose sources name an earlier card, `actions/`, `inputs/untrusted/`, a URL, or `drafts/` outside its own outputs folder fails validation: the rerun was not blind, so its status must be failed.

## Steps

1. Run `scripts/card.sh today`. Note `date=` (DATE).
2. Run `git fetch origin`.
3. Run `scripts/card.sh rerun BRIEF_ID DATE`. It prints the brief line (`owner=` is OWNER, `tier=` is TIER), the earlier PRs and cards with their states, `reason=` lines, `context=` and `input=` lines, `card=` (CARD_ID) with `outputs=` and `manifest=`, `branch=` with `state=`, `why=` lines and `eligible=`.
   - `eligible=no`: stop. Show the owner the `why=` lines. When a rerun PR already exists for this key, that PR is the result; give its number.
   - `eligible=yes`: show the owner the `reason=` lines and the input paths, then go on.
4. Make the branch.
   - `state=new`: run `git switch -c claude/rerun/DATE/BRIEF_ID origin/main`.
   - `state=pushed` (an earlier session pushed it and stopped): run `git switch -c claude/rerun/DATE/BRIEF_ID origin/claude/rerun/DATE/BRIEF_ID`.
   - Either way, when git says the branch already exists in this clone, run `git switch claude/rerun/DATE/BRIEF_ID` instead.
   - A switch denied with `git-behind-main`: stop. The pushed branch was cut from an older main and holds older hook files. Tell the owner to press Update branch on its PR, or to delete the branch when it has none, then to run /rerun again.
5. When an `input=` path starts with `.mkt/control-memory/`, run `scripts/fetch_control_memory.sh`. A warning means that section is unknown this run; it goes under risks in the card.
6. Run `scripts/card.sh new CARD_ID --agent OWNER --tier TIER`. On a pushed branch the card exists and is left unchanged; go to step 8.
7. Call the Agent tool with subagent_type OWNER. The prompt, with the real paths and ids filled in: "Blind rerun of brief BRIEF_ID. Read only these files: (every context= and input= path). Do not open, Glob or Grep anything under drafts/, cards/, actions/, inputs/untrusted/, memory/proposals/ or plan/, and do not search the repository for BRIEF_ID: no earlier attempt is available to you, and none is needed. Write the deliverable only under (the outputs= folder); a prepared external call goes there as a JSON file, never under actions/. Change no memory file and write no proposal; name memory changes under memory_update in the card instead. Fill every section and the front matter of cards/CARD_ID.md, starting from tier TIER: sources lists exactly the files you read, sources_read none, instruction_found no, action_hash none." When the Agent result says the agent runs in the background (for example "Async agent launched"), do nothing else until its hand-back arrives as a task notification: no card edit, no git, no PR, and never a failed card for a subagent that has not handed back. Wait by ending your turn. Until it hands back, no Stop message applies, neither the card check nor the cloud runtime's reminder to commit untracked files: change nothing and end your turn again. Never pass `run_in_background` and never call ReadNotifications (both are denied). If it has not handed back 30 minutes after the launch, Edit the card to status failed with that reason under risks.
8. Run `scripts/card.sh validate cards/CARD_ID.md`. On errors, call the same subagent once more with the error lines only (wait for its hand-back as in step 7), then validate again. Still invalid: Edit the card yourself to status failed, the errors under gate_results, none in empty sections; validate until ok.
9. Run `scripts/route.sh --tier-floor TIER --card cards/CARD_ID.md`. A higher tier: Edit the card's tier. blocked true: card status failed, the reason under gate_results, tier T3. Validate again.
10. Run `git status --short`. Expect only new files (`??`) in the outputs folder, the card and ledger/audit. A changed file that was already there (` M`) stays out of the commit: run `git restore memory` for a memory section and `git restore drafts` for a draft, such as an earlier rerun's output. New files outside `drafts/rerun/BRIEF_ID/` stay out because step 12 adds only that folder and the card. In each of these cases the rerun broke its rules: Edit the card to status failed, name the paths under risks, and validate again.
11. Run `scripts/card.sh rerun BRIEF_ID DATE --write`. It writes the PR body `drafts/rerun/BRIEF_ID/manifest.md`: the rerun card and outputs, the earlier PRs and cards to compare, and the exact paths the subagent was given.
12. Run `git add drafts/rerun/BRIEF_ID cards/CARD_ID.md`, `git commit -m "Rerun BRIEF_ID blind"`, then `git push origin claude/rerun/DATE/BRIEF_ID`.
13. Run `scripts/open_pr.sh --branch claude/rerun/DATE/BRIEF_ID --title "Rerun BRIEF_ID blind" --body-file drafts/rerun/BRIEF_ID/manifest.md --label T2`. When the card's tier is T3, pass `--label T3` instead of `--label T2`.

## Finish

1. Run `scripts/card.sh validate --changed`. Fix every error with Edit (status failed is a valid card), then `git add cards`, `git commit -m "Fix rerun card DATE"` and `git push origin claude/rerun/DATE/BRIEF_ID`. A push is denied while a pushed card fails validation.
2. Run `git add ledger/audit`, `git commit -m "Audit lines DATE"` and `git push origin claude/rerun/DATE/BRIEF_ID`, so the audit lines ride with the rerun. Skip when there is nothing to commit.
3. Tell the owner: the PR URL, the `reason=` lines, the card's status, tier and confidence, the paths the subagent was given, and any warning. The evaluator compares the rerun with the earlier result. Merge keeps the rerun's output on main as evidence; close returns it. Either way the brief's status does not change, and Make does not pick the brief up again.

## Rules

- One rerun per brief per day: the branch `claude/rerun/DATE/BRIEF_ID` is the key. There is no run lock.
- At most one open rerun PR per brief. `scripts/card.sh rerun` refuses while one is open.
- Pseudonymized ids only, as everywhere.
