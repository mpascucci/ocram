"""Export page (/export): the exam's grading scale, the files to export, and the grading statistics card."""

from pathlib import Path

from nicegui import run, ui

from .. import grading as g, stats, snapshot
from ..roster import DEFAULT_LABEL
from ..examfolder import CORRECTION_PDF, EXPORT, exam_folder_of
from ..export import FORMATS, export_all
from ..store import Store
from . import settings, theme
from .common import open_once, open_path
from .app import blocked_card, CTX, db, header, need_work
from .grading_scale import exam_grading, export_options, final_letters, grading_config, PENDING
from .page_helpers import remember


@ui.page("/export")
def export_page() -> None:
    theme.apply("correct")
    header("Export")
    ui.query(".nicegui-content").classes("max-w-4xl mx-auto")   # this page's content: centred, at most so wide
    if not need_work():
        return
    store = db()
    why = g.ident_blocked(store)
    if why:   # a link or bookmark to /export while the tab is greyed
        blocked_card("badge", "The export isn't open yet", f"{why}: it opens once that is done.",
                     "Go to Identification", "/ident")
        return
    stats.record(store, "shown")
    out = exam_folder_of(CTX.work) / EXPORT   # with the exam copies PDF

    why = g.export_blocked(store)

    async def do_export(scores: bool, pdfs: bool) -> None:
        """The summary table (`scores`), the annotated PDFs (`pdfs`) or both; one not exported is left as it was."""
        n = ui.notification("Exporting...", spinner=True, timeout=None)
        folder = exam_folder_of(CTX.work)
        stats.record(db(), "export", scores=scores, pdfs=pdfs)
        s = CTX.settings
        items = g.items(db())
        letters = final_letters(db(), exam_grading()[0], {c: g.sheet_score(db(), c, items) for c in db().graded_copies()})

        book = s["export_format"] != "csv"   # the letter grades and the plots in sheets: workbooks only
        options = export_options(folder)

        def work():
            summary = export_all(Store(CTX.work), out, CTX.layout,
                                 grading_config(folder).get("id_label") or DEFAULT_LABEL, letters=letters,
                                 grade_in_scores=book and s["export_grade_sheet"], pdfs=pdfs,
                                 grade_in_pdfs=s["export_grade_pdfs"], fmt="." + s["export_format"],
                                 plots=book and s["export_plots"], percent_in_pdfs=s["export_percent_pdfs"],
                                 scores=scores, options=options,
                                 line=(settings.ERROR_LINES[s["error_line_style"]], s["error_line_width"]),
                                 comment_pt=settings.COMMENT_FONTS[s["comment_font"]])
            # the results also go into the snapshot, next to the exam as printed (never changed)
            snap = snapshot.add_results(folder, CTX.work, summary.scores, summary.pdfs if pdfs else None,
                                        exam=grading_config(folder))
            if PENDING.get("folder") == folder:
                PENDING.clear()   # now in the snapshot
            return summary, snap
        try:
            summary, snap = await run.io_bound(work)
        except (ValueError, OSError) as e:   # a PDF open in another program, no layout file...
            ui.notify(f"Export failed: {e}", type="negative", multi_line=True, timeout=0, close_button=True)
            return
        finally:
            n.dismiss()
        if scores and not pdfs and book and s["export_open"]:   # the summary table's own Export only
            open_path(summary.scores)   # in the spreadsheet program
        with ui.dialog() as dialog, ui.card().classes("max-w-3xl"):
            ui.label(f"Exported to {out}").classes("font-bold")
            done = ([summary.scores.name] if scores else []) + \
                ([f"{len(summary.pdfs)} annotated PDFs (folder {CORRECTION_PDF})"] if pdfs else [])
            ui.label(" and ".join(done))
            ui.label(f"Results added to {snap.name} (archive it with the scans)").classes("text-sm")
            if summary.warnings:
                ui.label(f"Warnings ({len(summary.warnings)}):").classes("text-orange-9 mt-2")
                with ui.scroll_area().classes("h-64 w-full"):
                    for w in summary.warnings:
                        ui.label(w).classes("text-sm")
            with ui.row().classes("w-full"):
                if scores and pdfs:   # a card's own export: its card has the open button
                    ui.button("Open export folder", icon="folder_open", on_click=lambda: open_path(out)).props("flat")
                ui.space()
                ui.button("Close", on_click=dialog.close)
        open_once(dialog)

    def option(key: str, value) -> None:
        """An export choice, remembered in the user settings."""
        CTX.settings[key] = value
        settings.save(CTX.settings)
        if key == "export_format":
            book_options.set_visibility(value != "csv")

    def check(label: str, key: str, tip: str = "") -> ui.checkbox:
        box = ui.checkbox(label, value=CTX.settings[key], on_change=lambda e: option(key, e.value))
        return box.tooltip(tip) if tip else box

    def open_scores() -> None:
        """The summary table last exported (of any format), in the spreadsheet program."""
        found = [f for ext in FORMATS for f in out.glob(f"*scores{ext}")]
        if found:
            open_path(max(found, key=lambda f: f.stat().st_mtime))
        else:
            ui.notify("No summary table exported yet")

    def open_pdfs() -> None:
        folder = out / CORRECTION_PDF
        open_path(folder) if folder.is_dir() else ui.notify("No annotated PDFs exported yet")

    def export_button(scores: bool, pdfs: bool) -> None:
        """A card's buttons, at its bottom right: open what was exported (the file, the PDFs' folder, the
        export folder), Export, greyed with the reason while the export waits."""
        with ui.row().classes("w-full items-center"):
            ui.space()
            if scores and pdfs:
                ui.button("Open folder", icon="folder_open",
                          on_click=lambda: open_path(out) if out.exists() else ui.notify("Nothing exported yet")
                          ).props("outline")
            elif scores:
                ui.button("Open file", icon="open_in_new", on_click=open_scores).props("outline")
            else:
                ui.button("Open folder", icon="folder_open", on_click=open_pdfs).props("outline")
            button = ui.button("Export all" if scores and pdfs else "Export", icon="download",
                               on_click=lambda: do_export(scores, pdfs)) \
                .mark("export-all" if scores and pdfs else "export-scores" if scores else "export-pdfs")
            if why:
                button.disable()
                button.tooltip(why)

    # the summary table, for the gradebook
    with ui.card().classes("w-full"):
        ui.label("Summary table").classes("font-bold") \
            .tooltip("One row per student: the points of each question, the total, the percent")
        with ui.row().classes("items-center gap-2"):
            ui.label("Format").classes("text-sm")
            ui.toggle(settings.EXPORT_FORMATS, value=CTX.settings["export_format"],
                      on_change=lambda e: option("export_format", e.value)).props("dense no-caps") \
                .tooltip("OpenOffice: an OpenDocument spreadsheet (.ods), also for LibreOffice")
        with ui.column().classes("gap-0") as book_options:   # a workbook's sheets: not with CSV
            check("Letter grades in a separate sheet", "export_grade_sheet")
            check("Charts sheet", "export_plots", "The statistics of the scores, the chart of their distribution and "
                  "the average score of each question")
            check("Open the file when done", "export_open", "In the spreadsheet program")
        book_options.set_visibility(CTX.settings["export_format"] != "csv")
        export_button(True, False)

    # the annotated PDFs, one per student
    with ui.card().classes("w-full mt-4"):
        ui.label("Annotated PDFs for students").classes("font-bold") \
            .tooltip("One PDF per student: the scanned pages with the marks, the points and the comments")
        with ui.column().classes("gap-0"):
            check("Add percent score", "export_percent_pdfs", "The total as a percent beside the points")
            check("Add letter grades", "export_grade_pdfs")
        export_button(False, True)

    # both at once, with the choices above
    with ui.card().classes("w-full mt-4"):
        ui.label("All documents").classes("font-bold")
        ui.label(f"Documents are exported in {out}").classes("text-sm text-grey-7")
        export_button(True, True)

    if stats.is_on(CTX.work) or stats.events(store):
        statistics_card(store, out, why)
    if why:
        with ui.row().classes("items-center gap-2"):
            ui.icon("cancel", color="negative")
            ui.label(f"{why}: the export opens once that is done.").classes("text-sm")


