"""Clinic services module: the one list of services a clinic sells, used by Nurture, admin criteria and templates."""

from app.modules.clinic_services import intervals
from app.modules.clinic_services.models import ClinicService
from app.modules.clinic_services.service import (
    ServiceError,
    all_services,
    ask_ai_again,
    by_key,
    create_service,
    delete_service,
    key_for,
    learn,
    list_services,
    save_from_file,
    sold,
    switched_off,
    update_service,
)

__all__ = ["ClinicService", "ServiceError", "all_services", "ask_ai_again", "by_key", "create_service", "delete_service",
           "intervals", "key_for", "learn", "list_services", "save_from_file", "sold", "switched_off",
           "update_service"]
