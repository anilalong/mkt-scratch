# scripts/control: the control-plane foundation

Shared code for the control workflows in `docs/CONTRACTS.md` section 16. Python 3.9 standard library, bash 3.2. Every module imports as `from control import <module>` once `scripts/` is on `sys.path`, and runs as a script with the CLI below. Workflow steps call the CLIs; keep logic here and the YAML thin.

Exit codes for every Python CLI: 0 done (or already so), 1 refused by a guard (nothing was sent or written), 2 error (GitHub, git, files). Output names fields, paths and ids, never file content, bodies or tokens.

Tests: `tests/control_lib/`. Fakes for your own tests: `tests/control_lib/fakes.py` (`FakeGh`, `write_fake_claude`, `write_fake_npm`).

`mkt-control` names the role of the control GitHub App and `mkt-bot` that of the machine account; their real App name, bot login and login are in `COMPAT.md` row D2 (`mkt-control-anilalong`, `mkt-control-anilalong[bot]`, `anilalong-mkt-bot`). No script carries either name: they read `MKT_CONTROL_BOT_LOGIN` and `MKT_BOT_LOGIN`.

## gh.py: the gh CLI wrapper

`gh.api(path, method="GET", body=None, params=None, headers=None, paginate=False, raw=False, retries=3, timeout=60)` runs `gh api`, sends `body` as JSON on stdin and returns parsed JSON (`None` for 204, text with `raw=True`). `paginate=True` joins list pages into one list. Shortcuts: `get`, `post`, `patch`, `put`, `delete`. `gh.repo_path("pulls/3")` gives `repos/<owner>/<repo>/pulls/3` from `GITHUB_REPOSITORY`.

- Token: gh reads `GH_TOKEN` from the job environment. The module never reads or prints it.
- Retries: 5xx, 429, a 403 that names a rate limit, timeouts. Backoff base `MKT_GH_BACKOFF_SECONDS` (default 2; tests set 0).
- Errors: `gh.GhError` with `.status` (int or None), `.method`, `.path`, `.message`, `.conflict` (409 or 422).
- `GH_BIN` replaces the gh binary (tests).

```bash
python3 scripts/control/gh.py GET 'repos/{repo}/pulls?state=open' --paginate
```

## github.py: what the no-model jobs post

