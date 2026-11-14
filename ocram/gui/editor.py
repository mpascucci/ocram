"""The exam editor of the generation section (plan/11-editor.md, plan/12-typst-syntax.md): /generate/edit.

The exam source taken apart into blocks (ocram/editor.py): the header read-only, section headings
and questions edited, added from the template's examples, moved, duplicated and removed; other
Typst code kept as is, and code the cards can't take apart (a bracket left open...) shown as raw
cards with the reason, each with its own small code editor (Apply: fixed, it becomes a card). A question (`#question-block`) is its title, skip, and its items
(`editor.group`): sub-questions (multiple choice, fill the gaps, open question, drawing), each
with its points, its type's arguments and its blocks as small forms (Typst text where a form
can't read them), and the free content between them (Text, or Typst); dragged and removed; Add
sub-question, Add text. The Source view (a switch in the tool bar) edits the Typst text itself,
coloured by `editor.highlight`; when the source can't be read as cards (or drawn), a dialog offers it
or the last version that built (build/<name>.typ.good); a failed build never switches view. Save writes the source (the previous version in build/<name>.typ.bak), and with Build on
save also builds both PDFs, and a Typst error is shown on the block holding its line; the
preview shows the last build.
"""

import dataclasses
import functools
import itertools
import json
import logging
import re
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import FileResponse
from nicegui import app, ui

from . import app as A, settings, theme
from .. import convert, editor as E, snapshot
from .common import capital_code, open_once, run_step, settings_button, step_dialog, STEP
from .generate import build_both, color_select, copies_pdf, guide_dialog, tabs
from .importexam import convert_dialog
from ..build import identifier_label
from ..examfolder import BUILD, TEMPLATE, compiled_copy, config, exam_source, print_pdf, roster_path, save_config

LOG = logging.getLogger(__name__)


def safe_parse(text: str) -> list[E.Block]:
    """`editor.parse`, but any failure is an `EditorError` (the known ones as they are, an unforeseen
    exception with its type and message, logged): the caller says "syntax problem" and offers a way
    out instead of leaving the page half-working."""
    try:
        return E.parse(text)
    except E.EditorError:
        raise
    except Exception as e:   # a bug of the parser, whatever the text
        LOG.warning("the exam editor's parser failed", exc_info=True)   # shown in the dialog too
        raise E.EditorError(f"unexpected {type(e).__name__}: {e}") from e


# -- Card colours and badges ----------------------------------------------------------------------
KEYS = itertools.count(1)
# the cards' left border; a skipped question's card is gray, a section's blue (omr-skipped, omr-section)
BORDERS = {"question": "var(--q-primary)", "skipped": "#9e9e9e", "section": "#1e88e5", "pagebreak": "#ffffff",
           "broken": "#e53935", "free": "#00838f"}
# the items of an opened question: soft backgrounds (written as --omr-bg: the dark theme mixes it
# into a dark version, theme.py), sub-questions tinted, their fields white on it
# free content: Text soft green, Typst soft lavender; a skipped sub-question gray
ELEMENT_BACKGROUND = {"text": "#e8f5e9", "typst": "#f3e5f5", "table": "#ede7f6", "image": "#e0f2f1", "listing": "#ffe6cc", "space": "#efe6e1", "part": "#fff3e0",
                      "skipped": "#eeeeee",
                      "in-part": "#ffffff"}
# the type badges: a colour per type (no green, red or yellow: those mean a state)
TYPE_COLOURS = {"Multiple choice": "#1e88e5", "Mark all that apply": "#3949ab", "Fill the gaps": "#ef6c00",
                "Open question": "#8e24aa", "Essay": "#5e35b1", "Drawing": "#6d4c41",
                "Text": "#00838f", "Typst": "#4a148c", "Table": "#283593", "Image": "#455a64", "Code": "#d84315", "Space": "#795548"}   # the boxes of free content


def type_badge(label: str) -> ui.badge:
    """An outline badge in its type's colour (blue-grey for a group or no sub-question)."""
    return ui.badge(label).props("outline").classes("omr-badge").style(badge_style(label))


def badge_colour(label: str) -> str:
    return TYPE_COLOURS.get(label.removesuffix(" (Typst)"), "#546e7a")


def badge_style(label: str) -> str:
    """The type's colour as --omr-badge: the .omr-badge rule (in the theme layer, to beat Quasar's
    !important text-primary) paints the text and outline with it and a faint fill; the dark theme brightens it."""
    return f"--omr-badge: {badge_colour(label)}"


def relabel_badge(tag: ui.badge, label: str) -> None:
    tag.set_text(label)
    tag.style(replace=badge_style(label))


# -- Typst examples, code languages and the table sheet's scripts ---------------------------------
# the (i) of a Typst box (the guide's "More Typst" has more), and its quick buttons: (shown,
# what it is, the button's label, the template it inserts at the cursor)
TYPST_EXAMPLES = [("#v(1cm)", "vertical space", "Vertical space", "#v(1cm)"),
                  ("#listing[```python ... ```]", "code with line numbers", "Code listing",
                   "#listing[```python\n\n```]"),
                  ("#align(center)[...]", "centred", "Centred content", "#align(center)[\n\n]"),
                  ("#grid(columns: 2, [left], [right])", "side by side", "Grid",
                   "#grid(columns: 2, [left], [right])")]
# The languages Typst highlights (tested: each colours code in a build; the tag is what the listing
# writes) for the Code card's combo box; `txt`: no highlighting. A tag typed in it is kept too.
LISTING_LANGUAGES = {
    "python": "Python", "java": "Java", "c": "C", "cpp": "C++", "cs": "C#", "js": "JavaScript",
    "ts": "TypeScript", "json": "JSON", "yaml": "YAML", "toml": "TOML", "xml": "XML", "html": "HTML",
    "css": "CSS", "sql": "SQL", "bash": "Bash (shell)", "bat": "Batch", "rust": "Rust", "go": "Go",
    "php": "PHP", "ruby": "Ruby", "perl": "Perl", "lua": "Lua", "r": "R", "haskell": "Haskell",
    "ocaml": "OCaml", "scala": "Scala", "kotlin": "Kotlin", "swift": "Swift", "dart": "Dart",
    "julia": "Julia", "lisp": "Lisp", "clojure": "Clojure", "erlang": "Erlang", "elixir": "Elixir",
    "groovy": "Groovy", "pascal": "Pascal", "ada": "Ada", "asm": "Assembly", "verilog": "Verilog",
    "makefile": "Makefile", "cmake": "CMake", "ini": "INI", "markdown": "Markdown", "typst": "Typst",
    "txt": "Plain text (no highlighting)"}
# The table card's grid, like a spreadsheet: several cells pasted in a cell (tabs or line breaks)
# go to Python as a block from that cell (its index in the grid); the arrows (left and right at the
# ends of the text) and Enter (Shift+Enter: up) move between the cells
SHEET_PASTE_JS = """(e) => {
  const text = (e.clipboardData || window.clipboardData).getData('text');
  if (!/[\\t\\n]/.test(text.replace(/\\r?\\n$/, ''))) return;
  e.preventDefault();
  const cells = [...e.currentTarget.querySelectorAll('input')];
  emit({text: text, i: cells.indexOf(e.target)});
}"""
SHEET_KEYS_JS = """(e) => {
  const t = e.target, cells = [...e.currentTarget.querySelectorAll('input')];
  const i = cells.indexOf(t), n = +e.currentTarget.dataset.cols;
  if (i < 0 || e.altKey || e.ctrlKey || e.metaKey) return;
  let j = null;
  if (e.key === 'ArrowDown' || (e.key === 'Enter' && !e.shiftKey)) j = i + n;
  else if (e.key === 'ArrowUp' || (e.key === 'Enter' && e.shiftKey)) j = i - n;
  else if (e.key === 'ArrowLeft' && !e.shiftKey && t.selectionStart === 0 && t.selectionEnd === 0) j = i - 1;
  else if (e.key === 'ArrowRight' && !e.shiftKey && t.selectionStart === t.value.length) j = i + 1;
  if (j === null || j < 0 || j >= cells.length) return;
  e.preventDefault();
  cells[j].focus();
  cells[j].select();
}"""
# -- Help panels (the (i) buttons) and the table card's labels ------------------------------------
# The (i) panels: a title, the formatting table (Text only), short notes (a key chip, a few words),
# and a Text formatting button opening the table in a dialog of its own
MARKUP_ROWS = [("*bold*", "bold  (Ctrl+B)", "font-bold"), ("_italic_", "italic  (Ctrl+I)", "italic"),
               ("`code`", "code", "font-mono"), ("$x^2$", "x²  (math)", "italic"),
               ("== Section", "Section", "font-bold"), ("=== Subsection", "Subsection", "font-bold"),
               ("\\*  \\_  \\$", "*  _  $  (the characters)", "")]
# Math between $ $ is Typst's, not LaTeX: what you type, what it makes (the LaTeX way, for those who know it)
MATH_ROWS = [("frac(a, b)   a/b", "fraction  (LaTeX \\frac{a}{b})", ""),
             ("sqrt(x)", "root  (LaTeX \\sqrt{x})", ""),
             ("x^2   x_i   x^(n+1)", "power, index; parentheses for more than one character", ""),
             ("sum_(i=1)^n", "sum  (LaTeX \\sum_{i=1}^{n})", ""),
             ("alpha   pi", "Greek letters  (LaTeX \\alpha: no backslash)", ""),
             ("dot   times", "·  ×  (LaTeX \\cdot \\times)", ""),
             ("<=   >=   ->", "≤  ≥  →  (LaTeX \\leq \\geq \\rightarrow)", ""),
             ("\"text\"", "words in a formula  (LaTeX \\text{...})", ""),
             ("a b", "letters apart: ab is read as one name", ""),
             ("$ x^2 $", "spaces inside the $: the formula on its own line", "")]
MARKUP_HELP = ("Text", MARKUP_ROWS, [("-  +", "at the start of a line: a bulleted or numbered list")], False)
TABLE_HELP = ("Table", [], [("Ctrl+V", "in a cell: paste cells from a spreadsheet"),
                            ("↑ ↓ ← → Enter", "move between cells"),
                            ("Caption", "printed as \"Table 1: …\"; Show off hides it"),
                            ("Style", "new tables copy the last table's")], True)
IMAGE_HELP = ("Image", [], [("Browse", "choose the image file: copied to the exam's images/ folder"),
                            ("Width", "a share of the text width"),
                            ("Caption", "printed as \"Figure 1: …\" (empty: \"Figure 1\"); Show off hides it")], True)
IMAGE_TYPES = (".png", ".jpg", ".jpeg", ".gif", ".svg")   # what Typst's #image reads
SUB_HELP = ("Sub-question", [], [("<<42>>", "a gap, 42 in the solutions (Fill the gaps; in ``` code blocks too)"),
                                 ("Make gap", "puts the selected words in << >>")], True)
# the table card's Table style section: groups of switches (field: label, tooltip) and choices
# (field: label); Show caption beside the caption field
TABLE_SWITCHES = {"header": ("Header row", "The first row bold on a tint of the exam colour, repeated at the top of the next page if the table breaks"),
                  "header_colour": ("Header colour", "The header row's text in the exam colour (dark shade)"),
                  "stripes": ("Alternating", "Every other row on a light tint of the exam colour"),
                  "first_column": ("Header column", "The first column bold on the same tint (row labels)")}
TABLE_TOGGLES = {"width": "Width", "align": "Align", "borders": "Borders", "size": "Text size", "spacing": "Spacing",
                 "position": "Position"}
TABLE_GROUPS = [("Rows", ["header", "header_colour", "stripes"]), ("Columns", ["first_column", "width", "align"]),
                ("Cells", ["borders", "size", "spacing"]), ("Placement", ["position"])]
TABLE_CHOICE_LABELS = {"borders": ("None", "Horizontal", "Grid"), "width": ("Fit", "Full"),
                       "position": ("Centre", "Left"), "size": ("Normal", "Small"),
                       "spacing": ("Normal", "Compact"), "align": ("Left", "Centre", "Right")}

def markup_table(rows: list) -> None:
    """The light markup: what you type, how it prints."""
    with ui.grid(columns="auto 1fr").classes("gap-x-4 gap-y-1 items-baseline"):
        for typed, shown, style in rows:
            ui.label(typed).classes("font-mono text-xs whitespace-nowrap bg-grey-2 px-1 rounded")
            ui.label(shown).classes(style + " whitespace-nowrap")


def formatting_dialog() -> None:
    with ui.dialog() as dialog, ui.card().classes("gap-2"):
        ui.label("Text formatting").classes("font-medium")
        markup_table(MARKUP_ROWS)
        ui.label("Anything else prints as typed.").classes("text-xs text-grey-7")
        ui.label("Math").classes("font-medium mt-2")
        ui.label("Between $ $: Typst's math, not LaTeX (no backslashes).").classes("text-xs text-grey-7")
        markup_table(MATH_ROWS)
    dialog.on("hide", dialog.delete)
    dialog.open()


def content_view(draw) -> None:
    """One question's content (or a root free block's boxes) as its own refreshable: `draw(redraw)`
    gets it as the `block_list` of its cards, so that their eyes, Separate sheet, +, removals... redraw
    this question only, not the whole exam (2026-11-14)."""
    drawn: list = []

    @ui.refreshable
    def view() -> None:
        if drawn:
            fit_text()   # the text areas just redrawn
        drawn.append(True)
        draw(view)
    view()


def lazy_menu(button: ui.button, fill, fresh: bool = False) -> ui.menu:
    """A menu under `button` whose items `fill()` draws only when the pointer first reaches the button
    (or it is clicked: tests, keyboard), not with the card: a sub-card's menus are many elements, and
    every redraw of the cards rebuilt them all, unopened (2026-11-14). `fresh`: drawn again each time
    the pointer reaches the button (items that can change meanwhile: the questions' numbers)."""
    with button:
        menu = ui.menu()
    built: list = []

    def build(again: bool = False) -> None:
        if built and not again:
            return
        built.append(True)
        menu.clear()
        with menu:
            fill()
    button.on("mouseenter", lambda: build(fresh)).on("click", lambda: build())
    return menu


def info_button(help: tuple, mark: str | None = None, hover: str = "Help") -> ui.button:
    """An (i) that opens its help on a click (its hover says so), without folding or opening its
    card: a title, the formatting table (Text), short notes (a key chip, a few words), a Text
    formatting button (the table in a dialog)."""
    title, rows, notes, formatting = help
    button = ui.button(icon="info_outline").props("flat dense round size=sm color=grey-7").classes("shrink-0") \
        .on("click", js_handler="(e) => e.stopPropagation()").tooltip(hover + " (click)")
    if mark:
        button.mark(mark)
    with button, ui.menu().props("anchor='bottom right' self='top right'") as menu, \
            ui.column().classes("gap-2 p-3 text-sm max-w-sm"):
        ui.label(title).classes("font-medium")
        if rows:
            markup_table(rows)
        if notes:
            with ui.grid(columns="auto 1fr").classes("gap-x-3 gap-y-1 items-baseline"):
                for key, text in notes:
                    ui.label(key).classes("font-mono text-xs whitespace-nowrap bg-grey-2 px-1 rounded")
                    ui.label(text).classes("text-grey-8")
        if formatting:
            more = ui.button("Text formatting and Math", icon="format_bold", on_click=lambda: (menu.close(), formatting_dialog())) \
                .props("flat dense no-caps size=sm").classes("self-start")
            if mark:
                more.mark(f"{mark}-formatting")
    return button


# -- Question templates, Typst highlighting and text fitting --------------------------------------
def examples() -> list[tuple[str, str, E.Block]]:
    """The template's questions whose sub-questions are all of one type (fill the gaps: a list
    and a text), as (title, what its comment says before its first colon, the block without the
    comment): one source for the kinds of question, one example per kind (the template's code
    answer is another open question; a question of mixed types is made with Add sub-question)."""
    out, kinds = [], set()
    for b in safe_parse(TEMPLATE.read_text(encoding="utf-8")):
        if b.kind != "question":
            continue
        labels = {it.label() for it in E.group(E.fields(b)) if isinstance(it, E.Sub)}
        kind = labels.pop() if len(labels) == 1 else None
        if kind is None or kind in kinds:
            continue
        kinds.add(kind)
        comment = E.question(b).comment.strip().splitlines()
        first = comment[0].lstrip("/ ").split(":", 1)[0].strip() if comment else ""
        out.append((E.fields(b)["title"] or "Question", first, E.blank(b)))
    return out


def typst_colours(text: str) -> list[dict]:
    """The Typst highlight (as in Source) as CodeMirror decorations (Python positions: NiceGUI
    turns them into CodeMirror's UTF-16 units)."""
    return [{"kind": "mark", "from": a, "to": z, "class": "typ-" + c}
            for a, z, c in E.highlight(text)] + bracket_marks(text)


def bracket_marks(text: str) -> list[dict]:
    """The brackets without a partner in red, their lines in faint red (E.unmatched_brackets)."""
    found = E.unmatched_brackets(text)
    lines = sorted({text.count("\n", 0, i) + 1 for i in found})
    return [{"kind": "mark", "from": i, "to": i + 1, "class": "typ-unmatched"} for i in found] + \
        [{"kind": "line", "line": line, "class": "typ-unmatched-line"} for line in lines]


def utf16(text: str, i: int) -> int:
    """Position i of a Python string in the browser (CodeMirror counts UTF-16 units)."""
    return len(text[:i].encode("utf-16-le")) // 2


CUSTOM = ("Custom question", "Only a title: add its sub-questions (multiple choice, fill the gaps, open question, "
          "drawing) and text", E.Block("question", '#question-block(title: "Question")[\n]\n'))


# the editor's text areas (omr-fit) as tall as their text: sized by the page (Quasar's autogrow
# measures them once, while a folded card hides them), on typing, on resizing the window, and
# by fit_text after a card opens or the cards are redrawn; hidden ones are left alone
FIT_SCRIPT = """<style>.omr-fit textarea { overflow: hidden; resize: none; }</style><script>
const omrWidths = new WeakMap();
const omrWatch = new ResizeObserver(entries => entries.forEach(en => {   // a new width re-wraps the text
    const t = en.target, w = Math.round(t.getBoundingClientRect().width);
    if (w && omrWidths.get(t) !== w) omrFit1(t); }));
window.omrFit1 = (t) => { if (!t.offsetParent) return; omrWidths.set(t, Math.round(t.getBoundingClientRect().width));
    t.style.height = 'auto'; t.style.height = (t.scrollHeight + 2) + 'px'; };
window.omrFit = (root) => (root || document).querySelectorAll('.omr-fit textarea').forEach(t => {
    omrWatch.observe(t); omrFit1(t); });
document.addEventListener('input', e => { const f = e.target.closest && e.target.closest('.omr-fit');
    if (f) omrFit(f); });
window.addEventListener('resize', () => omrFit());
document.addEventListener('keydown', e => {   // Ctrl+B / Ctrl+I: the selection in *bold* / _italic_ (again: unwrapped)
    if (!(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey) return;
    const m = {b: '*', i: '_'}[(e.key || '').toLowerCase()], t = e.target;
    if (!m || !t.closest) return;
    const cm = t.closest('.omr-markup');
    if (cm) {   // a CodeMirror field (the card's texts)
        e.preventDefault(); e.stopPropagation();
        const v = getElement(cm.id.slice(1)).editor, d = v.state.doc.toString(), s = v.state.selection.main;
        const a = s.from, z = s.to, sel = d.slice(a, z);
        if (a < z && a > 0 && d[a - 1] === m && d[z] === m)
            v.dispatch({changes: {from: a - 1, to: z + 1, insert: sel}, selection: {anchor: a - 1, head: z - 1}});
        else if (sel.length > 1 && sel[0] === m && sel.endsWith(m))
            v.dispatch({changes: {from: a, to: z, insert: sel.slice(1, -1)}, selection: {anchor: a, head: z - 2}});
        else v.dispatch({changes: {from: a, to: z, insert: m + sel + m}, selection: {anchor: a + 1, head: z + 1}});
        return;
    }
    if (!t.matches('.omr-fit textarea')) return;
    e.preventDefault();
    const a = t.selectionStart, z = t.selectionEnd, v = t.value, sel = v.slice(a, z);
    if (a < z && a > 0 && v[a - 1] === m && v[z] === m) t.setRangeText(sel, a - 1, z + 1, 'select');
    else if (sel.length > 1 && sel[0] === m && sel.endsWith(m)) t.setRangeText(sel.slice(1, -1), a, z, 'select');
    else { t.setRangeText(m + sel + m, a, z, 'end'); t.setSelectionRange(a + 1, z + 1); }
    t.dispatchEvent(new Event('input', {bubbles: true})); }, true);   // capture: before CodeMirror's own keys (Ctrl+B moves the cursor on a Mac)
</script>"""

