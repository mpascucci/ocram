"""Grading page (/grade): the answers to one question at a time, marks, comments, 0 points and manual score,
the tablet's pen and stamp, the transcription and comment suggestions of the local model."""

import asyncio
import base64
import functools
import html
import json
import math
import zlib
from collections.abc import Awaitable, Callable
from contextlib import nullcontext
from dataclasses import field
from pathlib import Path
from types import SimpleNamespace

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, Response
from nicegui import app, events, ui

from .. import grading as g, mathtext, stats
from ..align import PX_PER_MM
from ..crops import GAP_PAD_Y_MM
from ..ollama import OllamaCancelled, OllamaError, OllamaTimeout
from . import settings, tablet, theme
from .ident_page import open_copy as open_whole_copy   # the whole copy as scanned, in the PDF viewer
from .common import open_once
from .settings import DISPLAY
from .app import (
    blocked_card, claim_model, CTX, db, has_work, header, LINE_GAP_MM, media, model_buttons, need_work, on_job_end,
    PAUSED
)
from .page_helpers import (
    generate_comment, read_now, remember, settings_select, start_job, swipe_help, transcription_of, weight_change
)
from .answer_views import page_mode, row_mode, shown_taller, View, views_of


# no points for the whole answer (blank or entirely wrong): the 0 points button, next to Done
# (the Note tool, "note": "Note" after Comment, hidden on 2026-11-30: numbered comments, ARCHITECTURE.md)
TOOLS = {"X": "X  (1 error)", "~": "~  (½ error)", "comment": "Comment", "erase": "Erase"}


# the Note tool's icon: a sticky note with the number badge of a numbered comment on top (an image: it keeps its colours)
NOTE_ICON = ("img:data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'>"
             "<path fill='%23757575' d='M17 6H4.99C3.89 6 3 6.9 3 8l.01 11c0 1.1.89 2 1.99 2h8l6-6V8c0-1.1-.9-2-2-2z"
             "M7 11h10v2H7zm5 5H7v-2h5zm2 3.5V15h5.5z'/>"
             "<circle cx='17' cy='6' r='5.5' fill='%23ff9900' stroke='%23dd0000' stroke-width='1'/>"
             "<text x='17' y='9' font-size='8' font-family='sans-serif' font-weight='bold' text-anchor='middle' "
             "fill='black'>1</text></svg>")


# on a tablet: short labels and icons (label, icon); the pen opens the handwriting dialog. Then, at
# the right, the tools that only look: the finger does nothing (a tap to look, not to mark), zoom
# opens the answer in a dialog
# (stamp: the stylus writes an X or a ~ directly on the answer: 1 stroke ~, 2 strokes X)
TOUCH_TOOLS = {"X": ("X", None), "~": ("~", None), "stamp": ("", "gesture"), "comment": ("", "comment"),
               "pen": ("", "draw"), "erase": ("", "sym_o_ink_eraser")}


LOOK_TOOLS = {"finger": ("", "touch_app"), "zoom": ("", "zoom_in")}


# the tablet's help (the ? in its header; the tablet shows no tooltips): (group, [(icon or text, what it does)])
TABLET_HELP = [
    ("Moving around", [
        ("arrow_back", "Previous copy (or swipe right with two fingers)"),
        ("arrow_forward", "Next copy (or swipe left with two fingers)"),
        ("arrow_upward", "Previous item (or swipe down with two fingers)"),
        ("arrow_downward", "Next item (or swipe up with two fingers)"),
        ("grid_view", "Every question of every copy: confirmed or not; tap a cell to go there"),
    ]),
    ("Marking tools", [
        ("X", "An error: 1 point off"),
        ("~", "Half an error: ½ point off"),
        ("gesture", "Stamp pen: one stroke gives a ~, two an X"),
        ("comment", "Comment: a comment where you tap"),
        ("draw", "Pen: write on the answer with the stylus, in red"),
        ("sym_o_ink_eraser", "Erase: removes a mark, a comment or a handwriting"),
        ("undo", "Undo the last mark or handwriting"),
        ("touch_app", "Finger: look without marking (a tap does nothing)"),
        ("zoom_in", "Zoom: tap an answer to see it full width (pinch to enlarge)"),
    ]),
    ("The answer", [
        ("file_open", "The whole copy as scanned, every page, in a new tab"),
        ("bookmark_border", "Bookmark the answer (the bookmarks PDF of Export)"),
        ("bolt", "Type the score of this answer, in place of the marks"),
        ("block", "0 points"),
        ("check", "Confirm the answer's marks"),
    ]),
    ("Footer", [
        ("visibility_off", "Hide the confirmed answers"),
        ("person", "Show the students' names"),
        ("fullscreen", "Full screen"),
        ("height", "Larger crops: more room above and below each answer"),
        ("invert_colors", "Negative crops (dark theme only)"),
        ("fast_forward", "Open the next answer when one is confirmed"),
    ]),
]


def tablet_help() -> None:
    """The tablet's help: each button's icon and what it does (TABLET_HELP)."""
    with ui.dialog() as dialog, ui.card().classes("w-[44rem] max-w-full gap-2").mark("tablet-help"):
        with ui.row().classes("w-full items-center"):
            ui.label("Grading on the tablet").classes("text-lg font-bold")
            ui.space()
            ui.button(icon="close", on_click=dialog.close).props("flat round dense")
        with ui.element("div").classes("w-full overflow-auto").style("max-height: 75vh"):
            for group, rows in TABLET_HELP:
                ui.label(group).classes("text-sm font-bold text-primary mt-2")
                with ui.grid().classes("gap-x-3 gap-y-1 items-center").style("grid-template-columns: 2.5rem 1fr"):
                    for icon, what in rows:
                        with ui.element("div").classes("flex justify-center"):
                            if len(icon) == 1:   # X and ~: text buttons
                                ui.label(icon).classes("text-xl font-bold")
                            else:
                                ui.icon(icon, size="sm").classes("text-grey-8")
                        ui.label(what).classes("text-sm")
    dialog.open()


TOOL_KEYS = {"1": "X", "x": "X", "2": "~", "m": "comment", "e": "erase"}


RECENT_COMMENTS: list[str] = []   # the comments used since the app started, latest first (not saved)


ZOOM_START = 1.5   # the zoom tool opens the answer at this times the dialog's width


ERASE_RADIUS_MM = 6.0   # the eraser takes the marks and comments within this distance of the tap (shown as a disk)


STAMP_MIN_MM, STAMP_MAX_MM = 2.0, 30.0   # the writing's size on the page: smaller is a speck, larger isn't a stamp


def stamp_kind(strokes: int, width_mm: float, height_mm: float) -> str | None:
    """What the Stamp pen wrote: one stroke a ~, two an X; None for another count or a size out of range."""
    if not STAMP_MIN_MM <= max(width_mm, height_mm) <= STAMP_MAX_MM:
        return None
    return {1: "~", 2: "X"}.get(strokes)


# the grader's handle on an inline comment: a pin whose tip is its hot point (its top left, where a tap
# edits or erases it); drawn on the screen only, never in the annotated PDF
# on screen only, never in the annotated PDFs (the zigzag, the pins, the eraser): blue, not the marks' red
SCREEN_ONLY = theme.BLUE


PIN_PATH = ("M0,0 C-4,-10 -11,-16 -11,-25 a11,11 0 1 1 22,0 C11,-16 4,-10 0,0 Z")


FADE_MS = 250     # a new answer fades in
# the syntax highlighting of the transcription boxes: the language chosen for each question (item key), kept until
# the app closes; "" (Off) by default. The names are those of ui.codemirror.
HIGHLIGHT_LANGUAGES = {"": "Off", **{n: n for n in (
    "Python", "Java", "C", "C++", "C#", "JavaScript", "TypeScript", "SQL", "HTML", "CSS", "JSON", "XML", "YAML",
    "Shell", "Rust", "Go", "PHP", "Ruby", "R", "Haskell", "Kotlin", "Swift", "Lua", "Perl", "Pascal", "Markdown")}}
TRANSCRIPTION_LANGUAGE: dict[str, str] = {}
# where the grading page was left (the item, the copy, the tool, the filters, Compare), per working folder and
# until the app closes: opening /grade from the header, with no item or copy in the link, comes back to it
LAST_VIEW: dict = {}
MARK_COMMENT_DX_MM, MARK_COMMENT_DY_MM = 3.0, 2.0   # Shift+tap with X or ~: the comment box starts this far to the right of the mark and above it
TYPING_S = 1.0    # manual score dialog: a digit typed this long after the last one starts a new score
CARET_CSS = """.omr-caret { width: 2px; height: 1.6rem; margin-left: 1px; background: currentColor;
                             animation: omr-blink 1s step-end infinite; }
                  @keyframes omr-blink { 50% { opacity: 0; } }"""
DRAG_MM = 2.0     # a press and release further apart than this (X and ~ tools) trace a dashed segment: a drag, not a tap


# the grading page's shortcuts, as listed by H (not while typing in a text box)
SHORTCUTS = [("1 or x", "X tool: one error"), ("2", "~ tool: half an error"), ("m", "comment tool"),
             ("e", "erase tool"), ("z, Backspace or Ctrl+Z", "undo the last mark or handwriting"), ("0", "0 points on / off"), ("d", "manual score: type or edit it (not in Compare)"), ("Enter or c", "Confirm on / off"),
             ("→ or n", "next answer (after the last copy: the next question)"),
             ("← or p", "previous answer (before the first copy: the previous question)"),
             ("Home / End", "first / last answer of this question"),
             ("↓", "next question, same copy"), ("↑", "previous question, same copy"),
             ("Enter", "next question to grade (once this one is fully confirmed)"),
             ("v", "compare view on / off"), ("h", "this list")]


# answers are shown at a fixed scale (settings.DISPLAY, pixels per mm), not stretched
# to the page width, so that handwriting has the same size in every image


class IconToggle(ui.toggle):
    """A toggle whose options may have an icon: {value: (label, icon or None)}. NiceGUI rebuilds
    the options at every update, so the icons are added each time."""
    def __init__(self, options: dict, **kwargs) -> None:
        self._icons = [icon for _, icon in options.values()]
        super().__init__({value: label for value, (label, _) in options.items()}, **kwargs)

    def _update_options(self) -> None:
        super()._update_options()
        self._props["options"] = [{**option, "icon": icon} if icon else option
                                  for option, icon in zip(self._props["options"], self._icons)]


class ToggleButton(ui.button):
    """An on/off button, an icon and a short label, filled when on: a switch on the tablet (the
    footer). `value`, `set_value` and `on_change` (given e.value) as a switch has them."""
    def __init__(self, icon: str, label: str, value: bool, on_change: Callable, tip: str = "") -> None:
        super().__init__(label, icon=icon, on_click=lambda: self.set_value(not self.value))
        self._on_change, self.value = on_change, value
        self.props("rounded no-caps size=md padding='4px 10px'")
        self._look()
        if tip:
            self.tooltip(tip)

    def _look(self) -> None:
        self.props(remove="flat unelevated").props("unelevated color=primary" if self.value else "flat color=grey-8")

    def set_value(self, value: bool) -> None:
        if value == self.value:
            return
        self.value = value
        self._look()
        self._on_change(SimpleNamespace(value=value))


def ai_tools() -> bool:
    """The model's buttons and transcription boxes are shown (Settings, Offline AI features)."""
    return bool(CTX.settings["ai_comment_tools"])


INFO_DONE = "background-color: hsl(125, 50%, 88%)"   # the question and solution box while the answer is confirmed


def one_line(text: str) -> list[str]:
    """The lines of a text (blank lines and code fences left out): the folded solution shows them side by side."""
    return [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("```")]


def solution_line_html(db, text: str) -> str:
    """The lines of a solution on one HTML line, a space and a ";" between them; formulas as MathML."""
    return '<span style="margin: 0 0.6em 0 0.1em">;</span>'.join(mathtext.html_line(db, line) for line in one_line(text))


def question_line_html(db, it: g.Item) -> str:
    """The folded card's first line: the question's title in bold, then its text (the title it starts with
    left out) on one line, a space between its lines; formulas as MathML."""
    text = it.text
    if it.title and text.startswith(it.title):
        text = text[len(it.title):].lstrip(". ").lstrip()
    body = " ".join(mathtext.html_line(db, line) for line in one_line(text))
    return (f"<b>{html.escape(it.title)}</b> " if it.title else "") + body


# the pen tool's handwriting (plan/10-tablet.md T3): the canvas at twice the scan resolution, the ink
# red and HAND_PEN_MM wide on the page (about a bold letter of the question text) with Bold, half without;
# the dialog's eraser wider
HAND_PX_PER_MM = 2 * PX_PER_MM


HAND_PEN_MM, HAND_ERASER_MM = 0.5, 2.5


ROW_MAX_MM = 100   # Grading, one row per answer area (blanks): images longer than this scaled down


def item_pages(item: g.Item) -> list[int]:
    """The pages with the item's answer space."""
    return sorted({b.page for b in CTX.layout.boxes if (b.question, b.part) == (item.question, item.part)
                   and b.kind in ("answer-area", "choice", "multichoice")})


def scanned(store, copy: int, item: g.Item) -> bool:
    """A page with the item's answer is scanned for this copy (read or not); always for an answer on
    a separate sheet (graded with the manual score, whatever was scanned)."""
    if item.separate:
        return True
    images = store.page_images()
    return any((copy, p) in images for p in item_pages(item))


def zero_overlay(view: View) -> str:
    """0 points: a written answer of one line struck through, of several lines (or answer pages)
    crossed out like a sketch; multiple choice (the bubbles, n = 0): only "0 points" written at
    the right."""
    w, h = view.w * PX_PER_MM, view.h * PX_PER_MM
    top = (view.y - view.sy) * PX_PER_MM   # the crop's top in the image shown
    stroke = 'stroke="#d00" stroke-width="6"'
    if view.n == 0:
        return (f'<text x="{w - 20}" y="{top + h / 2 + 18}" fill="#d00" font-size="50" font-weight="bold" '
                f'text-anchor="end">0 points</text>')
    if view.gaps:   # a fill the gaps: each gap struck through, as in the annotated PDF
        out = []
        for gap in view.gaps:
            (x0, y), (x1, _) = view.to_px(gap.x + CTX.layout.gap_pad_mm, gap.y + gap.h / 2), \
                view.to_px(gap.x + gap.w - CTX.layout.gap_pad_mm, 0)
            out.append(f'<line x1="{x0:.0f}" y1="{y:.0f}" x2="{x1:.0f}" y2="{y:.0f}" {stroke} />')
        return "".join(out)
    # a sketch, or a written answer of several lines (the crop has margins: one line is at most 1.5
    # lines tall, two lines at least 2.8)
    if view.sketch or view.h > 2 * LINE_GAP_MM:
        return f'<path d="M0,{top} L{w},{top + h} M0,{top + h} L{w},{top}" {stroke} />'
    return f'<line x1="0" y1="{top + h / 2:.0f}" x2="{w}" y2="{top + h / 2:.0f}" {stroke} />'   # one line: struck


TICK_GREEN = "#2e7d32"   # the corrector's tick on a gap (screen only)


def zigzag_y(y: float, h: float) -> float:
    """The page height (mm) of the middle of a gap's blue zigzag, under its text (the gap's top and height)."""
    return y + h - GAP_PAD_Y_MM + (6 + 2.5) / PX_PER_MM   # zigzag(): 6 px below, amplitude 5 px


def zigzag(view: View, gap: View) -> str:
    """A blue zigzag under the whole length of a gap, like a spelling checker's."""
    (x0, y), (x1, _) = view.to_px(gap.x + CTX.layout.gap_pad_mm, gap.y + gap.h - GAP_PAD_Y_MM), \
        view.to_px(gap.x + gap.w - CTX.layout.gap_pad_mm, 0)
    y += 6
    step, amp = 12, 5
    points = [(x0 + k * step, y + (amp if k % 2 else 0)) for k in range(int((x1 - x0) / step) + 1)]
    points.append((x1, y + (amp if len(points) % 2 == 0 else 0)))
    (bx0, by0), (bx1, by1) = view.to_px(gap.x, gap.y), view.to_px(gap.x + gap.w, gap.y + gap.h)
    box = ",".join(f"{v:.4f}" for v in (bx0 / (view.w * PX_PER_MM), by0 / (view.sh * PX_PER_MM),
                                       bx1 / (view.w * PX_PER_MM), by1 / (view.sh * PX_PER_MM)))
    # (class and data-box: the page's script thickens the line and shows a hand under the mouse)
    return (f'<polyline class="omr-zigzag" data-box="{box}" fill="none" stroke="{SCREEN_ONLY}" stroke-width="3" '
            f'stroke-linejoin="round" points="'
            + " ".join(f"{px:.0f},{py:.0f}" for px, py in points) + '" />')


def comment_px() -> float:
    """The inline comments' font size in the answer images' pixels (300 dpi): the setting's points x 300 / 72."""
    return settings.COMMENT_FONTS[CTX.settings["comment_font"]] * 300 / 72


def svg_overlay(view: View, marks: list, comments: list, hands: list = ()) -> str:
    """The answer's handwriting (under the rest), marks and comments, in the image's pixels."""
    out = []
    for h in hands:   # served by hand_route, cached by the browser: the PNG's checksum in the address,
        if h["page"] == view.page:   # as SQLite gives a deleted row's id to the next one
            hx, hy = view.to_px(h["x"], h["y"])
            out.append(f'<image href="/grade/handwriting/{h["id"]}.png?v={zlib.crc32(h["png"]):08x}" '
                       f'x="{hx:.1f}" y="{hy:.1f}" '
                       f'width="{h["w"] * PX_PER_MM:.1f}" height="{h["h"] * PX_PER_MM:.1f}" preserveAspectRatio="none" />')
    if any(m["kind"] == g.ZERO for m in marks):
        out.append(zero_overlay(view))
    else:
        for gap in view.gaps:   # a zigzag under a gap whose transcription differs from the solution
            if gap.n in view.wrong:
                out.append(zigzag(view, gap))
            elif gap.n in view.ticked:   # the corrector's tick, in place of the zigzag: on screen only
                cx, cy = view.to_px(gap.x + gap.w / 2, zigzag_y(gap.y, gap.h))
                d = 1.8 * PX_PER_MM
                out.append(f'<path d="M{cx - 0.8 * d:.0f},{cy:.0f} L{cx - 0.2 * d:.0f},{cy + 0.7 * d:.0f} '
                           f'L{cx + 0.9 * d:.0f},{cy - 0.8 * d:.0f}" fill="none" stroke="{TICK_GREEN}" stroke-width="8" '
                           'stroke-linecap="round" stroke-linejoin="round" />')
    ink = "#1565c0" if any(m["kind"] == g.MANUAL for m in marks) else "#d00"   # blue: shown, not counted
    for m in marks:
        if m["page"] != view.page or m["kind"] == g.ZERO:   # 0 points: drawn above, over the whole answer
            continue
        cx, cy = view.to_px(m["x"], m["y"])
        if not (0 <= cx <= view.w * PX_PER_MM and 0 <= cy <= view.sh * PX_PER_MM):
            continue
        if m["kind"] in ("X", "~") and m["x1"] is not None:   # a dragged mark: its thin dashed segment
            (ax, ay), (bx, by) = view.to_px(m["x1"], m["y1"]), view.to_px(m["x2"], m["y2"])
            style, thick = settings.ERROR_LINES[CTX.settings["error_line_style"]], CTX.settings["error_line_width"] * PX_PER_MM
            if style == "wave":
                pts = g.wave_points(ax, ay, bx, by, 2 * thick, 16 * thick)
                out.append(f'<polyline points="{" ".join(f"{px:.1f},{py:.1f}" for px, py in pts)}" fill="none" '
                           f'stroke="{ink}" stroke-width="{thick:.1f}" />')
            else:
                dash = f' stroke-dasharray="{10 * thick:.1f} {7 * thick:.1f}"' if style == "dashed" else ""
                out.append(f'<line x1="{ax:.1f}" y1="{ay:.1f}" x2="{bx:.1f}" y2="{by:.1f}" stroke="{ink}" '
                           f'stroke-width="{thick:.1f}"{dash} />')
        if m["kind"] == "X":
            d = 1.8 * PX_PER_MM
            out.append(f'<path d="M{cx - d},{cy - d} L{cx + d},{cy + d} M{cx - d},{cy + d} L{cx + d},{cy - d}" '
                       f'stroke="{ink}" stroke-width="7" />')
        elif m["kind"] == "~":
            out.append(f'<text x="{cx}" y="{cy + 20}" fill="{ink}" font-size="90" font-weight="bold" '
                       f'text-anchor="middle">~</text>')
        elif m["kind"] == g.MANUAL:   # the manual score, at the right end of the answer's first crop
            top = (view.y - view.sy) * PX_PER_MM
            label = f'{m["score"]:g}'
            right = view.w * PX_PER_MM - 20
            bx = right - 30 * len(label) - 34   # the bolt is drawn, not a glyph: fonts without ⚡ show nothing
            out.append(f'<rect x="{bx - 10}" y="{top - 4}" width="{right - bx + 20}" height="66" '
                       'fill="#ffeb3b" fill-opacity="0.5" />')   # a yellow box behind it, to see it at once
            out.append(f'<path d="M{bx + 16},{top + 8} L{bx},{top + 32} L{bx + 12},{top + 32} L{bx + 6},{top + 56} '
                       f'L{bx + 26},{top + 26} L{bx + 13},{top + 26} Z" fill="#1565c0" stroke="#fff" '
                       f'stroke-width="4" paint-order="stroke" stroke-linejoin="round" />')
            out.append(f'<text x="{right}" y="{top + 50}" text-anchor="end" fill="#1565c0" '
                       f'font-size="50" font-weight="bold" stroke="#fff" stroke-width="6" paint-order="stroke">{label}</text>')
    # numbered as in the annotated PDF: one sequence in the copy, in reading order (page, top to bottom)
    numbered = [c for c in comments if c["mode"] == "numbered"]
    number = g.comment_numbers(db(), numbered[0]["copy"]) if numbered else {}
    for c in comments:
        if c["page"] != view.page:
            continue
        cx, cy = view.to_px(c["x"], c["y"])
        # (the overlay gets no mouse events, so no hover text: clicks must reach the image to edit or erase)
        lines = g.wrap_comment(c["text"], CTX.settings["comment_wrap"])   # its own breaks, wrapped at the setting
        size = comment_px()   # the comment font (Settings, in pt of the printed page) in the image's pixels
        text = f'font-size="{size:.1f}" fill="#b45309" stroke="#fff" stroke-width="6" paint-order="stroke"'

        def block(x: float, y: float) -> str:   # the lines from (x, y), the first one's baseline
            rows = "".join(f'<tspan x="{x}" dy="{0 if i == 0 else size * 1.133:.1f}">{html.escape(line) or "&#160;"}</tspan>'
                           for i, line in enumerate(lines))
            return f'<text x="{x}" y="{y}" {text}>{rows}</text>'
        if c["mode"] == "numbered":   # its number, the start of the comment beside it
            out.append(f'<circle cx="{cx}" cy="{cy}" r="22" fill="#f90" stroke="#d00" stroke-width="3" />'
                       f'<text x="{cx}" y="{cy + 11}" font-size="32" text-anchor="middle" fill="#000">{number[c["id"]]}</text>'
                       + block(cx + 32, cy + 10))
        else:   # inline: the text alone, from where it was placed (its top left, as in the PDF)
            out.append(block(cx, cy + 26)
                       + f'<g transform="translate({cx},{cy})"><path d="{PIN_PATH}" fill="{SCREEN_ONLY}" stroke="#fff" stroke-width="2" />'
                         '<circle cy="-25" r="4" fill="#fff" /></g>')
    return "".join(out)


