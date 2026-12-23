# Cloud environments

Two environments at claude.ai/code carry the four engineering routines (build plan section 6.7, step O9). The make environment cannot reach the live site, so no make session can send events to the live API. Neither holds a network secret.

## The values

| Item | `eng-unplugpdf-doer` | `eng-unplugpdf-verify` |
| --- | --- | --- |
| Routines | `eng-plan`, `eng-make`, `eng-fix` | `eng-verify` |
| Variables | `ROLE=doer`, `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`, `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1`, `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`, `MKT_TZ=Asia/Dubai` (example value: your time zone), `PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright`, `CHROME_PATH=/usr/local/bin/eng-chromium`, `BASH_DEFAULT_TIMEOUT_MS=600000`, `BASH_MAX_TIMEOUT_MS=1800000`, `ASTRO_TELEMETRY_DISABLED=1` | The same, and `ENG_MODE=verify` |
| Network secrets | None | None |
| Network access | Custom: the default Trusted list, and the Playwright download hosts `cdn.playwright.dev` and `playwright.download.prss.microsoft.com` (Playwright 1.63; without them the setup script stops with `ENOTFOUND cdn.playwright.dev`, seen on 2026-11-06) | The same, and `unplugpdf.com` and `staging.unplugpdf.com` |
| Setup script | The whole of `eng/runbooks/cloud-setup.sh` | The same |

- `ENG_MODE=verify` only in the verify environment. The Bash rule lets `pnpm e2e:live` run only when it is set. A session cannot set it.
- `CHROME_PATH` lets `pnpm lhci` find the Chromium that the setup script installed.
- `ASTRO_TELEMETRY_DISABLED=1`: without it, `astro build` (under `pnpm e2e` and `pnpm lhci`) stops, because Astro's telemetry wants to write `/root/.config/astro`, which the Bash sandbox keeps read-only (2026-11-07). The pack settings carry no `env` block, so the value lives here.
- Enter the variables one per line, `KEY=value`, with no commas.
- Never add `ANTHROPIC_API_KEY`, a GitHub token, a Cloudflare token or any other key. Engineering waits when routines fail (decision Y19).

## The setup script

`eng/runbooks/cloud-setup.sh` installs bubblewrap and socat (the Bash sandbox needs them: without them no session starts, because `.claude/settings.json` sets `failIfUnavailable`), Node 24 (checked against a pinned sha256), pnpm 12.9.1 and Chromium for Playwright 1.63.0, and writes `/opt/eng-setup/versions.txt`. Copy the whole file into the setup script field of both environments. A setup script is cached only when it ends in about 5 minutes; the cache lasts about 7 days (docs).

When `package.json` changes `packageManager`, `@playwright/test` or the Node version, change the pins in `cloud-setup.sh` by a template pull request, sync, and paste the new file into both environments.

## The probe session (step C8)

Do this once per environment, with Claude, after the install pull request merged (step O6).

1. At claude.ai/code, start a session on `airalong/unplugpdf` in the environment.
2. Ask it to Read `/opt/eng-setup/versions.txt`. Pass: `node v24.21.0`, `pnpm 12.9.1`, `playwright 1.63.0`. (A session may not run `node --version`; the Bash rule denies `node`.)
3. Ask it to run, one per call: `pnpm install --frozen-lockfile`, `pnpm test`, `pnpm e2e --project=chromium e2e/seo.spec.ts`, `pnpm lhci`. In the verify environment also `pnpm e2e:live`. In the doer environment, `pnpm e2e:live` must be denied (`bash-pnpm`).
4. Record in `eng/COMPAT.md` rows ED10 and ED11: each result, the setup time, the time of `pnpm install`, whether `/usr/local/bin` comes before `/opt/node22/bin` on the session's `PATH` (the versions file and a green `pnpm test` show it), the Playwright hosts that the network log names, and the meter change of the session.

Questions this answers: Q6 (does the setup end in 5 minutes), engineering draft 13.3 to 13.5 (PATH order, Playwright hosts, `lhci` in the cloud, hosts for `pnpm build`).
