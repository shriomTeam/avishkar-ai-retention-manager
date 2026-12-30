"""What an import or a sync changed, for the patient timeline.

Each row is noted the first time it is touched and compared once, after the last event. So a file that says the same
client or visit twice, or the same file uploaded again, adds nothing.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules import audit, patients

CLIENT_FIELDS = ("first_name", "last_name", "email", "phone", "gender", "sms_opt_in", "email_opt_in", "whatsapp_opt_in")
APPOINTMENT_FIELDS = ("status", "start_at", "booked_at", "price", "service_name", "service_category", "provider_name",
                      "booking_channel")


def _state(row, fields) -> dict | None:
    return None if row is None else {f: getattr(row, f) for f in fields}


class History:
    def __init__(self, db: Session, tenant_id: uuid.UUID, source: str, via: str):
        self.db, self.tenant_id, self.source, self.via = db, tenant_id, source, via
        self._clients: dict[str, dict | None] = {}
        self._appointments: dict[str, dict | None] = {}
        self._events: list[dict] = []

    def see_client(self, external_id: str, row) -> None:
        """`row` is the stored client before this change, or None."""
        if external_id not in self._clients:
            self._clients[external_id] = _state(row, CLIENT_FIELDS)

    def see_appointment(self, external_id: str, row) -> None:
        if external_id not in self._appointments:
            self._appointments[external_id] = _state(row, APPOINTMENT_FIELDS)

    def _current(self, model, external_ids: list[str]):
        """The rows as the database has them now (rounded prices and all), so they compare fairly with before."""
        for i in range(0, len(external_ids), 1000):
            yield from self.db.scalars(select(model).where(
                model.tenant_id == self.tenant_id, model.source == self.source,
                model.external_id.in_(external_ids[i:i + 1000])).execution_options(populate_existing=True))

    def record(self) -> None:
        self.db.flush()
        for p in self._current(patients.Patient, list(self._clients)):
            self._client(p, self._clients[p.external_id])
        for a in self._current(patients.Appointment, list(self._appointments)):
            self._appointment(a, self._appointments[a.external_id])
        audit.add_history(self.db, self._events)
        self._events.clear()
        self._clients.clear()
        self._appointments.clear()

    def _add(self, patient_id: uuid.UUID, event_type: str, key: str | None = None, **meta) -> None:
        at = meta.pop("at", None)
        self._events.append(audit.history_values(self.tenant_id, patient_id, event_type, key=key,
                                                 meta={"via": self.via, **meta, **({"at": at} if at else {})}))

    def _client(self, p, before: dict | None) -> None:
        if before is None:
            self._add(p.id, "record_added", key=f"added:{p.id}")
            return
        changed = [f for f in CLIENT_FIELDS if getattr(p, f) != before[f]]
        if changed:
            consent = [f for f in changed if f.endswith("_opt_in")]
            self._add(p.id, "record_changed", fields=[f for f in changed if f not in consent],
                      consent_on=[f.removesuffix("_opt_in") for f in consent if getattr(p, f)],
                      consent_off=[f.removesuffix("_opt_in") for f in consent if not getattr(p, f)])

    def _appointment(self, a, before: dict | None) -> None:
        ref = {"appointment_id": str(a.id)}
        new = before is None
        status_changed = not new and a.status != before["status"]
        if (new and (a.status == "booked" or a.booked_at)) or (not new and a.booked_at and not before["booked_at"]):
            self._add(a.patient_id, "booked", key=f"booked:{a.id}", **ref)
        if a.status == "closed" and (new or status_changed or a.start_at != before["start_at"]):
            self._add(a.patient_id, "visit", key=f"visit:{a.id}:{int(a.start_at.timestamp())}",
                      at=a.start_at.isoformat(), **ref)
        elif a.status == "no_show" and (new or status_changed):
            self._add(a.patient_id, "no_show", at=a.start_at.isoformat(), **ref)
        elif a.status == "cancelled" and (new or status_changed):
            self._add(a.patient_id, "booking_cancelled", **ref)
        if not new:
            changed = [f for f in APPOINTMENT_FIELDS if f != "status" and getattr(a, f) != before[f]]
            if status_changed and a.status not in ("closed", "no_show", "cancelled"):
                changed.insert(0, "status")
            if changed:
                self._add(a.patient_id, "booking_changed", fields=changed, **ref)
