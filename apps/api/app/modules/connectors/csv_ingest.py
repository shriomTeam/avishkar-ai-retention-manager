"""The CsvIngestor pipe: turn an export file into canonical events.

One generic ingestor understands common column names for clients, appointments and sales, in English and French.
A platform preset (e.g. Zenoti) only adds its own column names and status words. Headers are matched loosely: case,
accents, spaces and punctuation are ignored, so "Guest ID", "guest_id" and "GuestId" are the same column, and so
are "Téléphone" and "telephone".

The file may be a CSV (comma, semicolon or tab; UTF-8 or Windows-1252) or an Excel .xlsx workbook, even when it was
renamed to .csv. French exports are understood: day-first dates (25/12/2026), comma decimals (130,50), separate
date and time columns, and Oui/Non for "came to the appointment".
"""

import csv
import hashlib
import io
import re
import unicodedata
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
from app.modules.connectors.xlsx_ingest import best_sheet
from app.modules.patients import normalize_booking_channel, normalize_gender, normalize_phone

MAX_ROWS = 50_000
_NORM = re.compile(r"[^a-z0-9]")
_OLE_MAGIC = b"\xd0\xcf\x11\xe0"  # an old Excel .xls file


def norm(header: str) -> str:
    """Lowercase, no accents, letters and digits only."""
    text = unicodedata.normalize("NFKD", header or "").lower()
    return _NORM.sub("", "".join(ch for ch in text if not unicodedata.combining(ch)))


class Table(list):
    """Rows keyed by normalized header, plus the headers as written in the file (for error messages)."""

    headers: list[str]

    def __init__(self, rows=(), headers=()):
        super().__init__(rows)
        self.headers = list(headers)


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            return data.decode("cp1252")  # what French Excel writes
        except UnicodeDecodeError:
            return data.decode("latin-1")


def read_csv(data: bytes) -> Table:
    """Read an uploaded file: .xlsx (even if named .csv) or CSV. Returns rows keyed by normalized header."""
    if data[:4] == b"PK\x03\x04":
        grid = best_sheet(data, lambda header: sum(1 for h in header if norm(h) in known_headers()), MAX_ROWS)
        if not grid:
            raise ValueError("The file has no data rows")
        headers = [h.strip() for h in grid[0]]
        rows = [{norm(h): (r[i] if i < len(r) else "") for i, h in enumerate(headers) if h} for r in grid[1:]]
        return Table(rows, [h for h in headers if h])
    if data[:4] == _OLE_MAGIC:
        raise ValueError("This looks like an old Excel (.xls) file. Save it as .xlsx or CSV and try again.")
    text = _decode(data)
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    delimiter = max((",", ";", "\t"), key=first.count) if any(d in first for d in ",;\t") else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    rows: list[dict[str, str]] = []
    for i, row in enumerate(reader):
        if i >= MAX_ROWS:
            raise ValueError(f"file has more than {MAX_ROWS:,} rows; split it")
        rows.append({norm(k): (v or "").strip() for k, v in row.items() if k})
    return Table(rows, [h.strip() for h in (reader.fieldnames or []) if h])


