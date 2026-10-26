"""Make the exam copies PDF: N copies of the proof-reading exam PDF, each page with its own QR.

The page QR drawn by LaTeX (``<exam>/3``) is covered with white and replaced
by one that also carries the copy number (``<exam>/17/3``; older exams
``<exam>|v1|p3`` and ``<exam>|v1|c17|p3``), so that scanned pages can be
grouped by copy whatever the scan order. The footer ("3 / 7") becomes
"Copy 17 · page 3/7", for a person (or the local model) to read when the QR
code doesn't.

With a class list, copies can be personalized: the student's name and identifier are
printed in the identification boxes, and copies.csv (next to the exam copies PDF)
records which copy went to whom, so that `omr read` identifies those sheets
from the copy number alone.
"""

import csv
from collections.abc import Callable
from pathlib import Path

import pymupdf
import segno

from .layout import Layout
from .qrcodes import format_code
from .roster import Student

PT_PER_MM = 72 / 25.4
COVER_MARGIN_MM = 1.0  # white margin around the replaced QR
FOOTER_SIZE = 9        # pt: \footnotesize of the 11pt exam class
MUTED = (0x6B / 255, 0x72 / 255, 0x80 / 255)   # the style's muted gray


def draw_qr(page: pymupdf.Page, text: str, x: float, y: float, size: float) -> None:
    """Draw a QR code as vector squares, its top-left corner at (x, y), side `size` (mm)."""
    qr = segno.make(text, error="m", micro=False)
    matrix = [list(row) for row in qr.matrix]
    module = size / len(matrix) * PT_PER_MM
    x0, y0 = x * PT_PER_MM, y * PT_PER_MM

    cover = pymupdf.Rect(x0, y0, x0 + size * PT_PER_MM, y0 + size * PT_PER_MM)
    cover += (-COVER_MARGIN_MM * PT_PER_MM, -COVER_MARGIN_MM * PT_PER_MM,
              COVER_MARGIN_MM * PT_PER_MM, COVER_MARGIN_MM * PT_PER_MM)
    page.draw_rect(cover, color=None, fill=(1, 1, 1), width=0)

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
    """Replace the LaTeX footer ("3 / 7", its box from the layout file) with `text`,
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


def fill_identity(page: pymupdf.Page, layout: Layout, student: Student) -> None:
    """Print the student's name in the character boxes and the identifier on its line."""
    ink = (0.05, 0.1, 0.35)
    for kind, text in (("firstname", student.first_name), ("lastname", student.last_name)):
        boxes = sorted(layout.boxes_on(1, kind), key=lambda b: b.x)
        for box, ch in zip(boxes, text.upper()):
            size = box.h * PT_PER_MM * 0.6
            width = pymupdf.get_text_length(ch, fontname="helv", fontsize=size)
            # one letter centred in its box, baseline a quarter of the box above its bottom
            page.insert_text(((box.x + box.w / 2) * PT_PER_MM - width / 2, (box.y + box.h * 0.75) * PT_PER_MM),
                             ch, fontsize=size, fontname="helv", color=ink)
    line = layout.boxes_on(1, "identifier")
    if line:
        b = line[0]
        page.insert_text(((b.x + 2) * PT_PER_MM, (b.y + b.h - 2.5) * PT_PER_MM), student.identifier, fontsize=11,
                         fontname="helv", color=ink)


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
                   students: list[Student | None] | None = None) -> None:
    """`progress(phase, done, total)` is called after each copy (GUI progress bar).
    `students`: one per copy (None for a copy without name), printed on page 1."""
    if students is not None and len(students) != copies:
        raise ValueError(f"{len(students)} students for {copies} copies")
    src = pymupdf.open(student_pdf)
    if len(src) != layout.n_pages:
        raise ValueError(f"{student_pdf} has {len(src)} pages, the layout file {layout.n_pages}: "
                         "rebuild both with the same compile")
    w_mm, h_mm = src[0].rect.width / PT_PER_MM, src[0].rect.height / PT_PER_MM
    if abs(w_mm - layout.width) > 0.5 or abs(h_mm - layout.height) > 0.5:
        raise ValueError(f"{student_pdf}: page size does not match the layout file")

    doc = pymupdf.open()
    for copy in range(first_copy, first_copy + copies):
        doc.insert_pdf(src)
        for page_no in range(1, layout.n_pages + 1):
            page = doc[len(doc) - layout.n_pages + page_no - 1]
            box = layout.qr_box(page_no)
            draw_qr(page, format_code(layout.exam, layout.version, page_no, copy, legacy=layout.legacy_qr),
                    box.x, box.y, box.w)
            footer = layout.boxes_on(page_no, "footer")   # none in layouts built before 2026-10-25
            if footer:
                stamp_footer(page, footer[0], footer_text(copy, page_no, layout.n_pages))
        student = students[copy - first_copy] if students else None
        if student:
            fill_identity(doc[len(doc) - layout.n_pages], layout, student)
        if progress:
            progress("print", copy - first_copy + 1, copies)
    doc.save(out, garbage=4, deflate=True)
