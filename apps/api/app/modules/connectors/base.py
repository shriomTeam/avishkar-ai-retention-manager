"""Avishkar canonical data shapes and the three ingestion pipe contracts.

Every platform (Zenoti, Boulevard, Mindbody, Mangomint, ...) plugs in through one or more pipes:

    ApiPoller        - we pull data on a schedule (backfill + incremental sync)
    WebhookReceiver  - the platform pushes events in real time
    CsvIngestor      - a clinic uploads an export file (backfill / fallback)

Each pipe produces the same thing: canonical DTOs below, wrapped in CanonicalEvent. The normalizer in the
`sync` module writes those events to the canonical tables. Analytics, rules and dashboards never need to know
which platform or which pipe the data came from.
"""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Literal, Protocol, runtime_checkable

# ---------------------------------------------------------------------------
# Canonical entities. Field names are Avishkar's, never a vendor's.
# ---------------------------------------------------------------------------

AppointmentStatus = Literal["booked", "closed", "no_show", "cancelled", "other"]


@dataclass
class GuestDTO:
    """A client / guest / patient."""

    external_id: str
    first_name: str
    last_name: str
    email: str | None
    phone: str | None  # raw, normalized by the normalizer
    sms_opt_in: bool
    email_opt_in: bool
    updated_at: datetime | None = None
    gender: str | None = None  # f | m, None when the source does not say
    whatsapp_opt_in: bool | None = None  # None: the source does not say, so a stored answer stays
    # Consent fields the file has no column for. They read False above, but must not replace a stored value.
    no_column: frozenset[str] = frozenset()


@dataclass
class AppointmentDTO:
    external_id: str
    guest_external_id: str
    service_name: str
    provider_name: str | None
    start_at: datetime  # timezone-aware (UTC)
    booked_at: datetime | None
    status: str  # AppointmentStatus
    price: Decimal | None
    invoice_external_id: str | None = None
    guest: GuestDTO | None = None  # client details from the same file row; used only if the client is unknown
    service_category: str | None = None  # the export's service category (Planity: "Categorie prestation")
    status_inferred: bool = False  # the source did not say; `status` was guessed from the date
    booking_channel: str | None = None  # whatsapp | telephone | planity, only when the file says so


@dataclass
class SaleLineDTO:
    name: str
    item_type: str  # service | product | package | membership | giftcard | other
    quantity: Decimal = Decimal(1)
    amount: Decimal = Decimal(0)  # line total incl. tax, after discounts
    item_external_id: str | None = None
    staff_name: str | None = None


@dataclass
class SaleDTO:
    """A closed (or open) invoice. Real revenue: better than appointment list prices."""

    external_id: str
    guest_external_id: str | None
    sold_at: datetime
    total: Decimal
    status: str  # open | closed | refunded | void
    number: str | None = None
    lines: list[SaleLineDTO] = field(default_factory=list)


@dataclass
class PackageDTO:
    external_id: str
    kind: str  # package | membership
    name: str
    sessions_remaining: int
    expires_at: datetime | None
    active: bool = True
    guest_external_id: str | None = None  # set when the package arrives on its own (webhook, CSV)


@dataclass
class StaffDTO:
    external_id: str
    first_name: str
    last_name: str
    role: str | None = None
    email: str | None = None
    active: bool = True


@dataclass
class ServiceDTO:
    """A treatment / service in the clinic's catalog."""

    external_id: str
    name: str
    category: str | None = None
    duration_minutes: int | None = None
    price: Decimal | None = None
    active: bool = True


@dataclass
class InventoryDTO:
    external_id: str  # product code when the platform has no product id
    name: str
    category: str | None = None
    quantity: Decimal | None = None
    as_of: datetime | None = None


@dataclass
class CenterDTO:
    """A location of the clinic inside the platform."""

    external_id: str
    name: str
    timezone: str = ""
    extra: dict = field(default_factory=dict)


Entity = Literal["client", "appointment", "sale", "package", "staff", "service", "inventory"]
Payload = GuestDTO | AppointmentDTO | SaleDTO | PackageDTO | StaffDTO | ServiceDTO | InventoryDTO

ENTITY_OF: dict[type, str] = {
    GuestDTO: "client", AppointmentDTO: "appointment", SaleDTO: "sale", PackageDTO: "package",
    StaffDTO: "staff", ServiceDTO: "service", InventoryDTO: "inventory",
}


@dataclass
class CanonicalEvent:
    """One change to one canonical entity, from any pipe.

    `op="upsert"` carries a full DTO in `payload`. `op="delete"` needs only entity + external_id.
    """

    entity: str  # Entity
    op: Literal["upsert", "delete"]
    external_id: str
    payload: Payload | None = None
    occurred_at: datetime | None = None
    source_event: str | None = None  # vendor event name, e.g. "Invoice.Closed"

    @classmethod
    def upsert(cls, dto: Payload, occurred_at: datetime | None = None, source_event: str | None = None):
        return cls(ENTITY_OF[type(dto)], "upsert", dto.external_id, dto, occurred_at, source_event)

    @classmethod
    def delete(cls, entity: str, external_id: str, source_event: str | None = None):
        return cls(entity, "delete", external_id, None, None, source_event)


# ---------------------------------------------------------------------------
# Pipe contracts
# ---------------------------------------------------------------------------


@runtime_checkable
class ApiPoller(Protocol):
    """Pull pipe. Required: centers, clients, appointments. Optional methods are discovered with hasattr()."""

    provider: str

    def list_centers(self) -> list[CenterDTO]: ...

    def iter_guests(self, center_id: str, updated_since: datetime | None) -> Iterator[GuestDTO]: ...

    def get_guest(self, guest_id: str) -> GuestDTO: ...

    def iter_appointments(self, center_id: str, start: datetime, end: datetime) -> Iterator[AppointmentDTO]: ...

    def list_packages(self, guest_id: str, center_id: str) -> list[PackageDTO]: ...

    def close(self) -> None: ...

    # Optional, implement when the platform has them:
    #   iter_sales(center_id, start, end) -> Iterator[SaleDTO]
    #   list_staff(center_id) -> list[StaffDTO]
    #   list_services(center_id) -> list[ServiceDTO]
    #   list_inventory(center_id, as_of) -> list[InventoryDTO]


# Older name, kept so existing imports keep working.
PmsConnector = ApiPoller


class WebhookAuthError(Exception):
    """The request is not from the platform (bad signature or token). Answer 401/403, store nothing."""


@runtime_checkable
class WebhookReceiver(Protocol):
    """Push pipe. The receiver is pure: no DB, no HTTP. The `sync` module stores and applies its events."""

    provider: str

    def verify(self, headers: Mapping[str, str], body: bytes) -> None:
        """Raise WebhookAuthError when the request cannot be trusted."""

    def event_id(self, headers: Mapping[str, str], body: bytes) -> str:
        """A stable id for dedupe (platforms retry). Fall back to a hash of the body."""

    def parse(self, headers: Mapping[str, str], body: bytes) -> tuple[str, list[CanonicalEvent]]:
        """Return (vendor event type, canonical events). Unknown events return an empty list."""


@runtime_checkable
class CsvIngestor(Protocol):
    """File pipe. Turns rows of an export into canonical events."""

    provider: str
    entities: tuple[str, ...]  # which entities this ingestor understands

    def parse(self, entity: str, rows: Iterator[dict[str, str]]) -> Iterator[CanonicalEvent | str]:
        """Yield events, or a string describing a row that was skipped (shown to the user)."""
