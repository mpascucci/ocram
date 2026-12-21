"""GUI flows with NiceGUI's simulated user (no browser): identification, grading
clicks, comments, export. Uses the part 3 scenario (fake model)."""

import asyncio
import csv
import logging
import os
import shutil
import sys
from pathlib import Path

import pytest
from nicegui import ui
from nicegui.events import GenericEventArguments
from nicegui.testing.user_interaction import UserInteraction
from nicegui.testing.user_simulation import user_simulation

from ocram import grading as g, stats
from ocram.store import Store
from test_part3 import read_run  # noqa: F401  (module fixture: scan + read)

GUI_MAIN = Path(__file__).with_name("gui_main.py")

@pytest.fixture(scope="module")
def work(read_run, tmp_path_factory):
    """A copy of the scenario's work folder, so the GUI can change it freely, in an exam folder
    with its snapshot (the correction side reads only from it)."""
    from test_snapshot import exam_folder, make
    _, src, *_ = read_run
    folder = exam_folder(tmp_path_factory.mktemp("gui"))
    make(folder)
    dst = folder / "build" / "read"
    shutil.copytree(src, dst)
    return dst


def confirm_students(folder: Path) -> None:
    """Every sheet with a proposed student confirmed (Grading stays closed until then)."""
    s = Store(folder)
    for r in s.db.execute("SELECT copy, identifier FROM sheets WHERE status = 'proposed'").fetchall():
        if r["identifier"]:
            g.confirm_student(s, r["copy"], r["identifier"])
    s.close()


def copy_exam(work: Path, dest: Path) -> Path:
    """A copy of the exam folder of `work` (its snapshot too) in `dest`; returns its work folder,
    with the students confirmed, so that a test grading it doesn't depend on test_confirm_clear_proposals
    having run before."""
    shutil.copytree(work.parent.parent, dest, dirs_exist_ok=True)
    folder = dest / "build" / "read"
    confirm_students(folder)
    return folder


class _Errors(logging.Handler):
    def __init__(self):
        super().__init__(logging.ERROR)
        self.records: list[str] = []

    def emit(self, record):
        self.records.append(self.format(record))


def run_gui(work: Path, scenario, expected_errors: int = 0) -> None:
    """Run a simulated user session; fail on any error logged by the app (event
    handler exceptions are logged, not raised)."""
    errors = _Errors()
    logging.getLogger().addHandler(errors)
    # NiceGUI drops the page modules and their parents (ocram, ocram.gui) from sys.modules at the
    # end: put back those loaded before, or later imports of ocram.gui.* fail
    loaded = {k: m for k, m in sys.modules.items() if k == "ocram" or k.startswith("ocram.")}

    async def main():
        os.environ["OCRAM_GUI_TEST_WORK"] = str(work)
        async with user_simulation(main_file=GUI_MAIN) as user:
            await scenario(user)
    try:
        asyncio.run(main())
    finally:
        logging.getLogger().removeHandler(errors)
        for k, m in loaded.items():
            sys.modules.setdefault(k, m)
    assert len(errors.records) == expected_errors, "\n".join(errors.records)


def query(work, sql, *args):
    s = Store(work)
    try:
        return [dict(r) for r in s.db.execute(sql, args)]
    finally:
        s.close()


def test_pages_open(work):
    async def scenario(user):
        await user.open("/overview")
        await user.should_see("Local model")
        await user.should_see("Q10")
        await user.open("/flags")
        await user.should_see("possible problems with the scanned pages")
        user.find(marker="update-flags").click()     # the flags checked again
        await user.should_see("Flags updated")
        await user.open("/grade?item=10")          # students not confirmed yet: grading waits
        await user.should_see("Confirm every student first")
        await user.open("/scan")                     # no working folder chosen in the test settings
        await user.should_see("How to scan")
        await user.should_see("Choose the working folder to continue.")
    run_gui(work, scenario)


def test_home_and_shared_working_folder(tmp_path):
    """The home screen leads to the three sections; the working folder chosen for generation
    is the one of correction too."""
    async def scenario(user: UserInteraction):
        await user.open("/")
        await user.should_see("Create an exam")
        await user.should_see("Grade an exam")
        await user.should_see("Printer and scanner calibration")
        user.find(kind=ui.button, content="Create").click()
        await user.should_see("Exam Creation")
        await user.should_see("Initialize")
        await user.open("/scan")
        await user.should_see("Working folder:")      # the folder line: chosen, the same as generation's
        await user.should_see(tmp_path.name)
        await user.open("/")
        await user.should_see(kind=ui.button, content="Calibrate")   # calibration: in the home card
    run_gui(tmp_path, scenario)


def test_settings(work):
    from ocram.gui import settings

    async def scenario(user):
        await user.open("/settings")
        await user.should_see("Answer transcription")
        await user.should_see("Student identification")
        timeouts = sorted((n for n in user.find(ui.number).elements if n.props.get("label") == "Timeout"),
                          key=lambda e: e.id)
        assert [t.value for t in timeouts] == [10, 10]   # transcription, comments (identification has its own)
        timeouts[1].set_value(25)                    # comment timeout
        (variety,) = user.find(ui.slider).elements   # comment variety: the model's temperature
        assert variety.value == 0.7
        variety.set_value(0.4)
        auto = user.find(marker="transcribe-auto-timeout").elements.pop()   # the batch's automatic timeout: on
        assert auto.value is True
        auto.set_value(False)
        language = user.find(marker="transcribe-language").elements.pop()   # the language of the answers: English
        assert language.value == "English" and "Italian" in language.options
        language.set_value("Italian")
        assert settings.load()["transcribe_language"] == "Italian"           # saved in the user settings
        # the comment group's controls are greyed out while the AI comment tools are off, and come back with them
        tools = user.find(marker="ai-comment-tools").elements.pop()   # (the tests' settings file has them on)
        assert tools.value is True and timeouts[1].enabled and variety.enabled
        tools.set_value(False)
        assert not timeouts[1].enabled and not variety.enabled and timeouts[0].enabled   # transcription: not affected
        tools.set_value(True)                                        # and enabled again, without reloading the page
        assert timeouts[1].enabled and variety.enabled
    run_gui(work, scenario)
    saved = settings.load()
    assert saved["comment_timeout"] == 25 and saved["comment_model"] == "qwen2.5-coder:3b"
    assert saved["comment_variety"] == 0.4 and saved["transcribe_auto_timeout"] is False
    saved["comment_timeout"] = settings.DEFAULTS["comment_timeout"]
    saved["comment_variety"] = settings.DEFAULTS["comment_variety"]
    saved["transcribe_auto_timeout"] = settings.DEFAULTS["transcribe_auto_timeout"]
    saved["transcribe_language"] = settings.DEFAULTS["transcribe_language"]
    settings.save(saved)


def test_settings_tablet_switch(work):
    """The Tablet tab: the switch is off by default, is saved as the user's choice, and says the app must be
    restarted since it listens (or not) from its start."""
    from ocram.gui import settings, tablet

    seen = {}

    async def scenario(user):
        await user.open("/settings")
        tablet.STATE.__init__()                         # this session started without the network
        await user.open("/settings")
        switch = user.find(marker="tablet-grading").elements.pop()
        assert switch.value is False
        await user.should_not_see(marker="tablet-restart-note")   # the switch matches how the app started
        switch.set_value(True)
        seen["on"] = settings.load()["tablet_grading"]
        await user.should_see("Takes effect when OCRam is restarted")
        switch.set_value(False)
        seen["off"] = settings.load()["tablet_grading"]
        await user.should_not_see(marker="tablet-restart-note")
    try:
        run_gui(work, scenario)
    finally:
        saved = settings.load()
        saved["tablet_grading"] = False
        settings.save(saved)
    assert seen == {"on": True, "off": False}


def test_settings_dark_theme_on_and_off(work):
    """The Dark theme switch: on, then off again: the setting, what the next page loads (the theme's style
    sheet and script, NiceGUI's own dark flag) all follow."""
    from nicegui import app
    from ocram.gui import settings, theme

    seen = {}

    async def scenario(user):
        await user.open("/settings")
        switch = user.find(marker="dark-theme").elements.pop()
        assert switch.value is False
        switch.set_value(True)   # (the reload of the page is not simulated: the tab is remembered for the next load)
        seen["on"] = (settings.load()["dark_theme"], theme.dark_theme(), app.config.dark,
                      "omr-light" in theme.theme_js() and "const dark = true" in theme.theme_js())
        await user.open("/settings")   # the page the switch reloaded: it opens on the tab the switch is on
        (panels,) = user.find(ui.tab_panels).elements
        assert panels.value.props["name"] == "GUI settings"
        switch = user.find(marker="dark-theme").elements.pop()
        assert switch.value is True
        switch.set_value(False)
        seen["off"] = (settings.load()["dark_theme"], theme.dark_theme(), app.config.dark,
                       "const dark = false" in theme.theme_js(), "body:not(.omr-light)" in theme.theme_css())
    try:
        run_gui(work, scenario)
    finally:
        saved = settings.load()
        saved["dark_theme"] = False
        settings.save(saved)
    assert seen["on"] == (True, True, True, True)
    assert seen["off"] == (False, False, False, True, False)


def test_settings_update_check(work, monkeypatch):
    """Settings, Install and update: opening the page makes no request; the button does, and shows a newer
    release with its command, or why the check failed (the network is never touched: the check is faked)."""
    from ocram import updates

    calls = []
    answers = [updates.UpdateCheck("0.1.0", "0.2.0", f"{updates.RELEASES_URL}/tag/v0.2.0"),
               updates.UpdateCheck("0.2.0", "0.2.0", f"{updates.RELEASES_URL}/tag/v0.2.0"),
               updates.UpdateError("Could not reach GitHub. Are you online?")]

    def fake_check():
        calls.append(1)
        answer = answers[len(calls) - 1]
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(updates, "check", fake_check)

    async def scenario(user):
        await user.open("/settings")
        assert calls == []                                        # nothing at startup
        button = user.find(marker="updates-check")
        button.click()
        await user.should_see("0.2.0 is available (you have 0.1.0).")
        await user.should_see(marker="updates-command")           # the installer's command, to copy
        button.click()
        await user.should_see("You have the latest version.")
        await user.should_not_see("is available")
        button.click()
        await user.should_see("Could not reach GitHub. Are you online?")
        assert len(calls) == 3
        user.find(marker="shortcuts-make")                        # Shortcuts moved here from GUI settings
    run_gui(work, scenario)


def test_loose_numbers_info_dialog(work):
    """The (i) next to the loose-match switch opens the table of cases."""
    async def scenario(user):
        await user.open("/settings")
        user.find(marker="loose-numbers-info").click()
        await user.should_see("which answers match")
        await user.should_see("Never matches")
        assert len(user.find(ui.table).elements) == 3
    run_gui(work, scenario)


def test_calibration(work, tmp_path):
    from ocram import printconfig
    from test_calibration import fake_scan
    scan = tmp_path / "calibration-scan.pdf"
    fake_scan(scan, broken={"libertinus"})
    printconfig.path().unlink(missing_ok=True)

    async def scenario(user):
        await user.open("/")
        await user.should_see("Not calibrated yet")
        await user.should_see("Printer and scanner calibration")
        user.find(kind=ui.button, content="Calibrate").click()
        await user.should_see("the names of the printer and scanner")
        inputs = {e.props.get("label"): e for e in user.find(ui.input).elements}
        inputs["Printer"].set_value("Office printer")
        for step in ("name", "print", "fill", "scan"):
            user.find(marker=f"next-{step}").click()
        inputs["Scan file (PDF or image)"].set_value(str(scan))
        user.find(kind=ui.button, content="Read the scan").click()
        await user.should_see("Proposed font:", retries=300)      # the scan is read in a thread
        await user.should_see("not printed correctly: Libertinus (regular, bold)")   # the results dialog
        user.find(kind=ui.button, content="Save these print settings").click()
        await asyncio.sleep(0.5)
    run_gui(work, scenario)
    cfg = printconfig.load()
    assert cfg is not None and cfg.printer == "Office printer" and cfg.scan == str(scan)
    assert (cfg.font, cfg.embedding) == ("newcm", "as-built")   # the first font that printed as built
    printconfig.path().unlink()


def test_benchmark_results(work):
    """The latest benchmark, saved with the print settings: a dialog from the Calibration card."""
    from dataclasses import replace
    from ocram import printconfig
    rows = [{"model": "m1", "task": "capitals", "error": 0.02, "seconds": 6.0, "text": "MARY ANNE | O'CONNOR"},
            {"model": "m1", "task": "cursive", "error": 0.1, "seconds": 4.0, "text": "this software"}]
    old = printconfig.load()
    printconfig.save(replace(old or printconfig.PrintConfig(), benchmark=rows))

    async def scenario(user):
        await user.open("/")
        user.find(kind=ui.button, content="Last Handwriting benchmark").click()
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


def test_ident_blank_not_assigned(work):
    """The switch above Confirm marks a sheet unassigned: it is settled, shown on one line, and Undo undoes it."""
    before = query(work, "SELECT copy, status, identifier FROM sheets WHERE copy = (SELECT MAX(copy) FROM sheets)")

    async def scenario(user):
        await user.open("/ident")
        await user.should_see("Blank / not assigned")
        s = Store(work)
        g.assign_none(s, s.copies()[-1])   # what Confirm does with the switch on (backend: test_part4)
        s.close()
        await user.open("/ident")
        await user.should_see("Blank / not assigned (left out)")
    run_gui(work, scenario)
    unassigned = [r["copy"] for r in query(work, "SELECT copy FROM sheets WHERE status = 'unassigned'")]
    assert unassigned
    s = Store(work)   # the working folder is shared by the tests: put the sheet back as it was
    with s.db:
        for row in before:
            s.db.execute("UPDATE sheets SET status = ?, identifier = ? WHERE copy = ?",
                         (row["status"], row["identifier"], row["copy"]))
    s.close()


def test_confirm_clear_proposals(work):
    async def scenario(user):
        await user.open("/ident")
        await user.should_see("Copy 1")
        await user.should_see("Perfect match (")
        (stars,) = user.find(marker="match-stars-1").elements   # copy 1 written exactly: 5 stars
        assert stars.value == 5
        user.find(kind=ui.button, content="Confirm all").click()
        await asyncio.sleep(0.3)
        await user.should_see(marker="match-stars-1")   # the confirmed lines show their match too
        # one sheet back to proposed: its list must not offer the students confirmed on the others
        s = Store(work)
        g.unconfirm_student(s, 1)
        s.close()
        taken = {r["identifier"] for r in query(work, "SELECT identifier FROM sheets WHERE status = 'confirmed'")}
        assert taken
        await user.open("/ident")
        for select in user.find(ui.select).elements:   # the sheets still to confirm
            assert not taken & set(select.options), select.options
        s = Store(work)
        g.confirm_student(s, 1, query(work, "SELECT identifier FROM sheets WHERE copy = 1")[0]["identifier"])
        s.close()
    run_gui(work, scenario)
    from ocram.ident import is_perfect
    rows = query(work, "SELECT * FROM sheets")
    assert all(r["status"] == ("confirmed" if is_perfect(r) else "proposed") for r in rows)   # Confirm all: perfect only
    assert any(r["status"] == "confirmed" for r in rows)
    # the later tests grade this folder: every student confirmed (the good and unclear matches by hand)
    confirm_students(work)


def test_late_student_added_in_identification(work, tmp_path):
    """"Add a student for a late exam": from the class list picked into the fields, or typed in; with a copy
    already printed nothing is made, and the student stays among the extra students (a chip)."""
    late = copy_exam(work, tmp_path)

    async def scenario(user):
        await user.open("/ident")
        user.find(marker="late-student").click()
        await user.should_see("Add a student for a late exam")
        (pick,) = user.find(marker="late-pick").elements   # not offered: the students with a confirmed copy
        taken = {r["identifier"] for r in query(late, "SELECT identifier FROM sheets WHERE status = 'confirmed'")}
        assert taken and not taken & set(pick.options) and pick.options
        (first,) = user.find(marker="late-first_name").elements
        (last,) = user.find(marker="late-last_name").elements
        (ident,) = user.find(marker="late-identifier").elements
        first.set_value("Grace")
        last.set_value("Hopper")
        ident.set_value("grace@x.org")
        user.find(marker="late-add").click()
        await asyncio.sleep(0.3)
        await user.should_see(marker="late-grace@x.org")   # at once, without reopening the page
    run_gui(late, scenario)
    assert [r["identifier"] for r in query(late, "SELECT identifier FROM extra_students")] == ["grace@x.org"]
    assert query(late, "SELECT row FROM students WHERE identifier = 'grace@x.org'")[0]["row"] is None


def test_late_student_existing_or_new_copy(work, tmp_path):
    """A student not in the class list: two choices only. "Use an existing copy not used yet" (only when a printed
    copy has no scan; the lowest number first) records the copy for them; without one, only "new copy"."""
    late = copy_exam(work, tmp_path)

    async def scenario(user):
        await user.open("/ident")
        user.find(marker="late-student").click()
        await user.should_see("Add a student for a late exam")
        (choice,) = user.find(marker="late-choice").elements
        assert list(choice.options) == ["new"] and choice.value == "new"   # every printed copy is scanned
        user.find(marker="late-add").click()   # nothing typed: refused
        await asyncio.sleep(0.2)
    run_gui(late, scenario)
    s = Store(late)   # copy 3 never scanned: unused
    with s.db:
        s.db.execute("DELETE FROM pages WHERE copy = 3")
        s.db.execute("DELETE FROM sheets WHERE copy = 3")
    s.close()

    async def scenario2(user):
        await user.open("/ident")
        user.find(marker="late-student").click()
        await user.should_see("Add a student for a late exam")
        (choice,) = user.find(marker="late-choice").elements
        (existing,) = user.find(marker="late-existing").elements
        assert list(choice.options) == ["existing", "new"] and choice.value == "existing"
        assert existing.value == 3 and "Copy 3" in existing.options[3]   # the lowest unused number
        for marker, text in (("late-first_name", "Grace"), ("late-last_name", "Hopper"),
                             ("late-identifier", "grace@x.org")):
            user.find(marker=marker).elements.pop().set_value(text)
        user.find(marker="late-add").click()
        await asyncio.sleep(0.3)
    run_gui(late, scenario2)
    assert [(r["identifier"], r["copy"]) for r in query(late, "SELECT * FROM extra_students")] == [("grace@x.org", 3)]


def test_late_student_new_copy_is_announced_with_its_pdf(work, tmp_path):
    """"Make a new copy": a dialog says the copy was created, with a button to open its PDF."""
    late = copy_exam(work, tmp_path)

    async def scenario(user):
        await user.open("/ident")
        user.find(marker="late-student").click()
        await user.should_see("Add a student for a late exam")
        for marker, text in (("late-first_name", "Grace"), ("late-last_name", "Hopper"),
                             ("late-identifier", "grace@x.org")):
            user.find(marker=marker).elements.pop().set_value(text)
        (choice,) = user.find(marker="late-choice").elements
        choice.set_value("new")
        user.find(marker="late-add").click()
        from ocram.gui.common import STEP
        for _ in range(240):
            await asyncio.sleep(0.5)
            if not STEP["running"] and STEP["name"] == "New copy":
                break
        assert not STEP["error"], STEP["error"]
        await user.should_see("New copy created")
        await user.should_see("A new copy (copy 4) was created for Grace Hopper.")
        await user.should_see(marker="late-new-open")
    run_gui(late, scenario)
    assert [(r["identifier"], r["copy"]) for r in query(late, "SELECT * FROM extra_students")] == [("grace@x.org", 4)]


def test_late_student_with_a_printed_copy_only_gets_the_reprint(work, tmp_path):
    """A student picked from the class list who was printed with their name: the dialog says so and offers the
    PDF of that copy, nothing else (no fields, no choices, no Add)."""
    late = copy_exam(work, tmp_path)

    async def scenario(user):
        await user.open("/ident")
        user.find(marker="late-student").click()
        await user.should_see("Add a student for a late exam")
        (pick,) = user.find(marker="late-pick").elements
        identifier = next(iter(pick.options))
        (late / "exam").mkdir(exist_ok=True)
        (late / "exam" / "copies.csv").write_text(f"copy,first_name,last_name,identifier\n9,A,B,{identifier}\n",
                                                  encoding="utf-8")
        pick.set_value(identifier)
        await user.should_see("A copy was created for this student (copy 9).")
        await user.should_see(marker="late-open-copy")
        await user.should_not_see(marker="late-add")
        await user.should_not_see(marker="late-choice")
        await user.should_see(marker="late-use-empty")   # only here: an empty copy for a student with a printed copy
        pick.set_value(None)   # cleared: the usual dialog again, and the fields empty
        await user.should_see(marker="late-add")
        assert all(user.find(marker=f"late-{f}").elements.pop().value == ""
                   for f in ("first_name", "last_name", "identifier"))
        await user.should_not_see(marker="late-use-empty")
        pick.set_value(identifier)
        user.find(marker="late-use-empty").click()
        from ocram.gui.common import STEP
        for _ in range(240):   # the empty copy is read at once (no model): wait for it
            await asyncio.sleep(0.5)
            if not STEP["running"] and STEP["name"] == "Empty copy":
                break
        assert not STEP["error"], STEP["error"]
        await user.should_see("Added later (1)")   # its copy was read and confirmed for the student
        await user.should_not_see(marker=f"late-{identifier}")   # the badge goes: the copy's card takes its place
    run_gui(late, scenario)
    (row,) = query(late, "SELECT * FROM extra_students")
    assert row["copy"] and row["added_sha"]
    assert (late.parent.parent / "scans" / f"added_copy_{row['copy']}.pdf").exists()
    pages = query(late, f"SELECT page FROM pages WHERE copy = {row['copy']}")
    assert len(pages) == 7   # the exam's pages (the test exam has seven)
    (sheet,) = query(late, f"SELECT * FROM sheets WHERE copy = {row['copy']}")
    assert (sheet["identifier"], sheet["status"]) == (row["identifier"], "confirmed")


def test_added_later_group_after_the_confirmed(work, tmp_path):
    """The copy of a student added for a late exam (their empty or new copy, scanned) is listed in its own group
    after the confirmed ones, not among them."""
    late = copy_exam(work, tmp_path)
    s = Store(late)
    copy = s.copies()[0]
    who = g.sheet(s, copy)["identifier"]
    with s.db:
        s.db.execute("INSERT INTO extra_students (identifier, first_name, last_name, copy) VALUES (?, 'A', 'B', ?)",
                     (who, copy))
    n_confirmed = s.db.execute("SELECT COUNT(*) FROM sheets WHERE status = 'confirmed'").fetchone()[0]
    s.close()

    async def scenario(user):
        await user.open("/ident")
        user.find(kind=ui.toggle).elements.pop().set_value("all")
        await asyncio.sleep(0.3)
        await user.should_see("Added later (1)")
        await user.should_see(f"Confirmed ({n_confirmed - 1})")
    run_gui(late, scenario)


def test_students_without_a_scanned_copy(work, tmp_path):
    """The class list's students with no scanned copy: a card each at the end of the page. Absent puts them at 0%
    on a copy (here the unused copy 3) and keeps them in the list to undo; Make a copy opens the late-student
    dialog with the student picked and nothing editable."""
    late = copy_exam(work, tmp_path)
    s = Store(late)   # copy 3 never scanned: its student has no copy
    who = g.sheet(s, 3)["identifier"]
    with s.db:
        s.db.execute("DELETE FROM pages WHERE copy = 3")
        s.db.execute("DELETE FROM sheets WHERE copy = 3")
    s.close()

    async def scenario(user):
        await user.open("/ident")
        await user.should_see(marker="without-scan")
        user.find(marker=f"absent-noscan-{who}").elements.pop().set_value(True)
        await asyncio.sleep(0.3)
        await user.should_see("absent · copy 3")   # still listed, to undo
        assert [r["copy"] for r in query(late, "SELECT copy FROM absent_sheets")] == [3]
        from ocram.gui import scanread   # the Process panel counts the scanned copies only: not "-1 to confirm"
        ident = {r[1]: r for r in scanread.process(tmp_path)}["Identified"]
        assert ident[2] == "done" and ident[3] == "2 / 2 confirmed\n1 absent", ident
        user.find(marker=f"absent-noscan-{who}").elements.pop().set_value(False)
        await asyncio.sleep(0.3)
        assert not query(late, "SELECT * FROM sheets WHERE copy = 3")
        user.find(marker=f"make-copy-{who}").click()
        await user.should_see("Add a student for a late exam")
        (pick,) = user.find(marker="late-pick").elements
        assert pick.value == who and not pick.enabled
        assert all(not user.find(marker=f"late-{f}").elements.pop().enabled
                   for f in ("first_name", "last_name", "identifier"))
    run_gui(late, scenario)


