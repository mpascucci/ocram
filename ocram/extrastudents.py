"""Extra students: a student added in Identification who sits the exam later (absent on the day).

A copy may already have been printed for them, or not; the corrector says which (Identification, "Add a
student for a late exam"):

- a copy is already printed: nothing to make, the student waits for the scan (`add_extra`);
- which printed copies are unused: `unused_copies`, and `reprint_pdf` to print some of them again;
- a new copy: `new_copy_pdf` makes a one-copy PDF with the next free number and the student's name, and
  the copy is recorded for the student (`extra_students.copy`), so Read confirms it when it is scanned.

The table `extra_students` survives a new Read of the class list (`sync` puts the students back). The new copy
is made from the exam as printed (the snapshot's files), never from the source that may have been edited since.
"""

import csv
import zipfile
from pathlib import Path
from typing import Callable

import pymupdf

from . import printconfig, snapshot, stats
from .examfolder import EXPORT, ensure_password_key
from .layout import Layout
from .printing import duplex_of, make_print_pdf, set_duplex, stamp_footer
from .roster import Student, normalize_identifier
from .scanio import sha256
from .store import Store


def extras(store: Store) -> list:
    """The extra students, by last name."""
    return store.db.execute("SELECT * FROM extra_students ORDER BY last_name, first_name").fetchall()


def add_extra(store: Store, first_name: str, last_name: str, identifier: str, copy: int | None = None) -> None:
    """Record an extra student (and list them with the students). ValueError without a name or an identifier,
    or with a copy that belongs to another student."""
    first_name, last_name, identifier = first_name.strip(), last_name.strip(), identifier.strip()
    if not (first_name or last_name):
        raise ValueError("write the student's name")
    if not identifier:
        raise ValueError("write the student's ID (it identifies them on the scanned copy)")
    if copy is not None:
        other = store.db.execute("SELECT identifier FROM extra_students WHERE copy = ? AND identifier != ?",
                                 (copy, identifier)).fetchone()
        if other:
            raise ValueError(f"copy {copy} is already made for another student")
    with store.db:
        store.db.execute("""INSERT INTO extra_students (identifier, first_name, last_name, copy) VALUES (?, ?, ?, ?)
                            ON CONFLICT (identifier) DO UPDATE SET first_name = excluded.first_name,
                                last_name = excluded.last_name, copy = COALESCE(excluded.copy, copy)""",
                         (identifier, first_name, last_name, copy))
        store.db.execute("INSERT OR IGNORE INTO students VALUES (?, ?, ?, NULL)", (identifier, first_name, last_name))


def remove_extra(store: Store, identifier: str) -> None:
    """Forget an extra student (not one of the class list). ValueError if a confirmed sheet belongs to them."""
    if store.db.execute("SELECT 1 FROM sheets WHERE identifier = ? AND status = 'confirmed'", (identifier,)).fetchone():
        raise ValueError("a confirmed copy belongs to this student: undo it first")
    row = store.db.execute("SELECT copy FROM extra_students WHERE identifier = ?", (identifier,)).fetchone()
    with store.db:
        store.db.execute("DELETE FROM extra_students WHERE identifier = ?", (identifier,))
        store.db.execute("DELETE FROM students WHERE identifier = ? AND row IS NULL", (identifier,))
        if row and row["copy"]:   # a copy made here for them goes too (its number and PDF); a printed one stays
            made = store.db.execute("SELECT pdf FROM made_copies WHERE copy = ?", (row["copy"],)).fetchone()
            if made:
                (store.work.parent.parent / made["pdf"]).unlink(missing_ok=True)
                store.db.execute("DELETE FROM made_copies WHERE copy = ?", (row["copy"],))


