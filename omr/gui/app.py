"""Exam correction section (blue) of the app (main.py; plan/4-gui.md), omr correct-gui. Also the
state shared by the sections: the settings, the working folder, the local model.

Screens: scan and read (working folder, what it holds, parts 2-3) in scanread.py;
overview (progress, item max/weight, model over all answers), identification
(confirm the proposed student of each sheet), flags (page and bubble problems),
grading by question (marks, comments, transcription and comment suggestions
from the local model), results (export, sheet scores), settings (shared by the sections: the
local models, their timeouts and answer lengths, the display).
"""

import asyncio
import html
import threading
from dataclasses import dataclass, field, replace
from pathlib import Path

from nicegui import app, background_tasks, events, run, ui

from .. import grading as g
from ..align import PX_PER_MM, crop_mm
from ..assist import suggest_comment, suggest_sketch_comment, transcribe
from .. import snapshot
from ..examfolder import CORRECTION_PDF, EXPORT, exam_folder_of, id_label, read_dir, results_db
from ..export import export_all, layout_of
from ..read import read_copy
from ..footer import PROMPT as FOOTER_PROMPT, SCHEMA as FOOTER_SCHEMA, footer_crop, has_footer, parse, save_footer
from ..ident import id_crop, sheet_note
from ..layout import Layout
from ..ollama import Ollama, OllamaError, OllamaTimeout
from ..scanio import read_png, write_png
from ..store import WARNINGS, Store
from . import settings
from .common import STEP, check_folder, home_button, open_once, open_path, pick_path, settings_button
from .settings import DISPLAY, QUALITY

STATUS_COLOR = {"done": "positive", "auto": "teal", "started": "orange", "todo": "grey", "absent": "red-3"}
ID_COLOR = {"confirmed": "positive", "proposed": "orange", "unidentified": "negative"}
# no points for the whole answer (blank or entirely wrong): the 0 points button, next to Done
TOOLS = {"X": "X  (1 error)", "~": "~  (½ error)", "comment": "Comment", "erase": "Erase"}
TOOL_KEYS = {"1": "X", "x": "X", "2": "~", "c": "comment", "e": "erase"}
LINE_GAP_MM = 9   # omr.typ's line-gap: a written answer area is struck through once per line
DONE_DELAY = 0.4  # seconds the Done switch is seen on before the next answer opens
FADE_MS = 250     # a new answer fades in
# the grading page's shortcuts, as listed by H (not while typing in a text box)
SHORTCUTS = [("1 or x", "X tool: one error"), ("2", "~ tool: half an error"), ("c", "comment tool"),
             ("e", "erase tool"), ("0", "0 points on / off"), ("Enter or d", "Done on / off"),
             ("→ or n", "next answer"), ("← or p", "previous answer"),
             ("↓", "next question"), ("↑", "previous question"),
             ("h", "this list")]
# answers are shown at a fixed scale (settings.DISPLAY, pixels per mm), not stretched
# to the page width, so that handwriting has the same size in every image


@dataclass
class Context:
    work: Path | None = None            # <exam folder>/build/read, once it has a results store
    layout: Layout | None = None
    media_route: str = ""               # URL prefix serving the read folder
    problem: str = ""                   # why the chosen working folder couldn't be loaded
    settings: dict = field(default_factory=settings.load)   # display, models... (user config file)
    ollama_url: str = "http://127.0.0.1:11434"
    # what the local model is doing (one request at a time): a background job over many
    # answers (batch) or one answer: what, label, done, total, running, cancel, error, timeouts
    job: dict | None = None


CTX = Context()
_local = threading.local()
_routes: set[str] = set()   # media routes already registered


def db() -> Store:
    """One store connection per thread (SQLite connections can't cross threads),
    reopened when another work folder is loaded."""
    if getattr(_local, "store", None) is None or _local.work != CTX.work:
        _local.store, _local.work = Store(CTX.work), CTX.work
    return _local.store


def has_work() -> bool:
    return CTX.work is not None and results_db(CTX.work).exists()


def load_work(work: Path) -> bool:
    """Use this work folder (it must have a results store, from a scan). If it can't be
    used (layout file missing...), no exam is loaded and CTX.problem says why: the app
    still runs, and Scan and read shows the problem."""
    CTX.job = None
    store = Store(work.resolve())
    try:
        CTX.layout = layout_of(store)
    except ValueError as e:
        CTX.work = CTX.layout = None
        CTX.problem = str(e)
        return False
    finally:
        store.close()
    CTX.work, CTX.problem = work.resolve(), ""
    # a new route per folder: NiceGUI can't remap one
    CTX.media_route = f"/work{abs(hash(str(CTX.work)))}"
    if CTX.media_route not in _routes:
        app.add_media_files(CTX.media_route, CTX.work)
        _routes.add(CTX.media_route)
    return True


def choose_exam_dir(value: str) -> Path | None:
    """The working folder chosen in generation or in correction (one for both): checked,
    remembered, and its results store loaded if its scans were read. None, with a notice,
    if it can't be used."""
    folder = Path(value).expanduser()
    result = check_folder(folder)
    if isinstance(result, str):
        ui.notify(result, type="negative", multi_line=True)
        return None
    for w in result:
        ui.notify(w, type="warning", multi_line=True, timeout=10000)
    CTX.settings["exam_dir"] = str(folder)
    settings.save(CTX.settings)
    if snapshot.restore_results(folder):   # build/ deleted: the store of the last export
        ui.notify("Results store restored from the snapshot (last export)")
    work = read_dir(folder)
    CTX.work = CTX.layout = None
    CTX.problem = ""
    if results_db(work).exists():
        load_work(work)   # on a problem, CTX.problem: shown in Scan and read
    return folder


def clear_exam_dir() -> None:
    """No working folder (Start new, in generation): none in correction either; no file is touched."""
    CTX.settings["exam_dir"] = ""
    settings.save(CTX.settings)
    CTX.work = CTX.layout = None
    CTX.problem = ""
    CTX.job = None


def need_work() -> bool:
    """For the pages that need the results store: False (and a pointer to Load) without one."""
    if has_work():
        return True
    with ui.column().classes("items-start gap-2"):
        ui.label("No exam loaded yet, or its scans have not been processed.").classes("text-lg")
        ui.link("Choose the working folder and run Read in Scan and read", "/scan")
    return False


def media(path: Path | str) -> str:
    """URL of a file in the work folder."""
    rel = Path(path).resolve().relative_to(CTX.work.resolve()).as_posix()
    return f"{CTX.media_route}/{rel}"


def ollama(use: str = "") -> Ollama:
    """Client of the local model; for a `use` ("transcribe", "comment", "ident"), with
    the timeout and max answer length of its settings (comments: also their variety)."""
    if use:
        return Ollama(CTX.ollama_url, timeout=float(CTX.settings[f"{use}_timeout"]),
                      num_predict=CTX.settings[f"{use}_tokens"],
                      temperature=CTX.settings["comment_variety"] if use == "comment" else 0)
    return Ollama(CTX.ollama_url)


def blocked() -> str:
    """Why Grading and the export must wait (flags to resolve, students to confirm), "" if they needn't."""
    return g.grading_blocked(db()) if has_work() else ""


def results_blocked() -> str:
    """Why Results must wait (students to confirm), "" if it needn't."""
    return g.ident_blocked(db()) if has_work() else ""


@ui.refreshable
def tabs(active: str) -> None:
    """The section title and the tabs; before any Read (no results store), only Scan and read;
    Grading only once no flag is left to resolve and every student is confirmed; Results
    only once every student is confirmed."""
    ui.label("Exam Correction").classes("text-lg font-bold")
    why = blocked()
    why_results = results_blocked()
    for path, name in (("/scan", "Scan and read"), ("/overview", "Overview"),
                       ("/ident", "Identification"), ("/flags", "Flags"), ("/grade", "Grading"),
                       ("/results", "Results")):
        if path != "/scan" and not has_work():
            ui.label(name).classes("text-blue-3 cursor-not-allowed").tooltip("Read the scans first (Scan and read)")
            continue
        if path == "/grade" and why:
            ui.label(name).classes("text-blue-3 cursor-not-allowed").tooltip(why)
            continue
        if path == "/results" and why_results:
            ui.label(name).classes("text-blue-3 cursor-not-allowed").tooltip(why_results)
            continue
        ui.link(name, path).classes("text-white " + ("underline font-bold" if name == active else "no-underline"))


def header(active: str) -> None:
    from .scanread import process_panel   # it uses this module
    drawer = process_panel(active)
    with ui.header().classes("items-center gap-4 bg-blue-8"):
        home_button()
        tabs(active)
        seen = {"state": (has_work(), blocked(), results_blocked())}

        def check() -> None:   # a Read loads the exam, flags get resolved: the tabs change without reloading
            now = (has_work(), blocked(), results_blocked())
            if now != seen["state"]:
                seen["state"] = now
                tabs.refresh()
        ui.timer(1.0, check)
        ui.space()
        model_indicator()
        ui.button(icon="checklist", on_click=drawer.toggle).props("flat round dense color=white").tooltip("Process")
        settings_button()


def settings_header() -> None:
    """Settings is shared by the three sections: a grey header of its own, no tabs."""
    with ui.header().classes("items-center gap-4 bg-grey-7"):
        home_button()
        ui.label("Settings").classes("text-lg font-bold")
        ui.label("shared by generation, correction and calibration").classes("text-sm")
        ui.space()
        model_indicator()


def model_busy() -> bool:
    """The local model is in use: a model job, or the identification step of Read."""
    return bool(CTX.job and CTX.job["running"]) or (STEP["running"] and STEP["phase"].startswith("identification"))


def claim_model(what: str, label: str, total: int = 0, batch: bool = False) -> dict | None:
    """Start using the local model (the new CTX.job), or None, with a notice, if it is busy."""
    if model_busy():
        ui.notify("The model is busy: one request at a time", type="warning")
        return None
    CTX.job = {"what": what, "label": label, "done": 0, "total": total, "running": True, "cancel": False,
               "error": "", "timeouts": 0, "batch": batch}
    return CTX.job


