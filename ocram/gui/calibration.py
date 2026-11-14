"""Printer and scanner calibration, in the home screen's card (main.py; teal, plan/5-calibration.md):
the saved calibration, and a wizard (a dialog, step by
step): name the setup, print, fill in and scan the sheet, read the scan, review the results and save
the print settings (ocram/printconfig.py), benchmark the identification models (the latest benchmark,
saved with the print settings, also in a dialog from the card).

The app neither prints nor scans: the user does both as for an exam.
"""

import base64
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
from nicegui import run, ui

from .. import calibrate, printconfig
from ..align import crop_mm
from ..ollama import OllamaError
from ..scanio import SCAN_EXT
from . import app as A
from .common import open_once, pick_path
from .theme import TEAL
# the last scan read in this session: its measures and proposed settings
STATE: dict = {"cal": None, "error": ""}


def data_url(img: np.ndarray) -> str:
    ok, png = cv2.imencode(".png", img)
    return "data:image/png;base64," + base64.b64encode(png.tobytes()).decode()


def sample_crop(cal: calibrate.Calibration, kinds: tuple[str, ...], pad: float = 3) -> np.ndarray:
    """The part of the sheet holding the boxes of these kinds."""
    boxes = [b for b in calibrate.sheet_layout().boxes_on(1) if b.kind in kinds]
    x0, y0 = min(b.x for b in boxes), min(b.y for b in boxes)
    x1, y1 = max(b.x + b.w for b in boxes), max(b.y + b.h for b in boxes)
    return crop_mm(cal.pages[1], x0, y0, x1 - x0, y1 - y0, pad=pad)


def saved_line(cfg: printconfig.PrintConfig | None) -> None:
    """The saved calibration (the card's title shows its state with an icon)."""
    if cfg is None:
        ui.label("Not calibrated yet: exams use the style's default font and outlines, and the default bubble "
                 "thresholds.").classes("text-sm text-orange-9 font-bold")
        return
    with ui.column().classes("gap-0"):
        with ui.row().classes("gap-4"):
            ui.label(f"Calibrated on {cfg.date.replace('T', ' ')}")
            ui.label(f'Printer: "{cfg.printer}"')
            ui.label(f'Scanner: "{cfg.scanner}"')
        ui.label(f"CONFIG: {cfg.summary()}").classes("text-sm")


def benchmark_rows() -> list[dict]:
    """The latest benchmark: of this session, else the one saved with the print settings."""
    return STATE.get("benchmark") or (printconfig.load() or printconfig.PrintConfig()).benchmark


def benchmark_table() -> None:
    rows = benchmark_rows()
    if not rows:
        return
    columns = [{"name": "model", "label": "Model", "field": "model", "align": "left"},
               {"name": "task", "label": "Sample", "field": "task", "align": "left"},
               {"name": "error", "label": "Character errors", "field": "error_pct"},
               {"name": "seconds", "label": "Seconds", "field": "seconds"},
               {"name": "text", "label": "What it read", "field": "text", "align": "left"}]
    ui.table(columns=columns, rows=[r | {"error_pct": f"{r['error']:.0%}"} for r in rows]).props(
        "dense flat wrap-cells").classes("w-full")


def ident_models() -> list[str]:
    """The identification models of the settings, without empty or repeated ones."""
    return list(dict.fromkeys(m for m in (A.CTX.settings["ident_model"], A.CTX.settings["ident_model2"]) if m))


def results(cal: calibrate.Calibration) -> None:
    """The measures of a scan read, its warnings and the crops of the samples."""
    ui.label(f"{cal.scan.name}: check the measures and the crops, then save.").classes("text-sm text-grey-8")
    with ui.column().classes("gap-0 leading-tight"):   # the report: compact lines
        for line in calibrate.report(cal):
            ui.label(line).classes("text-sm " + ("text-orange-9" if line.startswith("warning") else ""))
    with ui.row().classes("gap-3 items-start"):
        for title, kinds in (("Font samples", ("cal-font",)),
                             ("Outlines and lines", ("cal-outline", "cal-line")),
                             ("Circles and squares", ("cal-bubble", "cal-square"))):
            with ui.column().classes("gap-1"):
                ui.label(title).classes("text-xs text-grey-8")
                ui.image(data_url(sample_crop(cal, kinds))).classes("w-96 border")


