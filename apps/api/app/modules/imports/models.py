import uuid
from datetime import datetime

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, created_col, uuid_pk

KINDS = ("clients", "services", "platform")  # a client/visits file, a services file, a platform export (Zenoti CSV ...)


class ImportLog(Base):
    """One file a clinic uploaded, and what came of it: what was read, how the columns were matched (and whether the AI
    helped, with exactly what it was given), how many clients, visits and services were saved, and what was skipped.
    Holds no client's details: the counts, the column names and the reasons rows were skipped (by row number)."""

    __tablename__ = "import_logs"

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.tenants.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # see KINDS
    page: Mapped[str] = mapped_column(String(32), default="")  # where it was uploaded: data_import, services, connections
    filename: Mapped[str] = mapped_column(String(200), default="")
    file_bytes: Mapped[int] = mapped_column(Integer, default=0)
    sheet: Mapped[str] = mapped_column(String(200), default="")
    header_row: Mapped[int | None] = mapped_column(Integer)
    headers: Mapped[list] = mapped_column(JSONB, default=list)
    mapping: Mapped[dict] = mapped_column(JSONB, default=dict)  # our field -> the file's column
    mapping_source: Mapped[str] = mapped_column(String(16), default="")  # rules | saved | ai | staff | preset
    ai_asked: Mapped[bool] = mapped_column(Boolean, default=False)
    ai_columns: Mapped[list] = mapped_column(JSONB, default=list)  # what the AI got: [{header, looks_like}], no cell
    consent_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)  # "these clients agreed to messages"
    no_consent_column: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(16), default="done")  # done | failed
    error: Mapped[str] = mapped_column(Text, default="")
    rows_read: Mapped[int] = mapped_column(Integer, default=0)
    stats: Mapped[dict] = mapped_column(JSONB, default=dict)
    skipped: Mapped[list] = mapped_column(JSONB, default=list)  # "row 12: needs a service and a visit date", first 50
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[str] = mapped_column(String(320), default="")
    created_at: Mapped[datetime] = created_col()
