"""Zenoti: all three pipes. Based on docs.zenoti.com, v1 API.

ApiPoller (ZenotiConnector)
  Confirmed in the docs: `Authorization: apikey <key>`; paging (page, size<=100, page_info.total); guest list with
  `last_updated`; guest details with marketing opt-in flags; appointments by center (max 7 day window, end date
  exclusive); series packages; memberships; sales accrual report
  (POST /v1/reports/sales/accrual_basis/flat_file, list key `sales`, one row per invoice line, <=365 days);
  employees (/v1/centers/{id}/employees); services (/v1/Centers/{id}/services); product stock
  (/v1/inventory/stock, list key `list`); rate limit 60 calls a minute per organization.
  Assumed:
  - the numeric appointment `status` on the center endpoint uses the guest endpoint enum
    (NoShow=-2, Cancelled=-1, New=0, Closed=1, Checkin=2, Confirm=4);
  - the sales report request body takes `center_ids`, `start_date`, `end_date` (the docs' examples do; the schema
    table says `invoice_date`). Report dates are center-local; we store them as UTC.

WebhookReceiver (ZenotiWebhookReceiver)
  Confirmed: envelope keys `id`, `event_id`, `event_type`, `event_timestamp`, `data`; `Invoice.Closed` is a real
  event type; groups exist for Guest, Invoice, Appointment, Appointment Group, Employee, Guest Package and
  Guest Membership. Webhooks need the Zenoti API package (the clinic asks their CSM).
  Assumed: other event_type strings follow `Resource.Action` (we match on the resource word only, so spelling of
  the action does not matter); `data` holds the same object shape as the matching REST endpoint. Zenoti says
  requests are signed but does not document the header; set `webhook_signature_header` in the connection config
  once known. Until then the secret URL token is the trust boundary.

CsvIngestor (ZenotiCsvIngestor)
  Column names of Zenoti's guest, appointment and sales exports. Include the "Guest ID" column in exports so rows
  join the API data; without it rows are keyed by email or phone and may duplicate API patients.
"""

import logging
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from app.modules.connectors.base import (
    AppointmentDTO,
    CanonicalEvent,
    CenterDTO,
    GuestDTO,
    InventoryDTO,
    PackageDTO,
    SaleDTO,
    SaleLineDTO,
    ServiceDTO,
    StaffDTO,
)
from app.modules.connectors.csv_ingest import GenericCsvIngestor, norm
from app.modules.connectors.http import ConnectorError, RateLimitedClient
from app.modules.connectors.webhook_base import BaseWebhookReceiver

log = logging.getLogger(__name__)

STATUS_MAP = {-2: "no_show", -1: "cancelled", 0: "booked", 1: "closed", 2: "booked", 4: "booked"}
MAX_WINDOW_DAYS = 7
SALES_WINDOW_DAYS = 31
PAGE_SIZE = 100
ITEM_TYPES = {"service": "service", "product": "product", "package": "package", "membership": "membership",
              "giftcard": "giftcard", "gift card": "giftcard", "prepaid card": "giftcard"}


class ZenotiError(ConnectorError):
    pass


