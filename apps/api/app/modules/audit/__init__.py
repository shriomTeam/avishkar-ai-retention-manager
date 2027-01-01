"""Audit module: append-only event log. Public interface: record(), history(), for_patient(), scrub_names()."""

from app.modules.audit.models import AccessLog, AuditEvent
from app.modules.audit.service import (
    access_log,
    access_log_people,
    add_history,
    all_for_patient,
    for_patient,
    has_event,
    history,
    history_values,
    record,
    record_access_open,
    scrub_names,
)

__all__ = ["AccessLog", "access_log", "access_log_people", "record_access_open", "AuditEvent", "add_history", "all_for_patient", "for_patient", "has_event", "history", "history_values",
           "record", "scrub_names"]
