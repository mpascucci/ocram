"""Exports (part 4): the scores (<course>_<title>_scores.csv, .xlsx or .ods) and one annotated PDF per sheet.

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
import statistics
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
BLUE = (0.1, 0.25, 0.8)   # marks of an item with a manual score: shown, not counted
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

FORMATS = (".csv", ".xlsx", ".ods")   # the scores file: CSV, Excel or OpenDocument (LibreOffice, OpenOffice)


def export_scores(store: Store, path: Path, id_label: str = DEFAULT_LABEL, letters: dict | None = None,
                  plots: bool = False) -> list[str]:
    """One row per sheet (sorted by student name), then roster students with no sheet.
    The identifier column is headed with the label printed on the sheet. A CSV, or a workbook
    if `path` ends in .xlsx (Excel) or .ods (OpenDocument). With `letters` ({copy: letter grade}):
    in a CSV a grade column after the percent, in a workbook a second sheet "Grades". With `plots`,
    a workbook gets a sheet "Charts": the statistics of the scores, the chart of their distribution and the
    one of each question's average score. Returns warnings (unconfirmed identifications, answers still to grade)."""
    excel = path.suffix in (".xlsx", ".ods")
    column = letters is not None and not excel
    items = g.items(store)
    warnings = []
    rows = []
    taken = set()
    percents = {}
    per_item: dict[str, list[float]] = {i.key: [] for i in items}   # each answer's points, % of its weight
    for copy in store.copies():
        sh = g.sheet(store, copy)
        st = g.student(store, sh["identifier"]) if sh else None
        taken.add(sh["identifier"] if sh else None)
        score = g.sheet_score(store, copy, items)
        percents[copy] = score.percent
        for i in items:
            if score.status[i.key] != "absent" and i.weight:
                per_item[i.key].append(score.items[i.key] / i.weight * 100)
        status = sh["status"] if sh else "unidentified"
        if status != "confirmed":
            warnings.append(f"copy {copy}: identification not confirmed ({status})")
        if score.to_grade:
            warnings.append(f"copy {copy}: {score.to_grade} answer(s) not graded yet")
        rows.append([copy, status, st["first_name"] if st else "", st["last_name"] if st else "",
                     g.shown_identifier(st["identifier"]) if st else ""] + [_fmt(score.items[i.key]) for i in items]
                    + [_fmt(score.raw), _fmt(score.total_weight), f"{score.percent:.2f}"]
                    + ([letters.get(copy, "")] if column else []) + [score.to_grade])
    rows.sort(key=lambda r: (r[3] == "", r[3].lower(), r[2].lower(), r[0]))
    for st in g.students(store):
        if st["identifier"] not in taken:
            rows.append(["", "no sheet", st["first_name"], st["last_name"], g.shown_identifier(st["identifier"])]
                        + [""] * (len(items) + 4 + column))
    head = (["copy", "identification", "first_name", "last_name", id_label]
            + [f"Q{i.key}" + (" (bonus)" if i.bonus else "") for i in items]
            + ["points", "total_weight", "percent"] + (["grade"] if column else []) + ["to_grade"])
    if excel:
        grades = None if letters is None else \
            [["copy", "first_name", "last_name", id_label, "percent", "grade"]] + \
            [r[:1] + r[2:5] + [r[-2], letters.get(r[0], "")] for r in rows if r[0] != ""]
        sheets = [("Scores", [head] + rows)] + ([("Grades", grades)] if grades is not None else [])
        averages = [(f"Q{i.key}" + (" (bonus)" if i.bonus else ""), round(statistics.mean(per_item[i.key]), 1))
                    for i in items if per_item[i.key]]
        plot = plot_tables(percents, averages) if plots else None
        (_write_xlsx if path.suffix == ".xlsx" else _write_ods)(path, sheets, plot)
    else:
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(head)
            w.writerows(rows)
    return warnings


def _number(value):
    """A cell of the workbook: numbers as numbers, the rest as text."""
    if isinstance(value, str):
        try:
            return float(value) if value else value
        except ValueError:
            return value
    return value


@dataclass
class PlotTables:
    """The sheet "Charts": the statistics, then one table per chart (a header row, then label | count)."""
    stats: list[list]
    charts: list[tuple[str, list[list]]]   # (chart title, table)


