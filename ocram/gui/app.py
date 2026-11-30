"""The shared base of the app (main.py; plan/4-gui.md): the state the sections have in common (the settings,
the working folder, the local model and its background jobs), the tab bar and header of the correction pages,
and `setup()`, which points the app at a working folder and registers the pages.

The correction section's screens are one module each: overview_page, ident_page, flags_page, grade_page,
results_page, export_page, settings_page (shared by the sections); scanread.py has Scan and read. What
several of them use is in page_helpers (small shared helpers), answer_views (how an answer is shown) and
grading_scale (the grading scale editor). The pages import this module, never the reverse (setup()
imports them when it runs).
"""

import asyncio
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from nicegui import app, background_tasks, ui

from .. import grading as g, stats, snapshot
from ..examfolder import read_dir, results_db
from ..export import layout_of
from ..layout import Layout
from ..ollama import Ollama, abort_all
from ..store import Store
from . import settings, tablet
from .tablet import tablet_button
from .common import STEP, check_folder, home_button, settings_button


LINE_GAP_MM = 9   # omr.typ's line-gap: a written answer of one line is struck through at 0 points, of more crossed out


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


def media(path: Path | str) -> str:
    """URL of a file in the work folder."""
    rel = Path(path).resolve().relative_to(CTX.work.resolve()).as_posix()
    return f"{CTX.media_route}/{rel}"


def ollama(use: str = "") -> Ollama:
    """Client of the local model; for a `use` ("transcribe", "comment", "ident"), with
    the timeout and max answer length of its settings (comments: also their variety)."""
    if use:   # (identification: the timeout of its first reading; Read sets each request's, ident.identify)
        key = "ident_timeout_downscaled" if use == "ident" else f"{use}_timeout"
        return Ollama(CTX.ollama_url, timeout=float(CTX.settings[key]),
                      num_predict=CTX.settings[f"{use}_tokens"],
                      temperature=CTX.settings["comment_variety"] if use == "comment" else 0)
    return Ollama(CTX.ollama_url)


def blocked() -> str:
    """Why Grading and the export must wait (flags to resolve, students to confirm), "" if they needn't."""
    return g.grading_blocked(db()) if has_work() else ""


# grading statistics (ocram/stats.py): the page of each event, by the path of the page handling it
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
    ui.label("Exam Grading").classes("text-lg font-bold")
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


# the two kinds of correction pages: compact ones (the steps around the work: a column of cards, at most
# 1024 px) and wide ones (all the others, which hold images and tables, content at most 1800 px); centred.
# The cap is on `.nicegui-content`, which has 16 px of padding on each side: 1800 + 32 for an 1800 px content.
COMPACT_PAGES = ("Scan and read", "Export")
COMPACT_WIDTH, WIDE_WIDTH = "max-w-5xl", "max-w-[1832px]"


def header(active: str, touch: str = "", on_help: Callable | None = None) -> None:
    """`touch`: Grading on a tablet ("tablet": a paired device) or its preview on the PC ("preview"):
    no tabs, Process panel or settings, only Grading (tablet.py), and a help button (`on_help`)
    at the right end. Also sets the page's content width."""
    if touch:
        with ui.header().classes("items-center gap-3 bg-blue-8"):
            ui.icon("tablet_mac", size="sm")
            ui.label("Exam Grading").classes("text-lg font-bold")
            ui.space()
            pause_button()
            model_indicator()
            if touch == "preview":   # the PC's browser: back to the full page
                ui.button("Leave tablet view", icon="close", on_click=lambda: ui.navigate.to("/grade")) \
                    .props("flat dense no-caps color=white")
            if on_help:
                ui.button(icon="help_outline", on_click=on_help).props("flat round color=white size=lg") \
                    .mark("tablet-help-button")
        return
    ui.query(".nicegui-content").classes(
        (COMPACT_WIDTH if active in COMPACT_PAGES else WIDE_WIDTH) + " mx-auto")
    from .scanread import process_panel   # it uses this module
    drawer = process_panel(active)
    with ui.header().classes("items-center gap-4 bg-blue-8 no-wrap omr-nowrap"):   # never on two lines, nor its children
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
        # a job that ended well ("Done"): hidden 1 s later (a stopped or cancelled one stays until hidden)
        if job is CTX.job and job is not None and not job["running"] and not job["error"] and not job["cancel"]:
            if time.monotonic() - job.setdefault("ended", time.monotonic()) >= 1.0:
                CTX.job = job = None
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
    # importing the pages registers their routes
    from . import export_page, flags_page, grade_page, ident_page, overview_page, results_page, settings_page  # noqa: F401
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
