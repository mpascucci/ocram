"""The scores file: CSV, Excel or OpenDocument, with the grade sheet and plots."""

import csv
import statistics
from dataclasses import dataclass
from pathlib import Path

from .. import grading as g
from ..roster import DEFAULT_LABEL
from ..store import Store
from .common import _fmt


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
    graded = set(store.graded_copies())
    warnings += [f"copy {c}: unassigned, left out" for c in store.copies()
                 if c not in graded and c not in store.absent_copies()]
    rows = []
    taken = set()
    percents = {}
    per_item: dict[str, list[float]] = {i.key: [] for i in items}   # each answer's points, % of its weight
    added = store.added_copies()
    for copy in store.graded_copies():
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
        shown = "added copy" if status == "confirmed" and copy in added else status   # an empty copy, no paper
        rows.append([copy, shown, st["first_name"] if st else "", st["last_name"] if st else "",
                     g.shown_identifier(st["identifier"]) if st else ""] + [_fmt(score.items[i.key]) for i in items]
                    + [_fmt(score.raw), _fmt(score.total_weight), f"{score.percent:.2f}"]
                    + ([letters.get(copy, "")] if column else []) + [score.to_grade])
    # the absent students' sheets: 0 on every question, 0%, nothing to grade; not in the statistics
    for copy in store.absent_copies():
        sh = g.sheet(store, copy)
        st = g.student(store, sh["identifier"]) if sh else None
        taken.add(sh["identifier"] if sh else None)
        score = g.absent_score(store, copy, items)
        rows.append([copy, "absent", st["first_name"] if st else "", st["last_name"] if st else "",
                     g.shown_identifier(st["identifier"]) if st else ""] + [_fmt(0.0) for _ in items]
                    + [_fmt(score.raw), _fmt(score.total_weight), f"{score.percent:.2f}"]
                    + ([letters.get(copy, "")] if column else []) + [0])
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
