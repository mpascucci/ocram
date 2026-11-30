"""Scanned pages: flags, missing pages, what blocks each step, copy summaries and page images."""

import csv
import pymupdf
from pathlib import Path

from ..store import Store
from .item_model import items
from .identity import sheet, sheet_score, student

SCAN_JPEG_QUALITY = 80   # an image scan's page in the PDFs to look at (copy_pdf, page_pdf): looks the same, ~13x smaller


def open_flags(store: Store) -> list:
    """The open flags to resolve (all about pages; warnings left out)."""
    return store.open_flags()


def scanned_page(store: Store, page_id: int):
    """A scanned page with its file."""
    return store.db.execute("""SELECT p.*, f.path AS file FROM pages p JOIN scan_files f ON f.id = p.file_id
                               WHERE p.id = ?""", (page_id,)).fetchone()


def copy_pages(store: Store, copy: int) -> list[int]:
    """Pages of a copy found in the scans (ignored ones left out), sorted."""
    return sorted({r["page"] for r in store.db.execute(
        "SELECT page FROM pages WHERE copy = ? AND status != 'ignored'", (copy,))})


def missing_pages(store: Store) -> list[tuple[int, int]]:
    return [(r["copy"], r["page"]) for r in store.db.execute(
        "SELECT copy, page FROM flags WHERE kind = 'missing-page' AND resolved = 0 ORDER BY copy, page")]


def suggest_assignment(store: Store, page_id: int, n_pages: int) -> tuple[int, int] | None:
    """(copy, page) most likely for a page: where it is now; else what the model read on
    its footer; else from its neighbours in the same scan file (the page after copy 3
    page 1 is copy 3 page 2); else the only missing page of the exam; else the first
    missing page; else None."""
    row = scanned_page(store, page_id)
    if row["copy"] is not None:
        return row["copy"], row["page"]
    if row["footer"]:
        copy, page = row["footer"].split("/")
        return int(copy), int(page)
    near = store.db.execute(
        """SELECT copy, page, idx FROM pages WHERE file_id = ? AND copy IS NOT NULL AND status != 'ignored'
           AND idx IN (?, ?)""", (row["file_id"], row["idx"] - 1, row["idx"] + 1)).fetchall()
    for r in sorted(near, key=lambda r: r["idx"]):
        if r["idx"] < row["idx"] and r["page"] < n_pages:
            return r["copy"], r["page"] + 1
        if r["idx"] > row["idx"] and r["page"] > 1:
            return r["copy"], r["page"] - 1
    missing = missing_pages(store)
    return missing[0] if missing else None


def unconfirmed(store: Store) -> list[int]:
    """Copies whose student isn't confirmed yet (Identification); a sheet marked unassigned is settled."""
    confirmed = {r[0] for r in store.db.execute("SELECT copy FROM sheets WHERE status IN ('confirmed', 'unassigned')")}
    return [c for c in store.copies() if c not in confirmed]


def ident_blocked(store: Store) -> str:
    """Why Results must wait ("" if it needn't): sheets not identified."""
    n = len(unconfirmed(store))
    return f"Confirm every student first (Identification: {n} sheet{'s' * (n > 1)} to confirm)" if n else ""


def grading_blocked(store: Store) -> str:
    """Why grading and export must wait ("" if they needn't): flags to resolve (warnings
    don't count), then sheets not identified."""
    if open_flags(store):
        return "Resolve the flags first (Flags)"
    return ident_blocked(store)


def export_blocked(store: Store) -> str:
    """Why the export must wait ("" if it needn't): what blocks grading, then answers left
    to grade (answers on pages not scanned don't count)."""
    why = grading_blocked(store)
    if why:
        return why
    all_items = items(store)
    n = sum(sheet_score(store, c, all_items).to_grade for c in store.graded_copies())
    return f"Finish grading first (Grading: {n} answer{'s' * (n > 1)} to grade)" if n else ""