def test_typed_students_without_class_list(work, tmp_path):
    """No class list: the Identification tab has fields filled with the model's reading; a
    student is confirmed with or without an ID."""
    typed = copy_exam(work, tmp_path)
    s = Store(typed)
    with s.db:
        s.db.execute("DELETE FROM students")
        s.db.execute("UPDATE sheets SET identifier = NULL, status = 'proposed'")
    s.close()

    def fields(user):
        return sorted((e for e in user.find(ui.input).elements
                       if e.props.get("label") in ("First name", "Last name", "ID (optional)")), key=lambda e: e.id)

    async def scenario(user):
        await user.open("/ident")
        await user.should_see("No class list: type each student's name")
        await user.should_see("Copy 1")
        first, last, identifier = fields(user)[:3]   # copy 1, filled with what the model read
        assert (first.value, last.value) == ("ANA", "LOPEZ") and identifier.value
        first.set_value("Ana")
        identifier.set_value("")                     # no ID written: allowed without a class list
        buttons = sorted((b for b in user.find(kind=ui.button).elements if b.props.get("label") == "Confirm"),
                         key=lambda b: b.id)
        UserInteraction(user, {buttons[0]}, None).click()
        await asyncio.sleep(0.2)

    run_gui(typed, scenario)
    (row,) = query(typed, "SELECT s.status, s.identifier, st.first_name FROM sheets s JOIN students st "
                          "ON st.identifier = s.identifier WHERE copy = 1")
    assert (row["status"], row["identifier"], row["first_name"]) == ("confirmed", "copy:1", "Ana")


def test_grading_clicks(work, tmp_path):
    work = copy_exam(work, tmp_path)   # its own copy, students confirmed: doesn't depend on the order of the tests

    async def scenario(user):
        await user.open("/grade?item=2&copy=2")
        await user.should_see("Copy 2")
        # Q2 is a fill the gaps of 8 gaps: one image, its whole text block, the gaps listed beside
        # their solutions; a click anywhere on it (image pixels) with the default X tool
        images = sorted(user.find(ui.interactive_image).elements, key=lambda e: e.id)
        assert len(images) == 1
        await user.should_see(marker="gap-list")
        await user.should_see(marker="gap-8")
        await user.should_see(marker="solution-line")   # the card folded: the solution on one line
        line = user.find(marker="solution-line").elements.pop().content   # ui.html: formulas as MathML
        assert line and "\n" not in line
        question = user.find(marker="question-line").elements.pop().content   # the question above it: title in bold
        assert question and "\n" not in question and "<b>" in question
        await user.should_see("expression, float")   # gap 1's solution, beside its transcription
        UserInteraction(user, {images[0]}, None).trigger("mouse", {"type": "click", "image_x": 300, "image_y": 60})
        await user.should_see("1 / 8 errors")         # the X counts as one error
        await user.should_see("Open the whole copy")
        user.find(marker="shortcuts").click()              # the keyboard button
        await user.should_see("Keyboard shortcuts")
        await user.should_see("next question")
        UserInteraction(user, set(user.find(ui.keyboard).elements), None).trigger(
            "key", {"action": "keydown", "repeat": False, "altKey": False, "ctrlKey": False, "metaKey": False,
                    "shiftKey": False, "key": "e", "code": "KeyE", "location": 0})
        assert user.find(ui.toggle).elements.pop().value == "X"   # shortcuts off while the list is shown
        user.find(kind=ui.button, content="Close").click()
        user.find(marker="confirm").click()   # the next answer opens (footer setting)
        await user.should_see("Copy 3", retries=30)        # after a short pause showing Confirm filled
    run_gui(work, scenario)
    marks = query(work, "SELECT * FROM marks WHERE copy = 2 AND question = '2' AND source = 'manual'")
    assert len(marks) == 1 and marks[0]["kind"] == "X"
    assert query(work, "SELECT * FROM answers_done WHERE copy = 2 AND question = '2'")


def test_grading_statistics_recorded(work, tmp_path):
    """The exam's statistics switch on: the pages shown and the grading actions are recorded with
    their page and device (ocram/stats.py); the answer shown first, then its mark and Confirm."""
    folder = copy_exam(work, tmp_path)
    store = Store(folder)
    with store.db:   # nothing confirmed or marked by hand yet (test_grading_clicks did both on copy 2)
        store.db.execute("DELETE FROM answers_done")
        store.db.execute("DELETE FROM marks WHERE source = 'manual'")
    store.close()
    stats.set_on(tmp_path, True)

    async def scenario(user):
        await user.open("/flags")
        await user.should_see("possible problems with the scanned pages")
        await user.open("/grade?item=2&copy=2")
        await user.should_see("Copy 2")
        image = sorted(user.find(ui.interactive_image).elements, key=lambda e: e.id)[0]
        UserInteraction(user, {image}, None).trigger("mouse", {"type": "click", "image_x": 300, "image_y": 60})
        await user.should_see("1 / 8 errors")         # redrawn after the mark
        user.find(marker="confirm").click()
        await user.should_see("Copy 3", retries=30)   # the next answer opens
    run_gui(folder, scenario)
    rows = query(folder, "SELECT device, page, kind, copy, question FROM events ORDER BY id")
    seen = [(r["page"], r["kind"], r["copy"]) for r in rows]
    assert seen[0] == ("flags", "shown", None)
    assert seen.index(("grading", "shown", 2)) < seen.index(("grading", "mark", 2)) \
        < seen.index(("grading", "done", 2)) < seen.index(("grading", "shown", 3))
    assert {r["device"] for r in rows} == {"pc"}


KEY = {"action": "keydown", "repeat": False, "altKey": False, "ctrlKey": False, "metaKey": False,
       "shiftKey": False, "location": 0}


def test_process_new_files_counts_by_content(tmp_path):
    """The Process panel's "new files to read" follows Read: a file read before counts by its content, so a
    moved, renamed or copied one is not new; only a file with other content is."""
    from ocram.gui.scanread import new_files
    scans = tmp_path / "scans"
    scans.mkdir()
    (scans / "a.pdf").write_bytes(b"first scan")
    (scans / "b.pdf").write_bytes(b"first scan")        # a copy of a.pdf under another name
    (scans / "c.pdf").write_bytes(b"another scan")
    from ocram.scanio import sha256
    store = Store(tmp_path / "work")
    try:
        file_id = store.start_file(tmp_path / "elsewhere" / "old-name.pdf", sha256(scans / "a.pdf"))
        store.finish_file(file_id, 1)                    # read once, from a path that is not in scans/
        assert new_files(store, sorted(scans.iterdir())) == 1      # only c.pdf
        (scans / "c.pdf").write_bytes(b"first scan")
        assert new_files(store, sorted(scans.iterdir())) == 0      # the cache sees the changed file
    finally:
        store.close()


def test_statistics_pause(work, tmp_path):
    """Pause (header, statistics on): the overlay; a key resumes it without reaching Grading's
    shortcuts (c would confirm); pause and resume recorded. Off: no Pause button."""
    folder = copy_exam(work, tmp_path)
    store = Store(folder)
    with store.db:
        store.db.execute("DELETE FROM answers_done")
    store.close()

    async def off(user):
        await user.open("/grade?item=2&copy=2")
        await user.should_see("Copy 2")
        await user.should_not_see(marker="pause")
    run_gui(folder, off)

    stats.set_on(tmp_path, True)

    async def scenario(user):
        await user.open("/grade?item=2&copy=2")
        await user.should_see("Copy 2")
        user.find(marker="pause").click()
        await user.should_see("Paused")
        for keyboard in user.find(ui.keyboard).elements:   # the overlay's and Grading's: both get the key
            UserInteraction(user, {keyboard}, None).trigger("key", KEY | {"key": "c", "code": "KeyC"})
        await user.should_not_see("Paused")
        await asyncio.sleep(0.2)
    run_gui(folder, scenario)
    kinds = [r["kind"] for r in query(folder, "SELECT kind FROM events ORDER BY id")]
    assert kinds[-2:] == ["pause", "resume"] and "done" not in kinds
    assert not query(folder, "SELECT * FROM answers_done")


def test_statistics_export_and_delete(work, tmp_path):
    """Export: the statistics card (switch on), its dialog writes the CSV named from the neutral
    codes, with a student left out; Delete empties the record, the grading kept."""
    folder = copy_exam(work, tmp_path)
    stats.set_on(tmp_path, True)

    async def unfinished(user):   # answers left to grade: the export waits
        await user.open("/export")
        user.find(kind=ui.tab, content="Statistics").click()
        await user.should_see("Grading statistics")
        assert user.find(marker="statistics").elements.pop().props.get("disable")
    run_gui(folder, unfinished)
    store = Store(folder)
    for c in store.copies():   # every answer confirmed
        for it in g.items(store):
            store.db.execute("INSERT OR IGNORE INTO answers_done VALUES (?, ?, ?)", (c, it.question, it.part))
    store.db.commit()
    store.close()
    marks = query(folder, "SELECT COUNT(*) AS n FROM marks")

    async def scenario(user):
        await user.open("/export")
        user.find(kind=ui.tab, content="Statistics").click()
        await user.should_see("Grading statistics")
        table = user.find(marker="statistics-table").elements.pop()   # the figures now, before exporting
        assert any(r["measure"] == "copies_included" and r["value"] == 3 for r in table.rows)   # all three copies: nobody left out yet
        user.find(marker="statistics").click()
        await user.should_see("Export grading statistics")
        user.find(kind=ui.input, content="Course code").type("Course A")
        user.find(marker="leave-out").elements.pop().value = [1]
        user.find(marker="statistics-export").click()
        await user.should_see("Grading statistics exported")
        user.find(marker="statistics-delete-now").click()
        await user.should_see("Delete the detailed statistics?")
        (delete,) = [b for b in user.find(kind=ui.button).elements if b.props.get("label") == "Delete"]
        UserInteraction(user, {delete}, None).click()
        await asyncio.sleep(0.3)
    run_gui(folder, scenario)
    (path,) = (tmp_path / "export").glob("grading_statistics_*.csv")
    assert path.name.startswith("grading_statistics_Course-A")   # then the grader, term and exam type typed
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    assert next(r for r in rows if r["measure"] == "copies_included")["value"] == "2"
    assert not query(folder, "SELECT * FROM events") and not stats.is_on(folder)   # recording ended
    assert query(folder, "SELECT COUNT(*) AS n FROM marks") == marks


def test_grading_separate_sheet(work, tmp_path):
    """An item answered on a separate sheet: no image, no 0 points, Confirm disabled until the score is
    typed (its panel's button opens the manual score dialog); then confirmed; Compare shows no image."""
    folder = copy_exam(work, tmp_path)
    store = Store(folder)
    with store.db:
        store.db.execute("UPDATE items SET separate = 1 WHERE question = '10'")
    store.close()

    async def scenario(user):
        await user.open("/grade?item=10&copy=2")
        await user.should_see("Answered on a separate sheet")
        await user.should_see("No score yet")
        await user.should_not_see(kind=ui.interactive_image)
        await user.should_not_see(marker="zero")
        assert "disable" in user.find(marker="confirm").elements.pop().props
        user.find(kind=ui.button, content="Type the score").click()
        await user.should_see("Manual score: Q10, copy 2")
        user.find(marker="manual-slider").elements.pop().set_value(1)
        user.find(kind=ui.button, content="OK").click()
        await user.should_see("Edit the score")
        await user.should_see(marker="remove-score")
        assert "disable" not in user.find(marker="confirm").elements.pop().props
        await asyncio.sleep(0.3)   # OK confirmed it
        user.find(kind=ui.switch, content="Compare").click()
        await user.should_see(marker="compare-2")
        await user.should_not_see(marker="figure-2")
    run_gui(folder, scenario)
    assert query(folder, "SELECT score FROM manual_scores WHERE copy = 2 AND question = '10'")[0]["score"] == 1
    assert query(folder, "SELECT * FROM answers_done WHERE copy = 2 AND question = '10'")


def test_grading_manual_score(work, tmp_path):
    """The manual score button: its dialog sets the score (the lock in place of the bar, 0 points
    off), X marks are refused meanwhile; clicked again, the dialog edits it, and Remove score drops it."""
    folder = copy_exam(work, tmp_path)
    sql = "SELECT * FROM marks WHERE copy = 2 AND question = '2' AND source = 'manual'"
    before = len(query(folder, sql))

    async def scenario(user):
        await user.open("/grade?item=2&copy=2")
        await user.should_see("Copy 2")
        user.find(marker="manual").click()
        await user.should_see("Manual score: Q2, copy 2")
        user.find(marker="manual-precision").elements.pop().set_value("0.25")   # steps of 0.25
        user.find(marker="manual-slider").elements.pop().set_value(5.25)
        user.find(kind=ui.button, content="OK").click()
        await user.should_see("5.25 / 8 w.pts")
        assert "disable" in user.find(marker="zero").elements.pop().props
        image = sorted(user.find(ui.interactive_image).elements, key=lambda e: e.id)[0]
        UserInteraction(user, {image}, None).trigger("mouse", {"type": "click", "image_x": 300, "image_y": 60})
        await user.should_see("Manual score: no marks")
        user.find(marker="manual").click()                 # edited: the score given, not removed
        await user.should_see("Manual score: Q2, copy 2")
        assert user.find(marker="manual-slider").elements.pop().value == 5.25
        user.find(kind=ui.button, content="Remove score").click()   # the marks count again
        await user.should_see("errors")
    run_gui(folder, scenario)
    assert len(query(folder, sql)) == before
    assert not query(folder, "SELECT * FROM manual_scores")


def test_grading_tablet_view(work, tmp_path):
    work = copy_exam(work, tmp_path)   # its own copy, students confirmed: doesn't depend on the order of the tests
    sql = "SELECT * FROM marks WHERE copy = 2 AND question = '2' AND source = 'manual'"
    before = len(query(work, sql))

    async def scenario(user):
        await user.open("/grade?item=2&copy=2&touch=1")   # the tablet layout, previewed on the PC
        await user.should_see("Leave tablet view")
        await user.should_see("Copy 2")
        await user.should_not_see(marker="shortcuts")       # no keyboard on a tablet
        await user.should_see("Error budget")               # the item's error budget and weight: in the question card
        await user.should_not_see(marker="solution-line")   # PC only
        user.find(marker="tablet-help-button").click()      # the help: each button's icon and what it does
        await user.should_see("Stamp pen: one stroke gives a ~, two an X")
        await user.should_see("Hide the confirmed answers")
        links =[b for b in user.find(ui.button).elements if "href" in b.props]
        assert links and links[0].props["href"] == "/grade/copy/2.pdf"   # the whole copy, as on the PC
        set_tool(user, "X")                                 # the tablet opens with the Stamp pen
        click_image(user, 500, 60)                          # a tap places a mark as a click does
        user.find(kind=ui.button, content="Leave tablet view").click()
        await user.should_see(marker="shortcuts")
    run_gui(work, scenario)
    assert len(query(work, sql)) == before + 1


def test_drag_places_a_mark_with_a_segment(work, tmp_path):
    """A drag with the X tool (the page's script sends it as omr_drag): one mark before the segment's start; a
    click is a plain mark. The image is not rebuilt by a mark (its overlay is drawn again in place: no flicker)."""
    work = copy_exam(work, tmp_path)   # its own copy, students confirmed
    sql ="SELECT x, x1, y1, x2, y2 FROM marks WHERE copy = 2 AND question = '2' AND source = 'manual'"
    before = len(query(work, sql))

    async def scenario(user):
        await user.open("/grade?item=2&copy=2")
        set_tool(user, "X")
        image = sorted(user.find(ui.interactive_image).elements, key=lambda e: e.id)[0]
        layout = user.client.layout
        with layout:   # what the page's script sends for a drag (ghost_script, emitEvent('omr_drag'))
            for listener in [v for v in layout._event_listeners.values() if v.type == "omr_drag"]:
                listener.handler(GenericEventArguments(sender=layout, client=user.client, args={
                    "key": int(image.props["data-stamp"]), "x0": 0.2, "y0": 0.5, "x1": 0.4, "y1": 0.5}))
        assert sorted(user.find(ui.interactive_image).elements, key=lambda e: e.id)[0] is image   # not rebuilt
        assert "<line" in image.content   # the dashed segment, drawn on it in place
        click_image(user, 300, 60)
    run_gui(work, scenario)
    rows = query(work, sql)
    assert len(rows) == before + 2, rows   # the drag, then the plain click
    assert rows[-2]["x1"] is not None and rows[-1]["x1"] is None, rows[-3:]
    assert rows[-2]["x"] < min(rows[-2]["x1"], rows[-2]["x2"]), rows[-2:]   # dragged rightwards: the mark at its start


def test_manual_score_keys(work, tmp_path):
    """The manual score dialog from the keyboard: a digit or "." types the score (not held to the step, at most the
    weight), the arrows move it by a step, Home and End, Enter saves; the page's shortcuts are off meanwhile."""
    work = copy_exam(work, tmp_path)
    sql = "SELECT score FROM manual_scores WHERE copy = 2 AND question = '2'"

    def press(user, *keys):
        for key in keys:
            for keyboard in sorted(user.find(ui.keyboard).elements, key=lambda e: e.id):   # the page's first
                UserInteraction(user, {keyboard}, None).trigger("key", KEY | {"key": key, "code": key})

    async def scenario(user):
        await user.open("/grade?item=2&copy=2")
        press(user, "d")
        await user.should_see("Manual score: Q2, copy 2")
        press(user, "x")   # the page's shortcuts: off
        press(user, "9")   # over the weight (8): refused
        await user.should_see("At most 8 points")
        press(user, "2")
        await asyncio.sleep(0.1)
        cursor = user.find(marker="manual-cursor").elements.pop()
        assert cursor.visible
        await asyncio.sleep(1.2)   # the typing ends: the next digit starts a new score
        assert not cursor.visible
        press(user, "5", ".", "3", "Backspace", "7", "Enter")
        await user.should_see("5.70 / 8 w.pts")
        await asyncio.sleep(1.0)
        assert query(work, "SELECT * FROM answers_done WHERE copy = 2 AND question = '2'")   # OK confirms
        await user.open("/grade?item=2&copy=2")   # (OK confirmed it and may have moved on)
        press(user, "d")   # the dialog again, on the score given
        await user.should_see("Manual score: Q2, copy 2")
        press(user, "Home", "ArrowRight", "ArrowRight", "ArrowLeft", "Enter")
        await asyncio.sleep(0.3)
    run_gui(work, scenario)
    (row,) = query(work, sql)
    assert row["score"] in (0.25, 0.5, 1.0), row["score"]   # one step of the precision


def test_finger_is_no_tool(work):
    """The finger button (right of Erase): a tap on the answer does nothing, no mark is placed."""
    sql = "SELECT * FROM marks WHERE copy = 2 AND question = '2' AND source = 'manual'"
    before = len(query(work, sql))

    async def scenario(user):
        await user.open("/grade?item=2&copy=2")
        set_tool(user, "finger")
        click_image(user, 500, 60)
        set_tool(user, "X")
        click_image(user, 520, 60)                              # the X tool again places one
    run_gui(work, scenario)
    assert len(query(work, sql)) == before + 1


def test_swipe_help_dialog(work):
    """Grading on a tablet explains the swipes; unticking "again" turns the dialog off for good."""
    from ocram.gui import settings

    async def scenario(user):
        await user.open("/grade?item=2&copy=2&touch=1")
        await user.should_see("Swipe with two fingers")
        user.find(kind=ui.checkbox, content="Display this message again in the future").click()
        user.find(kind=ui.button, content="Got it").click()
        assert settings.load()["swipe_help"] is False
        await user.open("/grade?item=2&copy=2&touch=1")
        await user.should_not_see("Swipe with two fingers")
    run_gui(work, scenario)


def test_grading_tablet_tools(work, tmp_path):
    """The tablet's tools: the pen (its dialog), zoom (the answer in a dialog), and undo (also on the PC)."""
    work = copy_exam(work, tmp_path)   # its own copy, students confirmed: doesn't depend on the order of the tests
    sql = "SELECT * FROM marks WHERE copy = 2 AND question = '2' AND source = 'manual'"
    before = len(query(work, sql))

    async def scenario(user):
        await user.open("/grade?item=2&copy=2&touch=1")
        await user.should_see("Copy 2")
        await user.should_not_see("Image size")          # the footer: no image size, icons for the switches
        (names,) = user.find(marker="show-names").elements
        assert "flat" in names.props
        user.find(marker="show-names").click()
        assert "unelevated" in names.props
        user.find(marker="show-names").click()
        await user.should_see(marker="hide-confirmed")
        await user.should_see(marker="zero")             # icons only, still there
        await user.should_see(marker="confirm")
        from ocram.gui import grade_page
        icons = {tuple(o.get("icon") for o in t.props["options"]) for t in user.find(ui.toggle).elements}
        assert icons == {(None, None, "gesture", "comment", "draw", "sym_o_ink_eraser"), ("touch_app", "zoom_in")}
        set_tool(user, "finger")                          # a tap does nothing
        click_image(user, 500, 60)
        set_tool(user, "pen")                             # one image (a fill the gaps' text block): the dialog at once
        await user.should_see(kind=ui.button, content="Save")   # (drawing: on the tablet)
        user.find(kind=ui.button, content="Cancel").click()
        await user.should_not_see(kind=ui.button, content="Save")
        set_tool(user, "zoom")
        click_image(user, 500, 60)
        await user.should_see(kind=ui.button, content="close")   # the zoom dialog
        set_tool(user, "X")
        click_image(user, 500, 60)
        click_image(user, 520, 60)
        user.find(marker="undo").click()                  # the newest of the two
    run_gui(work, scenario)
    assert len(query(work, sql)) == before + 1


def test_pen_on_one_crop(work):
    """One crop: the pen opens the handwriting dialog at once, and the tool before it comes back."""
    assert len(query(work, "SELECT * FROM crops WHERE copy = 1 AND question = '10'")) == 1

    async def scenario(user):
        await user.open("/grade?item=10&copy=1&touch=1")
        await user.should_see("Copy 1")
        (image,) = user.find(ui.interactive_image).elements   # half a line more of the page above and below
        assert "/gui/shown/" in image.source
        from ocram.align import PX_PER_MM
        from ocram.scanio import read_png
        crop = query(work, "SELECT * FROM crops WHERE copy = 1 AND question = '10'")[0]
        shown = read_png(work / "gui" / "shown" / "q10" / "c001-1.png")
        assert shown.shape[0] > read_png(work / crop["image"]).shape[0] + 8 * PX_PER_MM
        user.find(marker="larger-crops").click()   # off: the crop alone...
        await asyncio.sleep(0.2)
        (image,) = user.find(ui.interactive_image).elements
        assert "/gui/shown/" not in image.source
        set_tool(user, "pen")
        await user.should_see(kind=ui.button, content="Save")
        canvas, _ = sorted((e for e in user.find(ui.element).elements if e.tag == "canvas"),   # ...not when
                           key=lambda e: e.id)                                               # writing (+ the tip)
        assert int(canvas.props["height"]) == round(shown.shape[0] / PX_PER_MM * 2 * PX_PER_MM)
        (bold,) = user.find(marker="bold").elements                # off at first: half the width
        assert "flat" in bold.props
        user.find(marker="bold").click()
        assert "unelevated" in bold.props and "flat" not in bold.props
        user.find(marker="larger-crops").click()
        (toggle,) = [t for t in user.find(ui.toggle).elements if "pen" in t.options and "X" in t.options]
        assert toggle.value == "stamp"   # the tablet's first tool, back after the pen
        user.find(kind=ui.button, content="Cancel").click()
    run_gui(work, scenario)