VERBS = {"transcribe": "Transcribing", "comment": "Commenting", "benchmark": "Benchmarking",
         "footer": "Reading the footer of"}


def model_indicator() -> None:
    """In the header, right of the tab names: what the local model is doing, the same on
    every tab, with a progress bar and Cancel (a job over many answers stops after the
    answer in progress); once done, its outcome until it is hidden or another starts."""
    with ui.row().classes("items-center gap-2 no-wrap") as row:
        spinner = ui.spinner(color="white", size="sm")
        text = ui.label().classes("text-sm text-white")
        bar = ui.linear_progress(value=0, show_value=False, color="white").classes("w-32")
        cancel = ui.button(icon="stop", on_click=lambda: CTX.job and CTX.job.update(cancel=True)
                           ).props("flat dense round color=white size=sm").tooltip("Cancel")
        hide = ui.button(icon="close", on_click=lambda: setattr(CTX, "job", None)
                         ).props("flat dense round color=white size=sm").tooltip("Hide")

    def tick() -> None:
        job = CTX.job
        if STEP["running"] and STEP["phase"].startswith("identification"):
            job = {"what": "", "label": "", "done": STEP["done"], "total": STEP["total"], "running": True,
                   "cancel": False, "error": "", "timeouts": 0, "batch": False}
            what = f"Read: {STEP['phase']}"
        elif job:
            what = f"{VERBS[job['what']]} {job['label']}"
        row.set_visibility(job is not None)
        if job is None:
            return
        spinner.set_visibility(job["running"])
        bar.set_visibility(job["total"] > 1)
        bar.set_value(job["done"] / job["total"] if job["total"] else 0)
        end = (f" – stopped: {job['error']}" if job["error"] else " – cancelled" if job["cancel"]
               else "" if job["running"] else " – done")
        count = f": {job['done']} / {job['total'] or '…'}" if job["batch"] or job["total"] > 1 else ""
        skipped = f" ({job['timeouts']} timed out, skipped)" if job["timeouts"] else ""
        text.set_text(f"{what}{count}{skipped}{end}")
        cancel.set_visibility(job["running"] and job["batch"] and not job["cancel"])
        hide.set_visibility(not job["running"] and job is CTX.job)

    tick()
    ui.timer(0.5, tick)


def model_buttons(buttons: list) -> None:
    """The buttons that use the local model: disabled while it is in use."""
    def tick() -> None:
        for b in buttons:
            b.set_enabled(not model_busy())
    tick()
    ui.timer(0.5, tick)


def on_job_end(callback) -> None:
    """Call `callback` when a model job over many answers ends."""
    seen = {"job": None}

    def tick() -> None:
        job = CTX.job
        if seen["job"] is not None and (job is not seen["job"] or not job["running"]):
            seen["job"] = None
            callback()
        if job and job["batch"] and job["running"]:
            seen["job"] = job
    ui.timer(1.0, tick)


# -- overview ------------------------------------------------------------------

@ui.page("/overview")
def overview_page() -> None:
    if not has_work():
        ui.navigate.to("/scan")   # the start page until an exam is loaded
        return
    header("Overview")
    store = db()
    items = g.items(store)
    copies = store.copies()
    scores = {c: g.sheet_score(store, c, items) for c in copies}
    sheets = {c: g.sheet(store, c) for c in copies}
    confirmed = sum(1 for s in sheets.values() if s and s["status"] == "confirmed")
    answers = [(c, i.key) for c in copies for i in items]
    graded = sum(1 for c, k in answers if scores[c].status[k] in ("done", "auto"))
    flags = g.open_flags(store)
    why = g.grading_blocked(store)

    with ui.row().classes("gap-6 items-stretch"):
        for title, value, link in (("Sheets", len(copies), None),
                                   ("Identified (confirmed)", f"{confirmed} / {len(copies)}", "/ident"),
                                   ("Answers graded", f"{graded} / {len(answers)}", None if why else "/grade"),
                                   ("Open flags", len(flags), "/flags")):
            with ui.card().classes("min-w-48"):
                ui.label(title).classes("text-grey-7")
                lbl = ui.label(str(value)).classes("text-2xl font-bold")
                if link:
                    lbl.classes("cursor-pointer text-primary").on("click", lambda link=link: ui.navigate.to(link))


    # local model over all items and students, in the background (written answers only)
    with ui.row().classes("items-center gap-3 mt-4 w-full"):
        buttons = [ui.button("Transcribe all", icon="subject",
                             on_click=lambda: start_job("transcribe", g.items(db()), "all items")).props("outline"),
                   ui.button("Comment all", icon="auto_awesome",
                             on_click=lambda: start_job("comment", g.items(db()), "all items")).props("outline")]
        model_buttons(buttons)
        on_job_end(lambda: update_progress())

    ui.label("Items").classes("text-xl mt-6")
    ui.label("Max = number of errors that gives 0 points; weight = points of the item. Changes apply at once.") \
        .classes("text-sm text-grey-7")
    total = sum(i.weight for i in items if not i.bonus)
    total_label = ui.label(f"Total weight (without bonus): {total:g}").classes("font-bold")
    # a compact table: inputs as small as text, every cell filling its row so the borders line up
    ui.add_css(""".compact .q-field--dense .q-field__control, .compact .q-field--dense .q-field__marginal,
                  .compact .q-field--dense .q-field__native { height: 24px; min-height: 24px; padding: 0; }""")
    # divider rows: sections (orange), questions with parts (blue, then one row
    # per part); a question without parts is one row, with its title before its text.
    # Graded rows alternate white and light gray.
    with_parts = {i.question for i in items if i.part}
    progress_labels: dict[str, tuple] = {}

    def update_progress() -> None:
        """Transcribed cells: transcribed / answers, green when all are (– without written answers)."""
        store = db()
        for it in g.items(store):
            if it.key not in progress_labels:
                continue
            total, read, _ = g.model_progress(store, it)
            label = progress_labels[it.key]
            label.set_text(f"{read} / {total}" if total else "–")
            label.classes(replace="whitespace-nowrap" + (" text-positive font-bold" if total and read == total else ""))

    # while a job runs, its progress shows in the table too
    ui.timer(3.0, lambda: CTX.job and CTX.job["running"] and update_progress())
    with ui.grid().classes("compact items-stretch gap-0 w-full border border-grey-4").style(
            "grid-template-columns: repeat(6, auto) 1fr"):
        # Transcribed: answers transcribed by the local model (or by hand)
        for h in ("Item", "Max", "Weight", "Graded", "Transcribed", "", "Question"):
            ui.label(h).classes("px-2 py-1 text-sm font-bold bg-grey-3 border-b border-grey-4")
        question, section, n = None, None, 0
        for item in items:
            base = "px-2 text-sm flex items-center border-b border-grey-3"
            sub = item.question in with_parts
            if item.section and item.section != section:
                ui.label(item.section).classes(base + " bg-orange-1 py-1 font-bold text-orange-10").style(
                    "grid-column: 1 / -1")
            section = item.section
            if sub and item.question != question:
                head = base + " bg-blue-1 py-1 font-bold"
                ui.label(f"Q{item.question}").classes(head + " whitespace-nowrap")
                for _ in range(5):
                    ui.element("div").classes(head)
                ui.label(item.title).classes(head)
            question = item.question
            cell = base + (" bg-grey-2" if n % 2 else " bg-white")
            n += 1
            done = sum(1 for c in copies if scores[c].status[item.key] in ("done", "auto"))
            ui.label(item.label).classes(cell + " whitespace-nowrap font-bold")

            def save(item=item, field=None, value=None):
                current = next(i for i in g.items(db()) if i.key == item.key)
                g.set_item_params(db(), current, value if field == "max" else current.max,
                                  value if field == "weight" else current.weight)
                total_label.set_text(f"Total weight (without bonus): "
                                     f"{sum(i.weight for i in g.items(db()) if not i.bonus):g}")
            dense = "dense borderless hide-bottom-space"
            with ui.element("div").classes(cell):
                ui.number(value=item.max, min=0.5, step=0.5,
                          on_change=lambda e, item=item: e.value and save(item, "max", e.value)
                          ).classes("w-12").props(dense)
            with ui.element("div").classes(cell):
                ui.number(value=item.weight, min=0, step=0.5,
                          on_change=lambda e, item=item: e.value is not None and save(item, "weight", e.value)
                          ).classes("w-12").props(dense)
            ui.label("✅" if copies and done == len(copies) else f"{done} / {len(copies)}"
                     ).classes(cell + " whitespace-nowrap")
            with ui.element("div").classes(cell):
                progress_labels[item.key] = ui.label().classes("whitespace-nowrap")
            with ui.element("div").classes(cell):
                grade = ui.button("Grade", on_click=lambda item=item: ui.navigate.to(f"/grade?item={item.key}")
                                  ).props("flat dense size=sm")
                if why:
                    grade.disable()
                    grade.tooltip(why)
            with ui.element("div").classes(cell.replace("flex items-center", "py-0.5")):
                if not sub and item.title:
                    ui.label(item.title).classes("inline font-bold mr-2")
                ui.label(item.description.replace("`", "")).classes("inline text-grey-8")

    update_progress()


# -- identification --------------------------------------------------------------

def id_image(copy: int) -> str | None:
    """Crop of the identification block of page 1 (made once, kept in the work folder)."""
    path = CTX.work / "gui" / "id" / f"c{copy:03d}.png"
    if not path.exists():
        page1 = g.page_image(db(), copy, 1)
        if page1 is None:
            return None
        write_png(path, id_crop(read_png(page1), CTX.layout, 150))
    return media(path)


