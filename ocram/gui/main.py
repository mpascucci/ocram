"""The app: one local web app (NiceGUI) on 127.0.0.1 with four sections (plan/GUI_REDESIGN.md):
exam generation (generate.py, orange, /generate), exam correction (app.py, the *_page.py modules and scanread.py, blue,
/scan, /flags, /overview, /ident, /grade, /results, /export), aggregation of graded exams (aggregate_page.py,
green, /aggregate), and printer and scanner calibration in
a card of the home screen (calibration.py, teal); the models and display in /settings. The home
screen (/) leads to them. ocram gui, or a section directly: ocram generate-gui, correct-gui.
"""

import asyncio
import logging
import sys
import threading
from pathlib import Path

from nicegui import app, run, ui

from .. import printconfig
from ..convert import ram_gb
from .. import ollamasetup
from . import app as A
from .. import splash
from . import appwindow, theme
from . import aggregate_page, calibration, editor, generate, page_helpers, tablet   # their pages register on import (calibration: the home card)
from .common import open_once, settings_button
from .modelsetup import comfortable_size, gpu_memory_gb, setup_dialog
from .theme import BLUE, GREEN, ORANGE, TEAL


def section(title: str, text: str, icon: str, color: str, button: str, target: str) -> None:
    with ui.card().classes("w-full h-full").style(f"border-top: 6px solid {color}"):
        with ui.row().classes("items-center gap-3 no-wrap"):
            ui.icon(icon, size="lg").style(f"color: {color}")
            ui.label(title).classes("text-xl font-bold")
        ui.label(text).classes("text-sm text-grey-8")
        ui.space()   # the button at the bottom, level in both cards
        ui.button(button, icon="arrow_forward", color=color, on_click=lambda: ui.navigate.to(target)) \
            .props("text-color=white")


def step_arrow() -> None:
    """The arrow between two section cards of the home screen: one step of an exam's life to the next."""
    ui.icon("arrow_forward", size="md", color="grey-6").classes("self-center")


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
    theme.min_window()
    theme.nowrap_css()
    with ui.header().classes("items-center gap-4 bg-grey-9 omr-nowrap"):   # nothing in it wraps
        with ui.row().classes("items-baseline gap-3 no-wrap"):   # one title, not spread by the header's gap-4
            ui.label("OCRam").classes("text-xl font-bold")
            ui.label("OCR exam editor, grading assistant and aggregator. All offline.").classes("text-sm opacity-80")
        ui.space()
        A.model_indicator()   # the calibration's benchmark uses the local model
        settings_button()

    # the cards centred vertically in the window (below the header: 66 px, and the content's 16 px of padding
    # above and below; 7rem leaves some room, with 6rem the page was 2 px taller than the window: a scrollbar)
    with ui.column().classes("w-full max-w-[67rem] mx-auto gap-6 justify-center").style("min-height: calc(100vh - 7rem)"):
        # not responsive: always three across (the page has a minimum width, min_window; breakpoints follow the
        # window, not that width, so they stacked the cards in a page that scrolled sideways)
        # the life of an exam, left to right: the three cards joined by an arrow
        with ui.element("div").classes("grid grid-cols-[1fr_auto_1fr_auto_1fr] gap-3 w-full items-stretch"):
            section("Create an exam", "Create a new exam or edit an existing one.", "edit_document",
                    ORANGE, "Create", "/generate")
            step_arrow()
            section("Grade an exam", "Scan, read and grade an exam.", "fact_check", BLUE, "Grade", "/scan")
            step_arrow()
            section("Aggregate results", "Join the scores of several graded exams in one table.", "table_chart", GREEN,
                    "Aggregate", "/aggregate")

        # done rarely: smaller, but first while nothing is saved
        cfg = printconfig.load()
        stop = "(e) => e.stopPropagation()"   # a button in the title doesn't fold the card
        with ui.card().classes("w-full").style(f"border-left: 6px solid {TEAL if cfg else 'orange'}"), \
                ui.expansion(value=A.CTX.settings["calibration_card_open"],
                             on_value_change=lambda e: page_helpers.remember("calibration_card_open", e.value)) \
                .classes("w-full").props("dense header-class='px-0'") as fold:
            with fold.add_slot("header"), ui.row().classes("items-center gap-3 w-full no-wrap"):   # shown folded too
                ui.icon("tune", size="md").style(f"color: {TEAL}")
                ui.label("Printer and scanner calibration").classes("text-lg font-bold")
                ui.icon("check_circle" if cfg else "error", color="positive" if cfg else "orange", size="2.25rem")
                ui.space()
                if cfg:
                    ui.button("Reset", icon="restart_alt", on_click=reset_calibration).props("flat color=negative") \
                        .on("click", js_handler=stop)
                ui.button("Calibrate", icon="auto_fix_high", color=TEAL, on_click=calibration.wizard) \
                    .props("outline" if cfg else "text-color=white").on("click", js_handler=stop) \
                    .tooltip("The calibration wizard: print, fill in and scan the sheet, read it")
            calibration.card_body()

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
         ("Download Ollama", "https://ollama.com/download"), " · ", ("Quickstart", "https://docs.ollama.com/quickstart")],
        ["Download at least one ", ("vision model", f"https://ollama.com/search?c=local&c=vision&s={s}"),
         " to read handwriting."],
        [SUB, "To download, open a terminal and type: ", {"code": "ollama pull <model name>"}],
        [("Refresh this page", lambda: ui.navigate.reload()), ": the flag above turns green."],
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


