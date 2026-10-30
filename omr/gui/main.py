"""The app: one local web app (NiceGUI) on 127.0.0.1 with three sections (plan/GUI_REDESIGN.md):
exam generation (generate.py, orange, /generate), exam correction (app.py and scanread.py, blue,
/scan, /flags, /overview, /ident, /grade, /results, /export) and printer and scanner calibration
(calibration.py, teal, /calibration); the models and display in /settings. The home screen (/)
leads to them. omr gui, or a section directly: omr generate-gui, correct-gui, calibrate-gui.
"""

import logging
import sys
from pathlib import Path

from nicegui import app, ui

from .. import printconfig
from . import app as A
from . import calibration, editor, generate, tablet   # their pages register on import
from .common import open_once, settings_button
from .theme import BLUE, ORANGE, TEAL


def section(title: str, text: str, icon: str, color: str, button: str, target: str) -> None:
    with ui.card().classes("w-full h-full").style(f"border-top: 6px solid {color}"):
        with ui.row().classes("items-center gap-3 no-wrap"):
            ui.icon(icon, size="lg").style(f"color: {color}")
            ui.label(title).classes("text-xl font-bold")
        ui.label(text).classes("text-sm text-grey-8")
        ui.space()   # the button at the bottom, level in both cards
        ui.button(button, icon="arrow_forward", color=color, on_click=lambda: ui.navigate.to(target)) \
            .props("text-color=white")


def reset_calibration() -> None:
    """Delete the saved calibration (print.toml, with the latest benchmark), after a confirmation:
    exams then use the style's defaults."""
    def apply() -> None:
        printconfig.path().unlink(missing_ok=True)
        calibration.STATE.clear()   # nor the scan and benchmark of this session
        calibration.STATE.update(cal=None, error="")
        ui.notify("Calibration deleted")
        ui.navigate.reload()

    with ui.dialog() as dialog, ui.card().classes("w-[32rem]"):
        ui.label("Delete the calibration?").classes("text-lg font-bold")
        ui.label("The print settings and the latest benchmark are deleted: builds and exam copies PDFs then use "
                 "the style's default font and outlines, and Read the default bubble thresholds. Exams already "
                 "printed keep the settings recorded in their snapshot.").classes("text-sm")
        with ui.row().classes("w-full"):
            ui.space()
            ui.button("Cancel", on_click=dialog.close).props("flat")
            ui.button("Delete", icon="delete", on_click=lambda: (apply(), dialog.close())).props("color=negative")
    open_once(dialog)


@ui.page("/")
def home_page() -> None:
    with ui.header().classes("items-center gap-4 bg-grey-9"):
        ui.label("omr").classes("text-lg font-bold")
        ui.label("exams with offline optical reading").classes("text-sm")
        ui.space()
        settings_button()

    with ui.column().classes("w-full max-w-4xl mx-auto gap-6"):
        with ui.element("div").classes("grid grid-cols-1 md:grid-cols-2 gap-6 w-full"):
            section("Generate an exam", "A new exam or an existing working folder: the exam source, the class "
                    "list, the proof-reading and solutions PDFs, the exam copies PDF.", "edit_document",
                    ORANGE, "Generate", "/generate")
            section("Correct an exam", "Scan and read, confirm the students, review the flags, grade, export "
                    "the scores and annotated PDFs.", "fact_check", BLUE, "Correct", "/scan")

        # done rarely: smaller, but first while nothing is saved
        cfg = printconfig.load()
        with ui.card().classes("w-full").style(
                f"border-left: 6px solid {TEAL if cfg else 'orange'}"):
            with ui.row().classes("items-center gap-3 w-full"):
                ui.icon("tune", size="md").style(f"color: {TEAL}")
                ui.label("Printer and scanner calibration").classes("text-lg font-bold")
                # the details are in the Calibration section
                ui.icon("check_circle" if cfg else "error", color="positive" if cfg else "orange", size="2.25rem")
                ui.space()
                if cfg:
                    ui.button("Reset", icon="restart_alt", on_click=reset_calibration).props("flat color=negative")
                ui.button("Calibrate", icon="arrow_forward", color=TEAL,
                          on_click=lambda: ui.navigate.to("/calibration")).props("outline" if cfg else "")
            if cfg is None:
                ui.label("Not calibrated yet: do this before the first exam (once per printer and scanner).") \
                    .classes("text-sm text-orange-9 font-bold")


class _DroppedConnection(logging.Filter):
    """Windows: asyncio logs "connection forcibly closed" (WinError 10054) when the browser drops a
    connection (reload, another page, a tab closed): harmless, so not shown."""
    def filter(self, record: logging.LogRecord) -> bool:
        return not (record.exc_info and isinstance(record.exc_info[1], ConnectionResetError))


def start(page: str = "/", work: Path | None = None, port: int = 8080, model: str | None = None,
          ollama_url: str = "http://127.0.0.1:11434", show: bool = True, tablet_grading: bool = True,
          dev: bool = False) -> None:
    """Run the app; the browser opens on `page` (the home screen, or a section). `tablet_grading`
    (off with --local-only): also on the local network, for paired tablets (tablet.py), behind its
    gate, closed to unpaired devices until the pairing dialog is opened. `dev`: only from dev_gui.py
    (the project's, not installed): reloads when a file of the package changes, the tablet pairings
    kept on disk meanwhile; every other start deletes them."""
    if sys.platform == "win32":
        logging.getLogger("asyncio").addFilter(_DroppedConnection())
    A.setup(work, model, ollama_url)
    tablet.keep_pairings(dev and tablet_grading)
    if dev:
        print("Development mode: reloads on code changes, tablet pairings kept on disk; don't use it with real exams")
    if tablet_grading:
        tablet.enable(port)
        app.add_middleware(tablet.Gate)
        print(f"Tablet grading: pair a tablet with the tablet button in Grading "
              f"(this computer: {', '.join(tablet.addresses())}, port {port}; --local-only to turn it off)")
    ui.run(host="0.0.0.0" if tablet_grading else "127.0.0.1", port=port, title="omr", show=page if show else False,
           show_welcome_message=True, favicon="📝",
           reload=dev, uvicorn_reload_dirs=str(Path(__file__).resolve().parent.parent))