GENERIC_COLUMNS: dict[str, tuple[str, ...]] = {
    # clients (English, then French)
    "client_id": ("guestid", "clientid", "patientid", "customerid", "id",
                  "identifiant", "identifiantclient", "idclient", "numeroclient", "numerodeclient", "codeclient",
                  "referenceclient", "refclient", "nclient", "ndeclient"),
    "first_name": ("firstname", "first", "givenname", "prenom", "prenomduclient"),
    "last_name": ("lastname", "last", "surname", "familyname", "nomdefamille", "nom"),
    "full_name": ("name", "guestname", "clientname", "patientname", "customername", "fullname",
                  "nomduclient", "nomcomplet", "client", "cliente", "patient", "patiente", "nometprenom", "nomprenom",
                  "prenomnom"),
    "email": ("email", "emailaddress", "guestemail", "clientemail", "courriel", "mail", "adresseemail", "adressemail",
              "emailduclient"),
    "phone": ("mobile", "mobilephone", "mobilenumber", "cell", "cellphone", "phone", "phonenumber",
              "telephone", "tel", "telmobile", "telephonemobile", "portable", "telephoneportable", "gsm",
              "numerodetelephone", "numerodeportable"),
    "sms_opt_in": ("smsoptin", "receivemarketingsms", "marketingsms", "textoptin", "smsconsent",
                   "consentementsms", "acceptesms", "accepterecevoirsms", "recevoirsms", "smsautorise", "optinsms"),
    "email_opt_in": ("emailoptin", "receivemarketingemail", "marketingemail", "emailconsent",
                     "consentementemail", "consentementmail", "acceptemail", "recevoiremail", "emailautorise",
                     "optinemail"),
    "whatsapp_opt_in": ("whatsappoptin", "receivemarketingwhatsapp", "marketingwhatsapp", "whatsappmarketing", "whatsappconsent",
                        "consentementwhatsapp", "acceptewhatsapp", "accordwhatsapp", "recevoirwhatsapp", "whatsappautorise",
                        "optinwhatsapp"),
    "gender": ("gender", "sex", "genre", "sexe", "civilite", "civility"),
    # one-file imports: a clients list that says when the client last came, and what they spent in total
    "last_visit": ("lastvisit", "lastvisitdate", "lastvisiton", "datelastvisit", "lastappointment",
                   "lastappointmentdate", "derniervisite", "dernierevisite", "datedederniervisite",
                   "datedeladernierevisite", "dernierrdv", "derniererdv", "datedudernierrdv", "datedernierrdv",
                   "datedernierevisite", "datededernierevisite", "datedudernierrendezvous", "dernierrendezvous",
                   "dernierpassage", "datedudernierpassage", "datedernierpassage", "derniereprestation",
                   "datedeladerniereprestation"),
    "total_spent": ("totalspent", "lifetimevalue", "lifetimespend", "ltv", "totalspend", "totalspending",
                    "totaldepense", "totaldepenses", "montanttotaldepense", "caclient", "cacumule"),
    # appointments
    "appointment_id": ("appointmentid", "bookingid", "visitid", "identifiantrdv", "idrdv", "numerordv",
                       "numerorendezvous", "idrendezvous", "referencerdv", "nrdv", "nderdv"),
    "service": ("service", "servicename", "treatment", "treatmentname", "procedure",
                "nomprestation", "prestation", "soin", "acte", "nomdusoin", "nomduservice", "libelle"),
    "service_category": ("servicecategory", "treatmentcategory", "categorieprestation", "categoriedeprestation",
                         "categoriedelaprestation", "categoriedesoin", "categorieservice", "familledeprestation",
                         "familleprestation", "categorie"),
    "provider": ("provider", "providername", "therapist", "therapistname", "staff", "staffname", "employee",
                 "collaborateur", "collaboratrice", "praticien", "praticienne", "intervenant", "intervenante",
                 "employe", "professionnel", "estheticienne"),
    "start": ("starttime", "start", "appointmentdate", "appointmentdatetime", "date", "datetime", "visitdate",
              "datedurdv", "datedurendezvous", "daterdv", "datederendezvous", "datedelaprestation", "datedevisite",
              "datedebut", "debut"),
    "start_time": ("heuredurdv", "heuredebut", "heuredudebut", "heurerdv", "heure", "heuredelaprestation"),
    "booked_at": ("bookedon", "bookingdate", "createdon", "creationdate", "createdat",
                  "datedeprisederdv", "datedereservation", "datedecreation", "creele", "datedeprise"),
    "booked_time": ("heuredeprisederdv", "heuredereservation", "heuredecreation"),
    "booking_channel": ("bookingchannel", "bookingsource", "bookedvia", "canaldereservation", "canalreservation",
                        "originedurdv", "originedelareservation", "sourcedereservation", "reservevia",
                        "moyendereservation", "canal"),
    "attended": ("venu", "venue", "present", "presente", "honore", "honoree", "attended", "showedup"),
    "status": ("status", "appointmentstatus", "statut", "etat", "statutrdv", "statutdurdv"),
    "price": ("price", "amount", "serviceprice", "total", "prixprestation", "prix", "tarif", "montant", "prixttc",
              "montantttc", "prixdelaprestation"),
    # sales (one row per invoice line, or one per invoice)
    "invoice_id": ("invoiceid", "invoiceno", "invoicenumber", "receiptno", "saleid", "transactionid",
                   "numerodefacture", "nofacture", "numerofacture", "facture", "idfacture", "numerodevente", "ticket",
                   "nfacture", "ndefacture"),
    "sale_date": ("saledate", "invoicedate", "invoiceCloseddate", "closeddate", "date",
                  "datedefacture", "datefacture", "datedevente", "datedepaiement", "datedecloture"),
    "item_name": ("itemname", "item", "description", "productname", "servicename",
                  "article", "designation", "libelle", "produit", "prestation", "nomprestation"),
    "item_type": ("itemtype", "type", "category", "typedarticle", "typedelement", "nature"),
    "quantity": ("qty", "quantity", "quantite", "qte"),
    "line_total": ("salesinctax", "totalinctax", "linetotal", "amount", "total", "price",
                   "montant", "montantttc", "totalttc", "ventesttc", "prix"),
    "sale_status": ("status", "invoicestatus", "statut", "statutfacture", "etatfacture"),
}

