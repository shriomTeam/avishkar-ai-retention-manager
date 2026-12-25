import os
import uuid

import psycopg
import pytest

TEST_DB = "retention_test"
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", f"postgresql+psycopg://retention:retention@db:5432/{TEST_DB}")
os.environ.update({"PLATFORM_ADMIN_EMAILS": "admin@example.com", "AI_ENABLED": "false", "SMS_PROVIDER": "mock", "EMAIL_PROVIDER": "mock", "QUEUE_BACKEND": "local", "EVENTS_URL": ""})


def _ensure_database() -> None:
    url = os.environ["DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://")
    admin = url.rsplit("/", 1)[0] + "/postgres"
    with psycopg.connect(admin, autocommit=True) as c:
        if not c.execute("select 1 from pg_database where datname=%s", (TEST_DB,)).fetchone():
            c.execute(f"create database {TEST_DB}")


@pytest.fixture(scope="session")
def engine():
    _ensure_database()
    import app.db_models  # noqa: F401
    from app.core.db import Base, engine

    with engine.begin() as c:
        c.exec_driver_sql("drop schema if exists retention cascade")
        c.exec_driver_sql("create schema retention")
    Base.metadata.create_all(engine)
    return engine


def approve_starters(db, tenant) -> None:
    """Cards need approved messages. The test clinic starts with the starter set in both languages, approved."""
    from app.modules.templates import MessageTemplate, add_starters

    for language in ("en", "fr"):
        add_starters(db, tenant.id, language, "owner@example.com")
    for t in db.query(MessageTemplate).filter_by(tenant_id=tenant.id):
        t.status = "approved"
    db.flush()


@pytest.fixture
def patient_ai(monkeypatch):
    """The reply agent and the on-screen translation read patient text. They are off unless a deployment allows it."""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "ai_patient_data_allowed", True)


@pytest.fixture
def db(engine):
    """Each test runs in a transaction that is rolled back. Code under test may call commit(): savepoint mode."""
    from sqlalchemy.orm import Session

    conn = engine.connect()
    outer = conn.begin()
    session = Session(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)
    yield session
    session.close()
    outer.rollback()
    conn.close()


@pytest.fixture
def tenant(db):
    from app.modules.tenancy import create_tenant_with_owner

    t = create_tenant_with_owner(db, "Test Clinic", "Phoenix, AZ", f"o-{uuid.uuid4().hex[:6]}@example.com", "Owner")
    t.timezone = "America/Phoenix"
    t.sms_from_number = f"+1602555{uuid.uuid4().int % 10000:04d}"
    db.flush()
    approve_starters(db, t)
    return t


@pytest.fixture
def make_patient(db, tenant):
    from app.modules import patients

    def _make(**kw):
        n = uuid.uuid4().hex[:8]
        fields = dict(first_name="Ana", last_name="Test", email=f"{n}@example.com", phone="+16025551234",
                      sms_opt_in=True, email_opt_in=True)
        fields.update(kw)
        return patients.upsert_patient(db, tenant.id, "test", n, **fields)

    return _make
