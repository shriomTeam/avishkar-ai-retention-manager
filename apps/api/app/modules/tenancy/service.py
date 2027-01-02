import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import permissions as perm
from app.core.config import get_settings
from app.modules.tenancy.models import Role, Tenant, User


def get_user_by_email(db: Session, email: str, *, lock: bool = False) -> User | None:
    """`lock` is for signing in: it waits for a correction of the email that is under way, and then does not find
    the old address. The lock must be in this query, not taken afterwards."""
    stmt = select(User).where(User.email == email.lower())
    return db.scalar(stmt.with_for_update() if lock else stmt)


def get_user(db: Session, user_id: uuid.UUID) -> User | None:
    return db.get(User, user_id)


def get_tenant(db: Session, tenant_id: uuid.UUID) -> Tenant:
    t = db.get(Tenant, tenant_id)
    if t is None:
        raise LookupError("tenant not found")
    return t


def list_tenants(db: Session) -> list[Tenant]:
    return list(db.scalars(select(Tenant)))


def get_tenant_by_sms_number(db: Session, number: str) -> Tenant | None:
    return db.scalar(select(Tenant).where(Tenant.sms_from_number == number))


def list_users(db: Session, tenant_id: uuid.UUID) -> list[User]:
    return list(db.scalars(select(User).where(User.tenant_id == tenant_id).order_by(User.created_at)))


def lock_users(db: Session, tenant_id: uuid.UUID) -> list[User]:
    """The clinic's users, held until the transaction ends: none of them can sign in meanwhile."""
    return list(db.scalars(select(User).where(User.tenant_id == tenant_id).order_by(User.created_at)
                           .with_for_update().execution_options(populate_existing=True)))


BUILT_IN_ROLES = ("owner", "staff")
RESERVED_ROLE_NAMES = ("owner", "account owner", "staff", "front desk", "support")
MAX_ROLES = 20


def _role_fields(db: Session, tenant_id: uuid.UUID, role: str, role_id: uuid.UUID | None) -> dict:
    """What to store for a user. A custom role must belong to the same clinic."""
    if role in BUILT_IN_ROLES:
        return {"role": role, "custom_role_id": None}
    if role != "custom" or role_id is None:
        raise ValueError("Choose a role")
    custom = db.get(Role, role_id)
    if custom is None or custom.tenant_id != tenant_id:
        raise ValueError("Role not found")
    return {"role": "custom", "custom_role_id": custom.id}


def add_user(db: Session, tenant_id: uuid.UUID, email: str, name: str, role: str,
             role_id: uuid.UUID | None = None) -> User:
    fields = _role_fields(db, tenant_id, role, role_id)
    email = email.lower().strip()
    if get_user_by_email(db, email):
        raise ValueError("user already exists")
    u = User(tenant_id=tenant_id, email=email, name=name, **fields)
    db.add(u)
    db.flush()
    return u


def set_user_email(db: Session, user: User, email: str) -> None:
    if get_user_by_email(db, email):
        raise ValueError("user already exists")
    user.email = email.lower().strip()
    db.flush()


def list_roles(db: Session, tenant_id: uuid.UUID) -> list[Role]:
    return list(db.scalars(select(Role).where(Role.tenant_id == tenant_id).order_by(Role.name)))


def _role_values(db: Session, tenant_id: uuid.UUID, name: str, permissions: list[str], own_id=None) -> tuple[str, list]:
    name = " ".join(name.split())
    if not 1 <= len(name) <= 60:
        raise TeamError("A role name must be 1 to 60 characters")
    if name.lower() in RESERVED_ROLE_NAMES:
        raise TeamError("This role name is already used")
    if any(r.id != own_id and r.name.lower() == name.lower() for r in list_roles(db, tenant_id)):
        raise TeamError("This role name is already used")
    try:
        chosen = perm.expand(permissions)
    except ValueError as exc:
        raise TeamError(str(exc)) from None
    if not chosen:
        raise TeamError("Choose at least one permission")
    return name, chosen


def get_role(db: Session, tenant_id: uuid.UUID, role_id: uuid.UUID) -> Role:
    r = db.get(Role, role_id)
    if r is None or r.tenant_id != tenant_id:
        raise LookupError("role not found")
    return r


def create_role(db: Session, tenant_id: uuid.UUID, name: str, permissions: list[str]) -> Role:
    if len(list_roles(db, tenant_id)) >= MAX_ROLES:
        raise TeamError("A clinic can have at most 20 roles of its own")
    name, chosen = _role_values(db, tenant_id, name, permissions)
    r = Role(tenant_id=tenant_id, name=name, permissions=chosen)
    db.add(r)
    db.flush()
    return r


def update_role(db: Session, tenant_id: uuid.UUID, role_id: uuid.UUID, name: str, permissions: list[str]) -> Role:
    r = get_role(db, tenant_id, role_id)
    r.name, r.permissions = _role_values(db, tenant_id, name, permissions, own_id=r.id)
    db.flush()
    return r


