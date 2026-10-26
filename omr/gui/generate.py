"""Exam generation app (orange): omr generate-gui.

One page, in order: the working folder, initialized when it has no exam source (the exam source
from the package's template, the style, exam.toml, scans/: omr/examfolder.py);
the class list; then the proof-reading exam PDF, layout file and solutions PDF (latexmk), and
the exam copies PDF: with a class list, one copy per student with the name and identifier
printed in the boxes, plus copies without name (copies.csv records who got which
copy, for the correction app).

Separate from the correction app (app.py): it imports none of its pages.
"""

from collections.abc import Callable
from datetime import date
from pathlib import Path

from nicegui import ui

from . import settings
from .. import printconfig, snapshot
from .common import (ROSTER_EXT, build, check_folder, class_list_dialog, open_once, open_path, pick_path, run_step,
                     step_status)
from ..examfolder import (BUILD, EXAM_KINDS, EXPORT, TERMS, ExamInfo, config as exam_config, copies_file,
                          exam_file, exam_tex, id_label, init_exam, init_problem, layout_file as layout_file_of,
                          print_pdf as print_name, roster_path, save_class_list, save_config)
from ..layout import load_layout
from ..printing import make_print_pdf, write_copies
from ..roster import load_roster

ORANGE = "#ea580c"
STATE = {"settings": settings.load()}


def students_of(roster: str) -> tuple[list, list[str]]:
    """Students of a class list, sorted by name, and the warnings while reading it."""
    warnings: list[str] = []
    students = load_roster(roster, warn=warnings.append)
    return sorted(students, key=lambda s: (s.last_name.lower(), s.first_name.lower())), warnings


def made_pdfs(folder: Path, tex: Path | None) -> list[Path]:
    """The PDFs made with the class list and its label: exam, solutions PDF, exam copies PDF (its default
    name, and the one of the snapshot)."""
    if tex is None:
        return []
    pdfs = [tex.with_suffix(".pdf"), tex.with_name(tex.stem + "_solutions.pdf"), print_name(tex)]
    snap = snapshot.current(folder)
    if snap:
        pdfs.append(folder / snapshot.info(snap)["print_pdf"])
    return list(dict.fromkeys(pdfs))


def default_term(today: date) -> str:
    """The term of the exams being prepared: Spring until April, Summer until July, then Fall."""
    return "Spring" if today.month <= 4 else "Summer" if today.month <= 7 else "Fall"


