# Retention monitor

Health, alerts and a dashboard for the Retention Manager. It is for the Avishkar team, not for clinics.

## How it works

```
api / worker / jobs ── one JSON line ──► Cloud Logging ──► log sink ──► Pub/Sub ──► monitor POST /events
Cloud Scheduler (every minute) ───────────────────────────────────────────────────► monitor POST /check
monitor ──► Cloud SQL (schema "monitor") · Slack · email · dashboard
```

On a laptop there is no Cloud Logging, so the app posts the same line straight to `/events` (`EVENTS_URL`), and the
monitor runs its own one-minute check.

## Where things are

| Path | What |
|---|---|
| `apps/monitor/` | The service and its dashboard |
| `apps/api/app/core/events.py` | The only new file in the app: writes an event line |
| `infra/modules/monitoring/` | Sink, Pub/Sub, Cloud Run, Scheduler, uptime check, IAM |

## Phases

1. **Alerts:** event lines in the app, `/events`, alert rules, Slack and email.
2. **Checks:** health of api, web, worker and database; queue depth; late messages; job runs.
3. **Dashboard:** sign-in, overview, alerts (rules and history), logs.
4. **Infra and CI/CD:** Terraform module, deploy and test steps.

## Privacy

An event holds only: event name, service, severity, clinic id, internal record id, error code, channel, job name and
result. The app never puts free text (names, numbers, addresses, message text) into an event, and the monitor drops any
value that does not look like a code. The dashboard shows counts and clinic names only.

## Run it locally

```bash
docker compose up -d --build
```

Open http://localhost:8090 and sign in with `owner@radiance.test`. Tests and lint:

```bash
docker compose run --rm --build monitor-test
```

## First deploy to dev

Do steps 1 to 3 **before** you merge. The merge starts Terraform, and Terraform needs the new roles.

1. Run `infra/bootstrap/github-cicd.sh OWNER/NAME` again (the CI account needs three new roles).
2. Add the GitHub secret `SLACK_WEBHOOK_URL` in the `dev` environment.
3. Check `alert_emails` in `infra/envs/dev/us/terraform.tfvars`. These addresses always get alerts, and only they get the
   "monitor is down" email from Google. Everyone else is added later on the Alerts page.
4. Merge and approve the "Release" run: it applies Terraform and puts the real image on the service.
5. In the Google OAuth client, add the monitor URL (`terraform output monitor_url`) to "Authorized JavaScript origins".
6. Open the dashboard, go to Alerts and press "Send test alert".

The dashboard allows `platform_admin_emails`. Set `monitor_allowed_emails` to use a different list.

If no events arrive and the Pub/Sub subscription shows push errors with no request in the monitor's log, the project
is an old one where Pub/Sub cannot create tokens by itself. Give it the role once:

```bash
gcloud iam service-accounts add-iam-policy-binding retention-dev-push@avishkar-market-intelligence.iam.gserviceaccount.com --project avishkar-market-intelligence --member serviceAccount:service-287171356403@gcp-sa-pubsub.iam.gserviceaccount.com --role roles/iam.serviceAccountTokenCreator
```

## Settings

| Variable | Meaning |
|---|---|
| `CELL` | Cell name shown in alerts and on the dashboard, for example `prod-eu`. Empty: `ENV` is shown |
| `ALLOWED_EMAILS` | Who can open the dashboard (comma separated) |
| `SLACK_WEBHOOK_URL` | Slack incoming webhook. Empty: no Slack |
| `ALERT_EMAILS` | Addresses that always get alert email. More can be added on the Alerts page |
| `API_URL`, `WEB_URL`, `WORKER_URL` | What the health check calls. Empty: not checked |
| `QUEUE_NAMES` | Cloud Tasks queues to read (cloud only) |

## Known limits

- The monitor uses the same database login as the app. It only reads the app's tables.
- Monitor tables are created at start-up. A later change to a column needs a migration.
- A job that has never run since the monitor started is not reported as missed.
- Silence is not an error: if a provider stops calling our webhooks, nothing is logged.
