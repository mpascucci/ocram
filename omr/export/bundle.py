"""The whole export (scores and PDFs) and the fingerprint of what it is made from."""

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .. import grading as g
from ..examfolder import CORRECTION_PDF
from ..items import heading
from ..layout import Layout
from ..roster import DEFAULT_LABEL
from ..store import Store
from .sheets import FORMATS, export_scores
from .pdfs import annotated_pdf
from .common import layout_of


@dataclass
class ExportSummary:
    scores: Path | None = None
    pdfs: list[Path] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _safe(name: str) -> str:
    return re.sub(r"[^\w\-]+", "_", name).strip("_") or "x"


def scores_name(layout: Layout, ext: str = ".csv") -> str:
    """Name of the scores file, from the exam's course and title (the snapshot's exam.json
    next to the layout file, else the items file there): course code, title
    and term, e.g. CP1_Midterm_Fall_2026_scores.csv (scores.csv without them; `ext` .xlsx or .ods: a workbook). The course
    code is the one of the Initialize form; older exams: the first word of the course."""
    code = ""
    try:
        data = json.loads(layout.path.with_name("exam.json").read_text(encoding="utf-8"))
        course, title, code = data.get("course", ""), data.get("title", ""), data.get("course_code", "")
    except (OSError, ValueError):
        course, title = heading(layout.path.with_name(layout.path.name.removesuffix(".omr.csv") + ".items.json"))
    code = code or (course.split()[0] if course else "")
    return f"{_safe(f'{code} {title}')}_scores{ext}" if code or title else f"scores{ext}"


def remove_old_pdfs(folder: Path) -> None:
    """Delete the PDFs of an earlier export (other files are left), all or none: each is first
    renamed aside, so a PDF open in another program (locked on Windows) stops the export before
    anything is deleted or written."""
    aside = []
    for pdf in sorted(folder.glob("*.pdf")) if folder.is_dir() else []:
        try:
            aside.append((pdf, pdf.rename(pdf.with_name(pdf.name + ".old"))))
        except OSError:
            for name, moved in aside:
                moved.rename(name)
            raise ValueError(f"close {pdf.name} (open in another program?) and export again") from None
    for _, moved in aside:
        moved.unlink()


def export_all(store: Store, out_dir: Path, layout: Layout | None = None, id_label: str = DEFAULT_LABEL,
               letters: dict | None = None, grade_in_scores: bool = True, pdfs: bool = True,
               grade_in_pdfs: bool = False, fmt: str = ".csv", plots: bool = False, percent_in_pdfs: bool = True,
               scores: bool = True, options: dict | None = None,
               line: tuple[str, float] = ("dashed", 0.3), comment_pt: float = 8) -> ExportSummary:
    """The scores, a CSV or a workbook (`fmt`, one of FORMATS: .xlsx Excel, .ods OpenDocument; the
    letter grades given `letters`, {copy: letter grade}, and `grade_in_scores`: a column of the CSV,
    a sheet of the workbook; with `plots` a workbook's sheet of statistics and charts), and, with
    `pdfs`, one annotated PDF per sheet (the percent with `percent_in_pdfs`, the grade given `letters`
    and `grade_in_pdfs`). The Export tab exports each on its own: what is not exported now is left as
    it was. What is exported replaces the earlier export's: the scores files of the other formats are
    removed, and so are the earlier PDFs: none left under an old name or from an old export. `options`
    (the grading and the export choices) go into the fingerprint with the store."""
    if fmt not in FORMATS:
        raise ValueError(f"unknown format {fmt!r} (one of {', '.join(FORMATS)})")
    layout = layout or layout_of(store)
    out_dir.mkdir(parents=True, exist_ok=True)
    if pdfs:
        remove_old_pdfs(out_dir / CORRECTION_PDF)
        (out_dir / CORRECTION_PDF).mkdir(exist_ok=True)
    summary = ExportSummary(scores=out_dir / scores_name(layout, fmt) if scores else None)
    if scores:
        for other in FORMATS:
            if other != fmt:
                (out_dir / scores_name(layout, other)).unlink(missing_ok=True)
        summary.warnings = export_scores(store, summary.scores, id_label, letters if grade_in_scores else None,
                                         plots=plots)
    items = g.items(store)
    for copy in store.graded_copies() if pdfs else []:
        sh = g.sheet(store, copy)
        st = g.student(store, sh["identifier"]) if sh else None
        name = f"{_safe(st['last_name'])}_{_safe(st['first_name'])}_c{copy:03d}" if st else f"copy{copy:03d}"
        path = out_dir / CORRECTION_PDF / f"{name}.pdf"
        annotated_pdf(store, layout, copy, path, items, (letters or {}).get(copy, "") if grade_in_pdfs else "",
                      percent_in_pdfs, line, comment_pt)
        summary.pdfs.append(path)
    with store.db:
        store.db.execute("INSERT OR REPLACE INTO meta VALUES ('export_hash', ?)", (results_hash(store, options),))
    return summary


# what the export reads: keep in sync with export_scores and annotated_pdf, or a change there
# won't show as "changed since the last export" (transcriptions, comment suggestions and the
# comment library are left out: they don't reach the export)
EXPORTED = ("SELECT * FROM items", "SELECT * FROM students", "SELECT * FROM sheets", "SELECT * FROM marks",
            "SELECT * FROM comments", "SELECT * FROM answers_done", "SELECT * FROM bubbles",
            "SELECT DISTINCT copy, question, part FROM crops", "SELECT * FROM handwriting",
            "SELECT * FROM grade_overrides", "SELECT * FROM manual_scores", "SELECT * FROM absent_sheets",
            "SELECT * FROM score_overrides")
# a table added after exams were exported: left out of the fingerprint while empty, so an export made before it
# existed doesn't show as "changed" (it changes with the first score typed)
LEFT_OUT_EMPTY = ("SELECT * FROM score_overrides",)


# the Export tab's choices (gui.toml), in the fingerprint's options with the grading (grades.SPEC_KEYS)
EXPORT_KEYS = ("export_format", "export_grade_sheet", "export_plots", "export_percent_pdfs", "export_grade_pdfs",
               "error_line_style", "error_line_width", "comment_font")


def results_hash(store: Store, options: dict | None = None, absolute: bool = False) -> str:
    """Fingerprint of what the export is made from (rows in any order), the scan used for each page,
    and `options`, made outside the store (the grading and the export choices). The page images are
    named relative to the working folder, so that the same exam opened from another path (another
    computer, a renamed folder) is not "changed"; `absolute` is the form fingerprints had before
    2026-11-13 (TEMPORARY, see `export_state`)."""
    h = hashlib.sha256()
    for sql in EXPORTED:
        rows = sorted(repr(tuple(r)) for r in store.db.execute(sql))
        if sql in LEFT_OUT_EMPTY and not rows:
            continue
        for row in rows:
            h.update(row.encode())
        h.update(b"\0")
    images = store.page_images()
    h.update(repr(sorted((k, str(v if absolute else v.relative_to(store.work))) for k, v in images.items())).encode())
    h.update(repr(sorted((k, str(v)) for k, v in (options or {}).items())).encode())
    return h.hexdigest()


def export_state(store: Store, options: dict | None = None) -> str:
    """"none" (never exported), "current" or "changed" since the last export (`options` as given to it)."""
    row = store.db.execute("SELECT value FROM meta WHERE key = 'export_hash'").fetchone()
    if not row:
        return "none"
    # TEMPORARY (2026-11-13): exports made before then fingerprinted the pages' absolute image paths
    same = row[0] in (results_hash(store, options), results_hash(store, options, absolute=True))
    return "current" if same else "changed"