# the editor page's styles. Drag and drop of the cards (mouse only: the editor is used on the PC): a handle
# drags, a line on the card where it lands; while dragging, the opened questions are hidden at once
EDITOR_CSS = """.omr-dragging .q-expansion-item__content { display: none !important; }
                  /* the main button bar and the Add buttons at the bottom: the buttons' inner padding smaller (Quasar: 4px 16px; vertical -20%, horizontal -20% twice) */
                  .omr-toolbar .q-btn:not(.q-btn--round) { padding: 3px 10px; }
                  @layer theme { .omr-badge { color: var(--omr-badge) !important; background: color-mix(in srgb, var(--omr-badge) 10%, transparent) !important; } }
                  .omr-drop-before { box-shadow: 0 -3px 0 0 var(--q-primary); }
                  .omr-skipped { background: #eeeeee; color: #757575; }
                  .omr-struck { text-decoration: line-through; opacity: 0.55; }
                  .omr-element .q-field__control { background: #ffffff; }   /* editable: white on the tint */
                  .omr-sheet { border-top: 1px solid #b0bec5; border-left: 1px solid #b0bec5; }
                  .omr-sheet .omr-cell { min-width: 0; }
                  .omr-sheet .omr-cell { border-right: 1px solid #b0bec5; border-bottom: 1px solid #b0bec5; background: #ffffff; }
                  .omr-sheet .omr-cell .q-field__control { min-height: 28px; height: 28px; padding: 0 6px; }
                  .omr-sheet .omr-cell .q-field__native { min-height: 28px; padding: 0; }
                  .omr-sheet .omr-cell.omr-cell-head, .omr-sheet .omr-cell-head .q-field__control { background: #eceff1; }
                  .omr-sheet .omr-cell.q-field--focused { outline: 2px solid #1e88e5; outline-offset: -2px; z-index: 1; }
                  /* a sub-question's first row, compact: small fields and checkboxes, the arrows tight */
                  .omr-args { font-size: 0.8rem; }
                  .omr-args .q-field--dense .q-field__control, .omr-args .q-field--dense .q-field__marginal { height: 34px; min-height: 34px; }
                  .omr-args .q-input.q-field--dense .q-field__native { padding-top: 12px; padding-bottom: 0; min-height: 34px; }
                  .omr-args .q-select.q-field--dense .q-field__native { padding: 12px 0 0; min-height: 0; line-height: 1.2; }
                  .omr-args .q-select.q-field--dense .q-field__native > span { white-space: nowrap; }
                  .omr-args .q-select.q-field--dense:not(.q-field--labeled) .q-field__native { padding: 0; min-height: 34px; align-items: center; }
                  .omr-args .q-field__label { font-size: 0.75rem; }
                  .omr-args .q-field__append { padding-left: 0; }
                  .omr-args .q-checkbox__label { padding-left: 2px; }
                  .omr-step .q-btn { min-height: 0; height: 14px; width: 16px; padding: 0; }
                  .omr-step .q-icon { font-size: 18px; }
                  .omr-subrows { border: 1px solid #e0e0e0; border-radius: 6px; background: #ffffff; padding: 4px; }
                  .omr-section { background: #e3f2fd; }
                  .omr-qtools .q-btn { padding: 2px; min-height: 0; }
                  /* cards: the controls never overflow nor wrap, the card's minimum width is what they need;
                     the title/summary (omr-fill) counts for nothing there and takes the room left */
                  .omr-minfit { min-width: min-content; }
                  .omr-fill { flex: 1 1 0; width: 0; min-width: 0; }
                  .omr-drop-after { box-shadow: 0 3px 0 0 var(--q-primary); }
                  .omr-preview-closed > .q-splitter__separator { display: none; }
                  .q-splitter--active iframe { pointer-events: none; }
                  .omr-form .q-field--outlined.q-field--dense .q-field__control,
                  .omr-form .q-field--outlined.q-field--dense .q-field__marginal { min-height: 30px; height: auto; }
                  .omr-form .q-field--outlined.q-field--dense .q-field__native { min-height: 30px; padding: 4px 0; }
                  .omr-source .cm-editor { height: 100%; font-size: 13px; }
                  .omr-raw, .omr-raw .cm-editor { width: 100%; }
                  .omr-raw .cm-editor { font-size: 12px; border: 1px solid #e0e0e0; border-radius: 4px; }
                  .omr-gaps .cm-editor { background: #ffffff; border: 1px solid #c2c2c2; border-radius: 4px; }
                  .omr-gaps .cm-gutters { display: none; }
                  .omr-gaps.nicegui-codemirror, .omr-gaps .cm-editor { height: auto !important; }   /* as tall as the text */
                  .omr-typst .cm-editor { background: #ffffff; }
                  .omr-raw.nicegui-codemirror, .omr-raw .cm-editor { height: auto !important; }   /* as tall as the code */
                  .omr-broken { background: #ffebee; }
                  .omr-rawcard { background: #f3e5f5; }
                  .omr-gaps .cm-content { font-family: inherit; font-size: 14px; }
                  .typ-bold { font-weight: 700; }
                  .typ-italic { font-style: italic; }
                  .typ-sec { font-weight: 700; }
                  .typ-dim { color: #b0b0b0; }   /* the marks of bold, italic and sections */
                  .omr-hint { color: #9e9e9e; pointer-events: none; }
                  .typ-gap-bracket { color: #9e9e9e; }
                  .typ-gap-answer { color: #c62828; font-weight: 500; }
                  .typ-gap-error { background: rgba(229, 57, 53, 0.25); }
                  .typ-comment { color: #8a8a8a; font-style: italic; }
                  .typ-unmatched { color: #d32f2f !important; font-weight: 700; background: rgba(229, 57, 53, 0.25); }
                  .cm-line.typ-unmatched-line { background: rgba(255, 0, 0, 0.055); }
                  .typ-string { color: #2e7d32; }
                  /* backgrounds translucent: CodeMirror draws the selection behind the text, an opaque one hides it */
                  .typ-raw { color: #6d4c41; background: rgba(109, 76, 65, 0.09); }
                  .omr-gaps .typ-raw { background: transparent; }   /* white behind code in the fill-gaps field too */
                  .typ-raw-block { color: #6d4c41; }   /* a code block in the fill-gaps field: white */
                  .typ-math { color: #00838f; }
                  .typ-func { color: #1565c0; }
                  .typ-keyword { color: #8e24aa; }
                  .typ-param { color: #c25e00; }
                  .typ-number { color: #ad1457; }
                  .typ-heading { color: #e65100; font-weight: bold; }
                  .typ-escape { color: #8a8a8a; }
                  .typ-error-line { background: rgba(244, 67, 54, 0.1); }"""


def fit_text(element: ui.element | None = None) -> None:
    """The text areas inside an element (or the page) fitted to their text, once drawn (a card's
    opening runs a moment)."""
    root = f"document.getElementById('c{element.id}')" if element else "document"
    ui.run_javascript(f"for (const ms of [50, 400]) setTimeout(() => window.omrFit && omrFit({root}), ms)")


# -- Short texts for the folded cards -------------------------------------------------------------
def summary(items: list) -> str:
    """The start of a question (its items) or of a sub-question: its first text."""
    for it in items:
        text = (it.blocks[0] if it.readable and it.blocks else it.text) if isinstance(it, E.Sub) else it.text
        if text.strip():
            return start_of(E.unescape(text, breaks=True) or text)
    return ""


def remember_instructions(text: str) -> None:
    """The exam's own rules or own text (its header's instructions), saved in the user settings
    for the other exams and new ones (my_rules, my_own_text)."""
    try:
        header = safe_parse(text)[0]
    except (E.EditorError, IndexError):
        return
    args = E.header_args(header.text) if header.kind == "header" else None
    form = E.instructions_form(args.get("instructions")) if args else None
    key = {"extra": "my_rules", "own": "my_own_text"}.get(form.kind) if form else None
    if key and form.text.strip() and form.text != A.CTX.settings[key]:
        A.CTX.settings[key] = form.text
        settings.save(A.CTX.settings)


def header_summary(text: str) -> str:
    """The header card's folded title: course · title · the exam identifier."""
    d = E.header_fields(text)
    return "  ·  ".join(v for v in (d.get("course"), d.get("title"), E.exam_identifier(text)) if v)


def start_of(body: str, lines: int = 1) -> str:
    """The first lines of a question's body: on a folded question."""
    shown = body.strip().splitlines()
    if lines == 1:
        return shown[0] if shown else ""
    return "\n".join(shown[:lines]) + ("\n…" if len(shown) > lines else "")


# -- Build errors, the preview's PDF and the images route -----------------------------------------
def error_line(message: str, source: Path) -> int | None:
    """The line of the source a Typst diagnostic points to."""
    m = re.search(re.escape(source.name) + r":(\d+)", message)
    return int(m.group(1)) if m else None


def short_error(message: str, source: Path) -> str:
    """A Typst diagnostic as "Line 25: unexpected argument: x" (the source line quoted after it);
    anything not shaped like a diagnostic is returned as it is."""
    text = re.sub(r"^Typst:\s*", "", message.strip())
    first = text.splitlines()[0] if text else ""
    m = re.match(r"(?:error|warning):\s*(.*)", first)
    if not m:
        return message
    line = error_line(text, source)
    quoted = re.search(r"^\s*\d+\s*│\s?(.*)$", text, re.M)
    out = (f"Line {line}: " if line else "") + m.group(1)
    return out + (f"  →  {quoted.group(1).strip()}" if quoted and quoted.group(1).strip() else "")


@app.get("/generate/edit/pdf")
def pdf_route(solutions: bool = False):
    """The proof-reading exam PDF, or the solutions PDF, of the generation section's working folder
    (the editor's preview)."""
    current = A.CTX.settings.get("generate_dir", "")
    source = exam_source(Path(current)) if current and Path(current).is_dir() else None
    pdf = shown_pdf(source, solutions) if source else None
    if pdf is None or not pdf.exists():
        raise HTTPException(404, "not built yet")
    return FileResponse(pdf, media_type="application/pdf", headers={"Cache-Control": "no-store"})


@app.get("/generate/edit/image/{path:path}")
def image_route(path: str):
    """An image of the generation section's working folder (an image card's thumbnail)."""
    current = A.CTX.settings.get("generate_dir", "")
    folder = Path(current).resolve() if current and Path(current).is_dir() else None
    file = (folder / path).resolve() if folder else None
    if file is None or folder not in file.parents or file.suffix.lower() not in IMAGE_TYPES or not file.is_file():
        raise HTTPException(404, "no such image")
    return FileResponse(file, headers={"Cache-Control": "no-store"})


def store_image(folder: Path, name: str, data: bytes) -> str:
    """An image file chosen for an image card, copied to the exam folder's images/ (another file of
    the same name kept: this one gets -2, -3...); its path from the folder."""
    images = folder / "images"
    images.mkdir(exist_ok=True)
    stem, suffix = Path(name).stem or "image", Path(name).suffix.lower()
    stem = re.sub(r'[^\w.-]+', "-", stem).strip("-") or "image"   # no quotes or spaces in the Typst path
    k = 1
    while True:
        target = images / (f"{stem}{suffix}" if k == 1 else f"{stem}-{k}{suffix}")
        if not target.exists() or target.read_bytes() == data:
            target.write_bytes(data)
            return target.relative_to(folder).as_posix()
        k += 1


def shown_pdf(source: Path, solutions: bool) -> Path:
    return source.with_name(source.stem + "_solutions.pdf") if solutions else source.with_suffix(".pdf")


def settings_dialog(save_source) -> None:
    """The editor's settings (user settings, every exam): Build on save, the length of the
    gaps of fill the gaps (the answer's letters times the space per letter, plus 5 mm, at least a
    minimum, rounded up), the separate-sheet note, the points of a new sub-question; OK saves them, and builds
    again if the gaps or the note changed."""
    cfg = A.CTX.settings
    with ui.dialog() as dialog, ui.card().classes("w-[56rem] max-w-full bg-grey-2 no-shadow"):
        ui.label("Editor settings").classes("text-lg font-bold")
        ui.label("For all your exams. Changing the gaps or the note builds again.").classes("text-sm text-grey-8")
        # cards like the application settings; two columns on a wide window, one below
        with ui.element("div").classes("grid grid-cols-1 md:grid-cols-2 gap-4 w-full items-start"):
            with ui.column().classes("gap-4 w-full min-w-0"):
                with theme.card("Build", "build", hint="Save also builds both PDFs, so the preview "
                                                       "shows the edit."):
                    build = ui.switch("Build on save", value=cfg["editor_build_on_save"]).props("dense") \
                        .mark("build-on-save")
                with theme.card("Fill-the-gaps gaps", "space_bar"):
                    ui.label("The lenght of the gaps is proportional to the lenght of the expected word (solution)") \
                        .classes("text-sm text-grey-8")
                    fields = {}
                    with ui.row().classes("gap-2"):
                        for key, label, suffix in (("gap_char", "Space per letter", "mm"), ("gap_min", "Min gap", "cm"),
                                                   ("gap_round", "Round up to", "mm"),
                                                   ("gap_pad", "Space around", "mm"),
                                                   ("gap_height", "Height", "mm")):
                            low, high, step = settings.GAP_RANGES[key]
                            fields[key] = ui.number(label, value=cfg[key], min=low, max=high, step=step,
                                                    suffix=suffix, format="%.1f") \
                                .props("dense outlined").classes("w-32").mark(key)
                    boxed = ui.checkbox("Boxed gaps (a frame, not ruled)", value=cfg["gap_boxed"]).props("dense") \
                        .mark("gap_boxed")

            with ui.column().classes("gap-4 w-full min-w-0"):
                with theme.card("Separate sheet note", "description",
                                hint="Printed in place of the answer space. Empty: the default."):
                    note = ui.input(value=cfg["separate_note"], placeholder=settings.DEFAULTS["separate_note"]) \
                        .props("dense outlined").classes("w-full").mark("separate-note")
                with theme.card("Default score settings", hint="The score of a question is calculated as \n (error_budget-errors)/error_budget) x weight"):
                    defaults = {"choice": "its right options", "fill-gaps": "its gaps", "open-question": "1", "drawing": "1"}
                    points = {}
                    with ui.grid(columns="auto 1fr 4rem").classes("items-center gap-x-3 gap-y-1 w-full"):
                        ui.label("")
                        ui.label("Errors").classes("text-xs text-grey-7")
                        ui.label("Weight").classes("text-xs text-grey-7")
                        for kind, label in E.SUB_TYPES.items():
                            ui.label(label).classes("text-sm")
                            for what, placeholder in (("budget", defaults[kind]), ("weight", "1")):
                                key = f"points_{kind}_{what}"
                                points[key] = ui.input(value=cfg[key], placeholder=placeholder) \
                                    .props("dense outlined").classes("w-full").mark(key)

        def ok() -> None:
            for key, f in points.items():
                value = (f.value or "").strip()
                if value and not (re.fullmatch(r"\d+(\.\d+)?", value) and float(value) > 0):
                    ui.notify("Points: a number above 0, or empty for the default", type="warning")
                    return
            cfg.update({key: (f.value or "").strip() for key, f in points.items()})
            gaps = {}
            for key, f in fields.items():
                low, high, _ = settings.GAP_RANGES[key]
                if f.value is None or not low <= f.value <= high:
                    ui.notify(f"{f.props['label']}: from {low} to {high}", type="warning")
                    return
                gaps[key] = round(float(f.value), 2)
            text = (note.value or "").strip() or settings.DEFAULTS["separate_note"]
            changed = any(gaps[k] != cfg[k] for k in gaps) or boxed.value != cfg["gap_boxed"] or text != cfg["separate_note"]
            cfg.update(gaps, gap_boxed=bool(boxed.value), separate_note=text, editor_build_on_save=build.value)
            settings.save(cfg)
            dialog.close()
            if changed and not STEP["running"]:
                save_source(build=True)

        with ui.row().classes("w-full justify-end"):
            ui.button("Cancel", on_click=dialog.close).props("flat")
            ui.button("OK", on_click=ok).mark("settings-ok")
    dialog.on("hide", dialog.delete)
    dialog.open()


# -- Form fields shared by the cards (markup, rows, choices, gaps) ----------------------------
def insert_at_cursor(cm: ui.codemirror, text: str) -> None:
    """`text` in a code editor at its cursor (in place of its selection), then the cursor after it."""
    ui.run_javascript(f"const v = getElement({cm.id}).editor; "
                      f"v.dispatch(v.state.replaceSelection({json.dumps(text)})); v.focus();")


def field_label(text: str) -> None:
    """A small label above a text field of the sub-question's card."""
    ui.label(text).classes("text-xs text-grey-7 -mb-2")


def markup_area(markup: str, write, placeholder: str, marks: tuple[str, str],
                typst: bool | None = None, always_text: bool = False) -> ui.codemirror | None:
    """A block as a text field of light markup (escaped when written), or as Typst text if it
    holds more (or `typst`); `write(markup)`; marked `marks` (text, Typst: tests). The Typst
    field (a code editor) is returned. `always_text`: a text that holds more than light markup (Typst
    calls, brackets...) stays in the same field, as written (not escaped), with a "Typst" badge."""
    # balanced [brackets] are read as text (written back escaped, \[ \]: they print the same and can
    # never unbalance the block); an unbalanced one, or any other Typst, is not light markup
    text = None if typst else E.unescape(markup, brackets=True, breaks=True)
    if text is None and always_text and not typst:
        with ui.element("div").classes("relative w-full"):
            text_field(markup, lambda value: write(value), lambda value: [
                {"kind": "mark", "from": a, "to": z, "class": "typ-" + c} for a, z, c in E.markup_marks(value)],
                placeholder, marks[0])
            ui.badge("Typst").props("outline color=grey-7").classes("absolute text-xs") \
                .style("top: 4px; right: 6px; z-index: 5; background: #ffffff") \
                .mark(f"{marks[0]}-typst-badge") \
                .tooltip("This text holds Typst (a call, brackets, a comment...): it is written as typed, "
                         "not escaped")
        return None
    if text is None:   # Typst: coloured as in Source, with line numbers (the raw cards' editor)
        def typed(value: str) -> None:
            write(value or "")
            cm.decorations = typst_colours(value or "")
        cm = ui.codemirror(markup, line_wrapping=True, on_change=lambda e: typed(e.value)) \
            .classes("w-full omr-raw omr-typst").mark(marks[1]).tooltip((placeholder + " (Typst)").strip())
        cm.decorations = typst_colours(markup)
        return cm
    def look(value: str) -> list[dict]:   # bold, italic, sections and code as in the PDF
        return [{"kind": "mark", "from": a, "to": z, "class": "typ-" + c} for a, z, c in E.markup_marks(value)]

    text_field(text, lambda value: write(E.escape(value, breaks=True)), look, placeholder, marks[0])
    return None


def text_field(text: str, write, decorate, placeholder: str, mark: str) -> ui.codemirror:
    """The one multi-line text field of the cards (question texts, comments, solutions, fill the
    gaps): a small CodeMirror, light markup coloured by `decorate(value)` (a list of marks),
    the `placeholder` as a hint while empty, spellcheck, Ctrl+B / Ctrl+I (the `omr-markup` class,
    FIT_SCRIPT); `write(value)` on each edit; `mark` for the tests. `field.paint(value)` colours
    it again (for a caller that changes the marks without a change of text)."""
    def paint(value: str) -> None:
        marks = list(decorate(value))
        if not value and placeholder:
            marks = [{"kind": "widget", "position": 0, "text": placeholder, "class": "omr-hint"}]
        field.decorations = marks

    def typed(value: str) -> None:
        write(value)
        paint(value)

    field = ui.codemirror(text, line_wrapping=True, on_change=lambda e: typed(e.value or "")) \
        .classes("w-full omr-gaps omr-markup").mark(mark)
    field.paint = paint
    paint(text)
    ui.run_javascript(f"for (const ms of [100, 600]) setTimeout(() => {{ try {{ getElement({field.id}).editor"
                      ".contentDOM.setAttribute('spellcheck', 'true'); } catch (e) {} }}, ms)")
    return field


