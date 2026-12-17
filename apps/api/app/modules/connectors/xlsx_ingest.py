"""Read an Excel (.xlsx) export without any extra library. An .xlsx file is a zip of XML files.

Many clinics export from their booking tool to Excel (or rename an .xlsx to .csv). One workbook can hold several
sheets (statistics, planning, details), so the reader picks the sheet whose header row the caller scores highest.
"""

import io
import re
import zipfile
from collections.abc import Callable
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from xml.etree import ElementTree as ET

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
MAX_UNZIPPED = 100 * 1024 * 1024  # refuse zip bombs
_BUILTIN_DATE_FORMATS = set(range(14, 23)) | set(range(27, 37)) | set(range(45, 48)) | set(range(50, 59))
_EPOCH = datetime(1899, 12, 30)


def _col_index(ref: str) -> int:
    letters = re.match(r"[A-Z]+", ref or "")
    n = 0
    for ch in letters.group(0) if letters else "":
        n = n * 26 + ord(ch) - 64
    return n - 1


def _shared_strings(zf: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    out = []
    for si in ET.fromstring(zf.read("xl/sharedStrings.xml")).iter(NS + "si"):
        parts = []
        for child in si:  # plain text, or rich text runs; skip phonetic hints
            if child.tag == NS + "t":
                parts.append(child.text or "")
            elif child.tag == NS + "r":
                parts.extend(t.text or "" for t in child.findall(NS + "t"))
        out.append("".join(parts))
    return out


def _date_styles(zf: zipfile.ZipFile) -> set[int]:
    """Indexes of cell styles that show a date or time (their numbers are day counts)."""
    if "xl/styles.xml" not in zf.namelist():
        return set()
    root = ET.fromstring(zf.read("xl/styles.xml"))
    custom = {int(n.get("numFmtId")): n.get("formatCode") or "" for n in root.iter(NS + "numFmt")}

    def is_date(fmt_id: int) -> bool:
        if fmt_id in _BUILTIN_DATE_FORMATS:
            return True
        code = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", custom.get(fmt_id, ""))
        return bool(re.search(r"[dmyhs]", code, re.I))

    xfs = root.find(NS + "cellXfs")
    return {i for i, xf in enumerate(xfs if xfs is not None else []) if is_date(int(xf.get("numFmtId") or 0))}


def _number(v: str) -> str:
    try:
        d = Decimal(v)
    except InvalidOperation:
        return v
    return str(int(d)) if d == d.to_integral_value() else format(d.normalize(), "f")


def _serial_to_text(v: str) -> str:
    try:
        dt = _EPOCH + timedelta(seconds=round(float(v) * 86400))
    except (ValueError, OverflowError):
        return v
    if dt.hour == dt.minute == dt.second == 0:
        return dt.strftime("%Y-%m-%d")
    return dt.strftime("%Y-%m-%d %H:%M" + (":%S" if dt.second else ""))


def _read_sheet(xml: bytes, shared: list[str], date_styles: set[int], max_rows: int) -> list[list[str]]:
    rows: list[list[str]] = []
    for r in ET.fromstring(xml).iter(NS + "row"):
        cells: dict[int, str] = {}
        for pos, c in enumerate(r.findall(NS + "c")):
            idx = _col_index(c.get("r") or "") if c.get("r") else pos
            t, v = c.get("t"), c.findtext(NS + "v")
            if t == "s":
                text = shared[int(v)] if v is not None and v.isdigit() and int(v) < len(shared) else ""
            elif t == "inlineStr":
                text = "".join(x.text or "" for x in c.iter(NS + "t"))
            elif t == "b":
                text = "1" if v == "1" else "0"
            elif t == "e":
                text = ""
            elif t == "str":
                text = v or ""
            elif v is None:
                text = ""
            elif int(c.get("s") or 0) in date_styles:
                text = _serial_to_text(v)
            else:
                text = _number(v)
            if text.strip():
                cells[idx] = text.strip()
        if cells:
            rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
            if len(rows) > max_rows + 1:
                raise ValueError(f"file has more than {max_rows:,} rows; split it")
    return rows


def best_sheet(data: bytes, score: Callable[[list[str]], int], max_rows: int) -> list[list[str]]:
    """Rows (as lists of text, header first) of the sheet whose header row gets the highest score."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ValueError("The file is not a valid Excel (.xlsx) file") from None
    if sum(i.file_size for i in zf.infolist()) > MAX_UNZIPPED:
        raise ValueError("The Excel file is too large")
    sheets = sorted((n for n in zf.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)),
                    key=lambda n: int(re.findall(r"\d+", n)[-1]))
    if not sheets:
        raise ValueError("No sheet found in the Excel file")
    shared, date_styles = _shared_strings(zf), _date_styles(zf)
    best: list[list[str]] = []
    best_score = -1
    for name in sheets:
        rows = _read_sheet(zf.read(name), shared, date_styles, max_rows)
        s = score(rows[0]) if rows else 0
        if s > best_score:
            best, best_score = rows, s
    return best
