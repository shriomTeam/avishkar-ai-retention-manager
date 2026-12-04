"""SMS simulator: a local phone-style chat page that plays "the patient".

The page sends a real SMS from SIM_PHONE_NUMBER (your Twilio number) to AGENT_PHONE_NUMBER (the clinic number the
cloud app uses) through Twilio. It shows the chat by reading Twilio's message log, so it keeps no state, needs no
public URL and needs no ngrok. Both numbers are Twilio numbers, so nothing goes to a real handset.
Run it on your own computer only: it has no login and it uses your Twilio account credentials.
"""

import os
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

app = FastAPI(title="SMS Simulator", docs_url=None, redoc_url=None)

# What the common Twilio error codes mean for this test setup.
HINTS = {
    "30034": "US carriers block this number: it is not registered for A2P 10DLC yet.",
    "30007": "The carrier filtered the message.",
    "30008": "The carrier could not deliver the message.",
    "21608": "Twilio trial account: the number must be verified first.",
    "21211": "The phone number is not valid.",
    "21408": "This Twilio account has no permission to text that country.",
    "21610": "The number replied STOP earlier. Reply START from it to allow texts again.",
}


def cfg() -> dict[str, str]:
    """Read the settings each time, so a missing value gives a clear message instead of a crash at start."""
    names = ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "SIM_PHONE_NUMBER", "AGENT_PHONE_NUMBER")
    missing = [n for n in names if not os.environ.get(n)]
    if missing:
        raise HTTPException(500, f"Missing settings in .env: {', '.join(missing)}")
    return {n: os.environ[n].strip() for n in names}


_client: httpx.AsyncClient | None = None


def http() -> httpx.AsyncClient:
    global _client
    if _client is None:
        c = cfg()
        _client = httpx.AsyncClient(timeout=20, auth=(c["TWILIO_ACCOUNT_SID"], c["TWILIO_AUTH_TOKEN"]))
    return _client


def twilio_url(path: str) -> str:
    return f"https://api.twilio.com/2010-04-01/Accounts/{cfg()['TWILIO_ACCOUNT_SID']}/{path}"


def twilio_error(r: httpx.Response) -> str:
    try:
        return r.json().get("message", "Twilio error")
    except ValueError:
        return "Twilio error"


class Outgoing(BaseModel):
    body: str = Field(min_length=1, max_length=320)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/twilio/sms")
async def swallow_inbound() -> Response:
    """Optional: point your simulator number's incoming-message URL here (through a tunnel) to answer with nothing."""
    return Response(content="<Response/>", media_type="application/xml")


@app.get("/api/status")
async def status() -> dict:
    """Shows the numbers, and warns when the simulator number would auto-reply to the agent (a message loop)."""
    c = cfg()
    warnings: list[str] = []
    r = await http().get(twilio_url("IncomingPhoneNumbers.json"), params={"PhoneNumber": c["SIM_PHONE_NUMBER"]})
    if r.is_error:
        warnings.append(f"Could not read your Twilio numbers: {twilio_error(r)}")
    elif not r.json().get("incoming_phone_numbers"):
        warnings.append(f"{c['SIM_PHONE_NUMBER']} is not a number in this Twilio account.")
    else:
        sms_url = r.json()["incoming_phone_numbers"][0].get("sms_url") or ""
        if "demo.twilio.com" in sms_url:
            warnings.append("Your simulator number still has Twilio's default auto-reply. It would answer the agent and start a "
                            "loop. In the Twilio console, set its incoming-message webhook to a TwiML Bin that returns <Response/>.")
    return {"sim": c["SIM_PHONE_NUMBER"], "agent": c["AGENT_PHONE_NUMBER"], "warnings": warnings}


@app.post("/api/send")
async def send(msg: Outgoing) -> dict[str, str]:
    c = cfg()
    text = msg.body.strip()
    if not text:
        raise HTTPException(422, "Message is empty")
    r = await http().post(twilio_url("Messages.json"), data={"From": c["SIM_PHONE_NUMBER"], "To": c["AGENT_PHONE_NUMBER"], "Body": text})
    if r.is_error:
        raise HTTPException(502, twilio_error(r))
    return {"sid": r.json()["sid"]}


async def _pair(sender: str, recipient: str, who: str) -> list[dict]:
    """Messages from one number to the other. A message has two log records when both numbers are in this account."""
    r = await http().get(twilio_url("Messages.json"), params={"From": sender, "To": recipient, "PageSize": 50})
    if r.is_error:
        raise HTTPException(502, f"Could not read the Twilio message log: {twilio_error(r)}")
    records = r.json()["messages"]
    sent = [m for m in records if m["direction"].startswith("outbound")]
    # If this account only holds the receiving side (the other number is in another account), use that record.
    chosen = sent or records
    return [{"sid": m["sid"], "who": who, "body": m["body"], "status": m["status"], "error": m["error_code"],
             "hint": HINTS.get(str(m["error_code"])) if m["error_code"] else None,
             "ts": parsedate_to_datetime(m["date_created"]).timestamp()} for m in chosen]


@app.get("/api/messages")
async def messages() -> list[dict]:
    c = cfg()
    out = await _pair(c["SIM_PHONE_NUMBER"], c["AGENT_PHONE_NUMBER"], "patient") + \
        await _pair(c["AGENT_PHONE_NUMBER"], c["SIM_PHONE_NUMBER"], "agent")
    return sorted(out, key=lambda m: m["ts"])[-100:]


PAGE = (Path(__file__).parent / "page.html").read_text()


def pretty(number: str) -> str:
    """+16504053615 -> +1 (650) 405-3615 for US numbers; anything else is shown as given."""
    d = number[2:] if number.startswith("+1") and len(number) == 12 else None
    return f"+1 ({d[:3]}) {d[3:6]}-{d[6:]}" if d else number


@app.get("/", response_class=HTMLResponse)
async def index() -> str:
    c = cfg()
    return PAGE.replace("__AGENT__", pretty(c["AGENT_PHONE_NUMBER"])).replace("__SIM__", pretty(c["SIM_PHONE_NUMBER"]))
