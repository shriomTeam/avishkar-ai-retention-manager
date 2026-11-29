"""The CsvIngestor pipe: turn an export file into canonical events.

One generic ingestor understands common column names for clients, appointments and sales. A platform preset
(e.g. Zenoti) only adds its own column names and status words. Headers are matched loosely: case, spaces and
punctuation are ignored, so "Guest ID", "guest_id" and "GuestId" are the same column.
"""

import csv
import hashlib
import io
import re
from collections.abc import Iterator
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from app.modules.connectors.base import (
    AppointmentDTO,
    CanonicalEvent,
    GuestDTO,
    SaleDTO,
    SaleLineDTO,
)

MAX_ROWS = 50_000
_NORM = re.compile(r"[^a-z0-9]")


def norm(header: str) -> str:
    return _NORM.sub("", (header or "").lower())


def read_csv(data: bytes) -> Iterator[dict[str, str]]:
    """Decode (UTF-8 with BOM, or Latin-1) and yield rows keyed by normalized header."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    reader = csv.DictReader(io.StringIO(text))
    for i, row in enumerate(reader):
        if i >= MAX_ROWS:
            raise ValueError(f"file has more than {MAX_ROWS:,} rows; split it")
        yield {norm(k): (v or "").strip() for k, v in row.items() if k}


GENERIC_COLUMNS: dict[str, tuple[str, ...]] = {
    # clients
    "client_id": ("guestid", "clientid", "patientid", "customerid", "id"),
    "first_name": ("firstname", "first", "givenname"),
    "last_name": ("lastname", "last", "surname", "familyname"),
    "full_name": ("name", "guestname", "clientname", "patientname", "customername", "fullname"),
    "email": ("email", "emailaddress", "guestemail", "clientemail"),
    "phone": ("mobile", "mobilephone", "mobilenumber", "cell", "cellphone", "phone", "phonenumber"),
    "sms_opt_in": ("smsoptin", "receivemarketingsms", "marketingsms", "textoptin", "smsconsent"),
    "email_opt_in": ("emailoptin", "receivemarketingemail", "marketingemail", "emailconsent"),
    # appointments
    "appointment_id": ("appointmentid", "bookingid", "visitid"),
    "service": ("service", "servicename", "treatment", "treatmentname", "procedure"),
    "provider": ("provider", "providername", "therapist", "therapistname", "staff", "staffname", "employee"),
    "start": ("starttime", "start", "appointmentdate", "appointmentdatetime", "date", "datetime", "visitdate"),
    "booked_at": ("bookedon", "bookingdate", "createdon", "creationdate", "createdat"),
    "status": ("status", "appointmentstatus"),
    "price": ("price", "amount", "serviceprice", "total"),
    # sales (one row per invoice line, or one per invoice)
    "invoice_id": ("invoiceid", "invoiceno", "invoicenumber", "receiptno", "saleid", "transactionid"),
    "sale_date": ("saledate", "invoicedate", "invoiceCloseddate", "closeddate", "date"),
    "item_name": ("itemname", "item", "description", "productname", "servicename"),
    "item_type": ("itemtype", "type", "category"),
    "quantity": ("qty", "quantity"),
    "line_total": ("salesinctax", "totalinctax", "linetotal", "amount", "total", "price"),
    "sale_status": ("status", "invoicestatus"),
}

STATUS_WORDS = {
    "closed": "closed", "completed": "closed", "complete": "closed", "checkedout": "closed", "paid": "closed",
    "noshow": "no_show", "missed": "no_show",
    "cancelled": "cancelled", "canceled": "cancelled", "deleted": "cancelled",
    "booked": "booked", "new": "booked", "confirmed": "booked", "checkin": "booked", "checkedin": "booked",
    "open": "booked", "scheduled": "booked",
}

DATE_FORMATS = ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%m/%d/%Y %I:%M %p",
                "%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y %H:%M", "%m/%d/%Y", "%m/%d/%y", "%d-%b-%Y", "%d %b %Y")
TRUE_WORDS = {"1", "true", "yes", "y", "optedin", "opt-in", "subscribed"}


class GenericCsvIngestor:
    provider = "csv"
    entities = ("client", "appointment", "sale")
    extra_columns: dict[str, tuple[str, ...]] = {}
    extra_status: dict[str, str] = {}

    def __init__(self, timezone_name: str = "UTC"):
        try:
            self.tz = ZoneInfo(timezone_name or "UTC")
        except Exception:
            self.tz = ZoneInfo("UTC")
        self.columns = {k: tuple(self.extra_columns.get(k, ())) + v for k, v in GENERIC_COLUMNS.items()}
        self.status_words = {**STATUS_WORDS, **self.extra_status}

    # ----- CsvIngestor contract -----

    def parse(self, entity: str, rows: Iterator[dict[str, str]]) -> Iterator[CanonicalEvent | str]:
        if entity == "client":
            yield from self._clients(rows)
        elif entity == "appointment":
            yield from self._appointments(rows)
        elif entity == "sale":
            yield from self._sales(rows)
        else:
            raise ValueError(f"{self.provider} CSV does not support {entity}")

    # ----- helpers -----

    def col(self, row: dict[str, str], key: str) -> str:
        for alias in self.columns.get(key, ()):
            v = row.get(norm(alias))
            if v:
                return v
        return ""

    def client_key(self, row: dict[str, str]) -> str | None:
        """Stable client id: the id column, else a hash of email or phone (so files can be joined)."""
        cid = self.col(row, "client_id")
        if cid:
            return cid
        email, phone = self.col(row, "email").lower(), re.sub(r"\D", "", self.col(row, "phone"))[-10:]
        basis = email or phone
        return "h:" + hashlib.sha256(basis.encode()).hexdigest()[:24] if basis else None

    def parse_dt(self, value: str) -> datetime | None:
        if not value:
            return None
        v = value.strip().replace("Z", "+00:00")
        try:
            d = datetime.fromisoformat(v)
        except ValueError:
            d = None
            for fmt in DATE_FORMATS:
                try:
                    d = datetime.strptime(value.strip(), fmt)
                    break
                except ValueError:
                    continue
        if d is None:
            return None
        if d.tzinfo is None:
            d = d.replace(tzinfo=self.tz)  # exports use the clinic's local time
        return d.astimezone(timezone.utc)

    @staticmethod
    def parse_money(value: str) -> Decimal | None:
        v = (value or "").replace("$", "").replace(",", "").strip()
        neg = v.startswith("(") and v.endswith(")")
        v = v.strip("()")
        if not v:
            return None
        try:
            d = Decimal(v)
        except InvalidOperation:
            return None
        return -d if neg else d

    @staticmethod
    def parse_bool(value: str) -> bool:
        return (value or "").strip().lower() in TRUE_WORDS

    def map_status(self, value: str) -> str:
        return self.status_words.get(norm(value), "other") if value else "closed"

    # ----- entities -----

    def _clients(self, rows):
        for i, row in enumerate(rows, start=2):  # row 1 is the header
            key = self.client_key(row)
            first, last = self.col(row, "first_name"), self.col(row, "last_name")
            if not (first or last):
                full = self.col(row, "full_name")
                first, _, last = full.partition(" ")
            if not key:
                yield f"row {i}: no id, email or phone"
                continue
            yield CanonicalEvent.upsert(GuestDTO(
                external_id=key, first_name=first.strip(), last_name=last.strip(),
                email=self.col(row, "email") or None, phone=self.col(row, "phone") or None,
                sms_opt_in=self.parse_bool(self.col(row, "sms_opt_in")),
                email_opt_in=self.parse_bool(self.col(row, "email_opt_in")),
            ))

    def _appointments(self, rows):
        for i, row in enumerate(rows, start=2):
            guest = self.client_key(row)
            start = self.parse_dt(self.col(row, "start"))
            if not guest or not start:
                yield f"row {i}: needs a client (id, email or phone) and a start date"
                continue
            service = self.col(row, "service")
            appt_id = self.col(row, "appointment_id") or "h:" + hashlib.sha256(
                f"{guest}|{start.isoformat()}|{service}".encode()).hexdigest()[:24]
            yield CanonicalEvent.upsert(AppointmentDTO(
                external_id=appt_id, guest_external_id=guest, service_name=service,
                provider_name=self.col(row, "provider") or None, start_at=start,
                booked_at=self.parse_dt(self.col(row, "booked_at")),
                status=self.map_status(self.col(row, "status")),
                price=self.parse_money(self.col(row, "price")),
                invoice_external_id=self.col(row, "invoice_id") or None,
            ))

    def _sales(self, rows):
        """Rows may be invoice lines; lines with the same invoice id become one sale."""
        sales: dict[str, SaleDTO] = {}
        for i, row in enumerate(rows, start=2):
            inv = self.col(row, "invoice_id")
            when = self.parse_dt(self.col(row, "sale_date"))
            amount = self.parse_money(self.col(row, "line_total"))
            if not inv or not when or amount is None:
                yield f"row {i}: needs an invoice id, a date and an amount"
                continue
            sale = sales.get(inv)
            if sale is None:
                status = norm(self.col(row, "sale_status")) or "closed"
                sale = sales[inv] = SaleDTO(
                    external_id=inv, guest_external_id=self.client_key(row), sold_at=when, total=Decimal(0),
                    status="refunded" if "refund" in status else ("open" if status == "open" else "closed"),
                    number=inv)
            qty = self.parse_money(self.col(row, "quantity")) or Decimal(1)
            sale.lines.append(SaleLineDTO(name=self.col(row, "item_name") or "Item",
                                          item_type=(self.col(row, "item_type") or "other").lower(),
                                          quantity=qty, amount=amount))
            sale.total += amount
        for s in sales.values():
            yield CanonicalEvent.upsert(s)
