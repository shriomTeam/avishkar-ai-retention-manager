# Avishkar AI Retention Manager

A web application for medical spas. It reads patient data from the spa's booking system (PMS), finds patients who are at risk or dormant, picks a message template that was approved for the clinic, fills in the patient's details with its own code, and lets staff approve it. No patient data is sent to an AI (see "Message templates"). After approval, the system sends the SMS or email and tracks the result.

The design comes from `inputs/avishkar-full-demo.html` (UI) and `inputs/retention-manager-mvp-straight.html` (architecture).

## Booking attribution

A booking counts when it was made within 30 days after our message or call (Settings, "Count bookings made within"), the visit is not before it, and no upcoming appointment was already on file. Cancelled and no-show appointments and demo-mode sends do not count. A booking dated the day of the send, with no time, counts. Appointments with no booking date are never counted: Reports lists them apart as possible bookings. Credited bookings are recalculated after every sync, file upload and webhook.

To recalculate by hand (preview only; add `-e ATTRIBUTION_APPLY=1` to save):

```
docker compose run --rm -e APP_MODE=job -e JOB=attribution api python -m app.entrypoint
```

## Patient data requests (GDPR)

An owner can **download** what is held about one patient from the patient page, as a JSON file: details, appointments, purchases, packages, do-not-contact entries, messages, cards, follow-up cycles and their activity log. Staff are not named in it. The download is logged.

An owner can anonymise a patient from the patient page. It cannot be undone. Name, email, phone, gender, message texts, drafts, call notes and source IDs are removed, open cards are withdrawn and the patient is blocked from contact. Visit dates, services, amounts, statuses and channels stay under the same internal id, so reports do not change. Records that share the email or phone are listed with their contact details for the owner to tick; those with the same name and no differing email or phone are ticked already. The clinic's stored webhook payloads and cached translations are cleared, and so is message wording staff had shared with the platform.

To stop a later file or sync bringing the person back, keyed hashes of their source ID, name, email and phone are kept (`erased_identities`). A row matching the ID, or the name with the email or phone, is skipped. A row matching only the email or phone is imported as do not contact. In a file with no client ID column the ID is made from the email or phone, so it counts only if the name does not differ: the same person under another spelling is then imported as do not contact. The hashes use `SECRETS_KEY`: changing that key ends the matching. They are still personal data, so have the legal basis for keeping them confirmed.

Not covered: database backups, copies held by Twilio, SendGrid or the booking platform, exports already downloaded and application logs. Audit entries hold patient ids only; the name is looked up when the log is shown. Every deploy runs `scrub-log-names` afterwards, for entries the previous version wrote while it was still running.

## Reports

**Monthly report** (Reports page): grouped by the month of the message or call, in the clinic's time zone. Contacted means a text or email sent or delivered, or a call where the patient was reached. Estimated revenue uses the appointment price, then the catalog price, else the booking is counted as "no price". Visit-day sales are sales to the same patient on the day of the visit. The two are never added. A month is "still updating" until the attribution window after its last day has closed.

**WhatsApp cost**: when a message with channel `whatsapp` is delivered, the clinic's rate for its country and category is stored on it; without one it is unpriced. No rates are built in.

A made-up clinic with known figures, for checking by hand (local only):

```
docker compose run --rm -e APP_MODE=job -e JOB=sample-reports api python -m app.entrypoint
```

## How the system works

