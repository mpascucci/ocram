"""GUI flows with NiceGUI's simulated user (no browser): identification, grading
clicks, comments, export. Uses the part 3 scenario (fake model)."""

import asyncio
import logging
import os
import shutil
import sys
from pathlib import Path

import pytest
from nicegui import ui
from nicegui.testing.user_interaction import UserInteraction
from nicegui.testing.user_simulation import user_simulation

from omr import grading as g
from omr.store import Store
from test_part3 import read_run  # noqa: F401  (module fixture: scan + read)

GUI_MAIN = Path(__file__).with_name("gui_main.py")
GENERATE_MAIN = Path(__file__).with_name("gui_generate_main.py")


@pytest.fixture(scope="module")
def work(read_run, tmp_path_factory):
    """A copy of the scenario's work folder, so the GUI can change it freely."""
    _, src, *_ = read_run
    dst = tmp_path_factory.mktemp("gui") / "build" / "read"
    shutil.copytree(src, dst)
    return dst


class _Errors(logging.Handler):
    def __init__(self):
        super().__init__(logging.ERROR)
        self.records: list[str] = []

    def emit(self, record):
        self.records.append(self.format(record))


def run_gui(work: Path, scenario, main_file: Path = GUI_MAIN) -> None:
    """Run a simulated user session; fail on any error logged by the app (event
    handler exceptions are logged, not raised)."""
    errors = _Errors()
    logging.getLogger().addHandler(errors)
    # NiceGUI drops the page modules and their parents (omr, omr.gui) from sys.modules at the
    # end: put back those loaded before, or later imports of omr.gui.* fail
    loaded = {k: m for k, m in sys.modules.items() if k == "omr" or k.startswith("omr.")}

    async def main():
        os.environ["OMR_GUI_TEST_WORK"] = str(work)
        async with user_simulation(main_file=main_file) as user:
            await scenario(user)
    try:
        asyncio.run(main())
    finally:
        logging.getLogger().removeHandler(errors)
        for k, m in loaded.items():
            sys.modules.setdefault(k, m)
    assert not errors.records, "\n".join(errors.records)


def query(work, sql, *args):
    s = Store(work)
    try:
        return [dict(r) for r in s.db.execute(sql, args)]
    finally:
        s.close()


def test_pages_open(work):
    async def scenario(user):
        await user.open("/")
        await user.should_see("Answers graded")
        await user.should_see("Q10")
        await user.open("/flags")
        await user.should_see("multiple-answers")
        await user.open("/grade?item=10")
        await user.should_see("Copy 1")
        await user.open("/scan")                     # no working folder chosen in the test settings
        await user.should_see("Scan the sheets on the copier")
        await user.should_see("Choose the working folder to continue.")
    run_gui(work, scenario)


def test_settings(work):
    from omr.gui import settings

    async def scenario(user):
        await user.open("/settings")
        await user.should_see("Answer transcription")
        await user.should_see("Student identification")
        timeouts = sorted((n for n in user.find(ui.number).elements if n.props.get("label") == "Timeout"),
                          key=lambda e: e.id)
        assert [t.value for t in timeouts] == [120, 10, 120]
        timeouts[1].set_value(25)                    # comment timeout
    run_gui(work, scenario)
    saved = settings.load()
    assert saved["comment_timeout"] == 25 and saved["comment_model"] == "qwen2.5-coder:3b"
    saved["comment_timeout"] = settings.DEFAULTS["comment_timeout"]
    settings.save(saved)


