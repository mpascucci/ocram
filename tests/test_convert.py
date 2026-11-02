"""Converting an exam with a language model (omr/convert.py): the prompts, the files read for the
local model, the answer cleaned and checked by a trial build. No model is called."""

import zipfile

import fitz
import pytest

from omr import convert as C, editor as E
from omr.examfolder import ExamInfo, init_exam

GOOD = '''#question-block(title: "Loops")[
  #fill-gaps[A loop that never ends is an #blank[infinite] loop.][- infinite]
  #open-question(lines: 3)[Explain.][Because.]
]
'''
NO_CORRECT = '''#question-block(title: "Bad")[
  #multiple-choice[Which?][
    - a
    - b
  ]
]
'''
POINTS = '''#question-block(title: "Bad2")[
  #open-question(points: 3)[Explain.][Because.]
]
'''


@pytest.fixture
def source(tmp_path):
    return init_exam(tmp_path, "quiz.typ", ExamInfo("CS999", "Test", "Quiz", "Spring", 2027), empty=True)


def test_prompts():
    basic, complete = C.prompt(False), C.prompt(True)
    assert "## Cheat sheet" in basic and "## Skeleton" not in basic and "placeholder.svg" not in basic
    assert "## More Typst" in complete and "## Page breaks" in complete and "## Building" not in complete
    assert "images/placeholder.svg" in complete
    assert basic.endswith("(pasted or attached).")
    assert C.prompt(False, "Q1. What is 2+2?").endswith("The exam to convert:\n\nQ1. What is 2+2?\n")
    name, text = C.guide_file(True)
    assert name == "omr-syntax-complete.md" and "## Page breaks" in text and "Convert" not in text.split("\n")[0]
    assert C.default_model() in ("qwen3.5:4b", "qwen3.5:9b")


def test_read_exam(tmp_path):
    (tmp_path / "e.md").write_text("# Exam\n1. What is 2+2?\n", encoding="utf-8")
    assert "2+2" in C.read_exam(tmp_path / "e.md")
    pdf = tmp_path / "e.pdf"
    with fitz.open() as doc:
        doc.new_page().insert_text((72, 72), "Question 1: name a loop.")
        doc.save(pdf)
    assert "name a loop" in C.read_exam(pdf)
    W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    xml = (f'<w:document {W}><w:body>'
           '<w:p><w:r><w:t>Question 1</w:t></w:r></w:p>'
           '<w:p><w:pPr><w:numPr/></w:pPr><w:r><w:t>for</w:t></w:r></w:p>'
           '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>In</w:t></w:r></w:p></w:tc>'
           '<w:tc><w:p><w:r><w:t>Out</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
           '</w:body></w:document>')
    with zipfile.ZipFile(tmp_path / "e.docx", "w") as z:
        z.writestr("word/document.xml", xml)
    assert C.read_exam(tmp_path / "e.docx") == "Question 1\n- for\nIn | Out"
    (tmp_path / "e.odt").write_bytes(b"x")
    with pytest.raises(C.ConvertError, match="paste its text"):
        C.read_exam(tmp_path / "e.odt")
    with fitz.open() as doc:
        doc.new_page()
        doc.save(tmp_path / "scan.pdf")
    with pytest.raises(C.ConvertError, match="scanned PDF"):
        C.read_exam(tmp_path / "scan.pdf")


def test_answer_cleaned():
    text, n = C.strip_fill_gaps_comment('#fill-gaps(weight: 2)[a #blank[b] c][- b] #fill-gaps[x #blank[y]]')
    assert (text, n) == ("#fill-gaps(weight: 2)[a #blank[b] c] #fill-gaps[x #blank[y]]", 1)
    answer = f'Here is the exam:\n```typst\n#import "build/omr.typ": *\n{GOOD}```\nHope this helps!'
    assert C.answer_typst(answer) == GOOD
    code = '#question-block(title: "C")[\n  #fill-gaps[Complete:\n  ```python\n  x = <<1>>\n  ```\n  ]\n]\n'
    assert C.answer_typst(code) == code   # a code block of its own is not a fence


