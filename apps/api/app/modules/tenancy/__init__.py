"""Tenancy module: clinics (tenants) and their users. Public interface only."""

from app.modules.tenancy.models import Role, Tenant, User
from app.modules.tenancy.service import (
    RULE_SETTINGS,
    TeamError,
    add_user,
    change_role,
    create_role,
    create_tenant_with_owner,
    demo_mode,
    get_tenant,
    get_tenant_by_sms_number,
    get_tenant_by_whatsapp_number,
    list_tenants,
    list_users,
    merge_settings,
    normalize_sms_number,
    quiet_hours_off,
    read_settings,
    remove_user,
    set_sms_number,
    set_whatsapp_number,
    tenant_lang,
    tenant_setting,
    update_settings,
    validate_timezone,
    whatsapp_covered_by_sms,
)

__all__ = [
    "RULE_SETTINGS", "Role", "create_role", "TeamError", "demo_mode", "quiet_hours_off", "tenant_lang", "Tenant", "User", "add_user", "change_role", "read_settings", "remove_user", "update_settings", "normalize_sms_number", "validate_timezone", "create_tenant_with_owner", "get_tenant",
    "get_tenant_by_sms_number", "list_tenants", "list_users", "tenant_setting", "merge_settings", "set_sms_number",
    "get_tenant_by_whatsapp_number", "set_whatsapp_number", "whatsapp_covered_by_sms",
]