def test_calibration(work, tmp_path):
    from omr import printconfig
    from test_calibration import fake_scan
    scan = tmp_path / "calibration-scan.pdf"
    fake_scan(scan, broken={"libertinus"})
    printconfig.path().unlink(missing_ok=True)

    async def scenario(user):
        await user.open("/settings")
        await user.should_see("Printer and scanner calibration")
        await user.should_see("Not calibrated")
        inputs = {e.props.get("label"): e for e in user.find(ui.input).elements}
        inputs["Scan file (PDF or image)"].set_value(str(scan))
        inputs["Printer (optional)"].set_value("Office printer")
        user.find(kind=ui.button, content="Read the scan").click()
        await user.should_see("Proposed font:", retries=300)      # the scan is read in a thread
        await user.should_see("not printed correctly: Libertinus (serif, serif bold, sans, sans bold)")   # in the results dialog
        user.find(kind=ui.button, content="Close").click()
        user.find(kind=ui.button, content="Show the results").click()   # opened again from the page
        user.find(kind=ui.button, content="Save these print settings").click()
        await asyncio.sleep(0.5)
    run_gui(work, scenario)
    cfg = printconfig.load()
    assert cfg is not None and cfg.printer == "Office printer" and cfg.scan == str(scan)
    assert (cfg.font, cfg.embedding) == ("texgyre", "as-built")   # the first font that printed as built
    printconfig.path().unlink()


def test_benchmark_results(work):
    """The latest benchmark, saved with the print settings: a dialog from the Settings card."""
    from dataclasses import replace
    from omr import printconfig
    rows = [{"model": "m1", "task": "capitals", "error": 0.02, "seconds": 6.0, "text": "MARY ANNE | O'CONNOR"},
            {"model": "m1", "task": "cursive", "error": 0.1, "seconds": 4.0, "text": "this software"}]
    old = printconfig.load()
    printconfig.save(replace(old or printconfig.PrintConfig(), benchmark=rows))

    async def scenario(user):
        await user.open("/settings")
        user.find(kind=ui.button, content="Benchmark results").click()
        await user.should_see("Benchmark of the identification models")
        (table,) = user.find(ui.table).elements
        assert [(r["model"], r["task"], r["error_pct"]) for r in table.rows] == [("m1", "capitals", "2%"),
                                                                                ("m1", "cursive", "10%")]
    try:
        run_gui(work, scenario)
    finally:
        if old is None:
            printconfig.path().unlink(missing_ok=True)
        else:
            printconfig.save(old)


def test_confirm_clear_proposals(work):
    async def scenario(user):
        await user.open("/ident")
        await user.should_see("Copy 1")
        user.find("Confirm all clear proposals").click()
        # one sheet back to proposed: its list must not offer the students confirmed on the others
        s = Store(work)
        g.unconfirm_student(s, 1)
        s.close()
        taken = {r["identifier"] for r in query(work, "SELECT identifier FROM sheets WHERE status = 'confirmed'")}
        assert taken
        await user.open("/ident")
        (select,) = user.find(ui.select).elements
        assert not taken & set(select.options), select.options
        s = Store(work)
        g.confirm_student(s, 1, query(work, "SELECT identifier FROM sheets WHERE copy = 1")[0]["identifier"])
        s.close()
    run_gui(work, scenario)
    rows = query(work, "SELECT copy, status, clear FROM sheets")
    assert all(r["status"] == ("confirmed" if r["clear"] else "proposed") for r in rows)
    assert any(r["status"] == "confirmed" for r in rows)


def test_grading_clicks(work):
    async def scenario(user):
        await user.open("/grade?item=2&copy=2")
        await user.should_see("Copy 2")
        # click on one inline answer (image pixels) with the default X tool (Q2 has 8 answer areas,
        # so 8 images: target one of them, as a real click would)
        images = sorted(user.find(ui.interactive_image).elements, key=lambda e: e.id)
        assert len(images) == 8
        UserInteraction(user, {images[0]}, None).trigger("mouse", {"type": "click", "image_x": 300, "image_y": 60})
        await user.should_see("errors 1 / 8")         # the X counts as one error
        await user.should_see("Open page")
        user.find("Press H to show keyboard shortcuts").click()
        await user.should_see("Keyboard shortcuts")
        await user.should_see("next question")
        UserInteraction(user, set(user.find(ui.keyboard).elements), None).trigger(
            "key", {"action": "keydown", "repeat": False, "altKey": False, "ctrlKey": False, "metaKey": False,
                    "shiftKey": False, "key": "e", "code": "KeyE", "location": 0})
        assert user.find(ui.toggle).elements.pop().value == "X"   # shortcuts off while the list is shown
        user.find(kind=ui.button, content="Close").click()
        user.find(kind=ui.switch, content="Done").click()   # the next answer opens (footer setting)
        await user.should_see("Copy 3")
    run_gui(work, scenario)
    marks = query(work, "SELECT * FROM marks WHERE copy = 2 AND question = '2' AND source = 'manual'")
    assert len(marks) == 1 and marks[0]["kind"] == "X"
    assert query(work, "SELECT * FROM answers_done WHERE copy = 2 AND question = '2'")


