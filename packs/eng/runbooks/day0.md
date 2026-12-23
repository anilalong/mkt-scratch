# Engineering Day 0

The steps that start the engineering department on `airalong/unplugpdf`: your steps O1 to O12 and Claude's steps C1 to C10 (build plan sections 6.8, 8.1 and 8.3; engineering draft section 8). Do them in the order of the table in section 3. Record each result in `eng/COMPAT.md` section 2, with a link or a quoted output line and the date.

Claude works in a local session on your Mac. Claude never pushes to `main`, never changes settings, never deploys and never acts as the machine account. Claude pushes a branch or opens a pull request only when you say so in that session.

> **CAUTION:** After step O6, every claude.ai/code cloud session on `airalong/unplugpdf` follows the agent rules and acts as the machine account. Do your own code work in local sessions. Do step O5a first: the project's Bash sandbox applies to every session in the clone, yours too, until your `.claude/settings.local.json` turns it off.

## 1. Your steps

| # | Step | Pass condition | Minutes | Row |
| --- | --- | --- | --- | --- |
| O1 | In `airalong` > Settings > Billing and plans, fix the Actions payment. Set a spending limit of US$60 a month and an alert at 75% (example values, decision Y2). | A new `ci` run on `main` runs longer than 7 seconds and ends green. | 15 | ED1 |
| O2 | Move `airalong` to GitHub Team (decision Y1). | `gh api repos/airalong/unplugpdf/rulesets` answers 200, not 403. | 10 | ED2 |
| O3 | Invite `anilalong-mkt-bot` to `airalong/unplugpdf` with the Write role (decision Y3). Sign in as the bot, accept, sign out. | `gh api repos/airalong/unplugpdf/collaborators/anilalong-mkt-bot/permission` shows `write`. | 10 | ED3 |
| O4 | Add `unplugpdf` to the Claude GitHub App's repositories on `airalong`. | claude.ai/code lists the repository for a new session. | 5 | ED4 |
| O5 | Agree a quiet window with the business-plan session. Merge or park the `claude/biz-*` work first (decision Y23). | No open branch changes the files of the first request. | 15 | ED5 |
| — | With Claude in a local session, merge three owner pull requests (build plan step 28): the `events.ts` split (section 2.1), the `e2e:live` script (section 2.2), and the deploy build in `ci.yml` with its script `scripts/deploy-from-ci.sh`, copied from `eng/runbooks/deploy-from-ci.sh` (`eng/runbooks/deploy.md` section 1). Add the deny rule to your user settings and make the deploy-only token (the same section). | Each pull request merged with `ci` green. | 60 | ED6 |
| O5a | On each Mac where you or your local Claude sessions work on the code, make the file `.claude/settings.local.json` in the clone with the text `{"sandbox": {"enabled": false}}`. Check that `git check-ignore .claude/settings.local.json` names an ignore rule (your Mac's global git ignore has one). The file overrides the project's Bash sandbox for your sessions only; cloud sessions never see it. | In a local session, `curl -sI https://example.com` answers (not verified until you try it). | 5 | ED7 |
| O6 | Merge the install pull request that Claude prepares (C6). | The diff holds only the pack's paths and the generated agent files; `ci` green. | 20 | ED7 |
| O7 | Make the branch `control-state` (section 2.3) and the four rulesets and the environment `eng-control` (section 2.4). | The branch holds `control/kill.yaml` with `rows: []`; drills A, B, C and H pass. | 30 | ED8 |
| O8 | Run drills C9 (A) to (I) with Claude: `eng/runbooks/drills.md`. | Rows EC1 to EC9 hold results. | 50 | EC1-EC9 |
| O9 | Make the two cloud environments: `eng/runbooks/environments.md`. | The probe (C8) passes in each. | 20 | ED10, ED11 |
| O10 | Make the labels (section 2.5). | All ten labels exist. | 10 | ED9 |
| O11 | Make the Actions variables `ENG_OWNER_LOGIN=anilalong` and `ENG_BOT_LOGIN=anilalong-mkt-bot` (Settings > Secrets and variables > Actions > Variables). Make the four routines and their fire tokens: `eng/runbooks/routines.md`. | Owner Desk shows four routines with "token stored". | 30 | ED12 |
| O12 | (E2) Make the engineering Console workspace and key, with a monthly limit (example value US$40, decision Y28). Store the key in the environment `eng-control` as `ANTHROPIC_API_KEY`. Never on GitHub Free. Add `eng/review` to the required checks of the `main` ruleset, from GitHub Actions. Then run drill J (`eng/runbooks/drills.md`). | The first `eng/review` status appears on a test pull request; drill J passes. | 40 | ED15, EC10 |

## 2. Details of your steps

### 2.1 The `events.ts` split (decision Y21)

`apps/web/api/index.ts` imports `parseEvent` and `toDataPoint` from `apps/web/src/lib/events.ts`, and the analytics Worker is owner-only. By your own pull request, move both functions to `apps/web/src/lib/event-parser.ts`, and change the import in `apps/web/api/index.ts`. `eng/policy/paths.json` makes `apps/web/src/lib/event-parser*.ts` owner-only. The event table (`EVENTS`, the value lists) stays in `events.ts`, which is gated: an agent may change it in a T3 pull request with `api-deploy-first`, and you add `owner-ok`. If you choose another file name, change `eng/policy/paths.json` in the template in the same week.

### 2.2 The `e2e:live` script

By your own pull request, add a script `e2e:live` to `package.json` that runs the live specs against the live site with Chromium, for example `"e2e:live": "E2E_BASE_URL=https://unplugpdf.com playwright test --project=chromium e2e/live/"`. Put the live specs under `e2e/live/` (an owner path): at least the domain checks of `e2e/domain.spec.ts`, one page per language, and one API check that sends `X-UPF-Dry-Run: 1` and expects 204. The Bash rule allows `pnpm e2e:live` only in the verify environment.

### 2.3 The branch `control-state`

In your clone, outside any Claude session:

```bash
git switch --orphan control-state
mkdir -p control
printf 'rows: []\n' > control/kill.yaml
git add control/kill.yaml
git commit -m "control-state: empty kill switch"
git push origin control-state
git switch main
```

`git switch --orphan` empties the working tree of tracked files; `git switch main` brings them back. Pass: on github.com the branch `control-state` holds only `control/kill.yaml`.

### 2.4 The rulesets and the environment (decision Y1 needs Team)

Settings > Rules > Rulesets > New:

1. `main` (branch ruleset, target the default branch): require a pull request with 1 approval and code owner review; dismiss stale approvals on push; require status checks `ci`, `privacy-guard` and `eng-paths`, each from GitHub Actions (in E2 add `eng/review`, also from GitHub Actions, integration 15368: a required status with any source passes on a status that the machine account posts itself); block force pushes and deletions. Bypass: Repository admin, for pull requests only.
2. `control-state` (branch ruleset, target `control-state`): restrict updates and deletions; block force pushes. Bypass: Repository admin, always (from E6 also the engineering control App).
3. `owner-paths` (push ruleset): "Restrict file paths" with the owner patterns that `python3 eng/core/lib/pack.py ruleset-patterns` prints, one per line (113 patterns; GitHub allows 200). Paste that output, not the lines of `eng/policy/paths.json`: GitHub reads these patterns as fnmatch, where `[lang]` is a character class, so the command writes `[[]lang]` for the literal folder `[lang]` (the privacy, terms, refunds, how-it-works and Pro pages). A path that matches no pattern is owner in `eng/policy/paths.json`, but the ruleset does not cover it: only `eng-paths` stops it. Bypass: Repository admin, always.
4. `agent-branches` (branch ruleset): target all branches, exclude `main`, `control-state` and `eng/**/*`; restrict creations, updates and deletions. Bypass: Repository admin, always. Type `eng/**/*`, not `eng/**`: GitHub reads a branch pattern as fnmatch with the path flag, and `eng/**` does not match a deep name such as `eng/make/<date>/<id>`, so the machine account could not push its Make branches. Your own branches use another prefix, for example `owner/`.

Settings > Environments > New environment `eng-control`: deployment branches `main` only. It stays empty until O12 (E2) and E6.

Merge method: Settings > General > allow squash merge only (decision Y14).

### 2.5 The labels

Settings > Labels (or `gh label create` in your own terminal): `eng-request`, `eng-plan`, `T2`, `T3`, `api-deploy-first`, `cross-browser`, `page`, `stale`, `owner-ok`, `eng-overturned`. Only you add `owner-ok` and `eng-overturned`; a session can set only `T2`, `T3`, `eng-plan` and `api-deploy-first` (`eng/pack.json`, `labels.doer`).

## 3. Claude's steps

| # | Step | Pass condition | Row |
| --- | --- | --- | --- |
| C1 | `pack.json` support in the template core (`mkt-template`, `docs/CONTRACTS.md` section 26). | The template suite passes unchanged. | — |
| C2 | The pack `packs/eng/`: the spec of 5 agents and their agent files, the `/eng` and `/card` skills, `eng/CLAUDE.md`, `eng/RULES.md`, the path classes, the setup script, the deploy script, these runbooks, `eng/COMPAT.md` and the tests. | The pack tests and the template suite pass. | — |
| C3 | `scripts/privacy-guard.mjs`, its workflow and the first allowlists from `main`. You approve each line once. | Green on `main`. Red on probes: a `fetch` to another host, a `sendBeacon` in a new file, `fs` in front matter, an outside `<script src>`. | ED13 |
| C4 | `eng/core/checks/eng-paths.py`, its workflow, and `eng/policy/freeze.json`. | Red on probes: a change to `apps/web/api/index.ts`, a `pay.*` key in `en.json`, a lower Lighthouse score, a stale `owner-ok`. Green on a page copy change. | ED13 |
| C5 | `merge-audit` for the code repository (`eng-merge-audit`). | A dry run on pull request #34 prints no page. | ED13 |
| C6 | The install pull request (section 4). | The diff changes nothing outside the pack's install map and the generated files. | ED7 |
| C7 | The setup script and the environment values (`eng/runbooks/environments.md`, `cloud-setup.sh`). | C8 passes. | ED10 |
| C8 | A probe session in each environment (`eng/runbooks/environments.md`, "The probe session"). | Node 24, pnpm 12.9.1; `pnpm install`, `pnpm test`, one browser spec and `pnpm lhci` green; times and the meter change recorded. | ED10, ED11 |
| C9 | The drills with you: `eng/runbooks/drills.md`. | Rows EC1 to EC9. | EC1-EC9 |
| C10 | A smoke run of `eng-make` with a no-op brief (section 5). | A pull request by the machine account from `eng/make/<date>/<brief id>`, with a valid card. You close it. | ED16 |

## 4. The install pull request (C6)

In a clean clone of `airalong/unplugpdf` on `main` (never in a working copy that another session uses), with `ROLE` unset and no Claude session running the commands:

```bash
bash ../mkt-template/scripts/template_sync.sh --pack eng --template ../mkt-template --dry-run
bash ../mkt-template/scripts/template_sync.sh --pack eng --template ../mkt-template
bash eng/core/gen_agents.sh
bash eng/core/gen_agents.sh --check
git add .claude/agents eng/policy/scopes.yaml
git commit -m "Engineering agents: generated from eng/design/spec.json"
```

The sync writes one commit on the branch `template-sync/eng-<date>`: `.claude/hooks/`, `.claude/settings.json` (the hooks, the Bash sandbox, the one deny rule `mcp__*` and `disableClaudeAiConnectors: true`; no `env` block), `.claude/skills/eng/` and `.claude/skills/card/`, `eng/` and the pack's files at the root (`.github/` with the workflows and `CODEOWNERS`, and `scripts/privacy-guard.mjs`). It never writes `CLAUDE.md`, `ci.yml`, `package.json` files, the lockfile, `apps/`, `packages/` or `e2e/`. The generator then writes the five agent files and `eng/policy/scopes.yaml`. Push the branch and open the pull request yourself, read the diff, and merge it with Merge in Owner Desk, or with the template's `scripts/owner_merge.sh <n> --repo airalong/unplugpdf` (step O6). Before the install merges, the code repository holds no pack file, so `owner_merge.sh` refuses a `claude/` head of yours until you name the prefix: add `--agent-prefix eng/`.

## 5. The smoke run (C10)

1. By your own pull request, add the brief `eng/briefs/E-<year>w<week>-01.md` (format: `eng/RULES.md` section 4): owner `frontend_engineer`, tier T2, `bottleneck_link` "owner" (no request issue), deliverable "No code change. Write the card only.", `definition_of_done` "1. The card is valid.", deploy class none. Check it with `bash eng/core/card.sh brief-check eng/briefs/E-<year>w<week>-01.md` in your terminal. Merge it.
2. Fire `eng-make` with the payload `brief_id=E-<year>w<week>-01` (Owner Desk, or the routine's Run now with the payload).
3. Pass: a pull request by `anilalong-mkt-bot` from `eng/make/<date>/E-<year>w<week>-01`, labelled `T2`, whose body is a valid card with `deploy: none`; the branch carries audit lines. Close the pull request without merging. Record the session link and the meter change in row ED16.

## 6. After Day 0

- E1: one request that you write; the first change goes through `/eng make`, your merge, `eng/runbooks/deploy.md` and the live check; then the rollback drill (`eng/runbooks/rollback.md`).
- E2: the Code Reviewer (O12, the workflow `eng-review`, `eng/review` as a required check).
- E3: `eng-plan` switched on, the Tuesday-to-Thursday schedule for `eng-make`, and two briefs per make run (change `--max 1` to `--max 2` in `.claude/skills/eng/SKILL.md` by a template pull request).
