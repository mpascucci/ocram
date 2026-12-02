"""Pieces shared by the sections of the GUI (exam generation, exam correction, calibration):
the home button, folder and file choosers, checking a working folder (its contents: ocram/examfolder.py),
running a long step in the background with a progress bar, opening files in the
system's applications, building the exam (Typst).
"""

import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from nicegui import Client, background_tasks, context, run, ui

from . import settings
from ..build import BuildError, build as build_exam
from ..examfolder import BUILD, exam_file, layout_file
from ..roster import Student, columns_of, guess_columns, propose_label, read_table, sheet_names, students_from
from ..scan import check_data_location
from ..scanio import list_inputs

ROSTER_EXT = {".csv", ".xlsx", ".xlsm"}


def code_problem(value: str | None) -> str | None:
    """Why `value` can't be a code of the exam identifier (capitals A-Z and digits only, they go in the QR codes),
    naming the characters not allowed; None if it is fine. Lower-case letters are not a problem: the box
    capitalises them (`capital_code`)."""
    value = (value or "").strip().upper()
    bad = list(dict.fromkeys(c for c in value if not ("A" <= c <= "Z" or "0" <= c <= "9")))
    if bad:
        shown = ", ".join("space" if c.isspace() else f"'{c}'" for c in bad)
        return f"Not allowed: {shown}. Capitals A-Z and digits only"
    return None if value else "Capitals and digits only"


def capital_code(box: ui.input) -> None:
    """A code box of the exam identifier: the letters typed become capitals at once, and anything but capitals
    and digits (symbols, spaces, accents) is warned about under the box."""
    box.props('input-style="text-transform: uppercase"')
    box.validation = code_problem
    box.on_value_change(lambda e: box.set_value(e.value.upper()) if e.value and e.value != e.value.upper() else None)


def open_once(dialog: ui.dialog) -> None:
    """Open a dialog that removes itself from the page when closed."""
    dialog.on_value_change(lambda e: None if e.value else dialog.delete())
    dialog.open()


def home_button() -> None:
    """First in every header: back to the home screen (main.py)."""
    ui.button(icon="home", on_click=lambda: ui.navigate.to("/")).props("flat round dense color=white") \
        .tooltip("Home: generation, correction, calibration")


FULLSCREEN_JS = """(e) => { const d = document, el = d.documentElement;
  if (d.fullscreenElement || d.webkitFullscreenElement) (d.exitFullscreen || d.webkitExitFullscreen).call(d);
  else (el.requestFullscreen || el.webkitRequestFullscreen).call(el); }"""
FULLSCREEN_WATCH = """<script>if (!window.omrFsWatch) { window.omrFsWatch = true;
  for (const t of ['fullscreenchange', 'webkitfullscreenchange']) document.addEventListener(t, () => {
    const on = !!(document.fullscreenElement || document.webkitFullscreenElement);
    for (const i of document.querySelectorAll('.omr-fullscreen .q-icon')) i.textContent = on ? 'fullscreen_exit' : 'fullscreen'; }); }</script>"""


def settings_button() -> None:
    """Last in every header: a full screen switch, then the Settings page, shared by the sections."""
    ui.button(icon="fullscreen").props("flat round dense color=white").classes("omr-fullscreen") \
        .on("click", js_handler=FULLSCREEN_JS).mark("fullscreen-header").tooltip("Full screen on or off")
    ui.add_body_html(FULLSCREEN_WATCH)
    ui.button(icon="settings", on_click=lambda: ui.navigate.to("/settings")).props("flat round dense color=white") \
        .classes("omr-settings").tooltip("Settings: exams root folder, local models, display")   # found by point_to_settings


PROCESS_ICONS = {"done": ("check_circle", "positive"), "todo": ("radio_button_unchecked", "grey-6"),
                 "none": ("remove_circle_outline", "grey-6"), "warning": ("warning", "amber-8"),
                 "blocked": ("cancel", "negative")}


