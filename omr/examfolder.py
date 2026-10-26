"""An exam's working folder: everything for one exam, outside OneDrive and outside
any shared project (plan/student-data.md).

    <name>.tex                             the exam source
    <name>.pdf, <name>_solutions.pdf       proof-reading exam PDF and solutions PDF (built in build/, moved here)
    <class list>.csv/.xlsx                 a copy of the class list
    makefile, README.md                    building it; the steps from writing to grading
    scans/                                 copier files
    <name>_snapshot_<time>.zip             the whole exam except scans/, unzipped here it restores it
                                           (omr/snapshot.py): written by Make exam copies PDF, completed by
                                           each Export; archive it with scans/
    export/                                exam.toml (which source and class list; when the copies
                                           were last made), the copies to print (<name>_copies_to_print.pdf),
                                           later the scores and the annotated PDFs (correction-pdf/)
    build/                                 never needs opening: latex/heading_modern.tex (the style),
                                           <name>.omr.csv (layout file), LaTeX auxiliary files,
                                           copies.csv (who got which named copy), exam.json (summary of
                                           the exam as printed), read/ (the results store, page images and
                                           crops read from the scans; exam/: the exam as printed, unpacked
                                           from the snapshot)

init_exam() makes a new one (in a folder without an exam source) from the package's templates and style, so the folder
compiles on its own (make) and keeps its own copy of the style. Older folders (style in latex/, layout file and
copies.csv next to the source, exam.toml at the root, processing/ or work/, the snapshot in export/,
export/exam_info/) still work: their files are found where they are, or moved where they now belong.
"""

import json
import re
import shutil
import tomllib
from dataclasses import dataclass
from pathlib import Path

from .roster import DEFAULT_LABEL, FILE_NAME as CLASS_LIST, Student, write_roster

PACKAGE_DIR = Path(__file__).resolve().parent
HEADING = PACKAGE_DIR / "latex" / "heading_modern.tex"
TEMPLATES = PACKAGE_DIR / "templates"
TEMPLATE = TEMPLATES / "exam-template.tex"
EXAM_FILE = "exam.toml"
BUILD = "build"
EXPORT = "export"
READ = "read"         # in build/: what the correction reads from the scans
CORRECTION_PDF = "correction-pdf"   # in export/: one annotated PDF per student
STYLE = "latex/heading_modern.tex"   # in build/ (older folders: next to the source)
IDENTIFIER_TEX = "latex/omr-identifier.tex"   # in build/: \idlabel, written with the class list
INIT_FILES = ("makefile", "README.md", f"{BUILD}/{STYLE}")   # written by init_exam, never overwritten


def init_problem(folder: Path) -> str:
    """Why init_exam can't initialize this folder ("" if it can): an exam source already
    there, or a file it would overwrite."""
    if not folder.exists():
        return ""
    if any(folder.glob("*.tex")):
        return f"{folder} already has an exam source (.tex)"
    existing = [name for name in INIT_FILES if (folder / name).exists()]
    if existing:
        return f"{folder} already has {', '.join(existing)}: move them away to initialize it"
    return ""


# Kinds of exam and terms, with their codes in the exam identifier of the page QR codes
EXAM_KINDS = {"Midterm": "M", "Final": "F", "Partial": "P", "Quiz": "Q", "In-class assignment": "A"}
TERMS = {"Fall": "F", "Spring": "S", "Summer": "U"}


