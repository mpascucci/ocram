"""Settings page (/settings), shared by the sections: the local models, their timeouts and answer lengths,
the display and the grading scale."""

import re
from pathlib import Path

from nicegui import ui

from .. import grades
from ..ollama import OllamaError, vision_models
from . import settings, theme
from .common import home_button, pick_path
from .app import CTX, model_indicator
from .grading_scale import grading_editor
from .page_helpers import settings_select
from . import app as A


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


@ui.page("/settings")
def settings_page() -> None:
    """The local models: one group per use, each with its model, timeout and longest
    answer; remembered in the user config file and used everywhere in the app (the
    printer and scanner calibration is a section of its own: calibration.py)."""
    settings_header()
    theme.apply("settings")
    try:
        installed = sorted(A.ollama().models())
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
            can_see = vision_models(A.ollama(), installed)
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