def process_rows(steps: list[tuple[int, str, str, str, Path | str | None]]) -> None:
    """The Process panel of a section (generation, correction): each step as (indent, label, state,
    note, target), state "done", "todo", "none" (optional, not used), "warning" (done, with warnings)
    or "blocked" (something to resolve before going on); a click on the label opens the
    target, a file or folder (Path) or a page of the app (str)."""
    ui.label("Process").classes("text-lg font-bold")
    for indent, label, state, note, target in steps:
        icon, color = PROCESS_ICONS[state]
        with ui.row().classes("items-start gap-2 no-wrap" + (" pl-7" if indent else "")):
            ui.icon(icon, color=color, size="sm")
            with ui.column().classes("gap-0"):
                text = ui.label(label).classes("font-medium" if state in ("done", "warning", "blocked")
                                               else "text-grey-6")
                if isinstance(target, Path):
                    text.classes("cursor-pointer underline decoration-dotted").on(
                        "click", lambda t=target: open_path(t)).tooltip(f"Open {target.name}")
                elif target:
                    text.classes("cursor-pointer underline decoration-dotted").on(
                        "click", lambda t=target: ui.navigate.to(t))
                if note:
                    ui.label(note).classes("text-xs whitespace-pre-line " + ("text-negative" if state == "blocked" else
                                                         "text-amber-9" if state == "warning" else
                                                         "text-orange-9" if state == "todo" and target
                                                         else "text-grey-7"))


# -- working folder -------------------------------------------------------------------

def check_folder(folder: Path) -> list[str] | str:
    """Warnings for a working folder, or an error message if it can't be used."""
    if not folder.is_dir():
        return f"Not a folder: {folder}"
    warnings: list[str] = []
    try:
        check_data_location(folder, "working folder", False, warnings.append)
    except SystemExit as e:
        return str(e)
    return warnings


def scan_files(folder: Path) -> list[Path]:
    try:
        return list_inputs([folder]) if folder.is_dir() else []
    except (OSError, ValueError):
        return []


# -- choosers -----------------------------------------------------------------------

def has_snapshot(folder: Path) -> bool:
    """A working folder whose exam copies were made: it holds the exam's snapshot zip."""
    try:
        return any(folder.glob("*_snapshot_*.zip"))
    except OSError:
        return False


def is_graded(folder: Path) -> bool:
    """A working folder whose grades were exported at least once: the scores file is in its export/."""
    try:
        return any((folder / "export").glob("*_scores.*"))
    except OSError:
        return False


def is_exam_folder(folder: Path) -> bool:
    """A working folder initialized with an exam (its build/exam.toml), copies made or not."""
    try:
        return exam_file(folder).is_file()
    except OSError:
        return False


