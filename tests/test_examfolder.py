"""Working folders (ocram/examfolder.py): a new exam from the package's template and style
builds on its own (ocram/build.py)."""

import json
import shutil

import pytest

from ocram.build import BuildError, build
from ocram.examfolder import ExamInfo, config, exam_source, init_exam, items_file, save_config
from ocram.items import heading, parse_items
from ocram.layout import load_layout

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
    assert "quiz-2_CS999-S27_copies_to_print.pdf" in readme and "ocram correct-gui" in readme
    assert "quiz-2_CS999-S27.typ" in readme and "@" + "STEM@" not in readme
    text = source.read_text(encoding="utf-8")
    assert "@" not in text
    assert 'course-code: "CS999"' in text and 'term-code: "S27"' in text
    assert 'exam-code: "Q2"' in text and 'short: "CS999 Quiz 2"' in text
    assert config(folder) == {"source": source.name}   # the codes and titles are in the header, not here
    assert exam_source(folder) == source
    assert (folder / "build" / "exam.toml").exists() and not (folder / "export" / "exam.toml").exists()


def test_init_empty_exam(tmp_path):
    from ocram.build import build
    source = init_exam(tmp_path / "e", QUIZ.file_name(), QUIZ, empty=True)
    text = source.read_text(encoding="utf-8")
    assert "@" not in text and "\n#question-block(" not in text and "= Questions" in text
    assert 'exam-code: "Q2"' in text and "instructions: auto" in text
    build(source)


def test_init_needs_a_folder_without_exam(tmp_path):
    (tmp_path / "roster.csv").write_text("First name,Last name,Email address\n")   # kept
    save_config(tmp_path, {"id_label": "Student ID"})
    init_exam(tmp_path, "a.typ", QUIZ)
    assert (tmp_path / "roster.csv").exists()
    assert config(tmp_path) == {"id_label": "Student ID", "source": "a.typ"}   # what was chosen is kept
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


def test_drawing_pages(tmp_path):
    """#drawing(pages: 2): empty answer pages, each a sketch area; no answer pages in the solutions PDF."""
    source = init_exam(tmp_path, "exam.typ", QUIZ)
    source.write_text(source.read_text(encoding="utf-8")
                      + '\n#question-block(title: "Drawing")[#drawing(error-budget: 2, weight: 2, pages: 2)[Draw it.][A tree.]]\n',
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
                      + '\n#question-block(title: "Left out", skip: true)[#open-question[Not asked.][No.]]\n'
                      + '#question-block(title: "Also out")[#open-question(skip: true, pages: 1)[Nor this.][No.]]\n'
                      + '#question-block(title: "Last")[#open-question(skip: true)[Nor that.][No.]\n'
                      + '  #open-question[Asked.][Yes.]]\n',
                      encoding="utf-8")
    build(source)
    items = parse_items(source)
    assert items[("9", "")].title == "Last" and ("10", "") not in items and ("9", "a") not in items
    import pymupdf
    build(source, solutions=True)
    for pdf in ("exam.pdf", "exam_solutions.pdf"):
        text = "".join(p.get_text() for p in pymupdf.open(tmp_path / pdf))
        assert "Asked." in text and "Not asked" not in text and "Nor this" not in text and "Nor that" not in text
        assert "a) Asked" not in text.replace("\n", " ")   # the only sub-question left: no letter


def test_initialized_exam_builds(tmp_path):
    source = init_exam(tmp_path, "exam.typ", QUIZ)
    built = build(source)
    assert built.pdf == tmp_path / "exam.pdf" and built.warnings == [] and built.total_weight == 52
    assert build(source, solutions=True).pdf == tmp_path / "exam_solutions.pdf"
    assert (tmp_path / "exam_solutions.pdf").exists() and not list((tmp_path / "build").glob("*.pdf"))
    layout = load_layout(tmp_path / "build" / "exam.omr.csv")
    assert layout.pdf_path() == tmp_path / "exam.pdf"
    assert layout.exam == "CS999-S27-Q2" and layout.n_pages >= 1 and not layout.legacy_qr
    assert sum(g.weight for g in layout.grading if not g.bonus) == 52
    # one box of each kind, the bubbles with their correct choice
    kinds = {b.kind for b in layout.boxes}
    assert {"firstname", "lastname", "identifier", "choice", "multichoice", "answer-area", "marker", "qr",
            "footer"} <= kinds
    assert [(b.question, b.part, b.label) for b in layout.boxes if b.kind == "choice" and b.correct] == [
        ("1", "", "C"), ("4", "c", "B")]
    # the sketch: an answer area labelled sketch, as high as asked
    (sk,) = [b for b in layout.boxes if b.kind == "answer-area" and b.label == "sketch"]
    assert (sk.question, sk.part) == ("7", "") and abs(sk.h - 70) < 0.01
    # question texts and solutions (ocram/items.py)
    import pymupdf
    assert heading(items_file(source)) == ("Test", "Quiz 2 · Spring 2027")
    items = parse_items(source)
    assert items[("1", "")].text.startswith("Multiple choice. What is the capital") and \
        items[("1", "")].solution.startswith("Correct: C (Canberra)")
    assert items[("3", "a")].areas[1] == ('$100/4 =$', '25')   # math as text
    assert [a[1] for a in items[("3", "b")].areas] == ["hydrogen", "oxygen", "100", "0"]   # a text
    assert items[("4", "b")].text.startswith("Several parts. The table and the picture show") and "(b) Which planet is closer" in items[("4", "b")].text
    assert [len(items[("4", p)].areas) for p in "abc"] == [2, 1, 0]   # fill the gaps, open question, choice
    assert items[("7", "")].text.endswith("[sketch]") and items[("7", "")].solution.startswith("A rectangle")
    assert items[("6", "")].solution == "```\ndef to_fahrenheit(c):\n    return c * 9 / 5 + 32\n```"   # a code answer
    # the long question: one ruled answer page of its own, the model answer with it
    (page,) = [b for b in layout.boxes if b.kind == "answer-area" and b.question == "8"]
    assert page.label == "" and page.h > 200 and page.page == layout.n_pages
    assert items[("8", "")].solution.startswith("Any clear text") and items[("8", "")].section == "Problems"
    assert items[("8", "")].areas[0][1].startswith("Any clear text")
    assert "Answer page – Question 8" in pymupdf.open(tmp_path / "exam.pdf")[page.page - 1].get_text()
    # the exam copies PDF's QR codes: <exam>/<copy>/<page>, 14 mm, recognised by the scan
    from ocram.align import read_qr
    from ocram.printing import make_print_pdf
    from ocram.scan import check_code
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