@app.get("/manifest.webmanifest")
def manifest_route():
    """The tablet's home-screen entry (Add to Home Screen): name, start page, colours, icons."""
    return Response(json.dumps(tablet.MANIFEST), media_type="application/manifest+json")


@app.get("/icon-192.png")
@app.get("/icon-512.png")
@app.get("/apple-touch-icon.png")
def icon_route(request: Request):
    """The app's blue icon: 192 and 512 pixels for the manifest, 180 for the Apple home screen."""
    name = request.url.path
    size = 512 if "512" in name else 192 if "192" in name else 180
    return Response(icon_cached(size), media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})


@functools.lru_cache(maxsize=4)
def icon_cached(size: int) -> bytes:
    return tablet.icon_png(size)


@app.get("/grade/handwriting/{hand_id}.png")
def hand_route(hand_id: int):
    """A handwriting's PNG (svg_overlay), cached: its address carries the PNG's checksum."""
    png = g.handwriting_png(db(), hand_id) if has_work() else None
    if png is None:
        raise HTTPException(404, f"no handwriting {hand_id}")
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=31536000, immutable"})


def bookmark_button(copy: int, it: g.Item, props: str, mark: str) -> ui.button:
    """The bookmark toggle of an answer (the bookmarks PDF of Export), icon only: filled when bookmarked."""
    tips = {True: "Bookmarked: it is in the bookmarks PDF of Export. Click to remove",
            False: "Bookmark this answer: it goes in the bookmarks PDF of Export"}
    marked = g.is_bookmarked(db(), copy, it)

    def toggle() -> None:
        on = not g.is_bookmarked(db(), copy, it)
        g.set_bookmark(db(), copy, it, on)
        button.props(remove="outline unelevated")
        button.props("icon=bookmark unelevated color=primary" if on else "icon=bookmark_border outline color=grey-8")
        tip.set_text(tips[on])
    button = ui.button(icon="bookmark" if marked else "bookmark_border", on_click=toggle) \
        .props(("unelevated color=primary" if marked else "outline color=grey-8") + " " + props).mark(mark)
    with button:
        tip = ui.tooltip(tips[marked])
    return button


def zero_button(zero: bool, manual: bool, props: str, label: str, mark: str, on_click: Callable[[], None]) -> ui.button:
    """The 0 points button of an answer (Grading and Compare): red and pressed when on, disabled under a
    manual score. The caller redraws, so it only reports the click."""
    return ui.button(label, icon="block", on_click=on_click) \
        .props(("unelevated color=negative" if zero else "outline color=grey-8") + " " + props
               + (" disable" if manual else "")) \
        .classes("omr-resp").mark(mark).tooltip("No points for this answer: struck through (0)")


@app.get("/grade/copy/{copy}.pdf")
def copy_pdf_route(copy: int):
    """The whole copy as scanned, every page, in the browser (Grading on a tablet: the open button;
    the PC opens the same PDF in its viewer, ident_page.open_copy)."""
    pdf = g.copy_pdf(db(), copy, CTX.work / "gui" / "pages" / f"c{copy:03d}-all.pdf") if has_work() else None
    if pdf is None:
        raise HTTPException(404, f"copy {copy} wasn't scanned")
    return FileResponse(pdf, media_type="application/pdf")


# the grading page's styles (added by grade_page, each where it was)
# the answer header: on one line (scrolling sideways if needed), on a tablet wrapping
# the tools in groups, a space before each: on the tablet X ~ stamp, comment, pen, erase (no line); on the PC each its own, a line between
# (the buttons' order in TOUCH_TOOLS, and in TOOLS on a computer)
TOOL_GROUPS_CSS = """.omr-groups-touch .q-btn:nth-child(4), .omr-groups-touch .q-btn:nth-child(5),
                  .omr-groups-touch .q-btn:nth-child(6), .omr-groups-pc .q-btn:nth-child(2),
                  .omr-groups-pc .q-btn:nth-child(3), .omr-groups-pc .q-btn:nth-child(4),
                  .omr-groups-pc .q-btn:nth-child(5), .omr-sep { margin-left: 18px; }
                  /* a thin vertical line in the middle of each gap between the groups (PC only; the tablet: the gap alone) */
                  .omr-groups-pc .q-btn:nth-child(2)::after,
                  .omr-groups-pc .q-btn:nth-child(3)::after, .omr-groups-pc .q-btn:nth-child(4)::after,
                  .omr-groups-pc .q-btn:nth-child(5)::after { content: ''; position: absolute; left: -9px; top: 20%;
                      height: 60%; width: 1px; background: #bdbdbd; pointer-events: none; }"""
# a tablet (or its preview): no hover on a tablet, a tooltip would stay after a tap;
# no pinch zoom and no pull-to-refresh on the page (two fingers change the item; zoom: its dialog);
# no minimum width (theme.min_window, the PC's 1303 px): the tablet's page is laid out for its own screen
TOUCH_CSS = """html, body { touch-action: pan-x pan-y; overscroll-behavior-y: none; min-width: 0 !important; }
                      .omr-answer-image { touch-action: pan-x pan-y; }
                      .q-toggle__inner, .q-btn-toggle .q-btn { min-height: 44px; }
                      .q-tooltip { display: none !important; }
                      .omr-tools { gap: 8px; box-shadow: none; }
                      .omr-tools .q-btn { border-radius: 4px !important; box-shadow: 0 1px 3px rgba(0,0,0,.25); }"""
# dragging an error marker over an answer (X and ~ tools) must not select the image: no blue selection
NO_SELECT_CSS = (".omr-answer-image, .omr-answer-image * { user-select: none; -webkit-user-select: none; "
                 "-webkit-user-drag: none; }")
# the answer header never squeezed: nothing shrinks or wraps, the page scrolls sideways instead
ANSWER_HEAD_CSS = """.omr-answer-head { min-width: max-content; }
                  .omr-answer-head > * { flex-shrink: 0; white-space: nowrap; }"""
# the status grid (status_grid, the minimap)
GRID_CSS = """.omr-grid { --omr-cell: 18px; display: grid; gap: 2px; align-items: center; font-size: 11px; color: #555; }
                  .omr-grid .omr-cell { width: var(--omr-cell); height: var(--omr-cell); border-radius: 2px; cursor: pointer;
                                        display: flex; align-items: center; justify-content: center;
                                        color: #fff; font-size: 12px; line-height: 1; }   /* the bookmark star */
                  .omr-grid .omr-row { text-align: right; padding-right: 4px; white-space: nowrap; }
                  .omr-grid .omr-col { text-align: center; }
                  .omr-grid .omr-cell.omr-here { outline: 3px solid #1565c0; outline-offset: 1px; }
                  .omr-minimap .omr-grid { --omr-cell: 10px; font-size: 8px; gap: 1px; }
                  .omr-minimap .omr-grid .omr-cell { font-size: 8px; }"""
# the bar that stays under the header while the answer scrolls: item, progress, tools; then
# the answer header (its top: the header's height, set in the browser)
STICKY_CSS = ".omr-sticky { position: sticky; top: var(--omr-header, 56px); z-index: 10; }"
# the question and solution card's header: a lighter hover and focus shade than Quasar's (too close to the page grey)
INFO_HOVER_CSS = (".omr-info .q-item:hover > .q-focus-helper, .omr-info .q-item.q-manual-focusable--focused > .q-focus-helper"
                  " { opacity: 0.02 !important; }")
# the highlighted transcription (CodeMirror): as tall as its text, like the box it replaces
TRANSCRIPTION_CSS = (".omr-trans.nicegui-codemirror, .omr-trans .cm-editor { height: auto !important; }"
                     ".omr-trans .cm-editor { background: #ffffff; border: 1px solid #c2c2c2; border-radius: 4px; }"
                     ".omr-trans .cm-content { font-size: 0.875rem; }"
                     ".omr-trans-tall .cm-editor { min-height: 12rem; max-height: 40vh; }")
# buttons that lose their text (icon only, their tooltip says what they are) when the answer header does not fit
# the sticky bar (the Process panel, the page's maximum width, a long label): the browser measures it and puts
# the class `omr-compact` on the bar (it remembers the width the header had with its labels, to bring them
# back once the bar is that wide again). Inside `@layer overrides`: NiceGUI puts Quasar's `!important` rules,
# `.block { display: block !important }`, in a later layer, and among important declarations an earlier layer
# wins, an unlayered one loses. (No window-width rule: the window's minimum width, MIN_WINDOW_PX, is wider.)
# and when even the icons do not fit: the header wraps between its three parts (class `omr-wrap`)
COMPACT_CSS = ("@layer overrides { .omr-bar.omr-compact .omr-resp .q-btn__content > span.block "
               "{ display: none !important; } .omr-bar.omr-compact .omr-resp .q-icon.on-left { margin-right: 0; } "
               ".omr-bar.omr-wrap .omr-answer-head { min-width: 0 !important; flex-wrap: wrap !important; "
               "row-gap: 4px; } }")

# the grading page's scripts (run by grade_page, each where it was)
# on connecting: the header's height as --omr-header (STICKY_CSS), and the answer header's fit to the bar (COMPACT_CSS)
FIT_SCRIPT = """const h = document.querySelector('.q-header');
      if (h) new ResizeObserver(() => document.documentElement.style.setProperty('--omr-header',
        h.offsetHeight + 'px')).observe(h);
      const bar = document.querySelector('.omr-bar');
      if (bar) {
        let queued = false;
        const fit = () => {
          queued = false;
          const head = bar.querySelector('.omr-answer-head');
          if (!head) return;
          // three states: labels and icons; icons only (omr-compact); icons only and wrapped (omr-wrap). The
          // header grows to its content, so it is wider than the room when it does not fit; each step remembers
          // the width it needed, to go back once the bar is that wide again
          const compact = bar.classList.contains('omr-compact');
          const wrapped = bar.classList.contains('omr-wrap');
          const room = bar.clientWidth - 16;   // the bar's inner width (px-2)
          const wide = head.offsetWidth > room + 1;
          let changed = true;
          if (!compact && wide) {
            bar.dataset.full = head.offsetWidth;
            bar.classList.add('omr-compact');
          } else if (compact && !wrapped && wide) {
            bar.dataset.compactFull = head.offsetWidth;
            bar.classList.add('omr-wrap');
          } else if (wrapped && room >= Number(bar.dataset.compactFull || 0)) {
            bar.classList.remove('omr-wrap');
          } else if (compact && !wrapped && room >= Number(bar.dataset.full || 0)) {
            bar.classList.remove('omr-compact');
          } else {
            changed = false;
          }
          if (changed) later();   // look again with the new state
        };
        const later = () => { if (!queued) { queued = true; requestAnimationFrame(fit); } };
        new ResizeObserver(later).observe(bar);
        new MutationObserver(later).observe(bar, {childList: true, subtree: true});
        later();
      }"""
# a click on the page's background (not on a control or an answer): the event omr_background (no_tool)
BACKGROUND_SCRIPT = """<script>document.addEventListener('click', e => {
      if (e.target.closest && !e.target.closest('button, input, textarea, select, a, label, img, canvas, svg, '
          + '.q-btn, .q-field, .q-toggle, .q-checkbox, .q-item, .q-tab, .q-slider, .q-menu, .q-dialog, .q-expansion-item, '
          + '.q-tooltip, .omr-answer-image, [role=button]'))
        emitEvent('omr_background');
    });</script>"""
# on the tablet: two fingers swiping sideways change the answer (left: the next one), up or
# down the item (up: the next one); one finger scrolls; not the pen (kept for marks and
# handwriting); a tap still places a mark. Touch events for the movement (pointer
# events are cancelled when the browser pans), the last pointerdown for finger or pen (iPad:
# touchType too); not in a dialog (the zoom dialog pinches) or a text box. The event omr_swipe (swipe)
SWIPE_SCRIPT = """<script>
        (() => {
          let kind = 'touch', start = null;
          const mid = ts => ({x: (ts[0].clientX + ts[1].clientX) / 2, y: (ts[0].clientY + ts[1].clientY) / 2,
                              gap: Math.hypot(ts[0].clientX - ts[1].clientX, ts[0].clientY - ts[1].clientY)});
          const here = e => !e.target.closest('.q-dialog, textarea, input, .q-footer, .q-header')
                            && e.target.closest('.q-page');
          document.addEventListener('pointerdown', e => { kind = e.pointerType; }, true);
          document.addEventListener('gesturestart', e => { if (here(e)) e.preventDefault(); });   // Safari's pinch
          document.addEventListener('touchstart', e => {
            const t = e.touches[0];
            if (!here(e) || kind != 'touch' || t.touchType == 'stylus' || e.touches.length > 2) { start = null; return; }
            start = e.touches.length == 2 ? {...mid(e.touches), time: Date.now()} : null;
          }, {passive: true});
          document.addEventListener('touchmove', e => {   // two fingers: neither scroll nor zoom the page
            if (start && e.touches.length == 2) { start.last = mid(e.touches); e.preventDefault(); }
          }, {passive: false});
          document.addEventListener('touchend', e => {
            if (!start || Date.now() - start.time > 800) { start = null; return; }
            if (start.last && Math.abs(start.last.gap - start.gap) < 0.3 * start.gap) {   // not a pinch
              const dx = start.last.x - start.x, dy = start.last.y - start.y;
              if (Math.abs(dx) > 80 && Math.abs(dx) > 2 * Math.abs(dy)) emitEvent('omr_swipe', dx < 0 ? 'left' : 'right');
              else if (Math.abs(dy) > 80 && Math.abs(dy) > 2 * Math.abs(dx)) emitEvent('omr_swipe', dy < 0 ? 'up' : 'down');
            }
            start = null;
          }, {passive: true});
        })();
        </script>"""
# ↑/↓ change the question and Home / End the copy here: they must not also scroll the page (except in a text box);
# buttons don't keep the focus after a click
KEYS_SCRIPT = """<script>document.addEventListener('keydown', e => {
      if (['ArrowUp', 'ArrowDown', 'Home', 'End', 'Backspace'].includes(e.key) && !e.ctrlKey && !e.metaKey && !e.altKey
          && !['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target.tagName) && !e.target.isContentEditable)
        e.preventDefault();
    });
    // a clicked button gives the focus back, so the shortcuts work at once (they skip focused buttons)
    document.addEventListener('click', e => {
      const b = e.target.closest('button');
      if (b) setTimeout(() => b.blur(), 0);
    });</script>"""


def ghost_script(state: dict) -> str:
    """X, ~ and a comment ("text") previewed at half opacity under a hovering mouse or stylus (a finger
    doesn't hover), as large as the mark will be: svg_overlay's shapes, in the image's own pixels (PX_PER_MM) scaled
    to the image as shown. Built with the page: the tool open (`state["tool"]`) and the comments' size now."""
    return f"""<script>
    (() => {{
      window.omrTool = '{state["tool"]}';
      const ghost = document.createElement('div');
      ghost.style.cssText = 'position: fixed; pointer-events: none; opacity: 0.5; display: none; z-index: 9000';
      document.addEventListener('DOMContentLoaded', () => document.body.appendChild(ghost));
      const d = {1.8 * PX_PER_MM:.1f}, shapes = {{
        'X': `<path d="M${{-d}},${{-d}} L${{d}},${{d}} M${{-d}},${{d}} L${{d}},${{-d}}" stroke="#d00" stroke-width="7" />`,
        '~': '<text x="0" y="20" fill="#d00" font-size="90" font-weight="bold" text-anchor="middle">~</text>',
        // the eraser: the disk within which it takes a mark or a comment
        'erase': `<circle r="{ERASE_RADIUS_MM * PX_PER_MM:.1f}" fill="{SCREEN_ONLY}" fill-opacity="0.5" stroke="{SCREEN_ONLY}" stroke-width="2" />`,
        // a comment: where its text will start (an inline one's top left); the text a Place button sent, if any
        'comment': () => {{
          const pin = '<path d="{PIN_PATH}" fill="{SCREEN_ONLY}" stroke="#fff" stroke-width="2" /><circle cy="-25" r="4" fill="#fff" />';
          const lines = window.omrGhostText || ['text'], esc = t => t.replace(/&/g, '&amp;').replace(/</g, '&lt;');
          return pin + '<text y="26" font-size="{comment_px():.1f}" fill="#b45309" stroke="#fff" stroke-width="6" paint-order="stroke">'
            + lines.map((t, i) => `<tspan x="0" dy="${{i ? {comment_px() * 1.133:.1f} : 0}}">${{esc(t) || '&#160;'}}</tspan>`).join('') + '</text>';
        }},
        // a note: its number in an orange disk
        'note': '<circle r="22" fill="#f90" stroke="#d00" stroke-width="3" /><text y="11" font-size="32" text-anchor="middle">n</text>'}};
      // a gap with a blue zigzag under the mouse: the line thicker and a hand (a click opens the X / ~ / rubber bar,
      // whatever the tool), no preview of the tool
      const overGap = e => {{
        const box = e.target.closest && e.target.closest('.omr-answer-image');
        let hit = false;
        if (box) {{
          const r = box.getBoundingClientRect(), fx = (e.clientX - r.left) / r.width, fy = (e.clientY - r.top) / r.height;
          box.querySelectorAll('.omr-zigzag').forEach(z => {{
            const [x0, y0, x1, y1] = z.dataset.box.split(',').map(Number);
            const on = fx >= x0 && fx <= x1 && fy >= y0 && fy <= y1;
            z.setAttribute('stroke-width', on ? 8 : 3);
            hit = hit || on;
          }});
          box.style.cursor = hit ? 'pointer' : '';
        }} else {{
          document.querySelectorAll('.omr-zigzag').forEach(z => z.setAttribute('stroke-width', 3));
        }}
        return hit;
      }};
      // X or ~ with Shift held: the mark and, beside it, the comment the click will also open (use_tool)
      const withComment = {{x: {MARK_COMMENT_DX_MM * PX_PER_MM:.1f}, y: {-MARK_COMMENT_DY_MM * PX_PER_MM:.1f}}};
      const show = (e, shift) => {{
        const hit = overGap(e);
        const area = !hit && e.pointerType != 'touch' && e.buttons == 0 && shapes[window.omrTool]
                     && e.target.closest && e.target.closest('.omr-answer-image');
        const img = area && area.querySelector('img');
        if (!img || !img.naturalWidth) {{ ghost.style.display = 'none'; return; }}
        const k = area.getBoundingClientRect().width / img.naturalWidth, half = 100 * k;
        const shape = shapes[window.omrTool];
        let drawn = typeof shape == 'function' ? shape() : shape;
        if (shift && ['X', '~'].includes(window.omrTool))
          drawn += `<g transform="translate(${{withComment.x}}, ${{withComment.y}})">${{shapes.comment()}}</g>`;
        ghost.innerHTML = `<svg width="${{2 * half}}" height="${{2 * half}}" viewBox="-100 -100 200 200" style="overflow: visible">${{drawn}}</svg>`;
        Object.assign(ghost.style, {{display: 'block', left: (e.clientX - half) + 'px', top: (e.clientY - half) + 'px'}});
      }};
      let lastMove = null;
      document.addEventListener('pointermove', e => {{ lastMove = e; show(e, e.shiftKey); }});
      // Shift pressed or released without the mouse moving: the preview changes at once
      for (const type of ['keydown', 'keyup'])
        document.addEventListener(type, e => {{ if (e.key == 'Shift' && lastMove) show(lastMove, e.type == 'keydown'); }});
      document.addEventListener('pointerleave', () => {{ ghost.style.display = 'none'; }});
      // X and ~: a press on an answer, a move of at least DRAG_MM and a release trace a dashed segment. The browser
      // alone decides tap or drag, so the preview and the mark always agree: a drag is sent as one event, omr_drag
      // (its ends as shares of the image, held inside it: a release outside counts), and the click that follows it is
      // swallowed; a tap stays a click. Not a finger (it scrolls). The preview (an overlay on the screen, not the
      // SVG) stays until the mark is drawn on the image
      const drag = document.createElement('div');
      drag.style.cssText = 'position: fixed; inset: 0; pointer-events: none; display: none; z-index: 9000';
      drag.innerHTML = '<svg width="100%" height="100%"><line stroke="#d00" stroke-width="2" stroke-dasharray="7 5" /></svg>';
      document.addEventListener('DOMContentLoaded', () => document.body.appendChild(drag));
      let from = null, swallow = false, gesture = 0;
      const hide = () => {{ drag.style.display = 'none'; }};
      // the pointer's place, held inside the image
      const within = (e, r) => [Math.min(Math.max(e.clientX, r.left), r.right), Math.min(Math.max(e.clientY, r.top), r.bottom)];
      document.addEventListener('pointerdown', e => {{
        from = null; swallow = false; gesture++; hide();
        if (!['X', '~'].includes(window.omrTool) || !e.isPrimary || e.button != 0 || e.pointerType == 'touch') return;
        const box = e.target.closest && e.target.closest('.omr-answer-image[data-stamp]');
        const img = box && box.querySelector('img');
        if (!img || !img.naturalWidth) return;
        const r = img.getBoundingClientRect();
        from = {{box, img, id: e.pointerId, at: within(e, r), moved: false,
                 min: {DRAG_MM * PX_PER_MM:.1f} * r.width / img.naturalWidth}};
      }});
      document.addEventListener('pointermove', e => {{
        if (!from || e.pointerId != from.id) return;
        const to = within(e, from.img.getBoundingClientRect());
        if (!from.moved && Math.hypot(to[0] - from.at[0], to[1] - from.at[1]) < from.min) return;
        from.moved = true;
        ghost.style.display = 'none';   // no mark preview while a segment is drawn
        const line = drag.querySelector('line');
        line.setAttribute('x1', from.at[0]); line.setAttribute('y1', from.at[1]);
        line.setAttribute('x2', to[0]); line.setAttribute('y2', to[1]);
        drag.style.display = 'block';
      }});
      document.addEventListener('pointerup', e => {{
        if (!from || e.pointerId != from.id) return;
        const {{box, img, at, min}} = from, r = img.getBoundingClientRect(), to = within(e, r);
        from = null;
        if (Math.hypot(to[0] - at[0], to[1] - at[1]) < min) {{ hide(); return; }}   // a tap: its click places the mark
        swallow = true;
        emitEvent('omr_drag', {{key: +box.dataset.stamp, x0: (at[0] - r.left) / r.width, y0: (at[1] - r.top) / r.height,
                               x1: (to[0] - r.left) / r.width, y1: (to[1] - r.top) / r.height}});
        // until the image changes (the mark drawn) or goes (the answer rebuilt), 2 s at most
        const before = box.innerHTML, mine = gesture, start = Date.now();
        const wait = () => {{
          if (mine != gesture) return;   // a new press: its own preview
          if (!box.isConnected || box.innerHTML != before || Date.now() - start > 2000) hide();
          else requestAnimationFrame(wait);
        }};
        wait();
      }});
      document.addEventListener('pointercancel', () => {{ from = null; hide(); }});
      // (on the way down to the image, so its own click listeners don't see it)
      document.addEventListener('click', e => {{
        if (swallow && e.target.closest && e.target.closest('.omr-answer-image')) {{ e.stopPropagation(); e.preventDefault(); }}
        swallow = false;
      }}, true);
    }})();
    </script>"""


