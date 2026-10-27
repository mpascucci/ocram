"""Exam generation section (orange) of the app (main.py): /generate, omr generate-gui.

One page, in order: the working folder, initialized when it has no exam source (the exam source
from the package's template, the style, exam.toml, scans/: omr/examfolder.py);
the class list; then the proof-reading exam PDF, layout file and solutions PDF (Typst), and
the exam copies PDF: with a class list, one copy per student with the name and identifier
printed in the boxes, plus copies without name (copies.csv records who got which
copy, for the correction section).

The settings and the working folder are those of app.py: one for every section.
"""

from collections.abc import Callable
from datetime import date
from pathlib import Path

from nicegui import ui

from . import app as A
from .. import items, printconfig, snapshot
from .common import (ROSTER_EXT, build, class_list_dialog, home_button, open_once, open_path, pick_path, run_step,
                     settings_button, step_status)
from ..examfolder import (BUILD, EXAM_KINDS, EXPORT, TERMS, ExamInfo, config as exam_config, copies_file,
                          exam_source, id_label, init_exam, init_problem, items_file, layout_file as layout_file_of,
                          print_pdf as print_name, roster_path, save_class_list, save_config)
from ..layout import load_layout
from ..printing import make_print_pdf, write_copies
from ..roster import load_roster

ORANGE = "#ea580c"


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


def default_term(today: date) -> str:
    """The term of the exams being prepared: Spring until April, Summer until July, then Fall."""
    return "Spring" if today.month <= 4 else "Summer" if today.month <= 7 else "Fall"


def newer(path: Path, *refs: Path | None) -> bool:
    """`path` exists and is not older than any of `refs` that exist."""
    if not path.exists():
        return False
    return all(path.stat().st_mtime >= r.stat().st_mtime for r in refs if r is not None and r.exists())


def copies_pdf(folder: Path, source: Path) -> Path:
    """The exam copies PDF: the one of the snapshot (its name may have been changed), else the default."""
    snap = snapshot.current(folder)
    return folder / snapshot.info(snap)["print_pdf"] if snap else print_name(source)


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
        steps.append((0, "Exam copies", "done", copies.relative_to(folder).as_posix(), folder / EXPORT))
    return steps


def signature(folder: Path | None) -> tuple:
    """What the process list depends on: it is drawn again when this changes (edits in an editor too)."""
    if folder is None:
        return ()
    paths = [p for p in folder.iterdir() if p.is_file()] if folder.is_dir() else []
    paths += [p for d in (folder / EXPORT, folder / BUILD) if d.is_dir() for p in d.iterdir() if p.is_file()]
    return tuple(sorted((p.name, p.stat().st_mtime) for p in paths)) + (printconfig.path().exists(),)


ICONS = {"done": ("check_circle", "positive"), "todo": ("radio_button_unchecked", "grey-6"),
         "none": ("remove_circle_outline", "grey-6")}


@ui.refreshable
def process_list(folder: Path | None) -> None:
    """The process, in the right panel: each step checked when done and up to date; a click opens it."""
    ui.label("Process").classes("text-lg font-bold")
    for indent, label, state, note, target in process(folder):
        icon, color = ICONS[state]
        with ui.row().classes("items-start gap-2 no-wrap" + (" pl-7" if indent else "")):
            ui.icon(icon, color=color, size="sm")
            with ui.column().classes("gap-0"):
                text = ui.label(label).classes("font-medium" if state == "done" else "text-grey-6")
                if target is not None:
                    text.classes("cursor-pointer underline decoration-dotted").on(
                        "click", lambda t=target: open_path(t)).tooltip(f"Open {target.name}")
                if note:
                    ui.label(note).classes("text-xs " + ("text-grey-7" if state != "todo" or not target
                                                         else "text-orange-9"))


