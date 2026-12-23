# Claude Code facts this template depends on

Checked against code.claude.com docs on 2026-10-18 (local Claude Code 2.1.296). The subagent, tool and environment-variable facts marked 2026-11-12 were re-checked for Claude Code 2.1.322, the cloud build of that day. Pages: hooks, settings, permissions, permission-modes, sub-agents, skills, memory, env-vars, cli-reference, headless, claude-code-on-the-web, cloud-environments, routines, github-actions. Items marked "test on Day 0" are not documented and go into `COMPAT.md`.

## Hooks

- Events used: `PreToolUse`, `PostToolUse`, `PostToolUseFailure`, `Stop`, `ConfigChange`. All exist. `PostToolUse` runs only when a tool call succeeds; `PostToolUseFailure` runs when a call started and then failed (an `Edit` whose `old_string` is missing, a Bash command that exits non-zero). Its input carries `tool_name` and `tool_input` like `PostToolUse`. Both are hooked, so every call that ran leaves one audit line (`allow` or `fail`), and every denied call a `deny` line from `PreToolUse`. Taken from the hooks page as cited in the 2026-10-18 review; not run here, because the build rules allow no `claude` call.
- Common stdin fields: `session_id`, `transcript_path`, `cwd`, `hook_event_name`, `permission_mode` (not on every event).
- `agent_type` is present when the hook fires inside a subagent or the session runs with `--agent`; the subagent's type wins. `agent_id` exists; its presence rule is not documented.
- `PreToolUse` input: `tool_name`, `tool_input`, `tool_use_id`. Deny with exit 0 and stdout:
  `{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"..."}}`.
  Exit 2 with the reason on stderr also blocks, and overrides a JSON allow. Among hooks: deny > defer > ask > allow. A settings deny always holds; a hook allow never overrides it.