def form_rows(form: dict, key: str, cells, write, name: str, noun: str, align: str = "center",
              style=None, with_handle: bool = False) -> None:
    """A form's rows (`form[key]`: options, blanks, a question's items), each dragged by a handle (within
    its list) and removed: `cells(i, item)` draws its fields, `write(redraw)` writes the body;
    `style(item)` its CSS, if any; `with_handle`: `cells(i, item, handle, remove_button)`, which
    draws the remove button where it wants; `noun` marks the remove buttons (tests)."""
    drag: dict = {"from": None}
    list_id = f"'{next(KEYS)}'"   # rows land only in their own list (forms inside elements)

    def remove(i: int) -> None:
        del form[key][i]
        write(redraw=True)

    def drop(j: int) -> None:
        i, drag["from"] = drag["from"], None
        if i is not None and i != j:
            form[key].insert(j, form[key].pop(i))
            write(redraw=True)

    for i, item in enumerate(form[key]):
        with ui.row().classes(f"w-full items-{align} gap-1 no-wrap rounded omr-form") as row:
            if style:
                row.classes("omr-element omr-minfit").style(style(item))
            handle = ui.icon("drag_indicator", color="grey-6").classes("cursor-grab" + (" pt-2" if align == "start" else "")) \
                .props('draggable="true"').tooltip("Drag to reorder") \
                .on("dragstart", lambda i=i: drag.update({"from": i}),
                    js_handler=f"""(e) => {{ e.stopPropagation(); e.dataTransfer.setData('text/plain', '');
                            e.dataTransfer.effectAllowed = 'move'; window.omrOptionDrag = {list_id};
                            window.omrOptionFrom = {i}; emit(); }}""") \
                .on("dragend", js_handler="""() => { window.omrOptionDrag = false;
                            document.querySelectorAll('.omr-drop-before, .omr-drop-after')
                                .forEach(r => r.classList.remove('omr-drop-before', 'omr-drop-after')); }""")
            def remove_button(i=i) -> None:
                ui.button(icon="delete_outline" if noun == "item" else "close",
                          on_click=lambda: remove(i)) \
                    .props("flat dense round color=grey-7").classes("shrink-0").tooltip(f"Remove the {noun}") \
                    .mark(f"{name}-remove-{noun}{i}") \
                    .on("click", js_handler="(e) => e.stopPropagation()")
            if with_handle:
                cells(i, item, handle, remove_button)
            else:
                cells(i, item)
                remove_button()
        # a line where it lands: above it when moving up, below when moving down (as the cards)
        row.on("dragover", js_handler=f"""(e) => {{ if (window.omrOptionDrag !== {list_id}) return;
                    e.preventDefault(); e.stopPropagation(); if (window.omrOptionFrom === {i}) return;
                    e.currentTarget.classList.add({i} < window.omrOptionFrom ? 'omr-drop-before' : 'omr-drop-after'); }}""") \
            .on("dragleave", js_handler="""(e) => { if (!e.currentTarget.contains(e.relatedTarget))
                    e.currentTarget.classList.remove('omr-drop-before', 'omr-drop-after'); }""") \
            .on("drop", lambda i=i: drop(i),
                js_handler=f"""(e) => {{ if (window.omrOptionDrag !== {list_id}) return; e.preventDefault();
                        e.stopPropagation(); e.currentTarget.classList.remove('omr-drop-before', 'omr-drop-after');
                        emit(); }}""")


def choice_form(form: dict, update, name: str) -> None:
    """A multiple choice: the options, any number ticked correct (dragged by a handle, removed);
    the shape follows the number ticked, shown by the toggles and a line under the options: one,
    round bubbles; two or more, square boxes (mark all that apply); `name` marks them (tests)."""
    def write(redraw: bool = False) -> None:
        update()
        if redraw:
            options.refresh()

    def option_changed(i: int, value: str) -> None:
        form["options"][i] = (value, form["options"][i][1])
        write()

    def set_correct(i: int) -> None:
        text, right = form["options"][i]
        form["options"][i] = (text, not right)
        write(redraw=True)

    def corrects() -> int:
        return sum(right for _, right in form["options"])

    def add_option() -> None:
        form["options"].append(("", False))
        write(redraw=True)

    def cells(i: int, option: tuple[str, bool]) -> None:
        text, right = option
        ui.input(value=text, placeholder="Option text",
                 on_change=lambda e, i=i: option_changed(i, e.value or "")) \
            .props("dense outlined").classes("grow min-w-0").mark(f"{name}-option{i}")
        icon = ("check_box" if right else "check_box_outline_blank") if corrects() >= 2 else \
            ("radio_button_checked" if right else "radio_button_unchecked")
        ui.button(icon=icon, on_click=lambda i=i: set_correct(i)) \
            .props(f"flat dense round color={'positive' if right else 'grey-7'}") \
            .tooltip("Correct (filled in the solutions PDF): one correct option prints round bubbles, "
                     "two or more square boxes, mark all that apply").mark(f"{name}-correct{i}")

    @ui.refreshable
    def options() -> None:
        form_rows(form, "options", cells, write, name, "option")
        n = corrects()
        shape = ("No correct option yet: tick the correct one (or several)" if not n else
                 "One answer: round bubbles" if n == 1 else f"Mark all that apply ({n} correct): square boxes")
        ui.label(shape).classes("text-xs " + ("text-negative" if not n else "text-grey-7")) \
            .mark(f"{name}-shape")

    with ui.column().classes("w-full gap-0.5 omr-subrows"):   # framed: their crosses apart from the element's
        options()
    ui.button("Add option", icon="add", on_click=add_option).props("flat dense no-caps size=sm") \
        .mark(f"{name}-add-option")


def gaps_field(sub: E.Sub, text: str, update, name: str) -> None:
    """Fill the gaps as one text field of light markup (a small CodeMirror), each gap
    `<<answer>>` (a list: lines starting with `+`; in a code block the question's
    `gap-delimiters`), the gaps coloured (`editor.gap_marks`); Make gap wraps the selection;
    the number of gaps under it, or why it can't be written (Save refuses it:
    `sub.gaps_error`); `name` marks them (tests)."""
    def count(value: str) -> str:
        """Why the text can't be written (Save refuses it), else nothing: the gap count is not shown."""
        try:
            E.all_gaps(value, E.delimiters(sub))
        except ValueError as e:
            return f"❌ This text {e}"
        return ""

    def colours(value: str) -> list[dict]:
        # the gaps, code and math from `gap_marks`; bold, italic and sections as in the other text fields
        look = [m for m in E.markup_marks(value) if m[2] in ("bold", "italic", "dim", "sec")]
        return [{"kind": "mark", "from": a, "to": z, "class": "typ-" + c}
                for a, z, c in sorted(E.gap_marks(value, E.delimiters(sub)) + look)]

    def changed(value: str) -> None:
        problem = ""   # the Typst the text makes can't be written (an unclosed `$`...): said under the field
        try:
            body = E.gaps_body(value)
            E.code_gaps(value, E.delimiters(sub))
        except ValueError as e:
            sub.gaps_error, sub.edited = str(e), True
        else:
            try:
                update(body)
            except E.EditorError as e:
                sub.gaps_error, sub.edited = str(e), True
                problem = "❌ " + re.sub(r"^line \d+: ", "", str(e)) + ": the exam keeps its previous text until this is fixed"
            else:
                sub.gaps_error = ""
        info.set_text(problem or count(value))
        info.set_visibility(bool(info.text))
        info.classes(replace="text-xs " + ("text-negative" if sub.gaps_error else "text-grey-7"))

    async def make_gap() -> None:
        parts = await ui.run_javascript(
            f"const v = getElement({field.id}).editor, d = v.state.doc.toString(), s = v.state.selection.main; "
            "return [d.slice(0, s.from), d.slice(s.from, s.to), d.slice(s.to)];")
        before, selected, after = parts
        span = next(((a, b) for a, b in E.gap_spans(before + selected + after)[1] if a < len(before) < b), None)
        in_code = span is not None and (before + selected)[span[0]:span[0] + 3] == "```"
        if span is not None and not in_code:   # inside `code` or $math$ the marks are text, not a gap
            ui.notify("A gap can't be inside `code` or $math$: select the whole `code` "
                      "(the backticks too) to make it the answer", type="warning")
            return
        if in_code and "\n" in selected:
            ui.notify("A gap in a code block is on one line", type="warning")
            return
        opening, closing = E.delimiters(sub) if in_code else (E.GAP_OPEN, E.GAP_CLOSE)
        value = f"{before}{opening}{selected}{closing}{after}"
        field.value = value
        caret = utf16(value, len(before + opening + selected) + (len(closing) if selected else 0))
        ui.run_javascript(f"setTimeout(() => {{ const v = getElement({field.id}).editor; v.focus(); "
                          f"v.dispatch({{selection: {{anchor: Math.min({caret}, v.state.doc.length)}}}}); }}, 100)")

    field = text_field(text, changed, colours, "", f"{name}-text")   # colours painted after `changed`
    with ui.row().classes("w-full items-center gap-2"):
        ui.button("Make gap", icon="space_bar", on_click=make_gap).props("outline dense no-caps size=sm color=primary") \
            .tooltip("Wraps the selected text in << >>: a gap, its answer inside (shown in the solutions PDF). "
                     "Example: In Python, a loop that never ends is an <<infinite>> loop. A list: lines "
                     "starting with +. In a ``` code block too: for i in <<range>>(10):") \
            .mark(f"{name}-make-gap")
        ui.label("Select text and press this button to add a gap.").classes("text-xs text-grey-7")
    info = ui.label(count(text)).classes("text-xs text-negative").mark(f"{name}-gaps")   # only an error, under the button's line
    info.set_visibility(bool(info.text))


# -- Sub-question controls: skip, flags, points, form -----------------------------------------
def skip_button(sub: E.Sub, nm: str, write, block_list) -> None:
    """The eye at the right end of a sub-question's line (folded or opened), as on the questions."""
    if not sub.readable:
        return

    def toggle() -> None:
        sub.set_arg("skip", None if sub.skipped else "true")
        write()
        block_list.refresh()
    ui.button(icon="visibility_off" if sub.skipped else "visibility", on_click=toggle) \
        .props("flat dense round").classes("ml-auto shrink-0").mark(f"{nm}-skip") \
        .on("click", js_handler="(e) => e.stopPropagation()") \
        .tooltip("Put the sub-question back in the exam" if sub.skipped else
                 "Skip: leave it out of the PDFs (kept in the source, skip: true); the letters after it shift")


def sub_flags(sub: E.Sub, nm: str, write, block_list) -> None:
    """The bottom of a sub-question's card, on the right: Bonus, and Separate sheet (open question,
    drawing)."""
    if not sub.readable:
        return

    def separate(on: bool) -> None:
        """Answered on a separate sheet: its answer-space arguments go (the style refuses them)."""
        for key in E.SPACE_ARGS[sub.func] if on else ():
            sub.set_arg(key, None)
        sub.set_arg("separate-sheet", "true" if on else None)
        write()
        block_list.refresh()

    def bonus(on: bool) -> None:
        sub.set_arg("bonus", "true" if on else None)
        write()
    with ui.row().classes("w-full justify-end items-center gap-4 omr-args"):
        if sub.func in ("open-question", "drawing"):
            with ui.checkbox("Separate sheet", value=sub.arg("separate-sheet") == "true",
                             on_change=lambda e: separate(e.value)).props("dense size=sm") \
                    .mark(f"{nm}-separate-sheet"):
                ui.icon("description", size="xs", color="primary").classes("ml-1")   # as the Grading's separate-sheet icon
                ui.tooltip("Answered on a separate sheet: a one-line note in the exam, not read.\n"
                           "Graded with the manual score only.").classes("whitespace-pre-line")
        with ui.checkbox("Bonus", value=sub.arg("bonus") == "true", on_change=lambda e: bonus(e.value)) \
                .props("dense size=sm").mark(f"{nm}-bonus"):
            ui.icon("star", size="xs", color="amber-8").classes("ml-1")   # after the word, as the exam's BONUS tag
            ui.tooltip("A BONUS tag; its weight is not counted in the total")


def sub_args(sub: E.Sub, nm: str, write, block_list) -> None:
    """A sub-question's points (error budget, weight, bonus) and its type's arguments
    (columns; lines, ruled, pages; height, pages), as fields; marked `<nm>-<argument>` (tests)."""
    if not sub.readable:
        return

    def fit(label: str) -> str:
        """A number field just wide enough for its label and the arrows (about 0.47 em a letter at
        the label's size, plus the arrows); its placeholder is cut if longer (the tooltip says it)."""
        return f"width: calc({len(label) * 0.4:.2f}em + 1.5rem)"   # letters + the arrows' fixed room

    def set_arg(key: str, value: str | None, redraw: bool = False) -> None:
        sub.set_arg(key, value)
        write()
        if redraw:
            block_list.refresh()

    def number(key: str, value: str, pattern: str = r"\d+(\.\d+)?", unit: str = "", zero: bool = False) -> bool:
        value = (value or "").strip()
        if not value or value == "default" or (zero and re.fullmatch(r"0+(\.0*)?", value)):   # as empty
            set_arg(key, None)
            return False
        elif re.fullmatch(pattern, value) and float(value) > 0:
            set_arg(key, value + unit)
        else:
            return False
        return bool(value)

    def field(key: str, label: str, pattern: str = r"\d+(\.\d+)?", unit: str = "",
              tip: str = "", default: str = "", step: float = 1,
              zero: bool = False) -> ui.input:
        """`zero`: 0 is a value (the default: written as no argument)."""
        value = sub.arg(key) or ""
        if unit and value.endswith(unit):
            value = value[:-len(unit)]

        def changed(e) -> None:
            number(key, e.value, pattern, unit, zero)

        def bump(delta: float) -> None:
            """The arrows: the value (empty: its default, or 0) plus or minus `step`, kept above 0."""
            if box.props.get("disable"):
                return
            typed = (box.value or "").strip()
            try:
                current = float(typed or default or 0)
            except ValueError:   # "default" (the number of options or gaps): from 0
                current = 0.0
            if current + delta > 0 or (zero and current + delta == 0):
                box.value = f"{current + delta:g}"   # its on_change writes it
        # empty: the default in grey (a placeholder, not written to the source), the label kept above it
        box = ui.input(label, value=value, placeholder=default, on_change=changed) \
            .props("dense" + (" stack-label" if default else "")).style(fit(label)).mark(f"{nm}-{key}")
        with box.add_slot("append"), ui.column().classes("gap-0 omr-step"):   # increment / decrement
            ui.button(icon="arrow_drop_up", on_click=lambda: bump(step)) \
                .props("flat dense round size=xs tabindex=-1").mark(f"{nm}-{key}-up")
            ui.button(icon="arrow_drop_down", on_click=lambda: bump(-step)) \
                .props("flat dense round size=xs tabindex=-1").mark(f"{nm}-{key}-down")
        if tip:   # one line per sentence
            with box:
                ui.tooltip(tip).classes("whitespace-pre-line")
        return box

    budget_default = {"multiple-choice": ("1 per correct option", "the number of correct options, one point per option"),
                      "fill-gaps": ("1 per gap", "the number of gaps, one point per gap")}.get(sub.func, ("1", "1"))
    field("error-budget", "Error budget", default=budget_default[0],
          tip="The errors the grader can take away before it scores 0.\n" + f"Empty: {budget_default[1]}.")
    field("weight", "Weight", default="1", step=0.5,
          tip="Its weight in the exam's score:\nwhat is left of the error budget, times the weight.\nEmpty: 1.")
    if sub.func == "multiple-choice":
        def stepper(key: str, label: str, value: str, placeholder: str, on_change, bump, tip: str,
                    readonly: bool = False) -> ui.input:
            """An input with the up / down arrows, as the error budget's (marks `<nm>-<key>`)."""
            box = ui.input(label, value=value, placeholder=placeholder, on_change=on_change) \
                .props("dense stack-label" + (" readonly" if readonly else "")).style(fit(label)).mark(f"{nm}-{key}")
            with box.add_slot("append"), ui.column().classes("gap-0 omr-step"):
                ui.button(icon="arrow_drop_up", on_click=lambda: bump(1)) \
                    .props("flat dense round size=xs tabindex=-1").mark(f"{nm}-{key}-up")
                ui.button(icon="arrow_drop_down", on_click=lambda: bump(-1)) \
                    .props("flat dense round size=xs tabindex=-1").mark(f"{nm}-{key}-down")
            with box:
                ui.tooltip(tip).classes("whitespace-pre-line")
            return box

        def columns_changed(e) -> None:   # empty or "auto": the style decides; else 1 to 4
            value = (e.value or "").strip()
            if not value or value == "auto":
                set_arg("columns", None)
            elif re.fullmatch(r"[1-4]", value):
                set_arg("columns", value)

        def columns_bump(delta: int) -> None:
            typed = (columns_box.value or "").strip()
            current = int(typed) if re.fullmatch(r"[1-4]", typed) else 0
            new = max(0, min(4, current + delta))
            columns_box.value = str(new) if new else ""   # 0: auto (its on_change writes it)
        columns_box = stepper("columns", "Columns", sub.arg("columns") if sub.arg("columns") in
                              ("1", "2", "3", "4") else "", "auto", columns_changed, columns_bump,
                              "From 1 to 4. Empty: on one line if they fit, else two columns.")

        # the options' font: two buttons showing "aA" drawn in SVG, at 8 pt (small, writes size: "small")
        # and at 11 pt (normal); the chosen one filled
        def font_buttons() -> None:
            small = sub.arg("size") == '"small"'

            def choose(value: str) -> None:
                set_arg("size", '"small"' if value == "small" else None)
                font_buttons.refresh()
            with ui.button_group().props("unelevated").classes("bg-white"):
                for value, pt in (("small", 8), ("normal", 11)):
                    chosen = (value == "small") == small
                    with ui.button(on_click=functools.partial(choose, value)) \
                            .props("dense no-caps " + ("color=primary" if chosen else "color=white text-color=primary")) \
                            .mark(f"{nm}-size-{value}"):
                        ui.html(f'<svg xmlns="http://www.w3.org/2000/svg" width="26" height="18" viewBox="0 0 26 18">'
                                f'<text x="13" y="14" text-anchor="middle" font-size="{pt}pt" fill="currentColor">aA</text></svg>',
                                sanitize=False)
                        ui.tooltip("The font of the options (not the question): " +
                                   ("smaller (80%)" if value == "small" else "normal"))
        font_buttons = ui.refreshable(font_buttons)
        font_buttons()
    if sub.func in ("open-question", "drawing") and sub.arg("separate-sheet") != "true":
        space_key, space_pattern, space_unit = ("lines", r"\d+", "") if sub.func == "open-question" \
            else ("height", r"\d+(\.\d+)?", "cm")
        space = field("lines", "Lines", pattern=r"\d+", default="2", tip="Ruled lines.\nEmpty: 2.") if sub.func == "open-question" \
            else field("height", "Height (cm)", unit="cm", step=0.5, tip="The frame's height (at most one page)")
        pages = field("pages", "Pages", pattern=r"\d+", default="0", zero=True,
                      tip="Full answer pages after the question, only when it is alone in its question.\n"
                          "0 (or empty): none. With pages, the lines (or the height) are off.")

        def pages_on(e=None) -> None:
            """Pages above 0: the lines (the height) off, out of the source but their value kept in
            the box; back to 0: written again."""
            on = (pages.value or "").strip().isdigit() and int(pages.value) > 0
            space.props(add="disable") if on else space.props(remove="disable")
            if e is not None:   # a change, not the first call
                if on:
                    set_arg(space_key, None)
                else:
                    number(space_key, space.value, space_pattern, space_unit)
        pages.on_value_change(pages_on)
        pages_on()
        if sub.func == "open-question":   # the frame's look: ruled: and grid: exclude each other
            def look(value: str) -> None:
                sub.set_arg("grid", "true" if value == "grid" else None)
                set_arg("ruled", "false" if value == "empty" else None)
            current = "grid" if sub.arg("grid") == "true" else "empty" if sub.arg("ruled") == "false" else "ruled"
            with ui.select({"ruled": "Ruled", "grid": "Grid", "empty": "Empty"}, value=current,
                           on_change=lambda e: look(e.value)).props("dense options-dense") \
                    .classes("w-24").mark(f"{nm}-lines-style"):
                ui.tooltip("The answer space's style. Ruled: lines. Grid: a thin gray 5 mm grid. Empty: the frame alone.\n"
                           "The height from Lines; always transcribed.").classes("whitespace-pre-line")