def click_image(user, x, y):
    image = sorted(user.find(ui.interactive_image).elements, key=lambda e: e.id)[0]
    UserInteraction(user, {image}, None).trigger("mouse", {"type": "click", "image_x": x, "image_y": y})


def set_tool(user, tool):
    (toggle,) = [t for t in user.find(ui.toggle).elements if "erase" in t.options]
    toggle.set_value(tool)


def dialog_text(user):
    """The comment dialog's text box (the page also has comment and transcription boxes)."""
    box = max(user.find(ui.textarea).elements, key=lambda e: e.id)   # the dialog is the newest
    return UserInteraction(user, {box}, None)


def test_comment_and_erase(work):
    async def scenario(user):
        await user.open("/grade?item=10&copy=1")
        await user.should_see("Copy 1")
        set_tool(user, "comment")
        click_image(user, 400, 200)
        await user.should_see("Comment on Q10, copy 1")
        dialog_text(user).type("Check the order of the conditions.")
        user.find(kind=ui.button, content="Add and save").click()
        await user.should_see("Check the order of the conditions.")
        await user.should_not_see("Comment on Q10, copy 1")          # the dialog is gone
        # erase it again with the erase tool, clicking near it
        set_tool(user, "erase")
        click_image(user, 410, 205)
        await user.should_not_see("Check the order of the conditions.")
        # a comment that stays
        set_tool(user, "comment")
        click_image(user, 500, 300)
        dialog_text(user).type("Missing the length check.")
        user.find(kind=ui.button, content="Add and save").click()
        await user.should_see("Missing the length check.")
    run_gui(work, scenario)
    rows = query(work, "SELECT * FROM comments WHERE copy = 1 AND question = '10'")
    assert [r["text"] for r in rows] == ["Missing the length check."]
    assert rows[0]["mode"] == "inline" and rows[0]["source"] == "manual"


def test_overview_edits_flags_and_export(work):
    async def scenario(user):
        await user.open("/")
        numbers = sorted(user.find(ui.number).elements, key=lambda e: e.id)
        numbers[0].set_value(3)                      # max of the first item (Q1)
        await user.open("/flags")
        await user.should_see("multiple-answers")
        # no "Resolved": the flag goes when the corrector marks the answer done
        f = query(work, "SELECT * FROM flags WHERE kind = 'multiple-answers'")[0]
        s = Store(work)
        it = next(i for i in g.items(s) if (i.question, i.part) == (f["question"], f["part"]))
        g.set_done(s, f["copy"], it)
        s.close()
        await user.open("/flags")
        await user.should_not_see("multiple-answers")
        await user.open("/results")
        await user.should_see("Sheets")                # the sheets table
        user.find("Export scores and annotated PDFs").click()
        await user.should_see("Exported to", retries=50)
    run_gui(work, scenario)
    q1 = query(work, "SELECT max, edited FROM items WHERE question = '1'")[0]
    assert q1 == {"max": 3, "edited": 1}
    assert not query(work, "SELECT * FROM flags WHERE resolved = 0 AND kind = 'multiple-answers'")
    export = work.parent.parent / "export"           # in the working folder, next to build/
    assert (export / "CP1_Midterm_Exam_Fall_2026_scores.csv").exists()
    assert len(list((export / "correction-pdf").glob("*.pdf"))) == 3


