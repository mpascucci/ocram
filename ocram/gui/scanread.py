"""First tab of the correction section: Scan and read, in five cards.

1. How to scan on the copier (instructions only: scanning happens on the copier); folds,
   remembered in the user settings (scan_advice_open);
2. Exam: the working folder, then the exam as printed (its snapshot, ocram/snapshot.py);
3. Scans: the scans folder (files copied into it from elsewhere with Add scans);
4. Class list: the one the copies were printed with (the snapshot's), or another
   one imported here (class_list.csv; plan/6-identifier-roster.md);
5. Read: align and group the pages (part 2), then read bubbles, crop answers and
   identify the students (part 3), with the exam of the snapshot. Copies printed
   with a name (copies.csv) are identified from their copy number. Then the next
   step: Flags, else Identification, else Grading.

Registered by register(), called by app.setup().
"""

import shutil
import time
from datetime import datetime
from pathlib import Path

from nicegui import run, ui

from . import app as A, grading_scale, page_helpers, theme
from .settings import NO_IDENT_MODEL, ident_fallback, ident_timeouts
from .. import grading as g, snapshot, stats
from .common import (ROSTER_EXT, check_folder, class_list_dialog, open_once, open_path, pick_path, process_rows,
                     run_step, scan_files, step_dialog, STEP)
from ..export import FORMATS, export_state, html_export_state
from ..export.htmlexport import HTML_DIR
from ..examfolder import CLASS_LIST, EXPORT, config as exam_config, exam_source, items_file, \
    read_dir, results_db, roster_path, save_config
from ..items import heading
from ..layout import load_layout
from ..printing import read_copies
from ..read import mcq_marks_to_clear, report_read, run_read
from ..roster import load_roster, write_roster
from ..scan import check_data_location, report, run_scan
from ..scanio import count_images, sha256
from ..store import Store

SCAN_ADVICE = [
    "Scan to PDF (TIFF, PNG or JPG also work), 300 dpi, grayscale: not black and white, which loses "
    "lightly filled bubbles and faint pencil.",
    "Actual size: no \"fit to page\", no cropping, no automatic blank-page removal, no image enhancement.",
    "Feed the sheets in any order and either way up: pages are recognized by their QR code. One or "
    "several files, as you like.",
    "Pages with only the student's writing (extra sheets) are kept and flagged.",
    "Put the files in the scans folder of the working folder, or anywhere and add them with Add scans "
    "(they are copied into the scans folder).",
]


def exam_dir() -> Path | None:
    return A.exam_dir("correct")


def class_lists(folder: Path) -> tuple[Path | None, Path | None]:
    """The class list the copies were printed with (the snapshot's) and the folder's."""
    printed = snapshot.roster(folder) if snapshot.current(folder) else None
    own = roster_path(folder)
    return printed, own if own and own.exists() else None


def read_class_list(folder: Path) -> Path | None:
    """The class list Read matches against: the one the copies were printed with, unless
    another one was chosen here (exam.toml read_class_list = 'folder')."""
    printed, own = class_lists(folder)
    if own and (printed is None or exam_config(folder).get("read_class_list") == "folder"):
        return own
    return printed


def students_key(path: Path) -> list[tuple[str, str, str]]:
    return sorted((s.first_name, s.last_name, s.identifier) for s in load_roster(path, warn=lambda _: None))


def exam_info(folder: Path) -> dict:
    """The exam of the working folder, for the Exam card: `heading`, `contents` (pages, items, total
    weight, copies) and `printed` (the snapshot and when it was made) from its snapshot (as printed);
    without one, the heading of its source, not printed yet (`contents` and `printed` empty)."""
    snap = snapshot.current(folder)
    if snap:
        d = snapshot.info(snap)
        copies = f"{d['copies']} copies" + (f" ({d['named_copies']} with a name)" if d["named_copies"] else "")
        return {"heading": " — ".join(x for x in (d["course"], d["title"]) if x) or d["exam"],
                "contents": f"{d['pages']} pages · {len(d['items'])} graded items · "
                            f"total weight {d['total_weight']:g} · {copies}",
                "printed": f"{snap.name}, made {d['created'].replace('T', ' ')}"}
    source = exam_source(folder)
    if source is None:
        return {"heading": "", "contents": "", "printed": ""}
    course, title = heading(items_file(source))
    return {"heading": " — ".join(x for x in (course, title) if x) or source.stem, "contents": "", "printed": ""}


