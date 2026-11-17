"""Part 3 on synthetic filled-in CP1 sheets. The vision model is replaced by fakes:
these tests check the pipeline (passes, matching, marks, flags, re-runs), not the model.
"""

import json
import shutil
from pathlib import Path

import numpy as np
import pymupdf
import pytest

from ocram import grading as g
from ocram.ident import distance, rank
from ocram.items import parse_items
from ocram.layout import load_layout
from ocram.ollama import Ollama
from ocram.printing import make_print_pdf, read_copies, write_copies
from ocram.read import apply_printed, parse_item_list, run_read
from ocram.roster import (DEFAULT_LABEL, Student, guess_columns, load_roster, propose_label, read_table,
                        sheet_names, students_from, write_roster)
from ocram.scan import run_scan
from ocram.scanio import read_png, write_png
from ocram.store import Store
from synth import mark_bubbles, render, scan_page, write_identity

# test exam: a programming midterm (CP1) with its build outputs
DATA = Path(__file__).with_name("data")
LAYOUT = DATA / "midterm_CP1-Fall2026.omr.csv"
SOURCE = DATA / "midterm_CP1-Fall2026.typ"
FAST, STRONG = "qwen3.5:4b", "qwen3.5:9b"

ROSTER = [("Ana", "Lopez", "ana.lopez26@example.edu"),
          ("Bob", "Marino", "bob.marino26@example.edu"),
          ("Chiara", "De Santis", "chiara.desantis26@example.edu"),
          ("Dario", "Rossi", "dario.rossi26@example.edu"),
          ("Elena", "Bianchi", "elena.bianchi26@example.edu")]

# copy -> (first, last, identifier) written on the sheet
WRITTEN = {1: ("ANA", "LOPEZ", "ANA.LOPEZ26@EXAMPLE.EDU"),
           2: ("BOB", "MARINO", "BOB.MARINO26@EXAMPLE.EDU"),
           3: ("CHIARA", "DE SANTIS", "CHIARA.DESANTIS26@EXAMPLE.EDU")}
# bubbles: copy -> filled, crossed out (question, part, label)
FILLED = {1: {("1", "", "C"), ("3", "a", "C")} | {("5", "a", l) for l in "ABDGH"},
          2: {("1", "", "C"), ("3", "a", "B"), ("5", "a", "A"), ("5", "a", "B")},
          3: {("1", "", "B"), ("1", "", "C")}}
CROSSED = {2: {("1", "", "A")}}


def fake_reading(first="", last="", identifier=""):
    return json.dumps({"first_name": first, "last_name": last, "identifier": identifier})


class FakeModel:
    """Stands in for the vision model: copy 1 reads fine at once; copy 2 only at full
    resolution; copy 3 only with the strong model."""

    def __init__(self):
        self.calls: list[tuple[int, str, int]] = []
        self.unloaded: list[str] = []

    def __call__(self, copy, image, model):
        dpi = 300 if image.shape[1] > 1500 else 150
        self.calls.append((copy, model, dpi))
        first, last, identifier = WRITTEN[copy]
        if copy == 2 and dpi == 150:
            return "not json at all", 1.0
        if copy == 2:
            return fake_reading("BOB", "MARINQ", "BOB.MARIN026@EXAMPLE.EDU"), 1.0  # small misreadings
        if copy == 3 and model == FAST:
            return fake_reading("CH1", "", ""), 1.0                    # matches nobody
        return fake_reading(first, last, identifier), 1.0


class FakeOllama:
    def __init__(self):
        self.calls = 0

    def models(self):
        return {FAST, STRONG}

    def chat_image(self, model, prompt, image, schema=None):
        self.calls += 1
        return "for n in range(3):\n    print(n)", 0.5

    def unload(self, model):
        pass


# -- roster, matching, items ---------------------------------------------------------