def pick_path(start: str, on_pick: Callable, files: set[str] | None = None, multiple: bool = False) -> None:
    """Dialog to browse this computer (the apps run locally) and choose a folder, or
    with `files` (extensions) a file. It starts at `start` (or its folder), else at the exams
    root folder of the settings. A click selects a folder or file (highlighted); a double click or
    Open enters a folder (Enter on the selected one too); Choose takes the selection, else the
    folder you are in. The places (Home, Exams, Desktop, Downloads) are on the left, the folder's
    path above as a trail whose parts can be clicked. With `multiple` (folders only) a click adds a
    folder to the selection or takes it off, Choose takes all of them, and `on_pick` gets the list of
    their paths (else the path)."""
    from .theme import ORANGE   # (theme imports this module)
    root = settings.exams_root(settings.load())
    first = Path(start).expanduser() if start else root
    here = {"dir": first if first.is_dir() else first.parent if first.parent.is_dir() else root}
    selected: dict = {"path": None, "paths": []}   # the one selected, or (`multiple`) those selected in this folder
    rows: dict[Path, ui.element] = {}   # the listed entries, to highlight the selected one without redrawing
    # Exams is always there; without a folder in the settings (or one that is gone) it says to set it, instead of
    # leading to the home folder
    configured = settings.load()["exams_root"]
    exams_set = bool(configured) and Path(configured).expanduser().is_dir()
    others = [(label, icon, path) for label, icon, path in (
        ("Home", "home", Path.home()), ("Desktop", "desktop_windows", Path.home() / "Desktop"),
        ("Downloads", "download", Path.home() / "Downloads")) if path.is_dir()]
    places = [others[0], ("Exams", "folder_special", root if exams_set else None), *others[1:]]   # Home is first

    # no text selection in the dialog: a double click that enters a folder would select a word and show
    # the browser's mini menu (Edge); the new folder's name field stays editable
    ui.add_css(".omr-picker { user-select: none; } .omr-picker input { user-select: text; }")
    with ui.dialog() as dialog, ui.card().classes("w-[46rem] omr-picker"):
        @ui.refreshable
        def listing() -> None:
            d = here["dir"]
            rows.clear()
            with ui.row().classes("w-full items-center gap-0 no-wrap"):
                with ui.row().classes("grow items-center gap-0").style("flex-wrap: wrap"):   # the trail
                    parts = d.parts
                    for k, part in enumerate(parts):
                        target = Path(*parts[:k + 1])
                        if k:
                            ui.icon("chevron_right").classes("text-grey-6")
                        ui.button(part.rstrip("/\\") or part,
                                  on_click=lambda target=target: go(target)).props("flat dense no-caps")
                if not files:
                    ui.button(icon="create_new_folder", on_click=lambda: new_row.set_visibility(True)) \
                        .props("flat dense round").tooltip("New folder")
                ui.button(icon="refresh", on_click=lambda: listing.refresh()).props("flat dense round") \
                    .tooltip("Update the list (folders and files made outside the app)")
            if not files:
                # the name of a new folder inside this one; created, then opened
                with ui.row().classes("items-center gap-2 w-full no-wrap") as new_row:
                    # Enter: the name as typed (read in the browser: the value may not have reached the
                    # server yet), the key kept from the dialog
                    name = ui.input("New folder name").props("dense autofocus").classes("grow") \
                        .on("keydown.enter.prevent.stop", lambda e: create(e.args),
                            js_handler="(e) => emit(e.target.value)")
                    ui.button("Create", icon="check", on_click=lambda: create(name.value)).props("flat dense")
                    ui.button(icon="close", on_click=lambda: new_row.set_visibility(False)).props("flat dense round")
                new_row.set_visibility(False)
            try:
                entries = [p for p in d.iterdir() if not p.name.startswith(".")]
            except OSError as e:
                entries = []
                ui.label(f"cannot open: {e}").classes("text-negative text-sm")
            subdirs = sorted((p for p in entries if p.is_dir()), key=lambda p: p.name.lower())
            found = sorted((p for p in entries if files and p.is_file() and p.suffix.lower() in files),
                           key=lambda p: p.name.lower())
            with ui.row().classes("w-full no-wrap gap-2"):
                with ui.column().classes("w-36 gap-0 shrink-0"):   # the places
                    for label, icon, path in places:
                        ui.button(label, icon=icon, on_click=lambda path=path: go(path) if path else set_exams_folder()) \
                            .props("flat dense no-caps align=left").classes("w-full").mark(f"place-{label.lower()}")
                with ui.scroll_area().classes("h-72 grow border"):
                    for sub in subdirs:
                        with ui.item(on_click=lambda sub=sub: select(sub)).props("clickable dense") \
                                .mark(f"entry-{sub.name}") as row:
                            if is_graded(sub):   # grades exported at least once: a green folder marked A+
                                with ui.element("div").classes("relative mr-2").style("width: 24px; height: 24px") \
                                        .tooltip("Graded (the grades were exported)"):
                                    ui.icon("folder", size="24px").classes("text-green-7")
                                    ui.label("A+").style("position: absolute; left: 0; right: 0; top: 7px; "
                                                         "text-align: center; font-size: 9px; font-weight: 900; "
                                                         "line-height: 1; color: white")
                            elif has_snapshot(sub):   # a working folder with exam copies made
                                ui.icon("folder_zip", size="24px").classes("mr-2 text-blue-8") \
                                    .tooltip("An exam with its copies made (it has a snapshot)")
                            elif is_exam_folder(sub):   # an exam being written, no copies made yet
                                ui.icon("snippet_folder", size="24px").classes("mr-2").style(f"color: {ORANGE}") \
                                    .tooltip("An exam (no copies made yet)")
                            else:
                                ui.icon("folder", size="24px").classes("mr-2 text-amber-5")
                            ui.label(sub.name)
                        row.on("dblclick", lambda sub=sub: go(sub))
                        row.on("keydown.enter", lambda sub=sub: go(sub))
                        rows[sub] = row
                    for f in found:
                        with ui.item(on_click=lambda f=f: select(f)).props("clickable dense") \
                                .mark(f"entry-{f.name}") as row:
                            ui.icon("description", size="24px").classes("mr-2 text-grey-7")
                            ui.label(f.name)
                        row.on("dblclick", lambda f=f: choose(f))
                        rows[f] = row
                    if not subdirs and not found:
                        ui.label("(empty)").classes("text-grey-7 text-sm p-2")
            show_selection()

        def show_selection() -> None:
            """The highlight and the buttons follow the selection."""
            sel = selected["path"]
            chosen = selected["paths"] if multiple else [sel] if sel is not None else []
            for path, row in rows.items():
                row.classes(add="bg-blue-1" if path in chosen else "", remove="" if path in chosen else "bg-blue-1")
            open_button.set_enabled(len(chosen) == 1 and chosen[0].is_dir())
            if files:   # Choose: always this label
                pick_button.set_enabled(sel is not None and sel.is_file())
            elif multiple:
                pick_button.set_text(f"Choose {len(chosen)}" if len(chosen) > 1 else "Choose")

        def select(p: Path) -> None:
            if multiple:   # a click adds it to the selection or takes it off
                selected["paths"] = [q for q in selected["paths"] if q != p] if p in selected["paths"] \
                    else selected["paths"] + [p]
            selected["path"] = p
            show_selection()

        def set_exams_folder() -> None:
            """The Exams place without an exams folder in the settings: say where to set it."""
            with ui.dialog() as ask, ui.card().classes("w-[24rem]"):
                ui.label("Set the exams folder in the settings.").mark("exams-folder-missing")
                with ui.row().classes("items-center gap-1 text-sm text-grey-7").mark("exams-folder-hint"):
                    ui.label("Click the gear")
                    ui.icon("settings", size="xs")
                    ui.label("at the top right of the app.")
                with ui.row().classes("w-full justify-end"):
                    ui.button("OK", on_click=ask.close).props("flat")
            ask.on("hide", ask.delete)   # one dialog per click, none left behind
            ask.open()

        def go(d: Path) -> None:
            here["dir"] = d
            selected["path"] = None
            selected["paths"] = []
            listing.refresh()

        def create(value: str) -> None:
            value = (value or "").strip()
            if not value or "/" in value or "\\" in value or value in (".", ".."):
                ui.notify("A folder name, without / or \\", type="warning")
                return
            new = here["dir"] / value
            if new.exists():
                ui.notify(f"Already exists: {value}", type="warning")
                return
            try:
                new.mkdir()
            except OSError as e:
                ui.notify(f"Cannot create {value}: {e}", type="negative")
                return
            ui.notify(f"Folder created: {value}")
            selected["path"] = new
            selected["paths"] = selected["paths"] + [new]
            listing.refresh()   # stays on this folder: the new one in its list, selected

        def choose(p: Path) -> None:
            on_pick(str(p))
            dialog.close()

        def choose_selection() -> None:
            if multiple:   # the folders selected, else the one you are in
                on_pick([str(p) for p in selected["paths"] or [here["dir"]]])
                dialog.close()
                return
            sel = selected["path"]
            choose(sel if sel is not None else here["dir"])

        body = ui.column().classes("w-full gap-1")   # the listing, above the buttons
        with ui.row().classes("w-full items-center no-wrap"):
            if multiple:
                ui.label("Click folders to select several").classes("text-sm text-grey-7")
            ui.space()
            ui.button("Cancel", on_click=dialog.close).props("flat")
            open_button = ui.button("Open", icon="folder_open",
                                    on_click=lambda: go(selected["path"]) if selected["path"] else None).props("flat")
            pick_button = ui.button("Choose", icon="check", on_click=choose_selection).props("color=primary")
        with body:
            listing()
    open_once(dialog)