def test_build_checks_structure(tmp_path):
    """The style checks what is written as it builds: a Typst error (BuildError) with the message
    and the line of the exam source."""
    source = init_exam(tmp_path, "exam.typ", QUIZ)
    head = source.read_text(encoding="utf-8").split("= Theory questions")[0]
    q = lambda body: '#question-block(title: "Q")[\n  ' + body + "\n]\n"
    mc = "[Pick.][\n  - a\n  - #correct[b]\n]"
    cases = {
        q("#open-question[x]"): "#open-question takes [question text][solution]: found 1 block",
        q("#open-question[x][y][z]"): "found 3 blocks",
        q("#open-question(lines: 2, pages: 1)[x][y]"): "#open-question takes lines: or pages:, not both",
        q("#open-question(max: 2)[x][y]"): "#open-question has no argument max: it takes error-budget:",
        q("#open-question(lines: 0)[x][y]"): "lines: must be a whole number above 0",
        q("#drawing(height: 3)[x][y]"): "height: is a length",
        q("#multiple-choice[Pick.][\n  - a\n  - b\n]"): "no right option: mark the right options with #correct",
        q('#multiple-choice("mark all")' + mc): "#multiple-choice takes no shape argument",
        q("#multiple-choice(multiple: true)" + mc): "#multiple-choice has no argument multiple",
        q("#multiple-choice[Pick.][a, #correct[b]]"): "the options block of #multiple-choice holds only list items",
        q("#multiple-choice[Pick #correct[x].]" + "[\n  - a\n  - #correct[b]\n]"): "#correct in the question text",
        q("#fill-gaps[no gap]"): "#fill-gaps needs at least one gap",
        q("#fill-gaps[`7 // 2 #blank[3]`]"): "#blank inside backticks is printed as text",
        q("#fill-gaps[a #blank[x]][the answer: #blank[x]]"): "#blank in the comment of #fill-gaps",
        q("#open-question[x #blank[y]][z]"): "#blank in the question text of #open-question",
        q("Intro #blank[42]\n  #open-question[x][y]"): "#blank outside #fill-gaps",
        q("#list([#open-question[x][y]])"): "#open-question inside other content of the #question-block",
        q("#open-question[x][y]\n  #open-question(pages: 2)[x][y]"): "pages: only on the only sub-question",
        q("Only text."): "has no sub-question",
        '#question-block(title: "Q", weight: 2)[#open-question[x][y]]': "#question-block has no argument weight",
        '#question-block("Q")[#open-question[x][y]]': "every argument is named: title",
        '#question-block[#open-question[x][y]]': "#question-block needs a title",
        q('#question-block(title: "R")[#open-question[x][y]]'): "a #question-block inside a #question-block",
        "#open-question[Explain recursion.][y]": "#open-question outside a #question-block (“Explain recursion.”)",
        "Text #blank[42]": "#blank[42] outside #fill-gaps",
        q("#answr(lines: 1)[x]"): "unknown variable: answr",
    }
    for body, message in cases.items():
        source.write_text(head + body, encoding="utf-8")
        with pytest.raises(BuildError) as e:
            build(source)
        assert message in str(e.value)
        if not body.startswith(("#open-question", "Text")):   # those checked on the whole document
            assert "exam.typ:" in str(e.value)   # the line of the exam source
    source.write_text(head + q("#open-question[x][y]"), encoding="utf-8")
    assert build(source).warnings == []
    data = json.loads(items_file(source).read_text(encoding="utf-8"))
    assert data["course"] == "Test" and data["print"] == {}


