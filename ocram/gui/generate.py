"""Exam generation section (orange) of the app (main.py): /generate, ocram generate-gui.

One page, in order: the working folder, initialized when it has no exam source (the exam source
from the package's template, the style, exam.toml, scans/: ocram/examfolder.py);
the class list; then the proof-reading exam PDF, layout file and solutions PDF (Typst), and
the exam copies PDF: with a class list, one copy per student with the name and identifier
printed in the boxes, plus copies without name (copies.csv records who got which
copy, for the correction section).

The settings are those of app.py; the working folder is generation's own (settings `generate_dir`; correction remembers its own).
"""

import shutil
import tempfile
from urllib.parse import urlencode
from collections.abc import Callable
from datetime import date
from pathlib import Path

import pymupdf
from nicegui import ui

from . import app as A, settings, theme
from .. import convert, editor, items, printconfig, snapshot
from ..build import exam_color, identifier_label
from .common import (ROSTER_EXT, build, capital_code, class_list_dialog, open_once, open_path, pick_path, process_rows, run_step,
                     settings_button, step_status)
from ..exam_codes import EXAM_KINDS, TERMS
from ..examfolder import (BUILD, clear_folder, clear_problem, EXPORT, STYLE, STYLE_SOURCE, ExamInfo, config as exam_config, copies_file,
                          ensure_password_key, exam_source, import_typ, init_exam, init_problem, items_file, layout_file as layout_file_of,
                          print_pdf as print_name, compiled_copy, roster_path, save_class_list, save_config, typ_files)
from .importexam import convert_dialog
from ..layout import load_layout
from ..printing import duplex_of, make_print_pdf, write_copies
from ..roster import load_roster


GUIDE = Path(__file__).resolve().parent.parent / "docs" / "writing-exams.md"   # the editor's guide


def tabs(source: Path | None) -> list[tuple[str, str, str]]:
    """The generation section's tabs (theme.header): the steps, and the exam editor once there is a source."""
    return [("Create", "/generate", ""),
            ("Exam editor", "/generate/edit", "" if source else "No exam source yet: initialize or import it in Create")]


def students_of(roster: str) -> tuple[list, list[str]]:
    """Students of a class list, sorted by name, and the warnings while reading it."""
    warnings: list[str] = []
    students = load_roster(roster, warn=warnings.append)
    return sorted(students, key=lambda s: (s.last_name.lower(), s.first_name.lower())), warnings


def made_pdfs(folder: Path, source: Path | None) -> list[Path]:
    """The PDFs made with the class list and its label: exam, solutions PDF, exam copies PDF (its default
    name, and the one of the snapshot)."""
    if source is None:
        return []
    pdfs = [source.with_suffix(".pdf"), source.with_name(source.stem + "_solutions.pdf"), print_name(source)]
    snap = snapshot.current(folder)
    if snap:
        pdfs.append(folder / snapshot.info(snap)["print_pdf"])
    return list(dict.fromkeys(pdfs))


def reset_pdfs(folder: Path, source: Path | None, stale: list[Path]) -> None:
    """Delete the PDFs `stale` (from made_pdfs) and the list of who got which copy: they must be
    made again (a new class list, a new style)."""
    for p in stale:
        p.unlink(missing_ok=True)
    if source:
        copies_file(source).unlink(missing_ok=True)


def old_style(folder: Path) -> bool:
    """The folder's style (build/omr.typ) differs from the package's (e.g. made by an older OCRAM)."""
    style = folder / BUILD / STYLE
    return style.exists() and style.read_bytes() != STYLE_SOURCE.read_bytes()


# the Initialize form's starting values (but its course code: ABC1), and the placeholders of an import (its
# details replace them)
DUMMY = {"course_code": "000", "course_title": "Course Title", "kind": "Quiz", "term": "Fall"}


def dummy_info() -> ExamInfo:
    """The exam an import starts from: the placeholders, this year, today's date."""
    today = date.today()
    return ExamInfo(DUMMY["course_code"], DUMMY["course_title"], DUMMY["kind"], DUMMY["term"], today.year,
                    date=today.isoformat())


def newer(path: Path, *refs: Path | None) -> bool:
    """`path` exists and is not older than any of `refs` that exist."""
    if not path.exists():
        return False
    return all(path.stat().st_mtime >= r.stat().st_mtime for r in refs if r is not None and r.exists())


def copies_pdf(folder: Path, source: Path) -> Path:
    """The exam copies PDF: the one of the snapshot (its name may have been changed), else the default."""
    snap = snapshot.current(folder)
    return folder / snapshot.info(snap)["print_pdf"] if snap else print_name(source)


def sides_svg(two_sided: bool) -> str:
    """The one- / two-sided button's icon: a written page with its top corner folded over, showing its back,
    blank (one-sided) or written too (two-sided)."""
    back = '<path d="M10.5 8.5h2M10.5 11.5h5"/>' if two_sided else ""
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="26" height="26" viewBox="0 0 24 24" fill="none" '
            'stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">'
            '<path d="M8 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-6"/>'
            f'<path d="M8 2l12 12H10a2 2 0 0 1-2-2z"/>{back}<path d="M7.5 17h9M7.5 19.5h9"/></svg>')