def sub_form(sub: E.Sub, nm: str, write, block_list, source: Path, relabel=lambda: None) -> None:
    """A sub-question's blocks as fields: its text, then the options and a comment (multiple
    choice), the gaps and a comment (fill the gaps), the solution (open question, drawing);
    Typst text where the form can't read them; the whole sub-question as Typst if unreadable.
    `relabel()` updates its type badge (the shape of a multiple choice follows its correct options)."""
    if not sub.readable:
        def typst(value: str) -> None:
            sub.text = value
            write()
        ui.label("Typst: an argument or a block the form doesn't know").classes("text-xs text-grey-7")
        ui.textarea(value=sub.text, on_change=lambda e: typst(e.value or "")) \
            .props("outlined rows=1 spellcheck=false").classes("w-full font-mono text-sm omr-fit") \
            .mark(f"{nm}-typst")
        return

    def set_block(at: int, value: str) -> None:   # an optional block emptied goes
        if at >= E.BLOCKS[sub.func][0] and not value.strip():
            del sub.blocks[at:]
        else:
            sub.blocks.extend([""] * (at + 1 - len(sub.blocks)))
            sub.blocks[at] = value
        sub.edited = True
        write()

    def block(at: int) -> str:
        return sub.blocks[at] if at < len(sub.blocks) else ""

    if sub.func == "fill-gaps":
        field_label("Question text")
        text = E.gaps_text(sub.blocks[0])
        if text is None:   # more than light markup: a #blank with arguments, code...
            markup_area(sub.blocks[0], lambda v: set_block(0, v), "Text with #blank[answer] gaps",
                        (f"{nm}-text", f"{nm}-text-typst"), typst=True)
        else:
            gaps_field(sub, text, lambda v: set_block(0, v), nm)
        markup_area(block(1), lambda v: set_block(1, v), "Comment (solutions PDF only, optional)",
                    (f"{nm}-comment", f"{nm}-comment-typst"))
        return
    field_label("Question text")
    markup_area(sub.blocks[0], lambda v: set_block(0, v), "", (f"{nm}-text", f"{nm}-text-typst"), always_text=True)
    if sub.func == "drawing" and sub.arg("separate-sheet") != "true":   # its Grid and Image, below the question text
        def set_arg(key: str, value: str | None, redraw: bool = False) -> None:
            sub.set_arg(key, value)
            write()
            if redraw:
                block_list.refresh()

        with ui.row().classes("items-center gap-3"):
            ui.checkbox("Grid", value=sub.arg("grid") == "true",
                        on_change=lambda e: set_arg("grid", "true" if e.value else None)).props("dense size=sm") \
                .mark(f"{nm}-grid").tooltip("A thin gray grid (5 mm) in the frame")
            picture = (sub.arg("image") or "").strip('"')

            async def upload_picture(e) -> None:
                name = e.file.name
                if Path(name).suffix.lower() not in IMAGE_TYPES:
                    ui.notify(f"{name}: not an image Typst reads ({', '.join(IMAGE_TYPES)})", type="warning")
                    return
                path = store_image(source.parent, name, await e.file.read())
                set_arg("image", f'"{path}"', redraw=True)
                picture_dialog.close()

            with ui.dialog() as picture_dialog, ui.card().classes("w-96"):
                ui.label("Choose the image").classes("font-bold")
                ui.label("Copied to the images folder of the exam; shown fitted in the frame.") \
                    .classes("text-xs text-grey-7")
                ui.upload(on_upload=upload_picture, auto_upload=True, max_files=1) \
                    .props(f'accept="{",".join(IMAGE_TYPES)}" flat bordered').classes("w-full") \
                    .mark(f"{nm}-image-upload")
                with ui.row().classes("w-full"):
                    ui.space()
                    ui.button("Cancel", on_click=picture_dialog.close).props("flat")
            ui.button("Image", icon="image", on_click=picture_dialog.open) \
                .props("outline dense no-caps size=sm").mark(f"{nm}-image") \
                .tooltip("An image in the frame, as a background to draw on (fitted, centred). Not with pages.")
            if picture:
                ui.label(picture).classes("text-xs font-mono text-grey-7 truncate")
                ui.button(icon="close", on_click=lambda: set_arg("image", None, redraw=True)) \
                    .props("flat dense round size=xs").mark(f"{nm}-image-clear").tooltip("Remove the image")
    if sub.func == "multiple-choice":
        options = E.options_form(sub.blocks[1])
        if options is None:
            markup_area(sub.blocks[1], lambda v: set_block(1, v), "Options: - text, - #correct[text]",
                        (f"{nm}-options", f"{nm}-options-typst"), typst=True)
        else:
            form = {"options": options}

            def options_changed() -> None:
                set_block(1, E.options_text(form["options"]))
                relabel()
            choice_form(form, options_changed, nm)
        markup_area(block(2), lambda v: set_block(2, v), "Comment (solutions PDF only, optional)",
                    (f"{nm}-comment", f"{nm}-comment-typst"))
    else:
        hint = "" if sub.func == "open-question" else "Short description of the drawing (optional)"
        if sub.func == "open-question":
            field_label("Expected solution (optional, for the solutions PDF)")
        markup_area(sub.blocks[1], lambda v: set_block(1, v), hint,
                    (f"{nm}-solution", f"{nm}-solution-typst"))


# -- The header card --------------------------------------------------------------------------
def header_block(k: int, b: E.Block, folder: Path | None, source: Path, state: dict, edit, save_source) -> None:
    """The exam's details (the #show: exam.with(...) header), folded at first, its summary in
    the fold's title: fields in three groups (the titles; the exam identifier, read-only once
    copies were made; the instructions box), each writing only its own argument; an argument
    the fields can't read stays Typst in its place. Typst (a switch) edits the whole header;
    a header the fields can't read opens there with the reason, and Save refuses (the view
    stays Visual) until it is fixed."""
    lead = b.text[:len(b.text) - len(b.text.lstrip())]
    trail = b.text[len(b.text.rstrip()):] if b.text.strip() else ""
    made = print_pdf(source).exists()   # copies were made: the exam copies PDF is there

    def locked() -> bool:   # copies were made, and the lock wasn't overridden (Unlock, this page only)
        return bool(made) and not state.get("codes_unlocked")

    def text() -> str:
        return state["blocks"][k].text

    def set_text(new: str) -> None:
        block = state["blocks"][k]
        if new != block.text:
            edit(k, dataclasses.replace(block, text=new))
            check()
            summary.set_text(header_summary(new))

    def set_arg(name: str, value: str | None) -> None:
        set_text(E.set_header_arg(text(), name, value))

    def typed(value: str) -> None:   # the whole header as Typst
        set_text(lead + (value or "").strip() + trail)
        cm.decorations = typst_colours((value or "").strip())

    def check() -> None:
        try:
            safe_parse(E.write(state["blocks"]))
            state["header_problem"] = None if E.header_args(text()) is not None \
                else "the fields can't read #show: exam.with(...)"
        except E.EditorError as e:
            state["header_problem"] = str(e)
        problem.set_text(f"❌ {state['header_problem']}: fix it here (Save waits)" if state["header_problem"] else "")
        problem.set_visibility(bool(state["header_problem"]))

    def as_typst(value: bool) -> None:
        state["header_typst"] = value
        if value:
            cm.value = text().strip()
        else:
            fields.refresh()
        cm.set_visibility(value)
        fields_box.set_visibility(not value)

    def group_title(title: str, note: str = "") -> None:
        with ui.row().classes("items-baseline gap-2 pt-1"):
            ui.label(title).classes("text-xs uppercase tracking-wide text-grey-6")
            if note:
                ui.label(note).classes("text-xs text-grey-6")

    def string_field(name: str, label: str, classes: str, tip: str, placeholder: str = "") -> None:
        arg = E.header_args(text()).get(name)
        value = E.header_string(arg)
        if value is None:   # more than a string: Typst, as written
            box = ui.input(f"{label} (Typst)", value=arg.written,
                           on_change=lambda e: set_arg(name, (e.value or "").strip() or None)) \
                .props("outlined dense stack-label").classes(classes + " font-mono").mark(f"header-{name}")
        else:
            box = ui.input(label, value=value, placeholder=placeholder,
                           on_change=lambda e: set_arg(name, E.quote(e.value) if (e.value or "").strip() else None)) \
                .props("outlined dense" + (" stack-label" if placeholder else "")).classes(classes) \
                .mark(f"header-{name}")
        with box:
            ui.tooltip(tip).classes("whitespace-pre-line")

    def date_field() -> None:
        """The exam's date (`date: "2026-12-15"`, printed after the title): a calendar; empty, none."""
        arg = E.header_args(text()).get("date")
        value = E.header_string(arg)
        if value is None or (value and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value)):   # Typst, as written
            ui.input("Date (Typst)", value=arg.written,
                     on_change=lambda e: set_arg("date", (e.value or "").strip() or None)) \
                .props("outlined dense stack-label").classes("w-44 shrink-0 font-mono").mark("header-date")
            return

        def chosen(new: str | None) -> None:   # written once whole (or emptied)
            if new is None or re.fullmatch(r"\d{4}-\d{2}-\d{2}", new):
                set_arg("date", E.quote(new) if new else None)
        box = ui.input("Date", value=value, on_change=lambda e: chosen((e.value or "").strip() or None)) \
            .props("outlined dense clearable mask='####-##-##'").classes("w-44 shrink-0").mark("header-date")
        with box:
            ui.tooltip("The exam's date, printed after the title on page 1 (empty: none)")
            with box.add_slot("append"):
                with ui.icon("event").classes("cursor-pointer"):
                    with ui.menu() as menu:
                        ui.date(mask="YYYY-MM-DD").bind_value(box).on_value_change(lambda: menu.close())

    def session_field(shown) -> None:
        """The course session (`session: 2`, a whole number), the end of the exam identifier when there is one;
        empty, none. Locked with the codes once copies were made."""
        arg = E.header_args(text()).get("session")
        if arg is not None and not re.fullmatch(r"\d+", arg.written):   # Typst, as written
            box = ui.input("Session (Typst)", value=arg.written,
                           on_change=lambda e: (set_arg("session", (e.value or "").strip() or None), shown())) \
                .props("outlined dense stack-label").classes("w-32 font-mono").mark("header-session")
        else:
            box = ui.number("Session", value=int(arg.written) if arg else None, min=1, step=1, format="%d",
                            on_change=lambda e: (set_arg("session", str(int(e.value)) if e.value and e.value >= 1
                                                         else None), shown())) \
                .props("outlined dense stack-label").classes("w-28 font-mono").mark("header-session")
        box.validation = lambda v: None   # nothing to check, but the line under it is kept free like the code boxes'
        if locked():
            box.disable()
        with box:
            ui.tooltip("Copies were made with this identifier: changing it now, the printed QR codes would "
                       "no longer match the exam" if locked() else
                       "Optional, a whole number (e.g. 2): follows the course code in the exam identifier, in every "
                       "page's QR code")

    def language_field() -> None:
        """The exam's code language (`code-language: "python"`): how inline code and code blocks without
        a language are highlighted; a combo box of the languages Typst knows. Python, the style's default, is
        not written (the argument removed)."""
        arg = E.header_args(text()).get("code-language")
        value = E.header_string(arg)
        if value is None:   # more than a string: Typst, as written
            ui.input("Code language (Typst)", value=arg.written,
                     on_change=lambda e: set_arg("code-language", (e.value or "").strip() or None)) \
                .props("outlined dense stack-label").classes("w-44 shrink-0 font-mono").mark("header-code-language")
            return
        current = value or "python"
        languages = LISTING_LANGUAGES if current in LISTING_LANGUAGES else {current: current} | LISTING_LANGUAGES

        def chosen(new: str) -> None:
            set_arg("code-language", None if new == "python" else E.quote(new))
        with ui.select(languages, value=current, label="Code language", with_input=True, new_value_mode="add-unique",
                       on_change=lambda e: chosen(re.sub(r"[^\w+#.-]", "", e.value or "") or "python")) \
                .props("outlined dense").classes("w-44 shrink-0").mark("header-code-language"):
            ui.tooltip("How code is highlighted when it names no language: `inline code` and code blocks "
                       "without a tag (a block's own tag, ```java, wins). Plain text: no highlighting")

    def code_field(name: str, label: str, example: str, shown) -> None:
        value = E.header_string(E.header_args(text()).get(name))

        def changed(e) -> None:
            v = (e.value or "").strip().upper()   # the box capitalises what is typed
            if E.CODE.fullmatch(v):
                set_arg(name, E.quote(v))
                shown()
        box = ui.input(label, value=value if value is not None else "", placeholder=example, on_change=changed) \
            .props("outlined dense stack-label").classes("w-28 font-mono") \
            .mark(f"header-{name}")
        capital_code(box)
        if value is None or locked():
            box.disable()
        with box:
            ui.tooltip("Copies were made with this code: changing it now, the printed QR codes would "
                       "no longer match the exam" if locked() else
                       f"Capitals and digits only (e.g. {example}): it goes in every page's QR code")

    def unlock_dialog() -> None:
        """The codes locked since copies were made: unlocked after a warning; refused once scans were
        read with those copies (grading uses them)."""
        if snapshot.read_with(folder) is not None:
            ui.notify("Scans were already read with the printed copies: their codes can't change any more.",
                      type="negative", multi_line=True)
            return

        def unlock() -> None:
            state["codes_unlocked"] = True
            fields.refresh()
        with theme.dialog("Unlock the exam identifier?", "md",
                          ("Unlock", "lock_open", unlock, "negative")) as dialog:
            ui.label(f"Copies were made on {str(made).replace('T', ' ')}. The exam identifier (course, term "
                     "and exam codes, and the session) is printed in the QR code of every page.").classes("text-sm")
            theme.status("warning", "If a code changes, copies already printed can't be read: their QR codes "
                                    "no longer match the exam. Make the exam copies PDF again and print every "
                                    "copy again; throw away the old ones.")
            ui.label("Unlock only if no copies were handed out yet.").classes("text-sm font-bold")
        open_once(dialog)

    def identifier() -> str:
        return E.exam_identifier(text(), "?")

    def id_label_row() -> None:
        """What the identifier line on page 1 asks for, ID or Email, where the class list doesn't decide it (no
        class list, copies without names, a list without that column): exam.toml's id_label, and the user
        settings' default of new exams. With a class list its own label is shown instead (chosen with the
        list). Locked with the codes once copies were made (the label's width moves the identifier box); a
        new one builds again."""
        folder = source.parent
        current = identifier_label(folder)

        def pick(value: str) -> None:
            if value == current:
                return
            save_config(folder, config(folder) | {"id_label": value})
            A.CTX.settings["id_label"] = value   # the default of the next new exam
            settings.save(A.CTX.settings)
            fields.refresh()
            if not STEP["running"]:
                save_source(build=True)
        with ui.row().classes("items-center gap-3 no-wrap pb-1"):
            ui.label("Students write their").classes("text-sm text-grey-8")
            if roster_path(folder) is not None:
                ui.label(f"{current} (the class list's label)").classes("text-sm font-medium") \
                    .mark("header-id-label").tooltip("Chosen with the class list (Generate > Class list)")
                return
            toggle = ui.toggle(list(settings.ID_LABELS), value=current if current in settings.ID_LABELS else None,
                               on_change=lambda e: e.value and pick(e.value)) \
                .props("dense no-caps unelevated spread").classes("w-36 border border-grey-5") \
                .mark("header-id-label")
            if locked():
                toggle.disable()
            with toggle:
                ui.tooltip("Copies were made with this label: changing it now would move the identifier box "
                           "they are read with (unlock the codes to change it)" if locked() else
                           "What the line under the names asks for. Used when no class list decides it "
                           "(no class list, copies without names, a list without that column); remembered "
                           "for new exams. Changing it builds again")

    @ui.refreshable
    def fields() -> None:
        args = E.header_args(text())
        if args is None:
            return
        group_title("Exam")
        with ui.row().classes("w-full gap-3 no-wrap items-center"):
            string_field("course", "Exam Title", "grow min-w-0", "Printed at the top of page 1",
                         "Title")

            def code_in_title(e) -> None:
                A.CTX.settings["code_in_title"] = bool(e.value)
                settings.save(A.CTX.settings)
                if not STEP["running"]:
                    save_source(build=True)
            ui.switch("Code in the title", value=A.CTX.settings["code_in_title"], on_change=code_in_title) \
                .props("dense").classes("shrink-0 pb-5").mark("header-code-in-title") \
                .tooltip("On: the title printed on page 1 starts with the course code (and the session): "
                         "CP1-2 — Title. A user setting, for every exam; changing it builds again")
        with ui.row().classes("w-full gap-3 no-wrap"):
            string_field("title", "Subtitle", "grow min-w-0", "Printed under the course, on page 1",
                         "Subtitle above the main title")
            string_field("short", "Header", "w-56 shrink-0",
                         "Printed at the top of every page after the first, before the Name line",
                         "Header")
            date_field()
        id_label_row()
        group_title("Exam identifier", "in the QR code of every page")
        with ui.row().classes("items-center gap-2 no-wrap"):
            shown = []   # the identifier's label, after the fields
            for i, (name, label, example) in enumerate(zip(E.HEADER_CODES, ("Course code", "Term code", "Exam code"),
                                                           ("ABC1", "F26", "Q"))):
                if i:
                    ui.label("–").classes("text-grey-6 pb-5")
                code_field(name, label, example, lambda: shown and shown[0].set_text(identifier()))
                if not i:   # the session follows the course code in the identifier
                    ui.label("–").classes("text-grey-6 pb-5")
                    session_field(lambda: shown and shown[0].set_text(identifier()))
            shown.append(ui.label(identifier()).classes("font-mono text-base font-medium pl-3 pb-5")
                         .mark("header-identifier"))
            if locked():
                ui.icon("lock", size="xs").classes("text-grey-7 pb-5") \
                    .tooltip("Copies were made: the codes are locked, so that the printed QR codes match the exam")
                ui.button("Unlock", icon="lock_open", on_click=unlock_dialog) \
                    .props("flat dense no-caps size=sm color=negative").classes("mb-5").mark("header-unlock") \
                    .tooltip("Change the codes anyway (asks first)")
            elif made:
                ui.icon("lock_open", size="xs", color="negative").classes("pb-5") \
                    .tooltip("Unlocked: the printed copies no longer match if a code changes")
        instructions_group(args.get("instructions"))
        group_title("Code", "how code without a specified language is highlighted by default")
        language_field()

    def instructions_group(arg: E.HeaderArg | None) -> None:
        group_title("Instructions", "the box on page 1")
        form = E.instructions_form(arg)
        if form is None:   # more than the four choices: Typst, in its place
            def raw(value: str) -> None:
                set_arg("instructions", (value or "").strip() or None)
                raw_cm.decorations = typst_colours(value or "")
            raw_cm = ui.codemirror(arg.written, line_wrapping=True, on_change=lambda e: raw(e.value)) \
                .classes("w-full omr-raw omr-typst").mark("header-instructions-typst") \
                .tooltip("The instructions argument as Typst: the fields can't read it")
            raw_cm.decorations = typst_colours(arg.written)
            return
        texts = {"extra": form.text if form.kind == "extra" else "", "own": form.text if form.kind == "own" else ""}

        def write() -> None:
            ins = E.Instructions(choice.value, texts.get(choice.value, ""))
            value = E.instructions_text(ins)
            had = E.header_args(text()).get("instructions") is not None
            set_arg("instructions", value if had or value != "auto" else None)

        def chosen(e) -> None:   # the user's own rules or text (as last saved) in an empty field
            key = {"extra": "my_rules", "own": "my_own_text"}.get(choice.value)
            if key and not texts[choice.value].strip():
                texts[choice.value] = A.CTX.settings[key]
            write()
            area.refresh()

        def typed(e) -> None:
            texts[choice.value] = e.value or ""
            write()
        choice = ui.select({"default": "Default rules", "extra": "Default rules + my rules", "own": "My own text",
                            "none": "No instructions box"}, label="Instructions", value=form.kind,
                           on_change=chosen) \
            .props("outlined dense options-dense").classes("w-64").mark("header-instructions")

        @ui.refreshable
        def area() -> None:
            if choice.value in ("default", "extra"):
                ui.label("Pen, not pencil · how to fill and change a choice (if there is multiple choice) · "
                         "write only in the answer spaces · not on the QR codes and corner squares · "
                         "hand in every page").classes("text-xs text-grey-7")
            if choice.value == "extra":
                ui.textarea(value=texts["extra"], placeholder="One rule per line, after the default ones: "
                            "Calculators allowed.", on_change=typed) \
                    .props("outlined dense rows=1").classes("w-full omr-form omr-fit").mark("header-rules")
            elif choice.value == "own":
                ui.textarea(value=texts["own"], placeholder="The whole box: your text (- at the start of a "
                            "line: a list)", on_change=typed) \
                    .props("outlined dense rows=1").classes("w-full omr-form omr-fit").mark("header-own")
            elif choice.value == "none":
                ui.label("No instructions box").classes("text-xs text-grey-7")
        area()

    readable = E.header_args(b.text) is not None
    if not readable:
        state["header_typst"] = True
    with ui.expansion(value=state["header_open"] or not readable,
                      on_value_change=lambda e: state.update(header_open=e.value)) \
            .classes("w-full").props("dense header-class='px-0'").mark("header-fold") as fold:
        with fold.add_slot("header"), ui.row().classes("w-full items-center gap-2 no-wrap omr-minfit"):
            ui.icon("description", size="sm").classes("text-grey-7 shrink-0")
            ui.label("Exam details").classes("font-medium shrink-0 whitespace-nowrap")
            summary = ui.label(header_summary(b.text)).classes("text-sm text-grey-7 truncate omr-fill") \
                .mark("header-summary")
        with ui.column().classes("w-full gap-2 pb-2"):
            with ui.row().classes("w-full items-center"):
                problem = ui.label().classes("text-xs text-negative").mark("header-problem")
                ui.space()
                ui.switch("Typst", value=state["header_typst"], on_change=lambda e: as_typst(e.value)) \
                    .props("dense").classes("text-sm").mark("header-typst") \
                    .tooltip("The header as Typst code (the #import and #show: exam.with(...))")
            with ui.column().classes("w-full gap-2") as fields_box:
                fields()
            fields_box.set_visibility(not state["header_typst"])
            cm = ui.codemirror(b.text.strip(), line_wrapping=True, on_change=lambda e: typed(e.value)) \
                .classes("w-full omr-raw omr-typst").mark("header-editor")
            cm.set_visibility(state["header_typst"])
            cm.decorations = typst_colours(b.text.strip())
    check()


