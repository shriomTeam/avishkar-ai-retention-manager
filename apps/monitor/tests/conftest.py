import os
import uuid

import psycopg
import pytest

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://retention:retention@db:5432/monitor_test")
os.environ.update({"ENV": "local", "AUTH_MODE": "dev", "ALLOWED_EMAILS": "team@example.com", "EVENTS_TOKEN": "t",
                   "QUEUE_NAMES": "q-ai", "SLACK_WEBHOOK_URL": "", "ALERT_EMAILS": "", "API_URL": "", "WEB_URL": "",
                   "WORKER_URL": "", "LOCAL_CHECK_SECONDS": "0"})


def _ensure_database() -> None:
    url = os.environ["DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(url.rsplit("/", 1)[0] + "/postgres", autocommit=True) as c:
        name = url.rsplit("/", 1)[1]
        if not c.execute("select 1 from pg_database where datname=%s", (name,)).fetchone():
            c.execute(f'create database "{name}"')


@pytest.fixture(scope="session")
def schema():
    """The app's real tables (from apps/api) plus the monitor's own."""
    _ensure_database()
    import app.db_models  # noqa: F401
    from app.core.db import Base
    from monitor.db import engine, init_db

    with engine.begin() as c:
        c.exec_driver_sql("drop schema if exists retention cascade")
        c.exec_driver_sql("drop schema if exists monitor cascade")
        c.exec_driver_sql("create schema retention")
        Base.metadata.create_all(c)
    init_db()


@pytest.fixture
def clean(schema):
    """An empty database for each test: the monitor opens its own sessions and commits."""
    from app.core.db import Base
    from monitor import checks
    from monitor.db import Base as Own
    from monitor.db import engine

    tables = ", ".join(t.fullname for t in [*Base.metadata.sorted_tables, *Own.metadata.sorted_tables])
    with engine.begin() as c:
        c.exec_driver_sql(f"truncate {tables} restart identity cascade")
    checks._db_failures, checks._db_alerted = 0, False


@pytest.fixture
def db(clean):
    from monitor.db import SessionLocal

    with SessionLocal() as session:
        yield session


@pytest.fixture
def clinic(db):
    """A clinic with one patient, through the app's own models."""
    from app.modules.patients.models import Patient
    from app.modules.tenancy.models import Tenant

    tenant = Tenant(name="Radiance", settings={})
    db.add(tenant)
    db.flush()
    patient = Patient(tenant_id=tenant.id, source="test", external_id=uuid.uuid4().hex, first_name="Zelda",
                      last_name="Secretname", phone="+16025550000", email="zelda@example.com")
    db.add(patient)
    db.commit()
    return tenant, patient


@pytest.fixture
def slack(monkeypatch):
    """Collects what would go to Slack."""
    from monitor import notify
    from monitor.config import get_settings

    sent: list[str] = []
    monkeypatch.setattr(get_settings(), "slack_webhook_url", "https://hooks.example/x")
    monkeypatch.setattr(notify, "send_slack", sent.append)
    return sent


@pytest.fixture
def client(clean):
    from fastapi.testclient import TestClient

    from monitor.main import app

    with TestClient(app) as c:
        yield c