def test_class_list_import(tmp_path):
    """The dialog's steps: header and columns guessed, students checked, class_list.csv written."""
    p = tmp_path / "r.csv"
    p.write_text("Class list CP1\nFirst Name;Surname;Email;Student ID\nAna;Lopez;Ana.Lopez26@example.edu;S261\n"
                 ";;;\nBob;Marino;bob.marino26@example.edu;S262\nBob;Marino;bob@other.org; s262\n"
                 "Carla;;c@example.edu;S263\n", encoding="utf-8")
    rows = read_table(p)
    header, columns = guess_columns(rows)
    assert header == 1 and columns == {"first_name": 0, "last_name": 1, "identifier": 3}  # the ID, not the email
    warnings = []
    students = students_from(rows, header, columns, warnings.append)
    assert [s.identifier for s in students] == ["S261", "S262"]
    assert any("already on row" in w for w in warnings)              # S262 again, up to case and spaces
    assert any("row 7 skipped: missing" in w for w in warnings)
    assert propose_label([r[3] for r in rows[2:]]) == "Student ID"
    write_roster(students, tmp_path / "class_list.csv")
    key = lambda ss: [(s.first_name, s.last_name, s.identifier) for s in ss]
    assert key(load_roster(tmp_path / "class_list.csv")) == key(students)
    with pytest.raises(ValueError, match="import it again"):         # only class lists written by the apps
        load_roster(p)


def test_class_list_xlsx_email_only(tmp_path):
    import openpyxl
    wb = openpyxl.Workbook()
    wb.active.title = "Notes"
    ws = wb.create_sheet("Students")
    ws.append(["First name", "Last name", "Email address"])
    ws.append(["Élena", "Bianchi", "elena.bianchi26@example.edu"])
    wb.save(tmp_path / "r.xlsx")
    assert sheet_names(tmp_path / "r.xlsx") == ["Notes", "Students"]
    rows = read_table(tmp_path / "r.xlsx", "Students")
    header, columns = guess_columns(rows)
    assert (header, columns["identifier"]) == (0, 2)                  # no ID column: the email
    (s,) = students_from(rows, header, columns, lambda w: pytest.fail(w))
    assert (s.first_name, s.identifier) == ("Élena", "elena.bianchi26@example.edu")
    assert propose_label(["elena.bianchi26@example.edu"]) == "Email" and propose_label([]) == DEFAULT_LABEL
    assert guess_columns([["Name", "Mail address"], ["Ana Lopez", "a@b.c"]])[1] == {}


def test_matching_is_deterministic_and_tolerant():
    students = [Student(f, l, e, i) for i, (f, l, e) in enumerate(ROSTER)]
    ranked = rank({"first_name": "CHIARA", "last_name": "DESANTIS", "identifier": ""}, students)
    assert ranked[0].student.last_name == "De Santis" and ranked[0].distance == 0
    ranked = rank({"first_name": "BOB", "last_name": "MARINQ", "identifier": "BOB.MARIN026@EXAMPLE.EDU"}, students)
    assert ranked[0].student.first_name == "Bob" and ranked[0].distance < 0.15
    # the domain doesn't count
    other = rank({"first_name": "BOB", "last_name": "MARINQ", "identifier": "BOB.MARIN026@OTHER.ORG"}, students)
    assert other[0].student.first_name == "Bob" and other[0].distance == ranked[0].distance
    # student IDs: compared whole, ignoring case and spaces; an email read against an ID class list
    ids = [Student("Ana", "Lopez", "S26104578", 2), Student("Bob", "Marino", "S26104577", 3)]
    ranked = rank({"identifier": "s 2610 4578"}, ids)
    assert ranked[0].student.first_name == "Ana" and ranked[0].distance == 0 and ranked[1].distance > 0
    ranked = rank({"first_name": "BOB", "last_name": "MARINO", "identifier": "bob.marino26@example.edu"}, ids)
    assert ranked[0].student.first_name == "Bob"
    assert rank({"first_name": "BOB"}, students) == rank({"first_name": "BOB"}, students)
    assert distance("", "") == 0 and distance("ABC", "") == 1


def test_items_cover_every_graded_item():
    layout = load_layout(LAYOUT)
    items = parse_items(SOURCE)
    for g in layout.grading:
        assert (g.question, g.part) in items
    assert items[("3", "a")].solution.startswith("Correct: C (`num`)")
    assert "def convert(amount, rate):" in items[("9", "")].solution
    assert "- Define a function" in items[("9", "")].text     # a list: one answer for both steps