def delete_role(db: Session, tenant_id: uuid.UUID, role_id: uuid.UUID) -> Role:
    r = get_role(db, tenant_id, role_id)
    if any(u.custom_role_id == r.id for u in list_users(db, tenant_id)):
        raise TeamError("People still have this role. Give them another role first")
    db.delete(r)
    db.flush()
    return r


def create_tenant_with_owner(db: Session, name: str, location: str, owner_email: str, owner_name: str) -> Tenant:
    # The EU server serves French clinics, so a new clinic there starts in French, in euros, on Paris time.
    eu = get_settings().region == "eu"
    t = Tenant(name=name, location=location, timezone=default_timezone(),
               settings={"currency": "EUR", "language": "fr"} if eu else {})
    db.add(t)
    db.flush()
    add_user(db, t.id, owner_email, owner_name, "owner")
    return t


def tenant_setting(tenant: Tenant, key: str):
    """Tenant override first, then the global default from Settings."""
    if key in (tenant.settings or {}):
        return tenant.settings[key]
    return getattr(get_settings(), key)


class TeamError(Exception):
    """A rule about team members was broken. The API turns it into a 400 or 409 answer."""


def _owner_count(db: Session, tenant_id: uuid.UUID) -> int:
    return len([u for u in list_users(db, tenant_id) if u.role == "owner"])


def change_role(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, role: str,
                role_id: uuid.UUID | None = None) -> User:
    try:
        fields = _role_fields(db, tenant_id, role, role_id)
    except ValueError as exc:
        raise TeamError(str(exc)) from None
    u = db.get(User, user_id)
    if u is None or u.tenant_id != tenant_id:
        raise LookupError("user not found")
    if u.role == "owner" and role != "owner" and _owner_count(db, tenant_id) <= 1:
        raise TeamError("A clinic needs at least one owner")
    u.role, u.custom_role_id = fields["role"], fields["custom_role_id"]
    db.flush()
    return u


def remove_user(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, acting_user_id: uuid.UUID) -> User:
    u = db.get(User, user_id)
    if u is None or u.tenant_id != tenant_id:
        raise LookupError("user not found")
    if u.id == acting_user_id:
        raise TeamError("You cannot remove yourself")
    if u.role == "owner" and _owner_count(db, tenant_id) <= 1:
        raise TeamError("A clinic needs at least one owner")
    db.delete(u)
    return u


# ---------- clinic settings ----------

# Rule settings that a clinic may change, with allowed ranges. Stored in tenants.settings (JSON).
RULE_SETTINGS = {
    "dormant_days": (14, 730),  # up to two years: dental recalls are every 6 months
    "attribution_days": (1, 90),
    "today_digest_size": (1, 50),
    "max_messages_per_patient_per_7d": (1, 5),
}


def demo_mode(tenant: Tenant) -> dict:
    """Demo / test mode: every text and email goes to these contacts instead of the patient."""
    st = tenant.settings or {}
    return {"enabled": bool(st.get("demo_mode")), "phone": st.get("demo_phone") or None,
            "email": st.get("demo_email") or None}


CURRENCY_SYMBOLS = {"USD": "$", "EUR": "€", "GBP": "£", "CHF": "CHF ", "CAD": "CA$"}


INDUSTRIES = ("medspa", "aesthetic")  # dental is not offered yet: no dental clinic data to set its defaults


def industry(tenant: Tenant) -> str:
    """The clinic's kind of practice. It picks the defaults of the Dormant recovery estimate. Med spa until set."""
    v = (tenant.settings or {}).get("industry")
    return v if v in INDUSTRIES else "medspa"


def currency(tenant: Tenant) -> str:
    """The currency of the clinic's prices and sales. US dollars until an owner chooses another."""
    v = (tenant.settings or {}).get("currency")
    return v if v in CURRENCY_SYMBOLS else "USD"


def money_text(tenant: Tenant, value) -> str:
    """"€1,235", for the short English lines the API writes. The web app formats its own amounts."""
    return f"{CURRENCY_SYMBOLS[currency(tenant)]}{value:,.0f}"


LANGUAGES = ("en", "fr")


def tenant_lang(tenant: Tenant) -> str:
    """The language of the clinic's patient messages (texts, emails, AI drafts). English unless an owner chose French."""
    v = (tenant.settings or {}).get("language")
    return v if v in LANGUAGES else "en"


def quiet_hours_off(tenant: Tenant) -> bool:
    """Test switch (Settings, owner only). While on, texts are not held for the 9:00 to 21:00 quiet hours.
    It does nothing in production, whatever was saved."""
    return quiet_hours_switch_shown() and bool((tenant.settings or {}).get("quiet_hours_off"))


def quiet_hours_switch_shown() -> bool:
    return get_settings().env.lower() not in ("prod", "production")


def sending_paused(tenant: Tenant) -> bool:
    """"Pause all messages" is on: nothing is sent to patients, except the HELP answer carriers require."""
    return bool((tenant.settings or {}).get("sending_paused"))