def test_tablet_pairing_dialog(work):
    from ocram.gui import tablet

    async def scenario(user):
        await user.open("/overview")
        await user.should_not_see(marker="tablet")      # only in Grading
        await user.open("/grade?item=2&copy=2")
        tablet.STATE.__init__()                          # the switch off (the default): where to turn it on
        user.find(marker="tablet").click()
        await user.should_see("Tablet grading is off")
        await user.should_see(marker="tablet-open-settings")
        user.find(kind=ui.button, content="Close").click()
        tablet.STATE.local_only = True                   # started with --local-only: how to start without it
        user.find(marker="tablet").click()
        await user.should_see("started with --local-only")
        await user.should_not_see(marker="tablet-open-settings")
        user.find(kind=ui.button, content="Close").click()
        tablet.STATE.local_only = False
        tablet.enable(8080)                              # on the network: a code and its QR code
        user.find(marker="tablet").click()
        await user.should_see("Valid once")
        await user.should_see(marker="pair-qr")
        await user.should_see(marker="pair-link")                  # the fallback: the address, then the code
        await user.should_see(f"{tablet.STATE.code[:4]} {tablet.STATE.code[4:]}")
        user.find(kind=ui.button, content="Close").click()
        assert not tablet.code_valid()                   # closed: the code with it
        user.find(marker="tablet").click()
        await user.should_see("Valid once")
        await user.should_see("No device paired yet")
        assert tablet.pair(tablet.STATE.code, "Mozilla (iPad)", "10.0.0.5")   # the tablet scans it
        await user.should_see("Paired devices", retries=30)   # the dialog's timer
        await user.should_see("New code")                     # the code is used up
        user.find(kind=ui.button, content="Revoke").click()
        await user.should_see("No device paired yet")
    try:
        run_gui(work, scenario)
    finally:
        tablet.STATE.__init__()
    assert not tablet.STATE.devices


def test_grading_one_device_at_a_time(work):
    from ocram.gui import tablet

    async def scenario(user):
        await user.open("/grade?item=2&copy=2")
        await user.should_see("Copy 2")
        assert tablet.GRADING["where"] == "the PC"         # this page took Grading
        tablet.claim_grading("tablet-page", "the tablet (iPad · 10.0.0.5)")   # the tablet opens it
        await user.should_see("Grading continues on the tablet (iPad · 10.0.0.5)", retries=30)
        user.find(kind=ui.button, content="Grade here").click()
        assert tablet.GRADING["holder"] != "tablet-page"   # taken back: the lock closed
        assert not any(d.value for d in user.find(ui.dialog).elements)
    tablet.enable(8080)
    try:
        run_gui(work, scenario)
    finally:
        tablet.STATE.__init__()
        tablet.GRADING.update(holder=None, where="")


def click_image(user, x, y):
    image = sorted(user.find(ui.interactive_image).elements, key=lambda e: e.id)[0]
    UserInteraction(user, {image}, None).trigger("mouse", {"type": "click", "image_x": x, "image_y": y})


def set_tool(user, tool):
    (toggle,) = [t for t in user.find(ui.toggle).elements if tool in t.options]   # the tablet has two groups
    toggle.set_value(tool)


def dialog_text(user):
    """The comment dialog's text box (the page also has comment and transcription boxes)."""
    box = max(user.find(ui.textarea).elements, key=lambda e: e.id)   # the dialog is the newest
    return UserInteraction(user, {box}, None)


def test_grading_remembers_where_it_was_left(work):
    """Leaving Grading for another tab and coming back through the header (no item or copy in the link) returns
    to the same item and copy, tool, filters and Compare; a link with an item still goes there."""
    async def scenario(user):
        await user.open("/grade?item=10&copy=2")
        await user.should_see("Copy 2/")
        set_tool(user, "~")
        user.find(kind=ui.switch, content="Show names").elements.pop().set_value(True)
        user.find(kind=ui.switch, content="Compare").click()
        await user.should_see(marker="compare-2")
        await user.open("/overview")
        await user.should_see("Local model")
        await user.open("/grade")                                # the header tab: back where it was left
        await user.should_see(marker="compare-2")                # Compare again
        assert user.find(marker="item").elements.pop().value == "10"
        assert [t.value for t in user.find(ui.toggle).elements if "~" in t.options] == ["~"]
        assert user.find(kind=ui.switch, content="Show names").elements.pop().value is True
        user.find(kind=ui.switch, content="Compare").click()    # off: the answer of copy 2 is shown alone
        await user.should_see("Copy 2/")
        await user.open("/grade?item=2&copy=1")                  # a link with an item and a copy: obeyed
        await user.should_see("Copy 1/")
        assert user.find(marker="item").elements.pop().value == "2"
    run_gui(work, scenario)


def test_grading_open_button_opens_the_whole_copy(work, tmp_path):
    """The open button of the answer header (PC) is one button for the whole copy, not one per page."""
    work = copy_exam(work, tmp_path)   # its own copy, students confirmed: doesn't depend on the order of the tests
    async def scenario(user):
        await user.open("/grade?item=10&copy=2")
        await user.should_see("Copy 2/")
        (button,) = user.find(marker="open-copy").elements        # one button, whatever the item's pages
        await user.should_see("Open the whole copy")              # its tooltip
    run_gui(work, scenario)


def test_transcription_syntax_highlighting(work, tmp_path):
    """A language selector beside the copy button: Off by default; a language shows a CodeMirror twin in place
    of the transcription box (kept equal to it, and saved through it), remembered for that question only."""
    work = copy_exam(work, tmp_path)   # its own copy, students confirmed: doesn't depend on the order of the tests
    from ocram.gui import grade_page
    keys = [r["question"] + r["part"] for r in query(work, "SELECT question, part FROM items ORDER BY rowid")
            if r["question"] + r["part"] != "10"]

    async def scenario(user):
        await user.open("/grade?item=10&copy=1")
        await user.should_see("Copy 1/")
        box = next(t for t in user.find(ui.textarea).elements if "font-mono" in t.classes)   # the transcription
        assert box.visible and user.find(marker="highlight-language").elements.pop().value == ""   # Off: the plain box
        user.find(marker="highlight-language").elements.pop().set_value("Python")
        twin = user.find(ui.codemirror).elements.pop()
        assert twin.visible and not box.visible and twin.language == "Python"
        twin.set_value("x = 1\nprint(x)")                         # typed in the twin: the box, and the saved text
        assert box.value == "x = 1\nprint(x)"
        box.set_value("y = 2")                                    # a new transcription arrives in the box
        assert twin.value == "y = 2"
        await user.open("/grade?item=10&copy=2")                  # another copy, same question: still Python
        await user.should_see("Copy 2/")
        assert user.find(marker="highlight-language").elements.pop().value == "Python"
        for other in keys:                                        # another written question: Off (its own memory)
            await user.open(f"/grade?item={other}&copy=1")
            await asyncio.sleep(0.2)
            try:
                selector = user.find(marker="highlight-language").elements.pop()
            except AssertionError:
                continue                                          # not a written answer: no selector
            assert selector.value == ""
            break
        else:
            raise AssertionError("no other question with a transcription box")
    try:
        run_gui(work, scenario)
    finally:
        grade_page.TRANSCRIPTION_LANGUAGE.clear()
    saved = query(work, "SELECT text FROM transcriptions WHERE copy = 1 AND question = '10'")
    assert [r["text"] for r in saved] == ["y = 2"]


def test_held_key_repeats_only_the_arrows(work):
    """A shortcut acts once per press: the repeats of a held key are ignored, except the arrows'."""
    def press(user, key, code, repeat):
        UserInteraction(user, set(user.find(ui.keyboard).elements), None).trigger(
            "key", {"action": "keydown", "repeat": repeat, "altKey": False, "ctrlKey": False, "metaKey": False,
                    "shiftKey": False, "key": key, "code": code, "location": 0})

    async def scenario(user):
        await user.open("/grade?item=10&copy=2")
        await user.should_see("Copy 2/")
        toggle = next(t for t in user.find(ui.toggle).elements if "X" in t.options)
        press(user, "e", "KeyE", True)                           # a repeat of a held E: ignored
        await asyncio.sleep(0.2)
        assert toggle.value == "X"
        press(user, "e", "KeyE", False)                          # the press itself: the eraser
        await asyncio.sleep(0.2)
        assert toggle.value == "erase"
        press(user, "x", "KeyX", True)                           # held X: ignored
        await asyncio.sleep(0.2)
        assert toggle.value == "erase"
        press(user, "ArrowRight", "ArrowRight", True)            # a held arrow repeats: the next copy
        await user.should_see("Copy 3/")
    run_gui(work, scenario)


def test_comment_and_erase(work, tmp_path):
    work = copy_exam(work, tmp_path)   # its own copy, students confirmed

    async def scenario(user):
        await user.open("/grade?item=10&copy=1")
        await user.should_see("Copy 1")
        set_tool(user, "comment")
        click_image(user, 400, 200)
        await user.should_see(marker="live-comment")             # a box on the image, no dialog
        user.find(marker="live-comment").type("Check the order of the conditions.").trigger("keydown.enter")
        await user.should_see("Check the order of the conditions.")
        await user.should_not_see(marker="live-comment")
        # erase it again with the erase tool, clicking near it
        set_tool(user, "erase")
        click_image(user, 410, 205)
        await user.should_not_see("Check the order of the conditions.")
        # Escape cancels
        set_tool(user, "comment")
        click_image(user, 500, 300)
        user.find(marker="live-comment").type("Never saved").trigger("keydown.escape")
        await user.should_not_see(marker="live-comment")
        # a comment that stays
        click_image(user, 500, 300)
        user.find(marker="live-comment").type("Missing the length check.").trigger("keydown.enter")
        await user.should_see("Missing the length check.")
    run_gui(work, scenario)
    rows = query(work, "SELECT * FROM comments WHERE copy = 1 AND question = '10'")
    assert [r["text"] for r in rows] == ["Missing the length check."]
    assert rows[0]["mode"] == "inline" and rows[0]["source"] == "manual"


def test_shift_click_with_error_tool_places_mark_and_comment(work):
    """Shift+click with the X tool: the mark and, to the right of it, the box of an inline comment; the
    comment kept with Enter, or cancelled with Escape (the mark stays either way)."""
    def shift_click(user, x, y):
        image = sorted(user.find(ui.interactive_image).elements, key=lambda e: e.id)[0]
        UserInteraction(user, {image}, None).trigger(
            "mouse", {"type": "click", "image_x": x, "image_y": y, "shiftKey": True})

    async def scenario(user):
        await user.open("/grade?item=10&copy=1")
        await user.should_see("Copy 1")
        set_tool(user, "X")
        image = sorted(user.find(ui.interactive_image).elements, key=lambda e: e.id)[0]
        before = image.content
        shift_click(user, 400, 200)
        await user.should_see(marker="live-comment")             # the box, beside the mark just placed
        assert image.content != before                           # the mark is drawn at once, under the box
        user.find(marker="live-comment").type("Wrong order.").trigger("keydown.enter")
        await user.should_see("Wrong order.")
        await user.should_not_see(marker="live-comment")
        shift_click(user, 500, 300)
        await user.should_see(marker="live-comment")
        user.find(marker="live-comment").type("Not kept").trigger("keydown.escape")
        await user.should_not_see(marker="live-comment")
        click_image(user, 600, 100)                              # a plain click: the mark only, no box
        await asyncio.sleep(0.2)
        await user.should_not_see(marker="live-comment")
    sql_marks = "SELECT * FROM marks WHERE copy = 1 AND question = '10' AND source = 'manual'"
    before_marks = len(query(work, sql_marks))   # (the working folder is shared with earlier tests)
    run_gui(work, scenario)
    assert len(query(work, sql_marks)) == before_marks + 3   # the three clicks each placed an X
    texts = [r["text"] for r in query(work, "SELECT * FROM comments WHERE copy = 1 AND question = '10'")]
    assert "Wrong order." in texts and "Not kept" not in texts


def test_live_comment_offers_used_comments(work):
    async def scenario(user):
        await user.open("/grade?item=10&copy=1")
        await user.should_see("Copy 1")
        set_tool(user, "comment")
        click_image(user, 300, 120)
        user.find(marker="live-comment").type("Old remark").trigger("keydown.enter")
        await user.should_see("Old remark")
        click_image(user, 300, 250)                                 # a second one: the first is offered
        await user.should_see(marker="live-comment-used")
        user.find(marker="live-comment").type("remark old")           # typed: the matches show below the box
        await user.should_see(marker="live-comment-hint")
        user.find(marker="live-comment").trigger("keydown", "Tab")      # Tab takes the first match
        assert user.find(marker="live-comment").elements.pop().value == "Old remark"
        await user.should_not_see(marker="live-comment-hint")
        user.find(marker="live-comment").elements.pop().set_value("Fresh")
        await user.should_not_see(marker="live-comment-hint")         # nothing used matches
        user.find(marker="live-comment").type("Fresh remark").trigger("keydown.enter")
        await user.should_see("Fresh remark")
    run_gui(work, scenario)


def test_place_button_puts_the_comment_as_it_is(work):
    async def scenario(user):
        await user.open("/grade?item=10&copy=1")
        await user.should_see("Copy 1")
        box = max(user.find(ui.textarea).elements, key=lambda e: e.id)   # the page's comment box (after the transcription's)
        box.set_value("Sent by the place button.")
        (place,) = [b for b in user.find(ui.button).elements if b.props.get("icon") == "add_comment"]
        UserInteraction(user, {place}, None).click()
        set_tool(user, "comment")
        click_image(user, 350, 150)
        await user.should_not_see(marker="live-comment")           # no box: the text is put as it is
        await user.should_see("Sent by the place button.")
    run_gui(work, scenario)
    rows = query(work, "SELECT text, mode FROM comments WHERE copy = 1 AND question = '10'")
    assert ("Sent by the place button.", "inline") in [(r["text"], r["mode"]) for r in rows]


def test_live_comment_is_a_dialog_on_a_tablet(work, tmp_path):
    work = copy_exam(work, tmp_path)   # its own copy, students confirmed: doesn't depend on the order of the tests

    async def scenario(user):
        await user.open("/grade?item=10&copy=1&touch=1")
        await user.should_see("Copy 1")
        set_tool(user, "comment")
        click_image(user, 900, 40)                                  # far from the comments of the other tests
        await user.should_see("Inline comment")                    # in the middle of the page, not on the image
        user.find(marker="live-comment").type("Typed on the tablet.")
        user.find(marker="live-comment-save").click()
        await user.should_see("Typed on the tablet.")
    run_gui(work, scenario)
    rows = query(work, "SELECT text, mode FROM comments WHERE copy = 1 AND question = '10'")
    assert ("Typed on the tablet.", "inline") in [(r["text"], r["mode"]) for r in rows]


def test_no_note_tool(work, tmp_path):
    """The Note tool (numbered comments) is hidden on the PC and the tablet (2026-11-30); the code behind it stays."""
    work = copy_exam(work, tmp_path)

    async def scenario(user):
        for url in ("/grade?item=10&copy=1", "/grade?item=10&copy=1&touch=1"):
            await user.open(url)
            await user.should_see("Copy 1")
            tools = [t for t in user.find(ui.toggle).elements if "comment" in t.options]
            assert tools and not any("note" in t.options for t in tools)
    run_gui(work, scenario)


def test_comment_button_fills_the_transcription(work, tmp_path, monkeypatch):
    """Comment: with the transcription box empty, the model transcribes the answer, then
    comments; both boxes filled. With text in the box, the comment is on that text, with no
    new transcription (fixed answers of tests/gui_main.py)."""
    own = copy_exam(work, tmp_path)
    s = Store(own)
    with s.db:
        s.db.execute("DELETE FROM transcriptions WHERE copy = 1 AND question = '10'")
    s.close()
    monkeypatch.setenv("OCRAM_GUI_TEST_FAKE_MODEL", "1")

    async def scenario(user):
        await user.open("/grade?item=10&copy=1")
        await user.should_see("Copy 1")
        async def comment(expected: str) -> list[str]:
            # the answer's button, not the one "For all students" above it
            button = max((b for b in user.find(kind=ui.button).elements if b.props.get("label") == "Auto comment"),
                         key=lambda b: b.id)
            UserInteraction(user, {button}, None).click()
            for _ in range(20):   # the model runs in the background
                values = [t.value for t in user.find(ui.textarea).elements]
                if expected in values:
                    return values
                await asyncio.sleep(0.1)
            raise AssertionError(f"{expected!r} not in {values}")

        values = await comment("Comment on: x = input()")
        assert "x = input()" in values             # the transcription made, in its box
        await asyncio.sleep(1)                     # the answer redrawn once the job ends
        tbox = [t for t in user.find(ui.textarea).elements if t.value == "x = input()"][0]
        tbox.set_value("name = input()")           # corrected by the corrector
        values = await comment("Comment on: name = input()")
        assert "name = input()" in values          # not transcribed again
    run_gui(own, scenario)


def test_fill_gaps_comment_on_every_gap(work, tmp_path, monkeypatch):
    """A fill the gaps (Q2, 8 gaps): Auto comment transcribes every gap missing (one model call
    each, on the gap's crop) and comments on them all, one line per gap; the gap list shows them."""
    own = copy_exam(work, tmp_path)
    s = Store(own)
    with s.db:
        s.db.execute("DELETE FROM transcriptions WHERE copy = 1 AND question = '2'")
    s.close()
    monkeypatch.setenv("OCRAM_GUI_TEST_FAKE_MODEL", "1")
    expected = "Comment on: " + "\n".join(f"gap {k}: x = input()" for k in range(1, 9))

    async def scenario(user):
        await user.open("/grade?item=2&copy=1")
        await user.should_see(marker="gap-list")
        button = max((b for b in user.find(kind=ui.button).elements if b.props.get("label") == "Auto comment"),
                     key=lambda b: b.id)
        UserInteraction(user, {button}, None).click()
        for _ in range(40):   # the model runs in the background, then the answer is redrawn
            gaps = [e.value for k in range(1, 9) for e in user.find(marker=f"gap-{k}").elements]
            if gaps == ["x = input()"] * 8 and expected in [t.value for t in user.find(ui.textarea).elements]:
                return
            await asyncio.sleep(0.1)
        raise AssertionError(f"gaps {gaps}")
    run_gui(own, scenario)
    s = Store(own)
    assert len(s.db.execute("SELECT * FROM transcriptions WHERE copy = 1 AND question = '2'").fetchall()) == 8
    assert s.db.execute("SELECT text FROM comment_drafts WHERE copy = 1 AND question = '2' AND n = 1"
                        ).fetchone()["text"] == expected
    s.close()


def test_sketch_comment_from_the_image(work, tmp_path, monkeypatch):
    """A sketch area: no transcription box; Comment sends its image to the transcription
    model (fixed answer of tests/gui_main.py)."""
    own = copy_exam(work, tmp_path)
    s = Store(own)
    with s.db:
        s.db.execute("UPDATE crops SET sketch = 1 WHERE question = '10'")
    crop = dict(s.db.execute("SELECT image FROM crops WHERE copy = 1 AND question = '10'").fetchone())
    s.close()
    from ocram.scanio import read_png
    h, w = read_png(own / crop["image"]).shape[:2]
    monkeypatch.setenv("OCRAM_GUI_TEST_FAKE_MODEL", "1")
    seen = {}

    async def scenario(user):
        await user.open("/grade?item=10&copy=1")
        await user.should_see("Copy 1")
        await user.should_not_see("Transcription (model, may be wrong: editable)")
        assert [b.props.get("label") for b in user.find(kind=ui.button).elements].count("Transcribe") == 0
        from ocram.gui import app as gui_app
        model = gui_app.CTX.settings["transcribe_model"]
        button = max((b for b in user.find(kind=ui.button).elements if b.props.get("label") == "Auto comment"),
                     key=lambda b: b.id)
        UserInteraction(user, {button}, None).click()
        expected = seen["comment"] = f"Sketch comment by {model}, image {w}x{h}"
        for _ in range(20):   # the model runs in the background
            if expected in [t.value for t in user.find(ui.textarea).elements]:
                break
            await asyncio.sleep(0.1)
        else:
            raise AssertionError(f"{expected!r} not in the comment box")
    run_gui(own, scenario)
    assert query(own, "SELECT text FROM comment_drafts WHERE copy = 1 AND question = '10'")[0]["text"] == seen["comment"]


def test_overview_edits_flags_and_export(work):
    async def scenario(user):
        await user.open("/overview")
        numbers = sorted(user.find(ui.number).elements, key=lambda e: e.id)
        numbers[1].set_value(3)                      # weight of the first item (Q1): its error budget comes first
        # multiple choice read unclearly (copy 3: two answers to Q1): a warning in Grading, not a flag
        await user.open("/grade?item=1&copy=3")
        await user.should_see("2 answers marked (B, C) where one is asked")
        user.find(kind=ui.switch, content="Compare").click()     # Compare: the same warning, shorter, on that copy's row
        await user.should_see("automatic reading not reliable")
        user.find(kind=ui.switch, content="Compare").click()
        await user.open("/grade?item=1&copy=1")
        await user.should_not_see("Also to check:")
        await user.open("/results")
        await user.should_see(kind=ui.table)           # the sheets table
        await user.open("/export")
        await user.should_see("Finish grading first")  # answers left: the export waits
        s = Store(work)                                # every answer graded
        try:
            for c in s.copies():
                for it in g.items(s):
                    if g.answer_status(s, c, it) in ("todo", "started"):
                        g.set_done(s, c, it)
        finally:
            s.close()
        await user.open("/export")
        user.find(marker="export-scores").click()            # the summary table alone
        await user.should_see("Exported to", retries=50)
        export = work.parent.parent / "export"
        assert (export / "CP1_Midterm_Exam_Fall_2026_scores.xlsx").exists() and not (export / "correction-pdf").exists()
        user.find(marker="export-pdfs").click()              # then the PDFs: the table stays
        await user.should_see("annotated PDFs", retries=50)
    run_gui(work, scenario)
    q1 = query(work, "SELECT weight, edited FROM items WHERE question = '1'")[0]
    assert q1 == {"weight": 3, "edited": 1}
    export = work.parent.parent / "export"           # in the working folder, next to build/
    assert (export / "CP1_Midterm_Exam_Fall_2026_scores.xlsx").exists()   # Excel by default
    assert len(list((export / "correction-pdf").glob("*.pdf"))) == 3


