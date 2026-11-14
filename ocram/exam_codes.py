"""The kinds of exam and the terms, in long form and as the codes of the exam identifier
<course>-<term>-<exam> (CP1-F26-Q2). One list for the editor, the generation app, the command line and the
aggregation, so that each reads and writes the codes the same way. The codes are in the QR codes of printed
exams: a code already used is never changed."""

import re

EXAM_KINDS = {"Midterm": "M", "Final": "F", "Partial": "P", "Quiz": "Q", "In-class assignment": "A"}   # long form -> code
TERMS = {"Fall": "F", "Spring": "S", "Summer": "U"}

_KIND_NAMES = {code: name for name, code in EXAM_KINDS.items()}   # code -> long form
_TERM_NAMES = {code: name for name, code in TERMS.items()}


def exam_code(kind: str, number: int | None = None) -> str:
    """Q2 for ("Quiz", 2); M for ("Midterm", None)."""
    return EXAM_KINDS[kind] + (str(number) if number else "")


def term_code(term: str, year: int) -> str:
    """F26 for ("Fall", 2026)."""
    return f"{TERMS[term]}{year % 100:02d}"


def split_exam_code(code: str) -> tuple[str, int | None]:
    """("Quiz", 2) for Q2, ("Midterm", None) for M. A letter that isn't a known kind stays as it is
    (a code from another version of the app); ("", None) for an empty code."""
    found = re.fullmatch(r"([A-Z]*)(\d*)", code.strip())
    if not found:
        return code, None
    letters, digits = found.groups()
    return _KIND_NAMES.get(letters, letters), int(digits) if digits else None


def split_term_code(code: str) -> tuple[str, int | None]:
    """("Fall", 2026) for F26. An unknown letter stays as it is; a code without two digits: the year is None."""
    found = re.fullmatch(r"([A-Z]*)(\d{2})?", code.strip())
    if not found:
        return code, None
    letters, digits = found.groups()
    return _TERM_NAMES.get(letters, letters), 2000 + int(digits) if digits else None
