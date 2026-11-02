"""The app: one local web app (NiceGUI) on 127.0.0.1 with three sections (plan/GUI_REDESIGN.md):
exam generation (generate.py, orange, /generate), exam correction (app.py and scanread.py, blue,
/scan, /flags, /overview, /ident, /grade, /results, /export) and printer and scanner calibration
(calibration.py, teal, /calibration); the models and display in /settings. The home screen (/)
leads to them. omr gui, or a section directly: omr generate-gui, correct-gui, calibrate-gui.
"""

import logging
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from nicegui import app, run, ui

from .. import printconfig
from ..convert import ram_gb
from ..ollama import OllamaError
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

        local_models_card()


# the steps of the card, each with its links (opened in the browser: the app itself never goes online)
SUB = "sub"   # a step's first part: shown as a sub-item of the step above


def model_steps(size: int) -> tuple:
    """The card's steps, each a list of plain text and (link text, url) parts (links opened in the browser:
    the app itself never goes online; a function instead of the url: run on a click) and {"code": text}
    parts; a step starting with SUB is a sub-item of the one above; the models' lists filtered
    to `size` billion parameters at most (the site's filter starts at 8)."""
    s = max(8, size)
    return (
        ["Install and start Ollama, the program that runs the models: ",
         ("Download Ollama", "https://ollama.com/download"), " · ", ("Setup and docs", "https://docs.ollama.com/")],
        ["Download at least one ", ("vision model", f"https://ollama.com/search?c=local&c=vision&s={s}"),
         " to read handwriting."],
        [SUB, "To download, open a terminal and type: ", {"code": "ollama pull <model name>"}],
        ["Optionally, download ", ("other models", f"https://ollama.com/search?c=local&s={s}"),
         " for specific tasks, such as commenting answers."],
        ["Choose each task's model and its parameters in the ", ("application settings", point_to_settings),
         " (the gear, top right)."],
    )

# an arrow under the header's gear for a moment, bouncing, to show where the settings are
POINT_JS = """(() => {
  const gear = document.querySelector('.omr-settings');
  if (!gear) return;
  document.querySelectorAll('.omr-pointer').forEach(e => e.remove());
  const r = gear.getBoundingClientRect(), a = document.createElement('div');
  a.className = 'omr-pointer material-icons';
  a.textContent = 'arrow_upward';
  a.style.cssText = `position: fixed; z-index: 9000; left: ${r.left + r.width / 2 - 72}px; top: ${r.bottom + 4}px;
    font-size: 144px; color: #f57c00; -webkit-text-stroke: 6px #f57c00; pointer-events: none; transition: opacity 0.5s;`;
  a.animate([{transform: 'translateY(0)'}, {transform: 'translateY(20px)'}, {transform: 'translateY(0)'}],
            {duration: 700, iterations: 4});
  document.body.appendChild(a);
  setTimeout(() => { a.style.opacity = 0; setTimeout(() => a.remove(), 500); }, 2800);
})()"""


def point_to_settings() -> None:
    ui.run_javascript(POINT_JS)