class ZenotiConnector:
    """ApiPoller for Zenoti."""

    provider = "zenoti"

    def __init__(self, api_key: str, base_url: str = "https://api.zenoti.com", calls_per_minute: int = 55):
        self._http = RateLimitedClient(
            base_url, {"Authorization": f"apikey {api_key}", "Accept": "application/json"},
            calls_per_minute, name="Zenoti", error=ZenotiError)

    def close(self) -> None:
        self._http.close()

    # ----- HTTP -----

    def _get(self, path: str, params: dict | None = None):
        return self._http.get(path, params)

    def _pages(self, path: str, key: str, params: dict) -> Iterator[dict]:
        page = 1
        while True:
            data = self._get(path, {**params, "page": page, "size": PAGE_SIZE})
            items = (data if isinstance(data, list) else (data or {}).get(key)) or []
            yield from items
            info = (data or {}).get("page_info") if isinstance(data, dict) else None
            total = (info or {}).get("total")
            if len(items) < PAGE_SIZE or (total is not None and page * PAGE_SIZE >= total):
                return
            page += 1

    # ----- required: centers, guests, appointments, packages -----

    def list_centers(self) -> list[CenterDTO]:
        out = []
        for c in self._pages("/v1/centers", "centers", {}):
            tz = (((c.get("location") or {}).get("time_zone")) or {}).get("standard_name", "")
            out.append(CenterDTO(c["id"], c.get("display_name") or c.get("name", ""), tz))
        return out

    def iter_guests(self, center_id: str, updated_since: datetime | None) -> Iterator[GuestDTO]:
        params = {"center_id": center_id}
        if updated_since:
            params["last_updated"] = updated_since.date().isoformat()
        for g in self._pages("/v1/guests", "guests", params):
            yield guest_dto(g)

    def get_guest(self, guest_id: str) -> GuestDTO:
        return guest_dto(self._get(f"/v1/guests/{guest_id}"))

    def iter_appointments(self, center_id: str, start: datetime, end: datetime) -> Iterator[AppointmentDTO]:
        cursor, last = start.date(), end.date()
        while cursor < last:
            window_end = min(cursor + timedelta(days=MAX_WINDOW_DAYS), last)
            data = self._get("/v1/appointments", {
                "center_id": center_id, "start_date": cursor.isoformat(),
                "end_date": window_end.isoformat(), "include_no_show_cancel": "true",
            })
            rows = data if isinstance(data, list) else (data or {}).get("appointments", [])
            for a in rows:
                dto = appointment_dto(a)
                if dto:
                    yield dto
            cursor = window_end

    def list_packages(self, guest_id: str, center_id: str) -> list[PackageDTO]:
        out: list[PackageDTO] = []
        pk = self._get(f"/v1/guests/{guest_id}/Packages", {"center_id": center_id, "show_redeemable": "true",
                                                           "page_num": -1, "page_size": 0})
        for p in pk if isinstance(pk, list) else []:
            out.append(package_dto(p, guest_id))
        ms = self._get(f"/v1/guests/{guest_id}/memberships", {"center_id": center_id, "is_active": 1})
        for m in (ms or {}).get("guest_memberships", []):
            out.append(membership_dto(m, guest_id))
        return out

    # ----- optional: sales, staff, services, inventory -----

    def iter_sales(self, center_id: str, start: datetime, end: datetime) -> Iterator[SaleDTO]:
        """Sales accrual report, one row per invoice line, grouped into invoices."""
        cursor, last = start.date(), end.date()
        while cursor <= last:  # whole days, both ends included; windows do not overlap
            window_end = min(cursor + timedelta(days=SALES_WINDOW_DAYS - 1), last)
            body = {"center_ids": [center_id], "start_date": f"{cursor.isoformat()} 00:00:00",
                    "end_date": f"{window_end.isoformat()} 23:59:59"}
            invoices: dict[str, SaleDTO] = {}
            page = 1
            while True:
                data = self._http.post("/v1/reports/sales/accrual_basis/flat_file", json=body,
                                       params={"page": page, "size": PAGE_SIZE}) or {}
                rows = data.get("sales") or []
                for r in rows:
                    _add_sales_row(invoices, r)
                total = (data.get("page_info") or {}).get("total")
                if len(rows) < PAGE_SIZE or (total is not None and page * PAGE_SIZE >= total):
                    break
                page += 1
            yield from invoices.values()
            cursor = window_end + timedelta(days=1)

    def get_invoice(self, invoice_id: str) -> SaleDTO | None:
        data = self._get(f"/v1/invoices/{invoice_id}", {"expand": "InvoiceItems"}) or {}
        return invoice_dto(data.get("invoice") or data)

    def list_staff(self, center_id: str) -> list[StaffDTO]:
        return [staff_dto(e) for e in self._pages(f"/v1/centers/{center_id}/employees", "employees", {})]

    def list_services(self, center_id: str) -> list[ServiceDTO]:
        return [service_dto(s) for s in
                self._pages(f"/v1/Centers/{center_id}/services", "services", {"expand": "additional_info"})]

    def list_inventory(self, center_id: str, as_of: datetime) -> list[InventoryDTO]:
        data = self._get("/v1/inventory/stock", {"center_id": center_id, "inventory_date": as_of.date().isoformat(),
                                                 "product_type": 3}) or {}
        return [inventory_dto(r, as_of) for r in (data.get("list") or []) if r.get("product_code") or r.get("product_name")]


# ---------------------------------------------------------------------------
# Mapping: Zenoti JSON -> canonical DTOs. Shared by the poller and the webhook receiver.
# ---------------------------------------------------------------------------