def test_item_list_option():
    layout = load_layout(LAYOUT)
    assert parse_item_list("none", layout) == set()
    assert parse_item_list("3b,10", layout) == {("3", "b"), ("10", "")}
    assert parse_item_list("7", layout) == {("7", p) for p in "abcde"}
    with pytest.raises(ValueError):
        parse_item_list("42", layout)


def test_ollama_must_be_local():
    with pytest.raises(ValueError, match="not local"):
        Ollama("http://example.com:11434")
    Ollama("http://localhost:11434")


# -- end to end ----------------------------------------------------------------------

@pytest.fixture(scope="module")
def read_run(tmp_path_factory):
    layout = load_layout(LAYOUT)
    base = tmp_path_factory.mktemp("part3")
    make_print_pdf(layout, layout.pdf_path(), 3, base / "print.pdf")
    doc = pymupdf.open(base / "print.pdf")
    rng = np.random.default_rng(11)
    for copy in (1, 2, 3):
        for page in range(1, layout.n_pages + 1):
            img = render(doc, (copy - 1) * layout.n_pages + page - 1)
            if page == 1:
                write_identity(img, layout, *WRITTEN[copy])
            mark_bubbles(img, layout, page, FILLED.get(copy, set()), CROSSED.get(copy, set()))
            scanned, _ = scan_page(img, rng)
            write_png(base / "scans" / f"c{copy}p{page}.png", scanned)
    work = base / "work"
    run_scan(layout, work, [base / "scans"], log=lambda _: None)
    students = [Student(f, l, e, i) for i, (f, l, e) in enumerate(ROSTER)]
    model, ollama = FakeModel(), FakeOllama()
    ollama.unload = model.unloaded.append
    summary = run_read(layout, work, students, source=SOURCE, transcribe="10", ollama=ollama,
                       ident_transcriber=model, log=lambda _: None)
    return layout, work, students, model, ollama, summary


def query(work, sql, *args):
    store = Store(work)
    try:
        return [dict(r) for r in store.db.execute(sql, args)]
    finally:
        store.close()


def test_bubbles_and_automatic_marks(read_run):
    _, work, *_ = read_run
    cls = {(r["copy"], r["question"], r["part"], r["label"]): r["class"] for r in query(work, "SELECT * FROM bubbles")}
    assert cls[(2, "1", "", "A")] == "crossed" and cls[(2, "1", "", "C")] == "filled"
    for copy, filled in FILLED.items():
        for key, c in cls.items():
            if key[0] == copy and key[1:] not in CROSSED.get(copy, set()):
                assert c == ("filled" if key[1:] in filled else "empty"), key
    marks = sorted((r["copy"], r["question"], r["part"]) for r in query(work, "SELECT * FROM marks"))
    # copy 1 all right; copy 2: Q3a wrong (1), Q5a D,G,H missing (3); copy 3: Q1 two answers
    # (a warning in Grading, no mark), Q3a and Q5a left empty: X on C, and on the 5 correct choices
    assert marks == [(2, "3", "a")] + [(2, "5", "a")] * 3 + [(3, "3", "a")] + [(3, "5", "a")] * 5
    store = Store(work)
    try:
        q1 = next(i for i in g.items(store) if i.key == "1")
        assert g.answer_warning(store, 3, q1).startswith("2 answers marked (B, C)")
        assert g.answer_warning(store, 1, q1) == "" and g.answer_warning(store, 2, q1) == ""   # crossed out: clear
    finally:
        store.close()
    assert not query(work, "SELECT * FROM flags WHERE kind NOT IN ('unrecognised', 'duplicate', 'missing-page', "
                           "'scan-problem')")


def test_covered_square_with_overshoot_reads_filled():
    """A square covered completely, ink a little past its edge: filled (squares are measured as squares)."""
    from ocram.align import PX_PER_MM
    from ocram.bubbles import classify, measure
    from ocram.layout import Box
    scan, blank = np.full((400, 800), 255, np.uint8), np.full((400, 800), 255, np.uint8)
    boxes = [Box(1, "1", "", "multichoice", l, 5 + 12 * i, 5, 4, 4) for i, l in enumerate("ABCDE")]
    cx, cy = boxes[2].center()
    h = int(2.4 * PX_PER_MM)   # 0.4 mm beyond the 4 mm box, corners included
    scan[int(cy * PX_PER_MM) - h:int(cy * PX_PER_MM) + h, int(cx * PX_PER_MM) - h:int(cx * PX_PER_MM) + h] = 0
    bubbles = [measure(scan, blank, b) for b in boxes]
    classify(bubbles)
    assert [b.cls for b in bubbles] == ["empty", "empty", "filled", "empty", "empty"]