def test_points_defaults(tmp_path):
    """error-budget: defaults to the right options of a multiple choice, the gaps of fill the
    gaps, 1 otherwise; weight: to 1; one right option gives round bubbles, two or more boxes."""
    source = init_exam(tmp_path, "exam.typ", QUIZ)
    head = source.read_text(encoding="utf-8").split("= Theory questions")[0]
    source.write_text(head + """#question-block(title: "Defaults")[
  #multiple-choice[One.][
    - a
    - #correct[b]
  ]
  #multiple-choice[All.][
    + #correct[a]
    + #correct[b]
    + c
  ]
  #fill-gaps[Three #blank[x], #blank[y] and #blank[z].]
  #open-question[Open.][o]
  #drawing(error-budget: 3, weight: 2.5)[Draw.][d]
]
""", encoding="utf-8")
    assert build(source).total_weight == 6.5
    layout = load_layout(tmp_path / "build" / "exam.omr.csv")
    assert [(r.part, r.error_budget, r.weight) for r in layout.grading] == [("a", 1, 1), ("b", 2, 1), ("c", 3, 1),
                                                                   ("d", 1, 1), ("e", 3, 2.5)]
    kinds = {b.part: b.kind for b in layout.boxes if b.kind in ("choice", "multichoice")}
    assert kinds == {"a": "choice", "b": "multichoice"}
    assert [b.label for b in layout.boxes if b.kind == "multichoice" and b.correct] == ["A", "B"]


def test_fill_gaps_text_block(tmp_path):
    """#fill-gaps records its whole text block (letter, text, gaps), never split across pages:
    one taller than a page is a BuildError."""
    source = init_exam(tmp_path, "exam.typ", QUIZ)
    head = source.read_text(encoding="utf-8").split("= Theory questions")[0]
    source.write_text(head + """#question-block(title: "Q")[
  #open-question[Open.][o]
  #fill-gaps[Fill:
    + one #blank[1]
    + two #blank[2]
  ]
]
""", encoding="utf-8")
    build(source)
    layout = load_layout(tmp_path / "build" / "exam.omr.csv")
    blocks = [b for b in layout.boxes if b.kind == "text-block"]
    assert [(b.question, b.part) for b in blocks] == [("1", "b")]
    gaps = [b for b in layout.boxes if b.kind == "answer-area" and b.part == "b"]
    block = blocks[0]
    assert len(gaps) == 2 and all(block.page == g.page and block.x <= g.x and g.x + g.w <= block.x + block.w + 0.1
                                  and block.y <= g.y and g.y + g.h <= block.y + block.h + 0.1 for g in gaps)
    lines = "\n".join(f"    + line {k} #blank[{k}]" for k in range(30))
    source.write_text(head + f'#question-block(title: "Q")[\n  #fill-gaps[Long:\n{lines}\n  ]\n]\n',
                      encoding="utf-8")
    with pytest.raises(BuildError) as e:
        build(source)
    assert "question 1: a fill the gaps can't be longer than a page" in str(e.value)


def test_fill_gaps_in_code(tmp_path):
    """In a code block of #fill-gaps a gap is <<answer>> (gap-delimiters: another pair): one answer
    area each, the item text the code with a mark per gap, the answers as code; the errors."""
    import json
    source = init_exam(tmp_path, "exam.typ", QUIZ)
    head = source.read_text(encoding="utf-8").split("= Theory questions")[0]

    def exam(fill: str) -> None:
        source.write_text(head + f'#question-block(title: "Q")[\n  {fill}\n]\n', encoding="utf-8")

    exam("""#fill-gaps[Complete, then #blank[go]:
    ```python
    for i in <<range>>(10):
        total <<+=>> i  # a = [[1,2],[3,4]]
    print(total >> 1)
    ```
  ]""")
    build(source)
    layout = load_layout(tmp_path / "build" / "exam.omr.csv")
    assert len([b for b in layout.boxes if b.kind == "answer-area"]) == 3
    item = json.loads((tmp_path / "build" / "exam.items.json").read_text(encoding="utf-8"))["items"][0]
    assert item["areas"] == ["go", "`range`", "`+=`"]
    assert "for i in \u0001(10):" in item["text"] and "[[1,2],[3,4]]" in item["text"]
    gaps = [b for b in layout.boxes if b.kind == "answer-area"]
    assert gaps[0].w < 50 and gaps[1].w < 50   # sized by their answer
    # every gap's crop, in the text and in the code, holds no printed character (the same space
    # beside a gap in code as in text: the crop's side margin)
    import pymupdf
    from ocram.crops import answer_crops
    pdf = pymupdf.open(tmp_path / "exam.pdf")
    k = 72 / 25.4
    for c in answer_crops(layout):
        rect = pymupdf.Rect(c.x * k, c.y * k, (c.x + c.w) * k, (c.y + c.h) * k)
        printed = [ch["c"] for block in pdf[c.page - 1].get_text("rawdict", clip=rect)["blocks"]
                   for line in block.get("lines", []) for span in line["spans"] for ch in span["chars"]
                   if pymupdf.Rect(ch["bbox"]).intersects(rect) and ch["c"].strip()]
        assert not printed, (c.n, printed)
    build(source, solutions=True)

    # a gap that ends a list item runs on to the end of the line, also with code gaps in the text
    exam("""#fill-gaps[
    + First #blank[one]
    + Second #blank[two] here
    ```
    x = <<1>>
    ```
  ]""")
    build(source)
    first, second, code_gap = [b for b in load_layout(tmp_path / "build" / "exam.omr.csv").boxes
                               if b.kind == "answer-area"]
    assert first.x + first.w > 180 and second.w < 50 and code_gap.w < 50

    exam("""#fill-gaps(gap-delimiters: ("[[", "]]"))[
    ```
    x = 1 << [[2]]
    ```
  ]""")
    build(source)
    item = json.loads((tmp_path / "build" / "exam.items.json").read_text(encoding="utf-8"))["items"][0]
    assert item["areas"] == ["`2`"]

    for fill, message in [
            ("#fill-gaps[\n```\nx = 1 << 2\n```\n  ]", "a gap in the code is not closed on its line"),
            ("#fill-gaps[\n```\nx = << >>\n```\n  ]", "an empty gap in the code"),
            ('#fill-gaps(gap-delimiters: ("<<", "<<"))[#blank[a]]', "gap-delimiters: is two different strings"),
            ("#fill-gaps[#listing[\n```\nx = <<1>>\n```\n]]", "a code block with gaps goes directly in the text"),
            ("#fill-gaps[\n```\nx = 1 >> 2\n```\n  ]", "#fill-gaps needs at least one gap")]:
        exam(fill)
        with pytest.raises(BuildError) as e:
            build(source)
        assert message in str(e.value), fill


