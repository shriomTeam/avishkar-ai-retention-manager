# Infrastructure (Terraform)

```
infra/
  modules/                 one folder for each building block
    artifact_registry      Docker repository (keeps the 10 newest images)
    network                VPC, subnet and private services access (same design as the parent repo)
    cloud_sql              PostgreSQL 17, db-f1-micro, 10 GB HDD, private IP only
    secrets                Secret Manager: generated secrets, and Twilio and SendGrid values from GitHub secrets
    service_accounts       one account for each runtime role
    cloud_run_service      generic Cloud Run service (api, worker, web)
    cloud_run_job          generic Cloud Run job (sync, rules, migrate)
    cloud_tasks            AI queue and outreach queue
    scheduler              nightly sync, daily rules, 5-minute outbox check
    regional_lb            load balancer for a custom domain where Cloud Run has no domain mapping
    stack                  puts all of the above together for one cell
  envs/
    _cell/                 main.tf, variables.tf, outputs.tf: every cell links to these
    dev/us, dev/eu         a cell: its own versions.tf (state) and terraform.tfvars
    prod/us, prod/eu
```

## Cells

A **cell** is a full copy of the app for one environment in one region, with its own database, queues, secrets and state. All cells are in one Google Cloud project and use the same Twilio, SendGrid, Meta and Slack accounts.

| Cell | Name prefix | Region | State | GitHub Environment |
|---|---|---|---|---|
| dev/us | `retention-dev-` | us-east1 | US bucket, `retention-manager/dev` | `dev` |
| dev/eu | `retention-dev-eu-` | europe-west9 (tasks: europe-west1) | EU bucket, `retention-manager/dev-eu` | `dev-eu` |
| prod/us | `retention-prod-` | us-east1 | US bucket, `retention-manager/prod` | `prod` |
| prod/eu | `retention-prod-eu-` | europe-west9 (tasks: europe-west1) | EU bucket, `retention-manager/prod-eu` | `prod-eu` |

What the EU cells do **not** keep in the EU:

- Text and email content goes through Twilio and SendGrid servers in the United States (shared accounts).
- Staff sign-in data (Google Identity Platform) and Google's admin audit logs are project-wide.
- A lawyer must accept these points before real French patient data is used.

### Add a cell (dev/eu, then prod)

1. EU only, once: `infra/bootstrap/github-cicd.sh OWNER/NAME europe-west9`. It makes the EU state bucket and grants the load balancer roles.
2. In GitHub, make the Environment (`dev-eu`, `prod` or `prod-eu`) with the variables `PROJECT_ID`, `REGION` and the same secrets as `dev`. Add required reviewers to the prod ones.
3. Apply: run "Terraform prod" (from `main`) for a prod cell, first `plan`, then `apply`; "Terraform apply" for another cell.
4. Deploy: a prod cell gets the app with the next "Prod release". A new kind of cell must first be added to `release.yml`, `prod-release.yml` and `rollback.yml`.
5. Add the cell's `web_url` and `monitor_url` to the OAuth client's authorized JavaScript origins.
6. Create the first clinic on `/admin`.

### Domains

Dev uses its `run.app` addresses. Prod US maps `retention.avishkar.app` (Cloud Run domain mapping, in Terraform). Prod EU serves `eu.retention.avishkar.app` through its load balancer.

1. Before the first prod US apply: in Google Search Console, add `retention-dev-cicd@avishkar-market-intelligence.iam.gserviceaccount.com` as an owner of `avishkar.app`. Without it, Terraform cannot create the mapping.
2. Prod US keeps the old DNS record. The domain answers when the certificate is ready (often 15 minutes, at most 24 hours).
3. Prod EU: after the apply, add the two DNS records from `terraform output domain_dns_records`.
4. Set `other_region_url` in both prod tfvars, so each sign-in page links to the other.

A prod database starts empty. Moving clinic data from dev to prod needs its own plan: no tool exists.

## State

State is in the existing bucket `avishkar-market-intelligence-tfstate`, folder `retention-manager/dev`. The prod state in `prod/` is never read or changed by this stack. No new bucket was created.

