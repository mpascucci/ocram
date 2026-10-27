"""The app: one local web app (NiceGUI) on 127.0.0.1 with three sections (plan/GUI_REDESIGN.md):
exam generation (generate.py, orange, /generate), exam correction (app.py and scanread.py, blue,
/scan, /overview, /ident, /flags, /grade, /results) and printer and scanner calibration
(calibration.py, teal, /calibration); the models and display in /settings. The home screen (/)
leads to them. omr gui, or a section directly: omr generate-gui, correct-gui, calibrate-gui.
"""

from pathlib import Path

from nicegui import ui

from .. import printconfig
from . import app as A
from . import calibration, generate   # their pages register on import

BLUE = "#1565c0"   # the correction header (bg-blue-8)


def section(title: str, text: str, icon: str, color: str, button: str, target: str) -> None:
    with ui.card().classes("w-full").style(f"border-top: 6px solid {color}"):
        with ui.row().classes("items-center gap-3 no-wrap"):
            ui.icon(icon, size="lg").style(f"color: {color}")
            ui.label(title).classes("text-xl font-bold")
        ui.label(text).classes("text-sm text-grey-8")
        ui.button(button, icon="arrow_forward", color=color, on_click=lambda: ui.navigate.to(target))


@ui.page("/")
def home_page() -> None:
    with ui.header().classes("items-center gap-4 bg-grey-9"):
        ui.label("omr").classes("text-lg font-bold")
        ui.label("exams with offline optical reading").classes("text-sm")
        ui.space()
        ui.button(icon="settings", on_click=lambda: ui.navigate.to("/settings")).props(
            "flat round dense color=white").tooltip("Settings: local models, display")

    with ui.column().classes("w-full max-w-4xl mx-auto gap-6"):
        with ui.element("div").classes("grid grid-cols-1 md:grid-cols-2 gap-6 w-full"):
            section("Generate an exam", "A new exam or an existing working folder: the exam source, the class "
                    "list, the proof-reading and solutions PDFs, the exam copies PDF.", "edit_document",
                    generate.ORANGE, "Generate", "/generate")
            section("Correct an exam", "Scan and read, confirm the students, review the flags, grade, export "
                    "the scores and annotated PDFs.", "fact_check", BLUE, "Correct", "/scan")

        # done rarely: smaller, but first while nothing is saved
        cfg = printconfig.load()
        with ui.card().classes("w-full").style(
                f"border-left: 6px solid {calibration.TEAL if cfg else 'orange'}"):
            with ui.row().classes("items-center gap-3 w-full"):
                ui.icon("tune", size="md").style(f"color: {calibration.TEAL}")
                ui.label("Printer and scanner calibration").classes("text-lg font-bold")
                ui.space()
                ui.button("Calibrate", icon="arrow_forward", color=calibration.TEAL,
                          on_click=lambda: ui.navigate.to("/calibration")).props("outline" if cfg else "")
            if cfg is None:
                ui.label("Not calibrated yet: do this before the first exam (once per printer and scanner).") \
                    .classes("text-sm text-orange-9 font-bold")
            calibration.saved_line(cfg)


def start(page: str = "/", work: Path | None = None, port: int = 8080, model: str | None = None,
          ollama_url: str = "http://127.0.0.1:11434", show: bool = True) -> None:
    """Run the app; the browser opens on `page` (the home screen, or a section)."""
    A.setup(work, model, ollama_url)
    ui.run(host="127.0.0.1", port=port, title="omr", reload=False, show=page if show else False,
           show_welcome_message=True, favicon="📝")