@ui.page("/ident")
def ident_page() -> None:
    header("Identification")
    if not need_work():
        return
    store = db()
    students = g.students(store)
    # without a class list: each student typed in, from what the model read (or from the scan)
    listed = g.has_class_list(store)

    def confirm_clear() -> None:
        n = 0
        store = db()
        for s in store.db.execute("SELECT * FROM sheets WHERE status = 'proposed' AND clear = 1").fetchall():
            if not sheet_note(store, s):   # not proposed for another sheet too
                g.confirm_student(db(), s["copy"], s["identifier"])
                n += 1
        ui.notify(f"{n} clear proposals confirmed")
        sheet_list.refresh()

    with ui.row().classes("items-center gap-4"):
        if listed:
            ui.label("Check each name against the proposed student, then confirm. Sheets needing attention come "
                     "first.")
            ui.button("Confirm all clear proposals", icon="done_all", on_click=confirm_clear).props("outline")
        else:
            ui.label("No class list: type each student's name as written, starting from what the model read (the "
                     "ID only if the student wrote one), then confirm.").classes("text-orange-9")
        show_confirmed = ui.switch("Show confirmed", value=False, on_change=lambda: sheet_list.refresh())

    options = {s["identifier"]: f"{s['last_name']}, {s['first_name']}  ({s['identifier']})" for s in students}
    shown: set[int] = set()   # confirmed sheets opened in full (Show)

    def confirmed_row(store, copy: int, s) -> None:
        """A confirmed sheet in one line: the student, Show (the full card) and Undo."""
        who = g.student(store, s["identifier"]) if s["identifier"] else None
        name = f"{who['last_name']}, {who['first_name']}" if who else "?"
        ident = g.shown_identifier(who["identifier"]) if who else ""
        with ui.card().classes("w-full py-1"):
            with ui.row().classes("w-full items-center gap-3 no-wrap"):
                ui.icon("check_circle", color="positive", size="sm")
                ui.label(f"Copy {copy}").classes("font-bold")
                ui.label(name + (f"  ({ident})" if ident else "")).classes("grow")
                ui.button("Show", icon="expand_more",
                          on_click=lambda: (shown.add(copy), sheet_list.refresh())).props("flat dense")
                ui.button("Undo", on_click=lambda: undo(copy)).props("flat dense")

    @ui.refreshable
    def sheet_list() -> None:
        store = db()
        # why a sheet needs a look (unreadable, unclear match, same student as another sheet): first
        notes = {c: sheet_note(store, g.sheet(store, c)) for c in store.copies()}
        copies = sorted(notes, key=lambda c: (not notes[c], c))
        # students already confirmed on a sheet are not offered for the others
        taken = {r["identifier"]: r["copy"] for r in store.db.execute(
            "SELECT copy, identifier FROM sheets WHERE status = 'confirmed' AND identifier IS NOT NULL")}
        for copy in copies:
            s = g.sheet(store, copy)
            status = s["status"] if s else "unidentified"
            if status == "confirmed" and not show_confirmed.value:
                continue
            if status == "confirmed" and copy not in shown:
                confirmed_row(store, copy, s)
                continue
            with ui.card().classes("w-full"):
                with ui.row().classes("w-full items-start gap-6 no-wrap"):
                    src = id_image(copy)
                    if src:
                        ui.image(src).classes("w-[640px] border")
                    else:
                        ui.label("page 1 missing").classes("w-[640px] text-negative")
                    with ui.column().classes("gap-1"):
                        with ui.row().classes("items-center gap-2"):
                            ui.label(f"Copy {copy}").classes("text-lg font-bold")
                            ui.badge(status, color=ID_COLOR.get(status, "grey"))
                            if status == "confirmed":
                                ui.button("Hide", icon="expand_less", on_click=lambda copy=copy: (
                                    shown.discard(copy), sheet_list.refresh())).props("flat dense")
                        if notes[copy]:
                            ui.label(notes[copy]).classes("text-sm text-orange-9")
                        reading = store.db.execute("SELECT * FROM id_readings WHERE id = ?",
                                                   (s["reading_id"],)).fetchone() if s and s["reading_id"] else None
                        if reading:
                            ui.label(f"Read: {reading['first_name']} {reading['last_name']} · {reading['identifier']}"
                                     ).classes("text-sm text-grey-8")
                        if not listed:
                            typed_student(store, copy, s, reading, status)
                            continue
                        cands = g.candidates(store, copy)
                        free = lambda identifier: taken.get(identifier, copy) == copy
                        cand_opts = {c["identifier"]: f"{c['last_name']}, {c['first_name']}  (distance {c['distance']:.2f})"
                                     for c in cands if free(c["identifier"])}
                        current = s["identifier"] if s and s["identifier"] else None
                        if current and current not in cand_opts and current not in options:
                            current = None
                        select = ui.select({**cand_opts, **{k: v for k, v in options.items()
                                                            if k not in cand_opts and free(k)}},
                                           value=current if current and free(current) else None, with_input=True,
                                           label="Student").classes("w-[28rem]")
                        with ui.row():
                            ui.button("Confirm", icon="check", on_click=lambda copy=copy, select=select:
                                      confirm(copy, select.value)).props("color=positive")
                            if status == "confirmed":
                                ui.button("Undo", on_click=lambda copy=copy: undo(copy)).props("flat")

    def typed_student(store, copy: int, s, reading, status: str) -> None:
        """Without a class list: first name, last name and ID to type, filled with the confirmed
        student or what the model read; the other readings as suggestions."""
        who = g.student(store, s["identifier"]) if s and s["identifier"] else None
        # suggestions while typing: what the model read on any sheet, and the students typed in
        names = {f: sorted({r[f] for r in store.db.execute(f"SELECT {f} FROM id_readings WHERE ok = 1 "
                                                             f"UNION SELECT {f} FROM students") if r[f]
                            and not r[f].startswith(g.NO_ID)})
                 for f in ("first_name", "last_name", "identifier")}
        start = ({"first_name": who["first_name"], "last_name": who["last_name"],
                  "identifier": g.shown_identifier(who["identifier"])} if who else
                 {f: reading[f] or "" for f in ("first_name", "last_name", "identifier")} if reading else {})
        fields = {f: ui.input(label, value=start.get(f, ""), autocomplete=names[f]).classes("w-[28rem]")
                  for f, label in (("first_name", "First name"), ("last_name", "Last name"),
                                   ("identifier", "ID (optional)"))}
        others = store.db.execute("""SELECT DISTINCT first_name, last_name, identifier FROM id_readings
                                     WHERE copy = ? AND ok = 1 ORDER BY id DESC""", (copy,)).fetchall()
        for r in others:
            values = {f: r[f] or "" for f in fields}
            if any(values.values()) and values != {f: fields[f].value for f in fields}:
                ui.button(f"Use: {values['first_name']} {values['last_name']} · {values['identifier']}",
                          on_click=lambda values=values: [fields[f].set_value(v) for f, v in values.items()]) \
                    .props("flat dense no-caps").classes("text-sm")
        with ui.row():
            ui.button("Confirm", icon="check", on_click=lambda: confirm_typed(
                copy, *(fields[f].value or "" for f in ("first_name", "last_name", "identifier")))) \
                .props("color=positive")
            if status == "confirmed":
                ui.button("Undo", on_click=lambda: undo(copy)).props("flat")

    def confirm_typed(copy: int, first_name: str, last_name: str, identifier: str) -> None:
        try:
            g.confirm_typed_student(db(), copy, first_name, last_name, identifier)
        except ValueError as e:
            ui.notify(str(e), type="warning")
            return
        shown.discard(copy)   # back to one line
        sheet_list.refresh()

    def confirm(copy: int, identifier: str | None) -> None:
        if not identifier:
            ui.notify("Choose a student first")
            return
        g.confirm_student(db(), copy, identifier)
        shown.discard(copy)   # back to one line
        sheet_list.refresh()

    def undo(copy: int) -> None:
        g.unconfirm_student(db(), copy)
        sheet_list.refresh()

    sheet_list()


# -- flags -----------------------------------------------------------------------

HEAD_MM, FOOT_MM = 75, 30   # header (name) and footer (QR code, copy number) shown in the page dialog


def page_crops(row) -> tuple[str, str] | None:
    """Header and footer of an aligned scanned page, as images for the dialog."""
    path = CTX.work / row["image"]
    if not row["aligned"] or not path.exists():
        return None
    img = read_png(path)
    w, h = CTX.layout.width, CTX.layout.height
    out = CTX.work / "gui" / "assign"
    head, foot = out / f"p{row['id']:04d}_head.png", out / f"p{row['id']:04d}_foot.png"
    write_png(head, crop_mm(img, 0, 0, w, HEAD_MM))
    write_png(foot, crop_mm(img, 0, h - FOOT_MM, w, FOOT_MM))
    return media(head), media(foot)


def footer_note(reading: str | None) -> str:
    """What the model read on the footer of a page not recognised (pages.footer)."""
    if reading is None:
        return "Footer not read by the model yet."
    if not reading:
        return "The model found no copy and page on the footer."
    copy, page = reading.split("/")
    return f"The model read on the footer: copy {copy}, page {page} (suggested below)."


def read_now(copy: int | None) -> None:
    """Read a copy at once (bubbles, answer crops) after one of its pages changed in Flags, with
    the bubble thresholds of the print calibration recorded in the snapshot, as Read does."""
    if copy is None:
        return
    snap = snapshot.current(exam_folder_of(CTX.work))
    thresholds = snapshot.info(snap).get("print", {}).get("bubbles") if snap else None
    read_copy(db(), CTX.layout, copy, thresholds)


def read_note(copy: int, page: int) -> str:
    """What the confirmation says about reading a page just filed under (copy, page)."""
    return f"Copy {copy} read again." + (" Its student is identified at the next Read (Scan and read)."
                                         if page == 1 else "")