def plot_tables(percents: dict, averages: list[tuple[str, float]] | None = None) -> PlotTables:
    """The statistics of the final scores, their distribution in bands of 10% (one above 100% if bonus
    points put someone there) and, given `averages` ((question, average %), in exam order), how well
    the class did on each question."""
    values = list(percents.values())
    stats = [["Statistic", "Value"], ["Sheets", len(values)]]
    if values:
        stats += [["Mean %", round(statistics.mean(values), 2)], ["Median %", round(statistics.median(values), 2)],
                  ["Std dev", round(statistics.stdev(values), 2) if len(values) > 1 else 0.0],
                  ["Min %", round(min(values), 2)], ["Max %", round(max(values), 2)]]
    bands = [[f"{k * 10}–{k * 10 + 10}", sum(1 for p in values if k * 10 <= p < k * 10 + 10 or (k == 9 and p == 100))]
             for k in range(10)]
    if any(p > 100 for p in values):
        bands.append([">100", sum(1 for p in values if p > 100)])
    charts = [("Score distribution (%)", [["Score %", "Sheets"]] + bands)]
    if averages:
        charts.append(("Average score per question (%)", [["Question", "Average %"]] + [list(a) for a in averages]))
    return PlotTables(stats, charts)


def _write_xlsx(path: Path, sheets: list[tuple[str, list[list]]], plots: PlotTables | None = None) -> None:
    """The scores workbook (Excel): its sheets (title, rows; the first row the header), then "Charts"
    if given: each table with a bar chart (Excel's own: it can be edited) beside it."""
    import openpyxl
    from openpyxl.chart import BarChart, Reference
    from openpyxl.styles import Font
    wb = openpyxl.Workbook()
    for n, (title, rows) in enumerate(sheets):
        ws = wb.active if n == 0 else wb.create_sheet()
        ws.title = title
        for row in rows:
            ws.append([_number(v) for v in row])
        for cell in ws[1]:
            cell.font = Font(bold=True)
        ws.freeze_panes = "A2"
    if plots is not None:
        ws = wb.create_sheet("Charts")
        for row in plots.stats:
            ws.append(row)
        ws["A1"].font = ws["B1"].font = Font(bold=True)
        row = len(plots.stats) + 2
        for title, table in plots.charts:
            for k, values in enumerate(table):
                for j, v in enumerate(values):
                    ws.cell(row + k, 1 + j, v).font = Font(bold=k == 0)
            chart = BarChart()
            chart.title, chart.legend = title, None
            chart.y_axis.title, chart.x_axis.title = table[0][1], table[0][0]
            chart.add_data(Reference(ws, min_col=2, min_row=row, max_row=row + len(table) - 1), titles_from_data=True)
            chart.set_categories(Reference(ws, min_col=1, min_row=row + 1, max_row=row + len(table) - 1))
            chart.width, chart.height = 16, 7.5
            ws.add_chart(chart, f"D{row}")
            row += max(len(table), 16) + 2   # the next table below this chart
        ws.column_dimensions["A"].width = 14
    wb.save(path)


def _write_ods(path: Path, sheets: list[tuple[str, list[list]]], plots: PlotTables | None = None) -> None:
    """The scores workbook (OpenDocument: LibreOffice, OpenOffice), as `_write_xlsx`; the charts
    are the spreadsheet's own (OpenDocument chart objects)."""
    from odf.opendocument import OpenDocumentSpreadsheet
    from odf.style import Style, TextProperties
    from odf.table import Table, TableCell, TableRow
    from odf.text import P
    doc = OpenDocumentSpreadsheet()
    bold = Style(name="bold", family="table-cell")
    bold.addElement(TextProperties(fontweight="bold"))
    doc.automaticstyles.addElement(bold)

    def cell(value, strong: bool = False) -> TableCell:
        value = _number(value)
        style = {"stylename": bold} if strong else {}
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            c = TableCell(valuetype="float", value=value, **style)
        else:
            c = TableCell(valuetype="string", **style)
        c.addElement(P(text="" if value is None else str(value)))
        return c

    def add_rows(table: Table, rows: list[list]) -> None:
        for k, values in enumerate(rows):
            tr = TableRow()
            for v in values:
                tr.addElement(cell(v, k == 0))
            table.addElement(tr)

    for title, rows in sheets:
        table = Table(name=title)
        add_rows(table, rows)
        doc.spreadsheet.addElement(table)
    if plots is not None:
        table = Table(name="Charts")
        add_rows(table, plots.stats)
        row = len(plots.stats) + 1   # 0-based: the row after a blank one
        add_rows(table, [[]])
        for title, rows in plots.charts:
            first = row
            add_rows(table, rows)
            row += len(rows)
            frame_row = table.childNodes[first]   # the chart beside its table, from its header row
            frame_row.addElement(TableCell())     # column C empty
            holder = TableCell()
            holder.addElement(_ods_chart(doc, title, rows, first + 1))
            frame_row.addElement(holder)
            pad = max(0, 16 - len(rows)) + 1      # the next table below this chart
            add_rows(table, [[]] * pad)
            row += pad
        doc.spreadsheet.addElement(table)
    doc.save(str(path))


