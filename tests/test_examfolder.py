"""Working folders (omr/examfolder.py): a new exam from the package's template and style
builds on its own (omr/build.py)."""

import json
import shutil

import pytest

from omr.build import BuildError, build
from omr.examfolder import ExamInfo, config, exam_source, init_exam, items_file, save_config
from omr.items import heading, parse_items
from omr.layout import load_layout

QUIZ = ExamInfo("CS999", "Test", "Quiz", "Spring", 2027, number=2)


def test_exam_info():
    assert (QUIZ.title, QUIZ.term_name, QUIZ.term_code, QUIZ.exam_code) == ("Quiz 2", "Spring 2027", "S27", "Q2")
    assert QUIZ.exam_id == "CS999-S27-Q2" and QUIZ.file_name() == "quiz-2_CS999-S27.typ"
    final = ExamInfo("CP1", "Intro", "In-class assignment", "Summer", 2026)
    assert final.exam_id == "CP1-U26-A" and final.file_name() == "in-class-assignment_CP1-U26.typ"
    for bad in (dict(course_code="cp1"), dict(course_code="CP-1"), dict(kind="Exam"), dict(term="Winter"),
                dict(year=26), dict(number=0)):
        with pytest.raises(ValueError):
            ExamInfo(**({"course_code": "CP1", "course_title": "T", "kind": "Quiz", "term": "Fall", "year": 2026}
                        | bad))


def test_init_exam(tmp_path):
    folder = tmp_path / "quiz"
    source = init_exam(folder, QUIZ.file_name(), QUIZ)
    assert (folder / "build" / "omr.typ").exists() and (folder / "scans").is_dir()
    readme = (folder / "README.md").read_text(encoding="utf-8")
    assert "quiz-2_CS999-S27_copies_to_print.pdf" in readme and "omr correct-gui" in readme
    assert "quiz-2_CS999-S27.typ" in readme and "@" + "STEM@" not in readme
    text = source.read_text(encoding="utf-8")
    assert "@" not in text
    assert 'course-code: "CS999"' in text and 'term-code: "S27"' in text
    assert 'exam-code: "Q2"' in text and 'short: "CS999 Quiz 2"' in text
    assert config(folder) == {"source": source.name, "course_code": "CS999", "course_title": "Test",
                              "exam": "Quiz 2", "exam_code": "Q2", "term": "Spring 2027", "term_code": "S27"}
    assert exam_source(folder) == source
    assert (folder / "export" / "exam.toml").exists() and not (folder / "exam.toml").exists()


def test_init_needs_a_folder_without_exam(tmp_path):
    (tmp_path / "roster.csv").write_text("First name,Last name,Email address\n")   # kept
    save_config(tmp_path, {"roster": "roster.csv"})
    init_exam(tmp_path, "a.typ", QUIZ)
    assert (tmp_path / "roster.csv").exists()
    assert config(tmp_path) == {"roster": "roster.csv", "source": "a.typ"} | QUIZ.config()
    with pytest.raises(ValueError):
        init_exam(tmp_path, "b.typ", QUIZ)  # has an exam source now
    other = tmp_path / "other"
    other.mkdir()
    (other / "README.md").write_text("notes\n")
    with pytest.raises(ValueError):
        init_exam(other, "b.typ", QUIZ)     # would overwrite the README
    with pytest.raises(ValueError):
        init_exam(tmp_path / "third", "sub/b.typ", QUIZ)
    with pytest.raises(ValueError):
        init_exam(tmp_path / "fourth", "b.tex", QUIZ)   # not a Typst source


