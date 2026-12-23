# Engineering policy files

These files hold the rules of the two required checks `privacy-guard` and `eng-paths` (build plan section 6.6, steps C3 and C4). They are owner-only (`eng/policy/**`). Agents cannot change them.

| File | Read by | What it holds |
| --- | --- | --- |
| `paths.json` | `eng-paths`, the hooks | The path classes: owner, gated, dept and code |
| `privacy-allowlist.json` | `privacy-guard` | The approved network call sites, hosts, connect origins, event value sources and built folders |
| `eng-paths.json` | `eng-paths` | The i18n files and owner key prefixes (Y22), the test file names, the budget files |
| `freeze.json` | `eng-paths` | Frozen i18n keys and paths, each with an end date |

## How the checks read these files

1. Each check reads its rules from the **base commit** of a pull request. A pull request cannot change the rules that check it.
2. A change to a policy file takes effect after you merge it.
3. So when you add a new network call, merge the allowlist line first. Then merge the code. You can also do both in one pull request of your own and merge it with the admin bypass.
4. A policy file that is broken stops the check (exit 2, red). It never passes a change.

## Approve the allowlist once

Step C3 built `privacy-allowlist.json` from the code at `bc1c94f`. Every line has a reason. Approve each line once:

1. Read the line and its reason.
2. Set `"approved"` to `"<your login> <date>"`, for example `"anilalong 2026-11-05"`.
3. When every line has an approval, set `"require_approval"` to `true`.
4. Merge this change in your own pull request.

Until step 3, a line without approval still counts, and the check prints how many lines wait. After step 3, a line without approval counts as absent.

## `privacy-guard`

The check reads code, never runs it. The page CSP, the API's strict event parser and the e2e privacy watch stay the checks that enforce the rule at run time.

| Rule | It fails when | What to do |
| --- | --- | --- |
| `site-new` | A file uses a network or machine API that the allowlist does not name for that file | Remove the call, or add an allowlist line with a reason in your own pull request |
| `site-count` | A file uses an API more times than the line's `max` | The same |
| `host-new` | A first-party file names a host that the allowlist does not permit in that file | The same, in `hosts` |
| `parse` | The guard cannot read a file in its scope, or the file is a symbolic link | Fix the file. What the guard cannot read, it cannot pass |
| `event-fixed` | An event property is not a fixed list of values, or the event table is missing | Use a literal list or a `const` list in `events.ts` |
| `event-change` | The event table (`EVENTS`, `VALUES`) changed without your owner-ok on this head commit | Read the change in the job summary. Check that `how.page.send.p` still names every event (Y21). Then add the label `owner-ok` |
| `csp-missing`, `csp-order`, `csp-connect` | A built page has no CSP meta tag, has it after a script or link, or its `connect-src` names another source | Use `BaseLayout.astro` for every page |
| `dist-host` | A built page or another first-party file names a host outside the allowlist | The same as `host-new`, in the host's `dist` patterns |
| `csp-source` | A built page's policy names a source other than `'self'`, `data:`, `blob:`, `'none'`, `'unsafe-inline'` or `'wasm-unsafe-eval'` in a load or send directive (default, script, style, img, font, frame, child, worker, media, object, manifest, base-uri, form-action), or has no `default-src` | Fix the policy in `apps/web/src/lib/csp.ts` by your own pull request. The CSP is the run-time backstop for what the source scan cannot see |

