"""Audit module: append-only event log. Public interface: record()."""

from app.modules.audit.models import AuditEvent
from app.modules.audit.service import DELETED_PATIENT, PATIENT, for_patient, record, summary_text

__all__ = ["AuditEvent", "record", "for_patient", "summary_text", "PATIENT", "DELETED_PATIENT"]
