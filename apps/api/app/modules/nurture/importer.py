"""Read any client or visit export (CSV, TSV or Excel, English or French) and map its columns to our fields.

Exports change from one booking platform to the next, and from one month to the next. Nothing here depends on a
fixed layout:
- an Excel file may have many sheets (Planity puts six summary sheets before the visit list): the sheet whose
  columns look most like a visit list wins;
- the header row is the first row of the first ten that names known columns;
- column names are matched without case, accents or punctuation, in English and French ("Nom prestation",
  "Date du RDV", "Venu", "Téléphone" ...), then checked against the values (an @ means e-mail, and so on);
- dates can be ISO, day first (French) or month first (US). Each date column is looked at as a whole to decide.

The AI can improve the guessed mapping (see ai_agent.suggest_column_mapping) and staff always confirm it.
"""

import csv
import hashlib
import io
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

MAX_ROWS = 50_000
MAX_HEADER_SCAN = 10

# Our fields. `required` fields must be mapped before an import can run (one of the contact fields is enough).
FIELDS: list[dict] = [
    {"key": "full_name", "label": "Client name", "group": "client"},
    {"key": "first_name", "label": "First name", "group": "client"},
    {"key": "last_name", "label": "Last name", "group": "client"},
    {"key": "email", "label": "Email", "group": "client"},
    {"key": "phone", "label": "Phone", "group": "client"},
    {"key": "client_id", "label": "Client ID", "group": "client"},
    {"key": "gender", "label": "Gender", "group": "client"},
    {"key": "service", "label": "Service", "group": "visit", "required": True},
    {"key": "category", "label": "Service category", "group": "visit"},
    {"key": "visit_date", "label": "Visit date", "group": "visit", "required": True},
    {"key": "visit_time", "label": "Visit time", "group": "visit"},
    {"key": "status", "label": "Attended / status", "group": "visit"},
    {"key": "price", "label": "Price", "group": "visit"},
    {"key": "duration", "label": "Service duration (minutes)", "group": "visit"},
    {"key": "provider", "label": "Staff member", "group": "visit"},
    {"key": "booked_date", "label": "Booked on", "group": "visit"},
    {"key": "booking_channel", "label": "Booking channel", "group": "visit"},
    {"key": "sms_opt_in", "label": "SMS consent", "group": "consent"},
    {"key": "email_opt_in", "label": "Email consent", "group": "consent"},
    {"key": "whatsapp_opt_in", "label": "WhatsApp consent", "group": "consent"},
]
FIELD_KEYS = [f["key"] for f in FIELDS]
CONTACT_KEYS = ("full_name", "first_name", "last_name", "email", "phone", "client_id")
CONSENT_KEYS = ("sms_opt_in", "email_opt_in", "whatsapp_opt_in")