def scans_info(folder: Path) -> str:
    """The files and pages in the scans folder (counting the pages opens the files: in a thread)."""
    files = scan_files(folder / "scans")
    if not files:
        return ""
    return f"{len(files)} file{'s' * (len(files) > 1)}, {sum(count_images(f) for f in files)} pages in scans/"


_SHA_CACHE: dict[tuple[str, int, int], str] = {}   # (path, modified time, size) -> content hash


def _sha_of(path: Path) -> str:
    """A scan file's content hash, kept while the file is unchanged (the Process panel asks on every refresh)."""
    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size)
    if key not in _SHA_CACHE:
        _SHA_CACHE[key] = sha256(path)
    return _SHA_CACHE[key]


def new_files(store: Store, files: list[Path]) -> int:
    """How many of the scans folder's files Read would still read. Like Read itself, a file counts as read by its
    content (a moved, renamed or copied file is not new); the recorded path is only the quick check."""
    rows = store.db.execute("SELECT path, sha256 FROM scan_files WHERE n_images IS NOT NULL").fetchall()
    paths, shas = {Path(r["path"]) for r in rows}, {r["sha256"] for r in rows}
    new = 0
    for f in files:
        if f.resolve() in paths:
            continue
        try:
            new += _sha_of(f) not in shas
        except OSError:
            new += 1
    return new


def read_unfinished(store: Store, folder: Path) -> str:
    """Why the flags can't be shown yet: Read is running, or files of scans/ are not read (a Read interrupted, or
    files added since: their pages would show as missing). "" once every file is read."""
    if STEP["running"] and STEP["name"] == "Read":
        return "Read is running"
    new = new_files(store, scan_files(folder / "scans"))
    return f"{new} scan file{'s' * (new > 1)} not read yet" if new else ""


def next_step(folder: Path) -> tuple[str, str] | None:
    """After Read, the page to go on with: Flags (to resolve), else Identification, else Grading,
    as (label, page); None before Read or once all three are done."""
    names = {"Flags": "Flags", "Identified": "Identification", "Grading": "Grading"}
    for _, step, state, note, target in process(folder):   # before Read, these steps have no target
        if step in names and state in ("blocked", "todo") and target:
            return f"{names[step]} ({note})", target
    return None


