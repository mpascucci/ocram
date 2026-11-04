"""The look shared by the sections of the app (plan/GUI_REDESIGN.md): the section colours, the
header, cards, status lines, dialogs and the working folder line. Only the look: the logic stays
in common.py and in the sections.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from nicegui import ui

from .common import home_button, open_path

ORANGE = "#ea580c"   # generation
BLUE = "#1565c0"     # correction (bg-blue-8)
TEAL = "#0d9488"     # calibration
NARROW = "max-w-3xl"   # the width of `card(narrow=True)`

SECTIONS = {"generate": ORANGE, "correct": BLUE, "calibration": TEAL, "home": "#212121",
            "settings": "#616161"}   # settings: grey, as its header (bg-grey-7)

# status lines: icon, its colour, the text's colour class
STATUS = {"ok": ("check_circle", "positive", ""), "warning": ("warning", "orange-9", "text-orange-9"),
          "error": ("error", "negative", "text-negative"), "info": ("info", "grey", "text-grey-8")}

DIALOG_SIZES = {"sm": "w-[32rem]", "md": "w-[36rem]", "lg": "w-[48rem]", "xl": "w-[64rem]"}


def apply(section: str) -> None:
    """The section's colour as the primary colour (buttons, card borders), a light grey page so the
    white cards stand out."""
    ui.colors(primary=SECTIONS[section])
    ui.query("body").classes("bg-grey-1")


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
              narrow: bool = False, hint: str | None = None) -> Iterator[ui.expansion]:
    """A card as `card` that folds to its title row (a click on it); `on_change` gets the new state,
    to remember it; `hint` the info icon's tooltip, as in `card`."""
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