def test_html_export_card(work):
    """Export: the HTML card's choices are remembered and the warning follows them; Export writes the pages
    (student ID names, passwords) in a step with a progress dialog, then shows the report."""
    from ocram.gui import settings
    confirm_students(work)
    s = Store(work)                                  # every answer graded
    try:
        for c in s.copies():
            for it in g.items(s):
                if g.answer_status(s, c, it) in ("todo", "started"):
                    g.set_done(s, c, it)
    finally:
        s.close()

    async def scenario(user):
        await user.open("/export")
        user.find(kind=ui.tab, content="HTML").click()
        await user.should_see("HTML pages for students")
        password = user.find(kind=ui.checkbox, content="Protect each page with a password").elements.pop()
        warning = "Student ID names in a folder anyone can open"          # hidden elements are not found: see/not see
        assert password.value
        await user.should_not_see(warning)                                 # ID names with a password: no warning
        password.set_value(False)
        assert settings.load()["html_password"] is False
        await user.should_see(warning)
        user.find(kind=ui.toggle, marker="html-names").elements.pop().set_value("token")
        assert settings.load()["html_names"] == "token"
        await user.should_not_see(warning)
        user.find(kind=ui.toggle, marker="html-names").elements.pop().set_value("id")
        password.set_value(True)
        assert settings.load()["html_password"] is True
        await user.should_not_see(warning)
        user.find(marker="export-html").click()
        await user.should_see("HTML pages exported", retries=200)
        await user.should_see("Passwords")
        user.find(content="Close").click()
        # the report again, without exporting: the password shows while Show password is held down
        before = sorted(p.stat().st_mtime_ns for p in (work.parent.parent / "export" / "html").glob("*.html"))
        user.find(marker="html-report").click()
        await user.should_see("HTML pages exported")
        user.find(content="Show").trigger("mousedown")
        shown = (work.parent.parent / "export" / "html_access" / "passwords.csv").read_text(encoding="utf-8")
        assert any(line.split(",")[-1] in {e.text for e in user.find(kind=ui.label).elements}
                   for line in shown.splitlines()[1:])
        user.find(content="Show").trigger("mouseup")
        assert not any(line.split(",")[-1] in {e.text for e in user.find(kind=ui.label).elements}
                       for line in shown.splitlines()[1:])
        assert before == sorted(p.stat().st_mtime_ns for p in (work.parent.parent / "export" / "html").glob("*.html"))
    run_gui(work, scenario)
    export = work.parent.parent / "export"
    assert len(list((export / "html").glob("*.html"))) == 3
    lines = (export / "html_access" / "passwords.csv").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 4 and all(len(line.split(",")[-1]) == 6 for line in lines[1:])


def test_exam_info(tmp_path):
    from ocram.gui.scanread import exam_info, scans_info
    data = Path(__file__).with_name("data")
    for f in data.glob("midterm_CP1-Fall2026.*"):
        shutil.copy(f, tmp_path)
    (tmp_path / "scans").mkdir()
    assert scans_info(tmp_path) == ""
    shutil.copy(data / "midterm_CP1-Fall2026.pdf", tmp_path / "scans" / "copier.pdf")
    info = exam_info(tmp_path)
    assert info["heading"] == "CP1 — Computer Programming 1 — Midterm Exam · Fall 2026"
    assert info["contents"] == info["printed"] == ""   # no snapshot: not printed yet
    assert scans_info(tmp_path) == "1 file, 7 pages in scans/"
    from ocram import snapshot
    from ocram.layout import load_layout
    source = tmp_path / "midterm_CP1-Fall2026.typ"
    snap = snapshot.make(tmp_path, source, load_layout(source.with_suffix(".omr.csv")), tmp_path / "print.pdf", 4, 0,
                         None)
    info = exam_info(tmp_path)
    assert info["printed"].startswith(snap.name)
    assert "24 graded items" in info["contents"] and info["contents"].endswith("4 copies")


def test_initialize_form(tmp_path):
    """Generation app: the Initialize form makes the source from the fields, the file
    name follows them, and a course code with other characters is refused."""
    from ocram.examfolder import config

    def field(user, kind, label):
        return next(e for e in user.find(kind=kind).elements if e.props.get("label") == label)

    async def scenario(user: UserInteraction):
        await user.open("/generate")
        await user.should_see("Initialize")
        field(user, ui.input, "Course code").value = "CS-1"
        user.find(marker="initialize").click()
        await user.should_see("capitals and digits only")
        assert not list(tmp_path.glob("*.typ"))
        field(user, ui.input, "Course code").value = "cs101"
        field(user, ui.input, "Course title").value = "Data Science"
        field(user, ui.select, "Exam").value = "Quiz"
        field(user, ui.number, "Number (optional)").value = 3
        field(user, ui.select, "Term").value = "Spring"
        field(user, ui.number, "Year").value = 2027
        assert field(user, ui.input, "File name").value == "quiz-3_CS101-S27.typ"
        user.find(marker="initialize").click()
        await user.should_see("Is this the exam's date?")   # the date was never changed from today's
        user.find("Initialize anyway").click()
        await user.should_see("Exam initialized")   # the dialog, on the page loaded again

    run_gui(tmp_path, scenario)
    source = tmp_path / "quiz-3_CS101-S27.typ"
    text = source.read_text(encoding="utf-8")
    assert 'course: "Data Science"' in text and 'title: "Quiz 3 · Spring 2027"' in text
    assert config(tmp_path) == {"source": source.name}


def test_import_tab_makes_the_exam(tmp_path):
    """Generate, card 2, Import tab: placeholders (course code 000, Quiz, Fall) make an empty exam, the Import Exam dialog opens on
    it, and Append to exam writes the questions and the answer's header details into the source and
    opens the Exam editor."""
    from ocram import editor as E
    answer = ('```typst\n#show: exam.with(course: "Imported course", title: "Imported title")\n\n'
              '#question-block(title: "Loops")[\n'
              '  #fill-gaps[A loop that never ends is an #blank[infinite] loop.][- infinite]\n]\n```\n')

    def field(user, kind, label):
        return next(e for e in user.find(kind=kind).elements if e.props.get("label") == label)

    async def scenario(user: UserInteraction):
        await user.open("/generate")
        user.find(marker="import-exam").click()
        await user.should_see("Copy prompt")
        user.find("Cancel").click()   # nothing is made in the working folder
        assert not list(tmp_path.glob("*.typ")) and not (tmp_path / "build").exists()
        user.find(marker="import-exam").click()
        await user.should_see("Copy prompt")
        user.find(marker="convert-answer").elements.pop().value = answer
        user.find(marker="convert-append-now").click()
        await user.should_see("Loops", retries=100)   # the Exam editor, with the imported question

    run_gui(tmp_path, scenario)
    from datetime import date
    name = f"quiz_000-F{date.today().year % 100:02d}.typ"   # the placeholders: the form's fields are not used
    text = (tmp_path / name).read_text(encoding="utf-8")
    assert 'course: "Imported course"' in text and 'title: "Imported title"' in text
    assert 'course-code: "000"' in text and "#blank[infinite] loop.]" in text
    assert [E.fields(b)["title"] for b in E.parse(text) if b.kind == "question"] == ["Loops"]


def test_assign_unrecognised_page(work):
    s = Store(work)
    row = s.db.execute("SELECT * FROM pages WHERE copy = 2 AND page = 2").fetchone()
    with s.db:   # as if its QR code couldn't be read; the model read the footer (ocram/footer.py)
        s.db.execute("""UPDATE pages SET copy = NULL, page = NULL, status = 'flagged', footer = '2/2',
                        problem = 'QR code not readable' WHERE id = ?""", (row["id"],))
    s.recompute_page_flags()
    s.close()

    async def scenario(user):
        await user.open("/flags")
        await user.should_see("Unrecognised page: a scanned page that couldn't be matched")
        await user.should_see("QR code not readable")
        # the Resolve button of that flag (the missing page it leaves is a warning, without one)
        order = [f["kind"] for f in query(work, "SELECT kind FROM flags WHERE kind NOT IN ('missing-page', "
                                                "'scan-problem') ORDER BY resolved, copy IS NULL, copy, page, kind")]
        buttons = sorted((b for b in user.find(kind=ui.button).elements if b.props.get("label") == "Resolve"),
                         key=lambda b: b.id)
        UserInteraction(user, {buttons[order.index("unrecognised")]}, None).click()
        await user.should_see("Which copy and page is this?")
        await user.should_see("The model read on the footer: copy 2, page 2")
        await user.should_see("Read the footer")
        await user.should_see("Copy 2:")            # pre-filled from the footer, with its identification
        user.find(kind=ui.button, content="Save").click()
        await user.should_see("Copy 2 read again.")
    run_gui(work, scenario)
    (page,) = query(work, "SELECT * FROM pages WHERE id = ?", row["id"])
    assert (page["copy"], page["page"], page["assigned"]) == (2, 2, "manual")
    assert not query(work, "SELECT * FROM flags WHERE resolved = 0 AND kind IN ('unrecognised', 'missing-page')")
    (done,) = query(work, "SELECT * FROM flags WHERE resolved = 1 AND kind = 'unrecognised'")   # still listed
    assert done["message"].endswith("filed as copy 2 page 2")
    assert query(work, "SELECT * FROM crops WHERE copy = 2 AND page = 2")   # read at once: no Read needed


def test_flags_wait_for_an_unfinished_read(work, tmp_path):
    """A scan file not read yet (a Read interrupted, or a file added since): Flags shows only a card sending to
    Scan and read, not the flags (its pages would all be missing); every file read: the flags."""
    own = copy_exam(work, tmp_path)

    async def scenario(user):
        await user.open("/flags")
        await user.should_see(marker="update-flags")
        await user.should_not_see("Flags aren't shown yet")
        import cv2
        import numpy as np
        (tmp_path / "scans").mkdir(exist_ok=True)
        cv2.imwrite(str(tmp_path / "scans" / "zz_new.png"), np.full((40, 30), 255, np.uint8))
        await user.open("/flags")
        await user.should_see("Flags aren't shown yet")
        await user.should_see("1 scan file not read yet: finish the Read first (Scan and read).")
        await user.should_not_see(marker="update-flags")
    run_gui(own, scenario)


def test_resolve_duplicate_and_scan_problem(work, tmp_path):
    """Flags tab: a duplicate resolved by confirming the scan suggested (it stays listed,
    resolved); a scan problem is a warning, with no Resolve."""
    own = copy_exam(work, tmp_path)
    s = Store(own)
    with s.db:
        s.db.execute("UPDATE pages SET scan_problem = 'only corner markers 0, 1 found: aligned approximately' "
                     "WHERE copy = 1 AND page = 2")
        s.db.execute("UPDATE pages SET page = 2 WHERE copy = 2 AND page = 3")   # copy 2 page 2 twice
    s.recompute_page_flags()
    s.close()

    def press(user, label, kind):
        """The button of the flag of this kind (flags to resolve, in the order of the list)."""
        order = [f["kind"] for f in query(own, "SELECT kind FROM flags WHERE kind NOT IN ('missing-page', "
                                               "'scan-problem') ORDER BY resolved, copy IS NULL, copy, page, kind")]
        buttons = sorted((b for b in user.find(kind=ui.button).elements if b.props.get("label") == label),
                         key=lambda b: b.id)
        UserInteraction(user, {buttons[order.index(kind)]}, None).click()

    async def scenario(user):
        await user.open("/flags")
        await user.should_see("Scan problem: the page could only be straightened approximately")
        await user.should_see("Duplicate page: a page of a copy scanned more than once")
        await user.should_see("Warnings")
        assert len([b for b in user.find(kind=ui.button).elements if b.props.get("label") == "Resolve"]) == \
            len(query(own, "SELECT * FROM flags WHERE kind NOT IN ('missing-page', 'scan-problem')"))
        press(user, "Resolve", "duplicate")
        await user.should_see("Copy 2 page 2 was scanned 2 times")
        await user.should_see("(suggested)")
        user.find(kind=ui.button, content="Confirm").click()
        await user.should_see("Copy 2 read again.")

    run_gui(own, scenario)
    (dup,) = query(own, "SELECT * FROM flags WHERE kind = 'duplicate'")
    assert dup["resolved"] and "kept" in dup["message"]
    (warning,) = query(own, "SELECT * FROM flags WHERE kind = 'scan-problem'")
    assert not warning["resolved"]


def test_grading_reads_a_scanned_page_on_demand(work, tmp_path):
    """A scanned page not read (yet): Grading shows the copy anyway, reading it on the spot."""
    own = copy_exam(work, tmp_path)
    s = Store(own)
    s.invalidate(2, 3)            # what was read from copy 2 page 3 is gone
    s.close()
    assert not query(own, "SELECT * FROM crops WHERE copy = 2 AND page = 3")

    async def scenario(user):
        await user.open("/grade?item=5b&copy=2")   # on page 3
        await user.should_see("Copy 2")
        await user.should_not_see("No answers to show")
        await user.should_not_see("couldn't be cut out")
    run_gui(own, scenario)
    assert query(own, "SELECT * FROM crops WHERE copy = 2 AND page = 3")


def test_grading_a_missing_page(work, tmp_path):
    """The page with the answer is missing from the scan: the copy is shown, with nothing to grade."""
    own = copy_exam(work, tmp_path)
    s = Store(own)
    (page_id,) = s.db.execute("SELECT id FROM pages WHERE copy = 2 AND page = 3").fetchone()
    s.ignore_page(page_id)
    s.close()

    async def scenario(user):
        await user.open("/grade?item=5b&copy=2")
        await user.should_see("The answer should be on a page that is missing from the scan.")
        await user.should_not_see("Confirm")
    run_gui(own, scenario)


@pytest.fixture(scope="module")
def paged_work(tmp_path_factory):
    """A work folder of an exam with an Essay of 3 answer pages (`pages: 3`), built here, printed, 'scanned'
    and read: copy 1 has its answer on pages 2-4 of 4."""
    import numpy as np
    from ocram.build import build
    from ocram.examfolder import ExamInfo, init_exam, read_dir
    from ocram.layout import load_layout
    from ocram.printing import make_print_pdf
    from ocram.read import run_read
    from ocram.scan import run_scan
    from ocram.scanio import write_png
    from synth import render, scan_page
    import pymupdf
    folder = tmp_path_factory.mktemp("paged")
    source = init_exam(folder, "exam.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027, number=2))
    head = source.read_text(encoding="utf-8").split("= Theory questions")[0]
    source.write_text(head + '#question-block(title: "Essay")[#open-question(pages: 3, ruled: false)[Discuss.][Solution.]]\n',
                      encoding="utf-8")
    build(source)
    layout = load_layout(folder / "build" / "exam.omr.csv")
    assert layout.n_pages == 4
    make_print_pdf(layout, layout.pdf_path(), 1, folder / "print.pdf")
    doc = pymupdf.open(folder / "print.pdf")
    rng = np.random.default_rng(3)
    for page in range(1, layout.n_pages + 1):
        scanned, _ = scan_page(render(doc, page - 1), rng)
        write_png(folder / "scans" / f"c1p{page}.png", scanned)
    work = read_dir(folder)
    run_scan(layout, work, [folder / "scans"], log=lambda _: None)
    run_read(layout, work, [], source=source, identify_students=False, log=lambda _: None)
    store = Store(work)
    g.confirm_typed_student(store, 1, "Ana", "Lopez", "")   # without a class list, the corrector types the student
    store.close()
    return work


def test_grading_answer_pages(paged_work, tmp_path):
    """An open question of several answer pages (`pages: 3`) is graded one page at a time: page arrows,
    the transcription card on every page, the comment card only on the last."""
    own = tmp_path / "build" / "read"
    shutil.copytree(paged_work.parent, tmp_path / "build")   # with the layout file, which the store records relative to the exam folder
    shutil.copy(paged_work.parent.parent / "exam.typ", tmp_path / "exam.typ")

    async def scenario(user):
        await user.open("/grade?item=1&copy=1")
        await user.should_see(marker="page-number")
        await user.should_see("Page 1 / 3")
        await user.should_see(marker="page-transcription")
        await user.should_see("The comment is on the last page.")
        await user.should_not_see(marker="page-comment")
        assert "disable" in user.find(marker="page-prev").elements.pop().props
        user.find(marker="page-next").click()
        await user.should_see("Page 2 / 3")
        user.find(marker="page-next").click()
        await user.should_see("Page 3 / 3")
        await user.should_see(marker="page-comment")
        await user.should_not_see("The comment is on the last page.")
        assert "disable" in user.find(marker="page-next").elements.pop().props
        user.find(marker="page-prev").click()
        await user.should_see("Page 2 / 3")
    run_gui(own, scenario)


def test_next_item_to_grade(work, tmp_path):
    """Confirmed answers hidden, an item fully confirmed: a button opens the next item with answers to confirm."""
    own = copy_exam(work, tmp_path)
    s = Store(own)
    for item in g.items(s):   # every answer confirmed (multiple choice too), but one of 5b
        for c in s.copies():
            g.set_done(s, c, item, True)
    g.set_done(s, 1, next(i for i in g.items(s) if i.key == "5b"), False)
    s.close()

    async def scenario(user):
        await user.open("/grade?item=2")
        user.find(kind=ui.switch, content="Hide confirmed").click()
        await user.should_see("Q2 is fully confirmed")
        user.find(kind=ui.button, content="Next item to grade").click()
        await user.should_not_see("is fully confirmed")
        (selector,) = user.find(marker="item").elements
        assert selector.value == "5b"
    run_gui(own, scenario)


def test_compare_view(work, tmp_path):
    """Compare shows the item in every copy, graded there: a tap places the tool's mark, the Confirm
    switch confirms (only that copy redrawn); its open button opens it alone in the grading view."""
    own = copy_exam(work, tmp_path)
    copies = Store(own).copies()
    sql = "SELECT * FROM marks WHERE copy = 2 AND question = '10' AND source = 'manual'"
    before = len(query(own, sql))

    def confirm_button(user) -> bool:
        try:   # the grading view's Confirm button (find raises when there is none)
            return bool(user.find(marker="confirm").elements)
        except AssertionError:
            return False

    async def scenario(user):
        await user.open("/grade?item=10&copy=1")
        await user.should_see("Copy 1/")
        assert confirm_button(user)
        user.find(kind=ui.switch, content="Compare").click()
        for c in copies:
            await user.should_see(f"Copy {c}", kind=ui.label)
        assert not confirm_button(user)
        (figure,) = user.find(marker="figure-2").elements
        UserInteraction(user, {figure}, None).trigger("click", [0.5, 0.5])   # the X tool, mid-answer
        await asyncio.sleep(0.2)
        assert len(query(own, sql)) == before + 1
        (confirm,) = [e for e in user.find(kind=ui.switch, content="Confirm").elements   # copy 2's
                      if any("compare-2" in a._markers for a in e.ancestors())]
        confirm.set_value(True)
        await asyncio.sleep(0.2)
        assert query(own, "SELECT * FROM answers_done WHERE copy = 2 AND question = '10'")
        user.find(marker="compare-confirm-all").click()   # the button after the last answer: every one confirmed
        await asyncio.sleep(0.3)
        confirmed = {r["copy"] for r in query(own, "SELECT copy FROM answers_done WHERE question = '10'")}
        assert len(confirmed) > 1 and 2 in confirmed
        user.find(marker="open-2").click()
        await user.should_see("Copy 2/")
        assert confirm_button(user)
    run_gui(own, scenario)


def test_compare_shift_click_marks_before_the_comment_box(work, tmp_path):
    """Compare, Shift+tap with the X tool: as in the grading view, the mark is drawn at once and the
    inline comment box opens beside it; the comment is kept, the mark too."""
    own = copy_exam(work, tmp_path)
    sql = "SELECT * FROM marks WHERE copy = 2 AND question = '10' AND source = 'manual'"
    before = len(query(own, sql))

    async def scenario(user):
        await user.open("/grade?item=10&copy=1")
        await user.should_see("Copy 1/")
        set_tool(user, "X")
        user.find(kind=ui.switch, content="Compare").click()
        await user.should_see("Copy 2", kind=ui.label)
        (figure,) = user.find(marker="figure-2").elements
        html = figure.default_slot.children[-1]
        content = html.content
        UserInteraction(user, {figure}, None).trigger("click", [0.5, 0.5, True])   # Shift held
        await user.should_see(marker="live-comment")
        assert html.content != content                          # the mark is drawn, under the box
        user.find(marker="live-comment").type("Wrong order.").trigger("keydown.enter")
        await asyncio.sleep(0.3)
    run_gui(own, scenario)
    assert len(query(own, sql)) == before + 1
    assert "Wrong order." in [r["text"] for r in query(own, "SELECT * FROM comments WHERE copy = 2 AND question = '10'")]


def test_grade_scale_and_export_tab(work):
    """Results: the grade scale (the default of Settings), a change kept for the next Export (the
    snapshot's exam.toml) and shown in the Grade column; Export: the choices, remembered in the user settings."""
    from ocram.examfolder import exam_folder_of
    from ocram.gui.grading_scale import PENDING, grading_config as config
    folder = exam_folder_of(work)
    confirm_students(work)
    PENDING.clear()

    async def scenario(user):
        await user.open("/results")
        await user.should_see("Grading method")
        fold = next(e for e in user.find(kind=ui.expansion).elements if not e.value)   # Grading: closed by default
        fold.set_value(True)
        letters = [e for e in user.find(ui.input).elements if e.value == "A"]
        letters[0].set_value("A+")
        assert config(folder)["grade_scale"].startswith("A+=90 B=80") and config(folder)["grade_method"] == "scale"
        # a boundary of the scale dragged on the plot and released (drag_plot.js's event): B from 89.5
        from ocram.gui.grading_scale import DragPlot
        plot = user.find(kind=DragPlot).elements.pop()
        assert 'data-bottom="50"' in plot._props["svg"]          # the axis starts 10% under the F threshold
        user.find(marker="full-plot").elements.pop().set_value(True)
        assert 'data-bottom="0"' in plot._props["svg"]           # the full plot: from 0
        UserInteraction(user, {plot}, None).trigger("moved", {"key": "scale:1", "value": 89.5})
        assert "B=89.5" in config(folder)["grade_scale"]
        user.find(kind=ui.toggle).elements.pop().set_value("distribution")   # on a curve: the shares
        await user.should_see("F below")
        assert config(folder)["grade_method"] == "distribution"
        # each letter from the percentile where it starts, between the letters below and above; the last at 0
        boxes = sorted((e for e in user.find(ui.number).elements if not e.props.get("label")), key=lambda e: e.id)
        assert [b.value for b in boxes] == [85, 75, 60, 40, 25, 15, 9, 5, 0] and "readonly" in boxes[-1].props
        boxes[2].set_value(70)                                   # B+ from 60 to 70: B+ 5, B 30
        assert config(folder)["grade_shares"].startswith("A=15 A-=10 B+=5 B=30 ")
        boxes[2].set_value(85)                                   # above A-'s 75: kept at 75, B+ empty
        assert boxes[2].value == 75 and config(folder)["grade_shares"].startswith("A=15 A-=10 B+=0 B=35 ")
        # the boundary between B and B+ dragged on the Gaussian from 75% to 70%: B+ 5, B 30
        await asyncio.sleep(0.1)
        curve = next(e for e in user.find(kind=DragPlot).elements if not e.is_deleted)
        UserInteraction(user, {curve}, None).trigger("moved", {"key": "share:3", "value": 70})
        assert config(folder)["grade_shares"].startswith("A=15 A-=10 B+=5 B=30 ")
        await asyncio.sleep(0.2)   # the settings drawn again
        boxes = sorted((e for e in user.find(ui.number).elements if not e.props.get("label")), key=lambda e: e.id)
        assert [b.value for b in boxes[:3]] == [85, 75, 70]
        await user.open("/export")
        await user.should_see("Summary table")
        from ocram.gui import settings
        sheet = user.find(kind=ui.checkbox, content="Letter grades in a separate sheet").elements.pop()
        assert sheet.parent_slot.parent.visible                  # Excel by default: the workbook's choices
        fmt = user.find(marker="export-format").elements.pop()
        fmt.set_value("csv")
        assert settings.load()["export_format"] == "csv" and not sheet.parent_slot.parent.visible
        fmt.set_value("ods")
        assert settings.load()["export_format"] == "ods" and sheet.parent_slot.parent.visible
        fmt.set_value("xlsx")
        plots = user.find(kind=ui.checkbox, content="Charts sheet").elements.pop()
        plots.set_value(False)
        assert settings.load()["export_plots"] is False
        plots.set_value(True)
        percent = user.find(marker="export-percent-pdfs").elements.pop()   # the PDFs' card (the HTML card has its own)
        percent.set_value(False)
        assert settings.load()["export_percent_pdfs"] is False
        percent.set_value(True)
    run_gui(work, scenario)


def test_import_class_list(tmp_path):
    """Generation app: Import class list opens the dialog (columns guessed, the ID preferred, the
    label proposed), Save asks to confirm because PDFs exist, then deletes them and writes
    class_list.csv and the label; a second import replaces it."""
    from ocram.examfolder import ExamInfo, config, init_exam
    from ocram.roster import load_roster
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))
    pdfs = [tmp_path / "quiz.pdf", tmp_path / "quiz_solutions.pdf", tmp_path / "export" / "quiz_copies_to_print.pdf"]
    (tmp_path / "export").mkdir(exist_ok=True)   # made with the copies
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
        UserInteraction(user, set(items), None).click()   # selects it
        button = max((b for b in user.find(kind=ui.button).elements
                      if str(b.props.get("label", "")).startswith("Choose")), key=lambda b: b.id)
        UserInteraction(user, {button}, None).click()

    async def scenario(user: UserInteraction):
        await user.open("/generate")
        await user.should_see("No class list")
        press(user, "Import class list")
        press(user, tmp_path.parent.name)   # the parent folder in the path trail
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

    run_gui(tmp_path, scenario)
    assert not any(p.exists() for p in pdfs) and not (tmp_path / "build" / "copies.csv").exists()
    assert [s.identifier for s in load_roster(tmp_path / "class_list.csv")] == ["S261", "S262"]
    assert config(tmp_path)["id_label"] == "Student ID" and (tmp_path / "class_list.csv").exists()
    assert not list(tmp_path.glob("*registrar*"))                 # the original is not copied

    async def replace(user: UserInteraction):
        await user.open("/generate")
        press(user, "Import class list")
        press(user, tmp_path.parent.name)   # the parent folder in the path trail
        await user.should_see(export.name)
        pick(user, export.name)
        await user.should_see("2 students")
        field(user, ui.select, "Identifier").value = 2                # the email instead
        assert field(user, ui.input, "Label printed on the sheet").value == "Email"
        press(user, "Save")
        await user.should_see("Replace the class list?")              # no PDF left, still confirmed
        press(user, "Replace")
        await user.should_see("Label on the sheet: Email")

    run_gui(tmp_path, replace)
    assert load_roster(tmp_path / "class_list.csv")[0].identifier == "ana@example.edu"
    assert config(tmp_path)["id_label"] == "Email"
    source.with_suffix(".pdf").write_bytes(b"%PDF")

    async def remove(user: UserInteraction):
        await user.open("/generate")
        press(user, "No class list")
        await user.should_see("Replace the class list?")
        press(user, "Replace")
        await user.should_see('the sheet asks for the "ID"')

    run_gui(tmp_path, remove)
    assert not (tmp_path / "class_list.csv").exists()
    assert not source.with_suffix(".pdf").exists() and "id_label" not in config(tmp_path)


