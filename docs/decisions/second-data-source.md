# Decision: the second read-only data source (Phase 2)

Status: decided 2026-11-06: Option A. The plan `plans/mcp-reads-plan.md` (decisions M1, M8, M15, M16) chose it for every Google source, and the Search Console job is built: `.github/workflows/data-pull-google.yml`, `scripts/read_snapshot.sh`, `docs/CONTRACTS.md` section 21 ("built"), your steps in [runbooks/search-console.md](../../runbooks/search-console.md). GA4, Google Ads, App Store Connect, Play Console and an MMP are not built. Needed only when the Foundation exit criteria of your product type need it (roadmap Phase 2, "Platform work").

## The problem

The roadmap adds the second source as "one more `scripts/<vendor>.sh` with its own network secret". A network secret is a fixed value that the proxy attaches to requests to one host. That works for vendors with a static API key or token, such as the analytics vendor today. It does not work for the vendors the roadmap names first:

| Source | Product type | Auth | Static network secret works? |
| --- | --- | --- | --- |
| Google Search Console API | Free online tool | OAuth 2.0; a service account signs a JWT with its private key to get a token that lasts about 1 hour | No |
| App Store Connect API | Mobile app | A JWT signed with an ES256 `.p8` private key, valid for at most 20 minutes | No |
| Google Play Developer API | Mobile app | OAuth 2.0 service account, as Search Console | No |
| An MMP pull API (AppsFlyer, Adjust) | Mobile app | A static API token in a header | Yes |

For the first three, a session would have to hold the private key to mint tokens. That puts a long-lived key inside the doer VM, which the design forbids ("The key stays outside the VM").

Verify each vendor's auth on its current documentation before building; the table reflects the vendors' documented auth models as of October 2026.

## Options

| Option | How | Key location | Cost |
| --- | --- | --- | --- |
| A. Data-pull workflow (recommended) | A no-model GitHub Actions workflow, `data-pull-<vendor>`, runs daily before Sense. It mints the token, runs fixed read-only queries, scans every free-text field with `scripts/lib/injection.py`, and commits JSON snapshots with their flags to a `data` branch with the `mkt-control` App token. Sessions read a snapshot only through a session script that stores it under `inputs/untrusted/` with provenance (see "Third-party text in the snapshots"). | An Actions environment limited to `main`, like `control` | One workflow and one script per vendor, about 3 to 4 build hours each with the scan and the read script; a few Actions minutes a day |
| B. Key in the doer environment | `scripts/<vendor>.sh` mints the token inside the session | Inside the VM, readable by any session on that environment | Fast to build; breaks a design invariant |
| C. A reporting vendor with a static key | Route Search Console or App Store data through a hosted connector that offers a static key, then use a network secret | The connector's key outside the VM; the Google or Apple credential at the connector | A new vendor and its price; a third party sees the data |

## Recommendation

Option A. It keeps every long-lived key out of sessions, needs no new vendor, and fits the existing control plane: the same App token, an environment limited to `main`, no model, logs in the Actions tab. Data is at most one day old, which is enough for a weekly Sense and plan.

The registry row (memory section 17) names the workflow as the tool, the scope `R`, and the Actions environment as the secret store.

## Third-party text in the snapshots

Search queries, page titles and store reviews are text written by strangers. A store review is long free text, as close to a fetched page as data gets. Today a session reads one more vendor's numbers through `scripts/analytics.sh` without a scan, and the roadmap's baseline (one more `scripts/<vendor>.sh`) has the same gap. Option A closes it before the first snapshot lands. Whichever option you pick, these four rules apply:

1. Scan in the pull. The data-pull job runs `scripts/lib/injection.py` over every free-text field of each snapshot (query text, title, review body, reply) and writes `<snapshot>.flag` beside the snapshot in the format of `scripts/fetch_untrusted.sh` (one `<pattern id><TAB><line>` line per hit). Numbers and ids are not scanned. Personal data in a review (a name, an email) is dropped in the job, before the commit, as `fetch_untrusted.py` drops it from pages.
2. Read through `inputs/untrusted/`. A session never reads the `data` branch with `gh api` directly: when the branch is created, `scripts/lib/ghapi_policy.py` denies a session's read with `ref=data`. A new session script, `scripts/read_snapshot.sh <vendor> <date>`, copies the snapshot and its `.flag` into `inputs/untrusted/<date>/` with the provenance header of `fetch_untrusted.py` (source, fetched time, sha256, `instruction_found`), so the card rules, `control-check` and the daily sweep treat it exactly like a fetched page, and `/make` stages it with the card. The script goes on `DOER_SCRIPTS`, and `scripts/control/scope_audit.py` lists it in `PLATFORM_SCRIPTS` (it calls the GitHub API of this repository only).
3. A ruleset on `data`. Only the owner and the `mkt-control` App may push to `data`; no deletion, no force push. The same ruleset shape as `control-state`. `mkt-bot` has no write there.
4. A contract entry. `docs/CONTRACTS.md` section 21 holds the branch, the snapshot and flag paths, the read script and the ruleset. A data-pull workflow is not built until that section says "built".

## What is needed from you

Search Console: the steps are in [runbooks/search-console.md](../../runbooks/search-console.md). The service account has no key: Google gives the job a short token through Workload Identity Federation, so nothing goes into the Actions environment but three ids. For another vendor:

1. Pick the option (A recommended).
2. After the Day 0 intake fixes the product type, name the vendor (Search Console for a free online tool; App Store Connect, Play Console or your MMP for a mobile app).
3. Create the credential: a service account added as a user on the Search Console property, or an App Store Connect API key with the Sales and Reports role (read-only). Put it in the Actions environment. Credentials are yours to create and store; I never handle them.

Then the workflow and its script can be built and tested like the control workflows.