def assign_dialog(page_id: int, done) -> None:
    """Say which copy and page a scanned page is, or leave it out. `done()` after saving."""
    store = db()
    row = g.scanned_page(store, page_id)
    n_pages = CTX.layout.n_pages
    file = Path(row["file"])
    suggested = g.suggest_assignment(store, page_id, n_pages)
    with ui.dialog() as dialog, ui.card().classes("w-full max-w-5xl"):
        ui.label("Which copy and page is this?").classes("text-lg font-bold")
        flags = store.db.execute("SELECT message FROM flags WHERE page_id = ?", (page_id,)).fetchall()
        for f in flags:
            ui.label(f["message"]).classes("text-sm text-orange-9")
        with ui.row().classes("items-center gap-2"):
            ui.label(f"Page {row['idx'] + 1} of {file.name}").classes("text-sm")
            ui.button("Open the scan file", icon="open_in_new",
                      on_click=lambda: open_path(file) if file.exists() else ui.notify(
                          f"{file} is no longer there", type="warning")).props("flat dense")
        crops = page_crops(row)
        if crops:
            ui.label("Header (the student's name)").classes("text-xs text-grey-8")
            ui.image(crops[0]).classes("w-full border")
            ui.label("Footer (QR code; copy and page printed in the middle)").classes("text-xs text-grey-8")
            ui.image(crops[1]).classes("w-full border")
            if has_footer(CTX.layout):
                with ui.row().classes("items-center gap-2"):
                    read_label = ui.label(footer_note(row["footer"])).classes("text-sm")
                    read_button = ui.button("Read the footer", icon="smart_toy",
                                            on_click=lambda: read_again()).props("flat dense")
        else:
            ui.label("The page has no corner markers, so it can't be aligned and read: it can only be ignored. "
                     "If it is a page of the exam, scan it again (open the scan file to see it).").classes("text-sm")

        async def read_again() -> None:
            """The model reads the footer again; what it finds goes into Copy and Page."""
            job = claim_model("footer", f"page {row['idx'] + 1} of {file.name}", 1)
            if not job:
                return
            read_button.props("loading")
            try:
                image = footer_crop(read_png(CTX.work / row["image"]), CTX.layout)
                raw, _ = await run.io_bound(ollama("ident").chat_image, CTX.settings["ident_model"], FOOTER_PROMPT,
                                            image, FOOTER_SCHEMA)
                found = parse(raw, n_pages)
                save_footer(db(), page_id, found)
                job["done"] = 1
                read_label.set_text(footer_note(f"{found[0]}/{found[1]}" if found else ""))
                if found and found[0] in choices:
                    ignore.set_value(False)
                    copy.set_value(found[0])
                    page.set_value(found[1])
            except OllamaError as e:
                job["error"] = "model not available"
                ui.notify(f"Model not available: {e}", type="negative")
            finally:
                job["running"] = False
                read_button.props(remove="loading")

        ignore = ui.checkbox("Ignore this page (not part of the exam, or a scan to discard)",
                             # the choice saved, if any; a page not aligned (no crops) suggested ignored
                             value=row["status"] == "ignored" or (not crops and row["copy"] is None))
        with ui.column().classes("gap-1 w-full").bind_visibility_from(ignore, "value", backward=lambda v: not v):
            choices = g.copy_choices(store)
            with ui.row().classes("items-center gap-4"):
                # by student (type to search a name), the copy number in front
                copy = ui.select(choices, label="Copy (student)", with_input=True,
                                 value=suggested[0] if suggested and suggested[0] in choices else None
                                 ).classes("w-96")
                page = ui.select(list(range(1, n_pages + 1)), label="Page",
                                 value=suggested[1] if suggested else None).classes("w-32")
            missing = g.missing_pages(store)
            if missing:
                ui.label("Missing pages: " + ", ".join(f"copy {c} page {p}" for c, p in missing[:20])
                         + (" ..." if len(missing) > 20 else "")).classes("text-xs text-grey-8")

            @ui.refreshable
            def about() -> None:
                if not copy.value:
                    return
                c = int(copy.value)
                ui.label(g.copy_summary(db(), c, n_pages)).classes("text-sm")
                taken = db().db.execute("""SELECT 1 FROM pages WHERE copy = ? AND page = ? AND id != ?
                                           AND status != 'ignored'""", (c, page.value, page_id)).fetchone()
                if taken:
                    ui.label(f"Copy {c} page {page.value} already has a scan: both will be flagged as duplicates "
                             "until you ignore one.").classes("text-sm text-orange-9")
            about()
            copy.on_value_change(about.refresh)
            page.on_value_change(about.refresh)

        def save() -> None:
            s = db()
            if ignore.value:
                s.ignore_page(page_id)
                what = "ignored"
            else:
                if not copy.value or not page.value:
                    ui.notify("Choose the copy and the page", type="warning")
                    return
                if s.db.execute("SELECT status FROM pages WHERE id = ?", (page_id,)).fetchone()["status"] == "ignored":
                    s.ignore_page(page_id, False)
                s.set_page(page_id, int(copy.value), int(page.value), assigned="manual")
                what = f"filed as copy {int(copy.value)} page {page.value}"
            s.recompute_page_flags(n_pages)
            if not ignore.value:   # used at once: no Read needed
                read_now(int(copy.value))
                what += ". " + read_note(int(copy.value), int(page.value))
            # before closing: the closed dialog is deleted, and the notification needs its context
            ui.notify(f"Page {what}", type="positive", multi_line=True)
            dialog.close()
            done()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancel", on_click=dialog.close).props("flat")
            ui.button("Save", icon="save", on_click=save).props("color=primary")
    open_once(dialog)


# name and one-line explanation of each kind of flag (omr/store.py, recompute_page_flags)
FLAG_INFO = {
    "unrecognised": ("Unrecognised page", "a scanned page that couldn't be matched to a copy and page"),
    "duplicate": ("Duplicate page", "a page of a copy scanned more than once: keep one scan"),
    "missing-page": ("Missing page", "a page of a copy with no scan: find it and scan it"),
    "scan-problem": ("Scan problem", "the page could only be straightened approximately: answers may be cut off; "
                                     "scan it again (the better scan is used)"),
}


@ui.page("/flags")
def flags_page() -> None:
    header("Flags")
    if not need_work():
        return
    ui.label("Problems with the scanned pages. A flag to resolve stays open until its cause is gone or you resolve "
             "it; resolved flags stay listed, in green, and can be changed. Warnings go away only with a new scan "
             "of the page.").classes("text-grey-7")
    n_pages = CTX.layout.n_pages

    def changed(message: str, dialog) -> None:
        """After a change in a dialog: flags recomputed, the message shown (before closing: the
        closed dialog is deleted, and the notification needs its context), the list redrawn."""
        db().recompute_page_flags(n_pages)
        ui.notify(message, type="positive", multi_line=True)
        dialog.close()
        flag_list.refresh()

    def open_scan(flag) -> None:
        """The page opened in the system's viewer."""
        row = db().db.execute("SELECT image FROM pages WHERE id = ?", (flag["page_id"],)).fetchone()
        if not row or not row["image"] or not (CTX.work / row["image"]).exists():
            ui.notify("No image of this page")
            return
        open_path(CTX.work / row["image"])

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
                        ui.button("Open", icon="open_in_new",
                                  on_click=lambda r=r: open_path(CTX.work / r["image"])).props("flat dense")

            scan_rows()
            with ui.row().classes("w-full justify-end gap-2"):
                ui.button("Cancel", on_click=dialog.close).props("flat")
                ui.button("Confirm", icon="check", on_click=lambda: keep(
                    next(r for r in scans if r["id"] == chosen["id"]), dialog)).props("color=primary")
        open_once(dialog)

    def keep(r, dialog) -> None:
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
        with ui.card().classes("w-full max-w-5xl"):
            with ui.row().classes("items-center w-full no-wrap gap-3"):
                if f["resolved"]:
                    ui.icon("check_circle", color="positive", size="sm")
                elif warning:
                    ui.icon("error", color="orange", size="sm")
                else:
                    ui.icon("cancel", color="negative", size="sm")
                with ui.column().classes("grow gap-0"):
                    ui.label(f"{name}: {explanation}").classes("font-bold" if not f["resolved"] else "")
                    ui.label(f["message"]).classes("text-sm text-grey-8")
                if f["page_id"] and f["kind"] in ("unrecognised", "scan-problem"):
                    ui.button("Open", icon="open_in_new", on_click=lambda: open_scan(f)).props("flat dense")
                if not warning:
                    ui.button("Resolve", icon="build", on_click=lambda: resolve(f)).props("flat dense")

    @ui.refreshable
    def flag_list() -> None:
        flags = db().flags()
        to_resolve = [f for f in flags if f["kind"] not in WARNINGS]
        warnings = [f for f in flags if f["kind"] in WARNINGS]
        ui.label("To resolve").classes("text-lg font-bold mt-2")
        if not any(not f["resolved"] for f in to_resolve):
            ui.label("No open flags.").classes("text-positive")
        for f in to_resolve:
            flag_card(f)
        ui.label("Warnings").classes("text-lg font-bold mt-4")
        if warnings:
            ui.label("To clear one, scan the page again and put the new file in the scans folder, next to the "
                     "others (don't remove the old scan files), then run Read in Scan and read.").classes(
                "text-sm text-grey-7")
        else:
            ui.label("No warnings.").classes("text-positive")
        for f in warnings:
            flag_card(f)

    flag_list()


# -- grading ---------------------------------------------------------------------

ROW_MAX_MM = 100   # Grading, one row per answer area (blanks): images longer than this scaled down


@dataclass
class View:
    """An image shown for an answer: an answer crop, or the bubbles of a multiple-choice item."""
    image: Path
    page: int
    x: float
    y: float
    w: float
    h: float
    n: int  # answer area number (0 for bubbles)
    sketch: bool = False   # a sketch area: a drawing, commented from its image, not transcribed

    def to_page(self, px: float, py: float) -> tuple[float, float]:
        return self.x + px / PX_PER_MM, self.y + py / PX_PER_MM

    def to_px(self, x: float, y: float) -> tuple[float, float]:
        return (x - self.x) * PX_PER_MM, (y - self.y) * PX_PER_MM