def test_read_again_clears_marks_except_confirmed(read_run, tmp_path):
    from ocram.read import mcq_marks_to_clear, read_bubbles
    from ocram.reference import Reference
    layout, work, *_ = read_run
    again = tmp_path / "work"
    shutil.copytree(work, again)
    store = Store(again)
    try:
        store.db.execute("INSERT INTO marks (copy, question, part, page, x, y, kind, source) "
                         "VALUES (2, '1', '', 1, 30, 30, 'X', 'manual')")   # a corrector's mark on a read answer
        store.db.execute("INSERT INTO answers_done VALUES (3, '3', 'a')")    # confirmed: its auto mark stays
        store.db.commit()
        before = mcq_marks_to_clear(store)
        assert before == 10   # 10 automatic + 1 manual, less the confirmed answer's one
        from ocram.read import ReadSummary
        read_bubbles(store, layout, Reference(layout), ReadSummary(), reset=True)
        left = sorted((r["copy"], r["question"], r["part"], r["source"]) for r in store.db.execute("SELECT * FROM marks"))
        assert (2, "1", "", "manual") not in left                    # cleared
        assert (3, "3", "a", "auto") in left                         # confirmed: kept
        assert [m for m in left if m[:3] == (2, "3", "a")] == [(2, "3", "a", "auto")]   # recomputed
    finally:
        store.close()


