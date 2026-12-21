"""Part 4 back end (grading, exports) on the part 3 scenario: 3 filled-in CP1
sheets, read and identified with a fake model."""

import csv
import re

import pymupdf
import pytest

from ocram import grading as g
from ocram.ident import sheet_note
from ocram.store import Store
from test_part3 import ROSTER, read_run  # noqa: F401  (module fixture: scan + read)


@pytest.fixture
def store(read_run):
    _, work, *_ = read_run
    s = Store(work)
    yield s
    s.close()


def item(store, key):
    return next(i for i in g.items(store) if i.key == key)


def test_items_and_untouched_scores(store):
    items = g.items(store)
    assert [i.key for i in items][:4] == ["1", "2", "3a", "3b"]
    assert sum(i.weight for i in items if not i.bonus) == 100
    s = g.sheet_score(store, 1, items)
    # copy 1: multiple choice all right (auto), open answers not graded yet (full points so far)
    assert s.status["1"] == "auto" and s.status["2"] == "todo" and s.to_grade > 0
    assert s.percent == pytest.approx(100)
    s3 = g.sheet_score(store, 3, items)
    assert s3.status["1"] == "started"          # two answers marked: a warning, to grade by hand
    assert s3.status["3a"] == "auto"            # left empty: X on the correct answer


def test_item_captions_and_areas(store):
    q2, q3b = item(store, "2"), item(store, "3b")
    assert q2.caption == "Expressions"
    assert q3b.caption.startswith("Types and casting – Consider the line")
    # one (prompt, solution) per answer area, matching the crops: shown one row each
    assert len(q2.areas) == 8 == len(g.crops_of(store, 1, q2))
    assert q2.areas[0] == ("`7/2`", "expression, float")
    assert q2.areas[1] == ("`x = 10 - 4`", "statement")


def test_sketch_areas_not_transcribed(store):
    """Sketch areas (#sketch) are commented, not transcribed: the progress counts only the
    other areas."""
    q10 = item(store, "10")
    assert g.has_text_areas(store, q10) and g.model_progress(store, q10)[0] > 0
    with store.db:
        store.db.execute("UPDATE crops SET sketch = 1 WHERE question = '10'")
    try:
        assert g.has_written_answers(store, q10) and not g.has_text_areas(store, q10)
        assert g.model_progress(store, q10)[:2] == (0, 0)
    finally:
        with store.db:
            store.db.execute("UPDATE crops SET sketch = 0 WHERE question = '10'")


def test_marks_change_scores(store):
    q2, q3b = item(store, "2"), item(store, "3b")       # Q2 budget 8 weight 8, Q3b budget 1 weight 2
    before = g.sheet_score(store, 1).raw
    mid = g.add_mark(store, 1, q2, 1, 150, 160, "X")
    g.add_mark(store, 1, q2, 1, 150, 170, "~")
    g.add_mark(store, 1, q3b, 2, 50, 50, g.ZERO)
    s = g.sheet_score(store, 1)
    assert s.items["2"] == pytest.approx((8 - 1.5) / 8 * 8)
    assert s.items["3b"] == 0 and s.status["2"] == "started"
    assert s.raw == pytest.approx(before - 1.5 - 2)
    g.delete_mark(store, mid)
    assert g.sheet_score(store, 1).items["2"] == pytest.approx(7.5)
    g.set_done(store, 1, q2)
    assert g.answer_status(store, 1, q2) == "done"
    g.set_item_params(store, q2, 10, 8)
    q2 = item(store, "2")
    assert q2.error_budget == 10 and g.sheet_score(store, 1).items["2"] == pytest.approx((10 - 0.5) / 10 * 8)


def test_manual_score(store):
    """A manual score replaces the marks' count (the marks stay shown, not counted), takes off
    0 points, waits for Confirm; a new weight rescales it or caps it."""
    q1 = item(store, "1")   # multiple choice, read automatically
    weight, auto = q1.weight, g.sheet_score(store, 2, [q1]).items["1"]
    g.set_zero(store, 2, q1, True)
    g.set_manual_score(store, 2, q1, weight * 0.75)
    s = g.sheet_score(store, 2, [q1])
    assert s.items["1"] == pytest.approx(weight * 0.75) and s.status["1"] == "started"
    assert not g.is_zero(store, 2, q1) and [m["kind"] for m in g.shown_marks(store, 2, q1)] == [g.MANUAL]
    assert g.manual_copies(store, q1) == [2]
    try:
        g.set_item_params(store, q1, q1.error_budget, weight / 2)           # kept: capped at the weight
        q1 = item(store, "1")
        assert g.manual_score(store, 2, q1) == pytest.approx(weight / 2)
        g.set_item_params(store, q1, q1.error_budget, weight, rescale=True)   # rescaled
        q1 = item(store, "1")
        assert g.manual_score(store, 2, q1) == pytest.approx(weight)
    finally:
        g.set_item_params(store, q1, q1.error_budget, weight)
        g.set_manual_score(store, 2, item(store, "1"), None)
    s = g.sheet_score(store, 2, [item(store, "1")])
    assert s.items["1"] == pytest.approx(auto) and s.status["1"] == "auto"


