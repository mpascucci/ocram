"""Exports (part 4): the scores (<course>_<title>_scores.csv) and one annotated PDF per sheet.

The annotated PDF is made of the aligned page images (straightened, so upside-
down scans come out right), with the corrector's marks in red where they were
placed, each item's score in the right margin next to its answer, the total at
the top of page 1, and the comments: inline ones as PDF text annotations at
their spot, numbered ones as [n] stamps with their text on a feedback sheet at
the end (only if the student has numbered comments).
"""

import csv
import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import pymupdf

from . import grading as g
from .examfolder import CORRECTION_PDF, exam_folder_of
from .items import heading
from .layout import Layout, load_layout
from .roster import DEFAULT_LABEL
from .scanio import read_png
from .store import Store

PT = 72 / 25.4
RED = (0.8, 0.05, 0.05)
NOTE_FILL = (1, 0.97, 0.85)


@dataclass
class ExportSummary:
    scores: Path | None = None
    pdfs: list[Path] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def layout_of(store: Store) -> Layout:
    """The layout file the read folder was scanned with. If it was moved (the read folder
    moved to build/read/, the exam to another folder), a file of the same name is looked
    for in the read folder's exam/ (the snapshot, unpacked), then in the working folder's
    build/ and the working folder itself; the one found is recorded."""
    row = store.db.execute("SELECT value FROM meta WHERE key = 'layout'").fetchone()
    if not row:
        raise ValueError(f"no layout file recorded in {store.work}: run Read again")
    recorded = Path(row[0])
    if recorded.exists():
        return load_layout(recorded)
    folder = exam_folder_of(store.work)
    for moved in (store.work / "exam" / recorded.name, folder / "build" / recorded.name, folder / recorded.name):
        if moved.exists():
            with store.db:
                store.db.execute("UPDATE meta SET value = ? WHERE key = 'layout'", (str(moved.resolve()),))
            return load_layout(moved)
    raise ValueError(f"the layout file of this read folder is missing: {recorded} (scanned with it). Put "
                     f"{recorded.name} (with the exam's .typ and PDF) in {folder / 'build'}, or start again "
                     f"with a new read folder")


def _fmt(x: float) -> str:
    return f"{x:.2f}".rstrip("0").rstrip(".")


# -- scores.csv ----------------------------------------------------------------

def export_scores(store: Store, path: Path, id_label: str = DEFAULT_LABEL) -> list[str]:
    """One row per sheet (sorted by student name), then roster students with no sheet.
    The identifier column is headed with the label printed on the sheet.
    Returns warnings (unconfirmed identifications, answers still to grade)."""
    items = g.items(store)
    warnings = []
    rows = []
    taken = set()
    for copy in store.copies():
        sh = g.sheet(store, copy)
        st = g.student(store, sh["identifier"]) if sh else None
        taken.add(sh["identifier"] if sh else None)
        score = g.sheet_score(store, copy, items)
        status = sh["status"] if sh else "unidentified"
        if status != "confirmed":
            warnings.append(f"copy {copy}: identification not confirmed ({status})")
        if score.to_grade:
            warnings.append(f"copy {copy}: {score.to_grade} answer(s) not graded yet")
        rows.append([copy, status, st["first_name"] if st else "", st["last_name"] if st else "",
                     g.shown_identifier(st["identifier"]) if st else ""] + [_fmt(score.items[i.key]) for i in items]
                    + [_fmt(score.raw), _fmt(score.total_weight), f"{score.percent:.2f}", score.to_grade])
    rows.sort(key=lambda r: (r[3] == "", r[3].lower(), r[2].lower(), r[0]))
    for st in g.students(store):
        if st["identifier"] not in taken:
            rows.append(["", "no sheet", st["first_name"], st["last_name"], g.shown_identifier(st["identifier"])]
                        + [""] * (len(items) + 4))
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["copy", "identification", "first_name", "last_name", id_label]
                   + [f"Q{i.key}" + (" (bonus)" if i.bonus else "") for i in items]
                   + ["points", "total_weight", "percent", "to_grade"])
        w.writerows(rows)
    return warnings


# -- annotated PDF -------------------------------------------------------------

def _anchor(layout: Layout, item: g.Item):
    """Where an item's score goes: next to its first answer area or bubble."""
    for b in layout.boxes:
        if (b.question, b.part) == (item.question, item.part) and b.kind in ("answer-area", "choice", "multichoice"):
            return b
    return None


def _draw_mark(page: pymupdf.Page, kind: str, x: float, y: float) -> None:
    px, py = x * PT, y * PT
    if kind == "X":
        d = 1.8 * PT
        for s in (1, -1):
            page.draw_line((px - d, py - s * d), (px + d, py + s * d), color=RED, width=1.6)
    elif kind == "~":
        page.insert_text((px - 2.4 * PT, py + 2.2 * PT), "~", fontsize=22, fontname="hebo", color=RED)


LINE_GAP_MM = 9   # omr.typ's line-gap


