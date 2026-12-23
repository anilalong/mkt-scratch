# Search Console snapshot

Do these steps before the phase "Search and shareability" of your product's plan. They set up the daily job `data-pull-google` ([docs/CONTRACTS.md](../docs/CONTRACTS.md) section 21). Claude does none of these steps for you: you make the Google items, you paste the commands, and you set the values. No key or token goes into a file, a chat or a session.

**What the job does.** Every day at 02:41 UTC it reads 16 days of Search Console numbers for your property: the daily totals, and clicks and impressions by page, query, country and device. It keeps the text of a search query only when every word of it is on your term list (step 7) and its row has at least 10 impressions. One number of 1 to 4 digits may stand beside your words. A query of numbers only is never kept. It adds all other queries together in one row, `(other)`. So a person's name that a stranger typed into Google never enters the repository. A page address with a `?` or a `#` in it goes into `(other)` too, because a stranger's link can put any text there. The words of a page's path are kept as written: if your site answers any path, a path that a stranger's link made and that Google indexed can hold a name. It commits the result to the branch `data`. An agent reads it only with `scripts/read_snapshot.sh`, which copies it into `inputs/untrusted/` as evidence. The copy is at most 192 KB, so the checks of the Sense pull request can read it: for a large site it holds every daily total and the rows of the newest days that fit.

**Why there is no key.** Google gives the job a 10-minute token only when GitHub proves that the run is this workflow, on `main`, in the environment `data-google`, in this repository (Workload Identity Federation). The service account has no key.

**Time.** About 85 to 100 minutes (estimate), in one sitting or over several days. The job stays off until step 9.

## Before you start

- The environment `control` holds the `mkt-control` App secrets ([phase1.md](phase1.md), week 2). The job commits with that App.
- You are an owner of the product's Search Console property.
- You have a Google account that can make a Google Cloud project.

## Steps

1. **Make a Google Cloud project (20 minutes).** Open <https://console.cloud.google.com/>. Make a new project for this product only. Write down its project ID (letters, digits and dashes) and its project number (digits only). Both are on the project's Dashboard.
2. **Make the service account, with no key (15 minutes).** In the project: IAM and admin > Service accounts > Create service account. Name: `mkt-gsc-reader`. Give it no role in the project. Do not make a key, now or later. Then open <https://search.google.com/search-console/users> for your property and add the service account's email address as a user with the permission "Restricted". Confirm that the property shows as verified. Write down the property name exactly as Search Console shows it at the top left: `sc-domain:` and your domain, or an address that ends with `/`.
3. **Make the trust between GitHub and Google (30 to 45 minutes).** On your Mac, in your clone of the product repository, get the repository's number with `gh api repos/anilalong/mkt-<product> --jq .id`. Then print the Cloud Shell commands:

   ```bash
   python3 scripts/control/data_pull_google.py cloud-shell --project-id <project ID> --project-number <project number> --repo anilalong/mkt-<product> --repo-id <repository number>
   ```

   Open Cloud Shell (the `>_` button at the top of the Google Cloud console). Paste the printed commands one line at a time. The service account exists from step 2, so the `service-accounts create` line says that it exists already: that is not an error. Then send Claude the output of the three check commands at the end. Claude compares them with [docs/CONTRACTS.md](../docs/CONTRACTS.md) section 21.

   **Pass.** The provider's condition names your repository's number and name, `refs/heads/main`, `.github/workflows/data-pull-google.yml@refs/heads/main`, `data-google`, `schedule` and `workflow_dispatch`. The role binding names one member, `principal://.../subject/repo:anilalong/mkt-<product>:environment:data-google`. The key list is empty. Record row D75.

   With made-up values (`acme/mkt-demo`, repository number `123456789`, project `example-project-1`, number `123456789012`), the printed commands are:

   ```text
   gcloud config set project example-project-1
   gcloud services enable searchconsole.googleapis.com iam.googleapis.com iamcredentials.googleapis.com sts.googleapis.com cloudresourcemanager.googleapis.com
   gcloud iam service-accounts create mkt-gsc-reader --display-name="Search Console reader, no key"
   gcloud iam workload-identity-pools create github --location=global --display-name="GitHub Actions"
   gcloud iam workload-identity-pools providers create-oidc mkt-demo --location=global --workload-identity-pool=github --issuer-uri="https://token.actions.githubusercontent.com" --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.repository_id=assertion.repository_id,attribute.ref=assertion.ref,attribute.workflow_ref=assertion.workflow_ref,attribute.environment=assertion.environment,attribute.event_name=assertion.event_name" --attribute-condition="assertion.repository_id == '123456789' && assertion.repository == 'acme/mkt-demo' && assertion.ref == 'refs/heads/main' && assertion.workflow_ref == 'acme/mkt-demo/.github/workflows/data-pull-google.yml@refs/heads/main' && assertion.environment == 'data-google' && assertion.event_name in ['schedule', 'workflow_dispatch']"
   gcloud iam service-accounts add-iam-policy-binding mkt-gsc-reader@example-project-1.iam.gserviceaccount.com --role=roles/iam.workloadIdentityUser --member="principal://iam.googleapis.com/projects/123456789012/locations/global/workloadIdentityPools/github/subject/repo:acme/mkt-demo:environment:data-google"
   # The check: send the output of the next three commands to Claude. The key list must be empty.
   gcloud iam workload-identity-pools providers describe mkt-demo --location=global --workload-identity-pool=github --format="value(name,attributeCondition)"
   gcloud iam service-accounts get-iam-policy mkt-gsc-reader@example-project-1.iam.gserviceaccount.com --format=json
   gcloud iam service-accounts keys list --iam-account=mkt-gsc-reader@example-project-1.iam.gserviceaccount.com --managed-by=user
   # The values for the environment data-google:
   #   GOOGLE_WIF_PROVIDER    projects/123456789012/locations/global/workloadIdentityPools/github/providers/mkt-demo
   #   GOOGLE_SERVICE_ACCOUNT mkt-gsc-reader@example-project-1.iam.gserviceaccount.com
   ```