def test_bonus_sub_question(tmp_path):
    """A bonus sub-question: the BONUS tag, recorded as bonus, its weight out of the total, its
    points above it."""
    import pymupdf
    from ocram import grading as g
    from ocram.read import load_items
    from ocram.store import Store
    source = init_exam(tmp_path, "exam.typ", QUIZ)
    head = source.read_text(encoding="utf-8").split("= Theory questions")[0]
    source.write_text(head + """#question-block(title: "Q")[
  #open-question(error-budget: 2, weight: 3, lines: 1)[Explain.][a]
  #multiple-choice(bonus: true)[Pick.][
    - x
    - #correct[y]
  ]
]
""", encoding="utf-8")
    built = build(source)
    assert built.total_weight == 3   # the bonus sub-question's weight not counted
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


def test_only_sub_question(tmp_path):
    """A question's only sub-question: no letter in the PDF, graded and read as the question's
    item (Q1), its text joined to the question's; lettered with two or more. Free content
    between sub-questions goes to the text of the one after it, after the last to the last."""
    import pymupdf
    source = init_exam(tmp_path, "exam.typ", QUIZ)
    head = source.read_text(encoding="utf-8").split("= Theory questions")[0]
    source.write_text(head + """#question-block(title: "Alone")[
  #fill-gaps(error-budget: 3, weight: 3)[Write the value of each expression.
    + `7 // 2` #blank[`3`]
    + `1 + 1` #blank[`2`]
  ]
  Then a closing remark.
]
#question-block(title: "Two")[
  Intro.
  #multiple-choice(weight: 2)[Pick.][
    - a
    - #correct[b]
  ]
  Between them.
  #open-question(error-budget: 2)[Explain.][x]
]
""", encoding="utf-8")
    assert build(source).total_weight == 6
    layout = load_layout(tmp_path / "build" / "exam.omr.csv")
    assert [(r.question, r.part) for r in layout.grading] == [("1", ""), ("2", "a"), ("2", "b")]
    assert {b.part for b in layout.boxes if b.question == "1"} == {""}
    items = parse_items(source)
    assert items[("1", "")].text.startswith("Alone. Write the value") and len(items[("1", "")].areas) == 2
    assert items[("1", "")].text.endswith("Then a closing remark.")
    assert items[("2", "a")].text.startswith("Two. Intro.\n\n(a) Pick.")
    assert items[("2", "b")].text.startswith("Two. Intro.\n\n(b) Between them.\n\nExplain.")
    text = pymupdf.open(source.with_suffix(".pdf"))[0].get_text().replace("\n", " ")
    assert "a) Pick" in text and "b) Explain" in text and "a) Write" not in text


def test_drawing_height(tmp_path):
    """A drawing keeps its height, at most one page with what comes before it in its
    sub-question (and the heading and free content kept with it, all on one page); what
    follows it, free content, goes to the next page."""
    source = init_exam(tmp_path, "exam.typ", QUIZ)
    head = source.read_text(encoding="utf-8").split("= Theory questions")[0]
    source.write_text(head + """
#question-block(title: "Small")[#drawing(height: 5cm)[Draw.][a]]
#question-block(title: "Tall")[#drawing(height: 40cm)[Draw.][b]]
#question-block(title: "Tall, after text")[Some text kept with it.
  #drawing(height: 40cm)[Draw.][c]
  Explain the drawing in a few words after it, on the same page if there is room for it.
]
""", encoding="utf-8")
    assert build(source).warnings == []
    layout = load_layout(tmp_path / "build" / "exam.omr.csv")
    sketches = {b.question: b for b in layout.boxes if b.label == "sketch"}
    import pymupdf
    pages = [p.get_text() for p in pymupdf.open(source.with_suffix(".pdf"))]
    assert "Some text kept with it." in pages[sketches["3"].page - 1] and "Explain the drawing" in pages[sketches["3"].page]
    assert abs(sketches["1"].h - 50) < 0.01
    for q in ("2", "3"):   # each on a page of its own, down to the bottom margin (297 - 27 mm)
        b = sketches[q]
        assert b.page not in {o.page for o in sketches.values() if o is not b}
        assert 260 < b.y + b.h <= 270
    assert json.loads(items_file(source).read_text(encoding="utf-8"))["items"][0]["sketches"] == [True]


