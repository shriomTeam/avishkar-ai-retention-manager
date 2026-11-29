"""Connector contract. Each PMS implements PmsConnector and returns normalized data."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Protocol


@dataclass
class GuestDTO:
    external_id: str
    first_name: str
    last_name: str
    email: str | None
    phone: str | None  # raw, normalized later
    sms_opt_in: bool
    email_opt_in: bool
    updated_at: datetime | None = None


@dataclass
class AppointmentDTO:
    external_id: str
    guest_external_id: str
    service_name: str
    provider_name: str | None
    start_at: datetime  # timezone-aware (UTC)
    booked_at: datetime | None
    status: str  # booked | closed | no_show | cancelled | other
    price: Decimal | None


@dataclass
class PackageDTO:
    external_id: str
    kind: str  # package | membership
    name: str
    sessions_remaining: int
    expires_at: datetime | None
    active: bool = True


@dataclass
class CenterDTO:
    external_id: str
    name: str
    timezone: str = ""
    extra: dict = field(default_factory=dict)


class PmsConnector(Protocol):
    provider: str

    def list_centers(self) -> list[CenterDTO]: ...

    def iter_guests(self, center_id: str, updated_since: datetime | None) -> Iterator[GuestDTO]: ...

    def get_guest(self, guest_id: str) -> GuestDTO: ...

    def iter_appointments(self, center_id: str, start: datetime, end: datetime) -> Iterator[AppointmentDTO]: ...

    def list_packages(self, guest_id: str, center_id: str) -> list[PackageDTO]: ...