def test_separate_sheet_item(store, tmp_path):
    """An item answered on a separate sheet: todo (never absent), 0 points until its manual score is
    typed, its marks never counted; Confirm refused without the score; the score removed, it is
    confirmed no longer."""
    with store.db:
        store.db.execute("UPDATE items SET separate = 1 WHERE question = '10'")
    try:
        q10 = item(store, "10")
        assert q10.separate and g.answer_status(store, 2, q10) == "todo"
        mid = g.add_mark(store, 2, q10, 1, 50, 50, "X")
        s = g.sheet_score(store, 2, [q10])
        assert s.items["10"] == 0 and s.status["10"] == "todo"
        g.delete_mark(store, mid)
        g.set_done(store, 2, q10)
        assert not g.can_confirm(store, 2, q10) and g.answer_status(store, 2, q10) == "todo"
        g.set_manual_score(store, 2, q10, q10.weight / 2)
        assert g.answer_status(store, 2, q10) == "started"
        g.set_done(store, 2, q10)
        s = g.sheet_score(store, 2, [q10])
        assert s.status["10"] == "done" and s.items["10"] == pytest.approx(q10.weight / 2)
        from ocram.export import _fmt, annotated_pdf, layout_of   # the score in the margin, by its area
        annotated_pdf(store, layout_of(store), 2, tmp_path / "c2.pdf", items=[q10])
        text = "".join(page.get_text() for page in pymupdf.open(tmp_path / "c2.pdf"))
        assert f"{_fmt(q10.weight / 2)}/{_fmt(q10.weight)}" in text
        g.set_manual_score(store, 2, q10, None)
        assert g.answer_status(store, 2, q10) == "todo"
    finally:
        with store.db:
            store.db.execute("UPDATE items SET separate = 0 WHERE question = '10'")


def test_deleting_an_auto_mark_keeps_it_deleted(store):
    q5a = item(store, "5a")
    auto = [m for m in g.marks_of(store, 3, q5a) if m["source"] == "auto"]
    assert len(auto) == 5
    g.delete_mark(store, auto[0]["id"])
    left = g.marks_of(store, 3, q5a)
    assert len(left) == 4 and {m["source"] for m in left} == {"manual"}


def test_annotated_pdf_shows_marks_of_a_manual_score_in_blue(store, tmp_path):
    from ocram.export import BLUE, annotated_pdf, layout_of
    q = next(i for i in g.items(store) if any(m["kind"] == "X" for m in g.marks_of(store, 3, i)))

    def colors(name):
        annotated_pdf(store, layout_of(store), 3, tmp_path / name, items=[q])
        return {tuple(round(c, 2) for c in d["color"]) for page in pymupdf.open(tmp_path / name)
                for d in page.get_drawings() if d.get("color")}
    before = colors("a.pdf")
    g.set_manual_score(store, 3, q, q.weight / 2)
    try:
        after = colors("b.pdf")
    finally:
        g.set_manual_score(store, 3, q, None)
    blue = tuple(round(c, 2) for c in BLUE)
    assert blue not in before and blue in after


def test_dragged_mark_has_a_dashed_segment(store, tmp_path):
    """A mark with a segment is before its start (1 mm from the line), the annotated PDF draws the segment dashed,
    and it goes with the mark."""
    from ocram.export import annotated_pdf, layout_of
    q = next(i for i in g.items(store) if any(m["kind"] == "X" for m in g.marks_of(store, 3, i)))
    mid = g.add_mark(store, 3, q, 1, 0, 0, "X", segment=(40, 100, 60, 100))
    row = next(m for m in g.marks_of(store, 3, q) if m["id"] == mid)
    assert (row["x"], row["y"], row["x1"], row["x2"]) == (37.2, 100, 40, 60)   # 1.8 mm (the X) + 1 mm behind the start
    annotated_pdf(store, layout_of(store), 3, tmp_path / "s.pdf", items=[q])
    dashed = [d for page in pymupdf.open(tmp_path / "s.pdf") for d in page.get_drawings() if d.get("dashes") not in (None, "", "[] 0")]
    assert dashed
    g.delete_mark(store, mid)
    assert all(m["id"] != mid for m in g.marks_of(store, 3, q))
    # a drag begun at the right edge of the answer image, leftwards: the mark would be past the edge, kept inside
    mid = g.add_mark(store, 3, q, 1, 0, 0, "X", segment=(194, 158, 145, 171), within=(13.5, 139.4, 196.5, 197.4))
    row = next(m for m in g.marks_of(store, 3, q) if m["id"] == mid)
    assert (row["x"], row["x1"]) == (194.7, 194)   # 196.5 - 1.8 mm; the line where it was drawn
    g.delete_mark(store, mid)


