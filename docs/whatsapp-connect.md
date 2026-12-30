# Connect WhatsApp (Meta Embedded Signup)

Each clinic connects its own WhatsApp number from **Settings > Connections > WhatsApp Business**. This page covers the
connection. Once connected, the clinic sends from this number (`whatsapp_send`; see "Channels" in the README): the owner
confirms what consent covers, Meta approves each message, and staff approve each card. Disconnecting stops the sending.
A platform admin can connect a clinic with keys instead (`/admin/whatsapp`); it is the same row, and the admin's choice wins.

## How it works

1. The owner clicks **Connect WhatsApp**. The browser opens Meta's Embedded Signup window (Facebook JS SDK).
2. Meta returns a short-lived `code` to the page, and the WhatsApp Business Account (WABA) id and phone number id in a
   `postMessage`. The browser sends all three to `POST /api/whatsapp/connect`.
3. The server exchanges the code for a business token **at once**, then asks Meta (a) whether this token was granted
   that WABA, (b) whether that phone number belongs to that WABA. The ids from the browser are never trusted.
4. A number or WABA that is live in another clinic is refused with one plain message that names nobody. The unique
   indexes on `whatsapp_accounts` settle two clinics racing for the same number.
5. Steps that follow, each safe to repeat: subscribe our app to the WABA, register the number (skipped for coexistence
   numbers). A row says `connected` only when every step worked. Otherwise it says `needs_attention` (with the failed
   step, and a PIN field when Meta asked for one) or `needs_reconnect`.
6. Meta calls `POST /webhooks/whatsapp/meta` (one URL for all clinics). Account status events change this row; patient messages, receipts,
   STOP and Meta's answers about templates go to the sending code.

| State | Meaning | Owner can |
|---|---|---|
| `unavailable` | No Meta settings on this server | nothing |
| `not_connected` | No live connection | Connect |
| `connecting` | A row exists, steps still running | wait |
| `connected` | Every step worked | Disconnect |
| `needs_attention` | A step failed (shown). The token is fine | Try again (with the PIN if asked), or Disconnect |
| `needs_reconnect` | Meta refuses the token or removed our access | Connect again (updates the same row) |

Before a row says `connected`, the server asks Meta once more whether the number may send (`health_status`). `BLOCKED`
means `needs_attention` (error `account_restricted`, step `check`); `LIMITED` still connects; an answer we cannot read
means `needs_attention` (`check_failed`). Disconnecting deletes the token but keeps the encrypted PIN, and a reconnect of
the same number by the same clinic reuses it (Meta remembers the PIN). Another number, or another clinic, gets its own.

Security: the token and the registration PIN are Fernet-encrypted (`SECRETS_KEY`) and no API returns them. Logs and
audit entries hold no token, PIN, number or webhook body. Connect, retry and disconnect need `team.manage` (owners).
Coexistence: we do not subscribe to, request or store chat history or contacts. `smb_message_echoes` (what the clinic
types on its phone) is shown in Messages, only for chats with patients we know.

## Settings

| Variable | Secret | Meaning |
|---|---|---|
| `WHATSAPP_CONNECT_MODE` | no | `meta` (default), `mock` (laptop only), `off` |
| `META_APP_ID` | no | App id of the Meta app |
| `META_ES_CONFIG_ID` | no | Embedded Signup configuration id |
| `META_APP_SECRET` | **yes** | Exchanges the code, signs webhooks (`X-Hub-Signature-256`) |
| `META_WEBHOOK_VERIFY_TOKEN` | **yes** | A long random string, also typed into the Meta app's webhook settings |
| `META_GRAPH_VERSION` | no | Default `v27.0`. Connecting and sending both use it |

With any of the first four empty, the app starts normally and the card says "WhatsApp is not available yet".
Terraform keeps the two secrets in Secret Manager (`TF_VAR_meta_app_secret`, `TF_VAR_meta_webhook_verify_token` from the
GitHub secrets `META_APP_SECRET` and `META_WEBHOOK_VERIFY_TOKEN`; the id and config id come from the GitHub variables
`META_APP_ID` and `META_ES_CONFIG_ID`). A secret that was never set is stored as the word `unset`, and the code
treats that as empty.

## Try it on a laptop (no Meta app)

1. In `.env` set `WHATSAPP_CONNECT_MODE=mock`. `docker compose up -d --build`, then `docker compose --profile tools run --rm migrate`.
2. Sign in as owner, open Settings > Connections > WhatsApp Business > Connect. The pretend Meta window offers
   scenarios: works, webhook step fails once, registration fails once, number has its own PIN (`123456`), code
   expired, no access, number not on the account, token refused, window closed.
3. Webhooks are signed for real. In mock mode the app secret is `mock-app-secret` and the verify token
   `mock-verify-token` unless you set your own:
   ```
   BODY='{"object":"whatsapp_business_account","entry":[{"id":"mock-waba-1","changes":[{"field":"account_update","value":{"event":"PARTNER_REMOVED"}}]}]}'
   SIG=$(printf %s "$BODY" | openssl dgst -sha256 -hmac mock-app-secret | awk '{print $2}')
   curl -X POST localhost:8000/webhooks/whatsapp/meta -H "x-hub-signature-256: sha256=$SIG" -d "$BODY"
   ```
   The card then shows "Needs reconnect".
4. Mock mode is refused at start-up unless `ENV=local`, and the mock signing secret is never used elsewhere.

## Before real use: checklist

