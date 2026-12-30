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


def test_existing_opt_outs_are_copied_to_the_list_and_history_cannot_change(migrated_url):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    from app.core import db as app_db
    from app.core.fingerprint import fingerprint

    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    original, app_db.engine = app_db.engine, create_engine(migrated_url)
    try:
        command.downgrade(cfg, "c8e0a2b4d6f1")
        with app_db.engine.begin() as c:
            tid = c.execute(text("insert into retention.tenants (id,name,location,timezone,settings,created_at) "
                                 "values (gen_random_uuid(),'m','','UTC','{}',now()) returning id")).scalar()
            c.execute(text(
                "insert into retention.patients (id,tenant_id,source,external_id,first_name,last_name,phone,sms_opt_in,"
                "sms_opted_out_at,email_opt_in,visit_count,ltv,segment,risk_score,signals,created_at) values "
                "(gen_random_uuid(),:t,'csv','1','a','b','+16025550199',false,now(),true,0,0,'new',0,'{}',now())"), {"t": tid})
        command.upgrade(cfg, "head")
        with app_db.engine.connect() as c:
            assert c.execute(text("select fingerprint from retention.opt_outs where tenant_id=:t"), {"t": tid}).scalars().all() \
                == [fingerprint("sms", "+16025550199")]
            assert sorted(c.execute(text("select channel, granted, source from retention.consent_events where tenant_id=:t"),
                                    {"t": tid}).all()) == [("email", True, "existing"), ("sms", False, "existing")]
        for stmt in ("update retention.consent_events set granted = true", "delete from retention.consent_events"):
            with pytest.raises(DBAPIError), app_db.engine.begin() as c:
                c.execute(text(stmt))
    finally:
        app_db.engine = original


def test_timeline_is_filled_from_existing_rows(migrated_url):
    from sqlalchemy import text

    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    eng = create_engine(migrated_url)
    command.downgrade(cfg, "a1b2c3d4e5f7")
    with eng.begin() as c:
        run = lambda sql, **p: c.execute(text(sql), p)  # noqa: E731
        t = run("insert into retention.tenants (id,name,location,timezone,settings,created_at) "
                "values (gen_random_uuid(),'old','','UTC','{}',now()) returning id").scalar()
        p = run("insert into retention.patients (id,tenant_id,source,external_id,first_name,last_name,sms_opt_in,"
                "email_opt_in,sms_opted_out_at,visit_count,ltv,segment,risk_score,signals,created_at) values "
                "(gen_random_uuid(),:t,'x','1','A','B',false,false,now(),0,0,'new',0,'[]',now()) returning id", t=t).scalar()
        for ext, status in (("1", "closed"), ("2", "cancelled"), ("3", "booked")):
            run("insert into retention.appointments (id,tenant_id,patient_id,source,external_id,service_name,start_at,"
                "status) values (gen_random_uuid(),:t,:p,'x',:e,'s',now(),:s)", t=t, p=p, e=ext, s=status)
        run("insert into retention.messages (id,tenant_id,patient_id,channel,direction,body,provider,status,created_at) "
            "values (gen_random_uuid(),:t,:p,'sms','in','hi','x','processed',now() - interval '1 minute')", t=t, p=p)
        run("insert into retention.audit_events (tenant_id,ts,actor_type,event_type,status,summary,patient_id,meta) "
            "values (:t,now(),'patient','reply_received','replied','s',:p,'{\"sentiment\": \"positive\"}')", t=t, p=p)
    command.upgrade(cfg, "head")
    with eng.connect() as c:
        kinds = sorted(c.execute(text("select event_type from retention.audit_events where patient_id = :p "
                                      "and event_type <> 'reply_received'"), {"p": p}).scalars())
        sentiment = c.execute(text("select sentiment from retention.messages where patient_id = :p"), {"p": p}).scalar()
    assert kinds == ["booked", "booking_cancelled", "opt_out", "reply", "visit"]
    assert sentiment == "positive"


