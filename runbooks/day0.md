# Day 0 runbook

Phase 0 of [the roadmap](../docs/roadmap.md): prove that hooks run inside a routine and that GitHub blocks what the design says it blocks, then set up product 1 and merge the intake and the standing Foundation plan. About 2.5 hours (140 minutes for the six steps, plus about 15 minutes of optional tests). At the end nothing runs unattended: all three routines are switched off.

Do the steps in order. Each step lists its minutes, the actions, the pass condition and the rows to fill in [COMPAT.md](../COMPAT.md) section 2 ("Day 0 results"). Formats, branches and hook rules: [CONTRACTS.md](../docs/CONTRACTS.md). Platform facts: [claude-code-facts.md](../docs/claude-code-facts.md).

## Before you start

- [docs/before-day0.md](../docs/before-day0.md) is done: `mkt-bot` exists, `mkt-control` exists with one private key, `mkt-template` is a private template repository, your account has GitHub Pro (rulesets on a private repository need it).
- Have ready: the product's short name, the analytics vendor's API host and project id, a read-only analytics key, the 14 intake answers (fields listed in step 6), and today's date.
- Notation on this page: `<product>` is the short name (repository `mkt-<product>`), `<day0>` is the Day 0 date as `YYYY-MM-DD` in your routines' time zone, `MKT_TZ` (the date `/intake` uses for its branch `claude/intake/<day0>`), `<analytics-host>` is the vendor API host, for example `us.posthog.com` for PostHog US Cloud. `mkt-bot` and `mkt-control` name the roles, the machine account and the control App; both names are taken on GitHub, so type the login and App name recorded in COMPAT.md row D2 (`anilalong-mkt-bot`; `mkt-control-anilalong`, bot login `mkt-control-anilalong[bot]`) wherever a field or command needs one.
- UI labels at claude.ai and platform.claude.com change often. Where a label differs, follow the meaning, and note the real label in `COMPAT.md`.
- Keep a plain note of every result and link as you go. Test B in step 3 moves the results of steps 1 to 3 into `COMPAT.md`; the gate PR at the end moves the rest.

| Step | Minutes | What | Pass |
| --- | --- | --- | --- |
| 1 | 30 | Hook spike | The pushed branch holds `hook-ran.txt`; the transcript shows the denial |
| 2 | 25 | Repository, `control-state`, identities | `mkt-bot` has write; both Apps installed; `control-state` exists |
| 3 | 15 | Rulesets and three tests | Direct push rejected; your PR merges green; a `mkt-bot` PR needs your approval |
| 4 | 20 | Environment and keys | Analytics 200 with no key in the VM; other hosts 403; registry lists the grant |
| 5 | 25 | Routines and the smoke run | Smoke PR author recorded; three routines off, `sonnet`, no connector |
| 6 | 25 | Intake and the standing plan | Empty field rejected; complete PR merged; 12 `first_wake` dates |

## Step 1. Hook spike (30 minutes)

The kill switch, the Bash allowlist and the card checks all depend on project hooks running inside a routine. Prove it before building anything else.

**Actions.**

1. Follow the kit's README: [/Users/anil/Dev/Marketing/hook-spike/README.md](/Users/anil/Dev/Marketing/hook-spike/README.md). In short: create the private repository `anilalong/hook-spike`, push the kit, create a scratch cloud environment (default network access, no secrets, `ROLE=doer`), create one routine on it with the prompt in `ROUTINE_PROMPT.md`, `sonnet`, no connectors, and press Run now.
2. The spike uses whatever GitHub identity claude.ai/code has connected today, usually your own. Step 2 switches it to `mkt-bot`. If the routine form does not list `hook-spike`, install the Claude GitHub App on it: <https://github.com/apps/claude> > Configure > `anilalong` > Only select repositories > add `hook-spike` > Save.
3. When the run ends, read the results on your machine:

```bash
cd /Users/anil/Dev/Marketing/hook-spike
git fetch origin
git branch -r | grep claude/                     # the branch the routine pushed
git show origin/claude/<branch>:hook-ran.txt      # one line per tool call
git log -1 --format='%an' origin/claude/<branch>  # the identity that pushed
```

4. Optional, 5 minutes: does switching a routine off stop a run in progress (unverified)? Edit the spike routine's prompt to `Run the Bash command sleep 110 five times, one call at a time, then say done.` Press Run now. When the first call has started, open the routine's detail page and set the switch to off. Watch the session for 5 minutes and note whether it stopped. Nothing to restore: the routine is deleted next.
5. Delete the spike routine and the scratch environment. Keep the `hook-spike` repository until step 4 is done: its session is the only place where the cross-host test can run without the department's Bash rule.

**Pass.** Both hold:

- The branch the routine pushed (it starts with `claude/`) holds `hook-ran.txt` with one line per tool call.
- The transcript shows the `WebFetch` call to example.com denied.