CLASS_LIST_TEXT = ("Students write their identifier on the exam to be recognised: a student ID or an email "
                   "address, for example. Choose the column that holds it. Only these three columns are kept "
                   "(in class_list.csv); the file itself is not copied.")
PREVIEW_ROWS = 8


def class_list_dialog(source: Path, on_save: Callable[[list[Student], str], None], with_label: bool) -> None:
    """Import a class list (plan/6-identifier-roster.md): the sheet (Excel), the header row and
    the First name, Last name and Identifier columns, guessed then checked on a preview;
    `with_label` (generation app) also asks the label printed before the identifier line.
    Save calls `on_save(students, label)`."""
    try:
        sheets = sheet_names(source)
        rows = read_table(source, sheets[0] if sheets else None)
    except Exception as e:   # not a spreadsheet, locked file...
        ui.notify(f"{source.name}: cannot be read ({e})", type="negative", multi_line=True)
        return
    header, guess = guess_columns(rows)
    state = {"rows": rows, "header": header}
    fields = {"first_name": "First name", "last_name": "Last name", "identifier": "Identifier"}

    # at page level: opened from the file browser, whose dialog deletes itself (and what is in it)
    page = ui.context.client.layout
    with page, ui.dialog() as dialog, ui.card().classes("w-[64rem] max-w-full"):
        ui.label(f"Class list: {source.name}").classes("text-lg font-bold")
        ui.label(CLASS_LIST_TEXT).classes("text-sm")
        with ui.row().classes("items-end gap-4"):
            if len(sheets) > 1:
                ui.select(sheets, value=sheets[0], label="Sheet", on_change=lambda e: load_sheet(e.value)) \
                    .classes("w-48")
            header_in = ui.number("Header row", value=header + 1, min=1, step=1, format="%d",
                                  on_change=lambda: set_header()).classes("w-28")
            selects = {f: ui.select({}, label=name, on_change=lambda: changed()).classes("w-48")
                       for f, name in fields.items()}
            label_in = ui.input("Label printed on the sheet").classes("w-56") if with_label else None
        if label_in:
            ui.label("The label is printed before the line where students write their identifier, so they "
                     "know what to write.").classes("text-xs text-grey-8")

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
            students, warnings = current()
            if students is None:
                ui.label("Choose three different columns.").classes("text-sm text-orange-9")
                return
            ui.label(f"{len(students)} students").classes("font-bold")
            for w in warnings[:8]:
                ui.label(w).classes("text-sm text-orange-9")
            if len(warnings) > 8:
                ui.label(f"... and {len(warnings) - 8} more").classes("text-sm text-orange-9")

        area = ui.column().classes("w-full gap-1")   # preview and checks, once the columns are set
        with ui.row().classes("w-full"):
            ui.space()
            ui.button("Cancel", on_click=dialog.close).props("flat")
            ui.button("Save", icon="check", on_click=lambda: save()).props("color=primary")

    def current() -> tuple[list[Student] | None, list[str]]:
        columns = {f: sel.value for f, sel in selects.items()}
        if None in columns.values() or len(set(columns.values())) < 3:
            return None, []
        warnings: list[str] = []
        return students_from(state["rows"], state["header"], columns, warnings.append), warnings

    def fill_selects(found: dict[str, int]) -> None:
        rows, h = state["rows"], state["header"]
        head = rows[h] if h < len(rows) else []
        options = {i: name or f"(column {i + 1})" for i, name in enumerate(head)}
        for f, sel in selects.items():
            sel.set_options(options, value=found.get(f))
        set_label()

    def set_label() -> None:
        col = selects["identifier"].value
        if label_in is not None:
            values = [r[col] for r in state["rows"][state["header"] + 1:] if col is not None and col < len(r)]
            label_in.set_value(propose_label(values))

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
        set_header()   # also when the header row number is the same

    def changed() -> None:
        checks.refresh()

    selects["identifier"].on_value_change(lambda: set_label())
    fill_selects(guess)
    with area:
        preview()
        checks()

    def save() -> None:
        students, _ = current()
        if not students:
            ui.notify("No students: choose the columns", type="warning")
            return
        dialog.close()
        with page:   # a confirmation it opens must outlive this dialog
            on_save(students, label_in.value if label_in else "")

    open_once(dialog)


