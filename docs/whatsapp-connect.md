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
5. Steps that follow, each safe to repeat: subscribe our app to the WABA **and have Meta send its messages to this
   site** (see "Two sites, one Meta app"), register the number. A row says `connected` only when every step worked. Otherwise it says `needs_attention` (with the failed
   step, and a PIN field when Meta asked for one) or `needs_reconnect`.
6. Meta calls `POST /webhooks/whatsapp/meta`. Patient messages, receipts and STOP go to the sending code. Account
   status events and Meta's answers about templates arrive only at the app's own callback URL (see below).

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
Coexistence (a number that stays in the WhatsApp Business app) is **not offered yet**: Meta
[requires a contacts and history sync within 24 hours](https://developers.facebook.com/documentation/business-messaging/whatsapp/embedded-signup/onboarding-business-app-users/),
which we do not do. The screen has no checkbox, and the API refuses it.

## Two sites, one Meta app

Each region has its own site and database, but a Meta app has one callback URL (the US site's). So each site sets a
[webhook override](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/override/)
(`override_callback_uri`) on every account it connects, pointing at its own `PUBLIC_BASE_URL`, which must be https.

- A connection counts only when Meta confirms both the override (`GET /{phone}?fields=webhook_configuration`) and that
  our app is still subscribed (`GET /{waba}/subscribed_apps`): an address can be there without a subscription. Both are
  asked when connecting, on a retry and in the regular check. When messages would not come here, our subscription is
  removed, the row is not "connected" and nothing is sent. This holds for Connect WhatsApp and `/admin/whatsapp`.
- What counts is the address in use: the override, else the app's own callback URL. During a passing fault at Meta
  (rate limit, outage, no answer) a clinic whose messages already arrive here stays connected, and saving its keys again
  changes nothing.
- A passing fault is looked at again within minutes, not after 6 hours. While the override cannot be put back, our app
  stays unsubscribed, so messages never go to the other site meanwhile. Approved messages are not blocked: they stay
  queued, are checked again every few minutes, and go out once the connection is back. There is no time limit.
- The regular check also recovers a number that was connected before and then failed at the webhook step or the health
  check. A first connection is finished only with **Try again**.
- Disconnecting unsubscribes our app even when the address cannot be read, unless the account was last seen sending to
  the other site.
- A refused `/admin/whatsapp` connection (the number cannot send, the PIN fails) unsubscribes our app again, unless
  this clinic's messages from that account already arrived here: a working connection is left as it is.
- `messages` and `smb_message_echoes` follow the override, so patient data stays in its region.
- `account_update` and `message_template_status_update` do **not**. Those of EU accounts reach the US site, which has
  no such account and ignores them. They hold account and template ids, no patient data.
- So each site asks Meta itself. Every 6 hours: the token, the override and `health_status` of each connection. Every 10
  minutes: templates that wait or are paused. Every 6 hours: templates in use (a pause or a category change).
- Errors `190` (token) and `10`/`200` (permission) end the connection (`needs_reconnect`). Error `100` is
  [documented](https://developers.facebook.com/documentation/business-messaging/whatsapp/support/error-codes/) as a bad
  parameter, so on its own it changes nothing. The check then asks `debug_token`, and ends the connection only if the
  token is invalid, lacks one of the two permissions, or its `target_ids` no longer list the WABA.
- `user_preferences` cannot be overridden and holds the patient's number, so the app must **not** subscribe to it. A
  marketing opt-out made inside WhatsApp is learned from error `131050` (see below).
- One WhatsApp account belongs to one site. If it is connected on both, the later one takes the override; the other
  shows it and stops sending. It does not take it back by itself, and **Try again** asks the owner to confirm first.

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

## Stopping messages

| What the patient does | What is blocked | How it ends |
|---|---|---|
| Sends STOP (or ARRET ...) | All WhatsApp: offers, utility messages and answers | Only the patient, by sending START |
| Switches offers off inside WhatsApp (error `131050`) | Marketing templates only. Utility messages and answers still go out | The patient sends START, or staff press **Patient wants offers again** on the patient's Permission window |

The marketing block is kept on the opt-out list under the phone number (channel `wa_promo`), so it survives imports.
Meta keeps its own switch: if the patient did not turn offers back on in WhatsApp, the next one is refused and the block
returns. Which templates count as marketing is Meta's category, read by polling.

## Before real use: checklist

Checked against Meta's documentation on 2027-01-01. Nothing here has run against a real account yet.

**Meta dashboard**
- [ ] Tech Provider, Business Verification and advanced access to `whatsapp_business_management` and `whatsapp_business_messaging` ([overview](https://developers.facebook.com/documentation/business-messaging/whatsapp/embedded-signup/overview/)).
- [ ] An Embedded Signup configuration, **version v4** ([versions](https://developers.facebook.com/documentation/business-messaging/whatsapp/embedded-signup/versions)), with a token that does not expire ([Facebook Login for Business](https://developers.facebook.com/docs/facebook-login/facebook-login-for-business/)). Its id is `META_ES_CONFIG_ID`.
- [ ] Facebook Login for Business > Settings: both web domains in Allowed Domains and Valid OAuth Redirect URIs, and the JavaScript SDK login on ([implementation](https://developers.facebook.com/documentation/business-messaging/whatsapp/embedded-signup/implementation/)).
- [ ] Callback URL: the US API's `/webhooks/whatsapp/meta`, with `META_WEBHOOK_VERIFY_TOKEN`. Fields: `messages`, `smb_message_echoes`, `message_template_status_update`, `account_update`. **Not** `user_preferences`, `history`, `smb_app_state_sync`.
- [ ] The app is Live, and a data deletion URL is set.
- [ ] Each clinic adds a payment method in WhatsApp Manager ([tech provider](https://developers.facebook.com/documentation/business-messaging/whatsapp/embedded-signup/onboarding-customers-as-a-tech-provider/)).

**Confirmed by the documentation**: the code exchange parameters (the code lives 5 minutes), registration with a 6-digit
PIN (10 tries in 72 hours, then error `133016`), error codes `190`, `133005`, `131050`, the `account_update` events and
where the account id sits, `health_status` values, `biz_opaque_callback_data` in receipts, and the webhook signature.

**Not confirmed by the documentation: check with the first real number**
- [ ] `debug_token` lists the WABA id under `granular_scopes[].target_ids`.
- [ ] An override can be set and read back before the number is registered.
- [ ] A freshly onboarded number is not `BLOCKED` for a harmless reason.
- [ ] What a clinic removing our app does to the token and the subscription (no webhook for it is documented): which
  error code Meta then returns, and whether `debug_token` drops the WABA from `target_ids`. If Meta answers `100` and
  `debug_token` still lists the WABA, the row stays `connected`.
- [ ] `GET /{waba}/subscribed_apps` lists our app id under `whatsapp_business_api_data.id`, with a clinic's token. If
  it does not, no connection is confirmed.
- [ ] Which error code a failed override (Meta cannot reach our callback) returns. Only temporary ones retry in minutes.
- [ ] Meta accepts `DELETE /{waba}/subscribed_apps` on disconnect.
- [ ] `owner_business_info` (optional; we store nothing if it fails).

**Known limit**: a patient who uses a WhatsApp username and had no contact with the clinic for 30 days arrives
[without a phone number](https://developers.facebook.com/documentation/business-messaging/whatsapp/business-scoped-user-ids) and is not matched.
