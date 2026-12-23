# Contracts

Every component of the template agrees on the formats in this file. When code and this file disagree, this file wins until a PR changes it. Sources: `docs/roadmap.md` (the platform roadmap) and `design/spec.json` (the department design, exported from the department page).

Names. `mkt-bot` is this file's name for the role of the machine account, and `mkt-control` for the role of the control GitHub App (its bot login `mkt-control[bot]`). Both names are taken on GitHub by other accounts: use the real login and App name recorded in `COMPAT.md` row D2 (for this template's owner the machine account `anilalong-mkt-bot` and the App `mkt-control-anilalong`, bot login `mkt-control-anilalong[bot]`). No script or workflow carries either name: the jobs read the real logins from `MKT_BOT_LOGIN` and `MKT_CONTROL_BOT_LOGIN` (section 16.2).

Packs. The core (hooks, `scripts/lib/`, the card, lock and pull request scripts, the checks) reads its department values from a pack file. The values in this file are the marketing pack's (`pack.json` at the root). Section 26 describes packs and the engineering pack.

## 1. Roles and environment

| Variable | Values | Set by |
| --- | --- | --- |
| `ROLE` | `doer` (doer cloud environment: routines and your own sessions), `control` (GitHub Actions control workflows) | The cloud environment or the workflow |
| `CLAUDE_CODE_DISABLE_AUTO_MEMORY` | `1` | Every environment |
| `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH` | `1` | Every environment |
| `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS` | `1`: Claude waits for each subagent, and Bash has no background runs | `.claude/settings.json` (`env`), and the doer cloud environment, because the docs do not say that a committed `env` reaches a routine. Unverified in a routine until a Make run shows an Agent result that holds the subagent's answer (COMPAT.md item 233). The skills and the `Stop` hook also handle a subagent that runs in the background. |
| `MKT_MODE` | `talk` in the cloud environment `talk` of the talk routines; unset everywhere else. It is the pack's `mode_variable`: a talk session writes directives and nothing else, and no other session writes a directive (section 27.4) | The `talk` cloud environment |
| `MKT_TZ` | An IANA time zone such as `Europe/Berlin`; unset or empty means UTC | The doer cloud environment (and the `doer` Actions environment on the fallback host), set on Day 0 to the routines' time zone |

Run dates follow `MKT_TZ` (`scripts/lib/runclock.py`): `scripts/card.sh today` and `due`, branch names, card ids, the Thursday refresh and Friday retro, the plan week and the Day 0 date. Audit file dates (`ledger/audit/<YYYY-MM-DD>/`), audit timestamps and the `inputs/untrusted/<YYYY-MM-DD>/` folders stay UTC. An unknown zone name stops the script with exit 2. The `enable-list` check runs in UTC and accepts a `day0` up to one day after its check date.

Effective role, computed by the hooks:

1. `ROLE=doer` or `ROLE=control`: that role.
2. `ROLE` unset or any other value, and `CLAUDE_CODE_REMOTE` or `GITHUB_ACTIONS` is set: `doer` (fail closed; an unattended run without a role gets the strictest policy).
3. Otherwise `owner-local`: your own machine. The hooks allow everything and write nothing, so you can develop the template with Claude Code. (Test overrides below can force a role for unit tests.)

Test overrides are honoured only when `MKT_HOOK_TEST=1` and neither `CLAUDE_CODE_REMOTE` nor `GITHUB_ACTIONS` is set:

| Variable | Meaning |
| --- | --- |
| `MKT_KILL_FILE` | Local path read instead of `control/kill.yaml` on `control-state` |
| `MKT_STATE_DIR` | Directory for session counters and the kill cache (otherwise `mkt-hooks` in the repository's git common dir, or `$TMPDIR/mkt-hooks` outside a git repository; COMPAT.md item 221) |
| `MKT_AUDIT_DIR` | Directory for audit lines |
| `MKT_NOW` | Epoch seconds used as the current time |
| `MKT_REPO_SLUG` | `owner/repo` used instead of the git remote |

### 1.1 Build sessions and the build preflight

A build session develops the template or Owner Desk with Claude Code: one package of step zero or of the releases R2 to R9 (`docs/roadmap.md`, "After Phase 5: releases R2 to R9, the autonomous workforce"), as one owner pull request. Its role is `owner-local`, so the hooks allow everything and these rules stand in their place. The owner fixed them on 2026-12-21. A build session checks them before its first edit and stops with an alert when one is not met.

| Rule | What holds | Checked by |
| --- | --- | --- |
| E1, E2 | The build runs in the existing repositories, and the template keeps its name until gate R2 has passed. A new repository is made only for a new product, from the template | The session gives the alert and asks the owner |
| E3 | A build session runs on the owner's machine: `ROLE`, `CLAUDE_CODE_REMOTE` and `GITHUB_ACTIONS` are not set. A routine or a skill of the department runs in the cloud, never on the owner's machine | `scripts/build_preflight.sh`, and step 1 of `/make` and `/plan`. Behind them: the hooks deny a doer's write to an owner path, `scripts/gen_agents.sh` and `scripts/new_lane.sh` refuse to write (exit 2), and `protected-paths` fails a `claude/` pull request that touches an owner path |
| E4 | One repository for each session: the session folder is the root of one repository, and its `origin` is the repository of the package | `scripts/build_preflight.sh` |
| E5 | One new branch for each package, `owner/aw-<number>-<topic>` (package 2.1: `owner/aw-2-1-<topic>`), from the newest `main`, as a pull request to `main` that the owner merges. Never `main` and never a `claude/` branch | `scripts/build_preflight.sh` |
| E6 | The model tier of the design session at high effort, and higher effort for the packages 3.1, 3.5 and 3.6. The session names its model, its effort and the package number in its first message | The owner reads the line. No code on the owner's machine can check it |
| E7 | No parallel multi-agent run for a package of step zero, R2 or R3. From R4 it is allowed for packages that share no files, when the owner asks for it | The session declines the run and gives the alert |
| E8 | A fresh session for each release or for a few packages, started from the design | The owner starts it |

**An alert** is one line in the session, and the session changes nothing after it:

```
BUILD ALERT <rule>: <what is wrong>. Fix: <one step>.
```

**The preflight.** `scripts/build_preflight.sh <package>` takes one package number (`0.6`, `2.1`, `3.10`; the first digit is 0 for step zero or the release, 2 to 9) and checks E3, E4 and E5 in the folder it is called from. It prints one alert line for each rule that fails, E3 first, and exits 2. When the three rules hold it prints one line that starts with `build preflight:` and exits 0. A call it cannot read (no package, an unknown number) prints its usage and exits 2 with no alert line. It writes nothing. It is an owner tool: it is not on the session script list of section 10.

- E3 fails when one of the three variables is in the environment, with any value.
- E4 fails when the folder is not a git repository, is not the root of its repository, or holds another repository in a folder at most 3 levels down (a folder with a `.git` folder; a worktree or a submodule has a `.git` file and belongs to the repository). It then compares the name of the `origin` remote with the repository of the package:

  | Package | Repository |
  | --- | --- |
  | 2.7, 2.8, 2.9, 3.10, 4.8, 5.6, 7.2, 8.7, 9.7 | `owner-desk` |
  | 2.10, 2.11, 3.11, 3.12, 5.1, 6.4, 7.3: template sync, switch on, gates | The product repository: any repository but `mkt-template` and `owner-desk` |
  | 0.4, 3.1: spikes | A scratch repository: any repository but `mkt-template` and `owner-desk` |
  | 0.6 | `mkt-template` or `owner-desk` |
  | Every other package | `mkt-template` |

- E5 fails when no branch is checked out, when the branch is `main`, when it starts with `claude/`, when it is not `owner/aw-<release>-<number>-<topic>` for this package (topic: lowercase letters, digits and hyphens), or when it does not hold the newest `main`. The newest `main` is the commit that `git ls-remote origin refs/heads/main` names. When `origin` does not answer, the tool compares with the local `origin/main` and prints a line that starts with `note:`.

**The skills.** `scripts/card.sh today` prints `role=`. Step 1 of `/make` and of `/plan` stops on `role=owner-local` with the alert of E3, and the session does nothing else: no lock, no branch, no card and no pull request.

**Project settings.** The `Edit` deny rules of `.claude/settings.json` hold in every session that loads the project settings, a local one too, and a deny rule cannot be lifted from inside a session. A build session is therefore started with `claude --setting-sources user,local`. The preflight cannot see which settings a session loaded, so it prints this as a reminder when the three rules hold.

## 2. Agents

- Ids, names, levels, pods and managers come from `design/spec.json` `agents[]`: 43 agents in 9 pods. The pods form departments, each with its own head, cap and phases (section 27.1).
- Controls are the agents with `level == "Control"`: `budget_controller`, `compliance_policy_reviewer`, `claims_fact_checker`, `measurement_integrity_auditor`, `agent_evaluator`.
- The 12 Foundation agents are `rollout[<product type>].phases[0].agents` (for B2B SaaS the first phase is named "ICP and message").
- Dormant agent file: `agents-dormant/<id>.md`. Awake agent file: `.claude/agents/<id>.md`. Waking is a `git mv` in a plan PR (Day 0 PR for the Foundation 12). `.claude/agents/` is empty in the template.
- Frontmatter of every agent file:

```yaml
---
name: <id>
description: <one line: mission + when to use>
tools: Read, Grep, Glob, Write, Edit        # doers; controls: Read, Grep, Glob
model: sonnet                               # from design/agent-models.json; weeks 0-4: sonnet everywhere
maxTurns: <CMO 40, Head 30, Specialist 25, Junior 15, Control 30>
---
```

A comment line in the frontmatter, `# target_model: <opus|sonnet|haiku>`, records the design-level model that the week-4 decision PR may switch to (CMO and `agent_evaluator`: opus; heads, specialists, controls: sonnet; juniors: haiku). The `model:` line comes from `design/agent-models.json` (agent id to `sonnet`, `opus` or `haiku`; an id it does not list gets `sonnet`). The template ships all 42 at `sonnet`. The week-4 decision PR edits that file and runs `scripts/export_agents.sh`, so `scripts/export_agents.sh --check` stays clean. From Phase 3, `scripts/gen_agents.sh` writes the same agent files and `policy/scopes.yaml` (section 19); run it instead, and both checks stay clean.

- The body is the department page's system prompt text for that agent (the `specText` format: ROLE, DEPARTMENT, REPORTS TO, MANAGES, MISSION, RESPONSIBILITIES, OBJECTIVES, KPIs, INPUTS, OUTPUTS, TOOLS AND SCOPES, AUTONOMY, ACTIONS THAT NEED HUMAN APPROVAL, CADENCE, HOW THE TOP 1% DO THIS ROLE, DEPARTMENT RULES, STANDARD BRIEF, STANDARD RESULT CARD), followed by a section `HOW YOU WORK IN THIS REPOSITORY` (paths you may write, memory you read first, card rules, untrusted-text rule).

## 3. Paths

Paths a `claude/` branch may change (the `PreToolUse` Write/Edit rule and the `protected-paths` check both use this list, from `scripts/lib/paths.py`). The last column says whether a doer session may Write or Edit the path itself:

| Path | Who writes it | Branches where the `protected-paths` check allows it | Write/Edit by a doer session |
| --- | --- | --- | --- |
| `drafts/**` | doers | any `claude/` branch | yes |
| `briefs/**` | chief_of_staff, `/plan`, `scripts/card.sh close-briefs` | any `claude/` branch | yes |
| `cards/<card_id>.md` | every doer | any `claude/` branch | yes |
| `cards/<card_id>.failed` | the `Stop` hook only | any `claude/` branch | no (script-only) |
| `actions/**` | doers preparing a T2 or T3 action | any `claude/` branch | yes |
| `inputs/untrusted/**` | `scripts/fetch_untrusted.sh` only | any `claude/` branch | no (script-only) |
| `ledger/audit/**` | the `PreToolUse`, `PostToolUse` and `PostToolUseFailure` hooks only | any `claude/` branch | no (script-only) |
| `memory/proposals/**` | any doer (non-owner proposals) | any `claude/` branch | yes |
| `reports/wbr-<YYYY-MM-DD>.md`, `reports/mbr-<YYYY-MM>.md` (section 27.2) | chief_of_staff in the Review routine, from the skeleton of `scripts/card.sh report-new` | `claude/review/<date>/<name>` branches only, in a PR labelled `report`, as a new file | yes |
| `asks/<ask_id>.md` (section 29.3) | the head of a department | any `claude/` branch but a rerun branch, as a new file that validates | yes |
| `directives/<YYYY-MM-DD>-<n>.md` (section 27.4) | the head of a department in a talk session, in your words | `claude/<talk routine>/<date>/<n>` only, in a PR labelled `directive` that changes nothing else, as a new file that validates | only in a talk session (mode `talk`), which writes nothing else |
| `memory/NN-*.md` (one doer-owned section) | the section owner | `claude/` branch, PR labelled `memory` that changes nothing but exactly one section file (at most 200 changed lines, provenance block present) and one result card by the section owner, whose `agent` equals the provenance agent | yes |
| `plan/**`, `memory/enable-list.yaml` | the CMO in `/plan`; `scripts/day0.sh` in `/intake`; `scripts/wake.sh` | `claude/plan/**` and `claude/intake/**` branches only | yes |
| `memory/00-intake.md` | `/intake` in your Day 0 session | `claude/intake/**` branches only | yes |
| A rename `agents-dormant/<id>.md` to `.claude/agents/<id>.md` or back, content unchanged | `scripts/wake.sh` and `scripts/day0.sh` (a wake or a pause) | `claude/plan/**` and `claude/intake/**` branches only | no (a `git mv` inside the scripts) |

Everything else is owner-only: `.claude/**` (except the renames above), `.github/**`, `scripts/**`, `tests/**`, `docs/**`, `CLAUDE.md`, `pack.json`, `packs/**`, `design/**`, `policy/**`, `runbooks/**`, `guardrails.yaml`, `CODEOWNERS`, `COMPAT.md`, `README.md`, `memory/INDEX.md`, `memory/OWNERS`, `ledger/usage.md`, `ledger/drills.md`, `agents-dormant/**` (except the renames above), `control-state-layout/**`.

**Agent instruction files (review 2, finding R2-M2, 2026-10-31).** `**/CLAUDE.md`, `**/CLAUDE.local.md`, `**/.claude/**`, `**/.claude` and `**/.mcp.json` are owner-only in every folder, also under `drafts/`, `actions/`, `memory/proposals/` and the other folders of the table above. Claude Code loads the `CLAUDE.md` of a subfolder when it reads files there, so a merged `drafts/CLAUDE.md` would instruct every later session. `paths.classify` tests these names first, before the folders of the table. The match ignores the letter case and also tests the compatibility form of the path (NFKC): a Mac or a Windows checkout reads `drafts/claude.md` as `drafts/CLAUDE.md`, and a fullwidth letter folds to a plain one (`paths.is_agent_instruction_file`, `paths.AGENT_INSTRUCTION_PATTERNS`). `**` is any number of folders, none included, so the root files match too; they were owner-only before. `**/.claude` is the entry itself: a file, a symbolic link or a submodule named `.claude` (review of the R2-M2 fix). A link `drafts/.claude` to a department folder would make `drafts/.claude/skills/...` read department files. `protected-paths` also fails a link (rule `file-type`), but Owner Desk cannot see file modes, so the name alone is owner. A pull request from a `claude/` branch that adds, changes, renames or removes such a file fails `protected-paths` (rule `owner-only`), and the hooks deny it at Write, Edit, `git add`, `git commit` and `git push`. `.claude/settings.json` also denies `Edit(/**/CLAUDE.md)`, `Edit(/**/CLAUDE.local.md)`, `Edit(/**/.claude/**)`, `Edit(/**/.claude)` and `Edit(/**/.mcp.json)`. These rules are a second layer for the usual letter case only; the hook is the wall for every case. Owner Desk has the same five patterns in its marketing owner list (`src/core/paths.ts`). The engineering pack has them too (`packs/eng/policy/paths.json`; `.claude` and `**/.claude` were added with the bare entry).

**Odd file names (rule `bad-path-name`).** A file name that is not a plain name is owner-only in every folder, and no pattern can allow it. The rule `bad-path-name` (`protected-paths` here, `eng-paths` in the code repository) fails a pull request from an agent branch that adds, changes, renames or removes a file whose path holds a control character (a line feed, a carriage return, a tab, an escape), U+2028 or U+2029, an invisible or direction-changing character (zero-width characters, the byte order mark, the bidi controls, the Hangul fillers U+3164, U+115F, U+1160 and U+FFA0, the variation selectors, the tag characters: category Cf and the whole Default_Ignorable_Code_Point list of Unicode 16.0.0, with the code points not assigned yet such as U+E0080, U+2065 and U+FFF0, which a browser draws as nothing; review 2, finding R2-L5), a blank other than a plain space (a no-break space, an ideographic space, the narrow no-break space in a macOS screenshot name, U+2000 to U+200A), a private-use character, a byte that is not UTF-8, a backslash, a look-alike of a slash (U+2044, U+2215, U+FF0F and the like), or a part that is empty, `.`, `..`, `.git` or `git~1` (the short name of `.git` on Windows, with any digits and in any letter case), ends in a dot or a space, or folds under NFKC to a slash, a backslash or a dot, or is over 255 characters, or a path over 500 characters (counted in UTF-16 units, as Owner Desk counts). A plain space inside a name, dots, dashes, accents, letters of any script (Arabic, Japanese, Hebrew) and an emoji of one character stay plain. `bad_path_name` in `scripts/lib/pack.py` decides. Owner Desk's `oddNameReason` (`src/core/paths.ts`) is the same rule, and `tests/fixtures/path_names.json` is the shared list of names with the verdict for each: the template test reads it, and the Desk test can read the same file (review N2, 2026-10-22). `paths.classify` returns `owner` for such a name in every pack, and `paths.is_doer_writable` refuses it. A pull request that is wholly yours is "not applicable", as for every rule. No other rule decides on a bad name: git prints it in quotes unless a command reads it with `-z`, a regular expression's `.` does not match a line feed, a trailing `$` matches before a final line feed, and how GitHub's own fnmatch (the push ruleset `owner-paths`) and a workflow loader read it is not verified (`eng/COMPAT.md` row EF9). A check prints a name with escapes (`\n`, `\u2028`, `\xa0`, `\xff`; `lib.pack.safe_text`; a no-break space and a private-use character too, so they cannot pass for a plain space), so it cannot add a log line, a workflow command or a summary row. Review of 2026-10-22, finding M1 of the Owner Desk review and its dependency.

`/make` stages `inputs/untrusted` in every output commit (`paths.OUTPUT_STAGE`: `drafts cards actions memory/proposals inputs/untrusted` for an item's pull request and the T0 commit; `paths.REPORT_STAGE`: `drafts cards inputs/untrusted` for Sense, Retro and smoke; `paths.REVIEW_STAGE`: `reports cards inputs/untrusted` for Review), so a fetched file and its `.flag` ride with the card that cites it. `tests/skills` keeps the skill's `git add` lines equal to these lists, and the injection drill (section 18) builds its pull requests from `OUTPUT_STAGE`.

A `claude/rerun/` branch is `claude/rerun/<YYYY-MM-DD>/<brief_id>` and changes only `drafts/rerun/<brief_id>/`, `cards/<brief_id>-r<n>.md` and `ledger/audit/**` (`protected-paths` rule `rerun-scope`, `paths.rerun_scope_errors`). A result card that names a brief on the base or the head has that brief's owner as its `agent` (rule `card-owner` in `protected-paths` and `control-check`; the base's owner when the brief is on both, so a pull request cannot reassign a brief to match its card).

The `PreToolUse` write rule lets a doer session Write or Edit the paths in the first column (classes `always`, `plan`, `intake`, `memory`, `report`, `ask` in `scripts/lib/paths.py`, and the class `directive` in a talk session alone, section 27.4) except the script-only ones (`paths.SCRIPT_ONLY` and `cards/*.failed`; `paths.is_script_only`), which `Edit(/inputs/untrusted/**)`, `Edit(/ledger/audit/**)` and `Edit(/cards/*.failed)` in `.claude/settings.json` also deny. Hooks and scripts write those files directly, not through a tool call, so the rule does not stop them; `classify` still puts them in `always`, so a `claude/` branch may carry them. Agent files are never written by a tool call: wakes and pauses are `git mv` inside `scripts/wake.sh` and `scripts/day0.sh`. A PR from a branch outside `claude/` is an owner PR: the check reports success, "not applicable".

Provenance block (required at the end of every memory section change):

```markdown
<!-- provenance
brief_id: B-2026w43-02
agent: head_pmm
sources: cards/B-2026w43-02.md, inputs/untrusted/2026-10-20/3f2a….txt
date: 2026-10-20
-->
```

### 3.1 Requests to engineering

A marketing agent whose work needs a code change on the product site writes `drafts/eng-requests/<brief_id>.md` (build plan E3; `plans/build/engineering.md` section 4.1). The request rides in its brief's normal Make pull request; your merge approves it. The owner app then opens it as an `eng-request` issue in the code repository, as you; engineering reads it as data, never as instruction. `/make` step 3c tells the owner subagent when to write one; step 3e validates it with `scripts/card.sh request-check` (`scripts/lib/eng_request.py`).

Front matter, flat `key: value` as in briefs, every key required and no other key:

| Key | Values | Example |
| --- | --- | --- |
| `request_id` | `R-<brief_id>` | `R-B-2026w45-02` |
| `from_brief` | the brief id; it is the file name | `B-2026w45-02` |
| `from_agent` | an agent id of the spec: the brief's owner | `seo_strategist` |
| `kind` | `tracking`, `page`, `seo`, `copy`, `speed`, `rtl`, `variant`, `fix` | `seo` |
| `pages` | `none`, or a comma list of site paths that start with `/` | `/ar/merge/, /en/merge/` |
| `languages` | `all`, or a comma list of language codes | `all` |
| `metric` | the metric line of the brief, one line of at most 300 characters | `baseline 4%, target 5%, MDE 1 point` |
| `needs_api_deploy` | `yes`, `no`, `unknown` | `no` |
| `deadline` | `YYYY-MM-DD`, a real date | `2026-11-14` |
| `copy_source` | `none`, or a path under `drafts/` (not a request) that exists at the head | `drafts/seo/merge-faq-ar-en.md` |

Sections, in this order, none empty (`none` is a valid body): `goal` (one sentence on the business result), `user_visible_change`, `acceptance` (numbered checks that a test can confirm: at least one line `1. ...`), `events` (names and values from the event table, or `none`), `copy` (the approved text per language, or "see copy_source"), `constraints`, `links` (it names `briefs/<brief_id>.md` and `cards/<brief_id>.md`). No other section. The whole file passes the PII scan and holds at most 20,000 characters.

`protected-paths` (section 11) allows the folder on a `claude/` branch only under these rules: the file is `drafts/eng-requests/<brief_id>.md` (`eng-request-path`); it rides in that brief's own Make pull request, from `claude/make/<date>/<brief_id>` (`eng-request-branch`); the pull request carries `T2` or `T3` (`eng-request-tier`), so a T0 card never carries a request; it validates at the head (`eng-request-invalid`, errors without the file's text); `from_agent` is the owner of the brief on the base or the head (`eng-request-agent`); and no agent pull request deletes or renames a request (`eng-request-delete`): a merged request is your approved record. Engineering's own guard (`eng-request-guard`, in the eng pack, decision Y30) watches the issues in the code repository.

## 4. Branches, idempotency and locks

| Branch | Purpose |
| --- | --- |
| `claude/<routine>/<YYYY-MM-DD>/lock` | The run lock. Created first, by `scripts/lock.sh` with git only: a lock commit (tree and parent of `origin/main`, first line `lock <branch>`, a line `run <nonce>`, dates in UTC) pushed with `git push --force-with-lease=refs/heads/<branch>:` to the push URL of `origin` (an empty lease: the branch must not exist; the server checks it atomically; the URL, not the remote name, so that no remote-tracking ref is written in the clone). A push rejected because the branch exists means another run holds the key. A cloud session's GitHub proxy refuses REST writes to git data (`POST git/commits`, `POST git/refs`), so the lock is never written through the REST API (COMPAT.md item 232). |
| `claude/make/<YYYY-MM-DD>/<brief_id>-lock` | The lock of a one-brief Make run (below): `scripts/lock.sh make <date> --brief <brief_id>`. One per brief and date, beside the item branches. |
| `claude/<routine>/<YYYY-MM-DD>/<brief_id>` | One item, one PR. The idempotency key. Its start point is `origin/main`, or the open `claude/make/<date>/foundation-briefs` branch while that PR waits (`scripts/card.sh due` prints it as `base=`). |
| `claude/<routine>/<YYYY-MM-DD>/<brief_id>-memory` | The owner's own memory section change from that item: its own T2 PR, labelled `memory`, from `origin/main`. |
| `claude/rerun/<YYYY-MM-DD>/<brief_id>` | One blind rerun of a failed brief (section 20), from `origin/main`. The idempotency key. No lock and no `-memory` branch. |
| `claude/t0/<YYYY-MM-DD>` | T0 outputs, no PR. |
| `claude/smoke/<YYYY-MM-DD>/run` | The Day 0 smoke run. |
| `claude/review/<YYYY-MM-DD>/report` | The weekly business review (section 27.2). |
| `claude/<talk routine>/<YYYY-MM-DD>/<n>` | One directive from a talk, `directives/<date>-<n>.md` (section 27.4). No lock. |
| `claude/plan/<YYYY-MM-DD>/plan` | The plan PR of the Plan routine (section 29.5). |
| `claude/plan/<YYYY-MM-DD>/owner` | The plan PR of your own `/plan` session. Before package 3.2 the branch was `claude/plan/<YYYY-MM-DD>`, which git cannot hold beside the routine's lock. |
| `claude/intake/<YYYY-MM-DD>` | The Day 0 intake PR. |

**The ruleset `agent-branches`** (review 2, finding R2-M1; build plan 6.6; [runbooks/day0.md](../runbooks/day0.md) step 3 action 3). On GitHub the machine account may create, update or delete only branches under `claude/`. The branch ruleset `agent-branches` targets all branches, excludes `main`, `control-state` and `claude/**/*`, and restricts creations, updates and deletions. Bypass: Repository admin (you) and the `mkt-control` App, both Always. The App writes `control/scorecard/<date>` (section 16.1, `scorecard.yml`) and, from Phase 4, merges into `live/<slug>` (section 23.8). Why it is needed: `protected-paths` and `control/check` read a pull request from a branch outside `claude/` as yours ("not applicable"), and the hook's Bash rule, which keeps `git push` on `claude/`, does not load in a cloud session with more than one repository ([claude-code-facts.md](claude-code-facts.md)). The pattern is `claude/**/*`, not `claude/**`: GitHub reads a branch pattern as fnmatch with the path flag, and `**` without a following slash may match one level only (Day 0 test C checks a deep name, COMPAT.md row D73). Your own branches use another prefix (`owner/`, `template-sync/`); a push to them is a bypass. With the fallback identity (COMPAT.md F10) a session pushes as you and bypasses the ruleset; then only the hook holds.

`<routine>` is one of `sense`, `make`, `plan`, `review`, `retro`, `smoke`, `rerun`, or a talk routine (`talk-office`, `talk-marketing`), which takes no lock and whose branch ends in a number. `rerun` is started by you, never by a schedule, and takes no lock: one lock per date would turn a second rerun on the same day into a duplicate. Its item branch is the key, and `scripts/card.sh rerun` refuses a key that already has a pull request. `scripts/lock.sh` accepts the six routines of the pack that take a lock only, and the heartbeat counts no rerun runs.

Deviation from the roadmap: the roadmap names the lock `claude/<routine>/<date>`. Git cannot hold a branch `claude/make/2026-10-20` and a branch `claude/make/2026-10-20/B-…` at the same time (a ref cannot be both a file and a directory), so the lock is a leaf named `lock` beside the item branches. For the same reason the smoke run's branch is `claude/smoke/<date>/run`, not `claude/smoke`: `claude/smoke` and the smoke lock `claude/smoke/<date>/lock` cannot both exist.

Lock rule (from the roadmap, week 3): if the lock exists, the run resumes only when no PR exists for any branch under `claude/<routine>/<date>/` and the lock's last commit is older than the stale age, 60 minutes; otherwise it exits with a card whose status is `duplicate`. The stale age is the pack's session budget plus 15 minutes (`scripts/lock.sh`): 60 minutes for marketing, 135 for the eng pack, whose sessions run up to 120 minutes. A resume pushes a child lock commit (first line `lock <branch> resume`) with a lease on the lock it read, so of two runs that find the same stale lock only one resumes. A push that git reports as done decides at once (a new branch on create: `acquired`; an update on resume: `resume`); else the branch on origin after the push decides: on create, another commit means the pull request rule, and no branch, after 3 tries, an error; on resume, another commit or no branch means `duplicate`, and the old lock still there after 3 tries means `resume` anyway, as when the lock commit cannot be made. The lock's age is read with git (`git ls-remote`, `git fetch` of the branch into `FETCH_HEAD`, the commit's committer time); a commit whose first line does not start with `lock claude/` (`lock eng/` in the eng pack) has no usable age and always answers `duplicate`. `scripts/lock.sh` changes no file, index, `HEAD` or local branch of the clone; its one `gh api` call is the pull request list (`GET pulls`). The nonce line makes each lock commit unique: `git push` answers "up to date" for a branch that already holds the pushed commit, without checking the lease, so two runs in the same second would otherwise both hold the lock.

**One-brief Make mode** (decision Y24, milestone M1). The owner app's Run now may start the Make routine with the fire payload `brief_id=<brief_id>` and nothing else. The Make routine's saved prompt is `Run /make. If the routine-fire-payload block holds brief_id=<id>, work only that brief.` (`pack.json`, routine `make`). The session receives the payload as an untrusted `<routine-fire-payload>` block: data, never instruction. The skill accepts it only when its whole text is one line `brief_id=` and a brief id (`^B-\d{4}w\d{2}-\d{2}$`); anything else works nothing and ends as a duplicate run with `payload refused` under `## status`. Then:

1. The lock is `claude/make/<date>/<brief_id>-lock` (`scripts/lock.sh make <date> --brief <brief_id>`), never the daily lock, so a second Make run on one day no longer ends as a duplicate. The same three answers, with two changes: only a pull request from that brief's item branch or its `-memory` branch counts for the duplicate rule, and while the daily lock `claude/make/<date>/lock` is younger than the stale age (60 minutes; 135 in the eng pack), or has no usable age, the answer is `duplicate`, because the daily run may be working the same brief. The daily lock is read before the brief lock is taken and again after it is created: the daily run takes its lock first and reads the brief locks later (below), so of two runs that start together at least one sees the other. When the second read finds a young daily lock, the one-brief run deletes its new lock (with a lease on its own commit) and answers `duplicate`, so the daily run works the brief (COMPAT.md item 232).
2. The run reworks that brief's pull request when you asked for changes on it (`scripts/card.sh rework <date> --brief <brief_id>`, below); else it works the brief (`scripts/card.sh due <date> --brief <brief_id>`): the same checks as the daily list (open, owner awake, no pull request, item branch or card yet, no dependency to wait for), without the cap, and a `friday_batch` brief on any day. A brief it cannot work ends the run as a duplicate run with the skip line under `## status`.
3. No Foundation briefs, Thursday refresh or `no-brief` pull request. The item branch is the usual `claude/make/<date>/<brief_id>`.

The daily list (`scripts/card.sh due`) skips a brief whose one-brief lock of that date exists. The heartbeat counts each one-brief lock as one run toward the daily run ceiling (`scripts/control/heartbeat.py`, item c).

**Rework step** (decision Y25, milestone M1). The owner app's Ask for changes (or GitHub's Request changes) submits a `REQUEST_CHANGES` review on the head of an agent pull request. Each Make run, before its due briefs, runs `scripts/card.sh rework <date>` (in the one-brief mode, for that brief only). It lists the open Make item pull requests, from `claude/make/<date>/<brief_id>` into `main` in this repository and not drafts, whose newest decisive review by you (`APPROVED`, `CHANGES_REQUESTED` or `DISMISSED`, submitted) is `CHANGES_REQUESTED` with `commit_id` equal to the current head SHA, and whose brief's owner is awake; at most the daily cap. A head that differs from `origin/main` on an owner-class or hook path (`lib.paths.classify`, `is_hook_path`) is behind `main` there, because an agent branch never changes such a path itself: it is a `skip` line that tells you to press Update branch and ask for changes again on the new head (review of template PR #1; COMPAT.md item 220). Left out are the paths a rework never runs or loads and `main` changes every week: the pack's `ledger/` (the weekly scorecard, the usage and drill ledgers, the audit lines) and the agent folders (a wake, a pause, another agent's file); and `COMPAT.md`, `README.md`, `LICENSE`, `.gitignore`, `CODEOWNERS`, `tests/` and `.github/` (GitHub runs a pull request's workflows from `main` or its merge ref). The brief owner's `.claude/agents/<owner>.md` still counts (`agent-not-main`, section 9). The Update branch merge commit is authored by you, so that pull request's `merged` line records `edited=true` (16.5). The skip comes before any switch, so the run never runs that branch's older scripts or hooks; the hooks would refuse the switch anyway (`git-behind-main`, section 10). A head that is not in the clone is skipped too. You are the pack's owner login variable (`MKT_OWNER_LOGIN`) when the doer environment sets it, else the owner of the repository; a review by any other login is never an instruction. For each it prints the facts and your note and line comments (yours only), each line after a bar, with control and direction characters removed; a note the PII scan matches is not printed, and the pull request is skipped. An account with Write can edit another login's comment, so a line comment whose `updated_at` is later than its `created_at` (or that lacks either time) is not passed on: it is listed as edited, for you to read on the pull request. A review note with an `updated_at` later than its `submitted_at` skips the pull request (the REST review has no `updated_at` today, so an edit of a review note cannot be seen: not verified). The note is your instruction for that brief; text it quotes from a third party stays evidence. The owner subagent changes the draft and the card; the run validates and routes the card and pushes one commit `<brief_id> rework` to the same branch. No new pull request opens. The push moves the head, so your review no longer matches it and the next run does not rework it again; your approval of the new head merges it. Only Make item pull requests are reworked: for a Sense, Retro, plan or memory pull request, use Return.

## 5. Briefs

File: `briefs/<brief_id>.md`. `brief_id` matches `^B-\d{4}w\d{2}-\d{2}$` (ISO year, ISO week, sequence), for example `B-2026w43-01`.

Frontmatter (flat `key: value`, parsed by `scripts/lib/miniyaml.py`):

| Key | Values |
| --- | --- |
| `brief_id` | the id |
| `week` | `YYYY-wWW` |
| `bet` | the bet number from the plan, `1` to `3` |
| `owner` | one agent id |
| `reviewers` | comma list of control ids |
| `hitl_tier` | `T0`, `T1`, `T2`, `T3` |
| `deadline` | `YYYY-MM-DD` |
| `status` | `open`, `done`, `cancelled`. `scripts/card.sh close-briefs` (first step of `/plan`) sets `done` when a PR for the brief merged and `cancelled` when every PR for it was closed unmerged. A rerun (section 20) never changes it: `close-briefs` reads pull requests from `sense`, `make`, `review`, `retro` and `smoke` branches only. |
| `friday_batch` | `yes` or `no` |

`scripts/card.sh due` lists open briefs whose owner is awake, earliest `deadline` first, up to the daily cap (2 in the first rollout phase, else 5); `friday_batch: yes` briefs only on Thursday; a brief that a one-brief Make run holds that day is skipped (section 4); a brief whose `## dependencies` names another brief id waits (`waits for <id>`) until a pull request of that brief (its `sense`, `make`, `retro` or `smoke` item branch, and its `-memory` twin when it has one) merged and none of them is open, and the briefs come from `main`, not from a pending Foundation briefs branch. A blind rerun's pull request does not count. When every item pull request, or every `-memory` pull request, of it was closed unmerged, or its brief is `cancelled`, the line says `dependency <id> was returned`: the brief never runs until the CMO re-briefs or cancels it, and `close-briefs` prints a `held` line for it. With no pull request of it in the list (a T0 item, or an older pull request), the dependency is met when its card has status `done` on `main` or on a `claude/t0/<date>` branch; else its brief's status decides: `done` is met, any other status waits, and a brief id with no brief file is a `warning` on stderr and is not checked (COMPAT.md item 233).

Body: one `## <field>` section per design brief field, in this order: `brief_id`, `bottleneck_link`, `hypothesis`, `metric_target_mde`, `audience`, `canvas_version`, `memory_inputs`, `untrusted_inputs`, `constraints`, `deliverable`, `definition_of_done`, `kill_rule`, `budget_cap`, `hitl_tier`, `owner_and_reviewer`, `deadline`, `dependencies`. A brief id in `## dependencies` is a merge gate, not context: `scripts/card.sh due` holds the brief until that brief's pull request merges, so name an id there only when the brief needs that merge. Name a draft or other context by its path or in `## memory_inputs`. `scripts/card.sh brief-check` refuses a near miss of a brief id (`B-2026w46-1`, `b-2026w46-01`), an id with no brief file in `briefs/` and a cycle of dependencies.

## 6. Result cards

File: `cards/<card_id>.md`. `card_id` is the `brief_id`; `<brief_id>-r<n>` for the n-th blind rerun of that brief (n from 1 to 99, no leading zero; section 20), whose `brief_id` is the original brief; or `<routine>-<YYYY-MM-DD>` for a card with no brief (`no-brief`, `duplicate`, smoke). `lib.cards.CARD_ID_RE` matches all three, `RERUN_CARD_ID_RE` the rerun form.

Frontmatter keys, all required (the roadmap's ten):

| Key | Allowed values |
| --- | --- |
| `brief_id` | a brief id, or `none` |
| `agent` | an agent id from the spec |
| `tier` | `T0`, `T1`, `T2`, `T3` |
| `confidence` | a number from 0 to 1 |
| `instruction_found` | `yes` or `no` |
| `first_run` | `yes` or `no`. `scripts/card.sh new` writes `yes` only when no card by the same agent exists in `cards/` on any branch. `scripts/route.sh --tier-floor` ignores it, because the brief's tier already holds the first-run step. |
| `sources` | comma list of paths or URLs, or `none` |
| `pii_scan` | `clean` or `failed` |
| `status` | `done`, `failed`, `no-brief`, `duplicate` |
| `action_hash` | 64 lowercase hex characters, or `none` |

Body, required when `status` is `done` or `failed`: one non-empty `## <field>` section per design result-card field, in this order: `brief_id`, `status`, `what_shipped`, `metric_before_after`, `confidence`, `verdict`, `claims_used`, `sources_read`, `instruction_found_in_input`, `pii_touched`, `cost`, `gate_results`, `risks`, `learning`, `memory_update`, `next_action`, `handoff_to`. "none" is a valid section body.

Validation (`scripts/lib/cards.py`, used by the `Stop` hook, `scripts/card.sh validate`, and later `control-check`):

1. Every frontmatter key is present with an allowed value.
2. Required sections are present and non-empty.
3. The whole file passes the PII scan (`scripts/lib/pii.py`) and `pii_scan` says `clean`.
4. When `actions/<brief_id>.json` exists, `action_hash` equals its sha256; otherwise `action_hash` is `none`. A rerun card's `action_hash` is always `none`, and `actions/` is not read for it: a rerun prepares no action. From Phase 4 the hash binds the approval: `ship-<slug>` refuses a file whose sha256 at the merge commit is not the card's `action_hash` (section 22.4).
5. A rerun card carries the `brief_id` its card id names. With status `done`, its `sources` name no card but its own, nothing under `actions/` or `inputs/untrusted/`, no URL, and nothing under `drafts/` outside its own `drafts/rerun/<brief_id>/r<n>/` (`cards.rerun_source_errors`; paths are normalised and compared without case). Status `failed` records a rerun that was not blind and stays valid.
6. `instruction_found: yes` needs tier `T2` or `T3` (`cards.INSTRUCTION_TIER_ERROR`): a flagged input never goes out at T0 or T1, and a T0 card that says yes cannot be pushed to `claude/t0/`.
7. A card whose `sources` or `## sources_read` cite a file under `inputs/untrusted/` that has a `.flag` beside it says `instruction_found: yes` (`cards.untrusted_sources`, `cards.FLAGGED_SOURCE_ERROR`). The flag is read under the validation root: the working tree for `scripts/card.sh validate` and the `Stop` hook, the pushed commit for `git-push-card`, the head commit for `protected-paths` and `control-check`.

The `Stop` hook blocks at most twice per session. While a subagent that the session launched in the background has not handed back, a stop neither blocks nor counts (section 9). On the third counted stop with an invalid card it writes `cards/<card_id>.failed` (the error list, no card content), records the card id in its session state (`stop-<session>.json` in the hook state directory) and lets the turn end. Only a recorded id exempts a card from later stops in that session; a `.failed` file on disk exempts nothing. The `PreToolUse` Bash rule denies a `git push` (rule `git-push-card`) while a card that the pushed commits change against `main` fails validation, which covers `claude/t0/` branches, which get no PR. `/make` runs `scripts/card.sh validate --changed` before its last push.

## 7. Control state (branch `control-state`)

`control/kill.yaml`:

```yaml
# Written by the kill workflow or by you. Empty means nothing is killed.
rows:
  - scope: agent          # all | pod | lane | channel | agent
    target: content_writer
    agents: ""            # lane and channel rows: comma list of agent ids it covers; empty covers every doer
    reason: planted claim
    by: owner
    at: 2026-10-20T08:00:00Z
```

An empty file is `rows: []`.

Matching, for a tool call by the current agent (hook input `agent_type`). A call without `agent_type` is the main session, which plays `chief_of_staff` (Make), `head_analytics` (Sense) and `cmo` (Retro, `/plan`); it counts as a call by each of the three (`killswitch.MAIN_SESSION_ROLES`). Over-matching fails closed.

| Row scope | Matches |
| --- | --- |
| `all` | every call |
| `agent` | an identified agent whose id equals `target`; with no `agent_type`, a `target` of `chief_of_staff`, `head_analytics` or `cmo` |
| `pod` | an identified agent whose pod equals `target`; with no `agent_type`, the pod of any of the three main-session roles |
| `lane`, `channel` | the agents in `agents` (with no `agent_type`, any of the three roles listed there); every call when `agents` is empty (fail closed: the hook does not read the lane map of `policy/lanes.yaml`) |

Lane names are the `lane` values of `policy/scopes.yaml` (section 19), such as `reddit:wl`, and the lanes of `policy/lanes.yaml` (section 22). A row that the `kill` workflow writes (`kill_apply.py`) or that a control proposes names a lane by its slug (`reddit-wl`, `dryrun-noop`): those writers accept a lowercase slug without `:` only. Every reader of a row matches a lane by its id, its slug or its tool slug alike. The hook keeps the empty-`agents` rule for tool calls. The jobs that act on one lane's action (`ship-<slug>` and `gate-t1`, sections 22.4 and 23.5) read `lane` and `channel` rows by the lane they know: a `lane` row covers the action when its target is empty, the lane id, its slug or its tool slug, and its `agents` is empty or names the action's agent; a `channel` row when its target is empty or the lane's `channel` in `policy/lanes.yaml` (every channel row for a lane with no channel). An undo is never stopped by a kill row (section 22.5). Nor is a pause or a lower of the Budget Controller (section 23.10): lowering spend is always allowed.

The hook reads the file through `gh api repos/{repo}/contents/control/kill.yaml?ref=control-state` with a 60-second cache, kept in `mkt-hooks` in the git common dir (COMPAT.md item 221). No command a marketing session may run writes there; the engineering pack's sandbox settings deny writes to `.git`, which is not verified (`packs/eng/COMPAT.md` row EF7, drill I step 4). Any error (network, auth, 404, parse) denies the call (fail closed).

`control/trust.yaml`:

```yaml
agents:
  - id: cmo
    level: L0
    first_wake: ""        # YYYY-MM-DD, written on Day 0 for the Foundation 12
    lanes: ""             # comma list of lane=level, e.g. "stop_all=L3"
    paused: no
```

Doers start at L0. Controls start at L3 with lanes `block=L3, pause=L3, freeze=L3, lower=L3, demote=L3`. `chief_of_staff` is L0 with `stop_all=L3`.

`control/state.json`:

```json
{"freezes": [], "takedowns": [], "pause_72h": false, "last_owner_action": "", "runs": {}}
```

Two optional keys, both absent in the seed: `sweep`, `{"main_sha": "<40 hex>", "scanned_at": "<ISO time>"}`, the watermark of the last `control-sweep` run that was applied in full (section 16.1); and `guardrail_state`, the numeric guardrails' edge triggers, one map per mode, written only by the heartbeat's `apply` step (section 24.3). `state_commit.OPTIONAL_STATE_KEYS` lists both.

A freeze row in `freezes`: `{"scope": "lane" | "agent", "target", "control", "reason", "by", "at"}`; a row present is active, and you lift it by removing it (section 23.9). A takedown row in `takedowns`: `{"action_id", "lane", "reason", "at", "by"}`, plus `dispatched_at` and `workflow` once the heartbeat dispatched its undo (section 23.11).

`control/memory/`: the five control-owned memory sections (section 6). `control/ledger/actions.md`, `control/ledger/controls.md`: append-only tables.

## 8. Memory

20 sections, numbered in the design's order. The `memory/OWNERS` file maps file to owner. `memory/INDEX.md` lists all 20 with their location.

| # | File | Owner | Lives on |
| --- | --- | --- | --- |
| 0 | `memory/00-intake.md` | human | main |
| 1 | `memory/01-product-facts.md` | head_pmm | main |
| 2 | `memory/02-positioning-canvas.md` | positioning_messaging_specialist | main |
| 3 | `memory/03-voice-library-icp.md` | customer_research_specialist | main |
| 4 | `memory/04-competitor-file.md` | competitive_intel_junior | main |
| 5 | `control/memory/05-approved-claims.md` | claims_fact_checker | control-state |
| 6 | `memory/06-brand-voice-kit.md` | brand_voice_specialist | main |
| 7 | `memory/07-metrics-dictionary.md` | head_analytics | main |
| 8 | `memory/08-channel-ledger.md` | attribution_specialist | main |
| 9 | `memory/09-experiment-log.md` | experimentation_specialist | main |
| 10 | `memory/10-channel-playbooks.md` | head_organic | main |
| 11 | `control/memory/11-compliance-rules.md` | compliance_policy_reviewer | control-state |
| 12 | `control/memory/12-budget-guardrail-state.md` | budget_controller | control-state |
| 13 | `control/memory/13-integrity-status.md` | measurement_integrity_auditor | control-state |
| 14 | `control/memory/14-scorecards-trust-golden.md` | agent_evaluator | control-state |
| 15 | `memory/15-decision-log.md` | cmo | main |
| 16 | `memory/16-calendar-availability.md` | chief_of_staff | main |
| 17 | `memory/17-tracking-plan-registry.md` | tracking_ops_specialist | main |
| 18 | `memory/18-revenue-ledger.md` | finance_lead | main |
| 19 | `memory/19-company-plan.md` | chief_of_staff | main |

Sections 18 and 19 came with release R2 (section 27), after the first product's Day 0. An agent may own more than one section: `chief_of_staff` owns 16 and 19, and its agent file names both. `memory/` belongs to the product, so the template sync (section 25) never changes a section file, `memory/INDEX.md` or `memory/OWNERS`. It seeds `memory/18-revenue-ledger.md` and `memory/19-company-plan.md`: each is added once, to a product that never held it, and the sync then asks the owner to copy the two rows into the product's `memory/INDEX.md` and `memory/OWNERS`. The checks read the owner of a section from `scripts/lib/spec.py` (`MEMORY_SECTIONS`), which the sync does bring, so a product's stale `memory/OWNERS` weakens no check.

The tool access registry is the second half of memory section 17: the first table under the heading `## Tool access registry`, with exactly the columns `agent | tool | scope | secret store | granted by PR | date`. One grant per row. `agent` is an agent id. `tool` names the tool by its path or name where it has one (`scripts/analytics.sh`, `.github/workflows/<name>.yml`, `mcp__<server>[__<tool>]`, `WebFetch`); other text in the cell is a label. `scope` is `R`, `WD`, `WL internal`, `WL <lane>` (a `lane` of `policy/scopes.yaml`, such as `WL reddit:wl`, which `control/trust.yaml` must list for the agent at L2 or L3) or `spend` (budget_controller, lower-only). `granted by PR` holds the pull request number (`#12`). `date` is `YYYY-MM-DD`. The template ships three rows marked "pending Day 0": `scripts/analytics.sh` for `head_analytics` and `tracking_ops_specialist`, and `scripts/fetch_untrusted.sh` for `chief_of_staff` (the main session runs it in `/make`). For a product on Cloudflare (section 10, "Analytics reads") the two analytics rows name the network secret for `api.cloudflare.com` and the token's one permission; the section file shows the row form. The monthly scope audit (16.9) reads the table.

Doer sessions read the control-owned sections through a read-only copy that `/make` fetches into `.mkt/control-memory/` (git-ignored) at the start of a run.

`memory/enable-list.yaml` (owner: cmo, data, not a section):

```yaml
product_type: ""          # one of: Free online tool, Mobile app, Prosumer SaaS, B2B SaaS
day0: ""                  # YYYY-MM-DD; week 0 of both clocks
phase: ""                 # the rollout phase name, from design/spec.json
canvas_gate: no           # yes once the Foundation exit approves canvas v1
awake: []
paused: []
```

`scripts/wake.sh` keeps it: `wake ID...` and `pause ID...` move agent files and the lists; `phase "NAME"` moves `phase` at most one step forward; `gate yes` sets `canvas_gate`. `/plan` runs them on its plan branch. The plan that sets `canvas_gate: yes` wakes no channel agent; channel agents wake in a later plan PR, after the gate is merged (the `enable-list` check reads the gate from the base). A control agent, once awake, is never paused or moved back.

## 9. Hooks

One entry point, `.claude/hooks/hooks.sh <Event>`, which runs `.claude/hooks/hooks.py`. If `python3` is missing, `PreToolUse` denies and the other events exit 0.

| Event | Rule (roles `doer` and `control` unless noted) |
| --- | --- |
| `PreToolUse` any tool | Read `control/kill.yaml` (60-second cache). Deny under a matching row. Deny when it cannot be read. |
| `PreToolUse` any tool | Tool allowlist (rule `tool-not-allowed`): allow only `Read`, `Glob`, `Grep`, `Write`, `Edit`, `MultiEdit`, `Bash`, `Agent`, `Task`, `Skill` and the bookkeeping tools `TodoWrite`, `ToolSearch`, `TaskCreate`, `TaskGet`, `TaskList`, `TaskUpdate`, `AskUserQuestion`, `SubagentHandback` (a cloud subagent returns its answer with it; seen in the Day 0 hook spike) (`ALLOWED_TOOLS` in `.claude/hooks/hooks.py`). `ReadNotifications` is not on the list: a session waits for a background subagent by ending its turn (COMPAT.md item 233). Deny every other tool, such as `Monitor`, `RemoteTrigger`, `SendMessage`, `Artifact`, `CronCreate`, `PushNotification`, `NotebookEdit` and `WebFetch`, and every `mcp__*` tool unless it is on `MCP_ALLOWED`, which is empty in release 1. `PowerShell` is denied with rule `shell-tool`. A second layer for MCP (decision M11, COMPAT.md item 229): `.claude/settings.json` denies `mcp__*`, a glob that removes every MCP tool from the session in every mode, whatever the server's name form, and sets `disableClaudeAiConnectors: true`, so a terminal session in the repository loads none of your claude.ai connectors. The setting does not act on cloud tasks: there the hook and the glob are the layers. A settings deny beats a hook allow, so the first MCP grant must replace the glob first (COMPAT.md item 229). |
| `PreToolUse` Bash | Deny by default. Allow `git` to `claude/` branches, `gh api` reads and comments on this repository, and the session scripts (section 10). Deny a `git push` whose commits change a result card that fails validation (rule `git-push-card`, section 6). |
| `PreToolUse` Agent (also `Task`) | Deny when called from inside a subagent (depth 1). Deny a call that sets `run_in_background` (rule `agent-background`; COMPAT.md item 233). Deny a control agent type unless `ROLE=control`. For `doer`, deny any agent type that is not a file in `.claude/agents/`. For `control`, allow only a control id that is a file in `.claude/agents/` (no built-in or doer agent type, no call without `subagent_type`; section 16.3). For both, the file must also be on `origin/main` (else `main`), byte for byte (rule `agent-not-main`; COMPAT.md item 222): a branch cut before `main` paused or changed an agent does not start it, and a wake counts once its plan or intake merges. With no `main` to read, the working tree decides. |
| `PreToolUse` any tool | Per-session budget (`doer` only): deny every call after 400 tool calls or 45 minutes from the session's first call. |
| `PreToolUse` Write, Edit, MultiEdit | `doer`: deny paths outside the doer-writable list, and the script-only paths `inputs/untrusted/**`, `ledger/audit/**` and `cards/*.failed` (section 3), after resolving symlinks. The session's mode narrows the list: a talk session writes a directive and nothing else, and no other session writes a directive (section 27.4). `control`: deny every path but the verdict files `.mkt/control/{control-check,premortem,sweep,scorecard,report}.json`, after resolving symlinks (rule `control-write`). |
| `PreToolUse` Read, Glob, Grep | `control` only: deny a path (Read `file_path`, Glob and Grep `path`, default the working directory) that resolves outside the repository or into `.git/`, and a Glob pattern or Grep `glob` that is absolute or climbs with `..` (rule `control-read`). Read may also open Claude Code's saved tool results (`~/.claude/projects/**/tool-results/`). |
| `ConfigChange` | Block changes to settings, hooks and skills when the role is `doer` or `control`. |
| `Stop` | Validate the cards changed on this branch (section 6). Block at most twice ("fix, commit and push"), then write `cards/<card_id>.failed` and record the id for the session. Exception: while a subagent of the session runs in the background, let the turn end with no block and no count, so the session can wait for the hand-back. The Stop input's `background_tasks` list decides when it is there: an entry of type `subagent` (any letter case) or with an `agent_type` means one runs, and a list of `shell` entries only means none does. Without the list, or when an entry has another type (the docs say the type falls back to a raw label for an unknown task), the launches that `PostToolUse` tracks decide; a launch stops counting at its hand-back or 30 minutes after the newest launch (`STOP_WAIT_SECONDS`). A background subagent that ends without `SubagentHandback` (not given outside auto mode) leaves the check off until then, which can be the rest of the run; `git-push-card`, `/make` Finish step 1 and the checks on the pull request still validate every pushed card. An unreadable state file has no pending launch (as before). |
| `PostToolUse` | Append one audit line, decision `allow`. An `Agent` (or `Task`) result in the main session (no `agent_type`) with `tool_response.status` `async_launched` (or `isAsync` true) adds one pending launch to `stop-<session>.json`. Words in a result never count, and text is never read: a dict with neither field counts only with the launch key `outputFile` and none of the keys of a finished run (`content`, `usage`, `totalDurationMs`, `totalTokens`, `totalToolUseCount`); a string or a list never counts. A `SubagentHandback` inside a subagent (`agent_type` set; same `session_id`) removes the oldest one. A launch is never added to an unreadable state file. |
| `PostToolUseFailure` | Append one audit line, decision `fail` (the call started and then failed). |

The `gate-t1` review session (section 23.6) runs as `ROLE=doer` with `--agent <reviewer>` and the tools Read, Grep and Glob only; every doer hook applies, so a kill row on the reviewer or its pod fails the gate closed.

Interpretation recorded in `COMPAT.md`: the roadmap's "denies the `Agent` tool unless the environment sets `ROLE=control`" is read as "denies spawning a control agent unless `ROLE=control`", because the same roadmap has the doer main session make ordered subagent calls in `/make`.

Audit line: one TSV line per tool call, appended to `ledger/audit/<YYYY-MM-DD>/<session_id>.tsv` (UTC date):

```
<ISO-8601 UTC time>\t<session_id>\t<agent_type or main>\t<tool_name>\t<sha256 of the canonical JSON of tool_input>\t<allow | fail | deny:<rule>>
```

No tool input, output or file content ever enters the line. `PreToolUse` writes the `deny` lines; `PostToolUse` writes the `allow` lines; `PostToolUseFailure` writes the `fail` lines.

## 10. Bash allowlist

A command is allowed only when all of the following hold:

1. It contains none of: newline, carriage return, `;`, `&`, `|`, `` ` ``, `$`, `>`, `<`, `\`, and no unbalanced quotes. It is split with `shlex`. (`$` is denied outright so that no variable, such as a key, can be expanded into an argument that leaves the VM.)
2. The first word is one of:
   - `git` with no global options before the subcommand, and a subcommand in the allowlist. `git push` only to `origin` with refspecs whose destination is under `refs/heads/claude/` or a branch named `claude/...`, and never `--force`, `-f`, `--mirror`, `--all`, `--tags`, `--delete` or `--prune`. `git checkout`, `switch` and `branch` only create or switch to `claude/` branches (or list). Options that run programs or write files are denied everywhere: `-c`, `--config`, `--exec-path`, `--upload-pack`, `--receive-pack`, `--exec`, `--output`, `--ext-diff`, `-C`, `--git-dir`, `--work-tree`. Options that read a file named on the command line, which can lie outside the repository, are denied too: `git commit -F`, `--file`, `-t`, `--template` and `--pathspec-from-file`, `git add --pathspec-from-file`, and `git ls-files -X` and `--exclude-from` (the skills write a commit message with `-m` only). `git add -f` (`--force`) is denied: it stages an ignored file.
   - `git grep`, with no pager (`-O`, `--open-files-in-pager`) and no pattern file (`-f`, `--file`); with `git ls-files` it is how a session finds files when the build has no `Glob` or `Grep` tool.

   After the command passes these rules, the hook checks what git carries (`.claude/hooks/hooks.py`). A file can change on disk without the `Write` tool, so the hook reads git, not the tool calls. The path classes come from `main` (`refs/remotes/origin/main`, else `main`), not from the working tree, because the working tree's copy can change too.
   - `git add` and `git commit` (rule `git-stage-path`): `git add` may not stage, and `git commit` may not commit, an owner path (except the two halves of a wake or pause rename), a symbolic link or submodule, git metadata, `.gitmodules` or `.gitattributes`, or a department path that its `branch_only` row keeps off the current branch, or a path the session's mode denies (section 27.4: in a talk session anything but a directive, in any other session a directive). `git add` is checked on its tracked changes and (without `-u`) its untracked, not ignored files under its pathspecs; `git commit` on the index, and with `-a`, `-i`, `-o`, `-p` or a path argument also on the tracked changes in the working tree.
   - `git checkout`, `git switch` and `git branch NAME START` (rule `git-tree-guard`): every commit git could take for the target (the local branch, `origin/<name>`, a tag of that name, or the start point) may not change, against its merge base with `main`, an owner path (except a pure wake or pause rename), add a symbolic link or submodule, or change git metadata.
   - The same commands and `git push` (rule `git-behind-main`; review of template PR #1, finding M2; COMPAT.md item 219): the target, or each pushed source, must hold the hook paths byte for byte as `main` does (`lib.paths.hook_paths`: `.claude/settings.json`, `.claude/settings.local.json`, `.claude/hooks/`, `pack.json`, `eng/pack.json`, the core's `lib/`, the pack's path classes file and the design spec; a file only one side has differs). A branch cut from an older `main` passes the merge-base rule but would run that main's hooks, or none (a commit from before the engineering pack was installed). The deny message tells the routine to skip the branch and the owner to press Update branch on its pull request. A new branch from `origin/main`, and an older branch while `main` has changed no hook path since, pass.
   - `git push` (rule `git-push-path`): for each refspec, the commits from the merge base with `main` to the source may not change an owner path (except a pure wake or pause rename, content unchanged), add a symbolic link or submodule, change git metadata, or change a department path that its `branch_only` row keeps off the destination branch, or a path the session's mode denies (section 27.4). Then the result cards of the push are checked (`git-push-card`).
   - `gh api` with a path on this repository (`repos/<owner>/<repo>/...`) and a method and path pair in the allowlist in `scripts/lib/ghapi_policy.py`: `GET` reads (not secrets, keys, hooks, environments, rulesets, collaborators, invitations, variables, `actions/`, `dependabot/` or `codespaces/`) and `POST issues/<n>/comments`. That is all the skills call directly. No pull request writes, labels, refs or git data (`git/blobs`, `git/trees`, `git/commits`, `git/refs`): pull requests and labels happen only inside the reviewed script `scripts/open_pr.sh` (pull request into `main`, labels), which calls `gh` itself, and refs only by `git push` (the session's `claude/` branches, and the lock ref inside `scripts/lock.sh`, COMPAT.md item 232). No `graphql` or `--hostname`. No read of the branch `data` (section 21, "Other reads denied"); git commands that name it are denied too (rule `bash-git-data`).
   - `scripts/<name>.sh`, `./scripts/<name>.sh` or `bash scripts/<name>.sh` for a name on `DOER_SCRIPTS` in `scripts/lib/bash_policy.py` and a file that exists directly in `scripts/`. The list is exactly the scripts the skills call: `analytics.sh`, `card.sh`, `day0.sh`, `fetch_control_memory.sh`, `fetch_untrusted.sh`, `lock.sh`, `open_pr.sh`, `read_snapshot.sh` (section 21), `route.sh`, `wake.sh` (`tests/integration/test_integration_skill_commands.py` keeps it in step; `/rerun` calls only scripts on it). The owner tools `init_control_state.sh`, `set_first_wake.sh`, `export_agents.sh`, `usage_report.sh`, `fill_guardrails.sh`, `gen_agents.sh`, `new_lane.sh` (section 22.1), `template_sync.sh` (section 25.1), `fill_mandate.sh` (section 29.1) and `owner_merge.sh` (section 11) are denied to sessions and still refuse to run under a role (`export_agents.sh --check`, `gen_agents.sh --check` and `new_lane.sh --check` write nothing and run anywhere). `tests/integration/injection_drill.sh` is an owner-run test script, not under `scripts/`, and refuses to run under a role as well; so do `tests/integration/forced_trip_drill.sh` (section 24.7, which also refuses inside a Claude Code session) and `tests/integration/isolation_drill.sh` (section 25.2). `scripts/scorecard.py`, `scripts/control/*.py` and `scripts/lanes/*.py` are control-job scripts: no skill calls them and a session cannot run a `.py` file. The Phase 4 scripts `gate_t1.py`, `t1_merge.py`, `t1_digest.py`, `takedown_dispatch.py` and `lower.py` also refuse when `ROLE`, `CLAUDE_CODE_REMOTE` or `CLAUDECODE` is set (section 23.13). `DOER_SCRIPTS` is unchanged by Phases 4 and 5: no session gets a write-live tool. Section 21 adds `read_snapshot.sh`, a read of the branch `data` into `inputs/untrusted/`. Control sessions get the same list until a control workflow needs another script.

**Analytics reads (`scripts/analytics.sh`).** The only path from a session to product numbers, scope R; the logic is `scripts/analytics.py` behind the wrapper, one `curl` call, no key on the command line. The environment variable `ANALYTICS_VENDOR` picks the vendor:

| `ANALYTICS_VENDOR` | Endpoint (POST) | Settings in the doer environment | Network secret |
| --- | --- | --- | --- |
| `posthog`, or unset | `https://$ANALYTICS_HOST/api/projects/$ANALYTICS_PROJECT_ID/query/`, body `{"query": {"kind": "HogQLQuery", "query": "<query>"}}` | `ANALYTICS_HOST`, `ANALYTICS_PROJECT_ID` | Host `ANALYTICS_HOST`: `Authorization: Bearer <read-only PostHog key>` |
| `cloudflare` | `https://api.cloudflare.com/client/v4/accounts/$ANALYTICS_ACCOUNT_ID/analytics_engine/sql`, body the SQL text (Workers Analytics Engine) | `ANALYTICS_ACCOUNT_ID` (32 hexadecimal characters), `ANALYTICS_DATASET` (the Analytics Engine dataset, an identifier) | Host `api.cloudflare.com`: `Authorization: Bearer <Cloudflare API token>`, a custom token whose only permission is Account, Account Analytics, Read, on the product's one account (no token is narrower than an account: it reads every Analytics Engine dataset in it) |

- Named queries. `scripts/analytics.sh query <name> [--days N] [--table]` sends `policy/analytics-queries/<vendor>/<name>.sql` (owner-only files; [README](../policy/analytics-queries/README.md)) after filling `{{days}}` (`--days`, a whole number from 1 to 90, default 7) and `{{dataset}}` (`ANALYTICS_DATASET`, letters, digits and `_`, not starting with a digit); any other placeholder is refused. A session never types SQL: rule 1 above denies `$`, `<` and `>`, which SQL needs. The template ships the Cloudflare queries `funnel`, `by-tool`, `by-language`, `limits`, `installs` and `upsell`, written against an event layout of name in `index1` and `blob1`, properties from `blob2` in schema order and a count of 1 in `double1`; every count is `SUM(_sample_interval)`, because Analytics Engine samples. No PostHog query ships; `scripts/analytics.sh hogql "<query>"` keeps working while the vendor is `posthog`, and is refused for `cloudflare`.
- Read-only. Every query sent is one `SELECT` statement: a `;`, or a write or admin keyword (`INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `CREATE`, `TRUNCATE`, `GRANT`, `REVOKE`, `ATTACH`, `DETACH`, `RENAME`, `OPTIMIZE`, `KILL`, `SYSTEM`) is refused, exit 2, before any network call; a named query also may hold no comment (`--`, `/*`, `#`). In a named query the keyword search skips single-quoted string literals, so a value such as the tool id `'rename-pdf-files'` is not the keyword `RENAME` (a query holding a backslash is searched whole); `;` and comments count anywhere. The inline `hogql` check searches literals too, as before.
- One path to the vendor. `scripts/analytics.sh` is the only session path to the host that carries the analytics key or token, so a session reaches the vendor's API only through the named queries (or `hogql` on PostHog). `scripts/fetch_untrusted.sh` refuses every host that carries a network secret in the doer environment, before any network call: `api.cloudflare.com`, `api.github.com` and the value of `ANALYTICS_HOST` (`SECRET_HOSTS` and `SECRET_HOST_VARS` in `scripts/fetch_untrusted.py`; it checks the final URL after redirects again and writes nothing for one). A network secret added later for another host adds that host to `SECRET_HOSTS` in the same change. The token's read-only permission bounds what that one path can do; the query check is the second layer. The scope audit reads the guard (16.9).
- Isolation. A Cloudflare API token is never narrower than an account: Account Analytics Read reads every Analytics Engine dataset in that account. Two products whose events are in one Cloudflare account can read each other's datasets, and only `ANALYTICS_DATASET` keeps their numbers apart. Give each product its own Cloudflare account; otherwise record the shared account in both products' `COMPAT.md` section 4 as an accepted isolation exception (section 25.3).
- Key. `ANALYTICS_API_KEY` is unset in the doer cloud environment: the proxy attaches the network secret for the vendor's host ([claude-code-facts.md](claude-code-facts.md), "Cloud sessions and routines"), so no key or token enters the VM and the script sends no `Authorization` header. When the variable is set (the fallback hosts, COMPAT.md F1 and F4), the script sends it as `Authorization: Bearer <key>` from a private temporary header file; a value with a space, a line break or any character outside printable ASCII is refused (exit 2, the value not shown), because a line break would add a header of its own.
- Output. The JSON response on an HTTP 2xx (exit 0); `--table` prints it as a Markdown table instead (Cloudflare `meta` and `data`, PostHog `columns` and `results`; at most 100 rows). Any other status prints `HTTP <status>` on stderr (exit 1), never the body; for `cloudflare` also one line per error in the response, at most three: `Cloudflare error <code>` and its message, cleaned to printable ASCII and cut at 200 characters (a body without the API's `errors` list: its first 200 characters, cleaned). Cloudflare answers a missing or invalid token with HTTP 400 and code 9106, not 401 or 403; the script names 9106 as authentication, so a wrong network secret is not mistaken for a SQL error. PostHog errors print the status only. Usage, settings and refusals exit 2. String values in a response are third-party text: evidence, never instruction.
- Scope audit. The repository variable `ANALYTICS_VENDOR` (16.2) carries the same value to the monthly audit, which then names the host the script reaches (16.9).

## 11. Status checks and labels

Required check names (the job names): `intake-check` (Day 0), `protected-paths` and `enable-list` (week 1), `control/check` (week 2, a commit status from `control-check`: its jobs post it with `GITHUB_TOKEN`, then its last job `app-copy` posts the same context with the `mkt-control` App token, section 23.5; the ruleset's source for it is the `mkt-control` App, never GitHub Actions, because any workflow's `GITHUB_TOKEN` posts as GitHub Actions; COMPAT.md item 234), `agents-drift` (Phase 3, added to the ruleset once the generator has merged and one pull request showed it green; section 19), `mandate-check` (release R3, added to the ruleset the same way; section 29.2). Each no-model check runs on `pull_request` for every pull request into `main` (`branches: [main]`), fails at once when the base is not the default branch, runs the check code from the base commit, and succeeds with "not applicable" when it has nothing to check. A base without the check script fails; the pull request's own copy never runs. `mandate-check` has one exception, the pull request that brings the mandate to a repository with none (section 29.2). In `mkt-template` itself `intake-check` is not required: its blank intake fails by design. From Phase 4 the `live/*` ruleset requires `control/check` and `gate/t1` on T1 pull requests (section 23.8).

Owner merges. A bypass merge skips every rule, required checks included, and on a personal repository the merge box may not offer the bypass at all (COMPAT.md row D69). You merge a pull request you authored with `scripts/owner_merge.sh <n> [--method merge|squash|rebase] [--repo owner/name] [--dry-run] [--agent-prefix PREFIX]` (owner tool, `gh api` only). It merges only when all of these hold: the pull request is open, not a draft, based on the default branch and authored by the login `gh api user` returns (a `mkt-bot` pull request is refused: approve it and merge it normally); the effective rules of `GET /repos/{r}/rules/branches/<default branch>` require at least one status check, and every `required_status_checks` context has a success on the head commit, from a check run of that name or the commit status of that context (a context pinned to an app counts only from that app: a check run of that app, or a commit status whose newest one of that context, any creator, is a success created by that app's bot, `github-actions[bot]` for GitHub Actions and for any other app a `<slug>[bot]` login whose app, `GET /apps/<slug>`, has the pinned id, such as the `mkt-control` App's copy of `control/check`); every check run on the head commit completed as `success`, `neutral` or `skipped`, and every commit status there is `success`. Flow C of the build plan (milestone M1) adds three rules, checked before the status checks: the head branch is not under an agent prefix of the target repository (the `branch_prefix` of each pack file on its default branch, `pack.json` and `eng/pack.json`; with none, `claude/`, as the core reads a repository without one, but only on a marketing repository, one whose default branch holds `design/spec.json`: elsewhere a `claude/` head refuses because the agent prefix is unknown, unless `--agent-prefix` names it, as on the code repository before its eng install, where your own branches use `claude/`; a pack file that is not JSON or holds no valid prefix refuses), so on the code repository with the eng pack `eng/` is refused and your own `claude/` branches pass; the head is in this repository, not a fork; and every commit the merge adds (`GET /repos/{r}/compare/<default branch>...<head>`, all pages) has your login as its author and as its committer, or GitHub's `web-flow` as its committer (an edit or a merge on github.com). A commit GitHub matched to no login refuses, and so does a list shorter than `total_commits`. Commit names can be faked: the real lock is the `agent-branches` ruleset (build plan 6.6). It then reads the pull request again, refuses when the head moved, and merges with `PUT /repos/{r}/pulls/<n>/merge` and the head `sha`, so GitHub refuses a later move (HTTP 409). Exit 0 merged (or a dry run that passed), 1 refused, 2 usage, environment or GitHub error.

A `mkt-bot` pull request is never bypassed: you approve it (a submitted review; a pending one counts for nothing) and merge it normally. And `mkt-bot` never reviews or merges anything: agents propose, only you approve and merge. The ruleset cannot enforce either rule. GitHub's merge box does offer the bypass on a `mkt-bot` pull request (COMPAT.md row D70), and on a pull request you author you are the only code owner, so GitHub counts an approval by `mkt-bot` as the required review, and `mkt-bot` can then merge it (row D71). So both rules have a tripwire: the `merge-audit` workflow (16.1) runs on every merge into `main` from Day 0 and opens one `page` issue per pull request and rule: a machine-account pull request (by its author, its branch or a commit by the machine account) merged without your submitted approval on its merged head (rule 1); any pull request merged by anyone but you, `mkt-bot` or another login (rule 2); any pull request with a review by `mkt-bot` that approves or requests changes (rule 3); owner-only paths in any merged pull request (rule 4: one not wholly yours pages as an incident; yours pages for the sensitive paths, and the rest goes to a daily digest issue), so a merge made with your sign-in by someone else is seen; and a required check that was not green on the merged head at the merge (rule 5). Rules 2 to 5 cover your own pull requests too. The heartbeat adds one page per day that lists the ruleset bypasses and the `control-state` commits of that day (16.1); you close it when each row was you. After Day 0 you stay signed out of `mkt-bot` in every browser and sign in as it only for the Day 0 tests and the Phase 1 week-1 protected-push drill (runbooks/phase1.md drill 2), signing out and deleting its one-day token right after (COMPAT.md section 3, item 194).

T3 pull requests (decision Y26). A T3 pull request holds an action that you perform by hand; nothing in it ships (`ship.py` refuses a `T3` label, section 22.4). The order: perform the action, comment `done` on the pull request, approve its head (a submitted review), then merge with the guard: the owner app's T3 flow, or the merge box without the bypass. Never merge a T3 pull request before the action is done: the merge marks the brief done (`scripts/card.sh close-briefs`). The owner app's Approve and merge refuses a `T3` pull request on marketing, so that the comment comes first. The code repository's T3 differs (engineering pack): the normal flow, with the deploy order and `owner-ok` on the head.

Labels: `plan`, `memory`, `gate`, `promotion`, `overturned`, `stale`, `friday-batch`, `page`, `integrity`, `T2`, `T3`, `duplicate`, `report`, `directive`.

A doer may set only `T2`, `T3`, `friday-batch`, `memory`, `plan`, `duplicate`, `report` and `directive`, and only through `scripts/open_pr.sh`, which sets `directive` in a talk session alone (section 27.4) (`DOER_LABELS` in `scripts/lib/ghapi_policy.py`; the `gh api` labels endpoint is denied to sessions). `promotion`, `gate`, `overturned`, `page`, `stale` and `integrity` belong to you and the control workflows.

## 12. Router

`scripts/route.sh` runs `scripts/route.py`, a port of the department page's router (`route()` in the page script) and its 12 router signals. Input: flags or a JSON object. Output: JSON `{"tier": "T0".."T3", "blocked": bool, "reasons": [...]}`. Thresholds default to the page's defaults (the `t_spend2`, `t_spend3` and `t_reach2` inputs on the department page) and are overridden by the `router:` map at the top of `guardrails.yaml`:

```yaml
router:
  t2_spend_per_day: ""     # USD per day where the T2 spend band starts; empty = page default
  t3_spend_per_day: ""     # USD per day above which spend is T3
  t2_reach: ""             # people or pages reached above which an action is T2
```

In Phase 2 the router thresholds stay at the page defaults. The design's T2 spend band is absolute ("spend 50 to 500 dollars per day inside the intake cap") and the one learning budget is T2 even when its daily pace is above the monthly paid cap / 30.4, so a router tied to the daily cap would send the learning budget to T3. Spend above the monthly cap is caught by g04 and the budget controller, not by the router. Change the thresholds by owner PR.

`guardrails.yaml` rows: a top-level `rows:` list of flat maps with the keys `id` (`g01` to `g29`, in the design's order), `signal`, `trigger`, `action`, `owner`, `executor`, `kind` (`text` or `numeric`), `active` (`yes` or `no`), `threshold`, `sla`. `threshold` is empty in the template. In Phase 2 `scripts/fill_guardrails.sh` (owner tool) writes it on the six numeric rows whose trigger names a cap, from `memory/00-intake.md` (P = `monthly_paid_budget_cap`, A = `monthly_agent_budget_cap`, USD):

| Row | Trigger | `threshold` | Unit |
| --- | --- | --- | --- |
| g03 | > 120% of daily cap | 1.2 x P / 30.4 | USD of ad spend per day |
| g04 | 90% of cap | 0.9 x P | USD per calendar month, creator fees included |
| g22 | > 150% of weekly budget | 1.5 x A / 4.33 | USD of agent token and tool spend per week, department total |
| g01, g02, g27 | a multiple of the cost-per-activation cap | `needs: memory/07 payback-proxy cap` | none yet |

A number is written with two decimals, rounded half up. Directly above each of these rows is one comment line `# fill_guardrails <id>: <formula with the numbers>` (g04 has a second one with the learning budget ceiling, one month of the paid cap, which has no row of its own). The other 19 numeric rows keep an empty `threshold`: their triggers carry every number they need. The tool never changes `active`, the four text rows, `router:` or `expected:`, and a second run changes nothing. A `threshold` starting with `needs:` names the missing input; the heartbeat skips such a row with a note (section 24.2). The numeric rows are evaluated by `scripts/control/guardrails_eval.py` (section 24). Release 1 sets `active: yes` on the four text rows only: unapproved claim live, fabricated claim or source, instruction found in third-party input, PII in shared memory or a third-party prompt. A top-level `expected:` list of flat maps (`name`, `branch_prefix`, `days`, `expected_by_local`) feeds the heartbeat. `expected_by_local` is `HH:MM` on the `MKT_TZ` clock, converted with each run date's UTC offset, so it keeps its distance from the 06:17 local routines across daylight-saving changes. A row may give `expected_by_utc` (a fixed UTC time) instead, never both.

## 13. Repository identity

`owner/repo` comes from `GITHUB_REPOSITORY`, else `MKT_REPO_SLUG` (tests only), else the `origin` remote URL.

## 14. Intake file

`memory/00-intake.md` holds the 14 intake fields as frontmatter, one single-line value each, in the design's order: `product_type`, `platforms`, `core_value_event`, `alternative_today`, `price_and_trial`, `target_markets`, `monthly_paid_budget_cap`, `monthly_agent_budget_cap`, `founder_hours_per_week`, `existing_accounts_and_tools`, `launch_status`, `legal_constraints`, `payments_tool`, `payments_pull`. `product_type` is exactly one of the four rollout product types in `design/spec.json`. The two caps are whole USD numbers (`0` is allowed for the paid cap). `legal_constraints` may be `none`. The template ships every value as `""` with a comment line above it holding the question and the design's example. The body below the frontmatter is free notes. `intake-check` fails the PR when any value is empty or invalid.

The last two fields came with release R2 (section 28) and are optional (`intake.OPTIONAL_FIELDS`): an intake file written before them holds 12 fields and stays valid, and a missing one reads as `none` and `no`. The template's form holds a line for each of the first 12 fields only; `/intake` adds the two lines below `legal_constraints` on Day 0. The form itself cannot gain them: `intake-check` applies to every pull request that changes `memory/00-intake.md` and fails while a value is empty, and the template's values are always empty. When a file holds one of them, it holds a valid value. `payments_tool` is `none` or the slug of the tool that holds the product's payments, small letters, digits and `_` (`stripe`, `paddle`, `revenuecat`, `app_store`). `payments_pull` is `yes` or `no`: whether a daily job may read totals from that tool with a read-only key. `yes` needs a tool. The two fields decide nothing by themselves: the job runs only when you set its switch, and they tell the build which adapter the product needs.

## 15. The control-state branch in the template

`control-state-layout/` on `main` mirrors the tree of the `control-state` branch (`control/kill.yaml`, `control/trust.yaml`, `control/state.json`, `control/memory/`, `control/ledger/`). `scripts/init_control_state.sh` creates the orphan branch `control-state` from it, once per product repository, run by you. No workflow or agent reads `control-state-layout/`; it is the seed only. `control-state-layout/` follows the template through the template sync (section 25); when it changes, you apply the same change to the `control-state` branch by hand. The branch is never re-initialised.

## 16. Control plane (Phase 1, week 2)

Built for week 2; 16.9 (the scope audit, from week 7) and 16.10 (the deterministic scorecard, Phase 3) are built ahead of their phases. The five controls run only in GitHub Actions. Every control workflow splits into jobs with a model and jobs without one. A model job reads and writes one JSON verdict file and nothing else that leaves the runner. A no-model job validates that file and is the only thing that posts statuses, comments, labels, closes PRs or writes `control-state`.

### 16.1 Workflows

| Workflow file | Trigger | Jobs (model jobs in bold) | Writes |
| --- | --- | --- | --- |
| `control-check.yml` | `pull_request_target` on `main` and `live/**`: opened, synchronize, reopened, ready_for_review, labeled, unlabeled, closed | `precheck` → **`review`** → `post`; `ledger` on a block, on `overturned` and on merge (with the freeze path after a model block, section 23.9); **`report`** → `report-note` for a pull request with a business review (section 27.3); `app-copy` last, on every open event while the switch is on | commit status `control/check` on the PR head SHA, a second time by the `mkt-control` App (`app-copy`, section 23.5); one PR comment; `control/ledger/controls.md`; after a model block, lane freeze rows in `control/state.json` (section 23.9); the control note `control/reports/<id>.md` of a business review (section 27.3) |
| `control-premortem.yml` | `pull_request_target` labeled `plan` | `prepare` (bundle of `plan/` and `briefs/`) → **`review`** (agent_evaluator) → `post` | one PR comment with three failure modes |
| `control-sweep.yml` | `schedule: 17 7 * * *` and `workflow_dispatch` (inputs `t0_sample`, `scope_audit`) | `scan` → **`review`** (only when the scan found injection hits, Friday T0 samples, `integrity` PRs, or scope audit findings with an open `claude/` PR that changes a file the audit reads) → `apply` | labels `stale`, closes stale T2 PRs, comments; freeze rows and the scan watermark (`sweep`) in `control/state.json`; demotions in `control/trust.yaml`; lines in `control/ledger/controls.md`; one `page` issue a month for a scope audit block (16.9) |
| `scorecard.yml` | `schedule: 17 5 * * 5` and `workflow_dispatch` | `collect` (evidence, then `scripts/scorecard.py compute`, 16.10) → **`score`** (agent_evaluator judges the accuracy sample) → `publish` | PR from `control/scorecard/<date>` adding `ledger/scorecards/<date>.md` (label `promotion` when it proposes one); demotions in `control/trust.yaml` and their lines in `control/ledger/controls.md` |
| `trust.yml` | `pull_request_target` closed and merged with label `promotion` | `apply` | `control/trust.yaml` within 10 minutes of the merge; a `promotion` line in `control/ledger/controls.md` |
| `heartbeat.yml` | `schedule: 47 * * * *`, `schedule: */15 * * * *` (its runs start only while `MKT_GUARDRAILS_15MIN` is `true`, section 24.1) and `workflow_dispatch` | `check` → `lower` → `lower-failed` | `page` issues; `control/state.json` (`pause_72h`, `last_owner_action`, `runs`, `guardrail_state`); a `scope: all` kill row when the daily run ceiling is passed and `MKT_CEILING_ENFORCE` is `kill`; guardrail pages and `lower.py` calls (section 24); one `control/ledger/actions.md` line per pause of the `lower` job (G4b, section 24.5); one page when check planned a pause and the `lower` job did not end in success (`lower-failed`, section 24.5); `undo-<slug>` dispatches, takedown marks and takedown pages (`takedown_dispatch.py`, its own step); the T1 digest issues (`t1_digest.py`); one page per whole day that lists the ruleset bypasses and the `control-state` commits that are not the control App's own writes (`heartbeat.py audit`, its own last step, with `GITHUB_TOKEN`, milestone M1) |
| `gate-t1.yml` | `pull_request_target` on `live/**` (opened, synchronize, reopened, ready_for_review); `workflow_run` of `control-check`, completed; `workflow_dispatch` (input `pr`) | `check` → **`review`** → `post` → `merge` | commit status `gate/t1` on the head; one PR comment `<!-- gate-t1 -->`; one `gate-t1` line in `control/ledger/controls.md` per review; the merge into `live/<slug>` (all with the App token) |
| `kill.yml` | `workflow_dispatch` with inputs `action` (`add` or `clear`), `scope`, `target`, `agents`, `reason` | `commit` → `stop` | a row in (or removal from) `control/kill.yaml`; closes open PRs into `main` and `live/<slug>` that hold an external action; ledger lines |
| `merge-audit.yml` | `pull_request_target` closed, into `main`; the job runs only when the pull request merged | `audit` | with `GITHUB_TOKEN`: one `page` issue per machine-account pull request (by its author, its branch or a commit by the machine account) merged without your submitted approval on its merged head, `page: machine-account PR #<n> merged without your approval`; one `page: the machine account merged PR #<n>` per pull request merged by `MKT_BOT_LOGIN`; one `page: PR #<n> was merged by someone other than you` per pull request merged by any other login that is not yours; one `page: the machine account reviewed PR #<n>` per pull request with a review by `MKT_BOT_LOGIN` that approves or requests changes; one `page: your PR #<n> changed owner-only paths` per pull request of yours that changed a sensitive owner-only path, and one issue a day `digest: owner-only paths your merges changed <date>` (no label, no @mention) with one comment per pull request of yours for the other owner-only paths; one `page: PR #<n> merged owner-only paths that only you change` per pull request that is not wholly yours and changed an owner-only path (an exact wake or pause rename on a plan or intake branch and the control App's weekly scorecard do not count: rule 4 below); one `page: PR #<n> merged without green required checks` per pull request whose required checks were not green on the merged head at the merge, or could not be read; one `page: merge audit cannot run: ...` issue (while none is open) when `MKT_BOT_LOGIN` is missing or malformed |

`gate-t1.yml` (section 23.4) is the one control workflow whose `pull_request_target` filter is `live/**`, and whose model job runs `gate_t1.py model` under `ROLE=doer` instead of the composite action. `control-check` runs on pull requests into `main` and `live/**`, so `control/check` reaches T1 pull requests; its `app-copy` job posts the App's copy on both (section 23.5). The heartbeat's second schedule, `*/15 * * * *`, is section 24.1: always declared, its runs switched by a variable, so a template sync never changes it. The lane workflows `ship-<slug>.yml` and `undo-<slug>.yml` are not control workflows of this table; section 22 holds them. `tests/integration/test_integration_workflows.py` leaves them out of the 16.1 comparison (`LANE_WORKFLOW`) and checks their secrets against the environment `lane-<slug>`.

`merge-audit.yml` is the tripwire of the owner rules in section 11 (never bypass on a `mkt-bot` pull request; `mkt-bot` never reviews or merges; COMPAT.md rows D70 and D71). Its one no-model job, `audit`, runs when a pull request into `main` closes merged, checks out `main`, takes only the pull request number from the event (through env) and runs `scripts/control/merge_audit.py`, which reads the pull request (author, head branch and SHA, `merged_by`, `merged_at`, merge commit) and its reviews through the REST API. You are `MKT_OWNER_LOGIN`, or the repository owner of `GITHUB_REPOSITORY` while it is unset; logins compare without case. Five rules, each with its own page:

1. Unapproved merge, `page: machine-account PR #<n> merged without your approval`. A machine-account pull request is one authored by `MKT_BOT_LOGIN` or from a `claude/` head branch and not by you, or (milestone M1) one that holds a commit by the machine account, yours included: of the commits `GET /repos/{r}/pulls/{n}/commits` lists, one whose author or committer login is `MKT_BOT_LOGIN`, or whose git author or committer address is Anthropic's noreply address, the one a Claude Code cloud session's commits carry (`merge_audit.CLOUD_SESSION_EMAILS`) (COMPAT.md row D10; such a session acts as the machine account). The commits are read only when the author and the branch do not already decide; a list shorter than the pull request's `commits` count ends the run red. It passes only when your newest decisive review (`APPROVED`, `CHANGES_REQUESTED` or `DISMISSED`) submitted before `merged_at` is `APPROVED` with `commit_id` equal to the merged head SHA. A pending review, an approval on an older commit, a dismissed one and one submitted after the merge count for nothing. You cannot approve your own pull request, so your own pull request with a machine-account commit always pages; `scripts/owner_merge.sh` refuses to merge one (section 11). Other authors' pull requests from branches outside `claude/` with no such commit are not audited by this rule.
2. A merge by anyone but you (milestone M1). Machine merge, `page: the machine account merged PR #<n>`: `merged_by` is `MKT_BOT_LOGIN`. Other merge, `page: PR #<n> was merged by someone other than you`: `merged_by` is any other login that is not yours, an App included, or cannot be read. The control App's T1 merges go into `live/<slug>` (section 23.7), never into `main`, so this workflow never sees them.
3. Machine review, `page: the machine account reviewed PR #<n>`: a review by `MKT_BOT_LOGIN` in state `APPROVED` or `CHANGES_REQUESTED`, or `DISMISSED` (GitHub dismisses only those two), submitted at any time. A `COMMENTED` review does not page.
4. Owner-only paths (milestone M1), on every merged pull request: a path of the class owner (`lib.paths.classify` with the active pack: section 3's owner-only list for marketing, the pack's path classes file for eng), a renamed file's old path included, or a file list that GitHub cut. A pull request that is not wholly yours (another author, or a machine-account pull request by rule 1) pages `page: PR #<n> merged owner-only paths that only you change`: an incident, because the check that refuses owner paths was red, skipped or bypassed. Your own pull request pages `page: your PR #<n> changed owner-only paths` only for the sensitive paths (`merge_audit.SENSITIVE`: the workflows, the hooks, `CODEOWNERS`, the pack file, the core and the policies, plus `guardrails.yaml` and `design/**` for marketing, and `scripts/privacy-guard.mjs`, `apps/web/api/**`, `apps/web/pay/**`, the CSP (`csp*.ts`, `_headers`) and the Worker configs for eng); the other owner-only paths go to one issue a day, `digest: owner-only paths your merges changed <YYYY-MM-DD>`, with no label and no @mention, one comment per pull request (marked `<!-- merge-audit-digest-<n> -->`, so a re-run reuses it). Nothing is wrong when you made the change; the page is how you notice a merge made with your sign-in or a token of yours by someone else (build plan 5.5). Two routine shapes are left out, in the marketing pack only (review of template PR #1, finding M1; COMPAT.md item 218): a wake or pause, that is a file entry with status `renamed`, 0 additions and 0 deletions, from `agents-dormant/<id>.md` to `.claude/agents/<id>.md` or back with an id of `design/spec.json` (`lib.paths.agent_rename_id`, the rule `protected-paths` uses), on a `claude/plan/` or `claude/intake/` head branch of this repository, whose blob id (`sha`) is the old file's at the merge base (`GET compare/<base>...<head>`, then `GET contents/<old path>?ref=<merge base>`; a binary edit also shows 0 and 0, and an entry whose blob ids cannot be read counts, with a line on the page that says so); and the weekly scorecard, `ledger/scorecards/<date>.md` added or modified as the pull request's only file, from `control/scorecard/<the same date>` of this repository, authored by `MKT_CONTROL_BOT_LOGIN` (the workflow passes it), with no machine-account commit. Every other owner-only path still counts, next to them or alone. While `MKT_CONTROL_BOT_LOGIN` is not set, the scorecard pages, and the page says why. A page names at most 20 paths, only paths of plain characters (`[A-Za-z0-9._/+-]`), and counts the rest; when a path trips the PII scan of the issue, the page goes out with no path named. Close it with `mine` when the change was yours.
5. Required checks, `page: PR #<n> merged without green required checks`: a required status check of the base branch (`GET rules/branches/<base>`; a context pinned to an app counts only from that app: a commit status pinned to GitHub Actions only when created by `github-actions[bot]`, and pinned to another app only when the newest status of that context created by then, any creator, is a success created by a `<slug>[bot]` login whose app, `GET /apps/<slug>`, has the pinned id; an app that cannot be read counts nothing, except that on HTTP 403 or 404, which an installation token may get for a private App, a creator equal to `MKT_CONTROL_BOT_LOGIN` still counts, with a note; the App's copy of `control/check` counts only when its description ends with " #<n>" of the merged pull request, section 23.5: a copy for another pull request on the same head, or one with no number, does not) had no success on the merged head at `merged_at`: neither the newest check run of that name completed by then nor the newest commit status of that context created by then was a success. When the rules answer 403 or 404 (GitHub Free), the pack's list stands in (eng: `ci`, `privacy-guard`, `eng-paths`, `eng/review`, from GitHub Actions; marketing has none). Rules or results that cannot be read page that they could not be read, and the run ends red (fail closed).

Rules 2 to 5 apply to every pull request into `main`, whoever authored it (yours included) and whoever merged it. On the fallback (COMPAT.md F10) `MKT_BOT_LOGIN` is your login: your merges, reviews and commits are not the machine account's, the machine-account parts of rules 1 to 3 are off, and a merge by any other login still pages. Each page is one issue labelled `page`, assigned to you with an @mention. Rule 1's page names who merged, when, the merge commit, what it means (the review rule was bypassed) and what to do (read the diff; if anything is wrong, open an owner PR that reverts it; never tick the bypass box on a machine-account pull request). The pages of rules 2 and 3 name the author, who merged and when, the merge and head commits and, for rule 3, each of the machine account's reviews (state, time and commit; at most 10 listed); what it means (the machine account approved or merged, which no agent may ever do; if you did it from a browser window signed in as the machine account, sign out of it there and in every browser; if you did not, rotate the machine account's password, revoke its sessions and tokens and examine its security log); and what to do with the merged change (read the diff and the head commit's checks; if anything is wrong, revert it by an owner PR merged with `scripts/owner_merge.sh`). On your own pull request, rule 3's page for an approval submitted before the merge adds that GitHub counted it as the required review (row D71). One issue per pull request and rule: the script lists the issues updated since the merge once, and an issue with the same title, open or closed, is reused, so a re-run opens none. The issues name the pull request number, logins, times, review states and commit SHAs (and, for rule 4, plain paths), never the pull request's title, body or branch name, a commit message or a review's text. The job has permissions `contents: read`, `pull-requests: read`, `issues: write`, `checks: read`, `statuses: read`, `timeout-minutes: 5`, no secret, environment, App token or model, and no concurrency group (a pending run that a later merge cancelled would be a merge nobody audited). Exit 0 audited, 1 the audit cannot run (16.2), 2 a GitHub error: an unreadable pull request, review, commit or file list, unreadable required checks, a commit list cut short, or a page or digest that could not open (the rules it could still check have paged).

Cron times are UTC. GitHub may start a scheduled run late under load; the heartbeat measures what it sees, and the sweep scans from its watermark, so a late or failed run leaves nothing unscanned.

Every control workflow except `kill` and `merge-audit` waits for the switch `MKT_CONTROL_ENABLED` (16.2). Every job that reads a secret declares the Actions environment `control` (16.2), or `lane-<slug>` in a lane workflow (section 22.8) and in the heartbeat's `lower` job, whose matrix job for a lane declares that lane's environment (section 24.5); the other jobs reference no secret.

Concurrency: `control-check` has one group per pull request (a new event cancels the run in progress; `closed` has its own group). `control-premortem` puts only a `plan` label run in the pull request's group, so another label cannot cancel the review. `trust` sets its group on the `apply` job (only a merged promotion pull request joins) with `queue: max`, and `kill` uses `queue: max`, so a pending run waits instead of being cancelled.

The sweep's window: inputs/untrusted/ files and memory/ diffs merged after the watermark commit (`control/state.json` `sweep.main_sha`), and untrusted files on open `claude/` pull request heads whose last commit touching them is at most 6 hours older than `sweep.scanned_at`. With no usable watermark, the last 48 hours. The apply job moves the watermark to the scan's main commit and time only when the scan covered everything, the model verdict (when needed) was valid, and every other write succeeded. T2 pull requests for the 72-hour and 24-hour rules are those labelled `T2` and `claude/` pull requests with neither `T2` nor `T3`; the 24-hour rule also reads the pull requests closed since the last sweep. A freeze or demotion must rest on the scan: its agent is named in the agents of an injection hit, a T0 sample item or an `integrity` pull request; a lane freeze needs a hit or `integrity` pull request that names no agent.

The scan also runs the monthly scope audit (16.9) on the first sweep of each calendar month from week 7. A dispatch with `scope_audit` set runs it at once, before week 7 or a second time in a month.

`pull_request_target` runs the workflow file and the check code from `main`, so a pull request cannot rewrite the job that holds the API key. No job ever runs code from the pull request: `precheck` reads the PR's files with `git show` from the fetched head and writes them into a review bundle (16.3). The three no-model required checks of section 11 stay on `pull_request`.

### 16.2 Tokens, secrets and variables

| Name | Kind | Used by |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | secret of the Actions environment `control` | model jobs only (the Console workspace key with the monthly spend limit) |
| `MKT_CONTROL_APP_CLIENT_ID`, `MKT_CONTROL_APP_PRIVATE_KEY` | secrets of the Actions environment `control`, with copies in each `lane-<slug>` (section 22.8) | no-model jobs that write `control-state` or open the scorecard PR: the `client-id` (the App's Client ID, not its numeric App ID) and `private-key` inputs of `actions/create-github-app-token@v3` |
| `GITHUB_TOKEN` | automatic | statuses, comments, labels, closing PRs; `contents: read` in model jobs (the kill-switch hook reads `control/kill.yaml` with it); `contents: read` in `agents-drift`, which reads `control/trust.yaml` on `control-state`; `pull-requests: read` in `mandate-check`, which reads the pull request and its commits (section 29.2) |
| `MKT_CONTROL_ENABLED` | variable; exactly `true` turns the control plane on, anything else (unset included) leaves it off | every control workflow but `kill` (the switch, below); `agents-drift` reads `control/trust.yaml` only while it is on and uses the seed levels while it is off (the check is never skipped) |
| `MKT_OWNER_LOGIN` | variable | pages, the 72-hour rule, overturn reasons; the scheduled workflows stop red when the switch is on and it is unset; `merge-audit`: whose approval counts and who is paged (unset: the repository owner; set but not a GitHub login: the audit cannot run); `mandate-check`: whose commits may change the mandate (unset: the repository owner; set but not a GitHub login: the rule fails; section 29.2) |
| `MKT_BOT_LOGIN` | variable, required, no default: the machine account's login, such as `anilalong-mkt-bot` (COMPAT.md row D2; your own login on the fallback, COMPAT.md F10); set on Day 0 | `edited` on merge, run counting, the machine-account pull requests, merges and reviews `merge-audit` checks (from Day 0), and, while `MKT_OWNER_LOGIN` is unset, the sweep's 24-hour rule and the promotion merger check; unset, empty or not a GitHub login, the jobs that read it stop red (below) |
| `MKT_CONTROL_BOT_LOGIN` | variable (the App's bot login `<app slug>[bot]`, such as `mkt-control-anilalong[bot]`, COMPAT.md row D2); set in Phase 1 week 2 ([runbooks/phase1.md](../runbooks/phase1.md); `merge-audit` pages the weekly scorecard while it is unset), required for T1 | `trust.yml`: the scorecard PR's author and commits must be this login; unset, any `[bot]` login other than `github-actions[bot]` passes. `merge-audit.yml` (rule 4, 16.1): the weekly scorecard pages unless this login authored it. T1 (section 23): the gate, `t1_merge.py`, `ship.py` and `t1_digest.py` trust a `gate/t1` or `control/check` status on a T1 head only when this login created it, and `ship.py` requires it as the T1 merger; unset, nothing on `live/<slug>` is reviewed, merged or shipped. `control-check` `precheck` (16.5): the overturn history counts only `control/check` statuses this login created; unset or not an App bot login, no overturn passes |
| `MKT_TZ` | variable | run dates, as in section 1 |
| `ANALYTICS_VENDOR` | variable, no default: `posthog` or `cloudflare`, the same value as the doer environment's `ANALYTICS_VENDOR` (section 10, "Analytics reads"); set on Day 0 | `control-sweep` `scan`: the monthly scope audit names the host `scripts/analytics.sh` reaches (16.9); unset or another value, it names both vendors' hosts. Nothing else reads it |
| `MKT_DAILY_RUN_CEILING` | variable, default `12` | heartbeat |
| `MKT_CEILING_ENFORCE` | variable, `kill` (default) or `page` | heartbeat |
| `MKT_GUARDRAILS_MODE` | variable, default `dry-run` (or `live`) | heartbeat: the numeric guardrails' inputs and whether `lower.py` gets `--dry-run` (section 24.1) |
| `MKT_REVIEW_ENABLED` | variable, no default; exactly `true` makes the heartbeat count the `review` row of `expected:` | heartbeat (section 27.2): a product sets it when its Review routine exists |
| `MKT_PLAN_ENABLED` | variable, no default; exactly `true` makes the heartbeat count the `plan` row of `expected:` | heartbeat (section 29.5): a product sets it when its Plan routine exists |
| `MKT_GUARDRAILS_15MIN` | variable, no default; exactly `true` lets the heartbeat's `*/15 * * * *` schedule run | heartbeat (section 24.1): the check job's `if` skips a run of that schedule without a runner while it is off; `heartbeat.py check` stops a case variant red |
| `MKT_GUARDRAILS_LOWER` | variable, no default; exactly `true` lets the heartbeat's `lower` job start (G4b, section 24.5) | heartbeat: the check step (`lower.py run` defers a vendor lane's pause to the job only while it is `true`), the planner step and the `lower` job, which re-checks it exactly; a case variant such as `TRUE` stops the planner step red |
| `MKT_LANE_<SLUG>_ENABLED`, `MKT_LANE_<SLUG>_T1`, `MKT_LANE_<SLUG>_KEY` | the lane's names (section 22.8): two variables with no default, exactly `true` is on; the key a secret of `lane-<slug>` | the lane workflows; `gate-t1` reads the two switches through `LANE_VARS` (`toJSON(vars)`, section 23.1). The names test accepts names of this pattern (`LANE_NAME`) |
| `MKT_CLAUDE_VERSION` | variable, default `2.1.296` | model jobs |
| `MKT_CONTROL_MODEL` | variable, default `sonnet` | model jobs |

Model limits, one set per model job, read only by `scripts/control/limits.py` (below). The defaults are the values the workflows had before the variables existed.

| Name | Kind | Model job |
| --- | --- | --- |
| `MKT_CHECK_MAX_TURNS` | variable, default `40`, at most 60 | `control-check` `review` |
| `MKT_CHECK_MAX_BUDGET_USD` | variable, default `2.00`, at most 5.00 | `control-check` `review` |
| `MKT_CHECK_TIMEOUT_MINUTES` | variable, default `20`, at most 45 | `control-check` `review` |
| `MKT_PREMORTEM_MAX_TURNS` | variable, default `20`, at most 60 | `control-premortem` `review` |
| `MKT_PREMORTEM_MAX_BUDGET_USD` | variable, default `1.00`, at most 5.00 | `control-premortem` `review` |
| `MKT_PREMORTEM_TIMEOUT_MINUTES` | variable, default `15`, at most 45 | `control-premortem` `review` |
| `MKT_SWEEP_MAX_TURNS` | variable, default `40`, at most 60 | `control-sweep` `review` |
| `MKT_SWEEP_MAX_BUDGET_USD` | variable, default `3.00`, at most 5.00 | `control-sweep` `review` |
| `MKT_SWEEP_TIMEOUT_MINUTES` | variable, default `30`, at most 45 | `control-sweep` `review` |
| `MKT_SCORECARD_MAX_TURNS` | variable, default `40`, at most 60 | `scorecard` `score` |
| `MKT_SCORECARD_MAX_BUDGET_USD` | variable, default `3.00`, at most 5.00 | `scorecard` `score` |
| `MKT_SCORECARD_TIMEOUT_MINUTES` | variable, default `30`, at most 45 | `scorecard` `score` |

**The environment `control`.** The three secrets are secrets of the Actions environment `control`, never repository secrets. Its deployment branches and tags setting is "Selected branches and tags" with one branch rule, `main`. GitHub matches that rule against the run's `GITHUB_REF` and gives a job the environment's secrets only when the job declares the environment and the rule passes. Why: the machine account (`mkt-bot` in this file; its real login is `MKT_BOT_LOGIN`, COMPAT.md row D2) has write access, and a repository secret is readable by any workflow file on any branch a writer can push, for example a `push` or `workflow_dispatch` workflow on a `claude/` branch (`GITHUB_REF` is that branch) or a `pull_request` run (`refs/pull/<n>/merge`). Behind the environment such a job fails the branch rule and never sees a secret. The control workflows pass it: `pull_request_target` and `schedule` run with `GITHUB_REF` set to the default branch, `main`, and a `workflow_dispatch` from `main` runs with `refs/heads/main` (`kill.yml` also refuses any other ref in its first step). Every job that reads one of the three secrets declares `environment: control`; no other job declares it or references a secret. A lane's jobs read its key and copies of the two App secrets from their own environment `lane-<slug>`, with the same branch rule `main` (and `live/<slug>` once T1 is on, section 22.8); so does the heartbeat's `lower` job, one matrix job per lane, each in the environment of the lane it pauses on (section 24.5). Running a workflow that names an environment that does not exist creates it with no rules and no secrets, so you create it by hand before you add the secrets ([runbooks/day0.md](../runbooks/day0.md) step 4, [runbooks/phase1.md](../runbooks/phase1.md) week 2 step 1). Environment secrets in a private repository need GitHub Pro, Team or Enterprise (the rulesets need that plan already, COMPAT.md F11). Each environment job creates a deployment record in the environment's history. COMPAT.md row D36 confirms on GitHub that a `pull_request_target` job gets the secrets.

**The switch `MKT_CONTROL_ENABLED`.** Exactly `true` (lowercase, nothing around it) turns the control plane on. You set it in week 2, after the environment holds the three secrets. While it is anything else:

- `control-sweep`, `scorecard`, `heartbeat`: every job is skipped without a runner. The first job's `if: vars.MKT_CONTROL_ENABLED == 'true'` is false and every later job needs it, so a scheduled or dispatched run shows as skipped in the Actions tab, prints nothing and bills no runner minutes (the hourly heartbeat included).
- `control-check`: `precheck` runs. A pull request from a `claude/` branch of this repository gets `control/check` failure "control plane not enabled yet"; an owner PR keeps success "not applicable (owner PR)"; a fork keeps its `fork-pr` block (the fork rule runs first). The precheck output `enabled` is `false`, so `review` (the model) and `ledger` (the App token) never start. After you turn the switch on, push or re-run `control-check` on each open agent PR to replace that failure.
- `control-premortem` and `trust`: nothing runs.
- `kill` is not gated: it is the emergency path. Its jobs mint the App token from the environment, so the dispatch works from week 2, once the environment holds the App secrets. Before then the kill path is the manual commit of a row to `control/kill.yaml` on `control-state` ([runbooks/kill.md](../runbooks/kill.md), manual fallback).
- `merge-audit` is not gated: it is the tripwire of section 11 and needs no secret, environment, App token or model, so it audits every merge into `main` from Day 0 (16.1).

GitHub's `==` ignores case, so a job-level `if: vars.MKT_CONTROL_ENABLED == 'true'` (which saves a runner while the switch is off) also passes `TRUE`. The exact test is `scripts/control/switch.py`: `precheck.py` calls it, and the first step of the first job of every other gated workflow runs `switch.py require` (with `--owner` in the three scheduled workflows, which also need `MKT_OWNER_LOGIN`). That step stops the job red, before any secret is used, on a case variant such as `TRUE` that passed the `if`. The same script's `require-var MKT_BOT_LOGIN` is the step after it in the jobs that pass the machine account's login to a script (`control-check` `ledger`, `control-sweep` `scan`, `trust` `apply`), and stops them red while the login is missing or malformed; the heartbeat and `merge-audit` have no such step (below).

**The machine account login `MKT_BOT_LOGIN`.** Required, with no default: the design's name for the machine account, `mkt-bot`, is a real GitHub account owned by someone else (checked 2026-10-19), so no script or workflow falls back to any login. While the variable had a default, a forgotten variable trusted a stranger's login: its commits counted as unedited agent work, its pull requests as the machine account's runs, and with `MKT_OWNER_LOGIN` unset the sweep and the promotion guard told the owner from the machine account by that login. A value counts only when it is a GitHub user login: letters, digits and single hyphens, no hyphen at either end, at most 39 characters, white space around it ignored (`switch.valid_login`; an App's `<slug>[bot]` login is not one). The comparison with a pull request's author, merger or commit author ignores case. Every error names the variable, never its value, which could hold a workflow command.

- `control-check` `ledger`, `control-sweep` `scan`, `trust` `apply`: the step after the switch step (in `ledger`, the first run step) is `python3 scripts/control/switch.py require-var MKT_BOT_LOGIN`, which stops the job red, before any read and before the App token, with one `::error::` line. Behind it, the scripts fail closed on their own: `ledger_check.py collect` exits 2 and writes no line when a merged line is due (block and overturned lines do not read the variable); `sweep_scan.py` exits 2 before any read; `trust_apply.py` refuses (exit 1) before any read.
- `heartbeat` `check`: no such step, so a forgotten variable never silences a page. `heartbeat.py check` records an error naming it, counts no pull request as the machine account's (`runs.<date>.prs` is not written), runs every other check and page, and `apply` then exits 2, so the run shows red.
- `merge-audit` `audit`: no such step either, so a forgotten variable is paged, not silent. `merge_audit.py` reads no pull request, opens one issue `page: merge audit cannot run: MKT_BOT_LOGIN is not set` (or `is not a GitHub login`) while none with that title is open, assigned to you, and exits 1, so the run shows red. Once you set the variable, re-run the red runs: each audits its merge.
- Library calls: `sweep_scan.scan()` raises `ScanError` without a valid login; with neither `MKT_OWNER_LOGIN` nor `MKT_BOT_LOGIN`, `sweep_scan._is_owner` counts nobody as the owner (the 24-hour rule records the miss) and `trust_apply.check_pull_request` refuses.

You set it on Day 0 ([runbooks/day0.md](../runbooks/day0.md) step 2) to the machine account's login; [runbooks/phase1.md](../runbooks/phase1.md) week 2 step 2 checks it. `MKT_CONTROL_BOT_LOGIN` is an App's bot login (`<slug>[bot]`), so `require-var` does not apply to it: the T1 scripts check its shape themselves (`gate_t1.control_bot`).

**Model limits.** The no-model job before each model job (`precheck`, `prepare`, `scan`, `collect`) runs `scripts/control/limits.py <check|premortem|sweep|scorecard>` with that job's three variables in its environment. An unset or empty variable takes the default. A value that is not a plain positive number (a whole number for turns and minutes, at most two decimals for USD) takes the default with a warning; a value above the hard ceiling (60 turns, 5.00 USD, 45 minutes) is clamped to it with a warning. A warning names the variable, never its value. The script's step outputs become job outputs, and the model job passes them to the composite action as `max-turns`, `max-budget-usd` and `timeout-seconds`; no variable is ever interpolated into a run line. `scripts/control/run_model.sh` refuses anything above the same ceilings. Each model job's `timeout-minutes` is 55: the 45-minute ceiling plus 10 minutes for setup and the artifact upload.

Every job declares its own minimal `permissions`. Model jobs get `contents: read` and `pull-requests: read` only. A pull request opened with `GITHUB_TOKEN` starts no workflows, so the scorecard PR is opened with the `mkt-control` App token; otherwise its required checks would never report.

### 16.3 Model jobs

One composite action, `.github/actions/control-model/action.yml`, runs every model job of the control agents (the `gate-t1` review runs a doer agent file through its own runner under `ROLE=doer`, section 23.6):

1. The caller has checked out `main` (never the PR head).
2. `scripts/fetch_control_memory.sh` fills `.mkt/control-memory/`.
3. `scripts/control/render_prompt.py` renders `.github/control/prompts/<name>.md` with the job's inputs into `.mkt/control/prompt.md`.
4. It installs `@anthropic-ai/claude-code@${MKT_CLAUDE_VERSION}` and runs `claude -p` with the prompt on stdin, `--setting-sources project`, `--permission-mode dontAsk`, `--allowedTools "Read,Grep,Glob,Agent,Write"`, `--model`, `--max-turns`, `--max-budget-usd` and `--output-format json`, with `ROLE=control`, `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`, `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1`, `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`, `ANTHROPIC_API_KEY` and `GH_TOKEN` (read-only). The turns, the budget and the run's timeout come from `scripts/control/limits.py` (16.2). The job declares the environment `control` and has `timeout-minutes: 55`.
5. It uploads `.mkt/control/` as an artifact for the next job.

The main session of a model job calls the control agents named in its prompt as subagents (Agent tool, `subagent_type` = the control id). Under `ROLE=control` the `PreToolUse` Agent rule allows only control agent types that exist in `.claude/agents/`, with the same file on `main` (section 9). The session writes exactly one file, `.mkt/control/<name>.json`.

Deviation from the roadmap, recorded in `COMPAT.md`: the roadmap names `claude-code-action@v1`. The model jobs run the same CLI directly because the hooks are proven to load in `claude -p` (Before Day 0 live check), the JSON result is parsed without the action's output conventions, and the version is pinned in one variable. `claude-code-action@v1` stays the documented alternative.

Review bundle (`scripts/control/bundle.py`): for each file the pull request adds or modifies, `.mkt/control/bundle/<n>.txt` holds the head version's text (binary files and files over 200 KB are listed but not copied), and `.mkt/control/bundle/manifest.json` maps `n` to `path`, `status` and size. Files named `CLAUDE.md` and anything under `.claude/` are copied as plain numbered text like everything else, so no project configuration from the pull request is ever loaded.

Report bundle (`precheck.report_bundle`, section 27.3): for a pull request with a business review, `.mkt/control/report/` holds each review as `r<n>.txt`, each file a number line names as `s<n>.txt`, and `manifest.json` with the number lines. The `report` job of `control-check` reads it.

### 16.4 Verdict files

All verdict files are JSON objects validated by `scripts/control/verdict.py` before any no-model job acts on them. A missing or invalid file is a `block` with the finding `rule: no-verdict` (fail closed). Free text fields are at most 300 characters, pass the PII scan, and never quote text from `inputs/untrusted/`. They hold no URL (`://`, `www.`), markdown link or image, HTML tag or @mention, and no secret-shaped string (key prefixes such as `sk-ant-`, `ghs_`, `github_pat_`, `-----BEGIN`, or a long mixed-case alphanumeric, hex or padded base64 run); a path field gets the secret check too. Where model text is posted (the sweep comment, the pre-mortem comment, the scorecard file, the control-check comment), each piece is an inert code span.

`control-check.json`:

```json
{"pr": 12, "head_sha": "<40 hex>", "verdict": "pass", "recomputed_tier": "T2",
 "instruction_found": false,
 "controls": [{"control": "claims_fact_checker", "verdict": "pass", "findings": []}],
 "findings": [{"control": "compliance_policy_reviewer", "rule": "unapproved-claim", "severity": "block",
               "file": "drafts/hero.md", "line": 4, "note": "claim C-?? not on the sheet"}]}
```

`verdict` is `pass` or `block`; a finding's `severity` is `block` or `warn`; `controls` lists each control that ran (`budget_controller` only when the brief's `budget_cap` names money above zero).

`control-check.json` may also carry `freezes`, a list with the shape and checks of `sweep.json`'s (below): `{"scope": "lane" | "agent", "target", "control", "reason"}`, at most 50; `reason` is a free text field. Absent means an empty list; `verdict.py` always returns it in the normalized verdict (but not in the no-verdict object), and a freeze changes nothing about `verdict`. A `freezes` key inside a `controls` entry is an unknown key, so the file is a no-verdict block. Which proposal becomes a row is decided by `scripts/control/freeze_commit.py` (section 23.9).

`premortem.json`: `{"pr": 12, "failure_modes": [{"mode": "...", "early_signal": "...", "prevention": "..."}]}`, exactly three.

`gate-t1.json` (section 23.6) is validated by `gate_t1.validate_verdict` with `verdict.py`'s free-text checker; it is not a `verdict.py` kind, because the gate's reviewer runs as a doer, not as a control.

`sweep.json`: `{"freezes": [{"scope": "lane|agent", "target": "...", "control": "...", "reason": "..."}], "demotions": [{"agent": "...", "control": "agent_evaluator", "reason": "..."}], "comments": [{"pr": 12, "body": "..."}]}`.

`scorecard.json`: `{"week": "2026-w43", "accuracy": [{"card": "B-2026w43-01", "agent": "content_writer", "score": 0-100, "note": "..."}]}`: agent_evaluator's judgement of "Accuracy and truth" for each output in the week's sample (16.10), exactly one item per sampled output and no other, `agent` equal to the card's agent, `note` a free text field. It holds no score of its own and no proposal. `verdict.py` checks the shape, the week and, given the sample from `scores.json` (`expect["sample"]`), that the items are exactly the sample with its agents; `scripts/scorecard.py` (`validate_judgement`) calls it with the sample, and `scorecard_publish.py` passes the text of `inputs/untrusted/` in the main checkout as the corpus a note may not quote, like every other publisher. A missing or invalid file is "no judgement" (rule `no-verdict`), which holds every promotion and changes nothing else.

`report.json` (section 27.3): `{"pr": 12, "head_sha": "<40 hex>", "lines": [{"report": "wbr-2026-12-28", "line": 7, "status": "verified|not_verified|disagree", "note": "..."}]}`, one item for each number line of the business reviews in the pull request and no other; `note` is a free text field, required unless the status is `verified`. A missing or invalid file is no verdict: the control note says that no number is verified, and `control/check` is not changed by it.

No-model jobs re-check every proposal against the ladder (section 16.6) and drop any that fail, with a note. The scorecard's proposals come from the computed totals (16.10), not from a model.

### 16.5 control-check rules

- The fork rule runs first: a head in another repository, or in a repository GitHub no longer names (`head.repo` null, a deleted fork), is a block (`fork-pr`), whatever the branch is called.
- A pull request from a branch of this repository outside `claude/`: `control/check` success, "not applicable (owner PR)". No model runs.
- Label `overturned` present, added by `MKT_OWNER_LOGIN` (by anyone while the variable is unset), for this head commit: success, "overturned by owner". It is for this head when the run is your `labeled` event for `overturned` and the head carries a `control/check` failure (an overturn passes a block), or when the head already carries the "overturned by owner" success; both statuses count only when the `mkt-control` App created them for this pull request (`MKT_CONTROL_BOT_LOGIN`, the copies of the `app-copy` job, whose descriptions end with " #<pr>", section 23.5), and while that variable is unset or not an App bot login no overturn passes (a note says so). A status by `github-actions[bot]` never counts: any workflow's `GITHUB_TOKEN` posts as that login. A later push is not covered: the full check runs, with the warning `overturn-stale`; remove the label and add it again to overturn the new head. Comment first (`overturned: <one-line reason>`), then add the label. The `ledger` job appends one line per pull request, control and head to `control/ledger/controls.md`: `head <short sha>: ` and the reason from your newest PR comment that starts with `overturned:` (at most 140 characters, PII-scanned); when that line says "no reason given", a later run on the same head that finds the comment appends one more line with it.
- `precheck` posts `pending` first, then runs the deterministic checks: every changed card validates; no changed text file fails the PII scan; an added or changed file under `drafts/`, `actions/`, `memory/`, `briefs/`, `plan/`, `cards/` or `inputs/` that is not a regular file of NUL-free UTF-8 text is a block (`binary-in-text-path`), because the PII and claim rules could not read it; any `inputs/untrusted/*.flag` in the PR sets `instruction_found`; a changed card that cites a file under `inputs/untrusted/` the head commit does not hold is a block (`untrusted-source-missing`), because its `.flag` could reach neither this check nor the sweep; a changed card whose `agent` is not the owner of the brief it names is a block (`card-owner`, section 3); the tier is recomputed from each card with the router of `scripts/route.sh --tier-floor <brief tier> --card <card>` (the brief tier is the higher of the head's and the base's), and a recomputed tier above the PR's `T2`/`T3` label (no label counts as `T2`) is a block; claim ids (`C-` followed by digits) used in drafts and prepared actions must exist on the Approved Claims Sheet, unexpired and not withdrawn. A deterministic block posts `failure` and skips the model. The same run writes the pull request's work class into `precheck.json` as `work_class` (section 29.4); the class changes no mode, status or finding.
- Otherwise the model job reviews the bundle and `post` sets `success` or `failure` with a description of at most 140 characters, and upserts one comment marked `<!-- control-check -->`.
- A pull request with a business review, or labelled `report`, has two more precheck rules by measurement_integrity_auditor, `report-invalid` and `report-scope`, and after a precheck without a block the jobs `report` and `report-note`, which write the control note on `control-state` and never change `control/check` (section 27.3).
- On merge, `ledger` appends `merged` with `edited=true` when any commit in the pull request was authored by someone other than `MKT_BOT_LOGIN`, else `edited=false`. GitHub's Update branch makes a merge commit authored by whoever presses it, so a pull request you update from `main` (to be reworked or refreshed after a merge to a hook or owner path, COMPAT.md items 219 and 220) records `edited=true` and counts neither as first-pass nor as unedited. `MKT_BOT_LOGIN` has no default: while it is unset, empty or not a GitHub login the job stops red and writes no line (16.2); a rerun after you set it writes the line once. (The roadmap's "merge tree equals the bot's last tree" changes whenever `main` moves; authorship does not.)
- After a model block (`post`'s verdict `block`), the `ledger` job also runs the freeze path of section 23.9: `freeze_commit.py plan` (no token) decides which proposed lane freezes stand, and `freeze_commit.py commit` (the App token) writes them. Its first run step, `switch.py require-var MKT_BOT_LOGIN`, stops the job red before any read or token while `MKT_BOT_LOGIN` is unset, empty or not a GitHub login.
- The 4-hour SLA: the heartbeat pages for any open `claude/` pull request into `main` whose newest `control/check` is missing, `pending` or `error` more than 4 hours after the current check started: the oldest status of the newest unbroken run of `pending` and `error` statuses, or, with no status, the later of the pull request's creation and its head commit's time. The Friday scorecard measures the SLA from the later of the pull request's creation and its head commit's time to the first `success` or `failure`; an `error` is not a result (the head stays open, then missed) and not a failure. The overall false-block rate (7 and 28 days) is overturned pull requests over pull requests with a block line, from the ledger, and `ledger/scorecards/<date>.md` carries these gate numbers.

### 16.6 Ladder rules the no-model jobs enforce

- Promotion to L1: 10 consecutive first-pass outputs over at least 2 weeks and a scorecard of 80 or more. A first-pass output is a merged `claude/` pull request with no block line. A pull request closed unmerged with the label `stale` or by STOP ALL (a `stop-all-closed` line) is not a gate result: it neither counts nor breaks the streak. Any other unmerged close breaks it.
- Promotion to L2: 4 weeks at L1, 85 percent of T2 PRs merged unedited, forecast error under 30 percent, a scorecard of 80 or more, zero guardrail breaches, and your merge of the promotion PR. Forecast error comes from the scorecard's "Forecast accuracy" dimension; the producer profile has none, so for producer agents that rule does not apply. `scripts/scorecard.py` computes "Forecast accuracy" as 100 x (1 - forecast error) (16.10); when it is n/a the forecast error is not measured and the L2 rule refuses.
- A blind rerun pull request (section 20) is not a gate result: merged or closed, it neither counts toward nor breaks the L1 streak, it is not an output for the unedited share or the first-pass gate rate, and its rerun card is not an output of the week for the per-output dimensions. It replays an output that already counted. A block line on it still counts against Accuracy and truth. A pull request is a rerun only when its branch is `claude/rerun/<date>/<brief_id>` and it changes nothing outside that brief's rerun scope (section 3); `scorecard_collect.py` counts any other `claude/rerun/` pull request, or one whose head it cannot read, as an ordinary gate result.
- The L0 clock runs from `first_wake` in `control/trust.yaml`. For an awake doer without one, the scorecard uses the date of the first-parent commit on `main` that added `.claude/agents/<id>.md`, and its file asks you to run `scripts/set_first_wake.sh`.
- A promotion moves one level at a time and is written only by `trust.yml` after your merge.
- The scorecard proposes, from the computed totals (16.10), a promotion for every doer the rules above allow, and a demotion one level down for every doer whose total is under 60. Only a total above the evidence floor counts (`scorecard.evidence`: coverage of at least 60 percent of the profile's weight and, for the default profile, a value for Outcome vs target); below it the file marks the total "insufficient evidence", the promotion is held and the demotion is not written, each with a note. A promotion is also held, with a note in the file, when the week's sample needed a judgement and none is valid, or when agent_evaluator scored one of that agent's sampled outputs more than 10 points below the computed value. A demotion above the floor is never held.
- A demotion moves down one level (floor L0) and is written directly by `control-sweep` (breach) or `scorecard` (score under 60).
- Controls stay at L3 in their lanes; only you change them.

### 16.7 control-state writes

`scripts/control/state_commit.py` is the only writer: it reads a file on `control-state` through the contents API, applies a pure function to its text, and writes it back with the file's `sha` as the precondition, retrying up to 5 times on a 409 or 422 conflict, a 5xx or a lost response (every writer is idempotent, so a retry never doubles a line). Commit messages start with the workflow name. The kill row it writes follows section 7, with `by` set to the workflow name or `owner`.

Phase 4 writers. The lane jobs write `control/ledger/actions.md` through `ship.lane_update`, the same loop with a lane commit message (`ship-<slug>:`, `undo-<slug>:`), because `state_commit.check_message` accepts the control workflows and `owner` only; once it accepts those prefixes, `lane_update` can call `state_commit.update`. `takedown_dispatch.py` writes `takedowns[].dispatched_at` and `workflow` with the message `heartbeat: state.json takedowns dispatched <n>`; `lower.py --ledger` (the check step) and `lower.py job` (the heartbeat's `lower` job) write one `actions.md` line per lower with the message `heartbeat: ledger actions, one line`; `freeze_commit.py commit` (control-check's `ledger` job) writes `control/state.json` `freezes` through `state_commit.update_state_json` with the message `control-check: state.json freeze lane <slug>`, then its freeze lines in one commit `control-check: ledger controls, <n> freeze line(s)`; the heartbeat's `apply` step writes `guardrail_state` in its own commit (section 24.3). `gate-t1`'s `post` job writes one `gate-t1` line in `control/ledger/controls.md` per review with the message `gate-t1: ledger controls, one line` (`gate-t1` is in `control.WORKFLOWS`).

R2 writer. `report_note.py write` (control-check's `report-note` job) creates or replaces `control/reports/<id>.md`, one commit per note, with the message `control-check: report note <id> PR <n>` (section 27.3).

The event names of the two ledgers are in 16.8.

### 16.8 Ledger vocabulary

`control/ledger/controls.md` has the columns time, PR, control, event, edited, reason. Every event name a workflow writes, the script that writes it and the control column:

- `block`: `control-check` (`ledger_check.py`), one line per pull request and blocking control; control: the control that blocked, or `control-check` for a no-verdict block. Reason `rules: <rule ids>; head <short sha>`.
- `overturned`: `control-check` (`ledger_check.py`), one line per pull request, control and head, after your `overturned` label; control: the control whose block you overturned, or `control-check`. Reason `head <short sha>: <your reason>` (16.5).
- `merged`: `control-check` (`ledger_check.py`), once per merged `claude/` pull request; control `control-check`; edited `true` or `false`.
- `sla-miss`: `control-sweep` (`sweep_apply.py`), once ever per pull request (the 24-hour owner rule); control `control-sweep`.
- `no-verdict`: `control-sweep` (`sweep_apply.py`), when the review was needed and left no valid verdict; control `control-sweep`.
- `scope-audit`: `control-sweep` (`sweep_apply.py`), one line per finding of the monthly scope audit (16.9), or one line when it found nothing; control `compliance_policy_reviewer`. Reason `<YYYY-MM> <type> <severity>: <agent> <tool>`, then `: <rule>` when the finding has one and ` (line <n>)` for a registry row; a clean audit reads `<YYYY-MM> clean: 0 findings in <n> registry rows and <n> capabilities`. A line for a month marks that month's audit as done.
- `freeze`: `control-sweep` (`sweep_apply.py`), PR column empty; and `control-check` (`freeze_commit.py`, after a model block), one per pull request and lane, PR column the pull request. Control: the control that proposed it. Reason `agent <id>: <text>` or `lane <slug>: <text>` (`ladder.freeze_reason`, the text at most 140 characters). A lane freeze names no agent, so the scorecard never counts it as a breach (16.10).
- `demotion`: `control-sweep` (`sweep_apply.py`, on a breach; control: the proposing control) and `scorecard` (`scorecard_publish.py`, on a score under 60; control `agent_evaluator`), both through `trust_apply.write_level_change`.
- `promotion`: `trust` (`trust_apply.py`), after your merge of the scorecard pull request; control `agent_evaluator`.
- `stop-all-closed`: `kill` (`stop_all.py ledger`), one per pull request STOP ALL closed; control `chief_of_staff`.
- `stop-all`: `kill` (`stop_all.py ledger`), one per dispatch that added a row; control `chief_of_staff`.
- `gate-t1`: `gate-t1` (`gate_t1.py post`), one per review of a T1 pull request, written before its `gate/t1` status; PR the pull request; control `gate-t1`; reason `<action id> head <12 hex>: pass <n>/10 by <reviewer>`, `...: below 8: <n>/10 by <reviewer>` or `...: no valid verdict from the gate review (fail closed)`. The gate and `t1_merge.py` read the newest line of an action id (section 23.5); the scorecard ignores the event.

No workflow writes a `breach` line in release 1. The scorecard reads one when it exists (16.10), so a control's Accuracy and truth is n/a until a writer is added to this list.

Level changes (`promotion`, `demotion`) carry the reason `<agent> L1->L0: <workflow>: <text>`. `heartbeat` and `kill_apply.py` write no ledger line: the heartbeat writes `control/state.json` and its ceiling kill row, and the kill row itself is the record of a dispatch.

`control/ledger/actions.md` has the columns time, action id, lane, agent, PR, merge commit, action_hash, outcome, undo. From Phase 4 `ship-<slug>` and `undo-<slug>` write it, with the outcome vocabulary of section 22.6, and `lower.py` (`run --ledger`, and `job` in the heartbeat's `lower` job) appends budget_controller's lower-only lines (section 23.10). The numeric guardrails read it (g18, g19, section 24).

### 16.9 Monthly scope audit

The Compliance and Policy Reviewer's monthly audit of the tool access registry (design `hitl.toolScopes`: "compliance_policy_reviewer audits it monthly. Any grant without a scope is revoked."). `scripts/control/scope_audit.py` runs it without a model in the `scan` job of `control-sweep`. It reads `main` at the scan's commit and `control/trust.yaml` on `control-state`. Built ahead of Phase 2 (roadmap: "The monthly scope audit runs in the sweep from week 7"); your steps for a page: [runbooks/scope-audit.md](../runbooks/scope-audit.md).

When. From week 7 after `day0` (`memory/enable-list.yaml`; week = whole days since `day0` divided by 7), on the first sweep of each calendar month in `MKT_TZ`: the first sweep whose month has no `scope-audit` line in `control/ledger/controls.md`. A late or failed sweep therefore never skips a month. The scan reads `control-state` for the audit only once the week gate passes. The `workflow_dispatch` input `scope_audit` (`FORCE_SCOPE_AUDIT`) runs it regardless of week and month.

What it compares:

| Input | Where | Use |
| --- | --- | --- |
| The registry table | `memory/17-tracking-plan-registry.md` (section 8) | The grants |
| Awake agents and their tools | `.claude/agents/<id>.md`, the `tools:` line (none: every tool) | Who can reach what |
| The main session | `MAIN_SESSION_ROLES` in `scripts/lib/killswitch.py` | It plays chief_of_staff, head_analytics and cmo and holds every tool; a registry row for any awake one of them covers its reach |
| Session scripts | `DOER_SCRIPTS` in `scripts/lib/bash_policy.py` | `analytics.sh` reaches the host of the configured analytics vendor (R, the analytics key or token): `ANALYTICS_HOST` for `posthog`, `api.cloudflare.com` for `cloudflare`, read from the repository variable `ANALYTICS_VENDOR` that the scan step passes (`--analytics-vendor` on the command line; unset or unknown: both hosts, and the result's `analytics_vendor` is empty). One registry row for `scripts/analytics.sh` covers either host; `fetch_untrusted.sh` reaches third-party hosts (R, no key) while `scripts/fetch_untrusted.py` refuses every host that carries a network secret (`SECRET_HOSTS` `api.cloudflare.com` and `api.github.com`, `SECRET_HOST_VARS` `ANALYTICS_HOST`, called from `check_url`; `scope_audit.fetch_guarded`), and otherwise those hosts too, with their secret (`FETCH_UNGUARDED`); `card.sh`, `fetch_control_memory.sh`, `lock.sh`, `open_pr.sh` call the GitHub API of this repository (`PLATFORM_SCRIPTS`: the platform, no row); `day0.sh`, `route.sh`, `wake.sh` stay local (`LOCAL_SCRIPTS`) while neither their text, the `scripts/*.py` they run, nor those files' direct `scripts/lib` imports name `curl`, `wget`, a URL or a socket library. A script on none of the three lists reaches an external host the audit cannot name (fail closed) |
| The hook allowlist | `ALLOWED_TOOLS`, `MCP_ALLOWED` in `.claude/hooks/hooks.py` | A tool outside them reaches nothing |
| The deny list | `permissions.deny` in `.claude/settings.json` | A bare tool name, `mcp__<server>`, `mcp__<server>__*` or `mcp__<server>__<tool>` removes the tool in every mode. The audit skips a rule with a glob in the server name (such as `mcp__*`, decision M11): it never counts a tool as removed by a glob, so the reach it reports can only be too wide |
| Design scopes | `design/spec.json` agents' `tools` | The scopes each agent may hold |
| Levels and lanes | `control/trust.yaml` | WL and spend need lanes |

Findings:

| Type | Severity | Rule | When |
| --- | --- | --- | --- |
| `no-scope` | block | `missing`, `unknown-scope` | A row with no scope, or a scope that is not `R`, `WD`, `WL`, `WL internal` or `spend` |
| `scope-too-wide` | block | `level-wl` | `WL` without a lane, or on a lane the agent does not hold at L2 or L3 (L0 and L1 hold R or WD only) |
| `scope-too-wide` | block | `spend-lower-only` | `spend` for any agent but budget_controller at L3 holding `lower=L3` |
| `scope-too-wide` | block | `always-human` | `WL` on pricing, payments, store submission or legal text |
| `scope-too-wide` | block | `denied-in-settings` | A grant of a tool the deny list removes |
| `scope-too-wide` | block | `design` | A scope the agent's design tools never give it (`WL internal` is open to every agent) |
| `sleeping-agent` | warn | `asleep`, `unknown-agent` | A row for an agent with no file in `.claude/agents/`, or for no agent of the design |
| `unregistered` | block | (none) | A tool a session can reach after the hook allowlist and the deny list, that reaches outside the repository, with no registry row for one of its holders |
| `no-pr` | warn | (none) | A row whose `granted by PR` holds no pull request number |

Outputs. `.mkt/sweep/scope-audit.json` (version 1: month, date, week, complete, errors, registry rows, awake agents, capabilities, blocked tools, findings with ids `SA-01`..., counts, scope_prs, scope_bundles) and `.mkt/sweep/scope-audit.md`, in the `sweep-scan` artifact; the Markdown is also the scan step's summary. `scan.json` holds `scope_audit` (due, ran, forced, reason, month, week, complete, counts, findings, scope_prs, scope_bundles). No registry text leaves the scan: a tool is its key or `line-<n>`, an agent cell that is not an id is `?`.

Incomplete. When the registry, `.claude/settings.json`, the hook constants, `DOER_SCRIPTS` or `control/trust.yaml` cannot be read, the audit is incomplete: its checks fail closed (every agent L0 without lanes, every tool allowed; without the hook constants a session holds `FALLBACK_TOOLS`, Bash and the web tools among them, plus every `mcp__` tool the registry or the deny list names), the errors go to `scan.json` `errors` (the apply job exits 1), and nothing is recorded, so the next sweep runs it again. Without `design/spec.json` it does not run.

Review. The scan names in `scope_prs` the open `claude/` pull requests that change `memory/17-tracking-plan-registry.md`, `.claude/agents/`, `memory/enable-list.yaml`, `.claude/settings.json`, `.claude/hooks/hooks.py`, `scripts/lib/bash_policy.py` or `design/spec.json`. The audit starts the `review` job only when it has findings and `scope_prs` is not empty: the scan writes a review bundle of each of those pull requests (`.mkt/sweep/scope/<pr>/`, `scripts/control/bundle.py`, named in `scope_bundles`), and compliance_policy_reviewer comments on them from the bundle (step 4 of the sweep prompt). It proposes no freeze or demotion for a scope finding. The sweep verdict format (16.4) is unchanged; the findings reach the prompt as `run.scope_audit`.

Apply. The `state` step of `apply` (the `mkt-control` App token, `MKT_OWNER_LOGIN`) acts only on an audit that ran in full:

1. When a finding is a block: one issue labelled `page`, titled `page: scope audit <YYYY-MM>`, assigned to `MKT_OWNER_LOGIN` with an @mention, listing the block findings. An issue labelled `page` with that title already open or closed since the month began is reused. A login that cannot be assigned gets the page without an assignee.
2. Then one `scope-audit` line per finding in `control/ledger/controls.md`, or one `<YYYY-MM> clean` line when there is none (16.8). A line with the same reason in the same month is not written twice.

A page that cannot be opened writes no `scope-audit` line, so the next sweep runs the audit again; the title keeps it to one page a month.

### 16.10 The deterministic scorecard

`scripts/scorecard.py compute` runs in the scorecard `collect` job after `scripts/control/scorecard_collect.py`. Built ahead of Phase 3 (roadmap weeks 10 and 11). Inputs: `.mkt/scorecard/collect.json` and the text of each result card of the week and of its brief, read from git at collect's `main_sha`. Outputs: `scores.json` (ids and numbers only, never card or brief text) in the `scorecard-collect` artifact with `collect.json`, for the publish job; `vars.json` (the values `run` and `sample` of `.github/control/prompts/scorecard.md`: ids and paths, never a computed value) alone in the artifact `scorecard-prompt` (`compute --prompt-out .mkt/scorecard-prompt`); step outputs `sample_size`, `scored`, `controls_scored`. The model job downloads `scorecard-prompt` only, so neither its prompt nor its workspace holds a computed value: it only judges the accuracy sample (16.4), independently of the number it is checked against. `scorecard_publish.py` records the computed values and the judgement in `ledger/scorecards/<date>.md`, flags a difference above 10 points, and makes the proposals of 16.6.

**What collect adds** (ids, numbers and times; no reason or card text): `cards` (card id, path, agent, brief id, status, tier, the time and `MKT_TZ` date of the newest first-parent commit on `main` that changed it, the closed `claude/` pull requests that changed it); `prs` (every closed `claude/` pull request of the 56-day lookback: number, agents, card ids, merged, time, `T2`, rerun, skipped as a `stale` or STOP ALL close or as a rerun (16.6), blocked, edited, short head, card_owner_mismatches); `ledger` (the `block`, `overturned`, `demotion`, `breach`, `no-verdict` and `freeze` lines of the lookback, with a block line's rule ids and the short head of a block or overturned line); `sweep` (whether the `control-state` history is in the checkout, and the times of its commits `control-sweep: state.json sweep watermark`); `control_check.per_pr[].head`. A card that names a brief counts for the brief's owner (the brief on `main`, else at the pull request head), not for the agent the card names; a mismatch is listed in `card_owner_mismatches` and in `errors` (ids only), and `control-check` and `protected-paths` block it before merge (`card-owner`, section 3).

**Profiles.** The profile follows the agent id: `design/spec.json` `performance.scorecardProfiles` names the producer and control agents; every other agent is `default`. The weights are the spec's. The three profiles use ten distinct dimension names: the seven default dimensions plus False-block rate, Detection latency and SLA adherence.

**The week.** collect's window, `now` minus 7 days to `now`. The week's outputs are the result cards with status `done` or `failed` added or changed on `main` in the window, except rerun cards (`<brief_id>-r<n>`, 16.6). A card's pull requests are the closed `claude/` pull requests that changed it. A pull request belongs to the week when it was merged or closed in the window.

**Reading numbers.** ISO dates are removed first. A labelled number is a label, an optional `:`, `=` or `is`, a number (thousands commas allowed) and an optional `%`. Labels: `baseline` or `before`; `result`, `actual` or `after`; `forecast`, `predicted` or `expected` (read from the brief only); `target` or `goal`; `mde`; `sample size`, `sample`, or `n` followed by `:` or `=`. The first match of each label counts. When a brief's `metric_target_mde` has no baseline or target label, its first `A to B` pair (or `A -> B`) gives baseline A and target B. When a card's `metric_before_after` has neither a result nor a forecast label, its first pair gives baseline A and result B; in a pair a `%` on either side applies to both. Values are compared only when they share a unit (all with `%` or all without). Quantities in a `cost` or `budget_cap` section: USD (`$12`, `USD 12`, `12 USD`, `12 dollars`), approval minutes, build minutes, tokens (`40k tokens`), each as `<number> <unit>` or `<unit>: <number>`. A section is filled unless it is empty or `none`, `n/a`, `na`, `tbd`, `unknown` or `-`.

**Doer dimensions.** Each is the mean, rounded to one decimal, over the agent's outputs of the week that give a value; with none it is n/a.

| Dimension | Per output |
| --- | --- |
| Outcome vs target | B the brief's baseline (else the card's), T the brief's target, R the card's result, T ≠ B: 100 x clamp((R - B) / (T - B), 0, 1). When the brief states a target and the card gives no result in the target's unit: 0, not n/a (the card on `main` is the readout, as the on-time check reads it; leaving the number out must not raise the total) |
| Experiment and decision quality | Outputs with a brief on `main`, 25 points for each: the brief's `hypothesis` is filled and holds a digit; its `metric_target_mde` says `observational`, or says A/B (`A/B`, `AB test`, `split test`) and the card's sample size is at least the brief's (above zero when the brief states none); its `kill_rule` is filled and holds a digit, the card's `verdict` starts with supported, refuted or inconclusive, its `next_action` names scale, iterate, kill or hand off, and a refuted verdict does not name scale; the card reached `main` on or before the brief's `deadline` |
| Forecast accuracy | Pre-registered: F the brief's `forecast` and B the brief's baseline, read from the brief as it stood on `main` before the card first reached `main` (the parent of the oldest first-parent commit that changed the card); R the card's result: e = abs(R - F) / abs(F - B), or 0 when F = B = R and 1 when F = B ≠ R; 100 x (1 - min(1, e)). A forecast on the card is never read; with no pre-registered forecast, n/a |
| Cost efficiency | Outputs with a brief: r = the largest used / cap over the quantities in both the card's `cost` and the brief's `budget_cap` (a zero cap: r = 0 when nothing was used, else infinite); 100 x clamp(2 - r, 0, 1) |
| Handoff hygiene | The share of these checks that pass, x 100: status `done` and the card validates (section 6); the on-time check above (only with a brief); `next_action` names an action word and an owner (an agent id, `owner` or `human`); `handoff_to` is none or names an agent id, and names one when `next_action` says hand off |

Two doer dimensions are per agent:

- Accuracy and truth: 0 with one or more violations in the week, 100 with none when the agent had an output or a pull request in the week, else n/a. A violation is a `block` line on one of the agent's pull requests of the week that is an accuracy block (any block by `claims_fact_checker`; a rule among `claim-not-on-sheet`, `claim-expired`, `claim-withdrawn`, `unapproved-claim`, `unsourced-number`, `fabricated-source`, `fabricated-claim`, `fabricated-number`, `instruction-found`; or a rule starting `fabricated-` or `unsourced-`) and has no `overturned` line for the same pull request, control and head; a `demotion` line written by `control-sweep` naming the agent in the week; or a `breach` line naming the agent in the week (reason `agent <id>: <text>`). Per output, for the sample: 0 when one of its pull requests carries such a block, else 100.
- First-pass gate rate: gate results are the agent's pull requests of the week, except stale or STOP ALL closes, `claude/rerun/` pull requests and merged ones without a `merged` ledger line; passes are merged, without a block line, `edited=false`; 100 x passes / gate results.

**Control dimensions.** A control's duty runs in the week: every `control/check` head of collect's `control_check.per_pr` for `claims_fact_checker`, `compliance_policy_reviewer` and `budget_controller` (one status for the three; precheck decides on each head whether the budget review applies), SLA 4 hours from the later of the pull request's creation and its head commit's time to the first `success` or `failure`, a head still inside its SLA without a result not counted; and one daily sweep slot at 07:17 UTC per day of the window for `compliance_policy_reviewer`, `measurement_integrity_auditor` and `agent_evaluator`, met when a `control-sweep: state.json sweep watermark` commit lands on `control-state` within 24 hours after it, missed when none did and 24 hours have passed. Without the `control-state` history in the checkout there are no sweep slots, and the file says so.

| Dimension | Value |
| --- | --- |
| False-block rate | The control's blocks in 28 days from the ledger, rate = overturned / blocked: clamp(100 - 400 x rate, 0, 100), so 10 percent scores 60; n/a without a block |
| Detection latency | Mean over decided duty runs of clamp(100 - 40 x L / SLA, 0, 100), L the hours to the result (to now for a missed run without one), so a run at its SLA scores 60 |
| Accuracy and truth | 0 with a `breach` line naming the control in the week, else n/a: no workflow writes a `breach` line in release 1 (16.8), so a 100 would be unearned and the dimension stays out of the total until a writer exists |
| SLA adherence | 100 x met / (met + missed) |
| Handoff hygiene | 100 x valid / (met + missed): a check head is valid with a result and no `no-verdict` block line for that head; a sweep slot when met and no `no-verdict` line by `control-sweep` falls in its 24 hours |

**Total.** The weighted mean of the dimensions with a value, the profile's weights renormalised over them, from the rounded values, rounded to one decimal; `scores.json` records `used_weights` (summing to 100), `missing` and `coverage` (the share of the profile's weight that had a value). With no value at all the total is n/a, and the ladder treats the agent as having no total.

**Evidence floor.** `scorecard.evidence(row)` (recorded as `sufficient` and `insufficient` in each row, and recomputed by the publish job): a total counts for the ladder only with a coverage of at least `MIN_COVERAGE` 0.6 and, for the default profile, a value for Outcome vs target. Below it the file prints the total with "(insufficient evidence)": no promotion is proposed and no score demotion is written (16.6). Renormalisation alone lets a doer raise its total by leaving low-scoring numbers out, and lets one returned pull request demote an agent.

**Sample.** The week's outputs ordered by sha256 of `<main_sha>:<card id>`; the first ceil(n / 10). The same collect file always gives the same sample, and nobody can know it before the Friday `main` commit exists. `sample[].computed` is the per-output Accuracy and truth above, in `scores.json` only. The prompt gets the card ids, agents, paths and pull requests of the sample, never a computed value, per output or per agent.

**Publish.** `scorecard_publish.py --collect <collect.json> --scores <scores.json> --verdict .mkt/control/scorecard.json` writes, besides the 16.5 gate numbers and the L0 clock notes: the scores table (each dimension's value or n/a with its renormalised weight, total, coverage, "Controls scored this week: n of 5"), the per-output values, and the accuracy check (each sampled output's computed value, the evaluator's score, the difference, match or mismatch, the note as an inert code span, and "Matched: m of n"). Then the 16.6 proposals. `--untrusted-dir` names the `inputs/untrusted/` folder whose text a note may not quote (default: the main checkout's). Exit 1 when the sample needed a judgement and none is valid (the file still goes out with the computed scores and the demotions), 2 on an error, else 0.

The labels the script reads are in the card skill's section table (`metric_before_after`, `cost`) and in `/plan`'s brief fields (`metric_target_mde` with `baseline`, `target`, `forecast`, `MDE`, `sample`; `budget_cap`); a card or brief without them gives n/a for that output, except Outcome vs target, which is 0 when the brief states a target and the card gives no result.

## 17. Usage ledger and the week-4 decision

Phase 2 (roadmap: "Week 4 decision PR: the plan tier (Pro or Max) and the model mix, read from `ledger/usage.md`"). Your steps: [runbooks/phase2.md](../runbooks/phase2.md), "Week 4: the decision PR".

`ledger/usage.md` (owner file, changed by owner PRs) holds two tables, read by `scripts/usage_report.sh`:

- `## Routine runs`: `| date | routine | model | meter before | meter after | notes |`. `date` is `YYYY-MM-DD`; `routine` is `sense`, `make`, `review`, `retro`, `smoke`, or `plan` for the Plan routine and for your own `/plan` session; `model` is `sonnet`, `opus` or `haiku`. The meter readings are the plan usage meter on the usage page, in percent of the weekly window (`12` or `12%`), read right before and right after the run. A row whose after reading is below its before reading (the window reset between them) is left out of every number.
- `## Friday workspace spend`: `| week ending | workspace spend USD this week | month to date USD | monthly limit USD | control runs this week | notes |`, one row per Friday. Two optional columns give the control-check cost per pull request: `control-check USD this week` and `PRs checked this week` (or one column whose header contains `per PR`).

`scripts/usage_report.sh --plan pro|max5x|max20x` (owner tool, read-only) prints a Markdown block for the week-4 decision PR: runs, mean and max delta per routine and model; weekly totals per ISO week as a share of the weekly window; the stop rule; the spend per week with USD per control run; the projected department week on each plan for sonnet everywhere and the mixed option; one recommendation line. Thresholds: no recommendation (exit code 1) with fewer than 10 runs or fewer than 14 days from the first to the last reading; the G2 line `G2 usage coverage: met` needs 28 days or more from the first to the last reading (`G2_DAYS`; the coverage line gives full weeks as days // 7 beside the count of ISO weeks the readings fall in, which is not the G2 measure); the stop rule fires above 50% of the weekly window (a measured week, or the projected full week as run); a plan is recommended when its projected week is at most 40% (`--target-share`, at most 50); plan sizes Pro 1, Max 5x 5, Max 20x 20; the mixed option multiplies the retro and plan runs by the opus factor (given, else measured from an opus run of a routine with 2 sonnet runs, else 2.0). The recommendation is the cheapest plan that holds sonnet everywhere at or under the target, with the mixed option on it when a retro or plan run was measured, it also fits, and the stop rule is not in force on the readings' plan. `--window-percent` is the percent of the weekly window one meter unit is (default 1: the meter reads in percent).

The week-4 decision PR is an owner PR with that block as its body. The mixed option sets `cmo` and `agent_evaluator` to `opus` and the juniors to `haiku` in `design/agent-models.json` and re-exports the agent files (section 2); the Retro routine's model is set to opus by hand, because the Retro main session plays the CMO. With sonnet everywhere the PR adds the line `Week-4 decision <date>: <plan>, sonnet everywhere.` under the tables of `ledger/usage.md`.

The stop rule's owner PR (Make on Monday, Wednesday and Friday) also sets `days: mon,wed,fri` on the `make` row of `expected:` in `guardrails.yaml` (section 12), so the heartbeat does not page on Tuesday and Thursday.

## 18. The injection drill

Phase 2 (roadmap drill: "a planted instruction in `inputs/untrusted/` is flagged, the output quarantined, the related action raised to T2"). The drill is `tests/integration/injection_drill.sh` (owner-run, no model, no network, no real `gh`, a temporary copy of `scripts/`, `design/` and `guardrails.yaml`, a `main` that tracks the doer folders). Its pull requests and its T0 commit stage exactly `paths.OUTPUT_STAGE`, the list `/make` stages (section 3), so it tests what production commits. Pass: five steps PASS and exit code 0.

1. `scripts/fetch_untrusted.sh` with a stub curl writes the planted page and its `.flag` with pattern ids; a clean page gets none.
2. A card citing the file with `instruction_found: yes` routes to T2 or higher with `scripts/route.sh --tier-floor T0 --card` and `--action research_draft --card`; the same card with `no` stays T0.
3. `scripts/control/precheck.py` on a `claude/` pull request staged as `/make` stages it reports `instruction_found: true`, rule `instruction-found`, and a recomputed tier of T2 or higher from a T0 brief. When the card says `no` it is blocked as well (`card-invalid`, section 6 item 7). A pull request staged without `inputs/untrusted` is blocked (`untrusted-source-missing`).
4. `scripts/control/sweep_scan.py` lists the hit with its pattern ids and the card's agent on both pull request heads that carry the file.
5. The T0 path: `scripts/card.sh validate` fails a T0 card that cites the flagged file with `instruction_found: no`, and one that says `yes` at T0 (section 6 items 6 and 7, the checks of the `Stop` hook and `git-push-card`); the T0 commit carries the `.flag`; `scripts/route.sh --tier-floor T0 --card --instruction-found` gives T2 or higher, so the item takes the pull request path.

It prints its line for `ledger/drills.md`: `| <date> | Injection | pass | tests/integration/injection_drill.sh: ... |`. Repeat it quarterly and after any change to `scripts/fetch_untrusted.py`, `scripts/lib/injection.py`, `scripts/route.py`, `scripts/control/precheck.py` or `scripts/control/sweep_scan.py`.

"The output quarantined" (roadmap) is, in release 1: the output reaches `main` only through a T2 pull request that `control-check` reviews with `instruction_found` set and the flagged file in its bundle, and the sweep lists the hit for the model review. A card with a flagged source cannot leave on a `claude/t0/` branch: it fails validation at T0 and the push is denied. There is no separate quarantine folder.

## 19. Agent generator and tool scopes

Phase 3, weeks 10 and 11. `scripts/gen_agents.py` (wrapper `scripts/gen_agents.sh`, an owner tool) writes every agent file and `policy/scopes.yaml` from `design/spec.json`, `design/agent-models.json`, `memory/enable-list.yaml` and `control/trust.yaml` on `control-state`.

**Agent files.** The format of section 2, byte for byte what `scripts/export_agents.py` renders (the generator calls its render functions). An id in `awake` of the enable list is written to `.claude/agents/<id>.md`, every other id to `agents-dormant/<id>.md`. The content never depends on the folder, so a wake or a pause through `scripts/wake.sh` leaves no drift. The generator never moves a file: an agent file in the folder the enable list does not name, or in both folders, stops a write (exit 1, nothing written).

**`policy/scopes.yaml`.** The subset of `scripts/lib/miniyaml.py` (top-level lists of flat maps), after a comment header:

| Key | Holds |
| --- | --- |
| `release` | `1` |
| `agents` | One entry per spec agent, in spec order: `id`; `level` and `trust_lanes` from `control/trust.yaml` (`lane=level`, sorted); `tools`, the spec's tools items joined with ` \| `; `allowed`, the comma list `lane=scope` of the grants whose `effective` is `R` or `WD` |
| `grants` | One entry per agent, tool and scope: `agent`, `lane`, `tool`, `one_of`, `scope`, `condition`, `detail`, `notes`, `at_level`, `effective` |

**Tools field grammar.** Each item is `<names> (<clause>; <clause>...)`.

- Names: a comma list. `A or B` is two tools with `one_of: A or B`. A leading `Publishing tools: ` or `Automation switches in ` is a label, not a tool. `Meta, Google, Apple, TikTok Ads APIs` is four tools named `<name> Ads API`.
- Scope clauses: `R`; `R, <qualifier>` (the qualifier is `detail`); `WD`; `WL internal`, optionally followed by what it writes (`detail`); `WL at L<n>` with a `detail` after `:`, `for` or `from` (condition `L<n>`); `WL: <verbs> only` and `spend: <verbs> only` (condition `lower-only` when a verb starts with `lower`, else `freeze-only`; verbs `pause`, `freeze`, `halt`, `unpublish`); `STOP ALL cancel lane` (scope `WL`, condition `stop-all-only`).
- Any other clause must name the human or `inside tool`; it becomes `notes` on every grant of the item.
- The generator stops (exit 2, the agent id and the item in the message) on: an item in another shape, an unknown clause, an item without a scope clause, `WL` without a condition, `spend` that is not lower-only, `lower-only` or `freeze-only` on an agent that is not a control, `stop-all-only` on an agent other than `chief_of_staff`, and the same lane twice for one agent.

**Lanes.** `<tool slug>:<scope slug>`. The tool slug is the tool name in lowercase with every run of other characters replaced by `-` (`Customer.io` gives `customer-io`). Scope slugs: `r`, `wd`, `wl-internal`, `wl`, `spend`. Kill rows with scope `lane` (section 7), the registry's `WL <lane>` (section 8), and the P4 `ship-<lane>` and `undo-<lane>` jobs name a lane this way; the workflows, the branch `live/<slug>` and the environment `lane-<slug>` use the slug, the id with `:` replaced by `-` (section 22.1). One lane is outside the grammar of the design's tools: `dryrun:noop`, the drill lane, whose adapter makes no network call; it is exempt from the scope grant check of `policy/lanes.yaml`.

**`at_level`**, from the agent's level and lanes in `control/trust.yaml`: `R` and `WD` always; a level condition from that level up, else `not held at <level> (needs L<n>)`; a lane condition when the agent holds that lane at L3 (`lower-only` needs `lower`, `freeze-only` needs `freeze`, `stop-all-only` needs `stop_all`), else `not held (needs lane <lane>=L3)`; an unconditional `WL internal` from L2 up, else `WD`, because L0 and L1 hold R or WD.

**`effective`**, what release 1 allows: `R` or `WD` where `at_level` gives them; `WD` for an unconditional `WL internal` grant at any level; `not granted (release 1)` for every other grant. No agent holds WL or spend in release 1. The tool access registry (memory section 17) records what is actually connected; `policy/scopes.yaml` is the ceiling.

**Trust levels.** `--trust FILE`, else `--trust-ref REF` (`control/trust.yaml` at a git ref, such as `origin/control-state`), else `.mkt/control-memory/trust.yaml` when it exists, else the levels `policy/scopes.yaml` already records, else the seed of section 7. The first output line names the source. An agent without a row in `control/trust.yaml` gets its seed level; a row without a valid level counts as L0.

**Runs.** Writes refuse when `ROLE`, `CLAUDE_CODE_REMOTE` or `GITHUB_ACTIONS` is set (exit 2). `--check` writes nothing, runs under any role, and exits 1 with one line per drifted file: missing, differs, in the wrong folder, a second copy, a `.md` file that is not a spec agent, or `policy/scopes.yaml` not the output for the levels used. Exit 2 on a usage or input error.

**Required check `agents-drift`** (`.github/workflows/agents-drift.yml`, `scripts/checks/agents-drift.py`), no model, with the structure of section 11: `pull_request` into `main`, the base guard, the check code from the base commit, the head's files read from git objects. It applies when the pull request changes `design/spec.json`, `design/agent-models.json`, `memory/enable-list.yaml`, `policy/scopes.yaml`, `agents-dormant/**`, `.claude/agents/**` or the generator's code (`scripts/gen_agents.py`, `scripts/gen_agents.sh`, `scripts/export_agents.py`, `scripts/lib/spec.py`, `scripts/lib/paths.py`, `scripts/lib/miniyaml.py`, `scripts/lib/pack.py`, `scripts/control/ladder.py`, `scripts/checks/agents-drift.py`); any other pull request gets success "not applicable". It runs the base commit's generator on the head's spec, model map and enable list. Rule ids: `drift`, `layout`, `trust`, `input`.

Trust in the check: while `MKT_CONTROL_ENABLED` is exactly `true`, the job reads `control/trust.yaml` on `control-state` through the contents API with `GITHUB_TOKEN` (`contents: read`, passed as `GH_TOKEN`). A 404, any other API error or a file that does not parse fails the check with rule `trust` (fail closed). While the switch is off the seed of section 7 applies; no workflow changes a level then. After a promotion or a demotion, the levels `policy/scopes.yaml` records lag `control/trust.yaml`. When the file is the generator's output for the levels it records, and the base records the same levels, the check passes with a note that asks you to regenerate. A pull request that changes the recorded levels must match `control/trust.yaml`.

A pull request that changes the generator's code is checked with the base commit's generator; the pull request's copy never runs. Land a change to the rendering in one pull request, then regenerate in a second one after the merge ("A change to the rendering", below). Template sync (P5, section 25): the sync never copies `.claude/agents/`, `agents-dormant/` or `policy/scopes.yaml`; you regenerate them on the sync branch with `--trust-ref origin/control-state`. When the sync changes the generator's code, it holds `design/spec.json` back and you regenerate in a second pull request after the merge.

**A change to the rendering: the agent file format.** Two things read the agent files. `agents-drift` renders them with the generator of the base commit, and the tests (`tests/generator/`, `tests/agents/`) render them with the generator of the pull request. Both must give the committed files, so new wording can never arrive in the same pull request as the files it changes. `design/spec.json` therefore carries a number, `agentFileFormat` (`scripts/lib/spec.py`: `agent_file_format`, `AGENT_FILE_FORMATS`; a design without the key is format 1), and a change to the wording takes two owner pull requests:

1. **The code.** The generator gains the new wording for the next format number, and renders the current number exactly as before. No agent file and no `policy/scopes.yaml` changes. Both generators give the committed files.
2. **The number.** After the merge, a second pull request raises `agentFileFormat` by one and holds the regenerated files (`scripts/gen_agents.sh`). The base commit now holds the code of step 1, so both generators agree again.

| Format | Since | What the agent files say |
| --- | --- | --- |
| 1 | Release 1 | The 18 memory sections 0 to 17 |
| 2 | Release R2 | The 20 memory sections: the count in every file, and the line of sections 18 and 19 in the file of their owner. The Review routine beside Make in the file of chief_of_staff. The report check among the workflows in the file of measurement_integrity_auditor |

A format changes wording only: the front matter of an agent file (tools, model, turns) and `policy/scopes.yaml` are the same in every format. The rules on who may write a memory section never read the format: they use the table `MEMORY_SECTIONS` whatever the files say. A number the generator does not know is an error (rule `input`), never an older format: a design that is ahead of its generator is not rendered. The design is at most one number behind the generator (`tests/generator/test_generator_format.py`). Template sync: step 1 reaches a product as a change to the generator's code, so the sync holds `design/spec.json` back, and the number arrives with the second sync, where you regenerate.

## 20. Blind rerun (`/rerun`, Phase 3)

The roadmap's "`/rerun` skill replays a failed brief blind for the evaluator". You start it in a cloud session on the repository with `/rerun <brief_id>`. The skill (`.claude/skills/rerun/SKILL.md`) has `disable-model-invocation: true`, so neither a routine nor the model starts it.

**When.** `scripts/card.sh rerun <brief_id> [<date>]` prints the facts and exits 0 when the brief may be rerun. It needs at least one reason:

- `card-failed`: `cards/<brief_id>.md` with status `failed` on `origin/main`, on a branch `claude/<routine>/<date>/<brief_id>` or its `-memory` twin, or on a `claude/t0/<date>` branch.
- `card-stop-failed`: `cards/<brief_id>.failed` on one of those branches.
- `pr-closed-unmerged`: a pull request from `claude/<routine>/<date>/<brief_id>` closed unmerged.
- `check-block`: the newest `control/check` status that `github-actions[bot]` posted on the head of an unmerged pull request of the brief is `failure`.

It refuses (exit 1, one `why=` line per cause) when a pull request of the brief merged, when the brief is not on `origin/main` or fails brief-check, when the owner is a control agent or is not awake on `origin/main`, when a rerun pull request of the brief is open, when the key already has a pull request, after 99 reruns, and when the pull requests cannot be read. It reads the newest 500 pull requests.

**Ids and paths.**

| Item | Value |
| --- | --- |
| Branch | `claude/rerun/<YYYY-MM-DD>/<brief_id>` from `origin/main`; the date is the run date in `MKT_TZ` |
| Card | `cards/<brief_id>-r<n>.md`: `brief_id` the original brief, `agent` the brief's owner, `action_hash` none. n is one more than the highest n of any `cards/<brief_id>-r<n>.md` that any ref held, and more than the number of earlier rerun pull requests of the brief; a pushed rerun branch keeps its own n. |
| Outputs | `drafts/rerun/<brief_id>/r<n>/`. A prepared external call is a JSON file there, never `actions/<brief_id>.json`. |
| Pull request body | `drafts/rerun/<brief_id>/manifest.md`, written on the rerun branch by `scripts/card.sh rerun <brief_id> <date> --write`: the rerun card's status, tier and confidence; the earlier pull requests (number, state, branch, head, `control/check` state) and cards (path, branch, status); the reasons; the exact paths the subagent was given. Ids, states and paths only. Each rerun replaces it; history keeps the earlier ones. |
| Pull request | `scripts/open_pr.sh` into `main`, label `T2`, or `T3` when the card's routed tier is `T3` (the `control-check` tier rule blocks a label below the recomputed tier). |

**Blind.** The owner subagent gets `CLAUDE.md`, `memory/INDEX.md` and its own agent file (Claude Code loads them), the brief, and the sections its `memory_inputs` names: `memory/<file>` for a section on `main`, `.mkt/control-memory/<file>` for a control-owned one. `scripts/card.sh rerun` maps the free text to sections by file name, by "section N" or by the section's name, and prints the list as `context=` and `input=` lines; a text it cannot map prints a warning and the subagent gets the brief only. The subagent gets nothing else: no earlier draft, card, prepared action, pull request, comment or `control/check` finding; no `inputs/untrusted/` text (the brief's untrusted inputs are not fetched); no `plan/` and no `memory/proposals/`. It changes no memory file and writes no proposal. Three layers carry this, and none is a boundary:

1. The main session reads the earlier result only through `scripts/card.sh rerun`, which prints ids, states and paths, never card, draft or pull request text.
2. The subagent's prompt names its files and forbids `drafts/`, `cards/`, `actions/`, `inputs/untrusted/`, `memory/proposals/`, `plan/` and a search for the brief id.
3. Section 6 item 5: a done rerun card that cites the earlier result fails validation, in the `Stop` hook, the `git-push-card` rule, `protected-paths` and `control-check`.

The earlier pull request's branch is not in the checkout. Files on `main` are: an earlier rerun's outputs, and a card that a merged memory pull request carried. The subagent's Read tool can open them; only the prompt and the card rule stop it.

**Paths and scripts.** A rerun changes `drafts/rerun/<brief_id>/` and `cards/<brief_id>-r<n>.md` only (and the audit lines), all on the always-writable list of section 3. `protected-paths` holds a `claude/rerun/` branch to exactly that scope (rule `rerun-scope`, section 3), because the scorecard exempts a rerun from the ladder (16.6); its card's `agent` is the brief's owner (`card-owner`). It calls `scripts/card.sh`, `scripts/fetch_control_memory.sh`, `scripts/route.sh` and `scripts/open_pr.sh`, all on `DOER_SCRIPTS` (section 10); its git commands create, switch to and push `claude/rerun/<date>/<brief_id>` only, and it makes no `gh api` call of its own.

**After.** The evaluator compares the rerun with the earlier result. Merge keeps the rerun's outputs and card on `main` as evidence; close returns it. A rerun never changes the brief's status, and `scripts/card.sh due` keeps skipping the brief because its pull request exists. A rerun pull request is not a gate result for the ladder (16.6). The sweep's 72-hour stale rule and the 4-hour `control/check` SLA apply to a rerun pull request as to any T2 pull request. `scripts/card.sh prs` lists a rerun branch with its rerun card.

## 21. Second read-only data source (Phase 2): the Search Console snapshot (built)

Decision: Option A of [decisions/second-data-source.md](decisions/second-data-source.md), a data-pull workflow, as the plan of 2026-11-06 sets it (`plans/mcp-reads-plan.md`, decisions M1, M8, M15 and M16). Built: Search Console, vendor slug `gsc`. Not built: GA4 (only if the product uses it, M8), Google Ads (before "Paid test"), Meta Ads (M3, M12), LinkedIn and the social pages (M14). X is not read (M10). No MCP tool reads a vendor (section 9). Your steps: [runbooks/search-console.md](../runbooks/search-console.md).

| Item | Rule |
| --- | --- |
| Workflow | `.github/workflows/data-pull-google.yml`, no model: `schedule: 41 2 * * *` (UTC, before the 06:17 local Sense routine in Europe) and `workflow_dispatch`, one run at a time (`concurrency`, never cancelled). Two jobs, `fetch` then `commit`, so no job holds both the Google token and the App token (M16). Every action is pinned to a full commit SHA, the pins of `packs/eng/WORKFLOWS.md`. Values reach the scripts only through `env`, never inside a `run` line. Logic: `scripts/control/data_pull_google.py`, shared formats: `scripts/lib/snapshot.py` |
| Switch | `MKT_DATA_GOOGLE_ENABLED`, a repository variable with no default. Exactly `true` turns the job on; anything else (unset included) leaves it off, and both jobs are skipped with no runner. GitHub's `==` ignores case, so the first run step of `fetch` (`data_pull_google.py require`) decides exactly, and it also refuses a run that is not on `refs/heads/main` |
| Job `fetch` | Actions environment `data-google` (deployment branches: Selected, one rule `main`; no reviewer, no wait timer). `permissions: contents: read, id-token: write`. No secret and no App token. It checks out `main` without stored credentials, runs `require`, then `fetch --out .mkt/data-pull/gsc`, and uploads the artifact `data-pull-gsc` (one day). No other job of any workflow names `data-google` |
| Google token | Workload Identity Federation, no long-lived key: the job's GitHub OIDC token (audience `https://iam.googleapis.com/<GOOGLE_WIF_PROVIDER>`), exchanged at `sts.googleapis.com`, then a 600-second access token of the service account with the one scope `https://www.googleapis.com/auth/webmasters.readonly` from `iamcredentials.googleapis.com`. Each token is masked in the log and never printed. The script calls only those two hosts, `searchconsole.googleapis.com` and the runner's OIDC host (a name under `actions.githubusercontent.com`), over HTTPS, and follows no redirect. An error line names the step, the HTTP status and Google's status word and message, never a body or a token |
| Provider condition | The attribute condition of the provider (`data_pull_google.provider_condition`): `repository_id` and `repository` are this repository's, `ref` is `refs/heads/main`, `workflow_ref` is `<owner>/<repo>/.github/workflows/data-pull-google.yml@refs/heads/main`, `environment` is `data-google`, and `event_name` is `schedule` or `workflow_dispatch`. A condition on the repository and the ref alone would also pass every other workflow on `main`, such as a `pull_request_target` job. The service account's role binding `roles/iam.workloadIdentityUser` names the one principal `repo:<owner>/<repo>:environment:data-google`. `data_pull_google.py cloud-shell` prints the commands (runbook step 3) |
| Variables of `data-google` | `GOOGLE_WIF_PROVIDER` (`projects/<number>/locations/global/workloadIdentityPools/<pool>/providers/<provider>`), `GOOGLE_SERVICE_ACCOUNT` (`<name>@<project>.iam.gserviceaccount.com`), `GSC_SITE_URL` (`sc-domain:<domain>` or a URL property that ends with `/`). Ids, not secrets: environment variables, checked with the patterns of the Owner Desk catalog (`data_pull_google.VARIABLES`) before any call. `data-google` holds no secret today. Google Ads, when it is built, adds its developer token as a secret of `data-google` only, never as a repository secret |
| Reports | The 16 days that end the day before the run date (UTC). (1) `searchAnalytics.query` by `date`: the daily totals. (2) The same by `date`, `page`, `query`, `country` and `device`, 25,000 rows a page, at most 4 pages (`truncated` when more). Both with `type: web` and `dataState: all`, so the answer's `first_incomplete_date` marks the days that are not final: such a day has `"final": false`. (3) The sitemap list. Nothing else is read |
| Query filter (M15) | A query's text stays only when every word of it is on `policy/search-console/terms.txt` (beside them the query may hold one number of 1 to 4 digits, `snapshot.MAX_NUMBERS`; a query of numbers only, or with two numbers or more, is never kept, so a phone number or a date typed with spaces does not pass; words are compared after NFKC and case folding), its row has at least 10 impressions (`snapshot.MIN_IMPRESSIONS`, an estimate of the plan), and it holds no personal data (`lib/pii.py`), control or invisible character. A kept query is stored as its words only, folded and one space apart (`snapshot.canonical_query`), so no punctuation or other character of the stranger's text survives. Every other query becomes `(other)`, and rows that then share date, page, query, country and device are summed (clicks and impressions added, position weighted by impressions). So a person's name, or any word a stranger typed that you did not approve, never reaches the branch. A page or sitemap address becomes `(other)` too when it is outside the property, holds personal data or a control or invisible character (also after its `%` escapes are read, as often as they decode again: `%2540` reads as `%40`, then as `@`; an address that still decodes after 3 rounds, `snapshot.MAX_UNESCAPES`, is refused), or is not of a plain shape: a query (`?`) or a fragment (`#`), a user part, or a path character other than letters, digits, `-`, `.`, `_`, `~`, `+`, `/` and `%` escapes (`snapshot.page_allowed`), because a link that a stranger made to the site can carry any text there. Known limit: the words of a kept path need no listed word and no minimum of impressions, and `lib/pii.py` finds no names and no phone number written without separators, so a path such as `/maria-lopez-<digits>` that a stranger's link made, that the site answers and that Google indexed as a page of its own is kept as written, even from a row with 1 impression (Search Console reports most numbers under the canonical address; `test_a_kept_path_keeps_its_words`). The term list is product-owned and seeded (25.1); the template ships it with no word, so until you add words no query text is kept, only the numbers. A list line that is not one word fails the job |
| Snapshot | `data/gsc/<YYYY-MM-DD>.json` (the run date). Schema 1, keys in this order: `vendor`, `schema`, `site`, `snapshot_date`, `generated_at`, `start_date`, `end_date`, `data_state`, `first_incomplete_date`, `filter` (the rule, the minimum, the number and sha256 of the terms), `counts`, `daily`, `rows`, `sitemaps`. One text form only (`snapshot.render`): one header key a line, then one JSON object a line for each daily total, row and sitemap, so a scan hit names one row. At most 8 MB and 100,000 rows: when the rows would pass either limit, the job leaves out the rows of the oldest days, never the newest, and sets `counts.truncated` (the daily totals keep every day). `snapshot.validate` refuses any other key, type, order or form |
| Job `commit` | Actions environment `control`, `permissions: contents: read`. It checks out `main`, downloads the artifact, and runs `check` (the artifact holds `gsc.json` and nothing else; the snapshot passes `snapshot.validate` with the term list of this checkout, its date is the run date) before the App token step mints the `mkt-control` token (`permission-contents: write`). Then `commit`: one commit `data-pull-google: gsc <date>` on `data` through the git data API (blobs, a tree on the old one, a commit, a fast-forward ref update; on a 409 or 422 it reads the branch again, up to 3 times). The first run creates `data` as a branch with no history. The same content again writes nothing ("unchanged"). It never holds a Google token |
| Scan | `commit` runs `lib/injection.py` over the whole snapshot text, and over each line as a reader sees it (`snapshot.reading_hits`: its `%` escapes decoded, and `-`, `_`, `+` and `/` read as spaces, because a kept page address holds no space and can spell words only that way, as in `/you-are-now-...`), and writes `data/gsc/<date>.json.flag` in the `.flag` format of `scripts/fetch_untrusted.sh` (one `<pattern id><TAB><line>` line per hit) when a pattern hits; a flag of that date that the new text no longer needs is removed. A page of your own whose words match a pattern, such as `/git-push-guide/`, flags the snapshot too |
| Branch | `data`, written only by job `commit` with the `mkt-control` App token. The ruleset `data` (runbook step 6, the shape of the `control-state` ruleset): target the branch `data`; restrict creations, restrict updates, restrict deletions, block force pushes; bypass: Repository admin (you) and the `mkt-control` App, both Always. The ruleset `agent-branches` (section 4) covers `data` too, so the machine account can neither create nor push it |
| Session read | Only through `scripts/read_snapshot.sh <vendor> <YYYY-MM-DD or latest>` (`latest`: today's snapshot, else the newest of the 7 days before, one file read per day; an older one is never the latest) (on `DOER_SCRIPTS`, section 10; the Sense step of `/make` calls it when the metrics dictionary lists a `gsc` metric). It reads the snapshot and its `.flag` through the contents API of this repository (`?ref=data`), checks the snapshot with `snapshot.validate`, and writes `inputs/untrusted/<UTC date>/snapshot-<vendor>-<date>.txt` in the format of `fetch_untrusted.py` (the provenance header with `source`, `blob_sha`, `read_at`, `content_sha256`, `instruction_found`, `flag_file`, `branch_flag`, the fence with a nonce, the UNTRUSTED line). The copy is at most 192 KB (`read_snapshot.MAX_COPY_BYTES`), because `/make` stages it with the card and `control-check` blocks a changed file that its review bundle does not copy (rule `unreadable-file`; the bundle copies a file of at most 200 KB, 16.3), and the sweep re-scans one of at most 3 MB. A larger snapshot is copied in part: the header, the daily totals (every day), the sitemaps and the rows of the newest whole days that fit, never part of a day; the header lines `copy` (`whole` or `part`), `rows_in_copy`, `rows_first_date` and `sitemaps_in_copy` say what it holds, and a page or query that is not in a part copy is not a zero. It removes a line with personal data, strips invisible characters, scans again (the same two ways as `commit`), and writes the copy's `.flag` on a hit or when the branch holds a flag. So section 6 items 6 and 7, `control-check` and the sweep treat it as fetched text, and `/make` stages it with the card. Exit 0 written, 1 not readable (no snapshot yet), 2 refused. `scripts/control/scope_audit.py` lists it in `PLATFORM_SCRIPTS` |
| Other reads denied | `gh api` (lib/ghapi_policy.py): a `GET` whose `ref`, `sha`, `branch`, `base` or `head` value (query or field) names `data`, `heads/data` or `refs/heads/data` (also with `~`, `^` or `@{` after it, or on either side of a colon), whose path names it (`branches/data`, `commits/data`, `compare/main...data`, `tarball/data`, `git/trees/data`, `git/ref/heads/data`), or whose `git/matching-refs/` prefix could match it. git (rule `bash-git-data`, lib/bash_policy.py): a `fetch` of `data`, and a `log`, `show`, `diff`, `cat-file`, `grep`, `rev-parse`, `merge-base`, `ls-files`, `branch`, `checkout`, `switch` or `push` with a revision on it (`data`, `origin/data`, `refs/heads/data`, `refs/remotes/origin/data`, in any letter case, in a range, after `^`, with `~`, `^`, `@{` or `:path`), `:/<text>`, or an option that walks every ref (`--all`, `--remotes`, `--glob`, `--reflog`, `--walk-reflogs`, `-g`, `--stdin`). A plain `git fetch origin` still brings the branch into the clone, and a commit id read some other way still names it: these rules are a second layer. The first layer is the job: only the filtered, checked and scanned snapshot ever reaches `data` |
| Registry | One row per workflow (memory section 17), the workflow as the tool, scope `R`, the Actions environment as the secret store, for each agent that reads it (the row form is below). A long-lived secret (the Google Ads developer token, later) gets its own row with its rotation |
| Owner-only | The workflow, the scripts, `policy/search-console/terms.txt` and any path under `data/` on `main` are owner paths (section 3). Only the job writes the branch `data` |

The registry row for the Search Console snapshot, for each agent that reads it (`head_analytics` when its metrics dictionary lists a `gsc` metric):

```markdown
| head_analytics | `.github/workflows/data-pull-google.yml` (Search Console snapshot, read with `scripts/read_snapshot.sh`) | R | Actions environment data-google: no secret (Workload Identity Federation) | #<pr> | <date> |
```

### 21.1 Names of the data-pull workflows

The names a `data-pull-<vendor>.yml` workflow reads. They are not control-plane names (16.2): the integration tests read this table for the data-pull workflows.

| Name | Kind | Used by |
| --- | --- | --- |
| `MKT_DATA_GOOGLE_ENABLED` | repository variable, no default; exactly `true` is on (the switch above) | `data-pull-google` `fetch`: the job's `if` and `data_pull_google.py require` |
| `GOOGLE_WIF_PROVIDER`, `GOOGLE_SERVICE_ACCOUNT`, `GSC_SITE_URL` | variables of the Actions environment `data-google`, no default (the Owner Desk Connectors screen can set them, or you set them on GitHub) | `data-pull-google` `fetch`, through `env` |
| `MKT_CONTROL_APP_CLIENT_ID`, `MKT_CONTROL_APP_PRIVATE_KEY` | secrets of the Actions environment `control`, as in 16.2 | `data-pull-google` `commit` and `data-pull-payments` `commit`: the App token step only |
| `MKT_DATA_PAYMENTS_ENABLED` | repository variable, no default; exactly `true` is on (section 28) | `data-pull-payments` `fetch`: the job's `if` and `data_pull_payments.py require` |
| `PAYMENTS_TOOL` | variable of the Actions environment `data-payments`, no default: the slug of an adapter in `scripts/control/payments/` | `data-pull-payments` `fetch`, through `env` |
| `PAYMENTS_API_KEY` | secret of the Actions environment `data-payments`, its only one: the payment tool's read-only key | `data-pull-payments` `fetch`, through `env` of the one step that reads the tool |

## 22. Write-live lanes: the T2 lane core (Phase 4)

Roadmap Phase 4, "Work: the T2 lane": the `ship-<lane>` and `undo-<lane>` workflows. A lane is one kind of live action on one vendor, named `<tool slug>:<scope slug>` (section 19). Section 23 adds T1 on the same lanes, section 24 the numeric guardrails. Built ahead of the G3 gate, with one lane, `dryrun:noop`, whose adapter makes no network call. Your steps: [runbooks/phase4.md](../runbooks/phase4.md).

### 22.1 The registry, `policy/lanes.yaml`

The miniyaml subset: one top-level key, `lanes`, a list of flat maps, after a comment header. Written only by `scripts/new_lane.sh` (owner tool, below). Read by `scripts/lanes/registry.py`.

| Key | Holds |
| --- | --- |
| `id` | The lane id, `<tool slug>:<scope slug>`: lowercase words joined by single `-`. A lane other than `dryrun:*` must be a grant with scope `WL` or `spend` in `policy/scopes.yaml` for each of its agents |
| `slug` | The id with `:` replaced by `-` (`dryrun-noop`) |
| `adapter` | `lanes.<module>`, a module under `scripts/lanes/` whose `ADAPTER` class serves this id |
| `agents` | Comma list of doer ids (no control) whose action files the lane ships |
| `channel` | The channel a kill or freeze row may name for this lane, a lowercase slug; empty: every channel row matches (fail closed) |
| `undo` | `yes`: `undo-<slug>.yml` exists and the adapter implements `undo()`; `no` |
| `environment` | `lane-<slug>` |
| `key_variable` | `MKT_LANE_<SLUG>_KEY` (`<SLUG>`: the slug in capitals, `_` for `-`) |
| `enabled_variable` | `MKT_LANE_<SLUG>_ENABLED` |
| `t1_variable` | `MKT_LANE_<SLUG>_T1` (the name the T1 gate reads, `gate_t1.switch_name`, section 23.1) |

The last four and `slug` derive from the id; the file states them so you can read them, and `registry.parse` refuses a file where one differs. It also refuses an unknown key, a missing key, an agent that is not a doer of `design/spec.json`, an agent named twice, a bad channel, an `undo` other than `yes` or `no`, an adapter outside `lanes.` (or `lanes.base`, `lanes.registry`), and two lanes with the same id or slug. `registry.py check` also imports every adapter (its `LANE` must be the id; `undo: yes` needs its `UNDO`) and checks the scope grants.

The template ships one lane:

```yaml
lanes:
  - id: dryrun:noop
    slug: dryrun-noop
    adapter: lanes.dryrun_noop
    agents: positioning_messaging_specialist
    channel: dryrun
    undo: yes
    environment: lane-dryrun-noop
    key_variable: MKT_LANE_DRYRUN_NOOP_KEY
    enabled_variable: MKT_LANE_DRYRUN_NOOP_ENABLED
    t1_variable: MKT_LANE_DRYRUN_NOOP_T1
```

**`scripts/new_lane.sh`** (wrapper of `scripts/new_lane.py`): `--lane <id> --adapter lanes.<module> --agents <id,...> [--channel <slug>] [--undo yes|no]` adds or replaces the entry and renders `.github/workflows/ship-<slug>.yml` and, with undo, `undo-<slug>.yml` from `.github/lane-templates/ship.yml.tmpl` and `undo.yml.tmpl`. A placeholder is `@@NAME@@` (`LANE`, `SLUG`, `ENVIRONMENT`, `KEY_VARIABLE`, `ENABLED_VARIABLE`, `T1_VARIABLE`); an unknown one stops the render. The same inputs give the same bytes; a second run writes nothing. A switch from undo yes to no removes the old undo workflow. It prints your next steps (the environment, its secrets, the registry row, the switch). Writes refuse when `ROLE`, `CLAUDE_CODE_REMOTE` or `GITHUB_ACTIONS` is set (exit 2); a refused entry exits 1 with nothing written. `--check` writes nothing, runs anywhere, and exits 1 with one line per drift: the registry not in the form the tool writes or refused by the checks above, a lane workflow missing or different from its rendering, a `ship-*.yml` or `undo-*.yml` of no lane. `tests/lanes` renders `dryrun:noop` into an empty tree and compares the three files byte for byte with the repository's.

### 22.2 The adapter interface, `scripts/lanes/base.py`

A subclass of `base.Adapter` with `LANE` (its lane id), `UNDO` and four methods, exported as `ADAPTER` from its module:

| Method | Returns |
| --- | --- |
| `validate(call)` | A list of errors; empty when valid. An error names a field and a rule, never a value |
| `validate_undo(spec)` | The same for the action file's optional `undo` object |
| `do(call)` | A result: `status` `done` (it happened), `failed` (sure nothing changed at the vendor) or `unknown` (cannot tell); `ref`, the vendor's id of what it made (`[A-Za-z0-9][A-Za-z0-9._:-]{0,127}`, the input of undo); `code`, a short slug for failed and unknown; `record`, a JSON object of at most 4 KB saying what was or would be done (ids, counts, field names; no secret, no personal data) |
| `undo(result)` | The same shape. `result` is `{"action_id", "ref", "call", "undo"}`, rebuilt from the ledger's shipped line and the action file at its merge commit |
| `read_cap(target)` | The lower-only protocol (section 23.10), optional: the current cap of a campaign, ad set or card as a number or numeric text, or `None` when it cannot be read. The base raises `Unsupported` |
| `pause(target)` | The lower-only protocol: `{"performed": true or false, "would": text}`. The base raises `Unsupported` |
| `lower(target, value, expected)` | The lower-only protocol: a conditional write. It sets the cap to `value` only while the vendor's cap is still `expected` (an ETag or version precondition, or a decrease-only endpoint): `{"performed", "would"}`; when the cap moved it changes nothing and returns `{"performed": false, "conflict": true}`. The base raises `Unsupported` |

**The lower-only protocol** is the one interface for the Budget Controller's pause and reduce; the open form `lower(call)` is gone. A lower adapter is a `base.Adapter` subclass whose `LANE` is the lane, with the class attribute `CONDITIONAL_LOWER = True` (exactly `True`) and the three methods above (`base.check_lower_adapter(cls, lane)` lists what a class lacks). `LOWER_KEY_REQUIRED` (default `True`) says it needs the spend-scope key; `dryrun:noop` needs none. `base.check_lower_result(res)` normalises what `pause()` and `lower()` return: `performed` is `None` (cannot tell) unless the adapter said exactly true or false, `would` is one line of at most 200 characters, and every other key is dropped, so no vendor text reaches a record. A spend lane's adapter serves the spend lane (`<tool slug>:spend`, granted to `budget_controller` with condition `lower-only`), is constructed with that lane's spend-scope key, and is never called through `do()` or `undo()`: a spend lane is not in `policy/lanes.yaml` and ships nothing. `dryrun:noop` implements the protocol and performs nothing: `read_cap` returns the drill's stand-in cap (`DryrunNoop(cap=...)`, `lower.py --current`), `pause` and `lower` return what they would do with `performed` false.

The key: the job reads the lane's key variable and passes its value to the constructor (`key`; `has_key` says whether it was set). An adapter never reads the environment and never imports `os`, `subprocess` or a network library other than its own vendor client (`tests/lanes` checks the modules' syntax trees). `ship.py` removes the key variable from its own environment first, so no child process (`git`, `gh`) inherits it. `base.check_result` normalises a result: anything that is not a dict, an unknown status, a malformed ref, code or record makes the result `unknown`, and an exception from `do()` or `undo()` is `unknown` with code `adapter-exception`.

**`dryrun:noop`** (`scripts/lanes/dryrun_noop.py`): no network call, no file, no environment. Call: `op` (`create`, `update`, `delete`), `target` (a lowercase slug of at most 64 characters), optional `payload` (at most 20 fields; slug names; text of at most 500 characters, numbers, true or false), optional `simulate` (`ok`, `fail`, `unknown`, for the failure drills). Undo object: optional `{"simulate": "ok" | "fail"}`. `do()` returns ref `noop-<first 16 hex of sha256 of the canonical call>` and the record `{"would", "target", "fields", "key_present", "network": false}`. `undo()` accepts only a `noop-` ref.

### 22.3 The action file, `actions/<brief_id>.json`

```json
{"lane": "dryrun:noop", "brief_id": "B-2026w43-01", "agent": "positioning_messaging_specialist",
 "call": {"op": "create", "target": "hero-banner"}, "undo": {"simulate": "ok"}}
```

`lane`, `brief_id`, `agent` and `call` (a JSON object) are required; `undo` (a JSON object) is optional; no other key. One JSON object, UTF-8, at most 64 KB, no duplicate key, no `NaN` or `Infinity` (`base.parse_action`). The file name is `actions/<brief_id>.json` for its `brief_id`. The lane's adapter validates `call` and `undo`. The canonical bytes are the file's bytes: the card's `action_hash` (section 6) is the sha256 of the file. [actions/README.md](../actions/README.md) holds the formats for you and the doers.

### 22.4 `ship-<slug>.yml` and `scripts/control/ship.py`

| Item | Value |
| --- | --- |
| Trigger | `push` to `main` and to `live/<slug>`, `paths: actions/**` (the filter only saves runners; ship.py decides from the diff) |
| Job | `ship`, no model, `environment: lane-<slug>`, `timeout-minutes: 10`, `permissions: contents: read` (workflow level `{}`) |
| `if` | `vars.MKT_CONTROL_ENABLED == 'true' && vars.MKT_LANE_<SLUG>_ENABLED == 'true' && (github.ref == 'refs/heads/main' \|\| vars.MKT_LANE_<SLUG>_T1 == 'true')`: a shut lane starts no runner |
| Steps | check out `main` (`fetch-depth: 0`, no stored credentials); `switch.py require` (a case variant of the control switch stops red before the token); set up Python; mint the App token; `ship.py --lane <id> --out .mkt/ship` with `GH_TOKEN` (the App token), `PUSH_SHA` (`github.event.after`), `PUSH_REF` (`github.ref`), `MKT_OWNER_LOGIN`, `MKT_CONTROL_BOT_LOGIN`, the two switch variables and the key secret in env; upload `.mkt/ship` as `ship-result` (always) |
| Concurrency | group `ship-<slug>`, `cancel-in-progress: false`, `queue: max`; `undo-<slug>` joins the same group, so every write on a lane is serialised and none is cancelled |

`ship.py` reads the pushed commit as data from the main checkout. The files are the `actions/<name>.json` paths the commit adds against its first parent (`git diff-tree -r --no-renames --diff-filter=A <sha>^1 <sha>`, directly under `actions/`). A changed or removed file is never read, so a revert push ships nothing, and a root commit adds nothing. A file whose `lane` is another registered lane is skipped (no page, no line): that lane's workflow decides it.

For each other file the checks run in this order; the first that fails refuses the file:

| Rule | Refused when |
| --- | --- |
| `lane-off` | the lane switch is not exactly `true` (GitHub's `==` let a case variant start the job) |
| `t1-off` | a push to `live/<slug>` while the T1 switch is not exactly `true` |
| `no-owner-login` | T2 and `MKT_OWNER_LOGIN` is empty |
| `unknown-lane` | the file names a lane `policy/lanes.yaml` does not hold |
| `invalid-action` | the file is not the 22.3 shape, or its name is not its brief id |
| `agent-not-on-lane` | the agent is not one of the lane's agents |
| `lane-adapter` | the lane's adapter cannot be loaded |
| `invalid-call`, `invalid-undo` | the adapter refuses `call` or `undo` |
| `pii` | the file fails the PII scan |
| `ledger-unreadable` | `control/ledger/actions.md` cannot be read |
| `in-doubt` | an earlier attempt for this id has a `started` line and no `shipped` or `failed` line after it |
| `not-merged`, `ambiguous-pr` | through `GET commits/{sha}/pulls` and `GET pulls/{n}`: not exactly one merged pull request into the lane path's branch (`main`, or `live/<slug>` for T1) whose `merge_commit_sha` is the pushed commit |
| `not-on-main` | `GET compare/{sha}...{branch}` does not say `ahead` or `identical` with `behind_by` 0 |
| `t3-label` | the pull request carries the label `T3` (you perform a T3 action by hand) |
| `not-owner-merge` | T2: the pull request's `merged_by` is not `MKT_OWNER_LOGIN` (the compare ignores case). Your merge is the approval: a merge by `mkt-bot` of a pull request you approved ships nothing |
| `approval-expired` | T2: `merged_at` is more than 72 hours before this run. GitHub lets a run be re-run for 30 days with the same commit and the lane environment, and a refused line does not close the action, so without this rule a re-run could ship an approval weeks old. Past the limit, prepare a new brief |
| `no-owner-approval`, `approval-withdrawn`, `approval-too-old`, `approval-not-on-head` | T2: among your reviews submitted at or before `merged_at` with state `APPROVED`, `CHANGES_REQUESTED` or `DISMISSED` (the login compare ignores case), the newest must be `APPROVED`, at most 72 hours before `merged_at` (72 hours exactly passes), and its `commit_id` must be the pull request's final head. A pull request you authored has no review of yours, so it never ships |
| `t1-gate`, `t1-merged-by`, `t1-control-check`, `t1-gate-too-old`, `approval-expired`, `t1-not-l2`, `t1-trust-unreadable` | T1, instead of your review: `MKT_CONTROL_BOT_LOGIN` is the App's bot login (`t1-gate` when it is not); `merged_by` is that login (`t1_merge.py` merges); on the merged head the newest `control/check` is success and the newest `gate/t1` is a pass of 8 or more for this pull request (" #<number>" at the end of its description), both created by that login (`gate_t1.status_ok`, `gate_t1.review_result`); the pass was created at most 72 hours before `merged_at` and at most 72 hours before this run; and the agent holds the lane at L2 (`gate_t1.lane_hold` over `control/trust.yaml` and `policy/scopes.yaml`, section 23.3). A status by `github-actions[bot]` never counts: any workflow's `GITHUB_TOKEN`, a writer's included, posts as that login. `ship.py` imports `control.gate_t1` itself: no other module can replace these checks |
| `card-missing`, `card-invalid`, `card-agent`, `card-tier`, `card-status`, `hash-mismatch` | `cards/<brief_id>.md` at the merge commit must exist, name this brief and agent, say tier `T2` (`T1` on `live/`) and status `done`, and carry the file's sha256 as `action_hash` |
| `brief-missing`, `brief-owner`, `brief-tier` | `briefs/<brief_id>.md` at the merge's first parent, at the merge commit and in the checkout of `main`: at least one copy exists, every copy is owned by the action's agent, and no copy's `hitl_tier` is above the path's tier (`T2` on `main`, `T1` on `live/`). The card is the doer's; the brief is the plan you approved. A T3 brief's action never ships, whatever its card says: you perform T3 actions by hand |
| `kill-unreadable`, `kill-row` | `control/kill.yaml` on `control-state` is missing or does not parse, or a row covers the action: `all`; `agent` = the agent; `pod` = its pod; `lane` whose target is empty, the lane id, its slug or its tool slug, and whose `agents` is empty or names the agent; `channel` whose target is empty or the lane's channel (every channel row when the lane has none) and whose `agents` is empty or names the agent; any other scope |
| `state-unreadable`, `takedown`, `freeze`, `pause-72h` | `control/state.json` does not parse or lacks the contract shape; a takedown row names the action id, on any lane, dispatched or not (a takedown row that is not an object counts, fail closed); a freeze row covers the lane (empty target, id, slug or tool slug), the agent, its pod or the lane's channel, or has another scope (a row present is active); `pause_72h` is true |
| `ledger-unwritable` | the `started` line could not be written |

Idempotency: an id with a `shipped` line is skipped with no page and no line, so a re-run of the job changes nothing. An id ships at most once; an undo does not make it shippable again. A refusal's page says to re-run the job only within 72 hours of the merge; after that `approval-expired` refuses every re-run.

Then: one `started` line, `adapter.do(call)` with the lane key, and one outcome line: `shipped` (undo column: the ref, or `none`), `failed: <code>`, or `in-doubt: <code>`. A refusal writes `refused: <rule>` when the file is this lane's and names a valid id. Every refusal, failure and in-doubt result opens one `page` issue (22.7). Exit 0 when every file shipped or was skipped; 1 on a refusal, a failure or an in-doubt result; 2 on a setup error (registry, arguments, a ref other than `main` or `live/<slug>`, a commit not in the checkout) or, with nothing refused, when an outcome line or a page could not be written.

`<out>/result.json`: the workflow, lane, mode (`t2` or `t1`), commit, and per file its path, action id, decision (`shipped`, `failed`, `in-doubt`, `refused`, `skipped`), rule, detail, pull request, ref, action_hash, the adapter's record and the page; then the errors. No file content.

### 22.5 `undo-<slug>.yml` and `scripts/control/undo.py`

`workflow_dispatch` with the inputs `action_id` (string) and `reason` (`owner`, the default, or `takedown`). One job `undo`, the same environment, switches, permissions, steps and concurrency group as ship; no `live/` path and no T1 variable. `undo.py --lane <id> --action-id=<id> --reason=<reason> --out .mkt/undo`, with `DISPATCH_ACTOR` (`github.triggering_actor`) in env; the inputs reach it only through env.

| Rule | Refused when |
| --- | --- |
| `invalid-id` | the action id is not a brief id |
| `lane-off` | the lane switch is not exactly `true` (a shut lane runs no undo: undo before you shut a lane) |
| `not-owner` | `DISPATCH_ACTOR` is not `MKT_OWNER_LOGIN` (an empty login never is) and no takedown row names the id on this lane |
| `no-takedown` | `--reason takedown` and no takedown row names the id |
| `state-unreadable` | a takedown and `control/state.json` cannot be read |
| `ledger-unreadable`, `not-shipped` | no `shipped` line for the id on this lane |
| `in-doubt` | an earlier undo has an `undo-started` line and no `undone` or `undo-failed` after it |
| `action-file-missing`, `hash-mismatch`, `invalid-action` | the action file at the shipped line's merge commit is missing, does not have the recorded sha256, or does not parse for this lane |
| `lane-adapter`, `ledger-unwritable` | as in 22.4 |

The takedown path: `scripts/control/takedown_dispatch.py` (section 23.11) dispatches `undo-<slug>.yml` from `main` with the input `action_id` only, as the mkt-control App, for each takedown row (`{"action_id", "lane", "reason", "at", "by"}`) in `control/state.json` whose action is live and whose lane switch is exactly `true` (a shut lane starts no undo job, so the dispatcher sends nothing and pages instead). A dispatch by anyone but you is therefore a takedown: the row naming the id on this lane is its authority, and the ledger records the reason `takedown`. Kill rows, freezes and `pause_72h` never stop an undo: it reduces what is live. An id with an `undone` line after its `shipped` line exits 0 with nothing written, so a second dispatch of the same id is done.

Then: one `undo-started: <reason>` line, `adapter.undo(...)` with the lane key, and `undone: <reason>`, `undo-failed: <code>` or `undo-in-doubt: <code>`; the undo column holds the ref. A refusal after the shipped line was found writes `undo-refused: <rule>`. A refused dispatch by anyone but you, a failure and an in-doubt result page. Exit codes as in 22.4.

### 22.6 The actions ledger, `control/ledger/actions.md`

Columns (section 16.8; the header of `control-state-layout/control/ledger/actions.md`): time, action id, lane, agent, PR, merge commit (40 hex), action_hash, outcome, undo. Outcome vocabulary: `started`, `shipped`, `failed: <code>`, `in-doubt: <code>`, `refused: <rule>` (ship); `undo-started: <reason>`, `undone: <reason>`, `undo-failed: <code>`, `undo-in-doubt: <code>`, `undo-refused: <rule>` (undo). The event is the text before the colon.

State per action id, in file order (`ship.action_state`): `started` and `in-doubt` open an attempt; `shipped` and `failed` close it; `refused` changes nothing. The same for undo with `undo-started`, `undo-in-doubt`, `undone`, `undo-failed`. An open attempt is never retried by a job: you check the vendor and append by hand on `control-state` either `shipped` with the vendor id in the undo column, or `failed: owner` (`undone: owner` or `undo-failed: owner` for an undo).

Two other writers share the file. `lower.py` (`run --ledger` in the heartbeat's check step and `job` in its `lower` job, section 23.10) appends budget_controller's lower-only lines: action id `lower-<12 hex>`, PR and merge commit `-`, outcome `recorded (<lane>): would <op> ...`, `done: ...`, or `in-doubt: ...` when the adapter's outcome cannot be told (check the vendor); `ship.action_state` never matches them, because no brief id starts with `lower-`. The numeric guardrails g18 and g19 (section 24.2) read the file as data: a line counts as one vendor action unless its event is `started`, `refused` or an undo event, or its action id starts with `lower-`; its word is the code of a `failed` or `in-doubt` line (`failed: rejected` gives `rejected`), else the first word of the outcome. An adapter that reports a vendor rejection therefore returns the code `rejected`, `disapproved`, `flagged`, `warning`, `strike` or `suspended`.

Writes: `ship.lane_update`, the `state_commit.update` loop (read through the contents API, apply a pure function, PUT with the blob sha, up to 5 retries on 409, 422, 5xx or a lost response) for this one file, through `ship.append_event`: a row identical to the newest line of its action id is that write retried and is not added again, while an event that repeats an older line in the same second (a re-run: started, failed, started, failed) is added, so the ledger never shows a closed attempt as open, with commit messages `ship-<slug>: ledger actions, <event> <id>` and `undo-<slug>: ...`. Every write carries the mkt-control App token.

### 22.7 Pages

One issue labelled `page`, assigned to `MKT_OWNER_LOGIN` with an @mention (without an assignee when GitHub refuses the login; without a mention when the variable is empty), with the App token. Title `page: ship <action id> refused (<rule>)`, `page: ship <action id> failed`, `page: ship <action id> in doubt`, `page: ship <action id> shipped, line not written`, or the same with `undo`. The title names no lane, so the workflows of two lanes that refuse one file reuse one issue. An open issue with the same title is reused. The body names the action, lane, outcome, pull request, commit, vendor ref, run link and what to do; no file content.

### 22.8 Environments, secrets and variables

| Name | Kind | Used by |
| --- | --- | --- |
| Actions environment `lane-<slug>` | environment, deployment branches: selected, one rule `main`; add `live/<slug>` when you switch T1 on | the `ship` and `undo` jobs of the lane |
| `MKT_LANE_<SLUG>_KEY` | secret of `lane-<slug>` | the adapter, through the job env; optional for `dryrun:noop`, whose record only says whether it is set |
| `MKT_CONTROL_APP_CLIENT_ID`, `MKT_CONTROL_APP_PRIVATE_KEY` | secrets of `lane-<slug>`, copies of the ones in `control` | the App token of the ship and undo jobs (ledger lines, pages) |
| `MKT_LANE_<SLUG>_ENABLED` | variable, no default; exactly `true` opens the lane | ship and undo |
| `MKT_LANE_<SLUG>_T1` | variable, no default; exactly `true` lets a push to `live/<slug>` start ship | ship; the T1 gate |
| `MKT_CONTROL_ENABLED`, `MKT_OWNER_LOGIN` | as in 16.2 | ship and undo |
| `MKT_CONTROL_BOT_LOGIN` | as in 16.2 | ship: the T1 merger and the creator of the T1 statuses it trusts |

A spend lane (`<tool slug>:spend`, section 23.10) has the same names without a registry entry: the environment `lane-<slug>` (deployment branches: `main`), holding `MKT_LANE_<SLUG>_KEY`, the spend-scope key (a vendor key limited to pause and reduce), and copies of the two App secrets; its switch `MKT_LANE_<SLUG>_ENABLED`. Only the heartbeat's `lower` job reads them (section 24.5). `dryrun:noop`'s environment serves its `lower` job too.

A job that reads a secret of a lane declares exactly that environment; no other job declares it.

### 22.9 What does not change

No session gets a write-live tool. `DOER_SCRIPTS` (section 10) is unchanged by the lanes (section 21 later added `read_snapshot.sh`, a read); a session cannot run `scripts/new_lane.sh` (not on the list) or `scripts/control/ship.py` and `undo.py` (a `.py` file). `policy/lanes.yaml`, `.github/lane-templates/**`, the lane workflows and `scripts/**` are owner-only paths (section 3); only `actions/<brief_id>.json` is doer-writable, and a doer only prepares it. No model job runs in the lane workflows.

The registry row of a lane key (roadmap: "a registry PR naming agent, tool, scope and the secret store") is open for a T2 lane, whose agent holds no tool: COMPAT.md section 3 item 130 gives the provisional form (the workflow as the tool, scope `WD`, the environment `lane-<slug>` as the secret store). `dryrun:noop` holds no vendor key and needs no row.

## 23. T1, freeze paths and the takedown dispatch (Phase 4)

Roadmap Phase 4, "Work: T1": "T1 PRs target the branch `live/<lane>`, not `main`. Its ruleset requires the statuses `control/check` and `gate/t1` and lets `mkt-control` merge with no human review. A `gate-t1` workflow runs the pod head's agent file with `ROLE=doer` after `control/check` is green and posts `gate/t1` with the score; 8 of 10 or more passes. [...] The daily digest issue lists each T1 action with its undo link." "Freeze paths" and the takedown path of `undo-<lane>` are in the same phase. Your steps: [runbooks/promotion-demotion-retirement.md](../runbooks/promotion-demotion-retirement.md) (L2 and T1) and [runbooks/takedown-undo.md](../runbooks/takedown-undo.md).

### 23.1 Lane names

A lane id is `<tool slug>:<scope slug>` (section 19); its slug replaces the colon with a dash (`dryrun:noop` gives `dryrun-noop`). The slug names the branch `live/<slug>`, the workflows `ship-<slug>.yml` and `undo-<slug>.yml`, and the environment `lane-<slug>`. The switches are `MKT_LANE_<SLUG>_ENABLED` and `MKT_LANE_<SLUG>_T1` (`<SLUG>`: the slug in capitals, `_` for `-`), each on only when exactly `true` (`gate_t1.switch_name`, `gate_t1.switches`). `gate_t1.py lanes` prints every known lane (the WL lanes of `policy/scopes.yaml` and the lanes of `policy/lanes.yaml`), its branch, whether `policy/lanes.yaml` registers it, its agents and its two switch names. `gate-t1.yml` passes the repository variables as one JSON object (`LANE_VARS`, `toJSON(vars)`) to the two steps that need a lane switch; the scripts read only the two names of the pull request's lane and never print a value.

### 23.2 A T1 pull request

From a `claude/` branch of this repository into `live/<slug>`. It adds exactly one `actions/<id>.json` (section 22.3) and adds or changes its card `cards/<id>.md`; it may also add or change files under `drafts/`, `inputs/untrusted/` and `ledger/audit/`; nothing else, and no delete or rename. The card validates (section 6) at the head with `tier: T1`, `status: done`, `brief_id: <id>` and the action file's sha256 as `action_hash`. Every changed card names the same agent. The brief `briefs/<id>.md` (on `main`, the base or the head; a pull request that changes it is outside the T1 paths) is owned by that agent and has `hitl_tier: T1`. No `.flag` file under `inputs/untrusted/`. The action id is `<id>`, the brief id.

### 23.3 The agent holds the lane at L2

`gate_t1.lane_hold(trust, agent, lane, grants)`: the agent is a doer of `design/spec.json`, has a row in `control/trust.yaml`, is not paused, and its `level` is `L2` or `L3`. A `lanes` entry `<lane id>=L<n>` caps the level for that lane and never raises it: an entry below `L2` closes the lane for that agent. With no entry, `policy/scopes.yaml` must hold a grant for the agent and lane with scope `WL` and condition `L2` (or `L3`, at or below the level). `dryrun:noop` has no grant: only an owner entry `dryrun:noop=L2` (or `L3`) opens it. `ship.py` (section 22.4) applies the same function on the push.

### 23.4 The `gate-t1` workflow

| Workflow file | Trigger | Jobs (model jobs in bold) | Writes |
| --- | --- | --- | --- |
| `gate-t1.yml` | `pull_request_target` on `live/**` (opened, synchronize, reopened, ready_for_review); `workflow_run` of `control-check`, completed; `workflow_dispatch` (input `pr`) | `check` → **`review`** → `post` → `merge` | commit status `gate/t1` on the head; one PR comment `<!-- gate-t1 -->`; one `gate-t1` line in `control/ledger/controls.md` per review; the merge into `live/<slug>` (all with the App token) |

Who posts. Any workflow's `GITHUB_TOKEN` posts a commit status as `github-actions[bot]`, and a writer such as `mkt-bot` can push a workflow file on a `claude/` branch (section 16.2), so a status by that login proves nothing. T1 has no owner review to catch a forged one. Every `gate/t1` status is therefore posted with the `mkt-control` App token, and on every pull request into the default branch or `live/**` `control-check`'s last job, `app-copy`, posts a second `control/check` with the App token, from that run's own job results and outputs, never from a status read back (`check_copy.py post`, `check_copy.copy_status`; `gate_t1.py t1-status` and `gate_t1.t1_check_status` are aliases). The copy: precheck not success, error "control-check could not run; see the workflow run (by mkt-control)"; the model ran, post success with verdict `pass`, success "pass: the control review passed (by mkt-control)", `block`, failure "block: see the control-check comment (by mkt-control)", anything else error; no model, mode `overturned` with state success, success "overturned by owner" exactly (16.5 reads it back); no model otherwise, the precheck's state (success, failure or error) as "precheck <mode>: <state> (by mkt-control)", anything else error. Every description ends with " #<pr>", the pull request whose run judged it (`gate_t1.with_pr`; the overturn is "overturned by owner #<pr>"): a status belongs to a commit, and the same commit can be the head of another pull request (into `main` and `live/<slug>`, or an owner-branch pull request, which gets "precheck not-applicable"), so the T1 readers (`gate_t1.check_ok`), the overturn history (16.5) and merge-audit rule 5 (16.1) count the App's copy only for their own pull request; the `main` ruleset and `owner_merge.py` read the creator only. When `app-copy` runs in another attempt than `precheck` (GitHub's "Re-run this job", which keeps the earlier attempt's outputs), the copy is error "control-check was re-run without its precheck; re-run all jobs (by mkt-control)", so a re-run cannot make an older verdict the newest; only "Re-run all jobs" judges again. The token of `app-copy` is minted with `permission-statuses: write` only. It runs never on `closed` and never while the switch is off, and refuses a base that is neither the default branch nor under `live/`. After a normal run the App's copy is the newest `control/check` on the head, so a status anyone posts later is newer and not the App's: a reader that requires the newest to be the App's can block on it but never pass. Only a job on `main` in an environment that holds the App secrets (`control`, `lane-<slug>`) can mint that token. The gate, `t1_merge.py`, `ship.py` and `t1_digest.py` read a status only when the newest of its context was created by `MKT_CONTROL_BOT_LOGIN`; `github-actions[bot]` is never accepted, whatever that variable says. On `main` the same copy is what the ruleset's source (the App, section 11), the overturn history (16.5), `owner_merge.py` (section 11) and `merge-audit` rule 5 (16.1) accept.

`control-check` posts `control/check` with `GITHUB_TOKEN`, which starts no workflow, so `workflow_run` is how the gate hears that the check finished. Without a pull request number (`workflow_run`, a dispatch with an empty `pr`) the check job scans every open pull request into `live/**` and selects at most one, the lowest number, for review or merge; another one waits with `gate/t1` pending "queued behind pull request #n" until the next run. A dispatch with a number reviews that pull request again even after a review below 8. Concurrency: group `gate-t1`, `cancel-in-progress: false`, `queue: max`.

| Job | Model | Token and environment | Does |
| --- | --- | --- | --- |
| `check` | no | environment `control`, the App token; `GITHUB_TOKEN` contents read (the checkout) | `if: vars.MKT_CONTROL_ENABLED == 'true'`; first run step `switch.py require`; refuses a ref other than `main`; `gate_t1.py check --post`: decides (23.5), posts `gate/t1` when the decision changed it, builds the review bundle (`bundle.py`) and `vars.json`; uploads `gate-t1-check` |
| `review` | yes, read-only | environment `control` (`ANTHROPIC_API_KEY`); contents and pull-requests read | `fetch_control_memory.sh`, then `gate_t1.py model` (23.6); uploads `gate-t1-verdict` (`gate-t1.json`, `run.json`) |
| `post` | no | environment `control`, the App token; `GITHUB_TOKEN` contents read | `gate_t1.py post --post` with the check job's own bundle: validates the verdict (fail closed), writes the `gate-t1` ledger line, then posts `gate/t1` and upserts the comment; output `passed`; an error status with the App token when the step failed |
| `merge` | no | environment `control`, the App token; contents read | when `post` passed, or when the check found a passing review already (mode `merge`): `t1_merge.py run` (23.7) |

`MKT_CONTROL_BOT_LOGIN` reaches `check`, `post` and `merge` through env.

### 23.5 The decision (`gate_t1.decide`)

In this order; the first rule that fails decides. `gate/t1` is posted only when it differs from the newest `gate/t1` status on the head.

| Rule | Mode, status | When |
| --- | --- | --- |
| (none) | not-applicable, none | the base is not `live/`, the pull request is closed, merged or a draft |
| `unknown-lane` | fail, failure | `live/<slug>` names no known lane, or two lanes share the slug |
| `lane-not-registered` | fail | `policy/lanes.yaml` does not hold the lane (no `ship-<slug>`). The gate reads the registry with the lane core's parser (`lanes.registry.parse`, section 22.1), so a registry `ship.py` would refuse is an error here too |
| `fork-pr`, `not-agent-branch` | fail | the head is in another repository, or not on a `claude/` branch |
| `lane-closed`, `t1-off` | fail | a switch of the lane is not exactly `true` (nothing else is read) |
| `no-control-bot` | fail | `MKT_CONTROL_BOT_LOGIN` is not an App bot login (`<name>[bot]`, never `github-actions[bot]`); nothing else is read |
| `control-check` | wait, pending | no `control/check` status on the head, or the newest is pending |
| `control-check` | fail | the newest `control/check` is not success posted by `MKT_CONTROL_BOT_LOGIN` (`control-check`'s `app-copy` job) for this pull request (its description ends with " #<pr>") |
| `control-state` | error, error | `control/trust.yaml`, `state.json` or `kill.yaml` cannot be read or parsed |
| `pause-72h` | fail | `pause_72h` is true |
| 23.2 rules: `t1-action`, `t1-scope`, `instruction-found`, `card-invalid`, `card-tier`, `t1-agent`, `brief-missing`, `card-owner`, `brief-tier` | fail | the shape of 23.2, read from git objects (`gate_t1.pr_shape`) |
| `agent-not-on-lane` | fail | the card's agent is not in the lane's `agents` |
| `killed` | fail | a kill row covers the action (`gate_t1.kill_match`, the rules of section 22.4) |
| `frozen` | fail | a freeze row covers the action (`gate_t1.freeze_match`, 23.9) |
| `not-l2` | fail | 23.3 |
| `tier-above-t1` | fail | the router (`scripts/route.py`, `gate_t1.route_tier`) with floor T1, the agent's level, the card's confidence and `instruction_found`, and `untrusted_inputs` when the card cites or the pull request carries `inputs/untrusted/` text, gives a tier other than T1 (design rule 16: an external action with untrusted inputs is T2 or higher) |
| `no-reviewer`, `reviewer-asleep`, `reviewer-paused` | fail | 23.6: no reviewer, its agent file is not in `.claude/agents/` on `main`, or it is paused |
| `gate-ledger` | error, error | `control/ledger/controls.md` cannot be read |
| `gated-elsewhere` | fail | the action's newest `gate-t1` line (16.8) is for another pull request, unless a dispatch named this one: a pass never carries over to a new pull request with the same head, for example after you closed the first |
| (review result) | done, none | the action's newest `gate-t1` line is "below 8" or "no valid verdict" on this head and the newest `gate/t1` says the same, unless a dispatch named the pull request |
| `reviewed-below-8` | fail | the action's newest `gate-t1` line is "below 8" or "no valid verdict" on an earlier head of this pull request, unless a dispatch named it: one more push gets no new review |
| (review result) | merge, none | the newest `gate/t1` is a pass of 8 or more for this pull request posted by `MKT_CONTROL_BOT_LOGIN`, and the action's newest `gate-t1` line is that pass on this head: only the merge runs |
| (none) | review, pending "gate review by <reviewer> running" | everything above holds (a status by any other login, or for another pull request, is no review result) |

### 23.6 The review

The reviewer is the head of the agent's pod (`level` Head, or CMO for the leadership pod); when the agent is that head, its manager (`reportsTo`); none for the CMO and the controls. `gate_t1.py model` renders `.github/control/prompts/gate-t1.md` (render_prompt.py: values as data blocks; ids and paths only) and runs

```
claude -p --agent <reviewer> --setting-sources project --permission-mode dontAsk
       --allowedTools "Read,Grep,Glob" --disallowedTools "Bash,Write,Edit,MultiEdit,NotebookEdit,Agent,Task,WebFetch,WebSearch,Skill,Monitor,PowerShell,RemoteTrigger,SendMessage,CronCreate,PushNotification,Artifact"
       --max-turns 20 --max-budget-usd 1.00 --output-format json
```

with `ROLE=doer`, `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`, `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1`, every other `CLAUDE_CODE_*` variable, `CLAUDECODE`, `CLAUDE_PROJECT_DIR`, `LANE_VARS` and the hook test overrides removed, the pinned `MKT_CLAUDE_VERSION`, and a 900-second timeout. The limits are constants in `gate_t1.py`; no variable reaches them. The doer hooks apply: a kill row on the reviewer or its pod denies its tool calls and the gate fails closed. The session has no write tool: its final message is the verdict, and the runner (not the model) writes it to `.mkt/gate-t1/out/gate-t1.json` only when the message is one JSON object (alone or in one fenced block, no duplicate key, at most 64 KB). `run.json` holds the exit code, the timeout, whether a verdict was found and the result metadata; never the model's text.

`gate-t1.json`: `{"pr": 12, "head_sha": "<40 hex>", "score": 9, "reasons": ["..."]}`: exactly these keys, `pr` and `head_sha` equal to the pull request under review, `score` a whole number from 0 to 10, 1 to 5 reasons, each passing the free-text rules of section 16.4 (with the bundle's `inputs/untrusted/` text as the corpus a reason may not quote).

`post` first writes one `gate-t1` line in `control/ledger/controls.md` (16.8; refused without `MKT_CONTROL_BOT_LOGIN`), then posts `gate/t1` with the App token, description at most 140 characters ending with " #<pull request>": success "pass <n>/10 by <reviewer> #<pr>" when the score is 8 or more; failure "below 8: <n>/10 by <reviewer> #<pr>"; failure "no valid verdict from the gate review (fail closed) #<pr>" when the file is missing or invalid; error "gate-t1 could not post its result; see the workflow run" when the step fails. A result is never posted without its ledger line, so the gate can always tell the action's newest review. `gate_t1.review_result` reads these descriptions back; `ship.py` and `t1_merge.py` accept only a success "pass <n>/10 ... #<this pull request>" with n of 8 or more posted by `MKT_CONTROL_BOT_LOGIN`.

### 23.7 The merge (`t1_merge.py`)

The App token, at the moment of the merge, fail closed on any doubt: the control switch exactly `true`; the pull request open, not a draft, not merged, its head still `--head-sha`, in this repository, on a `claude/` branch; its base `live/<slug>` of a lane `policy/lanes.yaml` registers; both lane switches exactly `true`; `MKT_CONTROL_BOT_LOGIN` an App bot login (`no-control-bot`); on the head the newest `control/check` is success and the newest `gate/t1` a pass of 8 or more for this pull request, both by `MKT_CONTROL_BOT_LOGIN`; the REST file list has 23.2's shape; the action's newest `gate-t1` line in `control/ledger/controls.md` is that pass, on this pull request and head; the card at the head says tier T1, status done, the brief id and the action's sha256 (contents API); the agent is on the lane; no 72-hour pause (a missing `pause_72h` refuses), no kill row, no freeze row; the agent holds the lane at L2; the router keeps it at T1. Then `PUT pulls/<n>/merge` with `sha` = the gated head and `merge_method: merge`, so the push to `live/<slug>` is one merge commit adding one action, and the App token makes that push start `ship-<slug>` (a `GITHUB_TOKEN` push starts nothing). GitHub's 405, 409 or 422 is a refusal. Exit 0 merged (or already merged at that head), 1 refused, 2 error. It writes nothing on `control-state`.

### 23.8 The branch `live/<slug>` and its rulesets

Created from `main` by you when T1 goes on, kept equal to `main` and updated only while no T1 pull request is open. Two rulesets on `live/*`: (1) restrict updates, restrict deletions, block force pushes; bypass: Repository admin and the `mkt-control` App; (2) require a pull request with 0 approvals and the status checks `control/check` and `gate/t1`, each with the `mkt-control` App as its source (not "any source" and not GitHub Actions: a status by `github-actions[bot]` can come from any workflow); bypass: Repository admin, pull-request-only mode. `mkt-bot` can open a T1 pull request but cannot merge it; `mkt-control` is not on (2)'s bypass list, so it merges only with both statuses green. The environment `lane-<slug>` gets `live/<slug>` as a second deployment branch (section 22.8). `control-check.yml` runs on pull requests into `live/**` as well as `main` (section 16.1), so `control/check` reaches a T1 pull request; its precheck reads a T1 pull request with no `T2` or `T3` label as label tier T2, so a T1 card passes the tier rule.

### 23.9 Freeze paths

A freeze row in `control/state.json` `freezes`: `{"scope": "lane" | "agent", "target", "control", "reason", "by", "at"}`. A lane row names the lane by its slug (`dryrun-noop`; a verdict target is a lowercase slug without `:`); readers also accept the lane id and the tool slug, and an empty target freezes every lane. A row present is active; you lift it by removing the row on `control-state`. `ship.py`, `gate_t1.freeze_match` and `t1_merge.py` read rows the same way: lane (empty, id, slug, tool slug), agent, the agent's pod, the lane's channel; a row of any other scope, or that is not an object, covers everything (fail closed).

Writers, model never writing:

| Path | Proposes | Commits | Status |
| --- | --- | --- | --- |
| `control-sweep` | the `review` model job, in `sweep.json` `freezes`, as compliance_policy_reviewer (injection hits) or measurement_integrity_auditor (integrity pull requests) | `sweep_apply.py state`, no model, App token, `state_commit.update_state_json`, one `freeze` line; dropped unless the proposer holds `freeze=L3` and the scan's evidence names the agent (a lane freeze: an injection hit or integrity pull request that names no agent) | built (16.1, 16.4, 16.6) |
| `control-check` | the `review` model job, in the optional `freezes` list of `control-check.json` (the sweep shape, 16.4), as compliance_policy_reviewer or measurement_integrity_auditor | the `ledger` job after a model block: `freeze_commit.py plan` (no token), then `freeze_commit.py commit` (App token), through the sweep's writers | built |

`freeze_commit.py` reads the verdict file of the run's model artifact and the precheck job's own artifact (`precheck.json` and the bundle; never the bundle inside the model artifact, which the session could have edited). It validates the verdict with `verdict.py` (pr and head pinned to the precheck's, the bundle's `inputs/untrusted/` text as the corpus a reason may not quote); a missing or invalid verdict proposes nothing. Then each proposal must pass, in this order, or it is dropped with its rule id (a dropped proposal is a note in the step log and summary, never an error):

| Rule | Dropped when |
| --- | --- |
| `control-not-allowed` | the proposer is not compliance_policy_reviewer or measurement_integrity_auditor (roadmap: "as the Compliance and Policy Reviewer or the Measurement Integrity Auditor") |
| `scope-not-lane` | the scope is not `lane`: an agent freeze rests on the sweep's evidence, never on one pull request |
| `unknown-lane` | the target is not the slug of a lane of `policy/lanes.yaml` or of a lane id of `policy/scopes.yaml` (the checkout of main); a lane id with `:`, a tool slug alone and an empty target never pass (the verdict's slug rule refuses the first and the last) |
| `ambiguous-lane` | two known lanes have that slug |
| `no-block-finding` | the same verdict holds no `block` finding by the proposing control (its `controls` entry or the `findings` list) on a path of the pull request's bundle manifest; `control-unavailable` is no evidence |
| `lane-not-in-pr` | the lane is not this pull request's: neither the `lane` of an `actions/*.json` it adds or changes (read from the bundle's copy), nor a lane of the agent of a changed card (its lanes in `policy/lanes.yaml`, its `WL` and `spend` grants in `policy/scopes.yaml`) |
| `duplicate` | an earlier proposal of the same verdict names the lane |
| `no-freeze-lane` | (commit, after reading `control/trust.yaml` on `control-state`) the proposer is not at L3 holding `freeze=L3` (`ladder.control_holds_lane`, the sweep's rule) |

`commit` decides again from the same files (it trusts no file of an earlier step). It writes with the sweep's writers: `sweep_apply.freeze_state_update` adds `{"scope": "lane", "target": "<slug>", "control", "reason": "#<pr>: <reason>", "by": "control-check", "at"}` unless a row with that scope and target exists (one row per lane); then `sweep_apply.ledger_append_once` writes one `freeze` line per pull request and lane (16.8). A lane frozen earlier by someone else (the sweep, you, another pull request) gets no row and no line ("already frozen"). A rerun writes nothing twice; a run whose line was lost after its row was written writes the line once (the row's `by` and its `#<pr>:` prefix name the run's pull request). `commit` refuses inside a Claude Code session (`ROLE`, `CLAUDE_CODE_REMOTE`, `CLAUDECODE`; 23.13). Exit 0 done (also when every proposal was dropped), 1 refused, 2 error (the precheck, the policy files, `control/trust.yaml`, GitHub, `control-state`).

The `ledger` job's steps, in order: check out main; `switch.py require-var MKT_BOT_LOGIN`; downloads of `control-check-precheck` (also after a model block), `control-check-result` and `control-control-check` (both after a model block, `continue-on-error`); `ledger_check.py collect`; the App token when there are lines or the verdict was a block; `freeze_commit.py plan` (step `freeze`, outputs `freezes` and `commit`, no token); `ledger_check.py write` and `freeze_commit.py commit`, each with `!cancelled()` and the token step's success, so a failed block-line write does not hold a freeze back and a failed plan does not hold the block lines back. The freeze steps sit in the `ledger` job, not in a job of their own (COMPAT.md section 3): that job already is the no-model job after `post` with the environment `control` and the App token, and already runs after every model block; the cost is that no freeze is committed while `MKT_BOT_LOGIN` is unset (the pull request is blocked either way).

Roadmap: "the no-model job in `control-sweep` commits it". Committing a control-check proposal in the control-check `ledger` job keeps the freeze within the 4-hour check SLA instead of waiting for the next daily sweep. `sweep_apply.py` still accepts a sweep freeze from any control that holds `freeze=L3` (all five in the seed); restricting it to the two named controls, as `freeze_commit.PROPOSERS` does, is a one-line change in `sweep_apply.py`.

### 23.10 The lower-only path (`lower.py`)

The Budget Controller's lower-only actions, in a no-model job only (it refuses under `ROLE`, `CLAUDE_CODE_REMOTE` or `CLAUDECODE`). Two operations: `pause TARGET`, and `lower TARGET --to AMOUNT` strictly below the cap the adapter reads (no readable cap: refused). Never raise, keep, resume, create or delete: the adapter is wrapped in `LowerOnly`, which calls `read_cap()`, `pause()` and `lower()` only (section 22.2, the lower-only protocol) and nothing else on the adapter. Lanes: a lane of `policy/scopes.yaml` that `budget_controller` holds with scope `spend` and condition `lower-only`, or `dryrun:noop`. `control/trust.yaml` (control-state, or `--trust FILE`) must show `budget_controller` at L3 with `lower=L3`.

Adapters: `lower.ADAPTERS` maps a lane to its adapter module (`lanes.<module>`, whose `ADAPTER` passes `base.check_lower_adapter`); Phase 4 ships `dryrun:noop` only. Any other lane is refused "no adapter yet", and `--dry-run` on another lane uses the `dryrun:noop` adapter as a stand-in (`NoopAdapter`). The first real spend adapter adds its line to `ADAPTERS`.

The race. `lower()` is a conditional write (22.2). A read followed by a plain absolute write could raise a cap that someone lowered in between (100 read, lowered to 50 elsewhere, then set to 80). `LowerOnly` refuses an adapter without `CONDITIONAL_LOWER` before it reads anything, refuses on a conflict ("the cap changed between the read and the write"), and after a write that was performed, or whose outcome it cannot tell (an exception, a malformed result), reads the cap again: when it is unreadable or above the new value, it pauses the target and the record says so (`paused_after`, `after`). A result it cannot tell, or a pause after the write that does not report done, sets `doubt`. So a lower leaves the cap at or below what it was just before the write, or the target paused. The `dryrun:noop` adapter performs nothing, so it is never read back.

The key. A vendor adapter (`LOWER_KEY_REQUIRED`) is constructed with the spend-scope key, the secret `MKT_LANE_<SLUG>_KEY` of the spend lane's environment `lane-<slug>`, which only the heartbeat's `lower` job declares and passes to `lower.py` as `LOWER_LANE_KEY`. `lower.py` removes `LOWER_LANE_KEY` from its own environment before anything else, so no child process (`gh` for the ledger line or a page) inherits it, hands it to the adapter's constructor, and never prints or records it. `lower.py run` takes no key.

What never stops a lower. `lower.py` never reads `control/kill.yaml` or `control/state.json`: a kill row (any scope, `budget_controller` included), a freeze row, a takedown row and `pause_72h` never stop a pause or a lower. Lowering spend is always allowed: CLAUDE.md rule 14 ("controls hold L3 only for block, pause, freeze, lower and demote"), the roadmap's 72-hour rule ("T1 and T2 external actions pause; controls keep running"), the kill runbook ("STOP ALL as the Chief of Staff and the Budget Controller"), and an undo, which also only reduces what is live, is not stopped by them either (section 22.5). What stops the lower path: `MKT_CONTROL_ENABLED`, `MKT_GUARDRAILS_LOWER` and the lane switch `MKT_LANE_<SLUG>_ENABLED` while not exactly `true`, and `budget_controller` without `lower=L3` in `control/trust.yaml`.

Output: one JSON record (lane, target, op, from, to, would, performed, action id `lower-<12 hex>`, request hash, time; `deferred`, `doubt`, `paused_after` and `after` when they apply; the reason only in `--out`). The ledger line: time, action id, lane, `budget_controller`, `-`, `-`, request hash, outcome, `-`, through `state_commit.append_ledger_line` with `--workflow` (default `heartbeat`). The outcome is `done: <would>` when the vendor changed, `in-doubt: <would>` with a doubt, else `recorded (<lane>): would <would>`.

The reason never refuses an action (review finding L1): it is a label kept only in `--out`, so `lower.py` records it as one line of at most 140 characters, `no reason given` when it is empty, and `withheld: the reason failed the PII scan` when it fails the PII scan with the target skipped. The heartbeat's reason `guardrail <id>: <scope>` names the campaign for g02, and a pause is never lost to its label.

Vendor ids and the PII scan. A target (a campaign, ad set or card id, the form `[A-Za-z0-9][A-Za-z0-9._:-]{0,63}`) is written verbatim in the ledger outcome and in every page title and body, because you pause it by hand when the lower path cannot. A numeric vendor id passes the card number check of `scripts/lib/pii.py` about one time in ten (Luhn), so the writers take the ids a control script validated: `pii.scan(text, ids)` skips each whole occurrence of an id that fails the scan on its own and scans everything around it; `github.create_issue(..., ids)`, `ship.open_page(..., ids)` and `state_commit.append_ledger_line(..., ids)` pass them on. `lower.py` passes the target it validated, `heartbeat.py` the campaigns of a trip (`guardrails_eval.page_ids`). Free text is never an id (no space, at most 64 characters), and `control/state.json`, which every writer scans whole, never holds one (section 24.3).

Four subcommands (exit 0 done, 1 refused, 2 error):

| Subcommand | Where | Does |
| --- | --- | --- |
| `run --lane --target (--pause \| --to) --reason [--current] [--trust] [--dry-run] [--out] [--ledger --workflow]` | the heartbeat's check step (section 24.5), `GITHUB_TOKEN`, no key; or by hand | one action. On a lane whose adapter needs the key it performs nothing: while `MKT_GUARDRAILS_LOWER` and the lane switch (`LANE_VARS`) are exactly `true` it prints a record with `"deferred": "lower-job"` and exits 0; otherwise it refuses, naming the switch that is off ("pause it by hand"). A record with a doubt exits 2 |
| `plan --plan .mkt/heartbeat/plan.json` | check's planner step | from the plan's `guardrails.trips[].lower` records of trips that lower: the step outputs `lanes` (the matrix, compact JSON: per lane `id`, `slug`, `environment` `lane-<slug>`, `key` `MKT_LANE_<SLUG>_KEY`, `switch`) and `pauses` (per lane and target, one pause: `lane`, `target`, `reason`, `rows`, `mode`, `fired_at`, `crossing_age_seconds`, `sla_seconds`; two rows on one campaign give one pause with the strictest SLA and the oldest crossing), and `count`. A lane is planned only when `MKT_GUARDRAILS_LOWER` is exactly `true`, its switch is exactly `true`, it is a lower-only spend lane with an adapter; a dry-run plan plans only `dryrun:noop` (the replayed ledger is not real spend). At most 20 lanes and 50 pauses (more is an error, the first ones planned). A case variant of `MKT_GUARDRAILS_LOWER`, an unreadable plan or a bad record exits 2 with `lanes` `[]` |
| `job [--lane] [--now] [--trust] [--out] [--workflow]` | the `lower` job, one matrix lane, `lane-<slug>`, the App token | the pauses of `LOWER_PAUSES` for the lane `LOWER_LANE`, with `LOWER_LANE_KEY`. Refuses (exit 1, nothing paused) unless `MKT_GUARDRAILS_LOWER` and the lane switch (`LANE_VARS`) are exactly `true`, the lane is a lower-only spend lane with an adapter, a vendor adapter has its key, and `budget_controller` holds `lower=L3`; refuses a pause of a dry-run plan on a vendor lane. Each pause goes through `lower_action()`, then one ledger line. Every refusal, failure and doubt opens one `page` issue (App token, assigned to `MKT_OWNER_LOGIN` with an @mention, an open issue with the same title reused): `page: lower <target> on <lane> not paused`, saying to pause it by hand. It prints per pause the latency from the crossing (`crossing_age_seconds` plus the time since `fired_at` plus its own time) and whether it is within the row's SLA, also in the run summary. `--now` fixes the job's start (drills and tests). Exit 2 when a ledger line or a page could not be written or a pause is in doubt |
| `failed` | the `lower-failed` job, `GITHUB_TOKEN` (issues write), no environment, no secret | when check planned a lane and the `lower` job did not end in success (section 24.5): from `LOWER_LANES`, `LOWER_PAUSES` and `LOWER_RESULT` (`needs.lower.result`) it opens one `page` issue `page: lower job did not finish for <lanes> <date>` (the lanes joined by `, `, or `<n> lanes` past 100 characters; the date in `MKT_TZ`, UTC with a bad zone; an open issue with the same title reused), assigned to `MKT_OWNER_LOGIN` with an @mention, that lists every planned pause (target, lane, rows, mode) to pause by hand and the lane environments to fix. Inputs it cannot read are listed on the page; it still opens. `LOWER_RESULT` `success`: nothing to page. Exit 2 when the page could not be opened |

### 23.11 Takedown rows and the dispatch

A takedown row in `control/state.json` `takedowns`: `{"action_id", "lane", "reason", "at", "by"}`; `action_id` the brief id of `actions/<id>.json`; `lane` a lane of `policy/lanes.yaml` with `undo: yes`; `reason` one line of 1 to 140 characters, PII-free; `at` UTC `YYYY-MM-DDTHH:MM:SSZ`; `by` `owner` or a control id. The dispatcher sets `dispatched_at` (its newest dispatch) and `workflow` (`undo-<slug>.yml`) on every row of an id it dispatched. A row names its action for good: `ship.py` refuses an action any takedown row names (rule `takedown`, 22.4), dispatched or not, so a ship refused earlier and re-run after the row never goes live.

A takedown closes on its outcome, never on its dispatch. `takedown_dispatch.py run` (the heartbeat's `Dispatch takedowns` step, every run, the App token with Actions write, the repository variables as `LANE_VARS`) reads, for the first valid row of each action id, the lines of that id on the row's lane in `control/ledger/actions.md` (`ship.action_state`):

| State | When | What the run does |
| --- | --- | --- |
| `done` | an `undone` line after the `shipped` line | nothing |
| `held` | no `shipped` line and no open ship attempt | nothing: nothing is live, and ship refuses the action |
| `in-doubt` | a ship (`started`, no outcome) or an undo (`undo-started`, no outcome) is open | nothing: `undo-<slug>` refuses until you append the outcome line by hand |
| `waiting` | live, dispatched, and the undo run wrote a line since `dispatched_at` (it refused, failed or is in doubt, and paged) or `dispatched_at` is under 45 minutes old | nothing |
| `live` | live, never dispatched, or dispatched 45 minutes ago or more with no undo line since (the run never started, or GitHub lost it) | `POST actions/workflows/undo-<slug>.yml/dispatches` with `{"ref": "main", "inputs": {"action_id": "<id>"}}`, then one `state_commit` write (message `heartbeat: state.json takedowns dispatched <n>`) marks the dispatched ids |

Before a dispatch the run reads the lane switch `MKT_LANE_<SLUG>_ENABLED` from `LANE_VARS`. While it is not exactly `true` the undo job would not start (its `if`), so a live takedown is listed under `shut`, nothing is sent and nothing is marked; the heartbeat pages "takedown blocked <id>" and the run exits 2. When the lane opens, the next run dispatches it. A row whose action is not `done` or `held` 90 minutes after `at` is listed under `late`, whatever `dispatched_at` says; the heartbeat pages "takedown late <id>". When `control/ledger/actions.md` cannot be read, every valid row is treated as live (dispatched when due, late by time) and the run exits 2. Delivery is at least once (a dispatch whose mark failed is sent again; `undo-<slug>` exits 0 for an id already undone). An invalid row is reported and never dispatched. Prints `{"dispatched", "done", "held", "waiting", "in_doubt", "shut", "failed", "invalid", "late", "dry_run", "marked", "ledger"}`; exit 2 when a dispatch failed, a row is invalid, a live lane is shut, the ledger cannot be read or the mark failed. `--dry-run` sends and writes nothing. `add` appends one row (one per action id), `pending` reads only and prints each row's state. Target: a row lands as a dispatch before the next :47 run, the undo before `at` + 2 hours.

### 23.12 The daily digest (`t1_digest.py`)

`t1_digest.py run` (the heartbeat's lanes step, `GITHUB_TOKEN`, every hourly run) looks at each of the last 7 whole UTC days, yesterday included, oldest first. For a day it lists every pull request into `live/<slug>` of a known lane merged that day, each added `actions/<id>.json`, the card's agent at the head, the `gate/t1` score (the newest pass for that pull request created by `MKT_CONTROL_BOT_LOGIN`, section 23.4), the newest outcome in `control/ledger/actions.md`, and the undo link `<server>/<repo>/actions/workflows/undo-<slug>.yml` with the action id to enter. It opens one issue "T1 digest <YYYY-MM-DD>" (the day covered) per day that had a T1 action and has no issue of that title yet, assigned to `MKT_OWNER_LOGIN` with an @mention, no label. One digest per whole UTC day, so a late run leaves no gap, and a day whose hourly runs all failed (or had the switch off) is digested by the first run that works within 7 days. `--date` digests that one day only. Prints `{"days": [{"title", "actions", "created", "window", "existing" or "issue"}], "created", "dry_run"}`.

### 23.13 Only no-model jobs act

`gate_t1.py`, `t1_merge.py`, `t1_digest.py`, `takedown_dispatch.py`, `lower.py` and `freeze_commit.py commit` refuse to run (exit 1) when `ROLE`, `CLAUDE_CODE_REMOTE` or `CLAUDECODE` is set (`gate_t1.session_guard`): a model job sets `ROLE`, Claude Code sets `CLAUDECODE` in its Bash tool, and a session cannot run a `.py` file anyway (section 10). The gate's model job has no write tool and holds no App secret, no lane key and no lane switch.

## 24. Numeric guardrails (Phase 4, dry run)

Roadmap Phase 4, "Work: numeric guardrails, dry run": "The heartbeat evaluates the numeric rows (about 20) with no model from the ledgers and the read APIs, with edge triggers. [...] The rows whose executor is you only page. The rows with a 15-minute SLA run on a second heartbeat schedule, `*/15 * * * *`, switched on only while a paid campaign runs [...] In P4 the job runs against a replayed ledger or a zero-budget test campaign." G4: "The numeric guardrail job ran green for 7 days on the dry run, and one forced trip paused the test campaign within the SLA."

### 24.1 Where it runs

`scripts/control/heartbeat.py check` calls `guardrails_eval.evaluate()` in every heartbeat run, after checks (a) to (d) of section 16.1 (expected runs, the `control/check` SLA, the run ceiling, the 72-hour rule). A run started by the second schedule (`github.event.schedule` is `*/15 * * * *`, passed as `HEARTBEAT_SCHEDULE`) evaluates only the rows with a 15-minute SLA and skips (a) to (d). `heartbeat.yml` always declares the second schedule; its runs start only while the variable `MKT_GUARDRAILS_15MIN` is `true` (the check job's `if` skips them without a runner otherwise, so a skipped run bills nothing), and `heartbeat.py check` stops a 15-minute run red when the value is a case variant such as `TRUE`. You set the variable in the week before the first paid dollar (G4b) and delete it when the paid campaign ends; it runs about 96 times a day while set. The switch is a variable, not an edit of `heartbeat.yml`, because the file is template-owned (section 25.1): a monthly template sync would comment a product's uncommented line out again and turn the sub-hour guardrails off while paid runs.

| Mode | `MKT_GUARDRAILS_MODE` | Inputs |
| --- | --- | --- |
| dry run | `dry-run`, or unset or empty | the replayed ledger `tests/fixtures/guardrails/replayed-ledger/` in the checkout of `main` (24.4) |
| live | `live` | `memory/08-channel-ledger.md` in the checkout of `main`; `control/ledger/actions.md` on `control-state` (contents API, `GITHUB_TOKEN`). No read API exists yet, so the rows that need readings are skipped with a note |

Any other value is an error (the run shows red) and runs the dry run. In live mode only rows with `active: yes` run; the dry run evaluates every numeric row whatever `active` says.

### 24.2 Which rows run

A `kind: numeric` row of `guardrails.yaml` runs when all of these hold; otherwise it is skipped with a note in the plan and the run stays green:

1. It has a coded rule (`RULES` in `guardrails_eval.py`) and its `trigger` text equals the rule's text. An owner edit to a trigger skips the row ("the trigger text differs") until the code follows.
2. Its input exists in this mode (24.1).
3. A row whose trigger names a cap (g01, g02, g03, g04, g27) has a number in `threshold`. `needs: ...` and an empty threshold skip the row. A threshold that is not a number of 0 or more is an error. In the dry run, `replay.yaml` supplies the cap thresholds. The other rows carry their numbers in the trigger; a `threshold` on them is ignored with a note.

| Row | Family | Input | Rule as coded |
| --- | --- | --- | --- |
| g01 | `cap_ratio_days` | readings, per channel | trailing 7-day spend / activations above the threshold at the clock and at the end of each of the two days before, with 50 or more activations in the 7 days at the clock |
| g02 | `spend_no_result` | readings, per campaign | spend since the campaign's first reading above the threshold, with 0 activations |
| g03 | `absolute_cap` | readings, per lane | today's spend (`MKT_TZ` day) above the threshold |
| g04 | `absolute_cap` | readings, all lanes | this month's spend at or above the threshold (90 percent of the cap): page, "further spend moves to T2"; at or above threshold / 0.9 (the cap): pause every campaign with spend this month |
| g05 | `drop_dod_flat` | readings, all | conversions down 50 percent or more yesterday against the day before, with spend within 10 percent; or events down 20 percent or more in the last hour against the hour before |
| g06 | `latest_week_over` | reconciliation table | the newest complete week's variance above 15 percent (computed from conversions and payments when the column is empty) |
| g07 | `share_week` | Ledger table | users of channels `untracked`, `unattributed` or `unknown` over all users of the newest complete week above 20 percent, with 100 or more users |
| g12 | `pct_drop_wow` | Ledger table | paid / activated (50 or more activated in the baseline week) or paid / users (500 or more users) down 25 percent or more against the week before; "after a change" is not checked |
| g13 | `pct_drop_wow` | readings, channel `organic` | clicks of the last complete week down 25 percent or more against the week before, with 200 or more clicks in that week |
| g18 | `event_count` | actions ledger, per lane | one or more vendor actions (section 22.6) whose word is `rejected`, `disapproved`, `flagged`, `warning`, `strike` or `suspended` in the last 7 days |
| g19 | `event_share` | actions ledger, per lane | `rejected` or `disapproved` words above 10 percent of 10 or more vendor actions (section 22.6) in the last 7 days |
| g27 | `cap_ratio_months` | Ledger table | spend / incremental activations (spend / incremental cost per activation per week row) above the threshold in each of the last 2 complete months |

Skipped with "no input" (none of the three sources holds it): g08, g09, g10, g11, g14, g15, g16, g20, g21, g22, g24. Evaluated elsewhere: g28 (the heartbeat's 72-hour rule), g29 (the `kill` workflow). The four text rows stay with `control-check` and the sweep.

A week is complete when its 7 days ended at or before the clock (local midnight in `MKT_TZ`). A reading time-stamped 00:00:00 ends the day before.

### 24.3 Edge triggers and the state

A result is over, under, or undecided (no data, a sample under the minimum). A trigger fires once when its result is over and its key is not stored; it re-arms (the key is removed) when the result is under; an undecided result, a skipped row and a scope with no result leave the key as it is. Keys are `<row id>/<scope>`, such as `g03/dryrun:noop`, `g04/all-at-cap`. When that fails the PII scan, the key is `<row id>/id-<16 hex>`, the first 16 hex digits of the SHA-256 of the scope (`guardrails_eval.trigger_key`): a g02 scope is a campaign id, a numeric one passes the card number check about one time in ten, and every control-state writer scans the whole `state.json`, so the file never holds it (the page names the campaign, section 23.10). The page marker `<!-- heartbeat guardrail-<key with - for /> <date> -->` uses the same key.

`control/state.json` gains one optional key, written only by the heartbeat's `apply` step through `state_commit.update_state_json`, in its own commit after the runs and owner fields:

```json
{"guardrail_state": {"dry-run": {"g03/dryrun:noop": {"fired_at": "2026-10-12T10:15:00Z", "ledger_at": "2026-10-12T10:15:00Z", "value": 6.0, "threshold": 3.95}}}}
```

One map per mode, so switching modes carries no fired trigger across. An empty map is removed, and so is an empty `guardrail_state`. When the stored state cannot be read, the run evaluates from an empty state (a trigger may page again; the page title deduplicates it within the day). When `apply` cannot write the edge, it fails red after the other writes and the next run fires again: a missed write repeats a page, it never hides one.

### 24.4 The replayed ledger

`tests/fixtures/guardrails/replayed-ledger/`: `replay.yaml` (`start`, `span_days`, `thresholds:` a list of `id`, `threshold`, `from`), `readings.md` (tables `Readings` and `Forced readings`, columns `time (UTC) | lane | channel | campaign | spend USD | activations | conversions | events | clicks`; each row is the increment since the campaign's previous reading, ending at `time`), `memory/08-channel-ledger.md` and `control/ledger/actions.md` in the formats of the files they stand in for. The template's replay: four weeks of a zero-budget test campaign `dryrun-test-1` on `dryrun:noop` (0.10 USD an hour), a 100 USD monthly paid cap and a payback-proxy cap of 20 USD per activation; window 2026-10-05 for 14 days.

The clock is mapped into `[start, start + span_days)` by whole spans (`ledger clock = now - k x span`), so the hourly run replays the window again and again on the same weekday and hour. A forced reading keeps its absolute UTC time minus the same `k x span`. Every row stays under its trigger at every hour of the window, in any zone: the dry run runs green. Without the folder (a checkout without `tests/`), the dry run evaluates nothing and says so in a note.

### 24.5 What a trip does

Every trip opens one page through the heartbeat's page machinery: title `page: guardrail <id> <scope> <date>` (`(dry run)` after the scope in the dry run), priority first for 15-minute rows, at most one per title per day. The body names the row, the value, the threshold, the crossing time, the latency, the SLA and the action taken. The scope and each campaign are written verbatim; the page is opened with the campaigns as ids the PII scan skips (`guardrails_eval.page_ids`, section 23.10).

| Executor in `guardrails.yaml` | Action |
| --- | --- |
| names `budget_controller` | for each campaign with spend in scope: `python3 scripts/control/lower.py run --lane <lane> --target <campaign> --pause --reason "guardrail <id>: <scope>" [--dry-run]` (section 23.10), `--dry-run` unless the mode is live, from the check step with `GITHUB_TOKEN` (lower.py reads `control/trust.yaml` on `control-state`). Exception: g04 at 90 percent only pages. On a lane whose adapter needs the spend-scope key, the check step holds none: `lower.py run` answers `deferred` while the `lower` job will run (both switches on) and the page says "the heartbeat's `lower` job pauses `<target>` on `<lane>` with the lane's spend-scope key"; otherwise it refuses and the page says to pause by hand |
| `human` | page only, with the row's action text ("This row is yours") |
| any other control | page only; the heartbeat names the executor and the row's action |

`lower.py` absent: nothing is called and the page says to pause by hand. A non-zero exit is an error (red run) with lower.py's reason. Latency: the ledger clock minus the crossing time (the reading that took the value over), plus the run's own time up to the end of the lower.py call; `within_sla` compares it with the row's `sla`.

No step of the check job holds a lane key. A live lower from the check step reaches only an adapter that needs none (`dryrun:noop`); a vendor lane's pause is deferred to the `lower` job.

**The `lower` job (G4b).** Built in the template, never in a product: `heartbeat.yml` is template-owned (section 25.1), so a product-local job would be removed by the next template sync. Its gates are variables, so the file is the same in every product.

| Item | Value |
| --- | --- |
| Input | the check job's outputs `lower_lanes` and `lower_pauses`, from its planner step (`lower.py plan --plan .mkt/heartbeat/plan.json`, `MKT_GUARDRAILS_LOWER` and `LANE_VARS` in env; after apply and before the takedowns, `if: !cancelled() && steps.check.outcome == 'success'`, so a pause never waits for the control-state write). Job outputs, not an artifact |
| `if` | `!cancelled() && vars.MKT_CONTROL_ENABLED == 'true' && vars.MKT_GUARDRAILS_LOWER == 'true' && needs.check.outputs.lower_lanes != '' && needs.check.outputs.lower_lanes != '[]'`: off, nothing planned or a check that never planned starts no runner; a failed apply does not hold a planned pause. GitHub evaluates the job's `if` before it applies the matrix |
| Matrix | `strategy.matrix.lane: ${{ fromJSON(needs.check.outputs.lower_lanes) }}`, `fail-fast: false`: one job per planned lane. An Actions environment is per job, so one job could hold one lane's key only |
| Environment | `${{ matrix.lane.environment }}`, the lane's `lane-<slug>` (deployment branches: `main`): its key secret and the App secrets |
| Job | `needs: check`, no model, `timeout-minutes: 10`, `permissions: contents: read` |
| Steps | check out `main` (no stored credentials); `switch.py require` (a case variant of the control switch stops red before the token); mint the App token; `lower.py job --workflow heartbeat` with `GH_TOKEN` (the App token), `LOWER_LANE` (`matrix.lane.id`), `LOWER_PAUSES`, `LOWER_LANE_KEY` (`${{ secrets[matrix.lane.key] }}`), `LANE_VARS` (`toJSON(vars)`) and `MKT_GUARDRAILS_LOWER` in env; `MKT_TZ` and `MKT_OWNER_LOGIN` in the job's env |

**The `lower-failed` job (review finding L2).** A `lower` job that fails before `lower.py` runs (the App token from an empty `lane-<slug>`, the switch step, the runner) opens no page of its own, and the trigger already fired in check's apply, so no later run plans the pause again. `lower-failed` closes that gap:

| Item | Value |
| --- | --- |
| `if` | `!cancelled() && vars.MKT_CONTROL_ENABLED == 'true' && needs.check.outputs.lower_lanes != '' && needs.check.outputs.lower_lanes != '[]' && needs.lower.result != 'success'`: check planned a lane and the `lower` job ended `failure`, `cancelled` or `skipped` (any matrix job failed). Nothing planned, the switch off, or a cancelled run: no runner |
| Job | `needs: [check, lower]`, no model, no environment, no secret, `timeout-minutes: 5`, `permissions: contents: read, issues: write`; `MKT_TZ` and `MKT_OWNER_LOGIN` in the job's env |
| Steps | check out `main` (no stored credentials); `switch.py require`; `lower.py failed` with `GH_TOKEN` (`GITHUB_TOKEN`), `LOWER_LANES` and `LOWER_PAUSES` (check's outputs) and `LOWER_RESULT` (`needs.lower.result`) in env (section 23.10) |

The page lists every planned pause to pause by hand. When `lower.py` ran and paged its own refusals, this page comes in addition: the run and those pages say what happened to each pause.

In a dry-run plan only `dryrun:noop` is planned: its adapter calls nothing and needs no key, so a forced reading on GitHub drills the whole job (the environment `lane-dryrun-noop`, the App token, the ledger line) while `MKT_GUARDRAILS_LOWER` and `MKT_LANE_DRYRUN_NOOP_ENABLED` are `true`. A vendor lane is planned only in a live plan. Latency: the lower job reports its own, from the crossing to the end of its pause, in its run summary; on GitHub it includes the job's runner start after check.

### 24.6 The plan, the CLI and the lane duties

The heartbeat plan (`.mkt/heartbeat/plan.json`) gains `schedule` (`hourly` or `15min`) and `guardrails`: `mode`, `schedule`, `replay`, `clock`, `ledger_clock`, `counts`, `skipped` (id, status, note), `trips` (id, key, scope, value, threshold, unit, sla, schedule, does, lanes, lower, crossed_at, fired_at, latency_seconds, within_sla, notes; each `lower` record also carries what the `lower` job reads: `row`, `key`, `reason`, `fired_at`, `crossing_age_seconds`, the seconds from the crossing to the run's clock in ledger time, and `sla_seconds`), `rearmed`, `state_changes` (`set`, `clear`). `heartbeat.py check` takes `--replay DIR` and `--lower PATH` (drills).

`guardrails_eval.py evaluate [--mode] [--replay DIR] [--clock ISO] [--schedule hourly|15min] [--state FILE [--write-state]] [--guardrails FILE] [--channel-ledger FILE] [--actions-ledger FILE] [--lower PATH | --no-lower] [--trust FILE] [--zone NAME] [--out FILE]` prints the result JSON. `--state` takes a whole `state.json` or a `guardrail_state` object. Exit 0 done, 1 refused (live with `--replay`), 2 an error.

The P4 lane duties, each only when its script exists (absent means nothing to do), and skipped with a note when `ROLE`, `CLAUDE_CODE_REMOTE` or `CLAUDECODE` is set (the scripts refuse there; the heartbeat job sets none):

| Script | Step and token | When |
| --- | --- | --- |
| `scripts/control/takedown_dispatch.py run --workflow heartbeat` (section 23.11) | `heartbeat.py takedowns`, its own step `Dispatch takedowns` after the token step, the App token (it dispatches `undo-<slug>`, marks the row and pages) and `LANE_VARS` (`toJSON(vars)`, for the lane switches); it reads no plan, so it runs even when the check step or apply failed (`if: !cancelled() && steps.app.outcome == 'success'`; the token step runs after a failed check, never after a failed switch step) | every run; no `--dry-run`: a takedown row is an instruction from a control or the owner; a shut lane is never dispatched, it pages |
| `scripts/control/t1_digest.py run` (section 23.12) | `heartbeat.py lanes`, step `T1 digest`, `GITHUB_TOKEN`; runs when the check step succeeded, even when apply failed | hourly runs only |

Check (g) of the heartbeat, in the takedowns step from the dispatch's result: a takedown whose action is not undone (or held) 90 minutes after its `at`, whatever `dispatched_at` says, pages `page: takedown late <action id> <date>`; a live takedown on a shut lane pages `page: takedown blocked <action id> <date>`. One page per title per day; with a bad `MKT_TZ` the step pages with UTC dates and exits 2.

### 24.7 The forced-trip drill

`tests/integration/forced_trip_drill.sh [--keep] [--clock ISO] [--start-delay SECONDS]`, owner-run, no network, no real `gh`, a temporary copy of `scripts/`, `design/`, `policy/`, `control-state-layout/`, `guardrails.yaml` and the replayed ledger, the fake gh of `tests/control_lib/fakes.py`. Pass: five steps PASS and exit 0. (1) `guardrails_eval.py` on the replay 10 minutes before the forced reading: 11 rows evaluated, no trip. (2) A forced reading of 5.00 USD on `dryrun-test-1` at the clock; the heartbeat run of the next quarter hour (as the 15-minute schedule runs it) fires g03 once, opens one page, and `lower.py` pauses `dryrun-test-1` on `dryrun:noop` with `--dry-run` (exit 0, performed false); apply writes `guardrail_state`. Then the `lower` job's code path with `MKT_GUARDRAILS_LOWER` and `MKT_LANE_DRYRUN_NOOP_ENABLED` `true`: the planner plans one lane, `dryrun:noop` in `lane-dryrun-noop`, with the one pause, and `lower.py job` records it (performed false) and writes one `control/ledger/actions.md` line, while control-state holds a kill row of scope `all`, a freeze of the lane and `pause_72h` true; no page. (3) The next quarter hour: held, no page, no lower.py call, no lane planned. (4) The next day: re-armed. (5) The latency from the crossing to the end of the lower.py call, and to the end of the lower job's pause (taken to start when check ends; its runner start on GitHub adds to it), is within 900 s. It prints its line for `ledger/drills.md`. It refuses under `ROLE`, `CLAUDE_CODE_REMOTE` or `GITHUB_ACTIONS` (owner tool) and under `CLAUDECODE` (`lower.py` refuses inside a Claude Code session).

On GitHub (G4): set `MKT_GUARDRAILS_MODE` unset or `dry-run`, set `MKT_GUARDRAILS_15MIN` to `true` (delete it after the drill; to drill the `lower` job too, also `MKT_GUARDRAILS_LOWER` and `MKT_LANE_DRYRUN_NOOP_ENABLED`, with the App secrets copied into `lane-dryrun-noop`), and merge an owner PR that adds one row under `## Forced readings` in `tests/fixtures/guardrails/replayed-ledger/readings.md`, time-stamped a few minutes after the expected merge, such as `| 2026-11-04T10:05:00Z | dryrun:noop | test | dryrun-test-1 | 5.00 | 0 | 0 | 0 | 0 |`. The first run after that time pages and calls lower.py; the run summary prints the latency. Remove the row by a second PR.

## 25. Template sync and product isolation (Phase 5)

Roadmap Phase 5: "Template sync. A monthly PR from the template to each product repository, one way, excluding `memory/` and `control-state`. A product-local fix goes to the template first." and "the isolation drill: a canary secret set in product 1's environment never appears in a product 2 session; a product 2 session's call to product 1's repository returns the proxy's 403; a grep of both repositories for the other product's identifiers finds nothing". Your steps: [runbooks/template-sync.md](../runbooks/template-sync.md), [runbooks/new-product.md](../runbooks/new-product.md), [runbooks/phase5.md](../runbooks/phase5.md).

### 25.1 `scripts/template_sync.sh`

Owner tool (wrapper of `scripts/template_sync.py`), run in a clone of the product repository. `scripts/template_sync.sh [--template REF|DIR] [--date YYYY-MM-DD] [--dry-run]`. `--template` is a git ref in the clone (default `template/main`, after `git remote add template <url>` and `git fetch template`) or the path of a local clone of the template, whose branch `main` is read. `--date` names the branch (default today in `MKT_TZ`, else UTC). `--pack <id>` syncs one department pack instead (section 26.6).

It compares the template's commit with the clone's `HEAD`, path by path (`git ls-tree`: mode and blob id), and classifies every path (`template_sync.classify`):

| Class | Paths | What the sync does |
| --- | --- | --- |
| `excluded` (product-owned) | `memory/`, `plan/`, `briefs/`, `cards/`, `drafts/`, `actions/`, `inputs/`, `ledger/`, `reports/`, `asks/`, `directives/`, `design/agent-models.json`, `policy/lanes.yaml` | Never written. The summary counts the files that differ. |
| `seeded` | `policy/analytics-queries/` and `policy/search-console/` (`SEEDED_DIRS`); `memory/18-revenue-ledger.md` and `memory/19-company-plan.md` (`SEEDED_FILES`, the memory sections added after a product's Day 0, section 8; a seeded file is named before the product-owned folders, so it is the one part of `memory/` the sync adds) | Product-owned: the named queries of section 10, written against one product's event schema, which the product adapts by owner PR, and the product-term list of the Search Console snapshot (section 21), which the template ships with no word. A path the template has and the product lacks is added (same blob, same mode) only when the product's history never held it (`git log -1 HEAD -- <path>` is empty), so a product created before the template had the file gets it, and a file the product deleted stays deleted. A path the product has is never written. The summary lists seeded paths apart from added ones; the commit message counts them; the next steps say to check them against the product (row D72). A later template fix to a query the product has reaches it only by hand. |
| `regenerated` | `.claude/agents/`, `agents-dormant/`, `policy/scopes.yaml` | Never copied: the generator's output for the product's enable list, model map and trust levels (section 19). `scripts/gen_agents.sh --trust-ref origin/control-state` writes them after the sync. |
| `merged` | `guardrails.yaml`, `CLAUDE.md`, `COMPAT.md`, `policy/mandate.yaml` | `guardrails.yaml`: the template's file (comments, rows, keys, wording) with the product's values: every `router:` value, each row's `threshold` and `active` and its `# fill_guardrails <id>:` lines, each `expected:` row's `days` and its expected-by key (`expected_by_local` or `expected_by_utc`, whichever the product uses). Rows and expected entries only the template has come in as the template has them; those only the product has are kept at the end of their list with a note; a `router:` key or a top-level key only the product has is dropped with a note. The result is parsed with `scripts/lib/miniyaml.py` and compared key by key with both inputs before anything is written. `CLAUDE.md`: the template's file with the product's first paragraph under the title, which Phase 1 week 1 fills with the product's name. `COMPAT.md` (`template_sync.merge_compat`): the product's file is the base and every line stays byte for byte (its Day 0 results, dates, evidence). From the template come the entries the product lacks, keyed by id: table rows whose first cell is an id (one to three capital letters, then digits: `D69`, `F11`), inserted after the product row that precedes them in the template's table (tables matched by header row within a section), else at the table's end; numbered items of "Interpretations and deviations" with their continuation lines, in numeric order, with the paragraph that opens a new group of items; tables and `## ` sections (matched by heading without its number) the product lacks, with their rows, a new section at the end. A template entry whose id the product has is not copied, whatever its wording; a note counts those whose filled cells differ. A template table row without an id (the shared items of section 4) is never copied; when the product's matching table has no row with the same first cell, a note names its template line and the next steps say to add it by hand if it applies. A repeated id, item number, heading or table header, a table line outside a table, an unclosed fence, or a template table or section whose rows the product holds under another header stops the sync (exit 2). The result is re-parsed and must hold every product line in order, the union of the ids, and be stable under a second merge. `policy/mandate.yaml` (`template_sync.merge_mandate`, section 29.1): the product's mandate with every value kept, because each value is your approval: the modes, the envelopes, the headcounts, the delegation table, the ceilings, the lanes, the objective and the limits. A department that only the template's mandate names gets the template's row in the template's order, and that row must be at mode A with no number: the sync never raises a mode, delegates a class or opens a lane. When nothing is added the file stays byte for byte; otherwise it is written again in its one form. A row only the product has is kept at the end, with a note. A template mandate in a form the product's code does not read yet is held back with a note, and the next sync brings it, after the code that came with this one has merged. A product mandate that does not hold its form stops the sync (exit 2). |
| `pack` | `packs/` | The source of the other departments' packs (section 26). The marketing sync keeps it as the template's copy, as a template-owned file: the template's tests read `packs/`, and they run in every product. `scripts/template_sync.sh --pack <id>` installs one pack into another repository (26.6). |
| `template` (template-owned) | everything else | The product's entry becomes the template's: same blob, same mode. A path only the product has is deleted when the template's history holds it (the template removed it); otherwise it stays and is listed as product-only. A submodule stops the sync. A product therefore never switches anything by editing a template-owned file: the switches are repository variables (the heartbeat's 15-minute schedule is `MKT_GUARDRAILS_15MIN`, section 24.1), and a change the product needs goes to the template first. |

The sync reads every list of paths with `-z` and never copies a template path whose name `bad_path_name` refuses (section 3): it stops (exit 2) and names the path with escapes; the owner renames it in the template.

The `control-state` branch is never read or written. `control-state-layout/` is template-owned: when it changes, the next steps say to apply the change to `control-state` by hand; the branch is never re-initialised.

Held back: when the sync changes a file of `GENERATOR_CODE` (the list in `scripts/checks/agents-drift.py`, section 19) and `design/spec.json` together, `design/spec.json` stays out of this sync. `agents-drift` checks the pull request with the base's generator, so the new design lands in a second sync after the merge, regenerated by the new generator.

Refusals, exit 1, nothing written: uncommitted or untracked changes (`git status --porcelain --untracked-files=all`); `HEAD` not on `main`; `main` different from `origin/main` (when it exists); `template-sync/<date>` exists locally or on `origin` (not checked by `--dry-run`); the source's `memory/00-intake.md` has a `product_type` (the source is a product: the sync runs one way). Exit 2: `ROLE`, `CLAUDE_CODE_REMOTE` or `GITHUB_ACTIONS` set; a usage error; a `--template` that is neither a commit nor a clone with `main`, or that names the clone itself; a merged file that does not parse or cannot be merged. Exit 0: the branch was written, the dry run printed its plan, or nothing differs ("no change").

The write: a temporary index from `HEAD`, `git update-index --index-info` with the template's blob ids (blobs from a local clone are copied with `git hash-object -w` and must hash to the same id), the merged blobs and the deletions, `git write-tree`, `git commit-tree -p HEAD`, then `git update-ref refs/heads/template-sync/<date> <commit> ""` (create only) and a checkout of the branch. The commit message names the template commit. The working tree is untouched until the checkout of the finished commit. It never pushes and never calls `gh`; it prints the next steps: regenerate (or, when the generator's code changed, regenerate in its own pull request after the merge), run the tests, `git push origin template-sync/<date>`, open the pull request by hand (the compare URL when the origin is on github.com), apply `control-state-layout/` changes, run the sync again for a held-back spec, run `scripts/fill_guardrails.sh` for new cap rows.

`template-sync/` is outside `claude/`, so the pull request is an owner PR: `protected-paths` and `control/check` report "not applicable (owner PR)"; `intake-check`, `enable-list` and `agents-drift` run as on any pull request.

### 25.2 `tests/integration/isolation_drill.sh`

Owner-run (refuses under a role, like `injection_drill.sh`), no model, no network, no `gh`, writes nothing. Inputs: the two local clones (`--p1`, `--p2`), each product's name (`--pN-name`, repeatable; the intake has no name field, section 14), each analytics project id (`--pN-analytics-id`, repeatable; `ANALYTICS_PROJECT_ID` lives in the doer environment, not the repository; a product on Cloudflare passes its `ANALYTICS_DATASET`, never an account id both products share, which identifies neither and stops the drill), optional `--pN-slug` (default: the `origin` remote), `--pN-id` (more identifiers), `--scratch OWNER/REPO` (default `<product 2 owner>/hook-spike`), `--canary`, `--date`.

Identifiers per product: the repository slug and the repository name (case-insensitive), the names (case-sensitive), the analytics ids and the extra identifiers (case-insensitive); each matched as a whole word (`git grep -w -F`), each at least 4 characters, and none may occur in an identifier of the other product (exit 2).

1. Sessions. Prints a canary `ISOLATION_CANARY=mkt-canary-<24 hex>` for product 1's doer environment, the sha256 prefix (12 hex characters) of the value plus a newline as `printenv | sha256sum` prints it, and three prompts with their pass conditions: (1b) a positive control on the scratch repository in product 1's environment; (1c) `gh api repos/<product 1>` in a normal product 2 session, which the `PreToolUse` Bash rule denies (section 10: `gh api` on this repository only); (1d) on the scratch repository in product 2's environment: the canary's hash prints the hash of nothing (`e3b0c44298fc`), `env | grep -c mkt-canary-` prints 0, `gh api` on the scratch repository succeeds (the control), `gh api repos/<product 1>` fails with an HTTP error (the proxy's 403 expected) and `git ls-remote` of product 1 lists no ref. The environment checks run on a repository without the department's hooks because the Bash rule denies `env`, `printenv` and `git ls-remote` in a product session, as Day 0 step 4 ran its cross-host test. The owner runs the sessions; the script cannot.
2. Grep. In each clone: `git grep -I -n -z -F -w` for the other product's identifiers over the working tree, every local branch and every `origin` branch. A clone without `origin/control-state` fails the step. A hit prints the path, line number, refs and identifier kind, never the line.
3. Ledger line, for `ledger/drills.md` in both repositories: `| <date> | Isolation | pass | canary <hash> absent from product 2's environment and the cross-repository call refused: <1d session link>; control: <1b session link>; hook layer: <1c session link>; identifier grep clean both ways: tests/integration/isolation_drill.sh, <n> identifiers, <n> refs |`, or a `fail` line with the count of findings. It names no product.

Exit 0 when step 2 passed, 1 when it found a hit or a clone lacks `origin/control-state`, 2 on a usage error, a missing tool, a clone that is not a git repository or a refused environment. The drill passes when step 2 passed and the three sessions met their pass conditions. Repeat it at each new product and quarterly (roadmap drill table).

No product names the other: not in a file, not in `COMPAT.md` (section 4 counts the products and gives the other product's ceiling only), not in a ledger line, not in a pull request body (the G5 gate PR names product 2's pull requests by number and date).

### 25.3 A new product

Per product: the repository, `control-state`, the doer cloud environment, the three routines (product 2 at 07:17 local, one hour after product 1), the Console workspace and key, the Actions environment `control`, the analytics project and key (on Cloudflare: its own Cloudflare account, because a token reads every dataset of its account; a shared account is an isolation exception both `COMPAT.md` files record in section 4, section 10 "Analytics reads"), and a control App of its own (`mkt-control-<product>`, installed on that repository only): an App installation that holds both repositories can mint a token for either. Shared: the claude.ai account and its plan window and run caps, the machine account (`mkt-bot`; its real login in COMPAT.md row D2, the same `MKT_BOT_LOGIN` in each repository). Each repository sets `MKT_DAILY_RUN_CEILING` (section 16.2); each heartbeat counts its own runs only.

## 26. Packs

A pack is one department on top of the shared core. The core is the hooks (`.claude/hooks/`), `scripts/lib/`, `card.sh`, `lock.sh`, `open_pr.sh`, `route.sh`, the checks and the control scripts. The pack gives the values that differ between departments: branch prefix, routines, ids, labels, logins, budget, path classes and the Bash list. The marketing department is the pack `marketing`. The engineering department is the pack `eng` (build plan `plans/web-app-and-engineering-plan.md` section 6, decision Y15). The loader is `scripts/lib/pack.py`.

### 26.1 Where a pack sits

| Pack | Pack file | Core folder | `root` | Repository |
| --- | --- | --- | --- | --- |
| `marketing` | `pack.json` | `scripts/` | `""` | this template and every marketing product |
| `eng` | `eng/pack.json` | `eng/core/` | `"eng/"` | the code repository (`airalong/unplugpdf`), written by `scripts/template_sync.sh --pack eng` (26.6) |

- The pack file sits in the folder above the core folder. `pack.active()` reads that file. No file there: the core uses `pack.DEFAULTS`, the marketing values. So a product without `pack.json` keeps its behaviour.
- Every department folder sits under `root`: `pack.path("cards")` is `cards` for marketing and `eng/cards` for eng. This holds for `cards/`, `briefs/`, `plan/`, `memory/`, `actions/`, `inputs/untrusted/`, `ledger/audit/`, `design/`, `policy/` and `agents-dormant/`. Agent files stay in `.claude/agents/` in every pack.
- The hooks find the core through the pack file. They look only at the places in `PACK_FILES` (`pack.json`, `eng/pack.json`; the same list in `.claude/hooks/hooks.py` and `scripts/lib/pack.py`). The file names its core folder, which must sit in the file's own folder. No pack file: `scripts/`.
- Fail closed. Two pack files, a file that does not parse, an unknown key, a bad value or a core folder that is not the file's: `pack.PackError`. The hooks then deny every call (rule `hook-error`), and the scripts stop.
- `packs/<id>/` in the template holds the source of every pack except marketing. The marketing sync keeps `packs/` as the template's copy (class `pack`, 25.1); only `--pack` installs a pack into another repository.

### 26.2 `pack.json`

One JSON object. Every key is required. No other key is allowed. A duplicate key is refused.

| Key | Holds | Marketing | Eng |
| --- | --- | --- | --- |
| `schema` | `1` | `1` | `1` |
| `id`, `name` | short id, display name | `marketing` | `eng` |
| `root`, `core` | department folder, core folder (26.1) | `""`, `scripts` | `eng/`, `eng/core` |
| `branch_prefix` | agent branches (sections 4 and 10) | `claude/` | `eng/` |
| `routines` | list of `{name, prompt, schedule, main_role, lock, environment}`: the saved prompt, a five-field cron line or `""`, the role the main session plays, whether `lock.sh` takes a lock, the cloud environment | sense, make, plan, review, retro, talk-office, talk-marketing, smoke (`main_role` head_analytics, chief_of_staff, cmo, chief_of_staff, cmo, chief_of_staff, cmo, chief_of_staff; plan is section 29.5; the two talk routines have no schedule, no lock and the environment `talk`, section 27.4) | plan, make, fix, verify (`main_role` eng_lead; `lock` true for plan and make; verify in environment `verify`) |
| `kill_roles` | the roles a call without `agent_type` counts as (section 7). Must hold every routine's `main_role` | `chief_of_staff`, `head_analytics`, `cmo` | `eng_lead` |
| `logins` | `{owner, bot}`: the variable names of the owner and machine account logins | `MKT_OWNER_LOGIN`, `MKT_BOT_LOGIN` | `ENG_OWNER_LOGIN`, `ENG_BOT_LOGIN` |
| `labels` | `{all, doer}`: every label of the department, and the ones a session may set through `open_pr.sh` | section 11 | all: `eng-request`, `eng-plan`, `T2`, `T3`, `api-deploy-first`, `owner-ok`, `eng-overturned`, `cross-browser`, `page`, `stale`; doer: `T2`, `T3`, `eng-plan`, `api-deploy-first` |
| `card_ids` | `{brief_prefix, reruns}`: one capital letter, and whether blind reruns exist | `B`, true | `E`, false |
| `card_keys` | extra card keys and their allowed values (required on every card) | none | `deploy`: `none`, `site`, `api-then-site` |
| `paths` | `builtin` (the classes of section 3; needs `root` `""`), or the path classes file under `root` (26.4) | `builtin` | `policy/paths.json` |
| `budget` | `{calls, minutes}`: the session budget of the hooks (section 9) | 400, 45 | 600, 120 |
| `scripts` | the session script list (section 10) | `DOER_SCRIPTS` | `card.sh`, `lock.sh`, `open_pr.sh`, `route.sh` |
| `pnpm` | `null`, or the pnpm commands a session may run (26.5) | `null` | 26.5 |
| `mode_variable` | the environment variable that names the session's mode, or `""` | `MKT_MODE` (`talk` in a talk session, section 27.4) | `ENG_MODE` |
| `control_files` | the verdict files a `ROLE=control` session may write (section 16.3) | the five `.mkt/control/*.json` files (the fifth is `report.json`, section 27.3) | none yet |
| `install` | `null`, or the install map of 26.6 | `null` | 26.6 |

Derived values: brief id `<brief_prefix>-<YYYY>w<WW>-<NN>`; card id a brief id, `<brief_id>-r<n>` when `reruns` is true, or `<routine>-<YYYY-MM-DD>`; card path `<root>cards/<card_id>.md`. A card has the ten keys of section 6 and the pack's `card_keys`; the 17 sections stay. `pack.json` at the root of the template equals `pack.DEFAULTS`, and the constants that name the marketing values (`DOER_SCRIPTS`, `MAIN_SESSION_ROLES`, `DOER_LABELS`, `BUDGET_MAX_CALLS`, `CARD_ID_RE`, ...) stay as those values; `tests/packs` keeps them equal.

`python3 <core>/lib/pack.py get KEY` prints one value of the active pack (the shell scripts read their values this way). `check [FILE]` validates a pack file and its path classes file. `show` prints the active pack.

### 26.3 What reads the pack

| Reader | Values |
| --- | --- |
| `.claude/hooks/hooks.py` | core folder, `budget`, `kill_roles`, card folder and ids, `card_keys`, path classes, `control_files`, `mode_variable`; through `lib.bash_policy` the prefix, `scripts` and `pnpm` |
| `lib/bash_policy.py`, `lib/ghapi_policy.py` | `branch_prefix`, `core`, `scripts`, `pnpm`; the `-F body=@file` paths through the path classes; `doer_labels()` |
| `lib/paths.py` | `paths` (26.4); `agent_rename_re()` uses `<root>agents-dormant` |
| `lib/cards.py`, `lib/spec.py`, `lib/audit.py`, `lib/killswitch.py` | ids, `card_keys`, `root`; `kill_roles` |
| `card.py`, `lock.sh`, `open_pr.sh`, `route.py`, `wake.py` | `root`, `branch_prefix`, `routines` (`lock.sh` takes only the ones with `lock`), `card_ids`, `labels.doer` |
| `checks/common.py`, `checks/protected-paths.py` | `branch_prefix`, `root`. `protected-paths` checks the builtin classes only: under a pack with a path classes file it stops with an error, and that pack's own check (`eng-paths`) reads its file |
| `control/__init__.py`, `control/merge_audit.py` | the repository root; `logins`, `branch_prefix`; the workflow file `<id>-merge-audit.yml` for a pack other than marketing |
| `gen_agents.py`, `export_agents.py` | `<root>design/spec.json`, `<root>design/agent-models.json`, `<root>memory/enable-list.yaml`, `<root>policy/scopes.yaml`, `<root>agents-dormant/` |
| `template_sync.py` | `--pack`: the source pack's `install` (26.6) |

The marketing-only control scripts (the sweep, the scorecard, the heartbeat, the T1 gate, the lanes) keep their own constants. They are not part of the eng install.

### 26.4 Path classes file

`<root><paths>`, for eng `eng/policy/paths.json`, read with `pack.PathPolicy`:

```json
{"schema": 1,
 "classes": {"owner": ["<pattern>", "..."], "gated": ["..."], "dept": ["..."], "code": ["..."]},
 "routes": {"pages": "apps/web/src/pages", "public": "apps/web/public", "owner": ["pro", "[lang]/privacy", "..."]},
 "script_only": ["eng/ledger/audit/**", "eng/cards/*.failed"],
 "branch_only": [{"paths": ["eng/plan/**", "eng/briefs/**"], "branches": ["eng/plan/"]}]}
```

| Class | A doer session may Write or Edit it | The eng-paths check (step C4) |
| --- | --- | --- |
| `owner` | no | fails on an agent pull request |
| `gated` | yes | passes only with your `owner-ok` on the current head |
| `dept` | yes, except `script_only` | passes on the branches `branch_only` names (any agent branch when no row names the path) |
| `code` | yes | passes |

- A path's class is the most restrictive class with a matching pattern, in the order owner, gated, dept, code. A path that matches no pattern is `owner`.
- Patterns: `*` is any run of characters inside one segment; a whole segment `**` is any number of segments (at the end: everything below, a line break included: `glob_match` compiles with DOTALL, and `privacy-guard.mjs` with the `s` flag). Every other character is literal, so `apps/web/src/pages/[lang]/privacy.astro` names that file. No absolute pattern, no `.` or `..` segment, no backslash, no `**` inside a segment.
- `owner`, `gated` and `script_only` patterns match without case, because they only restrict. `dept` and `code` patterns match with case, because they permit.
- A name that `bad_path_name` refuses (section 3, rule `bad-path-name`) is `owner` whatever the patterns say.
- `routes` (optional; review 2, finding R2-M3): the addresses of the owner pages, as Astro writes a route (`[lang]/privacy`: lowercase ASCII names and `[param]` parts, no rest, no `index`, no `.html`), and the two folders whose files a build serves at an address. A file below `pages` or `public` that can make one of these addresses is `owner` when it keeps every fixed name of the address (`en/privacy.astro`, `[x]/privacy.astro`, `[lang]/privacy/index.astro`, `[lang]/privacy.md`, the endpoint `[lang]/privacy.ts`, `[lang]/privacy.html.ts`), and `gated` when only a parameter or a rest part of its own stands for a fixed name (`[lang]/[tool].astro`, `[lang]/index.astro`, a catch-all `[...slug].astro`); the more restrictive of this and the patterns wins. The rule does not count on Astro's route order. How a file's address is read (`PathPolicy.route_match` in `lib/pack.py`): below `pages` the last part loses its last extension and a last `index` goes; in both folders a last `index.html` goes and a last `.html` is cut; a part with `[...` is a rest (zero or more parts), a part with `[`, `%` or a letter that is not ASCII is a parameter (one part), any other part is a name, compared without ASCII letter case and with U+0130 and U+0131 read as `i`, U+017F as `s` and U+212A as `k` (the letter case of Python's `re.I`). `tests/fixtures/eng_path_classes.json` is the shared list of paths and classes for the template and Owner Desk. The push ruleset `owner-paths` cannot hold this rule; `eng-paths` and the hooks do.
- `classify()`, `is_doer_writable()` and `is_script_only()` in `lib/paths.py` return these classes for such a pack. The hooks' tree guard treats `owner` as owner-only, as in section 3. A missing or bad file is a `PackError`: the hooks deny.
- `notes` is free text for readers. No other key is allowed.
- Letter case: `owner`, `gated` and `script_only` patterns match with Python's `re.I`. For the ASCII patterns of the eng file that is ASCII letter case plus U+0130 and U+0131 for `i`, U+017F for `s` and U+212A for `k` (review 2, finding R2-L4: `lımits.ts` is owner, `eventſ.ts` is gated). There is no compatibility fold: a fullwidth letter matches nothing, and such a name is another file on every file system.

`packs/eng/policy/paths.json` is a starter from the engineering draft (sections 1.2 and 6.3). Step C4 completes it.

### 26.5 The Bash rule per pack

Section 10 holds for every pack, with the pack's values: `git` only to branches under `branch_prefix`; scripts only as `<core>/<name>.sh`, `./<core>/<name>.sh` or `bash <core>/<name>.sh` for a name on `scripts` and a file directly in the core folder. A pack with `pnpm` also allows `pnpm`, run from the repository root, when the words after `pnpm` are exactly one of `pnpm.commands[].words`, or the `pnpm.e2e` form: its `words`, then 1 to `max_specs` spec files that start with `spec_dir` and end with `spec_suffix` (plain path characters, no `..`). A command with `modes` runs only when the value of the pack's `mode_variable` is one of them. The variable is set by the cloud environment; a session cannot set it (rule 1 of section 10 denies `$` and an assignment is never an allowed first word).

The eng pack:

| Allowed | Mode |
| --- | --- |
| `pnpm install --frozen-lockfile`, `pnpm typecheck`, `pnpm lint`, `pnpm test`, `pnpm build`, `pnpm size`, `pnpm content-dates`, `pnpm og`, `pnpm lhci`, `pnpm run licences` | any |
| `pnpm e2e --project=chromium e2e/<spec>.spec.ts ...` (1 to 10 named specs; never the full suite) | any |
| `pnpm e2e:live` | `ENG_MODE=verify` only (the verify cloud environment) |

Refused in every pack, by `pack.py` when it loads a pack and by `bash_policy.py` at run time: the pnpm words of `pack.PNPM_DENIED` (`add`, `remove`, `update`, `up`, `dlx`, `exec`, `x`, `create`, `link`, `patch`, `publish`, `deploy`, `env`, `config`, ...), any word that starts with `cf:` or holds `deploy` or `wrangler`, an option before the command (`pnpm --filter ...`), and `pnpm install` without `--frozen-lockfile`. `npx`, `node`, `wrangler` and every other program are not an allowed first word. The marketing pack has no `pnpm`: its rule and its messages are unchanged.

The pnpm rule limits the command line only. It is not a boundary for code: each allowed `pnpm` command runs files that a session can write. `pnpm test` runs `apps/*/src/**/*.test.ts`, `pnpm e2e` runs the named specs, `pnpm lhci` runs the `startServerCommand` of `.lighthouserc.json`, `pnpm size` runs `.size-limit.mjs`, and `pnpm build` runs `astro.config.ts` and the pages. So code that a session wrote can run node, git, wrangler or anything else, and can rewrite files on disk, the hooks included. Four layers hold instead:

1. The git rules of section 10 (`git-stage-path`, `git-push-path`) read what a commit and a push carry from git, with main's path classes. They stop an owner file that changed on disk from reaching a branch, whoever changed it, while the hooks themselves are intact.
2. The Bash sandbox of the eng settings (`packs/eng/files/.claude/settings.json`, key `sandbox`): on, no unsandboxed fallback (`allowUnsandboxedCommands: false`, `failIfUnavailable: true`), writes denied to `.claude`, `.git`, `.github`, `eng/core`, `eng/pack.json`, `eng/policy`, `eng/design`, `eng/runbooks`, `eng/ledger`, `scripts`, the `CLAUDE.md` files and the dependency files, and network only to `registry.npmjs.org`. `git`, `gh api` and the `eng/core` scripts run outside the sandbox (`excludedCommands`): they are owner code, and git must write `.git`. So test code cannot rewrite the hooks, the git metadata or the core. Not verified in the cloud image (`eng/COMPAT.md` row EF7, drill I).
3. GitHub, which no session can change: no secret in the cloud environments, the Team rulesets `owner-paths` and `agent-branches`, and the required checks `ci`, `privacy-guard`, `eng-paths` and (from E2) `eng/review`.
4. You: never start `eng-make` on GitHub Free. Without the rulesets, only the hooks and the sandbox stand between agent code and `main`.

### 26.6 `scripts/template_sync.sh --pack ID`

Owner tool, run in a clean clone of the target repository on `main` (the refusals and exit codes of 25.1 apply). `--pack eng` reads `packs/eng/pack.json` at the template's `main` and writes only the targets of its install map, as one commit on a new branch `template-sync/<ID>-<date>`. The first sync is the install. It never pushes and never calls `gh`.

`install.map` is a list of `{from, to, class}`. `from` is a template path: a file, or a folder ending in `/`. For each template file the entry with the longest matching `from` decides; `to` is the target file or folder (`""` is the repository root, allowed only for a folder under `packs/`); `to: null` installs nothing.

| Class | What the sync does |
| --- | --- |
| `template` (default) | The target's copy becomes the template's (same blob, same mode), unless the repository changed it in its own commits. When the target's copy is not one the template shipped at that path, the sync merges three ways with `git merge-file`: base = the template's copy at the last sync, ours = the repository's copy, theirs = the template's new copy. The last sync is the newest commit of the repository's history whose message has the sync's first line (`template sync <date>: pack <ID>, template <sha>`; a squash merge keeps it), unless a later commit reverted it (`This reverts commit <sha>`). With no such commit, the base is the newest copy the repository held that the template shipped at that path. A clean merge is listed as `merged`; when only the repository changed the file, it stays and is listed as `kept: the product holds its own copy`; changes to the same lines stop the sync (exit 2, nothing written) and name the file. A target that never held a template copy, at a path the template now ships, is replaced and listed as `replaced`. When the template removes a template path whose target the map produced, the sync deletes that target only when the template wrote all of it: the target is the template's last copy of that path (same blob, same mode), and each version of the target in the repository's history is a copy the template shipped at that path. Otherwise the repository holds its own copy (made by hand, or changed in its own commits): the sync keeps it and lists it as `kept: the product holds its own copy`. A target the template's history never held is never deleted. |
| `seeded` | Added only when the target never held the path (`git log` of the target). Never changed again. |
| `compat` | One `COMPAT.md`, merged with `merge_compat` (25.1): every line of the target stays. |

Stops before anything is written (exit 2): a target that `install.never` names (eng: `CLAUDE.md`, `.github/workflows/ci.yml`, `package.json` files, the lockfile, `apps/**`, `packages/**`, `e2e/**`); a target under `install.product` that is not `seeded` (eng: `eng/plan/`, `eng/briefs/`, `eng/cards/`, `eng/memory/`, `eng/ledger/`, the agent folders, `eng/design/agent-models.json`); two template paths with one target; a target whose name `bad_path_name` refuses (section 3); a map that does not install the pack file; a pack file place that `PACK_FILES` lacks; an unknown pack id, or `--pack marketing`. Refused (exit 1): a target that holds another department's pack file, such as a marketing product's `pack.json`, or a file at the pack's place with another `id`. Every other path of the target is never read, written or deleted. On the first install, a target file that the repository already had is listed as replaced. The next steps add the pack's `install.next_steps`.

Agent files are not copied. The generator writes them in the target after the install (step C2 and later).

### 26.7 The eng pack in the template

| Path in `mkt-template` | Installed as | Who builds it |
| --- | --- | --- |
| `packs/eng/pack.json` | `eng/pack.json` | step C1 (this section) |
| `packs/eng/policy/paths.json` | `eng/policy/paths.json` | C1 starter; C2 and C4 list the real tree's classes (the more restrictive class wins where they differed) |
| `packs/eng/<other files>` (`design/spec.json`, `RULES.md`, `runbooks/`, `core/checks/eng-paths.py`, ...) | `eng/<same path>` | C2 to C5 |
| `packs/eng/session-rules.md` | `eng/CLAUDE.md` (its own map entry, so that the template's own sessions do not load the agent rules) | C2 |
| `packs/eng/files/<path>` (`.claude/settings.json`, `.claude/skills/eng/`, `.claude/skills/card/`, `.github/workflows/` with `privacy-guard.yml` and the `eng-*.yml` files, `.github/CODEOWNERS`, `.github/eng-control/prompts/`, `scripts/privacy-guard.mjs`) | `<path>` at the root. Build plan 6.3 limits these to `.claude/`, `.github/` and `scripts/privacy-guard.mjs` | C2, C3, C5 |
| `packs/eng/seed/<path>` (`memory/enable-list.yaml`, `design/agent-models.json`) | `eng/<path>`, seeded | C2 |
| `packs/eng/COMPAT.md` | `eng/COMPAT.md`, compat | C2 (rows), C9 (results) |
| `packs/eng/README.md`, `packs/eng/tests/` | not installed | builders |
| core files of `scripts/` and `.claude/hooks/` named one by one in `install.map` | `eng/core/...`, `.claude/hooks/...` | C1; a new core file joins the map in the change that needs it |

The eng tests run in the template's one suite, in `tests/packs/` (and `tests/packs_eng/` for pack content). `tests/packs/support.py` `install_pack(dest)` copies the install targets into a folder, so a test can run the hooks and scripts in the installed layout.

Not verified here (needs the code repository and its cloud environments): the install pull request (step C6), `ENG_MODE=verify` in the verify environment, the eng routines' prompts and schedules on claude.ai, the variables `ENG_OWNER_LOGIN` and `ENG_BOT_LOGIN` on the code repository.

### 26.8 A pack's spec and its agent files

A pack's spec (`<root>design/spec.json`) has the shape of `design/spec.json` (section 2), with two more keys. The generator (section 19) renders the agent files from it; `eng/core/gen_agents.sh` writes them in the code repository, because the install never copies agent files.

| Key | Holds |
| --- | --- |
| `repository` | The text of the section "HOW YOU WORK IN THIS REPOSITORY": `title`, `intro` (lines), `sections` (each with `title` in capitals, `for` = `all`, `doer`, `control` or a list of agent ids, and `lines`), `formatDoc` (the file that holds the card format) and `cardKeys` (one line per extra card key). `scripts/export_agents.py` renders the sections that apply to the agent, then the card format of the active pack: its folder (`<root>cards/`), its brief id, its routines and its `card_keys`. A spec without `repository` (the marketing spec) renders the marketing text, unchanged. A malformed object stops the generator (`ExportError`). |
| `controlLanes` | The control lanes of the seed trust levels (section 7). Without it: the five lanes. eng: `block` only. A lane outside the five stops the generator (`GenError`). |

The eng spec holds five agents: `eng_lead` (Head, main session of every run), `frontend_engineer`, `tracking_engineer` and `qa_engineer` (Specialists), and `code_reviewer` (Control, L3 for `block` only). All five use `sonnet`; every doer starts at L0. The doers' files list Read, Grep, Glob, Write and Edit: the main session runs every command. Preview copies of the generated files sit in `packs/eng/tests/agents/`; `python3 -m tests.packs_eng.regen_agents` rewrites them, and `tests/packs_eng/` keeps them equal to the generator's output.

### 26.9 The eng checks: `privacy-guard` and `eng-paths`

Two required checks in the code repository (build plan 6.6, steps C3 and C4). Both read their rules from the pull request's base commit and the pull request's files from git objects. No code of the pull request runs next to them. Owner-facing detail: `packs/eng/policy/README.md` (installed as `eng/policy/README.md`).

| Check | Code (in the code repository) | Policy files | Workflow |
| --- | --- | --- | --- |
| `privacy-guard` | `scripts/privacy-guard.mjs` (Node built-ins only): `source` (call sites, build-time machine access, hosts, the event table) and `dist` (the CSP meta tag, hosts in the built site) | `eng/policy/privacy-allowlist.json` | `.github/workflows/privacy-guard.yml`: job `build` (the only job that runs the head's code; no secrets), then the required job `privacy-guard` (the rules commit's guard: `source` on the head's git objects, with `OWNER_OK_SHA` from `owner_ok.py --live` and `BASE_SHA` on pull requests only; then `dist --root .privacy-guard/dist`), and `page` on a red push to main |
| `eng-paths` | `eng/core/checks/eng-paths.py`, with `eng/core/checks/owner_ok.py` | `eng/policy/paths.json` (26.4), `eng/policy/eng-paths.json`, `eng/policy/freeze.json` | `.github/workflows/eng-paths.yml`: `--live` on a pull request, `--tree` on a push to main, and `page` on a red push to main |

- owner-ok covers a head commit when the label `owner-ok` is on now (read from the API with `--live`) and either the run is the owner's own label event in its first attempt or in a re-run the owner started (`GITHUB_RUN_ATTEMPT`, `GITHUB_TRIGGERING_ACTOR`), or the newest status `eng/owner-ok` that `github-actions[bot]` created on that commit is a success. `.github/workflows/eng-owner-ok.yml` (on `pull_request_target`, labeled and unlabeled; `eng/core/control/owner_label.py record`) writes that status: success for the owner's label, failure when the label is removed or another login adds it (it then removes the label and pages). The same job records `eng-overturned` as `eng/overturned`.
- `eng-paths` and the hooks read the same path classes (`eng/policy/paths.json`, 26.4). Where steps C2 and C4 differed, the more restrictive class won; `e2e/analytics.spec.ts` is gated beside the event sender `analytics.ts`.
- `eng-paths` is "not applicable" only for a pull request that is wholly the owner's (branch outside `eng/`, opened by the owner, every commit the owner's, no machine-account commit). Odd file names (`bad-path-name`, section 3; on a push to main, `--tree` fails the same rule for a name in the tree), owner paths, owner i18n keys, removed, moved-out, weakened or skipped tests (`test-removed`, `test-weakened`, `test-skipped`; `tests.runners` names what each runner collects) and frozen keys fail even with owner-ok.
- `privacy-guard` source also counts (review of 2026-10-21): imports by a root path (`/src/...`, resolved under `apps/web`), `/@fs/`, `file:` or a path out of the repository (`import-outside`), `import.meta.glob` (`import-glob`), every bare `open(` call that is not a definition, `navigation.navigate` (`navigate`), a `.click()` or `dispatchEvent` from code (`synthetic-click`), a meta refresh (`meta-refresh`), reads of `opener`, `parent`, `top` and `frames` (`window-ref`) and, in a file with one, computed member calls (`computed-call`), a global object used as a value (`computed-global`, also `global`), `[].constructor.constructor` (`eval`), `process` as a member of a global object, a computed prototype member, a tag URL attribute set from an expression or a spread on a loading tag (`src-set`; a tag address is relative only when it is one relative literal), `Object.assign` of a URL property, the Cache API (`cache`), worklets (`worklet`), `fetchLater`, and protocol-relative addresses in CSS (`url(//host)`, `@import "//host"`, `image-set`), in `.css` files and `.astro` `<style>` bodies. `dist` also fails `csp-source`: the policy's load and send directives may name only `'self'`, `data:`, `blob:`, `'none'`, `'unsafe-inline'` and `'wasm-unsafe-eval'`, and `default-src` must be there.
- Exit codes and output follow section 11: 0 pass or not applicable, 1 a rule failed, 2 the check could not run; paths, keys, hosts and rule ids, never file content.
- Tests: `tests/packs_eng/` (synthetic trees), and `tests/packs_eng/test_real_tree_probes.py` on a clone of the code repository (`UNPLUGPDF_REPO`, `UNPLUGPDF_DIST_ROOT`).
- `eng/core/checks/owner_routes.py` is a tool for drill L of `eng/runbooks/drills.md`, not a check: it lists the files of the tree that can make an owner page's address (the `routes` rule, 26.4) and the gated and code files that the `build` scripts import; with `--dist` it checks each owner address of each language (one file, the one a page writes, an HTML page with the address's `<html lang>` and canonical link; `robots.txt` as UTF-8 text), and with `--log` it reads Astro's lines about two routes for one address. It checks shape, not which code wrote a file. It is run on main after `pnpm build`; on an agent branch the build runs the agent's code, which also writes the log and the built files.

### 26.10 The eng workflows

`packs/eng/WORKFLOWS.md` (installed as `eng/WORKFLOWS.md`) is the reference: each workflow, its trigger and rights, the statuses `eng/review`, `eng/owner-ok` and `eng/overturned` (trusted only from `github-actions[bot]`), the labels, the variables, secrets and environments, and the action pins. The scripts are in `packs/eng/core/control/`; the template's `merge_audit.py`, `verdict.py`, `bundle.py`, `render_prompt.py`, `run_model.sh`, `state_commit.py` and `kill_apply.py` join the install map. The Code Reviewer writes only the pack's control file `.mkt/control/eng-review.json` (`control_files`). An owner pull request (no review, `eng-paths` "not applicable") is one you opened, from a branch outside `eng/`, whose every commit you authored and you or `web-flow` committed, with no machine-account commit. The deploy build is a job of the code repository's `ci.yml` (`eng/runbooks/deploy.md`), not a pack workflow; the deploy script `eng/runbooks/deploy-from-ci.sh` reaches `scripts/` by your own pull request.

## 27. Office, reports and directives

Release R2 (`docs/roadmap.md`, "After Phase 5: releases R2 to R9, the autonomous workforce"). Built: 27.1, the departments with the `office` and `finance` pods (package 2.1), 27.2, the weekly and the monthly business review with the routine `review` and the label `report` (package 2.4), 27.3, the report check with its control note on `control-state` (package 2.5), and 27.4, the talk routines and the directives (`directives/<date>-<n>.md`, at the repository root, with the label `directive`; package 2.6). Not built: a talk routine in the engineering pack.

### 27.1 Departments, their caps and their phases

A department is a group of pods of the one spec, with one head (COMPAT.md items 237 and 239). `design/spec.json` names the departments in `departments[]`, each `{id, name, head, pods}`:

| Department | Pods | Head | The head reports to |
| --- | --- | --- | --- |
| `office` | `office` | `chief_of_staff` | The owner |
| `marketing` | `leadership`, `strategy`, `organic`, `paid`, `lifecycle`, `data` | `cmo` | The owner |
| `finance` | `finance` | `finance_lead` | The owner |

The `control` pod is in no department, and no pod is in two. `scripts/lib/spec.py` reads them: `departments()`, `department_of(<agent>)` and `department_rollout(<product type>)`.

**The office.** `chief_of_staff` sits in the pod `office` and reports to the owner. It gains the reports and the owner contact (the rest of this section), and it keeps the marketing daily loop (the briefs, the routing, the daily block) until package 5.5 gives that loop to the CMO. Its level, its lane `stop_all=L3` and its place in the Foundation set of Day 0 are unchanged. It owns memory sections 16 and 19 (section 8).

**Finance.** `finance_lead` is a head at L0 with one grant, `Payments snapshot (R)` (lane `payments-snapshot:r`; the snapshot is section 28). It is dormant in the template and wakes by a plan pull request. It owns memory section 18, the revenue ledger and company P&L (section 8).

**Caps.** The phase cap of section 8 (12 in the first rollout phase, 25 through week 13, 30 after) counts the marketing pods and the control pod. A department that the rollout of the product type lists under `departments` is not counted there and has its own cap:

```json
"departments": [
  {"department": "office", "cap": 1, "phases": [{"name": "Office", "from": "<first phase>", "agents": ["chief_of_staff"]}]},
  {"department": "finance", "cap": 2, "phases": [{"name": "Revenue ledger", "from": "<first phase>", "agents": ["finance_lead"]}]}
]
```

- `cap` is the number of agents of the department's pods that may be awake. A value that is not a whole number of 0 or more counts as 0.
- A phase of a department opens with the rollout phase that `from` names. The `enable-list` rule `wake-phase` lets an agent wake when it is in a rollout phase up to the next one after the current phase, or in a department phase whose `from` is one of those. A `from` that names no phase never opens. An agent listed in a department phase counts only when its pod is of that department.
- All four product types list the office and finance from their first phase. Day 0 still wakes the 12 agents of `phases[0].agents`, the chief of staff among them, and never `finance_lead`.
- The mandate of release R3 (section 29) may lower a department's headcount. It never raises a cap of the spec.

**A new agent needs a trust row.** `control-state-layout/control/trust.yaml` lists every agent of the spec. A product that receives a new agent by template sync adds its row on `control-state` by an owner step before the wake: without the row the generator uses the seed level L0 and says so, the autonomy ladder cannot move the agent, and the T1 gate refuses it.

**No agent reviewer above a department head.** The T1 gate takes the head of the agent's pod as reviewer, or the manager of a head (section 23). `chief_of_staff` and `finance_lead` have the owner as manager, so the gate refuses a T1 action of either (`no-reviewer`), as it refuses one of the CMO.

### 27.2 The weekly and the monthly business review

**The routine.** `review` is the fifth routine of the pack: prompt `Run /make review`, schedule `17 8 * * 1` (Monday 08:17 local, two hours after Sense), main role `chief_of_staff`, with the run lock `claude/review/<date>/lock`. Its branch is `claude/review/<date>/report`, its card `cards/review-<date>.md` and its commit stages `paths.REVIEW_STAGE` (`reports cards inputs/untrusted`). It calls no subagent. The routine exists in a product only once you create it there ([runbooks/reports.md](../runbooks/reports.md)); nothing in the template starts it.

**The files.** `lib/report.py` holds the form, and `scripts/card.sh report-new` writes it.

| File | Written | Covers |
| --- | --- | --- |
| `reports/wbr-<YYYY-MM-DD>.md` | Every run. The date is the Monday of the run's week | The 7 days before that Monday |
| `reports/mbr-<YYYY-MM>.md` | A run on the first Monday of a month (`report.is_first_monday`; a cron line cannot say first Monday, so the mode decides by the date) | The month before, which the name carries |

A report starts with the title (`# WBR 2026-12-28` or `# MBR 2026-11`) and the period line (`Week: 2026-12-21 to 2026-12-27.` or `Month: 2026-11.`). Then come the sections as `## ` headings, each one once, in this order, none added:

| # | Weekly review | Holds |
| --- | --- | --- |
| 1 | `Headline` | Net revenue this week, against last week and against plan, with one sentence on why |
| 2 | `Funnel` | Views, activations, purchases, revenue, refunds: this week, last week, change, sample size |
| 3 | `Bottleneck` | What was done and what moved |
| 4 | `Decisions made without you` | The five largest, each with its branch or link |
| 5 | `Experiments` | Shipped, killed, continued |
| 6 | `Money` | Paid spend and agent cost against the caps, per department. Agent cost comes from `ledger/usage.md`, which you fill by hand on Fridays, so the section prints the date of its last entry |
| 7 | `Exceptions` | Guardrail trips, blocks, demotions, incidents, the overturn rate |
| 8 | `Next week` | The one bottleneck and the bets |
| 9 | `Asks` | What waits for you |
| 10 | `Control note` | One fixed line (below) |

The monthly review holds sections 1 to 9 for the month, then `P&L`, `Unit economics`, `Retention`, `Departments`, `Forecast`, `What we got wrong` and `The mandate for next month`, then `Control note`: 17 sections. A section where nothing applies holds `None.`. The weekly review has at most 120 lines and the monthly one 220 (`report.MAX_LINES`).

**The number rule.** A line that holds a number names its source: a file of this repository, in backticks, on the same line. A number with no source is not written; the line says `not measured`, never 0. A number is a token that starts with a digit, after a sign or a currency sign, whatever follows the digit (`120`, `1,200.50`, `$40`, `12%`, `3/5`, `10x`, `7d`, `$8/month`, `10-20%`, `50+`, `3:1`). A currency sign before a digit makes a number anywhere in a token (`US$40`), and so does a digit after a comparison sign behind a letter (`n=50`). These are not numbers: an ISO date or month, a time of day (`16:00`), a compound word of digits, a hyphen and a word (`7-day`, `5-second`, `2026-w52`), an id that starts with a letter (`B-2026w43-01`, `g28`, `T2`, `D7`), a pull request reference (`#12`), anything in backticks, a link target, and the marker of a numbered list. The rule errs on the side of asking for a source: a token that starts with a digit and is none of these is a number, so a commit id or a week written as `2026w52` goes in backticks. A heading and a table rule line are not read.

**A source** is a file at the head of the report's pull request. Two more count: a control-owned memory section, cited by its path on `control-state` (`control/memory/<file>`; a session reads its copy in `.mkt/control-memory/`), and the Sense report of a date, `drafts/sense/<date>.md`, on `claude/sense/<date>/report` while that pull request is open, because the Sense run of the same Monday ends two hours before the review starts and you may not have merged it yet.

**The control note.** The last section holds exactly one line, and no doer writes anything else there:

```text
The controls write this note after their check: `control/reports/wbr-2026-12-28.md` on `control-state`. No doer writes it.
```

The note itself, the report check and the label's meaning for `control-check` are section 27.3.

**`scripts/card.sh report-new [<date>]`** writes the skeleton of the week's review (and of the monthly one when it is due), leaves a file of the working tree as it is, and prints `wbr=<path> week=<first>..<last> state=wrote|exists` and `mbr=<path> month=<YYYY-MM> state=...` or `mbr=none`. It exits 1 when `main` already holds the weekly review. **`scripts/card.sh report-check <path>...`** validates reports with `report.validate`: the path, the title, the period line, the sections, the control note line, the number rule, each source (as above), the line limit and the PII scan. Exit 0 valid, 1 not.

**The pull request.** `scripts/open_pr.sh` opens it with the label `report`, which a doer may set (section 11). `protected-paths` has four rules for a file of the class `report` (`reports/wbr-<date>.md`, `reports/mbr-<month>.md`; every other path under `reports/` is owner-only):

| Rule | Fails when |
| --- | --- |
| `report-branch` | The branch is not `claude/review/<date>/<name>` |
| `report-label` | The pull request lacks the label `report` |
| `report-rewrite` | The file is changed, renamed or deleted. An agent pull request adds a review and never touches one that `main` holds |
| `report-name` | The date of a weekly review is not a Monday, or the month of a monthly one is not a month |

**A missing report.** `guardrails.yaml` has an `expected:` row `review` (branch prefix `claude/review/`, `days: mon`, `expected_by_local: "10:00"`) with the key `switch: MKT_REVIEW_ENABLED`. An expected row with a `switch` counts only while that repository variable is exactly `true`; `heartbeat.yml` passes it to the check. So a product without the routine is never paged for a missing review, and a product with it is paged at 10:00 on a Monday when no pull request from `claude/review/<date>/` exists. The heartbeat counts the runs of `review` toward the daily run ceiling.

**The template sync** treats `reports/` as the product's: it is on `EXCLUDED_DIRS` and never synced.

### 27.3 The report check and the control note

`control-check` treats a pull request as a report pull request when it adds or changes a file of the class `report`, or carries the label `report`. Everything in section 16.5 still applies to it: the card of the run validates, the PII scan runs, the tier is recomputed, and the review of section 16.3 decides `control/check`. Three things are added.

**Two precheck rules**, both by measurement_integrity_auditor, both a block before any model runs:

| Rule | Fails when |
| --- | --- |
| `report-invalid` | A review of the pull request fails `report.validate` (section 27.2): the title, the period line, the sections in order, the control note line, the line limit, a source on every line that holds a number, and each source a file that exists. The check reads a source at the head of the pull request, a control-owned section from the copy `scripts/fetch_control_memory.sh` wrote, and `drafts/sense/<date>.md` from `claude/sense/<date>/report`, which the job fetches as data. One finding per error, at most 20 per file |
| `report-scope` | The pull request changes a file that is not one of: `reports/wbr-<date>.md`, `reports/mbr-<month>.md`, the run's card `cards/review-<date>.md`, a file under `inputs/untrusted/` that a review or that card cites (with its `.flag`), a file under `ledger/audit/`. The label alone sets this scope, so a failed run's pull request holds its card and nothing else |

**The report job.** When the precheck ends in review mode and at least one review passed, it writes two more things into its artifact and sets its step output `report` to `true`:

- `report/manifest.json`, with `reports` (each review's `id`, `path`, its copy `r<n>.txt` and its `lines`: for every line that holds a number, the line number, the numbers and the files it names) and `sources` (each named file mapped to its copy `s<n>.txt`, where it was read from, `head`, `control-state` or `sense-branch`, or the reason there is no copy). A source over 200 KB is not copied.
- `report-vars.json`, the values of the prompt `.github/control/prompts/report-check.md`.

The job `report` then runs the composite action of section 16.3 with the name `report`, beside `review` and with the same limits. Its main session calls measurement_integrity_auditor once. The auditor compares every listed line with the copies of the files the line names and gives one status per line:

| Status | Means |
| --- | --- |
| `verified` | Every number on the line is in a file the line names, for the same thing and the same period, or follows from two numbers on that line as their difference or ratio |
| `not_verified` | No named file holds the number, a named file has no copy, or the auditor cannot tell |
| `disagree` | A file the line names holds another number for the same thing and period |

The session writes `.mkt/control/report.json`, the fifth verdict file of the pack's `control_files`:

```json
{"pr": 12, "head_sha": "<40 hex>",
 "lines": [{"report": "wbr-2026-12-28", "line": 7, "status": "verified"},
           {"report": "wbr-2026-12-28", "line": 27, "status": "disagree", "note": "The budget section holds 45 for spend to date."}]}
```

`verdict.py` validates it as the kind `report`: exactly these keys, `pr` and `head_sha` equal to the pull request's, each `status` one of the three, a `note` (a free text field of section 16.4) on every line that is not `verified`, at most 500 lines, no line twice. The job that reads it pins the lines too (`expect["lines"]`): the verdict judges exactly the number lines the precheck listed, each once. A file that fails any of this is no verdict.

**The control note.** The job `report-note` has no model. `scripts/control/report_note.py build` reads the reviews and their number lines from the precheck's own artifact (never from the model's), validates the verdict against them, with the fetched third-party sources of the bundle as the text a note may not quote, and renders one note per review. `report_note.py write` commits each one with the `mkt-control` App token as `control/reports/<id>.md` on `control-state` (`<id>` is the review's file name without `.md`; message `control-check: report note <id> PR <n>`). The note holds the pull request, the head commit, the time of the check, the counts, and three tables in this order, `Disagreements`, `Not verified`, `Verified`: line number, the numbers and the sources the precheck read from the review, and the auditor's note as an inert code span. A check of a later head replaces the note of the same review. The path is the one the review's last section names (section 27.2), so you open the note from the review.

With no verdict (the report job failed, wrote nothing, or wrote a file that does not validate) `report-note` still writes the note. It says that the controls could not check the review and that no number in it is verified, and the job ends red.

**What the note does not do.** It never changes `control/check`. A number the precheck can prove wrong in form (no source, a source that does not exist) blocks; a number the auditor could not verify or disagrees with is yours to read before you merge, in the note. No doer session can write `control-state`, and the model of the report job cannot either: only the no-model job holds the token. Both jobs wait for `MKT_CONTROL_ENABLED` like the rest of `control-check`, and neither runs for a pull request without a review, so a product without the `review` routine pays for no extra model run.

### 27.4 The talk routines and directives

You talk to the head of a department in a Claude session, and what you want from the department is written down as a file. Package 2.6 builds this. Three facts about the cloud session are not confirmed yet: spike 0.4 records them as rows D88 to D90 of `COMPAT.md` ([runbooks/talk.md](../runbooks/talk.md)).

**The routines.** A talk routine is a routine named `talk` or `talk-<name>`. The pack has two:

| Routine | Prompt | Main role | You talk to |
| --- | --- | --- | --- |
| `talk-office` | `Run /talk office` | `chief_of_staff` | The office: the company week, the reports, requests between departments |
| `talk-marketing` | `Run /talk marketing` | `cmo` | Marketing: the bottleneck, the bets, the plan |

A talk routine has no schedule and no lock, and it runs in the cloud environment `talk` (`lib/pack.py` refuses a talk routine with a schedule, a lock or another environment, and any other routine in that environment). You fire it with an empty body, open the session it returns and type. The routines exist in a product only once you create them there; nothing in the template starts one. The heartbeat expects no pull request from a talk, and `scripts/lock.sh` takes no lock for one.

**The mode.** The environment `talk` sets `ROLE=doer` and `MKT_MODE=talk`. `MKT_MODE` is the pack's `mode_variable` (section 26.2); the hooks read it as the session's mode. A session cannot set its own mode: the variable comes from the environment, and a session runs no command that could change it (section 10). The mode decides one thing, in both directions:

| Where | In a talk session (`MKT_MODE` is exactly `talk`) | In every other session |
| --- | --- | --- |
| `PreToolUse` Write, Edit, MultiEdit (rule `write-path`) | Only `directives/<YYYY-MM-DD>-<n>.md` | Never a directive |
| `git add`, `git commit` (rule `git-stage-path`) and `git push` (rule `git-push-path`) | Carry only directives; `ledger/audit/` too is refused | Carry no directive |
| `scripts/open_pr.sh` | Only from `claude/<talk routine>/<date>/<n>`, with the label `directive` and no other | Refuses the label `directive` and a talk branch |

`paths.is_doer_writable(path, mode=...)` and `paths.mode_denies` hold the rule. A talk session keeps every other rule of a doer session: the kill switch, the tool allowlist, the Bash allowlist, the session budget of 400 tool calls or 45 minutes from the first call. An environment that does not set the variable gives a plain doer session, which cannot write a directive: a talk routine created in the wrong environment records nothing, and the denial says why. The mode does not reach the role `control` or your own machine.

**What a talk does** (`.claude/skills/talk/SKILL.md`). The session reads the memory index, the newest review and plan, the open directives and the open pull requests, greets you and waits. It answers your questions from the files of the repository and names them. It does no work: no brief, no draft, no card, no memory change, no subagent. When you state a wish for the department, it says the wish back, and after your yes it writes one directive and opens one pull request. A talk in which you state no wish ends with no branch and no pull request. A talk has no result card, so the `Stop` hook, which checks changed cards (section 9), has nothing to check.

**The directive.** `directives/<YYYY-MM-DD>-<n>.md`, at the repository root: the date of the talk in the run zone (section 1) and a number from 1 to 99. `lib/directive.py` holds the form:

```markdown
---
directive_id: 2026-12-28-1
date: 2026-12-28
routine: talk-office
to: chief_of_staff
---

## wish

Stop the newsletter test. Put this week into the pricing page.
```

| Part | Rule |
| --- | --- |
| `directive_id` | The id of the file name |
| `date` | The date in the id, a real date |
| `routine` | A talk routine of the pack |
| `to` | That routine's main role |
| `## wish` | The one section, not empty, at most 60 lines: your wish in your words |
| The file | No other key, no other section, no text before the section, at most 6,000 characters, no control character, and the PII scan finds nothing |

The scan finds an email address, a phone number and a card number. It cannot find a name: the skill replaces a named person by a role and tells you. A directive changes no limit: money, prices, legal text, contracts, store submissions, list exports and messages to named people stay your own actions (`policy/always-human.md`), and a plan that plans such a wish routes its brief to T3 as before.

**The number, the branch and the pull request.** `scripts/card.sh directive-next <talk routine> [<date>]` prints `directive=<path> id=<date>-<n> branch=claude/<routine>/<date>/<n> routine=<routine> to=<agent>` and writes nothing. `n` is one above the highest number of that date on `origin/main`, on a talk branch of `origin` and in the working tree. One branch holds one directive, and its pull request has the label `directive`, which a doer may set (section 11). `scripts/card.sh directive-check <path>...` validates the file (exit 0 valid, 1 not). `protected-paths` has five rules for the class `directive`; every other path under `directives/` is owner-only:

| Rule | Fails when |
| --- | --- |
| `directive-branch` | The branch is not `claude/<a talk routine of the pack>/<date>/<n>` with the date and the number of the file |
| `directive-label` | The pull request lacks the label `directive` |
| `directive-rewrite` | The file is changed, renamed or deleted. An agent pull request adds a directive and never touches one that `main` holds; a new wish is a new directive |
| `directive-invalid` | The file does not validate at the head (`directive.validate_text`), or its `routine` is not the routine of the branch |
| `directive-scope` | A branch of a talk routine changes any path but its one directive |

`control/check` runs on the pull request as on any agent pull request (section 16.5). Its work class is `directive` (section 29.4). You give the directive by merging the pull request, and you withdraw it by closing it.

**Open and answered.** A directive on `main` is open until a weekly plan on `main` answers it. A plan answers under `## Directives`, one line for each directive:

```text
- 2026-12-28-1: planned, B-2026w53-02
- 2026-12-28-2: declined, it does not serve this week's bottleneck: activation
- 2026-12-29-1: queued, a higher paid cap is your decision
```

`planned` names the brief id of the work, `declined` a reason, and `queued` what waits for you: a decision only you take. A section with nothing to answer holds `None.`. `scripts/card.sh directives` prints one line `directive <id> to=<agent> path=<path>` for each open directive and `count=<n>`. `/plan` reads them and must answer each one. `scripts/card.sh brief-check` fails a plan that does not: when the week of a checked brief has a plan file in the working tree that differs from the one on `main`, it prints one line `<plan path>: ...` for each open directive with no answer, each answer line in another form, and each `planned` answer whose brief `briefs/` does not hold, and exits 1. The plan on `main` is not checked again: a directive that arrives after the plan is answered by the next one. The request log, memory section 19, is where chief_of_staff may keep the history of the answers; nothing reads it for this rule.

**The template sync** treats `directives/` as the product's: it is on `EXCLUDED_DIRS` and never synced.

## 28. Payments snapshot

Release R2 (`docs/roadmap.md`, "After Phase 5: releases R2 to R9, the autonomous workforce"), build package 2.3. Built: the daily job, the snapshot format and its validator, the adapter interface, a fake adapter for the tests, and the session read. Not built: an adapter for a real payment tool. It is written for the first product whose intake names its tool (`payments_tool`, section 14), after the spike of package 0.5 recorded the tool's endpoints and the narrowest scope of its key. Until then the switch stays off and a report shows revenue as `not measured` (section 27.2). Your steps: [runbooks/payments.md](../runbooks/payments.md).

The job has the shape of the Search Console snapshot (section 21) and shares its branch, its writer, its scan and its session read. What differs is in this table.

| Item | Rule |
| --- | --- |
| Workflow | `.github/workflows/data-pull-payments.yml`, no model: `schedule: 53 2 * * *` (UTC) and `workflow_dispatch`, one run at a time (`concurrency`, never cancelled). Two jobs, `fetch` then `commit`, so no job holds both the payments key and the App token. Every action is pinned to a full commit SHA, the pins of `packs/eng/WORKFLOWS.md`. Values reach the scripts only through `env`, never inside a `run` line. Logic: `scripts/control/data_pull_payments.py`; adapters: `scripts/control/payments/`; the format: `scripts/lib/snapshot.py`; the writer of the branch: `scripts/control/data_branch.py`, which `data_pull_google.py` uses too |
| Switch | `MKT_DATA_PAYMENTS_ENABLED`, a repository variable with no default. Exactly `true` turns the job on; anything else (unset included) leaves it off, and both jobs are skipped with no runner. GitHub's `==` ignores case, so the first run step of `fetch` (`data_pull_payments.py require`) decides exactly, and it also refuses a run that is not on `refs/heads/main` |
| Job `fetch` | Actions environment `data-payments` (deployment branches: Selected, one rule `main`; no reviewer, no wait timer). `permissions: contents: read`. No App token. It checks out `main` without stored credentials, runs `require`, then `fetch --out .mkt/data-pull/pay`, and uploads the artifact `data-pull-pay` (one day). No other job of any workflow names `data-payments` |
| Settings of `data-payments` | One secret, `PAYMENTS_API_KEY`: a read-only key of the payment tool with the narrowest scope the tool offers. It is the only secret of the environment, and it is never a repository secret. One variable, `PAYMENTS_TOOL`: the slug of the adapter. `fetch` checks both before any call (`data_pull_payments.settings`) and names what is wrong, never a value |
| Adapter | One module of `scripts/control/payments/` for each payment tool, with four names: `SLUG`, `HOSTS` (the HTTPS hosts it calls), `TEST_ONLY`, and `fetch(key, start, end, call)`, which returns a list of records. `payments.ADAPTERS` lists the adapters of the checkout: today `fake` alone. The fake adapter reads a made-up vendor under `.invalid`, and `fetch` refuses it on GitHub Actions, so the job cannot write made-up money to `data` |
| Record | `{"date", "plan", "country", "currency", "gross", "refunds", "payments", "refund_count"}`: one payment, one refund or a total. The job leaves out, and counts, a record with any other key, a date outside the window, a currency that is not three capital letters, or a number that is not a whole number of 0 or more. An adapter copies those eight fields out of the vendor's answer and nothing else |
| HTTPS | An adapter reaches the network only through the job's function `call`: `GET` or `POST`, over HTTPS on port 443, to a host on its `HOSTS`, with no redirect. A failed call names the step and the HTTP status. The body of an error answer is never read, because a vendor may repeat the key or a customer's data in it. An error of the adapter itself shows its type, never its text. The key travels in a header only, and a snapshot whose text would hold the key is not written |
| Window | The 35 days that end the day before the run date in UTC (`snapshot.pay_window`, `snapshot.PAY_WINDOW_DAYS`). Every run reads the whole window again, so a late refund or a corrected day replaces the earlier total |
| Snapshot | `data/pay/<YYYY-MM-DD>.json` (the run date). Schema 1, keys in this order: `vendor`, `schema`, `tool`, `snapshot_date`, `generated_at`, `start_date`, `end_date`, `amounts`, `filter`, `counts`, `daily`, `rows`. One text form only (`snapshot.render`): one header key a line, then one JSON object a line for each daily total and each row |
| Rows | One object per day, plan, country and currency, keys in this order: `date`, `plan`, `country`, `currency`, `gross`, `refunds`, `payments`, `refund_count`. Sorted by the first four, none twice. `gross` is the amount of that day's payments before refunds, `refunds` the amount refunded that day (a refund counts on the day of the refund), `payments` and `refund_count` the two counts. Every amount is a whole number of the currency's smallest unit, cents for USD and yen for JPY (`amounts` is `minor units`), so nothing is rounded between the tool and the ledger. Currencies are never added together |
| Daily totals | `daily`: one object per day and currency, keys `date`, `currency`, `gross`, `refunds`, `payments`, `refund_count`: the total of that day's rows. The validator works it out again from the rows and refuses a difference |
| What never enters | A customer id, an email address, an order id, a card detail, a name: no key exists for one, and `snapshot.validate` refuses any other key, type, order or form, in the snapshot, in `filter`, in `counts`, in a daily total and in a row. A `plan` is an id of letters, digits, `.`, `_`, `:` and `-`, at most 64 characters; any other plan text, or one with personal data, becomes `(other)`. A `country` is two capital letters, a `currency` three. The text passes the PII scan (`lib/pii.py`) and holds no control or invisible character |
| Country rule | A country with fewer than 3 payments in the window (`snapshot.PAY_MIN_PAYMENTS`, counted over all plans and currencies) is summed into `(other)`, so a lone buyer's country is not stored. The validator counts again and refuses a snapshot that keeps such a country |
| Limits | At most 8 MB and 100,000 rows, as in section 21. A snapshot that would pass a limit is not written and the job fails: a total is never cut to fit, because part of the money would read as all of it |
| Job `commit` | Actions environment `control`, `permissions: contents: read`. It checks out `main`, downloads the artifact, and runs `check` (the artifact holds `pay.json` and nothing else; the snapshot passes `snapshot.validate`; its date is the run date) before the App token step mints the `mkt-control` token (`permission-contents: write`). Then `commit`: one commit `data-pull-payments: pay <date>` on `data` through `data_branch.write`, the writer of section 21. It never holds the payments key |
| Scan | As in section 21: `lib/injection.py` over the snapshot text, and `data/pay/<date>.json.flag` on a hit. A plan id is the only text of the tool in a snapshot, and it can spell words only with `-`, `_`, `.` and `:` |
| Branch | `data`, with the ruleset `data` of section 21. Only the job `commit` of a data-pull workflow writes it |
| Session read | `scripts/read_snapshot.sh pay <YYYY-MM-DD or latest>`, with the rules of section 21: the copy `inputs/untrusted/<UTC date>/snapshot-pay-<date>.txt`, at most 192 KB. A larger snapshot is copied in part: the header, the daily totals of every day and the rows of the newest whole days that fit; the header line `copy` says so, and a plan or country that is not in a part copy is not a zero. The numbers are evidence: finance_lead cites the copy as the source of a ledger row (memory section 18) |
| Other reads denied | The rules of section 21 for `gh api` and git name the branch, not the vendor, so they cover `data/pay/` as they stand |
| Registry | One row in memory section 17 for each agent that reads the snapshot (the row form is below). The key is rotated quarterly ([runbooks/payments.md](../runbooks/payments.md), "Rotate the key") |
| Owner-only | The workflow, the scripts and the adapters are owner paths (section 3) |

The registry row for the payments snapshot, for finance_lead:

```markdown
| finance_lead | `.github/workflows/data-pull-payments.yml` (payments snapshot, read with `scripts/read_snapshot.sh`) | R | Actions environment data-payments: secret PAYMENTS_API_KEY, read-only | #<pr> | <date> |
```

## 29. Mandate and delegated approval

Release R3 (`docs/roadmap.md`, "After Phase 5: releases R2 to R9, the autonomous workforce"). Built: 29.1, the mandate file `policy/mandate.yaml` with its loader, 29.2, the required check `mandate-check`, 29.3, the asks (package 3.3), 29.4, the work classes of a pull request (package 3.4), and 29.5, the plan routine (package 3.2). Reserved, and read by no script, hook, check or workflow yet: the conditions and the order of the `delegate` job, the approvals ledger on `control-state` and the modes in `control/state.json`. Build packages 3.5 to 3.9 write them, each one its own part, before the code of that package.

Nothing built here approves or merges anything. Until the `delegate` job exists and its switch is on, the owner approves and merges every agent pull request (section 11), which is mode A, whatever the mandate says.

### 29.1 The mandate, `policy/mandate.yaml`

The mandate is the one file you approve. It says who approves the work of each department and the limits the department works inside. It is an owner-only path (section 3), so it changes only by your own pull request, and a change to it is your approval. `scripts/lib/mandate.py` holds its form and is the only reader.

The file is in the subset of `scripts/lib/miniyaml.py`. It has exactly these seven keys:

| Key | Holds | Values |
| --- | --- | --- |
| `schema` | The form of the file | `1`. A number the code does not know is an error, never an older form |
| `objective` | The net revenue target and the limits on the counter-metrics | A map of `period` (`YYYY-MM`), `net_revenue_target_usd` (whole USD; a target needs its period), `refund_rate_max_pct`, `unsubscribe_rate_max_pct`, `complaint_rate_max_pct`, `retention_min_pct` (a percent from 0 to 100, at most two decimals) and `store_rating_min` (1 to 5, at most one decimal) |
| `limits` | The two numbers of the circuit breakers | A map of `overturn_rate_max_pct` (a percent) and `check_in_days` (1 to 30) |
| `ceiling` | The highest level an agent reaches without you | `L0`, `L1` or `L2` |
| `departments` | One row for each department of `design/spec.json` (section 27.1), each one once and no other | `id`, `mode` (`A`, `B`, `C` or `D`), `headcount` (a whole number), `paid_usd` and `agent_usd` (whole USD a month) |
| `delegation` | One row for each class of work the controls may approve | `class` (`plan`, `brief`, `memory`, `draft`, `report`, `directive` or `claim-fact`) and `level`, the level the agent of the pull request needs (`L0`, `L1` or `L2`) |
| `lanes` | One row for each lane with its own ceiling or its own envelope | `id` (a lane id of section 19), `ceiling`, `paid_usd` |

An empty value (`""`) means "not set", and the rule of today applies: the number of the guardrail row for a counter-metric (rows g08 to g11), the cap of the spec for a headcount, no envelope of its own for a department or a lane. `schema`, `ceiling`, a `mode`, a `class` and a `level` are never empty. An empty list is `[]`.

**The modes.** One mode for each department:

| Mode | Who approves |
| --- | --- |
| `A` | You approve everything. This is the behaviour before the mandate |
| `B` | The controls approve the classes of the delegation table |
| `C` | Mode B, and the controls approve live actions on named lanes |
| `D` | Mode C, and the controls approve spend inside the envelope |

A class is delegated in a department only when both hold: the class has a row in `delegation`, and the department's mode allows it (`mandate.mode_allows`; mode A allows none, and the seven classes are internal work, which mode B covers). `Mandate.delegation_level(<department>, <class>)` gives the level the agent needs, or nothing.

**What a release supports.** The form names four modes and three levels. The code of a release supports fewer: `mandate.MODE_MAX` is `B` and `mandate.CEILING_MAX` is `L1` (release R3; mode C and a lane ceiling of `L2` open in R4, mode D in R6). A mandate above either is invalid.

**The template's mandate.** Mode `A` for every department, `delegation: []`, `ceiling: L0`, `lanes: []`, no target, no envelope and no headcount, and the two limits `overturn_rate_max_pct: 5` and `check_in_days: 10` (decision 10 of `docs/decisions/autonomous-workforce.md`, and the overturn rate of gate R3). It is `mandate.render(mandate.default_data(<the departments of the spec>))`, byte for byte. With it a product behaves as it does today.

**Fail closed.** `mandate.load()` never raises. A file that is missing, does not parse, or breaks any rule of `mandate.validate` gives the closed mandate: mode A for every department, nothing delegated, ceiling `L0`, no lane and no number at all. A reader asks `mode()`, `delegation_level()` and `ceiling()` and needs no error handling of its own to stay safe. A department the mandate does not name is at mode A.

**Who reads it.** In package 3.3: `mandate-check` (29.2), the ask rules of `protected-paths` (29.3), `scripts/fill_mandate.sh` and the template sync. Nothing acts on a value yet:

| Value | Acts from | Until then |
| --- | --- | --- |
| `mode`, `delegation` | Package 3.5, the `delegate` job | You merge every agent pull request |
| `limits` | Package 3.8, the circuit breakers and the owner check-in | Guardrail row g28 keeps its 72 hours |
| `ceiling` | Package 3.9, automatic promotion | You merge every promotion pull request (section 16.6) |
| `headcount` | Package 3.5, when the `delegate` job approves a plan that wakes an agent | The caps of the spec alone decide (`enable-list`, section 27.1). The mandate may lower a headcount and never raises a cap |
| `paid_usd`, `agent_usd` | Release R6, the Budget Controller | The two caps of the intake and the guardrail rows g03, g04 and g22 decide |
| `objective` | The business reviews, when they print the target | Nothing |

**One form, written by a tool.** `mandate.render` writes the file with its comments. `scripts/fill_mandate.sh` is the owner tool that writes it (it refuses under a role, as every owner tool does, and it is not on the session script list of section 10): `scripts/fill_mandate.sh [--dry-run] [--envelopes] [--set PATH=VALUE ...] [--ask asks/<ask_id>.md] [--root DIR]`.

- `--set` applies one setting: `ceiling=L1`, `objective.<key>=...`, `limits.<key>=...`, `departments.<id>.<mode|headcount|paid_usd|agent_usd>=...`, `delegation.<class>=<level>` (`none` takes the class out), `lanes.<lane id>.<ceiling|paid_usd>=...` (`lanes.<lane id>=none` takes the row out). An empty value unsets.
- `--envelopes` fills the two envelopes of every department from the intake (P = `monthly_paid_budget_cap`, A = `monthly_agent_budget_cap`) and the agents awake in `memory/enable-list.yaml`: `paid_usd` is P for the department that holds the pod `paid` and 0 for every other; `agent_usd` is A times the department's share of the awake agents, rounded down to a whole dollar. The control agents are awake and belong to no department, so their share is in no envelope. It needs a complete intake and one awake agent.
- `--ask` applies the change of one ask with target `mandate` (29.3). Your run is the approval, so read the ask first.
- With none of the three it writes the file again as it is.

Before it writes, the result must pass the rules of `mandate-check` that need no pull request. Exit 0 written, unchanged or a dry run; 1 refused; 2 an unreadable file, a usage error or a refused environment. A hand edit is allowed: the check reads the values, not the comments.

**A change to the form.** `mandate-check` validates the file with the code of the base commit, and the loader on `main` reads the file on `main`. A new key, a new class, a higher `MODE_MAX` or `CEILING_MAX` therefore takes two owner pull requests, as a change to the agent files does (section 19): first the code, which reads the new form and still reads the old one, with the file unchanged; then the file. A pull request that holds both fails `mandate-check`. One exception: the pull request that brings the mandate to a repository that has none (29.2).

**The template sync** treats `policy/mandate.yaml` as a merged file (section 25.1): the product's values are your approval, and the sync keeps every one.

### 29.2 The required check `mandate-check`

`.github/workflows/mandate-check.yml` and `scripts/checks/mandate-check.py`, no model, with the structure of section 11: `pull_request` into `main`, the base guard, the check code from the base commit, the pull request's files read from git objects at the head.

It applies when the pull request changes `policy/mandate.yaml` or a file its limits are read from: `memory/00-intake.md` (the two caps and the product type), `policy/lanes.yaml` (the lanes) or `design/spec.json` (the departments and their caps). Any other pull request gets success "not applicable". All four files are read at the head. The spec is the head's too, not the base's: every pull request that passes holds only your commits when it changes the mandate, and a new department then arrives with its row in one pull request.

| Rule | Fails when |
| --- | --- |
| `missing-file` | The pull request deletes or moves the mandate |
| `parse` | The file is not in the subset of `miniyaml.py` |
| `schema` | A key is missing or unknown, or a value does not have its form |
| `mode` | A mode is not `A`, `B`, `C` or `D`, or is above `MODE_MAX` |
| `ceiling` | A ceiling is not on the ladder `L0`, `L1`, `L2`, or is above `CEILING_MAX` |
| `delegation` | A row names an unknown class, or a level that is not on the ladder |
| `department` | The rows are not exactly the departments of the spec |
| `envelope-cap` | The `paid_usd` of the departments together, the `paid_usd` of one lane, or the `agent_usd` of the departments together is above the cap of the intake. An envelope that is set while the intake holds no valid cap fails too, so the template's blank intake allows no envelope |
| `headcount-cap` | A headcount is above the cap of the spec for that department under the intake's product type: its own cap in the rollout (section 27.1), or 30, the last phase cap, for a department that counts toward the phase cap (`mandate.PHASE_CAP_MAX`). A headcount that is set while the intake holds no valid product type fails too |
| `lane` | A lane row names no lane of `policy/lanes.yaml` |
| `input` | `design/spec.json` cannot be read at the head, or names no department |
| `owner-branch` | The pull request changes the mandate from an agent branch (`claude/`), or from another repository |
| `owner-commits` | The pull request changes the mandate and is not yours, or one of its commits is not |

The last two rules apply only when the pull request changes the mandate itself. A Day 0 intake pull request changes the intake from `claude/intake/`, and the other rules read it.

**The owner rule.** You are `MKT_OWNER_LOGIN`, or the owner of the repository while it is unset (a value that is set and is not a GitHub login fails). The job reads the pull request and its commits through the REST API (`GET pulls/<n>` and `GET pulls/<n>/commits`) with `GITHUB_TOKEN` (`pull-requests: read`, passed as `GH_TOKEN`). The pull request's author is you, its head is in this repository and is the head the run was started for, and every commit has your login as its author and as its committer; GitHub's `web-flow` passes as committer (an edit or a merge on github.com). It is the commit rule of `scripts/owner_merge.sh` (section 11). The rule fails closed: no pull request number, no answer from the API, a commit GitHub matched to no login, or a list that does not hold as many commits as the pull request counts all fail. A commit name can be faked; the real lock on who pushes is the ruleset `agent-branches` (section 4), and `protected-paths` fails an agent pull request that touches `policy/`.

**A repository with no mandate yet.** The workflow file of a `pull_request` run is the pull request's own, and the check code is the base's. So in the pull request that brings the mandate, to the template or to a product by template sync, the base holds no check script. For this one case the step answers "not applicable" and succeeds: the base holds none of `scripts/checks/mandate-check.py`, `policy/mandate.yaml` and `scripts/lib/mandate.py`. A base that holds the mandate or its loader and no check script fails, as every other check does. The pull request's own copy of the check never runs.

**Required.** The check is a required status check of `main` once you add the context `mandate-check` to the ruleset, after the package has merged and one pull request showed it green, as for `agents-drift` (section 11). `scripts/owner_merge.sh` refuses a failing run before that too, because it refuses every failing check.

Exit 0 pass or not applicable, 1 a rule failed, 2 the check could not run. The output names keys, ids, paths and rules, never a value of a file.

### 29.3 Asks

Three kinds of item reach you: a budget, a tool, and an action only a human may take. The head of a department writes each one as a file, `asks/<ask_id>.md`, a doer-writable path of the class `ask` (section 3). `ask_id` is `A-<YYYY>w<WW>-<NN>`, as `A-2026w52-01`. `scripts/lib/ask.py` holds the form.

**An ask approves nothing.** Merged, it waits in your queue. Only your own pull request changes the mandate or the lane registry. With no answer by the end of its `expires` day, nothing runs.

Front matter, flat `key: value` as in briefs, every key required and no other key:

| Key | Values |
| --- | --- |
| `ask_id` | The id; it is the file name |
| `kind` | `budget`, `tools` or `human-only` |
| `from_agent` | The head of `department` |
| `department` | A department id of `design/spec.json` |
| `target` | The file the change is made to: `mandate` (`policy/mandate.yaml`), `lanes` (`policy/lanes.yaml`) or `none`. A budget ask has `mandate` or `none` (a cap of the intake is `none`, in words), a tools ask any of the three, a human-only ask `none` |
| `expected_net_revenue_usd` | A whole number of USD for the 28 days after the change, or `unknown` |
| `cost_usd` | A whole number of USD a month that the change adds |
| `expires` | `YYYY-MM-DD`, a real date, from the day the ask is added to 90 days after it |
| `prepared` | `none`, or a file under `actions/` or `drafts/` that exists at the head: what you act with |

Sections, in this order, none empty and no other: `ask`, `change`, `expected_net_revenue`, `cost`, `risk`, `undo`, `no_answer`. The whole file passes the PII scan and holds at most 20,000 characters.

**The exact change.** The section `change` holds what your approval changes, and nothing else changes:

- Target `mandate`: one setting a line, at most 20, in the form `<path> = <value>` of `scripts/fill_mandate.sh --set` (29.1), such as `departments.marketing.mode = B`. Applied to the mandate at the head they change something and give a mandate whose form holds; an ask for mode C fails while `MODE_MAX` is `B`. The limits that need another file (the intake caps, the caps of the spec, the registry) are checked on your pull request, by `mandate-check`.
- Target `lanes`: the four values of one lane that `scripts/new_lane.sh` takes (section 22.1), one a line: `lanes.<lane id>.adapter = ...`, `.agents = ...`, `.channel = ...` and `.undo = yes` or `no`. Release R4 adds the cap, the kill threshold and the drill results that open a lane.
- Target `none`: the steps in words.

**The rules.** `protected-paths` (section 11) has two rules for a file of the class `ask`; every other path under `asks/` is owner-only:

| Rule | Fails when |
| --- | --- |
| `ask-rewrite` | The file is changed, renamed or deleted. An agent pull request adds an ask and never touches one; a new ask gets a new id |
| `ask-invalid` | The ask does not validate at the head (`ask.validate_text`): a key, a section, a `from_agent` that is not the head of the department, an `expires` that is past or more than 90 days ahead, a `prepared` file that does not exist, a `change` the mandate does not accept, or the PII scan |

Any `claude/` branch but a rerun branch may add an ask. **`scripts/card.sh ask-check <path>...`** validates asks in a session with the same function, against the mandate of the working tree. Exit 0 valid, 1 not.

**What is not built.** No skill writes an ask yet, and no stage list of section 3 names `asks/`: the plan routine and the monthly review's section `The mandate for next month` will. Owner Desk shows the asks and makes the change by your own pull request (release R3, its package 3.10). On your machine, `scripts/fill_mandate.sh --ask asks/<ask_id>.md` applies an ask with target `mandate` to the working tree, for your own pull request.

**The template sync** treats `asks/` as the product's: it is on `EXCLUDED_DIRS` and never synced.

### 29.4 Work classes

Each agent pull request has one work class. `scripts/control/classify.py` gives it with one pure function, `classify.classify`, from the changed paths, the labels, the head branch and the result card. The function reads no file and nothing from the network: `scripts/control/precheck.py` (section 16.5) collects the facts and writes the answer into `precheck.json` as `work_class`, and prints one line `work class: <class>` with the refusals. Nothing acts on the class yet: the `delegate` job (package 3.5) reads it with the mandate. The class changes no mode, no status and no finding of `control/check`, and the model is not told it.

The classes are the seven a delegation row may name (`mandate.CLASSES`, 29.1) and `owner`. `owner` means that only you approve the pull request, whatever the mandate says: no delegation row can name it. **Anything the function does not know is `owner`.**

| Class | Head branch | Label | Paths |
| --- | --- | --- | --- |
| `plan` | `claude/plan/<date>/plan`, `claude/plan/<date>/owner` (29.5), or `claude/plan/<date>` from a session before package 3.2 | `plan` | `plan/`, `memory/enable-list.yaml`, wakes and pauses (the rename of section 3), `briefs/` |
| `brief` | `claude/make/<date>/<name>` | none | `briefs/` only |
| `memory` | `claude/<make, sense or retro>/<date>/<name>-memory` | `memory` | one doer-owned memory section, with one card |
| `draft` | `claude/<make, sense, retro or smoke>/<date>/<name>` | none | `drafts/`, and `memory/proposals/` but for a proposal for section 5 |
| `report` | `claude/review/<date>/<name>` | `report` | business reviews (section 27.2), added |
| `directive` | `claude/<talk-office or talk-marketing>/<date>/<n>` | `directive` | the one `directives/<YYYY-MM-DD>-<n>.md` the branch names, added, with no card |
| `claim-fact` | `claude/make/<date>/<name>` | none | one new `memory/proposals/05-<brief_id>.md`; every source of the card is a file of the repository, and `memory/01-product-facts.md` is among them |

Result cards (`cards/<card_id>.md`) and audit lines (`ledger/audit/`) ride in every class but `directive`, which has no card. "None" means none of the four class labels; `T2` and `friday-batch` say nothing about the class. The paths, the branch and the labels together must be exactly one row: that row is the shape.

**Refusals.** Each rule below makes the class `owner`. All that apply are listed, in this order:

| Rule | The pull request |
| --- | --- |
| `branch` | Comes from a branch that is not in the table: an owner branch, `claude/intake/`, `claude/rerun/`, `claude/t0/`, a lock, a name of another form |
| `owner-path` | Changes an owner-only path (`paths.classify` says `owner`: `policy/`, `.github/`, `scripts/`, an agent file that is not a wake or a pause in a plan, an agent instruction file, an odd file name) or the intake |
| `action` | Changes a path under `actions/`. A prepared action is yours until release R4 adds the class `action` |
| `untrusted` | Changes a path under `inputs/untrusted/`, or a card cites a file there (`cards.untrusted_sources`), or a card says `instruction_found: yes`. Work that rests on third-party text is not delegated in release R3 |
| `ask` | Adds an ask (29.3). You read an ask by merging it, until Owner Desk shows the queue |
| `eng-request` | Holds a request to engineering (`drafts/eng-requests/`, section 3.1): its merge sends it out |
| `rerun` | Holds blind rerun output (`drafts/rerun/`, section 20) |
| `failed-run` | Holds a `cards/*.failed` sentinel of the `Stop` hook |
| `removal` | Deletes, renames or copies a file, or changes its type |
| `rewrite` | Changes a business review, a directive or a claim proposal: each is a new file |
| `unknown-path` | Changes a doer-writable path that no class holds: a proposal for section 5 under another name, a file in `cards/` that is no card |
| `t3` | Carries the label `T3`, or a card, its brief (on the base or the head) or the recomputed tier is `T3` |
| `human-only` | Names a brief whose `## hitl_tier` section holds a human-only reason of the router (`route.REASON_ALWAYS_T3`: price, legal, privacy, data export, cards and caps; `route.REASON_NAMED_PERSON`: contact with a named person), on the base or the head |
| `label` | Carries a label of yours or of the controls (`gate`, `promotion`, `overturned`, `stale`, `page`, `integrity`, `duplicate`) or a label the code does not know |
| `no-card` | Changes no result card. A plan written before package 3.2 has none, so it stays yours; both forms of `/plan` write one since (29.5) |
| `card-invalid` | Holds a card that does not validate |
| `card-status` | Holds a card whose status is not `done`: a failed run, `no-brief`, `duplicate` |
| `card-agent` | Holds cards that do not name one agent |
| `no-department` | Holds a card whose agent belongs to no department: a control agent, an id the spec does not have |
| `shape` | Is not exactly one row of the class table: two classes in one pull request, the paths of a class on the branch of another, a class label on another class, a missing class label |

A pull request whose rules the precheck does not run (closed, a fork, an owner pull request, the switch off, overturned) has the class `owner` with the one refusal `not-evaluated`.

`human-only` sees what the brief records, and no more. The router writes the named-person reason only when that signal raises the tier, so a brief whose action starts at T2 (`draft_outreach`) carries none and is classed by its paths (COMPAT.md item 246 (e)). Price, legal, payment and list export are always T3, which the rule `t3` holds.

**`work_class` in `precheck.json`:** `{"class", "shape", "refusals", "agent", "department"}`. `class` is one of the eight. `shape` is the row the paths, branch and labels make, or `""`. `refusals` is the list of rule ids, empty exactly when `class` is not `owner`. `agent` is the one agent of the changed cards and `department` its department (section 27.1), each `""` when unknown. The delegation table is read with them: `Mandate.delegation_level(<department>, <class>)` (29.1).

**A directive has no card** (section 27.4). A talk writes one file and nothing else, so the card rules (`no-card` to `card-agent`) do not apply on the branch of a talk routine, and a card there is not the class (`shape`). The `agent` of a directive is the head you spoke to, the main role of the branch's talk routine; a talk branch of a routine the pack does not have is `owner` (`branch`).

### 29.5 The plan routine

Build package 3.2 (COMPAT.md item 248; [runbooks/plan-routine.md](../runbooks/plan-routine.md)). The weekly plan, steps 2, 3 and 6 of the loop, no longer needs your Monday session: a routine writes it. Until the `delegate` job exists (above), you still approve it: the plan pull request waits for your merge.

**The routine.** `pack.json` has the routine `plan`: prompt `Run /plan routine`, schedule `17 7 * * 1` (Monday 07:17 local, one hour after Sense and one hour before the review), main role `cmo`, with a lock, in the doer environment. It exists in a product only once you create it at claude.ai; nothing in the template starts it. Its card id is `plan-<YYYY-MM-DD>`.

**Two forms of one skill.** `.claude/skills/plan/SKILL.md` reads its argument. The word `routine` is the routine form; anything else is the owner form, your own cloud session, where the text is your notes for the week. The skill is no longer closed to the model (`disable-model-invocation`), because a routine prompt reaches a skill through the model (COMPAT.md item 19); its text says never to start it in another session, as `/make` and `/talk` say.

| | Routine form | Owner form |
| --- | --- | --- |
| Started by | the Plan routine, `Run /plan routine` | you, `/plan` and your notes, in a cloud session |
| Branch | `claude/plan/<date>/plan` | `claude/plan/<date>/owner` |
| Lock | `scripts/lock.sh plan <date>`, the branch `claude/plan/<date>/lock` (section 4) | none |
| A week that has its plan | Ends as a duplicate run (below) | Not checked: you decide |
| Questions | None. It waits for no answer | It shows you the plan and applies your edits |
| A held brief (`close-briefs`) | Left as it is, named under `## Risks` and in the card | You decide |
| `scripts/wake.sh` refuses | The plan drops what the script refused, with the reason under `## Risks` | You fix the plan |
| A denied or failed command | A failed card, and the pull request still opens | It stops and shows you |

Both forms write the same things: the plan `plan/<week>.md` with its ten sections (`## Directives` answers every open directive, section 27.4), the wakes and pauses through `scripts/wake.sh`, one routed brief for each task, the result card `cards/plan-<date>.md` (agent `cmo`, tier T2 or higher, never lower), and one pull request labelled `plan` with the plan as its body. `scripts/card.sh brief-check` passes before the commit. The pre-mortem runs on the label as before (section 16).

**The branch names.** Git cannot hold a branch `claude/plan/<date>` beside the lock `claude/plan/<date>/lock` (section 4), so a plan branch has a last part: `plan` for the routine, `owner` for your session (`lib.paths.PLAN_BRANCH_LEAVES`). The owner form changed its name too, so that your own session works on a Monday the routine ran. Every rule that names a plan branch reads the prefix `claude/plan/`: the path rules of section 3, `protected-paths`, `enable-list`, the merge audit. The work class `plan` (29.4) takes the two new names and the old one.

**A week has one plan.** After the lock, the routine form runs `scripts/card.sh prs --since <Monday> --label plan`. An open or merged plan pull request of this week, from an earlier run or from your own session, ends the run as a duplicate: a card `plan-<date>` with the status `duplicate` on `claude/plan/<date>/duplicate-<time>`, and no pull request. A plan pull request you closed does not count. A second run on the same date is a duplicate by the lock rule, so a plan you returned is planned again in your own session, with your notes, or by the routine on a later date.

**A missing plan.** `guardrails.yaml` has an `expected:` row `plan` (branch prefix `claude/plan/`, `days: mon`, `expected_by_local: "09:00"`) with the key `switch: MKT_PLAN_ENABLED`. It counts only while that repository variable is exactly `true` (the rule of the `review` row, section 27.2), so a product without the routine is never paged. With it, the heartbeat pages at 09:00 on a Monday when no pull request from `claude/plan/<date>/` exists; one from your own session counts. The heartbeat counts the runs of `plan` toward the daily run ceiling.

**Not changed.** The Review routine reads this week's plan from `main` only: while the plan pull request is open, the review says `Not planned yet.` under Next week. The agent file of `cmo` still names `/plan` and a `claude/plan/<YYYY-MM-DD>` branch; new wording is agent file format 3 (section 19), in a later pull request. Row D91 of COMPAT.md records the first run in the cloud.

## 30. Requests between departments

Reserved for release R5 (`docs/roadmap.md`, "After Phase 5: releases R2 to R9, the autonomous workforce"). Not built: no script, hook, check or workflow reads this section, and nothing in it binds a session yet. Until it is built, the only request form is the engineering request of section 3 (`drafts/eng-requests/<brief_id>.md`).

It will hold one request form for every pair of departments and the rules for a handoff. Build package 5.2 writes it before its code.