def open_path(path: Path) -> None:
    """Open a file or folder with the system's default application (a folder: the file browser)."""
    if sys.platform == "win32":
        os.startfile(path)  # noqa: S606 (local app, the user's own files)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])


# -- long steps: one at a time, in a thread, with progress ----------------------------

STEP: dict = {"name": "", "running": False, "phase": "", "done": 0, "total": 0, "log": [], "error": "",
              "stop": False, "stopped": False}


class Stopped(Exception):
    """The user stopped the step (Stop): raised at its next progress report."""


def write_timing(path: Path, name: str, outcome: str, phases: list[list], lines: list[tuple[float, str]],
                 total: float) -> None:
    """The timing file of a step: the duration of each phase (as the step reported it), then its log with the
    elapsed time. Counts and seconds only, no student data."""
    out = [f"{name}: {outcome}, {total:.1f} s", "",
           "phases (seconds from its first report to the next phase's, items done/total):"]
    ends = [p[1] for p in phases[1:]] + [total]
    for (ph, start, done, n), end in zip(phases, ends):
        out.append(f"  {end - start:8.1f}  {done}/{n}  {ph}")
    out += ["", "log (elapsed seconds):"] + [f"  {t:8.1f}  {m}" for t, m in lines]
    try:
        path.write_text("\n".join(out) + "\n", encoding="utf-8")
    except OSError:
        pass   # a log must never break the step


