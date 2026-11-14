"""Text encoded in the page QR codes.

Format: ``<exam>/<copy>/<page>``, e.g. ``CP1-F26-M/17/3``, in the exam copies PDF. The layout
file's ``qr`` rows have no copy field (``CP1-F26-M/3``): the proof-reading exam PDF has no QR
code, only the empty square. With an exam id of capitals, digits and ``-`` (course, term and
exam codes, the session after the course code if the exam has one: ``CP1-2-F26-M``), the whole text is in the QR
alphanumeric mode, so the code stays small (21x21 modules, up to 20 characters).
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


def format_code(exam: str, page: int, copy: int | None = None) -> str:
    return "/".join([exam] + ([str(copy)] if copy is not None else []) + [str(page)])


def parse_code(text: str) -> PageCode | None:
    """Parse a page QR text; None if it isn't one of ours."""
    text = text.strip()
    fields = text.split("/")
    if len(fields) not in (2, 3) or not _EXAM.fullmatch(fields[0]):
        return None
    if not all(f.isdigit() for f in fields[1:]):
        return None
    page = int(fields[-1])
    copy = int(fields[1]) if len(fields) == 3 else None
    return PageCode(exam=fields[0], version="1", page=page, copy=copy)
