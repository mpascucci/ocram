"""Exam correction section (blue) of the app (main.py; plan/4-gui.md), omr correct-gui. Also the
state shared by the sections: the settings, the working folder, the local model.

Screens: scan and read (working folder, what it holds, parts 2-3) in scanread.py;
overview (progress, item error budget/weight, model over all answers), identification
(confirm the proposed student of each sheet), flags (page and bubble problems),
grading by question (marks, comments, transcription and comment suggestions
from the local model), results (export, sheet scores), settings (shared by the sections: the
local models, their timeouts and answer lengths, the display).
"""

import asyncio
import base64
import colorsys
import functools
import html
import json
import math
import re
import statistics
import threading
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from statistics import NormalDist
from types import SimpleNamespace

import cv2
from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, Response
from nicegui import app, background_tasks, events, run, ui
from nicegui.element import Element

from .. import grades, grading as g, stats
from ..align import PX_PER_MM, crop_mm
from ..crops import GAP_PAD_Y_MM
from ..assist import raw_suggestion, suggest_comment, suggest_sketch_comment, transcribe
from .. import snapshot
from ..roster import DEFAULT_LABEL
from ..examfolder import CORRECTION_PDF, EXPORT, config, exam_folder_of, read_dir, results_db, \
    save_config
from ..export import EXPORT_KEYS, FORMATS, export_all, layout_of
from ..read import identify_again, read_copy
from ..footer import PROMPT as FOOTER_PROMPT, SCHEMA as FOOTER_SCHEMA, footer_crop, has_footer, parse, save_footer
from ..ident import id_crop, is_clear, is_perfect, match_percent, sheet_note
from ..layout import Layout
from ..ollama import Ollama, OllamaCancelled, OllamaError, OllamaTimeout, abort_all, vision_models
from ..scanio import read_png, write_png
from ..store import WARNINGS, Store
from . import settings, tablet, theme
from .tablet import tablet_button
from .common import STEP, check_folder, home_button, open_once, open_path, pick_path, settings_button
from .settings import DISPLAY, QUALITY

ID_COLOR = {"confirmed": "positive", "proposed": "orange", "unidentified": "negative"}
# no points for the whole answer (blank or entirely wrong): the 0 points button, next to Done
TOOLS = {"X": "X  (1 error)", "~": "~  (½ error)", "comment": "Comment", "note": "Note", "erase": "Erase"}
# the Note tool's icon: a sticky note with the number badge of a numbered comment on top (an image: it keeps its colours)
NOTE_ICON = ("img:data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'>"
             "<path fill='%23757575' d='M17 6H4.99C3.89 6 3 6.9 3 8l.01 11c0 1.1.89 2 1.99 2h8l6-6V8c0-1.1-.9-2-2-2z"
             "M7 11h10v2H7zm5 5H7v-2h5zm2 3.5V15h5.5z'/>"
             "<circle cx='17' cy='6' r='5.5' fill='%23ff9900' stroke='%23dd0000' stroke-width='1'/>"
             "<text x='17' y='9' font-size='8' font-family='sans-serif' font-weight='bold' text-anchor='middle' "
             "fill='black'>1</text></svg>")
# on a tablet: short labels and icons (label, icon); the pen opens the handwriting dialog. Then, at
# the right, the tools that only look: the finger does nothing (a tap to look, not to mark), zoom
# opens the answer in a dialog
# (stamp: the stylus writes an X or a ~ directly on the answer: 1 stroke ~, 2 strokes X)
TOUCH_TOOLS = {"X": ("X", None), "~": ("~", None), "stamp": ("", "gesture"), "comment": ("", "comment"), "note": ("", NOTE_ICON),
               "pen": ("", "draw"), "erase": ("", "sym_o_ink_eraser")}
LOOK_TOOLS = {"finger": ("", "touch_app"), "zoom": ("", "zoom_in")}
TOOL_KEYS = {"1": "X", "x": "X", "2": "~", "m": "comment", "e": "erase"}
RECENT_COMMENTS: list[str] = []   # the comments used since the app started, latest first (not saved)
ZOOM_START = 1.5   # the zoom tool opens the answer at this times the dialog's width
ERASE_RADIUS_MM = 6.0   # the eraser takes the marks and comments within this distance of the tap (shown as a disk)
STAMP_MIN_MM, STAMP_MAX_MM = 2.0, 30.0   # the writing's size on the page: smaller is a speck, larger isn't a stamp


def stamp_kind(strokes: int, width_mm: float, height_mm: float) -> str | None:
    """What the Stamp pen wrote: one stroke a ~, two an X; None for another count or a size out of range."""
    if not STAMP_MIN_MM <= max(width_mm, height_mm) <= STAMP_MAX_MM:
        return None
    return {1: "~", 2: "X"}.get(strokes)


# the grader's handle on an inline comment: a pin whose tip is its hot point (its top left, where a tap
# edits or erases it); drawn on the screen only, never in the annotated PDF
# on screen only, never in the annotated PDFs (the zigzag, the pins, the eraser): blue, not the marks' red
SCREEN_ONLY = theme.BLUE
PIN_PATH = ("M0,0 C-4,-10 -11,-16 -11,-25 a11,11 0 1 1 22,0 C11,-16 4,-10 0,0 Z")
LINE_GAP_MM = 9   # omr.typ's line-gap: a written answer of one line is struck through at 0 points, of more crossed out
FADE_MS = 250     # a new answer fades in
# the grading page's shortcuts, as listed by H (not while typing in a text box)
SHORTCUTS = [("1 or x", "X tool: one error"), ("2", "~ tool: half an error"), ("m", "comment tool"),
             ("e", "erase tool"), ("z", "undo the last mark or handwriting"), ("0", "0 points on / off"), ("d", "manual score on / off"), ("Enter or c", "Confirm on / off"),
             ("→ or n", "next answer"), ("← or p", "previous answer"),
             ("↓", "next question, same copy"), ("↑", "previous question, same copy"),
             ("Enter", "next question to grade (once this one is fully confirmed)"),
             ("v", "compare view on / off"), ("h", "this list")]
# answers are shown at a fixed scale (settings.DISPLAY, pixels per mm), not stretched
# to the page width, so that handwriting has the same size in every image


class IconToggle(ui.toggle):
    """A toggle whose options may have an icon: {value: (label, icon or None)}. NiceGUI rebuilds
    the options at every update, so the icons are added each time."""
    def __init__(self, options: dict, **kwargs) -> None:
        self._icons = [icon for _, icon in options.values()]
        super().__init__({value: label for value, (label, _) in options.items()}, **kwargs)

    def _update_options(self) -> None:
        super()._update_options()
        self._props["options"] = [{**option, "icon": icon} if icon else option
                                  for option, icon in zip(self._props["options"], self._icons)]


class ToggleButton(ui.button):
    """An on/off button, an icon and a short label, filled when on: a switch on the tablet (the
    footer). `value`, `set_value` and `on_change` (given e.value) as a switch has them."""
    def __init__(self, icon: str, label: str, value: bool, on_change: Callable, tip: str = "") -> None:
        super().__init__(label, icon=icon, on_click=lambda: self.set_value(not self.value))
        self._on_change, self.value = on_change, value
        self.props("rounded no-caps size=md padding='4px 10px'")
        self._look()
        if tip:
            self.tooltip(tip)

    def _look(self) -> None:
        self.props(remove="flat unelevated").props("unelevated color=primary" if self.value else "flat color=grey-8")

    def set_value(self, value: bool) -> None:
        if value == self.value:
            return
        self.value = value
        self._look()
        self._on_change(SimpleNamespace(value=value))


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


FOLDERS = {"generate": "generate_dir", "correct": "correct_dir"}   # each section's working folder (gui.toml)


def exam_dir(section: str) -> Path | None:
    """The working folder remembered by a section ("generate" or "correct"), if it still exists."""
    d = CTX.settings.get(FOLDERS[section], "")
    return Path(d) if d and Path(d).is_dir() else None


def choose_exam_dir(value: str, section: str) -> Path | None:
    """The working folder chosen in a section ("generate" or "correct"; each remembers its own):
    checked, remembered, and in correction its results store loaded if its scans were read.
    None, with a notice, if it can't be used."""
    folder = Path(value).expanduser()
    result = check_folder(folder)
    if isinstance(result, str):
        ui.notify(result, type="negative", multi_line=True)
        return None
    for w in result:
        ui.notify(w, type="warning", multi_line=True, timeout=10000)
    CTX.settings[FOLDERS[section]] = str(folder)
    settings.save(CTX.settings)
    if section != "correct":
        return folder
    if snapshot.restore_results(folder):   # build/ deleted: the store of the last export
        ui.notify("Results store restored from the snapshot (last export)")
    work = read_dir(folder)
    CTX.work = CTX.layout = None
    CTX.problem = ""
    if results_db(work).exists():
        load_work(work)   # on a problem, CTX.problem: shown in Scan and read
    return folder


def clear_exam_dir(section: str) -> None:
    """No working folder in that section (its Start new; the other keeps its own); no file is touched."""
    CTX.settings[FOLDERS[section]] = ""
    settings.save(CTX.settings)
    if section != "correct":
        return
    CTX.work = CTX.layout = None
    CTX.problem = ""
    CTX.job = None


def need_work() -> bool:
    """For the pages that need the results store: False (and a pointer to Load) without one."""
    if has_work():
        return True
    blocked_card("folder_open", "No exam loaded yet",
                 "Choose the working folder and run Read in Scan and read: its scans have not been processed.",
                 "Go to Scan and read", "/scan")
    return False


def blocked_card(icon: str, title: str, text: str, button: str, url: str) -> None:
    """A page that can't open yet: a centred card saying why, with a button to the step to do."""
    with ui.column().classes("w-full items-center mt-16"), \
            ui.card().classes("w-[26rem] max-w-full items-center text-center gap-2 p-6"):
        ui.icon(icon, size="xl", color="primary")
        ui.label(title).classes("text-lg font-bold")
        ui.label(text).classes("text-grey-8")
        ui.button(button, on_click=lambda: ui.navigate.to(url)).props("icon-right=arrow_forward").classes("mt-2")


def one_line(text: str) -> str:
    """A text on one line: its lines joined by "; " (blank lines and code fences left out)."""
    return "; ".join(line.strip() for line in text.splitlines()
                     if line.strip() and not line.strip().startswith("```"))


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


# grading statistics (omr/stats.py): the page of each event, by the path of the page handling it
STATS_PAGES = {"/ident": "identification", "/flags": "flags", "/grade": "grading", "/overview": "grading",
               "/results": "results", "/export": "results"}


def stats_where() -> tuple[str, str] | None:
    """(device, page) of the request being handled; None outside a page (a background job)."""
    try:
        client = ui.context.client
    except (RuntimeError, AssertionError):   # no slot (a background task), or its element deleted
        return None
    return ("tablet" if tablet.is_tablet(client.request) else "pc",
            STATS_PAGES.get(getattr(client.page, "path", ""), ""))


stats.set_where(stats_where)


def overview_blocked() -> str:
    """Why Overview must wait (flags to resolve), "" if it needn't."""
    n = len(g.open_flags(db())) if has_work() else 0
    return f"{n} flag{'s' * (n > 1)} to resolve first (Flags)" if n else ""


def results_blocked() -> str:
    """Why Results must wait (students to confirm), "" if it needn't."""
    return g.ident_blocked(db()) if has_work() else ""


@ui.refreshable
def tabs(active: str) -> None:
    """The section title and the tabs; before any Read (no results store), only Scan and read;
    Grading only once no flag is left to resolve and every student is confirmed; Results
    only once every student is confirmed; Overview only once no flag is left to resolve."""
    ui.label("Exam Correction").classes("text-lg font-bold")
    why = blocked()
    why_results = results_blocked()
    why_overview = overview_blocked()
    for path, name in (("/scan", "Scan and read"), ("/flags", "Flags"), ("/overview", "Overview"),
                       ("/ident", "Identification"), ("/grade", "Grading"),
                       ("/results", "Results"), ("/export", "Export")):
        if path != "/scan" and not has_work():
            ui.label(name).classes("text-blue-3 cursor-not-allowed").tooltip("Read the scans first (Scan and read)")
            continue
        if path == "/grade" and why:
            ui.label(name).classes("text-blue-3 cursor-not-allowed").tooltip(why)
            continue
        if path == "/overview" and why_overview:
            ui.label(name).classes("text-blue-3 cursor-not-allowed").tooltip(why_overview)
            continue
        if path in ("/results", "/export") and why_results:
            ui.label(name).classes("text-blue-3 cursor-not-allowed").tooltip(why_results)
            continue
        ui.link(name, path).classes("text-white " + ("underline font-bold" if name == active else "no-underline"))


PAUSED: set[str] = set()   # the pages (client ids) paused: Grading's shortcuts are off there


def pause_button() -> None:
    """While the exam's grading statistics are recorded (stats.is_on): Pause, in the header, also
    the sign that they are on. It records a pause and greys the screen; the first click or key
    closes the overlay and records the resume (that click does nothing else): the time between
    counts zero."""
    if not has_work() or not stats.is_on(CTX.work):
        return

    client = ui.context.client

    def pause() -> None:
        stats.record(db(), "pause")
        PAUSED.add(client.id)
        with ui.dialog().props("maximized transition-show=fade transition-hide=fade") as dialog:
            with ui.column().classes("w-full h-full items-center justify-center bg-grey-9 text-white "
                                     "cursor-pointer gap-2") as overlay:
                ui.icon("pause_circle", size="4rem")
                ui.label("Paused").classes("text-3xl font-bold")
                ui.label("Click or press a key to resume.").classes("text-lg")
                ui.label("The time of the pause is not counted in the grading statistics.").classes("text-sm")
            overlay.on("click", dialog.close)
            ui.keyboard(lambda e: dialog.close() if e.action.keydown else None, ignore=[])

        def closed(e) -> None:
            if not e.value:
                stats.record(db(), "resume")
                dialog.delete()
                background_tasks.create(unpause())
        dialog.on_value_change(closed)
        dialog.open()

    async def unpause() -> None:
        """The key that resumed reaches Grading's shortcuts too: they stay off a moment longer."""
        await asyncio.sleep(0.5)
        PAUSED.discard(client.id)

    ui.button("Pause logging stats", icon="pause", on_click=pause).props("flat dense no-caps color=white").mark("pause").tooltip(
        "Grading statistics are recorded for this exam. Pause during a break: its time is not counted.")


def header(active: str, touch: str = "") -> None:
    """`touch`: Grading on a tablet ("tablet": a paired device) or its preview on the PC ("preview"):
    no tabs, Process panel or settings, only Grading (tablet.py)."""
    if touch:
        with ui.header().classes("items-center gap-3 bg-blue-8"):
            ui.icon("tablet_mac", size="sm")
            ui.label("Exam Correction · Grading").classes("text-lg font-bold")
            ui.space()
            pause_button()
            model_indicator()
            if touch == "preview":   # the PC's browser: back to the full page
                ui.button("Leave tablet view", icon="close", on_click=lambda: ui.navigate.to("/grade")) \
                    .props("flat dense no-caps color=white")
        return
    from .scanread import process_panel   # it uses this module
    drawer = process_panel(active)
    with ui.header().classes("items-center gap-4 bg-blue-8"):
        home_button()
        tabs(active)
        seen = {"state": (has_work(), blocked(), results_blocked(), overview_blocked())}

        def check() -> None:   # a Read loads the exam, flags get resolved: the tabs change without reloading
            now = (has_work(), blocked(), results_blocked(), overview_blocked())
            if now != seen["state"]:
                seen["state"] = now
                tabs.refresh()
        ui.timer(1.0, check)
        ui.space()
        pause_button()
        model_indicator()
        ui.button(icon="checklist", on_click=drawer.toggle).props("flat round dense color=white").tooltip("Process")
        if active == "Grading":   # pairing a tablet is about grading
            tablet_button()
        settings_button()


def settings_header() -> None:
    """Settings is shared by the three sections: the home screen's header (dark grey), no tabs."""
    with ui.header().classes("items-center gap-4 bg-grey-9"):
        home_button()
        # back to the page Settings was opened from (any section)
        ui.button(icon="arrow_back", on_click=lambda: ui.run_javascript("history.back()")) \
            .props("flat round dense color=white").tooltip("Back")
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
         "footer": "Reading the footer of", "ident": "Identifying the student of", "convert": "Converting"}


def stop_job() -> None:
    """The chip's Cancel: the job stops (a batch after the answer in progress) and the request in
    flight is aborted (ollama.abort_all), so that the model is free at once."""
    if CTX.job and CTX.job["running"]:
        CTX.job["cancel"] = True
        abort_all()


def model_indicator() -> None:
    """In the header, right of the tab names: a chip with what the local model is doing, the
    same on every tab: a short verb, the count, a small progress bar and Cancel (a job over
    many answers stops after the answer in progress), the whole text as tooltip; once done,
    its outcome until it is hidden or another starts."""
    with ui.row().classes("items-center gap-1 no-wrap rounded-full border border-white px-2") as row:
        spinner = ui.spinner(color="white", size="xs")
        icon = ui.icon("check", size="xs")
        text = ui.label().classes("text-sm text-white")
        bar = ui.linear_progress(value=0, show_value=False, color="white").classes("w-12")
        cancel = ui.button(icon="stop", on_click=stop_job).props("flat dense round color=white size=xs").tooltip("Cancel")
        hide = ui.button(icon="close", on_click=lambda: setattr(CTX, "job", None)
                         ).props("flat dense round color=white size=xs").tooltip("Hide")
        full = ui.tooltip()   # the whole text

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
        bar.set_visibility(job["running"] and job["total"] > 1)
        bar.set_value(job["done"] / job["total"] if job["total"] else 0)
        end = (f" – stopped: {job['error']}" if job["error"] else " – cancelled" if job["cancel"]
               else "" if job["running"] else " – done")
        count = f": {job['done']} / {job['total'] or '…'}" if job["batch"] or job["total"] > 1 else ""
        skipped = f" ({job['timeouts']} timed out, skipped)" if job["timeouts"] else ""
        full.set_text(f"{what}{count}{skipped}{end}")
        # in the chip: the verb and the count while running, then the outcome
        verb = what.split()[0].rstrip(":")
        short = f"{verb} {job['done']}/{job['total'] or '…'}" if count else verb
        outcome = ("warning", "orange", "Stopped") if job["error"] else ("block", "grey-4", "Cancelled") \
            if job["cancel"] else ("check", "white", "Done")
        icon.set_visibility(not job["running"])
        if not job["running"]:
            icon.props(f"name={outcome[0]} color={outcome[1]}")
        text.set_text(short if job["running"] else outcome[2])
        cancel.set_visibility(job["running"] and job is CTX.job and not job["cancel"])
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
    """Call `callback` when a model job over many answers, or an identification, ends."""
    seen = {"job": None}

    def tick() -> None:
        job = CTX.job
        if seen["job"] is not None and (job is not seen["job"] or not job["running"]):
            seen["job"] = None
            callback()
        if job and (job["batch"] or job["what"] == "ident") and job["running"]:
            seen["job"] = job
    ui.timer(1.0, tick)


# -- overview ------------------------------------------------------------------

