"""Make the exam copies PDF: N copies of the proof-reading exam PDF, each page with its own QR.

Each page gets a QR code in the square the style leaves empty (the layout file's
``qr`` box), with the exam, copy and page (``<exam>/17/3``), so that scanned pages
can be grouped by copy whatever the scan order. The footer ("3 / 7") becomes
"Copy 17 · page 3/7", for a person (or the local model) to read when the QR
code doesn't.

With a class list, copies can be personalized: the student's name and identifier are
printed in the identification boxes, and copies.csv (next to the exam copies PDF)
records which copy went to whom, so that Read identifies those sheets
from the copy number alone.
"""

import csv
from collections.abc import Callable
from pathlib import Path

import pymupdf
import segno

from .export.protect import derive_password
from .layout import Layout
from .qrcodes import format_code
from .roster import Student

PT_PER_MM = 72 / 25.4
COVER_MARGIN_MM = 1.0  # white margin around the replaced footer
FOOTER_SIZE = 9.35     # pt: the style's footer, 0.85em of 11pt
MUTED = (0x6B / 255, 0x72 / 255, 0x80 / 255)   # the style's muted gray


def draw_qr(page: pymupdf.Page, text: str, x: float, y: float, size: float) -> None:
    """Draw a QR code as vector squares, its top-left corner at (x, y), side `size` (mm)."""
    qr = segno.make(text, error="m", micro=False)
    matrix = [list(row) for row in qr.matrix]
    module = size / len(matrix) * PT_PER_MM
    x0, y0 = x * PT_PER_MM, y * PT_PER_MM
    shape = page.new_shape()
    for r, row in enumerate(matrix):
        c = 0
        while c < len(row):
            if not row[c]:
                c += 1
                continue
            start = c
            while c < len(row) and row[c]:
                c += 1
            # one rectangle per run of dark modules, slightly overlapping the next row
            shape.draw_rect(pymupdf.Rect(x0 + start * module, y0 + r * module,
                                         x0 + c * module, y0 + (r + 1) * module + 0.05))
    shape.finish(color=None, fill=(0, 0, 0), width=0)
    shape.commit()


def footer_text(copy: int, page: int, n_pages: int) -> str:
    return f"Copy {copy} \u00b7 page {page}/{n_pages}"


def stamp_footer(page: pymupdf.Page, box, text: str) -> None:
    """Replace the footer ("3 / 7", its box from the layout file) with `text`,
    centred on it, in the same size and gray: covered with white, like the QR."""
    width = pymupdf.get_text_length(text, fontname="helv", fontsize=FOOTER_SIZE)
    cx, top, bottom = (box.x + box.w / 2) * PT_PER_MM, box.y * PT_PER_MM, (box.y + box.h) * PT_PER_MM
    margin = COVER_MARGIN_MM * PT_PER_MM
    half = max(width, box.w * PT_PER_MM) / 2 + margin
    page.draw_rect(pymupdf.Rect(cx - half, top - margin, cx + half, bottom + margin), color=None, fill=(1, 1, 1),
                   width=0)
    # baseline: the box's height above its bottom is mostly the digits' height
    page.insert_text((cx - width / 2, top + 0.75 * (bottom - top)), text, fontname="helv", fontsize=FOOTER_SIZE,
                     color=MUTED)


COPY_ID_SIZE = 9.0          # pt
COPY_ID_GAP_MM = 3.0        # from the stamp's baseline to the top of the title box
COPY_ID_FALLBACK_MM = 27.0  # the baseline when the title box is not found


def header_top(pdf: Path) -> float | None:
    """The top (mm) of the title box on page 1 of the proof-reading exam PDF (vector, also when the copies are
    printed as images): the topmost filled rectangle wider than half the page and narrower than the page."""
    with pymupdf.open(pdf) as doc:
        page = doc[0]
        wide = [d["rect"] for d in page.get_drawings() if d.get("fill") is not None
                and page.rect.width / 2 < d["rect"].width < 0.95 * page.rect.width]
    return min(r.y0 for r in wide) / PT_PER_MM if wide else None


def stamp_copy_id(page: pymupdf.Page, code: str, right: float, baseline: float) -> None:
    """"Copy ID: XXXXXX" on page 1, in the footer's size and gray, its right end at `right` (mm) and its
    baseline at `baseline` (mm): the copy's password for the HTML pages, in the white space above the title box.
    Read ignores it (it reads by the layout's positions and the QR codes)."""
    text = f"Copy ID: {code}"
    width = pymupdf.get_text_length(text, fontname="helv", fontsize=COPY_ID_SIZE)
    page.insert_text((right * PT_PER_MM - width, baseline * PT_PER_MM), text, fontname="helv",
                     fontsize=COPY_ID_SIZE, color=MUTED)


BANNER = "Write in CAPITAL LETTERS"   # the start of the identification's banner (omr.typ: identification)