def local_models_card() -> None:
    """How to install the local models that the language model features need (Ollama, a vision model
    for transcription and identification, others for comments), with a flag: green when Ollama answers,
    yellow when it can't be reached (checked after the page shows: never delays it)."""
    with ui.card().classes("w-full").style("border-left: 6px solid #9e9e9e") as card, \
            ui.expansion(value=A.CTX.settings["models_card_open"],
                         on_value_change=lambda e: page_helpers.remember("models_card_open", e.value)).classes("w-full") \
            .props("dense header-class='px-0'") as fold:
        with fold.add_slot("header"), ui.row().classes("items-center gap-3 w-full no-wrap"):   # shown folded too
            ui.icon("memory", size="md", color="grey-8")
            ui.label("Offline AI features").classes("text-lg font-bold")
            flag = ui.icon("hourglass_empty", color="grey-5", size="2.25rem").tooltip("Looking for Ollama...")
            # beside the yellow flag: why the features are off, and what to press
            disabled = ui.label().classes("font-bold text-amber-8")
            ui.space()
            start_button = ui.button("Start Ollama", icon="play_arrow", on_click=lambda: start_ollama()) \
                .on("click", js_handler="(e) => e.stopPropagation()").mark("start-ollama")
            setup_button = ui.button("Set up", icon="auto_fix_high", on_click=lambda: setup_dialog(ui.navigate.reload)) \
                .props("outline").on("click", js_handler="(e) => e.stopPropagation()").mark("model-setup") \
                .tooltip("The setup wizard: start Ollama, download a model")
            for element in (disabled, start_button, setup_button):
                element.set_visibility(False)
        with ui.column().classes("gap-1 text-sm"):
            ui.label("Some features use language models that run offline, on this computer: reading the students' "
                     "names, transcribing handwritten answers, suggesting comments and importing existing exams. "
                     "Everything else works without them.")
            with ui.element("div"):
                ui.label("To turn them on, ").classes("inline")
                with ui.element("span").classes("text-primary cursor-pointer") \
                        .on("click", lambda: setup_dialog(ui.navigate.reload)):
                    ui.icon("auto_fix_high", size="xs").classes("align-middle")
                    ui.label("run the setup wizard").classes("inline underline")
                ui.label(" or follow these steps:").classes("inline")
            size, basis = comfortable_size(ram_gb(), gpu_memory_gb())
            number = 0
            for parts in model_steps(size):
                sub = parts[0] == SUB
                with ui.row().classes("items-start gap-2 no-wrap" + (" ml-8" if sub else "")):
                    if sub:
                        ui.icon("subdirectory_arrow_right", color="grey-7").classes("mt-0.5")
                    else:   # a numbered list
                        number += 1
                        ui.label(f"{number}.").classes("font-bold text-grey-8 w-4 text-right")
                    with ui.element("div"):
                        for part in parts[sub:]:
                            if isinstance(part, dict):   # something to type
                                ui.label(part["code"]).classes("inline font-mono bg-grey-2 px-1 rounded")
                            elif isinstance(part, tuple) and callable(part[1]):   # an action: the arrow, a reload
                                ui.label(part[0]).classes("inline text-primary underline cursor-pointer") \
                                    .on("click", part[1])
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

    def off(why: str, start: bool = False) -> None:
        """The yellow flag: the AI features can't run, why, and the button that fixes it."""
        flag.props("name=warning color=amber-8").tooltip(why)
        disabled.set_text(f"Disabled: {why}")
        for element, shown in ((disabled, True), (start_button, start), (setup_button, not start)):
            element.set_visibility(shown)
        card.style("border-left: 6px solid #ffb300")

    async def check() -> None:
        client = A.ollama()
        state = await run.io_bound(ollamasetup.state, client)
        if state == "missing":
            off("Ollama not installed")
            return
        if state == "installed":   # Linux: no start from OCRAM, the wizard says how
            off("Ollama is not running", start=ollamasetup.can_start())
            return
        models = await run.io_bound(client.models)
        if models is None:   # run.io_bound gives None while the app shuts down
            return
        chosen = {A.CTX.settings[k] for k in ("ident_model", "transcribe_model")} & models
        if not chosen:   # the models set for reading aren't in Ollama
            off("No offline model selected")
            return
        for element in (disabled, start_button, setup_button):
            element.set_visibility(False)
        card.style("border-left: 6px solid #9e9e9e")
        flag.props("name=check_circle color=positive").tooltip(
            f"Ollama is running, {len(models)} model{'s' * (len(models) > 1)}")

    async def start_ollama() -> None:
        start_button.disable()
        n = ui.notification("Starting Ollama...", spinner=True, timeout=None)
        try:
            await run.io_bound(ollamasetup.start)
            for _ in range(40):   # up to 20 s for its server to answer
                if await run.io_bound(ollamasetup.state, A.ollama()) == "running":
                    break
                await asyncio.sleep(0.5)
        except OSError as e:
            ui.notify(f"Ollama couldn't be started ({e}): start it by hand", type="warning", multi_line=True)
        finally:
            n.dismiss()
            start_button.enable()
        await check()

    ui.timer(0.1, check, once=True)


