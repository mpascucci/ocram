"""The look shared by the sections of the app (plan/GUI_REDESIGN.md): the section colours, the
header, cards, status lines, dialogs and the working folder line. Only the look: the logic stays
in common.py and in the sections.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import json

from nicegui import app, ui
from starlette.responses import Response

from . import settings
from .common import home_button, open_path

ORANGE = "#ea580c"   # generation
BLUE = "#1565c0"     # correction (bg-blue-8)
TEAL = "#0d9488"     # calibration
GREEN = "#2e7d32"    # aggregation
NARROW = "max-w-3xl"   # the width of `card(narrow=True)`

SECTIONS = {"generate": ORANGE, "correct": BLUE, "calibration": TEAL, "aggregate": GREEN, "home": "#212121",
            "settings": "#616161"}   # settings: grey (its header is the home screen's, bg-grey-9)

# status lines: icon, its colour, the text's colour class
STATUS = {"ok": ("check_circle", "positive", ""), "warning": ("warning", "orange-9", "text-orange-9"),
          "error": ("error", "negative", "text-negative"), "info": ("info", "grey", "text-grey-8")}

DIALOG_SIZES = {"sm": "w-[32rem]", "md": "w-[36rem]", "lg": "w-[48rem]", "xl": "w-[64rem]"}


PAGE_GREY = "#e6e6e6"   # the default page background: a light grey, solid


PAGE_CSS = "/omr-page.css"   # the same background on every page (a style sheet linked from each, read at each load)


# buttons, toggles and tabs in sentence case, as typed (Quasar writes them in capitals); unlayered, so it
# beats Quasar's own rule, which NiceGUI puts in a CSS layer
CAPS_CSS = "\n.q-btn, .q-tab { text-transform: none; }\n"


# the app's typeface: Atkinson Hyperlegible (SIL OFL 1.1, ocram/fonts/OFL.txt), served by the app itself, never
# fetched (offline only); regular and bold, each in two subsets, Latin and Latin-extended (accented names); the
# browser slants it for italics. Code (the CodeMirror editors) keeps its monospace.
FONTS_URL = "/omr-fonts"
FONT = "Atkinson Hyperlegible"
LATIN = ("U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,"
         "U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD")
LATIN_EXT = ("U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329,U+1D00-1DBF,"
             "U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C0,U+2113,U+2C60-2C7F,U+A720-A7FF")
FONT_CSS = "".join(
    f"\n@font-face {{ font-family: '{FONT}'; font-style: normal; font-weight: {weight}; font-display: block; "
    f"src: url({FONTS_URL}/atkinson-hyperlegible-{subset}-{weight}-normal.woff2) format('woff2'); "
    f"unicode-range: {ranges}; }}"
    for weight in (400, 700) for subset, ranges in (("latin", LATIN), ("latin-ext", LATIN_EXT))) + (
    f"\nbody {{ font-family: '{FONT}', Roboto, -apple-system, 'Helvetica Neue', Arial, sans-serif; }}"
    "\nbutton, input, textarea, select { font-family: inherit; }\n")

app.add_static_files(FONTS_URL, Path(__file__).resolve().parent.parent / "fonts")


DARK_PAGE = "#121212"   # the page background of the dark theme
DARK_LABEL = "#b3b3b3"  # every grey text of the cards (text-grey-6 to 9): 70% white
DARK_CARD = "#343434"   # the cards and panels there (Quasar's #1d1d1d, 10% towards white)

# the dark theme: Quasar's own dark mode restyles its components; what the app colours by hand is here.
# NiceGUI puts Quasar's `!important` rules in a CSS layer (quasar_importants), and a layered !important
# beats an unlayered one: ours go in its first layer (theme), which wins among the important ones.
DARK_CSS = f"""
@layer theme {{
body.body--dark {{ background: {DARK_PAGE} !important; }}
body.body--dark .q-card, body.body--dark .bg-white {{ background: {DARK_CARD} !important; }}
body.body--dark .bg-grey-1, body.body--dark .bg-grey-2 {{ background: {DARK_CARD} !important; }}
body.body--dark .text-black {{ color: #eeeeee !important; }}
body.body--dark .text-grey-6, body.body--dark .text-grey-7, body.body--dark .text-grey-8,
body.body--dark .text-grey-9 {{ color: {DARK_LABEL} !important; }}
body.body--dark .omr-keep-white {{ background: #ffffff !important; }}
body.body--dark .bg-red-1 {{ background: #4a2528 !important; }}   /* the transcription and comment boxes when the model was wrong */
body.body--dark .omr-picker .bg-blue-1 {{ background: #274b6d !important; }}   /* the selected row of the folder selector */
body.body--dark .omr-keep-light .bg-white {{ background: #ffffff !important; }}
body.body--dark .omr-keep-light .bg-grey-2 {{ background: #eeeeee !important; }}
body.body--dark .omr-keep-light .q-field__native, body.body--dark .omr-keep-light .q-field__control {{ color: #000000 !important; }}
}}
body.body--dark .omr-plot [fill="#37474f"] {{ fill: #cfd8dc; }}
body.body--dark .omr-plot [stroke="#37474f"] {{ stroke: #cfd8dc; }}
body.body--dark .omr-plot [fill="#000"] {{ fill: #e0e0e0; }}
body.body--dark .omr-plot [stroke="#000"] {{ stroke: #e0e0e0; }}
body.body--dark .omr-plot .omr-letter {{ fill: #37474f; }}
body.body--dark .omr-keep-light {{ color: #000000; }}
body.body--dark .cm-editor {{ background: #1e1e1e; color: #dddddd; }}
body.body--dark .cm-gutters {{ background: #1e1e1e; color: #888888; border: none; }}
body.body--dark .cm-cursor {{ border-left-color: #dddddd; }}
@layer theme {{
/* the Overview's items table: the dark version of its rows */
body.body--dark .compact .bg-grey-2 {{ background: #3c3c3c !important; }}
body.body--dark .compact .bg-grey-3 {{ background: #4a4a4a !important; }}
body.body--dark .compact .bg-orange-1 {{ background: color-mix(in srgb, #fff3e0 16%, {DARK_CARD}) !important; }}
body.body--dark .compact .bg-blue-1 {{ background: color-mix(in srgb, #e3f2fd 16%, {DARK_CARD}) !important; }}
body.body--dark .compact .text-orange-10 {{ color: #ffb74d !important; }}
body.body--dark .compact.border, body.body--dark .compact [class*="border-grey"] {{ border-color: #5a5a5a !important; }}
/* Results: the alternate rows, lighter on the dark card */
body.body--dark .omr-striped tbody tr:nth-child(even) {{ background: rgba(255, 255, 255, 0.10) !important; }}
/* Results: the overridden letters in white */
body.body--dark .omr-override-set .q-field__native {{ color: #ffffff !important; }}
/* the Exam editor: the tints of its cards and boxes in a dark version (the tint mixed into the dark card) */
body.body--dark [style*="--omr-bg"] {{ background: color-mix(in srgb, var(--omr-bg) 20%, #2a2a2a) !important; }}
body.body--dark .omr-section {{ background: color-mix(in srgb, #e3f2fd 16%, {DARK_CARD}) !important; }}
body.body--dark .omr-skipped {{ background: color-mix(in srgb, #eeeeee 8%, {DARK_CARD}) !important; color: #9e9e9e; }}
body.body--dark .omr-rawcard {{ background: color-mix(in srgb, #f3e5f5 16%, {DARK_CARD}) !important; }}
body.body--dark .omr-broken {{ background: color-mix(in srgb, #ffebee 16%, {DARK_CARD}) !important; }}
body.body--dark .omr-subrows, body.body--dark .omr-sheet .omr-cell,
body.body--dark .omr-element .q-field__control {{ background: #262626 !important; border-color: #555555; }}
body.body--dark .omr-sheet .omr-cell.omr-cell-head, body.body--dark .omr-sheet .omr-cell-head .q-field__control {{ background: #3a3a3a !important; }}
body.body--dark .omr-sheet {{ border-color: #555555; }}
body.body--dark .omr-badge {{ color: color-mix(in srgb, var(--omr-badge) 35%, #ffffff) !important; background: color-mix(in srgb, var(--omr-badge) 30%, transparent) !important; }}
body.body--dark .omr-gaps .cm-editor, body.body--dark .omr-typst .cm-editor {{ background: #1e1e1e !important; }}
}}
"""


def dark_theme() -> bool:
    return bool(settings.load().get("dark_theme"))


def dark_js(on: bool) -> str:
    """Quasar's dark mode on or off in this page, and the class that lets the light page show again
    (the dark page colour is painted from the page's first moment, before Quasar is ready). On, a
    watcher puts Quasar's dark mode back if anything on the page resets it (Grading was left light)."""
    return ("(() => { const dark = " + ("true" if on else "false") + ";"
            " if (window.omrDarkWatch) { window.omrDarkWatch.disconnect(); window.omrDarkWatch = null; }"
            " const apply = () => { if (window.Quasar && Quasar.Dark && Quasar.Dark.isActive !== dark) Quasar.Dark.set(dark); };"
            " apply(); document.body.classList.toggle('omr-light', !dark);"
            " if (dark) { window.omrDarkWatch = new MutationObserver(apply);"
            " window.omrDarkWatch.observe(document.body, {attributes: true, attributeFilter: ['class']}); } })();")


# the answer crops as a negative (the scan's image only: the marks drawn over it keep their colours)
NEGATIVE_CSS = ("body.body--dark .omr-answer-image img, body.body--dark .omr-crop img "
                "{ filter: invert(1) hue-rotate(180deg); }\n")


def theme_css(negative: bool = False) -> str:
    """The style sheet of the theme: the page colour (light), the dark rules; `negative`: also the
    negative crops when the setting is on (only in the style put into the page, so that the Grading
    footer's switch can change it without a reload)."""
    css = f"body:not(.body--dark) {{ background: {PAGE_GREY} !important; }}" + CAPS_CSS + FONT_CSS + DARK_CSS
    if negative and settings.load().get("negative_crops"):
        css += NEGATIVE_CSS
    if dark_theme():   # also without Quasar's class: the colours must not depend on its dark mode being on
        css += DARK_CSS.replace("body.body--dark", "body:not(.omr-light)")
    return css


@app.get(PAGE_CSS)
def page_css() -> Response:
    return Response(theme_css(), media_type="text/css", headers={"Cache-Control": "no-store"})


def theme_js() -> str:
    """Dark mode, and the style sheet put into the page itself (not only linked): the Grading page didn't
    take the linked one's rules."""
    return dark_js(dark_theme()) + (
        " (() => { let s = document.getElementById('omr-theme');"
        " if (!s) { s = document.createElement('style'); s.id = 'omr-theme'; document.head.appendChild(s); }"
        f" s.textContent = {json.dumps(theme_css(negative=True))}; }})();")


def sync_dark() -> None:
    """NiceGUI renders each page with Quasar already in dark (or light) mode from `app.config.dark`: no
    switch after the page loaded (a heavy page like Grading connected before Quasar was ready, and was reset to light)."""
    app.config.dark = dark_theme()


app.on_startup(sync_dark)   # after ui.run's own config: every page, the tablet's too
app.on_connect(lambda client: client.run_javascript(theme_js()))   # and again once connected, with the style sheet in the page


ui.add_head_html(f'<link rel="stylesheet" href="{PAGE_CSS}">', shared=True)


BLUE_DARK = "#5898d4"   # the correction section's primary in the dark theme: brighter, the header's blue is too dark there
# Settings' primary in the dark theme: #616161 on the dark card (#343434) is 1.9:1, so an outline button looks
# disabled; #8f8f8f is 3.9:1 there, and white on it (a filled button) 3.3:1
GREY_DARK = "#8f8f8f"
DARK_PRIMARY = {"correct": BLUE_DARK, "settings": GREY_DARK}


# The app is not laid out for less: a narrower window scrolls sideways. 1303 px was measured on 2026-11-13; 20 px
# less (2026-12-02) so that a classic vertical scrollbar (Windows: 17 px, the tall tabs of Settings) doesn't push the
# page past a window of that width and bring a sideways one.
MIN_WINDOW_PX = 1283


def min_window(px: int = MIN_WINDOW_PX) -> None:
    """Every page: a minimum width, so that a narrow window scrolls sideways instead of squeezing the page.
    A page that needs more (Grading's footer) calls it again after `apply` with its own width."""
    ui.add_css(f"html, body {{ min-width: {px}px; }}")


def nowrap_css() -> None:
    """A bar that never wraps (class omr-nowrap on the header or footer): nor does anything inside it
    (`@layer overrides`: Quasar's `!important` rules are in a later layer, see Gotchas)."""
    ui.add_css("@layer overrides { .omr-nowrap, .omr-nowrap * { white-space: nowrap; flex-wrap: nowrap !important; } }")


def apply(section: str) -> None:
    """The section's colour as the primary colour (buttons, card borders); in the dark theme the
    correction section's is brighter (BLUE_DARK), and Settings' too (GREY_DARK)."""
    ui.colors(primary=DARK_PRIMARY.get(section, SECTIONS[section]) if dark_theme() else SECTIONS[section])
    min_window()
    nowrap_css()
    # every tab (ui.tabs) with a faint background in the section's colour, a stronger one when active
    ui.add_css(".q-tabs .q-tab { background: color-mix(in srgb, var(--q-primary) 7%, transparent); "
               "border-radius: 6px 6px 0 0; } "
               ".q-tabs .q-tab--active { background: color-mix(in srgb, var(--q-primary) 16%, transparent); }")


@contextmanager
def header(section: str, title: str, subtitle: str = "", tabs: list[tuple[str, str, str]] = (),
           active: str = "") -> Iterator[ui.header]:
    """The header in the section's colour: home button, title (and a second line), the section's
    tabs (name, path, why it's disabled or ""; `active` the current one, bold and underlined), then
    what the page adds on the right."""
    with ui.header().classes("items-center gap-4").style(f"background: {SECTIONS[section]}") as h:
        home_button()
        with ui.column().classes("gap-0"):
            ui.label(title).classes("text-lg font-bold leading-tight")
            if subtitle:
                ui.label(subtitle).classes("text-xs opacity-90 leading-tight")
        for name, path, why in tabs:
            if why:
                ui.label(name).classes("opacity-60 cursor-not-allowed").tooltip(why)
            else:
                ui.link(name, path).classes("text-white " + ("underline font-bold" if name == active
                                                             else "no-underline"))
        ui.space()
        yield h


@contextmanager
def card(title: str, icon: str | None = None, hint: str | None = None,
         right: Callable[[], None] | None = None, narrow: bool = False) -> Iterator[ui.card]:
    """A card with a left border in the section's colour and a title row: icon, bold title, an
    info icon with the longer explanation as tooltip, and what `right` draws at its right end.
    `narrow`: at most NARROW wide (a page with only its first cards, before a folder is chosen)."""
    with ui.card().classes("w-full" + (" " + NARROW if narrow else "")).style("border-left: 4px solid var(--q-primary)") as c:
        with ui.row().classes("items-center gap-2 no-wrap" + (" w-full" if right else "")):
            if icon:
                ui.icon(icon, size="sm", color="primary")
            ui.label(title).classes("text-lg font-bold")
            if hint:
                with ui.icon("info_outline", size="xs", color="grey-6").classes("cursor-help"):
                    ui.tooltip(hint).classes("text-sm max-w-md whitespace-pre-line")
            if right:
                ui.space()
                right()
        yield c


@contextmanager
def fold_card(title: str, icon: str | None, value: bool, on_change: Callable[[bool], None],
              narrow: bool = False, hint: str | None = None,
              extra: Callable[[], None] | None = None) -> Iterator[ui.expansion]:
    """A card as `card` that folds to its title row (a click on it); `on_change` gets the new state,
    to remember it; `hint` the info icon's tooltip, as in `card`; `extra` adds controls to the title row,
    after the title (they should not fold the card when clicked: stop the click on them)."""
    with ui.card().classes("w-full" + (" " + NARROW if narrow else "")).style("border-left: 4px solid var(--q-primary)"), \
            ui.expansion(value=value, on_value_change=lambda e: on_change(e.value)).classes("w-full") \
            .props("dense header-class='px-0'") as fold:
        with fold.add_slot("header"), ui.row().classes("w-full items-center gap-2 no-wrap"):
            if icon:
                ui.icon(icon, size="sm", color="primary")
            ui.label(title).classes("text-lg font-bold")
            if hint:
                with ui.icon("info_outline", size="xs", color="grey-6").classes("cursor-help"):
                    ui.tooltip(hint).classes("text-sm max-w-md whitespace-pre-line")
            if extra:
                extra()
        yield fold


def status(kind: str, text: str) -> ui.row:
    """One line: an icon (ok, warning, error, info) and the text."""
    icon, color, text_class = STATUS[kind]
    with ui.row().classes("items-center gap-2 no-wrap") as row:
        ui.icon(icon, color=color, size="xs")
        ui.label(text).classes(f"text-sm {text_class}")
    return row


@contextmanager
def dialog(title: str, size: str = "md",
           action: tuple[str, str, Callable[[], None], str] | None = None) -> Iterator[ui.dialog]:
    """A dialog: the title, the body (what the `with` block adds), then the footer: Cancel and the
    main action (label, icon, what it does, colour), which also closes the dialog."""
    with ui.dialog() as d, ui.card().classes(f"{DIALOG_SIZES[size]} max-w-full"):
        ui.label(title).classes("text-lg font-bold")
        yield d
        if action:
            label, icon, on_click, color = action
            with ui.row().classes("w-full"):
                ui.space()
                ui.button("Cancel", on_click=d.close).props("flat")
                ui.button(label, icon=icon, on_click=lambda: (on_click(), d.close())).props(f"color={color}")


def folder_line(folder: Path, change: Callable[[], None]) -> ui.row:
    """The working folder once chosen, on one line: its name (the path as tooltip), Change, Open."""
    with ui.row().classes("items-center gap-2 w-full") as row:
        ui.label("Working folder:")
        ui.label(folder.name).classes("font-bold").tooltip(str(folder))
        ui.button("Change", icon="edit", on_click=change).props("flat dense")
        ui.button("Open", icon="launch", on_click=lambda: open_path(folder)).props("flat dense")
    return row