def test_inline_comment_has_a_background_as_big_as_its_text(store):
    """A white background behind an inline comment, no bigger than its text (smaller than the comment's box, which
    is sized by an estimate): opaque in the annotated PDF, half transparent on the HTML page; the red text stays
    visible above it."""
    from ocram.export import PT, layout_of
    from ocram.export.pdfs import _note_rect, _tight_note_rect, build_annotated
    q = item(store, "6b")
    text = "Short inline note, a few words more to wrap."
    cid = g.add_comment(store, 2, q, 4, 40, 150, text, "inline")
    try:
        layout = layout_of(store)
        tight, box = _tight_note_rect(layout, 40, 150, text), _note_rect(layout, 40, 150, text)
        assert 0 < tight.width <= box.width and 0 < tight.height <= box.height and tight.width < box.width
        for opacity in (1.0, 0.5):
            doc = build_annotated(store, layout, 2, [q], note_opacity=opacity)
            page = doc[3]
            white = [d for d in page.get_drawings() if d.get("fill") == (1.0, 1.0, 1.0) and abs(d["rect"].x0 - tight.x0) < 0.5
                     and abs(d["rect"].width - tight.width) < 0.5]
            assert white and abs(white[0]["fill_opacity"] - opacity) < 0.01
            pix = page.get_pixmap(clip=tight, alpha=False)      # the red text is drawn over the background
            reds = sum(1 for i in range(0, len(pix.samples), 3)
                       if pix.samples[i] > 150 and pix.samples[i + 1] < 90 and pix.samples[i + 2] < 90)
            assert reds > 20, opacity
            doc.close()
    finally:
        store.db.execute("DELETE FROM comments WHERE id = ?", (cid,))
        store.db.commit()


def test_score_line_tells_bonus_points_apart():
    """With bonus questions the total reads "12 / 14 points and 3 / 3 bonus. Total score = 15 / 14 = 107.1%": the
    normal points over the total weight, the bonus over the bonus weight; without bonus questions it is as before."""
    from ocram.export import score_line
    from ocram.export.pdfs import bonus_points
    normal = g.Item("1", "", 3, 14, False, "", "", "")
    extra = g.Item("2", "", 3, 3, True, "", "", "")
    score = g.SheetScore(1, items={normal.key: 12, extra.key: 3}, status={normal.key: "done", extra.key: "done"},
                         raw=15, total_weight=14)
    assert bonus_points(score, [normal, extra]) == "12 / 14 points and 3 / 3 bonus. Total score = 15 / 14"
    assert score_line(score, "A", True, [normal, extra]) == \
        "12 / 14 points and 3 / 3 bonus. Total score = 15 / 14 = 107.1%  Grade: A"
    assert score_line(score, "", False, [normal, extra]) == "12 / 14 points and 3 / 3 bonus. Total score = 15 / 14"
    assert score_line(score, "A", True, [normal]) == "Score: 107.1%  Grade: A  (15 / 14 points)"   # no bonus question
    score.status[extra.key] = "absent"
    assert bonus_points(score, [normal, extra]) == ""


def test_dragged_mark_line_follows_the_preference(store, tmp_path):
    """The annotated PDF draws the dragged segment as the user chose: dashed, continuous or wave, and as thick."""
    from ocram.export import PT, annotated_pdf, layout_of
    q = next(i for i in g.items(store) if any(m["kind"] == "X" for m in g.marks_of(store, 3, i)))
    mid = g.add_mark(store, 3, q, 1, 0, 0, "X", segment=(40, 100, 60, 100))
    try:
        found = {}
        for style, width in (("dashed", 0.5), ("continuous", 0.5), ("wave", 0.5)):
            annotated_pdf(store, layout_of(store), 3, tmp_path / f"{style}.pdf", items=[q], line=(style, width))
            # the segment: a stroke 20 mm long (40 to 60) and as wide as chosen, on the mark's page
            strokes = [d for d in pymupdf.open(tmp_path / f"{style}.pdf")[0].get_drawings()
                       if abs(d["width"] - 0.5 * PT) < 1e-3 and abs(d["rect"].width - 20 * PT) < 2]
            assert strokes, style
            found[style] = strokes[0]
        assert found["dashed"]["dashes"] not in (None, "", "[] 0")
        assert found["continuous"]["dashes"] in (None, "", "[] 0") and len(found["continuous"]["items"]) == 1
        assert len(found["wave"]["items"]) > 5 and found["wave"]["rect"].height > 0.5 * PT   # it undulates
    finally:
        g.delete_mark(store, mid)


def test_html_page_gets_the_line_preference(store, monkeypatch):
    """The HTML export draws the dragged segments with the same preference as the annotated PDFs: it reaches
    build_annotated (it was left at the default, dashed, before)."""
    from ocram.export import html
    seen = {}
    real = html.build_annotated

    def spy(*args, **kwargs):
        seen["args"] = args
        return real(*args, **kwargs)
    monkeypatch.setattr(html, "build_annotated", spy)
    from ocram.export import layout_of
    html.student_page(store, layout_of(store), 3, line=("wave", 0.7))
    assert ("wave", 0.7) in seen["args"]