def copy_choices(store: Store) -> dict[int, str]:
    """{copy: "Copy 3 · Bruno, Elena (confirmed)"} for every copy printed (the exam as
    printed, exam/copies.csv) or scanned: who it belongs to, else the name it was printed
    with, else "not identified"."""
    printed: dict[int, str] = {}
    path = store.work / "exam" / "copies.csv"
    if path.exists():
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                printed[int(r["copy"])] = f"{r['last_name']}, {r['first_name']}".strip(", ")
    out = {}
    for c in sorted(set(printed) | set(store.copies())):
        s = sheet(store, c)
        who = student(store, s["identifier"]) if s else None
        status = {"confirmed": "confirmed", "proposed": "proposed by the model"}.get(s["status"], "") if s else ""
        if who:
            name = f"{who['last_name']}, {who['first_name']}" + (f" ({status})" if status else "")
        elif s and s["identifier"]:
            name = s["identifier"] + (f" ({status})" if status else "")
        elif printed.get(c):
            name = f"{printed[c]} (printed with the name)"
        else:
            name = "not identified"
        out[c] = f"Copy {c} · {name}"
    return out


def copy_summary(store: Store, copy: int, n_pages: int) -> str:
    """Who a copy belongs to, and which of its pages were found: for choosing a copy."""
    pages = copy_pages(store, copy)
    s = sheet(store, copy)
    who = student(store, s["identifier"]) if s else None
    name = f"{who['first_name']} {who['last_name']}" if who else (s["identifier"] if s and s["identifier"] else "")
    status = {"confirmed": "confirmed", "proposed": "proposed by the model"}.get(s["status"], "") if s else ""
    whose = f"{name} ({status})" if name else "student not identified yet"
    if not pages:
        return f"Copy {copy}: no page found yet; {whose}"
    missing = [p for p in range(1, n_pages + 1) if p not in pages]
    return (f"Copy {copy}: {whose}; pages found {', '.join(map(str, pages))}"
            + (f", missing {', '.join(map(str, missing))}" if missing else ", complete"))


def page_scan(store: Store, copy: int, page: int):
    """The scanned page used for (copy, page) (the first one not ignored), with its file."""
    return store.db.execute("""SELECT p.*, f.path AS file FROM pages p JOIN scan_files f ON f.id = p.file_id
                               WHERE p.copy = ? AND p.page = ? AND p.status != 'ignored' AND p.aligned = 1
                               ORDER BY p.id LIMIT 1""", (copy, page)).fetchone()


def page_pdf(store: Store, copy: int, page: int, out: Path) -> Path | None:
    """One-page PDF of a page as scanned, turned upright, to open in the user's viewer
    (viewers can't be told which page to show): from the scan PDF, or the aligned image
    for image scans. None if the page wasn't scanned."""
    row = page_scan(store, copy, page)
    if row is None:
        return None
    doc = pymupdf.open()
    if not _append_scanned_page(doc, store, row):
        return None
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out)
    return out


def _append_scanned_page(doc, store: Store, row) -> bool:
    """Add the scanned page of a `page_scan` row, upright, as the last page of `doc`; False if its file is gone."""
    source = Path(row["file"])
    if source.suffix.lower() == ".pdf" and source.exists():
        before = len(doc)
        with pymupdf.open(source) as scan:
            doc.insert_pdf(scan, from_page=row["idx"], to_page=row["idx"])
        turn = round((row["rotation_deg"] or 0) / 90) * 90 % 360   # the alignment's rotation, to nearest 90°
        doc[before].set_rotation((doc[before].rotation + turn) % 360)
        return True
    # an image scan, or the PDF moved away: the aligned page
    image = store.work / row["image"]
    if not image.exists():
        return False
    pix = pymupdf.Pixmap(str(image))
    if pix.alpha:
        pix = pymupdf.Pixmap(pix, 0)   # (JPEG has no alpha)
    w, h = 595.0, 595.0 * pix.height / pix.width   # A4 width, the image's proportions
    # stored in the PDF as a JPEG, at full resolution: the PNG kept losslessly weighed ~9 MB a page (a scan's
    # paper grain compresses badly without loss), 61 MB for a copy of 7, slow to open on a tablet; ~0.7 MB this way
    doc.new_page(width=w, height=h).insert_image(pymupdf.Rect(0, 0, w, h),
                                                 stream=pix.tobytes("jpg", jpg_quality=SCAN_JPEG_QUALITY))
    return True


def copy_pdf(store: Store, copy: int, out: Path) -> Path | None:
    """The whole copy as scanned (every page found, in order, upright) as one PDF, to open in the user's
    viewer. None if no page of it can be shown."""
    doc = pymupdf.open()
    for page in copy_pages(store, copy):
        row = page_scan(store, copy, page)
        if row is not None:
            _append_scanned_page(doc, store, row)
    if not len(doc):
        return None
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out)
    return out


def page_image(store: Store, copy: int, page: int):
    return store.page_images().get((copy, page))