def process(folder: Path | None) -> list[tuple[int, str, str, str, Path | str | None]]:
    """The steps of correction, as in generation.process: working folder, exam data file (the snapshot),
    scans, read (every file of scans/ read), flags (none to resolve; a first page filed there is
    identified at once), identified (every sheet confirmed),
    grading (every answer graded), export (the scores CSV in export/, amber if the results changed since)."""
    later = [(0, "Grading", "todo", "", None), (0, "Export results", "todo", "", None)]
    if folder is None:
        return [(0, "Working folder", "todo", "not chosen", None), (0, "Exam data file", "todo", "", None),
                (0, "Scans", "todo", "", None), (0, "Read", "todo", "", None),
                (0, "Flags", "todo", "", None), (0, "Identified", "todo", "", None)] + later
    steps = [(0, "Working folder", "done", folder.name, folder)]
    snap = snapshot.current(folder)
    if snap:
        d = snapshot.info(snap)
        steps.append((0, "Exam data file", "done", f"Snapshot OK, {d['copies']} copies", None))
    else:
        steps.append((0, "Exam data file", "todo", "none: make the exam copies PDF in Create", "/generate"))
    files = scan_files(folder / "scans")
    steps.append((0, "Scans", "done" if files else "todo", f"{len(files)} file(s)" if files else "none yet",
                  folder / "scans" if (folder / "scans").is_dir() else None))
    work = read_dir(folder)
    if not results_db(work).exists():
        return steps + [(0, "Read", "todo", "not read" if files else "", "/scan" if files else None),
                        (0, "Flags", "todo", "", None), (0, "Identified", "todo", "", None)] + later
    store = Store(work)
    try:
        new = new_files(store, files)
        copies = len(store.copies())
        try:
            # of the scanned copies only: an absent student with no scan holds a confirmed sheet of a copy never
            # scanned (extrastudents.set_absent_without_scan), which is not one to confirm
            scanned = set(store.copies())
            confirmed = sum(1 for r in store.db.execute(
                "SELECT copy FROM sheets WHERE status IN ('confirmed', 'unassigned')") if r["copy"] in scanned)
        except Exception:   # scanned, not read yet
            confirmed = 0
        try:
            absent = len(store.absent_copies())
        except Exception:   # scanned, not read yet
            absent = 0
        flags, warnings = len(store.open_flags()), len(store.warnings())
        try:
            items = g.items(store)
            status = [s for c in store.graded_copies() for s in g.sheet_score(store, c, items).status.values()]
            options, s = grading_scale.export_options(folder), A.CTX.settings
            exported = export_state(store, options)
            html_exported = html_export_state(store, options, s["html_names"], s["html_password"],
                                              bool(s["html_letters"]), s["html_percent"])
        except Exception:   # scanned, not read yet
            status, exported, html_exported = [], "none", "none"
    finally:
        store.close()
    steps.append((0, "Read", "todo" if new else "done",
                  f"{new} new file{'s' * (new > 1)} to read" if new else f"{copies} copies", "/scan"))
    # flags to resolve and students to confirm block grading and the export (red)
    note = f"{flags} to resolve" if flags else "none to resolve"
    steps.append((0, "Flags", "blocked" if flags else "warning" if warnings else "done",
                  note + (f", {warnings} warning{'s' * (warnings > 1)}" if warnings else ""), "/flags"))
    steps.append((0, "Identified", "done" if copies and confirmed == copies else "blocked",
                  (f"{confirmed} / {copies} confirmed" if confirmed == copies else f"{copies - confirmed} to confirm")
                  + (f"\n{absent} absent" if absent else ""),
                  "/ident"))
    waiting = " and ".join(w for w, on in (("the flags", flags), ("identification", confirmed < copies)) if on)
    graded = sum(1 for s in status if s in ("done", "auto"))
    left = sum(1 for s in status if s in ("todo", "started"))   # answers on pages not scanned don't count
    steps.append((0, "Grading", "done" if status and not left else "todo",
                  f"after {waiting}" if waiting else f"{graded} / {graded + left} answers graded",
                  None if waiting else "/grade"))
    waiting = waiting or ("grading" if left else "")   # the export also waits for every answer graded
    # Export results: a PDF row (the scores and the annotated PDFs) and an HTML row (the students' pages), each
    # with its own state; the father's icon is green as soon as one is done (amber if one changed, else open)
    scores = sorted(scores_files(folder), key=lambda p: p.stat().st_mtime)
    pages = sorted((folder / EXPORT / HTML_DIR).glob("*.html"), key=lambda p: p.stat().st_mtime)
    rows = []
    for label, state, files in (("PDF", exported, scores), ("HTML", html_exported, pages)):
        if state == "none" or not files:
            rows.append((1, label, "todo", f"after {waiting}" if waiting else "not yet", None if waiting else "/export"))
        else:
            when = f"{datetime.fromtimestamp(files[-1].stat().st_mtime):%d %b %H:%M}"
            open_pages = label == "HTML" and state == "current" and not A.CTX.settings["html_password"]
            rows.append((1, label, "done" if state == "current" and not open_pages else "warning",
                         f"exported {when}" + ("\nwithout password" if open_pages else "") if state == "current"
                         else f"changed since the last export\n({when})",
                         "/export" if confirmed == copies else None))   # Export waits for identification
    states = [r[2] for r in rows]
    father = "done" if "done" in states else "warning" if "warning" in states else "todo"
    return steps + [(0, "Export results", father, "", None)] + rows


def scores_files(folder: Path) -> list[Path]:
    """The scores of the exports in export/ (CSV, Excel or OpenDocument)."""
    return [p for ext in FORMATS for p in (folder / EXPORT).glob(f"*scores{ext}")]


def process_signature(folder: Path | None) -> tuple:
    """What the process depends on: it is drawn again when this changes."""
    if folder is None:
        return ()
    paths = [p for p in folder.iterdir() if p.is_file()] if folder.is_dir() else []
    paths += [p for p in scan_files(folder / "scans")] + scores_files(folder)
    paths += list((folder / EXPORT / HTML_DIR).glob("*.html"))   # the HTML pages: the HTML row
    db = results_db(read_dir(folder))
    paths += [db] if db.exists() else []
    return tuple(sorted((str(p), p.stat().st_mtime) for p in paths))


@ui.refreshable
def process_list(folder: Path | None) -> None:
    process_rows(process(folder))