def stamp_script() -> str:
    """The Stamp pen: the stylus writes on an answer image; its strokes show in red and each one is
    erased when it is too old (the setting stamp_delay after it ended). Strokes less than that
    apart on the same image make one writing; that long after the last one a lone stroke is sent (a second stroke
    sends the writing after 0.2 s) (stroke count, centre and size as shares of the image: the event omr_stamp).
    Fingers are untouched. Built with the page: the setting's delay now."""
    return f"""<script>
        (() => {{
          const GAP = {round(settings.STAMP_DELAY[CTX.settings['stamp_delay']] * 1000)}, FADE = GAP;
          const cv = document.createElement('canvas');
          // 100%, the viewport as it is now (not 100vw / 100vh: on a tablet 100vh is the height without the browser's
          // address bar); a width and height are needed: inset 0 doesn't stretch a canvas (it keeps 300 x 150)
          cv.style.cssText = 'position: fixed; left: 0; top: 0; width: 100%; height: 100%; pointer-events: none; z-index: 9000';
          document.addEventListener('DOMContentLoaded', () => document.body.appendChild(cv));
          let strokes = [], group = null, timer = null, cur = null, raf = null;
          const target = e => window.omrTool == 'stamp' && e.pointerType == 'pen' && e.target.closest
                              && e.target.closest('.omr-answer-image[data-stamp]');
          // a pen's touch on an image doesn't scroll the page (fingers do)
          document.addEventListener('touchstart', e => {{
            if (window.omrTool == 'stamp' && window.omrPointer == 'pen' && e.target.closest
                && e.target.closest('.omr-answer-image[data-stamp]')) e.preventDefault();
          }}, {{passive: false}});
          const paint = () => {{
            // the canvas's pixels = its box on the screen, and the pen's points (clientX, clientY) taken from where
            // the box really is: no stretch and no shift, whatever the browser's bars do
            // (resized only when its size changes: a full-screen canvas reallocated at every frame crashes a tablet's tab)
            const r = cv.getBoundingClientRect(), w = Math.round(r.width), h = Math.round(r.height);
            if (cv.width != w || cv.height != h) {{ cv.width = w; cv.height = h; }}
            const c = cv.getContext('2d'), now = Date.now();
            c.setTransform(1, 0, 0, 1, 0, 0); c.clearRect(0, 0, w, h);
            c.setTransform(1, 0, 0, 1, -r.left, -r.top);
            strokes = strokes.filter(s => !s.end || now - s.end < FADE);
            c.lineCap = c.lineJoin = 'round'; c.strokeStyle = '#d00000'; c.lineWidth = 4;
            for (const s of strokes) {{
              c.beginPath(); s.pts.forEach((p, i) => i ? c.lineTo(...p) : c.moveTo(...p)); c.stroke();
            }}
            raf = strokes.length ? requestAnimationFrame(paint) : null;
          }};
          const kick = () => {{ if (!raf) raf = requestAnimationFrame(paint); }};
          document.addEventListener('pointerdown', e => {{
            window.omrPointer = e.pointerType;
            const el = target(e); if (!el) return;
            e.preventDefault(); clearTimeout(timer);
            if (!group || group.el != el) group = {{el, n: 0, x0: 1e9, y0: 1e9, x1: -1e9, y1: -1e9}};
            cur = {{pts: [[e.clientX, e.clientY]]}}; strokes.push(cur); group.n++; kick();
          }}, true);
          document.addEventListener('pointermove', e => {{
            if (!cur || e.pointerType != 'pen') return;
            for (const c of (e.getCoalescedEvents ? e.getCoalescedEvents() : [e])) cur.pts.push([c.clientX, c.clientY]);
          }});
          const up = e => {{
            if (!cur || e.pointerType != 'pen') return;
            cur.end = Date.now();
            for (const [x, y] of cur.pts) {{
              group.x0 = Math.min(group.x0, x); group.x1 = Math.max(group.x1, x);
              group.y0 = Math.min(group.y0, y); group.y1 = Math.max(group.y1, y);
            }}
            cur = null;
            const g = group;
            const send = () => {{
              group = null;
              strokes = []; kick();   // the writing is replaced by the mark: its strokes go now
              const r = g.el.getBoundingClientRect();
              emitEvent('omr_stamp', {{key: +g.el.dataset.stamp, n: g.n,
                cx: ((g.x0 + g.x1) / 2 - r.left) / r.width, cy: ((g.y0 + g.y1) / 2 - r.top) / r.height,
                w: (g.x1 - g.x0) / r.width, h: (g.y1 - g.y0) / r.height}});
            }};
            // a tap (one stroke, a dot) inside a gap with a blue zigzag: its bar at once (stamped), as a tap of the other tools
            const r = g.el.getBoundingClientRect(), fx = (g.x0 - r.left) / r.width, fy = (g.y0 - r.top) / r.height;
            if (g.n == 1 && g.x1 - g.x0 < 10 && g.y1 - g.y0 < 10 && [...g.el.querySelectorAll('.omr-zigzag')].some(z => {{
                  const [x0, y0, x1, y1] = z.dataset.box.split(',').map(Number);
                  return fx >= x0 && fx <= x1 && fy >= y0 && fy <= y1; }})) {{
              clearTimeout(timer); send(); return;
            }}
            timer = setTimeout(send, g.n >= 2 ? 200 : GAP);   // a second stroke: an X, after a short pause to see the strokes
          }};
          document.addEventListener('pointerup', up); document.addEventListener('pointercancel', up);
        }})();
        </script>"""


def live_comment(copy: int, it: g.Item, view: View, x: float, y: float, host, existing=None,
                 redraw_always: bool = False, *, mode: str, redraw: Callable[[int], None]) -> None:
    """An inline comment written on the image, like a text area on a slide: a box at the click
    (the comment's place for an existing one), Enter or leaving it saves, Escape cancels. A
    comment sent by the box beside the Auto comment doesn't come here (use_tool puts it as it is).
    `redraw_always`: the answer is drawn again when the box closes, even cancelled (a mark was placed
    with it, Shift+tap)."""
    if existing:
        x, y = existing["x"], existing["y"]
    px, py = view.to_px(x, y)
    left = min(max(100 * px / (view.w * PX_PER_MM), 0), 100)   # the box keeps its width and may run over the image's edge
    top = min(max(100 * py / (view.sh * PX_PER_MM), 0), 95)
    origin = {"text": existing["text"] if existing and existing["text"] in RECENT_COMMENTS else None}
    menu_open: list = []   # while the list of used comments is open, leaving the box doesn't save
    # on a tablet the box is a dialog in the middle of the page (the soft keyboard would hide a box on the image)
    dialog = None
    with host:
        if mode:
            dialog = ui.dialog()
            with dialog, ui.card().classes("w-[36rem] max-w-full gap-2") as holder:
                ui.label("Inline comment").classes("font-bold")
        else:
            holder = host
        with holder:
            # (on the image the box and the matching comments below it are one element at the click)
            wrap = holder if mode else ui.element("div").classes("absolute").style(
                f"left: {left:.2f}%; top: {top:.2f}%; z-index: 20; width: 22rem")
            with wrap:
                box = ui.textarea(value=existing["text"] if existing else "", placeholder="Comment") \
                    .props("dense outlined autofocus autogrow" + ("" if mode else " bg-color=white")) \
                    .classes("w-full").mark("live-comment")
                # the comments already used that match what is typed (every word, anywhere), to pick by a click
                hints = ui.column().classes("w-full gap-0 bg-white shadow-2 rounded-borders").mark("live-comment-hints")
                hints.set_visibility(False)
            if RECENT_COMMENTS:   # a combo box: the box and, at its right, the comments already used
                with box.add_slot("append"):
                    ui.button(icon="arrow_drop_down").props("flat dense round").mark("live-comment-list") \
                        .on("pointerdown", lambda: menu_open.append(1))
                    with ui.menu().on("hide", lambda: (menu_open.clear(), None if finished else box.run_method("focus"))):
                        for used in RECENT_COMMENTS[:30]:
                            ui.menu_item(used.replace("\n", " ⏎ ")[:80], on_click=lambda used=used: pick(used)) \
                                .mark("live-comment-used")
            if mode:
                with ui.row().classes("w-full items-center"):
                    ui.space()
                    ui.button("Cancel", on_click=lambda: finish(False)).props("flat")
                    ui.button("Save", on_click=lambda: finish(True)).props("color=primary").mark("live-comment-save")

    def pick(used: str) -> None:
        box.set_value(used)
        origin["text"] = used   # edited and saved, it updates this remembered comment

    def choose(used: str) -> None:   # a click on a matching comment: it fills the box, which keeps the focus
        pick(used)
        menu_open.clear()
        box.run_method("focus")

    matches: list[str] = []   # the comments listed below the box, and the one chosen with the arrows (-1: none)
    chosen = {"i": -1}

    def show_hints() -> None:
        hints.clear()
        hints.set_visibility(bool(matches))
        with hints:
            for k, used in enumerate(matches):
                ui.label(used.replace("\n", " ⏎ ")[:80]).classes(
                    "w-full px-2 py-1 text-sm cursor-pointer hover:bg-grey-3"
                    + (" bg-blue-1" if k == chosen["i"] else "")).mark("live-comment-hint") \
                    .on("pointerdown", lambda: menu_open.append(1)).on("click", lambda used=used: choose(used))

    def update_hints(e=None) -> None:
        """Up to 6 of the comments already used with every typed word in them (any case), below the box."""
        typed = (box.value or "").strip()
        words = typed.lower().split()
        matches[:] = [u for u in RECENT_COMMENTS if len(typed) >= 2 and u != typed
                      and all(w in u.lower() for w in words)][:6]
        chosen["i"] = -1
        show_hints()
    box.on_value_change(update_hints)

    def navigate(e) -> None:
        """Down / up move through the matches, Tab takes the chosen one (the first if none is)."""
        key = e.args if isinstance(e.args, str) else ""
        if not matches:
            return
        if key == "Tab":
            choose(matches[max(chosen["i"], 0)])
        else:
            chosen["i"] = (chosen["i"] + (1 if key == "ArrowDown" else -1)) % len(matches)
            show_hints()

    def enter() -> None:   # Enter takes the match chosen with the arrows, else saves the comment
        if matches and chosen["i"] >= 0:
            choose(matches[chosen["i"]])
        else:
            finish(True)
    finished = []

    def finish(save: bool) -> None:
        if finished:
            return
        finished.append(True)
        text = (box.value or "").strip()
        if dialog:
            dialog.close()
        (box if mode else wrap).delete()   # on the image: the box with its matches
        if not (save and text):
            if redraw_always:
                redraw(copy)
            return
        g.remember_comment(RECENT_COMMENTS, text, origin["text"])
        if existing:
            g.update_comment(db(), existing["id"], text, existing["mode"])
        else:
            g.add_comment(db(), copy, it, view.page, x, y, text, "inline",
                          save=False)
        redraw(copy)
    # Enter saves, Shift+Enter starts a new line
    box.on("keydown.enter", enter,
           js_handler="(e) => { if (!e.shiftKey) { e.preventDefault(); emit(); } }")
    # Down, Up and Tab act only while matches are listed (the list has children): else they keep their usual use
    box.on("keydown", navigate, js_handler=f"""(e) => {{
            const list = document.getElementById('c{hints.id}');
            if (list && list.children.length && !e.shiftKey && ['ArrowDown', 'ArrowUp', 'Tab'].includes(e.key)) {{
              e.preventDefault(); emit(e.key); }} }}""")
    box.on("keydown.escape", lambda: finish(False))
    if dialog:
        dialog.on("hide", lambda: finish(False))   # dismissed outside: cancelled
        dialog.open()
    else:
        box.on("blur", lambda: None if menu_open else finish(True))


def saved_comment_select(it: g.Item, box) -> None:
    """The item's saved comments ("Add and save"), most used first: picking one writes it into `box`.
    Each exam starts with none (they live in its store)."""
    library = g.comment_library(db(), it)
    options = {t: t[:60] + ("…" if len(t) > 60 else "") for t in library}

    def pick(e) -> None:
        if e.value:
            box.set_value(e.value)
            select.set_value(None)

    select = ui.select(options, value=None, on_change=pick,
                       label="Saved comments" if library else "No saved comments yet"
                       ).classes("w-full text-sm").props("outlined dense options-dense")
    select.set_enabled(bool(library))


def figure_svg(view: View, overlay: str) -> str:
    """The `svg_overlay` of an answer in its own <svg>, over a figure of `answer_figure`."""
    return (f'<svg viewBox="0 0 {view.w * PX_PER_MM:.0f} {view.sh * PX_PER_MM:.0f}" preserveAspectRatio="none" '
            f'class="absolute inset-0 w-full h-full">{overlay}</svg>')


class FigureOverlay:
    """What `use_tool` redraws in place (`set_content`) when it puts a mark before the comment box opens:
    the overlay of a Compare figure."""
    def __init__(self, figure: ui.element, view: View) -> None:
        self.html, self.view = figure.default_slot.children[-1], view

    def set_content(self, overlay: str) -> None:
        self.html.set_content(figure_svg(self.view, overlay))


def answer_figure(view: View, marks, comments, hands, width: str):
    """The answer image with its marks and comments drawn over it, read-only, `width` wide."""
    w, h = view.w * PX_PER_MM, view.sh * PX_PER_MM
    with ui.element("div").classes("relative border omr-crop").style(   # omr-crop: the negative crops' switch
            f"width: {width}; aspect-ratio: {w:.0f} / {h:.0f}") as figure:
        ui.element("img").props(f'src="{media(view.shown)}" loading="lazy"') \
            .classes("absolute inset-0 w-full h-full")
        ui.html(figure_svg(view, svg_overlay(view, marks, comments, hands)),
                sanitize=False).classes("absolute inset-0 w-full h-full")   # the last child: FigureOverlay
    return figure


def zoom_dialog(view: View, marks, comments, hands, at: tuple[float, float] = (0.5, 0.5),
                start: float = ZOOM_START, *, big: str) -> None:
    """The zoom tool: the answer read-only, opened at `start` (ZOOM_START) times the dialog's width and
    scrolled to centre the tapped place `at` (shares of the image's width and height); pinched with
    two fingers or enlarged with + / − (it then scrolls). The page button of answer pages opens it at
    the dialog's width (start 1), at the top of the image (at y 0)."""
    with ui.dialog().props("full-width") as dialog, ui.card().classes("w-full gap-2"):
        with ui.row().classes("items-center w-full gap-1"):
            ui.button(icon="zoom_out", on_click=lambda: resize(1 / 1.5)).props("flat dense" + big)
            ui.button(icon="zoom_in", on_click=lambda: resize(1.5)).props("flat dense" + big)
            ui.space()
            ui.button(icon="close", on_click=dialog.close).props("flat dense" + big)
        # one finger scrolls, two fingers enlarge the answer (not the page): below
        with ui.element("div").classes("w-full overflow-auto").style(
                "max-height: 80vh; touch-action: pan-x pan-y") as box:
            figure = answer_figure(view, marks, comments, hands, f"{100 * start:.0f}%")
    # the width as a percentage of the box, 100–400 %
    size = f"(f, k) => f.style.width = Math.max(100, Math.min(400, (parseFloat(f.style.width) || 100) * k)) + '%'"

    def resize(k: float) -> None:
        ui.run_javascript(f"({size})(getHtmlElement({figure.id}), {k})")
    dialog.on("show", lambda: ui.run_javascript(f"""
            const box = getHtmlElement({box.id}), fig = getHtmlElement({figure.id}), size = {size};
            const gap = e => Math.hypot(e.touches[0].clientX - e.touches[1].clientX,
                                        e.touches[0].clientY - e.touches[1].clientY);
            let last = null;
            box.addEventListener('touchstart', e => {{ if (e.touches.length == 2) last = gap(e); }}, {{passive: true}});
            box.addEventListener('touchmove', e => {{
              if (e.touches.length != 2 || !last) return;
              e.preventDefault();
              const now = gap(e); size(fig, now / last); last = now;
            }}, {{passive: false}});
            box.addEventListener('touchend', e => {{ if (e.touches.length < 2) last = null; }});
            // the tapped place in the middle of the box (the browser keeps it within the scrollable part)
            requestAnimationFrame(() => {{
              box.scrollLeft = {at[0]} * fig.offsetWidth - box.clientWidth / 2;
              box.scrollTop = {at[1]} * fig.offsetHeight - box.clientHeight / 2;
            }});"""))
    open_once(dialog)


def comment_dialog(copy: int, it: g.Item, view: View, x: float, y: float, existing=None,
                   default_mode: str | None = None, *, redraw: Callable[[int], None]) -> None:
    draft = g.draft(db(), copy, it, view.n) if view.n else {"text": "", "model": None, "raw": None}
    with ui.dialog() as dialog, ui.card().classes("w-[40rem]"):
        ui.label(f"Comment on {it.label}, copy {copy}").classes("font-bold")
        text = ui.textarea(value=existing["text"] if existing else draft["text"]
                           ).classes("w-full").props("autofocus")
        mode = ui.toggle({"inline": "Inline (on the page)", "numbered": "Numbered [n] + feedback sheet"},
                         value=existing["mode"] if existing else default_mode or it.comment_mode)
        saved_comment_select(it, text)

        def add(save: bool) -> None:
            """Add the comment to this answer; `save` also keeps it in the saved comments."""
            if not text.value.strip():
                ui.notify("Empty comment")
                return
            if existing:
                g.update_comment(db(), existing["id"], text.value, mode.value)
            else:
                # still the generated text (maybe edited): record the model and its raw output
                sug = (draft["model"], draft["raw"]) if draft["model"] else None
                g.add_comment(db(), copy, it, view.page, x, y, text.value, mode.value, suggestion=sug, save=save)
                if view.n:
                    g.set_draft(db(), copy, it, view.n, "")
            g.remember_comment(RECENT_COMMENTS, text.value)
            dialog.close()
            redraw(copy)

        with ui.row().classes("items-center w-full"):
            ui.space()
            ui.button("Cancel", on_click=dialog.close).props("flat")
            if existing:
                ui.button("Update", on_click=lambda: add(False)).props("color=primary")
            else:
                ui.button("Add", on_click=lambda: add(False)).props("outline color=primary")
                ui.button("Add and save", on_click=lambda: add(True)).props("color=primary")
    open_once(dialog)