def _ods_chart(doc, title: str, rows: list[list], header_row: int):
    """A bar chart of the sheet "Charts"' table at `header_row` (1-based): labels in A, counts in B;
    the frame to put in a cell. The chart keeps a copy of the data (its local table), as
    OpenDocument asks, and refers to the cells."""
    from odf.chart import Axis, Categories, Chart, PlotArea, Series, Title
    from odf.draw import Frame, Object
    from odf.opendocument import OpenDocumentChart
    from odf.style import ChartProperties, GraphicProperties, Style
    from odf.table import Table, TableCell, TableColumns, TableColumn, TableHeaderRows, TableRow, TableRows
    from odf.text import P
    first, last = header_row + 1, header_row + len(rows) - 1
    labels, values = f"Charts.A{first}:Charts.A{last}", f"Charts.B{first}:Charts.B{last}"
    sub = OpenDocumentChart()
    axis_style = Style(name="axis", family="chart")   # the labels shown (LibreOffice hides them without a style)
    axis_style.addElement(ChartProperties(displaylabel="true"))
    wall = Style(name="wall", family="chart")         # a white plot area, as Excel's
    wall.addElement(GraphicProperties(fill="none", stroke="none"))
    bars = Style(name="bars", family="chart")
    bars.addElement(GraphicProperties(fillcolor="#4472c4", stroke="none"))
    for st in (axis_style, wall, bars):
        sub.automaticstyles.addElement(st)
    chart = Chart(attributes={"class": "chart:bar"}, width="16cm", height="7.5cm")
    t = Title()
    t.addElement(P(text=title))
    chart.addElement(t)
    area = PlotArea(cellrangeaddress=f"Charts.A{first}:Charts.B{last}", datasourcehaslabels="none")
    for dimension, name, label in (("x", "primary-x", rows[0][0]), ("y", "primary-y", rows[0][1])):
        axis = Axis(dimension=dimension, name=name, stylename=axis_style)
        at = Title()
        at.addElement(P(text=str(label)))
        axis.addElement(at)
        if dimension == "x":
            axis.addElement(Categories(cellrangeaddress=labels))
        area.addElement(axis)
    area.addElement(Series(valuescellrangeaddress=values, stylename=bars, attributes={"class": "chart:bar"}))
    from odf.chart import Wall
    area.addElement(Wall(stylename=wall))
    chart.addElement(area)
    local = Table(name="local-table")   # the chart's copy of the data
    cols = TableColumns()
    cols.addElement(TableColumn(numbercolumnsrepeated=2))
    local.addElement(cols)
    head = TableHeaderRows()
    hr = TableRow()
    for v in rows[0]:
        c = TableCell(valuetype="string")
        c.addElement(P(text=str(v)))
        hr.addElement(c)
    head.addElement(hr)
    local.addElement(head)
    body = TableRows()
    for label, count in rows[1:]:
        tr = TableRow()
        c = TableCell(valuetype="string")
        c.addElement(P(text=str(label)))
        tr.addElement(c)
        c = TableCell(valuetype="float", value=count)
        c.addElement(P(text=str(count)))
        tr.addElement(c)
        body.addElement(tr)
    local.addElement(body)
    chart.addElement(local)
    sub.chart.addElement(chart)
    frame = Frame(width="16cm", height="7.5cm", anchortype="paragraph")
    frame.addElement(Object(href=doc.addObject(sub), notifyonupdateofranges=f"{labels} {values}"))
    return frame


# -- annotated PDF -------------------------------------------------------------

def _anchor(layout: Layout, item: g.Item):
    """Where an item's score goes: next to its first answer area or bubble."""
    for b in layout.boxes:
        if (b.question, b.part) == (item.question, item.part) and b.kind in ("answer-area", "choice", "multichoice"):
            return b
    return None