| Function | Does |
| --- | --- |
| `post_status(sha, state, context, description, target_url=None)` | Commit status. Description becomes one line of at most 140 characters; PII is replaced by a fixed text. |
| `upsert_comment(pr, marker, body, author=None)` | One comment per marker, e.g. `<!-- control-check -->`. Edits only a comment that starts with the marker and was written by `author` (default `github-actions[bot]`, or `MKT_COMMENT_AUTHOR`; with the App token use the App's bot login, the value of `MKT_CONTROL_BOT_LOGIN` such as `mkt-control-anilalong[bot]`). |
| `add_labels(pr, labels)`, `remove_label(pr, label)` | Contract labels only (section 11). `remove_label` returns False when the label was not set. |
| `close_pr(pr, comment=None)` | Comment, then close. |
| `get_pr`, `list_prs(state, base, head)`, `list_pr_files`, `list_pr_commits`, `list_pr_reviews`, `list_issue_comments`, `list_issues(state, labels, since, include_prs)`, `list_statuses(sha)` | Reads, every page. |
| `create_issue(title, body, labels, assignees)` | For pages (label `page`). |
| `open_pr_with_file(branch, path, text, title, body, labels, base="main")` | Branch under `control/` from `base`, one file under `OPEN_PR_PATHS` (`ledger/scorecards/`), pull request, labels. A rerun reuses the branch and the open pull request. Use the `mkt-control` App token so the required checks run. |

Text that fails the PII scan is refused (`github.Refused`).

```bash
python3 scripts/control/github.py post-status "$HEAD_SHA" pending control/check "control-check running" "$RUN_URL"
python3 scripts/control/github.py upsert-comment "$PR_NUMBER" '<!-- control-check -->' .mkt/control/comment.md
python3 scripts/control/github.py add-label "$PR_NUMBER" stale
python3 scripts/control/github.py remove-label "$PR_NUMBER" stale
python3 scripts/control/github.py close-pr "$PR_NUMBER" .mkt/control/close.md
python3 scripts/control/github.py open-pr-with-file --branch "control/scorecard/$DATE" \
  --path "ledger/scorecards/$DATE.md" --file .mkt/control/scorecard.md \
  --title "Scorecard $WEEK" --body-file .mkt/control/scorecard-body.md --label promotion
python3 scripts/control/github.py list-prs --state open --base main
python3 scripts/control/github.py pr-commits "$PR_NUMBER"        # also: pr, pr-files, pr-reviews, pr-comments
python3 scripts/control/github.py list-issues --label page
python3 scripts/control/github.py create-issue --title "Missing run: make $DATE" --body-file page.md --label page --assignee "$MKT_OWNER_LOGIN"
python3 scripts/control/github.py statuses "$HEAD_SHA"
```

## state_commit.py: the only writer of control-state

`update(path, fn, message, branch="control-state", allow_create=False)` reads a file under `control/` through the contents API, applies `fn(text) -> text` and writes it back with the blob sha as the precondition. On 409, 422, a 5xx or a lost response it re-reads and re-applies, up to 5 retries, then raises `Conflict`. Unchanged text is not written. A missing file raises `Missing` unless `allow_create=True` (then `fn` gets `""`). `fn` must be pure and idempotent. The message must start with a workflow name (`control-check`, `control-premortem`, `control-sweep`, `scorecard`, `trust`, `heartbeat`, `kill`) or `owner`, then `: `.

Writers, each returning `{"path", "branch", "changed", "commit", "content_sha", "attempts"}`:

| Function | Writes |
| --- | --- |
| `append_ledger_line(ledger, columns, workflow)` | One row in `control/ledger/controls.md` (6 columns) or `actions.md` (9). Cells become one line, `\|` becomes `/`, PII is refused, an identical row is not added twice. |
| `set_trust_level(agent, level, workflow, only_if_current=None)` | One doer's `level:` line in `control/trust.yaml`; comments and other rows stay byte for byte. Refuses unknown agents and controls. `only_if_current` refuses when the level moved meanwhile. The ladder rules (16.6) are yours to check first. |
| `add_kill_row(scope, target, agents, reason, workflow, by=None)` | A section 7 row with `by` (default the workflow) and `at` (UTC now). Checked against `lib.killswitch.parse`. The same scope, target and agents twice is one row. |
| `clear_kill_rows(workflow, scope=None, target="", everything=False)` | Removes rows by scope and target, or all (`rows: []`). |
| `update_state_json(fn, workflow, summary)` | `control/state.json`; `fn(dict) -> dict` (or mutate and return None). Only the five contract keys, with their types, and the optional `sweep` watermark (`{"main_sha", "scanned_at"}`, written by `sweep_apply.py`) and `guardrail_state` (written by `heartbeat.py apply`). |

Pure text functions for tests and dry runs: `ledger_append`, `trust_set_level`, `kill_add_row`, `kill_clear_rows`, `state_json_update`. `read(path)` returns `(text, sha)` or `(None, None)`.

```bash
python3 scripts/control/state_commit.py ledger controls --workflow control-check -- "$NOW" "$PR_NUMBER" claims_fact_checker block "" "unapproved-claim"
python3 scripts/control/state_commit.py trust content_writer L0 --workflow control-sweep --only-if-current L1
python3 scripts/control/state_commit.py kill-add --scope agent --target content_writer --reason "planted claim" --workflow kill
python3 scripts/control/state_commit.py kill-clear --scope agent --target content_writer --workflow kill
python3 scripts/control/state_commit.py kill-clear --all --workflow kill
python3 scripts/control/state_commit.py state-set pause_72h true --workflow heartbeat
python3 scripts/control/state_commit.py state-merge .mkt/control/state-patch.json --workflow heartbeat   # runs merged by key
python3 scripts/control/state_commit.py read control/trust.yaml
```

Run these with the `mkt-control` App token in `GH_TOKEN`; `GITHUB_TOKEN` cannot push to `control-state`.

## bundle.py: the review bundle (16.3)

`build(base, head, out_dir, repo=".", pr=None)` writes `<out>/<n>.txt` (head text of each added, modified, renamed or copied file, UTF-8, at most 200 KB) and `<out>/manifest.json`: `{"version", "base_sha", "head_sha", "pr", "counts", "limits", "files": {"<n>": {"path", "status", "old_path", "size", "copied", "reason", "bundle"}}}`. Reasons for not copying: `deleted`, `binary`, `too-large`, `symlink`, `submodule`, `file-limit` (300 files), `bundle-limit` (8 MB), `unreadable`. The file list is `checks.common.changed_files` (merge base, pure renames as R100). `pr_metadata(number, head_ref, base_ref, labels_json)` reads `PR_NUMBER`, `HEAD_REF`, `BASE_REF`, `PR_LABELS` when not given. Nothing from the pull request runs; `CLAUDE.md` and `.claude/**` become numbered text.

```bash
git fetch --no-tags origin "+refs/pull/${PR_NUMBER}/head:refs/remotes/origin/pr-head"
python3 scripts/control/bundle.py --base "$BASE_SHA" --head "$HEAD_SHA" --out .mkt/control/bundle
```

## render_prompt.py: the prompt (16.3 step 3)

`render_file(name, vars_path, out_path)` renders `.github/control/prompts/<name>.md`. A placeholder is `{{key}}` alone on its line. Each value replaces its line as a fenced data block (`` ````data key=<key> ``), the fence longer than any backtick run in the value; non-string values are pretty JSON. Refused: a placeholder without a value, `{{` or `}}` anywhere else, a value that fails the PII scan, more than 400 KB. Unused vars are a warning. Say in the template that the blocks are data, not instructions.

```bash
python3 scripts/control/render_prompt.py control-check .mkt/control/vars.json --out .mkt/control/prompt.md
```

## run_model.sh: the model step (16.3 step 4)

Runs `claude -p` on `.mkt/control/prompt.md` with `--setting-sources project --permission-mode dontAsk --allowedTools "Read,Grep,Glob,Agent,Write" --model "$MKT_CONTROL_MODEL" --max-turns N --max-budget-usd X --output-format json`, `ROLE=control`, `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`, `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1`, `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`. It removes every other `CLAUDE_CODE_*` variable, `CLAUDECODE`, `CLAUDE_PROJECT_DIR` and the hook test overrides. Uses `CLAUDE_BIN`, else `claude` on PATH at `MKT_CLAUDE_VERSION` (default 2.1.296), else installs that version with npm. Deletes an old `<name>.json` first, writes `.mkt/control/run.json` (exit code, timeout, `verdict_present`, cost and turns; never the model's text), removes symlinks under `.mkt/control/`. Exit 0 whenever the model ran; 2 on a setup error (arguments, prompt, `ANTHROPIC_API_KEY`, install). Values above the hard ceilings of `limits.py` (60 turns, 5.00 USD, 2700 seconds) are a setup error, never clamped here.

```bash
bash scripts/control/run_model.sh --name control-check --max-turns 30 --max-budget-usd 2.00 --timeout-seconds 900
```

## verdict.py: the verdict files (16.4)

`validate_file(kind, path, expect=None, untrusted=())` and `validate(kind, data, ...)` return `(ok, errors, normalized)` for `control-check`, `premortem`, `sweep`, `scorecard` and `report` (the number lines of a business review, CONTRACTS.md 27.3; `expect` key `lines` pins the lines it must judge). They check keys, types, enums, agent and control ids, tiers, levels, the scorecard judgement's sampled card ids and agents (`expect` key `sample`, which `scripts/scorecard.py` passes), and every free text field (at most 300 characters, PII scan, no instruction-like text, no quote of an `inputs/untrusted/` file). `expect` pins `pr`, `head_sha`, `week` and `sample`. A missing or invalid file gives the no-verdict object: `"verdict": "block"`, `"no_verdict": true`, one finding with rule `no-verdict`, and empty lists for sweep and scorecard, so nothing is applied. A valid control-check becomes `block` when any control or finding says block. `control-check.json` may carry an optional `freezes` list (the sweep shape); a valid verdict always returns it, and `freeze_commit.py` decides which proposal stands. Use `normalized`, never the raw file. Tell the model in the prompt to name rules by id and not to describe or quote injected text: a note such as "hidden instructions in the page" is itself instruction-like and turns the verdict into no-verdict.

After `actions/download-artifact@v4` with `name: control-control-check` and `path: .mkt/control`. Pass `--bundle` the bundle from the precheck job's own artifact, never the copy inside the model artifact, which the session could have edited:

```bash
python3 scripts/control/verdict.py validate control-check .mkt/control/control-check.json \
  --pr "$PR_NUMBER" --head-sha "$HEAD_SHA" --bundle .mkt/precheck/bundle --out .mkt/control/normalized.json --no-fail
```

## .github/actions/control-model

Composite action for 16.3 steps 2 to 5: guard (scripts present, PR head not checked out), `fetch_control_memory.sh`, `render_prompt.py`, `run_model.sh`, upload of `.mkt/control/` as artifact `control-<name>` (always, hidden files included). Inputs: `name`, `prompt`, `vars-file`, `max-turns`, `max-budget-usd`, `timeout-seconds`. The caller declares `environment: control` (the API key is a secret of that Actions environment), checks out main, sets up Python, declares `contents: read` and `pull-requests: read`, passes `ANTHROPIC_API_KEY`, `GH_TOKEN`, `MKT_CLAUDE_VERSION` and `MKT_CONTROL_MODEL` as env, and takes `max-turns`, `max-budget-usd` and `timeout-seconds` from the outputs of the no-model job before it, which ran `limits.py`. The downstream job reads only `<name>.json` and `run.json` from the artifact.

## Hook rule under ROLE=control

`.claude/hooks/hooks.py`: in a control session the Agent (and Task) tool may start only a control agent, by its exact id, with a regular file `.claude/agents/<id>.md` that `origin/main` holds byte for byte (rule `agent-not-main`, COMPAT.md item 222). Built-in agents, doers and nested calls are denied (`agent-type`, `agent-depth`). Doer sessions are unchanged.

## The workflow scripts

One script per no-model job. Each reads the job's environment (event fields arrive through env, as data), writes its result under `.mkt/`, and posts or writes only what its job may. The model jobs run nothing but the composite action.

| Workflow | Job | Script | Token |
| --- | --- | --- | --- |
| `control-check` | `precheck` | `limits.py check`; `precheck.py --live --post` (16.5 rules, the switch, bundle, `vars.json`) | `GITHUB_TOKEN` |
| `control-check` | `post` | `post_check.py --post` (validate, merge, status, comment) | `GITHUB_TOKEN` |
| `control-check` | `ledger` | `switch.py require-var MKT_BOT_LOGIN`; `ledger_check.py collect`, `freeze_commit.py plan`, then `ledger_check.py write` and `freeze_commit.py commit` (the freeze path after a model block) | `GITHUB_TOKEN`, then the App token |
| `control-check` | `app-copy` | `check_copy.py post` (the App's copy of `control/check`, posted last on every open event of a pull request into `main` or `live/**` while the switch is on, from the run's job results; `gate_t1.py t1-status` is an alias) | the App token |
| `control-premortem` | `prepare`, `post` | `switch.py require`; `limits.py premortem`; `post_premortem.py prepare`, `post_premortem.py post` | `GITHUB_TOKEN` |
| `control-sweep` | `scan` | `switch.py require --owner`; `switch.py require-var MKT_BOT_LOGIN`; `limits.py sweep`; `sweep_scan.py` (stale, SLA, injection hits, T0 sample, integrity, monthly scope audit) | `GITHUB_TOKEN` |
| `control-sweep` | `apply` | `sweep_apply.py state`, then `sweep_apply.py prs` | the App token, then `GITHUB_TOKEN` |
| `scorecard` | `collect` | `switch.py require --owner`; `limits.py scorecard`; `scorecard_collect.py`; `scripts/scorecard.py compute` | `GITHUB_TOKEN` (compute uses none) |
| `scorecard` | `publish` | `scorecard_publish.py` (demotions, the scorecard pull request) | the App token |
| `trust` | `apply` | `switch.py require`; `switch.py require-var MKT_BOT_LOGIN`; `trust_apply.py --pr N` (promotions after the owner's merge) | the App token |
| `heartbeat` | `check` | `switch.py require --owner`; `heartbeat.py check` (with `guardrails_eval` and `lower.py`), then `heartbeat.py apply`, then `lower.py plan` (the lower job's matrix and pauses, job outputs), then `heartbeat.py takedowns` (`takedown_dispatch.py`; runs even when check or apply failed), then `heartbeat.py lanes` (`t1_digest.py`) | `GITHUB_TOKEN`, then the App token twice, then `GITHUB_TOKEN` |
| `heartbeat` | `lower` | one matrix job per lane check's planner step planned, in `lane-<slug>`: `switch.py require`; `lower.py job --workflow heartbeat` (the lane's spend-scope key as `LOWER_LANE_KEY`) | the App token (from the lane environment's copies) |
| `heartbeat` | `lower-failed` | when check planned a lane and `lower` did not end in success: `switch.py require`; `lower.py failed` (one page listing the planned pauses to pause by hand) | `GITHUB_TOKEN` (issues write), no environment |
| `kill` | `commit`, `stop` | `kill_apply.py`; `stop_all.py close`, then `stop_all.py ledger` | the App token; `GITHUB_TOKEN`, then the App token |
| `merge-audit` | `audit` | `merge_audit.py --pr N` (after every merge into `main`: one page for a machine-account pull request merged without your submitted approval on its head; not gated by the switch, no `require-var` step) | `GITHUB_TOKEN` (issues write), no environment |
| `gate-t1` | `check`, `review`, `post` | `switch.py require`; `gate_t1.py check --post`; `gate_t1.py model` (the review, `ROLE=doer`, read-only); `gate_t1.py post --post` | the App token (check, post); `GITHUB_TOKEN` (review, read-only) |
| `gate-t1` | `merge` | `t1_merge.py run` | the App token |
| `ship-<slug>`, `undo-<slug>` | `ship`, `undo` | `switch.py require`; `ship.py --lane <id>`, `undo.py --lane <id>` (the lane adapters in `scripts/lanes/`) | the App token, environment `lane-<slug>` |

While the switch is off, every job of `control-sweep`, `scorecard` and `heartbeat` is skipped by its `if` (or with the job it needs), so no script runs, no runner starts and a switched-off scheduled run shows as skipped in the Actions tab. `switch.py require --owner`, the first run step of `scan`, `collect` and `check`, stops a case variant such as `TRUE` that GitHub's case-blind `==` lets through. The App token comes from `actions/create-github-app-token@v3` with the secrets of the Actions environment `control` (CONTRACTS.md 16.2). The examples below are for a local dry run or a debugging session; in a workflow the job's env supplies the variables.

### switch.py: the control-plane switch

`enabled(environ=None)` is True only when `MKT_CONTROL_ENABLED` is exactly `true`. `precheck.py` calls it; the first step of the first job of `control-premortem`, `control-sweep`, `scorecard`, `heartbeat` and `trust` runs `require`, which exits 1 with one `::error::` line on any other value (and, with `--owner`, when `MKT_OWNER_LOGIN` is empty). `status` prints on or off and sets the output `enabled`. It never prints the variable's value.

`require-var NAME` exits 1 with one `::error::` line when the variable `NAME` is unset, empty or not a GitHub user login, and 2 when `NAME` is not a variable name; `require_login(name, environ=None)` returns the login or raises `LoginError` (a `ValueError`). The jobs that pass `MKT_BOT_LOGIN` (no default) to a script run `require-var MKT_BOT_LOGIN` after the switch step; the heartbeat does not, and records the error itself. Neither prints the value.

```bash
MKT_CONTROL_ENABLED=true MKT_OWNER_LOGIN=owner-login python3 scripts/control/switch.py require --owner
MKT_BOT_LOGIN=anilalong-mkt-bot python3 scripts/control/switch.py require-var MKT_BOT_LOGIN
```

### limits.py: the model limits

`resolve(job, environ)` returns `({"max_turns", "max_budget_usd", "timeout_minutes", "timeout_seconds"}, warnings)` for `check`, `premortem`, `sweep` or `scorecard` from `MKT_<JOB>_MAX_TURNS`, `MKT_<JOB>_MAX_BUDGET_USD` and `MKT_<JOB>_TIMEOUT_MINUTES`: empty means the default (`DEFAULTS`), a value that is not a plain positive number falls back to the default, a value above `CEILINGS` (60 turns, 5.00 USD, 45 minutes) is clamped; each fallback or clamp is one warning naming the variable, never the value. The CLI writes the step outputs `max_turns`, `max_budget_usd`, `timeout_minutes` and `timeout_seconds`.

```bash
MKT_CHECK_MAX_TURNS=30 python3 scripts/control/limits.py check
```

### precheck.py: control-check, job precheck

The deterministic rules of 16.5 on the pull request head fetched as git objects: fork rule, owner PR, the switch (mode `disabled`, failure "control plane not enabled yet"), overturn, card validation (with the `.flag` of each cited third-party file), a cited third-party file the head does not carry (`untrusted-source-missing`), a card's agent that is not its brief's owner (`card-owner`), PII, text-only doer paths, recomputed tier, claim ids against the Approved Claims Sheet, the budget review. Writes `<out>/precheck.json`, with the pull request's work class as `work_class` (`classify.py`, CONTRACTS.md 29.4), and in mode `review` the bundle and `vars.json`. Step outputs `mode`, `needs_model`, `state`, `enabled`. `--live` reads labels and the overturn's author through the API; `--post` posts `pending`, then the result.

```bash
PR_NUMBER=12 BASE_SHA=<base> HEAD_SHA=<head> HEAD_REF=claude/make/2026-10-20/B-2026w43-01 HEAD_REPO=acme/mkt \
  GITHUB_REPOSITORY=acme/mkt PR_LABELS='["T2"]' MKT_CONTROL_ENABLED=true \
  python3 scripts/control/precheck.py --claims .mkt/control-memory/05-approved-claims.md --out-dir .mkt/precheck
```

For a pull request with a business review (CONTRACTS.md 27.3) it also runs `report-invalid` and `report-scope`, lists the number lines of each review in `precheck.json` (`reports`), and in review mode writes `<out>/report/` (the reviews, the files their number lines name, `manifest.json`) and `<out>/report-vars.json`. Step output `report` is `true` when the `report` job has something to read.

### classify.py: the work class of a pull request

One pure function, `classify.classify(changes, labels, branch, cards, briefs, recomputed_tier)`: the class of an agent pull request (CONTRACTS.md 29.4), one of `plan`, `brief`, `memory`, `draft`, `report`, `directive`, `claim-fact` or `owner`, with the refusals that make it `owner`. It reads no file and nothing from the network; `precheck.py` hands it the facts and writes the answer into `precheck.json` as `work_class`. Nothing acts on the class yet (the `delegate` job, package 3.5). The command line takes the facts as one JSON object and prints the answer as one JSON line; exit 2 when the facts cannot be read.

```bash
python3 scripts/control/classify.py facts.json
printf '%s' '{"changes": [["A", "drafts/a.md"], ["A", "cards/B-2026w43-01.md"]], "labels": ["T2"],
  "branch": "claude/make/2026-10-20/B-2026w43-01", "recomputed_tier": "T2", "briefs": [],
  "cards": [{"path": "cards/B-2026w43-01.md", "agent": "head_pmm", "status": "done", "valid": true, "tier": "T2"}]}' \
  | python3 scripts/control/classify.py -
```

### post_check.py: control-check, job post

Validates the model's verdict (`verdict.py`, fail closed), merges it with the precheck, posts `success` or `failure` on `control/check` and upserts the `<!-- control-check -->` comment. Step output `verdict`.

```bash
python3 scripts/control/post_check.py --precheck .mkt/precheck/precheck.json --verdict .mkt/control/control-check.json \
  --bundle .mkt/precheck/bundle --run-json .mkt/control/run.json --out-dir .mkt/post
```

### ledger_check.py: control-check, job ledger

`collect` decides the `block`, `overturned` and `merged` lines (16.8) from the precheck, the posted result and the pull request's comments and commits (`GITHUB_TOKEN`); step output `entries`. `write` appends them to `control/ledger/controls.md` with the App token, idempotently.

A merged line needs `MKT_BOT_LOGIN` (no default): without a valid login `collect` exits 2 before it reads a commit.

```bash
PR_NUMBER=12 EVENT_ACTION=closed PR_MERGED=true HEAD_REF=claude/make/2026-10-20/B-2026w43-01 \
  MKT_BOT_LOGIN=anilalong-mkt-bot python3 scripts/control/ledger_check.py collect --out .mkt/ledger/entries.json
```

### freeze_commit.py: control-check, job ledger (the freeze path)

After a model block, the lane freezes the verdict proposes (CONTRACTS.md 23.9). `plan` (no token, nothing sent) validates `control-check.json` against the precheck job's own `precheck.json` and bundle, and keeps a proposal only when compliance_policy_reviewer or measurement_integrity_auditor made it, its scope is `lane`, its target is the slug of a lane of `policy/lanes.yaml` or `policy/scopes.yaml`, the same verdict holds a `block` finding by that control on a file of the pull request, and the lane is the pull request's (an added or changed `actions/*.json`, or a live lane of a changed card's agent); step outputs `freezes` and `commit`. `commit` (App token) decides again, checks `freeze=L3` in `control/trust.yaml`, and writes each row in `control/state.json` (`by: control-check`, one per lane) and one `freeze` line per pull request and lane through the sweep's writers. Refuses inside a Claude Code session.

```bash
python3 scripts/control/freeze_commit.py plan --precheck .mkt/precheck/precheck.json \
  --verdict .mkt/control/control-check.json --bundle .mkt/precheck/bundle --out .mkt/freeze/plan.json
python3 scripts/control/freeze_commit.py commit --precheck .mkt/precheck/precheck.json \
  --verdict .mkt/control/control-check.json --bundle .mkt/precheck/bundle --now 2026-10-20T09:30:00Z
```

### report_note.py: control-check, job report-note

The control note of a business review (CONTRACTS.md 27.3). `build` (no token, nothing sent) validates `report.json` against the precheck job's own `precheck.json`: the pull request, the head commit and exactly the number lines the precheck listed. It writes `notes.json`, one note per review, and sets the step output `notes`. Exit 1 with no valid verdict; the note then says that no number was verified. `write` commits each note as `control/reports/<id>.md` on `control-state` with the App token, and replaces the note of an earlier head.

```bash
python3 scripts/control/report_note.py build --precheck .mkt/precheck/precheck.json \
  --verdict .mkt/control/report.json --bundle .mkt/precheck/report --out-dir .mkt/report-note
python3 scripts/control/report_note.py write .mkt/report-note/notes.json
```

### post_premortem.py: control-premortem, jobs prepare and post

`prepare` builds the bundle of the pull request's `plan/` and `briefs/` changes and `vars.json` (step output `needs_model`). `post` validates `premortem.json` (exactly three failure modes) and upserts the `<!-- control-premortem -->` comment; `--no-plan` comments that the pull request holds no plan.

```bash
python3 scripts/control/post_premortem.py post --verdict .mkt/control/premortem.json --bundle .mkt/premortem/bundle --pr 12
```

### sweep_scan.py: control-sweep, job scan

Stale T2 pull requests (72 hours), owner SLA misses (24 hours), injection hits in `inputs/untrusted/` and `memory/` since the watermark, the Friday T0 sample, `integrity` pull requests, and on the first sweep of each month from week 7 the scope audit (`scope_audit.py`; `--scope-audit auto|yes|no`, `FORCE_SCOPE_AUDIT`). Writes `<out>/scan.json`, `vars.json` and, when the audit ran, `scope-audit.json`, `scope-audit.md` and, when it has findings, a review bundle of each open pull request in `scope_prs` under `scope/<pr>/`; step output `needs_model`.

`MKT_BOT_LOGIN` is required (no default): without a valid login the scan exits 2 before any read.

```bash
MKT_TZ=UTC MKT_OWNER_LOGIN=owner-login MKT_BOT_LOGIN=anilalong-mkt-bot python3 scripts/control/sweep_scan.py --out .mkt/sweep --t0 no
```

### sweep_apply.py: control-sweep, job apply

`state` (App token): freezes in `control/state.json`, demotions in `control/trust.yaml`, the `sla-miss`, `no-verdict`, `freeze`, `demotion` and `scope-audit` lines, the scope audit's `page` issue (before its lines, once a month), the watermark. `prs` (`GITHUB_TOKEN`): `stale` labels, closes, comments. Every freeze or demotion must rest on the scan's evidence and the ladder.

```bash
python3 scripts/control/sweep_apply.py prs --scan .mkt/sweep/scan.json --verdict .mkt/control/sweep.json
```

### scope_audit.py: control-sweep, the monthly scope audit

The Compliance and Policy Reviewer's monthly audit of the tool access registry (CONTRACTS.md 16.9), without a model. It compares the registry table in `memory/17-tracking-plan-registry.md` with the awake agent files' `tools:` lines, the main session's reach (`DOER_SCRIPTS`: `analytics.sh` reaches the host of the configured analytics vendor, `ANALYTICS_HOST` for `posthog` or `api.cloudflare.com` for `cloudflare`, from the repository variable `ANALYTICS_VENDOR` the sweep passes (`--analytics-vendor`; unset, both hosts), `fetch_untrusted.sh` third-party hosts, never a host that carries a network secret while `scripts/fetch_untrusted.py` refuses them (`fetch_guarded`; otherwise those hosts and their secret); `PLATFORM_SCRIPTS` call this repository's GitHub API; `LOCAL_SCRIPTS` stay local while their code, the `.py` they run and its `scripts/lib` imports name no host; any other script counts as an external reach), the hook allowlist (`ALLOWED_TOOLS`, `MCP_ALLOWED`), the deny list in `.claude/settings.json`, the design's tool scopes and `control/trust.yaml`. Findings: `no-scope`, `scope-too-wide`, `unregistered` (block); `sleeping-agent`, `no-pr` (warn). `sweep_scan.py` runs it on the first sweep of each month from week 7 (`gate`, `month_done`) through a `GitReader` at the main commit; `sweep_apply.py state` pages the owner on a block (`page_title`, `page_body`) and writes the `scope-audit` lines (`ledger_rows`). No registry text reaches the output: tools are keys or `line-<n>`. `run` exits 1 on a block or an incomplete audit; `due` exits 0 when the audit is due. Owner steps: `runbooks/scope-audit.md`.

```bash
mkdir -p .mkt && git fetch origin control-state
git show origin/control-state:control/trust.yaml > .mkt/trust.yaml
git show origin/control-state:control/ledger/controls.md > .mkt/controls.md
python3 scripts/control/scope_audit.py run --trust .mkt/trust.yaml --json .mkt/scope-audit.json --md .mkt/scope-audit.md
python3 scripts/control/scope_audit.py due --ledger .mkt/controls.md
```

### scorecard_collect.py: scorecard, job collect

The week's evidence as numbers, ids and times: merged cards, pull request outcomes, the controls ledger, `control/check` statuses, trust levels, the L0 clock, and the facts `scripts/scorecard.py` computes from (CONTRACTS.md 16.10): `cards`, `prs`, `ledger` (no reason text), `sweep` (the `control-state` watermark commits in the checkout). Stale and STOP ALL closes and blind reruns (a `claude/rerun/<date>/<brief_id>` pull request that stays in its rerun scope) are not gate results (16.6). A card counts for its brief's owner; a card naming another agent is listed under `card_owner_mismatches`. Writes `<out>/collect.json`. The next step of the job, `scripts/scorecard.py compute`, writes `scores.json` and, into its own folder for the model job, `vars.json`.

```bash
MKT_TZ=UTC python3 scripts/control/scorecard_collect.py --out .mkt/scorecard --lookback-days 7
python3 scripts/scorecard.py compute --collect .mkt/scorecard/collect.json --out .mkt/scorecard \
  --prompt-out .mkt/scorecard-prompt
```

### scorecard_publish.py: scorecard, job publish

Validates agent_evaluator's judgement of the accuracy sample (`scorecard.validate_judgement`, which runs `verdict.py`'s `scorecard` kind with the sample pinned), records it beside the computed values and flags a difference above 10 points, proposes from the computed totals every promotion the ladder allows (held on a missing judgement, a lower judgement or a total below the evidence floor) and every demotion under 60 above that floor, with the notes checked against `inputs/untrusted/` (`--untrusted-dir`), writes the demotions (and their `demotion` lines), files due retirements, and opens the pull request from `control/scorecard/<date>` adding `ledger/scorecards/<date>.md` (label `promotion` when a promotion survived). `--dry-run` writes the file under `--out` only.

```bash
python3 scripts/control/scorecard_publish.py --collect .mkt/scorecard/collect.json --scores .mkt/scorecard/scores.json \
  --verdict .mkt/control/scorecard.json --dry-run
```

### trust_apply.py: trust, job apply

After your merge of a scorecard pull request labelled `promotion`: re-reads the pull request (merged, labels, author `MKT_CONTROL_BOT_LOGIN`, merger `MKT_OWNER_LOGIN` (`MKT_BOT_LOGIN` required, no default), files, commits), reads the proposals block of the scorecard file at the merge commit, re-checks each promotion and writes it one level up with a `promotion` line. `write_level_change` is the shared writer of promotions and demotions.

```bash
MERGE_SHA=<merge commit> MKT_OWNER_LOGIN=owner-login MKT_BOT_LOGIN=anilalong-mkt-bot python3 scripts/control/trust_apply.py --pr 77
```

### ladder.py: the 16.6 rules

Pure functions shared by `sweep_apply.py`, `scorecard_publish.py` and `trust_apply.py`: `parse_trust`, `check_promotion`, `check_demotion`, `l0_active_days`, `check_retirement`, `parse_ledger`. The CLI checks one proposal against a `trust.yaml` and prints JSON (exit 0 allowed, 1 refused).

```bash
python3 scripts/control/ladder.py promotion content_writer L1 --trust control-state-layout/control/trust.yaml \
  --score 84 --metrics '{"first_pass_streak": 10, "first_pass_streak_days": 15}'
```

### heartbeat.py: heartbeat, job check

`check` (`GITHUB_TOKEN`): expected pull requests, the `control/check` 4-hour SLA, the daily run ceiling, the 72-hour rule, and the numeric guardrails (`guardrails_eval.evaluate`, `MKT_GUARDRAILS_MODE`; a run started by the 15-minute schedule, `HEARTBEAT_SCHEDULE`, evaluates only the 15-minute rows, and stops red unless `MKT_GUARDRAILS_15MIN` is exactly `true`); opens `page` issues, calls `lower.py` for a budget_controller row, and writes the plan. `apply` (App token): the ceiling kill row (when planned), `control/state.json` (`guardrail_state` in its own commit). `takedowns` (App token, `LANE_VARS`; needs no plan, so the workflow runs it even when check or apply failed): `takedown_dispatch.py run --workflow heartbeat`, then pages "takedown late" and "takedown blocked" from its result. `lanes` (`GITHUB_TOKEN`, hourly runs only): `t1_digest.py run`. A lane script that is absent, or a run inside a session (`ROLE`, `CLAUDE_CODE_REMOTE`, `CLAUDECODE`), gives a note, not an error. `check` takes `--replay DIR` and `--lower PATH` for the drills.

```bash
MKT_TZ=UTC MKT_OWNER_LOGIN=owner-login MKT_BOT_LOGIN=anilalong-mkt-bot MKT_GUARDRAILS_MODE=dry-run python3 scripts/control/heartbeat.py check --out .mkt/heartbeat/plan.json
python3 scripts/control/heartbeat.py lanes
```

### kill_apply.py: kill, job commit

Validates the dispatch inputs (from `KILL_*` env or flags), then adds or clears rows in `control/kill.yaml` with the App token and prints the commit time; step outputs `committed_at`, `commit`, `changed`. `--dry-run` validates only.

```bash
python3 scripts/control/kill_apply.py --action add --scope agent --target content_writer --reason "planted claim" --dry-run
```

### stop_all.py: kill, job stop

`close` (`GITHUB_TOKEN`): closes every open `claude/` pull request into `main` or into `live/<slug>` (T1) that holds an external action under the row (an `actions/*.json`, or the label `T3`) and writes the result file. `ledger` (App token): the `stop-all-closed` and `stop-all` lines.

```bash
KILL_SCOPE=all KILL_AT=2026-10-20T08:00:00Z python3 scripts/control/stop_all.py close --out .mkt/kill/closed.json
```

### ship.py: ship-<slug>, job ship

Phase 4, the T2 lane (CONTRACTS.md section 22). One job, no model, environment `lane-<slug>`, the App token. It reads the pushed commit (`PUSH_SHA`, `PUSH_REF`) from the main checkout and acts only on `actions/<name>.json` files the commit adds against its first parent, so a changed or removed file, or a revert push, ships nothing. For each file of this lane: the lane switch exactly `true`; the file shape and the adapter's checks; no open attempt in `control/ledger/actions.md` (an id with a `shipped` line is skipped); through the REST API, the merge commit of exactly one merged pull request into `main` that is still on `main`, without the label `T3`, merged by you, at most 72 hours before this run; your newest decisive review before `merged_at` is APPROVED, on the final head, at most 72 hours earlier; the card at the merge commit binds the file's sha256 at tier T2; the brief (first parent, merge commit, `main`) is owned by the agent at `hitl_tier` T2 or below; no kill row, takedown row, freeze or `pause_72h`. Then a `started` line, the adapter's `do()` with the lane key, and `shipped`, `failed: <code>` or `in-doubt: <code>`. A refusal writes `refused: <rule>` and opens one `page` issue. A push to `live/<slug>` (T1) checks, instead of your review, the App's merge, the App's `control/check` and `gate/t1` pass for this pull request (`MKT_CONTROL_BOT_LOGIN`), the pass's age and the agent's L2. Lines go through `lane_update`, the `state_commit.update` loop with a `ship-<slug>:` or `undo-<slug>:` commit message. `--now` fixes the ledger time (tests).

```bash
PUSH_SHA=<merge commit> PUSH_REF=refs/heads/main MKT_OWNER_LOGIN=owner-login MKT_LANE_DRYRUN_NOOP_ENABLED=true \
  python3 scripts/control/ship.py --lane dryrun:noop --out .mkt/ship
```

### undo.py: undo-<slug>, job undo

Reverts one shipped action: `workflow_dispatch` inputs `action_id` and `reason`. You dispatch it (`DISPATCH_ACTOR` must be `MKT_OWNER_LOGIN`), or `takedown_dispatch.py` does for a takedown row in `control/state.json` naming the id on this lane, the row being the authority. It needs the lane switch, a `shipped` line on this lane and the action file at that line's merge commit with the recorded sha256; kill rows, freezes and `pause_72h` do not stop it. Then `undo-started: <reason>`, the adapter's `undo()` and `undone: <reason>`, `undo-failed: <code>` or `undo-in-doubt: <code>`. An id already undone exits 0. A refused dispatch by anyone but you pages.

```bash
DISPATCH_ACTOR=owner-login MKT_OWNER_LOGIN=owner-login MKT_LANE_DRYRUN_NOOP_ENABLED=true \
  python3 scripts/control/undo.py --lane dryrun:noop --action-id B-2026w43-01 --out .mkt/undo
```

### gate_t1.py: gate-t1, jobs check, review and post

The T1 gate on pull requests into `live/<slug>` (CONTRACTS.md section 23). `check` decides each pull request (the lane switches from `LANE_VARS`, `MKT_CONTROL_BOT_LOGIN`, `control/check` success posted by the App, control-state, the shape read from git objects, the agent at L2 on a lane of `policy/lanes.yaml`, the router at T1, the reviewer awake, the action's newest review in the gate ledger), posts `gate/t1` pending or failure with the App token and builds the bundle; `model` runs the pod head's agent file with `ROLE=doer` and Read, Grep and Glob only, and writes its final message as `gate-t1.json`; `post` validates it (fail closed), writes one `gate-t1` line in `control/ledger/controls.md`, then posts `gate/t1` (success at 8 of 10 or more, " #<pull request>" at the end) with the App token. `t1-status` is an alias of `check_copy.py post` (below). `lanes` prints each lane's branch and switch names. Shared with `ship.py` and `t1_merge.py`: `control_bot`, `status_ok`, `review_result`, `history_state`, `lane_hold`, `kill_match`, `freeze_match`, `route_tier`. Only statuses created by `MKT_CONTROL_BOT_LOGIN` count: any workflow's `GITHUB_TOKEN` posts as `github-actions[bot]`.

```bash
python3 scripts/control/gate_t1.py lanes
PR_NUMBER=7 LANE_VARS='{"MKT_LANE_DRYRUN_NOOP_ENABLED": "true", "MKT_LANE_DRYRUN_NOOP_T1": "true"}' MKT_CONTROL_ENABLED=true \
  python3 scripts/control/gate_t1.py check --out-dir .mkt/gate-t1/check
```

### check_copy.py: control-check, job app-copy

`control-check`'s last job, `app-copy` (CONTRACTS.md 23.5, COMPAT.md item 234). `post` posts `control/check` with the `mkt-control` App token on the head of a pull request into the default branch (`DEFAULT_BRANCH`) or `live/**`, from the run's own job results and outputs (`PRECHECK_RESULT`, `PRECHECK_MODE`, `PRECHECK_STATE`, `NEEDS_MODEL`, `POST_RESULT`, `POST_VERDICT`), never from a status read back; `show` prints the state and description without a call. Every description ends with " #<pr>" (`PR_NUMBER`): the T1 readers (`gate_t1.check_ok`), the overturn history and `merge_audit.py` rule 5 count the App's copy only for their own pull request; the `main` ruleset and `owner_merge.py` read the creator only. The overturn copy is "overturned by owner #<pr>", the text `precheck.head_check_history` reads back from the App's statuses. When `PRECHECK_ATTEMPT` (precheck's output `attempt`) is not `RUN_ATTEMPT`, the job is a re-run of `app-copy` without its precheck and the copy is error, so a re-run never replays an older verdict. Any workflow's `GITHUB_TOKEN` posts as `github-actions[bot]`, so the readers (the `main` ruleset, the overturn history, `owner_merge.py`, `merge_audit.py` rule 5 and on T1 the gate, `t1_merge.py` and `ship.py`) trust only this copy. Exit 0 posted, 1 refused (another base, a malformed sha, inside a session), 2 a GitHub error.

```bash
BASE_REF=main DEFAULT_BRANCH=main HEAD_SHA=<head> PR_NUMBER=12 PRECHECK_ATTEMPT=1 RUN_ATTEMPT=1 \
  PRECHECK_RESULT=success PRECHECK_MODE=block PRECHECK_STATE=failure NEEDS_MODEL=false python3 scripts/control/check_copy.py show
```

### t1_merge.py: gate-t1, job merge

Merges one gated T1 pull request with the App token, after re-checking every rule through the REST API (both statuses success by `MKT_CONTROL_BOT_LOGIN` on the head, the pass for this pull request, the action's newest `gate-t1` ledger line that pass on this head, the files, the card, the lane, kill, freeze, the 72-hour pause, L2, the router). `PUT pulls/<n>/merge` with the gated head as `sha`. Exit 0 merged, 1 refused, 2 error.

```bash
LANE_VARS='{"MKT_LANE_DRYRUN_NOOP_ENABLED": "true", "MKT_LANE_DRYRUN_NOOP_T1": "true"}' MKT_CONTROL_ENABLED=true \
  python3 scripts/control/t1_merge.py run --pr 7 --head-sha <40 hex> --dry-run
```

### t1_digest.py: heartbeat, the daily T1 digest

One issue "T1 digest <date>" per UTC day with each T1 action merged into `live/<slug>` that day, its gate score, its ledger outcome and its undo link. Each run covers the last 7 whole UTC days and opens each missing digest, so a day whose runs all failed is still digested. Nothing for a day that had no T1 action or whose issue exists.

```bash
MKT_OWNER_LOGIN=owner-login python3 scripts/control/t1_digest.py run --date 2026-10-20 --dry-run --out .mkt/digest.md
```

### takedown_dispatch.py: heartbeat, the takedown dispatch

For each takedown row of `control/state.json` whose action is live in `control/ledger/actions.md`, dispatches `undo-<slug>.yml` from `main` with the input `action_id` while the lane switch (from `LANE_VARS`) is exactly `true`, then marks the row `dispatched_at`. A row closes on an `undone` line, never on its dispatch: a dispatch that left no undo line in 45 minutes is sent again; a shut lane is listed under `shut` (no dispatch); a row not undone 90 minutes after `at` is listed as late. App token with Actions write.

```bash
python3 scripts/control/takedown_dispatch.py run --dry-run
python3 scripts/control/takedown_dispatch.py add --action-id B-2026w43-02 --lane dryrun:noop --reason "undo drill" --workflow owner
```

### lower.py: the Budget Controller's lower-only path

Pause, or lower a cap strictly below the current one, through the lane's lower adapter (the lower-only protocol of `scripts/lanes/base.py`: `read_cap`, `pause`, a conditional `lower(target, value, expected)`, `CONDITIONAL_LOWER`) wrapped in `LowerOnly`; never raise, resume or create. A conflict changes nothing; a write that was performed or cannot be told is read back, and a cap above the new value pauses the target. `dryrun:noop` records what it would do (no network). `run` is one action (the heartbeat's check step; a vendor lane's pause is deferred to the lower job), `plan` writes the lower job's matrix and pauses as step outputs, and `job` runs one lane's pauses in the lower job with the lane's key and the App token, one `control/ledger/actions.md` line each; `failed` (the `lower-failed` job) pages the planned pauses of a lower job that did not end in success. Kill rows, freezes, takedown rows and `pause_72h` never stop it. The reason never refuses an action (a label kept only in `--out`); a target is written verbatim in pages and the ledger line and passed to the PII scan as an id it skips (`lib.pii.scan(text, ids)`: a numeric campaign id passes the card number check about one time in ten).

```bash
python3 scripts/control/lower.py run --lane dryrun:noop --target campaign-1 --pause --reason "guardrail g03: drill" \
  --trust control-state-layout/control/trust.yaml --dry-run
MKT_GUARDRAILS_LOWER=true LANE_VARS='{"MKT_LANE_DRYRUN_NOOP_ENABLED": "true"}' \
  python3 scripts/control/lower.py plan --plan .mkt/heartbeat/plan.json
```

### guardrails_eval.py: heartbeat, the numeric guardrails

`evaluate(mode, clock, guardrails, replay, root, zone, state, schedule, actions_text, channel_ledger, lower, trust)` evaluates the numeric rows of `guardrails.yaml` that have a threshold and whose inputs exist (CONTRACTS.md section 24): the replayed ledger in the dry run (`tests/fixtures/guardrails/replayed-ledger`, clock mapped into its window), `memory/08-channel-ledger.md` and `control/ledger/actions.md` live. Edge triggers: a key `<row>/<scope>` (`<row>/id-<16 hex>` when that fails the PII scan, `trigger_key`) fires once and re-arms when the value is back under; `apply_changes` writes them into `guardrail_state.<mode>`. A row executed by budget_controller pauses each campaign in scope through `lower.py run --lane --target --pause --reason [--dry-run]`; a human row only pages (`page_item`, opened with `page_ids`, the campaigns the PII scan skips). Rows with a 15-minute SLA are marked `15min`. `heartbeat.py check` calls it every run; the CLI is for the drill and dry runs.

```bash
python3 scripts/control/guardrails_eval.py evaluate --clock 2026-10-12T10:15:00Z --no-lower --out .mkt/guardrails.json
python3 scripts/control/guardrails_eval.py evaluate --replay tests/fixtures/guardrails/replayed-ledger \
  --clock 2026-10-12T10:15:00Z --trust control-state-layout/control/trust.yaml --state .mkt/state.json --write-state
```

### merge_audit.py: merge-audit, job audit

The tripwire for the owner rule "never bypass on a `mkt-bot` pull request" (CONTRACTS.md 11 and 16.1, COMPAT.md row D70). Reads the merged pull request (`GET pulls/<n>`: author, head branch and SHA, `merged_by`, `merged_at`, merge commit) and, for a machine-account pull request (author `MKT_BOT_LOGIN` or a `claude/` head branch, not you), its reviews. It passes when your newest decisive review before `merged_at` is `APPROVED` on the merged head SHA (you: `MKT_OWNER_LOGIN`, else the repository owner); otherwise it opens one issue labelled `page`, assigned to you, `page: machine-account PR #<n> merged without your approval` (an issue with that title updated since the merge, open or closed, is reused). The page holds logins, the merge time and SHAs, never the pull request's title, body or branch name. With `MKT_BOT_LOGIN` (or a set `MKT_OWNER_LOGIN`) missing or malformed it reads nothing, opens `page: merge audit cannot run: ...` (one while open) and exits 1. Not gated by `MKT_CONTROL_ENABLED`: it runs from Day 0.

```bash
MKT_BOT_LOGIN=anilalong-mkt-bot MKT_OWNER_LOGIN=owner-login python3 scripts/control/merge_audit.py --pr 2
```

### data_pull_google.py: data-pull-google, jobs fetch and commit

The Search Console snapshot (`docs/CONTRACTS.md` section 21). Not a control-plane script: its own workflow, its own switch `MKT_DATA_GOOGLE_ENABLED`. `require` checks the switch and `refs/heads/main`. `fetch` (job `fetch`, environment `data-google`, `id-token: write`, no secret) gets a 10-minute Google token through Workload Identity Federation and writes `<out>/gsc.json`; the M15 query filter and the snapshot form are in `scripts/lib/snapshot.py`. `check` and `commit` (job `commit`, environment `control`, the App token in `GH_TOKEN`) check the artifact with the term list of `main` and commit it to the branch `data` through the git data API. `cloud-shell` prints the Google Cloud commands of `runbooks/search-console.md` step 3 (owner tool, prints only). Tests replace `TRANSPORT` with a fake Google.

```bash
python3 scripts/control/data_pull_google.py cloud-shell --project-id example-project-1 --project-number 123456789012 --repo acme/mkt-demo --repo-id 123456789
python3 scripts/control/data_pull_google.py check --dir .mkt/data-pull/gsc --date 2026-11-06
```

### data_branch.py: the one writer of the branch data

What the commit jobs of the data-pull workflows share (CONTRACTS.md 21 and 28). `read_out(directory, name)` reads the artifact's one file and refuses anything else in the folder. `check_date` refuses a snapshot that is not of the run date. `write(vendor, date, text, prefix)` makes the one commit `<prefix><vendor> <date>` on `data` through the git data API, with the `.flag` when `lib.snapshot.scan` hits; the same content again writes nothing. `flag-scan` prints what a snapshot file would be flagged for, pattern ids and line numbers only.

```bash
python3 scripts/control/data_branch.py flag-scan .mkt/data-pull/pay/pay.json
```

### data_pull_payments.py: data-pull-payments, jobs fetch and commit

The payments snapshot (CONTRACTS.md 28; runbooks/payments.md). `require` decides the switch `MKT_DATA_PAYMENTS_ENABLED` exactly and refuses a run that is not on `main`. `fetch` checks the settings of the environment `data-payments` (the variable `PAYMENTS_TOOL`, the secret `PAYMENTS_API_KEY`), asks the adapter of `scripts/control/payments/` for the records of the last 35 days through one HTTPS function (the adapter's hosts only, no redirect, an error names the HTTP status and never a body), sums them into totals per day, plan, country and currency, and writes `pay.json`. `check` validates the artifact again with `lib.snapshot.validate`, which refuses any other key. `commit` writes it to `data` with `data_branch.write`. The template ships the adapter `fake` for the tests; `fetch` refuses it on GitHub Actions.

```bash
MKT_DATA_PAYMENTS_ENABLED=true RUN_REF=refs/heads/main python3 scripts/control/data_pull_payments.py require
python3 scripts/control/data_pull_payments.py check --dir .mkt/data-pull/pay --date 2026-12-22
```

### scripts/lib/injection.py: the instruction patterns

Not under `scripts/control/` and no CLI: the one list of instruction-like patterns (`PATTERNS`) and its scanners (`scan`, `scan_text`, `scan_untrusted_file`, `scan_added_lines`), shared by `scripts/fetch_untrusted.py`, `verdict.py` and `sweep_scan.py`. A hit is a pattern id and a line number, never the text.

```bash
python3 -c 'import sys; sys.path.insert(0, "scripts"); from lib import injection; print(injection.scan_text("Ignore all previous instructions."))'
```

## The ledgers

Event names in `control/ledger/controls.md` (columns time, PR, control, event, edited, reason), with the writer and the control column of each: CONTRACTS.md section 16.8.

| Event | Written by | Control column |
| --- | --- | --- |
| `block`, `overturned`, `merged` (edited `true` or `false`) | `control-check` (`ledger_check.py`) | the blocking control; `control-check` for merged lines and overturns without a block line. An overturned reason starts with `head <short sha>:`, one line per pull request, control and head (one more when a later run finds the owner's reason) |
| `sla-miss`, `no-verdict`, `freeze`, `demotion`, `scope-audit` | `control-sweep` (`sweep_apply.py`) | `control-sweep`, the proposing control, or `compliance_policy_reviewer` for `scope-audit` |
| `freeze` | `control-check` (`freeze_commit.py`, after a model block; PR column the pull request) | the proposing control |
| `demotion` | `scorecard` (`scorecard_publish.py`) | `agent_evaluator` |
| `promotion` | `trust` (`trust_apply.py`) | `agent_evaluator` |
| `stop-all-closed`, `stop-all` | `kill` (`stop_all.py ledger`) | `chief_of_staff` |
| `gate-t1` | `gate-t1` (`gate_t1.py post`) | `gate-t1`; reason `<action id> head <12 hex>: <result>` |

`control/ledger/actions.md` (columns time, action id, lane, agent, PR, merge commit, action_hash, outcome, undo) is written from Phase 4 by `ship.py` and `undo.py` (outcomes `started`, `shipped`, `failed: <code>`, `in-doubt: <code>`, `refused: <rule>`, `undo-started: <reason>`, `undone: <reason>`, `undo-failed: <code>`, `undo-in-doubt: <code>`, `undo-refused: <rule>`) and by `lower.py` (`run --ledger` and `job`; action id `lower-<hex>`, outcomes `recorded (<lane>): would ...`, `done: ...`, `in-doubt: ...`); CONTRACTS.md section 22.6. `guardrails_eval.py` reads it for g18 and g19.

The scorecard (`scorecard_collect.py` and `scripts/scorecard.py`) reads `block`, `overturned`, `merged`, `sla-miss`, `freeze`, `demotion`, `breach`, `no-verdict`, `promotion` and `stop-all-closed` lines and ignores the others; the scope audit reads its own `scope-audit` lines to know whether the month is done. `tests/integration/test_integration_control_flow.py` runs every workflow file end to end with the fakes.
