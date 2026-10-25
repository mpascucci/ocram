"""The class roster: CSV or Excel with columns First name, Last name, Email address.

Column names are matched ignoring case and spaces; if one isn't found under
its exact name, a warning names the columns that are there, and a single
close variant is used (see plan/3-optical-reading.md, Roster).
"""

import csv
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

COLUMNS = {"first_name": "First name", "last_name": "Last name", "email": "Email address"}
# accepted variants, compared after removing case, spaces and punctuation
VARIANTS = {
    "first_name": {"firstname", "first", "givenname"},
    "last_name": {"lastname", "last", "surname", "familyname"},
    "email": {"emailaddress", "email", "mail", "emailaddr"},
}
HEADER_SEARCH_ROWS = 10


@dataclass(frozen=True)
class Student:
    first_name: str
    last_name: str
    email: str
    row: int  # row in the file (1-based), for messages

    @property
    def name(self) -> str:
        return f"{self.first_name} {self.last_name}"


def _key(text: str) -> str:
    return re.sub(r"[^a-z]", "", str(text).lower())


def normalize_name(text: str) -> str:
    """Upper case, accents removed; spaces, hyphens and apostrophes dropped
    (students may or may not write them in the boxes)."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[\s\-'’`.]", "", text.upper())


def normalize_email(text: str) -> str:
    return re.sub(r"\s", "", text.lower())


def _read_rows(path: Path) -> list[list[str]]:
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        ws = wb.worksheets[0]
        rows = [["" if v is None else str(v).strip() for v in row] for row in ws.iter_rows(values_only=True)]
        wb.close()
        return rows
    if path.suffix.lower() == ".csv":
        raw = path.read_bytes()
        for encoding in ("utf-8-sig", "cp1252"):
            try:
                text = raw.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        # the most frequent of , ; tab (csv.Sniffer fails on a title line above the header)
        delimiter = max(",;\t", key=text[:8192].count)
        return [[c.strip() for c in row] for row in csv.reader(text.splitlines(), delimiter=delimiter)]
    raise ValueError(f"{path}: the roster must be a .csv or .xlsx file")


def _find_columns(header: list[str]) -> dict[str, int] | None:
    """Column index of each field: the exact name (ignoring case and spaces), or
    else the single close variant. None if a field has neither."""
    keys = [_key(h) for h in header]
    found: dict[str, int] = {}
    for field, name in COLUMNS.items():
        if _key(name) in keys:
            found[field] = keys.index(_key(name))
            continue
        close = [i for i, k in enumerate(keys) if k in VARIANTS[field]]
        if len(close) != 1:
            return None
        found[field] = close[0]
    return found


def load_roster(path: str | Path, warn: Callable[[str], None] = print) -> list[Student]:
    path = Path(path)
    rows = _read_rows(path)
    for h, header in enumerate(rows[:HEADER_SEARCH_ROWS]):
        columns = _find_columns(header)
        if columns:
            break
    else:
        first = next((r for r in rows if any(r)), [])
        raise ValueError(f"{path}: columns {', '.join(repr(c) for c in COLUMNS.values())} not found "
                         f"(first row: {', '.join(repr(c) for c in first if c)})")
    header = rows[h]
    for field, name in COLUMNS.items():
        actual = header[columns[field]]
        if _key(actual) != _key(name):
            warn(f"warning: roster column {name!r} not found; using {actual!r} "
                 f"(columns: {', '.join(repr(c) for c in header if c)})")

    students: list[Student] = []
    seen: dict[str, int] = {}
    for r, row in enumerate(rows[h + 1:], start=h + 2):
        if not any(row):
            continue
        get = lambda f: row[columns[f]].strip() if columns[f] < len(row) else ""
        first, last, email = get("first_name"), get("last_name"), normalize_email(get("email"))
        if not (first and last and email):
            warn(f"warning: roster row {r} skipped: missing first name, last name or email")
            continue
        if "@" not in email:
            warn(f"warning: roster row {r}: {email!r} doesn't look like an email address")
        if email in seen:
            warn(f"warning: roster row {r}: email {email} already on row {seen[email]}; skipped")
            continue
        seen[email] = r
        students.append(Student(first, last, email, r))
    if not students:
        raise ValueError(f"{path}: no students found")
    return students