def _draw_mark(page: pymupdf.Page, kind: str, x: float, y: float, color=RED) -> None:
    px, py = x * PT, y * PT
    if kind == "X":
        d = 1.8 * PT
        for s in (1, -1):
            page.draw_line((px - d, py - s * d), (px + d, py + s * d), color=color, width=1.6)
    elif kind == "~":
        page.insert_text((px - 2.4 * PT, py + 2.2 * PT), "~", fontsize=22, fontname="hebo", color=color)


LINE_GAP_MM = 9   # omr.typ's line-gap


def _draw_zero(doc: pymupdf.Document, layout: Layout, item: g.Item) -> None:
    """0 points: a written answer area of one line struck through, of several lines (answer pages
    too) crossed out like a sketch; multiple choice: only "0 points" written in the margin, left
    of the score."""
    for b in layout.boxes:
        if (b.question, b.part) != (item.question, item.part):
            continue
        page = doc[b.page - 1]
        if b.kind == "answer-area":
            if b.label == "sketch" or round(b.h / LINE_GAP_MM) > 1:   # a sketch, or several lines: crossed out
                for y0, y1 in ((b.y, b.y + b.h), (b.y + b.h, b.y)):
                    page.draw_line((b.x * PT, y0 * PT), ((b.x + b.w) * PT, y1 * PT), color=RED, width=1.4)
            else:   # one line: struck through
                y = (b.y + b.h / 2) * PT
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


def score_line(score: g.SheetScore, grade_letter: str = "", percent: bool = True) -> str:
    """The total of an annotated PDF: "Score: 72.5%  Grade: B  (14.5 / 20 points)", without the
    percent "Score: 14.5 / 20 points  Grade: B"; the grade only if given."""
    grade = f"  Grade: {grade_letter}" if grade_letter else ""
    points = f"{_fmt(score.raw)} / {_fmt(score.total_weight)} points"
    return f"Score: {score.percent:.1f}%{grade}  ({points})" if percent else f"Score: {points}{grade}"


def annotated_pdf(store: Store, layout: Layout, copy: int, out: Path, items: list[g.Item] | None = None,
                  grade_letter: str = "", percent: bool = True) -> None:
    """The scanned pages with the handwriting and the marks, the points of each item, the total (with the
    percent if `percent`, and the letter grade, if given) and the comments."""
    items = items if items is not None else g.items(store)
    score = g.sheet_score(store, copy, items)
    total = score_line(score, grade_letter, percent)
    images = store.page_images()
    doc = pymupdf.open()
    for n in range(1, layout.n_pages + 1):
        page = doc.new_page(width=layout.width * PT, height=layout.height * PT)
        if (copy, n) in images:
            ok, jpg = cv2.imencode(".jpg", read_png(images[(copy, n)]), [cv2.IMWRITE_JPEG_QUALITY, 80])
            page.insert_image(page.rect, stream=jpg.tobytes())
        else:
            page.insert_text((25 * PT, 40 * PT), f"Page {n} was not scanned.", fontsize=14, color=RED)

    # handwriting, under the marks
    for h in g.handwriting_of(store, copy):
        if (h["question"], h["part"]) not in {(i.question, i.part) for i in items}:
            continue
        doc[h["page"] - 1].insert_image(pymupdf.Rect(h["x"] * PT, h["y"] * PT, (h["x"] + h["w"]) * PT,
                                                     (h["y"] + h["h"]) * PT), stream=h["png"])

    # marks
    for item in items:
        manual = g.manual_score(store, copy, item) is not None   # its marks in blue (not counted), no 0 points
        for m in g.marks_of(store, copy, item):
            if m["kind"] == g.ZERO:   # over the whole answer, not where the mark is
                if not manual:
                    _draw_zero(doc, layout, item)
            else:
                _draw_mark(doc[m["page"] - 1], m["kind"], m["x"], m["y"], BLUE if manual else RED)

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

    # total on page 1, between the two top markers (printable; page 1 has no running header),
    # smaller if it doesn't fit there
    marks = layout.markers(1)
    left, right = marks[0].x + marks[0].w + 3, marks[1].x - 3
    size = min(10.0, 10 * (right - left) * PT / pymupdf.get_text_length(total, fontname="hebo", fontsize=10))
    doc[0].insert_text((left * PT, (marks[0].y + marks[0].h / 2) * PT + size * 0.35), total,
                       fontsize=size, fontname="hebo", color=RED)

    # comments: inline as annotations, numbered as [n] + feedback sheet (one sequence in the copy,
    # in the order they appear on the pages)
    numbered: list[tuple[int, g.Item, str]] = []
    by_item = {(i.question, i.part): i for i in items}
    number = g.comment_numbers(store, copy)
    for c in g.comments_of(store, copy):
        page = doc[c["page"] - 1]
        if c["mode"] == "numbered":
            numbered.append((number[c["id"]], by_item.get((c["question"], c["part"])), c["text"]))
            page.insert_text((c["x"] * PT, c["y"] * PT), f"[{number[c['id']]}]", fontsize=10, fontname="hebo", color=RED)
        else:
            annot = page.add_freetext_annot(_note_rect(layout, c["x"], c["y"], c["text"]), c["text"], fontsize=8,
                                            fontname="helv", text_color=RED, fill_color=NOTE_FILL, border_width=0.5)
            annot.set_flags(pymupdf.PDF_ANNOT_IS_PRINT)
            annot.update()

    if numbered:
        _feedback_sheet(doc, layout, store, copy, numbered, total)
    doc.save(out, garbage=3, deflate=True)