def test_upgrade_removes_names_from_old_audit_entries_and_keeps_the_edit_block(migrated_url):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    eng = create_engine(migrated_url)
    command.downgrade(cfg, "b2e4f6a8c0d1")
    with eng.begin() as c:
        tid = c.execute(text("insert into retention.tenants (id,name,location,timezone,settings,created_at) "
                             "values (gen_random_uuid(),'old','','UTC','{}',now()) returning id")).scalar()
        add = text("insert into retention.audit_events (tenant_id,ts,actor_type,event_type,status,summary,patient_id,meta) "
                   "values (:t,now(),'system',:k,'done',:s,:p,cast(:m as jsonb))")
        pid = c.execute(text("select gen_random_uuid()")).scalar()
        for kind, summary, patient, meta in (
                ("message_sent", "Anne - Marie O'Neil - SMS sent to the demo contact (demo mode)", pid, "{}"),
                ("send_failed", "Zelda Quartz - send failed", pid, '{"reason": "bad +16025550100"}'),
                ("delivery_failed", "Message could not be delivered", pid, '{"error": "bad +16025550100"}'),
                ("settings_changed", "owner@example.com changed settings - booking", None, "{}")):
            c.execute(add, {"t": tid, "k": kind, "s": summary, "p": patient, "m": meta})
    command.upgrade(cfg, "head")
    with eng.connect() as c:
        rows = c.execute(text("select summary, meta::text from retention.audit_events where tenant_id = :t order by id"),
                         {"t": tid}).all()
    assert [r[0] for r in rows] == ["SMS sent to the demo contact (demo mode)", "send failed",
                                    "Message could not be delivered", "owner@example.com changed settings - booking"]
    assert all(r[1] == "{}" for r in rows)
    for stmt in ("update retention.audit_events set summary='changed'", "delete from retention.audit_events"):
        with pytest.raises(DBAPIError), eng.begin() as c:
            c.execute(text(stmt))


def test_a_clinic_that_connected_whatsapp_before_sending_existed_can_send(migrated_url):
    from sqlalchemy import text

    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    eng = create_engine(migrated_url)
    command.downgrade(cfg, "f3c9a6b2d4e1")  # a server with Connect WhatsApp, without sending
    ids = {}
    with eng.begin() as c:
        # name: (its account's state, the number as Meta writes it, the number the clinic already sends from)
        for name, (status, shown, now) in {
                "connected": ("connected", "+33 6 44 60 00 01", None), "lost": ("needs_reconnect", "+33 6 44 60 00 02", None),
                "gone": ("disconnected", "+33 6 44 60 00 03", None), "no number": ("connected", None, None),
                "taken": ("connected", "+33 6 44 60 00 05", None), "owner of it": (None, None, "+33644600005"),
                "own number": ("connected", "+33 6 44 60 00 06", "+33644600099")}.items():
            t = ids[name] = c.execute(text(
                "insert into retention.tenants (id,name,location,timezone,settings,created_at,whatsapp_from_number) "
                "values (gen_random_uuid(),:n,'','UTC','{}',now(),:w) returning id"), {"n": name, "w": now}).scalar()
            if status:
                c.execute(text(
                    "insert into retention.whatsapp_accounts (id,tenant_id,waba_id,phone_number_id,display_number,coexistence,"
                    "status,connected_at,created_at) values (gen_random_uuid(),:t,:n,:n,:d,false,:s,now(),now())"),
                    {"t": t, "n": name, "d": shown, "s": status})
    command.upgrade(cfg, "head")
    with eng.connect() as c:
        number = dict(c.execute(text("select id, whatsapp_from_number from retention.tenants")).all())
        meta = set(c.execute(text("select tenant_id from retention.whatsapp_providers where provider='meta' and not by_admin")).scalars())
    assert {n: number[i] for n, i in ids.items()} == {
        "connected": "+33644600001", "lost": "+33644600002", "gone": None, "no number": None, "taken": None,
        "owner of it": "+33644600005", "own number": "+33644600099"}
    assert {n for n, i in ids.items() if i in meta} == {"connected", "lost", "no number", "taken", "own number"}