@ui.page("/generate")
def generate_page() -> None:
    ui.colors(primary=ORANGE)
    current = A.CTX.settings.get("exam_dir", "")
    folder = Path(current) if current and Path(current).is_dir() else None

    # the process, beside the cards and always in view (hidden on narrow windows: the header button)
    with ui.right_drawer(value=True, fixed=True).props("width=320 bordered").classes("bg-grey-1") as drawer:
        process_list(folder)
        if folder:
            ui.separator().classes("my-2")
            ui.button("Start new", icon="restart_alt",
                      on_click=lambda: (A.clear_exam_dir(), ui.navigate.to("/generate"))).props("outline") \
                .tooltip("Forget this working folder (its files stay) and start again from step 1")
    seen = {"signature": signature(folder)}

    def check() -> None:
        now = signature(folder)
        if now != seen["signature"]:
            seen["signature"] = now
            process_list.refresh()
    ui.timer(2.0, check)

    with ui.header().classes("items-center gap-4").style(f"background: {ORANGE}"):
        home_button()
        ui.label("Exam generation").classes("text-lg font-bold")
        ui.label("working folder → exam source → class list → PDFs").classes("text-sm")
        ui.space()
        ui.button(icon="checklist", on_click=drawer.toggle).props("flat round dense color=white").tooltip("Process")
        settings_button()

    # 1. working folder
    with ui.card().classes("w-full"):
        ui.label("1. Working folder").classes("text-lg font-bold")
        ui.label("One folder per exam, outside OneDrive and outside this project: it will hold the exam "
                 "source, the PDFs, the class list and, after the exam, the scans.").classes("text-sm text-grey-8")
        with ui.row().classes("items-center gap-2 w-full"):
            path = ui.input("Working folder", value=current).classes("w-[40rem]")
            ui.button("Browse", icon="folder_open",
                      on_click=lambda: pick_path(path.value, lambda p: (path.set_value(p), use(p)))).props("outline")
            ui.button("Use", icon="check", on_click=lambda: use(path.value))
            if folder:
                ui.button("Open", icon="launch", on_click=lambda: open_path(folder)).props("flat")

    def use(value: str) -> None:
        if A.choose_exam_dir(value) is not None:
            ui.navigate.to("/generate")

    if folder is None:
        return
    config = exam_config(folder)
    source = exam_source(folder)
    buttons: list = []   # disabled while a step runs (step_status); those without a source stay disabled

    def step_button(text: str, icon: str, on_click: Callable) -> None:
        button = ui.button(text, icon=icon, on_click=on_click)
        if source is None:
            button.disable()
        else:
            buttons.append(button)

    # 2. exam source
    with ui.card().classes("w-full"):
        ui.label("2. Exam source (Typst)").classes("text-lg font-bold")
        sources = sorted(folder.glob("*.typ"))
        if sources:
            with ui.row().classes("items-center gap-4"):
                ui.select([p.name for p in sources], value=source.name if source else None, label="Exam source",
                          on_change=lambda e: choose_source(e.value)).classes("w-96")
                if source:
                    ui.button("Open", icon="edit", on_click=lambda: open_path(source)).props("outline")
            ui.label("Edit the questions in your editor, then build.").classes("text-sm text-grey-8")
        elif not init_problem(folder):
            ui.label("No exam source in this folder: initialize it with a new exam (the source from the "
                     "template with example questions, the style in build/, a README with the steps, "
                     "exam.toml and the scans folder). Files already here are kept.").classes(
                "text-sm text-grey-8")
            today = date.today()
            with ui.row().classes("items-end gap-3"):
                code = ui.input("Course code", value="CP1").classes("w-28")
                course = ui.input("Course title", value="Computer Programming 1").classes("w-72")
                kind = ui.select(list(EXAM_KINDS), value="Midterm", label="Exam").classes("w-48")
                number = ui.number("Number (optional)", min=1, step=1, format="%d").classes("w-36")
                term = ui.select(list(TERMS), value=default_term(today), label="Term").classes("w-28")
                year = ui.number("Year", value=today.year, min=2000, max=2099, step=1, format="%d").classes("w-24")
                name = ui.input("File name").classes("w-72")
            ui.label("The course, term and exam codes make the exam identifier in the page QR codes "
                     "(e.g. CP1-F26-M): course code in capitals and digits only.").classes("text-sm text-grey-8")
            ui.button("Initialize", icon="note_add", on_click=lambda: initialize(name.value, form_info))

            def form_info() -> ExamInfo:
                return ExamInfo(course_code=(code.value or "").strip().upper(), course_title=(course.value or "").strip(),
                                kind=kind.value, term=term.value, year=int(year.value or 0),
                                number=int(number.value) if number.value else None)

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
            ui.label(init_problem(folder)).classes("text-negative")
        ui.separator()
        ui.label("Proof-reading exam PDF and solutions PDF, next to the source; build/ keeps the layout file "
                 "(the positions of boxes, bubbles and answer areas) and the question texts.").classes(
            "text-sm text-grey-8")
        step_button("Build proof-reading and solutions PDFs", "build",
                    lambda: run_step("Build", build_both(source), refresh_files))
        calibration_status()

    def choose_source(value: str) -> None:
        save_config(folder, exam_config(folder) | {"source": value})
        ui.navigate.to("/generate")

    def initialize(file: str, info: Callable[[], ExamInfo]) -> None:
        try:
            created = init_exam(folder, (file or "").strip(), info())
        except (OSError, ValueError) as e:
            ui.notify(str(e), type="negative")
            return
        ui.notify(f"Initialized: {created.name}")
        ui.navigate.to("/generate")

    # 3. class list
    current_roster = roster_path(folder)
    current_roster = current_roster if current_roster and current_roster.exists() else None
    students: list = []
    with ui.card().classes("w-full"):
        ui.label("3. Class list (optional)").classes("text-lg font-bold")
        ui.label("A CSV or Excel export of the class: choose its first name, last name and identifier columns "
                 "(a student ID or an email address); only those are kept, in class_list.csv. With a class "
                 "list, each student gets a copy with name and identifier already printed.") \
            .classes("text-sm text-grey-8")
        if current_roster:
            try:
                students, warnings = students_of(str(current_roster))
                ui.label(f"{current_roster.name}: {len(students)} students. Label on the sheet: "
                         f"{id_label(folder)}").classes("font-bold")
                for w in warnings:
                    ui.label(w).classes("text-sm text-orange-9")
            except (OSError, ValueError) as e:
                ui.label(str(e)).classes("text-negative")
        else:
            ui.label(f"No class list: the sheet asks for the \"{id_label(folder)}\".").classes("text-sm")
        with ui.row().classes("items-center gap-2"):
            ui.button("Import class list", icon="upload_file", on_click=lambda: pick_path(
                str(folder), lambda p: class_list_dialog(Path(p), change_class_list, with_label=True),
                files=ROSTER_EXT)).props("outline")
            if current_roster:
                ui.button("No class list", on_click=lambda: change_class_list(None, "")).props("flat")

    def change_class_list(new: list | None, label: str) -> None:
        """A new class list (or none): the PDFs made with the old one, and its label, are deleted,
        so that none is printed by mistake (plan/6-identifier-roster.md)."""
        if snapshot.read_with(folder) is not None:
            ui.notify("Scans were already read with this exam: change the class list in Correction "
                      "(Scan and read).", type="negative", multi_line=True)
            return
        stale = [p for p in made_pdfs(folder, source) if p.exists()]

        def apply() -> None:
            for p in stale:
                p.unlink()
            if source:
                copies_file(source).unlink(missing_ok=True)
            save_config(folder, {k: v for k, v in exam_config(folder).items() if k != "copies_made"})
            save_class_list(folder, new, label)
            ui.notify(f"Class list saved: {len(new)} students" if new else "No class list")
            ui.navigate.to("/generate")

        if not stale and not current_roster:
            apply()
            return
        with ui.dialog() as dialog, ui.card().classes("w-[36rem]"):
            ui.label("Replace the class list?" if current_roster else "Use this class list?").classes(
                "text-lg font-bold")
            if stale:
                ui.label("These PDFs were made with the current class list and its label: they are deleted, "
                         "and must be made again (Build, then Make exam copies PDF):").classes("text-sm")
                for p in stale:
                    ui.label(p.relative_to(folder).as_posix()).classes("text-sm font-mono")
            ui.label("If copies were already printed, cancel and keep the current list.").classes(
                "text-sm text-orange-9")
            with ui.row().classes("w-full"):
                ui.space()
                ui.button("Cancel", on_click=dialog.close).props("flat")
                ui.button("Replace" if current_roster else "Use", icon="check",
                          on_click=lambda: (apply(), dialog.close())).props("color=negative")
        open_once(dialog)

    # 4. exam copies PDF: only once there is an exam source
    if source is not None:
        with ui.card().classes("w-full"):
            ui.label("4. Exam copies PDF").classes("text-lg font-bold")
            ui.label("Numbered copies, each page with a QR code carrying its copy number"
                     + (", one per student with the name printed, then copies without name." if students else ".")
                     + " Saved in export/. Print this file, not the proof-reading exam PDF.").classes(
                "text-sm text-grey-8")
            with ui.row().classes("items-center gap-4"):
                out_name = ui.input("File name", value=print_name(source).name).classes("w-80")
                if students:
                    blank = ui.number("Copies without name", value=1, min=0, step=1, format="%d").classes("w-44")
                    ui.label(f"+ {len(students)} with name")
                else:
                    blank = ui.number("Copies", value=30, min=1, step=1, format="%d").classes("w-28")
                step_button("Make exam copies PDF", "print", lambda: run_step(
                    "Print", print_pdf(source, print_name(source).with_name(out_name.value.strip()), students,
                                       int(blank.value or 0), current_roster), refresh_files))
            snapshot_status(folder)

    step_status(buttons)

    def refresh_files() -> None:
        seen["signature"] = signature(folder)
        process_list.refresh()
        snapshot_status.refresh()


