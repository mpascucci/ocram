"""Part 3 on synthetic filled-in CP1 sheets. The vision model is replaced by fakes:
these tests check the pipeline (passes, matching, marks, flags, re-runs), not the model.
"""

import json
import shutil
from pathlib import Path

import numpy as np
import pymupdf
import pytest

from omr.ident import distance, rank
from omr.items import parse_items
from omr.layout import load_layout
from omr.ollama import Ollama
from omr.printing import make_print_pdf, read_copies, write_copies
from omr.read import apply_printed, parse_item_list, run_read
from omr.roster import Student, load_roster
from omr.scan import run_scan
from omr.scanio import read_png, write_png
from omr.store import Store
from synth import mark_bubbles, render, scan_page, write_identity

# test exam: a programming midterm (CP1) with its build outputs
DATA = Path(__file__).with_name("data")
LAYOUT = DATA / "midterm_CP1-Fall2026.omr.csv"
TEX = DATA / "midterm_CP1-Fall2026.tex"
FAST, STRONG = "qwen3.5:4b", "qwen3.5:9b"

ROSTER = [("Ana", "Lopez", "ana.lopez26@example.edu"),
          ("Bob", "Marino", "bob.marino26@example.edu"),
          ("Chiara", "De Santis", "chiara.desantis26@example.edu"),
          ("Dario", "Rossi", "dario.rossi26@example.edu"),
          ("Elena", "Bianchi", "elena.bianchi26@example.edu")]

# copy -> (first, last, email) written on the sheet
WRITTEN = {1: ("ANA", "LOPEZ", "ANA.LOPEZ26@EXAMPLE.EDU"),
           2: ("BOB", "MARINO", "BOB.MARINO26@EXAMPLE.EDU"),
           3: ("CHIARA", "DE SANTIS", "CHIARA.DESANTIS26@EXAMPLE.EDU")}
# bubbles: copy -> filled, crossed out (question, part, label)
FILLED = {1: {("1", "", "C"), ("3", "a", "C")} | {("5", "a", l) for l in "ABDGH"},
          2: {("1", "", "C"), ("3", "a", "B"), ("5", "a", "A"), ("5", "a", "B")},
          3: {("1", "", "B"), ("1", "", "C")}}
CROSSED = {2: {("1", "", "A")}}


def fake_reading(first="", last="", email=""):
    return json.dumps({"first_name": first, "last_name": last, "email": email})


class FakeModel:
    """Stands in for the vision model: copy 1 reads fine at once; copy 2 only at full
    resolution; copy 3 only with the strong model."""

    def __init__(self):
        self.calls: list[tuple[int, str, int]] = []
        self.unloaded: list[str] = []

    def __call__(self, copy, image, model):
        dpi = 300 if image.shape[1] > 1500 else 150
        self.calls.append((copy, model, dpi))
        first, last, email = WRITTEN[copy]
        if copy == 2 and dpi == 150:
            return "not json at all", 1.0
        if copy == 2:
            return fake_reading("BOB", "MARINQ", "BOB.MARIN026@EXAMPLE.EDU"), 1.0  # small misreadings
        if copy == 3 and model == FAST:
            return fake_reading("CH1", "", ""), 1.0                    # matches nobody
        return fake_reading(first, last, email), 1.0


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

def test_roster_csv_and_column_warnings(tmp_path):
    p = tmp_path / "r.csv"
    p.write_text("Class list CP1\nFirst Name;Surname;Email\nAna;Lopez;Ana.Lopez26@example.edu\n"
                 ";;\nBob;Marino;bob.marino26@example.edu\nBob;Marino;bob.marino26@example.edu\n",
                 encoding="utf-8")
    warnings = []
    students = load_roster(p, warn=warnings.append)
    assert [s.email for s in students] == ["ana.lopez26@example.edu", "bob.marino26@example.edu"]
    assert any("'Last name' not found; using 'Surname'" in w for w in warnings)
    assert any("'Email address' not found; using 'Email'" in w for w in warnings)
    assert not any("First name" in w for w in warnings)      # same name up to case
    assert any("already on row" in w for w in warnings)


def test_roster_xlsx_and_missing_columns(tmp_path):
    import openpyxl
    wb = openpyxl.Workbook()
    wb.active.append(["First name", "Last name", "Email address", "ID"])
    wb.active.append(["Élena", "Bianchi", "elena.bianchi26@example.edu", 7])
    wb.save(tmp_path / "r.xlsx")
    (s,) = load_roster(tmp_path / "r.xlsx", warn=lambda w: pytest.fail(w))
    assert (s.first_name, s.email) == ("Élena", "elena.bianchi26@example.edu")
    (tmp_path / "bad.csv").write_text("Name,Mail address\nAna Lopez,a@b.c\n", encoding="utf-8")
    with pytest.raises(ValueError, match="not found"):
        load_roster(tmp_path / "bad.csv")


def test_matching_is_deterministic_and_tolerant():
    students = [Student(f, l, e, i) for i, (f, l, e) in enumerate(ROSTER)]
    ranked = rank({"first_name": "CHIARA", "last_name": "DESANTIS", "email": ""}, students)
    assert ranked[0].student.last_name == "De Santis" and ranked[0].distance == 0
    ranked = rank({"first_name": "BOB", "last_name": "MARINQ", "email": "BOB.MARIN026@EXAMPLE.EDU"}, students)
    assert ranked[0].student.first_name == "Bob" and ranked[0].distance < 0.15
    # the domain doesn't count
    other = rank({"first_name": "BOB", "last_name": "MARINQ", "email": "BOB.MARIN026@OTHER.ORG"}, students)
    assert other[0].student.first_name == "Bob" and other[0].distance == ranked[0].distance
    assert rank({"first_name": "BOB"}, students) == rank({"first_name": "BOB"}, students)
    assert distance("", "") == 0 and distance("ABC", "") == 1