def process_panel(active: str):
    """The Process panel at the right of the correction pages (closed on Grading, Overview and
    Results, which need the width; elsewhere open only on windows ≥ 1024 px, Quasar's breakpoint);
    the header's checklist button opens and closes it. Returns the drawer."""
    folder = exam_dir()
    wide = active in ("Grading", "Overview", "Results")
    with ui.right_drawer(value=False if wide else None, fixed=True).props("width=280 bordered") \
            .classes("bg-grey-1") as drawer:
        process_list(folder)
        if folder:
            ui.separator().classes("my-2")
            ui.button("Start new", icon="restart_alt",
                      on_click=lambda: (A.clear_exam_dir("correct"), ui.navigate.to("/scan"))).props("outline") \
                .tooltip("Forget this working folder (its files stay) and start again")
    seen = {"signature": process_signature(folder)}

    def check() -> None:
        now = process_signature(folder)
        if now != seen["signature"]:
            seen["signature"] = now
            process_list.refresh()
    ui.timer(2.0, check)
    return drawer


def import_scans(source: Path, folder: Path) -> tuple[int, int]:
    """Copy the scan files of `source` (and its subfolders) into the scans folder, keeping
    their relative paths; a file already there with the same size is skipped.
    Returns (copied, skipped)."""
    dest = folder / "scans"
    copied = skipped = 0
    for f in scan_files(source):
        target = dest / f.relative_to(source)
        if target.exists() and target.stat().st_size == f.stat().st_size:
            skipped += 1
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, target)
        copied += 1
    return copied, skipped


def scan_and_read(folder: Path, roster: Path | None, identify: bool, reread_all: bool = False,
                  result: dict | None = None):
    """Part 2 (only the new scan files) then part 3 (`scan.run_scan`, `read.run_read`), with
    the exam of the snapshot (the exam as printed); identification with the models of the settings.
    The bubbles of the pages already read are read again only with `reread_all`.
    `result`: filled with the pages counts (files, pages, recognised, blank, flagged, total, reread_all)
    for the dialog shown when Read ends."""
    s = A.CTX.settings

    def work(log, progress) -> None:
        start = time.monotonic()
        w = read_dir(folder)
        check_data_location(w, "read folder", False, log)
        if snapshot.restore_results(folder):
            log("results store restored from the snapshot (last export)")
        snap = snapshot.current(folder)
        if snap is None:
            raise ValueError("no snapshot of the exam: make the exam copies PDF in Create")
        path = snapshot.extract(snap, folder)
        info = snapshot.info(snap)
        texts = snapshot.item_texts(info)
        thresholds = info.get("print", {}).get("bubbles")
        if thresholds:
            log("bubble thresholds from the print calibration")
        log(f"exam as printed: {snap.name}")
        layout = load_layout(path)
        log(f"{layout.exam} v{layout.version}, {layout.n_pages} pages; read folder {w}")
        summary = run_scan(layout, w, [folder / "scans"], log=log, progress=progress, drop_missing=True)
        if result is not None:
            result.update(files=summary.files, pages=summary.images, recognised=summary.read, blank=summary.blank,
                          flagged=summary.flagged, total=sum(len(p) for p in summary.copies.values()),
                          reread_all=reread_all)
        store = Store(w)
        try:
            with store.db:
                store.db.execute("INSERT OR REPLACE INTO meta VALUES ('snapshot', ?)", (snap.name,))
            report(summary, store, layout.n_pages, log=log)
        finally:
            store.close()
        students = load_roster(roster, warn=log) if roster else None
        printed = read_copies(path.parent / "copies.csv")
        source = path.with_name(path.name.removesuffix(".omr.csv") + ".typ")
        if not source.exists() and path.parent.name == "build":
            source = path.parent.parent / source.name
        summary = run_read(layout, w, students, source=source, identify_students=identify,
                           ollama=A.ollama("ident"), fast=s["ident_model"], strong=ident_fallback(s),
                           id_timeouts=ident_timeouts(s), log=log,
                           progress=progress, printed=printed, texts=texts, thresholds=thresholds,
                           reread_all=reread_all)
        report_read(summary, Store(w), log=log)
        if stats.is_on(w):   # grading statistics: the reading's duration, machine time (unattended)
            store = Store(w)
            try:
                stats.record(store, "read", at=("pc", "read"), seconds=round(time.monotonic() - start),
                             identify=identify)
            finally:
                store.close()
    return work