def calibration_status() -> None:
    """Whether the print settings of a calibration (the Calibration section) are used."""
    cfg = printconfig.load()
    with ui.row().classes("items-center gap-2 no-wrap"):
        if cfg is None:
            ui.icon("info", color="grey")
            ui.label("No print calibration: the style's default font and outlines are used.").classes(
                "text-sm text-grey-8")
            ui.link("Calibrate the printer and scanner", "/calibration").classes("text-sm")
            return
        ui.icon("tune", color="primary")
        names = " / ".join(n for n in (cfg.printer, cfg.scanner) if n)
        ui.label(f"Print calibration of {cfg.date}" + (f" ({names})" if names else "") + f": {cfg.summary()}. "
                 "Used by Build and Make exam copies PDF.").classes("text-sm")


@ui.refreshable
def snapshot_status(folder: Path) -> None:
    """The snapshot made with the exam copies PDF: when, and whether it can still be replaced."""
    snap = snapshot.current(folder)
    used = snapshot.read_with(folder)
    with ui.row().classes("items-center gap-2"):
        if snap is None:
            ui.icon("info", color="grey")
            ui.label("Making the exam copies PDF also saves the whole exam in a snapshot zip, next to the source (grading "
                     "uses it, so later edits of the source don't matter).").classes("text-sm text-grey-8")
            return
        data = snapshot.info(snap)
        ui.icon("inventory_2", color="primary")
        ui.label(f"Snapshot {snap.name}: made {data['created'].replace('T', ' ')}, {data['copies']} copies"
                 + (f" ({data['named_copies']} with a name)" if data["named_copies"] else "")).classes("text-sm")
    if used is not None:
        ui.label("Scans were read with it: new copies can't be made (they would not match the scanned "
                 "pages).").classes("text-sm text-orange-9")