def wizard() -> None:
    """The calibration procedure, step by step, in a dialog; the page drawn again when it closes,
    if something was saved."""
    saved = printconfig.load()
    st = {"changed": False}

    def nav(back: bool = True, next_mark: str = "", next_label: str = "Next", on_next=None):
        """A step's Back and Next buttons; returns Next."""
        with ui.row().classes("gap-2 mt-2"):
            if back:
                ui.button("Back", on_click=stepper.previous).props("flat")
            if next_mark:
                return ui.button(next_label, on_click=on_next or stepper.next).mark(next_mark)

    with ui.dialog() as dialog, ui.card().classes("w-full max-w-5xl"):
        with ui.row().classes("w-full items-center"):
            ui.label("Calibration wizard").classes("text-lg font-bold")
            ui.space()
            ui.button(icon="close", on_click=dialog.close).props("flat round dense")
        with ui.stepper().props("vertical flat animated").classes("w-full") as stepper:

            with ui.step("Name your setup", icon="badge"):
                ui.label("Optional: the names of the printer and scanner, to recognize this calibration later.") \
                    .classes("text-sm")
                with ui.row().classes("items-center gap-4"):
                    printer = ui.input("Printer", value=saved.printer if saved else "").classes("w-72")
                    scanner = ui.input("Scanner", value=saved.scanner if saved else "").classes("w-72")
                nav(back=False, next_mark="next-name")

            with ui.step("Print the sheet", icon="print"):
                ui.label("Download the calibration sheet, and print it at 100% (no \"fit to page\") "
                         "as you will print exams.").classes("text-sm")
                ui.button("Download calibration sheet", icon="download",
                          on_click=lambda: ui.download(calibrate.SHEET_PDF, "ocram-calibration.pdf")).props("outline")
                nav(next_mark="next-print")

            with ui.step("Fill it in", icon="edit"):
                ui.label("Fill it in with a black or blue pen (follow the printed instructions).").classes("text-sm")
                nav(next_mark="next-fill")

            with ui.step("Scan it", icon="scanner"):
                ui.label("Scan it at 300 dpi, grayscale.").classes("text-sm")
                nav(next_mark="next-scan")

            with ui.step("Read the scan", icon="document_scanner"):
                with ui.row().classes("items-center gap-2 w-full no-wrap"):
                    scan = ui.input("Scan file (PDF or image)", value=saved.scan if saved else "").classes("grow")
                    ui.button("Choose", icon="folder_open", on_click=lambda: pick_path(
                        scan.value, lambda p: scan.set_value(p), files=SCAN_EXT)).props("flat")
                error = ui.label().classes("text-negative")
                error.set_visibility(False)

                async def read() -> None:
                    path = Path(scan.value.strip()).expanduser()
                    if not path.is_file():
                        ui.notify(f"Not a file: {path}", type="negative")
                        return
                    read_button.disable()
                    try:
                        STATE["cal"] = await run.io_bound(calibrate.read_calibration, path)
                        STATE["error"] = ""
                    except (OSError, ValueError) as e:
                        STATE["cal"], STATE["error"] = None, str(e)
                    finally:
                        read_button.enable()
                    error.set_text(STATE["error"])
                    error.set_visibility(bool(STATE["error"]))
                    if STATE["cal"] is not None:
                        result_view.refresh()
                        result_dialog.open()
                    after_read()

                # the results of the scan: a dialog over the wizard, opened after reading (and again from the step)
                with ui.dialog() as result_dialog, ui.card().classes("w-full max-w-5xl gap-2"):
                    @ui.refreshable
                    def result_view() -> None:
                        cal = STATE["cal"]
                        if cal is None:
                            return
                        ui.label("Calibration results").classes("text-lg font-bold")
                        results(cal)

                        def save() -> None:
                            old = printconfig.load()
                            cfg = replace(cal.config, printer=printer.value.strip(), scanner=scanner.value.strip(),
                                          benchmark=STATE.get("benchmark") or (old.benchmark if old else []))
                            where = printconfig.save(cfg)
                            st["changed"] = True
                            ui.notify(f"Saved in {where}. Build the exams again to use the new settings.",
                                      type="positive")
                            result_dialog.close()
                            stepper.next()
                        with ui.row().classes("w-full justify-end gap-2"):
                            ui.button("Close", on_click=result_dialog.close).props("flat")
                            ui.button("Save these print settings", icon="save", on_click=save) \
                                .props("color=positive")
                    result_view()

                with ui.row().classes("gap-2 mt-2"):
                    ui.button("Back", on_click=stepper.previous).props("flat")
                    read_button = ui.button("Read the scan", icon="document_scanner", on_click=read)
                    show_button = ui.button("Show the results", icon="visibility", on_click=result_dialog.open) \
                        .props("flat")

                def after_read() -> None:   # a scan read: its results at hand
                    show_button.set_visibility(STATE["cal"] is not None)
                after_read()

            with ui.step("Benchmark (optional)", icon="speed"):
                models = ident_models()
                ui.label("How the identification models of the settings read the handwriting samples: the "
                         "capitals of the identification block, and the cursive sentence.").classes("text-sm")
                with ui.row().classes("items-center gap-1 text-sm"):
                    if len(models) == 2:
                        ui.label(f"Fast model: {models[0]}, precise model: {models[1]}")
                        ui.link("[Settings]", "/settings")
                    elif models:
                        ui.label(f"Only one model selected: {models[0]}")
                        ui.link("[Set a fallback model]", "/settings")
                    else:
                        ui.label("No identification model selected")
                        ui.link("[Settings]", "/settings")
                table = ui.refreshable(benchmark_table)

                async def benchmark() -> None:
                    if not models:
                        ui.notify("No identification model in the settings", type="warning")
                        return
                    job = A.claim_model("benchmark", ", ".join(models), total=2 * len(models))
                    if job is None:
                        return

                    def log(msg: str) -> None:
                        job["done"] = min(job["done"] + (1 if msg.endswith("...") else 0), job["total"])
                    try:
                        rows = await run.io_bound(calibrate.benchmark, STATE["cal"], models, A.ollama("ident"),
                                                  150, log)
                    except OllamaError as e:
                        job["error"] = str(e)
                        return
                    finally:
                        job["running"] = False
                    STATE["benchmark"] = rows
                    old = printconfig.load()
                    if old is not None:   # a saved calibration keeps the latest benchmark
                        printconfig.save(replace(old, benchmark=rows))
                    st["changed"] = True
                    table.refresh()

                with ui.row().classes("gap-2 mt-2"):
                    ui.button("Back", on_click=stepper.previous).props("flat")
                    run_button = ui.button("Benchmark models", icon="speed", on_click=benchmark)
                    ui.button("Finish", on_click=dialog.close).mark("finish")
                table()

                def tick() -> None:   # the model free (as A.model_buttons)
                    run_button.set_enabled(STATE["cal"] is not None and bool(models) and not A.model_busy())
                tick()
                ui.timer(0.5, tick)

    # closed after a save or a benchmark: the page drawn again (on the close itself: open_once then deletes
    # the dialog, so its "hide" event would come too late)
    dialog.on_value_change(lambda e: ui.navigate.reload() if not e.value and st["changed"] else None)
    open_once(dialog)


def card_body() -> None:
    """The home card's content, below its title (with the Calibrate button: `wizard`): the saved calibration
    and the latest benchmark."""
    saved = printconfig.load()

    # the latest benchmark: a dialog, opened from the card
    with ui.dialog() as bench_dialog, ui.card().classes("w-full max-w-4xl"):
        ui.label("Benchmark of the identification models").classes("text-lg font-bold")
        ui.label("How each model read the handwriting samples of the calibration sheet: the capitals of the "
                 "identification block, and the cursive sentence.").classes("text-sm text-grey-8")
        benchmark_table()
        with ui.row().classes("w-full justify-end"):
            ui.button("Close", on_click=bench_dialog.close).props("flat")

    ui.label("Before running exams, a printer-scanner calibration is highly recommended. "
             "This will help choose fonts, outlines thickness and check handwriting reading.") \
        .classes("text-sm text-grey-8")
    saved_line(saved)
    if benchmark_rows():
        ui.button("Last Handwriting benchmark", icon="table_view", color=TEAL, on_click=bench_dialog.open) \
            .props("flat")
    ui.label(f"Saved in {printconfig.path()}").classes("text-xs text-grey-7")