def id_banner(pdf: Path) -> pymupdf.Rect | None:
    """Where the banner above the name boxes is on page 1 of the proof-reading exam PDF (vector, also
    when the copies are printed as images): the filled box around its text, else the text itself; None
    if not found (another wording)."""
    with pymupdf.open(pdf) as doc:
        page = doc[0]
        found = page.search_for(BANNER)
        if not found:
            return None
        text = found[0]
        boxes = [d["rect"] for d in page.get_drawings() if d.get("fill") is not None
                 and d["rect"].contains(text) and d["rect"].height < 4 * text.height]
        return pymupdf.Rect(min(boxes, key=lambda r: r.get_area()) if boxes else text)


def fill_identity(page: pymupdf.Page, layout: Layout, student: Student, banner: pymupdf.Rect | None = None) -> None:
    """Print the student's name and the identifier on its line. The character boxes are not needed
    (a named copy is identified by its copy number, copies.csv): each row of boxes is covered in white
    and the name written there in normal text, whole, and the banner asking for capital letters
    (`banner`, id_banner) covered too (the layout unchanged)."""
    ink = (0.05, 0.1, 0.35)
    if banner is not None:
        page.draw_rect(pymupdf.Rect(banner.x0 - 0.5, banner.y0 - 0.5, banner.x1 + 0.5, banner.y1 + 0.5),
                       color=None, fill=(1, 1, 1))
    for kind, text in (("firstname", student.first_name), ("lastname", student.last_name)):
        boxes = layout.boxes_on(1, kind)
        if not boxes:
            continue
        pad = 0.4   # the boxes' outlines too
        x0, y0 = min(b.x for b in boxes) - pad, min(b.y for b in boxes) - pad
        x1, y1 = max(b.x + b.w for b in boxes) + pad, max(b.y + b.h for b in boxes) + pad
        page.draw_rect(pymupdf.Rect(x0 * PT_PER_MM, y0 * PT_PER_MM, x1 * PT_PER_MM, y1 * PT_PER_MM),
                       color=None, fill=(1, 1, 1))
        # 12 pt, smaller if the name is longer than the row
        size = min(12.0, 12.0 * (x1 - x0 - 2) * PT_PER_MM / max(1.0, pymupdf.get_text_length(text, "helv", 12.0)))
        page.insert_text(((x0 + 1) * PT_PER_MM, (y0 + (y1 - y0) * 0.72) * PT_PER_MM), text, fontsize=size,
                         fontname="helv", color=ink)
    line = layout.boxes_on(1, "identifier")
    if line:
        b = line[0]
        page.insert_text(((b.x + 2) * PT_PER_MM, (b.y + b.h - 2.5) * PT_PER_MM), student.identifier, fontsize=11,
                         fontname="helv", color=ink)


HEADER_BAND_MM = 35.0   # the running header of pages 2+ is in the top margin (29 mm in the style)


def header_name_field(pdf: Path) -> tuple[pymupdf.Rect, float | None] | None:
    """Where the `Name: ____` field of the running header is on page 2 of the proof-reading exam PDF (vector, also
    when the copies are printed as images): the rectangle of its label `Name:` and the baseline (pt) of its rule
    (None if no rule is found: the label's baseline is used). None if the exam has one page, or the header has
    no such field (another wording). Only the top band of the page is searched: the title may contain "Name:"."""
    with pymupdf.open(pdf) as doc:
        if len(doc) < 2:
            return None
        page = doc[1]
        found = [r for r in page.search_for("Name:") if r.y0 < HEADER_BAND_MM * PT_PER_MM]
        if not found:
            return None
        label = max(found, key=lambda r: r.x0)   # the last in the line: the title's words come first
        rules = [d["rect"] for d in page.get_drawings() if d["rect"].height < 1.5 and d["rect"].width > 20
                 and d["rect"].x0 >= label.x1 - 1 and label.y0 - 2 <= d["rect"].y0 <= label.y1 + 2]
        return pymupdf.Rect(label), (rules[0].y0 if rules else None)


def fill_header_name(page: pymupdf.Page, field: tuple[pymupdf.Rect, float | None], right_mm: float,
                     student: Student) -> None:
    """On a page after the first of a named copy: the rule of the header's `Name:` field covered in white and the
    student's name and identifier ("Elena Esposito - 123456") written over it, in the ink of page 1 (`field`: header_name_field; the label stays)."""
    label, rule_y = field
    baseline = rule_y if rule_y is not None else label.y1 - 0.2 * label.height
    right = right_mm * PT_PER_MM
    left = label.x1 + 3.0
    page.draw_rect(pymupdf.Rect(left - 2.5, label.y0 - 1.0, right + 0.5, max(label.y1, baseline) + 1.5),
                   color=None, fill=(1, 1, 1))
    text = " - ".join(t for t in (f"{student.first_name} {student.last_name}".strip(), student.identifier.strip()) if t)
    size = min(10.0, 10.0 * (right - left) / max(1.0, pymupdf.get_text_length(text, "helv", 10.0)))
    page.insert_text((left, baseline - 1.5), text, fontsize=size, fontname="helv", color=(0.05, 0.1, 0.35))


