"""Text encoded in the page QR codes.

Format: ``<exam>/<copy>/<page>``, e.g. ``CP1-F26-M/17/3``, in the exam copies PDF. The layout
file's ``qr`` rows have no copy field (``CP1-F26-M/3``): the proof-reading exam PDF has no QR
code, only the empty square. With an exam id of capitals, digits and ``-`` (course, term and
exam codes, the session after the course code if the exam has one: ``CP1-2-F26-M``), the whole text is in the QR
alphanumeric mode, so the code stays small (21x21 modules, up to 20 characters).

Older exams: ``<exam>|v<version>|c<copy>|p<page>``, e.g. ``CP1-F26-midterm|v1|c17|p3``
(``CP1-F26-midterm|v1|p3`` without copy). Still read, and kept when such an exam is
printed again (``legacy``).
"""

import re
from dataclasses import dataclass

_EXAM = re.compile(r"[^/|:\s]+")   # an exam id of the current format


@dataclass(frozen=True)
class PageCode:
    exam: str
    version: str
    page: int
    copy: int | None = None
    legacy: bool = False   # the older format with "|" and a version


def format_code(exam: str, version: str, page: int, copy: int | None = None, legacy: bool = False) -> str:
    if not legacy:
        return "/".join([exam] + ([str(copy)] if copy is not None else []) + [str(page)])
    fields = [exam, f"v{version}"]
    if copy is not None:
        fields.append(f"c{copy}")
    fields.append(f"p{page}")
    return "|".join(fields)


def parse_code(text: str) -> PageCode | None:
    """Parse a page QR text; None if it isn't one of ours."""
    text = text.strip()
    if "|" in text:
        return _parse_legacy(text)
    fields = text.split("/")
    if len(fields) not in (2, 3) or not _EXAM.fullmatch(fields[0]):
        return None
    if not all(f.isdigit() for f in fields[1:]):
        return None
    page = int(fields[-1])
    copy = int(fields[1]) if len(fields) == 3 else None
    return PageCode(exam=fields[0], version="1", page=page, copy=copy)


def _parse_legacy(text: str) -> PageCode | None:
    fields = text.split("|")
    if len(fields) < 3 or not fields[0]:
        return None
    values: dict[str, str] = {}
    for field in fields[1:]:
        if len(field) < 2 or field[0] not in "vcp" or field[0] in values:
            return None
        values[field[0]] = field[1:]
    if "v" not in values or "p" not in values:
        return None
    try:
        page = int(values["p"])
        copy = int(values["c"]) if "c" in values else None
    except ValueError:
        return None
    return PageCode(exam=fields[0], version=values["v"], page=page, copy=copy, legacy=True)