- `PreToolUse` runs before every tool call whether or not it needs permission. Hooks run in `-p`. Whether a hook deny holds in `bypassPermissions` is not documented (test on Day 0; the routines have no permission mode anyway).
- `PostToolUse` input adds `tool_response` and optional `duration_ms`. Exit 2 does not block (the tool already ran).
- `Stop` input: `stop_hook_active` (true when already continuing because of a stop hook), `last_assistant_message`. Block with `{"decision":"block","reason":"..."}` or exit 2. Claude Code itself ends the turn after 8 consecutive continuations; our own cap is 2 per session.
- `ConfigChange` fires when a settings file or a skill file changes during a session. Matchers: `user_settings`, `project_settings`, `local_settings`, `policy_settings`, `skills`. Input adds `source` (the matcher value) and optional `file_path`. Block with exit 2 or `{"decision":"block"}`. `policy_settings` cannot be blocked. A blocked change is not applied to the running session. It does not cover hook scripts that are not settings files, so `.claude/hooks/**` is also protected by `Edit` deny rules, the `PreToolUse` write rule and the `protected-paths` check.
- The subagent tool is `Agent` (renamed from `Task` in 2.1.63; `Task` still works as an alias). The agent type is `tool_input.subagent_type`.
- 2026-11-12: a subagent's hook events carry the main session's `session_id`, with `agent_type` set (the audit ledger of a cloud Make run on 2.1.322: the subagent's lines sit in the main session's file). The subagent's `SubagentHandback` call fires `PostToolUse` like any tool.
- 2026-11-12, hooks page: the `PostToolUse` `tool_response` of `Agent` has `status` `"completed"` for a foreground subagent (with the result, `agentId` and usage) and `"async_launched"` for a background one (`agentId`, `description`, `prompt`, `outputFile`, `resolvedModel`; no usage). A foreground task that Claude Code moves to the background mid-run also returns at that point. Not yet seen in a run of ours: the audit ledger does not log `tool_response`. The `Stop` input has `background_tasks` (one entry per in-flight task: `id`, `type` such as `subagent` or `shell`, `status`, `description`, `agent_type` for a subagent) and `session_crons`, "present when the task registry is reachable"; the docs give no version. The `Stop` hook reads `background_tasks` first and the tracked launches only when it is missing (CONTRACTS.md section 9). `SubagentStop` input has `agent_id`, `agent_type`, `agent_transcript_path` and `last_assistant_message`; the template does not use that event.
- Settings shape: `{"hooks":{"PreToolUse":[{"matcher":"*","hooks":[{"type":"command","command":"${CLAUDE_PROJECT_DIR}/.claude/hooks/hooks.sh PreToolUse","timeout":30}]}]}}`. `timeout` is seconds. `CLAUDE_PROJECT_DIR` is exported to hooks and is the project root.
- Exit codes other than 0 and 2 are non-blocking errors. So when `hooks.sh` is missing from the working tree, `bash .../hooks.sh` exits 127 and the call would run. The `PreToolUse` and `ConfigChange` commands of this template end with ` || exit 2` (review of template PR #1, finding M2): `hooks.sh` exits only 0 or 2 for those events, so the suffix changes no result of a hook that ran, and a missing `hooks.sh` blocks. A shell runs the command (the `${CLAUDE_PROJECT_DIR}` expansion already needs one); tested with `/bin/sh -c`, not in a live session. It does not help when Claude Code reloads settings that are gone: then no hook is configured at all. The hooks' `git-behind-main` rule is the main defence.
- Settings-file hooks also apply inside subagents.
- `PreToolUse` runs for every tool, built-in or MCP, so a hook allowlist covers tools the settings never name. A tool the hook does not know is denied (`tool-not-allowed`, CONTRACTS.md section 9).

## Tool inventory

The tools a doer or control session may meet, and what the template does with each. Checked against the 2.1.296 tool list and the 2026-10-18 review, and for 2.1.322 on 2026-11-12 (`Agent`, `SubagentHandback`, `ReadNotifications`); a later version may add tools, and the hook denies any tool not on its allowlist until a PR adds it.

| Tool | What it can do | Template |
| --- | --- | --- |
| `Read`, `Glob`, `Grep` | Read and search files | Allowed. This build may ship no `Glob` or `Grep` in the main session's tool set (the review found none); the skills list files with `git ls-files` and search with `git grep` through Bash, then use `Read`. Doer agent files keep `Grep, Glob` in `tools:`, which is harmless when they are absent. |
| `Write`, `Edit`, `MultiEdit` | Write files | Allowed; the `PreToolUse` write rule and the `Edit(...)` deny rules limit the paths |
| `NotebookEdit` | Edit notebooks | Denied by the hook allowlist (no flow uses it) |
| `Bash` | Run shell commands | Allowed; the Bash allowlist decides each command (section 10) |
| `PowerShell` | Run shell commands | Denied (`shell-tool`) |
| `Monitor` | Run a shell command "in the same shell environment as Bash", or open a WebSocket | Denied by the hook allowlist and a bare settings deny |
| `Agent` (alias `Task`) | Start a subagent. A subagent of the main conversation starts in the background by default (tools-reference and sub-agents pages); the docs give no version. Changelog 2.1.302 made the desktop app and VS Code do the same as the terminal. On 2.1.322 in a cloud routine a call without `run_in_background` answered "Async agent launched successfully ... The agent is working in the background. You will be notified automatically when it completes." The answer then arrives in a later turn as a task notification. | Allowed; the Agent rule decides, and denies `run_in_background` (rule `agent-background`). `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1` makes Claude wait for subagents (below). The skills and the `Stop` hook also handle a background launch (COMPAT.md item 233). |
| `Skill` | Load a skill | Allowed |
| `TodoWrite`, `ToolSearch`, `TaskCreate`, `TaskGet`, `TaskList`, `TaskUpdate`, `AskUserQuestion` | Session bookkeeping, deferred-tool lookup, questions to you | Allowed |
| `SubagentHandback` | A subagent hands its final report back through it (Day 0 hook spike, 2026-10-19). Documented in the tools reference: given in auto mode to subagents that the Agent tool runs locally, other than forks, in the terminal, IDE extensions, cloud sessions and the Agent SDK; needs 2.1.271 or later. A parent never calls it. | Allowed by the hook allowlist. Its `PostToolUse` inside a subagent ends one pending background launch for the `Stop` hook. |
| `ReadNotifications` | Seen on 2.1.322 in a cloud routine (2026-11-12): the main session called it to wait for a background subagent. Not in the tools reference or the sub-agents page. | Denied by the hook allowlist (`tool-not-allowed`). A session waits for a hand-back by ending its turn. |
| `WebFetch`, `WebSearch` | Read the web | Bare settings deny (removed from the session) and the hook allowlist |
| `RemoteTrigger`, `SendMessage`, `Artifact`, `PushNotification`, `CronCreate` | Start runs, message other sessions or people, publish pages, schedule jobs | Bare settings deny and the hook allowlist |
| `mcp__<server>__<tool>` | Any connector or MCP server | Denied by the hook (`MCP_ALLOWED` is empty in release 1) and by the settings glob `mcp__*` (decision M11); 22 payment, store, contract, CRM and ads servers also have settings denies by name. Day 0 removes every routine connector. |

## Permissions

- Rule order: deny, then ask, then allow; first match wins. A deny holds in every permission mode.
- Bash prefix rules: `Bash(gh pr *)` (canonical) or `Bash(gh pr:*)`. Keep the space before `*`.
- Path rules: only `Edit(...)` and `Read(...)` are consulted. `Write(...)` path rules are accepted and ignored. `Edit` rules cover every file-editing tool. Gitignore syntax: `Edit(/.claude/**)` anchors at the project root; without a leading slash a pattern matches at any depth.
- MCP: `mcp__stripe` or `mcp__stripe__*` covers every tool of that server. A deny rule takes a glob in the tool-name position, so `mcp__*` removes every MCP tool, whatever the server's name form: `mcp__<server>__<tool>` for a server you configure, `mcp__claude_ai_<server>__<tool>` for a claude.ai connector in a terminal session, `mcp__<uuid>__<tool>` in the desktop app; the form in a cloud task is not documented (plan of 2026-11-06, permissions page; not run here). A rule with parentheses after an `mcp__` name is skipped.
- `disableClaudeAiConnectors: true` (a project setting) stops Claude Code from loading your claude.ai connectors in a terminal session of that repository; the desktop app's local sessions are not covered (the plan's reading of the mcp page; not tested). Connectors stay available to cloud routines (mcp page; the 2.1.296 binary prints the same: "Connectors the user has connected on claude.ai remain available to cloud routines"). Both packs set it (decision M11).
- A bare `WebFetch` or `WebSearch` deny removes the tool from the session. `WebFetch(domain:example.com)` denies one domain.
- `defaultMode` values: `default`, `acceptEdits`, `plan`, `auto`, `dontAsk`, `bypassPermissions`. Cloud sessions ignore `dontAsk` and `bypassPermissions` from settings files.
- Project `permissions.allow` rules apply only after the folder is trusted; `deny` and `ask` apply immediately.

