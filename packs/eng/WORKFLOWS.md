# Engineering workflows

This file describes the GitHub Actions workflows of the engineering pack. They run in the code repository (`airalong/unplugpdf`). The template keeps them in `packs/eng/files/.github/`; the install copies them to `.github/`. Build plan: sections 6.4 to 6.6 and 9.1, decisions Y28 to Y30 and Y37. The checks they run are in `eng/policy/README.md` and `docs/CONTRACTS.md` section 26.9 of the template.

No workflow deploys, sends or spends. Only `eng-review` calls a model. Only `eng-review` and `eng-kill` read a secret, and both read it from the Actions environment `eng-control`, which is limited to `main`.

## The workflows

| Workflow | Starts on | What it does | Writes |
| --- | --- | --- | --- |
| `privacy-guard` | Every pull request into `main`; every push to `main` | Required check. Builds the commit in its own job. Then runs the guard of the rules commit on the source (read from git objects) and on the built site. | Check `privacy-guard`; a page when it is red on `main` |
| `eng-paths` | Every pull request into `main`; every push to `main` | Required check. Runs `eng/core/checks/eng-paths.py` of the rules commit: `--live` on the change of a pull request, `--tree` on a push to `main`. | Check `eng-paths`; a page when it is red on `main` |
| `eng-owner-ok` | The label `owner-ok` or `eng-overturned` added to or removed from a pull request | Records your label on the head commit that you saw, and takes the record back when the label is removed or another account adds it. | Status `eng/owner-ok` or `eng/overturned`; a page when another account added the label |
| `eng-review` | A pull request into `main` opens, gets a push, reopens or becomes ready; the label `eng-overturned` added or removed | The Code Reviewer. Reads the change as data and writes a verdict. Removing `eng-overturned` takes the overturn back and reviews again. | Status `eng/review`; one comment marked `<!-- eng-review -->` |
| `eng-merge-audit` | A pull request into `main` closes merged | Runs the template's `merge_audit.py`. Pages an agent merge without your approval on the head, a merge by anyone but you, a review by the machine account, owner-only paths in a pull request that is not wholly yours, a sensitive owner-only path in yours (the other owner-only paths go to a daily digest issue), and a merge whose required checks were not green on the merged head. | Pages; one digest issue a day |
| `eng-request-guard` | An `eng-request` issue is opened, edited, labeled, unlabeled or reopened; the label `eng-request` is created, edited or deleted | Decides on the event alone. Removes the label and pages when the change, the issue or any edit of its text is not yours; pages when another account removes the label, and on any rename or deletion of the label. | Label removal; a page |
| `eng-kill` | You, by hand (Actions or the app) | Adds or clears a row in `control/kill.yaml` on `control-state`. | One commit on `control-state` |
| `eng-heartbeat` | Every hour, while `ENG_HEARTBEAT_ENABLED` is `true`; the audit once a day (05:41 UTC) from Day 0 | Pages a missed `eng-make` day and a day over the run ceiling. Once a day it pages the ruleset bypasses (or, when GitHub refuses that list, the pushes to `main`) and the `control-state` commits of each day that has any. | Pages |

The deploy build is not an `eng-*` workflow. It is the job `deploy-build` of the code repository's own `ci.yml`, which you add by your own pull request (`eng/runbooks/deploy.md` section 1). One CI run that you start by hand on `main` then tests all five browsers and saves the build (build plan 6.5 step 7).

A page is an issue with the label `page`, assigned to you, with an @mention. GitHub emails it to you. A page names numbers, logins, commits and rule names. It never holds text that an agent wrote.

## Statuses

Every status below is posted with the workflow's `GITHUB_TOKEN`, so its creator is `github-actions[bot]`. A reader trusts a status only from that creator.

| Context | Posted by | Meaning |
| --- | --- | --- |
| `eng/owner-ok` | `eng-owner-ok` | `success`: you added `owner-ok` while this commit was the head (description `owner-ok by <login> for this head commit only`). `failure`: the label was removed, or another account added it. Only the newest status counts (`eng/core/checks/owner_ok.py`). |
| `eng/overturned` | `eng-owner-ok` | The same for `eng-overturned`. `eng-review` checks the overturn itself on your labeled event; on a later event for the same head it keeps the overturn only while the label is on now and the newest `eng/overturned` record is a success. |
| `eng/review` | `eng-review` | `pending` while the review runs; `success` for `pass`, `not applicable (owner PR)`, `not applicable (no changed files)` or `overturned by owner (PR #<n>)`; `failure` for a block, a fork, the switch off or `overturn taken back`; `error` when the job could not run. |

