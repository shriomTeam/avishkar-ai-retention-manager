"""Audit module: append-only event log. Public interface: record()."""

from app.modules.audit.models import AuditEvent
from app.modules.audit.service import has_event, record

__all__ = ["AuditEvent", "has_event", "record"]