def write_copies(path: Path, students: list[Student | None], first_copy: int = 1) -> None:
    """copies.csv: copy number -> student (empty for the copies printed without a name)."""
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["copy", "first_name", "last_name", "identifier"])
        for i, st in enumerate(students):
            w.writerow([first_copy + i] + ([st.first_name, st.last_name, st.identifier] if st else ["", "", ""]))


def read_copies(path: Path) -> dict[int, str]:
    """copies.csv -> {copy: identifier} for the personalized copies."""
    if not path.exists():
        return {}
    with open(path, newline="", encoding="utf-8") as f:
        return {int(r["copy"]): r["identifier"].strip() for r in csv.DictReader(f) if r["identifier"].strip()}


def make_print_pdf(layout: Layout, student_pdf: Path, copies: int, out: Path,
                   first_copy: int = 1, progress: Callable[[str, int, int], None] | None = None,
                   students: list[Student | None] | None = None, password_key: bytes | None = None,
                   two_sided: bool | None = None) -> None:
    """`progress(phase, done, total)` is called after each copy (GUI progress bar).
    `two_sided`: the printing the PDF asks the print dialog for (None: it asks for nothing). True: a copy with
    an odd number of pages ends with a blank page, so each copy starts on a new sheet.
    `students`: one per copy (None for a copy without name), printed on page 1 and in the header's `Name:` field
    of the next pages.
    `password_key`: the exam's key (`examfolder.ensure_password_key`): each copy's password is printed on page 1
    as "Copy ID: XXXXXX" (none without a key)."""
    if students is not None and len(students) != copies:
        raise ValueError(f"{len(students)} students for {copies} copies")
    src = pymupdf.open(student_pdf)
    if len(src) != layout.n_pages:
        raise ValueError(f"{student_pdf} has {len(src)} pages, the layout file {layout.n_pages}: "
                         "rebuild both with the same compile")
    w_mm, h_mm = src[0].rect.width / PT_PER_MM, src[0].rect.height / PT_PER_MM
    if abs(w_mm - layout.width) > 0.5 or abs(h_mm - layout.height) > 0.5:
        raise ValueError(f"{student_pdf}: page size does not match the layout file")

    banner = id_banner(layout.pdf_path() if layout.pdf_path().exists() else student_pdf) if students else None
    name_field = header_name_field(layout.pdf_path() if layout.pdf_path().exists() else student_pdf) if students else None
    id_right = layout.body_right   # the content's right edge
    top = header_top(layout.pdf_path() if layout.pdf_path().exists() else student_pdf) if password_key else None
    id_baseline = top - COPY_ID_GAP_MM if top else COPY_ID_FALLBACK_MM
    doc = pymupdf.open()
    for copy in range(first_copy, first_copy + copies):
        doc.insert_pdf(src)
        for page_no in range(1, layout.n_pages + 1):
            page = doc[len(doc) - layout.n_pages + page_no - 1]
            box = layout.qr_box(page_no)
            draw_qr(page, format_code(layout.exam, page_no, copy),
                    box.x, box.y, box.w)
            footer = layout.boxes_on(page_no, "footer")   # none in layouts built before 2026-10-25
            if footer:
                stamp_footer(page, footer[0], footer_text(copy, page_no, layout.n_pages))
        if password_key:
            stamp_copy_id(doc[len(doc) - layout.n_pages], derive_password(password_key, copy), id_right, id_baseline)
        student = students[copy - first_copy] if students else None
        if student:
            fill_identity(doc[len(doc) - layout.n_pages], layout, student, banner)
            if name_field:
                for page_no in range(2, layout.n_pages + 1):
                    fill_header_name(doc[len(doc) - layout.n_pages + page_no - 1], name_field, id_right, student)
        if two_sided and layout.n_pages % 2:
            # after the copy's stamping (which counts from the end); nothing on it: Read skips a page as blank
            # only without markers and ink
            doc.new_page(width=src[0].rect.width, height=src[0].rect.height)
        if progress:
            progress("print", copy - first_copy + 1, copies)
    if two_sided is not None:
        set_duplex(doc, two_sided)
    doc.save(out, garbage=4, deflate=True)


DUPLEX = "ViewerPreferences/Duplex"   # in the PDF's catalog


def set_duplex(doc: pymupdf.Document, two_sided: bool) -> None:
    """Ask the print dialog for two-sided (long edge: portrait pages) or one-sided printing; viewers that
    don't read this keep their own default."""
    doc.xref_set_key(doc.pdf_catalog(), "ViewerPreferences",
                     f"<</Duplex/{'DuplexFlipLongEdge' if two_sided else 'Simplex'}>>")


def duplex_of(doc: pymupdf.Document) -> bool | None:
    """The `two_sided` a copies PDF was made with (`set_duplex`); None if it asks for nothing."""
    kind, value = doc.xref_get_key(doc.pdf_catalog(), DUPLEX)
    return value != "/Simplex" if kind == "name" else None