def test_class_list_for_read(tmp_path):
    """Correction app: Read uses the class list the copies were printed with (the snapshot's),
    unless another one in the folder was chosen."""
    from ocram import snapshot
    from ocram.examfolder import config, save_config
    from ocram.gui.scanread import class_lists, read_class_list
    from ocram.layout import load_layout
    from ocram.roster import Student, write_roster
    data = Path(__file__).with_name("data")
    for f in data.glob("midterm_CP1-Fall2026.*"):
        shutil.copy(f, tmp_path)
    source = tmp_path / "midterm_CP1-Fall2026.typ"
    own = tmp_path / "class_list.csv"
    write_roster([Student("Ana", "Lopez", "S261", 2)], own)
    assert read_class_list(tmp_path) == own                       # no snapshot: the folder's
    snapshot.make(tmp_path, source, load_layout(source.with_suffix(".omr.csv")), tmp_path / "print.pdf", 1, 0, own)
    write_roster([Student("Ana", "Lopez", "S261", 2), Student("Bob", "Marino", "S262", 3)], own)  # changed later
    printed, folder_list = class_lists(tmp_path)
    assert printed.parent != tmp_path and folder_list == own
    assert read_class_list(tmp_path) == printed                   # as printed, by default
    save_config(tmp_path, config(tmp_path) | {"read_class_list": "folder"})
    assert read_class_list(tmp_path) == own


def test_scan_page_class_list_choice(work, tmp_path):
    """Correction app, Scan and read: the folder's class list differs from the one printed with,
    so the page asks which one Read uses; the choice goes into exam.toml."""
    from ocram import snapshot
    from ocram.examfolder import config, save_config
    from ocram.layout import load_layout
    from ocram.roster import Student, write_roster
    data = Path(__file__).with_name("data")
    for f in data.glob("midterm_CP1-Fall2026.*"):
        shutil.copy(f, tmp_path)
    source = tmp_path / "midterm_CP1-Fall2026.typ"
    own = tmp_path / "class_list.csv"
    write_roster([Student("Ana", "Lopez", "S261", 2)], own)
    save_config(tmp_path, {"source": source.name})
    snapshot.make(tmp_path, source, load_layout(source.with_suffix(".omr.csv")), tmp_path / "print.pdf", 1, 0, own)
    write_roster([Student("Ana", "Lopez", "S261", 2), Student("Bob", "Marino", "S262", 3)], own)

    async def scenario(user: UserInteraction):
        app = sys.modules["ocram.gui.scanread"].A   # the app module the page uses (reloaded per session)
        saved = app.CTX.settings.get("correct_dir")
        app.CTX.settings["correct_dir"] = str(tmp_path)          # in memory only: not saved
        try:
            await user.open("/scan")
            # the class list card comes after the Exam card, which is filled in a thread
            await user.should_see("differs from the one the copies were printed with", retries=100)
            radio = user.find(kind=ui.radio).elements.pop()
            assert radio.value == "printed"
            radio.set_value("folder")
            await asyncio.sleep(0.2)
        finally:
            app.CTX.settings["correct_dir"] = saved

    run_gui(work, scenario)
    assert config(tmp_path)["read_class_list"] == "folder"


def test_handwriting_address_changes_with_its_png():
    """SQLite gives a deleted row's id to the next one: the address carries the PNG's checksum, so
    the browser never shows a cached old handwriting in place of a new one."""
    from ocram.gui.answer_views import View
    from ocram.gui.grade_page import svg_overlay
    view = View(Path("crop.png"), 1, 0, 0, 50, 20, 1)
    old, new = ({"id": 1, "page": 1, "x": 5, "y": 5, "w": 10, "h": 5, "png": png} for png in (b"first", b"second"))
    assert 'href="/grade/handwriting/1.png?v=' in svg_overlay(view, [], [], [old])
    assert svg_overlay(view, [], [], [old]) != svg_overlay(view, [], [], [new])


def test_grade_override(work):
    """Results' Override column: a letter chosen for a sheet is saved in the store and is the letter
    exported (the Grade column keeps the computed one); "—" removes it."""
    from ocram.gui.grading_scale import exam_grading, final_letters, sheet_letters
    store = Store(work)
    copy = store.copies()[0]

    async def scenario(user):
        await user.open("/results")
        await user.should_see(kind=ui.table, retries=30)   # the sheets table
        table = next(t for t in user.find(kind=ui.table).elements if any(c["name"] == "override" for c in t.columns))
        UserInteraction(user, {table}, None).trigger("override", {"copy": copy, "letter": "F"})
        assert g.grade_overrides(Store(work)) == {copy: "F"}
        scores = {c: g.sheet_score(store, c) for c in store.copies()}
        assert final_letters(store, exam_grading()[0], scores)[copy] == "F"
        await asyncio.sleep(0.1)   # the table drawn again
        table = next(t for t in user.find(kind=ui.table).elements
                     if not t.is_deleted and any(c["name"] == "override" for c in t.columns))
        row = next(r for r in table.rows if r["copy"] == copy)
        assert row["override"] == "F" and row["grade"] == sheet_letters(exam_grading()[0], scores)[copy]   # computed
        UserInteraction(user, {table}, None).trigger("override", {"copy": copy, "letter": ""})
        assert g.grade_overrides(Store(work)) == {}
    run_gui(work, scenario)


def test_model_setup_dialog(work, monkeypatch):
    """Settings' Setup wizard: Ollama running (a fake). With a model in it: only the models it has,
    the one picked set for every task at once. With none: the list, the largest vision model that fits
    this computer proposed, downloaded (the fake reports progress), then set for every task too."""
    from ocram import ollamasetup
    from ocram.gui import settings
    from ocram.gui.modelsetup import comfortable_size, gpu_memory_gb
    from ocram.convert import ram_gb
    keys = ("ident_model", "transcribe_model", "comment_model", "conversion_model")
    before = {k: settings.load()[k] for k in keys}
    size = comfortable_size(ram_gb(), gpu_memory_gb())[0]
    fits = max((m for m in ollamasetup.load_list()[0] if m.vision and m.size <= size), key=lambda m: m.size).download

    async def open_model_step(user):
        await user.open("/settings")
        user.find(marker="model-setup").click()
        await user.should_see("Ollama is running.")
        user.find(marker="next-ollama").click()
        await user.should_see("Recommended size")
        return user.find(marker="model-choice").elements.pop()

    async def installed(user):
        choice = await open_model_step(user)
        assert list(choice.options) == ["have:have:4b"] and choice.value == "have:have:4b"   # Ollama's only
        user.find(marker="next-model").click()          # Ollama has it: set, no more steps
        await asyncio.sleep(0.2)
        assert all(settings.load()[k] == "have:4b" for k in keys)

    async def none_yet(user):
        choice = await open_model_step(user)
        assert choice.value == f"get:{fits}"            # the one that best fits this computer, proposed
        user.find(marker="download").click()            # downloaded in the same step
        await user.should_see(f"{fits} is ready", retries=30)
        assert all(settings.load()[k] == fits for k in keys)
    try:
        monkeypatch.setenv("OCRAM_GUI_TEST_FAKE_OLLAMA", "1")
        run_gui(work, installed)
        monkeypatch.setenv("OCRAM_GUI_TEST_FAKE_OLLAMA", "empty")
        run_gui(work, none_yet)
    finally:
        settings.save(settings.load() | before)


def test_status_grid(work):
    """The grid button: a square per item and copy, green when confirmed; a click on one opens
    that item at that copy."""
    copies = Store(work).copies()

    async def scenario(user):
        await user.open("/grade?item=2&copy=1")
        await user.should_see("Copy 1/")
        user.find(marker="status-grid").click()
        await user.should_see("a row per question, a column per copy")
        grid = next(e for e in user.find(ui.html).elements if "omr-grid" in e.content)
        assert grid.content.count('class="omr-cell') == len(g.items(Store(work))) * len(copies)
        UserInteraction(user, {grid}, None).trigger("click", ["10", copies[-1]])
        await user.should_see(f"Copy {copies[-1]}/")
        (selector,) = user.find(marker="item").elements
        assert selector.value == "10"
    run_gui(work, scenario)


def test_editor_kinds():
    """The + menu: one example per type of question; the code answer is another open question;
    no question of several sub-questions (any question gets more with Add sub-question)."""
    from ocram.gui.editor import examples
    titles = [title for title, _, _ in examples()]
    assert titles == ["Multiple choice", "Mark all that apply", "Fill the gaps", "Open question", "Drawing", "Essay"]


def title_field(user, value: str) -> ui.input:
    """A question's title field, in its card's header (shown only when the card is opened)."""
    from nicegui import ElementFilter
    with user.client:
        return next(e for e in ElementFilter(kind=ui.input) if e.props.get("placeholder") == "Title" and e.value == value)


def nth_sub(source: Path, n: int) -> str:
    """The source of the n-th question's first sub-question (as in its body, without its indentation)."""
    from ocram import editor as E
    b = [b for b in E.parse(source.read_text(encoding="utf-8")) if b.kind == "question"][n]
    return next(it for it in E.group(E.fields(b)) if isinstance(it, E.Sub)).write()


def test_exam_editor_choice_form(tmp_path):
    """A multiple-choice question as a form: an option edited (escaped in the source), the
    correct one changed (ticking a second one makes it mark all that apply, unticking the first
    one answer again), one added and one removed, the columns; Save refuses without a correct
    option."""
    from ocram.examfolder import ExamInfo, init_exam
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Q1")
        user.find(marker="q1-fold").elements.pop().value = True
        user.find(marker="q1-0-option0").elements.pop().value = "`int` #1"
        user.find(marker="q1-0-correct1").click()     # a second correct option: mark all that apply
        await user.should_see("Mark all that apply (2 correct): square boxes")
        user.find(marker="q1-0-correct2").click()     # the first one off: one answer again
        await user.should_see("One answer: round bubbles")
        user.find(marker="q1-0-remove-option3").click()
        user.find(marker="q1-0-add-option").click()
        await user.should_see(marker="q1-0-option3")
        user.find(marker="q1-0-option3").elements.pop().value = "[none]"
        user.find(marker="q1-0-columns").elements.pop().value = "1"
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")
        assert nth_sub(source, 0) == ("#multiple-choice(weight: 2, columns: 1)[What is the capital of Australia?]"
                                      "[\n  - `int` \\#1\n  - #correct[Melbourne]\n  - Canberra\n  - \\[none\\]\n]"
                                      "[Canberra was built as a compromise between Sydney and Melbourne.]")
        user.find(marker="q1-0-remove-option1").click()   # the correct one
        user.find(marker="save").click()
        await user.should_see("No correct option yet: tick the correct one (or several)")
        user.find(marker="save").click()
        await user.should_see("Not saved: Q1 has no correct option")

    run_gui(tmp_path, scenario)


def test_exam_editor_id_label_switch(tmp_path):
    """The header's ID / Email switch: the label of the identifier line, kept in exam.toml and as the user
    settings' default of new exams, the exam built again with it; locked once copies were made; with a class list
    its own label is shown, no switch."""
    import pymupdf
    from ocram.build import identifier_label
    from ocram.examfolder import ExamInfo, config, init_exam, print_pdf, save_class_list
    from ocram.gui import app as A, settings
    from ocram.roster import Student
    before = settings.load()                           # the switch changes the user settings: restored at the end
    settings.save(before | {"id_label": "ID"})
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))
    assert identifier_label(tmp_path) == "ID"          # the user settings' default

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Q1")
        user.find(marker="header-id-label").elements.pop().value = "Email"
        await user.should_see("Built: the proof-reading exam PDF", retries=200)
        assert config(tmp_path)["id_label"] == "Email" and A.CTX.settings["id_label"] == "Email"
        assert identifier_label(tmp_path) == "Email"
        assert ("EMAIL" in pymupdf.open(source.with_suffix(".pdf"))[0].get_text().upper())

    run_gui(tmp_path, scenario)

    print_pdf(source).parent.mkdir(exist_ok=True)       # copies were made: locked
    print_pdf(source).write_bytes(b"%PDF copies")

    async def locked(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Q1")
        assert not user.find(marker="header-id-label").elements.pop().enabled

    run_gui(tmp_path, locked)

    print_pdf(source).unlink()                          # a class list: its label, no switch
    save_class_list(tmp_path, [Student("Ada", "Lovelace", "ada@x.edu", 2)], "Student ID")

    async def listed(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Student ID (the class list's label)")

    try:
        run_gui(tmp_path, listed)
    finally:
        settings.save(before)


def test_exam_editor_save_deletes_copies(tmp_path):
    """Saving a changed source deletes the exam copies PDF in export/ (no longer matching it), and so
    does every build (even of an unchanged source); saving an unchanged one without building keeps it."""
    from ocram.examfolder import ExamInfo, init_exam, print_pdf
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))
    copies = print_pdf(source)
    copies.parent.mkdir(exist_ok=True)

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Q1")
        copies.write_bytes(b"%PDF copies")
        user.find(marker="save").click()               # nothing changed: kept
        await user.should_see("Saved quiz.typ")
        assert copies.exists()
        user.find(marker="q1-fold").elements.pop().value = True
        user.find(marker="q1-0-option0").elements.pop().value = "`str`"
        user.find(marker="save").click()
        await user.should_see("The exam copies PDF was deleted")
        assert not copies.exists()
        from ocram.gui import app as A
        copies.write_bytes(b"%PDF copies")
        A.CTX.settings["editor_build_on_save"] = True      # a build, the source unchanged: deleted too
        try:
            user.find(marker="save").click()
            await user.should_see("The exam copies PDF was deleted")
            assert not copies.exists()
            await user.should_see("Built: the proof-reading exam PDF", retries=200)   # the step over
        finally:
            A.CTX.settings["editor_build_on_save"] = False

    run_gui(tmp_path, scenario)


def test_exam_editor_number_arrows(tmp_path):
    """The arrows of a sub-question's number fields: the weight up by 0.5, the error budget from its
    "default" up from 0, never down to 0."""
    from ocram.examfolder import ExamInfo, init_exam
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Q1")
        user.find(marker="q1-fold").elements.pop().value = True
        user.find(marker="q1-0-weight-up").click()            # 2 -> 2.5
        user.find(marker="q1-0-error-budget-up").click()      # "default" -> 1
        user.find(marker="q1-0-error-budget-down").click()    # not to 0: stays 1
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")
        head = nth_sub(source, 0).split("[", 1)[0]
        assert head in ("#multiple-choice(weight: 2.5, error-budget: 1)", "#multiple-choice(error-budget: 1, weight: 2.5)")

    run_gui(tmp_path, scenario)


def test_exam_editor_move_sub(tmp_path):
    """Move to: a sub-question goes to the end of another question (its text and arguments kept); then
    Merge down makes the two questions one (Merge up disabled on the first)."""
    from ocram import editor as E
    from ocram.examfolder import ExamInfo, init_exam
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027), empty=True)
    source.write_text(source.read_text(encoding="utf-8") + """
#question-block(title: "First")[
  #open-question(weight: 2)[One?][Yes.]
  #open-question(lines: 4)[Two?][No.]
]

#question-block(title: "Second")[
  #drawing[Draw.][A tree.]
]
""", encoding="utf-8")
    second = [j for j, b in enumerate(E.parse(source.read_text(encoding="utf-8"))) if b.kind == "question"][1]

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Q1")
        user.find(marker="q1-fold").elements.pop().value = True
        user.find(marker="q1-1-move").click()
        user.find(marker=f"q1-1-move-to-{second}").click()
        await user.should_see("Moved to Q2 Second")
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")
        user.find(marker="q1-fold").elements.pop().value = True
        assert user.find(marker="q1-merge-up").elements.pop().enabled is False   # the first question
        user.find(marker="q1-merge-down").click()                                 # one question
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")

    run_gui(tmp_path, scenario)
    questions = [E.group(E.fields(b)) for b in E.parse(source.read_text(encoding="utf-8")) if b.kind == "question"]
    assert len(questions) == 1 and [s.write() for s in questions[0]] == [
        "#open-question(weight: 2)[One?][Yes.]", "#drawing[Draw.][A tree.]", "#open-question(lines: 4)[Two?][No.]"]


def test_exam_editor_lines_style(tmp_path):
    """An open question's Style: Ruled (no argument), Grid (grid: true), Empty (ruled: false), one at a time."""
    from ocram import editor as E
    from ocram.examfolder import ExamInfo, init_exam
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027), empty=True)
    source.write_text(source.read_text(encoding="utf-8")
                      + '\n#question-block(title: "First")[\n  #open-question(ruled: false)[One?][Yes.]\n]\n',
                      encoding="utf-8")
    seen = []

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Q1")
        user.find(marker="q1-fold").elements.pop().value = True
        for value in ("grid", "empty", "ruled"):
            user.find(marker="q1-0-lines-style").elements.pop().value = value
            user.find(marker="save").click()
            await user.should_see("Saved quiz.typ")
            b = next(b for b in E.parse(source.read_text(encoding="utf-8")) if b.kind == "question")
            seen.append(E.group(E.fields(b))[0].write().split("[", 1)[0])

    run_gui(tmp_path, scenario)
    assert seen == ["#open-question(grid: true)", "#open-question(ruled: false)", "#open-question"]


def test_exam_editor_checkboxes_form(tmp_path):
    """A mark-all-that-apply question as a form: correct options toggled one by one; left with
    one correct option it is a one-answer multiple choice (its badge too), saved as such."""
    from ocram.examfolder import ExamInfo, init_exam
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Q2")
        user.find(marker="q2-fold").elements.pop().value = True
        user.find(marker="q2-0-correct0").click()   # off
        user.find(marker="q2-0-correct1").click()   # on: several stay correct
        for i in (5, 4, 3):
            user.find(marker=f"q2-0-remove-option{i}").click()
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")
        assert nth_sub(source, 1) == ("#multiple-choice(error-budget: 2, weight: 3)[Which of these animals are *mammals*?]"
                                      "[\n  - Dolphin\n  - #correct[Shark]\n  - #correct[Bat]\n]")
        assert user.find(marker="q2-0-type").elements.pop().text == "Mark all that apply"
        user.find(marker="q2-0-correct1").click()
        await user.should_see("One answer: round bubbles")
        assert user.find(marker="q2-0-type").elements.pop().text == "Multiple choice"
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")
        assert nth_sub(source, 1).endswith("[\n  - Dolphin\n  - Shark\n  - #correct[Bat]\n]")

    run_gui(tmp_path, scenario)


def test_exam_editor_gaps_field(tmp_path):
    """Fill the gaps as one text field, each gap <<answer>>: the text and the gaps edited (escaped
    in the source, brackets inside a gap kept), the number of gaps under it; Save refuses a gap
    not closed, a gap without an answer, a text without gaps."""
    from ocram.examfolder import ExamInfo, init_exam
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Q3")
        user.find(marker="q3-fold").elements.pop().value = True
        field = user.find(marker="q3-0-text").elements.pop()
        assert field.value == "Write the result of each operation.\n+ $7 times 6 =$ <<42>>\n+ $100 / 4 =$ <<25>>\n+ $2^5 =$ <<32>>"
        await user.should_not_see("This text has a gap")   # the gap count is no longer shown
        field.value = "Write #1.\n+ `7 % 2` <<`1`>>\n+ `a[0]` of `<<1>>` << [1] >>"
        await user.should_not_see("This text has a gap")   # the gap count is no longer shown
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")
        assert nth_sub(source, 2) == ("#fill-gaps(weight: 3)[\n  Write \\#1.\n  + `7 % 2` #blank[`1`]\n"
                                      "  + `a[0]` of `<<1>>` #blank[[1]]\n]")
        field.value = "A loop that never ends is an <<infinite loop."
        await user.should_see("This text has a gap not closed: '<<' without '>>'")
        user.find(marker="save").click()
        await user.should_see("Not saved: Q3a has a gap not closed: '<<' without '>>'")
        field.value = "A loop that never ends is an <<>> loop."
        user.find(marker="save").click()
        await user.should_see("Not saved: Q3a has a gap without an answer")
        field.value = "No gap here."
        user.find(marker="save").click()
        await user.should_see("Not saved: Q3a needs at least one gap: <<answer>>")
        field.value = "Complete:\n```\nfor i in <<range>>(3): x = 1 << 2\n```"
        await user.should_see("This text has a gap in the code not closed on its line: '<<' without '>>' (line 3)")
        field.value = "Complete <<the>> loop:\n```\nfor i in <<range>>(3): x = 1 >> 2\n```"
        await user.should_not_see("This text has a gap")   # the gap count is no longer shown
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")
        assert nth_sub(source, 2) == ("#fill-gaps(weight: 3)[\n  Complete #blank[the] loop:\n  ```\n"
                                      "  for i in <<range>>(3): x = 1 >> 2\n  ```\n]")

    run_gui(tmp_path, scenario)


def test_exam_editor_gaps_field_unclosed_math(tmp_path):
    """An unclosed `$` typed in the gaps field (while a formula is started) is written as a dollar sign:
    no error, nothing stale; closing it makes math."""
    from ocram.examfolder import ExamInfo, init_exam
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Q3")
        user.find(marker="q3-fold").elements.pop().value = True
        field = user.find(marker="q3-0-text").elements.pop()
        good = field.value
        field.value = good + " $"
        await user.should_not_see("math ($) is not closed")
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")
        assert "\\$" in nth_sub(source, 2)
        field.value = good + " $x$"
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")
        assert nth_sub(source, 2).endswith(" $x$\n]")

    run_gui(tmp_path, scenario)