def test_initialized_exam_builds(tmp_path):
    source = init_exam(tmp_path, "exam.typ", QUIZ)
    built = build(source)
    assert built.pdf == tmp_path / "exam.pdf" and built.warnings == [] and built.total_weight == 28
    assert build(source, solutions=True).pdf == tmp_path / "exam_solutions.pdf"
    assert (tmp_path / "exam_solutions.pdf").exists() and not list((tmp_path / "build").glob("*.pdf"))
    layout = load_layout(tmp_path / "build" / "exam.omr.csv")
    assert layout.pdf_path() == tmp_path / "exam.pdf"
    assert layout.exam == "CS999-S27-Q2" and layout.n_pages >= 1 and not layout.legacy_qr
    assert sum(g.weight for g in layout.grading if not g.bonus) == 28
    # one box of each kind, the bubbles with their correct choice
    kinds = {b.kind for b in layout.boxes}
    assert {"firstname", "lastname", "identifier", "choice", "multichoice", "answer-area", "marker", "qr",
            "footer"} <= kinds
    assert [b.label for b in layout.boxes if b.kind == "choice" and b.correct] == ["C"]
    # question texts and solutions (omr/items.py)
    assert heading(items_file(source)) == ("CS999 – Test", "Quiz 2 · Spring 2027")
    items = parse_items(source)
    assert items[("1", "")].text.startswith("Multiple choice. Which of the following") and \
        items[("1", "")].solution.startswith("Correct: C (`num`)")
    assert items[("3", "")].areas[1] == ('`"ab" * 2`', '`"abab"`')
    assert items[("4", "b")].text.startswith("Lists. Consider the list") and "(b) How is a tuple" in items[("4", "b")].text
    assert items[("6", "")].solution == "```\ndef double(x):\n    return 2 * x\n```" and items[("6", "")].section == "Problems"
    # the exam copies PDF's QR codes: <exam>/<copy>/<page>, 14 mm, recognised by the scan
    import pymupdf
    from omr.align import read_qr
    from omr.printing import make_print_pdf
    from omr.scan import check_code
    from synth import render
    assert layout.qr_box(1).w == 14
    qr = layout.qr_box(1)
    square = pymupdf.Rect(qr.x, qr.y, qr.x + qr.w, qr.y + qr.h) * (72 / 25.4)
    drawn = lambda page: [d for d in page.get_drawings() if d["rect"].intersects(square)]
    assert not drawn(pymupdf.open(tmp_path / "exam.pdf")[0])   # the proof-reading exam PDF: no QR code
    make_print_pdf(layout, layout.pdf_path(), 2, tmp_path / "print.pdf")
    doc = pymupdf.open(tmp_path / "print.pdf")
    assert drawn(doc[0])
    text = read_qr(render(doc, layout.n_pages), layout)   # copy 2, page 1
    assert text == "CS999-S27-Q2/2/1" and check_code(text, layout) == (2, 1, None)
    # the footer: "Copy 2 · page 1/N" over "1 / N" (covered with white)
    assert f"Copy 2 \u00b7 page 1/{layout.n_pages}" in doc[layout.n_pages].get_text()


def test_build_checks_grading(tmp_path):
    """Answer space without grading: a warning; grading or answer space outside the parts of a
    question with parts: an error. Typst errors are BuildError."""
    source = init_exam(tmp_path, "exam.typ", QUIZ)
    head = source.read_text(encoding="utf-8").split("= Theory questions")[0]
    cases = {
        '#question("Q")[#answer(lines: 1)[x]]': "question 1 has answer space but no max and weight",
        '#question("Q", max: 1, weight: 1)[#part(max: 1, weight: 1)[#answer(lines: 1)[x]]]': "max and weight and also parts",
        '#question("Q")[#answer(lines: 1)[x] #part(max: 1, weight: 1)[#answer(lines: 1)[x]]]': "answer space outside them",
        '#question("Q", max: 1)[#answer(lines: 1)[x]]': "max and weight must both be given",
        '#question("Q", max: 1, weight: 1)[#answr(lines: 1)[x]]': "unknown variable: answr",
    }
    for body, message in cases.items():
        source.write_text(head + body, encoding="utf-8")
        if "no max and weight" in message:
            assert build(source).warnings == [message]
            continue
        with pytest.raises(BuildError, match=message):
            build(source)
    data = json.loads(items_file(source).read_text(encoding="utf-8"))
    assert data["course"] == "CS999 – Test" and data["print"] == {}   # from the warning case


def test_app_build(tmp_path):
    """The apps' build (omr/gui/common.py): the PDFs next to the source, layout and items files in build/."""
    from omr.gui.common import build as app_build
    source = init_exam(tmp_path, "exam.typ", QUIZ)
    lines = []
    for solutions in (False, True):
        app_build(source, solutions)(lines.append, lambda *_: None)
    assert (tmp_path / "exam.pdf").exists() and (tmp_path / "exam_solutions.pdf").exists()
    assert (tmp_path / "build" / "exam.omr.csv").exists() and (tmp_path / "build" / "exam.items.json").exists()
    assert lines[0] == "built exam.pdf and build/exam.omr.csv; total weight of the graded items: 28"


def test_read_dir(tmp_path):
    from omr.examfolder import exam_folder_of, read_dir
    read = tmp_path / "build" / "read"
    assert read_dir(tmp_path) == read and not read.exists()
    assert exam_folder_of(read) == tmp_path
    for old in ("work", "processing"):       # an older folder's work/ or processing/ is moved to build/read/
        shutil.rmtree(tmp_path / "build", ignore_errors=True)
        (tmp_path / old).mkdir()
        (tmp_path / old / "results.sqlite").write_bytes(b"")
        assert read_dir(tmp_path) == read and not (tmp_path / old).exists()
        assert (read / "results.sqlite").exists()
    # export/exam_info/ of a previous version: exam.toml and the store move back
    from omr.examfolder import exam_file, results_db
    shutil.rmtree(tmp_path / "build")
    info = tmp_path / "export" / "exam_info"
    info.mkdir(parents=True)
    (info / "results.sqlite").write_bytes(b"")
    (info / "exam.toml").write_text("source = 'a.typ'\n")
    assert results_db(read) == read / "results.sqlite" and (read / "results.sqlite").exists()
    assert exam_file(tmp_path) == tmp_path / "export" / "exam.toml" and config(tmp_path) == {"source": "a.typ"}