@ui.page("/overview")
def overview_page() -> None:
    if not has_work():
        ui.navigate.to("/scan")   # the start page until an exam is loaded
        return
    theme.apply("correct")
    header("Overview")
    why = overview_blocked()
    if why:   # a link or bookmark to /overview while the tab is greyed
        blocked_card("flag", "The overview isn't open yet", f"{why}: it opens once they are resolved.",
                     "Go to Flags", "/flags")
        return
    store = db()
    stats.record(store, "shown")
    items = g.items(store)
    copies = store.copies()
    scores = {c: g.sheet_score(store, c, items) for c in copies}
    why = g.grading_blocked(store)

    # a compact table: inputs as small as text, every cell filling its row so the borders line up
    ui.add_css(""".compact .q-field--dense .q-field__control, .compact .q-field--dense .q-field__marginal,
                  .compact .q-field--dense .q-field__native { height: 24px; min-height: 24px; padding: 0; }""")
    # divider rows: sections (orange), questions with parts (blue, then one row
    # per part); a question without parts is one row, with its title before its text.
    # Graded rows alternate white and light gray.
    with_parts = {i.question for i in items if i.part}
    progress_labels: dict[str, tuple] = {}   # item key: (the Transcribed cell's label, its bar)

    def update_progress() -> None:
        """Transcribed cells: a bar of the answers transcribed (– without written answers; hover: the count)."""
        store = db()
        for it in g.items(store):
            if it.key not in progress_labels:
                continue
            total, read, _ = g.model_progress(store, it)
            label, bar = progress_labels[it.key]
            bar.set_value(read / total if total else 0)
            bar.set_visibility(bool(total))
            label.set_text("" if total else "–")   # the bar only; the count is its hover text
            bar.props(f'title="{read} / {total}"' if total else "title=''")

    # while a job runs, its progress shows in the table too
    ui.timer(3.0, lambda: CTX.job and CTX.job["running"] and update_progress())

    def total_text(items: list) -> str:
        return f"Total weight (without bonus): {sum(i.weight for i in items if not i.bonus):g}"
    total: list = []   # the label in the card's title row, updated when a weight changes
    with theme.card("Items", "list_alt",
                    "Points: errors that bring the score to 0. Weight: the item's share of the total. "
                    "Score = (points − errors) / points × weight.",
                    right=lambda: total.append(ui.label(total_text(items)).classes("font-bold"))),             ui.grid().classes("compact items-stretch gap-0 w-full border border-grey-4").style(
                "grid-template-columns: repeat(6, auto) 1fr"):
        # Transcribed: answers transcribed by the local model (or by hand); Graded: a bar of the
        # share graded
        for h in ("Item", "Points", "Weight", "Transcribed", "Graded", "", "Question"):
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

            def save(item=item, field=None, value=None, box=None):
                current = next(i for i in g.items(db()) if i.key == item.key)
                if value == (current.error_budget if field == "error_budget" else current.weight):
                    return

                def apply(rescale: bool = False) -> None:
                    g.set_item_params(db(), current, value if field == "error_budget" else current.error_budget,
                                      value if field == "weight" else current.weight, rescale)
                    total[0].set_text(total_text(g.items(db())))
                if field == "weight":
                    weight_change(current, value, apply, lambda: box.set_value(current.weight))
                else:
                    apply()
            dense = "dense borderless hide-bottom-space"
            with ui.element("div").classes(cell):
                ui.number(value=item.error_budget, min=1, step=1,
                          on_change=lambda e, item=item: e.value and save(item, "error_budget", e.value)
                          ).classes("w-12").props(dense)
            with ui.element("div").classes(cell):
                ui.number(value=item.weight, min=0, step=0.5,
                          on_change=lambda e, item=item: e.value is not None and save(item, "weight", e.value, e.sender)
                          ).classes("w-12").props(dense + " debounce=700")
            with ui.element("div").classes(cell + " gap-2 whitespace-nowrap"):   # a bar like Graded's (none without written answers)
                bar = ui.linear_progress(value=0, show_value=False, size="6px", color="positive").classes("w-16")
                progress_labels[item.key] = (ui.label().classes("whitespace-nowrap"), bar)
            share = done / len(copies) if copies else 0
            with ui.element("div").classes(cell + " gap-2 whitespace-nowrap"):
                ui.linear_progress(value=share, show_value=False, size="6px", color="positive").classes("w-16")
                ui.label(f"{done} / {len(copies)}").classes(" text-positive font-bold" if copies and done == len(copies) else "")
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

    # local model over all items and students, in the background (written answers only)
    with theme.card("Local model", "auto_awesome",
                    "Over every item and student, in the background, written answers only; the progress "
                    "shows in the header and in the Transcribed column."):
        with ui.row().classes("items-center gap-3"):
            buttons = [ui.button("Transcribe all", icon="subject",
                                 on_click=lambda: start_job("transcribe", g.items(db()), "all items")).props("outline"),
                       ui.button("Comment all", icon="auto_awesome",
                                 on_click=lambda: start_job("comment", g.items(db()), "all items")).props("outline")]
            model_buttons(buttons)
    on_job_end(lambda: update_progress())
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
    theme.apply("correct")
    header("Identification")
    if not need_work():
        return
    store = db()
    stats.record(store, "shown")
    students = g.students(store)
    # without a class list: each student typed in, from what the model read (or from the scan)
    listed = g.has_class_list(store)

    def thresholds() -> tuple[int, int]:
        """What a good match is (Settings): the least match in percent, the least gap to the runner-up in points."""
        return CTX.settings["ident_good_min"], CTX.settings["ident_margin_min"]

    def perfect(s) -> bool:
        """A perfect match (Settings): the least match in percent (higher than a good one's), the same gap."""
        return is_perfect(s, CTX.settings["ident_perfect_min"], CTX.settings["ident_margin_min"])

    def confirm_clear() -> None:
        n = 0
        store = db()
        for s in store.db.execute("SELECT * FROM sheets WHERE status = 'proposed'").fetchall():
            if perfect(s) and not sheet_note(store, s, *thresholds()):   # not proposed for another sheet too
                g.confirm_student(db(), s["copy"], s["identifier"])
                n += 1
        ui.notify(f"{n} perfect matches confirmed")
        sheet_list.refresh()

    def set_filter(value: str) -> None:
        """The sheets listed: to confirm, confirmed or all; remembered in the user settings."""
        remember("ident_filter", value)
        sheet_list.refresh()

    options = {s["identifier"]: f"{s['first_name']} {s['last_name']}".upper() + f"  ({s['identifier']})" for s in students}
    shown: set[int] = set()   # confirmed sheets opened in full (Show)

    def match_stars(store, copy: int, s, short: bool = False) -> None:
        """A read-only star bar, 0 to 5 in half stars: how well the sheet's student (the selected one, else the
        best candidate) matches what the model read: 5 identical, 0 nothing in common. With a class list only."""
        cands = g.candidates(store, copy) if listed else []
        if not cands:
            return
        chosen = s["identifier"] if s and s["identifier"] else None
        best = next((c for c in cands if c["identifier"] == chosen), None if chosen else cands[0])
        if best is None:   # a student picked from the whole list, not ranked for this sheet
            return
        ui.rating(value=round((1 - best["distance"]) * 10) / 2, max=5, size="sm", color="amber") \
            .props("readonly icon-half=star_half").mark(f"match-stars-{copy}") \
            .tooltip(f"Match with {best['last_name']}, {best['first_name']}: {match_percent(best['distance'])}%")
        ui.label(f"{match_percent(best['distance'])}%" if short else f"match {match_percent(best['distance'])}%") \
            .classes("text-xs text-grey-7")

    def confirmed_row(store, copy: int, s) -> None:
        """A confirmed sheet in one line: the student, Show (the full card) and Undo."""
        who = g.student(store, s["identifier"]) if s["identifier"] else None
        name = f"{who['first_name']} {who['last_name']}" if who else "?"
        with ui.card().classes("w-full py-1"):
            with ui.row().classes("w-full items-center gap-3 no-wrap"):
                ui.icon("check_circle", color="positive", size="sm")
                ui.label(str(copy)).classes("font-bold")
                match_stars(store, copy, s, short=True)
                ui.label(name).classes("grow")
                ui.button("Show", icon="expand_more",
                          on_click=lambda: (shown.add(copy), sheet_list.refresh())).props("flat dense")

    def group_of(s, note: str) -> str:
        """The group of a sheet: no name read (or page 1 missing), a match to check (unclear, or
        the same student as another sheet; without a class list: a reading to type in), a good
        match, confirmed."""
        status = s["status"] if s else "unidentified"
        if status in ("confirmed", "unidentified"):
            return status
        if listed and not note and is_clear(s, *thresholds()):
            return "perfect" if perfect(s) else "good"
        return "unclear"

    # group: heading, colour; in this order
    groups = {"unidentified": ("Missing identification data", "negative"),
              "unclear": ("Unclear match" if listed else "To type in", "orange"),
              "good": ("Good match", "light-green-8"), "perfect": ("Perfect match", "positive"),
              "confirmed": ("Confirmed", "grey-7")}

    @ui.refreshable
    def sheet_list() -> None:
        store = db()
        # why a sheet needs a look (unreadable, unclear match, same student as another sheet)
        notes = {c: sheet_note(store, g.sheet(store, c), *thresholds()) for c in store.copies()}
        members = {k: [] for k in groups}
        for c in store.copies():
            members[group_of(g.sheet(store, c), notes[c])].append(c)
        # students already confirmed on a sheet are not offered for the others
        taken = {r["identifier"]: r["copy"] for r in store.db.execute(
            "SELECT copy, identifier FROM sheets WHERE status = 'confirmed' AND identifier IS NOT NULL")}
        # the instructions, and the filter with its counts
        shown_filter = CTX.settings["ident_filter"]
        n_confirmed = len(members["confirmed"])
        n_open = len(store.copies()) - n_confirmed
        with ui.row().classes("w-full items-center gap-4"):
            if listed:
                ui.label("Check each name against the proposed student, then confirm. Sheets needing attention "
                         "come first.")
            else:
                ui.label("No class list: type each student's name as written, starting from what the model read "
                         "(the ID only if the student wrote one), then confirm.").classes("text-orange-9")
            ui.space()
            ui.toggle({"to_confirm": f"To confirm ({n_open})", "confirmed": f"Confirmed ({n_confirmed})",
                       "all": "All"}, value=shown_filter, on_change=lambda e: set_filter(e.value)) \
                .props("no-caps dense")
        if shown_filter == "to_confirm" and not n_open:
            ui.label("Every student is confirmed.").classes("text-positive mt-3")
        elif shown_filter == "confirmed" and not n_confirmed:
            ui.label("No sheet confirmed yet.").classes("text-grey-7 mt-3")
        for group, (title, color) in groups.items():
            if not members[group] or (shown_filter == "to_confirm" and group == "confirmed") \
                    or (shown_filter == "confirmed" and group != "confirmed"):
                continue
            with ui.row().classes("items-center gap-3 mt-3"):
                ui.icon("circle", color=color, size="xs")
                ui.label(f"{title} ({len(members[group])})").classes("text-lg font-bold")
                if group == "perfect":
                    ui.button(f"Confirm all {len(members[group])}", icon="done_all", on_click=confirm_clear) \
                        .props("outline color=positive dense").tooltip("Confirm every perfect match")
            # two vertical columns on wide screens (from lg, every group), the sheets dealt
            # in turn (1st left, 2nd right...): a card that opens only moves those below it in its own column
            bp = "lg"
            gap = "gap-2" if group == "confirmed" else "gap-4"
            with ui.element("div").classes(f"w-full flex flex-col {bp}:flex-row {gap} items-start"):
                for column in (members[group][0::2], members[group][1::2]):
                    with ui.column().classes(f"w-full {gap} min-w-0 {bp}:flex-1"):
                        for copy in column:
                            sheet_card(store, copy, notes[copy], taken)

    def big_crop(src: str, copy: int) -> None:
        """The name crop larger, in a dialog (Close or Escape)."""
        with ui.dialog() as dialog, ui.card().classes("gap-2").style("width: 1100px; max-width: 92vw"):
            ui.label(f"Copy {copy}: name and identifier").classes("text-lg font-bold")
            ui.image(src).classes("w-full border")
            with ui.row().classes("w-full justify-end"):
                ui.button("Close", on_click=dialog.close).props("flat")
        open_once(dialog)

    def sheet_card(store, copy: int, note: str, taken: dict) -> None:
        """One sheet: the name crop, what the model read, the student to confirm (a confirmed
        sheet: one line, unless opened with Show)."""
        s = g.sheet(store, copy)
        status = s["status"] if s else "unidentified"
        if status == "confirmed" and copy not in shown:
            confirmed_row(store, copy, s)
            return
        # the name crop on top, what to check and confirm below it
        with ui.card().classes("w-full gap-1"):
            with ui.row().classes("w-full items-center gap-2 no-wrap"):
                ui.label(f"Copy {copy}").classes("text-lg font-bold")
                ui.badge(status, color=ID_COLOR.get(status, "grey"))
                match_stars(store, copy, s)
                if status == "confirmed":
                    ui.space()
                    ui.button("Hide", icon="expand_less", on_click=lambda copy=copy: (
                        shown.discard(copy), sheet_list.refresh())).props("flat dense")
            src = id_image(copy)
            if src:
                ui.image(src).classes("w-full max-w-[640px] border cursor-pointer") \
                    .on("click", lambda src=src, copy=copy: big_crop(src, copy)).tooltip("Click to enlarge")
            else:
                ui.label("page 1 missing").classes("text-negative")
            if note:
                ui.label(note).classes("text-sm text-orange-9")
            reading = store.db.execute("SELECT * FROM id_readings WHERE id = ?",
                                       (s["reading_id"],)).fetchone() if s and s["reading_id"] else None
            if reading:
                ui.label(f"Read: {reading['first_name']} {reading['last_name']} · {reading['identifier']}"
                         ).classes("text-sm text-grey-8")
            if not listed:
                typed_student(store, copy, s, reading, status)
                return
            cands = g.candidates(store, copy)
            free = lambda identifier: taken.get(identifier, copy) == copy
            cand_opts = {c["identifier"]: f"{c['first_name']} {c['last_name']}".upper() + f"  ({match_percent(c['distance'])}%)"
                         for c in cands if free(c["identifier"])}
            current = s["identifier"] if s and s["identifier"] else None
            if current and current not in cand_opts and current not in options:
                current = None
            with ui.row().classes("w-full items-center gap-2 no-wrap"):
                select = ui.select({**cand_opts, **{k: v for k, v in options.items()
                                                    if k not in cand_opts and free(k)}},
                                   value=current if current and free(current) else None, with_input=True,
                                   label="Best Matching student").classes("grow font-bold")
                if cand_opts:   # the best candidate in boldface in the list (a single-quoted JS string, in a double-quoted attribute)
                    best_js = "'" + html.escape(next(iter(cand_opts)).replace("\\", "\\\\").replace("'", "\\'")) + "'"
                    select.add_slot("option", f"""
                      <q-item v-bind="props.itemProps"><q-item-section>
                        <q-item-label :class="props.opt.value === {best_js} ? 'text-bold' : ''">
                          {{{{ props.opt.label }}}}</q-item-label>
                      </q-item-section></q-item>""")
                if status == "confirmed":
                    ui.button("Undo", on_click=lambda copy=copy: undo(copy)).props("flat")
                ui.button("Confirm", icon="check", on_click=lambda copy=copy, select=select:
                          confirm(copy, select.value)).props("color=positive")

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
        fields = {f: ui.input(label, value=start.get(f, ""), autocomplete=names[f]).classes("w-full")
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

    on_job_end(lambda: sheet_list.refresh())   # a first page filed in Flags, identified meanwhile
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
    """What the confirmation says about reading a page just filed under (copy, page); a first
    page: its student is identified at once, by the local model in the background."""
    if page != 1:
        return f"Copy {copy} read again."
    if g.sheet(db(), copy) and g.sheet(db(), copy)["status"] == "confirmed":
        return f"Copy {copy} read again (its student was already confirmed)."
    job = claim_model("ident", f"copy {copy}", 1)
    if not job:
        return f"Copy {copy} read again. Its student is identified at the next Read (Scan and read)."
    background_tasks.create(identify_now(job, copy))
    return f"Copy {copy} read again. Its student is being identified (local model: see the header)."


async def identify_now(job: dict, copy: int) -> None:
    """The identification alone (`read.identify_again`) after `copy`'s first page changed, in a
    thread with its own store connection."""
    work, layout, s = CTX.work, CTX.layout, CTX.settings

    def task() -> None:
        store = Store(work)
        try:
            identify_again(store, layout, [copy], ollama("ident"), s["ident_model"], s["ident_model2"])
        finally:
            store.close()
    try:
        await run.io_bound(task)
        job["done"] = 1
    except OllamaCancelled:
        job["cancel"] = True
    except OllamaTimeout:
        job["error"] = "timed out"
    except (OllamaError, ValueError):
        job["error"] = "model not available"
    finally:
        job["running"] = False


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
            except OllamaCancelled:
                job["cancel"] = True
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
            footer = s.db.execute("SELECT footer FROM pages WHERE id = ?", (page_id,)).fetchone()["footer"]
            if ignore.value:
                s.ignore_page(page_id)
                stats.record(s, "flag", flag_kind="unrecognised", action="ignored", footer=bool(footer))
                what = "ignored"
            else:
                if not copy.value or not page.value:
                    ui.notify("Choose the copy and the page", type="warning")
                    return
                if s.db.execute("SELECT status FROM pages WHERE id = ?", (page_id,)).fetchone()["status"] == "ignored":
                    s.ignore_page(page_id, False)
                s.set_page(page_id, int(copy.value), int(page.value), assigned="manual")
                # as_footer: filed where the model's reading of the footer suggested (the tool's proposal)
                stats.record(s, "flag", flag_kind="unrecognised", action="filed", footer=bool(footer),
                             as_footer=footer == f"{int(copy.value)}/{page.value}")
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


THUMB_PX = 140   # width of the page thumbnails in Flags (shown at half: sharp on high-density screens)


def thumbnail(image: Path) -> str:
    """URL of a small copy of a page image (made once, in the work folder's gui/thumbs/)."""
    rel = image.resolve().relative_to(CTX.work.resolve()).as_posix().replace("/", "_")
    out = CTX.work / "gui" / "thumbs" / rel
    if not out.exists() or out.stat().st_mtime < image.stat().st_mtime:
        img = read_png(image)
        h = round(img.shape[0] * THUMB_PX / img.shape[1])
        write_png(out, cv2.resize(img, (THUMB_PX, h), interpolation=cv2.INTER_AREA))
    return media(out)


@ui.page("/flags")
def flags_page() -> None:
    theme.apply("correct")
    header("Flags")
    if not need_work():
        return
    ui.label("Problems with the scanned pages. A flag to resolve stays open until its cause is gone or you resolve "
             "it; resolved flags stay listed, in green, and can be changed. Warnings go away only with a new scan "
             "of the page.").classes("text-grey-7")
    stats.record(db(), "shown")
    n_pages = CTX.layout.n_pages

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
                        ui.button("Open", icon="open_in_new",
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
        with ui.card().classes("w-full max-w-5xl"):
            with ui.row().classes("items-center w-full no-wrap gap-3"):
                # the page at a glance (blank, upside down...); a click opens it in the system's viewer
                image = flag_image(f)
                if image:
                    ui.image(thumbnail(image)).classes("w-[70px] shrink-0 border cursor-pointer") \
                        .on("click", lambda: open_scan(f)).tooltip("Open the page")
                else:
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

# the pen tool's handwriting (plan/10-tablet.md T3): the canvas at twice the scan resolution, the ink
# red and HAND_PEN_MM wide on the page (about a bold letter of the question text) with Bold, half without;
# the dialog's eraser wider
HAND_PX_PER_MM = 2 * PX_PER_MM
HAND_PEN_MM, HAND_ERASER_MM = 0.5, 2.5
ROW_MAX_MM = 100   # Grading, one row per answer area (blanks): images longer than this scaled down
# an answer is shown with half a line of the page more above and below its crop: room for the
# handwriting, and what the student wrote past it (display only: the model gets the crop)
SHOWN_PAD_MM = LINE_GAP_MM / 2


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
    # what is shown: `shown`, the page from `sy` to `sy + sh` mm (the crop and SHOWN_PAD_MM above and
    # below it); by default the image itself. `image` is still what the model gets
    shown: Path | None = None
    sy: float | None = None
    sh: float | None = None
    # a fill the gaps: the view is its whole text block (n = 1: its comment box), `gaps` the
    # crops of its gaps (what the model transcribes, one by one)
    gaps: list["View"] = field(default_factory=list)
    wrong: set[int] = field(default_factory=set)   # the gaps shown with a zigzag (g.wrong_gaps): a visual help

    def __post_init__(self) -> None:
        if self.shown is None:
            self.shown, self.sy, self.sh = self.image, self.y, self.h

    def to_page(self, px: float, py: float) -> tuple[float, float]:
        return self.x + px / PX_PER_MM, self.sy + py / PX_PER_MM

    def to_px(self, x: float, y: float) -> tuple[float, float]:
        return (x - self.x) * PX_PER_MM, (y - self.sy) * PX_PER_MM


def item_pages(item: g.Item) -> list[int]:
    """The pages with the item's answer space."""
    return sorted({b.page for b in CTX.layout.boxes if (b.question, b.part) == (item.question, item.part)
                   and b.kind in ("answer-area", "choice", "multichoice")})


def scanned(store, copy: int, item: g.Item) -> bool:
    """A page with the item's answer is scanned for this copy (read or not); always for an answer on
    a separate sheet (graded with the manual score, whatever was scanned)."""
    if item.separate:
        return True
    images = store.page_images()
    return any((copy, p) in images for p in item_pages(item))


BLOCK_PAD_MM = 3.0   # around a fill the gaps' text block: what students write past it


def text_block(item: g.Item):
    """The text block of a fill the gaps (layout kind text-block), or None."""
    return next((b for b in CTX.layout.boxes if b.kind == "text-block"
                 and (b.question, b.part) == (item.question, item.part)), None)


def gaps_view(store, copy: int, item: g.Item, crops: list) -> View | None:
    """A fill the gaps: one view of its whole text block (printed text and handwriting), cut
    from the aligned page once (made again if the page image is newer), with its gap crops."""
    block = text_block(item)
    aligned = g.page_image(store, copy, block.page)
    if aligned is None or not Path(aligned).exists():
        return None
    x0, y0 = max(0.0, block.x - BLOCK_PAD_MM), max(0.0, block.y - BLOCK_PAD_MM)
    x1 = min(CTX.layout.width, block.x + block.w + BLOCK_PAD_MM)
    y1 = min(CTX.layout.height, block.y + block.h + BLOCK_PAD_MM)
    path = CTX.work / "gui" / "gaps" / f"q{item.key}" / f"c{copy:03d}.png"
    if not path.exists() or path.stat().st_mtime < Path(aligned).stat().st_mtime:
        write_png(path, crop_mm(read_png(aligned), x0, y0, x1 - x0, y1 - y0))
    gaps = [View(CTX.work / c["image"], c["page"], c["x"], c["y"], c["w"], c["h"], c["n"]) for c in crops]
    wrong = g.wrong_gaps(store, copy, item, [gap.n for gap in gaps])
    return shown_taller(store, View(path, block.page, x0, y0, x1 - x0, y1 - y0, 1, gaps=gaps, wrong=wrong),
                        copy, item)


def views_of(copy: int, item: g.Item) -> list[View]:
    store = db()
    crops = g.crops_of(store, copy, item)
    if crops and text_block(item) is not None:
        view = gaps_view(store, copy, item, crops)
        return [view] if view else []
    views = [shown_taller(store, View(CTX.work / c["image"], c["page"], c["x"], c["y"], c["w"], c["h"], c["n"],
                                      bool(c["sketch"])), copy, item)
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
    return [shown_taller(store, View(path, page, x0, y0, x1 - x0, y1 - y0, 0), copy, item)]


def shown_taller(store, view: View, copy: int, item: g.Item, always: bool = False) -> View:
    """The crop (or the bubbles of a multiple choice) with SHOWN_PAD_MM of the page above and below (within the page), cut from the
    aligned page once (made again if the page image is newer); the crop alone without it, or with
    the footer's switch Larger crops off (settings shown_pad), unless `always` (the handwriting dialog)."""
    aligned = g.page_image(store, copy, view.page)
    if not (always or CTX.settings["shown_pad"]) or aligned is None or not Path(aligned).exists():
        return view
    sy = max(0.0, view.y - SHOWN_PAD_MM)
    sh = min(CTX.layout.height, view.y + view.h + SHOWN_PAD_MM) - sy
    path = CTX.work / "gui" / "shown" / f"q{item.key}" / f"c{copy:03d}-{view.n}.png"
    if not path.exists() or path.stat().st_mtime < Path(aligned).stat().st_mtime:
        write_png(path, crop_mm(read_png(aligned), view.x, sy, view.w, sh))
    return replace(view, shown=path, sy=sy, sh=sh)


def zero_overlay(view: View) -> str:
    """0 points: a written answer of one line struck through, of several lines (or answer pages)
    crossed out like a sketch; multiple choice (the bubbles, n = 0): only "0 points" written at
    the right."""
    w, h = view.w * PX_PER_MM, view.h * PX_PER_MM
    top = (view.y - view.sy) * PX_PER_MM   # the crop's top in the image shown
    stroke = 'stroke="#d00" stroke-width="6"'
    if view.n == 0:
        return (f'<text x="{w - 20}" y="{top + h / 2 + 18}" fill="#d00" font-size="50" font-weight="bold" '
                f'text-anchor="end">0 points</text>')
    if view.gaps:   # a fill the gaps: each gap struck through, as in the annotated PDF
        out = []
        for gap in view.gaps:
            (x0, y), (x1, _) = view.to_px(gap.x + CTX.layout.gap_pad_mm, gap.y + gap.h / 2), \
                view.to_px(gap.x + gap.w - CTX.layout.gap_pad_mm, 0)
            out.append(f'<line x1="{x0:.0f}" y1="{y:.0f}" x2="{x1:.0f}" y2="{y:.0f}" {stroke} />')
        return "".join(out)
    # a sketch, or a written answer of several lines (the crop has margins: one line is at most 1.5
    # lines tall, two lines at least 2.8)
    if view.sketch or view.h > 2 * LINE_GAP_MM:
        return f'<path d="M0,{top} L{w},{top + h} M0,{top + h} L{w},{top}" {stroke} />'
    return f'<line x1="0" y1="{top + h / 2:.0f}" x2="{w}" y2="{top + h / 2:.0f}" {stroke} />'   # one line: struck


def zigzag(view: View, gap: View) -> str:
    """A blue zigzag under the whole length of a gap, like a spelling checker's."""
    (x0, y), (x1, _) = view.to_px(gap.x + CTX.layout.gap_pad_mm, gap.y + gap.h - GAP_PAD_Y_MM), \
        view.to_px(gap.x + gap.w - CTX.layout.gap_pad_mm, 0)
    y += 6
    step, amp = 12, 5
    points = [(x0 + k * step, y + (amp if k % 2 else 0)) for k in range(int((x1 - x0) / step) + 1)]
    points.append((x1, y + (amp if len(points) % 2 == 0 else 0)))
    return (f'<polyline fill="none" stroke="{SCREEN_ONLY}" stroke-width="3" stroke-linejoin="round" points="'
            + " ".join(f"{px:.0f},{py:.0f}" for px, py in points) + '" />')


def svg_overlay(view: View, marks: list, comments: list, hands: list = ()) -> str:
    """The answer's handwriting (under the rest), marks and comments, in the image's pixels."""
    out = []
    for h in hands:   # served by hand_route, cached by the browser: the PNG's checksum in the address,
        if h["page"] == view.page:   # as SQLite gives a deleted row's id to the next one
            hx, hy = view.to_px(h["x"], h["y"])
            out.append(f'<image href="/grade/handwriting/{h["id"]}.png?v={zlib.crc32(h["png"]):08x}" '
                       f'x="{hx:.1f}" y="{hy:.1f}" '
                       f'width="{h["w"] * PX_PER_MM:.1f}" height="{h["h"] * PX_PER_MM:.1f}" preserveAspectRatio="none" />')
    if any(m["kind"] == g.ZERO for m in marks):
        out.append(zero_overlay(view))
    else:
        for gap in view.gaps:   # a zigzag under a gap whose transcription differs from the solution
            if gap.n in view.wrong:
                out.append(zigzag(view, gap))
    ink = "#1565c0" if any(m["kind"] == g.MANUAL for m in marks) else "#d00"   # blue: shown, not counted
    for m in marks:
        if m["page"] != view.page or m["kind"] == g.ZERO:   # 0 points: drawn above, over the whole answer
            continue
        cx, cy = view.to_px(m["x"], m["y"])
        if not (0 <= cx <= view.w * PX_PER_MM and 0 <= cy <= view.sh * PX_PER_MM):
            continue
        if m["kind"] == "X":
            d = 1.8 * PX_PER_MM
            out.append(f'<path d="M{cx - d},{cy - d} L{cx + d},{cy + d} M{cx - d},{cy + d} L{cx + d},{cy - d}" '
                       f'stroke="{ink}" stroke-width="7" />')
        elif m["kind"] == "~":
            out.append(f'<text x="{cx}" y="{cy + 20}" fill="{ink}" font-size="90" font-weight="bold" '
                       f'text-anchor="middle">~</text>')
        elif m["kind"] == g.MANUAL:   # the manual score, at the right end of the answer's first crop
            top = (view.y - view.sy) * PX_PER_MM
            label = f'{m["score"]:g}'
            right = view.w * PX_PER_MM - 20
            bx = right - 30 * len(label) - 34   # the bolt is drawn, not a glyph: fonts without ⚡ show nothing
            out.append(f'<path d="M{bx + 16},{top + 8} L{bx},{top + 32} L{bx + 12},{top + 32} L{bx + 6},{top + 56} '
                       f'L{bx + 26},{top + 26} L{bx + 13},{top + 26} Z" fill="#1565c0" stroke="#fff" '
                       f'stroke-width="4" paint-order="stroke" stroke-linejoin="round" />')
            out.append(f'<text x="{right}" y="{top + 50}" text-anchor="end" fill="#1565c0" '
                       f'font-size="50" font-weight="bold" stroke="#fff" stroke-width="6" paint-order="stroke">{label}</text>')
    # numbered as in the annotated PDF: one sequence in the copy, in reading order (page, top to bottom)
    numbered = [c for c in comments if c["mode"] == "numbered"]
    number = g.comment_numbers(db(), numbered[0]["copy"]) if numbered else {}
    for c in comments:
        if c["page"] != view.page:
            continue
        cx, cy = view.to_px(c["x"], c["y"])
        # (the overlay gets no mouse events, so no hover text: clicks must reach the image to edit or erase)
        lines = g.wrap_comment(c["text"], CTX.settings["comment_wrap"])   # its own breaks, wrapped at the setting
        text = 'font-size="30" fill="#b45309" stroke="#fff" stroke-width="6" paint-order="stroke"'

        def block(x: float, y: float) -> str:   # the lines from (x, y), the first one's baseline
            rows = "".join(f'<tspan x="{x}" dy="{0 if i == 0 else 34}">{html.escape(line) or "&#160;"}</tspan>'
                           for i, line in enumerate(lines))
            return f'<text x="{x}" y="{y}" {text}>{rows}</text>'
        if c["mode"] == "numbered":   # its number, the start of the comment beside it
            out.append(f'<circle cx="{cx}" cy="{cy}" r="22" fill="#f90" stroke="#d00" stroke-width="3" />'
                       f'<text x="{cx}" y="{cy + 11}" font-size="32" text-anchor="middle" fill="#000">{number[c["id"]]}</text>'
                       + block(cx + 32, cy + 10))
        else:   # inline: the text alone, from where it was placed (its top left, as in the PDF)
            out.append(block(cx, cy + 26)
                       + f'<g transform="translate({cx},{cy})"><path d="{PIN_PATH}" fill="{SCREEN_ONLY}" stroke="#fff" stroke-width="2" />'
                         '<circle cy="-25" r="4" fill="#fff" /></g>')
    return "".join(out)


def weight_change(it: g.Item, weight: float, apply: Callable[[bool], None], cancel: Callable[[], None]) -> None:
    """A new weight for an item (Overview, Grading): applied at once without manual scores; with
    some, the corrector chooses: rescale them (apply(True)), keep them, at most the new weight
    (apply(False)), or cancel."""
    copies = g.manual_copies(db(), it)
    if not copies:
        apply(False)
        return
    over = sum(1 for c in copies if g.manual_score(db(), c, it) > weight)
    with ui.dialog().props("persistent") as d, ui.card().classes("w-[36rem] max-w-full"):
        ui.label(f"Change the weight of {it.label} from {it.weight:g} to {weight:g}?").classes("text-lg font-bold")
        ui.label(f"{len(copies)} {'copy has' if len(copies) == 1 else 'copies have'} a manual score for this item: "
                 + ", ".join(map(str, copies)) + ".")
        if over:
            ui.label(f"Without rescaling, {over} of them will be capped at {weight:g}.").classes("text-warning")
        with ui.row().classes("w-full"):
            ui.space()
            ui.button("Cancel", on_click=lambda: (d.close(), cancel())).props("flat")
            ui.button("Just change the weight", on_click=lambda: (d.close(), apply(False))).props("outline")
            if it.weight:
                ui.button("Rescale the manual scores", icon="bolt", on_click=lambda: (d.close(), apply(True))) \
                    .props("color=primary").tooltip(f"Each one × {weight / it.weight:g}")
    open_once(d)


@app.get("/manifest.webmanifest")
def manifest_route():
    """The tablet's home-screen entry (Add to Home Screen): name, start page, colours, icons."""
    return Response(json.dumps(tablet.MANIFEST), media_type="application/manifest+json")


@app.get("/icon-192.png")
@app.get("/icon-512.png")
@app.get("/apple-touch-icon.png")
def icon_route(request: Request):
    """The app's blue icon: 192 and 512 pixels for the manifest, 180 for the Apple home screen."""
    name = request.url.path
    size = 512 if "512" in name else 192 if "192" in name else 180
    return Response(icon_cached(size), media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})


@functools.lru_cache(maxsize=4)
def icon_cached(size: int) -> bytes:
    return tablet.icon_png(size)


@app.get("/grade/handwriting/{hand_id}.png")
def hand_route(hand_id: int):
    """A handwriting's PNG (svg_overlay), cached: its address carries the PNG's checksum."""
    png = g.handwriting_png(db(), hand_id) if has_work() else None
    if png is None:
        raise HTTPException(404, f"no handwriting {hand_id}")
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=31536000, immutable"})


def page_pdf_file(copy: int, page: int) -> Path | None:
    """A page as scanned, as a one-page PDF (made once): None if it wasn't scanned."""
    return g.page_pdf(db(), copy, page, CTX.work / "gui" / "pages" / f"c{copy:03d}-p{page:02d}.pdf")


@app.get("/grade/page/{copy}/{page}.pdf")
def page_pdf_route(copy: int, page: int):
    """The page in the browser (Grading on a tablet: Open page)."""
    pdf = page_pdf_file(copy, page) if has_work() else None
    if pdf is None:
        raise HTTPException(404, f"copy {copy} page {page} wasn't scanned")
    return FileResponse(pdf, media_type="application/pdf")


@ui.page("/grade")
def grade_page(item: str = "", copy: int = 0, touch: int = 0) -> None:
    theme.apply("correct")
    client = ui.context.client
    # on a paired tablet, or its preview on the PC (/grade?touch=1): larger buttons, the answer
    # header and the comment boxes wrapping below the image, pages opened in the browser
    mode = "tablet" if tablet.is_tablet(client.request) else "preview" if touch else ""
    header("Grading", touch=mode)
    big = " size=lg" if mode else ""
    # the answer header: on one line (scrolling sideways if needed), on a tablet wrapping
    # the tools in groups, a space before each: errors (X ~ stamp), comments (comment note pen), eraser
    # (the buttons' order in TOUCH_TOOLS, and in TOOLS on a computer)
    ui.add_css(""".omr-groups-touch .q-btn:nth-child(4), .omr-groups-touch .q-btn:nth-child(7),
                  .omr-groups-pc .q-btn:nth-child(3), .omr-groups-pc .q-btn:nth-child(5) { margin-left: 18px; }""")
    head_classes = "items-center gap-2 w-full" if mode else "omr-answer-head items-center gap-1 w-full no-wrap"
    if mode == "tablet":   # Add to Home Screen: the app's name, blue icon, no browser bars
        ui.add_head_html(tablet.PWA_HEAD)
    if mode:   # no hover on a tablet: a tooltip would stay after a tap
        # no pinch zoom and no pull-to-refresh on the page (two fingers change the item; zoom: its dialog)
        ui.add_css("""html, body { touch-action: pan-x pan-y; overscroll-behavior-y: none; }
                      .omr-answer-image { touch-action: pan-x pan-y; }
                      .q-toggle__inner, .q-btn-toggle .q-btn { min-height: 44px; }
                      .q-tooltip { display: none !important; }
                      .omr-tools { gap: 8px; box-shadow: none; }
                      .omr-tools .q-btn { border-radius: 4px !important; box-shadow: 0 1px 3px rgba(0,0,0,.25); }""")
    # a textarea filling its column's height (the transcription box)
    ui.add_css(""".omr-fill { display: flex; flex-direction: column; min-height: 3rem; }
                  .omr-fill .q-field__inner, .omr-fill .q-field__control,
                  .omr-fill .q-field__control-container { display: flex; flex-direction: column;
                                                          flex: 1 1 auto; height: auto; }
                  .omr-fill .q-field__native { flex: 1 1 auto; height: auto; min-height: 0; resize: none; }""")
    # the answer header never squeezed: nothing shrinks or wraps, the page scrolls sideways instead
    ui.add_css(""".omr-answer-head { min-width: max-content; }
                  .omr-answer-head > * { flex-shrink: 0; white-space: nowrap; }""")
    if mode == "tablet" and (not has_work() or g.grading_blocked(db())):
        # the steps before Grading are done on the PC: this page shows them when they are
        why = g.grading_blocked(db()) if has_work() else "Choose the working folder and read the scans"
        blocked_card("tablet_mac", "Grading isn't open yet", f"{why}, on the PC: then reload this page.",
                     "Reload", "/grade")
        return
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
        blocked_card("flag" if flags else "badge", "Grading isn't open yet", f"{why}: it opens once that is done.",
                     "Go to Flags" if flags else "Go to Identification", "/flags" if flags else "/ident")
        return
    state = {"item": next((i for i in items if i.key == item), items[0]), "copy": copy or None,
             "tool": "stamp" if mode else "X", "only_todo": False, "names": False, "compare": False}

    def to_grade(store, c: int, it: g.Item) -> bool:
        """Not confirmed yet (multiple choice read automatically included), and on a scanned page."""
        st = g.answer_status(store, c, it)
        return st != "done" and (st != "absent" or scanned(store, c, it))

    def item_copies() -> list[int]:
        # every copy is shown, even with the page missing from the scan (nothing to grade there)
        store = db()
        return [c for c in store.copies() if not state["only_todo"] or to_grade(store, c, state["item"])]

    def next_to_grade() -> g.Item | None:
        """The next item in exam order (after the current one, then from the start) with an answer
        left to grade."""
        store = db()
        its = g.items(store)
        k = next(n for n, i in enumerate(its) if i.key == state["item"].key)
        return next((i for i in its[k + 1:] + its[:k] if any(to_grade(store, c, i) for c in store.copies())),
                    None)

    def jump(it: g.Item) -> None:
        selector.set_value(it.key)   # its on_change switches the item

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
        refresh_answer()
        if moved:
            # the answer images fade in (not the controls around them), once loaded: an image not
            # seen before (the next answer after Done) loads after a fade started at once would end;
            # the page's client: the element that called (the Done button) may be gone with the refresh
            client.run_javascript(f"""document.querySelectorAll('.omr-answer-image').forEach(e => {{
              const fade = () => {{ e.style.opacity = '';
                e.animate([{{opacity: 0}}, {{opacity: 1}}], {{duration: {FADE_MS}, easing: 'ease-out'}}); }};
              const img = e.querySelector('img');
              if (img && !img.complete) {{ e.style.opacity = 0; img.addEventListener('load', fade, {{once: true}});
                img.addEventListener('error', fade, {{once: true}}); }}
              else fade();
            }})""")

    def set_item(key: str) -> None:
        state["item"] = next(i for i in g.items(db()) if i.key == key)
        state["copy"] = state.pop("keep_copy", None)   # ↑ ↓: the same copy (go(0): the first if it has no answer)
        info.refresh()
        go(0)

    def open_page(copy: int, page: int) -> None:
        pdf = page_pdf_file(copy, page)
        if pdf is None:
            ui.notify(f"Copy {copy} page {page} wasn't scanned", type="warning")
        else:
            open_path(pdf)

    def set_item_param(field: str, value) -> None:
        """The Error budget and Weight boxes of the question and solution card: the item's error budget (errors
        giving 0 points) or weight changes for every copy, at each change; the bar and the score
        follow (the card is not redrawn: the box keeps the focus; Compare redraws its rows)."""
        it = state["item"]
        old = it.error_budget if field == "error_budget" else it.weight
        if value is None or value < (0.5 if field == "error_budget" else 0) or value == old:
            return
        def apply(rescale: bool = False) -> None:
            g.set_item_params(db(), it, float(value) if field == "error_budget" else it.error_budget,
                              float(value) if field == "weight" else it.weight, rescale)
            state["item"] = new = next(i for i in g.items(db()) if i.key == it.key)
            if state["compare"]:   # every row's bar uses the item: drawn again
                answer.refresh()
            elif state["copy"] is not None and state.get("points"):
                score_bar(g.sheet_score(db(), state["copy"], [new]), new)
        if field == "weight":   # manual scores: rescaled, kept (at most the weight) or the change cancelled
            weight_change(it, float(value), apply, lambda: state["weight_box"].set_value(it.weight))
        else:
            apply()

    def score_bar(score, it: g.Item) -> None:
        """The life bar and the score of the answer header, for this score (a manual score: the
        score only, the lightning in place of the bar)."""
        points = score.items[it.key]
        manual = g.manual_score(db(), score.copy, it)
        if manual is not None or it.separate:   # on a separate sheet: no bar, the score once typed
            state["points"].set_text("no score yet" if manual is None else f"{points:.2f} / {it.weight:g} w.pts")
            return
        if state.get("hearts") is not None:
            state["hearts"].set_content(life_hearts(score.errors[it.key], it.error_budget, 3))
        else:
            state["kept"].style(f"width: {100 * points / it.weight if it.weight else 100:.1f}%")
        state["errors"].set_text(f"{score.errors[it.key]:g} / {it.error_budget:g} errors")
        if state.get("hearts") is not None:
            state["points"].set_text(life_label(score.errors[it.key], it.error_budget, points))
        else:
            state["points"].set_text(f"{points:.2f} / {it.weight:g} w.pts")

    def set_zero(on: bool) -> None:
        """The 0 points button (or `0`): pressed, red, until clicked again."""
        if state["copy"] is None:
            return
        ui.run_javascript("document.activeElement && document.activeElement.blur()")
        g.set_zero(db(), state["copy"], state["item"], on)
        refresh_answer()

    def toggle_manual(copy: int, it: g.Item, after: Callable[[], None]) -> None:
        """The manual score button (or `d`): off, a dialog asks the score; on, it is removed and
        the marks count again. `after` redraws."""
        ui.run_javascript("document.activeElement && document.activeElement.blur()")
        # the item as stored: its weight may have changed since the button was drawn (the slider's maximum)
        it = next(i for i in g.items(db()) if i.key == it.key)
        if g.manual_score(db(), copy, it) is not None:
            g.set_manual_score(db(), copy, it, None)
            after()
            return

        def ok() -> None:
            g.set_manual_score(db(), copy, it, slider.value)
            dialog.close()
            after()

        def quarters(on: bool) -> None:
            """The slider's step: 0.5, or 0.25 (the Quarter points switch, remembered in the user
            settings); the value kept on the step."""
            if on != CTX.settings["quarter_points"]:
                remember("quarter_points", on)
            step = 0.25 if on else 0.5
            slider.props(f"step={step}")
            slider.set_value(min(round(slider.value / step) * step, it.weight))
        with ui.dialog() as dialog, ui.card().classes("w-[24rem] max-w-full"):
            ui.label(f"Manual score: {it.label}, copy {copy}").classes("text-lg font-bold")
            ui.label("In place of the marks, which stay shown but are not counted until the manual score is "
                     "turned off.").classes("text-sm text-grey-8")
            with ui.row().classes("w-full items-baseline gap-2"):
                shown = ui.label().classes("text-2xl font-bold text-primary")
                ui.label(f"/ {it.weight:g} w.pts").classes("text-grey-8")
                ui.space()
                ui.switch("Quarter points", value=CTX.settings["quarter_points"],
                          on_change=lambda e: quarters(e.value)).props("dense") \
                    .tooltip("Steps of 0.25 instead of 0.5")
            slider = ui.slider(min=0, max=it.weight, step=0.25 if CTX.settings["quarter_points"] else 0.5,
                               value=it.weight).props("snap").mark("manual-slider")
            shown.bind_text_from(slider, "value", backward=lambda v: f"{v:g}")
            with ui.row().classes("w-full"):
                ui.space()
                ui.button("Cancel", on_click=dialog.close).props("flat")
                ui.button("OK", icon="bolt", on_click=ok).props("color=primary")
        open_once(dialog)

    def done_look(button: ui.button, done: bool) -> None:
        """The Confirm button: filled green once the answer is confirmed (done), outlined before."""
        button.props(remove="outline unelevated").props("unelevated" if done else "outline")

    async def set_done(done: bool) -> None:
        """The Confirm button (or Enter or `c`): marked done, the next answer opens if the footer's
        setting says so, after a short pause that shows the button filled."""
        if state["copy"] is None:
            return
        if done and not g.can_confirm(db(), state["copy"], state["item"]):
            ui.notify("Answered on a separate sheet: type its score first (Manual score, d)", timeout=2500)
            return
        # a button clicked keeps the focus, and would be pressed again on Enter
        ui.run_javascript("document.activeElement && document.activeElement.blur()")
        g.set_done(db(), state["copy"], state["item"], done)
        if not done or not CTX.settings["auto_next"]:
            refresh_answer()
            return
        # not redrawn during the pause: the button (the element this handler runs in) shows done at once
        done_look(state["done_button"], True)
        shown = (state["copy"], state["item"].key)
        await asyncio.sleep(settings.DONE_DELAY[CTX.settings["done_delay"]])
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
            refresh_answer()

    def set_compare(on: bool) -> None:
        """Compare shows every answer: Hide confirmed is greyed meanwhile."""
        state["compare"] = on
        state["hide_switch"].set_enabled(not on)
        refresh_answer()

    def step_item(delta: int) -> None:
        keys = [i.key for i in items]
        k = keys.index(state["item"].key) + delta
        if 0 <= k < len(keys):
            state["keep_copy"] = state["copy"]   # the previous or next item of the same copy
            selector.set_value(keys[k])   # its on_change switches the item

    @ui.refreshable
    def progress() -> None:
        """Answers of the item graded (done, or multiple choice graded automatically), out of
        those that can be graded (not on a page missing from the scan)."""
        store = db()
        it = state["item"]
        statuses = [st for c in store.copies()
                    if (st := g.answer_status(store, c, it)) != "absent" or scanned(store, c, it)]
        graded = sum(st == "done" for st in statuses)
        complete = bool(statuses) and graded == len(statuses)
        with ui.row().classes("items-center gap-2 no-wrap"):
            if complete:
                ui.icon("check_circle", color="positive")
            ui.label(f"{graded} / {len(statuses)}" + ("" if mode else " confirmed")).classes("text-sm")
            ui.linear_progress(value=graded / len(statuses) if statuses else 0, show_value=False, size="6px",
                               color="positive" if complete else "grey-6").classes("w-32")
            ui.button(icon="grid_view", on_click=lambda: status_grid()).props("flat dense" + big) \
                .mark("status-grid").tooltip("Every question of every copy: confirmed or not")

    def grid_table(here: tuple[str, int] | None = None) -> str:
        """The grid's table: every item (a row) of every copy (a column), a square each: green
        confirmed, red not, grey on a page missing from the scan; `here` (item key, copy) outlined."""
        store = db()
        copies = store.copies()
        colour = {"done": "#21ba45", "missing": "#d1d5db"}
        rows = []
        for it in items:
            cells = []
            for c in copies:
                st = g.answer_status(store, c, it)
                st = "missing" if st == "absent" and not scanned(store, c, it) else st
                what = {"done": "confirmed", "missing": "page missing"}.get(st, "not confirmed")
                mark = " omr-here" if here == (it.key, c) else ""
                cells.append(f'<div class="omr-cell{mark}" data-k="{html.escape(it.key)}" data-c="{c}" '
                             f'title="{html.escape(it.label)}, copy {c}: {what}" '
                             f'style="background: {colour.get(st, "#c10015")}"></div>')
            rows.append(f'<span class="omr-row">{html.escape(it.label)}</span>{"".join(cells)}')
        # a CSS grid: the labels' column, then one column per copy, every square the same size
        head = "".join(f'<span class="omr-col">{c}</span>' for c in copies)
        return (f'<div class="omr-grid" style="grid-template-columns: auto repeat({len(copies)}, var(--omr-cell))">'
                f'<span></span>{head}{"".join(rows)}</div>')

    ui.add_css(""".omr-grid { --omr-cell: 18px; display: grid; gap: 2px; align-items: center; font-size: 11px; color: #555; }
                  .omr-grid .omr-cell { width: var(--omr-cell); height: var(--omr-cell); border-radius: 2px; cursor: pointer; }
                  .omr-grid .omr-row { text-align: right; padding-right: 4px; white-space: nowrap; }
                  .omr-grid .omr-col { text-align: center; }
                  .omr-grid .omr-cell.omr-here { outline: 3px solid #1565c0; outline-offset: 1px; }
                  .omr-minimap .omr-grid { --omr-cell: 10px; font-size: 8px; gap: 1px; }""")

    def status_grid() -> None:
        """The grid in a dialog. A click on a square opens that item at that copy."""
        table = grid_table()
        with ui.dialog() as dialog, ui.card().classes("max-w-full"):
            ui.label("Confirmed answers: a row per question, a column per copy").classes("font-bold")
            with ui.element("div").classes("overflow-auto").style("max-height: 75vh"):
                ui.html(table, sanitize=False).on(
                    "click", lambda e: open_cell(dialog, *e.args),
                    js_handler="(e) => { const t = e.target.closest('[data-k]'); if (t) emit(t.dataset.k, +t.dataset.c); }")
            with ui.row().classes("w-full"):
                ui.space()
                ui.button("Close", on_click=dialog.close).props("flat")
        open_once(dialog)

    def open_cell(dialog, key: str, copy: int) -> None:
        """A square of the grid: that item at that copy, in the grading view."""
        dialog.close()
        if state["compare"]:
            compare.set_value(False)
        it = next(i for i in items if i.key == key)
        if state["only_todo"] and g.answer_status(db(), copy, it) == "done":   # hidden otherwise
            state["hide_switch"].set_value(False)
        if key != state["item"].key:
            selector.set_value(key)   # its on_change switches the item
        state["copy"] = copy
        refresh_answer()

    def current() -> tuple[g.Item, list[int], int | None]:
        """The item, its copies shown, and the copy open (the first one if the open one isn't shown)."""
        cs = item_copies()
        if state["copy"] not in cs:
            state["copy"] = cs[0] if cs else None
        return state["item"], cs, state["copy"]

    def refresh_answer() -> None:
        """The answer header (in the sticky bar) and the answer below it, drawn again together."""
        answer_head.refresh()
        answer.refresh()

    def flash_map() -> None:
        """After an arrow (key or button), on the PC: the grid, small, in the bottom right corner
        for a moment, the answer open outlined; it fades out in 0.5 s."""
        if mode or state["compare"] or state["copy"] is None:
            return
        minimap.set_content(grid_table((state["item"].key, state["copy"])))
        client.run_javascript(f"""(() => {{
            const el = getHtmlElement({minimap.id});
            clearTimeout(el.omrFade);
            el.style.transition = 'none'; el.style.opacity = 1;
            el.omrFade = setTimeout(() => {{ el.style.transition = 'opacity 0.5s'; el.style.opacity = 0; }}, 1000);
        }})()""")

    def arrow(move: Callable[[int], None], delta: int) -> None:
        move(delta)
        flash_map()

    def copy_nav(copy: int) -> None:
        """The left of the answer header: previous / next copy, which copy of how many."""
        ui.button(icon="arrow_back", on_click=lambda: arrow(go, -1)).props("flat dense" + big)
        ui.label(f"Copy {copy}/{len(db().copies())}").classes("text-lg font-bold")
        ui.button(icon="arrow_forward", on_click=lambda: arrow(go, 1)).props("flat dense" + big)

    @ui.refreshable
    def answer_head() -> None:
        """The answer header: navigation on the left, the score in the middle, the actions on the right."""
        store = db()
        it, cs, copy = current()
        progress.refresh()   # an answer done or undone, another item
        state["done_button"] = None   # set below, if this answer can be graded
        if state["compare"] or copy is None:
            return
        if not scanned(store, copy, it):   # nothing to grade
            with ui.row().classes(head_classes):
                copy_nav(copy)
            return
        if not it.separate and not views_of(copy, it):   # scanned but not read yet (e.g. filed in Flags): read it now
            read_now(copy)
        score = g.sheet_score(store, copy, [it])
        sh = g.sheet(store, copy)
        st = g.student(store, sh["identifier"]) if sh and state["names"] else None
        views = views_of(copy, it)
        with ui.row().classes(head_classes):
            copy_nav(copy)
            ui.space()
            # the points as a life bar: green while kept, red where lost; the errors in its tooltip
            manual = g.manual_score(store, copy, it)
            if it.separate:   # on a separate sheet: the manual score only, no bar
                state["hearts"] = None
                ui.icon("description", color="primary" if manual is not None else "grey-6", size="sm") \
                    .tooltip("Answered on a separate sheet: type its score with Manual score (d)")
            elif manual is not None:   # a manual score: a lightning in place of the bar
                state["hearts"] = None
                ui.icon("bolt", color="primary", size="sm").tooltip("Manual score: the marks don't count")
            elif hearts_style():
                with ui.element("div"):
                    state["hearts"] = ui.html("", sanitize=False)
                    state["errors"] = ui.tooltip()
            else:
                state["hearts"] = None
                with ui.element("div").classes("w-48 h-3 rounded-full bg-red-5 overflow-hidden"):
                    state["kept"] = ui.element("div").classes("h-full bg-positive")
                    state["errors"] = ui.tooltip()
            # a fixed width with the hearts: the centred bar doesn't move when the label's text changes
            state["points"] = ui.label().classes("text-sm font-bold ml-2" + (" w-64 whitespace-nowrap" if hearts_style() else "")) \
                .tooltip("weighted points = points × weight")
            score_bar(score, it)
            state["points"].set_visibility(not (mode and state["hearts"] is not None))   # hearts on the tablet: no label
            ui.space()
            pages = [] if it.separate else sorted({v.page for v in views}) or item_pages(it)
            for page in pages:
                label = "" if len(pages) == 1 else f"p. {page}"
                if mode:   # on the tablet: a link (a tab opened from the server would be blocked as a pop-up)
                    ui.button(label, icon="open_in_new").props(
                        f'flat dense{big} href="/grade/page/{copy}/{page}.pdf" target="_blank"') \
                        .tooltip(f"Open page {page}: the whole page as scanned, in a new tab")
                else:
                    ui.button(label, icon="open_in_new", on_click=lambda page=page: open_page(copy, page)) \
                        .props("flat dense").tooltip(f"Open page {page}: the whole page as scanned, in your PDF viewer")
            zero = g.is_zero(store, copy, it)
            # on the tablet: icons only, to fit
            ui.button("" if mode else "Manual score", icon="bolt", on_click=lambda: toggle_manual(copy, it, refresh_answer)) \
                .props(("unelevated color=primary" if manual is not None else "outline color=grey-8") + big) \
                .mark("manual").tooltip("Type the score of this answer, in place of the marks (d)")
            if not it.separate:   # on a separate sheet: 0 is a manual score
                ui.button("" if mode else "0 points", icon="block", on_click=lambda: set_zero(not zero)) \
                    .props(("unelevated color=negative" if zero else "outline color=grey-8") + big
                           + (" disable" if manual is not None else "")) \
                    .mark("zero").tooltip("No points for this answer: struck through (0)")
            done = score.status[it.key] == "done"
            state["done_button"] = ui.button("" if mode else "Confirm", icon="check",
                                             on_click=lambda: set_done(not done)) \
                .mark("confirm") \
                .props("color=positive" + big + ("" if g.can_confirm(store, copy, it) else " disable")) \
                .tooltip("Confirm the score typed (Enter or c)" if it.separate else
                         "This answer is checked: confirm its marks (Enter or c)")
            done_look(state["done_button"], done)
        if st:   # the student, on a line of their own below
            ui.label(f"{st['first_name']} {st['last_name']}").classes("text-xl font-bold text-grey-9 px-2")

    # the bar that stays under the header while the answer scrolls: item, progress, tools; then
    # the answer header (its top: the header's height, set in the browser)
    ui.add_css(".omr-sticky { position: sticky; top: var(--omr-header, 56px); z-index: 10; }")
    client.on_connect(lambda: client.run_javascript("""const h = document.querySelector('.q-header');
      if (h) new ResizeObserver(() => document.documentElement.style.setProperty('--omr-header',
        h.offsetHeight + 'px')).observe(h);"""))
    with ui.column().classes("omr-sticky w-full gap-1 bg-white border-b shadow-sm px-2 py-1"):
        with ui.row().classes("items-center w-full " + ("gap-2" if mode else "gap-4")):
            with ui.row().classes("items-center gap-0 no-wrap"):
                ui.button(icon="arrow_upward", on_click=lambda: arrow(step_item, -1)).props("flat dense" + big).tooltip("Previous item (↑)")
                selector = ui.select({i.key: f"{i.label}  {i.caption}" for i in items}, value=state["item"].key,
                                     on_change=lambda e: set_item(e.value)).mark("item") \
                    .classes("w-64" if mode else "w-80")
                ui.button(icon="arrow_downward", on_click=lambda: arrow(step_item, 1)).props("flat dense" + big).tooltip("Next item (↓)")
            progress()
            compare = ui.switch("Compare", value=False, on_change=lambda e: set_compare(e.value)) \
                .tooltip("Every copy's answer to this item, one below the other; click one to grade it (v)")
            # on the tablet: large buttons for the finger or the pen, short labels and icons
            tool = (IconToggle(TOUCH_TOOLS, value="stamp", on_change=lambda e: pick_tool(e.value, look))
                    .props("size=lg").classes("omr-tools omr-groups-touch") if mode   # apart, not one bar (CSS above)
                    else ui.toggle(TOOLS, value="X", on_change=lambda e: (state.update(tool=e.value),
                                                                           tell_tool(e.value))).classes("omr-groups-pc"))
            look = None
            ui.button(icon="undo", on_click=lambda: undo_mark()).props("flat dense" + big) \
                .mark("undo").tooltip("Undo the last mark or handwriting (z)")
            ui.space()
            if mode:   # one tool at a time over the two groups
                look = IconToggle(LOOK_TOOLS, value=None, on_change=lambda e: pick_tool(e.value, tool)) \
                    .props("size=lg").classes("omr-tools")
            if not mode:
                ui.button(icon="keyboard", on_click=lambda: shortcuts_dialog()).props("flat round dense") \
                    .mark("shortcuts").tooltip("Keyboard shortcuts (H)")
        answer_head()

    def pick_tool(value, other) -> None:
        """A tool chosen on the tablet, in one of its two groups (the other one emptied). The pen
        opens the handwriting dialog at once on an answer of one crop, then the tool before it
        comes back; on several crops, or in Compare (several answers), a tap on one opens it."""
        if value is None:   # emptied by the other group
            return
        if other is not None and other.value is not None:
            other.set_value(None)
        before, state["tool"] = state["tool"], value
        tell_tool(value)
        if value != "pen" or state["copy"] is None:
            return
        views = [] if state["compare"] else views_of(state["copy"], state["item"])
        if state["compare"]:
            ui.notify("Tap the answer to write on", timeout=2000)
        elif len(views) == 1:
            handwriting_dialog(state["copy"], state["item"], views[0])
            (tool if before in TOUCH_TOOLS else look).set_value(before)
        elif views:
            ui.notify("Tap the answer to write on", timeout=2000)

    @ui.refreshable
    def info() -> None:
        it = state["item"]
        with ui.expansion(f"{it.label}: question and solution   (points {it.error_budget:g}, weight {it.weight:g})",
                          value=False).classes("w-full bg-white").props("switch-toggle-side") as box:   # arrow first
            # the item's error budget and weight, for every copy (as in Overview), in place of the
            # label's figures; a click or key in a box doesn't fold the card
            with box.add_slot("header"), ui.row().classes("items-center gap-4 w-full no-wrap"):
                ui.label(f"{it.label}: question and solution")
                ui.number("Error budget", value=it.error_budget, min=1, step=1,
                          on_change=lambda e: set_item_param("error_budget", e.value)) \
                    .props("dense").classes("w-28").tooltip("The number of errors that gives 0 points, for every copy") \
                    .on("click.stop", lambda: None).on("keyup.stop", lambda: None)
                state["weight_box"] = ui.number("Weight", value=it.weight, min=0, step=0.5,
                                                on_change=lambda e: set_item_param("weight", e.value)) \
                    .props("dense debounce=700").classes("w-20").tooltip("The weight of this item in the total, for every copy") \
                    .on("click.stop", lambda: None).on("keyup.stop", lambda: None)
                if not mode and it.solution:   # folded, on the PC (not touch): the solution on one line
                    ui.label(one_line(it.solution)).classes("text-sm text-green-9 truncate min-w-0 grow") \
                        .tooltip(it.solution).mark("solution-line") \
                        .bind_visibility_from(box, "value", backward=lambda opened: not opened)
            with ui.row().classes("w-full no-wrap gap-6"):
                ui.markdown(question_markdown(it)).classes("w-1/2 text-sm")
                ui.markdown(f"**Solution**\n\n{it.solution or '_no solution_'}").classes("w-1/2 text-sm text-green-9")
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

    on_job_end(lambda: refresh_answer())

    info()

    @ui.refreshable
    def answer() -> None:
        """The answer below the sticky bar (its header: answer_head)."""
        store = db()
        it, cs, copy = current()
        if copy is not None and state.get("shown") != (copy, it.key, state["compare"]):
            state["shown"] = (copy, it.key, state["compare"])   # stats: from here, the time goes to this answer
            stats.record(store, "shown", None if state["compare"] else copy, it)
        state["next_item"] = None   # offered below (Enter) once the item is fully confirmed
        if state["compare"]:   # every copy, whatever Hide confirmed says
            compare_view(store, it, store.copies())
            return
        if copy is None and not state["only_todo"]:
            ui.label("No answers to show for this item.")
        elif copy is None:
            nxt = next_to_grade()
            with ui.row().classes("items-center gap-3"):
                ui.icon("check_circle", color="positive", size="sm")
                if nxt is None:
                    ui.label("Every answer is confirmed.")
                    if mode != "tablet":   # a tablet sees Grading only
                        ui.link("Go to Results", "/results")
                else:
                    ui.label(f"{it.label} is fully confirmed.")
                    state["next_item"] = nxt
                    ui.button(f"Next item to grade: {nxt.label}", icon="arrow_forward",
                              on_click=lambda: jump(nxt)).tooltip("Enter")
        if copy is None:
            return
        if not scanned(store, copy, it):   # nothing to grade
            ui.label("The answer should be on a page that is missing from the scan.").classes("text-negative")
            return
        if it.separate:   # nothing cut out of the scan: the score is typed
            separate_panel(store, copy, it)
            return
        marks = g.shown_marks(store, copy, it)
        comments = g.comments_of(store, copy, it)
        hands = g.handwriting_of(store, copy, it)
        views = views_of(copy, it)   # read by answer_head if it wasn't yet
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
                    ui.button(f"copy {c}", on_click=lambda c=c: (state.update(copy=c), refresh_answer())) \
                        .props("flat dense no-caps color=negative")

        buttons: list = []
        if page_mode(it, views):   # answer pages: one page at a time (the page controls, the comment on the last)
            paged_answer(copy, it, views, marks, comments, hands, buttons)
            model_buttons(buttons)
            return
        rows = row_mode(it, views)
        px_per_mm = DISPLAY[CTX.settings["display"]]
        # one row per area: the images in a column of one width, the longer ones scaled down to fit
        column_mm = min(max(v.w for v in views), ROW_MAX_MM) if rows else None
        # the prompt and its solution as wide as the longest of them (at most 24rem; at least
        # "(no text)"), so that the answers line up
        if rows:
            prompt_w = f"width: min(24rem, {max(10, *(len(p) + len(s) + 3 for p, s in it.areas)) + 2}ch)"
        for view in views:
            def on_click(e: events.MouseEventArguments, view=view) -> None:
                use_tool(copy, it, view, e.image_x, e.image_y, e.sender.parent_slot.parent)
            if rows:
                blank_row(view, on_click, buttons, column_mm, prompt_w)
                continue
            # on a tablet, the transcription and comment boxes go below the image when it is wide
            # (a fill the gaps' text block is the page's width: its gaps and comment below it)
            with ui.row().classes("w-full items-start gap-4" + ("" if mode or view.gaps else " no-wrap")):
                with ui.element("div").classes("min-w-0").style("max-width: 100%"):
                    # (the wrapper is as large as the image: the live comment box is placed in it, in %)
                    with ui.element("div").classes("relative").style(f"width: {view.w * px_per_mm:.0f}px; max-width: 100%"):
                        image = ui.interactive_image(media(view.shown), content=svg_overlay(view, marks, comments, hands),
                                                     on_mouse=on_click, events=["click"], cross="red", sanitize=False
                                                     ).classes("omr-answer-image border cursor-crosshair").style(
                                                         f"width: {view.w * px_per_mm:.0f}px; max-width: 100%")
                    stampable(image, copy, it, view)

                    def retouch(view=view, image=image) -> None:
                        """After a gap's transcription changes: its zigzag appears or goes."""
                        view.wrong = g.wrong_gaps(db(), copy, it, [gap.n for gap in view.gaps])
                        image.set_content(svg_overlay(view, marks, comments, hands))
                if view.n:
                    tbox = None
                    # transcription and comment in a row of their own: the transcription column as tall
                    # as the comment column (not the image), its box filling it, Transcribe level with Auto comment
                    side = "w-72" if mode else "w-[27rem]"   # the text columns: wider on the desktop
                    with ui.row().classes("no-wrap gap-4 items-stretch shrink-0"):
                        if view.gaps:   # a fill the gaps: each gap's transcription beside its solution
                            gap_list(copy, it, view, buttons, retouch)
                        elif not view.sketch:   # a drawing: commented from its image, not transcribed
                            with ui.column().classes(f"{side} gap-1"):
                                ui.label("Transcription (model, may be wrong: editable)").classes("text-xs text-grey-7")
                                # corrected by hand: Comment then comments on the corrected text
                                tbox = ui.textarea(value=g.transcription(store, copy, it, view.n) or "",
                                                   on_change=lambda e, view=view: g.edit_transcription(
                                                       db(), copy, it, view.n, e.value or "")
                                                   ).classes("w-full grow omr-fill text-sm font-mono") \
                                    .props("outlined dense rows=1")
                                buttons.append(ui.button("Transcribe", icon="subject",
                                                         on_click=lambda view=view: transcribe_one(copy, it, view)
                                                         ).props("flat dense"))
                        with ui.column().classes(f"{side} gap-1"):
                            ui.label("Comment (placed with the Comment tool)").classes("text-xs text-grey-7")
                            with ui.row().classes("w-full no-wrap items-start gap-1"):
                                box = ui.textarea(value=g.draft(store, copy, it, view.n)["text"],
                                                  on_change=lambda e, view=view: comment_edited(e.value, copy, it, view, box)
                                                  ).classes("grow text-sm").props("outlined dense autogrow")
                                show_verdict(box, copy, it, view)
                                ui.button(icon="add_comment", on_click=lambda view=view, box=box:
                                          place_comment(copy, it, view, box.value)
                                          ).props("flat dense round").tooltip("Place this comment: then click on the answer")
                            gen = ui.button("Auto comment", icon="auto_awesome").props("flat dense")
                            buttons.append(gen)
                    gen.on_click(lambda view=view, box=box, tbox=tbox, gen=gen:
                                 auto_generate(copy, it, view, box, tbox, gen, refresh=bool(view.gaps)))
        model_buttons(buttons)

    def separate_panel(store, copy: int, it: g.Item) -> None:
        """An answer on a separate sheet: no image; its manual score (or none yet) and the button
        that types it (or removes it, as the Manual score button)."""
        manual = g.manual_score(store, copy, it)
        with ui.card().classes("w-full max-w-2xl").props("flat bordered").mark("separate-sheet"):
            with ui.row().classes("items-center gap-3 no-wrap"):
                ui.icon("description", color="primary", size="md")
                with ui.column().classes("gap-0"):
                    ui.label("Answered on a separate sheet").classes("font-bold")
                    ui.label("Grade it on the sheet, then type its score here; Confirm once it is typed.") \
                        .classes("text-sm text-grey-8")
            with ui.row().classes("items-center gap-3"):
                if manual is None:
                    ui.label("No score yet").classes("text-grey-7")
                else:
                    ui.label(f"{manual:g} / {it.weight:g} w.pts").classes("text-xl font-bold text-primary")
                ui.button("Type the score" if manual is None else "Remove the score", icon="bolt",
                          on_click=lambda: toggle_manual(copy, it, refresh_answer)) \
                    .props("outline color=primary").tooltip("The manual score (d)")

    def gap_list(copy: int, it: g.Item, view: View, buttons: list, retouch=lambda: None) -> None:
        """A fill the gaps: a table, one line per gap: its number, its solution in green and its
        transcription (editable; faintly red when it is empty or differs from the solution, a
        visual help only); Transcribe transcribes every gap again."""
        store = db()

        def tint(box, n: int) -> None:
            if n in view.wrong:
                box.props("bg-color=red-1")
            else:
                box.props(remove="bg-color")

        with ui.column().classes("w-96 gap-1").mark("gap-list"):
            with ui.element("div").classes("w-full items-center").style(
                    "display: grid; grid-template-columns: 2rem max-content 1fr; gap: 4px 12px"):
                for head in ("", "Solution", "Transcription (model, may be wrong: editable)"):
                    ui.label(head).classes("text-xs text-grey-7")
                for gap in view.gaps:
                    _, solution = it.areas[gap.n - 1] if gap.n <= len(it.areas) else ("", "")
                    ui.label(f"{gap.n}.").classes("text-sm text-grey-7")
                    ui.markdown(solution or "_no solution_").classes("text-sm text-green-9")
                    box = ui.input(value=g.transcription(store, copy, it, gap.n) or "", placeholder="not transcribed") \
                        .classes("text-sm font-mono min-w-0").props("outlined dense").mark(f"gap-{gap.n}")
                    tint(box, gap.n)

                    def edited(e, n=gap.n, box=box) -> None:
                        g.edit_transcription(db(), copy, it, n, e.value or "")
                        retouch()
                        tint(box, n)
                    box.on_value_change(edited)
            ui.space()   # Transcribe at the bottom, level with Auto comment (the row stretches the column)
            buttons.append(ui.button("Transcribe", icon="subject", on_click=lambda: transcribe_one(copy, it, view))
                           .props("flat dense"))

    def paged_answer(copy: int, it: g.Item, views: list, marks, comments, hands, buttons: list) -> None:
        """An item made of answer pages (page_mode): one page at a time, its transcription to the right of
        it; the arrows turn the page (no key: they would clash with the others); the corner button opens
        the page in a dialog (read-only: the marks are made on the page here). The comment is only on the
        last page: Auto comment writes it from every page's transcription."""
        store = db()
        shown = state.setdefault("page_of", {})
        key = (copy, it.key)
        index = max(0, min(shown.get(key, 0), len(views) - 1))
        view, last = views[index], index == len(views) - 1
        px_per_mm = DISPLAY[CTX.settings["display"]]
        folds = state.setdefault("page_folds", {"transcription": True, "comment": True})   # kept while the page is open

        def turn(delta: int) -> None:
            shown[key] = max(0, min(len(views) - 1, index + delta))
            answer.refresh()

        def on_click(e: events.MouseEventArguments) -> None:
            use_tool(copy, it, view, e.image_x, e.image_y, e.sender.parent_slot.parent)

        with ui.row().classes("w-full items-start gap-4" + ("" if mode else " no-wrap")):
            # the page never taller than the window (below the sticky bars): scrollbars instead
            with ui.element("div").classes("min-w-0").style("max-width: 100%; overflow: auto; max-height: calc(100vh - 16rem)"):
                with ui.element("div").classes("relative").style(f"width: {view.w * px_per_mm:.0f}px; max-width: 100%"):
                    image = ui.interactive_image(media(view.shown), content=svg_overlay(view, marks, comments, hands),
                                                 on_mouse=on_click, events=["click"], cross="red", sanitize=False
                                                 ).classes("omr-answer-image border cursor-crosshair").style(
                                                     f"width: {view.w * px_per_mm:.0f}px; max-width: 100%")
                stampable(image, copy, it, view)
            # two cards, one above the other, taking the width the page leaves
            with ui.column().classes("grow min-w-0 gap-3").style("min-width: 18rem"):
                # above the transcription card: the page to open larger, then the arrows turning the page
                with ui.row().classes("items-center gap-1"):
                    ui.button(icon="fullscreen",
                              on_click=lambda: zoom_dialog(view, marks, comments, hands, (0.5, 0.0), 1.0)) \
                        .props("flat dense" + big).mark("page-zoom") \
                        .tooltip("Open this page in a dialog, larger (to look at: the marks are made on the page)")
                    ui.button(icon="chevron_left", on_click=lambda: turn(-1)) \
                        .props("flat dense" + big + ("" if index else " disable")).mark("page-prev") \
                        .tooltip("Previous page")
                    ui.label(f"Page {index + 1} / {len(views)}").classes("font-bold").mark("page-number")
                    ui.button(icon="chevron_right", on_click=lambda: turn(1)) \
                        .props("flat dense" + big + ("" if not last else " disable")).mark("page-next") \
                        .tooltip("Next page")
                if not view.sketch:
                    with ui.card().classes("w-full p-0").props("flat bordered").mark("page-transcription"):
                        with ui.expansion("Transcription (model, may be wrong: editable)", icon="subject",
                                          value=folds["transcription"],
                                          on_value_change=lambda e: folds.update(transcription=e.value)) \
                                .classes("w-full").props("dense header-class='px-3 text-sm font-bold'"):
                            with ui.column().classes("w-full gap-1 px-3 pb-2"):
                                ui.textarea(value=g.transcription(store, copy, it, view.n) or "",
                                            on_change=lambda e: g.edit_transcription(db(), copy, it, view.n, e.value or "")
                                            ).classes("w-full text-sm font-mono") \
                                    .props('outlined dense autogrow input-style="min-height: 12rem; max-height: 40vh"')
                                buttons.append(ui.button("Transcribe", icon="subject",
                                                         on_click=lambda: transcribe_one(copy, it, view)).props("flat dense"))
                if not last:
                    ui.label("The comment is on the last page.").classes("text-xs text-grey-7")
                if last:
                    with ui.card().classes("w-full p-0").props("flat bordered").mark("page-comment"):
                        with ui.expansion("Comment (placed with the Comment tool)", icon="comment",
                                          value=folds["comment"],
                                          on_value_change=lambda e: folds.update(comment=e.value)) \
                                .classes("w-full").props("dense header-class='px-3 text-sm font-bold'"):
                            with ui.column().classes("w-full gap-1 px-3 pb-2"):
                                with ui.row().classes("w-full no-wrap items-start gap-1"):
                                    box = ui.textarea(value=g.draft(store, copy, it, view.n)["text"],
                                                      on_change=lambda e: comment_edited(e.value, copy, it, view, box)
                                                      ).classes("grow text-sm").props("outlined dense autogrow")
                                    show_verdict(box, copy, it, view)
                                    ui.button(icon="add_comment",
                                              on_click=lambda: place_comment(copy, it, view, box.value)) \
                                        .props("flat dense round").tooltip("Place this comment: then click on the answer")
                                gen = ui.button("Auto comment", icon="auto_awesome").props("flat dense") \
                                    .tooltip("Written from the transcription of every page")
                                buttons.append(gen)
                    gen.on_click(lambda: auto_generate_pages(copy, it, views, box, gen))

    def blank_row(view: View, on_click, buttons: list, column_mm: float, prompt_w: str) -> None:
        """One blank of a list of them (row_mode), compact: the prompt, its solution in green
        parentheses and the answer on one line, never wrapped; below the answer, Transcribe and
        Auto comment (icons only), the comment on one line and its Place inline button. No
        transcription box: Transcribe shows it in a dialog (made first if missing), Auto comment
        uses it silently; the comment is edited on its line, or in a dialog (the edit button)."""
        store = db()
        it, _, copy = current()
        marks, comments = g.shown_marks(store, copy, it), g.comments_of(store, copy, it)
        hands = g.handwriting_of(store, copy, it)
        prompt, solution = it.areas[view.n - 1]
        px_per_mm = DISPLAY[CTX.settings["display"]]
        with ui.column().classes("w-full gap-1 border-b pb-1"):
            with ui.row().classes("w-full items-center no-wrap gap-2"):
                with ui.row().classes("shrink-0 items-baseline gap-1 text-sm").style(prompt_w):
                    ui.markdown(prompt or "_(no text)_")
                    ui.markdown(f"({solution or '_no solution_'})").classes("text-green-9")
                with ui.element("div").classes("min-w-0 grow"):   # the rest of the line: a long answer shrinks
                    with ui.element("div").classes("relative").style(
                            f"width: {min(view.w, column_mm) * px_per_mm:.0f}px; max-width: 100%"):
                        stampable(ui.interactive_image(media(view.shown), content=svg_overlay(view, marks, comments, hands),
                                             on_mouse=on_click, events=["click"], cross="red", sanitize=False
                                             ).classes("omr-answer-image border cursor-crosshair").style(
                                                 f"width: {min(view.w, column_mm) * px_per_mm:.0f}px; max-width: 100%"),
                                  copy, it, view)
            with ui.row().classes("w-full items-center no-wrap gap-1"):   # the whole width, the comment growing
                if not view.sketch:
                    shown = ui.button(icon="subject").props("flat dense round" + big) \
                        .tooltip("The transcription (made if missing; used by Auto comment)")
                    shown.on_click(lambda: transcription_dialog(copy, it, view, shown))
                    buttons.append(shown)
                gen = ui.button(icon="auto_awesome").props("flat dense round" + big).tooltip("Auto comment")
                buttons.append(gen)
                # the draft on one line, or in a dialog for a longer one; g.set_draft as the comment box does
                box = ui.input(value=g.draft(store, copy, it, view.n)["text"], placeholder="Comment",
                               on_change=lambda e: comment_edited(e.value, copy, it, view, box)) \
                    .classes("text-sm").style("flex: 1 1 0; min-width: 0").props("outlined dense")
                show_verdict(box, copy, it, view)
                ui.button(icon="edit", on_click=lambda: comment_text_dialog(it, box)) \
                    .props("flat dense round" + big).tooltip("Edit the comment in a larger box")
                ui.button(icon="add_comment", on_click=lambda: place_comment(copy, it, view, box.value)) \
                    .props("flat dense round" + big).tooltip("Place this comment: then click on the answer")
                gen.on_click(lambda: auto_generate(copy, it, view, box, None, gen))

    async def transcription_dialog(copy: int, it: g.Item, view: View, button) -> None:
        """A blank's transcription in a dialog, editable (Auto comment comments on it), made first
        if missing; Transcribe again asks the model anew."""
        stats.record(db(), "transcription-opened", copy, it, n=view.n,
                     offered=g.transcription(db(), copy, it, view.n) is not None)
        if g.transcription(db(), copy, it, view.n) is None:
            button.props("loading")
            try:
                await transcribe_one(copy, it, view, redraw=False)
            finally:
                button.props(remove="loading")
        with ui.dialog() as dialog, ui.card().classes("w-[40rem] max-w-full"):
            ui.label(f"Transcription of {it.label}, copy {copy} (model, may be wrong: editable)").classes("font-bold")
            text = ui.textarea(value=g.transcription(db(), copy, it, view.n) or "",
                               on_change=lambda e: g.edit_transcription(db(), copy, it, view.n, e.value or "")) \
                .classes("w-full font-mono").props("outlined autogrow")

            async def again() -> None:
                await transcribe_one(copy, it, view, redraw=False)
                text.set_value(g.transcription(db(), copy, it, view.n) or "")
            with ui.row().classes("w-full"):
                model_buttons([ui.button("Transcribe again", icon="subject", on_click=again).props("flat")])
                ui.space()
                ui.button("Close", on_click=dialog.close).props("flat")
        open_once(dialog)

    def comment_text_dialog(it: g.Item, box) -> None:
        """A blank's comment line, edited in a dialog: Save writes it back to the line (and the draft)."""
        with ui.dialog() as dialog, ui.card().classes("w-[40rem] max-w-full"):
            ui.label(f"Comment on {it.label}").classes("font-bold")
            text = ui.textarea(value=box.value or "").classes("w-full").props("outlined autogrow autofocus")
            with ui.row().classes("w-full"):
                ui.space()
                ui.button("Cancel", on_click=dialog.close).props("flat")
                ui.button("Save", on_click=lambda: (box.set_value(text.value or ""), dialog.close()))
        open_once(dialog)

    def use_tool(copy: int, it: g.Item, view: View, px: float, py: float, host=None) -> None:
        """A tap on an answer at (px, py) of its image, in Grading or Compare: the chosen tool.
        `host` is the element holding the image (the live comment box goes in it)."""
        x, y = view.to_page(px, py)
        if state["tool"] in ("X", "~"):
            if g.manual_score(db(), copy, it) is not None:
                ui.notify("Manual score: no marks (turn it off to mark)", timeout=1500)
                return
            done(("mark", g.add_mark(db(), copy, it, view.page, x, y, state["tool"])))
            redraw(copy)
        elif state["tool"] in ("comment", "note"):
            near = [c for c in g.comments_of(db(), copy, it)
                    if c["page"] == view.page and abs(c["x"] - x) + abs(c["y"] - y) < 6]
            existing = near[0] if near else None
            if state["tool"] == "comment" and existing is None and state.get("prefill"):
                text, sug = state.pop("prefill")   # sent by the Place button: put as it is, no box
                show_ghost_text(None)
                g.add_comment(db(), copy, it, view.page, x, y, text, "inline", suggestion=sug, save=False)
                redraw(copy)
            elif state["tool"] == "comment" and host is not None and (existing is None or existing["mode"] == "inline"):
                live_comment(copy, it, view, x, y, host, existing)   # written there, on the image
            else:   # a note (numbered), or a numbered comment to edit: the dialog
                comment_dialog(copy, it, view, x, y, existing,
                               "numbered" if state["tool"] == "note" else "inline")
        elif state["tool"] == "pen":
            handwriting_dialog(copy, it, view)
        elif state["tool"] == "zoom":
            store = db()
            zoom_dialog(view, g.shown_marks(store, copy, it), g.comments_of(store, copy, it),
                        g.handwriting_of(store, copy, it), (px / (view.w * PX_PER_MM), py / (view.sh * PX_PER_MM)))
        elif state["tool"] == "erase":
            erase_near(copy, it, view.page, x, y)
        # the finger: nothing

    def redraw(copy: int) -> None:
        """After a change on `copy`: in Compare only its row, else the answer and its header."""
        row = state.get("compare_rows", {}).get(copy) if state["compare"] else None
        (row.refresh if row else refresh_answer)()

    stamps: dict[int, tuple] = {}   # data-stamp key -> (copy, item, view) of an answer image shown

    def stampable(element, copy: int, it: g.Item, view: View):
        """Lets the Stamp pen (tablet) find which answer an image shows."""
        if len(stamps) > 1000:
            stamps.clear()
        key = len(stamps) + 1 + max(stamps, default=0)
        stamps[key] = (copy, it, view)
        return element.props(f"data-stamp={key}")

    def stamped(e) -> None:
        """The Stamp pen wrote on an answer (JS: omr_stamp): one stroke a ~, two an X, placed at the
        middle of the writing, like a tapped mark."""
        a = e.args
        found = stamps.get(a.get("key"))
        if not found or state["tool"] != "stamp" or state.get("locked"):
            return
        copy, it, view = found
        kind = stamp_kind(a["n"], a["w"] * view.w, a["h"] * view.sh)
        if kind is None or g.manual_score(db(), copy, it) is not None:
            return
        state["copy"] = copy
        done(("mark", g.add_mark(db(), copy, it, view.page, *view.to_page(a["cx"] * view.w * PX_PER_MM,
                                                                          a["cy"] * view.sh * PX_PER_MM), kind)))
        redraw(copy)
    if mode:
        ui.on("omr_stamp", stamped)

    def compare_view(store, it: g.Item, cs: list[int]) -> None:
        """Compare: the item's answer in every copy (Hide confirmed doesn't apply), one below the
        other, graded there with the same tools; each copy's line: open it alone, its life bar,
        and at the right 0 points and Confirm as switches. A change redraws only that copy's row.
        The images load as they scroll into view (the tap's place computed in the browser)."""
        px_per_mm = DISPLAY[CTX.settings["display"]]
        state["compare_rows"] = {}

        def open_copy(c: int) -> None:
            state["copy"] = c
            if c not in item_copies():   # a confirmed answer, hidden in the grading view: shown
                state["hide_switch"].set_value(False)
            compare.set_value(False)   # its on_change redraws

        def tapped(c: int, view: View, e) -> None:
            state["copy"] = c   # the copy worked on: undo, and the one shown on leaving Compare
            fx, fy = e.args
            use_tool(c, it, view, fx * view.w * PX_PER_MM, fy * view.sh * PX_PER_MM, e.sender)

        def switched(c: int, what: str, on: bool) -> None:
            state["copy"] = c
            (g.set_zero if what == "zero" else g.set_done)(db(), c, it, on)
            redraw(c)

        for c in cs:
            @ui.refreshable
            def row(c: int = c) -> None:
                store = db()
                sh = g.sheet(store, c)
                st = g.student(store, sh["identifier"]) if sh and state["names"] else None
                with ui.column().classes("w-full max-w-7xl gap-1 pb-3 border-b").mark(f"compare-{c}"):
                    with ui.row().classes("w-full items-center gap-2 no-wrap"):
                        ui.button(icon="open_in_full", on_click=lambda: open_copy(c)) \
                            .props("flat dense round" + big).mark(f"open-{c}").tooltip("Grade it alone")
                        ui.label(f"Copy {c}").classes("font-bold")
                        if st:
                            ui.label(f"{st['first_name']} {st['last_name']}").classes("text-grey-8")
                        if not scanned(store, c, it):
                            ui.label("page missing from the scan").classes("text-sm text-negative")
                            return
                        score = g.sheet_score(store, c, [it])
                        points = score.items[it.key]
                        manual = g.manual_score(store, c, it)
                        if it.separate:   # on a separate sheet: the manual score only, no bar
                            ui.icon("description", color="primary" if manual is not None else "grey-6",
                                    size="sm").classes("ml-4 shrink-0").tooltip("Answered on a separate sheet")
                        elif manual is not None:   # a manual score: a lightning in place of the bar
                            ui.icon("bolt", color="primary", size="sm").classes("ml-4 shrink-0") \
                                .tooltip("Manual score: the marks don't count")
                        elif hearts_style():
                            with ui.element("div").classes("ml-4 shrink-0"):
                                ui.html(life_hearts(score.errors[it.key], it.error_budget, 2), sanitize=False)
                                ui.tooltip(f"{score.errors[it.key]:g} / {it.error_budget:g} errors")
                        else:
                            with ui.element("div").classes("w-32 h-2 rounded-full bg-red-5 overflow-hidden ml-4 shrink-0"):
                                ui.element("div").classes("h-full bg-positive").style(
                                    f"width: {100 * points / it.weight if it.weight else 100:.1f}%")
                                ui.tooltip(f"{score.errors[it.key]:g} / {it.error_budget:g} errors")
                        if it.separate and manual is None:
                            ui.label("no score yet").classes("text-sm text-grey-7")
                        elif hearts_style() and manual is None:
                            if not mode:
                                ui.label(life_label(score.errors[it.key], it.error_budget, points)).classes("text-sm")
                        else:
                            ui.label(f"{points:.2f} / {it.weight:g} w.pts").classes("text-sm")
                        ui.space()
                        ui.button(icon="bolt", on_click=lambda: toggle_manual(c, it, lambda: redraw(c))) \
                            .props(("unelevated color=primary" if manual is not None else "outline color=grey-8")
                                   + " dense" + big).mark(f"manual-{c}") \
                            .tooltip("Type the score of this answer, in place of the marks")
                        if not it.separate:
                            ui.switch("0 points", value=g.is_zero(store, c, it),
                                      on_change=lambda e: switched(c, "zero", e.value)) \
                                .props("dense color=negative" + (" disable" if manual is not None else ""))
                        ui.switch("Confirm", value=score.status[it.key] == "done",
                                  on_change=lambda e: switched(c, "done", e.value)) \
                            .props("dense color=positive" + ("" if g.can_confirm(store, c, it) else " disable"))
                    if it.separate:   # nothing cut out: no image
                        return
                    views = views_of(c, it)
                    if not views:
                        ui.label("Not read yet: open it to read it.").classes("text-sm text-grey-7")
                    marks, comments = g.shown_marks(store, c, it), g.comments_of(store, c, it)
                    hands = g.handwriting_of(store, c, it)
                    for view in views:
                        # the overlay in the grading view's coordinates (PX_PER_MM), over a lazy image;
                        # a tap sends its place as a share of the figure's size
                        stampable(answer_figure(view, marks, comments, hands, f"{view.w * px_per_mm:.0f}px"), c, it, view) \
                            .style("max-width: 100%").classes("cursor-crosshair omr-answer-image").mark(f"figure-{c}") \
                            .on("click", lambda e, view=view: tapped(c, view, e),
                                js_handler="(e) => { const r = e.currentTarget.getBoundingClientRect(); "
                                           "emit((e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height); }")
            row()
            state["compare_rows"][c] = row

    def answer_figure(view: View, marks, comments, hands, width: str):
        """The answer image with its marks and comments drawn over it, read-only, `width` wide."""
        w, h = view.w * PX_PER_MM, view.sh * PX_PER_MM
        with ui.element("div").classes("relative border omr-crop").style(   # omr-crop: the negative crops' switch
                f"width: {width}; aspect-ratio: {w:.0f} / {h:.0f}") as figure:
            ui.element("img").props(f'src="{media(view.shown)}" loading="lazy"') \
                .classes("absolute inset-0 w-full h-full")
            ui.html(f'<svg viewBox="0 0 {w:.0f} {h:.0f}" preserveAspectRatio="none" '
                    f'class="absolute inset-0 w-full h-full">{svg_overlay(view, marks, comments, hands)}</svg>',
                    sanitize=False).classes("absolute inset-0 w-full h-full")
        return figure

    def zoom_dialog(view: View, marks, comments, hands, at: tuple[float, float] = (0.5, 0.5),
                    start: float = ZOOM_START) -> None:
        """The zoom tool: the answer read-only, opened at `start` (ZOOM_START) times the dialog's width and
        scrolled to centre the tapped place `at` (shares of the image's width and height); pinched with
        two fingers or enlarged with + / − (it then scrolls). The page button of answer pages opens it at
        the dialog's width (start 1), at the top of the image (at y 0)."""
        with ui.dialog().props("full-width") as dialog, ui.card().classes("w-full gap-2"):
            with ui.row().classes("items-center w-full gap-1"):
                ui.button(icon="zoom_out", on_click=lambda: resize(1 / 1.5)).props("flat dense" + big)
                ui.button(icon="zoom_in", on_click=lambda: resize(1.5)).props("flat dense" + big)
                ui.space()
                ui.button(icon="close", on_click=dialog.close).props("flat dense" + big)
            # one finger scrolls, two fingers enlarge the answer (not the page): below
            with ui.element("div").classes("w-full overflow-auto").style(
                    "max-height: 80vh; touch-action: pan-x pan-y") as box:
                figure = answer_figure(view, marks, comments, hands, f"{100 * start:.0f}%")
        # the width as a percentage of the box, 100–400 %
        size = f"(f, k) => f.style.width = Math.max(100, Math.min(400, (parseFloat(f.style.width) || 100) * k)) + '%'"

        def resize(k: float) -> None:
            ui.run_javascript(f"({size})(getHtmlElement({figure.id}), {k})")
        dialog.on("show", lambda: ui.run_javascript(f"""
            const box = getHtmlElement({box.id}), fig = getHtmlElement({figure.id}), size = {size};
            const gap = e => Math.hypot(e.touches[0].clientX - e.touches[1].clientX,
                                        e.touches[0].clientY - e.touches[1].clientY);
            let last = null;
            box.addEventListener('touchstart', e => {{ if (e.touches.length == 2) last = gap(e); }}, {{passive: true}});
            box.addEventListener('touchmove', e => {{
              if (e.touches.length != 2 || !last) return;
              e.preventDefault();
              const now = gap(e); size(fig, now / last); last = now;
            }}, {{passive: false}});
            box.addEventListener('touchend', e => {{ if (e.touches.length < 2) last = null; }});
            // the tapped place in the middle of the box (the browser keeps it within the scrollable part)
            requestAnimationFrame(() => {{
              box.scrollLeft = {at[0]} * fig.offsetWidth - box.clientWidth / 2;
              box.scrollTop = {at[1]} * fig.offsetHeight - box.clientHeight / 2;
            }});"""))
        open_once(dialog)

    def done(action: tuple[str, int]) -> None:
        """An action on the current answer, for undo: ("mark", id) or ("hand", id)."""
        state.setdefault("actions", {}).setdefault((state["copy"], state["item"].key), []).append(action)

    def handwriting_dialog(copy: int, it: g.Item, view: View) -> None:
        """The pen tool: the answer at full width with a canvas over it. The stylus writes in red,
        HAND_PEN_MM wide on the page whatever the zoom (the mouse too, on the PC); fingers never
        write: one pans, two zoom. Until Save: a fine eraser, and undo stroke by stroke (the
        strokes kept and replayed). Earlier handwriting shows under the canvas. It opens zoomed ×2
        in portrait (scrolled to the left), at the dialog's width in landscape. Save: the ink as
        one handwriting (g.add_handwriting), which Grading's eraser removes whole."""
        store = db()
        view = shown_taller(store, view, copy, it, always=True)   # room to write, whatever Larger crops says
        marks, comments, hands = (g.shown_marks(store, copy, it), g.comments_of(store, copy, it),
                                  g.handwriting_of(store, copy, it))
        width, height = round(view.w * HAND_PX_PER_MM), round(view.sh * HAND_PX_PER_MM)
        with ui.dialog().props("full-width persistent") as dialog, ui.card().classes("w-full gap-2"):
            with ui.row().classes("items-center w-full gap-1"):
                IconToggle({"pen": ("", "edit"), "erase": ("", "sym_o_ink_eraser")}, value="pen",
                           on_change=lambda e: call(f"set('{e.value}')")).props("size=lg").classes("omr-tools")
                bold = ui.button(icon="format_bold", on_click=lambda: set_bold(not state.get("bold", False))) \
                    .props("dense" + big).mark("bold")
                ui.button(icon="undo", on_click=lambda: call("undo()")).props("flat dense" + big)
                ui.button(icon="zoom_out", on_click=lambda: call("zoom(1 / 1.5)")).props("flat dense" + big)
                ui.button(icon="zoom_in", on_click=lambda: call("zoom(1.5)")).props("flat dense" + big)
                ui.space()
                ui.button("Cancel", on_click=dialog.close).props("flat")
                ui.button("Save", icon="check", on_click=lambda: save()).props("unelevated color=positive")
            # touch-action none: the page neither scrolls nor zooms under the pen; fingers handled below
            with ui.element("div").classes("w-full overflow-auto").style("max-height: 80vh; touch-action: none") as box:
                figure = answer_figure(view, marks, comments, hands, "100%")
                with figure:
                    canvas = ui.element("canvas").props(f"width={width} height={height}") \
                        .classes("absolute inset-0 w-full h-full")
                    # above it, the live end of the stroke (to the pen tip), redrawn at each move; not saved
                    tip = ui.element("canvas").props(f"width={width} height={height}") \
                        .classes("absolute inset-0 w-full h-full").style("pointer-events: none")

        def call(js: str) -> None:
            ui.run_javascript(f"getHtmlElement({canvas.id}).omr.{js}")

        def set_bold(on: bool, tell: bool = True) -> None:
            """Bold: the next strokes HAND_PEN_MM wide, else half (remembered while the page is open)."""
            state["bold"] = on
            bold.props(remove="flat unelevated").props("unelevated color=primary" if on else "flat")
            if tell:
                call(f"bold({'true' if on else 'false'})")
        set_bold(state.get("bold", False), tell=False)

        async def save() -> None:
            url = await ui.run_javascript(f"const c = getHtmlElement({canvas.id}); "
                                          "return c.omr.empty() ? '' : c.toDataURL('image/png')", timeout=30)
            if url:
                hand = g.add_handwriting(db(), copy, it, view.page, view.x, view.sy,
                                         base64.b64decode(url.split(",", 1)[1]), HAND_PX_PER_MM)
                if hand is not None:
                    done(("hand", hand))
            dialog.close()
            redraw(copy)
        dialog.on("show", lambda: ui.run_javascript(f"""
            const box = getHtmlElement({box.id}), fig = getHtmlElement({figure.id}), cv = getHtmlElement({canvas.id});
            const tcv = getHtmlElement({tip.id}), tctx = tcv.getContext('2d');
            const ctx = cv.getContext('2d'), ppm = {HAND_PX_PER_MM}, wide = {{pen: {HAND_PEN_MM} * ppm, erase: {HAND_ERASER_MM} * ppm}};
            const S = {{mode: 'pen', bold: {'true' if state.get("bold", False) else 'false'}, strokes: [], cur: null,
                       fingers: new Map(), gap: null}};
            const at = e => {{ const r = cv.getBoundingClientRect();
                               return [(e.clientX - r.left) * cv.width / r.width, (e.clientY - r.top) * cv.height / r.height]; }};
            const ink = (st, c = ctx) => {{
              c.globalCompositeOperation = st.erase ? 'destination-out' : 'source-over';
              c.strokeStyle = '#d00000'; c.lineWidth = st.erase ? wide.erase : wide.pen * (st.bold ? 1 : 0.5);
              c.lineCap = c.lineJoin = 'round';
            }};
            // smooth strokes whatever the pen's sampling: each point the control of a curve from the
            // middle of the segment before it to the middle of the one after. A curve waits for the
            // next point, so the rest, to the pen tip, is drawn straight on the canvas above (tip),
            // replaced at each move: no lag, and nothing of it saved
            const mid = (a, b) => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
            const piece = (st, k) => {{   // the stroke's piece up to its point k
              const p = st.pts; ink(st); ctx.beginPath();
              if (k < 2) {{ ctx.moveTo(...p[0]); const m = mid(p[0], p[k]); ctx.lineTo(m[0] + 0.01, m[1]); }}
              else {{ ctx.moveTo(...mid(p[k - 2], p[k - 1])); ctx.quadraticCurveTo(...p[k - 1], ...mid(p[k - 1], p[k])); }}
              ctx.stroke();
            }};
            const end = (st, c) => {{   // from the last curve to the pen tip
              const p = st.pts, n = p.length;
              if (n > 1) {{ ink(st, c); c.beginPath(); c.moveTo(...mid(p[n - 2], p[n - 1])); c.lineTo(...p[n - 1]); c.stroke(); }}
            }};
            const live = st => {{ tctx.clearRect(0, 0, tcv.width, tcv.height); if (!st.erase) end(st, tctx); }};
            const finish = st => {{ end(st, ctx); tctx.clearRect(0, 0, tcv.width, tcv.height); }};   // the pen lifts
            const redraw = () => {{
              ctx.clearRect(0, 0, cv.width, cv.height);
              for (const st of S.strokes) {{ st.pts.forEach((_, k) => piece(st, k)); finish(st); }}
            }};
            const zoom = k => {{ fig.style.width = Math.max(100, Math.min(400, (parseFloat(fig.style.width) || 100) * k)) + '%'; }};
            const gapOf = () => {{ const [a, b] = [...S.fingers.values()]; return Math.hypot(a[0] - b[0], a[1] - b[1]); }};
            cv.addEventListener('pointerdown', e => {{
              if (e.pointerType == 'touch') {{ S.fingers.set(e.pointerId, [e.clientX, e.clientY]);
                                              S.gap = S.fingers.size == 2 ? gapOf() : null; return; }}
              e.preventDefault(); cv.setPointerCapture(e.pointerId);   // the stylus (or the mouse) writes
              S.cur = {{erase: S.mode == 'erase', bold: S.bold, pts: [at(e)]}}; S.strokes.push(S.cur);
              piece(S.cur, 0);
            }});
            cv.addEventListener('pointermove', e => {{
              if (e.pointerType == 'touch') {{
                const last = S.fingers.get(e.pointerId); if (!last) return;
                if (S.fingers.size == 1) {{ box.scrollLeft -= e.clientX - last[0]; box.scrollTop -= e.clientY - last[1]; }}
                S.fingers.set(e.pointerId, [e.clientX, e.clientY]);
                if (S.fingers.size == 2 && S.gap) {{ const now = gapOf(); zoom(now / S.gap); S.gap = now; }}
                return;
              }}
              if (!S.cur) return;
              for (const c of (e.getCoalescedEvents ? e.getCoalescedEvents() : [e])) {{
                S.cur.pts.push(at(c)); piece(S.cur, S.cur.pts.length - 1);
              }}
              live(S.cur);
            }});
            const up = e => {{ if (e.pointerType == 'touch') {{ S.fingers.delete(e.pointerId); S.gap = null; }}
                               else if (S.cur) {{ finish(S.cur); S.cur = null; }} }};
            cv.addEventListener('pointerup', up); cv.addEventListener('pointercancel', up);
            // in portrait, opens at twice the width, from the left; in landscape at the dialog's width
            fig.style.width = matchMedia('(orientation: portrait)').matches ? '200%' : '100%'; box.scrollLeft = 0;
            cv.omr = {{set: m => {{ S.mode = m; }}, bold: b => {{ S.bold = b; }}, undo: () => {{ S.strokes.pop(); redraw(); }}, zoom,
                       empty: () => !S.strokes.some(st => !st.erase)}};"""))
        open_once(dialog)

    def undo_mark() -> None:
        """The answer's last action undone (the undo button, z): a mark or a handwriting added
        here; with none, its last X or ~ mark."""
        if state["copy"] is None:
            return
        copy, it = state["copy"], state["item"]
        actions = state.setdefault("actions", {}).get((copy, it.key), [])
        # (with a manual score the marks stay shown but don't count: none undone by the history)
        marks = set() if g.manual_score(db(), copy, it) is not None else {m["id"] for m in g.marks_of(db(), copy, it)}
        hands = {h["id"] for h in g.handwriting_of(db(), copy, it)}
        while actions:   # skipping those erased meanwhile
            kind, ident = actions.pop()
            if ident in (marks if kind == "mark" else hands):
                (g.delete_mark if kind == "mark" else g.delete_handwriting)(db(), ident)
                redraw(copy)
                return
        made = [m for m in g.shown_marks(db(), copy, it) if m["kind"] in ("X", "~")]
        if not made:
            ui.notify("Nothing to undo", timeout=800)
            return
        g.delete_mark(db(), made[-1]["id"])
        redraw(copy)

    def erase_near(copy: int, it: g.Item, page: int, x: float, y: float) -> None:
        store = db()
        near = [(math.hypot(m["x"] - x, m["y"] - y), "mark", m["id"]) for m in g.shown_marks(store, copy, it)
                if m["page"] == page and m["kind"] != g.MANUAL]
        near += [(math.hypot(c["x"] - x, c["y"] - y), "comment", c["id"]) for c in g.comments_of(store, copy, it)
                 if c["page"] == page]
        near = [n for n in near if n[0] < ERASE_RADIUS_MM]   # the disk the eraser shows under the pointer
        if not near:   # a handwriting goes whole, when the tap touches its ink
            hand = g.handwriting_at(store, copy, it, page, x, y)
            if hand is None:
                ui.notify("Nothing to erase here", timeout=800)
            else:
                g.delete_handwriting(store, hand)
                redraw(copy)
            return
        _, kind, ident = min(near)
        (g.delete_mark if kind == "mark" else g.delete_comment)(store, ident)
        redraw(copy)

    def place_comment(copy: int, it: g.Item, view: View, text: str) -> None:
        """The comment box's text as a comment: the Comment tool, its next click on an answer puts
        that text there as it is, with no box (the box on the page keeps its text)."""
        if not (text or "").strip():
            ui.notify("Empty comment", timeout=800)
            return
        draft = g.draft(db(), copy, it, view.n)
        # still the generated text (maybe edited): record the model and its raw output
        sug = (draft["model"], draft["raw"]) if draft["model"] else None
        state["prefill"] = (text, sug)
        show_ghost_text(text)
        tool.set_value("comment")
        ui.notify("Click on the answer where the comment goes", timeout=2500)

    def live_comment(copy: int, it: g.Item, view: View, x: float, y: float, host, existing=None) -> None:
        """An inline comment written on the image, like a text area on a slide: a box at the click
        (the comment's place for an existing one), Enter or leaving it saves, Escape cancels. A
        comment sent by the box beside the Auto comment doesn't come here (use_tool puts it as it is)."""
        if existing:
            x, y = existing["x"], existing["y"]
        px, py = view.to_px(x, y)
        left = min(max(100 * px / (view.w * PX_PER_MM), 0), 100)   # the box keeps its width and may run over the image's edge
        top = min(max(100 * py / (view.sh * PX_PER_MM), 0), 95)
        origin = {"text": existing["text"] if existing and existing["text"] in RECENT_COMMENTS else None}
        menu_open: list = []   # while the list of used comments is open, leaving the box doesn't save
        # on a tablet the box is a dialog in the middle of the page (the soft keyboard would hide a box on the image)
        dialog = None
        with host:
            if mode:
                dialog = ui.dialog()
                with dialog, ui.card().classes("w-[36rem] max-w-full gap-2") as holder:
                    ui.label("Inline comment").classes("font-bold")
            else:
                holder = host
            with holder:
                box = ui.textarea(value=existing["text"] if existing else "", placeholder="Comment") \
                    .props("dense outlined autofocus autogrow" + ("" if mode else " bg-color=white")).mark("live-comment")
                if mode:
                    box.classes("w-full")
                else:
                    box.classes("absolute").style(f"left: {left:.2f}%; top: {top:.2f}%; z-index: 20; width: 22rem")
                if RECENT_COMMENTS:   # a combo box: the box and, at its right, the comments already used
                    with box.add_slot("append"):
                        ui.button(icon="arrow_drop_down").props("flat dense round").mark("live-comment-list") \
                            .on("pointerdown", lambda: menu_open.append(1))
                        with ui.menu().on("hide", lambda: (menu_open.clear(), None if finished else box.run_method("focus"))):
                            for used in RECENT_COMMENTS[:30]:
                                ui.menu_item(used.replace("\n", " ⏎ ")[:80], on_click=lambda used=used: pick(used)) \
                                    .mark("live-comment-used")
                if mode:
                    with ui.row().classes("w-full items-center"):
                        ui.space()
                        ui.button("Cancel", on_click=lambda: finish(False)).props("flat")
                        ui.button("Save", on_click=lambda: finish(True)).props("color=primary").mark("live-comment-save")

        def pick(used: str) -> None:
            box.set_value(used)
            origin["text"] = used   # edited and saved, it updates this remembered comment
        finished = []

        def finish(save: bool) -> None:
            if finished:
                return
            finished.append(True)
            text = (box.value or "").strip()
            if dialog:
                dialog.close()
            box.delete()
            if not (save and text):
                return
            g.remember_comment(RECENT_COMMENTS, text, origin["text"])
            if existing:
                g.update_comment(db(), existing["id"], text, existing["mode"])
            else:
                g.add_comment(db(), copy, it, view.page, x, y, text, "inline",
                              save=False)
            redraw(copy)
        # Enter saves, Shift+Enter starts a new line
        box.on("keydown.enter", lambda: finish(True),
               js_handler="(e) => { if (!e.shiftKey) { e.preventDefault(); emit(); } }")
        box.on("keydown.escape", lambda: finish(False))
        if dialog:
            dialog.on("hide", lambda: finish(False))   # dismissed outside: cancelled
            dialog.open()
        else:
            box.on("blur", lambda: None if menu_open else finish(True))

    def saved_comment_select(it: g.Item, box) -> None:
        """The item's saved comments ("Add and save"), most used first: picking one writes it into `box`.
        Each exam starts with none (they live in its store)."""
        library = g.comment_library(db(), it)
        options = {t: t[:60] + ("…" if len(t) > 60 else "") for t in library}

        def pick(e) -> None:
            if e.value:
                box.set_value(e.value)
                select.set_value(None)

        select = ui.select(options, value=None, on_change=pick,
                           label="Saved comments" if library else "No saved comments yet"
                           ).classes("w-full text-sm").props("outlined dense options-dense")
        select.set_enabled(bool(library))

    def comment_dialog(copy: int, it: g.Item, view: View, x: float, y: float, existing=None,
                       default_mode: str | None = None) -> None:
        draft = g.draft(db(), copy, it, view.n) if view.n else {"text": "", "model": None, "raw": None}
        with ui.dialog() as dialog, ui.card().classes("w-[40rem]"):
            ui.label(f"Comment on {it.label}, copy {copy}").classes("font-bold")
            text = ui.textarea(value=existing["text"] if existing else draft["text"]
                               ).classes("w-full").props("autofocus")
            mode = ui.toggle({"inline": "inline (on the page)", "numbered": "numbered [n] + feedback sheet"},
                             value=existing["mode"] if existing else default_mode or it.comment_mode)
            saved_comment_select(it, text)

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
                g.remember_comment(RECENT_COMMENTS, text.value)
                dialog.close()
                redraw(copy)

            with ui.row().classes("items-center w-full"):
                ui.space()
                ui.button("Cancel", on_click=dialog.close).props("flat")
                if existing:
                    ui.button("Update", on_click=lambda: add(False)).props("color=primary")
                else:
                    ui.button("Add", on_click=lambda: add(False)).props("outline color=primary")
                    ui.button("Add and save", on_click=lambda: add(True)).props("color=primary")
        open_once(dialog)

    def show_verdict(box, copy: int, it: g.Item, view: View) -> None:
        """The comment box tinted red, with a "Model: wrong" label, while it holds the comment of a
        model that judged the answer wrong (a hint only: it changes no mark and asks for no check)."""
        if g.verdict(db(), copy, it, view.n) is False:
            box.props('bg-color=red-1 label="Model: wrong"')
        else:
            box.props(remove="bg-color label")

    def comment_edited(text: str | None, copy: int, it: g.Item, view: View, box) -> None:
        g.set_draft(db(), copy, it, view.n, text or "")
        show_verdict(box, copy, it, view)

    async def auto_generate(copy: int, it: g.Item, view: View, box, tbox, button, refresh: bool = False) -> None:
        """Comment from the local model, written into the comment box: on the text of the
        transcription box, or, if that is empty, on a transcription made now; without a box (a
        blank, blank_row), on the stored transcription (made if missing); a sketch from its image."""
        job = claim_model("comment", f"{it.label}, copy {copy}", 1)
        if not job:
            return
        button.props("loading")
        try:
            if view.sketch:
                sug, _ = await generate_comment(copy, it, view)
            else:
                text = (tbox.value or "").strip() if tbox else ""
                sug, answer_text = await generate_comment(
                    copy, it, view, text or await transcription_of(copy, it, view, again=tbox is not None))
                if tbox:
                    tbox.set_value(answer_text)
            box.set_value(sug)
            show_verdict(box, copy, it, view)
            job["done"] = 1
        except OllamaCancelled:
            job["cancel"] = True
        except OllamaTimeout as e:
            job["error"] = "timed out"
            ui.notify(f"The model timed out: {e} (timeouts in Settings)", type="warning")
        except (OllamaError, ValueError) as e:
            job["error"] = "model not available"
            ui.notify(f"Model not available: {e}", type="negative")
        finally:
            job["running"] = False
            button.props(remove="loading")
        if refresh:   # a fill the gaps: the gaps transcribed for the comment shown in its list
            refresh_answer()

    async def auto_generate_pages(copy: int, it: g.Item, views: list, box, button) -> None:
        """Auto comment of an item of answer pages: written from the transcription of every page (each made
        if missing), joined, and put in the comment box of the last page."""
        job = claim_model("comment", f"{it.label}, copy {copy}", 1)
        if not job:
            return
        button.props("loading")
        try:
            texts = [await transcription_of(copy, it, v) for v in views if not v.sketch]
            sug, _ = await generate_comment(copy, it, views[-1], "\n\n".join(t.strip() for t in texts if t and t.strip()))
            box.set_value(sug)
            show_verdict(box, copy, it, views[-1])
            job["done"] = 1
        except OllamaCancelled:
            job["cancel"] = True
        except OllamaTimeout as e:
            job["error"] = "timed out"
            ui.notify(f"The model timed out: {e} (timeouts in Settings)", type="warning")
        except (OllamaError, ValueError) as e:
            job["error"] = "model not available"
            ui.notify(f"Model not available: {e}", type="negative")
        finally:
            job["running"] = False
            button.props(remove="loading")

    async def transcribe_one(copy: int, it: g.Item, view: View, redraw: bool = True) -> None:
        job = claim_model("transcribe", f"{it.label}, copy {copy}", 1)
        if not job:
            return
        try:
            await transcription_of(copy, it, view, again=True)
            job["done"] = 1
        except OllamaCancelled:
            job["cancel"] = True
        except OllamaTimeout as e:
            job["error"] = "timed out"
            ui.notify(f"Transcription timed out: {e} (timeout in Settings)", type="warning")
        except OllamaError as e:
            job["error"] = "model not available"
            ui.notify(f"Model not available: {e}", type="negative")
        finally:
            job["running"] = False
        if redraw:
            refresh_answer()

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
        if not e.action.keydown or state.get("shortcuts_open") or state.get("locked") or client.id in PAUSED:
            return
        key = str(e.key.name if hasattr(e.key, "name") else e.key)
        if e.modifiers.ctrl or e.modifiers.meta or e.modifiers.alt:
            return   # the browser's own shortcuts (copy, reload...)
        elif key in ("h", "H"):
            shortcuts_dialog()
        elif key == "v":
            compare.set_value(not state["compare"])
        elif key in ("ArrowDown", "ArrowUp"):
            arrow(step_item, 1 if key == "ArrowDown" else -1)
        elif key in TOOL_KEYS:
            tool.set_value(TOOL_KEYS[key])
        elif key == "z":
            undo_mark()
        elif key == "0" and state["copy"] is not None and not state["item"].separate \
                and g.manual_score(db(), state["copy"], state["item"]) is None:
            set_zero(not g.is_zero(db(), state["copy"], state["item"]))
        elif key == "d" and state["copy"] is not None:
            toggle_manual(state["copy"], state["item"], refresh_answer)
        elif (key == "c" or e.key.enter) and state.get("done_button"):
            # (ignored while typing in a comment or transcription box: ui.keyboard's default)
            await set_done(g.answer_status(db(), state["copy"], state["item"]) != "done")
        elif e.key.enter and state.get("next_item"):   # the item is fully confirmed: the next one to grade
            jump(state["next_item"])
        elif key in ("ArrowRight", "ArrowLeft"):
            arrow(go, 1 if key == "ArrowRight" else -1)
        elif key == "n":
            go(1)
        elif key == "p":
            go(-1)

    ui.keyboard(on_key=on_key)
    # the grid shown for a moment after an arrow (flash_map); never catches the mouse
    minimap = ui.html("", sanitize=False).classes("omr-minimap").style(
        "position: fixed; right: 16px; bottom: 16px; z-index: 3000; opacity: 0; pointer-events: none; "
        "background: white; padding: 6px; border-radius: 6px; box-shadow: 0 2px 8px rgba(0, 0, 0, 0.25)")

    def show_ghost_text(text: str | None) -> None:
        """The pointer's preview of a comment shows this text (up to 6 lines) instead of "text"."""
        lines = g.wrap_comment(text, CTX.settings["comment_wrap"])[:6] if text else None
        ui.run_javascript(f"window.omrGhostText = {json.dumps(lines)}")

    def tell_tool(value: str) -> None:
        if value != "comment":
            state.pop("prefill", None)   # the text sent by a Place button waits for the Comment tool only
            show_ghost_text(None)
        ui.run_javascript(f"window.omrTool = {value!r}")

    # X, ~ and a comment ("text") previewed at half opacity under a hovering mouse or stylus (a finger
    # doesn't hover), as large as the mark will be: svg_overlay's shapes, in the image's own pixels (PX_PER_MM) scaled
    # to the image as shown
    ui.add_body_html(f"""<script>
    (() => {{
      window.omrTool = '{"stamp" if mode else "X"}';
      const ghost = document.createElement('div');
      ghost.style.cssText = 'position: fixed; pointer-events: none; opacity: 0.5; display: none; z-index: 9000';
      document.addEventListener('DOMContentLoaded', () => document.body.appendChild(ghost));
      const d = {1.8 * PX_PER_MM:.1f}, shapes = {{
        'X': `<path d="M${{-d}},${{-d}} L${{d}},${{d}} M${{-d}},${{d}} L${{d}},${{-d}}" stroke="#d00" stroke-width="7" />`,
        '~': '<text x="0" y="20" fill="#d00" font-size="90" font-weight="bold" text-anchor="middle">~</text>',
        // the eraser: the disk within which it takes a mark or a comment
        'erase': `<circle r="{ERASE_RADIUS_MM * PX_PER_MM:.1f}" fill="{SCREEN_ONLY}" fill-opacity="0.5" stroke="{SCREEN_ONLY}" stroke-width="2" />`,
        // a comment: where its text will start (an inline one's top left); the text a Place button sent, if any
        'comment': () => {{
          const pin = '<path d="{PIN_PATH}" fill="{SCREEN_ONLY}" stroke="#fff" stroke-width="2" /><circle cy="-25" r="4" fill="#fff" />';
          const lines = window.omrGhostText || ['text'], esc = t => t.replace(/&/g, '&amp;').replace(/</g, '&lt;');
          return pin + '<text y="26" font-size="30" fill="#b45309" stroke="#fff" stroke-width="6" paint-order="stroke">'
            + lines.map((t, i) => `<tspan x="0" dy="${{i ? 34 : 0}}">${{esc(t) || '&#160;'}}</tspan>`).join('') + '</text>';
        }},
        // a note: its number in an orange disk
        'note': '<circle r="22" fill="#f90" stroke="#d00" stroke-width="3" /><text y="11" font-size="32" text-anchor="middle">n</text>'}};
      document.addEventListener('pointermove', e => {{
        const area = e.pointerType != 'touch' && e.buttons == 0 && shapes[window.omrTool]
                     && e.target.closest && e.target.closest('.omr-answer-image');
        const img = area && area.querySelector('img');
        if (!img || !img.naturalWidth) {{ ghost.style.display = 'none'; return; }}
        const k = area.getBoundingClientRect().width / img.naturalWidth, half = 100 * k;
        const shape = shapes[window.omrTool];
        ghost.innerHTML = `<svg width="${{2 * half}}" height="${{2 * half}}" viewBox="-100 -100 200 200" style="overflow: visible">${{typeof shape == 'function' ? shape() : shape}}</svg>`;
        Object.assign(ghost.style, {{display: 'block', left: (e.clientX - half) + 'px', top: (e.clientY - half) + 'px'}});
      }});
      document.addEventListener('pointerleave', () => {{ ghost.style.display = 'none'; }});
    }})();
    </script>""")

    if mode:
        # on the tablet: two fingers swiping sideways change the answer (left: the next one), up or
        # down the item (up: the next one); one finger scrolls; not the pen (kept for marks and
        # handwriting); a tap still places a mark. Touch events for the movement (pointer
        # events are cancelled when the browser pans), the last pointerdown for finger or pen (iPad:
        # touchType too); not in a dialog (the zoom dialog pinches) or a text box
        def swipe(e) -> None:
            if state.get("locked") or state["compare"]:
                return
            if e.args in ("left", "right"):
                go(1 if e.args == "left" else -1)
            else:
                step_item(1 if e.args == "up" else -1)
        ui.on("omr_swipe", swipe)
        swipe_help()
        ui.add_body_html("""<script>
        (() => {
          let kind = 'touch', start = null;
          const mid = ts => ({x: (ts[0].clientX + ts[1].clientX) / 2, y: (ts[0].clientY + ts[1].clientY) / 2,
                              gap: Math.hypot(ts[0].clientX - ts[1].clientX, ts[0].clientY - ts[1].clientY)});
          const here = e => !e.target.closest('.q-dialog, textarea, input, .q-footer, .q-header')
                            && e.target.closest('.q-page');
          document.addEventListener('pointerdown', e => { kind = e.pointerType; }, true);
          document.addEventListener('gesturestart', e => { if (here(e)) e.preventDefault(); });   // Safari's pinch
          document.addEventListener('touchstart', e => {
            const t = e.touches[0];
            if (!here(e) || kind != 'touch' || t.touchType == 'stylus' || e.touches.length > 2) { start = null; return; }
            start = e.touches.length == 2 ? {...mid(e.touches), time: Date.now()} : null;
          }, {passive: true});
          document.addEventListener('touchmove', e => {   // two fingers: neither scroll nor zoom the page
            if (start && e.touches.length == 2) { start.last = mid(e.touches); e.preventDefault(); }
          }, {passive: false});
          document.addEventListener('touchend', e => {
            if (!start || Date.now() - start.time > 800) { start = null; return; }
            if (start.last && Math.abs(start.last.gap - start.gap) < 0.3 * start.gap) {   // not a pinch
              const dx = start.last.x - start.x, dy = start.last.y - start.y;
              if (Math.abs(dx) > 80 && Math.abs(dx) > 2 * Math.abs(dy)) emitEvent('omr_swipe', dx < 0 ? 'left' : 'right');
              else if (Math.abs(dy) > 80 && Math.abs(dy) > 2 * Math.abs(dx)) emitEvent('omr_swipe', dy < 0 ? 'up' : 'down');
            }
            start = null;
          }, {passive: true});
        })();
        </script>""")
    if mode:
        # the Stamp pen: the stylus writes on an answer image; its strokes show in red and each one is
        # erased when it is too old (the setting stamp_delay after it ended). Strokes less than that
        # apart on the same image make one writing; that long after the last one a lone stroke is sent (a second stroke sends the writing after 0.2 s)
        # (stroke count, centre and size as shares of the image). Fingers are untouched.
        ui.add_body_html(f"""<script>
        (() => {{
          const GAP = {round(settings.STAMP_DELAY[CTX.settings['stamp_delay']] * 1000)}, FADE = GAP;
          const cv = document.createElement('canvas');
          cv.style.cssText = 'position: fixed; inset: 0; width: 100vw; height: 100vh; pointer-events: none; z-index: 9000';
          document.addEventListener('DOMContentLoaded', () => document.body.appendChild(cv));
          let strokes = [], group = null, timer = null, cur = null, raf = null;
          const target = e => window.omrTool == 'stamp' && e.pointerType == 'pen' && e.target.closest
                              && e.target.closest('.omr-answer-image[data-stamp]');
          // a pen's touch on an image doesn't scroll the page (fingers do)
          document.addEventListener('touchstart', e => {{
            if (window.omrTool == 'stamp' && window.omrPointer == 'pen' && e.target.closest
                && e.target.closest('.omr-answer-image[data-stamp]')) e.preventDefault();
          }}, {{passive: false}});
          const paint = () => {{
            cv.width = innerWidth; cv.height = innerHeight;
            const c = cv.getContext('2d'), now = Date.now();
            strokes = strokes.filter(s => !s.end || now - s.end < FADE);
            c.lineCap = c.lineJoin = 'round'; c.strokeStyle = '#d00000'; c.lineWidth = 4;
            for (const s of strokes) {{
              c.beginPath(); s.pts.forEach((p, i) => i ? c.lineTo(...p) : c.moveTo(...p)); c.stroke();
            }}
            raf = strokes.length ? requestAnimationFrame(paint) : null;
          }};
          const kick = () => {{ if (!raf) raf = requestAnimationFrame(paint); }};
          document.addEventListener('pointerdown', e => {{
            window.omrPointer = e.pointerType;
            const el = target(e); if (!el) return;
            e.preventDefault(); clearTimeout(timer);
            if (!group || group.el != el) group = {{el, n: 0, x0: 1e9, y0: 1e9, x1: -1e9, y1: -1e9}};
            cur = {{pts: [[e.clientX, e.clientY]]}}; strokes.push(cur); group.n++; kick();
          }}, true);
          document.addEventListener('pointermove', e => {{
            if (!cur || e.pointerType != 'pen') return;
            for (const c of (e.getCoalescedEvents ? e.getCoalescedEvents() : [e])) cur.pts.push([c.clientX, c.clientY]);
          }});
          const up = e => {{
            if (!cur || e.pointerType != 'pen') return;
            cur.end = Date.now();
            for (const [x, y] of cur.pts) {{
              group.x0 = Math.min(group.x0, x); group.x1 = Math.max(group.x1, x);
              group.y0 = Math.min(group.y0, y); group.y1 = Math.max(group.y1, y);
            }}
            cur = null;
            const g = group;
            const send = () => {{
              group = null;
              strokes = []; kick();   // the writing is replaced by the mark: its strokes go now
              const r = g.el.getBoundingClientRect();
              emitEvent('omr_stamp', {{key: +g.el.dataset.stamp, n: g.n,
                cx: ((g.x0 + g.x1) / 2 - r.left) / r.width, cy: ((g.y0 + g.y1) / 2 - r.top) / r.height,
                w: (g.x1 - g.x0) / r.width, h: (g.y1 - g.y0) / r.height}});
            }};
            timer = setTimeout(send, g.n >= 2 ? 200 : GAP);   // a second stroke: an X, after a short pause to see the strokes
          }};
          document.addEventListener('pointerup', up); document.addEventListener('pointercancel', up);
        }})();
        </script>""")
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
    if tablet.STATE.enabled:
        grading_lock(client, state, refresh_answer)
    def filters() -> None:
        """In the footer: which answers, and whether names are shown (on the tablet as icons)."""
        def hidden(e) -> None:
            state.update(only_todo=e.value)
            go(0)

        def names(e) -> None:
            state.update(names=e.value)
            refresh_answer()
        if mode:
            state["hide_switch"] = ToggleButton("visibility_off", "confirmed", state["only_todo"], hidden).mark("hide-confirmed")
            ToggleButton("person", "names", state["names"], names).mark("show-names")
        else:
            state["hide_switch"] = ui.switch("Hide confirmed", value=state["only_todo"], on_change=hidden)
            ui.switch("Show names", value=state["names"], on_change=names)

    settings_footer(on_display=refresh_answer, grading=True, extra=filters, touch=bool(mode))


def grading_lock(client, state: dict, refresh_answer: Callable[[], None]) -> None:
    """On the network (not --local-only), one grader: this page takes Grading (tablet.GRADING), and is locked once another
    page (the tablet, the PC, another tab) opens it, until "Grade here"; taking it back shows the
    marks made there meanwhile."""
    tablet.claim_grading(client.id, tablet.where_is(client.request))
    with ui.dialog().props("persistent") as dialog, ui.card().classes("w-[30rem] max-w-full items-center text-center"):
        ui.icon("lock", size="xl", color="primary")
        where = ui.label().classes("text-lg font-bold")
        ui.label("One grader, one device at a time: grade here and the other device is locked; the marks "
                 "made there are shown here.").classes("text-sm text-grey-8")

        def take() -> None:
            tablet.claim_grading(client.id, tablet.where_is(client.request))
            state["locked"] = False
            dialog.close()
            refresh_answer()
        ui.button("Grade here", icon="edit", on_click=take).props("size=lg")

    def check() -> None:
        if not tablet.holds_grading(client.id) and not state.get("locked"):
            state["locked"] = True
            where.set_text(f"Grading continues on {tablet.GRADING['where']}")
            dialog.open()
    ui.timer(1.0, check)


def question_markdown(it: g.Item) -> str:
    """**Title**, then the question text without the title it starts with."""
    text = it.text
    if it.title and text.startswith(it.title):
        text = text[len(it.title):].lstrip(". ").lstrip()
    return (f"**{it.title}**\n\n" if it.title else "") + (text or "_no text_")


def row_mode(it: g.Item, views: list) -> bool:
    """A list of blanks (e.g. one per line of an enumerate): prompt | answer | solution on one row."""
    return len(it.areas) > 1 and [v.n for v in views] == list(range(1, len(it.areas) + 1))


def page_mode(it: g.Item, views: list) -> bool:
    """An item made of answer pages (`pages:` of an open question): several areas, each on a page of its own
    and about as tall as the page. Grading shows one page at a time, the comment on the last one."""
    return (len(views) > 1 and row_mode(it, views) and len({v.page for v in views}) == len(views)
            and CTX.layout is not None and all(v.h >= 0.5 * CTX.layout.height for v in views))


def gaps_answer(copy: int, it: g.Item, view: View) -> str:
    """A fill the gaps' answer for the comment model: one line per gap, its transcription."""
    store = db()
    return "\n".join(f"gap {gap.n}: {g.transcription(store, copy, it, gap.n) or '(empty)'}"
                     for gap in view.gaps)


async def transcription_of(copy: int, it: g.Item, view: View, again: bool = False) -> str:
    """Transcription of one answer area, made now (with the chosen model and image quality) if missing;
    a fill the gaps: each gap's (made if missing), one line per gap (gaps_answer)."""
    if view.gaps:
        for gap in view.gaps:
            await transcription_of(copy, it, gap, again)
        return gaps_answer(copy, it, view)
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
        sug, _, correct = await run.io_bound(suggest_sketch_comment, ollama("comment"), model, it,
                                             read_png(view.image), QUALITY[CTX.settings["quality"]])
        g.set_draft(db(), copy, it, view.n, sug, suggestion=(model, raw_suggestion(sug, correct)))
        return sug, ""
    if answer_text is None:
        answer_text = await transcription_of(copy, it, view)
    target = it
    all_views = views_of(copy, it)
    if view.gaps:   # a fill the gaps: the model sees each gap's answer and solution
        target = replace(it, solution="\n".join(f"gap {k}: {s}" for k, (_, s) in enumerate(it.areas, 1)))
    elif row_mode(it, all_views) and not page_mode(it, all_views):   # (answer pages: the whole question and solution)
        # one blank of a list: the model sees that line and its own solution
        prompt, solution = it.areas[view.n - 1]
        target = replace(it, text=f"{it.text}\n\nThis answer is for: {prompt}", solution=solution)
    model = CTX.settings["comment_model"]
    sug, _, correct = await run.io_bound(suggest_comment, ollama("comment"), model, target, answer_text)
    g.set_draft(db(), copy, it, view.n, sug, suggestion=(model, raw_suggestion(sug, correct)))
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
                views = views_of(c, it)
                if what == "comment" and page_mode(it, views):
                    views = views[-1:]   # answer pages: one comment, on the last page, from every page
                out += [(c, it, v) for v in views
                        if what == "comment" or (not v.sketch and any(
                            g.transcription(store, c, it, x.n) is None for x in v.gaps or [v]))]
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
                        pages = views_of(c, it)
                        if page_mode(it, pages):   # answer pages: the comment is written from every page
                            texts = [await transcription_of(c, it, x) for x in pages if not x.sketch]
                            await generate_comment(c, it, v, "\n\n".join(t.strip() for t in texts if t and t.strip()))
                        else:
                            await generate_comment(c, it, v)
                except OllamaCancelled:
                    break
                except OllamaTimeout:
                    job["timeouts"] += 1   # model too slow: skipped (run again, or raise the timeout)
                job["done"] += 1
        except (OllamaError, ValueError) as e:
            job["error"] = str(e)
        finally:
            job["running"] = False
    background_tasks.create(work())


# a pixel heart, 8 wide and 7 high
HEART = (".XX..XX.", "XXXXXXXX", "XXXXXXXX", "XXXXXXXX", ".XXXXXX.", "..XXXX..", "...XX...")


def hearts_style() -> bool:
    return settings.LIFE_STYLES[CTX.settings["life_style"]] == "hearts"


def life_hearts(errors: float, budget: float, px: int) -> str:
    """The life bar as pixel hearts (SVG): always 10, one per error point of the budget (beyond 10
    each is worth more), the ones past the budget grey; green while kept, red where lost, half a
    heart at a time, the lost part from the right. `px`: the size of a pixel."""
    n = max(1, min(10, math.ceil(budget - 1e-9)))
    lost = 2 * n if errors >= budget else min(2 * n, max(0, round(2 * errors * n / budget)))
    hearts = []
    for i in range(10):   # the budget's hearts from the right lose first
        halves = min(2, max(0, lost - 2 * (n - 1 - i))) if i < n else 0
        red_from = 8 - 4 * halves   # the columns from here on are red
        green = "#21BA45" if i < n else "#D1D5DB"
        cells = "".join(
            f'<rect x="{c}" y="{r}" width="1" height="1" fill="{"#C10015" if c >= red_from else green}"/>'
            for r, row in enumerate(HEART) for c, ch in enumerate(row) if ch == "X")
        hearts.append(f'<svg width="{8 * px}" height="{7 * px}" viewBox="0 0 8 7" shape-rendering="crispEdges">{cells}</svg>')
    return f'<div style="display: flex; gap: {px}px">{"".join(hearts)}</div>'


def life_label(errors: float, budget: float, points: float) -> str:
    """The label after the hearts."""
    return f"{max(0, budget - errors):g} errors left (w.pts {points:.2f})"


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


def settings_footer(on_display, grading: bool = False, extra: Callable | None = None, touch: bool = False) -> None:
    """Footer with the image display size (the model settings are in Settings); in
    grading, the page's own switches (`extra`), whether marking an answer done opens the
    next one, and after how long."""
    def auto_next(value: bool) -> None:
        CTX.settings["auto_next"] = value
        settings.save(CTX.settings)
        if delay:
            delay.set_enabled(value)
    delay = None
    with ui.footer().classes("bg-grey-2 text-black items-center gap-x-6 gap-y-1 py-1 flex-wrap"):
        if not touch:   # on a tablet the answers take the width they need, at most the screen's
            settings_select("display", "Image size", on_display).classes("w-32")
        if extra:
            extra()
        if grading:
            # the browser allows it only in answer to a tap: asked from the switch's own click, in the
            # browser; leaving full screen otherwise (Esc, Android's back) turns the switch off again
            # (on the tablet a button, its icon showing what a tap does: enter, or leave)
            full = (ui.button("screen", icon="fullscreen").props("flat rounded no-caps size=md padding='4px 10px' "
                                                                 "color=grey-8").mark("fullscreen") if touch
                    else ui.switch("Full screen", value=False))
            full.on("click", js_handler="""() => {
                const d = document, el = d.documentElement;
                if (d.fullscreenElement || d.webkitFullscreenElement) (d.exitFullscreen || d.webkitExitFullscreen).call(d);
                else Promise.resolve((el.requestFullscreen || el.webkitRequestFullscreen).call(el))
                       .catch(() => emitEvent('omr_fullscreen', false));   // refused: the switch off again
            }""")
            ui.on("omr_fullscreen", lambda e: full.props(f"icon={'fullscreen_exit' if e.args else 'fullscreen'}")
                  if touch else full.set_value(bool(e.args)))
            ui.add_body_html("""<script>
              for (const t of ['fullscreenchange', 'webkitfullscreenchange'])
                document.addEventListener(t, () => emitEvent('omr_fullscreen',
                  !!(document.fullscreenElement || document.webkitFullscreenElement)));
            </script>""")
            def larger(e) -> None:
                CTX.settings["shown_pad"] = e.value
                settings.save(CTX.settings)
                on_display()
            if touch:
                ToggleButton("height", "images", CTX.settings["shown_pad"], larger).mark("larger-crops")
            else:
                ui.switch("Larger crops", value=CTX.settings["shown_pad"], on_change=larger) \
                    .tooltip("Half a line of the page more above and below each answer: room for handwriting")
            if theme.dark_theme():   # the crops as a negative: only in the dark theme (on by default)
                def negative(e) -> None:
                    CTX.settings["negative_crops"] = bool(e.value)
                    settings.save(CTX.settings)
                    ui.run_javascript(theme.theme_js())   # the style put into the page again
                if touch:
                    ToggleButton("invert_colors", "negative", CTX.settings["negative_crops"], negative) \
                        .mark("negative-crops")
                else:
                    ui.switch("Negative crops", value=CTX.settings["negative_crops"], on_change=negative) \
                        .mark("negative-crops").tooltip("The scanned answers as a negative: light ink on a dark "
                                                        "page (the marks you draw keep their colours)")
            if touch:   # the pause set on the PC
                ToggleButton("fast_forward", "auto next", CTX.settings["auto_next"], lambda e: auto_next(e.value)).mark("auto-next")
                return
            with ui.row().classes("items-center gap-2 no-wrap"):   # one block: never split over two lines
                ui.checkbox("Open next on confirm", value=CTX.settings["auto_next"],
                            on_change=lambda e: auto_next(e.value))
                delay = settings_select("done_delay", "After").classes("w-24") \
                    .tooltip("The pause before the next answer opens")
            delay.set_enabled(CTX.settings["auto_next"])


# -- results ---------------------------------------------------------------------

# the bubbles of Skewness and Kurtosis (Score distribution): title, what it says, (value, reading), rule of thumb
SHAPE_HELP = {
    "Skewness": ("Skewness: is the distribution lopsided?", "0 for a perfect Gaussian.", (
        ("0", "symmetric around the mean."),
        ("negative", "a long tail on the low side: most students score high, a few very low (an easy exam). "
                     "The mean sits below the median."),
        ("positive", "a long tail on the high side: most score low, a few very high (a hard exam). The mean sits "
                     "above the median.")),
        "Rule of thumb: |skewness| < 0.5 is roughly symmetric; above 1 is strongly lopsided."),
    "Kurtosis": ("Excess kurtosis: tails and peak, compared with a Gaussian", "0 for a perfect Gaussian.", (
        ("0", "Gaussian."),
        ("positive", "a sharp peak with heavy tails: most students very close to the mean, plus a few outliers "
                     "far away."),
        ("negative", "flatter, with thin tails: scores spread evenly over a range, or two groups (bimodal, e.g. "
                     "those who studied and those who didn't).")),
        "Rule of thumb: within about ±1 is close to a Gaussian. A strong skew or a negative kurtosis (a bimodal "
        "class) means a Gaussian curve doesn't describe the class well, a hint against grading on a curve."),
    "Q-Q r": ("Q-Q correlation: how Gaussian are the scores?", "The sorted scores against where a Gaussian would "
              "put them (the same position in the class): their correlation.", (
        ("1", "exactly Gaussian: the points of a Q-Q plot on a straight line."),
        ("< 0.96", "a clear departure for a class of about 30 (tails, skew, two groups); skewness and kurtosis "
                   "say which.")),
        "Few scores give a rough value: with under 10 sheets, read it with care."),
    "Q-Q plot": ("Q-Q plot: the scores against a Gaussian", "Each dot is a sheet. Y: its score. X: the score a "
                 "Gaussian of the exam's mean and standard deviation puts at the same position in the exam.", (
        ("on the line", "Gaussian."),
        ("low end below", "a long tail of low scores: a few students far behind (negative skew)."),
        ("S shape", "tails heavier or thinner than a Gaussian's (kurtosis)."),
        ("a step", "two groups (bimodal).")),
        "Q-Q r sums it up in one number."),
}


def shape_bubble(title: str, intro: str, rows: tuple, rule: str) -> None:
    """An (i) whose click opens a bubble explaining a statistic of the distribution's shape."""
    button = ui.button(icon="info_outline").props("flat dense round size=xs color=grey-7").tooltip("What it means (click)")
    with button, ui.menu().props("anchor='bottom left' self='top left'"), \
            ui.column().classes("gap-2 p-3 text-sm max-w-sm"):
        ui.label(title).classes("font-medium")
        ui.label(intro).classes("text-grey-8")
        with ui.grid(columns="auto 1fr").classes("gap-x-3 gap-y-1 items-baseline"):
            for key, text in rows:
                ui.label(key).classes("font-mono text-xs whitespace-nowrap bg-grey-2 px-1 rounded")
                ui.label(text).classes("text-grey-8")
        ui.label(rule).classes("text-grey-8")


def qq_svg(ordered: list[float], expected: list[float], mean: float, std: float) -> str:
    """The Q-Q plot: each sorted score (y) against where a Gaussian of the same mean and standard deviation
    puts it (x), and the line where they are equal; points on it: Gaussian."""
    gauss = [mean + std * z for z in expected]
    low, high = min(ordered + gauss), max(ordered + gauss)
    pad = (high - low) * 0.05 or 1
    low, high = low - pad, high + pad
    width = height = 180   # px of the viewBox: square, the two axes on one scale
    left, bottom = 30, 24   # room for the axes

    def x(v: float) -> float:
        return left + (width - left - 6) * (v - low) / (high - low)

    def y(v: float) -> float:
        return height - bottom - (height - bottom - 6) * (v - low) / (high - low)

    out = [f'<svg class="omr-plot" width="100%" viewBox="0 0 {width} {height}" style="display: block" font-family="sans-serif" '
           f'font-size="9"><line x1="{x(low):.1f}" y1="{y(low):.1f}" x2="{x(high):.1f}" y2="{y(high):.1f}" '
           f'stroke="{PLOT_MUTED}" stroke-dasharray="4 3"/>',
           f'<line x1="{left}" y1="{height - bottom}" x2="{width - 6}" y2="{height - bottom}" stroke="{PLOT_MUTED}"/>'
           f'<line x1="{left}" y1="6" x2="{left}" y2="{height - bottom}" stroke="{PLOT_MUTED}"/>']
    for v in (low + pad, high - pad):   # the lowest and highest values on each axis
        out.append(f'<text x="{x(v):.1f}" y="{height - bottom + 10}" text-anchor="middle" fill="{PLOT_MUTED}">{v:.0f}</text>'
                   f'<text x="{left - 3}" y="{y(v) + 3:.1f}" text-anchor="end" fill="{PLOT_MUTED}">{v:.0f}</text>')
    out.append(f'<text x="{(left + width) / 2:.0f}" y="{height - 2}" text-anchor="middle" fill="{PLOT_MUTED}">'
               f'Gaussian %</text><text x="8" y="{(height - bottom) / 2:.0f}" text-anchor="middle" fill="{PLOT_MUTED}" '
               f'transform="rotate(-90 8 {(height - bottom) / 2:.0f})">score %</text>')
    for g, v in zip(gauss, ordered):
        out.append(f'<circle cx="{x(g):.1f}" cy="{y(v):.1f}" r="2.5" fill="{PLOT_BAR}">'
                   f'<title>{v:.1f}% (a Gaussian: {g:.1f}%)</title></circle>')
    out.append("</svg>")
    return "".join(out)


def question_averages(averages: list[tuple[str, float, float, int, str, str, str]]) -> None:
    """Score distribution, a row of its own (folds): how well the class did on each question, its average
    score as a % of its weight, one horizontal bar per question in exam order, its value at its end, then
    its title (blue) and the start of its text (grey; the part's letter, "(a)", blue)."""
    if not averages:
        return
    with ui.expansion(value=CTX.settings["averages_open"],
                      on_value_change=lambda e: remember("averages_open", e.value)).classes("w-full mt-2") \
            .props("dense switch-toggle-side header-class='px-0'") as fold:
        with fold.add_slot("header"):
            ui.label("Average score per question").classes("font-medium")
        with ui.grid().classes("w-full items-center gap-x-2 gap-y-1").style("grid-template-columns: auto minmax(0, 1fr)"):
            for label, avg, std, n, title, text, letter in averages:
                ui.label(label).classes("text-xs text-grey-7 text-right font-mono whitespace-nowrap")
                with ui.row().classes("items-center gap-2 no-wrap min-w-0"):
                    # 0 to 100% over 45% of the row, the value right after the bar's end
                    ui.element("div").classes("h-3 bg-primary shrink-0").style(
                        f"width: {0.45 * min(avg, 100):.1f}%; border-radius: 0 4px 4px 0") \
                        .tooltip(f"{label}: {avg:.1f}% on average, standard deviation {std:.1f} "
                                 f"({n} answer{'s' * (n > 1)} graded)")
                    ui.label(f"{avg:.0f}%").classes("text-xs font-bold shrink-0")
                    with ui.element("div").classes("text-xs truncate min-w-0") \
                            .tooltip(" — ".join(t for t in (title, text) if t)):   # cut to the room left
                        if title:
                            ui.html(html.escape(title), sanitize=False).classes("inline text-primary")
                        if text:
                            before, mark, after = text.partition(letter) if letter else (text, "", "")
                            ui.html(("&ensp;" if title else "") + html.escape(before)
                                    + (f'<span class="text-primary">{html.escape(mark)}</span>' if mark else "")
                                    + html.escape(after), sanitize=False).classes("inline text-grey-7")   # cut to the room left


def distribution(percents: list[float], n_sheets: int, averages: list | None = None) -> None:
    """Results: mean, median, standard deviation, min, max and a histogram of the final scores (bands of 10%, the best
    first, one above 100% if bonus points put someone there), of the sheets fully graded."""
    with ui.card().classes("w-full"), \
            ui.expansion(value=CTX.settings["distribution_open"],
                         on_value_change=lambda e: remember("distribution_open", e.value)).classes("w-full") \
            .props("dense switch-toggle-side header-class='px-0'") as fold:
        with fold.add_slot("header"), ui.row().classes("w-full items-center"):
            ui.label("Score distribution").classes("font-bold")
            ui.space()
            ui.label(f"{len(percents)} of {n_sheets} sheets fully graded").classes("text-sm text-grey-7")
        if not percents:
            ui.label("No sheet is fully graded yet.").classes("text-sm text-grey-7")
            question_averages(averages or [])   # the answers graded so far
            return
        ordered = sorted(percents)
        mid = len(ordered) // 2
        median = ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2
        # the standard deviation of the sample (as the curve's Gaussian fit), in percentage points
        std = statistics.stdev(ordered) if len(ordered) > 1 else 0.0
        # the shape against a Gaussian (both 0 for one): moments of the scores about their mean
        mean = sum(ordered) / len(ordered)
        m2, m3, m4 = (sum((p - mean) ** k for p in ordered) / len(ordered) for k in (2, 3, 4))
        skew = m3 / m2 ** 1.5 if m2 else 0.0
        kurt = m4 / m2 ** 2 - 3 if m2 else 0.0
        # Q-Q: each sorted score against the Gaussian's quantile at its position in the class
        expected = [NormalDist().inv_cdf((k + 0.5) / len(ordered)) for k in range(len(ordered))]
        qq = statistics.correlation(expected, ordered) if len(ordered) > 2 and m2 else 1.0
        tips = {"Std dev": "Standard deviation of the scores, in percentage points"}
        # against a Gaussian: green close to one, yellow past the bubbles' thresholds, red far past them
        def level(warn: bool, bad: bool) -> str:
            return "text-negative" if bad else "text-amber-9" if warn else "text-positive"
        colour = {"Skewness": level(abs(skew) > 0.5, abs(skew) > 1), "Kurtosis": level(abs(kurt) > 1, abs(kurt) > 2),
                  "Q-Q r": level(qq < 0.96, qq < 0.94)}
        bands = [(f"{k * 10}–{k * 10 + 10}", sum(1 for p in percents if k * 10 <= p < k * 10 + 10 or
                                                  (k == 9 and p == 100))) for k in range(10)]
        above = sum(1 for p in percents if p > 100)
        if above:
            bands.append((">100", above))
        bands.reverse()   # the best scores first
        top = max(n for _, n in bands)
        # the histogram, the statistics in a column on its right
        with ui.row().classes("w-full items-start gap-6 no-wrap"):
            # one series: one colour, thin bars with rounded ends, the count beside each bar (text colour)
            with ui.grid().classes("grow items-center gap-x-2 gap-y-1").style("grid-template-columns: auto 1fr"):
                for label, n in bands:
                    ui.label(label).classes("text-xs text-grey-7 text-right font-mono")
                    with ui.row().classes("items-center gap-2 no-wrap"):
                        if n:
                            ui.element("div").classes("h-3 bg-primary").style(
                                f"width: {70 * n / top:.1f}%; border-radius: 0 4px 4px 0") \
                                .tooltip(f"{n} sheet{'s' * (n > 1)} scored {label}%")
                            ui.label(str(n)).classes("text-xs")
            if len(ordered) > 2 and m2:   # the Q-Q plot, between the histogram and the statistics
                side = len(bands) * 20 - 4   # as tall as the histogram: rows of 16 px, 4 px apart
                with ui.column().classes("shrink-0 mr-4 gap-0 items-center"):
                    ui.html(qq_svg(ordered, expected, mean, std), sanitize=False).style(f"width: {side}px")
                    with ui.row().classes("items-center gap-0 no-wrap"):   # its caption
                        ui.label("Q-Q plot").classes("text-xs text-grey-7")
                        shape_bubble(*SHAPE_HELP["Q-Q plot"])
            with ui.grid().classes("items-baseline gap-x-3 gap-y-1").style("grid-template-columns: auto auto"):
                for name, value, unit, digits in (("Mean", mean, "%", 1), ("Median", median, "%", 1),
                                                  ("Std dev", std, "", 1), ("Min", ordered[0], "%", 1),
                                                  ("Max", ordered[-1], "%", 1), ("Skewness", skew, "", 2),
                                                  ("Kurtosis", kurt, "", 2), ("Q-Q r", qq, "", 3)):
                    with ui.row().classes("items-center gap-0 no-wrap"):
                        ui.label(name).classes("text-sm text-grey-7")
                        if name in SHAPE_HELP:
                            shape_bubble(*SHAPE_HELP[name])
                    ui.label(f"{value:.{digits}f}{unit}").classes("font-bold text-right") \
                        .classes(colour.get(name, "")).tooltip(tips.get(name, ""))
        question_averages(averages or [])


PENDING: dict = {}   # {"folder": Path, "config": dict}: grading edits not exported yet (in memory only)


def grading_config(folder: Path) -> dict:
    """The exam.toml the correction side reads: the snapshot's copy (grading only reads the snapshot and
    scans/), with the grading edits made since the last export; a folder without a snapshot (older
    ones): its own exam.toml."""
    if PENDING.get("folder") == folder:
        return PENDING["config"]
    return snapshot.exam_config(folder) if snapshot.current(folder) else config(folder)


def exam_grading() -> tuple[dict, bool]:
    """The grading of the open exam (grades.SPEC_KEYS): its own (set in Results, kept with the Export), else
    the default of the user settings (Settings); and whether it is the exam's own."""
    return grades.exam_spec(grading_config(exam_folder_of(CTX.work)), CTX.settings)


def export_options(folder: Path) -> dict:
    """What the export is made with besides the store: the grading and the Export tab's choices
    (in the export fingerprint: changing them marks the export changed)."""
    return {**grades.exam_spec(grading_config(folder), CTX.settings)[0], **{k: CTX.settings[k] for k in EXPORT_KEYS}}


def save_exam_grading(spec: dict | None) -> None:
    """The exam's own grading; None: back to the default of Settings. With a snapshot it is kept in
    memory until an Export puts it in the snapshot's exam.toml (a grading never exported is not
    remembered); without one, in the folder's exam.toml."""
    folder = exam_folder_of(CTX.work)
    values = {k: v for k, v in grading_config(folder).items() if k not in grades.SPEC_KEYS} | (spec or {})
    if snapshot.current(folder):
        PENDING.clear()
        PENDING.update(folder=folder, config=values)
    else:
        save_config(folder, values)


# the letter grades in the Sheets table, by the letter without its + or - (others: the text colour):
# F black, E dark red, D red, C yellow (dark enough to read on white), B yellowish green, A bright green
LETTER_COLORS = {"A": "#00c853", "B": "#8bc34a", "C": "#e6b800", "D": "#d32f2f", "E": "#6a1818", "F": "#000000"}


def sheet_letters(spec: dict, scores: dict) -> dict:
    """{copy: letter}: every sheet, by a scale or on a curve, from its score so far (the answers
    still to grade count 0)."""
    return grades.assign(spec, {c: s.graded_percent for c, s in scores.items()})


def grading_letters(spec: dict) -> list[str]:
    """The letters of a grading, the best first: the scale's, or the curve's then F."""
    if spec["grade_method"] == "distribution":
        return list(letter_ranks(spec))
    return [name for name, _ in grades.parse(spec["grade_scale"])]


def final_letters(store: Store, spec: dict, scores: dict) -> dict:
    """{copy: letter} as exported: the letter chosen in Results' Override column, else the computed one."""
    return sheet_letters(spec, scores) | {c: m for c, m in g.grade_overrides(store).items() if c in scores}


def pairs_editor(text: str, on_change: Callable[[str], None], shares: bool) -> None:
    """A grade scale (letter, lowest percentage) or a curve (letter, the percentile where it starts:
    the share of the students below it, as on the plot): one row per letter, best first;
    `on_change(text)` at each change. A curve is kept as shares (best first), so they always add up
    to 100%: each letter starts between the letters below and above it, the last one at 0."""
    if shares:
        pairs_in = grades.parse_pairs(text)
        # where each letter starts: the shares of the letters below it
        rows = [[name, round(sum(s for _, s in pairs_in[k + 1:]), 1)] for k, (name, _) in enumerate(pairs_in)]
    else:
        rows = [[name, n] for name, n in grades.parse(text)]
    numbers: list = []        # the boxes of a curve, to show a value kept within its limits
    syncing = {"on": False}   # a box set by the code: its on_change is not an edit

    def pairs() -> list[tuple[str, float]]:
        named = [(name.strip(), float(n or 0)) for name, n in rows if name and name.strip() and n is not None]
        if not shares:
            return named
        # back to shares: from where a letter starts to where the one above starts (100 for the first)
        return [(name, round((named[k - 1][1] if k else 100.0) - start, 1)) for k, (name, start) in enumerate(named)]

    def show(k: int) -> None:
        if k < len(numbers):
            syncing["on"] = True
            numbers[k].set_value(rows[k][1])
            syncing["on"] = False

    def changed() -> None:
        on_change(grades.format_pairs(pairs()) if shares else grades.format_scale(pairs()))

    def edit(k: int, field: int, value) -> None:
        if syncing["on"]:
            return
        if shares and field == 1:
            # between where the letter below starts and where the one above does; the last one at 0
            low = float(rows[k + 1][1] or 0) if k + 1 < len(rows) else 0.0
            high = float(rows[k - 1][1] or 0) if k else 100.0
            value = 0.0 if k == len(rows) - 1 else round(max(low, min(high, float(value or 0))), 1)
        rows[k][field] = value
        if shares and field == 1:
            show(k)   # the value kept, when it was outside its limits
        changed()

    def preset(name: str | None) -> None:
        if name:
            rows[:] = [[n, low] for n, low in grades.parse(grades.PRESETS[name])]
            table.refresh()

    def add() -> None:
        rows.append(["", 0])
        table.refresh()

    def remove(k: int) -> None:
        """A letter removed; on a curve the letter above takes its place (it starts where the removed
        one did), the last one starting at 0."""
        if shares and 0 < k:
            rows[k - 1][1] = rows[k][1]
        del rows[k]
        if shares and rows:
            rows[-1][1] = 0.0
        table.refresh()

    if not shares:
        ui.select(list(grades.PRESETS), label="Preset", on_change=lambda e: preset(e.value)) \
            .props("dense").classes("w-56")

    @ui.refreshable
    def table() -> None:
        numbers.clear()
        # a scale, shown by upper bounds: each letter below where the one above starts (the stored lowest
        # percentage of the letter above), the first with no bound; below the last: the last letter.
        # A curve: each letter from the percentile of the students where it starts, the last one at 0
        with ui.grid().classes("items-center gap-x-3 gap-y-0").style(
                "grid-template-columns: repeat(3, auto)"):
            for k, (name, n) in enumerate(rows):
                ui.input(value=name, on_change=lambda e, k=k: edit(k, 0, e.value)).props("dense").classes("w-16")
                if not shares:
                    if k == 0:   # the best letter: no upper bound (100%, and above with bonus points)
                        ui.element("div").classes("w-28")
                    else:
                        ui.number(value=rows[k - 1][1], min=0, step=1, prefix="below", suffix="%",
                                  on_change=lambda e, k=k: edit(k - 1, 1, e.value)).props("dense").classes("w-28") \
                            .tooltip(f"Where {rows[k - 1][0] or 'the letter above'} starts")
                    ui.button(icon="close", on_click=lambda k=k: remove(k)).props("flat dense round size=sm") \
                        .tooltip("Remove this grade")
                    continue
                box = ui.number(value=n, min=0, max=100, step=1, prefix="from", suffix="%",
                                on_change=lambda e, k=k: edit(k, 1, e.value)).props("dense").classes("w-28")
                if shares:
                    numbers.append(box)
                    box.tooltip("The percentile of the students where this letter starts")
                    if k == len(rows) - 1:   # the lowest letter (F only below its own threshold)
                        box.props("readonly").tooltip("The lowest letter starts at 0")
                ui.button(icon="close", on_click=lambda k=k: remove(k)).props("flat dense round size=sm") \
                    .tooltip("Remove this grade")
        ui.button("Add a grade", icon="add", on_click=add).props("flat dense")
        changed()

    table()


class DragPlot(Element, component="drag_plot.js"):
    """An SVG plot drawn in Python whose tagged lines are dragged in the browser (drag_plot.js);
    `on_moved(key, value)` when one is released."""

    def __init__(self, svg: str, on_moved: Callable[[str, float], None]) -> None:
        super().__init__()
        self._props["svg"] = svg
        self.on("moved", lambda e: on_moved(e.args["key"], float(e.args["value"])))

    def set_svg(self, svg: str) -> None:
        self._props["svg"] = svg
        self.update()


PLOT_W, PLOT_H = 420, 230              # the grading plot, in px
PLOT_INK, PLOT_MUTED, PLOT_BAR = "#37474f", "#90a4ae", "#1565c0"   # text and lines; the data (section blue)


def staggered(labels: list[tuple[float, str]], gap: float = 18) -> list[tuple[float, str, int]]:
    """Labels at x positions, each on the first row (0, 1, 2) where it doesn't touch the previous one."""
    last: dict[int, float] = {}
    out = []
    for x, text in sorted(labels):
        row = next((r for r in range(3) if x - last.get(r, -1e9) >= gap), 2)
        last[row] = x + 6 * max(0, len(text) - 2)
        out.append((x, text, row))
    return out


def grade_color(rank: float, lightness: float = 0.6) -> str:
    """From red (rank 0, the lowest letter) to green (1, the highest), as hex (every SVG reader knows it)."""
    r, g_, b = colorsys.hls_to_rgb(rank / 3, lightness, 0.65)   # hue 0 (red) to 1/3 (green)
    return f"#{round(r * 255):02x}{round(g_ * 255):02x}{round(b * 255):02x}"


def grading_svg(spec: dict, scores: dict | None) -> str:
    """A grade scale as a picture: a colour bar from 0 to 100%, red (the lowest letter) to green, the
    sheets' scores as ticks below (every sheet, as its letter: the answers to grade count 0), its
    boundaries to drag (the plot of a curve: to rebuild, TO_DO)."""
    percents = [s.graded_percent for s in scores.values()] if scores else []
    top = max([100.0] + [p for p in percents if p > 100])
    left, right, base = 28, PLOT_W - 10, PLOT_H - 28

    def x(p: float) -> float:
        return left + (right - left) * p / top

    # the axis for the lines dragged in the browser (drag_plot.js): pixels of 0 and of `top`
    # as wide as its place, keeping its proportions (up to a height)
    out = [f'<svg class="omr-plot" width="100%" viewBox="0 0 {PLOT_W} {PLOT_H}" style="display: block; max-height: 360px" '
           f'font-family="sans-serif" font-size="11" data-x0="{left}" data-x1="{right}" data-top="{top:g}">']

    def draggable(key: str, value: float, low: float, high: float, y_top: float, y_bottom: float,
                  drawn: str) -> str:
        """`drawn` (a line, its label) to drag sideways between `low` and `high`, with a wider
        invisible line to catch the pointer."""
        return (f'<g data-drag="{key}" data-value="{value:g}" data-min="{low:g}" data-max="{high:g}" '
                f'style="cursor: ew-resize">{drawn}<line x1="{x(value):.1f}" y1="{y_top}" x2="{x(value):.1f}" '
                f'y2="{y_bottom}" stroke="#000" stroke-opacity="0" stroke-width="12"/>'
                f'<title>drag to move</title></g>')
    for p in range(0, int(top) + 1, 10):   # the axis: 0 to 100 %
        out.append(f'<line x1="{x(p):.1f}" y1="{base}" x2="{x(p):.1f}" y2="{base + 4}" stroke="{PLOT_MUTED}"/>'
                   f'<text x="{x(p):.1f}" y="{base + 16}" text-anchor="middle" fill="{PLOT_MUTED}">{p}</text>')
    out.append(f'<line x1="{left}" y1="{base}" x2="{right}" y2="{base}" stroke="{PLOT_MUTED}"/>'
               f'<text x="{right}" y="{base + 27}" text-anchor="end" fill="{PLOT_MUTED}">score %</text>')
    scale = grades.parse(spec["grade_scale"])
    y0, y1 = base - 125, base - 70
    labels = []
    for k, (name, low) in enumerate(scale):
        high = top if k == 0 else scale[k - 1][1]
        low = max(0.0, min(low, top)) if k < len(scale) - 1 else 0.0
        if high <= low:
            continue
        # from red (the lowest letter) to green (the highest)
        out.append(f'<rect x="{x(low):.1f}" y="{y0}" width="{max(0.0, x(high) - x(low) - 1):.1f}" '
                   f'height="{y1 - y0}" fill="{grade_color(1 - k / max(1, len(scale) - 1))}">'
                   f'<title>{html.escape(name)}: from {low:g}%</title></rect>')
        labels.append(((x(low) + x(high)) / 2, name))
    for lx, name, row in staggered(labels):   # above the bar, on more rows where they are close
        out.append(f'<text x="{lx:.1f}" y="{y0 - 6 - 13 * row}" text-anchor="middle" fill="{PLOT_INK}" '
                   f'font-weight="bold">{html.escape(name)}</text>')
    # each boundary between two letters, to drag between its neighbours (the last letter starts at 0)
    for k, (name, low) in enumerate(scale[:-1]):
        if 0 < low < top:
            high = scale[k - 1][1] if k else top
            out.append(draggable(f"scale:{k}", low, scale[k + 1][1] + 0.1, high - 0.1, y0 - 4, y1 + 4,
                                 f'<line x1="{x(low):.1f}" y1="{y0 - 4}" x2="{x(low):.1f}" y2="{y1 + 4}" '
                                 f'stroke="{PLOT_INK}" stroke-width="2"/>'))
    for p in percents:   # each sheet, under the bar
        out.append(f'<line x1="{x(p):.1f}" y1="{y1 + 4}" x2="{x(p):.1f}" y2="{y1 + 14}" stroke="{PLOT_INK}"/>')
    out.append("</svg>")
    return "".join(out)


CURVE_H, HIST_H = 150, 190   # the two plots of a curve, in px (PLOT_W wide), scaled to their place


def letter_ranks(spec: dict) -> dict[str, float]:
    """Each letter of a curve, best first then F, from 1 (green) to 0 (red)."""
    order = [name for name, _ in grades.parse_pairs(spec["grade_shares"])] + [grades.FAIL]
    return {name: 1 - k / max(1, len(order) - 1) for k, name in enumerate(order)}


def svg_open(height: int) -> str:
    """An SVG as wide as its place, keeping its proportions."""
    return (f'<svg class="omr-plot" width="100%" viewBox="0 0 {PLOT_W} {height}" style="display: block" '
            f'font-family="sans-serif" font-size="11">')


def curve_svg(spec: dict) -> str:
    """A curve's shares as a picture (not the class's scores): a Gaussian, the area under it split
    into the letters' shares, worst on the left, red to green, the cumulative percentile under each
    boundary. Each boundary is dragged (drag_plot.js, its axis in standard deviations from -3 to 3,
    the value given the cumulative percentile there) between the boundaries next to it."""
    shares = grades.parse_pairs(spec["grade_shares"])
    ranks = letter_ranks(spec)
    left, right, base, top_y = 10, PLOT_W - 10, CURVE_H - 34, 14
    z_max = 3.0
    normal = NormalDist()
    peak = normal.pdf(0)

    def x(z: float) -> float:
        return left + (right - left) * (z + z_max) / (2 * z_max)

    def y(z: float) -> float:
        return base - (base - top_y) * normal.pdf(z) / peak

    def z_at(cumulative: float) -> float:   # the z of a cumulative share (%), within the plot
        return max(-z_max, min(z_max, normal.inv_cdf(min(max(cumulative / 100, 1e-6), 1 - 1e-6))))

    out = [svg_open(CURVE_H).replace(
        "<svg ", f'<svg data-x0="{left}" data-x1="{right}" data-top="{2 * z_max:g}" data-normal="1" ', 1)]
    labels, ticks = [], []
    total = sum(s for _, s in shares) or 100
    cumulative = 0.0
    for k in range(len(shares) - 1, -1, -1):   # worst first, from the left
        name, share = shares[k]
        z0, z1 = z_at(cumulative * 100 / total), z_at((cumulative + share) * 100 / total)
        cumulative += share
        if z1 > z0:
            steps = [z0 + (z1 - z0) * i / 40 for i in range(41)]
            points = " ".join(f"{x(z):.1f},{y(z):.1f}" for z in steps)
            out.append(f'<polygon points="{x(z0):.1f},{base} {points} {x(z1):.1f},{base}" '
                       f'fill="{grade_color(ranks.get(name, 0), 0.62)}">'
                       f'<title>{html.escape(name)}: {share:g}% of the students</title></polygon>')
            centre = x((z0 + z1) / 2)
            if len(shares) > 1 and k == len(shares) - 1:   # the leftmost letter (a wide tail): near its line
                centre = max(centre, x(z1) - 12)
            elif len(shares) > 1 and k == 0:               # the rightmost letter (a wide tail): near its line
                centre = min(centre, x(z0) + 12)
            labels.append((centre, name))
        if k > 0:   # the boundary with the letter above: between the boundaries next to it
            low = z_at((cumulative - share) * 100 / total) + z_max
            high = z_at((cumulative + shares[k - 1][1]) * 100 / total) + z_max
            ticks.append((z1, cumulative * 100 / total, k, low, high))
    for z, _, k, low, high in ticks:   # each boundary, dragged (its cumulative percentile below)
        out.append(f'<g data-drag="share:{k}" data-value="{z + z_max:.4f}" data-min="{low:.4f}" '
                   f'data-max="{high:.4f}" style="cursor: ew-resize">'
                   f'<line x1="{x(z):.1f}" y1="{y(z):.1f}" x2="{x(z):.1f}" y2="{base + 3}" stroke="#000"/>'
                   f'<line x1="{x(z):.1f}" y1="{top_y}" x2="{x(z):.1f}" y2="{base + 3}" stroke="#000" '
                   f'stroke-opacity="0" stroke-width="12"/><title>drag to move</title></g>')
    for tx, text, row in staggered([(x(t[0]), f"{t[1]:g}%") for t in ticks], gap=26):
        out.append(f'<text x="{tx:.1f}" y="{base + 14 + 11 * row}" text-anchor="middle" fill="{PLOT_MUTED}" '
                   f'font-size="9">{text}</text>')
    points = " ".join(f"{x(z_max * (i / 50 - 1)):.1f},{y(z_max * (i / 50 - 1)):.1f}" for i in range(101))
    out.append(f'<polyline points="{points}" fill="none" stroke="#000" stroke-width="2"/>'
               f'<line x1="{left}" y1="{base}" x2="{right}" y2="{base}" stroke="#000"/>')
    for lx, name, row in staggered(labels):   # above the curve where they are close
        out.append(f'<text class="omr-letter" x="{lx:.1f}" y="{base - 6 - 12 * row}" text-anchor="middle" '
                   f'fill="{PLOT_INK}" font-weight="bold">{html.escape(name)}</text>')
    out.append("</svg>")
    return "".join(out)


def histogram_svg(spec: dict, scores: dict | None) -> str:
    """The class's scores on a curve (fully graded sheets): bars of 5%, each stacked by letter in the
    letter's colour, the Gaussian of the same mean and standard deviation, the hard thresholds."""
    percents = {c: s.percent for c, s in scores.items() if not s.to_grade} if scores else {}
    letters = sheet_letters(spec, scores) if scores else {}
    ranks = letter_ranks(spec)
    top = max([100.0] + list(percents.values()))
    left, right, base, top_y = 28, PLOT_W - 10, HIST_H - 28, 16
    width = 5

    def x(p: float) -> float:
        return left + (right - left) * p / top

    out = [svg_open(HIST_H)]
    for p in range(0, int(top) + 1, 10):   # the axis: 0 to 100 %
        out.append(f'<line x1="{x(p):.1f}" y1="{base}" x2="{x(p):.1f}" y2="{base + 4}" stroke="{PLOT_MUTED}"/>'
                   f'<text x="{x(p):.1f}" y="{base + 16}" text-anchor="middle" fill="{PLOT_MUTED}">{p}</text>')
    out.append(f'<text x="{right}" y="{base + 27}" text-anchor="end" fill="{PLOT_MUTED}">score %</text>')
    if not percents:
        note = "no sheet fully graded yet" if scores is not None else "each exam's scores show in its Results"
        out.append(f'<line x1="{left}" y1="{base}" x2="{right}" y2="{base}" stroke="#000"/>'
                   f'<text x="{(left + right) / 2}" y="{base / 2}" text-anchor="middle" fill="{PLOT_MUTED}">'
                   f'{note}</text></svg>')
        return "".join(out)
    bins: dict[int, list[str]] = {}
    for c, p in percents.items():
        bins.setdefault(min(int(p // width), int(top // width) - 1), []).append(letters.get(c, ""))
    n = len(percents)
    values = list(percents.values())
    fit = NormalDist.from_samples(values) if n > 1 and len(set(values)) > 1 else None
    peak = max([len(v) for v in bins.values()] + ([n * width * fit.pdf(fit.mean)] if fit else []))

    def y(count: float) -> float:
        return base - (base - top_y) * count / peak

    for k, names in sorted(bins.items()):
        level = 0
        # stacked, the worst letter at the bottom
        for name in sorted(set(names), key=lambda m: ranks.get(m, 0)):
            count = names.count(name)
            out.append(f'<rect x="{x(k * width) + 1:.1f}" y="{y(level + count):.1f}" '
                       f'width="{x(width) - x(0) - 2:.1f}" height="{y(level) - y(level + count):.1f}" '
                       f'fill="{grade_color(ranks.get(name, 0), 0.62)}" stroke="#fff" stroke-width="1">'
                       f'<title>{k * width}–{k * width + width}%: {count} {html.escape(name or "?")}</title></rect>')
            if name and y(level) - y(level + count) >= 12:   # the letter at the bottom of its part, if it fits
                out.append(f'<text class="omr-letter" x="{x(k * width + width / 2):.1f}" y="{y(level) - 3:.1f}" '
                           f'text-anchor="middle" fill="{PLOT_INK}" font-size="10" pointer-events="none">{html.escape(name)}</text>')
            level += count
    if fit:   # the Gaussian of the same mean and standard deviation, scaled to the counts
        points = " ".join(f"{x(top * i / 100):.1f},{y(n * width * fit.pdf(top * i / 100)):.1f}" for i in range(101))
        out.append(f'<polyline points="{points}" fill="none" stroke="#000" stroke-width="2">'
                   f'<title>Gaussian fit: mean {fit.mean:.1f}%, standard deviation {fit.stdev:.1f}</title></polyline>')
    out.append(f'<line x1="{left}" y1="{base}" x2="{right}" y2="{base}" stroke="#000"/>')
    for p, label in ((grades.number(spec["grade_f_below"], 0), "F below"),
                     (grades.number(spec["grade_a_from"], 101), "A from")):
        if 0 <= p <= top:
            out.append(f'<line x1="{x(p):.1f}" y1="{base}" x2="{x(p):.1f}" y2="{top_y - 2}" stroke="#000" '
                       f'stroke-dasharray="4 3"/><text x="{x(p):.1f}" y="{top_y - 5}" text-anchor="middle" '
                       f'fill="{PLOT_INK}" font-size="10">{label} {p:g}</text>')
    out.append("</svg>")
    return "".join(out)


def grading_editor(spec: dict, on_change: Callable[[dict], None], scores: dict | None = None) -> None:
    """The grading method, exclusive: a scale (fixed thresholds) or the distribution (hard thresholds
    for A and F, then shares of the other students); `on_change(spec)` at each change. Given the
    sheets' `scores`, the plots show them (a scale: its colour bar; a curve: its shares on a Gaussian,
    then the histogram of the scores)."""
    spec = dict(spec)
    drawn: dict = {}   # the plot beside the settings, drawn again at each change

    def set_value(key: str, value) -> None:
        spec[key] = value
        on_change(dict(spec))
        if "plot" in drawn:
            drawn["plot"].set_svg(grading_svg(spec, scores))
        if "curve" in drawn:
            drawn["curve"].set_svg(curve_svg(spec))
            if "histogram" in drawn:
                drawn["histogram"].set_content(histogram_svg(spec, scores))

    @ui.refreshable
    def body() -> None:
        """The method's explanation, then its settings on the left and the plot taking the rest of the
        width (a scale: its colour bar, its boundaries to drag; a curve: two plots, not interactive)."""
        scale = spec["grade_method"] == "scale"
        drawn.clear()
        ui.label("Fixed thresholds: each letter from its lowest percentage up." if scale else
                 "On a curve: the hard thresholds first, then each letter takes its share of the other "
                 "students, best first (equal scores: the same letter). F only below its threshold.") \
            .classes("text-sm text-grey-7")
        with ui.row().classes("w-full items-start gap-8 no-wrap"):
            with ui.column().classes("gap-2 shrink-0"):
                if scale:
                    pairs_editor(spec["grade_scale"], lambda text: set_value("grade_scale", text), False)
                else:
                    with ui.row().classes("items-center gap-4"):
                        ui.number("A from", value=grades.number(spec["grade_a_from"], 95), min=0, step=1,
                                  suffix="%", on_change=lambda e: e.value is not None
                                  and set_value("grade_a_from", f"{e.value:g}")).props("dense").classes("w-28")
                        ui.number("F below", value=grades.number(spec["grade_f_below"], 50), min=0, step=1,
                                  suffix="%", on_change=lambda e: e.value is not None
                                  and set_value("grade_f_below", f"{e.value:g}")).props("dense").classes("w-28")
                    pairs_editor(spec["grade_shares"], lambda text: set_value("grade_shares", text), True)
            if scale:
                drawn["plot"] = DragPlot(grading_svg(spec, scores), moved).classes("grow min-w-0")
            else:
                with ui.column().classes("grow min-w-0 gap-1"):
                    ui.label("The shares on a Gaussian").classes("text-xs text-grey-7")
                    drawn["curve"] = DragPlot(curve_svg(spec), moved).classes("w-full")
                    if scores is not None:   # no sheets (the user settings): the histogram has nothing to show
                        ui.label("The scores of the sheets fully graded, by letter, and their Gaussian fit") \
                            .classes("text-xs text-grey-7 mt-2")
                        drawn["histogram"] = ui.html(histogram_svg(spec, scores), sanitize=False).classes("w-full")

    def moved(key: str, value: float) -> None:
        """A boundary dragged on a plot and released: of the scale (its letter's lowest percentage), or
        of the curve (the cumulative percentile up to its letter: the share of that letter and of the
        letter above change, the total stays 100%); the settings shown again."""
        if key.startswith("scale:"):
            scale = grades.parse(spec["grade_scale"])
            k = int(key.split(":")[1])
            scale[k] = (scale[k][0], value)
            set_value("grade_scale", grades.format_scale(scale))
        elif key.startswith("share:"):
            shares = grades.parse_pairs(spec["grade_shares"])
            k = int(key.split(":")[1])
            if 0 < k < len(shares):
                below = sum(s for _, s in shares[k:])   # the cumulative percentile at the boundary now
                delta = max(-shares[k][1], min(shares[k - 1][1], value - below))
                shares[k] = (shares[k][0], round(shares[k][1] + delta, 1))
                shares[k - 1] = (shares[k - 1][0], round(shares[k - 1][1] - delta, 1))
                set_value("grade_shares", grades.format_pairs(shares))
        # drawn again once this event is over (the plot that sent it is replaced)
        ui.timer(0.05, body.refresh, once=True)

    ui.toggle(grades.METHODS, value=spec["grade_method"],
              on_change=lambda e: (set_value("grade_method", e.value), body.refresh()))
    body()


SWIPE_SVG = """<svg viewBox="0 0 260 150" width="260" height="150" style="color: var(--q-primary)">
<g fill="currentColor" opacity="0.85"><circle cx="118" cy="75" r="14"/><circle cx="142" cy="75" r="14"/></g>
<g fill="none" stroke="currentColor" stroke-width="5" stroke-linecap="round" stroke-linejoin="round">
<path d="M90 75 H22 M38 59 L22 75 L38 91"/><path d="M170 75 H238 M222 59 L238 75 L222 91"/>
<path d="M130 50 V12 M114 28 L130 12 L146 28"/><path d="M130 100 V138 M114 122 L130 138 L146 122"/></g></svg>"""


def swipe_help() -> None:
    """Grading on a tablet: a dialog on how to swipe with two fingers, unless turned off (Settings)."""
    if not CTX.settings["swipe_help"]:
        return
    with ui.dialog() as dialog, ui.card().classes("items-center text-center gap-2"):
        ui.label("Swipe with two fingers").classes("text-lg font-bold")
        ui.html(SWIPE_SVG)
        ui.label("Sideways: the previous or next answer (swipe left for the next one).") \
            .classes("text-grey-8")
        ui.label("Up or down: the previous or next item (swipe up for the next one).") \
            .classes("text-grey-8")
        again = ui.checkbox("Display this message again in the future", value=True)

        def close() -> None:
            if not again.value:
                remember("swipe_help", False)
            dialog.close()
        ui.button("Got it", on_click=close).classes("mt-2")
    dialog.props("persistent")
    dialog.open()


def remember(key: str, value) -> None:
    """A display choice, remembered in the user settings."""
    CTX.settings[key] = value
    settings.save(CTX.settings)


@ui.page("/results")
def results_page() -> None:
    theme.apply("correct")
    header("Results")
    if not need_work():
        return
    store = db()
    why = g.ident_blocked(store)
    if why:   # a link or bookmark to /results while the tab is greyed
        blocked_card("badge", "Results aren't open yet", f"{why}: they open once that is done.",
                     "Go to Identification", "/ident")
        return
    stats.record(store, "shown")
    items = g.items(store)
    copies = store.copies()
    scores = {c: g.sheet_score(store, c, items) for c in copies}
    sheets = {c: g.sheet(store, c) for c in copies}

    # two columns: the sheets on the left, the score distribution and the grading on the right
    # (one under the other when the window is narrow)
    # (the page's width: the sheets 40%, the right column takes the rest)
    with ui.row().classes("w-full items-start gap-6"):
        left = ui.column().classes("w-[40%] shrink-0 min-w-[24rem] gap-2")
        right = ui.column().classes("flex-1 min-w-[24rem] gap-4")
    with right:
        # each question's average, % of its weight, over its answers graded (not to grade, not on a missing page)
        averages = []
        for it in items:
            done = [scores[c].items[it.key] / it.weight * 100 for c in copies
                    if scores[c].status[it.key] not in ("todo", "started", "absent")] if it.weight else []
            if done:
                title, text = " ".join(it.title.split()), " ".join(it.text.split())
                if title and text.startswith(title):   # the item text starts with the title: shown once, in blue
                    text = text[len(title):].lstrip(" .:")
                averages.append((it.label, sum(done) / len(done), statistics.pstdev(done), len(done), title, text,
                                 f"({it.part})" if it.part else ""))
        distribution([scores[c].percent for c in copies if not scores[c].to_grade], len(copies), averages)

    with left:
        left_over = sum(scores[c].to_grade for c in copies)
        if left_over:   # the scores and letters are not final yet
            sheets_left = sum(1 for c in copies if scores[c].to_grade)
            with ui.row().classes("items-center gap-2 no-wrap"):
                ui.icon("warning", color="negative")
                ui.label(f"{left_over} answer{'s' * (left_over > 1)} left to grade on {sheets_left} "
                         f"sheet{'s' * (sheets_left > 1)}: they count 0 in the scores and letters below.") \
                    .classes("text-sm text-negative")
    ui.add_css(".omr-striped tbody tr:nth-child(even) { background: rgba(0, 0, 0, 0.09); }")   # alternate rows
    # the Override drop-down: its value in the colour and weight of the cell (no override grey, an override bold)
    ui.add_css(""".omr-override-none .q-field__native { color: #9e9e9e; }
                  .omr-override-set .q-field__native { color: #000; font-weight: bold; }
                  /* the drop-down as low as the text: the rows as low as the other tables' */
                  .omr-striped .q-field__control, .omr-striped .q-field__marginal,
                  .omr-striped .q-field__native { min-height: 0; height: 22px; padding-top: 0; padding-bottom: 0; }""")

    @ui.refreshable
    def sheet_table() -> None:
        spec = exam_grading()[0]
        letters = sheet_letters(spec, scores)
        chosen = g.grade_overrides(store)
        choices = [{"label": "no", "value": ""}] + [{"label": n, "value": n} for n in grading_letters(spec)]
        known = {c["value"] for c in choices}

        rows = []
        for c in copies:
            s = sheets[c]
            st = g.student(store, s["identifier"]) if s else None
            answers = sum(1 for status in scores[c].status.values() if status != "absent")   # pages scanned
            graded = answers - scores[c].to_grade
            rows.append({"copy": c, "name": st["last_name"] if st else "", "first_name": st["first_name"] if st else "",
                         "graded": f"{graded}/{len(items)}",   # of the exam's questions
                         "incomplete": graded != len(items),
                         "score": round(scores[c].graded_percent, 1), "grade": letters.get(c, ""),
                         "color": LETTER_COLORS.get(letters.get(c, "").rstrip("+-"), ""),
                         # the letter chosen over the computed one ("" none); one the grading no longer has: kept, grey
                         "override": chosen.get(c, ""), "stale": chosen.get(c, "") not in known,
                         "choices": choices + ([{"label": chosen[c], "value": chosen[c]}]
                                               if chosen.get(c, "") not in known else [])})
        # the score a number (sorted as one, shown with %), the best first; no sorting by the letters
        # (alphabetical: B+ before B)
        table = ui.table(columns=[{"name": k, "label": "Last name" if k == "name" else k.replace("_", " ").capitalize(),
                                   "field": k, "sortable": k not in ("grade", "override"), "align": "right" if k == "graded" else "left"}
                                  for k in ("copy", "first_name", "name", "graded", "score", "grade", "override")],
                 rows=rows, row_key="copy",
                 pagination={"rowsPerPage": 50, "sortBy": "score", "descending": True}) \
            .classes("w-full omr-striped").props("dense flat bordered")
        table.add_slot("body-cell-score", """<q-td :props="props">{{ props.value.toFixed(1) }}%</q-td>""")
        table.add_slot("body-cell-grade", """<q-td :props="props" class="text-bold" :style="{color: props.row.color}">
            {{ props.value }}</q-td>""")
        # the letter exported instead of the computed one: chosen from the grading's letters
        table.add_slot("body-cell-override", """<q-td :props="props"
            :title="props.row.stale ? 'Not a letter of the grading method: choose another one' : ''">
            <q-select dense borderless options-dense emit-value map-options :options="props.row.choices"
              :model-value="props.value" style="width: 3.5rem"
              :class="props.value && !props.row.stale ? 'omr-override-set' : 'omr-override-none'"
              @update:model-value="v => $parent.$emit('override', {copy: props.row.copy, letter: v})"/></q-td>""")

        def override(e) -> None:
            g.set_grade_override(store, int(e.args["copy"]), e.args["letter"] or None)
            sheet_table.refresh()

        table.on("override", override)
        # an incomplete grading in red
        table.add_slot("body-cell-graded", """<q-td :props="props" :class="{'text-negative': props.row.incomplete}">
            {{ props.value }}</q-td>""")

    with left:
        sheet_table()

    # the grading of this exam (remembered in its exam.toml), from the default of Settings
    spec = exam_grading()[0]
    with right, ui.card().classes("w-full"), \
            ui.expansion(value=CTX.settings["grading_open"],
                         on_value_change=lambda e: remember("grading_open", e.value)).classes("w-full").props("dense switch-toggle-side header-class='px-0'") as fold:
        with fold.add_slot("header"), ui.row().classes("w-full items-center"):
            ui.label("Grading method").classes("font-bold")
            # folded: the method chosen, beside the title
            chosen = ui.label(f'({grades.METHODS[spec["grade_method"]]})').classes("text-sm text-grey-7") \
                .bind_visibility_from(fold, "value", backward=lambda v: not v)

        def on_grading(new: dict) -> None:
            if new != exam_grading()[0]:
                save_exam_grading(new)
                chosen.set_text(f'({grades.METHODS[new["grade_method"]]})')
                sheet_table.refresh()

        def use_default() -> None:
            save_exam_grading(None)
            ui.navigate.reload()

        def make_default() -> None:
            CTX.settings.update(exam_grading()[0])
            settings.save(CTX.settings)
            ui.notify("This grading is now the default for the other exams")

        grading_editor(spec, on_grading, scores)
        with ui.row().classes("gap-2"):
            ui.button("Use the default grading", icon="restart_alt", on_click=use_default).props("flat dense") \
                .tooltip("Forget this exam's own grading: the one of Settings")
            ui.button("Make it the default", icon="star", on_click=make_default).props("flat dense") \
                .tooltip("This grading for the other exams too (Settings)")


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
        letters = final_letters(db(), exam_grading()[0], {c: g.sheet_score(db(), c, items) for c in db().copies()})

        book = s["export_format"] != "csv"   # the letter grades and the plots in sheets: workbooks only
        options = export_options(folder)

        def work():
            summary = export_all(Store(CTX.work), out, CTX.layout,
                                 grading_config(folder).get("id_label") or DEFAULT_LABEL, letters=letters,
                                 grade_in_scores=book and s["export_grade_sheet"], pdfs=pdfs,
                                 grade_in_pdfs=s["export_grade_pdfs"], fmt="." + s["export_format"],
                                 plots=book and s["export_plots"], percent_in_pdfs=s["export_percent_pdfs"],
                                 scores=scores, options=options)
            # the results also go into the snapshot, next to the exam as printed (never changed)
            snap = snapshot.add_results(folder, CTX.work, summary.scores, summary.pdfs if pdfs else None,
                                        exam=grading_config(folder)) if snapshot.current(folder) else None
            if snap and PENDING.get("folder") == folder:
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
            ui.label(f"Results added to {snap.name} (archive it with the scans)" if snap else
                     "No snapshot of the exam in this folder: the results are only in export/").classes("text-sm")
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


# -- settings --------------------------------------------------------------------

@ui.page("/settings")
def settings_page() -> None:
    """The local models: one group per use, each with its model, timeout and longest
    answer; remembered in the user config file and used everywhere in the app (the
    printer and scanner calibration is a section of its own: calibration.py)."""
    settings_header()
    theme.apply("settings")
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

    def model(key: str, label: str, none: bool = False, vision: bool = False) -> None:
        # the installed models (ollama list); a remembered one that is missing stays shown. `vision`: only the
        # models that can read images (Ollama says: /api/show), unless it doesn't say
        options = {m: m for m in installed}
        current = CTX.settings[key]
        if vision and installed:
            can_see = vision_models(ollama(), installed)
            if can_see is not None:
                options = {m: m for m in installed if m in can_see}
                if current in installed and current not in can_see:
                    options[current] = f"{current} (no vision)"
        if current and current not in options:
            options[current] = f"{current} (not installed)"
        if none:
            options = {"": "(none)"} | options
        ui.select(options, value=current, label=label, on_change=lambda e: save(key, e.value)).classes("w-80")

    def number(key: str, label: str, suffix: str, low: int, high: int, width: str = "w-48") -> None:
        ui.number(label, value=CTX.settings[key], min=low, max=high, step=1, format="%d", suffix=suffix,
                  on_change=lambda e: e.value and save(key, max(low, min(high, int(e.value))))).classes(width)

    def use_root(value: str) -> None:
        value = (value or "").strip()
        if value and not Path(value).expanduser().is_dir():
            ui.notify(f"Not a folder: {value}", type="negative")
            return
        CTX.settings["exams_root"] = value
        settings.save(CTX.settings)
        ui.notify(f"Exams root folder: {value or Path.home()}")

    folds = {"Exams root folder": "settings_root_open", "Grading scales": "settings_scales_open",
             "GUI settings": "settings_gui_open", "Offline AI features": "settings_ai_open",
             "Identification matches": "settings_ident_open"}

    def fold(title: str, icon: str, hint: str | None = None):
        """A card of the page, folded by a click on its title; its state remembered (`folds`)."""
        key = folds[title]
        return theme.fold_card(title, icon, CTX.settings[key], lambda v: (CTX.settings.__setitem__(key, v),
                                                                           settings.save(CTX.settings)), hint=hint)

    def entry(title: str, text: str, hint: str = "") -> None:
        """A setting inside a card: its bold title (and an (i) with `hint`), a short line."""
        with ui.row().classes("items-center gap-1 no-wrap mt-2"):
            ui.label(title).classes("font-bold")
            if hint:
                with ui.icon("info_outline", size="xs", color="grey-6").classes("cursor-help"):
                    ui.tooltip(hint).classes("text-sm max-w-md")
        ui.label(text).classes("text-sm text-grey-8")

    # two columns on a wide window (general and grading left, the offline AI right), one below
    with ui.element("div").classes("grid grid-cols-1 xl:grid-cols-2 gap-6 w-full max-w-7xl mx-auto items-start"):
        with ui.column().classes("gap-4 w-full min-w-0"):
            with fold("Exams root folder", "folder", hint="Where the file and folder dialogs start when "
                            "nothing else is known (e.g. the folder that holds your exams' working folders)."):
                ui.label("Empty: your home folder.").classes("text-sm text-grey-8")
                with ui.row().classes("items-center gap-2 w-full no-wrap"):
                    root = ui.input("Exams root folder", value=CTX.settings["exams_root"],
                                    placeholder=str(Path.home())).classes("grow")
                    ui.button("Browse", icon="folder_open", on_click=lambda: pick_path(
                        root.value, lambda p: (root.set_value(p), use_root(p)))).props("outline")
                    ui.button("Use", icon="check", on_click=lambda: use_root(root.value))

            with fold("GUI settings", "tune", hint="How the app and Grading look and behave."):
                entry("Dark theme", "The whole app in a dark theme, the tablet's Grading too.",
                      "Applies at once here, and on the other pages when they load. The page background colour "
                      "below is for the light theme only.")
                ui.switch("Dark theme", value=CTX.settings["dark_theme"],
                          on_change=lambda e: set_dark(bool(e.value))).mark("dark-theme")
                ui.separator()
                entry("Page background", "The colour behind the cards, on every page of the app (light theme).",
                      "Applies at once here, and on the other pages when they load. Not used by the dark theme.")
                with ui.row().classes("items-center gap-2"):
                    def set_dark(on: bool) -> None:
                        save("dark_theme", on)
                        theme.sync_dark()   # the pages loaded from now on
                        # the page drawn again for the new theme: switching it live left Quasar's components
                        # (the cards' text) in the old one
                        ui.navigate.reload()

                    def set_page_color(value: str | None) -> None:
                        if value and re.fullmatch(r"#[0-9a-fA-F]{6}", value):
                            save("page_color", value.lower())
                            if not CTX.settings["dark_theme"]:
                                ui.query("body").style(f"background: {value} !important")
                    page_box = ui.color_input("Colour", value=theme.page_color(), on_change=lambda e: set_page_color(e.value))                         .classes("w-40").mark("page-color")
                    reset_page = ui.button("Reset", icon="restart_alt",
                                           on_click=lambda: page_box.set_value(theme.PAGE_GREY))                         .props("flat dense no-caps").tooltip("The default light grey")
                    if CTX.settings["dark_theme"]:   # the colour is for the light theme: disabled in the dark one
                        page_box.disable()
                        reset_page.disable()
                ui.separator()
                entry("Stamp pen", "On a tablet, the stylus writes an X (two strokes) or a ~ (one stroke) on an answer.",
                      "A stroke is remembered, and shown in red, for this long after it ended: strokes closer "
                      "than that make one writing, and the mark is placed when it has passed.")
                settings_select("stamp_delay", "Stroke memory").classes("w-32")
                ui.separator()
                entry("Swipe help", "On a tablet, a dialog explains the two-finger swipes when Grading opens.")
                ui.switch("Show the swipe help", value=CTX.settings["swipe_help"],
                          on_change=lambda e: save("swipe_help", e.value))
                ui.separator()
                entry("Error life bar", "The errors of an answer as a bar, or as pixel hearts.",
                      "Hearts: one per error point, at most 10; green while kept, red where lost. "
                      "Applies when an answer is opened again.")
                settings_select("life_style", "Style").classes("w-32")
                ui.separator()
                entry("Comments on the answers", "Inline comments are drawn on the answer image in lines of "
                      "at most this many characters.", "Their own line breaks are kept.")
                number("comment_wrap", "Wrap inline comments at", "characters", 20, 200)

        with ui.column().classes("gap-4 w-full min-w-0"):
            with fold("Offline AI features", "auto_awesome",
                            hint="The models run in Ollama, on this computer: no data leaves it."):
                if problem:
                    theme.status("warning", f"{problem}. The model lists are empty until Ollama runs.")
                with ui.row().classes("items-center gap-2"):   # the dialog of the home screen's card (gui/modelsetup.py)
                    from .modelsetup import setup_dialog
                    ui.button("Setup wizard", icon="auto_fix_high",
                              on_click=lambda: setup_dialog(ui.navigate.reload)).props("outline").mark("model-setup")
                    ui.label("Start Ollama, download a model, choose the tasks that use it.") \
                        .classes("text-sm text-grey-8")
                groups = (
                    ("Answer transcription", "Reads the handwriting of written answers (Grading, Overview).",
                     "", "transcribe"),
                    ("Comment suggestions", "Writes a comment from the transcription and the solution.",
                     "Text only, no image. For sketch comments the model and the image size are taken from the "
                     "transcription settings (a vision model, sent the drawing).", "comment"),
                    ("Student identification", "Reads the name boxes of page 1 (Read, in Scan and read).",
                     "The second model reads again the sheets the first can't match to the class list.", "ident"))
                for title, text, hint, use in groups:
                    ui.separator()
                    entry(title, text, hint)
                    with ui.row().classes("items-center gap-4"):
                        if use == "ident":
                            model("ident_model", "Model", vision=True)
                            model("ident_model2", "Second model", none=True, vision=True)
                        else:
                            model(f"{use}_model", "Model", vision=use == "transcribe")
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
                    with ui.row().classes("items-center gap-4"):
                        number(f"{use}_timeout", "Timeout", "s", 1, 3600)
                        number(f"{use}_tokens", "Max answer length", "tokens", 16, 32768)

            with fold("Identification matches", "badge",
                      hint="How a proposed student is judged against what the model read on the sheet."):
                ui.label("A student proposed for a sheet is a perfect match (the only one with Confirm all) or a good match "
                         "from these matches, when the next best student is far enough behind; otherwise the match "
                         "is unclear.").classes("text-sm text-grey-8")
                ui.label("The match is 100% for a name written exactly as in the class list, less for each wrong "
                         "letter. It applies when the Identification page loads.").classes("text-sm text-grey-8")
                with ui.row().classes("items-center gap-4 mt-2"):
                    number("ident_perfect_min", "Perfect from", "%", 1, 100, "w-28")
                    number("ident_good_min", "Good from", "%", 1, 100, "w-28")
                    number("ident_margin_min", "Next student behind by", "points", 1, 100, "w-36")

        # the grading scales: a card over both columns (below them), one column on a narrow window
        with ui.element("div").classes("xl:col-span-2 w-full min-w-0"):
            with fold("Grading scales", "workspace_premium",
                      hint="An exam can have its own grading, set in its Results tab."):
                ui.label("The default letter grades of new exams.").classes("text-sm text-grey-8")
                grading_editor({k: CTX.settings[k] for k in grades.SPEC_KEYS},
                               lambda spec: [save(k, v) for k, v in spec.items()])
    ui.label(f"Saved in {settings.path()}").classes("text-xs text-grey-7 w-full text-center")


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
    for section, key in FOLDERS.items():
        if CTX.settings.get(key) and not Path(CTX.settings[key]).is_dir():
            clear_exam_dir(section)   # the remembered working folder is gone (deleted, moved): start new
    folder = exam_dir("correct")
    if work is None and folder:
        snapshot.restore_results(folder)   # build/ deleted: the last export's store
        work = read_dir(folder)
    CTX.work = CTX.layout = None
    CTX.problem = ""
    if work is not None and results_db(work).exists():
        load_work(work)   # a problem doesn't stop the app: Scan and read shows it
