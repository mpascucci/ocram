"""An exam's working folder: everything for one exam, outside OneDrive and outside
any shared project (plan/student-data.md).

    <name>.typ                             the exam source (Typst)
    <name>.pdf, <name>_solutions.pdf       proof-reading exam PDF and solutions PDF (omr/build.py)
    class_list.csv                         the class list (optional)
    README.md                              the steps from writing to grading
    scans/                                 copier files
    <name>_snapshot_<time>.zip             the whole exam except scans/, unzipped here it restores it
                                           (omr/snapshot.py): written by Make exam copies PDF, completed by
                                           each Export; archive it with scans/
    export/                                exam.toml (which source and class list; when the copies
                                           were last made), the copies to print (<name>_copies_to_print.pdf),
                                           later the scores and the annotated PDFs (correction-pdf/)
    build/                                 never needs opening: omr.typ (the style),
                                           <name>.omr.csv (layout file), <name>.items.json (question
                                           texts and solutions), copies.csv (who got which named copy), exam.json (summary of
                                           the exam as printed), read/ (the results store, page images and
                                           crops read from the scans; exam/: the exam as printed, unpacked
                                           from the snapshot)

init_exam() makes a new one (in a folder without an exam source) from the package's templates and style, so the folder
keeps its own copy of the style. Older folders (layout file and
copies.csv next to the source, exam.toml at the root, processing/ or work/, the snapshot in export/,
export/exam_info/) still work: their files are found where they are, or moved where they now belong.
"""

import datetime
import json
import re
import shutil
import tomllib
from dataclasses import dataclass
from pathlib import Path

from .roster import DEFAULT_LABEL, FILE_NAME as CLASS_LIST, Student, write_roster

PACKAGE_DIR = Path(__file__).resolve().parent
STYLE_SOURCE = PACKAGE_DIR / "typst" / "omr.typ"
TEMPLATES = PACKAGE_DIR / "templates"
TEMPLATE = TEMPLATES / "exam-template.typ"
TEMPLATE_EMPTY = TEMPLATES / "exam-empty.typ"   # the header and one section heading, no question
EXAM_FILE = "exam.toml"
BUILD = "build"
EXPORT = "export"
READ = "read"         # in build/: what the correction reads from the scans
CORRECTION_PDF = "correction-pdf"   # in export/: one annotated PDF per student
STYLE = "omr.typ"   # in build/: the source imports "build/omr.typ"
INIT_FILES = ("README.md", f"{BUILD}/{STYLE}")   # written by init_exam, never overwritten


def init_problem(folder: Path) -> str:
    """Why init_exam can't initialize this folder ("" if it can): an exam source already
    there, or a file it would overwrite."""
    if not folder.exists():
        return ""
    if any(folder.glob("*.typ")):
        return f"{folder} already has an exam source (.typ)"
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
    date: str | None = None   # the exam's date, 2026-12-15 (optional; printed after the title)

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
        if self.date:
            try:
                datetime.date.fromisoformat(self.date)
            except ValueError:
                raise ValueError(f"date {self.date!r}: YYYY-MM-DD, e.g. 2026-12-15") from None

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
        """Default name of the source: quiz-2_CP1-F26.typ"""
        return f"{re.sub(r'[^a-z0-9]+', '-', self.title.lower())}_{self.course_code}-{self.term_code}.typ"

    def config(self) -> dict:
        """The fields written to exam.toml."""
        return {"course_code": self.course_code, "course_title": self.course_title, "exam": self.title,
                "exam_code": self.exam_code, "term": self.term_name, "term_code": self.term_code}


DATE_LINE = "  // date: \"2026-12-15\",           // the exam's date, printed after the title (optional)\n"