@ui.page("/")
def generate_page() -> None:
    ui.colors(primary=ORANGE)
    with ui.header().classes("items-center gap-4").style(f"background: {ORANGE}"):
        ui.label("Exam generation").classes("text-lg font-bold")
        ui.label("working folder → exam source → class list → PDFs").classes("text-sm")

    sets = STATE["settings"]
    current = sets.get("exam_dir", "")
    folder = Path(current) if current and Path(current).is_dir() else None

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
        f = Path(value).expanduser()
        result = check_folder(f)
        if isinstance(result, str):
            ui.notify(result, type="negative", multi_line=True)
            return
        for w in result:
            ui.notify(w, type="warning", multi_line=True, timeout=10000)
        sets["exam_dir"] = str(f)
        settings.save(sets)
        ui.navigate.to("/")

    if folder is None:
        return
    config = exam_config(folder)
    tex = exam_tex(folder)

    # 2. exam source
    with ui.card().classes("w-full"):
        ui.label("2. Exam source (LaTeX)").classes("text-lg font-bold")
        sources = sorted(folder.glob("*.tex"))
        if sources:
            with ui.row().classes("items-center gap-4"):
                ui.select([p.name for p in sources], value=tex.name if tex else None, label="Exam source",
                          on_change=lambda e: choose_tex(e.value)).classes("w-96")
                if tex:
                    ui.button("Open", icon="edit", on_click=lambda: open_path(tex)).props("outline")
            ui.label("Edit the questions in your editor, then build (step 4).").classes("text-sm text-grey-8")
        elif not init_problem(folder):
            ui.label("No exam source in this folder: initialize it with a new exam (the source from the "
                     "template with example questions, the LaTeX style in latex/, a makefile, a README with "
                     "the steps, exam.toml and the scans folder). Files already here are kept.").classes(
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
                """The file name follows the fields (midterm_CP1-F26.tex)."""
                try:
                    name.set_value(form_info().file_name())
                except ValueError:
                    pass

            for field in (code, kind, number, term, year):
                field.on_value_change(default_name)
            default_name()
        else:
            ui.label(init_problem(folder)).classes("text-negative")

    def choose_tex(value: str) -> None:
        save_config(folder, exam_config(folder) | {"tex": value})
        ui.navigate.to("/")

    def initialize(file: str, info: Callable[[], ExamInfo]) -> None:
        try:
            created = init_exam(folder, (file or "").strip(), info())
        except (OSError, ValueError) as e:
            ui.notify(str(e), type="negative")
            return
        ui.notify(f"Initialized: {created.name}")
        ui.navigate.to("/")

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
            ui.notify("Scans were already read with this exam: change the class list in the correction app "
                      "(Scan and read).", type="negative", multi_line=True)
            return
        stale = [p for p in made_pdfs(folder, tex) if p.exists()]

        def apply() -> None:
            for p in stale:
                p.unlink()
            if tex:
                copies_file(tex).unlink(missing_ok=True)
            save_config(folder, {k: v for k, v in exam_config(folder).items() if k != "copies_made"})
            save_class_list(folder, new, label)
            ui.notify(f"Class list saved: {len(new)} students" if new else "No class list")
            ui.navigate.to("/")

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

    # 4. PDFs
    buttons: list = []
    with ui.card().classes("w-full"):
        ui.label("4. PDFs").classes("text-lg font-bold")
        if tex is None:
            ui.label("Initialize the folder or choose the exam source first (step 2).").classes("text-negative")
            return
        ui.label("Proof-reading exam PDF and solutions PDF, next to the source (LaTeX runs in build/, which also keeps the "
                 "layout file: the positions of boxes, bubbles and answer areas).").classes("text-sm text-grey-8")
        buttons.append(ui.button("Build proof-reading and solutions PDFs", icon="build",
                                 on_click=lambda: run_step("Build", build_both(tex), refresh_files)))
        calibration_status()
        ui.separator()
        ui.label("Exam copies PDF: numbered copies, each page with a QR code carrying its copy number"
                 + (", one per student with the name printed, then copies without name." if students else ".")
                 + " Saved in export/. Print this file, not the proof-reading exam PDF.").classes("text-sm text-grey-8")
        with ui.row().classes("items-center gap-4"):
            out_name = ui.input("File name", value=print_name(tex).name).classes("w-80")
            if students:
                blank = ui.number("Copies without name", value=1, min=0, step=1, format="%d").classes("w-44")
                ui.label(f"+ {len(students)} with name")
            else:
                blank = ui.number("Copies", value=30, min=1, step=1, format="%d").classes("w-28")
            buttons.append(ui.button("Make exam copies PDF", icon="print", on_click=lambda: run_step(
                "Print", print_pdf(tex, print_name(tex).with_name(out_name.value.strip()), students,
                                   int(blank.value or 0), current_roster), refresh_files)))
        snapshot_status(folder)

    step_status(buttons)

    @ui.refreshable
    def files() -> None:
        with ui.card().classes("w-full"):
            ui.label("Files").classes("text-lg font-bold")
            # what the teacher opens; build/ never needs opening
            snap = snapshot.current(folder)
            outputs = [tex, tex.with_suffix(".pdf"), tex.with_name(tex.stem + "_solutions.pdf"), print_name(tex),
                       snap or folder / f"{tex.stem}_snapshot_….zip", exam_file(folder),
                       folder / "makefile", folder / "README.md"]
            for f in outputs + ([current_roster] if current_roster else []):
                with ui.row().classes("items-center gap-2"):
                    if f.exists():
                        ui.icon("check_circle", color="positive")
                        ui.link(f.relative_to(folder).as_posix()).on("click", lambda f=f: open_path(f)) \
                            .classes("cursor-pointer")
                    else:
                        ui.icon("radio_button_unchecked", color="grey")
                        ui.label(f.relative_to(folder).as_posix()).classes("text-grey-7")

    def refresh_files() -> None:
        files.refresh()
        snapshot_status.refresh()

    files()


def calibration_status() -> None:
    """Whether the print settings of a calibration (correction app, Settings) are used."""
    cfg = printconfig.load()
    with ui.row().classes("items-center gap-2 no-wrap"):
        if cfg is None:
            ui.icon("info", color="grey")
            ui.label("No print calibration: the style's default font and outlines are used. Calibrate the "
                     "printer and scanner in the correction app (Settings).").classes("text-sm text-grey-8")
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


def build_both(tex: Path):
    def work(log, progress) -> None:
        build(tex, False)(log, progress)
        build(tex, True)(log, progress)
    return work


def print_pdf(tex: Path, out: Path, students: list, blank: int, roster: Path | None):
    """The exam copies PDF (export/), copies.csv (build/), then the snapshot of the exam as
    printed (export/)."""
    layout_file = layout_file_of(tex)

    def work(log, progress) -> None:
        if out.suffix.lower() != ".pdf" or out.parent != tex.parent / EXPORT:
            raise RuntimeError("the exam copies PDF name must end in .pdf (no folders)")
        if not layout_file.exists():
            raise RuntimeError(f"{layout_file.name} not found: build the exam first")
        snapshot.check_replace(tex.parent)
        layout = load_layout(layout_file)
        per_copy = list(students) + [None] * blank if students else None
        copies = len(per_copy) if per_copy else blank
        if copies < 1:
            raise RuntimeError("no copies to print")
        out.parent.mkdir(exist_ok=True)
        cfg = printconfig.load()
        embedding = cfg.embedding if cfg else "as-built"
        if embedding == "ghostscript" and printconfig.ghostscript() is None:
            log("Ghostscript not found: pages printed as images instead (calibration: fonts rewritten)")
            embedding = "image"
        built = layout_file.parent / printconfig.LATEX_FILE
        wanted = cfg.latex() if cfg else None
        if (built.read_text(encoding="utf-8") if built.exists() else None) != wanted:
            log("warning: the print calibration changed since the last build: build the exam again first")
        with printconfig.temp_dir() as tmp:
            source = printconfig.prepared_pdf(layout.pdf_path(), embedding, Path(tmp))
            if embedding != "as-built":
                log(f"fonts: {'rewritten by Ghostscript' if embedding == 'ghostscript' else 'pages as images'}")
            make_print_pdf(layout, source, copies, out, progress=progress, students=per_copy)
        copies_csv = tex.parent / BUILD / "copies.csv"
        for old in {copies_file(tex), copies_csv}:
            old.unlink(missing_ok=True)   # an old list would identify the wrong students
        if per_copy:
            copies_csv.parent.mkdir(exist_ok=True)
            write_copies(copies_csv, per_copy)
            log(f"copies.csv: copies 1-{len(students)} with names, {blank} without")

        log(f"{out}: {copies} copies of {layout.exam} v{layout.version}, {copies * layout.n_pages} pages. "
            "Print this file, not the proof-reading exam PDF.")
        printing = {"calibrated": cfg.date, "printer": cfg.printer, "scanner": cfg.scanner, "font": cfg.font,
                    "embedding": embedding, "bubbles": cfg.thresholds()} if cfg else {}
        snap = snapshot.make(tex.parent, tex, layout, out, copies, len(students) if per_copy else 0, roster,
                             printing)
        log(f"snapshot of the exam as printed: {snap.parent.name}/{snap.name} (grading uses it, not the source)")
    return work


def start(port: int = 8081, show: bool = True) -> None:
    STATE["settings"] = settings.load()
    ui.run(host="127.0.0.1", port=port, title="Exam generation", reload=False, show=show,
           show_welcome_message=True, favicon="🖨️")
