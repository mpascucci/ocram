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


def test_long_question_blank_pages(tmp_path):
    """lines: false: empty answer pages, each a sketch area; no answer pages in the solutions PDF."""
    source = init_exam(tmp_path, "exam.typ", QUIZ)
    source.write_text(source.read_text(encoding="utf-8")
                      + '\n#long-question("Drawing", max: 2, weight: 2, pages: 2, lines: false)[Draw it.][A tree.]\n',
                      encoding="utf-8")
    assert build(source).warnings == []
    layout = load_layout(tmp_path / "build" / "exam.omr.csv")
    pages = [b for b in layout.boxes if b.kind == "answer-area" and b.question == "9"]
    assert [b.label for b in pages] == ["sketch", "sketch"] and [b.page for b in pages] == [layout.n_pages - 1,
                                                                                          layout.n_pages]
    item = parse_items(source)[("9", "")]
    assert item.text.endswith("[sketch]\n\n[sketch]") and [a[1] for a in item.areas] == ["A tree.", "(continued)"]
    import pymupdf
    build(source, solutions=True)
    solutions = "".join(p.get_text() for p in pymupdf.open(tmp_path / "exam_solutions.pdf"))
    assert "A tree." in solutions and "Answer page" not in solutions


def test_skipped_question(tmp_path):
    """skip: true leaves a question out of both PDFs: not numbered, nothing recorded."""
    source = init_exam(tmp_path, "exam.typ", QUIZ)
    source.write_text(source.read_text(encoding="utf-8")
                      + '\n#question("Left out", max: 1, weight: 1, skip: true)[Not asked. #answer(lines: 2)[No.]]\n'
                      + '#long-question("Also out", max: 2, weight: 2, skip: true)[Nor this.][No.]\n'
                      + '#question("Last", max: 1, weight: 1)[Asked. #answer(lines: 2)[Yes.]]\n',
                      encoding="utf-8")
    build(source)
    items = parse_items(source)
    assert items[("9", "")].title == "Last" and ("10", "") not in items
    import pymupdf
    build(source, solutions=True)
    for pdf in ("exam.pdf", "exam_solutions.pdf"):
        text = "".join(p.get_text() for p in pymupdf.open(tmp_path / pdf))
        assert "Asked." in text and "Not asked" not in text and "Nor this" not in text