def init_exam(folder: Path, name: str, info: ExamInfo, instructions: str | None = None,
              empty: bool = False) -> Path:
    """Initialize a folder without an exam source: the source from the template, the style,
    a README with the steps, exam.toml (the source and `info`) and scans/. Files already
    there (a class list, scans) are kept. `instructions`: the header's instructions argument
    (Typst; the template's `auto` if None). `empty`: the header and a section
    heading only, instead of one example question of each kind. Returns the source."""
    if not name.endswith(".typ") or Path(name).name != name:
        raise ValueError(f"{name!r}: the file name must end in .typ (no folders)")
    problem = init_problem(folder)
    if problem:
        raise ValueError(problem)
    folder.mkdir(parents=True, exist_ok=True)
    source = folder / name
    values = {"@COURSE@": info.course_title, "@TITLE@": info.title, "@TERM@": info.term_name,
              "@SHORT@": f"{info.course_code} {info.title}", "@CODE@": info.course_code,
              "@TERMCODE@": info.term_code, "@EXAMCODE@": info.exam_code, "@SOURCE@": name, "@STEM@": source.stem}
    for template, out in ((TEMPLATE_EMPTY if empty else TEMPLATE, source), (TEMPLATES / "README.md", folder / "README.md")):
        text = template.read_text(encoding="utf-8")
        for key, value in values.items():
            text = text.replace(key, value)
        if out == source and info.date:   # the template's commented example line, made real
            text = text.replace(DATE_LINE, f'  date: "{info.date}",\n', 1)
        if out == source and instructions:
            text = text.replace("  instructions: auto,\n", f"  instructions: {instructions},\n", 1)
        out.write_text(text, encoding="utf-8")
    (folder / BUILD).mkdir(exist_ok=True)
    shutil.copy2(STYLE_SOURCE, folder / BUILD / STYLE)
    (folder / "scans").mkdir(exist_ok=True)
    save_config(folder, config(folder) | {"source": name} | info.config())   # keeps a class list already chosen
    return source


FILE_REF = re.compile(r'"([^"\n]+)"')


def typ_files(source: Path) -> tuple[list[str], list[str]]:
    """The files an exam source refers to by a quoted relative path (images, data, any static
    content): those that exist next to it, and those that don't (a quoted string with a file
    extension that isn't a file). Paths outside its folder and the style are left out."""
    found, missing = [], []
    for ref in dict.fromkeys(FILE_REF.findall(source.read_text(encoding="utf-8"))):
        path = Path(ref)
        try:
            if path.is_absolute() or ".." in path.parts or path.parts[0] == BUILD:
                continue
            if (source.parent / path).is_file():
                found.append(ref)
            elif re.fullmatch(r"[\w./ -]+\.[A-Za-z0-9]{2,5}", ref):
                missing.append(ref)
        except (OSError, ValueError, IndexError):   # a quoted text that isn't a path
            continue
    return found, missing


def import_typ(folder: Path, source: Path) -> Path:
    """Initialize a folder without an exam source with an existing .typ file as it is: the file
    and the files it refers to (`typ_files`) copied, the style, exam.toml (the source and the
    codes of its header) and scans/. Returns the new source."""
    problem = init_problem(folder)
    if problem:
        raise ValueError(problem)
    text = source.read_text(encoding="utf-8")
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / source.name
    target.write_text(text, encoding="utf-8")
    for ref in typ_files(source)[0]:
        (folder / ref).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source.parent / ref, folder / ref)
    (folder / BUILD).mkdir(exist_ok=True)
    shutil.copy2(STYLE_SOURCE, folder / BUILD / STYLE)
    (folder / "scans").mkdir(exist_ok=True)
    codes = {key: m.group(1) for key in ("course_code", "term_code", "exam_code")
             if (m := re.search(rf'{key.replace("_", "-")}:\s*"([^"]+)"', text))}
    save_config(folder, config(folder) | {"source": source.name} | codes)
    return target


def clear_problem(folder: Path) -> str:
    """Why a working folder must not be cleared ("" if it may): a drive root, the user's home, or a
    folder that holds this project."""
    folder = folder.resolve()
    if folder.parent == folder:
        return f"{folder} is a drive root"
    if folder == Path.home().resolve():
        return f"{folder} is your home folder"
    if folder == PACKAGE_DIR.parent or folder in PACKAGE_DIR.parents or (folder / ".git").exists():
        return f"{folder} holds code (this project, or a git repository)"
    return ""