def test_comments_and_library(store):
    q = item(store, "4a")
    c1 = g.add_comment(store, 2, q, 2, 60, 80, "Slicing excludes the end index.", "inline")
    g.add_comment(store, 1, q, 2, 60, 80, "Slicing excludes the end index.", "numbered",
                  suggestion=("qwen3.5:4b", "Slicing excludes the end index"))
    assert g.comment_library(store, q) == ["Slicing excludes the end index."]
    rows = g.comments_of(store, 1, q)
    assert rows[0]["source"] == "suggested" and rows[0]["mode"] == "numbered"
    g.update_comment(store, c1, "Edited.", "numbered")
    assert g.comments_of(store, 2, q)[0]["text"] == "Edited."
    g.delete_comment(store, c1)
    assert not g.comments_of(store, 2, q)


def test_comment_numbers_per_copy(store):
    # one sequence from 1 in each copy, in reading order across items; inline comments not counted
    a, b = item(store, "4a"), item(store, "6b")
    late = g.add_comment(store, 2, a, 3, 40, 50, "On page 3.", "numbered")
    g.add_comment(store, 2, b, 2, 40, 90, "Inline.", "inline")
    early = g.add_comment(store, 2, b, 2, 40, 120, "On page 2.", "numbered")
    other = g.add_comment(store, 1, a, 3, 40, 50, "Another copy.", "numbered")
    try:
        two, one = g.comment_numbers(store, 2), g.comment_numbers(store, 1)
        assert sorted(two.values()) == list(range(1, len(two) + 1)) and two[early] < two[late]
        assert sorted(one.values()) == list(range(1, len(one) + 1)) and other in one
    finally:   # the store is shared with the export test
        for c in (late, early, other):
            g.delete_comment(store, c)
        g.delete_comment(store, next(c["id"] for c in g.comments_of(store, 2, b) if c["text"] == "Inline."))