## This project is shared with prod

The GCP project `avishkar-market-intelligence` already runs the prod app. This stack uses only new names that start with `retention-dev-` or `retention-prod-` (not `prod-avishkar-`, the other application). It does not import, change or read prod resources. Two things to know:

- The CI/CD account (`retention-dev-cicd`) has the same project-wide admin roles as the prod `github-cicd` account. It could change prod resources if someone edits the code to do that. A separate GCP project for dev removes this risk. To move, change `project_id`, `project_number` and the state settings.
- Like the parent repo, one service account does plan, apply and deploy. It is not managed by Terraform. A script makes it with `gcloud`. The prod provider and the prod `github-cicd` account are not changed.

## First setup (once, by a person)

1. Sign in: `gcloud auth login` and `gcloud auth application-default login`.
2. Create the GitHub repository. Then make the Google identity for it (one time). The script prints the four variable values:
   ```bash
   infra/bootstrap/github-cicd.sh OWNER/NAME
   ```
3. In GitHub, open Settings, Secrets and variables, Actions. Add these **variables**: `WIF_PROVIDER`, `CICD_SA`, `PROJECT_ID`, `REGION` (the script prints them).
4. Create the GitHub Environment `dev`. In it, add these **secrets** (leave one out if you do not have it yet):

   | Secret | Used for |
   |---|---|
   | `TWILIO_ACCOUNT_SID` | SMS |
   | `TWILIO_AUTH_TOKEN` | SMS |
   | `SENDGRID_API_KEY` | Email |
   | `SENDGRID_WEBHOOK_PUBLIC_KEY` | Email events (not needed yet) |
   | `SLACK_WEBHOOK_URL` | Monitor alerts in Slack |

   The workflow passes them to Terraform as `TF_VAR_*`. Terraform stores them in Secret Manager. Cloud Run reads them from there. An empty secret is stored as the word `unset`.
5. Run "Terraform apply" once. It creates the Artifact Registry and the Cloud Run services that a release needs.
6. Push to `main` and approve the "Release" run: it builds the images, runs the migrations and deploys.
7. Create the first clinic and owner:
   ```bash
   gcloud run jobs execute retention-dev-sync --region us-east1 --project avishkar-market-intelligence --wait \
     --update-env-vars JOB=bootstrap,BOOTSTRAP_TENANT_NAME="Radiance Aesthetics",BOOTSTRAP_LOCATION="Scottsdale, AZ",BOOTSTRAP_OWNER_EMAIL=owner@example.com
   ```
8. Google sign-in: create an OAuth client (Web). Add the web URL (`terraform output web_url`) as an authorized JavaScript origin. Put the client id in `terraform.tfvars` as `google_client_id`. Merge the change.
9. Twilio and SendGrid (when ready): add the GitHub secrets above. Then set `sms_provider = "twilio"` and `email_provider = "sendgrid"` in `terraform.tfvars`. Set the clinic's Twilio number in the app (Connections page). Replies and webhooks are not part of this version.
   WhatsApp through Meta: set the GitHub variables `META_APP_ID` and `META_ES_CONFIG_ID` and the secrets `META_APP_SECRET` and `META_WEBHOOK_VERIFY_TOKEN` (see `docs/whatsapp-connect.md`). WhatsApp through Twilio uses the same Twilio secrets: set `whatsapp_provider = "twilio"` only after the clinic's number is a WhatsApp sender in Twilio **and** its incoming-message URL is the `twilio_inbound_webhook` output. Without that URL a patient's STOP on WhatsApp does not reach the app.

## Releases

| You do | What happens |
|---|---|
| Open a pull request | `ci.yml` checks the code, `pr-title.yml` the title, `terraform-plan.yml` posts the dev plan if `infra/` changed |
| Merge to `main` | `release.yml`: checks, images, dev plan, **your approval**, dev apply and deploy, tag `vX.Y.Z-rc.N` |
| Run "Prod release" | `prod-release.yml`: both prod plans, **your approval**, prod US, then prod EU, tag `vX.Y.Z` and a GitHub release with `release.json` |
| Run "Prod release" with nothing new | Both prod plans, **your approval**, then the released version is applied again with today's secrets and variables. No new tag |
| Run "Rollback" | `rollback.yml`: **your approval**, then an earlier version's images on one cell |

