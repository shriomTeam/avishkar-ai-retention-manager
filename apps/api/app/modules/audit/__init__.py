"""Audit module: append-only event log. Public interface: record(), history(), for_patient()."""

from app.modules.audit.models import AuditEvent
from app.modules.audit.service import add_history, for_patient, history, history_values, record

__all__ = ["AuditEvent", "add_history", "for_patient", "history", "history_values", "record"]