def gpu_memory_gb() -> float | None:
    """An NVIDIA graphics card's memory, in GB, from nvidia-smi (installed with its driver, run locally);
    None without one (Apple Silicon shares the computer's memory; other cards aren't detected)."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=5).stdout
        return max(float(v) for v in out.split()) / 1024
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def comfortable_size(ram: float | None, gpu: float | None) -> tuple[int, str]:
    """The model size this computer runs comfortably, in billions of parameters, and what it is based on
    with a rough speed of such a model (typical bandwidths: Apple Silicon, an NVIDIA card, a PC's processor):
    Ollama's default (4-bit) versions, about 0.6 GB per billion parameters, with room left for the system,
    the app and the model's context; an NVIDIA card's own memory when there is one, else the computer's."""
    apple = sys.platform == "darwin" and platform.machine() == "arm64"
    # a typical memory bandwidth, GB/s: what limits the speed (each token reads the whole model)
    bandwidth = 400 if gpu else 100 if apple else 40
    if gpu:
        basis, memory = f"{gpu:.0f} GB on the NVIDIA graphics card", gpu + 4   # the card's memory, all for the model
    elif ram is None:
        basis, memory = "memory size unknown, assumed 8 GB", 8.0
    else:
        basis, memory = f"{ram:.0f} GB of memory" + (", shared with the Apple Silicon GPU" if apple else ""), ram
    size = 2 if memory < 7.5 else 4 if memory < 15 else 9 if memory < 31 else 20 if memory < 63 else 30
    speed = 0.6 * bandwidth / (0.6 * size)   # about 60% of the bandwidth used, 0.6 GB per billion parameters
    return size, f"{basis}; est. {max(5, round(speed / 5) * 5)} tokens/s"


def local_models_card() -> None:
    """How to install the local models that the language model features need (Ollama, a vision model
    for transcription and identification, others for comments), with a flag: green when Ollama answers,
    yellow when it can't be reached (checked after the page shows: never delays it)."""
    with ui.card().classes("w-full").style("border-left: 6px solid #9e9e9e") as card, \
            ui.expansion(value=A.CTX.settings["models_card_open"],
                         on_value_change=lambda e: A.remember("models_card_open", e.value)).classes("w-full") \
            .props("dense header-class='px-0'") as fold:
        with fold.add_slot("header"), ui.row().classes("items-center gap-3 w-full no-wrap"):   # shown folded too
            ui.icon("memory", size="md", color="grey-8")
            ui.label("Local language models").classes("text-lg font-bold")
            ui.label("(offline AI features)").classes("text-grey-7")
            flag = ui.icon("hourglass_empty", color="grey-5", size="2.25rem").tooltip("Looking for Ollama...")
            disabled = ui.label("AI features disabled").classes("font-bold text-amber-8")   # beside the yellow flag
            disabled.set_visibility(False)
        status = ui.label().classes("text-sm font-bold")
        status.set_visibility(False)
        with ui.column().classes("gap-1 text-sm"):
            ui.label("Some features use language models that run offline, on this computer: reading the students' "
                     "names, transcribing handwritten answers, suggesting comments and importing existing exams. "
                     "Everything else works without them. To turn them on:")
            size, basis = comfortable_size(ram_gb(), gpu_memory_gb())
            for parts in model_steps(size):
                sub = parts[0] == SUB
                with ui.row().classes("items-start gap-2 no-wrap" + (" ml-8" if sub else "")):
                    ui.icon("subdirectory_arrow_right" if sub else "check", color="grey-7").classes("mt-0.5")
                    with ui.element("div"):
                        for part in parts[sub:]:
                            if isinstance(part, dict):   # something to type
                                ui.label(part["code"]).classes("inline font-mono bg-grey-2 px-1 rounded")
                            elif isinstance(part, tuple) and callable(part[1]):   # points to the gear
                                ui.label(part[0]).classes("inline text-primary underline cursor-pointer") \
                                    .on("click", part[1]).tooltip("Show where")
                            elif isinstance(part, tuple):
                                ui.link(part[0], part[1], new_tab=True).classes("inline")
                            else:
                                ui.label(part).classes("inline")
            with ui.element("div").classes("mt-2"):
                ui.label("Recommended model size: ").classes("inline font-bold")
                ui.label(f"up to about {size}B parameters on this computer ({basis}). Larger models answer "
                         "better, but more slowly, and may not load at all.").classes("inline")
            with ui.element("div"):
                ui.label("One model for all tasks is faster: ").classes("inline font-bold")
                ui.label("Ollama keeps the current model in memory, and switching to another one means loading it "
                         "first, which takes several seconds each time (longer on a small computer).").classes("inline")

    async def check() -> None:
        try:
            await run.io_bound(lambda: A.ollama().models())
        except OllamaError:
            flag.props("name=warning color=amber-8").tooltip("Ollama can't be reached")
            disabled.set_visibility(True)
            card.style("border-left: 6px solid #ffb300")
            status.set_text("Ollama isn't running or isn't installed, so these features are off.")
            status.classes("text-amber-10")
            status.set_visibility(True)
            return
        flag.props("name=check_circle color=positive").tooltip("Ollama is running")

    ui.timer(0.1, check, once=True)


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
