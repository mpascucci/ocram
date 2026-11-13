"""Export page (/export): the exam's grading scale, the files to export, and the grading statistics card."""

import tempfile
from pathlib import Path

from nicegui import run, ui

from .. import grading as g, stats, snapshot
from ..roster import DEFAULT_LABEL
from ..examfolder import CORRECTION_PDF, EXPORT, exam_folder_of
from ..export import BOOKMARKS_PDF, FORMATS, bookmarks_pdf, export_all, export_html, html_export_state, index_page, needs_new_key, password_of, preview_html, read_report
from ..export.htmlexport import ACCESS_DIR, HTML_DIR, MAX_BYTES, PASSWORDS
from ..store import Store
from . import settings, theme
from .common import open_once, open_path, run_step, step_dialog
from .app import blocked_card, CTX, db, header, need_work
from .grading_scale import exam_grading, export_options, final_letters, grading_config, PENDING
from .page_helpers import remember


@ui.page("/export")
def export_page() -> None:
    theme.apply("correct")
    header("Export")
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

    html_ui: dict = {}   # the HTML card's warning and state line, once drawn

    def html_letters() -> dict:
        """The letter grades for the HTML pages: {} unless the card's switch is on."""
        if not CTX.settings["html_letters"]:
            return {}
        items = g.items(db())
        return final_letters(db(), exam_grading()[0], {c: g.sheet_score(db(), c, items) for c in db().graded_copies()})

    def html_refresh() -> None:
        """The HTML card's warning (ID names in a folder anyone can open) and whether the pages are current."""
        s = CTX.settings
        html_ui["warn"].set_visibility(s["html_names"] == "id" and not s["html_password"])
        state = html_export_state(db(), export_options(exam_folder_of(CTX.work)), s["html_names"], s["html_password"],
                                  bool(s["html_letters"]), s["html_percent"])
        html_ui["state"].set_text({"none": "Not exported yet", "current": "The pages are up to date",
                                   "changed": "The results or the choices changed since the last export"}[state])

    def html_start(new_key: bool = False) -> None:
        """Writes the pages in a step (progress dialog with Stop), then shows the report."""
        folder = exam_folder_of(CTX.work)
        s = CTX.settings
        letters, options = html_letters(), export_options(folder)
        result: dict = {}

        def work(log, progress) -> None:
            store = Store(CTX.work)
            try:
                result["summary"] = export_html(
                    store, out, CTX.layout, s["html_names"], s["html_password"], letters, s["html_percent"], options,
                    settings.COMMENT_FONTS[s["comment_font"]], new_key,
                    progress=lambda done, total, who: progress("Writing the pages", done, total),
                    line=(settings.ERROR_LINES[s["error_line_style"]], s["error_line_width"]))
                # the results (and with them the keys) also go into the snapshot
                result["snap"] = snapshot.add_results(folder, CTX.work, None, None, exam=grading_config(folder))
            finally:
                store.close()
            if PENDING.get("folder") == folder:
                PENDING.clear()   # now in the snapshot

        def after() -> None:
            html_refresh()
            html_report(result["summary"], result["snap"])
        run_step("HTML export", work, after)

    def bookmarks_start() -> None:
        """Writes the bookmarks PDF in a step (progress dialog with Stop), then opens it."""
        s = CTX.settings
        line = (settings.ERROR_LINES[s["error_line_style"]], s["error_line_width"])
        comment_pt = settings.COMMENT_FONTS[s["comment_font"]]
        result: dict = {}

        def work(log, progress) -> None:
            store = Store(CTX.work)
            try:
                result["n"] = bookmarks_pdf(store, CTX.layout, out / BOOKMARKS_PDF, line=line, comment_pt=comment_pt,
                                            progress=lambda done, total, text: progress(text, done, total))
            finally:
                store.close()

        def after() -> None:
            ui.notify(f"{result['n']} bookmarked answers exported in {out / BOOKMARKS_PDF}")
            open_path(out / BOOKMARKS_PDF)
        run_step("Bookmarks PDF", work, after)

    def html_export() -> None:
        """Export: a key lost since an earlier export asks first (the passwords given out would stop working)."""
        if not needs_new_key(db(), out, CTX.settings["html_names"], CTX.settings["html_password"]):
            html_start()
            return
        with card_html, theme.dialog("Make a new secret key?", "md",
                                     ("Make a new key", "vpn_key", lambda: html_start(True), "negative")) as dialog:
            ui.label("An earlier HTML export is in the export folder, but the secret key it was made with is no "
                     "longer in the results (rebuilt or restored without it). A new key gives every student a new "
                     "password" + (" and a new file name" if CTX.settings["html_names"] == "token" else "") +
                     ": the ones already given out stop working, and the old pages on a shared folder must be "
                     "removed by hand.").classes("text-sm")
        open_once(dialog)

    def html_index() -> bool:
        """The exported pages: a temporary index with a link to each (written outside the export folder), opened in
        the browser. False when nothing was exported yet."""
        summary = read_report(out)
        done = [r for r in summary.exported if (out / HTML_DIR / r.file).is_file()] if summary else []
        if not done:
            return False
        entries = []
        for r in done:
            st = g.student(db(), r.identifier)
            entries.append((f"{st['last_name']}, {st['first_name']}" if st else r.student or f"Copy {r.copy}", r.file))
        entries.sort(key=lambda e: e[0].casefold())
        page = Path(tempfile.mkdtemp(prefix="omr-index-")) / "index.html"
        page.write_text(index_page(entries, out / HTML_DIR, (out / ACCESS_DIR / PASSWORDS).is_file()), encoding="utf-8")
        open_path(page)
        ui.notify(f"The index of the {len(entries)} exported pages opened in the browser")
        return True

    async def html_preview() -> None:
        """Preview: the exported pages as an index with a link to each; before any export, the first student's page,
        not encrypted, in the browser: to look at the layout."""
        if html_index():
            return
        n = ui.notification("Making the preview...", spinner=True, timeout=None)
        s = CTX.settings
        letters = html_letters()
        try:
            made = await run.io_bound(lambda: preview_html(Store(CTX.work), CTX.layout, letters, s["html_percent"],
                                                           settings.COMMENT_FONTS[s["comment_font"]],
                                                           (settings.ERROR_LINES[s["error_line_style"]],
                                                            s["error_line_width"])))
        finally:
            n.dismiss()
        if made is None:
            ui.notify("No student to show: none has a confirmed identification", type="warning")
            return
        page, who = made
        path = Path(tempfile.mkdtemp(prefix="omr-preview-")) / "preview.html"
        path.write_text(page, encoding="utf-8")
        open_path(path)
        ui.notify(f"The page of {who}, not encrypted, opened in the browser")

    def password_copy(row) -> None:
        """The report's Copy: the password to the clipboard (derived on the spot, never shown)."""
        ui.clipboard.write(password_of(db(), row.copy) or "")
        ui.notify("Password copied", timeout=1500)

    def password_show(row, label, visible: bool) -> None:
        """The report's Show password: shown while the button is held down, derived on the spot, nothing is stored."""
        label.set_text((password_of(db(), row.copy) or "") if visible else "")

    def html_last_report() -> None:
        """The last export's report again, with the passwords on request: no new export."""
        summary = read_report(out)
        if summary is None:
            ui.notify("No HTML pages exported yet")
        else:
            html_report(summary, None)

    def html_report(summary, snap) -> None:
        """The report of an export (`snap`: the snapshot it went into; None when shown again later): what was
        made, who was left out and why, the passwords on request."""
        passwords = (out / ACCESS_DIR / PASSWORDS).is_file()   # that export had passwords
        with card_html, theme.dialog("HTML pages exported", "lg") as dialog:
            ui.label(f"{len(summary.exported)} pages exported.").classes("font-bold")
            ui.label("Share the pages."
                     + (f" Their passwords are stored in the {ACCESS_DIR} folder, on this computer."
                        if passwords else "")).classes("text-sm")
            if snap:
                ui.label(f"Results added to {snap.name} (archive it with the scans)").classes("text-sm")
            for r in summary.too_big:
                ui.label(f"{r.file} is {r.size / 1e6:.1f} MB, over the {MAX_BYTES // 1_000_000} MB some hosts accept"
                         ).classes("text-sm text-orange-9")
            if summary.skipped:
                ui.label(f"Left out ({len(summary.skipped)}):").classes("text-orange-9 mt-2")
                # as tall as its content, up to 20rem, then it scrolls (a Quasar scroll area has a fixed height)
                with ui.column().classes("w-full gap-0 max-h-80 overflow-y-auto"):
                    for r in summary.skipped:
                        ui.label(f"Copy {r.copy}" + (f", {r.student}" if r.student else "") + f": {r.reason}"
                                 ).classes("text-sm")
            if passwords and summary.exported:
                ui.label("Passwords").classes("font-bold mt-2")
                people = []   # (row, first name, last name): the names as the class list has them
                for r in summary.exported:
                    st = g.student(db(), r.identifier)
                    people.append((r, st["first_name"], st["last_name"]) if st else (r, r.student, ""))
                order = {"by": 2, "down": False}   # sorted by last name; a click on a header sorts by it, again reverses

                def sort_by(column: int) -> None:
                    order["down"] = not order["down"] if order["by"] == column else False
                    order["by"] = column
                    table.refresh()

                @ui.refreshable
                def table() -> None:
                    """Drawn as a table: sortable First name and Last name, tight rows with a thin line between them,
                    as tall as the content up to 24rem."""
                    with ui.row().classes("items-center gap-2 w-full no-wrap border-t border-b py-0"):
                        for column, label in ((1, "First name"), (2, "Last name")):
                            arrow = ("arrow_downward" if order["down"] else "arrow_upward") if order["by"] == column else ""
                            with ui.row().classes("items-center gap-0 no-wrap w-40 cursor-pointer") \
                                    .on("click", lambda _, column=column: sort_by(column)):
                                ui.label(label).classes("text-sm font-bold")
                                if arrow:
                                    ui.icon(arrow, size="xs")
                        ui.label("Password").classes("text-sm font-bold")
                    with ui.column().classes("w-full gap-0 max-h-96 overflow-y-auto"):
                        for r, first, last in sorted(people, key=lambda p: p[order["by"]].casefold(), reverse=order["down"]):
                            with ui.row().classes("items-center gap-2 w-full no-wrap border-b py-0"):
                                ui.label(first).classes("text-sm w-40")
                                ui.label(last).classes("text-sm w-40")
                                shown = ui.label().classes("text-sm font-mono w-20")
                                hold = ui.button("Show").props("flat dense size=sm").tooltip("Hold down to show the password")
                                hold.on("mousedown", lambda _, r=r, shown=shown: password_show(r, shown, True))
                                for release in ("mouseup", "mouseleave"):
                                    hold.on(release, lambda _, r=r, shown=shown: password_show(r, shown, False))
                                ui.button("Copy", on_click=lambda r=r: password_copy(r)).props("flat dense size=sm") \
                                    .tooltip("Copy the password to the clipboard")
                table()
            with ui.row().classes("w-full"):
                ui.button("Open pages folder", icon="folder_open", on_click=lambda: open_path(out / HTML_DIR)).props("flat")
                ui.button("Open access folder", icon="lock", on_click=lambda: open_path(out / ACCESS_DIR)).props("flat")
                ui.space()
                ui.button("Close", on_click=dialog.close)
        open_once(dialog)

    def option(key: str, value) -> None:
        """An export choice, remembered in the user settings."""
        CTX.settings[key] = value
        settings.save(CTX.settings)
        if key == "export_format":
            book_options.set_visibility(value != "csv")
        elif key.startswith("html_") and html_ui:
            html_refresh()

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

    # one tab per kind of output: the documents, the HTML pages, the grading statistics (when recorded)
    with_stats = bool(stats.is_on(CTX.work) or stats.events(store))
    with ui.tabs().props("dense no-caps align=left").classes("w-full") as tabs:
        documents_tab = ui.tab("Documents", icon="description")
        html_tab = ui.tab("HTML", icon="language")
        if with_stats:
            stats_tab = ui.tab("Statistics", icon="query_stats")
    with ui.tab_panels(tabs, value=documents_tab).classes("w-full bg-transparent"):
        with ui.tab_panel(documents_tab).classes("p-0 pt-4"):
            with ui.card().classes("w-full"):   # one card: the summary table, the PDFs, both at once
                # the summary table, for the gradebook
                ui.label("Summary table").classes("font-bold") \
                    .tooltip("One row per student: the points of each question, the total, the percent")
                with ui.row().classes("items-center gap-2"):
                    ui.label("Format").classes("text-sm")
                    ui.toggle(settings.EXPORT_FORMATS, value=CTX.settings["export_format"],
                              on_change=lambda e: option("export_format", e.value)).props("dense no-caps") \
                        .mark("export-format").tooltip("OpenOffice: an OpenDocument spreadsheet (.ods), also for LibreOffice")
                with ui.column().classes("gap-0") as book_options:   # a workbook's sheets: not with CSV
                    check("Letter grades in a separate sheet", "export_grade_sheet")
                    check("Charts sheet", "export_plots", "The statistics of the scores, the chart of their distribution and "
                          "the average score of each question")
                    check("Open the file when done", "export_open", "In the spreadsheet program")
                book_options.set_visibility(CTX.settings["export_format"] != "csv")
                export_button(True, False)

                # the annotated PDFs, one per student
                ui.separator()
                ui.label("Annotated PDFs for students").classes("font-bold") \
                    .tooltip("One PDF per student: the scanned pages with the marks, the points and the comments")
                with ui.column().classes("gap-0"):
                    check("Add percent score", "export_percent_pdfs", "The total as a percent beside the points") \
                        .mark("export-percent-pdfs")
                    check("Add letter grades", "export_grade_pdfs")
                export_button(False, True)

                # the answers bookmarked in Grading: for the corrector, not a result for the students
                # (not part of "All documents")
                ui.separator()
                ui.label("Bookmarked answers").classes("font-bold") \
                    .tooltip("The answers bookmarked in Grading, question by question, each under the student's name")
                n_marked = len(g.bookmarked(db()))
                ui.label(f"{n_marked} bookmarked answer{'s' if n_marked != 1 else ''}. Bookmark them with the "
                         "bookmark button in Grading; the PDF shows each answer as marked, under the student's name."
                         ).classes("text-sm text-grey-7")
                with ui.row().classes("w-full items-center"):
                    ui.space()
                    bookmarks_button = ui.button("Export", icon="download", on_click=lambda: bookmarks_start()) \
                        .mark("export-bookmarks")
                    if not n_marked:   # not blocked by unfinished grading: a working document, graded so far
                        bookmarks_button.disable()
                        bookmarks_button.tooltip("Nothing is bookmarked yet")

                # both at once, with the choices above
                ui.separator()
                ui.label("All documents").classes("font-bold")
                export_button(True, True)
        with ui.tab_panel(html_tab).classes("p-0 pt-4"):
            # the HTML pages, one per student: opened in a browser, with or without a password
            with ui.card().classes("w-full") as card_html:
                ui.label("HTML pages for students").classes("font-bold") \
                    .tooltip("One web page per student: the corrected exam question by question, opened from the file")
                with ui.row().classes("items-center gap-2"):
                    ui.label("File names").classes("text-sm")
                    ui.toggle(settings.HTML_NAMES, value=CTX.settings["html_names"],
                              on_change=lambda e: option("html_names", e.value)).props("dense no-caps").mark("html-names") \
                        .tooltip("Student ID: each student finds their file by their ID in a shared folder. "
                                 "Token: a random name that doesn't tell whose page it is")
                with ui.column().classes("gap-0"):
                    check("Protect each page with a password", "html_password",
                          "The page is encrypted: the student types a 6-character password to open it. "
                          "The passwords are in the access folder").mark("html-password")
                    check("Add percent score", "html_percent", "The total as a percent beside the points")
                    check("Add letter grades", "html_letters")
                with ui.row().classes("items-center gap-2 no-wrap") as warn:
                    ui.icon("warning", color="orange-9")
                    ui.label("Student ID names in a folder anyone can open: everyone sees who took the exam and can open "
                             "any page. Turn the password on, or use tokens.").classes("text-sm text-orange-9")
                state = ui.label().classes("text-sm text-grey-7")
                html_ui.update(warn=warn, state=state)
                html_refresh()
                with ui.row().classes("w-full items-center"):
                    ui.space()
                    ui.button("Preview", icon="visibility", on_click=html_preview).props("outline").mark("html-preview") \
                        .tooltip("An index with a link to each exported page, in your browser (before the first export: "
                                 "the first student's page, not encrypted)")
                    ui.button("Passwords", icon="key", on_click=html_last_report).props("outline").mark("html-report") \
                        .tooltip("The last export's report: the passwords, and the students left out")
                    ui.button("Open folder", icon="folder_open",
                              on_click=lambda: open_path(out / HTML_DIR) if (out / HTML_DIR).is_dir()
                              else ui.notify("No HTML pages exported yet")).props("outline")
                    html_button = ui.button("Export", icon="download", on_click=html_export).mark("export-html")
                    if why:
                        html_button.disable()
                        html_button.tooltip(why)
                # the progress of the HTML and the bookmarks steps, in one dialog with Stop
                step_dialog(([] if why else [html_button]) + ([bookmarks_button] if n_marked else []), show_button=False)
        if with_stats:
            with ui.tab_panel(stats_tab).classes("p-0 pt-4"):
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
            leave_out = ui.select(names, multiple=True, label="Students who asked to be left out (not saved)") \
                .props("dense use-chips").classes("w-full").mark("leave-out")
            with ui.row().classes("w-full"):
                ui.space()
                ui.button("Cancel", on_click=dialog.close).props("flat")
                ui.button("Export", icon="download", on_click=lambda: export(
                    {k: f.value for k, f in fields.items()}, set(leave_out.value or []), dialog)) \
                    .props("color=primary").mark("statistics-export")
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
                          on_click=lambda: (done.close(), confirm_delete())).props("color=negative") \
                    .mark("statistics-delete-now")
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
    with ui.card().classes("w-full") as card:
        ui.label("Grading statistics").classes("font-bold")
        ui.label("How reading, identification and the model's help went, and the time the correction took: "
                 "aggregates only, one file. Export after the final grades, then delete the detailed record "
                 f"({n_events} recorded actions).").classes("text-sm text-grey-7")
        figures = stats.summary(store, CTX.layout) if n_events else []
        if figures:   # what the export would hold now, to look at before exporting
            ui.label("The figures now (the export also adds the context typed in its dialog and leaves out "
                     "the students chosen there):").classes("text-sm text-grey-7")
            shown = [("section", "Section"), ("measure", "Measure"), ("question_type", "Question type"),
                     ("device", "Device"), ("n", "n"), ("value", "Value"), ("median", "Median"), ("q1", "Q1"),
                     ("q3", "Q3"), ("min", "Min"), ("max", "Max")]
            ui.table(columns=[{"name": k, "label": label, "field": k, "align": "left"} for k, label in shown],
                     rows=[{k: "" if r[k] is None else r[k] for k, _ in shown} | {"id": i} for i, r in enumerate(figures)],
                     row_key="id", pagination=0).props("dense flat bordered").classes("w-full") \
                .style("max-height: 24rem").mark("statistics-table")
        with ui.row().classes("w-full items-center"):
            ui.space()
            ui.button("Delete detailed statistics", icon="delete", on_click=confirm_delete) \
                .props("outline color=negative").mark("statistics-delete")
            button = ui.button("Export", icon="query_stats", on_click=export_dialog).mark("statistics")
            if why:
                button.disable()
                button.tooltip(why)
