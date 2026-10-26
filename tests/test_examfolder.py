"""Working folders (omr/examfolder.py): a new exam from the package's template and style
compiles on its own (when latexmk is installed)."""

import shutil
from pathlib import Path
import subprocess

import pytest

from omr.examfolder import ExamInfo, config, exam_heading, exam_tex, init_exam, save_config
from omr.layout import load_layout

QUIZ = ExamInfo("CS999", "Test", "Quiz", "Spring", 2027, number=2)


def test_exam_info():
    assert (QUIZ.title, QUIZ.term_name, QUIZ.term_code, QUIZ.exam_code) == ("Quiz 2", "Spring 2027", "S27", "Q2")
    assert QUIZ.exam_id == "CS999-S27-Q2" and QUIZ.file_name() == "quiz-2_CS999-S27.tex"
    final = ExamInfo("CP1", "Intro", "In-class assignment", "Summer", 2026)
    assert final.exam_id == "CP1-U26-A" and final.file_name() == "in-class-assignment_CP1-U26.tex"
    for bad in (dict(course_code="cp1"), dict(course_code="CP-1"), dict(kind="Exam"), dict(term="Winter"),
                dict(year=26), dict(number=0)):
        with pytest.raises(ValueError):
            ExamInfo(**({"course_code": "CP1", "course_title": "T", "kind": "Quiz", "term": "Fall", "year": 2026}
                        | bad))


def test_init_exam(tmp_path):
    folder = tmp_path / "quiz"
    tex = init_exam(folder, QUIZ.file_name(), QUIZ)
    assert (folder / "build" / "latex" / "heading_modern.tex").exists() and (folder / "scans").is_dir()
    makefile = (folder / "makefile").read_text(encoding="utf-8")
    assert "EXAM := quiz-2_CS999-S27" in makefile and "@" + "STEM@" not in makefile
    readme = (folder / "README.md").read_text(encoding="utf-8")
    assert "quiz-2_CS999-S27_copies_to_print.pdf" in readme and "omr correct-gui" in readme
    text = tex.read_text(encoding="utf-8")
    assert "@" not in text
    assert r"\renewcommand{\coursecode}{CS999}" in text and r"\renewcommand{\examterm}{S27}" in text
    assert r"\renewcommand{\examcode}{Q2}" in text and r"\renewcommand{\examshort}{CS999 Quiz 2}" in text
    assert exam_heading(tex) == ("CS999 – Test", "Quiz 2 · Spring 2027")
    assert config(folder) == {"tex": tex.name, "course_code": "CS999", "course_title": "Test", "exam": "Quiz 2",
                              "exam_code": "Q2", "term": "Spring 2027", "term_code": "S27"}
    assert exam_tex(folder) == tex
    assert (folder / "export" / "exam.toml").exists() and not (folder / "exam.toml").exists()


def test_init_needs_a_folder_without_exam(tmp_path):
    (tmp_path / "roster.csv").write_text("First name,Last name,Email address\n")   # kept
    save_config(tmp_path, {"roster": "roster.csv"})
    init_exam(tmp_path, "a.tex", QUIZ)
    assert (tmp_path / "roster.csv").exists()
    assert config(tmp_path) == {"roster": "roster.csv", "tex": "a.tex"} | QUIZ.config()
    with pytest.raises(ValueError):
        init_exam(tmp_path, "b.tex", QUIZ)  # has an exam source now
    other = tmp_path / "other"
    other.mkdir()
    (other / "makefile").write_text("all:\n")
    with pytest.raises(ValueError):
        init_exam(other, "b.tex", QUIZ)     # would overwrite the makefile
    with pytest.raises(ValueError):
        init_exam(tmp_path / "third", "sub/b.tex", QUIZ)


@pytest.mark.skipif(shutil.which("latexmk") is None or shutil.which("make") is None,
                    reason="latexmk or make not installed")
def test_initialized_exam_builds(tmp_path):
    init_exam(tmp_path, "exam.tex", QUIZ)
    run = subprocess.run(["make"], cwd=tmp_path, capture_output=True, text=True)   # the folder's makefile
    assert run.returncode == 0, (run.stdout + run.stderr)[-2000:]
    assert (tmp_path / "exam.pdf").exists() and (tmp_path / "exam_solutions.pdf").exists()   # built here
    assert not list(tmp_path.glob("exam.*.*")) and not (tmp_path / "build" / "exam.aux").exists()   # cleaned
    layout = load_layout(tmp_path / "build" / "exam.omr.csv")
    assert layout.pdf_path() == tmp_path / "exam.pdf"
    assert layout.exam == "CS999-S27-Q2" and layout.n_pages >= 1 and not layout.legacy_qr
    assert sum(g.weight for g in layout.grading if not g.bonus) > 0
    # the exam copies PDF's QR codes: <exam>/<copy>/<page>, 14 mm, recognised by the scan
    import pymupdf
    from omr.align import read_qr
    from omr.printing import make_print_pdf
    from omr.scan import check_code
    from synth import render
    assert layout.qr_box(1).w == 14
    make_print_pdf(layout, layout.pdf_path(), 2, tmp_path / "print.pdf")
    doc = pymupdf.open(tmp_path / "print.pdf")
    text = read_qr(render(doc, layout.n_pages), layout)   # copy 2, page 1
    assert text == "CS999-S27-Q2/2/1" and check_code(text, layout) == (2, 1, None)
    # the footer: "Copy 2 · page 1/N" over "1 / N" (covered with white)
    assert f"Copy 2 \u00b7 page 1/{layout.n_pages}" in doc[layout.n_pages].get_text()


@pytest.mark.skipif(shutil.which("latexmk") is None, reason="latexmk not installed")
def test_app_build(tmp_path):
    """The apps' build (omr/gui/common.py): in build/, the PDFs moved next to the source."""
    from omr.gui.common import build
    tex = init_exam(tmp_path, "exam.tex", QUIZ)
    for key in (False, True):
        build(tex, key)(lambda _: None, lambda *_: None)
    assert (tmp_path / "exam.pdf").exists() and (tmp_path / "exam_solutions.pdf").exists()
    assert (tmp_path / "build" / "exam.omr.csv").exists() and not (tmp_path / "build" / "exam.pdf").exists()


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
    (info / "exam.toml").write_text("tex = 'a.tex'\n")
    assert results_db(read) == read / "results.sqlite" and (read / "results.sqlite").exists()
    assert exam_file(tmp_path) == tmp_path / "export" / "exam.toml" and config(tmp_path) == {"tex": "a.tex"}