def item_pages(item: g.Item) -> list[int]:
    """The pages with the item's answer space."""
    return sorted({b.page for b in CTX.layout.boxes if (b.question, b.part) == (item.question, item.part)
                   and b.kind in ("answer-area", "choice", "multichoice")})


def scanned(store, copy: int, item: g.Item) -> bool:
    """A page with the item's answer is scanned for this copy (read or not)."""
    images = store.page_images()
    return any((copy, p) in images for p in item_pages(item))


def views_of(copy: int, item: g.Item) -> list[View]:
    store = db()
    views = [View(CTX.work / c["image"], c["page"], c["x"], c["y"], c["w"], c["h"], c["n"], bool(c["sketch"]))
             for c in g.crops_of(store, copy, item)]
    if views:
        return views
    bubbles = store.db.execute("SELECT * FROM bubbles WHERE copy = ? AND question = ? AND part = ?",
                               (copy, item.question, item.part)).fetchall()
    if not bubbles:
        return []
    page = bubbles[0]["page"]
    x0 = 18.0
    y0 = min(b["y"] for b in bubbles) - 5
    x1 = CTX.layout.width - 18
    y1 = max(b["y"] + b["h"] for b in bubbles) + 4
    path = CTX.work / "gui" / "mc" / f"q{item.key}" / f"c{copy:03d}.png"
    if not path.exists():
        aligned = g.page_image(store, copy, page)
        if aligned is None:
            return []
        write_png(path, crop_mm(read_png(aligned), x0, y0, x1 - x0, y1 - y0))
    return [View(path, page, x0, y0, x1 - x0, y1 - y0, 0)]


def zero_overlay(view: View) -> str:
    """0 points: a written answer struck through line by line, a sketch crossed out; multiple
    choice (the bubbles, n = 0): only "0 points" written at the right."""
    w, h = view.w * PX_PER_MM, view.h * PX_PER_MM
    stroke = 'stroke="#d00" stroke-width="6"'
    if view.n == 0:
        return (f'<text x="{w - 20}" y="{h / 2 + 18}" fill="#d00" font-size="50" font-weight="bold" '
                f'text-anchor="end">0 points</text>')
    if view.sketch:
        return f'<path d="M0,0 L{w},{h} M0,{h} L{w},0" {stroke} />'
    n = max(1, round(view.h / LINE_GAP_MM))
    return "".join(f'<line x1="0" y1="{(k + 0.5) * h / n:.0f}" x2="{w}" y2="{(k + 0.5) * h / n:.0f}" {stroke} />'
                   for k in range(n))


def svg_overlay(view: View, marks: list, comments: list) -> str:
    out = []
    if any(m["kind"] == g.ZERO for m in marks):
        out.append(zero_overlay(view))
    for m in marks:
        if m["page"] != view.page or m["kind"] == g.ZERO:   # 0 points: drawn above, over the whole answer
            continue
        cx, cy = view.to_px(m["x"], m["y"])
        if not (0 <= cx <= view.w * PX_PER_MM and 0 <= cy <= view.h * PX_PER_MM):
            continue
        if m["kind"] == "X":
            d = 1.8 * PX_PER_MM
            out.append(f'<path d="M{cx - d},{cy - d} L{cx + d},{cy + d} M{cx - d},{cy + d} L{cx + d},{cy - d}" '
                       f'stroke="#d00" stroke-width="7" />')
        elif m["kind"] == "~":
            out.append(f'<text x="{cx}" y="{cy + 20}" fill="#d00" font-size="90" font-weight="bold" '
                       f'text-anchor="middle">~</text>')
    for i, c in enumerate(comments, 1):
        if c["page"] != view.page:
            continue
        cx, cy = view.to_px(c["x"], c["y"])
        # numbered marker, with the start of the comment beside it (the overlay gets no
        # mouse events, so no hover text: clicks must reach the image to edit or erase)
        short = c["text"] if len(c["text"]) <= 60 else c["text"][:59] + "…"
        out.append(f'<circle cx="{cx}" cy="{cy}" r="22" fill="#f90" stroke="#d00" stroke-width="3" />'
                   f'<text x="{cx}" y="{cy + 11}" font-size="32" text-anchor="middle" fill="#000">{i}</text>'
                   f'<text x="{cx + 32}" y="{cy + 10}" font-size="30" fill="#b45309" stroke="#fff" stroke-width="6" '
                   f'paint-order="stroke">{html.escape(short)}</text>')
    return "".join(out)