def process(folder: Path | None) -> list[tuple[int, str, str, str, Path | None]]:
    """The steps of generation, as (indent, label, state, note, what a click opens); state "done",
    "todo" or "none" (optional, not used). A step older than one above it is "todo" again, with a note
    saying why: the source edited after the build, the copies made before the build or the class list."""
    if folder is None:
        return [(0, "Working folder", "todo", "not chosen", None), (0, "Exam source", "todo", "", None),
                (0, "Compiled exam", "todo", "", None), (1, "Proof-reading exam PDF", "todo", "", None),
                (1, "Solutions PDF", "todo", "", None), (0, "Class list (optional)", "none", "", None),
                (0, "Exam copies", "todo", "", None)]
    steps = [(0, "Working folder", "done", folder.name, folder)]
    source = exam_source(folder)
    roster = roster_path(folder)
    roster = roster if roster and roster.exists() else None
    if source is None:
        steps.append((0, "Exam source", "todo", "none: initialize the folder", None))
        compiled = []
    else:
        steps.append((0, "Exam source", "done", source.name, source))
        pdfs = [("Proof-reading exam PDF", source.with_suffix(".pdf")),
                ("Solutions PDF", source.with_name(source.stem + "_solutions.pdf"))]
        built = items_file(source)
        calibrated = not built.exists() or items.read(built).get("print") == printconfig.typst_inputs(
            printconfig.load())
        compiled = [(label, pdf, "done" if newer(pdf, source) and calibrated else "todo",
                     "not built" if not pdf.exists() else "older than the source" if not newer(pdf, source)
                     else "" if calibrated else "the print calibration changed")
                    for label, pdf in pdfs]
    all_built = bool(compiled) and all(state == "done" for _, _, state, _ in compiled)
    steps.append((0, "Compiled exam", "done" if all_built else "todo", "", None))
    for label, pdf, state, note in compiled or [("Proof-reading exam PDF", None, "todo", ""),
                                                ("Solutions PDF", None, "todo", "")]:
        steps.append((1, label, state, note, pdf if pdf is not None and pdf.exists() else None))
    steps.append((0, "Class list (optional)", "done" if roster else "none", roster.name if roster else "none",
                  roster))
    copies = copies_pdf(folder, source) if source else None
    if copies is None or not copies.exists():
        steps.append((0, "Exam copies", "todo", "not made", None))
    elif not all_built or not newer(copies, compiled[0][1], roster):
        steps.append((0, "Exam copies", "todo", "older than the compiled exam or the class list", folder / EXPORT))
    else:
        n = copies_count(folder, copies, compiled[0][1])
        steps.append((0, "Exam copies", "done", f"exported {n} cop{'y' if n == 1 else 'ies'}" if n else "exported",
                      folder / EXPORT))
    return steps


def copies_count(folder: Path, copies: Path, compiled: Path) -> int:
    """How many copies the exam copies PDF holds: the snapshot's count, else its pages over the pages of the
    proof-reading exam PDF (`compiled`); 0 if neither is known."""
    snap = snapshot.current(folder)
    try:
        n = int(snapshot.info(snap).get("copies", 0)) if snap else 0
    except (OSError, ValueError, KeyError):
        n = 0
    if n:
        return n
    try:
        with pymupdf.open(copies) as c, pymupdf.open(compiled) as p:
            if not p.page_count:
                return 0
            return c.page_count // (p.page_count + (p.page_count % 2 if duplex_of(c) else 0))
    except (OSError, RuntimeError, ValueError):
        return 0


def signature(folder: Path | None) -> tuple:
    """What the process list depends on: it is drawn again when this changes (edits in an editor too)."""
    if folder is None:
        return ()
    paths = [p for p in folder.iterdir() if p.is_file()] if folder.is_dir() else []
    paths += [p for d in (folder / EXPORT, folder / BUILD) if d.is_dir() for p in d.iterdir() if p.is_file()]
    return tuple(sorted((p.name, p.stat().st_mtime) for p in paths)) + (printconfig.path().exists(),)


@ui.refreshable
def process_list(folder: Path | None) -> None:
    """The process, in the right panel: each step checked when done and up to date; a click opens it."""
    process_rows(process(folder))


def color_swatch(color: str, size: str = "w-8 h-8") -> ui.element:
    """A square of the colour with a T in the colour its text has in the PDFs."""
    text = "text-black" if settings.light_color(color) else "text-white"
    with ui.element("div").classes(f"{size} rounded cursor-pointer flex items-center justify-center "
                                   f"font-bold {text}").style(f"background: {color}") as square:
        ui.label("T")
    return square


@ui.refreshable
def color_select(folder: Path, rebuild) -> None:
    """The main colour of the exam of `folder`, kept in its exam.toml (exam_color; also the user
    settings' default for new exams): a click on the square opens the grid of colours (a hue per
    column, light above dark); a new one calls `rebuild` (the Exam editor's tool bar: save and build)."""
    current = exam_color(folder)

    def pick(color: str) -> None:
        if color == current:
            return
        save_config(folder, exam_config(folder) | {"exam_color": color})
        A.CTX.settings["exam_color"] = color   # the default of the next new exam
        settings.save(A.CTX.settings)
        color_select.refresh()
        rebuild()

    with ui.row().classes("items-center gap-1 no-wrap"):
        ui.label("Colour:").classes("text-sm text-grey-8")
        with color_swatch(current, "w-6 h-6").classes("outline outline-1 outline-grey-5") \
                .tooltip(f"The exam's colour: {settings.EXAM_COLORS[current]} "
                         "(header, question boxes; changing it builds again)").mark("exam-color"):
            with ui.menu(), ui.element("div").classes("grid grid-rows-2 grid-flow-col gap-1 p-2"):
                for color, name in settings.EXAM_COLORS.items():
                    color_swatch(color).on("click", lambda c=color: pick(c)).tooltip(name)