def test_open_question_space(tmp_path):
    """#open-question: lines: 2 by default, ruled: false the same room without lines (an answer
    area, transcribed: not a sketch); pages: full answer pages, ruled or empty."""
    source = init_exam(tmp_path, "exam.typ", QUIZ)
    head = source.read_text(encoding="utf-8").split("= Theory questions")[0]
    source.write_text(head + """#question-block(title: "Space")[
  #open-question[Default.][a]
  #open-question(lines: 4, ruled: false)[Work it out.][b]
]
#question-block(title: "Pages")[#open-question(pages: 2, ruled: false)[Long.][c]]
""", encoding="utf-8")
    build(source)
    layout = load_layout(tmp_path / "build" / "exam.omr.csv")
    areas = [b for b in layout.boxes if b.kind == "answer-area"]
    assert [(b.question, b.part, b.label, round(b.h)) for b in areas[:2]] == [("1", "a", "", 18), ("1", "b", "", 36)]
    assert [(b.question, b.label) for b in areas[2:]] == [("2", ""), ("2", "")] and areas[2].h > 200
    items = parse_items(source)
    assert items[("2", "")].text.endswith("____\n\n____") and [a[1] for a in items[("2", "")].areas] == ["c", "(continued)"]
    import pymupdf   # the lines of the ruled area only
    mm = 72 / 25.4
    lines = lambda b: [d for d in pymupdf.open(tmp_path / "exam.pdf")[b.page - 1].get_drawings()
                       if d["rect"].height < 1 and d["rect"].width > b.w * mm / 2
                       and (b.y + 2) * mm < d["rect"].y0 < (b.y + b.h - 2) * mm]
    assert len(lines(areas[0])) == 1 and lines(areas[1]) == []


def test_app_build(tmp_path):
    """The apps' build (ocram/gui/common.py): the PDFs next to the source, layout and items files in build/."""
    from ocram.gui.common import build as app_build
    source = init_exam(tmp_path, "exam.typ", QUIZ)
    lines = []
    for solutions in (False, True):
        app_build(source, solutions)(lines.append, lambda *_: None)
    assert (tmp_path / "exam.pdf").exists() and (tmp_path / "exam_solutions.pdf").exists()
    assert (tmp_path / "build" / "exam.omr.csv").exists() and (tmp_path / "build" / "exam.items.json").exists()
    assert lines[0] == "built exam.pdf and build/exam.omr.csv; total weight of the graded items: 52"


def test_read_dir(tmp_path):
    from ocram.examfolder import exam_folder_of, read_dir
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
    from ocram.examfolder import exam_file, results_db
    shutil.rmtree(tmp_path / "build")
    info = tmp_path / "export" / "exam_info"
    info.mkdir(parents=True)
    (info / "results.sqlite").write_bytes(b"")
    (info / "exam.toml").write_text("source = 'a.typ'\n")
    assert results_db(read) == read / "results.sqlite" and (read / "results.sqlite").exists()
    assert exam_file(tmp_path) == info / "exam.toml" and config(tmp_path) == {"source": "a.typ"}   # read where it is
    save_config(tmp_path, config(tmp_path))   # a write moves it to build/
    assert exam_file(tmp_path) == tmp_path / "build" / "exam.toml" and not (info / "exam.toml").exists()
    (tmp_path / "export" / "exam.toml").write_text("source = 'b.typ'\n")   # export/ of the real tests: read too
    (tmp_path / "build" / "exam.toml").unlink()
    assert exam_file(tmp_path) == tmp_path / "export" / "exam.toml" and config(tmp_path) == {"source": "b.typ"}


def test_init_exam_date(tmp_path):
    """The optional date goes into the header of both templates, as a real argument."""
    from dataclasses import replace
    for empty in (False, True):
        folder = tmp_path / f"d{empty}"
        text = init_exam(folder, "q.typ", replace(QUIZ, date="2026-12-15"), empty=empty).read_text(encoding="utf-8")
        assert '\n  date: "2026-12-15",\n' in text
        none = init_exam(tmp_path / f"n{empty}", "q.typ", QUIZ, empty=empty).read_text(encoding="utf-8")
        assert "\n  date:" not in none
    with pytest.raises(ValueError):
        replace(QUIZ, date="15/12/2026")


def test_drawing_grid(tmp_path):
    """#drawing(grid: true): a thin gray 5 mm grid in the frame and on the answer pages (more drawing
    operations on the page), the same recorded areas; not in the solutions PDF; a non-boolean is refused."""
    import pymupdf
    source = init_exam(tmp_path, "exam.typ", QUIZ, empty=True)
    base = source.read_text(encoding="utf-8")

    def paths(grid: str) -> tuple[int, list]:
        source.write_text(base + '\n#question-block(title: "Draw")[#drawing(height: 8cm' + grid
                          + ')[Draw it.][A tree.]]\n#question-block(title: "Pages")[#drawing(pages: 1' + grid
                          + ')[Draw more.][A graph.]]\n', encoding="utf-8")
        assert build(source).warnings == []
        doc = pymupdf.open(tmp_path / "exam.pdf")
        areas = [(b.kind, b.label, round(b.h, 1)) for b in load_layout(tmp_path / "build" / "exam.omr.csv").boxes
                 if b.kind == "answer-area"]
        return sum(len(p.get_drawings()) for p in doc), areas

    plain, areas = paths("")
    with_grid, areas_grid = paths(", grid: true")
    assert with_grid > plain + 50 and areas_grid == areas   # ~31 lines in the frame, ~85 on the page
    build(source, solutions=True)
    solutions = sum(len(p.get_drawings()) for p in pymupdf.open(tmp_path / "exam_solutions.pdf"))
    assert solutions < with_grid - 50
    source.write_text(base + '\n#question-block(title: "Draw")[#drawing(grid: 1)[x][y]]\n', encoding="utf-8")
    with pytest.raises(Exception, match="grid: is true or false"):
        build(source)


