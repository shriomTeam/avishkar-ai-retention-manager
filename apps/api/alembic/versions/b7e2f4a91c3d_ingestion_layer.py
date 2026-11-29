"""Ingestion layer: canonical sales, staff, services, inventory; webhook inbox; connection webhook columns

Revision ID: b7e2f4a91c3d
Revises: a3c1d2e4f5b6
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "b7e2f4a91c3d"
down_revision = "a3c1d2e4f5b6"
branch_labels = None
depends_on = None

S = "retention"


def _common() -> list:
    return [
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", pg.UUID(as_uuid=True), sa.ForeignKey(f"{S}.tenants.id"), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("external_id", sa.String(64), nullable=False),
    ]


def _finish(table: str) -> None:
    op.create_index(f"ix_{S}_{table}_tenant_id", table, ["tenant_id"], schema=S)
    op.create_unique_constraint(f"{table}_tenant_id_source_external_id_key", table,
                                ["tenant_id", "source", "external_id"], schema=S)


def upgrade() -> None:
    op.add_column("connections", sa.Column("config", pg.JSONB(), nullable=False, server_default="{}"), schema=S)
    op.add_column("connections", sa.Column("webhook_token", sa.String(64), nullable=True), schema=S)
    op.add_column("connections", sa.Column("webhook_secret_enc", sa.Text(), nullable=True), schema=S)
    op.add_column("connections", sa.Column("last_webhook_at", sa.DateTime(timezone=True), nullable=True), schema=S)
    op.create_unique_constraint("connections_webhook_token_key", "connections", ["webhook_token"], schema=S)
    # Existing Zenoti connections get a webhook URL too (two random UUIDs = 244 random bits).
    op.execute(f"""
        UPDATE {S}.connections
        SET webhook_token = replace(gen_random_uuid()::text, '-', '') || replace(gen_random_uuid()::text, '-', '')
        WHERE provider = 'zenoti' AND status <> 'disconnected' AND webhook_token IS NULL
    """)

    op.create_table(
        "sales", *_common(),
        sa.Column("patient_id", pg.UUID(as_uuid=True), sa.ForeignKey(f"{S}.patients.id"), nullable=True),
        sa.Column("number", sa.String(64), nullable=True),
        sa.Column("sold_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("total", sa.Numeric(12, 2), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("lines", pg.JSONB(), nullable=False),
        schema=S,
    )
    _finish("sales")
    op.create_index(f"ix_{S}_sales_patient_id", "sales", ["patient_id"], schema=S)
    op.create_index(f"ix_{S}_sales_sold_at", "sales", ["sold_at"], schema=S)

    op.create_table(
        "staff_members", *_common(),
        sa.Column("first_name", sa.String(100), nullable=False),
        sa.Column("last_name", sa.String(100), nullable=False),
        sa.Column("role", sa.String(120), nullable=True),
        sa.Column("email", sa.String(320), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False),
        schema=S,
    )
    _finish("staff_members")

    op.create_table(
        "catalog_services", *_common(),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("category", sa.String(120), nullable=True),
        sa.Column("duration_minutes", sa.Integer(), nullable=True),
        sa.Column("price", sa.Numeric(12, 2), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False),
        schema=S,
    )
    _finish("catalog_services")

    op.create_table(
        "inventory_items", *_common(),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("category", sa.String(120), nullable=True),
        sa.Column("quantity", sa.Numeric(12, 2), nullable=True),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=True),
        schema=S,
    )
    _finish("inventory_items")

    op.create_table(
        "ingest_events",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", pg.UUID(as_uuid=True), sa.ForeignKey(f"{S}.tenants.id"), nullable=False),
        sa.Column("connection_id", pg.UUID(as_uuid=True), sa.ForeignKey(f"{S}.connections.id"), nullable=True),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("pipe", sa.String(16), nullable=False),
        sa.Column("dedupe_key", sa.String(200), nullable=False, unique=True),
        sa.Column("event_type", sa.String(120), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("payload", pg.JSONB(), nullable=True),
        sa.Column("stats", pg.JSONB(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        schema=S,
    )
    op.create_index(f"ix_{S}_ingest_events_tenant_id", "ingest_events", ["tenant_id"], schema=S)
    op.create_index(f"ix_{S}_ingest_events_connection_received", "ingest_events",
                    ["connection_id", "received_at"], schema=S)


def downgrade() -> None:
    op.drop_table("ingest_events", schema=S)
    op.drop_table("inventory_items", schema=S)
    op.drop_table("catalog_services", schema=S)
    op.drop_table("staff_members", schema=S)
    op.drop_table("sales", schema=S)
    op.drop_constraint("connections_webhook_token_key", "connections", schema=S)
    for c in ("last_webhook_at", "webhook_secret_enc", "webhook_token", "config"):
        op.drop_column("connections", c, schema=S)