def exam_details(source: Path) -> None:
    """The exam's details from the source's header (exam.with): course, title, running header,
    exam identifier; nothing if it has none."""
    d = editor.header_fields(source.read_text(encoding="utf-8"))
    if not d:
        return
    identifier = editor.exam_identifier(source.read_text(encoding="utf-8"))
    with ui.column().classes("gap-0").mark("exam-details"):
        ui.label(" · ".join(v for v in (d.get("course"), d.get("title")) if v)).classes("font-medium")
        rest = ([f"Date: {d['date']}"] if d.get("date") else []) \
            + ([f"Header: {d['short']}"] if d.get("short") else []) \
            + ([f"Exam identifier: {identifier}"] if identifier else [])
        if rest:
            ui.label("  ·  ".join(rest)).classes("text-sm text-grey-8")


def my_instructions(rules: str) -> str:
    """The header's instructions argument for these rules (after the default ones): auto without any."""
    return editor.instructions_text(editor.Instructions("extra", rules))


def above(folder: Path | str) -> str:
    """Where the selector dialogs open: the folder that contains the working folder (the working
    folder itself is the one being chosen, or is empty); "" if none, for the default place."""
    return str(Path(folder).parent) if str(folder).strip() else ""


def done_dialog(done: str, name: str, missing: str) -> None:
    """After Initialize or Import existing .typ file, on the page loaded again (the Exam editor tab is
    enabled): what to do next. Initialize: with a checkbox to show it next time."""
    if done == "init":
        with theme.dialog("Exam initialized", "md", ("OK", "check", lambda: None, "primary")) as dialog:
            ui.label("Exam initialized: go to the Exam editor tab to continue editing, and come back here to "
                     "print your copies.").classes("text-sm")
            ui.checkbox("Show this message next time", value=True,
                        on_change=lambda e: (A.CTX.settings.update(init_dialog=bool(e.value)),
                                             settings.save(A.CTX.settings))).mark("init-dialog-again")
    elif done == "import":
        with theme.dialog("Exam imported", "md", ("OK", "check", lambda: None, "primary")) as dialog:
            ui.label(f"{name} is now the exam of this working folder.").classes("text-sm")
            ui.label("Click the Exam editor tab to edit it.").classes("text-sm")
            if missing:   # not blocking: the exam is imported anyway
                theme.status("warning", "Files mentioned in the source but not found next to it: "
                                        + ", ".join(missing.split("|")))
    else:
        return
    open_once(dialog)
    ui.run_javascript("history.replaceState(null, '', '/generate')")   # a reload doesn't show it again


def clear_dialog(folder: Path) -> None:
    """Clear folder: everything in the working folder deleted, after a warning. Not undoable."""
    problem = clear_problem(folder)
    if problem:
        ui.notify(f"Not cleared: {problem}", type="negative", multi_line=True)
        return
    entries = sorted(p.name + ("/" if p.is_dir() else "") for p in folder.iterdir())

    def apply() -> None:
        try:
            n = clear_folder(folder)
        except (OSError, ValueError) as e:
            ui.notify(f"Not cleared: {e}", type="negative", multi_line=True)
            return
        ui.notify(f"Folder cleared: {n} items deleted")
        ui.navigate.to("/generate")

    with theme.dialog("Clear the working folder?", "md", ("Delete everything", "delete_forever", apply, "negative")) as dialog:
        ui.label(str(folder)).classes("text-sm font-mono")
        if entries:
            ui.label(f"All {len(entries)} items in it are deleted for good (not the Recycle Bin): "
                     "the exam source, the PDFs, the class list, the scans and what was read from them, "
                     "the grading.").classes("text-sm")
            ui.label(", ".join(entries[:30]) + (" …" if len(entries) > 30 else "")).classes("text-xs text-grey-7")
        else:
            ui.label("The folder is already empty.").classes("text-sm")
        theme.status("warning", "This cannot be undone.")
    open_once(dialog)


def update_style(folder: Path, source: Path | None) -> None:
    """The package's style over the folder's: the PDFs made with the old one are deleted (a new
    style can move positions); refused once scans were read."""
    if snapshot.read_with(folder) is not None:
        ui.notify("Scans were already read with this exam: its style can't change any more.",
                  type="negative", multi_line=True)
        return
    stale = [p for p in made_pdfs(folder, source) if p.exists()]

    def apply() -> None:
        reset_pdfs(folder, source, stale)
        shutil.copy2(STYLE_SOURCE, folder / BUILD / STYLE)
        ui.notify("Style updated: build again.")
        ui.navigate.to("/generate")

    with theme.dialog("Update the style?", "md", ("Update", "update", apply, "negative")) as dialog:
        ui.label(f"build/{STYLE} is replaced by OCRam's style.").classes("text-sm")
        if stale:
            ui.label("These PDFs were made with the old style: they are deleted, and must be made again "
                     "(Make exam copies PDF: it builds again first):").classes("text-sm")
            for p in stale:
                ui.label(p.relative_to(folder).as_posix()).classes("text-sm font-mono")
        theme.status("warning", "If copies were already printed, cancel and keep the current style.")
    open_once(dialog)


