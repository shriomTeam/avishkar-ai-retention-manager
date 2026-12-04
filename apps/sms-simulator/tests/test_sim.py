"""The simulator with a fake Twilio. No network."""

import json
import sys
import urllib.parse
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main  # noqa: E402

SIM, AGENT = "+15550001111", "+16504053615"


def rec(sid, direction, body, ts, status="delivered", error=None):
    return {"sid": sid, "direction": direction, "body": body, "status": status, "error_code": error,
            "date_created": ts}


@pytest.fixture
def twilio(monkeypatch):
    """A fake Twilio: stores what the page sends, and returns the message log we give it."""
    for k, v in {"TWILIO_ACCOUNT_SID": "AC1", "TWILIO_AUTH_TOKEN": "t", "SIM_PHONE_NUMBER": SIM, "AGENT_PHONE_NUMBER": AGENT}.items():
        monkeypatch.setenv(k, v)
    state = {"sent": [], "log": {}, "numbers": [{"sms_url": "https://example.com/x"}]}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "POST":
            form = dict(x.split("=", 1) for x in req.content.decode().split("&"))
            state["sent"].append(form)
            if state.get("fail"):
                return httpx.Response(400, json={"message": "The 'To' number is not valid"})
            return httpx.Response(201, json={"sid": "SM1"})
        if "IncomingPhoneNumbers" in req.url.path:
            return httpx.Response(200, json={"incoming_phone_numbers": state["numbers"]})
        key = (req.url.params["From"], req.url.params["To"])
        return httpx.Response(200, json={"messages": state["log"].get(key, [])})

    monkeypatch.setattr(main, "_client", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    return state


@pytest.fixture
def client():
    return TestClient(main.app)


def test_send_texts_the_agent_number_from_the_sim_number(twilio, client):
    r = client.post("/api/send", json={"body": "  Hi, can I book Friday?  "})
    assert r.status_code == 200
    sent = {k: urllib.parse.unquote_plus(v) for k, v in twilio["sent"][0].items()}
    assert sent == {"From": SIM, "To": AGENT, "Body": "Hi, can I book Friday?"}  # trimmed


def test_send_shows_the_twilio_error(twilio, client):
    twilio["fail"] = True
    r = client.post("/api/send", json={"body": "hello"})
    assert r.status_code == 502 and "not valid" in r.json()["detail"]
    assert client.post("/api/send", json={"body": ""}).status_code == 422


def test_messages_merge_both_directions_in_time_order_and_explain_errors(twilio, client):
    twilio["log"] = {
        (SIM, AGENT): [rec("SM1", "outbound-api", "Can I book Friday?", "Mon, 30 Nov 2026 10:00:00 +0000"),
                       rec("SM1r", "inbound", "Can I book Friday?", "Mon, 30 Nov 2026 10:00:00 +0000")],  # the duplicate record
        (AGENT, SIM): [rec("SM2", "outbound-api", "Yes! What time?", "Mon, 30 Nov 2026 10:00:20 +0000", "failed", 30034)],
    }
    out = client.get("/api/messages").json()
    assert [(m["who"], m["body"]) for m in out] == [("patient", "Can I book Friday?"), ("agent", "Yes! What time?")]
    assert out[1]["status"] == "failed" and "A2P 10DLC" in out[1]["hint"]


def test_messages_fall_back_to_the_received_record_when_only_that_side_is_in_this_account(twilio, client):
    twilio["log"] = {(AGENT, SIM): [rec("SM9", "inbound", "Hello from the clinic", "Mon, 30 Nov 2026 10:00:20 +0000")]}
    assert [m["body"] for m in client.get("/api/messages").json()] == ["Hello from the clinic"]


def test_status_warns_about_the_default_twilio_auto_reply(twilio, client):
    twilio["numbers"] = [{"sms_url": "https://demo.twilio.com/welcome/sms/reply"}]
    s = client.get("/api/status").json()
    assert s["sim"] == SIM and s["agent"] == AGENT and "loop" in s["warnings"][0]
    twilio["numbers"] = []
    assert "not a number in this Twilio account" in client.get("/api/status").json()["warnings"][0]


def test_missing_settings_give_a_clear_message(monkeypatch, client):
    monkeypatch.delenv("SIM_PHONE_NUMBER", raising=False)
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "AC1")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "t")
    monkeypatch.setenv("AGENT_PHONE_NUMBER", AGENT)
    r = client.get("/")
    assert r.status_code == 500 and "SIM_PHONE_NUMBER" in r.json()["detail"]


def test_page_shows_both_numbers(twilio, client):
    html = client.get("/").text
    assert "+1 (650) 405-3615" in html and "+1 (555) 000-1111" in html and "__AGENT__" not in html and "__SIM__" not in html