```
Zenoti (or mock) ──► sync job ──► patients DB ──► rules job ──► actions (pending_ai)
                                                                    │ Cloud Tasks (card queue)
                                                                    ▼
                                              worker: picks and fills a template ──► awaiting_approval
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
| `tenancy` | Clinics, users, roles and permissions, Google sign-in, team and settings |
| `audit` | Append-only audit log, CSV and PDF export |
| `connectors` | Platform registry (all roadmap platforms), the three pipe contracts, Zenoti pipes. Connections page |
| `patients` | Canonical tables: patients, appointments, packages, sales, staff, services, inventory |
| `sync` | Ingestion layer: runs API poll, webhook and CSV pipes through one normalizer into `patients` |
| `rules` | Risk score, at-risk and dormant lists, creates actions |
| `ai_agent` | Gemini: template drafts for a category, import columns, service intervals. Never patient data |
| `templates` | Each clinic's own messages, managed in the admin panel: criteria, approval, selection, filling the slots |
| `actions` | Approve, edit, skip, call tasks, transactional outbox |
| `outreach` | Consent checks, SMS and email sending, replies, delivery status |
| `webhooks` | Twilio and SendGrid callbacks (signature checked) |
| `reports` | Attribution of bookings to outreach, Reports page |
| `nurture` | Treatment-cycle journeys from any client export: thank-you, due reminder, follow-up, call task |

**Rule:** a module uses another module only through its `__init__.py`. A test (`tests/test_architecture.py`) fails if code reaches inside another module. `app/orchestration.py` is the only place that wires several modules into one workflow.

Other folders: `apps/web` (Next.js), `apps/mock-zenoti` (fake Zenoti server for local tests), `apps/sms-simulator` (a local chat page that plays the patient, see its README), `infra` (Terraform), `.github/workflows` (CI/CD).

## Ingestion layer (platform integrations)

Follows the Platform Integration Roadmap: three pipes, one normalizer, one canonical data model.

```
ApiPoller (pull) ───────┐
WebhookReceiver (push) ─┼──► CanonicalEvent ──► Normalizer (sync) ──► canonical tables (patients)
CsvIngestor (file) ─────┘
```

- Contracts and canonical shapes: `apps/api/app/modules/connectors/base.py`. Shared HTTP retry and rate limit: `http.py`. Webhook signature and dedupe: `webhook_base.py`. Generic CSV columns: `csv_ingest.py`.
- **Registry** (`connectors/registry.py`): one entry per platform with tier, auth, pipes and credential fields. Adding a platform = write its pipe classes and point the entry at them. Nothing else changes.
- **Zenoti** (built, all three pipes): guests, appointments, packages, memberships, sales (accrual report), staff, services, stock. Webhooks land on `POST /webhooks/pms/<token>`; the owner copies the URL from Connections → Zenoti. CSV backfill from the same dialog.
- **Other platforms**: listed with tier and pipes, shown as "coming soon" until their pipes are built. Plain CSV upload works for any clinic now. It also reads Excel `.xlsx` files (even renamed to `.csv`) and French exports: `;` separators, accents, day-first dates, comma decimals, separate date and time columns and Oui/Non for "Venu". The result messages follow the language chosen in the app.
- Webhook deliveries are stored in `ingest_events` (dedupe on the platform's event id, replay of failed events with `POST /api/connections/<id>/webhook/replay`).
- Revenue: when a patient has invoices, LTV and spend come from sales, not appointment list prices.

### Try all three pipes with the mock Zenoti data

The mock Zenoti server (`apps/mock-zenoti`) serves one dataset through every pipe. Its ids stay the same across restarts, so the pipes merge into the same patients instead of making copies.

- **API:** run the sync job (below) or press **Sync now** in Connections → Zenoti.
- **CSV:** download the mock's Zenoti-style exports and upload them in Connections → Zenoti → *Import a Zenoti CSV export*. Upload clients first, then appointments, then sales.

```bash
for f in guests appointments sales; do curl -s -o "$f.csv" "http://localhost:9000/mock/exports/$f.csv"; done
```

- **Webhooks:** copy the webhook URL from Connections → Zenoti. The token is the last part of the URL. Then let the mock send events. Scenarios: `new_guest`, `new_booking`, `checkout` (visit completed and invoice closed), `cancel`, `all`. Each one also changes the mock's data, so a later API sync agrees with what the webhook said.

```bash
curl -s -X POST http://localhost:9000/mock/webhooks/fire -H 'content-type: application/json' -d '{"token":"PASTE_TOKEN","scenario":"all"}'
```

## Run it on your computer

You need Docker and `gcloud auth application-default login` (for Gemini; not needed with `AI_ENABLED=false`).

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

The cards have no message until templates are approved: sign in to http://localhost:3000/admin as `admin@radiance.test`, open the message templates of the clinic, press **Add starter messages** and approve them under **Waiting for approval**. Waiting cards fill in as you approve.

To fill At-risk, Dormant and Reports with test data, run the local-only demo job after a sync. It writes eight weeks of past outreach (sent messages, replies, skips) right before real bookings in the mock data, so the normal attribution code fills Reports. Then it runs the rules job and adds two weeks of risk snapshots. Running it again replaces the demo rows. Nothing is sent.

```bash
docker compose run --rm -e APP_MODE=job -e JOB=demo api python -m app.entrypoint
```

No Gemini credentials? Start the API and worker with `AI_ENABLED=false docker compose up -d api worker`: everything works except **Draft with AI** on a criteria page. SMS and email are mock providers: they write to the log and database, and send nothing.

Run the tests (unit, integration and migration):

```bash
docker compose run --rm --build test
```

## What a clinic owner can do in the app

- **Team:** add people by Google email, change roles, remove people (they lose access at once). A clinic always keeps at least one owner.
  **Owner** can do everything. **Front desk** can see patients, approve, send and reply to one patient at a time, mark
  "do not contact", and read reports and the activity log. It cannot send in bulk or download the log. An owner can also
  make **their own roles** by ticking permissions (`app/core/permissions.py`). Downloading or anonymising a patient's data and setting WhatsApp rates are for owners only. The monthly report and WhatsApp cost need the reports permission; correcting a reply's sentiment or a booking channel needs the permission to send. Only owners manage the team and roles, so
  a custom role can never give itself more rights. Every API route has a permission; `tests/test_permissions.py` fails
  if a new route has none.
- **Two-step sign-in:** with `MFA_REQUIRED=true`, a Google sign-in also needs a code from an authenticator app
  (clinic, platform admin and monitor). Set-up steps: [infra/README.md](infra/README.md).
- **Sign-in sessions:** you are signed out after 15 minutes with no input (`SESSION_IDLE_MINUTES`), and after 12 hours in
  any case. Pages that refresh by themselves do not count as input. Log out ends the session on the server.
- **Settings:** clinic name, time zone, SMS number, booking link, BAA date, and the four rule limits (dormant days, new actions a day, patients in Today, messages for each patient in 7 days; messages sent together from one card or one campaign count as one, answers to a patient who wrote do not count).
  **Dormant after (days)** also decides who reaches Today: a patient whose last visit is more recent than that is never on the list, whatever they score. Changing it takes effect on the next page load.
- **Connections:** connect Zenoti, see sync status (running, last sync, errors, counts), press **Sync now**.
- A new **clinic** is still created by an Avishkar admin with the `bootstrap` job (see `infra/README.md`).

## Platform admin (`/admin`)

You (the Avishkar team) create clinics here. Clinic staff cannot open it.

1. Put your Google email in `PLATFORM_ADMIN_EMAILS` (`.env` locally, `platform_admin_emails` in `infra/envs/dev/us/terraform.tfvars` in the cloud). Local dev login uses `admin@radiance.test` when `AUTH_MODE=dev`.
2. Open `/admin` and sign in. It has its own cookie and its own sign-in, separate from the clinic app.
3. Click **Create clinic**. Enter the clinic name, time zone, optional SMS number and the owner's Google email.
4. The owner opens `/login`, signs in with that Google email and starts setup: Connections (Zenoti), Settings, Team.

One email belongs to one clinic. Removing an email from `PLATFORM_ADMIN_EMAILS` ends that admin's access on the next request.

### Avishkar access to a clinic

The Avishkar team can work inside a clinic without being part of it. **Avishkar access** on `/admin` holds the
people who may do that; the clinic's row has the switch and the way in.

- **The people.** Add a Google email under **Avishkar access**. They can then sign in to `/admin` without a deploy,
  and open any clinic that is switched on. **Switch off** keeps the row but ends the access; **Remove** deletes it.
  `PLATFORM_ADMIN_EMAILS` is still the deploy's own list, shown alongside; only an email on *that* list can change
  who has access or flip a clinic's switch, so nobody added in the screen can widen their own reach.
- **The way in.** **Open clinic** on the clinic's row starts a clinic session for that person and drops them in the
  workspace, with an owner's permissions and a banner saying they are there as Avishkar support.
- **They are never in the clinic's team.** A platform person has no row in `users`, and Settings › Team lists that
  clinic's users, so they cannot appear there — not to the owner, and not to themselves. The clinic's own people are
  listed as before. `tests/test_platform_access.py` holds that guarantee.
- **The clinic's switch.** **Switch off** on a clinic's row shuts every Avishkar person out of it, whoever is on the
  list. It starts on, because the list is what gates access and it starts empty. The clinic does not see the switch.
- **One clinic session per browser.** A support session uses the same cookie as an ordinary clinic sign-in, so
  opening a clinic replaces a clinic session you already had in that browser, and signing in as clinic staff
  replaces the support one. Use a second profile or a private window to hold both at once.

### Record of access (who looked, not only who changed)

The audit log answers "what happened to this clinic" and records **changes**. It does not record that someone
*opened* a patient's record — and for an access review that is the question. So reads are recorded too, in
`retention.access_log`, for the clinic's own staff and for Avishkar alike.

Two screens read the one table, because "who saw this patient" should be one query and not a join across two logs:

| | Settings › **Record of access** | `/admin/access-log` |
|---|---|---|
| Who reads it | the clinic, with `audit.view` | admins on the deploy's own list |
| What it shows | that clinic's rows, staff and Avishkar | Avishkar's rows, across every clinic |
| Patient | name, looked up for display | id only |

**What is recorded.** One row per request, at the permission guard in `app/core/security.py`, when the route's
permission reaches patient data — `permissions.TOUCHES_PATIENTS`, derived from `IMPLIES` rather than listed, so
adding to that table keeps the record honest without anyone remembering this. Settings, reports and connections
carry no patient data and are left out, as is housekeeping the app polls by itself (`NOT_ACCESS`).

**Repeated reads collapse.** A page that reloads itself is not a new act of looking, and Today polls every three
seconds while a draft is being written. A read of the same record by the same person inside `REPEAT_WINDOW`
(5 minutes) adds no row — the row already there says they were in it. **A change is always written**, because each
one is its own act. So the record is not request-by-request, and is not meant to be: successive windows still show
how long someone stayed.

**Written in the same transaction as the request**, so it records what actually happened — a request that failed
rolls its row back with the work it did not do. The trade-off: an attempt that was *refused* leaves no row.

**No foreign key** to tenants or users, so the record outlives a deleted clinic and a removed member of staff, and
keeps the clinic's name as it was.

**Still open.** Nothing deletes these rows. Decide a retention period before this handles real patients: HIPAA's own
documentation retention is six years, and the record is itself personal data under GDPR, so it needs a basis and a
limit of its own.

## Message templates (admin, one set per clinic)

Every text and email a clinic sends comes from templates approved for that clinic, or is typed by its own staff. A platform
admin manages them: open `/admin` and follow the link in the clinic's row (`/admin/clinics/{id}/templates`). Each clinic has
its own criteria, messages and AI requests (`tenant_id` on every table); nothing is shared between clinics, and the clinic
app has no page for them. Every change is in the clinic's audit log. Messages are in the clinic's language.

- **Who approves what.** The admin approves the wording once, per template. The clinic's people then approve, change, swap or
  skip the finished message on each patient card (Today and Nurture). Nothing is sent without that. Templates that clinic
  owners approved before this moved to admin stay in use: the card and the admin page then say the clinic approved them.
- **Feedback.** What they do is kept against the template (`message_feedback`): approved as written, changed first (with an
  optional reason), or swapped for another. A skip is not kept there. The admin sees the counts on each message, and the reasons under
  **Feedback from the clinic**. The changed wording is stored there only when staff tick **Share my new text with Avishkar**
  (off by default); then **Use this wording** saves it as a new version to approve. `actions.without_details` first puts the
  places back (`{first_name}`...) and takes out the patient's name, email addresses, long numbers and every link that is not exactly the
  clinic's own booking or review link. It cannot find a
  misspelled name or health details, which is why sharing is a choice. A text marked as personal is never stored there, also
  when the card is approved again after a failed send. Feedback never goes to the AI.
- **No patient data goes to an AI.** `ai_agent.draft_templates` takes one closed type (`TemplateSpec`: purpose, channel,
  language, category or treatment, time since the visit, number of visits, missed the last appointment, slots). There is no free text in it, an
  unknown field raises, and each request is stored and shown on the page. `tests/test_no_patient_data_to_ai.py` runs the
  app with a fake AI and fails if a name, phone, email, note or clinic name reaches it.
  `AI_PATIENT_DATA_ALLOWED` is off: while it is, the AI writes no replies, auto-replies or on-screen translations.
- **Criteria first, then messages.** Criteria (`template_criteria`) say why we write and which patients it is for: any mix
  of treatment, time since the visit, number of visits, total spent, who saw them, when they usually come, gender and a missed
  last appointment. The page counts the patients who fit. Each criteria has its own page, with messages per channel and language, written by hand or drafted
  with AI.
- **The clinic's own services, categories and staff** come from its visits and price list (`service.own_names`), so every clinic
  has its own choices. A segment key holds an id for such a name (`segments.own_id`). The AI is never told the name, nor
  gender, amounts or visit times: it gets our fixed kind of treatment (`segments.TREATMENTS`) instead.
- **Every AI step is shown.** The request is prepared and shown first (`/criteria/{id}/generate`), then sent once
  (`/jobs/{id}/run`). The page shows what the AI was told, the fixed rules it gets, every version it wrote, and which ones
  our checks dropped and why. Patient cards say how their message was made: the criteria that matched, where the
  wording comes from and the details our code put in.
- **A new clinic** has no messages, so its cards stay empty until an admin adds the starters and approves them.
- **Limits.** 6 live versions of one message, and 50 AI requests a day for one clinic.
- **Approval.** Starters, AI drafts and texts written by hand wait under **Waiting for approval** and on their criteria's
  page. Only an approved message is used. An edit makes a new version to approve; the old one stays in use until then.
  "Stop using" takes a message off every card that is not sent.
- **Choice.** Of the messages whose criteria the patient meets (`segments.fits`) and whose slots we can all fill, the most
  specific wins (`segments.rank`): the clinic's own service first, then its own category, our kind of treatment, our category,
  and then the other conditions; "any patient" is the fallback. A win-back text is not repeated to a patient
  for 18 months.
- **Slots** (`{first_name}`, `{treatment_name}`...) are filled by our own code. Injectables, medical and unknown treatments are
  never named: they read "treatment". `{service_name}` is the clinic's own name for a service, for messages written by hand.
- **No template fits:** the card says so. Staff write their own text or call.
- **Before sending**, the worker checks again: consent, a new booking, "do not contact", an approved template, no empty
  slot, no medicine name.

## Channels: SMS, WhatsApp and email sending

Only **sending** is set up. Replies, STOP handling and delivery status webhooks are built in code but not turned on yet.

- **SMS (Twilio), Connections → SMS → Configure.** The owner picks the clinic's sending number: use a free number from the shared Twilio account, or search by area code and **buy** one (the app shows Twilio's monthly price and asks for confirmation first; it never buys by accident). Clinics see only numbers whose Twilio name starts with `retention` (set `TWILIO_POOL_PREFIX=*` to show all). Set `TWILIO_MESSAGING_SERVICE_SID` if new numbers must join your A2P 10DLC Messaging Service.
- **Email (SendGrid), Connections → Email → Configure.** The owner sets the from name, the from address (checked against your verified SendGrid domains) and the postal address. Emails are blocked until the postal address is set (CAN-SPAM). "Send test email to me" sends one sample to the owner.
- **WhatsApp: which provider.** Each clinic has its own provider: Meta's API, Twilio, or test mode. An owner who finishes **Connect WhatsApp** (Settings → Connections, see `docs/whatsapp-connect.md`) sends through Meta from that number. A platform admin can choose another provider or enter keys in `/admin/whatsapp`, and that choice wins. Any other clinic uses `WHATSAPP_PROVIDER` (`mock` or `twilio`). Both ways use the same account row (`whatsapp_accounts`), so there is one state per clinic. After a change, the clinic's messages are sent to Meta for approval again for the new account, and cards offer WhatsApp once they are approved. To add a provider, see `apps/api/app/modules/whatsapp_send/base.py`.
- **WhatsApp through Meta (Cloud API), `/admin/whatsapp`.** For a clinic that does not use Connect WhatsApp. Clinic keys are stored encrypted with `SECRETS_KEY`; if it changes, enter them again. The Meta app comes from the server's `META_APP_ID`, `META_APP_SECRET` and `META_WEBHOOK_VERIFY_TOKEN` when all three are set (then skip step 1); otherwise an admin saves it on this page.
  1. In [Meta for Developers](https://developers.facebook.com/apps) create an app with the WhatsApp use case. Copy its app ID and app secret (App settings → Basic) into the admin page.
  2. In the Meta app, WhatsApp → Configuration → Webhook: enter the callback URL and verify token the admin page shows, and subscribe to the fields it lists. This needs a public https address. On a laptop, open a tunnel to port 8000 and start the stack with `PUBLIC_BASE_URL` set to its address.
  3. For the clinic, enter the WhatsApp Business Account ID, the phone number ID (WhatsApp → API Setup) and an access token with `whatsapp_business_messaging` and `whatsapp_business_management`. The token on the API Setup page ends within a day. For lasting use, make one for a system user in Meta's Business settings.
  4. "Send test" sends a message Meta already approved. With Meta's free test number, first add the receiving phone in the Meta app: WhatsApp → API Setup → To.
  - Messages the clinic types in the WhatsApp Business app on its own phone show up in Messages when the number is shared with the app. Only chats with known patients are kept. Those messages do not count toward the weekly limit, and the app cannot hold them back for STOP or quiet hours.
- **WhatsApp through Twilio, Connections → WhatsApp → Connect.** For clinics on Twilio (it uses the same Twilio keys; in test mode every message counts as approved and nothing is delivered). To go live:
  1. Register the clinic's number as a WhatsApp sender in Twilio, and set its incoming-message URL to `<API>/webhooks/twilio/sms`. Without it replies and STOP do not arrive.
  2. The owner enters the number in Connections, and confirms whether text consent covers WhatsApp (see consent below).
  3. In `/admin`, add and approve WhatsApp messages. The app sends each one to Meta and reads the answer every few minutes; only wording that Meta approved is offered on cards. They can be written and approved before the clinic has a WhatsApp number: they wait, and go to Meta within a few minutes after it is connected. Staff cannot edit it, but can pick another message or answer freely for 24 hours after the patient wrote.
- **WhatsApp, with every provider:**
  - **Consent.** A patient says yes to WhatsApp itself by a `WhatsApp consent` column in an imported file (yes / no; a blank keeps what we know), when staff record it under Permission on the patient (who, when and how is kept), or by sending START. A "no" always counts, and only the patient can undo a STOP. An owner can confirm that text consent covers patients nobody asked. That never applies in France: not to a clinic in the `Europe/Paris` time zone, and not to a `+33` number.
  - **No clear answer.** When Meta or Twilio does not answer after the message left, it is marked "not confirmed" and never sent again, because the patient may have it. It counts toward the weekly limit. With Meta a later receipt settles it. Texts work the same way. Only a message that surely did not leave (no connection, a rate limit) is tried again.
  - **Access token.** When Meta refuses the token (error 190) or it ends, the clinic shows "needs reconnect" and nothing more is sent until somebody connects again. From 14 days before the end the owner can renew it in Connections.
  - **US numbers.** Meta does not deliver marketing messages to them (Twilio error 63049), so they are left out, by area code. Canada and the Caribbean are not.
  - **Category.** The thank-you after a visit is sent to Meta as `utility`, everything else as `marketing`. Meta decides; its answer is saved with the message and used for the cost.
  - Bulk campaigns do not use WhatsApp.
- **Phone call tasks** have no settings.

## Nurture (treatment-cycle reminders)

The Nurture page (Daily → Nurture) keeps every client on their treatment cycle. It is for clinics whose booking
software has no API (Planity, Fresha, a spreadsheet): the owner uploads an export.

1. **One upload for every page.** Settings → Connections, Dormant patients and Nurture open the same upload
   (`POST /api/connections/csv/{provider}`, wired in `orchestration.import_client_file`). The file's clients and visits
   are saved once; then patients are labelled at once (dormant, at risk; no cards are created) and Nurture learns the
   services and rebuilds every client's cycle. Known column names are read first (French and English, any sheet of an
   .xlsx). When they find no visit date in an "any other file" upload, Nurture's column matching (by name and values,
   the AI's when it is on, which sees the column names only, never a cell) looks at the file before anything is saved, so a visits
   file is never saved as a bare client list. Dates can be ISO, day first or month first (a date such as 12/25 or 25/12
   anywhere in the file, last-visit columns included, settles the order); "Venu: Oui / Non" becomes attended or
   no-show, and a blank "Venu" on a past appointment is not counted as a visit; +33 and 06… phone numbers are kept.
   Titles in a full-name column ("Elsa Mme Konan") are dropped, and Planity's "Categorie prestation" is kept on each
   visit: it names the treatment in Nurture.
2. **Services and intervals.** Each service gets the days until the next session, a group (services that share one
   reminder) and an add-on flag ("Option …" never gets its own reminder). The AI suggests them; keyword rules are the
   backup; staff can change any of them.
3. **Workflow.** A list of steps the owner edits on the Workflow tab. Each step has a name, a time (days after the
   visit, before the due date or after it), a type (a text or email, or a call task for the front desk), optional
   notes for a call, and on/off; at most 10 steps. The default: a thank-you 1 day after every visit, a reminder
   7 days before the due date, a follow-up 7 days after it, a call task 21 days after it. A booking stops the steps
   tied to the due date; a new visit starts a new cycle. A client leaves the cycle when they count as dormant, with the
   same rule as the rest of the app: Settings → "Dormant after" days without a visit, or 1.5 × the treatment's
   interval if longer, but never before the last step. "At most N new cards a day" (default 30) spreads the work after
   a big import. Saving refuses two due-date steps on the same day.
4. **Steps are cards.** Each step is an action with a message from an approved template in the clinic language,
   edited and approved on the Nurture cards (the same sticky notes as Today, but they stay on the Nurture page and never
   appear in Today) and sent with the usual consent, quiet-hour and 7-day checks. Never two
   messages within 3 days. Clients without consent for texts or emails get the first call step instead of messages
   (nothing, if there is no call step). The daily rules job creates the steps; **Find who to contact today** does it
   at once.

Consent: a Planity export has no marketing-consent column. The upload asks the owner to confirm that the clients agreed
to receive messages; the tick applies to new clients on each channel the file has no consent column for, never undoes
a STOP or an unsubscribe, and known clients keep what they had. Without it, new clients get calls only.

## Card colors on the Today page

The badge shows how urgent the patient is: **Critical**, **High** or **Watch**. Three card types have their own color, as in the design:

| Card | Color | Rule |
|---|---|---|
| Growth | green | Loyal patient (3 or more visits) visited 2 to 10 days ago. Needs a **Review link** in Settings |
| Upsell | blue | 3 or more visits this year, no membership, a visit is booked in the next 14 days. A talking point for staff ("Flag at check-in") |
| Recovery | pink | A patient reply that is a complaint |

Growth and Upsell are rule-based guesses: Zenoti gives no satisfaction score, so "loyal" means "many visits".

## Deploy

See `infra/README.md`. Short version: Terraform builds the cloud resources, a merge to `main` releases to dev after your approval, and "Prod release" (manual) releases to prod.

Health, alerts and the team dashboard are a separate service in `apps/monitor` (see its README).

## Things you must know

**Verified here:** sync from a mock Zenoti, rules, template review and selection, approve, send (mock), audit, replies and STOP, attribution, the UI on desktop and mobile widths, the test suite, Terraform `validate`.

**Not verified:** anything in the real cloud (no `plan` or `apply` was run), real Zenoti, real Twilio and SendGrid, real Google sign-in.

**Zenoti assumptions** (from docs.zenoti.com; check with a real account):
- Appointment `status` on the center endpoint is assumed to use the same numbers as the guest endpoint (1 closed, -1 cancelled, -2 no-show). The docs do not say.
- The center appointment endpoint may return `price: null`. Revenue now comes from the sales accrual report (`POST /v1/reports/sales/accrual_basis/flat_file`). Its docs disagree on the body (`start_date`/`end_date` vs `invoice_date`); we send `start_date`/`end_date`. If it fails, the sync still finishes and shows a warning.
- Webhooks need the Zenoti API package (the clinic asks its CSM). Only `Invoice.Closed` is a confirmed event name; we match others on the resource word (Guest, Appointment, AppointmentGroup, Employee, GuestPackage, GuestMembership). Zenoti signs webhooks but does not document the header; the secret URL token protects the endpoint until it is known.
- Marketing consent comes from `receive_marketing_sms` and `receive_marketing_email`. Ask your lawyer if this is enough for TCPA.
- Zenoti allows 60 calls a minute per organization. A first sync of 2,000 patients takes about 30 minutes. The sync runs as a Cloud Run Job with a 1 hour limit.
- The sandbox URL is not in the docs. Set `ZENOTI_BASE_URL` when you get it.
- Phone numbers: US 10-digit numbers, numbers written with a country code (`+33 7 50 19 92 97`) and French local numbers (`07 50 19 92 97`). Anything else is left empty.

**Compliance notes:** quiet hours use the clinic's time zone (9:00 to 21:00), not the patient's. Every SMS ends with "Reply STOP to opt out." A STOP reply is saved and a PMS sync cannot opt the patient back in. Have counsel review HIPAA (BAA with Google, Twilio, SendGrid) and TCPA before real patients receive messages.

**Not built (deferred in the MVP scope):** WhatsApp in bulk campaigns, automated voice calls, predictive churn models, Growth and Upsell note types, pipes for platforms other than Zenoti (the registry and contracts are ready; Connect shows "coming soon").

**UI notes:** the CSS is copied from your demo file (`apps/web/app/design.css`). Additions for mobile (menu drawer), a Skip button, modals and empty/error states are in `extras.css`.