**Version numbers** come from the pull request titles since the last prod release: `feat!:` or `fix!:` major, `feat:` minor, anything else patch. Nobody types a number. The `rc` number counts the dev releases of that version.

**What runs where:** open `/api/version` on a cell's web address, or `/admin`.

**Approvals** are the required reviewers of the GitHub Environments `dev-approval` and `prod-approval`. Make both before the first release; a run stops if one has no reviewer. This needs a public repository or a paid GitHub plan.

```bash
for e in dev-approval prod-approval; do gh api -X PUT "repos/OWNER/NAME/environments/$e" -F "reviewers[][type]=User" -F "reviewers[][id]=$(gh api user --jq .id)"; done
```

**Images** are built one time, in the dev registry, and copied to each prod cell. So prod runs exactly what dev ran.

**Rollback** does not undo database or Terraform changes. Keep database changes additive: remove or rename a column only in a later release, after no version that uses it is needed. The rollback summary lists newer database changes before you approve. For Terraform, revert the pull request. Versions from before this pipeline have no tag.

A release does **not** stop when a plan deletes or replaces a resource. Read the plan before you approve. A changed secret shows as a replaced secret version, which is expected. The prod databases have deletion protection.

Terraform sets up each Cloud Run service with a placeholder image. After that, the release workflows own the image tag. Terraform ignores image changes, so `terraform apply` never rolls back a deploy.

The monitor (health, alerts, dashboard) is in `modules/monitoring`. See `apps/monitor/README.md`.

## Cost (dev, small)

Cloud SQL `db-f1-micro` with 10 GB HDD is the main fixed cost. Cloud Run reaches the database through Direct VPC egress (no connector, no NAT, so no extra cost). Cloud Run scales to zero and CPU is billed only during requests. Cloud Scheduler has 4 jobs (the first 3 are free; the monitor's check is the fourth). The monitor calls the API, web app and worker once a minute. Gemini cost depends on use: the default model is `gemini-3.1-flash-lite`, the cheapest one that works in this project.

## Secrets

Terraform creates the session secret, the encryption key and the database password with the `random` provider. Their values are in the state file. The state bucket must stay private. Twilio and SendGrid values come from GitHub secrets, so they are in the state file too. Keep the state bucket private.

## Two-step sign-in (authenticator app)

Clinic users, platform admins and monitor users sign in with Google, then type a code from an authenticator app.
Google Identity Platform keeps the authenticator secrets. It is set up in the project (not by Terraform):
Identity Platform enabled, TOTP enabled.

Do these steps in order. `mfa_required = true` before step 3 locks everyone out.

1. Console > Identity Platform > Providers > Add provider > Google. Use the client id in `terraform.tfvars`
   (`google_client_id`) and that client's secret (Console > APIs & Services > Credentials).
2. Add the GitHub secret `IDENTITY_API_KEY`: an API key that can call the Identity Toolkit API, with no website
   (referrer) limit, because our server calls it.
3. Test on a laptop (below).
4. Set `mfa_required = true` in `envs/dev/us/terraform.tfvars` and merge. The next sign-in of each person shows a QR code.

Laptop test (Google sign-in, mock texts and emails):

    export IDENTITY_API_KEY=...   # do not put it in a file that git tracks
    AUTH_MODE=google MFA_REQUIRED=true SMS_PROVIDER=mock EMAIL_PROVIDER=mock docker compose up -d --build api worker web

**Lost phone.** Remove the person's second step, then they add a new one at the next sign-in. Confirm who they are first.
In Console > Identity Platform > Users, delete that user. The app keeps their clinic account and role.

## Opt-out list

The list of numbers and addresses that must get no messages stores a keyed hash, not the address. The key is `SECRETS_KEY`.
Do not change `SECRETS_KEY` without a plan to rebuild the list: the old entries stop matching. The migration job needs the
same key, so run `terraform apply` before the first deploy that includes the list.
