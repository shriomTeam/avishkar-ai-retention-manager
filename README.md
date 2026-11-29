# Avishkar AI Retention Manager

A web application for medical spas. It reads patient data from the spa's booking system (PMS), finds patients who are at risk or dormant, writes a message or call script with AI (Gemini), and lets staff approve it. After approval, the system sends the SMS or email and tracks the result.

The design comes from `inputs/avishkar-full-demo.html` (UI) and `inputs/retention-manager-mvp-straight.html` (architecture).

## How the system works

```
Zenoti (or mock) ──► sync job ──► patients DB ──► rules job ──► actions (pending_ai)
                                                                    │ Cloud Tasks (AI queue)
                                                                    ▼
                                              worker: Gemini writes the draft ──► awaiting_approval
                                                                    │
                       staff approve / edit / skip in the web UI ◄──┘
                                    │ one transaction: approval + outbox row
                                    ▼
              outbox dispatcher ──► Cloud Tasks (outreach queue) ──► worker: check consent,
                                    frequency, quiet hours, duplicates ──► Twilio / SendGrid
                                                                    │
                  Twilio and SendGrid webhooks (replies, delivery, STOP) ──► API ──► audit log
```

## Modular monolith: where things are

One codebase and one Docker image (`apps/api`). The image starts in one of three modes with `APP_MODE`:

| Mode | What it runs | Cloud Run |
|---|---|---|
| `api` | Web API for the UI and the public webhooks | service |
| `worker` | Private endpoints for Cloud Tasks and Scheduler | service |
| `job` | `python -m app.jobs sync \| rules \| bootstrap` | jobs |

Each folder in `apps/api/app/modules/` is one module. It owns its tables, its logic and its router.

| Module | Job |
|---|---|
| `tenancy` | Clinics, users, roles (owner, staff), Google sign-in, team and settings |
| `audit` | Append-only audit log, CSV and PDF export |
| `connectors` | PMS contract and the Zenoti connector. Connections page |
| `patients` | Patients, appointments, packages. The data foundation |
| `sync` | Pulls PMS data into `patients` |
| `rules` | Risk score, at-risk and dormant lists, creates actions |
| `ai_agent` | Gemini: drafts, sentiment, reply classification |
| `actions` | Approve, edit, skip, call tasks, transactional outbox |
| `outreach` | Consent checks, SMS and email sending, replies, delivery status |
| `webhooks` | Twilio and SendGrid callbacks (signature checked) |
| `reports` | Attribution of bookings to outreach, Reports page |

**Rule:** a module uses another module only through its `__init__.py`. A test (`tests/test_architecture.py`) fails if code reaches inside another module. `app/orchestration.py` is the only place that wires several modules into one workflow.

Other folders: `apps/web` (Next.js), `apps/mock-zenoti` (fake Zenoti server for local tests), `infra` (Terraform), `.github/workflows` (CI/CD).

## Run it on your computer

You need Docker and `gcloud auth application-default login` (for Gemini).

```bash
docker compose up -d db mock-zenoti
```

```bash
docker compose run --rm migrate
```

```bash
docker compose up -d --build api worker web
```

Open http://localhost:3000 and sign in as `owner@radiance.test` (local mode only). Then load data and create actions:

```bash
docker compose run --rm -e APP_MODE=job -e JOB=sync api python -m app.entrypoint
```

```bash
docker compose run --rm -e APP_MODE=job -e JOB=rules api python -m app.entrypoint
```

Gemini drafts appear in the Today page after about 30 seconds. SMS and email are mock providers: they write to the log and database, and send nothing.

Run the tests (61 unit, integration and migration tests):

```bash
docker compose run --rm --build test
```

## What a clinic owner can do in the app

- **Team:** add staff by Google email, change roles, remove people (they lose access at once). A clinic always keeps at least one owner.
- **Settings:** clinic name, time zone, SMS number, booking link, BAA date, and the four rule limits (dormant days, new actions a day, patients in Today, messages for each patient in 7 days).
- **Connections:** connect Zenoti, see sync status (running, last sync, errors, counts), press **Sync now**.
- A new **clinic** is still created by an Avishkar admin with the `bootstrap` job (see `infra/README.md`).

## Platform admin (`/admin`)

You (the Avishkar team) create clinics here. Clinic staff cannot open it.