The APIs that count: `fetch` (also `fetchLater`), `sendBeacon`, `XMLHttpRequest`, `WebSocket`, `EventSource`, `WebTransport`, `RTCPeerConnection`, `importScripts`, `postMessage`, `share`, `window.open` (every bare `open(` call that is not a definition, whatever the file binds), writes to `location`, `navigation.navigate` (`navigate`), a `.click()` or `dispatchEvent` from code (`synthetic-click`), a meta refresh (`meta-refresh`), reads of `opener`, `parent`, `top` and `frames` (`window-ref`) and, in a file that has one, computed member calls (`computed-call`), URL attributes set from code or from an expression in a tag, spread props on a loading tag and `Object.assign` of a URL property (`src-set`), HTML injection, `<form>`, form submits, outside `<script src>` (an address is relative only when it is one relative literal), frames, fetching `<link>` tags, inline event handlers and `javascript:` addresses, `eval` (also `[].constructor.constructor`), global objects reached by a computed name or used as a value (`window`, `self`, `globalThis`, `global`, `navigator`; also a computed prototype member), the Cache API (`cache`), worklets (`worklet`), Node built-ins (`node-builtin`), `process` (also as a member of a global object), `import.meta.env`, `import.meta.glob` (`import-glob`), `require`, `import()` with a computed name or an outside address, imports of HTTP client packages, and imports of test files or files outside the scope (`import-outside`).

Hosts in third-party bundles (`_astro/`) are reported in the job summary without a verdict. `bundle_hosts` names the known ones. A new one is printed as "new". Licence text files are not read.

## `eng-paths`

The check runs on every pull request that is not wholly yours. Yours: a branch outside `eng/`, opened by `ENG_OWNER_LOGIN`, every commit authored by you and committed by you or GitHub's web-flow, and no commit by `ENG_BOT_LOGIN`.

| Rule | It fails when | owner-ok helps |
| --- | --- | --- |
| `bad-path-name` | A changed file has an odd name: a line break, a tab or another control character, U+2028 or U+2029, an invisible or direction-changing character (a Hangul filler such as U+3164 too, and a code point that Unicode has not assigned yet but marks as drawing nothing, such as U+E0080), a blank that is not a plain space (a no-break space, an ideographic space), a private-use character, a backslash, a look-alike of a slash, a byte that is not UTF-8, a part that is empty, `.`, `..`, `.git` or `git~1`, a part that ends in a dot or a space, a part over 255 characters, or a path over 500. On a push to `main` it also fails when the tree holds such a name | No. Rename the file; no one adds such a name |
| `owner-path` | An owner path changes. A file that can make the address of an owner page counts too (`routes`, below); the line names the address | No |
| `gated-path` | A gated path changes. A budget change that only tightens or adds passes. A page whose parameter could stand for an owner page's name counts too: read what its `getStaticPaths` returns before you add owner-ok | Yes, on the current head commit |
| `dept-branch` | A department path changes on a branch that may not change it | No |
| `file-type` | An added or changed file is a symbolic link or a submodule | No |
| `owner-key` | An i18n key with an owner prefix is added, changed or removed (`privacy.`, `terms.`, `refunds.`, `pay.`, `pro.`, `legal.`, `how.`) | No |
| `i18n-unreadable` | An i18n file is not a flat JSON object of strings, or names a key twice | No |
| `test-removed` | A test file is deleted or renamed away, a test file that a runner collected moves where no runner collects it (`tests.runners` in `eng-paths.json`: `x.test.ts` to `x.spec.ts`, or a spec moved out of `e2e/`), or a test file has fewer test cases | No |
| `test-skipped` | A test file gains `.skip`, `.only`, `.fixme`, `.todo`, `.fails`, `skipIf`, `runIf`, `xit` or `fit`, a computed member of `test`, `it`, `describe`, `suite` or `bench` (`describe['sk' + 'ip']`), or an alias of one (`const later = describe`) | No |
| `test-weakened` | A test file has fewer `expect` or `assert` calls than before | No |
| `frozen` | A key or path in `freeze.json` changes before its date | No |

## owner-ok

1. Read the pull request at its current head commit.
2. Add the label `owner-ok`. Then look at the pull request again: the label covers the head commit at the moment you added it. If an agent pushed while you read, that is a commit you did not read. Remove the label, read the new commit, and add it again.
3. The workflow `eng-owner-ok` sets the status `eng/owner-ok` on that head commit.
4. A new push makes a new head commit without the status. Read the new commit, then remove the label and add it again.
5. When you remove the label, or another login adds it, the status becomes failure. When another login adds it, the workflow also removes the label and opens a page.