def test_items_cover_every_graded_item():
    layout = load_layout(LAYOUT)
    items = parse_items(TEX)
    for g in layout.grading:
        assert (g.question, g.part) in items
    assert items[("3", "a")].solution.startswith("Correct: C (num)")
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
    summary = run_read(layout, work, students, tex=TEX, transcribe="10", ollama=ollama,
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
    # (flag, no mark), Q3a and Q5a left empty: X on C, and on the 5 correct choices
    assert marks == [(2, "3", "a")] + [(2, "5", "a")] * 3 + [(3, "3", "a")] + [(3, "5", "a")] * 5
    flags = query(work, "SELECT * FROM flags WHERE resolved = 0 AND kind = 'multiple-answers'")
    assert [(f["copy"], f["question"]) for f in flags] == [(3, "1")]


def test_identification_two_passes(read_run):
    _, work, _, model, _, summary = read_run
    # pass 1 (fast model) on every sheet before pass 2 (strong model) starts
    models = [m for _, m, _ in model.calls]
    assert models.index(STRONG) > max(i for i, m in enumerate(models) if m == FAST)
    assert model.calls == [(1, FAST, 150), (2, FAST, 150), (2, FAST, 300), (3, FAST, 150), (3, FAST, 300),
                           (3, STRONG, 300)]
    assert model.unloaded[0] == FAST
    sheets = {r["copy"]: r for r in query(work, "SELECT * FROM sheets")}
    assert {c: s["email"] for c, s in sheets.items()} == {1: ROSTER[0][2], 2: ROSTER[1][2], 3: ROSTER[2][2]}
    assert all(s["status"] == "proposed" for s in sheets.values())
    assert sheets[1]["clear"] and sheets[1]["distance"] == 0
    assert {s.first_name for s in summary.ident.absent} == {"Dario", "Elena"}
    assert len(query(work, "SELECT * FROM candidates WHERE copy = 1")) == 5

    # identification.csv: one row per copy, then the students with no sheet
    import csv
    with open(summary.id_csv, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert [r["copy"] for r in rows] == ["1", "2", "3", "", ""]
    assert rows[1]["email"] == ROSTER[1][2] and rows[1]["read_last_name"] == "MARINQ"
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
    from omr.crops import BELOW_MM, BOX_MIN_H, PAD_MM, answer_crops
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


def test_rerun_keeps_manual_work_and_calls_no_model(read_run):
    layout, work, students, _, ollama, _ = read_run
    store = Store(work)
    with store.db:
        store.db.execute("INSERT INTO marks (copy, question, part, page, x, y, kind, source) "
                         "VALUES (2, '3', 'a', 2, 50, 50, '~', 'manual')")
        store.db.execute("UPDATE sheets SET status = 'confirmed' WHERE copy = 1")
        store.db.execute("UPDATE items SET max = 9, edited = 1 WHERE question = '2'")
    store.close()
    model = FakeModel()
    summary = run_read(layout, work, students, tex=TEX, transcribe="10", ollama=ollama,
                       ident_transcriber=model, log=lambda _: None)
    assert model.calls == [] and ollama.calls == 3 and summary.crops_new == 0
    marks = query(work, "SELECT kind, source FROM marks WHERE copy = 2 AND question = '3'")
    assert sorted((m["kind"], m["source"]) for m in marks) == [("X", "auto"), ("~", "manual")]
    assert query(work, "SELECT status FROM sheets WHERE copy = 1")[0]["status"] == "confirmed"
    assert query(work, "SELECT max FROM items WHERE question = '2'")[0]["max"] == 9


def test_personalized_copies(read_run, tmp_path):
    """Copies printed with a name: letters in the boxes, copies.csv, then identified by copy number."""
    layout, work, students, *_ = read_run
    per_copy = [students[1], None]
    make_print_pdf(layout, layout.pdf_path(), 2, tmp_path / "print.pdf", students=per_copy)
    doc = pymupdf.open(tmp_path / "print.pdf")
    words = doc[0].get_text()
    assert students[1].email in words and "M" in words          # Marino's copy
    assert students[1].email not in doc[layout.n_pages].get_text()   # the copy without name
    write_copies(tmp_path / "copies.csv", per_copy)
    printed = read_copies(tmp_path / "copies.csv")
    assert printed == {1: students[1].email}
    # on a copy of the work folder: copy 1 becomes that student's, confirmed; confirmed sheets are kept
    shutil.copytree(work, tmp_path / "work")
    store = Store(tmp_path / "work")
    try:
        store.db.execute("UPDATE sheets SET status = 'proposed' WHERE copy = 1")
        store.db.commit()
        assert apply_printed(store, printed, students) == 1
        row = store.db.execute("SELECT email, status FROM sheets WHERE copy = 1").fetchone()
        assert (row["email"], row["status"]) == (students[1].email, "confirmed")
        assert apply_printed(store, {1: students[0].email}, students) == 0   # already confirmed: kept
    finally:
        store.close()