def test_separate_sheet(tmp_path):
    """separate-sheet: true on #open-question and #drawing: one unframed line with the note, recorded as
    the item's only answer area (label "separate"), the item text without a blank; the solutions PDF
    shows the solution; with an answer-space argument the build refuses it; not on the other kinds."""
    import pymupdf
    from ocram.crops import answer_crops
    source = init_exam(tmp_path, "exam.typ", QUIZ, empty=True)
    base = source.read_text(encoding="utf-8")
    source.write_text(base + '\n#question-block(title: "Essay")[#open-question(separate-sheet: true)[Discuss it.][A view.]'
                      '\n#drawing(separate-sheet: true, weight: 2)[Draw it.][A tree.]]\n', encoding="utf-8")
    assert build(source).warnings == []
    layout = load_layout(tmp_path / "build" / "exam.omr.csv")
    areas = [(b.part, b.label, round(b.h)) for b in layout.boxes if b.kind == "answer-area"]
    assert areas == [("a", "separate", 8), ("b", "separate", 8)]
    assert answer_crops(layout) == []   # never cut out
    assert "Answer on a separate sheet" in pymupdf.open(tmp_path / "exam.pdf")[0].get_text()
    from ocram.gui import settings   # the note's wording: the user settings (empty: the default)
    saved = settings.load()
    try:
        for note, printed in (("Use the blue booklet", "Use the blue booklet"), ("  ", "Answer on a separate sheet")):
            settings.save(saved | {"separate_note": note})
            build(source)
            assert printed in pymupdf.open(tmp_path / "exam.pdf")[0].get_text()
    finally:
        settings.save(saved)
    items = parse_items(source)
    assert "[answer on a separate sheet]" in items[("1", "a")].text and items[("1", "a")].areas == []
    assert items[("1", "b")].solution == "A tree."
    from ocram.read import load_items
    from ocram.store import Store
    store = Store(tmp_path / "work")
    load_items(store, layout, source, lambda _: None)
    assert {(r["part"], r["separate"]) for r in store.db.execute("SELECT * FROM items")} == {("a", 1), ("b", 1)}
    store.close()
    build(source, solutions=True)
    text = pymupdf.open(tmp_path / "exam_solutions.pdf")[0].get_text()
    assert "A view." in text and "separate sheet" not in text
    for args, refused in (("lines: 3", "lines:"), ("ruled: false", "ruled:"), ("pages: 1", "pages:")):
        source.write_text(base + f'\n#question-block(title: "E")[#open-question(separate-sheet: true, {args})[x][y]]\n',
                          encoding="utf-8")
        with pytest.raises(Exception, match=f"takes no {refused}"):
            build(source)
    for args, refused in (("height: 3cm", "height:"), ("grid: true", "grid:")):
        source.write_text(base + f'\n#question-block(title: "E")[#drawing(separate-sheet: true, {args})[x][y]]\n',
                          encoding="utf-8")
        with pytest.raises(Exception, match=f"takes no {refused}"):
            build(source)
    source.write_text(base + '\n#question-block(title: "E")[#fill-gaps(separate-sheet: true)[a #blank[b]]]\n',
                      encoding="utf-8")
    with pytest.raises(Exception, match="has no argument separate-sheet"):
        build(source)


def test_copied_source_gets_the_style(tmp_path):
    from ocram.gui import settings
    """A source copied into a folder of its own (no build/omr.typ, no exam.toml): the build copies OCRAM's
    style there and writes build/exam.toml (the source), says so, and builds;
    an existing style is left as it is."""
    init = init_exam(tmp_path / "init", "exam.typ", QUIZ, empty=True)
    folder = tmp_path / "copied"
    folder.mkdir()
    source = folder / "exam.typ"
    shutil.copy2(init, source)
    built = build(source)
    assert built.warnings == ["build/omr.typ was missing: OCRAM's style copied",
                              "build/exam.toml was missing: made from the source"]
    assert config(folder) == {"source": "exam.typ", "exam_color": settings.load()["exam_color"],
                              "id_label": settings.load()["id_label"]}   # what it was built with, kept
    assert (folder / "build" / "omr.typ").exists() and (folder / "exam.pdf").exists()
    (folder / "build" / "omr.typ").write_text((folder / "build" / "omr.typ").read_text(encoding="utf-8")
                                             + "\n// kept\n", encoding="utf-8")
    assert build(source).warnings == []
    assert "// kept" in (folder / "build" / "omr.typ").read_text(encoding="utf-8")