def test_exam_info(tmp_path):
    from omr.gui.scanread import exam_info
    data = Path(__file__).with_name("data")
    for f in data.glob("midterm_CP1-Fall2026.*"):
        shutil.copy(f, tmp_path)
    (tmp_path / "scans").mkdir()
    shutil.copy(data / "midterm_CP1-Fall2026.pdf", tmp_path / "scans" / "copier.pdf")
    rows = dict(exam_info(tmp_path))
    assert rows["Exam"] == "CP1 — Computer Programming 1 — Midterm Exam · Fall 2026"
    assert rows["As printed"].startswith("no snapshot")
    assert rows["Scans"] == "1 files, 7 pages"
    assert "Already read" not in rows
    from omr import snapshot
    from omr.layout import load_layout
    tex = tmp_path / "midterm_CP1-Fall2026.tex"
    snap = snapshot.make(tmp_path, tex, load_layout(tex.with_suffix(".omr.csv")), tmp_path / "print.pdf", 4, 0, None)
    rows = dict(exam_info(tmp_path))
    assert rows["As printed"].startswith(snap.name) and "24 graded items" in rows["As printed"]
    assert rows["Copies"] == "4"


def test_initialize_form(tmp_path):
    """Generation app: the Initialize form makes the source from the fields, the file
    name follows them, and a course code with other characters is refused."""
    from omr.examfolder import config

    def field(user, kind, label):
        return next(e for e in user.find(kind=kind).elements if e.props.get("label") == label)

    async def scenario(user: UserInteraction):
        await user.open("/")
        await user.should_see("Initialize")
        field(user, ui.input, "Course code").value = "CS-1"
        user.find("Initialize").click()
        await user.should_see("capitals and digits only")
        assert not list(tmp_path.glob("*.tex"))
        field(user, ui.input, "Course code").value = "cs101"
        field(user, ui.input, "Course title").value = "Data Science"
        field(user, ui.select, "Exam").value = "Quiz"
        field(user, ui.number, "Number (optional)").value = 3
        field(user, ui.select, "Term").value = "Spring"
        field(user, ui.number, "Year").value = 2027
        assert field(user, ui.input, "File name").value == "quiz-3_CS101-S27.tex"
        user.find("Initialize").click()
        await user.should_see("Initialized: quiz-3_CS101-S27.tex")

    run_gui(tmp_path, scenario, GENERATE_MAIN)
    tex = tmp_path / "quiz-3_CS101-S27.tex"
    assert r"\examheader{CS101 – Data Science}{Quiz 3 · Spring 2027}" in tex.read_text(encoding="utf-8")
    assert config(tmp_path) == {"tex": tex.name, "course_code": "CS101", "course_title": "Data Science",
                              "exam": "Quiz 3", "exam_code": "Q3", "term": "Spring 2027", "term_code": "S27"}


def test_assign_unrecognised_page(work):
    s = Store(work)
    row = s.db.execute("SELECT * FROM pages WHERE copy = 2 AND page = 2").fetchone()
    with s.db:   # as if its QR code couldn't be read; the model read the footer (omr/footer.py)
        s.db.execute("""UPDATE pages SET copy = NULL, page = NULL, status = 'flagged', footer = '2/2',
                        problem = 'QR code not readable' WHERE id = ?""", (row["id"],))
    s.recompute_page_flags()
    s.close()

    async def scenario(user):
        await user.open("/flags")
        await user.should_see("not recognised (QR code not readable)")
        user.find("Assign").click()
        await user.should_see("Which copy and page is this?")
        await user.should_see("The model read on the footer: copy 2, page 2")
        await user.should_see("Read the footer")
        await user.should_see("Copy 2:")            # pre-filled from the footer, with its identification
        user.find(kind=ui.button, content="Save").click()
        await user.should_see("Run Read again")
    run_gui(work, scenario)
    (page,) = query(work, "SELECT * FROM pages WHERE id = ?", row["id"])
    assert (page["copy"], page["page"], page["assigned"]) == (2, 2, "manual")
    assert not query(work, "SELECT * FROM flags WHERE kind IN ('unrecognised', 'missing-page')")


