"""Who may use the reporting endpoints: front desk, a custom role with exactly what is needed, and owners only."""

import uuid

import pytest
from fastapi.testclient import TestClient

from app.core import permissions as perm
from app.core.db import get_db
from app.core.security import Principal, current_principal
from app.main import create_app

X = str(uuid.uuid4())
# method, path, body, the permission that opens it
NEEDS = [
    ("GET", "/api/reports/monthly", None, perm.REPORTS_VIEW),
    ("GET", "/api/whatsapp/report", None, perm.REPORTS_VIEW),
    ("GET", "/api/whatsapp/rates", None, perm.REPORTS_VIEW),
    ("GET", f"/api/patients/{X}/timeline", None, perm.PATIENTS_VIEW),
    ("PUT", f"/api/patients/{X}/replies/{X}/sentiment", {"sentiment": "positive"}, perm.MESSAGES_SEND),
    ("PUT", f"/api/patients/{X}/appointments/{X}/booking-channel", {"channel": "planity"}, perm.MESSAGES_SEND),
]
OWNERS_ONLY = [
    ("GET", f"/api/patients/{X}/data", None),
    ("GET", f"/api/patients/{X}/anonymise", None),
    ("POST", f"/api/patients/{X}/anonymise", {"confirm": True}),
    ("PUT", "/api/whatsapp/rates", {"country": "FR", "category": "marketing", "currency": "EUR", "price": "0.1"}),
    ("DELETE", f"/api/whatsapp/rates/{X}", None),
]


def _status(db, tenant, method, path, body, role, permissions=None) -> int:
    from app.modules.tenancy import list_users

    user = list_users(db, tenant.id)[0]
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[current_principal] = lambda: Principal(
        user.id, tenant.id, role, user.email, None if permissions is None else frozenset(permissions))
    return TestClient(app).request(method, path, json=body).status_code


@pytest.mark.parametrize("method,path,body,needed", NEEDS)
def test_needs_its_permission(db, tenant, method, path, body, needed):
    others = perm.OWNER - {needed}
    assert _status(db, tenant, method, path, body, "custom", others) == 403
    for role, permissions in (("owner", None), ("staff", None), ("custom", [needed])):
        assert _status(db, tenant, method, path, body, role, permissions) != 403


@pytest.mark.parametrize("method,path,body", OWNERS_ONLY)
def test_owners_only(db, tenant, method, path, body):
    assert _status(db, tenant, method, path, body, "staff") == 403
    # even a custom role given everything a role can be given
    assert _status(db, tenant, method, path, body, "custom", perm.effective("custom", list(perm.GRANTABLE))) == 403
    assert _status(db, tenant, method, path, body, "owner") != 403


@pytest.mark.parametrize("name", [perm.PATIENTS_ANONYMISE, perm.PATIENTS_EXPORT, perm.WHATSAPP_RATES])
def test_a_custom_role_cannot_be_given_them(name):
    with pytest.raises(ValueError):
        perm.expand([name])
    assert name not in perm.effective("custom", [name])
    assert name not in perm.effective("staff", None) and name in perm.effective("owner", None)