def read_result(result: dict) -> None:
    """The dialog shown when Read ends: how many new pages were found and read (`scan_and_read`'s `result`)."""
    if not result:
        return
    with theme.dialog("Read: done") as dialog:
        if result["reread_all"]:
            ui.label(f"All {result['total']} pages were read again.").classes("text-sm")
            if result["pages"]:   # new scans came with it
                ui.label(f"{result['pages']} of them are new, from {result['files']} new "
                         f"file{'s' * (result['files'] != 1)}.").classes("text-sm text-grey-8")
        else:
            if result["pages"]:
                ui.label(f"{result['pages']} new page{'s' * (result['pages'] != 1)} found in {result['files']} new "
                         f"file{'s' * (result['files'] != 1)} and read: {result['recognised']} recognised, "
                         f"{result['blank']} blank, {result['flagged']} flagged.").classes("text-sm")
            else:
                ui.label("No new pages found in the scans folder.").classes("text-sm")
            ui.label(f"{result['total']} pages in all; the pages already read were kept.").classes("text-sm text-grey-8")
        with ui.row().classes("w-full"):
            ui.space()
            ui.button("Close", on_click=dialog.close)
    open_once(dialog)


def statistics_switch(folder: Path) -> None:
    """Card 2: record this exam's grading statistics (off by default; exam.toml). The page is drawn
    again: the header's Pause button comes or goes with it."""
    def turn(on: bool) -> None:
        stats.set_on(folder, on)
        ui.navigate.to("/scan")

    with ui.row().classes("items-center gap-3"):
        ui.switch("Record grading statistics", value=stats.folder_on(folder), on_change=lambda e: turn(e.value)) \
            .props("dense").mark("statistics")
        with ui.icon("info_outline", size="xs", color="grey-6").classes("cursor-help"):
            ui.tooltip("Log usage statisticcs for app benchmark. These stay on your computer in then exam folder and are never shared."
                       ).classes("text-sm max-w-md")


def class_list_choice(folder: Path) -> None:
    """Card 4: which class list Read uses, and importing another one."""
    printed, own = class_lists(folder)
    used = read_class_list(folder)
    with ui.row().classes("items-center gap-4"):
        try:
            differ = bool(printed and own) and students_key(printed) != students_key(own)
        except (OSError, ValueError) as e:
            theme.status("error", f"The class list cannot be read ({e})")
            differ = False
        if differ:
            theme.status("warning", "The class list in the working folder differs from the one the copies were "
                                    "printed with. Read uses:")
        elif used:
            theme.status("ok", ("The one the copies were printed with" if used == printed else used.name)
                         + f", {len(students_key(used))} students.")
        else:
            theme.status("error", "No class list: you type the students' names in Identification "
                                  "(sheets printed with a name too).")
    if differ:
        ui.radio({"printed": f"the class list the copies were printed with ({len(students_key(printed))} students)",
                  "folder": f"{own.name} in the working folder ({len(students_key(own))} students)"},
                 value="folder" if used == own else "printed",
                 on_change=lambda e: choose(e.value)).props("dense")
    with ui.row().classes("w-full justify-end mt-auto"):   # the card's buttons: bottom right
        if used:   # the class list Read uses, in the system's viewer
            ui.button("Open", icon="file_open", on_click=lambda: open_path(used)).props("flat dense") \
                .tooltip(f"Open {used.name} (the class list Read uses)")
        ui.button("Import", icon="upload_file", on_click=lambda: pick_path(
            str(folder), lambda p: class_list_dialog(Path(p), take, with_label=False), files=ROSTER_EXT)
                  ).props("outline dense")

    def choose(value: str) -> None:
        save_config(folder, exam_config(folder) | {"read_class_list": value})
        ui.navigate.to("/scan")

    def take(students: list, *_) -> None:   # the dialog also passes the printed label, unused here
        def apply() -> None:
            write_roster(students, folder / CLASS_LIST)
            save_config(folder, exam_config(folder) | {"read_class_list": "folder"})
            ui.notify(f"Class list saved: {len(students)} students")
            ui.notify("New class list: read the copies again (Read) to match the students to it.",
                      type="warning", timeout=4000)
            ui.timer(4, lambda: ui.navigate.to("/scan"), once=True)   # the page reload would hide the messages

        if not own:
            apply()
            return
        with theme.dialog("Replace the class list?", "md", ("Replace", "check", apply, "negative")) as dialog:
            ui.label(f"{own.name} in the working folder is replaced, and Read uses the new list. The copies "
                     "printed with a name keep the names printed on them.").classes("text-sm")
        open_once(dialog)


