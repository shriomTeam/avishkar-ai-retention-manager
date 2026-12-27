"""The normalizer: the one place where canonical events from any pipe become rows in the canonical tables.

ApiPoller, WebhookReceiver and CsvIngestor all end here, so analytics, rules and dashboards see one shape.
"""

import logging
import uuid
from collections import Counter
from collections.abc import Callable, Iterable

from sqlalchemy.orm import Session

from app.modules import patients
from app.modules.connectors import (
    AppointmentDTO,
    CanonicalEvent,
    GuestDTO,
    InventoryDTO,
    PackageDTO,
    SaleDTO,
    ServiceDTO,
    StaffDTO,
)
from app.modules.sync.history import History

log = logging.getLogger(__name__)


class Normalizer:
    """Apply canonical events for one clinic and one source platform.

    `resolve_client(external_id) -> GuestDTO | None` is used when an appointment or sale names a client we have
    not seen (the poller fetches it). Without it, a placeholder patient is created and filled in later.

    `keep_blanks` is for uploaded files: an empty or missing value there means "the file does not say", so it never
    replaces what is stored. An API or webhook is the platform's own record, where an empty value means removed.
    """

    def __init__(self, db: Session, tenant_id: uuid.UUID, source: str,
                 resolve_client: Callable[[str], GuestDTO | None] | None = None, keep_blanks: bool = False):
        self.db, self.tenant_id, self.source = db, tenant_id, source
        self.keep_blanks = keep_blanks
        self.resolve_client = resolve_client
        self.stats: Counter[str] = Counter()
        self.touched: set[uuid.UUID] = set()  # patients whose derived stats must be recomputed
        self._patients: dict[str, object] = {}
        self._erased: set[str] = set()  # this platform's ids for anonymised people
        self.history = History(db, tenant_id, source, via="file" if keep_blanks else "platform")

    def record_history(self) -> None:
        """Call once after the last event: what changed goes on each patient's timeline."""
        self.history.record()

    def forget_cache(self) -> None:
        self._patients.clear()

    def apply(self, events: Iterable[CanonicalEvent]) -> Counter:
        for e in events:
            self.apply_one(e)
        return self.stats

    def apply_one(self, e: CanonicalEvent) -> None:
        if e.op == "delete":
            if e.entity == "appointment":
                self.history.see_appointment(e.external_id)
            if patients.deactivate_record(self.db, e.entity, self.tenant_id, self.source, e.external_id):
                self.stats[f"{e.entity}_deleted"] += 1
            return
        handler = {
            GuestDTO: self._client, AppointmentDTO: self._appointment, SaleDTO: self._sale,
            PackageDTO: self._package, StaffDTO: self._staff, ServiceDTO: self._service,
            InventoryDTO: self._inventory,
        }.get(type(e.payload))
        if handler is None:
            self.stats["skipped"] += 1
            return
        handler(e.payload)

    def _given(self, **fields) -> dict:
        """The fields to write: all of them, or only those an uploaded file filled in."""
        return {k: v for k, v in fields.items() if v not in (None, "")} if self.keep_blanks else fields

    # ----- entities -----

    def _refuse(self, external_id: str) -> None:
        if external_id not in self._erased:
            self._erased.add(external_id)
            self.stats["anonymised_skipped"] += 1

    def _client(self, g: GuestDTO):
        """Returns None for an anonymised person: nothing about them is saved."""
        if g.external_id in self._erased:
            return None
        known = patients.find_patient_by_external(self.db, self.tenant_id, self.source, g.external_id)
        match = None
        if known is None or not (known.email or known.phone):  # someone new to us, or not identified until now
            match = patients.erased_match(self.db, self.tenant_id, self.source, g.external_id, g.first_name,
                                          g.last_name, g.email, g.phone)
        if match == "same":
            self._refuse(g.external_id)
            return None
        self.history.see_client(g.external_id)
        p = patients.upsert_patient(
            self.db, self.tenant_id, self.source, g.external_id,
            **self._given(first_name=g.first_name, last_name=g.last_name, email=g.email,
                          phone=patients.normalize_phone(g.phone)),
            **{k: v for k, v in (("sms_opt_in", g.sms_opt_in), ("email_opt_in", g.email_opt_in)) if k not in g.no_column},
            **({"gender": g.gender} if g.gender else {}),  # a file without it must not wipe what we know
        )
        if match == "contact" and not patients.suppression(self.db, p.id):
            patients.suppress(self.db, p, "clinic_flag", "shares contact with an anonymised patient")
            self.stats["do_not_contact"] += 1
        self._patients[g.external_id] = p
        self.touched.add(p.id)
        self.stats["clients"] += 1
        return p

    def patient_for(self, external_id: str | None, fallback: GuestDTO | None = None):
        """Find the patient. If missing, create it from `fallback` (client details found on the same row of
        an appointment file) before falling back to an empty placeholder."""
        if not external_id or external_id in self._erased:
            return None
        self.history.see_client(external_id)
        p = self._patients.get(external_id) or patients.find_patient_by_external(
            self.db, self.tenant_id, self.source, external_id)
        if p is None and self.resolve_client:
            dto = self.resolve_client(external_id)
            if dto:
                return self._client(dto)
        if p is None and fallback is not None:
            return self._client(fallback)
        if p is None and patients.erased_match(self.db, self.tenant_id, self.source, external_id) == "same":
            self._refuse(external_id)
            return None
        if p is None:  # placeholder; a later client event or sync fills in the name and consent
            p = patients.upsert_patient(self.db, self.tenant_id, self.source, external_id)
            self.stats["placeholder_clients"] += 1
        self._patients[external_id] = p
        return p

    def _appointment(self, a: AppointmentDTO):
        p = self.patient_for(a.guest_external_id, a.guest)
        if p is None and a.guest_external_id in self._erased:
            return
        if a.guest and a.guest.gender:  # the client may be known from an earlier file that did not say
            p.gender = a.guest.gender
        fields = self._given(service_name=a.service_name, service_category=a.service_category,
                             provider_name=a.provider_name, start_at=a.start_at, booked_at=a.booked_at,
                             status=a.status, price=a.price)
        self.history.see_appointment(a.external_id)
        known = patients.find_appointment_by_external(self.db, self.tenant_id, self.source, a.external_id)
        if a.booking_channel and (known is None or known.booking_channel_by != "staff"):
            fields.update(booking_channel=a.booking_channel, booking_channel_by="file")
        if self.keep_blanks and a.status_inferred:
            if known is not None and known.status != "booked":
                del fields["status"]  # a guess must not undo a cancellation, a no-show or a visit
        patients.upsert_appointment(self.db, self.tenant_id, self.source, a.external_id, patient_id=p.id, **fields)
        self.touched.add(p.id)
        self.stats["appointments"] += 1

    def _sale(self, s: SaleDTO):
        p = self.patient_for(s.guest_external_id)
        if p is None and s.guest_external_id in self._erased:
            return
        patients.upsert_sale(
            self.db, self.tenant_id, self.source, s.external_id, **self._given(patient_id=p.id if p else None),
            number=s.number, sold_at=s.sold_at, total=s.total, status=s.status,
            lines=[{"name": li.name, "item_type": li.item_type, "quantity": str(li.quantity),
                    "amount": str(li.amount), "staff_name": li.staff_name} for li in s.lines],
        )
        if p:
            self.touched.add(p.id)
        self.stats["sales"] += 1

    def _package(self, pk: PackageDTO):
        p = self.patient_for(pk.guest_external_id)
        if p is None:
            self.stats["skipped"] += 1
            return
        patients.upsert_package(
            self.db, self.tenant_id, self.source, pk.external_id, patient_id=p.id, kind=pk.kind, name=pk.name,
            sessions_remaining=pk.sessions_remaining, expires_at=pk.expires_at, active=pk.active,
        )
        self.stats["packages"] += 1

    def _staff(self, s: StaffDTO):
        patients.upsert_staff(self.db, self.tenant_id, self.source, s.external_id, first_name=s.first_name,
                              last_name=s.last_name, role=s.role, email=s.email, active=s.active)
        self.stats["staff"] += 1

    def _service(self, s: ServiceDTO):
        patients.upsert_service(self.db, self.tenant_id, self.source, s.external_id, name=s.name,
                                category=s.category, duration_minutes=s.duration_minutes, price=s.price,
                                active=s.active)
        self.stats["services"] += 1

    def _inventory(self, i: InventoryDTO):
        patients.upsert_inventory(self.db, self.tenant_id, self.source, i.external_id, name=i.name,
                                  category=i.category, quantity=i.quantity, as_of=i.as_of)
        self.stats["inventory"] += 1