def clear_folder(folder: Path) -> int:
    """Delete everything in a working folder (the folder itself stays). A link or junction is
    removed, never followed. Returns how many entries were deleted."""
    problem = clear_problem(folder)
    if problem:
        raise ValueError(problem)
    n = 0
    for entry in folder.iterdir():
        if entry.is_symlink() or entry.is_junction():
            entry.rmdir() if entry.is_junction() and not entry.is_symlink() else entry.unlink()
        elif entry.is_dir():
            shutil.rmtree(entry)
        else:
            entry.unlink()
        n += 1
    return n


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
    """exam.toml of a working folder: source (file name), roster (file name), id_label (the label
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


def sync_codes(folder: Path, codes: dict[str, str]) -> None:
    """exam.toml's course_code, term_code and exam_code follow the source's header (`codes`:
    {"course-code": ...}, from editor.header_fields), when all three are capitals and digits."""
    values = {k.replace("-", "_"): codes.get(k, "") for k in ("course-code", "term-code", "exam-code")}
    current = config(folder)
    if not exam_file(folder).exists() or not all(re.fullmatch(r"[A-Z0-9]+", v) for v in values.values()) \
            or all(current.get(k) == v for k, v in values.items()):
        return
    save_config(folder, current | values)


def exam_source(folder: Path) -> Path | None:
    """The exam source of a working folder: the one in exam.toml, else the only .typ."""
    name = config(folder).get("source")
    if name and (folder / name).exists():
        return folder / name
    sources = sorted(folder.glob("*.typ"))
    return sources[0] if len(sources) == 1 else None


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


def _built(source: Path, name: str) -> Path:
    """A file made by the build or the print, in build/ (in an unpacked snapshot, build/read/exam/:
    next to the source)."""
    new, flat = source.parent / BUILD / name, source.parent / name
    return flat if flat.exists() and not new.exists() else new


def layout_file(source: Path) -> Path:
    return _built(source, source.stem + ".omr.csv")


def items_file(source: Path) -> Path:
    """The question texts and solutions recorded by the build (omr/items.py)."""
    return _built(source, source.stem + ".items.json")


def copies_file(source: Path) -> Path:
    """copies.csv: who got which copy printed with a name."""
    return _built(source, "copies.csv")


PREVIOUS_VERSIONS = "previous_versions"   # export/ subfolder: the exam copies PDFs replaced by newer ones


def print_pdf(source: Path) -> Path:
    """Path of a new exam copies PDF of an exam: export/<name>_copies_to_print_YYYYMMDD-HHMMSS.pdf
    (the creation time; the snapshot records the name)."""
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    return source.parent / EXPORT / f"{source.stem}_copies_to_print_{stamp}.pdf"


def copies_pdfs(source: Path) -> list[Path]:
    """The exam copies PDFs in export/ itself (not in previous_versions/), the newest first: the
    time-stamped ones and the older fixed name `<name>_copies_to_print.pdf`."""
    export = source.parent / EXPORT
    found = [p for p in export.glob(f"{source.stem}_copies_to_print*.pdf") if p.is_file()] if export.is_dir() else []
    return sorted(found, key=lambda p: p.name, reverse=True)


def archive_copies(paths: list[Path]) -> list[Path]:
    """Move exam copies PDFs into `previous_versions/` beside them (their names already carry the time they
    were made; one taken is numbered). Returns the new paths."""
    moved = []
    for p in dict.fromkeys(paths):
        if not p.exists():
            continue
        folder = p.parent / PREVIOUS_VERSIONS
        folder.mkdir(exist_ok=True)
        target, n = folder / p.name, 1
        while target.exists():
            n += 1
            target = folder / f"{p.stem}-{n}{p.suffix}"
        p.rename(target)
        moved.append(target)
    return moved


def roster_path(folder: Path) -> Path | None:
    """The class list in exam.toml (a file name in the folder, or an older absolute path)."""
    value = config(folder).get("roster")
    return (folder / value) if value else None


def id_label(folder: Path) -> str:
    """The label printed before the identifier line (chosen with the class list)."""
    return config(folder).get("id_label") or DEFAULT_LABEL


def save_class_list(folder: Path, students: list[Student] | None, label: str = DEFAULT_LABEL) -> None:
    """The class list of a working folder (plan/6-identifier-roster.md): class_list.csv, and the
    label printed before the identifier line in exam.toml (given to the style at the next build).
    None: no class list, the default label."""
    label = label.strip() or DEFAULT_LABEL
    if students:
        write_roster(students, folder / CLASS_LIST)
    else:
        (folder / CLASS_LIST).unlink(missing_ok=True)
    values = config(folder) | {"roster": CLASS_LIST if students else "", "id_label": label if students else ""}
    save_config(folder, values)