## Subagents

- `.claude/agents/<name>.md` frontmatter: `name`, `description` (both required), `tools`, `disallowedTools`, `model` (`sonnet`, `opus`, `haiku`, `inherit` or a model id), `permissionMode`, `maxTurns`, `skills`, `mcpServers`, `hooks`, `memory`, `omitClaudeMd`, `effort` and others. Unknown fields are ignored silently.
- Non-fork subagents receive the `CLAUDE.md` hierarchy.
- Nesting is allowed by default (3 levels). `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1` disables it.

## Skills

- `.claude/skills/<name>/SKILL.md`. Frontmatter: `name`, `description`, `when_to_use`, `argument-hint`, `arguments`, `disable-model-invocation`, `user-invocable`, `allowed-tools`, `disallowed-tools`, `model`, `effort`, `context`, `agent`, `hooks` and others.
- `/make sense` runs skill `make` with `$ARGUMENTS` = `sense`. `$0`, `$1` index the words. Without a placeholder the arguments are appended as `ARGUMENTS: <value>`.
- `allowed-tools` pre-approves; it does not restrict. `disallowed-tools` removes tools.

## CLAUDE.md

- `@memory/INDEX.md` imports, resolved relative to the importing file, up to 4 hops. Not parsed inside code spans or fenced blocks.
- A `CLAUDE.md` in a subfolder loads when the session reads files in that folder (documented; not tested here). So `CLAUDE.md`, `CLAUDE.local.md`, `.claude/`, an entry named `.claude` and `.mcp.json` are owner-only in every folder (CONTRACTS.md section 3, review 2 finding R2-M2).