@dataclass(frozen=True)
class ExamInfo:
    """What the Initialize form asks: course code and title, kind of exam (with a number
    for those that repeat: Quiz 2), term and year. The codes make the exam identifier of
    the page QR codes, <course>-<term>-<exam> (CP1-F26-Q2): capitals and digits only,
    so that the QR code stays small."""
    course_code: str      # CP1
    course_title: str     # Computer Programming 1
    kind: str             # a key of EXAM_KINDS
    term: str             # a key of TERMS
    year: int             # 2026
    number: int | None = None

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[A-Z0-9]+", self.course_code):
            raise ValueError(f"course code {self.course_code!r}: capitals and digits only (e.g. CP1)")
        if self.kind not in EXAM_KINDS:
            raise ValueError(f"exam {self.kind!r}: one of {', '.join(EXAM_KINDS)}")
        if self.term not in TERMS:
            raise ValueError(f"term {self.term!r}: one of {', '.join(TERMS)}")
        if not 2000 <= self.year <= 2099:
            raise ValueError(f"year {self.year}: four digits, e.g. 2026")
        if self.number is not None and self.number < 1:
            raise ValueError(f"exam number {self.number}: 1 or more")

    @property
    def title(self) -> str:
        """Quiz 2"""
        return self.kind + (f" {self.number}" if self.number else "")

    @property
    def term_name(self) -> str:
        """Fall 2026"""
        return f"{self.term} {self.year}"

    @property
    def term_code(self) -> str:
        """F26"""
        return f"{TERMS[self.term]}{self.year % 100:02d}"

    @property
    def exam_code(self) -> str:
        """Q2"""
        return EXAM_KINDS[self.kind] + (str(self.number) if self.number else "")

    @property
    def exam_id(self) -> str:
        """CP1-F26-Q2"""
        return f"{self.course_code}-{self.term_code}-{self.exam_code}"

    def file_name(self) -> str:
        """Default name of the source: quiz-2_CP1-F26.tex"""
        return f"{re.sub(r'[^a-z0-9]+', '-', self.title.lower())}_{self.course_code}-{self.term_code}.tex"

    def config(self) -> dict:
        """The fields written to exam.toml."""
        return {"course_code": self.course_code, "course_title": self.course_title, "exam": self.title,
                "exam_code": self.exam_code, "term": self.term_name, "term_code": self.term_code}


def init_exam(folder: Path, name: str, info: ExamInfo) -> Path:
    """Initialize a folder without an exam source: the source from the template, the style,
    a makefile, a README with the steps, exam.toml (the source and `info`) and scans/. Files
    already there (a class list, scans) are kept. Returns the source."""
    if not name.endswith(".tex") or Path(name).name != name:
        raise ValueError(f"{name!r}: the file name must end in .tex (no folders)")
    problem = init_problem(folder)
    if problem:
        raise ValueError(problem)
    folder.mkdir(parents=True, exist_ok=True)
    tex = folder / name
    values = {"@COURSE@": info.course_title, "@TITLE@": info.title, "@TERM@": info.term_name,
              "@SHORT@": f"{info.course_code} {info.title}", "@CODE@": info.course_code,
              "@TERMCODE@": info.term_code, "@EXAMCODE@": info.exam_code, "@TEX@": name, "@STEM@": tex.stem}
    for template, out in ((TEMPLATE, tex), (TEMPLATES / "makefile", folder / "makefile"),
                          (TEMPLATES / "README.md", folder / "README.md")):
        text = template.read_text(encoding="utf-8")
        for key, value in values.items():
            text = text.replace(key, value)
        out.write_text(text, encoding="utf-8")
    (folder / BUILD / "latex").mkdir(parents=True, exist_ok=True)
    shutil.copy2(HEADING, folder / BUILD / STYLE)
    (folder / "scans").mkdir(exist_ok=True)
    save_config(folder, config(folder) | {"tex": name} | info.config())   # keeps a class list already chosen
    return tex


def info_dir_old(folder: Path) -> Path:
    """export/exam_info/ of a previous version (exam.toml, snapshot, results store): its
    files are moved where they now belong."""
    return folder / EXPORT / "exam_info"


def exam_file(folder: Path) -> Path:
    """export/exam.toml; an older folder's exam.toml (at the root, or in export/exam_info/)
    is moved there."""
    new = folder / EXPORT / EXAM_FILE
    if not new.exists():
        for old in (folder / EXAM_FILE, info_dir_old(folder) / EXAM_FILE):
            if old.exists():
                new.parent.mkdir(parents=True, exist_ok=True)
                old.rename(new)
                break
    return new