def import_exam(file: str, info: Callable[[], ExamInfo], folder: Path) -> None:
    """The Import Exam dialog on a scratch exam (a temporary folder: Check builds trial copies in it);
    Append makes the real exam here, empty, writes the questions (and the exam's details) into it
    and opens the Exam editor. Cancelled, nothing is made in the working folder."""
    rules = my_instructions(A.CTX.settings["my_rules"])
    rules = None if rules == "auto" else rules
    scratch = Path(tempfile.mkdtemp(prefix="ocram-import-"))
    try:
        trial = init_exam(scratch, (file or "").strip(), info(), rules, empty=True)
        editor.placeholder_image(scratch)   # the chat's figures build in the trial too
    except (OSError, ValueError) as e:
        shutil.rmtree(scratch, ignore_errors=True)
        ui.notify(str(e), type="negative")
        return

    def append(text: str, details: dict[str, str] | None = None) -> None:
        try:
            created = init_exam(folder, trial.name, info(), rules, empty=True)
        except (OSError, ValueError) as e:
            ui.notify(str(e), type="negative", multi_line=True)
            return
        new = convert.append(created.read_text(encoding="utf-8"), text)
        if details:
            try:
                new = convert.set_details(new, details)
            except ValueError as e:   # a header the fields can't read: the questions only
                ui.notify(f"The exam's details not updated: {e}", type="warning", multi_line=True)
        if editor.PLACEHOLDER in text:
            editor.placeholder_image(folder)
        created.write_text(new, encoding="utf-8")
        ui.navigate.to("/generate/edit")

    dialog = convert_dialog(trial, append, lambda: trial.read_text(encoding="utf-8"), browse=folder)
    dialog.on_value_change(lambda e: None if e.value else shutil.rmtree(scratch, ignore_errors=True))


def change_class_list(new: list | None, label: str, folder: Path, source: Path | None,
                      current_roster: Path | None) -> None:
    """A new class list (or none): the PDFs made with the old one, and its label, are deleted,
    so that none is printed by mistake (plan/6-identifier-roster.md)."""
    if snapshot.read_with(folder) is not None:
        ui.notify("Scans were already read with this exam: change the class list in Grade "
                  "(Scan and read).", type="negative", multi_line=True)
        return
    stale = [p for p in made_pdfs(folder, source) if p.exists()]

    def apply() -> None:
        reset_pdfs(folder, source, stale)
        save_class_list(folder, new, label)
        ui.notify(f"Class list saved: {len(new)} students" if new else "No class list")
        ui.navigate.to("/generate")

    if not stale and not current_roster:
        apply()
        return
    with theme.dialog("Replace the class list?" if current_roster else "Use this class list?", "md",
                      ("Replace" if current_roster else "Use", "check", apply, "negative")) as dialog:
        if stale:
            ui.label("These PDFs were made with the current class list and its label: they are deleted, "
                     "and must be made again (Make exam copies PDF: it builds again first):").classes("text-sm")
            for p in stale:
                ui.label(p.relative_to(folder).as_posix()).classes("text-sm font-mono")
        theme.status("warning", "If copies were already printed, cancel and keep the current list.")
    open_once(dialog)