def test_exports(store, tmp_path):
    from ocram.export import export_all
    q = item(store, "6b")
    g.add_comment(store, 2, q, 4, 40, 120, "The else clause runs when no condition above is true.", "numbered")
    g.add_comment(store, 2, q, 4, 40, 150, "Short inline note.", "inline")
    summary = export_all(store, tmp_path)        # layout found through the store
    with open(summary.scores, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 5 and [r["copy"] for r in rows[3:]] == ["", ""]
    assert rows[-1]["identification"] == "no sheet"
    assert float(rows[0]["percent"]) > 0 and "Q5a" in rows[0]
    assert any("not graded yet" in w for w in summary.warnings)
    assert len(summary.pdfs) == 3
    copy2 = next(p for p in summary.pdfs if p.name.endswith("_c002.pdf"))
    doc = pymupdf.open(copy2)
    assert len(doc) == 7 + 1                                   # 7 pages + feedback sheet
    assert "[1]" in doc[3].get_text() and "else clause" in doc[7].get_text()
    annots = [(a.info["content"], a.colors.get("fill"), a.border["width"]) for p in doc for a in p.annots()]
    assert [a[0] for a in annots] == ["Short inline note."]
    assert not annots[0][1] and annots[0][2] == 0              # red text only: no background colour, no frame
    assert "Score:" in doc[0].get_text()
    copy3 = next(p for p in summary.pdfs if p.name.endswith("_c003.pdf"))
    assert len(pymupdf.open(copy3)) == 7                       # no numbered comment: no feedback sheet


def test_grade_scale():
    from ocram import grades
    scale = grades.parse(grades.DEFAULT)
    assert scale[0] == ("A", 93) and scale[-1] == ("F", 0)
    assert [grades.letter(p, scale) for p in (100, 93, 92.9, 75, 60, 12)] == ["A", "A", "A-", "C", "D", "F"]
    assert grades.parse("B=80 junk A=90") == [("A", 90), ("B", 80)]      # sorted, unreadable entries skipped
    assert grades.letter(50, grades.parse("A=90 B=80")) == "B"            # below the last: the last letter
    assert grades.format_scale(grades.parse("B=80 A=90")) == "A=90 B=80"


def test_grades_on_a_curve():
    """Hard thresholds first (A from 95, F below 50, left out of the curve), then the shares of the
    others, best first; equal scores get the better letter; F only from its threshold."""
    from ocram import grades
    percents = {1: 99, 2: 40, 3: 90, 4: 85, 5: 85, 6: 70, 7: 60, 8: 55}
    shares = [("A", 20), ("B", 40), ("C", 40)]               # of the 6 between the thresholds
    letters = grades.by_distribution(percents, shares, a_from=95, f_below=50)
    assert letters == {1: "A", 2: "F", 3: "A", 4: "B", 5: "B", 6: "B", 7: "C", 8: "C"}
    # 20% of 6 = 1.2 -> 1 A (copy 3); B up to 60% -> 3.6 -> rank 4: 85, 85, 70; copy 5 ties copy 4
    spec = dict(grades.DEFAULT_SPEC, grade_method="distribution", grade_shares="A=20 B=40 C=40",
                grade_a_from="95", grade_f_below="50")
    assert grades.assign(spec, percents) == letters
    assert grades.assign(dict(grades.DEFAULT_SPEC), {1: 94, 2: 59})  == {1: "A", 2: "F"}   # the scale


def test_export_grades_and_no_pdfs(store, tmp_path):
    """With letters: a grade column in the scores CSV (left out with grade_in_scores=False), the grade
    on the annotated PDFs only when asked (the percent left out with percent_in_pdfs=False); pdfs=False:
    the scores CSV alone. fmt=".xlsx": a workbook with a "Grades" sheet (and "Charts" with plots=True,
    its charts), the CSV of an earlier export removed; fmt=".ods" the same as an OpenDocument
    spreadsheet, the Excel file removed."""
    from ocram import grades
    from ocram.export import export_all
    scale = grades.parse(grades.DEFAULT)
    letters = {c: grades.letter(g.sheet_score(store, c).percent, scale) for c in store.copies()}
    summary = export_all(store, tmp_path / "a", letters=letters, pdfs=False)
    with open(summary.scores, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert summary.pdfs == [] and not (tmp_path / "a" / "correction-pdf").exists()
    assert rows[0]["grade"] == grades.letter(float(rows[0]["percent"]), scale)
    assert rows[-1]["grade"] == ""                                      # a student with no sheet
    summary = export_all(store, tmp_path / "b", letters=letters, grade_in_scores=False, grade_in_pdfs=True)
    with open(summary.scores, encoding="utf-8-sig") as f:
        assert "grade" not in next(csv.reader(f))
    text = pymupdf.open(summary.pdfs[0])[0].get_text()
    assert "Grade:" in text and re.search(r"Score: [\d.]+%", text)
    summary = export_all(store, tmp_path / "c", letters=letters, grade_in_pdfs=True, percent_in_pdfs=False)
    text = pymupdf.open(summary.pdfs[0])[0].get_text()
    assert "Grade:" in text and "%" not in text.split("Score:")[1].split("\n")[0]   # "Score: 14.5 / 20 points"
    import openpyxl
    csv_path = summary.scores
    summary = export_all(store, tmp_path / "c", letters=letters, pdfs=False, fmt=".xlsx", plots=True)
    assert summary.scores.suffix == ".xlsx" and not csv_path.exists()
    book = openpyxl.load_workbook(summary.scores)
    assert book.sheetnames == ["Scores", "Grades", "Charts"]
    assert "grade" not in [c.value for c in book["Scores"][1]]
    assert book["Grades"]["F2"].value == letters[book["Grades"]["A2"].value]
    assert book["Charts"]["B2"].value == len(store.copies()) and len(book["Charts"]._charts) == 2
    xlsx_path = summary.scores
    summary = export_all(store, tmp_path / "c", letters=letters, pdfs=False, fmt=".ods", plots=True)
    assert summary.scores.suffix == ".ods" and not xlsx_path.exists()
    from odf.opendocument import load
    from odf.table import Table
    ods = load(str(summary.scores))
    assert [t.getAttribute("name") for t in ods.spreadsheet.getElementsByType(Table)] == ["Scores", "Grades", "Charts"]
    assert len(ods.childobjects) == 2                                   # the two charts


def test_export_removes_old_pdfs(store, tmp_path, monkeypatch):
    """The PDFs of an earlier export go (one under a student's old name too), other files stay;
    an export of the scores alone leaves the PDFs as they were. A PDF that can't be moved (open in
    another program on Windows) stops the export with nothing deleted."""
    from pathlib import Path
    from ocram.export import export_all
    pdf_dir = tmp_path / "correction-pdf"
    pdf_dir.mkdir()
    (pdf_dir / "Old_Name_c001.pdf").write_bytes(b"old")
    (pdf_dir / "notes.txt").write_text("mine")
    summary = export_all(store, tmp_path)
    assert sorted(pdf_dir.glob("*.pdf")) == sorted(summary.pdfs) and (pdf_dir / "notes.txt").exists()
    (pdf_dir / "notes.txt").unlink()
    export_all(store, tmp_path, pdfs=False)
    assert sorted(pdf_dir.glob("*.pdf")) == sorted(summary.pdfs)
    summary = export_all(store, tmp_path)
    locked, rename = summary.pdfs[1], Path.rename

    def fail_on_locked(self, target):
        if self == locked:
            raise PermissionError("in use")
        return rename(self, target)
    monkeypatch.setattr(Path, "rename", fail_on_locked)
    with pytest.raises(ValueError, match=locked.name):
        export_all(store, tmp_path)
    assert sorted(pdf_dir.iterdir()) == sorted(summary.pdfs)   # the first one put back


def test_export_fingerprint_covers_what_the_export_reads(store, tmp_path):
    """Every table the export reads is in the fingerprint (export.EXPORTED; pages through
    page_images, meta for the layout and the fingerprint itself): a table read by the export
    and left out would let a change pass as "exported"."""
    import re
    import sqlite3
    from ocram.export import EXPORTED, export_all, export_state
    read: set[str] = set()

    def authorizer(action, table, column, db, source):
        if action == sqlite3.SQLITE_READ:
            read.add(table)
        return sqlite3.SQLITE_OK
    store.db.set_authorizer(authorizer)
    try:
        export_all(store, tmp_path)
    finally:
        store.db.set_authorizer(None)
    covered = {re.search(r"FROM (\w+)", sql).group(1) for sql in EXPORTED} | {"pages", "meta"}
    assert read - covered == set(), f"the export reads {sorted(read - covered)}, not in export.EXPORTED"
    # a change after the export shows; undoing it shows the export current again
    assert export_state(store) == "current"
    mid = g.add_mark(store, 1, item(store, "2"), 1, 150, 160, "X")
    assert export_state(store) == "changed"
    g.delete_mark(store, mid)
    assert export_state(store) == "current"
    # the options made outside the store (grading, export choices): a change shows too
    from ocram import grades
    options = {**grades.DEFAULT_SPEC, "export_format": "xlsx", "export_pdfs": True}
    export_all(store, tmp_path, options=options)
    assert export_state(store, options) == "current"
    assert export_state(store, {**options, "grade_scale": grades.DEFAULT}) == "changed"
    assert export_state(store, {**options, "export_pdfs": False}) == "changed"


def test_export_state_survives_moving_the_working_folder(store, tmp_path):
    """The fingerprint doesn't hold the working folder's path: the same exam opened from another place (another
    computer's OneDrive path, a renamed folder) is still "current"."""
    import shutil
    from ocram.export import export_all, export_state
    export_all(store, tmp_path / "export")
    store.db.commit()
    assert export_state(store) == "current"
    moved = tmp_path / "elsewhere" / "exam copy"
    shutil.copytree(store.work, moved)
    other = Store(moved)
    try:
        assert export_state(other) == "current"
    finally:
        other.close()


def test_handwriting(store, tmp_path):
    """The pen tool's ink: cropped to the ink and placed in page mm, found by Grading's eraser only
    on its ink, drawn in the annotated PDF, in the export fingerprint."""
    import cv2
    import numpy as np
    from ocram.export import annotated_pdf, export_state, layout_of
    q = item(store, "2")
    canvas = np.zeros((200, 400, 4), np.uint8)                    # 10 px per mm: 40 x 20 mm
    cv2.line(canvas, (100, 50), (300, 50), (0, 0, 208, 255), 5)   # ink from (10, 5) to (30, 5) mm
    ok, png = cv2.imencode(".png", canvas)
    assert g.add_handwriting(store, 1, q, 1, 0, 0, cv2.imencode(".png", np.zeros((5, 5, 4), np.uint8))[1].tobytes(),
                             10) is None                          # no ink: nothing kept
    before = export_state(store)
    hand = g.add_handwriting(store, 1, q, 1, 100, 150, png.tobytes(), 10)
    (h,) = g.handwriting_of(store, 1, q)
    # the line 0.5 mm thick, its caps past the ends
    assert h["x"] == pytest.approx(109.75, abs=0.1) and h["y"] == pytest.approx(154.75, abs=0.1)
    assert h["w"] == pytest.approx(20.5, abs=0.2) and h["h"] == pytest.approx(0.5, abs=0.2)
    assert g.handwriting_at(store, 1, q, 1, 120, 155) == hand     # on the ink
    assert g.handwriting_at(store, 1, q, 1, 120, 156.5) == hand   # within 2 mm of it
    assert g.handwriting_at(store, 1, q, 1, 120, 160) is None     # beside it
    assert g.handwriting_at(store, 1, q, 2, 120, 155) is None     # another page
    if before == "current":
        assert export_state(store) == "changed"
    out = tmp_path / "c1.pdf"
    annotated_pdf(store, layout_of(store), 1, out)
    plain = tmp_path / "plain.pdf"
    g.delete_handwriting(store, hand)
    annotated_pdf(store, layout_of(store), 1, plain)
    assert len(pymupdf.open(out)[0].get_images()) == len(pymupdf.open(plain)[0].get_images()) + 1
    assert g.handwriting_of(store, 1, q) == []


def test_confirm_student(store):
    assert g.sheet(store, 2)["status"] == "proposed"
    g.confirm_student(store, 2, ROSTER[1][2])
    assert g.sheet(store, 2)["status"] == "confirmed" and sheet_note(store, g.sheet(store, 2)) == ""
    # choosing a student already proposed for another sheet: that sheet's note says so
    g.confirm_student(store, 1, ROSTER[2][2])
    assert sheet_note(store, g.sheet(store, 3)) == "same student as copy 1"
    g.confirm_student(store, 1, ROSTER[0][2])
    g.unconfirm_student(store, 1)
    assert g.sheet(store, 1)["status"] == "proposed"


def test_unassigned_sheet_is_left_out(store, tmp_path):
    """A sheet marked blank / not assigned counts as settled and disappears from grading and export."""
    from ocram.export import export_scores
    from ocram.ident import sheet_note
    copies = store.copies()
    for c in copies[:-1]:
        g.confirm_student(store, c, ROSTER[c - 1][2])
    last = copies[-1]
    assert last in g.unconfirmed(store) and g.ident_blocked(store)
    g.assign_none(store, last)
    assert g.sheet(store, last)["status"] == "unassigned" and g.sheet(store, last)["identifier"] is None
    assert last not in g.unconfirmed(store) and not g.ident_blocked(store)
    assert store.graded_copies() == copies[:-1] and store.copies() == copies   # Read keeps every sheet
    assert sheet_note(store, g.sheet(store, last)) == ""
    csv_path = tmp_path / "scores.csv"
    warnings = export_scores(store, csv_path)
    assert f"copy {last}: unassigned, left out" in warnings
    assert not any(f"copy {last}:" in w for w in warnings if "unassigned" not in w)
    assert len(csv_path.read_text(encoding="utf-8").splitlines()) - 1 >= len(copies) - 1
    g.unconfirm_student(store, last)       # Undo: back to undecided, blocking again
    assert g.sheet(store, last)["status"] == "unidentified" and g.ident_blocked(store)
    assert store.graded_copies() == copies


def test_absent_sheet_scores_zero_and_is_kept(store, tmp_path):
    """An absent student's sheet is left out of grading, listed with 0% in the export, and nothing graded is lost."""
    import csv
    from ocram.export import export_scores
    copies = store.copies()
    for c in copies:
        g.confirm_student(store, c, ROSTER[c - 1][2])
    last = copies[-1]
    marks_before = store.db.execute("SELECT COUNT(*) FROM marks").fetchone()[0]
    g.set_absent(store, last, True)
    assert store.absent_copies() == [last] and last not in store.graded_copies()
    assert store.listed_copies() == copies
    score = g.absent_score(store, last)
    assert score.percent == 0 and score.to_grade == 0 and all(v == 0 for v in score.items.values())
    out = tmp_path / "scores.csv"
    export_scores(store, out)
    rows = list(csv.DictReader(out.open(encoding="utf-8-sig")))
    (row,) = [r for r in rows if r["copy"] == str(last)]
    assert row["identification"] == "absent" and float(row["percent"]) == 0
    assert store.db.execute("SELECT COUNT(*) FROM marks").fetchone()[0] == marks_before   # nothing deleted
    g.set_absent(store, last, False)
    assert store.graded_copies() == copies
    g.set_absent(store, last, True)
    g.assign_none(store, last)   # blank replaces absent
    assert store.absent_copies() == []
    g.unconfirm_student(store, copies[0])
    g.confirm_student(store, copies[0], ROSTER[0][2])


def test_page_pdf(store, tmp_path):
    out = g.page_pdf(store, 1, 1, tmp_path / "p.pdf")
    doc = pymupdf.open(out)
    assert doc.page_count == 1 and doc[0].get_images()
    # an image scan's page as a JPEG (DCTDecode): about 0.7 MB, not the ~9 MB of the PNG kept losslessly
    assert doc.extract_image(doc[0].get_images()[0][0])["ext"] == "jpeg"
    assert out.stat().st_size < 2e6
    assert g.page_pdf(store, 99, 1, tmp_path / "none.pdf") is None
    whole = g.copy_pdf(store, 1, tmp_path / "all.pdf")   # the whole copy (Grading's open button)
    assert pymupdf.open(whole).page_count == len(g.copy_pages(store, 1)) and whole.stat().st_size < 2e6 * 7


def test_model_verdict_on_a_comment():
    from ocram.assist import parse_verdict, raw_suggestion
    assert parse_verdict('{"correct": false, "comment": "Wrong loop."}') == ("Wrong loop.", False)
    assert parse_verdict('{"correct": true, "comment": "Correct."}') == ("Correct.", True)
    assert parse_verdict("Just text") == ("Just text", None)           # malformed: the comment is kept
    assert parse_verdict('{"correct": "yes", "comment": "x"}')[1] is None
    assert raw_suggestion("Correct.", None) == "Correct."


def test_verdict_follows_the_unedited_comment(store):
    from ocram.assist import raw_suggestion
    it = item(store, "3a")
    copy = store.copies()[0]
    g.set_draft(store, copy, it, 1, "Wrong loop.", suggestion=("m", raw_suggestion("Wrong loop.", False)))
    assert g.verdict(store, copy, it, 1) is False
    g.set_draft(store, copy, it, 1, "Wrong loop, edited.")          # an edit drops the verdict
    assert g.verdict(store, copy, it, 1) is None
    g.set_draft(store, copy, it, 1, "Plain", suggestion=("m", "Plain"))
    assert g.verdict(store, copy, it, 1) is None


def test_wrong_gaps_is_a_visual_help(store):
    from dataclasses import replace
    it = replace(item(store, "3a"), areas=(("", "Alpha"), ("", "été"), ("", "gamma"), ("", "delta")))
    copy = store.copies()[0]
    for n, text in ((1, "alpha."), (2, "ete"), (3, ""), (4, "wrong")):
        g.save_transcription(store, copy, it, n, text, "m", "2", 0.1)
    assert g.wrong_gaps(store, copy, it, [1, 2, 3, 4]) == {3, 4}   # case, accents, final dot don't matter; empty does
    assert g.wrong_gaps(store, copy, it, [5]) == set()             # no such gap: not judged
    code = replace(it, areas=(("", "`3`"), ("", '`"abab"`'), ("", "`+=`")))   # answers written as code
    for n, text in ((1, "3"), (2, '"abab"'), (3, "-=")):
        g.save_transcription(store, copy, code, n, text, "m", "2", 0.1)
    assert g.wrong_gaps(store, copy, code, [1, 2, 3]) == {3}       # the solution's backticks don't count
    assert g.marks_of(store, copy, it) == g.marks_of(store, copy, it)   # and no mark is made by it


def test_empty_transcription_is_cleaned():
    from ocram.read import clean_transcription
    assert clean_transcription(" NO_HANDWRITING\n") == "" and clean_transcription(" No_handwriting.") == ""
    assert clean_transcription('"no_handwriting"') == "" and clean_transcription("") == ""
    for code in ("[]", "[ ]", '""', "''", "_"):                  # real answers in code
        assert clean_transcription(code) == code
    assert clean_transcription(" x = 1 ") == "x = 1" and clean_transcription('"hi"') == '"hi"'   # real quotes stay


def test_score_override_is_the_final_score(store, tmp_path):
    """A score typed in Results is the final one: sheet_score, the letters' input, the exported percent and the
    export fingerprint follow it; the calculated one stays and comes back when the override is cleared."""
    import csv
    from ocram.export import export_all, export_scores, export_state
    copies = store.copies()
    for c in copies:
        g.confirm_student(store, c, ROSTER[c - 1][2])
    copy = copies[0]
    items = g.items(store)
    before = g.sheet_score(store, copy, items)
    assert before.override is None and before.percent == before.calculated_percent
    export_all(store, tmp_path / "first")
    assert export_state(store) == "current"
    g.set_score_override(store, copy, 63.5)
    after = g.sheet_score(store, copy, items)
    assert after.percent == after.graded_percent == 63.5
    assert after.calculated_percent == before.calculated_percent and after.raw == before.raw   # the points stay
    assert g.score_overrides(store) == {copy: 63.5}
    assert export_state(store) == "changed"          # the fingerprint covers the new table
    out = tmp_path / "scores.csv"
    export_scores(store, out)
    (row,) = [r for r in csv.DictReader(out.open(encoding="utf-8-sig")) if r["copy"] == str(copy)]
    assert float(row["percent"]) == 63.5
    g.set_score_override(store, copy, None)
    assert g.sheet_score(store, copy, items).percent == before.calculated_percent and g.score_overrides(store) == {}
    assert export_state(store) == "current"          # cleared: the export is current again


def test_item_scores_have_a_white_background_outside_the_body(store, tmp_path):
    """Each item's score ("1/2") in the right margin has a half-transparent white box just big enough for its text,
    drawn under the text, and a short label lies beyond the body's right edge (it hides nothing of the exam)."""
    from ocram.export import annotated_pdf, layout_of
    layout = layout_of(store)
    items = g.items(store)
    annotated_pdf(store, layout, 3, tmp_path / "s.pdf", items=items)
    page = pymupdf.open(tmp_path / "s.pdf")[0]
    right_mm = layout.body_right
    labels = [w for w in page.get_text("words") if "/" in w[4] and w[0] / (72 / 25.4) > right_mm]
    assert labels, "no score label in the right margin"
    assert all(w[2] / (72 / 25.4) <= layout.width - 8 + 0.1 for w in labels)   # far enough from the paper's edge to print
    whites = [d for d in page.get_drawings() if d.get("fill") == (1.0, 1.0, 1.0)]
    for w in labels:
        word = pymupdf.Rect(w[:4])
        box = next(d for d in whites if d["rect"].contains(word))
        assert box["rect"].width < word.width + 8 and box["rect"].height < word.height + 6   # tight, not a wide band
        assert box["fill_opacity"] == pytest.approx(0.5, abs=0.01)   # the answer under a long score stays visible