def guest_dto(g: dict) -> GuestDTO:
    pi = g.get("personal_info") or {}
    pref = g.get("preferences") or {}
    mobile = pi.get("mobile_phone") or {}
    return GuestDTO(
        external_id=g["id"], first_name=pi.get("first_name") or "", last_name=pi.get("last_name") or "",
        email=pi.get("email") or None, phone=mobile.get("number") if isinstance(mobile, dict) else mobile,
        sms_opt_in=bool(pref.get("receive_marketing_sms")),
        email_opt_in=bool(pref.get("receive_marketing_email")),
        updated_at=None,
    )


def appointment_dto(a: dict, default_status: str | None = None) -> AppointmentDTO | None:
    guest = a.get("guest") or {}
    gid = guest.get("id") or a.get("guest_id")
    start = a.get("start_time_utc") or a.get("start_time")
    aid = a.get("appointment_id") or a.get("id")
    if not gid or not start or not aid:
        return None  # block-out times have no guest
    th = a.get("therapist") or {}
    price = a.get("price")
    amount = price.get("final") if isinstance(price, dict) else price
    status = STATUS_MAP.get(a.get("status"), default_status or "other") if a.get("status") is not None \
        else (default_status or "booked")
    return AppointmentDTO(
        external_id=aid, guest_external_id=gid,
        service_name=(a.get("service") or {}).get("name", ""),
        provider_name=f"{th.get('first_name', '')} {th.get('last_name', '')}".strip() or None,
        start_at=_dt(start), booked_at=_dt(a.get("creation_date")),
        status=status, price=_money(amount), invoice_external_id=a.get("invoice_id"),
    )


def package_dto(p: dict, guest_id: str | None = None) -> PackageDTO:
    remaining = sum(int(s.get("balance") or 0) for s in p.get("services", []))
    return PackageDTO(p.get("user_package_id") or p["id"], "package",
                      (p.get("package") or {}).get("name", "Package"), remaining,
                      _dt((p.get("date") or {}).get("end")), active=p.get("status") == 1,
                      guest_external_id=guest_id or p.get("guest_id") or (p.get("guest") or {}).get("id"))


def membership_dto(m: dict, guest_id: str | None = None) -> PackageDTO:
    return PackageDTO(m.get("user_membership_id") or m["id"], "membership",
                      (m.get("membership") or {}).get("name", "Membership"), 0, _dt(m.get("expiry_date")),
                      active=m.get("status") == 1,
                      guest_external_id=guest_id or m.get("guest_id") or (m.get("guest") or {}).get("id"))


def _add_sales_row(invoices: dict[str, SaleDTO], r: dict) -> None:
    inv = r.get("invoice_id")
    if not inv:
        return
    amount = _money(r.get("sales_inc_tax"))
    if amount is None:
        amount = _money(r.get("collected")) or Decimal(0)
    sale = invoices.get(inv)
    if sale is None:
        status = (r.get("status") or "Closed").lower()
        sale = invoices[inv] = SaleDTO(
            external_id=inv, guest_external_id=r.get("guest_id"),
            sold_at=_dt(r.get("invoice_closed_date") or r.get("sale_date") or r.get("invoice_date")),
            total=Decimal(0), status="closed" if status == "closed" else "open",
            number=r.get("invoice_no") or r.get("receipt_no"))
    sale.lines.append(SaleLineDTO(
        name=r.get("item_name") or "Item", item_type=ITEM_TYPES.get(str(r.get("item_type") or "").lower(), "other"),
        quantity=_money(r.get("qty")) or Decimal(1), amount=amount, item_external_id=r.get("item_id"),
        staff_name=r.get("sold_by")))
    sale.total += amount


def invoice_dto(inv: dict) -> SaleDTO | None:
    if not inv or not inv.get("id"):
        return None
    lines = []
    for it in inv.get("invoice_items") or []:
        price = it.get("price") or {}
        lines.append(SaleLineDTO(
            name=it.get("name") or "Item", item_type=ITEM_TYPES.get(str(it.get("type") or "").lower(), "other"),
            quantity=_money(it.get("quantity")) or Decimal(1), amount=_money(price.get("final")) or Decimal(0),
            item_external_id=it.get("id"), staff_name=it.get("therapist_name")))
    total = _money((inv.get("total_price") or {}).get("sum_total"))
    status = "refunded" if inv.get("is_refund") else ("closed" if inv.get("is_closed", True) else "open")
    return SaleDTO(external_id=inv["id"], guest_external_id=(inv.get("guest") or {}).get("id"),
                   sold_at=_dt(inv.get("invoice_date")) or datetime.now(timezone.utc),
                   total=total if total is not None else sum((li.amount for li in lines), Decimal(0)),
                   status=status, number=str(inv.get("invoice_number") or "") or None, lines=lines)