def set_sending_paused(db: Session, tenant: Tenant, paused: bool) -> None:
    tenant.settings = {**(tenant.settings or {}), "sending_paused": paused}
    db.flush()


def read_settings(tenant: Tenant) -> dict:
    out = {k: int(tenant_setting(tenant, k)) for k in RULE_SETTINGS}
    out["booking_url"] = tenant_setting(tenant, "booking_url") or ""
    out["review_url"] = tenant_setting(tenant, "review_url") or ""
    d = demo_mode(tenant)
    out.update(demo_mode=d["enabled"], demo_phone=d["phone"] or "", demo_email=d["email"] or "")
    out["quiet_hours_off"] = quiet_hours_off(tenant)
    out["quiet_hours_switch"] = quiet_hours_switch_shown()
    out["language"] = tenant_lang(tenant)
    out["currency"] = currency(tenant)
    out["industry"] = industry(tenant)
    return out


def update_settings(db: Session, tenant: Tenant, *, name: str, location: str, timezone: str,
                    sms_from_number: str | None, hipaa_baa_signed_at, rules: dict) -> list[str]:
    """Apply changes. Returns the names of the fields that changed (for the audit log)."""
    changed = []

    def set_attr(field, value):
        if getattr(tenant, field) != value:
            setattr(tenant, field, value)
            changed.append(field)

    set_attr("name", name)
    set_attr("location", location)
    set_attr("timezone", timezone)
    set_attr("sms_from_number", sms_from_number or None)
    set_attr("hipaa_baa_signed_at", hipaa_baa_signed_at)
    before = read_settings(tenant)  # effective values, including defaults
    current = dict(tenant.settings or {})
    merged = {**current, **rules}
    if merged != current:
        tenant.settings = merged  # new dict: SQLAlchemy does not see in-place changes to JSON
        changed += [k for k in rules if before.get(k) != rules[k]]
    db.flush()
    return changed


def default_timezone() -> str:
    return "Europe/Paris" if get_settings().region == "eu" else "America/Phoenix"


def check_region_timezone(value: str) -> str:
    """A European clinic must not be created on the US server: its data would be stored in the United States."""
    if get_settings().region == "us" and value.startswith("Europe/"):
        raise ValueError("This server stores data in the United States. Create a European clinic on the EU server")
    return value


def validate_timezone(value: str) -> str:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError("Unknown time zone. Use a name like America/Phoenix") from None
    return value


def normalize_sms_number(value: str | None) -> str | None:
    import re

    v = re.sub(r"[\s.()\-]", "", value or "")  # people write +33 6 12 34 56 78
    if v and not re.fullmatch(r"\+[1-9]\d{7,14}", v):
        raise ValueError("Phone number must be in international format, for example +16025550100")
    return v or None


def is_sender_name(sender: str | None) -> bool:
    """A sender name ("Clinique X") and not a phone number. French marketing texts use one."""
    return bool(sender) and not sender.startswith("+")


def normalize_sms_sender(value: str | None) -> str | None:
    """A clinic's sender: a phone number, or on the EU server also a name of 3 to 11 letters, digits or spaces."""
    import re

    v = (value or "").strip()
    if get_settings().region == "eu" and re.fullmatch(r"(?=.*[A-Za-z])[A-Za-z0-9 ]{3,11}", v):
        return v
    return normalize_sms_number(v)


def merge_settings(db: Session, tenant: Tenant, values: dict) -> list[str]:
    """Save more clinic settings (for example the email sender). Returns the keys that changed."""
    current = dict(tenant.settings or {})
    changed = [k for k, v in values.items() if current.get(k, getattr(get_settings(), k, None)) != v]  # a key may have no global default
    if changed:
        tenant.settings = {**current, **values}
        db.flush()
    return changed


def whatsapp_covered_by_sms(tenant: Tenant) -> bool:
    """An owner confirmed that patients who agreed to texts agreed to WhatsApp too. Off until they do."""
    return bool((tenant.settings or {}).get("whatsapp_covered_by_sms"))


def get_tenant_by_whatsapp_number(db: Session, number: str) -> Tenant | None:
    return db.scalar(select(Tenant).where(Tenant.whatsapp_from_number == number)) if number else None


def set_whatsapp_number(db: Session, tenant: Tenant, number: str | None) -> None:
    """Set the clinic's WhatsApp sender. A sender belongs to one clinic only."""
    other = get_tenant_by_whatsapp_number(db, number or "")
    if other is not None and other.id != tenant.id:
        raise ValueError("This number is already used by another clinic")
    tenant.whatsapp_from_number = number or None
    db.flush()


def set_sms_number(db: Session, tenant: Tenant, number: str | None) -> None:
    """Set the clinic's Twilio number. A number belongs to one clinic only."""
    if number:
        other = get_tenant_by_sms_number(db, number)
        if other is not None and other.id != tenant.id:
            raise ValueError("This number is already used by another clinic")
    tenant.sms_from_number = number or None
    db.flush()