Any workflow in the repository can post a status as `github-actions[bot]`. So these statuses are only as strong as the protection of `.github/`: the push ruleset `owner-paths` and the hooks (plan 6.6).

## How you use the labels

- **A gated change.** Read the change. Add the label `owner-ok`. `eng-owner-ok` records it on the head commit, and `eng-paths` and `privacy-guard` run again with it. The label covers the head commit at the moment you add it: look at the pull request again, and if an agent pushed while you read, remove the label, read the new commit and add it again. A new push needs a new label. Removing the label takes the record back.
- **Overturn an `eng/review` block.** First comment `overturned: <reason>` on the pull request. Then add the label `eng-overturned`. The overturn passes when you added the label, the head commit has a block, and your comment came after that block. It covers that head commit and that pull request only. To take it back, remove the label: `eng-review` posts a failure and reviews the change again.
- **Re-runs.** A re-run keeps the event of its first run, with your login as the sender and the old labels. Anyone with Write can start one, the machine account too. So a re-run counts your old label event only when you started it yourself, and an `eng-review` re-run that you did not start posts nothing and runs no model. Re-run a red run yourself from the Actions page.
- **Ask for a five-browser run.** When the Code Reviewer asks for it, add the label `cross-browser` yourself (Y29).

## Variables, secrets and environments

| Name | Kind | Read by | Value |
| --- | --- | --- | --- |
| `ENG_OWNER_LOGIN` | Variable | All | Your GitHub login. No default. |
| `ENG_BOT_LOGIN` | Variable | `eng-paths`, `privacy-guard`, `eng-review`, `eng-merge-audit` | The machine account's login. No default. |
| `ENG_REVIEW_ENABLED` | Variable | `eng-review` | `true` from E2, after the key is in `eng-control`. Any other value: agent pull requests get a failure "not enabled yet". |
| (none) | Pinned in `eng-review.yml` | `eng-review` | The Claude Code version and the sha512 of its two npm tarballs. You change all three together by your own pull request; there is no variable for the version. |
| `ENG_HEARTBEAT_ENABLED` | Variable | `eng-heartbeat` | `true` from E3, when `eng-make` has its schedule. |
| `ENG_TZ` | Variable | `eng-heartbeat` | The IANA zone of the routines, the same as `MKT_TZ` in the cloud environments (example: `Asia/Dubai`). No default. |
| `ENG_CONTROL_BOT_LOGIN` | Variable | `eng-heartbeat` (audit) | Optional, from E6: the engineering control App's login (`<slug>[bot]`). The daily audit then lists only the rows that are not the App's own writes. |
| `ENG_MAKE_GRACE_MINUTES` | Variable | `eng-heartbeat` | Optional. Minutes after the scheduled time; default 60. |
| `ENG_DAILY_RUN_CEILING` | Variable | `eng-heartbeat` | Optional. Runs a day before a page; default 4 (Y20). |
| `eng-control` | Environment | `eng-review` (job review), `eng-kill` | Deployment branches: `main` only. |
| `ANTHROPIC_API_KEY` | Secret in `eng-control` | `eng-review` | The key of the engineering Console workspace (O12). Never a repository secret. |
| `ENG_CONTROL_APP_CLIENT_ID`, `ENG_CONTROL_APP_PRIVATE_KEY` | Secrets in `eng-control` | `eng-kill` | The engineering control App (step 48). |

## Limits of the Code Reviewer (Y28)

Model `sonnet`, at most 30 turns, at most US$1.50 and 20 minutes for each review. These values are fixed in `eng-review.yml` and `eng/core/control/eng_review.py`; `run_model.sh` refuses more than 60 turns, US$5.00 or 45 minutes. Set the monthly limit (example: US$40) on the Console workspace. When the limit is spent, the review writes no verdict, `eng/review` stays red, and the merge waits.

## How the workflows call the checks

The checks of steps C3 and C4 run from a clone of the rules commit: the pull request's base, or the pushed commit. Each workflow first requires the script on that commit, with a clear message, because a base commit from before the install has none.