def test_import_class_list(tmp_path):
    """Generation app: Import class list opens the dialog (columns guessed, the ID preferred, the
    label proposed), Save asks to confirm because PDFs exist, then deletes them and writes
    class_list.csv and the label; a second import replaces it."""
    from omr.examfolder import BUILD, IDENTIFIER_TEX, ExamInfo, config, init_exam
    from omr.roster import load_roster
    tex = init_exam(tmp_path, "quiz.tex", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))
    pdfs = [tmp_path / "quiz.pdf", tmp_path / "quiz_solutions.pdf", tmp_path / "export" / "quiz_copies_to_print.pdf"]
    for p in pdfs:
        p.write_bytes(b"%PDF")
    (tmp_path / "build" / "copies.csv").write_text("copy,first_name,last_name,identifier\n")
    export = tmp_path.parent / f"{tmp_path.name}-registrar.csv"   # the original export, elsewhere
    export.write_text("Course CS101\nSurname;First Name;E-mail;Student ID\n"
                      "Lopez;Ana;ana@example.edu;S261\nMarino;Bob;bob@example.edu;S262\n", encoding="utf-8")

    def field(user, kind, label):
        return next(e for e in user.find(kind=kind).elements if e.props.get("label") == label)

    def press(user, label):
        """Click the newest button with this label (a dialog's, not the page's)."""
        button = max((b for b in user.find(kind=ui.button).elements if b.props.get("label") == label),
                     key=lambda b: b.id)
        UserInteraction(user, {button}, None).click()

    def pick(user, name):
        """Choose a file in the browse dialog."""
        items = [i for i in user.find(kind=ui.item).elements
                 if any(getattr(c, "text", "") == name for c in i.descendants())]
        assert items, f"{name} not in the browse dialog"
        UserInteraction(user, set(items), None).click()

    async def scenario(user: UserInteraction):
        await user.open("/")
        await user.should_see("No class list")
        press(user, "Import class list")
        press(user, "Up")
        await user.should_see(export.name)
        pick(user, export.name)
        await user.should_see("2 students")
        assert field(user, ui.number, "Header row").value == 2
        assert field(user, ui.select, "Identifier").value == 3         # Student ID, not E-mail
        assert field(user, ui.input, "Label printed on the sheet").value == "Student ID"
        press(user, "Save")
        await user.should_see("Use this class list?")
        await user.should_see("export/quiz_copies_to_print.pdf")
        press(user, "Use")
        await user.should_see("Label on the sheet: Student ID")

    run_gui(tmp_path, scenario, GENERATE_MAIN)
    assert not any(p.exists() for p in pdfs) and not (tmp_path / "build" / "copies.csv").exists()
    assert [s.identifier for s in load_roster(tmp_path / "class_list.csv")] == ["S261", "S262"]
    assert (tmp_path / BUILD / IDENTIFIER_TEX).read_text() == "\\renewcommand{\\idlabel}{Student ID}\n"
    assert config(tmp_path)["id_label"] == "Student ID" and config(tmp_path)["roster"] == "class_list.csv"
    assert not list(tmp_path.glob("*registrar*"))                 # the original is not copied

    async def replace(user: UserInteraction):
        await user.open("/")
        press(user, "Import class list")
        press(user, "Up")
        await user.should_see(export.name)
        pick(user, export.name)
        await user.should_see("2 students")
        field(user, ui.select, "Identifier").value = 2                # the email instead
        assert field(user, ui.input, "Label printed on the sheet").value == "Email"
        press(user, "Save")
        await user.should_see("Replace the class list?")              # no PDF left, still confirmed
        press(user, "Replace")
        await user.should_see("Label on the sheet: Email")

    run_gui(tmp_path, replace, GENERATE_MAIN)
    assert load_roster(tmp_path / "class_list.csv")[0].identifier == "ana@example.edu"
    assert config(tmp_path)["id_label"] == "Email"
    tex.with_suffix(".pdf").write_bytes(b"%PDF")

    async def remove(user: UserInteraction):
        await user.open("/")
        press(user, "No class list")
        await user.should_see("Replace the class list?")
        press(user, "Replace")
        await user.should_see('the sheet asks for the "Student ID or email"')

    run_gui(tmp_path, remove, GENERATE_MAIN)
    assert not (tmp_path / "class_list.csv").exists() and not (tmp_path / BUILD / IDENTIFIER_TEX).exists()
    assert not tex.with_suffix(".pdf").exists() and "id_label" not in config(tmp_path)