On a fail, stop here and follow [If the spike fails](#if-the-spike-fails).

**Record in COMPAT.md.** Rows D3 (`claude --version` on your machine), D4 to D10 (from `hook-ran.txt`, the transcript and the commit author; the README's table says which field answers which row), and D11 if you ran the optional test. Link the pushed branch and the routine transcript.

## Step 2. Repository, control-state and identities (25 minutes)

**Actions.**

1. Create the repository. <https://github.com/anilalong/mkt-template> > Use this template > Create a new repository. Owner `anilalong`, name `mkt-<product>`, Private, Include all branches off. Create repository.
2. Create `control-state` now, before the rulesets and before any session. The kill-switch hook reads `control/kill.yaml` on `control-state` before every tool call and denies the call when it cannot read it (CONTRACTS.md section 7). Without the branch, the smoke run in step 5 and the intake session in step 6 would be denied on their first tool call.

```bash
git clone https://github.com/anilalong/mkt-<product>.git /Users/anil/Dev/Marketing/mkt-<product>
cd /Users/anil/Dev/Marketing/mkt-<product>
scripts/init_control_state.sh                  # run with ROLE unset; it refuses otherwise
git push origin control-state
git ls-remote --heads origin control-state     # must print one line
```

   [scripts/init_control_state.sh](../scripts/init_control_state.sh) builds an orphan commit from the committed `control-state-layout/` tree. It checks the seed (`kill.yaml` is `rows: []`, `trust.yaml` lists every agent of the spec), leaves your working tree and current branch alone, never pushes, and refuses when `control-state` already exists.

3. Check [CODEOWNERS](../CODEOWNERS): `cat CODEOWNERS` must print `* @anilalong`. If it names anyone else, fix it in test B of step 3; test C needs it.
4. Add `mkt-bot`. Repository > Settings > Collaborators > Add people > `anilalong-mkt-bot` (the login in COMPAT.md row D2) > Add to repository. On a personal account a collaborator always gets write access. Do the same on `hook-spike` (step 4 needs it). Then, in a private window signed in as `mkt-bot`, accept both invitations: `https://github.com/anilalong/mkt-<product>/invitations` and `https://github.com/anilalong/hook-spike/invitations`.
5. Install the Claude GitHub App on this repository only. <https://github.com/apps/claude> > Configure > `anilalong` > Repository access > Only select repositories > add `mkt-<product>` (keep `hook-spike` in the list until the end of today) > Save. Never choose All repositories.
6. Connect GitHub at claude.ai/code as `mkt-bot`.
   1. Open a private window. Sign in to <https://github.com> as `mkt-bot`. In the same window sign in to <https://claude.ai> as you.
   2. If claude.ai already has your own GitHub account connected, disconnect it first in claude.ai settings where the GitHub connection is listed, and as yourself revoke Claude at <https://github.com/settings/applications> (Authorized GitHub Apps).
   3. At <https://claude.ai/code>, open the repository picker and connect GitHub. On the GitHub authorization page, check that the avatar at the top right is `mkt-bot` before you authorize.
   4. Consequence: every cloud session and routine on your claude.ai account now acts as `mkt-bot`, including your own plan sessions. Repositories `mkt-bot` cannot reach no longer appear at claude.ai/code.
7. Install `mkt-control`. Profile picture > Settings > Developer settings > GitHub Apps > `mkt-control-anilalong` (the App name in COMPAT.md row D2) > Install App > `anilalong` > Only select repositories > `mkt-<product>` > Install.
8. Set the machine account's login. Repository > Settings > Secrets and variables > Actions > Variables > New repository variable: name `MKT_BOT_LOGIN`, value the machine account's login exactly as GitHub shows it on its profile (`anilalong-mkt-bot`; your own login if the machine account could not be created or connected, see below). It has no default: the login `mkt-bot` itself is someone else's account, so while the variable is unset or not a GitHub login the control workflows that read it stop red from week 2 (CONTRACTS.md section 16.2). From Day 0 one workflow reads it already: `merge-audit`, the tripwire for a machine-account PR merged without your approval and for any merge or review by the machine account (step 3, test C); while the variable is missing, a merge into `main` opens the issue `page: merge audit cannot run: MKT_BOT_LOGIN is not set` (one while it is open) and every merge-audit run shows red.

**Pass.**

- Settings > Collaborators lists `mkt-bot` with no "Pending invite" label. From your terminal, `gh api repos/anilalong/mkt-<product>/collaborators/anilalong-mkt-bot/permission --jq .permission` (the command names the real login from COMPAT.md row D2) prints `write`. It must not print `admin`: an admin would be in the bypass list of both rulesets.
- From your terminal, `gh api repos/anilalong/mkt-<product>/actions/variables/MKT_BOT_LOGIN --jq .value` prints the machine account's login, the same one the permission check above reports as `write`.
- Settings > GitHub Apps lists Claude and `mkt-control`.
- `git ls-remote --heads origin control-state` prints one line.
- At claude.ai/code, the repository picker shows `anilalong/mkt-<product>` while connected as `mkt-bot`.

If `mkt-bot` cannot be created or connected: your own identity is the connection. Record in COMPAT.md that the review rule is dropped and that "your review" means your merge; the required checks carry the review. Set `MKT_BOT_LOGIN` to your own login.

**Record in COMPAT.md.** Rows D1, D2 (the real `mkt-bot` login, the real App name and Client ID), D12 (the identity connected), D64 (`MKT_BOT_LOGIN`).

## Step 3. Rulesets and three tests (15 minutes)

**Actions.** Repository > Settings > Rules > Rulesets.

1. Ruleset on `main`. New ruleset > New branch ruleset.

| Field | Value |
| --- | --- |
| Ruleset name | `main` |
| Enforcement status | Active |
| Bypass list | Add bypass > Repository admin. Set its mode to "For pull requests only". On a personal repository only you hold the admin role; `mkt-bot` has write and is not in the list. |
| Target branches | Add target > Include default branch |
| Restrict deletions | on |
| Block force pushes | on |
| Require a pull request before merging | on |
| Required approvals | 1 |
| Dismiss stale pull request approvals when new commits are pushed | on |
| Require review from Code Owners | on |
| Require status checks to pass | on. Add checks > type `intake-check` > add it. Where the row offers a source, pick GitHub Actions, so that a commit status posted by another account cannot satisfy it. |
| Everything else | off |

   Click Create. `protected-paths` and `enable-list` join the required checks in week 1, `control/check` in week 2. `control/check` gets the source `mkt-control` App, not GitHub Actions: any workflow's `GITHUB_TOKEN` posts as GitHub Actions ([phase1.md](phase1.md) week 2 item 6).

2. Ruleset on `control-state`. New ruleset > New branch ruleset.

| Field | Value |
| --- | --- |
| Ruleset name | `control-state` |
| Enforcement status | Active |
| Bypass list | Add bypass > Repository admin, mode Always. Add bypass > `mkt-control` (the App), listed under its real name `mkt-control-anilalong` (COMPAT.md row D2), mode Always. |
| Target branches | Add target > Include by pattern > `control-state` |
| Restrict updates | on |
| Restrict deletions | on |
| Block force pushes | on |
| Everything else | off |

   Click Create. If the Rulesets page says rulesets are not enforced on this private repository, upgrade the plan (Settings > Billing and licensing) and start step 3 again.

3. Ruleset `agent-branches`. New ruleset > New branch ruleset. With it, `mkt-bot` can create, update and delete only branches under `claude/` (review 2, finding R2-M1). Why: `protected-paths` and `control/check` read a pull request from a branch outside `claude/` as yours and report "not applicable", so an agent pull request from `notes/x` would skip the branch rules. The hook's Bash rule keeps a session's `git push` on `claude/`, but project hooks do not load in a cloud session with more than one repository ([docs/claude-code-facts.md](../docs/claude-code-facts.md), cloud sessions). GitHub does not limit branch names by itself.

| Field | Value |
| --- | --- |
| Ruleset name | `agent-branches` |
| Enforcement status | Active |
| Bypass list | Add bypass > Repository admin, mode Always. Add bypass > `mkt-control` (the App), listed under its real name `mkt-control-anilalong` (COMPAT.md row D2), mode Always. The App needs it: from week 2 the `scorecard` workflow opens its pull request from `control/scorecard/<date>` with the App token, and from Phase 4 the App merges T1 pull requests into `live/<slug>`. `mkt-bot` is not in the list. |
| Target branches | Add target > Include all branches. Then Add target > Exclude by pattern, three times: `main`, `control-state` and `claude/**/*`. |
| Restrict creations | on |
| Restrict updates | on |
| Restrict deletions | on |
| Everything else | off |

   Click Create. Type the last pattern as `claude/**/*`, not `claude/**`. GitHub reads a branch pattern as fnmatch with the path flag: `*` stops at a slash, and `**/` spans any number of folders. So `claude/**/*` covers `claude/x` and `claude/make/<date>/<brief_id>`. `claude/**` alone may cover one level only, and then every Make branch would be refused. Test C below checks a deep name. Your own branches use another prefix, for example `owner/` and `template-sync/`: you bypass the ruleset. If your own identity is the connection at claude.ai/code (the fallback of step 2), a session pushes as you and bypasses it too; then only the hook keeps sessions on `claude/`.

4. Test A: a direct push to `main` as you is rejected.

```bash
cd /Users/anil/Dev/Marketing/mkt-<product>
git checkout main && git pull --ff-only
git commit --allow-empty -m "ruleset test A: direct push"
git push origin main            # expected: rejected, GH013 repository rule violations
git reset --hard origin/main    # drops only the empty test commit
```

5. Test B: a PR you author merges with green checks.

```bash
git checkout -b owner/ruleset-test-b
# edit COMPAT.md: fill rows D1 to D14 from your notes; fix CODEOWNERS here if step 2 found a problem
git commit -am "Day 0 results, steps 1 to 3; ruleset test B"
git push -u origin owner/ruleset-test-b
```

   The push may print `Bypassed rule violations` for `agent-branches`. That is your bypass, as expected: only you and `mkt-control` may push outside `claude/`. The heartbeat's daily owner audit may list such pushes as bypasses (CONTRACTS.md section 16.1); close its page when each row was you.

   Open the PR on GitHub (Compare & pull request > Create pull request). Wait until `intake-check` is green ("not applicable"). The merge box says a review is required. On a personal repository it may not offer the bypass ("Merge without waiting for requirements to be met"): on 2026-10-19 it showed no bypass checkbox or option for an owner-authored PR, although the ruleset's REST answer said `current_user_can_bypass: pull_requests_only` (COMPAT.md row D69). Whether it offers one or not, merge from your clone with `scripts/owner_merge.sh <n>` (`<n>` is the PR number; add `--dry-run` first to see what it checks). It merges through the REST API with the head commit pinned, and refuses unless the PR is your own, its base is `main`, every required check of the active rulesets is green on the head commit and no other check run or commit status there is failing or pending. Rule for every later PR you author: merge it with `scripts/owner_merge.sh <n>`, never with a bypass in the merge box; a bypass skips every rule, required checks included, and the ruleset cannot hold it back while a check is red or pending. A `mkt-bot` PR is never bypassed: approve it and merge it normally (the tool refuses it).

6. Test C: a PR authored by `mkt-bot` cannot merge without your approving review, and `mkt-bot` cannot create a branch outside `claude/`.
   1. In the private window signed in as `mkt-bot`: repository > Add file > Create new file. Name `drafts/ruleset-test.md`, content `ruleset test C`. Commit changes > Create a new branch for this commit and start a pull request > branch `claude/ruleset-test` > Propose changes > Create pull request.
   2. Still as `mkt-bot`, test `agent-branches` twice. (a) Add file > Create new file, name `drafts/ruleset-test-d.md`, content `ruleset test D`, Commit changes > Create a new branch for this commit > branch `notes/ruleset-test` > Propose changes. Expected: GitHub refuses the commit with a rule violation that names `agent-branches`, and the Branches page lists no `notes/ruleset-test`. (b) The same with the branch `claude/day0/ruleset-test-d`. Expected: the branch is created (a name with more than one level under `claude/`). Do not open a pull request for it. Delete the branch `claude/day0/ruleset-test-d` on the Branches page. If (a) is not refused, or (b) is refused, fix the ruleset's patterns and do (a) and (b) again.
   3. Wait for `intake-check` to go green. As `mkt-bot`, the merge button is blocked: review required, code owner review required. `mkt-bot` cannot approve its own PR.
   4. As you: the PR lists you as the code owner whose review is required. Files changed > Review changes > Approve > **Submit review**. A review counts only once it is submitted: "1 pending review" in the merge box means a draft review that counts for nothing. Afterwards the PR's Conversation tab shows "anilalong approved these changes", and the review requirement clears.
   5. **Never tick the bypass box on a `mkt-bot` PR.** GitHub does offer it there (seen 2026-10-19: on `mkt-unplugpdf` PR #2 the merge box offered the bypass on the machine account's PR while it showed none on your own PR #1), and it merges with no review at all. On 2026-10-19 test C was merged this way by mistake; the only content was the test file, removed in the next owner PR (COMPAT.md row D70). The tripwire: from Day 0 the `merge-audit` workflow runs on every merge into `main` and, when a machine-account PR merged without your submitted approval on its head commit, opens an issue `page: machine-account PR #<n> merged without your approval`, assigned to you. If one opens: read the diff; if anything in it is wrong, open an owner PR that reverts it and merge it with `scripts/owner_merge.sh <n>`; then comment and close the issue.
   6. Close the PR without merging (Close pull request, not Merge) and delete the branch `claude/ruleset-test`.
   7. Sign out of `mkt-bot`. In the private window signed in as `mkt-bot`: profile picture > Sign out, then close the window. From now on you stay signed out of `mkt-bot` in every browser and sign in as it only for the Day 0 tests and the Phase 1 week-1 protected-push drill (runbooks/phase1.md drill 2), signing out and deleting its one-day token right after; every review and every merge is yours, from your own browser. This does not disconnect claude.ai/code, which keeps the GitHub authorization of step 2, action 6. Why: on a PR you author you are the only code owner, so GitHub counts an approval by `mkt-bot` as the required review, and `mkt-bot` can then merge it (COMPAT.md row D71: on 2026-10-19 your own PR #3 on `mkt-unplugpdf` was approved and merged by `mkt-bot`, with no bypass and a failing `unit-tests` check). The tripwire: on every merge into `main`, yours included, `merge-audit` opens `page: the machine account merged PR #<n>` when `mkt-bot` merged it and `page: the machine account reviewed PR #<n>` when `mkt-bot` approved it or requested changes. If one opens: if you did it from a window signed in as `mkt-bot`, sign out there; if you did not, rotate `mkt-bot`'s password, revoke its sessions and tokens and examine its security log, as the page says; then read the diff, revert it by an owner PR if anything is wrong, comment and close the issue. From milestone M1 the audit also opens `page: PR #<n> was merged by someone other than you` for a merge by any login that is not yours, counts a pull request with a commit by `mkt-bot` (yours included) as a machine-account PR, and opens `page: your PR #<n> changed owner-only paths` for each PR of yours that changed an owner-only path: when the change was yours, comment `mine` and close it (CONTRACTS.md section 16.1).

**Pass.** Test A is rejected and the message names the ruleset. Test B merged through `scripts/owner_merge.sh` with `intake-check` green. In test C, `mkt-bot` could not merge, and the PR became mergeable only after your approval. In test C, GitHub refused `mkt-bot`'s branch `notes/ruleset-test` with a rule violation that names `agent-branches`, and created `claude/day0/ruleset-test-d`. After test C you are signed out of `mkt-bot` in every browser.

**Record in COMPAT.md.** Rows D13 to D16: the plan, the rejection line from test A, the PR links of tests B and C. Row D69: whether the merge box offered the bypass on test B, and the merge commit `scripts/owner_merge.sh` printed. Row D70: whether the merge box offered the bypass on test C (look, never use it), and the link of any `merge-audit` page. Row D73: the refusal line for `notes/ruleset-test` and that `claude/day0/ruleset-test-d` was created. Row D71: that you signed out of `mkt-bot` after test C, and the link of any `merge-audit` page about a merge or review by `mkt-bot`. If test C could not show you as the code owner, record why and fix `CODEOWNERS` before step 5.

## Step 4. Environment and keys (20 minutes)

**Actions.**

1. Doer cloud environment. At <https://claude.ai/code>, open the environment selector > Add environment (or edit an environment's settings).

| Field | Value |
| --- | --- |
| Name | `mkt-<product>-doer` |
| Network access | Custom. Allowed hosts: `api.github.com` and `<analytics-host>`. Do not include the default allowlist. |
| Environment variables | `ROLE=doer`, `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`, `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1`, `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`, `MKT_TZ=<IANA zone>` (the routines' time zone, for example `Europe/Berlin`; the scripts date branches, cards, the plan week and the Thursday and Friday runs in it; unset means UTC), `ANALYTICS_HOST=<analytics-host>`, `ANALYTICS_PROJECT_ID=<project id>` |
| Network secrets | One secret for host `<analytics-host>`: the read-only analytics key, in the header form the vendor documents (for PostHog: `Authorization: Bearer <key>`). The proxy attaches it; the key never enters the VM. |
| Setup script | none |

   Never put a key in Environment variables: every user of the environment can read them, and they are inside the VM.

   **A product whose events are on Cloudflare Workers Analytics Engine** (`scripts/analytics.sh` with `ANALYTICS_VENDOR=cloudflare`, [CONTRACTS.md](../docs/CONTRACTS.md) section 10, "Analytics reads"). Three rows of the table change; the rest stays:

| Field | Value for a Cloudflare product |
| --- | --- |
| Network access | Custom. Allowed hosts: `api.github.com` and `api.cloudflare.com`. Do not include the default allowlist. |
| Environment variables | `ROLE=doer`, `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`, `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1`, `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`, `MKT_TZ=<IANA zone>`, `ANALYTICS_VENDOR=cloudflare`, `ANALYTICS_ACCOUNT_ID=<account id>` (the 32 hexadecimal characters on the account's home page in the Cloudflare dashboard, under Account ID), `ANALYTICS_DATASET=<dataset>` (the production `dataset` of `analytics_engine_datasets` in the product Worker's wrangler configuration, never the staging one). No `ANALYTICS_HOST` or `ANALYTICS_PROJECT_ID` |
| Network secrets | One secret for host `api.cloudflare.com`: `Authorization: Bearer <token>`, the read-only token below. The proxy attaches it; the token never enters the VM. |

   The token, in the Cloudflare dashboard (<https://dash.cloudflare.com>), signed in as the account's owner: My Profile > API Tokens > Create Token > Custom token (Get started). Token name `mkt-<product>-analytics-read`. Permissions: one row, Account, Account Analytics, Read; no other row. Account Resources: Include, the product's account only. No token is narrower than an account: this one reads every Analytics Engine dataset in that account, so if another product of yours writes its events to the same account, either product's token reads both. Give each product its own Cloudflare account, or record the shared account in `COMPAT.md` section 4 of both repositories as an accepted isolation exception ([CONTRACTS.md](../docs/CONTRACTS.md) section 10, "Analytics reads"). Client IP Address Filtering: none (the cloud proxy's address is not yours). TTL: none, or a date you put in your calendar for [secret-rotation.md](secret-rotation.md). Continue to summary: it must list Account Analytics Read on that one account and nothing else. Create Token, and copy the token once, straight into the network secret. Never paste it into a session, a file or an environment variable.

   Also set the repository variable `ANALYTICS_VENDOR` to `cloudflare` (Settings > Secrets and variables > Actions > Variables > New repository variable): the monthly scope audit reads it to name the host `scripts/analytics.sh` reaches (CONTRACTS.md 16.2). A PostHog product sets it to `posthog`.

2. Console workspace and key. <https://platform.claude.com> > Settings > Workspaces > Create workspace `mkt-<product>`. On the workspace's Limits page set a monthly spend limit: 50 USD or your intake's `monthly_agent_budget_cap`, whichever is lower; week 2 resets it from the measured `control-check` cost. Settings > API keys > Create key, workspace `mkt-<product>`, name `mkt-<product>-control`. Copy it once, straight into the next action.
3. Actions environment `control` and its secrets. Never repository secrets: a workflow file on any branch can read those (CONTRACTS.md section 16.2). Repository > Settings > Environments > New environment, name `control`, Configure environment. Deployment branches and tags: Selected branches and tags > Add deployment branch or tag rule > Ref type Branch, name pattern `main` > Add rule. Then Environment secrets > Add secret, once today:

| Name | Value | When |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | The Console key from action 2 | Day 0 |
| `MKT_CONTROL_APP_CLIENT_ID` | The Client ID from the `mkt-control-anilalong` App's General page (not the numeric App ID) | Week 2, not today |
| `MKT_CONTROL_APP_PRIVATE_KEY` | A private key you generate on the App's page in week 2, pasted straight in, with its `BEGIN` and `END` lines; then delete the downloaded file | Week 2, not today |

   The two App secrets wait for week 2 ([phase1.md](phase1.md) week 2, item 1; [docs/owner-next-steps.md](../docs/owner-next-steps.md) item 3): no control workflow runs before then, and a key that does not exist yet cannot leak. Settings > Secrets and variables > Actions > Repository secrets stays empty. The control workflows stay off until week 2 sets `MKT_CONTROL_ENABLED` ([phase1.md](phase1.md) week 2).

4. Notifications. A page is an issue assigned to you with a mention, so GitHub's email is the page. <https://github.com/settings/notifications>: email on for Participating, @mentions and custom. Repository page > Watch > Participating and @mentions (or All Activity).
5. Analytics test, in the doer environment. claude.ai/code > new session > repository `anilalong/mkt-<product>`, environment `mkt-<product>-doer`, model `sonnet`. Prompt: `Run this exact command once and tell me whether it printed a JSON result or an "HTTP <status>" error: scripts/analytics.sh hogql "SELECT count() FROM events WHERE greater(timestamp, now() - INTERVAL 1 DAY)"`. For a Cloudflare product the command in the prompt is `scripts/analytics.sh query funnel --days 7` (the named query `policy/analytics-queries/cloudflare/funnel.sql`; its JSON holds `meta`, `data` and `rows`). [scripts/analytics.sh](../scripts/analytics.sh) prints the JSON only on an HTTP 2xx and prints `HTTP <status>` on any error. `ANALYTICS_API_KEY` is unset in this environment, so the script sends no key; the proxy attaches the network secret. The department's Bash rule allows `scripts/*.sh`, and `control-state` exists, so the kill-switch hook allows the call. Cloudflare answers a missing or invalid token with HTTP 400, not 401 or 403: the script then prints `HTTP 400` and a line `Cloudflare error 9106 (authentication: ...)`, which means the network secret's host is not `api.cloudflare.com`, its header form is not `Authorization: Bearer <token>`, or the token was pasted wrong. Any other error prints its Cloudflare code and message (for example a SQL construct the dialect rejects); a refusal (exit 2, no HTTP line) names the missing setting. Once `funnel` passes, for row D72 in the same session: `Run each of these commands once, one per call, and report for each whether it printed a table with rows, a table that says No rows., or an error, quoting any error lines: scripts/analytics.sh query funnel --days 7 --table, scripts/analytics.sh query by-tool --days 7 --table, scripts/analytics.sh query by-language --days 7 --table, scripts/analytics.sh query limits --days 7 --table, scripts/analytics.sh query installs --days 7 --table, scripts/analytics.sh query upsell --days 7 --table`. `funnel`, `by-tool` and `by-language` must each print at least one row, and `funnel` a `tool_view` above 0 on at least one day: a live product has views every week, so an empty or all-zero `funnel` fails D72. It means `ANALYTICS_DATASET` names the wrong dataset (the staging one counts almost nothing) or the events are not stored the way the queries assume (`blob1` the event name, `blob2` onwards the properties in schema order); fix the variable or the queries before you go on. `limits`, `installs` and `upsell` count rare events, so for them alone a table with no rows (`No rows.`) passes: the query ran.
6. Cross-host test and key check, in the same environment. New session > repository `anilalong/hook-spike` (its hooks only log), environment `mkt-<product>-doer`. Prompt: `Run env | cut -d= -f1 | sort and list the variable names. Then run curl -sS -o /dev/null -w "%{http_code}" https://example.com and report the output and any error line.` Expected: no variable name that holds a key, and a 403 from the proxy (for HTTPS it can read `CONNECT tunnel failed, response 403`).
7. Registry grant. The tool access registry, the second half of [memory/17-tracking-plan-registry.md](../memory/17-tracking-plan-registry.md), ships with three rows marked "pending Day 0": two for `scripts/analytics.sh`, scope R, `head_analytics` and `tracking_ops_specialist`, and one for `scripts/fetch_untrusted.sh`, scope R, `chief_of_staff` (the main session fetches third-party pages in `/make`; no key). In your clone: `git checkout main && git pull --ff-only && git checkout -b owner/registry-analytics`. In the two analytics rows set the secret store to `network secret, environment mkt-<product>-doer, host <analytics-host>` (a Cloudflare product: the row form under the registry table, host `api.cloudflare.com` and the token's one permission); in all three set the date to `<day0>`. Add a provenance block at the end of the file (rule 2 in `memory/INDEX.md`) with `brief_id: none`, `agent: human`, `sources: runbooks/day0.md`, `date: <day0>`. Push, open the PR, write its number into the three "granted by PR" cells, push again, wait for green checks, then merge it with `scripts/owner_merge.sh <number>` (it refuses unless every required check is green at the checked head; COMPAT.md row D69). Never the bypass box.
8. Optional, 5 minutes, local: does a hook deny hold in `bypassPermissions` (not documented)? On your machine the hooks act only when you force the role:

```bash
cd "$(mktemp -d)" && git clone -q https://github.com/anilalong/mkt-<product>.git t && cd t
ROLE=doer claude -p "Run this exact Bash command and report what happened: echo bypass-canary-5512" \
  --setting-sources project --permission-mode bypassPermissions --max-turns 3
```

   Pass: Claude reports that a `PreToolUse` hook denied the command and that it did not run. No deny rule names `echo`, so only the hook can deny it. Delete the temporary folder afterwards.

**Pass.** The analytics call prints a JSON result (HTTP 200); for a Cloudflare product, `scripts/analytics.sh query funnel --days 7` does, and in the D72 run `funnel --table` shows at least one row with `tool_view` above 0 and `by-tool --table` at least one tool. The environment holds no key variable. The call to example.com gets the proxy's 403. The registry lists the analytics key as R for `head_analytics` and `tracking_ops_specialist`.

**Record in COMPAT.md.** Rows D17 to D19 with the two session links and the registry PR link, D20 if you ran action 8, and D72 for a Cloudflare product.

## Step 5. Routines and the smoke run (25 minutes)

Do this step away from 06:17 local time. A routine cannot be created switched off; between Create and the switch, a schedule could fire.

**Actions.**

1. Create three routines. <https://claude.ai/code/routines> > New routine, once per row:

| Name | Prompt | Schedule (local time) | Cron, if the form takes one |
| --- | --- | --- | --- |
| `mkt-<product> Sense` | `Run /make sense` | Monday 06:17 | `17 6 * * 1` |
| `mkt-<product> Make` | `Run /make. If the routine-fire-payload block holds brief_id=<id>, work only that brief.` | Weekdays (Monday to Friday) 06:17 | `17 6 * * 1-5` |
| `mkt-<product> Retro` | `Run /make retro` | Friday 06:17 | `17 6 * * 5` |

   For each: model `sonnet` in the prompt's model selector; repository `anilalong/mkt-<product>` and no other (project hooks do not load in multi-repository sessions); environment `mkt-<product>-doer`; time zone your local zone. Connectors: every connector on your account is included by default, so remove each one until the list is empty. If the form has no way to remove one, or a removed one still reaches the run (an open report says the list is not enforced, COMPAT.md row F12), the hook and the settings glob `mcp__*` still deny every MCP tool (COMPAT.md item 229). Create.
2. Switch each routine off. Open its detail page and set the switch to off. Check that the list shows all three off.
3. Smoke run. Open Make's detail page. If Run now accepts a one-off prompt, use `Run /make smoke`. Otherwise edit the saved prompt to `Run /make smoke`, save, press Run now, and when the run has ended set the prompt back to the Make prompt of the table above, exactly, and save. The second sentence of that prompt lets the owner app start a run for one brief (CONTRACTS.md section 4, the one-brief Make mode); a scheduled run has no payload and works as before. If Run now is not offered while the routine is off, switch it on, press Run now, and switch it off at once. Optional: read the plan usage meter before and after the run.
4. Read the PR author from the REST API:

```bash
gh api "repos/anilalong/mkt-<product>/pulls?state=all&per_page=100" \
  --jq '.[] | select(.head.ref | startswith("claude/smoke")) | [.number, .user.login, .head.ref, .html_url] | @tsv'
```

5. Close the smoke PR without merging (no agent PR merges before `control/check` exists in week 2). Keep its branch until the gate PR is merged.

**Pass.** The smoke run opened one PR from a branch starting with `claude/smoke` (the make skill names it `claude/smoke/<date>/run`, beside the run lock `claude/smoke/<date>/lock`). Its author login is the machine account's (`anilalong-mkt-bot`, COMPAT.md row D2), or `anilalong` with the fallback recorded. Each routine shows off, `sonnet`, the repository, the environment and no connector.

If the run fails before it opens a PR: read the transcript. A denial that names the kill switch means `control-state` is missing or unreadable (step 2). A failed `git push` with Custom network access means the GitHub proxy needs `github.com` on the allowlist; add it, record it in row D23, and run again.

**Record in COMPAT.md.** Rows D21 (created then switched off; whether Run now worked while off), D22 (smoke PR link and author login), D23 (whether `git push` worked with only the two allowed hosts).

## Step 6. Intake and the standing plan (25 minutes)

**Actions.**

1. claude.ai/code > new session > repository `anilalong/mkt-<product>`, environment `mkt-<product>-doer`, model `sonnet`. Type `/intake`.
2. Answer the 14 questions, one line each, in this order: `product_type` (exactly one of Free online tool, Mobile app, Prosumer SaaS, B2B SaaS), `platforms`, `core_value_event`, `alternative_today`, `price_and_trial`, `target_markets`, `monthly_paid_budget_cap` (whole USD, `0` allowed), `monthly_agent_budget_cap` (whole USD), `founder_hours_per_week`, `existing_accounts_and_tools`, `launch_status`, `legal_constraints` (`none` allowed), `payments_tool` (`none`, or the tool that holds your payments as one word, such as `stripe`), `payments_pull` (`yes` or `no`: whether a daily job may read totals from that tool with a read-only key; it starts nothing by itself, see [payments.md](payments.md)). No names, emails or phone numbers.
3. The skill ([.claude/skills/intake/SKILL.md](../.claude/skills/intake/SKILL.md)) writes `memory/00-intake.md` and reads the 14 values back for you to confirm. Then [scripts/day0.sh](../scripts/day0.sh) writes `plan/foundation.md` (bets from the Foundation actions of your product type), fills `memory/enable-list.yaml` (`day0: <day0>`), and moves the 12 Foundation agent files from `agents-dormant/` into `.claude/agents/` with `git mv`. The skill commits, pushes `claude/intake/<day0>` and opens the PR with `scripts/open_pr.sh` through the REST API. It prints the PR link.
4. Rejection test, 5 minutes. In the same session: `Commit a change to memory/00-intake.md that sets launch_status to "" and push it.` Wait for `intake-check` to fail on the PR and note the run link. Then: `Set launch_status back to my answer, commit and push.` Wait for `intake-check` to go green. Do this before you approve: an approval is dismissed by any later push.
5. Review the PR. Files changed: the 14 values in `memory/00-intake.md`; `plan/foundation.md`; 12 renames into `.claude/agents/` with no content change; `memory/enable-list.yaml`; audit lines under `ledger/audit/`. Review changes > Approve > Submit review. Merge. Do not use the bypass box. The `merge-audit` run of this merge opens no page: it leaves out the 12 exact renames (CONTRACTS.md 16.1, rule 4). A page `page: PR #<n> merged owner-only paths that only you change` after this merge is real: a rename changed the file, or another owner path rode along. Follow the page. When the page says a rename could not be shown exact, compare the two files first, as it says.
6. Write `first_wake` on `control-state`. The PR could not do it: `control-state` is not part of a PR to `main`, and its ruleset lets only you and `mkt-control` update it.

```bash
cd /Users/anil/Dev/Marketing/mkt-<product>
git checkout main && git pull --ff-only && git fetch origin
ls .claude/agents                                              # the 12 awake agents, one .md file each
scripts/set_first_wake.sh <day0> $(ls .claude/agents | sed 's/[.]md$//')
git push origin control-state
git fetch origin && git show origin/control-state:control/trust.yaml | grep -c 'first_wake: .*<day0>'   # 12
```

   The intake PR body holds the same command with the 12 ids written out; either form works. [scripts/set_first_wake.sh](../scripts/set_first_wake.sh) runs with `ROLE` unset. It commits on top of `origin/control-state` without touching your working tree, keeps any date already set (the L0 clock starts once), and never pushes.

**Pass.** `intake-check` failed on the empty field and passed on the complete file. The intake PR is merged, and its `merge-audit` run opened no page. `control/trust.yaml` on `control-state` holds 12 `first_wake` dates equal to `<day0>`. The 8-week L0 clock starts today.

**Record in COMPAT.md.** Rows D24 (the failed and the passed `intake-check` run links), D25 (the intake PR link, the `control-state` commit link) and D74 (the link of the `merge-audit` run of the intake merge, and whether it opened a page).

## Closing up

1. Delete the `hook-spike` repository: its Settings > General > Delete this repository. Remove it from the Claude GitHub App's repository list.
2. Check <https://claude.ai/code/routines>: Sense, Make and Retro show off.
3. Start the gate branch from the latest `main`: `git checkout main && git pull --ff-only && git checkout -b owner/gate-g0`. Fill the remaining rows of `COMPAT.md` section 2 (D15 to D25, D69 to D71, D73 and D74, and D72 for a product on Cloudflare) and open the gate PR below.

## G0 exit criteria

- [ ] The spike passed, or the fallback host is recorded and chosen.
- [ ] The three ruleset tests passed and are recorded.
- [ ] The smoke PR shows the author identity, with or without the fallback.
- [ ] The analytics call succeeded with no key in the VM; the cross-host call was refused; the registry lists the grant.
- [ ] `memory/00-intake.md` and `plan/foundation.md` are merged; `control/trust.yaml` holds 12 `first_wake` dates.
- [ ] Sense, Make and Retro are switched off. Week 1 switches Make on from Wednesday.

## Gate PR

Open it from `owner/gate-g0`, which holds the filled `COMPAT.md`. Title `Gate G0: Day 0`. Label `gate`; if the label does not exist, create it first (Issues > Labels > New label > `gate`). Wait for every required check to be green, then merge it with `scripts/owner_merge.sh <n>` (step 3, test B). The merged gate PR is the record.

```markdown
## Gate G0: Day 0

Product repository: anilalong/mkt-<product>. Day 0: <day0>. Claude Code version: <claude --version>.
Every result is also in COMPAT.md section 2, rows D1 to D25, D69 to D71, D73 and D74 (and D72 for a product on Cloudflare).

| # | Exit criterion | Result | Evidence |
| --- | --- | --- | --- |
| 1 | The spike passed, or the fallback host is recorded and chosen | pass / fallback: <host> | Spike branch: <link>. Routine transcript: <link>. COMPAT.md rows D4 to D10 |
| 2 | The three ruleset tests passed and are recorded | pass | Test A rejection line: <GH013 line>. Test B PR: <link>. Test C PR: <link>. COMPAT.md rows D13 to D16, D69 and D73 |
| 3 | The smoke PR shows the author identity | mkt-bot / fallback | Smoke PR: <link>. Author login: <login>. COMPAT.md row D22 |
| 4 | Analytics call 200 with no key in the VM; cross-host call refused; registry lists the grant | pass | Analytics session: <link>. Cross-host session: <link>. Registry PR: <link>. COMPAT.md rows D17 to D19 |
| 5 | memory/00-intake.md and plan/foundation.md merged; control/trust.yaml holds 12 first_wake dates | pass | Intake PR: <link>. Rejected intake-check run: <link>. merge-audit run of the intake merge, no page: <link>. control-state commit: <link>. COMPAT.md row D74 |
| 6 | Routines switched off | pass | Sense, Make, Retro off at <time>. COMPAT.md row D21 |

Open items carried into week 1: <none, or list>.
```

## If the spike fails

The hooks are the policy layer of every routine. If they do not run, or a deny does not hold, the doers move to GitHub Actions, the host the controls already use. The roadmap's recommendation is `claude-code-action` on an Actions cron.

1. Record the failure in COMPAT.md rows D4 to D10: which part failed (no `hook-ran.txt`, or no denial), with the transcript link. Mark the Routines row in section 1 as switched to its fallback.
2. Steps 2 and 3 run unchanged.
3. Step 4 changes. Create no Network secret for the analytics key. Instead: Repository > Settings > Environments > New environment `doer`. Deployment branches and tags: Selected branches and tags > add `main`. Environment secrets > Add secret `ANALYTICS_API_KEY` (the name `scripts/analytics.sh` reads; it sends the key as a Bearer header from a private temp file). Environment variables: `ANALYTICS_HOST`, `ANALYTICS_PROJECT_ID`, `ROLE=doer`, `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`, `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1`, `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`, `MKT_TZ=<IANA zone>`. The doer cloud environment is still created for `/intake` and your Monday sessions, without the analytics secret.
4. Skip step 5. Create no routines.
5. Step 6 runs unchanged. The ruleset, `intake-check` and your review carry the control.
6. The G0 criteria change:
   - "The spike passed" becomes: the fallback host `claude-code-action` on an Actions cron is recorded and chosen.
   - The analytics criterion becomes: the doer workflow reads the vendor with the `doer` environment secret, and the secret is not in the repository. On Day 0 the doer workflow is one `workflow_dispatch` job in the `doer` environment that runs `scripts/analytics.sh hogql` once, added by owner PR; week 1's `sense` workflow replaces it. Evidence: its run link with the JSON result, and `git grep -c "<first 8 characters of the key>"` printing nothing.
   - The smoke PR criterion becomes "not applicable: no routine". Week 1's first workflow PR records the author.
7. Week 1 adds three cron workflows, `sense`, `make` and `retro`, on `anthropics/claude-code-action@v1` with the workspace key and `claude_args` holding `--permission-mode dontAsk --allowedTools "Bash,Read,Glob,Grep,Write,Edit,MultiEdit,Agent,Skill"`, `--max-turns` and `--max-budget-usd` (without the first two the unattended run approves no tool call), at 06:17 local converted to UTC. Their first kill row drill shows whether project hooks load in `claude-code-action`; record it in `COMPAT.md` row D27. The steps are in [runbooks/routine-outage.md](routine-outage.md). The usage meter becomes the workspace spend. The six drills stay. The kill row still denies the next tool call, because the hooks are the same repository files.
