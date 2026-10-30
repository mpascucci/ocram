"""The exam editor of the generation section (plan/11-editor.md, option A): /generate/edit.

The exam source taken apart into blocks (omr/editor.py): the header read-only, section headings
and questions edited (title, max, weight, bonus, answer pages as fields, the body as Typst
text), added from the template's examples, moved, duplicated and removed; other Typst code kept
as is; the Source view (a switch in the tool bar) edits the Typst text itself, coloured by
`editor.highlight`, and opens by itself when the cards can't show the file or the build fails.
Option B, the element editor: every question's body is a list of elements (`editor.elements`:
text, lines, short answers, drawing, multiple choice, mark all that apply, note, part with its
own elements, Typst for the rest), each with a small form, dragged and removed; Add offers the
elements the build's integrity rules allow there (`editor.allowed`). Save writes the source (the previous version in build/<name>.typ.bak), and with
Build on save also builds both PDFs, and a Typst error is shown on the block holding its line. No page
previews: the proof-reading exam PDF opens in the system's viewer.
"""

import itertools
import re
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import FileResponse
from nicegui import app, ui

from . import app as A, settings, theme
from .. import editor as E, snapshot
from .common import open_path, run_step, step_dialog, STEP
from .generate import build_both, color_select, guide_dialog, tabs
from ..examfolder import BUILD, TEMPLATE, exam_source, layout_file
from ..layout import load_layout

KEYS = itertools.count(1)
# the cards' left border; a skipped question's card is gray, a section's blue (omr-skipped, omr-section)
BORDERS = {"question": "var(--q-primary)", "skipped": "#9e9e9e", "section": "#1e88e5", "pagebreak": "#ffffff"}
# the elements of an opened question: soft backgrounds, parts and sub-questions tinted, their
# elements white on it
ELEMENT_BACKGROUND = {"element": "#f5f5f5", "part": "#fff3e0", "in-part": "#ffffff"}
MARKUP_HINT = "In the fields: `code`  ·  *bold*  ·  _italic_  ·  $x^2$ math  ·  \\$ \\* \\_ for the characters themselves"


def examples() -> list[tuple[str, str, E.Block]]:
    """The template's questions, as (title, what its comment says, the block without the comment):
    one source for the kinds of question. The kind is what the comment says before its first
    colon: one example per kind (the template's code answer is another open question)."""
    out, kinds = [], set()
    for b in E.parse(TEMPLATE.read_text(encoding="utf-8")):
        if b.kind == "question":
            comment = E.question(b).comment.strip().splitlines()
            first = comment[0].lstrip("/ ") if comment else ""
            kind = first.split(":", 1)[0].strip()
            if (kind and kind in kinds) or E.kind(b) == "Parts":   # a group: Add sub-question
                continue
            kinds.add(kind)
            out.append((E.fields(b)["title"] or "Question", first, E.without_comment(b)))
    return out


CUSTOM = ("Custom question", "Only a title: add its sub-questions (short answers, open question, drawing, "
          "multiple choice...)", E.Block("question", '#question("Question")[\n]\n'))


# the editor's text areas (omr-fit) as tall as their text: sized by the page (Quasar's autogrow
# measures them once, while a folded card hides them), on typing, on resizing the window, and
# by fit_text after a card opens or the cards are redrawn; hidden ones are left alone
FIT_SCRIPT = """<style>.omr-fit textarea { overflow: hidden; resize: none; }</style><script>
window.omrFit = (root) => (root || document).querySelectorAll('.omr-fit textarea').forEach(t => {
    if (!t.offsetParent) return; t.style.height = 'auto'; t.style.height = (t.scrollHeight + 2) + 'px'; });
document.addEventListener('input', e => { const f = e.target.closest && e.target.closest('.omr-fit');
    if (f) omrFit(f); });
window.addEventListener('resize', () => omrFit());
</script>"""


def fit_text(element: ui.element | None = None) -> None:
    """The text areas inside an element (or the page) fitted to their text, once drawn (a card's
    opening runs a moment)."""
    root = f"document.getElementById('c{element.id}')" if element else "document"
    ui.run_javascript(f"for (const ms of [50, 400]) setTimeout(() => window.omrFit && omrFit({root}), ms)")


def summary(els: list[E.Element]) -> str:
    """The start of a question: its first text, else the first line of its body."""
    text = next((e.text for e in els if e.kind == "text" and e.text.strip()), None)
    return start_of(text if text is not None else E.write_elements(els))


def start_of(body: str, lines: int = 1) -> str:
    """The first lines of a question's body: on a folded question."""
    shown = body.strip().splitlines()
    if lines == 1:
        return shown[0] if shown else ""
    return "\n".join(shown[:lines]) + ("\n…" if len(shown) > lines else "")


def question_pages(source: Path) -> dict[int, int]:
    """{question number: its first page} from the layout file, if it is newer than the source."""
    layout = layout_file(source)
    if not layout.exists() or layout.stat().st_mtime < source.stat().st_mtime:
        return {}
    pages: dict[int, int] = {}
    for b in load_layout(layout).boxes:
        if b.question.isdigit():
            pages[int(b.question)] = min(b.page, pages.get(int(b.question), b.page))
    return pages


def error_line(message: str, source: Path) -> int | None:
    """The line of the source a Typst diagnostic points to."""
    m = re.search(re.escape(source.name) + r":(\d+)", message)
    return int(m.group(1)) if m else None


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


def shown_pdf(source: Path, solutions: bool) -> Path:
    return source.with_name(source.stem + "_solutions.pdf") if solutions else source.with_suffix(".pdf")