def run_step(name: str, work: Callable[[Callable, Callable], None], after: Callable[[], None] | None = None,
             timing_file: Path | None = None) -> None:
    """Run `work(log, progress)` in a thread; `after` runs in the app when it succeeds.
    Stop (STEP["stop"]) takes effect at the next progress report: the steps keep what is done
    (Read resumes from there). `timing_file`: where to write the phases' durations and the timed log
    when the step ends (success, error or stop)."""
    if STEP["running"]:
        ui.notify("Another step is running", type="warning")
        return
    STEP.update(name=name, running=True, phase="", done=0, total=0, log=[], error="", stop=False, stopped=False)
    t0 = time.monotonic()
    phases: list[list] = []          # [phase, start, done, total]
    timed: list[tuple[float, str]] = []

    def log(msg: str) -> None:
        STEP["log"].append(msg)
        timed.append((time.monotonic() - t0, msg))

    def progress(phase: str, done: int, total: int) -> None:
        if STEP["stop"]:
            raise Stopped
        now = time.monotonic() - t0
        if phases and phases[-1][0] == phase:
            phases[-1][2:] = [done, total]
        else:
            phases.append([phase, now, done, total])
        STEP.update(phase=phase, done=done, total=total)

    slot, client = context.slot, context.client   # `after` builds UI: in the page that started the step

    def place():
        """Where `after` builds: the slot the step started from, or the page's layout if that was
        redrawn meanwhile (the exam colour's picker, redrawn as it starts a build)."""
        parent = slot._parent()
        return slot if parent is not None and not parent.is_deleted else client.layout

    async def task() -> None:
        try:
            await run.io_bound(work, log, progress)
            if after and client.id in Client.instances:   # not if that page was closed or reloaded
                with place():
                    after()
        except Stopped:
            STEP["stopped"] = True
            log("stopped: what was done is kept; Read again to go on")
        except (Exception, SystemExit) as e:   # check_data_location raises SystemExit
            STEP["error"] = str(e) or type(e).__name__
            log(f"error: {STEP['error']}")
        finally:
            if timing_file:
                write_timing(timing_file, name, step_state(), phases, timed, time.monotonic() - t0)
            STEP["running"] = False
    background_tasks.create(task())


def step_state() -> str:
    return "running" if STEP["running"] else "stopped" if STEP["stopped"] else "failed" if STEP["error"] else "done"


