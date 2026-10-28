"""Printer and scanner calibration, a section of the app of its own (teal, /calibration,
omr calibrate-gui; plan/5-calibration.md): download the sheet, say where its scan is, read it, review
the results and save the print settings (omr/printconfig.py) in a dialog, benchmark the
identification models (results in a dialog: the latest benchmark, saved with the print settings).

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
from .common import home_button, pick_path, settings_button
from .theme import TEAL
# the last scan read in this session: its measures and proposed settings
STATE: dict = {"cal": None, "error": ""}


@ui.page("/calibration")
def calibration_page() -> None:
    ui.colors(primary=TEAL)
    with ui.header().classes("items-center gap-4").style(f"background: {TEAL}"):
        home_button()
        ui.label("Calibration").classes("text-lg font-bold")
        ui.label("once per printer and scanner").classes("text-sm")
        ui.space()
        A.model_indicator()   # the benchmark uses the local model
        settings_button()
    card()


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
    with ui.row().classes("items-center gap-2 no-wrap"):
        if cfg is None:
            ui.icon("info", color="orange")
            ui.label("Not calibrated: exams use the style's default font and outlines, and the default bubble "
                     "thresholds.").classes("text-sm")
            return
        ui.icon("check_circle", color="positive")
        names = " / ".join(n for n in (cfg.printer, cfg.scanner) if n)
        ui.label(f"Calibrated {cfg.date.replace('T', ' ')}" + (f" ({names})" if names else "")
                 + f": {cfg.summary()}").classes("text-sm")


def benchmark_rows() -> list[dict]:
    """The latest benchmark: of this session, else the one saved with the print settings."""
    return STATE.get("benchmark") or (printconfig.load() or printconfig.PrintConfig()).benchmark


def card() -> None:
    saved = printconfig.load()
    @ui.refreshable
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

    async def benchmark(cal: calibrate.Calibration, models: list[str]) -> None:
        if not models:
            ui.notify("No identification model in the settings", type="warning")
            return
        job = A.claim_model("benchmark", ", ".join(models), total=2 * len(models))
        if job is None:
            return

        def log(msg: str) -> None:
            job["done"] = min(job["done"] + (1 if msg.endswith("...") else 0), job["total"])
        try:
            rows = await run.io_bound(calibrate.benchmark, cal, models, A.ollama("ident"), 150, log)
        except OllamaError as e:
            job["error"] = str(e)
            return
        finally:
            job["running"] = False
        STATE["benchmark"] = rows
        old = printconfig.load()
        if old is not None:   # a saved calibration keeps the latest benchmark
            printconfig.save(replace(old, benchmark=rows))
        benchmark_table.refresh()
        bench_button.set_visibility(True)
        bench_dialog.open()

    # the latest benchmark: a dialog, opened after a benchmark and from the button at the top
    with ui.dialog() as bench_dialog, ui.card().classes("w-full max-w-4xl"):
        ui.label("Benchmark of the identification models").classes("text-lg font-bold")
        ui.label("How each model read the handwriting samples of the calibration sheet: the capitals of the "
                 "identification block, and the cursive sentence.").classes("text-sm text-grey-8")
        benchmark_table()
        with ui.row().classes("w-full justify-end"):
            ui.button("Close", on_click=bench_dialog.close).props("flat")

    with ui.card().classes("w-full max-w-4xl"):
        ui.label("Printer and scanner calibration").classes("text-lg font-bold")
        ui.label("Once per printer and scanner: a test sheet shows which fonts the printer handles, how dark "
                 "outlines must be to survive scanning, and how your pen marks the bubbles. The settings are "
                 "used by Generation (Build, Make exam copies PDF) and by Correction (Read).").classes(
            "text-sm text-grey-8")
        saved_line(saved)
        ui.separator()

        ui.label("1. Download the calibration sheet, and print it at 100% (no \"fit to page\") "
                 "as you will print exams.").classes("font-medium")
        ui.button("Download calibration sheet", icon="download",
                  on_click=lambda: ui.download(calibrate.SHEET_PDF, "omr-calibration.pdf")).props("outline")

        ui.label("2. Fill it in with the pen students will use: the name and student ID in capitals, the sentence "
                 "in normal handwriting, the circles as it asks. Then scan it as you will scan exams "
                 "(300 dpi, grayscale).").classes("font-medium")

        ui.label("3. The scan file, and optionally the printer and scanner names.").classes("font-medium")
        with ui.row().classes("items-center gap-2 w-full no-wrap"):
            scan = ui.input("Scan file (PDF or image)", value=saved.scan if saved else "").classes("grow")
            ui.button("Choose", icon="folder_open", on_click=lambda: pick_path(
                scan.value, lambda p: scan.set_value(p), files=SCAN_EXT)).props("flat")
        with ui.row().classes("items-center gap-4"):
            printer = ui.input("Printer (optional)", value=saved.printer if saved else "").classes("w-72")
            scanner = ui.input("Scanner (optional)", value=saved.scanner if saved else "").classes("w-72")

        # the results of a scan: a dialog, opened after reading (and again from the page)
        with ui.dialog() as dialog, ui.card().classes("w-full max-w-5xl"):
            @ui.refreshable
            def results() -> None:
                cal = STATE["cal"]
                if cal is None:
                    return
                ui.label("Calibration results").classes("text-lg font-bold")
                ui.label(f"{cal.scan.name}: check the measures and the crops, then save.").classes(
                    "text-sm text-grey-8")
                for line in calibrate.report(cal):
                    ui.label(line).classes("text-sm " + ("text-orange-9" if line.startswith("warning") else ""))
                with ui.row().classes("gap-4 items-start"):
                    for title, kinds in (("Font samples", ("cal-font",)),
                                         ("Outlines and lines", ("cal-outline", "cal-line")),
                                         ("Circles and squares", ("cal-bubble", "cal-square"))):
                        with ui.column().classes("gap-1"):
                            ui.label(title).classes("text-xs text-grey-8")
                            ui.image(data_url(sample_crop(cal, kinds))).classes("w-96 border")

                def save() -> None:
                    old = printconfig.load()
                    cfg = replace(cal.config, printer=printer.value.strip(), scanner=scanner.value.strip(),
                                  benchmark=STATE.get("benchmark") or (old.benchmark if old else []))
                    where = printconfig.save(cfg)
                    ui.notify(f"Saved in {where}. Build the exams again to use the new settings.", type="positive")
                    ui.navigate.reload()
                with ui.row().classes("w-full justify-end gap-2"):
                    ui.button("Close", on_click=dialog.close).props("flat")
                    ui.button("Save these print settings", icon="save", on_click=save).props("color=positive")
            results()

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
            after.refresh()
            results.refresh()
            if STATE["cal"] is not None:
                dialog.open()

        read_button = ui.button("Read the scan", icon="document_scanner", on_click=read)

        @ui.refreshable
        def after() -> None:
            if STATE["error"]:
                ui.label(STATE["error"]).classes("text-negative")
            cal = STATE["cal"]
            if cal is None:
                return
            with ui.row().classes("items-center gap-2"):
                ui.label(f"4. Read: {cal.scan.name}. Proposed: {cal.config.summary()}").classes("font-medium")
                ui.button("Show the results", icon="visibility", on_click=dialog.open).props("flat")

        after()

        # 5. always shown, so the latest benchmark stays at hand; it runs once a scan is read
        ui.separator()
        models = [m for m in (A.CTX.settings["ident_model"], A.CTX.settings["ident_model2"]) if m]
        with ui.row().classes("items-center gap-1"):
            ui.label("5. Benchmark (optional): the identification models of the settings read the two "
                     "handwriting samples: " + ", ".join(models) + ".").classes("font-medium")
            ui.link("(Settings)", "/settings")
        with ui.row().classes("items-center gap-2"):
            # the tooltip on a wrapper: a disabled button gets no mouse events
            with ui.element("div"):
                run_button = ui.button("Benchmark identification models", icon="speed",
                                       on_click=lambda: benchmark(STATE["cal"], models))
                run_tip = ui.tooltip("Read the scan first (step 3)")
            bench_button = ui.button("Benchmark results", icon="table_view", on_click=bench_dialog.open).props(
                "flat")
            bench_button.set_visibility(bool(benchmark_rows()))

        def tick() -> None:   # a scan read, the model free (as A.model_buttons)
            ready = STATE["cal"] is not None
            run_button.set_enabled(ready and not A.model_busy())
            run_tip.set_visibility(not ready)
        tick()
        ui.timer(0.5, tick)

    ui.label(f"Saved in {printconfig.path()}").classes("text-xs text-grey-7")
