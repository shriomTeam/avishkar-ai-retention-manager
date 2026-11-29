"""Zenoti connector (read-only). Based on docs.zenoti.com, v1 API.

Confirmed from the docs: API key auth header, paging (page, size<=100), guest list, guest details with
marketing opt-in flags, appointments by center (max 7 day window, end date exclusive), series packages,
memberships, rate limit of 60 calls per minute per organization.
Assumed (not documented for the center endpoint): the numeric appointment `status` uses the same enum as
the guest appointment endpoint (NoShow=-2, Cancelled=-1, New=0, Closed=1, Checkin=2, Confirm=4).
"""

import logging
import threading
import time
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx

from app.modules.connectors.base import AppointmentDTO, CenterDTO, GuestDTO, PackageDTO

log = logging.getLogger(__name__)

STATUS_MAP = {-2: "no_show", -1: "cancelled", 0: "booked", 1: "closed", 2: "booked", 4: "booked"}
MAX_WINDOW_DAYS = 7
PAGE_SIZE = 100


class ZenotiError(Exception):
    pass


class _RateLimiter:
    """Simple spacing limiter. Zenoti allows 60 calls per minute per organization."""

    def __init__(self, per_minute: int):
        self.interval = 60.0 / per_minute
        self._next = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            delay = max(self._next - now, 0)
            self._next = max(now, self._next) + self.interval
        if delay:
            time.sleep(delay)


class ZenotiConnector:
    provider = "zenoti"

    def __init__(self, api_key: str, base_url: str = "https://api.zenoti.com", calls_per_minute: int = 55):
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"apikey {api_key}", "Accept": "application/json"},
            timeout=30,
        )
        self._limiter = _RateLimiter(calls_per_minute)

    def close(self) -> None:
        self._http.close()

    # ----- HTTP -----

    def _get(self, path: str, params: dict | None = None):
        for attempt in range(5):
            self._limiter.wait()
            try:
                r = self._http.get(path, params=params)
            except httpx.TransportError as exc:
                if attempt == 4:
                    raise ZenotiError(f"network error calling Zenoti: {exc}") from exc
                time.sleep(2 ** attempt)
                continue
            if r.status_code == 429 or r.status_code >= 500:
                wait = float(r.headers.get("Retry-After", 2 ** attempt))
                log.warning("zenoti %s returned %s, retry in %.0fs", path, r.status_code, wait)
                time.sleep(min(wait, 60))
                continue
            if r.status_code in (401, 403):
                raise ZenotiError("Zenoti rejected the API key")
            if r.status_code >= 400:
                raise ZenotiError(f"Zenoti error {r.status_code} on {path}")
            return r.json()
        raise ZenotiError(f"Zenoti kept failing on {path}")

    def _pages(self, path: str, key: str, params: dict) -> Iterator[dict]:
        page = 1
        while True:
            data = self._get(path, {**params, "page": page, "size": PAGE_SIZE})
            items = data.get(key) or []
            yield from items
            info = data.get("page_info") or {}
            total = info.get("total")
            if len(items) < PAGE_SIZE or (total is not None and page * PAGE_SIZE >= total):
                return
            page += 1

    # ----- Connector contract -----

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
            yield self._guest(g)

    def get_guest(self, guest_id: str) -> GuestDTO:
        return self._guest(self._get(f"/v1/guests/{guest_id}"))

    def iter_appointments(self, center_id: str, start: datetime, end: datetime) -> Iterator[AppointmentDTO]:
        cursor = start.date()
        last = end.date()
        while cursor < last:
            window_end = min(cursor + timedelta(days=MAX_WINDOW_DAYS), last)
            data = self._get("/v1/appointments", {
                "center_id": center_id, "start_date": cursor.isoformat(),
                "end_date": window_end.isoformat(), "include_no_show_cancel": "true",
            })
            rows = data if isinstance(data, list) else data.get("appointments", [])
            for a in rows:
                dto = self._appointment(a)
                if dto:
                    yield dto
            cursor = window_end

    def list_packages(self, guest_id: str, center_id: str) -> list[PackageDTO]:
        out: list[PackageDTO] = []
        pk = self._get(f"/v1/guests/{guest_id}/Packages", {"center_id": center_id, "show_redeemable": "true",
                                                           "page_num": -1, "page_size": 0})
        for p in pk if isinstance(pk, list) else []:
            remaining = sum(int(s.get("balance") or 0) for s in p.get("services", []))
            end = _dt((p.get("date") or {}).get("end"))
            out.append(PackageDTO(p["user_package_id"], "package", (p.get("package") or {}).get("name", "Package"),
                                  remaining, end, active=p.get("status") == 1))
        ms = self._get(f"/v1/guests/{guest_id}/memberships", {"center_id": center_id, "is_active": 1})
        for m in (ms or {}).get("guest_memberships", []):
            out.append(PackageDTO(m["user_membership_id"], "membership", (m.get("membership") or {}).get("name", "Membership"),
                                  0, _dt(m.get("expiry_date")), active=m.get("status") == 1))
        return out

    # ----- mapping -----

    @staticmethod
    def _guest(g: dict) -> GuestDTO:
        pi = g.get("personal_info") or {}
        pref = g.get("preferences") or {}
        mobile = pi.get("mobile_phone") or {}
        return GuestDTO(
            external_id=g["id"], first_name=pi.get("first_name") or "", last_name=pi.get("last_name") or "",
            email=pi.get("email") or None, phone=mobile.get("number"),
            sms_opt_in=bool(pref.get("receive_marketing_sms")),
            email_opt_in=bool(pref.get("receive_marketing_email")),
            updated_at=None,
        )

    @staticmethod
    def _appointment(a: dict) -> AppointmentDTO | None:
        guest = a.get("guest") or {}
        if not guest.get("id") or not a.get("start_time_utc"):
            return None  # block-out times have no guest
        th = a.get("therapist") or {}
        price = a.get("price")
        amount = price.get("final") if isinstance(price, dict) else price
        return AppointmentDTO(
            external_id=a["appointment_id"], guest_external_id=guest["id"],
            service_name=(a.get("service") or {}).get("name", ""),
            provider_name=f"{th.get('first_name', '')} {th.get('last_name', '')}".strip() or None,
            start_at=_dt(a["start_time_utc"]), booked_at=_dt(a.get("creation_date")),
            status=STATUS_MAP.get(a.get("status"), "other"),
            price=Decimal(str(amount)) if amount is not None else None,
        )


def _dt(value: str | None) -> datetime | None:
    if not value:
        return None
    d = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
