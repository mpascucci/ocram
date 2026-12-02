"""Settings page (/settings), shared by the sections: the local models, their timeouts and answer lengths,
the display and the grading scale."""

from contextlib import contextmanager
from pathlib import Path

from nicegui import run, ui

from .. import grades
from ..ollama import OllamaError, vision_models
from . import settings, tablet, theme
from .common import home_button, pick_path
from .app import CTX, model_indicator
from .grading_scale import grading_editor
from .page_helpers import settings_select
from . import app as A

ICON = Path(__file__).resolve().parent.parent / "icons" / "ocram.png"   # ocram/make_icon.py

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


def shortcuts_entry(entry) -> None:
    """Settings, Install and update: make or delete the desktop and menu shortcuts (`ocram shortcuts`); the line
    under the buttons says where they are."""
    from .. import shortcuts

    @ui.refreshable
    def where() -> None:
        found = shortcuts.existing()
        with ui.column().classes("gap-0").mark("shortcuts-where"):   # one line per shortcut
            ui.label("Made:" if found else "No shortcut made yet.").classes("text-sm text-grey-7")
            for p in found:
                ui.label(str(p)).classes("text-sm text-grey-7 pl-4 break-all")

    def make() -> None:
        try:
            made = shortcuts.create()
        except OSError as e:
            ui.notify(str(e), type="negative", multi_line=True)
            return
        ui.notify(f"{len(made)} shortcut{'s' * (len(made) != 1)} made", type="positive")
        where.refresh()

    def delete() -> None:
        gone = shortcuts.remove()
        ui.notify(f"{len(gone)} shortcut{'s' * (len(gone) != 1)} deleted" if gone else "No shortcut to delete")
        where.refresh()

    entry("Desktop and menu shortcuts", "OCRam on the desktop and in the Start menu (Mac: Applications), opening "
          "in a window of its own; closing the window stops it.",
          "The same as the command `ocram shortcuts`. They start this installation of OCRam, with the default "
          "settings of the command `ocram gui --app-window`. Making them again replaces them.")
    with ui.row().classes("items-center gap-2"):
        ui.button("Make shortcuts", icon="add_to_home_screen", on_click=make).props("outline").mark("shortcuts-make")
        ui.button("Delete them", icon="delete", on_click=delete).props("flat color=negative").mark("shortcuts-delete")
    where()


def updates_entry(entry) -> None:
    """Settings, Install and update: the installed version and the button that looks for a newer release (ocram/
    updates.py: the one time the app contacts the internet, only on this click). The result goes under the button;
    a newer version comes with a link to its page and the installer's command to copy: nothing is installed."""
    from .. import updates

    current = updates.installed_version()
    command = updates.installer_command()

    def show(found: updates.UpdateCheck | None = None, error: str = "") -> None:
        result.clear()
        with result:
            if error:
                theme.status("warning", error)
            elif found.newer:
                theme.status("info", f"{found.latest} is available (you have {found.current}).")
                ui.link("What's new", found.url, new_tab=True).classes("text-sm")
                ui.label("To update, run this in a terminal:").classes("text-sm text-grey-8 mt-1")
                with ui.row().classes("items-center gap-2 no-wrap"):
                    ui.label(command).classes("font-mono text-xs bg-grey-2 px-2 py-1 rounded break-all") \
                        .mark("updates-command")
                    ui.button(icon="content_copy", on_click=lambda: (ui.clipboard.write(command),
                                                                     ui.notify("Command copied", timeout=1500))) \
                        .props("flat round dense").tooltip("Copy the command")
            elif found.latest is None:
                theme.status("info", "No release has been published yet.")
            else:
                theme.status("ok", "You have the latest version.")

    async def check() -> None:
        button.props("loading disable")
        try:
            found = await run.io_bound(updates.check)
        except updates.UpdateError as e:
            show(error=str(e))
        else:
            show(found)
        finally:
            button.props(remove="loading disable")

    entry("Check for updates", f"You have OCRam {current}. Looks for a newer release on GitHub; this is the only "
          "time OCRam contacts the internet, and only when you click.",
          "A single request to github.com, with no identifier and nothing from your exams or students. "
          "Nothing is downloaded or installed: a newer version is shown with the command that installs it.")
    button = ui.button("Check for updates", icon="sync", on_click=check).props("outline").mark("updates-check")
    result = ui.column().classes("gap-1 min-w-0").mark("updates-result")   # under the button (`show`, `check` use both)