# -- The elements of a question (text, table, image, parts...) --------------------------------
def group_view(k: int, items: list, name: str, preview: ui.label | None, source: Path, state: dict, block_list,
               card_group, edit, free: bool = False) -> None:
    """A question's items: the runs of free content (Text, Typst) and the sub-questions,
    lettered when more than one is printed, each with its type, points, arguments and blocks
    as fields; dragged, removed; Add sub-question, Add text. A change of their number or order
    redraws them (the letters): `block_list` is this question's `content_view`, not the whole exam's
    cards (`state["all_cards"]`). `free`: a root free block's boxes (no sub-question)."""
    holder = {"items": items}
    printed = [it for it in items if isinstance(it, E.Sub) and not it.skipped]
    letters = {id(s): f"{chr(ord('a') + i)})" for i, s in enumerate(printed)} if len(printed) > 1 else {}

    def write() -> None:
        if free:
            edit(k, E.Block("free", E.write_free(items, state["blocks"][k].text or "\n")))
            preview.set_text(summary(items) or "(empty)")
            return
        edit(k, E.set_fields(state["blocks"][k], body=E.write_group(items)))
        preview.set_text(summary(items))

    def items_changed(redraw: bool = False) -> None:   # removed or moved: the letters change
        write()
        if redraw:
            block_list.refresh()

    def add(item, at: int | None = None) -> None:   # at: its place (below a card); else the end
        items.append(item) if at is None else items.insert(at, item)
        if isinstance(item, E.Sub) or item.kind in ("text", "typst", "table", "image", "listing", "space"):
            state["open_subs"].add(id(item))   # opened, to fill in (else folded)
        write()
        block_list.refresh()

    def new_table() -> E.Table:
        """A new table card: 3 × 3 empty cells, the style of the exam's last table (else the defaults)."""
        last = E.last_table(state["blocks"])
        return E.Table([[""] * 3 for _ in range(3)], **(last.style() if last else {}))

    def plus_button(i: int, nm: str) -> None:
        """The + of a sub-question: a menu of what the Add buttons under the question add, here
        added right below this card."""
        def fill() -> None:
            if not free:   # a free-content block has no sub-question
                with ui.menu_item("Sub-question", auto_close=False).mark(f"{nm}-plus-sub"):
                    with ui.item_section().props("side"):
                        ui.icon("keyboard_arrow_right")
                    with ui.menu().props("anchor='top end' self='top start'"):
                        for kind, label in E.SUB_TYPES.items():
                            ui.menu_item(label, on_click=lambda kind=kind: add(E.new_sub(
                                kind, A.CTX.settings[f"points_{kind}_budget"],
                                A.CTX.settings[f"points_{kind}_weight"]), i + 1)) \
                                .mark(f"{nm}-plus-sub-{kind}")

            def add_image_below() -> None:
                E.placeholder_image(source.parent)
                add(E.Element("image", E.image_text(E.Image())), i + 1)
            for label, kind, make in (
                    ("Text", "text", lambda: E.Element("text", "")),
                    ("Image", "image", None),
                    ("Table", "table", lambda: E.Element("table", E.table_text(new_table()))),
                    ("Space", "space", lambda: E.Element("space", E.space_text(1.0))),
                    ("Code", "listing", lambda: E.Element("listing", E.listing_text(E.Listing()))),
                    ("Typst", "typst", lambda: E.Element("typst", ""))):
                ui.menu_item(label, on_click=add_image_below if make is None else
                             (lambda make=make: add(make(), i + 1))).mark(f"{nm}-plus-{kind}")
        lazy_menu(ui.button(icon="add").props("flat dense round size=sm color=grey-7").classes("shrink-0")
                  .mark(f"{nm}-plus").on("click", js_handler="(e) => e.stopPropagation()")
                  .tooltip("Add below this sub-question"), fill)

    def free_box(i: int, el: E.Element, handle: ui.icon, remove_button) -> None:
        """Free content: a text field; a table as a grid (a table card); else Typst text.
        Every box folds to its first line (opened when just added) and has an eye (skip)."""
        def first_line(text: str) -> str:
            if el.kind == "table" and (t := E.table_form(text)):   # its caption, the card's title
                size = f"{len(t.rows)} × {len(t.rows[0])}"   # rows × columns
                return f"{t.caption} · {size}" if t.caption.strip() else size
            if el.kind == "image" and (im := E.image_form(text)):   # its caption and its file
                return f"{im.caption} · {Path(im.path).name}" if im.caption.strip() else Path(im.path).name
            if el.kind == "space" and (cm := E.space_form(text)) is not None:
                return f"{cm:g} cm"
            if el.kind == "listing" and (li := E.listing_form(text)):   # its first line of code
                return next((line.strip() for line in li.code.splitlines() if line.strip()), "(empty)")
            return next((line.strip() for line in text.splitlines() if line.strip()), "(empty)")

        def set_text(value: str) -> None:
            el.text, el.edited = value, True
            write()
            if head:
                head[0].set_text(first_line(value))
        head: list[ui.label] = []

        def area() -> None:
            if el.kind == "table":
                table_grid(el, set_text, f"{name}-{i}")
                return
            if el.kind == "image":
                image_card(el, set_text, f"{name}-{i}")
                return
            if el.kind == "listing":
                listing_card(el, set_text, f"{name}-{i}")
                return
            if el.kind == "space":
                space_card(el, set_text, f"{name}-{i}")
                return
            bar = ui.row().classes("gap-1") if el.kind == "typst" else None   # quick buttons, above the field
            cm = markup_area(el.text, set_text, "Text (kept with the sub-question after it)",
                             (f"{name}-{i}-text", f"{name}-{i}-typst"), typst=el.kind == "typst")
            if bar is not None:
                with bar:
                    for code, what, label, template in TYPST_EXAMPLES:
                        ui.button(label, on_click=lambda template=template: insert_at_cursor(cm, template)) \
                            .props("outline dense no-caps size=sm color=grey-8").tooltip(f"{code}: {what}") \
                            .mark(f"{name}-{i}-quick-{label}")

        def folded(opened: bool) -> None:   # folded to its first line, opened when just added
            (state["open_subs"].add if opened else state["open_subs"].discard)(id(el))
        with ui.expansion(value=id(el) in state["open_subs"], on_value_change=lambda e: folded(e.value)) \
                .classes("grow min-w-0").props("dense header-class='px-0'").mark(f"{name}-{i}-fold") as fold:
            with fold.add_slot("header"), ui.row().classes("w-full items-center gap-2 no-wrap omr-minfit"):
                type_badge(E.FREE[el.kind]).classes("shrink-0" + (" omr-struck" if el.skipped else "")) \
                    .mark(f"{name}-{i}-type")
                with ui.row().classes("items-center gap-0 no-wrap shrink-0").bind_visibility_from(fold, "value"):
                    if el.kind == "typst":   # the (i), after the badge: opened only
                        typst_examples(f"{name}-{i}")
                    elif el.kind in ("listing", "space"):
                        pass
                    else:   # Text, a table, an image: the (i) of the light markup, of the card
                        info_button({"text": MARKUP_HELP, "table": TABLE_HELP, "image": IMAGE_HELP}[el.kind],
                                    f"{name}-{i}-info", {"text": "Text formatting", "table": "About the table card",
                                                        "image": "About the image card"}[el.kind])
                head.append(ui.label(first_line(el.text))
                            .classes("text-sm text-grey-8 truncate omr-fill" + ("" if el.kind in ("text", "table", "image") else " font-mono")
                                     + (" omr-struck" if el.skipped else ""))
                            .bind_visibility_from(fold, "value",   # folded only; a table's caption always (its title)
                                                   backward=lambda opened: not opened or el.kind in ("table", "image")))
                with ui.row().classes("items-center gap-0 no-wrap shrink-0 ml-auto"):   # right end
                    plus_button(i, f"{name}-{i}")
                    move_button(i, el, f"{name}-{i}")
                    box_skip_button(el, f"{name}-{i}")
                    remove_button()
            area()

    def typst_examples(nm: str) -> None:
        """The (i) of a Typst box: a few useful pieces of Typst, the guide's More Typst, Typst's
        own documentation."""
        with ui.button(icon="info_outline").props("flat dense round size=sm color=grey-7") \
                .classes("shrink-0").mark(f"{nm}-examples") \
                .on("click", js_handler="(e) => e.stopPropagation()").tooltip("Typst examples (click)"):
            with ui.menu().props("anchor='bottom right' self='top right'"), \
                    ui.column().classes("gap-1 p-3 text-sm"):
                ui.label("Typst: some useful pieces").classes("font-medium")
                for code, what, _, _ in TYPST_EXAMPLES:
                    with ui.row().classes("items-baseline gap-2 no-wrap"):
                        ui.label(code).classes("font-mono text-xs whitespace-nowrap")
                        ui.label(what).classes("text-grey-7 text-xs")
                with ui.row().classes("items-center gap-3 mt-1"):
                    ui.button("More in the Syntax guide", icon="menu_book", on_click=guide_dialog) \
                        .props("flat dense no-caps size=sm")
                    ui.link("Typst documentation", "https://typst.app/docs/reference/", new_tab=True) \
                        .classes("text-xs")

    def space_card(el: E.Element, set_text, nm: str) -> None:
        """A space card: one number, the height of the vertical space in cm; written `#v(1cm)`."""
        def changed(value) -> None:
            if value is not None and value >= 0:
                set_text(E.space_text(round(float(value), 2)))
        with ui.row().classes("items-center gap-2 no-wrap"):   # a label beside the field, not floating in it
            ui.label("Height").classes("text-sm shrink-0")
            ui.number(value=E.space_form(el.text) or 1.0, min=0, max=25, step=0.5, suffix="cm",
                      format="%g", on_change=lambda e: changed(e.value)) \
                .props("dense outlined bg-color=white").classes("w-32").mark(f"{nm}-height")

    def listing_card(el: E.Element, set_text, nm: str) -> None:
        """A listing card: the code with line numbers in the PDF, and its language (the highlighting);
        written as `#listing[```lang ... ```]` by E.listing_text, the tag not shown."""
        li = E.listing_form(el.text) or E.Listing()

        def code_changed(value: str) -> None:
            li.code = (value or "").rstrip("\n")
            set_text(E.listing_text(li))

        def lang_changed(value: str) -> None:
            li.lang = re.sub(r"[^\w+#.-]", "", value or "")
            set_text(E.listing_text(li))
        languages = dict(LISTING_LANGUAGES)
        if li.lang not in languages:   # a tag written by hand (or none: the exam's default, Python)
            languages = {li.lang: li.lang or "(the exam's default)"} | languages
        with ui.row().classes("w-full items-center gap-2 no-wrap"):
            ui.label("Language").classes("text-sm shrink-0")
            ui.select(languages, value=li.lang, with_input=True, new_value_mode="add-unique",
                      on_change=lambda e: lang_changed(e.value)) \
                .props("dense outlined bg-color=white").classes("w-56").mark(f"{nm}-language")
        ui.codemirror(li.code, line_wrapping=True, on_change=lambda e: code_changed(e.value)) \
            .classes("w-full omr-raw omr-typst").mark(f"{nm}-code")

    def image_card(el: E.Element, set_text, nm: str) -> None:
        """An image card: its thumbnail, Browse (the file, copied to images/), its width, position
        and caption (the card's title too, with a Show switch); written as Typst by E.image_text."""
        im = E.image_form(el.text) or E.Image()
        folder = source.parent

        def changed() -> None:
            set_text(E.image_text(im))

        def thumb_url() -> str:
            file = folder / im.path
            return f"/generate/edit/image/{im.path}?v={file.stat().st_mtime if file.exists() else 0}"

        async def upload(e) -> None:
            name = e.file.name
            if Path(name).suffix.lower() not in IMAGE_TYPES:
                ui.notify(f"{name}: not an image Typst reads ({', '.join(IMAGE_TYPES)})", type="warning")
                return
            im.path = store_image(folder, name, await e.file.read())
            changed()
            thumb.set_source(thumb_url())
            path_label.set_text(im.path)
            dialog.close()

        with ui.dialog() as dialog, ui.card().classes("w-96"):
            ui.label("Choose the image").classes("font-bold")
            ui.label("Copied to the images folder of the exam.").classes("text-xs text-grey-7")
            ui.upload(on_upload=upload, auto_upload=True, max_files=1) \
                .props(f'accept="{",".join(IMAGE_TYPES)}" flat bordered').classes("w-full").mark(f"{nm}-upload")
            with ui.row().classes("w-full"):
                ui.space()
                ui.button("Cancel", on_click=dialog.close).props("flat")
        with ui.row().classes("w-full items-start gap-4 no-wrap"):
            thumb = ui.image(thumb_url()).classes("w-40 h-40 border bg-white shrink-0") \
                .props("fit=contain").mark(f"{nm}-thumb")
            with ui.column().classes("grow min-w-0 gap-2"):
                with ui.row().classes("items-center gap-2 no-wrap min-w-0"):
                    ui.button("Browse", icon="folder_open", on_click=dialog.open) \
                        .props("outline dense no-caps size=sm").mark(f"{nm}-browse")
                    path_label = ui.label(im.path).classes("text-xs font-mono text-grey-7 truncate")
                with ui.row().classes("w-full items-center gap-3 no-wrap"):
                    ui.label("Width").classes("text-sm shrink-0")

                    def width(e) -> None:
                        im.width = int(e.value)
                        changed()
                    slider = ui.slider(min=10, max=100, step=10, value=round(im.width, -1) or 10,
                                       on_change=width).classes("grow").mark(f"{nm}-width")
                    ui.label().bind_text_from(slider, "value", lambda v: f"{int(v)}% of page") \
                        .classes("text-sm shrink-0 w-24")

                def position(e) -> None:
                    im.position = e.value
                    changed()
                with ui.row().classes("items-center gap-3 no-wrap"):
                    ui.label("Align").classes("text-sm shrink-0")
                    ui.toggle({"left": "Left", "center": "Centre", "right": "Right"}, value=im.position,
                              on_change=position).props("dense no-caps size=sm").mark(f"{nm}-position")
                with ui.row().classes("w-full items-center gap-2 no-wrap"):
                    def caption(e) -> None:
                        im.caption = e.value or ""
                        changed()

                    def show(e) -> None:
                        im.show_caption = e.value
                        changed()
                    ui.input(value=im.caption, placeholder="Caption (optional): Figure 1: …", on_change=caption) \
                        .props("outlined dense").classes("grow").mark(f"{nm}-caption")
                    ui.switch("Show caption", value=im.show_caption, on_change=show).mark(f"{nm}-show-caption")

    def table_grid(el: E.Element, set_text, nm: str) -> None:
        """A table card: a tool bar, a grid of cells (light markup) like a spreadsheet's (rows
        and columns added or removed at the end; cells copied from a spreadsheet paste as a block
        from the cell of a Ctrl+V; Copy gives the grid to a spreadsheet; Erase empties it), the
        caption (the card's title too), then the Table style section (folded); written as Typst
        by E.table_text."""
        t = E.table_form(el.text) or E.Table([["", ""], ["", ""]])
        form = {"rows": t.rows}   # the cells (replaced by a paste or Erase)

        def changed() -> None:
            t.rows = form["rows"]
            set_text(E.table_text(t))

        def resize(drows: int, dcols: int) -> None:
            r = form["rows"]
            if drows > 0:
                r.append([""] * len(r[0]))
            elif drows < 0 and len(r) > 1:
                r.pop()
            if dcols > 0 and len(r[0]) < E.MAX_TABLE_COLUMNS:
                for row in r:
                    row.append("")
            elif dcols < 0 and len(r[0]) > 1:
                for row in r:
                    row.pop()
            changed()
            grid.refresh()

        def set_rows(rows: list[list[str]]) -> None:
            form["rows"] = rows
            changed()
            grid.refresh()

        def pasted(e) -> None:
            """Ctrl+V of several cells (tabs or line breaks) in a cell: the block from that cell."""
            r, c = divmod(int(e.args["i"]), len(form["rows"][0]))
            set_rows(E.paste_block(form["rows"], r, c, e.args["text"]))

        async def confirmed(question: str, action: str) -> bool:
            """True at once for an empty grid; else the user's answer."""
            if not any(x.strip() for row in form["rows"] for x in row):
                return True
            with ui.dialog() as dialog, ui.card():
                ui.label(question)
                with ui.row().classes("w-full justify-end"):
                    ui.button("Cancel", on_click=lambda: dialog.submit(False)).props("flat no-caps")
                    ui.button(action, on_click=lambda: dialog.submit(True)) \
                        .props("no-caps color=negative").mark(f"{nm}-confirm")
            answer = bool(await dialog)
            dialog.delete()
            return answer

        def copy_all() -> None:
            ui.clipboard.write(E.table_tsv(form["rows"]))
            ui.notify("Table copied: paste it into a spreadsheet, or into another table card")

        async def erase() -> None:
            if await confirmed("Empty every cell of the table? (its rows and columns stay)", "Erase"):
                set_rows([[""] * len(row) for row in form["rows"]])

        @ui.refreshable
        def grid() -> None:
            cols = len(form["rows"][0])
            with ui.element("div").classes("w-full overflow-x-auto"), \
                    ui.grid(columns=f"repeat({cols}, minmax(0, 1fr))").classes("w-full gap-0 omr-sheet") \
                    .props(f"data-cols={cols}") \
                    .on("paste", pasted, js_handler=SHEET_PASTE_JS).on("keydown", js_handler=SHEET_KEYS_JS):
                for r, row in enumerate(form["rows"]):
                    for c, value in enumerate(row):
                        def typed(e, r=r, c=c) -> None:
                            form["rows"][r][c] = e.value or ""
                            changed()
                        cell = ui.input(value=value, on_change=typed).props("dense borderless") \
                            .classes("omr-cell").mark(f"{nm}-cell{r}-{c}")
                        if (r == 0 and t.header) or (c == 0 and t.first_column):   # as printed: bold on a tint
                            cell.classes("font-bold omr-cell-head")

        def set_style(key: str, value) -> None:
            setattr(t, key, value)
            changed()
            if key in ("header", "first_column"):
                grid.refresh()

        def tool(icon: str, key: str, tip: str, action, minus: bool = False) -> None:
            """An icon button (Material Symbols, bundled); minus: a small red minus on it (removal)."""
            with ui.button(icon=icon, on_click=action).props("flat dense round size=sm color=grey-8") \
                    .mark(f"{nm}-{key}").tooltip(tip):
                if minus:
                    ui.badge("−", color="red-7").props("floating rounded").classes("px-1 py-0 text-[9px]")

        with ui.column().classes("w-full min-w-0 gap-1"):
            with ui.row().classes("items-center gap-0"):   # the tool bar, above the grid
                tool("sym_o_add_row_below", "add-row", "Add a row at the end", lambda: resize(1, 0))
                tool("sym_o_table_rows", "remove-row", "Remove the last row", lambda: resize(-1, 0), minus=True)
                tool("sym_o_add_column_right", "add-column", "Add a column at the end (at most 20)",
                     lambda: resize(0, 1))
                tool("sym_o_view_column", "remove-column", "Remove the last column", lambda: resize(0, -1),
                     minus=True)
                ui.separator().props("vertical").classes("mx-1")
                tool("sym_o_content_copy", "copy", "Copy the whole table, to paste into a spreadsheet "
                     "(Excel, Sheets, LibreOffice)", copy_all)
                with ui.button(icon="sym_o_content_paste").props("flat dense round size=sm color=grey-8") \
                        .mark(f"{nm}-paste").tooltip("Paste cells from a spreadsheet: Ctrl+V in a cell (click)"), \
                        ui.menu(), ui.column().classes("gap-1 p-3 text-sm max-w-xs"):
                    # a hint, not a clipboard read (the browser would ask first, a menu of its own)
                    ui.label("Paste cells from a spreadsheet").classes("font-medium")
                    with ui.row().classes("items-center gap-1 no-wrap"):
                        ui.label("Click a cell, then press")
                        ui.label("Ctrl+V").classes("font-mono text-xs bg-grey-2 px-1 rounded")
                        ui.label("(Mac:")
                        ui.label("⌘V").classes("font-mono text-xs bg-grey-2 px-1 rounded")
                        ui.label(")")
                    ui.label("The cells fill the grid from that cell, adding rows and columns if needed.") \
                        .classes("text-grey-8")
                tool("sym_o_ink_eraser", "erase", "Erase: empty every cell (the rows and columns stay)", erase)
            grid()
            with ui.row().classes("w-full items-center gap-2 no-wrap mt-1"):
                ui.label("Caption").classes("text-sm text-grey-8 shrink-0")
                ui.input(value=t.caption, placeholder="Optional: printed under the table as \"Table 1: your caption\"",
                         on_change=lambda e: set_style("caption", e.value or "")) \
                    .props("dense outlined").classes("grow min-w-0").mark(f"{nm}-caption") \
                    .tooltip("Printed under the table, numbered by Typst (empty: \"Table 1\" alone); "
                             "the card's title too")
                ui.switch("Show", value=t.show_caption, on_change=lambda e: set_style("show_caption", e.value)) \
                    .props("dense").classes("text-sm shrink-0").mark(f"{nm}-show_caption") \
                    .tooltip("Off: the caption only names the card; the table isn't numbered")
            with ui.expansion("Table style").props("dense header-class='px-1 text-sm'") \
                    .classes("w-full omr-subrows").mark(f"{nm}-style"):
                with ui.row().classes("items-start gap-x-8 gap-y-3 px-1 pb-1"):   # the groups wrap when narrow
                    for title, keys in TABLE_GROUPS:
                        with ui.column().classes("gap-1"):
                            ui.label(title).classes("text-xs uppercase tracking-wide text-grey-6")
                            with ui.grid(columns="auto auto").classes("items-center gap-x-2 gap-y-1"):
                                for key in keys:
                                    if key in TABLE_SWITCHES:
                                        label, tip = TABLE_SWITCHES[key]
                                        ui.switch(label, value=getattr(t, key),
                                                  on_change=lambda e, key=key: set_style(key, e.value)) \
                                            .props("dense").classes("text-sm col-span-2").mark(f"{nm}-{key}") \
                                            .tooltip(tip)
                                    else:
                                        ui.label(TABLE_TOGGLES[key]).classes("text-sm text-grey-8")
                                        ui.toggle(dict(zip(E.TABLE_CHOICES[key], TABLE_CHOICE_LABELS[key])),
                                                  value=getattr(t, key),
                                                  on_change=lambda e, key=key: set_style(key, e.value)) \
                                            .props("dense no-caps unelevated size=sm toggle-color=primary") \
                                            .mark(f"{nm}-{key}")

    def box_skip_button(el: E.Element, nm: str) -> None:
        """The eye of a box (Text, table, Typst): skipped, written commented out after SKIPPED_BOX."""
        def toggle() -> None:
            el.skipped = not el.skipped
            write()
            block_list.refresh()
        ui.button(icon="visibility_off" if el.skipped else "visibility", on_click=toggle) \
            .props("flat dense round").classes("ml-auto shrink-0").mark(f"{nm}-skip") \
            .on("click", js_handler="(e) => e.stopPropagation()") \
            .tooltip("Put the box back in the exam" if el.skipped else
                     "Skip: leave it out of the PDFs (kept in the source, commented out)")

    def sub_box(i: int, sub: E.Sub, handle: ui.icon, remove_button) -> None:
        """A sub-question: its letter, type and points on one line, its fields under them.
        Folded (the start of its text) or opened (remembered); with other items folded at
        first, the handle always (top-aligned); alone, opened at first, no handle (nothing to reorder)."""
        nm = f"{name}-{i}"
        badge = sub.label() + ("" if sub.readable else " (Typst)")
        struck = " omr-struck" if sub.skipped else ""
        alone = len(items) == 1

        def folded(opened: bool) -> None:
            if opened:
                state["open_subs"].add(id(sub))
                state["folded_alone"].discard(id(sub))
                fit_text()
            else:
                state["open_subs"].discard(id(sub))
                if alone:
                    state["folded_alone"].add(id(sub))

        opened = id(sub) in state["open_subs"] or (alone and id(sub) not in state["folded_alone"])
        with ui.expansion(value=opened, on_value_change=lambda e: folded(e.value)) \
                .classes("grow min-w-0").props("dense header-class='px-0'").mark(f"{nm}-fold") as fold:
            with fold.add_slot("header"):
                with ui.row().classes("w-full items-center gap-2 no-wrap omr-minfit"):
                    ui.label(letters.get(id(sub), "—" if sub.skipped else "")) \
                        .classes("font-bold shrink-0 " + ("text-grey-6" if sub.skipped else "text-primary"))
                    tag = type_badge(badge).classes("shrink-0" + struck).mark(f"{nm}-type")
                    # a bonus sub-question: the star of its Bonus checkbox, folded only, right of the type badge
                    # (checked when the card folds: Bonus can only be changed while it is opened)
                    ui.icon("star", size="xs", color="amber-8").classes("shrink-0").mark(f"{nm}-bonus-badge") \
                        .bind_visibility_from(fold, "value", backward=lambda opened: not opened and sub.arg("bonus") == "true") \
                        .tooltip("Bonus")
                    # answered on a separate sheet: its icon, folded only (checked when the card folds)
                    ui.icon("description", size="xs", color="primary").classes("shrink-0").mark(f"{nm}-separate-badge") \
                        .bind_visibility_from(fold, "value", backward=lambda opened: not opened and sub.arg("separate-sheet") == "true") \
                        .tooltip("Answered on a separate sheet")
                    info_button(SUB_HELP, f"{nm}-info", "About sub-questions") \
                        .bind_visibility_from(fold, "value")   # opened only
                    with ui.row().classes("items-center gap-x-2 no-wrap omr-args") \
                            .on("click", js_handler="(e) => e.stopPropagation()") \
                            .on("keyup", js_handler="(e) => e.stopPropagation()") as opened_args:
                        sub_args(sub, nm, write, block_list)
                    opened_args.bind_visibility_from(fold, "value")
                    ui.label(summary([sub])).classes("text-sm text-grey-7 truncate omr-fill" + struck) \
                        .bind_visibility_from(fold, "value", backward=lambda opened: not opened)
                    with ui.row().classes("items-center gap-0 no-wrap shrink-0 ml-auto"):   # right, folded or opened
                        plus_button(i, nm)
                        move_button(i, sub, nm)
                        skip_button(sub, nm, write, block_list)
                        remove_button()
            sub_form(sub, nm, write, block_list, source, lambda: relabel_badge(tag, sub.label()))
            sub_flags(sub, nm, write, block_list)
        if alone:
            handle.set_visibility(False)

    def move_button(i: int, sub: E.Sub | E.Element, nm: str) -> None:
        """Move to…: a menu of the exam's other questions; the sub-question goes to the end of the
        chosen one (its free content stays here). A question left empty, or pages: no longer
        alone, is refused by Save, as after a removal."""
        def targets() -> list[tuple[int, str]]:
            """The other questions, numbered as now (read when the menu opens: a question skipped since
            the card was drawn renumbers them)."""
            others, number = [], 0
            for j, b in enumerate(state["blocks"]):
                if b.kind != "question":
                    continue
                skipped = E.skipped(b)
                number += 0 if skipped else 1
                if j != k:
                    title = E.fields(b)["title"] or ""
                    others.append((j, ("(skipped)" if skipped else f"Q{number}") + (f" {title}" if title else "")))
            return others
        if not any(b.kind == "question" for j, b in enumerate(state["blocks"]) if j != k):
            return
        others: list[tuple[int, str]] = []

        def move(j: int) -> None:
            items.remove(sub)
            write()
            target = state["blocks"][j]
            group = card_group(state["keys"][j], E.fields(target))
            group.append(sub)
            edit(j, E.set_fields(target, body=E.write_group(group)))
            ui.notify(f"Moved to {dict(others)[j]}")
            state["all_cards"].refresh()   # both questions (`block_list` here is this one's content_view)
        def fill() -> None:
            others[:] = targets()
            ui.label("Move to the end of:").classes("text-xs text-grey-7 px-4 pt-2")
            for j, label in others:
                ui.menu_item(label, on_click=lambda j=j: move(j)).mark(f"{nm}-move-to-{j}")
        lazy_menu(ui.button(icon="drive_file_move").props("flat dense round size=sm color=grey-7")
                  .classes("shrink-0").mark(f"{nm}-move")
                  .on("click", js_handler="(e) => e.stopPropagation()").tooltip("Move to another question"), fill,
                  fresh=True)

    def item_box(i: int, item, handle: ui.icon, remove_button) -> None:
        if isinstance(item, E.Sub):
            sub_box(i, item, handle, remove_button)   # the bin in its header, right of the eye
        else:
            free_box(i, item, handle, remove_button)

    with ui.column().classes("w-full gap-1"):
        form_rows(holder, "items", item_box, items_changed, name, "item", align="start", with_handle=True,
                  style=lambda it: ("border-left: 2px solid #bdbdbd; border-radius: 0 6px 6px 0; "
                        f"padding: 4px 4px 4px 8px; --omr-bg: {ELEMENT_BACKGROUND['skipped']}; background: var(--omr-bg)" if it.skipped else
                        "border-left: 2px solid #ffcc80; border-radius: 0 6px 6px 0; "
                        f"padding: 4px 4px 4px 8px; --omr-bg: {ELEMENT_BACKGROUND['part']}; background: var(--omr-bg)")
                  if isinstance(it, E.Sub) else
                  f"padding: 4px; --omr-bg: {ELEMENT_BACKGROUND['skipped' if it.skipped else it.kind]}; background: var(--omr-bg)")
    kept = "" if free else "; kept with the sub-question after it"
    with ui.row().classes("items-center gap-2"):
        if not free:
            def sub_kinds() -> None:
                for kind, label in E.SUB_TYPES.items():
                    ui.menu_item(label, on_click=lambda kind=kind: add(E.new_sub(
                        kind, A.CTX.settings[f"points_{kind}_budget"], A.CTX.settings[f"points_{kind}_weight"]))) \
                        .mark(f"{name}-add-sub-{kind}")
            lazy_menu(ui.button("Add sub-question", icon="add").props("outline dense no-caps size=sm")
                      .mark(f"{name}-add-sub"), sub_kinds)
        ui.button("Add text", icon="notes", on_click=lambda: add(E.Element("text", ""))) \
            .props("flat dense no-caps size=sm").mark(f"{name}-add-text") \
            .tooltip("Free content: text with light markup (`code`, *bold*, _italic_, $math$)" + kept)
        def add_image() -> None:
            E.placeholder_image(source.parent)
            add(E.Element("image", E.image_text(E.Image())))
        ui.button("Add image", icon="image", on_click=add_image) \
            .props("flat dense no-caps size=sm").mark(f"{name}-add-image") \
            .tooltip("An image: a placeholder until you Browse for the file (copied to the exam's images "
                     "folder), its width, position and caption" + kept)
        ui.button("Add table", icon="table_chart",
                  on_click=lambda: add(E.Element("table", E.table_text(new_table())))) \
            .props("flat dense no-caps size=sm").mark(f"{name}-add-table") \
            .tooltip("A table: a grid of cells (light markup), a caption and its style (the exam's last table's)"
                     + kept)
        ui.button("Add space", icon="height", on_click=lambda: add(E.Element("space", E.space_text(1.0)))) \
            .props("flat dense no-caps size=sm").mark(f"{name}-add-space") \
            .tooltip("Vertical space: a card with its height in cm" + kept)
        ui.button("Add code", icon="format_list_numbered",
                  on_click=lambda: add(E.Element("listing", E.listing_text(E.Listing())))) \
            .props("flat dense no-caps size=sm").mark(f"{name}-add-listing") \
            .tooltip("A code listing with line numbers: the code and its language" + kept)
        ui.button("Add Typst", icon="code", on_click=lambda: add(E.Element("typst", ""))) \
            .props("flat dense no-caps size=sm").mark(f"{name}-add-typst") \
            .tooltip("Free content as Typst, written as typed: a table, a #listing, #v(1cm), #pagebreak()... "
                     "(no answer space: that comes from the sub-questions)")