def test_initialized_exam_builds(tmp_path):
    source = init_exam(tmp_path, "exam.typ", QUIZ)
    built = build(source)
    assert built.pdf == tmp_path / "exam.pdf" and built.warnings == [] and built.total_weight == 44
    assert build(source, solutions=True).pdf == tmp_path / "exam_solutions.pdf"
    assert (tmp_path / "exam_solutions.pdf").exists() and not list((tmp_path / "build").glob("*.pdf"))
    layout = load_layout(tmp_path / "build" / "exam.omr.csv")
    assert layout.pdf_path() == tmp_path / "exam.pdf"
    assert layout.exam == "CS999-S27-Q2" and layout.n_pages >= 1 and not layout.legacy_qr
    assert sum(g.weight for g in layout.grading if not g.bonus) == 44
    # one box of each kind, the bubbles with their correct choice
    kinds = {b.kind for b in layout.boxes}
    assert {"firstname", "lastname", "identifier", "choice", "multichoice", "answer-area", "marker", "qr",
            "footer"} <= kinds
    assert [b.label for b in layout.boxes if b.kind == "choice" and b.correct] == ["C"]
    # the sketch: an answer area labelled sketch, as high as asked
    (sk,) = [b for b in layout.boxes if b.kind == "answer-area" and b.label == "sketch"]
    assert (sk.question, sk.part) == ("7", "") and abs(sk.h - 70) < 0.01
    # question texts and solutions (omr/items.py)
    import pymupdf
    assert heading(items_file(source)) == ("CS999 – Test", "Quiz 2 · Spring 2027")
    items = parse_items(source)
    assert items[("1", "")].text.startswith("Multiple choice. Which of the following") and \
        items[("1", "")].solution.startswith("Correct: C (`num`)")
    assert items[("3", "")].areas[1] == ('`"ab" * 2`', '`"abab"`')
    assert items[("4", "b")].text.startswith("Question with parts. Consider the list") and "(b) How is a tuple" in items[("4", "b")].text
    assert items[("7", "")].text.endswith("[sketch]") and items[("7", "")].solution.startswith("Start → read")
    assert items[("6", "")].solution == "```\ndef double(x):\n    return 2 * x\n```"   # a code answer
    # the long question: one ruled answer page of its own, the model answer with it
    (page,) = [b for b in layout.boxes if b.kind == "answer-area" and b.question == "8"]
    assert page.label == "" and page.h > 200 and page.page == layout.n_pages
    assert items[("8", "")].solution.startswith("A `while` loop") and items[("8", "")].section == "Problems"
    assert items[("8", "")].areas[0][1].startswith("A `while`")
    assert "Answer page – Question 8" in pymupdf.open(tmp_path / "exam.pdf")[page.page - 1].get_text()
    # the exam copies PDF's QR codes: <exam>/<copy>/<page>, 14 mm, recognised by the scan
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
    question with parts, two choice groups in an item or one with other answer space: an error.
    Typst errors are BuildError."""
    source = init_exam(tmp_path, "exam.typ", QUIZ)
    head = source.read_text(encoding="utf-8").split("= Theory questions")[0]
    cases = {
        '#question("Q")[#answer(lines: 1)[x]]': "question 1 has answer space but no max and weight",
        '#question("Q", max: 1, weight: 1)[#part(max: 1, weight: 1)[#answer(lines: 1)[x]]]': "max and weight and also its part",
        '#question("Q", max: 1, weight: 1)[#part(max: 1, weight: 1)[#answer(lines: 1)[x]] #part(max: 1, weight: 1)[#blank[y]]]':
            "max and weight and also parts",
        '#question("Q")[#answer(lines: 1)[x] #part(max: 1, weight: 1)[#answer(lines: 1)[x]]]': "answer space outside them",
        '#question("Q", max: 1)[#answer(lines: 1)[x]]': "max and weight must both be given",
        '#question("Q", max: 1, weight: 1)[#answr(lines: 1)[x]]': "unknown variable: answr",
        '#question("Q", max: 1, weight: 1)[#choices([a], correct[b]) #checkboxes(correct[c], [d])]':
            "question 1 has more than one #choices or #checkboxes",
        '#question("Q", max: 1, weight: 1)[#choices([a], correct[b]) #choices([c], correct[d])]':
            "question 1 has more than one #choices or #checkboxes",
        '#question("Q")[#part(max: 1, weight: 1)[#checkboxes(correct[a], [b]) #blank[x]]]':
            "question 1 has multiple choice and also other answer space",   # its only part: no letter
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


def test_bonus_part(tmp_path):
    """A bonus sub-question (a part with bonus: true, as the editor writes it): the BONUS tag,
    recorded as bonus, its weight out of the total, its points above it."""
    import pymupdf
    from omr import editor as E, grading as g
    from omr.read import load_items
    from omr.store import Store
    intro, subs = [], [E.new_sub("answer"), E.new_sub("choices")]
    subs[0].max, subs[0].weight = "2", "3"
    subs[1].bonus = "true"
    body, points = E.write_group(intro, subs)
    assert points == {"max": None, "weight": None, "bonus": None} and "#part(max: 1, weight: 1, bonus: true)[" in body
    source = init_exam(tmp_path, "exam.typ", QUIZ)
    head = source.read_text(encoding="utf-8").split("= Theory questions")[0]
    body = body.replace("#answer(lines: 3)[]", "#answer(lines: 1)[a]").replace("#choices([], correct[])",
                                                                              "#choices([x], correct[y])")
    source.write_text(head + f'#question("Q")[\n{E.indent(body)}]\n', encoding="utf-8")
    built = build(source)
    assert built.total_weight == 3   # the bonus part's weight not counted
    assert "BONUS" in pymupdf.open(source.with_suffix(".pdf"))[0].get_text()
    layout = load_layout(tmp_path / "build" / "exam.omr.csv")
    assert [(r.part, r.bonus) for r in layout.grading] == [("a", False), ("b", True)]
    work = tmp_path / "work"
    work.mkdir()
    store = Store(work)
    load_items(store, layout, source, print)
    items = g.items(store)
    score = g.sheet_score(store, 1, items)
    assert score.total_weight == 3
    full = sum(g.item_score(i, 0) for i in items)   # every answer right: above 100%
    assert full / score.total_weight * 100 == pytest.approx(400 / 3)   # (3 + 1) / 3


def test_only_part(tmp_path):
    """A question's only part (the exam editor's way): no letter in the PDF, graded and read as
    the question's item (Q1), its text joined to the question's; parts lettered with two."""
    import pymupdf
    from omr.items import parse_items
    source = init_exam(tmp_path, "exam.typ", QUIZ)
    head = source.read_text(encoding="utf-8").split("= Theory questions")[0]
    source.write_text(head + """#question("Alone")[
  #part(max: 3, weight: 3)[
    Write the value of each expression.
    + `7 // 2` #blank[`3`]
    + `1 + 1` #blank[`2`]
  ]
]
#question("Two")[
  Intro.
  #part(max: 1, weight: 2)[Pick. #choices([a], correct[b])]
  #part(max: 2, weight: 1)[Explain. #answer(lines: 2)[x]]
]
""", encoding="utf-8")
    assert build(source).total_weight == 6
    layout = load_layout(tmp_path / "build" / "exam.omr.csv")
    assert [(r.question, r.part) for r in layout.grading] == [("1", ""), ("2", "a"), ("2", "b")]
    assert {b.part for b in layout.boxes if b.question == "1"} == {""}
    items = parse_items(source)
    assert items[("1", "")].text.startswith("Alone. Write the value") and len(items[("1", "")].areas) == 2
    text = pymupdf.open(source.with_suffix(".pdf"))[0].get_text()
    assert "a) Pick" in text.replace("\n", " ") and "a) Write" not in text.replace("\n", " ")


def test_sketch_height(tmp_path):
    """A sketch keeps its height, at most one page with what comes before it in its question;
    what follows it is not counted: a warning when it runs past the bottom margin."""
    source = init_exam(tmp_path, "exam.typ", QUIZ)
    head = source.read_text(encoding="utf-8").split("= Theory questions")[0]
    source.write_text(head + """