@ui.page("/generate")
def generate_page(done: str = "", name: str = "", missing: str = "") -> None:
    theme.apply("generate")
    ui.query(".nicegui-content").classes("max-w-5xl mx-auto")   # this page's content: centred, at most so wide
    current = A.CTX.settings.get("generate_dir", "")
    folder = Path(current) if current and Path(current).is_dir() else None

    # the process, beside the cards and always in view (hidden on narrow windows: the header button)
    with ui.right_drawer(value=None, fixed=True).props("width=320 bordered").classes("bg-grey-1") as drawer:
        process_list(folder)
        if folder:
            ui.separator().classes("my-2")
            ui.button("Start new", icon="restart_alt",
                      on_click=lambda: (A.clear_exam_dir("generate"), ui.navigate.to("/generate"))).props("outline") \
                .tooltip("Forget this working folder (its files stay) and start again from step 1")
    seen = {"signature": signature(folder)}

    def check() -> None:
        now = signature(folder)
        if now != seen["signature"]:
            seen["signature"] = now
            process_list.refresh()
    ui.timer(2.0, check)

    source = exam_source(folder) if folder else None
    with theme.header("generate", "Exam Creation", "", tabs(source), "Create"):
        ui.button(icon="checklist", on_click=drawer.toggle).props("flat round dense color=white").tooltip("Process")
        settings_button()

    # 1. working folder: once chosen, one line (Change shows the chooser again)
    with theme.card("1. Working folder", "folder",
                    "One folder per exam, outside OneDrive and outside this project: it holds the exam source, "
                    "the PDFs, the class list and, after the exam, the scans.", narrow=folder is None):
        if folder:
            line = theme.folder_line(folder, lambda: pick_path(above(folder), use))   # the chosen folder is used at once
            with line:
                ui.button("Clear folder", icon="delete_forever", on_click=lambda: clear_dialog(folder)) \
                    .props("flat dense color=negative").mark("clear-folder") \
                    .tooltip("Delete everything in this working folder (asked first)")
        else:
            ui.label("One folder per exam, outside OneDrive and this project.").classes("text-sm text-grey-8")
        with ui.row().classes("items-center gap-2 w-full no-wrap") as chooser:
            path = ui.input("Working folder", value=current).classes("grow")
            ui.button("Browse", icon="folder_open",
                      on_click=lambda: pick_path(above(path.value), lambda p: (path.set_value(p), use(p)))).props("outline")
            ui.button("Use", icon="check", on_click=lambda: use(path.value))
        chooser.set_visibility(folder is None)

    def use(value: str) -> None:
        if A.choose_exam_dir(value, "generate") is not None:
            ui.navigate.to("/generate")

    if folder is None:
        return
    source = exam_source(folder)
    buttons: list = []   # disabled while a step runs (step_status); those without a source stay disabled

    def step_button(text: str, icon: str, on_click: Callable) -> None:
        button = ui.button(text, icon=icon, on_click=on_click)
        if source is None:
            button.disable()
        else:
            buttons.append(button)

    # 2. exam source
    sources = sorted(folder.glob("*.typ"))
    with theme.card("2. Exam source (Typst)", "edit_document",
                    ("" if sources else "A new exam: the source from the template with example questions, "
                     "the style in build/, a README with the steps, exam.toml and the scans folder; files already "
                     "here are kept. ")
                    + "Build, in the Exam editor, makes the proof-reading exam PDF and the solutions PDF, next to "
                    "the source; build/ "
                    "keeps the layout file (the positions of boxes, bubbles and answer areas) and the question "
                    "texts."):
        if sources:
            with ui.row().classes("items-center gap-4 w-full no-wrap"):
                ui.select([p.name for p in sources], value=source.name if source else None, label="Exam source",
                          on_change=lambda e: choose_source(e.value)).classes("grow max-w-2xl")
                if source:
                    ui.button("Open", icon="edit", on_click=lambda: open_path(source)).props("outline") \
                        .tooltip("The source in your editor")
            if source:
                exam_details(source)
            if old_style(folder):
                with ui.row().classes("items-center gap-2"):
                    theme.status("warning", "This folder's style (build/omr.typ) differs from OCRam's: "
                                 "positions and colours may differ.")
                    ui.button("Update the style", icon="update", on_click=lambda: update_style(folder, source)) \
                        .props("outline dense")
        elif not init_problem(folder):
            ui.label("No exam source in this folder: initialize it with a new exam.").classes("text-sm text-grey-8")
            today = date.today()
            with ui.tabs().props("dense no-caps align=left") as how:
                ui.tab("new", "Initialize", icon="note_add").mark("init-tab")
                ui.tab("import", "Import", icon="auto_fix_high").mark("import-tab")
            with ui.tab_panels(how, value="new").classes("w-full"):
                with ui.tab_panel("new").classes("p-2 gap-2"):
                    with ui.row().classes("items-end gap-3"):
                        code = ui.input("Course code", value="ABC1").classes("w-28 font-mono").mark("init-code")
                        capital_code(code)
                        code.props("hide-bottom-space")   # no line kept free for the warning: aligned with the row
                        session = ui.number("Session (optional)", min=1, step=1, format="%d").classes("w-36") \
                            .mark("init-session").tooltip("The course session, a whole number: follows the course code in the exam "
                                              "identifier (CP1-2-F26-M), in every page's QR code")
                        course = ui.input("Course title", value=DUMMY["course_title"]).classes("w-72")
                        kind = ui.select(list(EXAM_KINDS), value=DUMMY["kind"], label="Exam").classes("w-48")
                        number = ui.number("Number (optional)", min=1, step=1, format="%d").classes("w-36")
                    with ui.row().classes("items-end gap-3"):
                        term = ui.select(list(TERMS), value=DUMMY["term"], label="Term").classes("w-28")
                        year = ui.number("Year", value=today.year, min=2000, max=2099, step=1, format="%d") \
                            .classes("w-24")
                        exam_date = ui.input("Date (optional)", value=today.isoformat()) \
                            .props("outlined dense clearable mask='####-##-##'") \
                            .classes("w-44").mark("init-date").tooltip("The exam's date, printed after the title on page 1")
                        with exam_date.add_slot("append"):
                            with ui.icon("event").classes("cursor-pointer"):
                                with ui.menu() as menu:
                                    ui.date(mask="YYYY-MM-DD").bind_value(exam_date) \
                                        .on_value_change(lambda: menu.close())
                        date_touched = {"changed": False}   # the date still today's: warned at Initialize
                        exam_date.on_value_change(lambda: date_touched.update(changed=True))
                        name = ui.input("File name").classes("w-72")
                    ui.label("The course, term and exam codes, and the session if there is one, make the exam "
                             "identifier in the page QR codes (e.g. CP1-F26-M, or CP1-2-F26-M): course code in "
                             "capitals and digits only.") \
                        .classes("text-sm text-grey-8")
                    with ui.row().classes("w-full justify-end items-center gap-3"):
                        ui.button("Demo template", icon="science",
                                  on_click=lambda: check_date_then(
                                      date_touched, exam_date,
                                      lambda: initialize(name.value, form_info, False))) \
                            .props("outline").mark("initialize-demo") \
                            .tooltip("One question of each kind to replace, instead of an empty exam")
                        ui.button("Initialize", icon="note_add",
                                  on_click=lambda: check_date_then(
                                      date_touched, exam_date,
                                      lambda: initialize(name.value, form_info, True))) \
                            .mark("initialize") \
                            .tooltip("An empty exam: the header only")
                with ui.tab_panel("import").classes("p-2 gap-2"):
                    ui.label("Import existing .typ file: an exam already written in OCRam's Typst syntax (from another "
                             "working folder), taken as it is, without a check: its header and the images and other files it refers to are copied.") \
                        .classes("text-sm text-grey-8")
                    ui.label("Convert from another format: start from an exam you already have (Word, PDF, text). "
                             "The exam's details (course, "
                             "title, running header, date) are read from the import when a chat gives them; "
                             "otherwise placeholders are written (course code 000, \"Course Title\", Quiz, Fall, "
                             "today's date): edit them in the Exam editor's header card.") \
                        .classes("text-sm text-grey-8")
                    with ui.row().classes("items-center gap-3 w-full justify-end"):
                        ui.button("Import existing .typ file", icon="upload_file",
                                  on_click=lambda: pick_path(above(folder), import_typ_file, {".typ"})) \
                            .mark("import-typ").tooltip("An exam already written in Typst (OCRam's syntax), used as it is")
                        ui.button("Convert from another format", icon="auto_fix_high",
                                  on_click=lambda: import_exam(dummy_info().file_name(), dummy_info, folder)).mark("import-exam")

            def form_info() -> ExamInfo:
                return ExamInfo(course_code=(code.value or "").strip().upper(), course_title=(course.value or "").strip(),
                                kind=kind.value, term=term.value, year=int(year.value or 0),
                                number=int(number.value) if number.value else None,
                                date=(exam_date.value or "").strip() or None,
                                session=int(session.value) if session.value else None)

            def default_name() -> None:
                """The file name follows the fields (midterm_CP1-F26.typ)."""
                try:
                    name.set_value(form_info().file_name())
                except ValueError:
                    pass

            for field in (code, kind, number, term, year):
                field.on_value_change(default_name)
            default_name()
        else:
            theme.status("error", init_problem(folder))
        if source:   # writing the questions and building: the editor
            ui.separator()
            ui.button("Open editor", icon="edit_note", on_click=lambda: ui.navigate.to("/generate/edit")) \
                .mark("open-editor").tooltip("The Exam editor tab: the questions, Save and build, the preview")

    def choose_source(value: str) -> None:
        save_config(folder, exam_config(folder) | {"source": value})
        ui.navigate.to("/generate")

    def check_date_then(touched: dict, exam_date, go: Callable[[], None]) -> None:
        """Initialize, after a warning if the exam's date was never changed (still today's, the default)."""
        if touched["changed"] or not exam_date.value:
            go()
            return
        with theme.dialog("Is this the exam's date?", "md", ("Initialize anyway", "note_add", go, "primary")) as dialog:
            theme.status("warning", f"The date is still today's ({exam_date.value}): you never changed it. "
                                    "It is printed on page 1 of the exam.")
            ui.label("Cancel to change it, or initialize now (the date can be edited in the Exam editor).") \
                .classes("text-sm")
        open_once(dialog)

    def initialize(file: str, info: Callable[[], ExamInfo], empty: bool = False) -> None:
        try:
            rules = my_instructions(A.CTX.settings["my_rules"])   # the user's own rules, if any (the editor saves them)
            created = init_exam(folder, (file or "").strip(), info(), None if rules == "auto" else rules,
                                 empty=bool(empty))
        except (OSError, ValueError) as e:
            ui.notify(str(e), type="negative")
            return
        # the page is loaded again first (the Exam editor tab enabled), the dialog is shown on it
        ui.navigate.to("/generate?done=init" if A.CTX.settings["init_dialog"] else "/generate")

    def import_typ_file(path: str) -> None:
        """Import existing .typ file: taken as it is (no check), with the files it refers to. A dialog
        confirms it (and warns about the files not found); OK reloads the page, the Exam editor tab enabled."""
        source = Path(path)
        try:
            missing = typ_files(source)[1]
            import_typ(folder, source)
        except (OSError, ValueError, UnicodeDecodeError) as e:
            ui.notify(f"{source.name}: {e}", type="negative", multi_line=True)
            return
        # the page is loaded again first (the Exam editor tab enabled), the dialog is shown on it
        ui.navigate.to("/generate?" + urlencode({"done": "import", "name": source.name,
                                                   "missing": "|".join(missing)}))

    # 3. class list
    current_roster = roster_path(folder)
    current_roster = current_roster if current_roster and current_roster.exists() else None
    students: list = []
    # cards 3 and 4 side by side on wide windows (the drawer takes 320 px: below xl, one column)
    two = ui.element("div").classes("w-full grid grid-cols-1 xl:grid-cols-2 gap-4 items-stretch")
    with two:
        with theme.card("3. Class list (optional)", "groups",
                        "A CSV or Excel export of the class: choose its first name, last name and identifier columns "
                        "(a student ID or an email address); only those are kept, in class_list.csv. With a class "
                        "list, each student gets a copy with name and identifier already printed."):
            ui.label("Each student gets a copy with name and identifier printed.").classes("text-sm text-grey-8")
            if current_roster:
                try:
                    students, warnings = students_of(str(current_roster))
                    theme.status("ok", f"{current_roster.name}: {len(students)} students. Label on the sheet: "
                                       f"{identifier_label(folder)}")
                    # the list's first names, to see that it is the right class and its columns the right ones
                    shown = ", ".join(f"{s.first_name} {s.last_name}".strip() for s in students[:5])
                    more = len(students) - 5
                    ui.label(shown + (f" and {more} more" if more > 0 else "")) \
                        .classes("text-sm text-grey-8").mark("class-list-preview")
                    for w in warnings:
                        theme.status("warning", w)
                except (OSError, ValueError) as e:
                    theme.status("error", str(e))
            else:
                theme.status("info", f"No class list: the sheet asks for the \"{identifier_label(folder)}\" (change it in the editor, under Exam).")
            with ui.row().classes("items-center gap-2 mt-auto w-full justify-end"):   # bottom right of the card (cards 3 and 4 same height)
                ui.button("Import class list", icon="upload_file", on_click=lambda: pick_path(
                    str(folder), lambda p: class_list_dialog(
                        Path(p), lambda new, label: change_class_list(new, label, folder, source, current_roster),
                        with_label=True),
                    files=ROSTER_EXT)).props("outline")
                if current_roster:
                    ui.button("No class list", on_click=lambda: change_class_list(None, "", folder, source, current_roster)).props("flat")

    # 4. exam copies PDF: always shown, disabled until there is an exam source
    with two:
        with theme.card("4. Exam copies PDF", "print",
                        "Numbered copies, each page with a QR code carrying its copy number"
                        + (", with the students' names printed if you choose so." if students else ".")
                        + " Saved in export/."):
            named = None
            # who gets a copy, then how it is printed; then the total
            with ui.column().classes("w-full gap-2"):
                ui.label("Copies").classes("font-bold")
                with ui.row().classes("items-center gap-2 pl-3"):
                    ui.label("With name")
                    def set_named(e) -> None:
                        A.CTX.settings["print_named_copies"] = bool(e.value)
                        settings.save(A.CTX.settings)
                        show_mode()
                    named = ui.switch(on_change=set_named, value=bool(students) and bool(
                        A.CTX.settings.get("print_named_copies", False))).mark("print-named")
                    named_count = ui.label()
                    if not students:
                        named.disable()   # no class list: no names to print
                    ui.separator().props("vertical").classes("self-stretch mx-3")
                    ui.label("Without name")
                    blank = ui.number(value=30, min=1, step=1, format="%d").props("dense").classes("w-20")
                    if source is None:
                        blank.disable()
                with ui.row().classes("items-center gap-2"):   # the buttons right after "Sides"
                    ui.label("Sides").classes("font-bold")
                    side_buttons = {}   # a radio: both icons shown, one chosen
                    with ui.button_group().props("flat"):
                        for value, mark, tip in (
                                (False, "print-one-sided", "One-sided printing"),
                                (True, "print-two-sided", "Two-sided printing: a copy with an odd number of pages "
                                 "ends with a blank page, so each copy starts on a new sheet")):
                            with ui.button(on_click=lambda _, v=value: set_sides(v)).props("dense padding=6px") \
                                    .mark(mark) as side_buttons[value]:
                                ui.html(sides_svg(value), sanitize=False).classes("flex")
                                ui.tooltip(tip)
                    sides_name = ui.label()
            total = ui.label().classes("text-sm text-grey-8").mark("print-total")

            def two_sided() -> bool:
                return bool(A.CTX.settings.get("print_two_sided", False))

            def show_sides() -> None:
                """The chosen button filled, the other outlined, and what is chosen."""
                on = two_sided()
                for value, button in side_buttons.items():
                    button.props(remove="outline unelevated")
                    button.props("unelevated" if value == on else "outline")
                sides_name.text = "Two-sided" if on else "One-sided"

            def show_total() -> None:
                """The copies to make, once the exam is built (its pages known) the PDF's pages, and the sides."""
                copies = int(blank.value or 0) + (len(students) if named.value else 0)
                text = f"Generating {copies} cop{'y' if copies == 1 else 'ies'}"
                try:
                    pages = load_layout(layout_file_of(source)).n_pages if source is not None else 0
                except (OSError, ValueError, KeyError):
                    pages = 0   # not built yet
                if pages:
                    made = copies * (pages + (pages % 2 if two_sided() else 0))   # with the blank ones
                    text += f" ({made} page{'' if made == 1 else 's'})"
                total.text = f"{text}, {'two' if two_sided() else 'one'}-sided"

            def set_sides(on: bool) -> None:
                A.CTX.settings["print_two_sided"] = on
                settings.save(A.CTX.settings)
                show_sides()
                show_total()
            show_sides()

            def show_mode() -> None:
                """The two counts: with names, one copy per student and the ones without name after them; else all
                the copies without name (by default one per student and a spare)."""
                with_names = bool(named.value)
                named_count.text = (f"{len(students) if with_names else 0}/{len(students)}" if students
                                    else "No class list")
                blank.props(f"min={0 if with_names else 1}")
                blank.value = 1 if with_names else (len(students) + 1 if students else 30)
                show_total()
            blank.on_value_change(show_total)
            show_mode()
            if source is not None:
                snapshot_status(folder)
            with ui.row().classes("items-center gap-2 no-wrap mt-auto w-full justify-end"):   # bottom right: Open, then Make
                def make_copies() -> None:
                    def go() -> None:
                        run_step("Print", print_pdf(source, print_name(source),
                                                    students if named.value else [],
                                                    int(blank.value or 0), current_roster,
                                                    two_sided()), refresh_files)
                    if source is None or snapshot.current(folder) is None or snapshot.read_with(folder) is not None:
                        go()   # the first copies; or scans were read: refused with its own message
                        return
                    with theme.dialog("Make new exam copies?", "md",
                                      ("Make new copies", "print", go, "negative")) as dialog:
                        theme.status("warning", "If copies were already printed, making new ones could make them "
                                                "obsolete: you would need to print them again.")
                        ui.label(f"The current snapshot is kept in {snapshot.PREVIOUS}/.").classes("text-sm")
                    open_once(dialog)

                if source is not None:
                    open_copies(folder, source)
                step_button("Make exam copies PDF", "print", make_copies)

    step_status(buttons)
    if source is not None:
        done_dialog(done, name, missing)   # after Initialize or Import existing .typ file

    def refresh_files() -> None:
        seen["signature"] = signature(folder)
        process_list.refresh()
        snapshot_status.refresh()
        open_copies.refresh()
        show_total()   # the build may have changed the exam's pages