def test_exam_editor_make_gap(tmp_path, monkeypatch):
    """Make gap wraps the selection (the browser's reply faked: the tests run no JavaScript) and the
    count follows; inside `code` the marks would be text, not a gap: refused, the text unchanged."""
    from nicegui import ui
    from ocram.examfolder import ExamInfo, init_exam
    init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))
    rest = "\n+ `7 // 2` <<`3`>>\n+ `\"ab\" * 2` <<`\"abab\"`>>\n+ `len([1, 2, 3])` <<`3`>>"   # the text the test writes
    reply = []

    async def fake(code, *args, **kwargs):
        return reply

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Q3")
        user.find(marker="q3-fold").elements.pop().value = True
        monkeypatch.setattr(ui, "run_javascript", fake)
        field = user.find(marker="q3-0-text").elements.pop()
        before = field.value
        head, tail = before.split("7", 1)                # the 7 of $7 times 6 =$ selected: in math
        reply[:] = [head, "7", tail]
        user.find(marker="q3-0-make-gap").click()
        await user.should_see("A gap can't be inside")
        assert field.value == before
        reply[:] = ["Write the value ", "of", " each expression." + rest]
        user.find(marker="q3-0-make-gap").click()
        await asyncio.sleep(0.1)
        assert field.value.startswith("Write the value <<of>> each")
        await user.should_not_see("This text has a gap")
        field.value = text = "Complete:\n```python\nfor i in range(3):\n```"     # in a code block: the code's gap
        head, tail = text.split("range", 1)
        reply[:] = [head, "range", tail]
        user.find(marker="q3-0-make-gap").click()
        await asyncio.sleep(0.1)
        assert field.value == "Complete:\n```python\nfor i in <<range>>(3):\n```"

    run_gui(tmp_path, scenario)


def test_exam_editor_settings(tmp_path):
    """The gear beside the file name: Build on save and the length of the gaps (user settings);
    OK saves them and, the gaps changed, builds again with them; values out of range refused,
    and ignored in the settings file."""
    from ocram import build
    from ocram.examfolder import ExamInfo, init_exam
    from ocram.gui import settings
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Q3")
        user.find(marker="editor-settings").click()
        await user.should_see("Fill-the-gaps gaps")
        user.find(marker="gap_char").elements.pop().value = 99
        user.find(marker="settings-ok").click()
        await user.should_see("Space per letter: from 2.0 to 15.0")
        user.find(marker="gap_char").elements.pop().value = 7
        user.find(marker="gap_min").elements.pop().value = 2.5
        user.find(marker="gap_pad").elements.pop().value = 0.5
        user.find(marker="gap_height").elements.pop().value = 9
        user.find(marker="gap_boxed").elements.pop().value = True
        user.find(marker="points_open-question_budget").elements.pop().value = "x"   # refused
        user.find(marker="settings-ok").click()
        await user.should_see("Points: a number above 0")
        user.find(marker="points_open-question_budget").elements.pop().value = "3"
        user.find(marker="settings-ok").click()
        await user.should_see("Built: the proof-reading exam PDF", retries=200)
        assert source.with_suffix(".pdf").exists()

    try:
        run_gui(tmp_path, scenario)
        saved = settings.load()
        assert (saved["gap_char"], saved["gap_min"], saved["editor_build_on_save"]) == (7.0, 2.5, False)
        assert (saved["points_open-question_budget"], saved["points_open-question_weight"]) == ("3", "")
        assert {"gap-char": "7.0", "gap-min": "2.5", "gap-pad": "0.5", "gap-height": "9.0", "gap-boxed": "1"}.items() <= build.inputs(tmp_path, False).items()
        settings.path().write_text("gap_char = 99\ngap_min = 2.0\n", encoding="utf-8")
        assert (settings.load()["gap_char"], settings.load()["gap_min"]) == (5.0, 2.0)
    finally:
        settings.save(settings.DEFAULTS | {"editor_build_on_save": False})

def test_exam_editor_groups(tmp_path):
    """A custom question (a title only) can't be saved without a sub-question; it gets an open
    question (no letter in the PDF), then a multiple choice and a text after it; the first one
    removed. The question never has points."""
    from nicegui import ElementFilter
    from ocram import editor as E
    from ocram.examfolder import ExamInfo, init_exam
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))

    def offered(user, marker):
        with user.client:
            return bool(list(ElementFilter(marker=marker)))

    def last():
        return [b for b in E.parse(source.read_text(encoding="utf-8")) if b.kind == "question"][-1].text

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Q8")
        user.find(marker="add-custom-question").click()   # opened, empty
        await user.should_see(marker="q9-add-sub")
        user.find(marker="save").click()
        await user.should_see("Not saved: Q9 has no sub-question: add one")
        user.find(marker="q9-add-sub").click()   # its menu is built when reached (lazy_menu)
        user.find(marker="q9-add-sub-open-question").click()
        await user.should_see(marker="q9-0-lines")
        user.find(marker="q9-0-text").elements.pop().value = "Read the code."
        user.find(marker="q9-0-lines").elements.pop().value = "2"
        user.find(marker="q9-0-solution").elements.pop().value = "x = 1"
        user.find(marker="q9-0-error-budget").elements.pop().value = "2"
        assert not offered(user, "q9-0-columns") and not offered(user, "q9-0-height")
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")
        assert last() == ('#question-block(title: "Question")[\n  #open-question(lines: 2, error-budget: 2)'
                          '[Read the code.][x = 1]\n]\n')
        user.find(marker="q9-fold").elements.pop().value = True
        user.find(marker="q9-add-sub").click()
        user.find(marker="q9-add-sub-choice").click()
        await user.should_see(marker="q9-1-option0")
        user.find(marker="q9-1-text").elements.pop().value = "Pick one."
        user.find(marker="q9-1-option0").elements.pop().value = "yes"
        user.find(marker="q9-1-option1").elements.pop().value = "no"
        user.find(marker="q9-add-text").click()
        await user.should_see(marker="q9-2-text")
        user.find(marker="q9-2-text").elements.pop().value = "That's *all*."
        user.find(marker="q9-add-typst").click()        # written as typed, not escaped
        await user.should_see(marker="q9-3-typst")
        for label in ("Vertical space", "Code listing", "Centred content", "Grid"):   # quick buttons above it
            await user.should_see(marker=f"q9-3-quick-{label}")
        user.find(marker="q9-3-typst").elements.pop().value = "#v(1cm)"
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")
        assert last() == ('#question-block(title: "Question")[\n  #open-question(lines: 2, error-budget: 2)'
                          '[Read the code.][x = 1]\n  #multiple-choice[Pick one.][\n    - yes\n    - #correct[no]\n  ]\n'
                          "  That's *all*.\n  // --- (box delimiter, added by editor) ---\n  #v(1cm)\n]\n")
        user.find(marker="q9-fold").elements.pop().value = True
        user.find(marker="q9-remove-item0").click()
        await user.should_not_see(marker="q9-2-text")
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")
        assert last() == ('#question-block(title: "Question")[\n  #multiple-choice[Pick one.][\n    - yes\n'
                          "    - #correct[no]\n  ]\n  That's *all*.\n  // --- (box delimiter, added by editor) ---\n  #v(1cm)\n]\n")
        user.find(marker="q9-add-space").click()        # a Space card: one number
        await user.should_see(marker="q9-3-height")
        user.find(marker="q9-3-height").elements.pop().value = 2.5
        user.find(marker="q9-add-listing").click()      # a Listing card: the code and its language, no tag
        await user.should_see(marker="q9-4-code")
        user.find(marker="q9-4-code").elements.pop().value = "print(1)"
        user.find(marker="q9-4-language").elements.pop().value = "java"
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")
        assert "#v(2.5cm)" in last() and "#listing[```java\n  print(1)\n  ```]" in last()   # indented with the body

    run_gui(tmp_path, scenario)


def test_exam_editor_discard(tmp_path):
    """Discard: asked, then the unsaved edits dropped (the file untouched)."""
    from ocram.examfolder import ExamInfo, init_exam
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))
    original = source.read_text(encoding="utf-8")

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Q1")
        title_field(user, "Multiple choice").value = "Data types"
        await user.should_see(marker="save-badge")
        user.find(marker="discard").click()
        await user.should_see("Discard the unsaved changes?")
        user.find(marker="discard-confirm").click()
        await user.should_not_see(marker="save-badge")
        await asyncio.sleep(0.3)                                  # the cards drawn again
        assert title_field(user, "Multiple choice") and source.read_text(encoding="utf-8") == original

    run_gui(tmp_path, scenario)


def test_exam_editor_skip(tmp_path):
    """Skip: the question written with skip: true, not numbered (the next one is Q1); back in. A
    sub-question skipped: no letter. A Text box skipped: commented out."""
    from ocram import editor as E
    from ocram.examfolder import ExamInfo, init_exam
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))

    def letters(user) -> list[str]:   # of the sub-questions
        from nicegui import ElementFilter
        with user.client:
            return [e.text for e in ElementFilter(kind=ui.label) if e.text in ("a)", "b)", "c)", "d)")]

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Q8")
        user.find(marker="q1-fold").elements.pop().value = True
        user.find(marker="q1-skip").click()
        await user.should_not_see("Q8")   # 7 numbered questions
        # only that card redrawn: the questions after it renamed in place (Q label and markers)
        with user.client:
            marks = {m for e in user.client.elements.values() for m in e._markers}
        assert "q7-fold" in marks and "q8-fold" not in marks and not any(m.startswith("q8-") for m in marks)
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")
        assert '#question-block(title: "Multiple choice", skip: true)[' in source.read_text(encoding="utf-8")
        user.find(marker="skip4-fold").elements.pop().value = True
        user.find(marker="skip4-skip").click()   # block 4: the first question (after the header and the section)
        await user.should_see("Q8")
        user.find(marker="q4-fold").elements.pop().value = True   # Several parts: an intro (text, table, image) and three sub-questions
        assert letters(user) == ["a)", "b)", "c)"] + ["a)", "b)", "c)"] + ["a)", "b)"]   # Fill the gaps (Q3), Several parts, then the two of Q5
        user.find(marker="q4-3-skip").click()   # the eye: on the sub-question's line (the fill-gaps), folded too
        await asyncio.sleep(0.1)
        assert letters(user) == ["a)", "b)", "c)"] + ["a)", "b)"] + ["a)", "b)"]
        user.find(marker="q4-0-skip").click()   # the intro, a Text box: commented out
        await asyncio.sleep(0.1)
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")
        text = source.read_text(encoding="utf-8")
        assert text.count("skip: true") == 1 and "#fill-gaps(weight: 2, skip: true)[" in text
        assert text.count(E.SKIPPED_BOX) == 1

    run_gui(tmp_path, scenario)


def test_exam_editor_source_view(tmp_path):
    """Visual <> Source: the edits go along; a broken question is a raw card with the reason;
    Save from Source; a failed build opens Source."""
    from ocram.examfolder import ExamInfo, init_exam
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Q1")
        title = title_field(user, "Multiple choice")
        title.value = "Data types"
        await user.should_not_see(marker="guide")   # Syntax guide: in Source only
        mode = user.find(marker="mode").elements.pop()
        mode.value = "source"
        await user.should_see(marker="guide")
        code = user.find(marker="source").elements.pop()
        assert '#question-block(title: "Data types"' in code.value
        code.value = code.value + '\n#question-block(title: "Broken"[\n'
        mode.value = "visual"
        await user.should_see("Not shown as a card: line")   # the cards before it as they were
        await user.should_see("Q8")
        mode.value = "source"
        code.value = code.value.replace('#question-block(title: "Broken"[\n',
                                        '#question-block(title: "Last")[\n  #emph[Read:]\n  #open-question[Why?][Because.]\n]\n')
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")
        assert source.read_text(encoding="utf-8").endswith("#open-question[Why?][Because.]\n]\n")
        mode.value = "visual"
        await user.should_see("Q9")
        # a failed build: Source, the error above the text
        title_field(user, "Last").value = "Last one"
        code.value = ""   # not shown: the text comes from the cards when switching
        user.find(marker="q9-fold").elements.pop().value = True
        user.find(marker="q9-0-typst").elements.pop().value = "#nosuchfunction()"   # its free content, Typst
        build_and_save(user)
        await user.should_see("unknown variable: nosuchfunction", retries=200)
        await asyncio.sleep(1.5)   # the page's tick
        assert mode.value == "visual"   # a failed build doesn't switch views
        mode.value = "source"
        assert "#nosuchfunction()" in code.value

    run_gui(tmp_path, scenario)


def build_and_save(user: UserInteraction) -> None:
    """The exam editor's Save, building (Build on save is off in the tests' settings: conftest)."""
    A = sys.modules["ocram.gui.editor"].A   # the app module the page uses (reloaded per session)
    A.CTX.settings["editor_build_on_save"] = True
    user.find(marker="save").click()
    A.CTX.settings["editor_build_on_save"] = False


def test_exam_editor_opens_broken_source(tmp_path):
    """A broken question: the cards, it a raw card with the reason; a broken header: Source."""
    from ocram.examfolder import ExamInfo, init_exam
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))
    text = source.read_text(encoding="utf-8")
    source.write_text(text + '\n#question-block(title: "Open"[\n', encoding="utf-8")

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Q8")
        await user.should_see("Not shown as a card: line")
        assert user.find(marker="mode").elements.pop().value == "visual"
        source.write_text(text.replace("  instructions: auto,\n)", "  instructions: auto,\n"), encoding="utf-8")
        await user.open("/generate/edit")
        await user.should_see("The cards can't show quiz.typ")
        assert user.find(marker="mode").elements.pop().value == "source"
        await user.should_see("There is a syntax problem", retries=20)   # the dialog, with the way out
        user.find(marker="problem-source").click()
        assert not [d for d in user.find(kind=ui.dialog).elements if d.value]   # closed

    run_gui(tmp_path, scenario)



def test_exam_editor_syntax_problem_dialog(tmp_path, monkeypatch):
    """A source the cards can't read, or a parser failure of any kind: the dialog offers the Source
    or the last version that built (build/<name>.typ.good), which comes back unsaved."""
    from ocram.examfolder import ExamInfo, compiled_copy, init_exam
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))
    text = source.read_text(encoding="utf-8")
    compiled_copy(source).parent.mkdir(exist_ok=True)
    compiled_copy(source).write_text(text, encoding="utf-8")
    broken = text.replace("  instructions: auto,\n)", "  instructions: auto,\n")
    source.write_text(broken, encoding="utf-8")

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("There is a syntax problem", retries=20)
        user.find(marker="problem-restore").click()
        await user.should_see("Q1")
        assert user.find(marker="mode").elements.pop().value == "visual"
        assert source.read_text(encoding="utf-8") == broken   # nothing written until Save
        # an unforeseen exception of the parser is the same dialog
        from ocram import editor as E
        def boom(text):
            raise IndexError("boom")
        monkeypatch.setattr(E, "parse", boom)
        source.write_text(text + "\n// edited outside\n", encoding="utf-8")
        user.find(marker="discard").click()   # dirty: asks, then reads the file again
        await user.should_see("Discard the unsaved changes?")
        user.find(marker="discard-confirm").click()
        await user.should_see("unexpected IndexError: boom")

    run_gui(tmp_path, scenario)


def test_exam_editor_handler_exception(tmp_path):
    """An exception in a field's handler (not the parser): the same dialog, not a card quietly stuck."""
    from ocram.examfolder import ExamInfo, init_exam
    init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Q1")
        E = sys.modules["ocram.editor"]
        def boom(*a, **k):
            raise ValueError("unescaped $")
        real, E.set_fields = E.set_fields, boom
        try:
            field = title_field(user, "Multiple choice")
            with field:   # as in a browser event: the handler runs in the element's slot
                field.set_value("Changed")
            await user.should_see("An edit could not be applied", retries=20)
            await user.should_see("unescaped $")
        finally:
            E.set_fields = real

    run_gui(tmp_path, scenario, expected_errors=1)   # NiceGUI logs the exception it passes on


def test_exam_editor_raw_card(tmp_path):
    """A broken question is a raw card with the reason and its own code editor: the missing ']'
    typed there, Apply makes it a card (Q9), Save writes it; a still broken edit stays raw."""
    from nicegui import ElementFilter
    from ocram import editor as E
    from ocram.examfolder import ExamInfo, init_exam
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))
    broken = '#question-block(title: "Open")[\n  #open-question[Why?][Because.]\n'
    source.write_text(source.read_text(encoding="utf-8") + "\n" + broken, encoding="utf-8")

    def raw_code(user):
        with user.client:
            return next(e for e in ElementFilter(kind=ui.codemirror) if e._markers and e._markers[0].endswith("-code"))

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Q8")
        await user.should_see("is not closed")
        code = raw_code(user)
        assert code.value == broken.strip()
        code.value = broken.strip() + "[["           # still broken: stays raw
        name = code._markers[0].removesuffix("-code")
        user.find(marker=f"{name}-apply").click()
        await user.should_not_see("Q9")
        raw_code(user).value = broken.strip() + "\n]"
        user.find(marker=f"{name}-apply").click()
        await user.should_see("Q9")
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")

    run_gui(tmp_path, scenario)
    blocks = E.parse(source.read_text(encoding="utf-8"))
    assert not [b for b in blocks if b.reason]
    assert [b for b in blocks if b.kind == "question"][-1].text.rstrip().endswith("[Because.]\n]")

def test_exam_editor_table(tmp_path):
    """Add table: a table card (a grid of cells, a header row), its cells typed, a column added
    and a row removed, written as a Typst #table; read back as a table card."""
    from nicegui import ElementFilter
    from ocram import editor as E
    from ocram.examfolder import ExamInfo, init_exam
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))

    def marked(user, end):
        with user.client:
            return next(m for e in ElementFilter() for m in e._markers if m.startswith("q1-") and m.endswith(end))

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Q8")
        user.find(marker="q1-fold").elements.pop().value = True
        user.find(marker="q1-add-table").click()
        await asyncio.sleep(0.1)
        nm = marked(user, "-cell0-0").removesuffix("-cell0-0")
        user.find(marker=f"{nm}-cell0-0").elements.pop().value = "Name"
        user.find(marker=f"{nm}-cell1-0").elements.pop().value = "`x`"
        user.find(marker=f"{nm}-add-column").click()
        await user.should_see(marker=f"{nm}-cell0-3")
        user.find(marker=f"{nm}-cell0-3").elements.pop().value = "Type [1]"
        user.find(marker=f"{nm}-remove-row").click()
        user.find(marker=f"{nm}-copy").click()
        await user.should_see("Table copied")
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")
        await user.should_see(marker=f"{nm}-cell0-0")   # still a table card

    run_gui(tmp_path, scenario)
    q1 = next(b for b in E.parse(source.read_text(encoding="utf-8")) if b.kind == "question")
    tables = [it for it in E.group(E.fields(q1)) if isinstance(it, E.Element) and it.kind == "table"]
    assert len(tables) == 1 and E.table_form(tables[0].text) == E.Table(
        [["Name", "", "", "Type [1]"], ["`x`", "", "", ""]])


def test_exam_editor_image(tmp_path):
    """Add image: an image card with the placeholder (images/placeholder.svg, copied there), its
    width and caption set, written as #image-style around an #image; it builds; read back as an
    image card. A chosen file is copied to images/, another of the same name kept."""
    from nicegui import ElementFilter
    from ocram import editor as E
    from ocram.build import build
    from ocram.examfolder import ExamInfo, init_exam
    from ocram.gui.editor import store_image
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))

    def marked(user, end):
        with user.client:
            return next(m for e in ElementFilter() for m in e._markers if m.startswith("q1-") and m.endswith(end))

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Q8")
        user.find(marker="q1-fold").elements.pop().value = True
        user.find(marker="q1-add-image").click()
        await asyncio.sleep(0.1)
        nm = marked(user, "-thumb").removesuffix("-thumb")
        await user.should_see(marker=f"{nm}-browse")
        user.find(marker=f"{nm}-width").elements.pop().value = 30
        user.find(marker=f"{nm}-caption").elements.pop().value = "A tree"
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")
        await user.should_see(marker=f"{nm}-thumb")   # still an image card

    run_gui(tmp_path, scenario)
    assert (tmp_path / "images" / "placeholder.svg").exists()
    q1 = next(b for b in E.parse(source.read_text(encoding="utf-8")) if b.kind == "question")
    images = [it for it in E.group(E.fields(q1)) if isinstance(it, E.Element) and it.kind == "image"]
    assert len(images) == 1 and E.image_form(images[0].text) == E.Image(width=30, caption="A tree")
    build(source)
    import pymupdf
    text = "".join(page.get_text() for page in pymupdf.open(source.with_suffix(".pdf")))
    assert "Figure 1: A tree" in text
    assert store_image(tmp_path, "my tree.PNG", b"1") == "images/my-tree.png"
    assert store_image(tmp_path, "my tree.png", b"1") == "images/my-tree.png"   # the same file
    assert store_image(tmp_path, "my tree.png", b"2") == "images/my-tree-2.png"


def test_exam_editor_table_erase(tmp_path):
    """The table card's Erase: asks first when a cell has text; Cancel keeps it, Erase empties
    every cell, the rows and columns kept."""
    from nicegui import ElementFilter
    from ocram import editor as E
    from ocram.examfolder import ExamInfo, init_exam
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Q8")
        user.find(marker="q1-fold").elements.pop().value = True
        user.find(marker="q1-add-table").click()
        await asyncio.sleep(0.1)
        with user.client:
            nm = next(m for e in ElementFilter() for m in e._markers
                      if m.startswith("q1-") and m.endswith("-cell0-0")).removesuffix("-cell0-0")
        user.find(marker=f"{nm}-cell1-2").elements.pop().value = "x"
        user.find(marker=f"{nm}-erase").click()
        await user.should_see("Empty every cell of the table?")
        user.find(kind=ui.button, content="Cancel").click()
        await asyncio.sleep(0.1)
        assert user.find(marker=f"{nm}-cell1-2").elements.pop().value == "x"
        user.find(marker=f"{nm}-erase").click()
        await user.should_see(marker=f"{nm}-confirm")
        user.find(marker=f"{nm}-confirm").click()
        await asyncio.sleep(0.1)
        assert user.find(marker=f"{nm}-cell1-2").elements.pop().value == ""
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")

    run_gui(tmp_path, scenario)
    q1 = next(b for b in E.parse(source.read_text(encoding="utf-8")) if b.kind == "question")
    (table,) = [it for it in E.group(E.fields(q1)) if isinstance(it, E.Element) and it.kind == "table"]
    assert E.table_form(table.text) == E.Table([[""] * 3 for _ in range(3)])

def test_exam_editor_table_style(tmp_path):
    """The table card's caption (the card's title) and Table style: written as #table-style's
    arguments; a new table in another question takes the last table's style, not its caption.
    (The template's own table is in Q4: the new ones go in Q5 and Q6, after it.)"""
    from nicegui import ElementFilter
    from ocram import editor as E
    from ocram.examfolder import ExamInfo, init_exam
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))

    def table_name(user, q):
        with user.client:
            return sorted(m for e in ElementFilter() for m in e._markers
                          if m.startswith(f"{q}-") and m.endswith("-cell0-0"))[-1].removesuffix("-cell0-0")

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Q8")
        user.find(marker="q5-fold").elements.pop().value = True
        user.find(marker="q5-add-table").click()
        await asyncio.sleep(0.1)
        nm = table_name(user, "q5")
        await user.should_see("3 × 3")                               # the card's title: rows × columns
        user.find(marker=f"{nm}-caption").elements.pop().value = "Values of f"
        await user.should_see("Values of f · 3 × 3")                 # the caption first
        user.find(marker=f"{nm}-borders").elements.pop().value = "grid"
        user.find(marker=f"{nm}-first_column").elements.pop().value = True
        user.find(marker=f"{nm}-header").elements.pop().value = False
        user.find(marker=f"{nm}-width").elements.pop().value = "full"
        user.find(marker="q6-fold").elements.pop().value = True
        user.find(marker="q6-add-table").click()
        await asyncio.sleep(0.1)
        assert user.find(marker=f"{table_name(user, 'q6')}-borders").elements.pop().value == "grid"
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")

    run_gui(tmp_path, scenario)
    blocks = [b for b in E.parse(source.read_text(encoding="utf-8")) if b.kind == "question"]
    first, second = (E.last_table(blocks[4:5]), E.last_table(blocks[5:6]))
    style = dict(E.Table([[""]]).style(), borders="grid", first_column=True, header=False, width="full")
    assert first.caption == "Values of f" and first.style() == style
    assert second.caption == "" and second.style() == style