STATUS_WORDS = {
    "closed": "closed", "completed": "closed", "complete": "closed", "checkedout": "closed", "paid": "closed",
    "noshow": "no_show", "missed": "no_show",
    "cancelled": "cancelled", "canceled": "cancelled", "deleted": "cancelled",
    "booked": "booked", "new": "booked", "confirmed": "booked", "checkin": "booked", "checkedin": "booked",
    "open": "booked", "scheduled": "booked",
    # French
    "termine": "closed", "terminee": "closed", "effectue": "closed", "effectuee": "closed", "honore": "closed",
    "honoree": "closed", "venu": "closed", "venue": "closed", "paye": "closed", "payee": "closed", "ferme": "closed",
    "encaisse": "closed",
    "absent": "no_show", "absente": "no_show", "absence": "no_show", "nonvenu": "no_show", "nonvenue": "no_show",
    "nonhonore": "no_show", "manque": "no_show", "pasvenu": "no_show", "pasvenue": "no_show",
    "annule": "cancelled", "annulee": "cancelled", "supprime": "cancelled", "supprimee": "cancelled",
    "reserve": "booked", "reservee": "booked", "confirme": "booked", "confirmee": "booked", "prevu": "booked",
    "prevue": "booked", "avenir": "booked", "planifie": "booked", "planifiee": "booked", "enattente": "booked",
    "ouvert": "booked", "ouverte": "booked",
}
# "Venu" columns hold yes or no: did the client come?
ATTENDED_YES = {"1", "true", "yes", "y", "oui", "o", "vrai", "x", "venu", "venue", "present", "presente"}
ATTENDED_NO = {"0", "false", "no", "n", "non", "faux", "absent", "absente", "noshow", "nonvenu", "nonvenue"}

ISO_FORMATS = ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d")
MONTH_FIRST = ("%m/%d/%Y %I:%M %p", "%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y %H:%M", "%m/%d/%Y", "%m/%d/%y",
               "%d-%b-%Y", "%d %b %Y")
DAY_FIRST = ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y %Hh%M", "%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y %H:%M:%S",
             "%d-%m-%Y %H:%M", "%d-%m-%Y", "%d.%m.%Y %H:%M", "%d.%m.%Y", "%d.%m.%y")
DAY_FIRST_ZONES = ("Europe/", "Africa/", "Asia/", "Australia/", "Indian/", "America/Guadeloupe", "America/Martinique",
                   "America/Cayenne", "Pacific/Noumea", "Pacific/Tahiti")
TRUE_WORDS = {"1", "true", "yes", "y", "optedin", "optin", "subscribed", "oui", "o", "vrai", "x", "accepte",
              "acceptee", "consenti", "consentie", "abonne", "abonnee", "autorise", "autorisee", "inscrit", "inscrite"}
# Marketing consent columns come with many names ("Accepte les e-mails marketing", "Consentement newsletter"...).
# A header that names a channel and a consent word is read as that channel's consent. A header that names no
# channel is left alone: consent is never guessed, and a blank or unknown answer means "not opted in".
CONSENT_WORDS = ("consent", "optin", "marketing", "newsletter", "accept", "autoris", "abonn", "recevoir", "reception",
                 "accord", "rgpd", "gdpr", "subscri", "promo", "publicite")
EMAIL_WORDS = ("mail", "courriel")
SMS_WORDS = ("sms", "texto", "textmessage")
_DATE_PARTS = re.compile(r"^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})")

