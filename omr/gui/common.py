"""Pieces shared by the two GUI apps (exam generation, exam correction): folder and
file choosers, checking a working folder (its contents: omr/examfolder.py),
running a long step in the background with a progress bar, opening files in the
system's applications, LaTeX builds.
"""

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from nicegui import background_tasks, run, ui

from .. import printconfig
from ..examfolder import BUILD, PACKAGE_DIR
from ..scan import check_data_location
from ..scanio import list_inputs

ROSTER_EXT = {".csv", ".xlsx", ".xlsm"}


def open_once(dialog: ui.dialog) -> None:
    """Open a dialog that removes itself from the page when closed."""
    dialog.on_value_change(lambda e: None if e.value else dialog.delete())
    dialog.open()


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


def rosters(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in ROSTER_EXT
                  and not p.name.startswith("~$"))


def scan_files(folder: Path) -> list[Path]:
    try:
        return list_inputs([folder]) if folder.is_dir() else []
    except (OSError, ValueError):
        return []


# -- choosers -----------------------------------------------------------------------

def pick_path(start: str, on_pick: Callable[[str], None], files: set[str] | None = None) -> None:
    """Dialog to browse this computer (the apps run locally) and choose a folder, or
    with `files` (extensions) a file."""
    first = Path(start).expanduser() if start else Path.home()
    here = {"dir": first if first.is_dir() else first.parent if first.parent.is_dir() else Path.home()}

    with ui.dialog() as dialog, ui.card().classes("w-[40rem]"):
        @ui.refreshable
        def listing() -> None:
            d = here["dir"]
            ui.label(str(d)).classes("font-mono text-sm break-all")
            with ui.row().classes("gap-1"):
                ui.button("Up", icon="arrow_upward", on_click=lambda: go(d.parent)).props("flat dense")
                ui.button("Home", icon="home", on_click=lambda: go(Path.home())).props("flat dense")
                downloads = Path.home() / "Downloads"
                if downloads.is_dir():
                    ui.button("Downloads", icon="download", on_click=lambda: go(downloads)).props("flat dense")
            try:
                entries = [p for p in d.iterdir() if not p.name.startswith(".")]
            except OSError as e:
                entries = []
                ui.label(f"cannot open: {e}").classes("text-negative text-sm")
            subdirs = sorted((p for p in entries if p.is_dir()), key=lambda p: p.name.lower())
            found = sorted((p for p in entries if files and p.is_file() and p.suffix.lower() in files),
                           key=lambda p: p.name.lower())
            with ui.scroll_area().classes("h-72 w-full border"):
                for sub in subdirs:
                    with ui.item(on_click=lambda sub=sub: go(sub)).props("clickable dense"):
                        ui.icon("folder").classes("mr-2 text-amber-8")
                        ui.label(sub.name)
                for f in found:
                    with ui.item(on_click=lambda f=f: choose(f)).props("clickable dense"):
                        ui.icon("description").classes("mr-2 text-grey-7")
                        ui.label(f.name)
                if not subdirs and not found:
                    ui.label("(empty)").classes("text-grey-7 text-sm p-2")

        def go(d: Path) -> None:
            here["dir"] = d
            listing.refresh()

        def choose(p: Path) -> None:
            on_pick(str(p))
            dialog.close()

        listing()
        with ui.row().classes("w-full"):
            ui.space()
            ui.button("Cancel", on_click=dialog.close).props("flat")
            if not files:
                ui.button("Choose this folder", icon="check", on_click=lambda: choose(here["dir"])).props("color=primary")
    open_once(dialog)


def open_path(path: Path) -> None:
    """Open a file or folder with the system's default application (a folder: the file browser)."""
    if sys.platform == "win32":
        os.startfile(path)  # noqa: S606 (local app, the user's own files)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])


# -- long steps: one at a time, in a thread, with progress ----------------------------

STEP: dict = {"name": "", "running": False, "phase": "", "done": 0, "total": 0, "log": [], "error": ""}


def run_step(name: str, work: Callable[[Callable, Callable], None], after: Callable[[], None] | None = None) -> None:
    """Run `work(log, progress)` in a thread; `after` runs in the app when it succeeds."""
    if STEP["running"]:
        ui.notify("Another step is running", type="warning")
        return
    STEP.update(name=name, running=True, phase="", done=0, total=0, log=[], error="")

    def log(msg: str) -> None:
        STEP["log"].append(msg)

    def progress(phase: str, done: int, total: int) -> None:
        STEP.update(phase=phase, done=done, total=total)

    async def task() -> None:
        try:
            await run.io_bound(work, log, progress)
            if after:
                after()
        except (Exception, SystemExit) as e:   # check_data_location raises SystemExit
            STEP["error"] = str(e) or type(e).__name__
            log(f"error: {STEP['error']}")
        finally:
            STEP["running"] = False
    background_tasks.create(task())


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
        state = "running" if STEP["running"] else "failed" if STEP["error"] else "done"
        title.set_text(f"{STEP['name']}: {state}" + (f" – {STEP['phase']}" if STEP["phase"] else ""))
        # unknown length (LaTeX): an indeterminate bar while running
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


# -- LaTeX ------------------------------------------------------------------------------

def build(tex: Path, key: bool) -> Callable:
    """Compile the student version (PDF + layout file) or the answer key with latexmk, in
    build/ (auxiliary files and layout file stay there), then move the PDF next to the
    source. The style is build/latex/heading_modern.tex; in an older folder, latex/ next
    to the source; without either, the package's."""
    def work(log, progress) -> None:
        folder = tex.parent
        out = folder / BUILD
        out.mkdir(exist_ok=True)
        job = tex.stem + ("_solutions" if key else "")
        if not key and printconfig.write_latex(out, printconfig.load()):
            log(f"print calibration: {printconfig.LATEX_FILE} in {BUILD}/ (font, outlines)")
        cmd = ["latexmk", "-pdf", "-interaction=nonstopmode"]
        if key:
            cmd += [f"-jobname={job}", r"-usepretex=\def\showSolutions{1}"]
        source = f"../{tex.name}"
        log(" ".join(cmd + [source]) + f"   (in {out})")
        # "": the default path, starting with build/ (the current folder); then the exam
        # folder (an older folder's latex/, figures), then the package's style
        paths = ["", str(folder), str(PACKAGE_DIR), os.environ.get("TEXINPUTS", "")]
        env = dict(os.environ, TEXINPUTS=os.pathsep.join(paths))
        try:
            proc = subprocess.Popen(cmd + [source], cwd=out, env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, errors="replace")
        except FileNotFoundError:
            raise RuntimeError("latexmk not found: install a TeX distribution (MiKTeX, TeX Live)")
        progress("compiling", 0, 0)
        for line in proc.stdout:
            line = line.rstrip()
            # the useful lines only: errors, the omr package (missing \grading, total weight), output
            if line.startswith("!") or "omr" in line or "Output written" in line or "Latexmk: Errors" in line:
                log(line)
        if proc.wait():
            raise RuntimeError(f"latexmk failed (exit {proc.returncode}): see the lines above, "
                               f"or {job}.log in {out}")
        clean = ["latexmk", "-c"] + ([f"-jobname={job}"] if key else []) + [source]
        subprocess.run(clean, cwd=out, env=env, capture_output=True)
        os.replace(out / f"{job}.pdf", folder / f"{job}.pdf")
        log(f"built {job}.pdf" + ("" if key else f" and {BUILD}/{tex.stem}.omr.csv"))
    return work