1. Put your Google email in `PLATFORM_ADMIN_EMAILS` (`.env` locally, `platform_admin_emails` in `infra/envs/dev/terraform.tfvars` in the cloud). Local dev login uses `admin@radiance.test` when `AUTH_MODE=dev`.
2. Open `/admin` and sign in. It has its own cookie and its own sign-in, separate from the clinic app.
3. Click **Create clinic**. Enter the clinic name, time zone, optional SMS number and the owner's Google email.
4. The owner opens `/login`, signs in with that Google email and starts setup: Connections (Zenoti), Settings, Team.

One email belongs to one clinic. Removing an email from `PLATFORM_ADMIN_EMAILS` ends that admin's access on the next request.

## Channels: SMS and email sending

Only **sending** is set up. Replies, STOP handling and delivery status webhooks are built in code but not turned on yet.

- **SMS (Twilio), Connections → SMS → Configure.** The owner picks the clinic's sending number: use a free number from the shared Twilio account, or search by area code and **buy** one (the app shows Twilio's monthly price and asks for confirmation first; it never buys by accident). Clinics see only numbers whose Twilio name starts with `retention` (set `TWILIO_POOL_PREFIX=*` to show all). Set `TWILIO_MESSAGING_SERVICE_SID` if new numbers must join your A2P 10DLC Messaging Service.
- **Email (SendGrid), Connections → Email → Configure.** The owner sets the from name, the from address (checked against your verified SendGrid domains) and the postal address. Emails are blocked until the postal address is set (CAN-SPAM). "Send test email to me" sends one sample to the owner.
- **WhatsApp and phone call tasks** are placeholders.

## Card colors on the Today page

The badge shows how urgent the patient is: **Critical**, **High** or **Watch**. Three card types have their own color, as in the design:

| Card | Color | Rule |
|---|---|---|
| Growth | green | Loyal patient (3 or more visits) visited 2 to 10 days ago. Needs a **Review link** in Settings |
| Upsell | blue | 3 or more visits this year, no membership, a visit is booked in the next 14 days. A talking point for staff ("Flag at check-in") |
| Recovery | pink | A patient reply that is a complaint |

Growth and Upsell are rule-based guesses: Zenoti gives no satisfaction score, so "loyal" means "many visits".

## Deploy

See `infra/README.md`. Short version: Terraform builds the cloud resources, a merge to `main` builds the images and deploys them to dev.

## Things you must know

**Verified here:** sync from a mock Zenoti, rules, Gemini drafts on Vertex AI with ADC, approve, send (mock), audit, replies and STOP, attribution, the UI on desktop and mobile widths, 61 tests, Terraform `validate`.

**Not verified:** anything in the real cloud (no `plan` or `apply` was run), real Zenoti, real Twilio and SendGrid, real Google sign-in.

**Zenoti assumptions** (from docs.zenoti.com; check with a real account):
- Appointment `status` on the center endpoint is assumed to use the same numbers as the guest endpoint (1 closed, -1 cancelled, -2 no-show). The docs do not say.
- The center appointment endpoint may return `price: null`. Then LTV and revenue are zero. You may need the sales report endpoint.
- Marketing consent comes from `receive_marketing_sms` and `receive_marketing_email`. Ask your lawyer if this is enough for TCPA.
- Zenoti allows 60 calls a minute per organization. A first sync of 2,000 patients takes about 30 minutes. The sync runs as a Cloud Run Job with a 1 hour limit.
- The sandbox URL is not in the docs. Set `ZENOTI_BASE_URL` when you get it.
- Phone numbers: US 10-digit numbers only.

**Compliance notes:** quiet hours use the clinic's time zone (9:00 to 21:00), not the patient's. Every SMS ends with "Reply STOP to opt out." A STOP reply is saved and a PMS sync cannot opt the patient back in. Have counsel review HIPAA (BAA with Google, Twilio, SendGrid) and TCPA before real patients receive messages.

**Not built (deferred in the MVP scope):** WhatsApp, automated voice calls, predictive churn models, Growth and Upsell note types, other PMS connectors (Connect buttons show "coming soon"), CSV upload.

**UI notes:** the CSS is copied from your demo file (`apps/web/app/design.css`). Additions for mobile (menu drawer), a Skip button, modals and empty/error states are in `extras.css`.
