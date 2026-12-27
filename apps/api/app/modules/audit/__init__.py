"""Audit module: append-only event log. Public interface: record(), history(), for_patient()."""

from app.modules.audit.models import AuditEvent
from app.modules.audit.service import for_patient, history, record

__all__ = ["AuditEvent", "for_patient", "history", "record"]