def handwriting_dialog(copy: int, it: g.Item, view: View, *, big: str, state: dict,
                       done: Callable[[tuple[str, int]], None], redraw: Callable[[int], None]) -> None:
    """The pen tool: the answer at full width with a canvas over it. The stylus writes in red,
    HAND_PEN_MM wide on the page whatever the zoom (the mouse too, on the PC); fingers never
    write: one pans, two zoom. Until Save: a fine eraser, and undo stroke by stroke (the
    strokes kept and replayed). Earlier handwriting shows under the canvas. It opens zoomed ×2
    in portrait (scrolled to the left), at the dialog's width in landscape. Save: the ink as
    one handwriting (g.add_handwriting), which Grading's eraser removes whole."""
    store = db()
    view = shown_taller(store, view, copy, it, always=True)   # room to write, whatever Larger crops says
    marks, comments, hands = (g.shown_marks(store, copy, it), g.comments_of(store, copy, it),
                              g.handwriting_of(store, copy, it))
    width, height = round(view.w * HAND_PX_PER_MM), round(view.sh * HAND_PX_PER_MM)
    with ui.dialog().props("full-width persistent") as dialog, ui.card().classes("w-full gap-2"):
        with ui.row().classes("items-center w-full gap-1"):
            IconToggle({"pen": ("", "edit"), "erase": ("", "sym_o_ink_eraser")}, value="pen",
                       on_change=lambda e: call(f"set('{e.value}')")).props("size=lg").classes("omr-tools")
            bold = ui.button(icon="format_bold", on_click=lambda: set_bold(not state.get("bold", False))) \
                .props("dense" + big).mark("bold")
            ui.button(icon="undo", on_click=lambda: call("undo()")).props("flat dense" + big)
            ui.button(icon="zoom_out", on_click=lambda: call("zoom(1 / 1.5)")).props("flat dense" + big)
            ui.button(icon="zoom_in", on_click=lambda: call("zoom(1.5)")).props("flat dense" + big)
            ui.space()
            ui.button("Cancel", on_click=dialog.close).props("flat")
            ui.button("Save", icon="check", on_click=lambda: save()).props("unelevated color=positive")
        # touch-action none: the page neither scrolls nor zooms under the pen; fingers handled below
        with ui.element("div").classes("w-full overflow-auto").style("max-height: 80vh; touch-action: none") as box:
            figure = answer_figure(view, marks, comments, hands, "100%")
            with figure:
                canvas = ui.element("canvas").props(f"width={width} height={height}") \
                    .classes("absolute inset-0 w-full h-full")
                # above it, the live end of the stroke (to the pen tip), redrawn at each move; not saved
                tip = ui.element("canvas").props(f"width={width} height={height}") \
                    .classes("absolute inset-0 w-full h-full").style("pointer-events: none")

    def call(js: str) -> None:
        ui.run_javascript(f"getHtmlElement({canvas.id}).omr.{js}")

    def set_bold(on: bool, tell: bool = True) -> None:
        """Bold: the next strokes HAND_PEN_MM wide, else half (remembered while the page is open)."""
        state["bold"] = on
        bold.props(remove="flat unelevated").props("unelevated color=primary" if on else "flat")
        if tell:
            call(f"bold({'true' if on else 'false'})")
    set_bold(state.get("bold", False), tell=False)

    async def save() -> None:
        url = await ui.run_javascript(f"const c = getHtmlElement({canvas.id}); "
                                      "return c.omr.empty() ? '' : c.toDataURL('image/png')", timeout=30)
        if url:
            hand = g.add_handwriting(db(), copy, it, view.page, view.x, view.sy,
                                     base64.b64decode(url.split(",", 1)[1]), HAND_PX_PER_MM)
            if hand is not None:
                done(("hand", hand))
        dialog.close()
        redraw(copy)
    dialog.on("show", lambda: ui.run_javascript(f"""
            const box = getHtmlElement({box.id}), fig = getHtmlElement({figure.id}), cv = getHtmlElement({canvas.id});
            const tcv = getHtmlElement({tip.id}), tctx = tcv.getContext('2d');
            const ctx = cv.getContext('2d'), ppm = {HAND_PX_PER_MM}, wide = {{pen: {HAND_PEN_MM} * ppm, erase: {HAND_ERASER_MM} * ppm}};
            const S = {{mode: 'pen', bold: {'true' if state.get("bold", False) else 'false'}, strokes: [], cur: null,
                       fingers: new Map(), gap: null}};
            const at = e => {{ const r = cv.getBoundingClientRect();
                               return [(e.clientX - r.left) * cv.width / r.width, (e.clientY - r.top) * cv.height / r.height]; }};
            const ink = (st, c = ctx) => {{
              c.globalCompositeOperation = st.erase ? 'destination-out' : 'source-over';
              c.strokeStyle = '#d00000'; c.lineWidth = st.erase ? wide.erase : wide.pen * (st.bold ? 1 : 0.5);
              c.lineCap = c.lineJoin = 'round';
            }};
            // smooth strokes whatever the pen's sampling: each point the control of a curve from the
            // middle of the segment before it to the middle of the one after. A curve waits for the
            // next point, so the rest, to the pen tip, is drawn straight on the canvas above (tip),
            // replaced at each move: no lag, and nothing of it saved
            const mid = (a, b) => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
            const piece = (st, k) => {{   // the stroke's piece up to its point k
              const p = st.pts; ink(st); ctx.beginPath();
              if (k < 2) {{ ctx.moveTo(...p[0]); const m = mid(p[0], p[k]); ctx.lineTo(m[0] + 0.01, m[1]); }}
              else {{ ctx.moveTo(...mid(p[k - 2], p[k - 1])); ctx.quadraticCurveTo(...p[k - 1], ...mid(p[k - 1], p[k])); }}
              ctx.stroke();
            }};
            const end = (st, c) => {{   // from the last curve to the pen tip
              const p = st.pts, n = p.length;
              if (n > 1) {{ ink(st, c); c.beginPath(); c.moveTo(...mid(p[n - 2], p[n - 1])); c.lineTo(...p[n - 1]); c.stroke(); }}
            }};
            const live = st => {{ tctx.clearRect(0, 0, tcv.width, tcv.height); if (!st.erase) end(st, tctx); }};
            const finish = st => {{ end(st, ctx); tctx.clearRect(0, 0, tcv.width, tcv.height); }};   // the pen lifts
            const redraw = () => {{
              ctx.clearRect(0, 0, cv.width, cv.height);
              for (const st of S.strokes) {{ st.pts.forEach((_, k) => piece(st, k)); finish(st); }}
            }};
            const zoom = k => {{ fig.style.width = Math.max(100, Math.min(400, (parseFloat(fig.style.width) || 100) * k)) + '%'; }};
            const gapOf = () => {{ const [a, b] = [...S.fingers.values()]; return Math.hypot(a[0] - b[0], a[1] - b[1]); }};
            cv.addEventListener('pointerdown', e => {{
              if (e.pointerType == 'touch') {{ S.fingers.set(e.pointerId, [e.clientX, e.clientY]);
                                              S.gap = S.fingers.size == 2 ? gapOf() : null; return; }}
              e.preventDefault(); cv.setPointerCapture(e.pointerId);   // the stylus (or the mouse) writes
              S.cur = {{erase: S.mode == 'erase', bold: S.bold, pts: [at(e)]}}; S.strokes.push(S.cur);
              piece(S.cur, 0);
            }});
            cv.addEventListener('pointermove', e => {{
              if (e.pointerType == 'touch') {{
                const last = S.fingers.get(e.pointerId); if (!last) return;
                if (S.fingers.size == 1) {{ box.scrollLeft -= e.clientX - last[0]; box.scrollTop -= e.clientY - last[1]; }}
                S.fingers.set(e.pointerId, [e.clientX, e.clientY]);
                if (S.fingers.size == 2 && S.gap) {{ const now = gapOf(); zoom(now / S.gap); S.gap = now; }}
                return;
              }}
              if (!S.cur) return;
              for (const c of (e.getCoalescedEvents ? e.getCoalescedEvents() : [e])) {{
                S.cur.pts.push(at(c)); piece(S.cur, S.cur.pts.length - 1);
              }}
              live(S.cur);
            }});
            const up = e => {{ if (e.pointerType == 'touch') {{ S.fingers.delete(e.pointerId); S.gap = null; }}
                               else if (S.cur) {{ finish(S.cur); S.cur = null; }} }};
            cv.addEventListener('pointerup', up); cv.addEventListener('pointercancel', up);
            // in portrait, opens at twice the width, from the left; in landscape at the dialog's width
            fig.style.width = matchMedia('(orientation: portrait)').matches ? '200%' : '100%'; box.scrollLeft = 0;
            cv.omr = {{set: m => {{ S.mode = m; }}, bold: b => {{ S.bold = b; }}, undo: () => {{ S.strokes.pop(); redraw(); }}, zoom,
                       empty: () => !S.strokes.some(st => !st.erase)}};"""))
    open_once(dialog)


def show_verdict(box, copy: int, it: g.Item, view: View) -> None:
    """The comment box tinted red, with a "Model: wrong" label, while it holds the comment of a
    model that judged the answer wrong (a hint only: it changes no mark and asks for no check)."""
    if g.verdict(db(), copy, it, view.n) is False:
        box.props('bg-color=red-1 label="Model: wrong"')
    else:
        box.props(remove="bg-color label")


def copy_button(text) -> ui.button:
    """An icon-only button right of a Transcribe button: `text()`, the transcription shown, goes to the clipboard."""
    def copy_it() -> None:
        ui.clipboard.write(text() or "")
        ui.notify("Transcription copied", timeout=1000)
    return ui.button(icon="content_copy", on_click=copy_it).props("flat dense round") \
        .mark("copy-transcription").tooltip("Copy the transcription to the clipboard")


def toggle_manual(copy: int, it: g.Item, after: Callable[[], None], state: dict,
                  confirm: Callable[[int], Awaitable[None]]) -> None:
    """The manual score button (or `d`): a dialog asks the score, or edits the one given (slider or keyboard); OK
    saves it and confirms the answer (`confirm`), Remove score drops it and the marks count again. `after` redraws.
    While the dialog is open `state["manual_open"]` mutes the page's shortcuts."""
    ui.run_javascript("document.activeElement && document.activeElement.blur()")
    # the item as stored: its weight may have changed since the button was drawn (the slider's maximum)
    it = next(i for i in g.items(db()) if i.key == it.key)
    given = g.manual_score(db(), copy, it)   # already typed: the dialog edits it
    typed = {"text": ""}   # a score being typed: saved as typed (not held to the slider's step)
    listening: list[asyncio.TimerHandle] = []   # typing: digits add to the score until TYPING_S after the last key

    def listen(on: bool) -> None:
        """The cursor after the score shows while a next digit adds to it; after TYPING_S, one starts a new score."""
        while listening:
            listening.pop().cancel()
        if on:
            listening.append(asyncio.get_running_loop().call_later(TYPING_S, listen, False))
        if not cursor.is_deleted:
            cursor.set_visibility(on)

    def score() -> float:
        return float(typed["text"]) if typed["text"] else slider.value

    def show() -> None:
        shown.set_text(typed["text"] or f"{slider.value:g}")

    def put(value: float) -> None:
        """A score set by a key or the slider: whatever was typed is dropped."""
        typed["text"] = ""
        listen(False)
        slider.set_value(min(max(round(value, 2), 0), it.weight))
        show()

    def type_key(key: str) -> None:
        """A digit, the decimal point or Backspace in the typed score: at most the weight, two decimals."""
        text = typed["text"]
        if key == "Backspace":
            if not text:
                return
            text = text[:-1]
        else:
            char = "." if key == "," else key
            if not listening:   # a new score
                text = ""
            if char == "." and "." in text:
                return
            text = char if text == "0" and char != "." else (text or ("0" if char == "." else "")) + char
            if "." in text and len(text.split(".")[1]) > 2:
                return
            if float(text) > it.weight:
                ui.notify(f"At most {it.weight:g} points", timeout=1500)
                return
        typed["text"] = text
        listen(True)
        slider.set_value(float(text or 0))
        show()

    async def on_key(e: events.KeyEventArguments) -> None:
        if not e.action.keydown or not dialog.value or e.modifiers.ctrl or e.modifiers.meta or e.modifiers.alt:
            return
        key = str(e.key.name if hasattr(e.key, "name") else e.key)
        step = settings.MANUAL_PRECISION[CTX.settings["manual_precision"]]
        if key in ("ArrowRight", "ArrowUp"):
            put(score() + step)
        elif key in ("ArrowLeft", "ArrowDown"):
            put(score() - step)
        elif e.action.repeat:
            return   # a key held down repeats only the arrows
        elif key in ("Home", "End"):
            put(it.weight if key == "End" else 0)
        elif key in ("p", "P"):
            labels = list(settings.MANUAL_PRECISION)
            toggle.set_value(labels[(labels.index(toggle.value) + 1) % len(labels)])
        elif key == "Enter":
            await ok()
        elif key == "Backspace" or key in (".", ",") or (len(key) == 1 and key in "0123456789"):
            type_key(key)

    client = ui.context.client

    def remove() -> None:
        g.set_manual_score(db(), copy, it, None)
        dialog.close()
        with client.content:
            after()

    async def ok() -> None:
        g.set_manual_score(db(), copy, it, score())
        dialog.close()
        with client.content:   # not in the dialog, deleted as it closes
            after()
            await confirm(copy)

    def precision(label: str) -> None:
        """The slider's step: 1, 0.5 or 0.25 (the Precision control, remembered in the user
        settings); the value kept on the step."""
        if label != CTX.settings["manual_precision"]:
            remember("manual_precision", label)
        step = settings.MANUAL_PRECISION[label]
        slider.props(f"step={step}")
        put(round(slider.value / step) * step)
    with ui.dialog() as dialog, ui.card().classes("w-[24rem] max-w-full"):
        ui.label(f"Manual score: {it.label}, copy {copy}").classes("text-lg font-bold")
        ui.label("In place of the marks, which stay shown but are not counted until the manual score is "
                 "removed.").classes("text-sm text-grey-8")
        with ui.row().classes("w-full items-baseline gap-2"):
            with ui.row().classes("items-center no-wrap gap-0 self-center"):
                shown = ui.label().classes("text-2xl font-bold text-primary")
                cursor = ui.element("div").classes("omr-caret text-primary").mark("manual-cursor")
                cursor.set_visibility(False)
            ui.label(f"/ {it.weight:g} w.pts").classes("text-grey-8")
            ui.space()
            ui.label("Precision").classes("text-sm text-grey-8")
            toggle = ui.toggle(list(settings.MANUAL_PRECISION), value=CTX.settings["manual_precision"],
                               on_change=lambda e: precision(e.value)).props("dense no-caps size=sm") \
                .mark("manual-precision")
            toggle.tooltip("The steps of the score, in weighted points")
        slider = ui.slider(min=0, max=it.weight, step=settings.MANUAL_PRECISION[CTX.settings["manual_precision"]],
                           value=it.weight if given is None else min(given, it.weight),
                           on_change=lambda _: show()).props("snap").mark("manual-slider")
        slider.on("update:model-value", lambda: put(slider.value))   # moved by hand: what was typed is dropped
        show()
        ui.label("Keys: type the score · ← → one step · Home / End 0 or full · p precision · Enter OK and confirm · Esc cancel") \
            .classes("text-xs text-grey-7")
        ui.keyboard(on_key=on_key)
        with ui.row().classes("w-full"):
            if given is not None:
                ui.button("Remove score", on_click=remove).props("flat color=negative") \
                    .tooltip("The marks count again")
            ui.space()
            ui.button("Cancel", on_click=dialog.close).props("flat")
            ui.button("OK", icon="bolt", on_click=ok).props("color=primary")
    state["manual_open"] = True
    dialog.on_value_change(lambda e: state.update(manual_open=e.value))
    open_once(dialog)


def gap_list(copy: int, it: g.Item, view: View, buttons: list, retouch=lambda: None, *,
             transcribe_one: Callable) -> None:
    """A fill the gaps: a table, one line per gap: its number, its solution in green and its
    transcription (editable; faintly red when it is empty or differs from the solution, a
    visual help only); Transcribe transcribes every gap again."""
    store = db()

    def tint(box, n: int) -> None:
        if n in view.wrong:
            box.props("bg-color=red-1")
        else:
            box.props(remove="bg-color")

    # beside the comment box a fixed width; with the comment controls hidden, as wide as the row leaves
    with ui.column().classes(("w-96" if ai_tools() else "grow w-96 max-w-4xl") + " gap-1").mark("gap-list"):
        with ui.element("div").classes("w-full items-center").style(
                "display: grid; grid-template-columns: 2rem max-content 1fr; gap: 4px 12px"):
            for gap in view.gaps:
                _, solution = it.areas[gap.n - 1] if gap.n <= len(it.areas) else ("", "")
                ui.label(f"{gap.n}.").classes("text-sm text-grey-7")
                ui.markdown(math_md(solution or "_no solution_")).classes("text-sm text-green-9")
                box = ui.input(value=g.transcription(store, copy, it, gap.n) or "", placeholder="not transcribed") \
                    .classes("text-sm font-mono min-w-0").props("outlined dense").mark(f"gap-{gap.n}")
                tint(box, gap.n)

                def edited(e, n=gap.n, box=box) -> None:
                    g.edit_transcription(db(), copy, it, n, e.value or "")
                    retouch()
                    tint(box, n)
                box.on_value_change(edited)
            # the buttons under the inputs, in their column (empty cells under the number and the solution)
            ui.element("div")
            ui.element("div")
            with ui.row().classes("items-center gap-1"):
                buttons.append(ui.button("Transcribe", icon="subject",
                                         on_click=lambda: transcribe_one(copy, it, view)).props("flat dense"))
                copy_button(lambda: "\n".join(g.transcription(db(), copy, it, gap.n) or "" for gap in view.gaps))


async def auto_generate(copy: int, it: g.Item, view: View, box, tbox, button, refresh: bool = False, *,
                        refresh_answer: Callable[[], None]) -> None:
    """Comment from the local model, written into the comment box: on the text of the
    transcription box, or, if that is empty, on a transcription made now; without a box (a
    blank, blank_row), on the stored transcription (made if missing); a sketch from its image."""
    job = claim_model("comment", f"{it.label}, copy {copy}", 1)
    if not job:
        return
    button.props("loading")
    try:
        if view.sketch:
            sug, _ = await generate_comment(copy, it, view)
        else:
            text = (tbox.value or "").strip() if tbox else ""
            sug, answer_text = await generate_comment(
                copy, it, view, text or await transcription_of(copy, it, view, again=tbox is not None))
            if tbox:
                tbox.set_value(answer_text)
        box.set_value(sug)
        show_verdict(box, copy, it, view)
        job["done"] = 1
    except OllamaCancelled:
        job["cancel"] = True
    except OllamaTimeout as e:
        job["error"] = "timed out"
        ui.notify(f"The model timed out: {e} (timeouts in Settings)", type="warning")
    except (OllamaError, ValueError) as e:
        job["error"] = "model not available"
        ui.notify(f"Model not available: {e}", type="negative")
    finally:
        job["running"] = False
        button.props(remove="loading")
    if refresh:   # a fill the gaps: the gaps transcribed for the comment shown in its list
        refresh_answer()