def test_exam_editor_info_panels(tmp_path):
    """The (i) panels: short notes; a sub-question's has a Text formatting button opening the
    formatting table in a dialog of its own. The question card has none."""
    from ocram.examfolder import ExamInfo, init_exam
    init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Q8")
        user.find(marker="q1-fold").elements.pop().value = True
        await user.should_not_see(marker="q1-info")
        user.find(marker="q1-0-info").click()
        await user.should_see("puts the selected words in << >>")
        user.find(marker="q1-0-info-formatting").click()
        await user.should_see("Text formatting")
        await user.should_see("Anything else prints as typed.")

    run_gui(tmp_path, scenario)

def test_exam_editor_header(tmp_path):
    """The header card: its fields write their own argument (a code not in capitals and digits
    isn't written, a date only once whole), the instructions choice; Typst edits the whole header: one the fields can't
    read stays in Visual with the reason, Save refuses it; fixed, Save writes it.
    """
    from ocram.examfolder import ExamInfo, config, init_exam
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))
    original = source.read_text(encoding="utf-8")

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Q8")
        await user.should_see("CS999-S27-Q")                     # the summary, folded
        user.find(marker="header-fold").elements.pop().value = True
        assert user.find(marker="header-code-in-title").elements.pop().value is True   # the user setting, on by default
        user.find(marker="header-code-in-title").elements.pop().value = False   # builds again (nothing edited yet)
        await user.should_see("Built: the proof-reading exam PDF", retries=200)
        from ocram.gui import app as A, settings
        assert settings.load()["code_in_title"] is False   # remembered
        A.CTX.settings["code_in_title"] = True             # back to the default, without a second build running
        settings.save(A.CTX.settings)                      # while the test goes on
        assert source.read_text(encoding="utf-8") == original
        user.find(marker="header-title").elements.pop().value = "Final"
        user.find(marker="header-date").elements.pop().value = "2026-12"      # not whole: not written
        user.find(marker="header-date").elements.pop().value = "2026-12-15"
        user.find(marker="header-code-language").elements.pop().value = "java"   # the exam's code language
        user.find(marker="header-exam-code").elements.pop().value = "f-1"   # a symbol: refused, not written
        user.find(marker="header-course-code").elements.pop().value = "cs998"   # capitalised, then written
        await user.should_see("CS998-S27-Q")
        user.find(marker="header-instructions").elements.pop().value = "extra"
        await user.should_see(marker="header-rules")
        user.find(marker="header-rules").elements.pop().value = "Calculators allowed.\nNo phones."
        user.find(marker="header-typst").elements.pop().value = True
        await user.should_see(marker="header-editor")
        code = user.find(marker="header-editor").elements.pop()
        good = code.value
        assert 'title: "Final"' in good and 'exam-code: "Q"' in good and 'code-language: "java"' in good
        code.value = good.replace("exam.with(", "exam.with([", 1)   # a bracket never closed
        await user.should_see(marker="header-problem")
        user.find(marker="save").click()
        await user.should_see("Not saved: the header")
        assert source.read_text(encoding="utf-8") == original
        await user.should_see("Q8")                                  # still the cards
        code.value = good
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")

    run_gui(tmp_path, scenario)
    from ocram import editor as E
    text = source.read_text(encoding="utf-8")
    blocks = E.parse(text)
    assert blocks[0].kind == "header"
    d = E.header_fields(text)
    assert d["course-code"] == "CS998" and d["title"] == "Final" and d["exam-code"] == "Q"
    assert d["date"] == "2026-12-15"
    assert "instructions: default-instructions[Calculators allowed.][No phones.]," in blocks[0].text
    # only the edited values changed: the template's comments kept
    assert blocks[0].text.count("//") == E.parse(original)[0].text.count("//")
    assert E.write(blocks[1:]) == E.write(E.parse(original)[1:])   # the questions untouched
    from ocram.gui import settings
    saved = settings.load()   # the rules kept for the other exams
    assert saved["my_rules"] == "Calculators allowed.\nNo phones."
    settings.save(saved | {"my_rules": ""})


def test_exam_editor_my_instructions(tmp_path):
    """The user's own rules and text (the settings) fill the empty field when chosen; the text
    saved with the file; a new exam starts with the rules."""
    from ocram import editor as E
    from ocram.examfolder import ExamInfo, init_exam
    from ocram.gui import settings
    before = settings.load()
    settings.save(before | {"my_rules": "Open book.", "my_own_text": "Old 'text'\nline 2"})
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        user.find(marker="header-fold").elements.pop().value = True
        user.find(marker="header-instructions").elements.pop().value = "extra"
        await user.should_see(marker="header-rules")
        assert user.find(marker="header-rules").elements.pop().value == "Open book."
        user.find(marker="header-instructions").elements.pop().value = "own"
        await user.should_see(marker="header-own")
        own = user.find(marker="header-own").elements.pop()
        assert own.value == "Old 'text'\nline 2"
        own.value = "New text"
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")

    try:
        run_gui(tmp_path, scenario)
        saved = settings.load()
        assert saved["my_own_text"] == "New text" and saved["my_rules"] == "Open book."
        assert "instructions: [New text]," in source.read_text(encoding="utf-8")
        new = init_exam(tmp_path / "other", "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027),
                        E.instructions_text(E.Instructions("extra", saved["my_rules"])))
        assert "  instructions: default-instructions[Open book.],\n" in new.read_text(encoding="utf-8")
    finally:
        settings.save(before)


def test_exam_editor_header_locked(tmp_path):
    """Once copies were made, the codes are read-only; Unlock, after a warning, makes them editable."""
    from ocram.examfolder import ExamInfo, config, init_exam, save_config
    init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))
    (tmp_path / "export").mkdir(exist_ok=True)
    (tmp_path / "export" / "quiz_copies_to_print.pdf").write_bytes(b"%PDF")   # the copies were made

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        user.find(marker="header-fold").elements.pop().value = True
        assert not user.find(marker="header-course-code").elements.pop().enabled
        assert user.find(marker="header-title").elements.pop().enabled
        user.find(marker="header-unlock").click()
        await user.should_see("copies already printed can't be read")
        (ok,) = [b for b in user.find(kind=ui.button, content="Unlock").elements
                 if "header-unlock" not in b._markers]   # the dialog's, not the header's
        UserInteraction(user, {ok}, None).click()
        await user.should_not_see(marker="header-unlock")
        assert user.find(marker="header-course-code").elements.pop().enabled

    run_gui(tmp_path, scenario)


def test_exam_editor(tmp_path):
    """Generation's exam editor: a field edited, a question added from the template's kinds, one
    moved and one removed, then Save writes the source (the old one in build/) and, with Build on
    save, makes both PDFs; a Typst error is shown on its question."""
    from ocram import editor as E
    from ocram.examfolder import ExamInfo, init_exam
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))
    original = source.read_text(encoding="utf-8")

    def titles():
        return [E.fields(b)["title"] for b in E.parse(source.read_text(encoding="utf-8")) if b.kind == "question"]

    first = titles()

    async def scenario(user: UserInteraction):
        await user.open("/generate")
        await user.should_see(marker="open-editor")   # card 2: building is done in the editor
        await user.should_see("Test · Quiz · Spring 2027")   # the exam's details, below the file name
        await user.should_see("Exam identifier: CS999-S27-Q")
        await user.should_not_see("Build proof-reading and solutions PDFs")
        user.find("Exam editor").click()
        await user.should_see("quiz.typ")
        await user.should_see("Q8")
        await user.should_see("Not built yet: Save with Build on save")   # the preview, before any build
        user.find(marker="q8-fold").elements.pop().value = True   # opened: its content under the card
        await user.should_see(marker="q8-0-solution")   # the essay's model answer
        assert user.find(marker="q8-0-pages").elements.pop().value == "1"
        title = title_field(user, "Multiple choice")
        title.value = "Data types"
        await user.should_see(marker="save-badge")
        user.find(marker="q2-fold").elements.pop().value = True   # its buttons: opened only
        user.find(marker="q2-down").click()            # Mark all that apply below Fill the gaps
        user.find(marker="q1-drag").trigger("dragstart")   # Data types dropped on Fill the gaps (now Q2):
        user.find(marker="q2-card").trigger("drop")        # after it, then back up with the arrow
        for fold in user.find(marker="q2-fold").elements:
            fold.value = True
        user.find(marker="q2-up").click()
        user.find(marker="q8-fold").elements.pop().value = True
        user.find(marker="q8-remove").click()          # Essay
        await user.should_see("Remove?")
        user.find(kind=ui.button, content="Remove").click()
        await user.should_not_see("Q8")
        user.find(marker="add-open-question").click()   # the menu at the end
        await user.should_see("Q8")
        user.find(marker="add-pagebreak").click()
        await user.should_see("Also in the solutions PDF")
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")
        assert titles() == ["Data types", first[2], first[1]] + first[3:7] + ["Open question"]
        assert source.read_text(encoding="utf-8").endswith("]\n\n#if not solutions { pagebreak() }\n")
        assert (tmp_path / "build" / "quiz.typ.bak").read_text(encoding="utf-8") == original
        build_and_save(user)
        await user.should_see("Built: the proof-reading exam PDF", retries=200)
        assert source.with_suffix(".pdf").exists() and source.with_name("quiz_solutions.pdf").exists()
        await asyncio.sleep(1)   # the buttons enabled again (the step's timer)
        await user.should_see(marker="preview", retries=20)   # the PDF built, beside the cards
        user.find(marker="solutions").elements.pop().value = True   # built and nothing edited: just shown
        await asyncio.sleep(0.2)
        assert "solutions=true" in user.find(marker="preview").elements.pop().props["src"]
        user.find(marker="solutions").elements.pop().value = False
        # a Typst error: shown on the question holding its line
        user.find(marker="q4-fold").elements.pop().value = True   # Several parts: Typst added after its sub-questions
        user.find(marker="q4-add-typst").click()
        await user.should_see(marker="q4-6-typst")   # after the intro (text, table, image) and its 3 sub-questions
        user.find(marker="q4-6-typst").elements.pop().value = "#nosuchfunction()"
        build_and_save(user)
        await user.should_see("unknown variable: nosuchfunction", retries=100)
        await asyncio.sleep(1.5)   # the page's tick
        mode = user.find(marker="mode").elements.pop()
        assert mode.value == "visual"   # a failed build doesn't switch views
        await user.should_see("unknown variable: nosuchfunction")   # the error is on its question
        # edited outside meanwhile: Save asks instead of overwriting
        title = title_field(user, "Data types")
        title.value = "Types"   # first: with unsaved edits, the page doesn't reload by itself
        source.write_text(source.read_text(encoding="utf-8") + "\n// edited outside\n", encoding="utf-8")
        user.find(marker="save").click()
        await user.should_see("The source changed on disk")
        assert source.read_text(encoding="utf-8").endswith("// edited outside\n")

    run_gui(tmp_path, scenario)


def test_stamp_kind():
    """The Stamp pen: one stroke a ~, two an X; a speck, a huge writing or three strokes nothing."""
    from ocram.gui.grade_page import stamp_kind
    assert stamp_kind(1, 6, 4) == "~"
    assert stamp_kind(2, 6, 6) == "X"
    assert stamp_kind(3, 6, 6) is None
    assert stamp_kind(1, 0.5, 0.5) is None
    assert stamp_kind(2, 60, 5) is None


def test_stamp_images_are_findable(work):
    """On the tablet every answer image carries the key the Stamp pen's writing is sent with."""
    async def scenario(user):
        await user.open("/grade?item=2&copy=2&touch=1")
        await user.should_see("Copy 2")
        set_tool(user, "stamp")
        keyed = [e for e in user.find(ui.interactive_image).elements if "data-stamp" in e.props]
        assert keyed
    run_gui(work, scenario)


def test_stamp_pen_tap_on_a_gap_opens_its_bar(work, tmp_path):
    """The Stamp pen (tablet): a tap (one dot) inside a gap with a blue zigzag opens the gap's
    X / ~ / tick bar, as a tap of any other tool does; no mark is placed."""
    import re
    from nicegui.events import GenericEventArguments
    own = copy_exam(work, tmp_path)
    s = Store(own)
    with s.db:   # every gap transcribed wrong: each has its blue zigzag
        part = s.db.execute("SELECT part FROM crops WHERE copy = 1 AND question = '2'").fetchone()["part"]
        s.db.executemany("INSERT OR REPLACE INTO transcriptions (copy, question, part, n, text, model, prompt_version) "
                         "VALUES (1, '2', ?, ?, 'zzz', 'fake', '0')", [(part, n) for n in range(1, 9)])
        s.db.execute("DELETE FROM gap_reviews WHERE copy = 1 AND question = '2'")
    s.close()
    sql = "SELECT * FROM marks WHERE copy = 1 AND question = '2' AND source = 'manual'"
    before = len(query(own, sql))

    async def scenario(user):
        await user.open("/grade?item=2&copy=1&touch=1")
        await user.should_see(marker="gap-list")
        set_tool(user, "stamp")
        for _ in range(40):   # the overlay comes after the image
            image = next((e for e in user.find(ui.interactive_image).elements
                          if "data-stamp" in e.props and "omr-zigzag" in (e.content or "")), None)
            if image is not None:
                break
            await asyncio.sleep(0.1)
        assert image is not None
        x0, y0, x1, y1 = map(float, re.search(r'data-box="([^"]+)"', image.content).group(1).split(","))
        layout = user.client.layout
        # what the page's script sends for a pen tap (stamp_script, emitEvent('omr_stamp')), at the gap's middle
        with layout:
            for listener in [v for v in layout._event_listeners.values() if v.type == "omr_stamp"]:
                listener.handler(GenericEventArguments(sender=layout, client=user.client, args={
                    "key": int(image.props["data-stamp"]), "n": 1, "cx": (x0 + x1) / 2, "cy": (y0 + y1) / 2,
                    "w": 0.001, "h": 0.001}))
        await user.should_see(marker="gap-bar")
    run_gui(own, scenario)
    assert len(query(own, sql)) == before


def test_home_screen_entry(work):
    """The manifest and the blue icons (Add to Home Screen on the tablet; plain HTTP: no install offer)."""
    import cv2
    import numpy as np

    async def scenario(user):
        manifest = (await user.http_client.get("/manifest.webmanifest")).json()
        assert manifest["start_url"] == "/grade" and manifest["display"] == "standalone"
        for icon in manifest["icons"]:
            png = (await user.http_client.get(icon["src"])).content
            img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
            assert img.shape[:2] == (int(icon["sizes"].split("x")[0]),) * 2
            assert img[3, 3, 0] > img[3, 3, 2]            # blue (BGR) in the corner
        assert (await user.http_client.get("/apple-touch-icon.png")).status_code == 200
    run_gui(work, scenario)


def test_aggregate_card_and_page(work):
    """The home screen's Aggregate card leads to its page; an exam folder that isn't graded is refused."""
    async def scenario(user):
        await user.open("/")
        await user.should_see("Aggregate")
        await user.open("/aggregate")
        await user.should_see("Add exam")
        await user.should_see("Merge by name")
        await user.should_see("Add at least one exam.")
    run_gui(work, scenario)


def test_life_hearts():
    """The hearts life bar: always 10 hearts, one per error point (grey past the budget), lost from the right, by halves."""
    from ocram.gui.grade_page import life_hearts
    red = lambda h: h.count("#C10015")
    assert life_hearts(0, 3, 3).count("<svg") == 10 and red(life_hearts(0, 3, 3)) == 0   # 7 grey
    assert life_hearts(0, 3, 3).count("#D1D5DB") == 7 * 40
    assert red(life_hearts(0.5, 3, 3)) == 20          # half a heart
    assert red(life_hearts(3, 3, 3)) == 3 * 40        # all lost
    assert red(life_hearts(5, 3, 3)) == 3 * 40        # past the budget
    many = life_hearts(7, 20, 3)                      # beyond 10: each heart is worth two points
    assert many.count("<svg") == 10 and red(many) == 3.5 * 40

def test_exam_editor_convert(tmp_path):
    """Convert, the Chat tab: a chat's answer pasted, Check shows each question (the comment of
    #fill-gaps removed, a question without #correct with its reason); Append with it adds the
    questions to the editor, Save refusing the broken one (left unsaved, to fix); fixed in the
    answer, Append to exam without Check adds them after the last question (cleaned), saves and
    builds."""
    from ocram import convert, editor as E
    from ocram.examfolder import ExamInfo, init_exam
    from ocram.gui import settings
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027), empty=True)
    before = source.read_text(encoding="utf-8")
    answer = ('Here it is:\n```typst\n#question-block(title: "Loops")[\n'
              '  #fill-gaps[A loop that never ends is an #blank[infinite] loop.][- infinite]\n]\n\n'
              '#question-block(title: "Bad")[\n  #multiple-choice[Which?][\n    - a\n    - b\n  ]\n]\n```\n')

    async def convert_with(user: UserInteraction, text: str) -> None:
        user.find(marker="convert").click()
        await user.should_see("Copy prompt")
        await user.should_see(convert.guide_file(True)[0])
        user.find(marker="convert-answer").elements.pop().value = text
        user.find(marker="convert-check").click()
        await user.should_see("comment block of #fill-gaps removed", retries=50)
        user.find(marker="convert-append").click()

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await convert_with(user, answer)
        await user.should_see("Not saved", retries=50)
        assert source.read_text(encoding="utf-8") == before
        await user.open("/generate/edit")   # left without saving
        user.find(marker="convert").click()
        await user.should_see("Copy prompt")
        user.find(marker="convert-answer").elements.pop().value = answer.replace("    - a", "    - #correct[a]")
        user.find(marker="convert-append-now").click()   # without Check
        await user.should_see("Built: the proof-reading exam PDF", retries=200)

    try:
        settings.save(settings.DEFAULTS | {"editor_build_on_save": False})
        run_gui(tmp_path, scenario)
        text = source.read_text(encoding="utf-8")
        assert "#blank[infinite] loop.]\n]" in text and "[- infinite]" not in text
        blocks = [b for b in E.parse(text) if b.kind == "question"]
        assert [E.fields(b)["title"] for b in blocks][-2:] == ["Loops", "Bad"]
    finally:
        settings.save(settings.DEFAULTS | {"editor_build_on_save": False})

def test_exam_editor_clear(tmp_path):
    """Clear, confirmed: only the header is left in the editor, written by Save."""
    from ocram import editor as E
    from ocram.examfolder import ExamInfo, init_exam
    from ocram.gui import settings
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))
    header = next(b for b in E.parse(source.read_text(encoding="utf-8")) if b.kind == "header").text

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Q3")
        user.find(marker="clear").click()
        await user.should_see("Clear the exam?")
        user.find(marker="clear-confirm").click()
        await user.should_see(marker="save-badge")
        await user.should_not_see("Q3")
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")

    try:
        settings.save(settings.DEFAULTS | {"editor_build_on_save": False})
        run_gui(tmp_path, scenario)
        text = source.read_text(encoding="utf-8")
        assert text.startswith(header) and [b.kind for b in E.parse(text) if b.kind != "glue"] == ["header"]
    finally:
        settings.save(settings.DEFAULTS | {"editor_build_on_save": False})

def test_exam_editor_free_content(tmp_path):
    """Free content at the root: Add free content at the end, a Text box in it, saved after the
    last question; read back as a free content card."""
    from ocram import editor as E
    from ocram.examfolder import ExamInfo, init_exam
    from ocram.gui import settings
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))
    blocks = E.parse(source.read_text(encoding="utf-8"))
    k = len(E.insert(blocks, len(blocks), E.Block("free", ""))) - 1   # the new block's index

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see("Q3")
        user.find(marker="add-free").click()
        await user.should_see(marker=f"block{k}-add-text")
        user.find(marker=f"block{k}-add-text").click()
        await user.should_see(marker=f"block{k}-0-text")
        user.find(marker=f"block{k}-0-text").elements.pop().value = "Write one *script* for Part 2."
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")
        await user.open("/generate/edit")
        await user.should_see("Free content")

    try:
        settings.save(settings.DEFAULTS | {"editor_build_on_save": False})
        run_gui(tmp_path, scenario)
        text = source.read_text(encoding="utf-8")
        assert text.endswith("]\n\nWrite one *script* for Part 2.\n")
        assert E.parse(text)[-1].kind == "free"
    finally:
        settings.save(settings.DEFAULTS | {"editor_build_on_save": False})

def test_exam_editor_convert_details(tmp_path):
    """Convert: an answer with the exam's header (the complete prompt): the popup lists its details,
    and the dialog's switch, on, writes its course and title into the exam's header on Append."""
    from ocram import editor as E
    from ocram.examfolder import ExamInfo, init_exam
    from ocram.gui import settings
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027), empty=True)
    answer = ('#show: exam.with(course: "Python 101", title: "Midterm")\n\n'
              '#question-block(title: "Loops")[\n  #open-question[Why?][Because.]\n]\n')

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        user.find(marker="convert").click()
        await user.should_see("Copy prompt")
        user.find(marker="convert-answer").elements.pop().value = answer
        user.find(marker="convert-check").click()
        await user.should_see(marker="convert-details-found", retries=50)
        user.find(marker="convert-append").click()
        await user.should_see("Built: the proof-reading exam PDF", retries=200)

    try:
        settings.save(settings.DEFAULTS | {"editor_build_on_save": False})
        run_gui(tmp_path, scenario)
        args = E.header_args(source.read_text(encoding="utf-8"))
        assert (E.header_string(args["course"]), E.header_string(args["title"])) == ("Python 101", "Midterm")
    finally:
        settings.save(settings.DEFAULTS | {"editor_build_on_save": False})

def test_exam_editor_wrap(tmp_path):
    """A sub-question at the root: a raw card with the reason and Wrap, which makes it a question."""
    from ocram import editor as E
    from ocram.examfolder import ExamInfo, init_exam
    from ocram.gui import settings
    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027), empty=True)
    source.write_text(source.read_text(encoding="utf-8") + "\n#open-question[Why?][Because.]\n", encoding="utf-8")
    k = next(i for i, b in enumerate(E.parse(source.read_text(encoding="utf-8"))) if b.reason == E.OUTSIDE)

    async def scenario(user: UserInteraction):
        await user.open("/generate/edit")
        await user.should_see(marker=f"block{k}-wrap")
        user.find(marker=f"block{k}-wrap").click()
        await user.should_see(marker="q1-card")
        user.find(marker="save").click()
        await user.should_see("Saved quiz.typ")

    try:
        settings.save(settings.DEFAULTS | {"editor_build_on_save": False})
        run_gui(tmp_path, scenario)
        assert source.read_text(encoding="utf-8").endswith(
            '#question-block(title: "Question")[\n  #open-question[Why?][Because.]\n]\n')
    finally:
        settings.save(settings.DEFAULTS | {"editor_build_on_save": False})