@ui.page("/grade")
def grade_page(item: str = "", copy: int = 0) -> None:
    header("Grading")
    if not need_work():
        return
    store = db()
    items = g.items(store)
    if not items:
        ui.label("No items: run Read (Scan and read) first.").classes("text-negative")
        return
    why = g.grading_blocked(store)
    if why:   # a link or bookmark to /grade while the tab is greyed
        flags = bool(g.open_flags(store))
        with ui.row().classes("items-center gap-2"):
            ui.icon("cancel", color="negative")
            ui.label(f"{why}: grading opens once that is done.")
            ui.link("Go to Flags" if flags else "Go to Identification", "/flags" if flags else "/ident")
        return
    client = ui.context.client
    state = {"item": next((i for i in items if i.key == item), items[0]), "copy": copy or None,
             "tool": "X", "only_todo": False, "names": False}

    def item_copies() -> list[int]:
        store = db()
        out = []
        for c in store.copies():
            st = g.answer_status(store, c, state["item"])
            # every copy is shown, even with the page missing from the scan (nothing to grade there)
            to_grade = st in ("todo", "started") or (st == "absent" and scanned(store, c, state["item"]))
            if state["only_todo"] and not to_grade:
                continue
            out.append(c)
        return out

    def go(delta: int) -> None:
        before = (state["copy"], state["item"].key)
        cs = item_copies()
        if not cs:
            state["copy"] = None
        elif state["copy"] not in cs:
            state["copy"] = cs[0]
        else:
            state["copy"] = cs[max(0, min(len(cs) - 1, cs.index(state["copy"]) + delta))]
        moved = (state["copy"], state["item"].key) != before
        if delta and not moved:   # ← on the first copy, → on the last: nothing to redraw
            return
        answer.refresh()
        if moved:
            # the answer images fade in (not the controls around them); the page's client: the
            # element that called (the Done switch) may be gone with the refresh
            client.run_javascript(f"document.querySelectorAll('.omr-answer-image').forEach(e => e.animate("
                                  f"[{{opacity: 0}}, {{opacity: 1}}], {{duration: {FADE_MS}, easing: 'ease-out'}}))")

    def set_item(key: str) -> None:
        state["item"] = next(i for i in g.items(db()) if i.key == key)
        state["copy"] = None
        info.refresh()
        go(0)

    def open_page(copy: int, page: int) -> None:
        pdf = g.page_pdf(db(), copy, page, CTX.work / "gui" / "pages" / f"c{copy:03d}-p{page:02d}.pdf")
        if pdf is None:
            ui.notify(f"Copy {copy} page {page} wasn't scanned", type="warning")
        else:
            open_path(pdf)

    def set_zero(on: bool) -> None:
        """The 0 points button (or `0`): pressed, red, until clicked again."""
        if state["copy"] is None:
            return
        ui.run_javascript("document.activeElement && document.activeElement.blur()")
        g.set_zero(db(), state["copy"], state["item"], on)
        answer.refresh()

    async def set_done(done: bool) -> None:
        """The Done switch (or `d`): marked done, the next answer opens if the footer's
        setting says so, after a short pause that shows the switch on."""
        if state["copy"] is None:
            return
        # a switch clicked keeps the focus, and would toggle again on Enter
        ui.run_javascript("document.activeElement && document.activeElement.blur()")
        g.set_done(db(), state["copy"], state["item"], done)
        if not done or not CTX.settings["auto_next"]:
            answer.refresh()
            return
        # not redrawn during the pause: the switch, seen on, is the element this handler runs in;
        # the status badge shows done at once too
        state["badge"].set_text("done")
        state["badge"].props(f"color={STATUS_COLOR['done']}")
        shown = (state["copy"], state["item"].key)
        await asyncio.sleep(DONE_DELAY)
        # meanwhile another answer was opened, or Done switched off again: stay
        if (state["copy"], state["item"].key) != shown or \
                g.answer_status(db(), state["copy"], state["item"]) != "done":
            return
        cs = item_copies()
        if state["only_todo"]:
            go(0)
        elif state["copy"] in cs and cs.index(state["copy"]) < len(cs) - 1:
            go(1)
        else:
            answer.refresh()

    def step_item(delta: int) -> None:
        keys = [i.key for i in items]
        k = keys.index(state["item"].key) + delta
        if 0 <= k < len(keys):
            selector.set_value(keys[k])   # its on_change switches the item

    # top bar: item, filters, tools
    with ui.row().classes("items-center gap-4 w-full"):
        with ui.row().classes("items-center gap-0 no-wrap"):
            ui.button(icon="keyboard_arrow_up", on_click=lambda: step_item(-1)).props("flat dense").tooltip("Previous item (↑)")
            selector = ui.select({i.key: f"{i.label}  {i.caption}" for i in items}, value=state["item"].key,
                                 label="Item", on_change=lambda e: set_item(e.value)).classes("w-80")
            ui.button(icon="keyboard_arrow_down", on_click=lambda: step_item(1)).props("flat dense").tooltip("Next item (↓)")
        ui.switch("Only answers to grade", value=False,
                  on_change=lambda e: (state.update(only_todo=e.value), go(0)))
        ui.switch("Show names", value=False, on_change=lambda e: (state.update(names=e.value), answer.refresh()))
        tool = ui.toggle(TOOLS, value="X", on_change=lambda e: state.update(tool=e.value))
        ui.label("Press H to show keyboard shortcuts").classes(
            "text-xs text-primary underline cursor-pointer").on("click", lambda: shortcuts_dialog())

    @ui.refreshable
    def info() -> None:
        it = state["item"]
        with ui.expansion(f"{it.label}: question and solution   (max {it.max:g} errors, weight {it.weight:g})",
                          value=False).classes("w-full bg-grey-1").props("switch-toggle-side"):   # arrow first
            with ui.row().classes("w-full no-wrap gap-6"):
                ui.markdown(question_markdown(it)).classes("w-1/2 text-sm")
                ui.markdown(f"**Solution**\n\n{it.solution or '_no solution_'}").classes("w-1/2 text-sm text-red-9")
            # multiple choice: nothing written to transcribe, so nothing to comment either;
            # sketches only: nothing to transcribe, but a comment from the image
            with ui.row().classes("items-center gap-2 w-full") as for_all:
                for_all.set_visibility(g.has_written_answers(db(), it))
                ui.label("For all students:").classes("text-sm")
                buttons = []
                if g.has_text_areas(db(), it):
                    buttons.append(ui.button("Transcribe", icon="subject",
                                             on_click=lambda: start_job("transcribe", [it], it.label)
                                             ).props("outline dense"))
                buttons.append(ui.button("Comment", icon="auto_awesome",
                                         on_click=lambda: start_job("comment", [it], it.label)).props("outline dense"))
                model_buttons(buttons)

    on_job_end(lambda: answer.refresh())

    info()

    @ui.refreshable
    def answer() -> None:
        store = db()
        it = state["item"]
        cs = item_copies()
        state["done_switch"] = None   # set below, if this answer can be graded
        if state["copy"] not in cs:
            state["copy"] = cs[0] if cs else None
        copy = state["copy"]
        if copy is None:
            ui.label("No answers to show for this item." + (" All graded." if state["only_todo"] else ""))
        if copy is None:
            return
        if not scanned(store, copy, it):   # nothing to grade
            with ui.row().classes("items-center gap-3 w-full"):
                ui.button(icon="arrow_back", on_click=lambda: go(-1)).props("flat dense")
                ui.label(f"Copy {copy}   ({cs.index(copy) + 1} / {len(cs)})").classes("text-lg font-bold")
                ui.button(icon="arrow_forward", on_click=lambda: go(1)).props("flat dense")
            ui.label("The answer should be on a page that is missing from the scan.").classes("text-negative")
            return
        if not views_of(copy, it):   # scanned but not read yet (e.g. filed in Flags): read it now
            read_now(copy)
        score = g.sheet_score(store, copy, [it])
        status = score.status[it.key]
        marks = g.marks_of(store, copy, it)
        comments = g.comments_of(store, copy, it)
        sh = g.sheet(store, copy)
        st = g.student(store, sh["identifier"]) if sh and state["names"] else None
        views = views_of(copy, it)
        with ui.row().classes("items-center gap-3 w-full"):
            ui.button(icon="arrow_back", on_click=lambda: go(-1)).props("flat dense")
            ui.label(f"Copy {copy}   ({cs.index(copy) + 1} / {len(cs)})").classes("text-lg font-bold")
            ui.button(icon="arrow_forward", on_click=lambda: go(1)).props("flat dense")
            if st:
                ui.label(f"{st['first_name']} {st['last_name']}").classes("text-grey-8")
            state["badge"] = ui.badge(status, color=STATUS_COLOR.get(status, "grey"))
            ui.label(f"errors {score.errors[it.key]:g} / {it.max:g}  →  {score.items[it.key]:.2f} / {it.weight:g} pts"
                     ).classes("text-lg text-red-9")
            pages = sorted({v.page for v in views}) or item_pages(it)
            for page in pages:
                ui.button("Open page" if len(pages) == 1 else f"Open page {page}",
                          icon="open_in_new", on_click=lambda page=page: open_page(copy, page)) \
                    .props("flat dense").tooltip("The whole page as scanned, in your PDF viewer")
            zero = g.is_zero(store, copy, it)
            ui.button("0 points", icon="block", on_click=lambda: set_zero(not zero)) \
                .props("unelevated color=negative" if zero else "outline color=grey-8") \
                .tooltip("No points for this answer: struck through (0)")
            state["done_switch"] = ui.switch("Done", value=status == "done", on_change=lambda e: set_done(e.value)) \
                .props("color=positive").tooltip("This answer is graded (Enter or d)")
        if not views:
            ui.label("The answer couldn't be cut out of the scan: open the page to grade it.") \
                .classes("text-negative")
        # multiple choice read unclearly: no automatic marks, the corrector decides
        warning = g.answer_warning(store, copy, it)
        if warning:
            with ui.row().classes("items-center gap-2"):
                ui.icon("warning", color="negative")
                ui.label(warning).classes("text-negative font-bold")
        unclear = [c for c in cs if c != copy and g.answer_warning(store, c, it)]
        if unclear:
            with ui.row().classes("items-center gap-1"):
                ui.label("Also to check:").classes("text-sm text-negative")
                for c in unclear:
                    ui.button(f"copy {c}", on_click=lambda c=c: (state.update(copy=c), answer.refresh())) \
                        .props("flat dense no-caps color=negative")

        rows = row_mode(it, views)
        buttons: list = []
        px_per_mm = DISPLAY[CTX.settings["display"]]
        # one row per area: the images in a column of one width, the longer ones scaled down to fit
        column_mm = min(max(v.w for v in views), ROW_MAX_MM) if rows else None
        for view in views:
            def on_click(e: events.MouseEventArguments, view=view) -> None:
                x, y = view.to_page(e.image_x, e.image_y)
                if state["tool"] in ("X", "~"):
                    g.add_mark(db(), copy, it, view.page, x, y, state["tool"])
                    answer.refresh()
                elif state["tool"] == "comment":
                    near = [c for c in g.comments_of(db(), copy, it)
                            if c["page"] == view.page and abs(c["x"] - x) + abs(c["y"] - y) < 6]
                    # on an existing comment: edit it; elsewhere: a new one
                    comment_dialog(copy, it, view, x, y, near[0] if near else None)
                else:
                    erase_near(copy, it, view.page, x, y)
            prompt, solution = it.areas[view.n - 1] if rows else ("", "")
            with ui.row().classes("w-full no-wrap gap-4 items-start" + (" border-b pb-1" if rows else "")):
                if rows:
                    ui.markdown(prompt or "_(no text)_").classes("w-64 shrink-0 text-sm")
                with ui.element("div").classes("shrink-0" if rows else "min-w-0").style(
                        f"width: {column_mm * px_per_mm:.0f}px" if rows else "max-width: 100%"):
                    ui.interactive_image(media(view.image), content=svg_overlay(view, marks, comments),
                                         on_mouse=on_click, events=["click"], cross="red", sanitize=False
                                         ).classes("omr-answer-image border cursor-crosshair").style(
                                             f"width: {min(view.w, column_mm or view.w) * px_per_mm:.0f}px; "
                                             "max-width: 100%")
                if view.n:
                    if rows:
                        ui.markdown(solution or "_no solution_").classes("w-48 shrink-0 text-sm text-red-9")
                    tbox = None
                    if not view.sketch:   # a drawing: commented from its image, not transcribed
                        with ui.column().classes("w-72 shrink-0 gap-1"):
                            ui.label("Transcription (model, may be wrong: editable)").classes("text-xs text-grey-7")
                            # corrected by hand: Comment then comments on the corrected text
                            tbox = ui.textarea(value=g.transcription(store, copy, it, view.n) or "",
                                               on_change=lambda e, view=view: g.edit_transcription(
                                                   db(), copy, it, view.n, e.value or "")
                                               ).classes("w-full text-sm font-mono").props("outlined dense autogrow")
                            buttons.append(ui.button("Transcribe", icon="subject",
                                                     on_click=lambda view=view: transcribe_one(copy, it, view)
                                                     ).props("flat dense"))
                    with ui.column().classes("w-72 shrink-0 gap-1"):
                        ui.label("Comment (placed with the comment tool)").classes("text-xs text-grey-7")
                        box = ui.textarea(value=g.draft(store, copy, it, view.n)["text"],
                                          on_change=lambda e, view=view: g.set_draft(db(), copy, it, view.n,
                                                                                    e.value or "")
                                          ).classes("w-full text-sm").props("outlined dense autogrow")
                        gen = ui.button("Comment", icon="auto_awesome").props("flat dense")
                        buttons.append(gen)
                    gen.on_click(lambda view=view, box=box, tbox=tbox, gen=gen:
                                 auto_generate(copy, it, view, box, tbox, gen))
        model_buttons(buttons)

    def erase_near(copy: int, it: g.Item, page: int, x: float, y: float) -> None:
        store = db()
        near = [(abs(m["x"] - x) + abs(m["y"] - y), "mark", m["id"]) for m in g.marks_of(store, copy, it)
                if m["page"] == page]
        near += [(abs(c["x"] - x) + abs(c["y"] - y), "comment", c["id"]) for c in g.comments_of(store, copy, it)
                 if c["page"] == page]
        near = [n for n in near if n[0] < 6]
        if not near:
            ui.notify("Nothing to erase here", timeout=800)
            return
        _, kind, ident = min(near)
        (g.delete_mark if kind == "mark" else g.delete_comment)(store, ident)
        answer.refresh()

    def comment_dialog(copy: int, it: g.Item, view: View, x: float, y: float, existing=None) -> None:
        draft = g.draft(db(), copy, it, view.n) if view.n else {"text": "", "model": None, "raw": None}
        with ui.dialog() as dialog, ui.card().classes("w-[40rem]"):
            ui.label(f"Comment on {it.label}, copy {copy}").classes("font-bold")
            text = ui.textarea(value=existing["text"] if existing else draft["text"]
                               ).classes("w-full").props("autofocus")
            mode = ui.toggle({"inline": "inline (on the page)", "numbered": "numbered [n] + feedback sheet"},
                             value=existing["mode"] if existing else it.comment_mode)
            library = g.comment_library(db(), it)
            if library:
                ui.label("Saved comments for this item:").classes("text-xs text-grey-7")
                with ui.row().classes("gap-1"):
                    for t in library[:12]:
                        ui.chip(t[:60] + ("…" if len(t) > 60 else ""), on_click=lambda t=t: text.set_value(t)
                                ).props("clickable outline")

            def add(save: bool) -> None:
                """Add the comment to this answer; `save` also keeps it in the saved comments."""
                if not text.value.strip():
                    ui.notify("Empty comment")
                    return
                if existing:
                    g.update_comment(db(), existing["id"], text.value, mode.value)
                else:
                    # still the generated text (maybe edited): record the model and its raw output
                    sug = (draft["model"], draft["raw"]) if draft["model"] else None
                    g.add_comment(db(), copy, it, view.page, x, y, text.value, mode.value, suggestion=sug, save=save)
                    if view.n:
                        g.set_draft(db(), copy, it, view.n, "")
                dialog.close()
                answer.refresh()

            with ui.row().classes("items-center w-full"):
                ui.space()
                ui.button("Cancel", on_click=dialog.close).props("flat")
                if existing:
                    ui.button("Update", on_click=lambda: add(False)).props("color=primary")
                else:
                    ui.button("Add", on_click=lambda: add(False)).props("outline color=primary")
                    ui.button("Add and save", on_click=lambda: add(True)).props("color=primary")
        open_once(dialog)

    async def auto_generate(copy: int, it: g.Item, view: View, box, tbox, button) -> None:
        """Comment from the local model, written into the comment box: on the text of the
        transcription box, or, if that is empty, on a transcription made now; a sketch (no
        transcription box) from its image."""
        job = claim_model("comment", f"{it.label}, copy {copy}", 1)
        if not job:
            return
        button.props("loading")
        try:
            if tbox is None:
                sug, _ = await generate_comment(copy, it, view)
            else:
                text = (tbox.value or "").strip()
                sug, answer_text = await generate_comment(
                    copy, it, view, text or await transcription_of(copy, it, view, again=True))
                tbox.set_value(answer_text)
            box.set_value(sug)
            job["done"] = 1
        except OllamaTimeout as e:
            job["error"] = "timed out"
            ui.notify(f"The model timed out: {e} (timeouts in Settings)", type="warning")
        except (OllamaError, ValueError) as e:
            job["error"] = "model not available"
            ui.notify(f"Model not available: {e}", type="negative")
        finally:
            job["running"] = False
            button.props(remove="loading")

    async def transcribe_one(copy: int, it: g.Item, view: View) -> None:
        job = claim_model("transcribe", f"{it.label}, copy {copy}", 1)
        if not job:
            return
        try:
            await transcription_of(copy, it, view, again=True)
            job["done"] = 1
        except OllamaTimeout as e:
            job["error"] = "timed out"
            ui.notify(f"Transcription timed out: {e} (timeout in Settings)", type="warning")
        except OllamaError as e:
            job["error"] = "model not available"
            ui.notify(f"Model not available: {e}", type="negative")
        finally:
            job["running"] = False
        answer.refresh()

    def shortcuts_dialog() -> None:
        with ui.dialog() as dialog, ui.card():
            ui.label("Keyboard shortcuts").classes("text-lg font-bold")
            with ui.grid(columns=2).classes("gap-x-6 gap-y-1"):
                for keys, what in SHORTCUTS:
                    ui.label(keys).classes("font-mono font-bold")
                    ui.label(what)
            ui.label("Not while typing in a comment or transcription box.").classes("text-xs text-grey-7")
            ui.button("Close", on_click=dialog.close).props("flat")
        # the shortcuts are off while the list is shown (Esc or Close closes it)
        state["shortcuts_open"] = True
        dialog.on_value_change(lambda e: state.update(shortcuts_open=e.value))
        open_once(dialog)

    async def on_key(e: events.KeyEventArguments) -> None:
        if not e.action.keydown or state.get("shortcuts_open"):
            return
        key = str(e.key.name if hasattr(e.key, "name") else e.key)
        if e.modifiers.ctrl or e.modifiers.meta or e.modifiers.alt:
            return   # the browser's own shortcuts (copy, reload...)
        elif key in ("h", "H"):
            shortcuts_dialog()
        elif key in ("ArrowDown", "ArrowUp"):
            step_item(1 if key == "ArrowDown" else -1)
        elif key in TOOL_KEYS:
            tool.set_value(TOOL_KEYS[key])
        elif key == "0" and state["copy"] is not None:
            set_zero(not g.is_zero(db(), state["copy"], state["item"]))
        elif (key == "d" or e.key.enter) and state.get("done_switch"):
            # (ignored while typing in a comment or transcription box: ui.keyboard's default)
            # through the switch: it changes on screen first, then its handler (set_done) runs
            switch = state["done_switch"]
            switch.set_value(not switch.value)
        elif key in ("ArrowRight", "n"):
            go(1)
        elif key in ("ArrowLeft", "p"):
            go(-1)

    ui.keyboard(on_key=on_key)
    # ↑/↓ change the question here: they must not also scroll the page (except in a text box);
    # buttons don't keep the focus after a click
    ui.add_body_html("""<script>document.addEventListener('keydown', e => {
      if ((e.key === 'ArrowUp' || e.key === 'ArrowDown') && !e.ctrlKey && !e.metaKey && !e.altKey
          && !['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target.tagName) && !e.target.isContentEditable)
        e.preventDefault();
    });
    // a clicked button gives the focus back, so the shortcuts work at once (they skip focused buttons)
    document.addEventListener('click', e => {
      const b = e.target.closest('button');
      if (b) setTimeout(() => b.blur(), 0);
    });</script>""")
    answer()
    settings_footer(on_display=answer.refresh, grading=True)