def sync(store: Store) -> int:
    """After the class list is read again (which empties `students`): the extra students back among the
    students, and the copies made for them confirmed when they are scanned (a decision already taken is kept).
    Returns the number of copies confirmed."""
    n = 0
    with store.db:
        for e in extras(store):
            store.db.execute("INSERT OR IGNORE INTO students VALUES (?, ?, ?, NULL)",
                             (e["identifier"], e["first_name"], e["last_name"]))
            if e["copy"] is None or e["copy"] not in store.copies():
                continue
            row = store.db.execute("SELECT status FROM sheets WHERE copy = ?", (e["copy"],)).fetchone()
            if row and row["status"] in ("confirmed", "unassigned"):
                continue
            store.db.execute("""INSERT INTO sheets (copy, identifier, status, clear) VALUES (?, ?, 'confirmed', 1)
                                ON CONFLICT (copy) DO UPDATE SET identifier = excluded.identifier, status = 'confirmed'""",
                             (e["copy"], e["identifier"]))
            n += 1
    return n


def _exam_info(folder: Path) -> dict | None:
    snap = snapshot.current(folder)
    return snapshot.info(snap) if snap else None


def _printed_copies(snap: Path, info: dict) -> pymupdf.Document:
    """The exam copies PDF as printed, from the snapshot."""
    with zipfile.ZipFile(snap) as z:
        return pymupdf.open(stream=z.read(info["print_pdf"]), filetype="pdf")


def printed_count(folder: Path) -> int:
    """How many copies were printed (the exam as printed), 0 without a snapshot."""
    info = _exam_info(folder)
    return int(info["copies"]) if info else 0


def printed_names(store: Store) -> dict[int, str]:
    """{copy: "Last, First"} of the copies printed with a name (the exam's copies.csv)."""
    path = store.work / snapshot.EXTRACTED / "copies.csv"
    if not path.exists():
        return {}
    with open(path, newline="", encoding="utf-8") as f:
        return {int(r["copy"]): f"{r['last_name']}, {r['first_name']}".strip(", ")
                for r in csv.DictReader(f) if r["copy"].strip() and (r["first_name"] or r["last_name"])}


def printed_copy_of(store: Store, identifier: str) -> int | None:
    """The copy printed with this student's name (the exam's copies.csv), if one was."""
    path = store.work / snapshot.EXTRACTED / "copies.csv"
    if not path.exists() or not identifier:
        return None
    key = normalize_identifier(identifier)
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["copy"].strip() and normalize_identifier(r.get("identifier", "")) == key:
                return int(r["copy"])
    return None


def next_copy(store: Store, folder: Path) -> int:
    """The next free copy number: above every copy printed, scanned, made for an extra student, or held by a
    confirmed sheet never scanned (an absent student's, `set_absent_without_scan`)."""
    made = [r["copy"] for r in store.db.execute("SELECT copy FROM extra_students WHERE copy IS NOT NULL")]
    made += [r["copy"] for r in store.db.execute("SELECT copy FROM made_copies")]
    made += [r["copy"] for r in store.db.execute("SELECT copy FROM sheets WHERE status = 'confirmed'")]
    return max([printed_count(folder), *store.copies(), *made]) + 1


def unused_copies(store: Store, folder: Path) -> list[tuple[int, str]]:
    """The printed copies with no scan and no confirmed student, nor made for an extra student: [(copy, the name
    it was printed with or "")]. These are the copies that may be given to a student who comes late."""
    n = printed_count(folder)
    names = printed_names(store)
    taken = set(store.copies())
    taken |= {r["copy"] for r in store.db.execute("SELECT copy FROM sheets WHERE status = 'confirmed'")}
    taken |= {r["copy"] for r in store.db.execute("SELECT copy FROM extra_students WHERE copy IS NOT NULL")}
    made = {r["copy"]: r["name"] for r in store.db.execute("SELECT copy, name FROM made_copies")}
    # the copies made here come after the printed ones; kept when their student is removed, to be given to another
    return [(c, names.get(c) or made.get(c, "")) for c in [*range(1, n + 1), *sorted(made)] if c not in taken]


def absent_without_scan(store: Store) -> dict[str, int]:
    """{identifier: copy} of the students marked absent on a copy never scanned (`set_absent_without_scan`)."""
    scanned = set(store.copies())
    return {r["identifier"]: r["copy"] for r in store.db.execute(
        """SELECT s.copy, s.identifier FROM sheets s JOIN absent_sheets a ON a.copy = s.copy
           WHERE s.status = 'confirmed' AND s.identifier IS NOT NULL""") if r["copy"] not in scanned}