REOPEN = {"tab": ""}   # the tab the page was on when it reloaded itself (one local user): shown once, then forgotten


@ui.page("/settings")
def settings_page() -> None:
    """The local models: one group per use, each with its model, timeout and longest
    answer; remembered in the user config file and used everywhere in the app (the
    printer and scanner calibration is a section of its own: calibration.py)."""
    settings_header()
    theme.apply("settings")
    # dark theme: the outline and flat buttons in the primary colour (a grey) have white labels and borders: the
    # grey alone looks disabled on the dark card (the red Delete keeps its colour). In the theme layer, which
    # wins among Quasar's important rules (theme.py, DARK_CSS)
    ui.add_css("@layer theme { body.body--dark .q-btn--outline.text-primary, "
               "body.body--dark .q-btn--flat.text-primary { color: #ffffff !important; } }")
    try:
        installed = sorted(A.ollama().models())
        problem = ""
    except OllamaError as e:
        installed, problem = [], str(e)

    def save(key: str, value) -> None:
        if value is None or (value == "" and key not in ("ident_model", "ident_model2")) or CTX.settings[key] == value:
            return
        CTX.settings[key] = value
        settings.save(CTX.settings)

    def model(key: str, label: str, none: bool = False, vision: bool = False) -> ui.select:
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
        return ui.select(options, value=current, label=label, on_change=lambda e: save(key, e.value)).classes("w-80")

    def number(key: str, label: str, suffix: str, low: int, high: int, width: str = "w-48"):
        return ui.number(label, value=CTX.settings[key], min=low, max=high, step=1, format="%d", suffix=suffix,
                         on_change=lambda e: e.value and save(key, max(low, min(high, int(e.value))))).classes(width)

    def use_root(value: str) -> None:
        value = (value or "").strip()
        if value and not Path(value).expanduser().is_dir():
            ui.notify(f"Not a folder: {value}", type="negative")
            return
        CTX.settings["exams_root"] = value
        settings.save(CTX.settings)
        ui.notify(f"Exams root folder: {value or Path.home()}")

    tabs_spec = (("Exams root folder", "folder"), ("GUI settings", "tune"), ("Tablet", "tablet_mac"),
                 ("Install and update", "system_update"),
                 ("Offline AI features", "auto_awesome"),
                 ("Identification matches", "badge"), ("Grading scales", "workspace_premium"))

    @contextmanager
    def panel(tab: ui.tab, hint: str | None = None):
        """The content of a tab: a card, with the setting's hint as a line under the tab bar."""
        with ui.tab_panel(tab).classes("p-0"), ui.card().classes("w-full"):
            if hint:
                ui.label(hint).classes("text-sm text-grey-7")
            yield

    def entry(title: str, text: str, hint: str = "") -> None:
        """A setting inside a tab: its bold title (and an (i) with `hint`), a short line."""
        with ui.row().classes("items-center gap-1 no-wrap mt-2"):
            ui.label(title).classes("font-bold")
            if hint:
                with ui.icon("info_outline", size="xs", color="grey-6").classes("cursor-help"):
                    ui.tooltip(hint).classes("text-sm max-w-md")
        ui.label(text).classes("text-sm text-grey-8")

    # one tab per group of settings, in a column that stays readable on a wide window
    with ui.column().classes("w-full mx-auto gap-2").style("max-width: 67.2rem"):   # 56rem (max-w-4xl) + 20%
        with ui.tabs().props("dense no-caps align=left").classes("w-full") as bar:
            tab = {title: ui.tab(title, icon=icon) for title, icon in tabs_spec}
        with ui.tab_panels(bar, value=tab.get(REOPEN.pop("tab", ""), tab["Exams root folder"])).classes("w-full bg-transparent"):
            with panel(tab["Exams root folder"], "Where the file and folder dialogs start when "
                       "nothing else is known (e.g. the folder that holds your exams' working folders)."):
                ui.label("Empty: your home folder.").classes("text-sm text-grey-8")
                with ui.row().classes("items-center gap-2 w-full no-wrap"):
                    root = ui.input("Exams root folder", value=CTX.settings["exams_root"],
                                    placeholder=str(Path.home())).classes("grow")
                    ui.button("Browse", icon="folder_open", on_click=lambda: pick_path(
                        root.value, lambda p: (root.set_value(p), use_root(p)))).props("outline")
                    ui.button("Use", icon="check", on_click=lambda: use_root(root.value))

            with panel(tab["GUI settings"], "How the app and Grading look and behave."):
                def set_dark(on: bool) -> None:
                    save("dark_theme", on)
                    theme.sync_dark()   # the pages loaded from now on
                    # the page drawn again for the new theme: switching it live left Quasar's components
                    # (the cards' text) in the old one; the next load opens on this tab, not the first one
                    REOPEN["tab"] = "GUI settings"
                    ui.navigate.reload()

                # two columns (one on a narrow window): the settings in pairs, row by row
                with ui.element("div").classes("grid grid-cols-1 md:grid-cols-2 gap-x-10 gap-y-6 w-full"):
                    with ui.column().classes("gap-1 min-w-0"):
                        entry("Dark theme", "The whole app in a dark theme, the tablet's Grading too.",
                              "Applies at once here, and on the other pages when they load.")
                        ui.switch("Dark theme", value=CTX.settings["dark_theme"],
                                  on_change=lambda e: set_dark(bool(e.value))).mark("dark-theme")
                    with ui.column().classes("gap-1 min-w-0"):
                        entry("Error life bar", "The errors of an answer as a bar, or as pixel hearts.",
                              "Hearts: one per error point, at most 10; green while kept, red where lost. "
                              "Applies when an answer is opened again.")
                        settings_select("life_style", "Style").classes("w-32")
                    with ui.column().classes("gap-1 min-w-0"):
                        entry("Error line", "The line traced when an error mark (X or ~) is placed by dragging.",
                              "Applies on the image when an answer is opened again, and on the annotated PDFs "
                              "when exported.")
                        with ui.row().classes("items-end gap-3"):   # the boxes level at the bottom
                            settings_select("error_line_style", "Line type").classes("w-36")
                            low, high, step = settings.GAP_RANGES["error_line_width"]
                            ui.number("Thickness", value=CTX.settings["error_line_width"], min=low, max=high, step=step,
                                      format="%.1f", suffix="mm",
                                      on_change=lambda e: e.value and save("error_line_width",
                                                                          round(max(low, min(high, float(e.value))), 1))
                                      ).classes("w-28").mark("error-line-width")
                    with ui.column().classes("gap-1 min-w-0"):
                        entry("Comments on the answers", "Inline comments are drawn on the answer image in lines of "
                              "at most this many characters.", "Their own line breaks are kept.")
                        number("comment_wrap", "Wrap inline comments at", "characters", 20, 200)
                        settings_select("comment_font", "Font size").classes("w-32").tooltip(
                            "In points of the printed page: the same size on the annotated PDFs. On the answer "
                            "images (300 dpi) 1 pt is 4.2 px; Grading shows them at the display size.")

            with panel(tab["Tablet"], "Grade on a tablet paired with this computer."):
                def set_tablet(on: bool) -> None:
                    save("tablet_grading", on)
                    restart_note.set_visibility(on != tablet.STATE.enabled)

                with ui.column().classes("gap-1 min-w-0"):
                    entry("Tablet grading", "Let a tablet on the same network grade, paired from the tablet button "
                          "in Grading.",
                          "Off: the app accepts this computer's browser only and listens on no network address. "
                          "On: it also listens on the local network. A device not paired gets nothing, except while "
                          "the pairing dialog shows its one-time code; a paired tablet opens Grading only.")
                    ui.switch("Tablet grading", value=CTX.settings["tablet_grading"],
                              on_change=lambda e: set_tablet(bool(e.value))).mark("tablet-grading")
                    restart_note = ui.label("Takes effect when OCRam is restarted.") \
                        .classes("text-sm text-orange-9").mark("tablet-restart-note")
                    restart_note.set_visibility(bool(CTX.settings["tablet_grading"]) != tablet.STATE.enabled)
                    if tablet.STATE.local_only:
                        ui.label("This session was started with --local-only: it overrides this switch.") \
                            .classes("text-sm text-grey-8")
                    ui.label("The connection is plain HTTP and the tablet shows your students' scans: use it on a "
                             "trusted network (the university's, at home), not on a public Wi-Fi.") \
                        .classes("text-sm text-grey-8")
                with ui.row().classes("items-center gap-2 no-wrap border-t pt-4 mt-4"):
                    ui.icon("draw", size="sm", color="primary")
                    ui.label("Grading").classes("text-lg font-bold")
                    ui.label("used by Grading on a paired tablet").classes("text-sm text-grey-7")
                with ui.element("div").classes("grid grid-cols-1 md:grid-cols-2 gap-x-10 gap-y-6 w-full"):
                    with ui.column().classes("gap-1 min-w-0"):
                        entry("Stamp pen", "On a tablet, the stylus writes an X (two strokes) or a ~ (one stroke) on an answer.",
                              "A stroke is remembered, and shown in red, for this long after it ended: strokes closer "
                              "than that make one writing, and the mark is placed when it has passed.")
                        settings_select("stamp_delay", "Stroke memory").classes("w-32")
                    with ui.column().classes("gap-1 min-w-0"):
                        entry("Swipe help", "On a tablet, a dialog explains the two-finger swipes when Grading opens.")
                        ui.switch("Show the swipe help", value=CTX.settings["swipe_help"],
                                  on_change=lambda e: save("swipe_help", e.value))

            with panel(tab["Install and update"], "Keep OCRam current, and start it without a terminal."):
                with ui.column().classes("w-full gap-4"):
                    with ui.row().classes("items-center gap-2 no-wrap"):
                        ui.icon("sync", size="sm", color="primary")
                        ui.label("Updates").classes("text-lg font-bold")
                        ui.label("look for a newer release").classes("text-sm text-grey-7")
                    with ui.column().classes("gap-1 min-w-0"):
                        updates_entry(entry)
                    with ui.row().classes("w-full items-center gap-2 no-wrap border-t pt-4"):
                        ui.image(ICON).classes("w-8 h-8").props("no-spinner no-transition").mark("shortcuts-icon") \
                            .tooltip("The icon of the shortcuts")
                        ui.label("Shortcuts").classes("text-lg font-bold")
                        ui.label("to start OCRam without a terminal").classes("text-sm text-grey-7")
                    with ui.column().classes("gap-1 min-w-0"):
                        shortcuts_entry(entry)
                    with ui.row().classes("w-full items-center gap-2 no-wrap border-t pt-4"):
                        ui.icon("delete_forever", size="sm", color="grey-7")
                        ui.label("Uninstall").classes("text-lg font-bold")
                        ui.link("How to uninstall OCRam (README)",
                                "https://github.com/mpascucci/ocram#install", new_tab=True).classes("text-sm")

            with panel(tab["Offline AI features"], "The models run in Ollama, on this computer: no data leaves it."):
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
                    if use == "transcribe":   # how the zigzag of a gap compares the transcription with the solution
                        def set_loose(on: bool) -> None:
                            save("loose_numbers", on)
                            fewer.set_enabled(on)   # greyed out while the loose match is off

                        with ui.row().classes("items-center gap-1"):
                            ui.switch("Loose match for numbers", value=CTX.settings["loose_numbers"],
                                      on_change=lambda e: set_loose(bool(e.value))
                                      ).mark("loose-numbers").tooltip(
                                "A transcribed number matches the solution when it has the same value in another "
                                "form: 45.6% for 0.456, 0,456 for 0.456, 1.2e-3 for 0.0012; a different last digit "
                                "(0.9835 for 0.9834) does not match. Whole numbers (a count) stay exact. Only the "
                                "blue zigzag follows it, never a score. Applies when an answer is opened again.")
                            from .loose_numbers_help import loose_numbers_dialog
                            ui.icon("info_outline", size="xs", color="grey-6").classes("cursor-pointer") \
                                .on("click", loose_numbers_dialog).mark("loose-numbers-info") \
                                .tooltip("Which answers match: the table of cases")
                            fewer = ui.switch("Accept fewer digits, if correctly rounded",
                                              value=CTX.settings["numbers_fewer_digits"],
                                              on_change=lambda e: save("numbers_fewer_digits", bool(e.value))
                                              ).mark("numbers-fewer-digits").classes("ml-6").tooltip(
                                "An answer with fewer digits matches when it is the solution correctly rounded: "
                                "0.12 for 0.1209, 0.43 for 0.4291, 98.3% for 0.9834 (but not 0.42 for 0.429, nor 1 "
                                "for 0.9834). More digits than the solution are accepted without this switch if "
                                "they round to it (0.98341 for 0.9834). Needs the loose match for numbers.")
                            fewer.set_enabled(CTX.settings["loose_numbers"])
                    comment_controls: list = []   # the comment group's controls, greyed out while the tools are off
                    if use == "comment":   # shows / hides the model's buttons and boxes in Grading
                        ui.switch("Enable AI comment tools", value=CTX.settings["ai_comment_tools"],
                                  # (the list bound here: the loop makes a new one for each group)
                                  on_change=lambda e, controls=comment_controls: (
                                      save("ai_comment_tools", bool(e.value)),
                                      [c.set_enabled(bool(e.value)) for c in controls])
                                  ).mark("ai-comment-tools").tooltip(
                            "Off: Grading shows no comment box and no Comment or Auto comment button (Transcribe stays). "
                            "Applies when Grading is opened again.")
                    with ui.row().classes("items-end gap-4"):   # the boxes level at the bottom
                        if use == "ident":
                            model("ident_model", "Model", none=True, vision=True)
                            second = model("ident_model2", "Second model", none=True, vision=True)
                            second.set_enabled(bool(CTX.settings["ident_use_model2"]))   # greyed out while off
                            ui.switch("Use a second model", value=CTX.settings["ident_use_model2"],
                                      on_change=lambda e: (save("ident_use_model2", bool(e.value)),
                                                           second.set_enabled(bool(e.value)))
                                      ).mark("ident-use-model2")
                        else:
                            chosen_model = model(f"{use}_model", "Model", vision=use == "transcribe")
                            if use == "comment":
                                comment_controls.append(chosen_model)
                        if use == "transcribe":
                            # original, 1/2, 1/3: the answer images are shrunk before they are sent to the model
                            settings_select("quality", "Image size for the model").classes("w-48")
                            # told to the model in the prompt (all exams); any language can be typed
                            spoken = CTX.settings["transcribe_language"]
                            ui.select(list(dict.fromkeys([*settings.TRANSCRIBE_LANGUAGES, spoken])), value=spoken,
                                      label="Expect answers in", with_input=True, new_value_mode="add-unique",
                                      on_change=lambda e: save("transcribe_language", e.value)) \
                                .classes("w-48").mark("transcribe-language").tooltip(
                                "The language the answers are written in, told to the model when it transcribes "
                                "(every exam). Type another one if it is not listed.")
                        if use == "comment":
                            # the model's temperature: 0 the same comment at each click, up to 1 more varied
                            with ui.column().classes("gap-0 w-56 self-center"):   # the slider keeps its own centre
                                ui.label("Variety").classes("text-xs text-grey-7")
                                comment_controls.append(
                                    ui.slider(min=0, max=1, step=0.1, value=CTX.settings["comment_variety"],
                                              on_change=lambda e: save("comment_variety", round(float(e.value), 1))
                                              ).props("label"))
                                ui.label("0 = none · 0.7 = some · 1 = more").classes("text-xs text-grey-7")
                    with ui.row().classes("items-center gap-4"):
                        if use == "ident":
                            # the automatic timeout (ident.estimate_timeout) takes over after the first readings of a
                            # model at an image size; the two timeouts, greyed out while it is on, serve until then
                            fields: list = []
                            with ui.switch("Automatic timeout", value=CTX.settings["ident_auto_timeout"],
                                           on_change=lambda e: (save("ident_auto_timeout", bool(e.value)),
                                                                [f.set_enabled(not e.value) for f in fields])
                                           ).mark("ident-auto-timeout"):
                                ui.tooltip("The timeouts at the right are used for the first 3 readings of a model at "
                                           "each image size; then the timeout of each request is estimated from the "
                                           "answer times so far (mean + 3 standard deviations, at least twice the "
                                           "mean).").classes("text-sm max-w-md")
                            fields += [number("ident_timeout_downscaled", "Timeout, downscaled image", "s", 1, 3600, "w-56"),
                                       number("ident_timeout_full_sized", "Timeout, full-size image", "s", 1, 3600, "w-56")]
                            for field in fields:
                                field.set_enabled(not CTX.settings["ident_auto_timeout"])
                        else:
                            timeout_box = number(f"{use}_timeout", "Timeout", "s", 1, 3600)
                            if use == "comment":
                                comment_controls.append(timeout_box)
                            if use == "transcribe":
                                with ui.switch("Automatic timeout (batch)", value=CTX.settings["transcribe_auto_timeout"],
                                               on_change=lambda e: save("transcribe_auto_timeout", bool(e.value))
                                               ).mark("transcribe-auto-timeout"):
                                    ui.tooltip("In Transcribe all, the timeout at the left is used for the first 3 answers "
                                               "of a question; then the timeout of each request is estimated from "
                                               "their times (mean + 3 standard deviations, at least twice the mean). "
                                               "It starts again for each question.").classes("text-sm max-w-md")
                        tokens_box = number(f"{use}_tokens", "Max answer length", "tokens", 16, 32768)
                        if use == "comment":
                            comment_controls.append(tokens_box)
                    for control in comment_controls:   # greyed out while the AI comment tools are off
                        control.set_enabled(bool(CTX.settings["ai_comment_tools"]))

            with panel(tab["Identification matches"],
                       "How a proposed student is judged against what the model read on the sheet."):
                ui.label("A student proposed for a sheet is a perfect match (the only one with Confirm all) or a good match "
                         "from these matches, when the next best student is far enough behind; otherwise the match "
                         "is unclear.").classes("text-sm text-grey-8")
                ui.label("The match is 100% for a name written exactly as in the class list, less for each wrong "
                         "letter. It applies when the Identification page loads.").classes("text-sm text-grey-8")
                with ui.row().classes("items-center gap-4 mt-2"):
                    number("ident_perfect_min", "Perfect from", "%", 1, 100, "w-28")
                    number("ident_good_min", "Good from", "%", 1, 100, "w-28")
                    number("ident_margin_min", "Next student behind by", "points", 1, 100, "w-36")

            with panel(tab["Grading scales"], "An exam can have its own grading, set in its Results tab."):
                ui.label("The default letter grades of new exams.").classes("text-sm text-grey-8")
                grading_editor({k: CTX.settings[k] for k in grades.SPEC_KEYS},
                               lambda spec: [save(k, v) for k, v in spec.items()])
    ui.label(f"Saved in {settings.path()}").classes("text-xs text-grey-7 w-full text-center")