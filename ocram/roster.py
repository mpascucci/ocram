"""The class list (plan/6-identifier-roster.md).

A CSV or Excel export is read once by the import dialog (`read_table`,
`guess_columns`, `students_from`), and only first name, last name and identifier
(a student ID or an email address) are written to `class_list.csv` in the
working folder (`write_roster`); the apps read that file (`load_roster`).
"""

import csv
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

FILE_NAME = "class_list.csv"
COLUMNS = {"first_name": "First name", "last_name": "Last name", "identifier": "Identifier"}
# accepted column names, compared after removing case, spaces and punctuation; for the
# identifier, an ID column is preferred to an email column
VARIANTS = {
    "first_name": ["firstname", "first", "givenname", "nome"],
    "last_name": ["lastname", "last", "surname", "familyname", "cognome"],
    "identifier": ["identifier", "id", "studentid", "studentnumber", "studentno", "idnumber", "matricola",
                   "matriculationnumber", "emailaddress", "email", "mail", "emailaddr"],
}
HEADER_SEARCH_ROWS = 10
DEFAULT_LABEL = "ID"   # without a class list: one kind of identifier for every student


@dataclass(frozen=True)
class Student:
    first_name: str
    last_name: str
    identifier: str  # as written in the class list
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


def normalize_identifier(text: str) -> str:
    """Lower case, spaces removed: two identifiers are the same student if these are equal."""
    return re.sub(r"\s", "", text.lower())


def identifier_key(text: str) -> str:
    """What handwriting is compared with: an email's part before the @ (the domain is
    mostly the same for all students, it would only make different addresses look alike)."""
    return normalize_identifier(text).split("@")[0]


def sheet_names(path: str | Path) -> list[str]:
    """The sheets of an Excel file ([] for a CSV)."""
    path = Path(path)
    if path.suffix.lower() not in (".xlsx", ".xlsm"):
        return []
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True)
    names = wb.sheetnames
    wb.close()
    return names


def read_table(path: str | Path, sheet: str | None = None) -> list[list[str]]:
    """All rows of a CSV or Excel file (an Excel sheet by name, else the first), as text."""
    path = Path(path)
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        ws = wb[sheet] if sheet else wb.worksheets[0]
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
    raise ValueError(f"{path}: the class list must be a .csv or .xlsx file")


def columns_of(header: list[str]) -> dict[str, int]:
    """The column of each field found in a header row, by the first matching variant."""
    keys = [_key(h) for h in header]
    found: dict[str, int] = {}
    for field, variants in VARIANTS.items():
        for v in variants:
            if v in keys and keys.index(v) not in found.values():
                found[field] = keys.index(v)
                break
    return found


def guess_columns(rows: list[list[str]]) -> tuple[int, dict[str, int]]:
    """Header row (0-based) and the column of each field found there: the row of the
    first rows with most fields found (exports sometimes start with a title line)."""
    best = (0, {})
    for h, row in enumerate(rows[:HEADER_SEARCH_ROWS]):
        columns = columns_of(row)
        if len(columns) > len(best[1]):
            best = (h, columns)
    return best


def propose_label(values: list[str]) -> str:
    """The label printed before the identifier line, from the column's values."""
    values = [v for v in values if v]
    if not values:
        return DEFAULT_LABEL
    return "Email" if sum("@" in v for v in values) > len(values) / 2 else "Student ID"


def students_from(rows: list[list[str]], header: int, columns: dict[str, int],
                  warn: Callable[[str], None] = print) -> list[Student]:
    """The students of the rows under the header; rows missing a field and duplicate
    identifiers are skipped with a warning."""
    students: list[Student] = []
    seen: dict[str, int] = {}
    for r, row in enumerate(rows[header + 1:], start=header + 2):
        if not any(row):
            continue
        get = lambda f: row[columns[f]].strip() if columns[f] < len(row) else ""
        first, last, identifier = get("first_name"), get("last_name"), get("identifier")
        if not (first and last and identifier):
            warn(f"row {r} skipped: missing first name, last name or identifier")
            continue
        key = normalize_identifier(identifier)
        if key in seen:
            warn(f"row {r} skipped: identifier {identifier} already on row {seen[key]}")
            continue
        seen[key] = r
        students.append(Student(first, last, identifier, r))
    return students


def write_roster(students: list[Student], path: str | Path) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as f:  # BOM: Excel shows accents right
        w = csv.writer(f)
        w.writerow(COLUMNS.values())
        for s in students:
            w.writerow([s.first_name, s.last_name, s.identifier])


def load_roster(path: str | Path, warn: Callable[[str], None] = print) -> list[Student]:
    """The students of a class list written by `write_roster`."""
    path = Path(path)
    rows = read_table(path)
    if not rows or rows[0][:3] != list(COLUMNS.values()):
        raise ValueError(f"{path}: not a class list written by the apps "
                         f"(columns {', '.join(COLUMNS.values())}): import it again")
    students = students_from(rows, 0, {f: i for i, f in enumerate(COLUMNS)}, warn)
    if not students:
        raise ValueError(f"{path}: no students found")
    return students
