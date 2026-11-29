"""Audit module: append-only event log. Public interface: record()."""

from app.modules.audit.models import AuditEvent
from app.modules.audit.service import record

__all__ = ["AuditEvent", "record"]