def absent_copy_for(store: Store, folder: Path, identifier: str) -> int:
    """The copy that carries the absence of a student with no scanned copy: the one already holding it, else the
    copy printed with their name or made for them, else the lowest unused copy printed without a name, else the
    next free number (no PDF: the number only)."""
    held = absent_without_scan(store).get(identifier)
    if held is not None:
        return held
    scanned = set(store.copies())
    made = store.db.execute("SELECT copy FROM extra_students WHERE identifier = ? AND copy IS NOT NULL",
                            (identifier,)).fetchone()
    own = made["copy"] if made else printed_copy_of(store, identifier)
    if own is not None and own not in scanned:
        return own
    blank = [c for c, name in unused_copies(store, folder) if not name]
    return min(blank) if blank else next_copy(store, folder)


def set_absent_without_scan(store: Store, folder: Path, identifier: str, on: bool) -> int | None:
    """A student with no scanned copy was absent (Identification, "Without a scanned copy"): a copy
    (`absent_copy_for`) is confirmed for them and marked absent, so Results, the scores export and Aggregate give
    them 0% like any absent student. Not a confirmation of the model's reading: only the "absent" event is
    recorded in the grading statistics. Off: both rows go, the copy is free again. Returns the copy (None if
    off and there was none). ValueError if the copy has another confirmed student or was scanned meanwhile."""
    if not on:
        copy = absent_without_scan(store).get(identifier)
        if copy is None:
            return None
        with store.db:
            store.db.execute("DELETE FROM absent_sheets WHERE copy = ?", (copy,))
            store.db.execute("DELETE FROM sheets WHERE copy = ?", (copy,))
        stats.record(store, "absent", copy, on=False)
        return copy
    copy = absent_copy_for(store, folder, identifier)
    if copy in store.copies():
        raise ValueError(f"copy {copy} was scanned: mark the student absent on its card")
    other = store.db.execute("SELECT identifier FROM sheets WHERE copy = ? AND status = 'confirmed'",
                             (copy,)).fetchone()
    if other and other["identifier"] != identifier:
        raise ValueError(f"copy {copy} is confirmed for another student")
    with store.db:
        store.db.execute("""INSERT INTO sheets (copy, identifier, status) VALUES (?, ?, 'confirmed')
                            ON CONFLICT (copy) DO UPDATE SET identifier = excluded.identifier, status = 'confirmed'""",
                         (copy, identifier))
        store.db.execute("INSERT OR IGNORE INTO absent_sheets VALUES (?)", (copy,))
    stats.record(store, "absent", copy, on=True)
    return copy


def made_pdf(store: Store, folder: Path, copy: int) -> Path | None:
    """The PDF of a copy made here (`new_copy_pdf`), if it is one and the file is still there."""
    row = store.db.execute("SELECT pdf FROM made_copies WHERE copy = ?", (copy,)).fetchone()
    path = folder / row["pdf"] if row else None
    return path if path and path.exists() else None


def reprint_pdf(folder: Path, copies: list[int], out: Path) -> Path:
    """The pages of these copies, taken from the exam copies PDF of the snapshot, in a new PDF to print again.
    ValueError without a snapshot or when a copy was not printed."""
    snap, info = snapshot.current(folder), _exam_info(folder)
    if snap is None or info is None:
        raise ValueError("no snapshot of the exam: make the exam copies PDF in Create")
    if not copies or any(not 1 <= c <= int(info["copies"]) for c in copies):
        raise ValueError("choose copies among the printed ones")
    src = _printed_copies(snap, info)
    # the copies PDF holds copy 1 first, all as long: the exam's pages, and a blank one if padded
    per_copy = len(src) // int(info["copies"])
    doc = pymupdf.open()
    for c in sorted(set(copies)):
        doc.insert_pdf(src, from_page=(c - 1) * per_copy, to_page=c * per_copy - 1)
    two_sided = duplex_of(src)
    if two_sided is not None:
        set_duplex(doc, two_sided)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out, garbage=4, deflate=True)
    return out