- `python3 eng/core/checks/owner_ok.py --live`: prints `OWNER_OK_SHA=<head or empty>` and writes it to the step output. It reads `HEAD_SHA`, `PR_LABELS`, `EVENT_ACTION`, `EVENT_LABEL`, `EVENT_SENDER`, `ENG_OWNER_LOGIN` and the head's statuses (`GH_TOKEN`).
- `node scripts/privacy-guard.mjs source`: reads the tree of `HEAD_SHA` from git objects, never the working tree, with the allowlist next to the guard. With `BASE_SHA` (pull requests only) an event table change needs `OWNER_OK_SHA` equal to the head.
- `node scripts/privacy-guard.mjs dist --root .privacy-guard/dist`: reads the built site under `<root>/apps/web/dist` and `<root>/apps/web/pay/dist`.
- `python3 eng/core/checks/eng-paths.py --live` on a pull request (with `BASE_SHA`, `HEAD_SHA`, `HEAD_REF`, `PR_NUMBER`, `PR_LABELS`, the event fields, both logins and `GH_TOKEN`), and `--tree` on a push to `main` (`HEAD_SHA` only).

Exit 0 is a pass, 1 a rule failed, 2 the check could not run. The workflow fails on any exit but 0.

## Your steps

1. Make the variables `ENG_OWNER_LOGIN` and `ENG_BOT_LOGIN` (O10).
2. Make the labels of plan 6.5, with `owner-ok`, `eng-overturned` and `page` (O10).
3. Make the environment `eng-control` with the deployment branch `main` only (O8).
4. In the `main` ruleset, require the checks `ci`, `privacy-guard` and `eng-paths`, each from GitHub Actions. In E2 add `eng/review`, also from GitHub Actions (integration 15368): a required status with any source passes on a status that the machine account posts itself (O8).
5. E2: put `ANTHROPIC_API_KEY` in `eng-control` (O12). Then set `ENG_REVIEW_ENABLED` to `true`.
6. E3: set `ENG_TZ`, then `ENG_HEARTBEAT_ENABLED` to `true`.
7. E6: register the engineering control App with Contents read and write on this repository only. Put its client id and private key in `eng-control`. Add the App to the bypass list of the `control-state` ruleset (step 48).
8. Read every workflow before you merge the install pull request. A workflow that runs on `pull_request` runs the pull request's own copy of its file, so `.github/` must stay an owner path.

## Choices made

- A required check never has a job-level `if:` that can skip it. `privacy-guard` uses `if: always()` and fails when its build failed, because GitHub counts a skipped required check as passed.
- The guard job and the agent's code never run in the same job. The build job runs the agent's code; the guard job reads it as files.
- The Code Reviewer runs on agent pull requests. A pull request is yours only when you opened it, its branch is outside `eng/`, every commit is authored by you and committed by you or GitHub's `web-flow`, and no commit names the machine account. `eng-paths` uses the same rule for "not applicable".
- `eng-kill` lets any account add a row, because a stop is always safe. Only you can clear a row.
- `eng-heartbeat` only pages. It never writes a kill row, so it needs no App token.
- `eng-merge-audit` runs only `merge_audit.py`. Its rule 2 (milestone M1) pages every merge by anyone but you, so one merge pages once.
- `eng-owner-ok` takes a record back with a failure status when the label is removed or another account adds it. The checks count only the newest status, so an old `owner-ok` never comes back by itself.
- `eng-owner-ok` has `pull-requests: write` as well as `issues: write`, so it can remove a label from a pull request (row EF8 of `eng/COMPAT.md` records the check on the sandbox).
- Only the review step of `eng-review` holds `ANTHROPIC_API_KEY`. The step before it installs the pinned Claude Code with `npm install --ignore-scripts`, after a check of both tarballs against pinned sha512 values.
- The guard job of `privacy-guard` installs nothing: the guard uses Node built-ins only. The deploy build is a job of `ci.yml`, so one run builds and tests what you deploy.
- Every action is pinned to a full commit SHA. Update a pin only to a release that is at least two weeks old, and update every workflow together.

| Action | Version | Commit |
| --- | --- | --- |
| `actions/checkout` | v7.0.1 | `3d3c42e5aac5ba805825da76410c181273ba90b1` |
| `actions/setup-node` | v7.0.0 | `820762786026740c76f36085b0efc47a31fe5020` |
| `actions/upload-artifact` | v7.0.1 | `043fb46d1a93c77aae656e7c1c64a875d1fc6a0a` |
| `actions/download-artifact` | v8.0.1 | `3e5f45b2cfb9172054b4087a40e8e0b5a5461e7c` |
| `actions/create-github-app-token` | v3.2.0 | `bcd2ba49218906704ab6c1aa796996da409d3eb1` |
| `pnpm/action-setup` | v6.1.0 | `ea17c68df8912ef543352723c149a84f56e3d413` |