def test_zero_overlay():
    """0 points on screen: an answer of one line struck through, of several lines crossed out like
    a sketch; a fill the gaps each gap struck (its text block is several lines tall); the bubbles
    of a multiple choice: "0 points" written."""
    from ocram.gui.answer_views import View
    from ocram.gui.grade_page import zero_overlay
    one = View(Path("a.png"), 1, 20, 50, 150, 13.5, 1)   # one line, with the crop's margins
    many = View(Path("a.png"), 1, 20, 50, 150, 36, 1)
    assert zero_overlay(one).count("<line") == 1 and "<path" not in zero_overlay(one)
    assert "<path" in zero_overlay(many) and "<line" not in zero_overlay(many)
    assert "0 points" in zero_overlay(View(Path("a.png"), 1, 20, 50, 150, 20, 0))
    import types
    from ocram.gui import app as A
    saved, A.CTX.layout = A.CTX.layout, types.SimpleNamespace(gap_pad_mm=0)
    try:   # a fill the gaps, its whole text block (several lines tall): each gap struck, no cross
        block = View(Path("a.png"), 1, 20, 50, 150, 36, 1, gaps=[View(Path("g.png"), 1, 40, 60, 30, 7.5, 2),
                                                                View(Path("g.png"), 1, 40, 70, 30, 7.5, 3)])
        assert zero_overlay(block).count("<line") == 2 and "<path" not in zero_overlay(block)
    finally:
        A.CTX.layout = saved


def test_aggregate_exam_rows_are_draggable(work, monkeypatch):
    """The exams of the Aggregate page: a row has a drag handle, dropped on another row it moves there and the
    order is remembered (the exams are faked: no graded folders needed)."""
    from ocram import aggregate as agg
    from ocram.gui import settings
    a, b = work / "exam-a", work / "exam-b"
    fake = lambda folders, by_name=True: agg.Aggregate([f.name for f in folders], ["first_name", "last_name", "identifier"]
                                                      + [f.name for f in folders], [], folders=list(folders))
    monkeypatch.setattr(agg, "aggregate", fake)
    monkeypatch.setattr(agg, "exam_details", lambda folder: agg.ExamDetails(code=folder.name))
    settings.save(settings.DEFAULTS | {"aggregate_exams": f"50\t{a}\n50\t{b}"})

    async def scenario(user):
        await user.open("/aggregate")
        await user.should_see("exam-a")
        by_id = lambda marker: sorted(user.find(marker=marker).elements, key=lambda e: e.id)
        handles, rows = by_id("aggregate-drag"), by_id("aggregate-row")
        assert len(handles) == len(rows) == 2
        UserInteraction(user, {handles[0]}, None).trigger("dragstart")
        UserInteraction(user, {rows[1]}, None).trigger("drop")
        await asyncio.sleep(1)
        assert settings.load()["aggregate_order"].splitlines() == [f"exam:{b}", f"exam:{a}"]   # the columns' order
    try:
        run_gui(work, scenario)
    finally:
        settings.save(settings.DEFAULTS)


def test_aggregate_update_rereads(work, monkeypatch):
    """Update, at the right of the Exams card's buttons: the exams' folders are read again, the table shows the
    new scores (the exams are faked: the second read gives another score)."""
    from ocram import aggregate as agg
    from ocram.gui import settings
    a = work / "exam-a"
    reads = []

    def fake(folders, by_name=True):
        reads.append(1)
        score = "80.00" if len(reads) == 1 else "91.00"
        return agg.Aggregate(["exam-a"], ["first_name", "last_name", "identifier", "exam-a"],
                             [["Ann", "Lee", "x", score]], percents=[[float(score)]], keys=["k1"], folders=[a])
    monkeypatch.setattr(agg, "aggregate", fake)
    monkeypatch.setattr(agg, "exam_details", lambda folder: agg.ExamDetails(code=folder.name))
    settings.save(settings.DEFAULTS | {"aggregate_exams": f"50\t{a}"})

    async def scenario(user):
        await user.open("/aggregate")
        await user.should_see(marker="aggregate-table")
        score = lambda: user.find(marker="aggregate-table").elements.pop().rows[0]["c3"]   # the exam's column
        assert score().startswith("80")
        n = len(reads)
        user.find(marker="aggregate-update").click()
        await asyncio.sleep(0.5)
        assert score().startswith("91") and len(reads) == n + 1
    try:
        run_gui(work, scenario)
    finally:
        settings.save(settings.DEFAULTS)


def test_aggregate_weighted_item(work, monkeypatch):
    """Add item: a dialog with a name, a default score and a weight adds a column with the default for every
    student; a score typed for one student changes their w.sum. (The exams are faked.)"""
    from ocram import aggregate as agg
    from ocram.gui import settings
    a = work / "exam-a"
    table = agg.Aggregate(["exam-a"], ["first_name", "last_name", "identifier", "exam-a"],
                          [["Ann", "Lee", "x", "80.00"], ["Bo", "Kim", "y", "60.00"]], percents=[[80.0], [60.0]],
                          keys=["k1", "k2"], folders=[a])
    monkeypatch.setattr(agg, "aggregate", lambda folders, by_name=True: table)
    monkeypatch.setattr(agg, "exam_details", lambda folder: agg.ExamDetails(code=folder.name))
    settings.save(settings.DEFAULTS | {"aggregate_exams": f"50\t{a}"})

    async def scenario(user):
        await user.open("/aggregate")
        await user.should_see("exam-a")
        user.find(marker="aggregate-add-item").click()
        await user.should_see("Add graded item")
        user.find(marker="aggregate-item-name").elements.pop().value = "Participation"
        user.find(marker="aggregate-item-add").click()
        await user.should_see(marker="aggregate-item-score")   # the item's row, with its default score to edit
        assert settings.load()["aggregate_items"] == "10\t100\tParticipation\t0\t0\t"   # not shown in the charts, not attendance, no date
        await user.should_see(marker="aggregate-table")

        def sums():   # the w.sum column of the table (its cells aren't elements of the page)
            return [r["c5"] for r in user.find(marker="aggregate-table").elements.pop().rows]
        assert sums() == ["50.0", "40.0"]   # shown to 0.1; (50 * 80 + 10 * 100) / 100, (50 * 60 + 10 * 100) / 100
        grid = user.find(marker="aggregate-table").elements.pop()
        UserInteraction(user, {grid}, None).trigger("item_value", {"key": "k1", "index": 0, "value": "50"})
        await asyncio.sleep(0.5)
        assert sums() == ["45.0", "40.0"]   # (50 * 80 + 10 * 50) / 100
        assert settings.load()["aggregate_values"] == "Participation\tk1\t50"
        user.find(marker="aggregate-item-score").elements.pop().value = 20   # the default: Bo follows, Ann keeps her 50
        await asyncio.sleep(0.5)
        assert sums() == ["45.0", "32.0"] and settings.load()["aggregate_items"] == "10\t20\tParticipation\t0\t0\t"
        user.find(marker="aggregate-item-charts").elements.pop().value = True   # shown in the charts now
        await asyncio.sleep(0.3)
        assert settings.load()["aggregate_items"] == "10\t20\tParticipation\t1\t0\t"
    try:
        run_gui(work, scenario)
    finally:
        settings.save(settings.DEFAULTS)


def test_aggregate_edit_item_loads_values_and_follows_the_rename(work, monkeypatch):
    """The edit button of an item reopens its dialog with the values loaded; Save changes the item, and the scores
    typed for students follow a new name."""
    from ocram import aggregate as agg
    from ocram.gui import settings
    a = work / "exam-a"
    table = agg.Aggregate(["exam-a"], ["first_name", "last_name", "identifier", "exam-a"],
                          [["Ann", "Lee", "x", "80.00"]], percents=[[80.0]], keys=["k1"], folders=[a])
    monkeypatch.setattr(agg, "aggregate", lambda folders, by_name=True: table)
    monkeypatch.setattr(agg, "exam_details", lambda folder: agg.ExamDetails(code=folder.name))
    settings.save(settings.DEFAULTS | {"aggregate_exams": f"50\t{a}", "aggregate_items": "10\t70\tQuiz\t0\t0\t2026-02-01",
                                       "aggregate_values": "Quiz\tk1\t55"})

    async def scenario(user):
        await user.open("/aggregate")
        await user.should_see(marker="aggregate-item-edit")
        await asyncio.sleep(0.5)   # the page's first refresh (the exams read after it shows) is done
        user.find(marker="aggregate-item-edit").click()
        await asyncio.sleep(0.5)
        latest = lambda marker: max(user.find(marker=marker).elements, key=lambda e: e.id)
        assert latest("aggregate-item-name").value == "Quiz" and latest("aggregate-item-default").value == 70
        assert latest("aggregate-item-weight").value == 10 and latest("aggregate-item-date").value == "2026-02-01"
        latest("aggregate-item-name").value = "Quiz 1"
        latest("aggregate-item-weight").value = 25
        UserInteraction(user, {latest("aggregate-item-save")}, None).click()
        await asyncio.sleep(0.5)
        assert settings.load()["aggregate_items"] == "25\t70\tQuiz 1\t0\t0\t2026-02-01"
        assert settings.load()["aggregate_values"] == "Quiz 1\tk1\t55"   # the typed score follows the new name
    try:
        run_gui(work, scenario)
    finally:
        settings.save(settings.DEFAULTS)


def test_aggregate_items_among_exams_attendance_last(work, monkeypatch):
    """A graded item with a date goes among the exams by date, one without goes after them; the attendance item
    is not in the list but fixed under it, after a line, whatever is added."""
    from ocram import aggregate as agg
    from ocram.gui import settings
    a, b = work / "exam-a", work / "exam-b"
    dates = {"exam-a": "2026-01-10", "exam-b": "2026-03-10"}
    table = agg.Aggregate(["exam-a", "exam-b"], ["first_name", "last_name", "identifier", "exam-a", "exam-b"],
                          [["Ann", "Lee", "x", "80.00", "70.00"]], percents=[[80.0, 70.0]], keys=["k1"],
                          folders=[a, b])
    monkeypatch.setattr(agg, "aggregate", lambda folders, by_name=True: table)
    monkeypatch.setattr(agg, "exam_details", lambda folder: agg.ExamDetails(code=folder.name, date=dates[folder.name]))
    settings.save(settings.DEFAULTS | {"aggregate_exams": f"50\t{a}\n50\t{b}"})

    async def scenario(user):
        await user.open("/aggregate")
        await user.should_see("exam-a")

        latest = lambda marker: max(user.find(marker=marker).elements, key=lambda e: e.id)   # a closed dialog stays in the page

        async def add(button, name, date=None):
            user.find(marker=button).click()
            await asyncio.sleep(0.5)
            latest("aggregate-item-name").value = name
            if date:
                latest("aggregate-item-date").value = date
            UserInteraction(user, {latest("aggregate-item-add")}, None).click()
            await asyncio.sleep(0.5)
        await add("aggregate-add-attendance", "Presence")
        await add("aggregate-add-item", "Quiz", "2026-02-01")   # between the two exams
        await add("aggregate-add-item", "Homework")             # no date: after the exams, before the attendance
        assert settings.load()["aggregate_order"].splitlines() == [
            f"exam:{a}", "item:Quiz", f"exam:{b}", "item:Homework"]   # the attendance item isn't in the list
        assert len(user.find(marker="aggregate-drag").elements) == 4   # every row of the list has a handle
        assert len(user.find(marker="aggregate-item-row").elements) == 2 + 1   # Quiz, Homework and the fixed Presence row
        assert settings.load()["aggregate_items"].splitlines()[1].endswith("\t2026-02-01")
        head = user.find(marker="aggregate-table").elements.pop().columns
        assert [c["label"] for c in head][:8] == ["first name", "last name", "exam-a", "Quiz", "exam-b", "Homework",
                                                 "Presence", "w.sum"]
    try:
        run_gui(work, scenario)
    finally:
        settings.save(settings.DEFAULTS)


def test_aggregate_add_several_exams(work, monkeypatch):
    """Add exam: the folder dialog takes several folders (a click adds or takes off), Choose adds them all."""
    from ocram import aggregate as agg
    from ocram.gui import settings
    for name in ("ex-a", "ex-b", "ex-c"):
        (work / name).mkdir()
    monkeypatch.setattr(agg, "exam_problem", lambda folder: "")
    monkeypatch.setattr(agg, "exam_details", lambda folder: agg.ExamDetails(code=folder.name))
    monkeypatch.setattr(agg, "aggregate", lambda folders, by_name=True: agg.Aggregate(
        [f.name for f in folders], ["first_name", "last_name", "identifier"] + [f.name for f in folders], [],
        folders=list(folders)))
    settings.save(settings.DEFAULTS | {"exams_root": str(work)})

    async def scenario(user):
        await user.open("/aggregate")
        await user.should_see("Add exam")
        user.find("Add exam").click()
        await user.should_see("Click folders to select several")
        for name in ("ex-a", "ex-b", "ex-c", "ex-c"):   # the last click takes ex-c off again
            user.find(marker=f"entry-{name}").click()
        await user.should_see("Choose 2")
        user.find("Choose 2").click()
        await asyncio.sleep(1)
        lines = settings.load()["aggregate_exams"].splitlines()
        assert [line.split("\t")[1] for line in lines] == [str(work / "ex-a"), str(work / "ex-b")]
    try:
        run_gui(work, scenario)
    finally:
        settings.save(settings.DEFAULTS)


def test_aggregate_insights_dialog(work, monkeypatch):
    """Insights: the best, worst and most zeroed question across the exams, and the grading time."""
    from ocram import aggregate as agg
    from ocram.gui import settings
    a = work / "exam-a"
    table = agg.Aggregate(["exam-a"], ["first_name", "last_name", "identifier", "exam-a"],
                          [["Ann", "Lee", "x", "80.00"]], percents=[[80.0]], keys=["k1"], folders=[a])
    monkeypatch.setattr(agg, "aggregate", lambda folders, by_name=True: table)
    monkeypatch.setattr(agg, "exam_details", lambda folder: agg.ExamDetails(code=folder.name))
    q = lambda label, mean, nonzero, zeros: agg.QuestionStat("exam-a", label, "", mean, nonzero, zeros, 10,
                                                             f"What does {label} print?")
    monkeypatch.setattr(agg, "exam_insights", lambda folder: agg.ExamInsights(
        "exam-a", [q("Q1", 90.0, 90.0, 0), q("Q2", 20.0, 40.0, 5)], 3900.0))
    settings.save(settings.DEFAULTS | {"aggregate_exams": f"50\t{a}"})

    async def scenario(user):
        await user.open("/aggregate")
        await user.should_see(marker="aggregate-insights")
        await asyncio.sleep(0.5)
        user.find(marker="aggregate-insights").click()
        await user.should_see("Best answered question")
        await user.should_see("exam-a - Q1")          # the best
        await user.should_see("40.0% on average over the answers that got points")   # the worst: Q2
        await user.should_see("5 of 10 answers got 0 points (50%)")
        await user.should_see("Total: 1 h 05 min")
        await user.should_see("What does Q1 print?")      # the beginning of each reported question's text
        await user.should_see("What does Q2 print?")
    try:
        run_gui(work, scenario)
    finally:
        settings.save(settings.DEFAULTS)


def test_score_override_in_results(work, tmp_path):
    """Results' Score override column, right of the calculated score: a typed score is saved, is the final one
    (the letter follows it) and the calculated score stays in its column; an empty value clears it."""
    from ocram.gui.grading_scale import exam_grading, final_letters
    work = copy_exam(work, tmp_path)   # its own copy, students confirmed: doesn't depend on the order of the tests
    store = Store(work)
    copy = store.copies()[0]

    async def scenario(user):
        await user.open("/results")
        await user.should_see(kind=ui.table, retries=30)
        find = lambda: next(t for t in user.find(kind=ui.table).elements
                            if not t.is_deleted and any(c["name"] == "score_override" for c in t.columns))
        names = [c["name"] for c in find().columns]
        assert names.index("score_override") == names.index("score") + 1   # just right of the calculated score
        calculated = next(r for r in find().rows if r["copy"] == copy)["score"]
        UserInteraction(user, {find()}, None).trigger("score_override", {"copy": copy, "value": "12.5"})
        assert g.score_overrides(Store(work)) == {copy: 12.5}
        scores = {c: g.sheet_score(store, c) for c in store.copies()}
        assert scores[copy].percent == 12.5 and scores[copy].calculated_graded_percent != 12.5
        assert final_letters(store, exam_grading()[0], scores)[copy]   # a letter, from the typed score
        await asyncio.sleep(0.5)   # the page is drawn again from the store
        row = next(r for r in find().rows if r["copy"] == copy)
        assert row["score"] == calculated and row["score_override"] == 12.5   # the calculated one stays
        UserInteraction(user, {find()}, None).trigger("score_override", {"copy": copy, "value": ""})
        assert g.score_overrides(Store(work)) == {}
    run_gui(work, scenario)


def test_bookmarks_button_in_grading_and_compare(work, tmp_path):
    """The bookmark toggle (left of Manual score, and left of the bolt in Compare) is kept in the store."""
    own = copy_exam(work, tmp_path)
    sql = "SELECT * FROM bookmarks WHERE question = '10'"

    async def scenario(user):
        await user.open("/grade?item=10&copy=1")
        await user.should_see("Copy 1/")
        user.find(marker="bookmark").click()
        assert [r["copy"] for r in query(own, sql)] == [1]
        user.find(kind=ui.switch, content="Compare").click()
        await user.should_see("Copy 2", kind=ui.label)
        user.find(marker="bookmark-2").click()
        assert sorted(r["copy"] for r in query(own, sql)) == [1, 2]
        user.find(marker="bookmark-2").click()                 # off again
        assert [r["copy"] for r in query(own, sql)] == [1]
        zeros = "SELECT * FROM marks WHERE copy = 2 AND question = '10' AND kind = '0'"
        before = len(query(own, zeros))
        user.find(marker="zero-2").click()                     # the 0 points button (it was a switch)
        await asyncio.sleep(0.2)
        assert len(query(own, zeros)) == before + (0 if before else 1)
        user.find(marker="zero-2").click()                     # and off again
        await asyncio.sleep(0.2)
        assert len(query(own, zeros)) == (1 if before else 0)
        await user.open("/export")
        await user.should_see("Bookmarked answers")
        await user.should_see("1 bookmarked answer.")
    run_gui(own, scenario)


def test_compare_keeps_the_question_card_in_view(work, tmp_path):
    """Compare: the question card (Q: question and solution) is sticky; back to one copy, it scrolls again."""
    own = copy_exam(work, tmp_path)

    async def scenario(user):
        await user.open("/grade?item=2&copy=1")
        await user.should_see("Copy 1/")
        holder = lambda: user.find(marker="info-holder").elements.pop()
        assert "omr-sticky-info" not in holder().classes
        user.find(kind=ui.switch, content="Compare").click()
        await asyncio.sleep(0.2)
        assert "omr-sticky-info" in holder().classes
        user.find(kind=ui.switch, content="Compare").click()
        await asyncio.sleep(0.2)
        assert "omr-sticky-info" not in holder().classes
    run_gui(own, scenario)


def test_folded_solution_line_spaces_the_gaps():
    import sqlite3
    from ocram.gui.grade_page import solution_line_html
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE math (formula TEXT PRIMARY KEY, mathml TEXT NOT NULL)")
    html = solution_line_html(db, "0.98\n\n```\n0.52\n```\na < b")
    assert html.count("margin: 0 0.6em") == 2 and "0.98" in html and "0.52" in html and "a &lt; b" in html


def test_bookmarks_export_needs_no_finished_grading(work, tmp_path):
    """The bookmarks PDF can be exported while answers are still to grade (the other exports wait)."""
    own = copy_exam(work, tmp_path)
    store = Store(own)
    g.set_bookmark(store, 1, g.items(store)[0], True)
    store.close()

    async def scenario(user):
        await user.open("/export")
        await user.should_see("1 bookmarked answer.")
        assert "disable" not in user.find(marker="export-bookmarks").elements.pop().props
    run_gui(own, scenario)


def test_exam_copies_step_says_how_many_copies_were_exported(tmp_path):
    """The "Exam copies" step of the process list says "exported N copies" (1: "copy"): N from the snapshot, else
    the copies PDF's pages over the proof-reading exam PDF's."""
    import json
    import zipfile

    import pymupdf
    from ocram.examfolder import ExamInfo, init_exam, print_pdf
    from ocram.gui.generate import copies_count, process
    from ocram.snapshot import EXAM_JSON

    source = init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027))
    from ocram.build import build
    build(source)
    build(source, True)
    compiled = source.with_suffix(".pdf")
    pages = pymupdf.open(compiled).page_count
    copies = print_pdf(source)
    copies.parent.mkdir(exist_ok=True)
    doc = pymupdf.open()
    for _ in range(3):                                   # three copies' pages, no snapshot yet
        doc.insert_pdf(pymupdf.open(compiled))
    doc.save(copies)
    assert copies_count(tmp_path, copies, compiled) == 3
    note = next(s[3] for s in process(tmp_path) if s[1] == "Exam copies")
    assert note == "exported 3 copies"
    with zipfile.ZipFile(tmp_path / "quiz_CS999-S27_snapshot_20261113-000000.zip", "w") as z:   # the snapshot's count
        z.writestr(EXAM_JSON, json.dumps({"copies": 1, "print_pdf": copies.relative_to(tmp_path).as_posix()}))
    assert copies_count(tmp_path, copies, compiled) == 1
    assert next(s[3] for s in process(tmp_path) if s[1] == "Exam copies") == "exported 1 copy"


def test_page_mode_includes_a_one_page_essay(monkeypatch):
    """An answer area about as tall as the page, alone, is an item of answer pages (a one-page essay: the
    transcription and comment panel); a short area, or a drawing, is not."""
    from pathlib import Path
    from types import SimpleNamespace
    from ocram.gui import answer_views as AV
    monkeypatch.setattr(AV.CTX, "layout", SimpleNamespace(height=297.0), raising=False)

    def item(n_areas: int):
        return SimpleNamespace(areas=tuple(("", "") for _ in range(n_areas)))

    def view(n: int, h: float, page: int = 2, sketch: bool = False):
        return AV.View(Path("x.png"), page, 10, 20, 190, h, n, sketch)
    assert AV.page_mode(item(1), [view(1, 250)])                                    # one page
    assert AV.page_mode(item(2), [view(1, 250, 2), view(2, 250, 3)])                # several pages
    assert not AV.page_mode(item(1), [view(1, 60)])                                 # lines: short
    assert not AV.page_mode(item(1), [view(1, 250, sketch=True)])                   # a drawing
    assert not AV.page_mode(item(2), [view(1, 250, 2), view(2, 250, 2)])            # same page twice
    assert not AV.page_mode(item(1), [])


def test_process_export_rows(work, tmp_path, monkeypatch):
    """The Process panel's Export results: a PDF and an HTML row, each with its own state; the father is
    green once one is done; HTML exported without a password is amber, with a note."""
    from ocram.gui import app as A, scanread
    from ocram.export.htmlexport import HTML_DIR
    copy_exam(work, tmp_path)
    rows = {r[1]: r for r in scanread.process(tmp_path)}
    assert rows["PDF"][0] == rows["HTML"][0] == 1 and rows["Export results"][0] == 0
    assert rows["Export results"][2] == "todo"
    (tmp_path / "export" / HTML_DIR).mkdir(parents=True, exist_ok=True)
    (tmp_path / "export" / HTML_DIR / "a.html").write_text("<html></html>")
    monkeypatch.setattr(scanread, "html_export_state", lambda *a, **k: "current")
    monkeypatch.setitem(A.CTX.settings, "html_password", True)
    rows = {r[1]: r for r in scanread.process(tmp_path)}
    assert rows["HTML"][2] == "done" and rows["Export results"][2] == "done"
    monkeypatch.setitem(A.CTX.settings, "html_password", False)
    rows = {r[1]: r for r in scanread.process(tmp_path)}
    assert rows["HTML"][2] == "warning" and "without password" in rows["HTML"][3]
    assert rows["Export results"][2] == "warning"