def question_markdown(it: g.Item) -> str:
    """**Title**, then the question text without the title it starts with."""
    text = it.text
    if it.title and text.startswith(it.title):
        text = text[len(it.title):].lstrip(". ").lstrip()
    return (f"**{it.title}**\n\n" if it.title else "") + (text or "_no text_")


def row_mode(it: g.Item, views: list) -> bool:
    """A list of blanks (e.g. one per line of an enumerate): prompt | answer | solution on one row."""
    return len(it.areas) > 1 and [v.n for v in views] == list(range(1, len(it.areas) + 1))


async def transcription_of(copy: int, it: g.Item, view: View, again: bool = False) -> str:
    """Transcription of one answer area, made now (with the chosen model and image quality) if missing."""
    t = None if again else g.transcription(db(), copy, it, view.n)
    if t is None:
        model = CTX.settings["transcribe_model"]
        t, seconds, version = await run.io_bound(transcribe, ollama("transcribe"), model,
                                                 read_png(view.image), QUALITY[CTX.settings["quality"]])
        g.save_transcription(db(), copy, it, view.n, t, model, version, seconds)
    return t


async def generate_comment(copy: int, it: g.Item, view: View, answer_text: str | None = None) -> tuple[str, str]:
    """Comment from the local model for one answer area, saved in its comment box:
    (comment, transcription it was based on). On `answer_text` if given, else on the saved
    transcription (made now if missing). A sketch: from its image, with the transcription
    model and image size (a vision model), and the comment settings otherwise."""
    if view.sketch:
        model = CTX.settings["transcribe_model"]
        sug, _ = await run.io_bound(suggest_sketch_comment, ollama("comment"), model, it, read_png(view.image),
                                    QUALITY[CTX.settings["quality"]])
        g.set_draft(db(), copy, it, view.n, sug, suggestion=(model, sug))
        return sug, ""
    if answer_text is None:
        answer_text = await transcription_of(copy, it, view)
    target = it
    if row_mode(it, views_of(copy, it)):
        # one blank of a list: the model sees that line and its own solution
        prompt, solution = it.areas[view.n - 1]
        target = replace(it, text=f"{it.text}\n\nThis answer is for: {prompt}", solution=solution)
    model = CTX.settings["comment_model"]
    sug, _ = await run.io_bound(suggest_comment, ollama("comment"), model, target, answer_text)
    g.set_draft(db(), copy, it, view.n, sug, suggestion=(model, sug))
    return sug, answer_text


def start_job(what: str, items: list[g.Item], label: str) -> None:
    """Background model job over every student's answers to `items`: "transcribe" the
    answers not transcribed yet, or "comment" (fill the comment box of) the answers
    not commented yet. One job at a time; it can be cancelled between two answers."""
    job = claim_model(what, label, batch=True)
    if not job:
        return

    def todo() -> list:
        store = db()
        out = []
        for it in items:
            for c in store.copies():
                if not g.crops_of(store, c, it):     # multiple choice, missing page
                    continue
                if what == "comment" and g.is_commented(store, c, it):
                    continue
                out += [(c, it, v) for v in views_of(c, it)
                        if what == "comment" or (not v.sketch and g.transcription(store, c, it, v.n) is None)]
        return out

    async def work() -> None:
        try:
            answers = await run.io_bound(todo)
            job["total"] = len(answers)
            for c, it, v in answers:
                if job["cancel"]:
                    break
                try:
                    if what == "transcribe":
                        await transcription_of(c, it, v)
                    elif not g.draft(db(), c, it, v.n)["text"]:
                        await generate_comment(c, it, v)
                except OllamaTimeout:
                    job["timeouts"] += 1   # model too slow: skipped (run again, or raise the timeout)
                job["done"] += 1
        except (OllamaError, ValueError) as e:
            job["error"] = str(e)
        finally:
            job["running"] = False
    background_tasks.create(work())


def settings_select(key: str, label: str, on_change=None) -> ui.select:
    """Selector of a remembered setting with fixed choices (display, quality; omr/gui/settings.py)."""
    def change(value) -> None:
        if not value or CTX.settings[key] == value:
            return
        CTX.settings[key] = value
        settings.save(CTX.settings)
        if on_change:
            on_change()
    return ui.select(list(settings.CHOICES[key]), value=CTX.settings[key], label=label,
                     on_change=lambda e: change(e.value)).props("dense")