@ui.page("/generate/edit")
def edit_page() -> None:
    theme.apply("generate")
    current = A.CTX.settings.get("generate_dir", "")
    folder = Path(current) if current and Path(current).is_dir() else None
    source = exam_source(folder) if folder else None
    with theme.header("generate", "Exam Generation", "", tabs(source), "Exam editor"):
        pass
    if source is None:
        theme.status("error", "No exam source: choose the working folder and initialize the exam in Generate first.")
        return
    ui.add_body_html(FIT_SCRIPT)
    # leaving with unsaved edits (a tab, the home button, closing the window): the browser asks
    ui.add_body_html("<script>window.addEventListener('beforeunload', e => "
                     "{ if (window.omrDirty) { e.preventDefault(); e.returnValue = ''; } });</script>")

    # drag and drop of the cards (mouse only: the editor is used on the PC): a handle drags, a
    # line on the card where it lands; while dragging, the opened questions are hidden at once
    ui.add_css(""".omr-dragging .q-expansion-item__content { display: none !important; }
                  .omr-drop-before { box-shadow: 0 -3px 0 0 var(--q-primary); }
                  .omr-skipped { background: #eeeeee; color: #757575; }
                  .omr-element .q-field__control { background: #ffffff; }   /* editable: white on the tint */
                  .omr-subrows { border: 1px solid #e0e0e0; border-radius: 6px; background: #ffffff; padding: 4px; }
                  .omr-section { background: #e3f2fd; }
                  .omr-qtools .q-btn { padding: 2px; min-height: 0; }
                  .omr-drop-after { box-shadow: 0 3px 0 0 var(--q-primary); }
                  .omr-preview-closed > .q-splitter__separator { display: none; }
                  .q-splitter--active iframe { pointer-events: none; }
                  .omr-form .q-field--outlined.q-field--dense .q-field__control,
                  .omr-form .q-field--outlined.q-field--dense .q-field__marginal { min-height: 30px; height: auto; }
                  .omr-form .q-field--outlined.q-field--dense .q-field__native { min-height: 30px; padding: 4px 0; }
                  .omr-source .cm-editor { height: 100%; font-size: 13px; }
                  .typ-comment { color: #8a8a8a; font-style: italic; }
                  .typ-string { color: #2e7d32; }
                  .typ-raw { color: #6d4c41; background: #f5f0eb; }
                  .typ-math { color: #00838f; }
                  .typ-func { color: #1565c0; }
                  .typ-keyword { color: #8e24aa; }
                  .typ-param { color: #c25e00; }
                  .typ-number { color: #ad1457; }
                  .typ-heading { color: #e65100; font-weight: bold; }
                  .typ-escape { color: #8a8a8a; }
                  .typ-error-line { background: #ffebee; }""")
    state: dict = {"blocks": [], "keys": [], "text": "", "mtime": 0.0, "dirty": False, "open": set(), "drag": None,
                   "folds": [], "els": {}, "groups": {}, "open_subs": set(),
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
            blocks = E.parse(text)
        except E.EditorError as e:
            state["problem"] = str(e)
            return
        state.update(blocks=blocks, keys=[next(KEYS) for _ in blocks])

    load()
    if state["problem"]:   # shown as Source until fixed
        state["mode"] = "source"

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
                blocks = E.parse(state["source_text"])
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
            dirty_label.refresh()

    def paint() -> None:
        """The Source view's colours (and the line of the last build error), a moment after typing."""
        if not state["paint"] or state["mode"] != "source":
            return
        state["paint"] = False
        text = state["source_text"]
        marks = [{"kind": "mark", "from": a, "to": b, "class": "typ-" + cls} for a, b, cls in E.highlight(text)]
        error = state["error"]
        line = error[2] if error else None
        if line and line <= text.count("\n") + 1:
            marks.append({"kind": "line", "line": line, "class": "typ-error-line"})
        code.decorations = marks
        code.line_tooltips = {line: error[1]} if line else {}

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
        dirty_label.refresh()

    def edit(k: int, block: E.Block) -> None:
        """A field edited: block k replaced (no redraw, the focus stays)."""
        if block is not state["blocks"][k]:
            state["blocks"][k] = block
            if not state["dirty"]:
                state["dirty"] = True
                dirty_label.refresh()

    @ui.refreshable
    def dirty_label() -> None:
        if state["dirty"]:
            ui.label("Unsaved changes").classes("text-sm text-orange-9")

    @ui.refreshable
    def error_status() -> None:
        error = state["error"]
        if error and error[0] is None:   # not on a block (the grading check): here
            theme.status("error", error[1])

    @ui.refreshable
    def block_list() -> None:
        ui.timer(0.05, fit_text, once=True)   # once drawn
        blocks = state["blocks"]
        pages = question_pages(source)
        number = 0   # as in the PDFs: skipped questions aren't numbered
        state["folds"] = []
        for k, b in enumerate(blocks):
            if b.kind == "glue":
                continue
            skip = E.skipped(b)
            if b.kind == "question" and not skip:
                number += 1
            border = BORDERS["skipped" if skip else b.kind] if b.kind in BORDERS else "#bdbdbd"
            below = None   # an opened question's content: under its card, indented
            with ui.card().classes("w-full gap-1 px-3 py-1.5" + (" omr-skipped" if skip else "")
                                   + (" omr-section" if b.kind == "section" else "")) \
                    .style(f"border-left: 4px solid {border}") as card, \
                    ui.row().classes("w-full items-start gap-1 no-wrap"):
                if b.kind != "header":   # marked q<n>-drag, q<n>-card (questions), skip<k>- (skipped), else block<k>- (tests)
                    name = (f"skip{k}" if skip else f"q{number}") if b.kind == "question" else f"block{k}"
                    handle = drag_handle(k, name)
                    drop_target(card.mark(f"{name}-card"), k)
                with ui.column().classes("grow gap-1 min-w-0"):
                    if b.kind == "header":
                        header_block(b)
                    elif b.kind == "section":
                        section_block(k, b)
                    elif b.kind == "pagebreak":
                        pagebreak_block(k, b)
                    elif b.kind == "question":
                        below = question_block(k, b, None if skip else number, None if skip else pages.get(number), name)
                        handle.bind_visibility_from(state["folds"][-1], "value", backward=lambda opened: not opened)
                    else:
                        raw_block(k, b)
                    key = state["keys"][k]
                    error = state["error"]
                    if error and error[0] == key:
                        theme.status("error", error[1])
            if below:
                with ui.column().classes("w-full gap-1 pl-10 pr-1 pb-3") as content:
                    below()
                content.bind_visibility_from(state["folds"][-1], "value")
        with ui.row().classes("items-center gap-2"):
            add_menu(len(blocks), "Add question")
            ui.button("Add section", icon="title", on_click=lambda: add(len(state["blocks"]),
                                                                         E.section("New section"))).props("outline")
            ui.button("Add page break", icon="insert_page_break",
                      on_click=lambda: add(len(state["blocks"]), E.pagebreak())).props("outline").mark("add-pagebreak")

    def drag_handle(k: int, name: str) -> ui.icon:
        def start() -> None:   # every question folded
            state["drag"] = k
            for fold in state["folds"]:
                fold.set_value(False)
        return ui.icon("drag_indicator", color="grey-6").classes("cursor-grab self-center").props('draggable="true"') \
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

    def header_block(b: E.Block) -> None:
        with ui.expansion("Exam details (header): edit them in Source", icon="description") \
                .classes("w-full").props("dense"):
            ui.label(b.text.strip()).classes("font-mono text-xs whitespace-pre-wrap text-grey-8")

    def tools(k: int, kind: str, name: str) -> None:
        """Move up and down, duplicate (questions), remove; `name` marks them (tests)."""
        ui.button(icon="arrow_upward", on_click=lambda: changed(E.move(state["blocks"], k, -1))) \
            .props("flat dense round").tooltip("Move up").mark(f"{name}-up")
        ui.button(icon="arrow_downward", on_click=lambda: changed(E.move(state["blocks"], k, 1))) \
            .props("flat dense round").tooltip("Move down").mark(f"{name}-down")
        if kind == "question":
            ui.button(icon="content_copy", on_click=lambda: add(k + 1, state["blocks"][k])) \
                .props("flat dense round").tooltip("Duplicate").mark(f"{name}-duplicate")
            add_menu(k + 1, "", "Add after this question")
        ui.button(icon="delete", on_click=lambda: remove(k)).props("flat dense round color=negative") \
            .tooltip("Remove").mark(f"{name}-remove")

    def section_block(k: int, b: E.Block) -> None:
        with ui.row().classes("w-full items-center gap-2 no-wrap"):
            ui.icon("title", color="blue-7")
            ui.input(value=E.section_title(b),
                     on_change=lambda e: edit(k, E.set_section(state["blocks"][k], e.value or ""))) \
                .props("dense borderless").classes("grow min-w-0 text-lg font-bold")
            tools(k, "section", f"block{k}")

    def pagebreak_block(k: int, b: E.Block) -> None:
        with ui.row().classes("w-full items-center gap-2 no-wrap"):
            ui.icon("insert_page_break", color="grey-7")
            ui.label("Page break").classes("font-medium text-grey-8 whitespace-nowrap")
            ui.checkbox("Also in the solutions PDF", value=E.solutions_too(b),
                        on_change=lambda e: edit(k, E.pagebreak(e.value))) \
                .classes("min-w-0") \
                .tooltip("Off: only the proof-reading exam PDF (and the exam copies) break here")
            ui.space()
            tools(k, "pagebreak", f"block{k}")

    def card_elements(key: int, body: str) -> list[E.Element]:
        """A question's elements: kept between redraws while they write its body (an empty Text
        just added stays), else read again."""
        els = state["els"].get(key)
        if els is None or E.write_elements(els) != body:
            els = state["els"][key] = E.elements(body)
        return els

    def card_group(key: int, f: dict) -> tuple[list[E.Element], list[E.Sub]] | None:
        """A question as a group (intro, sub-questions): kept between redraws while it writes its
        body, else read again; None if it isn't one (a long question, or written otherwise)."""
        g = state["groups"].get(key)
        if g is None or E.write_group(*g)[0] != f["body"]:
            g = state["groups"][key] = E.group(f)
        return g

    def question_block(k: int, b: E.Block, number: int | None, page: int | None, name: str):
        """Folded: number (none when skipped), kind, title, the start of the body. Open: the
        toolbar (answer pages, skip, the PDF, move, duplicate, add, remove) and the title in the
        card; returned, what block_list draws under it, indented: the group, its intro and its
        sub-questions, each with its points (a question the group can't show: its elements; an
        essay: its text and model answer); `name` marks them (tests)."""
        f = E.fields(b)
        key = state["keys"][k]
        g = card_group(key, f)
        els = card_elements(key, f["body"])
        kind = E.kind(b) if g is None or len(g[1]) < 2 else f"Group of {len(g[1])}"

        def field(name: str, value) -> None:
            edit(k, E.set_fields(state["blocks"][k], **{name: value}))

        def set_skip(skip: bool) -> None:   # the card redrawn: gray, numbers after it
            field("skip", "true" if skip else None)
            block_list.refresh()

        def title_changed(value: str) -> None:
            field("title", value)
            title.set_text(value)

        def write_body() -> None:
            field("body", E.write_elements(els))
            preview.set_text(summary(els))

        def first_part(part: E.Element) -> None:
            """The question's max, weight and bonus go to its first part."""
            q = E.fields(state["blocks"][k])
            if q["max"] or q["weight"]:
                E.set_part(part, max=q["max"], weight=q["weight"], bonus=q["bonus"])
                edit(k, E.set_fields(state["blocks"][k], max=None, weight=None, bonus=None))

        def folded(opened: bool) -> None:
            if opened:
                state["open"].add(key)
                fit_text()
            else:
                state["open"].discard(key)

        with ui.expansion(value=key in state["open"], on_value_change=lambda e: folded(e.value)) \
                .classes("w-full").props("dense header-class='px-0'").mark(f"{name}-fold") as fold:
            state["folds"].append(fold)
            with fold.add_slot("header"):
                # shrinks with a narrow panel (the fold's arrow stays in the card): the start of the
                # body first, then the title, cut with an ellipsis
                with ui.row().classes("w-full min-w-0 items-center gap-3 no-wrap"):
                    ui.label("—" if number is None else f"Q{number}") \
                        .classes("font-bold w-8 shrink-0 " + ("text-grey-6" if number is None else "text-primary"))
                    ui.badge(kind).props("outline").classes("shrink-0")
                    title = ui.label(f["title"] or "").classes("font-medium whitespace-nowrap shrink-0")   # whole: the text is cut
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
                    preview = ui.label(summary(els if g is None else g[0] + [e for sub in g[1] for e in sub.els])) \
                        .classes("text-sm text-grey-7 truncate min-w-0 grow")
                    preview.bind_visibility_from(fold, "value", backward=lambda opened: not opened)
                    # opened, the question's buttons on the title's line, close together
                    with ui.row().classes("items-center gap-0 no-wrap shrink-0 omr-qtools") \
                            .on("click", js_handler="(e) => e.stopPropagation()") as buttons:
                        with ui.icon("info_outline", size="xs", color="grey-6").classes("cursor-help mx-1"):   # the fields' light markup
                            ui.tooltip(MARKUP_HINT).classes("text-sm")
                        ui.button(icon="visibility" if number is None else "visibility_off",
                                  on_click=lambda: set_skip(number is not None)) \
                            .props("flat dense round").mark(f"{name}-skip") \
                            .tooltip("Put the question back in the exam" if number is None else
                                     "Skip: leave the question out of the PDFs (kept in the source, skip: true)")
                        ui.button(icon="find_in_page", on_click=lambda: open_pdf(number, page)) \
                            .props("flat dense round").tooltip(f"Open the PDF: page {page}" if page else "Open the PDF")
                        tools(k, "question", name)
                    buttons.bind_visibility_from(fold, "value")

        def grading_row() -> None:
            """A question that isn't a group: its grading; an essay: its pages, ruled or blank."""
            if g is not None or not (f["long"] or not any(e.kind == "part" for e in els)):
                return
            with ui.row().classes("w-full items-center gap-2"):
                for key_, label in (("max", "Max"), ("weight", "Weight")):
                    ui.input(label, value=f[key_] or "",
                             on_change=lambda e, key_=key_: field(key_, (e.value or "").strip() or None)) \
                        .props("dense").classes("w-16").mark(f"{name}-{key_}")
                ui.checkbox("Bonus", value=f["bonus"] == "true",
                            on_change=lambda e: field("bonus", "true" if e.value else None))
                if f["long"]:   # its answer pages, ruled or blank
                    ui.input("Pages", value=f["pages"] or "1",
                             on_change=lambda e: field("pages", (e.value or "").strip() or None)) \
                        .props("dense").classes("w-16").tooltip("Full answer pages after the question")
                    ui.toggle({"true": "Lines", "false": "Blank"}, value="false" if f["lines"] == "false" else "true",
                              on_change=lambda e: field("lines", e.value)).props("dense no-caps") \
                        .tooltip("Ruled answer pages, or empty ones (a drawing: not transcribed)")

        def content() -> None:   # drawn under the card (block_list)
            grading_row()
            if g is not None:
                group_view(k, g, name, preview)
            else:
                element_list(els, "essay" if f["long"] else "question", write_body, name, first_part)
            if f["long"]:   # the second brackets; emptied, they go
                ui.textarea("Model answer (solutions PDF)", value=f["solution"] or "",
                            on_change=lambda e: field("solution", e.value if (e.value or "").strip() else None)) \
                    .props("outlined rows=1 spellcheck=false").classes("w-full font-mono text-sm omr-fit")

        return content

    def group_view(k: int, g: tuple[list[E.Element], list[E.Sub]], name: str, preview: ui.label) -> None:
        """A question as a group: its intro (text, Typst; shown unless it has one sub-question and
        no intro), then its sub-questions, lettered when more than one, each with its type, its
        points and its elements (one answer); dragged, removed; Add sub-question. A change of their
        number or order redraws the cards (letters, the points of a single one on the question)."""
        intro, subs = g
        holder = {"subs": subs}

        def write() -> None:
            body, points = E.write_group(intro, subs)
            edit(k, E.set_fields(state["blocks"][k], body=body, **points))
            preview.set_text(summary(intro + [e for sub in subs for e in sub.els]))

        def sub_changed(sub: E.Sub) -> None:
            sub.edited = True
            write()

        def set_points(sub: E.Sub, key: str, value) -> None:
            setattr(sub, key, value)
            sub_changed(sub)

        def subs_changed(redraw: bool = False) -> None:   # removed or moved: the letters change
            write()
            if redraw:
                block_list.refresh()

        def add(kind: str) -> None:
            sub = E.new_sub(kind)
            subs.append(sub)
            state["open_subs"].add(id(sub))   # opened, to fill in
            write()
            block_list.refresh()

        def sub_box(i: int, sub: E.Sub, handle: ui.icon) -> None:
            """A sub-question: its letter, type and points on one line, its elements under them.
            With others, folded (the start of its text) or opened (remembered); the handle only
            when folded. Alone: always opened, no handle (nothing to reorder)."""
            def points() -> None:
                for key, label in (("max", "Max"), ("weight", "Weight")):
                    ui.input(label, value=getattr(sub, key) or "",
                             on_change=lambda e, key=key: set_points(sub, key, (e.value or "").strip() or None)) \
                        .props("dense").classes("w-16").mark(f"{name}-{i}-{key}")
                ui.checkbox("Bonus", value=sub.bonus == "true",
                            on_change=lambda e: set_points(sub, "bonus", "true" if e.value else None))

            badge = E.SUB_TYPES.get(sub.kind(), "No answer yet")
            if len(subs) == 1:
                handle.set_visibility(False)
                with ui.column().classes("grow min-w-0 gap-1"):
                    with ui.row().classes("w-full items-center gap-2"):
                        ui.badge(badge).props("outline")
                        points()
                    element_list(sub.els, "sub", lambda: sub_changed(sub), f"{name}-{i}")
                return

            def folded(opened: bool) -> None:
                if opened:
                    state["open_subs"].add(id(sub))
                    fit_text()
                else:
                    state["open_subs"].discard(id(sub))

            with ui.expansion(value=id(sub) in state["open_subs"], on_value_change=lambda e: folded(e.value)) \
                    .classes("grow min-w-0").props("dense header-class='px-0'").mark(f"{name}-{i}-fold") as fold:
                with fold.add_slot("header"):
                    with ui.row().classes("w-full min-w-0 items-center gap-2 no-wrap"):
                        ui.label(f"{chr(ord('a') + i)})").classes("font-bold text-primary shrink-0")
                        ui.badge(badge).props("outline").classes("shrink-0")
                        with ui.row().classes("items-center gap-2 no-wrap") \
                                .on("click", js_handler="(e) => e.stopPropagation()") \
                                .on("keyup", js_handler="(e) => e.stopPropagation()") as opened_points:
                            points()
                        opened_points.bind_visibility_from(fold, "value")
                        ui.label(summary(sub.els)).classes("text-sm text-grey-7 truncate min-w-0 grow") \
                            .bind_visibility_from(fold, "value", backward=lambda opened: not opened)
                element_list(sub.els, "sub", lambda: sub_changed(sub), f"{name}-{i}")
            handle.bind_visibility_from(fold, "value", backward=lambda opened: not opened)

        if intro or len(subs) != 1:
            element_list(intro, "intro", write, f"{name}-intro")
        with ui.column().classes("w-full gap-1"):
            form_rows(holder, "subs", sub_box, subs_changed, name, "sub-question", align="start", with_handle=True,
                      style=lambda sub: "border-left: 2px solid #ffcc80; border-radius: 0 6px 6px 0; "
                            f"padding: 4px 4px 4px 8px; background: {ELEMENT_BACKGROUND['part']}")
        with ui.button("Add sub-question", icon="add").props("outline dense no-caps size=sm") \
                .mark(f"{name}-add-sub"):
            with ui.menu():
                for kind, label in E.SUB_TYPES.items():
                    ui.menu_item(label, on_click=lambda kind=kind: add(kind)).mark(f"{name}-add-sub-{kind}")

    def element_list(els: list[E.Element], level: str, write, name: str, first_part=None) -> None:
        """The elements of a question (level `question`, `essay`) or of a part (`part`): a row
        each (dragged by a handle, removed), then Add with the elements allowed there
        (`editor.allowed`). A part added or removed redraws the cards (the question's grading
        moves to its first part: `first_part`)."""
        holder = {"els": els}

        def changed_list(redraw: bool = False, parts: bool = False) -> None:
            write()
            if parts:
                block_list.refresh()
            elif redraw:
                rows.refresh()

        def add(kind: str) -> None:
            el = E.new_element(kind)
            if kind == "part" and first_part and not any(e.kind == "part" for e in els):
                first_part(el)
            els.append(el)
            changed_list(redraw=True, parts=kind == "part")

        def remove_or_move(redraw: bool = False) -> None:   # a part removed: the grading row comes back
            changed_list(redraw, parts=level == "question" and redraw)

        @ui.refreshable
        def rows() -> None:
            ui.timer(0.05, fit_text, once=True)
            with ui.column().classes("w-full gap-1"):
                form_rows(holder, "els", lambda i, el: element(el, write, f"{name}-{i}"),
                          remove_or_move, name, "element", align="start", style=lambda el: "padding: 4px; background: " +
                          ELEMENT_BACKGROUND["part" if el.kind == "part" else "in-part" if level in ("part", "sub") else "element"])
            with ui.button("Add", icon="add").props("flat dense no-caps size=sm").mark(f"{name}-add"):
                with ui.menu():
                    for kind in E.allowed(els, level):
                        ui.menu_item(E.ELEMENTS[kind], on_click=lambda kind=kind: add(kind)) \
                            .mark(f"{name}-add-{kind}")

        rows()

    def element(el: E.Element, write, name: str) -> None:
        """One element: its name, then its form (Typst text if it has none)."""
        ui.label(E.ELEMENTS[el.kind]).classes("text-xs text-grey-7 w-24 shrink-0 pt-2")
        form = E.element_form(el) if el.kind not in ("part", "typst") else None

        def update(**changes) -> None:
            form.update(changes)
            el.text = E.form_text(el.kind, form)
            write()

        def number(key: str, value: str) -> None:   # lines, height: a whole number (or cm with a decimal)
            value = (value or "").strip()
            if re.fullmatch(r"\d+" if key == "lines" else r"\d+(\.\d+)?", value) and float(value) > 0:
                update(**{key: value})

        def typst(value: str) -> None:
            el.text = value
            write()

        with ui.column().classes("grow min-w-0 gap-1"):
            if el.kind == "part":
                part_element(el, write, name)
            elif el.kind == "text":
                ui.textarea(value=form["text"], placeholder="Text", on_change=lambda e: update(text=e.value or "")) \
                    .props("outlined dense rows=1").classes("w-full omr-form omr-fit").mark(f"{name}-text")
            elif el.kind == "note":
                ui.input(value=form["text"], placeholder="Note (solutions PDF only)",
                         on_change=lambda e: update(text=e.value or "")) \
                    .props("outlined dense").classes("w-full omr-form").mark(f"{name}-note")
            elif el.kind in ("answer", "sketch"):
                key, label, what = ("lines", "Lines", "Model answer") if el.kind == "answer" else \
                    ("height", "Height (cm)", "The expected drawing")
                with ui.row().classes("w-full items-start gap-2 no-wrap"):
                    ui.input(label, value=form[key], on_change=lambda e: number(key, e.value)) \
                        .props("dense").classes("w-24 shrink-0").mark(f"{name}-{key}")
                    ui.textarea(value=form["solution"], placeholder=f"{what} (solutions PDF)",
                                on_change=lambda e: update(solution=e.value or "")) \
                        .props("outlined dense rows=1").classes("grow min-w-0 omr-form omr-fit") \
                        .mark(f"{name}-solution")
            elif el.kind in E.CHOICE:
                choice_form(form, update, name)
            elif el.kind == "blanks":
                blank_form(form, update, name)
            else:
                ui.textarea(value=el.text, on_change=lambda e: typst(e.value or "")) \
                    .props("outlined rows=1 spellcheck=false").classes("w-full font-mono text-sm omr-fit") \
                    .mark(f"{name}-typst")

    def part_element(el: E.Element, write, name: str) -> None:
        """A part: max, weight, bonus, then its own elements."""
        values = E.part_fields(el)

        def part_write() -> None:
            E.refresh_part(el)
            write()

        def set_field(key: str, value) -> None:
            E.set_part(el, **{key: value})
            write()

        with ui.row().classes("w-full items-center gap-2"):
            for key, label in (("max", "Max"), ("weight", "Weight")):
                ui.input(label, value=values[key] or "",
                         on_change=lambda e, key=key: set_field(key, (e.value or "").strip() or None)) \
                    .props("dense").classes("w-16").mark(f"{name}-{key}")
            ui.checkbox("Bonus", value=values["bonus"] == "true",
                        on_change=lambda e: set_field("bonus", "true" if e.value else None))
        with ui.column().classes("w-full gap-1 pl-2").style("border-left: 2px solid #ffcc80"):
            element_list(el.children, "part", part_write, name)

    def form_rows(form: dict, key: str, cells, write, name: str, noun: str, align: str = "center",
                  style=None, with_handle: bool = False) -> None:
        """A form's rows (`form[key]`: options, blanks, elements), each dragged by a handle (within
        its list) and removed: `cells(i, item)` draws its fields, `write(redraw)` writes the body;
        `style(item)` its CSS, if any; `with_handle`: `cells(i, item, handle)`; `noun` marks the
        remove buttons (tests)."""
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
                    row.classes("omr-element").style(style(item))
                handle = ui.icon("drag_indicator", color="grey-6").classes("cursor-grab" + (" pt-2" if align == "start" else "")) \
                    .props('draggable="true"').tooltip("Drag to reorder") \
                    .on("dragstart", lambda i=i: drag.update({"from": i}),
                        js_handler=f"""(e) => {{ e.stopPropagation(); e.dataTransfer.setData('text/plain', '');
                            e.dataTransfer.effectAllowed = 'move'; window.omrOptionDrag = {list_id};
                            window.omrOptionFrom = {i}; emit(); }}""") \
                    .on("dragend", js_handler="""() => { window.omrOptionDrag = false;
                            document.querySelectorAll('.omr-drop-before, .omr-drop-after')
                                .forEach(r => r.classList.remove('omr-drop-before', 'omr-drop-after')); }""")
                cells(i, item, handle) if with_handle else cells(i, item)
                ui.button(icon="delete_outline" if noun in ("element", "sub-question") else "close",
                          on_click=lambda i=i: remove(i)) \
                    .props("flat dense round color=grey-7").tooltip(f"Remove the {noun}") \
                    .mark(f"{name}-remove-{noun}{i}")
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
        """Multiple choice or mark all that apply: the options (correct: one by a radio, or any by
        checkboxes; dragged by a handle, removed), on one line or one per line (the columns for
        mark all that apply); `name` marks them (tests)."""
        def write(redraw: bool = False) -> None:
            update()
            if redraw:
                options.refresh()

        def option_changed(i: int, value: str) -> None:
            form["options"][i] = (value, form["options"][i][1])
            write()

        def set_correct(i: int) -> None:
            if form["multi"]:   # any number of them
                text, right = form["options"][i]
                form["options"][i] = (text, not right)
            else:
                form["options"] = [(text, j == i) for j, (text, _) in enumerate(form["options"])]
            write(redraw=True)

        def add_option() -> None:
            form["options"].append(("", False))
            write(redraw=True)

        def cells(i: int, option: tuple[str, bool]) -> None:
            text, right = option
            ui.input(value=text, placeholder="Option text",
                     on_change=lambda e, i=i: option_changed(i, e.value or "")) \
                .props("dense outlined").classes("grow min-w-0").mark(f"{name}-option{i}")
            icon = ("check_box" if right else "check_box_outline_blank") if form["multi"] else \
                ("radio_button_checked" if right else "radio_button_unchecked")
            ui.button(icon=icon, on_click=lambda i=i: set_correct(i)) \
                .props(f"flat dense round color={'positive' if right else 'grey-7'}") \
                .tooltip("A correct option (filled in the solutions PDF)" if form["multi"] else
                         "The correct option (filled in the solutions PDF)").mark(f"{name}-correct{i}")

        @ui.refreshable
        def options() -> None:
            form_rows(form, "options", cells, write, name, "option")

        with ui.column().classes("w-full gap-0.5 omr-subrows"):   # framed: their crosses apart from the element's
            options()
        with ui.row().classes("w-full items-center gap-3"):
            ui.button("Add option", icon="add", on_click=add_option).props("flat dense no-caps size=sm") \
                .mark(f"{name}-add-option")
            if form["multi"]:
                ui.select({n: str(n) for n in range(1, 5)}, label="Columns", value=form["columns"],
                          on_change=lambda e: update(columns=e.value)) \
                    .props("dense options-dense").classes("w-20").mark(f"{name}-columns") \
                    .tooltip("The options in that many columns")
            else:
                ui.toggle({"line": "On one line", "column": "One per line"},
                          value="line" if form["inline"] else "column",
                          on_change=lambda e: update(inline=e.value == "line")) \
                    .props("dense no-caps size=sm").tooltip("The options on one line, or one per line") \
                    .mark(f"{name}-layout")

    def blank_form(form: dict, update, name: str) -> None:
        """Short answers: a prompt and its answer per numbered line, the blank to the end of the
        line (dragged by a handle, removed); `name` marks them (tests)."""
        def write(redraw: bool = False) -> None:
            update()
            if redraw:
                blanks.refresh()

        def changed(i: int, at: int, value: str) -> None:
            row = list(form["blanks"][i])
            row[at] = value
            form["blanks"][i] = tuple(row)
            write()

        def add_blank() -> None:
            form["blanks"].append(("", ""))
            write(redraw=True)

        def cells(i: int, blank: tuple[str, str]) -> None:
            prompt, answer = blank
            ui.label(f"{i + 1}.").classes("text-sm text-grey-7 w-5 shrink-0")
            ui.input(value=prompt, placeholder="Prompt",
                     on_change=lambda e, i=i: changed(i, 0, e.value or "")) \
                .props("dense outlined").classes("grow min-w-0").style("flex-basis: 0").mark(f"{name}-prompt{i}")
            ui.input(value=answer, placeholder="Answer (solutions PDF)",
                     on_change=lambda e, i=i: changed(i, 1, e.value or "")) \
                .props("dense outlined").classes("grow min-w-0").style("flex-basis: 0").mark(f"{name}-answer{i}")

        @ui.refreshable
        def blanks() -> None:
            form_rows(form, "blanks", cells, write, name, "blank")

        with ui.column().classes("w-full gap-0.5 omr-subrows"):
            blanks()
        ui.button("Add blank", icon="add", on_click=add_blank).props("flat dense no-caps size=sm") \
            .mark(f"{name}-add-blank")

    def raw_block(k: int, b: E.Block) -> None:
        with ui.row().classes("w-full items-start gap-2 no-wrap"):
            with ui.column().classes("grow min-w-0 gap-0"):
                ui.label("Typst code (edit it in Source)").classes("text-xs text-grey-7")
                ui.label(b.text.strip()).classes("font-mono text-xs whitespace-pre-wrap break-words text-grey-8")
            tools(k, "raw", f"block{k}")

    def add_menu(at: int, label: str, tip: str = "") -> None:
        """A custom question, then the kinds of question (the template's), inserted before block `at`."""
        with ui.button(label, icon="add").props("outline" if label else "flat dense round") as button:
            with ui.menu():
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
                    ui.menu_item("Page break", on_click=lambda: add(at, E.pagebreak()))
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
                else "this section heading" if b.kind == "section" else "this Typst code")
        with theme.dialog("Remove?", "sm", ("Remove", "delete", lambda: changed(E.remove(state["blocks"], k)),
                                            "negative")) as dialog:
            ui.label(f"Remove {what}? Nothing is written until Save.").classes("text-sm")
        dialog.open()

    def save_source(build: bool = False) -> None:
        problems = []
        number = 0
        try:
            blocks = E.parse(state["source_text"]) if state["mode"] == "source" else state["blocks"]
        except E.EditorError:
            blocks = []
        for b in blocks:
            if b.kind == "question" and not E.skipped(b):
                number += 1
                f = E.fields(b)
                g = E.group(f)
                if g is None:
                    problems += [f"Q{number} {p}" for p in E.element_problems(E.elements(f["body"]))]
                    continue
                for i, sub in enumerate(g[1]):   # Q3b, or Q3 for a question's only sub-question
                    letter = chr(ord("a") + i) if len(g[1]) > 1 else ""
                    problems += [f"Q{number}{letter} {p}" for p in E.element_problems(sub.els)]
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
                blocks = E.parse(text)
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
        state.update(text=text, source_text=text, mtime=source.stat().st_mtime, dirty=False)
        dirty_label.refresh()
        if not build:
            ui.notify(f"Saved {source.name}")
            return
        saved = list(state["blocks"])
        keys = list(state["keys"])

        def work(log, progress) -> None:
            state["error"] = None
            try:
                build_both(source)(log, progress)
            except RuntimeError as e:
                line = error_line(str(e), source)
                k = E.line_of(saved, line) if line and not state["problem"] else None
                state["error"] = (keys[k] if k is not None else None, str(e), line)
                raise
        run_step("Build", work, lambda: ui.notify("Built: the proof-reading exam PDF and the solutions PDF"))

    def reload() -> None:
        load()
        code.value = state["source_text"]
        if state["problem"] and state["mode"] == "visual":
            state["mode"] = "source"
            mode_toggle.value = "source"
            show_mode()
        block_list.refresh()
        dirty_label.refresh()
        source_status.refresh()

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

    def open_pdf(number: int | None = None, page: int | None = None) -> None:
        pdf = source.with_suffix(".pdf")
        if not pdf.exists():
            ui.notify("Not built yet: Save with Build on save", type="warning")
            return
        open_path(pdf)
        if number is not None:
            ui.notify(f"Question {number} starts on page {page}" if page else
                      "Build again to know the question's page (the PDF is older than the source)")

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
            if state["error"]:   # the build failed: the Source view, at the error's line
                mode_toggle.value = "source"
                if state["error"][2]:
                    code.reveal_line(state["error"][2])

    buttons: list = []
    # the page doesn't scroll: the tool bar, then the cards and the preview side by side, each
    # scrolling on its own (the q-page is the viewport less the header)
    ui.query(".q-page").classes("relative")
    with ui.column().classes("absolute inset-0 gap-0 no-wrap"):
        with ui.row().classes("w-full items-center gap-4 no-wrap px-4 py-2 bg-white shadow-sm z-10"):
            discard_button = ui.button("Discard", icon="undo", on_click=discard).props("outline") \
                .tooltip("Drop the unsaved changes: back to the file as last saved").mark("discard")
            buttons.append(discard_button)
            save = ui.button("Save", icon="save",
                             on_click=lambda: save_source(build=A.CTX.settings["editor_build_on_save"])) \
                .tooltip("Ctrl+S (⌘S on the Mac)").mark("save")
            buttons.append(save)
            ui.switch("Build on save", value=A.CTX.settings["editor_build_on_save"],
                      on_change=lambda e: build_on_save(e.value)).props("dense").mark("build-on-save") \
                .tooltip("Save also builds both PDFs (the preview then shows the edit)")
            with ui.row().classes("items-center gap-1 no-wrap"):
                ui.label("Editor:").classes("text-sm text-grey-8")
                mode_toggle = ui.toggle({"visual": "Visual", "source": "Source"}, value=state["mode"],
                                        on_change=lambda e: set_mode(e.value)).props("dense no-caps").mark("mode") \
                    .tooltip("The questions as cards, or the exam's Typst source (shown by itself when the build fails)")
            with ui.row().classes("items-center gap-1 no-wrap"):
                ui.label("Preview:").classes("text-sm text-grey-8")
                ui.toggle({False: "Student copy", True: "Solutions"}, value=A.CTX.settings["editor_solutions"],
                          on_change=lambda e: show_solutions(e.value)).props("dense no-caps").mark("solutions") \
                    .tooltip("The preview: the proof-reading exam PDF, or the solutions PDF (both built each time); "
                             "switching builds first if there are edits not built")
            color_select(lambda: not STEP["running"] and save_source(build=True))
            dirty_label()
            ui.space()
            guide = ui.button("Syntax guide", icon="menu_book", on_click=guide_dialog) \
                .props("flat no-caps").mark("guide").tooltip("The guide: the functions, the question kinds")
            step_dialog(buttons, close_after=0.2, every=0.2)   # Show logs, after a build; a build is short
            ui.label(source.name).classes("text-lg font-bold whitespace-nowrap")
            with ui.icon("info_outline", size="xs", color="grey-6").classes("cursor-help"):
                ui.tooltip("The questions of the exam source, as cards (Visual) or as Typst (Source); your own "
                           "editor works too (the file is the same). A question is a list of elements (text, lines, short answers, "
                           "drawing, multiple choice, note, parts...), each a small form; what the forms can't hold is a Typst element: "
                           "the guide (Syntax guide, in the Source view) has the functions. Other Typst code is kept as it is.") \
                    .classes("text-sm max-w-md")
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

    def build_on_save(value: bool) -> None:
        A.CTX.settings["editor_build_on_save"] = value
        settings.save(A.CTX.settings)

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