# -- The page -------------------------------------------------------------------------------------
@ui.page("/generate/edit")
def edit_page() -> None:
    theme.apply("generate")
    current = A.CTX.settings.get("generate_dir", "")
    folder = Path(current) if current and Path(current).is_dir() else None
    source = exam_source(folder) if folder else None
    with theme.header("generate", "Exam Generation", "", tabs(source), "Exam editor"):
        settings_button()
    if source is None:
        theme.status("error", "No exam source: choose the working folder and initialize or import the exam in Generate first.")
        return
    # -- Page setup: scripts and styles -----------------------------------------------------------
    ui.add_body_html(FIT_SCRIPT)
    # leaving with unsaved edits (a tab, the home button, closing the window): the browser asks
    ui.add_body_html("<script>window.addEventListener('beforeunload', e => "
                     "{ if (window.omrDirty) { e.preventDefault(); e.returnValue = ''; } });</script>")

    ui.add_css(EDITOR_CSS)
    # -- State and loading the source -------------------------------------------------------------
    state: dict = {"blocks": [], "keys": [], "text": "", "mtime": 0.0, "dirty": False, "open": set(), "drag": None,
                   "folds": [], "groups": {}, "open_subs": set(), "folded_alone": set(), "header_open": False, "header_problem": None, "header_typst": False,
                   "error": None, "seen_error": None, "js_dirty": False, "pdf_mtime": None,
                   # Visual (the cards) or Source (the Typst text, its text in source_text); problem:
                   # why the cards can't be shown (Source only until it is fixed)
                   "mode": "visual", "source_text": "", "problem": None, "paint": True}

    def load() -> None:
        """Read the source; `problem` says why the editor can't take it apart (the blocks kept)."""
        text = source.read_text(encoding="utf-8")
        state.update(text=text, source_text=text, mtime=source.stat().st_mtime, dirty=False, problem=None,
                     paint=True)
        try:
            blocks = safe_parse(text)
        except E.EditorError as e:
            state["problem"] = str(e)
            return
        state.update(blocks=blocks, keys=[next(KEYS) for _ in blocks])

    load()
    if state["problem"]:   # shown as Source until fixed
        state["mode"] = "source"

    # -- Visual / Source modes --------------------------------------------------------------------
    def current_text() -> str:
        return state["source_text"] if state["mode"] == "source" else E.write(state["blocks"])

    def set_mode(value: str) -> None:
        """Visual <> Source: the edits go along; back to Visual only if the text can be taken apart."""
        if value == state["mode"]:
            return
        if value == "source":
            state["source_text"] = E.write(state["blocks"])
            code.value = state["source_text"]
        else:
            try:
                blocks = safe_parse(state["source_text"])
            except E.EditorError as e:
                state["problem"] = str(e)
                ui.notify(f"The cards can't show this text ({e}): fix it first", type="negative", multi_line=True)
                ui.timer(0.01, lambda: mode_toggle.set_value("source"), once=True)   # not inside its handler
                source_status.refresh()
                return
            if [b.text for b in blocks] != [b.text for b in state["blocks"]]:   # else the folds stay
                state.update(blocks=blocks, keys=[next(KEYS) for _ in blocks])
            state["problem"] = None
            block_list.refresh()
        state.update(mode=value, paint=True)
        show_mode()
        if value == "visual":   # drawn while hidden
            fit_text(visual_box)

    def show_mode() -> None:
        visual_box.set_visibility(state["mode"] == "visual")
        source_box.set_visibility(state["mode"] == "source")
        guide.set_visibility(state["mode"] == "source")
        source_status.refresh()

    def source_changed(value: str) -> None:
        if value == state["source_text"]:
            return
        state.update(source_text=value, paint=True)
        if not state["dirty"]:
            state["dirty"] = True
            sync_save()

    def paint() -> None:
        """The Source view's colours (and the line of the last build error), a moment after typing."""
        if not state["paint"] or state["mode"] != "source":
            return
        state["paint"] = False
        text = state["source_text"]
        marks = typst_colours(text)
        error = state["error"]
        line = error[2] if error else None
        if line and line <= text.count("\n") + 1:
            marks.append({"kind": "line", "line": line, "class": "typ-error-line"})
        code.decorations = marks
        code.line_tooltips = {line: error[1]} if line else {}

    # -- Status lines and edit callbacks ----------------------------------------------------------
    @ui.refreshable
    def source_status() -> None:
        if state["problem"]:
            theme.status("error", f"The cards can't show {source.name} ({state['problem']}): fix it here.")
        if state["error"]:
            theme.status("error", state["error"][1])

    def changed(blocks: list[E.Block]) -> None:
        """New blocks after an operation: the blocks kept keep their key (and their fold)."""
        if blocks == state["blocks"]:   # a move at the top or the bottom
            return
        old = dict(zip(map(id, state["blocks"]), state["keys"]))
        state.update(blocks=blocks, keys=[old.get(id(b)) or next(KEYS) for b in blocks], dirty=True)
        block_list.refresh()
        sync_save()

    def edit(k: int, block: E.Block) -> None:
        """A field edited: block k replaced (no redraw, the focus stays)."""
        if block is not state["blocks"][k]:
            state["blocks"][k] = block
            if not state["dirty"]:
                state["dirty"] = True
                sync_save()

    def sync_save() -> None:
        """The badge on the Save button (a dot on its corner: the button's size doesn't change) shows
        while there are unsaved changes. Save stays enabled: it also builds."""
        save_badge.set_visibility(state["dirty"])

    @ui.refreshable
    def error_status() -> None:
        error = state["error"]
        if error and error[0] is None:   # not on a block (the grading check): here
            theme.status("error", error[1])

    # -- The list of blocks (the cards), drag and drop --------------------------------------------
    @ui.refreshable
    def block_list() -> None:
        """The cards; if drawing them fails (a block the cards can't take), what was drawn is removed
        and the syntax problem dialog opens."""
        try:
            draw_blocks()
        except Exception as e:
            LOG.warning("the exam editor couldn't draw the cards", exc_info=True)
            ui.context.slot.parent.clear()
            reason = f"the cards couldn't be drawn ({type(e).__name__}: {e})"
            state["problem"] = reason
            theme.status("error", f"Syntax problem: {reason}")
            ui.timer(0.1, lambda: problem_dialog(reason, from_cards=True), once=True)

    def question_numbers() -> dict[int, int]:
        """Block index → Q number, as in the PDFs: skipped questions aren't numbered."""
        numbers: dict[int, int] = {}
        for k, b in enumerate(state["blocks"]):
            if b.kind == "question" and not E.skipped(b):
                numbers[k] = len(numbers) + 1
        return numbers

    def draw_blocks() -> None:
        ui.timer(0.05, fit_text, once=True)   # once drawn
        blocks = state["blocks"]
        # per card, by its key: its fold, its name (markers), its Q label, its elements, its refreshable
        state.update(folds={}, names={}, number_labels={}, card_roots={}, card_views={},
                     numbers=question_numbers(),
                     all_cards=block_list)   # for a card's control that changes two questions (Move to)
        for k, b in enumerate(blocks):
            if b.kind != "glue":
                card_view(k)
        with ui.row().classes("items-center gap-2 omr-toolbar"):   # the Add buttons at the bottom
            add_menu(len(blocks), "Add question")
            ui.button("Add section", icon="title", on_click=lambda: add(len(state["blocks"]),
                                                                         E.section("New section"))).props("outline")
            ui.button("Add free content", icon="notes", on_click=lambda: add(len(state["blocks"]), E.Block("free", ""), opened=True)) \
                .props("outline").mark("add-free") \
                .tooltip("Text, a table, an image or Typst between the questions (a section's description...): "
                         "no answer space")
            ui.button("Add page break", icon="insert_page_break",
                      on_click=lambda: add(len(state["blocks"]), E.pagebreak())).props("outline").mark("add-pagebreak")

    def card_view(k: int) -> None:
        """Block k's card (and an opened question's content under it) as its own refreshable: a
        question's eye redraws that card only (renumber), not the whole exam (2026-11-14)."""
        @ui.refreshable
        def view() -> None:
            draw_card(k)
        view()
        state["card_views"][state["keys"][k]] = view

    def draw_card(k: int) -> None:
        b, key = state["blocks"][k], state["keys"][k]
        skip = E.skipped(b)
        number = state["numbers"].get(k)
        border = BORDERS["broken"] if b.reason else \
            BORDERS["skipped" if skip else b.kind] if b.kind in BORDERS else "#bdbdbd"
        below = None   # an opened question's content: under its card, indented
        with ui.card().classes("w-full gap-1 px-3 py-1.5" + (" omr-skipped" if skip else "")
                               + ((" omr-broken" if b.reason else " omr-rawcard") if b.kind == "raw" else "")
                               + (" omr-section" if b.kind == "section" else "")) \
                .style(f"border-left: 4px solid {border}; min-width: min-content") as card, \
                ui.row().classes("w-full items-start gap-1 no-wrap"):
            state["card_roots"][key] = [card]
            if b.kind != "header":   # marked q<n>-drag, q<n>-card (questions), skip<k>- (skipped), else block<k>- (tests)
                name = (f"skip{k}" if skip else f"q{number}") if b.kind == "question" else f"block{k}"
                state["names"][key] = name
                drag_handle(k, name)
                drop_target(card.mark(f"{name}-card"), k)
            with ui.column().classes("grow gap-1 min-w-0"):
                if b.kind == "header":
                    header_block(k, b, folder, source, state, edit, save_source)
                elif b.kind == "section":
                    section_block(k, b)
                elif b.kind == "pagebreak":
                    pagebreak_block(k, b)
                elif b.kind == "question":
                    below = question_block(k, b, None if skip else number, name)
                elif b.kind == "free":
                    free_block(k, b, name)
                else:
                    raw_block(k, b)
                error = state["error"]
                if error and error[0] == key:
                    theme.status("error", error[1])
        if below:
            with ui.column().classes("w-full gap-1 pl-10 pr-1 pb-3 omr-minfit") as content:
                content_view(below)
            content.bind_visibility_from(state["folds"][key], "value")
            state["card_roots"][key].append(content)

    async def renumber(k: int) -> None:
        """Question k skipped or put back: its card redrawn; the questions after it keep their cards,
        their Q label and their markers (q<n>-..., tests) changed in place. The refresh is awaited: not
        awaited, NiceGUI runs it later (a background task), after the renaming below."""
        old, state["numbers"] = state["numbers"], question_numbers()
        await state["card_views"][state["keys"][k]].refresh()
        for j, n in state["numbers"].items():
            if j == k or old.get(j) == n:
                continue
            key = state["keys"][j]
            state["number_labels"][key].set_text(f"Q{n}")
            was, now = f"q{old[j]}", f"q{n}"
            for root in state["card_roots"][key]:
                for e in root.descendants(include_self=True):
                    e._markers = [now + m[len(was):] if m == was or m.startswith(was + "-") else m
                                  for m in e._markers]
            state["names"][key] = now   # what its content is drawn with next (content_view)

    def drag_handle(k: int, name: str) -> ui.icon:
        def start() -> None:   # every question folded
            state["drag"] = k
            for fold in state["folds"].values():
                fold.set_value(False)
        # level with the title row (pt-2 centers it on the header), the same open or folded
        return ui.icon("drag_indicator", color="grey-6").classes("cursor-grab self-start pt-2").props('draggable="true"') \
            .tooltip("Drag to move").mark(f"{name}-drag") \
            .on("dragstart", start, js_handler=f"""(e) => {{ e.dataTransfer.setData('text/plain', '');
                e.dataTransfer.effectAllowed = 'move'; window.omrDragFrom = {k};
                document.body.classList.add('omr-dragging'); emit(); }}""") \
            .on("dragend", js_handler="""() => { document.body.classList.remove('omr-dragging');
                document.querySelectorAll('.omr-drop-before, .omr-drop-after')
                    .forEach(c => c.classList.remove('omr-drop-before', 'omr-drop-after')); }""")

    def drop_target(card: ui.card, k: int) -> None:
        """A card a dragged one can land on: before it when moving up, after it when moving down."""
        def drop() -> None:
            i, state["drag"] = state["drag"], None
            if i is not None:
                changed(E.move_to(state["blocks"], i, k))
        card.on("dragover", js_handler=f"""(e) => {{ if (window.omrOptionDrag) return;
                e.preventDefault(); if (window.omrDragFrom === {k}) return;
                e.currentTarget.classList.add({k} < window.omrDragFrom ? 'omr-drop-before' : 'omr-drop-after'); }}""") \
            .on("dragleave", js_handler="""(e) => { if (!e.currentTarget.contains(e.relatedTarget))
                e.currentTarget.classList.remove('omr-drop-before', 'omr-drop-after'); }""") \
            .on("drop", drop, js_handler="""(e) => { if (window.omrOptionDrag) return; e.preventDefault();
                e.currentTarget.classList.remove('omr-drop-before', 'omr-drop-after');
                document.body.classList.remove('omr-dragging'); emit(); }""")

    # -- Cards of sections, page breaks and free content ------------------------------------------
    def tools(k: int, kind: str, name: str, part: str = "all") -> None:
        """Move up and down, duplicate (questions), add after (questions), remove; `name` marks
        them (tests). A question's in two parts: `opened` (move, duplicate), `always` (add, remove)."""
        if part != "always":
            ui.button(icon="arrow_upward", on_click=lambda: changed(E.move(state["blocks"], k, -1))) \
                .props("flat dense round").tooltip("Move up").mark(f"{name}-up")
            ui.button(icon="arrow_downward", on_click=lambda: changed(E.move(state["blocks"], k, 1))) \
                .props("flat dense round").tooltip("Move down").mark(f"{name}-down")
            if kind == "question":
                ui.button(icon="content_copy", on_click=lambda: add(k + 1, state["blocks"][k])) \
                    .props("flat dense round").tooltip("Duplicate").mark(f"{name}-duplicate")
                # merged with the question above or below: one question, the upper one's title
                for step, icon, where in ((-1, "vertical_align_top", "above"), (1, "vertical_align_bottom", "below")):
                    button = ui.button(icon=icon, on_click=lambda step=step: changed(E.merge(state["blocks"], k, step))) \
                        .props("flat dense round").mark(f"{name}-merge-{'up' if step < 0 else 'down'}") \
                        .tooltip(f"Merge with the question {where}: one question, the upper one's title, "
                                 "its sub-questions then the lower one's")
                    if E.merge_target(state["blocks"], k, step) is None:
                        button.disable()
        if part == "opened":
            return
        if kind == "question":
            add_menu(k + 1, "", "Add after this question")
        ui.button(icon="delete", on_click=lambda: remove(k)).props("flat dense round color=negative") \
            .tooltip("Remove").mark(f"{name}-remove")

    def section_block(k: int, b: E.Block) -> None:
        with ui.row().classes("w-full items-center gap-2 no-wrap omr-minfit"):
            ui.icon("title", color="blue-7").classes("shrink-0")
            ui.input(value=E.section_title(b),
                     on_change=lambda e: edit(k, E.set_section(state["blocks"][k], e.value or ""))) \
                .props("dense borderless").classes("omr-fill text-lg font-bold")
            tools(k, "section", f"block{k}")

    def pagebreak_block(k: int, b: E.Block) -> None:
        with ui.row().classes("w-full items-center gap-2 no-wrap omr-minfit"):
            ui.icon("insert_page_break", color="grey-7").classes("shrink-0")
            ui.label("Page break").classes("font-medium text-grey-8 whitespace-nowrap shrink-0")
            ui.checkbox("Also in the solutions PDF", value=E.solutions_too(b),
                        on_change=lambda e: edit(k, E.pagebreak(e.value))) \
                .classes("shrink-0 whitespace-nowrap") \
                .tooltip("Off: only the proof-reading exam PDF (and the exam copies) break here")
            ui.space().classes("omr-fill")
            tools(k, "pagebreak", f"block{k}")

    def free_block(k: int, b: E.Block, name: str) -> None:
        """Free content at the root (a section's text, a table, an image...), folded like a question:
        folded, the start of its text; opened, its boxes as in a question, Add text, image, table,
        Typst; no sub-question."""
        key = state["keys"][k]
        g = state["groups"].get(key)
        if g is None or E.write_free(g, b.text) != b.text:
            g = state["groups"][key] = E.free_items(b)

        def folded(opened: bool) -> None:
            if opened:
                state["open"].add(key)
                fit_text()
            else:
                state["open"].discard(key)

        with ui.expansion(value=key in state["open"], on_value_change=lambda e: folded(e.value)) \
                .classes("w-full").props("dense header-class='px-0'").mark(f"{name}-fold") as fold:
            state["folds"][key] = fold
            with fold.add_slot("header"):
                with ui.row().classes("w-full items-center gap-3 no-wrap omr-minfit"):
                    ui.icon("notes", color="teal-8").classes("shrink-0")
                    ui.label("Free content").classes("text-sm font-medium text-teal-9 shrink-0 whitespace-nowrap")
                    preview = ui.label(summary(g) or "(empty)").classes("text-sm text-grey-7 truncate omr-fill")
                    preview.bind_visibility_from(fold, "value", backward=lambda opened: not opened)
                    ui.label("between the questions: no answer space").classes("omr-fill truncate text-xs text-grey-7") \
                        .bind_visibility_from(fold, "value")
                    with ui.row().classes("items-center gap-0 no-wrap shrink-0 omr-qtools") \
                            .on("click", js_handler="(e) => e.stopPropagation()"):
                        tools(k, "free", name)
            content_view(lambda redraw: group_view(k, g, name, preview, source, state, redraw, card_group, edit,
                                                   free=True))

    def card_group(key: int, f: dict) -> list:
        """A question's items (free content, sub-questions): kept between redraws while they
        write its body (an empty Text just added stays), else read again."""
        g = state["groups"].get(key)
        if g is None or E.write_group(g) != f["body"]:
            g = state["groups"][key] = E.group(f)
        return g

    # -- The question card ------------------------------------------------------------------------
    def question_block(k: int, b: E.Block, number: int | None, name: str):
        """Folded: number (none when skipped), kind, title, the start of the body. Open: the
        toolbar (skip, move, duplicate, add, remove) and the title in the card; returned,
        what block_list draws under it, indented: its items, free content and sub-questions
        (`group_view`); `name` marks them (tests)."""
        f = E.fields(b)
        key = state["keys"][k]
        g = card_group(key, f)

        def field(name: str, value) -> None:
            edit(k, E.set_fields(state["blocks"][k], **{name: value}))

        async def set_skip(skip: bool) -> None:   # this card redrawn (gray), the numbers after it changed in place
            field("skip", "true" if skip else None)
            await renumber(k)

        def title_changed(value: str) -> None:
            field("title", value)
            title.set_text(value)

        def folded(opened: bool) -> None:
            if opened:
                state["open"].add(key)
                fit_text()
            else:
                state["open"].discard(key)

        with ui.expansion(value=key in state["open"], on_value_change=lambda e: folded(e.value)) \
                .classes("w-full").props("dense header-class='px-0'").mark(f"{name}-fold") as fold:
            state["folds"][key] = fold
            with fold.add_slot("header"):
                # shrinks with a narrow panel (the fold's arrow stays in the card): the start of the
                # body first, then the title, cut with an ellipsis
                # A grid: the controls' columns are `auto`, the title's `minmax(0, 1fr)`, so the card's
                # minimum width is what the controls need (the panel then scrolls sideways; the controls
                # never overflow nor wrap); the title and the body's start shrink to nothing.
                columns = "2rem auto" + (" auto" if number is None else "") + " minmax(0, 1fr) auto"
                with ui.row().classes("w-full items-center gap-3 no-wrap").style(
                        f"display: grid; grid-template-columns: {columns}; min-width: min-content"):
                    state["number_labels"][key] = ui.label("—" if number is None else f"Q{number}") \
                        .classes("font-bold whitespace-nowrap " + ("text-grey-6" if number is None else "text-primary"))
                    kind_tag = type_badge(E.kind(b)).classes("whitespace-nowrap")
                    if number is None:
                        ui.badge("SKIPPED").props("color=grey-6").classes("whitespace-nowrap").mark(f"{name}-skipped")
                    struck = " omr-struck" if number is None else ""
                    with ui.row().classes("items-center gap-3 no-wrap min-w-0 overflow-hidden"):
                        title = ui.label(f["title"] or "").classes("font-medium whitespace-nowrap shrink-0" + struck)   # whole: the text is cut
                        title.bind_visibility_from(fold, "value", backward=lambda opened: not opened)
                        # opened, the title is edited in place (clicks and Enter don't fold the card)
                        ui.input(value=f["title"] or "", placeholder="Title",
                                 on_change=lambda e: title_changed(e.value or "")) \
                            .props("dense outlined bg-color=white").classes("grow min-w-0 font-medium omr-form") \
                            .mark(f"{name}-title") \
                            .on("click", js_handler="(e) => e.stopPropagation()") \
                            .on("keyup", js_handler="(e) => e.stopPropagation()") \
                            .bind_visibility_from(fold, "value")
                        # the start of the body, folded only, cut at the card's width
                        preview = ui.label(summary(g)).classes("text-sm text-grey-7 truncate min-w-0 grow" + struck)
                        preview.bind_visibility_from(fold, "value", backward=lambda opened: not opened)
                    # the question's buttons on the title's line, close together: skip, add after and
                    # remove always (in the same place, folded or opened), the others opened only
                    with ui.row().classes("items-center gap-0 no-wrap shrink-0 omr-qtools") \
                            .on("click", js_handler="(e) => e.stopPropagation()"):
                        with ui.row().classes("items-center gap-0 no-wrap") as opened_tools:
                            tools(k, "question", name, "opened")
                        opened_tools.bind_visibility_from(fold, "value")
                        ui.button(icon="visibility_off" if number is None else "visibility",
                                  on_click=lambda: set_skip(number is not None)) \
                            .props("flat dense round").mark(f"{name}-skip") \
                            .tooltip("Put the question back in the exam" if number is None else
                                     "Skip: leave the question out of the PDFs (kept in the source, skip: true)")
                        tools(k, "question", name, "always")

        def content(redraw) -> None:
            """Drawn under the card (block_list), redrawn alone by its cards' controls (content_view): the
            kind on the card ("Group of 3") follows its sub-questions added, removed or skipped."""
            relabel_badge(kind_tag, E.kind(state["blocks"][k]))
            group_view(k, g, state["names"][key], preview, source, state, redraw, card_group, edit)   # renumbered: its new name
        return content

    # -- Raw cards (code the editor can't take apart) ---------------------------------------------
    def raw_block(k: int, b: E.Block) -> None:
        """Typst code the cards don't take apart, in its own small editor; a broken one with the
        reason. The text typed replaces the block's (its blank lines around kept); Apply (and Save)
        reads the file again: fixed code becomes a card."""
        lead = b.text[:len(b.text) - len(b.text.lstrip())]
        trail = b.text[len(b.text.rstrip()):] if b.text.strip() else ""

        def typed(value: str) -> None:
            text = lead + (value or "").strip() + trail
            block = state["blocks"][k]
            if text != block.text:
                edit(k, dataclasses.replace(block, text=text))
                cm.decorations = typst_colours(text.strip())


        with ui.column().classes("w-full min-w-0 gap-1"):
            with ui.row().classes("w-full items-center gap-2 no-wrap"):   # the tools on the reason's line
                if b.reason:
                    ui.label(f"❌ Not shown as a card: {b.reason}") \
                        .classes("grow text-xs text-negative").mark(f"block{k}-reason")
                else:
                    ui.label("Typst code").classes("grow text-xs text-grey-7")
                tools(k, "raw", f"block{k}")
            cm = ui.codemirror(b.text.strip(), line_wrapping=True, on_change=lambda e: typed(e.value)) \
                .classes("w-full omr-raw").mark(f"block{k}-code")
            cm.decorations = typst_colours(b.text.strip())
            with ui.row().classes("self-end items-center gap-2"):
                if b.reason == E.OUTSIDE:   # a sub-question at the root: in a new question
                    ui.button("Wrap", icon="input", on_click=lambda: wrap(k)).props("outline no-caps") \
                        .mark(f"block{k}-wrap") \
                        .tooltip("Put this code in a new #question-block (title \"Question\"): it becomes a question card")
                ui.button("Apply", icon="check", on_click=apply).props("unelevated no-caps color=primary") \
                    .mark(f"block{k}-apply") \
                    .tooltip("Read the code again: fixed, it becomes a card (Save does it too)")

    def wrap(k: int) -> None:
        """A raw card's sub-question (at the root) in a new question, opened."""
        blocks = list(state["blocks"])
        blocks[k] = E.wrap(blocks[k])
        changed(blocks)
        state["open"].add(state["keys"][k])
        block_list.refresh()

    def apply(quiet: bool = False) -> bool:
        """The cards read again from the text they write (a raw card's code edited): fixed code becomes
        a card; the blocks whose text didn't change keep their key (and their fold). False if the text
        can't be taken apart (said, unless `quiet`)."""
        text = E.write(state["blocks"])
        try:
            blocks = safe_parse(text)
        except E.EditorError as e:
            if not quiet:
                ui.notify(f"The cards can't show this code ({e}): fix it, or edit it in Source",
                          type="negative", multi_line=True)
            return False
        if [b.text for b in blocks] != [b.text for b in state["blocks"]] or \
                [b.kind for b in blocks] != [b.kind for b in state["blocks"]]:
            old: dict[str, list] = {}
            for b, key in zip(state["blocks"], state["keys"]):
                old.setdefault(b.text, []).append(key)
            state.update(blocks=blocks, keys=[(old.get(b.text) or [next(KEYS)]).pop(0) for b in blocks])
            block_list.refresh()
        return True

    # -- Adding and removing blocks ---------------------------------------------------------------
    def add_menu(at: int, label: str, tip: str = "") -> None:
        """A custom question, then the kinds of question (the template's), inserted before block `at`."""
        def fill() -> None:
            for title, comment, block in [CUSTOM] + examples():
                with ui.menu_item(on_click=lambda block=block: add(at, block, opened=True)) as entry:
                    if label:   # the menu at the end (tests)
                        entry.mark("add-" + title.lower().replace(" ", "-"))
                    with ui.column().classes("gap-0"):
                        ui.label(title)
                        ui.label(comment).classes("text-xs text-grey-7")
            if not label:
                ui.separator()
                ui.menu_item("Section heading", on_click=lambda: add(at, E.section("New section")))
                ui.menu_item("Free content", on_click=lambda: add(at, E.Block("free", ""), opened=True))
                ui.menu_item("Page break", on_click=lambda: add(at, E.pagebreak()))
        button = ui.button(label, icon="add").props("outline" if label else "flat dense round")
        if label:   # the one at the end, drawn with it (tests click its items)
            with button, ui.menu():
                fill()
        else:   # a question's "add after": built when reached
            lazy_menu(button, fill)
        if tip:
            button.tooltip(tip)

    def add(at: int, block: E.Block, opened: bool = False) -> None:
        new = E.Block(block.kind, block.text)   # a new object: a key of its own
        blocks = E.insert(state["blocks"], at, new)
        changed(blocks)
        at = next((i for i, b in enumerate(blocks) if b is new), None)
        if opened and at is not None:
            state["open"].add(state["keys"][at])
            block_list.refresh()

    def remove(k: int) -> None:
        b = state["blocks"][k]
        what = (f"the question \"{E.fields(b)['title'] or ''}\"" if b.kind == "question"
                else "this section heading" if b.kind == "section" else "this free content" if b.kind == "free"
                else "this Typst code")
        with theme.dialog("Remove?", "sm", ("Remove", "delete", lambda: changed(E.remove(state["blocks"], k)),
                                            "negative")) as dialog:
            ui.label(f"Remove {what}? Nothing is written until Save.").classes("text-sm")
        dialog.open()

    # -- Saving and building ----------------------------------------------------------------------
    def save_source(build: bool = False) -> None:
        if state["mode"] == "visual" and state["header_problem"]:
            ui.notify(f"Not saved: the header: {state['header_problem']}", type="negative", multi_line=True)
            return
        if state["mode"] == "visual" and any(b.kind == "raw" for b in state["blocks"]):
            apply(quiet=True)   # a raw card's code fixed: a card before the checks
        problems = []
        number = 0
        try:
            blocks = safe_parse(state["source_text"]) if state["mode"] == "source" else state["blocks"]
        except E.EditorError:
            blocks = []
        for k, b in enumerate(blocks):
            if b.kind == "question" and not E.skipped(b):
                number += 1
                f = E.fields(b)
                # the cards' items, if they still write this body
                items = state["groups"].get(state["keys"][k]) if blocks is state["blocks"] else None
                if items is None or E.write_group(items) != f["body"]:
                    items = E.group(f)
                if not any(isinstance(it, E.Sub) for it in items):
                    problems.append(f"Q{number} has no sub-question: add one")
                subs = [it for it in items if isinstance(it, E.Sub) and not it.skipped]
                for i, sub in enumerate(subs):   # Q3b, or Q3 for a question's only sub-question
                    letter = chr(ord("a") + i) if len(subs) > 1 else ""
                    problems += [f"Q{number}{letter} {p}" for p in E.sub_problems(sub, alone=len(subs) == 1)]
        if problems:
            ui.notify("Not saved: " + "; ".join(problems), type="negative", multi_line=True)
            return
        on_disk = source.read_text(encoding="utf-8")
        if on_disk != state["text"]:
            with theme.dialog("The source changed on disk", "md") as dialog:
                ui.label(f"{source.name} was edited outside the editor since it was opened here.") \
                    .classes("text-sm")
                with ui.row().classes("w-full"):
                    ui.space()
                    ui.button("Cancel", on_click=dialog.close).props("flat")
                    ui.button("Reload (lose the edits here)", on_click=lambda: (dialog.close(), reload())) \
                        .props("outline")
                    ui.button("Overwrite", on_click=lambda: (dialog.close(), write(build))) \
                        .props("color=negative")
            dialog.open()
            return
        write(build)

    def write(build: bool) -> None:
        text = current_text()
        if state["mode"] == "source":   # the cards follow, if they can
            try:
                blocks = safe_parse(text)
                if [b.text for b in blocks] != [b.text for b in state["blocks"]]:
                    state.update(blocks=blocks, keys=[next(KEYS) for _ in blocks])
                state["problem"] = None
            except E.EditorError as e:
                state["problem"] = str(e)
            source_status.refresh()
        if text != source.read_text(encoding="utf-8"):
            backup = folder / BUILD / (source.name + ".bak")
            backup.parent.mkdir(exist_ok=True)
            backup.write_bytes(source.read_bytes())
            source.write_text(text, encoding="utf-8")
            stale_copies()
        remember_instructions(text)
        state.update(text=text, source_text=text, mtime=source.stat().st_mtime, dirty=False)
        sync_save()
        if not build:
            ui.notify(f"Saved {source.name}")
            return
        stale_copies()   # every build: the exam copies PDF is made again from the new build
        saved = list(state["blocks"])
        keys = list(state["keys"])

        def work(log, progress) -> None:
            state["error"] = None
            try:
                build_both(source)(log, progress)
            except RuntimeError as e:
                line = error_line(str(e), source)
                k = E.line_of(saved, line) if line and not state["problem"] else None
                state["error"] = (keys[k] if k is not None else None, short_error(str(e), source), line)
                raise
        run_step("Build", work, lambda: ui.notify("Built: the proof-reading exam PDF and the solutions PDF"))

    def stale_copies() -> None:
        """The source changed or the exam is built again (the editor's Save, Build, a new colour): the
        exam copies PDF in export/ (its default name and the snapshot's) no longer matches the build and
        is deleted (Make exam copies PDF builds and makes a new one; the snapshot keeps a copy of the
        printed one anyway); kept once scans were read with it."""
        if snapshot.read_with(folder) is not None:
            return
        stale = [p for p in dict.fromkeys((print_pdf(source), copies_pdf(folder, source))) if p.exists()]
        for p in stale:
            p.unlink(missing_ok=True)
        if stale:
            ui.notify("The exam copies PDF was deleted (it no longer matches the exam): make it again "
                      "in Generate", type="warning", multi_line=True)

    # -- A syntax problem: a dialog, never a silent switch ----------------------------------------
    def show_source(from_cards: bool = False) -> None:
        """The Source view, by the user's choice (`from_cards`: with the text the cards write, else
        the text as read from the file)."""
        if from_cards:
            try:
                state["source_text"] = E.write(state["blocks"])
            except Exception:
                LOG.warning("the exam editor couldn't write the cards", exc_info=True)
        state.update(mode="source", paint=True)
        mode_toggle.value = "source"
        code.value = state["source_text"]
        show_mode()

    def restore_compiled() -> bool:
        """The last version that built (build/<name>.typ.good) in the editor, unsaved: Save keeps it."""
        good = compiled_copy(source)
        try:
            text = good.read_text(encoding="utf-8")
            blocks = safe_parse(text)
        except (OSError, E.EditorError) as e:
            ui.notify(f"The last version that built can't be loaded ({e})", type="negative", multi_line=True)
            return False
        state.update(blocks=blocks, keys=[next(KEYS) for _ in blocks], source_text=text, problem=None,
                     mode="visual", dirty=True, paint=True)
        mode_toggle.value = "visual"
        code.value = text
        show_mode()
        block_list.refresh()
        sync_save()
        source_status.refresh()
        ui.notify(f"The last version that built is loaded: Save to keep it ({source.name} is unchanged "
                  "until then)", multi_line=True)
        return True

    def problem_dialog(reason: str, from_cards: bool = False, persistent: bool = True) -> None:
        """The editor can't take the source apart (any error of the parsing, known or not), or a card
        failed: says so and offers the Source view or the last version that built. `persistent`: no
        way to dismiss it (the cards would show an older text than the file); `from_cards`: the
        Source view gets the text the cards write, not the file's."""
        if state.get("problem_dialog"):
            return
        good = compiled_copy(source)
        with theme.dialog("There is a syntax problem", "lg") as dialog:
            if persistent:
                dialog.props("persistent")
            ui.label(f"The editor can't read {source.name} as cards: {reason}." if persistent
                     else f"An edit could not be applied: {reason}. The card may not show your last change.") \
                .classes("text-sm")
            ui.label("Open the source to fix it by hand, or go back to the last version that built "
                     + ("(nothing is written until you Save; then the file as it is now is kept in build/ as .bak)."
                        if good.exists() else "(none yet: the exam has not been built from here).")) \
                .classes("text-sm")
            with ui.row().classes("w-full items-end justify-end gap-2 no-wrap pt-2"):   # at the bottom, one line
                ui.button("Open the source", icon="code",
                          on_click=lambda: (dialog.close(), show_source(from_cards=from_cards))) \
                    .props("outline").mark("problem-source")
                if not persistent:
                    ui.button("Close", on_click=dialog.close).props("flat")
                restore = ui.button("Reload the last version that built", icon="history",
                                    on_click=lambda: restore_compiled() and dialog.close()) \
                    .props("color=primary").mark("problem-restore")
                restore.set_enabled(good.exists())
        state["problem_dialog"] = True
        dialog.on("hide", lambda: state.update(problem_dialog=False))
        dialog.open()

    def handler_failed(e: Exception) -> None:
        """Any exception of this page's handlers (a field edited, a button, a timer) that nothing
        caught: logged by NiceGUI, and said here instead of a card quietly not updating."""
        LOG.warning("the exam editor: an unexpected exception", exc_info=e)
        with visual_box:
            problem_dialog(f"{type(e).__name__}: {e}", from_cards=True, persistent=False)

    ui.context.client.on_exception(handler_failed)

    # -- Reloading, importing, clearing and discarding --------------------------------------------
    def reload() -> None:
        load()
        code.value = state["source_text"]
        block_list.refresh()
        sync_save()
        source_status.refresh()
        if state["problem"]:
            problem_dialog(state["problem"])

    def append_converted(text: str, details: dict[str, str] | None = None) -> None:
        """The questions of the Convert dialog after the last block, the exam's details (course,
        title, short) from the answer's header if given, then Save (and build): the broken ones are
        raw cards, to fix here."""
        new = convert.append(current_text(), text)
        if details:
            try:
                new = convert.set_details(new, details)
            except ValueError as e:   # a header the fields can't read: the questions only
                ui.notify(f"The exam's details not updated: {e}", type="warning", multi_line=True)
        if E.PLACEHOLDER in text:   # the chat's figures: the image card's placeholder
            E.placeholder_image(folder)
        if state["mode"] == "source":
            state.update(source_text=new, paint=True)
            code.value = new
        else:
            try:
                blocks = safe_parse(new)
            except E.EditorError as e:   # not after a header that reads: kept as Typst
                ui.notify(f"Not appended: {e}", type="negative", multi_line=True)
                return
            changed(blocks)
        state["dirty"] = True
        sync_save()
        save_source(build=True)

    def clear() -> None:
        """Everything after the header removed (asked first), not saved: Save, or Discard to undo."""
        try:
            blocks = safe_parse(current_text())
        except E.EditorError as e:
            ui.notify(f"The header can't be read ({e}): fix it first", type="negative", multi_line=True)
            return
        header = [b for b in blocks if b.kind == "header"]
        if not header:
            ui.notify("No exam header (#show: exam.with(...)) found: nothing cleared", type="warning")
            return

        def confirmed() -> None:
            dialog.close()
            if state["mode"] == "source":
                text = header[0].text.rstrip("\n") + "\n"
                state.update(source_text=text, paint=True)
                code.value = text
                state["dirty"] = True
                sync_save()
            else:
                changed([b for b in state["blocks"] if b.kind == "header"])
            ui.notify("Cleared: Save to keep it, Discard to undo")

        with theme.dialog("Clear the exam?", "sm") as dialog:
            ui.label("Every question, section and free content is removed; the header (the exam's details) "
                     "stays. Nothing is saved until you Save: Discard brings it all back.").classes("text-sm")
            with ui.row().classes("w-full"):
                ui.space()
                ui.button("Cancel", on_click=dialog.close).props("flat")
                ui.button("Clear", on_click=confirmed).props("color=negative").mark("clear-confirm")
        dialog.open()

    def discard() -> None:
        """The unsaved edits dropped (asked first): the source read again from the file."""
        if not state["dirty"]:
            ui.notify("No unsaved changes")
            return
        with theme.dialog("Discard the unsaved changes?", "sm") as dialog:
            ui.label(f"The editor goes back to {source.name} as last saved.").classes("text-sm")
            with ui.row().classes("w-full"):
                ui.space()
                ui.button("Cancel", on_click=dialog.close).props("flat")
                ui.button("Discard", on_click=lambda: (dialog.close(), reload())) \
                    .props("color=negative").mark("discard-confirm")
        dialog.open()

    # -- The preview and the page's tick ----------------------------------------------------------
    @ui.refreshable
    def preview() -> None:
        """The last proof-reading exam PDF built, or the solutions PDF, in the browser's viewer
        (reloaded after each build)."""
        solutions = A.CTX.settings["editor_solutions"]
        pdf = shown_pdf(source, solutions)
        if not pdf.exists():
            state["pdf_mtime"] = None
            with ui.column().classes("w-full h-full items-center justify-center"):
                ui.label("Not built yet: Save with Build on save").classes("text-grey-7")
            return
        state["pdf_mtime"] = pdf.stat().st_mtime
        ui.element("iframe").props(f'src="/generate/edit/pdf?solutions={str(solutions).lower()}'
                                   f'&v={state["pdf_mtime"]}"') \
            .classes("w-full h-full border-0").mark("preview")

    def tick() -> None:
        pdf = shown_pdf(source, A.CTX.settings["editor_solutions"])
        if (pdf.stat().st_mtime if pdf.exists() else None) != state["pdf_mtime"] and not STEP["running"]:
            preview.refresh()   # built (or the PDF removed)
        if state["dirty"] != state["js_dirty"]:   # the page's flag for the beforeunload warning
            state["js_dirty"] = state["dirty"]
            ui.run_javascript(f"window.omrDirty = {'true' if state['dirty'] else 'false'}")
        # the source edited outside with nothing unsaved here: read it again
        if not state["dirty"] and source.exists() and source.stat().st_mtime != state["mtime"] \
                and not STEP["running"]:
            reload()
        if state["error"] != state["seen_error"]:
            state["seen_error"] = state["error"]
            block_list.refresh()
            error_status.refresh()
            source_status.refresh()
            state["paint"] = True
            # a failed build stays where it is: the error is on its card (or above the cards), and in the
            # Source view, at its line, when that is open
            if state["error"] and state["error"][2] and state["mode"] == "source":
                code.reveal_line(state["error"][2])

    # -- The tool bar and the page layout ---------------------------------------------------------

    buttons: list = []
    # the page doesn't scroll: the tool bar, then the cards and the preview side by side, each
    # scrolling on its own (the q-page is the viewport less the header)
    ui.query(".q-page").classes("relative")
    with ui.column().classes("absolute inset-0 gap-0 no-wrap"):
        with ui.row().classes("w-full items-center gap-4 no-wrap px-4 py-2 bg-white shadow-sm z-10 omr-toolbar"):
            save = ui.button("Save", icon="save",
                             on_click=lambda: save_source(build=A.CTX.settings["editor_build_on_save"])) \
                .tooltip("Ctrl+S (⌘S on the Mac)").mark("save")
            buttons.append(save)
            with save:
                save_badge = ui.badge().props("floating rounded color=white").style("border: 2px solid var(--q-primary); box-sizing: border-box; width: 14px; height: 14px; "
                                                                         "min-width: 0; min-height: 0; padding: 0; border-radius: 50%") \
                    .mark("save-badge") \
                    .tooltip("Unsaved changes")
            sync_save()
            discard_button = ui.button("Discard", icon="undo", on_click=discard).props("outline") \
                .tooltip("Drop the unsaved changes: back to the file as last saved").mark("discard")
            buttons.append(discard_button)
            clear_button = ui.button("Clear", icon="delete_sweep", on_click=lambda: clear()).props("outline") \
                .tooltip("Remove every question, section and free content: the header (exam details) stays") \
                .mark("clear")
            buttons.append(clear_button)
            ui.button("Import", icon="auto_fix_high", on_click=lambda: convert_dialog(source, append_converted, current_text)) \
                .props("outline no-caps").mark("convert") \
                .tooltip("Import an existing exam (Word, PDF, text...): its questions converted by a language model")
            with ui.row().classes("items-center gap-1 no-wrap"):
                ui.label("Editor:").classes("text-sm text-grey-8")
                mode_toggle = ui.toggle({"visual": "Visual", "source": "Source"}, value=state["mode"],
                                        on_change=lambda e: set_mode(e.value)).props("dense no-caps").mark("mode") \
                    .tooltip("The questions as cards, or the exam's Typst source")
            color_select(folder, lambda: not STEP["running"] and save_source(build=True))
            ui.space()
            guide = ui.button("Syntax guide", icon="menu_book", on_click=guide_dialog) \
                .props("flat no-caps").mark("guide").tooltip("The guide: the functions, the question kinds")
            step_dialog(buttons, close_after=0.2, every=0.2, show_button=False)   # a build is short
            with ui.row().classes("items-center gap-1 no-wrap"):
                ui.label("Preview:").classes("text-sm text-grey-8")
                ui.toggle({False: "Exam", True: "Solutions"}, value=A.CTX.settings["editor_solutions"],
                          on_change=lambda e: show_solutions(e.value)).props("dense no-caps").mark("solutions") \
                    .tooltip("The preview: the proof-reading exam PDF, or the solutions PDF (both built each time); "
                             "switching builds first if there are edits not built")
            # ui.label(source.name).classes("text-lg font-bold whitespace-nowrap")
            ui.button("Editor options", icon="toggle_on", on_click=lambda: settings_dialog(save_source)).props("outline").mark("editor-settings") \
                .tooltip("Editor settings: Build on save, the length of the gaps")
            preview_toggle = ui.button(icon="vertical_split", on_click=lambda: show_preview(not preview_open())) \
                .props("flat round dense").mark("preview-toggle")
        with ui.splitter(value=100 * A.CTX.settings["editor_split"], limits=(20, 100),
                         on_change=lambda e: split_moved(e.value)) \
                .classes("w-full grow min-h-0") as splitter:
            with splitter.before:
                with ui.column().classes("w-full h-full gap-2 p-2 no-wrap omr-source").mark("source-view") \
                        as source_box:
                    source_status()
                    code = ui.codemirror(state["source_text"], line_wrapping=True,
                                         on_change=lambda e: source_changed(e.value)) \
                        .classes("w-full grow min-h-0").mark("source")
                with ui.column().classes("w-full max-w-5xl mx-auto gap-3 p-4") as visual_box:
                    if snapshot.read_with(folder) is not None:
                        theme.status("warning", "Scans were already read with this exam: edits here don't "
                                                "change the exam printed and graded (grading uses the snapshot).")
                    error_status()
                    block_list()
            with splitter.after:
                preview()

    # -- Ctrl+S, the preview switch and the editor settings ---------------------------------------
    # Ctrl+S (Cmd+S on the Mac), also in a text field: Save, not the browser's Save page
    ui.add_body_html("<script>document.addEventListener('keydown', e => { if ((e.ctrlKey || e.metaKey) "
                     "&& !e.altKey && e.key.toLowerCase() === 's') { e.preventDefault(); "
                     "emitEvent('omr_save'); } });</script>")
    ui.on("omr_save", lambda: save.enabled and save_source(build=A.CTX.settings["editor_build_on_save"]))

    def show_solutions(value: bool) -> None:
        """The other PDF in the preview; built first (saved) if the edits aren't built yet."""
        A.CTX.settings["editor_solutions"] = value
        settings.save(A.CTX.settings)
        pdf = shown_pdf(source, value)
        stale = state["dirty"] or not pdf.exists() or pdf.stat().st_mtime < source.stat().st_mtime
        if stale and not STEP["running"]:
            save_source(build=True)
        preview.refresh()

    def preview_open() -> bool:
        return A.CTX.settings["editor_preview"]

    def show_preview(opened: bool) -> None:
        """The preview panel shown or hidden (remembered); hidden, the cards take the whole width."""
        if opened != A.CTX.settings["editor_preview"]:
            A.CTX.settings["editor_preview"] = opened
            settings.save(A.CTX.settings)
        splitter.value = 100 * A.CTX.settings["editor_split"] if opened else 100
        splitter.props(remove="disable") if opened else splitter.props("disable")
        splitter.classes(remove="omr-preview-closed") if opened else splitter.classes("omr-preview-closed")
        preview_toggle.tooltip("Hide the preview" if opened else "Show the preview of the last build")

    def split_moved(value: float) -> None:
        """The border dragged: the cards' share of the width, remembered (not when the preview is hidden)."""
        if preview_open() and value < 100 and abs(value / 100 - A.CTX.settings["editor_split"]) > 0.005:
            A.CTX.settings["editor_split"] = round(value / 100, 3)
            settings.save(A.CTX.settings)

    show_preview(preview_open())
    show_mode()
    ui.timer(1.0, tick)
    ui.timer(0.4, paint)
    if state["problem"]:   # the source can't be read as cards: said, not just shown as Source
        ui.timer(0.3, lambda: problem_dialog(state["problem"]), once=True)