# Column names we know, already normalized (see norm). English and French. Order matters: earlier is better.
ALIASES: dict[str, tuple[str, ...]] = {
    "client_id": ("clientid", "guestid", "patientid", "customerid", "idclient", "identifiantclient", "numeroclient",
                  "noclient", "refclient", "codeclient"),
    "full_name": ("nomduclient", "nomclient", "clientname", "guestname", "patientname", "customername", "fullname",
                  "nomcomplet", "nometprenom", "prenometnom", "client", "patient", "name", "cliente"),
    "first_name": ("firstname", "prenom", "givenname", "prenomduclient", "first"),
    "last_name": ("lastname", "nomdefamille", "surname", "familyname", "last", "nom"),
    "email": ("email", "emailaddress", "adresseemail", "adressemail", "mail", "courriel", "emailclient", "emailduclient"),
    "phone": ("telephone", "tel", "mobile", "portable", "phone", "phonenumber", "mobilenumber", "mobilephone",
              "numerodetelephone", "numero", "cell", "cellphone", "telephoneportable", "gsm"),
    "gender": ("genre", "gender", "sexe", "sex", "civilite", "civility"),
    "service": ("nomprestation", "prestation", "nomdelaprestation", "service", "servicename", "soin", "nomdusoin",
                "treatment", "treatmentname", "procedure", "acte", "traitement", "intitule"),
    "category": ("categorieprestation", "categorie", "category", "servicecategory", "famille", "typedeprestation",
                 "typedesoin", "type"),
    "visit_date": ("datedurdv", "daterdv", "datederendezvous", "daterendezvous", "datedurendezvous", "appointmentdate",
                   "visitdate", "starttime", "appointmentstarttime", "start", "date", "datetime", "jour"),
    "visit_time": ("heuredurdv", "heurerdv", "heure", "heurederendezvous", "time", "appointmenttime", "heuredebut"),
    "status": ("venu", "venue", "presence", "present", "statut", "status", "etat", "appointmentstatus", "honore",
               "attended", "showed"),
    "price": ("prixprestation", "prix", "montant", "tarif", "price", "amount", "total", "montantttc", "prixttc"),
    "duration": ("dureeprestationenminutes", "dureeprestation", "dureeenminutes", "duree", "durationminutes",
                 "serviceduration", "duration", "length", "minutes"),
    "provider": ("collaborateur", "collaboratrice", "praticien", "praticienne", "estheticienne", "employe", "staff",
                 "provider", "therapist", "therapeute", "intervenant", "prestataire"),
    "booked_date": ("datedeprisederdv", "dateprisederdv", "datedereservation", "bookedon", "bookingdate",
                    "createdon", "datecreation", "datedecreation"),
    "booking_channel": ("canaldereservation", "canalreservation", "bookingchannel", "bookingsource", "bookedvia",
                        "originedurdv", "originedelareservation", "sourcedereservation", "reservevia", "canal"),
    "sms_opt_in": ("smsmarketing", "optinsms", "consentementsms", "acceptesms", "receivemarketingsms", "smsoptin",
                   "marketingsms", "smsderappel", "smspromotionnel", "accordsms", "consentsms", "autorisationsms",
                   "acceptelessms", "smsconsent", "smsallowed"),
    "email_opt_in": ("emailmarketing", "optinemail", "consentementemail", "accepteemail", "receivemarketingemail",
                     "emailoptin", "marketingemail", "newsletter", "accordemail", "accordmail", "consentemail",
                     "consentementmail", "autorisationemail", "acceptelesemail", "acceptelesmail", "emailconsent",
                     "emailallowed"),
    "whatsapp_opt_in": ("whatsappoptin", "whatsappmarketing", "optinwhatsapp", "consentementwhatsapp", "acceptewhatsapp",
                        "accordwhatsapp", "consentwhatsapp", "autorisationwhatsapp", "whatsappconsent", "marketingwhatsapp",
                        "whatsappallowed"),
}

YES_WORDS = {"oui", "yes", "y", "o", "1", "true", "vrai", "x", "venu", "venue", "present", "presente", "honore",
             "closed", "completed", "complete", "termine", "terminee", "checkedout", "paid", "paye"}
NO_SHOW_WORDS = {"non", "no", "n", "0", "false", "faux", "absent", "absente", "pasvenu", "pasvenue", "noshow",
                 "lapin", "missed", "nonhonore"}
CANCEL_WORDS = {"annule", "annulee", "cancelled", "canceled", "deleted", "supprime"}
BOOKED_WORDS = {"reserve", "reservee", "confirme", "confirmee", "booked", "confirmed", "scheduled", "new", "avenir",
                "planifie", "enattente"}
CIVILITIES = {"mme", "mlle", "m", "mr", "mrs", "ms", "miss", "madame", "monsieur", "mademoiselle", "dr", "docteur"}

_NON_ALNUM = re.compile(r"[^a-z0-9]")


def norm(text) -> str:
    """'Date du RDV' -> 'datedurdv', 'Téléphone' -> 'telephone'."""
    s = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode().lower()
    return _NON_ALNUM.sub("", s)


# ---------------------------------------------------------------------------
# Reading files
# ---------------------------------------------------------------------------

@dataclass
class Sheet:
    name: str
    rows: list[list[str]]  # every row as text, header row included


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.isoformat(sep=" ", timespec="minutes") if (v.hour or v.minute) else v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, time):
        return v.strftime("%H:%M")
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def read_file(data: bytes, filename: str = "") -> list[Sheet]:
    """Every sheet of an Excel file, or the one table of a CSV/TSV file."""
    if data[:4] == b"PK\x03\x04" or filename.lower().endswith((".xlsx", ".xlsm")):
        return _read_xlsx(data)
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise ValueError("Old Excel files (.xls) are not supported. Save the file as .xlsx or .csv and try again.")
    return [Sheet(name=filename or "CSV", rows=_read_csv(data))]


