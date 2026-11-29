from app.modules.connectors.zenoti import STATUS_MAP, ZenotiConnector
from app.modules.patients import normalize_us_phone


def test_phone_normalization():
    assert normalize_us_phone("6025551234") == "+16025551234"
    assert normalize_us_phone("+1 (602) 555-1234") == "+16025551234"
    assert normalize_us_phone("12345") is None
    assert normalize_us_phone(None) is None


def test_zenoti_status_enum_mapping():
    assert STATUS_MAP[1] == "closed" and STATUS_MAP[-2] == "no_show" and STATUS_MAP[-1] == "cancelled"


def test_zenoti_ignores_block_out_times():
    assert ZenotiConnector._appointment({"appointment_id": "x", "start_time_utc": "2026-01-01T10:00:00", "guest": {}}) is None