def _draw_zero(doc: pymupdf.Document, layout: Layout, item: g.Item) -> None:
    """0 points: each written answer area struck through line by line, a sketch crossed out;
    multiple choice: only "0 points" written in the margin, left of the score."""
    for b in layout.boxes:
        if (b.question, b.part) != (item.question, item.part):
            continue
        page = doc[b.page - 1]
        if b.kind == "answer-area":
            if b.label == "sketch":
                for y0, y1 in ((b.y, b.y + b.h), (b.y + b.h, b.y)):
                    page.draw_line((b.x * PT, y0 * PT), ((b.x + b.w) * PT, y1 * PT), color=RED, width=1.4)
            else:
                n = max(1, round(b.h / LINE_GAP_MM))
                for k in range(n):
                    y = (b.y + (k + 0.5) * b.h / n) * PT
                    page.draw_line((b.x * PT, y), ((b.x + b.w) * PT, y), color=RED, width=1.4)
    box = _anchor(layout, item)
    if box is not None and box.kind in ("choice", "multichoice"):
        rect = pymupdf.Rect((layout.width - 50) * PT, (box.y - 1) * PT, (layout.width - 23) * PT, (box.y + 5) * PT)
        doc[box.page - 1].insert_textbox(rect, "0 points", fontsize=8, fontname="hebo", color=RED,
                                         align=pymupdf.TEXT_ALIGN_RIGHT)


def _note_rect(layout: Layout, x: float, y: float, text: str) -> pymupdf.Rect:
    width = min(70.0, max(30.0, layout.width - 12 - x))
    x = min(x, layout.width - 12 - width)
    chars_per_line = width / 1.55
    lines = sum(max(1, math.ceil(len(line) / chars_per_line)) for line in text.split("\n"))
    height = lines * 3.6 + 2.5
    y = min(y, layout.height - 22 - height)
    return pymupdf.Rect(x * PT, y * PT, (x + width) * PT, (y + height) * PT)


def annotated_pdf(store: Store, layout: Layout, copy: int, out: Path, items: list[g.Item] | None = None) -> None:
    items = items if items is not None else g.items(store)
    score = g.sheet_score(store, copy, items)
    images = store.page_images()
    doc = pymupdf.open()
    for n in range(1, layout.n_pages + 1):
        page = doc.new_page(width=layout.width * PT, height=layout.height * PT)
        if (copy, n) in images:
            ok, jpg = cv2.imencode(".jpg", read_png(images[(copy, n)]), [cv2.IMWRITE_JPEG_QUALITY, 80])
            page.insert_image(page.rect, stream=jpg.tobytes())
        else:
            page.insert_text((25 * PT, 40 * PT), f"Page {n} was not scanned.", fontsize=14, color=RED)

    # marks
    for item in items:
        for m in g.marks_of(store, copy, item):
            if m["kind"] == g.ZERO:   # over the whole answer, not where the mark is
                _draw_zero(doc, layout, item)
            else:
                _draw_mark(doc[m["page"] - 1], m["kind"], m["x"], m["y"])

    # item scores in the right margin
    for item in items:
        if score.status[item.key] == "absent":
            continue
        box = _anchor(layout, item)
        if box is None:
            continue
        text = f"{_fmt(score.items[item.key])}/{_fmt(item.weight)}"
        page = doc[box.page - 1]
        rect = pymupdf.Rect((layout.width - 22) * PT, (box.y - 1) * PT, (layout.width - 11) * PT, (box.y + 5) * PT)
        page.insert_textbox(rect, text, fontsize=8, fontname="hebo", color=RED, align=pymupdf.TEXT_ALIGN_RIGHT)

    # total on page 1, in the top margin
    doc[0].insert_text((25 * PT, 7.5 * PT),
                       f"Score: {score.percent:.1f}%  ({_fmt(score.raw)} / {_fmt(score.total_weight)} points; "
                       f"points of each question in the right margin)",
                       fontsize=10, fontname="hebo", color=RED)

    # comments: inline as annotations, numbered as [n] + feedback sheet
    numbered: list[tuple[int, g.Item, str]] = []
    by_item = {(i.question, i.part): i for i in items}
    for c in g.comments_of(store, copy):
        page = doc[c["page"] - 1]
        if c["mode"] == "numbered":
            numbered.append((len(numbered) + 1, by_item.get((c["question"], c["part"])), c["text"]))
            page.insert_text((c["x"] * PT, c["y"] * PT), f"[{len(numbered)}]", fontsize=10, fontname="hebo", color=RED)
        else:
            annot = page.add_freetext_annot(_note_rect(layout, c["x"], c["y"], c["text"]), c["text"], fontsize=8,
                                            fontname="helv", text_color=RED, fill_color=NOTE_FILL, border_width=0.5)
            annot.set_flags(pymupdf.PDF_ANNOT_IS_PRINT)
            annot.update()

    if numbered:
        _feedback_sheet(doc, layout, store, copy, score, numbered, items)
    doc.save(out, garbage=3, deflate=True)