def use_empty_copy(store: Store, folder: Path, layout: Layout, first_name: str, last_name: str,
                   identifier: str) -> tuple[int, Path]:
    """An empty copy for a student who has none to scan: the proof-reading exam PDF, with no QR codes and no
    printed number, its footer marked "ADDED copy · page k/n", put in the scans folder. The next Read gives its
    pages the next free copy number, confirmed for the student, and the corrector grades it question by question
    (every answer empty). Returns (copy, the PDF)."""
    first_name, last_name, identifier = first_name.strip(), last_name.strip(), identifier.strip()
    if not (first_name or last_name) or not identifier:
        raise ValueError("write the student's name and ID")
    existing = store.db.execute("SELECT copy FROM extra_students WHERE identifier = ?", (identifier,)).fetchone()
    if existing and existing["copy"]:
        raise ValueError(f"copy {existing['copy']} was already made for this student")
    copy = next_copy(store, folder)
    doc = pymupdf.open(layout.pdf_path())
    if len(doc) != layout.n_pages:
        raise ValueError(f"{layout.pdf_path().name} has {len(doc)} pages, the layout file {layout.n_pages}")
    for page_no in range(1, layout.n_pages + 1):
        footer = layout.boxes_on(page_no, "footer")   # none in layouts built before 2026-10-25
        if footer:
            stamp_footer(doc[page_no - 1], footer[0], f"ADDED copy · page {page_no}/{layout.n_pages}")
    # a file of its own (its sha256 tells Read which copy it is, and two students' files must differ)
    doc.set_metadata({"subject": f"ADDED copy {copy}: {identifier}"})
    out = folder / "scans" / f"added_copy_{copy}.pdf"
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out, garbage=4, deflate=True)
    add_extra(store, first_name, last_name, identifier, copy)
    with store.db:
        store.db.execute("UPDATE extra_students SET added_sha = ? WHERE identifier = ?", (sha256(out), identifier))
    return copy, out


def new_copy_pdf(store: Store, folder: Path, layout: Layout, first_name: str, last_name: str, identifier: str,
                 progress: Callable[[str, int, int], None] | None = None) -> tuple[int, Path]:
    """A copy for a student who comes late: the next free number, QR codes, the footer, the copy ID and the
    student's name, from the exam as printed (`layout` is the snapshot's). The student is recorded with the
    copy. Returns (copy, the PDF in export/)."""
    first_name, last_name, identifier = first_name.strip(), last_name.strip(), identifier.strip()
    if not (first_name or last_name) or not identifier:
        raise ValueError("write the student's name and ID")
    existing = store.db.execute("SELECT copy FROM extra_students WHERE identifier = ?", (identifier,)).fetchone()
    if existing and existing["copy"]:
        raise ValueError(f"copy {existing['copy']} was already made for this student")
    copy = next_copy(store, folder)
    snap, info = snapshot.current(folder), _exam_info(folder) or {}
    try:
        two_sided = duplex_of(_printed_copies(snap, info)) if snap else None   # as the other copies
    except (OSError, KeyError, RuntimeError, ValueError):
        two_sided = None   # the stored PDF can't be read: the copy is made all the same
    embedding = (info.get("print") or {}).get("embedding", "as-built")
    out = folder / EXPORT / f"{layout.path.name.removesuffix('.omr.csv')}_copy_{copy}_to_print.pdf"
    out.parent.mkdir(parents=True, exist_ok=True)
    with printconfig.temp_dir() as tmp:
        pdf = printconfig.prepared_pdf(layout.pdf_path(), embedding, Path(tmp))
        make_print_pdf(layout, pdf, 1, out, first_copy=copy, progress=progress,
                       students=[Student(first_name, last_name, identifier, 0)],
                       password_key=ensure_password_key(folder), two_sided=two_sided)
    add_extra(store, first_name, last_name, identifier, copy)
    with store.db:
        store.db.execute("INSERT OR REPLACE INTO made_copies VALUES (?, ?, ?)",
                         (copy, out.relative_to(folder).as_posix(), f"{last_name}, {first_name}".strip(", ")))
    return copy, out
