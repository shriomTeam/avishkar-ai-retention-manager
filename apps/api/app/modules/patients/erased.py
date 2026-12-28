"""What we remember about an anonymised person, so a later file or sync cannot bring them back.

Only keyed hashes are kept (HMAC with a key from SECRETS_KEY): the values cannot be read back, but they are still
personal data, because a value can be tested against them. Changing SECRETS_KEY ends the matching.
"""

import hashlib
import hmac
import re
import unicodedata
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.modules.patients.models import ErasedIdentity, Patient


def name_key(first: str | None, last: str | None) -> str:
    """The same for "Zoé DUPONT", "Dupont Zoe" and "zoe  dupont"."""
    text = unicodedata.normalize("NFKD", f"{first or ''} {last or ''}").casefold()
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(sorted(re.findall(r"\w+", text)))


def _values(source: str, external_id: str | None, first: str | None, last: str | None, email: str | None,
            phone: str | None) -> dict[str, str]:
    from app.modules.patients.service import normalize_phone

    digits = "".join(ch for ch in phone or "" if ch.isdigit())
    found = {
        "source_id": f"{source}:{external_id}" if external_id else "",
        "name": name_key(first, last),
        "email": (email or "").strip().casefold(),
        "phone": normalize_phone(phone) or (digits if len(digits) >= 6 else ""),
    }
    return {k: v for k, v in found.items() if v}


def _digest(tenant_id: uuid.UUID, kind: str, value: str) -> str:
    key = hashlib.sha256(b"erased-identity:" + get_settings().secrets_key.encode()).digest()
    return hmac.new(key, f"{tenant_id}|{kind}|{value}".encode(), hashlib.sha256).hexdigest()


def remember_erased(db: Session, p: Patient) -> None:
    """Call before the identifiers are wiped."""
    for kind, value in _values(p.source, p.external_id, p.first_name, p.last_name, p.email, p.phone).items():
        db.add(ErasedIdentity(tenant_id=p.tenant_id, patient_id=p.id, kind=kind, digest=_digest(p.tenant_id, kind, value)))
    db.flush()


def any_erased(db: Session, tenant_id: uuid.UUID) -> bool:
    return db.scalar(select(ErasedIdentity.patient_id).where(ErasedIdentity.tenant_id == tenant_id).limit(1)) is not None


def erased_match(db: Session, tenant_id: uuid.UUID, source: str, external_id: str | None, first: str | None = None,
                 last: str | None = None, email: str | None = None, phone: str | None = None) -> str | None:
    """"same": this is an anonymised person (their ID, or their name with their email or phone and neither of the two
    different; an ID we made from the email or phone counts only if the name does not differ): do not import. "contact": an email or phone matches, perhaps a relative: import, but do not contact.
    Else None."""
    values = _values(source, external_id, first, last, email, phone)
    digests = {_digest(tenant_id, kind, value): kind for kind, value in values.items()}
    if not digests:
        return None
    hits: dict[uuid.UUID, set[str]] = {}
    for pid, digest in db.execute(select(ErasedIdentity.patient_id, ErasedIdentity.digest).where(
            ErasedIdentity.tenant_id == tenant_id, ErasedIdentity.digest.in_(list(digests)))):
        hits.setdefault(pid, set()).add(digests[digest])
    stored: dict[uuid.UUID, set[str]] = {}  # which of email and phone each of them had
    if hits:
        for pid, kind in db.execute(select(ErasedIdentity.patient_id, ErasedIdentity.kind).where(
                ErasedIdentity.tenant_id == tenant_id, ErasedIdentity.patient_id.in_(list(hits)))):
            stored.setdefault(pid, set()).add(kind)
    # A file with no id column gets an id made from the email or phone ("h:..."), which relatives share.
    made_up = (external_id or "").startswith("h:")
    for pid, kinds in hits.items():
        # A father and son can share a name and a phone: a different email says they are two people.
        differs = (stored.get(pid, set()) & set(values) & {"email", "phone"}) - kinds
        other_name = "name" in values and "name" in stored.get(pid, set()) and "name" not in kinds
        by_id = "source_id" in kinds and not (made_up and other_name)
        if by_id or ("name" in kinds and kinds & {"email", "phone"} and not differs):
            return "same"
    return "contact" if any(kinds & {"email", "phone"} for kinds in hits.values()) else None