def _read_xlsx(data: bytes) -> list[Sheet]:
    from openpyxl import load_workbook

    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        raise ValueError("This file could not be opened as an Excel workbook.") from exc
    sheets = []
    for ws in wb.worksheets:
        rows = []
        for i, r in enumerate(ws.iter_rows(values_only=True)):
            if i > MAX_ROWS:
                raise ValueError(f"The sheet '{ws.title}' has more than {MAX_ROWS:,} rows; split it")
            rows.append([_cell(v) for v in r])
        sheets.append(Sheet(name=ws.title, rows=_trim(rows)))
    wb.close()
    return sheets


def _read_csv(data: bytes) -> list[list[str]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")  # Excel on Windows saves French CSV files this way
    sample = text[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = max(",;\t", key=sample.count)
    rows = []
    for i, r in enumerate(csv.reader(io.StringIO(text), delimiter=delimiter)):
        if i > MAX_ROWS:
            raise ValueError(f"The file has more than {MAX_ROWS:,} rows; split it")
        rows.append([c.strip() for c in r])
    return _trim(rows)


def _trim(rows: list[list[str]]) -> list[list[str]]:
    """Drop empty rows and empty columns at the right."""
    rows = [r for r in rows if any(c for c in r)]
    width = max((max((i + 1 for i, c in enumerate(r) if c), default=0) for r in rows), default=0)
    return [(r + [""] * width)[:width] for r in rows]


# ---------------------------------------------------------------------------
# Finding the table and guessing the mapping
# ---------------------------------------------------------------------------

@dataclass
class Table:
    sheet: str
    header_row: int  # 0-based index in the sheet
    headers: list[str]
    rows: list[list[str]]  # data rows only
    mapping: dict[str, str | None] = field(default_factory=dict)
    score: int = 0

    def column(self, header: str | None) -> list[str]:
        if not header or header not in self.headers:
            return []
        i = self.headers.index(header)
        return [r[i] if i < len(r) else "" for r in self.rows]

    def samples(self, n: int = 5) -> list[list[str]]:
        return self.rows[:n]


IGNORED_WORDS = ("naissance", "anniversaire", "birth", "dob", "postal", "zip")
DURATION_WORDS = ("duree", "duration", "minutes")  # "Duree prestation en minutes" is the length, never the service


def _alias_score(header: str, key: str) -> int:
    h = norm(header)
    if not h or any(w in h for w in IGNORED_WORDS):
        return 0
    if (key == "duration") != any(w in h for w in DURATION_WORDS):
        return 0
    best = 0
    for rank, alias in enumerate(ALIASES[key]):
        weight = 100 - rank  # earlier aliases are more specific
        if h == alias:
            best = max(best, 1000 + weight)
        elif len(alias) >= 4 and (h.startswith(alias) or h.endswith(alias)):
            best = max(best, 500 + weight)
        elif len(alias) >= 5 and alias in h:
            best = max(best, 200 + weight)
    return best


_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$", re.I)
_PHONE = re.compile(r"^\+?[\d\s().-]{8,20}$")
_DATEISH = re.compile(r"^\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}")


def _value_kind(values: list[str]) -> str | None:
    vals = [v for v in values if v][:50]
    if len(vals) < 2:
        return None
    share = lambda rx: sum(1 for v in vals if rx.match(v)) / len(vals)  # noqa: E731
    if share(_EMAIL) > 0.6:
        return "email"
    if share(_DATEISH) > 0.6:
        return "date"
    if share(_PHONE) > 0.6 and sum(len(re.sub(r"\D", "", v)) >= 9 for v in vals) / len(vals) > 0.6:
        return "phone"
    return None


def guess_mapping(headers: list[str], rows: list[list[str]]) -> dict[str, str | None]:
    """Best header for each field. A header is used once. Values confirm or veto names."""
    columns = {h: [r[i] if i < len(r) else "" for r in rows[:200]] for i, h in enumerate(headers) if h}
    kinds = {h: _value_kind(v) for h, v in columns.items()}
    pairs = []
    for key in FIELD_KEYS:
        for h in columns:
            s = _alias_score(h, key)
            kind = kinds[h]
            if key in ("email", "phone") and kind == key:
                s += 300
            if key in ("visit_date", "booked_date") and s and kind not in ("date", None):
                s = 0  # a "date" column without dates in it
            if key in ("email", "phone") and s and kind not in (key, None):
                s = 0
            if key not in ("visit_date", "booked_date") and kind == "date" and s < 1000:
                s = 0
            if s:
                pairs.append((s, key, h))
    # email/phone by value even without a known name
    for h, kind in kinds.items():
        if kind in ("email", "phone"):
            pairs.append((150, kind, h))
    mapping: dict[str, str | None] = dict.fromkeys(FIELD_KEYS)
    used: set[str] = set()
    for _s, key, h in sorted(pairs, key=lambda p: -p[0]):
        if mapping[key] is None and h not in used:
            mapping[key], used = h, used | {h}
    # A table with a full-name column does not also need a bare "Nom" as last name.
    if mapping["full_name"] and mapping["last_name"] and norm(mapping["last_name"]) == "nom" and not mapping["first_name"]:
        mapping["last_name"] = None
    # A bare "Nom" with no first name is the client's whole name.
    if not mapping["full_name"] and mapping["last_name"] and not mapping["first_name"]:
        mapping["full_name"], mapping["last_name"] = mapping["last_name"], None
    return mapping


def mapping_score(mapping: dict[str, str | None]) -> int:
    has = {k for k, v in mapping.items() if v}
    score = 10 * len(has)
    if {"service", "visit_date"} <= has:
        score += 100
    if has & set(CONTACT_KEYS):
        score += 50
    return score


def find_table(sheets: list[Sheet], sheet_name: str | None = None) -> tuple[Table, list[dict]]:
    """The best table in the file (or in the named sheet), and a summary of every sheet for the sheet picker."""
    best: Table | None = None
    summary = []
    for sh in sheets:
        t = _best_header(sh)
        summary.append({"name": sh.name, "rows": len(t.rows) if t else 0, "score": t.score if t else 0})
        if t is None:
            continue
        if sheet_name is not None:
            if sh.name == sheet_name:
                best = t
        elif best is None or (t.score, len(t.rows)) > (best.score, len(best.rows)):
            best = t
    if best is None:
        raise ValueError("No table with a header row was found in this file." if sheet_name is None
                         else f"The sheet '{sheet_name}' has no table.")
    return best, summary


def _best_header(sh: Sheet) -> Table | None:
    best = None
    for i, row in enumerate(sh.rows[:MAX_HEADER_SCAN]):
        filled = [c for c in row if c]
        if len(filled) < 2:
            continue
        headers = _unique_headers(row)
        data = sh.rows[i + 1:]
        m = guess_mapping(headers, data)
        t = Table(sheet=sh.name, header_row=i, headers=headers, rows=data, mapping=m, score=mapping_score(m))
        if best is None or t.score > best.score:
            best = t
    return best


def _unique_headers(row: list[str]) -> list[str]:
    out, seen = [], {}
    for i, c in enumerate(row):
        name = c or f"Column {i + 1}"
        if name in seen:
            seen[name] += 1
            name = f"{name} ({seen[name]})"
        else:
            seen[name] = 1
        out.append(name)
    return out


def header_signature(headers: list[str]) -> str:
    """Same columns (in any order) = same signature, so a confirmed mapping is used again next month."""
    return hashlib.sha256("|".join(sorted(norm(h) for h in headers if h)).encode()).hexdigest()[:32]


def clean_mapping(mapping: dict, headers: list[str]) -> dict[str, str | None]:
    """Keep known fields that point at real headers."""
    return {k: (mapping.get(k) if mapping.get(k) in headers else None) for k in FIELD_KEYS}


def missing_required(mapping: dict[str, str | None]) -> list[str]:
    missing = [f["label"] for f in FIELDS if f.get("required") and not mapping.get(f["key"])]
    if not any(mapping.get(k) for k in CONTACT_KEYS):
        missing.insert(0, "Client name, email or phone")
    return missing


def missing_for_import(mapping: dict[str, str | None], no_consent_column: bool) -> list[str]:
    """What an import from the Data import page still needs. On top of missing_required: a consent column (SMS, email or
    WhatsApp), because nothing can go out to a client by text, email or WhatsApp without it. A file that has none (a
    Planity export) can still be imported when staff say so: its clients then get calls from the front desk, and the
    "clients agreed" box decides texts and emails for new clients. WhatsApp always needs a column of its own."""
    missing = missing_required(mapping)
    if not no_consent_column and not any(mapping.get(k) for k in CONSENT_KEYS):
        missing.append("Consent (SMS, email or WhatsApp)")
    return missing


def parse_minutes(value: str) -> int | None:
    """'45', '45 min', '1h30', '01:30' -> minutes. None when it is not a length of time."""
    v = (value or "").strip().lower()
    if not v:
        return None
    m = re.fullmatch(r"(\d{1,2})\s*[h:]\s*(\d{1,2})?\s*(?:min|mn)?", v)
    if m:
        n = int(m.group(1)) * 60 + int(m.group(2) or 0)
    else:
        m = re.fullmatch(r"(\d{1,4})(?:[.,]0+)?\s*(?:min|mn|minutes)?", v)
        n = int(m.group(1)) if m else 0
    return n if 0 < n <= 24 * 60 else None


def column_profile(table: Table) -> list[dict] | None:
    """What the AI sees: each header and what its values look like (email, phone, date or text). Never a value: a
    column we do not recognise may hold names or notes. None when the "header" row looks like a client's row."""
    if any(_EMAIL.match(h) or _DATEISH.match(h) or _PHONE.match(h) for h in table.headers):
        return None
    return [{"header": h, "looks_like": _value_kind([v for v in table.column(h) if v]) or "text"} for h in table.headers]


# ---------------------------------------------------------------------------
# Values
# ---------------------------------------------------------------------------

_DMY = re.compile(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})")


def date_order(values: list[str], lang: str = "en") -> str:
    """'dmy' or 'mdy' for slash dates such as 01/12/2026. Looks at the whole column; French clinics default to dmy."""
    first_big = second_big = False
    for v in values:
        m = _DMY.match(v.strip())
        if not m:
            continue
        a, b = int(m.group(1)), int(m.group(2))
        first_big |= a > 12
        second_big |= b > 12
    if first_big and not second_big:
        return "dmy"
    if second_big and not first_big:
        return "mdy"
    return "dmy" if lang == "fr" else "mdy"


_TIME = re.compile(r"(\d{1,2})[:hH](\d{2})?(?::(\d{2}))?\s*([AaPp][Mm])?")


def parse_time(value: str) -> time | None:
    m = _TIME.search(value or "")
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    ampm = (m.group(4) or "").lower()
    if ampm == "pm" and h < 12:
        h += 12
    if ampm == "am" and h == 12:
        h = 0
    return time(h, mi) if h < 24 and mi < 60 else None


def parse_date(value: str, order: str = "dmy") -> tuple[date | None, time | None]:
    """A date and, when the cell has one, a time. Handles ISO, 01/12/2026, 1.12.26, Excel serial numbers."""
    v = (value or "").strip()
    if not v:
        return None, None
    try:  # ISO, with or without a time
        d = datetime.fromisoformat(v.replace("Z", "+00:00").replace("T", " "))
        return d.date(), (d.time() if (d.hour or d.minute) else None)
    except ValueError:
        pass
    m = _DMY.match(v)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if y < 100:
            y += 2000
        day, month = (a, b) if order == "dmy" else (b, a)
        try:
            d = date(y, month, day)
        except ValueError:
            return None, None
        return d, parse_time(v[m.end():]) if v[m.end():].strip() else None
    m = re.match(r"^(\d{4})[/.](\d{1,2})[/.](\d{1,2})", v)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))), parse_time(v[m.end():])
        except ValueError:
            return None, None
    if re.fullmatch(r"\d{5}(\.\d+)?", v):  # Excel serial date that came through as a number
        d = datetime(1899, 12, 30) + timedelta(days=float(v))
        return d.date(), (d.time() if (d.hour or d.minute) else None)
    for fmt in ("%d %b %Y", "%d-%b-%Y", "%b %d, %Y", "%d %B %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(v, fmt).date(), None
        except ValueError:
            continue
    return None, None


def to_utc(d: date, t: time | None, tz: ZoneInfo) -> datetime:
    """Exports use the clinic's local time. A visit with no time is put at noon, so the day never shifts."""
    return datetime.combine(d, t or time(12, 0), tzinfo=tz).astimezone(timezone.utc)


MAX_MONEY = Decimal("10000000000")  # prices are stored as NUMERIC(12, 2)


def parse_money(value: str) -> Decimal | None:
    """'130', '3250€', '1 260,50 €', '$1,260.50', '(20)'."""
    v = re.sub(r"[^\d,.()-]", "", (value or "").replace(" ", " "))
    neg = v.startswith("(") and v.endswith(")")
    v = v.strip("()")
    if not v:
        return None
    if "," in v and "." in v:
        v = v.replace(",", "") if v.rfind(".") > v.rfind(",") else v.replace(".", "").replace(",", ".")
    elif "," in v:
        head, _, tail = v.rpartition(",")
        v = f"{head.replace(',', '')}.{tail}" if len(tail) in (1, 2) else v.replace(",", "")
    try:
        d = Decimal(v)
    except InvalidOperation:
        return None
    if not d.is_finite() or abs(d) >= MAX_MONEY:
        return None  # not an amount: it would not fit a price column and would stop the whole import
    return -d if neg else d


def service_price(value: str) -> Decimal | None:
    """A visit's price as the price of its service: a refund or a credit (below 0) is not one."""
    d = parse_money(value)
    return d if d is not None and d >= 0 else None


def visit_status(value: str, when: datetime, now: datetime) -> str:
    """Attendance words in English or French. An empty cell: a past visit counts as done, a future one as booked."""
    w = norm(value)
    if w in CANCEL_WORDS or w.startswith("annul") or w.startswith("cancel"):
        return "cancelled"
    if w in NO_SHOW_WORDS or w.startswith("pasvenu") or w.startswith("noshow"):
        return "no_show"
    if w in BOOKED_WORDS:
        return "booked" if when > now else "closed"
    if w in YES_WORDS or not w:
        return "booked" if when > now else "closed"
    return "other"


def parse_bool(value: str) -> bool | None:
    w = norm(value)
    if not w:
        return None
    if w in YES_WORDS or w in ("optin", "subscribed", "accepte", "inscrit"):
        return True
    if w in NO_SHOW_WORDS or w in ("optout", "unsubscribed", "refuse", "desinscrit"):
        return False
    return None


def split_name(full: str) -> tuple[str, str]:
    """'Elsa Mme Konan' -> ('Elsa', 'Konan'); 'Mme Sophie MARTIN' -> ('Sophie', 'MARTIN'); 'Martin, Sophie' -> ('Sophie', 'Martin')."""
    full = re.sub(r"\s+", " ", (full or "").strip())
    if "," in full:
        last, _, first = full.partition(",")
        full = f"{first.strip()} {last.strip()}"
    words = [w for w in full.split(" ") if norm(w) not in CIVILITIES]
    if not words:
        return "", ""
    if len(words) == 1:
        return words[0], ""
    # "DUPONT Marie": surname in capitals first
    if words[0].isupper() and len(words[0]) > 1 and not words[-1].isupper():
        return " ".join(words[1:]), words[0]
    return words[0], " ".join(words[1:])


def nice_first_name(name: str) -> str:
    """'TATIANA' -> 'Tatiana', 'jean-marc' -> 'Jean-Marc'. Mixed case is kept as the clinic wrote it."""
    if name and (name.isupper() or name.islower()):
        return "-".join(p[:1].upper() + p[1:].lower() for p in name.split("-"))
    return name


def client_key(client_id: str, email: str, phone: str, name: str) -> str | None:
    """Stable id for a client across files: the export's id, else e-mail, else phone, else the name."""
    if client_id:
        return client_id[:64]
    digits = re.sub(r"\D", "", phone or "")
    basis = (email or "").strip().lower() or digits[-10:] or norm(name)
    return "h:" + hashlib.sha256(basis.encode()).hexdigest()[:24] if basis else None


# ---------------------------------------------------------------------------
# Services files
# ---------------------------------------------------------------------------

# A services file: a price list, a hand-made sheet, or our template. Column names in English and French.
SERVICE_FIELDS: list[dict] = [
    {"key": "name", "label": "Service name", "required": True},
    {"key": "category", "label": "Category"},
    {"key": "duration_minutes", "label": "Duration (minutes)"},
    {"key": "price", "label": "Price"},
    {"key": "interval_days", "label": "Rebook after (days)"},
    {"key": "family", "label": "Reminder group"},
    {"key": "is_addon", "label": "Add-on"},
    {"key": "enabled", "label": "Active"},
]
SERVICE_ALIASES: dict[str, tuple[str, ...]] = {
    "name": ("servicename", "nomprestation", "nomdelaprestation", "nomduservice", "prestation", "service", "nomdusoin",
             "soin", "treatmentname", "treatment", "intitule", "libelle", "totalprestation", "name", "nom"),
    "category": ("servicecategory", "categorieprestation", "categorie", "category", "typedeprestation", "typedesoin", "type"),
    "duration_minutes": ALIASES["duration"],
    "price": ("prixprestation", "prixttc", "prix", "tarif", "price", "montant", "amount"),
    "interval_days": ("rebookafterdays", "rebookafter", "rebookdays", "intervaldays", "interval", "intervalle",
                      "revenirapres", "rappelapres", "frequencejours", "frequence", "frequency", "recalldays", "rappel"),
    "family": ("remindergroup", "groupederappel", "group", "groupe"),
    "is_addon": ("isaddon", "addon", "option", "supplement"),
    "enabled": ("active", "actif", "enabled", "enservice"),
}
# A name column called just "Name" or "Nom" may hold people. It is read as a service name only when the file also has
# a column only a service has (category, duration, price, rebook after ...), as our template does.
GENERIC_NAME_HEADERS = ("name", "nom", "names", "noms", "intitule", "libelle")
# Columns only a list of people has. A file with any of them is never read as services, whatever else it holds.
PERSON_WORDS = ("naissance", "birth", "anniversaire", "adresse", "address", "ville", "city", "codepostal", "postcode",
                "postal", "zip", "solde", "balance", "dernierevisite", "derniervisite", "lastvisit", "lastseen", "genre",
                "gender", "sexe", "civilite", "prenom", "firstname", "lastname", "surname", "email", "mail", "telephone",
                "phone", "mobile", "portable", "client", "patient", "customer")
SERVICES_TEMPLATE = ("name,category,duration_minutes,price,rebook_after_days,reminder_group,add_on,active\n"
                     "Botox - forehead,Injectables,30,250,90,Botox,no,yes\n"
                     "Hydrafacial,Facials,45,180,28,Facials,no,yes\n"
                     "LED mask add-on,Facials,15,40,,,yes,yes\n")


def _service_header_score(header: str, key: str) -> int:
    h = norm(header)
    if not h:
        return 0
    best = 0
    for rank, alias in enumerate(SERVICE_ALIASES[key]):
        weight = 100 - rank
        if h == alias:
            best = max(best, 1000 + weight)
        elif len(alias) >= 5 and (h.startswith(alias) or h.endswith(alias)):
            best = max(best, 500 + weight)
    if key == "name" and any(w in h for w in DURATION_WORDS + ("prix", "price", "categ", "date", "heure")):
        return 0
    return best


def _service_mapping(headers: list[str]) -> dict[str, str | None]:
    pairs = sorted(((_service_header_score(h, f["key"]), f["key"], h) for f in SERVICE_FIELDS for h in headers if h),
                   key=lambda p: -p[0])
    mapping: dict[str, str | None] = {f["key"]: None for f in SERVICE_FIELDS}
    used: set[str] = set()
    for score, key, h in pairs:
        if score and mapping[key] is None and h not in used:
            mapping[key], used = h, used | {h}
    return mapping


def _service_value(key: str, value: str):
    if key in ("is_addon", "enabled"):
        return parse_bool(value)
    if key == "duration_minutes":
        return parse_minutes(value) if value else None
    if key == "price":
        return service_price(value)
    if key == "interval_days":
        m = re.search(r"\d{1,4}", value or "")
        if not m:
            return None
        n = int(m.group(0))
        return n * 7 if re.search(r"sem|week|wk", value, re.I) else n * 30 if re.search(r"mois|month", value, re.I) else n
    return (value or "").strip()


def read_services_file(data: bytes, filename: str = "") -> dict:
    """The services in a file: {"kind", "sheet", "headers", "mapping", "rows"}.

    A visits export (it has a service and a visit date column, like Planity's "Détails RDV") gives one row per service
    seen, with its category, duration and price. Any other table needs a service name column; the sheet with the most
    known columns wins. Nothing about a client is kept: only the service columns are read."""
    sheets = read_file(data, filename)
    try:
        visits, _ = find_table(sheets)
    except ValueError:
        visits = None
    if visits is not None and visits.mapping.get("service") and visits.mapping.get("visit_date"):
        cols = {k: visits.mapping.get(k) for k in ("service", "category", "duration", "price")}
        idx = {k: visits.headers.index(h) for k, h in cols.items() if h}
        get = lambda row, k: (row[idx[k]].strip() if k in idx and idx[k] < len(row) else "")  # noqa: E731
        found: dict[str, dict] = {}
        for i, row in enumerate(visits.rows, start=visits.header_row + 2):
            name = get(row, "service")
            key = norm(name)[:200]
            if not key:
                continue
            r = found.setdefault(key, {"_row": i, "name": name})
            r["category"] = r.get("category") or get(row, "category") or None
            r["duration_minutes"] = r.get("duration_minutes") or parse_minutes(get(row, "duration"))
            if r.get("price") is None:
                r["price"] = _service_value("price", get(row, "price"))
        mapping = {"name": cols["service"], "category": cols["category"], "duration_minutes": cols["duration"],
                   "price": cols["price"]}
        return {"kind": "visits", "sheet": visits.sheet, "headers": visits.headers, "mapping": mapping,
                "rows": list(found.values())}

    best = None
    for sh in sheets:
        for i, row in enumerate(sh.rows[:MAX_HEADER_SCAN]):
            if sum(1 for c in row if c) < 1:
                continue
            headers = _unique_headers(row)
            m = _service_mapping(headers)
            if not m["name"]:
                continue
            score = sum(1 for v in m.values() if v)
            if best is None or score > best[0]:
                best = (score, sh, i, headers, m)
    if best is None:
        raise ValueError("No service name column was found. Name the column 'Service' (or use the template) and try again.")
    _, sh, i, headers, m = best
    # A client list also has a "Nom" column: its names are people, not services, and must never become services
    # (service names are shown to the AI for the rebooking interval).
    people = guess_mapping(headers, sh.rows[i + 1:])
    personal = [h for h in headers if h != m["name"] and any(w in norm(h) for w in PERSON_WORDS)]
    only_a_name = norm(m["name"]) in GENERIC_NAME_HEADERS and not any(v for k, v in m.items() if k != "name")
    if any(people.get(k) for k in ("email", "phone", "first_name", "client_id")) or personal or only_a_name:
        raise ValueError("This looks like a client file, not a list of services. Import it in Settings > Data import.")
    idx = {k: headers.index(h) for k, h in m.items() if h}
    rows, seen = [], set()
    for n, row in enumerate(sh.rows[i + 1:], start=i + 2):
        r = {k: _service_value(k, row[j] if j < len(row) else "") for k, j in idx.items()}
        key = norm(r.get("name"))[:200]
        if not key or key in seen or key in ("total", "totaux", "totalgeneral", "grandtotal", "sum"):  # a summary line
            continue
        seen.add(key)
        rows.append({"_row": n, **{k: v for k, v in r.items() if v not in (None, "")}})
    if not rows:
        raise ValueError("The file has a service column but no service in it.")
    return {"kind": "list", "sheet": sh.name, "headers": headers, "mapping": m, "rows": rows}
