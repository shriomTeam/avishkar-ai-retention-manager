"""Opt-out list by phone and email, and permission history

Revision ID: f3c9a6b2d4e1
Revises: e2b8d5f1a3c9
"""

import uuid

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op
from app.core.config import Settings, get_settings
from app.core.fingerprint import fingerprint

revision = "f3c9a6b2d4e1"
down_revision = "e2b8d5f1a3c9"
branch_labels = None
depends_on = None

SCHEMA = "retention"


def upgrade() -> None:
    op.create_table(
        "opt_outs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey(f"{SCHEMA}.tenants.id"), nullable=False),
        sa.Column("channel", sa.String(8), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lifted_at", sa.DateTime(timezone=True), nullable=True),
        schema=SCHEMA,
    )
    op.create_index("ix_retention_opt_outs_tenant_id", "opt_outs", ["tenant_id"], schema=SCHEMA)
    op.create_index("uq_opt_outs_active", "opt_outs", ["tenant_id", "channel", "fingerprint"], unique=True,
                    schema=SCHEMA, postgresql_where=sa.text("lifted_at IS NULL"))
    op.create_table(
        "consent_events",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey(f"{SCHEMA}.tenants.id"), nullable=False),
        sa.Column("patient_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("channel", sa.String(8), nullable=False),
        sa.Column("granted", sa.Boolean(), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("actor", sa.String(320), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        schema=SCHEMA,
    )
    op.create_index("ix_retention_consent_events_tenant_id", "consent_events", ["tenant_id"], schema=SCHEMA)
    op.create_index("ix_retention_consent_events_patient_id", "consent_events", ["patient_id"], schema=SCHEMA)
    _copy_existing()
    op.execute(f"""
        CREATE OR REPLACE FUNCTION {SCHEMA}.consent_events_immutable() RETURNS trigger AS $$
        BEGIN RAISE EXCEPTION 'consent_events is append-only'; END; $$ LANGUAGE plpgsql
    """)
    op.execute(f"""
        CREATE TRIGGER consent_events_no_change BEFORE UPDATE OR DELETE ON {SCHEMA}.consent_events
        FOR EACH ROW EXECUTE FUNCTION {SCHEMA}.consent_events_immutable()
    """)


def _copy_existing() -> None:
    """Existing opt-outs go on the list. Existing permission is noted as "existing": its proof is not known."""
    bind = op.get_bind()
    out = bind.execute(sa.text(f"""
        SELECT tenant_id, phone, email, sms_opted_out_at, email_opted_out_at FROM {SCHEMA}.patients
        WHERE sms_opted_out_at IS NOT NULL OR email_opted_out_at IS NOT NULL""")).fetchall()
    settings = get_settings()
    if out and settings.env != "local" and settings.secrets_key == Settings.model_fields["secrets_key"].default:
        # Fingerprints made with the development key would never match in the app.
        raise RuntimeError("SECRETS_KEY is not set for the migration job. Run terraform apply, then deploy again.")
    insert = sa.text(f"""
        INSERT INTO {SCHEMA}.opt_outs (id, tenant_id, channel, fingerprint, source, created_at)
        VALUES (:id, :tenant, :channel, :fp, 'existing', :at) ON CONFLICT DO NOTHING""")
    for row in out:
        for channel, address, at in (("sms", row.phone, row.sms_opted_out_at), ("email", row.email, row.email_opted_out_at)):
            if address and at:
                bind.execute(insert, {"id": uuid.uuid4(), "tenant": row.tenant_id, "channel": channel,
                                      "fp": fingerprint(channel, address), "at": at})
    for channel, flag, out_at in (("sms", "sms_opt_in", "sms_opted_out_at"), ("email", "email_opt_in", "email_opted_out_at")):
        op.execute(f"""
            INSERT INTO {SCHEMA}.consent_events (tenant_id, patient_id, channel, granted, source, actor, created_at)
            SELECT tenant_id, id, '{channel}', {out_at} IS NULL, 'existing', '', COALESCE({out_at}, now())
            FROM {SCHEMA}.patients WHERE {out_at} IS NOT NULL OR {flag}""")


def downgrade() -> None:
    op.execute(f"DROP TRIGGER IF EXISTS consent_events_no_change ON {SCHEMA}.consent_events")
    op.execute(f"DROP FUNCTION IF EXISTS {SCHEMA}.consent_events_immutable()")
    op.drop_table("consent_events", schema=SCHEMA)
    op.drop_table("opt_outs", schema=SCHEMA)