@ui.page("/grade")
def grade_page(item: str = "", copy: int = 0, touch: int = 0) -> None:
    theme.apply("correct")
    client = ui.context.client
    # on a paired tablet, or its preview on the PC (/grade?touch=1): larger buttons, the answer
    # header and the comment boxes wrapping below the image, pages opened in the browser
    mode = "tablet" if tablet.is_tablet(client.request) else "preview" if touch else ""
    header("Grading", touch=mode, on_help=tablet_help)
    big =" size=lg" if mode else ""
    ui.add_css(TOOL_GROUPS_CSS)
    head_classes = "items-center gap-2 w-full" if mode else "omr-answer-head items-center gap-1 w-full no-wrap"
    if mode == "tablet":   # Add to Home Screen: the app's name, blue icon, no browser bars
        ui.add_head_html(tablet.PWA_HEAD)
    if mode:
        ui.add_css(TOUCH_CSS)
    ui.add_css(NO_SELECT_CSS)
    ui.add_css(CARET_CSS)
    ui.add_css(ANSWER_HEAD_CSS)
    if mode == "tablet" and (not has_work() or g.grading_blocked(db())):
        # the steps before Grading are done on the PC: this page shows them when they are
        why = g.grading_blocked(db()) if has_work() else "Choose the working folder and read the scans"
        blocked_card("tablet_mac", "Grading isn't open yet", f"{why}, on the PC: then reload this page.",
                     "Reload", "/grade")
        return
    if not need_work():
        return
    store = db()
    items = g.items(store)
    if not items:
        ui.label("No items: run Read (Scan and read) first.").classes("text-negative")
        return
    why = g.grading_blocked(store)
    if why:   # a link or bookmark to /grade while the tab is greyed
        flags = bool(g.open_flags(store))
        blocked_card("flag" if flags else "badge", "Grading isn't open yet", f"{why}: it opens once that is done.",
                     "Go to Flags" if flags else "Go to Identification", "/flags" if flags else "/ident")
        return
    # a link with an item or a copy (Overview, Flags...) is obeyed; the header tab comes back to where it was left
    back = LAST_VIEW if LAST_VIEW.get("work") == CTX.work and not item and not copy else {}
    pc_tools = [*TOOLS, "finger"]   # the tools of the PC's toggle
    state = {"item": next((i for i in items if i.key == (item or back.get("item"))), items[0]),
             "copy": copy or back.get("copy"),
             "tool": "stamp" if mode else back["tool"] if back.get("tool") in pc_tools else "X",
             "only_todo": bool(back.get("only_todo")), "names": bool(back.get("names")), "compare": False}

    def to_grade(store, c: int, it: g.Item) -> bool:
        """Not confirmed yet (multiple choice read automatically included), and on a scanned page."""
        st = g.answer_status(store, c, it)
        return st != "done" and (st != "absent" or scanned(store, c, it))

    def item_copies() -> list[int]:
        # every copy is shown, even with the page missing from the scan (nothing to grade there)
        store = db()
        return [c for c in store.graded_copies() if not state["only_todo"] or to_grade(store, c, state["item"])]

    def next_to_grade() -> g.Item | None:
        """The next item in exam order (after the current one, then from the start) with an answer
        left to grade."""
        store = db()
        its = g.items(store)
        k = next(n for n, i in enumerate(its) if i.key == state["item"].key)
        return next((i for i in its[k + 1:] + its[:k] if any(to_grade(store, c, i) for c in store.graded_copies())),
                    None)

    def jump(it: g.Item) -> None:
        selector.set_value(it.key)   # its on_change switches the item

    def go_edge(last: bool) -> None:
        """Home / End: the first / last copy of the list shown (the filter applies)."""
        cs = item_copies()
        if cs and state["copy"] in cs:
            delta = (len(cs) - 1 if last else 0) - cs.index(state["copy"])
            if delta:
                go(delta)
        elif cs:
            go(0)

    def go(delta: int) -> None:
        before = (state["copy"], state["item"].key)
        cs = item_copies()
        if abs(delta) == 1 and state["copy"] in cs and cs.index(state["copy"]) == (len(cs) - 1 if delta > 0 else 0):
            # → on the last copy: the first of the next question; ← on the first: the last of the previous one
            keys = [i.key for i in items]
            k = keys.index(state["item"].key) + delta
            if 0 <= k < len(keys):
                state["land_last"] = delta < 0
                selector.set_value(keys[k])   # its on_change switches the item
            return
        if not cs:
            state["copy"] = None
        elif state["copy"] not in cs:
            state["copy"] = cs[0]
        else:
            state["copy"] = cs[max(0, min(len(cs) - 1, cs.index(state["copy"]) + delta))]
        moved = (state["copy"], state["item"].key) != before
        if delta and not moved:   # ← on the first copy, → on the last: nothing to redraw
            return
        refresh_answer()
        if moved:
            # the answer images fade in (not the controls around them), once loaded: an image not
            # seen before (the next answer after Done) loads after a fade started at once would end;
            # the page's client: the element that called (the Done button) may be gone with the refresh
            client.run_javascript(f"""document.querySelectorAll('.omr-answer-image').forEach(e => {{
              const fade = () => {{ e.style.opacity = '';
                e.animate([{{opacity: 0}}, {{opacity: 1}}], {{duration: {FADE_MS}, easing: 'ease-out'}}); }};
              const img = e.querySelector('img');
              if (img && !img.complete) {{ e.style.opacity = 0; img.addEventListener('load', fade, {{once: true}});
                img.addEventListener('error', fade, {{once: true}}); }}
              else fade();
            }})""")

    def set_item(key: str) -> None:
        state["item"] = next(i for i in g.items(db()) if i.key == key)
        state["copy"] = state.pop("keep_copy", None)   # ↑ ↓: the same copy (go(0): the first if it has no answer)
        info.refresh()
        go(0)
        if state.pop("land_last", False):   # ← from the first copy: the last copy of this question
            go_edge(True)

    def set_item_param(field: str, value) -> None:
        """The Error budget and Weight boxes of the question and solution card: the item's error budget (errors
        giving 0 points) or weight changes for every copy, at each change; the bar and the score
        follow (the card is not redrawn: the box keeps the focus; Compare redraws its rows)."""
        it = state["item"]
        old = it.error_budget if field == "error_budget" else it.weight
        if value is None or value < (0.5 if field == "error_budget" else 0) or value == old:
            return
        def apply(rescale: bool = False) -> None:
            g.set_item_params(db(), it, float(value) if field == "error_budget" else it.error_budget,
                              float(value) if field == "weight" else it.weight, rescale)
            state["item"] = new = next(i for i in g.items(db()) if i.key == it.key)
            if state["compare"]:   # every row's bar uses the item: drawn again
                answer.refresh()
            elif state["copy"] is not None and state.get("points"):
                score_bar(g.sheet_score(db(), state["copy"], [new]), new)
        if field == "weight":   # manual scores: rescaled, kept (at most the weight) or the change cancelled
            weight_change(it, float(value), apply, lambda: state["weight_box"].set_value(it.weight))
        else:
            apply()

    def score_bar(score, it: g.Item) -> None:
        """The life bar and the score of the answer header, for this score (a manual score: the
        score only, the lightning in place of the bar)."""
        points = score.items[it.key]
        manual = g.manual_score(db(), score.copy, it)
        if manual is not None or it.separate:   # on a separate sheet: no bar, the score once typed
            state["points"].set_text("no score yet" if manual is None else f"{points:.2f} / {it.weight:g} w.pts")
            return
        if state.get("hearts") is not None:
            state["hearts"].set_content(life_hearts(score.errors[it.key], it.error_budget, 3))
        else:
            state["kept"].style(f"width: {100 * points / it.weight if it.weight else 100:.1f}%")
        state["errors"].set_text(f"{score.errors[it.key]:g} / {it.error_budget:g} errors")
        if state.get("hearts") is not None:
            state["points"].set_text(life_label(score.errors[it.key], it.error_budget, points))
        else:
            state["points"].set_text(f"{points:.2f} / {it.weight:g} w.pts")

    def set_zero(on: bool) -> None:
        """The 0 points button (or `0`): pressed, red, until clicked again."""
        if state["copy"] is None:
            return
        ui.run_javascript("document.activeElement && document.activeElement.blur()")
        g.set_zero(db(), state["copy"], state["item"], on)
        refresh_answer()

    def done_look(button: ui.button, done: bool) -> None:
        """The Confirm button: filled green once the answer is confirmed (done), outlined before."""
        button.props(remove="outline unelevated").props("unelevated" if done else "outline")

    def info_look(done: bool) -> None:
        """The question and solution box: a faint green (50% saturation) while this answer is confirmed.
        (Quasar's bg-white is !important: it is taken off while the box is green.)"""
        box = state.get("info_box")
        if box is None:
            return
        if done:
            box.classes(remove="bg-white").style(INFO_DONE)
        else:
            box.classes("bg-white").style(remove=INFO_DONE)

    async def confirm_manual(copy: int) -> None:
        """A manual score given (the dialog's OK): the answer is confirmed, as with Confirm."""
        state["copy"] = copy
        if state["compare"]:
            g.set_done(db(), copy, state["item"])
            redraw(copy)
        else:
            await set_done(True)

    async def set_done(done: bool) -> None:
        """The Confirm button (or Enter or `c`): marked done, the next answer opens if the footer's
        setting says so, after a short pause that shows the button filled."""
        if state["copy"] is None:
            return
        if done and not g.can_confirm(db(), state["copy"], state["item"]):
            ui.notify("Answered on a separate sheet: type its score first (Manual score, d)", timeout=2500)
            return
        # a button clicked keeps the focus, and would be pressed again on Enter
        ui.run_javascript("document.activeElement && document.activeElement.blur()")
        before = item_copies()
        was_last = state["copy"] in before and before.index(state["copy"]) == len(before) - 1
        g.set_done(db(), state["copy"], state["item"], done)
        if not done or not CTX.settings["auto_next"]:
            refresh_answer()
            return
        # not redrawn during the pause: the button (the element this handler runs in) shows done at once
        done_look(state["done_button"], True)
        info_look(True)
        shown = (state["copy"], state["item"].key)
        await asyncio.sleep(settings.DONE_DELAY[CTX.settings["done_delay"]])
        # meanwhile another answer was opened, or Done switched off again: stay
        if (state["copy"], state["item"].key) != shown or \
                g.answer_status(db(), state["copy"], state["item"]) != "done":
            return
        cs = item_copies()
        if was_last:   # the last copy of the question: the first question still to grade after it
            nxt = next_to_grade()
            if nxt is not None:
                jump(nxt)
            else:
                refresh_answer()
        elif state["only_todo"]:
            go(0)
        elif state["copy"] in cs and cs.index(state["copy"]) < len(cs) - 1:
            go(1)
        else:
            refresh_answer()

    def set_compare(on: bool) -> None:
        """Compare shows every answer: Hide confirmed is greyed meanwhile."""
        state["compare"] = on
        state["hide_switch"].set_enabled(not on)
        if on:
            state["info_holder"].classes(add="omr-sticky-info")   # the question card stays in view
        else:
            state["info_holder"].classes(remove="omr-sticky-info")
        refresh_answer()

    def step_item(delta: int) -> None:
        keys = [i.key for i in items]
        k = keys.index(state["item"].key) + delta
        if 0 <= k < len(keys):
            state["keep_copy"] = state["copy"]   # the previous or next item of the same copy
            selector.set_value(keys[k])   # its on_change switches the item

    @ui.refreshable
    def progress() -> None:
        """Answers of the item graded (done, or multiple choice graded automatically), out of
        those that can be graded (not on a page missing from the scan)."""
        store = db()
        it = state["item"]
        statuses = [st for c in store.graded_copies()
                    if (st := g.answer_status(store, c, it)) != "absent" or scanned(store, c, it)]
        graded = sum(st == "done" for st in statuses)
        complete = bool(statuses) and graded == len(statuses)
        with ui.row().classes("items-center gap-2 no-wrap"):
            if complete:
                ui.icon("check_circle", color="positive")
            ui.label(f"{graded} / {len(statuses)}" + ("" if mode else " confirmed")).classes("text-sm")
            ui.linear_progress(value=graded / len(statuses) if statuses else 0, show_value=False, size="6px",
                               color="positive" if complete else "grey-6").classes("w-32")

    def grid_table(here: tuple[str, int] | None = None) -> str:
        """The grid's table: every item (a row) of every copy (a column), a square each: green
        confirmed, red not, grey on a page missing from the scan; `here` (item key, copy) outlined."""
        store = db()
        copies = store.graded_copies()
        colour = {"done": "#21ba45", "missing": "#d1d5db"}
        marked = {(c, q + p) for c, q, p in g.bookmarked(store)}   # bookmarked answers: a star in the square
        rows = []
        for it in items:
            cells = []
            for c in copies:
                st = g.answer_status(store, c, it)
                st = "missing" if st == "absent" and not scanned(store, c, it) else st
                what = {"done": "confirmed", "missing": "page missing"}.get(st, "not confirmed")
                star = (c, it.key) in marked
                mark = " omr-here" if here == (it.key, c) else ""
                cells.append(f'<div class="omr-cell{mark}" data-k="{html.escape(it.key)}" data-c="{c}" '
                             f'title="{html.escape(it.label)}, copy {c}: {what}{", bookmarked" if star else ""}" '
                             f'style="background: {colour.get(st, "#c10015")}">{"★" if star else ""}</div>')
            rows.append(f'<span class="omr-row">{html.escape(it.label)}</span>{"".join(cells)}')
        # a CSS grid: the labels' column, then one column per copy, every square the same size
        head = "".join(f'<span class="omr-col">{c}</span>' for c in copies)
        return (f'<div class="omr-grid" style="grid-template-columns: auto repeat({len(copies)}, var(--omr-cell))">'
                f'<span></span>{head}{"".join(rows)}</div>')

    ui.add_css(GRID_CSS)

    def status_grid() -> None:
        """The grid in a dialog. A click on a square opens that item at that copy."""
        table = grid_table()
        with ui.dialog() as dialog, ui.card().classes("max-w-full"):
            ui.label("Confirmed answers: a row per question, a column per copy").classes("font-bold")
            with ui.element("div").classes("overflow-auto").style("max-height: 75vh"):
                ui.html(table, sanitize=False).on(
                    "click", lambda e: open_cell(dialog, *e.args),
                    js_handler="(e) => { const t = e.target.closest('[data-k]'); if (t) emit(t.dataset.k, +t.dataset.c); }")
            with ui.row().classes("w-full"):
                ui.space()
                ui.button("Close", on_click=dialog.close).props("flat")
        open_once(dialog)

    def open_cell(dialog, key: str, copy: int) -> None:
        """A square of the grid: that item at that copy, in the grading view."""
        dialog.close()
        if state["compare"]:
            compare.set_value(False)
        it = next(i for i in items if i.key == key)
        if state["only_todo"] and g.answer_status(db(), copy, it) == "done":   # hidden otherwise
            state["hide_switch"].set_value(False)
        if key != state["item"].key:
            selector.set_value(key)   # its on_change switches the item
        state["copy"] = copy
        refresh_answer()

    def current() -> tuple[g.Item, list[int], int | None]:
        """The item, its copies shown, and the copy open (the first one if the open one isn't shown)."""
        cs = item_copies()
        if state["copy"] not in cs:
            state["copy"] = cs[0] if cs else None
        return state["item"], cs, state["copy"]

    def remember_view() -> None:
        """Where the page is, for the next visit (LAST_VIEW)."""
        LAST_VIEW.update(work=CTX.work, item=state["item"].key, copy=state["copy"], tool=state["tool"],
                         only_todo=state["only_todo"], names=state["names"], compare=state["compare"])

    def refresh_answer() -> None:
        """The answer header (in the sticky bar) and the answer below it, drawn again together."""
        remember_view()
        answer_head.refresh()
        answer.refresh()

    def flash_map() -> None:
        """After an arrow (key or button), on the PC: the grid, small, in the bottom right corner
        for a moment, the answer open outlined; it fades out in 0.5 s."""
        if mode or state["compare"] or state["copy"] is None:
            return
        minimap.set_content(grid_table((state["item"].key, state["copy"])))
        client.run_javascript(f"""(() => {{
            const el = getHtmlElement({minimap.id});
            clearTimeout(el.omrFade);
            el.style.transition = 'none'; el.style.opacity = 1;
            el.omrFade = setTimeout(() => {{ el.style.transition = 'opacity 0.5s'; el.style.opacity = 0; }}, 1000);
        }})()""")

    def arrow(move: Callable[[int], None], delta: int) -> None:
        move(delta)
        flash_map()

    def copy_nav(copy: int) -> None:
        """The left of the answer header: previous / next copy, which copy of how many."""
        with ui.row().classes("items-center gap-1 no-wrap"):
            ui.button(icon="arrow_back", on_click=lambda: arrow(go, -1)).props("flat dense" + big)
            ui.label(f"Copy {copy}/{len(db().graded_copies())}").classes("text-lg font-bold")
            ui.button(icon="arrow_forward", on_click=lambda: arrow(go, 1)).props("flat dense" + big)

    @ui.refreshable
    def answer_head() -> None:
        """The answer header: navigation on the left, the score in the middle, the actions on the right."""
        store = db()
        it, cs, copy = current()
        progress.refresh()   # an answer done or undone, another item
        state["done_button"] = None   # set below, if this answer can be graded
        if state["compare"] or copy is None:
            return
        if not scanned(store, copy, it):   # nothing to grade
            with ui.row().classes(head_classes):
                copy_nav(copy)
            return
        if not it.separate and not views_of(copy, it):   # scanned but not read yet (e.g. filed in Flags): read it now
            read_now(copy)
        score = g.sheet_score(store, copy, [it])
        sh = g.sheet(store, copy)
        st = g.student(store, sh["identifier"]) if sh and state["names"] else None
        views = views_of(copy, it)
        with ui.row().classes(head_classes):
            copy_nav(copy)
            ui.space()
            manual = g.manual_score(store, copy, it)
            # the three parts of the header are each in one piece (a no-wrap row): when the window is too
            # small even for icons, the header wraps between them (class omr-wrap), never inside one
            with ui.row().classes("items-center gap-1 no-wrap"):
                # the points as a life bar: green while kept, red where lost; the errors in its tooltip
                if it.separate:   # on a separate sheet: the manual score only, no bar
                    state["hearts"] = None
                    ui.icon("description", color="primary" if manual is not None else "grey-6", size="sm") \
                        .tooltip("Answered on a separate sheet: type its score with Manual score (d)")
                elif manual is not None:   # a manual score: a lightning in place of the bar
                    state["hearts"] = None
                    ui.icon("bolt", color="primary", size="sm").tooltip("Manual score: the marks don't count")
                elif hearts_style():
                    with ui.element("div"):
                        state["hearts"] = ui.html("", sanitize=False)
                        state["errors"] = ui.tooltip()
                else:
                    state["hearts"] = None
                    with ui.element("div").classes("w-48 h-3 rounded-full bg-red-5 overflow-hidden"):
                        state["kept"] = ui.element("div").classes("h-full bg-positive")
                        state["errors"] = ui.tooltip()
                # a fixed width with the hearts: the centred bar doesn't move when the label's text changes
                state["points"] = ui.label().classes("text-sm font-bold ml-2" + (" w-64 whitespace-nowrap" if hearts_style() else "")) \
                    .tooltip("weighted points = points × weight")
                score_bar(score, it)
                state["points"].set_visibility(not (mode and state["hearts"] is not None))   # hearts on the tablet: no label
            ui.space()
            pages = [] if it.separate else sorted({v.page for v in views}) or item_pages(it)
            zero = g.is_zero(store, copy, it)
            done = score.status[it.key] == "done"
            with ui.row().classes("items-center gap-1 no-wrap"):   # the actions
                if mode and pages:   # on the tablet: a link (a tab opened from the server would be blocked as a pop-up)
                    ui.button(icon="file_open").props(f'flat dense{big} href="/grade/copy/{copy}.pdf" target="_blank"') \
                        .mark("open-copy").tooltip("Open the whole copy as scanned, in a new tab")
                elif pages:   # on the PC: the whole copy as scanned, every page, in the PDF viewer
                    ui.button(icon="file_open", on_click=lambda: open_whole_copy(copy)).props("flat dense") \
                        .mark("open-copy").tooltip("Open the whole copy as scanned, in your PDF viewer")
                # icons only, to fit any window width (the tooltips say what they are)
                bookmark_button(copy, it, big, "bookmark")
                ui.button("" if mode else "Manual score", icon="bolt",
                          on_click=lambda: toggle_manual(copy, it, refresh_answer, state, confirm_manual)) \
                    .props(("unelevated color=primary" if manual is not None else "outline color=grey-8") + big) \
                    .classes("omr-resp").mark("manual").tooltip("Type the score of this answer, in place of the marks (d)")
                if not it.separate:   # on a separate sheet: 0 is a manual score
                    zero_button(zero, manual is not None, big, "" if mode else "0 points", "zero",
                                lambda: set_zero(not zero))
                state["done_button"] = ui.button("" if mode else "Confirm", icon="check",
                                                 on_click=lambda: set_done(not done)) \
                    .classes("omr-resp").mark("confirm") \
                    .props("color=positive" + big + ("" if g.can_confirm(store, copy, it) else " disable")) \
                    .tooltip("Confirm the score typed (Enter or c)" if it.separate else
                             "This answer is checked: confirm its marks (Enter or c)")
            done_look(state["done_button"], done)
            info_look(done)
        if st:   # the student, on a line of their own below
            ui.label(f"{st['first_name']} {st['last_name']}").classes("text-xl font-bold text-grey-9 px-2")

    ui.add_css(STICKY_CSS)
    ui.add_css(INFO_HOVER_CSS)
    ui.add_css(TRANSCRIPTION_CSS)
    ui.add_css(COMPACT_CSS)
    client.on_connect(lambda: client.run_javascript(FIT_SCRIPT))
    with ui.column().classes("omr-sticky omr-bar w-full gap-1 bg-white border-b shadow-sm px-2 py-1"):
        with ui.row().classes("items-center w-full " + ("gap-2" if mode else "gap-4")):
            with ui.row().classes("items-center gap-0 no-wrap"):
                ui.button(icon="arrow_upward", on_click=lambda: arrow(step_item, -1)).props("flat dense" + big).tooltip("Previous item (↑)")
                selector = ui.select({i.key: f"{i.label}  {i.caption}" for i in items}, value=state["item"].key,
                                     on_change=lambda e: set_item(e.value)).mark("item") \
                    .classes("w-64" if mode else "w-80")
                ui.button(icon="arrow_downward", on_click=lambda: arrow(step_item, 1)).props("flat dense" + big).tooltip("Next item (↓)")
            ui.button(icon="grid_view", on_click=lambda: status_grid()).props("flat dense" + big) \
                .mark("status-grid").tooltip("Every question of every copy: confirmed or not")   # right of the item selector
            progress()
            compare = ui.switch("Compare", value=False, on_change=lambda e: set_compare(e.value)) \
                .tooltip("Every copy's answer to this item, one below the other; click one to grade it (v)")
            if not mode:
                ui.space()   # with the one after Undo: the tools centred in the room left on the row
            # the PC's tools and Undo in one group that never splits: when the row wraps, they move together
            with nullcontext() if mode else ui.row().classes("items-center gap-0 no-wrap"):
                # on the tablet: large buttons for the finger or the pen, short labels and icons
                tool = (IconToggle(TOUCH_TOOLS, value="stamp", on_change=lambda e: pick_tool(e.value, look))
                        .props("size=lg").classes("omr-tools omr-groups-touch") if mode   # apart, not one bar (CSS above)
                        else IconToggle({**{k: (v, None) for k, v in TOOLS.items()}, **{"finger": LOOK_TOOLS["finger"]}},
                                        value=state["tool"],
                                        on_change=lambda e: (state.update(tool=e.value), tell_tool(e.value), remember_view())
                                        ).classes("omr-groups-pc").tooltip("No tool: finger (a click on the page's background)"))
                look = None
                if mode:
                    ui.button(icon="undo", on_click=lambda: undo_mark()).props("flat dense" + big) \
                        .mark("undo").tooltip("Undo the last mark or handwriting (z)")
                else:   # like the tool buttons beside it: icon and blue label, set apart by a line
                    ui.button("Undo", icon="undo", on_click=lambda: undo_mark()).props("color=white text-color=primary") \
                        .classes("omr-sep").mark("undo").tooltip("Undo the last mark or handwriting (z)")
            ui.space()
            if mode:   # one tool at a time over the two groups
                look = IconToggle(LOOK_TOOLS, value=None, on_change=lambda e: pick_tool(e.value, tool)) \
                    .props("size=lg").classes("omr-tools")
            if not mode:
                ui.button(icon="keyboard", on_click=lambda: shortcuts_dialog()).props("flat round dense") \
                    .mark("shortcuts").tooltip("Keyboard shortcuts (H)")
        answer_head()

    def pick_tool(value, other) -> None:
        """A tool chosen on the tablet, in one of its two groups (the other one emptied). The pen
        opens the handwriting dialog at once on an answer of one crop, then the tool before it
        comes back; on several crops, or in Compare (several answers), a tap on one opens it."""
        if value is None:   # emptied by the other group
            return
        if other is not None and other.value is not None:
            other.set_value(None)
        before, state["tool"] = state["tool"], value
        tell_tool(value)
        if value != "pen" or state["copy"] is None:
            return
        views = [] if state["compare"] else views_of(state["copy"], state["item"])
        if state["compare"]:
            ui.notify("Tap the answer to write on", timeout=2000)
        elif len(views) == 1:
            handwriting_dialog(state["copy"], state["item"], views[0], big=big, state=state, done=done, redraw=redraw)
            (tool if before in TOUCH_TOOLS else look).set_value(before)
        elif views:
            ui.notify("Tap the answer to write on", timeout=2000)

    @ui.refreshable
    def info() -> None:
        it = state["item"]
        with ui.expansion(f"{it.label}: question and solution   (points {it.error_budget:g}, weight {it.weight:g})",
                          value=False).classes("w-full bg-white omr-info").props("switch-toggle-side") as box:   # arrow first
            state["info_box"] = box   # green while the answer is confirmed (info_look)
            info_look(state["copy"] is not None and g.answer_status(db(), state["copy"], it) == "done")
            # the item's error budget and weight, for every copy (as in Overview), in place of the
            # label's figures; a click or key in a box doesn't fold the card
            with box.add_slot("header"), ui.row().classes("items-center gap-4 w-full no-wrap min-w-0 overflow-hidden"):
                ui.label(f"{it.label}: question and solution")
                ui.number("Error budget", value=it.error_budget, min=1, step=1,
                          on_change=lambda e: set_item_param("error_budget", e.value)) \
                    .props("dense").classes("w-28").tooltip("The number of errors that gives 0 points, for every copy") \
                    .on("click.stop", lambda: None).on("keyup.stop", lambda: None)
                state["weight_box"] = ui.number("Weight", value=it.weight, min=0, step=0.5,
                                                on_change=lambda e: set_item_param("weight", e.value)) \
                    .props("dense debounce=700").classes("w-20").tooltip("The weight of this item in the total, for every copy") \
                    .on("click.stop", lambda: None).on("keyup.stop", lambda: None)
                # folded, on the PC (not touch): the question (title and text) and, below it, the solution, each
                # on one line cut with an ellipsis (the column starts 0 wide, basis-0, so it never pushes the
                # card wider)
                if not mode and (it.solution or it.text or it.title):
                    with ui.column().classes("min-w-0 flex-1 basis-0 gap-0") \
                            .bind_visibility_from(box, "value", backward=lambda opened: not opened):
                        if it.text or it.title:
                            ui.html(question_line_html(db().db, it), sanitize=False) \
                                .classes("text-sm truncate w-full").tooltip(question_markdown(it)).mark("question-line")
                        if it.solution:
                            ui.html(solution_line_html(db().db, it.solution), sanitize=False) \
                                .classes("text-sm text-green-9 truncate w-full") \
                                .tooltip(it.solution).mark("solution-line")
            with ui.row().classes("w-full no-wrap gap-6"):
                ui.markdown(math_md(question_markdown(it))).classes("w-1/2 text-sm")
                ui.markdown(math_md(f"**Solution**\n\n{it.solution or '_no solution_'}"),
                            extras=[*ui.markdown.default_extras, "break-on-newline"]   # one gap per line
                            ).classes("w-1/2 text-sm text-green-9")
            # multiple choice: nothing written to transcribe, so nothing to comment either;
            # sketches only: nothing to transcribe, but a comment from the image
            with ui.row().classes("items-center gap-2 w-full") as for_all:
                for_all.set_visibility(g.has_written_answers(db(), it))
                ui.label("For all students:").classes("text-sm")
                buttons = []
                if g.has_text_areas(db(), it):
                    buttons.append(ui.button("Transcribe", icon="subject",
                                             on_click=lambda: start_job("transcribe", [it], it.label)
                                             ).props("outline dense"))
                if ai_tools():
                    buttons.append(ui.button("Comment", icon="auto_awesome",
                                             on_click=lambda: start_job("comment", [it], it.label)).props("outline dense"))
                model_buttons(buttons)

    on_job_end(lambda: refresh_answer())

    # in Compare the question card stays under the sticky bar while the answers scroll (--omr-top: the
    # header's and the bar's heights, set in the browser); unfolded, it scrolls inside its own height
    ui.add_css(".omr-sticky-info { position: sticky; top: var(--omr-top, 56px); z-index: 9; max-height: 45vh; "
               "overflow-y: auto; background: white; }")
    client.on_connect(lambda: client.run_javascript("""const h = document.querySelector('.q-header');
      const bar = document.querySelector('.omr-sticky');
      const set = () => document.documentElement.style.setProperty('--omr-top',
        ((h ? h.offsetHeight : 0) + (bar ? bar.offsetHeight : 0)) + 'px');
      if (h) new ResizeObserver(set).observe(h);
      if (bar) new ResizeObserver(set).observe(bar);
      set();"""))
    with ui.element("div").classes("w-full").mark("info-holder") as info_holder:
        info()
    state["info_holder"] = info_holder

    @ui.refreshable
    def answer() -> None:
        """The answer below the sticky bar (its header: answer_head)."""
        store = db()
        it, cs, copy = current()
        if copy is not None and state.get("shown") != (copy, it.key, state["compare"]):
            state["shown"] = (copy, it.key, state["compare"])   # stats: from here, the time goes to this answer
            stats.record(store, "shown", None if state["compare"] else copy, it)
        state["next_item"] = None   # offered below (Enter) once the item is fully confirmed
        if state["compare"]:   # every copy, whatever Hide confirmed says
            compare_view(store, it, store.graded_copies())
            return
        if copy is None and not state["only_todo"]:
            ui.label("No answers to show for this item.")
        elif copy is None:
            nxt = next_to_grade()
            with ui.row().classes("items-center gap-3"):
                ui.icon("check_circle", color="positive", size="sm")
                if nxt is None:
                    ui.label("Every answer is confirmed.")
                    if mode != "tablet":   # a tablet sees Grading only
                        ui.link("Go to Results", "/results")
                else:
                    ui.label(f"{it.label} is fully confirmed.")
                    state["next_item"] = nxt
                    ui.button(f"Next item to grade: {nxt.label}", icon="arrow_forward",
                              on_click=lambda: jump(nxt)).tooltip("Enter")
        if copy is None:
            return
        if not scanned(store, copy, it):   # nothing to grade
            ui.label("The answer should be on a page that is missing from the scan.").classes("text-negative")
            return
        if it.separate:   # nothing cut out of the scan: the score is typed
            separate_panel(store, copy, it)
            return
        marks = g.shown_marks(store, copy, it)
        comments = g.comments_of(store, copy, it)
        hands = g.handwriting_of(store, copy, it)
        views = views_of(copy, it)   # read by answer_head if it wasn't yet
        if not views:
            ui.label("The answer couldn't be cut out of the scan: open the page to grade it.") \
                .classes("text-negative")
        # multiple choice read unclearly: no automatic marks, the corrector decides
        warning = g.answer_warning(store, copy, it)
        if warning:
            with ui.row().classes("items-center gap-2"):
                ui.icon("warning", color="negative")
                ui.label(warning).classes("text-negative font-bold")

        buttons: list = []
        if page_mode(it, views):   # answer pages: one page at a time (the page controls, the comment on the last)
            paged_answer(copy, it, views, marks, comments, hands, buttons)
            model_buttons(buttons)
            return
        rows = row_mode(it, views)
        px_per_mm = DISPLAY[CTX.settings["display"]]
        # one row per area: the images in a column of one width, the longer ones scaled down to fit
        column_mm = min(max(v.w for v in views), ROW_MAX_MM) if rows else None
        # the prompt and its solution as wide as the longest of them (at most 24rem; at least
        # "(no text)"), so that the answers line up
        if rows:
            prompt_w = f"width: min(24rem, {max(10, *(len(p) + len(s) + 3 for p, s in it.areas)) + 2}ch)"
        for view in views:
            on_click = image_mouse(copy, it, view)
            if rows:
                blank_row(view, on_click, buttons, column_mm, prompt_w)
                continue
            # the image at a fixed size (whatever the window); the transcription and comment boxes
            # beside it as a pair, or the whole pair below it when there is no room
            with ui.row().classes("w-full items-start gap-4"):
                with ui.element("div").classes("shrink-0"):
                    # (the wrapper is as large as the image: the live comment box is placed in it, in %)
                    with ui.element("div").classes("relative").style(f"width: {view.w * px_per_mm:.0f}px"):
                        image = ui.interactive_image(media(view.shown), content=svg_overlay(view, marks, comments, hands),
                                                     on_mouse=on_click, sanitize=False
                                                     ).classes("omr-answer-image border cursor-crosshair").style(
                                                         f"width: {view.w * px_per_mm:.0f}px")
                    stampable(image, copy, it, view)

                    def retouch(view=view, image=image) -> None:
                        """After a gap's transcription changes: its zigzag appears or goes."""
                        view.wrong = g.wrong_gaps(db(), copy, it, [gap.n for gap in view.gaps],
                                                  CTX.settings["loose_numbers"], CTX.settings["numbers_fewer_digits"])
                        store = db()   # read again: marks added since are drawn in place (overlay_changed)
                        image.set_content(svg_overlay(view, g.shown_marks(store, copy, it), g.comments_of(store, copy, it),
                                                      g.handwriting_of(store, copy, it)))
                if view.n:
                    tbox = None
                    # transcription and comment as a pair: each box grows with its content; the pair is one
                    # item of the wrapping row (it goes below the image as a whole), its columns stacking
                    # only when the window is narrower than both
                    # the text columns: on the desktop they share the width left beside the image (flex-1, at least
                    # 20rem each; the pair goes below the image as a whole when 2 x 20rem don't fit)
                    side = "w-72" if mode else "flex-1 min-w-[20rem]" if not view.gaps else "w-[27rem]"
                    flexible = not mode and not view.gaps   # (a gap list keeps its own layout)
                    with ui.row().classes("gap-4 items-start" + (" grow " + ("min-w-[42rem]" if ai_tools() else "min-w-[22rem]")
                                                                 if flexible else "" if ai_tools() else " grow")):
                        if view.gaps:   # a fill the gaps: each gap's transcription beside its solution
                            gap_list(copy, it, view, buttons, retouch, transcribe_one=transcribe_one)
                        elif not view.sketch:   # a drawing: commented from its image, not transcribed
                            with ui.column().classes(f"{side} gap-1"):
                                ui.label("Transcription (model, may be wrong: editable)").classes("text-xs text-grey-7")
                                # corrected by hand: Comment then comments on the corrected text
                                tbox = ui.textarea(value=g.transcription(store, copy, it, view.n) or "",
                                                   on_change=lambda e, view=view: g.edit_transcription(
                                                       db(), copy, it, view.n, e.value or "")
                                                   ).classes("w-full text-sm font-mono") \
                                    .props("outlined dense autogrow")
                                highlight_selector = highlighted(it, tbox)
                                with ui.row().classes("items-center gap-1"):
                                    buttons.append(ui.button("Transcribe", icon="subject",
                                                             on_click=lambda view=view: transcribe_one(copy, it, view)
                                                             ).props("flat dense"))
                                    copy_button(lambda tbox=tbox: tbox.value)
                                    highlight_selector()
                        if ai_tools():   # the comment box and its buttons: shown by the AI comment tools switch
                            with ui.column().classes(f"{side} gap-1"):
                                ui.label("Comment (placed with the Comment tool)").classes("text-xs text-grey-7")
                                with ui.row().classes("w-full no-wrap items-start gap-1"):
                                    box = ui.textarea(value=g.draft(store, copy, it, view.n)["text"],
                                                      on_change=lambda e, view=view: comment_edited(e.value, copy, it, view, box)
                                                      ).classes("grow text-sm").props("outlined dense autogrow")
                                    show_verdict(box, copy, it, view)
                                    ui.button(icon="add_comment", on_click=lambda view=view, box=box:
                                              place_comment(copy, it, view, box.value)
                                              ).props("flat dense round").tooltip("Place this comment: then click on the answer")
                                gen = ui.button("Auto comment", icon="auto_awesome").props("flat dense")
                                buttons.append(gen)
                                gen.on_click(lambda view=view, box=box, tbox=tbox, gen=gen:
                                             auto_generate(copy, it, view, box, tbox, gen, refresh=bool(view.gaps),
                                                           refresh_answer=refresh_answer))
        model_buttons(buttons)

    def separate_panel(store, copy: int, it: g.Item) -> None:
        """An answer on a separate sheet: no image; its manual score (or none yet) and the button
        that types or edits it (as the Manual score button)."""
        manual = g.manual_score(store, copy, it)
        with ui.card().classes("w-full max-w-2xl").props("flat bordered").mark("separate-sheet"):
            with ui.row().classes("items-center gap-3 no-wrap"):
                ui.icon("description", color="primary", size="md")
                with ui.column().classes("gap-0"):
                    ui.label("Answered on a separate sheet").classes("font-bold")
                    ui.label("Grade it on the sheet, then type its score here; Confirm once it is typed.") \
                        .classes("text-sm text-grey-8")
            with ui.row().classes("items-center gap-3"):
                if manual is None:
                    ui.label("No score yet").classes("text-grey-7")
                else:
                    ui.label(f"{manual:g} / {it.weight:g} w.pts").classes("text-xl font-bold text-primary")
                ui.button("Type the score" if manual is None else "Edit the score", icon="bolt",
                          on_click=lambda: toggle_manual(copy, it, refresh_answer, state, confirm_manual)) \
                    .props("outline color=primary").tooltip("The manual score (d)")
                if manual is not None:
                    def remove() -> None:
                        g.set_manual_score(db(), copy, it, None)   # no longer confirmed either
                        refresh_answer()
                    ui.button("Remove the score", icon="delete", on_click=remove) \
                        .props("outline color=negative").mark("remove-score")

    def highlighted(it: g.Item, tbox: ui.textarea, tall: bool = False) -> Callable[[], None]:
        """Syntax highlighting for a transcription box: a CodeMirror twin of `tbox`, shown in its place while the
        question's language (TRANSCRIPTION_LANGUAGE) is not Off. `tbox` stays the field everything reads and saves; the
        two are kept equal. Returns what adds the language selector, to call in the row of buttons."""
        lang = TRANSCRIPTION_LANGUAGE.get(it.key, "")
        twin = ui.codemirror(tbox.value or "", language=lang or None, line_wrapping=True,
                             on_change=lambda e: tbox.set_value(e.value or "") if (e.value or "") != (tbox.value or "")
                             else None).classes("w-full omr-trans" + (" omr-trans-tall" if tall else ""))
        twin.set_visibility(bool(lang))
        tbox.set_visibility(not lang)
        tbox.on_value_change(lambda e: twin.set_value(e.value or "") if (e.value or "") != (twin.value or "") else None)

        def chosen(value: str | None) -> None:
            TRANSCRIPTION_LANGUAGE[it.key] = value or ""
            twin.set_language(value or None)
            twin.set_visibility(bool(value))
            tbox.set_visibility(not value)

        def selector() -> None:
            ui.select(HIGHLIGHT_LANGUAGES, label="Code language", value=lang, on_change=lambda e: chosen(e.value)) \
                .props("dense borderless options-dense").classes("w-28 text-xs").mark("highlight-language") \
                .tooltip("Syntax highlighting of the transcription (kept for this question until the app restarts)")
        return selector

    def paged_answer(copy: int, it: g.Item, views: list, marks, comments, hands, buttons: list) -> None:
        """An item made of answer pages (page_mode): one page at a time, its transcription to the right of
        it; the arrows turn the page (no key: they would clash with the others); the corner button opens
        the page in a dialog (read-only: the marks are made on the page here). The comment is only on the
        last page: Auto comment writes it from every page's transcription."""
        store = db()
        shown = state.setdefault("page_of", {})
        key = (copy, it.key)
        index = max(0, min(shown.get(key, 0), len(views) - 1))
        view, last = views[index], index == len(views) - 1
        px_per_mm = DISPLAY[CTX.settings["display"]]
        folds = state.setdefault("page_folds", {"transcription": True, "comment": True})   # kept while the page is open

        def turn(delta: int) -> None:
            shown[key] = max(0, min(len(views) - 1, index + delta))
            answer.refresh()

        on_click = image_mouse(copy, it, view)

        with ui.row().classes("w-full items-start gap-4" + ("" if mode else " no-wrap")):
            # the page never taller than the window (below the sticky bars): scrollbars instead
            with ui.element("div").classes("min-w-0").style("max-width: 100%; overflow: auto; max-height: calc(100vh - 16rem)"):
                with ui.element("div").classes("relative").style(f"width: {view.w * px_per_mm:.0f}px; max-width: 100%"):
                    image = ui.interactive_image(media(view.shown), content=svg_overlay(view, marks, comments, hands),
                                                 on_mouse=on_click, sanitize=False
                                                 ).classes("omr-answer-image border cursor-crosshair").style(
                                                     f"width: {view.w * px_per_mm:.0f}px; max-width: 100%")
                stampable(image, copy, it, view)
            # two cards, one above the other, taking the width the page leaves
            with ui.column().classes("grow min-w-0 gap-3").style("min-width: 18rem"):
                # above the transcription card: the page to open larger, then the arrows turning the page
                with ui.row().classes("items-center gap-1"):
                    ui.button(icon="fullscreen",
                              on_click=lambda: zoom_dialog(view, marks, comments, hands, (0.5, 0.0), 1.0, big=big)) \
                        .props("flat dense" + big).mark("page-zoom") \
                        .tooltip("Open this page in a dialog, larger (to look at: the marks are made on the page)")
                    ui.button(icon="chevron_left", on_click=lambda: turn(-1)) \
                        .props("flat dense" + big + ("" if index else " disable")).mark("page-prev") \
                        .tooltip("Previous page")
                    ui.label(f"Page {index + 1} / {len(views)}").classes("font-bold").mark("page-number")
                    ui.button(icon="chevron_right", on_click=lambda: turn(1)) \
                        .props("flat dense" + big + ("" if not last else " disable")).mark("page-next") \
                        .tooltip("Next page")
                if not view.sketch:
                    with ui.card().classes("w-full p-0").props("flat bordered").mark("page-transcription"):
                        with ui.expansion("Transcription (model, may be wrong: editable)", icon="subject",
                                          value=folds["transcription"],
                                          on_value_change=lambda e: folds.update(transcription=e.value)) \
                                .classes("w-full").props("dense header-class='px-3 text-sm font-bold'"):
                            with ui.column().classes("w-full gap-1 px-3 pb-2"):
                                page_box = ui.textarea(value=g.transcription(store, copy, it, view.n) or "",
                                            on_change=lambda e: g.edit_transcription(db(), copy, it, view.n, e.value or "")
                                            ).classes("w-full text-sm font-mono") \
                                    .props('outlined dense autogrow input-style="min-height: 12rem; max-height: 40vh"')
                                highlight_selector = highlighted(it, page_box, tall=True)
                                with ui.row().classes("items-center gap-1"):
                                    buttons.append(ui.button("Transcribe", icon="subject",
                                                             on_click=lambda: transcribe_one(copy, it, view)).props("flat dense"))
                                    copy_button(lambda: page_box.value)
                                    highlight_selector()
                if not last and ai_tools():
                    ui.label("The comment is on the last page.").classes("text-xs text-grey-7")
                if last and ai_tools():   # the comment: shown by the AI comment tools switch
                    with ui.card().classes("w-full p-0").props("flat bordered").mark("page-comment"):
                        with ui.expansion("Comment (placed with the Comment tool)", icon="comment",
                                          value=folds["comment"],
                                          on_value_change=lambda e: folds.update(comment=e.value)) \
                                .classes("w-full").props("dense header-class='px-3 text-sm font-bold'"):
                            with ui.column().classes("w-full gap-1 px-3 pb-2"):
                                with ui.row().classes("w-full no-wrap items-start gap-1"):
                                    box = ui.textarea(value=g.draft(store, copy, it, view.n)["text"],
                                                      on_change=lambda e: comment_edited(e.value, copy, it, view, box)
                                                      ).classes("grow text-sm").props("outlined dense autogrow")
                                    show_verdict(box, copy, it, view)
                                    ui.button(icon="add_comment",
                                              on_click=lambda: place_comment(copy, it, view, box.value)) \
                                        .props("flat dense round").tooltip("Place this comment: then click on the answer")
                                gen = ui.button("Auto comment", icon="auto_awesome").props("flat dense") \
                                    .tooltip("Written from the transcription of every page")
                                buttons.append(gen)
                                gen.on_click(lambda: auto_generate_pages(copy, it, views, box, gen))

    def blank_row(view: View, on_click, buttons: list, column_mm: float, prompt_w: str) -> None:
        """One blank of a list of them (row_mode), compact: the prompt, its solution in green
        parentheses and the answer on one line, never wrapped; below the answer, Transcribe and
        Auto comment (icons only), the comment on one line and its Place inline button. No
        transcription box: Transcribe shows it in a dialog (made first if missing), Auto comment
        uses it silently; the comment is edited on its line, or in a dialog (the edit button)."""
        store = db()
        it, _, copy = current()
        marks, comments = g.shown_marks(store, copy, it), g.comments_of(store, copy, it)
        hands = g.handwriting_of(store, copy, it)
        prompt, solution = it.areas[view.n - 1]
        px_per_mm = DISPLAY[CTX.settings["display"]]
        with ui.column().classes("w-full gap-1 border-b pb-1"):
            with ui.row().classes("w-full items-center no-wrap gap-2"):
                with ui.row().classes("shrink-0 items-baseline gap-1 text-sm").style(prompt_w):
                    ui.markdown(math_md(prompt or "_(no text)_"))
                    ui.markdown(math_md(f"({solution or '_no solution_'})")).classes("text-green-9")
                with ui.element("div").classes("min-w-0 grow"):   # the rest of the line: a long answer shrinks
                    with ui.element("div").classes("relative").style(
                            f"width: {min(view.w, column_mm) * px_per_mm:.0f}px; max-width: 100%"):
                        stampable(ui.interactive_image(media(view.shown), content=svg_overlay(view, marks, comments, hands),
                                             on_mouse=on_click, sanitize=False
                                             ).classes("omr-answer-image border cursor-crosshair").style(
                                                 f"width: {min(view.w, column_mm) * px_per_mm:.0f}px; max-width: 100%"),
                                  copy, it, view)
            with ui.row().classes("w-full items-center no-wrap gap-1"):   # the whole width, the comment growing
                if not view.sketch:
                    shown = ui.button(icon="subject").props("flat dense round" + big) \
                        .tooltip("The transcription (made if missing; used by Auto comment)")
                    shown.on_click(lambda: transcription_dialog(copy, it, view, shown))
                    buttons.append(shown)
                if ai_tools():   # the comment line and its buttons: shown by the AI comment tools switch
                    gen = ui.button(icon="auto_awesome").props("flat dense round" + big).tooltip("Auto comment")
                    buttons.append(gen)
                    gen.on_click(lambda: auto_generate(copy, it, view, box, None, gen, refresh_answer=refresh_answer))
                    # the draft on one line, or in a dialog for a longer one; g.set_draft as the comment box does
                    box = ui.input(value=g.draft(store, copy, it, view.n)["text"], placeholder="Comment",
                                   on_change=lambda e: comment_edited(e.value, copy, it, view, box)) \
                        .classes("text-sm").style("flex: 1 1 0; min-width: 0").props("outlined dense")
                    show_verdict(box, copy, it, view)
                    ui.button(icon="edit", on_click=lambda: comment_text_dialog(it, box)) \
                        .props("flat dense round" + big).tooltip("Edit the comment in a larger box")
                    ui.button(icon="add_comment", on_click=lambda: place_comment(copy, it, view, box.value)) \
                        .props("flat dense round" + big).tooltip("Place this comment: then click on the answer")

    async def transcription_dialog(copy: int, it: g.Item, view: View, button) -> None:
        """A blank's transcription in a dialog, editable (Auto comment comments on it), made first
        if missing; Transcribe again asks the model anew."""
        stats.record(db(), "transcription-opened", copy, it, n=view.n,
                     offered=g.transcription(db(), copy, it, view.n) is not None)
        if g.transcription(db(), copy, it, view.n) is None:
            button.props("loading")
            try:
                await transcribe_one(copy, it, view, redraw=False)
            finally:
                button.props(remove="loading")
        with ui.dialog() as dialog, ui.card().classes("w-[40rem] max-w-full"):
            ui.label(f"Transcription of {it.label}, copy {copy} (model, may be wrong: editable)").classes("font-bold")
            text = ui.textarea(value=g.transcription(db(), copy, it, view.n) or "",
                               on_change=lambda e: g.edit_transcription(db(), copy, it, view.n, e.value or "")) \
                .classes("w-full font-mono").props("outlined autogrow")

            async def again() -> None:
                await transcribe_one(copy, it, view, redraw=False)
                text.set_value(g.transcription(db(), copy, it, view.n) or "")
            with ui.row().classes("w-full"):
                model_buttons([ui.button("Transcribe again", icon="subject", on_click=again).props("flat")])
                ui.space()
                ui.button("Close", on_click=dialog.close).props("flat")
        open_once(dialog)

    def comment_text_dialog(it: g.Item, box) -> None:
        """A blank's comment line, edited in a dialog: Save writes it back to the line (and the draft)."""
        with ui.dialog() as dialog, ui.card().classes("w-[40rem] max-w-full"):
            ui.label(f"Comment on {it.label}").classes("font-bold")
            text = ui.textarea(value=box.value or "").classes("w-full").props("outlined autogrow autofocus")
            with ui.row().classes("w-full"):
                ui.space()
                ui.button("Cancel", on_click=dialog.close).props("flat")
                ui.button("Save", on_click=lambda: (box.set_value(text.value or ""), dialog.close()))
        open_once(dialog)

    def image_mouse(copy: int, it: g.Item, view: View):
        """The click handler of an answer's image: a click (a tap) uses the tool there. A drag is not a click
        (the page's script, ghost_script, sends it as omr_drag: dragged)."""
        def handle(e: events.MouseEventArguments) -> None:
            use_tool(copy, it, view, e.image_x, e.image_y, e.sender.parent_slot.parent, shift=e.shift, image=e.sender)
        return handle

    def use_tool(copy: int, it: g.Item, view: View, px: float, py: float, host=None,
                 end: tuple[float, float] | None = None, shift: bool = False, image=None) -> None:
        """A tap on an answer at (px, py) of its image, in Grading or Compare: the chosen tool.
        `host` is the element holding the image (the live comment box goes in it). `end`: where a drag
        from (px, py) was released (X and ~: a dashed segment, the mark just before its start)."""
        x, y = view.to_page(px, py)
        close_gap_bar()   # a bar left open by an earlier click: any click closes it
        zero = g.is_zero(db(), copy, it)
        gap = None if end is not None else next((gp for gp in view.gaps if gp.n in view.wrong and not zero
                    and gp.x <= x <= gp.x + gp.w and gp.y <= y <= gp.y + gp.h), None)
        if gap is not None and host is not None:   # a click on a blue zigzag's gap: what to do with it
            gap_bar(copy, it, view, gap, px, py, host)
            return
        if state["tool"] in ("X", "~"):
            if g.manual_score(db(), copy, it) is not None:
                ui.notify("Manual score: no marks (remove it to mark)", timeout=1500)
                return
            segment = (x, y, *view.to_page(*end)) if end is not None else None
            done(("mark", g.add_mark(db(), copy, it, view.page, x, y, state["tool"], segment, within=view.bounds())))
            if shift and end is None and host is not None:
                # Shift+tap: the mark and, to the right of it, the box of an inline comment. The mark is drawn at
                # once on the image (its overlay, in place: the answer isn't rebuilt, the box lives in it); the
                # rest of the answer (score, bars) is drawn again when the box closes, kept or cancelled
                if image is not None:
                    store = db()
                    image.set_content(svg_overlay(view, g.shown_marks(store, copy, it), g.comments_of(store, copy, it),
                                                  g.handwriting_of(store, copy, it)))
                live_comment(copy, it, view, x + MARK_COMMENT_DX_MM, y - MARK_COMMENT_DY_MM, host, redraw_always=True,
                             mode=mode, redraw=redraw)
            else:
                overlay_changed(copy, it, view, image)
        elif state["tool"] in ("comment", "note"):
            near = [c for c in g.comments_of(db(), copy, it)
                    if c["page"] == view.page and abs(c["x"] - x) + abs(c["y"] - y) < 6]
            existing = near[0] if near else None
            if state["tool"] == "comment" and existing is None and state.get("prefill"):
                text, sug = state.pop("prefill")   # sent by the Place button: put as it is, no box
                show_ghost_text(None)
                g.add_comment(db(), copy, it, view.page, x, y, text, "inline", suggestion=sug, save=False)
                redraw(copy)
            elif state["tool"] == "comment" and host is not None and (existing is None or existing["mode"] == "inline"):
                live_comment(copy, it, view, x, y, host, existing, mode=mode, redraw=redraw)   # written there, on the image
            else:   # a note (numbered), or a numbered comment to edit: the dialog
                comment_dialog(copy, it, view, x, y, existing,
                               "numbered" if state["tool"] == "note" else "inline", redraw=redraw)
        elif state["tool"] == "pen":
            handwriting_dialog(copy, it, view, big=big, state=state, done=done, redraw=redraw)
        elif state["tool"] == "zoom":
            store = db()
            zoom_dialog(view, g.shown_marks(store, copy, it), g.comments_of(store, copy, it),
                        g.handwriting_of(store, copy, it), (px / (view.w * PX_PER_MM), py / (view.sh * PX_PER_MM)),
                        big=big)
        elif state["tool"] == "erase":
            erase_near(copy, it, view, x, y, image)
        # the finger: nothing

    def close_gap_bar() -> None:
        bar = state.pop("gap_bar", None)
        if bar is not None and not bar.is_deleted:
            bar.delete()

    def gap_bar(copy: int, it: g.Item, view: View, gap: View, px: float, py: float, host) -> None:
        """A small bar of buttons at the click on a gap's blue zigzag: X or ~ mark the gap (as if dragged
        along its blue line, from end to end: the mark before the line's start) and the zigzag goes; the green tick replaces it with a tick (on screen
        only, never printed or counted). Either way the gap is remembered (g.review_gap) and a new
        transcription doesn't bring the zigzag back; erasing the mark or the tick brings it back. Marks
        are added even with a manual score (they are shown, not counted)."""
        def choose(kind: str | None) -> None:
            close_gap_bar()
            mark_id = None
            if kind:
                state["copy"] = copy
                # as if dragged along the blue line, from its left end to its right end (the zigzag's own ends)
                line_y = zigzag_y(gap.y, gap.h)
                pad = CTX.layout.gap_pad_mm
                mark_id = g.add_mark(db(), copy, it, view.page, 0, 0, kind,
                                     segment=(gap.x + pad, line_y, gap.x + gap.w - pad, line_y))
                done(("mark", mark_id))
            g.review_gap(db(), copy, it, gap.n, mark_id)
            if not kind:
                state["copy"] = copy
                done(("tick", gap.n))
            redraw(copy)
        left = min(max(100 * px / (view.w * PX_PER_MM), 0), 100)
        top = min(max(100 * py / (view.sh * PX_PER_MM), 0), 95)
        with host:
            with ui.row().classes("absolute no-wrap gap-1 bg-white shadow-2 rounded-borders p-1").style(
                    f"left: {left:.2f}%; top: {top:.2f}%; z-index: 20").mark("gap-bar") as bar:
                outline = "outline dense no-caps color=grey-7"
                for label, kind, tip, mark in (("X", "X", "1 error", "gap-bar-X"), ("~", "~", "½ error", "gap-bar-tilde")):
                    with ui.button(on_click=lambda kind=kind: choose(kind)).props(outline).classes("w-12") \
                            .tooltip(tip).mark(mark):
                        ui.label(label).style("color: #d00; font-weight: bold; font-size: 1rem")
                with ui.button(on_click=lambda: choose(None)).props(outline).classes("w-12") \
                        .tooltip("Tick: replaces the blue line (on screen only; erase the tick to bring it back)") \
                        .mark("gap-bar-tick"):
                    ui.icon("check").style(f"color: {TICK_GREEN}; font-size: 1.4rem; font-weight: bold")
        state["gap_bar"] = bar
        # a click anywhere outside the bar closes it (the image's own clicks close it too, in use_tool)
        ui.run_javascript(f"""
            const close = (ev) => {{
              const bar = document.getElementById('c{bar.id}');
              if (bar && bar.contains(ev.target)) return;
              document.removeEventListener('pointerdown', close, true);
              emitEvent('gap_bar_outside', {{id: {bar.id}}});
            }};
            setTimeout(() => document.addEventListener('pointerdown', close, true), 0);
        """)

    def outside_gap_bar(e) -> None:
        """A click outside the bar (JS above): closes it, if it is still the bar that was open."""
        bar = state.get("gap_bar")
        if bar is not None and bar.id == e.args.get("id"):
            close_gap_bar()
    ui.on("gap_bar_outside", outside_gap_bar)

    def redraw(copy: int) -> None:
        """After a change on `copy`: in Compare only its row, else the answer and its header."""
        row = state.get("compare_rows", {}).get(copy) if state["compare"] else None
        (row.refresh if row else refresh_answer)()

    def overlay_changed(copy: int, it: g.Item, view: View, image=None) -> None:
        """After a mark is added (a tap, a drag, the Stamp pen) or something erased: the image keeps its
        place and only its overlay is drawn again (a fill the gaps: its zigzags computed again, an erased
        gap mark or tick brings one back), then the header (score, life bar); rebuilding the answer
        reloaded the scan, a flicker. In Compare, or without the image, the usual redraw."""
        if image is None or state["compare"]:
            redraw(copy)
            return
        store = db()
        if view.gaps:
            view.wrong = g.wrong_gaps(store, copy, it, [gap.n for gap in view.gaps],
                                      CTX.settings["loose_numbers"], CTX.settings["numbers_fewer_digits"])
        image.set_content(svg_overlay(view, g.shown_marks(store, copy, it), g.comments_of(store, copy, it),
                                      g.handwriting_of(store, copy, it)))
        remember_view()
        answer_head.refresh()

    stamps: dict[int, tuple] = {}   # data-stamp key -> (copy, item, view, image) of an answer image shown

    def stampable(element, copy: int, it: g.Item, view: View):
        """Lets the Stamp pen (tablet) find which answer an image shows."""
        if len(stamps) > 1000:
            stamps.clear()
        key = len(stamps) + 1 + max(stamps, default=0)
        stamps[key] = (copy, it, view, element)
        return element.props(f"data-stamp={key}")

    def stamped(e) -> None:
        """The Stamp pen wrote on an answer (JS: omr_stamp): one stroke a ~, two an X, placed at the
        middle of the writing, like a tapped mark."""
        a = e.args
        found = stamps.get(a.get("key"))
        if not found or state["tool"] != "stamp" or state.get("locked"):
            return
        copy, it, view, image = found
        px, py = a["cx"] * view.w * PX_PER_MM, a["cy"] * view.sh * PX_PER_MM
        x, y = view.to_page(px, py)
        if a["n"] == 1 and max(a["w"] * view.w, a["h"] * view.sh) < STAMP_MIN_MM and not g.is_zero(db(), copy, it):
            gap = next((gp for gp in view.gaps if gp.n in view.wrong
                        and gp.x <= x <= gp.x + gp.w and gp.y <= y <= gp.y + gp.h), None)
            if gap is not None:   # a pen tap on a blue zigzag's gap: its bar, as a tap of any other tool
                close_gap_bar()
                state["copy"] = copy
                gap_bar(copy, it, view, gap, px, py, image.parent_slot.parent)
                return
        kind = stamp_kind(a["n"], a["w"] * view.w, a["h"] * view.sh)
        if kind is None or g.manual_score(db(), copy, it) is not None:
            return
        state["copy"] = copy
        done(("mark", g.add_mark(db(), copy, it, view.page, x, y, kind, within=view.bounds())))
        overlay_changed(copy, it, view, image)
    if mode:
        ui.on("omr_stamp", stamped)

    def dragged(e) -> None:
        """A drag on an answer with the X or ~ tool (JS: omr_drag, ghost_script), in Grading or Compare: the mark
        and its dashed segment."""
        a = e.args
        found = stamps.get(a.get("key"))
        if not found or state["tool"] not in ("X", "~") or state.get("locked"):
            return
        copy, it, view, image = found
        state["copy"] = copy
        w, h = view.w * PX_PER_MM, view.sh * PX_PER_MM
        use_tool(copy, it, view, a["x0"] * w, a["y0"] * h, end=(a["x1"] * w, a["y1"] * h), image=image)
    ui.on("omr_drag", dragged)

    def compare_view(store, it: g.Item, cs: list[int]) -> None:
        """Compare: the item's answer in every copy (Hide confirmed doesn't apply), one below the
        other, graded there with the same tools; each copy's line: open it alone, its life bar,
        and at the right 0 points and Confirm as switches. A change redraws only that copy's row.
        The images load as they scroll into view (the tap's place computed in the browser)."""
        px_per_mm = DISPLAY[CTX.settings["display"]]
        state["compare_rows"] = {}

        def open_copy(c: int) -> None:
            state["copy"] = c
            if c not in item_copies():   # a confirmed answer, hidden in the grading view: shown
                state["hide_switch"].set_value(False)
            compare.set_value(False)   # its on_change redraws

        def tapped(c: int, view: View, e) -> None:
            state["copy"] = c   # the copy worked on: undo, and the one shown on leaving Compare
            fx, fy, *modifiers = e.args   # the browser adds whether Shift was held
            use_tool(c, it, view, fx * view.w * PX_PER_MM, fy * view.sh * PX_PER_MM, e.sender,
                     shift=bool(modifiers and modifiers[0]), image=FigureOverlay(e.sender, view))   # the mark drawn before the box opens

        def switched(c: int, what: str, on: bool) -> None:
            state["copy"] = c
            (g.set_zero if what == "zero" else g.set_done)(db(), c, it, on)
            redraw(c)

        for c in cs:
            @ui.refreshable
            def row(c: int = c) -> None:
                store = db()
                sh = g.sheet(store, c)
                st = g.student(store, sh["identifier"]) if sh and state["names"] else None
                with ui.column().classes("w-full max-w-7xl gap-1 pb-3 border-b").mark(f"compare-{c}"):
                    with ui.row().classes("w-full items-center gap-2 no-wrap"):
                        ui.button(icon="open_in_full", on_click=lambda: open_copy(c)) \
                            .props("flat dense round" + big).mark(f"open-{c}").tooltip("Grade it alone")
                        ui.label(f"Copy {c}").classes("font-bold")
                        if st:
                            ui.label(f"{st['first_name']} {st['last_name']}").classes("text-grey-8")
                        if not scanned(store, c, it):
                            ui.label("page missing from the scan").classes("text-sm text-negative")
                            return
                        score = g.sheet_score(store, c, [it])
                        points = score.items[it.key]
                        manual = g.manual_score(store, c, it)
                        if it.separate:   # on a separate sheet: the manual score only, no bar
                            ui.icon("description", color="primary" if manual is not None else "grey-6",
                                    size="sm").classes("ml-4 shrink-0").tooltip("Answered on a separate sheet")
                        elif manual is not None:   # a manual score: a lightning in place of the bar
                            ui.icon("bolt", color="primary", size="sm").classes("ml-4 shrink-0") \
                                .tooltip("Manual score: the marks don't count")
                        elif hearts_style():
                            with ui.element("div").classes("ml-4 shrink-0"):
                                ui.html(life_hearts(score.errors[it.key], it.error_budget, 2), sanitize=False)
                                ui.tooltip(f"{score.errors[it.key]:g} / {it.error_budget:g} errors")
                        else:
                            with ui.element("div").classes("w-32 h-2 rounded-full bg-red-5 overflow-hidden ml-4 shrink-0"):
                                ui.element("div").classes("h-full bg-positive").style(
                                    f"width: {100 * points / it.weight if it.weight else 100:.1f}%")
                                ui.tooltip(f"{score.errors[it.key]:g} / {it.error_budget:g} errors")
                        if it.separate and manual is None:
                            ui.label("no score yet").classes("text-sm text-grey-7")
                        elif hearts_style() and manual is None:
                            if not mode:
                                ui.label(life_label(score.errors[it.key], it.error_budget, points)).classes("text-sm")
                        else:
                            ui.label(f"{points:.2f} / {it.weight:g} w.pts").classes("text-sm")
                        # multiple choice read unclearly: the same warning as in the single view, shorter (its full
                        # text in the tooltip)
                        warning = g.answer_warning(store, c, it)
                        if warning:
                            with ui.row().classes("items-center gap-1 no-wrap ml-2").mark(f"warning-{c}"):
                                ui.icon("warning", color="negative", size="xs")
                                ui.label("automatic reading not reliable").classes("text-sm text-negative font-bold")
                                ui.tooltip(warning)
                        ui.space()
                        bookmark_button(c, it, "dense" + big, f"bookmark-{c}")
                        ui.button(icon="bolt", on_click=lambda: toggle_manual(c, it, lambda: redraw(c), state, confirm_manual)) \
                            .props(("unelevated color=primary" if manual is not None else "outline color=grey-8")
                                   + " dense" + big).mark(f"manual-{c}") \
                            .tooltip("Type the score of this answer, in place of the marks")
                        if not it.separate:
                            zero = g.is_zero(store, c, it)
                            zero_button(zero, manual is not None, "dense" + big, "", f"zero-{c}",
                                        lambda zero=zero: switched(c, "zero", not zero))
                        ui.switch("Confirm", value=score.status[it.key] == "done",
                                  on_change=lambda e: switched(c, "done", e.value)) \
                            .props("dense color=positive" + ("" if g.can_confirm(store, c, it) else " disable"))
                    if it.separate:   # nothing cut out: no image
                        return
                    views = views_of(c, it)
                    if not views:
                        ui.label("Not read yet: open it to read it.").classes("text-sm text-grey-7")
                    marks, comments = g.shown_marks(store, c, it), g.comments_of(store, c, it)
                    hands = g.handwriting_of(store, c, it)
                    for view in views:
                        # the overlay in the grading view's coordinates (PX_PER_MM), over a lazy image;
                        # a tap sends its place as a share of the figure's size
                        stampable(answer_figure(view, marks, comments, hands, f"{view.w * px_per_mm:.0f}px"), c, it, view) \
                            .style("max-width: 100%").classes("cursor-crosshair omr-answer-image").mark(f"figure-{c}") \
                            .on("click", lambda e, view=view: tapped(c, view, e),
                                js_handler="(e) => { const r = e.currentTarget.getBoundingClientRect(); "
                                           "emit((e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height, e.shiftKey); }")
            row()
            state["compare_rows"][c] = row

        def confirm_all() -> None:
            """Confirms every answer shown that can be confirmed and isn't yet (as each row's Confirm switch)."""
            store = db()
            todo = [c for c in cs if scanned(store, c, it) and g.can_confirm(store, c, it)
                    and g.sheet_score(store, c, [it]).status[it.key] != "done"]
            for c in todo:
                state["copy"] = c
                g.set_done(store, c, it, True)
                redraw(c)
            ui.notify(f"{len(todo)} answer{'s' * (len(todo) != 1)} confirmed", type="positive")
        with ui.row().classes("w-full max-w-7xl justify-end pb-3"):   # after the last answer
            ui.button("Confirm all", icon="done_all", on_click=confirm_all).props("outline color=positive") \
                .mark("compare-confirm-all")

    def done(action: tuple[str, int]) -> None:
        """An action on the current answer, for undo: ("mark", id) or ("hand", id)."""
        state.setdefault("actions", {}).setdefault((state["copy"], state["item"].key), []).append(action)

    def undo_mark() -> None:
        """The answer's last action undone (the undo button, z): a mark or a handwriting added
        here; with none, its last X or ~ mark."""
        if state["copy"] is None:
            return
        copy, it = state["copy"], state["item"]
        actions = state.setdefault("actions", {}).get((copy, it.key), [])
        # (with a manual score the marks stay shown but don't count: none undone by the history)
        marks = set() if g.manual_score(db(), copy, it) is not None else {m["id"] for m in g.marks_of(db(), copy, it)}
        hands = {h["id"] for h in g.handwriting_of(db(), copy, it)}
        ticks = g.gap_ticks(db(), copy, it)
        while actions:   # skipping those erased meanwhile
            kind, ident = actions.pop()
            if ident in {"mark": marks, "tick": ticks}.get(kind, hands):
                if kind == "tick":
                    g.unreview_gap(db(), copy, it, ident)
                else:
                    (g.delete_mark if kind == "mark" else g.delete_handwriting)(db(), ident)
                redraw(copy)
                return
        made = [m for m in g.shown_marks(db(), copy, it) if m["kind"] in ("X", "~")]
        if not made:
            ui.notify("Nothing to undo", timeout=800)
            return
        g.delete_mark(db(), made[-1]["id"])
        redraw(copy)

    def erase_near(copy: int, it: g.Item, view: View, x: float, y: float, image=None) -> None:
        page = view.page
        store = db()
        near = [(math.hypot(m["x"] - x, m["y"] - y), "mark", m["id"]) for m in g.shown_marks(store, copy, it)
                if m["page"] == page and m["kind"] != g.MANUAL]
        near += [(math.hypot(c["x"] - x, c["y"] - y), "comment", c["id"]) for c in g.comments_of(store, copy, it)
                 if c["page"] == page]
        ticks = g.gap_ticks(store, copy, it)   # the green ticks of the gaps: erased like a mark
        near += [(math.hypot(c["x"] + c["w"] / 2 - x, zigzag_y(c["y"], c["h"]) - y), "tick", c["n"])
                 for c in g.crops_of(store, copy, it) if c["n"] in ticks and c["page"] == page]
        near = [n for n in near if n[0] < ERASE_RADIUS_MM]   # the disk the eraser shows under the pointer
        if not near:   # a handwriting goes whole, when the tap touches its ink
            hand = g.handwriting_at(store, copy, it, page, x, y)
            if hand is None:
                ui.notify("Nothing to erase here", timeout=800)
            else:
                g.delete_handwriting(store, hand)
                overlay_changed(copy, it, view, image)
            return
        _, kind, ident = min(near)
        if kind == "tick":
            g.unreview_gap(store, copy, it, ident)
        else:
            (g.delete_mark if kind == "mark" else g.delete_comment)(store, ident)
        overlay_changed(copy, it, view, image)

    def place_comment(copy: int, it: g.Item, view: View, text: str) -> None:
        """The comment box's text as a comment: the Comment tool, its next click on an answer puts
        that text there as it is, with no box (the box on the page keeps its text)."""
        if not (text or "").strip():
            ui.notify("Empty comment", timeout=800)
            return
        draft = g.draft(db(), copy, it, view.n)
        # still the generated text (maybe edited): record the model and its raw output
        sug = (draft["model"], draft["raw"]) if draft["model"] else None
        state["prefill"] = (text, sug)
        show_ghost_text(text)
        tool.set_value("comment")
        ui.notify("Click on the answer where the comment goes", timeout=2500)

    def comment_edited(text: str | None, copy: int, it: g.Item, view: View, box) -> None:
        g.set_draft(db(), copy, it, view.n, text or "")
        show_verdict(box, copy, it, view)

    async def auto_generate_pages(copy: int, it: g.Item, views: list, box, button) -> None:
        """Auto comment of an item of answer pages: written from the transcription of every page (each made
        if missing), joined, and put in the comment box of the last page."""
        job = claim_model("comment", f"{it.label}, copy {copy}", 1)
        if not job:
            return
        button.props("loading")
        try:
            texts = [await transcription_of(copy, it, v) for v in views if not v.sketch]
            sug, _ = await generate_comment(copy, it, views[-1], "\n\n".join(t.strip() for t in texts if t and t.strip()))
            box.set_value(sug)
            show_verdict(box, copy, it, views[-1])
            job["done"] = 1
        except OllamaCancelled:
            job["cancel"] = True
        except OllamaTimeout as e:
            job["error"] = "timed out"
            ui.notify(f"The model timed out: {e} (timeouts in Settings)", type="warning")
        except (OllamaError, ValueError) as e:
            job["error"] = "model not available"
            ui.notify(f"Model not available: {e}", type="negative")
        finally:
            job["running"] = False
            button.props(remove="loading")

    async def transcribe_one(copy: int, it: g.Item, view: View, redraw: bool = True) -> None:
        job = claim_model("transcribe", f"{it.label}, copy {copy}", 1)
        if not job:
            return
        try:
            await transcription_of(copy, it, view, again=True)
            job["done"] = 1
        except OllamaCancelled:
            job["cancel"] = True
        except OllamaTimeout as e:
            job["error"] = "timed out"
            ui.notify(f"Transcription timed out: {e} (timeout in Settings)", type="warning")
        except OllamaError as e:
            job["error"] = "model not available"
            ui.notify(f"Model not available: {e}", type="negative")
        finally:
            job["running"] = False
        if redraw:
            refresh_answer()

    def shortcuts_dialog() -> None:
        with ui.dialog() as dialog, ui.card():
            ui.label("Keyboard shortcuts").classes("text-lg font-bold")
            with ui.grid(columns=2).classes("gap-x-6 gap-y-1"):
                for keys, what in SHORTCUTS:
                    ui.label(keys).classes("font-mono font-bold")
                    ui.label(what)
            ui.label("Not while typing in a comment or transcription box.").classes("text-xs text-grey-7")
            ui.button("Close", on_click=dialog.close).props("flat")
        # the shortcuts are off while the list is shown (Esc or Close closes it)
        state["shortcuts_open"] = True
        dialog.on_value_change(lambda e: state.update(shortcuts_open=e.value))
        open_once(dialog)

    async def on_key(e: events.KeyEventArguments) -> None:
        if not e.action.keydown or state.get("shortcuts_open") or state.get("manual_open") or state.get("locked") \
                or client.id in PAUSED:
            return
        key = str(e.key.name if hasattr(e.key, "name") else e.key)
        if e.action.repeat and not key.startswith("Arrow"):
            return   # a key held down repeats only the arrows: a shortcut acts once per press
        if (e.modifiers.ctrl or e.modifiers.meta) and not e.modifiers.alt and not e.modifiers.shift and key in ("z", "Z"):
            undo_mark()   # Ctrl+Z (⌘Z): like the Undo button (not in a text box: ui.keyboard skips those)
        elif e.modifiers.ctrl or e.modifiers.meta or e.modifiers.alt:
            return   # the browser's own shortcuts (copy, reload...)
        elif key == "Backspace":
            undo_mark()
        elif key in ("h", "H"):
            shortcuts_dialog()
        elif key == "v":
            compare.set_value(not state["compare"])
        elif key in ("ArrowDown", "ArrowUp"):
            arrow(step_item, 1 if key == "ArrowDown" else -1)
        elif key in TOOL_KEYS:
            tool.set_value(TOOL_KEYS[key])
        elif key == "z":
            undo_mark()
        elif key == "0" and state["copy"] is not None and not state["item"].separate \
                and g.manual_score(db(), state["copy"], state["item"]) is None:
            set_zero(not g.is_zero(db(), state["copy"], state["item"]))
        elif key == "d" and state["copy"] is not None and not state["compare"]:   # in Compare: which answer?
            toggle_manual(state["copy"], state["item"], refresh_answer, state, confirm_manual)
        elif (key == "c" or e.key.enter) and state.get("done_button"):
            # (ignored while typing in a comment or transcription box: ui.keyboard's default)
            await set_done(g.answer_status(db(), state["copy"], state["item"]) != "done")
        elif e.key.enter and state.get("next_item"):   # the item is fully confirmed: the next one to grade
            jump(state["next_item"])
        elif key in ("ArrowRight", "ArrowLeft"):
            arrow(go, 1 if key == "ArrowRight" else -1)
        elif key in ("Home", "End"):
            arrow(lambda _: go_edge(key == "End"), 0)
        elif key == "n":
            go(1)
        elif key == "p":
            go(-1)

    ui.keyboard(on_key=on_key)

    def no_tool() -> None:   # a click on the page's background: no tool (the finger button), as on the tablet
        if not state.get("locked"):
            (look if mode else tool).set_value("finger")
    ui.on("omr_background", no_tool)
    ui.add_body_html(BACKGROUND_SCRIPT)
    # the grid shown for a moment after an arrow (flash_map); never catches the mouse
    minimap = ui.html("", sanitize=False).classes("omr-minimap").style(
        "position: fixed; right: 16px; bottom: 16px; z-index: 3000; opacity: 0; pointer-events: none; "
        "background: white; padding: 6px; border-radius: 6px; box-shadow: 0 2px 8px rgba(0, 0, 0, 0.25)")

    def show_ghost_text(text: str | None) -> None:
        """The pointer's preview of a comment shows this text (up to 6 lines) instead of "text"."""
        lines = g.wrap_comment(text, CTX.settings["comment_wrap"])[:6] if text else None
        ui.run_javascript(f"window.omrGhostText = {json.dumps(lines)}")

    def tell_tool(value: str) -> None:
        if value != "comment":
            state.pop("prefill", None)   # the text sent by a Place button waits for the Comment tool only
            show_ghost_text(None)
        ui.run_javascript(f"window.omrTool = {value!r}")

    ui.add_body_html(ghost_script(state))

    if mode:
        # on the tablet: two fingers swiping change the answer or the item (SWIPE_SCRIPT)
        def swipe(e) -> None:
            if state.get("locked") or state["compare"]:
                return
            if e.args in ("left", "right"):
                go(1 if e.args == "left" else -1)
            else:
                step_item(1 if e.args == "up" else -1)
        ui.on("omr_swipe", swipe)
        swipe_help()
        ui.add_body_html(SWIPE_SCRIPT)
    if mode:
        ui.add_body_html(stamp_script())   # the Stamp pen
    ui.add_body_html(KEYS_SCRIPT)
    answer()
    if tablet.STATE.enabled:
        grading_lock(client, state, refresh_answer)
    def filters() -> None:
        """In the footer: which answers, and whether names are shown (on the tablet as icons)."""
        def hidden(e) -> None:
            state.update(only_todo=e.value)
            go(0)

        def names(e) -> None:
            state.update(names=e.value)
            refresh_answer()
        if mode:
            state["hide_switch"] = ToggleButton("visibility_off", "confirmed", state["only_todo"], hidden).mark("hide-confirmed")
            ToggleButton("person", "names", state["names"], names).mark("show-names")
        else:
            state["hide_switch"] = ui.switch("Hide confirmed", value=state["only_todo"], on_change=hidden)
            ui.switch("Show names", value=state["names"], on_change=names)

    settings_footer(on_display=refresh_answer, grading=True, extra=filters, touch=bool(mode))
    if back.get("compare"):   # left in Compare: back in it (its switch needs the footer's Hide confirmed, built above)
        compare.set_value(True)