def test_class_list_for_read(tmp_path):
    """Correction app: Read uses the class list the copies were printed with (the snapshot's),
    unless another one in the folder was chosen."""
    from omr import snapshot
    from omr.examfolder import config, save_config
    from omr.gui.scanread import class_lists, read_class_list
    from omr.layout import load_layout
    from omr.roster import Student, write_roster
    data = Path(__file__).with_name("data")
    for f in data.glob("midterm_CP1-Fall2026.*"):
        shutil.copy(f, tmp_path)
    tex = tmp_path / "midterm_CP1-Fall2026.tex"
    own = tmp_path / "class_list.csv"
    write_roster([Student("Ana", "Lopez", "S261", 2)], own)
    save_config(tmp_path, {"roster": own.name})
    assert read_class_list(tmp_path) == own                       # no snapshot: the folder's
    snapshot.make(tmp_path, tex, load_layout(tex.with_suffix(".omr.csv")), tmp_path / "print.pdf", 1, 0, own)
    write_roster([Student("Ana", "Lopez", "S261", 2), Student("Bob", "Marino", "S262", 3)], own)  # changed later
    printed, folder_list = class_lists(tmp_path)
    assert printed.parent != tmp_path and folder_list == own
    assert read_class_list(tmp_path) == printed                   # as printed, by default
    save_config(tmp_path, config(tmp_path) | {"read_class_list": "folder"})
    assert read_class_list(tmp_path) == own


def test_scan_page_class_list_choice(work, tmp_path):
    """Correction app, Scan and read: the folder's class list differs from the one printed with,
    so the page asks which one Read uses; the choice goes into exam.toml."""
    from omr import snapshot
    from omr.examfolder import config, save_config
    from omr.layout import load_layout
    from omr.roster import Student, write_roster
    data = Path(__file__).with_name("data")
    for f in data.glob("midterm_CP1-Fall2026.*"):
        shutil.copy(f, tmp_path)
    tex = tmp_path / "midterm_CP1-Fall2026.tex"
    own = tmp_path / "class_list.csv"
    write_roster([Student("Ana", "Lopez", "S261", 2)], own)
    save_config(tmp_path, {"tex": tex.name, "roster": own.name})
    snapshot.make(tmp_path, tex, load_layout(tex.with_suffix(".omr.csv")), tmp_path / "print.pdf", 1, 0, own)
    write_roster([Student("Ana", "Lopez", "S261", 2), Student("Bob", "Marino", "S262", 3)], own)

    async def scenario(user: UserInteraction):
        app = sys.modules["omr.gui.scanread"].A   # the app module the page uses (reloaded per session)
        saved = app.CTX.settings.get("exam_dir")
        app.CTX.settings["exam_dir"] = str(tmp_path)          # in memory only: not saved
        try:
            await user.open("/scan")
            # card 4 comes after card 3, which is filled in a thread
            await user.should_see("differs from the one the copies were printed with", retries=100)
            radio = user.find(kind=ui.radio).elements.pop()
            assert radio.value == "printed"
            radio.set_value("folder")
            await asyncio.sleep(0.2)
        finally:
            app.CTX.settings["exam_dir"] = saved

    run_gui(work, scenario)
    assert config(tmp_path)["read_class_list"] == "folder"