Everything below came from search summaries of Meta's pages, or from memory. None of it was run against Meta. Check each
item against the live docs and with a real test business before turning `meta` mode on for a clinic.

**Meta app and account**
- [ ] The app is a Tech Provider (and Business Verification is done). Coexistence needs Tech Provider or Solution Partner.
- [ ] App Review passed for advanced access to `whatsapp_business_management` and `whatsapp_business_messaging`.
- [ ] The Embedded Signup configuration (Facebook Login for Business) exists and its id is in `META_ES_CONFIG_ID`.
- [ ] Our web domain is in the app's Allowed Domains and Valid OAuth Redirect URIs (HTTPS). Without it Meta returns no code.
- [ ] Webhook callback URL is `<PUBLIC_BASE_URL>/webhooks/whatsapp/meta`, with the verify token. Subscribed fields: `messages`, `smb_message_echoes`, `message_template_status_update`, `user_preferences`, `account_update`. The `history`, `smb_app_state_sync` fields are **not**.
- [ ] `META_GRAPH_VERSION` is still a supported version. The Embedded Signup version (v4 or v5) is the one chosen in the configuration.

**Browser side** (`apps/web/components/whatsapp-connect.tsx`)
- [ ] Event names and payload: `FINISH`, `FINISH_WHATSAPP_BUSINESS_APP_ONBOARDING`, `CANCEL`, `ERROR`, and that `data` holds `waba_id` and `phone_number_id`. `sessionInfoVersion: "3"` is still right.
- [ ] Pre-filling the number: we send `extras.setup.business.phone = {code, number}`. Confirm the field name and that Meta uses it for the number.
- [ ] Coexistence: `extras.featureType = "whatsapp_business_app_onboarding"` and the finish event name. Confirm how history and contact sharing is declined (we never request it) and that onboarding works without it.
- [ ] The code is returned only when the customer clicks Finish. Our 20 second wait for the ids after the code is long enough.
- [ ] The Content Security Policy (if one is added) allows `connect.facebook.net` and Meta's frames.

**Server side** (`apps/api/app/modules/whatsapp_connect/meta.py`)
- [ ] Code exchange: `GET /oauth/access_token` with `client_id`, `client_secret`, `code` and **no** `redirect_uri`. Code lifetime (about 30 seconds). The wording we use to tell "expired" from "invalid" (the error message contains "expired" or "used").
- [ ] `debug_token`: that `granular_scopes[].target_ids` lists the WABA ids for the two WhatsApp scopes, and that the app token (`app_id|app_secret`) may call it.
- [ ] `GET /{waba}/phone_numbers?fields=id,display_phone_number,verified_name` lists every number of that WABA (we read the first 100).
- [ ] `GET /{waba}?fields=owner_business_info` returns the business portfolio id (optional: we store nothing if it fails).
- [ ] `POST /{waba}/subscribed_apps` without a callback override, and `DELETE` on disconnect.
- [ ] `POST /{phone}/register` with `messaging_product` and a 6-digit `pin`. Error code `133005` means "PIN mismatch" (we ask the owner for the PIN). Meta is phasing out the PIN for some numbers: check that a random PIN is still accepted, and the 72 hour registration rate limit.
- [ ] Token life: it is set by the Facebook Login for Business configuration in the Meta app. Choose a token that does not expire if Meta offers it; with a 60-day token every clinic has to sign in again about every 60 days. We read `expires_at` from `debug_token` at connect (we take `0` as "does not end"), let the owner renew from 14 days before the end, and treat code `190` as `needs_reconnect`.
- [ ] A clinic connected before the end date was saved has none: the first `190` marks it, or it is filled in at the next sign-in.
- [ ] Delivery receipts return the `biz_opaque_callback_data` we send with a message. We use it to settle a message Meta did not answer in time. Check it on one real send.
- [ ] Webhook events in `account_update`: `PARTNER_REMOVED`, `PARTNER_APP_UNINSTALLED`, `ACCOUNT_DELETED` (we set needs reconnect), `DISABLED_UPDATE`, `ACCOUNT_VIOLATION`, `ACCOUNT_RESTRICTION` (we set needs attention).
- [ ] Where the account id sits: partner events carry it in `value.waba_info.waba_id` (and `entry[].id` is then *not* the account); the others carry no `waba_info` and `entry[].id` is the account. We read `waba_info.waba_id` first, then `entry[].id`.
- [ ] `DISABLED_UPDATE` carries `ban_info.waba_ban_state` (`DISABLE`, `SCHEDULE_FOR_DISABLE`, `REINSTATE`). `REINSTATE` is a lifting, not a restriction. `ACCOUNT_RESTRICTION` with an empty `restriction_info` is also treated as lifted (this one is from a third-party reference, not Meta's page).
- [ ] `GET /{phone_number_id}?fields=health_status` returns `health_status.can_send_message` of `AVAILABLE`, `LIMITED` or `BLOCKED`. Check on a real number that a freshly onboarded one is not `BLOCKED` for a harmless reason (that would show "Almost connected"). Confirm the names, that `entry[].id` is the WABA id, and find any event or deauthorize callback that tells us a token was revoked.
- [ ] `X-Hub-Signature-256` is `sha256=` plus the HMAC-SHA256 of the raw body keyed with the app secret, and Meta retries a non-200 answer.

**Operations**
- [ ] The API's public URL reaches `/webhooks/whatsapp/meta` (it is on the API service, not behind the web app's cookie sign-in).
- [ ] The worker has `META_APP_ID` too: it does the sending.
