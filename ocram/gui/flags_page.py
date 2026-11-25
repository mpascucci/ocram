"""Flags page (/flags): the problems of pages (unrecognised, duplicate) and of bubbles, and the dialog that
files an unrecognised page."""

from pathlib import Path

from nicegui import ui

from .. import stats
from ..store import WARNINGS
from . import theme
from .common import open_once, open_path
from ..examfolder import exam_folder_of
from .app import blocked_card, CTX, db, header, need_work
from .page_helpers import assign_dialog, read_note, read_now, thumbnail
from .scanread import read_unfinished


# name and one-line explanation of each kind of flag (ocram/store.py, recompute_page_flags)
FLAG_INFO = {
    "unrecognised": ("Unrecognised page", "a scanned page that couldn't be matched to a copy and page"),
    "duplicate": ("Duplicate page", "a page of a copy scanned more than once: keep one scan"),
    "missing-page": ("Missing page", "a page of a copy with no scan: find it and scan it"),
    "scan-problem": ("Scan problem", "the page could only be straightened approximately: answers may be cut off; "
                                     "scan it again, then keep the better scan in the duplicate flag"),
}


@ui.page("/flags")
def flags_page() -> None:
    theme.apply("correct")
    header("Flags")
    if not need_work():
        return
    # an unfinished Read (interrupted, or files added since): the pages not read would all show as missing
    why = read_unfinished(db(), exam_folder_of(CTX.work))
    if why:
        blocked_card("flag", "Flags aren't shown yet", f"{why}: finish the Read first (Scan and read).",
                     "Go to Scan and read", "/scan")
        return
    ui.label("This page displays possible problems with the scanned pages. A flag to resolve stays open until its cause is gone or you resolve "
             "it; resolved flags stay listed, and can be changed. Warnings go away only with a new scan "
             "of the page.").classes("text-grey-7")
    stats.record(db(), "shown")
    n_pages = CTX.layout.n_pages

    toggled: set = set()   # the flags whose card the user folded or unfolded (kind, copy, page, page id), kept while the page is open

    def update_flags() -> None:
        """The page flags checked again from the pages as they are now."""
        db().recompute_page_flags(n_pages)
        flag_list.refresh()
        ui.notify("Flags updated")
    ui.button("Update flags", icon="refresh", on_click=update_flags).props("outline").mark("update-flags") \
        .tooltip("Check the flags again from the scanned pages as they are now")

    def changed(message: str, dialog) -> None:
        """After a change in a dialog: flags recomputed, the message shown (before closing: the
        closed dialog is deleted, and the notification needs its context), the list redrawn."""
        db().recompute_page_flags(n_pages)
        ui.notify(message, type="positive", multi_line=True)
        dialog.close()
        flag_list.refresh()

    def flag_image(flag) -> Path | None:
        """The scanned page a flag is about: its own page, else the scan used for its copy and
        page (a duplicate: the one suggested or kept); None if there is none (a missing page)."""
        store = db()
        if flag["page_id"]:
            row = store.db.execute("SELECT image FROM pages WHERE id = ?", (flag["page_id"],)).fetchone()
            path = CTX.work / row["image"] if row and row["image"] else None
        else:
            path = store.page_images().get((flag["copy"], flag["page"]))
        return path if path and path.exists() else None

    def open_scan(flag) -> None:
        """The page opened in the system's viewer."""
        path = flag_image(flag)
        if path is None:
            ui.notify("No image of this page")
            return
        open_path(path)

    def resolve_duplicate(flag) -> None:
        """Which scan of the page to keep: the one kept, or else the one suggested, selected;
        each opened in the system's viewer."""
        store = db()
        scans = store.db.execute(
            """SELECT p.*, f.path FROM pages p JOIN scan_files f ON f.id = p.file_id WHERE p.copy = ? AND p.page = ?
               AND (p.ignored_by IS NULL OR p.ignored_by = 'user') ORDER BY f.path, p.idx""",
            (flag["copy"], flag["page"])).fetchall()
        kept = [r["id"] for r in scans if r["status"] != "ignored"]
        suggested = store.best_scan(flag["copy"], flag["page"])
        chosen = {"id": kept[0] if len(kept) == 1 else suggested or scans[0]["id"]}

        def choose(r) -> None:
            chosen["id"] = r["id"]
            scan_rows.refresh()

        with ui.dialog() as dialog, ui.card().classes("min-w-[36rem]"):
            ui.label(f"Copy {flag['copy']} page {flag['page']} was scanned {len(scans)} times: keep one scan, "
                     "the others are left out.").classes("font-bold")
            ui.label("The suggested scan is selected (no scan problem, best aligned): open the scans to compare, "
                     "then confirm.").classes("text-sm text-grey-8")

            @ui.refreshable
            def scan_rows() -> None:
                for r in scans:
                    with ui.row().classes("items-center gap-3 w-full no-wrap"):
                        on = r["id"] == chosen["id"]
                        ui.button(icon="radio_button_checked" if on else "radio_button_unchecked",
                                  on_click=lambda r=r: choose(r)).props(
                            f"flat round dense color={'primary' if on else 'grey'}")
                        ui.label(f"{Path(r['path']).name} page {r['idx'] + 1}"
                                 + (f" ({r['scan_problem']})" if r["scan_problem"] else "")
                                 + (" (suggested)" if r["id"] == suggested else "")).classes("grow")
                        ui.button("Open", icon="file_open",
                                  on_click=lambda r=r: open_path(CTX.work / r["image"])).props("flat dense")

            scan_rows()
            with ui.row().classes("w-full justify-end gap-2"):
                ui.button("Cancel", on_click=dialog.close).props("flat")
                ui.button("Confirm", icon="check", on_click=lambda: keep(
                    next(r for r in scans if r["id"] == chosen["id"]), dialog)).props("color=primary")
        open_once(dialog)

    def keep(r, dialog) -> None:
        # as_suggested: the scan the tool suggested kept (resolved without change)
        stats.record(db(), "flag", flag_kind="duplicate", action="kept",
                     as_suggested=r["id"] == db().best_scan(r["copy"], r["page"]))
        db().keep_page(r["id"])
        db().recompute_page_flags(n_pages)
        read_now(r["copy"])
        changed(f"Copy {r['copy']} page {r['page']}: kept {Path(r['path']).name} page {r['idx'] + 1}. "
                + read_note(r["copy"], r["page"]), dialog)

    def resolve(flag) -> None:
        if flag["kind"] == "unrecognised":
            assign_dialog(flag["page_id"], flag_list.refresh)
        else:
            resolve_duplicate(flag)

    def flag_card(f) -> None:
        """A flag: a red cross while open, an orange sign for a warning, a green tick once resolved."""
        name, explanation = FLAG_INFO.get(f["kind"], (f["kind"], ""))
        warning = f["kind"] in WARNINGS
        key = (f["kind"], f["copy"], f["page"], f["page_id"])
        # a collapsed card: the badge, the title and the buttons only; resolved flags start collapsed
        folded = bool(f["resolved"]) != (key in toggled)

        def fold() -> None:
            toggled.symmetric_difference_update({key})
            flag_list.refresh()
        with ui.card().classes("w-full max-w-5xl"):
            with ui.row().classes("items-center w-full no-wrap gap-3"):
                ui.button(icon="chevron_right" if folded else "expand_more", on_click=fold) \
                    .props("flat dense round size=sm").tooltip("Show the details" if folded else "Hide the details")
                # the page at a glance (blank, upside down...); a click opens it in the system's viewer
                image = None if folded else flag_image(f)
                if image:
                    ui.image(thumbnail(image)).classes("w-[70px] shrink-0 border cursor-pointer") \
                        .on("click", lambda: open_scan(f)).tooltip("Open the page")
                elif not folded:
                    ui.label("not scanned").classes("w-[70px] h-[99px] shrink-0 border bg-grey-3 text-xs "
                                                    "text-grey-7 flex items-center justify-center")
                if f["resolved"]:
                    ui.icon("check_circle", color="positive", size="sm")
                elif warning:
                    ui.icon("error", color="orange", size="sm")
                else:
                    ui.icon("cancel", color="negative", size="sm")
                with ui.column().classes("grow gap-0"):
                    ui.label(f"{name}: {explanation}").classes("font-bold" if not f["resolved"] else "")
                    if not folded:
                        ui.label(f["message"]).classes("text-sm text-grey-8")
                if f["page_id"] and f["kind"] in ("unrecognised", "scan-problem"):
                    ui.button("Open", icon="file_open", on_click=lambda: open_scan(f)).props("flat dense")
                if not warning:
                    ui.button("Resolve", icon="build", on_click=lambda: resolve(f)).props("flat dense")

    @ui.refreshable
    def flag_list() -> None:
        flags = db().flags()
        to_resolve = [f for f in flags if f["kind"] not in WARNINGS and not f["resolved"]]
        warnings = [f for f in flags if f["kind"] in WARNINGS and not f["resolved"]]
        resolved = [f for f in flags if f["resolved"]]   # below the other two sections

        def section(title: str, color: str, items: list) -> None:
            """A section as in Identification: a coloured dot and the title with its count; none without items."""
            if not items:
                return
            with ui.row().classes("items-center gap-3 mt-3"):
                ui.icon("circle", color=color, size="xs")
                ui.label(f"{title} ({len(items)})").classes("text-lg font-bold")
            if title == "Warnings":
                ui.label("To clear one, scan the page again and put the new file in the scans folder, next to the "
                         "others (don't remove the old scan files), then run Read in Scan and read; the two scans "
                         "raise a duplicate flag: keep the better one there.").classes("text-sm text-grey-7")
            for f in items:
                flag_card(f)
        if not to_resolve and not warnings:
            ui.label("No open flags.").classes("text-positive mt-3")
        section("To resolve", "negative", to_resolve)
        section("Warnings", "orange", warnings)
        section("Resolved", "positive", resolved)

    flag_list()