# What a file must contain, as (name shown in the error, columns of which at least one must exist).
REQUIRED = {
    "client": [("client (id, email or phone)", ("client_id", "email", "phone"))],
    "appointment": [("start date", ("start",)), ("client (id, email or phone)", ("client_id", "email", "phone"))],
    "sale": [("invoice id", ("invoice_id",)), ("sale date", ("sale_date",)), ("amount", ("line_total",))],
}


# Titles in a "full name" column ("Elsa Mme Konan", "Mme Sophie MARTIN"): never part of the name.
CIVILITIES = {"mme", "mlle", "m", "mr", "mrs", "ms", "miss", "madame", "monsieur", "mademoiselle", "dr", "docteur"}


def split_full_name(full: str) -> tuple[str, str]:
    """'Elsa Mme Konan' -> ('Elsa', 'Konan'); 'Mme Sophie MARTIN' -> ('Sophie', 'MARTIN');
    'DUPONT Marie' -> ('Marie', 'DUPONT'); 'Martin, Sophie' -> ('Sophie', 'Martin')."""
    full = re.sub(r"\s+", " ", (full or "").strip())
    if "," in full:
        last, _, first = full.partition(",")
        full = f"{first.strip()} {last.strip()}"
    words = [w for w in full.split(" ") if norm(w) not in CIVILITIES]
    if not words:
        return "", ""
    if len(words) == 1:
        return words[0], ""
    if words[0].isupper() and len(words[0]) > 1 and not words[-1].isupper():  # surname in capitals first
        return " ".join(words[1:]), words[0]
    return words[0], " ".join(words[1:])


def nice_first_name(name: str) -> str:
    """'TATIANA' -> 'Tatiana', 'jean-marc' -> 'Jean-Marc'. Mixed case is kept as the clinic wrote it."""
    if name and (name.isupper() or name.islower()):
        return "-".join(p[:1].upper() + p[1:].lower() for p in name.split("-"))
    return name