def grading_lock(client, state: dict, refresh_answer: Callable[[], None]) -> None:
    """On the network (Tablet grading on), one grader: this page takes Grading (tablet.GRADING), and is locked once another
    page (the tablet, the PC, another tab) opens it, until "Grade here"; taking it back shows the
    marks made there meanwhile."""
    tablet.claim_grading(client.id, tablet.where_is(client.request))
    with ui.dialog().props("persistent") as dialog, ui.card().classes("w-[30rem] max-w-full items-center text-center"):
        ui.icon("lock", size="xl", color="primary")
        where = ui.label().classes("text-lg font-bold")
        ui.label("One grader, one device at a time: grade here and the other device is locked; the marks "
                 "made there are shown here.").classes("text-sm text-grey-8")

        def take() -> None:
            tablet.claim_grading(client.id, tablet.where_is(client.request))
            state["locked"] = False
            dialog.close()
            refresh_answer()
        ui.button("Grade here", icon="edit", on_click=take).props("size=lg")

    def check() -> None:
        if not tablet.holds_grading(client.id) and not state.get("locked"):
            state["locked"] = True
            where.set_text(f"Grading continues on {tablet.GRADING['where']}")
            dialog.open()
    ui.timer(1.0, check)


def math_md(text: str) -> str:
    """A text for ui.markdown with its $formulas$ as MathML (compiled at Read, ocram/mathtext.py)."""
    return mathtext.markdown(db().db, text)


