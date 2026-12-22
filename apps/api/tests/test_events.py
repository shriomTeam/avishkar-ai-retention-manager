"""The app reports failures to the monitor as one JSON line, without personal data."""

import json

import pytest

from app.core import events


def lines(capsys) -> list[dict]:
    return [json.loads(x) for x in capsys.readouterr().out.splitlines() if x.startswith('{"severity"')]


def test_emit_writes_one_json_line(capsys):
    events.emit("send_failed", tenant_id="t1", channel="sms", error=Exception("Twilio 21610"))
    [line] = lines(capsys)
    assert line["app"] == "retention" and line["event"] == "send_failed" and line["error_code"] == "Twilio:21610"


def test_emit_never_raises(monkeypatch):
    monkeypatch.setattr(events, "build", lambda *a, **k: 1 / 0)
    events.emit("anything")


def test_a_failed_job_is_reported_and_still_raises(capsys):
    from app import orchestration

    with pytest.raises(RuntimeError):
        orchestration._report_job("sync", lambda: (_ for _ in ()).throw(RuntimeError("zelda@example.com")))
    [line] = lines(capsys)
    assert line["job"] == "sync" and line["ok"] is False and "zelda" not in json.dumps(line)