def config(folder: Path) -> dict:
    """exam.toml of a working folder: tex (file name), roster (file name), id_label (the label
    printed before the identifier line), copies_made, and from the
    Initialize form course_code, course_title, exam, exam_code, term, term_code (older folders
    don't have them)."""
    try:
        return tomllib.loads(exam_file(folder).read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def save_config(folder: Path, values: dict) -> None:
    lines = ["# exam of this working folder (written by omr)"]
    # literal strings ('...'): Windows paths keep their backslashes
    lines += [f"{k} = '{v}'" if "'" not in str(v) else f"{k} = {json.dumps(str(v))}"
              for k, v in values.items() if v]
    path = exam_file(folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def exam_tex(folder: Path) -> Path | None:
    """The exam source of a working folder: the one in exam.toml, else the only .tex."""
    name = config(folder).get("tex")
    if name and (folder / name).exists():
        return folder / name
    sources = sorted(folder.glob("*.tex"))
    return sources[0] if len(sources) == 1 else None


def exam_heading(tex: Path) -> tuple[str, str]:
    """The two arguments of \\examheader in an exam source: course and title (e.g.
    "CP1 — Computer Programming 1", "Midterm Exam · Fall 2026"); empty if not found."""
    try:
        text = tex.read_text(encoding="utf-8")
    except OSError:
        return "", ""
    for line in text.splitlines():
        m = re.match(r"\s*\\examheader\{([^{}]*)\}\{([^{}]*)\}", line)
        if m:
            return m.group(1).strip(), m.group(2).strip()
    return "", ""


def read_dir(folder: Path) -> Path:
    """build/read/: page images, answer crops, the results store. The processing/ or work/
    folder of an older working folder is moved to it."""
    new = folder / BUILD / READ
    if not new.exists():
        for old in (folder / "processing", folder / "work"):
            if (old / "results.sqlite").exists():
                new.parent.mkdir(exist_ok=True)
                old.rename(new)
                break
    results_db(new)   # a store left in export/exam_info/: moved back
    return new


def results_db(work: Path) -> Path:
    """The results store of a read folder: results.sqlite in it. One left in
    export/exam_info/ by a previous version is moved back."""
    db = work / "results.sqlite"
    if not db.exists() and work.name == READ and work.parent.name == BUILD:
        old = info_dir_old(work.parent.parent) / "results.sqlite"
        if old.exists():
            work.mkdir(parents=True, exist_ok=True)
            old.rename(db)
    return db


def exam_folder_of(read: Path) -> Path:
    """The working folder of a read folder (build/read/; older folders: processing/)."""
    return read.parent.parent if read.parent.name == BUILD else read.parent


def _built(tex: Path, name: str) -> Path:
    """A file made by the build or the print, in build/ (older folders: next to the source)."""
    new, old = tex.parent / BUILD / name, tex.parent / name
    return old if old.exists() and not new.exists() else new


def layout_file(tex: Path) -> Path:
    return _built(tex, tex.stem + ".omr.csv")


def copies_file(tex: Path) -> Path:
    """copies.csv: who got which copy printed with a name."""
    return _built(tex, "copies.csv")


def print_pdf(tex: Path) -> Path:
    """Default path of the exam copies PDF of an exam: export/<name>_copies_to_print.pdf."""
    return tex.parent / EXPORT / (tex.stem + "_copies_to_print.pdf")


def roster_path(folder: Path) -> Path | None:
    """The class list in exam.toml (a file name in the folder, or an older absolute path)."""
    value = config(folder).get("roster")
    return (folder / value) if value else None


def id_label(folder: Path) -> str:
    """The label printed before the identifier line (chosen with the class list)."""
    return config(folder).get("id_label") or DEFAULT_LABEL


def _latex_text(text: str) -> str:
    special = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_",
               "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}
    return "".join(special.get(c, c) for c in text)


def save_class_list(folder: Path, students: list[Student] | None, label: str = DEFAULT_LABEL) -> None:
    """The class list of a working folder (plan/6-identifier-roster.md): class_list.csv, and the
    label printed before the identifier line, in exam.toml and build/latex/omr-identifier.tex
    (read by the style at the next build). None: no class list, the default label."""
    label = label.strip() or DEFAULT_LABEL
    tex_file = folder / BUILD / IDENTIFIER_TEX
    if students:
        write_roster(students, folder / CLASS_LIST)
        tex_file.parent.mkdir(parents=True, exist_ok=True)
        tex_file.write_text(f"\\renewcommand{{\\idlabel}}{{{_latex_text(label)}}}\n", encoding="utf-8")
    else:
        (folder / CLASS_LIST).unlink(missing_ok=True)
        tex_file.unlink(missing_ok=True)
    values = config(folder) | {"roster": CLASS_LIST if students else "", "id_label": label if students else ""}
    save_config(folder, values)