def test_identification_two_passes(read_run):
    _, work, _, model, _, summary = read_run
    # pass 1 (fast model) on every sheet before pass 2 (strong model) starts
    models = [m for _, m, _ in model.calls]
    assert models.index(STRONG) > max(i for i, m in enumerate(models) if m == FAST)
    assert model.calls == [(1, FAST, 150), (2, FAST, 150), (2, FAST, 300), (3, FAST, 150), (3, FAST, 300),
                           (3, STRONG, 300)]
    assert model.unloaded[0] == FAST
    sheets = {r["copy"]: r for r in query(work, "SELECT * FROM sheets")}
    assert {c: s["identifier"] for c, s in sheets.items()} == {1: ROSTER[0][2], 2: ROSTER[1][2], 3: ROSTER[2][2]}
    assert all(s["status"] == "proposed" for s in sheets.values())
    assert sheets[1]["clear"] and sheets[1]["distance"] == 0
    assert {s.first_name for s in summary.ident.absent} == {"Dario", "Elena"}
    assert len(query(work, "SELECT * FROM candidates WHERE copy = 1")) == 5

    # identification.csv: one row per copy, then the students with no sheet
    import csv
    with open(summary.id_csv, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert [r["copy"] for r in rows] == ["1", "2", "3", "", ""]
    assert rows[1]["identifier"] == ROSTER[1][2] and rows[1]["read_last_name"] == "MARINQ"
    assert rows[2]["model"] == STRONG and rows[2]["dpi"] == "300"
    assert [r["check"] for r in rows[3:]] == ["no sheet", "no sheet"]
    assert Path(rows[0]["page_image"]).exists()


def test_crops_items_and_transcriptions(read_run):
    layout, work, _, _, ollama, summary = read_run
    n_areas = sum(1 for b in layout.boxes if b.kind == "answer-area")
    crops = query(work, "SELECT * FROM crops")
    assert len(crops) == 3 * n_areas and summary.crops_new == 3 * n_areas
    for c in crops:
        assert (work / c["image"]).exists() and c["w"] > 10 and c["h"] > 5
    items = query(work, "SELECT * FROM items")
    assert len(items) == len(layout.grading) and all(i["text"] for i in items)
    texts = query(work, "SELECT * FROM transcriptions")
    assert [(t["copy"], t["question"]) for t in texts] == [(1, "10"), (2, "10"), (3, "10")]
    assert ollama.calls == 3


def test_box_crops_take_one_more_line_below(read_run):
    """Students go on writing below a box of answer lines: its crop goes on one line
    further down, without reaching the next answer area; inline blanks keep a small margin."""
    from ocram.crops import BELOW_MM, BOX_MIN_H, PAD_MM, answer_crops
    layout = read_run[0]
    areas = [b for b in layout.boxes if b.kind == "answer-area" and b.question]
    for b, c in zip(areas, answer_crops(layout)):
        below = c.y + c.h - (b.y + b.h)
        if b.h > BOX_MIN_H:
            nxt = [o.y for o in areas if o.page == b.page and o.y > b.y + b.h and o.x < b.x + b.w
                   and b.x < o.x + o.w]
            assert below <= BELOW_MM + 1e-6 and (not nxt or c.y + c.h < min(nxt))
            assert below > PAD_MM or nxt
        else:
            assert below <= PAD_MM + 1e-6


def test_rerun_keeps_other_work_and_calls_no_model(read_run):
    layout, work, students, _, ollama, _ = read_run
    store = Store(work)
    with store.db:
        store.db.execute("INSERT INTO marks (copy, question, part, page, x, y, kind, source) "
                         "VALUES (2, '3', 'a', 2, 50, 50, '~', 'manual')")
        store.db.execute("UPDATE sheets SET status = 'confirmed' WHERE copy = 1")
        store.db.execute("UPDATE items SET error_budget = 9, edited = 1 WHERE question = '2'")
    store.close()
    model = FakeModel()
    # a Read with no new scan leaves the pages already read alone: the manual ~ stays
    run_read(layout, work, students, source=SOURCE, transcribe="10", ollama=ollama,
             ident_transcriber=model, log=lambda _: None)
    marks = query(work, "SELECT kind, source FROM marks WHERE copy = 2 AND question = '3'")
    assert sorted((m["kind"], m["source"]) for m in marks) == [("X", "auto"), ("~", "manual")]
    # a page without bubbles recorded (a new scan, or a changed image) is read, and only it
    store = Store(work)
    with store.db:
        store.db.execute("DELETE FROM bubbles WHERE copy = 1")
    store.close()
    run_read(layout, work, students, source=SOURCE, transcribe="10", ollama=ollama,
             ident_transcriber=model, log=lambda _: None)
    assert query(work, "SELECT COUNT(*) AS n FROM bubbles WHERE copy = 1")[0]["n"] > 0
    marks = query(work, "SELECT kind, source FROM marks WHERE copy = 2 AND question = '3'")
    assert sorted((m["kind"], m["source"]) for m in marks) == [("X", "auto"), ("~", "manual")]
    summary = run_read(layout, work, students, source=SOURCE, transcribe="10", ollama=ollama,
                       ident_transcriber=model, log=lambda _: None, reread_all=True)
    assert model.calls == [] and ollama.calls == 3 and summary.crops_new == 0
    marks = query(work, "SELECT kind, source FROM marks WHERE copy = 2 AND question = '3'")
    # "Re-read all" starts the multiple-choice marks from scratch (the confirmed answers apart): the manual ~ is gone
    assert sorted((m["kind"], m["source"]) for m in marks) == [("X", "auto")]
    assert query(work, "SELECT status FROM sheets WHERE copy = 1")[0]["status"] == "confirmed"
    assert query(work, "SELECT error_budget FROM items WHERE question = '2'")[0]["error_budget"] == 9


def test_personalized_copies(read_run, tmp_path):
    """Copies printed with a name: the name in normal text over the boxes, copies.csv, then identified
    by copy number."""
    layout, work, students, *_ = read_run
    per_copy = [students[1], None]
    make_print_pdf(layout, layout.pdf_path(), 2, tmp_path / "print.pdf", students=per_copy)
    doc = pymupdf.open(tmp_path / "print.pdf")
    words = doc[0].get_text()
    assert students[1].identifier in words and "M" in words          # Marino's copy
    # the name in normal text, whole, over the boxes covered in white (the layout unchanged)
    assert students[1].first_name in words and students[1].last_name in words
    assert students[1].last_name.upper() not in words or students[1].last_name.isupper()
    assert students[1].identifier not in doc[layout.n_pages].get_text()   # the copy without name
    # the banner asking for capital letters: covered in white on the named copy only
    from ocram.printing import id_banner
    banner = id_banner(layout.pdf_path())
    assert banner is not None
    white = [doc[n].get_pixmap(clip=banner).samples for n in (0, layout.n_pages)]
    assert min(white[0]) > 250 and min(white[1]) < 200   # (anti-aliased edges: almost white)
    # the header's `Name:` field of the next pages: the name written over the rule, on the named copy only
    if layout.n_pages > 1:
        full = f"{students[1].first_name} {students[1].last_name} - {students[1].identifier}"
        head = pymupdf.Rect(0, 0, doc[1].rect.width, 30 * 72 / 25.4)
        assert full in doc[1].get_text(clip=head) and full not in doc[layout.n_pages + 1].get_text(clip=head)
        assert "Name:" in doc[1].get_text(clip=head)
    write_copies(tmp_path / "copies.csv", per_copy)
    printed = read_copies(tmp_path / "copies.csv")
    assert printed == {1: students[1].identifier}
    # on a copy of the work folder: copy 1 becomes that student's, confirmed; confirmed sheets are kept
    shutil.copytree(work, tmp_path / "work")
    store = Store(tmp_path / "work")
    try:
        store.db.execute("UPDATE sheets SET status = 'proposed' WHERE copy = 1")
        store.db.commit()
        assert apply_printed(store, printed, students) == 1
        row = store.db.execute("SELECT identifier, status FROM sheets WHERE copy = 1").fetchone()
        assert (row["identifier"], row["status"]) == (students[1].identifier, "confirmed")
        assert apply_printed(store, {1: students[0].identifier}, students) == 0   # already confirmed: kept
    finally:
        store.close()


def test_identify_again(read_run, tmp_path):
    """A first page filed or chosen in Flags: only that copy is read again by the model, with the
    class list of the last Read; the others keep their readings and proposals."""
    from ocram.read import identify_again
    layout, work, *_ = read_run
    shutil.copytree(work, tmp_path / "work")
    store = Store(tmp_path / "work")
    with store.db:   # copy 2 not confirmed (another test may have confirmed it)
        store.db.execute("UPDATE sheets SET status = 'proposed' WHERE copy = 2")
    before = {r["copy"]: r["identifier"] for r in query(tmp_path / "work", "SELECT * FROM sheets")}
    model = FakeModel()
    try:
        identify_again(store, layout, [2], None, FAST, STRONG, ident_transcriber=model)
    finally:
        store.close()
    assert model.calls == [(2, FAST, 150), (2, FAST, 300)]   # copy 2 reads only at full resolution
    after = {r["copy"]: r["identifier"] for r in query(tmp_path / "work", "SELECT * FROM sheets")}
    assert after == before


def test_identification_timeout_leaves_the_sheet(read_run, tmp_path):
    """A model call that times out is not stored and ends no Read: the sheet is left for this
    Read (the strong model still tries), the other sheets go on."""
    from ocram.ident import identify
    from ocram.ollama import OllamaTimeout
    layout, work, students, *_ = read_run
    shutil.copytree(work, tmp_path / "work")
    store = Store(tmp_path / "work")
    with store.db:   # nothing read, nothing confirmed
        store.db.execute("DELETE FROM id_readings")
        store.db.execute("DELETE FROM sheets")
    calls = []

    def slow_for_copy_1(copy, image, model):
        calls.append((copy, model))
        if copy == 1:
            raise OllamaTimeout("no answer from the model within 10 s")
        return FakeModel()(copy, image, model)
    try:
        summary = identify(store, layout, students, slow_for_copy_1, read_png, FAST, STRONG, 150,
                           log=lambda _: None)
        notes = {r["copy"]: r["note"] for r in store.db.execute("SELECT copy, note FROM sheets")}
        stored = {r["copy"] for r in store.db.execute("SELECT copy FROM id_readings")}
    finally:
        store.close()
    assert calls.count((1, FAST)) == 1 and (1, STRONG) in calls   # no second attempt with the same model
    assert summary.timeouts == 2 and 1 not in stored and {2, 3} <= stored
    assert "timed out" in notes[1]


def test_estimate_timeout():
    from ocram.ident import AUTO_TIMEOUT_MIN, estimate_timeout
    assert AUTO_TIMEOUT_MIN == 3
    assert estimate_timeout([], 10) == 10 and estimate_timeout([2.0, 2.0], 10) == 10   # fewer than 3: configured
    assert estimate_timeout([2.0, 2.0, 2.0], 10) == 4.0                  # steady times: the floor, twice the mean
    assert estimate_timeout([1.0, 3.0, 5.0], 10) == pytest.approx(3.0 + 3 * 2.0)   # spread: mean + 3 std


def test_identification_request_timeouts(read_run, tmp_path, monkeypatch):
    """Each request gets its timeout: the downscaled one for the fast model's first reading, the full-size
    one for the others; with the automatic timeout, the estimate once a model has enough readings."""
    from ocram import ident
    from ocram.ident import IdTimeouts, identify
    layout, work, students, *_ = read_run

    def run(timeouts, folder):
        shutil.copytree(work, tmp_path / folder)
        store = Store(tmp_path / folder)
        with store.db:
            store.db.execute("DELETE FROM id_readings")
            store.db.execute("DELETE FROM sheets")
        calls = []

        def set_timeout(seconds):
            calls.append(seconds)
        try:
            identify(store, layout, students, FakeModel(), read_png, FAST, STRONG, 150, log=lambda _: None,
                     timeouts=timeouts, set_timeout=set_timeout)
        finally:
            store.close()
        return calls
    # the six requests: copy 1 fast low; 2 fast low, fast full; 3 fast low, fast full, strong full
    assert run(IdTimeouts(10, 20), "plain") == [10, 10, 20, 10, 20, 20]
    assert run(IdTimeouts(10, 20, auto=False), "off") == [10, 10, 20, 10, 20, 20]
    monkeypatch.setattr(ident, "AUTO_TIMEOUT_MIN", 2)   # the fake model answers in 1 s: two readings are enough
    # the fast model's third low-resolution reading (copy 3) has two before it: 2 x mean = 2 s
    assert run(IdTimeouts(10, 20, auto=True), "auto") == [10, 10, 20, 2.0, 20, 20]


def test_identification_without_class_list(read_run, tmp_path):
    """No class list: Read proposes what the model read; the corrector types the student in,
    the ID optional (then the sheet is keyed by its copy, and the ID cell stays empty)."""
    import csv
    from ocram.export import export_scores
    layout, work, *_ = read_run
    shutil.copytree(work, tmp_path / "work")
    store = Store(tmp_path / "work")
    with store.db:
        for table in ("students", "sheets", "candidates", "id_readings"):
            store.db.execute(f"DELETE FROM {table}")
    store.close()
    model = FakeModel()
    run_read(layout, tmp_path / "work", None, source=SOURCE, ollama=FakeOllama(), ident_transcriber=model,
             fast=FAST, strong=STRONG, log=lambda _: None)
    # read once each: copy 2 needs the full resolution, copy 3's partial reading is enough
    assert sorted(model.calls) == [(1, FAST, 150), (2, FAST, 150), (2, FAST, 300), (3, FAST, 150)]
    store = Store(tmp_path / "work")
    try:
        assert not g.has_class_list(store) and not query(tmp_path / "work", "SELECT * FROM candidates")
        sheets = {r["copy"]: r for r in query(tmp_path / "work", "SELECT * FROM sheets")}
        assert all(s["status"] == "proposed" and s["identifier"] is None and s["reading_id"] for s in sheets.values())
        assert g.confirm_typed_student(store, 1, "Ana", "Lopez", "S261") == "S261"
        assert g.confirm_typed_student(store, 3, "Chiara", "De Santis", "") == "copy:3"   # no ID written
        with pytest.raises(ValueError, match="already confirmed for copy 1"):
            g.confirm_typed_student(store, 2, "Bob", "Marino", "S261")
        with pytest.raises(ValueError, match="name"):
            g.confirm_typed_student(store, 2, " ", "", "S262")
        g.confirm_typed_student(store, 1, "Ana", "Lopez", "S260")       # typed again: the old one goes
        assert not g.student(store, "S261") and g.student(store, "S260")["first_name"] == "Ana"
        assert not g.has_class_list(store)
        export_scores(store, tmp_path / "scores.csv", "ID")
    finally:
        store.close()
    with open(tmp_path / "scores.csv", encoding="utf-8-sig") as f:
        rows = {r["copy"]: r for r in csv.DictReader(f)}
    assert (rows["1"]["ID"], rows["3"]["ID"], rows["3"]["last_name"]) == ("S260", "", "De Santis")
    assert rows["2"]["identification"] == "proposed" and not any(r["identification"] == "no sheet" for r in rows.values())


def test_gap_crops_take_just_the_blank(read_run):
    """The gaps of a fill the gaps are cut at the blank's width (a wider margin would take the last
    letters of the printed words around it)."""
    from ocram.crops import GAP_PAD_Y_MM, answer_crops
    layout = read_run[0]
    layout.gap_pad_mm = 3.1   # as recorded in the items file at build
    gap_parts = {(b.question, b.part) for b in layout.boxes if b.kind == "text-block"}
    assert gap_parts
    areas = [b for b in layout.boxes if b.kind == "answer-area" and b.question]
    n = 0
    for b, c in zip(areas, answer_crops(layout)):
        if (b.question, b.part) in gap_parts:
            n += 1
            assert c.x == pytest.approx(b.x - layout.gap_pad_mm) and c.w == pytest.approx(b.w + 2 * layout.gap_pad_mm)
            assert c.y == pytest.approx(b.y - GAP_PAD_Y_MM) and c.h == pytest.approx(b.h + 2 * GAP_PAD_Y_MM)
    assert n


def test_gap_pad_is_read_from_the_items_file(tmp_path):
    from ocram.layout import load_layout
    data = Path(__file__).parent / "data"
    assert load_layout(data / "midterm_CP1-Fall2026.omr.csv").gap_pad_mm == 3.1
    (tmp_path / "x.omr.csv").write_text((data / "midterm_CP1-Fall2026.omr.csv").read_text(encoding="utf-8"),
                                        encoding="utf-8")
    assert load_layout(tmp_path / "x.omr.csv").gap_pad_mm == 0   # no items file: no margin known


def test_wrap_comment():
    from ocram.grading import wrap_comment
    assert wrap_comment("one two three", 60) == ["one two three"]
    assert wrap_comment("aaa bbb ccc ddd", 10) == ["aaa bbb", "ccc ddd"]
    assert wrap_comment("first\n\nthird", 60) == ["first", "", "third"]   # its own breaks are kept
    assert all(len(x) <= 20 for x in wrap_comment("word " * 30, 20))


def test_remember_comment():
    from ocram.grading import remember_comment
    recent: list[str] = []
    remember_comment(recent, "a")
    remember_comment(recent, "b")
    remember_comment(recent, "a")                      # used again: first
    assert recent == ["a", "b"]
    remember_comment(recent, "b changed", replaces="b")   # picked and edited: updated, not added
    assert recent == ["b changed", "a"]


def test_match_thresholds(read_run):
    """A proposal is a good match from a minimum match (%) with the runner-up a minimum of points behind; judged
    from the stored distance and margin, so the settings apply without reading again. The note gives percentages."""
    from ocram.ident import is_clear, sheet_note
    _, work, *_ = read_run
    store = Store(work)
    try:
        sheet = dict(store.db.execute("SELECT * FROM sheets WHERE status = 'proposed' AND distance IS NOT NULL").fetchone())
        sheet["distance"], sheet["margin"], sheet["status"] = 0.20, 0.30, "proposed"   # 80% match, 30 points ahead
        assert is_clear(sheet) and is_clear(sheet, 80, 30)
        assert not is_clear(sheet, 81, 30) and not is_clear(sheet, 80, 31)
        assert not is_clear({"distance": None, "margin": None})
        from ocram.ident import is_perfect
        assert not is_perfect(sheet) and is_perfect({**sheet, "distance": 0.04}) and is_perfect(sheet, 80, 30)
        assert not is_perfect({**sheet, "distance": 0.04, "margin": 0.10})   # the runner-up too close
    finally:
        store.close()