def step_dialog(buttons: list, close_after: float = 1.0, every: float = 0.5,
                show_button: bool = True) -> ui.button | None:
    """The progress of the current step in a dialog, opened while it runs (also when coming back to
    the page), with Stop; Close once it ended (by itself `close_after` seconds after a success;
    checked every `every` seconds). `buttons` disabled while it runs. Returns a button that opens
    it again (hidden before any step), unless `show_button` is False (None)."""
    with ui.dialog().props("persistent") as dialog, ui.card().classes("w-[48rem] max-w-full"):
        title = ui.label().classes("text-lg font-bold")
        with ui.row().classes("items-center gap-3 w-full no-wrap"):
            bar = ui.linear_progress(value=0, show_value=False).classes("grow")
            count = ui.label().classes("text-sm text-grey-8 whitespace-nowrap")
        phase = ui.label().classes("text-sm text-grey-8")
        with ui.expansion("Log", value=False).classes("w-full").props("dense switch-toggle-side"):
            log = ui.log(max_lines=300).classes("w-full h-64 text-xs")
        with ui.row().classes("w-full"):
            ui.space()
            stop = ui.button("Stop", icon="stop", on_click=lambda: request_stop()).props("color=negative outline") \
                .tooltip("Stops after the current page or sheet; what is done is kept")
            close = ui.button("Close", on_click=dialog.close)
    show = ui.button("Show logs", icon="receipt_long", on_click=dialog.open).props("flat dense") if show_button else None
    seen = {"lines": 0, "key": None, "running": False}

    def request_stop() -> None:
        STEP["stop"] = True
        STEP["log"].append("stopping after the current page or sheet...")

    def tick() -> None:
        for b in buttons:
            b.set_enabled(not STEP["running"])
        if show:
            show.set_visibility(bool(STEP["name"]) and not STEP["running"])
        if not STEP["name"]:
            return
        state = step_state()
        if STEP["running"] and not seen["running"]:
            dialog.open()   # a step started (here, or before coming back to the page)
        elif seen["running"] and state == "done":
            ui.timer(close_after, dialog.close, once=True)   # failed or stopped: stays open, to read why
        seen["running"] = STEP["running"]
        title.set_text(f"{STEP['name']}: {state}")
        title.classes(replace="text-lg font-bold" + (" text-negative" if state == "failed" else
                                                    " text-orange-9" if state == "stopped" else ""))
        phase.set_text(STEP["phase"])
        if STEP["running"] and not STEP["total"]:
            bar.props(add="indeterminate")
        else:
            bar.props(remove="indeterminate")
        bar.set_value(STEP["done"] / STEP["total"] if STEP["total"] else (0 if STEP["running"] else 1))
        count.set_text(f"{STEP['done']} / {STEP['total']}" if STEP["total"] else "")
        stop.set_visibility(STEP["running"])
        stop.set_enabled(not STEP["stop"])
        stop.set_text("Stopping..." if STEP["stop"] else "Stop")
        close.set_visibility(not STEP["running"])
        if seen["key"] != id(STEP["log"]):
            seen.update(key=id(STEP["log"]), lines=0)
            log.clear()
        for line in STEP["log"][seen["lines"]:]:
            log.push(line)
        seen["lines"] = len(STEP["log"])

    tick()
    ui.timer(every, tick)
    return show


def step_status(buttons: list) -> None:
    """Progress bar, phase and log of the current step; `buttons` disabled while it runs."""
    with ui.card().classes("w-full"):
        with ui.row().classes("items-center gap-3 w-full no-wrap"):
            title = ui.label().classes("font-bold whitespace-nowrap")
            bar = ui.linear_progress(value=0, show_value=False).classes("grow")
            count = ui.label().classes("text-sm text-grey-8 whitespace-nowrap")
        log = ui.log(max_lines=300).classes("w-full h-40 text-xs")
    seen = {"lines": 0, "key": None}

    def tick() -> None:
        for b in buttons:
            b.set_enabled(not STEP["running"])
        if not STEP["name"]:
            title.set_text("No step run yet")
            return
        state = step_state()
        title.set_text(f"{STEP['name']}: {state}" + (f" – {STEP['phase']}" if STEP["phase"] else ""))
        # unknown length (the build): an indeterminate bar while running
        if STEP["running"] and not STEP["total"]:
            bar.props(add="indeterminate")
        else:
            bar.props(remove="indeterminate")
        bar.set_value(STEP["done"] / STEP["total"] if STEP["total"] else (0 if STEP["running"] else 1))
        count.set_text(f"{STEP['done']} / {STEP['total']}" if STEP["total"] else "")
        if seen["key"] != id(STEP["log"]):
            seen.update(key=id(STEP["log"]), lines=0)
            log.clear()
        for line in STEP["log"][seen["lines"]:]:
            log.push(line)
        seen["lines"] = len(STEP["log"])

    tick()
    ui.timer(0.5, tick)


# -- build ------------------------------------------------------------------------------

def build(source: Path, solutions: bool) -> Callable:
    """Build the proof-reading exam PDF (with the layout and items files in build/) or the
    solutions PDF, next to the source (ocram/build.py)."""
    def work(log, progress) -> None:
        progress("compiling", 0, 0)
        try:
            built = build_exam(source, solutions)
        except BuildError as e:
            raise RuntimeError(f"Typst: {e}") from None
        for warning in built.warnings:
            log(f"warning: {warning}")
        log(f"built {built.pdf.name}" + ("" if solutions else
            f" and {BUILD}/{layout_file(source).name}; total weight of the graded items: {built.total_weight:g}"))
    return work