def settings_footer(on_display, grading: bool = False) -> None:
    """Footer with the image display size (the model settings are in Settings); in
    grading, whether marking an answer done opens the next one."""
    def auto_next(value: bool) -> None:
        CTX.settings["auto_next"] = value
        settings.save(CTX.settings)
    with ui.footer().classes("bg-grey-2 text-black items-center gap-6 py-1"):
        settings_select("display", "Image size", on_display).classes("w-32")
        if grading:
            ui.checkbox("Open the next answer when done", value=CTX.settings["auto_next"],
                        on_change=lambda e: auto_next(e.value))


# -- results ---------------------------------------------------------------------

@ui.page("/results")
def results_page() -> None:
    header("Results")
    if not need_work():
        return
    store = db()
    why = g.ident_blocked(store)
    if why:   # a link or bookmark to /results while the tab is greyed
        with ui.row().classes("items-center gap-2"):
            ui.icon("cancel", color="negative")
            ui.label(f"{why}: results open once that is done.")
            ui.link("Go to Identification", "/ident")
        return
    items = g.items(store)
    copies = store.copies()
    scores = {c: g.sheet_score(store, c, items) for c in copies}
    sheets = {c: g.sheet(store, c) for c in copies}
    out = exam_folder_of(CTX.work) / EXPORT   # with exam.toml and the exam copies PDF

    async def do_export() -> None:
        n = ui.notification("Exporting...", spinner=True, timeout=None)
        folder = exam_folder_of(CTX.work)

        def work():
            summary = export_all(Store(CTX.work), out, CTX.layout, id_label(folder))
            # the results also go into the snapshot, next to the exam as printed (never changed)
            snap = snapshot.add_results(folder, CTX.work, summary.scores, summary.pdfs) \
                if snapshot.current(folder) else None
            return summary, snap
        try:
            summary, snap = await run.io_bound(work)
        finally:
            n.dismiss()
        with ui.dialog() as dialog, ui.card().classes("max-w-3xl"):
            ui.label(f"Exported to {out}").classes("font-bold")
            ui.label(f"{summary.scores.name} and {len(summary.pdfs)} annotated PDFs (folder {CORRECTION_PDF})")
            ui.label(f"Results added to {snap.name} (archive it with the scans)" if snap else
                     "No snapshot of the exam in this folder: the results are only in export/").classes("text-sm")
            if summary.warnings:
                ui.label(f"Warnings ({len(summary.warnings)}):").classes("text-orange-9 mt-2")
                with ui.scroll_area().classes("h-64 w-full"):
                    for w in summary.warnings:
                        ui.label(w).classes("text-sm")
            with ui.row().classes("w-full"):
                ui.button("Open export folder", icon="folder_open", on_click=lambda: open_path(out)).props("flat")
                ui.space()
                ui.button("Close", on_click=dialog.close)
        open_once(dialog)

    why = g.export_blocked(store)
    with ui.row().classes("items-center gap-4"):
        export_button = ui.button("Export scores and annotated PDFs", icon="download", on_click=do_export)
        if why:
            export_button.disable()
            export_button.tooltip(why)
        ui.button("Open export folder", icon="folder_open",
                  on_click=lambda: open_path(out) if out.exists() else ui.notify("Nothing exported yet")
                  ).props("outline")
    ui.label(f"To {out}: the scores (CSV, for the gradebook) and one annotated PDF per student.") \
        .classes("text-sm text-grey-7")
    if why:
        with ui.row().classes("items-center gap-2"):
            ui.icon("cancel", color="negative")
            ui.label(f"{why}: the export opens once that is done.").classes("text-sm")

    ui.label("Sheets").classes("text-xl mt-6")
    rows = []
    for c in copies:
        s = sheets[c]
        st = g.student(store, s["identifier"]) if s else None
        rows.append({"copy": c, "student": f"{st['last_name']}, {st['first_name']}" if st else "",
                     "identification": s["status"] if s else "unidentified",
                     "score": f"{scores[c].percent:.1f}%", "to_grade": scores[c].to_grade})
    ui.table(columns=[{"name": k, "label": k.replace("_", " ").title(), "field": k, "sortable": True, "align": "left"}
                      for k in ("copy", "student", "identification", "score", "to_grade")],
             rows=rows, row_key="copy", pagination=50).classes("w-full max-w-4xl").props("dense flat bordered")


# -- settings --------------------------------------------------------------------

@ui.page("/settings")
def settings_page() -> None:
    """The local models: one group per use, each with its model, timeout and longest
    answer; remembered in the user config file and used everywhere in the app (the
    printer and scanner calibration is a section of its own: calibration.py)."""
    settings_header()
    try:
        installed = sorted(ollama().models())
        problem = ""
    except OllamaError as e:
        installed, problem = [], str(e)

    def save(key: str, value) -> None:
        if value is None or (value == "" and key != "ident_model2") or CTX.settings[key] == value:
            return
        CTX.settings[key] = value
        settings.save(CTX.settings)

    def model(key: str, label: str, none: bool = False) -> None:
        # the installed models (ollama list); a remembered one that is missing stays shown
        options = {m: m for m in installed}
        current = CTX.settings[key]
        if current and current not in options:
            options[current] = f"{current} (not installed)"
        if none:
            options = {"": "(none)"} | options
        ui.select(options, value=current, label=label, on_change=lambda e: save(key, e.value)).classes("w-80")

    def number(key: str, label: str, suffix: str, low: int, high: int) -> None:
        ui.number(label, value=CTX.settings[key], min=low, max=high, step=1, format="%d", suffix=suffix,
                  on_change=lambda e: e.value and save(key, max(low, min(high, int(e.value))))).classes("w-48")

    def use_root(value: str) -> None:
        value = (value or "").strip()
        if value and not Path(value).expanduser().is_dir():
            ui.notify(f"Not a folder: {value}", type="negative")
            return
        CTX.settings["exams_root"] = value
        settings.save(CTX.settings)
        ui.notify(f"Exams root folder: {value or Path.home()}")

    with ui.card().classes("w-full max-w-4xl"):
        ui.label("Exams root folder").classes("text-lg font-bold")
        ui.label("Where the file and folder dialogs start when nothing else is known (e.g. the folder that "
                 "holds your exams' working folders). Empty: your home folder.").classes("text-sm text-grey-8")
        with ui.row().classes("items-center gap-2 w-full no-wrap"):
            root = ui.input("Exams root folder", value=CTX.settings["exams_root"],
                            placeholder=str(Path.home())).classes("grow")
            ui.button("Browse", icon="folder_open", on_click=lambda: pick_path(
                root.value, lambda p: (root.set_value(p), use_root(p)))).props("outline")
            ui.button("Use", icon="check", on_click=lambda: use_root(root.value))

    if problem:
        with ui.row().classes("items-center gap-2 no-wrap"):
            ui.icon("warning", color="orange")
            ui.label(f"{problem}. The model lists are empty until Ollama runs.").classes("text-orange-9")
    groups = (
        ("Answer transcription", "Reads the handwriting of written answers (Grading, Overview).", "transcribe"),
        ("Comment suggestions", "Writes a comment from the transcription and the solution "
                                "(text only, no image). For sketch comments the model and the image size are "
                                "taken from the transcription settings (a vision model, sent the drawing).",
         "comment"),
        ("Student identification", "Reads the name boxes of page 1 (Read, in Scan and read). The second "
                                   "model reads again the sheets the first can't match to the class list.",
         "ident"))
    for title, text, use in groups:
        with ui.card().classes("w-full max-w-4xl"):
            ui.label(title).classes("text-lg font-bold")
            ui.label(text).classes("text-sm text-grey-8")
            with ui.row().classes("items-center gap-4"):
                if use == "ident":
                    model("ident_model", "Model")
                    model("ident_model2", "Second model", none=True)
                else:
                    model(f"{use}_model", "Model")
                if use == "transcribe":
                    # original, 1/2, 1/3: the answer images are shrunk before they are sent to the model
                    settings_select("quality", "Image size for the model").classes("w-48")
                if use == "comment":
                    # the model's temperature: 0 the same comment at each click, up to 1 more varied
                    with ui.column().classes("gap-0 w-56"):
                        ui.label("Variety").classes("text-xs text-grey-7")
                        ui.slider(min=0, max=1, step=0.1, value=CTX.settings["comment_variety"],
                                  on_change=lambda e: save("comment_variety", round(float(e.value), 1))
                                  ).props("label")
                        ui.label("0 = none · 0.7 = some · 1 = more").classes("text-xs text-grey-7")
                number(f"{use}_timeout", "Timeout", "s", 1, 3600)
                number(f"{use}_tokens", "Max answer length", "tokens", 16, 32768)
    ui.label(f"Saved in {settings.path()}").classes("text-xs text-grey-7")


# -- start -----------------------------------------------------------------------

def setup(work: Path | None = None, model: str | None = None, ollama_url: str = "http://127.0.0.1:11434") -> None:
    """Point the app at a work folder (also used by the GUI tests); without one, the
    remembered exam folder is loaded if its scans were processed. `model`, when
    given, replaces the remembered transcription model for this session."""
    CTX.settings = settings.load()
    if model:
        CTX.settings["transcribe_model"] = model
    CTX.ollama_url = ollama_url
    CTX.job = None
    _local.store = None
    Ollama(ollama_url)  # refuses a non-local address before starting
    from .scanread import register   # Scan and read page (it uses this module)
    register()
    if CTX.settings["exam_dir"] and not Path(CTX.settings["exam_dir"]).is_dir():
        clear_exam_dir()   # the remembered working folder is gone (deleted, moved): start new
    if work is None and CTX.settings["exam_dir"]:
        snapshot.restore_results(Path(CTX.settings["exam_dir"]))   # build/ deleted: the last export's store
        work = read_dir(Path(CTX.settings["exam_dir"]))
    CTX.work = CTX.layout = None
    CTX.problem = ""
    if work is not None and results_db(work).exists():
        load_work(work)   # a problem doesn't stop the app: Scan and read shows it
