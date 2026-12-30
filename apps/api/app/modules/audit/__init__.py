"""Audit module: append-only event log. Public interface: record(), history(), for_patient(), scrub_names()."""

from app.modules.audit.models import AuditEvent
from app.modules.audit.service import (
    add_history,
    all_for_patient,
    for_patient,
    has_event,
    history,
    history_values,
    record,
    scrub_names,
)

__all__ = ["AuditEvent", "add_history", "all_for_patient", "for_patient", "has_event", "history", "history_values",
           "record", "scrub_names"]