def question_markdown(it: g.Item) -> str:
    """**Title**, then the question text without the title it starts with."""
    text = it.text
    if it.title and text.startswith(it.title):
        text = text[len(it.title):].lstrip(". ").lstrip()
    return (f"**{it.title}**\n\n" if it.title else "") + (text or "_no text_")


# a pixel heart, 8 wide and 7 high
HEART = (".XX..XX.", "XXXXXXXX", "XXXXXXXX", "XXXXXXXX", ".XXXXXX.", "..XXXX..", "...XX...")


def hearts_style() -> bool:
    return settings.LIFE_STYLES[CTX.settings["life_style"]] == "hearts"


def life_hearts(errors: float, budget: float, px: int) -> str:
    """The life bar as pixel hearts (SVG): always 10, one per error point of the budget (beyond 10
    each is worth more), the ones past the budget grey; green while kept, red where lost, half a
    heart at a time, the lost part from the right. `px`: the size of a pixel."""
    n = max(1, min(10, math.ceil(budget - 1e-9)))
    lost = 2 * n if errors >= budget else min(2 * n, max(0, round(2 * errors * n / budget)))
    hearts = []
    for i in range(10):   # the budget's hearts from the right lose first
        halves = min(2, max(0, lost - 2 * (n - 1 - i))) if i < n else 0
        red_from = 8 - 4 * halves   # the columns from here on are red
        green = "#21BA45" if i < n else "#D1D5DB"
        cells = "".join(
            f'<rect x="{c}" y="{r}" width="1" height="1" fill="{"#C10015" if c >= red_from else green}"/>'
            for r, row in enumerate(HEART) for c, ch in enumerate(row) if ch == "X")
        hearts.append(f'<svg width="{8 * px}" height="{7 * px}" viewBox="0 0 8 7" shape-rendering="crispEdges">{cells}</svg>')
    return f'<div style="display: flex; gap: {px}px">{"".join(hearts)}</div>'