def test_open_question_grid(tmp_path):
    """#open-question(grid: true): the 5 mm grid in place of the ruled lines, the frame as high as its
    lines (the same recorded area), on its answer pages too; not with separate-sheet: true."""
    import pymupdf
    source = init_exam(tmp_path, "exam.typ", QUIZ, empty=True)
    base = source.read_text(encoding="utf-8")

    def paths(grid: str) -> tuple[int, list]:
        source.write_text(base + '\n#question-block(title: "Work")[#open-question(lines: 5' + grid
                          + ')[Solve it.][x = 2]]\n#question-block(title: "Pages")[#open-question(pages: 1' + grid
                          + ')[Prove it.][A proof.]]\n', encoding="utf-8")
        assert build(source).warnings == []
        doc = pymupdf.open(tmp_path / "exam.pdf")
        areas = [(b.label, round(b.h, 1)) for b in load_layout(tmp_path / "build" / "exam.omr.csv").boxes
                 if b.kind == "answer-area"]
        return sum(len(p.get_drawings()) for p in doc), areas

    plain, areas = paths("")
    with_grid, areas_grid = paths(", grid: true")
    assert with_grid > plain + 50 and areas_grid[0] == areas[0] == ("", 45.0)
    assert len(areas_grid) == 2 and areas_grid[1][0] == ""   # the answer page: one framed area, transcribed
    source.write_text(base + '\n#question-block(title: "E")[#open-question(separate-sheet: true, grid: true)[x][y]]\n',
                      encoding="utf-8")
    with pytest.raises(Exception, match="takes no grid:"):
        build(source)
    source.write_text(base + '\n#question-block(title: "E")[#open-question(ruled: false, grid: true)[x][y]]\n',
                      encoding="utf-8")
    with pytest.raises(Exception, match="not both"):   # ruled: false and grid: true exclude each other
        build(source)


def test_exam_keeps_its_colour(tmp_path):
    """The exam colour is the exam's (exam_color in its exam.toml): the first build keeps the user
    settings' default there; a later change of the default doesn't change an exam built before."""
    import pymupdf
    from ocram.build import exam_color, inputs
    from ocram.gui import settings
    saved = settings.load()
    try:
        settings.save(saved | {"exam_color": "#991B1B"})
        a = init_exam(tmp_path / "a", "exam.typ", QUIZ, empty=True)
        build(a)
        assert config(a.parent)["exam_color"] == "#991B1B"
        settings.save(saved | {"exam_color": "#9A3412"})   # another default: exam a keeps its colour
        assert exam_color(a.parent) == "#991B1B" and inputs(a.parent, False)["accent"] == "#991B1B"
        b = init_exam(tmp_path / "b", "exam.typ", QUIZ, empty=True)
        assert exam_color(b.parent) == "#9A3412"
    finally:
        settings.save(saved)


def test_import_typ(tmp_path):
    """An existing .typ file becomes the folder's exam as it is, with the files it refers to."""
    from ocram.examfolder import import_typ, typ_files
    src = tmp_path / "from"
    (src / "img").mkdir(parents=True)
    (src / "img" / "a.png").write_bytes(b"x")
    exam = src / "midterm.typ"
    exam.write_text('#import "build/omr.typ": *\n#show: exam.with(course-code: "CP1", term-code: "F26", '
                    'exam-code: "M")\n#image("img/a.png")\n#image("img/b.png")\n', encoding="utf-8")
    assert typ_files(exam) == (["img/a.png"], ["img/b.png"])
    folder = tmp_path / "new"
    target = import_typ(folder, exam)
    assert target.read_text(encoding="utf-8") == exam.read_text(encoding="utf-8")
    assert (folder / "img" / "a.png").exists() and (folder / "build" / "omr.typ").exists()
    assert config(folder)["source"] == "midterm.typ"
    with pytest.raises(ValueError):   # no longer initialized
        import_typ(folder, exam)


def test_clear_folder(tmp_path):
    """Everything in a working folder is deleted, the folder stays; a folder holding code is refused."""
    from ocram.examfolder import clear_folder, clear_problem
    folder = tmp_path / "w"
    (folder / "scans").mkdir(parents=True)
    (folder / "scans" / "a.png").write_bytes(b"x")
    (folder / "exam.typ").write_text("x")
    assert clear_folder(folder) == 2 and folder.is_dir() and not list(folder.iterdir())
    (tmp_path / "g" / ".git").mkdir(parents=True)
    with pytest.raises(ValueError):
        clear_folder(tmp_path / "g")
    assert clear_problem(tmp_path.anchor and __import__("pathlib").Path(tmp_path.anchor))


def test_drawing_image(tmp_path):
    """#drawing(image: "images/x.svg"): the image is drawn in the frame (from the exam's folder), the recorded
    area is the same; refused with pages: and with separate-sheet: true."""
    import pymupdf
    source = init_exam(tmp_path, "exam.typ", QUIZ, empty=True)
    base = source.read_text(encoding="utf-8")
    (tmp_path / "images").mkdir()
    (tmp_path / "images" / "x.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10">'
                                               '<path d="M0 0L10 10" stroke="red"/></svg>', encoding="utf-8")

    def made(args: str):
        source.write_text(base + f'\n#question-block(title: "Draw")[#drawing(height: 8cm{args})[Draw it.][A tree.]]\n',
                          encoding="utf-8")
        return build(source)

    made("")
    plain = sum(len(p.get_drawings()) for p in pymupdf.open(tmp_path / "exam.pdf"))
    made(', image: "images/x.svg"')
    assert sum(len(p.get_drawings()) for p in pymupdf.open(tmp_path / "exam.pdf")) > plain
    for bad in (', pages: 1', ', separate-sheet: true'):
        source.write_text(base + '\n#question-block(title: "Draw")[#drawing(image: "images/x.svg"' + bad
                          + ')[Draw it.][A tree.]]\n', encoding="utf-8")
        with pytest.raises(Exception):
            build(source)