def staff_dto(e: dict) -> StaffDTO:
    pi = e.get("personal_info") or {}
    return StaffDTO(external_id=e["id"], first_name=pi.get("first_name") or "", last_name=pi.get("last_name") or "",
                    role=(e.get("job_info") or {}).get("name"), email=pi.get("email"), active=True)


def service_dto(s: dict) -> ServiceDTO:
    price = (s.get("price_info") or {}).get("sale_price")
    category = ((s.get("additional_info") or {}).get("category") or {}).get("name") \
        or (s.get("catalog_info") or {}).get("category_name")
    return ServiceDTO(external_id=s["id"], name=s.get("name") or "", category=category,
                      duration_minutes=s.get("duration"), price=_money(price))


def inventory_dto(r: dict, as_of: datetime) -> InventoryDTO:
    return InventoryDTO(external_id=r.get("product_code") or r.get("product_name"), name=r.get("product_name") or "",
                        category=r.get("category"), quantity=_money(r.get("total_quantity")), as_of=as_of)


def _dt(value: str | None) -> datetime | None:
    if not value:
        return None
    d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _money(value) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


# ---------------------------------------------------------------------------
# Webhooks
# ---------------------------------------------------------------------------


class ZenotiWebhookReceiver(BaseWebhookReceiver):
    provider = "zenoti"
    event_id_keys = ("event_id", "id")

    def parse_payload(self, event_type: str, data: dict) -> list[CanonicalEvent]:
        body = data.get("data") or {}
        if not isinstance(body, dict):
            return []
        when = _safe_dt(data.get("event_timestamp"))
        resource, _, action = event_type.partition(".")
        r, act = norm(resource), norm(action)

        def up(dto):
            return CanonicalEvent.upsert(dto, when, event_type)

        if r == "invoice":
            sale = invoice_dto(body.get("invoice") or body)
            return [up(sale)] if sale else []
        if r == "guest":
            g = body.get("guest") or body
            if "delet" in act:
                return [CanonicalEvent.delete("client", g["id"], event_type)] if g.get("id") else []
            return [up(guest_dto(g))] if g.get("id") else []
        if r in ("appointment", "appointmentgroup"):
            items = body.get("appointments") or [body.get("appointment") or body]
            default = "closed" if "complet" in act else None
            out = []
            for a in items:
                if isinstance(a, dict):
                    a = {**a, "guest": a.get("guest") or body.get("guest")}
                    dto = appointment_dto(a, default)
                    if dto:
                        out.append(up(dto))
            return out
        if r == "employee":
            e = body.get("employee") or body
            if not e.get("id"):
                return []
            return [CanonicalEvent.delete("staff", e["id"], event_type)] if "delet" in act else [up(staff_dto(e))]
        if r == "guestpackage":
            p = body.get("guest_package") or body
            return [up(package_dto(p))] if (p.get("user_package_id") or p.get("id")) else []
        if r == "guestmembership":
            m = body.get("guest_membership") or body
            return [up(membership_dto(m))] if (m.get("user_membership_id") or m.get("id")) else []
        return []


def _safe_dt(value) -> datetime | None:
    try:
        return _dt(value)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# CSV exports
# ---------------------------------------------------------------------------


class ZenotiCsvIngestor(GenericCsvIngestor):
    provider = "zenoti"
    extra_columns = {
        "client_id": ("Guest Id", "GuestId", "Guest Code"),
        "full_name": ("Guest Name", "Guest"),
        "phone": ("Mobile Number", "Guest Mobile"),
        "provider": ("Therapist", "Therapist Name", "Service Provider"),
        "start": ("Appointment Start Time", "Start Time", "Appointment Date"),
        "invoice_id": ("Invoice Id", "Invoice No"),
        "sale_date": ("Invoice Closed Date", "Sale Date", "Invoice Date"),
        "line_total": ("Sales(Inc. Tax)", "Sales Inc Tax", "Collected"),
    }
    extra_status = {"noshow": "no_show", "checkin": "booked", "confirm": "booked", "closed": "closed"}