def start_ollama_quietly() -> None:
    """At OCRAM's start: Ollama's app, without its window, if it is installed and not running (Mac and
    Windows; on Linux a service). A failure is only printed: the home card says Ollama isn't running."""
    try:
        if ollamasetup.can_start() and ollamasetup.state(A.ollama()) == "installed":
            ollamasetup.start()
            print("Ollama started")
    except OSError as e:
        print(f"Ollama couldn't be started: {e}")


class _DroppedConnection(logging.Filter):
    """Windows: asyncio logs "connection forcibly closed" (WinError 10054) when the browser drops a
    connection (reload, another page, a tab closed): harmless, so not shown."""
    def filter(self, record: logging.LogRecord) -> bool:
        return not (record.exc_info and isinstance(record.exc_info[1], ConnectionResetError))


def listens_on_network(settings: dict, local_only: bool = False) -> bool:
    """Whether the app listens on the local network, for paired tablets: the Tablet tab's switch in Settings
    (off by default), read here at the start, unless the command line says --local-only."""
    return bool(settings["tablet_grading"]) and not local_only


def start(page: str = "/", work: Path | None = None, port: int = 8080, model: str | None = None,
          ollama_url: str = "http://127.0.0.1:11434", show: bool = True, local_only: bool = False,
          dev: bool = False, app_window: bool = False) -> None:
    """Run the app; the browser opens on `page` (the home screen, or a section). Only this computer's browser
    can connect, unless the Tablet tab's switch in Settings is on (and not `local_only`, --local-only): then
    the app is also on the local network, for paired tablets (tablet.py), behind its gate, closed to
    unpaired devices until the pairing dialog is opened. `dev`: only from dev/dev_gui.py
    (the project's, not installed): reloads when a file of the package changes, the tablet pairings
    kept on disk meanwhile; every other start deletes them. `app_window` (--app-window, the shortcuts):
    the app in a window of its own instead of a tab (appwindow.py); closing it stops the app."""
    if sys.platform == "win32":
        logging.getLogger("asyncio").addFilter(_DroppedConnection())
    A.setup(work, model, ollama_url)
    threading.Thread(target=start_ollama_quietly, daemon=True).start()   # never delays the app
    tablet_grading = listens_on_network(A.CTX.settings, local_only)
    tablet.STATE.local_only = local_only
    tablet.keep_pairings(dev and tablet_grading)
    if dev:
        print("Development mode: reloads on code changes, tablet pairings kept on disk; don't use it with real exams")
    if tablet_grading:
        tablet.enable(port)
        app.add_middleware(tablet.Gate)
        print(f"Tablet grading: pair a tablet with the tablet button in Grading "
              f"(this computer: {', '.join(tablet.addresses())}, port {port}; Settings, Tablet to turn it off)")
    if app_window and show:
        show = False   # the window instead of a tab
        url = f"http://127.0.0.1:{port}{page}"
        app.on_startup(lambda: threading.Thread(target=appwindow.run_window, args=(url, port, app.shutdown),
                                                daemon=True).start())
        app.on_connect(appwindow.note_connected)
        app.on_connect(lambda client: splash.mark_ready(port))   # the window has loaded: the splash closes
        app.on_startup(lambda: appwindow.stop_when_idle(app.shutdown))   # the Mac: the browser outlives its window
        app.on_shutdown(appwindow.close_window)                           # and stays in the Dock: quit it
    ui.run(host="0.0.0.0" if tablet_grading else "127.0.0.1", port=port, title="OCRam", show=page if show else False,
           show_welcome_message=True, favicon=Path(__file__).resolve().parent.parent / "icons" / "favicon.png",
           reload=dev, uvicorn_reload_dirs=str(Path(__file__).resolve().parent.parent))
