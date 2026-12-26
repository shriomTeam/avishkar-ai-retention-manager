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
    stack                  puts all of the above together for one environment
  envs/
    dev/                   backend, variables and values for dev
```

**A new environment** is a copy of `envs/dev` with a new `env`, a new backend `prefix` and new values. Nothing else changes.

## State

State is in the existing bucket `avishkar-market-intelligence-tfstate`, folder `retention-manager/dev`. The prod state in `prod/` is never read or changed by this stack. No new bucket was created.

## This project is shared with prod

The GCP project `avishkar-market-intelligence` already runs the prod app. This stack uses only new names that start with `retention-dev-`. It does not import, change or read prod resources. Two things to know:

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
5. Push to `main`. The workflow `terraform-apply` creates the resources. Run it before `deploy-dev`, because the deploy needs the Artifact Registry and the Cloud Run services.
6. Then `deploy-dev` builds the images, runs the migrations and deploys.
7. Create the first clinic and owner:
   ```bash
   gcloud run jobs execute retention-dev-sync --region us-east1 --project avishkar-market-intelligence --wait \
     --update-env-vars JOB=bootstrap,BOOTSTRAP_TENANT_NAME="Radiance Aesthetics",BOOTSTRAP_LOCATION="Scottsdale, AZ",BOOTSTRAP_OWNER_EMAIL=owner@example.com
   ```
8. Google sign-in: create an OAuth client (Web). Add the web URL (`terraform output web_url`) as an authorized JavaScript origin. Put the client id in `terraform.tfvars` as `google_client_id`. Merge the change.
9. Twilio and SendGrid (when ready): add the GitHub secrets above. Then set `sms_provider = "twilio"` and `email_provider = "sendgrid"` in `terraform.tfvars`. Set the clinic's Twilio number in the app (Connections page). Replies and webhooks are not part of this version.

## Daily work

| You do | What happens |
|---|---|
| Open a pull request | `ci.yml` checks code. `terraform-plan.yml` posts the plan if `infra/` changed |
| Merge to `main` (code in `apps/`) | `deploy-dev.yml`: test, build, push, migrate, roll out, smoke test |
| Merge to `main` (code in `infra/`) | `terraform-apply.yml`: plan and apply |

Terraform sets up each Cloud Run service with a placeholder image. After that, the deploy workflow owns the image tag. Terraform ignores image changes, so `terraform apply` never rolls back a deploy.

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
4. Set `mfa_required = true` in `envs/dev/terraform.tfvars` and merge. The next sign-in of each person shows a QR code.

Laptop test (Google sign-in, mock texts and emails):

    export IDENTITY_API_KEY=...   # do not put it in a file that git tracks
    AUTH_MODE=google MFA_REQUIRED=true SMS_PROVIDER=mock EMAIL_PROVIDER=mock docker compose up -d --build api worker web

**Lost phone.** Remove the person's second step, then they add a new one at the next sign-in. Confirm who they are first.
In Console > Identity Platform > Users, delete that user. The app keeps their clinic account and role.

## Opt-out list

The list of numbers and addresses that must get no messages stores a keyed hash, not the address. The key is `SECRETS_KEY`.
Do not change `SECRETS_KEY` without a plan to rebuild the list: the old entries stop matching. The migration job needs the
same key, so run `terraform apply` before the first deploy that includes the list.

## Patient requests (download or delete)

Owners do this in Settings > Patient requests, or in the "Permission" window of a patient.

Delete removes the name, phone, email, gender, message texts, card texts, and stored booking-system webhooks. Visits
and amounts stay without a name. The empty record keeps the booking-system ID, so sync and imports skip it. It
cannot be undone.

What delete does not remove:

- Activity-log lines written before this feature can contain the name (the log cannot be changed).
- Database backups hold the data for up to 7 more days. After a restore, repeat the deletions made since that backup.
- Twilio and SendGrid keep their own records of sent messages. The booking system keeps its own copy too.
