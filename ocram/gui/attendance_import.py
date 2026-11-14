"""Aggregate: import the attendance or the grades of the students from a table (CSV or Excel) into a graded item,
and the report shown after every import. The matching is in `aggregate.import_values`."""

from pathlib import Path
from typing import Callable

from nicegui import ui

from .. import aggregate as agg
from ..roster import columns_of, guess_columns, read_table, sheet_names
from .common import PREVIEW_ROWS

LISTED = 12   # lines of a list in the report, then "... and N more"
WORDS = {"attendance": ("attend", "present", "particip"),   # what a header names, to guess the value column
         "grades": ("grade", "score", "mark", "point")}


def _guess_value(head: list[str], taken: set[int], what: str) -> int | None:
    """The column of the values: the first header naming attendance, or grades."""
    for i, name in enumerate(head):
        if i not in taken and any(w in name.lower() for w in WORDS[what]):
            return i
    return None


def import_dialog(source: Path, students: list[tuple], keys: list[str],
                  on_import: Callable[[agg.ValuesImport], None], what: str = "attendance") -> None:
    """Choose the sheet, the header row and the four columns on a preview, then Import: `on_import(result)` gets
    what `aggregate.import_values` found. `students` and `keys`: the people of the Scores table. `what`: the
    values read, "attendance" or "grades"."""
    fields = {"first_name": "First name", "last_name": "Last name", "identifier": "Id", "value": what.capitalize()}
    try:
        sheets = sheet_names(source)
        rows = read_table(source, sheets[0] if sheets else None)
    except Exception as e:   # not a spreadsheet, locked file...
        ui.notify(f"{source.name}: cannot be read ({e})", type="negative", multi_line=True)
        return
    header, guess = guess_columns(rows)
    state = {"rows": rows, "header": header}
    page = ui.context.client.layout   # at page level: opened from the file browser, whose dialog deletes itself
    with page, ui.dialog() as dialog, ui.card().classes("w-[64rem] max-w-full"):
        ui.label(f"Import {what}: {source.name}").classes("text-lg font-bold")
        ui.label(f"Choose the columns. A student gets the {what} only if the first name, the last name and the id "
                 "are all the same as in the Scores table; the others keep the default score.").classes("text-sm")
        with ui.row().classes("items-end gap-4"):
            if len(sheets) > 1:
                ui.select(sheets, value=sheets[0], label="Sheet", on_change=lambda e: load_sheet(e.value)) \
                    .classes("w-48")
            header_in = ui.number("Header row", value=header + 1, min=1, step=1, format="%d",
                                  on_change=lambda: set_header()).classes("w-28")
            selects = {f: ui.select({}, label=name, on_change=lambda: checks.refresh()).classes("w-44")
                       for f, name in fields.items()}

        @ui.refreshable
        def preview() -> None:
            rows, h = state["rows"], state["header"]
            head = rows[h] if h < len(rows) else []
            columns = [{"name": f"c{i}", "label": name or f"(column {i + 1})", "field": f"c{i}", "align": "left"}
                       for i, name in enumerate(head)]
            body = [{f"c{i}": v for i, v in enumerate(r)} for r in rows[h + 1:h + 1 + PREVIEW_ROWS]]
            ui.table(columns=columns, rows=body).props("dense flat bordered").classes("w-full")

        @ui.refreshable
        def checks() -> None:
            if columns() is None:
                ui.label("Choose four different columns.").classes("text-sm text-orange-9")

        area = ui.column().classes("w-full gap-1")
        with ui.row().classes("w-full"):
            ui.space()
            ui.button("Cancel", on_click=dialog.close).props("flat")
            ui.button("Import", icon="upload_file", on_click=lambda: run()).props("color=primary") \
                .mark("attendance-import-run")

    def columns() -> dict[str, int] | None:
        chosen = {f: sel.value for f, sel in selects.items()}
        return None if None in chosen.values() or len(set(chosen.values())) < len(fields) else chosen

    def fill_selects(found: dict[str, int]) -> None:
        rows, h = state["rows"], state["header"]
        head = rows[h] if h < len(rows) else []
        options = {i: name or f"(column {i + 1})" for i, name in enumerate(head)}
        found = dict(found)
        value = _guess_value(head, set(found.values()), what)
        if value is not None:
            found["value"] = value
        for f, sel in selects.items():
            sel.set_options(options, value=found.get(f))

    def set_header() -> None:
        h = int(header_in.value or 1) - 1
        state["header"] = max(0, min(h, len(state["rows"]) - 1))
        fill_selects(columns_of(state["rows"][state["header"]]) if state["rows"] else {})
        preview.refresh()
        checks.refresh()

    def load_sheet(name: str) -> None:
        state["rows"] = read_table(source, name)
        h, _ = guess_columns(state["rows"])
        header_in.set_value(h + 1)
        set_header()

    def run() -> None:
        chosen = columns()
        if chosen is None:
            ui.notify("Choose four different columns", type="warning")
            return
        result = agg.import_values(state["rows"], state["header"], chosen, students, keys)
        dialog.close()
        with page:   # the report it opens must outlive this dialog
            on_import(result)

    fill_selects(guess)
    with area:
        preview()
        checks()
    dialog.open()


def report_dialog(result: agg.ValuesImport, item: str, on_confirm: Callable[[], None],
                  on_cancel: Callable[[], None], what: str = "attendance") -> None:
    """Always shown after an import: the entries read and matched, the students that got no value, the errors.
    Confirm (`on_confirm`) accepts the import; Cancel (`on_cancel`) throws it away."""
    def lines(title: str, items: list[str], colour: str) -> None:
        if not items:
            return
        ui.label(f"{title} ({len(items)})").classes("font-bold mt-2")
        for text in items[:LISTED]:
            ui.label(text).classes(f"text-sm {colour}")
        if len(items) > LISTED:
            ui.label(f"... and {len(items) - LISTED} more").classes(f"text-sm {colour}")

    with ui.dialog() as dialog, ui.card().classes("w-[36rem] max-w-full"):
        ui.label(f"{what.capitalize()} read for {item}").classes("text-lg font-bold")
        ui.label(f"Entries read: {result.read}").classes("text-sm").mark("attendance-report-read")
        ui.label(f"Matched with a student of the Scores table: {len(result.values)}").classes("text-sm") \
            .mark("attendance-report-matched")
        ui.label(f"The students without {what} keep the default score.").classes("text-sm text-grey-7")
        lines(f"Students in Scores with no {what}", result.without_value, "text-orange-9")
        lines("Entries that match no student", result.not_matched, "text-orange-9")
        lines("Rows skipped", result.errors, "text-negative")
        with ui.row().classes("w-full justify-end"):
            ui.button("Cancel", on_click=lambda: (dialog.close(), on_cancel())).props("flat") \
                .mark("attendance-report-cancel")
            ui.button("Confirm", icon="check", on_click=lambda: (dialog.close(), on_confirm())) \
                .props("color=primary").mark("attendance-report-confirm")
    dialog.open()
