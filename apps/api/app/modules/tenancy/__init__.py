"""Tenancy module: clinics (tenants) and their users. Public interface only."""

from app.modules.tenancy.models import Role, Tenant, User
from app.modules.tenancy.service import (
    RULE_SETTINGS,
    TeamError,
    add_user,
    change_role,
    check_region_timezone,
    create_role,
    create_tenant_with_owner,
    currency,
    default_timezone,
    demo_mode,
    get_tenant,
    get_tenant_by_sms_number,
    is_sender_name,
    list_tenants,
    list_users,
    lock_users,
    merge_settings,
    money_text,
    normalize_sms_number,
    normalize_sms_sender,
    quiet_hours_off,
    read_settings,
    remove_user,
    sending_paused,
    set_sending_paused,
    set_sms_number,
    set_user_email,
    tenant_lang,
    tenant_setting,
    update_settings,
    validate_timezone,
)

__all__ = [
    "currency", "money_text",
    "RULE_SETTINGS", "Role", "create_role", "TeamError", "demo_mode", "quiet_hours_off", "sending_paused", "set_sending_paused", "tenant_lang", "Tenant", "User", "add_user", "set_user_email", "change_role", "read_settings", "remove_user", "update_settings", "normalize_sms_number", "validate_timezone", "default_timezone", "check_region_timezone", "create_tenant_with_owner", "get_tenant",
    "get_tenant_by_sms_number", "is_sender_name", "normalize_sms_sender", "list_tenants", "list_users", "lock_users", "tenant_setting", "merge_settings", "set_sms_number",
]
