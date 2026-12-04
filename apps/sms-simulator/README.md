# SMS simulator (local)

A phone-style chat page that plays **the patient**. Use it to test the reply agent without texting a US handset.

```
You type in the page  →  Twilio SMS from YOUR Twilio number  →  clinic number (the cloud app, the agent)
                      ←  the agent's reply arrives at YOUR Twilio number and shows in the page
```

Both numbers are Twilio numbers, so no real phone is involved. The page reads the chat from Twilio's message log, so it needs **no public URL and no ngrok**.

## Set up once

1. Both numbers must be in the **same Twilio account**: your number (`SIM_PHONE_NUMBER`) and the clinic number of the cloud app (`AGENT_PHONE_NUMBER`).
2. In the Twilio console, open your number and change **A message comes in** to a TwiML Bin that returns `<Response/>`. Twilio's default webhook auto-replies. It would answer the agent and start a loop. The page shows a yellow warning while the default is still set.
3. Copy `.env.example` to `.env` and fill it in. `.env` is not tracked by git.

## Run

```bash
cd apps/sms-simulator
docker compose up --build
```

Open http://localhost:8100. The port is open on this computer only. The page has no login, so do not publish it.

## Test the agent end to end

1. In the cloud app, open **Settings → Demo mode**. Switch it on and enter **your Twilio number** as the demo phone.
2. On **Today**, approve a card. The text arrives in the simulator, starting with "[Demo · patient name]".
3. Reply in the simulator. The cloud agent reads it as that patient's reply.
   - Auto-reply **off**: a draft appears in **Conversations** (and **Today**) for you to approve and send.
   - Auto-reply **on**: the agent answers at once.
4. The answer shows in the simulator a few seconds later. Messages that need a person (price, medical, complaint) do not get an answer. They show as "Needs a person".

The first message must come **from the cloud app** (step 2). The app links your replies to the patient it texted last.

## If a message fails

The page shows the Twilio error code under the message, with a short reason. Common ones:

| Code | Meaning |
|---|---|
| 30034 | US carriers block the number: it is not registered for A2P 10DLC yet. Register the brand and campaign in Twilio. |
| 21608 | Twilio trial account: the receiving number must be verified first. |
| 21408 | This Twilio account has no permission to text that country. |
| 21610 | The number replied STOP earlier. Send START from it. |

The **Clear** button hides the messages on screen (in this browser only). It does not delete anything in Twilio.

## Tests

```bash
docker run --rm -v "$PWD":/app -w /app python:3.12-slim sh -c "pip install -q -r requirements-dev.txt && pytest -q"
```