def guide_dialog() -> None:
    """The guide to writing exams (ocram/docs/writing-exams.md, linked from the README): in the exam
    editor's Source view."""
    text = GUIDE.read_text(encoding="utf-8").split("\n", 1)[1]   # without its title: the dialog's
    with theme.dialog("Syntax guide", "xl") as dialog:
        ui.markdown(text).classes("w-full max-h-[70vh] overflow-y-auto text-sm")
        with ui.row().classes("w-full"):
            ui.space()
            ui.button("Close", on_click=dialog.close).props("flat")
    open_once(dialog)


@ui.refreshable
def open_copies(folder: Path, source: Path) -> None:
    """Card 4: Open, left of Make exam copies PDF, once the exam copies PDF exists."""
    pdf = copies_pdf(folder, source)
    if pdf.exists():
        ui.button("Open", icon="file_open", on_click=lambda: open_path(pdf)).props("outline") \
            .mark("open-copies").tooltip(f"Open {pdf.name} in your PDF viewer")


@ui.refreshable
def snapshot_status(folder: Path) -> None:
    """Only when scans were read with the snapshot of the exam copies PDF: new copies can't be made."""
    snap = snapshot.current(folder)
    used = snapshot.read_with(folder)
    if snap is not None and used is not None:
        theme.status("warning", "Scans were read with it: new copies can't be made (they would not match the "
                                "scanned pages).")