def build_both(source: Path):
    def work(log, progress) -> None:
        build(source, False)(log, progress)
        build(source, True)(log, progress)
    return work


def print_pdf(source: Path, out: Path, students: list, blank: int, roster: Path | None):
    """The exam copies PDF (export/), copies.csv (build/), then the snapshot of the exam as
    printed (export/)."""
    layout_file = layout_file_of(source)

    def work(log, progress) -> None:
        if out.suffix.lower() != ".pdf" or out.parent != source.parent / EXPORT:
            raise RuntimeError("the exam copies PDF name must end in .pdf (no folders)")
        if not layout_file.exists():
            raise RuntimeError(f"{layout_file.name} not found: build the exam first")
        snapshot.check_replace(source.parent)
        layout = load_layout(layout_file)
        per_copy = list(students) + [None] * blank if students else None
        copies = len(per_copy) if per_copy else blank
        if copies < 1:
            raise RuntimeError("no copies to print")
        out.parent.mkdir(exist_ok=True)
        cfg = printconfig.load()
        embedding = cfg.embedding if cfg else "as-built"
        if items.read(items_file(source)).get("print") != printconfig.typst_inputs(cfg):
            log("warning: the print calibration changed since the last build: build the exam again first")
        with printconfig.temp_dir() as tmp:
            pdf = printconfig.prepared_pdf(layout.pdf_path(), embedding, Path(tmp))
            if embedding != "as-built":
                log("fonts: pages as images")
            make_print_pdf(layout, pdf, copies, out, progress=progress, students=per_copy)
        copies_csv = source.parent / BUILD / "copies.csv"
        for old in {copies_file(source), copies_csv}:
            old.unlink(missing_ok=True)   # an old list would identify the wrong students
        if per_copy:
            copies_csv.parent.mkdir(exist_ok=True)
            write_copies(copies_csv, per_copy)
            log(f"copies.csv: copies 1-{len(students)} with names, {blank} without")

        log(f"{out}: {copies} copies of {layout.exam} v{layout.version}, {copies * layout.n_pages} pages. "
            "Print this file, not the proof-reading exam PDF.")
        printing = {"calibrated": cfg.date, "printer": cfg.printer, "scanner": cfg.scanner, "font": cfg.font,
                    "embedding": embedding, "bubbles": cfg.thresholds()} if cfg else {}
        snap = snapshot.make(source.parent, source, layout, out, copies, len(students) if per_copy else 0, roster,
                             printing)
        log(f"snapshot of the exam as printed: {snap.parent.name}/{snap.name} (grading uses it, not the source)")
    return work