def _feedback_sheet(doc, layout: Layout, store: Store, copy: int, numbered: list[tuple[int, g.Item, str]],
                    total: str) -> None:
    sh = g.sheet(store, copy)
    st = g.student(store, sh["identifier"]) if sh else None
    page = doc.new_page(width=layout.width * PT, height=layout.height * PT)
    y = 25.0
    title = f"Feedback  {st['first_name']} {st['last_name']}" if st else f"Feedback  copy {copy}"
    page.insert_text((22 * PT, y * PT), title, fontsize=15, fontname="hebo")
    y += 6
    page.insert_text((22 * PT, y * PT), total, fontsize=10, fontname="helv")
    y += 10
    # the comments in their order on the pages, as numbered there: easy to find
    for n, _, text in numbered:
        line = f"[{n}]  {text}"
        height = 5.0 * max(1, math.ceil(len(line) / 95)) + 1
        if y + height > layout.height - 20:
            page = doc.new_page(width=layout.width * PT, height=layout.height * PT)
            y = 25.0
        rect = pymupdf.Rect(22 * PT, (y - 4) * PT, (layout.width - 22) * PT, (y - 4 + height + 2) * PT)
        page.insert_textbox(rect, line, fontsize=10, fontname="helv", color=RED)
        y += height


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
               scores: bool = True, options: dict | None = None) -> ExportSummary:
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
    for copy in store.copies() if pdfs else []:
        sh = g.sheet(store, copy)
        st = g.student(store, sh["identifier"]) if sh else None
        name = f"{_safe(st['last_name'])}_{_safe(st['first_name'])}_c{copy:03d}" if st else f"copy{copy:03d}"
        path = out_dir / CORRECTION_PDF / f"{name}.pdf"
        annotated_pdf(store, layout, copy, path, items, (letters or {}).get(copy, "") if grade_in_pdfs else "",
                      percent_in_pdfs)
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
            "SELECT * FROM grade_overrides", "SELECT * FROM manual_scores")
# the Export tab's choices (gui.toml), in the fingerprint's options with the grading (grades.SPEC_KEYS)
EXPORT_KEYS = ("export_format", "export_grade_sheet", "export_plots", "export_percent_pdfs", "export_grade_pdfs")


def results_hash(store: Store, options: dict | None = None) -> str:
    """Fingerprint of what the export is made from (rows in any order), the scan used for each page,
    and `options`, made outside the store (the grading and the export choices)."""
    h = hashlib.sha256()
    for sql in EXPORTED:
        for row in sorted(repr(tuple(r)) for r in store.db.execute(sql)):
            h.update(row.encode())
        h.update(b"\0")
    h.update(repr(sorted((k, str(v)) for k, v in store.page_images().items())).encode())
    h.update(repr(sorted((k, str(v)) for k, v in (options or {}).items())).encode())
    return h.hexdigest()


def export_state(store: Store, options: dict | None = None) -> str:
    """"none" (never exported), "current" or "changed" since the last export (`options` as given to it)."""
    row = store.db.execute("SELECT value FROM meta WHERE key = 'export_hash'").fetchone()
    return "none" if not row else "current" if row[0] == results_hash(store, options) else "changed"