def statistics_card(store: Store, out: Path, why: str) -> None:
    """Export: the grading statistics (stats.summary), aggregates only, after the final grades; then
    the detailed record deleted, from the store and from the snapshot's copy of it."""
    folder = exam_folder_of(CTX.work)
    n_events = len(stats.events(store))

    def export_dialog() -> None:
        exam = grading_config(folder)
        with card, theme.dialog("Export grading statistics", "lg") as dialog:
            ui.label("Counts, times and their distributions: no names, identifiers, copy numbers, answers or "
                     "student text. Use neutral codes for the course and the grader.").classes("text-sm")
            with ui.grid(columns=2).classes("w-full gap-x-4 gap-y-1"):
                fields = {
                    "course_code": ui.input("Course code", placeholder="Course A"),
                    "grader_code": ui.input("Grader code", value=CTX.settings["stats_grader"], placeholder="Grader 1"),
                    "term": ui.input("Term"),
                    "exam_type": ui.input("Exam type"),
                    "hardware": ui.input("Computer", value=CTX.settings["stats_hardware"],
                                         placeholder="laptop, 16 GB RAM, no GPU"),
                    "scan_resolution": ui.input("Scan resolution (dpi)", placeholder="300"),
                    "scanning_minutes": ui.number("Scanning time (minutes, optional)", min=0, format="%.0f"),
                }
            for f in fields.values():
                f.props("dense").classes("w-full")
            names = {s["copy"]: f"{s['last_name'] or ''} {s['first_name'] or ''}".strip() or f"copy {s['copy']}"
                     for s in store.db.execute("""SELECT sh.copy, st.first_name, st.last_name FROM sheets sh
                                                   LEFT JOIN students st ON st.identifier = sh.identifier
                                                   ORDER BY st.last_name, st.first_name""")}
            leave_out = ui.select(names, multiple=True, label="Students who asked to be left out (not saved)")                 .props("dense use-chips").classes("w-full").mark("leave-out")
            with ui.row().classes("w-full"):
                ui.space()
                ui.button("Cancel", on_click=dialog.close).props("flat")
                ui.button("Export", icon="download", on_click=lambda: export(
                    {k: f.value for k, f in fields.items()}, set(leave_out.value or []), dialog))                     .props("color=primary").mark("statistics-export")
        open_once(dialog)

    def export(context: dict, exclude: set[int], dialog) -> None:
        context = {k: ("" if v is None else f"{v:g}" if isinstance(v, float) else str(v).strip())
                   for k, v in context.items()}
        remember("stats_grader", context["grader_code"])
        remember("stats_hardware", context["hardware"])
        rows = stats.summary(db(), CTX.layout, context, exclude)
        path = stats.write_csv(rows, out / stats.file_name(context))
        dialog.close()
        with card, theme.dialog("Grading statistics exported", "md") as done:
            ui.label(f"{path}").classes("text-sm break-all")
            ui.label("Check the file, then delete the detailed record: only the exported figures remain. "
                     "Marks, scores and comments are not touched.").classes("text-sm")
            with ui.row().classes("w-full"):
                ui.button("Open file", icon="open_in_new", on_click=lambda: open_path(path)).props("flat")
                ui.space()
                ui.button("Later", on_click=done.close).props("flat")
                ui.button("Delete detailed statistics", icon="delete",
                          on_click=lambda: (done.close(), confirm_delete())).props("color=negative")                     .mark("statistics-delete-now")
        open_once(done)

    def confirm_delete() -> None:
        with card, theme.dialog("Delete the detailed statistics?", "md",
                                ("Delete", "delete", delete, "negative")) as dialog:
            ui.label("Every recorded action and time of this exam is deleted, here and in the exam's snapshot, "
                     "and recording is turned off. This cannot be undone; export the statistics first. Marks, "
                     "scores and comments are not touched.").classes("text-sm")
        open_once(dialog)

    def delete() -> None:
        stats.set_on(folder, False)   # the record ends here: nothing more is recorded for this exam
        n = stats.delete_events(db())
        snapshot.clear_events(folder)
        ui.notify(f"Detailed statistics deleted ({n} records); recording is off for this exam", type="positive")
        ui.navigate.to("/export")

    # the dialogs belong to the card: one opens as another closes (and is deleted)
    with ui.card().classes("w-full mt-4") as card:
        ui.label("Grading statistics").classes("font-bold")
        ui.label("How reading, identification and the model's help went, and the time the correction took: "
                 "aggregates only, one file. Export after the final grades, then delete the detailed record "
                 f"({n_events} recorded actions).").classes("text-sm text-grey-7")
        with ui.row().classes("w-full items-center"):
            ui.space()
            ui.button("Delete detailed statistics", icon="delete", on_click=confirm_delete)                 .props("outline color=negative").mark("statistics-delete")
            button = ui.button("Export", icon="query_stats", on_click=export_dialog).mark("statistics")
            if why:
                button.disable()
                button.tooltip(why)
