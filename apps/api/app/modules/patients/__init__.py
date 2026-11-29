"""Patients module: patient profiles, appointments and packages (the retention data foundation)."""

from app.modules.patients.models import Appointment, Patient, PatientPackage, RiskSnapshot
from app.modules.patients.service import (
    Features,
    apply_assessment,
    count_opted_in_sms,
    find_patient_by_email,
    find_patient_by_external,
    find_patient_by_phone,
    get_patient,
    get_patients,
    iter_features,
    list_segment,
    mark_email_opted_out,
    mark_sms_opted_in,
    mark_sms_opted_out,
    normalize_us_phone,
    recompute_stats,
    save_snapshot,
    segment_counts,
    snapshot_before,
    upsert_appointment,
    upsert_package,
    upsert_patient,
)

__all__ = [
    "Appointment", "Patient", "PatientPackage", "RiskSnapshot", "Features", "apply_assessment",
    "count_opted_in_sms", "find_patient_by_email", "find_patient_by_external", "find_patient_by_phone", "get_patient", "get_patients",
    "iter_features", "list_segment", "mark_email_opted_out", "mark_sms_opted_in", "mark_sms_opted_out", "normalize_us_phone",
    "recompute_stats", "save_snapshot", "segment_counts", "snapshot_before", "upsert_appointment",
    "upsert_package", "upsert_patient",
]