4. **Make the environment `data-google` (10 minutes).** On GitHub: the repository > Settings > Environments > New environment, name `data-google`. Deployment branches and tags: "Selected branches and tags", add the rule `main` only. No required reviewer. No wait timer. Add no secret: the job needs none.
5. **Set the three values (5 minutes).** In the environment `data-google`, under Environment variables, add `GOOGLE_WIF_PROVIDER` and `GOOGLE_SERVICE_ACCOUNT` (the last two lines that step 3 printed) and `GSC_SITE_URL` (the property name of step 2). These are ids, not secrets. When the Owner Desk has its Connectors screen and Desk Act is installed on this repository (Desk SETUP part 9, step 5), you can set the same three values there with one tap instead. Never add them as repository variables, and never add a key anywhere.
6. **Protect the branch `data` (10 minutes).** Settings > Rules > Rulesets > New ruleset > New branch ruleset. Name `data`, enforcement Active. Bypass list: Repository admin, mode Always, and the `mkt-control` App, mode Always. Targets: Include by pattern > `data`. Rules: Restrict creations, Restrict updates, Restrict deletions and Block force pushes, all on. The job creates the branch on its first run through the App's bypass.
7. **Write the term list (15 minutes).** In an owner branch, edit `policy/search-console/terms.txt`: one word per line, the words that your customers use for the product. Put the product's name, the names of its tools and the plain words around them (for a PDF tool: `pdf`, `merge`, `split`, `free`, `online`). Never put a person's name or a company's name that is not yours. Each word you add can let a query through, so add only words you are content to see. Merge the pull request with `scripts/owner_merge.sh <number>`. With no word, the job still runs and keeps the numbers, with every query in `(other)`.
8. **Add the registry row (5 minutes).** In the same or another owner pull request, add one row to the tool access registry in `memory/17-tracking-plan-registry.md`, in the form that [docs/CONTRACTS.md](../docs/CONTRACTS.md) section 21 shows. Sense reads the snapshot only when `memory/07-metrics-dictionary.md` lists a metric with the source `gsc`; `head_analytics` adds it in a memory pull request when a plan asks for it (plan decision M9).
9. **Turn the job on and run it (5 minutes).** Settings > Secrets and variables > Actions > Variables > New repository variable: `MKT_DATA_GOOGLE_ENABLED`, value `true`. Then Actions > `data-pull-google` > Run workflow, Use workflow from: `main`.

   **Pass.** Both jobs are green. The branch `data` holds `data/gsc/<today>.json`. The log of `fetch` shows counts only, never a token. In a cloud session on the repository, `scripts/read_snapshot.sh gsc latest` prints an `inputs/untrusted/` path. Record row D76.

10. **Check the branch rule (5 minutes).** Run the workflow once more with Use workflow from: any branch other than `main`. **Pass.** The job `fetch` does not start: GitHub says that the branch may not use the environment `data-google`, so no Google token is asked for. Record row D77.

## To turn it off

Set `MKT_DATA_GOOGLE_ENABLED` to `false`. The next runs are skipped with no runner. To stop Google access too, remove the role binding of step 3 in Cloud Shell, or remove the service account from the Search Console users.