## Freeze a key or a path

Add an entry to `freeze.json`:

```json
{"until": "2027-01-15", "keys": ["home.title", "home.hero.*"], "paths": ["packages/tool-specs/src/slugs.ts"], "reason": "60 days after the hero release (A5)", "approved": ""}
```

A key that ends in `*` is a prefix. The freeze ends on the `until` date. owner-ok does not open a frozen key.

## Choices made in steps C3 and C4

Where the plan left a choice, the builder took the safer one:

1. A path that no pattern names is owner.
2. `apps/web/src/ai/**`, `apps/web/src/workers/**`, `apps/web/src/lib/limits.ts`, `apps/web/src/lib/site-env.ts`, `apps/web/src/lib/pro-return.ts`, `apps/web/src/islands/ProPanel.tsx`, `packages/detection/**`, `packages/fonts/**`, `fixtures/**` and the i18n code and glossary are owner.
3. `apps/web/src/lib/analytics.ts` (the only event sender) and its spec `e2e/analytics.spec.ts` are gated, beside the event table. The tracking engineer changes them with your owner-ok.
4. The e2e specs for privacy, network, worker policy, build artifacts, domain, legal pages, pay and Pro are owner. So are the tool-specs tests (`packages/tool-specs/test/**`). The tool specs in `e2e/tools/` stay code, because the template's pack test names them code. Decide if they become owner (engineering draft 6.2 item 5).
5. A removed or skipped test fails, and owner-ok does not open it (plan 6.6 says "fails").
6. Owner paths fail on every pull request that is not wholly yours, not only on one with a bot commit.
7. A budget file passes without owner-ok only when it only raises scores, adds URLs or assertions, or lowers limits. Any other change to `.lighthouserc.json` or `.size-limit.mjs` is gated, because both files hold commands or code that CI runs.
8. The allowlist has no line for `apps/web/src/ai/*` `fetch`: today that code has no direct `fetch`. Add the line when the AI code needs one.
9. Test files are outside the guard's scope, and code in the scope cannot import them: by a relative path, by a root path (`/src/...`, which Vite resolves under `apps/web`), or by `/@fs/`, a `file:` address or an absolute disk path, which all count as `import-outside`. `import.meta.glob` counts as its own API (`import-glob`).
10. Each host is allowed only in the files that name it today, except our own site and the XML name spaces.
11. Steps C2 and C4 wrote the path classes apart. In the joined file, each path takes the more restrictive class of the two, and `code` keeps the shorter list, so a new file outside it is owner. One exception: `e2e/analytics.spec.ts` is gated, not owner, because the tracking engineer adds its cases with each event change, under your owner-ok.
12. `tests.runners` in `eng-paths.json` lists what each runner collects: the `include` list of `vitest.config.ts`, and Playwright's `testDir` `e2e` with its default `testMatch`. When you change a runner config, change this list in the same pull request; the check reads it from the base commit.
13. A code module that an owner page imports is gated, not code: `apps/web/src/lib/structured-data.ts`, `urls.ts` and `content-dates.ts` (imported by the how-it-works, legal and Pro pages), and `page-path.ts`, which `urls.ts` builds every link on since it was split from it (after bc1c94f). An agent changes them only with your owner-ok, so it cannot change the JSON-LD, the links or the dates of an owner page. When an owner page imports another code module, add it to `gated` in the same pull request.
14. A file name with a line break or another odd character is not a path that a pattern can name (review of 2026-10-22, finding M1 and its dependency; point N2 later added the blanks, the Hangul fillers, the private-use characters, `git~1` and the length limits, so the rule is the same as the rule of Owner Desk). Git shows such a name in quotes, a regular expression reads a line break differently from a letter, and nobody has checked how GitHub's own rules read it. So `eng-paths` fails it with its own rule, `bad-path-name`, and `lib/pack.py` makes it owner for the hooks and the merge audit. `privacy-guard` reads a file with such a name like any other. The owner pull request is "not applicable", as for every rule. Whether GitHub accepts such a name in `.github/workflows/`, and whether the push ruleset `owner-paths` matches it, is not verified (row EF9 and drill K of `eng/runbooks/drills.md`): the check is the main layer.
15. The owner pages keep their addresses (review 2, finding R2-M3). In Astro more than one file can make one address, and a real build gave `/en/privacy` to a new `pages/en/privacy.astro`, to `pages/[lang]/privacy/index.astro`, to an endpoint `pages/[lang]/privacy.ts` and to `pages/[a]/privacy.astro`, over the owner page. `routes` in `paths.json` lists the owner page addresses. A file below `apps/web/src/pages/` or `apps/web/public/` that can make one is owner when it keeps every fixed name of the address (another language in place of `[lang]`, a renamed parameter, a folder `index`, another extension, an endpoint, a `.html` twin), and gated when only a parameter or a catch-all of its own stands for a fixed name. The rule does not count on Astro's order, which puts a fixed name before a parameter: a gated route file needs your owner-ok, and you read its `getStaticPaths`. What it blocks: `pages/[lang]/[tool].astro` and `pages/[lang]/index.astro` were code and are now gated (each change needs your owner-ok); a catch-all (`[...slug].astro`, `blog/[...slug].astro`) and a two-part parameter page (`blog/[slug].astro`) are gated; a page named like an owner page in any folder of two parts (`blog/privacy.astro`) is owner. Other ways to an owner address: the files of `public/` are owner, except `og/`, `icons/` and the favicon, which the same rule reads; `src/middleware.*` and a second Astro config (`astro.config.mjs`) match no pattern, so they are owner; `astro.config.ts` (redirects, i18n routing, integrations) and the service worker (`src/sw/**`, it can answer any address from its cache) are gated; `_redirects` and `_routes.json` are owner; a build step after `astro build` that writes where a code module says is choice 16. Not covered: a code component that an owner page shows through `BaseLayout.astro` (the header, the language switcher, the scripts it loads) can still change what the page shows, and so can a code module that a gated module imports (`content-dates.json` stays code on purpose, eng COMPAT item 31); that is the import rule of choice 13, one level down. Nor is the browser: a code script on any page of the site can write the service worker's cache, which the worker reads first for a page address (`src/sw/sw.js` at e7eac11, read, not run), so it can change what an owner address shows in that browser. Path classes cannot stop code of the same site from doing that. Drill L of `eng/runbooks/drills.md` checks the shape of each owner address in a build of main: one built file, an HTML page in the address's language. It cannot tell which code wrote the file.
16. A code module whose values decide where a build step after `astro build` writes is gated (verification of R2-M3). `scripts/build-downloads.mjs` writes the fact sheet at `dist/downloads/` plus `FACT_SHEET_FILE` of `apps/web/src/lib/fact-sheet.ts`, and each IT guide at `itGuidePdfPath` of `apps/web/src/lib/it-guide.ts`. Both modules were code, and a probe that changed only one of them made the product's own build step write a PDF over `dist/en/privacy/index.html` or `dist/de/privacy/index.html`. Both are gated now. A module that a build step imports for other values stays code: `engine-files.ts` (the files `build-sw.mjs` writes are named in `build-sw.mjs`), the i18n message files, and the modules one level down (`security-text.ts` and the others that `it-guide.ts` imports give the words of the guide, not where it is written). When an owner build step reads another code module that decides where it writes, add it to `gated` in the same pull request; drill L lists the gated and code files that the build steps import. A product fix for you to make, which this pack cannot: the writers in `scripts/downloads/` should refuse a path outside `dist/downloads/`.
