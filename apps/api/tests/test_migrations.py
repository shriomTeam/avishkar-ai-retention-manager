"""The migration must build the same tables and columns as the models, and keep the audit log append-only."""

import os
from pathlib import Path

import psycopg
import pytest
from sqlalchemy import create_engine, inspect

from alembic import command
from alembic.config import Config

DB = "retention_migration_test"


@pytest.fixture(scope="module")
def migrated_url():
    base = os.environ["DATABASE_URL"].rsplit("/", 1)[0]
    admin = base.replace("postgresql+psycopg://", "postgresql://") + "/postgres"
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(f"drop database if exists {DB}")
        c.execute(f"create database {DB}")
    url = f"{base}/{DB}"
    # alembic/env.py builds its engine from the app settings, so point the settings at the new database
    from app.core import db as app_db
    original = app_db.engine
    app_db.engine = create_engine(url)
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    command.upgrade(cfg, "head")
    yield url
    app_db.engine = original


def test_migration_matches_models(migrated_url):
    import app.db_models  # noqa: F401
    from app.core.db import SCHEMA, Base

    insp = inspect(create_engine(migrated_url))
    for table in Base.metadata.sorted_tables:
        assert insp.has_table(table.name, schema=SCHEMA), f"missing table {table.name}"
        have = {c["name"] for c in insp.get_columns(table.name, schema=SCHEMA)}
        want = {c.name for c in table.columns}
        assert have == want, f"{table.name}: columns differ {have ^ want}"


def test_audit_log_is_append_only(migrated_url):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    eng = create_engine(migrated_url)
    with eng.begin() as c:
        tid = c.execute(text("insert into retention.tenants (id,name,location,timezone,settings,created_at) "
                             "values (gen_random_uuid(),'t','','UTC','{}',now()) returning id")).scalar()
        c.execute(text("insert into retention.audit_events (tenant_id,ts,actor_type,event_type,status,summary,meta) "
                       "values (:t,now(),'system','x','sent','s','{}')"), {"t": tid})
    for stmt in ("update retention.audit_events set summary='changed'", "delete from retention.audit_events"):
        with pytest.raises(DBAPIError), eng.begin() as c:
            c.execute(text(stmt))


def test_upgrade_holds_recalculation_for_clinics_that_already_exist(migrated_url):
    from sqlalchemy import text

    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    eng = create_engine(migrated_url)
    command.downgrade(cfg, "c3f7a1e9b4d6")
    with eng.begin() as c:
        tid = c.execute(text("insert into retention.tenants (id,name,location,timezone,settings,created_at) "
                             "values (gen_random_uuid(),'old','','UTC','{\"dormant_days\": 90}',now()) returning id")).scalar()
    command.upgrade(cfg, "head")
    with eng.connect() as c:
        kept, held = c.execute(text("select settings->>'dormant_days', (settings->>'attribution_hold_before')::timestamptz "
                                    "from retention.tenants where id = :t"), {"t": tid}).one()
    assert kept == "90" and held is not None
