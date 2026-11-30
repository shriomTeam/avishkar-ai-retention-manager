from app.modules.connectors.zenoti import STATUS_MAP, appointment_dto
from app.modules.patients import normalize_us_phone


def test_phone_normalization():
    assert normalize_us_phone("6025551234") == "+16025551234"
    assert normalize_us_phone("+1 (602) 555-1234") == "+16025551234"
    assert normalize_us_phone("12345") is None
    assert normalize_us_phone(None) is None


def test_zenoti_status_enum_mapping():
    assert STATUS_MAP[1] == "closed" and STATUS_MAP[-2] == "no_show" and STATUS_MAP[-1] == "cancelled"


def test_zenoti_ignores_block_out_times():
    assert appointment_dto({"appointment_id": "x", "start_time_utc": "2026-01-01T10:00:00", "guest": {}}) is None


def test_audit_events_are_done_unless_something_is_still_waiting(db, tenant, make_patient):
    from app.modules import actions, audit

    assert audit.record(db, tenant.id, "login", "someone signed in").status == "done"  # not "queued"
    a = actions.create_action(db, make_patient(), "reactivation", source="manual")
    from sqlalchemy import select

    created = db.scalar(select(audit.AuditEvent).where(audit.AuditEvent.action_id == a.id, audit.AuditEvent.event_type == "action_created"))
    assert created.status == "queued"  # a suggested action is waiting for a person


def test_gemini_multi_region_uses_its_own_endpoint():
    """'us' keeps patient text in the US. The SDK would build us-aiplatform.googleapis.com, which is not that endpoint."""
    from app.modules.ai_agent.service import endpoint_options

    opts = endpoint_options("us")["http_options"]
    assert opts.base_url == "https://aiplatform.us.rep.googleapis.com/" and opts.api_version == "v1"
    assert endpoint_options("us-east1") == {} and endpoint_options("global") == {}