def _feedback_sheet(doc, layout: Layout, store: Store, copy: int, score: g.SheetScore,
                    numbered: list[tuple[int, g.Item, str]], items: list[g.Item]) -> None:
    sh = g.sheet(store, copy)
    st = g.student(store, sh["identifier"]) if sh else None
    page = doc.new_page(width=layout.width * PT, height=layout.height * PT)
    y = 25.0
    title = f"Feedback  {st['first_name']} {st['last_name']}" if st else f"Feedback  copy {copy}"
    page.insert_text((22 * PT, y * PT), title, fontsize=15, fontname="hebo")
    y += 6
    page.insert_text((22 * PT, y * PT), f"Score: {score.percent:.1f}%  ({_fmt(score.raw)} / "
                     f"{_fmt(score.total_weight)} points)", fontsize=10, fontname="helv")
    y += 10
    for item in items:
        notes = [(n, t) for n, i, t in numbered if i == item]
        if not notes:
            continue
        lines = [f"{item.label}   {_fmt(score.items[item.key])} / {_fmt(item.weight)} points"] + \
                [f"[{n}]  {t}" for n, t in notes]
        for k, line in enumerate(lines):
            height = 5.0 * max(1, math.ceil(len(line) / 95)) + 1
            if y + height > layout.height - 20:
                page = doc.new_page(width=layout.width * PT, height=layout.height * PT)
                y = 25.0
            rect = pymupdf.Rect(22 * PT, (y - 4) * PT, (layout.width - 22) * PT, (y - 4 + height + 2) * PT)
            page.insert_textbox(rect, line, fontsize=10 if k else 11, fontname="helv" if k else "hebo",
                                color=(0, 0, 0) if k == 0 else RED)
            y += height
        y += 4


def _safe(name: str) -> str:
    return re.sub(r"[^\w\-]+", "_", name).strip("_") or "x"


def scores_name(layout: Layout) -> str:
    """Name of the scores file, from the exam's course and title (the snapshot's exam.json
    next to the layout file, else the items file there): course code, title
    and term, e.g. CP1_Midterm_Fall_2026_scores.csv (scores.csv without them). The course
    code is the one of the Initialize form; older exams: the first word of the course."""
    code = ""
    try:
        data = json.loads(layout.path.with_name("exam.json").read_text(encoding="utf-8"))
        course, title, code = data.get("course", ""), data.get("title", ""), data.get("course_code", "")
    except (OSError, ValueError):
        course, title = heading(layout.path.with_name(layout.path.name.removesuffix(".omr.csv") + ".items.json"))
    code = code or (course.split()[0] if course else "")
    return f"{_safe(f'{code} {title}')}_scores.csv" if code or title else "scores.csv"


def export_all(store: Store, out_dir: Path, layout: Layout | None = None,
               id_label: str = DEFAULT_LABEL) -> ExportSummary:
    layout = layout or layout_of(store)
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = ExportSummary(scores=out_dir / scores_name(layout))
    summary.warnings = export_scores(store, summary.scores, id_label)
    items = g.items(store)
    (out_dir / CORRECTION_PDF).mkdir(exist_ok=True)
    for copy in store.copies():
        sh = g.sheet(store, copy)
        st = g.student(store, sh["identifier"]) if sh else None
        name = f"{_safe(st['last_name'])}_{_safe(st['first_name'])}_c{copy:03d}" if st else f"copy{copy:03d}"
        path = out_dir / CORRECTION_PDF / f"{name}.pdf"
        annotated_pdf(store, layout, copy, path, items)
        summary.pdfs.append(path)
    with store.db:
        store.db.execute("INSERT OR REPLACE INTO meta VALUES ('export_hash', ?)", (results_hash(store),))
    return summary


# what the export reads: keep in sync with export_scores and annotated_pdf, or a change there
# won't show as "changed since the last export" (transcriptions, comment suggestions and the
# comment library are left out: they don't reach the export)
EXPORTED = ("SELECT * FROM items", "SELECT * FROM students", "SELECT * FROM sheets", "SELECT * FROM marks",
            "SELECT * FROM comments", "SELECT * FROM answers_done", "SELECT * FROM bubbles",
            "SELECT DISTINCT copy, question, part FROM crops")


def results_hash(store: Store) -> str:
    """Fingerprint of what the export is made from (rows in any order), and the scan used for each page."""
    h = hashlib.sha256()
    for sql in EXPORTED:
        for row in sorted(repr(tuple(r)) for r in store.db.execute(sql)):
            h.update(row.encode())
        h.update(b"\0")
    h.update(repr(sorted((k, str(v)) for k, v in store.page_images().items())).encode())
    return h.hexdigest()


def export_state(store: Store) -> str:
    """"none" (never exported), "current" or "changed" since the last export."""
    row = store.db.execute("SELECT value FROM meta WHERE key = 'export_hash'").fetchone()
    return "none" if not row else "current" if row[0] == results_hash(store) else "changed"
