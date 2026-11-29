"""Local development seed: one clinic, an owner, and a connection to the mock Zenoti server.

Run: docker compose run --rm migrate python -m app.seed
"""

import os

from sqlalchemy import select

from app.core.db import SessionLocal
from app.modules.connectors import Connection
from app.modules.connectors.service import connect_zenoti
from app.modules.tenancy import Tenant, create_tenant_with_owner, get_tenant
from app.modules.tenancy.service import get_user_by_email


def main() -> None:
    owner = os.environ.get("SEED_OWNER_EMAIL", "owner@radiance.test")
    with SessionLocal() as db:
        if get_user_by_email(db, owner) is None:
            t = create_tenant_with_owner(db, "Radiance Aesthetics", "Scottsdale, AZ", owner, "Shriom Tyagi")
            t.sms_from_number = "+16025550100"
            t.timezone = "America/Phoenix"
            db.commit()
            print(f"created tenant and owner {owner}")
        tenant = db.scalar(select(Tenant).limit(1))
        if db.scalar(select(Connection).where(Connection.tenant_id == tenant.id)) is None:
            connect_zenoti(db, get_tenant(db, tenant.id).id, os.environ.get("MOCK_API_KEY", "mock-key"),
                           "11111111-1111-4111-8111-111111111111")
            db.commit()
            print("connected mock Zenoti")


if __name__ == "__main__":
    main()