## Environment variables

- `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` disables auto memory.
- `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1` disables subagent nesting.
- `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1` (2026-11-12, env-vars and sub-agents pages) removes the `run_in_background` parameter from Bash, PowerShell and the subagent tool, turns off Ctrl+B and background runs of forked skills, and stops the automatic move of subagents, long MCP calls and timed-out shell commands to the background: Claude waits for subagents to finish. MCP tasks and `Monitor` still run in the background. The docs give no version for it. Third-party issue reports say it was ignored for several subagents at once and for fork subagents; not confirmed. Unverified in a routine (COMPAT.md item 233).
- Settings in cloud sessions (2026-11-12, settings page): a single-repository session reads the committed `.claude/settings.json`; a multi-repository session reads only `enabledPlugins` and `extraKnownMarketplaces` from it; a cloud thread in a project applies none of its permission rules, hooks or `env`. The docs set a variable for a cloud session on the cloud environment. So every variable of the `env` block is also set on the doer cloud environment (runbooks/day0.md, step 4).
- `CLAUDE_CODE_REMOTE=true` is set automatically in cloud sessions.

## Cloud sessions and routines

- Network access: None, Trusted (default allowlist), Full, Custom (your own allowlist, optionally plus the defaults).
- Network secrets: set in the environment's "Network secrets" section; the proxy attaches the secret to requests whose host matches. The key is never in the VM. `scripts/analytics.sh` therefore sends no key of its own when none is in the environment: the PostHog key for `ANALYTICS_HOST`, or the Cloudflare API token for `api.cloudflare.com` when `ANALYTICS_VENDOR=cloudflare` (CONTRACTS.md section 10, "Analytics reads"). Because the secret rides on every request to its host, whatever the path, `scripts/fetch_untrusted.sh` refuses every host that carries one (`api.cloudflare.com`, `api.github.com`, `ANALYTICS_HOST`).
- Environment variables are visible to anyone who uses the environment.
- `gh` is pre-installed. `gh api` (REST) works. `gh pr`, `gh issue` and other GraphQL-based subcommands get HTTP 403 through the proxy.
- The GitHub proxy does NOT restrict pushes to `claude/` branches; it only rejects branch deletes and non-branch pushes. The rulesets and the `PreToolUse` Bash rule carry that restriction.
- `.claude/settings.json` hooks run only in sessions with one repository. Multi-repository sessions do not load them. `~/.claude/settings.json` hooks do not run.
- python3 (with pip and uv) is pre-installed.
- Routines are a research preview: scheduled, API and GitHub triggers; a custom cron has a 1-hour minimum; no permission-mode setting; every connected connector is included by default (remove them); "Run now" exists; an on/off switch exists. Creating a routine switched off is not documented.

## GitHub Actions

- `anthropics/claude-code-action@v1` inputs: `prompt`, `claude_args`, `anthropic_api_key`, `github_token`, `settings` and others. `claude_args` passes any CLI flag: `--max-turns`, `--allowedTools`, `--permission-mode dontAsk`, `--max-budget-usd`, `--model`.
- An unattended run approves nothing: without `--allowedTools` and a permission mode, and with deny-only project settings, every Bash, Write and Skill call is refused. The fallback workflows (COMPAT.md F1) pass `--permission-mode dontAsk --allowedTools "Bash,Read,Glob,Grep,Write,Edit,MultiEdit,Agent,Skill"`; the hooks and the deny list still apply.
- Whether project hooks (`.claude/settings.json`) load inside `claude-code-action` is not documented. Test it with the kill row drill on the Actions host (`runbooks/routine-outage.md` step 6) and record it in COMPAT.md row D27.

## Headless tests

- `claude -p ... --setting-sources project --permission-mode dontAsk --allowedTools ... --output-format stream-json --verbose --include-hook-events --max-turns N`.
- `--setting-sources project` excludes user and local settings (managed policy still applies). Do not use `--bare`: it skips hook discovery.