#question("Small", max: 1, weight: 1)[Draw. #sketch(height: 5cm)[a]]
#question("Tall", max: 1, weight: 1)[Draw. #sketch(height: 40cm)[b]]
#question("Tall, then lines", max: 1, weight: 1)[Draw. #sketch(height: 40cm)[c] Explain. #answer(lines: 2)[d]]
""", encoding="utf-8")
    built = build(source)
    assert built.warnings == ["question 3: answer space runs past the bottom margin of the page: make its sketch shorter"]
    layout = load_layout(tmp_path / "build" / "exam.omr.csv")
    sketches = {b.question: b for b in layout.boxes if b.label == "sketch"}
    assert abs(sketches["1"].h - 50) < 0.01
    for q in ("2", "3"):   # each on a page of its own, down to the bottom margin (297 - 30 mm)
        b = sketches[q]
        assert b.page not in {o.page for o in sketches.values() if o is not b}
        assert 260 < b.y + b.h <= 267
    assert json.loads(items_file(source).read_text(encoding="utf-8"))["items"][0]["sketches"] == [True]


def test_app_build(tmp_path):
    """The apps' build (omr/gui/common.py): the PDFs next to the source, layout and items files in build/."""
    from omr.gui.common import build as app_build
    source = init_exam(tmp_path, "exam.typ", QUIZ)
    lines = []
    for solutions in (False, True):
        app_build(source, solutions)(lines.append, lambda *_: None)
    assert (tmp_path / "exam.pdf").exists() and (tmp_path / "exam_solutions.pdf").exists()
    assert (tmp_path / "build" / "exam.omr.csv").exists() and (tmp_path / "build" / "exam.items.json").exists()
    assert lines[0] == "built exam.pdf and build/exam.omr.csv; total weight of the graded items: 44"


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