def known_headers() -> set[str]:
    """Every column name we understand (any kind of file). Used to pick the right sheet of a workbook."""
    return {norm(alias) for aliases in GENERIC_COLUMNS.values() for alias in aliases}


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
        # 03/04/2026 is 3 April in France and 4 March in the US. A clinic's time zone is the first hint; the file
        # itself (a date such as 25/12/2026) overrules it in parse().
        self.dayfirst = (timezone_name or "").startswith(DAY_FIRST_ZONES)

    # ----- CsvIngestor contract -----

    def parse(self, entity: str, rows):
        if entity != "auto" and entity not in REQUIRED:
            raise ValueError(f"{self.provider} CSV does not support {entity}")
        headers = getattr(rows, "headers", None)
        rows = list(rows)
        if not rows:
            raise ValueError("The file has no data rows")
        self._learn_consent_columns(list(rows[0]))
        if entity == "auto":
            entity = self.detect(rows[0])
        self._check_columns(entity, rows[0], headers)
        self._sniff_dates(rows)
        yield from {"client": self._clients, "appointment": self._appointments, "sale": self._sales}[entity](rows)

    # ----- helpers -----

    def _learn_consent_columns(self, names) -> None:
        """Add the file's own consent headers to the email, SMS and WhatsApp consent columns."""
        for n in names:
            if not any(w in n for w in CONSENT_WORDS):
                continue
            key = "email_opt_in" if any(w in n for w in EMAIL_WORDS) else "sms_opt_in" if any(w in n for w in SMS_WORDS) else None
            for k in (key, "whatsapp_opt_in" if "whatsapp" in n else None):  # "SMS et WhatsApp" asks for both
                if k and n not in self.columns[k]:
                    self.columns[k] = self.columns[k] + (n,)

    def detect(self, first: dict[str, str]) -> str:
        """What kind of file this is, from its columns, so the user does not have to say."""
        has = lambda k: self.has_col(first, k)  # noqa: E731
        if has("invoice_id") and has("line_total") and (has("item_name") or has("quantity")) \
                and not (has("appointment_id") or has("provider") or has("start_time")):
            return "sale"
        if has("start") and any(has(k) for k in ("client_id", "email", "phone")):
            return "appointment"
        return "client"

    def col(self, row: dict[str, str], key: str) -> str:
        for alias in self.columns.get(key, ()):
            v = row.get(norm(alias))
            if v:
                return v
        return ""

    def has_col(self, row: dict[str, str], key: str) -> bool:
        """The file has this column (even if this row leaves it blank)."""
        return any(norm(alias) in row for alias in self.columns.get(key, ()))

    def _check_columns(self, entity: str, first: dict[str, str], headers: list[str] | None) -> None:
        missing = [label for label, keys in REQUIRED[entity] if not any(self.has_col(first, k) for k in keys)]
        if missing:
            found = ", ".join(h[:40] for h in (headers or list(first))[:15])
            raise ValueError(f"No column found for: {'; '.join(missing)}. Columns in the file: {found}")

    def _sniff_dates(self, rows) -> None:
        """A date like 25/12/2026 (day over 12) or 12/25/2026 (month over 12) settles the order for the whole file."""
        for row in rows[:2000]:
            for key in ("start", "booked_at", "sale_date", "last_visit"):
                m = _DATE_PARTS.match(self.col(row, key))
                if not m:
                    continue
                a, b = int(m.group(1)), int(m.group(2))
                if a > 12:
                    self.dayfirst = True
                    return
                if b > 12:
                    self.dayfirst = False
                    return

    def client_key(self, row: dict[str, str]) -> str | None:
        """Stable client id: the id column, else a hash of email or phone (so files can be joined)."""
        cid = self.col(row, "client_id")
        if cid:
            return cid
        email = self.col(row, "email").lower()
        raw_phone = self.col(row, "phone")
        phone = normalize_phone(raw_phone) or raw_phone
        basis = email or re.sub(r"\D", "", phone)[-10:]
        return "h:" + hashlib.sha256(basis.encode()).hexdigest()[:24] if basis else None

    def parse_dt(self, value: str) -> datetime | None:
        if not value:
            return None
        v = value.strip().replace("Z", "+00:00")
        try:
            d = datetime.fromisoformat(v)
        except ValueError:
            d = None
            order = DAY_FIRST + MONTH_FIRST if self.dayfirst else MONTH_FIRST + DAY_FIRST
            for fmt in ISO_FORMATS + order:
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

    def when(self, row: dict[str, str], date_key: str, time_key: str) -> tuple[str, datetime | None]:
        """A date, joined with a separate time column when the file has one (French exports do)."""
        raw = self.col(row, date_key)
        t = self.col(row, time_key)
        if raw and t and ":" not in raw:
            raw = f"{raw} {t}"
        return raw, self.parse_dt(raw)

    @staticmethod
    def parse_money(value: str) -> Decimal | None:
        """Understands 1,234.50  1.234,50  130,50  3 250 €  $450  (12.00)."""
        v = re.sub(r"[^\d,.\-()]", "", value or "")  # drops currency signs, letters, spaces (also non-breaking)
        neg = (v.startswith("(") and v.endswith(")")) or v.startswith("-")
        v = v.strip("()-")
        if "," in v and "." in v:
            decimal = "," if v.rfind(",") > v.rfind(".") else "."
            v = v.replace("." if decimal == "," else ",", "").replace(decimal, ".")
        elif "," in v:
            v = v.replace(",", ".") if re.search(r",\d{1,2}$", v) else v.replace(",", "")
        if not v:
            return None
        try:
            d = Decimal(v)
        except InvalidOperation:
            return None
        return -d if neg else d

    @staticmethod
    def parse_bool(value: str) -> bool:
        return norm(value) in TRUE_WORDS

    def map_status(self, value: str) -> str:
        return self.status_words.get(norm(value), "other") if value else "closed"

    def appointment_status(self, row: dict[str, str], start: datetime) -> str:
        """Closed, no-show, booked... from a status column, or from a yes/no 'came' column (Venu)."""
        raw = self.col(row, "status")
        if raw:
            return self.map_status(raw)
        future = start > datetime.now(timezone.utc)
        if self.has_col(row, "attended"):
            word = norm(self.col(row, "attended"))
            if word in ATTENDED_YES:
                return "closed"
            if word in ATTENDED_NO:
                return "no_show"
            return "booked" if future else "other"  # blank: not marked yet, so not counted as a visit
        return "booked" if future else "closed"  # no status column at all: an export of past visits

    def guest_from_row(self, row: dict[str, str], key: str) -> GuestDTO:
        first, last = self.col(row, "first_name"), self.col(row, "last_name")
        if not (first or last):
            first, last = split_full_name(self.col(row, "full_name"))
            first = nice_first_name(first)
        whatsapp = self.col(row, "whatsapp_opt_in")
        return GuestDTO(
            external_id=key, first_name=first.strip(), last_name=last.strip(),
            email=self.col(row, "email") or None, phone=self.col(row, "phone") or None,
            sms_opt_in=self.parse_bool(self.col(row, "sms_opt_in")),
            email_opt_in=self.parse_bool(self.col(row, "email_opt_in")),
            # A missing column or a blank cell says nothing: a new client is not opted in, a known one keeps theirs.
            no_column=frozenset(k for k in ("sms_opt_in", "email_opt_in") if not self.col(row, k)),
            gender=normalize_gender(self.col(row, "gender")),
            whatsapp_opt_in=self.parse_bool(whatsapp) if whatsapp else None,
        )

    # ----- entities -----

    def _clients(self, rows):
        seen: set[str] = set()
        for i, row in enumerate(rows, start=2):  # row 1 is the header
            key = self.client_key(row)
            if not key:
                yield f"row {i}: no id, email or phone"
                continue
            if key in seen:  # a visits file repeats the client on every row
                continue
            seen.add(key)
            guest = self.guest_from_row(row, key)
            yield CanonicalEvent.upsert(guest)
            # A clients list with a "last visit" column is enough to find dormant patients: it stands in for the
            # visit history until a visits file is added.
            raw = self.col(row, "last_visit")
            if raw:
                last = self.parse_dt(raw)
                if last is None:
                    yield f"row {i}: last visit date not understood ({raw[:30]})"
                else:
                    yield CanonicalEvent.upsert(AppointmentDTO(
                        external_id="last-visit:" + key, guest_external_id=key, service_name="", provider_name=None,
                        start_at=last, booked_at=None, status="closed", status_inferred=True,
                        price=self.parse_money(self.col(row, "total_spent")), guest=guest))

    def _appointments(self, rows):
        seen: set[str] = set()
        for i, row in enumerate(rows, start=2):
            guest = self.client_key(row)
            raw_start, start = self.when(row, "start", "start_time")
            if guest and raw_start and not start:
                yield f"row {i}: date not understood ({raw_start[:30]})"
                continue
            if not guest or not start:
                yield f"row {i}: needs a client (id, email or phone) and a start date"
                continue
            if guest not in seen and any(self.has_col(row, k) for k in ("email_opt_in", "sms_opt_in", "whatsapp_opt_in")):
                # A visits file that carries consent columns also refreshes the clients it mentions, as a clients
                # file would. Without those columns it must not touch consent (a blank would read as "no").
                seen.add(guest)
                yield CanonicalEvent.upsert(self.guest_from_row(row, guest))
            service = self.col(row, "service")
            appt_id = self.col(row, "appointment_id") or "h:" + hashlib.sha256(
                f"{guest}|{start.isoformat()}|{service}".encode()).hexdigest()[:24]
            yield CanonicalEvent.upsert(AppointmentDTO(
                external_id=appt_id, guest_external_id=guest, service_name=service,
                service_category=self.col(row, "service_category")[:200] or None,
                provider_name=self.col(row, "provider") or None, start_at=start,
                booked_at=self.when(row, "booked_at", "booked_time")[1],
                status=self.appointment_status(row, start),
                status_inferred=not self.col(row, "status")
                and norm(self.col(row, "attended")) not in ATTENDED_YES | ATTENDED_NO,
                price=self.parse_money(self.col(row, "price")),
                invoice_external_id=self.col(row, "invoice_id") or None,
                booking_channel=normalize_booking_channel(self.col(row, "booking_channel")),
                guest=self.guest_from_row(row, guest),  # lets one file create the clients it mentions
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
                    status="refunded" if "refund" in status or "rembours" in status
                    else ("open" if status in ("open", "ouvert", "ouverte") else "closed"),
                    number=inv)
            qty = self.parse_money(self.col(row, "quantity")) or Decimal(1)
            sale.lines.append(SaleLineDTO(name=self.col(row, "item_name") or "Item",
                                          item_type=(self.col(row, "item_type") or "other").lower(),
                                          quantity=qty, amount=amount))
            sale.total += amount
        for s in sales.values():
            yield CanonicalEvent.upsert(s)