def build_both(source: Path):
    def work(log, progress) -> None:
        build(source, False)(log, progress)
        build(source, True)(log, progress)
        good = compiled_copy(source)   # both built: this text is the last that compiled
        good.parent.mkdir(exist_ok=True)
        shutil.copyfile(source, good)
    return work


def print_pdf(source: Path, out: Path, students: list, blank: int, roster: Path | None, two_sided: bool = False):
    """The proof-reading exam and solutions PDFs built again from the source as saved, then the
    exam copies PDF (export/), copies.csv (build/), then the snapshot of the exam as printed (export/)."""
    layout_file = layout_file_of(source)

    def work(log, progress) -> None:
        if out.suffix.lower() != ".pdf" or out.parent != source.parent / EXPORT:
            raise RuntimeError("the exam copies PDF name must end in .pdf (no folders)")
        snapshot.check_replace(source.parent)
        build_both(source)(log, progress)   # the copies always match the saved source and calibration
        if not layout_file.exists():
            raise RuntimeError(f"{layout_file.name} not found: build the exam first")
        layout = load_layout(layout_file)
        per_copy = list(students) + [None] * blank if students else None
        copies = len(per_copy) if per_copy else blank
        if copies < 1:
            raise RuntimeError("no copies to print")
        out.parent.mkdir(exist_ok=True)
        cfg = printconfig.load()
        embedding = cfg.embedding if cfg else "as-built"
        with printconfig.temp_dir() as tmp:
            pdf = printconfig.prepared_pdf(layout.pdf_path(), embedding, Path(tmp))
            if embedding != "as-built":
                log("fonts: pages as images")
            make_print_pdf(layout, pdf, copies, out, progress=progress, students=per_copy,
                           password_key=ensure_password_key(source.parent), two_sided=two_sided)
        copies_csv = source.parent / BUILD / "copies.csv"
        for old in {copies_file(source), copies_csv}:
            old.unlink(missing_ok=True)   # an old list would identify the wrong students
        if per_copy:
            copies_csv.parent.mkdir(exist_ok=True)
            write_copies(copies_csv, per_copy)
            log(f"copies.csv: copies 1-{len(students)} with names, {blank} without")

        padded = two_sided and layout.n_pages % 2
        log(f"{out}: {copies} copies of {layout.exam} v{layout.version}, {copies * (layout.n_pages + padded)} pages"
            + (" (a blank one ends each copy)" if padded else "")
            + f". Print this file, not the proof-reading exam PDF, {'two' if two_sided else 'one'}-sided.")
        printing = {"calibrated": cfg.date, "printer": cfg.printer, "scanner": cfg.scanner, "font": cfg.font,
                    "embedding": embedding, "bubbles": cfg.thresholds()} if cfg else {}
        snap = snapshot.make(source.parent, source, layout, out, copies, len(students) if per_copy else 0, roster,
                             printing)
        log(f"snapshot of the exam as printed: {snap.parent.name}/{snap.name} (grading uses it, not the source)")
    return work