@ui.refreshable
def next_link(folder: Path) -> None:
    """Read card: the step to go on with (next_step), drawn again when the process changes."""
    step = next_step(folder)
    if step:
        with ui.row().classes("items-center gap-1"):
            ui.label("Next:").classes("text-sm text-grey-8")
            ui.link(step[0], step[1]).classes("text-sm font-medium")


def register() -> None:
    @ui.page("/scan")
    async def scan_page() -> None:
        theme.apply("correct")
        A.header("Scan and read")
        folder = exam_dir()

        # 1. scanning on the copier: folded or not, remembered
        with theme.fold_card("1. How to scan", "print", A.CTX.settings["scan_advice_open"],
                             lambda value: page_helpers.remember("scan_advice_open", value), narrow=folder is None):
            for line in SCAN_ADVICE:
                with ui.row().classes("items-start gap-2 no-wrap"):
                    ui.icon("check", color="primary")
                    ui.label(line).classes("text-sm")

        # 2. the exam: the working folder, once chosen one line (Change shows the chooser again)
        info = await run.io_bound(exam_info, folder) if folder else None
        hint = ("The exam's folder, the one used to generate it, with the copier files in its scans subfolder. "
                "Outside OneDrive and outside this project.")
        if info and info["printed"]:
            hint += f" Read uses the exam as printed: {info['printed']}."
        with theme.card("2. Exam", "folder", hint, narrow=folder is None):
            if folder:
                line = theme.folder_line(folder, lambda: pick_path(str(folder.parent), use))   # the chosen folder is used at once
            else:
                ui.label("Choose the working folder to continue.").classes("text-sm text-grey-8")
            with ui.row().classes("items-center gap-2 w-full no-wrap") as chooser:
                path = ui.input("Working folder", value=A.CTX.settings.get("correct_dir", "")).classes("grow")
                ui.button("Browse", icon="folder_open",
                          on_click=lambda: pick_path(path.value, lambda p: (path.set_value(p), use(p)))
                          ).props("outline")
                ui.button("Use", icon="check", on_click=lambda: use(path.value))
            chooser.set_visibility(folder is None)
            if A.CTX.problem:
                theme.status("error", A.CTX.problem)
            if info:
                if info["heading"]:
                    ui.label(info["heading"]).classes("font-medium")
                if info["contents"]:
                    ui.label(info["contents"]).classes("text-sm")
                elif not info["heading"]:
                    theme.status("error", "No exam source (.typ): create it in Create (home screen).")
                else:
                    theme.status("warning", "Not printed yet: make the exam copies PDF in Create (home screen).")
            if folder:
                statistics_switch(folder)

        def use(value: str) -> None:
            folder = A.choose_exam_dir(value, "correct")
            if folder is None:
                return
            (folder / "scans").mkdir(exist_ok=True)
            ui.navigate.to("/scan")   # header and contents for the new folder

        if folder is None:
            return

        # 3. the scans
        scans = await run.io_bound(scans_info, folder)
        # cards 3 and 4 side by side on wide windows (the drawer takes some width: below lg, one column)
        two = ui.element("div").classes("w-full grid grid-cols-1 lg:grid-cols-2 gap-4 items-stretch")
        with two:
            with theme.card("3. Scans", "document_scanner",
                            "Read takes every file of the scans folder (PDF, TIFF, PNG or JPG, also in subfolders). "
                            "Add scans copies the files of another folder into it; those already there are skipped."):
                if scans:
                    theme.status("ok", scans)
                else:
                    theme.status("info", "No scans yet: put the copier files in the scans folder, or add them.")
                with ui.row().classes("w-full justify-end items-center gap-4 mt-auto"):   # the card's buttons: bottom right
                    ui.button("Refresh", icon="refresh",
                              on_click=lambda: ui.navigate.to("/scan")).props("flat dense")
                    ui.button("Open scans folder", icon="folder_open",
                              on_click=lambda: open_path(folder / "scans")).props("flat dense")
                    # pick_path calls back synchronously: the copy (async) runs from a timer
                    ui.button("Add scans…", icon="add", on_click=lambda: pick_path(
                        "", lambda p: ui.timer(0.01, lambda: take_scans(p), once=True))).props("outline dense")

        # 4. class list
        with two:
            with theme.card("4. Class list", "groups",
                            "Read matches the students to it. Import another one for a late enrolment or a "
                            "corrected name: Read then uses it instead."):
                class_list_choice(folder)

        async def take_scans(value: str) -> None:
            source = Path(value).expanduser()
            if not source.is_dir():
                ui.notify(f"Not a folder: {source}", type="negative")
                return
            if source.resolve() != (folder / "scans").resolve():
                problems = check_folder(source)   # OneDrive...: a warning, the copies are local
                for w in [problems] if isinstance(problems, str) else problems:
                    ui.notify(w, type="warning", multi_line=True)
                n = ui.notification("Copying the scans...", spinner=True, timeout=None)
                try:
                    copied, skipped = await run.io_bound(import_scans, source, folder)
                finally:
                    n.dismiss()
                ui.notify(f"{copied} files copied into the scans folder" + (f", {skipped} already there"
                                                                            if skipped else ""))
            ui.navigate.to("/scan")

        # 5. read
        buttons: list = []
        with theme.card("5. Read", "visibility",
                        "Align and group the new scanned pages, read the bubbles, cut out the answers, and "
                        "identify the students: from the copy number for the copies printed with a name, "
                        "otherwise from their handwriting with the local model (about 10-30 s per sheet on "
                        "CPU). Safe to run again: what is done is kept (the marks too), and new scans are added. "
                        "\"Re-read all\" reads every page again and clears the marks on the answers not confirmed."):
            snap = snapshot.current(folder)
            if not snap:
                theme.status("error", "No exam to read with: make the exam copies PDF in Create (home screen).")
                return
            roster = read_class_list(folder)
            with ui.row().classes("items-center gap-4"):
                buttons.append(ui.button("Read", icon="visibility", on_click=lambda: read(
                    roster, identify.value)))
                buttons.append(ui.button("Re-read all", icon="refresh", on_click=lambda: read(
                    roster, identify.value, reread_all=True)).props("outline").tooltip(
                    "Read the bubbles of every page again (after a new calibration, for instance): the marks on the "
                    "answers not confirmed are cleared"))
                step_dialog(buttons)   # the progress, in a dialog with Stop
                # without a class list: the model's readings, to type in under Identification
                identify = ui.switch("Identify students", value=bool(roster))
                s = A.CTX.settings
                with ui.row().classes("items-center gap-1"):
                    ui.label(f"Models: {s['ident_model'] or 'none chosen'}" + (f", then {ident_fallback(s)}" if ident_fallback(s) else "")
                             ).classes("text-sm text-grey-8")
            next_link(folder)
            seen = {"signature": process_signature(folder)}

            def check() -> None:   # a Read ends, flags get resolved: the next step changes
                now = process_signature(folder)
                if now != seen["signature"]:
                    seen["signature"] = now
                    next_link.refresh()
            ui.timer(2.0, check)

        def read(roster: Path | None, identify: bool, reread_all: bool = False) -> None:
            if identify and A.model_busy():   # identification uses the model: one request at a time
                ui.notify("The model is busy: wait for it, or cancel it (top right)", type="warning")
                return
            if identify and not A.CTX.settings["ident_model"]:   # nothing can read the names
                ui.notify(NO_IDENT_MODEL + " Or turn off Identify students.", type="warning")
                return
            def start() -> None:
                result: dict = {}

                def done() -> None:
                    A.load_work(read_dir(folder))
                    read_result(result)
                run_step("Read", scan_and_read(folder, roster, identify, reread_all, result), done,
                         timing_file=read_dir(folder) / "read_timing.log")

            marks = 0   # marks on multiple-choice answers that Read would clear (only "Re-read all" clears any)
            if reread_all and results_db(read_dir(folder)).exists():
                store = Store(read_dir(folder))
                try:
                    marks = mcq_marks_to_clear(store)
                finally:
                    store.close()
            if not reread_all:   # a plain Read clears nothing: no question
                start()
                return
            with theme.dialog("Re-read all?", "md", ("Read", "visibility", start, "negative")) as dialog:
                ui.label("Every page is read again. All existing marks on not-confirmed answers will be cleared ("
                         + (f"{marks} on multiple-choice answers" if marks else "none now") + ").").classes("text-sm")
            open_once(dialog)