def test_review(source):
    before = source.read_text(encoding="utf-8")
    r = C.review(source, "```typst\n" + GOOD + "\n" + NO_CORRECT + "\n" + POINTS + "```")
    assert [(row.title, row.ok) for row in r.rows] == [("Loops", True), ("Bad", False), ("Bad2", False)]
    assert r.rows[0].notes == ["comment block of #fill-gaps removed"]
    assert r.rows[1].reason.startswith("line 7: #multiple-choice has no right option")
    assert r.rows[2].reason.startswith("line 14: #open-question has no argument points")
    assert "[- infinite]" not in r.text and not r.error and not r.ok
    assert source.read_text(encoding="utf-8") == before   # the exam untouched
    assert not (source.parent / C.CHECK_NAME).exists()
    good = C.review(source, GOOD)
    assert good.ok and len(good.rows) == 1
    broken = C.review(source, '#question-block(title: "Open")[\n  #open-question[Why?][Because.]\n')
    assert not broken.ok and "not closed" in broken.rows[0].reason
    assert C.review(source, "Sorry, I can't.").error == "No question in the answer"
    appended = C.append(before, good.text)
    assert appended.endswith("\n\n" + GOOD.replace("[- infinite]", "")) and appended.startswith(before.rstrip("\n"))


def test_clean():
    assert C.clean(f"Sure!\n```typst\n{GOOD}```\n") == GOOD.replace("[- infinite]", "")


def test_exam_details(source):
    """The complete prompt asks for the header (course, title, short), the basic one doesn't; the
    details read from the answer, written into the exam's header (the codes unchanged)."""
    assert "#show: exam.with(course:" in C.prompt(True) and "No #show: exam.with(...) header" in C.prompt(False)
    answer = ('```typst\n#show: exam.with(course: "Python 101", title: "Midterm", short: "",\n'
              '  course-code: "X9")\n\n' + GOOD + "```")
    assert C.answer_header(answer) == {"course": "Python 101", "title": "Midterm"}
    dated = answer.replace('short: ""', 'date: "2026-12-15"')
    assert C.answer_header(dated)["date"] == "2026-12-15"
    assert "date" not in C.answer_header(answer.replace('short: ""', 'date: "15 December"'))
    assert E.header_fields(C.set_details(source.read_text(encoding="utf-8"), {"date": "2026-12-15"}))["date"] == "2026-12-15"
    assert C.answer_header(GOOD) == {}
    r = C.review(source, answer)
    assert r.header == {"course": "Python 101", "title": "Midterm"} and r.text.startswith("#question-block")
    text = source.read_text(encoding="utf-8")
    new = C.set_details(text, r.header)
    args = E.header_args(new)
    assert E.header_string(args["course"]) == "Python 101" and E.header_string(args["title"]) == "Midterm"
    assert E.header_string(args["course-code"]) == E.header_string(E.header_args(text)["course-code"])


def test_discard_solutions(source):
    """The local model's solutions emptied: open questions and drawings only; it still builds."""
    text = ('#question-block(title: "A")[\n  #open-question(lines: 3)[Explain.][Because.]\n'
            '  #drawing[Draw.][A box.]\n  #fill-gaps[An #blank[infinite] loop.]\n]\n')
    out = C.discard_solutions(text)
    assert "[Explain.][]" in out and "[Draw.][]" in out and "#blank[infinite]" in out
    assert C.review(source, out).ok
    assert "Write a solution only when the exam gives it" in C.prompt(False)


def test_solutions_rule():
    """The solutions: empty where the exam gives none (default), or written by the model."""
    assert "Write a solution only when the exam gives it" in C.prompt(True)
    asked = C.prompt(True, solutions=True)
    assert "else a short correct solution written by you" in asked and "only when the exam gives it" not in asked


def test_output_rule():
    """The answer in the chat (default), as a file, or plain Typst for the local model."""
    assert "in one code block" in C.prompt(True) and "exam.typ" not in C.prompt(True)
    assert "a file to download, exam.typ" in C.prompt(True, file=True)
    assert "no Markdown fence" in C.prompt(False, "Q1. Why?")
