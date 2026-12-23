# The engineering pack

This folder is the source of the engineering department (build plan section 6, decision Y16). It is not part of the marketing sync. `scripts/template_sync.sh --pack eng` installs it into the code repository. The contract is `docs/CONTRACTS.md` section 26.

| Here | In the code repository |
| --- | --- |
| `pack.json` | `eng/pack.json`: the pack's values (26.2) and its install map (26.6) |
| `policy/paths.json` | `eng/policy/paths.json`: the path classes owner, gated, dept and code (26.4) |
| `design/spec.json` | `eng/design/spec.json`: the five agents, with their own "HOW YOU WORK" text (26.8) |
| `session-rules.md` | `eng/CLAUDE.md`: the rules of every agent session. Its name differs here, so that Claude Code does not load the agent rules into your own sessions on the template |
| `RULES.md`, `COMPAT.md` | `eng/RULES.md` (department rules and formats), `eng/COMPAT.md` (merged) |
| `runbooks/` | `eng/runbooks/`: Day 0, drills, environments and the setup script, routines, deploy, rollback, kill |
| `core/checks/`, `core/control/` | `eng/core/checks/` (`eng-paths.py`, `owner_ok.py`) and `eng/core/control/` (the workflow scripts) |
| `WORKFLOWS.md`, `policy/README.md` | `eng/WORKFLOWS.md` and `eng/policy/README.md`: the workflows, statuses and variables; the policy files |
| `files/.claude/settings.json` | `.claude/settings.json`: hook registration, the Bash sandbox, one deny rule (`mcp__*`, every MCP tool) and `disableClaudeAiConnectors: true` (template decision M11); no `env` block |
| `files/.claude/skills/eng/`, `files/.claude/skills/card/` | `.claude/skills/eng/SKILL.md` (modes plan, make, fix, verify) and `.claude/skills/card/SKILL.md` |
| `files/scripts/privacy-guard.mjs` | `scripts/privacy-guard.mjs`: the static privacy check (step C3; `policy/README.md`) |
| `files/.github/` | `.github/`: the `eng-*` workflows, `privacy-guard`, the Code Reviewer's prompt and `CODEOWNERS` (`WORKFLOWS.md`) |
| `runbooks/deploy-from-ci.sh` | `eng/runbooks/deploy-from-ci.sh`: the owner's deploy from a CI build (decision Y37). You copy it to `scripts/` by your own pull request (`runbooks/deploy.md`); the install writes only `scripts/privacy-guard.mjs` there (build plan 6.3) |
| `seed/memory/enable-list.yaml`, `seed/design/agent-models.json` | `eng/memory/enable-list.yaml`, `eng/design/agent-models.json`: added once, then the code repository's |
| `README.md`, `tests/` | not installed. `tests/agents/` holds preview copies of the five generated agent files |

The core (`.claude/hooks/`, `scripts/lib/`, `scripts/card.py` and the other core scripts, and the generator `gen_agents.py`, `gen_agents.sh`, `export_agents.py`, `control/ladder.py`) is not copied into this folder. The install map names each core file and its place under `eng/core/`. A new core file joins the map in the change that needs it.

Rules for a file here:

1. It never writes product code. The install map refuses a target under `apps/`, `packages/`, `e2e/`, a `package.json`, the lockfile, `CLAUDE.md` or `.github/workflows/ci.yml`.
2. Department data (`eng/plan/`, `eng/briefs/`, `eng/cards/`, `eng/memory/`, `eng/ledger/`) comes only from `seed/`.
3. Agent files are never copied: `eng/core/gen_agents.sh` writes them in the code repository (`runbooks/day0.md` section 4). After a change to `design/spec.json` or to the generator, regenerate the previews: `python3 -m tests.packs_eng.regen_agents` from the template root.
4. Test it in the installed layout: `tests/packs/support.py` `install_pack(dest)` copies every target into a folder. The pack's own tests are in `tests/packs_eng/`.