def life_label(errors: float, budget: float, points: float) -> str:
    """The label after the hearts ("1 error left", else "errors": 0, 0.5, 1.5, 2...)."""
    left = max(0, budget - errors)
    return f"{left:g} {'error' if left == 1 else 'errors'} left (w.pts {points:.2f})"


def settings_footer(on_display, grading: bool = False, extra: Callable | None = None, touch: bool = False) -> None:
    """Footer with the image display size (the model settings are in Settings); in
    grading, the page's own switches (`extra`), whether marking an answer done opens the
    next one, and after how long."""
    def auto_next(value: bool) -> None:
        CTX.settings["auto_next"] = value
        settings.save(CTX.settings)
        if delay:
            delay.set_enabled(value)
    delay = None
    with ui.footer().classes("bg-grey-2 text-black items-center gap-x-6 gap-y-1 py-1 " + ("flex-wrap" if touch else "no-wrap omr-nowrap")):   # the PC's never on two lines, nor its children (its minimum width); the tablet's may
        if not touch:   # on a tablet the answers take the width they need, at most the screen's
            settings_select("display", "Image size", on_display).classes("w-32")
        if extra:
            extra()
        if grading:
            # the browser allows it only in answer to a tap: asked from the switch's own click, in the
            # browser; leaving full screen otherwise (Esc, Android's back) turns the switch off again
            # (on the tablet a button, its icon showing what a tap does: enter, or leave)
            full = (ui.button("screen", icon="fullscreen").props("flat rounded no-caps size=md padding='4px 10px' "
                                                                 "color=grey-8").mark("fullscreen") if touch
                    else ui.switch("Full screen", value=False))
            full.on("click", js_handler="""() => {
                const d = document, el = d.documentElement;
                if (d.fullscreenElement || d.webkitFullscreenElement) (d.exitFullscreen || d.webkitExitFullscreen).call(d);
                else Promise.resolve((el.requestFullscreen || el.webkitRequestFullscreen).call(el))
                       .catch(() => emitEvent('omr_fullscreen', false));   // refused: the switch off again
            }""")
            ui.on("omr_fullscreen", lambda e: full.props(f"icon={'fullscreen_exit' if e.args else 'fullscreen'}")
                  if touch else full.set_value(bool(e.args)))
            ui.add_body_html("""<script>
              for (const t of ['fullscreenchange', 'webkitfullscreenchange'])
                document.addEventListener(t, () => emitEvent('omr_fullscreen',
                  !!(document.fullscreenElement || document.webkitFullscreenElement)));
            </script>""")
            def larger(e) -> None:
                CTX.settings["shown_pad"] = e.value
                settings.save(CTX.settings)
                on_display()
            if touch:
                ToggleButton("height", "images", CTX.settings["shown_pad"], larger).mark("larger-crops")
            else:
                ui.switch("Larger crops", value=CTX.settings["shown_pad"], on_change=larger) \
                    .tooltip("Half a line of the page more above and below each answer: room for handwriting")
            if theme.dark_theme():   # the crops as a negative: only in the dark theme (on by default)
                def negative(e) -> None:
                    CTX.settings["negative_crops"] = bool(e.value)
                    settings.save(CTX.settings)
                    ui.run_javascript(theme.theme_js())   # the style put into the page again
                if touch:
                    ToggleButton("invert_colors", "negative", CTX.settings["negative_crops"], negative) \
                        .mark("negative-crops")
                else:
                    ui.switch("Negative crops", value=CTX.settings["negative_crops"], on_change=negative) \
                        .mark("negative-crops").tooltip("The scanned answers as a negative: light ink on a dark "
                                                        "page (the marks you draw keep their colours)")
            if touch:   # the pause set on the PC
                ToggleButton("fast_forward", "auto next", CTX.settings["auto_next"], lambda e: auto_next(e.value)).mark("auto-next")
                return
            with ui.row().classes("items-center gap-2 no-wrap"):   # one block: never split over two lines
                ui.checkbox("Open next on confirm", value=CTX.settings["auto_next"],
                            on_change=lambda e: auto_next(e.value))
                delay = settings_select("done_delay", "After").classes("w-24") \
                    .tooltip("The pause before the next answer opens")
            delay.set_enabled(CTX.settings["auto_next"])