def test_session_in_header(tmp_path, monkeypatch):
    """The optional session, a whole number: written after the exam code by Initialize (only when given), set by
    the editor's header functions, accepted by the style (not printed), refused when it isn't a whole number."""
    import pytest
    from ocram import editor as E
    from ocram.build import build
    from ocram.examfolder import ExamInfo, init_exam
    plain = init_exam(tmp_path / "a", "a.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027), empty=True)
    assert "session" not in plain.read_text(encoding="utf-8")
    source = init_exam(tmp_path / "b", "b.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027, session=2), empty=True)
    text = source.read_text(encoding="utf-8")
    assert 'exam-code: "Q",\n  session: 2,\n' in text
    assert E.header_args(text)["session"].written == "2"
    assert "session" not in E.set_header_arg(text, "session", None)
    added = E.set_header_arg(plain.read_text(encoding="utf-8"), "session", "3")
    assert 'exam-code: "Q",\n  session: 3,' in added
    with pytest.raises(ValueError):
        ExamInfo("CS999", "Test", "Quiz", "Spring", 2027, session=0)
    assert ExamInfo("CS999", "Test", "Quiz", "Spring", 2027, session=2).exam_id == "CS999-2-S27-Q"
    assert E.exam_identifier(text) == "CS999-2-S27-Q" and E.exam_identifier(plain.read_text(encoding="utf-8")) == "CS999-S27-Q"
    assert E.exam_identifier('#show: exam.with(course: "x")') == "" and E.exam_identifier('#show: exam.with()', "?") == "?-?-?"
    from ocram.examfolder import layout_file
    build(source)
    build(plain)
    assert "CS999-2-S27-Q/1" in layout_file(source).read_text(encoding="utf-8")   # the session follows the course code in the QR text
    layout = layout_file(plain).read_text(encoding="utf-8")
    assert "CS999-S27-Q/1" in layout and "CS999-2" not in layout
    import pymupdf
    from ocram.gui import settings

    def title_of(exam, code_in_title: bool) -> str:   # the big title of page 1, built with the user setting
        monkeypatch.setattr(settings, "load", lambda: settings.DEFAULTS | {"code_in_title": code_in_title})
        build(exam)
        with pymupdf.open(exam.with_suffix(".pdf")) as pdf:
            return pdf[0].get_text()
    assert "CS999-2 — Test" in title_of(source, True) and "CS999 — Test" in title_of(plain, True)
    off = title_of(source, False) + title_of(plain, False)   # the course as written: no code in front of it
    assert "Test" in off and "CS999 — Test" not in off and "CS999-2 — Test" not in off


def test_code_problem_and_capitals():
    """The code boxes (Initialize, the editor's header): letters become capitals, anything else but digits is named."""
    from ocram.gui.common import code_problem
    assert code_problem("cs1") is None and code_problem("ABC1") is None and code_problem(" F26 ") is None
    assert code_problem("") == "Capitals and digits only"
    assert code_problem("a b-c") == "Not allowed: space, '-'. Capitals A-Z and digits only"
    assert code_problem("é1") == "Not allowed: 'É'. Capitals A-Z and digits only"


def test_password_key(tmp_path):
    """The exam's key is made when the copies are printed and read from the snapshot only; an exam printed again
    keeps it; an exam exported before keeps the key its results store holds (the passwords given out)."""
    import sqlite3
    import zipfile

    from ocram.examfolder import ensure_password_key, password_key

    folder = tmp_path / "quiz"
    init_exam(folder, "quiz.typ", QUIZ)
    assert password_key(folder) is None and not (folder / "build" / "exam.key").exists()   # nothing made at init
    key = ensure_password_key(folder)   # Print: made, written to build/exam.key (the snapshot made next keeps it)
    assert len(key) == 32 and (folder / "build" / "exam.key").read_text().strip() == key.hex()
    assert password_key(folder) is None   # only the snapshot counts: not made yet
    with zipfile.ZipFile(folder / "quiz_snapshot_1.zip", "w") as z:   # the snapshot made right after
        z.writestr("build/exam.key", (folder / "build" / "exam.key").read_text())
    assert password_key(folder) == key
    (folder / "build" / "exam.key").write_text((b"\x01" * 32).hex())   # the working copy differs (or is gone)
    assert password_key(folder) == key                                  # the snapshot's is the truth
    assert ensure_password_key(folder) == key and (folder / "build" / "exam.key").read_text().strip() == key.hex()
    save_config(folder, config(folder) | {"exam_color": "blue"})        # exam.toml changes never touch it
    assert (folder / "build" / "exam.key").read_text().strip() == key.hex()

    old = tmp_path / "old"   # exported before: no key in the snapshot, one in the results store
    init_exam(old, "quiz.typ", QUIZ)
    with zipfile.ZipFile(old / "quiz_snapshot_1.zip", "w") as z:
        z.writestr("exam.json", "{}")
    assert password_key(old) is None
    (old / "build" / "read").mkdir()
    with sqlite3.connect(old / "build" / "read" / "results.sqlite") as con:
        con.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
        con.execute("INSERT INTO meta VALUES ('html_password_key', ?)", ((b"\x07" * 32).hex(),))
    assert password_key(old) == b"\x07" * 32
    assert ensure_password_key(old) == b"\x07" * 32 and (old / "build" / "exam.key").read_text().strip() == (
        b"\x07" * 32).hex()
